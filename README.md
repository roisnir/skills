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

- `file-issue <owner/repo> "<title>" <body-file> "<Status>" [label ...]`: files an issue and puts it on its board in one step.
- `set-status <owner/repo> <n> "<Status>"` — adds an issue to its board (from `~/.ralph-orchestrator/projects.json`) and sets the Status.
- `report-to-openclaw "<line>" [url]` — wakes OpenClaw in the dev WhatsApp group; needs `OPENCLAW_DEV_GROUP` in `~/.config/dev-workflow/env` (not in git).

---

## [dev-poller](./dev-poller/)

Not a skill: a script a systemd user timer runs every 5 min. It watches the orchestrator's projects and tells the owner's WhatsApp dev group, with no agent and no quota spent on detection.

- **Sent directly** (`openclaw message send`): a deploy or backup failure in the repo's deploy log, `deploy.failed` set, health down or back, the orchestrator not running or paused on quota. An open issue off its board for 5 min is added as Needs Triage (the backstop for issues filed outside `file-issue`; `ultra-ralph` issues are skipped), and the group is told.
- **Wakes OpenClaw** (`openclaw agent`, one call per pass): an item moved to Ready For Human or Needs Info, CI red for 30 min at the same commit, a deploy to verify, In progress with no activity for 6 h.

Each event fires once; the first run records a baseline and sends nothing. It reads `~/.ralph-orchestrator/projects.json`, including the optional per-repo keys `health_url` and `deploy_log`, and `OPENCLAW_DEV_GROUP` from `~/.config/dev-workflow/env`. State and logs are in `~/.local/state/dev-poller/`.

```bash
cp dev-poller/systemd/dev-poller.* ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now dev-poller.timer
python3 dev-poller/poller.py --dry-run          # print what one pass would send
python3 -m unittest dev-poller/test_poller.py   # detection tests
```
