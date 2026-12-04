#!/usr/bin/env python3
"""macOS 메모리·스왑·Data 여유를 잰다. 기본은 읽기만 하며 프로세스를 닫지 않는다."""

import argparse
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from decimal import Decimal
from pathlib import Path

GIB = 1024**3
WARN_FREE, DANGER_FREE = 25, 15
WARN_SWAP, DANGER_SWAP = 4 * GIB, 8 * GIB
LAUNCH_MIN_FREE = 30
LOG_MAX_BYTES = 1024**2
DEFAULT_LOG = "~/Library/Logs/mem-guard.jsonl"
LEVELS = ("괜찮음", "주의", "위험")
APPS = ("Aside", "Claude 앱", "claude CLI", "codex", "Chrome")
APP_NAMES = {"Aside": "Aside", "Claude": "Claude 앱", "Codex": "codex", "Google Chrome": "Chrome"}
DATA_VOLUME = Path("/System/Volumes/Data")


def command(*args):
    try:
        result = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace",
                                env={**os.environ, "LC_ALL": "C"}, timeout=5, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def mac_memory():
    pressure = command("/usr/bin/memory_pressure", "-Q")
    swap = command("/usr/sbin/sysctl", "vm.swapusage")
    free_match = re.search(r"^System-wide memory free percentage:[ \t]+([0-9]{1,3})%[ \t]*$", pressure or "", re.M)
    swap_match = re.search(r"^vm\.swapusage: +total = \S+ +used = ([0-9]{1,12}(?:\.[0-9]+)?)([BKMGT])(?=\s|$)", swap or "")
    free = int(free_match[1]) if free_match else None
    used = int(Decimal(swap_match[1]) * 1024 ** "BKMGT".index(swap_match[2])) if swap_match else None
    return (free if free is not None and free <= 100 else None), used


def memory_signals():
    if sys.platform == "darwin":
        return mac_memory()
    # 라우터는 Linux에서도 기존 빈 메모리 계산을 쓴다.
    try:
        fields = dict(re.findall(r"^(\w+):\s+(\d+) kB$", Path("/proc/meminfo").read_text(), re.M))
        free = int(fields["MemAvailable"]) * 100 / int(fields["MemTotal"])
        used = (int(fields["SwapTotal"]) - int(fields["SwapFree"])) * 1024
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        return None, None
    return (free if 0 <= free <= 100 else None), (used if used >= 0 else None)


def disk_free_bytes():
    try:
        return shutil.disk_usage(DATA_VOLUME).free
    except OSError:
        return None


def process_group(executable):
    bundle = re.search(r"(?:^|/)([^/]+)\.app(?:/|$)", executable)
    if bundle:
        return APP_NAMES.get(bundle[1], bundle[1])
    name = Path(executable).name
    if name == "claude" or re.search(r"/claude/versions/[^/]+$", executable):
        return "claude CLI"
    if name in ("codex", "codex-term", "codex-app-server"):
        return "codex"
    return name


def read_processes():
    raw = command("/bin/ps", "-ww", "-axo", "rss=,comm=")
    if not raw or not raw.strip():
        return None
    rss, counts = Counter(), Counter()
    for row in raw.splitlines():
        match = re.fullmatch(r"\s*([0-9]{1,12})\s+(.+)", row)
        if not match:
            return None
        name = "".join(ch for ch in process_group(match[2].strip()) if ch.isprintable())[:80]
        if not name:
            return None
        rss[name] += int(match[1]) * 1024
        counts[name] += 1
    return {name: {"rss_bytes": rss[name], "processes": counts[name]} for name in rss}


def ranked(groups):
    return sorted(groups, key=lambda name: (-groups[name]["rss_bytes"], name))


def measure():
    free, swap = memory_signals()
    disk = disk_free_bytes()
    groups = read_processes()
    level = "모름"
    if free is not None and swap is not None and disk is not None and groups is not None:
        level = LEVELS[0]
        if free < DANGER_FREE or swap >= DANGER_SWAP:
            level = LEVELS[2]
        elif free < WARN_FREE or swap >= WARN_SWAP:
            level = LEVELS[1]
    biggest = ranked(groups or {})
    return {
        "at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "level": level, "mem_free_pct": free, "swap_used_bytes": swap, "disk_free_bytes": disk,
        "apps": None if groups is None else {name: groups.get(name, {"rss_bytes": 0, "processes": 0}) for name in APPS},
        "other": None if groups is None else {name: groups[name] for name in [n for n in biggest if n not in APPS][:5]},
        "top": [{"name": name, **groups[name]} for name in biggest[:3]],
    }


def launch_snapshot():
    free, swap = memory_signals()
    can_launch = free is not None and swap is not None and free >= LAUNCH_MIN_FREE and swap < WARN_SWAP
    groups = {} if can_launch else read_processes()
    return {"mem_free_pct": free, "swap_used_bytes": swap, "mem_top": ranked(groups or {})[:3]}


def amount(size):
    return "모름" if size is None else f"{size / GIB:.2f} GiB"


def report_group(name, group):
    return f"{name} {amount(group['rss_bytes'])} ({group['processes']}개 프로세스)"


def close_candidates(sample):
    top = ", ".join(report_group(item["name"], item) for item in sample["top"])
    return ("닫을 후보(RSS 합): " + (top or "모름") +
            ". 끝난 작업 세션부터 확인. 실제 확보량은 공유 메모리 등에 따라 다름.")


def render(sample):
    free = sample["mem_free_pct"]
    lines = [
        f"메모리: {sample['level']}",
        f"빈 메모리: {'모름' if free is None else f'{free:g}%'}",
        f"스왑 사용: {amount(sample['swap_used_bytes'])}",
        f"Data 볼륨 여유: {amount(sample['disk_free_bytes'])}",
    ]
    for key, label in (("apps", "앱"), ("other", "그 밖 상위 5개")):
        groups = sample[key]
        details = "모름"
        if groups is not None:
            details = ", ".join(report_group(name, group) for name, group in groups.items()) or "없음"
        lines.append(f"{label}: {details}")
    return "\n".join([*lines, close_candidates(sample)])


def notify(sample):
    script = """on run argv
    display notification (item 2 of argv) with title (item 1 of argv)
end run"""
    return command("/usr/bin/osascript", "-e", script, f"메모리 {sample['level']}", close_candidates(sample)) is not None


def log_sample(path, sample, send_notification):
    """로그별 잠금으로 단계 비교와 기록을 한 번에 한다. 넘치면 최근 행을 남긴다."""
    with path.with_name(path.name + ".lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = LEVELS[0]
        try:
            with path.open("rb") as old:
                size = old.seek(0, os.SEEK_END)
                old.seek(max(0, size - LOG_MAX_BYTES))
                if size > LOG_MAX_BYTES:
                    old.readline(LOG_MAX_BYTES)
                rows = old.read(LOG_MAX_BYTES).splitlines(keepends=True)
        except FileNotFoundError:
            size, rows = 0, []
        if rows and not rows[-1].endswith(b"\n"):
            rows.pop()  # 중간에 끊긴 행 뒤에 새 JSON을 이어 쓰지 않는다
        if rows:
            try:
                last = json.loads(rows[-1]).get("last_known_level")
                if last in LEVELS:
                    previous = last
            except (ValueError, AttributeError):
                pass
        level = sample["level"]
        known = level if level in LEVELS else previous
        row = (json.dumps({**sample, "last_known_level": known}, ensure_ascii=False) + "\n").encode()
        if len(row) > LOG_MAX_BYTES:
            raise OSError("sample exceeds log limit")
        if size == sum(map(len, rows)) and size + len(row) <= LOG_MAX_BYTES:
            with path.open("ab") as out:
                out.write(row)
        else:
            # 같은 파일시스템에서 원자적으로 바꿔 로그를 읽는 쪽에는 완성된 파일을 보인다.
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
                temp = Path(out.name)
                try:
                    kept = []
                    remaining = LOG_MAX_BYTES - len(row)
                    for old_row in reversed(rows):
                        if len(old_row) > remaining:
                            break
                        kept.append(old_row)
                        remaining -= len(old_row)
                    out.writelines(reversed(kept))
                    out.write(row)
                    out.flush()
                    temp.replace(path)
                finally:
                    temp.unlink(missing_ok=True)
        # 재시도해도 같은 상승을 다시 알리지 않도록 먼저 기록한다.
        if send_notification and LEVELS.index(known) > LEVELS.index(previous):
            return notify(sample)
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="macOS의 메모리, 스왑, 디스크 여유, 앱별 RSS를 잰다.")
    parser.add_argument("action", choices=["measure"])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--log", type=Path, help="최근 측정을 최대 1 MiB JSONL에 덧붙인다.")
    parser.add_argument("--notify", action="store_true", help="주의 이상으로 새로 오를 때 알린다.")
    args = parser.parse_args(argv)

    sample = measure()
    print(json.dumps(sample, ensure_ascii=False) if args.json else render(sample))
    if args.log or args.notify:
        path = (args.log or Path(DEFAULT_LOG)).expanduser()
        try:
            if not log_sample(path, sample, args.notify):
                print("mem_guard.py: macOS 알림 요청 실패", file=sys.stderr)
                return 1
        except OSError as err:
            print(f"mem_guard.py: 로그를 쓰지 못함({type(err).__name__})", file=sys.stderr)
            return 1
    return 2 if sample["level"] == "모름" else 0


if __name__ == "__main__":
    sys.exit(main())
