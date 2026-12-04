---
name: pr-review-lite
description: "저장소의 리뷰 규칙 REVIEW.md를 만들고, 그 규칙으로 로컬 브랜치를 리뷰해 위험 점수와 🟢🟠🔴 표를 내거나, GitHub Actions에 PR마다 도는 리뷰(Codex 선택, 자동 머지 선택)를 설치할 때 쓴다."
license: MIT
---

# PR Review Lite

## 언제 쓰나

- 저장소의 리뷰 규칙(REVIEW.md)을 만들 때, 로컬 브랜치를 그 규칙으로 리뷰할 때, GitHub에서 PR마다 리뷰가 돌게 설치할 때 쓴다.
- 이미 열린 PR 하나를 깊게 검토만 해 달라면 이 스킬 없이 직접 검토한다.

## 순서

1. 사용자가 원하는 것이 (가) REVIEW.md, (나) 로컬 리뷰, (다) GitHub 설치 중 무엇인지와 대상 저장소를 정한다. 셋 다면 가 → 나 → 다 순서. 명령은 이 스킬 폴더에서 실행하고 자세한 것은 [README](README.md)를 본다. 완료 기준: 저장소 경로(또는 `OWNER/REPO`)와 할 일.
2. (가) `python3 kit/review.py review-md --repo OWNER/REPO --days 30 --out TARGET/REVIEW.md`로 위험 경로와 있었던 일을 채운다. 이어서 저장소의 CI 설정, 테스트, 민감한 코드(결제·권한·데이터)를 읽고 `## 규칙`에 `- **R-01** · 경로 · 지킬 것 · 확인 방법`을, `## 검사`에 실제 검사 명령을 적는다. 다시 실행해도 이 두 칸은 남는다. 완료 기준: 규칙마다 근거 파일이나 명령이 있다.
3. (나) REVIEW.md와 `git diff BASE...HEAD`를 읽고 `examples/payment-review.json`과 같은 모양의 리뷰 JSON을 쓴다. 규칙을 쓴 지적은 본문을 `[R-01]`로 시작한다. `python3 kit/review.py local REPO --base BASE --head HEAD --review-json review.json --markdown`으로 표를 보인다. 완료 기준: 위험 점수와 위험·의도·아키텍처·테스트·인라인·전체 신호가 나온 표.
4. (다) 설치 전에 사용자에게 묻는다: "CI가 통과하고 전체 판정이 🔴가 아니면 Actions가 바로 머지할까요? (추천: 켬)". 답을 받은 뒤 `python3 setup.py TARGET --dry-run`으로 경로를 보이고 `python3 setup.py TARGET --apply --auto-merge on|off`로 쓴다. 완료 기준: `WRITE`·`KEEP` 출력과 고른 자동 머지 값.
5. 설치한 두 파일과 REVIEW.md를 기본 브랜치에 올리게 안내한다. Codex 리뷰를 원하면 사용자가 직접 `gh secret set PR_REVIEW_OPENAI_API_KEY -R OWNER/REPO`(값을 물으면 붙여 넣기)나 웹 **Settings → Secrets and variables → Actions → New repository secret**으로 넣게 한다. 완료 기준: 사용자가 `gh secret list -R OWNER/REPO`에서 이름을 확인.

## 근거

- REVIEW.md는 채운 규칙 수와 근거 파일·명령을 보여 준다.
- 로컬 리뷰는 `--markdown` 표 전체와, 규칙 ID가 붙은 인라인 지적을 보여 준다.
- 설치는 종료 코드, `WRITE`·`KEEP`, `Auto-merge:` 줄로 확인한다. Actions 결과는 PR의 리뷰 코멘트 링크로 보인다.

## 하지 말 것

- 자동 머지를 묻지 않고 정하지 않는다. `--auto-merge`를 사용자 답 없이 넣지 않는다.
- API 키 값을 묻거나 받거나 출력하지 않는다. 시크릿은 사용자가 직접 넣는다.
- 사용자가 PR 제목·본문·diff와 REVIEW.md가 OpenAI API로 가는 것을 승인하기 전에는 키 설정을 안내하거나 모델 리뷰를 실행하지 않는다.
- 사용자 승인 없이 원격에 리뷰·라벨을 게시하거나 PR을 머지하지 않는다.
- 위험 점수나 CI 상태를 추정해서 적지 않는다. 리뷰 JSON의 점수는 스크립트가 계산한다.
