#!/usr/bin/env python3
"""디스크가 한도 이상이면 사용자가 켜 둔 정리 명령을 한 번 돌리고 다시 잰다. 표준 라이브러리만.

  disk_relief.py [--json]            재기만 한다. 한도 이상이면 무엇을 돌릴지 보인다(아무것도 실행하지 않는다)
  disk_relief.py --apply [--json]    한도 이상이고 정리 명령이 켜져 있으면 한 번 돌리고 다시 잰다

종료 코드: 0 허용(한도 아래) · 1 보류(한도 이상) · 2 모름(잴 수 없거나 설정이 깨짐. 띄우지 않는 쪽으로 다룬다)
사용률은 쓴 것 ÷ (쓴 것 + 남은 것)이다(`df`의 Capacity). 올리지 않고 내려서 보인다.
한도는 상태 폴더의 disk.json {"limit_pct": 90}에서 읽고, 없으면 90이다.
정리 명령은 상태 폴더의 disk-relief.json에서만 읽는다:
  {"command": ["<프로그램>", "<인자>", …], "said": "<켜라는 사용자 말 전체>", "timeout_s": 1800}
파일이 없으면 꺼진 것이다(기본). 그때는 아무것도 돌리지 않고 보류로 끝난다.
이 스크립트는 스스로 아무것도 지우지 않는다. 무엇을 지우거나 옮길지는 정리 명령이 정하므로, 켜기 전에 그 명령이 하는 일을 사용자가 안다.
명령은 셸을 거치지 않고 적힌 인자 그대로 한 번만 실행한다. 실패하거나 시간이 넘어도 다시 돌리지 않고 다시 잰 값으로 판정한다.

--path  상태 폴더 대신 이 경로가 있는 볼륨을 잰다
--disk  시험용. 재는 대신 {"used": 바이트, "avail": 바이트} 파일을 읽는다
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

LIMIT = 90          # disk.json이 없을 때의 한도(%)
TIMEOUT_S = 1800    # disk-relief.json에 timeout_s가 없을 때
TAIL = 600          # 정리 명령 출력에서 보고에 옮기는 끝부분(글자)
WORD = {0: "허용", 1: "보류", 2: "모름"}


class Bad(ValueError):
    pass


def read_json(path, what):
    try:
        return json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as err:
        raise Bad(f"{what}을 읽지 못함: {type(err).__name__}") from None


def number(value, what, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise Bad(f"{what}이(가) {low}~{high} 사이의 숫자가 아님")
    return value


def limit_of(home):
    config = read_json(home / "disk.json", "disk.json")
    if config is None:
        return LIMIT
    if not isinstance(config, dict) or "limit_pct" not in config:
        raise Bad("disk.json에 limit_pct가 없음")
    return number(config["limit_pct"], "disk.json의 limit_pct", 1, 99)


def relief_of(home):
    """→ None(꺼짐) 또는 {"command": [...], "said": "...", "timeout_s": 초}. 깨진 설정으로는 아무것도 돌리지 않는다."""
    config = read_json(home / "disk-relief.json", "disk-relief.json")
    if config is None:
        return None
    if not isinstance(config, dict) or set(config) - {"command", "said", "timeout_s"}:
        raise Bad("disk-relief.json의 칸이 틀림(command, said, timeout_s만)")
    command, said = config.get("command"), config.get("said")
    if not isinstance(command, list) or not command or not all(isinstance(a, str) and a and "\0" not in a for a in command):
        raise Bad("disk-relief.json의 command가 글자 인자의 목록이 아님")
    if not isinstance(said, str) or not said.strip():
        raise Bad("disk-relief.json에 said(켜라는 사용자 말)가 없음")
    return {"command": command, "said": said, "timeout_s": number(config.get("timeout_s", TIMEOUT_S), "timeout_s", 1, 86400)}


def measure(path, fake=None):
    """→ 사용률(%). fake는 시험용 파일이고 잴 때마다 다시 읽는다."""
    if fake:
        seen = read_json(Path(fake), "--disk 파일")
        if not isinstance(seen, dict):
            raise Bad("--disk 파일이 JSON 객체가 아님")
        used, avail = (number(seen.get(k), f"--disk의 {k}", 0, 2 ** 62) for k in ("used", "avail"))
    else:
        try:
            proc = subprocess.run(["df", "-kP", os.path.abspath(path)], capture_output=True, text=True, timeout=15,
                                  stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as err:
            raise Bad(f"df 실행 실패: {type(err).__name__}") from None
        lines = proc.stdout.strip().splitlines()
        found = re.search(r"\s(\d+)\s+(\d+)\s+(\d+)\s+\d+%(?:\s|$)", lines[-1]) if len(lines) >= 2 else None
        if proc.returncode or not found:
            raise Bad("df 출력을 읽지 못함")
        used, avail = int(found[2]), int(found[3])
    if used + avail == 0:
        raise Bad("쓴 것과 남은 것이 모두 0")
    return 100 * used / (used + avail)


def shown(pct):
    return f"{math.floor(pct * 10) / 10:g}"   # 올리면 한도와 같아 보인다


def run_once(relief):
    """정리 명령을 한 번 돌린다. → {"rc": 종료 코드 | None, "seconds", "tail", "error"}"""
    start = time.monotonic()
    try:
        proc = subprocess.run(relief["command"], capture_output=True, encoding="utf-8", errors="replace",
                              timeout=relief["timeout_s"], stdin=subprocess.DEVNULL)
        rc, text, error = proc.returncode, (proc.stdout or "") + (proc.stderr or ""), None
    except subprocess.TimeoutExpired:
        rc, text, error = None, "", f"{relief['timeout_s']:g}초 안에 끝나지 않아 멈춤"
    except OSError as err:
        rc, text, error = None, "", f"실행하지 못함: {type(err).__name__}"
    return {"rc": rc, "seconds": round(time.monotonic() - start, 1), "tail": text.strip()[-TAIL:], "error": error}


def decide(home, apply, path=None, fake=None):
    out = {"verdict": 2, "before": None, "after": None, "limit": None, "ran": None, "why": ""}
    try:
        limit = out["limit"] = limit_of(home)
        before = out["before"] = measure(path or home, fake)
        if before < limit:
            out.update(verdict=0, why=f"디스크 {shown(before)}%(한도 {limit:g}%). 정리할 필요 없음")
            return out
        over = f"디스크 {shown(before)}% ≥ 한도 {limit:g}%"
        relief = relief_of(home)
        if relief is None:
            out.update(verdict=1, why=over + ". 정리 명령이 꺼져 있음(disk-relief.json 없음). 새 작업 공간·세션을 만들지 않는다")
            return out
        name = os.path.basename(relief["command"][0])
        if not apply:
            out.update(verdict=1, why=over + f". --apply를 붙이면 켜 둔 정리 명령({name}, 인자 {len(relief['command']) - 1}개)을 한 번 돌린다")
            return out
        ran = out["ran"] = run_once(relief)
        how = ran["error"] or f"종료 코드 {ran['rc']}"
        after = out["after"] = measure(path or home, fake)
        held = after >= limit
        out.update(verdict=1 if held else 0,
                   why=over + f" → 정리 명령 {name} 실행({how}, {ran['seconds']:g}초) → 다시 잼 {shown(after)}%"
                   + (f" ≥ 한도 {limit:g}%. 새 작업 공간·세션을 만들지 않는다" if held else f"(한도 {limit:g}%)"))
    except Bad as err:
        out.update(verdict=2, why=f"판정하지 못함({err}). 만들지 않는 쪽으로 다룬다")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="디스크가 한도 이상이면 켜 둔 정리 명령을 한 번 돌리고 다시 잰다.")
    parser.add_argument("--apply", action="store_true", help="정리 명령을 실행한다(켜져 있을 때만)")
    parser.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", help="상태 폴더")
    parser.add_argument("--path", help="상태 폴더 대신 잴 경로")
    parser.add_argument("--disk", help="시험용. 재는 대신 읽을 파일")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    home = Path(args.home).expanduser()
    out = decide(home, args.apply, args.path, args.disk)
    if args.json:
        print(json.dumps({**out, "verdict": WORD[out["verdict"]]}, ensure_ascii=False, indent=1))
    else:
        if out["ran"] and out["ran"]["tail"]:
            print("정리 명령 출력(끝부분):\n" + "\n".join("  " + line for line in out["ran"]["tail"].splitlines()))
        print(f"디스크 판정: {WORD[out['verdict']]} · {out['why']}")
    return out["verdict"]


if __name__ == "__main__":
    sys.exit(main())
