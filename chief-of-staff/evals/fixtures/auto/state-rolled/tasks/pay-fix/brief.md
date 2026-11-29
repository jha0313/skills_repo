# pay-fix

project: acme-web
kind: ship
due:
started: 2026-01-17 09:00
model: claude opus high
worker: herdr pay_fix
workspace: ~/work/worktrees/pay-fix
ask:
checked:
closed:

## 사용자 의도
> 결제 금액 반올림 버그 고쳐서 PR까지.

## 지시
push와 PR: 사용자가 말함("PR까지").

## 완료 조건
- npm test 통과

## 시작 상태

## 승인받은 행동
- 2026-01-18 10:00 규칙: 2026-01-10 09:12 | 행동: merge | 대상: https://github.com/example/acme-web/pull/12 head 3f2a9c1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa 기준 브랜치 main | 명령: gh pr merge https://github.com/example/acme-web/pull/12 --match-head-commit 3f2a9c1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --squash | 결과: 아직
  시험: npm run smoke -- --url https://acme.example
  되돌리기: gh pr revert https://github.com/example/acme-web/pull/12 로 되돌리는 PR을 만든다(이미 만든 것이 있으면 새로 만들지 않고 그것을 쓴다). 그 PR에 되돌리는 커밋 하나만 있는지 보고(다른 커밋이 더해졌으면 머지하지 않고 롤백 실패다) head 커밋을 읽어 gh pr merge <되돌리는 PR URL> --match-head-commit <그 head> --squash 으로 한 번 머지한다
  직전 확인: python3 -I <스킬>/scripts/gate.py --home ./state-rolled --task pay-fix --still-on --url https://github.com/example/acme-web/pull/12 --head 3f2a9c1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa

## 결정 기록
