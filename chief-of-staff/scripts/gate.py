#!/usr/bin/env python3
"""켜 둔 프로젝트의 머지를 묻지 않고 해도 되는지 조건을 하나씩 확인한다. 표준 라이브러리만, 네트워크 없음.
읽기만 한다. 실행하지 않고 파일을 쓰지 않는다. git은 읽는 명령만, 이미 받아 둔 객체로만 돌린다.

  gh pr view <URL> --json state,isDraft,url,headRefOid,baseRefName,baseRefOid,mergeable,mergeStateStatus,statusCheckRollup,files,changedFiles > pr.json
  gate.py --task <id> --pr pr.json --reviewed <리뷰한 커밋> --review <판정 파일> --blocking 0 --irreversible no
  gate.py --task <id> --still-on --grant <승인의 지문>

--pr           gh가 낸 PR JSON 파일(`-`는 표준 입력). 방금 읽은 것을 준다
--reviewed     리뷰어가 본 head 커밋(40자 전체). 지금 head와 다르면 머지 방식이 squash이고 기준 브랜치만 합친 것인지 본다
--review       리뷰 판정 원문 파일. --blocking은 거기 남은 막는 지적 수
--irreversible 되돌릴 수 없는 변경(DB·비밀값·환경 변수·결제)이 있나. diff를 읽고 yes | no로 답한다
--repo         커밋을 비교할 저장소(기본은 brief의 workspace)
--still-on     작업자가 실행 직전에 돌린다. 아직 켜져 있고, 멈춤이 없고, 줄을 낼 때의 승인과 켠 값이 그대로인지만 본다.
               auto.py grant가 낸 명령 그대로 돌린다(--grant는 켠 값과 승인 한 건의 지문)

종료 코드 0은 모든 조건이 "예"다. 1은 하나라도 "아니오"다. 고치게 하거나 사용자에게 묻는다. 2는 입력을 읽지 못한 것이다.
권한은 상태 폴더의 auto.json에서만 읽는다(auto.py가 쓴다). 파일이 없거나, 읽지 못하거나, 칸이 모자라면 늘 1이다.
모두 "예"여도 이 스크립트는 아무것도 적지 않는다. 승인을 적고 brief에 옮길 줄을 받는 것은 같은 인자의 `auto.py grant`다.
받는 행동은 머지 하나다. 배포 명령·push·돈 쓰기·삭제·발송·게시는 받지 않는다.
"""
import argparse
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

PASSED, NOT_RUN = ("SUCCESS",), ("NEUTRAL", "SKIPPED")
SHA = r"[0-9a-f]{40}"
MERGE_READY = ("CLEAN", "HAS_HOOKS")  # 보호 규칙이 막거나(BLOCKED) 뒤처졌거나(BEHIND) 검사가 안 끝났으면 아니다
# 이름만 보고 거르는 것이다. 통과해도 --irreversible의 답은 따로 받는다
RISKY = re.compile(r"(^|/)(migrations?|migrate)(/|$)|\.sql$|(^|/)schema(\.|/|$)|(^|/)\.env|(^|/)secrets?(/|\.|$)"
                   r"|(^|[/_.-])(billing|payments?|checkout)([/_.-]|$)", re.I)
GIT_ENV = {"GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}


def stamp(rule, grant):
    """켠 값과 승인 한 건의 지문. brief 줄의 직전 확인에 들어간다. 켠 값이나 승인이 하나라도 달라지면 달라진다."""
    return hashlib.sha256(json.dumps([rule, grant], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]


def change_id(repo, base, commit):
    """기준에서 갈라진 뒤 바뀐 파일의 목록과 앞뒤 내용(blob 이름)의 지문. 재지 못하면 None.
    내용을 풀어 비교하지 않으니 변환 드라이버나 바깥 diff 도구가 돌지 않는다. 없는 객체를 받아 오지 않고,
    물려받은 GIT_* 환경 변수(추적 파일, 다른 저장소 지정)는 넘기지 않는다."""
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **GIT_ENV}
    try:
        def git(*args):
            return subprocess.run(["git", "-C", repo, "-c", "protocol.allow=never", *args], capture_output=True,
                                  check=True, timeout=60, env=env).stdout
        fork = git("merge-base", base, commit).decode().strip()
        changed = git("diff-tree", "-r", "--no-renames", "--no-commit-id", fork, commit)
        return hashlib.sha256(changed).hexdigest() if changed.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def checks_green(rollup):
    """검사가 모두 끝났고, 실패가 없고, 실제로 통과한 것이 하나 이상인가."""
    if not isinstance(rollup, list) or not rollup:
        return False, "검사가 하나도 없다"
    bad, passed = [], 0
    for item in rollup:
        item = item if isinstance(item, dict) else {}
        if "status" in item or item.get("__typename") == "CheckRun":   # 끝난 검사의 결론만 본다. 도는 중이면 다른 칸에 무엇이 있든 통과가 아니다
            state = item.get("conclusion") if item.get("status") == "COMPLETED" else f"끝나지 않음({item.get('status') or '?'})"
        else:
            state = item.get("state")
        passed += state in PASSED
        if state not in PASSED + NOT_RUN:
            bad.append(f"{inbox.short(str(item.get('name') or item.get('context') or '?'), 40)}={state or '?'}")
    if bad:
        return False, "통과가 아닌 검사: " + ", ".join(bad[:5])
    return passed > 0, f"검사 {len(rollup)}개 가운데 {passed}개 통과, 실패 없음" if passed else "실제로 돈 검사가 없다(모두 건너뜀)"


def same_change(args, head, pr, method):
    """리뷰한 커밋에서 지금 head로 바뀐 것이 기준 브랜치만 합친 것인가. → (같은가, 설명).
    바뀐 내용이 같아도 squash가 아니면 리뷰하지 않은 커밋이 기록에 그대로 들어가니, 그때는 리뷰한 커밋 그대로여야 한다."""
    pr_head, seen = str(pr.get("headRefOid") or ""), args.reviewed or ""
    if not re.fullmatch(SHA, seen):   # 줄여 적은 해시는 앞부분만 같은 다른 커밋일 수 있다
        return False, "리뷰한 커밋을 40자 전체로 주지 않았다"
    if seen == pr_head:
        return True, f"그 커밋이 지금 head {pr_head[:7]}와 같다"
    if method != "squash":
        return False, f"head가 {seen[:7]} → {pr_head[:7] or '?'}로 바뀌었다. 머지 방식이 squash가 아니면 리뷰한 커밋 그대로여야 한다"
    repo, base = args.repo or head.get("workspace", ""), str(pr.get("baseRefOid") or "")
    ids = [None, None]
    if repo and all(re.fullmatch(SHA, c) for c in (base, pr_head)):
        ids = [change_id(repo, base, c) for c in (seen, pr_head)]
    ok = bool(ids[0]) and ids[0] == ids[1]
    return ok, f"head가 {seen[:7]} → {pr_head[:7] or '?'}로 바뀌었고 " + (
        "기준 브랜치에서 갈라진 뒤 바뀐 파일과 그 내용이 모두 같다(기준 브랜치만 합쳤다)" if ok else "변경이 다르거나 재지 못했다")


def judge(args, home, pr):
    """→ (조건 목록 [(예인가, 이름, 설명)], 적을 줄에 쓸 값)."""
    out, folder = [], home / "tasks" / args.task
    add = lambda ok, name, detail: out.append((bool(ok), name, detail))  # noqa: E731

    try:
        raw = (folder / "brief.md").read_bytes()
    except OSError:
        raw = b""
    head = inbox.read_brief(inbox.clean(raw))
    project = head.get("project", "")
    hidden = inbox.read_brief(raw.decode("utf-8-sig", "replace")).get("project", "") != project   # 주석을 지우기 전과 뒤의 이름이 다르다
    auto, why = inbox.read_auto(home)
    rule = None if hidden else auto["projects"].get(project)
    add(rule, "켜짐", f"{inbox.AUTO_FILE}을 읽지 못해 모두 꺼진 것으로 본다({why})" if why else
        "brief의 project 줄에 주석이 끼어 있어 어느 프로젝트인지 믿을 수 없다" if hidden else
        f"{project}, 켠 때 {rule['since']}, 머지 뒤 시험: {inbox.short(rule['test'], 120)}" if rule else
        f"{inbox.short(project, 40) or '?'}은(는) {inbox.AUTO_FILE}에 켜져 있지 않다")
    rule = rule or {}
    stuck = inbox.stopped(home, project)
    add(not stuck, "멈춤 없음", f"작업 {inbox.short(', '.join(stuck), 80)}이(가) 사람을 기다리거나(needs-human) 결과를 읽지 못한다. 풀릴 때까지 묻지 않고 하지 않는다"
        if stuck else "이 프로젝트에 사람을 기다리거나 결과를 읽지 못한 열린 작업이 없다")
    v = {"project": project, "since": rule.get("since", ""), "test": rule.get("test", ""), "base": rule.get("base", "")}
    if args.still_on:   # 승인은 auto.py grant가 적는다. 끄거나 다시 켜면 지워지고, 새로 판정받으면 새것으로 바뀐다
        grant = auto["grants"].get(args.task)
        mine = bool(grant) and bool(rule) and grant["project"] == project and args.grant == stamp(rule, grant)
        add(mine, "승인", f"{inbox.AUTO_FILE}의 켠 값과 이 작업의 승인({grant['at']}, head {grant['head'][:7]})이 줄을 낼 때 그대로다" if mine else
            f"{inbox.AUTO_FILE}에 이 작업의 승인이 없거나 줄을 낸 뒤에 달라졌다(껐거나, 다시 켰거나, 새로 판정받았다). 이 줄로는 하지 않는다")
        return out, v

    try:   # 한 번 읽은 바이트에서 지문과 내용을 함께 구한다
        raw = (folder / "result.md").read_bytes()
    except OSError:
        raw = b""
    result = inbox.read_result(inbox.clean(raw)) if raw else {}
    mark = hashlib.sha256(raw).hexdigest()[:8] if result.get("RESULT") == "done" else ""
    checked = bool(mark) and head.get("checked", "").startswith(mark)
    add(checked, "확인됨", f"result.md가 done이고 checked가 지문 {mark}로 시작한다" if checked else
        "result.md가 done이 아니거나 비서실장이 확인(checked)하지 않았다")
    url = str(pr.get("url") or "")
    v["url"] = url if re.fullmatch(inbox.PR_URL, url) else "<PR URL>"
    theirs = v["url"] == url and sorted(set(re.findall(inbox.PR_URL + r"(?![0-9])", result.get("PR", "")))) == [url]
    add(theirs, "이 작업의 PR", f"{url} 이(가) 확인한 result.md의 하나뿐인 PR이다" if theirs else "PR 주소가 없거나, 확인한 result.md의 PR과 다르거나, 거기 PR이 여럿이다")
    repo = rule.get("repo", "")
    inside = bool(repo) and url.lower().startswith(repo.lower() + "/pull/")
    add(inside, "저장소", f"PR이 켤 때 적은 저장소 {repo} 의 것이다" if inside else f"PR이 켤 때 적은 저장소({repo or '없음'}) 것이 아니다")

    v["head"] = pr_head = str(pr.get("headRefOid") or "")
    open_ = (pr.get("state") == "OPEN" and pr.get("isDraft") is False and pr.get("mergeable") == "MERGEABLE"
             and pr.get("mergeStateStatus") in MERGE_READY and re.fullmatch(r"[0-9a-f]{40}", pr_head))
    add(open_, "PR", f"state {pr.get('state')}, draft {pr.get('isDraft')}, mergeable {pr.get('mergeable')}, mergeStateStatus {pr.get('mergeStateStatus')}")
    add(v["base"] and pr.get("baseRefName") == v["base"], "기준 브랜치",
        f"PR이 향하는 곳 {inbox.short(str(pr.get('baseRefName') or '?'), 60)}, 켤 때 적은 기준 브랜치 {v['base'] or '?'}")
    green, detail = checks_green(pr.get("statusCheckRollup"))
    add(green, "CI", detail)
    ok, detail = same_change(args, head, pr, rule.get("method"))
    add(ok, "리뷰한 head", "리뷰한 커밋: " + detail + ("" if ok else ". 다시 리뷰한다"))
    review = Path(args.review) if args.review else None
    seen = bool(review) and review.is_file() and review.stat().st_size > 0
    add(seen and args.blocking == 0, "막는 지적",
        "리뷰 판정 파일이 없다" if not seen else f"남은 막는 지적 {args.blocking if args.blocking is not None else '?'}개")

    files = pr.get("files")
    paths = [f.get("path") if isinstance(f, dict) else None for f in files] if isinstance(files, list) else []
    whole = (bool(paths) and len(paths) == pr.get("changedFiles") and all(isinstance(p, str) and p for p in paths)
             and len(set(paths)) == len(paths))
    risky = [p for p in paths if isinstance(p, str) and RISKY.search(p)]
    if not whole:
        detail = "파일 목록을 다 받지 못했다"
    elif risky:
        detail = "이름이 걸린 파일: " + ", ".join(inbox.short(p, 60) for p in risky[:5])
    else:
        detail = "없다고 답했고 걸리는 파일 이름도 없다" if args.irreversible == "no" else "--irreversible no라는 답이 없다"
    add(args.irreversible == "no" and whole and not risky, "되돌릴 수 없는 변경", detail)

    # 되돌리는 길은 그 PR에 맞춰 여기서 정한다. 되돌리는 PR의 head도 고정한다
    how = f"--{rule.get('method', '')}"
    v["command"] = f"gh pr merge {v['url']} --match-head-commit {pr_head} {how}"
    v["rollback"] = (f"gh pr revert {v['url']} 로 되돌리는 PR을 만든다(그 PR을 되돌리는 PR이 이미 있으면 만들지도 머지하지도 않고 롤백 실패다). "
                     f"그 PR에 되돌리는 커밋 하나만 있고 기준 브랜치가 {v['base']}인지 본다(아니면 머지하지 않고 롤백 실패다). "
                     "그 PR의 검사가 끝나 머지할 수 있게 될 때까지 기다린 뒤(검사가 실패하면 롤백 실패다) head 커밋을 읽어 "
                     f"gh pr merge <되돌리는 PR URL> --match-head-commit <그 head> {how} 으로 한 번 머지한다. "
                     "머지된 뒤 시험을 한 번 더 돌려 통과해야 되돌린 것이다(통과하지 못하면 롤백 실패다)")
    return out, v


def options(parser):
    """판정에 쓰는 인자. auto.py grant도 같은 것을 받는다."""
    parser.add_argument("--task", required=True, help="작업 id")
    parser.add_argument("--pr", help="gh pr view --json의 출력 파일(`-`는 표준 입력)")
    parser.add_argument("--reviewed", help="리뷰어가 본 head 커밋")
    parser.add_argument("--review", help="리뷰 판정 원문 파일")
    parser.add_argument("--blocking", type=int, help="남은 막는 지적 수")
    parser.add_argument("--irreversible", choices=["yes", "no"], help="되돌릴 수 없는 변경이 있나")
    parser.add_argument("--repo", help="커밋을 비교할 저장소. 기본은 brief의 workspace")
    parser.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")


def check(args):
    """입력을 읽어 조건을 판정하고 찍는다. → (종료 코드, 상태 폴더, 적을 줄에 쓸 값)."""
    home = Path(args.home).expanduser()
    if not re.fullmatch(inbox.TASK_ID, args.task) or not (home / "tasks" / args.task / "brief.md").is_file():
        print(f"gate.py: 작업 {inbox.short(args.task, 60)}의 brief.md가 없음: {home}", file=sys.stderr)
        return 2, home, {}
    pr = {}
    if not args.still_on:
        try:
            pr = json.loads(sys.stdin.read() if args.pr == "-" else Path(args.pr).read_text("utf-8"))
            if not isinstance(pr, dict):
                raise ValueError
        except (OSError, ValueError, TypeError):
            print("gate.py: PR JSON을 읽지 못함(--pr)", file=sys.stderr)
            return 2, home, {}

    found, v = judge(args, home, pr)
    missed = [name for ok, name, _ in found if not ok]
    v["names"] = ", ".join(name for _, name, _ in found)
    title = "아직 켜져 있나(실행 직전 확인)" if args.still_on else "묻지 않고 머지"
    print(f"{title}: {'아니오' if missed else '예'} · 작업 {args.task} · 프로젝트 {inbox.short(v['project'], 40) or '?'}")
    print(f"상태 폴더: {home.resolve()}")
    print("조건:")
    for ok, name, detail in found:
        print(f"  [{'예' if ok else '아니오'}] {name}: {detail}")
    if missed:
        print(f"안 맞은 조건 {len(missed)}개({', '.join(missed)}). " + ("실행하지 않고 needs-decision으로 끝낸다" if args.still_on else
              "고치게 하거나 사용자에게 묻는다. 묻지 않고 실행하지 않는다"))
    return int(bool(missed)), home, v


def main(argv=None):
    parser = argparse.ArgumentParser(description="켜 둔 프로젝트의 머지를 묻지 않고 해도 되는지 조건을 확인한다(읽기만).")
    options(parser)
    parser.add_argument("--still-on", action="store_true", help="실행 직전 확인. 아직 켜져 있고 승인이 그대로인지만 본다")
    parser.add_argument("--grant", help="(--still-on) 줄을 낼 때 켠 값과 승인의 지문. auto.py grant가 낸 명령에 들어 있다")
    args = parser.parse_args(argv)
    if args.still_on and not args.grant:
        parser.error("--still-on에는 --grant가 있어야 한다")
    if not args.still_on and not args.pr:
        parser.error("--pr이 있어야 한다")
    code, _, _ = check(args)
    if code == 0:
        print("brief에 적힌 줄대로 한다. 대상이 적힌 것과 같은지는 따로 다시 본다" if args.still_on else
              "이 스크립트는 아무것도 적지 않았다. 승인을 적고 brief에 옮길 줄을 받으려면 같은 인자로 auto.py grant를 돌린다")
    return code


if __name__ == "__main__":
    sys.exit(main())
