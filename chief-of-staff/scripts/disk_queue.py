#!/usr/bin/env python3
"""디스크 대기열. 디스크 때문에 띄우지 못한 작업을 넣은 순서대로 적어 두고, 자리가 나면 꺼낼 것을 정한다. 표준 라이브러리만.

  disk_queue.py add <작업 id> --need-gb 2 [--why "…"]   넣는다. 같은 id는 하나다(자리와 넣은 때는 그대로, 크기와 까닭만 새 값)
  disk_queue.py list                                    넣은 순서대로 보인다
  disk_queue.py next                                    지금 나갈 수 있는 것 하나. 있으면 종료 코드 0, 없으면 1, 재지 못하면 2
  disk_queue.py done <작업 id>                          띄웠으니 뺀다
  disk_queue.py drop <작업 id>                          띄우지 않고 뺀다

next는 넣은 순서대로 보며 disk.py의 판정이 허용인 첫 작업을 낸다. 앞의 큰 것이 못 나가도 뒤의 작은 것이 먼저 나간다.
한 번에 하나만 낸다. 띄우고 done을 한 뒤 다시 돌린다. next는 파일을 바꾸지 않는다.
쓰는 파일은 상태 폴더의 disk-queue.json 하나다. 임시 파일에 쓴 뒤 바꿔치기한다. 깨진 파일은 덮어쓰지 않고 멈춘다.
아무것도 띄우거나 지우지 않는다.
"""
import argparse
import datetime as dt
import json
import math
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True   # 설치된 스킬 폴더에 __pycache__를 남기지 않는다
sys.path.append(str(Path(__file__).resolve().parent))   # -I로 돌리면 이 폴더가 경로에 없다
import disk  # noqa: E402
import inbox  # noqa: E402

FILE = "disk-queue.json"
ID = re.compile(r"[a-z0-9][a-z0-9-]*")


class BadQueue(ValueError):
    pass


def load(home):
    """→ 넣은 순서의 [{"id", "need_gb", "why", "added"}]. 파일이 없으면 빈 목록, 모양이 다르면 BadQueue."""
    try:
        data = json.loads((Path(home) / FILE).read_text("utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as err:
        raise BadQueue(f"{FILE}을 읽지 못함: {type(err).__name__}. 고치거나 옮긴 뒤 다시 돌린다") from None
    items = data.get("items") if isinstance(data, dict) and set(data) == {"items"} else None
    ok = isinstance(items, list) and all(
        isinstance(i, dict) and set(i) == {"id", "need_gb", "why", "added"}
        and isinstance(i["id"], str) and ID.fullmatch(i["id"])
        and not isinstance(i["need_gb"], bool) and isinstance(i["need_gb"], (int, float)) and math.isfinite(i["need_gb"]) and i["need_gb"] >= 0
        and isinstance(i["why"], str) and isinstance(i["added"], str) for i in items)
    if not ok or len({i["id"] for i in items}) != len(items):
        raise BadQueue(f"{FILE}을 읽지 못함: 모양이 다름. 고치거나 옮긴 뒤 다시 돌린다")
    return items


def save(home, items):
    """임시 파일에 다 쓴 뒤 바꿔치기한다. 쓰다 죽어도 옛 파일이 그대로 남는다."""
    path = Path(home) / FILE
    temp = path.with_name(f"{FILE}.{os.getpid()}.tmp")
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({"items": items}, ensure_ascii=False, indent=1) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def brief_problem(home, tid):
    """대기열에 있을 수 없는 까닭. brief가 있고 닫히지 않았으면 None."""
    text = inbox.read(Path(home) / "tasks" / tid / "brief.md")
    if not text:
        return "brief가 없는 작업"
    return "닫힌 작업" if inbox.read_brief(text).get("closed") else None


def pick(home, items, path=None, fake=None):
    """넣은 순서대로 보며 지금 나갈 첫 작업을 고른다. → (id | None, 줄마다 상태를 붙인 목록, 지금의 디스크 판정)."""
    now = disk.gate(home, 0.0, path, fake)
    chosen, rows = None, []
    for item in items:
        problem = brief_problem(home, item["id"])
        if chosen:
            state, note = "기다림", ""
        elif problem:
            state, note = "건너뜀", f"{problem}. drop 한다"
        elif now["verdict"] == "모름":
            state, note = "모름", ""
        else:   # 한 번 잰 값으로 모든 줄을 판정한다
            verdict = disk.judge(now["seen"], now["limit"], item["need_gb"])
            if verdict["verdict"] == "허용":
                chosen, state, note = item["id"], "나갈 것", ""
            else:
                state, note = "보류", verdict["why"]
        rows.append({**item, "state": state, "note": note})
    return chosen, rows, now


def describe(number, item):
    return f"  {number}. {item['id']} · 필요 {item['need_gb']:g} GiB"


def main(argv=None):
    parser = argparse.ArgumentParser(description="디스크 때문에 기다리는 작업의 대기열")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("add", "list", "next", "done", "drop"):
        sub = commands.add_parser(name)
        sub.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
        if name in ("add", "done", "drop"):
            sub.add_argument("id", help="작업 id")
        if name == "add":
            sub.add_argument("--need-gb", type=float, required=True, help="새로 쓸 크기(GiB). 작업 공간을 만들지 않으면 0")
            sub.add_argument("--why", default="", help="기다리는 까닭 한 줄")
            sub.add_argument("--now", help="시험용 현재 시각(ISO 8601)")
        if name == "next":
            sub.add_argument("--path", help="상태 폴더 대신 잴 경로")
            sub.add_argument("--disk", help="시험용. 재는 대신 읽을 disk.py measure --json 파일")
            sub.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    home = Path(args.home).expanduser()

    def stop(message, code=2):
        print("disk_queue.py: " + message, file=sys.stderr)
        return code

    try:
        items = load(home)
    except BadQueue as err:
        return stop(str(err))

    if args.command == "add":
        if not ID.fullmatch(args.id):
            return stop("작업 id는 소문자·숫자·하이픈이어야 함")
        if not math.isfinite(args.need_gb) or not 0 <= args.need_gb <= 1e6:
            return stop("--need-gb는 0 이상의 숫자여야 함")
        problem = brief_problem(home, args.id)
        if problem:
            return stop(f"{problem}은 넣지 않는다: {args.id}")
        need = int(args.need_gb) if args.need_gb.is_integer() else args.need_gb
        why = " ".join(args.why.split())
        old = next((i for i in items if i["id"] == args.id), None)
        if old:
            old.update(need_gb=need, why=why or old["why"])
        else:
            added = args.now or dt.datetime.now().astimezone().isoformat(timespec="seconds")
            items.append({"id": args.id, "need_gb": need, "why": why, "added": added})
        save(home, items)
        place = [i["id"] for i in items].index(args.id) + 1
        print(f"{'이미 있음' if old else '넣음'}: {args.id} · 순서 {place} · 필요 {need:g} GiB · 대기열 {len(items)}개")
        return 0

    if args.command in ("done", "drop"):
        rest = [i for i in items if i["id"] != args.id]
        if len(rest) == len(items):
            return stop(f"대기열에 없음: {args.id}", 1)
        save(home, rest)
        print(f"{'꺼냄' if args.command == 'done' else '뺌'}: {args.id}({'띄움' if args.command == 'done' else '띄우지 않음'}) · 남은 대기열 {len(rest)}개")
        return 0

    if args.command == "list":
        print(f"대기열 {len(items)}개")
        for number, item in enumerate(items, 1):
            print(describe(number, item) + f" · 넣은 때 {item['added']}" + (f" · {item['why']}" if item["why"] else ""))
        return 0

    chosen, rows, now = pick(home, items, args.path, args.disk)
    code = 2 if now["verdict"] == "모름" else 0 if chosen else 1
    if args.json:
        print(json.dumps({"next": chosen, "items": rows, "disk": now}, ensure_ascii=False))
        return code
    if code == 2:
        print(f"나갈 것: 없음({now['why']})")
        return code
    if chosen:
        print(f"나갈 것: {chosen}")
    else:
        print("나갈 것: 없음(" + (f"기다리는 {len(rows)}개 가운데 지금 나갈 수 있는 것이 없다" if rows else "대기열이 비었다") + ")")
    print(f"대기열 {len(rows)}개 · {now['why']}")
    for number, row in enumerate(rows, 1):
        print(describe(number, row) + f" · {row['state']}" + (f"({row['note']})" if row["note"] else ""))
    if chosen:
        print(f"할 일: {chosen}을(를) 띄운 뒤 disk_queue.py done {chosen}. 그다음 next를 다시 돌린다(한 번에 하나)")
    return code


if __name__ == "__main__":
    sys.exit(main())
