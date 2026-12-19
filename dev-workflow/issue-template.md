# Filing an issue

An issue is the executor's whole brief: it builds exactly what the body says, test-first, with no one to ask. Write it so a capable engineer new to the repo could ship it. Reference bodies: dana-tron #173 and #176.

## Body

Draft in a scratch file, then file it and put it on the board in one step:

```bash
~/.claude/skills/dev-workflow/bin/file-issue <owner/repo> "<what changes, in user terms>" <file> "<Status>" [label ...]
```

Status: Ready For Agent when the body is complete and the scope approved; Needs Triage or Needs Info (ask the question in the issue) while anything is still being discussed; Backlog when the owner wants it parked. An issue is never left off the board: decisions made after filing only move its Status (`bin/set-status <owner/repo> <n> "<Status>"`) or add labels. Exit 2 means it was filed but is not on the board; retry the printed command and tell the owner if it still fails.

```markdown
## Why
The problem with evidence: numbers, ranks, log lines, `file:line`, what you ran to see it.

## What
The decided behaviour, numbered. Product forks the owner settled are stated as decisions.
Name the modules and seams it touches where you know them.

## Tests
Acceptance criteria as tests at public interfaces, including the regression case
("no X means behaviour is identical to today"). Tests use the repo's fakes, never live Claude.

## Eval            ← only when ranking or prompts change
Before/after numbers to put in the PR, and the owner's approval for the quota it spends.

## Docs
Which CLAUDE.md / docs/PLAN.md sections to update.

## Smoke check
What to try on the live instance after deploy, and what to clean up afterwards.

## Out of scope
What this issue does not do, with links to the issues that do.
```

## Labels

Scope agreed with the owner → `product-approved`. The owner said it may auto-merge, the repo has `auto_approve`, and no escalation trigger applies → also `agent-approved`. Add each with a 🤖 comment quoting the owner's words; a label added later goes with a Status move if it changes what the orchestrator may do.

Done when the issue shows on the board in its Status with its labels.
