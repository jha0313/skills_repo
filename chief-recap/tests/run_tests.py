#!/usr/bin/env python3
"""chief-recap 회귀 시험. 옆의 chief-of-staff-lite CLI로 임시 DB를 만든 뒤 읽기만 하는지 본다.

  python3 tests/run_tests.py
  python3 tests/run_tests.py --make-fixture   # evals/fixtures/recap-sample/sample-state.sql을 다시 만든다(가상 값)
"""
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
RECAP = SKILL / "scripts" / "recap.py"
LITE = SKILL.parent / "chief-of-staff-lite" / "scripts"
FIXTURE = SKILL / "evals" / "fixtures" / "recap-sample" / "sample-state.sql"
sys.dont_write_bytecode = True
ASK = "테스트 환경만 대상으로 할까요?"
LEVELS = ["--high", "claude:example-large:high", "--med", "claude:example-medium:medium", "--easy", "claude:example-small:low"]


def make_fixture(state):
    """가상 작업 세 건(T-doing·T-wait·T-ask)과 끝난 작업 한 건. 시각을 고정해 내용이 늘 같다."""
    sys.path.insert(0, str(LITE))
    import lite_store as st
    if state.exists():
        shutil.rmtree(state)
    con = st.init(state)
    (state / "main.key").unlink()  # fixture에는 키를 두지 않는다
    t0 = "2026-12-17T00:00:00Z"
    rows = [("T-doing", "샘플 파일 세기", "mid", "doing", None),
            ("T-wait", "샘플 문서 요약", "low", "waiting", "T-doing 결과를 기다려요"),
            ("T-ask", "샘플 배포 범위 정리", "high", "needs_user", None),
            ("T-done", "샘플 목록 만들기", "low", "done", None)]
    with st.tx(con):
        con.execute("UPDATE sessions SET key_hash=?, created_at=? WHERE role='main'", ("0" * 64, t0))  # 무작위 값 대신 가상 값
        for i, (tid, title, lv, state_, reason) in enumerate(rows):
            con.execute("INSERT INTO tasks VALUES(?,?,?,?,?,1,?,?)", (tid, title, lv, state_, reason, f"2026-12-17T00:0{i}:00Z", t0))
            con.execute("INSERT INTO sessions(id,task_id,role,generation,parent_id,host,status,handle,key_hash,created_at)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?)", (f"{tid}.g1.lead", tid, "lead", 1, "main", "manual",
                                                        "live" if state_ != "done" else "stopped", "manual", "0" * 64, t0))
        con.execute("INSERT INTO inbox(id,task_id,sender,recipient,generation,kind,state,body,created_at)"
                    " VALUES('m-sample','T-doing','T-doing.g1.lead','main',1,'report','doing','절반 셌어요',?)", (t0,))
        con.execute("INSERT INTO inbox(id,task_id,sender,recipient,generation,kind,state,question,body,created_at,acked_at)"
                    " VALUES('m-ask','T-ask','T-ask.g1.lead','main',1,'report','needs_user',?,'범위 확인',?,?)", (ASK, t0, t0))
        con.execute("UPDATE sessions SET report_state='needs_user' WHERE id='T-ask.g1.lead'")
        con.execute("INSERT INTO questions(id,task_id,generation,asked_by,msg_id,text,state,created_at)"
                    " VALUES('Q-sample','T-ask',1,'T-ask.g1.lead','m-ask',?,'open',?)", (ASK, t0))
    con.close()
    os.chmod(state / "lite.db", 0o644)


def sample_sql(tmp):
    """lite 스키마로 만든 표본 DB를 SQL 글로 내보낸다. 바이너리 DB를 저장소에 두지 않는다."""
    make_fixture(tmp)
    con = sqlite3.connect(tmp / "lite.db")
    try:
        return "\n".join(con.iterdump()) + "\n"
    finally:
        con.close()


class Env:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp())
        self.home, self.work, self.bin = (self.dir / n for n in ("home", "work", "bin"))
        for p in (self.home, self.work, self.bin):
            p.mkdir()
        c = self.bin / "claude"
        c.write_text("#!/bin/sh\nexit 0\n")
        c.chmod(c.stat().st_mode | stat.S_IXUSR)
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin"}

    def lite(self, *args, env=None):
        r = subprocess.run([sys.executable, str(LITE / "cos_lite.py"), *args], capture_output=True, text=True,
                           env=dict(self.env, **(env or {})), cwd=self.work, timeout=60)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    def recap(self, *args, env=None):
        return subprocess.run([sys.executable, str(RECAP), *args], capture_output=True, text=True,
                              env=dict(self.env, **(env or {})), cwd=self.work, timeout=60)


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Recap(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(shutil.rmtree, self.e.dir, True)

    def test_missing_db_is_an_error_not_zero(self):
        r = self.e.recap()
        self.assertEqual(r.returncode, 3)
        self.assertIn("0건이 아니에요", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_schema_mismatch_is_an_error(self):
        state = self.e.home / ".chief-of-staff-lite"
        state.mkdir()
        con = sqlite3.connect(state / "lite.db")
        con.execute("CREATE TABLE meta(key TEXT, value TEXT)")
        con.execute("INSERT INTO meta VALUES('schema_version','9')")
        con.commit()
        con.close()
        self.assertEqual(self.e.recap().returncode, 3)

    def test_real_flow_three_states_and_read_only(self):
        e = self.e
        e.lite("interview", "save", "--runner", "manual", *LEVELS, "--workdir", str(e.work), "--approved")
        e.lite("init")
        ids = [e.lite("task", "new", "--title", t, "--level", "med")["task"] for t in ("하는 일", "대기", "질문")]
        envs = []
        for tid in ids[:3]:
            a = e.lite("assign", "--task", tid)
            key = a["steps"][1].split("COS_LITE_KEY=")[1].split()[0]
            envs.append({"COS_LITE_SESSION": a["session"], "COS_LITE_KEY": key})
        e.lite("hello", env=envs[0])
        e.lite("hello", env=envs[2])
        m = e.lite("report", "--task", ids[2], "--state", "needs_user", "--body", "확인", "--question", "샘플만 할까요?", env=envs[2])
        e.lite("ack", m["msg_id"])
        db = e.home / ".chief-of-staff-lite" / "lite.db"
        before = digest(db)
        r = e.recap("--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        g = json.loads(r.stdout)["groups"]
        self.assertEqual([i["task"] for i in g["하는 일"]], [ids[0]])
        self.assertEqual([i["task"] for i in g["대기 중"]], [ids[1]])
        self.assertEqual([(i["task"], i["question"]) for i in g["내 답 기다림"]], [(ids[2], "샘플만 할까요?")])
        self.assertEqual(digest(db), before)
        self.assertEqual(sorted(p.name for p in db.parent.iterdir() if p.name.startswith("lite.db")), ["lite.db"])

    def sample(self, *args):
        r = subprocess.run([sys.executable, str(FIXTURE.parent / "sample_state.py"), *args], capture_output=True, text=True,
                           env=self.e.env, cwd=self.e.work, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_sample_fixture_with_real_recap_command(self):
        before_cwd = sorted(p.name for p in self.e.work.iterdir())
        prep = self.sample("prepare")
        r = self.e.recap("--home", prep["state"])
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertIn("## 하는 일 (1)\n- T-doing", out)
        self.assertIn("## 대기 중 (1)\n- T-wait", out)
        self.assertIn("## 내 답 기다림 (1)\n- T-ask · 샘플 배포 범위 정리 — 테스트 환경만 대상으로 할까요?", out)
        self.assertEqual(out.count("T-ask"), 1)
        self.assertIn("끝난 작업 1건", out)
        fin = self.sample("finish", prep["state"])
        self.assertEqual(prep["db_sha256"], fin["db_sha256"])  # 읽기 전용
        self.assertEqual(fin["files"], [".chief-recap-sample", "lite.db"])  # WAL·SHM 없음
        self.assertTrue(fin["removed"])
        self.assertFalse(str(self.e.work) in prep["state"])  # 수집 경로 밖
        self.assertEqual(sorted(p.name for p in self.e.work.iterdir()), before_cwd)

    def test_sample_finish_refuses_other_folders(self):
        other = self.e.dir / "keep"
        other.mkdir()
        r = subprocess.run([sys.executable, str(FIXTURE.parent / "sample_state.py"), "finish", str(other)],
                           capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(other.exists())

    def test_herdr_session_unknown_is_not_hidden(self):
        state = self.e.dir / "lite-state"
        make_fixture(state)
        con = sqlite3.connect(state / "lite.db")
        con.execute("UPDATE sessions SET host='herdr', handle='w1:t1 w1:p1 t-doing-g1-lead' WHERE task_id='T-doing'")
        con.commit()
        con.close()
        g = json.loads(self.e.recap("--home", str(state), "--json").stdout)["groups"]
        self.assertEqual(g["하는 일"][0]["sessions"][0]["herdr"], "확인 안 함(--herdr 없음)")
        g = json.loads(self.e.recap("--home", str(state), "--json", "--herdr").stdout)["groups"]
        self.assertEqual(g["하는 일"][0]["sessions"][0]["herdr"], "세션 확인 못 함")

    def test_committed_sample_matches_lite_schema_builder(self):
        def dump(con):
            schema = sorted(r for r in con.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
            rows = {name: sorted(con.execute(f'SELECT * FROM "{name}"').fetchall()) for (kind, name, _sql) in schema if kind == "table"}
            assert rows["tasks"] and rows["sessions"], "표본에 행이 없어요"
            return schema, rows
        built = sqlite3.connect(":memory:")
        built.executescript(sample_sql(self.e.dir / "lite-state"))
        committed = sqlite3.connect(":memory:")
        committed.executescript(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(dump(committed), dump(built))
        self.assertNotIn("main.key", FIXTURE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    if "--make-fixture" in sys.argv:
        tmp = Path(tempfile.mkdtemp())
        try:
            FIXTURE.parent.mkdir(parents=True, exist_ok=True)
            FIXTURE.write_text(sample_sql(tmp / "lite-state"), encoding="utf-8")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        print(FIXTURE, digest(FIXTURE))
    else:
        unittest.main(verbosity=1)
