# chief-of-staff

여러 프로젝트를 **비서실장 세션 하나**에 맡기는 작은 스킬이다. 나는 비서실장하고만 이야기하고, 비서실장은 관리만 한다. 실제 일은 승인받은 머지나 삭제까지 작업자(herdr 새 탭의 세션, subagent, 새 세션)가 한다. 우선순위·결정·결과는 대화가 아니라 디스크에 남아서, 세션이 바뀌어도 "오늘 뭐 봐야 해?"에 답한다.

```text
나 ── 비서실장 ─┬─ ship  작업자: 격리된 작업 공간 → 커밋·PR
                ├─ run   작업자: 내 체크아웃에서 실행 → 산출물
                └─ scout 작업자: 읽기 전용 조사 → 보고서
      작업마다 route.py가 Claude(fable·opus·sonnet)나 Codex, effort를 고른다
      ~/.chief-of-staff/  focus · decisions · projects · tasks/<id>/{brief,result}
```

## 언제

- 프로젝트 여러 개를 동시에 굴리고, 무엇을 먼저 봐야 할지 한곳에서 알고 싶을 때.
- 머지·게시·삭제·발송 전에 무엇이 어디로 나가는지 보고, 내 답이 원문으로 남기를 바랄 때. 속도가 더 필요한 프로젝트는 머지만 [묻지 않게](#묻지-않고-머지-기본은-꺼짐) 켤 수 있다.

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

## 보고판

```bash
python3 -I chief-of-staff/scripts/inbox.py          # 읽기 전용, 네트워크 없음
python3 -I chief-of-staff/tests/run_tests.py        # 임시 폴더만 쓴다
```

정렬은 사람 차례(`needs-human`, `needs-decision`, 답을 기다리는 물음) → 7일 안의 마감(지난 것 먼저) → 막힌 것(`blocked`, `failed`, 읽을 수 없는 결과) → `focus.md` 우선순위다. `done`이어도 비서실장이 확인하기 전에는 "확인 전(작업자의 말)"으로 나온다. 확인한 뒤 `result.md`가 바뀌면 지문이 달라져 다시 확인하라고 나온다.

## 묻지 않고 머지 (기본은 꺼짐)

설치한 그대로면 머지를 매번 묻는다. 프로젝트 하나를 두고 "머지는 안전하면 묻지 말고 해"라고 말하면 비서실장이 `auto.py on`으로 그 프로젝트를 켠다. 켠 것은 상태 폴더의 `auto.json` 한 파일에 적히고, 권한은 거기서만 읽는다. 그 파일은 `auto.py` 명령만 쓴다. `decisions.md`에는 사람이 읽을 한 줄이 함께 남는다.

```bash
python3 -I chief-of-staff/scripts/auto.py on --project <이름> --repo https://<호스트>/<소유자>/<저장소> --base main \
    --method squash --test '<머지 뒤에 돌릴 명령>' --said '<켜라는 말>'                  # 끌 때는 auto.py off
gh pr view <URL> --json state,isDraft,url,headRefOid,baseRefName,baseRefOid,mergeable,mergeStateStatus,statusCheckRollup,files,changedFiles \
  | python3 -I chief-of-staff/scripts/auto.py grant --task <id> --pr - \
      --reviewed <리뷰한 커밋> --review <판정 파일> --blocking 0 --irreversible no    # 같은 인자의 gate.py는 읽기만 한다
```

`gate.py`가 조건을 하나씩 본다: 켜져 있나, 사람을 기다리거나(롤백 실패 포함) 결과를 읽지 못한 작업이 없나, 비서실장이 결과를 확인했나, 그 작업의 PR이고 켤 때 적은 저장소의 것이고 켤 때 적은 기준 브랜치로 가나, PR이 열려 있고 충돌이 없나, CI가 실제로 돌아 모두 통과했나, 리뷰한 커밋(40자 전체) 그대로인가(머지 방식이 squash이고 기준 브랜치만 합쳤으면 갈라진 뒤 바뀐 파일과 내용이 모두 같은지 확인), 막는 지적이 0개인가, 되돌릴 수 없는 변경(DB·비밀값·환경 변수·결제)이 없나. 모두 "예"일 때만 `auto.py grant`가 승인을 적고 brief에 옮길 줄을 낸다. 작업자는 머지 직전에 아직 켜져 있고 켠 값과 승인이 그대로인지 `gate.py --still-on`으로 다시 보고, `--match-head-commit`으로 한 번 머지하고, 머지된 커밋에서 켤 때 적은 시험을 돌린다. 시험이 실패하면 그 PR을 되돌리는 PR을 머지해 되돌리고, 시험을 한 번 더 돌려 확인한 뒤 무엇이 실패했는지 보고한다. 머지한 뒤 작업자가 끊기면 스스로 잇지 않고 사람에게 넘기며 그 프로젝트의 묻지 않는 머지는 멈춘다. 서브모듈, git 훅, 머지나 PR에 걸린 발송 자동화가 있는 저장소에는 켜지 않는다. 머지가 곧 배포인 프로젝트는 그 시험이 배포 뒤 시험이다. 하나라도 "아니오"면 고치게 하거나 예전처럼 묻는다. 따로 실행하는 배포 명령, push, 돈, 삭제·발송·게시·결제·운영 데이터 변경은 켜도 묻는다. 자세한 순서는 [auto.md](references/auto.md).

## 어느 모델로 보내나

```bash
python3 -I chief-of-staff/scripts/usage.py --herdr-agent <Claude 세션> \
  | python3 -I chief-of-staff/scripts/route.py --kind ship --risky no --design no --verify no --unknown-cause no \
      --scoped yes --rote no --usage -            # --task를 주면 판정 한 줄이 routing.log에 남는다
python3 -I chief-of-staff/scripts/route.py --stats   # 어디로 얼마나 보냈나
```

`usage.py`가 Claude 주간·Fable 주간·Codex 주간 사용량과 빈 메모리를 읽고, `route.py`가 작업 종류와 난이도(`high`·`mid`·`low`)에 맞춰 공급자·모델·effort와 그 까닭을 낸다. 난이도도 감으로 고르지 않는다. 물음 여섯 개(머지·돈·보안이 걸렸나, 설계인가, 검증인가, 원인을 모르는 버그인가, 범위가 정해졌나, 반복·조사인가)의 예·아니오로 스크립트가 정한다. 어려운 일은 fable, 보통 구현은 opus, 조사와 반복은 sonnet이 기본이다. 한쪽 한도가 초기화 전에 닿을 속도면 보통 일을 다른 쪽으로 보내고, 한쪽이 남으면 그쪽을 먼저 쓴다. 다른 눈이 필요한 리뷰는 Codex로 간다. 최근 10건 가운데 Codex로 간 일이 2건 미만이면 보통·쉬운 일을 Codex로 보내 한쪽으로 기울지 않게 한다. 판정은 `routing.log`에 쌓이고 `--stats`가 공급자·모델별 비율을 낸다. 빈 메모리가 30% 아래면 새 작업자를 띄우지 않는다. 리셋권은 묻기만 하고 쓰는 것은 사용자다. 기준과 Codex 작업자, 도는 작업자를 옮기는 조건은 [routing.md](references/routing.md)에 있다.

## 못 하는 것

- **강제하지 못한다.** 규칙을 적은 지침이다. 에이전트가 어기면 막을 훅이 없고, 승인 기록은 잘못 적용하는 실수를 줄일 뿐 위조를 막지 못한다. 호스트의 권한 확인과 브랜치 보호를 켜 두고 쓴다.
- 묻지 않고 머지를 켜면 사람이 한 번 보던 자리가 사라진다. "되돌릴 수 없는 변경이 없다"와 "막는 지적 0개"는 에이전트가 읽고 답하는 값이라 틀릴 수 있고, 머지 뒤 시험이 잡지 못하는 문제는 그대로 나간다. 되돌리기 어려운 프로젝트에는 켜지 않는다.
- 작업자를 지켜보거나 알림을 보내지 않는다. 죽은 작업자는 다음에 보고판을 볼 때 확인한다.
- 보고판은 작업자가 실제로 도는지, PR이 실제로 머지됐는지 모른다. 파일에 적힌 것만 읽는다.
- 사용량은 화면과 세션 기록에 보이는 값만 읽는다. 상태 줄에 주간 사용량이 없거나 Codex를 한동안 안 썼으면 모르는 값으로 두고 기본 표를 따른다. 리셋권이 몇 장 남았는지는 읽지 못한다.
- 여러 컴퓨터나 여러 사람이 상태를 나눠 쓰는 것은 고려하지 않았다. 비서실장 세션은 한 번에 하나만 연다.
- 상태 폴더에 요청과 답의 원문이 평문으로 남는다. 비밀값은 가려 적으라고 지시하지만 자동으로 걸러 주지는 않는다.

## 출처

독립적으로 쓴 스킬이다. 조율자 한 명이 직접 고치지 않고 작업자에게 맡기는 방식과 작업 종류 구분은 workflow-orchestrator에 영감을 준 [firstmate](https://github.com/kunchenguid/firstmate)(MIT)와 개념이 겹칠 수 있다. 문장이나 코드는 가져오지 않았다. 고지는 [THIRD_PARTY_NOTICES](https://github.com/jha0313/skills_repo/blob/main/workflow-orchestrator/THIRD_PARTY_NOTICES.md)에 있다.
