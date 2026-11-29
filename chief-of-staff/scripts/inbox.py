#!/usr/bin/env python3
"""보고판. 상태 폴더를 읽어 누가 움직일 차례인지 나누고, 지금 볼 것 3개를 고른다.

읽기만 한다. 파일을 쓰거나 명령을 실행하거나 네트워크를 쓰지 않는다.
정렬: 사람 차례 → 마감(7일 이내, 지난 것 먼저) → 막힌 것 → focus.md 우선순위.
"""
import argparse
import datetime
import hashlib
import os
import re
import sys
from pathlib import Path

RESULTS = ("done", "needs-decision", "needs-human", "blocked", "failed")
KINDS = ("ship", "run", "scout")
KEYS = ("RESULT", "SUMMARY", "EVIDENCE", "FILES", "ARTIFACTS", "PR", "AFTER", "DECISION", "HUMAN", "FOLLOWUPS")
AUTO_HEAD = "## 묻지 않고 하는 것"   # projects.md의 표. 없거나 비어 있으면 모두 묻는다
AUTO_WORDS = ("merge", "deploy", "push", "words")
AUTO_COLS = ("이름", "켠 날", "하는 것", "저장소", "배포 명령", "배포 뒤 시험", "써도 되는 것")
PROJECT_HEAD = "# 프로젝트"
PROJECT_COLS = ("이름", "기준 브랜치", "밖으로 나가는 명령")   # gate.py가 읽는 칸
CUT = "\x00"        # 주석이 있던 자리. 표의 줄 안에 있으면 그 줄은 읽지 못한 줄이다
BAD = "\ufffd"       # 읽지 못한 글자. 깨진 바이트와 파일에 들어 있던 NUL이 이것이 된다
STAMP = r"(\d{4}-\d\d-\d\d)\s+((?:[01]\d|2[0-3]):[0-5]\d)"   # 기록 줄의 날짜와 시각
CODE_TAGS = "pre|script|style|textarea|xmp"   # 줄 첫머리에서 열면 닫힐 때까지 안의 글을 그대로 보이는 HTML 블록
WINDOW = 7          # 마감을 앞당겨 보는 날 수
FAR = 10**6
DONE_SHOWN = 10


def clean(raw, mark=""):
    """바이트 → 글. 주석은 지우고 그 자리에 mark를 남긴다. mark를 주면(권한을 읽는 파일) 닫히지 않은 주석 아래는 줄마다 mark를 붙인다.
    글은 남기니 그 아래의 끈 줄과 철회는 읽히고, mark가 붙은 줄이라 켜는 줄·승인·표로는 읽히지 않는다."""
    text = raw.decode("utf-8-sig", "replace").replace(CUT, BAD)
    text = re.sub(r"<!--.*?-->", lambda m: mark + "\n" * m[0].count("\n"), text, flags=re.S)
    head, opened, tail = text.partition("<!--") if mark else (text, "", "")
    return head + (mark + tail.replace("\n", "\n" + mark) if opened else "")


def read(path, mark=""):
    """없으면 None. 폴더이거나 읽을 수 없으면 빈 글로 보고 '깨짐'으로 다룬다."""
    try:
        return clean(path.read_bytes(), mark)
    except FileNotFoundError:
        return None
    except OSError:
        return ""


def unfenced(text):
    """코드 블록 밖의 줄만 그대로 낸다. 블록의 줄은 "`"로 바꿔 낸다(표가 거기서 끊긴다).
    닫는 줄은 여는 줄과 같은 글자이고 그보다 짧지 않아야 한다. 닫히지 않은 블록은 끝까지 블록이다.
    백틱 뒤에 백틱이 또 나오는 줄은 한 줄 안의 코드라 블록을 열지 않는다. 줄 첫머리의 `<pre>` 같은 HTML 블록도 닫힐 때까지 블록이다."""
    fence = tag = None
    for line in (text or "").splitlines():
        m = re.match(r" {0,3}(`{3,}|~{3,})(.*)$", line)
        if tag:
            tag = None if re.search(rf"</{tag}\s*>", line, re.I) else tag
        elif fence:
            fence = None if m and m[1][0] == fence[0] and len(m[1]) >= len(fence) and not m[2].strip() else fence
        elif m and not (m[1][0] == "`" and "`" in m[2]):
            fence = m[1]
        else:
            opened = re.match(rf" {{0,3}}<({CODE_TAGS})\b", line, re.I)
            if not opened:
                yield line
                continue
            tag = None if re.search(rf"</{opened[1]}\s*>", line[opened.end():], re.I) else opened[1]
        yield "`"


def said(line):
    """기록 줄의 `원문: "<말>"`에서 따옴표까지 포함한 말. 따옴표가 닫히지 않았거나 말이 비었으면 None.
    줄 끝의 `| 사용:` 칸은 원문이 아니다."""
    use = list(re.finditer(r"\s*\|\s*사용:", line))
    m = re.search(r'원문:\s*(".*")\s*$', line[:use[-1].start()] if use else line)
    return m[1] if m and m[1][1:-1].strip() else None


def records(text):
    """decisions.md의 줄마다 (줄, 기록으로 읽어도 되나). 기록 한 건은 한 줄이다.
    코드 블록 안의 줄, 주석이 끼어 있던 줄, 글자가 깨진 줄은 읽지 않는다. 원문의 따옴표가 닫히지 않은 기록(여러 줄로 옮긴 말)이
    나오면 그 아래 줄은 그 말의 일부일 수 있으니 끝까지 읽지 않는다. 닫는 따옴표는 원문의 끝(뒤에 `|`, `(`, 줄 끝)에 있어야 한다.
    끄는 줄과 철회는 부르는 쪽에서 어느 줄이든 본다."""
    inside = False
    for line in unfenced(text):
        yield line, not inside and CUT not in line and BAD not in line
        use = list(re.finditer(r"\s*\|\s*사용:", line))
        front = line[:use[-1].start()] if use else line
        if re.match(r"-\s", line) and re.search(r'원문:\s*"', front) and not re.search(r'원문:\s*".*"\s*(?:[|(]|$)', front):
            inside = True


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


def cells(line):
    """표의 한 줄 → 칸들. `\\|`는 칸 안의 글자다. `|`로 끝나지 않은 줄(끝 칸이 잘렸을 수 있다)은 None."""
    parts = re.split(r"(?<!\\)\|", line.strip())
    return [c.replace("\\|", "|").strip() for c in parts[1:-1]] if len(parts) > 2 and not parts[-1] else None


def tables(text):
    """표의 줄마다 (제목 줄, 머리 칸들, {머리 칸: 값} | None, 첫 칸). 코드 블록 안은 읽지 않는다.
    머리 바로 아래에 칸 수가 같은 구분선이 없으면 표가 아니다. 빈 줄이나 다른 글이 끼면 표는 거기서 끝난다.
    칸 수가 머리와 다르거나, `|`로 끝나지 않았거나, 주석이 끼어 있었거나, 글자가 깨진 줄은 None이다(첫 칸은 이름을 알아보는 데만 쓴다)."""
    title, head, ready = "", None, False
    for line in unfenced(text):
        if line.startswith("#"):
            title, head = line.strip(), None
        elif re.match(r" {0,3}\|", line):
            row = cells(line.replace(CUT, ""))
            broken = CUT in line or BAD in line or row is None
            row = row or [c.strip() for c in line.replace(CUT, "").strip().split("|")[1:]]   # 잘린 줄은 첫 칸(이름)만 알아본다
            ruler = bool(row) and all(re.fullmatch(r":?-+:?", c) for c in row)
            if head is None:
                head, ready = (() if broken else tuple(row)), False
            elif not ready:
                ready = bool(head) and ruler and len(row) == len(head) and not broken
                head = head if ready else ()
            elif not ruler:
                yield title, head, dict(zip(head, row)) if len(row) == len(head) and not broken else None, (row or [""])[0]
        else:
            head = None


def read_projects(text):
    """projects.md의 프로젝트 표 → {이름: 줄}. gate.py가 읽는 칸이 머리에 없거나, 읽지 못했거나, 두 번 나온 이름은 뺀다."""
    rows, seen = {}, set()
    for title, head, row, first in tables(text):
        if title != PROJECT_HEAD:
            continue
        name = row["이름"] if row and row.get("이름") else first
        if row and all(c in head for c in PROJECT_COLS) and name not in seen:
            rows[name] = row
        else:
            rows.pop(name, None)
        seen.add(name)
    return rows


def read_auto(text, warn):
    """projects.md의 '묻지 않고 하는 것' 표 → {프로젝트: {"since", "allow", "repo", "deploy", "test", "spend"}}.
    머리가 틀과 다른 표, 읽지 못한 줄(칸 수가 다르거나 주석이 낀 줄), 두 번 나온 이름은 꺼진 것으로 본다."""
    rows, seen = {}, set()
    for title, head, item, first in tables(text):
        if title != AUTO_HEAD:
            continue
        name = (item or {}).get("이름", first)
        item = item if item and head == AUTO_COLS else {}
        since = item.get("켠 날", "")
        allow = [w for w in re.split(r"[,·\s]+", item.get("하는 것", "")) if w]
        try:
            datetime.date.fromisoformat(since)
            good = bool(name) and all(w in AUTO_WORDS for w in allow) and bool(allow or item.get("써도 되는 것"))
        except ValueError:
            good = False
        if name in seen:
            rows.pop(name, None)
            warn.append(f"projects.md: 묻지 않고 하는 것에 '{short(name, 40)}'이(가) 두 번 있음. 꺼진 것으로 본다")
        elif not good:
            warn.append(f"projects.md: 묻지 않고 하는 것의 '{short(name, 40) or '?'}' 줄을 읽지 못함. 꺼진 것으로 본다")
        else:
            rows[name] = {"since": since, "allow": allow, "repo": item["저장소"], "deploy": item["배포 명령"],
                          "test": item["배포 뒤 시험"], "spend": item["써도 되는 것"]}
        seen.add(name)
    return rows


def rollback_failed(home, project):
    """그 프로젝트에서 '롤백 실패'로 사람을 기다리는 열린 작업들. 풀릴 때까지 묻지 않고 하지 않는다.
    Codex 작업자의 결과는 옮기기 전까지 out/에 있으니 거기도 본다. 있는데 읽지 못한 결과도 멈춤으로 본다.
    brief를 읽지 못해 어느 프로젝트의 작업인지 모르면 이 프로젝트의 것으로 본다."""
    found, root = [], home / "tasks"
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        head = read_brief(read(folder / "brief.md") or "")
        if head.get("project") and (head["project"] != project or head.get("closed")):
            continue
        for place in ("result.md", "out/result.md"):
            body = read(folder / place)
            result = read_result(body) if body else {}
            if body == "" or (result.get("RESULT") == "needs-human" and "롤백 실패" in result.get("HUMAN", "")):
                found.append(folder.name)
                break
    return found


def rule_written(decisions, since, project, word):
    """사용자가 켠 규칙이 decisions.md에 있고 그 뒤에 끄지 않았는가.
    켠 줄은 `- <켠 날> <HH:MM> <프로젝트> 규칙 켬(<낱말들>) | 원문: "<말>"`이어야 한다. 시각이 틀렸거나, 원문이 비었거나 따옴표가
    닫히지 않았거나, 주석이 끼어 있었거나, 글자가 깨졌거나, 코드 블록이나 여러 줄로 옮긴 말 안에 있는 줄은 켠 줄이 아니다. 끈 줄은 `- <날짜> <시각> <프로젝트> 규칙 끔(<낱말들>)`로 시작하면 된다(괄호가 비면 모두 끈다).
    이름이 일부만 같은 다른 프로젝트의 줄이나 원문 속의 글자로는 켜지지 않는다."""
    name, on = re.escape(project), False
    turn_on = re.compile(rf"-\s+{STAMP}\s+{name}\s+규칙\s*켬\(([^)]*)\)\s*\|\s*원문:")
    turn_off = re.compile(rf"-\s+\S+\s+\S+\s+{name}\s+규칙\s*끔\(([^)]*)\)")
    for line, whole in records(decisions):
        off, m = turn_off.match(line.replace(CUT, "")), turn_on.match(line)
        if off:
            words = [w for w in re.split(r"[·,\s]+", off[1]) if w]
            on = on and bool(words) and word not in words
        elif m and whole and said(line) and m[1] == since and word in re.split(r"[·,\s]+", m[3]):
            on = True
    return on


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
    decisions, listed = read(home / "decisions.md", CUT), read(home / "projects.md", CUT)
    known = read_projects(listed)
    for name, rule in read_auto(listed, warn).items():
        words = rule["allow"] + (["spend"] if rule["spend"] else [])
        missing = [w for w in words if not rule_written(decisions, rule["since"], name, w)]
        noted = f", decisions.md에 그 날의 {'·'.join(missing)} 규칙이 없거나 그 뒤에 꺼서 그것은 꺼진 것으로 본다" if missing else ""
        noted += "" if name in known else ", 프로젝트 표에 이 프로젝트의 줄이 없어 모두 꺼진 것으로 본다"
        stuck = rollback_failed(home, name)
        noted += f", {short(stuck[0], 40)}의 롤백 실패가 풀릴 때까지 멈춤" if stuck else ""
        spend = f"써도 되는 것: {short(rule['spend'], 80)}" if rule["spend"] else ""
        what = " · ".join(x for x in ("·".join(rule["allow"]), spend) if x)
        out.append(f"묻지 않고: {short(name, 40)} {what} ({rule['since']} 켬{noted})")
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
