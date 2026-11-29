#!/usr/bin/env python3
"""Claude Code PreToolUse: Artifact 결정 선언·선택 호스트 테마 검사.

검사기가 ~/.claude/artifact-theme.json이 있을 때만 로컬 테마를 적용한다.
"""
import json
from pathlib import Path
import subprocess
import sys


def main():
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict) or event.get("tool_name") != "Artifact":
            return 0
        args = event.get("tool_input")
        if not isinstance(args, dict):
            print("결정 검사: Artifact tool_input 객체가 필요합니다", file=sys.stderr)
            return 2
        if args.get("action", "publish") != "publish" or args.get("asset"):
            return 0
        raw = args.get("file_path")
        if not isinstance(raw, str) or Path(raw).suffix.lower() != ".html":
            return 0
        page = Path(raw)
        if not page.is_absolute():
            page = Path(event.get("cwd") or Path.cwd()) / page
        checker = Path(__file__).resolve().parent.parent / "scripts/artifact_decisions.py"
        proc = subprocess.run([sys.executable, "-I", str(checker), "check", str(page)], capture_output=True, text=True, timeout=20)
        if proc.returncode:
            print(proc.stderr.strip() or "결정 검사에 실패했습니다. artifact_decisions.py check를 실행하세요", file=sys.stderr)
            return 2
        return 0
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print("결정 검사 입력/실행 실패: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
