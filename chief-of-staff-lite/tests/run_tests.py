#!/usr/bin/env python3
"""chief-of-staff-lite 회귀 시험. 임시 HOME과 가짜 CLI만 쓴다. 네트워크·모델 호출 없음."""
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
CLI = SKILL / "scripts" / "cos_lite.py"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SKILL / "scripts"))

FAKE_HERDR = r'''#!/bin/sh
echo "$@" >> "$FAKE_LOG"
case "$1 $2" in
  "tab create") [ "$FAKE_FAIL" = tab ] && { echo "FAKE-STDERR-MARK $*" >&2; exit 1; }
                if [ -n "$FAKE_RACE" ] && [ ! -e "$FAKE_RACE.done" ]; then
                  : > "$FAKE_RACE.done"; FAKE_RACE= sh "$FAKE_RACE" >/dev/null 2>&1; exit 1
                fi
                echo '{"id":"1","result":{"tab":{"tab_id":"w1:t9"},"root_pane":{"pane_id":"w1:p9"}}}' ;;
  "agent start") [ "$FAKE_FAIL" = start ] && { echo '{"error":"timeout"}' >&2; exit 1; }
                 echo '{"id":"2","result":{}}' ;;
  "agent prompt") echo '{"id":"3","result":{}}' ;;
  "agent get") [ "$FAKE_FAIL" = get ] && exit 1; echo '{"id":"4","result":{"agent":{"agent_status":"working"}}}' ;;
  *) exit 2 ;;
esac
'''
LEVELS = ["--high", "claude:example-large:high", "--med", "claude:example-medium:medium", "--easy", "claude:example-small:low"]


class Env:
    """빈 HOME, 가짜 claude·herdr, 작업 폴더."""

    def __init__(self, herdr=False, codex=False):
        self.dir = Path(tempfile.mkdtemp())
        self.home = self.dir / "home"
        self.work = self.dir / "work"
        self.bin = self.dir / "bin"
        for p in (self.home, self.work, self.bin):
            p.mkdir()
        self.log = self.dir / "herdr.log"
        self.tool("claude", "#!/bin/sh\nexit 0\n")
        if codex:
            self.tool("codex", "#!/bin/sh\nexit 0\n")
        if herdr:
            self.tool("herdr", FAKE_HERDR)
        self.base = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", "FAKE_LOG": str(self.log)}

    def tool(self, name, body):
        p = self.bin / name
        p.write_text(body)
        p.chmod(p.stat().st_mode | stat.S_IXUSR)

    def run(self, *args, env=None, ok=True):
        e = dict(self.base, **(env or {}))
        r = subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True, env=e, cwd=self.work, timeout=60)
        if ok is True and r.returncode:
            raise AssertionError(f"{args} → {r.returncode}\n{r.stderr}")
        return r

    def js(self, *args, env=None):
        return json.loads(self.run(*args, env=env).stdout)

    def save(self, runner="manual", extra=()):
        return self.run("interview", "save", "--runner", runner, *LEVELS, "--workdir", str(self.work), "--approved", *extra)

    def trust_claude(self):
        (self.home / ".claude.json").write_text(json.dumps({"projects": {str(self.work.resolve()): {"hasTrustDialogAccepted": True}}}))

    @property
    def state(self):
        return self.home / ".chief-of-staff-lite"

    def db(self):
        con = sqlite3.connect(self.state / "lite.db")
        con.row_factory = sqlite3.Row
        return con

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def key_of(res):
    return re.search(r"COS_LITE_KEY=(\S+)", res["steps"][1]).group(1)


def as_(sid, key):
    return {"COS_LITE_SESSION": sid, "COS_LITE_KEY": key}


class Base(unittest.TestCase):
    herdr = False

    def setUp(self):
        self.e = Env(herdr=self.herdr)
        self.addCleanup(self.e.close)

    def manual_lead(self):
        self.e.save()
        self.e.run("init")
        tid = self.e.js("task", "new", "--title", "샘플 파일 세기", "--level", "med")["task"]
        a = self.e.js("assign", "--task", tid)
        lead = as_(a["session"], key_of(a))
        self.e.js("hello", env=lead)
        return tid, lead

    def manual_worker(self):
        tid, lead = self.manual_lead()
        w = self.e.js("spawn", "--task", tid, env=lead)
        worker = as_(w["session"], key_of(w))
        self.e.js("hello", env=worker)
        return tid, lead, worker


class Interview(Base):
    def test_detect_reads_only_and_never_names_models(self):
        d = self.e.js("interview", "detect")
        self.assertEqual(d["installed_providers"], {"claude": True, "codex": False})
        self.assertEqual(d["recommend"]["runner"], "manual")
        self.assertFalse(self.e.state.exists())
        self.assertIn("토큰", d["never_ask"])

    def test_save_needs_approval(self):
        r = self.e.run("interview", "save", "--runner", "manual", *LEVELS, "--workdir", str(self.e.work), ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.e.state / "config.json").exists())

    def test_save_is_versioned_private_and_secret_free(self):
        from datetime import datetime

        # 임시 경로에 key가 들어가도 설정 필드와 혼동하지 않는다.
        self.e.work = self.e.work / "tmpab1key9x"
        self.e.work.mkdir()
        self.e.save()
        p = self.e.state / "config.json"
        cfg = json.loads(p.read_text())
        approved_at = cfg.pop("approved_at")
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        self.assertEqual(datetime.strptime(approved_at, fmt).strftime(fmt), approved_at)
        self.assertIs(type(cfg["schema_version"]), int)
        self.assertIs(type(cfg["max_workers"]), int)
        self.assertEqual(cfg, {
            "schema_version": 1,
            "runner": "manual",
            "max_workers": 1,
            "workdir": str(self.e.work.resolve()),
            "levels": {
                "high": {"provider": "claude", "model": "example-large", "effort": "high"},
                "mid": {"provider": "claude", "model": "example-medium", "effort": "medium"},
                "low": {"provider": "claude", "model": "example-small", "effort": "low"},
            },
        })
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        self.assertEqual(sorted(x.name for x in self.e.state.iterdir()), ["config.json"])  # 저장은 설정만 쓴다

    def test_existing_config_is_kept_without_replace(self):
        self.e.save()
        p = self.e.state / "config.json"
        before = p.read_bytes()
        r = self.e.run("interview", "save", "--runner", "herdr", *LEVELS, "--workdir", str(self.e.work), "--approved", ok=False)
        self.assertEqual(r.returncode, 3)
        self.assertEqual(p.read_bytes(), before)
        self.e.save("herdr", ["--replace"])
        self.assertEqual(json.loads(p.read_text())["runner"], "herdr")

    def test_bad_values_are_refused_and_nothing_written(self):
        bad = [["--high", "examplecli:example-large:high"], ["--high", "claude:example-large:turbo"],
               ["--high", "codex:example-large:high"], ["--high", "claude:<모델>:high"]]
        for b in bad:
            args = list(LEVELS)
            args[1] = b[1]
            r = self.e.run("interview", "save", "--runner", "manual", *args, "--workdir", str(self.e.work), "--approved", ok=False)
            self.assertEqual(r.returncode, 2, b)
        self.assertFalse((self.e.state / "config.json").exists())

    def test_one_provider_is_enough(self):
        e = Env(codex=True)
        self.addCleanup(e.close)
        (e.bin / "claude").unlink()
        e.run("interview", "save", "--runner", "manual", "--high", "codex:example-large:xhigh", "--med", "codex:example-medium:medium",
              "--easy", "codex:example-small:low", "--workdir", str(e.work), "--approved")


class Hierarchy(Base):
    def test_no_config_holds_without_session(self):
        r = self.e.run("assign", "--task", "T-x", ok=False)
        self.assertEqual(r.returncode, 3)
        self.assertFalse((self.e.state / "lite.db").exists())

    def test_manual_flow_applies_duplicate_report_once(self):
        tid, lead, worker = self.manual_worker()
        r1 = self.e.js("report", "--task", tid, "--state", "done", "--body", "파일 3개", env=worker)
        r2 = self.e.js("report", "--task", tid, "--state", "done", "--body", "파일 3개", env=worker)
        self.assertEqual((r1["stored"], r2["stored"], r1["msg_id"]), (True, False, r2["msg_id"]))
        msgs = self.e.js("inbox", env=lead)["messages"]
        self.assertEqual(len(msgs), 1)
        a1 = self.e.js("ack", msgs[0]["id"], env=lead)
        a2 = self.e.js("ack", msgs[0]["id"], env=lead)
        self.assertEqual((a1["applied"], a2["applied"]), (True, False))
        self.e.js("report", "--task", tid, "--state", "done", "--body", "완료", env=lead)
        m = self.e.js("inbox")["messages"]
        self.assertEqual(len(m), 1)
        self.assertFalse(self.e.js("ack", m[0]["id"])["applied"])
        t = self.e.js("status")["tasks"][0]
        self.assertEqual((t["state"], t["applied_reports"], t["unacked_messages"]), ("done", {"worker": 1, "lead": 0}, 0))
        n = self.e.db().execute("SELECT COUNT(*) FROM events WHERE kind='apply'").fetchone()[0]
        self.assertEqual(n, 1)

    def test_manual_path_is_not_auto_started(self):
        self.e.save()
        self.e.run("init")
        tid = self.e.js("task", "new", "--title", "t", "--level", "easy")["task"]
        a = self.e.js("assign", "--task", tid)
        self.assertEqual((a["mode"], a["auto_started"]), ("manual", False))
        self.assertEqual(self.e.js("status")["tasks"][0]["state"], "waiting")

    def test_lead_is_allocated_once_per_generation(self):
        tid, lead = self.manual_lead()
        r = self.e.run("assign", "--task", tid, ok=False)
        self.assertEqual(r.returncode, 2)
        n = self.e.db().execute("SELECT COUNT(*) FROM sessions WHERE role='lead'").fetchone()[0]
        self.assertEqual(n, 1)

    def test_worker_limit(self):
        tid, lead, worker = self.manual_worker()
        self.assertEqual(self.e.run("spawn", "--task", tid, env=lead, ok=False).returncode, 2)

    def test_roles_come_from_keys_not_strings(self):
        tid, lead, worker = self.manual_worker()
        for args in (("task", "new", "--title", "x", "--level", "easy"), ("assign", "--task", tid), ("spawn", "--task", tid),
                     ("answer", "--task", tid, "--text", "x"), ("stop", "--task", tid)):
            self.assertEqual(self.e.run(*args, env=worker, ok=False).returncode, 2, args)
        self.assertEqual(self.e.run("hello", env=as_(worker["COS_LITE_SESSION"], "0" * 32), ok=False).returncode, 2)
        self.assertEqual(self.e.run("hello", env=as_(lead["COS_LITE_SESSION"], worker["COS_LITE_KEY"]), ok=False).returncode, 2)
        r = self.e.run("report", "--task", tid, "--state", "done", "--body", "x", "--role", "lead", env=worker, ok=False)
        self.assertEqual(r.returncode, 2)

    def test_worker_cannot_ack_lead_mail(self):
        tid, lead, worker = self.manual_worker()
        mid = self.e.js("report", "--task", tid, "--state", "done", "--body", "x", env=worker)["msg_id"]
        self.assertEqual(self.e.run("ack", mid, env=worker, ok=False).returncode, 2)
        self.assertEqual(self.e.run("ack", mid, ok=False).returncode, 2)  # 메인도 수신자가 아니다

    def test_stale_generation_is_rejected_after_retry(self):
        tid, lead, worker = self.manual_worker()
        self.e.js("stop", "--task", tid)
        self.assertEqual(self.e.run("report", "--task", tid, "--state", "done", "--body", "x", env=worker, ok=False).returncode, 2)
        rec = self.e.js("recover")["held"]
        self.assertEqual(rec[0]["task"] if "task" in rec[0] else rec[0]["id"], tid)
        self.e.js("assign", "--task", tid, "--retry")
        self.assertEqual(self.e.run("hello", env=lead, ok=False).returncode, 2)

    def test_needs_user_question_lives_in_one_place(self):
        tid, lead, worker = self.manual_worker()
        mid = self.e.js("report", "--task", tid, "--state", "needs_user", "--body", "확인 필요",
                        "--question", "샘플 폴더만 셀까요?", env=worker)["msg_id"]
        self.e.js("ack", mid, env=lead)
        t = self.e.js("status")["tasks"][0]
        self.assertEqual((t["state"], [q["text"] for q in t["questions"]]), ("needs_user", ["샘플 폴더만 셀까요?"]))
        self.assertNotIn("question", self.e.db().execute("SELECT * FROM tasks").fetchone().keys())  # 질문은 questions에만
        self.assertEqual(self.e.run("report", "--task", tid, "--state", "needs_user", "--body", "x", env=worker, ok=False).returncode, 2)
        self.e.js("answer", "--question", t["questions"][0]["id"], "--text", "네, 샘플 폴더만")
        t = self.e.js("status")["tasks"][0]
        self.assertEqual((t["state"], [q["state"] for q in t["questions"]]), ("doing", ["answered"]))
        kinds = [m["kind"] for m in self.e.js("inbox", env=lead)["messages"]]
        self.assertEqual(kinds, ["answer"])


class Herdr(Base):
    herdr = True

    def task(self):
        self.e.save("herdr")
        self.e.run("init")
        return self.e.js("task", "new", "--title", "샘플 문서 요약", "--level", "high")["task"]

    def test_outside_herdr_holds_before_any_call(self):
        tid = self.task()
        self.e.trust_claude()
        r = self.e.run("assign", "--task", tid, ok=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("HERDR_ENV", r.stderr)
        self.assertEqual(self.e.calls(), [])
        t = self.e.js("status")["tasks"][0]
        self.assertEqual((t["state"], t["sessions"]), ("held", []))

    def test_untrusted_folder_holds(self):
        tid = self.task()
        r = self.e.run("assign", "--task", tid, env={"HERDR_ENV": "1"}, ok=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("신뢰", r.stderr)
        self.assertEqual(self.e.calls(), [])
        self.assertFalse((self.e.home / ".claude.json").exists())  # 신뢰 파일을 쓰지 않는다

    def test_auto_start_lead_then_worker(self):
        tid = self.task()
        self.e.trust_claude()
        a = self.e.js("assign", "--task", tid, env={"HERDR_ENV": "1"})
        self.assertTrue(a["auto_started"])
        calls = self.e.calls()
        self.assertTrue(calls[0].startswith("tab create --cwd"))
        self.assertIn("COS_LITE_SESSION=" + a["session"], calls[0])
        self.assertIn("--kind claude --pane w1:p9 -- --model example-large --effort high", calls[1])
        self.assertTrue(calls[2].startswith("agent prompt " + a["agent"]))
        key = re.search(r"COS_LITE_KEY=(\S+)", calls[0]).group(1)
        lead = dict(as_(a["session"], key), HERDR_ENV="1")
        self.e.js("hello", env=lead)
        w = self.e.js("spawn", "--task", tid, env=lead)
        self.assertTrue(w["auto_started"])
        self.assertEqual(len(self.e.calls()), 6)

    def test_partial_failure_holds_and_does_not_retry(self):
        tid = self.task()
        self.e.trust_claude()
        r = self.e.run("assign", "--task", tid, env={"HERDR_ENV": "1", "FAKE_FAIL": "start"}, ok=False)
        self.assertEqual(r.returncode, 4)
        self.assertEqual([c.split()[:2] for c in self.e.calls()], [["tab", "create"], ["agent", "start"]])
        t = self.e.js("status")["tasks"][0]
        self.assertEqual(t["state"], "held")
        self.assertIn("agent start", t["wait_reason"])
        self.assertEqual(t["sessions"][0]["status"], "failed")


class ReviewFindings(Base):
    """독립 리뷰가 d96c693에서 재현한 세 건."""
    herdr = True

    def two_workers(self):
        self.e.save(extra=["--max-workers", "2"])
        self.e.run("init")
        tid = self.e.js("task", "new", "--title", "둘로 나누기", "--level", "med")["task"]
        a = self.e.js("assign", "--task", tid)
        lead = as_(a["session"], key_of(a))
        self.e.js("hello", env=lead)
        ws = []
        for _ in range(2):
            w = self.e.js("spawn", "--task", tid, env=lead)
            ws.append(as_(w["session"], key_of(w)))
            self.e.js("hello", env=ws[-1])
        return tid, lead, ws

    def report_ack(self, tid, who, lead, *args):
        mid = self.e.js("report", "--task", tid, *args, env=who)["msg_id"]
        return self.e.js("ack", mid, env=lead)

    def test_reassign_done_task_keeps_done(self):
        tid, lead, worker = self.manual_worker()
        self.report_ack(tid, worker, lead, "--state", "done", "--body", "끝")
        mid = self.e.js("report", "--task", tid, "--state", "done", "--body", "완료", env=lead)["msg_id"]
        self.e.js("ack", mid)
        self.assertEqual(self.e.js("status")["tasks"][0]["state"], "done")
        cfg = self.e.state / "config.json"
        c = json.loads(cfg.read_text()); c["runner"] = "herdr"; cfg.write_text(json.dumps(c))
        for extra in ([], ["--retry"]):
            r = self.e.run("assign", "--task", tid, *extra, ok=False)  # Herdr 밖: preflight가 실패할 상황
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertEqual(self.e.js("status")["tasks"][0]["state"], "done")
        self.assertEqual(self.e.calls(), [])
        d = json.loads(self.e.run("doctor", ok=False).stdout)  # Herdr 밖의 herdr 설정은 준비 안 됨
        self.assertEqual((d["config"], d["herdr_ready"], d["ready"]), ("ok", False, False))

    def test_one_worker_done_keeps_other_worker_question(self):
        tid, lead, (a, b) = self.two_workers()
        self.report_ack(tid, a, lead, "--state", "done", "--body", "A 끝")
        self.assertEqual(self.e.js("status")["tasks"][0]["state"], "doing")  # B가 아직 일해요
        res = self.report_ack(tid, b, lead, "--state", "needs_user", "--body", "B 질문", "--question", "B 범위를 넓힐까요?")
        self.assertTrue(res["applied"], res)
        t = self.e.js("status")["tasks"][0]
        self.assertEqual(t["state"], "needs_user")
        self.assertEqual([q["text"] for q in t["questions"]], ["B 범위를 넓힐까요?"])
        # 열린 질문이나 끝나지 않은 작업자가 있으면 리드의 done은 반영하지 않아요
        mid = self.e.js("report", "--task", tid, "--state", "done", "--body", "완료", env=lead)["msg_id"]
        self.assertFalse(self.e.js("ack", mid)["applied"])
        self.assertEqual(self.e.js("status")["tasks"][0]["state"], "needs_user")

    def test_question_first_then_other_worker_done(self):
        tid, lead, (a, b) = self.two_workers()
        self.report_ack(tid, b, lead, "--state", "needs_user", "--body", "B 질문", "--question", "B 범위를 넓힐까요?")
        res = self.report_ack(tid, a, lead, "--state", "done", "--body", "A 끝")
        self.assertEqual((res["applied"], res["state"]), (True, "needs_user"))
        t = self.e.js("status")["tasks"][0]
        self.assertEqual([(q["text"], q["state"]) for q in t["questions"]], [("B 범위를 넓힐까요?", "open")])
        self.e.js("answer", "--question", t["questions"][0]["id"], "--text", "네")
        self.assertEqual(self.e.js("status")["tasks"][0]["state"], "doing")  # B가 아직 끝나지 않았어요
        self.report_ack(tid, b, lead, "--state", "done", "--body", "B 끝")
        self.assertEqual(self.e.js("status")["tasks"][0]["state"], "done")

    def test_same_prefix_msg_ids_keep_two_questions(self):
        """recheck-1c8feda: 접두사가 같은 두 msg_id가 질문 하나로 합쳐지면 안 돼요. 옛 형식 질문 ID도 그대로 읽혀요."""
        tid, lead, (a, b) = self.two_workers()
        r1 = self.report_ack(tid, a, lead, "--state", "needs_user", "--body", "A", "--question", "A 폴더만?", "--msg-id", "task-question-1")
        r2 = self.report_ack(tid, b, lead, "--state", "needs_user", "--body", "B", "--question", "B 숨김도?", "--msg-id", "task-question-2")
        self.assertEqual((r1["applied"], r2["applied"]), (True, True))
        qs = self.e.js("status")["tasks"][0]["questions"]
        self.assertEqual([(q["id"], q["text"]) for q in qs], [("Q-task-question-1", "A 폴더만?"), ("Q-task-question-2", "B 숨김도?")])
        for q in qs:  # 같은 답을 두 질문에, 그리고 재시도
            self.assertTrue(self.e.js("answer", "--question", q["id"], "--text", "네")["stored"])
            self.assertFalse(self.e.js("answer", "--question", q["id"], "--text", "네")["stored"])
        self.assertEqual(len([m for m in self.e.js("inbox", env=lead)["messages"] if m["kind"] == "answer"]), 2)
        self.assertEqual(self.e.js("status")["tasks"][0]["state"], "doing")
        # 옛 형식(잘린 ID) 질문이 남은 DB: 새 보고의 질문 ID와 부딪히면 질문도 ack도 남기지 않아요
        con = self.e.db()
        con.execute("UPDATE questions SET id='Q-task-questio' WHERE id='Q-task-question-1'")
        con.commit()
        con.close()
        self.assertEqual(self.e.js("status")["tasks"][0]["questions"][0]["id"], "Q-task-questio")
        self.assertFalse(self.e.js("answer", "--question", "Q-task-questio", "--text", "네")["stored"])
        mid = self.e.js("report", "--task", tid, "--state", "needs_user", "--body", "A2", "--question", "A 다시?",
                        "--msg-id", "task-questio", env=a)["msg_id"]
        r = self.e.run("ack", mid, env=lead, ok=False)
        self.assertEqual(r.returncode, 2, r.stderr)
        con = self.e.db()
        self.assertIsNone(con.execute("SELECT acked_at FROM inbox WHERE id=?", (mid,)).fetchone()[0])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM events WHERE id=?", (f"apply:{mid}",)).fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT report_state FROM sessions WHERE id=?", (a["COS_LITE_SESSION"],)).fetchone()[0], "doing")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 2)
        con.close()

    def test_answer_ids_never_collide_with_report_ids(self):
        """재검토: 보고 --msg-id ans-Q-sample 뒤에 질문 sample에 답해도 답이 리드에게 가야 해요."""
        tid, lead, (a, b) = self.two_workers()
        answers = lambda: [m for m in self.e.js("inbox", "--all", env=lead)["messages"] if m["kind"] == "answer"]
        self.report_ack(tid, b, lead, "--state", "doing", "--body", "보통 보고", "--msg-id", "ans-Q-sample")
        self.report_ack(tid, a, lead, "--state", "needs_user", "--body", "A", "--question", "A 폴더만?", "--msg-id", "sample")
        r = self.e.js("answer", "--question", "Q-sample", "--text", "네")
        self.assertEqual((r["stored"], r["state"]), (True, "doing"))
        self.assertEqual([(m["id"], m["body"]) for m in answers()], [("answer:Q-sample", "네")])
        ids = [m["id"] for m in self.e.js("inbox", "--all", env=lead)["messages"]]
        self.assertIn("ans-Q-sample", ids)  # 예전 보고 ID와 공존
        self.assertFalse(self.e.js("answer", "--question", "Q-sample", "--text", "네")["stored"])  # 재시도
        self.assertEqual(len(answers()), 1)
        # 새 예약 앞부분은 보고 ID로 쓸 수 없어요
        r = self.e.run("report", "--task", tid, "--state", "doing", "--body", "x", "--msg-id", "answer:Q-x", env=b, ok=False)
        self.assertEqual(r.returncode, 2)
        # 1c8feda 형식(ans-) 답이 있는 질문의 재시도도 그대로예요
        con = self.e.db()
        con.execute("UPDATE inbox SET id='ans-Q-old' WHERE id='answer:Q-sample'")
        con.commit()
        con.close()
        self.assertFalse(self.e.js("answer", "--question", "Q-sample", "--text", "네")["stored"])
        self.assertEqual(self.e.run("answer", "--question", "Q-sample", "--text", "아니요", ok=False).returncode, 2)
        self.assertEqual(len(answers()), 1)
        # 예전 DB에 새 답 ID와 같은 보고가 이미 있으면: 성공·복귀 없이 원자적으로 보류
        self.report_ack(tid, a, lead, "--state", "needs_user", "--body", "A2", "--question", "A 다시?", "--msg-id", "s2")
        con = self.e.db()
        con.execute("INSERT INTO inbox(id,task_id,sender,recipient,generation,kind,state,body,created_at)"
                    " SELECT 'answer:Q-s2',task_id,sender,recipient,generation,'report','doing','옛 보고',created_at FROM inbox WHERE id='s2'")
        con.commit()
        con.close()
        for _ in range(2):
            r = self.e.run("answer", "--question", "Q-s2", "--text", "네", ok=False)
            self.assertEqual(r.returncode, 3, r.stderr)
        t = self.e.js("status")["tasks"][0]
        self.assertEqual(t["state"], "needs_user")
        self.assertEqual([q["state"] for q in t["questions"] if q["id"] == "Q-s2"], ["open"])
        con = self.e.db()
        self.assertEqual(con.execute("SELECT report_state FROM sessions WHERE id=?", (a["COS_LITE_SESSION"],)).fetchone()[0], "needs_user")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM events WHERE id='answer:Q-s2'").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT kind FROM inbox WHERE id='answer:Q-s2'").fetchone()[0], "report")
        con.close()
        self.assertEqual(len(answers()), 1)

    def test_reused_msg_id_with_other_content_is_refused(self):
        """같은 발신자·같은 --msg-id: 같은 입력만 재시도(stored false), 다른 입력은 종료 2이고 원래 보고는 그대로예요."""
        tid, lead, worker = self.manual_worker()
        base = ["--task", tid, "--state", "doing", "--body", "절반", "--msg-id", "w-1"]
        self.assertTrue(self.e.js("report", *base, env=worker)["stored"])
        self.assertFalse(self.e.js("report", *base, env=worker)["stored"])
        for other in (["--task", tid, "--state", "doing", "--body", "다른 본문", "--msg-id", "w-1"],
                      ["--task", tid, "--state", "done", "--body", "절반", "--msg-id", "w-1"],
                      ["--task", tid, "--state", "waiting", "--reason", "대기", "--body", "절반", "--msg-id", "w-1"],
                      ["--task", tid, "--state", "needs_user", "--question", "할까요?", "--body", "절반", "--msg-id", "w-1"]):
            r = self.e.run("report", *other, env=worker, ok=False)
            self.assertEqual(r.returncode, 2, other)
        row = self.e.db().execute("SELECT state, body, reason, question FROM inbox WHERE id='w-1'").fetchone()
        self.assertEqual(tuple(row), ("doing", "절반", None, None))
        # 다른 작업·세대: 2세대 작업자가 1세대 ID를 다시 쓰면 거절
        self.e.js("stop", "--task", tid)
        a2 = self.e.js("assign", "--task", tid, "--retry")
        lead2 = as_(a2["session"], key_of(a2))
        self.e.js("hello", env=lead2)
        r = self.e.run("report", "--task", tid, "--state", "doing", "--body", "절반", "--msg-id", "w-1", env=lead2, ok=False)
        self.assertEqual(r.returncode, 2)  # 다른 세션(2세대 리드)의 ID

    def test_answers_bind_to_question_ids(self):
        tid, lead, (a, b) = self.two_workers()
        self.report_ack(tid, a, lead, "--state", "needs_user", "--body", "A", "--question", "A 폴더만 셀까요?")
        self.report_ack(tid, b, lead, "--state", "needs_user", "--body", "B", "--question", "B 숨김 파일도 셀까요?")
        qs = self.e.js("status")["tasks"][0]["questions"]
        self.assertEqual(len(qs), 2)
        self.assertEqual(self.e.run("answer", "--task", tid, "--text", "네", ok=False).returncode, 2)  # 질문 ID 없음
        r1 = self.e.js("answer", "--question", qs[0]["id"], "--text", "네")
        r1b = self.e.js("answer", "--question", qs[0]["id"], "--text", "네")
        self.assertEqual((r1["stored"], r1b["stored"]), (True, False))  # 같은 질문 재시도만 멱등
        self.assertEqual(self.e.run("answer", "--question", qs[0]["id"], "--text", "아니요", ok=False).returncode, 2)
        self.assertEqual(self.e.js("status")["tasks"][0]["state"], "needs_user")  # B 질문이 남아요
        r2 = self.e.js("answer", "--question", qs[1]["id"], "--text", "네")
        self.assertTrue(r2["stored"])
        t = self.e.js("status")["tasks"][0]
        self.assertEqual((t["state"], [q["state"] for q in t["questions"]]), ("doing", ["answered", "answered"]))
        bodies = [m for m in self.e.js("inbox", env=lead)["messages"] if m["kind"] == "answer"]
        self.assertEqual(len(bodies), 2)


class Races(Base):
    """늦게 끝난 지난 세대의 시작 실패와 호스트 실패 기록."""
    herdr = True

    def ready(self):
        self.e.save("herdr")
        self.e.run("init")
        self.e.trust_claude()
        return self.e.js("task", "new", "--title", "샘플 문서 요약", "--level", "high")["task"]

    def test_late_failure_of_old_generation_keeps_new_generation(self):
        tid = self.ready()
        hook = self.e.dir / "race.sh"
        # 1세대 tab create가 끝나기 전에 메인이 stop → retry로 2세대를 만든다. 그 뒤 1세대 호출이 실패한다.
        hook.write_text(f'"{sys.executable}" "{CLI}" stop --task {tid} && "{sys.executable}" "{CLI}" assign --task {tid} --retry\n')
        r = self.e.run("assign", "--task", tid, env={"HERDR_ENV": "1", "FAKE_RACE": str(hook)}, ok=False)
        self.assertEqual(r.returncode, 4, r.stderr)
        t = self.e.js("status")["tasks"][0]
        self.assertEqual((t["generation"], t["state"], t["wait_reason"]), (2, "waiting", "리드 시작 대기"))
        self.assertIn("현재 작업 상태는 바꾸지 않았어요", r.stderr)
        st = {s["id"]: s["status"] for s in t["sessions"]}
        self.assertEqual(st, {f"{tid}.g1.lead": "stopped", f"{tid}.g2.lead": "allocated"})
        handle = self.e.db().execute("SELECT handle FROM sessions WHERE id=?", (f"{tid}.g1.lead",)).fetchone()[0]
        self.assertIsNone(handle)

    def test_host_failure_never_records_raw_output(self):
        tid = self.ready()
        r = self.e.run("assign", "--task", tid, env={"HERDR_ENV": "1", "FAKE_FAIL": "tab"}, ok=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("tab create: 종료 코드 1", r.stderr)
        dump = "\n".join(self.e.db().iterdump())
        for leak in ("FAKE-STDERR-MARK", "COS_LITE_KEY"):
            self.assertNotIn(leak, r.stderr + r.stdout + dump)

    def test_timeout_with_fake_key_leaks_nowhere(self):
        """가상 키를 실은 시간 초과 예외. 상태·이벤트·출력·recap 어디에도 키가 없어야 한다."""
        import contextlib
        import io
        import cos_lite
        tid = self.ready()
        fake = "FAKEKEY0123456789abcdef"
        env = dict(self.e.base, HERDR_ENV="1")
        old_env, old_run, old_key = dict(os.environ), cos_lite.subprocess.run, cos_lite.st.new_key

        def boom(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout", 90), output=f"out {fake}", stderr=f"err {fake}")
        out, err = io.StringIO(), io.StringIO()
        try:
            os.environ.clear()
            os.environ.update(env)
            cos_lite.subprocess.run, cos_lite.st.new_key = boom, lambda: fake
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cos_lite.main(["assign", "--task", tid])
        finally:
            cos_lite.subprocess.run, cos_lite.st.new_key = old_run, old_key
            os.environ.clear()
            os.environ.update(old_env)
        self.assertEqual(code, 4)
        self.assertIn("시간 초과", err.getvalue())
        recap = subprocess.run([sys.executable, str(SKILL.parent / "chief-recap" / "scripts" / "recap.py"), "--json"],
                               capture_output=True, text=True, env=self.e.base, timeout=60)
        self.assertEqual(recap.returncode, 0, recap.stderr)
        status = self.e.run("status").stdout
        dump = "\n".join(self.e.db().iterdump())
        for text in (out.getvalue(), err.getvalue(), recap.stdout, recap.stderr, status, dump):
            self.assertNotIn(fake, text)
        self.assertIn("시간 초과", status)


class Trust(unittest.TestCase):
    def test_codex_trust_with_and_without_tomllib(self):
        import cos_lite
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / ".codex").mkdir()
        wd = d / "work"
        (d / ".codex" / "config.toml").write_text(f'[projects."{wd}"]\ntrust_level = "trusted"\n\n[projects."/x"]\ntrust_level = "untrusted"\n')
        old, saved = os.environ.get("HOME"), cos_lite.tomllib
        os.environ["HOME"] = str(d)
        try:
            for lib in (saved, None):
                cos_lite.tomllib = lib
                self.assertTrue(cos_lite.trusted("codex", wd))
                self.assertFalse(cos_lite.trusted("codex", Path("/x")))
                self.assertFalse(cos_lite.trusted("codex", d / "other"))
        finally:
            cos_lite.tomllib = saved
            os.environ["HOME"] = old


class Boundaries(unittest.TestCase):
    def test_no_operational_paths_or_model_pins_in_code(self):
        for f in (SKILL / "scripts").glob("*.py"):
            s = f.read_text(encoding="utf-8")
            self.assertNotIn(".chief-of-staff/", s.replace(".chief-of-staff-lite", ""), f)
            self.assertFalse(re.search(r"launchctl|hooks\.json|--dangerously|bypass", s), f)


if __name__ == "__main__":
    unittest.main(verbosity=1)
