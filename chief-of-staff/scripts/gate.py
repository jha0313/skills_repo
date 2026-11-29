#!/usr/bin/env python3
"""머지·배포·push를 묻지 않고 해도 되는지 조건을 하나씩 확인한다. 표준 라이브러리만, 네트워크 없음.
읽기만 한다(git도 읽는 명령만). 실행하지 않고, 파일을 쓰지 않는다.

  gh pr view <URL> --json state,isDraft,url,headRefOid,baseRefOid,mergeable,statusCheckRollup,files,changedFiles,mergeCommit > pr.json
  gate.py --task <id> --action merge --pr pr.json --reviewed <리뷰한 커밋> --review <판정 파일> --blocking 0 --irreversible no
  gate.py --task <id> --action deploy --pr pr.json --commit <배포할 커밋> --irreversible no
  gate.py --task <id> --action push
  gate.py --task <id> --action merge --pr pr.json --basis yes --approved <사용자가 "응"이라고 한 커밋>

--pr           gh가 낸 PR JSON 파일(`-`는 표준 입력). 방금 읽은 것을 준다
--reviewed     리뷰어가 본 head 커밋. 지금 head와 다르면 기준 브랜치만 합친 것인지 patch-id로 본다
--review       리뷰 판정 원문 파일. --blocking은 거기 남은 막는 지적 수
--irreversible 되돌릴 수 없는 변경(DB·비밀값·환경 변수·결제)이 있나. diff를 읽고 yes | no로 답한다
--repo         patch-id를 잴 저장소(기본은 brief의 workspace)
--basis        rule(기본. 표에 그 행동이 켜져 있다) | words(이 작업에서 사용자가 "알아서 해"라고 했다) | yes(같은 물음에 받은 지난 "응"을 다시 쓴다)
               words와 yes는 표에 `words`가 켜져 있어야 한다. yes는 --approved의 커밋과 대상이 같을 때만 예다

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

ACTIONS = ("merge", "deploy", "push")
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


def moved_only_by_base(args, head, pr, seen):
    """seen에서 지금 head로 바뀐 것이 기준 브랜치만 합친 것인가. → (같은가, 설명)."""
    pr_head = str(pr.get("headRefOid") or "")
    if same(pr_head, seen or ""):
        return True, f"그 커밋이 지금 head {pr_head[:7]}와 같다"
    repo, base = args.repo or head.get("workspace", ""), str(pr.get("baseRefOid") or "")
    ids = [None, None]
    if repo and all(re.fullmatch(SHA, c or "") for c in (base, seen, pr_head)):
        ids = [patch_id(repo, base, c) for c in (seen, pr_head)]
    ok = bool(ids[0]) and ids[0] == ids[1]
    return ok, f"head가 {(seen or '?')[:7]} → {pr_head[:7] or '?'}로 바뀌었고 " + (
        "patch-id가 같다(기준 브랜치만 합쳤다)" if ok else "patch-id가 다르거나 재지 못했다")


def judge(args, home, pr):
    """→ (조건 목록 [(예인가, 이름, 설명)], 적을 줄에 쓸 값)."""
    out, folder = [], home / "tasks" / args.task
    add = lambda ok, name, detail: out.append((bool(ok), name, detail))  # noqa: E731

    brief = inbox.read(folder / "brief.md")
    head = inbox.read_brief(brief or "")
    project = head.get("project", "")
    rule = inbox.read_auto(inbox.read(home / "projects.md"), []).get(project) or {}
    need = args.action if args.basis == "rule" else "words"
    on = need in rule.get("allow", ())
    written = on and inbox.rule_written(inbox.read(home / "decisions.md"), rule["since"])
    add(on and written, "켜짐",
        f"{project or '?'}의 묻지 않고 하는 것에 {need}이(가) 없다" if not on else
        f"{need}, 켠 날 {rule['since']}" + ("" if written else "의 규칙이 decisions.md에 없다"))
    values = {"project": project, "since": rule.get("since", ""), "target": "", "test": "", "rollback": "",
              "url": str(pr.get("url") or "<PR URL>")}
    if args.action == "push":
        add(head.get("kind") == "ship", "ship 작업", f"kind {head.get('kind') or '?'}. push와 PR은 ship 작업자만 한다")
        return out, values

    pr_head, files = str(pr.get("headRefOid") or ""), pr.get("files")
    values["target"] = pr_head if args.action == "merge" else args.commit or ""
    if args.action == "merge":
        open_ = pr.get("state") == "OPEN" and pr.get("isDraft") is False and pr.get("mergeable") == "MERGEABLE"
        add(open_ and re.fullmatch(SHA, pr_head), "PR",
            f"state {pr.get('state')}, draft {pr.get('isDraft')}, mergeable {pr.get('mergeable')}")
        green, detail = checks_green(pr.get("statusCheckRollup"))
        add(green, "CI", detail)
    if args.basis == "yes":  # 사용자가 이 대상에 이미 답했다. 대상이 같은지만 더 본다
        asked = re.fullmatch(SHA, args.approved or "") and any(
            args.approved[:7] in line for line in (inbox.read(home / "decisions.md") or "").splitlines())
        add(asked, "지난 승인", f"decisions.md에 커밋 {(args.approved or '?')[:7]}이(가) 적힌 줄이 " + ("있다" if asked else "없다"))
        if args.action == "merge":
            ok, detail = moved_only_by_base(args, head, pr, args.approved)
            add(ok, "같은 대상", "승인받은 커밋: " + detail)
        else:
            add(re.fullmatch(SHA, args.commit or "") and same(args.approved or "", args.commit or ""), "같은 대상",
                f"승인받은 커밋 {(args.approved or '?')[:7]}, 배포할 커밋 {(args.commit or '?')[:7]}")
        return out, values

    body = inbox.read(folder / "result.md")
    result = inbox.read_result(body) if body is not None else {}
    mark = hashlib.sha256((folder / "result.md").read_bytes()).hexdigest()[:8] if result.get("RESULT") == "done" else ""
    checked = bool(mark) and head.get("checked", "").startswith(mark)
    add(checked, "확인됨", f"result.md가 done이고 checked가 지문 {mark}로 시작한다" if checked else
        "result.md가 done이 아니거나 비서실장이 확인(checked)하지 않았다")

    if args.action == "merge":
        ok, detail = moved_only_by_base(args, head, pr, args.reviewed)
        add(ok, "리뷰한 head", "리뷰한 커밋: " + detail + ("" if ok else ". 다시 리뷰한다"))
        review = Path(args.review) if args.review else None
        seen = bool(review) and review.is_file() and review.stat().st_size > 0
        add(seen and args.blocking == 0, "막는 지적",
            "리뷰 판정 파일이 없다" if not seen else f"남은 막는 지적 {args.blocking if args.blocking is not None else '?'}개")
    else:
        merged = pr.get("mergeCommit") if isinstance(pr.get("mergeCommit"), dict) else {}
        ok = pr.get("state") == "MERGED" and re.fullmatch(SHA, values["target"]) and same(str(merged.get("oid") or ""), values["target"])
        add(ok, "머지된 커밋", f"PR state {pr.get('state')}, 머지 커밋 {str(merged.get('oid') or '?')[:7]}, 배포할 커밋 {values['target'][:7] or '?'}")

    paths = [str(f.get("path", "")) for f in files if isinstance(f, dict)] if isinstance(files, list) else []
    risky = [p for p in paths if RISKY.search(p)]
    whole = isinstance(files, list) and pr.get("changedFiles") == len(files) and bool(paths)
    if not whole:
        detail = "파일 목록을 다 받지 못했다"
    elif risky:
        detail = "이름이 걸린 파일: " + ", ".join(inbox.short(p, 60) for p in risky[:5])
    else:
        detail = "없다고 답했고 걸리는 파일 이름도 없다" if args.irreversible == "no" else "--irreversible no라는 답이 없다"
    add(args.irreversible == "no" and whole and not risky, "되돌릴 수 없는 변경", detail)

    values["test"] = rule.get("test") or result.get("AFTER", "")
    source = "projects.md: " if rule.get("test") else "작업자의 AFTER: "
    add(values["test"], "배포 뒤 시험", source + inbox.short(values["test"], 120) if values["test"] else
        "projects.md의 배포 뒤 시험도, 작업자 result의 AFTER도 비어 있다")
    values["rollback"] = rule.get("rollback", "")
    add(values["rollback"], "되돌리기", inbox.short(values["rollback"], 120) if values["rollback"] else "projects.md의 되돌리기가 비어 있다")
    return out, values


def one_line(text):
    return " ".join(str(text).split()).replace(" | ", " / ")


def main(argv=None):
    parser = argparse.ArgumentParser(description="머지·배포·push를 묻지 않고 해도 되는지 조건을 확인한다.")
    parser.add_argument("--task", required=True, help="작업 id")
    parser.add_argument("--action", required=True, choices=ACTIONS)
    parser.add_argument("--basis", default="rule", choices=["rule", "words", "yes"], help="무엇을 근거로 묻지 않나")
    parser.add_argument("--pr", help="(merge·deploy) gh pr view --json의 출력 파일(`-`는 표준 입력)")
    parser.add_argument("--reviewed", help="(merge) 리뷰어가 본 head 커밋")
    parser.add_argument("--review", help="(merge) 리뷰 판정 원문 파일")
    parser.add_argument("--blocking", type=int, help="(merge) 남은 막는 지적 수")
    parser.add_argument("--commit", help="(deploy) 배포할 커밋")
    parser.add_argument("--approved", help="(--basis yes) 사용자가 승인한 커밋")
    parser.add_argument("--irreversible", choices=["yes", "no"], help="되돌릴 수 없는 변경이 있나")
    parser.add_argument("--repo", help="patch-id를 잴 저장소. 기본은 brief의 workspace")
    parser.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
    parser.add_argument("--now", help="시험용 현재 시각(ISO 8601)")
    args = parser.parse_args(argv)
    if args.action == "push" and args.basis == "yes":
        parser.error("--basis yes는 merge와 deploy에만 쓴다")
    if args.action != "push" and not args.pr:
        parser.error("merge와 deploy에는 --pr이 있어야 한다")

    home = Path(args.home).expanduser()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.task) or not (home / "tasks" / args.task / "brief.md").is_file():
        print(f"gate.py: 작업 {inbox.short(args.task, 60)}의 brief.md가 없음: {home}", file=sys.stderr)
        return 2
    pr = {}
    if args.action != "push":
        try:
            pr = json.loads(sys.stdin.read() if args.pr == "-" else Path(args.pr).read_text("utf-8"))
            if not isinstance(pr, dict):
                raise ValueError
        except (OSError, ValueError):
            print("gate.py: PR JSON을 읽지 못함", file=sys.stderr)
            return 2

    found, v = judge(args, home, pr)
    missed = [name for ok, name, _ in found if not ok]
    print(f"묻지 않고 진행: {'아니오' if missed else '예'} · {args.action} · 근거 {args.basis} · 작업 {args.task} · 프로젝트 {v['project'] or '?'}")
    print("조건:")
    for ok, name, detail in found:
        print(f"  [{'예' if ok else '아니오'}] {name}: {detail}")
    if missed:
        print(f"안 맞은 조건 {len(missed)}개({', '.join(missed)}). 고치게 하거나 사용자에게 묻는다. 묻지 않고 실행하지 않는다")
        return 1
    when = (datetime.datetime.fromisoformat(args.now) if args.now else datetime.datetime.now()).strftime("%Y-%m-%d %H:%M")
    names = ", ".join(name for _, name, _ in found)
    # 사용자의 말은 스크립트가 모른다. 원문 자리는 비서실장이 decisions.md의 그 줄에서 그대로 옮긴다
    by = {"rule": f"규칙: {v['since']}", "words": '원문: "<알아서 하라는 말 전체>"', "yes": '원문: "<지난 답 전체>"(다시 씀)'}[args.basis]
    kind = {"rule": "자동", "words": "자동", "yes": "승인 다시 씀"}[args.basis]
    if args.action == "push":
        print("brief의 지시에 적을 줄:")
        print(f"- push와 PR: 묻지 않고 한다({by}, {when}). 강제 push는 하지 않는다")
        what = "이 작업의 브랜치와 PR"
    else:
        command = (f"gh pr merge {v['url']} --match-head-commit {v['target']} <프로젝트의 머지 방식 옵션>" if args.action == "merge"
                   else "<projects.md에 적힌 그 프로젝트의 배포 명령>")
        what = f"{v['url']} head {v['target']}" if args.action == "merge" else f"커밋 {v['target']}({v['url']})"
        after = "" if args.basis == "yes" else f"시험: {one_line(v['test'])} | 되돌리기: {one_line(v['rollback'])} | "
        print("brief의 승인받은 행동에 적을 줄:")
        print(f"- {when} {by} | 행동: {args.action} | 대상: {what} | 명령: {command} | {after}결과: 아직")
    print("decisions.md에 적을 줄:")
    print(f"- {when} {v['project']}/{args.task} {kind}({args.action}) | {by} | 대상: {what} | 조건: gate.py 모두 예({names}) | 사용: 아직")
    return 0


if __name__ == "__main__":
    sys.exit(main())
