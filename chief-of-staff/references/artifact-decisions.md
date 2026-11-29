# Artifact 결정 카드

## 만드는 순서

1. 사용자가 정할 것을 결정마다 나눈다. `page.html`을 만드는 작업자는 같은 산출물 폴더에 `decisions.json`을 함께 낸다. 질문은 문장 그대로 유지하고, 질문이 바뀌면 지문도 바뀐다. 완료 기준: 결정마다 고유 id와 정확한 질문이 있다.
2. 아래 명령으로 키트를 넣는다. 원본을 유지하려면 `--out`을 쓴다. `anchor`는 본문의 고유한 컨테이너 요소 id로, 그 요소 전체 바로 뒤에 카드가 들어간다. 없으면 맨 위 묶음에 들어간다. 두 번 넣으면 이전 키트만 교체한다. 완료 기준: 결정 수와 맨 위 목록 링크, 카드가 보인다.
3. `check`를 실행한다. 사용자 결정이 든 Artifact는 키트로 카드를 만들고 check를 통과해야 게시한다. 결정이 없어도 `chief:decisions`를 0으로 선언한다. 본문에 결정 표지가 있는데 실제로는 인용뿐이면 `chief:decisions-none`에 까닭을 적는다. 선언은 검사기를 속이는 용도로 쓰지 않는다. 완료 기준: 종료 코드 0.
4. 게시 승인은 기존 승인 절차로 따로 받는다. 게시 도구에서 지원하는 경우 **`capabilities: {"comments": {}}`**를 선언한다. 이 선언이 없거나 받을 세션이 없으면 복사 대안이 작동한다. 완료 기준: 허용된 게시 대상과 comments 권한을 확인했다.

```json
[
  {"id": "start", "question": "이 항목을 시작할까요?", "recommend": "예. 작은 시범부터 권합니다.", "anchor": "topic"},
  {"id": "source", "question": "어느 출처를 볼까요?", "recommend": "원하는 출처를 메모로 적어 주세요."}
]
```

```bash
python3 -I chief-of-staff/scripts/artifact_decisions.py inject page.html \
  --decisions decisions.json --name '개선 지도' --out publish.html
python3 -I chief-of-staff/scripts/artifact_decisions.py check publish.html
```

입력은 UTF-8 JSON 배열이다. id는 영문·숫자로 시작하는 영문·숫자·`_`·`-` 80자 이내이며 중복할 수 없다. `question`은 필수, `recommend`와 `anchor`는 선택 문자열이다. 잘못된 입력이나 없는 anchor는 파일을 쓰기 전에 실패한다. 키트 경계 주석과 `chief-`로 시작하는 키트 id는 직접 수정하지 않는다. 카드 틀·CSS·JS는 [assets/decision-kit](../assets/decision-kit/)에 있다. 페이지 색 토큰이나 외부 스크립트·이미지가 필요하지 않다.

## 답을 보내고 받는 순서

- 예·아니오·메모 보내기는 해당 카드 하나를 보낸다. 메모는 500자까지이며 제어 문자는 공백으로 바꾼다. 질문에 예·아니오가 맞지 않으면 메모를 쓴다.
- 여러 답은 각 카드의 “묶음 답”을 고른 뒤 “고른 것 모두 보내기”를 누른다. 체크된 카드만 줄마다 하나씩 한 글에 넣는다. 4 KiB를 넘으면 한 글 전체를 복사하게 한다. 자동으로 나누거나 재전송하지 않는다.
- 전송할 수 없는 화면에서는 같은 글을 복사하고 “chief에게 붙여 넣어 주세요”를 보인다. 클립보드가 막히면 화면의 글을 직접 복사한다. 복사는 전송 완료가 아니다.
- 보낸 답과 메모는 카드 상태 줄에 남고 답을 바꿔 다시 보낼 수 있다. 로컬 저장이 허용되면 페이지 이름·id·지문별로 마지막 답이 복원된다. 로컬 기록은 chief가 받았다는 새 확인이 아니다. 재전송 오류는 이전 성공을 지우지 않으며, 결과가 불분명하면 대화에서 먼저 확인한다.
- 로드·타이머·저장 복원 시에는 전송하지 않는다. 클릭할 때만 `window.claude.use('comments')`로 받은 기능의 `canSendToClaude()`를 확인하고 `anchorFor()`의 값을 그대로 `sendToClaude()`에 넘긴다. 메모와 상태는 `textContent`로만 표시한다. `confirm()`·`alert()`는 사용하지 않는다.

보내는 한 줄은 다음 형식이다. `지문`은 **원본 question 문자열의 UTF-8 sha256 앞 8자**다. 페이지 이름은 한 줄이다.

```text
[결정] <페이지 이름> · <결정 id> · 예|아니오|메모 · 지문 <8자> · 메모: <글>
```

메모가 없으면 마지막 ` · 메모: <글>`은 없다. chief는 페이지 이름·id로 원본 `decisions.json`을 찾고 질문의 지문을 대조한 뒤, 받은 `[결정]` 글을 `decisions.md`에 원문 그대로 적는다(기존 비밀값 가림 규칙이 먼저다). 묶음 답도 원문 줄과 묶음을 유지한다. 지문이 다르거나 질문을 찾지 못하면 결정을 적용하지 않고 최신 질문을 확인한다. **예·아니오는 그 카드의 질문에 대한 답일 뿐 다른 실행의 승인이 아니다.** 머지·게시·발송·삭제 등 실행은 대상과 명령이 있는 기존 승인 절차를 따른다.

## 게시 훅과 한계

설정 JSON은 [README의 설치 조각](../README.md#artifact-결정-카드)을 쓴다. 자동 설치하지 않는다. 훅은 stdin의 `tool_name`, `tool_input`, 선택적인 `cwd`를 읽는다. 도구가 정확히 `Artifact`이고 action이 없거나 `publish`, `.html`이며 truthy `asset`이 아닐 때만 검사한다. 상대 경로는 `cwd` 기준이다. 실패는 stderr에 고치는 명령과 함께 쓰고 2로 끝난다. 다른 도구·asset·다른 action·HTML 아닌 파일은 0이다.

이는 결정 UI의 구조 검사다. 모델이 결정을 전부 적었는지, `decisions-none`의 까닭이 참인지, 질문이 적절한지까지 판정하지 않는다. 키트 스크립트는 배포된 원본과 같아야 한다. 키트 업데이트 뒤에는 inject를 다시 한다. 이 훅을 설치하지 않은 호스트나 다른 게시 경로에는 강제가 없다. 역할·승인 전체를 잠그는 훅이나 샌드박스도 아니다.

확인한 근거(2026-11-29): 로컬 Claude 설치본의 PreToolUse 도움말은 JSON 도구 인자를 입력으로 받고, 종료 0은 진행, 2는 stderr를 모델에게 보이며 도구 호출 차단이라고 명시한다. 설치된 공식 hookify의 `hooks/hooks.json`, `core/rule_engine.py`에서 설정 구조와 `tool_name`·`tool_input`을 확인했다. 설치된 Artifact comments 타입 정의에서 comments 권한, `canSendToClaude`의 상태, anchor, 4 KiB 한도를 확인했다. 실제 호스트 훅 설치와 실제 chief 세션 수신은 별도 검증이다.

## 근거

```bash
python3 -I chief-of-staff/tests/run_tests.py ArtifactDecisions
python3 -I scripts/check_repo.py --tests
```

주입 수·anchor·멱등성·탈락 조건·훅의 종료 코드·메모 안전성을 검사한다. 브라우저 모의 전송은 실제 Artifact 전송이나 설치된 훅 검증과 구분해 기록한다.
