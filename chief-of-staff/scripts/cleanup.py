#!/usr/bin/env python3
"""끝난 작업의 작업 공간(worktree와 chief/ 브랜치)을 정리해도 되는지 판정하고, 켜 둔 저장소의 것만 지운다. 표준 라이브러리만.

  cleanup.py [--task <id>]                 목록만 낸다(dry-run). 아무것도 바꾸지 않는다
  cleanup.py --apply [--task <id>] [--max N]   조건이 모두 맞고 켜 둔 저장소의 것만 지운다
  cleanup.py on --repo <체크아웃 경로> --base <기준 브랜치> --said '<켜라는 사용자의 말 전체>'
  cleanup.py off --repo <체크아웃 경로> --said '<끄라는 사용자의 말 전체>'

기본은 꺼짐이다. 켠 저장소는 상태 폴더의 cleanup.json에서만 읽고, 그 파일은 on·off만 쓴다. 읽지 못하면 모두 꺼짐이다.
대상은 <상태>/worktrees/ 바로 아래의 git worktree뿐이다. 조건을 하나라도 확인하지 못하면 지우지 않고 까닭을 낸다.
지우는 순서는 git worktree remove(force 없이) → 로컬 브랜치 → 원격 브랜치다. 한 단계가 거부되면 그 작업 공간은 거기서 멈춘다.
지운 것마다 decisions.md에 한 줄을 덧붙인다. tasks/<id>/는 건드리지 않는다. 무시되는 파일(.gitignore)은 보지 않는다.

종료 코드 0은 끝까지 했다. 1은 지우다 거부된 단계가 있다. 2는 입력이나 상태 폴더를 읽지 못했다.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inbox  # noqa: E402

FILE = "cleanup.json"
PREFIX = "chief/"
MAX = 10
PR_FIELDS = "number,state,url,headRefName,headRefOid,baseRefName,isCrossRepository,author"


def run(cmd, cwd=None):
    """(종료 코드, 표준 출력, 표준 오류). 실행하지 못했으면 종료 코드가 None이다."""
    env = {**os.environ, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1"}
    try:
        p = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=env, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, "", str(error)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def git(where, *args):
    return run(["git", "-C", where, *args])


def one_line(text):
    return isinstance(text, str) and bool(text.strip()) and "\n" not in text and "\r" not in text


def read_rules(home):
    """(켠 저장소 {git 폴더: 값}, 경고). 파일이 없으면 모두 꺼짐. 틀에 어긋나면 파일 전체를 꺼진 것으로 본다."""
    try:
        data = json.loads((home / FILE).read_text("utf-8"))
    except FileNotFoundError:
        return {}, ""
    except (OSError, ValueError):
        return {}, f"{FILE}을 읽지 못함. 모두 꺼진 것으로 본다"
    repos = data.get("repos") if isinstance(data, dict) and set(data) == {"repos"} else None
    if not isinstance(repos, dict) or not all(
            os.path.isabs(k) and isinstance(v, dict) and set(v) == {"base", "since", "said"} and all(map(one_line, v.values()))
            for k, v in repos.items()):
        return {}, f"{FILE}이 틀에 맞지 않음. 모두 꺼진 것으로 본다"
    return repos, ""


def note(home, line):
    """decisions.md에 한 줄을 덧붙인다."""
    path = home / "decisions.md"
    old = path.read_bytes() if path.exists() else b""
    with open(path, "ab") as f:
        f.write((b"" if not old or old.endswith(b"\n") else b"\n") + line.encode("utf-8") + b"\n")


def common_dir(where):
    """그 체크아웃이 속한 저장소의 git 폴더(worktree들이 함께 쓰는 것). 저장소를 가리는 열쇠로 쓴다."""
    code, out, _ = git(where, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return os.path.realpath(out) if code == 0 and out else None


def switch(args, home, when):
    repo = common_dir(Path(args.repo).expanduser())
    said = " / ".join(args.said.split("\n")).strip()
    rules, warn = read_rules(home)
    if warn or not repo or not one_line(said):
        why = f"{warn}. 사용자에게 알리고 그 파일을 치운 뒤 다시 켠다" if warn else "--repo가 git 저장소가 아니다" if not repo else "--said가 비었다"
        print(f"cleanup.py: 적지 않음. {why}", file=sys.stderr)
        return 2
    if args.cmd == "on":
        if not one_line(args.base) or git(args.repo, "check-ref-format", "--branch", args.base)[0] != 0:
            print("cleanup.py: 켜지 않음. --base가 브랜치 이름이 아니다", file=sys.stderr)
            return 2
        note(home, f'- {when} {repo} 규칙 켬(cleanup) | 원문: "{said}" | 기준 브랜치 {args.base}')   # 켤 때는 기록이 먼저다
        rules[repo] = {"base": args.base, "since": when, "said": said}
    else:
        was = rules.pop(repo, None)
    tmp = home / (FILE + ".tmp")
    tmp.write_text(json.dumps({"repos": rules}, ensure_ascii=False, indent=2, sort_keys=True) + "\n", "utf-8")
    os.replace(tmp, home / FILE)
    if args.cmd == "off":   # 끌 때는 파일이 먼저다. 기록을 적다 끊겨도 꺼져 있다
        note(home, f'- {when} {repo} 규칙 끔(cleanup) | 원문: "{said}"')
        print(f"껐다: {repo}" if was else f"{repo}은(는) 켜져 있지 않았다. 끄라는 말만 적었다")
    else:
        print(f"켰다: {repo}의 닫힌 작업 공간 정리(기준 브랜치 {args.base})")
    return 0


def busy_dirs():
    """{pid: 그 프로세스의 현재 폴더}. 알아내지 못하면 None(그때는 아무것도 지우지 않는다)."""
    proc = Path("/proc")
    if (proc / "self" / "cwd").exists():
        found = {}
        for entry in proc.iterdir():
            if entry.name.isdigit():
                try:
                    found[entry.name] = os.readlink(entry / "cwd")
                except OSError:
                    pass
        return found or None
    tool = shutil.which("lsof") or next((p for p in ("/usr/sbin/lsof", "/usr/bin/lsof") if os.access(p, os.X_OK)), None)
    if not tool:
        return None
    pid, found = None, {}
    for line in run([tool, "-a", "-d", "cwd", "-Fn"])[1].splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("n") and pid:
            found[pid] = line[1:]
    return found or None


class Judge:
    """한 번의 실행 동안 gh 사용자, 원격 브랜치 목록, 도는 프로세스를 한 번씩만 읽는다."""

    def __init__(self, home):
        self.home, self.root = home, home / "worktrees"
        self.rules, self.warn = read_rules(home)
        self.busy = busy_dirs()
        self.me, self.heads, self.tasks = None, {}, []
        folder = home / "tasks"
        for item in sorted(folder.iterdir()) if folder.is_dir() else []:
            text = inbox.read(item / "brief.md") if item.is_dir() else None
            if text:
                self.tasks.append({"id": item.name, **inbox.read_brief(text)})

    def owners(self, name):
        """workspace에 worktrees/<이름>을 적은 작업. 넓게 잡는다(잘못 잡으면 지우지 않는 쪽으로 틀린다)."""
        seen = re.compile(r"worktrees/" + re.escape(name) + r"(?![A-Za-z0-9_-])")
        return [t for t in self.tasks if seen.search(t.get("workspace", ""))]

    def user(self):
        if self.me is None:
            code, out, err = run(["gh", "api", "user", "--jq", ".login"], self.home)
            self.me = (out, "") if code == 0 and out else ("", inbox.short(err, 80) or "gh를 실행하지 못함")
        return self.me

    def remote_heads(self, main):
        """origin의 지금 브랜치들 {이름: 커밋}. 읽지 못하면 None."""
        if main not in self.heads:
            code, out, _ = git(main, "ls-remote", "--heads", "origin")
            rows = [line.split("\t", 1) for line in out.splitlines() if "\trefs/heads/" in line]
            self.heads[main] = {ref[len("refs/heads/"):]: oid for oid, ref in rows} if code == 0 else None
        return self.heads[main]

    def look(self, name):
        """작업 공간 하나의 판정. ok가 아니면 why에 까닭이 있다."""
        path = self.root / name
        owners = self.owners(name)
        v = {"name": name, "path": str(path), "tasks": [t["id"] for t in owners], "ok": False, "on": False, "notes": [],
             "project": inbox.short(owners[0].get("project"), 40) if owners else "?", "branch": "", "pr": None}

        def no(why):
            v["why"] = why
            return v

        if not owners:
            return no("이 경로를 쓰는 작업 기록이 없음")
        real = os.path.realpath(path)
        if path.is_symlink() or os.path.dirname(real) != os.path.realpath(self.root):
            return no("상태 폴더의 worktrees/ 밖을 가리킴")
        v["path"] = real
        code, out, _ = git(real, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir")
        parts = [os.path.realpath(p) for p in out.splitlines()]
        if code != 0 or len(parts) != 3 or parts[0] != real:
            return no("git worktree의 최상위 폴더가 아님")
        if parts[1] == parts[2]:
            return no("worktree가 아니라 저장소 자체임. 체크아웃은 건드리지 않는다")
        rule = self.rules.get(parts[2])
        v["on"], v["since"] = bool(rule), (rule or {}).get("since", "")
        code, out, _ = git(real, "worktree", "list", "--porcelain")
        v["main"] = main = out.splitlines()[0][len("worktree "):] if code == 0 and out.startswith("worktree ") else ""
        if not main:
            return no("저장소의 원래 체크아웃을 찾지 못함")
        opened = [t["id"] for t in owners if not t.get("closed")]
        if opened and len(owners) > 1:
            return no(f"열린 작업 {', '.join(opened)}이(가) 같은 작업 공간을 씀")
        code, out, _ = run(["git", "--no-optional-locks", "-C", real, "status", "--porcelain", "--untracked-files=normal"])
        if code != 0 or out:
            return no(f"커밋하지 않은 변경이 있음({len(out.splitlines())}개)" if code == 0 else "git status를 읽지 못함")
        if self.busy is None:
            return no("이 폴더에서 도는 프로세스가 있는지 확인하지 못함")
        inside = sorted(pid for pid, cwd in self.busy.items() if (os.path.realpath(cwd) + os.sep).startswith(real + os.sep))
        if inside:
            return no(f"이 폴더에서 도는 프로세스가 있음(pid {', '.join(inside[:5])}). 세션을 먼저 닫는다")
        code, head, _ = git(real, "rev-parse", "HEAD")
        if code != 0:
            return no("HEAD 커밋을 읽지 못함")
        v["head"] = head
        v["branch"] = branch = git(real, "symbolic-ref", "-q", "--short", "HEAD")[1]
        if branch and not branch.startswith(PREFIX):
            return no(f"브랜치 {branch}은(는) {PREFIX}로 시작하지 않음")
        if rule and branch == rule["base"]:
            return no(f"브랜치 {branch}은(는) 기준 브랜치임")
        heads = self.remote_heads(main)
        prs = []
        if branch:
            code, out, err = run(["gh", "pr", "list", "--head", branch, "--state", "all", "--limit", "100", "--json", PR_FIELDS], real)
            try:
                prs = [p for p in json.loads(out) if p["headRefName"] == branch and not p["isCrossRepository"]] if code == 0 else None
            except (ValueError, KeyError, TypeError):
                prs = None
            if prs is None:
                return no(f"PR을 읽지 못함: {inbox.short(err, 80) or 'gh 출력이 틀에 맞지 않음'}")
        if any(p["state"] == "OPEN" for p in prs):
            return no("같은 브랜치의 열린 PR이 있음: " + next(p["url"] for p in prs if p["state"] == "OPEN"))
        merged = [p for p in prs if p["state"] == "MERGED"]
        if merged:
            fits = [p for p in merged if head == p["headRefOid"] or git(real, "merge-base", "--is-ancestor", head, p["headRefOid"])[0] == 0]
            if not fits:
                return no(f"로컬에만 있는 커밋이 있음: 로컬 head {head[:7]}이(가) 머지된 PR head {merged[-1]['headRefOid'][:7]}의 조상인지 확인되지 않음")
            v["pr"] = pr = max(fits, key=lambda p: p["number"])
            me, why = self.user()
            if not me:
                return no(f"gh 사용자를 읽지 못함: {why}")
            if (pr.get("author") or {}).get("login") != me:
                return no(f"PR 작성자({(pr.get('author') or {}).get('login')})가 gh 사용자({me})와 다름")
            v["basis"] = f"PR {pr['url']} MERGED head {pr['headRefOid']}"
            v["local"], v["force"] = True, True
            if heads is None:
                v["notes"].append("원격을 읽지 못해 원격 브랜치는 남김")
            elif branch not in heads:
                v["notes"].append("원격 브랜치는 이미 없음")
            elif heads[branch] != pr["headRefOid"]:
                v["notes"].append(f"원격 head {heads[branch][:7]}이(가) PR head와 달라 원격 브랜치는 남김")
            v["remote"] = bool(heads) and heads.get(branch) == pr["headRefOid"]
        else:
            if opened:
                return no("작업이 열려 있고 머지된 PR이 없음")
            if heads is None:
                return no("PR 없이 닫힌 작업인데 원격을 읽지 못함")
            refs = git(real, "branch", "-r", "--contains", head, "--format=%(refname)")[1].splitlines()
            kept = [r[len("refs/remotes/origin/"):] for r in refs if r.startswith("refs/remotes/origin/")]
            if not any(heads.get(b) and (heads[b] == head or git(real, "merge-base", "--is-ancestor", head, heads[b])[0] == 0) for b in kept):
                return no("PR 없이 닫힌 작업인데 원격에 없는 커밋이 있음")
            v["basis"] = f"PR 없이 닫힌 작업, 커밋 {head}이(가) 원격에 있음"
            v["local"], v["force"], v["remote"] = bool(branch), False, False
            if branch and branch in heads:
                v["notes"].append("머지된 PR이 없어 원격 브랜치는 남김")
        v["ok"] = True
        return v


def remove(v, say):
    """정해진 순서로 지운다. (한 일들, 거부된 단계나 빈 글)을 돌려준다."""
    main, branch, done = v["main"], v["branch"], []

    def step(*args):
        code, _, err = git(main, *args)
        say(f"      $ git -C {main} {' '.join(args)} → 종료 코드 {code}" + (f" ({inbox.short(err, 120)})" if code else ""))
        return code, err

    if step("worktree", "remove", v["path"])[0] != 0:
        return done, "worktree 지우기가 거부됨"
    done.append("worktree 지움")
    if v["local"]:
        code, err = step("branch", "-d", branch)
        how = "로컬 브랜치 지움"
        if code != 0 and v["force"] and "not fully merged" in err and git(main, "rev-parse", "refs/heads/" + branch)[1] == v["head"]:
            code = step("branch", "-D", branch)[0]   # squash 머지: 커밋이 머지된 PR에 있는 것을 확인한 뒤에만
            how += "(-D)"
        if code != 0:
            return done, "로컬 브랜치 지우기가 거부됨"
        done.append(how)
    if v["remote"]:
        now = git(main, "ls-remote", "--heads", "origin", branch)[1].split("\t")[0]
        if now != v["pr"]["headRefOid"]:
            return done, "원격 브랜치가 판정 뒤에 바뀌어 남김"
        if step("push", "origin", "--delete", branch)[0] != 0:
            return done, "원격 브랜치 지우기가 거부됨"
        done.append("원격 브랜치 지움")
    return done, ""


def line_of(v):
    who = f"{', '.join(v['tasks']) or '?'} · {v['path']}"
    if not v["ok"]:
        return f"{who} · {v['why']}"
    what = ["worktree"] + ["로컬 브랜치"] * v["local"] + ["원격 브랜치"] * v["remote"]
    return (f"{who} · {v['branch'] or '브랜치 없음'} · 근거: {v['basis']} · 지울 것: {', '.join(what)}"
            + "".join(f" · {n}" for n in v["notes"]) + f" · 묻지 않고: {'켜짐' if v['on'] else '꺼짐'}")


def sweep(args, home, when):
    judge = Judge(home)
    names = sorted(p.name for p in judge.root.iterdir() if p.is_dir() or p.is_symlink()) if judge.root.is_dir() else []
    if args.task:
        names = [n for n in names if args.task in [t["id"] for t in judge.owners(n)]]
        if not names:
            print(f"cleanup.py: 작업 {args.task}이(가) 쓰는 worktrees/ 아래 작업 공간이 없음", file=sys.stderr)
            return 2
    print(f"상태 폴더: {home} · {'지운다(--apply)' if args.apply else 'dry-run(지우지 않음)'}")
    if judge.warn:
        print(f"경고: {judge.warn}")
    groups = {"정리함": [], "멈춤": [], "물어야 함": [], "미룸": [], "정리 가능": [], "건너뜀": []}
    for name in names:
        v = judge.look(name)
        if not v["ok"]:
            groups["건너뜀"].append(line_of(v))
        elif not args.apply:
            groups["정리 가능"].append(line_of(v))
        elif not v["on"]:
            groups["물어야 함"].append(line_of(v))
        elif len(groups["정리함"]) + len(groups["멈춤"]) >= args.max:
            groups["미룸"].append(line_of(v) + f" · 이번에는 --max {args.max}까지만 지움. 다시 돌리면 지운다")
        else:
            log = []
            done, stuck = remove(v, log.append)
            note(home, f"- {when} {v['project']}/{', '.join(v['tasks'])} 자동 정리(delete) | 규칙: {v['since']} | "
                       f"대상: worktree {v['path']}" + (f" · 브랜치 {v['branch']}" if v["branch"] else "") +
                       f" | 근거: {v['basis']} · 로컬 head {v['head']} | 결과: {' · '.join(done) or '지운 것 없음'}"
                       + (f" · 멈춤: {stuck}" if stuck else ""))
            groups["멈춤" if stuck else "정리함"].append("\n".join([line_of(v) + (f" · 멈춤: {stuck}" if stuck else "")] + log))
    for title, rows in groups.items():
        if rows or title in (("정리함", "건너뜀") if args.apply else ("정리 가능", "건너뜀")):
            print(f"== {title} ({len(rows)})")
            print("\n".join(f"  - {row}" for row in rows) or "  없음")
    count = {k: len(rows) for k, rows in groups.items()}
    if args.apply:
        print(f"정리함 {count['정리함']}개 · 멈춤 {count['멈춤']}개 · 물어야 함 {count['물어야 함']}개 · "
              + (f"미룸 {count['미룸']}개 · " if count["미룸"] else "") + f"건너뜀 {count['건너뜀']}개")
        return 1 if count["멈춤"] else 0
    on = sum("묻지 않고: 켜짐" in row for row in groups["정리 가능"])
    print(f"정리 가능 {count['정리 가능']}개(묻지 않고 {on}개, 물어야 함 {count['정리 가능'] - on}개) · 건너뜀 {count['건너뜀']}개 · "
          "dry-run이라 아무것도 지우지 않았다")
    return 0


def main():
    parser = argparse.ArgumentParser(description="끝난 작업의 worktree·브랜치 정리(기본은 목록만)")
    parser.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
    parser.add_argument("--apply", action="store_true", help="조건이 모두 맞고 켜 둔 저장소의 것을 지운다")
    parser.add_argument("--task", help="이 작업이 쓰는 작업 공간만")
    parser.add_argument("--max", type=int, default=MAX, help=f"한 번에 지울 수(기본 {MAX})")
    sub = parser.add_subparsers(dest="cmd")
    for name in ("on", "off"):
        cmd = sub.add_parser(name, help="저장소 하나를 켠다" if name == "on" else "저장소 하나를 끈다")
        cmd.add_argument("--repo", required=True, help="그 저장소의 체크아웃 경로")
        cmd.add_argument("--said", required=True, help="사용자의 말 전체(비밀값은 [가림])")
        if name == "on":
            cmd.add_argument("--base", required=True, help="기준 브랜치. 이 브랜치는 지우지 않는다")
    args = parser.parse_args()
    home = Path(args.home).expanduser()
    if not home.is_dir():
        print(f"상태 폴더가 없음: {home} (CHIEF_OF_STAFF_HOME을 확인할 것)", file=sys.stderr)
        return 2
    when = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    if args.cmd:
        return switch(args, home, when)
    if args.apply:
        try:
            open(home / "decisions.md", "ab").close()   # 기록을 남길 수 없으면 지우지 않는다
        except OSError:
            print("cleanup.py: decisions.md에 쓸 수 없어 지우지 않음", file=sys.stderr)
            return 2
    return sweep(args, home, when)


if __name__ == "__main__":
    sys.exit(main())
