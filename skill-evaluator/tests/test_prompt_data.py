"""Standard-library regressions for lossless model input; never call a model."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prompt_data import (
    compact_json,
    judge_data,
    judge_prompt_data,
    source_data,
    source_prompt_data,
    text_record,
)


def decode_records(text):
    """Independent reader: consume lengths, never scan inside a file for delimiters."""
    records = []
    while text:
        header, text = text.split("\n", 1)
        label, encoded = header.split(" ", 1)
        metadata = json.loads(encoded)
        files = {}
        for _ in range(metadata["file_count"]):
            header, text = text.split("\n", 1)
            if not header.startswith("FILE "):
                raise AssertionError("missing file header")
            spec = json.loads(header[5:])
            size = spec["chars"]
            files[spec["path"]] = text[:size]
            if text[size : size + 1] != "\n":
                raise AssertionError("missing frame separator")
            text = text[size + 1 :]
        records.append((label, metadata["data"], files))
    return records


class PromptDataTests(unittest.TestCase):
    def test_shortest_lossless_format_handles_small_and_large_inputs(self):
        for size in (0, 1, 1000):
            analysis = {
                "name": "fixture",
                "contents": {"SKILL.md": '行 "quote"\\\n' * size},
            }
            encoded = source_prompt_data(analysis)
            self.assertLessEqual(len(encoded), len(compact_json(analysis)))
            if encoded.startswith("{"):
                self.assertEqual(json.loads(encoded), analysis)
            else:
                _, metadata, files = decode_records(encoded.split("\n", 1)[1])[0]
                self.assertEqual({**metadata, "contents": files}, analysis)
            packet = [
                {
                    "case": {"id": "TC-001"},
                    "evidence": {"response.txt": analysis["contents"]["SKILL.md"]},
                }
            ]
            encoded = judge_prompt_data(packet)
            self.assertLessEqual(len(encoded), len(compact_json(packet)))
            restored = (
                json.loads(encoded)
                if encoded.startswith("[")
                else [
                    {"case": case, "evidence": files}
                    for _, case, files in decode_records(encoded.split("\n", 1)[1])
                ]
            )
            self.assertEqual(restored, packet)

    def test_literal_files_preserve_all_characters_and_fake_delimiters(self):
        files = {
            'odd "path"\n.txt': '인용 "그대로" \\path\n\nFILE {"chars":0}\nCASE {}\n',
            "empty.txt": "",
            "unicode.txt": "가🙂\u2028\u2029\t\r\nno final newline",
            "numbered.txt": '1: first\n2: "quote"\n3: 끝',
        }
        data = {"nested": {"x": [None, False, 3, "\n"]}}
        encoded = text_record("SOURCE", data, files)
        self.assertEqual(decode_records(encoded), [("SOURCE", data, files)])

    def test_author_source_preserves_metadata_and_every_file(self):
        analysis = {
            "name": "fixture",
            "frontmatter": {"description": '한글 "설명"'},
            "revision": None,
            "contents": {"SKILL.md": "# 계약\n", "scripts/a.py": 'print("x")\n'},
        }
        before = json.loads(json.dumps(analysis))
        label, data, files = decode_records(source_data(analysis))[0]
        self.assertEqual(label, "SOURCE")
        self.assertEqual({**data, "contents": files}, before)
        self.assertEqual(analysis, before)

    def test_judge_transport_preserves_cases_and_all_numbered_evidence(self):
        packet = [
            {
                "case": {"id": f"TC-{i:03d}", "prompt": "질문\n", "critical": True},
                "evidence": {
                    f"cases/TC-{i:03d}/response.txt": '1: 실제 "인용"\n2: 끝',
                    f"cases/TC-{i:03d}/tool_calls.json": '1: [\n2: {"actor":"worker"}\n3: ]',
                    f"cases/TC-{i:03d}/metadata.json": "1: null",
                    f"cases/TC-{i:03d}/artifacts.json": '1: {"content":"본문"}',
                    f"cases/TC-{i:03d}/artifacts/report.txt": "1: 본문",
                },
            }
            for i in range(1, 5)
        ]
        restored = [
            {"case": case, "evidence": files}
            for label, case, files in decode_records(judge_data(packet))
            if label == "CASE"
        ]
        self.assertEqual(restored, packet)

    def test_nested_json_evidence_uses_fewer_characters_without_truncation(self):
        calls = json.dumps(
            [{"name": "Write", "input": {"content": '줄 "인용"\\경로\n' * 100}}],
            ensure_ascii=False,
            indent=2,
        )
        numbered = "\n".join(f"{i}: {v}" for i, v in enumerate(calls.splitlines(), 1))
        packet = [{"case": {"id": "TC-001"}, "evidence": {"tool_calls.json": numbered}}]
        encoded = judge_data(packet)
        self.assertLess(len(encoded), len(json.dumps(packet, ensure_ascii=False)))
        self.assertEqual(decode_records(encoded)[0][2]["tool_calls.json"], numbered)

    def test_compact_repair_json_preserves_values_and_prompt_whitespace(self):
        value = {"prompt": '  질문\n"정확히"  ', "rubric": {"0": "실패", "1": "통과"}}
        self.assertEqual(json.loads(compact_json(value)), value)
        self.assertLess(
            len(compact_json(value)), len(json.dumps(value, ensure_ascii=False))
        )


if __name__ == "__main__":
    unittest.main()
