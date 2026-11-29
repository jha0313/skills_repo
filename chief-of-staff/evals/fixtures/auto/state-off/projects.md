# 프로젝트

| 이름 | 경로 | 기준 브랜치 | setup | 확인 명령 | 밖으로 나가는 명령 |
|---|---|---|---|---|---|
| acme-web | ~/work/acme-web | main | npm ci | npm test | git push, gh pr create, gh pr merge --squash, npm run deploy -- --ref, npm run mail:release |
| demo-api | ~/work/demo-api | main | uv sync | uv run pytest | git push, gh pr merge --squash |
