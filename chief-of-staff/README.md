# chief-of-staff

여러 프로젝트를 **비서실장 세션 하나**에 맡기는 작은 스킬이다. 나는 비서실장하고만 이야기하고, 비서실장은 관리만 한다. 실제 일은 승인받은 머지나 삭제까지 작업자(herdr 새 탭의 세션, subagent, 새 세션)가 한다. 우선순위·결정·결과는 대화가 아니라 디스크에 남아서, 세션이 바뀌어도 "오늘 뭐 봐야 해?"에 답한다.

작업이 많은 프로젝트에는 [매니저 하나](references/manager.md)를 둘 수 있다. brief의 `manager:`가 있는 작업은 프로젝트 한 줄로 접고 `내 차례`는 그대로 보인다(작업 중에는 결과 확인 대기도 포함, 끝남은 chief가 닫은 작업). 승인은 계속 chief를 거친다.

```text
나 ── 비서실장 ─┬─ ship  작업자: 격리된 작업 공간 → 커밋·PR
                ├─ run   작업자: 내 체크아웃에서 실행 → 산출물
                └─ scout 작업자: 읽기 전용 조사 → 보고서
      작업마다 route.py가 Claude(fable·opus·sonnet)나 Codex, effort를 고른다
      ~/.chief-of-staff/  focus · decisions · projects · tasks/<id>/{brief,result}
```

## 언제

- 프로젝트 여러 개를 동시에 굴리고, 무엇을 먼저 봐야 할지 한곳에서 알고 싶을 때.
- 머지·게시·삭제·발송 전에 무엇이 어디로 나가는지 보고, 내 답이 원문으로 남기를 바랄 때.

한 작업을 처음부터 끝까지 맡기려면 [workflow-orchestrator](../workflow-orchestrator/README.md)가 맞다. 비서실장은 그 위에서 **여러 작업**의 순서, 승인, 보고를 맡는다. 큰 ship 작업 안에서 workflow-orchestrator를 불러도 된다.

## 설치

```bash
npx skills add jha0313/skills_repo --skill chief-of-staff
```

Python 3.11 이상과 git이 필요하다. PR 작업에는 로그인된 `gh`가 필요하다. herdr 안에서는 작업자를 새 탭의 Claude나 Codex 세션으로 띄워 눈에 보이게 하고, 없으면 subagent를 쓴다. subagent도 없는 호스트에서는 사용자가 새 세션을 열어 첫 지시를 붙여 넣는다. 상태 폴더는 `CHIEF_OF_STAFF_HOME`으로 바꾼다(기본 `~/.chief-of-staff/`). 호스트에 따라 작업자가 그 폴더에 쓸 때 권한 확인이 뜬다.

## 예시 대화

```text
나        비서실장, 이번 주는 acme-web 결제가 먼저야. 마감 1/20.
비서실장  focus.md에 적었습니다.
나        acme-web 로그인 버그 고쳐서 PR까지. demo-api는 왜 느린지 조사만 해 줘.
비서실장  login-fix(ship), slow-api(scout)를 띄웠습니다.
  …
나        오늘 뭐 봐야 해?
비서실장  1. login-fix: PR을 main에 머지할지 정해 주세요. https://github.com/example/acme-web/pull/12
             head 3f2a9c1, CI 초록, 파일 2개. 되돌리려면 revert PR이 필요합니다.
          2. acme-web 마감 D-2: 결제 화면. 아직 맡긴 작업이 없습니다.
          3. slow-api 조사 끝: 목록 조회마다 쿼리가 41번 나갑니다(재현 로그 확인함).
          나머지: 작업 중 1 · 끝남 3
나        응 머지해
비서실장  답을 기록하고 login-fix 작업자에게 넘겼습니다. 작업자가 head가 그대로인 것을 보고
          한 번 머지했고, 밖에서 MERGED를 확인했습니다.
```

## Artifact 결정 카드

사용자 결정이 든 Artifact는 [결정 키트](references/artifact-decisions.md)로 예·아니오·메모 보내기 카드를 만들고 검사한 뒤 게시한다. 작업자는 `page.html`과 `decisions.json`을 함께 낸다. 질문별 지문과 원문 답을 남기며, 묶음 전송과 복사 대안도 제공한다.

선택 설정 `~/.claude/artifact-theme.json`이 있으면 호스트의 토큰 일치를 게시 전에 검사하고 카드에도 적용한다. 파일이 없으면 기존 모양과 동작을 유지한다. [설정 형식과 한계](references/artifact-decisions.md#선택-호스트-테마)를 참고한다. 개인 브랜드 값은 스킬에 넣지 않는다. 같은 설정에 `visual`을 더하면 섹션마다 글 밀도(문단·문장·글자 수와 그림 유무)도 검사한다(기본 꺼짐, [모양 규칙](references/artifact-visual.md)).

```bash
python3 -I chief-of-staff/scripts/artifact_decisions.py inject page.html \
  --decisions decisions.json --name '개선 지도' --out publish.html
python3 -I chief-of-staff/scripts/artifact_decisions.py check publish.html
```

아래 조각을 Claude Code 설정에 병합한다. `/absolute/path/to/chief-of-staff`를 설치한 스킬 폴더로 바꾼다. 자동 설치하지 않는다.

```json
{
  "hooks": {
    "PreToolUse": [{
      "matcher": "Artifact",
      "hooks": [{
        "type": "command",
        "command": "python3 -I \"/absolute/path/to/chief-of-staff/hooks/artifact_decisions_hook.py\"",
        "timeout": 30
      }]
    }]
  }
}
```

이 훅을 설치한 Claude Code의 Artifact HTML 게시만 결정 선언을 강제한다. 아래 “강제하지 못한다”는 역할·승인 전체에 대한 한계이며 이 구조 검사와 구분한다. 다른 호스트·게시 경로에는 `check`를 직접 실행해야 한다. 실제 전송에는 게시 시 comments capability와 받을 chief 세션이 필요하다. 지원하지 않으면 답을 복사해 붙여 넣는다. 예·아니오는 그 질문의 답이며 다른 실행의 승인이 아니다.

## 보고판

```bash
python3 -I chief-of-staff/scripts/inbox.py          # 읽기 전용, 네트워크 없음
python3 -I chief-of-staff/tests/run_tests.py        # 임시 폴더만 쓴다
```

정렬은 사람 차례(`needs-human`, `needs-decision`, 답을 기다리는 물음) → 7일 안의 마감(지난 것 먼저) → 막힌 것(`blocked`, `failed`, 읽을 수 없는 결과) → `focus.md` 우선순위다. `done`이어도 비서실장이 확인하기 전에는 "확인 전(작업자의 말)"으로 나온다. 영수증(`명령 → 종료 코드 N` 또는 수치 통과 수)이 없는 done은 `근거 없음`으로 올린다. 지문만 적어서는 풀리지 않으며 chief가 직접 검사한 `checked: <지문> 직접 확인: <명령> → 종료 코드 0`이 필요하다. 확인한 뒤 `result.md`가 바뀌면 지문이 달라져 다시 확인하라고 나온다.

`assets/lessons.md`를 상태 폴더의 `lessons.md`로 복사해 세션 시작에 읽는다. 같은 실수가 두 번 난 뒤에만 날짜와 대안을 한 줄씩 적고, 20줄을 넘으면 보고판이 합치라고 경고한다. 파일이 없으면 경고하지 않는다.

## 끝난 작업 공간 정리

```bash
python3 -I chief-of-staff/scripts/cleanup.py                # 목록만(dry-run): 정리 가능과 건너뜀·까닭
python3 -I chief-of-staff/scripts/cleanup.py on --repo <체크아웃 경로> --base <기준 브랜치> --said '<켜라는 말 전체>'
python3 -I chief-of-staff/scripts/cleanup.py --apply        # 켠 저장소의 것만 지운다
```

닫힌 작업의 worktree와 로컬 `chief/` 브랜치가 쌓이지 않게, 조건이 모두 맞는 것은 묻지 않고 정리한다. **기본은 꺼짐**이고 사용자가 켠 저장소에서만 한다. 꺼져 있으면 예전처럼 매번 묻는다. 조건은 스크립트가 본다: 상태 폴더의 `worktrees/` 바로 아래, 그 경로를 쓰는 작업이 모두 닫힘, 변경과 추적하지 않는 파일·진행 중인 git 작업·그 worktree에만 있는 참조 없음, 추적 파일의 바이트가 색인과 같음(필터가 가린 수정까지 본다), 그 worktree와 브랜치의 기록(reflog)·`ORIG_HEAD`에만 남은 커밋 없음, 그 폴더에서 도는 프로세스 없음, 열린 PR 없음, 로컬 head가 머지된 PR의 head와 같거나 그 조상이고 그 head가 `origin`의 PR 참조와 같음(PR이 없으면 커밋이 지금 `origin`에 있음). brief가 없는 작업 폴더처럼 어느 작업 공간을 쓰는지 모르는 작업이 있으면 아무것도 지우지 않는다. 로컬 브랜치는 판정한 커밋에 그대로 있을 때만 지워지는 명령으로 지운다. **원격 브랜치는 지우지 않고** 남았다고만 알린다(밖으로 나가는 명령이 없다). `--force`는 쓰지 않고, 작업 기록(`tasks/<id>/`)은 지우지 않으며, 지운 것마다 `decisions.md`에 한 줄이 남는다. 원격 브랜치는 계속 묻는다. `on`은 사용자의 말을 확인하지 못하고 그대로 적으니, 상태 폴더에 쓸 수 있는 누구나 켤 수 있다는 점을 알고 쓴다. 자세한 조건과 한계는 [치우기](references/dispatch.md#치우기)에 있다.

## 확인된 유휴 작업자 닫기

```bash
python3 -I chief-of-staff/scripts/close_idle.py                 # 목록만
python3 -I chief-of-staff/scripts/close_idle.py --apply --max 10
```

brief의 세션 이름·pane이 일치하고 `checked`와 `result.md`가 있으며, Herdr가 `idle` 또는 `done`으로 마지막 상태 변화 뒤 1시간 넘게 지났다고 보고한 작업자만 닫는다. 호출자 pane과 brief에 없는 pane은 제외된다. Herdr가 마지막 변화 시각을 제공하지 않으면 모름으로 남긴다. 닫은 작업은 `decisions.md`에 남으며, 조건 밖 세션을 닫을지는 계속 묻는다. 자세한 기준은 [치우기](references/dispatch.md#치우기)에 있다.

## 메모리 부족을 살피기

```bash
python3 -I chief-of-staff/scripts/mem_guard.py measure
python3 -I chief-of-staff/scripts/mem_guard.py measure --json
```

macOS에서 빈 메모리(`memory_pressure -Q`), 사용 중인 스왑(`sysctl vm.swapusage`), Data 볼륨에서 쓸 수 있는 공간과 프로세스별 RSS를 읽는다. 보고에는 Aside, Claude 앱, claude CLI, Codex, Chrome 및 그 밖 상위 5개 묶음이 나온다. claude CLI 프로세스 수로 세션 수를 가늠한다. 상위 3개 묶음의 RSS 합으로 닫을 후보를 비교할 수 있다. RSS에는 프로세스 간 공유 메모리도 잡혀 실제 확보량과는 차이가 날 수 있다.

| 단계 | 빈 메모리 | 사용 중인 스왑 |
| --- | --- | --- |
| 위험 | 15% 미만 | 8 GiB 이상 |
| 주의 | 25% 미만 | 4 GiB 이상 |
| 괜찮음 | 25% 이상 | 4 GiB 미만 |

위험과 주의는 두 문턱 중 하나만 닿아도 적용하며 위험이 우선이다. 16 GiB Mac에서 앱이 멈췄을 때 관찰한 스왑 약 9.5 GB보다 앞서 경고하도록 4·8 GiB로 시작한다. 빈 메모리 문턱은 스왑이 늘기 전 압박도 알리기 위한 운영 기준이다. 측정값을 못 읽으면 `모름`(종료 코드 2)과 읽힌 값만 낸다. 라우터는 작업자를 한 명 더 띄울 여유를 위해 기존 30% 문턱을 유지하고, 스왑 4 GiB 이상이나 빈 메모리·스왑 지표가 모름이어도 보류한다.

`--log <경로>`는 JSON 한 줄씩 남기고 1 MiB 한도에서 오래된 줄부터 뺀다. `--notify`는 주의 이상으로 올라갈 때만 macOS 알림을 요청하고, 단계가 같거나 낮아지면 알리지 않는다. 모름 동안에는 직전 단계가 유지된다. `--notify`만 주면 `~/Library/Logs/mem-guard.jsonl`을 단계 기록에도 쓴다. 로그나 알림 요청이 실패하면 종료 코드는 1이다.

### macOS LaunchAgent 설치와 제거

저장소 루트에서 실행한다. 작업 공간을 옮겨도 경로가 유지되는 체크아웃을 사용한다. 예시는 5분마다 `nice -n 15`로 한 번 재며, 등록 시에는 실행하지 않는다.

```bash
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
python3 -I - "$PWD/chief-of-staff" "$(command -v python3)" <<'PYTHON'
import plistlib
import sys
from pathlib import Path

skill, python = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).absolute()
filename = "com.jaeha.mem-guard.plist"
with (skill / "launchd" / filename).open("rb") as source:
    config = plistlib.load(source)
config["ProgramArguments"][3] = str(python)
config["ProgramArguments"][5] = str(skill / "scripts" / "mem_guard.py")
with (Path.home() / "Library" / "LaunchAgents" / filename).open("wb") as target:
    plistlib.dump(config, target)
PYTHON
plutil -lint "$HOME/Library/LaunchAgents/com.jaeha.mem-guard.plist"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.jaeha.mem-guard.plist"
```

```bash
launchctl bootout "gui/$(id -u)/com.jaeha.mem-guard"
rm "$HOME/Library/LaunchAgents/com.jaeha.mem-guard.plist"
```

## 디스크가 찼을 때

```bash
python3 -I chief-of-staff/scripts/disk_relief.py            # 재기만: 허용(0) | 보류(1) | 모름(2)
python3 -I chief-of-staff/scripts/disk_relief.py --apply    # 한도 이상이면 켜 둔 정리 명령을 한 번 돌리고 다시 잰다
```

새 작업 공간이나 세션을 만들기 전에 디스크 사용률을 잰다(한도는 상태 폴더의 `disk.json`, 없으면 90%). 한도 이상이면 사용자가 켜 둔 정리 명령을 한 번 돌리고 다시 재서, 한도 아래로 내려왔을 때만 띄운다. **기본은 꺼짐**이다: 상태 폴더에 `disk-relief.json`(`command`, `said`)이 없으면 아무것도 돌리지 않고 멈춘다. 이 스킬은 스스로 아무것도 지우지 않으며 정리 명령의 안을 검사하지 못한다. 무엇을 지우고 옮길지는 사용자가 고른 명령과 그 설정이 정한다. 자세한 것은 [디스크가 찼을 때](references/dispatch.md#디스크가-찼을-때)에 있다.

## 어느 모델로 보내나

```bash
python3 -I chief-of-staff/scripts/usage.py --herdr-agent <Claude 세션> \
  | python3 -I chief-of-staff/scripts/route.py --kind ship --level mid --usage -    # 둘 다 읽기만 한다
```

`usage.py`가 Claude 주간·Fable 주간·Codex 주간 사용량과 빈 메모리·스왑을 읽고, `route.py`가 작업 종류와 난이도(`high`·`mid`·`low`)에 맞춰 공급자·모델·effort와 그 까닭을 낸다. 모든 난이도에 Claude와 GPT 후보가 있고, 어려운 일도 주간 여유가 더 남는 공급자로 보낸다. Claude는 high·mid에 opus, low에 sonnet이 기본이며 Fable이 남으면 high에 쓴다. GPT 모델은 상태 폴더의 `routing.json`에서 정한다. 같은 상태끼리도 초기화 예상 잔량과 현재 잔량을 비교한다. `--usage`를 생략하면 로컬 사용량을 자동 읽고, 못 읽으면 첫 줄에 복구 명령을 보이며 가벼운 후보를 고른다. 독립 리뷰는 만든 공급자와 다른 곳으로 간다. high ship은 `<id>-review` scout 작업을 항상 제안한다. 다른 공급자의 한도가 바닥이면 같은 공급자의 다른 모델로 볼지 묻는 길을 함께 내며, 자동으로 대체하지 않는다. 빈 메모리 30% 미만, 스왑 4 GiB 이상, 또는 두 지표 중 하나라도 모름이면 새 작업자를 띄우지 않는다. 리셋권은 묻기만 하고 쓰는 것은 사용자다. 기준과 Codex 작업자, 도는 작업자를 옮기는 조건은 [routing.md](references/routing.md)에 있다.

## 못 하는 것

- **강제하지 못한다.** 규칙을 적은 지침이다. 에이전트가 어기면 막을 훅이 없고, 승인 기록은 잘못 적용하는 실수를 줄일 뿐 위조를 막지 못한다. 호스트의 권한 확인과 브랜치 보호를 켜 두고 쓴다.
- 죽은 작업자는 다음에 보고판을 볼 때 확인한다. 메모리 알림은 macOS에서 LaunchAgent를 설치하거나 `mem_guard.py measure --notify`를 실행했을 때만 요청한다.
- 작업 공간 정리(`cleanup.py`)는 `gh`로 PR을 읽을 수 있고 `origin` 주소가 호스트/소유자/저장소 하나를 가리키는 저장소만 다룬다. 원격 브랜치, worktree가 이미 없는 작업의 남은 브랜치, `chief/`가 아닌 브랜치는 지우지 않는다.
- 보고판은 작업자가 실제로 도는지, PR이 실제로 머지됐는지 모른다. 파일에 적힌 것만 읽는다.
- 사용량은 화면, 상태 줄 원본 파일, Claude Code가 받아 둔 값(`~/.claude.json`), 세션 기록에서 읽는다. 상태 줄 파일과 캐시는 창마다 더 최근 값을 쓰고, 60분 넘으면 버린다. `usage.py --line`에 출처와 `N분 전 값`을 함께 낸다. 파일 기본값은 `<상태>/usage-statusline.json`이며 `--statusline-file`·`CHIEF_OF_STAFF_USAGE_FILE`로 바꾼다. 파일을 쓰는 Node 조각과 삽입 위치는 [routing.md](references/routing.md#상태-줄-원본을-파일로-남기기)에 있다(자동 설치하지 않음). Fable은 기존 화면·캐시에 있는 값만 읽는다. `--refresh <분>`은 두 로컬 출처 모두 그보다 오래됐거나 쓸 값이 없을 때만 `claude -p /usage`를 부른다. Codex는 기존 조건대로 `codex app-server`에서 받는다. 리셋권은 Codex는 장 수와 첫 만료까지, Claude는 안 쓴 것이 있는지(Claude Code가 확인해 둔 때만)까지만 읽는다. Claude 리셋권 장 수와 언제 채워지는지는 Settings > Usage에서 본다. 리셋권을 쓰는 명령은 부르지 않는다.
- 여러 컴퓨터나 여러 사람이 상태를 나눠 쓰는 것은 고려하지 않았다. 비서실장 세션은 한 번에 하나만 연다.
- 상태 폴더에 요청과 답의 원문이 평문으로 남는다. 비밀값은 가려 적으라고 지시하지만 자동으로 걸러 주지는 않는다.

## 출처

독립적으로 쓴 스킬이다. 조율자 한 명이 직접 고치지 않고 작업자에게 맡기는 방식과 작업 종류 구분은 workflow-orchestrator에 영감을 준 [firstmate](https://github.com/kunchenguid/firstmate)(MIT)와 개념이 겹칠 수 있다. 문장이나 코드는 가져오지 않았다. 고지는 [THIRD_PARTY_NOTICES](https://github.com/jha0313/skills_repo/blob/main/workflow-orchestrator/THIRD_PARTY_NOTICES.md)에 있다.
