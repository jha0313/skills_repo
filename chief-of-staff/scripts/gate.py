#!/usr/bin/env python3
"""머지·배포를 묻지 않고 해도 되는지 조건을 하나씩 확인한다. 표준 라이브러리만, 네트워크 없음.
읽기만 한다(git도 읽는 명령만). 실행하지 않고, 파일을 쓰지 않는다.

  gh pr view <URL> --json state,isDraft,url,headRefOid,baseRefOid,mergeable,statusCheckRollup,files,changedFiles,mergeCommit > pr.json
  gate.py --task <id> --action merge --pr pr.json --reviewed <리뷰한 커밋> --review <판정 파일> --blocking 0 --irreversible no
  gate.py --task <id> --action deploy --pr pr.json --commit <배포할 커밋> --irreversible no

--pr           gh가 낸 PR JSON 파일(`-`는 표준 입력). 방금 읽은 것을 준다
--reviewed     리뷰어가 본 head 커밋. 지금 head와 다르면 기준 브랜치만 합친 것인지 patch-id로 본다
--review       리뷰 판정 원문 파일. --blocking은 거기 남은 막는 지적 수
--irreversible 되돌릴 수 없는 변경(DB·비밀값·환경 변수·결제)이 있나. diff를 읽고 yes | no로 답한다
--repo         patch-id를 잴 저장소(기본은 brief의 workspace)

종료 코드 0은 모든 조건이 "예"다. brief와 decisions.md에 적을 줄을 함께 낸다.
1은 하나라도 "아니오"다. 고치게 하거나 사용자에게 묻는다. 2는 입력을 읽지 못한 것이다.
켜는 곳은 상태 폴더 projects.md의 '묻지 않고 하는 것' 표 하나다. 표가 없거나 비어 있으면 늘 1이다.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inbox  # noqa: E402

ACTIONS = ("merge", "deploy")
GREEN = ("SUCCESS", "NEUTRAL", "SKIPPED")
SHA = r"[0-9a-f]{7,40}"
# 이름만 보고 거르는 것이다. 통과해도 --irreversible의 답은 따로 받는다
RISKY = re.compile(r"(^|/)(migrations?|migrate)(/|$)|\.sql$|schema\.prisma$|(^|/)\.env|(^|/)secrets?(/|\.|$)"
                   r"|billing|payment|stripe|checkout", re.I)


def same(a, b):
    return bool(a) and bool(b) and (a.startswith(b) or b.startswith(a))


def patch_id(repo, base, commit):
    """기준에서 갈라진 뒤의 변경 전체의 patch-id. 재지 못하면 None."""
    try:
        def git(*args, data=None):
            return subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True, check=True, timeout=60).stdout
        fork = git("merge-base", base, commit).decode().strip()
        return (git("patch-id", "--stable", data=git("diff", fork, commit)).decode().split() or [None])[0]
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def checks_green(rollup):
    if not isinstance(rollup, list) or not rollup:
        return False, "검사가 하나도 없다"
    bad = []
    for item in rollup:
        item = item if isinstance(item, dict) else {}
        state = item.get("conclusion") if item.get("status") == "COMPLETED" else item.get("state") or item.get("status")
        if state not in GREEN:
            bad.append(f"{inbox.short(str(item.get('name') or item.get('context') or '?'), 40)}={state or '?'}")
    return not bad, f"검사 {len(rollup)}개 모두 통과" if not bad else "통과가 아닌 검사: " + ", ".join(bad[:5])


def judge(args, home, pr):
    """→ (조건 목록 [(예인가, 이름, 설명)], 적을 줄에 쓸 값)."""
    out, folder = [], home / "tasks" / args.task
    add = lambda ok, name, detail: out.append((bool(ok), name, detail))  # noqa: E731

    brief = inbox.read(folder / "brief.md")
    head = inbox.read_brief(brief or "")
    project = head.get("project", "")
    rule = inbox.read_auto(inbox.read(home / "projects.md"), []).get(project)
    on = bool(rule) and args.action in rule["allow"]
    written = on and inbox.rule_written(inbox.read(home / "decisions.md"), rule["since"])
    add(on and written, "켜짐",
        f"{project or '?'}의 묻지 않고 하는 것에 {args.action}이(가) 없다" if not on else
        f"켠 날 {rule['since']}" + ("" if written else "의 규칙이 decisions.md에 없다"))

    body = inbox.read(folder / "result.md")
    result = inbox.read_result(body) if body is not None else {}
    mark = hashlib.sha256((folder / "result.md").read_bytes()).hexdigest()[:8] if result.get("RESULT") == "done" else ""
    checked = bool(mark) and head.get("checked", "").startswith(mark)
    add(checked, "확인됨", f"result.md가 done이고 checked가 지문 {mark}로 시작한다" if checked else
        "result.md가 done이 아니거나 비서실장이 확인(checked)하지 않았다")

    pr_head, files = str(pr.get("headRefOid") or ""), pr.get("files")
    paths = [str(f.get("path", "")) for f in files if isinstance(f, dict)] if isinstance(files, list) else []
    if args.action == "merge":
        target = pr_head
        open_ = pr.get("state") == "OPEN" and pr.get("isDraft") is False and pr.get("mergeable") == "MERGEABLE"
        add(open_ and re.fullmatch(SHA, pr_head), "PR",
            f"state {pr.get('state')}, draft {pr.get('isDraft')}, mergeable {pr.get('mergeable')}")
        green, detail = checks_green(pr.get("statusCheckRollup"))
        add(green, "CI", detail)
        if same(pr_head, args.reviewed or ""):
            add(True, "리뷰한 head", f"리뷰한 커밋이 지금 head {pr_head[:7]}와 같다")
        else:
            repo = args.repo or head.get("workspace", "")
            base = str(pr.get("baseRefOid") or "")
            ids = [patch_id(repo, base, c) for c in (args.reviewed, pr_head)] if (
                repo and all(re.fullmatch(SHA, c or "") for c in (base, args.reviewed, pr_head))) else [None, None]
            add(ids[0] and ids[0] == ids[1], "리뷰한 head",
                f"head가 {(args.reviewed or '?')[:7]} → {pr_head[:7] or '?'}로 바뀌었고 " +
                ("patch-id가 같다(기준 브랜치만 합쳤다)" if ids[0] and ids[0] == ids[1] else "patch-id가 다르거나 재지 못했다. 다시 리뷰한다"))
        review = Path(args.review) if args.review else None
        seen = bool(review) and review.is_file() and review.stat().st_size > 0
        add(seen and args.blocking == 0, "막는 지적",
            "리뷰 판정 파일이 없다" if not seen else f"남은 막는 지적 {args.blocking if args.blocking is not None else '?'}개")
    else:
        target = args.commit or ""
        merged = pr.get("mergeCommit") if isinstance(pr.get("mergeCommit"), dict) else {}
        ok = pr.get("state") == "MERGED" and re.fullmatch(SHA, target) and same(str(merged.get("oid") or ""), target)
        add(ok, "머지된 커밋", f"PR state {pr.get('state')}, 머지 커밋 {str(merged.get('oid') or '?')[:7]}, 배포할 커밋 {target[:7] or '?'}")

    risky = [p for p in paths if RISKY.search(p)]
    whole = isinstance(files, list) and pr.get("changedFiles") == len(files) and bool(paths)
    if not whole:
        detail = "파일 목록을 다 받지 못했다"
    elif risky:
        detail = "이름이 걸린 파일: " + ", ".join(inbox.short(p, 60) for p in risky[:5])
    else:
        detail = "없다고 답했고 걸리는 파일 이름도 없다" if args.irreversible == "no" else "--irreversible no라는 답이 없다"
    add(args.irreversible == "no" and whole and not risky, "되돌릴 수 없는 변경", detail)

    test = (rule or {}).get("test") or result.get("AFTER", "")
    source = "projects.md: " if (rule or {}).get("test") else "작업자의 AFTER: "
    add(test, "배포 뒤 시험", source + inbox.short(test, 120) if test else "projects.md의 배포 뒤 시험도, 작업자 result의 AFTER도 비어 있다")
    rollback = (rule or {}).get("rollback", "")
    add(rollback, "되돌리기", inbox.short(rollback, 120) if rollback else "projects.md의 되돌리기가 비어 있다")
    return out, {"project": project, "since": (rule or {}).get("since", ""), "target": target, "test": test,
                 "rollback": rollback, "url": str(pr.get("url") or "<PR URL>")}


def one_line(text):
    return " ".join(str(text).split()).replace(" | ", " / ")


def main(argv=None):
    parser = argparse.ArgumentParser(description="머지·배포를 묻지 않고 해도 되는지 조건을 확인한다.")
    parser.add_argument("--task", required=True, help="작업 id")
    parser.add_argument("--action", required=True, choices=ACTIONS)
    parser.add_argument("--pr", required=True, help="gh pr view --json의 출력 파일(`-`는 표준 입력)")
    parser.add_argument("--reviewed", help="(merge) 리뷰어가 본 head 커밋")
    parser.add_argument("--review", help="(merge) 리뷰 판정 원문 파일")
    parser.add_argument("--blocking", type=int, help="(merge) 남은 막는 지적 수")
    parser.add_argument("--commit", help="(deploy) 배포할 커밋")
    parser.add_argument("--irreversible", choices=["yes", "no"], help="되돌릴 수 없는 변경이 있나")
    parser.add_argument("--repo", help="patch-id를 잴 저장소. 기본은 brief의 workspace")
    parser.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
    parser.add_argument("--now", help="시험용 현재 시각(ISO 8601)")
    args = parser.parse_args(argv)

    home = Path(args.home).expanduser()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.task) or not (home / "tasks" / args.task / "brief.md").is_file():
        print(f"gate.py: 작업 {inbox.short(args.task, 60)}의 brief.md가 없음: {home}", file=sys.stderr)
        return 2
    try:
        pr = json.loads(sys.stdin.read() if args.pr == "-" else Path(args.pr).read_text("utf-8"))
        if not isinstance(pr, dict):
            raise ValueError
    except (OSError, ValueError):
        print("gate.py: PR JSON을 읽지 못함", file=sys.stderr)
        return 2

    found, v = judge(args, home, pr)
    missed = [name for ok, name, _ in found if not ok]
    print(f"묻지 않고 진행: {'아니오' if missed else '예'} · {args.action} · 작업 {args.task} · 프로젝트 {v['project'] or '?'}")
    print("조건:")
    for ok, name, detail in found:
        print(f"  [{'예' if ok else '아니오'}] {name}: {detail}")
    if missed:
        print(f"안 맞은 조건 {len(missed)}개({', '.join(missed)}). 고치게 하거나 사용자에게 묻는다. 묻지 않고 실행하지 않는다")
        return 1
    when = (datetime.datetime.fromisoformat(args.now) if args.now else datetime.datetime.now()).strftime("%Y-%m-%d %H:%M")
    command = (f"gh pr merge {v['url']} --match-head-commit {v['target']} <프로젝트의 머지 방식 옵션>" if args.action == "merge"
               else "<projects.md에 적힌 그 프로젝트의 배포 명령>")
    what = f"{v['url']} head {v['target']}" if args.action == "merge" else f"커밋 {v['target']}({v['url']}로 머지됨)"
    names = ", ".join(name for _, name, _ in found)
    print("brief의 승인받은 행동에 적을 줄:")
    print(f"- {when} 규칙: {v['since']} | 행동: {args.action} | 대상: {what} | 명령: {command} | "
          f"시험: {one_line(v['test'])} | 되돌리기: {one_line(v['rollback'])} | 결과: 아직")
    print("decisions.md에 적을 줄:")
    print(f"- {when} {v['project']}/{args.task} 자동({args.action}) | 규칙: {v['since']} | 대상: {what} | "
          f"조건: gate.py 모두 예({names}) | 사용: 아직")
    return 0


if __name__ == "__main__":
    sys.exit(main())
