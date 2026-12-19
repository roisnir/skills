"""Staged tests for detect(): every event fires once, and the baseline pass fires nothing.

    python3 -m unittest dev-poller/test_poller.py      (from the repo root)
"""
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("poller", Path(__file__).with_name("poller.py"))
poller = importlib.util.module_from_spec(spec)
spec.loader.exec_module(poller)

R = "o/app"
H = 3600


def snap(now, board=None, prs=None, issues=None, deploy=None, health="ok", alive=True, quota=()):
    return {"now": now, "errors": [],
            "board": {R: board if board is not None else {}},
            "prs": {R: prs if prs is not None else {}},
            "open_issues": {R: issues if issues is not None else {}},
            "deploy": {R: {"lines": list(deploy or []), "offset": 0, "failed_marker": False}},
            "health": {R: health},
            "orch": {"alive": alive, "quota_lines": list(quota)}}


def item(status, updated=0):
    return {"status": status, "updated": updated}


def run(state, *snaps):
    """Feed passes in order; return (alerts, wakes) of each pass and the final state."""
    out = []
    for s in snaps:
        a, w, b, state = poller.detect(state, s)
        out.append((a, w) if not b else (a, w, b))
    return out, state


class Baseline(unittest.TestCase):
    def test_first_pass_fires_nothing_but_records(self):
        s = snap(100 * H, board={"1": item("Ready For Human"), "2": item("In progress", 0)},
                 issues={"9": {"title": "x", "created": 0, "labels": []}},
                 deploy=["2026-12-01T00:00:00+02:00 deployed abc1234 ok", "2026-12-02T00:00:00+02:00 build failed"],
                 quota=["2026-12-01 10:00:00  quota hit — will wake at 11:00"])
        (res,), state = run({}, s)
        self.assertEqual(res, ([], []))
        self.assertEqual(state["last_deployed"][R], "abc1234")
        # the next pass (the log offset has moved past those lines) is still silent
        s["deploy"][R]["lines"] = []
        (res,), _ = run(state, s)
        self.assertEqual(res, ([], []))


class Events(unittest.TestCase):
    def setUp(self):
        _, self.state = run({}, snap(0, board={"1": item("In review")}))

    def test_ready_for_human_and_needs_info_wake_once(self):
        b = {"1": item("Ready For Human"), "5": item("Needs Info")}
        (p1, p2), _ = run(self.state, snap(10, board=b), snap(20, board=b))
        self.assertEqual(len(p1[1]), 2)
        self.assertIn("o/app#1 moved to Ready For Human (was In review)", p1[1])
        self.assertIn("o/app#5 moved to Needs Info (was not on the board)", p1[1])
        self.assertEqual(p2, ([], []))

    def test_other_moves_are_quiet(self):
        (p,), _ = run(self.state, snap(10, board={"1": item("Done")}))
        self.assertEqual(p, ([], []))

    def test_in_progress_stale_wakes_once_and_rearms_on_activity(self):
        b = {"1": item("In progress", 0)}
        (p1, p2, p3), st = run(self.state, snap(5 * H, board=b), snap(7 * H, board=b), snap(8 * H, board=b))
        self.assertEqual(p1, ([], []))
        self.assertEqual(len(p2[1]), 1)
        self.assertEqual(p3, ([], []))
        # PR activity on the issue's branch counts; new silence fires again
        pr = {"10": {"title": "t", "sha": "s1", "ci": "green", "updated": 9 * H, "issue": "1", "draft": False}}
        (q1, q2), _ = run(st, snap(10 * H, board=b, prs=pr), snap(16 * H, board=b, prs=pr))
        self.assertEqual(q1, ([], []))
        self.assertEqual(len(q2[1]), 1)

    def test_off_board_issue_is_boarded_once_after_grace(self):
        iss = {"7": {"title": "New thing", "created": 0, "labels": []},
               "8": {"title": "Skip me", "created": 0, "labels": ["ultra-ralph"]}}
        b = {"1": item("In review")}
        (p1, p2, p3), _ = run(self.state, snap(60, board=b, issues=iss), snap(6 * 60, board=b, issues=iss),
                              snap(30 * 60, board=b, issues=iss))
        self.assertEqual(p1, ([], []))
        self.assertEqual(p2, ([], [], [("o/app", "7", "New thing")]))
        self.assertEqual(p3, ([], []))

    def test_ci_red_wakes_after_executor_stops_once_per_sha(self):
        red = lambda sha: {"3": {"title": "Fix", "sha": sha, "ci": "red", "updated": 0, "issue": "1", "draft": False}}
        (p1, p2, p3, p4, p5), _ = run(self.state, snap(0, prs=red("aaa")), snap(31 * 60, prs=red("aaa")),
                                      snap(40 * 60, prs=red("aaa")), snap(50 * 60, prs=red("bbb")),
                                      snap(81 * 60, prs=red("bbb")))
        self.assertEqual([len(p[1]) for p in (p1, p2, p3, p4, p5)], [0, 1, 0, 0, 1])

    def test_deploy_ok_wakes_failure_alerts_progress_quiet(self):
        lines = ["2026-12-19T00:00:00+02:00 deploying def5678 (was abc1234, running abc1234)",
                 "2026-12-19T00:01:00+02:00 deployed def5678 ok",
                 "2026-12-19T00:02:00+02:00 backup 20261219 ok",
                 "2026-12-19T00:03:00+02:00 migration failed"]
        _, st = run({}, snap(0, deploy=["2026-12-18T00:00:00+02:00 deployed abc1234 ok"]))
        (p, q), _ = run(st, snap(10, deploy=lines), snap(20))
        self.assertEqual(p[1], ["o/app deployed def5678 ok (previous abc1234): verify what shipped"])
        self.assertEqual(p[0], ["o/app deploy log: migration failed"])
        self.assertEqual(q, ([], []))

    def test_health_debounced_down_and_back(self):
        (a, b, c, d), _ = run(self.state, snap(1, health="unreachable (URLError)"),
                              snap(2, health="unreachable (URLError)"), snap(3, health="unreachable (URLError)"),
                              snap(4))
        self.assertEqual([len(x[0]) for x in (a, b, c, d)], [0, 1, 0, 1])
        self.assertIn("health is back", d[0][0])

    def test_orchestrator_down_and_quota(self):
        (a, b, c), _ = run(self.state, snap(1, alive=False), snap(2, alive=False), snap(3))
        self.assertEqual([len(x[0]) for x in (a, b, c)], [0, 1, 1])
        q = ["2026-12-19 10:00:00  quota hit — will wake at 11:00"]
        (p1, p2), _ = run(self.state, snap(5, quota=q), snap(6, quota=q))
        self.assertEqual(p1[0], ["orchestrator paused on quota: will wake at 11:00"])
        self.assertEqual(p2, ([], []))

    def test_failed_source_is_skipped_not_guessed(self):
        s = snap(10)
        s["board"][R] = None
        s["prs"][R] = None
        s["orch"] = None
        (p,), st = run(self.state, s)
        self.assertEqual(p, ([], []))
        self.assertEqual(st["board"][R], {"1": "In review"})


class DeployLog(unittest.TestCase):
    def test_offsets_are_bytes_even_with_carriage_returns(self):
        import tempfile, os
        d = tempfile.mkdtemp()
        p = os.path.join(d, "deploy.log")
        with open(p, "wb") as f:
            f.write(b"2026-12-01T00:00:00+02:00 deployed abc1234 ok\r\n Container x  Started \r\r\n\xff\n")
        first = poller.read_deploy(p, None)
        self.assertEqual(first["offset"], os.path.getsize(p))
        self.assertEqual(first["lines"], ["2026-12-01T00:00:00+02:00 deployed abc1234 ok"])
        with open(p, "ab") as f:
            f.write(b"2026-12-02T00:00:00+02:00 build failed\n2026-12-02T00:0")   # last line still being written
        second = poller.read_deploy(p, first["offset"])
        self.assertEqual(second["lines"], ["2026-12-02T00:00:00+02:00 build failed"])
        self.assertEqual(poller.read_deploy(p, second["offset"])["lines"], [])


if __name__ == "__main__":
    unittest.main()
