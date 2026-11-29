#!/usr/bin/env python3
"""머지·배포·push를 묻지 않고 해도 되는지 조건을 하나씩 확인한다. 표준 라이브러리만, 네트워크 없음.
읽기만 한다. 실행하지 않고 파일을 쓰지 않는다. git은 읽는 명령만, 이미 받아 둔 객체로만 돌린다.

  gh pr view <URL> --json state,isDraft,url,headRefOid,baseRefName,baseRefOid,mergeable,mergeStateStatus,statusCheckRollup,files,changedFiles,mergeCommit > pr.json
  gate.py --task <id> --action merge --pr pr.json --reviewed <리뷰한 커밋> --review <판정 파일> --blocking 0 --irreversible no
  gate.py --task <id> --action deploy --pr pr.json --commit <배포할 커밋> --irreversible no
  gate.py --task <id> --action push

--pr           gh가 낸 PR JSON 파일(`-`는 표준 입력). 방금 읽은 것을 준다
--reviewed     리뷰어가 본 head 커밋(7자 이상). 지금 head와 다르면 기준 브랜치만 합친 것인지 본다
--review       리뷰 판정 원문 파일. --blocking은 거기 남은 막는 지적 수
--irreversible 되돌릴 수 없는 변경(DB·비밀값·환경 변수·결제)이 있나. diff를 읽고 yes | no로 답한다
--repo         커밋을 비교할 저장소(기본은 brief의 workspace)
--basis        무엇을 근거로 묻지 않나. 어느 것이든 아래 조건은 똑같이 본다
               rule(기본)  표에 그 행동이 켜져 있다
               words       표에 `words`가 켜져 있고, 이 작업에서 받은 "알아서 해"가 decisions.md에 `<프로젝트>/<작업> 승인(words)`로 적혀 있다
               yes         표에 `words`가 켜져 있고, 같은 행동에 받은 지난 승인이 `<프로젝트>/<작업> 승인(<행동>)`과 --approved의 커밋으로 적혀 있다

종료 코드 0은 모든 조건이 "예"다. brief와 decisions.md에 적을 줄을 함께 낸다.
1은 하나라도 "아니오"다. 고치게 하거나 사용자에게 묻는다. 2는 입력을 읽지 못한 것이다.
켜는 곳은 상태 폴더 projects.md의 '묻지 않고 하는 것' 표 하나다. 표가 없거나 비어 있으면 늘 1이다.
삭제·발송·게시·결제 같은 행동은 받지 않는다.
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
PASSED, NOT_RUN = ("SUCCESS",), ("NEUTRAL", "SKIPPED")
SHA = r"[0-9a-f]{7,40}"
PR_URL = r"https://[\w.-]+/[\w.-]+/[\w.-]+/pull/\d+"
MERGE_READY = ("CLEAN", "HAS_HOOKS")  # 보호 규칙이 막거나(BLOCKED) 뒤처졌거나(BEHIND) 검사가 안 끝났으면 아니다
# 이름만 보고 거르는 것이다. 통과해도 --irreversible의 답은 따로 받는다
RISKY = re.compile(r"(^|/)(migrations?|migrate)(/|$)|\.sql$|schema\.prisma$|(^|/)\.env|(^|/)secrets?(/|\.|$)"
                   r"|(^|[/_.-])(billing|payments?|checkout)([/_.-]|$)", re.I)
GIT_ENV = {"GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}


def same(a, b):
    """둘 다 커밋 해시(7자 이상)이고 한쪽이 다른 쪽의 앞부분인가."""
    return all(re.fullmatch(SHA, x or "") for x in (a, b)) and (a.startswith(b) or b.startswith(a))


def change_id(repo, base, commit):
    """기준에서 갈라진 뒤의 변경 전체를 공백까지 그대로 본 patch-id. 재지 못하면 None.
    없는 객체를 받아 오지 않고(partial clone), 변환 드라이버와 바깥 diff 도구를 쓰지 않는다."""
    try:
        def git(*args, data=None):
            return subprocess.run(["git", "-C", repo, "-c", "protocol.allow=never", *args], input=data, capture_output=True,
                                  check=True, timeout=60, env={**os.environ, **GIT_ENV}).stdout
        fork = git("merge-base", base, commit).decode().strip()
        diff = git("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--full-index", fork, commit)
        return (git("patch-id", "--verbatim", data=diff).decode().split() or [None])[0]
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def checks_green(rollup):
    """검사가 모두 끝났고, 실패가 없고, 실제로 통과한 것이 하나 이상인가."""
    if not isinstance(rollup, list) or not rollup:
        return False, "검사가 하나도 없다"
    bad, passed = [], 0
    for item in rollup:
        item = item if isinstance(item, dict) else {}
        state = item.get("conclusion") if item.get("status") == "COMPLETED" else item.get("state") or item.get("status")
        passed += state in PASSED
        if state not in PASSED + NOT_RUN:
            bad.append(f"{inbox.short(str(item.get('name') or item.get('context') or '?'), 40)}={state or '?'}")
    if bad:
        return False, "통과가 아닌 검사: " + ", ".join(bad[:5])
    return passed > 0, f"검사 {len(rollup)}개 가운데 {passed}개 통과, 실패 없음" if passed else "실제로 돈 검사가 없다(모두 건너뜀)"


def same_change(args, head, pr, seen):
    """seen에서 지금 head로 바뀐 것이 기준 브랜치만 합친 것인가. → (같은가, 설명)."""
    pr_head = str(pr.get("headRefOid") or "")
    if same(pr_head, seen or ""):
        return True, f"그 커밋이 지금 head {pr_head[:7]}와 같다"
    repo, base = args.repo or head.get("workspace", ""), str(pr.get("baseRefOid") or "")
    ids = [None, None]
    if repo and all(re.fullmatch(SHA, c or "") for c in (base, seen, pr_head)):
        ids = [change_id(repo, base, c) for c in (seen, pr_head)]
    ok = bool(ids[0]) and ids[0] == ids[1]
    return ok, f"head가 {(seen or '?')[:7]} → {pr_head[:7] or '?'}로 바뀌었고 " + (
        "기준 브랜치에서 갈라진 뒤의 변경이 공백까지 같다(기준 브랜치만 합쳤다)" if ok else "변경이 다르거나 재지 못했다")


def noted(decisions, who, what, also=""):
    """decisions.md에 `- <날짜> <시각> <프로젝트>/<작업> 승인(<what>)`로 시작하고 also가 든, 철회되지 않은 줄이 있는가."""
    head = re.compile(rf"-\s+\S+\s+\S+\s+{re.escape(who)}\s+승인\({re.escape(what)}\)")
    return any(head.match(line) and also in line and "철회" not in line for line in (decisions or "").splitlines())


def judge(args, home, pr):
    """→ (조건 목록 [(예인가, 이름, 설명)], 적을 줄에 쓸 값)."""
    out, folder = [], home / "tasks" / args.task
    add = lambda ok, name, detail: out.append((bool(ok), name, detail))  # noqa: E731

    head = inbox.read_brief(inbox.read(folder / "brief.md") or "")
    project = head.get("project", "")
    listed = inbox.read(home / "projects.md")
    rule = inbox.read_auto(listed, []).get(project) or {}
    row = inbox.read_projects(listed).get(project) or {}
    decisions = inbox.read(home / "decisions.md")
    need = args.action if args.basis == "rule" else "words"
    on = need in rule.get("allow", ())
    written = on and inbox.rule_written(decisions, rule["since"], project, need)
    add(on and written, "켜짐",
        f"{project or '?'}의 묻지 않고 하는 것에 {need}이(가) 없다" if not on else
        f"{need}, 켠 날 {rule['since']}" + ("" if written else f"에 {project}의 {need} 규칙을 적은 줄이 decisions.md에 없다"))
    who, mine = f"{project}/{args.task}", f"{project}/{args.task} 승인"
    if args.basis == "words":
        said = noted(decisions, who, "words")
        add(said, "알아서 해", f"decisions.md에 `{mine}(words)` 줄이 " + ("있다" if said else "없다(없거나 철회됐다)"))
    if args.basis == "yes":
        asked = bool(re.fullmatch(SHA, args.approved or "")) and noted(decisions, who, args.action, args.approved[:7])
        add(asked, "지난 승인", f"decisions.md에 `{mine}({args.action})`와 커밋 {(args.approved or '?')[:7]}이(가) 함께 적힌 줄이 "
            + ("있다" if asked else "없다(없거나 철회됐다)"))
    stuck = inbox.rollback_failed(home, project)
    add(not stuck, "멈춤 없음", f"작업 {inbox.short(', '.join(stuck), 80)}의 롤백 실패가 풀리지 않았다. 사용자가 답할 때까지 묻지 않고 하지 않는다"
        if stuck else "이 프로젝트에 풀리지 않은 롤백 실패가 없다")
    url = str(pr.get("url") or "")
    v = {"project": project, "since": rule.get("since", ""), "target": "", "test": "", "rollback": "",
         "url": url if re.fullmatch(PR_URL, url) else "<PR URL>"}
    if args.action == "push":
        add(head.get("kind") == "ship", "ship 작업", f"kind {head.get('kind') or '?'}. push와 PR은 ship 작업자만 한다")
        return out, v

    body = inbox.read(folder / "result.md")
    result = inbox.read_result(body) if body is not None else {}
    mark = hashlib.sha256((folder / "result.md").read_bytes()).hexdigest()[:8] if result.get("RESULT") == "done" else ""
    checked = bool(mark) and head.get("checked", "").startswith(mark)
    add(checked, "확인됨", f"result.md가 done이고 checked가 지문 {mark}로 시작한다" if checked else
        "result.md가 done이 아니거나 비서실장이 확인(checked)하지 않았다")
    theirs = v["url"] == url and url in re.findall(PR_URL, result.get("PR", ""))
    add(theirs, "이 작업의 PR", f"{url} 이(가) 확인한 result.md의 PR이다" if theirs else "PR 주소가 없거나 확인한 result.md의 PR과 다르다")

    pr_head, files = str(pr.get("headRefOid") or ""), pr.get("files")
    v["target"] = pr_head if args.action == "merge" else args.commit or ""
    if args.action == "merge":
        open_ = (pr.get("state") == "OPEN" and pr.get("isDraft") is False and pr.get("mergeable") == "MERGEABLE"
                 and pr.get("mergeStateStatus") in MERGE_READY and re.fullmatch(SHA, pr_head))
        add(open_, "PR", f"state {pr.get('state')}, draft {pr.get('isDraft')}, mergeable {pr.get('mergeable')}, mergeStateStatus {pr.get('mergeStateStatus')}")
        base = row.get("기준 브랜치", "")
        add(base and pr.get("baseRefName") == base, "기준 브랜치",
            f"PR이 향하는 곳 {pr.get('baseRefName') or '?'}, projects.md의 기준 브랜치 {base or '?(프로젝트 표에 없다)'}")
        green, detail = checks_green(pr.get("statusCheckRollup"))
        add(green, "CI", detail)
        ok, detail = same_change(args, head, pr, args.reviewed)
        add(ok, "리뷰한 head", "리뷰한 커밋: " + detail + ("" if ok else ". 다시 리뷰한다"))
        review = Path(args.review) if args.review else None
        seen = bool(review) and review.is_file() and review.stat().st_size > 0
        add(seen and args.blocking == 0, "막는 지적",
            "리뷰 판정 파일이 없다" if not seen else f"남은 막는 지적 {args.blocking if args.blocking is not None else '?'}개")
        if args.basis == "yes":
            ok, detail = same_change(args, head, pr, args.approved)
            add(ok, "같은 대상", "승인받은 커밋: " + detail)
    else:
        merged = pr.get("mergeCommit") if isinstance(pr.get("mergeCommit"), dict) else {}
        ok = pr.get("state") == "MERGED" and same(str(merged.get("oid") or ""), v["target"])
        add(ok, "머지된 커밋", f"PR state {pr.get('state')}, 머지 커밋 {str(merged.get('oid') or '?')[:7]}, 배포할 커밋 {v['target'][:7] or '?'}")
        if args.basis == "yes":
            add(same(args.approved or "", v["target"]), "같은 대상", f"승인받은 커밋 {(args.approved or '?')[:7]}, 배포할 커밋 {v['target'][:7] or '?'}")

    paths = [f.get("path") if isinstance(f, dict) else None for f in files] if isinstance(files, list) else []
    whole = bool(paths) and len(paths) == pr.get("changedFiles") and all(isinstance(p, str) and p for p in paths)
    risky = [p for p in paths if isinstance(p, str) and RISKY.search(p)]
    if not whole:
        detail = "파일 목록을 다 받지 못했다"
    elif risky:
        detail = "이름이 걸린 파일: " + ", ".join(inbox.short(p, 60) for p in risky[:5])
    else:
        detail = "없다고 답했고 걸리는 파일 이름도 없다" if args.irreversible == "no" else "--irreversible no라는 답이 없다"
    add(args.irreversible == "no" and whole and not risky, "되돌릴 수 없는 변경", detail)

    v["test"] = (rule.get("test") or result.get("AFTER", "")).strip()
    outward = [c.strip() for c in row.get("밖으로 나가는 명령", "").split(",") if c.strip() and c.strip() != "없음"]
    sends = [c for c in outward if c in " ".join(v["test"].split())]
    if not v["test"]:
        detail = "projects.md의 배포 뒤 시험도, 작업자 result의 AFTER도 비어 있다"
    elif not row:
        detail = "프로젝트 표에 이 프로젝트가 없어 시험에 밖으로 나가는 명령이 섞였는지 볼 수 없다"
    elif sends:
        detail = "시험에 밖으로 나가는 명령이 들어 있다: " + ", ".join(inbox.short(c, 40) for c in sends[:3])
    else:
        detail = ("projects.md: " if rule.get("test") else "작업자의 AFTER(비서실장이 읽고 옮긴다): ") + inbox.short(v["test"], 120)
    add(v["test"] and row and not sends, "배포 뒤 시험", detail)
    if args.action == "merge":  # 머지를 되돌리는 길은 그 PR에 맞춰 여기서 정한다. 되돌리는 PR의 head도 고정한다
        v["rollback"] = (f"gh pr revert {v['url']} 로 되돌리는 PR을 만든다. 그 PR의 head 커밋을 읽어 "
                         "gh pr merge <되돌리는 PR URL> --match-head-commit <그 head> <프로젝트의 머지 방식 옵션> 으로 한 번 머지한다")
    else:
        v["rollback"] = rule.get("rollback", "").strip()
        add(v["rollback"], "되돌리기", inbox.short(v["rollback"], 120) if v["rollback"] else "projects.md의 되돌리기(배포를 이전 판으로 돌리는 명령)가 비어 있다")
    return out, v


def under(label, text):
    """줄 아래에 들여 적을 칸. 명령의 글자는 바꾸지 않는다. 여러 줄이면 이어지는 줄을 더 들여 쓴다."""
    lines = str(text).splitlines() or [""]
    return "\n".join([f"  {label}: {lines[0]}"] + ["    " + line for line in lines[1:]])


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
    parser.add_argument("--repo", help="커밋을 비교할 저장소. 기본은 brief의 workspace")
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
    # 사용자의 말은 스크립트가 옮기지 않는다. 원문 자리는 비서실장이 decisions.md의 그 줄에서 그대로 옮긴다
    by = {"rule": f"규칙: {v['since']}", "words": '원문: "<알아서 하라는 말 전체>"', "yes": '원문: "<지난 답 전체>"(다시 씀)'}[args.basis]
    kind = "승인 다시 씀" if args.basis == "yes" else "자동"
    if args.action == "push":
        print("brief의 지시에 적을 줄(작업자는 push 직전마다 이 판정을 다시 돌려 예일 때만 한다. 끄면 지운다):")
        print(f"- push와 PR: 묻지 않고 한다({by}, {when}). 강제 push는 하지 않는다")
        what = "이 작업의 브랜치와 PR"
    else:
        command = (f"gh pr merge {v['url']} --match-head-commit {v['target']} <프로젝트의 머지 방식 옵션>" if args.action == "merge"
                   else "<projects.md에 적힌 그 프로젝트의 배포 명령>")
        what = f"{v['url']} head {v['target']}" if args.action == "merge" else f"커밋 {v['target']}({v['url']})"
        print("brief의 승인받은 행동에 적을 줄(들여 쓴 두 줄까지 그대로):")
        print(f"- {when} {by} | 행동: {args.action} | 대상: {what} | 명령: {command} | 결과: 아직")
        print(under("시험", v["test"]))
        print(under("되돌리기", v["rollback"]))
    print("decisions.md에 적을 줄:")
    print(f"- {when} {v['project']}/{args.task} {kind}({args.action}) | {by} | 대상: {what} | 조건: gate.py 모두 예({names}) | 사용: 아직")
    return 0


if __name__ == "__main__":
    sys.exit(main())
