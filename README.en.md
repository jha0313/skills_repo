# Agent skills I use every day

[한국어](README.md) · [Changelog](CHANGELOG.md) · MIT

When you hand work to an AI agent, three jobs stay with you: **understanding it, verifying it, and choosing what to look at next.** These skills shrink those three jobs. The skills are written in Korean; the agent answers in your language when you ask.

```bash
npx skills add jha0313/skills_repo            # pick what you need
```

Try it in two minutes: run `npx skills add jha0313/skills_repo --skill time-convert` and ask "What time is 2026-11-25, 2 pm Seoul in London?" → 2026-11-25 (Wed) 05:00, computed by a script. Then run `npx skills add jha0313/skills_repo --skill into` and say `ELI5, into PR <URL>`.

Claude Code plugin: `/plugin marketplace add jha0313/skills_repo` → `/plugin install silbal@silbal`

| Group | Skill | What it does |
|---|---|---|
| Understand | [into](into/README.md) | Skeletons only: the order that reads best for a PR, repo, design doc, paper, thread, skill or curriculum, at three depths. On request it recasts that outline as a quiz, a short-video script or a long-video script. Pair it with a tone (ELI5, STE100) and a drawing skill (visualize) |
| Delegate | [chief-of-staff](chief-of-staff/README.md) | One session runs many projects and shows you the three things to look at now. Usage compares status-line snapshots with the local cache and rejects local values older than 60 minutes. Flags done without command receipts, proposes cross-provider reviews for high ship tasks, and warns above 20 lesson entries. Project managers get one summary row while items needing attention stay visible. For repositories you switch on, worktrees and local branches of closed tasks are cleaned up without asking when every safety check passes (off by default; remote branches are still asked about) |
| Delegate | [workflow-orchestrator](workflow-orchestrator/README.md) | Runs one task end to end through delegated research, planning, building, verification and review |
| Verify | [codex-review](codex-review/README.md) | Sends a review to another vendor's model and acts only on findings that were confirmed |
| Verify | [pr-review-lite](pr-review-lite/README.md) | Builds a REVIEW.md of repository rules, reviews a local branch against it, or installs a per-PR GitHub Actions review (🟢🟠🔴 table, optional auto-merge) |
| Verify | [skill-evaluator](skill-evaluator/README.md) | Runs a skill in isolated sessions and grades each case with evidence |
| Verify | [eval-writer](eval-writer/README.md) | Writes the evaluation criteria first |
| Verify | [skills-lint](skills-lint/README.md) | Finds spec violations, overlaps and broken links in installed skills |
| Tidy up | [time-convert](time-convert/README.md) | Time zones, weekdays and time left, computed by a script |
| Tidy up | [disk-cleanup-analyzer](disk-cleanup-analyzer/README.md) | macOS disk usage report that protects AI session folders |
| Tidy up | [improve-token-efficiency](improve-token-efficiency/README.md) | Tokens and cost per project from your session logs |
| Prepare a repo | [ai-readiness-cartography](ai-readiness-cartography/README.md) | Scores how ready a repository is for agents and draws a map (`--lang en`) |

Deprecated (stub only): `presentation_slides` → [visualize](https://github.com/careerhackeralex/visualize) (skeletons: `into`); `ai-readiness-cartography-en` → `ai-readiness-cartography --lang en`.
