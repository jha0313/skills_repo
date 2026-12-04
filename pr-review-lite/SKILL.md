---
name: pr-review-lite
description: "저장소의 리뷰 규칙 REVIEW.md를 만들고, 그 규칙으로 로컬 브랜치를 리뷰해 위험 점수와 🟢🟠🔴 표를 내고, GitHub Actions에 PR마다 도는 리뷰(Codex 선택, 자동 머지 선택)를 설치할 때 쓴다. 할 일 없이 '깔아서 시작해'만 받아도 쓴다."
license: MIT
---

# PR Review Lite

## 언제 쓰나

- 저장소의 리뷰 규칙(REVIEW.md)을 만들 때, 로컬 브랜치를 그 규칙으로 리뷰할 때, GitHub에서 PR마다 리뷰가 돌게 설치할 때 쓴다. 스킬 링크와 "깔아서 시작해"만 받아도 쓴다.
- 이미 열린 PR 하나를 깊게 검토만 해 달라면 이 스킬 없이 직접 검토한다.

## 순서

대상은 지금 작업 폴더의 Git 저장소(`TARGET`)이고 `OWNER/REPO`는 `git remote get-url origin`에서 읽는다. 명령은 이 스킬 폴더에서 Python 3.11 이상으로 실행한다(`python3`가 낮으면 `python3.12`처럼 있는 것을 쓴다). 사용자가 할 일을 하나만 말했으면 그 단계만 한다. "시작해"처럼 말하지 않았으면 1 → 2 → 3을 묻지 않고 이어서 하고, 묻는 것은 3의 질문 한 번뿐이다.

1. **REVIEW.md.** `python3 kit/review.py review-md --repo OWNER/REPO --days 30 --out TARGET/REVIEW.md`로 위험 경로와 있었던 일을 채운다. `gh`에 로그인하지 않았어도 공개 저장소는 그대로 읽힌다. 비공개 저장소에서 로그인 오류가 나면 사용자에게 `gh auth login`을 부탁한다. 익명 한도(HTTP 403)에 걸리면 PR마다 `kit/review.py local … --number N > pr-N.json`을 만들어 `review-md --local-json pr-*.json`으로 쓴다. 이어서 CI 설정, 테스트, 민감한 코드(결제·권한·데이터·비밀값)를 읽고 `## 규칙`에 `- **R-01** · 경로 · 지킬 것 · 확인 방법`을, `## 검사`에 실제 검사 명령을 적는다. 다시 실행해도 이 두 칸은 남는다. 완료 기준: 규칙마다 근거 파일이나 명령이 있다.
2. **로컬 리뷰.** 대상은 현재 브랜치에 기본 브랜치보다 앞선 커밋이 있으면 `origin/HEAD...HEAD`이다. 없으면 마지막 커밋을 예시로 고르고(머지 커밋이면 `HEAD^1...HEAD^2`, 아니면 `HEAD~1...HEAD`) 그렇게 골랐다고 적는다. REVIEW.md와 diff를 읽고 `examples/payment-review.json` 모양의 리뷰 JSON을 저장소 밖 임시 폴더에 쓴다. 규칙을 쓴 지적은 본문을 `[R-01]`로 시작한다. `python3 kit/review.py local TARGET --base BASE --head HEAD --review-json review.json --markdown` 출력 표를 답에 그대로 보인다. 완료 기준: 위험 점수와 위험·의도·아키텍처·테스트·인라인·전체 신호가 있는 표.
3. **GitHub 설치 질문.** `python3 setup.py TARGET --dry-run`을 먼저 실행해 설치 경로와 `PR CI:` 줄을 본다. 그다음 두 가지를 한 번에 묻고 멈춘다. 질문은 마지막 답의 끝에 추천과 함께 적는다.
   - 자동 머지: "CI가 통과하고 전체 판정이 🔴가 아니면 Actions가 바로 머지할까요?" 추천은 켬이다. `PR CI: none found`이면 추천은 끔이고, CI가 없어 켜도 머지되지 않는다고 적는다.
   - Codex 리뷰: "PR 제목·본문·diff와 REVIEW.md(합쳐 최대 100 KB)를 OpenAI API로 보내 의도·아키텍처·인라인 칸을 채울까요? 키는 직접 넣어요." 추천은 켬이다.
   "추천대로"라고 답하면 두 추천을 그대로 따른다. 완료 기준: 두 질문과 추천이 마지막 답에 있다.
4. **설치와 안내.** 답을 받은 뒤 `python3 setup.py TARGET --apply --auto-merge on|off`를 실행한다. 이어서 세 가지를 안내한다. (가) 설치한 두 파일과 REVIEW.md를 브랜치에 커밋하고 PR로 기본 브랜치에 머지해야 워크플로가 돈다. (나) Codex를 켰으면 사용자가 직접 `gh secret set PR_REVIEW_OPENAI_API_KEY -R OWNER/REPO`를 실행하고 값을 물을 때 붙여 넣는다. 웹에서는 **Settings → Secrets and variables → Actions → New repository secret**이다. 확인은 `gh secret list -R OWNER/REPO`이다. (다) 그 뒤 작은 PR을 열어 `risk:*` 라벨과 리뷰 코멘트를 확인한다. 완료 기준: `WRITE`·`KEEP`, `Auto-merge:` 출력과 (가)·(나)·(다) 안내.

## 근거

- REVIEW.md는 채운 규칙 수와 근거 파일·명령을 보여 준다.
- 로컬 리뷰는 `--markdown` 표 전체와, 규칙 ID가 붙은 인라인 지적을 보여 준다.
- 설치는 종료 코드, `WRITE`·`KEEP`, `PR CI:`, `Auto-merge:` 줄로 확인한다. Actions 결과는 PR의 리뷰 코멘트 링크로 보인다.

## 하지 말 것

- 자동 머지와 Codex 리뷰를 묻지 않고 정하지 않는다. `--auto-merge`를 사용자 답 없이 넣지 않는다.
- 1·2 사이나 3 앞에서 "어느 것부터 할까요" 같은 질문을 따로 하지 않는다.
- API 키 값을 묻거나 받거나 출력하지 않는다. 시크릿은 사용자가 직접 넣는다.
- 사용자가 PR 내용이 OpenAI API로 가는 것을 승인하기 전에는 키 설정을 안내하거나 모델 리뷰를 실행하지 않는다.
- `kit/review.py`의 내부 함수를 불러 명령을 우회하지 않는다. 명령이 실패하면 오류를 보이고 사용자에게 묻는다.
- 사용자 승인 없이 커밋·푸시하거나, 원격에 리뷰·라벨을 게시하거나, PR을 머지하지 않는다.
- 위험 점수나 CI 상태를 추정해서 적지 않는다. 점수는 스크립트가 계산한다.
