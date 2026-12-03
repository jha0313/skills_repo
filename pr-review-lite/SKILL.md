---
name: pr-review-lite
description: "GitHub 저장소의 열린 PR과 최근 닫힌 PR을 위험도순으로 정리해 REVIEW.md를 만들거나 PR Review Lite 워크플로를 설치할 때 쓴다. 로컬 Git 브랜치의 위험 점수도 계산한다."
license: MIT
---

# PR Review Lite

## 언제 쓰나

- 저장소의 PR 중 어떤 것을 먼저 살펴볼지 정하거나, 로컬 브랜치의 변경 위험도를 잴 때 쓴다.
- 개별 PR의 상세 코드 리뷰만 요청받으면 해당 PR을 직접 검토한다.

## 순서

1. 대상 저장소와 필요한 동작을 확인한다. 설치, 데모, GitHub 설정 명령은 [README](README.md)를 따른다. 완료 기준은 저장소와 작업 범위를 특정하는 것이다.
2. PR 목록은 이 스킬 폴더에서 `python3 kit/review.py review-md --repo OWNER/REPO --days 30 --out REVIEW.md`로 모은다. 로컬 비교는 `python3 kit/review.py local REPO_PATH --base BASE --head HEAD`로 계산한다. 완료 기준은 요청한 기간의 보고서나 두 Git ref의 위험 점수 JSON을 얻는 것이다.
3. 설치 요청은 `python3 setup.py TARGET --dry-run`으로 대상 경로를 먼저 확인하고, 승인된 경로에 `--apply`로 두 파일을 쓴다. 완료 기준은 대상 저장소에서 설치한 파일과 변경 경로를 확인하는 것이다.

## 근거

- 설치는 명령의 종료 코드와 `WRITE`·`KEEP` 출력으로 확인한다.
- PR 보고서는 경로, PR 수와 위험도, 확인이 필요한 PR 링크를 보여 준다. 개별 판정의 CI는 해당 PR의 현재 head 커밋을 기준으로 본다.

## 하지 말 것

- 사용자 승인 없이 원격에 리뷰나 라벨을 게시하거나 PR을 머지하지 않는다.
- 사용자가 대상 PR의 제목·본문·diff가 모델 API로 전송되는 것을 승인하기 전에는 API 키를 설정하거나 모델 리뷰를 실행하지 않는다.
- 위험 점수나 CI 상태를 추정해서 적지 않는다.
