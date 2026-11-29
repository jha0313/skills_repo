#!/usr/bin/env python3
"""머지·배포·push·돈 쓰기를 묻지 않고 해도 되는지 조건을 하나씩 확인한다. 표준 라이브러리만, 네트워크 없음.
읽기만 한다. 실행하지 않고 파일을 쓰지 않는다. git은 읽는 명령만, 이미 받아 둔 객체로만 돌린다.

  gh pr view <URL> --json state,isDraft,url,headRefOid,baseRefName,baseRefOid,mergeable,mergeStateStatus,statusCheckRollup,files,changedFiles,mergeCommit > pr.json
  gate.py --task <id> --action merge --pr pr.json --reviewed <리뷰한 커밋> --review <판정 파일> --blocking 0 --irreversible no
  gate.py --task <id> --action deploy --pr pr.json --commit <배포할 커밋> --previous <지금 나가 있는 커밋> --irreversible no
  gate.py --task <id> --action push
  gate.py --task <id> --action spend

--pr           gh가 낸 PR JSON 파일(`-`는 표준 입력). 방금 읽은 것을 준다
--reviewed     리뷰어가 본 head 커밋(7자 이상). 지금 head와 다르면 기준 브랜치만 합친 것인지 본다
--review       리뷰 판정 원문 파일. --blocking은 거기 남은 막는 지적 수
--irreversible 되돌릴 수 없는 변경(DB·비밀값·환경 변수·결제)이 있나. diff를 읽고 yes | no로 답한다
--previous     (deploy) 지금 나가 있는 커밋(40자 전체). 시험이 실패하면 이 커밋으로 되돌린다
--repo         커밋을 비교할 저장소(기본은 brief의 workspace)
--basis        무엇을 근거로 묻지 않나. 어느 것이든 아래 조건은 똑같이 본다
               rule(기본)  표에 그 행동이 켜져 있다
               words       표에 `words`가 켜져 있고, 이 작업에서 받은 "알아서 해"가 decisions.md에 `<프로젝트>/<작업> 승인(words)`로 적혀 있다
               yes         표에 `words`가 켜져 있고, 같은 행동에 받은 지난 승인이 `<프로젝트>/<작업> 승인(<행동>)` 줄에 그 PR·커밋과 함께 적혀 있다(--approved)
--still-on     작업자가 실행 직전에 돌린다. 아직 켜져 있는지만 본다(켜짐, 프로젝트, 받은 말, 멈춤 없음, 표가 줄을 낼 때 그대로인지).
               gate.py가 낸 명령 그대로 돌린다(--table은 표의 지문, --pull은 지난 승인의 PR 번호)

종료 코드 0은 모든 조건이 "예"다. brief와 decisions.md에 적을 줄을 함께 낸다.
1은 하나라도 "아니오"다. 고치게 하거나 사용자에게 묻는다. 2는 입력을 읽지 못한 것이다.
켜는 곳은 상태 폴더 projects.md의 '묻지 않고 하는 것' 표 하나다. 표가 없거나 비어 있으면 늘 1이다.
삭제·발송·게시·결제 수단 변경 같은 행동은 받지 않는다.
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
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inbox  # noqa: E402

ACTIONS = ("merge", "deploy", "push", "spend")
PASSED, NOT_RUN = ("SUCCESS",), ("NEUTRAL", "SKIPPED")
SHA = r"[0-9a-f]{7,40}"
REPO_URL = r"https://[\w.-]+/[\w.-]+/[\w.-]+"
PR_URL = REPO_URL + r"/pull/\d+"
COMMIT = "<커밋>"     # 표의 배포 명령에서 커밋이 들어갈 자리
MERGE_READY = ("CLEAN", "HAS_HOOKS")  # 보호 규칙이 막거나(BLOCKED) 뒤처졌거나(BEHIND) 검사가 안 끝났으면 아니다
# 이름만 보고 거르는 것이다. 통과해도 --irreversible의 답은 따로 받는다
RISKY = re.compile(r"(^|/)(migrations?|migrate)(/|$)|\.sql$|(^|/)schema(\.|/|$)|(^|/)\.env|(^|/)secrets?(/|\.|$)"
                   r"|(^|[/_.-])(billing|payments?|checkout)([/_.-]|$)", re.I)
GIT_ENV = {"GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}


def same(a, b):
    """둘 다 커밋 해시(7자 이상)이고 한쪽이 다른 쪽의 앞부분인가."""
    return all(re.fullmatch(SHA, x or "") for x in (a, b)) and (a.startswith(b) or b.startswith(a))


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
        "기준 브랜치에서 갈라진 뒤 바뀐 파일과 그 내용이 모두 같다(기준 브랜치만 합쳤다)" if ok else "변경이 다르거나 재지 못했다")


def noted(decisions, who, what, asked=None):
    """decisions.md에서 `- <날짜> <HH:MM> <프로젝트>/<작업> 승인(<what>)`로 시작하는 마지막 줄 → (원문, 적은 때, asked의 답) | None.
    asked를 주면 그 줄의 `물음:`이 asked(물음의 글)를 통과해야 한다. 읽어도 되는 기록 줄(inbox.records)이고 원문이 있어야 한다.
    그 줄이나 그 뒤에 그 작업의 줄에 '철회'가 있으면 None이다."""
    head = re.compile(rf"-\s+{inbox.STAMP}\s+{re.escape(who)}\s+승인\({re.escape(what)}\)\s*\|(?:\s*물음:(.*?)\|)?\s*원문:")
    later = re.compile(rf"-\s+\S+\s+\S+\s+{re.escape(who)}\s")
    found = None
    for line, whole in inbox.records(decisions):
        m, quote = head.match(line), inbox.said(line)
        if "철회" in line and later.match(line.replace(inbox.CUT, "")):
            found = None
        elif m and whole and quote:
            target = asked(m[3] or "") if asked else True
            found = (quote, f"{m[1]} {m[2]}", target) if target else found
    return found


def judge(args, home, pr):
    """→ (조건 목록 [(예인가, 이름, 설명)], 적을 줄에 쓸 값)."""
    out, folder = [], home / "tasks" / args.task
    add = lambda ok, name, detail: out.append((bool(ok), name, detail))  # noqa: E731

    head = inbox.read_brief(inbox.read(folder / "brief.md") or "")
    project = head.get("project", "")
    listed = inbox.read(home / "projects.md", inbox.CUT)
    rule = inbox.read_auto(listed, []).get(project) or {}
    row = inbox.read_projects(listed).get(project)
    decisions = inbox.read(home / "decisions.md", inbox.CUT)
    need = args.action if args.basis == "rule" else "words"
    on = bool(rule.get("spend")) if need == "spend" else need in rule.get("allow", ())
    written = on and inbox.rule_written(decisions, rule["since"], project, need)
    add(on and written, "켜짐",
        f"{project or '?'}의 묻지 않고 하는 것에 {need}이(가) 없다" if not on else
        f"{need}, 켠 날 {rule['since']}" + ("" if written else f"에 {project}의 {need} 규칙을 켠 줄이 decisions.md에 없거나 그 뒤에 껐다"))
    add(row, "프로젝트", "프로젝트 표에 이 프로젝트의 줄(기준 브랜치, 밖으로 나가는 명령)이 " + ("있다" if row else "없거나 읽지 못했다"))
    row = row or {}
    url = str(pr.get("url") or "")
    v = {"project": project, "since": rule.get("since", ""), "target": "", "test": "", "rollback": "", "by": f"규칙: {rule.get('since', '')}",
         "url": url if re.fullmatch(PR_URL, url) else "<PR URL>", "spend": rule.get("spend", ""), "base": ""}
    who = f"{project}/{args.task}"
    if args.basis == "words":
        said = noted(decisions, who, "words")
        add(said, "알아서 해", f"decisions.md에 `{who} 승인(words)` 줄이 " + ("있다" if said else "없다(없거나, 원문이 없거나, 철회됐거나, 위에 따옴표가 닫히지 않은 원문이 있다)"))
        v["by"] = f"원문: {said[0]}(decisions.md {said[1]})" if said else ""
    if args.basis == "yes":
        sha, base = args.approved or "", (row or {}).get("기준 브랜치", "")
        number = (args.pull or "") if args.still_on else url.rsplit("/", 1)[-1] if v["url"] == url else ""

        def asked(question):   # 물은 것이 이 PR의 이 커밋을 이 브랜치에 넣는 것이어야 한다. 답이나 다른 칸의 글자는 보지 않는다
            here = bool(re.fullmatch(r"\d+", number)) and re.search(rf"(#|/pull/){number}(?!\d)", question)
            to = args.action != "merge" or (base and re.search(rf"(?<![A-Za-z0-9_./-]){re.escape(base)}(?![A-Za-z0-9_./-])", question))
            tokens = [t for t in re.findall(r"(?<![0-9a-z])[0-9a-f]{7,40}(?![0-9a-z])", question) if same(t, sha)]
            return max(tokens + [sha], key=len) if here and to and tokens else None   # 물음에 적힌 것이 더 길면 그것이 승인받은 커밋이다
        said = noted(decisions, who, args.action, asked) if re.fullmatch(SHA, sha) else None
        add(said, "지난 승인", f"decisions.md에 `{who} 승인({args.action})`의 물음이 이 PR, 커밋 {sha[:7] or '?'}"
            + (f", 기준 브랜치 {base or '?'}" if args.action == "merge" else "") + "인 줄이 "
            + ("있다" if said else "없다(없거나, 원문이 없거나, 철회됐거나, 위에 따옴표가 닫히지 않은 원문이 있다)"))
        v["by"] = f"원문: {said[0]}(다시 씀, decisions.md {said[1]})" if said else ""
        v["approved"] = said[2] if said else sha
    stuck = inbox.rollback_failed(home, project)
    add(not stuck, "멈춤 없음", f"작업 {inbox.short(', '.join(stuck), 80)}의 롤백 실패가 풀리지 않았다. 사용자가 답할 때까지 묻지 않고 하지 않는다"
        if stuck else "이 프로젝트에 풀리지 않은 롤백 실패가 없다")
    repo = rule.get("repo", "").rstrip("/")
    v["repo"] = repo
    v["stamp"] = hashlib.sha256(json.dumps([rule, row], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
    if args.action == "push":
        add(head.get("kind") == "ship", "ship 작업", f"kind {head.get('kind') or '?'}. push와 PR은 ship 작업자만 한다")
        add(re.fullmatch(REPO_URL, repo), "저장소", f"push와 PR은 표에 적힌 저장소 {repo} 에만 한다" if re.fullmatch(REPO_URL, repo) else "표의 저장소가 비었거나 주소가 아니다")
    if args.still_on:   # 줄을 받은 뒤에 표의 그 줄(저장소, 명령, 시험, 한도)이 바뀌었으면 다시 판정받아야 한다
        add(args.table == v["stamp"], "표 그대로", "줄을 낼 때의 표와 지금의 표가 같다" if args.table == v["stamp"] else
            "줄을 낸 뒤에 projects.md의 이 프로젝트 줄이 바뀌었거나 --table이 없다")
    if args.action in ("push", "spend") or args.still_on:
        return out, v

    try:   # 한 번 읽은 바이트에서 지문과 내용을 함께 구한다
        raw = (folder / "result.md").read_bytes()
    except OSError:
        raw = b""
    body = inbox.clean(raw, inbox.CUT)
    result = inbox.read_result(body) if raw else {}
    mark = hashlib.sha256(raw).hexdigest()[:8] if result.get("RESULT") == "done" else ""
    checked = bool(mark) and head.get("checked", "").startswith(mark)
    add(checked, "확인됨", f"result.md가 done이고 checked가 지문 {mark}로 시작한다" if checked else
        "result.md가 done이 아니거나 비서실장이 확인(checked)하지 않았다")
    theirs = v["url"] == url and sorted(set(re.findall(PR_URL + r"(?!\d)", result.get("PR", "")))) == [url]
    add(theirs, "이 작업의 PR", f"{url} 이(가) 확인한 result.md의 하나뿐인 PR이다" if theirs else "PR 주소가 없거나, 확인한 result.md의 PR과 다르거나, 거기 PR이 여럿이다")
    inside = bool(re.fullmatch(REPO_URL, repo)) and url.lower().startswith(repo.lower() + "/pull/")
    add(inside, "저장소", f"PR이 표에 적힌 저장소 {repo} 의 것이다" if inside else f"PR이 표의 저장소({repo or '비어 있음'}) 것이 아니다")

    pr_head, files = str(pr.get("headRefOid") or ""), pr.get("files")
    merged = pr.get("mergeCommit") if isinstance(pr.get("mergeCommit"), dict) else {}
    if args.action == "merge":
        v["target"] = pr_head
        open_ = (pr.get("state") == "OPEN" and pr.get("isDraft") is False and pr.get("mergeable") == "MERGEABLE"
                 and pr.get("mergeStateStatus") in MERGE_READY and re.fullmatch(r"[0-9a-f]{40}", pr_head))
        add(open_, "PR", f"state {pr.get('state')}, draft {pr.get('isDraft')}, mergeable {pr.get('mergeable')}, mergeStateStatus {pr.get('mergeStateStatus')}")
        v["base"] = row.get("기준 브랜치", "")
        add(v["base"] and pr.get("baseRefName") == v["base"], "기준 브랜치",
            f"PR이 향하는 곳 {pr.get('baseRefName') or '?'}, projects.md의 기준 브랜치 {v['base'] or '?'}")
        green, detail = checks_green(pr.get("statusCheckRollup"))
        add(green, "CI", detail)
        ok, detail = same_change(args, head, pr, args.reviewed)
        add(ok, "리뷰한 head", "리뷰한 커밋: " + detail + ("" if ok else ". 다시 리뷰한다"))
        review = Path(args.review) if args.review else None
        seen = bool(review) and review.is_file() and review.stat().st_size > 0
        add(seen and args.blocking == 0, "막는 지적",
            "리뷰 판정 파일이 없다" if not seen else f"남은 막는 지적 {args.blocking if args.blocking is not None else '?'}개")
        if args.basis == "yes":
            ok, detail = same_change(args, head, pr, v["approved"])
            add(ok, "같은 대상", "승인받은 커밋: " + detail)
    else:
        oid = str(merged.get("oid") or "")
        ok = pr.get("state") == "MERGED" and bool(re.fullmatch(r"[0-9a-f]{40}", oid)) and same(oid, args.commit or "")
        v["target"] = oid if ok else ""
        add(ok, "머지된 커밋", f"PR state {pr.get('state')}, 머지 커밋 {oid[:7] or '?'}, 배포할 커밋 {(args.commit or '?')[:7]}")
        if args.basis == "yes":
            add(same(v["approved"], oid), "같은 대상", f"승인받은 커밋 {(v['approved'] or '?')[:7]}, 배포할 커밋 {oid[:7] or '?'}")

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

    v["test"] = (rule.get("test") or result.get("AFTER", "")).strip()
    outward = [c.strip() for c in row.get("밖으로 나가는 명령", "").split(",") if c.strip() and c.strip() != "없음"]
    sends = [c for c in outward if c in " ".join(v["test"].split())]
    # 옮기면 글자가 달라지는 것. 작업자의 AFTER를 쓸 때는 줄을 나누기 전의 결과 전체를 본다(제어 문자가 줄과 칸의 경계를 바꾼다)
    damaged = bool(re.search(rf"[{inbox.CUT}{inbox.BAD}\x01-\x08\x0b-\x1f\x7f\x85\u2028\u2029]",
                             rule.get("test") or (body.replace("\r\n", "\n") if v["test"] else "")))
    if not v["test"]:
        detail = "projects.md의 배포 뒤 시험도, 작업자 result의 AFTER도 비어 있다"
    elif damaged:
        detail = "시험(작업자의 AFTER를 쓸 때는 result.md 어디든)에 주석, 깨진 글자, 제어 문자가 있어 적힌 그대로 옮길 수 없다"
    elif not row:
        detail = "프로젝트 표를 읽지 못해 시험에 밖으로 나가는 명령이 섞였는지 볼 수 없다"
    elif sends:
        detail = "시험에 밖으로 나가는 명령이 들어 있다: " + ", ".join(inbox.short(c, 40) for c in sends[:3])
    else:
        detail = ("projects.md: " if rule.get("test") else "작업자의 AFTER(비서실장이 읽고 옮긴다): ") + inbox.short(v["test"], 120)
    add(v["test"] and row and not sends and not damaged, "배포 뒤 시험", detail)
    if args.action == "merge":  # 머지를 되돌리는 길은 그 PR에 맞춰 여기서 정한다. 되돌리는 PR의 head도 고정한다
        v["command"] = f"gh pr merge {v['url']} --match-head-commit {v['target']} <프로젝트의 머지 방식 옵션>"
        v["rollback"] = (f"gh pr revert {v['url']} 로 되돌리는 PR을 만든다(이미 만든 것이 있으면 새로 만들지 않고 그것을 쓴다). "
                         "그 PR에 되돌리는 커밋 하나만 있는지 보고(다른 커밋이 더해졌으면 머지하지 않고 롤백 실패다) head 커밋을 읽어 "
                         "gh pr merge <되돌리는 PR URL> --match-head-commit <그 head> <프로젝트의 머지 방식 옵션> 으로 한 번 머지한다")
    else:  # 배포와 되돌리기는 같은 명령에 커밋만 바꿔 넣는다. 무엇을 내보내고 무엇으로 돌아가는지 커밋으로 고정한다
        deploy, back = rule.get("deploy", "").strip(), args.previous or ""
        add(COMMIT in deploy, "배포 명령", inbox.short(deploy, 120) if COMMIT in deploy else f"projects.md의 배포 명령이 비었거나 `{COMMIT}` 자리가 없다")
        far = bool(re.fullmatch(r"[0-9a-f]{40}", back)) and bool(v["target"]) and back != v["target"]
        add(far, "이전 판", f"지금 나가 있는 커밋 {back[:7]}(으)로 되돌린다" if far else "--previous(지금 나가 있는 커밋 전체 40자)가 없거나 배포할 커밋과 같다")
        v["command"], v["rollback"] = deploy.replace(COMMIT, v["target"]), deploy.replace(COMMIT, back)
    return out, v


def under(label, text):
    """줄 아래에 들여 적을 칸. 명령의 글자는 바꾸지 않는다. 여러 줄이면 이어지는 줄을 더 들여 쓴다."""
    lines = str(text).splitlines() or [""]
    return "\n".join([f"  {label}: {lines[0]}"] + ["    " + line for line in lines[1:]])


def main(argv=None):
    parser = argparse.ArgumentParser(description="머지·배포·push·돈 쓰기를 묻지 않고 해도 되는지 조건을 확인한다.")
    parser.add_argument("--task", required=True, help="작업 id")
    parser.add_argument("--action", required=True, choices=ACTIONS)
    parser.add_argument("--basis", default="rule", choices=["rule", "words", "yes"], help="무엇을 근거로 묻지 않나")
    parser.add_argument("--pr", help="(merge·deploy) gh pr view --json의 출력 파일(`-`는 표준 입력)")
    parser.add_argument("--reviewed", help="(merge) 리뷰어가 본 head 커밋")
    parser.add_argument("--review", help="(merge) 리뷰 판정 원문 파일")
    parser.add_argument("--blocking", type=int, help="(merge) 남은 막는 지적 수")
    parser.add_argument("--commit", help="(deploy) 배포할 커밋")
    parser.add_argument("--previous", help="(deploy) 지금 나가 있는 커밋. 시험이 실패하면 돌아갈 곳")
    parser.add_argument("--approved", help="(--basis yes) 사용자가 승인한 커밋")
    parser.add_argument("--irreversible", choices=["yes", "no"], help="되돌릴 수 없는 변경이 있나")
    parser.add_argument("--repo", help="커밋을 비교할 저장소. 기본은 brief의 workspace")
    parser.add_argument("--still-on", action="store_true", help="실행 직전 확인. 아직 켜져 있는지만 본다")
    parser.add_argument("--table", help="(--still-on) 줄을 낼 때 표의 지문. gate.py가 낸 명령에 들어 있다")
    parser.add_argument("--pull", help="(--still-on --basis yes) 승인받은 PR 번호. gate.py가 낸 명령에 들어 있다")
    parser.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
    parser.add_argument("--now", help="시험용 현재 시각(ISO 8601)")
    args = parser.parse_args(argv)
    if args.basis == "yes" and args.action not in ("merge", "deploy"):
        parser.error("--basis yes는 merge와 deploy에만 쓴다")
    if args.basis != "rule" and args.action == "spend":
        parser.error("돈·크레딧은 표의 써도 되는 것으로만 연다(--basis rule)")
    if args.action in ("merge", "deploy") and not args.pr and not args.still_on:
        parser.error("merge와 deploy에는 --pr이 있어야 한다")

    home = Path(args.home).expanduser()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.task) or not (home / "tasks" / args.task / "brief.md").is_file():
        print(f"gate.py: 작업 {inbox.short(args.task, 60)}의 brief.md가 없음: {home}", file=sys.stderr)
        return 2
    pr = {}
    if args.action in ("merge", "deploy") and not args.still_on:
        try:
            pr = json.loads(sys.stdin.read() if args.pr == "-" else Path(args.pr).read_text("utf-8"))
            if not isinstance(pr, dict):
                raise ValueError
        except (OSError, ValueError):
            print("gate.py: PR JSON을 읽지 못함", file=sys.stderr)
            return 2

    found, v = judge(args, home, pr)
    missed = [name for ok, name, _ in found if not ok]
    title = "아직 켜져 있나(실행 직전 확인)" if args.still_on else "묻지 않고 진행"
    print(f"{title}: {'아니오' if missed else '예'} · {args.action} · 근거 {args.basis} · 작업 {args.task} · 프로젝트 {v['project'] or '?'}")
    print(f"상태 폴더: {home.resolve()}")
    print("조건:")
    for ok, name, detail in found:
        print(f"  [{'예' if ok else '아니오'}] {name}: {detail}")
    if missed:
        print(f"안 맞은 조건 {len(missed)}개({', '.join(missed)}). " + ("실행하지 않고 needs-decision으로 끝낸다" if args.still_on else
              "고치게 하거나 사용자에게 묻는다. 묻지 않고 실행하지 않는다"))
        return 1
    if args.still_on:
        print("brief에 적힌 줄대로 한다. 대상이 적힌 것과 같은지는 따로 다시 본다")
        return 0
    when = (datetime.datetime.fromisoformat(args.now) if args.now else datetime.datetime.now()).strftime("%Y-%m-%d %H:%M")
    names = ", ".join(name for _, name, _ in found)
    again = shlex.join(["python3", "-I", str(Path(__file__).resolve()), "--home", str(home.resolve()), "--task", args.task,
                        "--action", args.action, "--basis", args.basis, *(["--approved", v["approved"], "--pull", v["url"].rsplit("/", 1)[-1]] if args.basis == "yes" else []),
                        "--still-on", "--table", v["stamp"]])
    kind = "승인 다시 씀" if args.basis == "yes" else "자동"
    if args.action == "push":
        print("brief의 지시에 적을 줄:")
        print(f"- push와 PR: 묻지 않고 한다({v['by']}, {when}). {v['repo']} 에만 한다(push할 원격의 주소를 `git remote get-url --push --all <원격>`로 보고, "
              f"하나라도 다른 곳이면 하지 않는다). "
              f"강제 push는 하지 않는다. push할 때마다 직전에 돌려 `예`일 때만 한다: {again}")
        what = f"{v['repo']} 의 이 작업 브랜치와 PR"
    elif args.action == "spend":
        print("brief의 지시에 적을 줄:")
        print(f"- 돈·크레딧: 묻지 않고 쓴다({v['by']}, {when}). 써도 되는 것: {v['spend']}. 여기 적힌 일에만, 적힌 한도 안에서만 쓴다. "
              f"쓸 때마다 직전에 돌려 `예`일 때만 쓴다: {again}")
        what = f"써도 되는 것: {v['spend']}"
    else:
        what = (f"{v['url']} head {v['target']} 기준 브랜치 {v['base']}" if args.action == "merge"
                else f"커밋 {v['target']}({v['url']}), 지금 나가 있는 커밋 {args.previous}")
        print("brief의 승인받은 행동에 적을 줄(들여 쓴 세 줄까지 그대로):")
        print(f"- {when} {v['by']} | 행동: {args.action} | 대상: {what} | 명령: {v['command']} | 결과: 아직")
        print(under("시험", v["test"]))
        print(under("되돌리기", v["rollback"]))
        print(under("직전 확인", again))
    print("decisions.md에 적을 줄:")
    print(f"- {when} {v['project']}/{args.task} {kind}({args.action}) | {v['by']} | 대상: {what} | 조건: gate.py 모두 예({names}) | 사용: 아직")
    return 0


if __name__ == "__main__":
    sys.exit(main())
