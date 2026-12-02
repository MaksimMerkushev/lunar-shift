"""Adapter for the shared benchmark of the hackathon (benchmarks_v2, 1 000 cases made by another team).

    python3 -m backend.shared_bench solve benchmarks_v2/cases/hard_morning_s11.json --method ants --output solution.json
    python3 -m backend.shared_bench run                      # all cases in benchmarks_v2/, checked by its referee

A case has its own city: directed edges with separate minutes per period, stations on nodes, 2-5 empty
trucks, a hard deadline and closure events (`at_minute`, `edge_ids`, both directions of a road).
We map it onto our model (stations = zones, trucks = vans), plan at minute 0 without knowing the
events, and re-plan at every event exactly like the web app does.  The output is the benchmark's
solution format with the paths we actually drove (`edge_ids`), so the benchmark's referee checks our
own routing, entry times and closures.  `run --referee` replays every solution with their referee.
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import statistics
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import core, engine, planners
from .city import City, Node, Road
from .graph import Graph

ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = ROOT / "benchmarks_v2"           # the shared benchmark, copied into the project as is


def is_shared_case(case) -> bool:
    return isinstance(case, dict) and case.get("version") == 2 and case.get("distance_model") == "weighted_graph"


def load_case(case: dict):
    """Their case -> our City/Graph.  Station nodes go first (our zones are nodes 0..Z-1)."""
    if not is_shared_case(case):
        raise ValueError("expected a benchmarks_v2 case (version 2, weighted_graph)")
    stations, period = case["stations"], case["period"]
    station_nodes = [s["node_id"] for s in stations]
    if len(set(station_nodes)) != len(station_nodes):
        raise ValueError("expected at most one station per node")
    rest = [n["id"] for n in case["nodes"] if n["id"] not in set(station_nodes)]
    order = station_nodes + rest
    idx = {nid: i for i, nid in enumerate(order)}
    xy = {n["id"]: (float(n.get("x_km", n.get("x", 0.0))), float(n.get("y_km", n.get("y", 0.0)))) for n in case["nodes"]}
    nodes = tuple(Node(nid, *xy[nid]) for nid in order)
    roads = tuple(Road(idx[e["from"]], idx[e["to"]], float(e["distance_km"]), float(e["travel_minutes"][period]),
                       False, e["id"], True) for e in case["edges"])
    caps = {int(t["capacity"]) for t in case["trucks"]}
    if len(caps) != 1:
        raise ValueError("expected trucks of one capacity")
    city = City(nodes=nodes, roads=roads, zones=len(stations), homes=tuple(idx[t["start_node_id"]] for t in case["trucks"]),
                traffic=(0.0,), period_names=(period,), cap=caps.pop(), zone_types=tuple(s.get("kind", "zone") for s in stations))
    g = Graph(city, exact_minutes=[[r.min for r in roads]], fast=True)
    return city, g, {e["id"]: i for i, e in enumerate(case["edges"])}


def solve_case(case: dict, method: str = "ants") -> dict:
    if method not in engine.PLANNERS:
        raise ValueError(f"unknown planner: {method}")
    city, g, edge_index = load_case(case)
    initial = [int(s["available"]) for s in case["stations"]]
    target = [int(s["target"]) for s in case["stations"]]
    if any(int(t.get("initial_load", 0)) for t in case["trucks"]):
        raise ValueError("trucks must start empty")
    d = [a - b for a, b in zip(initial, target)]
    window = float(case["deadline_minutes"])
    starts = list(city.homes)
    t0 = time.perf_counter()
    vans = engine.plan(g, method, 0, window, d, starts, initial, target, city.cap)
    run = {"c": {"level": 0, "period": 0, "count": len(starts)}, "method": method, "initial": initial, "target": target,
           "vans": vans, "t": 0, "closed": [], "oldEdges": [], "window": window,
           "log": [{"at": 0, "text": "Plan ready. All roads open."}]}
    planned = engine.summary(initial, target, vans, window, g)
    for ev in sorted(case.get("events", []), key=lambda e: e["at_minute"]):           # real time: one event after another
        run = engine.replan({**run, "t": ev["at_minute"]}, [edge_index[e] for e in ev["edge_ids"]], g)
    final = engine.summary(initial, target, run["vans"], window, g)
    return {"case_id": case.get("id"), "method": method, "solution": to_solution(case, g, run),
            "planned": planned, "final": final, "log": run["log"], "ms": round((time.perf_counter() - t0) * 1000, 1),
            "_run": run, "_node_ids": [n.name for n in city.nodes]}


def to_solution(case: dict, g: Graph, run: dict) -> dict:
    """Our vans -> {"routes": [{"truck_id", "stops": [{"station_id", "pickup"|"drop", "edge_ids"}]}]}."""
    ids = [s["id"] for s in case["stations"]]
    routes = []
    for i, v in enumerate(run["vans"]):
        stops = []
        for k, job in enumerate(v["jobs"][:len(v["visits"])]):        # only stops the van can reach
            path = [g.roads[leg["edge"]].name for leg in v["legs"] if leg["job"] == k]
            stops.append({"station_id": ids[job["z"]], ("pickup" if job["q"] > 0 else "drop"): abs(job["q"]),
                          "edge_ids": path})
        if stops:
            routes.append({"truck_id": case["trucks"][i]["id"], "stops": stops})
    return {"routes": routes}


# ---------------------------------------------------------------- web app: the Benchmark tab
_INDEX: list | None = None
_REFEREE = None


def case_index() -> list:
    """The cases of benchmarks_v2 (from its manifest) for the case picker."""
    global _INDEX
    if _INDEX is None:
        man = json.loads((BENCH_DIR / "manifest.json").read_text(encoding="utf-8"))
        _INDEX = [{k: c[k] for k in ("id", "difficulty", "period", "stations", "trucks", "closures")} for c in man["cases"]]
    return _INDEX


def load_case_by_id(case_id: str) -> dict:
    if case_id not in {c["id"] for c in case_index()}:
        raise ValueError("no such case in benchmarks_v2")
    return json.loads((BENCH_DIR / "cases" / f"{case_id}.json").read_text(encoding="utf-8-sig"))


def referee():
    """Their own referee (benchmarks_v2/benchmark.py), loaded once."""
    global _REFEREE
    if _REFEREE is None and (BENCH_DIR / "benchmark.py").exists():
        _REFEREE = _load_referee(BENCH_DIR / "benchmark.py")
    return _REFEREE


def solve_for_ui(case_id: str, method: str) -> dict:
    """Case + our plan with the vans' timeline (for the map) + the verdict of their referee."""
    case = load_case_by_id(case_id)
    res = solve_case(case, method)
    run, ids = res["_run"], res["_node_ids"]
    verdict = None
    ref = referee()
    if ref is not None:
        try:
            out = ref.evaluate(case, res["solution"])
            verdict = {"complete": out["complete"], "unmet_target": out["unmet_target"],
                       "makespan_minutes": out["makespan_minutes"], "distance_km": out["distance_km"]}
        except (ValueError, KeyError, TypeError) as exc:
            verdict = {"complete": False, "error": str(exc)}
    vans = [{"truck": case["trucks"][i]["id"], "legs": v["legs"], "jobs": v["jobs"], "visits": v["visits"]}
            for i, v in enumerate(run["vans"])]
    return {"case": case, "method": method, "node_ids": ids, "vans": vans, "initial": run["initial"],
            "target": run["target"], "final": res["final"], "planned": res["planned"], "log": res["log"],
            "referee": verdict, "ms": res["ms"]}


# ---------------------------------------------------------------- whole benchmark
def _load_referee(path):
    spec = importlib.util.spec_from_file_location("shared_referee", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _one(args):
    path, method, referee = args
    case = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    row = {"case_id": case["id"], "difficulty": case.get("difficulty", ""), "period": case["period"], "method": method}
    try:
        res = solve_case(case, method)
        f = res["final"]
        row.update(ours_complete=f["unresolved"] == 0, ours_makespan=f["time"], ours_km=round(f["km"], 3),
                   planned_makespan=res["planned"]["time"], ms=res["ms"])
        if referee:
            ref = _load_referee(referee).evaluate(case, res["solution"])
            row.update(status="ok", complete=ref["complete"], unmet_target=ref["unmet_target"],
                       makespan_minutes=round(ref["makespan_minutes"], 3), distance_km=round(ref["distance_km"], 3))
        else:
            row.update(status="ok")
    except Exception as exc:                       # a failed case is reported, never hidden
        row.update(status="error", error=f"{type(exc).__name__}: {exc}")
    return row


def run_suite(bench_dir: Path, methods, referee=None, out=ROOT / "results" / "shared_benchmark_v2.csv",
              workers=None, limit=None) -> list[dict]:
    paths = sorted((bench_dir / "cases").glob("*.json"))[:limit]
    jobs = [(str(p), m, referee and str(referee)) for p in paths for m in methods]
    with ProcessPoolExecutor(max_workers=workers or os.cpu_count()) as ex:
        rows = list(ex.map(_one, jobs, chunksize=4))
    out.parent.mkdir(parents=True, exist_ok=True)
    fields = ["case_id", "difficulty", "period", "method", "status", "complete", "unmet_target", "makespan_minutes",
              "distance_km", "ours_complete", "ours_makespan", "ours_km", "planned_makespan", "ms", "error"]
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    baseline = bench_dir / "results" / "baseline.csv"
    out.with_suffix(".md").write_text(summary_md(rows, baseline if baseline.exists() else None))
    return rows


def summary_md(rows, baseline=None) -> str:
    base = {}
    if baseline:
        with open(baseline, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["method"] == "greedy" and r["status"] == "ok":
                    base[r["case_id"]] = r
    groups = ["easy", "medium", "hard", "edge"]
    out = ["# Shared benchmark v2 — results (checked by the benchmark's own referee)", "",
           "Closures happen in real time; their referee checks the paths and the entry time on every edge.", "",
           "| Group | Planner | Cases | Errors | Complete | Distance, km | Makespan, min | Their greedy: km / min |",
           "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    methods = sorted({r["method"] for r in rows}, key=engine.PLANNERS.index)
    for gname in groups:
        for m in methods:
            rs = [r for r in rows if r["method"] == m and (r["difficulty"] == gname or (gname == "edge" and r["case_id"].startswith("edge_")))]
            if not rs:
                continue
            ok = [r for r in rs if r["status"] == "ok"]
            comp = [r for r in ok if r.get("complete", r.get("ours_complete"))]
            km = statistics.mean(r.get("distance_km", r["ours_km"]) for r in comp) if comp else float("nan")
            mk = statistics.mean(r.get("makespan_minutes", r["ours_makespan"]) for r in comp) if comp else float("nan")
            b = [base[r["case_id"]] for r in comp if r["case_id"] in base]
            bt = (f"{statistics.mean(float(x['distance_km']) for x in b):.2f} / {statistics.mean(float(x['makespan_minutes']) for x in b):.1f}"
                  if b else "—")
            out.append(f"| {gname} | {engine.NAMES[m]} | {len(rs)} | {len(rs) - len(ok)} | {len(comp)}/{len(rs)} | {km:.2f} | {mk:.1f} | {bt} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m backend.shared_bench")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("solve")
    s.add_argument("case")
    s.add_argument("--method", default="ants", choices=engine.PLANNERS)
    s.add_argument("--output")
    r = sub.add_parser("run")
    r.add_argument("bench_dir", nargs="?", default=str(BENCH_DIR))
    r.add_argument("--methods", default="greedy,balanced,anneal,tabu,genetic,ants")
    r.add_argument("--referee", help="their benchmark.py (default: the one inside bench_dir)")
    r.add_argument("--no-referee", action="store_true")
    r.add_argument("--out", default=str(ROOT / "results" / "shared_benchmark_v2.csv"))
    r.add_argument("--limit", type=int)
    r.add_argument("--workers", type=int)
    a = ap.parse_args(argv)
    if a.cmd == "solve":
        res = solve_case(json.loads(Path(a.case).read_text(encoding="utf-8-sig")), a.method)
        text = json.dumps(res["solution"], ensure_ascii=False, indent=2)
        Path(a.output).write_text(text + "\n") if a.output else print(text)
        f = res["final"]
        print(f"{res['case_id']}: {a.method}, makespan {f['time']:.2f} min, {f['km']:.2f} km, unresolved {f['unresolved']}")
    else:
        bench = Path(a.bench_dir)
        referee = None if a.no_referee else (a.referee or (bench / "benchmark.py" if (bench / "benchmark.py").exists() else None))
        rows = run_suite(bench, a.methods.split(","), referee, out=Path(a.out), workers=a.workers, limit=a.limit)
        base = bench / "results" / "baseline.csv"
        print(summary_md(rows, base if base.exists() else None))


if __name__ == "__main__":
    main()
