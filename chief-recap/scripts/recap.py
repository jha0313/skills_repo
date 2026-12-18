#!/usr/bin/env python3
"""chief-recap: chief-of-staff-lite의 같은 DB와 inbox를 읽기만 해서 세 상태로 보인다. 표준 라이브러리만 쓴다.

  python3 recap.py                  # 하는 일 · 대기 중 · 내 답 기다림
  python3 recap.py --json           # 같은 내용을 JSON으로
  python3 recap.py --herdr          # Herdr 안이면 세션 상태도 확인(읽기만)

상태 폴더는 --home, COS_LITE_HOME, ~/.chief-of-staff-lite 순서로 정한다.
종료 코드: 0 성공, 3 DB 없음·읽기 실패·스키마 불일치(0건으로 보이지 않는다).
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

SCHEMA_VERSION = "1"
DOING, WAITING, ASK = "하는 일", "대기 중", "내 답 기다림"
GROUP = {"doing": DOING, "planned": WAITING, "waiting": WAITING, "held": WAITING, "needs_user": ASK}


def home(arg):
    return Path(arg or os.environ.get("COS_LITE_HOME") or Path.home() / ".chief-of-staff-lite").expanduser().resolve()


def read(h):
    db = h / "lite.db"
    if not db.is_file():
        raise RuntimeError(f"DB를 찾지 못했어요: {db}. 작업 상태를 읽지 못했어요(0건이 아니에요).")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        ver = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if ver is None or ver["value"] != SCHEMA_VERSION:
            raise RuntimeError(f"DB 스키마가 {SCHEMA_VERSION}이 아니에요. 읽지 않았어요.")
        tasks = [dict(t) for t in con.execute("SELECT * FROM tasks ORDER BY created_at")]
        for t in tasks:
            t["sessions"] = [dict(s) for s in con.execute(
                "SELECT id, role, status, host, handle FROM sessions WHERE task_id=? AND generation=? ORDER BY created_at",
                (t["id"], t["generation"]))]
            t["questions"] = [dict(q) for q in con.execute(
                "SELECT id, text FROM questions WHERE task_id=? AND generation=? AND state='open' ORDER BY rowid", (t["id"], t["generation"]))]
            t["unacked"] = con.execute("SELECT COUNT(*) FROM inbox WHERE task_id=? AND acked_at IS NULL", (t["id"],)).fetchone()[0]
        return tasks
    except sqlite3.Error as e:
        raise RuntimeError(f"DB를 읽지 못했어요: {e}")
    finally:
        con.close()


def herdr_state(handle):
    """세션 상태를 Herdr에서 읽는다. 실패는 None(확인 못 함)."""
    name = (handle or "").split()[-1:] or [""]
    if not name[0] or name[0] == "manual":
        return None
    try:
        r = subprocess.run(["herdr", "agent", "get", name[0]], capture_output=True, text=True, timeout=15)
        if r.returncode:
            return None
        res = json.loads(r.stdout).get("result") or {}
        agent = res.get("agent") if isinstance(res.get("agent"), dict) else res
        return agent.get("agent_status") or None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def build(tasks, check_herdr):
    groups = {DOING: [], WAITING: [], ASK: []}
    done = 0
    can = check_herdr and shutil.which("herdr") and os.environ.get("HERDR_ENV") == "1"
    for t in tasks:
        if t["state"] == "done":
            done += 1
            continue
        item = {"task": t["id"], "title": t["title"], "state": t["state"], "unacked": t["unacked"]}
        if t["state"] == "needs_user":
            item["questions"] = t["questions"]
            item["question"] = " / ".join(q["text"] for q in t["questions"])
        elif t["wait_reason"]:
            item["reason"] = t["wait_reason"]
        live = [s for s in t["sessions"] if s["status"] in ("allocated", "live")]
        item["sessions"] = []
        for s in live:
            seen = {"id": s["id"], "role": s["role"], "host": s["host"], "status": s["status"]}
            if s["host"] == "herdr":
                if not check_herdr:
                    seen["herdr"] = "확인 안 함(--herdr 없음)"
                else:
                    seen["herdr"] = (herdr_state(s["handle"]) if can else None) or "세션 확인 못 함"
            item["sessions"].append(seen)
        groups[GROUP[t["state"]]].append(item)
    return {"groups": groups, "done": done}


def text(rep):
    lines = []
    for g in (DOING, WAITING, ASK):
        items = rep["groups"][g]
        lines.append(f"## {g} ({len(items)})")
        for i in items:
            extra = i.get("question") or i.get("reason") or ""
            who = ", ".join(f"{s['role']} {s.get('herdr', s['status'])}" for s in i["sessions"]) or "세션 없음"
            lines.append(f"- {i['task']} · {i['title']}" + (f" — {extra}" if extra else "") + f" · {who}"
                         + (f" · 안 읽은 보고 {i['unacked']}" if i["unacked"] else "")
                         + ("".join(f" · 질문 ID {q['id']}" for q in i.get("questions", []))))
        if not items:
            lines.append("- 없음")
    lines.append(f"끝난 작업 {rep['done']}건")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--herdr", action="store_true", help="Herdr 안이면 세션 상태를 읽어 덧붙인다")
    a = ap.parse_args(argv)
    try:
        rep = build(read(home(a.home)), a.herdr)
    except RuntimeError as e:
        print(f"recap: {e}", file=sys.stderr)
        return 3
    print(json.dumps(rep, ensure_ascii=False, indent=2) if a.json else text(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
