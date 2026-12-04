"""Build two local Git PR examples and render the kit's results offline."""
import argparse
import html
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
REVIEW_CLI = ROOT / "kit" / "review.py"
sys.path.insert(0, str(REVIEW_CLI.parent))
from review import GRADES, ROUTES, diff_rows, inline_label, review_md, review_summary, safe_md


CASES = [
    {
        "slug": "ui", "number": 1, "branch": "fix/keyboard-focus",
        "title": "결제 버튼에 키보드 포커스 표시",
        "body": "Tab 키로 이동해도 결제 버튼의 포커스 위치를 쉽게 찾을 수 있도록 외곽선을 추가합니다.",
        "file": "static/checkout.css",
        "change": lambda source: source + "\n.checkout-button:focus-visible {\n  outline: 3px solid #1a496d;\n  outline-offset: 3px;\n}\n",
        "commit": "Show keyboard focus on the checkout button",
    },
    {
        "slug": "payment", "number": 2, "branch": "fix/payment-minimum",
        "title": "최소 결제 금액을 $1.00으로 인하",
        "body": "소액 주문을 받을 수 있도록 최소 결제 금액을 $5.00에서 $1.00으로 낮춥니다.",
        "file": "store/payments/charge.py",
        "change": lambda source: source.replace("= 500", "= 100").replace(" < MINIMUM", " <= MINIMUM"),
        "commit": "Lower the minimum charge to one dollar",
    },
]


def run(*args, env=None):
    return subprocess.run(
        args, check=True, stdout=subprocess.PIPE, text=True, encoding="utf-8", env=env,
    ).stdout


def git(repo, *args):
    return run(
        "git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
        "-c", "user.name=Demo", "-c", "user.email=demo", *args,
        env={**os.environ, "GIT_AUTHOR_DATE": "2026-01-01T12:00:00Z",
             "GIT_COMMITTER_DATE": "2026-01-01T12:00:00Z"},
    )


def create_repo(repo):
    source = ROOT / "examples" / "storefront"
    expected = {
        path.relative_to(source).as_posix(): path.read_text()
        for path in source.rglob("*") if path.is_file() and "__pycache__" not in path.parts
    }
    if not repo.exists():
        shutil.copytree(source, repo, ignore=shutil.ignore_patterns("__pycache__"))
        git(repo, "init", "-q", "--initial-branch=main", "--template=", "--object-format=sha1")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "Create local Tiny Store demo")
        for case in CASES:
            git(repo, "switch", "-qc", case["branch"], "main")
            path = repo / case["file"]
            path.write_text(case["change"](expected[case["file"]]), encoding="utf-8")
            git(repo, "add", "--", case["file"])
            git(repo, "commit", "-qm", case["commit"])
        git(repo, "switch", "-q", "main")
    if git(repo, "rev-parse", "--show-toplevel").strip() != str(repo) or git(repo, "remote").strip():
        raise ValueError("Expected a standalone demo repository with zero remotes.")
    trees = {"main": expected}
    for case in CASES:
        trees[case["branch"]] = {**expected, case["file"]: case["change"](expected[case["file"]])}
        if git(repo, "rev-parse", f"{case['branch']}^").strip() != git(repo, "rev-parse", "main").strip():
            raise ValueError("Each demo head must have one commit on top of main.")
    for ref, files in trees.items():
        listed = git(repo, "ls-tree", "-r", "--name-only", ref).splitlines()
        if set(listed) != set(files) or any(git(repo, "show", f"{ref}:{path}") != text
                                           for path, text in files.items()):
            raise ValueError(f"Unexpected committed content at {ref}; choose a fresh output path.")


def payment_check(repo):
    cases = {"main": {100: "below_minimum", 500: "accepted"},
             "fix/payment-minimum": {99: "below_minimum", 100: "below_minimum", 101: "accepted"}}
    observations = []
    for ref, expected in cases.items():
        scope = {}
        exec(compile(git(repo, "show", f"{ref}:store/payments/charge.py"), "<demo-charge>", "exec"), scope)
        for cents, expected_result in expected.items():
            observed = scope["charge_status"](cents)
            if observed != expected_result:
                raise ValueError(f"Unexpected demo behavior for {ref} at {cents} cents.")
            observations.append(f"{ref} · {cents} cents → {observed}")
    return observations


def html_diff(file, comments):
    e = html.escape
    rows = []
    for kind, old, new, content in diff_rows(file.get("patch") or ""):
        if kind == "hunk":
            rows.append(f'<tr class="hunk"><td colspan="4">{e(content)}</td></tr>')
            continue
        sign = {"add": "+", "del": "−", "context": " "}[kind]
        rows.append(f'<tr class="{kind}"><td class="numbers">{old or ""}</td>'
                    f'<td class="numbers">{new or ""}</td><td class="sign">{sign}</td>'
                    f'<td class="code">{e(content)}</td></tr>')
        if new in comments:
            index, comment = comments[new]
            rows.append(f'<tr class="code-comments"><td colspan="4"><div class="comment-container">'
                        f'<article class="inline" id="inline-{index}" tabindex="-1">'
                        '<header><span class="avatar" aria-hidden="true">C</span>'
                        f'<strong>{e(inline_label(comment))}</strong><span class="source">예시 출력</span>'
                        f'<span class="mono">L{new}</span></header><p>{e(comment["body"])}</p>'
                        '</article></div></td></tr>')
    return (f'<article class="panel"><header class="panel-head"><code class="filename">{e(file["filename"])}</code>'
            f'</header><div class="diff-scroll" tabindex="0" aria-label="코드 변경 줄">'
            f'<table class="diff" aria-label="{e(file["filename"])} diff">{"".join(rows)}</table></div></article>')


def html_page(pr, case, css):
    e = html.escape
    risk, review = pr["risk"], pr["review"]
    grade = risk["grade"]
    slug = case["slug"]
    adds = sum(f["additions"] for f in pr["files"])
    dels = sum(f["deletions"] for f in pr["files"])
    comments = review["comments"]
    if not comments:
        raise ValueError(f"Demo inline comment does not match an added line: {slug}")
    diff = "".join(html_diff(file, {
        comment["line"]: (index, comment) for index, comment in enumerate(comments, 1)
        if comment["path"] == file["filename"]
    }) for file in pr["files"])
    _, headline, rows = review_summary(risk, review, "passed")
    summary_rows = "".join(f"<tr><th scope='row'>{e(label)}</th><td>{e(signal)}</td><td>{e(ko)}<br>{e(en)}</td></tr>"
                           for label, signal, ko, en in rows)
    reasons = " · ".join(f"<strong>+{points}</strong> {e(label.split(' / ')[0])}"
                         for points, label in risk["reasons"])
    explanation = ("서버 결제 판정 경로가 바뀝니다." if grade == "high"
                   else "브라우저의 버튼 스타일에만 적용됩니다.")
    score_color = {"high": "--negative", "medium": "--warning", "low": "--positive"}[grade]
    links = []
    for other, label in (("ui", "#1 UI 수정"), ("payment", "#2 결제 수정")):
        active = ' aria-current="page"' if slug == other else ""
        links.append(f'<a{active} href="pr-{other}.html">{label}</a>')
    return f"""<!doctype html>
<html lang="ko">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(pr["title"])} · Tiny Store</title>
<style>{css}</style>
<a class="skip" href="#main-content">본문으로 이동</a>
<header class="top"><div class="wrap">
  <div class="repo"><span class="repo-icon" aria-hidden="true">⌘</span>Tiny Store <span class="pill">로컬 데모</span></div>
  <nav class="examples" aria-label="예시 PR 전환">{"".join(links)}</nav>
</div></header>
<main id="main-content" class="wrap">
  <section class="hero" aria-labelledby="title">
    <p class="local">Pull request</p>
    <h1 id="title">{e(pr["title"])} <span>#{pr["number"]}</span></h1>
    <div class="branches"><span class="open pill">Open</span><code>{e(pr["base"]["ref"])}</code>
      <span class="branch-arrow" aria-hidden="true">←</span><code>{e(pr["head"]["ref"])}</code>
      <span class="commit mono">1 commit · {e(pr["head"]["sha"][:7])}</span></div>
    <nav class="tabs" aria-label="PR 섹션">
      <a href="#conversation">Conversation <span class="count">1</span></a>
      <a href="#files">Files changed <span class="count">{len(pr["files"])}</span></a>
    </nav>
  </section>
  <div class="layout">
    <aside class="sidebar" aria-label="PR 리뷰 세부 정보">
      <section class="panel score" style="--risk:var({score_color})" aria-labelledby="risk">
        <header class="panel-head"><h2 id="risk">위험 점수</h2></header>
        <div class="panel-body">
          <div class="score-line"><div><strong class="score-value">{risk["score"]}</strong><span class="score-unit">/ 100</span></div>
          <span class="pill {grade}">{GRADES[grade]}</span></div>
          <progress class="risk-meter" value="{risk["score"]}" max="100" aria-label="위험 점수"></progress>
          <p class="route">{ROUTES[grade]}</p><p class="risk-why">{reasons}<br>{explanation}</p>
        </div>
      </section>
      <nav class="panel panel-body output-links" aria-label="마크다운 결과">
        <a href="pr-{slug}.md">이 PR의 Markdown ↗</a><a href="REVIEW.md">전체 REVIEW.md ↗</a>
      </nav>
    </aside>
    <div class="content">
      <section class="panel" id="conversation" aria-labelledby="review-title">
        <header class="panel-head"><span class="avatar" aria-hidden="true">C</span><h2 id="review-title">Codex 리뷰</h2><span class="pill source">예시 출력 · CI 통과 가정</span></header>
        <div class="panel-body review-grid">
          <p><strong>{e(headline)}</strong></p>
          <div class="review-table-wrap">
            <table class="review-table">
              <thead><tr><th>항목 / Item</th><th>신호 / Signal</th><th>이유 / Why</th></tr></thead>
              <tbody>{summary_rows}</tbody>
            </table>
          </div>
          <details><summary>의도·아키텍처 / Details</summary>
            <p><strong>의도 / Intent</strong> · {e(review["intent"])}</p>
            <p><strong>아키텍처 / Architecture</strong> · {e(review["architecture"])}</p>
          </details>
          <a class="summary-link" href="#inline-1">인라인 코멘트 {len(comments)}개 보기 ↓</a>
        </div>
      </section>
      <section id="files" aria-labelledby="diff-title">
        <div class="diff-title"><h2 id="diff-title">Files changed</h2>
        <p>{len(pr["files"])}개 파일 · <span class="add-text">+{adds}</span> <span class="del-text">−{dels}</span></p></div>
        {diff}
      </section>
    </div>
  </div>
</main>
</html>
"""


def markdown_page(pr, case, observations):
    lines = [
        f"# #{pr['number']} {pr['title']}", "",
        f"로컬 Tiny Store · `{pr['base']['ref']}` ← `{pr['head']['ref']}`",
        f"base `{pr['base']['sha']}` · head `{pr['head']['sha']}`",
        "", review_md(pr["risk"], pr["review"], pr["review_source"] + " · CI 통과 가정 / CI pass assumed", "passed"), "",
        "## 인라인 코멘트 · 예시 출력", "",
    ]
    for comment in pr["review"]["comments"]:
        lines += [f"- `{comment['path']}:{comment['line']}` · **{inline_label(comment)}** · {safe_md(comment['body'])}"]
    if case["slug"] == "payment":
        lines += ["", "## 로컬 경계값 실행 결과", "", *[f"- {row}" for row in observations]]
    for file in pr["files"]:
        lines += ["", f"## 변경 내역 · `{file['filename']}`", "", "```diff", file["patch"], "```"]
    lines += ["", f"[PR 화면](pr-{case['slug']}.html) · [전체 REVIEW.md](REVIEW.md)", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "demo")
    out = parser.parse_args().out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    repo = out / "tiny-store"
    create_repo(repo)
    observations = payment_check(repo)
    css = (ROOT / "examples" / "demo.css").read_text()
    snapshots = []
    for case in CASES:
        slug = case["slug"]
        data = run(
            sys.executable, "-I", str(REVIEW_CLI), "local", str(repo), "--base", "main",
            "--head", case["branch"], "--number", str(case["number"]), "--title", case["title"],
            "--body", case["body"], "--fixture", str(ROOT / "examples" / f"{slug}-review.json"),
        )
        pr = json.loads(data)
        snapshot = out / f"pr-{slug}.json"
        snapshot.write_text(data, encoding="utf-8")
        snapshots.append(str(snapshot))
        (out / f"pr-{slug}.html").write_text(html_page(pr, case, css), encoding="utf-8")
        (out / f"pr-{slug}.md").write_text(markdown_page(pr, case, observations), encoding="utf-8")
        print(f"PR #{pr['number']} · {pr['risk']['score']}/100 · {pr['risk']['grade']} · "
              f"{len(pr['review']['comments'])} inline comment(s)")
    # Example hand-written rules; review-md keeps these sections and rebuilds the rest.
    (out / "REVIEW.md").write_text((ROOT / "examples" / "REVIEW.rules.md").read_text(), encoding="utf-8")
    run(sys.executable, "-I", str(REVIEW_CLI), "review-md", "--local-json", *snapshots,
        "--out", str(out / "REVIEW.md"))
    print("\n".join(observations))
    print("Git remotes: 0")


if __name__ == "__main__":
    main()
