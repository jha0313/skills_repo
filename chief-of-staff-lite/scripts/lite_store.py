"""chief-of-staff-lite 상태: 설정 파일과 SQLite. 표준 라이브러리만 쓴다.

상태 폴더는 --home, COS_LITE_HOME, ~/.chief-of-staff-lite 순서로 정한다.
같은 OS 계정의 프로세스는 이 폴더를 모두 읽을 수 있다. 역할 검사는 실수를 막는 장치이고 강한 격리가 아니다.
"""
import contextlib
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1
CONFIG_VERSION = 1
# 화면 이름(high/med/easy)과 내부 이름(high/mid/low)
LEVELS = {"high": "high", "med": "mid", "easy": "low"}
SHOW = {v: k for k, v in LEVELS.items()}
# 공급자 CLI와 강도 값. 2026-12-17 `claude --help`(--effort), 기존 route.py의 codex 인자로 확인했다.
PROVIDERS = {
    "claude": {"bin": "claude", "efforts": ("low", "medium", "high", "xhigh", "max")},
    "codex": {"bin": "codex", "efforts": ("low", "medium", "high", "xhigh")},
}
RUNNERS = ("herdr", "manual")
STATES = ("planned", "doing", "waiting", "needs_user", "done", "held")
MODEL_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}")


class LiteError(Exception):
    """사용자에게 보일 오류. code 2는 잘못된 입력, 3은 안전 보류."""

    def __init__(self, msg, code=2):
        super().__init__(msg)
        self.code = code


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def home(arg=None):
    p = Path(arg or os.environ.get("COS_LITE_HOME") or Path.home() / ".chief-of-staff-lite").expanduser()
    return p.resolve()


def write_atomic(path, text, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


# ---------- 설정 ----------

def parse_level(text):
    """'공급자:모델:강도' 한 칸을 읽는다."""
    parts = (text or "").split(":")
    if len(parts) < 3:
        raise LiteError(f"난이도 값은 공급자:모델:강도 형식이에요: {text!r}")
    provider, effort, model = parts[0], parts[-1], ":".join(parts[1:-1])
    return {"provider": provider, "model": model, "effort": effort}


def check_config(cfg, which=shutil.which):
    """설정 오류 목록. 빈 목록이면 실행할 수 있다."""
    errs = []
    if not isinstance(cfg, dict) or cfg.get("schema_version") != CONFIG_VERSION:
        return [f"schema_version이 {CONFIG_VERSION}이 아니에요"]
    if cfg.get("runner") not in RUNNERS:
        errs.append(f"runner는 {'·'.join(RUNNERS)} 중 하나예요")
    mw = cfg.get("max_workers")
    if not isinstance(mw, int) or isinstance(mw, bool) or not 1 <= mw <= 4:
        errs.append("max_workers는 1~4예요")
    if not isinstance(cfg.get("workdir"), str) or not cfg["workdir"]:
        errs.append("workdir가 없어요")
    levels = cfg.get("levels")
    if not isinstance(levels, dict) or set(levels) != set(SHOW):
        return errs + ["levels에는 high·mid·low 세 칸이 있어야 해요"]
    for key, v in levels.items():
        name = SHOW[key]
        if not isinstance(v, dict) or set(v) != {"provider", "model", "effort"}:
            errs.append(f"{name}: provider·model·effort만 있어야 해요")
            continue
        prov = PROVIDERS.get(v["provider"])
        if prov is None:
            errs.append(f"{name}: 지원하지 않는 공급자 {v['provider']!r}이에요(지원: {'·'.join(PROVIDERS)})")
            continue
        if not isinstance(v["model"], str) or not MODEL_RX.fullmatch(v["model"]):
            errs.append(f"{name}: 모델 이름이 비었거나 자리표시 값이에요")
        if v["effort"] not in prov["efforts"]:
            errs.append(f"{name}: {v['provider']}의 강도는 {'·'.join(prov['efforts'])} 중 하나예요")
        if not which(prov["bin"]):
            errs.append(f"{name}: {prov['bin']} CLI가 설치돼 있지 않아요")
    return errs


def load_config(h):
    p = h / "config.json"
    if not p.exists():
        raise LiteError("설정이 없어요. 먼저 첫 인터뷰로 설정을 저장하세요(interview detect → interview save).", 3)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise LiteError(f"설정을 읽지 못했어요: {e}", 3)


def workdir(h, cfg):
    p = Path(cfg["workdir"]).expanduser()
    return (p if p.is_absolute() else h.parent / p).resolve()


def save_config(h, cfg, replace=False):
    p = h / "config.json"
    if p.exists() and not replace:
        raise LiteError("이미 설정이 있어요. 기존 설정을 지켰어요. 바꾸려면 사람이 확인한 뒤 --replace를 붙이세요.", 3)
    write_atomic(p, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")


# ---------- DB ----------

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, level TEXT NOT NULL CHECK(level IN ('high','mid','low')),
  state TEXT NOT NULL CHECK(state IN ('planned','doing','waiting','needs_user','done','held')),
  wait_reason TEXT, generation INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(id), role TEXT NOT NULL CHECK(role IN ('main','lead','worker')),
  generation INTEGER NOT NULL, slot INTEGER NOT NULL DEFAULT 0, parent_id TEXT REFERENCES sessions(id),
  host TEXT NOT NULL CHECK(host IN ('herdr','manual','none')),
  status TEXT NOT NULL CHECK(status IN ('allocated','live','failed','stopped')),
  handle TEXT, key_hash TEXT NOT NULL, created_at TEXT NOT NULL,
  report_state TEXT, report_reason TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_main ON sessions(role) WHERE role='main';
CREATE UNIQUE INDEX IF NOT EXISTS one_lead ON sessions(task_id, generation) WHERE role='lead';
CREATE UNIQUE INDEX IF NOT EXISTS one_slot ON sessions(task_id, generation, slot) WHERE role='worker';
CREATE TABLE IF NOT EXISTS events(
  id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(id), kind TEXT NOT NULL, actor TEXT, detail TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS inbox(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), sender TEXT NOT NULL REFERENCES sessions(id),
  recipient TEXT NOT NULL REFERENCES sessions(id), generation INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('report','answer')), state TEXT, reason TEXT, question TEXT, body TEXT NOT NULL,
  created_at TEXT NOT NULL, acked_at TEXT);
CREATE TABLE IF NOT EXISTS questions(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), generation INTEGER NOT NULL,
  asked_by TEXT NOT NULL REFERENCES sessions(id), msg_id TEXT NOT NULL UNIQUE REFERENCES inbox(id), text TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('open','answered')), answer TEXT, created_at TEXT NOT NULL, answered_at TEXT);
"""


def db_path(h):
    return h / "lite.db"


def connect(h, create=False):
    p = db_path(h)
    if not p.exists() and not create:
        raise LiteError(f"DB가 없어요: {p}. 먼저 init을 실행하세요.", 3)
    h.mkdir(parents=True, exist_ok=True, mode=0o700)
    con = sqlite3.connect(p, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    if create:
        os.chmod(p, 0o600)
    return con


@contextlib.contextmanager
def tx(con):
    """BEGIN IMMEDIATE로 쓰기를 한 번에 묶는다. 예외가 나면 모두 되돌린다."""
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


def key_hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def init(h):
    con = connect(h, create=True)
    with tx(con):
        for stmt in [s for s in SCHEMA.split(";") if s.strip()]:
            con.execute(stmt)
        row = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if row is None:
            con.execute("INSERT INTO meta VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))
        elif row["value"] != str(SCHEMA_VERSION):
            raise LiteError(f"DB 스키마 {row['value']}는 이 버전({SCHEMA_VERSION})과 달라요", 3)
        made = None
        if con.execute("SELECT 1 FROM sessions WHERE role='main'").fetchone() is None:
            made = secrets.token_hex(16)
            con.execute("INSERT INTO sessions(id,task_id,role,generation,host,status,key_hash,created_at)"
                        " VALUES('main',NULL,'main',0,'none','live',?,?)", (key_hash(made), now()))
    if made:
        write_atomic(h / "main.key", made + "\n")
    return con


def check_schema(con):
    row = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if row is None or row["value"] != str(SCHEMA_VERSION):
        raise LiteError("DB 스키마 버전이 맞지 않아요", 3)


def new_key():
    return secrets.token_hex(16)


def verify(row, key):
    return row is not None and hmac.compare_digest(row["key_hash"], key_hash(key or ""))
