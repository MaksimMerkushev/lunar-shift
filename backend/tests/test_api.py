"""The HTTP API: plan, re-plan, benchmark solve/evaluate, and rejection of broken input."""
from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from backend import server

ROOT = Path(__file__).resolve().parents[2]


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, path, body=None):
        req = urllib.request.Request(self.url + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_health(self):
        code, j = self.call("/api/health")
        self.assertEqual(code, 200)
        self.assertEqual([p["id"] for p in j["planners"]], ["greedy", "balanced", "anneal", "tabu", "genetic", "ants"])

    def test_plan_then_close_bridge(self):
        code, run = self.call("/api/plan", {"level": 0, "period": 0, "count": 2, "method": "greedy"})
        self.assertEqual(code, 200)
        self.assertEqual(len(run["vans"]), 2)
        code, x = self.call("/api/replan", {"run": {**run, "t": 4}, "edge": 0})
        self.assertEqual(code, 200)
        self.assertEqual(x["closed"], [0])
        self.assertIn("Moon Bridge: closed. Tmax: 12 min → 17 min.", x["log"][-1]["text"])

    def test_every_planner_answers(self):
        for m in ("greedy", "balanced", "anneal", "tabu", "genetic", "ants"):
            code, run = self.call("/api/plan", {"level": 2, "period": 1, "count": 5, "method": m})
            self.assertEqual(code, 200, run)
            self.assertEqual(run["method"], m)
            code, x = self.call("/api/replan", {"run": {**run, "t": 6}, "edge": 4})
            self.assertEqual(code, 200, x)

    def test_fleet_sizing(self):
        code, a = self.call("/api/fleet", {"level": 1, "period": 1})
        self.assertEqual(code, 200)
        self.assertEqual(a["recommended"]["count"], 3)
        self.assertEqual(self.call("/api/fleet", {"level": 5, "period": 1})[0], 400)

    def test_shared_benchmark_tab(self):
        code, cases = self.call("/api/shared/cases")
        self.assertEqual(code, 200)
        self.assertEqual(len(cases), 1000)
        code, case = self.call("/api/shared/cases/edge_closure_detour")
        self.assertEqual((code, case["id"]), (200, "edge_closure_detour"))
        code, res = self.call("/api/shared/solve", {"id": "edge_closure_detour", "method": "ants"})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["referee"]["complete"])
        self.assertAlmostEqual(res["referee"]["makespan_minutes"], 8.0)
        self.assertEqual(len(res["node_ids"]), len(res["case"]["nodes"]))
        self.assertEqual(self.call("/api/shared/solve", {"id": "../etc/passwd", "method": "ants"})[0], 400)
        self.assertEqual(self.call("/api/shared/cases/nope")[0], 400)

    def test_broken_input_is_rejected(self):
        code, run = self.call("/api/plan", {"level": 0, "period": 0, "count": 2})
        bad = [{"level": 9, "period": 0, "count": 2}, {"level": 0, "period": 0, "count": 7},
               {"level": 0, "period": 0, "count": 2, "method": "magic"}]
        for b in bad:
            self.assertEqual(self.call("/api/plan", b)[0], 400, b)
        for r, e in [({**run, "t": -1}, 0), (run, 99), ({**run, "vans": run["vans"][:1]}, 0),
                     ({**run, "closed": [0, 0]}, 1), ({**run, "initial": [1, 2]}, 0)]:
            self.assertEqual(self.call("/api/replan", {"run": r, "edge": e})[0], 400)

    def test_benchmark_solve_and_evaluate(self):
        code, names = self.call("/api/instances")
        self.assertEqual(code, 200)
        self.assertIn("hard_s1_daytime", names)
        inst = json.loads((ROOT / "bench" / "instances" / "hard_s1_daytime.json").read_text())
        code, res = self.call("/api/solve", {"instance": inst, "method": "ants"})
        self.assertEqual(code, 200, res)
        self.assertEqual(res["metrics"]["unresolved"], 0)
        code, ref = self.call("/api/evaluate", {"instance": inst, "plan": res["plan"]})
        self.assertEqual(code, 200)
        self.assertTrue(ref["valid"], ref)
        cheat = {"vans": [{"stops": [{"zone": 0, "q": 11}]}] + [{"stops": []}] * 4}
        code, ref = self.call("/api/evaluate", {"instance": inst, "plan": cheat})
        self.assertFalse(ref["valid"])


if __name__ == "__main__":
    unittest.main()
