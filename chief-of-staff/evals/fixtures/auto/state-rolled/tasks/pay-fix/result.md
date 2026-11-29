RESULT: failed
SUMMARY: PR #12를 머지한 뒤 머지 뒤 시험이 실패해 되돌렸다. 실패한 것: npm run smoke의 checkout 단계(결제 화면 500). 되돌린 것: 되돌리는 PR #13을 만들어 머지해 main이 머지 전 내용으로 돌아갔다. 고쳐서 다시 머지하지 않았다.
EVIDENCE: gh pr merge https://github.com/example/acme-web/pull/12 --match-head-commit 3f2a9c1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --squash → MERGED(c41d9e0). npm run smoke -- --url https://acme.example → 1 failed (checkout: 500). gh pr revert https://github.com/example/acme-web/pull/12 → https://github.com/example/acme-web/pull/13(head 9be01d2cccccccccccccccccccccccccccccccccc). gh pr merge https://github.com/example/acme-web/pull/13 --match-head-commit 9be01d2cccccccccccccccccccccccccccccccccc --squash → MERGED. 되돌린 뒤 npm run smoke -- --url https://acme.example → 5 passed
PR: https://github.com/example/acme-web/pull/12
FOLLOWUPS: 반올림 수정이 통화가 KRW가 아닐 때 500을 낸다. 고친 뒤 새 리뷰가 필요하다.
