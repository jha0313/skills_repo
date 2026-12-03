#!/usr/bin/env python3
"""요청 기록. 사용자가 비서실장 세션에 보낸 요청을 한 파일에 모아 빠진 것이 없는지 본다. 표준 라이브러리만, 네트워크 없음.

  request_log.py ingest --transcript <세션 기록 jsonl 또는 폴더>… [--decisions <decisions.md>]
  request_log.py set <요청 id> [--project P] [--task T] [--status open|done] [--note "…"]
  request_log.py sync      이은 작업의 brief가 닫혔으면 done으로, done이 된 지 오래된 것은 보관 파일로
  request_log.py check     작업에 잇지 않은 열린 요청(누락 의심)을 오래된 순으로. 있으면 종료 코드 1

상태 폴더에 쓰는 파일: 원본 requests.json, 보는 파일 requests.md(매번 다시 만든다. 손으로 고친 것은 덮어쓴다),
보관 파일 requests-archive.jsonl(덧붙이기만). 모두 본인만 읽는다. 설정은 requests-config.json
{"skip_prefixes": ["…"], "keep_days": 3}에서 읽는다. 깨진 파일은 덮어쓰지 않고 멈춘다.

세션 기록에서는 사람이 친 메시지만 뽑는다. 도구 결과·작업 알림·예약 프롬프트·요약·하위 작업자의 줄은 뺀다.
같은 글은 하나로 세고(정규화한 글의 해시가 id), 이미 센 줄은 다시 세지 않아 두 번 돌려도 같은 결과다.
키나 토큰처럼 보이는 문자열은 저장하기 전에 [가림]으로 바꾼다. 모든 모양을 잡지는 못한다.
"""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import sys
import unicodedata
from pathlib import Path

sys.dont_write_bytecode = True   # 설치된 스킬 폴더에 __pycache__를 남기지 않는다
sys.path.append(str(Path(__file__).resolve().parent))   # -I로 돌리면 이 폴더가 경로에 없다
import inbox  # noqa: E402

FILE, VIEW, ARCHIVE, CONFIG = "requests.json", "requests.md", "requests-archive.jsonl", "requests-config.json"
KEEP_DAYS = 3        # done이 된 뒤 목록에 두는 날 수(설정의 keep_days)
UNSORTED = "미분류"
TEXT_MAX = 4000      # 원본에 남기는 글의 길이
LINE_MAX = 200       # 보는 파일 한 줄에 보이는 글의 길이
ID = re.compile(r"[a-z0-9][a-z0-9-]*")
FIELDS = {"id": str, "first": str, "last": str, "sources": list, "text": str, "seen": int, "occurrences": list,
          "project": str, "status": str, "task": str, "done_at": str, "note": str}
# 사람이 치지 않은 글의 머리. 출처 표시가 없는 옛 기록에서도 이것으로 거른다
HARNESS = ("<task-notification", "<system-reminder", "<local-command-", "<command-name", "<agent-message", "<bash-",
           "<artifact-content-authored-by-others", "<user-prompt-submit-hook")
WORD = r"A-Za-z0-9_-"
SECRETS = [  # (모양, 남길 앞부분의 그룹 수)
    (re.compile(r"-----BEGIN[ A-Z]*PRIVATE KEY-----.*?(?:-----END[ A-Z]*PRIVATE KEY-----|\Z)", re.S), 0),
    (re.compile(rf"(?<![{WORD}])(?:(?:sk|pk|rk)-[{WORD}]{{16,}}|gh[pousr]_[A-Za-z0-9]{{20,}}|github_pat_\w{{20,}}|xox[abprs]-[A-Za-z0-9-]{{10,}}"
                rf"|AKIA[0-9A-Z]{{16}}|AIza[{WORD}]{{30,}}|eyJ[{WORD}]{{8,}}\.[{WORD}]{{8,}}\.[{WORD}]{{8,}})"), 0),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]{16,}=*"), 1),
    (re.compile(r"(?i)((?:password|passwd|secret|token|api[_-]?key|access[_-]?key|비밀번호|암호)\s*[:=]\s*)(?!\[가림\])\S+"), 1),
    (re.compile(rf"(?<![{WORD}])(?=[{WORD}]*[0-9])(?=[{WORD}]*[a-z])(?=[{WORD}]*[A-Z])[{WORD}]{{32,}}"), 0),  # 대·소문자와 숫자가 섞인 긴 문자열
]


class BadLog(ValueError):
    pass


def stamp(when):
    """시각 → 초까지의 UTC 글자. 시간대가 없으면 이 기계의 시간대로 본다."""
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def local(text):
    return parse(text).astimezone().strftime("%Y-%m-%d %H:%M")


def mask(text):
    for shape, keep in SECRETS:
        text = shape.sub(lambda m: (m[1] if keep else "") + "[가림]", text)
    return text


def tidy(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def write(path, text, mode="w"):
    """본인만 읽는 파일로 쓴다. 통째로 바꿀 때는 임시 파일에 쓴 뒤 바꿔치기해, 쓰다 죽어도 옛 파일이 남는다."""
    path = Path(path)
    target = path if mode == "a" else path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if mode == "a" else os.O_EXCL), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if mode != "a":
            os.replace(target, path)
    finally:
        if mode != "a":
            target.unlink(missing_ok=True)


def read_json(path, what, default):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as err:
        raise BadLog(f"{what}을 읽지 못함: {type(err).__name__}. 고치거나 옮긴 뒤 다시 돌린다") from None


def well_formed(record, more=()):
    return (isinstance(record, dict) and set(record) == set(FIELDS) | set(more)
            and all(type(record[key]) is kind for key, kind in FIELDS.items())
            and record["status"] in ("open", "done") and record["seen"] >= 1
            and all(isinstance(x, str) for x in record["sources"] + record["occurrences"]))


def load(home):
    """requests.json → 요청 목록. 없으면 빈 목록, 모양이 다르면 BadLog."""
    data = read_json(Path(home) / FILE, FILE, {"requests": []})
    records = data.get("requests") if isinstance(data, dict) and set(data) == {"requests"} else None
    if not isinstance(records, list) or not all(well_formed(r) for r in records) or len({r["id"] for r in records}) != len(records):
        raise BadLog(f"{FILE}을 읽지 못함: 모양이 다름. 고치거나 옮긴 뒤 다시 돌린다")
    return records


def load_archive(home):
    try:
        lines = (Path(home) / ARCHIVE).read_text("utf-8").splitlines()
        records = [json.loads(line) for line in lines if line.strip()]
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as err:
        raise BadLog(f"{ARCHIVE}을 읽지 못함: {type(err).__name__}. 고치거나 옮긴 뒤 다시 돌린다") from None
    if not all(well_formed(r, ("archived",)) for r in records):
        raise BadLog(f"{ARCHIVE}을 읽지 못함: 모양이 다름. 고치거나 옮긴 뒤 다시 돌린다")
    return records


def load_config(home):
    config = read_json(Path(home) / CONFIG, CONFIG, {})
    prefixes, days = (config.get("skip_prefixes", []), config.get("keep_days", KEEP_DAYS)) if isinstance(config, dict) else (None, None)
    if (not isinstance(config, dict) or set(config) - {"skip_prefixes", "keep_days"}
            or not isinstance(prefixes, list) or not all(isinstance(p, str) and p.strip() for p in prefixes)
            or isinstance(days, bool) or not isinstance(days, (int, float)) or not math.isfinite(days) or not 0 <= days <= 365):
        raise BadLog(f'{CONFIG}은 {{"skip_prefixes": [글자…], "keep_days": 0~365}} 모양이어야 함')
    return [tidy(p) for p in prefixes], days


def brief_of(home, task):
    """작업 id → brief의 머리 칸. brief가 없으면 None."""
    text = inbox.read(Path(home) / "tasks" / task / "brief.md") if ID.fullmatch(task) else None
    return inbox.read_brief(text) if text else None


def known_names(home):
    """글자 맞춤에 쓸 이름 → 프로젝트. projects.md 표의 이름과, brief에 프로젝트가 적힌 작업 id."""
    names = {}
    for line in (inbox.read(Path(home) / "projects.md") or "").splitlines():
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if line.lstrip().startswith("|") and cells[0] and cells[0] != "이름" and not set(cells[0]) <= set("-: "):
            names[cells[0]] = cells[0]
    tasks = Path(home) / "tasks"
    for folder in sorted(tasks.iterdir()) if tasks.is_dir() else []:
        project = (brief_of(home, folder.name) or {}).get("project")
        if project:
            names.setdefault(folder.name, project)
    return names


def project_of(text, names):
    """글에 이름이 나온 프로젝트가 하나면 그것, 없거나 둘 이상이면 미분류."""
    found = {project for name, project in names.items()
             if re.search(rf"(?<![{WORD}]){re.escape(name)}(?![{WORD}])", text, re.I)}
    return found.pop() if len(found) == 1 else UNSORTED


def human_text(row):
    """세션 기록 한 줄 → 사람이 친 글 | None. 일하는 중에 보낸 말은 queued_command 줄에만 남는다."""
    if row.get("type") == "attachment":
        meta = row.get("attachment")
        if not isinstance(meta, dict) or meta.get("type") != "queued_command" or meta.get("origin") is None:
            return None
        content = meta.get("prompt")
    elif row.get("type") == "user" and isinstance(row.get("message"), dict):
        meta, content = row, row["message"].get("content")
    else:
        return None
    flags = ("isMeta", "isSidechain", "isCompactSummary", "isVisibleInTranscriptOnly")
    if any(row.get(k) or meta.get(k) for k in flags) or "toolUseResult" in row:
        return None
    origin = meta.get("origin")
    if origin is not None and not (isinstance(origin, dict) and origin.get("kind") == "human"):
        return None
    if meta.get("promptSource") == "system" or meta.get("turnOrigin") not in (None, "human") or meta.get("rowSource") in ("local", "harness"):
        return None
    parts = [content] if isinstance(content, str) else [p.get("text") for p in content if isinstance(p, dict) and p.get("type") == "text"] \
        if isinstance(content, list) else []
    text = "\n".join(p for p in parts if isinstance(p, str))
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S).strip()
    command = re.match(r"<command-message>.*?</command-message>\s*<command-name>(.*?)</command-name>\s*(?:<command-args>(.*?)</command-args>)?", text, re.S)
    if command:   # 인자 없는 명령(/clear 등)은 요청이 아니다
        text = f"{command[1].strip()} {command[2].strip()}" if (command[2] or "").strip() else ""
    return None if not text or text.startswith(HARNESS) else text


def from_transcript(path, bad):
    """→ (글, 시각 글자 | None, 줄의 지문)들. 다른 파일에 복사된 같은 줄은 지문이 같다."""
    with open(path, encoding="utf-8", errors="replace") as lines:
        for number, line in enumerate(lines):
            if '"user"' not in line and "queued_command" not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                bad.append(number)
                continue
            text = human_text(row) if isinstance(row, dict) else None
            if text:
                when = (row.get("attachment") or {}).get("timestamp") if row.get("type") == "attachment" else None
                yield text, when or row.get("timestamp"), str(row.get("uuid") or f"{Path(path).name}:{number}")


def from_decisions(path):
    """decisions.md의 `원문:` 칸 → (글, 시각 | None, 프로젝트 | None, 작업 | None)들. 날짜 없는 줄은 바로 위 날짜 줄을 물려받는다."""
    text = inbox.read(Path(path))
    if text is None:
        raise BadLog(f"결정 기록이 없음: {path}")
    when = project = task = None
    for line in text.splitlines():
        head = re.match(r"\s*[-*]\s+(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})\s+(\S+)", line)
        if head:
            try:
                when = stamp(dt.datetime.fromisoformat(f"{head[1]}T{head[2]}"))
            except ValueError:
                when = None
            project, _, task = head[3].partition("/") if "/" in head[3] else (None, "", None)
        if "원문:" in line:
            said = line.split("원문:", 1)[1].rsplit(" | 사용:", 1)[0].strip()
            if len(said) >= 2 and said[0] == said[-1] == '"':
                said = said[1:-1]
            yield said, when, project or None, task or None


class Log:
    def __init__(self, home, now):
        self.home, self.now = Path(home), now
        self.records = load(self.home)
        self.archive = load_archive(self.home)
        self.skip, self.keep_days = load_config(self.home)
        self.names = known_names(self.home)
        self.counted = {key for r in self.records + self.archive for key in r["occurrences"]}

    def add(self, text, when, source, key, project=None, task=None):
        """→ 새 요청 | 같은 글 다시 | 이미 센 것 | 설정으로 거른 것 | 빈 글."""
        text = mask(text).strip()
        same = tidy(text)
        if not same:
            return "빈 글"
        if same.startswith(tuple(self.skip)):
            return "설정으로 거른 것"
        rid = "r-" + hashlib.sha256(same.encode("utf-8")).hexdigest()[:10]
        key = hashlib.sha256(f"{key}|{rid}".encode("utf-8")).hexdigest()[:12]
        if key in self.counted:
            return "이미 센 것"
        self.counted.add(key)
        try:
            when = stamp(parse(when))
        except (AttributeError, TypeError, ValueError):   # 시각이 없거나 읽을 수 없으면 지금으로 적는다
            when = stamp(self.now)
        old = next((r for r in self.records if r["id"] == rid), None)
        if old is None:
            linked = task if task and brief_of(self.home, task) else ""
            self.records.append({"id": rid, "first": when, "last": when, "sources": [source], "seen": 1, "occurrences": [key],
                                 "text": text if len(text) <= TEXT_MAX else text[:TEXT_MAX] + f"…(뒤 {len(text) - TEXT_MAX}자 줄임)",
                                 "project": project or project_of(same, self.names), "status": "open", "task": linked, "done_at": "", "note": ""})
            return "새 요청"
        old.update(first=min(old["first"], when), last=max(old["last"], when), seen=old["seen"] + 1,
                   sources=sorted({*old["sources"], source}), occurrences=old["occurrences"] + [key])
        if old["status"] == "done" and when > old["done_at"]:   # 끝난 뒤에 같은 글이 다시 왔다. 새 요청이다
            again = "다시 옴" + (f". 앞의 작업 {old['task']}" if old["task"] else "")
            old.update(status="open", done_at="", task="", note=f"{old['note']} · {again}" if old["note"] else again)
        return "같은 글 다시"

    def sync(self):
        """닫힌 작업에 이은 요청을 done으로, done이 된 지 keep_days가 지난 것을 보관 파일로. → (바꾼 수, 옮긴 수)."""
        closed = 0
        for record in self.records:
            if record["status"] == "open" and record["task"] and (brief_of(self.home, record["task"]) or {}).get("closed"):
                record.update(status="done", done_at=stamp(self.now))
                closed += 1
        limit = stamp(self.now - dt.timedelta(days=self.keep_days))
        old = [r for r in self.records if r["status"] == "done" and r["done_at"] <= limit]
        kept = {(r["id"], r["done_at"]) for r in self.archive}   # 옮기다 죽었으면 같은 줄을 두 번 덧붙이지 않는다
        lines = [json.dumps({**r, "archived": stamp(self.now)}, ensure_ascii=False) + "\n" for r in old if (r["id"], r["done_at"]) not in kept]
        if lines:
            write(self.home / ARCHIVE, "".join(lines), "a")
        self.records = [r for r in self.records if r not in old]
        return closed, len(old)

    def counts(self):
        opened = [r for r in self.records if r["status"] == "open"]
        return len(opened), sum(not r["task"] for r in opened), len(self.records) - len(opened)

    def save(self):
        self.records.sort(key=lambda r: (r["first"], r["id"]))
        write(self.home / FILE, json.dumps({"requests": self.records}, ensure_ascii=False, indent=1) + "\n")
        write(self.home / VIEW, self.view())

    def view(self):
        opened, loose, done = self.counts()
        out = ["> 이 파일은 request_log.py가 매번 다시 만든다. 손으로 고친 것은 덮어쓴다. 바꾸려면 `request_log.py set <id>`를 쓴다.", "",
               "# 요청 기록", "",
               f"만든 때 {local(stamp(self.now))} · 열린 것 {opened} · 끝난 것 {done} · 작업에 잇지 않은 열린 것 {loose}"
               f" · 끝난 것은 {self.keep_days:g}일 뒤 보관 파일로 옮긴다"]
        for project in sorted({r["project"] for r in self.records}, key=lambda name: (name == UNSORTED, name)):
            rows = sorted((r for r in self.records if r["project"] == project), key=lambda r: (r["status"] != "open", r["first"], r["id"]))
            still = sum(r["status"] == "open" for r in rows)
            out += ["", f"## {project} (열린 것 {still} · 끝난 것 {len(rows) - still})", ""]
            for r in rows:
                text = tidy(r["text"])
                cells = [f"- [{'x' if r['status'] == 'done' else ' '}] `{r['id']}` {local(r['first'])}"]
                cells += [f"{r['seen']}번(마지막 {local(r['last'])})"] if r["seen"] > 1 else []
                cells += [f"작업 {r['task']}" if r["task"] else "작업 없음"]
                cells += [f"끝남 {local(r['done_at'])}"] if r["done_at"] else []
                cells += [f"메모: {r['note']}"] if r["note"] else []
                out.append(" · ".join(cells + [text if len(text) <= LINE_MAX else text[:LINE_MAX] + "…"]))
        return "\n".join(out) + "\n"


def board_line(home, warn):
    """보고판에 붙일 한 줄. 요청 기록을 쓰지 않으면(파일이 없으면) None."""
    if not (Path(home) / FILE).exists():
        return None
    try:
        records = load(home)
    except BadLog as err:
        warn.append(str(err))
        return "요청: 읽지 못함"
    opened = [r for r in records if r["status"] == "open"]
    loose = sum(not r["task"] for r in opened)
    return f"요청: 열린 것 {len(opened)}개 · 작업에 잇지 않은 것 {loose}개" + ("(누락 의심. `request_log.py check`)" if loose else "")


def ingest(log, args):
    if not args.transcript and not args.decisions:
        raise BadLog("읽을 것이 없음. --transcript나 --decisions를 준다")
    files = []
    for given in args.transcript:
        path = Path(given).expanduser()
        if not path.exists():
            raise BadLog(f"세션 기록이 없음: {path}")
        files += sorted(path.glob("*.jsonl")) if path.is_dir() else [path]
    tally = dict.fromkeys(("새 요청", "같은 글 다시", "이미 센 것", "설정으로 거른 것", "빈 글"), 0)
    bad, seen = [], 0
    for path in files:
        for text, when, key in from_transcript(path, bad):
            seen += 1
            tally[log.add(text, when, f"기록 {path.name}", key)] += 1
    if files:
        print(f"기록 {len(files)}개: 사람 메시지 {seen}개 · " + " · ".join(f"{k} {v}개" for k, v in tally.items()) + f" · 못 읽은 줄 {len(bad)}개")
    if args.decisions:
        tally = dict.fromkeys(tally, 0)
        answers = list(from_decisions(Path(args.decisions).expanduser()))
        for text, when, project, task in answers:
            tally[log.add(text, when, "결정 기록", f"결정|{when}", project, task)] += 1
        print(f"결정 기록의 원문 {len(answers)}개 · " + " · ".join(f"{k} {v}개" for k, v in tally.items()))


def change(log, args):
    record = next((r for r in log.records if r["id"] == args.id), None)
    if record is None:
        raise BadLog(f"그런 요청이 없음: {args.id}")
    if all(v is None for v in (args.project, args.task, args.status, args.note)):
        raise BadLog("바꿀 것이 없음. --project, --task, --status, --note 가운데 하나를 준다")
    if args.task:
        brief = brief_of(log.home, args.task)
        if brief is None:
            raise BadLog(f"brief가 없는 작업: {args.task}")
        if args.project is None and record["project"] == UNSORTED and brief.get("project"):
            record["project"] = brief["project"]
    if args.project is not None:
        if not tidy(args.project):
            raise BadLog("--project가 비어 있음")
        record["project"] = tidy(args.project)[:60]
    if args.task is not None:
        record["task"] = args.task
    if args.status and args.status != record["status"]:
        record.update(status=args.status, done_at=stamp(log.now) if args.status == "done" else "")
    if args.note is not None:
        record["note"] = tidy(mask(args.note))
    print(f"고침: {record['id']} · {record['project']} · {record['status']} · " + (f"작업 {record['task']}" if record["task"] else "작업 없음"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="사용자가 비서실장 세션에 보낸 요청을 한 파일에 모은다.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("ingest", "set", "sync", "check"):
        sub = commands.add_parser(name)
        sub.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
        sub.add_argument("--now", help="시험용 현재 시각(ISO 8601)")
        if name == "ingest":
            sub.add_argument("--transcript", nargs="+", default=[], help="세션 기록 jsonl 또는 그것이 든 폴더")
            sub.add_argument("--decisions", help="decisions.md")
        elif name == "set":
            sub.add_argument("id", help="요청 id")
            sub.add_argument("--project")
            sub.add_argument("--task", help="이을 작업 id. 빈 글이면 잇기를 푼다")
            sub.add_argument("--status", choices=["open", "done"])
            sub.add_argument("--note")
        elif name == "check":
            sub.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    home = Path(args.home).expanduser()
    try:
        now = parse(args.now).astimezone() if args.now else dt.datetime.now().astimezone()
        log = Log(home, now)
        if args.command == "check":
            loose = sorted((r for r in log.records if r["status"] == "open" and not r["task"]), key=lambda r: (r["first"], r["id"]))
            if args.json:
                print(json.dumps({"unlinked": loose}, ensure_ascii=False))
                return 1 if loose else 0
            print(f"누락 의심 {len(loose)}개(작업에 잇지 않은 열린 요청, 오래된 순)")
            for r in loose:
                text = tidy(r["text"])
                print(f"  - {r['id']} · {local(r['first'])} · {r['project']} · " + (text if len(text) <= LINE_MAX else text[:LINE_MAX] + "…"))
            if loose:
                first = loose[0]["id"]
                print(f"할 일: 요청마다 작업에 잇거나 끝났으면 done으로 표시한다. request_log.py set {first} --task <작업 id> · request_log.py set {first} --status done")
            return 1 if loose else 0
        if args.command == "ingest":
            ingest(log, args)
        elif args.command == "set":
            change(log, args)
        else:
            closed, moved = log.sync()
            print(f"끝남으로 바꾼 것 {closed}개 · 보관으로 옮긴 것 {moved}개")
        log.save()
        opened, loose, done = log.counts()
        print(f"요청 기록: 열린 것 {opened}개(작업에 잇지 않은 것 {loose}개) · 끝난 것 {done}개 · {home / VIEW}")
        return 0
    except BadLog as err:
        print(f"request_log.py: {err}", file=sys.stderr)
        return 2
    except ValueError as err:
        print(f"request_log.py: 시각이나 값을 읽지 못함: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
