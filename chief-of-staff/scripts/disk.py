#!/usr/bin/env python3
"""디스크 문지기. 새 작업 공간이나 세션을 만들어도 되는지 디스크 사용률로 판정한다. 표준 라이브러리만, 읽기만 한다.

  disk.py measure [--json]                    상태 폴더가 있는 볼륨의 전체·쓴 것·남은 것·사용률
  disk.py check --need-gb 2                   지금과 2 GiB를 더 쓴 뒤의 사용률 → 허용(종료 코드 0) | 보류(1) | 모름(2)
  disk.py check --repo <프로젝트 체크아웃>     필요한 크기를 그 저장소의 다른 worktree 크기 중앙값으로 어림한다

사용률은 쓴 것 ÷ (쓴 것 + 남은 것)이다. `df`의 Capacity와 같은 값이고, 올리지 않고 내려서 보인다.
지금이든 더 쓴 뒤든 한도 이상이면 보류다. 잴 수 없거나 설정이 깨졌으면 모름이고 만들지 않는 쪽으로 다룬다.
한도는 상태 폴더의 disk.json {"limit_pct": 90} 하나에서 읽는다. 없으면 90이다.

--path  상태 폴더 대신 이 경로가 있는 볼륨을 잰다
--disk  시험용. measure --json이 낸 모양의 파일을 재는 대신 읽는다
이 스크립트는 아무것도 지우지 않고 대기열도 쓰지 않는다. 대기열은 disk_queue.py가 맡는다.
"""
import argparse
import json
import math
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path

GIB = 2 ** 30
LIMIT = 90        # disk.json이 없을 때의 한도(%)
NEED_GB = 1.0     # worktree 크기를 어림할 수 없을 때 쓰는 값(GiB)
CONFIG = "disk.json"


class BadDisk(ValueError):
    pass


def amount(value, what, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise BadDisk(f"{what}이(가) {low}~{high} 사이의 숫자가 아님")
    return value


def limit_of(home):
    """상태 폴더의 disk.json → 한도(%). 없으면 LIMIT. 깨진 설정을 기본값으로 넘기지 않는다."""
    try:
        config = json.loads((Path(home) / CONFIG).read_text("utf-8"))
    except FileNotFoundError:
        return LIMIT
    except (OSError, ValueError) as err:
        raise BadDisk(f"{CONFIG}을 읽지 못함: {type(err).__name__}") from None
    if not isinstance(config, dict) or set(config) != {"limit_pct"}:
        raise BadDisk(f'{CONFIG}은 {{"limit_pct": 숫자}} 하나여야 함')
    return amount(config["limit_pct"], f"{CONFIG}의 limit_pct", 1, 99)


def measure(path):
    """그 경로가 있는 볼륨을 `df -kP`로 잰다. → {"path", "total", "used", "avail"}(바이트)."""
    path = os.path.abspath(path)
    try:
        proc = subprocess.run(["df", "-kP", path], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as err:
        raise BadDisk(f"df 실행 실패: {type(err).__name__}") from None
    lines = proc.stdout.strip().splitlines()
    found = re.search(r"\s(\d+)\s+(\d+)\s+(\d+)\s+\d+%(?:\s|$)", lines[-1]) if len(lines) >= 2 else None
    if proc.returncode or not found:
        raise BadDisk("df 출력을 읽지 못함")
    total, used, avail = (int(n) * 1024 for n in found.groups())
    return checked({"path": path, "total": total, "used": used, "avail": avail})


def checked(seen):
    for key in ("total", "used", "avail"):
        if isinstance(seen.get(key), bool) or not isinstance(seen.get(key), int) or seen[key] < 0:
            raise BadDisk(f"측정값의 {key}가 0 이상의 정수가 아님")
    if seen["used"] + seen["avail"] == 0:
        raise BadDisk("쓴 것과 남은 것이 모두 0")
    return seen


def load(file):
    try:
        seen = json.loads(Path(file).read_text("utf-8"))
    except (OSError, ValueError) as err:
        raise BadDisk(f"--disk 파일을 읽지 못함: {type(err).__name__}") from None
    if not isinstance(seen, dict):
        raise BadDisk("--disk 파일이 JSON 객체가 아님")
    return checked({"path": str(file), **seen})


def rate(seen, need_gb=0.0):
    """사용률(%). need_gb를 주면 그만큼 더 쓴 뒤의 값이다."""
    return 100 * (seen["used"] + need_gb * GIB) / (seen["used"] + seen["avail"])


def shown(pct):
    """내려서 보인다. 올리면 한도와 같아 보인다."""
    return f"{math.floor(pct * 10) / 10:g}"


def judge(seen, limit, need_gb=0.0):
    """잰 값과 한도 → 허용 | 보류. 지금이든 need_gb를 더 쓴 뒤든 한도 이상이면 보류다."""
    now, after = rate(seen), rate(seen, need_gb)
    held = after >= limit   # 필요한 크기는 0 이상이라 더 쓴 뒤의 값이 늘 지금 값 이상이다
    why = f"디스크 {shown(now)}%" + (f", {need_gb:g} GiB를 더 쓰면 {shown(after)}%" if need_gb else "")
    why += f" ≥ 한도 {limit:g}%" if held else f"(한도 {limit:g}%)"
    return {"verdict": "보류" if held else "허용", "now": now, "after": after, "limit": limit, "need_gb": need_gb,
            "seen": seen, "why": why, "error": None}


def gate(home, need_gb=0.0, path=None, fake=None):
    """한도를 읽고 재서 판정한다. → {"verdict": 허용 | 보류 | 모름, "now", "after", "limit", "need_gb", "seen", "why", "error"}."""
    try:
        return judge(load(fake) if fake else measure(path or home), limit_of(home), need_gb)
    except BadDisk as err:
        return {"verdict": "모름", "now": None, "after": None, "limit": None, "need_gb": need_gb, "seen": None,
                "why": f"디스크를 재지 못함({err})", "error": str(err)}


def tree_size(path):
    """폴더가 디스크에서 차지하는 크기(바이트). 링크는 따라가지 않는다."""
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_blocks * 512
            except OSError:
                pass
    return total


def estimate(repo):
    """새 worktree가 쓸 크기 어림(GiB)과 근거. 같은 저장소의 다른 worktree 크기의 중앙값이고, 없으면 NEED_GB다."""
    if not repo:
        return NEED_GB, "기본값. --repo를 주면 같은 저장소의 worktree 크기로 어림한다"
    try:
        proc = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain"], capture_output=True, text=True,
                              timeout=30, stdin=subprocess.DEVNULL)
        failed = proc.returncode != 0
    except (OSError, subprocess.SubprocessError):
        failed = True
    if failed:
        return NEED_GB, "기본값. worktree 목록을 읽지 못함(git worktree list 실패)"
    paths = [line[len("worktree "):] for line in proc.stdout.splitlines() if line.startswith("worktree ")][1:]  # 첫 줄은 본 체크아웃
    sizes = sorted(tree_size(p) / GIB for p in paths if os.path.isdir(p))
    if not sizes:
        return NEED_GB, "기본값. 같은 저장소에 다른 worktree가 없음"
    need = math.ceil(statistics.median(sizes) * 10) / 10
    return need, f"같은 저장소 worktree {len(sizes)}개 크기의 중앙값(가장 작은 것 {sizes[0]:.2g} · 가장 큰 것 {sizes[-1]:.2g} GiB)"


def main(argv=None):
    parser = argparse.ArgumentParser(description="디스크 사용률로 새 작업 공간·세션을 만들어도 되는지 판정한다.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("measure", "check"):
        sub = commands.add_parser(name)
        sub.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
        sub.add_argument("--path", help="상태 폴더 대신 잴 경로")
        sub.add_argument("--disk", help="시험용. 재는 대신 읽을 measure --json 파일")
        sub.add_argument("--json", action="store_true")
        if name == "check":
            sub.add_argument("--need-gb", type=float, help="새로 쓸 크기(GiB)")
            sub.add_argument("--repo", help="--need-gb 대신. 이 저장소의 다른 worktree 크기로 어림한다")
    args = parser.parse_args(argv)
    home = Path(args.home).expanduser()

    if args.command == "measure":
        result = gate(home, 0.0, args.path, args.disk)
        if result["verdict"] == "모름":
            print("disk.py: " + result["why"], file=sys.stderr)
            return 2
        seen = result["seen"]
        if args.json:
            print(json.dumps({**seen, "pct": result["now"], "limit": result["limit"]}, ensure_ascii=False))
        else:
            sizes = " · ".join(f"{name} {seen[key] / GIB:.4g} GiB" for name, key in (("쓴 것", "used"), ("남은 것", "avail"), ("전체", "total")))
            print(f"디스크: {shown(result['now'])}% 사용 · 한도 {result['limit']:g}% · {sizes} · 잰 곳 {seen['path']}")
        return 0

    if args.need_gb is not None and args.repo:
        parser.error("--need-gb와 --repo는 함께 쓰지 않는다")
    if args.need_gb is None:
        need, basis = estimate(args.repo)
    else:
        try:
            need, basis = amount(args.need_gb, "--need-gb", 0, 1e6), "--need-gb로 받음"
        except BadDisk as err:
            parser.error(str(err))
    result = gate(home, need, args.path, args.disk)
    code = {"허용": 0, "보류": 1, "모름": 2}[result["verdict"]]
    if args.json:
        print(json.dumps({**result, "basis": basis}, ensure_ascii=False))
        return code
    print(f"판정: {result['verdict']}")
    if code == 2:
        print(result["why"] + ". 만들지 않는 쪽으로 다룬다")
        return code
    print(f"디스크: 지금 {shown(result['now'])}% · {need:g} GiB를 더 쓰면 {shown(result['after'])}% · 한도 {result['limit']:g}%")
    print(f"필요: {need:g} GiB({basis})")
    if code:
        print(f"할 일: 새 작업 공간·세션을 만들지 않는다. disk_queue.py add <작업 id> --need-gb {need:g} 로 대기열에 넣고 사용자에게 알린다")
    return code


if __name__ == "__main__":
    sys.exit(main())
