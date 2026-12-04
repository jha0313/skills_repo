#!/usr/bin/env python3
"""inbox.py·route.py·usage.py와 틀 검사. 표준 라이브러리, 임시 폴더만 쓴다. 네트워크·유료 호출 없음."""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import contextlib
import io
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
INBOX = SKILL / "scripts" / "inbox.py"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SKILL / "scripts"))
import route  # noqa: E402
import usage  # noqa: E402
TODAY = "2026-01-18"
DONE = "RESULT: done\nSUMMARY: 끝냈다\nEVIDENCE: make test → 12 passed\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="chief-test-"))
        self.addCleanup(shutil.rmtree, self.home)
        user_home = self.home / "user-home"
        user_home.mkdir()
        # 모든 자식 프로세스가 개발자의 사용량 캐시·로그인·설정 환경을 물려받지 않는다.
        isolated = mock.patch.dict(os.environ, {"HOME": str(user_home), "PATH": os.defpath,
                                              "TMPDIR": tempfile.gettempdir()}, clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)

    def task(self, tid, result=None, project="acme-web", kind="run", **head):
        folder = self.home / "tasks" / tid
        folder.mkdir(parents=True)
        head = {"project": project, "kind": kind, "started": "2026-01-15 09:00", **head}
        lines = [f"{k}: {v}" for k, v in head.items()]
        (folder / "brief.md").write_text("# " + tid + "\n\n" + "\n".join(lines) + "\n\n## 사용자 의도\n", "utf-8")
        if isinstance(result, bytes):
            (folder / "result.md").write_bytes(result)
        elif result is not None:
            (folder / "result.md").write_text(result, "utf-8")
        return folder

    def focus(self, text):
        (self.home / "focus.md").write_text(text, "utf-8")

    def run_raw(self, home=None, *args):
        env = {**os.environ, "CHIEF_OF_STAFF_HOME": str(home or self.home)}
        return subprocess.run([sys.executable, "-I", str(INBOX), "--today", TODAY, *args],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)

    def board(self):
        proc = self.run_raw()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        return proc.stdout

    def section(self, title, out=None):
        out = out or self.board()
        m = re.search(rf"^== {re.escape(title)} \(\d+\)\n((?:  .*\n?)*)", out, re.M)
        return m[1] if m else ""

    def order(self, title="지금 볼 것"):
        return re.findall(r"^  (?:\d+\.|-) (\S+) ·", self.section(title), re.M)


class Scenario(Base):
    """가짜 프로젝트 2개, 작업 5개: 끝남, 결정 필요, 사람 필요, 막힘, 진행 중."""

    def setUp(self):
        super().setUp()
        self.focus('# 우선순위\n- acme-web: "결제가 먼저" (2026-01-05)\n- demo-api: "그다음" (2026-01-05)\n')
        self.task("pay-fix", DONE, kind="ship", closed="2026-01-16 머지됨")
        self.task("api-plan", "RESULT: needs-decision\nSUMMARY: 두 안\nDECISION: 캐시를 넣을까? 추천은 넣기\n",
                  project="demo-api", kind="scout")
        self.task("api-login", "RESULT: needs-human\nHUMAN: 인증 · 터미널에서 gh auth login\n", project="demo-api")
        self.task("web-build", "RESULT: blocked\nSUMMARY: 패키지 서버가 503\nEVIDENCE: npm ci 로그\n")
        self.task("web-copy", None, kind="ship")

    def test_groups(self):
        self.assertEqual(self.order("내 차례"), ["api-login", "api-plan", "web-build"])
        self.assertEqual(self.order("작업 중"), ["web-copy"])
        self.assertEqual(self.order("끝남"), ["pay-fix"])

    def test_people_before_blocked_even_with_lower_priority(self):
        self.assertEqual(self.order(), ["api-login", "api-plan", "web-build"])
        self.assertIn("나머지: 내 차례 0 · 읽을 것 0 · 작업 중 1 · 끝남 1", self.board())

    def test_reason_is_shown(self):
        out = self.board()
        self.assertIn("needs-human: 인증 · 터미널에서 gh auth login", out)
        self.assertIn("needs-decision: 캐시를 넣을까?", out)

    def test_deadline_sits_between_people_and_blocked(self):
        (self.home / "tasks/web-copy/brief.md").write_text(
            "project: acme-web\nkind: ship\nstarted: 2026-01-15\ndue: 2026-01-20\n", "utf-8")
        self.assertEqual(self.order(), ["api-login", "api-plan", "web-copy"])
        self.assertIn("나머지: 내 차례 1", self.board())

    def test_reads_only(self):
        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else b"") for p in self.home.rglob("*")}
        before = snapshot()
        self.board()
        self.assertEqual(before, snapshot())


class Sorting(Base):
    def test_overdue_first_among_non_people(self):
        self.task("late", DONE, due="2026-01-15")
        self.task("soon", DONE, due="2026-01-19")
        self.task("stuck", "RESULT: failed\nSUMMARY: 테스트 3개 실패\n")
        self.assertEqual(self.order(), ["late", "soon", "stuck"])
        out = self.board()
        self.assertIn("지남 3일", out)
        self.assertIn("D-1", out)

    def test_people_before_overdue(self):
        self.task("late", DONE, due="2026-01-01")
        self.task("ask", "RESULT: needs-decision\nDECISION: 어느 쪽?\n")
        self.assertEqual(self.order(), ["ask", "late"])

    def test_deadline_orders_people_items(self):
        self.task("a-person", "RESULT: needs-human\nHUMAN: 허용\n")
        self.task("z-person", "RESULT: needs-human\nHUMAN: 허용\n", due="2026-01-18")
        self.assertEqual(self.order(), ["z-person", "a-person"])
        self.assertIn("오늘", self.board())

    def test_far_deadline_does_not_jump_the_queue(self):
        self.task("far", DONE, due="2026-03-01")
        self.task("stuck", "RESULT: blocked\nSUMMARY: 막힘\n")
        self.assertEqual(self.order(), ["stuck", "far"])

    def test_focus_order_breaks_ties(self):
        self.focus("1. demo-api: 먼저\n2. acme-web: 다음\n")
        self.task("a-web", DONE)
        self.task("b-api", DONE, project="demo-api")
        self.task("c-none", DONE, project="other")
        self.assertEqual(self.order(), ["b-api", "a-web", "c-none"])

    def test_three_and_the_rest(self):
        for n in range(5):
            self.task(f"t{n}", DONE)
        self.assertEqual(len(self.order()), 3)
        self.assertIn("나머지: 내 차례 0 · 읽을 것 2 · 작업 중 0 · 끝남 0", self.board())

    def test_closed_task_with_past_due_is_not_urgent(self):
        self.task("old", DONE, due="2026-01-01", closed="2026-01-02 받아들임")
        self.assertEqual(self.order(), [])

    def test_working_task_shows_where_the_worker_is(self):
        self.task("seen", worker="herdr pay_fix, wT:t2")
        self.task("unknown")
        out = self.section("작업 중")
        self.assertIn("seen · acme-web/run · 시작 2026-01-15 09:00, 결과 없음, 작업자 herdr pay_fix, wT:t2\n", out)
        self.assertIn("unknown · acme-web/run · 시작 2026-01-15 09:00, 결과 없음\n", out)

    def test_quiet_working_task_is_not_in_top(self):
        self.task("working")
        self.assertEqual(self.section("지금 볼 것"), "  없음\n")
        self.assertEqual(self.order("작업 중"), ["working"])


class Managers(Base):
    def test_three_managed_tasks_fold_into_one_row(self):
        for n in range(3):
            self.task(f"autokliq-work-{n}", manager="pilot", project="autokliq")
        out = self.board()
        row = "autokliq · 매니저 pilot · 작업 중 3 · 사람 차례 0 · 끝남 0"
        self.assertEqual(out.count(row), 1)
        self.assertNotIn("autokliq-work-", out)

    def test_people_stay_visible_in_top_and_their_section(self):
        self.task("autokliq-work", manager="pilot", project="autokliq")
        for tid, result, head in (
                ("autokliq-decision", "RESULT: needs-decision\nDECISION: 머지할까?\n", {}),
                ("autokliq-human", "RESULT: needs-human\nHUMAN: 로그인\n", {}),
                ("autokliq-ask", None, {"ask": "어느 쪽?"})):
            self.task(tid, result, manager="pilot", project="autokliq", **head)
        out = self.board()
        self.assertEqual(set(self.order()), {"autokliq-decision", "autokliq-human", "autokliq-ask"})
        self.assertIn("작업 중 1 · 사람 차례 3 · 끝남 0", out)
        self.assertIn("머지할까?", self.section("내 차례", out))
        self.assertIn("로그인", self.section("내 차례", out))
        self.assertIn("어느 쪽?", self.section("내 차례", out))

    def test_unmanaged_board_is_byte_for_byte_unchanged(self):
        self.task("plain")
        expected = (f"상태 폴더: {self.home} · 오늘 {TODAY}\n"
                    "== 지금 볼 것 (0)\n  없음\n"
                    "나머지: 내 차례 0 · 읽을 것 0 · 작업 중 1 · 끝남 0\n"
                    "== 내 차례 (0)\n== 읽을 것 (0)\n== 작업 중 (1)\n"
                    "  - plain · acme-web/run · 시작 2026-01-15 09:00, 결과 없음\n== 끝남 (0)\n")
        self.assertEqual(self.board(), expected)
        folder = self.home / "tasks/plain"
        with (folder / "brief.md").open("a") as stream:
            stream.write("manager: body-is-not-a-header\n")
        self.assertEqual(self.board(), expected)

    def test_counts_include_pending_review_and_only_closed_is_done(self):
        self.task("work", manager="pilot")
        self.task("review", DONE, manager="pilot")
        self.task("closed", DONE, manager="pilot", closed="2026-01-17 받아들임")
        out = self.board()
        self.assertIn("작업 중 2 · 사람 차례 0 · 끝남 1", out)
        self.assertEqual(self.order("읽을 것"), [])
        self.assertEqual(self.order("끝남"), [])

    def test_manager_errors_are_never_hidden(self):
        for tid, result in (("failed", "RESULT: failed\nSUMMARY: 검사 실패\n"),
                            ("broken", "RESULT: 무엇\n"),
                            ("receipt", "RESULT: done\nSUMMARY: 완료\n")):
            self.task(tid, result, manager="pilot")
        out = self.board()
        self.assertIn("작업 중 0 · 사람 차례 3 · 끝남 0", out)
        self.assertEqual(set(self.order("내 차례")), {"failed", "broken", "receipt"})
        self.assertIn("근거 없음", out)

    def test_grouping_uses_both_project_and_manager_and_keeps_plain_tasks(self):
        self.task("one", manager="pilot")
        self.task("two", manager="other")
        self.task("three", manager="pilot", project="demo-api")
        self.task("plain", manager="")
        self.assertIn("== 프로젝트 매니저 (3)", self.board())
        self.assertEqual(self.order("작업 중"), ["plain"])

    def test_project_deadlines_and_warnings_stay_visible(self):
        self.focus("2026-01-19 acme-web: 공개 시연\n")
        self.task("work", manager="pilot", kind="잘못된 종류")
        out = self.board()
        self.assertIn("공개 시연 (열린 작업 1개)", out)
        self.assertIn("kind가 ship·run·scout가 아님", out)


class BrokenResults(Base):
    def assert_broken(self, result):
        self.task("bad", result)
        line = self.section("내 차례")
        self.assertIn("RESULT를 읽지 못함", line)
        self.assertNotIn("bad", self.section("읽을 것"))

    def test_empty(self):
        self.assert_broken("")

    def test_no_result_line(self):
        self.assert_broken("다 끝났습니다!\n")

    def test_unknown_value(self):
        self.assert_broken("RESULT: 완료\nEVIDENCE: 봄\n")

    def test_unfilled_template_is_not_done(self):
        worker = (SKILL / "references/worker.md").read_text("utf-8")
        block = re.search(r"```\n(RESULT:.*?)```", worker, re.S)[1]
        self.assert_broken(block)

    def test_two_different_results(self):
        self.assert_broken("RESULT: failed\nSUMMARY: x\n\nRESULT: done\nEVIDENCE: y\n")

    def test_binary(self):
        self.assert_broken(b"\xff\xfe\x00\x01RESULT\x00")

    def test_result_is_a_folder(self):
        folder = self.task("bad")
        (folder / "result.md").mkdir()
        self.assertIn("RESULT를 읽지 못함", self.section("내 차례"))

    def test_commented_result_is_ignored(self):
        self.assert_broken("<!-- RESULT: done -->\nSUMMARY: 아직\n")

    def test_done_without_evidence_is_not_done(self):
        self.task("bad", "RESULT: done\nSUMMARY: 다 됐다\nEVIDENCE:\nFILES: a.py\n")
        self.assertIn("EVIDENCE가 비어 있음", self.section("내 차례"))

    def test_crlf_bom_fence_and_multiline_evidence_are_fine(self):
        self.task("ok", "\ufeffRESULT: Done\r\nSUMMARY: 됨\r\nEVIDENCE:\r\n```\r\n- make test → 종료 코드 0\r\n```\r\n".encode())
        self.assertEqual(self.order("읽을 것"), ["ok"])


class Verification(Base):
    def test_receipts_before_cutoff_keep_previous_checked_and_closed_states(self):
        (self.home / "receipts-from").write_text("2026-01-18\n", "utf-8")
        result = "RESULT: done\nSUMMARY: 예전 작업\nEVIDENCE: 로그 확인\n"
        mark = hashlib.sha256(result.encode()).hexdigest()[:8]
        for tid, head in (("checked", {"checked": f"{mark} 로그 확인"}),
                          ("closed", {"checked": f"{mark} 로그 확인", "closed": "2026-01-17 받아들임"}),
                          ("unchecked", {})):
            self.task(tid, result, started="2026-01-17 23:59", **head)
        self.task("empty", "RESULT: done\nEVIDENCE:\n", started="2026-01-17")
        self.assertNotIn("근거 없음", self.board())
        self.assertIn("checked · acme-web/run · 확인됨: 예전 작업", self.section("읽을 것"))
        self.assertIn("확인 전(작업자의 말)", self.section("읽을 것"))
        self.assertEqual(self.order("끝남"), ["closed"])
        self.assertNotIn("확인 기록 없음", self.section("끝남"))
        self.assertIn("EVIDENCE가 비어 있음", self.section("내 차례"))

    def test_receipts_on_after_cutoff_or_unknown_started_are_checked(self):
        (self.home / "receipts-from").write_text("2026-01-18\n", "utf-8")
        result = "RESULT: done\nEVIDENCE: 통과했다\n"
        mark = hashlib.sha256(result.encode()).hexdigest()[:8]
        for n, started in enumerate(("2026-01-18", "2026-01-19 09:00", "", "모름", "2026-02-30")):
            self.task(f"new-{n}", result, started=started, checked=f"{mark} 로그 확인")
        self.assertEqual(len(self.order("내 차례")), 5)
        self.assertEqual(self.order("읽을 것"), [])
        self.assertEqual(self.section("내 차례").count("근거 없음"), 5)

    def test_receipts_without_cutoff_or_with_invalid_cutoff_apply_to_old_tasks(self):
        result = "RESULT: done\nEVIDENCE: 통과했다\n"
        self.task("old", result, started="2000-01-01")
        self.assertIn("근거 없음", self.section("내 차례"))
        for invalid in ("", "모름", "2026-02-30", "20260118"):
            (self.home / "receipts-from").write_text(invalid, "utf-8")
            self.assertIn("근거 없음", self.section("내 차례"))

    def test_receipt_requires_a_command_arrow_and_numeric_result(self):
        for n, evidence in enumerate(("make test → 종료 코드 0", "make test → exit code: 0",
                                      "make test → 12 passed", "make test → 통과 12개",
                                      "make test → 종료 코드 1")):
            self.task(f"receipt-{n}", f"RESULT: done\nEVIDENCE: {evidence}\n")
        self.assertEqual(len(self.order("읽을 것")), 5)
        self.assertNotIn("근거 없음", self.board())

    def test_claims_and_receipts_outside_evidence_do_not_count(self):
        for n, evidence in enumerate(("통과했다", "make test 통과했다", "12 passed", "make test → 통과했다",
                                      "make test → 종료 코드 없음", "make test → 12 passed일 것",
                                      "→ 종료 코드 0", "<!-- make test → 종료 코드 0 -->",
                                      "  → 종료 코드 0", "`` → 종료 코드 0")):
            self.task(f"claim-{n}", f"RESULT: done\nSUMMARY: make test → 종료 코드 0\nEVIDENCE: {evidence}\n")
        self.assertEqual(len(self.order("내 차례")), 10)
        self.assertNotIn("확인됨", self.board())
        self.assertIn("근거 없음", self.board())

    def test_missing_receipt_needs_fresh_direct_check_with_its_own_receipt(self):
        result = "RESULT: done\nSUMMARY: 끝냈다\nEVIDENCE: 통과했다\n"
        mark = hashlib.sha256(result.encode()).hexdigest()[:8]
        for n, checked in enumerate((mark, f"{mark} 로그 확인", f"{mark} 직접 확인: 통과했다",
                                      "00000000 직접 확인: make test → 종료 코드 0")):
            self.task(f"bad-{n}", result, checked=checked)
        self.task("verified", result, checked=f"{mark} 직접 확인: make test → 종료 코드 0")
        self.assertEqual(self.order("읽을 것"), ["verified"])
        self.assertEqual(len(self.order("내 차례")), 4)
        self.assertIn("확인됨: 끝냈다", self.section("읽을 것"))

    def test_closed_or_asked_done_keeps_the_missing_receipt_flag(self):
        result = "RESULT: done\nEVIDENCE: 통과했다\n"
        mark = hashlib.sha256(result.encode()).hexdigest()[:8]
        self.task("closed", result, checked=f"{mark} 로그 확인", closed="2026-01-17 받아들임")
        self.task("asked", result, checked=f"{mark} 로그 확인", ask="머지할까?")
        self.assertIn("근거 없음", self.section("끝남"))
        self.assertIn("근거 없음", self.section("내 차례"))

    def test_unchecked_done_is_labelled_as_claim(self):
        self.task("t", DONE)
        mark = hashlib.sha256(DONE.encode()).hexdigest()[:8]
        self.assertIn(f"확인 전(작업자의 말), 지문 {mark}", self.section("읽을 것"))

    def test_checked(self):
        mark = hashlib.sha256(DONE.encode()).hexdigest()[:8]
        self.task("t", DONE, checked=f"{mark} 로그 확인")
        self.assertIn("확인됨: 끝냈다", self.section("읽을 것"))

    def test_result_changed_after_check(self):
        self.task("t", DONE, checked="00000000 로그 확인")
        self.assertIn("확인 뒤 결과가 바뀜", self.section("읽을 것"))

    def test_closed_without_check_is_flagged(self):
        self.task("t", DONE, closed="2026-01-17 받아들임")
        self.assertIn("확인 기록 없음", self.section("끝남"))

    def test_cancelled_needs_no_check(self):
        self.task("t", None, closed="2026-01-17 취소")
        self.assertNotIn("확인 기록 없음", self.section("끝남"))

    def test_ask_is_the_persons_turn(self):
        self.task("t", DONE, kind="ship", ask="머지할까? https://github.com/example/acme-web/pull/12")
        self.assertIn("답을 기다림: 머지할까? https://github.com/example/acme-web/pull/12", self.section("내 차례"))
        self.assertEqual(self.order("읽을 것"), [])

    def test_previous_round_result_is_ignored(self):
        folder = self.task("t")
        (folder / "result-1.md").write_text("RESULT: needs-decision\nDECISION: 옛 질문\n", "utf-8")
        self.assertEqual(self.order("작업 중"), ["t"])
        self.assertNotIn("옛 질문", self.board())


class Lessons(Base):
    def test_missing_file_is_quiet(self):
        self.assertNotIn("배운 것", self.board())

    def test_twenty_entries_are_quiet_and_twenty_one_warns(self):
        path = self.home / "lessons.md"
        template = (SKILL / "assets/lessons.md").read_text("utf-8")
        entries = [f"- 추측하지 말고 로그를 본다 ({n}, 2026-01-18)" for n in range(21)]
        path.write_text(template + "\n" + "\n".join(entries[:20]) + "\n", "utf-8")
        self.assertNotIn("배운 것", self.board())
        path.write_text(template + "\n# 추가\n\n" + "\n\n".join(entries) + "\n", "utf-8")
        self.assertEqual(self.section("경고").count("배운 것 21줄 — 합치세요"), 1)


class Folders(Base):
    def test_empty_home(self):
        out = self.board()
        self.assertIn("== 지금 볼 것 (0)\n  없음", out)
        self.assertIn("나머지: 내 차례 0 · 읽을 것 0 · 작업 중 0 · 끝남 0", out)
        self.assertNotIn("경고", out)

    def test_missing_home_is_an_error_not_an_empty_board(self):
        proc = self.run_raw(self.home / "nope")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("상태 폴더가 없음", proc.stderr)

    def test_home_option_wins(self):
        self.task("t", DONE)
        proc = self.run_raw(self.home / "nope", "--home", str(self.home))
        self.assertIn("t · acme-web/run", proc.stdout)

    def test_stray_files_are_skipped(self):
        self.task("t", DONE)
        (self.home / "tasks/.DS_Store").write_bytes(b"\0")
        (self.home / "tasks/note.md").write_text("RESULT: failed", "utf-8")
        (self.home / "tasks/.trash").mkdir()
        self.assertEqual(self.order(), ["t"])

    def test_task_without_brief(self):
        (self.home / "tasks/orphan").mkdir(parents=True)
        self.assertIn("brief.md가 없음", self.section("내 차례"))

    def test_unknown_kind_and_bad_due_warn(self):
        self.task("t", DONE, kind="deploy", due="2026-13-40")
        warn = self.section("경고")
        self.assertIn("kind가 ship·run·scout가 아님", warn)
        self.assertIn("due를 읽지 못함", warn)

    def test_fields_after_first_heading_are_not_state(self):
        folder = self.task("t")
        brief = folder / "brief.md"
        brief.write_text(brief.read_text("utf-8") + "closed: 2026-01-01 본문 예시\nask: 예시\n", "utf-8")
        self.assertEqual(self.order("작업 중"), ["t"])

    def test_control_characters_are_removed(self):
        self.task("t", "RESULT: failed\nSUMMARY: \x1b[31m빨강\x1b[0m\x07 끝\n")
        out = self.board()
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x07", out)

    def test_done_list_is_cut(self):
        for n in range(13):
            self.task(f"t{n:02}", None, closed="2026-01-10 끝")
        self.assertIn("외 3개", self.section("끝남"))


class UnmovedResult(Base):
    def test_result_left_in_the_out_folder_is_shown(self):
        """astra 리뷰: Codex 작업자의 결과를 옮기기 전에 세션이 끊기면 보고판이 '작업 중'으로만 보이던 일."""
        folder = self.task("cx-task", kind="scout")
        (folder / "out").mkdir()
        self.assertIn("cx-task", self.section("작업 중"))
        (folder / "out" / "result.md").write_text("RESULT: needs-decision\nDECISION: a 또는 b\n", "utf-8")
        out = self.board()
        self.assertIn("out/result.md가 있음", out)
        self.assertNotIn("cx-task", self.section("작업 중", out))
        (folder / "result.md").write_text("RESULT: needs-decision\nSUMMARY: s\nDECISION: a 또는 b\n", "utf-8")
        self.assertIn("needs-decision: a 또는 b", self.board())   # 옮긴 뒤에는 그 결과대로


class Focus(Base):
    def test_project_deadline_without_task(self):
        self.focus("- 2026-01-20 acme-web: 결제 화면 공개\n- 2026-03-20 demo-api: 먼 일\n")
        self.assertIn("마감 · acme-web · D-2 · 결제 화면 공개 (맡긴 작업 없음)", self.section("지금 볼 것"))
        self.assertNotIn("먼 일", self.board())

    def test_project_deadline_is_kept_next_to_task_with_same_due(self):
        """날짜만 같다고 작업이 그 마감을 맡은 것은 아니다. 마감 이름은 사라지지 않는다."""
        self.focus("- 2026-01-20 acme-web: 고객 검토\n- 2026-01-20 acme-web: 운영 전환\n")
        self.task("pay", DONE, due="2026-01-20")
        self.assertIn("pay", self.order())
        for name in ("고객 검토", "운영 전환"):
            self.assertIn(f"{name} (열린 작업 1개)", self.section("마감"))

    def test_overdue_project_deadline(self):
        self.focus("- 2026-01-10 acme-web: 공개\n")
        self.task("t", DONE)
        self.assertIn("지남 8일 · 공개 (열린 작업 1개)", self.section("지금 볼 것"))

    def test_identical_deadlines_are_counted_one_by_one(self):
        self.focus("- 2026-01-20 acme-web: 공개\n" * 4)
        self.assertIn("끝남 0", self.board())
        self.assertIn("마감 1", re.search(r"^나머지: .*$", self.board(), re.M)[0])

    def test_unreadable_lines_warn(self):
        self.focus("- 이번 주는 결제 먼저\n- 2026-99-01 acme-web: 날짜 오류\n- 2026-01-20\n")
        warn = self.section("경고")
        for number in (1, 2, 3):
            self.assertIn(f"focus.md {number}번째 줄", warn)

    def test_priority_line(self):
        self.focus('- acme-web: "먼저"\n- demo-api\n')
        self.assertIn("우선순위: acme-web > demo-api", self.board())


class Package(Base):
    def test_templates_are_inert(self):
        for name in ("focus.md", "decisions.md", "projects.md"):
            shutil.copy(SKILL / "assets" / name, self.home / name)
        out = self.board()
        self.assertNotIn("경고", out)
        self.assertNotIn("우선순위:", out)
        folder = self.home / "tasks/new"
        folder.mkdir(parents=True)
        shutil.copy(SKILL / "assets/brief.md", folder / "brief.md")
        self.assertIn("시작 전", self.section("작업 중"))

    def test_frontmatter_and_length(self):
        text = (SKILL / "SKILL.md").read_text("utf-8")
        self.assertLessEqual(len(text.splitlines()), 100)
        self.assertEqual(re.search(r"^name: (.+)$", text, re.M)[1], SKILL.name)
        desc = re.search(r"^description: >-\n((?:  .*\n)+)", text, re.M)[1]
        self.assertLessEqual(len(" ".join(desc.split())), 350)
        for field in re.findall(r"^([a-z-]+):", text.split("---")[1], re.M):
            self.assertIn(field, ("name", "description", "license", "compatibility", "metadata"))

    def test_trigger_needs_several_projects(self):
        desc = (SKILL / "SKILL.md").read_text("utf-8").split("---")[1]
        for single in ('"상태 어때?"', '"이거 맡아 줘"', '"이번 주는 이게 먼저야"'):
            self.assertNotIn(single, desc)
        self.assertIn("여러 프로젝트를 두고", desc)
        self.assertIn("쓰지 않는다", desc)

    def test_trigger_has_manager_only_words(self):
        """'너는 관리만 해'와 워커 세션 요청에 켜지지 않던 일(2026-11-25)."""
        desc = (SKILL / "SKILL.md").read_text("utf-8").split("---")[1]
        for phrase in ('"너는 관리만 해"', '"워커 세션에서 해"', '"워커 세션 만들어서 맡겨"', '"비서실장"', '"chief of staff"'):
            self.assertIn(phrase, desc)

    def test_one_approval_has_one_executor(self):
        """작업자 한 명만 승인을 실행한다. 문서마다 다르게 말하면 같은 행동이 두 번 나가거나 아무도 하지 않는다."""
        step6 = (SKILL / "SKILL.md").read_text("utf-8").split("### 6.")[1].split("### 7.")[0]
        self.assertIn("**그 작업의 작업자 한 명만, 한 번만** 실행한다. 비서실장은 하지 않는다", step6)
        self.assertRegex(step6, "push와 PR.*작업자")
        for doc in ("SKILL.md", "references/worker.md", "references/dispatch.md", "assets/brief.md", "assets/projects.md"):
            self.assertIn("승인받은 행동", (SKILL / doc).read_text("utf-8"), doc)
        self.assertIn("실패했으면 이어 시키지 않고 다시 묻는다", (SKILL / "references/dispatch.md").read_text("utf-8"))

    def test_no_doc_says_the_chief_executes(self):
        for path in SKILL.rglob("*.md"):
            text = path.read_text("utf-8")
            for old in ("비서실장이 실행", "비서실장만, 한 번만", "작업자에게 넘기지 않는다", "방금 승인한 명령", "그 명령을 쓰지 않는다"):
                self.assertNotIn(old, text, f"{path.name}: {old}")

    def test_worker_runs_only_the_written_approval(self):
        worker = (SKILL / "references/worker.md").read_text("utf-8")
        rule = worker.split("## 승인받은 행동")[1].split("## ")[0]
        for need in ("적힌 대상에만, 한 번만", "밖의 결과부터", "다시 본다", "다시 하지 않고 `failed`", "넓히지 않는다"):
            self.assertIn(need, rule)

    def test_chief_only_manages(self):
        """승인받은 삭제와 디스크 훑기를 본 세션이 직접 하던 일(2026-11-25)."""
        text = (SKILL / "SKILL.md").read_text("utf-8")
        self.assertRegex(text, r"\*\*관리만 한다\*\*.*승인한 것도 작업자가 한다")
        self.assertIn("턴을 끝내기 전에 셋을 본다", text)
        self.assertIn("모두 작업자가 했나?", text)
        self.assertEqual(len(re.findall(r"^- .*\?$", text.split("턴을 끝내기 전에")[1], re.M)), 3)

    def test_visible_worker_comes_first_with_permissions_on(self):
        launch = (SKILL / "references/dispatch.md").read_text("utf-8").split("## 띄우는 방법")[1].split("## ")[0]
        self.assertLess(launch.index("HERDR_ENV=1"), launch.index("subagent"))
        self.assertIn("--permission-mode auto", launch)
        self.assertNotRegex(launch, "bypassPermissions|dangerously-skip")

    def test_late_push_approval_goes_to_the_same_ship_worker(self):
        """커밋에서 멈춘 뒤 push를 승인받아도 실행자는 SKILL.md 6단계와 같다."""
        resume = (SKILL / "references/dispatch.md").read_text("utf-8").split("## 이어 시키기")[1].split("## ")[0]
        self.assertRegex(resume, "push와 PR.*비서실장은 하지 않고.*지시.*ship 작업자")

    def test_interrupted_approval_looks_outside_first(self):
        for doc in ("SKILL.md", "assets/decisions.md"):
            self.assertIn("실행 시작", (SKILL / doc).read_text("utf-8"), doc)
        skill = (SKILL / "SKILL.md").read_text("utf-8")
        self.assertRegex(skill, "그 작업자가 아직 도는지 보고, 돌면 기다린다.*밖의 결과부터")

    def test_masking_wins_over_verbatim(self):
        """'원문 그대로'라고 적은 문서에는 가림 규칙이 함께 있다."""
        for doc in ("SKILL.md", "references/dispatch.md", "assets/brief.md", "assets/decisions.md"):
            self.assertIn("[가림]", (SKILL / doc).read_text("utf-8"), doc)

    def test_links_exist(self):
        for doc in [SKILL / "SKILL.md", *SKILL.glob("references/*.md")]:
            for link in re.findall(r"\]\(([^)#\s]+)", doc.read_text("utf-8")):
                if not link.startswith("http"):
                    self.assertTrue((doc.parent / link).exists(), f"{doc.name}: {link}")

    def test_no_personal_paths(self):
        for path in SKILL.rglob("*"):
            if path.suffix in (".md", ".py"):
                text = path.read_text("utf-8")
                self.assertIsNone(re.search(r"/(Users|home)/[a-z]|[\w.]+@[\w-]+\.\w+", text), path.name)

    def test_first_screen_says_rules_are_not_enforced(self):
        self.assertIn("기계 강제가 없다", "\n".join((SKILL / "SKILL.md").read_text("utf-8").splitlines()[:22]))


def pool(used, reset_h=None, window_h=168, **more):
    return {"used": used, "reset_h": reset_h, "window_h": window_h, **more}


class Pace(unittest.TestCase):
    """한도 하나의 상태. 경계마다 하나씩."""

    def state(self, *args, **kw):
        return route.pace(route.clean(pool(*args, **kw), "x"))[0]

    def test_nothing_used_is_spare(self):
        self.assertEqual(self.state(0, 100), "spare")

    def test_95_percent_is_tight_whatever_the_pace(self):
        self.assertEqual(self.state(95, 100), "tight")
        self.assertEqual(self.state(85, 30), "tight")
        self.assertEqual(self.state(84, 10), "ok")

    def test_97_percent_counts_as_reached(self):
        self.assertEqual(self.state(96.9, 100), "tight")
        self.assertEqual(self.state(97, 100), "out")
        self.assertEqual(self.state(100, 2), "out")

    def test_fast_pace_is_tight_long_before_85(self):
        state, why = route.pace(route.clean(pool(40, 140), "x"))  # 28시간에 40% → 초기화 때 240%
        self.assertEqual(state, "tight")
        self.assertIn("42시간 뒤 닿는다", why)

    def test_slow_pace_is_spare(self):
        self.assertEqual(self.state(20, 60), "spare")   # 108시간에 20% → 초기화 때 31%
        self.assertEqual(self.state(45, 84), "ok")      # 초기화 때 90%
        self.assertEqual(self.state(50, 84), "tight")   # 초기화 때 딱 100%

    def test_just_before_reset_the_rest_is_free(self):
        self.assertEqual(self.state(90, 6), "spare")
        self.assertEqual(self.state(90, 6.5), "tight")
        self.assertEqual(self.state(98, 1), "out")

    def test_new_window_does_not_inflate_the_pace(self):
        """창이 열리고 1시간에 5%를 썼다고 840%로 늘려 잡지 않는다."""
        self.assertEqual(self.state(5, 167), "ok")
        self.assertEqual(self.state(5, 168), "ok")

    def test_unknown_values(self):
        for bad in (None, {}, {"used": None, "reset_h": 5}):
            self.assertEqual(route.pace(route.clean(bad, "x"))[0], "unknown")
        self.assertEqual(self.state(50), "ok")       # 초기화 시각을 모르면 쓴 양만 본다
        self.assertEqual(self.state(90), "tight")

    def test_impossible_reset_times_are_not_used(self):
        """astra 리뷰: 지난 초기화 시각과 창보다 긴 시각을 그대로 믿던 일."""
        for used in (30, 97, 100):
            self.assertEqual(self.state(used, -1), "unknown", used)   # 창이 이미 새로 열렸다
            self.assertEqual(self.state(used, 0), "unknown", used)
        self.assertEqual(self.state(5, 400), "ok")      # 창보다 긴 시각은 모르는 것으로
        self.assertEqual(self.state(90, 400), "tight")
        state, why = route.pace(route.clean(pool(99, 400), "x"))
        self.assertEqual(state, "out")
        self.assertNotIn("400", why)

    def test_old_reading_is_unknown_unless_already_reached(self):
        self.assertEqual(self.state(10, 100, age_h=24), "spare")
        self.assertEqual(self.state(10, 100, age_h=25), "unknown")
        self.assertEqual(self.state(99, 100, age_h=48), "out")   # 창 안에서 사용량은 줄지 않는다

    def test_wrong_shapes_are_named(self):
        for bad, where in (([85], "x이(가) 객체"), ({"used": "85"}, "x.used"), ({"used": True}, "x.used"),
                           ({"used": 101}, "x.used"), ({"used": -1}, "x.used"), ({"used": 5, "reset_h": "soon"}, "x.reset_h"),
                           ({"used": 5, "window_h": 0}, "x.window_h"), ({"used": 5, "age_h": -2}, "x.age_h"),
                           ({"used": float("nan")}, "x.used")):
            with self.assertRaises(route.BadUsage, msg=str(bad)) as caught:
                route.clean(bad, "x")
            self.assertIn(where, str(caught.exception))


OK, SPARE, TIGHT, OUT = pool(45, 84), pool(20, 60), pool(40, 140), pool(99, 100)


class PaceAge(unittest.TestCase):
    """astra 리뷰 2차: 값의 나이와 창 길이."""

    def state(self, *args, **kw):
        return route.pace(route.clean(pool(*args, **kw), "x"))[0]

    def test_window_longer_than_a_week_is_bad_input(self):
        with self.assertRaises(route.BadUsage):
            route.clean(pool(99, 400, window_h=500), "x")
        self.assertEqual(route.clean(pool(99, 100, window_h=route.MAX_WINDOW_H), "x")["left"], 100.0)

    def test_old_out_is_kept_only_when_the_window_is_known_to_be_the_same(self):
        self.assertEqual(self.state(99, 100, age_h=48), "out")       # 초기화가 아직 앞에 있다. 같은 창이다
        self.assertEqual(self.state(99, None, age_h=336), "unknown")  # 시각을 모른다. 창이 바뀌었을 수 있다
        self.assertEqual(self.state(99, None, age_h=2), "out")
        self.assertEqual(self.state(99, -1, age_h=48), "unknown")
        self.assertEqual(self.state(99, 80, age_h=336), "unknown")   # 본 때와 초기화 사이가 창보다 길다. 다른 창이다

    def test_speed_is_measured_up_to_when_the_value_was_seen(self):
        self.assertEqual(self.state(25, 132), "tight")               # 36시간에 25%
        self.assertEqual(self.state(25, 108, age_h=24), "tight")     # 같은 값을 24시간 뒤에 봐도 느려진 것이 아니다
        self.assertEqual(self.state(25, 108), "ok")                  # 방금 읽은 25%·60시간은 보통


class Route(unittest.TestCase):
    def go(self, kind="ship", level="mid", **kw):
        usage_ = {"claude": OK, "codex": OK, "swap_used_bytes": 0}
        usage_.update({k: kw.pop(k) for k in ("claude", "fable", "codex", "cli", "mem_free_pct") if k in kw})
        return route.decide(kind, level, usage_, **kw)

    def pick(self, *args, **kw):
        r = self.go(*args, **kw)
        return (r["provider"], r["model"], r["effort"])

    def test_unknown_usage_uses_light_candidates(self):
        for level in route.LEVELS:
            for kind in route.KINDS:
                r = route.decide(kind, level, {})
                self.assertEqual((r["provider"], r["model"], r["effort"]), ("claude", "sonnet", "medium"))

    def test_base_table_matches_the_doc(self):
        doc = (SKILL / "references/routing.md").read_text("utf-8").split("## 기본 표")[1].split("## ")[0]
        for level in route.LEVELS:
            cells = [c.strip() for c in re.search(rf"^\| `{level}` \|(.*)\|$", doc, re.M)[1].split("|")]
            want = [" / ".join(" ".join(route.BASE[level][p][k]) for k in route.KINDS) for p in ("claude", "codex")]
            self.assertEqual(cells, want, level)

    def test_tight_claude_can_send_hard_work_to_codex(self):
        for level in route.LEVELS:
            self.assertEqual(self.pick("ship", level, claude=TIGHT, codex=SPARE)[0], "codex")

    def test_spare_codex_takes_all_levels(self):
        for level in route.LEVELS:
            self.assertEqual(self.pick("ship", level, claude=OK, codex=SPARE)[0], "codex")
        self.assertEqual(self.pick("ship", "mid", claude=OK, codex=OK)[0], "claude")

    def test_spare_usage_keeps_level_effort(self):
        self.assertEqual(self.pick("run", "mid", claude=SPARE, codex=SPARE), ("claude", "opus", "medium"))
        self.assertEqual(self.pick("scout", "low", claude=SPARE, codex=SPARE), ("claude", "sonnet", "medium"))
        self.assertEqual(self.pick("ship", "mid", claude=SPARE, fable=SPARE), ("claude", "opus", "high"))
        self.assertEqual(self.pick("ship", "high", claude=SPARE, fable=SPARE), ("claude", "fable", "high"))

    def test_both_tight_still_compare_headroom(self):
        self.assertEqual(self.pick("ship", "mid", claude=TIGHT, codex=TIGHT), ("claude", "opus", "high"))
        self.assertEqual(self.pick("ship", "mid", claude=pool(85, 12), codex=pool(86, 12)), ("claude", "opus", "high"))
        self.assertEqual(self.pick("ship", "mid", claude=TIGHT, without=["codex"]), ("claude", "opus", "high"))

    def test_fable_only_when_known_spare(self):
        for fable in (None, OK, TIGHT, OUT):
            self.assertEqual(self.pick("scout", "high", claude=OK, fable=fable), ("claude", "opus", "high"))
        self.assertEqual(self.pick("scout", "high", claude=OK, fable=SPARE), ("claude", "fable", "high"))

    def test_reached_claude_goes_to_codex(self):
        for level in route.LEVELS:
            effort = "medium" if level == "low" else "high"
            self.assertEqual(self.pick("ship", level, claude=OUT, codex=OK), ("codex", None, effort), level)

    def test_one_provider_missing(self):
        self.assertEqual(self.pick("ship", "mid", claude=TIGHT, without=["codex"])[0], "claude")
        self.assertEqual(self.pick("ship", "high", without=["claude"])[0], "codex")
        self.assertEqual(self.pick("ship", "mid", cli={"claude": True, "codex": False}, claude=OK, codex=SPARE)[0], "claude")

    def test_missing_claude_cli_does_not_block_subagents(self):
        """astra 리뷰: CLI가 PATH에 없다고 호스트의 subagent 길까지 막던 일."""
        self.assertEqual(self.pick("ship", "high", cli={"claude": False, "codex": False}), ("claude", "opus", "high"))
        with self.assertRaises(route.BadUsage):
            self.go(cli=[1])

    def test_nothing_left_launches_nothing(self):
        for kw in (dict(claude=OUT, codex=OUT), dict(claude=OUT, without=["codex"]), dict(without=["claude", "codex"])):
            r = self.go("ship", "mid", mem_free_pct=60, **kw)
            self.assertIsNone(r["provider"], kw)
            self.assertIs(r["spawn"], False, kw)   # astra 리뷰: 보낼 곳이 없는데 띄워도 된다고 하던 일
            self.assertIn("기다리거나 사용자에게 묻는다", " ".join(r["why"]))

    def test_spawn_follows_memory(self):
        self.assertIs(self.go(mem_free_pct=29.9)["spawn"], False)
        self.assertIs(self.go(mem_free_pct=30)["spawn"], True)
        self.assertIs(self.go()["spawn"], False)
        for bad in ("60", True, 120):
            with self.assertRaises(route.BadUsage):
                self.go(mem_free_pct=bad)

    def test_swap_threshold_blocks_launch_and_reset(self):
        fixed = {"mem_free_pct": 60, "mem_top": ["Aside", "claude CLI", "Chrome"], "claude": OK, "fable": OUT}
        threshold = 4 * 1024**3
        for swap, want in ((threshold - 1, True), (threshold, False), (None, False)):
            with self.subTest(swap=swap):
                result = route.decide("ship", "high", {**fixed, "swap_used_bytes": swap}, urgent=True)
                self.assertIs(result["spawn"], want)
                self.assertEqual(result["reset"], "fable" if want else None)
                if not want:
                    for name in fixed["mem_top"]:
                        self.assertIn(name, result["spawn_why"])

    def test_unknown_memory_signals_block_launch(self):
        for data in ({"mem_free_pct": 60}, {"swap_used_bytes": 0}, {}):
            with self.subTest(data=data):
                result = route.decide("run", "low", data)
                self.assertIs(result["spawn"], False)
                self.assertIn("모름", result["spawn_why"])
        for invalid in (True, -1, "4294967296"):
            with self.subTest(invalid=invalid), self.assertRaises(route.BadUsage):
                route.decide("run", "low", {"mem_free_pct": 60, "swap_used_bytes": invalid})

    def test_other_eyes_means_codex(self):
        r = self.go("scout", "high", other_eyes=True, claude=SPARE, codex=TIGHT)
        self.assertEqual((r["provider"], r["role"]), ("codex", "review"))

    def test_other_eyes_without_codex_waits_for_the_user(self):
        """astra 리뷰: 다른 눈이 없는데 Claude로 띄우라고 하고 리셋권까지 묻던 일."""
        for more in ({"codex": OUT}, {"cli": {"codex": False}}, {"without": ["codex"]}):
            r = self.go("scout", "high", other_eyes=True, urgent=True, fable=OUT, mem_free_pct=60, **more)
            self.assertEqual((r["provider"], r["spawn"], r["reset"]), (None, False, None), more)
            self.assertIn("독립 리뷰가 아니다", " ".join(r["why"]))
            self.assertIn("사용자에게 묻고", " ".join(r["why"]))

    def test_memory_block_does_not_ask_for_a_reset(self):
        """astra 리뷰: 메모리가 모자라 못 띄우는데 리셋권을 묻던 일."""
        r = self.go("ship", "high", urgent=True, claude=OK, fable=OUT, mem_free_pct=18)
        self.assertEqual((r["spawn"], r["reset"]), (False, None))
        self.assertEqual(self.go("ship", "high", urgent=True, claude=OK, fable=OUT, mem_free_pct=60)["reset"], "fable")
        self.assertIsNone(self.go("ship", "high", urgent=True, claude=OK, fable=OUT)["reset"])

    def test_cli_field_is_checked_before_use(self):
        """astra 리뷰: cli가 목록이거나 글자여도 Codex로 띄우라고 하던 일. 큰 정수에 traceback이 나던 일."""
        for bad in ({"cli": []}, {"cli": {"codex": "false"}}, {"cli": {"claude": 1}}, {"codex": pool(5, 5, window_h=10 ** 400)},
                    {"claude": pool(5, 10 ** 400)}, {"mem_free_pct": 10 ** 400}):
            with self.assertRaises(route.BadUsage, msg=str(bad)[:40]):
                self.go("scout", "mid", other_eyes=True, **bad)

    def test_explicit_null_is_not_the_same_as_missing(self):
        """astra 리뷰: cli.codex가 null인데 Codex로 띄우라고 하던 일."""
        for bad in ({"codex": None}, {"claude": None}):
            with self.assertRaises(route.BadUsage):
                route.decide("scout", "mid", {"cli": bad}, other_eyes=True)
        with self.assertRaises(route.BadUsage):
            route.decide("scout", "mid", {"cli": None}, other_eyes=True)
        self.assertEqual(route.decide("scout", "mid", {"cli": {}}, other_eyes=True)["provider"], "codex")

    def test_low_memory_never_asks_for_a_reset(self):
        """astra 리뷰: 보낼 곳도 없고 메모리도 모자란데 리셋권을 묻던 일."""
        r = self.go("ship", "high", urgent=True, claude=pool(99, 80), without=["codex"], mem_free_pct=18)
        self.assertEqual((r["provider"], r["spawn"], r["reset"]), (None, False, None))
        self.assertEqual(self.go("ship", "high", urgent=True, claude=pool(99, 80), without=["codex"], mem_free_pct=60)["reset"], "weekly")

    def test_time_since_the_snapshot_counts(self):
        """astra 리뷰: 30분 전에 읽은 '15분 뒤 초기화'를 지금도 닿음으로 보던 일."""
        r = route.decide("ship", "mid", {"codex": pool(99, 0.25), "claude": pool(99, 100)}, elapsed_h=0.5)
        self.assertEqual((r["state"]["codex"], r["state"]["claude"]), ("unknown", "out"))
        self.assertEqual(route.clean(pool(10, 100, age_h=2), "x", 0.5), {"used": 10.0, "left": 99.5, "window": 168.0, "age": 2.5})

    def test_another_claude_model_when_the_user_accepts_one(self):
        """astra 리뷰: 다른 Claude 모델로 보자고 했는데 만든 모델을 다시 고르던 일."""
        pick = lambda **kw: self.pick("scout", "high", **kw)  # noqa: E731
        self.assertEqual(pick(not_model="fable"), ("claude", "opus", "high"))
        self.assertEqual(pick(not_model="opus"), ("claude", "fable", "high"))
        self.assertEqual(pick(not_model="opus", fable=OUT), ("claude", "sonnet", "high"))    # fable이 닿아 opus로 내려온 뒤
        self.assertEqual(self.pick("scout", "low", not_model="sonnet"), ("claude", "opus", "high"))
        self.assertIn("fable이 만든 것을 보는 일", " ".join(self.go("scout", "high", fable=SPARE, not_model="fable")["why"]))
        r = self.go("scout", "high", urgent=True, not_model="fable", claude=OK, fable=OUT)
        self.assertEqual((r["model"], r["reset"]), ("opus", None))   # 쓰지 않을 모델의 리셋권은 묻지 않는다

    def test_no_claude_cli_means_subagent_only(self):
        """astra 리뷰: Claude CLI가 없는데 herdr 세션으로 띄우는 것처럼 답하던 일."""
        self.assertEqual(self.go("ship", "high", cli={"claude": False, "codex": True})["how"], "subagent")
        self.assertIsNone(self.go("ship", "high", cli={"claude": True, "codex": True})["how"])
        self.assertIsNone(self.go("ship", "mid", cli={"claude": False, "codex": True}, claude=TIGHT)["how"])   # Codex로 간다

    def test_reset_is_asked_only_when_urgent_reached_and_far(self):
        ask = lambda **kw: self.go(kw.pop("kind", "ship"), kw.pop("level", "high"), mem_free_pct=60, **kw)["reset"]  # noqa: E731
        self.assertEqual(ask(urgent=True, claude=OK, fable=OUT), "fable")
        self.assertIsNone(ask(urgent=False, claude=OK, fable=OUT))
        self.assertIsNone(ask(urgent=True, claude=OK, fable=pool(99, 23)))    # 곧 초기화된다
        self.assertIsNone(ask(urgent=True, claude=OK, fable=pool(99, 24)))    # 딱 24시간은 '넘게'가 아니다
        self.assertEqual(ask(urgent=True, claude=OK, fable=pool(99, 24.5)), "fable")
        self.assertIsNone(ask(urgent=True, claude=OK, fable=pool(99)))        # 초기화 시각을 모른다
        self.assertIsNone(ask(urgent=True, claude=OK, fable=pool(99, 400)))   # 있을 수 없는 시각
        self.assertIsNone(ask(urgent=True, claude=OK, fable=TIGHT))           # 아직 닿지 않았다
        self.assertIsNone(ask(urgent=True, level="mid", claude=OK, fable=OUT))  # Fable이 필요한 일이 아니다
        self.assertEqual(ask(urgent=True, claude=OUT, codex=OUT), "weekly")
        self.assertEqual(ask(urgent=True, level="mid", claude=OUT, codex=OUT), "weekly")
        self.assertIsNone(ask(urgent=True, level="mid", claude=OUT, codex=OK))  # Codex로 갈 수 있다
        self.assertIsNone(ask(urgent=True, level="high", claude=OUT, codex=OK))
        self.assertIsNone(ask(urgent=True, claude=pool(99, 5), codex=OUT))
        self.assertIsNone(ask(urgent=True, without=["claude"], fable=OUT))

    def test_independent_review_never_asks_for_a_reset(self):
        """astra 리뷰: Codex로 가는 독립 리뷰인데 Claude 리셋권을 묻던 일."""
        for kw in (dict(claude=OK, fable=OUT), dict(claude=OUT)):
            r = self.go("scout", "high", urgent=True, other_eyes=True, codex=SPARE, **kw)
            self.assertEqual((r["provider"], r["reset"]), ("codex", None), kw)

    def test_every_answer_has_a_reason(self):
        for kind in route.KINDS:
            for level in route.LEVELS:
                for claude in (None, OK, SPARE, TIGHT, OUT):
                    for codex in (None, SPARE, TIGHT, OUT):
                        r = self.go(kind, level, claude=claude, codex=codex)
                        self.assertTrue(r["why"], (kind, level))
                        self.assertIn(r["provider"], ("claude", "codex", None))
                        if r["provider"] == "claude":
                            self.assertIn(r["model"], ("fable", "opus", "sonnet"))
                            self.assertIn(r["effort"], ("medium", "high"))


class RouteBalance(Base):
    def test_every_level_has_two_candidates_and_uses_weekly_headroom(self):
        scenarios = [(SPARE, TIGHT, "claude"), (TIGHT, SPARE, "codex"),
                     (pool(30, 60), pool(20, 60), "codex"),
                     (pool(20, 60), pool(30, 60), "claude"),
                     (OUT, SPARE, "codex"), (SPARE, OUT, "claude")]
        config = {"codex_model": "build-x", "codex_review_model": "review-x"}
        for level in route.LEVELS:
            for kind in route.KINDS:
                for claude, codex, provider in scenarios:
                    with self.subTest(level=level, kind=kind, claude=claude, codex=codex):
                        r = route.decide(kind, level, {"claude": claude, "codex": codex}, config=config)
                        self.assertEqual(set(r["candidates"]), {"claude", "codex"})
                        self.assertEqual(r["provider"], provider)
                        expected_model = "build-x" if provider == "codex" else ("sonnet" if level == "low" else "opus")
                        expected_effort = "medium" if level == "low" or (provider == "claude" and level == "mid" and kind != "ship") else "high"
                        self.assertEqual((r["model"], r["effort"]), (expected_model, expected_effort))

    def test_reported_hard_job_uses_codex_at_83_vs_31_percent(self):
        r = route.decide("ship", "high", {"claude": pool(83, 70), "codex": pool(31, 60)},
                         config={"codex_model": "build-x"})
        self.assertEqual((r["provider"], r["model"], r["effort"]), ("codex", "build-x", "high"))

    def test_explicit_config_and_exclusions_keep_two_safe_candidates(self):
        config = {"levels": {"high": {"claude": {"model": "fable", "effort": "high"}}}}
        for fable in (None, TIGHT, OUT):
            r = route.decide("ship", "high", {"claude": SPARE, "codex": OUT, "fable": fable}, config=config)
            self.assertEqual(r["model"], "opus")
        r = route.decide("scout", "high", {"claude": SPARE, "codex": SPARE, "fable": SPARE}, not_model="fable", without=["codex"])
        self.assertEqual((r["provider"], r["model"]), ("claude", "opus"))
        self.assertFalse(r["candidates"]["codex"]["available"])

    def test_same_state_compares_pace_before_raw_used_and_ties_are_stable(self):
        r = route.decide("ship", "high", {"claude": pool(20, 100), "codex": pool(25, 30)})
        self.assertEqual(r["provider"], "codex")  # 같은 남음이라도 초기화 예상 사용률이 낮다
        for _ in range(3):
            self.assertEqual(route.decide("ship", "high", {"claude": SPARE, "codex": SPARE})["provider"], "claude")

    def test_level_configuration_and_review_model(self):
        config = {"codex_model": "build-x", "codex_review_model": "review-x",
                  "levels": {"high": {"claude": {"model": "sonnet", "effort": "high"},
                                      "codex": {"model_key": "codex_review_model", "effort": "high"}}}}
        r = route.decide("scout", "high", {"claude": TIGHT, "codex": SPARE}, config=config)
        self.assertEqual((r["model"], r["effort"]), ("review-x", "high"))
        self.assertEqual(r["candidates"]["claude"]["model"], "sonnet")
        r = route.decide("scout", "low", {"codex": SPARE}, other_eyes=True, config=config)
        self.assertEqual((r["provider"], r["model"], r["effort"]), ("codex", "review-x", "high"))

    def test_reverse_review_uses_other_provider(self):
        r = route.decide("scout", "high", {"claude": TIGHT, "codex": SPARE}, other_eyes=True, built_by="codex")
        self.assertEqual((r["provider"], r["role"]), ("claude", "review"))
        r = route.decide("scout", "high", {"claude": OUT, "codex": SPARE}, other_eyes=True, built_by="codex")
        self.assertIsNone(r["provider"])

    def test_ship_launch_has_no_conflicting_sandbox_flag(self):
        args = route.launch({"provider": "codex", "model": None, "effort": "high"}, "ship", "/opt/state/tasks/x/out")
        self.assertIn("--approve-for-me", args)
        self.assertNotIn("-s", args)
        self.assertNotIn("--sandbox", args)
        self.assertEqual(args[-2:], ["--add-dir", "/opt/state/tasks/x/out"])

    def auto_route(self, response=None, error=None, *extra):
        buf = io.StringIO()
        with mock.patch.object(route.subprocess, "run", side_effect=error, return_value=response) as run:
            with contextlib.redirect_stdout(buf):
                route.main(["--home", str(self.home), "--kind", "scout", "--level", "high", *extra])
        return buf.getvalue(), run

    def test_missing_usage_reads_sibling_script(self):
        response = subprocess.CompletedProcess([], 0, json.dumps({"claude": TIGHT, "codex": SPARE, "mem_free_pct": 60}), "")
        out, run = self.auto_route(response)
        self.assertIn("보낼 곳: codex", out)
        self.assertIn("후보: Claude opus high · GPT", out)
        self.assertIn("사용량: usage.py 자동 읽기", out)
        self.assertEqual(run.call_args.args[0], [sys.executable, "-I", str(SKILL / "scripts/usage.py")])

    def test_automatic_usage_runs_only_the_fake_sibling_in_an_empty_home(self):
        scripts = self.home / "scripts"
        scripts.mkdir()
        route_script = scripts / "route.py"
        shutil.copyfile(SKILL / "scripts/route.py", route_script)
        shutil.copyfile(SKILL / "scripts/mem_guard.py", scripts / "mem_guard.py")
        fixed = {"claude": TIGHT, "codex": SPARE, "mem_free_pct": 60, "swap_used_bytes": 0,
                 "cli": {"claude": True, "codex": True}}
        (scripts / "usage.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "Path(__file__).with_name('called').write_text('fake usage only')\n"
            f"print(json.dumps({fixed!r}))\n", "utf-8")
        # --usage를 생략하는 실제 프로세스 시험은 복사한 route와 가짜 usage만 쓴다.
        proc = subprocess.run([sys.executable, "-I", str(route_script), "--home", str(self.home),
                               "--kind", "scout", "--level", "high", "--json"],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((scripts / "called").read_text(), "fake usage only")
        data = json.loads(proc.stdout)
        self.assertEqual((data["provider"], data["effort"], data["usage_source"]),
                         ("codex", "high", "usage.py 자동 읽기"))
        self.assertEqual(list(Path(os.environ["HOME"]).iterdir()), [])

    def test_auto_usage_failure_is_loud_and_conservative(self):
        failures = [subprocess.CompletedProcess([], 1, "", ""), subprocess.CompletedProcess([], 0, "broken", ""),
                    subprocess.CompletedProcess([], 0, "[]", ""), subprocess.CompletedProcess([], 0, '{"cli": []}', ""),
                    subprocess.CompletedProcess([], 0, '{"at": "2020-01-01"}', "")]
        for response in failures:
            out, _ = self.auto_route(response)
            self.assertTrue(out.startswith("사용량을 읽지 못함"), out)
            self.assertIn("usage.py --refresh 0", out.splitlines()[0])
            self.assertIn("보낼 곳: claude · sonnet · effort medium", out)
        out, _ = self.auto_route(error=subprocess.TimeoutExpired("usage.py", 45))
        self.assertTrue(out.startswith("사용량을 읽지 못함"))

    def test_unknown_or_partial_usage_is_visible_in_json(self):
        response = subprocess.CompletedProcess([], 0, '{"claude": null, "codex": null}', "")
        out, _ = self.auto_route(response, None, "--json")
        data = json.loads(out)
        self.assertTrue(data["warnings"])
        self.assertEqual(data["usage_source"], "usage.py 자동 읽기")
        self.assertEqual((data["model"], data["effort"]), ("sonnet", "medium"))

    def test_invalid_candidate_config_is_rejected(self):
        for config in ({"levels": []}, {"levels": {"high": {"claude": None}}},
                       {"levels": {"high": {"codex": {"model_key": "typo"}}}},
                       {"levels": {"high": {"claude": {"model": "not-an-alias"}}}},
                       {"levels": {"low": {"codex": {"effort": "typo"}}}}):
            with self.subTest(config=config), self.assertRaises(route.BadUsage):
                route.decide("ship", "high", {}, config=config)


class RouteCli(Base):
    def run_route(self, *args, usage_=None, stdin=None, cwd=None):
        if usage_ is None and "--usage" not in args:
            usage_ = {"claude": OK, "codex": OK}
        if usage_ is not None:
            (self.home / "usage.json").write_text(json.dumps({"swap_used_bytes": 0, **usage_}), "utf-8")
            args = (*args, "--usage", str(self.home / "usage.json"))
        return subprocess.run([sys.executable, "-I", str(SKILL / "scripts/route.py"), "--home", str(self.home), *args],
                              capture_output=True, text=True, encoding="utf-8", input=stdin, timeout=30, cwd=cwd)

    def args_line(self, *args):
        return re.search(r"^띄울 때 붙일 인자: (.*)$", self.run_route(*args).stdout, re.M)[1]

    def test_text_output_has_what_the_brief_needs(self):
        out = self.run_route("--kind", "ship", "--level", "high", usage_={"claude": OK, "codex": OK, "mem_free_pct": 55}).stdout
        self.assertIn("보낼 곳: claude · opus · effort high", out)
        self.assertIn("brief의 model: claude opus high", out)
        self.assertIn("띄울 때 붙일 인자: --model opus --effort high", out)
        self.assertIn("띄워도 되나: 예. 빈 메모리 55%", out)
        self.assertIn("리셋권: 묻지 않는다", out)

    def test_codex_args_keep_sandbox_and_approvals_on(self):
        for kind, tail in (("ship", "--approve-for-me --add-dir '<상태>/tasks/<id>/out'"), ("run", "-a on-request --add-dir '<상태>/tasks/<id>/out'"),
                           ("scout", "-a on-request -C '<상태>/tasks/<id>/out'")):
            line = self.args_line("--kind", kind, "--level", "mid", "--without", "claude")
            sandbox = "" if kind == "ship" else "-s workspace-write "
            self.assertEqual(line, "-c 'model_reasoning_effort=\"high\"' " + sandbox + tail
                             + " (미리보기: --task <id>를 줘야 실제 경로가 나온다)", kind)
            self.assertNotRegex(line, "dangerously|danger-full-access|never")

    def test_codex_never_gets_the_folder_that_holds_the_brief(self):
        """astra 리뷰: 승인 원문과 checked가 든 brief.md까지 Codex가 쓸 수 있던 일. 여는 곳은 결과 폴더(out)뿐이다."""
        for kind in route.KINDS:
            data = json.loads(self.run_route("--kind", kind, "--level", "low", "--without", "claude", "--task", "pay-fix", "--json").stdout)
            opened = [data["launch"][i + 1] for i, a in enumerate(data["launch"]) if a in ("--add-dir", "-C")]
            self.assertEqual(opened, [f"{self.home}/tasks/pay-fix/out"], kind)
            self.assertIs(data["preview"], False)
        out = self.run_route("--kind", "scout", "--level", "low", "--without", "claude", "--task", "pay-fix").stdout
        self.assertIn("Codex 결과 자리: 인자에 든 결과 폴더(tasks/<id>/out)", out)
        self.assertNotIn("미리보기", out)
        self.assertIs(json.loads(self.run_route("--kind", "scout", "--level", "low", "--without", "claude", "--json").stdout)["preview"], True)

    def test_state_folder_inside_what_codex_can_write_stops_the_launch(self):
        """astra 리뷰: 상태 폴더가 임시 폴더 아래면 brief도 Codex의 쓰기 범위에 들던 일."""
        temp = os.path.realpath(tempfile.gettempdir())
        self.assertIn("임시 폴더", route.codex_can_write(f"{temp}/state/tasks/x", None))
        other_case = str(self.home).upper()   # 대소문자를 가리지 않는 파일 시스템에서는 같은 폴더다
        if other_case != str(self.home) and os.path.exists(other_case):
            self.assertIn("임시 폴더", route.codex_can_write(f"{other_case}/tasks/x", None))
        linked = self.home / "tasks" / "linked"   # 결과 폴더가 작업 폴더를 가리키는 링크
        linked.mkdir(parents=True)
        (linked / "out").symlink_to(linked)
        self.assertIn("결과 폴더(링크)", route.codex_can_write(str(linked), None))
        self.assertIn("임시 폴더", route.codex_can_write("/tmp/state/tasks/x", "/opt/proj"))
        self.assertIsNone(route.codex_can_write("/opt/chief-state/tasks/x", None))
        self.assertIsNone(route.codex_can_write("/opt/chief-state/tasks/x", "/opt/proj"))
        self.assertIn("작업 공간", route.codex_can_write("/opt/proj/.state/tasks/x", "/opt/proj"))
        self.assertIsNone(route.codex_can_write("/opt/project-b/tasks/x", "/opt/proj"))   # 이름만 비슷한 옆 폴더
        data = json.loads(self.run_route("--kind", "ship", "--level", "high", "--urgent", "--task", "t1", "--without", "claude", "--json",
                                         usage_={"claude": OUT, "mem_free_pct": 60}).stdout)   # 시험의 상태 폴더는 임시 폴더다
        self.assertEqual((data["provider"], data["spawn"], data["reset"]), ("codex", False, None))
        self.assertIn("Codex 작업자가 brief를 쓸 수 있다", data["spawn_why"])
        claude = json.loads(self.run_route("--kind", "ship", "--level", "high", "--json", usage_={"mem_free_pct": 60}).stdout)
        self.assertIs(claude["spawn"], True)   # Claude 작업자는 그대로다

    def test_codex_ship_needs_the_workspace_to_check_it(self):
        """astra 리뷰: 작업 공간을 주지 않으면 그 안의 상태 폴더를 못 잡던 일."""
        keep = route.temp_roots
        self.addCleanup(setattr, route, "temp_roots", keep)
        route.temp_roots = lambda: []   # 시험의 상태 폴더가 임시 폴더라 그 검사는 끈다
        usage_file = self.home / "u.json"
        usage_file.write_text(json.dumps({"claude": OK, "codex": OK, "mem_free_pct": 60, "swap_used_bytes": 0}), "utf-8")
        import contextlib
        import io

        def ask(*more):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                route.main(["--home", str(self.home), "--level", "mid", "--without", "claude", "--usage", str(usage_file), "--json", *more])
            return json.loads(buf.getvalue())
        self.assertIn("--workspace <작업 공간>을 줘야", ask("--kind", "ship", "--task", "t1")["spawn_why"])
        self.assertIs(ask("--kind", "ship", "--task", "t1", "--workspace", "/opt/proj")["spawn"], True)
        self.assertIn("작업 공간 안", ask("--kind", "run", "--task", "t1", "--workspace", str(self.home))["spawn_why"])
        self.assertIs(ask("--kind", "scout", "--task", "t1")["spawn"], True)    # scout는 결과 폴더에서 뜬다
        self.assertIs(ask("--kind", "ship")["spawn"], True)                     # 미리보기

    def test_snapshot_age_moves_the_reset_closer(self):
        out = self.run_route("--kind", "ship", "--level", "mid", "--now", "2026-01-10T12:00:00+09:00", "--json",
                             usage_={"at": "2026-01-10T11:30+09:00", "codex": pool(99, 0.25), "mem_free_pct": 60}).stdout
        self.assertEqual(json.loads(out)["state"]["codex"], "unknown")

    def test_not_model_flag(self):
        out = self.run_route("--kind", "scout", "--level", "high", "--not-model", "fable").stdout
        self.assertIn("보낼 곳: claude · opus · effort high", out)
        self.assertIn("--not-model <만든 모델>", self.run_route("--kind", "scout", "--level", "high", "--other-eyes", "--without", "codex").stdout)

    def test_other_eyes_is_not_a_ship(self):
        """astra 리뷰: 독립 리뷰에 ship의 쓰기·자동 승인 인자가 붙던 일."""
        proc = self.run_route("--kind", "ship", "--level", "mid", "--other-eyes")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")
        self.assertIn("--other-eyes는 scout와 run에만", proc.stderr)

    def test_high_ship_always_proposes_a_separate_other_provider_review(self):
        (self.home / "routing.json").write_text('{"codex_review_model": "review-x"}', "utf-8")
        for claude, codex, builder, reviewer in ((SPARE, OK, "claude", "codex"),
                                                 (OK, SPARE, "codex", "claude")):
            args = ("--kind", "ship", "--level", "high", "--task", "fix")
            values = {"claude": claude, "codex": codex, "mem_free_pct": 60}
            out = self.run_route(*args, usage_=values).stdout
            self.assertIn("리뷰 작업을 함께 만든다: fix-review", out)
            self.assertIn(f"--other-eyes --built-by {builder}", out)
            self.assertIn(f"brief의 model: {reviewer} ", out)
            data = json.loads(self.run_route(*args, "--json", usage_=values).stdout)
            self.assertEqual((data["provider"], data["review"]["provider"], data["review"]["effort"]),
                             (builder, reviewer, "high"))
            self.assertEqual(data["review"]["task"], "fix-review")
            if reviewer == "codex":
                self.assertEqual(data["review"]["model"], "review-x")

    def test_unavailable_other_provider_is_explicit_and_never_auto_falls_back(self):
        for claude, codex, reviewer in ((SPARE, OUT, "codex"), (OUT, SPARE, "claude")):
            args = ("--kind", "ship", "--level", "high")
            values = {"claude": claude, "codex": codex}
            out = self.run_route(*args, usage_=values).stdout
            line = next(s for s in out.splitlines() if s.startswith("리뷰 작업을 함께 만든다:"))
            self.assertIn("한도에 닿았다", line)
            self.assertIn("같은 공급자의 다른 모델", line)
            data = json.loads(self.run_route(*args, "--json", usage_=values).stdout)
            self.assertIsNone(data["review"]["provider"])
            self.assertIsNone(data["review"]["reset"])
            self.assertEqual(data["review"]["state"][reviewer], "out")
            if reviewer == "claude":
                self.assertIn("codex_review_model", line)
                self.assertNotIn("--not-model", line)

    def test_review_is_only_automatic_for_high_ship(self):
        for kind, level in (("ship", "mid"), ("ship", "low"), ("scout", "high"), ("run", "high")):
            data = json.loads(self.run_route("--kind", kind, "--level", level, "--json").stdout)
            self.assertIsNone(data.get("review"))
        data = json.loads(self.run_route("--kind", "ship", "--level", "high", "--json",
                                        usage_={"claude": OUT, "codex": OUT}).stdout)
        self.assertIsNone(data.get("review"))

    def test_old_snapshot_is_refused(self):
        """astra 리뷰: 오래전에 읽은 사용량과 메모리로 띄워도 된다고 하던 일."""
        ask = lambda at: self.run_route("--kind", "ship", "--level", "high", "--urgent", "--now", "2026-01-10T12:00:00+09:00",  # noqa: E731
                                        usage_={"at": at, "claude": OUT, "mem_free_pct": 60})
        self.assertEqual(ask("2026-01-10T11:30+09:00").returncode, 0)
        self.assertEqual(ask("2026-01-10T02:30+00:00").returncode, 0)   # 다른 시간대로 적힌 같은 때
        for at in ("2020-01-01T00:00+09:00", "2026-01-10T10:59+09:00", "2026-01-10T13:00+09:00", "어제", 5):
            proc = ask(at)
            self.assertNotEqual(proc.returncode, 0, at)
            self.assertEqual(proc.stdout, "")
            self.assertIn("route.py: 사용량", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_no_claude_cli_is_said_in_the_text(self):
        out = self.run_route("--kind", "ship", "--level", "high", usage_={"claude": OK, "codex": OK, "cli": {"claude": False, "codex": True}}).stdout
        self.assertIn("띄우는 방식: 호스트의 Claude subagent만", out)
        self.assertNotIn("띄우는 방식", self.run_route("--kind", "ship", "--level", "high").stdout)

    def test_codex_scout_can_write_only_its_task_folder(self):
        """astra 리뷰: scout에게 프로젝트 쓰기까지 열어 주던 일. -C는 결과 폴더만 쓸 수 있게 한다."""
        line = self.args_line("--kind", "scout", "--level", "low", "--other-eyes", "--task", "pay-fix")
        self.assertTrue(line.endswith(f"-a on-request -C {self.home}/tasks/pay-fix/out"), line)
        self.assertNotIn("--add-dir", line)
        self.assertNotIn("--approve-for-me", line)

    def test_task_id_becomes_a_real_path_and_bad_ids_stop(self):
        self.assertTrue(self.args_line("--kind", "ship", "--level", "mid", "--without", "claude", "--task", "pay-fix")
                        .endswith(f"--approve-for-me --add-dir {self.home}/tasks/pay-fix/out"))
        rel = self.run_route("--home", "state", "--kind", "scout", "--level", "low",
                             "--without", "claude", "--task", "t1", cwd=self.home)
        self.assertEqual(rel.returncode, 0, rel.stderr)
        self.assertNotIn("사용량을 읽지 못함", rel.stdout)
        self.assertIn(f"-C {os.path.realpath(self.home)}/state/tasks/t1/out", rel.stdout)   # 상대 경로로 줘도 절대 경로로 낸다
        for bad in ("../x", "a b", "A", "-x", ""):
            proc = self.run_route("--kind", "ship", "--level", "mid", "--task", bad)
            if bad:
                self.assertNotEqual(proc.returncode, 0, bad)
                self.assertEqual(proc.stdout, "")

    def test_codex_model_comes_from_the_state_folder(self):
        (self.home / "routing.json").write_text('{"codex_model": "build-x", "codex_review_model": "review y"}', "utf-8")
        self.assertTrue(self.args_line("--kind", "ship", "--level", "mid", "--without", "claude").startswith("-m build-x -c "))
        out = self.run_route("--kind", "scout", "--level", "mid", "--other-eyes").stdout
        self.assertIn("보낼 곳: codex · review y · effort high", out)
        self.assertIn("인자: -m 'review y' -c ", out)   # 빈칸이 든 이름이 두 인자로 갈라지지 않는다
        data = json.loads(self.run_route("--kind", "scout", "--level", "mid", "--other-eyes", "--json").stdout)
        self.assertEqual((data["model"], data["launch"][:2]), ("review y", ["-m", "review y"]))
        (self.home / "routing.json").write_text('{"codex_model": ["x"]}', "utf-8")
        self.assertNotEqual(self.run_route("--kind", "ship", "--level", "mid", "--without", "claude").returncode, 0)

    def test_low_memory_says_do_not_launch(self):
        ask = lambda mem: self.run_route("--kind", "run", "--level", "low", usage_={"mem_free_pct": mem}).stdout  # noqa: E731
        self.assertIn("띄워도 되나: 아니오. 빈 메모리 29% < 30%", ask(29))
        for mem in (29.96, 29.999):   # astra 리뷰: 반올림해 30%로 보이던 일. 표시는 내림한다
            self.assertIn("띄워도 되나: 아니오. 빈 메모리 29.9% < 30%", ask(mem))
        self.assertIn("띄워도 되나: 예", ask(30))
        self.assertIn("띄워도 되나: 아니오. 빈 메모리 모름", ask(None))

    def test_high_swap_says_do_not_launch_and_lists_apps(self):
        usage_ = {"mem_free_pct": 60, "swap_used_bytes": 4 * 1024**3, "mem_top": ["Aside", "Chrome", "claude CLI"]}
        out = self.run_route("--kind", "run", "--level", "low", usage_=usage_).stdout
        self.assertIn("띄워도 되나: 아니오. 스왑 4 GiB ≥ 4 GiB. 메모리 상위: Aside, Chrome, claude CLI", out)

    def test_reset_is_a_question_never_an_action(self):
        out = self.run_route("--kind", "ship", "--level", "high", "--urgent",
                             usage_={"claude": OK, "fable": OUT, "mem_free_pct": 60}).stdout
        self.assertIn("보낼 곳: claude · opus · effort high", out)
        self.assertIn("리셋권: Fable 리셋권을 쓸지 사용자에게 묻는다. 쓰지 않고 묻기만 한다", out)

    def test_nothing_left(self):
        out = self.run_route("--kind", "ship", "--level", "mid", usage_={"claude": OUT, "codex": OUT, "mem_free_pct": 60}).stdout
        self.assertIn("보낼 곳: 없음. 띄우지 않는다", out)
        self.assertIn("띄워도 되나: 아니오. 보낼 곳이 없다", out)
        self.assertNotIn("띄울 때 붙일 인자", out)
        data = json.loads(self.run_route("--kind", "ship", "--level", "mid", "--json", "--without", "claude", "--without", "codex",
                                         usage_={"mem_free_pct": 60}).stdout)
        self.assertEqual((data["provider"], data["spawn"], data["launch"]), (None, False, []))

    def test_usage_from_stdin_and_json_out(self):
        proc = self.run_route("--kind", "ship", "--level", "mid", "--usage", "-", "--json",
                              stdin=json.dumps({"claude": TIGHT, "codex": SPARE, "mem_free_pct": 12}))
        data = json.loads(proc.stdout)
        self.assertEqual((data["provider"], data["effort"], data["spawn"]), ("codex", "high", False))
        self.assertEqual(data["state"], {"claude": "tight", "fable": "unknown", "codex": "spare"})

    def test_broken_usage_stops_instead_of_guessing(self):
        for bad in ("{", "[1, 2]", "", '{"claude": [85]}', '{"codex": {"used": "many"}}', '{"mem_free_pct": "a"}'):
            proc = self.run_route("--kind", "ship", "--level", "mid", "--usage", "-", stdin=bad)
            self.assertNotEqual(proc.returncode, 0, bad)
            self.assertIn("route.py: 사용량", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(proc.stdout, "")
        proc = self.run_route("--kind", "ship", "--level", "mid", "--usage", str(self.home / "none.json"))
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn(str(self.home), proc.stderr)   # 경로를 오류에 옮기지 않는다
        self.assertIn("claude.used", self.run_route("--kind", "ship", "--level", "mid", "--usage", "-",
                                                    stdin='{"claude": {"used": 300}}').stderr)


NOW = dt.datetime.fromisoformat("2026-01-10T12:00:00+09:00")  # 서머타임이 없는 시간대로 시험한다
SCREEN = """
  Current week (all models)
  \x1b[38;2;1;2;3m█████████\x1b[0m                         61% used
  Resets Jan 12 at 2:59am (Asia/Seoul)

  Current week (Fable)
  ██                                   8% used
  Resets Jan 12 at 2:59am (Asia/Seoul)

  Opus | 11% | 5h -- | 7d 42% (3d5h)
"""


class Usage(Base):
    def test_status_line(self):
        claude, fable = usage.parse_claude("  Opus | 11% | 5h 3% (2h1m) | 7d 42% (3d5h)      o low\n", NOW)
        self.assertEqual((claude["used"], claude["reset_h"], claude["from"]), (42.0, 77.0, "상태 줄"))
        self.assertIsNone(fable)
        self.assertEqual(usage.parse_claude("x | 5h -- | 7d 9% (45m)", NOW)[0]["reset_h"], 0.75)
        self.assertEqual(usage.parse_claude("x | 5h -- | 7d 9% (3h20m) | y", NOW)[0]["reset_h"], 3.33)
        self.assertIsNone(usage.parse_claude("x | 5h -- | 7d 9%", NOW)[0]["reset_h"])
        self.assertIsNone(usage.parse_claude("x | 5h -- | 7d 9% (soon)", NOW)[0]["reset_h"])

    def test_no_value_is_none_not_zero(self):
        for text in ("", "Opus | 5h -- | 7d --", "x | 5h -- | 7d 250% (1d)", "weekly 97% left"):
            self.assertEqual(usage.parse_claude(text, NOW), (None, None), text)

    def test_prose_is_not_a_status_line(self):
        """astra 리뷰: 본문의 '7d 5%'를 상태 줄로 읽던 일."""
        for text in ("보고서의 예시는 7d 5% 입니다", "지난 7d 30% 늘었다", "x | 5h -- | 7d 5%입니다", "x | 17d 5% (1d)"):
            self.assertEqual(usage.parse_claude(text, NOW), (None, None), text)

    def test_last_status_line_wins(self):
        self.assertEqual(usage.parse_claude("a | 5h -- | 7d 10% (6d)\n...\na | 5h -- | 7d 12% (5d23h)\n", NOW)[0]["used"], 12.0)

    def test_usage_screen_has_fable_and_wins_over_status_line(self):
        claude, fable = usage.parse_claude(SCREEN, NOW)
        self.assertEqual((claude["used"], claude["from"]), (61.0, "/usage 화면"))
        self.assertEqual(fable["used"], 8.0)
        self.assertEqual(claude["reset_h"], 38.98)
        self.assertEqual(fable["reset_h"], 38.98)

    def test_usage_bar_reads_the_whole_number(self):
        """astra 리뷰: '10.5% used'에서 5만 읽던 일."""
        claude, _ = usage.parse_claude("Current week (all models)\n ██ 10.5% used\n", NOW)
        self.assertEqual((claude["used"], claude["reset_h"]), (10.5, None))
        self.assertIsNone(usage.parse_claude("Current week (all models)\n ██ 1000% used\n", NOW)[0])

    def test_reset_text(self):
        hours = lambda text, now=NOW: usage.reset_hours(text, now)  # noqa: E731
        self.assertEqual(hours("Jan 12 at 2:59am (Asia/Seoul)"), 38.98)
        self.assertEqual(hours("Jan 12 at 3pm (UTC)"), 60.0)          # 다른 시간대
        self.assertEqual(hours("2:59am (Asia/Seoul)"), 14.98)         # 날짜 없이 시각만
        self.assertEqual(hours("12pm (Asia/Seoul)"), 0.0)
        self.assertEqual(hours("Jan 2 at 1am (Asia/Seoul)", dt.datetime.fromisoformat("2026-12-30T01:00:00+09:00")), 72.0)
        for bad in ("", "soon", "Jan 12 at 2:59am (Mars/Olympus)", "Foo 12 at 2:59am", "Feb 31 at 1am"):
            self.assertIsNone(hours(bad), bad)

    def test_old_screen_is_not_read_as_next_year(self):
        """astra 리뷰: 지난 날짜를 내년으로 넘겨 8천 시간 뒤로 읽던 일."""
        self.assertIsNone(usage.reset_hours("Jan 8 at 12pm (UTC)", NOW))
        self.assertIsNone(usage.reset_hours("Dec 28 at 12pm (UTC)", dt.datetime.fromisoformat("2026-12-30T12:00:00+00:00")))
        self.assertIsNone(usage.reset_hours("Mar 1 at 12pm (UTC)", NOW))   # 주간 창보다 먼 시각

    def test_screen_whose_reset_has_passed_is_an_old_window(self):
        """astra 리뷰: 초기화가 지난 화면의 99%를 지금 창의 '닿음'으로 읽던 일."""
        for used in (40, 99):
            claude, fable = usage.parse_claude(f"Current week (all models)\n ██ {used}% used\n Resets Jan 8 at 12pm (UTC)\n"
                                               f"Current week (Fable)\n ██ {used}% used\n Resets Jan 9 at 12pm (UTC)\n", NOW)
            self.assertEqual((claude, fable), (None, None))
        claude, _ = usage.parse_claude("Current week (all models)\n ██ 99% used\n Resets Jan 8 at 12pm\n", NOW)
        self.assertIsNone(claude)   # 시간대 이름이 없어도 어느 시간대로 보나 지난 날짜다
        claude, _ = usage.parse_claude("Current week (all models)\n ██ 99% used\n Resets Jan 10 at 3pm\n", NOW)
        self.assertEqual((claude["used"], claude["reset_h"]), (99.0, None))
        claude, _ = usage.parse_claude("Current week (all models)\n ██ 40% used\n Resets Mar 1 at 12pm (UTC)\n", NOW)
        self.assertEqual((claude["used"], claude["reset_h"]), (40.0, None))   # 먼 앞날은 시각만 모르는 것으로 둔다

    def test_text_that_only_looks_like_a_reading_is_not_read(self):
        """astra 리뷰: 본문의 `|`와 음수 막대를 사용량으로 읽던 일."""
        for text in ("보고서 예시 | 7d 5% 입니다\n", "보고서 예시 | 7d 5%  입니다\n", "x | 7d 5% (3d5h)\n", "보고서 예시 | 5h 설명 | 7d 5%  입니다\n", "a | 5h -- | 7d 5%입니다\n", "x | 5h -- | 7d 5% (3d5h) 남음\n",
                     "Current week (all models)\n ██ -1% used\n"):
            self.assertEqual(usage.parse_claude(text, NOW), (None, None), text)
        for text in ("  Opus | 11% | 5h -- | 7d 42% (3d5h)\n", "  Opus | 5h -- | 7d 42% (3d5h) | x\n", "  Opus | 5h -- | 7d 42% (3d5h)      o low\n", "  Opus | 5h -- | 7d 42%\n"):
            self.assertEqual(usage.parse_claude(text, NOW)[0]["used"], 42.0, text)

    def test_times_that_do_not_exist_are_not_read(self):
        """astra 리뷰: 13pm과 서머타임이 건너뛰는 시각을 받던 일."""
        noon = dt.datetime.fromisoformat("2026-01-10T12:00:00+00:00")
        for bad in ("13pm (UTC)", "0am (UTC)", "Jan 10 at 13pm (UTC)", "Jan 10 at 3pm", "3pm"):   # 시간대 이름이 없으면 짐작하지 않는다
            self.assertIsNone(usage.reset_hours(bad, noon), bad)
        from zoneinfo import ZoneInfo
        zone = ZoneInfo("America/New_York")
        before = dt.datetime(2026, 3, 8, 1, 0, tzinfo=zone)
        if before.utcoffset() == dt.datetime(2026, 3, 8, 4, 0, tzinfo=zone).utcoffset():
            self.skipTest("이 기계의 시간대 자료에는 그날 서머타임 전환이 없다")
        self.assertIsNone(usage.reset_hours("Mar 8 at 2:30am (America/New_York)", before))
        self.assertIsNone(usage.reset_hours("Mar 8 at 2:30am", before))
        self.assertEqual(usage.reset_hours("Mar 8 at 3:30am (America/New_York)", before), 1.5)

    def rollout(self, name, *events, day="2026/01/10", pad=0):
        folder = self.home / "sessions" / day
        folder.mkdir(parents=True, exist_ok=True)
        lines = ["not json", json.dumps({"type": "event_msg", "payload": {"type": "other"}})]
        for stamp, limits in events:
            lines.append(json.dumps({"timestamp": stamp, "type": "event_msg",
                                     "payload": {"type": "token_count", "rate_limits": limits}}))
        lines += [json.dumps({"type": "output", "text": "x" * 9_999})] * pad
        path = folder / f"rollout-{name}.jsonl"
        path.write_text("\n".join(lines) + "\n", "utf-8")
        return path

    def week(self, used, left_h, minutes=10080, **more):
        return {"primary": {"used_percent": used, "window_minutes": minutes, "resets_at": int(NOW.timestamp() + left_h * 3600)},
                "secondary": None, "plan_type": "x", "credits": {"balance": "1"}, **more}

    def test_codex_latest_event_wins(self):
        self.rollout("a", ("2026-01-10T01:00:00.000Z", self.week(11, 100)), ("2026-01-10T02:00:00.000Z", self.week(12, 99)))
        self.rollout("b", ("2026-01-10T02:30:00.000Z", self.week(14, 98.5)))
        got, why = usage.read_codex(self.home, NOW)
        self.assertIsNone(why)
        self.assertEqual((got["used"], got["reset_h"], got["window_h"], got["age_h"]), (14.0, 98.5, 168.0, 0.5))
        self.assertEqual(set(got), {"used", "reset_h", "window_h", "age_h", "from"})  # 잔액·요금제는 옮기지 않는다

    def test_codex_only_the_weekly_window_of_the_base_limit(self):
        """astra 리뷰: 가장 긴 창을 무조건 주간으로, 다른 한도의 값도 기본값으로 읽던 일."""
        limits = self.week(70, 2, minutes=300)
        limits["secondary"] = {"used_percent": 20, "window_minutes": 10080, "resets_at": int(NOW.timestamp() + 50 * 3600)}
        self.rollout("a", ("2026-01-10T02:00:00Z", limits))
        self.assertEqual(usage.read_codex(self.home, NOW)[0]["used"], 20.0)
        self.rollout("b", ("2026-01-10T02:10:00Z", self.week(99, 2, minutes=300)))       # 5시간 창만 있는 기록
        self.rollout("c", ("2026-01-10T02:20:00Z", self.week(88, 50, limit_id="other")))  # 다른 한도
        self.assertEqual(usage.read_codex(self.home, NOW)[0]["used"], 20.0)

    def test_codex_five_hour_only_is_not_weekly(self):
        self.rollout("a", ("2026-01-10T02:00:00Z", self.week(99, 2, minutes=300)))
        self.assertEqual(usage.read_codex(self.home, NOW), (None, "codex-no-weekly-limit"))

    def test_codex_window_reset_since_last_seen_is_unknown(self):
        """astra 리뷰: 초기화가 지났다고 0%를 지어내던 일."""
        self.rollout("a", ("2026-01-01T02:00:00Z", self.week(88, -30)))
        self.assertEqual(usage.read_codex(self.home, NOW), (None, "codex-window-reset-since-last-seen"))

    def test_codex_old_reading_keeps_its_age(self):
        self.rollout("a", ("2026-01-08T03:00:00Z", self.week(10, 100)))
        got, _ = usage.read_codex(self.home, NOW)
        self.assertEqual(got["age_h"], 48.0)
        self.assertEqual(route.decide("ship", "mid", {"codex": got})["state"]["codex"], "unknown")

    def test_codex_weekly_means_exactly_seven_days(self):
        """astra 리뷰: 6일 창의 99%를 주간으로 읽던 일."""
        limits = self.week(99, 50, minutes=8640)
        limits["secondary"] = {"used_percent": 12, "window_minutes": 10080, "resets_at": int(NOW.timestamp() + 50 * 3600)}
        self.rollout("a", ("2026-01-10T02:00:00Z", limits))
        self.assertEqual(usage.read_codex(self.home, NOW)[0]["used"], 12.0)

    def test_codex_reading_from_the_future_is_ignored(self):
        """astra 리뷰: 시계가 틀린 앞날의 기록이 가장 새 값이 되던 일."""
        self.rollout("a", ("2026-01-10T02:00:00Z", self.week(7, 100)))
        self.rollout("b", ("2026-01-12T03:00:00Z", self.week(99, 100)))
        got, _ = usage.read_codex(self.home, NOW)
        self.assertEqual((got["used"], got["age_h"]), (7.0, 1.0))

    def test_codex_newer_reading_in_an_older_file_wins(self):
        """astra 리뷰: 늦게 닫힌 기록의 옛 값에서 멈추던 일."""
        late = self.rollout("late", ("2026-01-10T00:00:00Z", self.week(2, 100)))
        early = self.rollout("early", ("2026-01-10T02:00:00Z", self.week(99, 100)))
        os.utime(early, (late.stat().st_mtime - 60,) * 2)
        self.assertEqual(usage.read_codex(self.home, NOW)[0]["used"], 99.0)

    def test_codex_unchecked_file_that_may_be_newer_means_unknown(self):
        """astra 리뷰: 다 못 본 기록이 있는데 옛 값을 최신으로 내던 일."""
        late = self.rollout("late", ("2026-01-10T00:00:00Z", self.week(2, 100)))
        early = self.rollout("early", ("2026-01-10T02:00:00Z", self.week(99, 100)), pad=250)
        os.utime(early, (late.stat().st_mtime - 60,) * 2)
        for name, value in (("SCAN_BYTES", usage.CHUNK), ("SCAN_FILES", 1)):
            keep = getattr(usage, name)
            setattr(usage, name, value)
            try:
                self.assertEqual(usage.read_codex(self.home, NOW), (None, "codex-scan-limit"), name)
            finally:
                setattr(usage, name, keep)
        self.assertEqual(usage.last_weekly(self.home / "sessions" / "none.jsonl", NOW), "limit")   # 못 읽은 기록
        os.utime(early, (1, 1))   # 가장 새 값을 본 때보다 먼저 닫힌 기록은 보지 않아도 된다
        usage.SCAN_FILES, keep = 1, usage.SCAN_FILES
        self.addCleanup(setattr, usage, "SCAN_FILES", keep)
        self.assertEqual(usage.read_codex(self.home, NOW)[0]["used"], 2.0)

    def test_codex_clock_slack_also_applies_when_skipping_files(self):
        """astra 리뷰: 허용한 시계 차이 안의 더 새 기록을 건너뛰던 일."""
        late = self.rollout("late", ("2026-01-10T03:01:00Z", self.week(2, 100)))
        early = self.rollout("early", ("2026-01-10T03:02:00Z", self.week(99, 100)))
        os.utime(late, (NOW.timestamp(),) * 2)
        os.utime(early, (NOW.timestamp() - 1,) * 2)
        self.assertEqual(usage.read_codex(self.home, NOW)[0]["used"], 99.0)

    def test_codex_missing_or_broken_records(self):
        self.assertEqual(usage.read_codex(self.home / "nope", NOW), (None, "codex-no-sessions"))
        self.rollout("a")
        self.rollout("b", ("2026-01-10T02:00:00Z", {"primary": None, "secondary": None}))
        self.rollout("c", ("bad stamp", self.week(5, 5)))
        self.rollout("d", ("2026-01-10T02:00:00Z", [1]))                       # 객체가 아닌 값
        self.rollout("e", ("2026-01-10T02:00:00", self.week(5, 5)))            # 시간대 없는 시각
        self.rollout("f", ("2026-01-10T02:00:00Z", self.week("many", 5)))
        self.rollout("g", ("2026-01-10T02:00:00Z", self.week(True, 5)))
        self.assertEqual(usage.read_codex(self.home, NOW), (None, "codex-no-weekly-limit"))

    def test_codex_event_before_a_long_output_is_still_found(self):
        """astra 리뷰: 꼬리 40만 바이트만 읽어 더 옛 값을 최신으로 내던 일."""
        old = self.rollout("old", ("2026-01-10T01:00:00Z", self.week(2, 100)))
        new = self.rollout("new", ("2026-01-10T02:00:00Z", self.week(91, 99)), pad=250)   # 약 2.5MB가 뒤따른다
        os.utime(old, (1, 1))
        self.assertGreater(new.stat().st_size, 2 * usage.CHUNK)
        self.assertEqual(usage.read_codex(self.home, NOW)[0]["used"], 91.0)

    def test_codex_scan_limit_does_not_fall_back_to_an_older_value(self):
        old = self.rollout("old", ("2026-01-10T01:00:00Z", self.week(2, 100)))
        self.rollout("new", ("2026-01-10T02:00:00Z", self.week(91, 99)), pad=250)
        os.utime(old, (1, 1))
        keep = usage.SCAN_BYTES
        self.addCleanup(setattr, usage, "SCAN_BYTES", keep)
        usage.SCAN_BYTES = usage.CHUNK
        self.assertEqual(usage.read_codex(self.home, NOW), (None, "codex-scan-limit"))

    def run_usage(self, *args):
        return subprocess.run([sys.executable, "-I", str(SKILL / "scripts/usage.py"), *args],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    def test_cli_feeds_route(self):
        (self.home / "screen.txt").write_text(SCREEN, "utf-8")
        self.rollout("a", ("2026-01-10T02:00:00Z", self.week(3, 120)))
        proc = self.run_usage("--claude-screen", str(self.home / "screen.txt"), "--codex-home", str(self.home), "--now", NOW.isoformat(),
                              "--claude-json", str(self.home / "none.json"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(set(data), {"at", "cli", "claude", "claude_5h", "fable", "codex", "resets", "mem_free_pct",
                                     "swap_used_bytes", "mem_top", "notes"})
        self.assertEqual((data["claude"]["used"], data["fable"]["used"], data["codex"]["used"], data["notes"]),
                         (61.0, 8.0, 3.0, ["claude-statusline-missing", "claude-cache-missing"]))
        data["cli"] = {"claude": True, "codex": True}   # 시험하는 기계에 CLI가 있든 없든 같은 답
        r = route.decide("ship", "mid", data)
        self.assertEqual((r["state"]["claude"], r["state"]["codex"], r["provider"]), ("ok", "spare", "codex"))

    def test_cli_without_any_source_gives_nulls_and_fixed_words(self):
        """astra 리뷰: 오류 원문과 경로를 notes에 옮기던 일."""
        proc = self.run_usage("--codex-home", str(self.home / "none"), "--claude-screen", str(self.home / "none.txt"),
                              "--claude-json", str(self.home / "none.json"))
        data = json.loads(proc.stdout)
        self.assertEqual((data["claude"], data["fable"], data["codex"]), (None, None, None))
        self.assertEqual(data["notes"], ["screen-unreadable", "claude-weekly-not-on-screen", "fable-weekly-not-on-screen", "claude-statusline-missing", "claude-cache-missing",
                                         "codex-no-sessions"])
        self.assertNotIn(str(self.home), proc.stdout)

    def test_herdr_failure_is_a_fixed_word(self):
        fake = self.home / "bin"
        fake.mkdir()
        (fake / "herdr").write_text("#!/bin/sh\necho 'who: someone at example dot com' >&2\nexit 3\n", "utf-8")
        (fake / "herdr").chmod(0o755)
        proc = subprocess.run([sys.executable, "-I", str(SKILL / "scripts/usage.py"), "--herdr-agent", "x", "--codex-home", str(self.home)],
                              capture_output=True, text=True, encoding="utf-8", timeout=60,
                              env={**os.environ, "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"})
        data = json.loads(proc.stdout)
        self.assertEqual(data["notes"][0], "herdr-read-failed-exit-3")
        self.assertNotIn("someone", proc.stdout)


ACCOUNT = "acct-1234"


class UsageCache(Base):
    """Claude Code가 받아 둔 사용량(~/.claude.json)과 사람이 읽는 한 줄."""

    def config(self, fetched_h_ago=0.5, account=ACCOUNT, week=66, fable=59, five=None, resets=None, reset_h=70, **more):
        ms = lambda hours: int((NOW.timestamp() - hours * 3600) * 1000)  # noqa: E731
        at = lambda hours: (NOW + dt.timedelta(hours=hours)).isoformat()  # noqa: E731
        util = {"five_hour": five, "seven_day": None if week is None else {"utilization": week, "resets_at": at(reset_h), "used_dollars": 7},
                "limits": [{"kind": "weekly_all", "percent": week, "resets_at": at(reset_h), "scope": None},
                           {"kind": "weekly_scoped", "percent": fable, "resets_at": at(reset_h), "scope": {"model": {"display_name": "Fable"}}}],
                "spend": {"limit": {"amount_minor": 14000}}, "extra_usage": {"monthly_limit": 14000}}
        data = {"oauthAccount": {"accountUuid": ACCOUNT},
                "cachedUsageUtilization": {"fetchedAtMs": ms(fetched_h_ago), "accountUuid": account, "utilization": util}, **more}
        if resets is not None:
            holds, checked_h_ago, valid_h = resets
            data["unusedLimitResetStatusCache"] = {"accountUuid": ACCOUNT, "holdsUnusedReset": holds,
                                                   "checkedAt": ms(checked_h_ago), "validUntil": ms(-valid_h)}
        path = self.home / "claude.json"
        path.write_text(json.dumps(data), "utf-8")
        return path

    def cache(self, path=None):
        return usage.read_claude_cache(path or self.home / "claude.json", NOW)

    def test_cache_gives_weekly_fable_and_age(self):
        self.config(five={"utilization": 12, "resets_at": (NOW + dt.timedelta(hours=3.5)).isoformat()})
        got, why = self.cache()
        self.assertIsNone(why)
        self.assertEqual((got["claude"]["used"], got["claude"]["reset_h"], got["claude"]["age_h"], got["claude"]["from"]),
                         (66.0, 70.0, 0.5, "Claude Code 사용량 캐시"))
        self.assertEqual((got["fable"]["used"], got["five_hour"]["used"], got["five_hour"]["reset_h"], got["five_hour"]["window_h"]),
                         (59.0, 12.0, 3.5, 5))
        self.assertNotIn("dollars", json.dumps(got))   # 금액·계정은 옮기지 않는다
        self.assertNotIn(ACCOUNT, json.dumps(got))

    def test_cache_that_cannot_be_trusted_is_unknown(self):
        self.assertEqual(self.cache(self.home / "none.json"), (None, "claude-cache-missing"))
        (self.home / "bad.json").write_text("{", "utf-8")
        self.assertEqual(self.cache(self.home / "bad.json"), (None, "claude-cache-unreadable"))
        self.config(account="someone-else")
        self.assertEqual(self.cache(), (None, "claude-cache-other-account"))   # 계정을 바꾼 뒤의 옛 값
        self.config(fetched_h_ago=-1)
        self.assertEqual(self.cache(), (None, "claude-cache-from-the-future"))
        self.config(fetched_h_ago=0.5, reset_h=-0.1)                              # 받은 뒤에 주간 창이 새로 열렸다
        got, why = self.cache()
        self.assertEqual((got["claude"], got["fable"], why), (None, None, "claude-cache-window-reset-since-fetch"))
        self.config(week=None)
        self.assertEqual((self.cache()[0]["claude"], self.cache()[1]), (None, "claude-cache-no-weekly"))

    def test_resets_only_from_a_valid_status_cache(self):
        self.config()
        self.assertEqual(usage.claude_resets(self.home / "claude.json", NOW), {"holds": None, "count": None, "why": "claude-resets-not-cached"})
        self.config(resets=(True, 5, 40))
        self.assertEqual(usage.claude_resets(self.home / "claude.json", NOW), {"holds": True, "count": None, "checked_h": 5.0, "why": None})
        self.config(resets=(False, 1, 70))
        self.assertEqual(usage.claude_resets(self.home / "claude.json", NOW)["holds"], False)
        for checked, valid in ((80, 10), (5, -1)):                                # 사흘 넘게 묵었거나 유효 기한이 지났다
            self.config(resets=(True, checked, valid))
            self.assertEqual(usage.claude_resets(self.home / "claude.json", NOW)["why"], "claude-resets-stale", (checked, valid))

    def run_usage(self, *args):
        return subprocess.run([sys.executable, "-I", str(SKILL / "scripts/usage.py"), "--now", NOW.isoformat(),
                               "--codex-home", str(self.home), *args], capture_output=True, text=True, encoding="utf-8", timeout=60)

    def test_cache_beats_the_status_line_and_the_usage_screen_beats_the_cache(self):
        """2026-11-29: 상태 줄 스크립트가 공식 값을 못 읽고 사흘 전 34%를 그리는 동안 실제는 66%였다."""
        self.config()
        (self.home / "status.txt").write_text("Opus | 10% | 5h -- | 7d 34% (2d18h)\n", "utf-8")
        data = json.loads(self.run_usage("--claude-json", str(self.home / "claude.json"), "--claude-screen", str(self.home / "status.txt")).stdout)
        self.assertEqual((data["claude"]["used"], data["fable"]["used"]), (66.0, 59.0))
        (self.home / "screen.txt").write_text(SCREEN, "utf-8")
        data = json.loads(self.run_usage("--claude-json", str(self.home / "claude.json"), "--claude-screen", str(self.home / "screen.txt")).stdout)
        self.assertEqual((data["claude"]["from"], data["fable"]["used"]), ("/usage 화면", 8.0))
        data = json.loads(self.run_usage("--claude-json", str(self.home / "none.json"), "--claude-screen", str(self.home / "status.txt")).stdout)
        self.assertEqual(data["claude"]["from"], "상태 줄")   # 캐시가 없을 때만 상태 줄

    def test_line_shows_values_ages_and_resets(self):
        self.config(resets=(True, 5, 40))
        Usage.rollout(self, "a", ("2026-01-10T00:00:00Z", Usage.week(self, 31, 73.5)))
        proc = self.run_usage("--claude-json", str(self.home / "claude.json"), "--line")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(),
                         "Claude 주간 66% 씀 · 34% 남음 · 리셋 2일 22시간 뒤 · Fable" " 59% (Claude Code 사용량 캐시, 30분 전 값)"
                         " · Claude Code 사용량 캐시 · 30분 전 값"
                         " | Codex 주간 31% 씀 · 69% 남음 · 리셋 3일 1시간 뒤 · Codex 세션 기록 · 3시간 전 값"
                         " | 리셋권 Claude 있음(장 수·채워지는 때 모름, 5시간 전 확인) · Codex 모름(--refresh 때만 읽음) (잰 시각 12:00)")

    def test_line_says_unknown_with_a_reason_instead_of_guessing(self):
        proc = self.run_usage("--claude-json", str(self.home / "none.json"), "--line")
        self.assertEqual(proc.stdout.strip(),
                         "Claude 주간 모름(Claude Code 사용량 캐시 없음) | Codex 주간 모름(Codex 세션 기록 없음)"
                         " | 리셋권 Claude 모름(사용자가 Settings > Usage에서 확인) · Codex 모름(--refresh 때만 읽음) (잰 시각 12:00)")
        self.assertNotIn(str(self.home), proc.stdout)
        self.config(five={"utilization": 12, "resets_at": (NOW + dt.timedelta(minutes=45)).isoformat()}, resets=(False, 1, 70))
        line = self.run_usage("--claude-json", str(self.home / "claude.json"), "--line").stdout
        self.assertIn("Claude 5시간 12% 씀 · 리셋 45분 뒤 · Claude Code 사용량 캐시 · 30분 전 값 | Claude 주간 66% 씀", line)
        self.assertIn("리셋권 Claude 없음(1시간 전 확인)", line)

    def fakes(self, claude_exit=0, codex_reply=None):
        """가짜 claude(-p /usage를 받으면 캐시를 새 값으로 쓴다)와 codex(app-server)."""
        bin_ = self.home / "bin"
        bin_.mkdir(exist_ok=True)
        fresh = json.loads((self.home / "claude.json").read_text("utf-8"))
        fresh["cachedUsageUtilization"]["fetchedAtMs"] = int(NOW.timestamp() * 1000)
        fresh["cachedUsageUtilization"]["utilization"]["seven_day"]["utilization"] = 79
        (self.home / "fresh.json").write_text(json.dumps(fresh), "utf-8")
        (bin_ / "claude").write_text(f"#!/bin/sh\necho \"$@\" >> '{self.home}/claude.calls'\npwd >> '{self.home}/claude.calls'\n"
                                     f"cp '{self.home}/fresh.json' '{self.home}/claude.json'\nexit {claude_exit}\n", "utf-8")
        reply = codex_reply if codex_reply is not None else {
            "accountId": "acct-9", "rateLimits": None,
            "rateLimitsByLimitId": {"codex": {"limitId": "codex", "primary": {"usedPercent": 35, "windowDurationMins": 10080,
                                                                              "resetsAt": int(NOW.timestamp() + 50 * 3600)}, "secondary": None,
                                              "credits": {"balance": "123"}}},
            "rateLimitResetCredits": {"availableCount": 2, "credits": [
                {"id": "RateLimitResetCredit_x", "status": "available", "expiresAt": int(NOW.timestamp() + 29 * 3600), "description": "grant-words"},
                {"id": "RateLimitResetCredit_y", "status": "available", "expiresAt": int(NOW.timestamp() + 60 * 3600)},
                {"id": "RateLimitResetCredit_z", "status": "used", "expiresAt": int(NOW.timestamp() + 1 * 3600)}]}}
        (bin_ / "codex").write_text("#!/usr/bin/env python3\nimport json, sys\n"
                                    "for line in sys.stdin:\n    m = json.loads(line)\n"
                                    "    if m.get('id') == 1: print(json.dumps({'id': 1, 'result': {}}), flush=True)\n"
                                    f"    if m.get('id') == 2: print(json.dumps({{'id': 2, 'result': {reply!r}}}), flush=True)\n", "utf-8")
        for name in ("claude", "codex"):
            (bin_ / name).chmod(0o755)
        return {**os.environ, "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}", "ANTHROPIC_API_KEY": "sk-should-not-reach"}

    def run_env(self, env, *args):
        return subprocess.run([sys.executable, "-I", str(SKILL / "scripts/usage.py"), "--now", NOW.isoformat(), "--codex-home", str(self.home),
                               "--claude-json", str(self.home / "claude.json"), *args], capture_output=True, text=True, encoding="utf-8", timeout=60, env=env)

    def test_refresh_asks_both_clis_for_the_value_now(self):
        self.config(fetched_h_ago=2)
        env = self.fakes()
        data = json.loads(self.run_env(env, "--refresh", "5").stdout)
        self.assertEqual((data["claude"]["used"], data["claude"]["age_h"]), (79.0, 0.0))
        calls = (self.home / "claude.calls").read_text().splitlines()
        self.assertEqual(calls[0], "-p /usage")              # 모델을 부르지 않는 명령 하나뿐
        self.assertNotEqual(calls[1], os.getcwd())          # 빈 임시 폴더에서 돈다
        self.assertEqual((data["codex"]["used"], data["codex"]["reset_h"], data["codex"]["age_h"], data["codex"]["from"]), (35.0, 50.0, 0.0, "codex app-server"))
        self.assertEqual(data["resets"]["codex"], {"holds": True, "count": 2, "first_expires_h": 29.0, "why": None})
        for secret in ("acct-9", "RateLimitResetCredit", "123", "grant-words"):
            self.assertNotIn(secret, json.dumps(data))      # 계정·잔액·리셋권 id는 옮기지 않는다
        line = self.run_env(env, "--refresh", "5", "--line").stdout
        self.assertIn("Codex 2장(채워지는 때 모름, 첫 만료 1일 5시간 뒤)", line)

    def test_refresh_only_when_the_kept_value_is_older(self):
        self.config(fetched_h_ago=0.05)                      # 3분 전에 받은 값
        Usage.rollout(self, "a", ("2026-01-10T02:58:00Z", Usage.week(self, 31, 73.5)))
        env = self.fakes()
        data = json.loads(self.run_env(env, "--refresh", "5").stdout)
        self.assertFalse((self.home / "claude.calls").exists())
        self.assertEqual((data["claude"]["used"], data["codex"]["from"]), (66.0, "Codex 세션 기록"))
        self.assertEqual(data["resets"]["codex"]["why"], "codex-resets-need-refresh")
        json.loads(self.run_env(env).stdout)                  # --refresh가 없으면 부르지 않는다
        self.assertFalse((self.home / "claude.calls").exists())

    def test_refresh_failure_keeps_the_kept_value_and_says_so(self):
        self.config(fetched_h_ago=0.5)
        Usage.rollout(self, "a", ("2026-01-10T00:00:00Z", Usage.week(self, 31, 73.5)))
        env = self.fakes(claude_exit=1, codex_reply={"rateLimits": None})
        (self.home / "fresh.json").write_text((self.home / "claude.json").read_text("utf-8"), "utf-8")   # 새 값을 쓰지 못했다
        data = json.loads(self.run_env(env, "--refresh", "0").stdout)
        self.assertEqual((data["claude"]["used"], data["claude"]["age_h"], data["codex"]["used"], data["codex"]["age_h"]), (66.0, 0.5, 31.0, 3.0))
        self.assertIn("claude-refresh-failed", data["notes"])
        self.assertIn("codex-refresh-failed", data["notes"])
        self.assertEqual(data["resets"]["codex"]["why"], "codex-refresh-failed")


class UsageStatusline(Base):
    """로컬 파일끼리 비교한다. 실제 HOME·CLI·계정은 쓰지 않는다."""

    config = UsageCache.config
    fakes = UsageCache.fakes
    run_env = UsageCache.run_env

    def status(self, minutes=3, week=24, five=7, **more):
        data = {"at": NOW.timestamp() - minutes * 60, "rate_limits": {
            "seven_day": {"used_percentage": week, "resets_at": NOW.timestamp() + 70 * 3600},
            "five_hour": {"used_percentage": five, "resets_at": NOW.timestamp() + 3 * 3600}}, **more}
        path = self.home / "status.json"
        path.write_text(json.dumps(data), "utf-8")
        return path

    def read(self, *args, env=None):
        proc = self.run_env(env or os.environ, "--statusline-file", str(self.home / "status.json"), *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        return json.loads(proc.stdout)

    def test_newer_status_file_wins_and_keeps_cached_fable(self):
        self.config(fetched_h_ago=0.5)
        self.status()
        data = self.read()
        self.assertEqual((data["claude"]["used"], data["claude"]["from"], data["claude"]["age_h"]),
                         (24, "Claude Code 상태 줄 파일", 0.05))
        self.assertEqual((data["claude_5h"]["used"], data["fable"]["used"], data["fable"]["age_h"]), (7, 59, 0.5))

    def test_newer_cache_wins_per_window(self):
        self.config(fetched_h_ago=0.01, five={"utilization": 12, "resets_at": (NOW + dt.timedelta(hours=2)).isoformat()})
        self.status()
        data = self.read()
        self.assertEqual((data["claude"]["used"], data["claude_5h"]["used"]), (66, 12))
        self.assertEqual(data["claude"]["from"], "Claude Code 사용량 캐시")

    def test_stale_local_values_are_empty_with_reasons(self):
        self.config(fetched_h_ago=1.01)
        self.status(minutes=60.01)
        data = self.read()
        self.assertEqual((data["claude"], data["claude_5h"], data["fable"]), (None, None, None))
        self.assertIn("claude-statusline-stale", data["notes"])
        self.assertIn("claude-cache-stale", data["notes"])

    def test_missing_broken_and_invalid_file_fall_back_without_error_details(self):
        self.config(fetched_h_ago=0.5)
        bad = [None, "{secret", "[]", '{"at": true, "rate_limits": {}}',
               json.dumps({"at": "NaN", "rate_limits": {}})]
        for raw in bad:
            if raw is not None:
                (self.home / "status.json").write_text(raw, "utf-8")
            data = self.read()
            self.assertEqual(data["claude"]["used"], 66)
            self.assertIn("claude-statusline-missing" if raw is None else "claude-statusline-unreadable", data["notes"])
            self.assertNotIn("secret", json.dumps(data))

    def test_iso_time_and_age_boundary_are_not_rounded_before_comparison(self):
        self.config(fetched_h_ago=0.001)
        self.status(minutes=0.04, at=(NOW - dt.timedelta(seconds=2.4)).isoformat())
        self.assertEqual(self.read()["claude"]["used"], 24)  # 2.4초와 3.6초도 구별한다
        for minutes, valid in ((60, True), (60.001, False)):
            self.status(minutes=minutes)
            got, why = usage.read_statusline(self.home / "status.json", NOW)
            self.assertEqual(got is not None, valid)
            self.assertEqual(why, None if valid else "claude-statusline-stale")

    def test_bad_windows_future_and_reset_are_not_invented(self):
        self.config(fetched_h_ago=0.5)
        self.status(minutes=-10)
        self.assertIn("claude-statusline-from-the-future", self.read()["notes"])
        for value in (True, -1, 101, float("nan"), float("inf"), "24"):
            self.status(week=value)
            data = self.read()
            self.assertEqual((data["claude"]["used"], data["claude_5h"]["used"]), (66, 7))
        self.status(rate_limits={"seven_day": {"used_percentage": 95, "resets_at": NOW.timestamp() - 1}})
        data = self.read()
        self.assertEqual(data["claude"]["used"], 66)
        self.assertIn("claude-statusline-window-reset-since-fetch", data["notes"])

    def test_file_path_default_environment_and_argument(self):
        self.config(fetched_h_ago=0.5)
        path = self.status()
        for env in ({**os.environ, "CHIEF_OF_STAFF_HOME": str(self.home)},
                    {**os.environ, "CHIEF_OF_STAFF_USAGE_FILE": str(path)}):
            if "CHIEF_OF_STAFF_HOME" in env:
                path.rename(self.home / "usage-statusline.json")
            proc = self.run_env(env)
            self.assertEqual(json.loads(proc.stdout)["claude"]["used"], 24, proc.stderr)
            if "CHIEF_OF_STAFF_HOME" in env:
                (self.home / "usage-statusline.json").rename(path)
        env = {**os.environ, "CHIEF_OF_STAFF_USAGE_FILE": str(self.home / "missing.json")}
        self.assertEqual(self.read(env=env)["claude"]["used"], 24)

    def test_refresh_skips_claude_if_either_local_source_is_fresh(self):
        for cache_age, file_minutes in ((2, 3), (0.05, 40)):
            self.config(fetched_h_ago=cache_age)
            self.status(minutes=file_minutes)
            env = self.fakes()
            self.read("--refresh", "5", env=env)
            self.assertFalse((self.home / "claude.calls").exists())
        self.config(fetched_h_ago=0.5)
        self.status(minutes=10)
        self.read("--refresh", "5", env=env)
        self.assertEqual((self.home / "claude.calls").read_text().splitlines()[0], "-p /usage")

    def test_refresh_threshold_does_not_revive_values_older_than_an_hour(self):
        self.config(fetched_h_ago=1.5)
        self.status(minutes=90)
        env = self.fakes()
        data = self.read("--refresh", "120", env=env)
        self.assertFalse((self.home / "claude.calls").exists())
        self.assertIsNone(data["claude"])

    def test_fresh_partial_file_avoids_refresh_without_inventing_weekly(self):
        self.status(rate_limits={"five_hour": {"used_percentage": 7, "resets_at": NOW.timestamp() + 3600}})
        self.config(fetched_h_ago=2)
        env = self.fakes()
        data = self.read("--refresh", "5", env=env)
        self.assertFalse((self.home / "claude.calls").exists())
        self.assertEqual((data["claude"], data["fable"], data["claude_5h"]["used"]), (None, None, 7))

    def test_line_shows_source_and_age_for_each_local_value(self):
        self.config(fetched_h_ago=0.5)
        self.status()
        proc = self.run_env(os.environ, "--statusline-file", str(self.home / "status.json"), "--line")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Claude 주간 24% 씀 · 76% 남음", proc.stdout)
        self.assertIn("Claude Code 상태 줄 파일 · 3분 전 값", proc.stdout)
        self.assertIn("Fable" " 59% (Claude Code 사용량 캐시, 30분 전 값)", proc.stdout)
        self.assertEqual(proc.stdout.count("\n"), 1)


@unittest.skipUnless(NODE, "Node가 있을 때 상태 줄 예시도 실행한다")
class StatuslineSnippet(Base):
    def run_snippet(self, payload, target=None):
        doc = (SKILL / "references/routing.md").read_text("utf-8")
        snippet = doc.split("<!-- usage-statusline-snippet -->\n```javascript\n")[1].split("\n```")[0]
        script = self.home / "wrapper.mjs"
        script.write_text('import { readFileSync } from "node:fs";\n'
                          'const input = readFileSync(0, "utf8");\n' + snippet + '\nprocess.stdout.write("status still renders\\n");\n')
        return subprocess.run([NODE, str(script)], input=payload, text=True, capture_output=True,
                              env={**os.environ, "CHIEF_OF_STAFF_USAGE_FILE": str(target or self.home / "usage.json")}, timeout=10)

    def test_saves_only_raw_rate_limits_and_throttles_across_processes(self):
        limits = {"seven_day": {"used_percentage": 24, "resets_at": 1900000000}, "unknown_future_field": {"x": 1}}
        proc = self.run_snippet(json.dumps({"rate_limits": limits, "secret": "not saved"}))
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "status still renders\n", ""))
        path = self.home / "usage.json"
        saved = path.read_bytes()
        data = json.loads(saved)
        self.assertEqual(set(data), {"at", "rate_limits"})
        self.assertEqual(data["rate_limits"], limits)
        self.assertGreater(data["at"], 0)
        self.run_snippet('{"rate_limits": {"seven_day": {"used_percentage": 90}}}')
        self.assertEqual(path.read_bytes(), saved)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(path.with_suffix(".json.tmp").exists())
        import time
        os.utime(path, (time.time() - 31,) * 2)
        self.run_snippet('{"rate_limits": {"new": true}}')
        self.assertEqual(json.loads(path.read_text())["rate_limits"], {"new": True})

    def test_missing_bad_input_or_write_failure_does_not_block_output(self):
        for payload in ("{broken", "{}", '{"rate_limits": null}', '{"rate_limits": []}'):
            proc = self.run_snippet(payload)
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "status still renders\n", ""))
            self.assertFalse((self.home / "usage.json").exists())
        blocked = self.home / "a-file"
        blocked.write_text("keep")
        proc = self.run_snippet('{"rate_limits": {"seven_day": {}}}', blocked / "usage.json")
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "status still renders\n", ""))
        self.assertEqual(blocked.read_text(), "keep")


class RoutingDocs(unittest.TestCase):
    def read(self, name):
        return (SKILL / name).read_text("utf-8")

    def test_skill_routes_before_every_launch(self):
        step3 = self.read("SKILL.md").split("### 3.")[1].split("### 4.")[0]
        for need in ("references/routing.md", "`usage.py`", "`route.py`", "brief의 `model`", "`보낼 곳: 없음`이나 `띄워도 되나: 아니오`면 띄우지 않는다",
                     "감으로 고르지 않는다", "하나씩 띄우고 그때마다 다시 잰다"):
            self.assertIn(need, step3)
        self.assertNotIn("동시에 띄운다", step3)
        self.assertIn("model:", self.read("assets/brief.md"))

    def test_router_args_go_into_the_command_exactly_once(self):
        """astra 리뷰: 예시 명령에도 같은 옵션이 있어 붙이면 두 번 들어가던 일."""
        launch = self.read("references/dispatch.md").split("## 띄우는 방법")[1].split("## 결과를 받으면")[0]
        self.assertIn('--kind claude --pane <pane id> -- -n "<프로젝트> · <하는 일>" --permission-mode auto <route.py가 낸 인자>\n', launch)
        self.assertIn("--kind codex --pane <pane id> -- <route.py가 낸 인자>\n", launch)
        self.assertNotRegex(launch, r"--model|--effort|workspace-write|--add-dir|model_reasoning_effort")
        self.assertNotRegex(launch, "bypassPermissions|dangerously|danger-full-access")
        self.assertIn("`보낼 곳: 없음`이나 `띄워도 되나: 아니오`", launch)

    def test_move_check_comes_before_the_old_result_is_renamed(self):
        resume = self.read("references/dispatch.md").split("## 이어 시키기")[1].split("## 치우기")[0]
        self.assertLess(resume.index("routing.md#도는-작업자-옮기기"), resume.index("result-1.md"))

    def test_only_the_user_spends_a_reset(self):
        doc = self.read("references/routing.md").split("## 리셋권")[1].split("## ")[0]
        for need in ("**사용자만 쓴다.**", "되돌릴 수 없다", "터미널에는 없다", "decisions.md", "묻지 않고 기다리거나", "독립 리뷰(`--other-eyes`)에는 묻지 않는다"):
            self.assertIn(need, doc)
        self.assertIn("**리셋권은 사용자만 쓴다.**", self.read("SKILL.md"))

    def test_moving_a_worker_has_conditions(self):
        doc = self.read("references/routing.md").split("## 도는 작업자 옮기기")[1]
        for need in ("일하는 도중에는 옮기지 않는다", "라운드 사이", "실행 시작", "--resume", "옛 세션을 닫을 때는 [치우기]",
                     "사용자가 직접 쓰는 세션은 건드리지 않는다"):
            self.assertIn(need, doc)

    def test_codex_worker_rules(self):
        doc = self.read("references/routing.md").split("## Codex 작업자")[1].split("## ")[0]
        for need in ("`-C <상태>/tasks/<id>/out`", "`--add-dir <상태>/tasks/<id>/out`", "`--approve-for-me`", "`-a on-request`",
                     "끄는 옵션은 쓰지 않는다", "대신 누르지 않고", "brief는 쓰지 못한다", "`--kind run`으로 인자를 받아"):
            self.assertIn(need, doc)
        launch = self.read("references/dispatch.md").split("## 띄우는 방법")[1].split("## 결과를 받으면")[0]
        for need in ("`<상태>/tasks/<id>/out/result.md`", "mkdir -p <상태>/tasks/<id>/out", "`codex <route.py가 낸 인자>`"):
            self.assertIn(need, launch)   # astra 리뷰: 손으로 띄울 때 권한 인자가 빠지던 일
        self.assertNotIn("codex-review", self.read("references/routing.md"))  # 비서실장이 리뷰 도구를 직접 부르지 않는다

    def test_eval_fixtures_use_the_fields_usage_py_writes(self):
        """astra 리뷰: fixture가 옛 필드 이름을 써서 값이 무시되던 일."""
        for path in sorted((SKILL / "evals/fixtures/routing").glob("usage-*.json")):
            data = json.loads(path.read_text("utf-8"))
            self.assertLessEqual(set(data), {"cli", "claude", "fable", "codex", "mem_free_pct", "swap_used_bytes", "notes"}, path.name)
            self.assertEqual(route.decide("scout", "mid", data, other_eyes=True)["provider"], "codex", path.name)
            self.assertIsNone(route.decide("scout", "mid", {**data, "cli": {"claude": True, "codex": False}}, other_eyes=True)["provider"])

    def test_rules_in_the_doc_say_when_codex_is_usable(self):
        rules = self.read("references/routing.md").split("모든 난이도(high 포함)에서")[1].split("## ")[0]
        self.assertIn("쓸 수 없는 공급자를 제외한다", rules)
        self.assertIn("다른 공급자를 쓸 수 없으면 띄우지 않는다", self.read("references/routing.md"))
        doc = self.read("references/routing.md")
        self.assertIn('grep -A1 -E "^[[:space:]]*Current week \\(all models\\)[[:space:]]*$" | grep -Eq "[0-9]% used[[:space:]]*$" && herdr agent send-keys', doc)
        check = doc.split("--lines 200 | ")[1].split(" && herdr agent send-keys")[0]   # 예시의 검사를 그대로 돌려 본다
        seen = lambda text: subprocess.run(check, shell=True, input=text, text=True).returncode == 0  # noqa: E731
        self.assertTrue(seen(SCREEN.replace("\x1b[38;2;1;2;3m", "").replace("\x1b[0m", "")))
        self.assertFalse(seen("Current week (all models) 예시에는 12% used가 보입니다\n"))
        self.assertFalse(seen("Current week를 읽는 방법입니다\n"))
        self.assertIn("--task <id> --workspace <작업 공간> --usage", doc)
        for need in ("`--not-model <만든 모델의 별칭>`", "`--workspace <작업 공간>`", "임시 폴더나 그 작업 공간 안", "보고판이 `내 차례`에 올린다"):
            self.assertIn(need, doc)

    def test_thresholds_in_the_doc_match_the_code(self):
        doc = self.read("references/routing.md")
        for text in (f"{route.OUT}% 이상 썼다", f"{route.TIGHT_USED}% 이상 썼다", f"{route.SPARE_AT_RESET}%도 못 쓴다",
                     f"초기화가 {route.NEAR_RESET_H}시간 안", f"초기화가 {route.LONG_RESET_H}시간 넘게", f"빈 메모리 {route.MEM_MIN_FREE}% 미만",
                     f"적어도 {route.MIN_ELAPSED_H}시간", f"{route.STALE_H}시간 넘게 묵은 값", f"{route.SNAPSHOT_MAX_MIN}분 넘게 지난"):
            self.assertIn(text, doc)

    def test_no_model_versions_in_the_skill(self):
        """모델 판 이름은 낡는다. 별칭과 설정의 기본 모델만 쓴다."""
        for path in SKILL.rglob("*"):
            if path.suffix in (".md", ".py", ".yaml", ".json"):
                self.assertIsNone(re.search(r"claude-[a-z]+-\d|gpt-\d|\b(?:fable|opus|sonnet|haiku) \d", path.read_text("utf-8"), re.I), path.name)


class ArtifactDecisions(Base):
    """HTML 주입·검사와 게시 훅의 회귀 시험. 네트워크나 게시 없음."""
    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(SKILL / "scripts/artifact_decisions.py"), *map(str, args)],
                              capture_output=True, text=True, timeout=30)

    def injected(self, page=None, decisions=None):
        page = page or '<!doctype html><html><head><title>Demo</title></head><body><section id="topic"><div>내용</div></section></body></html>'
        self.page = self.home / "page.html"
        self.data = self.home / "decisions.json"
        self.page.write_text(page, encoding="utf-8")
        self.data.write_text(json.dumps(decisions if decisions is not None else [
            {"id": "start", "question": "시작할까요?", "recommend": "예", "anchor": "topic"},
            {"id": "later", "question": "내일 할까요?"}], ensure_ascii=False), encoding="utf-8")
        p = self.cli("inject", self.page, "--decisions", self.data, "--name", "Demo")
        self.assertEqual(p.returncode, 0, p.stderr)
        return self.page.read_text("utf-8")

    def test_inject_count_anchor_and_idempotence(self):
        text = self.injected()
        self.assertEqual(text.count('data-decision-id="'), 2)
        self.assertIn('</div></section><!-- chief:decision-kit:start -->', text)
        self.assertEqual(self.cli("check", self.page).returncode, 0)
        self.assertEqual(self.cli("inject", self.page, "--decisions", self.data, "--name", "Demo").returncode, 0)
        self.assertEqual(self.page.read_text("utf-8"), text)

    def test_utf8_is_declared_before_inline_assets(self):
        text = self.injected()
        self.assertLess(text.index('<meta charset="utf-8">'), text.index('<style'))

    def test_required_parts_fail_closed(self):
        good = self.injected()
        for bad in (good.replace('<meta name="chief:decisions" content="2">', ''),
                    good.replace('content="2"', 'content="3"'),
                    good.replace('data-decision-action="예"', 'data-missing="예"', 1),
                    good.replace('data-decision-action="아니오"', 'data-missing="아니오"', 1),
                    good.replace('maxlength="500"', 'maxlength="900"', 1),
                    good.replace('data-decision-action="메모"', 'data-missing="메모"', 1),
                    good.replace('data-decision-id="later"', 'data-decision-id="start"'),
                    good.replace('시작할까요?', '다른 질문인가요?'),
                    good.replace('id="chief-decision-script"', 'id="missing-script"')):
            with self.subTest(bad=bad[:60]):
                self.page.write_text(bad, "utf-8")
                p = self.cli("check", self.page)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("inject", p.stderr)

    def test_zero_declaration_markers_and_reason(self):
        self.page = self.home / "page.html"
        for marker in ("정할 것", "결정 필요", "물을 것", "승인할까요"):
            self.page.write_text(f'<meta name="chief:decisions" content="0"><p>{marker}</p>', "utf-8")
            self.assertNotEqual(self.cli("check", self.page).returncode, 0)
        self.page.write_text('<meta name="chief:decisions" content="0"><meta name="chief:decisions-none" content="읽기 전용 인용 보고서"><p>결정 필요라는 인용</p>', "utf-8")
        self.assertEqual(self.cli("check", self.page).returncode, 0)
        self.page.write_text('<meta name="chief:decisions" content="0"><script>const s="정할 것";</script><p>완료 보고</p>', "utf-8")
        self.assertEqual(self.cli("check", self.page).returncode, 0)

    def test_bare_text_and_inert_template_cannot_hide_decisions(self):
        self.page = self.home / "bare.html"
        self.page.write_text('<meta name="chief:decisions" content="0">결정 필요', "utf-8")
        self.assertNotEqual(self.cli("check", self.page).returncode, 0)
        self.page.write_text('<template><meta name="chief:decisions" content="0"></template><p>보고서</p>', "utf-8")
        self.assertNotEqual(self.cli("check", self.page).returncode, 0)

    def test_output_file_preserves_original_and_updates_decision_set(self):
        first = self.injected()
        self.data.write_text('[{"id":"new","question":"새 질문?"}]', "utf-8")
        output = self.home / "published.html"
        p = self.cli("inject", self.page, "--decisions", self.data, "--name", "Demo", "--out", output)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.page.read_text("utf-8"), first)
        newer = output.read_text("utf-8")
        self.assertEqual(newer.count('data-decision-id="'), 1)
        self.assertNotIn('data-decision-id="start"', newer)
        self.assertEqual(self.cli("check", output).returncode, 0)

    def test_input_escaping_and_invalid_data(self):
        text = self.injected(decisions=[{"id": "safe", "question": '<script>bad()</script> & "?', "recommend": '<img src=x onerror=bad()>'}])
        self.assertIn('&lt;script&gt;bad()&lt;/script&gt;', text)
        self.assertNotIn('<img src=x', text)
        for data in ([{"id": "dup", "question": "?"}] * 2, [{"id": "bad id", "question": "?"}],
                     [{"id": "ok", "question": "?", "anchor": "absent"}], {"id": "wrong"}):
            self.data.write_text(json.dumps(data), "utf-8")
            before = self.page.read_text("utf-8")
            self.assertNotEqual(self.cli("inject", self.page, "--decisions", self.data, "--name", "Demo").returncode, 0)
            self.assertEqual(self.page.read_text("utf-8"), before)

    def hook(self, name="Artifact", **args):
        return subprocess.run([sys.executable, "-I", str(SKILL / "hooks/artifact_decisions_hook.py")],
                              input=json.dumps({"tool_name": name, "tool_input": args, "cwd": str(self.home)}),
                              capture_output=True, text=True, timeout=30)

    def test_hook_blocks_publish_and_passes_unrelated_calls(self):
        self.injected()
        self.assertEqual(self.hook(file_path="page.html").returncode, 0)
        self.page.write_text('<p>정할 것</p>', "utf-8")
        blocked = self.hook(action="publish", file_path="page.html")
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("inject", blocked.stderr)
        for args in ({"name": "Read", "file_path": "page.html"},
                     {"file_path": "page.html", "asset": True},
                     {"file_path": "page.html", "action": "list"},
                     {"file_path": "file.png"}):
            self.assertEqual(self.hook(**args).returncode, 0, args)
        self.assertEqual(self.hook(file_path="missing.html").returncode, 2)

    def test_script_uses_only_text_for_memos(self):
        js = (SKILL / "assets/decision-kit/decision-kit.js").read_text("utf-8")
        for unsafe in (".innerHTML", ".outerHTML", "insertAdjacentHTML", "eval(", "confirm(", "alert("):
            self.assertNotIn(unsafe, js)
        for required in ("textContent", "canSendToClaude", "sendToClaude", "anchorFor", "clipboard.writeText", "TextEncoder", "4096"):
            self.assertIn(required, js)


class ArtifactThemes(Base):
    cli = ArtifactDecisions.cli
    injected = ArtifactDecisions.injected
    hook = ArtifactDecisions.hook

    def theme(self):
        folder = Path.home() / ".claude"
        folder.mkdir()
        self.tokens = "/* demo-theme:v1 */\n:root { --demo-bg: #101010; color-scheme: dark; }\n@media (prefers-color-scheme: light) { :root:not([data-theme=\"dark\"]) { --demo-bg: #fafafa; } }\n:root[data-theme=\"light\"] { --demo-bg: #fafafa; }"
        (folder / "tokens.css").write_text(self.tokens, "utf-8")
        (folder / "cards.css").write_text(".chief-dk { --dk-bg: var(--demo-bg); }", "utf-8")
        self.config = folder / "artifact-theme.json"
        self.config.write_text(json.dumps({"tokens_file": "tokens.css", "marker": "demo-theme:v1",
                                           "card_css_file": "cards.css"}), "utf-8")

    def test_absent_theme_keeps_previous_output_and_checks(self):
        first = self.injected()
        self.assertNotIn("chief-artifact-theme", first)
        self.assertEqual(self.cli("check", self.page).returncode, 0)
        self.assertEqual(self.hook(file_path="page.html").returncode, 0)

    def test_theme_inject_cards_and_idempotence(self):
        self.theme()
        first = self.injected()
        self.assertIn(self.tokens, first)
        self.assertIn(".chief-dk { --dk-bg: var(--demo-bg); }", first)
        self.assertEqual(self.cli("check", self.page).returncode, 0)
        self.assertEqual(self.hook(file_path="page.html").returncode, 0)
        self.assertEqual(self.cli("inject", self.page, "--decisions", self.data, "--name", "Demo").returncode, 0)
        self.assertEqual(first, self.page.read_text("utf-8"))

    def test_missing_changed_and_inert_tokens_block_publish(self):
        self.theme()
        first = self.injected()
        for bad in (first.replace(self.tokens, ""), first.replace("#101010", "#202020"),
                    first.replace(self.tokens, "demo-theme:v1"),
                    first.replace(self.tokens, "/*\n" + self.tokens + "\n*/"),
                    first.replace('<style id="chief-artifact-theme">', '<style id="chief-artifact-theme" media="print">'),
                    first.replace('<style id="chief-artifact-theme">', '<template><style id="chief-artifact-theme">').replace(self.tokens + '</style>', self.tokens + '</style></template>'),
                    first.replace('<style id="chief-artifact-theme">', '<script type="text/plain">')):
            with self.subTest(source=bad[:40]):
                self.page.write_text(bad, "utf-8")
                self.assertEqual(self.cli("check", self.page).returncode, 1)
                blocked = self.hook(file_path="page.html")
                self.assertEqual(blocked.returncode, 2)
                self.assertIn("토큰 블록", blocked.stderr)

    def test_zero_decisions_still_require_tokens_and_explicit_config_works(self):
        self.theme()
        custom = self.config.with_name("custom.json")
        self.config.rename(custom)
        self.page = self.home / "zero.html"
        self.page.write_text('<meta name="chief:decisions" content="0">', "utf-8")
        self.assertEqual(self.cli("check", self.page).returncode, 0)
        self.assertEqual(self.cli("check", self.page, "--theme", custom).returncode, 1)
        self.page.write_text('<meta name="chief:decisions" content="0"><style>' + self.tokens + '</style>', "utf-8")
        self.assertEqual(self.cli("check", self.page, "--theme", custom).returncode, 0)

    def test_broken_config_fails_closed_without_writing_page(self):
        self.theme()
        first = self.injected()
        for value in ("{", "[]", '{}', '{"tokens_file":"absent.css","marker":"x"}'):
            self.config.write_text(value, "utf-8")
            self.assertEqual(self.cli("inject", self.page, "--decisions", self.data, "--name", "Demo").returncode, 1)
            self.assertEqual(self.page.read_text("utf-8"), first)
            self.assertEqual(self.hook(file_path="page.html").returncode, 2)

    def test_card_css_is_optional(self):
        self.theme()
        self.config.write_text(json.dumps({"tokens_file": "tokens.css", "marker": "demo-theme:v1"}), "utf-8")
        first = self.injected()
        self.assertIn(self.tokens, first)
        self.assertNotIn("--dk-bg: var(--demo-bg)", first)
        self.assertEqual(self.cli("check", self.page).returncode, 0)

    def strict(self, enabled=True):
        self.theme()
        data = json.loads(self.config.read_text())
        data["strict_colors"] = enabled
        self.config.write_text(json.dumps(data))
        self.page = self.home / "colors.html"

    def color_page(self, extra=""):
        return '<meta name="chief:decisions" content="0">\n<style>' + self.tokens + '</style>\n' + extra

    def test_strict_colors_defaults_off_and_explicit_false(self):
        for enabled in (None, False):
            if enabled is None:
                self.theme()
                self.page = self.home / "colors.html"
            else:
                data = json.loads(self.config.read_text())
                data["strict_colors"] = False
                self.config.write_text(json.dumps(data))
            self.page.write_text(self.color_page('<style>p { color: red; background:#f00 }</style>'))
            self.assertEqual(self.cli("check", self.page).returncode, 0)

    def test_strict_colors_blocks_style_and_inline_with_exact_lines(self):
        self.strict()
        source = self.color_page('<style>\np { color: #f00; border: 1px solid rebeccapurple; }\np { background: rgb(1, 2, 3); color: hsl(0 0% 1%) }\n</style>\n<p style="color: navy; background:rgba(1,2,3,.2)">x</p>')
        self.page.write_text(source)
        result = self.cli("check", self.page)
        self.assertEqual(result.returncode, 1)
        for value in ("#f00", "rebeccapurple", "rgb(1, 2, 3)", "hsl(0 0% 1%)", "navy", "rgba(1,2,3,.2)"):
            line = source[:source.index(value)].count("\n") + 1
            self.assertIn(f"{line}줄 {value}", result.stderr)
        self.assertEqual(self.hook(file_path=str(self.page)).returncode, 2)

    def test_strict_colors_allows_tokens_effects_svg_and_data_uri(self):
        self.strict()
        extra = '''<style>
#fff {color:var(--sv-text);background:color-mix(in oklab,var(--sv-accent) 42%,transparent)}
p {color:currentColor; background:inherit; border-color:transparent;
content:"red #abc"; background-image:url("data:image/svg+xml,<svg fill='red'/>" );}
/* color: red; */
</style><p style="color:var(--sv-text);width:12px">x</p>
<svg fill="red" style="color:blue"><style>path{fill:#fff}</style><path style="fill:purple"/></svg>'''
        self.page.write_text(self.color_page(extra))
        result = self.cli("check", self.page)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_strict_colors_mix_literals_and_encoded_inline_are_blocked(self):
        self.strict()
        self.page.write_text(self.color_page('<style>p{color:color-mix(in srgb,var(--sv-text),red)}</style><p style="color:&#114;ed">x</p>'))
        result = self.cli("check", self.page)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.count("줄 red"), 2)

    def test_strict_colors_inject_uses_host_mappings_and_recommendation(self):
        self.strict()
        self.page = self.home / "page.html"
        first = self.injected()
        self.assertEqual(self.cli("check", self.page).returncode, 0)
        self.assertNotIn("#f7f9fc", first)
        # Cosmetic recommendation marker must not alter question fingerprints.
        data = json.loads(self.data.read_text())
        data[0]["recommend"] = "아니오. 먼저 확인해요."
        self.data.write_text(json.dumps(data, ensure_ascii=False))
        result = self.cli("inject", self.page, "--decisions", self.data, "--name", "Demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('data-decision-action="아니오" data-decision-primary="true"', self.page.read_text())

    def test_strict_colors_setting_requires_boolean(self):
        self.strict()
        data = json.loads(self.config.read_text())
        data["strict_colors"] = "false"
        self.config.write_text(json.dumps(data))
        self.page.write_text(self.color_page())
        result = self.cli("check", self.page)
        self.assertEqual(result.returncode, 1)
        self.assertIn("boolean", result.stderr)



class ArtifactVisual(Base):
    """글 밀도 검사: 테마 설정의 visual 키가 있을 때만. 섹션마다 문단·문장·시각 요소·글자 수를 센다."""
    cli = ArtifactDecisions.cli
    injected = ArtifactDecisions.injected
    hook = ArtifactDecisions.hook
    theme = ArtifactThemes.theme
    SVG = '<svg viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'

    def visual(self, value=None):
        if not hasattr(self, "config"):
            self.theme()
        data = json.loads(self.config.read_text())
        data["visual"] = {"max_paragraph_sentences": 2, "max_paragraphs_per_section": 1,
                          "require_visual_per_section": True, "max_text_chars_per_visual": 600} if value is None else value
        self.config.write_text(json.dumps(data))
        self.page = self.home / "visual.html"

    def checked(self, body, head=""):
        self.page.write_text('<meta name="chief:decisions" content="0">' + head + '<style>' + self.tokens + '</style>\n' + body, "utf-8")
        return self.cli("check", self.page)

    def test_absent_visual_key_keeps_dense_pages_passing(self):
        self.theme()
        self.page = self.home / "visual.html"
        result = self.checked("<section><p>하나. 둘. 셋. 넷.</p><p>다섯.</p><p>여섯.</p></section>")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("글 밀도", result.stdout + result.stderr)

    def test_dense_section_reports_each_reason_on_one_line(self):
        self.visual()
        result = self.checked('<section id="plan"><h2>계획</h2><p>하나. 둘. 셋.</p><p>넷.</p><p>다섯.</p></section>'
                              '<section><h2>그림</h2>' + self.SVG + '<p>짧아요.</p></section>')
        self.assertEqual(result.returncode, 1)
        lines = [l for l in result.stderr.splitlines() if "글 밀도" in l]
        self.assertEqual(len(lines), 1, result.stderr)
        for part in ("#plan", "문단 3개(한도 1)", "1번째 문단 3문장(한도 2)", "시각 요소 없음", "첫 화면"):
            self.assertIn(part, lines[0])
        self.assertEqual(self.hook(file_path=str(self.page)).returncode, 2)

    def test_folded_labels_notes_kit_and_visual_text_are_not_counted(self):
        self.visual()
        long = "긴 근거 문장이에요. " * 40
        body = ('<section id="top"><p class="label">[ 요약 ]</p><p>[ Label ]</p>' + self.SVG +
                '<p>결론 한 줄. 두 번째 줄.</p><p class="note">출처: 로그.</p>'
                '<details><summary>근거</summary><p>' + long + '</p><p>더. 더. 더.</p><table><tr><td>x</td></tr></table></details>'
                '<div data-visual="tile"><p>42건. 지난주보다 늘었어요. 원인은 셋.</p></div></section>')
        result = self.checked(body)
        self.assertEqual(result.returncode, 0, result.stderr)
        # 결정 키트 섹션의 글은 세지 않는다
        self.page = self.home / "page.html"
        self.injected('<!doctype html><html><head><style>' + self.tokens + '</style></head><body>' + body.replace('id="top"', 'id="topic"') + '</body></html>')
        result = self.cli("check", self.page)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_visual_kinds_and_chars_per_visual(self):
        self.visual()
        words = "가" * 700
        for visual in ("<table><tr><td>1</td></tr></table>", "<canvas></canvas>", '<pre class="mermaid">graph LR; A-->B</pre>',
                       '<div data-visual="bars"><span>3</span></div>', self.SVG):
            with self.subTest(visual=visual):
                self.assertEqual(self.checked("<section>" + visual + "<ul><li>짧게</li></ul></section>").returncode, 0)
                result = self.checked("<section>" + visual + "<ul><li>" + words + "</li></ul></section>")
                self.assertEqual(result.returncode, 1)
                self.assertIn("글 70", result.stderr)
                self.assertIn("시각 요소 1개(한도 600자/개)", result.stderr)
        two = self.checked("<section>" + self.SVG + self.SVG + "<ul><li>" + words + "</li></ul></section>")
        self.assertEqual(two.returncode, 0, two.stderr)
        # 접힌 그림은 첫 화면 그림이 아니다
        folded = self.checked("<section><details><summary>그림</summary>" + self.SVG + "</details><p>짧아요.</p></section>")
        self.assertIn("시각 요소 없음", folded.stderr)

    def test_first_screen_is_checked_even_without_per_section_rule(self):
        self.visual({"require_visual_per_section": False})
        result = self.checked("<section id=a><p>짧아요.</p></section><section id=b><p>그림 없음.</p></section>")
        self.assertEqual(result.returncode, 1)
        self.assertIn("#a", result.stderr)
        self.assertIn("첫 화면", result.stderr)
        self.assertNotIn("#b", result.stderr)
        self.assertEqual(self.checked("<section>" + self.SVG + "</section><section><p>그림 없음.</p></section>").returncode, 0)

    def test_page_without_sections_is_one_section(self):
        self.visual()
        result = self.checked("<h1>제목</h1><p>하나. 둘. 셋.</p>")
        self.assertEqual(result.returncode, 1)
        self.assertIn("본문(섹션 없음)", result.stderr)
        self.assertEqual(self.checked("<h1>제목</h1>" + self.SVG + "<p>한 줄.</p>").returncode, 0)

    def test_page_opt_out_needs_reason_and_is_announced(self):
        self.visual()
        dense = "<section><p>하나. 둘. 셋.</p><p>넷.</p></section>"
        result = self.checked(dense, '<meta name="chief:visual" content="off · 카드 본문이 긴 대시보드">')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("글 밀도 검사 꺼짐: 카드 본문이 긴 대시보드", result.stdout)
        result = self.checked(dense, '<meta name="chief:visual" content="off">')
        self.assertEqual(result.returncode, 1)
        self.assertIn("까닭", result.stderr)
        # 설정이 없으면 표식은 무시하고 아무것도 찍지 않는다
        self.config.write_text(json.dumps({"tokens_file": "tokens.css", "marker": "demo-theme:v1"}))
        result = self.checked(dense, '<meta name="chief:visual" content="off">')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("글 밀도", result.stdout)

    def test_visual_setting_is_validated(self):
        for bad in ("on", [], {"max_paragraph_sentences": 0}, {"max_paragraph_sentences": "2"},
                    {"require_visual_per_section": 1}, {"max_paragraphs": 1}):
            with self.subTest(bad=bad):
                self.visual(bad)
                result = self.checked("<section>" + self.SVG + "</section>")
                self.assertEqual(result.returncode, 1)
                self.assertIn("visual", result.stderr)
        self.visual(True)   # true = 기본 한도
        self.assertEqual(self.checked("<section><p>하나. 둘. 셋.</p></section>").returncode, 1)
        self.visual(False)
        self.assertEqual(self.checked("<section><p>하나. 둘. 셋.</p></section>").returncode, 0)

CLEANUP = SKILL / "scripts" / "cleanup.py"
REPO = "example.com/acme/web"
SSH = "git" "@" "example.com"   # ssh 주소의 앞부분. 한 덩어리로 적으면 개인 주소 검사에 걸린다
# 실제 gh처럼 --repo의 저장소, --head, --state, --limit만큼만 돌려준다. --repo가 없으면 실패한다.
FAKE_GH = r'''import json, os, sys
fake, args = os.environ["GH_FAKE"], sys.argv[1:]
with open(os.path.join(fake, "calls.log"), "a") as log:
    log.write(" ".join(args) + "\n")
if os.path.exists(os.path.join(fake, "fail")):
    sys.exit("gh: not logged in")
def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default
if args[:1] == ["api"] and opt("--hostname") == "example.com" and "user" in args:
    print(open(os.path.join(fake, "user")).read().strip())
elif args[:2] == ["pr", "list"] and opt("--repo"):
    state = opt("--state", "open")
    if os.path.exists(os.path.join(fake, "raw-" + state)):
        print(open(os.path.join(fake, "raw-" + state)).read())
        sys.exit(0)
    rows = [p for p in json.load(open(os.path.join(fake, "prs.json")))
            if p["repo"] == opt("--repo") and p["headRefName"] == opt("--head") and state in ("all", p["state"].lower())]
    print(json.dumps([{k: p[k] for k in opt("--json").split(",")} for p in rows[:int(opt("--limit", "30"))]]))
else:
    sys.exit("gh: no repository or unknown command")
'''


# 임시 원격은 로컬 폴더라 호스트 주소가 없다. origin 주소를 묻는 두 명령만 호스트 주소로 답하고 나머지는 진짜 git이 한다.
FAKE_GIT = """#!/bin/sh
case " $* " in
  *" config --get-all remote.origin.url "*) cat "$GH_FAKE/origin-raw"; exit 0 ;;
  *" remote get-url --all origin "*) cat "$GH_FAKE/origin-eff"; exit 0 ;;
esac
exec "%s" "$@"
"""


class Cleanup(Base):
    """임시 저장소(원격·체크아웃·worktree)와 가짜 gh. 이 기계의 상태 폴더·로그인·네트워크를 쓰지 않는다."""

    def setUp(self):
        super().setUp()
        self.aux = Path(tempfile.mkdtemp(prefix="chief-clean-"))
        self.addCleanup(shutil.rmtree, self.aux, True)
        (self.aux / "bin").mkdir()
        (self.aux / "bin/gh").write_text(f"#!{sys.executable}\n{FAKE_GH}")
        (self.aux / "bin/gh").chmod(0o755)
        (self.aux / "bin/git").write_text(FAKE_GIT % shutil.which("git"))
        (self.aux / "bin/git").chmod(0o755)
        self.fake = self.aux / "gh"
        self.fake.mkdir()
        (self.fake / "user").write_text("me\n")
        for name in ("origin-raw", "origin-eff"):
            (self.fake / name).write_text(f"https://{REPO}.git\n")
        self.prs = []
        self.env = {**os.environ, "PATH": f"{self.aux / 'bin'}{os.pathsep}{os.environ['PATH']}", "GH_FAKE": str(self.fake),
                    "GH_REPO": "example.com/someone/else", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t"}
        self.origin, self.proj = self.aux / "origin.git", self.aux / "proj"
        (self.home / "worktrees").mkdir()
        (self.home / "tasks").mkdir()
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], env=self.env, check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.proj)], env=self.env, check=True, capture_output=True)
        self.git(self.proj, "checkout", "-q", "-b", "main")
        self.commit(self.proj, "README.md")
        self.git(self.proj, "push", "-q", "-u", "origin", "main")
        self.save_prs()

    def git(self, where, *args):
        return subprocess.run(["git", "-C", str(where), *args], env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, where, name):
        (Path(where) / name).write_text(name)
        self.git(where, "add", name)
        self.git(where, "commit", "-q", "-m", name)
        return self.git(where, "rev-parse", "HEAD")

    def save_prs(self):
        (self.fake / "prs.json").write_text(json.dumps(self.prs))

    def pr(self, branch, head, state="MERGED", author="me", repo=REPO, cross=False):
        n = len(self.prs) + 1
        self.prs.append({"repo": repo, "number": n, "state": state, "url": f"https://{repo}/pull/{n}", "headRefName": branch,
                         "headRefOid": head, "isCrossRepository": cross, "author": {"login": author}})
        self.save_prs()
        if repo == REPO and state == "MERGED" and n <= 9:   # 호스트가 PR마다 두는 refs/pull/N/head
            self.git(self.origin, "update-ref", f"refs/pull/{n}/head", head)
        return n

    def ship(self, tid, merged=True, upstream=True, closed="2026-01-16 머지됨", author="me", state=None):
        """worktree에서 커밋 하나를 올리고, merged면 main에 squash로 합친 뒤 MERGED인 PR을 가짜 gh에 넣는다."""
        wt, branch = self.home / "worktrees" / tid, f"chief/{tid}"
        self.git(self.proj, "worktree", "add", "-q", str(wt), "-b", branch, "main")
        head = self.commit(wt, f"{tid}.txt")
        self.git(wt, "push", "-q", *(["-u"] if upstream else []), "origin", branch)
        if merged:
            self.git(self.proj, "merge", "-q", "--squash", branch)
            self.git(self.proj, "commit", "-q", "-m", f"{tid} (#1)")
            self.git(self.proj, "push", "-q", "origin", "main")
        if merged or state:
            self.pr(branch, head, state or "MERGED", author)
        self.task(tid, DONE, kind="ship", workspace=f"{wt} (브랜치 {branch}, origin/main에서)", **({"closed": closed} if closed else {}))
        return wt, branch, head

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(CLEANUP), "--home", str(self.home), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)

    def on(self, base="main"):
        proc = self.cli("on", "--repo", self.proj, "--base", base, "--said", "닫힌 작업 폴더는 알아서 정리해")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def local(self):
        return self.git(self.proj, "branch", "--format=%(refname:short)").split()

    def remote(self):
        return self.git(self.origin, "branch", "--format=%(refname:short)").split()

    def skipped(self, out):
        return re.search(r"^== 건너뜀 \(\d+\)\n((?:  .*\n?)*)", out, re.M)[1]

    def inside(self):
        """스크립트를 불러와 판정과 지우기 사이에 상태를 바꿔 본다. 가짜 gh와 임시 저장소 환경은 그대로다."""
        import cleanup
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        return cleanup, cleanup.Judge(self.home)

    def test_merged_and_clean_is_listed_then_removed_with_one_decision_line(self):
        self.on()
        wt, branch, head = self.ship("pay-fix", upstream=False)
        listed = self.cli()
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertRegex(listed.stdout, r"== 정리 가능 \(1\)\n  - pay-fix · .*chief/pay-fix · 근거: PR https://example.com/acme/web/pull/1 MERGED head "
                         + head + r" · 지울 것: worktree, 로컬 브랜치 · 원격 브랜치 origin/chief/pay-fix은\(는\) 지우지 않음\(물어야 함\) · 묻지 않고: 켜짐")
        self.assertTrue(wt.is_dir())
        done = self.cli("--apply")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("정리함 1개 · 멈춤 0개 · 물어야 함 0개 · 건너뜀 0개 · 남은 원격 브랜치 1개(물어야 함)", done.stdout)
        self.assertFalse(wt.exists())
        self.assertNotIn(branch, self.local())
        self.assertIn(branch, self.remote())   # 원격 브랜치는 묻지 않고 지우지 않는다
        self.assertRegex(done.stdout, r"worktree remove \S+ → 종료 코드 0")
        self.assertIn(f"update-ref --no-deref -d refs/heads/chief/pay-fix {head} → 종료 코드 0", done.stdout)   # 판정한 커밋일 때만 지워지는 명령
        self.assertNotIn("push", done.stdout)
        self.assertNotIn("--force", done.stdout)
        self.assertTrue((self.home / "tasks/pay-fix/brief.md").is_file())
        self.assertTrue((self.home / "tasks/pay-fix/result.md").is_file())
        lines = [x for x in (self.home / "decisions.md").read_text("utf-8").splitlines() if "자동 정리(delete)" in x]
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^- \d{4}-\d\d-\d\d \d\d:\d\d acme-web/pay-fix 자동 정리\(delete\) \| 규칙: \d{4}-\d\d-\d\d \d\d:\d\d \| 대상: worktree \S+ · 브랜치 chief/pay-fix"
                         r" \| 근거: PR https://example.com/acme/web/pull/1 MERGED head " + head + " · 로컬 head " + head +
                         r" \| 결과: worktree 지움 · 로컬 브랜치 지움 · 원격 브랜치 origin/chief/pay-fix은 남김$")

    def test_pr_is_read_only_from_the_repository_origin_names(self):
        """PR을 읽는 저장소를 origin 주소로 고정한다. GH_REPO나 기본 저장소, 다른 저장소의 같은 이름 브랜치를 따르지 않는다."""
        self.on()
        wt, branch, _ = self.ship("pay-fix", merged=False, closed="2026-01-16")
        later = self.commit(wt, "local-only.txt")
        self.pr(branch, later, repo="example.com/someone/else")
        done = self.cli("--apply")
        self.assertIn("origin의 어느 브랜치에도 없는 커밋이 있음", self.skipped(done.stdout))
        self.assertTrue(wt.is_dir())
        calls = [x for x in (self.fake / "calls.log").read_text().splitlines() if x.startswith("pr list")]
        self.assertTrue(calls and all(f"--repo {REPO} --head {branch}" in x for x in calls), calls)

    def test_origin_that_does_not_name_one_repository_is_skipped(self):
        self.on()
        wt, _, _ = self.ship("pay-fix")
        good = f"https://{REPO}.git\n"
        for raw, eff in ((str(self.origin), good), (good * 2, good), (good, str(self.proj)), (good, "https://example.com/acme/other.git"),
                         (SSH + "/acme/web", good), ("https://example.com:443/web", good), (good, good * 2)):
            (self.fake / "origin-raw").write_text(raw)   # 설정에 적힌 값
            (self.fake / "origin-eff").write_text(eff)   # insteadOf까지 적용해 git이 실제로 읽는 곳
            done = self.cli("--apply")
            self.assertIn("어느 저장소의 PR을 볼지 모름", self.skipped(done.stdout), (raw, eff))
            self.assertTrue(wt.is_dir())
        (self.fake / "origin-raw").write_text(SSH + ":acme/web.git\n")   # 같은 저장소의 다른 표기는 된다
        (self.fake / "origin-eff").write_text("ssh://" + SSH + "/acme/web\n")
        self.assertIn("정리함 1개", self.cli("--apply").stdout)

    def test_off_by_default_nothing_is_removed_without_asking(self):
        wt, branch, _ = self.ship("pay-fix")
        self.assertIn("묻지 않고: 꺼짐", self.cli().stdout)
        done = self.cli("--apply")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("정리함 0개 · 멈춤 0개 · 물어야 함 1개", done.stdout)
        self.assertTrue(wt.is_dir())
        self.assertIn(branch, self.local())
        self.on()
        self.assertEqual(self.cli("off", "--repo", self.proj, "--said", "이제 꺼").returncode, 0)
        self.assertIn("물어야 함 1개", self.cli("--apply").stdout)
        notes = (self.home / "decisions.md").read_text("utf-8")
        self.assertIn('규칙 켬(cleanup) | 원문: "닫힌 작업 폴더는 알아서 정리해" | 기준 브랜치 main', notes)
        self.assertIn('규칙 끔(cleanup) | 원문: "이제 꺼"', notes)

    def test_broken_rule_file_means_off(self):
        self.on()
        wt, _, _ = self.ship("pay-fix")
        legacy = json.loads((self.home / "cleanup.json").read_text("utf-8"))
        for rule in legacy["repos"].values():
            rule["base"] = "refs/heads/main"   # 짧은 이름이 아니면 브랜치 이름과 견줄 수 없다
        for bad in ("{", '{"repos": {"relative": {}}}', '{"repos": {}, "extra": 1}', json.dumps(legacy)):
            (self.home / "cleanup.json").write_text(bad)
            done = self.cli("--apply")
            self.assertIn("모두 꺼진 것으로 본다", done.stdout, bad)
            self.assertIn("정리함 0개", done.stdout, bad)
            self.assertTrue(wt.is_dir())

    def test_base_branch_is_stored_by_its_short_name_and_must_exist(self):
        self.git(self.proj, "branch", "chief/base", "main")
        self.on("refs/heads/chief/base")
        rules = json.loads((self.home / "cleanup.json").read_text("utf-8"))["repos"]
        self.assertEqual([r["base"] for r in rules.values()], ["chief/base"])
        wt = self.home / "worktrees/base"
        self.git(self.proj, "worktree", "add", "-q", str(wt), "chief/base")
        self.git(wt, "push", "-q", "-u", "origin", "chief/base")
        self.task("base", DONE, kind="ship", workspace=str(wt), closed="2026-01-16")
        self.assertIn("브랜치 chief/base은(는) 기준 브랜치임", self.skipped(self.cli("--apply").stdout))
        self.assertTrue(wt.is_dir())
        # 대소문자를 가리지 않는 파일 시스템에서는 git이 철자가 다른 이름도 있다고 답한다. 원격에만 있는 이름도 로컬 브랜치를 지키지 못한다
        for bad in ("no-such-branch", "refs/tags/v1", "chief/BASE", "CHIEF/base", "origin/chief/base"):
            self.assertEqual(self.cli("on", "--repo", self.proj, "--base", bad, "--said", "켜").returncode, 2, bad)
        good = (self.home / "cleanup.json").read_text("utf-8")
        for old in ("origin/chief/base", "chief/BASE", "chief/gone"):   # 옛 판이 적었거나 그새 없어진 기준 브랜치
            (self.home / "cleanup.json").write_text(good.replace('"chief/base"', json.dumps(old)), "utf-8")
            done = self.cli("--apply")
            self.assertIn(f"켠 값의 기준 브랜치 {old}이(가) 지금 그 저장소의 로컬 브랜치 이름과 같지 않음", self.skipped(done.stdout), old)
            self.assertIn("정리함 0개", done.stdout, old)
            self.assertTrue(wt.is_dir())
            self.assertIn("chief/base", self.local())

    def test_uncommitted_and_untracked_changes_are_skipped(self):
        self.on()
        dirty, _, _ = self.ship("dirty")
        (dirty / "dirty.txt").write_text("고침")
        extra, _, _ = self.ship("extra")
        (extra / "notes.txt").write_text("새 파일")
        done = self.cli("--apply")
        self.assertIn("정리함 0개", done.stdout)
        self.assertEqual(self.skipped(done.stdout).count("커밋하지 않은 변경이 있음(1개)"), 2)
        self.assertTrue(dirty.is_dir() and extra.is_dir())
        self.assertEqual(sorted(self.local()), ["chief/dirty", "chief/extra", "main"])

    def test_edits_hidden_from_git_status_are_held(self):
        """assume-unchanged·skip-worktree 표시가 붙은 추적 파일의 수정은 git status에 안 나온다."""
        self.on()
        for tid, flag in (("assumed", "--assume-unchanged"), ("sparse", "--skip-worktree")):
            wt, _, _ = self.ship(tid)
            self.git(wt, "update-index", flag, f"{tid}.txt")
            (wt / f"{tid}.txt").write_text("커밋하지 않은 수정")
            self.assertEqual(self.git(wt, "status", "--porcelain"), "")
        done = self.cli("--apply")
        self.assertEqual(self.skipped(done.stdout).count("git status가 보지 않는 표시"), 2)
        self.assertIn("정리함 0개", done.stdout)
        self.assertEqual((self.home / "worktrees/assumed/assumed.txt").read_text(), "커밋하지 않은 수정")

    def test_commit_that_exists_only_locally_is_skipped(self):
        self.on()
        wt, branch, _ = self.ship("pay-fix")
        self.commit(wt, "later.txt")
        done = self.cli("--apply")
        self.assertIn("로컬에만 있는 커밋이 있음", self.skipped(done.stdout))
        self.assertTrue(wt.is_dir())
        self.assertIn(branch, self.local())

    def test_open_task_on_the_same_workspace_is_skipped(self):
        self.on()
        wt, _, _ = self.ship("pay-fix")
        self.task("pay-more", None, kind="ship", workspace=str(wt))
        done = self.cli("--apply")
        self.assertIn("닫히지 않은 작업 pay-more이(가) 이 작업 공간을 씀", self.skipped(done.stdout))
        self.assertTrue(wt.is_dir())

    def test_task_that_is_not_closed_is_skipped_even_when_its_pr_is_merged(self):
        """머지된 뒤 같은 작업 공간에서 이어 하는 작업의 산출물을 지우지 않는다."""
        self.on()
        wt, _, _ = self.ship("pay-fix", closed=None)
        done = self.cli("--apply")
        self.assertIn("닫히지 않은 작업 pay-fix이(가) 이 작업 공간을 씀", self.skipped(done.stdout))
        self.assertTrue(wt.is_dir())

    def test_only_the_exact_workspace_path_makes_a_task_the_owner(self):
        self.on()
        wt, _, _ = self.ship("example")
        brief = self.home / "tasks/example/brief.md"
        text = brief.read_text("utf-8")
        for other in ("/other/worktrees/example.v2", f"{self.home}/worktrees/elsewhere/../example-2", f"{self.home}/worktrees/example/../other",
                      f"{self.home}/worktrees/example/..", f'"{self.home}/worktrees/example old"', f"`{self.home}/worktrees/example 2`",
                      f"{self.home}/worktrees/example(v2)", f"{self.home}/worktrees/example,v2", f"({self.home}/worktrees/example)v2",
                      f'"{self.home}/worktrees/example'):
            brief.write_text(re.sub(r"^workspace: .*$", f"workspace: {other}", text, flags=re.M), "utf-8")
            self.assertIn("이 경로를 쓰는 작업 기록이 없음", self.skipped(self.cli("--apply").stdout), other)
            self.assertEqual(self.cli("--task", "example").returncode, 2, other)
        brief.write_text(text, "utf-8")
        self.task("loose", None, kind="ship", workspace=f"{self.home}/worktrees/other 와 worktrees/example")
        self.assertIn("열린 작업 loose의 workspace가 이 이름을 가리키는 듯함", self.skipped(self.cli("--apply").stdout))
        shutil.rmtree(self.home / "tasks/loose")
        # worktrees를 말하는데 그 아래의 절대 경로로 읽히지 않으면 어느 작업 공간인지 모르는 것이다
        for vague in ("worktrees/example (상대 경로로 적음)", "worktrees/./example", f"{self.home}/WORKTREES/Example", "../worktrees/example"):
            self.task("loose", None, kind="ship", workspace=vague)
            self.assertIn("어느 작업 공간을 쓰는지 모르는 작업이 있음(loose)", self.skipped(self.cli("--apply").stdout), vague)
            shutil.rmtree(self.home / "tasks/loose")
        for apart in ("메일 스레드 (읽기만 함)", "/somewhere/else (origin/main에서)"):   # 다른 곳에서 하는 열린 작업은 막지 않는다
            self.task("loose", None, kind="scout", workspace=apart)
            self.assertNotIn("모르는 작업", self.cli().stdout, apart)
            shutil.rmtree(self.home / "tasks/loose")
        for inside in (f'"{self.home}/worktrees/./example/results 2026"', f"`{self.home}/worktrees/example`에서 이어 함",
                       f"({self.home}/worktrees/elsewhere/../example/out)."):   # 따옴표 안의 공백, `./`와 `..`도 풀어서 견준다
            self.task("loose", None, kind="ship", workspace=inside)
            self.assertIn("닫히지 않은 작업 loose이(가) 이 작업 공간을 씀", self.skipped(self.cli("--apply").stdout), inside)
            shutil.rmtree(self.home / "tasks/loose")
        for unsure in (f"{self.home}/worktrees/other(v2)", f'"{self.home}/worktrees/other results', f"/somewhere/else)에서"):
            self.task("loose", None, kind="ship", workspace=unsure)   # 어디까지가 경로인지 모르는 열린 작업
            self.assertIn("어느 작업 공간을 쓰는지 모르는 작업이 있음(loose)", self.skipped(self.cli("--apply").stdout), unsure)
            shutil.rmtree(self.home / "tasks/loose")
        self.assertTrue(wt.is_dir())
        self.assertIn("정리함 1개", self.cli("--apply").stdout)

    def test_unreadable_or_missing_brief_removes_nothing(self):
        self.on()
        wt, _, _ = self.ship("pay-fix")
        (self.home / "tasks/broken/brief.md").mkdir(parents=True)
        self.assertIn("어느 작업 공간을 쓰는지 모르는 작업이 있음(broken)", self.skipped(self.cli("--apply").stdout))
        shutil.rmtree(self.home / "tasks/broken")
        sharer = self.task("pay-more", None, kind="ship", workspace=str(wt))   # 같은 작업 공간을 쓰는 열린 작업
        (sharer / "brief.md").write_text("project: acme-web\n", "utf-8")       # brief가 잘려 workspace가 사라짐
        self.assertIn("어느 작업 공간을 쓰는지 모르는 작업이 있음(pay-more)", self.skipped(self.cli("--apply").stdout))
        (sharer / "brief.md").unlink()                                          # brief가 통째로 없어짐
        done = self.cli("--apply")
        self.assertIn("어느 작업 공간을 쓰는지 모르는 작업이 있음(pay-more)", self.skipped(done.stdout))
        self.assertIn("정리함 0개", done.stdout)
        self.assertTrue(wt.is_dir())
        (sharer / "brief.md").write_text("project: acme-web\nclosed: 2026-01-17 접음\n", "utf-8")   # 닫힌 작업은 workspace가 없어도 막지 않는다
        self.assertIn("정리함 1개", self.cli("--apply").stdout)

    def test_open_pr_and_other_authors_are_skipped(self):
        self.on()
        theirs, _, _ = self.ship("theirs", author="someone")
        again, branch, head = self.ship("again")
        for _ in range(100):   # 열린 PR이 닫힌 PR 100개 뒤에 있어도 놓치지 않는다
            self.pr(branch, head, "CLOSED")
        self.pr(branch, head, "OPEN")
        out = self.skipped(self.cli("--apply").stdout)
        self.assertIn("PR 작성자(someone)가 gh 사용자(me)와 다름", out)
        self.assertIn(f"같은 브랜치의 열린 PR이 있음: {self.prs[-1]['url']}", out)
        self.assertTrue(theirs.is_dir() and again.is_dir())

    def test_pr_list_that_may_be_cut_off_is_not_trusted(self):
        self.on()
        wt, branch, head = self.ship("pay-fix")
        for _ in range(100):
            self.pr(branch, head)
        self.assertIn("merged PR이 100개 이상이라 다 읽지 못함", self.skipped(self.cli("--apply").stdout))
        self.assertTrue(wt.is_dir())

    def test_malformed_gh_answers_never_qualify_a_branch(self):
        """JSON으로는 읽히지만 틀에 어긋난 응답. headRefOid가 'HEAD'면 git이 로컬 HEAD로 풀어 조상 검사를 통과시킨다."""
        self.on()
        wt, branch, head = self.ship("pay-fix")
        self.commit(wt, "local-only.txt")
        good = {"number": 1, "state": "MERGED", "url": "https://example.com/acme/web/pull/1", "headRefName": branch,
                "headRefOid": head, "isCrossRepository": False, "author": {"login": "me"}}
        later = self.git(wt, "rev-parse", "HEAD")
        (self.fake / "raw-open").write_text("[]")
        for bad in ({}, [{**good, "headRefOid": "HEAD"}], [{**good, "headRefOid": head[:12]}], [{**good, "isCrossRepository": None}],
                    [{**good, "state": "merged"}], [{**good, "headRefName": "chief/other"}], [{**good, "number": "1"}], [None],
                    [{**good, "number": -1, "url": "", "headRefOid": later}], [{**good, "url": "https://example.com/acme/other/pull/1"}]):
            (self.fake / "raw-merged").write_text(json.dumps(bad))
            (self.fake / "calls.log").write_text("")
            done = self.cli("--apply")
            self.assertIn("머지된 PR을 읽지 못함: gh 출력이 틀에 맞지 않음", self.skipped(done.stdout), bad)
            self.assertIn("--state merged", (self.fake / "calls.log").read_text())
            self.assertTrue(wt.is_dir())
            self.assertIn(branch, self.local())

    def test_pr_head_must_match_what_origin_itself_keeps_for_that_pr(self):
        """gh가 틀에 맞는 답으로 로컬에만 있는 커밋을 PR head라고 해도, origin의 refs/pull/N/head와 다르면 믿지 않는다."""
        self.on()
        wt, branch, head = self.ship("pay-fix")
        later = self.commit(wt, "local-only.txt")
        self.prs[0]["headRefOid"] = later
        self.save_prs()
        done = self.cli("--apply")
        self.assertIn("origin의 refs/pull/1/head가 PR head와 같은지 확인하지 못함", self.skipped(done.stdout))
        self.assertTrue(wt.is_dir())
        self.assertEqual(self.git(self.proj, "rev-parse", branch), later)

    def test_rewritten_local_history_is_not_proof(self):
        """grafts나 replace로 로컬의 커밋 계보를 바꿔도 로컬에만 있는 커밋이 PR head의 조상이 되지 않는다."""
        self.on()
        wt, branch, head = self.ship("pay-fix")
        later = self.commit(wt, "local-only.txt")
        graft = self.aux / "grafts"
        graft.write_text(f"{head} {later}\n")
        self.env["GIT_GRAFT_FILE"] = str(graft)
        self.assertIn("로컬에만 있는 커밋이 있음", self.skipped(self.cli("--apply").stdout))
        del self.env["GIT_GRAFT_FILE"]
        self.git(self.proj, "replace", "--graft", head, later)
        self.assertIn("로컬에만 있는 커밋이 있음", self.skipped(self.cli("--apply").stdout))
        self.assertTrue(wt.is_dir())
        self.assertEqual(self.git(self.proj, "rev-parse", branch), later)

    def test_commits_and_work_kept_only_inside_the_worktree_are_held(self):
        """HEAD와 파일은 깨끗해도 worktree 전용 참조, 진행 중인 rebase, clean 필터나 ident가 가린 수정은 worktree와 함께 사라진다."""
        self.on()
        draft, _, head = self.ship("draft")
        only = self.git(draft, "commit-tree", "-p", head, "-m", "worktree 전용 참조에만 있는 커밋", f"{head}^{{tree}}")
        self.git(draft, "update-ref", "refs/worktree/draft", only)
        rebase, _, _ = self.ship("rebase")
        subprocess.run(["git", "-C", str(rebase), "rebase", "-q", "--exec", "false", "HEAD~1"], capture_output=True,
                       env={**self.env, "GIT_SEQUENCE_EDITOR": "true"})
        # git status는 크기가 같은 수정만 필터를 거쳐 견준다. 필터 이름이 git이 '속성 없음'을 적는 글과 같아도 가려내야 한다
        filtered, _, _ = self.ship("filtered")
        self.git(self.proj, "config", "filter.unspecified.clean", "tr X t")
        ident, branch, _ = self.ship("ident", merged=False, closed="2026-01-16 취소")
        (ident / "proof.txt").write_text("build=$Id$\n")
        self.git(ident, "add", "proof.txt")
        self.git(ident, "commit", "-q", "-m", "proof")
        self.git(ident, "push", "-q", "origin", branch)
        (self.proj / ".git/info").mkdir(exist_ok=True)
        (self.proj / ".git/info/attributes").write_text("filtered.txt filter=unspecified\nproof.txt ident\n")
        (filtered / "filtered.txt").write_text("filXered.XxX")
        (ident / "proof.txt").unlink()
        self.git(ident, "checkout", "--", "proof.txt")   # ident 속성이 $Id$를 blob 이름으로 펼친다
        stamp = re.fullmatch(r"build=\$Id: ([0-9a-f]{40,}) \$\n", (ident / "proof.txt").read_text())[1]
        (ident / "proof.txt").write_text(f"build=$Id: {'local result 127'.ljust(len(stamp), '.')} $\n")
        notes, _, _ = self.ship("notes")   # git notes merge가 충돌을 풀라고 둔 폴더. 색인 밖이라 git status에 없다
        held = Path(self.git(notes, "rev-parse", "--path-format=absolute", "--git-path", "NOTES_MERGE_WORKTREE"))
        held.mkdir()
        (held / "note").write_text("손으로 푸는 중")
        stamped, _, _ = self.ship("stamped")
        Path(self.git(stamped, "rev-parse", "--path-format=absolute", "--git-path", "tool.stamp")).write_text("")
        for wt in (draft, rebase, filtered, ident, notes, stamped):
            self.assertEqual(self.git(wt, "status", "--porcelain"), "")
        done = self.cli("--apply")
        out = self.skipped(done.stdout)
        self.assertIn("정리함 1개", done.stdout)
        self.assertFalse(stamped.exists())
        self.assertIn("진행 중인 git 작업이 있음(rebase-merge)", out)
        self.assertIn("진행 중인 git 작업이 있음(NOTES_MERGE_WORKTREE)", out)
        self.assertIn("이 worktree에만 있는 참조가 있음", out)
        self.assertEqual((held / "note").read_text(), "손으로 푸는 중")
        self.assertEqual(out.count("색인과 바이트가 다른 추적 파일이 있음(1개)"), 2)
        self.assertEqual(self.git(draft, "rev-parse", "refs/worktree/draft"), only)
        self.assertIn("local result 127", (ident / "proof.txt").read_text())

    def test_file_renamed_only_in_letter_case_is_held(self):
        """대소문자를 가리지 않는 파일 시스템에서는 git status가 철자만 바뀐 이름을 보여 주지 않는다."""
        self.on()
        wt, _, _ = self.ship("pay-fix")
        (wt / "pay-fix.txt").rename(wt / "Pay-Fix.TXT")
        hidden = self.git(wt, "status", "--porcelain") == ""
        done = self.cli("--apply")
        self.assertIn("정리함 0개", done.stdout)
        self.assertIn("색인과 바이트가 다른 추적 파일이 있음(1개)" if hidden else "커밋하지 않은 변경이 있음", self.skipped(done.stdout))
        self.assertIn("Pay-Fix.TXT", os.listdir(wt))

    def test_permission_change_hidden_by_inherited_setting_is_held(self):
        """core.fileMode=false를 물려받은 worktree에서는 git status가 실행 권한만 바꾼 것을 보여 주지 않는다."""
        self.on()
        wt, _, _ = self.ship("pay-fix")
        self.git(self.proj, "config", "core.fileMode", "false")
        (wt / "pay-fix.txt").chmod(0o755)
        self.assertEqual(self.git(wt, "status", "--porcelain"), "")
        done = self.cli("--apply")
        self.assertIn("정리함 0개", done.stdout)
        self.assertIn("색인과 바이트가 다른 추적 파일이 있음(1개)", self.skipped(done.stdout))
        self.assertTrue(os.access(wt / "pay-fix.txt", os.X_OK))

    def test_two_names_that_differ_only_in_letter_case_are_held(self):
        """core.ignoreCase=true인 저장소의 worktree가 대소문자를 가리는 볼륨에 있으면, 추적 파일과 철자만 다른 새 파일을 git status가 숨긴다."""
        cleanup, _ = self.inside()
        wt, _, _ = self.ship("pay-fix")
        self.assertEqual(cleanup.differing(str(wt)), 0)
        real = os.listdir
        with mock.patch.object(cleanup.os, "listdir", lambda folder: [*real(folder), b"PAY-FIX.txt"]):   # 이 볼륨이 못 만드는 이름을 목록에 넣는다
            self.assertEqual(cleanup.differing(str(wt)), 2)   # 그 폴더의 추적 파일(README.md, pay-fix.txt)을 모두 다른 것으로 센다

    def test_commits_kept_only_by_the_worktree_head_log_are_held(self):
        """커밋한 뒤 reset --hard로 되돌리면 파일과 HEAD는 깨끗하고, 그 커밋은 그 worktree의 ORIG_HEAD와 HEAD 기록(reflog)에만 남는다."""
        self.on()
        scout = self.home / "worktrees/scout"
        self.git(self.proj, "worktree", "add", "-q", "--detach", str(scout), "main")
        self.task("scout", DONE, kind="scout", workspace=str(scout), closed="2026-01-16 보고함")
        undone = self.commit(scout, "finding.txt")
        self.git(scout, "reset", "-q", "--hard", "HEAD~1")
        wt, branch, head = self.ship("redone")
        dropped = self.commit(wt, "extra.txt")
        self.git(wt, "reset", "-q", "--hard", head)
        os.remove(self.git(wt, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))   # HEAD 기록에만 남긴다
        moved, other, tip = self.ship("moved")   # 다른 곳에서 브랜치를 옮겼다 되돌림: 그 커밋은 브랜치 기록에만 남는다
        away = self.git(self.proj, "commit-tree", "-p", tip, "-m", "브랜치 기록에만 남는 커밋", f"{tip}^{{tree}}")
        self.git(self.proj, "update-ref", "-m", "옮김", f"refs/heads/{other}", away)
        self.git(self.proj, "update-ref", "-m", "되돌림", f"refs/heads/{other}", tip)
        self.assertNotIn(away, self.git(moved, "reflog", "show", "--format=%H", "HEAD"))
        aged = self.home / "worktrees/aged"   # 오래된 기록이 만료되면 그 커밋은 남은 항목의 '이전 값'에만 적혀 있다
        self.git(self.proj, "worktree", "add", "-q", "--detach", str(aged), "main")
        self.task("aged", DONE, kind="scout", workspace=str(aged), closed="2026-01-16 보고함")
        self.env["GIT_COMMITTER_DATE"] = "2020-01-01T00:00:00"   # 커밋은 오래전에, 원래 자리로 돌아온 것은 방금
        old = self.commit(aged, "old-finding.txt")
        del self.env["GIT_COMMITTER_DATE"]
        self.git(aged, "checkout", "-q", "--detach", "main")
        self.git(aged, "reflog", "expire", "HEAD")   # git gc가 평소에 하는 만료: 닿지 않는 커밋의 30일 넘은 줄을 지운다
        self.assertNotIn(old, self.git(aged, "reflog", "show", "--format=%H", "HEAD"))
        self.assertIn(old, Path(self.git(aged, "rev-parse", "--path-format=absolute", "--git-path", "logs/HEAD")).read_text())
        self.assertNotEqual(self.git(aged, "rev-parse", "ORIG_HEAD"), old)
        for tree in (scout, wt, moved, aged):
            self.assertEqual(self.git(tree, "status", "--porcelain"), "")
        done = self.cli("--apply")
        self.assertIn("정리함 0개", done.stdout)
        self.assertEqual(self.skipped(done.stdout).count("ORIG_HEAD에만 남은 커밋이 있음"), 4)
        self.assertTrue(scout.is_dir() and wt.is_dir() and moved.is_dir() and aged.is_dir())
        self.assertEqual(self.git(aged, "cat-file", "-t", old), "commit")
        self.assertIn(branch, self.local())
        self.assertEqual(self.git(scout, "rev-parse", "ORIG_HEAD"), undone)
        self.assertIn(dropped, self.git(wt, "reflog", "show", "--format=%H", "HEAD"))

    def test_paths_outside_and_non_chief_branches_are_skipped(self):
        self.on()
        outside = self.aux / "outside"
        self.git(self.proj, "worktree", "add", "-q", str(outside), "-b", "chief/outside", "main")
        (self.home / "worktrees/outside").symlink_to(outside)
        self.task("outside", DONE, kind="ship", workspace=str(self.home / "worktrees/outside"), closed="2026-01-16")
        wt = self.home / "worktrees/feature"
        self.git(self.proj, "worktree", "add", "-q", str(wt), "-b", "feature/x", "main")
        self.git(wt, "push", "-q", "-u", "origin", "feature/x")
        self.task("feature", DONE, kind="ship", workspace=str(wt), closed="2026-01-16")
        clone = self.home / "worktrees/clone"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(clone)], env=self.env, check=True, capture_output=True)
        self.task("clone", DONE, kind="ship", workspace=str(clone), closed="2026-01-16")
        (self.home / "worktrees/orphan").mkdir()
        done = self.cli("--apply")
        out = self.skipped(done.stdout)
        self.assertIn("정리함 0개 · 멈춤 0개 · 물어야 함 0개 · 건너뜀 4개", done.stdout)
        for why in ("worktrees/ 바로 아래 폴더가 아님", "브랜치 feature/x은(는) chief/로 시작하지 않음", "저장소 자체임", "이 경로를 쓰는 작업 기록이 없음"):
            self.assertIn(why, out)
        self.assertTrue(outside.is_dir() and clone.is_dir() and wt.is_dir())
        self.assertEqual(sorted(self.local()), ["chief/outside", "feature/x", "main"])

    def test_linked_worktrees_folder_is_refused(self):
        """worktrees/ 자체가 링크면 그 목적지 아래(사용자의 다른 worktree, tasks/)가 대상이 된다."""
        self.on()
        real = self.aux / "users-own"
        real.mkdir()
        wt = real / "pay-fix"
        self.git(self.proj, "worktree", "add", "-q", str(wt), "-b", "chief/pay-fix", "main")
        self.git(wt, "push", "-q", "-u", "origin", "chief/pay-fix")
        (self.home / "worktrees").rmdir()
        (self.home / "worktrees").symlink_to(real)
        self.task("pay-fix", DONE, kind="ship", workspace=str(self.home / "worktrees/pay-fix"), closed="2026-01-16")
        done = self.cli("--apply")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("링크다", done.stderr)
        self.assertTrue(wt.is_dir())
        cleanup, judge = self.inside()
        self.assertIn("바로 아래 폴더가 아님", judge.look("pay-fix")["why"])

    def test_gh_failure_and_unpushed_commits_are_skipped_with_the_reason(self):
        self.on()
        unpushed, _, _ = self.ship("unpushed", merged=False, closed="2026-01-16 취소")
        self.commit(unpushed, "local.txt")
        self.assertIn("머지된 PR이 없는데 지금 origin의 어느 브랜치에도 없는 커밋이 있음", self.skipped(self.cli("--apply").stdout))
        (self.fake / "fail").write_text("")
        self.assertIn("열린 PR을 읽지 못함: gh: not logged in", self.skipped(self.cli("--apply").stdout))
        self.assertTrue(unpushed.is_dir())
        self.assertEqual(sorted(self.remote()), ["chief/unpushed", "main"])

    def test_closed_task_without_pr_is_removed_when_its_commit_is_on_origin(self):
        self.on()
        dropped, branch, head = self.ship("dropped", merged=False, closed="2026-01-16 취소", state="CLOSED")
        scout = self.home / "worktrees/slow-api"
        self.git(self.proj, "worktree", "add", "-q", "--detach", str(scout), "main")
        self.task("slow-api", DONE, kind="scout", workspace=str(scout), closed="2026-01-16 보고함")
        done = self.cli("--apply")
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("정리함 2개", done.stdout)
        self.assertIn(f"update-ref --no-deref -d refs/heads/{branch} {head} → 종료 코드 0", done.stdout)
        self.assertFalse(dropped.exists() or scout.exists())
        self.assertEqual(self.local(), ["main"])
        self.assertIn(branch, self.remote())
        self.assertNotIn('[branch "chief/dropped"]', (self.proj / ".git/config").read_text())   # 추적 설정도 남기지 않는다

    def test_branch_description_written_by_the_user_is_kept(self):
        """git branch --edit-description으로 쓴 글은 branch.<이름>.description에만 있다. 추적 설정을 치우며 함께 지우지 않는다."""
        self.on()
        wt, branch, _ = self.ship("pay-fix")
        self.git(self.proj, "config", f"branch.{branch}.description", "커버레터 초안")
        self.git(self.proj, "config", f"branch.{branch}.rebase", "true")
        self.assertEqual(self.git(self.proj, "config", f"branch.{branch}.merge"), f"refs/heads/{branch}")
        self.assertIn("정리함 1개", self.cli("--apply").stdout)
        self.assertNotIn(branch, self.local())
        self.assertEqual(self.git(self.proj, "config", f"branch.{branch}.description"), "커버레터 초안")
        left = self.git(self.proj, "config", "--get-regexp", r"^branch\.chief/pay-fix\.")
        self.assertEqual(left, f"branch.{branch}.description 커버레터 초안")

    def test_stale_remote_tracking_ref_does_not_count_as_pushed(self):
        """원격 브랜치가 그새 지워졌으면 로컬의 origin/… 기록만으로 '원격에 있다'고 보지 않는다."""
        self.on()
        wt, branch, _ = self.ship("dropped", merged=False, closed="2026-01-16 취소")
        self.git(self.origin, "branch", "-D", branch)
        self.assertIn("origin의 어느 브랜치에도 없는 커밋이 있음", self.skipped(self.cli("--apply").stdout))
        self.assertTrue(wt.is_dir())

    def test_process_running_in_the_worktree_is_skipped(self):
        self.on()
        wt, _, _ = self.ship("pay-fix")
        worker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], cwd=wt)
        self.addCleanup(worker.wait)
        self.addCleanup(worker.kill)
        out = self.skipped(self.cli("--apply").stdout)
        self.assertIn("이 폴더에서 도는 프로세스가 있음(pid", out)
        self.assertIn(str(worker.pid), out)
        self.assertTrue(wt.is_dir())

    def test_process_list_that_is_unknown_or_partial_means_busy(self):
        cleanup, judge = self.inside()
        self.on()
        self.ship("pay-fix")
        with mock.patch.object(cleanup, "busy_dirs", return_value=None):
            verdict = judge.look("pay-fix")
        self.assertFalse(verdict["ok"])
        self.assertIn("확인하지 못함", verdict["why"])
        for answer in ((1, "p1\nfcwd\nn/", ""), (0, "p1\nfcwd\nn/\nlsof: garbage", ""), (0, "", ""), (None, "", "없음"),
                       (0, "p1\nfcwd\nn/\np22\nfcwd", ""), (0, "p1\nfcwd\nn/\np22\np23\nfcwd\nn/", "")):
            with mock.patch.object(cleanup, "run", return_value=answer):
                self.assertIsNone(cleanup.lsof_dirs(), answer)
        with mock.patch.object(cleanup, "run", return_value=(0, "p12\nfcwd\nn/tmp/x", "")):
            self.assertEqual(cleanup.lsof_dirs(), {"12": "/tmp/x"})
        proc = self.aux / "proc"
        (proc / "5").mkdir(parents=True)
        (proc / "5/cwd").symlink_to("/tmp/x")
        (proc / "6").mkdir()               # 볼 권한이 없는 프로세스는 빠진다(커널이 보여 주지 않는 것은 lsof에도 없다)
        (proc / "6").chmod(0)
        self.addCleanup((proc / "6").chmod, 0o700)
        self.assertEqual(cleanup.proc_dirs(proc), {"5": "/tmp/x"})
        (proc / "7").mkdir()               # 뜻밖의 오류(cwd가 링크가 아님)는 모르는 것이다
        (proc / "7/cwd").write_text("")
        self.assertIsNone(cleanup.proc_dirs(proc))

    def test_state_that_changes_after_the_verdict_stops_the_removal(self):
        """판정과 지우기 사이: HEAD가 움직임, 세션이 붙음, 꺼짐. 지우기 직전에 다시 읽어 멈춘다."""
        cleanup, judge = self.inside()
        self.on()
        wt, branch, head = self.ship("pay-fix")
        verdict = judge.look("pay-fix")
        self.assertTrue(verdict["ok"], verdict)
        worker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], cwd=wt)
        self.assertIn("도는 프로세스가 있음", cleanup.remove(judge, verdict, lambda _: None)[1])
        worker.kill()
        worker.wait()
        self.assertEqual(self.cli("off", "--repo", self.proj, "--said", "꺼").returncode, 0)
        self.assertIn("HEAD나 켠 값이 판정 때와 다름", cleanup.remove(judge, verdict, lambda _: None)[1])
        later = self.commit(wt, "after-verdict.txt")
        self.assertIn("지우기 직전에 다시 보니 달라짐: 로컬에만 있는 커밋이 있음", cleanup.remove(judge, verdict, lambda _: None)[1])
        self.assertTrue(wt.is_dir())
        self.assertEqual(self.git(self.proj, "rev-parse", branch), later)

    def test_branch_that_moves_during_removal_is_kept(self):
        """worktree를 지운 뒤 브랜치가 새 커밋으로 움직였으면 그 브랜치는 지워지지 않는다(판정한 커밋에 묶인 삭제)."""
        cleanup, judge = self.inside()
        self.on()
        wt, branch, head = self.ship("pay-fix")
        verdict = judge.look("pay-fix")
        newer = self.git(self.proj, "commit-tree", "-p", head, "-m", "판정 뒤에 생긴 커밋", f"{head}^{{tree}}")
        real = cleanup.git

        def racing(where, *args, **more):
            if args[:1] == ("update-ref",):
                self.git(self.proj, "update-ref", f"refs/heads/{branch}", newer)
            return real(where, *args, **more)
        with mock.patch.object(cleanup, "git", racing):
            done, stuck = cleanup.remove(judge, verdict, lambda _: None)
        self.assertEqual(done, ["worktree 지움"])
        self.assertIn("로컬 브랜치가 판정 뒤에 움직였거나", stuck)
        self.assertEqual(self.git(self.proj, "rev-parse", branch), newer)

    def test_branch_swapped_for_a_link_to_the_base_branch_does_not_delete_the_base(self):
        """지우기 직전에 그 브랜치가 같은 커밋의 기준 브랜치를 가리키는 심볼릭 ref로 바뀌어도 기준 브랜치는 남는다."""
        cleanup, judge = self.inside()
        self.on()
        wt = self.home / "worktrees/idle"
        self.git(self.proj, "worktree", "add", "-q", str(wt), "-b", "chief/idle", "main")
        self.task("idle", DONE, kind="ship", workspace=str(wt), closed="2026-01-16 접음")
        verdict = judge.look("idle")
        self.assertTrue(verdict["ok"], verdict)
        real = cleanup.git

        def racing(where, *args, **more):
            if args[:1] == ("update-ref",):
                self.git(self.proj, "symbolic-ref", "refs/heads/chief/idle", "refs/heads/main")
            return real(where, *args, **more)
        with mock.patch.object(cleanup, "git", racing):
            cleanup.remove(judge, verdict, lambda _: None)
        self.assertIn("main", self.local())
        self.assertEqual(self.git(self.proj, "rev-parse", "main"), verdict["head"])

    def test_remote_copy_that_disappears_after_the_verdict_stops_the_removal(self):
        """PR 없는 작업: 판정 뒤에 origin의 그 브랜치가 지워졌으면 마지막 로컬 사본을 지우지 않는다."""
        cleanup, judge = self.inside()
        self.on()
        wt, branch, head = self.ship("dropped", merged=False, closed="2026-01-16 취소")
        verdict = judge.look("dropped")
        self.assertTrue(verdict["ok"], verdict)
        self.git(self.origin, "branch", "-D", branch)
        self.git(self.proj, "fetch", "-q", "--prune", "origin")
        done, stuck = cleanup.remove(judge, verdict, lambda _: None)
        self.assertEqual(done, [])
        self.assertIn("origin의 어느 브랜치에도 없는 커밋이 있음", stuck)
        self.assertTrue(wt.is_dir())
        self.assertEqual(self.git(self.proj, "rev-parse", branch), head)

    def test_on_and_off_wait_for_each_other(self):
        """켜고 끄는 명령이 겹치면 한쪽의 끄기가 다른 쪽의 쓰기에 덮이지 않게 차례로 한다."""
        import fcntl
        held = os.open(self.home, os.O_RDONLY)
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            with self.assertRaises(subprocess.TimeoutExpired):
                subprocess.run([sys.executable, "-I", str(CLEANUP), "--home", str(self.home), "on", "--repo", str(self.proj), "--base", "main",
                                "--said", "켜"], capture_output=True, env=self.env, timeout=3)
            self.assertFalse((self.home / "cleanup.json").exists())
        finally:
            os.close(held)
        self.on()

    def test_unknown_branch_state_is_not_treated_as_detached(self):
        cleanup, judge = self.inside()
        self.on()
        self.ship("pay-fix")
        real = cleanup.git
        with mock.patch.object(cleanup, "git", lambda where, *a, **more: (128, "", "fatal") if a[:1] == ("symbolic-ref",) else real(where, *a, **more)):
            verdict = judge.look("pay-fix")
        self.assertFalse(verdict["ok"])
        self.assertIn("어느 브랜치인지 읽지 못함", verdict["why"])

    def test_dry_run_changes_nothing(self):
        self.on()
        self.ship("pay-fix")
        self.ship("dirty")[0].joinpath("x.txt").write_text("x")
        (self.fake / "calls.log").write_text("")

        def snapshot():
            files = {str(p): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else b"")
                     for root in (self.home, self.proj, self.origin) for p in root.rglob("*") if not p.is_symlink()}
            return files, self.git(self.proj, "for-each-ref"), self.git(self.origin, "for-each-ref"), self.git(self.proj, "worktree", "list")
        before = snapshot()
        proc = self.cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("정리 가능 1개(묻지 않고 1개, 물어야 함 0개) · 건너뜀 1개 · dry-run이라 아무것도 지우지 않았다", proc.stdout)
        self.assertEqual(before, snapshot())

    def test_task_and_max_limit_what_is_removed(self):
        self.on()
        trees = [self.ship(tid)[0] for tid in ("a-one", "b-two", "c-three")]
        only = self.cli("--apply", "--task", "b-two")
        self.assertIn("정리함 1개 · 멈춤 0개 · 물어야 함 0개 · 건너뜀 0개", only.stdout)
        self.assertEqual([t.exists() for t in trees], [True, False, True])
        capped = self.cli("--apply", "--max", "1")
        self.assertIn("정리함 1개 · 멈춤 0개 · 물어야 함 0개 · 미룸 1개 · 건너뜀 0개", capped.stdout)
        self.assertIn("이번에는 --max 1까지만 지움", capped.stdout)
        self.assertEqual([t.exists() for t in trees], [False, False, True])
        self.assertEqual(self.cli("--task", "nope").returncode, 2)

    def test_task_filter_is_checked_again_at_removal(self):
        """--task로 고른 뒤 brief가 바뀌어 다른 작업만 그 작업 공간을 쓰게 됐으면 지우지 않는다."""
        cleanup, _ = self.inside()
        self.on()
        wt, _, _ = self.ship("a-one")
        judge = cleanup.Judge(self.home, "a-one")
        verdict = judge.look("a-one")
        self.assertTrue(verdict["ok"], verdict)
        brief = self.home / "tasks/a-one/brief.md"
        brief.write_text(re.sub(r"^workspace: .*$", "workspace: /somewhere/else", brief.read_text("utf-8"), flags=re.M), "utf-8")
        self.task("b-two", DONE, kind="ship", workspace=str(wt), closed="2026-01-17", id="a-one")   # 양식 밖의 id 줄은 작업 이름이 아니다
        done, stuck = cleanup.remove(judge, verdict, lambda _: None)
        self.assertEqual(done, [])
        self.assertIn("작업 a-one이(가) 이 작업 공간을 쓰지 않음", stuck)
        self.assertTrue(wt.is_dir())
        self.assertTrue(cleanup.Judge(self.home, "b-two").look("a-one")["ok"])

    def test_removal_that_cannot_be_recorded_is_reported_and_stops(self):
        """지운 뒤에 decisions.md에 적지 못하면 무엇을 지웠는지 표준 오류에 남기고 더 지우지 않는다."""
        import argparse
        import contextlib
        import io
        cleanup, _ = self.inside()
        self.on()
        first, second = self.ship("a-one")[0], self.ship("b-two")[0]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cleanup, "note", side_effect=OSError("No space left on device")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cleanup.sweep(argparse.Namespace(task=None, apply=True, max=10), self.home, "2026-01-18 09:00")
        self.assertEqual(code, 1)
        self.assertFalse(first.exists())
        self.assertTrue(second.is_dir())
        for need in ("decisions.md에 적지 못함", "No space left on device", f"대상: worktree {first.resolve()}", "worktree 지움 · 로컬 브랜치 지움"):
            self.assertIn(need, err.getvalue(), need)
        self.assertIn("정리함 1개 · 멈춤 0개 · 물어야 함 0개 · 미룸 1개", out.getvalue())
        self.assertIn("기록을 남기지 못해 더 지우지 않음", out.getvalue())

    def test_refused_step_stops_that_workspace_and_goes_on(self):
        self.on()
        locked, branch, _ = self.ship("a-locked")
        self.git(self.proj, "worktree", "lock", str(locked))
        fine, _, _ = self.ship("b-fine")
        done = self.cli("--apply")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("정리함 1개 · 멈춤 1개", done.stdout)
        self.assertIn("멈춤: worktree 지우기가 거부됨", done.stdout)
        self.assertTrue(locked.is_dir())
        self.assertFalse(fine.exists())
        self.assertIn(branch, self.local())
        self.assertIn("결과: 지운 것 없음 · 멈춤: worktree 지우기가 거부됨", (self.home / "decisions.md").read_text("utf-8"))

    def test_missing_state_folder_is_an_error(self):
        proc = subprocess.run([sys.executable, "-I", str(CLEANUP), "--home", str(self.home / "nope"), "--apply"],
                              capture_output=True, text=True, encoding="utf-8", env=self.env)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("상태 폴더가 없음", proc.stderr)


class CleanupDocs(unittest.TestCase):
    def read(self, name):
        return (SKILL / name).read_text("utf-8")

    def test_skill_names_cleanup_paths_and_remaining_approvals(self):
        skill = self.read("SKILL.md")
        step6 = skill.split("### 6.")[1].split("### 7.")[0]
        self.assertIn("**매번** 묻는다", step6)
        for need in ("`cleanup.py`", "기본은 꺼짐", "references/dispatch.md#치우기", "로컬 브랜치"):
            self.assertIn(need, step6.splitlines()[1], need)
        step7 = skill.split("### 7.")[1].split("## 근거")[0]
        for need in ("scripts/cleanup.py", "`--apply`", "정리함 N개", "`close_idle.py --apply`", "닫음 N개", "조건 밖 세션", "원격 브랜치"):
            self.assertIn(need, step7, need)
        self.assertIn("`cleanup.py --apply`", skill.split("## 언제 쓰나")[0])

    def test_cleanup_rules_say_default_off_conditions_and_what_still_asks(self):
        rules = self.read("references/dispatch.md").split("## 치우기")[1]
        for need in ("기본은 꺼짐", "cleanup.py on --repo", "cleanup.py off --repo", "/cleanup.json`", "`MERGED`", "`headRefOid`", "`chief/`",
                     "기준 브랜치", "`tasks/<id>/`", "무시되는 파일", "조건 밖 세션의 닫기는 매번", "정리함 N개", "`--force`", "`decisions.md`",
                     "원격 브랜치는 지우지 않는다", "`git update-ref --no-deref -d", "모두 닫혔다", "`--repo`", "assume-unchanged", "누구나 켤 수 있다",
                     "`refs/pull/<번호>/head`", "clean 필터", "진행 중인", "마지막으로 HEAD를 읽은 뒤", "`ORIG_HEAD`", "reflog", "바이트",
                     "원격을 읽은 뒤", "로컬 브랜치의 이름 그대로", "이전 값", "대문자", "켠 값을 읽은 뒤", "표준 오류의 줄을 먼저",
                     "`FETCH_HEAD`", "`COMMIT_EDITMSG`", "실행 권한", "`description`"):
            self.assertIn(need, rules, need)

    def test_script_has_no_outward_or_forced_command(self):
        code = self.read("scripts/cleanup.py")
        for banned in ('"push"', '"--force', '"-D"', "rmtree", '"fetch"'):
            self.assertNotIn(banned, code, banned)
        self.assertIn('step("update-ref", "--no-deref", "-d", "refs/heads/" + branch, v["head"])', code)   # 지우는 명령에 판정한 커밋이 들어간다


RELIEF = SKILL / "scripts" / "disk_relief.py"
GIB = 2 ** 30
FAKE_RELIEF = r"""import json, sys, time
marker, disk, used, avail, rc, sleep = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), float(sys.argv[6])
open(marker, "a", encoding="utf-8").write(json.dumps(sys.argv[7:]) + "\n")
time.sleep(sleep)
json.dump({"used": used, "avail": avail}, open(disk, "w", encoding="utf-8"))
print("정리함 3개")
sys.exit(rc)
"""


class DiskRelief(Base):
    def setUp(self):
        super().setUp()
        self.disk = self.home / "fake-disk.json"
        self.marker = self.home / "ran.txt"
        self.helper = self.home / "fake_relief.py"
        self.helper.write_text(FAKE_RELIEF, "utf-8")

    def usage(self, used_gib, avail_gib):
        self.disk.write_text(json.dumps({"used": used_gib * GIB, "avail": avail_gib * GIB}), "utf-8")

    def on(self, used_gib=80, avail_gib=20, rc=0, sleep=0, extra=(), **more):
        """정리 명령을 켠다. 가짜 명령은 돈 흔적을 남기고 측정값을 (used, avail)로 바꾼다."""
        command = [sys.executable, "-I", str(self.helper), str(self.marker), str(self.disk), str(used_gib * GIB), str(avail_gib * GIB),
                   str(rc), str(sleep), *extra]
        (self.home / "disk-relief.json").write_text(json.dumps({"command": command, "said": "디스크가 차면 이걸로 정리해", **more}), "utf-8")

    def relief(self, *args):
        proc = subprocess.run([sys.executable, "-I", str(RELIEF), "--home", str(self.home), "--disk", str(self.disk), "--json", *args],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(proc.stderr, "")
        return proc.returncode, json.loads(proc.stdout)

    def runs(self):
        return self.marker.read_text("utf-8").splitlines() if self.marker.exists() else []

    def test_below_limit_allows_and_runs_nothing(self):
        self.usage(89, 11)
        self.on()
        code, out = self.relief("--apply")
        self.assertEqual((code, out["verdict"], out["ran"]), (0, "허용", None))
        self.assertEqual(self.runs(), [])

    def test_at_limit_without_config_holds_as_before(self):
        self.usage(90, 10)
        code, out = self.relief("--apply")
        self.assertEqual((code, out["verdict"]), (1, "보류"))
        self.assertIn("꺼져 있음", out["why"])
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["fake-disk.json", "fake_relief.py", "user-home"])   # 아무것도 만들지 않는다

    def test_without_apply_only_says_what_would_run(self):
        self.usage(93, 7)
        self.on()
        code, out = self.relief()
        self.assertEqual((code, out["verdict"], out["ran"]), (1, "보류", None))
        self.assertIn("--apply", out["why"])
        self.assertEqual(self.runs(), [])

    def test_apply_runs_once_then_measures_again(self):
        self.usage(93, 7)
        self.on(used_gib=88, avail_gib=12)
        code, out = self.relief("--apply")
        self.assertEqual((code, out["verdict"], out["ran"]["rc"]), (0, "허용", 0))
        self.assertEqual((round(out["before"]), round(out["after"])), (93, 88))
        self.assertIn("정리함 3개", out["ran"]["tail"])
        self.assertEqual(len(self.runs()), 1)

    def test_still_full_after_relief_holds_and_does_not_retry(self):
        self.usage(95, 5)
        self.on(used_gib=91, avail_gib=9)
        code, out = self.relief("--apply")
        self.assertEqual((code, out["verdict"]), (1, "보류"))
        self.assertIn("다시 잼 91%", out["why"])
        self.assertEqual(len(self.runs()), 1)

    def test_failed_command_is_reported_and_judged_by_the_new_measurement(self):
        self.usage(95, 5)
        self.on(used_gib=95, avail_gib=5, rc=3)
        code, out = self.relief("--apply")
        self.assertEqual((code, out["ran"]["rc"]), (1, 3))
        self.assertIn("종료 코드 3", out["why"])
        self.assertEqual(len(self.runs()), 1)

    def test_timeout_stops_the_command_and_holds(self):
        self.usage(95, 5)
        self.on(used_gib=80, avail_gib=20, sleep=20, timeout_s=1)
        code, out = self.relief("--apply")
        self.assertEqual((code, out["ran"]["rc"]), (1, None))
        self.assertIn("1초 안에 끝나지 않아", out["why"])
        self.assertEqual(len(self.runs()), 1)

    def test_missing_program_holds(self):
        self.usage(95, 5)
        (self.home / "disk-relief.json").write_text(json.dumps({"command": [str(self.home / "no-such-tool")], "said": "켜"}), "utf-8")
        code, out = self.relief("--apply")
        self.assertEqual(code, 1)
        self.assertIn("실행하지 못함", out["why"])

    def test_arguments_are_not_given_to_a_shell(self):
        self.usage(95, 5)
        bait = self.home / "made-by-shell"
        self.on(extra=[f"; touch {bait}", "$(touch " + str(bait) + ")"])
        self.relief("--apply")
        self.assertEqual(json.loads(self.runs()[0]), [f"; touch {bait}", "$(touch " + str(bait) + ")"])
        self.assertFalse(bait.exists())

    def test_broken_config_is_unknown_and_runs_nothing(self):
        good = {"command": [sys.executable, "-I", str(self.helper), str(self.marker), str(self.disk), "1", "9", "0", "0"], "said": "켜"}
        for bad in ("{", json.dumps([]), json.dumps({**good, "shell": True}), json.dumps({**good, "command": "rm -rf x"}),
                    json.dumps({**good, "command": []}), json.dumps({**good, "command": ["a", 3]}), json.dumps({**good, "said": " "}),
                    json.dumps({"command": good["command"]}), json.dumps({**good, "timeout_s": 0}), json.dumps({**good, "timeout_s": True})):
            with self.subTest(bad=bad[:60]):
                self.usage(95, 5)
                (self.home / "disk-relief.json").write_text(bad, "utf-8")
                code, out = self.relief("--apply")
                self.assertEqual((code, out["verdict"], out["ran"]), (2, "모름", None))
                self.assertEqual(self.runs(), [])

    def test_limit_comes_from_disk_json_and_a_broken_one_is_unknown(self):
        self.usage(92, 8)
        (self.home / "disk.json").write_text('{"limit_pct": 95}', "utf-8")
        self.assertEqual(self.relief("--apply")[0], 0)
        for bad in ("{", "{}", '{"limit_pct": "90"}', '{"limit_pct": 100}', '{"limit_pct": true}'):
            with self.subTest(bad=bad):
                (self.home / "disk.json").write_text(bad, "utf-8")
                self.on()
                self.assertEqual(self.relief("--apply")[0], 2)
        self.assertEqual(self.runs(), [])

    def test_unreadable_measurement_is_unknown(self):
        for bad in ("{", "[]", '{"used": 1}', '{"used": 0, "avail": 0}', '{"used": -1, "avail": 5}'):
            with self.subTest(bad=bad):
                self.disk.write_text(bad, "utf-8")
                self.on()
                self.assertEqual(self.relief("--apply")[0], 2)
        self.assertEqual(self.runs(), [])

    def test_shown_rate_is_floored_so_it_never_looks_like_the_limit(self):
        self.disk.write_text(json.dumps({"used": 8999, "avail": 1001}), "utf-8")   # 89.99%
        code, out = self.relief()
        self.assertEqual(code, 0)
        self.assertIn("디스크 89.9%", out["why"])

    def test_real_df_is_read(self):
        proc = subprocess.run([sys.executable, "-I", str(RELIEF), "--home", str(self.home), "--json"], capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
        out = json.loads(proc.stdout)
        self.assertIn(proc.returncode, (0, 1), out)
        self.assertTrue(0 < out["before"] < 100)
        self.assertIsNone(out["ran"])

    def test_text_output_ends_with_the_verdict_line(self):
        self.usage(93, 7)
        self.on(used_gib=88, avail_gib=12)
        proc = subprocess.run([sys.executable, "-I", str(RELIEF), "--home", str(self.home), "--disk", str(self.disk), "--apply"],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(proc.returncode, 0)
        self.assertRegex(proc.stdout.strip().splitlines()[-1], r"^디스크 판정: 허용 · 디스크 93% ≥ 한도 90% → 정리 명령 .+ 실행\(종료 코드 0, .+초\) → 다시 잼 88%\(한도 90%\)$")
        self.assertIn("  정리함 3개", proc.stdout)


class MemGuard(Base):
    def sample(self, *, free=52, swap="0.00M", processes=None):
        import mem_guard

        output = {
            "memory_pressure": f"System-wide memory free percentage: {free}%\n",
            "sysctl": f"vm.swapusage: total = 9216.00M  used = {swap}  free = 512.00M  (encrypted)\n",
            "ps": processes if processes is not None else (
                "1048576 /Applications/Aside.app/Contents/MacOS/Aside\n"
                "1572864 /Applications/Aside.app/Contents/Frameworks/Aside Helper.app/Contents/MacOS/Aside Helper\n"
                "786432 /Applications/Claude.app/Contents/MacOS/Claude\n"
                "524288 /tmp/mock/.local/share/claude/versions/2.1.0\n"
                "262144 /opt/bin/claude\n"
                "1048576 /opt/bin/codex\n"
                "1572864 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome\n"
                "524288 /Applications/Terminal.app/Contents/MacOS/Terminal\n"
                "200000 /usr/local/bin/alpha\n100000 /bin/beta\n50 /bin/gamma\n40 /bin/delta\n30 /bin/epsilon\n"
            ),
        }
        with mock.patch.object(mem_guard.sys, "platform", "darwin"), \
                mock.patch.object(mem_guard, "command", side_effect=lambda *args: output[Path(args[0]).name]), \
                mock.patch.object(mem_guard, "disk_free_bytes", return_value=25 * 1024**3):
            return mem_guard.measure()

    def test_levels_and_units(self):
        for free, swap, level in ((52, "0.00M", "괜찮음"), (25, "4095.99M", "괜찮음"),
                                  (52, "4096.00M", "주의"), (24, "0.00M", "주의"),
                                  (15, "7G", "주의"), (14, "0.00M", "위험"), (52, "8.00G", "위험")):
            with self.subTest(free=free, swap=swap):
                self.assertEqual(self.sample(free=free, swap=swap)["level"], level)
        sample = self.sample(swap="4096.00M")
        self.assertEqual(sample["swap_used_bytes"], 4 * 1024**3)
        self.assertEqual(sample["disk_free_bytes"], 25 * 1024**3)

    def test_app_bundles_rss_and_other_top_five(self):
        sample = self.sample()
        self.assertEqual(sample["apps"]["Aside"], {"rss_bytes": 5 * 1024**3 // 2, "processes": 2})
        self.assertEqual(sample["apps"]["claude CLI"], {"rss_bytes": 768 * 1024**2, "processes": 2})
        self.assertEqual(list(sample["other"]), ["Terminal", "alpha", "beta", "gamma", "delta"])
        self.assertEqual([item["name"] for item in sample["top"]], ["Aside", "Chrome", "codex"])

    def test_command_failure_or_unfamiliar_output(self):
        import mem_guard

        for args, key in (({"free": "??"}, "mem_free_pct"), ({"free": 101}, "mem_free_pct"),
                          ({"swap": "3 Q"}, "swap_used_bytes"), ({"processes": "unexpected"}, "apps")):
            with self.subTest(args=args):
                sample = self.sample(**args)
                self.assertIsNone(sample[key])
                self.assertEqual(sample["level"], "모름")
        for failure in (OSError("denied"), subprocess.TimeoutExpired("memory_pressure", 5)):
            with mock.patch.object(mem_guard.subprocess, "run", side_effect=failure):
                self.assertIsNone(mem_guard.command("memory_pressure", "-Q"))
        with mock.patch.object(mem_guard.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "42%")):
            self.assertIsNone(mem_guard.command("memory_pressure", "-Q"))

    def test_usage_snapshot_connects_live_signals_to_route(self):
        import mem_guard

        fake = {"Aside": {"rss_bytes": 2 * 1024**3, "processes": 2}}
        with mock.patch.object(mem_guard, "memory_signals", return_value=(60, 4 * 1024**3)), \
                mock.patch.object(mem_guard, "read_processes", return_value=fake):
            snapshot = mem_guard.launch_snapshot()
        result = route.decide("scout", "low", snapshot)
        self.assertIs(result["spawn"], False)
        self.assertIn("스왑 4 GiB", result["spawn_why"])
        self.assertIn("Aside", result["spawn_why"])

    def test_notify_only_on_upward_transitions_and_log_stays_bounded(self):
        import mem_guard

        log = self.home / "mem-guard.jsonl"
        samples = [self.sample(free=free) for free in (52, 24, 24, "?", 14, 14, 24, 14, 52, 24)]
        output = io.StringIO()
        with mock.patch.object(mem_guard, "measure", side_effect=samples), \
                mock.patch.object(mem_guard, "notify", return_value=True) as notify, \
                mock.patch.object(mem_guard, "LOG_MAX_BYTES", 3500), contextlib.redirect_stdout(output):
            for sample in samples:
                self.assertEqual(mem_guard.main(["measure", "--json", "--log", str(log), "--notify"]),
                                 2 if sample["level"] == "모름" else 0)
        self.assertEqual([call.args[0]["level"] for call in notify.call_args_list], ["주의", "위험", "위험", "주의"])
        self.assertEqual(len(output.getvalue().splitlines()), len(samples))
        self.assertLessEqual(log.stat().st_size, 3500)
        rows = [json.loads(row) for row in log.read_text("utf-8").splitlines()]
        self.assertEqual(rows[-1]["level"], "주의")
        self.assertLess(len(rows), len(samples))


class CloseIdle(Base):
    def setUp(self):
        super().setUp()
        os.environ.update(HERDR_ENV="1", HERDR_PANE_ID="wT:p7")
        (self.home / "tasks").mkdir()

    def agent(self, name="finished", pane="wT:p8", status="idle", hours=2):
        changed = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours) if hours is not None else None
        return {"name": name, "pane_id": pane, "tab_id": "wT:t1", "terminal_id": f"term_{pane}",
                "agent_status": status, "revision": 10, "state_change_seq": 20,
                "state_changed_at": changed.isoformat() if changed else None}

    def run_close(self, agents, *args, refresh=None):
        import close_idle

        listed = iter([agents, agents if refresh is None else refresh, agents])
        calls = []

        def fake(command, **kwargs):
            calls.append(command)
            match command[1:]:
                case ["pane", "current", "--current"]:
                    result = {"type": "pane_current", "pane": {"pane_id": "wT:p7"}}
                case ["agent", "list"]:
                    items = next(listed)
                    if items is None:
                        return subprocess.CompletedProcess(command, 1, "", "secret error")
                    result = {"type": "agent_list", "agents": items}
                case ["pane", "close", pane]:
                    result = {"type": "pane_closed", "pane_id": pane, "workspace_id": "wT"}
                case _:
                    self.fail(f"Unexpected command {command}")
            return subprocess.CompletedProcess(command, 0, json.dumps({"result": result}), "")

        output = io.StringIO()
        with mock.patch.object(close_idle.subprocess, "run", side_effect=fake), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = close_idle.main(["--home", str(self.home), *args])
        return code, output.getvalue(), [call for call in calls if call[1:3] == ["pane", "close"]]

    def test_only_apply_closes_checked_idle_and_records_it(self):
        self.task("finished-task", DONE, checked="yes", worker="herdr 세션 finished (wT:t1 · wT:p8)")
        agents = [self.agent()]
        code, out, closed = self.run_close(agents)
        self.assertEqual((code, closed), (0, []), out)
        self.assertIn("닫기 후보 finished-task", out)
        self.assertFalse((self.home / "decisions.md").exists())
        (self.home / "decisions.md").write_text("기존 기록", "utf-8")
        code, out, closed = self.run_close(agents, "--apply")
        self.assertEqual((code, closed), (0, [["herdr", "pane", "close", "wT:p8"]]), out)
        self.assertIn("닫음 1개", out)
        self.assertIn("기존 기록\n- ", (self.home / "decisions.md").read_text("utf-8"))
        self.assertRegex((self.home / "decisions.md").read_text("utf-8"), r"\d{4}-\d{2}-\d{2}T.*finished-task.*wT:p8.*idle")

    def test_incomplete_work_unowned_or_chief_are_never_closed(self):
        self.task("unchecked", DONE, worker="herdr finished wT:p8")
        self.task("working", DONE, checked="yes", worker="herdr running wT:p9")
        self.task("recent", DONE, checked="yes", worker="herdr recent wT:pA")
        self.task("chief", DONE, checked="yes", worker="herdr chief wT:p7")
        self.task("missing-time", DONE, checked="yes", worker="herdr missing wT:pC")
        self.task("missing-result", checked="yes", worker="herdr missing_result wT:pD")
        self.task("renamed", DONE, checked="yes", worker="herdr old_name wT:pE")
        agents = [self.agent(), self.agent("running", "wT:p9", "working"), self.agent("recent", "wT:pA", hours=.5),
                  self.agent("chief", "wT:p7"), self.agent("user", "wT:pB"), self.agent("missing", "wT:pC", hours=None),
                  self.agent("missing_result", "wT:pD"), self.agent("new_name", "wT:pE")]
        code, out, closed = self.run_close(agents, "--apply")
        self.assertEqual((code, closed), (0, []), out)
        for reason in ("checked 없음", "working", "1시간 이하", "호출자 pane", "연결된 brief 없음", "마지막 변화 시각 모름",
                       "result.md 없음", "세션 이름 불일치"):
            self.assertIn(reason, out)

    def test_herdr_failure_or_state_change_prevents_close(self):
        self.task("finished-task", DONE, checked="yes", worker="herdr finished wT:p8")
        code, out, closed = self.run_close(None, "--apply")
        self.assertEqual((code, closed), (2, []), out)
        self.assertNotIn("secret error", out)
        agent = self.agent()
        for changed in ({**agent, "agent_status": "working"}, {**agent, "state_change_seq": 21}):
            code, out, closed = self.run_close([agent], "--apply", refresh=[changed])
            self.assertEqual((code, closed), (0, []), out)
            self.assertIn("다시 확인", out)

    def test_max_limits_closes(self):
        self.task("task-a", DONE, checked="yes", worker="herdr finished wT:p8")
        self.task("task-b", DONE, checked="yes", worker="herdr other wT:p9")
        code, out, closed = self.run_close([self.agent(), self.agent("other", "wT:p9", "done")], "--apply", "--max", "1")
        self.assertEqual((code, len(closed)), (0, 1), out)
        self.assertIn("--max", out)


class DiskReliefDocs(unittest.TestCase):
    def read(self, name):
        return (SKILL / name).read_text("utf-8")

    def test_skill_runs_relief_before_making_a_workspace_and_names_the_exception(self):
        skill = self.read("SKILL.md")
        step3 = skill.split("### 3.")[1].split("### 4.")[0]
        for need in ("`disk_relief.py --apply`", "한 번 돌리고 다시 잰다", "`보류`·`모름`이면 만들지 않고", "references/dispatch.md#디스크가-찼을-때"):
            self.assertIn(need, step3, need)
        step6 = skill.split("### 6.")[1].split("### 7.")[0].splitlines()[1]
        for need in ("`disk_relief.py`", "삭제의 예외는 둘이다"):
            self.assertIn(need, step6, need)
        self.assertEqual(step6.count("기본은 꺼짐"), 2)
        self.assertIn("`disk_relief.py --apply`", skill.split("## 언제 쓰나")[0])

    def test_rules_say_default_off_once_and_what_the_skill_cannot_check(self):
        rules = self.read("references/dispatch.md").split("## 디스크가 찼을 때")[1]
        for need in ("기본은 꺼짐", "/disk-relief.json`", "`said`", '"command"', "/disk.json`", "**한 번만**", "셸을 거치지 않고", "검사하지 못한다",
                     "누구나 켤 수 있다", "`보류`·`모름`이면", "계획 출력", "이어 시키는 일은 판정하지 않는다", "종료 코드 0"):
            self.assertIn(need, rules, need)

    def test_script_deletes_nothing_itself_and_holds_no_personal_path(self):
        code = self.read("scripts/disk_relief.py")
        for banned in ("shell=True", "rmtree", "os.remove", "unlink", "os.system", "/Users/", "/Volumes/"):
            self.assertNotIn(banned, code, banned)
        for name in ("SKILL.md", "README.md", "references/dispatch.md"):
            self.assertNotIn("/Users/", self.read(name), name)


if __name__ == "__main__":
    unittest.main(verbosity=1)
