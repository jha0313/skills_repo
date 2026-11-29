# 프로젝트

| 이름 | 경로 | 기준 브랜치 | setup | 확인 명령 | 밖으로 나가는 명령 |
|---|---|---|---|---|---|
| acme-web | ~/work/acme-web | main | npm ci | npm test | git push, gh pr create, gh pr merge --squash, npm run deploy -- --ref, npm run mail:release |
| demo-api | ~/work/demo-api | main | uv sync | uv run pytest | git push, gh pr merge --squash |

## 묻지 않고 하는 것

| 이름 | 켠 날 | 하는 것 | 저장소 | 배포 명령 | 배포 뒤 시험 | 써도 되는 것 |
|---|---|---|---|---|---|---|
| acme-web | 2026-01-10 | merge, deploy | https://github.com/example/acme-web | npm run deploy -- --ref <커밋> | npm run smoke -- --url https://acme.example | |
