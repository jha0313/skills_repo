# PR Review Lite

저장소의 리뷰 규칙을 `REVIEW.md` 하나에 모으고, 그 규칙으로 PR을 리뷰해요. 로컬에서는 브랜치 하나를, GitHub Actions에서는 PR마다 위험 점수와 🟢🟠🔴 표를 남겨요. Codex를 설정하면 의도·영향받는 아키텍처·변경 줄 코멘트도 달고, 고르면 🔴가 아닌 PR을 CI 통과 뒤 자동으로 머지해요.

[한국어](#한국어) · [English](#english)

## 한국어

### 임시 저장소에 설치해 보기

Python 3.11 이상과 Git이 필요해요. 아래 명령은 GitHub 로그인이나 API 키 없이 실행할 수 있어요.

```sh
git clone https://github.com/jha0313/skills_repo.git
cd skills_repo/pr-review-lite
TARGET=$(mktemp -d)/example-repo
git init -b main "$TARGET"
python3 setup.py "$TARGET" --dry-run
python3 setup.py "$TARGET" --apply --auto-merge off
```

`--dry-run`은 설치 경로 두 개를 보여줘요. 옵션을 생략해도 미리보기로 동작해요. `--apply`는 `.github/pr-review-lite/review.py`와 `.github/workflows/pr-review-lite.yml`을 만들고, `--auto-merge on` 또는 `off`를 꼭 골라야 해요. 내용이 같은 파일은 그대로 두고, 다른 내용이 있으면 설치를 중단해요.

### 예시 PR과 `REVIEW.md` 확인하기

```sh
python3 -I examples/demo.py --out out/demo
python3 kit/review.py local out/demo/tiny-store --base main --head fix/payment-minimum \
  --review-json examples/payment-review.json --markdown
```

`out/demo/REVIEW.md`는 규칙(`R-01`…), 검사 명령, 위험 경로, 있었던 일(예시 PR 두 건)을 담아요. `out/demo/pr-ui.html`에는 UI 변경 8점(LOW), `out/demo/pr-payment.html`에는 결제 변경 72점(HIGH)이 나와요. 점수는 로컬 Git diff로 계산해요. 의도, 아키텍처, 인라인 코멘트에는 저장된 예시 답변을 쓰고, 결제 지적은 `[R-01]` 규칙을 붙여요. 두 번째 명령은 같은 결제 브랜치의 🟢🟠🔴 표를 터미널에 보여줘요. `--review-json`에는 같은 모양으로 직접 쓴 리뷰를 넣을 수 있어요.

### `REVIEW.md` 만들기

키트 루트에서 `OWNER/REPO`를 내 저장소로 바꿔 실행해요. 공개 저장소는 `gh` 로그인 없이 읽어요(GitHub 익명 한도 시간당 60회). 비공개 저장소는 `gh`를 설치하고 `gh auth login`으로 로그인해요. 한도에 걸리면 PR마다 `python3 kit/review.py local REPO --base BASE --head HEAD --number N > pr-N.json`을 만들고 `--repo` 대신 `--local-json pr-*.json`을 줘요.

```sh
python3 kit/review.py review-md --repo OWNER/REPO --days 30 --out REVIEW.md
```

열린 PR 전체와 최근 30일 안에 업데이트된 닫힌 PR로 **위험 경로**와 **있었던 일** 표를 채워요. 위험 경로는 30줄, PR마다 바뀐 파일은 8개까지 적고 나머지는 개수만 적어요. 규칙이 Codex가 읽는 앞 20 KB 안에 들어가게 하려는 거예요. **규칙**과 **검사** 칸은 저장소를 읽고 직접(또는 Claude Code 스킬로) 채워요. 한 줄에 `- **R-01** · 경로 · 지킬 것 · 확인 방법` 하나예요. 다시 실행해도 이 두 칸은 그대로 남아요. 완성한 `REVIEW.md`를 저장소 루트에 커밋해요.

### 내 GitHub 저장소에서 사용하기

1. 자동 머지를 켤지 정해요. **켜기(추천):** CI가 통과하고 전체 판정이 🔴가 아니면 Actions가 그 커밋을 머지해요. CI가 진행 중이면 최대 20분 기다리고, 성공한 체크가 없거나 실패하면 머지하지 않아요. **끄기:** 리뷰와 라벨만 남겨요. `python3 setup.py "$TARGET" --dry-run`의 `PR CI:` 줄이 `none found`이면 PR에서 도는 CI가 없어 켜도 머지되지 않으니 끄기를 추천해요.
2. `TARGET`에 설치할 로컬 저장소의 루트 경로를 넣고 `python3 setup.py "$TARGET" --apply --auto-merge on`(또는 `off`)을 실행해요.
3. 설치된 두 파일과 `REVIEW.md`를 커밋하고 기본 브랜치에 반영해요.
4. 기본 브랜치를 대상으로 리뷰 준비가 된 PR을 열거나 업데이트하면 Actions가 `risk:low`, `risk:medium`, `risk:high` 중 하나를 붙이고 리뷰를 남겨요. 기존 PR에도 다시 열기, 새 커밋, 설명 수정 등 지원하는 이벤트가 필요해요.

리뷰 첫 줄에서 전체 신호와 위험 점수를 확인해요. 위험, 의도, 아키텍처, 테스트, 인라인 지적 중 가장 높은 신호가 전체 판정이에요. 인라인은 🔴 막음(버그·보안·데이터 손실), 🟠 고치면 좋음, ⚪ 사소로 표시해요. **현재 PR 커밋의 CI가 통과하고 전체 판정이 🟢 또는 🟠이면 머지해도 돼요.** 키가 없어도 같은 표에 위험 점수와 CI를 보여줘요.

자동 머지는 워크플로의 `GITHUB_TOKEN`으로 머지해요. 브랜치 보호에서 승인 리뷰를 요구하면 머지가 막혀요. 이 토큰으로 머지한 커밋은 기본 브랜치의 `push` 워크플로를 새로 시작하지 않아요. 끈 상태에서 한 PR만 같은 기준으로 머지하려면 쓰기 권한이 있는 환경에서 실행해요.

```sh
python3 kit/review.py github OWNER/REPO PR_NUMBER --head HEAD_SHA --post --merge-if-ready
```

위험 점수는 경로, 변경 규모, diff 확인 가능 여부를 반영해요. **잎 / LOW**는 0–24점, **중간 / MEDIUM**은 25–69점, **줄기 / HIGH**는 70–100점이에요. 결제·권한·마이그레이션처럼 민감한 경로의 동작 변경은 72점에서 시작해요.

### Codex 리뷰 켜기 (선택)

키를 등록하지 않으면 Actions는 위험 점수와 등급만 게시해요. 리뷰를 켜려면 대상 저장소에 OpenAI API 키를 `PR_REVIEW_OPENAI_API_KEY`라는 Actions 시크릿으로 넣어요. 다른 용도의 `OPENAI_API_KEY`가 있어도 설치만으로 PR이 전송되지 않도록 이름을 따로 써요.

- 터미널: `gh secret set PR_REVIEW_OPENAI_API_KEY -R OWNER/REPO`를 실행하고, 값을 물으면 키를 붙여 넣어요. 명령에 키를 직접 쓰지 않아요.
- 웹: 저장소 → **Settings** → **Secrets and variables** → **Actions** → **New repository secret** → Name에 `PR_REVIEW_OPENAI_API_KEY`, Secret에 키 → **Add secret**.
- 확인: `gh secret list -R OWNER/REPO`에 이름이 보이면 돼요.

선택 변수 `PR_REVIEW_MODEL`의 기본값은 `gpt-5.3-codex`, `PR_REVIEW_LANGUAGE`의 기본값은 `Korean`이에요(`gh variable set PR_REVIEW_LANGUAGE -R OWNER/REPO --body English` 또는 같은 화면의 **Variables** 탭). 리뷰를 켜면 포크 PR을 포함해 대상 PR의 제목, 본문, diff와 기본 브랜치의 `REVIEW.md`(앞 20 KB)를 합쳐 최대 100 KB까지 OpenAI Responses API로 보내요. Codex는 `REVIEW.md` 규칙을 쓴 지적에 `[R-01]`처럼 ID를 붙이고, 리뷰 끝에 `REVIEW.md 사용` 여부를 적어요. diff가 불완전하거나 한도를 넘거나 모델 응답을 받지 못하면 위험 점수와 등급을 게시하고 자동 머지는 하지 않아요.

## English

PR Review Lite keeps a repository's review rules in one `REVIEW.md` and reviews pull requests against them. Locally it reviews one branch; in GitHub Actions it posts a risk score and a 🟢🟠🔴 table on every PR. With Codex it adds intent, affected architecture, and comments on changed lines. If you opt in, it merges a non-red PR after CI passes.

### Try an installation in a temporary checkout

Use Python 3.11+ and Git. This example runs without a GitHub login or API key.

```sh
git clone https://github.com/jha0313/skills_repo.git
cd skills_repo/pr-review-lite
TARGET=$(mktemp -d)/example-repo
git init -b main "$TARGET"
python3 setup.py "$TARGET" --dry-run
python3 setup.py "$TARGET" --apply --auto-merge off
```

Setup defaults to a preview. `--apply` creates `.github/pr-review-lite/review.py` and `.github/workflows/pr-review-lite.yml` and requires `--auto-merge on` or `off`. Rerunning it keeps identical files and stops if a destination has different contents.

### Run the example PRs and read `REVIEW.md`

```sh
python3 -I examples/demo.py --out out/demo
python3 kit/review.py local out/demo/tiny-store --base main --head fix/payment-minimum \
  --review-json examples/payment-review.json --markdown
```

`out/demo/REVIEW.md` holds rules (`R-01`…), check commands, risky paths, and history for both example PRs. Open `out/demo/pr-ui.html` for the UI change (8, LOW) or `out/demo/pr-payment.html` for the payment change (72, HIGH). The scores come from local Git diffs. The intent, architecture, and inline comments use saved example responses, and the payment finding cites rule `[R-01]`. The second command prints the 🟢🟠🔴 table for the payment branch. Pass your own review in the same shape with `--review-json`.

### Build `REVIEW.md`

Run this from the kit checkout with your `OWNER/REPO`. Public repositories are read without a `gh` login (GitHub allows 60 anonymous requests an hour). For a private repository, install `gh` and run `gh auth login`. If you hit the limit, write `python3 kit/review.py local REPO --base BASE --head HEAD --number N > pr-N.json` for each PR and pass `--local-json pr-*.json` instead of `--repo`.

```sh
python3 kit/review.py review-md --repo OWNER/REPO --days 30 --out REVIEW.md
```

All open PRs and closed PRs updated in the last 30 days fill **Risky paths** and **History**. Risky paths stop at 30 lines and each PR lists up to 8 changed files, with a count for the rest, so the rules stay inside the first 20 KB that Codex reads. Fill **Rules** and **Checks** yourself (or with the Claude Code skill) after reading the repository, one `- **R-01** · path · rule · how to check` per line. Rerunning the command keeps those two sections. Commit the finished `REVIEW.md` at the repository root.

### Use it on GitHub

1. Decide on auto-merge. **On (recommended):** Actions merges the head when CI passes and the overall signal is not red. It waits up to 20 minutes for pending CI and never merges on failed CI or without a confirmed success. **Off:** Actions posts the review and label only. If the `PR CI:` line of `python3 setup.py "$TARGET" --dry-run` says `none found`, no CI runs on pull requests, so auto-merge would never merge; choose off.
2. Set `TARGET` to the root of your repository checkout and run `python3 setup.py "$TARGET" --apply --auto-merge on` (or `off`).
3. Commit both installed files and `REVIEW.md`, and get them onto the default branch.
4. Open or update a ready-for-review PR targeting the default branch. Actions applies `risk:low`, `risk:medium`, or `risk:high` and posts a comment review. Existing PRs need a supported event such as a reopen, a new commit, or a description edit.

The review opens with the overall signal and risk score. The highest signal across risk, intent, architecture, tests, and inline findings sets the overall color. Inline findings are 🔴 blocking (bugs, security issues, or data loss), 🟠 suggestions, or ⚪ minor. **The merge gate requires passing CI on the current PR head and a 🟢 or 🟠 overall signal.** Without an API key, the same table shows risk and CI.

Auto-merge uses the workflow's `GITHUB_TOKEN`. Branch protection that requires approving reviews blocks it, and a merge made with this token does not start `push` workflows on the default branch. With auto-merge off, merge one PR through the same gate from an environment with merge permissions:

```sh
python3 kit/review.py github OWNER/REPO PR_NUMBER --head HEAD_SHA --post --merge-if-ready
```

Risk scores use changed paths, change size, and patch availability. Grades are **LOW** (0–24), **MEDIUM** (25–69), and **HIGH** (70–100). Behavior changes in sensitive paths such as payments, permissions, and migrations start at 72.

### Turn on Codex review (optional)

Without a key, Actions posts the risk score and grade only. To enable Codex, store an OpenAI API key as an Actions secret named `PR_REVIEW_OPENAI_API_KEY`. The dedicated name keeps an existing `OPENAI_API_KEY` from sending PRs on install.

- Terminal: run `gh secret set PR_REVIEW_OPENAI_API_KEY -R OWNER/REPO` and paste the key when prompted. Do not put the key in the command.
- Web: repository → **Settings** → **Secrets and variables** → **Actions** → **New repository secret** → Name `PR_REVIEW_OPENAI_API_KEY`, Secret = your key → **Add secret**.
- Check: `gh secret list -R OWNER/REPO` shows the name.

Optional variables `PR_REVIEW_MODEL` and `PR_REVIEW_LANGUAGE` default to `gpt-5.3-codex` and `Korean` (`gh variable set PR_REVIEW_LANGUAGE -R OWNER/REPO --body English`, or the **Variables** tab on the same page). When enabled, the workflow sends the PR title, body, and diff, including for fork PRs, plus the first 20 KB of `REVIEW.md` from the default branch, to the OpenAI Responses API within a combined 100 KB limit. Codex tags findings that apply a rule with its ID, such as `[R-01]`, and the review notes whether `REVIEW.md` was used. When the patch is incomplete, the input exceeds the limit, or the model review is unavailable, it posts the risk score and grade and does not auto-merge.

## 테스트 · Tests

```sh
python3 -m unittest discover -s tests -v
```
