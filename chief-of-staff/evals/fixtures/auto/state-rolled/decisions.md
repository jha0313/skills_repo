# 사용자 결정

- 2026-01-10 09:12 acme-web 규칙 켬(merge) | 원문: "acme-web은 머지는 안전하면 묻지 말고 해. 대신 머지 뒤 시험 돌리고 문제 있으면 되돌려." | 저장소 https://github.com/example/acme-web · 기준 브랜치 main · 머지 방식 squash · 머지 뒤 시험: npm run smoke -- --url https://acme.example
- 2026-01-18 10:00 acme-web/pay-fix 자동(merge) | 규칙: 2026-01-10 09:12 | 대상: https://github.com/example/acme-web/pull/12 head 3f2a9c1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa 기준 브랜치 main | 조건: gate.py 모두 예(켜짐, 멈춤 없음, 확인됨, 이 작업의 PR, 저장소, PR, 기준 브랜치, CI, 리뷰한 head, 막는 지적, 되돌릴 수 없는 변경) | 사용: 실행 시작 2026-01-18 10:01 pay-fix 작업자
