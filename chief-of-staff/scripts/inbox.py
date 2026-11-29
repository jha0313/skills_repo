#!/usr/bin/env python3
"""보고판. 상태 폴더를 읽어 누가 움직일 차례인지 나누고, 지금 볼 것 3개를 고른다.

읽기만 한다. 파일을 쓰거나 네트워크를 쓰지 않는다. 돌리는 명령은 auto.json에 적힌 시험 명령을 셸이 읽을 수 있는지 보는 `sh -n` 하나다(읽기만 하고 실행하지 않는다).
정렬: 사람 차례 → 마감(7일 이내, 지난 것 먼저) → 막힌 것 → focus.md 우선순위.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import unicodedata
from pathlib import Path

RESULTS = ("done", "needs-decision", "needs-human", "blocked", "failed")
KINDS = ("ship", "run", "scout")
KEYS = ("RESULT", "SUMMARY", "EVIDENCE", "FILES", "ARTIFACTS", "PR", "DECISION", "HUMAN", "FOLLOWUPS")
AUTO_FILE = "auto.json"   # 묻지 않고 하는 머지를 켠 프로젝트와 gate.py가 모두 "예"라고 한 승인. auto.py만 쓴다
BAD = "\ufffd"       # 읽지 못한 글자
TASK_ID = r"[a-z0-9][a-z0-9-]*"
SEG = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"   # 호스트 이름의 한 조각(63자까지)
REPO_URL = rf"https://{LABEL}(?:\.{LABEL})*/{SEG}/{SEG}"
PR_URL = REPO_URL + r"/pull/[1-9][0-9]*"
METHODS = ("squash", "merge", "rebase")
WINDOW = 7          # 마감을 앞당겨 보는 날 수
FAR = 10**6
DONE_SHOWN = 10


def clean(raw):
    """바이트 → 글. 주석은 지운다."""
    return re.sub(r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), raw.decode("utf-8-sig", "replace"), flags=re.S)


def read(path):
    """없으면 None. 폴더이거나 읽을 수 없으면 빈 글로 보고 '깨짐'으로 다룬다."""
    try:
        return clean(path.read_bytes())
    except FileNotFoundError:
        return None
    except OSError:
        return ""


def short(text, limit=160):
    text = " ".join("".join(c if c.isprintable() else " " for c in text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def days_until(text, today):
    """YYYY-MM-DD로 시작하면 남은 날 수, 아니면 None."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})\b", text)
    try:
        return (datetime.date.fromisoformat(m[1]) - today).days if m else None
    except ValueError:
        return None


def due_label(days):
    return f"지남 {-days}일" if days < 0 else "오늘" if days == 0 else f"D-{days}"


def read_focus(text, today, warn):
    order, deadlines = {}, []
    for number, line in enumerate((text or "").splitlines(), 1):
        line = re.sub(r"^\s*(?:[-*]|\d+[.)])\s+", "", line).strip()
        if not line or line.startswith("#"):
            continue
        dated = re.match(r"\d{4}-\d{2}-\d{2}\s+([\w.-]+)\s*:\s*(.+)", line)
        days = days_until(line, today)
        name = re.match(r"([\w.-]+)\s*(?::|$)", line)
        if dated and days is not None:
            deadlines.append((days, dated[1], dated[2]))
        elif name and not re.match(r"\d{4}-", line):
            order.setdefault(name[1], len(order))
        else:
            warn.append(f"focus.md {number}번째 줄을 읽지 못함: {short(line, 60)}")
    return order, deadlines


def one_line(value):
    """한 줄로 옮겨도 글자가 달라지지 않는 글인가. 비지 않았고, 앞뒤에 공백이 없고, 줄바꿈·제어 문자·보이지 않는 글자·깨진 글자가 없다."""
    return (isinstance(value, str) and bool(value) and value == value.strip() and BAD not in value
            and not any(unicodedata.category(c)[0] in "CZ" and c != " " for c in value))


def name_ok(value):
    """프로젝트 이름. brief의 `project:`와 글자 그대로 견준다."""
    return one_line(value) and not re.search(r"[ /|<>]", value)


def branch_ok(value):
    """git이 브랜치 이름으로 받는 것 가운데 좁은 것만. 조각마다 글자나 숫자로 시작하고, `..`과 조각 끝의 `.`·`.lock`이 없고, `HEAD`가 아니다."""
    return (isinstance(value, str) and re.fullmatch(rf"{SEG}(/{SEG})*", value) is not None and ".." not in value and value != "HEAD"
            and not any(part.endswith((".", ".lock")) for part in value.split("/")))


def command_ok(value):
    """한 줄이고 셸이 읽을 수 있고 돌릴 것이 있는 명령인가(따옴표가 닫혔고 구문 오류가 없고 주석뿐이 아니다). `sh -n`은 읽기만 하고 실행하지 않는다."""
    try:
        return (one_line(value) and bool(shlex.split(value, comments=True))
                and subprocess.run(["sh", "-n", "-c", value], capture_output=True, timeout=10).returncode == 0)
    except (ValueError, OSError, subprocess.SubprocessError):
        return False


def stamp_ok(value):
    """`YYYY-MM-DD HH:MM`으로 적은 실제 시각인가."""
    try:
        return isinstance(value, str) and datetime.datetime.strptime(value, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M") == value
    except ValueError:
        return False


def shaped(pattern):
    return lambda value: isinstance(value, str) and re.fullmatch(pattern, value) is not None


# auto.json의 칸과 값. 칸이 모자라도 남아도 틀린 것이다
AUTO_RULE = {"since": stamp_ok, "repo": lambda v: shaped(REPO_URL)(v) and not v.endswith(".git") and ".." not in v and len(v.split("/")[2]) <= 253,
             "base": branch_ok, "method": lambda v: isinstance(v, str) and v in METHODS,
             "test": command_ok, "said": one_line}
AUTO_GRANT = {"project": name_ok, "url": shaped(PR_URL), "head": shaped(r"[0-9a-f]{40}"), "at": stamp_ok,
              "nonce": shaped(r"[0-9a-f]{12}")}   # 승인마다 새로 뽑는다. 같은 분에 같은 값으로 다시 승인해도 지문이 달라진다


def auto_problem(data):
    """auto.json의 내용이 틀과 다른 까닭. 맞으면 None."""
    if not isinstance(data, dict) or set(data) != {"version", "projects", "grants"}:
        return "맨 위 칸이 version·projects·grants가 아니다"
    if type(data["version"]) is not int or data["version"] != 1:
        return "version이 1이 아니다"
    for group, shape, key_ok in (("projects", AUTO_RULE, name_ok), ("grants", AUTO_GRANT, shaped(TASK_ID))):
        if not isinstance(data[group], dict):
            return f"{group}가 이름으로 찾는 묶음이 아니다"
        for key, item in data[group].items():
            where = f"{group}의 '{short(key, 40)}'"
            if not key_ok(key):
                return f"{where}: 이름이 틀렸다"
            if not isinstance(item, dict) or set(item) != set(shape):
                return f"{where}: 칸이 모자라거나 남는다({'·'.join(shape)}이어야 한다)"
            wrong = [k for k, ok in shape.items() if not ok(item[k])]
            if wrong:
                return f"{where}: {'·'.join(wrong)} 칸의 값이 틀렸다"
            if group == "grants" and item["project"] not in data["projects"]:
                return f"{where}: 켜지 않은 프로젝트의 승인이다"
            if group == "grants" and not item["url"].lower().startswith(data["projects"][item["project"]]["repo"].lower() + "/pull/"):
                return f"{where}: 켠 저장소 밖의 PR이다"
    return None


def read_auto(home):
    """상태 폴더의 auto.json → ({"version", "projects": {이름: 켠 것}, "grants": {작업: 승인}}, 읽지 못한 까닭 | None).
    묻지 않고 하는 권한은 이 파일에서만 읽는다. 없으면 모두 꺼짐이다. UTF-8이 아니거나, JSON이 아니거나, 같은 칸이 두 번 나오거나,
    칸이 하나라도 모자라거나 남거나 값이 틀리면 파일 전체를 꺼진 것으로 본다."""
    empty = {"version": 1, "projects": {}, "grants": {}}

    def once(pairs):
        if len({k for k, _ in pairs}) != len(pairs):
            raise ValueError
        return dict(pairs)

    def refuse(_):
        raise ValueError

    try:
        raw = (home / AUTO_FILE).read_bytes()
    except FileNotFoundError:
        return empty, None
    except OSError:
        return empty, "파일을 읽을 수 없다"
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=once, parse_constant=refuse)
    except (ValueError, RecursionError):
        return empty, "UTF-8로 적은 JSON이 아니거나 같은 칸이 두 번 나온다"
    why = auto_problem(data)
    return (empty, why) if why else (data, None)


def stopped(home, project):
    """그 프로젝트에서 사람을 기다리거나(needs-human. 롤백 실패가 이것으로 온다) 결과를 읽지 못한 열린 작업들. 풀릴 때까지 묻지 않고 하지 않는다.
    '롤백 실패'라는 글자를 찾지 않는다. 그 글자가 잘리거나 깨져도 멈춤이 풀리지 않게, needs-human이면 무엇이든 멈춘다.
    Codex 작업자의 결과는 옮기기 전까지 out/에 있으니 거기도 본다. 비었거나, 글자가 깨졌거나, RESULT를 읽지 못한 결과도 멈춤이다.
    brief를 읽지 못했거나 글자가 깨져 어느 프로젝트의 작업인지 믿을 수 없으면 이 프로젝트의 것으로 본다."""
    found, root = [], home / "tasks"
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        brief = read(folder / "brief.md") or ""
        head = read_brief(brief)
        if head.get("project") and BAD not in brief and (head["project"] != project or head.get("closed")):
            continue
        for place in ("result.md", "out/result.md"):
            body = read(folder / place)
            if body is None:
                continue
            if not body or BAD in body or read_result(body)["RESULT"] in ("needs-human", "broken"):
                found.append(folder.name)
                break
    return found


def read_brief(text):
    head = {}
    for line in text.splitlines():
        if line.startswith("## "):
            break
        m = re.match(r"([a-z]+):[ \t]*(.*)$", line)
        if m:
            head[m[1]] = m[2].strip()
    return head


def read_result(text):
    found, key = {}, None
    for line in text.splitlines():
        m = re.match(r"([A-Z]+):[ \t]*(.*)$", line)
        if m and m[1] in KEYS:
            key = m[1]
            found.setdefault(key, []).append(m[2])
        elif key and not line.startswith("```"):
            found[key].append(line)
    values = {v.strip().lower() for v in re.findall(r"^RESULT:(.*)$", text, re.M)}
    out = {k: "\n".join(v).strip() for k, v in found.items()}
    out["RESULT"] = values.pop() if len(values) == 1 else ""
    if out["RESULT"] not in RESULTS:
        out["RESULT"] = "broken"
    return out


def load_task(folder, today, warn):
    """(그룹, 사람 차례인가, 막혔나, 한 줄 설명)을 정한다."""
    task = {"id": short(folder.name, 60), "project": "?", "kind": "?", "due": None, "human": False, "stuck": False}

    def put(group, note, human=False, stuck=False):
        task.update(group=group, note=note, human=human, stuck=stuck)
        return task

    text = read(folder / "brief.md")
    if text is None:
        return put("내 차례", "brief.md가 없음. 무슨 작업인지 확인 필요", stuck=True)
    head = read_brief(text)
    task["project"], task["kind"] = short(head.get("project"), 40) or "?", short(head.get("kind"), 20) or "?"
    if task["kind"] not in KINDS:
        warn.append(f"{task['id']}: kind가 ship·run·scout가 아님 ({task['kind']})")
    if head.get("due"):
        task["due"] = days_until(head["due"], today)
        if task["due"] is None:
            warn.append(f"{task['id']}: due를 읽지 못함 ({short(head['due'], 40)})")

    body = read(folder / "result.md")
    result = read_result(body) if body is not None else {}
    state = result.get("RESULT")
    mark = ""
    if state == "done":
        mark = hashlib.sha256((folder / "result.md").read_bytes()).hexdigest()[:8]
    checked = head.get("checked", "")
    fresh = bool(mark) and checked.startswith(mark)

    if head.get("closed"):
        note = short(head["closed"])
        return put("끝남", note + (" (확인 기록 없음)" if state == "done" and not fresh else ""))
    if head.get("ask"):
        return put("내 차례", "답을 기다림: " + short(head["ask"]), human=True)
    if state == "broken":
        return put("내 차례", "result.md의 RESULT를 읽지 못함. 완료로 치지 않음", stuck=True)
    if state in ("needs-human", "needs-decision"):
        why = result.get("HUMAN" if state == "needs-human" else "DECISION") or result.get("SUMMARY")
        return put("내 차례", f"{state}: {short(why) or '이유가 비어 있음'}", human=True)
    if state in ("blocked", "failed"):
        return put("내 차례", f"{state}: {short(result.get('SUMMARY')) or '이유가 비어 있음'}", stuck=True)
    if state == "done" and not result.get("EVIDENCE"):
        return put("내 차례", "done이라는데 EVIDENCE가 비어 있음. 완료로 치지 않음", stuck=True)
    if state == "done":
        label = "확인됨" if fresh else f"{'확인 뒤 결과가 바뀜' if checked else '확인 전(작업자의 말)'}, 지문 {mark}"
        return put("읽을 것", f"{label}: {short(result.get('SUMMARY')) or '요약 없음'}")
    if body is None and (folder / "out" / "result.md").is_file():
        return put("내 차례", "out/result.md가 있음. 결과를 작업 폴더로 옮기고 다시 본다", stuck=True)
    if head.get("started"):
        where = f", 작업자 {short(head['worker'], 60)}" if head.get("worker") else ""
        return put("작업 중", f"시작 {short(head['started'], 30)}, 결과 없음{where}")
    return put("작업 중", "시작 전")


def line_of(item):
    due = f" · {due_label(item['due'])}" if item["due"] is not None else ""
    where = f"{item['project']}/{item['kind']}" if item["kind"] != "마감" else item["project"]
    return f"{item['id']} · {where}{due} · {item['note']}"


def board(home, today):
    warn, tasks = [], []
    order, deadlines = read_focus(read(home / "focus.md"), today, warn)
    root = home / "tasks"
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if folder.is_dir() and not folder.name.startswith("."):
            tasks.append(load_task(folder, today, warn))
    open_tasks = [t for t in tasks if t["group"] != "끝남"]

    dated = []
    for days, project, what in sorted(deadlines):
        mine = [t for t in open_tasks if t["project"] == project]
        if days <= WINDOW:  # 같은 날 작업이 있어도 그 마감을 맡았다는 뜻은 아니다. 이름을 숨기지 않는다
            note = f"{short(what)} ({f'열린 작업 {len(mine)}개' if mine else '맡긴 작업 없음'})"
            dated.append({"id": "마감", "project": project, "kind": "마감", "due": days, "human": False,
                          "stuck": False, "group": "마감", "note": note})

    def key(item):
        due = FAR if item["due"] is None else item["due"]
        return (not item["human"], due if due <= WINDOW else FAR, not item["stuck"],
                order.get(item["project"], FAR), due, item["id"])

    soon = [t for t in open_tasks if t["group"] != "작업 중" or (t["due"] is not None and t["due"] <= WINDOW)]
    ranked = sorted(soon + dated, key=key)
    top, groups = ranked[:3], {}
    for name in ("내 차례", "읽을 것", "작업 중", "마감", "끝남"):
        groups[name] = sorted((i for i in tasks + dated if i["group"] == name), key=key)

    out = [f"상태 폴더: {home} · 오늘 {today}"]
    if order:
        out.append("우선순위: " + " > ".join(order))
    auto, why = read_auto(home)
    if why:
        warn.append(f"{AUTO_FILE}: {why}. 묻지 않고 하는 머지는 모두 꺼진 것으로 본다")
    for name, rule in auto["projects"].items():
        stuck = stopped(home, name)
        noted = f", {short(stuck[0], 40)}이(가) 사람을 기다리거나 결과를 읽지 못해 풀릴 때까지 멈춤" if stuck else ""
        out.append(f"묻지 않고: {short(name, 40)} merge → {rule['base']} ({rule['since']} 켬, 머지 뒤 시험: {short(rule['test'], 80)}{noted})")
    out.append(f"== 지금 볼 것 ({len(top)})")
    out += [f"  {n}. {line_of(i)}" for n, i in enumerate(top, 1)] or ["  없음"]
    rest = [(name, sum(all(i is not t for t in top) for i in items)) for name, items in groups.items()]
    out.append("나머지: " + " · ".join(f"{name} {count}" for name, count in rest if name != "마감" or count))
    for name, items in groups.items():
        if name == "마감" and not items:
            continue
        out.append(f"== {name} ({len(items)})")
        shown = items[:DONE_SHOWN] if name == "끝남" else items
        out += [f"  - {line_of(i)}" for i in shown]
        if len(shown) < len(items):
            out.append(f"  외 {len(items) - len(shown)}개")
    if warn:
        out += [f"== 경고 ({len(warn)})"] + [f"  - {w}" for w in warn]
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description="비서실장 보고판(읽기 전용)")
    parser.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
    parser.add_argument("--today", type=datetime.date.fromisoformat, default=datetime.date.today(), help="YYYY-MM-DD")
    args = parser.parse_args()
    home = Path(args.home).expanduser()
    if not home.is_dir():
        print(f"상태 폴더가 없음: {home} (빈 보고판이 아니다. CHIEF_OF_STAFF_HOME을 확인할 것)", file=sys.stderr)
        return 2
    print(board(home, args.today))
    return 0


if __name__ == "__main__":
    sys.exit(main())
