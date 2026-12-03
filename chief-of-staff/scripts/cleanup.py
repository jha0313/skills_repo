#!/usr/bin/env python3
"""끝난 작업의 작업 공간(worktree와 로컬 chief/ 브랜치)을 정리해도 되는지 판정하고, 켜 둔 저장소의 것만 지운다. 표준 라이브러리만.

  cleanup.py [--task <id>]                     목록만 낸다(dry-run). 아무것도 바꾸지 않는다
  cleanup.py --apply [--task <id>] [--max N]   조건이 모두 맞고 켜 둔 저장소의 것만 지운다
  cleanup.py on --repo <체크아웃 경로> --base <기준 브랜치> --said '<켜라는 사용자의 말 전체>'
  cleanup.py off --repo <체크아웃 경로> --said '<끄라는 사용자의 말 전체>'

기본은 꺼짐이다. 켠 저장소는 상태 폴더의 cleanup.json에서만 읽고, 그 파일은 on·off만 쓴다. 읽지 못하면 모두 꺼짐이다.
on은 --said가 정말 사용자의 말인지 확인하지 못하고 그대로 적는다. 상태 폴더에 쓸 수 있으면 누구나 켤 수 있으니,
작업자가 켜는 것까지 막으려면 호스트에서 상태 폴더의 쓰기 권한을 나눈다.

대상은 <상태>/worktrees/ 바로 아래의 git worktree뿐이다. 조건을 하나라도 확인하지 못하면 지우지 않고 까닭을 낸다.
지우는 것은 worktree(git worktree remove, force 없이)와 로컬 브랜치(git update-ref -d <ref> <판정한 커밋>: 브랜치가
판정한 커밋에 그대로 있을 때만 지워진다)다. 원격 브랜치는 지우지 않고 남았다고만 알린다. 밖으로 나가는 명령은 없다.
한 단계가 거부되면 그 작업 공간은 거기서 멈춘다. 지운 것마다 decisions.md에 한 줄을 덧붙인다.
tasks/<id>/는 건드리지 않는다. 무시되는 파일(.gitignore)은 보지 않는다. 추적 파일은 git status에 더해 바이트를 색인과 직접 견주고,
지우면 함께 사라지는 기록(HEAD·브랜치의 reflog, ORIG_HEAD)에만 남은 커밋이 있으면 지우지 않는다.

종료 코드 0은 끝까지 했다. 1은 지우다 거부된 단계가 있거나 지운 것을 decisions.md에 적지 못했다. 2는 입력이나 상태 폴더를 읽지 못했다.
"""
import argparse
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inbox  # noqa: E402

FILE = "cleanup.json"
PREFIX = "chief/"
MAX = 10
LIMIT = 100          # gh에서 한 번에 읽는 PR 수. 이만큼 차면 다 읽지 못한 것으로 본다
PR_FIELDS = "number,state,url,headRefName,headRefOid,isCrossRepository,author"
OID = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
ORIGIN = re.compile(r"(?:https://(?P<h1>[A-Za-z0-9.-]+)/|ssh://git@(?P<h2>[A-Za-z0-9.-]+)/|git@(?P<h3>[A-Za-z0-9.-]+):)"
                    r"(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?")
PATH = re.compile(r"""(?<![^\s(\[])(?:([`'"])(~?/.*?)\1|(~?/[^\s()\[\]`'",·]*)(\S*)|[`'"]~?/)""")   # 따옴표 안 | 맨 경로와 붙은 글자 | 닫히지 않은 따옴표
# worktree 전용 git 폴더에 평소에 있는 것. 그 밖의 폴더와 대문자로 시작하는 이름(MERGE_HEAD, BISECT_LOG, NOTES_MERGE_WORKTREE처럼 git이
# 진행 중인 작업을 적어 두는 곳), 잠금 파일이 있으면 무엇인지 따지지 않고 보류한다. 남의 도구가 둔 소문자 파일은 막지 않는다
USUAL = {"HEAD", "ORIG_HEAD", "FETCH_HEAD", "COMMIT_EDITMSG", "index", "gitdir", "commondir", "logs", "refs"}
ELSEWHERE = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
             "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_REPLACE_REF_BASE")   # 다른 저장소나 다른 색인을 보게 만드는 환경 변수


def run(cmd, cwd=None, stdin=None, strip=True, raw=False):
    """(종료 코드, 표준 출력, 표준 오류). 실행하지 못했으면 종료 코드가 None이다. raw면 출력을 바이트 그대로 준다.
    커밋 계보를 바꿔 보이게 하는 것(grafts, replace)과 다른 저장소를 보게 하는 환경 변수는 끄고 돈다."""
    env = {k: v for k, v in os.environ.items() if k not in ELSEWHERE}
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1", GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull)
    try:
        p = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, env=env, timeout=120,
                           **({} if raw else {"text": True, "encoding": "utf-8", "errors": "replace"}),
                           **({"input": stdin} if stdin is not None else {}))
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, b"" if raw else "", str(error)
    return (p.returncode, p.stdout.strip(), p.stderr.strip()) if strip and not raw else (p.returncode, p.stdout, p.stderr)


def git(where, *args, **more):
    return run(["git", "--no-optional-locks", "-C", where, *args], **more)


def is_branch(where, name):
    """그 철자 그대로의 로컬 브랜치가 지금 있나. 대소문자를 가리지 않는 파일 시스템에서는 git이 철자가 다른 이름도
    있다고 답하므로, 묻지 않고 git이 늘어놓은 이름과 견준다."""
    code, out, _ = git(where, "for-each-ref", "--format=%(refname)", "refs/heads/")
    return code == 0 and "refs/heads/" + name in out.splitlines()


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
            and not v["base"].startswith("refs/") for k, v in repos.items()):   # 기준 브랜치는 짧은 이름이어야 견줄 수 있다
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


@contextlib.contextmanager
def locked(home):
    """켜고 끄는 명령이 읽고 고쳐 쓰는 동안 다른 on·off가 끼지 못하게 상태 폴더를 잠근다. 잠금 파일은 만들지 않는다."""
    held = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield
    finally:
        os.close(held)


def switch(args, home, when):
    repo = common_dir(Path(args.repo).expanduser())
    said = " / ".join(args.said.split("\n")).strip()
    rules, warn = read_rules(home)
    if warn or not repo or not one_line(said):
        why = f"{warn}. 사용자에게 알리고 그 파일을 치운 뒤 다시 켠다" if warn else "--repo가 git 저장소가 아니다" if not repo else "--said가 비었다"
        print(f"cleanup.py: 적지 않음. {why}", file=sys.stderr)
        return 2
    if args.cmd == "on":
        base = args.base[len("refs/heads/"):] if args.base.startswith("refs/heads/") else args.base   # 판정은 짧은 이름으로 견준다
        if not one_line(base) or not is_branch(args.repo, base):
            print("cleanup.py: 켜지 않음. --base가 그 저장소에 있는 로컬 브랜치의 이름 그대로가 아니다", file=sys.stderr)
            return 2
        note(home, f'- {when} {repo} 규칙 켬(cleanup) | 원문: "{said}" | 기준 브랜치 {base}')   # 켤 때는 기록이 먼저다
        rules[repo] = {"base": base, "since": when, "said": said}
    else:
        was = rules.pop(repo, None)
    tmp = home / (FILE + ".tmp")
    tmp.write_text(json.dumps({"repos": rules}, ensure_ascii=False, indent=2, sort_keys=True) + "\n", "utf-8")
    os.replace(tmp, home / FILE)
    if args.cmd == "off":   # 끌 때는 파일이 먼저다. 기록을 적다 끊겨도 꺼져 있다
        note(home, f'- {when} {repo} 규칙 끔(cleanup) | 원문: "{said}"')
        print(f"껐다: {repo}" if was else f"{repo}은(는) 켜져 있지 않았다. 끄라는 말만 적었다")
    else:
        print(f"켰다: {repo}의 닫힌 작업 공간 정리(기준 브랜치 {base})")
    return 0


def proc_dirs(proc):
    """Linux: {pid: 현재 폴더}. 뜻밖의 오류가 나면 None. 볼 권한이 없는 프로세스는 lsof처럼 빠진다."""
    found = {}
    for entry in proc.iterdir():
        if entry.name.isdigit():
            try:
                found[entry.name] = os.readlink(entry / "cwd")
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                pass   # 그새 끝났거나, 다른 사용자·권한이 다른 프로세스라 커널이 보여 주지 않는다
            except OSError:
                return None
    return found or None


def lsof_dirs():
    """macOS 등: lsof가 성공하고 프로세스마다 pid·fcwd·현재 폴더 세 줄이 빠짐없이 있을 때만 {pid: 현재 폴더}. 아니면 None."""
    tool = shutil.which("lsof") or next((p for p in ("/usr/sbin/lsof", "/usr/bin/lsof") if os.access(p, os.X_OK)), None)
    code, out, _ = run([tool, "-a", "-d", "cwd", "-Fn"]) if tool else (None, "", "")
    lines = out.splitlines()
    rows = [lines[i:i + 3] for i in range(0, len(lines), 3)]
    if code != 0 or not rows or not all(len(r) == 3 and r[0][:1] == "p" and r[0][1:].isdigit() and r[1] == "fcwd" and r[2].startswith("n/")
                                        for r in rows):
        return None
    return {r[0][1:]: r[2][1:] for r in rows}


def busy_dirs():
    """{pid: 그 프로세스의 현재 폴더}. 알아내지 못하면 None(그때는 모두 쓰는 중으로 본다)."""
    proc = Path("/proc")
    return proc_dirs(proc) if (proc / "self" / "cwd").exists() else lsof_dirs()


def logged(path):
    """reflog 파일 하나에 적힌 커밋들. 줄마다 이전 값과 새 값을 다 읽는다(오래된 줄이 만료되면 그 커밋은 남은 줄의 이전 값에만 있다).
    파일이 없으면 빈 집합, 읽지 못하거나 틀이 다르면 None."""
    try:
        rows = [line.split(" ", 2)[:2] for line in Path(path).read_text("utf-8", "replace").splitlines()]
    except FileNotFoundError:
        return set()
    except OSError:
        return None
    oids = {oid for row in rows for oid in row}
    return {oid for oid in oids if oid.strip("0")} if all(len(row) == 2 for row in rows) and all(map(OID.fullmatch, oids)) else None


def paths_in(text):
    """글에 적힌 절대 경로들(~ 포함)을 실제 경로로 바꿔 돌려준다. `..`과 링크가 풀린다. 어디까지가 경로인지 모르는 것은 None이다.
    따옴표로 감싼 경로는 닫는 따옴표까지(공백 포함)다. 감싸지 않은 경로는 공백에서 끝나고, 바로 뒤에 닫는 괄호·쉼표 말고
    다른 글자(여는 괄호, 따옴표 등)가 붙어 있으면 모르는 것이다."""
    found = []
    for m in PATH.finditer(text):
        known = m[2] if m[2] is not None else m[3] if m[3] is not None and re.fullmatch(r"(?:[)\],·][)\],·.:;]*)?", m[4]) else None
        found.append(os.path.realpath(os.path.expanduser(known)) if known else None)
    return found


def uses(task, real):
    """그 작업의 workspace가 이 작업 공간의 절대 경로(또는 그 안)를 적었나."""
    return any(p and (p == real or p.startswith(real + os.sep)) for p in paths_in(task.get("workspace", "")))


def vague(text, root):
    """열린 작업의 workspace가 어느 작업 공간인지 알 수 없게 적혔나: 어디까지인지 모르는 경로가 있거나,
    worktrees를 말하는데 그 아래의 절대 경로로 읽히는 것이 하나도 없다(상대 경로, 철자가 다른 경로)."""
    paths = paths_in(text)
    return None in paths or (re.search("worktrees", text, re.I) and not any(p.startswith(root + os.sep) for p in paths))


def differing(real):
    """추적 파일 가운데 작업 폴더의 것이 색인에 적힌 것과 다른 것의 수(바이트, 이름의 철자, 실행 권한). 읽지 못하면 None.
    한 폴더에 대소문자만 다른 이름이 둘 있어도 다른 것으로 센다(git이 그 가운데 하나를 못 볼 수 있다).
    git status는 clean 필터·ident 같은 변환을 거친 뒤에 견주므로 변환이 지우는 수정을 보여 주지 않는다. 여기서는 거치지 않는다."""
    code, out, _ = git(real, "ls-files", "-s", "-z", raw=True)
    if code != 0:
        return None
    count, seen = 0, {}

    def spelled(folder, name):
        """그 폴더에 그 철자 그대로의 이름이 있나. 대소문자를 가리지 않는 파일 시스템에서는 철자만 바꾼 이름도 열린다."""
        if folder not in seen:
            seen[folder] = {unicodedata.normalize("NFC", os.fsdecode(n)) for n in os.listdir(folder)}
            if len({n.casefold() for n in seen[folder]}) != len(seen[folder]):
                seen[folder] = set()   # 대소문자만 다른 이름이 함께 있다. 이 폴더의 추적 파일은 모두 다른 것으로 센다
        return unicodedata.normalize("NFC", os.fsdecode(name)) in seen[folder]

    for row in out.split(b"\0")[:-1]:
        (mode, oid, _), path = row.split(b"\t", 1)[0].split(b" "), os.path.join(os.fsencode(real), row.split(b"\t", 1)[1])
        blob = (hashlib.sha1 if len(oid) == 40 else hashlib.sha256)()
        try:
            folder = os.fsencode(real)
            for name in row.split(b"\t", 1)[1].split(b"/"):
                if not spelled(folder, name):
                    raise FileNotFoundError(name)
                folder = os.path.join(folder, name)
            if mode == b"120000":
                target = os.readlink(path)
                blob.update(b"blob %d\0" % len(target) + target)
            elif mode in (b"100644", b"100755") and not os.path.islink(path):
                with open(path, "rb") as f:
                    if bool(os.fstat(f.fileno()).st_mode & 0o100) != (mode == b"100755"):
                        raise PermissionError(path)   # core.fileMode=false면 git status가 실행 권한만 바꾼 것을 보여 주지 않는다
                    blob.update(b"blob %d\0" % os.fstat(f.fileno()).st_size)
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        blob.update(chunk)
        except OSError:
            pass
        count += blob.hexdigest().encode() != oid   # 하위 모듈이나 읽지 못한 파일도 다른 것으로 센다
    return count


def valid_prs(rows, repo, state, branch):
    """gh가 준 PR 목록이 물은 것 그대로인가. 하나라도 어긋나면 그 응답 전체를 믿지 않는다."""
    return isinstance(rows, list) and all(
        isinstance(p, dict) and type(p.get("number")) is int and p["number"] > 0 and p.get("state") == state.upper()
        and p.get("headRefName") == branch and isinstance(p.get("headRefOid"), str) and OID.fullmatch(p["headRefOid"])
        and type(p.get("isCrossRepository")) is bool and p.get("url") == f"https://{repo}/pull/{p['number']}"
        and isinstance(p.get("author"), dict) and isinstance(p["author"].get("login"), str) for p in rows)


def origin_repo(main):
    """origin이 가리키는 (호스트, 소유자, 저장소). 설정에 적힌 값과 git이 실제로 읽는 값(insteadOf 적용)이 같은 한 곳일 때만."""
    seen = set()
    for args in (("config", "--get-all", "remote.origin.url"), ("remote", "get-url", "--all", "origin")):
        code, out, _ = git(main, *args)
        m = ORIGIN.fullmatch(out) if code == 0 else None
        if not m:
            return None
        seen.add((m["h1"] or m["h2"] or m["h3"], m["owner"], m["repo"]))
    return seen.pop() if len(seen) == 1 else None


class Judge:
    """작업 공간 하나를 볼 때마다 작업·켠 값·프로세스·원격을 새로 읽는다. 앞 후보를 지우는 동안 바뀐 것을 놓치지 않는다."""

    def __init__(self, home, only=None):
        self.home, self.root, self.only = home, home / "worktrees", only   # only: --task로 고른 작업. 판정할 때마다 주인인지 다시 본다

    def tasks(self):
        """(작업들, 어느 작업 공간을 쓰는지 모르는 작업 id들). 모르는 작업: brief가 없거나 읽지 못했거나, 닫히지 않았는데
        workspace가 비었거나 거기 적힌 경로가 어느 작업 공간인지 알 수 없다(vague). 폴더 이름이 작업 id다."""
        root = os.path.join(os.path.realpath(self.home), "worktrees")
        tasks, unknown = [], []
        folder = self.home / "tasks"
        for item in sorted(folder.iterdir()) if folder.is_dir() else []:
            if not item.is_dir() or item.name.startswith("."):
                continue
            head = inbox.read_brief(inbox.read(item / "brief.md") or "")
            if not head or not (head.get("closed") or (head.get("workspace") and not vague(head["workspace"], root))):
                unknown.append(item.name)
            else:
                tasks.append({**head, "id": item.name})
        return tasks, unknown

    def owners(self, name):
        """workspace에 이 작업 공간의 절대 경로(또는 그 안)를 적은 작업들."""
        real = os.path.join(os.path.realpath(self.home), "worktrees", name)
        return [t for t in self.tasks()[0] if uses(t, real)]

    def local(self, name):
        """네트워크 없이 볼 수 있는 조건. 지우기 바로 앞에 한 번 더 부른다. ok가 아니면 why에 까닭이 있다.
        HEAD와 브랜치는 맨 끝에 읽는다. 그 뒤에 생긴 커밋만 이 확인을 빠져나간다.
        past는 지우면 함께 사라지는 기록(HEAD와 브랜치의 reflog, ORIG_HEAD)에 적힌 커밋들이고, origin에 있는지는 look이 본다."""
        path = self.root / name
        real = os.path.join(os.path.realpath(self.home), "worktrees", name)
        v = {"name": name, "path": real, "tasks": [], "project": "?", "ok": False, "on": False, "since": "", "notes": [],
             "branch": "", "head": "", "past": [], "main": "", "pr": None, "left": "", "basis": ""}

        def no(why):
            v["ok"], v["why"] = False, why
            return v

        if path.is_symlink() or not path.is_dir() or os.path.realpath(path) != real:
            return no("상태 폴더의 worktrees/ 바로 아래 폴더가 아님(링크이거나 밖을 가리킴)")
        tasks, unknown = self.tasks()
        owners = [t for t in tasks if uses(t, real)]
        v["tasks"] = [t["id"] for t in owners]
        v["project"] = inbox.short(owners[0].get("project"), 40) if owners else "?"
        if unknown:
            return no(f"어느 작업 공간을 쓰는지 모르는 작업이 있음({', '.join(unknown[:5])}): brief가 없거나 읽지 못했거나, "
                      "닫히지 않았는데 workspace가 비었거나 경로를 읽어 내지 못했다. 아무것도 지우지 않는다")
        if self.only and self.only not in v["tasks"]:
            return no(f"작업 {self.only}이(가) 이 작업 공간을 쓰지 않음")
        seen = re.compile(r"worktrees/" + re.escape(name) + r"(?![A-Za-z0-9_-])", re.I)
        loose = [t["id"] for t in tasks if not t.get("closed") and t not in owners and seen.search(t.get("workspace", ""))]
        if loose:
            return no(f"열린 작업 {', '.join(loose)}의 workspace가 이 이름을 가리키는 듯함(경로를 확인하지 못함)")
        if not owners:
            return no("이 경로를 쓰는 작업 기록이 없음")
        opened = [t["id"] for t in owners if not t.get("closed")]
        if opened:
            return no(f"닫히지 않은 작업 {', '.join(opened)}이(가) 이 작업 공간을 씀")
        code, out, _ = git(real, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir")
        parts = [os.path.realpath(p) for p in out.splitlines()]
        if code != 0 or len(parts) != 3 or parts[0] != real:
            return no("git worktree의 최상위 폴더가 아님")
        if parts[1] == parts[2]:
            return no("worktree가 아니라 저장소 자체임. 체크아웃은 건드리지 않는다")
        rule = read_rules(self.home)[0].get(parts[2])
        if rule and not is_branch(real, rule["base"]):   # 옛 판이 적은 값(origin/…, 철자가 다른 이름)이나 없어진 브랜치로는 기준 브랜치를 지키지 못한다
            return no(f"켠 값의 기준 브랜치 {rule['base']}이(가) 지금 그 저장소의 로컬 브랜치 이름과 같지 않음. 꺼진 것으로 본다. 다시 켠다")
        v["on"], v["since"] = bool(rule), (rule or {}).get("since", "")
        code, out, _ = git(real, "worktree", "list", "--porcelain")
        v["main"] = out.splitlines()[0][len("worktree "):] if code == 0 and out.startswith("worktree ") else ""
        if not v["main"]:
            return no("저장소의 원래 체크아웃을 찾지 못함")
        busy = busy_dirs()
        if busy is None:
            return no("이 폴더에서 도는 프로세스가 있는지 확인하지 못함")
        inside = sorted(pid for pid, cwd in busy.items() if (os.path.realpath(cwd) + os.sep).startswith(real + os.sep))
        if inside:
            return no(f"이 폴더에서 도는 프로세스가 있음(pid {', '.join(inside[:5])}). 세션을 먼저 닫는다")
        try:
            doing = sorted(n for n in os.listdir(parts[1]) if n not in USUAL and (
                n[:1].isupper() or n.endswith(".lock") or os.path.isdir(os.path.join(parts[1], n))))
        except OSError:
            return no("worktree 전용 git 폴더를 읽지 못함")
        if doing:
            return no(f"진행 중인 git 작업이 있음({', '.join(doing[:5])}). worktree 전용 git 폴더에 평소에 없는 것이 있다")
        code, kind, _ = git(real, "config", "--get", "extensions.refStorage")
        if code not in (0, 1) or (code == 0 and kind != "files"):
            return no("참조를 파일로 두지 않는 저장소라 기록(reflog)을 읽지 못함")
        code, out, _ = git(real, "for-each-ref", "--format=%(refname)", "refs/worktree", "refs/bisect", "refs/rewritten")
        if code != 0 or out:
            return no(f"이 worktree에만 있는 참조가 있음({inbox.short(out, 60)})" if code == 0 else "worktree의 참조를 읽지 못함")
        code, out, _ = git(real, "status", "--porcelain", "--untracked-files=normal")
        if code != 0 or out:
            return no(f"커밋하지 않은 변경이 있음({len(out.splitlines())}개)" if code == 0 else "git status를 읽지 못함")
        code, out, _ = git(real, "ls-files", "-v")
        hidden = [line for line in out.splitlines() if line[:1].islower() or line[:1] == "S"]
        if code != 0 or hidden:
            return no(f"git status가 보지 않는 표시(assume-unchanged·skip-worktree)가 붙은 파일이 있음({len(hidden)}개)" if code == 0
                      else "파일 표시를 읽지 못함")
        changed = differing(real)
        if changed != 0:
            return no(f"색인과 바이트가 다른 추적 파일이 있음({changed}개). clean 필터·ident 같은 변환이 git status에서 가린 수정일 수 있다"
                      if changed else "추적 파일을 색인과 견주지 못함")
        log = logged(os.path.join(parts[1], "logs", "HEAD"))   # 이 worktree의 HEAD가 거쳐 온 커밋들
        code, orig, _ = git(real, "rev-parse", "-q", "--verify", "ORIG_HEAD^{commit}")
        if log is None or code not in (0, 1) or not all(map(OID.fullmatch, orig.split())):
            return no("HEAD 기록(reflog)이나 ORIG_HEAD를 읽지 못함")
        v["past"] = sorted({*log, *orig.split()})
        code, v["head"], _ = git(real, "rev-parse", "--verify", "HEAD^{commit}")
        if code != 0 or not OID.fullmatch(v["head"]):
            return no("HEAD 커밋을 읽지 못함")
        code, ref, _ = git(real, "symbolic-ref", "-q", "HEAD")   # 0은 브랜치, 1은 브랜치 없음(detached). 그 밖은 모르는 것이다
        if code not in (0, 1) or (code == 0) != ref.startswith("refs/heads/"):
            return no("어느 브랜치인지 읽지 못함")
        v["branch"] = branch = ref[len("refs/heads/"):]
        if branch and not branch.startswith(PREFIX):
            return no(f"브랜치 {branch}은(는) {PREFIX}로 시작하지 않음")
        if branch and not is_branch(real, branch):
            return no(f"HEAD에 적힌 브랜치 이름 {branch}이(가) 저장소에 있는 이름과 철자가 다름")
        log = logged(os.path.join(parts[2], "logs", "refs", "heads", branch)) if branch else set()
        if log is None:
            return no("브랜치 기록(reflog)을 읽지 못함")
        v["past"] = sorted({*v["past"], *log})   # 브랜치를 지우면 그 브랜치의 기록도 사라진다
        if rule and branch == rule["base"]:
            return no(f"브랜치 {branch}은(는) 기준 브랜치임")
        v["ok"] = True
        return v

    def prs(self, repo, branch, state):
        """(그 저장소에서 그 브랜치로 낸 그 상태의 PR들, 까닭). 읽지 못했거나 다 읽지 못했으면 None."""
        code, out, err = run(["gh", "pr", "list", "--repo", repo, "--head", branch, "--state", state, "--limit", LIMIT,
                              "--json", PR_FIELDS], self.home)
        if code != 0:
            return None, inbox.short(err, 80) or "gh를 실행하지 못함"
        try:
            rows = json.loads(out)
        except ValueError:
            rows = None
        if not valid_prs(rows, repo, state, branch):
            return None, "gh 출력이 틀에 맞지 않음"
        return (rows, "") if len(rows) < LIMIT else (None, f"{state} PR이 {LIMIT}개 이상이라 다 읽지 못함")

    def look(self, name):
        """작업 공간 하나의 판정. 원격과 PR을 먼저 보고, 로컬 조건은 맨 끝에 읽는다(HEAD를 읽은 뒤의 틈을 줄인다)."""
        first = self.local(name)
        if not first["ok"]:
            return first
        real, main, head, branch = first["path"], first["main"], first["head"], first["branch"]
        notes, basis, left, pr = [], "", "", None

        def no(why):
            first["ok"], first["why"] = False, why
            return first

        where = origin_repo(main)
        if not where:
            return no("origin 주소가 하나가 아니거나 호스트/소유자/저장소 꼴이 아님(설정에 적힌 값과 실제 주소가 달라도). 어느 저장소의 PR을 볼지 모름")
        repo = "/".join(where)
        code, out, _ = git(main, "ls-remote", "--heads", "origin")
        rows = [line.split("\t") for line in out.splitlines()]
        if code != 0 or not all(len(r) == 2 and OID.fullmatch(r[0]) and r[1].startswith("refs/heads/") for r in rows):
            return no("origin의 브랜치를 읽지 못함")
        heads = {ref[len("refs/heads/"):]: oid for oid, ref in rows}
        merged = []
        if branch:
            opened, why = self.prs(repo, branch, "open")
            if opened is None:
                return no(f"열린 PR을 읽지 못함: {why}")
            if opened:
                return no("같은 브랜치의 열린 PR이 있음: " + opened[0]["url"])
            merged, why = self.prs(repo, branch, "merged")
            if merged is None:
                return no(f"머지된 PR을 읽지 못함: {why}")
            merged = [p for p in merged if not p["isCrossRepository"]]
        if merged:
            fits = [p for p in merged if head == p["headRefOid"] or git(real, "merge-base", "--is-ancestor", head, p["headRefOid"])[0] == 0]
            if not fits:
                return no(f"로컬에만 있는 커밋이 있음: 로컬 head {head[:7]}이(가) 머지된 PR head {merged[0]['headRefOid'][:7]}의 조상인지 확인되지 않음")
            pr = max(fits, key=lambda p: p["number"])
            kept = f"refs/pull/{pr['number']}/head"   # gh의 답과 별개로, origin이 그 PR의 head로 그 커밋을 갖고 있나
            code, out, _ = git(main, "ls-remote", "origin", kept)
            if code != 0 or out != f"{pr['headRefOid']}\t{kept}":
                return no(f"origin의 {kept}가 PR head와 같은지 확인하지 못함")
            code, me, err = run(["gh", "api", "--hostname", where[0], "user", "--jq", ".login"], self.home)
            if code != 0 or not one_line(me):
                return no(f"gh 사용자를 읽지 못함: {inbox.short(err, 80) or 'gh 출력이 비었음'}")
            if pr["author"]["login"] != me:
                return no(f"PR 작성자({pr['author']['login']})가 gh 사용자({me})와 다름")
            basis = f"PR {pr['url']} MERGED head {pr['headRefOid']}"
        else:
            refs = git(real, "branch", "-r", "--contains", head, "--format=%(refname)")[1].splitlines()
            kept = [r[len("refs/remotes/origin/"):] for r in refs if r.startswith("refs/remotes/origin/")]
            if not any(heads.get(b) and (heads[b] == head or git(real, "merge-base", "--is-ancestor", head, heads[b])[0] == 0) for b in kept):
                return no("머지된 PR이 없는데 지금 origin의 어느 브랜치에도 없는 커밋이 있음")
            basis = f"PR 없이 닫힌 작업, 커밋 {head}이(가) origin에 있음"
        safe = {*heads.values(), *([pr["headRefOid"]] if pr else [])}   # origin의 브랜치들과 머지된 PR head. 이 저장소에 없는 것은 빼고 견준다
        code, out, _ = git(real, "rev-list", "--ignore-missing", "-n", "1", "--stdin",
                           stdin="".join(f"{oid}\n" for oid in first["past"]) + "".join(f"^{oid}\n" for oid in sorted(safe)))
        if code != 0 or out:
            return no("이 worktree나 브랜치의 기록(reflog)이나 ORIG_HEAD에만 남은 커밋이 있음. origin이나 머지된 PR에 없고 함께 사라진다"
                      if code == 0 else "기록(reflog)의 커밋이 origin에 있는지 견주지 못함")
        if branch in heads:
            left = branch
            notes.append(f"원격 브랜치 origin/{branch}은(는) 지우지 않음(물어야 함)")
        v = self.local(name)   # 원격을 읽는 동안 달라진 것이 없는지 맨 끝에 다시 본다
        if v["ok"] and any(v[k] != first[k] for k in ("path", "main", "head", "branch", "past")):
            v["ok"], v["why"] = False, "판정하는 동안 HEAD나 브랜치가 바뀜"
        if v["ok"]:
            v.update(notes=notes, basis=basis, left=left, pr=pr)
        return v


def remove(judge, v, say):
    """worktree → 로컬 브랜치 순서로 지운다. (한 일들, 멈춘 까닭이나 빈 글)을 돌려준다."""
    main, branch, done = v["main"], v["branch"], []

    def step(*args):
        code, _, err = git(main, *args)
        say(f"      $ git -C {main} {' '.join(args)} → 종료 코드 {code}" + (f" ({inbox.short(err, 120)})" if code else ""))
        return code

    now = judge.look(v["name"])   # 판정 뒤에 세션이 붙었거나, 꺼졌거나, HEAD가 움직였거나, 원격·PR이 달라졌으면 지우지 않는다
    if not now["ok"] or any(now[k] != v[k] for k in ("path", "main", "head", "branch", "on", "since", "basis")):
        return done, "지우기 직전에 다시 보니 달라짐: " + (now.get("why") if not now["ok"] else "HEAD나 켠 값이 판정 때와 다름")
    if step("worktree", "remove", v["path"]) != 0:
        return done, "worktree 지우기가 거부됨"
    done.append("worktree 지움")
    if branch:
        code, out, _ = git(main, "worktree", "list", "--porcelain")
        if code != 0 or f"branch refs/heads/{branch}" in out.splitlines():
            return done, "로컬 브랜치를 다른 worktree가 쓰고 있어 남김"
        # 브랜치가 판정한 커밋에 있을 때만 지워진다. 그새 다른 브랜치를 가리키는 링크로 바뀌었어도 따라가지 않는다
        if step("update-ref", "--no-deref", "-d", "refs/heads/" + branch, v["head"]) != 0:
            return done, "로컬 브랜치가 판정 뒤에 움직였거나 지우기가 거부됨"
        for key in ("remote", "merge", "rebase"):   # git이 스스로 적는 추적 설정만 치운다. description 같은 사용자의 글은 남긴다
            git(main, "config", "--unset-all", f"branch.{branch}.{key}")
        done.append("로컬 브랜치 지움")
    return done, ""


def line_of(v):
    who = f"{', '.join(v['tasks']) or '?'} · {v['path']}"
    if not v["ok"]:
        return f"{who} · {v['why']}"
    return (f"{who} · {v['branch'] or '브랜치 없음'} · 근거: {v['basis']} · 지울 것: worktree{', 로컬 브랜치' if v['branch'] else ''}"
            + "".join(f" · {n}" for n in v["notes"]) + f" · 묻지 않고: {'켜짐' if v['on'] else '꺼짐'}")


def sweep(args, home, when):
    judge = Judge(home, args.task)
    if judge.root.is_symlink():
        print(f"cleanup.py: {judge.root}이(가) 링크다. 그 아래는 아무것도 보지 않는다", file=sys.stderr)
        return 2
    names = sorted(p.name for p in judge.root.iterdir() if p.is_dir() or p.is_symlink()) if judge.root.is_dir() else []
    if args.task:
        names = [n for n in names if args.task in [t["id"] for t in judge.owners(n)]]
        if not names:
            print(f"cleanup.py: 작업 {args.task}이(가) 쓰는 worktrees/ 아래 작업 공간이 없음", file=sys.stderr)
            return 2
    print(f"상태 폴더: {home} · {'지운다(--apply)' if args.apply else 'dry-run(지우지 않음)'}")
    warn = read_rules(home)[1]
    if warn:
        print(f"경고: {warn}")
    groups = {"정리함": [], "멈춤": [], "물어야 함": [], "미룸": [], "정리 가능": [], "건너뜀": []}
    left, unlogged = [], False
    for name in names:
        v = judge.look(name)
        if not v["ok"]:
            groups["건너뜀"].append(line_of(v))
        elif not args.apply:
            groups["정리 가능"].append(line_of(v))
        elif not v["on"]:
            groups["물어야 함"].append(line_of(v))
        elif unlogged:
            groups["미룸"].append(line_of(v) + " · 앞의 기록을 남기지 못해 더 지우지 않음")
        elif len(groups["정리함"]) + len(groups["멈춤"]) >= args.max:
            groups["미룸"].append(line_of(v) + f" · 이번에는 --max {args.max}까지만 지움. 다시 돌리면 지운다")
        else:
            log = []
            done, stuck = remove(judge, v, log.append)
            line = (f"- {when} {v['project']}/{', '.join(v['tasks'])} 자동 정리(delete) | 규칙: {v['since']} | "
                    f"대상: worktree {v['path']}" + (f" · 브랜치 {v['branch']}" if v["branch"] else "") +
                    f" | 근거: {v['basis']} · 로컬 head {v['head']} | 결과: {' · '.join(done) or '지운 것 없음'}"
                    + (f" · 멈춤: {stuck}" if stuck else "") + (f" · 원격 브랜치 origin/{v['left']}은 남김" if v["left"] else ""))
            try:
                note(home, line)
            except OSError as error:   # 이미 지운 뒤다. 무엇을 했는지 여기라도 남기고, 남은 것은 지우지 않는다
                unlogged = True
                print(f"cleanup.py: decisions.md에 적지 못함({error}). 적으려던 줄: {line}", file=sys.stderr)
            groups["멈춤" if stuck else "정리함"].append("\n".join([line_of(v) + (f" · 멈춤: {stuck}" if stuck else "")] + log))
            left += [v["left"]] * bool(v["left"] and not stuck)
    for title, rows in groups.items():
        if rows or title in (("정리함", "건너뜀") if args.apply else ("정리 가능", "건너뜀")):
            print(f"== {title} ({len(rows)})")
            print("\n".join(f"  - {row}" for row in rows) or "  없음")
    count = {k: len(rows) for k, rows in groups.items()}
    if args.apply:
        print(f"정리함 {count['정리함']}개 · 멈춤 {count['멈춤']}개 · 물어야 함 {count['물어야 함']}개 · "
              + (f"미룸 {count['미룸']}개 · " if count["미룸"] else "") + f"건너뜀 {count['건너뜀']}개"
              + (f" · 남은 원격 브랜치 {len(left)}개(물어야 함)" if left else ""))
        return 1 if count["멈춤"] or unlogged else 0
    on = sum("묻지 않고: 켜짐" in row for row in groups["정리 가능"])
    print(f"정리 가능 {count['정리 가능']}개(묻지 않고 {on}개, 물어야 함 {count['정리 가능'] - on}개) · 건너뜀 {count['건너뜀']}개 · "
          "dry-run이라 아무것도 지우지 않았다")
    return 0


def main():
    parser = argparse.ArgumentParser(description="끝난 작업의 worktree·로컬 브랜치 정리(기본은 목록만). 원격 브랜치는 지우지 않는다")
    parser.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
    parser.add_argument("--apply", action="store_true", help="조건이 모두 맞고 켜 둔 저장소의 것을 지운다")
    parser.add_argument("--task", help="이 작업이 쓰는 작업 공간만")
    parser.add_argument("--max", type=int, default=MAX, help=f"한 번에 지울 수(기본 {MAX})")
    sub = parser.add_subparsers(dest="cmd")
    trust = "--said는 확인하지 못하고 그대로 적는다. 상태 폴더에 쓸 수 있으면 누구나 켤 수 있다. 사용자가 말했을 때만 돌린다"
    for name in ("on", "off"):
        cmd = sub.add_parser(name, help="저장소 하나를 켠다" if name == "on" else "저장소 하나를 끈다", description=trust)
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
        with locked(home):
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
