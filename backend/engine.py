"""What the API does: build a plan with any planner and re-plan when a road closes or opens.

Planners
    greedy   greedy dispatcher (exactly the frontend's)
    balanced greedy that also watches the makespan (planners.balanced_greedy)
    anneal   greedy + simulated annealing over transfers (exactly the frontend's)
    tabu     tabu search over visit sequences          (planners.tabu)
    genetic  genetic algorithm, order crossover        (planners.genetic)
    ants     ant colony optimisation                   (planners.ants)

Re-planning (a road closes or opens at minute t while the vans drive)
    What is done stays done; a van already on a road finishes that road.  Three candidates:
      1. same stops, new A* paths around the closure (the frontend's original behaviour);
      2. the remaining work (stock left + scooters on board) re-dispatched greedily among all vans;
      3. the chosen metaheuristic started from 2 (annealing on visit sequences for "anneal").
    The best one wins: fewest scooters left unresolved, then no van stuck, then not late, then km.
"""
from __future__ import annotations

import time
from functools import lru_cache

from . import core, planners
from .city import LEVELS, PERIODS
from .graph import GRAPH, Graph

PLANNERS = ("greedy", "balanced", "anneal", "tabu", "genetic", "ants")
NAMES = {"greedy": "Greedy", "balanced": "Greedy (balanced)", "anneal": "Greedy + annealing", "tabu": "Tabu search",
         "genetic": "Genetic algorithm", "ants": "Ant colony (ACO)"}
REPLAN_SEARCH = {"anneal": "anneal", "tabu": "tabu", "genetic": "genetic", "ants": "ants"}


def transfers_to_routes(plan) -> list:
    return [[z for x in trips for z in (x["a"], x["b"])] for trips in plan]


def vans_from_stops(g: Graph, period: int, homes, stops, closed=()) -> list:
    return [core.schedule(g, {"home": homes[i], "stuck": False, "legs": [], "visits": [],
                              "jobs": [{"z": z, "q": q} for z, q, _ in st if q != 0]}, period, closed, 0)
            for i, st in enumerate(stops)]


def better(a, b, initial, target, window, g: Graph = GRAPH):
    """The better of two fleets: fewer scooters unresolved, then not late, then fewer km, then makespan."""
    def key(vans):
        sm = summary(initial, target, vans, window, g)
        return (sm["unresolved"], sm["late"] if sm["late"] is not None else float("inf"), round(sm["km"], 9),
                sm["time"] if sm["time"] is not None else float("inf"))
    return a if key(a) <= key(b) else b


def summary(initial, target, vans, window, g: Graph = GRAPH) -> dict:
    tm = core.tmax(vans)
    return {"km": core.total_km(g, vans), "time": tm, "left": core.state_at(initial, target, vans, window)["left"],
            "unresolved": core.state_at(initial, target, vans, core.horizon(vans))["left"],
            "late": None if tm is None else max(0, tm - window)}


def plan(g: Graph, method: str, period: int, window, d, starts, initial, target, cap: int = 10) -> list:
    """Vans for one planner.  greedy and anneal are the frontend's own; the metaheuristics start from the
    better of the two greedy plans and never return anything worse than it."""
    count = len(starts)
    base = core.greedy(g, count, period, window, d, starts=starts, cap=cap)
    greedy_fleet = core.fleet(g, base, period, homes=starts)
    if method == "greedy":
        return greedy_fleet
    if method == "anneal":
        return core.fleet(g, core.improve(g, period, window, base), period, homes=starts)
    bal = planners.balanced_greedy(g, count, period, d, starts, cap)
    bal_fleet = core.fleet(g, bal, period, homes=starts)
    if method == "balanced":
        return bal_fleet
    if better(bal_fleet, greedy_fleet, initial, target, window, g) is bal_fleet:
        start, start_fleet = bal, bal_fleet
    else:
        start, start_fleet = base, greedy_fleet
    P = planners.Problem(g, period, d, [planners.Van(s) for s in starts], window, cap=cap)
    res = planners.solve(P, method, transfers_to_routes(start))
    return better(vans_from_stops(g, period, starts, res.stops), start_fleet, initial, target, window, g)


@lru_cache(maxsize=256)
def _solve_all(level: int, period: int, count: int) -> dict:
    """Every planner on one scenario (cached: the inputs fully determine the result)."""
    g = GRAPH
    lv, initial, d, target = core.scenario(level, period)
    starts = list(g.city.homes[:count])
    out = {}
    for m in PLANNERS:
        t0 = time.perf_counter()
        out[m] = (plan(g, m, period, lv.window, d, starts, initial, target), time.perf_counter() - t0)
    P = planners.Problem(g, period, d, [planners.Van(h) for h in starts], lv.window)
    return {"fleets": out, "bound": planners.transport_bound(P), "initial": initial, "target": target,
            "window": lv.window}


def create_run(level: int, period: int, count: int, method: str = "greedy") -> dict:
    if method not in PLANNERS:
        raise ValueError(f"unknown planner: {method}")
    if not (0 <= level < len(LEVELS) and 0 <= period < len(PERIODS) and 2 <= count <= 5):
        raise ValueError("scenario: level 0-2, period 0-3, vans 2-5")
    run = core.create_run(level, period, count, "greedy")        # exact frontend shape and defaults
    S = _solve_all(level, period, count)
    bench = []
    for m in PLANNERS:
        vans, sec = S["fleets"][m]
        sm = summary(S["initial"], S["target"], vans, S["window"])
        bench.append({"method": m, "km": sm["km"], "time": sm["time"], "left": sm["left"], "ms": round(sec * 1000, 1)})
    run.update({"method": method, "vans": S["fleets"][method][0], "bench": bench, "bound": S["bound"],
                "window": S["window"]})
    return run


# ---------------------------------------------------------------- extra: fleet sizing
def fleet_advice(level: int, period: int) -> dict:
    """How many vans to send out (the brief allows 2-5): every planner is run with 2, 3, 4 and 5 vans,
    the best plan of each fleet size is kept (on time first, then fewer km, then earlier finish), and
    the smallest fleet that finishes before the next slot starts is recommended.  If no fleet makes it,
    the fastest one is recommended together with how many minutes earlier the vans should start."""
    if not (0 <= level < len(LEVELS) and 0 <= period < len(PERIODS)):
        raise ValueError("scenario: level 0-2, period 0-3")
    window = LEVELS[level].window
    rows = []
    for count in range(2, 6):
        S = _solve_all(level, period, count)
        best = None
        for m in PLANNERS:
            vans = S["fleets"][m][0]
            sm = summary(S["initial"], S["target"], vans, window)
            key = (sm["unresolved"], sm["late"] if sm["late"] is not None else float("inf"), round(sm["km"], 9),
                   sm["time"] if sm["time"] is not None else float("inf"))
            if best is None or key < best[0]:
                best = (key, m, sm, sum(core.finish(v) for v in vans))
        _, m, sm, van_minutes = best
        rows.append({"count": count, "method": m, "km": sm["km"], "time": sm["time"], "late": sm["late"],
                     "on_time": sm["late"] == 0 and sm["unresolved"] == 0, "van_minutes": van_minutes})
    on_time = [r for r in rows if r["on_time"]]
    if on_time:
        rec = on_time[0]
        advice = {"count": rec["count"], "on_time": True, "start_earlier": 0}
    else:
        rec = min(rows, key=lambda r: (r["time"], r["km"]))
        advice = {"count": rec["count"], "on_time": False, "start_earlier": rec["late"]}
    return {"level": level, "period": period, "window": window, "deadline": PERIODS[period].end,
            "rows": rows, "recommended": advice}


# ---------------------------------------------------------------- re-planning
def _remaining(run: dict, closed, g: Graph):
    """The problem left at minute t: stock still out of balance, cargo on board, where vans can start."""
    t = run["t"]
    st = core.state_at(run["initial"], run["target"], run["vans"], t)
    d = [st["stock"][z] - run["target"][z] for z in range(len(run["target"]))]
    vans, kept = [], []
    for i, v in enumerate(run["vans"]):
        visits = [s for s in v["visits"] if s["at"] <= t]
        legs = [leg for leg in v["legs"] if leg["start"] < t]
        last = legs[-1] if legs else None
        start = last["b"] if last else v["home"]
        end0 = max(0, last["end"] if last else 0, visits[-1]["at"] if visits else 0)
        vans.append(planners.Van(start=start, t0=max(t, last["end"] if last else 0), load=st["cargo"][i], end0=end0))
        kept.append(visits)
    window = run.get("window") or LEVELS[run["c"]["level"]].window
    P = planners.Problem(g, run["c"]["period"], d, vans, window, tuple(closed), cap=g.city.cap)
    return P, kept


def _run_vans(run, kept, res, closed, g):
    out = []
    for i, v in enumerate(run["vans"]):
        jobs = [{"z": s["z"], "q": s["q"]} for s in kept[i]] + [{"z": z, "q": q} for z, q, _ in res.stops[i] if q != 0]
        out.append(core.schedule(g, {**v, "jobs": jobs}, run["c"]["period"], closed, run["t"]))
    return out


def _key(run, vans, window, g: Graph = GRAPH):
    sm = summary(run["initial"], run["target"], vans, window, g)
    stuck = any(v["stuck"] for v in vans)
    return (sm["unresolved"], stuck, sm["late"] or 0, round(sm["km"], 9), sm["time"] or 0)


def replan(run: dict, edge, g: Graph = GRAPH) -> dict:
    """`edge`: one road to close or reopen (web app), or a list of roads closed by one event (benchmarks)."""
    t0 = time.perf_counter()
    many = isinstance(edge, (list, tuple))
    base = core.close_roads(run, list(edge), g) if many else core.toggle_road(run, edge, g)   # 1. same stops, new paths
    closed = base["closed"]
    window = run.get("window") or LEVELS[run["c"]["level"]].window
    P, kept = _remaining(run, closed, g)
    cands = [("paths", base["vans"])]
    if P.d and any(x != 0 for x in P.d) or any(v.load for v in P.vans):
        greedy = planners.repair(P, planners.decode(P, planners.greedy_routes(P)))
        greedy = planners.clean(P, greedy)
        cands.append(("greedy", _run_vans(run, kept, greedy, closed, g)))          # 2. re-dispatch
        search = REPLAN_SEARCH.get(run["method"])
        if search:
            res = planners.solve(P, search, [[z for z, _, _ in st] for st in greedy.stops])
            cands.append((search, _run_vans(run, kept, res, closed, g)))          # 3. metaheuristic
    name, vans = min(cands, key=lambda c: _key(run, c[1], window, g))
    if _key(run, vans, window, g) == _key(run, base["vans"], window, g):
        name, vans = "paths", base["vans"]                          # prefer the minimal change on ties
    road = ", ".join(g.roads[e].name for e in edge) if many else g.roads[edge].name
    opening = not many and edge in run["closed"]
    text = f"{road}: {'reopened' if opening else 'closed'}. Tmax: {core.label(run['vans'])} → {core.label(vans)}."
    if name != "paths":
        text += " Remaining tasks reassigned between vans."
    left = summary(run["initial"], run["target"], vans, window, g)["unresolved"]
    if left:
        text += f" While the road is closed, {left} pcs cannot be delivered."
    sec = time.perf_counter() - t0
    return {**base, "vans": vans, "oldEdges": core.old_edges(run["vans"], vans, run["t"]),
            "log": [*run["log"], {"at": run["t"], "text": text}],
            "replan": {"chosen": name, "ms": round(sec * 1000, 1),
                       "candidates": {n: _key(run, v, window, g)[2:4] for n, v in cands}}}
