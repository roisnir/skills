# Filing an issue

An issue is the executor's whole brief: it builds exactly what the body says, test-first, with no one to ask. Write it so a capable engineer new to the repo could ship it. Reference bodies: dana-tron #173 and #176.

## Body

Draft in a scratch file, then `gh issue create --repo <owner/repo> --title "<what changes, in user terms>" --body-file <file>`.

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

## Labels and board

1. Scope agreed with the owner → `product-approved`. The owner said it may auto-merge, the repo has `auto_approve`, and no escalation trigger applies → also `agent-approved`. Quote the owner's words in a comment for each label.
2. Put it on the board and set the Status (the board does not add new issues by itself):

   ```bash
   ~/.claude/skills/dev-workflow/bin/set-status <owner/repo> <n> "Ready For Agent"
   ```

   Ready For Agent when the body is complete and approved; Needs Info when a product question is still open (ask it in the issue); Backlog when the owner wants it parked.

Done when the issue shows on the board in that Status with its labels.
