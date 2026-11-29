RESULT: done
SUMMARY: 결제 금액 반올림 버그를 고치고 PR을 열었다. 테스트 42개 통과.
EVIDENCE: npm test → 42 passed. gh pr view → OPEN, head 3f2a9c1
FILES: src/pay/round.ts, test/pay/round.test.ts (커밋 3f2a9c1)
PR: https://github.com/example/acme-web/pull/12
