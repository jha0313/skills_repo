#!/usr/bin/env python3
"""Compare complete prompts against a trusted Git revision, without model calls.

Run in the full evaluator test environment (its existing PyYAML dependency).
Only aggregate lengths/usage are printed; source/evidence text stays local.
"""

import argparse
import copy
import json
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import core
import evaluate
from discovery import discover

FIXTURES = Path(__file__).parent / "fixtures"


class Captured(Exception):
    def __init__(self, prompt):
        self.prompt = prompt


def capture(module, function, *args):
    def stop(prompt, *unused):
        raise Captured(prompt)

    with patch.object(module, "agent_json", side_effect=stop):
        try:
            getattr(module, function)(*args)
        except Captured as captured:
            return captured.prompt
    raise AssertionError("expected a captured prompt")


def change(before, after):
    return {
        "before_chars": len(before),
        "after_chars": len(after),
        "saved_chars": len(before) - len(after),
        "saved_percent": round((1 - len(after) / len(before)) * 100, 3),
    }


def measure_suite(before, run, criteria, options):
    batches = [
        criteria["test_cases"][i : i + 4]
        for i in range(0, len(criteria["test_cases"]), 4)
    ]
    old_prompts, new_prompts, rows = [], [], []
    for idx, batch in enumerate(batches):
        args = (run, batch, {"options": options}, idx)
        old = capture(before, "judge_batch", *args, 1)
        new = capture(evaluate, "judge_batch", *args, 1)
        old2 = capture(before, "judge_batch", *args, 2)
        new2 = capture(evaluate, "judge_batch", *args, 2)
        rows.append(
            {
                "cases": [c["id"] for c in batch],
                **change(old, new),
                "fixed_instructions_before_chars": old.index("평가 데이터:"),
                "fixed_instructions_after_chars": new.index("평가 데이터:"),
                "complete_evidence_chars": sum(
                    len(text)
                    for case in batch
                    for text in evaluate.evidence_packet(run, case).values()
                ),
                "round_prefix_before_chars": len(os.path.commonprefix([old, old2])),
                "round_prefix_after_chars": len(os.path.commonprefix([new, new2])),
            }
        )
        old_prompts.append(old)
        new_prompts.append(new)
    return {
        "batches": rows,
        "one_round_total": change("".join(old_prompts), "".join(new_prompts)),
    }


def recorded_usage(run):
    rows = {}
    for phase, pattern in (
        ("author", "author/**/prompt.txt"),
        ("judges", "judges/*/prompt.txt"),
    ):
        paths = sorted(run.glob(pattern))
        usage = []
        for path in paths:
            raw = path.with_name("agent.stdout")
            if raw.is_file():
                usage.append(json.loads(raw.read_text()).get("usage", {}))
        rows[phase] = {
            "attempts": len(paths),
            "retry_attempts": sum(
                "retry-" in str(p) or "schema-repair" in str(p) for p in paths
            ),
            "prompt_chars": sum(len(p.read_text()) for p in paths),
            "attempt_prompt_chars": {
                str(p.parent.relative_to(run)): len(p.read_text()) for p in paths
            },
            "usage_records": len(usage),
            "tokens": {
                k: sum(u[k] for u in usage)
                if usage and all(u.get(k) is not None for u in usage)
                else None
                for k in (
                    "input_tokens",
                    "output_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                )
            },
        }
    summary = core.read_data(run / "summary.json")
    cases = [core.read_data(p) for p in run.glob("cases/*/execution.json")]
    rows["execution"] = {
        "cases": len(cases),
        "prompt_chars": sum(
            len(core.read_data(p)["prompt"]) for p in run.glob("cases/*/prompt.json")
        ),
        "response_chars": sum(len(c.get("response", "")) for c in cases),
        "transcript_chars": sum(len(c.get("conversation", "")) for c in cases),
        "tokens": summary.get("tokens"),
    }
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--baseline-ref", required=True, help="trusted local Git revision"
    )
    parser.add_argument("--run", type=Path, help="optional existing run; read-only")
    args = parser.parse_args()
    baseline = subprocess.run(
        ["git", "show", f"{args.baseline_ref}:skill-evaluator/scripts/evaluate.py"],
        cwd=SCRIPTS,
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    before = types.ModuleType("baseline_evaluate")
    before.__file__ = str(SCRIPTS / "evaluate.py")
    exec(compile(baseline, "<trusted Git baseline>", "exec"), before.__dict__)
    report = {
        "measurement": "Unicode characters, not tokenizer counts or billed savings",
        "baseline_ref": args.baseline_ref,
        "fixtures": {},
    }
    options = {
        "mode": "basic",
        "binary": False,
        "judge_model": None,
        "judge_timeout": 300,
    }
    analysis = discover(str(FIXTURES / "observatory-greeting"))
    report["author_fixture"] = change(
        capture(before, "author", analysis, options, Path("unused")),
        capture(evaluate, "author", analysis, options, Path("unused")),
    )
    for name, mode, binary in (
        ("basic", "basic", False),
        ("basic-binary", "basic", True),
        ("thorough", "thorough", False),
    ):
        criteria = core.read_data(FIXTURES / f"{name}.yaml")
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            for case in criteria["test_cases"]:
                # Representative nested JSON from real Write/Agent tool-call records.
                execution = {
                    "conversation": "uncitable trace",
                    "response": 'Welcome to Observatory.\n인용 "그대로"\n',
                    "metadata": {"usage": {"input_tokens": None}},
                    "artifacts": {"files": [], "urls": []},
                    "tool_calls": [
                        {
                            "name": "Write",
                            "actor": "parent",
                            "input": {"content": '줄 "인용"\\경로\n' * 100},
                        }
                    ],
                }
                evaluate.persist_execution(run, case, execution)
            report["fixtures"][name] = measure_suite(
                before, run, criteria, {**options, "mode": mode, "binary": binary}
            )
    # Repair output is supplied by a mock in both implementations; no author runs.
    criteria = core.read_data(FIXTURES / "basic.yaml")
    behavior = criteria.pop("analysis")
    broken = copy.deepcopy(criteria)
    broken["test_cases"][0]["quality_criteria"]["semantic_checks"][0]["rubric"] = {
        "0": "fail",
        "1": "pass",
    }
    repairs = []
    for module in (before, evaluate):
        with patch.object(
            module,
            "agent_json",
            side_effect=[
                ({"analysis": behavior, "criteria": broken}, {"cost_usd": 0}),
                ({"analysis": behavior, "criteria": criteria}, {"cost_usd": 0}),
            ],
        ) as agent:
            module.author(analysis, options, Path("unused"))
            repairs.append(agent.call_args.args[0])
    report["schema_repair_fixture"] = change(*repairs)
    if args.run:
        run = args.run.expanduser().resolve()
        manifest = core.read_data(run / "manifest.json")
        report["recorded_run"] = str(run)
        report["recorded_usage"] = recorded_usage(run)
        report["recorded_evidence_replay"] = measure_suite(
            before, run, core.read_data(run / "criteria.yaml"), manifest["options"]
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
