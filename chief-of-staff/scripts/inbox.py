#!/usr/bin/env python3
"""보고판. 상태 폴더를 읽어 누가 움직일 차례인지 나누고, 지금 볼 것 3개를 고른다.

읽기만 한다. 파일을 쓰거나 네트워크를 쓰지 않는다. 실행하는 명령은 디스크를 재는 `df` 하나다.
둘째 줄에 디스크 사용률·한도와 디스크 대기열(disk_queue.py)에서 기다리는 작업을 보인다.
정렬: 사람 차례 → 마감(7일 이내, 지난 것 먼저) → 막힌 것 → focus.md 우선순위.
"""
import argparse
import datetime
import hashlib
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True   # 설치된 스킬 폴더에 __pycache__를 남기지 않는다
sys.path.append(str(Path(__file__).resolve().parent))   # -I로 돌리면 이 폴더가 경로에 없다
import disk  # noqa: E402

RESULTS = ("done", "needs-decision", "needs-human", "blocked", "failed")
KINDS = ("ship", "run", "scout")
KEYS = ("RESULT", "SUMMARY", "EVIDENCE", "FILES", "ARTIFACTS", "PR", "DECISION", "HUMAN", "FOLLOWUPS")
WINDOW = 7          # 마감을 앞당겨 보는 날 수
FAR = 10**6
DONE_SHOWN = 10
LESSONS_MAX = 20


def has_receipt(text):
    """한 줄의 명령 → 수치 결과만 인정한다. 말로 한 통과 주장이나 다른 필드는 제외한다."""
    for line in text.splitlines():
        match = re.fullmatch(
            r"\s*(?:[-*] )?([^→]+?)\s+→\s+(?:(?:종료 코드|exit code):?\s+-?\d+|[1-9]\d* passed|통과 [1-9]\d*개)\s*", line)
        if match and match[1].strip(" `"):
            return True
    return False


def read(path):
    """없으면 None. 폴더이거나 읽을 수 없으면 빈 글로 보고 '깨짐'으로 다룬다."""
    try:
        text = path.read_bytes().decode("utf-8-sig", "replace")
    except FileNotFoundError:
        return None
    except OSError:
        return ""
    return re.sub(r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)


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


def load_task(folder, today, warn, receipts_from=None):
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
    task["manager"] = head.get("manager", "")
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
    fresh = bool(mark) and (checked == mark or checked.startswith(mark + " "))
    direct = fresh and checked.startswith(mark + " 직접 확인: ") and has_receipt(checked[len(mark + " 직접 확인: "):])
    started = days_until(head.get("started", ""), receipts_from) if receipts_from is not None else None
    legacy = started is not None and started < 0
    missing = state == "done" and not legacy and not has_receipt(result.get("EVIDENCE", "")) and not direct
    flag = "근거 없음: " if missing else ""

    if head.get("closed"):
        note = short(head["closed"])
        return put("끝남", flag + note + (" (확인 기록 없음)" if state == "done" and not fresh else ""))
    if head.get("ask"):
        return put("내 차례", flag + "답을 기다림: " + short(head["ask"]), human=True)
    if state == "broken":
        return put("내 차례", "result.md의 RESULT를 읽지 못함. 완료로 치지 않음", stuck=True)
    if state in ("needs-human", "needs-decision"):
        why = result.get("HUMAN" if state == "needs-human" else "DECISION") or result.get("SUMMARY")
        return put("내 차례", f"{state}: {short(why) or '이유가 비어 있음'}", human=True)
    if state in ("blocked", "failed"):
        return put("내 차례", f"{state}: {short(result.get('SUMMARY')) or '이유가 비어 있음'}", stuck=True)
    if missing:
        why = "EVIDENCE가 비어 있음" if not result.get("EVIDENCE") else "EVIDENCE에 명령 → 종료 코드(또는 통과 수)가 없음"
        return put("내 차례", f"근거 없음: {why}. 직접 확인 필요, 지문 {mark}", stuck=True)
    if state == "done" and legacy and not result.get("EVIDENCE"):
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


def manager_rows(tasks):
    """매니저별로 접되 내 차례의 질문·오류·근거 부족은 모두 그대로 남긴다."""
    managed = {}
    visible = []
    for task in tasks:
        if task.get("manager"):
            managed.setdefault((task["project"], task["manager"]), []).append(task)
        if not task.get("manager") or task["group"] == "내 차례":
            visible.append(task)
    rows = []
    for (project, manager), items in sorted(managed.items()):
        working = sum(t["group"] in ("작업 중", "읽을 것") for t in items)
        human = sum(t["group"] == "내 차례" for t in items)
        done = sum(t["group"] == "끝남" for t in items)
        rows.append(f"{project} · 매니저 {short(manager, 60)} · 작업 중 {working} · 사람 차례 {human} · 끝남 {done}")
    return visible, rows


def disk_line(home, fake, warn):
    """디스크 사용률·한도와 대기열 한 줄. 한도 이상이면 새로 만들지 않는다는 것을 함께 적는다."""
    import disk_queue  # disk_queue가 이 파일의 read_brief를 쓴다. 여기서 불러야 서로 물리지 않는다
    try:
        ids = [item["id"] for item in disk_queue.load(home)]
        waiting = f"대기열 {len(ids)}개" + (f"({', '.join(ids)})" if ids else "")
    except disk_queue.BadQueue as err:
        ids, waiting = [], "대기열 읽지 못함"
        warn.append(str(err))
    now = disk.gate(home, fake=fake)
    if now["verdict"] == "모름":
        return f"디스크: 재지 못함({now['error']}) · {waiting}"
    line = f"디스크: {disk.shown(now['now'])}% 사용 · 한도 {now['limit']:g}%"
    if now["verdict"] == "보류":
        return line + f" 이상이라 새 작업 공간·세션을 만들지 않는다 · {waiting}"
    return line + f" · {waiting}" + (". `disk_queue.py next`로 나갈 것을 본다" if ids else "")


def board(home, today, fake_disk=None):
    warn, tasks = [], []
    receipts_from = None
    cutoff = read(home / "receipts-from")
    if cutoff is not None:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cutoff.strip()):
                raise ValueError
            receipts_from = datetime.date.fromisoformat(cutoff.strip())
        except ValueError:
            warn.append("receipts-from 날짜를 읽지 못함. 모든 작업에 영수증 검사 적용")
    lessons = read(home / "lessons.md")
    count = sum(bool(line.strip()) and not line.lstrip().startswith("#") for line in (lessons or "").splitlines())
    if count > LESSONS_MAX:
        warn.append(f"배운 것 {count}줄 — 합치세요")
    order, deadlines = read_focus(read(home / "focus.md"), today, warn)
    root = home / "tasks"
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if folder.is_dir() and not folder.name.startswith("."):
            tasks.append(load_task(folder, today, warn, receipts_from))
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

    visible, managers = manager_rows(tasks)
    soon = [t for t in visible if t["group"] != "끝남" and
            (t["group"] != "작업 중" or (t["due"] is not None and t["due"] <= WINDOW))]
    ranked = sorted(soon + dated, key=key)
    top, groups = ranked[:3], {}
    for name in ("내 차례", "읽을 것", "작업 중", "마감", "끝남"):
        groups[name] = sorted((i for i in visible + dated if i["group"] == name), key=key)

    out = [f"상태 폴더: {home} · 오늘 {today}", disk_line(home, fake_disk, warn)]
    if order:
        out.append("우선순위: " + " > ".join(order))
    if managers:
        out.append(f"== 프로젝트 매니저 ({len(managers)})")
        out += [f"  - {row}" for row in managers]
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
    parser.add_argument("--disk", help="시험용. 디스크를 재는 대신 읽을 disk.py measure --json 파일")
    args = parser.parse_args()
    home = Path(args.home).expanduser()
    if not home.is_dir():
        print(f"상태 폴더가 없음: {home} (빈 보고판이 아니다. CHIEF_OF_STAFF_HOME을 확인할 것)", file=sys.stderr)
        return 2
    print(board(home, args.today, args.disk))
    return 0


if __name__ == "__main__":
    sys.exit(main())
