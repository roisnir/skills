#!/usr/bin/env python3
"""dev-poller: watch the orchestrator's projects and tell the owner's WhatsApp dev group.

One pass per run (a systemd user timer runs it every ~150 s). No agent, no quota:
  - deterministic alerts (deploy or backup failed, health down, orchestrator down or paused on
    quota, an issue left off the board) go straight to the group with `openclaw message send`;
  - events that need judgment (Ready For Human, Needs Info, CI red and stopped, a deploy to
    verify, In progress gone quiet) wake OpenClaw with one `openclaw agent` call per pass.
Each event fires once: what was seen lives in the state file. The first run only records a
baseline. A failed source (gh outage, unreadable log) is skipped for that pass, never guessed.

    poller.py              one pass
    poller.py --dry-run    one pass, print events, send nothing, save nothing

Config:  ~/.config/dev-workflow/env  OPENCLAW_DEV_GROUP=<jid>  [ORCH_PANE=main:3.1]
Projects: ~/.ralph-orchestrator/projects.json (or $RALPH_PROJECTS); per-repo health_url, deploy_log
State:   ~/.local/state/dev-poller/state.json (or $DEV_POLLER_STATE)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

WAKE_STATUSES = ("Ready For Human", "Needs Info")
STALE_AFTER = 6 * 3600          # In progress with no issue/PR activity
CI_STOPPED_AFTER = 30 * 60      # red at the same head sha this long = the executor has stopped
OFF_BOARD_AFTER = 5 * 60        # open issue with no board item this long: board it as Needs Triage
IGNORE_LABEL = "ultra-ralph"    # the orchestrator skips these; so does the backstop
DOWN_AFTER = 2                  # consecutive failed passes before health/orchestrator alerts
RED = {"failure", "timed_out", "cancelled", "action_required", "startup_failure"}
DEPLOY_OK = re.compile(r"^\S+ deployed ([0-9a-f]{7,40}) ok$")
DEPLOY_PROGRESS = re.compile(r"^\S+ deploying ")
BACKUP_OK = re.compile(r"^\S+ backup \S+ ok$")
QUOTA_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+quota hit.*$")

HOME = Path.home()
STATE = Path(os.environ.get("DEV_POLLER_STATE", HOME / ".local/state/dev-poller/state.json"))
LOG = STATE.parent / "poller.log"


def log(msg):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")


def ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


# ── config ─────────────────────────────────────────────────────────────────────
def env_file():
    path = Path(os.environ.get("DEV_WORKFLOW_ENV", HOME / ".config/dev-workflow/env"))
    out = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"\'')
    return out


def projects():
    """{repo: spec} with board number/owner folded in; both projects.json forms."""
    path = os.environ.get("RALPH_PROJECTS", str(HOME / ".ralph-orchestrator/projects.json"))
    out = {}
    for p in json.load(open(path))["projects"]:
        repos = dict(p.get("repos") or {})
        if p.get("repo"):
            repos[p["repo"]] = {k: p[k] for k in ("path", "health_url", "deploy_log") if k in p}
        for repo, spec in repos.items():
            spec = {"path": spec} if isinstance(spec, str) else dict(spec)
            out[repo] = {**spec, "board": p["project_number"], "owner": repo.split("/")[0]}
    return out


# ── collect: read the world, never decide ─────────────────────────────────────
def gh_json(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])}: {r.stderr.strip()[:160]}")
    return json.loads(r.stdout or "null")


BOARD_Q = """query($login:String!,$num:Int!,$cursor:String){user(login:$login){projectV2(number:$num){
items(first:100,after:$cursor){pageInfo{hasNextPage endCursor} nodes{
fieldValueByName(name:"Status"){... on ProjectV2ItemFieldSingleSelectValue{name}}
content{... on Issue{number updatedAt repository{nameWithOwner}}}}}}}}"""


def read_board(owner, number):
    """{repo: {issue n: {"status", "updated"}}} — one small GraphQL query per page."""
    out, cursor = {}, None
    while True:
        args = ["api", "graphql", "-f", f"query={BOARD_Q}", "-f", f"login={owner}", "-F", f"num={number}"]
        if cursor:
            args += ["-f", f"cursor={cursor}"]
        items = gh_json(*args)["data"]["user"]["projectV2"]["items"]
        for node in items["nodes"]:
            c = node.get("content") or {}
            if "number" in c:
                out.setdefault(c["repository"]["nameWithOwner"], {})[str(c["number"])] = {
                    "status": (node.get("fieldValueByName") or {}).get("name") or "No Status",
                    "updated": ts(c["updatedAt"])}
        if not items["pageInfo"]["hasNextPage"]:
            return out
        cursor = items["pageInfo"]["endCursor"]


def ci_of(repo, sha):
    runs = gh_json("api", f"repos/{repo}/commits/{sha}/check-runs?per_page=100").get("check_runs", [])
    if not runs:
        return "none"
    if any(r["status"] != "completed" for r in runs):
        return "running"
    return "red" if any((r["conclusion"] or "") in RED for r in runs) else "green"


def read_prs(repo, ci_cache):
    out = {}
    for pr in gh_json("api", f"repos/{repo}/pulls?state=open&per_page=100"):
        sha = pr["head"]["sha"]
        if ci_cache.get(sha) not in ("green", "red"):        # settled results are cached per sha
            ci_cache[sha] = ci_of(repo, sha)
        m = re.search(r"/(\d+)-", pr["head"]["ref"])
        out[str(pr["number"])] = {"title": pr["title"], "sha": sha, "ci": ci_cache[sha],
                                  "updated": ts(pr["updated_at"]), "issue": m.group(1) if m else None,
                                  "draft": pr.get("draft", False)}
    return out


def read_open_issues(repo):
    return {str(i["number"]): {"title": i["title"], "created": ts(i["created_at"]),
                               "labels": [l["name"] for l in i.get("labels", [])]}
            for i in gh_json("api", f"repos/{repo}/issues?state=open&per_page=100")
            if "pull_request" not in i}


def read_deploy(path, offset):
    p = Path(os.path.expanduser(path))
    size = p.stat().st_size
    if offset is None or size < offset:              # baseline reads it all (alerts muted), or rotated
        offset = 0
    with open(p, "rb") as f:                         # bytes: offsets must match the file exactly
        f.seek(offset)
        chunk = f.read()
    done = chunk[:chunk.rfind(b"\n") + 1]            # whole lines only
    lines = [l.strip() for l in done.decode("utf-8", "replace").split("\n") if l[:4].isdigit()]
    return {"lines": lines, "offset": offset + len(done),
            "failed_marker": (p.parent / "deploy.failed").exists()}


def read_health(url):
    try:
        h = json.loads(urllib.request.urlopen(url, timeout=5).read())
    except Exception as e:
        return f"unreachable ({type(e).__name__})"
    bad = {k: v for k, v in h.items() if k in ("status", "db") and v != "ok"}
    return "ok" if not bad else "not ok: " + json.dumps(h, separators=(",", ":"))


def read_orchestrator(pane):
    lock = HOME / ".ralph-orchestrator/orchestrator.lock"
    try:
        pid = lock.read_text().split()[0]
        alive = "ralph-orchestrator" in Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
    except (OSError, IndexError):
        alive = False
    r = subprocess.run(["tmux", "capture-pane", "-p", "-J", "-t", pane, "-S", "-400"],
                       capture_output=True, text=True)
    quota = [m.group(0) for m in map(QUOTA_LINE.match, r.stdout.splitlines()) if m] if r.returncode == 0 else []
    return {"alive": alive, "quota_lines": quota}


def collect(state, cfg_projects, pane):
    """Snapshot of every source; a source that failed is None (skipped this pass)."""
    snap = {"now": time.time(), "board": {}, "prs": {}, "open_issues": {}, "deploy": {}, "health": {},
            "orch": None, "errors": []}
    boards = {}
    for repo, spec in cfg_projects.items():
        key = (spec["owner"], spec["board"])
        if key not in boards:
            try:
                boards[key] = read_board(*key)
            except Exception as e:
                boards[key] = None
                snap["errors"].append(f"board {key[1]}: {e}")
        snap["board"][repo] = None if boards[key] is None else boards[key].get(repo, {})
        for name, fn in (("prs", lambda: read_prs(repo, state.setdefault("ci_cache", {}))),
                         ("open_issues", lambda: read_open_issues(repo))):
            try:
                snap[name][repo] = fn()
            except Exception as e:
                snap[name][repo] = None
                snap["errors"].append(f"{name} {repo}: {e}")
        if spec.get("deploy_log"):
            try:
                snap["deploy"][repo] = read_deploy(spec["deploy_log"], state.get("deploy_offset", {}).get(repo))
            except OSError as e:
                snap["errors"].append(f"deploy log {repo}: {e}")
        if spec.get("health_url"):
            snap["health"][repo] = read_health(spec["health_url"])
    try:
        snap["orch"] = read_orchestrator(pane)
    except Exception as e:
        snap["errors"].append(f"orchestrator: {e}")
    return snap


# ── detect: pure — (state, snapshot) -> (alerts, wakes, new state) ─────────────
def detect(state, snap):
    now = snap["now"]
    first = not state.get("initialized")
    new = json.loads(json.dumps(state))
    new["initialized"] = True
    alerts, wakes, board = [], [], []

    # board: moves into a status that waits on the owner; In progress gone quiet
    for repo, items in snap["board"].items():
        if items is None:
            continue
        prev = state.get("board", {}).get(repo)
        prs = snap["prs"].get(repo) or {}
        for n, it in items.items():
            was = (prev or {}).get(n)
            if prev is not None and it["status"] in WAKE_STATUSES and it["status"] != was:
                wakes.append(f"{repo}#{n} moved to {it['status']} (was {was or 'not on the board'})")
            if it["status"] == "In progress":
                last = max([it["updated"]] + [p["updated"] for p in prs.values() if p["issue"] == n])
                key = f"{repo}#{n}@{int(last)}"
                if now - last >= STALE_AFTER and key not in new.setdefault("stale_fired", []):
                    new["stale_fired"].append(key)
                    if not first:
                        wakes.append(f"{repo}#{n} In progress with no issue or PR activity for "
                                     f"{int((now - last) // 3600)} h")
        new.setdefault("board", {})[repo] = {n: it["status"] for n, it in items.items()}
        in_progress = {f"{repo}#{n}@" for n, it in items.items() if it["status"] == "In progress"}
        new["stale_fired"] = [k for k in new.get("stale_fired", [])
                              if not k.startswith(repo + "#") or k[:k.index("@") + 1] in in_progress]

        # open issues with no board item: the orchestrator never sees them
        issues = snap["open_issues"].get(repo)
        if issues is not None:
            for n, i in issues.items():
                key = f"{repo}#{n}"
                if n not in items and now - i["created"] >= OFF_BOARD_AFTER \
                        and IGNORE_LABEL not in i.get("labels", []) \
                        and key not in new.setdefault("offboard_fired", []):
                    new["offboard_fired"].append(key)
                    if not first:
                        board.append((repo, n, i["title"]))
            new["offboard_fired"] = [k for k in new.get("offboard_fired", [])
                                     if not k.startswith(repo + "#")
                                     or (k.split("#")[1] in issues and k.split("#")[1] not in items)]

    # CI red at one head sha long enough that the executor has stopped
    red_since = new.setdefault("ci_red_since", {})
    live_keys = set()
    for repo, prs in snap["prs"].items():
        if prs is None:
            live_keys |= {k for k in red_since if k.startswith(repo + "#")}
            continue
        for n, pr in prs.items():
            if pr["ci"] != "red" or pr["draft"]:
                continue
            key = f"{repo}#{n}@{pr['sha'][:12]}"
            live_keys.add(key)
            if key not in red_since:
                red_since[key] = {"since": now, "fired": first}
            if not red_since[key]["fired"] and now - red_since[key]["since"] >= CI_STOPPED_AFTER:
                red_since[key]["fired"] = True
                wakes.append(f"{repo} PR #{n} CI red for {int((now - red_since[key]['since']) // 60)} min "
                             f"at {pr['sha'][:7]} with no new push: {pr['title']}")
    for k in set(red_since) - live_keys:
        del red_since[k]
    cache = new.get("ci_cache", {})
    keep = {pr["sha"] for prs in snap["prs"].values() if prs for pr in prs.values()}
    new["ci_cache"] = {s: v for s, v in cache.items() if s in keep}

    # deploy log: failures alert, a successful deploy asks for verification
    for repo, d in snap["deploy"].items():
        last_ok = state.get("last_deployed", {}).get(repo)
        for line in d["lines"]:
            m = DEPLOY_OK.match(line)
            if m:
                if not first:
                    rng = f" (previous {last_ok})" if last_ok else ""
                    wakes.append(f"{repo} deployed {m.group(1)} ok{rng}: verify what shipped")
                last_ok = m.group(1)
                new.setdefault("last_deployed", {})[repo] = last_ok
            elif not DEPLOY_PROGRESS.match(line) and not BACKUP_OK.match(line) and not first:
                alerts.append(f"{repo} deploy log: {line.split(' ', 1)[1]}")
        was_failed = state.get("deploy_failed", {}).get(repo, False)
        if d["failed_marker"] and not was_failed and not first:
            alerts.append(f"{repo}: deploy.failed is set, deploys are stopped until it is cleared")
        new.setdefault("deploy_failed", {})[repo] = d["failed_marker"]
        new.setdefault("deploy_offset", {})[repo] = d["offset"]

    # health, debounced both ways
    for repo, h in snap["health"].items():
        hs = new.setdefault("health", {}).setdefault(repo, {"fails": 0, "alerted": False})
        if h == "ok":
            if hs["alerted"]:
                alerts.append(f"{repo} health is back to ok")
            hs.update(fails=0, alerted=False)
        else:
            hs["fails"] += 1
            if hs["fails"] >= DOWN_AFTER and not hs["alerted"]:
                hs["alerted"] = True
                alerts.append(f"{repo} health {h} ({hs['fails']} checks in a row)")

    # orchestrator process and quota pauses
    o = snap["orch"]
    if o is not None:
        os_ = new.setdefault("orch", {"fails": 0, "alerted": False})
        if o["alive"]:
            if os_["alerted"]:
                alerts.append("orchestrator is running again")
            os_.update(fails=0, alerted=False)
        else:
            os_["fails"] += 1
            if os_["fails"] >= DOWN_AFTER and not os_["alerted"]:
                os_["alerted"] = True
                alerts.append("orchestrator is not running (tmux main:3.1). An investigator may restart it.")
        seen = state.get("quota_last", "")
        fresh = [l for l in o["quota_lines"] if l[:19] > seen]
        if fresh:
            new["quota_last"] = fresh[-1][:19]
            if not first:
                alerts.append("orchestrator paused on quota: " + fresh[-1][19:].strip().removeprefix("quota hit — "))
    return alerts, wakes, board, new


# ── send ───────────────────────────────────────────────────────────────────────
def send_alerts(group, alerts):
    msg = "⚠️ dev-poller\n" + "\n".join(f"• {a}" for a in alerts)
    r = subprocess.run(["openclaw", "message", "send", "--channel", "whatsapp", "--target", group, "-m", msg],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:200] or r.stdout.strip()[:200])


def wake_openclaw(group, wakes):
    msg = ("[poller event]\n" + "\n".join(f"- {w}" for w in wakes)
           + "\nHandle each as the dev skill's \"Poller events\" section says.")
    # Its own transient unit: systemd kills a oneshot service's leftover processes when it exits,
    # and OpenClaw's turn can outlast this pass. Output: journalctl --user -u dev-poller-wake-*
    openclaw = shutil.which("openclaw") or str(HOME / ".local/bin/openclaw")
    subprocess.run(["systemd-run", "--user", "--collect", "--quiet", f"--unit=dev-poller-wake-{int(time.time())}",
                    "--", openclaw, "agent", "--session-key", f"agent:main:whatsapp:group:{group}",
                    "--message", msg, "--deliver", "--reply-channel", "whatsapp", "--reply-to", group,
                    "--timeout", "900", "--json"], check=True, capture_output=True, text=True, timeout=30)


def put_on_board(board):
    """Backstop for issues filed outside file-issue: Needs Triage, which the orchestrator triages."""
    tool = Path(__file__).resolve().parent.parent / "dev-workflow/bin/set-status"
    out = []
    for repo, n, title in board:
        r = subprocess.run([sys.executable, str(tool), repo, n, "Needs Triage"],
                           capture_output=True, text=True, timeout=120)
        if r.returncode == 0:
            out.append(f"{repo}#{n} was off the board; added it as Needs Triage: {title}")
        else:
            out.append(f"{repo}#{n} is off the board and adding it failed ({r.stderr.strip()[:120]}), "
                       f"so the orchestrator won't see it: {title}")
        log(f"board backstop {repo}#{n}: rc={r.returncode} {r.stdout.strip()} {r.stderr.strip()[:200]}")
    return out


def main():
    dry = "--dry-run" in sys.argv
    cfg = env_file()
    group = cfg["OPENCLAW_DEV_GROUP"]
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    snap = collect(state, projects(), cfg.get("ORCH_PANE", "main:3.1"))
    alerts, wakes, board, new = detect(state, snap)
    if not dry:
        alerts += put_on_board(board)
    alerts = new.pop("pending_alerts", []) + alerts            # retry what failed to go out last time
    wakes = new.pop("pending_wakes", []) + wakes
    for e in snap["errors"]:
        log(f"skip: {e}")
    if dry:
        print(json.dumps({"alerts": alerts, "wakes": wakes, "board": board, "errors": snap["errors"],
                          "baseline": not state.get("initialized")}, indent=2))
        return
    if alerts:
        try:
            send_alerts(group, alerts)
            log(f"alerted: {alerts}")
        except Exception as e:
            new["pending_alerts"] = alerts
            log(f"alert send failed, will retry: {e}")
    if wakes:
        try:
            wake_openclaw(group, wakes)
            log(f"woke OpenClaw: {wakes}")
        except Exception as e:
            new["pending_wakes"] = wakes
            log(f"wake failed, will retry: {e}")
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(new, indent=1))
    tmp.replace(STATE)


if __name__ == "__main__":
    main()
