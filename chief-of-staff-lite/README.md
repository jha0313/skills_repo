# chief-of-staff-lite

AI 코딩 세션 여러 개에 일을 나눠 맡기는 작은 스킬이에요. 메인 세션(사용자가 쓰는 세션)이 리드 세션을 시작하고, 리드가 작업자 세션을 시작해요. 보고는 작업자 → 리드 → 메인으로 올라가요. 상태는 이 컴퓨터의 SQLite 파일 하나에만 남아요. 상태 요약은 [chief-recap](../chief-recap/README.md)이 읽어요.

```text
첫 인터뷰 → 설정 저장 → task new → assign(메인 → 리드) → spawn(리드 → 작업자)
작업자 report → 리드 inbox·ack(상태 반영) → 리드 report → 메인 ack → chief-recap
```

## 필요한 것

- Python 3.9 이상. 표준 라이브러리만 써요.
- 로그인한 공급자 CLI 하나 이상: Claude Code(`claude`) 또는 Codex(`codex`). 하나만 있어도 돼요.
- 자동 시작을 쓰려면 터미널 작업 공간 관리자 Herdr(`herdr` 명령)와 그 창 안에서 연 메인 세션이 필요해요. 없으면 수동 경로를 써요.

## 설치

```bash
git clone https://github.com/jha0313/skills_repo
cp -R skills_repo/chief-of-staff-lite skills_repo/chief-recap ~/.claude/skills/   # Codex는 ~/.codex/skills/
```

## 처음 쓰기

에이전트에게 "chief-of-staff-lite 첫 설정해 줘"라고 말해요. 에이전트가 아래 명령을 실행해요. 직접 실행해도 돼요(`L=~/.claude/skills/chief-of-staff-lite/scripts/cos_lite.py`).

1. 준비 확인: `python3 $L doctor`
2. 추천 보기: `python3 $L interview detect`. high·med·easy마다 공급자·모델·강도, 실행 방식, 작업자 수, 작업 폴더를 정해요. 모델 이름은 직접 정해요. 이 스킬은 모델 이름이나 가격을 정해 두지 않아요.
3. 저장(아래 모델 이름은 가상 예시예요):

```bash
python3 $L interview save --runner manual \
  --high claude:example-large:high --med claude:example-medium:medium --easy claude:example-small:low \
  --workdir ~/work/sample --max-workers 1 --approved
```

설정은 `~/.chief-of-staff-lite/config.json`(권한 600)에 저장돼요. 이미 있으면 덮어쓰지 않아요. 바꿀 때만 `--replace`를 붙여요.

## 일 하나 맡기기

```bash
python3 $L init
python3 $L task new --title "샘플 파일 세기" --level med     # → T-xxxxxxxx
python3 $L assign --task T-xxxxxxxx
```

- `runner herdr`: 새 탭에서 리드를 시작하고 첫 지시를 보내요. 리드와 작업자는 탭 환경 변수(`COS_LITE_SESSION`·`COS_LITE_KEY`)로 자기 세션을 증명해요.
- `runner manual`: 출력된 `steps`대로 새 터미널을 열고 `prompt`를 붙여 넣어요. 사람이 시작하기 전에는 시작된 것이 아니에요.

리드와 작업자가 쓰는 명령: `hello`, `spawn --task ID`(리드), `report --task ID --state doing|waiting|needs_user|done --body 요약`, `inbox`, `ack MSG_ID`.

## 상태 확인, 중지, 복구

- 상태: `python3 $L status` 또는 chief-recap.
- 사용자 답: `python3 $L answer --question QID --text "답"`(QID는 `status`의 `questions[].id`).
- 중지: `python3 $L stop --task ID`. 세션 키를 무효로 해요. 열린 탭·터미널은 직접 닫아요.
- 복구: `python3 $L recover`가 보류된 작업과 다음 명령(`assign --task ID --retry`)을 보여요. 다시 배정하면 세대가 올라가고 지난 세대의 키는 거부돼요.

## 안전한 기본값

- 설정이 없거나, CLI가 없거나, Herdr 창 밖이거나, 공급자가 작업 폴더를 신뢰했는지 확인하지 못하면 시작 전에 보류해요(종료 3).
- 신뢰 확인은 `~/.claude.json`과 `~/.codex/config.toml`을 읽기만 해요. 신뢰 창·로그인·훅 승인은 사람이 직접 해요.
- 시작이 중간에 실패하면 세션을 failed, 작업을 held로 두고 다시 시도하지 않아요(종료 4).
- 같은 보고는 한 번만 저장되고, 상태 반영(ack)도 한 번만 돼요.
- 푸시·외부 알림·launchd·전역 훅·대시보드·자동 정리는 없어요.

## 한계

- 같은 OS 계정의 프로세스는 상태 폴더를 모두 읽을 수 있어요. 세션 키 검사는 실수를 막는 장치이고 강한 격리가 아니에요.
- tmux 자동 시작은 지원하지 않아요.
- Herdr 자동 경로는 가짜 `herdr`로 시험했어요. 실제 Herdr에서 확인한 범위는 저장소 변경 기록에 적어요. Codex 자동 시작은 실제 호스트에서 확인하지 않았어요.
- 신뢰 확인은 작업 폴더 경로가 정확히 같을 때만 통과해요. 상위 폴더 신뢰는 모름으로 보고 보류해요.

## 시험

```bash
python3 chief-of-staff-lite/tests/run_tests.py
```

임시 HOME과 가짜 CLI만 써요. 네트워크와 모델 호출은 없어요.
