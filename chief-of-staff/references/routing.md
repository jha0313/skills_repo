# 어느 모델로 보내나

작업자를 띄우기 전에 공급자(Claude · Codex), 모델, effort를 정한다. 계산은 스크립트가 하고, 비서실장은 난이도만 고른다. `<스킬>`은 이 스킬 폴더, `<상태>`는 상태 폴더다.

```bash
python3 -I <스킬>/scripts/usage.py --herdr-agent <Claude 세션 이름> > <상태>/usage.json
python3 -I <스킬>/scripts/route.py --kind <ship|run|scout> --level <high|mid|low> --task <id> --workspace <작업 공간> --usage <상태>/usage.json
```

출력의 `brief의 model:` 줄을 brief의 `model`에 적고, `띄울 때 붙일 인자:`를 [dispatch.md](dispatch.md#띄우는-방법)의 명령에서 그 자리에 한 번 넣는다. `이유:` 줄은 brief의 `결정 기록`에 옮긴다. 사용량은 작업자를 띄울 때마다 다시 읽는다. `--usage`를 생략하면 같은 폴더의 `usage.py`를 자동 실행해 로컬 캐시·기록을 읽는다(네트워크 갱신 없음). 읽은 지 60분 넘게 지난 `usage.json`은 `route.py`가 받지 않는다. `보낼 곳: 없음`이나 `띄워도 되나: 아니오`면 띄우지 않는다. Codex를 쓰지 않는 호스트에서는 `--without codex`를 붙인다. `띄우는 방식: 호스트의 Claude subagent만`이 나오면 Claude CLI가 없다는 뜻이다. herdr 세션으로 띄우지 않는다.

## 난이도

| level | 어떤 일 |
|---|---|
| `high` | 틀리면 비싼 일. 머지·배포·게시·삭제·돈·보안이 걸린 구현, 설계, 다른 작업자의 결과 검증, 원인을 모르는 버그 |
| `mid` | 범위가 정해진 구현, 정해진 명령으로 산출물 만들기, 재현되는 문제의 진단 |
| `low` | 조사·대조·목록 만들기, 기계적 수정(이름 바꾸기·포맷), 같은 일의 반복 |

둘 사이에서 망설여지면 높은 쪽으로 한다. Claude가 만든 것을 독립으로 봐야 하면 `--other-eyes`, Codex가 만들었으면 `--other-eyes --built-by codex`, 오늘 안에 끝나야 하면 `--urgent`를 붙인다. `--other-eyes`는 scout와 run에만 쓴다. 리뷰는 고치는 일이 아니다.

## 기본 표

사용량을 읽었을 때의 공급자별 후보다. 각 칸의 순서는 ship / run / scout다. Claude는 별칭이며, GPT 모델 id는 코드에 넣지 않고 상태 폴더 설정에서 읽는다.

| level | Claude (ship / run / scout) | GPT·Codex (ship / run / scout) |
|---|---|---|
| `high` | opus high / opus high / opus high | codex_model high / codex_model high / codex_model high |
| `mid` | opus high / opus medium / opus medium | codex_model high / codex_model high / codex_model high |
| `low` | sonnet medium / sonnet medium / sonnet medium | codex_model medium / codex_model medium / codex_model medium |

high에서 Claude 주간이 보통·남음이고 Fable 주간이 **남음**으로 확인되면 Claude 후보를 fable high로 올린다. Fable이 빠듯·닿음·모름이면 opus를 쓴다. `--not-model <만든 모델의 별칭>`은 고르지 않을 Claude 모델이다. 사용량이 모르는 공급자의 후보는 Claude sonnet medium / GPT 기본 모델 medium으로 낮춘다. 독립 리뷰는 high effort를 유지한다.

`--other-eyes` 리뷰는 만든 공급자와 다른 공급자로만 간다. 기본 작성자는 Claude이며 Codex high를 쓴다. `--built-by codex`면 Claude가 리뷰한다. 다른 공급자를 쓸 수 없으면 띄우지 않는다. 리뷰도 작업자가 한다.

`--kind ship --level high`는 `--other-eyes` 없이도 별도 scout 리뷰 작업(id 제안: `<id>-review`)을 항상 출력한다. 만든 공급자를 `--built-by`로 삼아 다른 공급자의 모델·effort를 제안한다. chief는 리뷰 brief도 함께 만들고 구현 결과를 받은 뒤 사용량을 다시 읽어 띄운다. 다른 공급자의 주간 한도가 바닥이면 그 사실과 같은 공급자의 다른 모델로 볼지 묻는 길을 한 줄에 낸다. 자동으로 같은 공급자에 보내지 않는다. Claude 대안은 기존 `--not-model`, Codex 대안은 `routing.json`의 서로 다른 구현·리뷰 모델을 쓰기로 결정한 뒤 별도 scout로 배정한다.

`<상태>/routing.json` 예시(모델 id는 설치한 환경에 맞춰 넣는다):

```json
{
  "codex_model": "<구현용 모델 id>",
  "codex_review_model": "<리뷰용 모델 id>",
  "levels": {
    "high": {
      "claude": {"model": "opus", "effort": "high"},
      "codex": {"model_key": "codex_review_model", "effort": "high"}
    },
    "mid": {"codex": {"model_key": "codex_model", "effort": "high"}},
    "low": {"codex": {"model_key": "codex_model", "effort": "medium"}}
  }
}
```

`levels`는 선택 사항이다. 생략한 칸은 표의 기본값을 쓴다. 난이도별 `claude.model`은 별칭, `codex.model_key`는 `codex_model` 또는 `codex_review_model`, `effort`는 medium·high다. 위 예시는 high 작업에 리뷰용 GPT 모델을 쓰는 선택이다. high 구현도 기본 모델로 보내려면 해당 model_key를 `codex_model`로 둔다. 두 모델 칸을 생략하거나 null로 두면 Codex 설정의 기본 모델이다. 잘못된 칸이나 후보를 지우는 설정은 오류로 멈춘다.

## 균형

한도 셋(Claude 주간 · Fable 주간 · Codex 주간)마다 쓴 %와 초기화까지 남은 시간으로 상태를 낸다. 속도는 `쓴 % ÷ 창이 열린 뒤 그 값을 본 때까지 지난 시간`이고, 창이 막 열렸을 때 부풀지 않게 지난 시간은 적어도 12시간으로 잡는다. 아래 표에서 위에서부터 처음 맞는 줄이 상태다.

| 상태 | 뜻 |
|---|---|
| 모름 | 읽지 못했다. 초기화 시각이 이미 지난 값이다. 24시간 넘게 묵은 값이다(닿은 값은 초기화 시각이 아직 앞에 있어 같은 창인 것이 확인되면 그대로 쓴다). 더 가벼운 후보를 쓰고 출력 첫 줄에 복구 명령을 보인다 |
| 닿음 | 97% 이상 썼다 |
| 남음(곧 초기화) | 초기화가 6시간 안이라 남은 것이 곧 사라진다 |
| 빠듯 | 이 속도면 초기화 전에 100%에 닿는다. 또는 85% 이상 썼다 |
| 남음 | 이 속도면 초기화 때 70%도 못 쓴다 |
| 보통 | 그 사이 |

모든 난이도(high 포함)에서 다음 순서로 고른다.

1. `--without`, CLI 존재 여부, 주간 한도 닿음을 보고 쓸 수 없는 공급자를 제외한다. 둘 다 못 쓰면 띄우지 않는다.
2. 독립 리뷰는 만든 공급자와 다른 곳으로만 보낸다. 다른 Claude 모델을 쓰기로 사용자가 결정한 경우 `--other-eyes` 대신 `--not-model`로 다시 돌린다.
3. 일반 작업은 상태 순서 **남음 > 보통 > 모름 > 빠듯**을 비교한다. 같은 상태면 초기화 때 예상 잔량, 현재 잔량, 가까운 초기화 순서로 더 남는 공급자를 고른다. 예상 사용률은 위의 속도로 계산하며, 초기화가 6시간 안이거나 시각을 모르면 현재 사용률을 쓴다. 완전히 같을 때만 Claude를 우선한다. 번갈아 쓰는 기록은 두지 않는다.
4. 출력 `후보:`에 두 공급자의 모델·effort·사용 가능 여부, `이유:`에 양쪽 쓴 비율과 속도·선정 기준이 나온다. JSON에는 `candidates`, `state`, `detail`, `why`가 있다.

`--usage`가 없으면 `usage.py`를 자동 읽는다. 실패·묵은 값·모르는 주간 값은 조용히 기본값으로 넘기지 않는다. 텍스트 첫 줄에 **사용량을 읽지 못함**과 `usage.py --refresh 0` 복구 명령을, JSON에는 `warnings`를 낸다. 자동 읽기인지 명시 입력인지 `usage_source`에도 남긴다. 명시한 `--usage`가 깨졌거나 스냅샷이 60분 넘게 묵었으면 오류로 멈춘다.

빠듯하면 다른 공급자로 가서 속도가 떨어지고, 속도가 떨어지면 다시 돌아온다. 한 번의 판정을 오래 쓰지 않는다.

## 사용량을 읽는 곳

`usage.py`는 읽기만 한다. 못 읽은 값은 `null`이고 까닭이 `notes`에 낱말로 남는다. `route.py`는 그것을 모름으로 다룬다.

- **Claude 주간·5시간**: 상태 줄이 남긴 `<상태>/usage-statusline.json`과 Claude Code의 `~/.claude.json` 안 `cachedUsageUtilization` 중 창마다 더 최근 값을 읽는다. 받은 지 60분 넘은 값은 버리고 `notes`에 까닭을 남긴다. `/usage` 화면의 주간 막대는 이들보다 우선하며, 로컬 주간 값이 없으면 화면의 `| 5h -- | 7d 42% (3d5h)` 칸을 읽는다. 파일이 없거나 깨졌으면 다음 출처로 넘어간다. `--line`은 출처·몇 분 전 값인지도 보인다.
- **Fable 주간**: `/usage` 화면 또는 60분 이내의 사용량 캐시에서 읽는다. 상태 줄 파일에 없는 값을 만들지 않는다. 화면이 필요하면 쉬고 있는 Claude 작업자 세션 하나에 열었다 닫는다. 일하는 세션과 사용자가 직접 쓰는 세션에는 보내지 않는다.

  ```bash
  herdr agent prompt <쉬는 세션> "/usage"
  python3 -I <스킬>/scripts/usage.py --herdr-agent <쉬는 세션> > <상태>/usage.json
  herdr agent read <쉬는 세션> --source visible --lines 200 | grep -A1 -E "^[[:space:]]*Current week \(all models\)[[:space:]]*$" | grep -Eq "[0-9]% used[[:space:]]*$" && herdr agent send-keys <쉬는 세션> Escape
  ```

  화면이 늦게 뜨면 `fable`이 `null`이다. 그때는 둘째 줄을 두 번까지 다시 돌리고, 그래도 없으면 모름으로 둔다. 셋째 줄은 `/usage` 화면의 제목 줄과 그 바로 아래 막대를 함께 본 때만 Escape를 보낸다. 화면이 안 떴는데 보내면 다른 것을 닫는다. 초기화 시각이 이미 지난 화면은 옛 창의 값이라 읽지 않는다.
- **Codex 주간**: Codex 세션 기록에 남은 마지막 주간(7일 창) `rate_limits`. `age_h`가 그 값의 나이다. 본 뒤에 창이 새로 열렸으면 `null`이다(새 창의 값은 본 적이 없다). 다 읽지 못한 기록에 더 새 값이 있을 수 있을 때도 `null`이다. Codex 작업자를 한 번 띄우면 새 값이 생긴다. Codex 세션 화면 아래 줄의 `weekly NN% left`와 맞춰 본다.
- **빈 메모리·스왑**: macOS는 `memory_pressure -Q`와 `sysctl vm.swapusage`, Linux는 `/proc/meminfo`. JSON은 빈 메모리 비율(`mem_free_pct`)과 스왑 사용 바이트(`swap_used_bytes`)를 담는다. 보류 시 `ps`에서 RSS 상위 묶음(`mem_top`)도 읽는다.

`usage.json`에는 사용량이 들어 있다. 상태 폴더 밖으로 내보내지 않는다.

### 상태 줄 원본을 파일로 남기기

`usage.py --statusline-file <파일>`로 바꾸거나 `CHIEF_OF_STAFF_USAGE_FILE`을 지정한다(인자 우선). 기본은 `CHIEF_OF_STAFF_HOME` 또는 `~/.chief-of-staff` 아래 `usage-statusline.json`이다. 두 환경 변수에는 절대 경로를 쓴다. `--refresh <분>`은 두 로컬 출처 모두 그보다 오래됐거나 쓸 값이 없을 때만 `claude -p /usage`를 부른다. 갱신 문턱을 60분보다 길게 줘도 60분 넘은 값은 출력에 쓰지 않는다. Codex 갱신 조건은 그대로다. `at`은 받은 시각(epoch 초 또는 시간대가 있는 ISO), `rate_limits`는 받은 원본이다. 파일의 수정 시각으로 사용량의 나이를 짐작하지 않는다.

아래 조각은 상태 줄 Node 스크립트에서 표준 입력을 문자열 `input`으로 읽은 직후, JSON 필드를 바꾸기 **전**에 넣는다. 자동 설치하지 않는다. 표준 모듈만 쓰고, 임시 파일 뒤 rename으로 바꾼다. 30초 이내 재기록과 동시 쓰기를 피하며 파일 권한은 0600이다. 입력·저장 오류는 상태 줄 출력을 막지 않는다. 이 파일은 로컬 사용량이므로 계정을 바꿨으면 이전 파일을 쓰지 말고 새 상태 줄 입력을 받은 뒤 읽는다.

<!-- usage-statusline-snippet -->
```javascript
import * as chiefUsageFs from "node:fs";
import { homedir as chiefUsageHome } from "node:os";
import { join as chiefUsageJoin, dirname as chiefUsageDir } from "node:path";
try {
  const rate_limits = JSON.parse(input).rate_limits;
  if (rate_limits && typeof rate_limits === "object" && !Array.isArray(rate_limits)) {
    const file = process.env.CHIEF_OF_STAFF_USAGE_FILE || chiefUsageJoin(
      process.env.CHIEF_OF_STAFF_HOME || chiefUsageJoin(chiefUsageHome(), ".chief-of-staff"), "usage-statusline.json");
    const now = Date.now(), temp = `${file}.tmp`;
    const recent = () => {
      try { const age = now - chiefUsageFs.statSync(file).mtimeMs; return age >= 0 && age < 30000; }
      catch { return false; }
    };
    if (!recent()) {
      chiefUsageFs.mkdirSync(chiefUsageDir(file), { recursive: true, mode: 0o700 });
      let fd, renamed = false;
      try {
        // Recover a temporary file left by a process that stopped before rename.
        try { if (now - chiefUsageFs.statSync(temp).mtimeMs >= 30000) chiefUsageFs.unlinkSync(temp); } catch {}
        fd = chiefUsageFs.openSync(temp, "wx", 0o600);
        if (!recent()) {
          chiefUsageFs.writeFileSync(fd, JSON.stringify({ at: now / 1000, rate_limits }));
          chiefUsageFs.renameSync(temp, file);
          renamed = true;
        }
      } finally {
        if (fd !== undefined) {
          chiefUsageFs.closeSync(fd);
          if (!renamed) { try { chiefUsageFs.unlinkSync(temp); } catch {} }
        }
      }
    }
  }
} catch {}
```

필드 근거(2026-11-29): 설치된 Claude Code 실행 파일의 상태 줄 입력 생성 코드가 `rate_limits.five_hour`·`seven_day`에 `used_percentage`와 `resets_at`을 넣는 것을 확인했다. 같은 내부 창을 캐시로 옮기는 코드의 `new Date(o.resets_at*1000).toISOString()`에서도 epoch 초를 확인했다. `claude --help`에는 이 JSON 스키마가 없었다. Fable 전용 상태 줄 필드는 미검증이므로 읽지 않는다. 설치 위치는 `command -v claude`로 찾는다. 공개 문서의 진입점은 [status line](https://code.claude.com/docs/en/statusline)이다.

## 동시에 띄우는 수

빈 메모리 30% 미만, 스왑 4 GiB 이상, 또는 두 지표 중 하나라도 모름이면 `띄워도 되나: 아니오`다. 기존 `usage.json`에 스왑 칸이 없다면 새로 잰다. 보고에 메모리 상위 묶음과 끝난 세션을 올린다. 세션은 [치우기](dispatch.md#치우기)의 유휴 기준을 적용하고, 기준 밖 세션을 닫을 때는 묻는다. 여러 작업을 함께 돌릴 때도 띄우는 것은 하나씩이다. 하나 띄우고 `usage.py`를 다시 돌린 뒤 다음을 띄운다. 메모리가 바닥나면 모든 세션이 함께 끊긴다.

## 리셋권

구독에 따라 한도를 바로 채워 주는 리셋(limit reset)이 가끔 주어진다. 주간 리셋은 주간 한도를, Fable 리셋은 Fable에 쓴 주간 사용량만 채운다. 한 번 쓰면 되돌릴 수 없다(2026-11-25 확인, [About limit resets](https://support.claude.com/en/articles/17007452-about-limit-resets)).

- **사용자만 쓴다.** 웹·데스크톱·모바일의 Settings > Usage에 있고 터미널에는 없다. 비서실장과 작업자는 쓰지 않고, 쓰라고 화면을 조작하지도 않는다.
- `route.py`가 `리셋권: … 사용자에게 묻는다`를 낼 때만 묻는다. 급하고(`--urgent`), 한도에 닿았고, 초기화가 24시간 넘게 남았고, 다른 길이 모자랄 때다. 메모리 점검에서 보류되면 묻지 않는다. Fable 리셋권은 Claude를 고른 `high` 일인데 Fable만 닿았을 때, 주간 리셋권은 Claude 주간에 닿았는데 Codex도 못 쓸 때다. Codex로 갈 수 있는 high 작업에는 Claude 리셋권을 묻지 않는다. Codex로 보내는 독립 리뷰(`--other-eyes`)에는 묻지 않는다.
- 물을 때는 무엇이 급한지, 초기화까지 남은 시간, 리셋 없이 갈 길(예: opus high, Codex)과 그 차이를 함께 보여 준다. 몇 장 남았는지는 스크립트로 읽을 수 없으니 사용자에게 묻는다. 답은 `decisions.md`에 원문으로 적는다.
- 초기화가 가깝거나 급하지 않으면 묻지 않고 기다리거나 내려 보낸다.

## Codex 작업자

Codex 작업자도 `worker.md`와 brief를 읽고 같은 블록으로 끝낸다. 다른 점만 적는다.

- 샌드박스는 `workspace-write`다. 쓸 수 있는 곳은 띄운 폴더와 임시 폴더, 그리고 따로 연 폴더뿐이다.
- 상태 폴더에서 여는 곳은 결과 폴더 `<상태>/tasks/<id>/out` 하나다. 그 위의 brief는 쓰지 못한다. brief에는 승인 원문과 `checked`가 있어서다. 첫 줄의 결과 자리를 `<상태>/tasks/<id>/out/result.md`로 바꿔 주고, 끝나면 비서실장이 `out` 안의 `result.md`(scout는 `report.md`도)를 `<상태>/tasks/<id>/`로 옮긴다([띄우는 방법](dispatch.md#띄우는-방법)).
- **scout**는 `-C <상태>/tasks/<id>/out`으로 결과 폴더에서 띄운다. 프로젝트는 읽기만 된다. 재현하려면 써야 하는 scout는 [작업 공간](dispatch.md#작업-공간) 표의 detached worktree를 만들고, `route.py`를 `--kind run`으로 인자를 받아 그 worktree에서 띄운다. brief의 `kind`는 scout 그대로 둔다.
- **ship과 run**은 작업 공간에서 띄우고 `--add-dir <상태>/tasks/<id>/out`으로 결과 폴더의 쓰기를 연다. `route.py`에 `--workspace <작업 공간>`을 꼭 준다. 없으면 `띄워도 되나: 아니오`가 나온다.
- 상태 폴더가 임시 폴더나 그 작업 공간 안에 있으면 brief까지 쓰기 범위에 든다. 그때 `route.py`는 `띄워도 되나: 아니오`를 낸다. Claude로 보내거나 상태 폴더를 옮긴다.
- 옮기지 않은 `out/result.md`가 있으면 보고판이 `내 차례`에 올린다.
- ship은 `--approve-for-me`와 `--add-dir <결과 폴더>`로 띄운다. 이 옵션이 workspace-write를 정하므로 `-s`·`--sandbox`를 함께 붙이지 않는다(2026-11-29 설치 환경의 `codex --help`로 확인). Codex 샌드박스는 git worktree의 색인(본 저장소의 `.git` 아래)에 쓰지 못해 커밋이 막히고, 막힌 명령은 승인 요청으로 넘어간다. 이 옵션은 그 요청을 자동 검토로 보낸다. Claude 작업자의 `--permission-mode auto`와 같은 자리다. 샌드박스 밖 명령을 사람이 하나씩 확인하려면 `-a on-request`로 바꿔 띄운다. 샌드박스와 승인을 끄는 옵션은 쓰지 않는다.
- run과 scout는 `-a on-request`로 띄운다. 승인 창이 뜨면 대신 누르지 않고 사용자에게 어느 탭인지 알린다.
- push와 `gh`는 네트워크가 필요해 승인 요청으로 넘어간다. 자동 검토가 거절하면 작업자는 `needs-human`으로 끝낸다.

## 도는 작업자 옮기기

일하는 도중에는 옮기지 않는다. 다른 공급자로 가면 대화 맥락이 사라지고 디스크에 적힌 것만 남는다.

옮겨도 되는 때는 셋이 모두 맞을 때다.
- 라운드 사이다. `result.md`가 있고 화면이 쉬고 있다.
- 승인받은 행동의 `사용:`이 `실행 시작`에 멈춰 있지 않다.
- brief와 `result.md`, 작업 공간의 `git status`만으로 다음 라운드를 이어 갈 수 있다. 대화에만 있는 약속이 없다.

옮기는 것은 비서실장이 띄운 작업자뿐이다. 사용자가 직접 쓰는 세션은 건드리지 않는다.

방법:
- **같은 Claude 안에서 모델만**: 세션을 끝내고(`/exit`) 같은 pane에서 `herdr agent start <이름> --kind claude --pane <pane id> -- --resume <세션 이름이나 id> --model <별칭> --effort <effort> --permission-mode auto`. 같은 대화를 다른 모델로 다시 여는 것이라 대화가 이어지고, 같은 명령으로 되돌릴 수 있다.
- **Claude ↔ Codex**: [이어 시키기](dispatch.md#이어-시키기)대로 지난 결과에 번호를 붙이고, 같은 작업 공간에 새 작업자를 첫 줄로 띄운다. brief의 `model`과 `worker`를 고치고 `결정 기록`에 옮긴 까닭을 적는다. 옛 세션은 대화가 거기에만 남아 있으니 그대로 둔다. 옛 세션을 닫을 때는 [치우기](dispatch.md#치우기)의 유휴 기준을 먼저 적용한다.

옮길 후보를 고를 때는 일이 많이 남은 작업부터 본다(high 포함). 공급자별 주간 여유를 다시 비교하고, 곧 끝나는 작업은 그대로 둔다.
