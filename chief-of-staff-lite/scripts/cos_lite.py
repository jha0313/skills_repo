#!/usr/bin/env python3
"""chief-of-staff-lite: 메인 → 리드 → 작업자 위임과 로컬 트래커·inbox. 표준 라이브러리만 쓴다.

  python3 cos_lite.py doctor                         # 준비 상태(읽기만)
  python3 cos_lite.py interview detect               # 설치된 CLI·Herdr와 추천(읽기만)
  python3 cos_lite.py interview save --approved ...  # 사람이 승인한 값을 저장
  python3 cos_lite.py task new --title T --level med # 메인만
  python3 cos_lite.py assign --task ID               # 메인 → 리드
  python3 cos_lite.py spawn --task ID                # 리드 → 작업자
  python3 cos_lite.py hello | report | inbox | ack   # 리드·작업자
  python3 cos_lite.py answer | stop | recover | status

종료 코드: 0 성공, 2 잘못된 입력·권한 없음, 3 안전 보류(설정·호스트·신뢰), 4 호스트 시작 실패(작업은 보류로 남김).
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.9·3.10
    tomllib = None
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lite_store as st  # noqa: E402
from lite_store import LiteError  # noqa: E402

SCRIPT = Path(__file__).resolve()
ANSWER_PREFIX = "answer:"  # 사용자 답 메시지 ID 전용
NAME_RX = re.compile(r"[a-z][a-z0-9_-]{0,31}")


def out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


# ---------- 누가 부르나 ----------

def caller(con, h):
    """환경 변수의 세션 키가 있으면 그 세션, 없으면 상태 폴더의 main.key로 메인. 역할 문자열은 받지 않는다."""
    sid = os.environ.get("COS_LITE_SESSION")
    if sid:
        row = con.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not st.verify(row, os.environ.get("COS_LITE_KEY")):
            raise LiteError("세션 키가 맞지 않아요. 등록된 세션만 이 명령을 쓸 수 있어요.")
        if row["status"] in ("failed", "stopped"):
            raise LiteError(f"이 세션은 {row['status']} 상태예요. 메인에게 다시 배정을 요청하세요.")
        return row
    try:
        key = (h / "main.key").read_text(encoding="utf-8").strip()
    except OSError:
        raise LiteError("메인 키를 읽지 못했어요. init을 먼저 실행하세요.", 3)
    row = con.execute("SELECT * FROM sessions WHERE role='main'").fetchone()
    if not st.verify(row, key):
        raise LiteError("메인 키가 DB와 맞지 않아요.", 3)
    return row


def need(row, *roles):
    if row["role"] not in roles:
        raise LiteError(f"{row['role']}은 이 명령을 쓸 수 없어요(허용: {'·'.join(roles)}).")


def task_of(con, tid):
    t = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if t is None:
        raise LiteError(f"작업 {tid}이 없어요.")
    return t


def current(con, row, tid, closed=("held", "done")):
    """리드·작업자가 자기 작업의 현재 세대인지 확인한다."""
    if row["task_id"] != tid:
        raise LiteError("다른 작업의 세션이에요.")
    t = task_of(con, tid)
    if row["generation"] != t["generation"]:
        raise LiteError(f"지난 세대({row['generation']}) 세션이에요. 현재 세대는 {t['generation']}이에요.")
    if t["state"] in closed:
        raise LiteError(f"작업이 {t['state']} 상태라 받을 수 없어요.")
    return t


def event(con, eid, tid, kind, actor, detail=""):
    con.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)", (eid, tid, kind, actor, detail, st.now()))


def hold(con, tid, reason, gen, actor="main"):
    """같은 세대이고 배정할 수 있는 상태(planned·held)일 때만 보류한다. done은 덮지 않는다."""
    with st.tx(con):
        cur = con.execute("UPDATE tasks SET state='held', wait_reason=?, updated_at=? WHERE id=? AND generation=? AND state IN ('planned','held')",
                          (reason, st.now(), tid, gen))
        if cur.rowcount:
            event(con, f"hold:{tid}:{st.new_key()[:8]}", tid, "held", actor, reason)
        return cur.rowcount == 1


def recompute(con, t):
    """현재 세대의 세션 보고와 열린 질문으로 작업 상태를 다시 정한다. tx 안에서 부르고 held·done이면 바꾸지 않는다."""
    if t["state"] in ("held", "done"):
        return t["state"]
    gen = t["generation"]
    active = con.execute("SELECT role, report_state, report_reason FROM sessions WHERE task_id=? AND generation=?"
                         " AND status IN ('allocated','live') ORDER BY created_at", (t["id"], gen)).fetchall()
    workers = [s for s in active if s["role"] == "worker"]
    lead_done = any(s["role"] == "lead" and s["report_state"] == "done" for s in active)
    open_q = con.execute("SELECT COUNT(*) FROM questions WHERE task_id=? AND generation=? AND state='open'", (t["id"], gen)).fetchone()[0]
    waiting = [s["report_reason"] for s in active if s["report_state"] == "waiting"]
    reason = None
    if open_q:
        state = "needs_user"
    elif all(s["report_state"] == "done" for s in workers) and (workers or lead_done):
        state = "done"
    elif waiting:
        state, reason = "waiting", waiting[0]
    else:
        state = "doing"
    con.execute("UPDATE tasks SET state=?, wait_reason=?, updated_at=? WHERE id=?", (state, reason, st.now(), t["id"]))
    return state


# ---------- 호스트 ----------

def trusted(provider, wd):
    """공급자 CLI가 그 폴더를 신뢰했는지 읽기만 한다. 모르면 False(보류). 정확한 경로만 본다."""
    try:
        if provider == "claude":
            d = json.loads((Path.home() / ".claude.json").read_text(encoding="utf-8"))
            return (d.get("projects", {}).get(str(wd)) or {}).get("hasTrustDialogAccepted") is True
        if provider == "codex":
            text = (Path.home() / ".codex" / "config.toml").read_text(encoding="utf-8")
            if tomllib:
                d = tomllib.loads(text)
                return (d.get("projects", {}).get(str(wd)) or {}).get("trust_level") == "trusted"
            m = re.search(r'^\[projects\.' + re.escape(json.dumps(str(wd))) + r'\]\s*$(.*?)(?=^\[|\Z)', text, re.M | re.S)
            return bool(m and re.search(r'^\s*trust_level\s*=\s*"trusted"\s*$', m.group(1), re.M))
    except (OSError, ValueError):  # TOMLDecodeError는 ValueError다
        return False
    return False


def launch_args(level):
    if level["provider"] == "claude":
        return ["--model", level["model"], "--effort", level["effort"]]
    return ["-m", level["model"], "-c", f'model_reasoning_effort="{level["effort"]}"']


def preflight(h, cfg, task):
    """시작 전 보류 사유 목록."""
    errs = st.check_config(cfg)
    if errs:
        return errs
    wd = st.workdir(h, cfg)
    if not wd.is_dir():
        errs.append(f"작업 폴더가 없어요: {wd}")
    if cfg["runner"] == "herdr":
        if os.environ.get("HERDR_ENV") != "1":
            errs.append("Herdr 창 안이 아니에요(HERDR_ENV=1 아님). 자동 시작을 보류해요. 수동 경로는 runner manual이에요.")
        if not shutil.which("herdr"):
            errs.append("herdr 명령이 없어요.")
        prov = cfg["levels"][task["level"]]["provider"]
        if not trusted(prov, wd):
            errs.append(f"{prov}가 작업 폴더를 신뢰했는지 확인하지 못했어요. 사람이 그 폴더에서 {prov}를 한 번 열어 신뢰를 직접 확인하세요.")
    return errs


def herdr(*args):
    """실패는 정해진 문장만 낸다. 인자·stderr에는 세션 키가 있을 수 있어 담지 않는다."""
    r = subprocess.run(["herdr", *args], capture_output=True, text=True, timeout=90)
    if r.returncode:
        raise RuntimeError(f"종료 코드 {r.returncode}")
    try:
        return json.loads(r.stdout or "{}")
    except ValueError:
        return {}


def prompt_for(role, task, sid):
    py = f"python3 {shlex.quote(str(SCRIPT))}"
    common = (f"너는 chief-of-staff-lite {role}다. 작업 {task['id']}: {task['title']}. 먼저 `{py} hello`를 실행해 등록을 확인해. "
              f"보고는 `{py} report --task {task['id']} --state doing|waiting|needs_user|done --body \"요약\"`로 보내. "
              "기다리는 이유는 --reason, 사용자 답이 필요하면 --question을 붙여. ")
    if role == "리드":
        return common + (f"작업자가 필요하면 `{py} spawn --task {task['id']}`. 작업자 보고는 `{py} inbox`로 읽고 "
                         f"확인한 것만 `{py} ack <msg_id>`로 반영해. 끝나면 메인에게 done을 보고해.")
    return common + "결과는 리드에게만 보고해. 상태를 직접 바꾸지 마."


def start(con, h, cfg, task, sess, role, key):
    """Herdr에서 새 탭 → 에이전트 시작 → 첫 지시. 실패하면 세션 failed, 작업 held."""
    level = cfg["levels"][task["level"]]
    name = sess["id"].lower().replace(".", "-")[:32]
    if not NAME_RX.fullmatch(name):
        name = "cl-" + hashlib.sha256(sess["id"].encode()).hexdigest()[:12]
    text = prompt_for(role, task, sess["id"])
    if cfg["runner"] == "manual":
        env = {"COS_LITE_HOME": str(h), "COS_LITE_SESSION": sess["id"], "COS_LITE_KEY": key}
        cmd = [st.PROVIDERS[level["provider"]]["bin"], *launch_args(level)]
        with st.tx(con):
            con.execute("UPDATE sessions SET handle='manual' WHERE id=?", (sess["id"],))
        return {"mode": "manual", "auto_started": False,
                "steps": [f"새 터미널에서 cd {shlex.quote(str(st.workdir(h, cfg)))}",
                          "export " + " ".join(f"{k}={shlex.quote(v)}" for k, v in env.items()),
                          shlex.join(cmd), "열린 세션에 아래 지시를 붙여 넣어요."],
                "prompt": text, "note": "수동 경로예요. 사람이 시작하기 전까지 자동 완료가 아니에요."}
    step = "tab create"
    try:
        r = herdr("tab", "create", "--cwd", str(st.workdir(h, cfg)), "--label", f"cos-lite {task['id']} {sess['role']}",
                  "--env", f"COS_LITE_HOME={h}", "--env", f"COS_LITE_SESSION={sess['id']}", "--env", f"COS_LITE_KEY={key}",
                  "--no-focus")
        pane = ((r.get("result") or {}).get("root_pane") or {}).get("pane_id")
        tab = ((r.get("result") or {}).get("tab") or {}).get("tab_id")
        if not pane:
            raise RuntimeError("tab create 결과에 root_pane.pane_id가 없어요")
        with st.tx(con):
            con.execute("UPDATE sessions SET handle=? WHERE id=? AND status='allocated'", (f"{tab or '?'} {pane}", sess["id"]))
        step = "agent start"
        herdr("agent", "start", name, "--kind", level["provider"], "--pane", pane, "--", *launch_args(level))
        step = "agent prompt"
        herdr("agent", "prompt", name, text)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        # 원문 예외·인자·stderr는 남기지 않는다(세션 키가 들어 있을 수 있다). 단계와 정해진 오류 종류만 쓴다.
        kind = "시간 초과" if isinstance(e, subprocess.TimeoutExpired) else ("실행하지 못함" if isinstance(e, OSError) else str(e))
        why = f"{sess['role']} 시작 실패({step}: {kind})"
        with st.tx(con):
            mine = con.execute("UPDATE sessions SET status='failed' WHERE id=? AND status='allocated'", (sess["id"],)).rowcount
            # 그사이 stop·retry로 세대가 바뀌었으면 새 세대를 덮지 않는다
            held = mine and con.execute("UPDATE tasks SET state='held', wait_reason=?, updated_at=? WHERE id=? AND generation=?"
                                        " AND state NOT IN ('held','done')", (why, st.now(), task["id"], sess["generation"])).rowcount
            event(con, f"fail:{sess['id']}", task["id"], "start_failed", sess["id"], f"{step}: {kind}")
        tail = "작업을 보류했어요." if held else "지난 시도라 현재 작업 상태는 바꾸지 않았어요."
        raise LiteError(f"{why}. {tail} 만든 탭은 닫지 않았어요.", 4)
    with st.tx(con):
        con.execute("UPDATE sessions SET handle=? WHERE id=? AND status='allocated'", (f"{tab or '?'} {pane} {name}", sess["id"]))
    return {"mode": "herdr", "auto_started": True, "agent": name, "pane": pane, "tab": tab,
            "note": "에이전트가 hello를 실행해야 등록이 끝나요."}


# ---------- 명령 ----------

def c_init(a, h):
    st.init(h)
    out({"home": str(h), "db": str(st.db_path(h)), "ok": True})


def detect():
    found = {p: bool(shutil.which(v["bin"])) for p, v in st.PROVIDERS.items()}
    herdr_ok = bool(shutil.which("herdr")) and os.environ.get("HERDR_ENV") == "1"
    return found, herdr_ok


def c_doctor(a, h):
    found, herdr_ok = detect()
    rep = {"home": str(h), "providers": found, "herdr_ready": herdr_ok, "config": None, "db": None, "ready": False}
    try:
        cfg = st.load_config(h)
        errs = st.check_config(cfg)
        rep["config"] = errs or "ok"
    except LiteError as e:
        rep["config"] = str(e)
        errs = [str(e)]
    try:
        con = st.connect(h)
        st.check_schema(con)
        rep["db"] = "ok"
    except (LiteError, Exception) as e:  # DB 장애는 0건이 아니라 오류로 보인다
        rep["db"] = str(e)
    host_ok = errs or cfg.get("runner") != "herdr" or herdr_ok  # 자동 시작 준비는 설정 형식과 따로 본다
    rep["ready"] = not errs and rep["db"] == "ok" and bool(host_ok)
    out(rep)
    return 0 if rep["ready"] else 3


def c_detect(a, h):
    found, herdr_ok = detect()
    cur = None
    if (h / "config.json").exists():
        cur = st.load_config(h)
    usable = [p for p, ok in found.items() if ok]
    out({
        "installed_providers": found, "herdr_ready": herdr_ok, "existing_config": cur,
        "recommend": {
            "levels": {"high": "쓰는 공급자에서 가장 강한 모델, 강도 high",
                       "med": "표준 작업용 균형 모델, 강도 medium",
                       "easy": "단순 점검용 가벼운 모델, 강도 low"},
            "provider": usable[0] if len(usable) == 1 else ("둘 다 있어요. 하나를 고르세요." if usable else "없음: claude 또는 codex CLI를 먼저 설치·로그인하세요"),
            "runner": "herdr" if herdr_ok else "manual",
            "max_workers": 1, "workdir": "사람이 직접 고른 작업 폴더(자동으로 추측하지 않아요)"},
        "ask": ["묶음 1: high/med/easy 각각 공급자·모델·강도(추천 그대로면 모델 이름만)",
                "묶음 2: 실행 방식(herdr/manual), 작업자 수(1 추천), 작업 폴더"],
        "never_ask": "API 키·토큰·계정·소유자 정보",
        "note": "모델 이름은 사람이 정해요. 이 스킬은 모델 이름이나 가격을 정해 두지 않아요."})


def c_save(a, h):
    if not a.approved:
        raise LiteError("사람이 값을 확인했다는 --approved가 없어요. 저장하지 않았어요.")
    cfg = {"schema_version": st.CONFIG_VERSION, "runner": a.runner, "max_workers": a.max_workers, "workdir": str(Path(a.workdir).expanduser().resolve()),
           "levels": {"high": st.parse_level(a.high), "mid": st.parse_level(a.med), "low": st.parse_level(a.easy)},
           "approved_at": st.now()}
    errs = st.check_config(cfg)
    if errs:
        raise LiteError("저장하지 않았어요:\n- " + "\n- ".join(errs))
    st.save_config(h, cfg, replace=a.replace)  # DB와 메인 키는 init이 만든다
    out({"saved": str(h / "config.json"), "config": show(cfg)})


def show(cfg):
    c = dict(cfg)
    c["levels"] = {st.SHOW[k]: v for k, v in cfg["levels"].items()}
    return c


def c_show(a, h):
    out(show(st.load_config(h)))


def c_task_new(a, h):
    con = st.connect(h)
    need(caller(con, h), "main")
    tid = "T-" + st.new_key()[:8]
    with st.tx(con):
        con.execute("INSERT INTO tasks(id,title,level,state,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                    (tid, a.title, st.LEVELS[a.level], "planned", st.now(), st.now()))
        event(con, f"new:{tid}", tid, "created", "main", a.title)
    out({"task": tid, "state": "planned"})


def c_assign(a, h):
    con = st.connect(h)
    me = caller(con, h)
    need(me, "main")
    t = task_of(con, a.task)
    if not (t["state"] == "planned" or (a.retry and t["state"] == "held")):  # 시작 준비보다 먼저 본다
        raise LiteError(f"작업이 {t['state']} 상태예요. 리드 배정은 세대마다 한 번이에요(보류 뒤에는 --retry).")
    cfg = st.load_config(h)
    errs = preflight(h, cfg, t)
    if errs:
        hold(con, t["id"], "시작 전 보류: " + " / ".join(errs), t["generation"])
        raise LiteError("리드를 시작하지 않고 보류했어요:\n- " + "\n- ".join(errs), 3)
    key = st.new_key()
    with st.tx(con):
        t = task_of(con, a.task)
        if not (t["state"] == "planned" or (a.retry and t["state"] == "held")):
            raise LiteError(f"작업이 {t['state']} 상태예요. 리드 배정은 세대마다 한 번이에요(보류 뒤에는 --retry).")
        gen = t["generation"] + 1
        sid = f"{t['id']}.g{gen}.lead"
        con.execute("UPDATE sessions SET status='stopped' WHERE task_id=? AND status IN ('allocated','live')", (t["id"],))
        con.execute("INSERT INTO sessions(id,task_id,role,generation,parent_id,host,status,key_hash,created_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?)", (sid, t["id"], "lead", gen, "main", cfg["runner"], "allocated", st.key_hash(key), st.now()))
        con.execute("UPDATE tasks SET generation=?, state='waiting', wait_reason=?, updated_at=? WHERE id=?",
                    (gen, "리드 시작 대기", st.now(), t["id"]))
        event(con, f"assign:{sid}", t["id"], "assigned", "main", sid)
    sess = con.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    res = start(con, h, cfg, task_of(con, t["id"]), sess, "리드", key)
    out({"task": t["id"], "session": sid, "generation": gen, **res})


def c_spawn(a, h):
    con = st.connect(h)
    me = caller(con, h)
    need(me, "lead")
    if me["status"] != "live":
        raise LiteError("먼저 hello로 등록을 확인하세요.")
    t = current(con, me, a.task)
    cfg = st.load_config(h)
    errs = preflight(h, cfg, t)
    if errs:
        raise LiteError("작업자를 시작하지 않았어요:\n- " + "\n- ".join(errs), 3)
    key = st.new_key()
    with st.tx(con):
        me2 = con.execute("SELECT status FROM sessions WHERE id=?", (me["id"],)).fetchone()
        t = current(con, me, a.task)  # 그사이 stop·retry가 있었는지 같은 트랜잭션에서 다시 본다
        if me2["status"] != "live":
            raise LiteError(f"이 세션은 {me2['status']} 상태예요.")
        busy = con.execute("SELECT COUNT(*) FROM sessions WHERE task_id=? AND generation=? AND role='worker' AND status IN ('allocated','live')"
                           " AND COALESCE(report_state,'')!='done'", (t["id"], t["generation"])).fetchone()[0]
        if busy >= cfg["max_workers"]:
            raise LiteError(f"작업자가 이미 {busy}명이에요(한도 {cfg['max_workers']}).")
        slot = con.execute("SELECT COUNT(*) FROM sessions WHERE task_id=? AND generation=? AND role='worker'",
                           (t["id"], t["generation"])).fetchone()[0] + 1
        sid = f"{t['id']}.g{t['generation']}.w{slot}"
        con.execute("INSERT INTO sessions(id,task_id,role,generation,slot,parent_id,host,status,key_hash,created_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?)", (sid, t["id"], "worker", t["generation"], slot, me["id"], cfg["runner"],
                                                    "allocated", st.key_hash(key), st.now()))
        event(con, f"spawn:{sid}", t["id"], "spawned", me["id"], sid)
    sess = con.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    res = start(con, h, cfg, t, sess, "작업자", key)
    out({"task": t["id"], "session": sid, **res})


def c_hello(a, h):
    con = st.connect(h)
    me = caller(con, h)
    need(me, "lead", "worker")
    with st.tx(con):
        t = current(con, me, me["task_id"])
        if not con.execute("UPDATE sessions SET status='live' WHERE id=? AND status IN ('allocated','live')", (me["id"],)).rowcount:
            raise LiteError("이 세션은 더 이상 유효하지 않아요. 메인에게 다시 배정을 요청하세요.")
        if me["role"] == "lead" and t["state"] == "waiting" and t["wait_reason"] == "리드 시작 대기":
            con.execute("UPDATE tasks SET state='doing', wait_reason=NULL, updated_at=? WHERE id=?", (st.now(), t["id"]))
        event(con, f"hello:{me['id']}", t["id"], "hello", me["id"])
    out({"session": me["id"], "role": me["role"], "task": t["id"], "generation": me["generation"], "title": t["title"]})


def c_report(a, h):
    con = st.connect(h)
    me = caller(con, h)
    need(me, "lead", "worker")
    if me["status"] != "live":
        raise LiteError("먼저 hello로 등록을 확인하세요.")
    t = current(con, me, a.task, closed=("held",))  # done 뒤에도 상위에 결과를 보고할 수 있다
    if a.state == "needs_user" and not a.question:
        raise LiteError("needs_user에는 --question이 필요해요.")
    if a.state == "waiting" and not a.reason:
        raise LiteError("waiting에는 --reason이 필요해요.")
    if a.msg_id and a.msg_id.startswith(ANSWER_PREFIX):
        raise LiteError(f"msg_id 앞부분 {ANSWER_PREFIX!r}는 사용자 답 전용이에요. 다른 ID를 쓰세요.")
    mid = a.msg_id or hashlib.sha256("\0".join([me["id"], t["id"], str(me["generation"]), a.state, a.reason or "",
                                                a.question or "", a.body]).encode()).hexdigest()[:16]
    with st.tx(con):
        old = con.execute("SELECT * FROM inbox WHERE id=?", (mid,)).fetchone()
        if old and old["sender"] != me["id"]:
            raise LiteError("다른 세션이 쓴 msg_id예요.")
        same = (old["kind"], old["task_id"], old["generation"], old["state"], old["reason"], old["question"], old["body"]) == (
            "report", t["id"], me["generation"], a.state, a.reason, a.question, a.body) if old else True
        if not same:  # 같은 입력만 안전한 재시도다
            raise LiteError("같은 msg_id로 내용이 다른 보고는 받지 않아요. 새 msg_id를 쓰세요.")
        if not old:
            con.execute("INSERT INTO inbox(id,task_id,sender,recipient,generation,kind,state,reason,question,body,created_at)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?,?)", (mid, t["id"], me["id"], me["parent_id"], me["generation"], "report",
                                                           a.state, a.reason, a.question, a.body, st.now()))
    out({"msg_id": mid, "to": me["parent_id"], "stored": not old, "note": "저장만 했어요. 받는 쪽이 ack해야 상태에 반영돼요."})


def c_inbox(a, h):
    con = st.connect(h)
    me = caller(con, h)
    rows = con.execute("SELECT * FROM inbox WHERE recipient=? AND (? OR acked_at IS NULL) ORDER BY created_at",
                       (me["id"], 1 if a.all else 0)).fetchall()
    out({"me": me["id"], "messages": [dict(r) for r in rows]})


def c_ack(a, h):
    con = st.connect(h)
    me = caller(con, h)
    with st.tx(con):
        m = con.execute("SELECT * FROM inbox WHERE id=?", (a.msg_id,)).fetchone()
        if m is None or m["recipient"] != me["id"]:
            raise LiteError("내게 온 메시지가 아니에요.")
        t = task_of(con, m["task_id"])
        sender = con.execute("SELECT * FROM sessions WHERE id=?", (m["sender"],)).fetchone()
        blocked = None
        if m["kind"] == "report" and sender["role"] == "lead" and m["state"] == "done":
            left = con.execute("SELECT COUNT(*) FROM sessions WHERE task_id=? AND generation=? AND role='worker'"
                               " AND status IN ('allocated','live') AND COALESCE(report_state,'')!='done'", (t["id"], m["generation"])).fetchone()[0]
            ask = con.execute("SELECT COUNT(*) FROM questions WHERE task_id=? AND generation=? AND state='open'", (t["id"], m["generation"])).fetchone()[0]
            if left or ask:
                blocked = f"끝나지 않은 작업자 {left}명·열린 질문 {ask}개가 있어 리드 done을 반영하지 않았어요. 정리한 뒤 다시 ack하세요"
        if m["acked_at"]:
            res = {"msg_id": m["id"], "applied": False, "why": "이미 ack한 메시지예요"}
        elif m["kind"] != "report":
            con.execute("UPDATE inbox SET acked_at=? WHERE id=?", (st.now(), m["id"]))
            res = {"msg_id": m["id"], "applied": False, "why": "보고가 아니라 읽음만 표시했어요"}
        elif m["generation"] != t["generation"] or t["state"] in ("held", "done") or sender["status"] not in ("allocated", "live"):
            con.execute("UPDATE inbox SET acked_at=? WHERE id=?", (st.now(), m["id"]))
            res = {"msg_id": m["id"], "applied": False, "why": f"지난 세대·중지된 세션이거나 작업이 {t['state']}라 반영하지 않았어요"}
        elif blocked:
            res = {"msg_id": m["id"], "applied": False, "why": blocked}  # ack하지 않고 남겨 둔다
        else:
            con.execute("UPDATE inbox SET acked_at=? WHERE id=?", (st.now(), m["id"]))
            con.execute("UPDATE sessions SET report_state=?, report_reason=? WHERE id=?",
                        (m["state"], m["reason"] if m["state"] == "waiting" else None, sender["id"]))
            if m["state"] == "needs_user":
                try:  # 질문 ID는 전체 메시지 ID와 일대일이다. 저장하지 못하면 ack도 함께 되돌린다
                    con.execute("INSERT INTO questions(id,task_id,generation,asked_by,msg_id,text,state,created_at)"
                                " VALUES(?,?,?,?,?,?,'open',?)", ("Q-" + m["id"], t["id"], m["generation"], sender["id"],
                                                                  m["id"], m["question"], st.now()))
                except sqlite3.IntegrityError:
                    raise LiteError("질문을 저장하지 못해 ack하지 않았어요(질문 ID 충돌).")
            event(con, f"apply:{m['id']}", t["id"], "apply", me["id"], m["sender"])
            res = {"msg_id": m["id"], "applied": True, "reported": m["state"], "state": recompute(con, task_of(con, t["id"]))}
    out(res)


def c_answer(a, h):
    con = st.connect(h)
    need(caller(con, h), "main")
    if not a.question:
        raise LiteError("답할 질문 ID(--question)가 필요해요. status의 questions에서 id를 고르세요.")
    with st.tx(con):
        q = con.execute("SELECT * FROM questions WHERE id=?", (a.question,)).fetchone()
        if q is None:
            raise LiteError(f"질문 {a.question}이 없어요.")
        t = task_of(con, q["task_id"])
        if q["state"] == "answered":
            if q["answer"] != a.text:
                raise LiteError("이미 다른 답을 보낸 질문이에요. 바꾸지 않았어요.")
            out({"question": q["id"], "task": t["id"], "state": t["state"], "stored": False})
            return 0
        if q["generation"] != t["generation"] or t["state"] in ("held", "done"):
            raise LiteError(f"지난 세대의 질문이거나 작업이 {t['state']} 상태예요.")
        con.execute("UPDATE questions SET state='answered', answer=?, answered_at=? WHERE id=?", (a.text, st.now(), q["id"]))
        if not con.execute("SELECT 1 FROM questions WHERE asked_by=? AND state='open'", (q["asked_by"],)).fetchone():
            con.execute("UPDATE sessions SET report_state='doing' WHERE id=? AND report_state='needs_user'", (q["asked_by"],))
        lead = con.execute("SELECT id FROM sessions WHERE task_id=? AND generation=? AND role='lead' AND status IN ('allocated','live')",
                           (t["id"], t["generation"])).fetchone()
        mid = ANSWER_PREFIX + q["id"]  # 보고 msg_id는 이 앞부분을 쓸 수 없다
        if lead:
            try:  # 예전 보고와 ID가 부딪히면 답·질문 상태·작업 상태를 모두 되돌리고 보류한다
                con.execute("INSERT INTO inbox(id,task_id,sender,recipient,generation,kind,question,body,created_at)"
                            " VALUES(?,?,?,?,?,?,?,?,?)", (mid, t["id"], "main", lead["id"], t["generation"], "answer", q["text"], a.text, st.now()))
            except sqlite3.IntegrityError:
                raise LiteError(f"답 메시지 ID {mid}가 기존 메시지와 겹쳐 답을 저장하지 않았어요. 질문은 열린 채로 남겼어요.", 3)
        event(con, f"answer:{q['id']}", t["id"], "answered", "main", q["id"])
        state = recompute(con, t)
    out({"question": q["id"], "task": t["id"], "state": state, "stored": True, "sent_to": lead["id"] if lead else None})


def c_stop(a, h):
    con = st.connect(h)
    need(caller(con, h), "main")
    with st.tx(con):
        t = task_of(con, a.task)
        rows = con.execute("SELECT id, handle FROM sessions WHERE task_id=? AND status IN ('allocated','live')", (t["id"],)).fetchall()
        con.execute("UPDATE sessions SET status='stopped' WHERE task_id=? AND status IN ('allocated','live')", (t["id"],))
        con.execute("UPDATE tasks SET state='held', wait_reason='사용자가 중지', updated_at=? WHERE id=?", (st.now(), t["id"]))
        event(con, f"stop:{t['id']}:{t['generation']}", t["id"], "stopped", "main")
    out({"task": t["id"], "state": "held", "stopped_sessions": [dict(r) for r in rows],
         "note": "세션 키를 무효로 했어요. 열린 탭·터미널은 닫지 않았어요. 필요하면 사람이 닫아요."})


def c_recover(a, h):
    con = st.connect(h)
    need(caller(con, h), "main")
    rows = con.execute("SELECT id, title, wait_reason, generation FROM tasks WHERE state='held' ORDER BY updated_at").fetchall()
    out({"held": [dict(r, next=f"원인을 고친 뒤 python3 {SCRIPT.name} assign --task {r['id']} --retry") for r in rows]})


def status(con, tid=None):
    q = "SELECT * FROM tasks" + (" WHERE id=?" if tid else "") + " ORDER BY created_at"
    res = []
    for t in con.execute(q, (tid,) if tid else ()).fetchall():
        sess = [dict(id=s["id"], role=s["role"], generation=s["generation"], host=s["host"], status=s["status"], report_state=s["report_state"])
                for s in con.execute("SELECT * FROM sessions WHERE task_id=? ORDER BY created_at", (t["id"],))]
        applied = {"worker": 0, "lead": 0}
        for e in con.execute("SELECT s.role FROM events e JOIN sessions s ON s.id=e.detail WHERE e.task_id=? AND e.kind='apply'", (t["id"],)):
            applied[e["role"]] += 1
        unread = con.execute("SELECT COUNT(*) FROM inbox WHERE task_id=? AND acked_at IS NULL", (t["id"],)).fetchone()[0]
        qs = [dict(id=q["id"], text=q["text"], state=q["state"], asked_by=q["asked_by"], answer=q["answer"]) for q in con.execute(
            "SELECT * FROM questions WHERE task_id=? AND generation=? ORDER BY rowid", (t["id"], t["generation"]))]
        res.append({"task": t["id"], "title": t["title"], "level": st.SHOW[t["level"]], "state": t["state"],
                    "wait_reason": t["wait_reason"], "questions": qs, "generation": t["generation"],
                    "sessions": sess, "applied_reports": applied, "unacked_messages": unread})
    return res


def c_status(a, h):
    con = st.connect(h)
    st.check_schema(con)
    out({"tasks": status(con, a.task)})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", help="상태 폴더(기본: COS_LITE_HOME 또는 ~/.chief-of-staff-lite)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").set_defaults(fn=c_init)
    sub.add_parser("doctor").set_defaults(fn=c_doctor)
    iv = sub.add_parser("interview").add_subparsers(dest="icmd", required=True)
    iv.add_parser("detect").set_defaults(fn=c_detect)
    s = iv.add_parser("save")
    s.add_argument("--runner", choices=st.RUNNERS, required=True)
    for lv in ("high", "med", "easy"):
        s.add_argument(f"--{lv}", required=True, metavar="공급자:모델:강도")
    s.add_argument("--max-workers", type=int, default=1)
    s.add_argument("--workdir", required=True)
    s.add_argument("--approved", action="store_true")
    s.add_argument("--replace", action="store_true")
    s.set_defaults(fn=c_save)
    cf = sub.add_parser("config").add_subparsers(dest="ccmd", required=True)
    cf.add_parser("show").set_defaults(fn=c_show)
    tk = sub.add_parser("task").add_subparsers(dest="tcmd", required=True)
    n = tk.add_parser("new")
    n.add_argument("--title", required=True)
    n.add_argument("--level", choices=list(st.LEVELS), required=True)
    n.set_defaults(fn=c_task_new)
    for name, fn, extra in (("assign", c_assign, True), ("spawn", c_spawn, False), ("stop", c_stop, False)):
        p = sub.add_parser(name)
        p.add_argument("--task", required=True)
        if extra:
            p.add_argument("--retry", action="store_true")
        p.set_defaults(fn=fn)
    sub.add_parser("hello").set_defaults(fn=c_hello)
    r = sub.add_parser("report")
    r.add_argument("--task", required=True)
    r.add_argument("--state", choices=("doing", "waiting", "needs_user", "done"), required=True)
    r.add_argument("--body", required=True)
    r.add_argument("--reason")
    r.add_argument("--question")
    r.add_argument("--msg-id")
    r.set_defaults(fn=c_report)
    ib = sub.add_parser("inbox")
    ib.add_argument("--all", action="store_true")
    ib.set_defaults(fn=c_inbox)
    k = sub.add_parser("ack")
    k.add_argument("msg_id")
    k.set_defaults(fn=c_ack)
    an = sub.add_parser("answer")
    an.add_argument("--question", help="status의 questions[].id")
    an.add_argument("--task", help="쓰지 않아요. 질문 ID로만 답해요")
    an.add_argument("--text", required=True)
    an.set_defaults(fn=c_answer)
    sub.add_parser("recover").set_defaults(fn=c_recover)
    ss = sub.add_parser("status")
    ss.add_argument("--task")
    ss.set_defaults(fn=c_status)
    a = ap.parse_args(argv)
    h = st.home(a.home)
    try:
        return a.fn(a, h) or 0
    except LiteError as e:
        print(f"cos_lite: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
