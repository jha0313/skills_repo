## 규칙 / Rules

- **R-01** · `store/payments/charge.py` · 최소 금액과 같은 주문은 받아요(`MINIMUM_CENTS` 포함). 비교식이나 기준값을 바꾸면 기준 바로 아래·같음·바로 위 세 금액을 함께 확인해요. · 확인: `charge_status()`를 세 금액으로 실행
- **R-02** · `app.py` · `POST /checkout`의 응답 코드는 `charge_status()` 결과로만 정해요(`accepted` → 200, 그 밖 → 422). · 확인: `app.py`의 `do_POST`
- **R-03** · `static/` · 버튼 모양(포커스·hover)은 CSS에서만 바꾸고 결제 판정 코드와 섞지 않아요. · 확인: 화면 예시

## 검사 / Checks

- 자동 검사는 아직 없어요. 결제 변경은 `python3 -c "from store.payments.charge import charge_status as c; print([c(n) for n in (99, 100, 101)])"`처럼 경계값으로 직접 확인해요.
