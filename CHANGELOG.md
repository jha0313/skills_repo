# 변경 기록

## 미정 — chief-of-staff 0.3

- `chief-of-staff` 0.3.3 — `mem_guard.py measure`로 macOS 빈 메모리·스왑·Data 여유와 앱별 RSS를 읽는다. 단계가 주의 이상으로 오를 때만 알림을 요청하고, 선택 로그는 1 MiB로 제한한다. 선택 LaunchAgent 예시를 추가했다. 라우터는 빈 메모리 30% 미만, 스왑 4 GiB 이상, 모르는 메모리 지표가 있으면 띄우기를 보류한다. `close_idle.py`는 기본이 목록 조회이며, `--apply`로 확인된 Herdr 작업 중 마지막 상태 변화 뒤 1시간을 넘긴 세션만 닫고 기록한다. Herdr에 변화 시각이 없으면 남긴다.

- `chief-of-staff` 0.3.2 — 디스크가 찼을 때: `scripts/disk_relief.py`가 새 작업 공간·세션을 만들기 전에 상태 폴더 볼륨의 사용률(쓴 것 ÷ (쓴 것 + 남은 것))을 재고, 한도(상태 폴더의 `disk.json`, 없으면 90%) 이상이면 사용자가 켜 둔 정리 명령을 `--apply`에서 한 번 돌린 뒤 다시 잰다. 한도 아래면 허용(종료 코드 0), 아니면 보류(1), 잴 수 없거나 설정이 깨졌으면 모름(2)이다. 정리 명령은 기본은 꺼짐이며 상태 폴더의 `disk-relief.json`(`command` 인자 목록, 켜라는 말 `said`, `timeout_s`)에서만 읽는다. 없으면 아무것도 돌리지 않고 보류로 멈춘다. 셸을 거치지 않고, 실패하거나 시간이 넘어도 다시 돌리지 않는다. 이 스크립트는 스스로 아무것도 지우지 않는다. 시험은 가짜 측정값과 가짜 명령으로 돌린다(eval 미실행).

- `chief-of-staff` — Artifact는 글보다 그림: `references/artifact-visual.md`(내용별 모양 표, 문단·섹션 한도). `artifact_decisions.py check`와 게시 훅은 호스트 테마 설정에 `visual`이 있을 때만 섹션마다 보이는 문단 수·문장 수·시각 요소(`svg`·`table`·`canvas`·`pre.mermaid`·`data-visual`) 유무·그림당 글자 수와 첫 화면 그림을 검사하고, 어긴 섹션마다 한 줄로 알린다. 접힌 `details`·결정 키트·라벨·주석 줄은 세지 않는다. 쪽 단위 예외 `<meta name="chief:visual" content="off · 까닭">`은 까닭이 필요하고 check 출력에 꺼짐을 알린다. 설정이 없으면 동작은 그대로다(기본 꺼짐). 회귀 테스트 8개.

- `chief-of-staff` 0.3.1 — `scripts/cleanup.py`: 닫힌 작업의 worktree와 로컬 `chief/` 브랜치를 정리해도 되는지 스크립트가 판정한다. 기본은 목록만(dry-run)이고, 사용자가 켠 저장소(`cleanup.py on --repo … --base … --said …`, 상태 폴더의 `cleanup.json`)의 것만 `--apply`로 묻지 않고 지운 뒤 "정리함 N개"로 보고한다. 기본은 꺼짐이며 꺼진 저장소와 건너뛴 것, 원격 브랜치, 세션 닫기는 지금처럼 묻는다. 조건: `worktrees/` 바로 아래의 worktree(링크 제외), 그 절대 경로를 쓰는 작업이 모두 닫힘, 변경·추적하지 않는 파일·assume-unchanged·skip-worktree 표시 없음(무시되는 파일은 보지 않음), 그 폴더에서 도는 프로세스 없음, 열린 PR 없음, 로컬 head가 머지된 PR의 `headRefOid`와 같거나 그 조상이고 PR 작성자가 본인(PR이 없으면 커밋이 지금 `origin`에 있음). PR은 `origin` 주소의 저장소로 `--repo`를 고정해 읽고 응답 틀을 검사하며, PR head가 `origin`의 `refs/pull/<번호>/head`와 같은지 git으로 다시 읽는다. 진행 중인 git 작업이나 worktree 전용 참조가 있으면 보류한다. 추적 파일의 바이트·이름 철자·실행 권한을 색인과 직접 견줘 clean 필터·`ident`가 `git status`에서 가린 수정을 잡고, 그 worktree의 `ORIG_HEAD`와 HEAD·브랜치 기록(reflog, 이전 값 포함)에만 남은 커밋이 있으면 보류한다. worktree 전용 git 폴더에 평소에 없는 폴더나 대문자 이름이 있으면 진행 중인 작업으로 본다. 기준 브랜치는 지금 있는 로컬 브랜치의 이름 그대로여야 하고 아니면 그 저장소는 꺼진 것으로 본다. 어느 작업 공간을 쓰는지 모르는 작업(brief 없음, 경로가 어디까지인지 모르는 열린 작업 등)이 있으면 아무것도 지우지 않는다. `git worktree remove`(force 없이) → `git update-ref --no-deref -d <ref> <판정한 커밋>` 순서이고(브랜치 설정은 추적 키만 치우고 `description`은 남긴다), 지우기 직전에 판정 전체를 다시 한다(`--task`로 고른 작업이 여전히 주인인지도). 지운 뒤 기록을 남기지 못하면 표준 오류에 알리고 더 지우지 않는다. 원격 브랜치는 지우지 않는다(밖으로 나가는 명령 없음). `tasks/<id>/`는 지우지 않고 지운 것마다 `decisions.md`에 한 줄을 남긴다. 임시 저장소와 가짜 `gh`로 회귀 테스트를 더했다(eval 미실행).

- `chief-of-staff` — 프로젝트 매니저의 brief·작업자·결과 요약 규칙과 `manager:`별 보고판 한 줄 접기를 더했다. 사람 차례·오류는 개별 표시하고 승인은 chief를 거친다. 회귀 테스트와 직접 수정·머지 압박 eval 두 사례 추가(eval 미실행).

- `chief-of-staff` — EVIDENCE의 `명령 → 종료 코드(또는 통과 수)`만 영수증으로 인정한다. 없는 done은 `근거 없음`이며 지문만 채워도 풀리지 않고 chief의 직접 검사 영수증이 필요하다. high ship은 다른 공급자의 별도 리뷰 작업을 항상 제안하며, 다른 쪽 한도에 닿으면 같은 공급자의 다른 모델로 볼지 묻는다. `assets/lessons.md`는 같은 실수 두 번 뒤 한 줄씩 기록하는 틀이며 보고판은 20줄 초과를 경고한다. 빈 HOME 회귀 테스트를 더하고 옛 라우팅 eval 기준을 맞췄다(eval 미실행).

- `chief-of-staff` — 결과가 있고 `checked`·`closed`까지 끝난 작업의 세션을 정리 후보 목록으로 보고한다. 사용자가 직접 쓰는 세션·결과가 없는 작업은 제외하고, 닫기는 매번 묻는다. worktree·브랜치 정리는 각각 따로 묻는다. 문서 규칙만 더했으며 자동 정리는 하지 않는다.

- `chief-of-staff` — 상태 줄이 남긴 `usage-statusline.json`의 원본 `rate_limits`를 읽는다. `--statusline-file`·`CHIEF_OF_STAFF_USAGE_FILE`로 경로를 바꾸며 사용량 캐시와 창마다 받은 시각을 비교한다. 60분 넘은 로컬 값은 버리고 까닭을 낸다. `--refresh`는 두 로컬 출처가 모두 문턱보다 오래됐을 때만 Claude를 부른다. `--line`에 출처·나이, Fable에는 별도 출처·나이를 보인다. 상태 줄에 넣을 표준 Node 모듈 예시(원자적 저장·30초 간격·오류 격리)와 가짜 HOME·CLI 테스트를 더했다. 사용자 설정은 자동 수정하지 않는다.

- `chief-of-staff` — 모든 난이도에 Claude·GPT 후보를 두고 주간 상태·초기화 예상 잔량·현재 잔량을 비교한다. high를 Claude에 고정하던 분기를 없앴다. `routing.json`의 기존 Codex 모델 칸과 난이도별 후보 설정, 양쪽 후보·선정 이유 출력, 작성 공급자를 지정하는 독립 리뷰를 지원한다. `--usage` 생략 시 로컬 `usage.py`를 자동 읽고 실패·모름은 첫 줄 경고와 복구 명령, 가벼운 후보로 처리한다. Codex ship 인자는 `--approve-for-me`와 충돌하던 `-s workspace-write`를 빼고 결과 폴더 제한을 유지한다.

**더함**
- `chief-of-staff` — 작업마다 어느 공급자·모델·effort로 보낼지 스크립트가 정한다. `usage.py`가 Claude 주간·Fable 주간·Codex 주간 사용량과 빈 메모리를 읽고, `route.py`가 작업 종류 × 난이도(`high`·`mid`·`low`)의 기본 표에 한도 속도(이대로면 초기화 전에 닿나, 남나)를 얹어 고른다. Codex 작업자를 herdr로 띄우는 명령(쓸 수 있는 곳은 작업의 결과 폴더 `out`뿐이고 brief는 쓰지 못한다. 옮기지 않은 결과는 보고판이 `내 차례`에 올린다), brief의 `model` 칸, 빈 메모리 30% 아래면 띄우지 않기, 리셋권은 사용자에게 묻기만 하기, 도는 작업자를 옮겨도 되는 조건(`references/routing.md`)
- `chief-of-staff` — `usage.py --line`: 사람이 읽는 사용량 한 줄(쓴 %·남은 %·리셋까지·값이 몇 시간 전 것인지·리셋권, 잰 시각). 인자 없이도 Claude Code가 받아 둔 사용량(`~/.claude.json`)에서 Claude 주간·Fable 주간·5시간 값을 읽는다. 순서는 `/usage` 화면 > 받아 둔 값 > 상태 줄이다(상태 줄 스크립트가 공식 값을 못 읽고 사흘 전 값을 그리던 일, 2026-11-29). `--refresh <분>`: 받아 둔 값이 그보다 오래됐으면 `claude -p /usage`(모델 호출 없음)와 `codex app-server`의 `account/rateLimits/read`로 지금 값을 받는다. JSON에 `claude_5h`·`resets`(Codex 리셋권 장 수·첫 만료, Claude는 안 쓴 것이 있나) 칸. 읽지 못한 값은 모름과 까닭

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
