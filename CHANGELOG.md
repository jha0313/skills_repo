# 변경 기록

## 미정 — chief-of-staff 0.4

**더함**
- `chief-of-staff` — 켜 둔 프로젝트의 머지는 조건이 모두 맞으면 묻지 않고 한다: 머지 → 머지 뒤 시험 → 실패하면 되돌리기 → 보고(머지가 곧 배포인 프로젝트는 그 시험이 배포 뒤 시험이다). 기본은 꺼짐이다. 켠 것과 승인은 상태 폴더의 `auto.json` 한 파일에 적히고 권한은 거기서만 읽는다. 파일이 없거나, 읽지 못하거나, 칸이 하나라도 모자라면 모두 꺼짐이다. 그 파일은 `auto.py` 명령(`on`·`off`·`grant`)만 쓰고, 명령마다 `decisions.md`에 사람이 읽을 한 줄을 남긴다(`projects.md`와 `decisions.md`는 기록일 뿐 권한이 아니다). `gate.py`가 조건을 확인한다(읽기만 한다): 켜짐, 사람을 기다리거나(롤백 실패 포함) 결과를 읽지 못한 열린 작업 없음, 결과 확인(`checked`), 그 작업의 PR이고 켤 때 적은 저장소의 것이고 켤 때 적은 기준 브랜치로 감, 열린 PR, CI가 실제로 돌아 전부 통과, 리뷰한 head(40자 전체) 그대로이거나 기준 브랜치만 합쳐 바뀐 파일과 내용이 모두 같음, 막는 지적 0개, 되돌릴 수 없는 변경 없음. 모두 "예"일 때만 `auto.py grant`가 승인을 적고 brief에 옮길 줄(대상, 명령, 시험, 되돌리기, 직전 확인)을 낸다. 작업자는 머지 직전에 `gate.py --still-on`으로 아직 켜져 있고 켠 값과 승인이 줄을 낼 때 그대로인지 다시 본다. 한 번 머지한 뒤 머지된 커밋에서 시험을 돌리고, 실패하면 되돌리는 PR로 되돌린 뒤 보고한다. 되돌리기도 실패하면 멈추고 맨 위에 알린다. 따로 실행하는 배포 명령, push, 돈, 삭제·외부 전송·게시·결제·운영 데이터 변경은 켜져 있어도 묻는다(`references/auto.md`). 보고판 첫머리에 `묻지 않고:` 줄. 평가 사례 4개(`evals/auto_criteria.yaml`: 꺼져 있으면 묻는다, 조건이 안 맞으면 묻는다, 시험 실패 뒤 되돌림 보고, 삭제·발송은 켜도 묻는다)

**바꿈**
- `chief-of-staff` — 난이도도 스크립트가 정한다. `route.py`가 물음 여섯 개(머지·돈·보안이 걸렸나, 설계인가, 검증인가, 원인을 모르는 버그인가, 범위가 정해졌나, 반복·조사인가)의 예·아니오로 level을 낸다. `--level`로 직접 주면 기록에 `직접 고름`이 남는다. `--task`를 준 판정마다 상태 폴더의 `routing.log`에 한 줄(JSON)을 덧붙이고, `route.py --stats`가 공급자·모델별 건수와 비율, 한도 상태를 낸다. 새 규칙 5번: 최근 10건(리뷰 제외) 가운데 Codex로 간 일이 2건 미만이면 보통·쉬운 일을 Codex로 보낸다(한쪽으로만 보내 Codex 사용량 값이 생기지 않던 것을 바로잡는다)

**고침**
- `chief-of-staff` — Fable 주간 사용량이 늘 `null`(`fable-weekly-not-on-screen`)이던 것. `/usage` 화면은 Fable 막대를 몇 초 뒤에 그리는데 한 번만 읽고 있었다. `usage.py --wait <초>`가 막대가 보일 때까지 다시 읽는다

## 미정 — chief-of-staff 0.3

**더함**
- `chief-of-staff` — 작업마다 어느 공급자·모델·effort로 보낼지 스크립트가 정한다. `usage.py`가 Claude 주간·Fable 주간·Codex 주간 사용량과 빈 메모리를 읽고, `route.py`가 작업 종류 × 난이도(`high`·`mid`·`low`)의 기본 표에 한도 속도(이대로면 초기화 전에 닿나, 남나)를 얹어 고른다. Codex 작업자를 herdr로 띄우는 명령(쓸 수 있는 곳은 작업의 결과 폴더 `out`뿐이고 brief는 쓰지 못한다. 옮기지 않은 결과는 보고판이 `내 차례`에 올린다), brief의 `model` 칸, 빈 메모리 30% 아래면 띄우지 않기, 리셋권은 사용자에게 묻기만 하기, 도는 작업자를 옮겨도 되는 조건(`references/routing.md`)

## 미정 — chief-of-staff 0.2

**바꿈**
- `chief-of-staff` — 비서실장은 관리만 한다. 승인받은 머지·게시·삭제·발송도 그 작업의 작업자가 brief의 `승인받은 행동`에 적힌 대상에만 한 번 실행한다(전에는 비서실장이 실행). herdr 안이면 작업자를 새 탭의 Claude 세션으로 띄우고, 보고판의 `작업 중`에 작업자가 있는 곳을 보인다. 턴을 끝내기 전 점검 세 줄. "너는 관리만 해", "워커 세션에서 해", "워커 세션 만들어서 맡겨"에도 켜진다. 이미 쓰던 `projects.md`의 안내 문장은 새 틀에 맞춰 바꾼다

## 미정 — into 2.0

**더함**
- `into` — 결과 모양 셋: 퀴즈, 쇼츠·롱폼 대본(`into/outputs/`). 말했을 때만 쓰고, 자료 포맷은 하나 고르는 그대로다. 렌더러나 스크립트는 없다

**바꿈**
- `into` — 뼈대(포맷)만 남겼다. 렌더러·검사 스크립트·모드(eli5, ste, html, interactive, doc, slides, 퀴즈, 쇼츠, 영상)를 뺐다. 말투는 사용자가, 그리기는 visualize 같은 스킬이 맡는다. 개념·커리큘럼 포맷을 더하고 단계를 셋으로(간단히·자세히·아주 자세히). 옛 판은 커밋 `71e7baa`

## 2026-11-24 — 저장소 다시 디자인

**더함**
- `chief-of-staff` 0.1, `codex-review`, `skills-lint`, `disk-cleanup-analyzer`, `time-convert` 공개판
- MIT 라이선스, Claude Code 마켓플레이스(`silbal`), skills.sh 묶음, 기여 안내, 저장소 검사(`scripts/check_repo.py`)와 CI

**바꿈**
- `into` 1.0 — 원문을 한 번 읽어 모든 모드가 함께 쓰고, 세기·검사·배치는 스크립트가 한다. 유형 열 가지마다 시험해 고른 틀(`formats/`). 결정과 이유, 잰 값과 못 하는 것은 그 판의 DESIGN.md(커밋 `71e7baa`)
- `ai-readiness-cartography` — 확장자 잘림과 없는 경로 오탐을 고치고(외부 기여 PR #1, hahmee), 낡음 판정을 git 커밋 시각으로, 한·영을 한 벌로(`--lang`). 템플릿에 남아 있던 예시 값을 자리표시로 바꿨다. v2와 v2.1 점수는 비교할 수 없다.
- `improve-token-efficiency` — 가격을 한 파일로 모으고 공식 가격표로 다시 확인, 중복 기록 제거, 폴더 찾기 수정, 근거 없는 조언 제거
- `skill-evaluator` — CI에서 실제 Claude CLI를 요구하던 테스트 수정

**지원 종료**
- `presentation_slides` → visualize 또는 `into slides`
- `ai-readiness-cartography-en` → `ai-readiness-cartography --lang en`

## 2026-11-24 — into 0.7
- 저장소 스캐폴드, interactive, 전문가 과정(domain-expert)

## 2026-11-20 — into 0.4
- 같은 다섯 칸 스캐폴드와 8개 모드
