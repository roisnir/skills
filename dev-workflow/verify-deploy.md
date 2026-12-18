# Verifying a deploy

**Done = merged + deployed + verified.** A merge is not shipped until the live instance runs it and the issue's smoke check passes.

The repo's `CLAUDE.md` names its deploy mechanism, log, health endpoint and post-merge checks (dana-tron: the "Deploy" and "Post-merge verification" sections). Follow those; the steps below are the frame.

1. **Deployed** — the repo's deploy log shows the merged short sha as ok, and the health endpoint reports that commit (dana-tron: `~/.dana-tron/deploy.log` has `deployed <sha> ok`; `curl -s localhost:8090/api/health` shows the commit and `db: ok`). Wait up to the deploy interval plus build time; a failure marker (dana-tron: `deploy.failed`) means read the deploy log and container logs, then fix through a new issue or PR. Data is never rolled back.
2. **Generic checks** — the repo's post-merge list (dana-tron also checks the worker can reach Claude).
3. **Smoke test** — run the issue's "Smoke check" section on the live instance through the app's own flows. Delete exactly what the test created.
4. **Close out** — comment on the issue (🤖): commit, deploy time, what the smoke test showed. Move it to Done if the orchestrator hasn't.

Something fails at any step → the issue stays open, the comment says which step and the evidence, and the report to OpenClaw leads with it.
