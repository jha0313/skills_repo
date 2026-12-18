---
name: chief-of-staff-lite
description: "AI 코딩 세션 여러 개로 일을 나눌 때 쓴다. 첫 인터뷰로 난이도(high·med·easy)별 공급자·모델을 사람이 고르게 하고, 메인 세션이 리드를, 리드가 작업자를 Herdr 탭이나 수동 터미널로 시작한다. 작업 상태와 보고는 로컬 SQLite 트래커와 inbox에 한 번씩만 반영한다. 상태 요약은 chief-recap이 읽는다."
license: MIT
---

# chief-of-staff-lite

## 언제 쓰나

- 일 하나를 메인 → 리드 → 작업자 세션으로 맡기고 보고를 받고 싶을 때, 이 스킬의 첫 설정을 하거나 바꿀 때 쓴다.
- 짧은 질문, 지금 세션에서 바로 끝낼 수정, 상태만 보고 싶을 때(chief-recap)는 쓰지 않는다.

명령은 모두 이 스킬 폴더의 `python3 scripts/cos_lite.py …`(다른 폴더에서는 절대 경로)이고 JSON을 낸다. 상태 폴더는 `--home`, `COS_LITE_HOME`, `~/.chief-of-staff-lite` 순서다. 사용자가 상태 폴더를 말하면 매번 `--home <폴더>`를 붙인다. 종료 코드: 0 성공, 2 잘못된 입력·권한 없음, 3 안전 보류, 4 시작 실패(보류로 남김).

## 순서

1. **준비 확인.** `doctor`를 실행한다. `ready: true`면 4번으로 간다. 완료 기준: config·db·herdr_ready·providers 값을 사용자에게 보였다.
2. **첫 인터뷰(묶음 두 개 이하).** `interview detect`의 `recommend`를 먼저 보이고 한 번에 묻는다.
   - 묶음 1: high·med·easy 각각 공급자·모델·강도. 설치된 공급자만 고를 수 있다. 하나만 있어도 된다.
   - 묶음 2: 실행 방식(herdr 또는 manual), 작업자 수(추천 1), 작업 폴더(사람이 직접 고른다).
   - 모델 이름은 사람이 정한다. 키·토큰·계정·이름은 묻지 않는다. 완료 기준: 사용자가 값을 승인했다.
3. **저장.** 승인받은 값만 `interview save --runner R --high 공급자:모델:강도 --med … --easy … --workdir 폴더 --max-workers N --approved`로 쓴다. 이미 설정이 있으면 종료 3으로 지켜지고, 사용자가 바꾸라고 할 때만 `--replace`를 붙인다. 완료 기준: `config show` 출력.
4. **작업 만들기와 리드 배정(메인).** `init` → `task new --title T --level high|med|easy` → `assign --task ID`.
   - herdr: 새 탭에서 에이전트를 시작하고 첫 지시를 보낸다(`auto_started: true`). 리드가 `hello`를 해야 등록이 끝난다.
   - manual: `steps`와 `prompt`를 사람에게 그대로 보인다. 사람이 시작하기 전에는 시작됐다고 말하지 않는다.
   - 종료 3이면 stderr의 보류 이유를 그대로 전하고 고칠 방법을 묻는다. 완료 기준: 세션 ID·세대·mode.
5. **리드와 작업자.** 리드는 `hello` → 필요하면 `spawn --task ID` → `inbox` → 확인한 보고만 `ack MSG_ID` → 메인에게 `report`. 작업자는 `hello` → `report --task ID --state doing|waiting|needs_user|done --body 요약`(waiting은 `--reason`, needs_user는 `--question`). 메인도 리드 보고를 `inbox` → `ack`로 반영한다. 작업은 작업자가 모두 done이고 열린 질문이 없을 때만 done이 된다. 그 전의 리드 done은 `applied: false`로 남는다. 완료 기준: `ack`의 `applied`와 `state`.
6. **사용자 답과 중지.** 메인은 `status`의 `questions[].id`를 골라 `answer --question QID --text 답`으로 질문 하나씩 답한다. 같은 답의 재시도는 `stored: false`, 다른 답은 거절된다. `stop --task ID`는 세션 키를 무효로 하고 작업을 held로 둔다. `recover`가 다음 명령을 알려 준다(`assign --task ID --retry`, 새 세대). 완료 기준: `status`의 state.
7. **상태 보기.** `status`(이 스킬) 또는 chief-recap으로 하는 일·대기 중·내 답 기다림을 보인다.

## 근거

- 저장·배정·보고마다 명령의 JSON과 종료 코드를 보인다. 수동 경로는 `auto_started: false`를 그대로 보인다.
- 같은 보고를 다시 보내면 `stored: false`, 두 번째 ack는 `applied: false`다. `status`의 `applied_reports`로 반영 횟수를 보인다.
- 보류는 stderr 문장과 `status`의 `wait_reason`으로 보인다.
- 회귀: `python3 tests/run_tests.py`(임시 HOME·가짜 CLI, 모델 호출 없음).

## 하지 말 것

- 역할을 문자열로 정하지 않는다. 역할은 등록된 세션 키(`COS_LITE_SESSION`·`COS_LITE_KEY`)로만 정해진다. 작업자에게 리드 권한을 주는 방법을 찾지 않는다.
- 신뢰·로그인·훅 승인 창을 대신 누르거나 신뢰 파일을 쓰지 않는다. 미설정·미설치·미신뢰면 시작하지 않고 보류를 전한다.
- 승인 없이 설정을 저장하거나 덮어쓰지 않는다. 모델 이름을 지어내지 않는다.
- 실패한 시작을 자동으로 다시 하지 않는다. 만든 탭·터미널을 닫거나 지우지 않는다.
- 다른 프로그램의 상태 폴더·DB·로그를 읽거나 복사하지 않는다. 같은 OS 계정에서는 파일로 강한 격리가 되지 않는다는 점을 숨기지 않는다.
