"""Invariants that make the numbers trustworthy (brief, slides 22-24).

Every plan of every planner on every scenario, and re-plans after hundreds of road closures:
  * vans drive along existing roads in an allowed direction, edge by edge, with the period's times;
  * no zone ever has fewer than 0 scooters, no van carries more than 10, no scooter is lost;
  * at the end all imbalances are resolved;
  * after a closure nothing that already happened changes and no van enters a closed road.
"""
from __future__ import annotations

import itertools
import random
import unittest

from backend import core, engine, planners
from backend.city import CAP, LEVELS
from backend.graph import GRAPH as g


def check_vans(tc: unittest.TestCase, run: dict, allow_unresolved: bool = False):
    period = run["c"]["period"]
    for v in run["vans"]:
        pos, t = v["home"], 0
        for leg in v["legs"]:
            tc.assertEqual(leg["a"], pos, "legs must be contiguous")
            tc.assertEqual(g.arc(leg["edge"], leg["a"]), leg["b"], "edge must connect a -> b")
            tc.assertGreaterEqual(leg["start"], t)
            tc.assertEqual(leg["end"] - leg["start"], g.minutes(leg["edge"], period))
            pos, t = leg["b"], leg["end"]
        prev_at = 0
        for k, s in enumerate(v["visits"]):
            tc.assertEqual(s["z"], v["jobs"][k]["z"])
            tc.assertEqual(s["q"], v["jobs"][k]["q"])
            tc.assertGreaterEqual(s["at"], prev_at)
            legs = [leg for leg in v["legs"] if leg["job"] == k]
            if legs:                       # the van is at the zone; it may have waited for a re-plan
                tc.assertEqual(legs[-1]["b"], s["z"])
                tc.assertGreaterEqual(s["at"], legs[-1]["end"])
            later = [leg for leg in v["legs"] if leg["job"] > k]
            if later:
                tc.assertGreaterEqual(later[0]["start"], s["at"])
            prev_at = s["at"]
    total = sum(run["initial"])
    for t in range(0, int(core.horizon(run["vans"])) + 1):
        st = core.state_at(run["initial"], run["target"], run["vans"], t)
        tc.assertTrue(all(n >= 0 for n in st["stock"]), (t, st))
        tc.assertTrue(all(0 <= c <= CAP for c in st["cargo"]), (t, st))
        tc.assertEqual(sum(st["stock"]) + sum(st["cargo"]), total)
    if not allow_unresolved:
        end = core.state_at(run["initial"], run["target"], run["vans"], core.horizon(run["vans"]))
        tc.assertEqual(end["left"], 0, "all imbalances must be resolved")
        tc.assertEqual(sum(end["cargo"]), 0, "vans end empty")


class Plans(unittest.TestCase):
    def test_every_planner_on_every_scenario(self):
        for level, period, count in itertools.product(range(3), range(4), range(2, 6)):
            for method in engine.PLANNERS:
                run = engine.create_run(level, period, count, method)
                with self.subTest(level=level, period=period, count=count, method=method):
                    check_vans(self, run)
                    row = next(b for b in run["bench"] if b["method"] == method)
                    self.assertAlmostEqual(row["km"], core.total_km(g, run["vans"]))
                    self.assertEqual(row["time"], core.tmax(run["vans"]))

    def test_metaheuristics_never_worse_than_greedy(self):
        for level, period in itertools.product(range(3), range(4)):
            run = engine.create_run(level, period, LEVELS[level].vans)
            b = {x["method"]: x for x in run["bench"]}
            w = LEVELS[level].window
            key = lambda m: (max(0, b[m]["time"] - w), round(b[m]["km"], 9))   # noqa: E731
            for m in ("tabu", "genetic", "ants"):
                self.assertLessEqual(key(m), min(key("greedy"), key("balanced")), (level, period, m))

    def test_balanced_greedy_spreads_work_over_vans(self):
        """Level 01, morning -> day: the original greedy piles trips on one van (19 km, 72 min);
        the makespan-aware greedy (colleague's idea) gives 14 km and 44 min."""
        run = engine.create_run(0, 1, 2, "balanced")
        b = {x["method"]: x for x in run["bench"]}
        self.assertEqual((round(b["greedy"]["km"], 2), b["greedy"]["time"]), (19.0, 72))
        self.assertEqual((round(b["balanced"]["km"], 2), b["balanced"]["time"]), (14.0, 44))
        check_vans(self, run)

    def test_lower_bound_is_below_loaded_km(self):
        for level, period in itertools.product(range(3), range(4)):
            for method in engine.PLANNERS:
                run = engine.create_run(level, period, LEVELS[level].vans, method)
                loaded = 0.0
                for v in run["vans"]:
                    for leg in v["legs"]:
                        st = core.state_at(run["initial"], run["target"], [{**v, "visits": [s for s in v["visits"] if s["at"] <= leg["start"]]}], leg["start"])
                        if st["cargo"][0] > 0:
                            loaded += g.roads[leg["edge"]].km
                self.assertLessEqual(run["bound"], loaded + 1e-9, (level, period, method))

    def test_control_scenario_of_the_demo(self):
        run = engine.create_run(0, 0, 2, "greedy")
        self.assertAlmostEqual(core.total_km(g, run["vans"]), 5)
        self.assertEqual(core.tmax(run["vans"]), 12)
        x = engine.replan({**run, "t": 4}, 0)                          # 06:44 Moon Bridge closes
        self.assertAlmostEqual(core.total_km(g, x["vans"]), 6)
        self.assertEqual(core.tmax(x["vans"]), 17)
        self.assertEqual(core.state_at(x["initial"], x["target"], x["vans"], 4)["cargo"], [8, 6])


class FleetSizing(unittest.TestCase):
    def test_recommends_the_smallest_fleet_that_is_on_time(self):
        for level, period in itertools.product(range(3), range(4)):
            a = engine.fleet_advice(level, period)
            self.assertEqual([r["count"] for r in a["rows"]], [2, 3, 4, 5])
            rec = a["recommended"]
            on_time = [r["count"] for r in a["rows"] if r["on_time"]]
            if on_time:
                self.assertEqual(rec["count"], min(on_time))
                self.assertTrue(rec["on_time"])
            else:                                    # nobody makes it: fastest fleet, start earlier
                fastest = min(a["rows"], key=lambda r: (r["time"], r["km"]))
                self.assertEqual(rec["count"], fastest["count"])
                self.assertEqual(rec["start_earlier"], fastest["time"] - a["window"])
            for r in a["rows"]:                      # each row is a real plan of that fleet size
                run = engine.create_run(level, period, r["count"], r["method"])
                self.assertAlmostEqual(core.total_km(g, run["vans"]), r["km"])

    def test_city_hour_morning_needs_three_vans(self):
        a = engine.fleet_advice(1, 1)
        self.assertEqual(a["recommended"]["count"], 3)
        self.assertFalse(a["rows"][0]["on_time"])


class Replanning(unittest.TestCase):
    def check_replan(self, run, t, edge):
        before = {**run, "t": t}
        x = engine.replan(before, edge)
        closed = set(x["closed"])
        for old, new in zip(before["vans"], x["vans"]):
            done = [s for s in old["visits"] if s["at"] <= t]          # a new stop may happen right now (at == t)
            self.assertEqual(done, new["visits"][:len(done)])
            self.assertEqual([leg for leg in old["legs"] if leg["start"] < t], [leg for leg in new["legs"] if leg["start"] < t])
            for leg in new["legs"]:
                if leg["start"] >= t:
                    self.assertNotIn(leg["edge"], closed, "a van must not enter a closed road")
        check_vans(self, x, allow_unresolved=True)
        base = core.toggle_road(before, edge)
        w = LEVELS[run["c"]["level"]].window
        self.assertLessEqual(engine._key(run, x["vans"], w), engine._key(run, base["vans"], w))
        return x

    def test_random_closures_and_reopening(self):
        rng = random.Random(3)
        for _ in range(120):
            level, period = rng.randrange(3), rng.randrange(4)
            count, method = rng.randrange(2, 6), rng.choice(engine.PLANNERS)
            run = engine.create_run(level, period, count, method)
            t = rng.randrange(0, 15)
            e1, e2 = rng.sample(range(len(g.roads)), 2)
            x = self.check_replan(run, t, e1)
            y = self.check_replan(x, t + rng.randrange(0, 5), e2)
            z = self.check_replan(y, y["t"] + 2, e1)                 # re-open the first road
            self.assertNotIn(e1, z["closed"])

    def test_all_resolved_when_graph_stays_connected(self):
        run = engine.create_run(2, 1, 5, "tabu")
        for e in range(len(g.roads)):
            x = engine.replan({**run, "t": 5}, e)
            if all(g.table(1, x["closed"])[a][b] is not None for a in range(g.n) for b in range(g.n)):
                check_vans(self, x)

    def test_both_bridges_closed_is_reported(self):
        run = engine.create_run(0, 0, 2, "greedy")
        x = engine.replan(engine.replan(run, 0), 4)
        self.assertTrue("cannot be delivered" in x["log"][-1]["text"] or core.tmax(x["vans"]) is None)


class Search(unittest.TestCase):
    def test_astar_is_optimal_and_expands_less(self):
        rng = random.Random(5)
        for p in range(4):
            closed = rng.sample(range(len(g.roads)), 2)
            for a, b in itertools.product(range(g.n), repeat=2):
                pa = g.astar(a, b, p, closed)
                rec = []
                pd = g.astar(a, b, p, closed, rec, heuristic=False)
                self.assertEqual(pa is None, pd is None)
                if pa is not None:
                    self.assertEqual(g.path_cost(pa, p)[1], g.path_cost(pd, p)[1])
                    rec_a = []
                    g.astar(a, b, p, closed, rec_a)
                    self.assertLessEqual(len(rec_a), len(rec))

    def test_traffic_slows_main_roads_more(self):
        for e, r in enumerate(g.roads):
            self.assertGreaterEqual(g.minutes(e, 3), g.minutes(e, 0))

    def test_pmx_matches_the_lecture_example(self):
        """Week 10 lecture, slides 21-28: parents, cut points 2..7 and both children."""
        p1, p2 = [2, 6, 7, 1, 9, 0, 5, 4, 8, 3], [7, 5, 6, 3, 0, 9, 8, 1, 2, 4]
        self.assertEqual(planners.pmx(p1, p2, 2, 7), [6, 8, 7, 1, 9, 0, 5, 4, 2, 3])
        self.assertEqual(planners.pmx(p2, p1, 2, 7), [2, 7, 6, 3, 0, 9, 8, 1, 5, 4])
        rng = random.Random(1)
        for _ in range(200):                                 # always a permutation: no visit lost or doubled
            a, b = sorted(rng.sample(range(12), 2))
            x, y = rng.sample(range(12), 12), rng.sample(range(12), 12)
            self.assertEqual(sorted(planners.pmx(x, y, a, b)), list(range(12)))

    def test_decoder_respects_capacity_with_cargo_on_board(self):
        P = planners.Problem(g, 0, [5, -12, 0, -3, 10, 0], [planners.Van(0, 0, 0), planners.Van(4, 3, 0)], 30)
        res = planners.repair(P, planners.decode(P, planners.greedy_routes(P)))
        self.assertEqual(res.unresolved, 0)
        P2 = planners.Problem(g, 0, [0, -8, 0, 0, 0, 0], [planners.Van(5, 0, 8)], 30)
        res2 = planners.decode(P2, planners.greedy_routes(P2))
        self.assertEqual(res2.unresolved, 0)


if __name__ == "__main__":
    unittest.main()
