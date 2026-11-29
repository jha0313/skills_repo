#!/usr/bin/env python3
"""묻지 않고 하는 머지를 켜고, 끄고, gate.py가 모두 "예"라고 한 머지를 승인으로 적는다. 표준 라이브러리만, 네트워크 없음.
상태 폴더의 auto.json을 쓰는 것은 이 스크립트뿐이다. 그 파일을 손으로 고치지 않는다. 명령마다 decisions.md에 사람이 읽을
한 줄을 덧붙인다. 그 줄은 기록일 뿐이고 권한은 auto.json에서만 읽는다. 머지하지 않는다. 시험 명령도 돌리지 않고 셸이 읽을 수
있는지만 본다(`sh -n`). 한 번에 한 명령만 고치게 상태 폴더를 잠그고 돈다.

  auto.py on --project <이름> --repo https://<호스트>/<소유자>/<저장소> --base <기준 브랜치> --method squash|merge|rebase \\
             --test '<머지 뒤에 돌릴 셸 명령 한 줄>' --said '<켜라는 사용자의 말 전체>'
  auto.py off --project <이름> --said '<끄라는 사용자의 말 전체>'
  gh pr view <URL> --json state,isDraft,url,headRefOid,baseRefName,baseRefOid,mergeable,mergeStateStatus,statusCheckRollup,files,changedFiles \\
    | auto.py grant --task <id> --pr - --reviewed <리뷰한 커밋> --review <판정 파일> --blocking 0 --irreversible no

on     사용자가 켜라고 말했을 때만 돌린다. 이미 켜져 있으면 새 값으로 바꾸고 그 프로젝트의 앞선 승인을 지운다
off    그 프로젝트를 끄고 그 프로젝트의 승인을 지운다. 아직 실행하지 않은 줄은 작업자의 직전 확인이 "아니오"를 낸다
grant  gate.py와 같은 조건을 본다. 모두 "예"일 때만 승인을 적고 brief의 승인받은 행동에 옮길 줄을 낸다

종료 코드 0은 적었다. 1은 조건이 안 맞아 적지 않았다. 2는 입력이나 파일을 읽지 못해 적지 않았다.
값은 모두 한 줄이다(여러 줄로 온 말은 줄바꿈을 " / "로 바꿔 준다). 비밀값은 [가림]으로 바꿔 준다.
"""
import argparse
import contextlib
import datetime
import fcntl
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate  # noqa: E402
import inbox  # noqa: E402


@contextlib.contextmanager
def locked(home):
    """읽고 고쳐 쓰는 동안 다른 auto.py 명령이 끼지 못하게 상태 폴더를 잠근다. 잠금 파일을 따로 만들지 않는다."""
    held = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield
    finally:
        os.close(held)


def parses(command):
    """셸이 읽을 수 있는 명령인가. 읽히기만 하고 실행되지 않는다."""
    try:
        return subprocess.run(["sh", "-n", "-c", command], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def load(home):
    """지금의 auto.json. 읽지 못하면 None(그때는 이미 모두 꺼져 있다)."""
    data, why = inbox.read_auto(home)
    if why:
        print(f"auto.py: {inbox.AUTO_FILE}을 읽지 못해 적지 않음({why}). 지금은 모두 꺼져 있다. 사용자에게 알리고 파일을 치운 뒤 다시 켠다", file=sys.stderr)
    return None if why else data


def save(home, data):
    """틀에 맞을 때만, 한 번에 바꿔 쓴다. 쓰다 끊겨도 반쯤 적힌 파일이 남지 않는다."""
    why = inbox.auto_problem(data)
    if why:
        raise ValueError(why)
    path = home / inbox.AUTO_FILE
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", "utf-8")
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def note(home, line):
    """decisions.md에 사람이 읽을 한 줄을 덧붙인다."""
    path = home / "decisions.md"
    old = path.read_bytes() if path.exists() else b""
    with open(path, "ab") as f:
        f.write((b"" if not old or old.endswith(b"\n") else b"\n") + line.encode("utf-8") + b"\n")
    return line


def save_or_say(home, data, undone):
    """쓰지 못했으면 방금 덧붙인 기록이 사실이 아니라는 줄을 남기고 실패를 그대로 올린다."""
    try:
        save(home, data)
    except OSError:
        note(home, undone)
        raise


def turn_on(args, home, when):
    data = load(home)
    if data is None:
        return 2
    data["projects"][args.project] = {"since": when, "repo": args.repo, "base": args.base, "method": args.method,
                                      "test": args.test, "said": args.said}
    data["grants"] = {t: g for t, g in data["grants"].items() if g["project"] != args.project}
    why = inbox.auto_problem(data) or (None if parses(args.test) else "--test를 셸이 읽지 못한다(구문 오류)")
    if why:
        print(f"auto.py: 켜지 않음. {why}", file=sys.stderr)
        return 2
    line = note(home, f'- {when} {args.project} 규칙 켬(merge) | 원문: "{args.said}" | 저장소 {args.repo} · 기준 브랜치 {args.base} · '
                      f"머지 방식 {args.method} · 머지 뒤 시험: {args.test}")   # 기록이 먼저다. 여기서 끊기면 켜지지 않은 채로 남는다
    save_or_say(home, data, f"- {when} {args.project} 위의 규칙 켬은 적히지 않았다({inbox.AUTO_FILE}을 쓰지 못함). 앞선 값이 그대로다")
    print(f"켰다: {args.project}의 머지({home / inbox.AUTO_FILE})")
    print(f"decisions.md에 적은 줄:\n{line}")
    return 0


def turn_off(args, home, when):
    data = load(home)
    if data is None:
        return 2
    if not inbox.name_ok(args.project) or not inbox.one_line(args.said):
        print("auto.py: 끄지 않음. --project나 --said가 한 줄로 적을 수 있는 글이 아니다", file=sys.stderr)
        return 2
    was = data["projects"].pop(args.project, None)
    dropped = sorted(t for t, g in data["grants"].items() if g["project"] == args.project)
    data["grants"] = {t: g for t, g in data["grants"].items() if g["project"] != args.project}
    save(home, data)   # 끄는 것은 파일이 먼저다. 기록을 적다 끊겨도 꺼져 있다
    line = note(home, f'- {when} {args.project} 규칙 끔(merge) | 원문: "{args.said}"' + (f" | 지운 승인: {', '.join(dropped)}" if dropped else ""))
    print(f"껐다: {args.project}" if was else f"{args.project}은(는) 켜져 있지 않았다. 끄라는 말만 적었다")
    if dropped:
        print(f"지운 승인: {', '.join(dropped)}. 아직 머지하지 않은 줄은 작업자의 직전 확인이 아니오를 낸다. "
              "이미 머지된 줄은 철회로 바꾸지 않고 시험과 되돌리기를 끝내게 한다")
    print(f"decisions.md에 적은 줄:\n{line}")
    return 0


def grant(args, when):
    code, home, v = gate.check(args)
    if code:
        return code
    data = load(home)
    if data is None:
        return 2
    data["grants"][args.task] = {"project": v["project"], "url": v["url"], "head": v["head"], "at": when}
    why = inbox.auto_problem(data)
    if why:
        print(f"auto.py: 승인을 적지 않음. {why}", file=sys.stderr)
        return 2
    what = f"{v['url']} head {v['head']} 기준 브랜치 {v['base']}"
    again = shlex.join(["python3", "-I", str(Path(gate.__file__).resolve()), "--home", str(home.resolve()), "--task", args.task,
                        "--still-on", "--grant", gate.stamp(data["projects"][v["project"]], data["grants"][args.task])])
    line = note(home, f"- {when} {v['project']}/{args.task} 자동(merge) | 규칙: {v['since']} | 대상: {what} | "
                      f"조건: gate.py 모두 예({v['names']}) | 사용: 아직")
    save_or_say(home, data, f"- {when} {v['project']}/{args.task} 위의 자동(merge)은 적히지 않았다({inbox.AUTO_FILE}을 쓰지 못함)")
    print("brief의 승인받은 행동에 적을 줄(들여 쓴 세 줄까지 그대로):")
    print(f"- {when} 규칙: {v['since']} | 행동: merge | 대상: {what} | 명령: {v['command']} | 결과: 아직")
    print(f"  시험: {v['test']}")
    print(f"  되돌리기: {v['rollback']}")
    print(f"  직전 확인: {again}")
    print(f"decisions.md에 적은 줄:\n{line}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="묻지 않고 하는 머지를 켜고, 끄고, 승인을 적는다(auto.json을 쓰는 유일한 길).")
    home = {"default": os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", "help": "상태 폴더"}
    sub = parser.add_subparsers(dest="command", required=True)
    on = sub.add_parser("on", help="프로젝트의 머지를 켠다")
    on.add_argument("--repo", required=True, help="PR이 있어야 할 저장소 주소")
    on.add_argument("--base", required=True, help="PR이 향해야 할 기준 브랜치")
    on.add_argument("--method", required=True, choices=inbox.METHODS, help="머지 방식")
    on.add_argument("--test", required=True, help="머지 뒤에 돌릴 셸 명령 한 줄. 종료 코드 0이 통과다")
    off = sub.add_parser("off", help="프로젝트의 머지를 끈다")
    for each in (on, off):
        each.add_argument("--project", required=True, help="brief의 project에 적는 이름")
        each.add_argument("--said", required=True, help="사용자의 말 전체(한 줄)")
        each.add_argument("--home", **home)
    given = sub.add_parser("grant", help="조건이 모두 예일 때 승인을 적는다")
    gate.options(given)
    given.set_defaults(still_on=False)
    for each in (on, off, given):
        each.add_argument("--now", help="시험용 현재 시각(ISO 8601)")
    args = parser.parse_args(argv)
    if args.command == "grant" and not args.pr:
        parser.error("--pr이 있어야 한다")

    when = (datetime.datetime.fromisoformat(args.now) if args.now else datetime.datetime.now()).strftime("%Y-%m-%d %H:%M")
    home = Path(args.home).expanduser()
    if not home.is_dir():
        print(f"auto.py: 상태 폴더가 없음: {home}", file=sys.stderr)
        return 2
    try:
        with locked(home):
            return grant(args, when) if args.command == "grant" else (turn_on if args.command == "on" else turn_off)(args, home, when)
    except OSError as error:
        print(f"auto.py: 파일을 쓰지 못함({error.__class__.__name__}). {inbox.AUTO_FILE}과 decisions.md의 마지막 줄을 확인한다", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
