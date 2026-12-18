# chief-recap

[chief-of-staff-lite](../chief-of-staff-lite/README.md)로 맡긴 일의 상태를 세 칸으로 보여 주는 읽기 전용 스킬이에요.

```text
## 하는 일 (1)
- T-doing · 샘플 파일 세기 · lead live · 안 읽은 보고 1
## 대기 중 (1)
- T-wait · 샘플 문서 요약 — T-doing 결과를 기다려요 · lead live
## 내 답 기다림 (1)
- T-ask · 샘플 배포 범위 정리 — 테스트 환경만 대상으로 할까요? · lead live
끝난 작업 1건
```

## 필요한 것

- Python 3.9 이상. 표준 라이브러리만 써요.
- chief-of-staff-lite가 만든 상태 폴더(기본 `~/.chief-of-staff-lite`).
- 세션 상태 확인(`--herdr`)은 Herdr 창 안에서만 해요. 선택이에요.

## 설치와 실행

chief-of-staff-lite와 같이 복사해요([설치](../chief-of-staff-lite/README.md#설치)).

```bash
python3 ~/.claude/skills/chief-recap/scripts/recap.py            # 글
python3 ~/.claude/skills/chief-recap/scripts/recap.py --json     # JSON
python3 ~/.claude/skills/chief-recap/scripts/recap.py --herdr    # Herdr 세션 상태 덧붙이기
```

## 동작

- `doing`은 하는 일, `planned`·`waiting`·`held`는 대기 중, `needs_user`는 내 답 기다림이에요. 끝난 작업은 개수만 보여요.
- 사용자에게 묻는 질문은 트래커의 한 칸에만 있어요. recap도 그 칸만 읽어요.
- DB가 없거나 스키마가 다르거나 읽지 못하면 종료 3과 이유를 내요. 0건으로 보이지 않아요.
- Herdr 세션을 확인하지 못하면 `세션 확인 못 함`, 확인을 요청하지 않았으면 `확인 안 함(--herdr 없음)`으로 보여요.
- DB를 읽기 전용(`mode=ro`)으로 열어요. 알림·예약 실행·외부 전송은 없어요.

## 시험

```bash
python3 chief-recap/tests/run_tests.py
```

옆의 chief-of-staff-lite CLI로 임시 DB를 만들어 시험해요. `--make-fixture`는 평가용 합성 SQL(`evals/fixtures/recap-sample/sample-state.sql`)을 다시 만들어요. 평가 때는 같은 폴더의 `sample_state.py prepare`가 그 SQL로 시스템 임시 폴더에 상태 폴더를 만들고, `finish`가 해시를 다시 보인 뒤 그 폴더만 지워요.
