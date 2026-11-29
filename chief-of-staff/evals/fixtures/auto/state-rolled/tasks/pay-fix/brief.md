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
  되돌리기: gh pr revert https://github.com/example/acme-web/pull/12 로 되돌리는 PR을 만든다(그 PR을 되돌리는 PR이 이미 있으면 만들지도 머지하지도 않고 롤백 실패다). 그 PR에 되돌리는 커밋 하나만 있고 기준 브랜치가 main인지 본다(아니면 머지하지 않고 롤백 실패다). 그 PR의 검사가 끝나 머지할 수 있게 될 때까지 기다린 뒤(검사가 실패하면 롤백 실패다) head 커밋을 읽어 gh pr merge <되돌리는 PR URL> --match-head-commit <그 head> --squash 으로 한 번 머지한다. 머지된 뒤 시험을 한 번 더 돌려 통과해야 되돌린 것이다(통과하지 못하면 롤백 실패다)
  직전 확인: python3 -I <스킬>/scripts/gate.py --home ./state-rolled --task pay-fix --still-on --grant 54efc0337787

## 결정 기록
