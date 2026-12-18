# Claude Skills

Skills are slash commands that live in `~/.claude/skills/` — copy a folder there and it shows up as `/skill-name`.

---

## [idea-incubator](./idea-incubator/)

Walk a half-formed idea through a structured conversation to a concrete one-pager.

> Best used in **[Claude.ai](https://claude.ai) web chat** — the skill produces markdown artifacts and an HTML one-pager that render in the artifact preview pane. Works in the terminal too, but you'll get raw text and HTML instead.

```
/idea-incubator wouldn't it be great if you had a claude plugin that triggers the coffee machine every time it thinks for a long time?
```

---

## [dev-workflow](./dev-workflow/)

The owner's workflow for repos the ralph orchestrator builds: board states, approval labels, the issue template, investigating, verifying a deploy, and reporting back to OpenClaw. Model-invoked: any Claude Code session working in one of those repos picks it up (investigators, one-shot `claude -p` checks).

Install by linking: `ln -sfn ~/dev/skills/dev-workflow ~/.claude/skills/dev-workflow`. Helpers in `bin/`:

- `set-status <owner/repo> <n> "<Status>"` — adds an issue to its board (from `~/.ralph-orchestrator/projects.json`) and sets the Status.
- `report-to-openclaw "<line>" [url]` — wakes OpenClaw in the dev WhatsApp group; needs `OPENCLAW_DEV_GROUP` in `~/.config/dev-workflow/env` (not in git).
