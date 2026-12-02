"""The backend's port of the model must give exactly what the browser computes.

Runs src/model.ts through `npx tsx` (skipped if Node is not installed) and compares every
scenario (3 levels x 4 periods x 2-5 vans x 2 methods) and 2,352 x 2 road closures.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from dataclasses import asdict
from pathlib import Path

from backend import core
from backend.city import LEVELS, NODES, PERIODS, ROADS

ROOT = Path(__file__).resolve().parents[2]


def norm(x):
    """JSON round trip with floats rounded to 1e-9 (JS and Python print floats differently)."""
    if isinstance(x, float):
        return round(x, 9)
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items()}
    if isinstance(x, list):
        return [norm(v) for v in x]
    return x


@unittest.skipUnless(shutil.which("npx") and (ROOT / "node_modules").exists(), "needs Node.js and npm install")
class ParityWithFrontend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = subprocess.run(["npx", "tsx", "backend/tests/parity_dump.ts"], cwd=ROOT, check=True,
                             capture_output=True, text=True)
        cls.ts = json.loads(out.stdout)

    def test_city_is_the_same(self):
        c = self.ts["city"]
        self.assertEqual(norm(c["nodes"]), norm([{"name": n.name, "x": n.x, "y": n.y} for n in NODES]))
        roads = [{k: v for k, v in asdict(r).items() if k != "oneway"} for r in ROADS]
        self.assertEqual(norm(c["roads"]), norm(roads))
        self.assertEqual(norm(c["levels"]), norm([asdict(lv) for lv in LEVELS]))
        self.assertEqual(norm(c["periods"]), norm([{**asdict(p), "d": list(p.d)} for p in PERIODS]))

    def test_every_plan_is_the_same(self):
        i = 0
        for level in range(3):
            for period in range(4):
                for count in range(2, 6):
                    for method in ("greedy", "anneal"):
                        py = core.create_run(level, period, count, method)
                        self.assertEqual(norm(py), norm(self.ts["runs"][i]), (level, period, count, method))
                        i += 1

    def test_every_road_closure_is_the_same(self):
        runs = {}
        for case in self.ts["toggles"]:
            level, period, count, method, t, e = case["key"]
            key = (level, period, count, method)
            if key not in runs:
                runs[key] = core.create_run(level, period, count, method)
            x = core.toggle_road({**runs[key], "t": t}, e)
            y = core.toggle_road({**x, "t": t + 3}, (e + 4) % len(ROADS))
            self.assertEqual(norm(x), norm(case["x"]), case["key"])
            self.assertEqual(norm(y), norm(case["y"]), case["key"])


if __name__ == "__main__":
    unittest.main()
