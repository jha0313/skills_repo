#!/usr/bin/env python3
"""Claude·Codex 주간 사용량과 빈 메모리를 읽어 route.py가 받는 JSON으로 낸다. 표준 라이브러리만, 읽기 전용, 네트워크 없음.

  usage.py --herdr-agent <Claude 세션 이름>   # 그 세션의 화면을 herdr로 읽는다
  usage.py --claude-screen screen.txt        # 저장해 둔 화면 글(`-`는 표준 입력)

Claude: 화면 글에서 두 가지를 찾는다.
  - 상태 줄의 `| 5h -- | 7d 42% (3d5h)` 칸. 상태 줄 스크립트가 공식 `rate_limits` 값을 이 꼴로 찍을 때만 있다.
  - `/usage` 화면의 `Current week (all models)`·`Current week (Fable)` 막대. Fable은 로컬 사용량 캐시에서도 읽는다.
Codex: `$CODEX_HOME/sessions`(기본 ~/.codex)의 가장 새 세션 기록에 남은 주간 `rate_limits`.
못 읽은 값은 null이고 까닭은 `notes`에 정해진 낱말로 남긴다. 짐작으로 채우지 않는다.
Claude Code가 받아 둔 사용량(`~/.claude.json`)과 상태 줄이 남긴 원본(`--statusline-file`)은 받은 시각을 비교한다.
  `/usage` 화면 막대 > 두 로컬 출처 중 더 최근 값 > 화면의 상태 줄 순서다. 로컬 값은 60분 넘으면 버린다.
  리셋권은 같은 파일의 `unusedLimitResetStatusCache`(안 쓴 리셋권이 있나)만 읽는다. 장 수와 채워지는 때는 로컬에 없다.
  usage.py --line   # 사람이 읽는 한 줄
  usage.py --line --refresh 5   # 받아 둔 값이 5분보다 오래됐으면 지금 값을 받아 온다
--refresh <분>: `claude -p /usage`(모델을 부르지 않는다. Claude Code가 캐시를 새로 쓴다)와 `codex app-server`의
  `account/rateLimits/read`(Codex 주간 값과 리셋권 장 수·만료)를 돌린다. 받아 오는 것은 두 CLI가 각자의 로그인으로 하고,
  API 키 환경 변수는 넘기지 않는다. usage.py는 계정·잔액·리셋권 id를 옮기지 않는다. 리셋권을 쓰는 명령은 부르지 않는다.
계정 정보, 잔액, 오류 원문은 읽지도 내지도 않는다.
"""
import argparse
import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

WEEK_H = 168
WEEK_MIN = 7 * 1440  # 이 길이의 창만 주간으로 본다
SCAN_FILES, SCAN_BYTES, CHUNK = 40, 16_000_000, 1_000_000
CLOCK_SLACK = 300  # 기록의 시각이 이만큼(초)까지 앞서는 것은 시계 차이로 본다
UTC = dt.timezone.utc
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
STATUS_7D = re.compile(r"\|[ \t]*5h[ \t]+(?:--|\d{1,3}%(?:[ \t]*\([^)\n]*\))?)[ \t]*\|[ \t]*7d[ \t]+(\d{1,3})%(?:[ \t]*\(([^)\n]*)\))?(?=[ \t]*(?:\||$)|[ \t]{2})", re.M)  # 칸의 끝까지 본다
BAR = re.compile(r"Current week \(([^)\n]+)\)\s*\n[^\n]*?(?<![\d.\-])(\d{1,3}(?:\.\d+)?)% used(?:\s*\n\s*Resets ([^\n]+))?")
RESETS = re.compile(r"(?:([A-Za-z]{3})[a-z]* (\d{1,2}) at )?(\d{1,2})(?::(\d{2}))?\s*([ap]m)(?:\s*\(([^)]+)\))?", re.I)


def span_hours(text):
    """'3d5h'·'3h20m'·'45m' → 시간."""
    parts = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?", (text or "").strip())
    if not parts or not any(parts.groups()):
        return None
    d, h, m = (int(x or 0) for x in parts.groups())
    return round(d * 24 + h + m / 60, 2)


def reset_hours(text, now):
    """'Jan 12 at 2:59am (Asia/Seoul)'·'2:59am (UTC)' → 지금부터 몇 시간. 주간 창 안의 다음 시각이 아니면 None."""
    return reset_time(text, now)[0]


def reset_time(text, now):
    """→ (시간 | None, 지난 시각인가). 지난 시각이면 그 화면은 옛 창의 것이다."""
    m = RESETS.search(text or "")
    if not m:
        return None, False
    mon, day, hour, minute, ampm, zone = m.groups()
    tz = UTC
    if zone:
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(zone.strip())
        except Exception:
            return None, False
    if not 1 <= int(hour) <= 12 or (mon and mon.lower() not in MONTHS):
        return None, False
    here = now.astimezone(tz)
    clock = dict(hour=int(hour) % 12 + (12 if ampm.lower() == "pm" else 0), minute=int(minute or 0), second=0, microsecond=0)
    if mon:
        days = [(here.year + n, MONTHS[mon.lower()], int(day)) for n in (-1, 0, 1)]
    else:
        days = [(d.year, d.month, d.day) for d in (here, here + dt.timedelta(days=1))]
    hours = []
    for year, month, d in days:
        for fold in (0, 1):  # 서머타임이 끝나는 날에는 같은 시각이 두 번 온다
            try:
                when = here.replace(year=year, month=month, day=d, fold=fold, **clock)
            except ValueError:
                continue
            back = when.astimezone(UTC).astimezone(tz)
            if (back.hour, back.minute) != (when.hour, when.minute):
                continue  # 서머타임이 시작하는 날의 없는 시각
            hours.append((when.astimezone(UTC) - now.astimezone(UTC)).total_seconds() / 3600)
    if not zone:  # 시간대 이름이 없으면 시각은 짐작하지 않는다. 어느 시간대로 봐도 지난 날짜인지만 본다
        return None, bool(hours) and min(hours, key=abs) < -14
    good = [h for h in hours if 0 <= h <= WEEK_H + 1]
    if good:
        return round(min(good), 2), False
    return None, bool(hours) and min(hours, key=abs) < 0  # 가장 가까운 그 날짜가 이미 지났다


def pool(used, reset_h, source):
    used = float(used)
    return {"used": used, "reset_h": reset_h, "window_h": WEEK_H, "from": source} if 0 <= used <= 100 else None


def parse_claude(text, now):
    """화면 글 → (claude, fable). 같은 값이 여러 번 보이면 마지막(가장 아래) 것."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text or "")
    claude = fable = None
    for name, used, resets in BAR.findall(text):
        left, past = reset_time(resets, now)
        item = None if past else pool(used, left, "/usage 화면")  # 초기화가 지난 화면은 옛 창의 값이다
        if name.strip().lower() == "all models":
            claude = item
        elif name.strip().lower() == "fable":
            fable = item
    if claude is None:
        hits = STATUS_7D.findall(text)
        if hits:
            claude = pool(hits[-1][0], span_hours(hits[-1][1]), "상태 줄")
    return claude, fable


def weekly_in(raw, now):
    """기록 한 줄 → (본 시각, 주간 창) 또는 None. 기본 한도(`limit_id`가 없거나 codex)의 주간 창만 받는다."""
    try:
        event = json.loads(raw)
        limits = event["payload"]["rate_limits"]
        seen = dt.datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
        if seen.tzinfo is None or limits.get("limit_id") not in (None, "codex"):
            return None
        if (seen - now).total_seconds() > CLOCK_SLACK:  # 시계가 틀린 기록은 지금 값이 아니다
            return None
        for window in (limits.get("primary"), limits.get("secondary")):
            if not isinstance(window, dict):
                continue
            used, minutes = window.get("used_percent"), window.get("window_minutes")
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in (used, minutes)):
                continue
            if 0 <= used <= 100 and minutes == WEEK_MIN:
                return seen, window
    except (ValueError, KeyError, AttributeError, TypeError):
        pass
    return None


def last_weekly(path, now):
    """기록 하나를 끝에서부터 덩어리로 읽는다. → (본 시각, 창) | None(없음) | "limit"(다 못 읽음)."""
    try:
        with open(path, "rb") as fh:
            end = size = fh.seek(0, os.SEEK_END)
            tail = b""
            while end > 0 and size - end < SCAN_BYTES:
                start = max(end - CHUNK, 0)
                fh.seek(start)
                lines = (fh.read(end - start) + tail).split(b"\n")
                tail = lines.pop(0) if start > 0 else b""  # 잘린 첫 줄은 앞 덩어리와 붙여 다시 본다
                for raw in reversed(lines):
                    if b'"rate_limits"' in raw:
                        found = weekly_in(raw, now)
                        if found:
                            return found
                end = start
            return "limit" if end > 0 else None
    except OSError:
        return "limit"  # 못 읽은 기록에 더 새 값이 있을 수 있다


def read_codex(home, now):
    """→ (값 | None, 까닭 | None). 가장 새 기록부터 본다."""
    try:
        files = sorted(((p.stat().st_mtime, p) for p in Path(home, "sessions").glob("*/*/*/rollout-*.jsonl")), reverse=True)
    except OSError:
        files = []
    if not files:
        return None, "codex-no-sessions"
    best = None
    for count, (mtime, path) in enumerate(files):
        if best is not None and mtime + CLOCK_SLACK < best[0].timestamp():
            break  # 이보다 먼저 닫힌 기록에는 더 새 값이 있을 수 없다
        if count >= SCAN_FILES:
            return None, "codex-scan-limit"
        found = last_weekly(path, now)
        if found == "limit":  # 끝까지 못 읽은 기록에 더 새 값이 있을 수 있다. 옛 값을 최신으로 내지 않는다
            return None, "codex-scan-limit"
        if found and (best is None or found[0] > best[0]):
            best = found
    if best is None:
        return None, "codex-no-weekly-limit"
    seen, window = best
    left, resets_at = None, window.get("resets_at")
    if isinstance(resets_at, (int, float)) and not isinstance(resets_at, bool):
        left = round((resets_at - now.timestamp()) / 3600, 2)
        if left <= 0:  # 마지막으로 본 뒤에 창이 새로 열렸다. 새 창의 값은 본 적이 없다
            return None, "codex-window-reset-since-last-seen"
    return {"used": float(window["used_percent"]), "reset_h": left, "window_h": round(window["window_minutes"] / 60, 2),
            "age_h": round(max((now - seen).total_seconds(), 0) / 3600, 2), "from": "Codex 세션 기록"}, None


def load_config(path):
    """→ (Claude Code 설정 dict | None, 까닭 | None)."""
    try:
        data = json.loads(Path(path).read_text("utf-8"))
    except FileNotFoundError:
        return None, "claude-cache-missing"
    except (OSError, ValueError):
        return None, "claude-cache-unreadable"
    return (data, None) if isinstance(data, dict) else (None, "claude-cache-unreadable")


def iso_hours(text, now):
    """ISO 시각 → 지금부터 몇 시간. 못 읽으면 None."""
    try:
        when = dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return round((when - now).total_seconds() / 3600, 2) if when.tzinfo else None


def cached_pool(item, key, now, window_h, age_h):
    """캐시의 창 하나 → pool. 받은 뒤에 창이 새로 열렸으면 (None, 까닭)."""
    used = item.get(key) if isinstance(item, dict) else None
    if isinstance(used, bool) or not isinstance(used, (int, float)) or not 0 <= used <= 100:
        return None, None
    left = iso_hours(item.get("resets_at"), now)
    if left is not None and left <= 0:   # 받은 뒤에 창이 새로 열렸다. 새 창의 값은 본 적이 없다
        return None, "claude-cache-window-reset-since-fetch"
    return {"used": float(used), "reset_h": left, "window_h": window_h, "age_h": age_h, "from": "Claude Code 사용량 캐시"}, None


def read_claude_cache(path, now, max_age_h=1):
    """→ ({claude, fable, five_hour} | None, 까닭 | None). 금액·계정은 옮기지 않는다."""
    data, why = load_config(path)
    if data is None:
        return None, why
    try:
        cache = data["cachedUsageUtilization"]
        util, fetched = cache["utilization"], cache["fetchedAtMs"] / 1000
        if cache.get("accountUuid") != (data.get("oauthAccount") or {}).get("accountUuid"):
            return None, "claude-cache-other-account"
        age = (now.timestamp() - fetched) / 3600
        if age < -CLOCK_SLACK / 3600:
            return None, "claude-cache-from-the-future"
        if not math.isfinite(age):
            return None, "claude-cache-unreadable"
        if age > max_age_h:
            return None, "claude-cache-stale"
        age = max(age, 0)
        claude, why = cached_pool(util.get("seven_day"), "utilization", now, WEEK_H, age)
        five, _ = cached_pool(util.get("five_hour"), "utilization", now, 5, age)
        fable = None
        for row in util.get("limits") or []:
            name = (((row.get("scope") or {}).get("model") or {}).get("display_name") or "").lower()
            if row.get("kind") == "weekly_scoped" and name == "fable":
                fable, _ = cached_pool(row, "percent", now, WEEK_H, age)
    except (KeyError, TypeError, AttributeError):
        return None, "claude-cache-unreadable"
    return {"claude": claude, "fable": fable, "five_hour": five}, why or (None if claude else "claude-cache-no-weekly")


def read_statusline(path, now, max_age_h=1):
    """상태 줄의 {at: ISO 또는 epoch 초, rate_limits: 원본} → 로컬 창과 까닭."""
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    try:
        data = json.loads(Path(path).read_text("utf-8"))
        at, limits = data["at"], data["rate_limits"]
        if isinstance(at, str):
            seen = dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
            if seen.tzinfo is None:
                raise ValueError("timezone required")
            at = seen.timestamp()
        if not number(at) or not isinstance(limits, dict):
            raise ValueError("invalid snapshot")
        age = (now.timestamp() - at) / 3600
        if age < -CLOCK_SLACK / 3600:
            return None, "claude-statusline-from-the-future"
        if age > max_age_h:
            return None, "claude-statusline-stale"
        pools, why = {"claude": None, "five_hour": None, "fable": None}, None
        for key, name, hours in (("seven_day", "claude", WEEK_H), ("five_hour", "five_hour", 5)):
            item = limits.get(key)
            if not isinstance(item, dict):
                continue
            used, resets = item.get("used_percentage"), item.get("resets_at")
            if not number(used) or not 0 <= used <= 100 or not number(resets):
                continue
            left = (resets - now.timestamp()) / 3600
            if left <= 0:
                why = "claude-statusline-window-reset-since-fetch"
                continue
            pools[name] = {"used": float(used), "reset_h": round(left, 2), "window_h": hours,
                           "age_h": max(age, 0), "from": "Claude Code 상태 줄 파일"}
        return pools, why or (None if pools["claude"] else "claude-statusline-no-weekly")
    except FileNotFoundError:
        return None, "claude-statusline-missing"
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None, "claude-statusline-unreadable"


def local_claude(config, statusline, now, max_age_h=1):
    """창마다 더 최근 로컬 값을 고른다. 파일에 없는 Fable도 캐시에서만 읽는다."""
    cached, cache_why = read_claude_cache(config, now, max_age_h)
    saved, saved_why = read_statusline(statusline, now, max_age_h)
    pools = {}
    for key in ("claude", "five_hour", "fable"):
        choices = [source[key] for source in (cached, saved) if source and source[key]]
        pools[key] = min(choices, key=lambda p: p["age_h"]) if choices else None
    return pools, [why for why in (saved_why, cache_why) if why]


KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
        "OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY")   # 구독 로그인만 쓰게 넘기지 않는다


def plan_env():
    return {k: v for k, v in os.environ.items() if k not in KEYS}


def refresh_claude(config, now, minutes, statusline, limit=60):
    """두 로컬 출처 모두 minutes분보다 오래됐으면 새로 받는다. 60분 유효기간과 갱신 문턱은 별개다."""
    import tempfile   # --refresh에서만 쓴다
    local, _ = local_claude(config, statusline, now, max_age_h=math.inf)
    if any(p and p["age_h"] * 60 <= minutes for p in local.values()):
        return None
    with tempfile.TemporaryDirectory(prefix="usage-") as empty:   # 프로젝트 설정·기록과 섞이지 않게 빈 폴더에서
        try:
            proc = subprocess.run(["claude", "-p", "/usage"], cwd=empty, capture_output=True, timeout=limit,
                                  stdin=subprocess.DEVNULL, env=plan_env())
        except (OSError, subprocess.SubprocessError):
            return "claude-refresh-failed"
    return None if proc.returncode == 0 else "claude-refresh-failed"


def codex_live(now, limit=20):
    """`codex app-server`의 account/rateLimits/read → (주간 값 | None, 리셋권 | None, 까닭 | None)."""
    import selectors, tempfile, time   # --refresh에서만 쓴다
    try:
        proc = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, env=plan_env(), cwd=tempfile.gettempdir())
    except OSError:
        return None, None, "codex-refresh-failed"
    deadline, result = time.monotonic() + limit, None
    try:
        send = lambda m: (proc.stdin.write(json.dumps(m) + "\n"), proc.stdin.flush())  # noqa: E731
        send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "chief-usage", "version": "1"}}})
        sel = selectors.DefaultSelector()
        sel.register(proc.stdout, selectors.EVENT_READ)
        while result is None and time.monotonic() < deadline:
            if not sel.select(max(deadline - time.monotonic(), 0)):
                continue
            raw = proc.stdout.readline()
            if not raw:
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if msg.get("id") == 1:
                send({"method": "initialized"})
                send({"id": 2, "method": "account/rateLimits/read"})
            elif msg.get("id") == 2:
                result = msg.get("result") if isinstance(msg.get("result"), dict) else {}
    except (OSError, ValueError):
        pass
    finally:
        proc.kill()
        proc.wait()
    if not result:
        return None, None, "codex-refresh-failed"
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    snap = (result.get("rateLimitsByLimitId") or {}).get("codex") or result.get("rateLimits") or {}
    week = None
    if snap.get("limitId") in (None, "codex"):
        for w in (snap.get("primary"), snap.get("secondary")):
            if isinstance(w, dict) and w.get("windowDurationMins") == WEEK_MIN and num(w.get("usedPercent")) and 0 <= w["usedPercent"] <= 100:
                left = round((w["resetsAt"] - now.timestamp()) / 3600, 2) if num(w.get("resetsAt")) else None
                week = {"used": float(w["usedPercent"]), "reset_h": left, "window_h": float(WEEK_H), "age_h": 0.0, "from": "codex app-server"}
                break
    resets, credits = None, result.get("rateLimitResetCredits")
    if isinstance(credits, dict):
        avail = [c for c in credits.get("credits") or [] if isinstance(c, dict) and c.get("status") == "available"]
        count = credits["availableCount"] if num(credits.get("availableCount")) else len(avail)
        ends = [c["expiresAt"] for c in avail if num(c.get("expiresAt"))]
        resets = {"holds": count > 0, "count": int(count),
                  "first_expires_h": round((min(ends) - now.timestamp()) / 3600, 2) if ends else None, "why": None}
    return week, resets, None if week else "codex-refresh-failed"


RESET_CACHE_MS = 3 * 86_400_000   # Claude Code도 사흘 넘은 리셋권 확인은 믿지 않는다


def claude_resets(path, now):
    """안 쓴 리셋권이 있나. 장 수(count)는 로컬에 없어 늘 None이다."""
    data, _ = load_config(path)
    out = {"holds": None, "count": None, "why": "claude-resets-not-cached"}
    try:
        status, ms = data["unusedLimitResetStatusCache"], now.timestamp() * 1000
        if status["accountUuid"] != (data.get("oauthAccount") or {}).get("accountUuid") or not isinstance(status["holdsUnusedReset"], bool):
            return out
        if not (status["checkedAt"] <= ms + CLOCK_SLACK * 1000 and ms - status["checkedAt"] < RESET_CACHE_MS and ms < status["validUntil"]):
            return {**out, "why": "claude-resets-stale"}
        return {"holds": status["holdsUnusedReset"], "count": None, "checked_h": round(max(ms - status["checkedAt"], 0) / 3_600_000, 2), "why": None}
    except (KeyError, TypeError, AttributeError):
        return out


WHY = {"claude-cache-missing": "Claude Code 사용량 캐시 없음", "claude-cache-unreadable": "Claude Code 사용량 캐시를 못 읽음",
       "claude-cache-stale": "Claude Code 사용량 캐시가 60분 넘게 묵음",
       "claude-statusline-missing": "상태 줄 파일 없음", "claude-statusline-unreadable": "상태 줄 파일을 못 읽음",
       "claude-statusline-stale": "상태 줄 파일이 60분 넘게 묵음", "claude-statusline-from-the-future": "상태 줄 파일 시각이 앞날",
       "claude-statusline-no-weekly": "상태 줄 파일에 주간 값 없음",
       "claude-statusline-window-reset-since-fetch": "상태 줄 파일을 받은 뒤 한도 창이 새로 열림",
       "claude-cache-other-account": "캐시가 다른 계정 것", "claude-cache-from-the-future": "캐시 시각이 앞날",
       "claude-cache-window-reset-since-fetch": "캐시를 받은 뒤 주간 창이 새로 열림", "claude-cache-no-weekly": "캐시에 주간 값 없음",
       "claude-weekly-not-on-screen": "화면에 없음", "codex-no-sessions": "Codex 세션 기록 없음",
       "codex-no-weekly-limit": "기록에 주간 한도 없음", "codex-window-reset-since-last-seen": "마지막 기록 뒤 주간 창이 새로 열림",
       "codex-scan-limit": "기록을 다 못 읽음", "codex-refresh-failed": "app-server에서 못 받음"}


def span(hours):
    """시간 → '2일 22시간'·'3시간 20분'·'45분'."""
    minutes = max(int(hours * 60), 0)
    d, h, m = minutes // 1440, minutes % 1440 // 60, minutes % 60
    return f"{d}일 {h}시간" if d else f"{h}시간 {m}분" if h else f"{m}분"


def ago(hours):
    minutes = int(hours * 60)
    return "방금" if minutes < 1 else f"{minutes}분 전" if minutes < 60 else f"{minutes // 60}시간 전" if minutes < 1440 else f"{minutes // 1440}일 전"


def line(data):
    """JSON 출력 → 사람이 읽는 한 줄. 읽지 못한 값은 모름과 까닭."""
    def reason(prefix):
        hit = [WHY[n] for n in data["notes"] if n.startswith(prefix) and n in WHY]
        return hit[-1] if hit else "모름"

    def weekly(name, pool, prefix, extra=""):
        if pool is None:
            return f"{name} 주간 모름({reason(prefix)})"
        text = f"{name} 주간 {pool['used']:g}% 씀 · {100 - pool['used']:g}% 남음"
        text += f" · 리셋 {span(pool['reset_h'])} 뒤" if pool.get("reset_h") is not None else " · 리셋 모름"
        return text + extra + f" · {pool['from']}" + (f" · {ago(pool['age_h'])} 값" if pool.get("age_h") is not None else "")

    parts = []
    five = data.get("claude_5h")
    if five:
        parts.append(f"Claude 5시간 {five['used']:g}% 씀" + (f" · 리셋 {span(five['reset_h'])} 뒤" if five.get("reset_h") is not None else "")
                     + f" · {five['from']} · {ago(five['age_h'])} 값")
    fable = data.get("fable")
    fable_text = f" · Fable {fable['used']:g}% ({fable['from']}" if fable else ""
    if fable:
        fable_text += (f", {ago(fable['age_h'])} 값" if fable.get("age_h") is not None else "") + ")"
    parts.append(weekly("Claude", data.get("claude"), "claude-", fable_text))
    parts.append(weekly("Codex", data.get("codex"), "codex-"))
    held = data["resets"]["claude"]
    if held["holds"] is None:
        claude = "모름(사용자가 Settings > Usage에서 확인)"
    else:
        claude = f"있음(장 수·채워지는 때 모름, {ago(held['checked_h'])} 확인)" if held["holds"] else f"없음({ago(held['checked_h'])} 확인)"
    held = data["resets"]["codex"]
    if held["count"] is not None:
        codex = f"{held['count']}장(채워지는 때 모름" + (f", 첫 만료 {span(held['first_expires_h'])} 뒤)" if held.get("first_expires_h") is not None else ")")
    else:
        codex = "모름(--refresh 때만 읽음)" if held["why"] == "codex-resets-need-refresh" else "모름(app-server에서 못 받음)"
    parts.append(f"리셋권 Claude {claude} · Codex {codex}")
    at = dt.datetime.fromisoformat(data["at"])
    return " | ".join(parts) + f" (잰 시각 {at:%H:%M})"


def mem_free_pct():
    """빈 메모리 %. macOS는 memory_pressure, Linux는 /proc/meminfo."""
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["memory_pressure"], capture_output=True, text=True, timeout=20).stdout
            m = re.search(r"free percentage:\s*(\d+)%", out)
            return int(m[1]) if m else None
        info = dict(re.findall(r"^(\w+):\s+(\d+)", Path("/proc/meminfo").read_text(), re.M))
        return int(info["MemAvailable"]) * 100 / int(info["MemTotal"])  # 반올림하면 문턱 바로 아래가 넘어간다
    except (OSError, KeyError, ValueError, ZeroDivisionError, subprocess.SubprocessError):
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Claude·Codex 주간 사용량과 빈 메모리를 JSON으로 낸다.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--herdr-agent", help="화면을 읽을 Claude 세션 이름")
    source.add_argument("--claude-screen", help="Claude 화면 글 파일(`-`는 표준 입력)")
    parser.add_argument("--codex-home", default=os.environ.get("CODEX_HOME") or "~/.codex")
    parser.add_argument("--now", help="시험용 현재 시각(ISO 8601)")
    parser.add_argument("--claude-json", default=str(Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~", ".claude.json")),
                        help="Claude Code 설정 파일(받아 둔 사용량을 읽는다)")
    parser.add_argument("--statusline-file", default=os.environ.get("CHIEF_OF_STAFF_USAGE_FILE") or
                        str(Path(os.environ.get("CHIEF_OF_STAFF_HOME") or "~/.chief-of-staff", "usage-statusline.json")),
                        help="상태 줄이 남긴 원본 JSON(CHIEF_OF_STAFF_USAGE_FILE, 기본 <상태>/usage-statusline.json)")
    parser.add_argument("--line", action="store_true", help="JSON 대신 사람이 읽는 한 줄을 낸다")
    parser.add_argument("--refresh", type=float, metavar="분", help="받아 둔 값이 이보다 오래됐으면 claude -p /usage와 codex app-server로 지금 값을 받는다")
    args = parser.parse_args(argv)

    now = dt.datetime.fromisoformat(args.now) if args.now else dt.datetime.now()
    now = now.astimezone() if now.tzinfo is None else now
    screen, notes = "", []
    if args.herdr_agent:
        try:
            proc = subprocess.run(["herdr", "agent", "read", args.herdr_agent, "--source", "visible", "--lines", "200"],
                                  capture_output=True, text=True, timeout=30)
            screen = proc.stdout if proc.returncode == 0 else ""
            if proc.returncode != 0:
                notes.append(f"herdr-read-failed-exit-{proc.returncode}")
        except (OSError, subprocess.SubprocessError):
            notes.append("herdr-not-runnable")
    elif args.claude_screen:
        try:
            screen = sys.stdin.read() if args.claude_screen == "-" else Path(args.claude_screen).read_text("utf-8")
        except (OSError, ValueError):
            notes.append("screen-unreadable")
    claude, fable = parse_claude(screen, now)
    config = Path(args.claude_json).expanduser()
    statusline = Path(args.statusline_file).expanduser()
    if args.refresh is not None:
        failed = refresh_claude(config, now, args.refresh, statusline)
        if failed:
            notes.append(failed)
    local, local_notes = local_claude(config, statusline, now)
    claude = claude if claude and claude["from"] == "/usage 화면" else local["claude"] or claude
    fable = fable or local["fable"]
    if claude is None:
        notes.append("claude-weekly-not-on-screen")
    if fable is None:
        notes.append("fable-weekly-not-on-screen")
    notes.extend(local_notes)
    codex, why = read_codex(Path(args.codex_home).expanduser(), now)
    codex_resets = {"holds": None, "count": None, "why": "codex-resets-need-refresh"}
    if args.refresh is not None and (codex is None or codex["age_h"] * 60 > args.refresh):
        live, live_resets, failed = codex_live(now)
        codex, why = (live, None) if live else (codex, why)
        codex_resets = live_resets or {**codex_resets, "why": "codex-refresh-failed"}
        if failed:
            notes.append(failed)
    if why:
        notes.append(why)
    data = {
        "at": now.isoformat(timespec="seconds"),
        "cli": {"claude": shutil.which("claude") is not None, "codex": shutil.which("codex") is not None},
        "claude": claude, "claude_5h": local["five_hour"], "fable": fable, "codex": codex,
        "resets": {"claude": claude_resets(config, now), "codex": codex_resets},
        "mem_free_pct": mem_free_pct(),
        "notes": notes,
    }
    print(line(data) if args.line else json.dumps(data, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
