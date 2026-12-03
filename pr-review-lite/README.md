# PR Review Lite

열린 PR과 최근에 업데이트된 닫힌 PR을 하나의 `REVIEW.md`에 모아요. GitHub Actions에서 위험 점수와 등급을 게시하고, Codex를 설정하면 의도·영향받는 아키텍처·변경 줄에 대한 코멘트도 달아요.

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
python3 setup.py "$TARGET" --apply
```

`--dry-run`은 설치 경로 두 개를 보여줘요. 옵션을 생략해도 미리보기로 동작해요. `--apply`는 `.github/pr-review-lite/review.py`와 `.github/workflows/pr-review-lite.yml`을 만들어요. 내용이 같은 파일은 그대로 두고, 다른 내용이 있으면 설치를 중단해요.

### 예시 PR과 `REVIEW.md` 확인하기

```sh
python3 -I examples/demo.py --out out/demo
python3 "$TARGET/.github/pr-review-lite/review.py" local out/demo/tiny-store \
  --base main --head fix/payment-minimum > out/demo/payment-risk.json
```

`out/demo/REVIEW.md`에 예시 PR 두 건이 위험도순으로 들어가요. `out/demo/pr-ui.html`에는 UI 변경 8점(LOW), `out/demo/pr-payment.html`에는 결제 변경 72점(HIGH)이 나와요. 점수는 로컬 Git diff로 계산해요. 두 화면의 의도, 아키텍처, 인라인 코멘트에는 저장된 예시 답변을 써요. 두 번째 명령은 설치한 스크립트로 같은 결제 브랜치의 점수만 계산해요. `local`에 `--title`을 생략하면 `--head` 커밋의 제목을 써요.

### 내 GitHub 저장소에서 사용하기

1. `TARGET`에 설치할 로컬 저장소의 루트 경로를 넣고 `python3 setup.py "$TARGET" --apply`를 실행해요.
2. 대상 저장소에서 설치된 두 파일을 커밋하고 기본 브랜치에 반영해요.
3. 기본 브랜치를 대상으로 리뷰 준비가 된 PR을 열거나 업데이트하면 Actions가 `risk:low`, `risk:medium`, `risk:high` 중 하나를 붙이고 리뷰를 남겨요. 기존 PR에도 다시 열기, 새 커밋, 설명 수정 등 지원하는 이벤트가 필요해요.

리뷰 첫 줄에서 전체 신호와 위험 점수를 확인해요. 위험, 의도, 아키텍처, 테스트, 인라인 지적 중 가장 높은 신호가 전체 판정이에요. 인라인은 🔴 막음(버그·보안·데이터 손실), 🟠 고치면 좋음, ⚪ 사소로 표시해요. **현재 PR 커밋의 CI가 통과하고 전체 판정이 🟢 또는 🟠이면 머지해도 돼요.** 키가 없어도 같은 표에 위험 점수와 CI를 보여줘요.

CI를 마친 뒤 자동으로 머지하려면 쓰기 권한이 있는 환경에서 아래 명령을 실행해요. `OWNER/REPO`, `PR_NUMBER`, `HEAD_SHA`를 실제 값으로 바꿔요. 리뷰를 남긴 뒤 현재 커밋의 GitHub 체크와 상태를 다시 확인하고, 기준을 만족하면 GitHub에 머지를 요청해요. 진행 중인 체크가 있거나 성공한 체크를 확인할 수 없으면 대기해요.

```sh
python3 kit/review.py github OWNER/REPO PR_NUMBER --head HEAD_SHA --post --merge-if-ready
```

여러 PR을 한 파일로 보려면 `gh`를 설치하고 `gh auth login`으로 로그인해요. 키트 루트에서 `OWNER/REPO`를 내 저장소로 바꿔 실행해요. 열린 PR 전체와 최근 30일 안에 업데이트된 닫힌 PR을 위험도순으로 정리하고, 각 PR에 확인 질문을 붙여요.

```sh
python3 kit/review.py review-md --repo OWNER/REPO --days 30 --out REVIEW.md
```

위험 점수는 경로, 변경 규모, diff 확인 가능 여부를 반영해요. **잎 / LOW**는 0–24점, **중간 / MEDIUM**은 25–69점, **줄기 / HIGH**는 70–100점이에요. 결제·권한·마이그레이션처럼 민감한 경로의 동작 변경은 72점에서 시작해요.

Codex 리뷰는 선택 사항이에요. 키를 등록하지 않으면 Actions는 위험 점수와 등급을 게시해요. 리뷰를 켜려면 대상 저장소의 **Settings → Secrets and variables → Actions**에 `PR_REVIEW_OPENAI_API_KEY` 시크릿을 등록해요. `PR_REVIEW_MODEL`로 사용할 모델을, `PR_REVIEW_LANGUAGE`로 리뷰 언어(기본값 `Korean`)를 지정할 수 있어요. 리뷰를 켜면 포크 PR을 포함해 대상 PR의 제목, 본문, diff를 합쳐 최대 100 KB까지 OpenAI Responses API로 보내요. diff가 불완전하거나 한도를 넘거나 모델 응답을 받지 못하면 위험 점수와 등급을 게시해요.

## English

PR Review Lite collects open and recently updated closed pull requests in one `REVIEW.md`. Its GitHub Actions workflow posts a risk score and grade. Optional Codex review adds intent, affected architecture, and comments on changed lines.

### Try an installation in a temporary checkout

Use Python 3.11+ and Git. This example runs without a GitHub login or API key.

```sh
git clone https://github.com/jha0313/skills_repo.git
cd skills_repo/pr-review-lite
TARGET=$(mktemp -d)/example-repo
git init -b main "$TARGET"
python3 setup.py "$TARGET" --dry-run
python3 setup.py "$TARGET" --apply
```

Setup defaults to a preview. `--apply` creates `.github/pr-review-lite/review.py` and `.github/workflows/pr-review-lite.yml`. Rerunning it keeps identical files and stops if a destination has different contents.

### Run the example PRs and read `REVIEW.md`

```sh
python3 -I examples/demo.py --out out/demo
python3 "$TARGET/.github/pr-review-lite/review.py" local out/demo/tiny-store \
  --base main --head fix/payment-minimum > out/demo/payment-risk.json
```

Read `out/demo/REVIEW.md` for both PRs in risk order. Open `out/demo/pr-ui.html` for the UI change (8, LOW) or `out/demo/pr-payment.html` for the payment change (72, HIGH). The scores come from local Git diffs. The intent, architecture, and inline comments use saved example responses. The second command uses the installed script to score the payment branch without a model. When you omit `--title`, `local` uses the head commit subject.

### Use it on GitHub

1. Set `TARGET` to the root of your repository checkout and run `python3 setup.py "$TARGET" --apply`.
2. Commit both installed files in the target repository and get them onto its default branch.
3. Open or update a ready-for-review PR targeting the default branch. Actions applies `risk:low`, `risk:medium`, or `risk:high` and posts a comment review. Existing PRs need a supported event such as a reopen, a new commit, or a description edit.

The review opens with the overall signal and risk score. The highest signal across risk, intent, architecture, tests, and inline findings sets the overall color. Inline findings are 🔴 blocking (bugs, security issues, or data loss), 🟠 suggestions, or ⚪ minor. **The merge gate requires passing CI on the current PR head and a 🟢 or 🟠 overall signal.** Without an API key, the same table shows risk and CI.

To merge automatically after CI, run the command below with merge permissions and replace `OWNER/REPO`, `PR_NUMBER`, and `HEAD_SHA`. It posts the review, rechecks GitHub checks and statuses on the current head, and requests the merge from GitHub when eligible. A pending check or the absence of any confirmed success keeps the gate closed.

```sh
python3 kit/review.py github OWNER/REPO PR_NUMBER --head HEAD_SHA --post --merge-if-ready
```

To build a report, install `gh` and run `gh auth login`. From the kit checkout, replace `OWNER/REPO` with your repository. The report includes all open PRs and closed PRs updated in the last 30 days, with a review question for each.

```sh
python3 kit/review.py review-md --repo OWNER/REPO --days 30 --out REVIEW.md
```

Risk scores use changed paths, change size, and patch availability. Grades are **LOW** (0–24), **MEDIUM** (25–69), and **HIGH** (70–100). Behavior changes in sensitive paths such as payments, permissions, and migrations start at 72.

Codex review is optional. Without a key, Actions posts the risk score and grade. To enable Codex, add an Actions secret named `PR_REVIEW_OPENAI_API_KEY` under **Settings → Secrets and variables → Actions**. Set `PR_REVIEW_MODEL` to choose the model or `PR_REVIEW_LANGUAGE` to change the review language (defaults to `Korean`). When enabled, the workflow sends the PR title, body, and diff, including for fork PRs, to the OpenAI Responses API within a combined 100 KB limit. It posts the risk score and grade when the patch is incomplete, the input exceeds the limit, or the model review is unavailable.

## 테스트 · Tests

```sh
python3 -m unittest discover -s tests -v
```
