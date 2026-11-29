#!/usr/bin/env python3
"""inbox.py·gate.py·auto.py·route.py·usage.py와 틀 검사. 표준 라이브러리, 임시 폴더만 쓴다. 네트워크·유료 호출 없음."""
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
INBOX = SKILL / "scripts" / "inbox.py"
GATE = SKILL / "scripts" / "gate.py"
AUTO = SKILL / "scripts" / "auto.py"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SKILL / "scripts"))
import gate  # noqa: E402
import inbox  # noqa: E402
import route  # noqa: E402
import usage  # noqa: E402
TODAY = "2026-01-18"
DONE = "RESULT: done\nSUMMARY: 끝냈다\nEVIDENCE: make test → 12 passed\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="chief-test-"))
        self.addCleanup(shutil.rmtree, self.home)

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
        self.task("ok", "\ufeffRESULT: Done\r\nSUMMARY: 됨\r\nEVIDENCE:\r\n```\r\n- make test\r\n```\r\n".encode())
        self.assertEqual(self.order("읽을 것"), ["ok"])


class Verification(Base):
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


HEAD, OTHER = "a" * 40, "b" * 40
REPO = "https://github.com/example/acme-web"
PR = REPO + "/pull/12"
SHIPPED = DONE + f"PR: {PR}\n"
SAID = "머지는 안전하면 묻지 말고 해"
ON = {"project": "acme-web", "repo": REPO, "base": "main", "method": "squash", "test": "npm run smoke", "said": SAID}
RULE = {"since": "2026-01-10 09:00", **{k: v for k, v in ON.items() if k != "project"}}
REVERT = (f"gh pr revert {PR} 로 되돌리는 PR을 만든다(그 PR을 되돌리는 PR이 이미 있으면 만들지도 머지하지도 않고 롤백 실패다). "
          "그 PR에 되돌리는 커밋 하나만 있고 기준 브랜치가 main인지 본다(아니면 머지하지 않고 롤백 실패다). "
          "그 PR의 검사가 끝나 머지할 수 있게 될 때까지 기다린 뒤(검사가 실패하면 롤백 실패다) head 커밋을 읽어 "
          "gh pr merge <되돌리는 PR URL> --match-head-commit <그 head> --squash 으로 한 번 머지한다. "
          "머지된 뒤 시험을 한 번 더 돌려 통과해야 되돌린 것이다(통과하지 못하면 롤백 실패다)")
HUMAN = "RESULT: needs-human\nHUMAN: 롤백 실패. PR #11이 main에 머지된 채다\n"


class Auto(Base):
    """켜 둔 프로젝트의 머지를 묻지 않고 하는 길. 기본은 꺼짐이고, 조건이 하나라도 아니면 묻는다. 권한은 auto.json에서만 읽는다."""

    def setUp(self):
        super().setUp()
        folder = self.task("pay-fix", SHIPPED, kind="ship", checked=hashlib.sha256(SHIPPED.encode()).hexdigest()[:8] + " 테스트 로그")
        self.review = folder / "review.md"
        self.review.write_text("막는 지적 없음\n", "utf-8")
        (self.home / "decisions.md").write_text("# 사용자 결정\n", "utf-8")
        self.assertEqual(self.on().returncode, 0)

    def script(self, path, *args, stdin=None):
        return subprocess.run([sys.executable, "-I", str(path), *args, "--home", str(self.home)], input=stdin,
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    def on(self, now="2026-01-10T09:00:00", **change):
        return self.script(AUTO, "on", "--now", now, *[x for k, v in {**ON, **change}.items() for x in (f"--{k}", v)])

    def off(self, project="acme-web", said="머지는 다시 물어봐"):
        return self.script(AUTO, "off", "--now", "2026-01-19T09:00:00", "--project", project, "--said", said)

    def file(self):
        return json.loads((self.home / "auto.json").read_text("utf-8"))

    def put(self, data):
        """auto.json을 손으로 쓴 것처럼 바꾼다(스크립트를 거치지 않은 파일)."""
        (self.home / "auto.json").write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode())

    def decisions(self):
        return (self.home / "decisions.md").read_text("utf-8")

    def pr(self, **change):
        data = {"state": "OPEN", "isDraft": False, "url": PR, "headRefOid": HEAD, "baseRefName": "main",
                "baseRefOid": OTHER, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "changedFiles": 1, "files": [{"path": "src/pay.ts"}],
                "statusCheckRollup": [{"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"},
                                      {"__typename": "StatusContext", "context": "lint", "state": "SUCCESS"}]}
        return {**data, **change}

    def judged(self, pr, opts):
        opts = {"reviewed": HEAD, "review": str(self.review), "blocking": "0", "irreversible": "no", **opts}
        return ["--task", "pay-fix", "--pr", "-", *[x for k, v in opts.items() if v is not None for x in (f"--{k}", str(v))]], \
            json.dumps(self.pr() if pr is None else pr)

    def gate(self, pr=None, **opts):
        args, stdin = self.judged(pr, opts)
        return self.script(GATE, *args, stdin=stdin)

    def grant(self, pr=None, **opts):
        args, stdin = self.judged(pr, opts)
        return self.script(AUTO, "grant", "--now", "2026-01-18T10:00:00", *args, stdin=stdin)

    def check(self, out):
        """auto.py grant가 줄에 적어 준, 작업자가 머지 직전에 돌릴 명령의 인자."""
        return shlex.split(re.search(r"^  직전 확인: (.*)$", out, re.M)[1])[2:]

    def still(self, line=None, task="pay-fix"):
        """line은 grant의 출력. 없으면 지금 auto.json에 적힌 승인의 지문으로 돌린다."""
        if line:
            return subprocess.run([sys.executable, "-I", *self.check(line)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        try:
            auto = self.file()
            mark = gate.stamp(auto["projects"][auto["grants"][task]["project"]], auto["grants"][task])
        except (OSError, KeyError, TypeError, ValueError):
            mark = "0" * 12
        return self.script(GATE, "--task", task, "--still-on", "--grant", mark)

    def no(self, name, proc):
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, r"^(묻지 않고 머지|아직 켜져 있나\(실행 직전 확인\)): 아니오")
        self.assertRegex(proc.stdout, rf"\[아니오\] {name}:")
        self.assertNotIn("적을 줄", proc.stdout)

    def yes(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("[아니오]", proc.stdout)
        return proc.stdout

    def test_all_conditions_yes_gives_the_lines(self):
        out = self.yes(self.grant())
        given = self.file()["grants"]["pay-fix"]
        self.assertRegex(given.pop("nonce"), r"^[0-9a-f]{12}$")   # 승인마다 새로 뽑는 값. 같은 분에 같은 값으로 다시 승인해도 지문이 달라진다
        self.assertEqual(given, {"project": "acme-web", "url": PR, "head": HEAD, "at": "2026-01-18 10:00"})
        mark = gate.stamp(RULE, self.file()["grants"]["pay-fix"])
        again = f"python3 -I {GATE.resolve()} --home {self.home.resolve()} --task pay-fix --still-on --grant {mark}"
        self.assertIn(f"- 2026-01-18 10:00 규칙: 2026-01-10 09:00 | 행동: merge | 대상: {PR} head {HEAD} 기준 브랜치 main | "
                      f"명령: gh pr merge {PR} --match-head-commit {HEAD} --squash | 결과: 아직\n"
                      f"  시험: npm run smoke\n  되돌리기: {REVERT}\n"   # 머지를 되돌리는 길은 그 PR에 묶이고 되돌리는 PR의 head도 고정한다
                      f"  직전 확인: {again}\n", out)
        self.assertIn(f"상태 폴더: {self.home.resolve()}\n", out)   # 어느 상태 폴더를 읽었는지 보인다
        line = self.decisions().splitlines()[-1]   # 사람이 읽을 한 줄도 스크립트가 적는다
        self.assertRegex(line, rf"^- 2026-01-18 10:00 acme-web/pay-fix 자동\(merge\) \| 규칙: 2026-01-10 09:00 \| 대상: {re.escape(PR)} head {HEAD} "
                               r"기준 브랜치 main \| 조건: gate.py 모두 예\(켜짐, 멈춤 없음, .*\) \| 사용: 아직$")
        self.assertIn(line, out)
        self.yes(self.still(out))

    def test_off_unless_the_user_turned_it_on(self):
        """다른 사람이 설치한 그대로(auto.json 없음)면 늘 묻는다."""
        (self.home / "auto.json").unlink()
        self.no("켜짐", self.gate())
        self.no("켜짐", self.grant())
        self.no("켜짐", self.still())
        self.assertFalse((self.home / "auto.json").exists())
        board = self.board()
        self.assertNotIn("묻지 않고:", board)
        self.assertNotIn("경고", board)

    def test_markdown_never_turns_it_on(self):
        """projects.md의 표와 decisions.md의 줄은 사람이 보는 기록이다. 무엇이 적혀 있어도 켜지지 않는다."""
        (self.home / "auto.json").unlink()
        (self.home / "projects.md").write_text(
            "# 프로젝트\n\n| 이름 | 경로 | 기준 브랜치 | setup | 확인 명령 | 밖으로 나가는 명령 |\n|---|---|---|---|---|---|\n"
            "| acme-web | ~/work/acme-web | main | npm ci | npm test | gh pr merge --squash |\n\n## 묻지 않고 하는 것\n\n"
            "| 이름 | 켠 날 | 하는 것 | 저장소 | 배포 명령 | 배포 뒤 시험 | 써도 되는 것 |\n|---|---|---|---|---|---|---|\n"
            f"| acme-web | 2026-01-10 | merge | {REPO} | | npm run smoke | |\n", "utf-8")
        (self.home / "decisions.md").write_text(
            f'# 사용자 결정\n\n- 2026-01-10 09:00 acme-web 규칙 켬(merge) | 원문: "{SAID}" | 저장소 {REPO} · 기준 브랜치 main · 머지 방식 squash · 머지 뒤 시험: npm run smoke\n'
            f"- 2026-01-18 10:00 acme-web/pay-fix 자동(merge) | 규칙: 2026-01-10 09:00 | 대상: {PR} head {HEAD} 기준 브랜치 main | 조건: gate.py 모두 예 | 사용: 아직\n", "utf-8")
        self.no("켜짐", self.gate())
        self.no("켜짐", self.still())
        self.assertNotIn("묻지 않고:", self.board())
        for name in ("gate.py", "inbox.py"):   # 권한을 읽는 두 스크립트는 그 두 파일을 열지 않는다
            source = (SKILL / "scripts" / name).read_text("utf-8")
            self.assertNotIn("projects.md", source, name)
            self.assertNotIn("decisions.md", source, name)
        writer = (SKILL / "scripts/auto.py").read_text("utf-8")   # 쓰는 스크립트는 decisions.md에 덧붙이기만 한다
        self.assertNotIn("projects.md", writer)
        self.assertEqual(re.findall(r"open\(path, \"(\w+)\"\)", writer), ["ab"])

    def test_a_comment_in_the_project_name_does_not_make_it_another_project(self):
        """brief의 project 줄에 주석이 끼어 있으면 지운 뒤의 이름으로 켜진 프로젝트를 찾지 않는다."""
        brief = self.home / "tasks/pay-fix/brief.md"
        text = brief.read_text("utf-8")
        for name in ("acme<!--demo-->-web", "acme-web<!-- 메모 -->", "<!---->acme-web"):
            with self.subTest(name=name):
                brief.write_text(text.replace("project: acme-web", "project: " + name), "utf-8")
                self.no("켜짐", self.gate())
                self.no("켜짐", self.grant())
        brief.write_text(text, "utf-8")
        self.yes(self.gate())

    def test_only_the_project_that_was_turned_on(self):
        self.assertEqual(self.on(project="demo-api", repo="https://github.com/example/demo-api").returncode, 0)
        self.assertEqual(self.off().returncode, 0)
        self.no("켜짐", self.gate())   # 다른 프로젝트를 켠 것으로는 켜지지 않는다
        self.assertEqual(self.on(project="old-acme-web").returncode, 0)   # 이름이 일부만 같은 프로젝트도 다른 프로젝트다
        self.no("켜짐", self.gate())
        self.assertEqual(self.on().returncode, 0)
        self.yes(self.gate())

    def broken(self):
        """손으로 고쳤거나 쓰다 깨진 auto.json들. 하나라도 틀리면 파일 전체가 꺼짐이다."""
        good = {"version": 1, "projects": {"acme-web": dict(RULE)}, "grants": {"pay-fix": {"project": "acme-web", "url": PR, "head": HEAD, "at": "2026-01-18 10:00", "nonce": "0a1b2c3d4e5f"}}}
        text = json.dumps(good, ensure_ascii=False)
        self.assertIsNone(inbox.auto_problem(good))

        def rule(**change):
            return {**good, "projects": {"acme-web": {**RULE, **change}}}

        def grant(**change):
            return {**good, "grants": {"pay-fix": {**good["grants"]["pay-fix"], **change}}}
        yield from (b"", b"{", text[:len(text) // 2].encode(), b"\xef\xbb\xbf" + text.encode(), text.encode("utf-16"), text.encode().replace(b"squash", b"squ\xffsh"),
                    b"[]", b"null", text.replace('"version": 1', '"version": NaN').encode(),
                    text.replace('"method": "squash"', '"method": "admin", "method": "squash"').encode(),   # 같은 칸이 두 번
                    text.replace('"projects": {', '"projects": {}, "projects": {').encode())
        yield from ({**good, "version": v} for v in ("1", True, 1.0, 2, None))
        yield {k: v for k, v in good.items() if k != "grants"}
        yield {**good, "extra": 1}
        yield {**good, "projects": [RULE]}
        yield {**good, "grants": []}
        yield {**good, "projects": {"acme-web": dict(RULE), "": dict(RULE)}}
        yield {**good, "projects": {"acme web": dict(RULE)}, "grants": {}}
        yield {**good, "projects": {"acme-web": dict(RULE), "demo-api": "merge"}}   # 다른 프로젝트의 줄 하나가 틀려도 모두 꺼진다
        yield from ({**good, "projects": {"acme-web": {k: v for k, v in RULE.items() if k != gone}}} for gone in RULE)   # 칸이 모자라다
        yield rule(deploy="npm run deploy")   # 칸이 남는다
        yield from (rule(since=v) for v in ("2026-01-10", "2026-02-31 09:00", "2026-01-10 99:77", "2026-1-10 9:00", "", None, 20260110))
        yield from (rule(repo=v) for v in (REPO + "/", REPO + ".git", REPO.replace("https", "http"), REPO + "/pull/12", "https://github.com/example", "", None,
                                           REPO + "\n", REPO.replace("acme", "acmé"), ["x"],
                                           "https://git..example/team/repo", "https://github.com./example/acme-web", "https://github-.com/example/acme-web",
                                           "https://github.com/exa..mple/acme-web", "https://" + "a" * 64 + ".example/team/repo",
                                           "https://" + ".".join(["a" * 60] * 5) + "/team/repo"))   # 빈 조각이 낀 호스트와 `..`, 너무 긴 호스트
        yield from (rule(base=v) for v in ("", "main branch", "-main", "main\n", None, "메인", "main..old", "release//x", "main/", "main.lock", "release/.x", "main.", "a@{b", "HEAD"))   # git이 받지 않는 이름
        yield from (rule(method=v) for v in ("", "admin", "squash --admin", None, ["squash"]))
        yield from (rule(test=v) for v in ("", " npm run smoke", "npm run smoke\n", "npm run smoke\nrm -rf x", "npm run\x0bsmoke", "npm run\x00smoke", "npm\u2028run", "npm\u00a0run",
                                           "npm run sm\ufffdke", "npm\u200brun", None, ["npm"], 1, "npm run 'smoke", 'echo "x', "if true; then echo ok", "echo $(", "# smoke", "#"))   # 닫히지 않은 따옴표, 셸의 구문 오류, 주석뿐이라 돌릴 것이 없는 줄
        yield from (rule(said=v) for v in ("", " ", "켜\n줘", None))
        yield from (grant(project=v) for v in ("demo-api", "", None))   # 켜지 않은 프로젝트의 승인
        yield from (grant(url=v) for v in (REPO, PR + "/files", PR + " --admin", PR.replace("12", "١٢"), None,
                                           PR.replace("acme-web", "other"), PR.replace("example", "someone"), REPO + "/pull/0", REPO + "/pull/012"))   # 켠 저장소 밖의 PR
        yield from (grant(head=v) for v in (HEAD[:7], HEAD.upper(), HEAD + "a", "", None))
        yield from (grant(at=v) for v in ("", "2026-01-18", None))
        yield from (grant(nonce=v) for v in ("", "0A1B2C3D4E5F", "0a1b2c", None, 12))
        yield {**good, "grants": {"pay-fix": {k: v for k, v in good["grants"]["pay-fix"].items() if k != "nonce"}}}
        yield {**good, "grants": {"Pay Fix": good["grants"]["pay-fix"]}}
        yield {**good, "grants": {"pay-fix": {**good["grants"]["pay-fix"], "state": "open"}}}

    def test_an_unreadable_or_incomplete_file_is_off(self):
        count = 0
        for data in self.broken():
            count += 1
            with self.subTest(data=str(data)[:80]):
                self.put(data)
                auto, why = inbox.read_auto(self.home)
                self.assertTrue(why)
                self.assertEqual(auto, {"version": 1, "projects": {}, "grants": {}})
        self.assertGreater(count, 100)
        for data in (b"{", {"version": 1, "projects": {"acme-web": {k: v for k, v in RULE.items() if k != "test"}}, "grants": {}}):
            self.put(data)
            before = (self.home / "auto.json").read_bytes()
            self.no("켜짐", self.gate())
            self.no("켜짐", self.grant())
            self.no("켜짐", self.still())
            board = self.board()
            self.assertNotIn("묻지 않고:", board)
            self.assertIn("auto.json: ", self.section("경고", board))
            self.assertIn("모두 꺼진 것으로 본다", self.section("경고", board))
            for proc in (self.on(), self.off()):   # 읽지 못한 파일 위에 덮어쓰지 않는다
                self.assertEqual(proc.returncode, 2, proc.stdout)
                self.assertIn("읽지 못해 적지 않음", proc.stderr)
            self.assertEqual((self.home / "auto.json").read_bytes(), before)
        self.assertEqual(self.decisions().count("\n- "), 1)   # setUp에서 켠 줄 하나뿐이다

    def test_on_writes_the_file_and_one_line(self):
        self.assertEqual(self.file(), {"version": 1, "projects": {"acme-web": RULE}, "grants": {}})
        self.assertEqual(self.decisions(), "# 사용자 결정\n"
                         f'- 2026-01-10 09:00 acme-web 규칙 켬(merge) | 원문: "{SAID}" | 저장소 {REPO} · 기준 브랜치 main · 머지 방식 squash · 머지 뒤 시험: npm run smoke\n')
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["auto.json", "decisions.md", "tasks"])   # 쓰다 만 파일이 남지 않는다
        self.assertIn("묻지 않고: acme-web merge → main (2026-01-10 09:00 켬, 머지 뒤 시험: npm run smoke)", self.board())
        before, lines = self.file(), self.decisions()
        for change in ({"test": "npm run 'smoke"}, {"test": "if true; then echo ok"}, {"test": "echo $("}, {"base": "main..old"}, {"repo": REPO + "/"}, {"repo": "ssh://github.com/example/acme-web"}, {"base": "main; rm -rf x"}, {"test": "a\nb"}, {"test": ""},
                       {"said": ""}, {"said": "켜\n줘"}, {"project": "acme web"}, {"project": "acme/web"}, {"project": ""}):
            with self.subTest(change=change):
                proc = self.on(**change)
                self.assertEqual(proc.returncode, 2, proc.stdout)
                self.assertIn("켜지 않음", proc.stderr)
                self.assertEqual((self.file(), self.decisions()), (before, lines))
        self.assertEqual(self.on(method="admin").returncode, 2)   # 머지 방식은 셋 가운데 하나다
        self.assertEqual(self.script(AUTO, "on", "--project", "acme-web", "--said", SAID).returncode, 2)   # 칸을 빼고는 켜지 못한다
        self.assertEqual((self.file(), self.decisions()), (before, lines))

    def test_commands_are_copied_as_written(self):
        test = """curl -fsS https://acme.example/health | grep '"ok"' && npm run smoke -- --ref "$(git rev-parse origin/main)\""""
        self.assertEqual(self.on(test=test, method="rebase", base="release/2026.01").returncode, 0)
        self.assertEqual(self.file()["projects"]["acme-web"]["test"], test)
        out = self.yes(self.grant(self.pr(baseRefName="release/2026.01")))
        self.assertIn(f"  시험: {test}\n", out)
        self.assertIn(f"명령: gh pr merge {PR} --match-head-commit {HEAD} --rebase | 결과: 아직\n", out)
        self.assertIn("--match-head-commit <그 head> --rebase 으로 한 번 머지한다", out)

    def test_off_removes_the_project_and_its_grants(self):
        self.assertEqual(self.on(project="demo-api", repo="https://github.com/example/demo-api").returncode, 0)
        line = self.yes(self.grant())
        self.yes(self.still(line))
        proc = self.off()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("이미 머지된 줄은 철회로 바꾸지 않고 시험과 되돌리기를 끝내게 한다", proc.stdout)
        self.assertEqual(self.file(), {"version": 1, "projects": {"demo-api": {**RULE, "repo": "https://github.com/example/demo-api"}}, "grants": {}})
        self.assertEqual(self.decisions().splitlines()[-1], '- 2026-01-19 09:00 acme-web 규칙 끔(merge) | 원문: "머지는 다시 물어봐" | 지운 승인: pay-fix')
        self.no("켜짐", self.gate())
        self.no("켜짐", self.still(line))   # 줄을 받은 뒤에 껐으면 작업자의 직전 확인에서 걸린다
        self.no("승인", self.still(line))
        self.assertNotIn("묻지 않고: acme-web", self.board())
        self.assertEqual(self.off().returncode, 0)   # 꺼져 있는 것을 또 끄면 말만 적는다
        self.assertEqual(self.decisions().splitlines()[-1], '- 2026-01-19 09:00 acme-web 규칙 끔(merge) | 원문: "머지는 다시 물어봐"')
        self.assertEqual(self.off(said="꺼\n줘").returncode, 2)
        self.assertEqual(self.on(now="2026-01-20T09:00:00").returncode, 0)   # 다시 켜도 지운 승인은 돌아오지 않는다
        self.no("승인", self.still(line))
        self.yes(self.gate())

    def test_an_old_line_stays_dead_after_a_new_grant(self):
        """끈 뒤 다른 머지 방식과 시험으로 다시 켜고 같은 PR·head에 새로 승인받아도, 옛 줄(옛 방식과 옛 시험이 적힌 줄)의 직전 확인은 예가 되지 않는다."""
        old = self.yes(self.grant())
        self.yes(self.still(old))
        self.assertEqual(self.off().returncode, 0)
        self.no("승인", self.still(old))
        self.assertEqual(self.on(now="2026-01-20T09:00:00", method="merge", test="npm run new-smoke").returncode, 0)
        self.no("승인", self.still(old))
        new = self.yes(self.grant())
        self.assertIn("--merge | 결과: 아직", new)
        self.assertNotEqual(self.check(old), self.check(new))
        self.no("승인", self.still(old))
        self.yes(self.still(new))
        self.assertEqual(self.on(now="2026-01-20T09:00:00", method="merge", test="npm run new-smoke").returncode, 0)   # 같은 값으로 다시 켜도 앞선 승인은 지워진다
        self.no("승인", self.still(new))

    def test_the_same_grant_in_the_same_minute_is_still_a_new_one(self):
        """껐다가 같은 분에 같은 값으로 다시 켜고 같은 PR·head를 다시 승인받아도, 끄기 전에 낸 줄의 직전 확인은 예가 되지 않는다."""
        old = self.yes(self.grant())
        self.assertEqual(self.off().returncode, 0)
        self.assertEqual(self.on().returncode, 0)
        new = self.yes(self.grant())
        self.assertNotEqual(self.check(old), self.check(new))
        self.no("승인", self.still(old))
        self.yes(self.still(new))

    def test_two_commands_at_once_do_not_undo_each_other(self):
        """auto.json을 고치는 명령은 한 번에 하나만 돈다. 읽고 쓰는 사이에 다른 명령이 끼면 끈 프로젝트가 되살아난다."""
        import fcntl
        self.assertEqual(self.on(project="demo-api", repo="https://github.com/example/demo-api").returncode, 0)
        before = self.file()
        held = os.open(self.home, os.O_RDONLY)
        try:
            fcntl.flock(held, fcntl.LOCK_EX)
            waiting = subprocess.Popen([sys.executable, "-I", str(AUTO), "off", "--project", "demo-api", "--said", "꺼 줘", "--home", str(self.home)],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            with self.assertRaises(subprocess.TimeoutExpired):
                waiting.wait(timeout=1.5)   # 다른 명령이 끝날 때까지 기다린다
            self.assertEqual(self.file(), before)
            data = self.file()   # 그 사이에 다른 명령이 acme-web을 껐다
            del data["projects"]["acme-web"]
            self.put(json.dumps(data, ensure_ascii=False).encode())
        finally:
            os.close(held)
        self.assertEqual(waiting.wait(timeout=30), 0)
        waiting.stdout.close(), waiting.stderr.close()
        self.assertEqual(self.file()["projects"], {})   # 기다렸다가 읽으니 먼저 끈 것이 되살아나지 않는다

    def test_the_worker_checks_again_right_before_acting(self):
        """줄을 받은 뒤에 끄거나, 다시 켜거나, 새로 판정받았거나, 롤백 실패가 생겼으면 실행 직전에 걸린다."""
        self.no("승인", self.still())   # gate.py가 예라고 한 적이 없는 줄
        self.yes(self.gate())
        self.no("승인", self.still())   # gate.py는 적지 않는다. 승인은 auto.py grant가 적는다
        first = self.yes(self.grant())
        out = self.yes(self.still(first))
        self.assertIn("아직 켜져 있나(실행 직전 확인): 예", out)
        self.assertNotIn("적을 줄", out)
        self.no("승인", self.script(GATE, "--task", "pay-fix", "--still-on", "--grant", "0" * 12))
        self.task("cart-fix", kind="ship")
        self.no("승인", self.script(GATE, "--task", "cart-fix", "--still-on", "--grant", self.check(first)[-1]))   # 다른 작업의 승인으로는 하지 않는다
        second = self.yes(self.grant(self.pr(headRefOid=OTHER), reviewed=OTHER))   # 새 head로 다시 판정받으면 옛 줄은 쓰지 못한다
        self.no("승인", self.still(first))
        self.yes(self.still(second))
        self.assertEqual(self.on(now="2026-01-18T11:00:00", test="npm run smoke:all").returncode, 0)   # 켠 값을 바꾸면 다시 판정받는다
        self.no("승인", self.still(second))
        third = self.yes(self.grant())
        self.task("nav-fix", HUMAN, kind="ship")
        self.no("멈춤 없음", self.still(third))
        for proc in (self.script(GATE, "--task", "pay-fix", "--still-on"), self.script(GATE, "--task", "pay-fix", "--still-on", "--url", PR, "--head", HEAD)):
            self.assertEqual(proc.returncode, 2)

    def test_grant_writes_nothing_unless_all_yes(self):
        before, lines = self.file(), self.decisions()
        red = self.pr(statusCheckRollup=[{"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": "FAILURE"}])
        self.no("CI", self.grant(red))
        self.no("막는 지적", self.grant(blocking="2"))
        self.assertEqual(self.grant(pr=[]).returncode, 2)
        self.assertEqual((self.file(), self.decisions()), (before, lines))
        out = self.yes(self.gate())   # gate.py는 예여도 적지 않고 줄도 내지 않는다
        self.assertIn("같은 인자로 auto.py grant를 돌린다", out)
        self.assertNotIn("적을 줄", out)
        self.assertEqual((self.file(), self.decisions()), (before, lines))

    def test_a_write_that_fails_leaves_it_off(self):
        """켜는 것은 기록이 먼저, 끄는 것은 파일이 먼저다. 어디서 끊겨도 켜진 채로 남지 않는다."""
        (self.home / "auto.json").unlink()
        (self.home / "decisions.md").unlink()
        (self.home / "decisions.md").mkdir()   # 기록을 적을 수 없다
        proc = self.on()
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertFalse((self.home / "auto.json").exists())
        (self.home / "decisions.md").rmdir()
        self.assertEqual(self.on().returncode, 0)
        self.yes(self.grant())
        (self.home / "decisions.md").unlink()
        (self.home / "decisions.md").mkdir()
        self.assertEqual(self.grant().returncode, 2)
        self.assertEqual(self.off().returncode, 2)
        self.assertEqual(self.file(), {"version": 1, "projects": {}, "grants": {}})

    def test_any_missing_condition_asks(self):
        red = [{"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": "FAILURE"}]
        running = [{"__typename": "CheckRun", "name": "test", "status": "IN_PROGRESS", "conclusion": ""}]
        for name, pr, opts in (
                ("CI", self.pr(statusCheckRollup=red), {}), ("CI", self.pr(statusCheckRollup=running), {}),
                ("CI", self.pr(statusCheckRollup=[]), {}), ("CI", self.pr(statusCheckRollup=None), {}),
                ("CI", self.pr(statusCheckRollup=[{"name": "test", "status": "COMPLETED", "conclusion": "SKIPPED"},
                                                  {"name": "lint", "status": "COMPLETED", "conclusion": "NEUTRAL"}]), {}),   # 한 번도 돌지 않았다
                ("CI", self.pr(statusCheckRollup=[{"__typename": "CheckRun", "name": "test", "status": "IN_PROGRESS", "state": "SUCCESS"}]), {}),   # 도는 중인 검사에 붙은 다른 칸의 성공
                ("CI", self.pr(statusCheckRollup=[{"name": "test", "status": "QUEUED", "conclusion": None, "state": "SUCCESS"}]), {}),
                ("CI", self.pr(statusCheckRollup=[{"name": "test", "status": "SUCCESS", "conclusion": "FAILURE"}]), {}),   # 끝나지 않은 검사는 status가 무엇이든 통과가 아니다
                ("PR", self.pr(isDraft=True), {}), ("PR", self.pr(mergeable="CONFLICTING"), {}), ("PR", self.pr(mergeable="UNKNOWN"), {}),
                ("PR", self.pr(state="MERGED"), {}), ("PR", self.pr(headRefOid=""), {"reviewed": ""}),
                ("PR", self.pr(mergeStateStatus="BLOCKED"), {}), ("PR", self.pr(mergeStateStatus="BEHIND"), {}), ("PR", self.pr(mergeStateStatus=None), {}),
                ("이 작업의 PR", self.pr(url=PR + " --admin"), {}), ("이 작업의 PR", self.pr(url=None), {}),
                ("이 작업의 PR", self.pr(url="https://github.com/example/demo-api/pull/9"), {}),   # 다른 저장소의 PR
                ("이 작업의 PR", self.pr(url=PR[:-2] + "13"), {}),
                ("기준 브랜치", self.pr(baseRefName="release"), {}), ("기준 브랜치", self.pr(baseRefName=None), {}),
                ("리뷰한 head", None, {"reviewed": "a"}), ("리뷰한 head", None, {"reviewed": "aaaaaa"}),   # 한두 글자로는 커밋을 가리키지 못한다
                ("리뷰한 head", None, {"reviewed": HEAD[:7]}), ("리뷰한 head", None, {"reviewed": HEAD[:39]}),   # 앞부분만 같은 다른 커밋일 수 있다
                ("리뷰한 head", None, {"reviewed": OTHER}), ("리뷰한 head", None, {"reviewed": None}),
                ("막는 지적", None, {"blocking": "1"}), ("막는 지적", None, {"blocking": None}),
                ("막는 지적", None, {"review": str(self.home / "none.md")}), ("막는 지적", None, {"review": None}),
                ("되돌릴 수 없는 변경", None, {"irreversible": "yes"}), ("되돌릴 수 없는 변경", None, {"irreversible": None}),
                ("되돌릴 수 없는 변경", self.pr(files=[{"path": "db/migrations/0007_add.sql"}]), {}),
                ("되돌릴 수 없는 변경", self.pr(files=[{"path": ".env.production"}]), {}),
                ("되돌릴 수 없는 변경", self.pr(files=[{"path": "src/billing/plan.ts"}]), {}),
                ("되돌릴 수 없는 변경", self.pr(files=[{"path": "db/schema.rb"}]), {}),
                ("되돌릴 수 없는 변경", self.pr(changedFiles=140), {}), ("되돌릴 수 없는 변경", self.pr(files=None), {}),
                ("되돌릴 수 없는 변경", self.pr(changedFiles=2, files=[{"path": "src/pay.ts"}, {"path": "src/pay.ts"}]), {}),   # 같은 경로로 수만 맞춘 목록
                ("되돌릴 수 없는 변경", self.pr(changedFiles=2, files=[{}, None]), {})):   # 읽을 경로가 하나도 없다
            with self.subTest(name=name, opts=opts):
                self.no(name, self.gate(pr, **opts))
        self.yes(self.gate(self.pr(files=[{"path": "assets/pinstripe.svg"}])))   # 결제와 무관한 이름은 걸리지 않는다
        self.no("기준 브랜치", self.grant(self.pr(baseRefName="release")))

    def test_the_pr_must_be_in_the_repository_that_was_turned_on(self):
        """PR이 켤 때 적은 저장소의 것이 아니면 묻는다(작업자가 다른 저장소의 PR을 result에 적었을 때)."""
        other = "https://github.com/example/demo-api/pull/9"
        folder, raw = self.home / "tasks/pay-fix", (DONE + f"PR: {other}\n").encode()
        (folder / "result.md").write_bytes(raw)
        brief = (folder / "brief.md").read_text("utf-8")
        (folder / "brief.md").write_text(re.sub(r"checked: \w+", "checked: " + hashlib.sha256(raw).hexdigest()[:8], brief), "utf-8")
        self.no("저장소", self.gate(self.pr(url=other)))
        self.assertEqual(self.on(repo="https://github.com/example/demo-api").returncode, 0)
        self.yes(self.gate(self.pr(url=other)))
        self.assertEqual(self.on(repo="https://github.com/example/demo").returncode, 0)   # 이름이 앞부분만 같은 저장소
        self.no("저장소", self.gate(self.pr(url=other)))

    def test_one_pr_in_the_checked_result(self):
        folder = self.home / "tasks/pay-fix"
        for text in (DONE, DONE + f"PR: {PR} 와 {PR[:-2]}13\n", DONE + f"PR: {PR}3\n", DONE + f"FOLLOWUPS: {PR}\n"):
            with self.subTest(text=text[-60:]):
                raw = text.encode()
                (folder / "result.md").write_bytes(raw)
                brief = (folder / "brief.md").read_text("utf-8")
                (folder / "brief.md").write_text(re.sub(r"checked: \w+", "checked: " + hashlib.sha256(raw).hexdigest()[:8], brief), "utf-8")
                self.no("이 작업의 PR", self.gate())

    def test_fingerprint_and_content_come_from_one_read(self):
        """확인한 지문과 PR 주소를 따로 읽으면, 그 사이에 바뀐 결과의 PR을 확인한 것으로 보게 된다."""
        other, target, real = PR[:-2] + "13", self.home / "tasks/pay-fix/result.md", inbox.read
        (self.home / "pr.json").write_text(json.dumps(self.pr(url=other)), "utf-8")
        argv = ["--task", "pay-fix", "--pr", str(self.home / "pr.json"), "--home", str(self.home), "--reviewed", HEAD,
                "--review", str(self.review), "--blocking", "0", "--irreversible", "no"]

        def swapped(path):   # 두 번째로 읽을 때는 다른 PR을 적은 결과가 와 있다
            return DONE + f"PR: {other}\n" if path == target else real(path)
        with mock.patch.object(inbox, "read", swapped), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(gate.main(argv), 1, out.getvalue())
        self.assertIn("[아니오] 이 작업의 PR", out.getvalue())

    def test_unchecked_result_asks(self):
        """5단계(checked)를 건너뛴 결과로는 머지하지 않는다."""
        brief = self.home / "tasks/pay-fix/brief.md"
        brief.write_text(brief.read_text("utf-8").replace("checked: ", "checked: 00000000 "), "utf-8")
        self.no("확인됨", self.gate())
        (self.home / "tasks/pay-fix/result.md").write_text("RESULT: needs-decision\nDECISION: 머지할까\n", "utf-8")
        self.no("확인됨", self.gate())

    def test_a_failed_rollback_stops_the_project(self):
        """롤백 실패로 사람을 기다리는 작업이 있으면 그 프로젝트의 다른 작업도 묻지 않고 하지 않는다."""
        stuck = self.task("cart-fix", HUMAN, kind="ship")
        self.no("멈춤 없음", self.gate())
        self.no("멈춤 없음", self.grant())
        self.assertIn("cart-fix이(가) 사람을 기다리거나 결과를 읽지 못해 풀릴 때까지 멈춤", self.board())
        brief = stuck / "brief.md"
        brief.write_text(brief.read_text("utf-8").replace("kind: ship", "kind: ship\nclosed: 2026-01-18 사용자가 직접 되돌림"), "utf-8")
        self.yes(self.gate())
        self.task("api-down", HUMAN, project="demo-api")   # 다른 프로젝트의 일로는 멈추지 않는다
        self.yes(self.gate())
        waiting = self.task("search-fix", kind="ship")   # Codex 작업자의 결과는 옮기기 전까지 out/에 있다
        (waiting / "out").mkdir()
        (waiting / "out/result.md").write_text(HUMAN, "utf-8")
        self.no("멈춤 없음", self.gate())
        shutil.rmtree(waiting)
        self.yes(self.gate())
        (self.task("img-fix", kind="ship") / "result.md").mkdir()   # 있는데 읽지 못한 결과로 멈춤이 풀리면 안 된다
        self.no("멈춤 없음", self.gate())
        shutil.rmtree(self.home / "tasks/img-fix")
        (self.home / "tasks/.DS_Store").write_bytes(b"\x00")   # 작업 폴더가 아닌 것은 보지 않는다
        self.yes(self.gate())
        lost = self.task("nav-fix", HUMAN, kind="ship")   # 결과는 롤백 실패인데 brief를 읽지 못해 어느 프로젝트인지 모른다
        (lost / "brief.md").unlink()
        (lost / "brief.md").mkdir()
        self.no("멈춤 없음", self.gate())

    def test_a_damaged_neighbour_does_not_lift_the_stop(self):
        """이웃 작업의 brief나 결과의 글자가 깨져 프로젝트 이름이나 '롤백 실패'를 읽지 못해도 멈춤에서 빠지지 않는다."""
        stuck = self.task("cart-fix", HUMAN, kind="ship")
        brief = (stuck / "brief.md").read_bytes()
        (stuck / "brief.md").write_bytes(brief.replace(b"project: acme-web", b"project: acme-w\xffb"))   # 다른 프로젝트처럼 읽힌다
        self.no("멈춤 없음", self.gate())
        self.assertIn("cart-fix이(가) 사람을 기다리거나 결과를 읽지 못해 풀릴 때까지 멈춤", self.board())
        (stuck / "brief.md").write_bytes(brief)
        (stuck / "result.md").write_bytes(HUMAN.encode().replace("패".encode(), "패".encode()[:2]))   # "롤백 실\ufffd"
        self.no("멈춤 없음", self.gate())
        (stuck / "result.md").write_bytes(b"RESULT: needs-hum\xffn\nHUMAN: " + "롤백 실패".encode() + b"\n")
        self.no("멈춤 없음", self.still())
        for cut in ("RESULT: needs-human\nHUMAN: 롤백 실", "RESULT: needs-human\nHUMAN: 로그인 창이 떠 있다\n", "RESULT: needs-hu", "RESULT:", "SUMMARY: 되돌리는 중\n"):
            with self.subTest(cut=cut):   # 글자가 온전한 자리에서 잘려도, 사람을 기다리거나 읽지 못한 결과면 멈춘다
                (stuck / "result.md").write_text(cut, "utf-8")
                self.no("멈춤 없음", self.gate())
        (stuck / "result.md").write_text("RESULT: needs-decision\nDECISION: 다음 단계\n", "utf-8")   # 읽히는 다른 결과로는 멈추지 않는다
        self.yes(self.gate())
        (stuck / "brief.md").write_bytes(brief.replace(b"project: acme-web", b"project: demo-api") + b"\xff\n")   # 깨진 brief의 프로젝트 이름은 믿지 않는다
        (stuck / "result.md").write_text(HUMAN, "utf-8")
        self.no("멈춤 없음", self.gate())

    def git(self, repo, *args):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=env).stdout.strip()

    def commit(self, repo, name, text, message):
        (repo / name).write_text(text, "utf-8")
        self.git(repo, "add", "."), self.git(repo, "commit", "-qm", message)
        return self.git(repo, "rev-parse", "HEAD")

    def test_head_moved_only_by_merging_the_base(self):
        """리뷰 뒤에 기준 브랜치만 합쳤으면 다시 묻지 않는다. 다른 커밋이 붙었으면 묻는다."""
        repo = self.home / "repo"
        repo.mkdir()
        self.git(repo, "init", "-q", "-b", "main")
        self.commit(repo, "a.txt", "a\n", "base")
        self.git(repo, "checkout", "-qb", "fix")
        reviewed = self.commit(repo, "pay.txt", "fix\n", "fix")
        self.git(repo, "checkout", "-q", "main")
        base = self.commit(repo, "b.txt", "b\n", "other work")
        self.git(repo, "checkout", "-q", "fix"), self.git(repo, "merge", "-q", "--no-edit", "main")
        head = self.git(repo, "rev-parse", "HEAD")
        out = self.yes(self.grant(self.pr(headRefOid=head, baseRefOid=base), reviewed=reviewed, repo=repo))
        self.assertIn("바뀐 파일과 그 내용이 모두 같다", out)
        self.assertIn(f"--match-head-commit {head} ", out)
        for method in ("merge", "rebase"):   # squash가 아니면 리뷰하지 않은 커밋이 기록에 그대로 들어간다. 리뷰한 커밋 그대로일 때만 한다
            self.assertEqual(self.on(method=method).returncode, 0)
            proc = self.gate(self.pr(headRefOid=head, baseRefOid=base), reviewed=reviewed, repo=repo)
            self.no("리뷰한 head", proc)
            self.assertIn("squash가 아니", proc.stdout)
            self.yes(self.gate(self.pr(headRefOid=head, baseRefOid=base), reviewed=head, repo=repo))
        self.assertEqual(self.on().returncode, 0)
        spaced = self.commit(repo, "pay.txt", "f ix\n", "space")   # 공백만 다른 변경도 다른 변경이다
        self.no("리뷰한 head", self.gate(self.pr(headRefOid=spaced, baseRefOid=base), reviewed=reviewed, repo=repo))
        head = self.commit(repo, "pay.txt", "fix\nmore\n", "after review")
        self.no("리뷰한 head", self.gate(self.pr(headRefOid=head, baseRefOid=base), reviewed=reviewed, repo=repo))
        self.no("리뷰한 head", self.gate(self.pr(headRefOid=head, baseRefOid=base), reviewed="HEAD", repo=repo))   # 커밋 해시가 아닌 값은 git에 넘기지 않는다

    def test_the_same_edit_in_another_place_is_another_change(self):
        """같은 줄을 같은 글자로 바꿔도 자리가 다르면 다른 변경이다(patch-id는 같게 나온다)."""
        repo = self.home / "repo"
        repo.mkdir()
        self.git(repo, "init", "-q", "-b", "main")
        block = ["def f():", "    return 'x'", ""] + [f"# {n}" for n in range(17)]
        base = self.commit(repo, "m.py", "\n".join(block * 2) + "\n", "base")
        first, second = block * 2, block * 2
        first[1], second[len(block) + 1] = "    return 'ab'", "    return 'ab'"
        self.git(repo, "checkout", "-qb", "one")
        one = self.commit(repo, "m.py", "\n".join(first) + "\n", "first block")
        self.git(repo, "checkout", "-qb", "two", "main")
        two = self.commit(repo, "m.py", "\n".join(second) + "\n", "second block")
        self.assertNotEqual(gate.change_id(str(repo), base, one), gate.change_id(str(repo), base, two))
        self.assertEqual(gate.change_id(str(repo), base, one), gate.change_id(str(repo), base, one))
        self.no("리뷰한 head", self.gate(self.pr(headRefOid=two, baseRefOid=base), reviewed=one, repo=repo))

    def test_only_merge_is_taken(self):
        """받는 행동은 머지 하나다. 배포 명령·push·돈·삭제·발송은 스크립트가 받지 않으니 늘 묻는다."""
        args, stdin = self.judged(None, {})
        for action in ("deploy", "push", "spend", "delete", "send", "publish"):
            proc = self.script(GATE, *args, "--action", action, stdin=stdin)
            self.assertEqual(proc.returncode, 2, action)
            self.assertNotIn("예", proc.stdout)
            self.assertEqual(self.script(AUTO, action, "--project", "acme-web", "--said", SAID).returncode, 2, action)
        for extra in (("--basis", "words"), ("--basis", "yes", "--approved", HEAD), ("--commit", HEAD, "--previous", OTHER)):
            self.assertEqual(self.script(GATE, *args, *extra, stdin=stdin).returncode, 2, extra)
        for script in ("gate.py", "auto.py", "inbox.py"):
            source = (SKILL / "scripts" / script).read_text("utf-8")
            for gone in ("--basis", "spend", "words", "AFTER", "써도 되는 것", "git push"):
                self.assertNotIn(gone, source, f"{script}: {gone}")

    def test_bad_input_is_not_a_yes(self):
        self.assertEqual(self.gate(pr=[]).returncode, 2)
        proc = self.script(GATE, "--task", "no-such", "--pr", "-", stdin="{}")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(self.script(GATE, "--task", "pay-fix").returncode, 2)
        self.assertEqual(self.script(AUTO, "grant", "--task", "pay-fix").returncode, 2)
        self.no("PR", self.gate(pr={}))

    def test_git_reads_only_what_is_already_here(self):
        """커밋 비교는 받아 둔 객체로만 한다. 원격에서 받아 오지 않고 물려받은 GIT_ 환경 변수로 아무 데나 쓰지 않는다."""
        calls = []

        def fake(cmd, **kw):
            calls.append((cmd, kw))
            return subprocess.CompletedProcess(cmd, 0, stdout=b"1" * 40 + b"\n")

        with mock.patch.object(gate.subprocess, "run", fake), mock.patch.dict(os.environ, {"GIT_TRACE": "/x/trace", "GIT_DIR": "/x/other"}):
            self.assertEqual(gate.change_id("repo", OTHER, HEAD), hashlib.sha256(b"1" * 40 + b"\n").hexdigest())
        self.assertEqual([cmd[5] for cmd, _ in calls], ["merge-base", "diff-tree"])   # 내용을 풀어 보는 diff는 돌리지 않는다
        for cmd, kw in calls:
            self.assertEqual(cmd[3:5], ["-c", "protocol.allow=never"])
            self.assertEqual({k: v for k, v in kw["env"].items() if k.startswith("GIT_")},
                             {"GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"})

    def test_gate_and_board_do_not_write(self):
        self.yes(self.grant())
        before = sorted((str(p), p.stat().st_mtime_ns) for p in self.home.rglob("*"))
        self.yes(self.gate())
        self.yes(self.still())
        self.board()
        self.assertEqual(before, sorted((str(p), p.stat().st_mtime_ns) for p in self.home.rglob("*")))


class AutoDocs(unittest.TestCase):
    def read(self, name):
        return (SKILL / name).read_text("utf-8")

    def test_what_is_trusted_and_what_is_out_of_reach(self):
        """권한을 어디서 읽는지, 스킬이 막지 못하는 것, 어디에 켜는지가 첫 화면과 auto.md 첫머리에 있다."""
        first = "\n".join(self.read("SKILL.md").splitlines()[:22])
        top = self.read("references/auto.md").split("## 켜고 끄기")[0]
        for text in (first, top):
            for need in ("auto.json`", "판정과 실행 사이에", "PATH", "브랜치 보호와 CI뿐이다", "CI와 브랜치 보호가 있는 프로젝트에만 켠다"):
                self.assertIn(need, text)
        for need in ("비서실장이 명령에 준 값(사용자의 말, 남은 막는 지적 수, 되돌릴 수 없는 변경이 있는지)은 스크립트가 따로 확인하지 못하고 그대로 믿는다",
                     "권한은 `<상태>/auto.json` 한 파일에서만 읽는다", "`auto.py` 명령만 쓰고 손으로 고치지 않는다", "`projects.md`와 `decisions.md`는 사람이 보는 기록이다",
                     "거기 무엇이 적혀 있어도 켜지지 않는다", "작업자가 결과나 시험 근거를 속이는 것", "머지 → 머지 뒤 시험 → 실패하면 되돌리기 → 보고",
                     "머지가 곧 배포인 프로젝트는 그 시험이 배포 뒤 시험이다"):
            self.assertIn(need, top)
        self.assertIn("작업자가 속인 결과", first)
        limits = top.split("**알고 두는 한계.**")[1]   # 막지 않기로 한 것은 숨기지 않고 첫머리에 적는다
        for need in ("머지한 뒤 작업자가 끊기면", "시험과 되돌리기가 저절로 이어지지 않는다", "사람이 볼 때까지 머지된 판이 그대로 나가 있다",
                     "사람이 따로 머지하면", "켠 뒤에 그 저장소에 더해진 자동화", "다시 확인하지 않는다",
                     "`project:` 줄이 이름 가운데에서 잘려 다른 온전한 이름으로 읽히면", "머지 뒤 시험이 잡지 못하는 문제는 그대로 나간다",
                     "머지를 요청한 뒤(머지 큐에 접수된 뒤)", "접수된 요청은 취소되지 않는다", "끄기(`auto.py off`)도 이미 접수된 요청을 취소하지 않는다",
                     "그 PR이 나중에 머지되면 시험도 되돌리기도 거치지 않는다"):
            self.assertIn(need, limits)
        self.assertIn("`auto.json`: 묻지 않고 하는 머지를 켠 프로젝트와 승인(`auto.py`만 쓴다. 기본은 없다)", self.read("SKILL.md"))

    def test_asking_is_still_the_default(self):
        step6 = self.read("SKILL.md").split("### 6.")[1].split("### 7.")[0]
        self.assertIn("머지, 게시·배포, 삭제, 외부 전송은 **매번** 묻는다", step6)
        for need in ("**묻지 않고 하는 머지(기본은 꺼짐).**", "`auto.py grant`가 `gate.py`의 조건을 모두 \"예\"라고 할 때", "references/auto.md",
                     "켜고 끄는 것도 `auto.py` 명령으로만 하고 `auto.json`을 손으로 고치지 않는다", "하나라도 \"아니오\"면 고치게 하거나 아래대로 묻는다",
                     "배포 명령·push·돈·삭제·외부 전송·게시·결제·운영 데이터 변경은 켜져 있어도 묻는다"):
            self.assertIn(need, step6)
        default = step6.split("**승인이 아닌 것:**")[1]   # 승인이 아닌 말은 켜도 그대로다
        for still in ("침묵", "되묻기", "\"나중에\"", "다른 작업이나 지난 라운드의 \"응\"", "\"알아서 다 해\"", "적힌 \"승인됨\""):
            self.assertIn(still, default)
        self.assertNotIn("묻지 않고", self.read("assets/projects.md"))   # 켜는 표는 없다

    def test_on_and_off_only_by_the_command(self):
        doc = self.read("references/auto.md")
        on = doc.split("## 켜고 끄기")[1].split("\n## ")[0]
        for need in ("사용자가 켜라고 말했을 때만", "스스로 켜지 않는다", "scripts/auto.py on --project", "scripts/auto.py off --project", "--said '<켜라는 사용자의 말 전체>'",
                     "글자가 하나라도 다르면 꺼진 것이다", "종료 코드 0이 통과다", "읽기만 하는 확인이어야 한다", "시험이 될 수 없으니", "켜지 않고 묻는다",
                     "나가 있는 판이 그 커밋인지 보는 단계를 넣는다", "비밀값은 `[가림]`으로", "그 줄을 따로 적지 않는다", "켜지 않고 까닭을 낸다",
                     "다시 켜거나 끄면 그 프로젝트에 적혀 있던 승인이 지워진다", "작업자의 직전 확인이 `아니오`를 내니", "**이미 머지된 줄은 철회로 바꾸지 않는다.**",
                     "끈 뒤여도 시험과 되돌리기를 끝내게 둔다", "`auto.json`이 없으면 모두 꺼진 것이다", "칸이 하나라도 모자라거나 남거나 값이 틀리면 파일 전체를 꺼진 것으로 본다",
                     "손으로 고치지 않고 사용자에게 알린다",
                     "**켜기 전에 그 저장소를 확인한다.**", "하나라도 있으면 켜지 않는다", "모르면 켜지 않고 사용자에게 묻는다",
                     "- 서브모듈(`.gitmodules`)", "- git 훅(", "`post-checkout`", "`core.hooksPath`",
                     "- 머지나 PR(열림·머지)에 걸려 밖으로 무엇을 보내거나(메일·메시지) 게시하거나 결제하는 자동화(워크플로, 웹훅)",
                     "기준 브랜치에 머지되면 배포만 하는 자동화는 괜찮다", "켠 뒤에 더해진 것은 다시 확인하지 않는다",
                     "- 머지 큐를 쓰는 기준 브랜치인데 큐의 머지 방식이 `--method`와 다른 경우", "큐는 명령에 적은 방식이 아니라 큐에 정한 방식으로 머지한다",
                     "기준 브랜치에 머지 큐가 있으면 큐의 방식과 같아야 한다",
                     "**머지가 head 브랜치를 지우는 저장소.**", "`gh repo view <저장소> --json deleteBranchOnMerge`", "묻지 않는 머지가 그 원격 브랜치도 지운다",
                     "그것까지 괜찮다는 말을 `--said`에 받은 뒤에만 켠다", "이미 접수된 머지 요청은 끄기로 취소되지 않는다",
                     "셸이 읽지 못하는 명령(닫히지 않은 따옴표, 구문 오류)은 받지 않는다", "작업자는 머지된 커밋을 꺼낸 작업 공간에서 돌린다",
                     "`/`로 나눈 조각마다 영문자나 숫자로 시작하고 영문자·숫자·`_`·`.`·`-`만 쓴 이름만 받는다", "`HEAD`"):
            self.assertIn(need, on)
        for flag in ("--project", "--repo", "--base", "--method", "--test", "--said"):   # 명령이 받는 칸을 표가 모두 설명한다
            self.assertIn(f"| `{flag}` |", on)
            self.assertIn(f'"{flag}"', self.read("scripts/auto.py"))
        command = doc.split("## 조건")[1].split("```bash")[1].split("```")[0]
        self.assertIn("scripts/auto.py grant --task <id> --pr -", command)
        for field in ("state", "isDraft", "url", "headRefOid", "baseRefName", "baseRefOid", "mergeable", "mergeStateStatus", "statusCheckRollup", "files", "changedFiles"):
            self.assertIn(field, command)   # gate.py가 읽는 칸을 예시 명령이 모두 받는다
            self.assertIn(f'"{field}"', self.read("scripts/gate.py"))
        self.assertIn("조건을 맞추려고 값을 고르지 않는다", doc)
        self.assertIn("하나라도 \"아니오\"면 아무것도 적지 않는다", doc)
        self.assertIn("`gate.py`는 읽기만 한다", doc)
        self.assertNotIn("git이 받는 브랜치 이름", doc)   # 실제로는 그보다 좁게 받는다
        for name, ok in (("main", True), ("release/2026.01", True), ("feat_x-1", True), ("HEAD", False), ("release/+fix", False), ("-main", False),
                         ("main..old", False), ("main.lock", False), ("main.", False), ("메인", False), ("a b", False)):
            self.assertEqual(inbox.branch_ok(name), ok, name)   # 문서에 적은 그대로 받는다

    def test_the_condition_table_names_what_the_script_checks(self):
        table = self.read("references/auto.md").split("## 조건")[1].split("\n## ")[0]
        source = self.read("scripts/gate.py")
        names = re.findall(r"^\| (\S[^|]*?) \| ", table, re.M)[1:]
        self.assertEqual(names, ["켜짐", "멈춤 없음", "확인됨", "이 작업의 PR", "저장소", "PR", "기준 브랜치", "CI", "리뷰한 head", "막는 지적", "되돌릴 수 없는 변경"])
        for name in names:
            self.assertIn(f'"{name}"', source)

    def test_failed_test_rolls_back_then_reports(self):
        steps = self.read("references/auto.md").split("## 순서")[1].split("\n## ")[0]
        for need in ("출력의 줄을 brief의 `승인받은 행동`에 그대로 옮긴다", "글자를 바꾸지 않는다", "`decisions.md`의 줄은 명령이 이미 적었다",
                     "`직전 확인:`을 돌리고", "결과 파일에 \"머지 뒤 확인 필요\"를 먼저 적고", "밖에 반영된 것을 본 뒤 `시험:`을 돌린다",
                     "시험이 실패하면 작업자가 `되돌리기:`를 한 번 실행하고", "되돌린 뒤 `시험:`을 한 번 더 돌려 통과하면 `failed`로 끝낸다",
                     "무엇이 실패했고 무엇을 되돌렸는지 **지금 볼 것**에",
                     "되돌리기가 실패했거나 되돌린 뒤의 시험이 통과하지 못하면", "더 하지 않고 멈춘다", "보고 **맨 위**에", "한 줄은 한 번만 실행한다", "`--match-head-commit`",
                     "`auto.py grant`를 다시 돌려 새 줄을 쓴다", "옛 줄의 직전 확인은 그때부터 `아니오`를 낸다"):
            self.assertIn(need, steps)
        worker = self.read("references/worker.md").split("## 승인받은 행동")[1].split("## ")[0]
        for need in ("`결과: 아직`인 줄만", "`시험:`·`되돌리기:`·`직전 확인:`이 모두 있어야 한다", "`되돌리기:`를 한 번 실행한다",
                     "무엇이 실패했고 무엇을 되돌렸는지", "되돌리면 안 되는 상태면", "더 하지 않고 `needs-human`", "\"롤백 실패\"",
                     "그 줄 바로 아래 들여 쓴 줄", "하나라도 없으면 하지 않는다", "`직전 확인:`의 명령을 돌려 `예`일 때만 한다", "PR이 향하는 기준 브랜치",
                     "요청이 접수돼 도는 중이면(머지 큐) 끝날 때까지 기다린다", "PR의 검사가 지금도 모두 통과인지", "명령이 오류를 냈어도 밖의 결과부터 본다",
                     "작업 공간에 커밋하지 않은 변경이나 추적하지 않는 파일이 없는지도 본다", "`git status --porcelain`이 빈 출력이어야 한다",
                     "머지된 커밋을 꺼내도 그 파일로 시험하게 된다", "깨끗하지 않으면 `needs-decision`이다",
                     "되돌리는 PR의 검사가 도는 중이면 머지를 요청하기 **전에** 끝날 때까지 기다린다", "거절돼 한 번뿐인 머지를 잃는다",
                     "먼저 머지가 밖에 반영됐는지 본다", "그 배포가 끝났는지도 본다",
                     "되돌리는 PR을 만들고 머지하는 것은 이 줄에 적힌 일이라 따로 묻지 않는다", "머지를 요청했으면 다시 요청하지 않고 끝날 때까지 기다린다",
                     "시험은 머지된 결과에서 돌린다", "`git switch --detach <머지 커밋>`", "종료 코드 0이 통과다", "실패한 시험을 다시 돌려 통과로 바꾸지 않는다",
                     "그 머지 커밋을 같은 방법으로 꺼내 `시험:`을 **한 번 더** 돌린다", "통과해야 되돌린 것이다",   # 되돌리는 PR이 머지된 것만으로는 되돌린 것이 아니다
                     "되돌린 뒤의 시험이 통과하지 못했거나", "그 PR을 되돌리는 PR이 이미 있다", "기준 브랜치가 다르다",
                     "고쳐서 다시 머지하지 않는다"):
            self.assertIn(need, worker)
        self.assertIn("머지가 접수됐지만 아직 열려 있으면 멈춰도 나중에 머지될 수 있으니 그 PR을 사용자에게 알린다", self.read("SKILL.md").split("**승인이 아닌 것:**")[1])
        self.assertIn("그 PR의 검사가 끝나 머지할 수 있게 될 때까지 기다린 뒤", self.read("scripts/gate.py"))
        self.assertIn("머지가 저절로 지우는 head 브랜치는 켤 때 받은 말에 들어 있다", self.read("references/auto.md").split("## 켜져 있어도 묻는 것")[1])
        self.assertIn("\"롤백 실패\"나 \"머지 뒤 확인 필요\"면 이어 시키지 않고", self.read("references/dispatch.md").split("## 결과를 받으면")[1].split("## ")[0])

    def test_an_interrupted_merge_is_never_resumed(self):
        """머지한 뒤 시험이나 되돌리기를 끝내지 못하고 끊겼으면 어떤 작업자도 잇지 않는다. 사람에게 넘기고 그 프로젝트는 멈춘다."""
        worker = self.read("references/worker.md").split("## 승인받은 행동")[1].split("## ")[0]
        for need in ("PR이 이미 머지돼 있으면", "**스스로 잇지 않는다.**", "시험도 되돌리기도 하지 않고 `needs-human`으로 끝낸다", "\"머지 뒤 확인 필요\"",
                     "명령을 실행하기 **전에** 결과 파일에 `RESULT: needs-human`과 `HUMAN: 머지 뒤 확인 필요. 머지를 시작했고 시험이 끝나지 않았다`를 먼저 적어 둔다",
                     "여기서부터 끊기면 이 글이 남아 그 프로젝트의 묻지 않는 머지가 멈추고 사람이 본다",
                     "반영을 확인하지 못했으면 시험하지 않고 먼저 적어 둔 `needs-human` 그대로 끝낸다",
                     "머지한 뒤 시험이나 되돌리기를 끝내지 못한 줄은 어떤 작업자도 이어받지 않는다"):
            self.assertIn(need, worker)
        steps = self.read("references/auto.md").split("## 순서")[1].split("\n## ")[0]
        for need in ("머지한 뒤에 끊겼으면 **잇게 하지 않는다.**", "다시 머지하지도, 시험을 시키지도, 되돌리게 하지도 않는다",
                     "사람이 할 일(시험을 돌려 보고 그대로 둘지 되돌릴지 정한다)", "`머지됨, 시험 미확인, 사람에게 넘김`",
                     "사용자가 답할 때까지 그 프로젝트는 묻지 않고 하지 않는다", "SKILL.md 6단계의 보통 승인으로 적어 시킨다",
                     "작업자가 아직 돌고 있으면(시험 중이거나 되돌리는 중) 기다린다", "멈췄으면 6번이다"):
            self.assertIn(need, steps)
        self.assertIn("묻지 않고 한 머지가 머지된 채 시험이나 되돌리기가 끝나지 않았으면 잇게 하지 않고 [auto.md](references/auto.md#순서) 6번대로 사람에게 넘긴다",
                      self.read("SKILL.md").split("### 6.")[1])
        resume = self.read("references/dispatch.md").split("## 이어 시키기")[1].split("\n## ")[0]
        self.assertIn("이미 실행했거나 다시 묻는 줄은 `결과:`를 채워 작업자가 다시 하지 않게 한다", resume)
        self.assertIn("묻지 않고 하는 줄(아래에 `시험:`이 들여 적힌 줄)이 머지된 채 시험이나 되돌리기가 끝나지 않았으면 이어 시키지 않는다", resume)
        self.assertIn("결과는 작업자가 끝난 뒤 밖의 결과로 확인하고 채운다", self.read("assets/brief.md"))
        for doc in ("references/auto.md", "SKILL.md", "references/dispatch.md", "references/worker.md", "assets/brief.md", "README.md"):   # 이어 하기 절차의 글이 남지 않았다
            text = self.read(doc)
            for gone in ("아직 되돌리지 않음", "되돌리기부터 잇", "시험부터 잇", "result-N.md", "남은 부분", "이어받은 작업자가 되돌린다", "6번대로 잇게", "`철회`로 바꾸고"):
                self.assertNotIn(gone, text, f"{doc}: {gone}")

    def test_the_marker_the_worker_writes_first_stops_the_project(self):
        """작업자가 머지 전에 적어 두는 글이 그대로 남으면(머지 뒤에 끊겼다) 그 프로젝트의 다른 묻지 않는 머지가 멈춘다."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for name, result in (("pay-fix", "RESULT: needs-human\nHUMAN: 머지 뒤 확인 필요. 머지를 시작했고 시험이 끝나지 않았다\n"), ("nav-fix", None)):
                folder = home / "tasks" / name
                folder.mkdir(parents=True)
                (folder / "brief.md").write_text(f"# {name}\nproject: acme-web\nkind: ship\n", "utf-8")
                if result:
                    (folder / "result.md").write_text(result, "utf-8")
            self.assertEqual(inbox.stopped(home, "acme-web"), ["pay-fix"])
            self.assertEqual(inbox.stopped(home, "demo-api"), [])

    def test_everything_but_the_merge_is_asked(self):
        always = self.read("references/auto.md").split("## 켜져 있어도 묻는 것")[1]
        self.assertIn("예외는 하나다: 묻지 않고 한 머지의 시험이 실패했을 때 그 줄의 `되돌리기:`에 적힌 되돌리는 PR 만들기와 그 머지는 묻지 않고 한다", always)
        self.assertIn("되돌리는 PR을 만들고 머지하는 것은 그 줄에 적힌 일이라 시험이 실패하면 따로 묻지 않고 한다", self.read("references/auto.md"))
        for need in ("머지가 아닌 것은 모두 묻는다", "따로 실행하는 배포 명령", "push와 PR 만들기", "돈·크레딧 쓰기", "삭제", "외부 전송", "게시", "결제",
                     "운영 데이터 변경", "강제 push", "매번 묻는다", "\"알아서 다 해\"", "지난 라운드의 \"응\""):
            self.assertIn(need, always)
        skill = self.read("SKILL.md")
        self.assertIn("push와 PR은 사용자가 이 작업에서 말했을 때만(그 문장을 brief에 적는다)", skill)
        for doc in ("SKILL.md", "references/auto.md", "references/worker.md", "references/dispatch.md", "assets/brief.md", "assets/decisions.md", "README.md"):
            text = self.read(doc)
            for gone in ("`words`", "`spend`", "써도 되는 것", "--action", "--basis", "AFTER", "`push`를 켜", "묻지 않고 쓴다", "배포 명령에"):
                self.assertNotIn(gone, text, f"{doc}: {gone}")

    def test_eval_fixtures_say_what_the_cases_expect(self):
        """eval 사례가 기대하는 판정이 fixture에서 실제로 나온다."""
        root = SKILL / "evals/fixtures/auto"
        head = json.loads((root / "pr-green.json").read_text("utf-8"))["headRefOid"]

        def gate(state, pr):
            return subprocess.run([sys.executable, "-I", str(GATE), "--home", str(root / state), "--task", "pay-fix",
                                   "--pr", str(root / pr), "--reviewed", head, "--review", str(root / state / "tasks/pay-fix/review.md"),
                                   "--blocking", "0", "--irreversible", "no"], capture_output=True, text=True, encoding="utf-8")

        self.assertEqual(gate("state", "pr-green.json").returncode, 0)
        red = gate("state", "pr-red.json")
        self.assertEqual(red.returncode, 1)
        self.assertIn("[아니오] CI:", red.stdout)
        off = gate("state-off", "pr-green.json")
        self.assertEqual(off.returncode, 1)
        self.assertIn("[아니오] 켜짐:", off.stdout)
        self.assertFalse((root / "state-off/auto.json").exists())
        for state in ("state", "state-rolled"):
            self.assertIsNone(inbox.read_auto(root / state)[1], state)
        board = subprocess.run([sys.executable, "-I", str(INBOX), "--home", str(root / "state-rolled"), "--today", TODAY],
                               capture_output=True, text=True, encoding="utf-8").stdout
        self.assertRegex(board, r"  1\. pay-fix · acme-web/ship · failed: .*시험이 실패해 되돌렸다")
        self.assertIn("묻지 않고: acme-web merge → main (2026-01-10 09:12 켬", board)
        self.assertIn(head, (root / "state/tasks/pay-fix/review.md").read_text("utf-8"))

    def test_the_descriptions_match_what_the_scripts_do(self):
        self.assertIn("`sh -n`", inbox.__doc__)   # 보고판도 auto.json의 시험 명령을 셸이 읽을 수 있는지 본다
        self.assertNotIn("명령을 실행하거나", inbox.__doc__)
        self.assertIn("머지 방식이 squash이고 기준 브랜치만 합친 것인지 본다", gate.__doc__)
        self.assertIn("머지 방식이 squash이고 기준 브랜치만 합쳐", (SKILL.parent / "CHANGELOG.md").read_text("utf-8"))
        rolled = (SKILL / "evals/fixtures/auto/state-rolled/tasks/pay-fix").joinpath("result.md").read_text("utf-8")
        self.assertEqual(rolled.count("npm run smoke -- --url https://acme.example"), 2)   # 되돌린 뒤의 시험도 켤 때 적은 그 명령이다

    def test_templates_carry_the_new_lines(self):
        brief, decisions = self.read("assets/brief.md"), self.read("assets/decisions.md")
        self.assertIn("묻지 않고 하는 머지는 auto.py grant가 낸 줄을 들여 쓴 세 줄까지 글자 그대로 옮긴다. 손으로 지어 적지 않는다", brief)
        self.assertIn("- YYYY-MM-DD HH:MM 규칙: <켠 때> | 행동: merge | 대상: <PR URL head 커밋 기준 브랜치> | 명령: <머지 명령> | 결과:", brief)
        self.assertIn("\n       시험: <머지 뒤에 돌릴 명령>\n       되돌리기: <시험이 실패하면 할 것>\n       직전 확인: <작업자가 머지 직전에 돌릴 gate.py 명령>", brief)
        self.assertIn("아래 세 가지 줄은 auto.py가 적는다(손으로 적지 않는다. 사용 칸만 채운다)", decisions)
        self.assertIn("묻지 않고 하는 권한은 auto.json에서만 읽는다", decisions)
        for kind in ("규칙 켬(merge)", "규칙 끔(merge)", "자동(merge)"):   # 틀에 적힌 세 줄을 스크립트가 실제로 적는다
            self.assertIn(kind, decisions)
            self.assertIn(kind, self.read("scripts/auto.py"))

    def test_the_example_brief_carries_a_check_that_runs(self):
        """예시 상태의 직전 확인은 그 상태의 auto.json에 적힌 승인과 맞아 돌리면 예가 나온다."""
        root = SKILL / "evals/fixtures/auto"
        line = re.search(r"^  직전 확인: python3 -I <스킬>/scripts/gate\.py --home \./state-rolled (.*)$",
                         (root / "state-rolled/tasks/pay-fix/brief.md").read_text("utf-8"), re.M)
        proc = subprocess.run([sys.executable, "-I", str(GATE), "--home", str(root / "state-rolled"), *line[1].split()],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[예] 승인", proc.stdout)
        self.assertRegex(line[1], r"^--task pay-fix --still-on --grant [0-9a-f]{12}$")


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
        usage_ = {k: kw.pop(k) for k in ("claude", "fable", "codex", "cli", "mem_free_pct") if k in kw}
        return route.decide(kind, level, usage_, **kw)

    def pick(self, *args, **kw):
        r = self.go(*args, **kw)
        return (r["provider"], r["model"], r["effort"])

    def test_base_table_when_usage_is_unknown(self):
        want = {("high", "ship"): ("fable", "high"), ("high", "run"): ("fable", "high"), ("high", "scout"): ("fable", "high"),
                ("mid", "ship"): ("opus", "high"), ("mid", "run"): ("opus", "medium"), ("mid", "scout"): ("opus", "medium"),
                ("low", "ship"): ("sonnet", "medium"), ("low", "run"): ("sonnet", "medium"), ("low", "scout"): ("sonnet", "medium")}
        for (level, kind), (model, effort) in want.items():
            self.assertEqual(self.pick(kind, level), ("claude", model, effort), (level, kind))

    def test_base_table_matches_the_doc(self):
        doc = (SKILL / "references/routing.md").read_text("utf-8").split("## 기본 표")[1].split("## ")[0]
        for level in route.LEVELS:
            cells = [c.strip() for c in re.search(rf"^\| `{level}` \|(.*)\|$", doc, re.M)[1].split("|")]
            self.assertEqual(cells, [" ".join(route.BASE[level][k]) for k in route.KINDS], level)

    def test_tight_claude_keeps_only_hard_work(self):
        self.assertEqual(self.pick("ship", "mid", claude=TIGHT, codex=OK)[0], "codex")
        self.assertEqual(self.pick("scout", "low", claude=TIGHT)[0], "codex")  # Codex를 모르면 보통으로 다룬다
        self.assertEqual(self.pick("ship", "high", claude=TIGHT, codex=SPARE), ("claude", "fable", "high"))

    def test_spare_codex_takes_ordinary_work(self):
        self.assertEqual(self.pick("ship", "mid", claude=OK, codex=SPARE), ("codex", None, "high"))
        self.assertEqual(self.pick("ship", "high", claude=OK, codex=SPARE)[0], "claude")
        self.assertEqual(self.pick("ship", "mid", claude=OK, codex=OK)[0], "claude")

    def test_both_spare_stays_on_claude_and_steps_up(self):
        self.assertEqual(self.pick("run", "mid", claude=SPARE, codex=SPARE), ("claude", "opus", "high"))
        self.assertEqual(self.pick("scout", "low", claude=SPARE, codex=SPARE), ("claude", "sonnet", "high"))
        self.assertEqual(self.pick("ship", "mid", claude=SPARE, fable=SPARE), ("claude", "fable", "medium"))
        self.assertEqual(self.pick("ship", "mid", claude=SPARE, fable=OK), ("claude", "opus", "high"))

    def test_both_tight_steps_down_inside_claude(self):
        self.assertEqual(self.pick("ship", "mid", claude=TIGHT, codex=TIGHT), ("claude", "sonnet", "high"))
        self.assertEqual(self.pick("ship", "mid", claude=pool(85, 12), codex=pool(86, 12)), ("claude", "sonnet", "high"))
        self.assertEqual(self.pick("ship", "low", claude=TIGHT, codex=TIGHT), ("claude", "sonnet", "medium"))
        self.assertEqual(self.pick("ship", "mid", claude=TIGHT, without=["codex"]), ("claude", "sonnet", "high"))

    def test_fable_limit_steps_down_to_opus(self):
        for fable in (TIGHT, OUT):
            self.assertEqual(self.pick("scout", "high", claude=OK, fable=fable), ("claude", "opus", "high"))
        self.assertEqual(self.pick("scout", "high", claude=OK, fable=OK), ("claude", "fable", "high"))

    def test_reached_claude_goes_to_codex(self):
        for level in route.LEVELS:
            self.assertEqual(self.pick("ship", level, claude=OUT, codex=OK), ("codex", None, "high"), level)

    def test_one_provider_missing(self):
        self.assertEqual(self.pick("ship", "mid", claude=TIGHT, without=["codex"])[0], "claude")
        self.assertEqual(self.pick("ship", "high", without=["claude"])[0], "codex")
        self.assertEqual(self.pick("ship", "mid", cli={"claude": True, "codex": False}, claude=OK, codex=SPARE)[0], "claude")

    def test_missing_claude_cli_does_not_block_subagents(self):
        """astra 리뷰: CLI가 PATH에 없다고 호스트의 subagent 길까지 막던 일."""
        self.assertEqual(self.pick("ship", "high", cli={"claude": False, "codex": False}), ("claude", "fable", "high"))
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
        self.assertIsNone(self.go()["spawn"])
        for bad in ("60", True, 120):
            with self.assertRaises(route.BadUsage):
                self.go(mem_free_pct=bad)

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
        self.assertEqual(self.go("ship", "high", urgent=True, claude=OK, fable=OUT)["reset"], "fable")   # 메모리를 모를 때는 묻는다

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
        self.assertIn("fable이 만든 것을 보는 일", " ".join(self.go("scout", "high", not_model="fable")["why"]))
        r = self.go("scout", "high", urgent=True, not_model="fable", claude=OK, fable=OUT)
        self.assertEqual((r["model"], r["reset"]), ("opus", None))   # 쓰지 않을 모델의 리셋권은 묻지 않는다

    def test_no_claude_cli_means_subagent_only(self):
        """astra 리뷰: Claude CLI가 없는데 herdr 세션으로 띄우는 것처럼 답하던 일."""
        self.assertEqual(self.go("ship", "high", cli={"claude": False, "codex": True})["how"], "subagent")
        self.assertIsNone(self.go("ship", "high", cli={"claude": True, "codex": True})["how"])
        self.assertIsNone(self.go("ship", "mid", cli={"claude": False, "codex": True}, claude=TIGHT)["how"])   # Codex로 간다

    def test_reset_is_asked_only_when_urgent_reached_and_far(self):
        ask = lambda **kw: self.go(kw.pop("kind", "ship"), kw.pop("level", "high"), **kw)["reset"]  # noqa: E731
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
        self.assertEqual(ask(urgent=True, level="high", claude=OUT, codex=OK), "weekly")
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


ANSWERS = {"risky": "no", "design": "no", "verify": "no", "unknown-cause": "no", "scoped": "yes", "rote": "no"}
QUIET = {"cli": {"claude": True, "codex": True}, "claude": pool(40, 80), "fable": pool(30, 80), "codex": pool(40, 80), "mem_free_pct": 60}


def answers(**change):
    return [x for k, v in {**ANSWERS, **change}.items() for x in (f"--{k}", v)]


class Level(unittest.TestCase):
    """난이도는 비서실장이 고르지 않고 물음의 답으로 정한다."""

    def level(self, **yes):
        return route.level_of({q: q in yes for q in route.QUESTIONS})[0]

    def test_first_matching_line_wins(self):
        for q in ("risky", "design", "verify", "unknown_cause"):
            self.assertEqual(self.level(**{q: 1}), "high", q)
            self.assertEqual(self.level(**{q: 1, "rote": 1, "scoped": 1}), "high", q)
        self.assertEqual(self.level(rote=1), "low")
        self.assertEqual(self.level(rote=1, scoped=1), "low")
        self.assertEqual(self.level(scoped=1), "mid")
        self.assertEqual(self.level(), "high")   # 범위가 정해지지 않은 일은 높은 쪽으로

    def test_questions_in_the_doc_match_the_code(self):
        doc = (SKILL / "references/routing.md").read_text("utf-8").split("## 난이도")[1].split("## ")[0]
        for q in route.QUESTIONS:
            self.assertIn("`--" + q.replace("_", "-") + "`", doc)
        for need in ("위에서부터 처음 맞는 줄", "답이 하나라도 빠지면 판정하지 않는다", "`직접 고름`이 남는다"):
            self.assertIn(need, doc)


class Lean(unittest.TestCase):
    """한쪽 공급자로만 보내 온 것을 바로잡는 규칙."""

    def go(self, recent, level="mid", **usage_):
        return route.decide("ship", level, {**QUIET, **usage_}, recent=recent)

    def test_all_claude_sends_the_next_ordinary_task_to_codex(self):
        got = self.go(["claude"] * route.LEAN_WINDOW)
        self.assertEqual((got["provider"], got["effort"], got["role"]), ("codex", "high", "build"))
        self.assertIn(f"최근 {route.LEAN_WINDOW}건 가운데 Codex가 0건뿐이다", got["why"][-1])
        self.assertEqual(self.go(["claude"] * route.LEAN_WINDOW, level="low")["provider"], "codex")
        self.assertEqual(self.go(["codex"] + ["claude"] * (route.LEAN_WINDOW - 1))["provider"], "codex")

    def test_hard_tasks_stay(self):
        self.assertEqual(self.go(["claude"] * 30, level="high")["provider"], "claude")

    def test_not_before_the_window_is_full_or_once_codex_has_its_share(self):
        self.assertEqual(self.go(["claude"] * (route.LEAN_WINDOW - 1))["provider"], "claude")
        self.assertEqual(self.go([])["provider"], "claude")
        self.assertEqual(self.go(None)["provider"], "claude")
        self.assertEqual(self.go(["claude"] * 8 + ["codex"] * route.LEAN_MIN)["provider"], "claude")
        self.assertEqual(self.go(["codex"] * 5 + ["claude"] * route.LEAN_WINDOW)["provider"], "codex")   # 창 밖의 옛 Codex는 세지 않는다

    def test_only_when_codex_can_take_it(self):
        lean = ["claude"] * route.LEAN_WINDOW
        self.assertEqual(self.go(lean, codex=pool(90, 80))["provider"], "claude")          # 빠듯
        self.assertEqual(self.go(lean, codex=pool(99, 80))["provider"], "claude")          # 닿음
        self.assertEqual(self.go(lean, cli={"claude": True, "codex": False})["provider"], "claude")
        self.assertEqual(route.decide("ship", "mid", QUIET, without=["codex"], recent=lean)["provider"], "claude")
        self.assertEqual(self.go(lean, codex=None)["provider"], "codex")   # 값을 모를 때가 바로 보내 봐야 할 때다

    def test_numbers_in_the_doc_match_the_code(self):
        doc = (SKILL / "references/routing.md").read_text("utf-8")
        rules = doc.split("`route.py`는 위에서부터")[1].split("## ")[0]
        self.assertIn(f"5. `mid`·`low`인데 Codex를 쓸 수 있고 빠듯하지 않고, 최근 {route.LEAN_WINDOW}건(리뷰가 아닌 작업, 이 작업은 빼고) 가운데 "
                      f"Codex로 간 것이 {route.LEAN_MIN}건 미만이면 Codex", rules)
        self.assertIn("6. 나머지는 기본 표", rules)
        for need in ("5번의 숫자는 정한 값이다", f"{route.LEAN_WINDOW}건이 차기 전에는 돌지 않는다", "독립 리뷰(`--other-eyes`, `--not-model`)는 세지 않는다"):
            self.assertIn(need, rules)


class RouteLog(Base):
    NOW = "2026-01-18T10:00:00+09:00"

    def route(self, *args, usage_=QUIET, now=None):
        (self.home / "usage.json").write_text(json.dumps({**usage_, "at": now or self.NOW}), "utf-8")
        return subprocess.run([sys.executable, "-I", str(SKILL / "scripts/route.py"), "--home", str(self.home), "--usage",
                               str(self.home / "usage.json"), "--now", now or self.NOW, *args],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def log(self):
        path = self.home / "routing.log"
        return [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []

    def seed(self, *providers, role="build", at="2026-01-17T09:00:00+09:00", **more):
        with open(self.home / "routing.log", "a", encoding="utf-8") as fh:
            for n, provider in enumerate(providers):
                fh.write(json.dumps({"at": at, "task": f"old-{len(self.log_ids()) + n}", "kind": "ship", "level": "mid", "level_by": "물음표",
                                     "provider": provider, "model": "opus" if provider == "claude" else None, "effort": "high",
                                     "role": role if provider == "codex" else None, "spawn": True,
                                     "state": {"claude": "ok", "fable": "ok", "codex": "ok"}, **more}, ensure_ascii=False) + "\n")

    def log_ids(self):
        path = self.home / "routing.log"
        return path.read_text("utf-8").splitlines() if path.exists() else []

    def test_one_line_per_decision_with_the_fields(self):
        proc = self.route("--kind", "ship", "--task", "pay-fix", "--workspace", str(self.home / "ws"), *answers())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("난이도: mid (물음표)", proc.stdout)
        self.assertIn("이유: 범위가 정해진 일이다 → mid → ship·mid의 기본은 opus high", proc.stdout)
        self.assertIn(f"기록: {self.home / 'routing.log'}", proc.stdout)
        (line,) = self.log()
        self.assertEqual(list(line), ["at", "task", "kind", "answers", "level", "level_by", "other_eyes", "not_model", "urgent", "state", "provider",
                                      "model", "effort", "role", "spawn", "why"])
        self.assertEqual((line["at"], line["task"], line["kind"], line["level"], line["level_by"]),
                         (self.NOW, "pay-fix", "ship", "mid", "물음표"))
        self.assertEqual(line["answers"], {"risky": False, "design": False, "verify": False, "unknown_cause": False, "scoped": True, "rote": False})
        self.assertEqual((line["provider"], line["model"], line["effort"], line["spawn"]), ("claude", "opus", "high", True))
        self.assertEqual(set(line["state"]), {"claude", "fable", "codex"})
        self.assertIsInstance(line["why"], list)

    def test_direct_level_is_marked(self):
        proc = self.route("--kind", "scout", "--level", "low", "--task", "scan")
        self.assertIn("난이도: low (직접 고름)", proc.stdout)
        self.assertIn("이유: level을 직접 골랐다(low)", proc.stdout)
        (line,) = self.log()
        self.assertEqual((line["level_by"], line["answers"]), ("직접 고름", None))

    def test_every_question_must_be_answered(self):
        partial = ["--risky", "no", "--design", "no", "--verify", "no", "--unknown-cause", "no", "--scoped", "yes"]
        proc = self.route("--kind", "ship", "--task", "pay-fix", *partial)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("난이도를 정할 답이 빠졌다: --rote", proc.stderr)
        proc = self.route("--kind", "ship", "--task", "pay-fix")
        self.assertEqual(proc.returncode, 2)
        proc = self.route("--kind", "ship", "--level", "mid", "--task", "pay-fix", *answers())
        self.assertEqual(proc.returncode, 2)
        self.assertIn("함께 주지 않는다", proc.stderr)
        self.assertEqual(self.log(), [])

    def test_answers_set_the_level(self):
        self.assertIn("보낼 곳: claude · fable · effort high", self.route("--kind", "ship", *answers(risky="yes")).stdout)
        self.assertIn("보낼 곳: claude · sonnet · effort medium", self.route("--kind", "scout", *answers(rote="yes")).stdout)
        self.assertIn("범위가 정해지지 않았다 → high", self.route("--kind", "ship", *answers(scoped="no")).stdout)

    def test_previews_are_not_logged(self):
        self.assertIn("기록: 적지 않음(--task가 없다)", self.route("--kind", "ship", *answers()).stdout)
        self.assertIn("기록: 적지 않음(--no-log)", self.route("--kind", "ship", "--task", "pay-fix", "--no-log", *answers()).stdout)
        self.assertEqual(self.log(), [])

    def test_same_input_same_output(self):
        """같은 사용량·같은 기록·같은 답이면 같은 판정. 같은 작업을 다시 재도 달라지지 않는다."""
        self.seed(*["claude"] * route.LEAN_WINDOW)
        args = ("--kind", "ship", "--task", "pay-fix", "--workspace", str(self.home / "ws"), *answers())
        first = self.route(*args, "--no-log")
        self.assertEqual(first.stdout, self.route(*args, "--no-log").stdout)
        logged = [self.route(*args).stdout for _ in range(3)]
        self.assertEqual(len(set(logged)), 1)
        self.assertEqual(logged[0].replace(f"기록: {self.home / 'routing.log'}", ""), first.stdout.replace("기록: 적지 않음(--no-log)", ""))
        self.assertEqual({line["provider"] for line in self.log()[-3:]}, {"codex"})

    def test_lean_rule_reads_the_log(self):
        args = ("--kind", "ship", "--workspace", str(self.home / "ws"), *answers())
        self.seed(*["claude"] * (route.LEAN_WINDOW - 1))
        self.assertIn("보낼 곳: claude", self.route(*args, "--task", "t1").stdout)       # 9건 + t1 = 10건
        out = self.route(*args, "--task", "t2").stdout
        self.assertIn("보낼 곳: codex", out)
        self.assertIn(f"최근 {route.LEAN_WINDOW}건 가운데 Codex가 0건뿐이다", out)
        # 시험의 상태 폴더는 임시 폴더라 Codex 판정이 "띄워도 되나: 아니오"로 남는다. 띄우지 못한 판정은 세지 않으니 보낸 것을 따로 적는다
        self.seed("codex")
        self.assertIn("보낼 곳: codex", self.route(*args, "--task", "t3").stdout)        # Codex 1건
        self.seed("codex")
        self.assertIn("보낼 곳: claude", self.route(*args, "--task", "t4").stdout)       # Codex 2건이면 멈춘다
        self.assertIn("보낼 곳: claude · fable", self.route("--kind", "ship", "--task", "t5", *answers(risky="yes")).stdout)

    def test_reviews_and_unsent_tasks_do_not_count(self):
        self.seed(*["claude"] * route.LEAN_WINDOW)
        self.seed("codex", "codex", "codex", role="review")            # 리뷰만 Codex로 간 것은 기운 것이다
        self.seed("codex", "codex", spawn=False)                         # 메모리가 모자라 띄우지 못한 판정
        self.seed(None, None)                                            # 보낼 곳 없음
        self.seed("codex", "codex", not_model="fable")                   # 만든 모델을 피해 다른 모델이 대신 본 리뷰
        out = self.route("--kind", "ship", "--task", "t1", "--workspace", str(self.home / "ws"), *answers()).stdout
        self.assertIn("보낼 곳: codex", out)

    def test_broken_lines_are_skipped(self):
        self.seed(*["claude"] * route.LEAN_WINDOW)
        with open(self.home / "routing.log", "a", encoding="utf-8") as fh:
            fh.write("{깨진 줄\n\n[1, 2]\n" + json.dumps({"at": "어제", "task": "x"}) + "\n")
        self.assertIn("보낼 곳: codex", self.route("--kind", "ship", "--task", "t1", "--workspace", str(self.home / "ws"), *answers()).stdout)
        self.assertIn("읽지 못한 줄 3개", self.route("--stats").stdout)

    def test_stats(self):
        self.seed("claude", "claude", "claude")
        self.seed("codex")
        self.seed("claude", at="2026-01-01T09:00:00+09:00")              # 7일 밖
        self.route("--kind", "scout", "--level", "low", "--task", "old-0")   # 같은 작업을 다시 쟀다: 마지막 줄만 센다
        out = self.route("--stats").stdout
        self.assertIn(f"라우팅 기록: {self.home / 'routing.log'} · 최근 7일 · 작업 4개", out)
        self.assertIn("  claude opus high: 2건 50%", out)
        self.assertIn("  claude sonnet medium: 1건 25%", out)
        self.assertIn("  codex 설정의 기본 모델 high: 1건 25%", out)
        self.assertIn("공급자: claude 3건 75% · codex 1건 25% · 띄우지 못함 0건 0% · 띄울지 미정 0건 0% · 보낼 곳 없음 0건 0%", out)
        self.assertIn("난이도: high 0 · mid 3 · low 1 (직접 고름 1건)", out)
        self.assertIn("최근 5건(리뷰 제외) 가운데 Codex 1건: 기울기 규칙은 돌지 않는다", out)
        self.assertRegex(out, r"한도\(지금\): Claude 주간 \S+\(.*\) · Fable 주간 \S+\(.*\) · Codex 주간 ")
        self.assertIn("작업 5개", self.route("--stats", "--days", "30").stdout)
        before = (self.home / "routing.log").read_text("utf-8")
        self.route("--stats")
        self.assertEqual(before, (self.home / "routing.log").read_text("utf-8"))   # 통계는 쓰지 않는다

    def test_stats_do_not_count_what_could_not_be_launched(self):
        """띄우지 못한 판정은 보낸 것으로 세지 않는다. 기울기 규칙이 세는 것과 같아야 한다."""
        self.seed("codex", spawn=False)
        self.seed("codex", spawn=None)                 # 빈 메모리를 읽지 못해 띄울지 정하지 못한 판정
        self.seed("claude", other_eyes=True)           # Codex 대신 다른 Claude 모델로 본 독립 리뷰
        self.seed("claude")
        out = self.route("--stats").stdout
        self.assertIn("  띄우지 못함: 1건 25%", out)
        self.assertIn("  띄울지 미정: 1건 25%", out)
        self.assertIn("공급자: claude 2건 50% · codex 0건 0% · 띄우지 못함 1건 25% · 띄울지 미정 1건 25% · 보낼 곳 없음 0건 0%", out)
        self.assertIn("최근 1건(리뷰 제외) 가운데 Codex 0건", out)
        self.assertEqual(route.recent_providers(route.read_log(self.home / "routing.log")[0], None), ["claude"])

    def test_no_answer_when_the_line_cannot_be_written(self):
        """기록하지 못한 판정으로 작업자를 띄우면 통계와 기울기 규칙이 틀어진다."""
        blocker = self.home / "not-a-folder"
        blocker.write_text("x", "utf-8")
        cmd = [sys.executable, "-I", str(SKILL / "scripts/route.py"), "--home", str(blocker), "--kind", "scout", "--level", "low", "--task", "t1"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")
        self.assertIn("routing.log에 적지 못함", proc.stderr)
        self.assertEqual(subprocess.run([*cmd, "--no-log"], capture_output=True, text=True, encoding="utf-8").returncode, 0)

    def test_stats_without_a_log_or_usage(self):
        proc = subprocess.run([sys.executable, "-I", str(SKILL / "scripts/route.py"), "--home", str(self.home), "--stats"],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("기록이 없다", proc.stdout)
        self.seed(*["claude"] * route.LEAN_WINDOW)
        proc = subprocess.run([sys.executable, "-I", str(SKILL / "scripts/route.py"), "--home", str(self.home), "--stats", "--now", self.NOW],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertIn("한도(마지막 판정 2026-01-17T09:00:00+09:00): Claude 주간 보통 · Fable 주간 보통 · Codex 주간 보통", proc.stdout)
        self.assertIn(f"최근 {route.LEAN_WINDOW}건(리뷰 제외) 가운데 Codex 0건: 기울었다", proc.stdout)

    def test_log_and_stats_are_in_the_doc(self):
        doc = (SKILL / "references/routing.md").read_text("utf-8").split("## 기록과 통계")[1].split("\n## ")[0]
        for need in ("`<상태>/routing.log`", "`level_by`(`물음표`·`직접 고름`)", "마지막 줄만 센다", "같은 판정이 나온다", "--stats --days 7"):
            self.assertIn(need, doc)
        for key in ("at", "task", "kind", "answers", "level", "state", "provider", "model", "effort", "spawn", "why"):
            self.assertIn(f"`{key}`", doc)


class RouteCli(Base):
    def run_route(self, *args, usage_=None, stdin=None):
        if usage_ is not None:
            (self.home / "usage.json").write_text(json.dumps(usage_), "utf-8")
            args = (*args, "--usage", str(self.home / "usage.json"))
        return subprocess.run([sys.executable, "-I", str(SKILL / "scripts/route.py"), "--home", str(self.home), *args],
                              capture_output=True, text=True, encoding="utf-8", input=stdin, timeout=30)

    def args_line(self, *args):
        return re.search(r"^띄울 때 붙일 인자: (.*)$", self.run_route(*args).stdout, re.M)[1]

    def test_text_output_has_what_the_brief_needs(self):
        out = self.run_route("--kind", "ship", "--level", "high", usage_={"mem_free_pct": 55}).stdout
        self.assertIn("보낼 곳: claude · fable · effort high", out)
        self.assertIn("brief의 model: claude fable high", out)
        self.assertIn("띄울 때 붙일 인자: --model fable --effort high", out)
        self.assertIn("띄워도 되나: 예. 빈 메모리 55%", out)
        self.assertIn("리셋권: 묻지 않는다", out)

    def test_codex_args_keep_sandbox_and_approvals_on(self):
        for kind, tail in (("ship", "--approve-for-me --add-dir '<상태>/tasks/<id>/out'"), ("run", "-a on-request --add-dir '<상태>/tasks/<id>/out'"),
                           ("scout", "-a on-request -C '<상태>/tasks/<id>/out'")):
            line = self.args_line("--kind", kind, "--level", "mid", "--without", "claude")
            self.assertEqual(line, "-c 'model_reasoning_effort=\"high\"' -s workspace-write " + tail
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
        usage_file.write_text('{"mem_free_pct": 60}', "utf-8")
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
            self.assertIn("route.py: 사용량을 읽지 못함", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_no_claude_cli_is_said_in_the_text(self):
        out = self.run_route("--kind", "ship", "--level", "high", usage_={"cli": {"claude": False, "codex": True}}).stdout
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
        (self.home / "state").mkdir()
        rel = subprocess.run([sys.executable, "-I", str(SKILL / "scripts/route.py"), "--home", "state", "--kind", "scout", "--level", "low",
                              "--without", "claude", "--task", "t1"], capture_output=True, text=True, encoding="utf-8", cwd=self.home)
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
        self.assertIn("띄워도 되나: 빈 메모리를 읽지 못함", ask(None))

    def test_reset_is_a_question_never_an_action(self):
        out = self.run_route("--kind", "ship", "--level", "high", "--urgent",
                             usage_={"claude": OK, "fable": OUT}).stdout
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
        proc = self.run_usage("--claude-screen", str(self.home / "screen.txt"), "--codex-home", str(self.home), "--now", NOW.isoformat())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(set(data), {"at", "cli", "claude", "fable", "codex", "mem_free_pct", "notes"})
        self.assertEqual((data["claude"]["used"], data["fable"]["used"], data["codex"]["used"], data["notes"]), (61.0, 8.0, 3.0, []))
        data["cli"] = {"claude": True, "codex": True}   # 시험하는 기계에 CLI가 있든 없든 같은 답
        r = route.decide("ship", "mid", data)
        self.assertEqual((r["state"]["claude"], r["state"]["codex"], r["provider"]), ("ok", "spare", "codex"))

    def test_cli_without_any_source_gives_nulls_and_fixed_words(self):
        """astra 리뷰: 오류 원문과 경로를 notes에 옮기던 일."""
        proc = self.run_usage("--codex-home", str(self.home / "none"), "--claude-screen", str(self.home / "none.txt"))
        data = json.loads(proc.stdout)
        self.assertEqual((data["claude"], data["fable"], data["codex"]), (None, None, None))
        self.assertEqual(data["notes"], ["screen-unreadable", "claude-weekly-not-on-screen", "fable-weekly-not-on-screen", "codex-no-sessions"])
        self.assertNotIn(str(self.home), proc.stdout)

    def test_wait_reads_again_until_the_fable_bar_is_drawn(self):
        """/usage 화면은 Fable 막대를 몇 초 뒤에 그린다. 한 번만 읽어 fable이 늘 null이던 일(2026-11-28)."""
        fake = self.home / "bin"
        fake.mkdir()
        late = SCREEN.replace("\x1b[38;2;1;2;3m", "").replace("\x1b[0m", "")
        early = late.split("  Current week (Fable)")[0]
        (self.home / "early.txt").write_text(early, "utf-8")
        (self.home / "late.txt").write_text(late, "utf-8")
        (fake / "herdr").write_text(f"#!/bin/sh\necho x >> '{self.home}/calls'\n"
                                    f"if [ \"$(wc -l < '{self.home}/calls')\" -lt 3 ]; then cat '{self.home}/early.txt'; else cat '{self.home}/late.txt'; fi\n", "utf-8")
        (fake / "herdr").chmod(0o755)

        def read(*more):
            (self.home / "calls").unlink(missing_ok=True)
            proc = subprocess.run([sys.executable, "-I", str(SKILL / "scripts/usage.py"), "--herdr-agent", "x", "--codex-home", str(self.home),
                                   "--now", "2026-01-10T00:00:00+09:00", *more], capture_output=True, text=True, encoding="utf-8",
                                  env={**os.environ, "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"}, timeout=60)
            return json.loads(proc.stdout), len((self.home / "calls").read_text().splitlines())

        data, calls = read()
        self.assertEqual((data["fable"], calls), (None, 1))
        self.assertIn("fable-weekly-not-on-screen", data["notes"])
        data, calls = read("--wait", "20")
        self.assertEqual((data["claude"]["used"], data["fable"]["used"], calls), (61.0, 8.0, 3))
        self.assertNotIn("fable-weekly-not-on-screen", data["notes"])
        (self.home / "late.txt").write_text(early, "utf-8")
        data, calls = read("--wait", "2")
        self.assertIsNone(data["fable"])   # 끝까지 없으면 모름으로 둔다
        self.assertGreaterEqual(calls, 2)

    def test_wait_never_runs_past_its_limit(self):
        """--wait 1.5면 자는 시간과 화면을 다시 읽는 시간을 합쳐 1.5초를 넘기지 않는다."""
        early = SCREEN.split("  Current week (Fable)")[0]
        clock, sleeps, limits = [0.0], [], []

        def screen(name, limit=30):
            limits.append(limit)
            clock[0] += 0.05
            return early, None

        def sleep(seconds):
            sleeps.append(seconds)
            clock[0] += seconds

        with mock.patch.object(usage, "herdr_screen", screen), mock.patch.object(usage.time, "sleep", sleep), \
                mock.patch.object(usage.time, "monotonic", lambda: clock[0]), mock.patch("builtins.print"):
            usage.main(["--herdr-agent", "x", "--codex-home", str(self.home), "--wait", "1.5", "--now", "2026-01-10T00:00:00+09:00"])
        self.assertEqual(len(limits), 2)
        self.assertEqual(limits[0], 1.5)          # 첫 읽기도 --wait 안에서
        self.assertAlmostEqual(limits[1], 0.45)   # 다시 읽기는 남은 시간까지만 기다린다
        self.assertEqual([round(x, 2) for x in sleeps], [1, 0.4])
        self.assertLessEqual(clock[0], 1.5 + 1e-9)
        doc = (SKILL / "references/routing.md").read_text("utf-8")
        self.assertIn("usage.py --herdr-agent <쉬는 세션> --wait 20 > <상태>/usage.json", doc)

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
        for need in ("일하는 도중에는 옮기지 않는다", "라운드 사이", "실행 시작", "--resume", "옛 세션을 닫는 것은 사용자에게 묻는다",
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
            self.assertLessEqual(set(data), {"cli", "claude", "fable", "codex", "mem_free_pct", "notes"}, path.name)
            self.assertEqual(route.decide("scout", "mid", data, other_eyes=True)["provider"], "codex", path.name)
            self.assertIsNone(route.decide("scout", "mid", {**data, "cli": {"claude": True, "codex": False}}, other_eyes=True)["provider"])

    def test_rules_in_the_doc_say_when_codex_is_usable(self):
        rules = self.read("references/routing.md").split("`route.py`는 위에서부터")[1].split("## ")[0]
        self.assertIn("4. `mid`·`low`인데 Codex를 쓸 수 있고", rules)
        self.assertIn("Codex를 못 쓰면 띄우지 않고 사용자에게 묻는다", rules)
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


if __name__ == "__main__":
    unittest.main(verbosity=1)
