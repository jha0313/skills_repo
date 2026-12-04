#!/usr/bin/env python3
"""확인된 Herdr 작업자 중 1시간 넘게 쉰 세션을 찾는다. 기본은 목록만."""

import argparse
import datetime as dt
import fcntl
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

PANE_ID = r"w[0-9A-Za-z]+:p[0-9A-Za-z]+"
TAB_ID = r"w[0-9A-Za-z]+:t[0-9A-Za-z]+"
NAME = r"[a-z][a-z0-9_-]{0,31}"
IDLE_LIMIT = dt.timedelta(hours=1)


class Unknown(ValueError):
    pass


def herdr(*args):
    try:
        proc = subprocess.run(["herdr", *args], stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", timeout=10, check=True)
        response = json.loads(proc.stdout)
        result = response["result"]
        if "error" in response or not isinstance(result, dict):
            raise ValueError("result")
        return result
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        raise Unknown(f"herdr {' '.join(args[:2])} 응답 모름") from None


def caller_pane():
    pane = os.environ.get("HERDR_PANE_ID", "")
    if os.environ.get("HERDR_ENV") != "1" or not re.fullmatch(PANE_ID, pane):
        raise Unknown("Herdr 호출자 pane 모름")
    session = herdr("pane", "current", "--current")
    current = session.get("pane")
    if session.get("type") != "pane_current" or not isinstance(current, dict) or pane != current.get("pane_id"):
        raise Unknown("Herdr 호출자 pane 불일치")
    return pane


def agents_by_pane():
    data = herdr("agent", "list")
    agents = data.get("agents")
    if data.get("type") != "agent_list" or not isinstance(agents, list):
        raise Unknown("herdr agent list 형식 모름")
    by_pane = {}
    for agent in agents:
        pane = agent.get("pane_id") if isinstance(agent, dict) else None
        if not isinstance(pane, str) or not re.fullmatch(PANE_ID, pane) or pane in by_pane:
            raise Unknown("herdr agent list의 pane 모름")
        by_pane[pane] = agent
    return by_pane


def workers(tasks):
    by_pane = defaultdict(list)
    if tasks.is_symlink():
        raise Unknown("tasks 폴더가 링크임")
    for folder in sorted(tasks.iterdir()):
        brief = folder / "brief.md"
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", folder.name) or folder.is_symlink() or not brief.is_file() or brief.is_symlink():
            continue
        text = re.sub(r"<!--.*?-->", "", brief.read_text("utf-8"), flags=re.S)
        head = re.split(r"^## ", text, maxsplit=1, flags=re.M)[0]
        header = re.findall(r"^worker:[ \t]*(.*)$", head, re.M)
        if not header:
            continue
        worker = " ".join(header)
        name = re.match(rf"herdr[ \t]+(?:세션[ \t]+)?({NAME})(?=[ \t,(·]|$)", worker)
        panes = set(re.findall(rf"\b{PANE_ID}\b", worker))
        tabs = set(re.findall(rf"\b{TAB_ID}\b", worker))
        checked = re.findall(r"^checked:[ \t]*(.*)$", head, re.M)
        valid = len(header) == 1 and name is not None and len(panes) == 1 and len(tabs) <= 1
        # 판정이 모호한 brief가 이미 pane을 주장하고 있으면 다른 brief로 그 pane을 닫지 않는다.
        for pane in panes:
            by_pane[pane].append((folder, name[1] if valid else None, next(iter(tabs), None),
                                  len(checked) == 1 and bool(checked[0].strip())))
    return by_pane


def idle_age(agent, now):
    value = agent.get("state_changed_at")
    if not isinstance(value, str):
        return None
    try:
        changed = dt.datetime.fromisoformat(value)
        age = now - changed
    except (ValueError, TypeError, OverflowError):
        return None
    return age if age >= dt.timedelta(0) else None


def candidate(pane, agent, claims, caller, now):
    if pane == caller:
        return None, "호출자 pane"
    if not claims:
        return None, "연결된 brief 없음"
    if len(claims) != 1:
        return None, "pane을 가리키는 brief가 여러 개"
    folder, name, tab, checked = claims[0]
    if not name:
        return None, "brief worker 형식 모름"
    if name != agent.get("name") or (tab is not None and tab != agent.get("tab_id")):
        return None, "세션 이름 불일치 또는 tab 불일치"
    if not checked:
        return None, "checked 없음"
    result = folder / "result.md"
    if not result.is_file() or result.is_symlink():
        return None, "result.md 없음"
    status = agent.get("agent_status")
    if status not in ("idle", "done") or agent.get("launch_pending") or agent.get("screen_detection_skipped"):
        return None, "상태 working" if status == "working" else "idle/done 상태 확인 불가"
    age = idle_age(agent, now)
    if age is None:
        return None, "Herdr 마지막 변화 시각 모름"
    if age <= IDLE_LIMIT:
        return None, "마지막 변화 뒤 1시간 이하"
    terminal = agent.get("terminal_id")
    revision = agent.get("revision")
    if not isinstance(terminal, str) or not terminal or type(revision) is not int or revision < 0:
        return None, "Herdr 세션 식별 정보 모름"
    return folder.name, f"checked·result.md 확인, {status}, 마지막 변화 뒤 {age.total_seconds() // 60:g}분"


def identity(agent):
    return tuple(agent.get(key) for key in ("name", "terminal_id", "tab_id", "revision",
                                            "state_change_seq", "agent_status", "state_changed_at"))


def append_decision(log, line):
    end = log.seek(0, os.SEEK_END)
    if end:
        log.seek(-1, os.SEEK_END)
    if end and log.read(1) != b"\n":
        log.write(b"\n")
    log.write(line.encode("utf-8") + b"\n")
    log.flush()


def run(home, apply, maximum):
    closed = 0
    try:
        caller = caller_pane()
        tasks = home / "tasks"
        agents = agents_by_pane()
        by_pane = workers(tasks)
        now = dt.datetime.now(dt.timezone.utc)
        count = 0
        for pane, agent in agents.items():
            task, reason = candidate(pane, agent, by_pane.get(pane), caller, now)
            if task is None:
                print(f"남김 {pane} · {reason}")
                continue
            if count == maximum:
                print(f"미룸 {task} · {pane} · --max {maximum}")
                continue
            if not apply:
                print(f"닫기 후보 {task} · {pane} · {reason}")
                count += 1
                continue
            path = home / "decisions.md"
            if path.is_symlink():
                raise Unknown("decisions.md가 링크임")
            with path.open("a+b") as log:
                fcntl.flock(log, fcntl.LOCK_EX)
                current = agents_by_pane().get(pane)
                latest, proof = candidate(pane, current or {}, workers(tasks).get(pane), caller, dt.datetime.now(dt.timezone.utc))
                if latest != task or identity(current or {}) != identity(agent):
                    print(f"남김 {task} · {pane} · 다시 확인한 대상 또는 상태가 달라짐")
                    continue
                receipt = herdr("pane", "close", pane)
                if receipt.get("type") != "pane_closed" or receipt.get("pane_id") != pane:
                    raise Unknown(f"{task} · {pane} 닫기 응답 모름")
                closed += 1
                count += 1
                line = f"- {dt.datetime.now().astimezone().isoformat(timespec='seconds')} | 세션 자동 닫기 | {task} | {pane} | {proof}"
                try:
                    append_decision(log, line)
                except OSError:
                    print(f"decisions.md에 쓰지 못한 줄 · {line}", file=sys.stderr)
                    raise
                print(f"닫음 {task} · {pane} · {proof}")
    except (Unknown, OSError, UnicodeError) as err:
        why = str(err) if isinstance(err, Unknown) else type(err).__name__
        print(f"멈춤 · {why}", file=sys.stderr)
        print(f"닫음 {closed}개" if apply else "목록 확인 실패")
        return 1 if closed else 2
    print(f"닫음 {closed}개" if apply else f"닫기 후보 {count}개")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="확인된 Herdr 작업자 중 오래 쉰 세션을 찾는다.")
    parser.add_argument("--home", default=os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", type=Path)
    parser.add_argument("--apply", action="store_true", help="목록 조회 대신 조건이 맞는 pane만 닫는다.")
    parser.add_argument("--max", type=int, default=10, metavar="N")
    args = parser.parse_args(argv)
    if args.max < 1:
        parser.error("--max는 1 이상이어야 한다.")
    return run(args.home.expanduser(), args.apply, args.max)


if __name__ == "__main__":
    sys.exit(main())
