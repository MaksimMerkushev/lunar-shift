"""Adapter for the hackathon's shared benchmark (benchmarks_v2 format).

A small case of our own in that format: a road closes while van v0 drives towards it.  The benchmark
itself (benchmarks_v2/, or env SHARED_BENCH_DIR) is used to check its control cases with its own referee.
"""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from backend import shared_bench as sb

P = ("morning", "daytime", "evening", "night")


def edge(a, b, km, minutes):
    return {"id": f"{a}_{b}", "from": a, "to": b, "distance_km": km, "travel_minutes": {p: minutes for p in P}}


def two_way(a, b, km, minutes):
    return [edge(a, b, km, minutes), edge(b, a, km, minutes)]


CASE = {
    "version": 2, "id": "own_detour", "difficulty": "edge", "period": "morning", "day_type": "weekday",
    "deadline_minutes": 180, "synthetic": True, "distance_model": "weighted_graph",
    "nodes": [{"id": n, "x_km": x, "y_km": y} for n, x, y in
              (("A", 0, 0), ("B", 0, 1), ("X", 1, 0), ("C", 1, 1), ("D", 2, 0))],
    "edges": two_way("A", "X", 1.0, 2) + two_way("X", "D", 1.0, 2) + two_way("X", "C", 1.2, 3)
             + two_way("C", "D", 1.2, 3) + two_way("B", "C", 1.0, 2),
    "stations": [{"id": "a", "node_id": "A", "kind": "residential", "available": 81, "target": 75},
                 {"id": "b", "node_id": "B", "kind": "transit", "available": 50, "target": 50},
                 {"id": "d", "node_id": "D", "kind": "business", "available": 19, "target": 25}],
    "trucks": [{"id": "v0", "start_node_id": "A", "capacity": 10, "initial_load": 0},
               {"id": "v1", "start_node_id": "B", "capacity": 10, "initial_load": 0}],
    "events": [{"at_minute": 1, "edge_ids": ["X_D", "D_X"]}],
}


def replay(case, solution):
    """Minimal independent check: paths are contiguous, closed roads are not entered after the event,
    stock and capacity stay valid, every target is met."""
    edges = {e["id"]: e for e in case["edges"]}
    node = {s["id"]: s["node_id"] for s in case["stations"]}
    stock = {s["id"]: s["available"] for s in case["stations"]}
    ev = case["events"][0]
    makespan = 0.0
    for route in solution["routes"]:
        truck = next(t for t in case["trucks"] if t["id"] == route["truck_id"])
        pos, t, load = truck["start_node_id"], 0.0, 0
        for stop in route["stops"]:
            for eid in stop["edge_ids"]:
                e = edges[eid]
                assert e["from"] == pos, "path must be contiguous"
                assert not (eid in ev["edge_ids"] and t >= ev["at_minute"]), "entered a closed road"
                t += e["travel_minutes"][case["period"]]
                pos = e["to"]
            assert pos == node[stop["station_id"]]
            load += stop.get("pickup", 0) - stop.get("drop", 0)
            stock[stop["station_id"]] += stop.get("drop", 0) - stop.get("pickup", 0)
            assert 0 <= load <= 10 and min(stock.values()) >= 0
        makespan = max(makespan, t)
    assert all(stock[s["id"]] == s["target"] for s in case["stations"])
    return makespan


class SharedBenchmark(unittest.TestCase):
    def test_closure_while_driving_is_avoided(self):
        for method in ("greedy", "anneal", "tabu", "genetic", "ants"):
            res = sb.solve_case(CASE, method)
            makespan = replay(CASE, res["solution"])
            self.assertEqual(res["final"]["unresolved"], 0)
            self.assertAlmostEqual(makespan, res["final"]["time"])
            v0 = next(r for r in res["solution"]["routes"] if r["truck_id"] == "v0")
            path = [e for s in v0["stops"] for e in s["edge_ids"]]
            self.assertEqual(path, ["A_X", "X_C", "C_D"], method)        # entered A->X, then around X->D
            self.assertAlmostEqual(makespan, 8.0)

    def test_rejects_other_formats(self):
        with self.assertRaises(ValueError):
            sb.load_case({"version": 1})

    @unittest.skipUnless((Path(os.environ.get("SHARED_BENCH_DIR", sb.BENCH_DIR)) / "benchmark.py").exists(),
                         "benchmarks_v2 folder not found")
    def test_control_cases_with_their_referee(self):
        root = Path(os.environ.get("SHARED_BENCH_DIR", sb.BENCH_DIR))
        ref = sb._load_referee(root / "benchmark.py")
        for path in sorted((root / "cases").glob("edge_*.json")):
            case = json.loads(path.read_text())
            for method in ("greedy", "ants"):
                out = ref.evaluate(case, sb.solve_case(case, method)["solution"])
                self.assertTrue(out["complete"], (path.name, method))
        detour = json.loads((root / "cases" / "edge_closure_detour.json").read_text())
        out = ref.evaluate(detour, sb.solve_case(detour, "ants")["solution"])
        self.assertAlmostEqual(out["makespan_minutes"], 8.0)              # the answer given in their README
        self.assertAlmostEqual(out["distance_km"], 4.9)


if __name__ == "__main__":
    unittest.main()
