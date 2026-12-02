"""Exact port of the frontend model (src/model.ts): greedy dispatcher, annealing over transfers,
the van timeline, the scooter state over time and the original road-closure behaviour.

Data shapes are the ones the frontend renders, so the API can return them unchanged:

    van  = {"home", "jobs": [{"z", "q"}], "visits": [{"z", "q", "at"}],
            "legs": [{"edge", "a", "b", "start", "end", "job"}], "stuck"}
    q > 0 = pick up q scooters at zone z, q < 0 = drop off -q scooters.

tests/test_parity.py runs src/model.ts and this module on every scenario and requires identical
results; the new algorithms live in planners.py / engine.py.
"""
from __future__ import annotations

import math

from .city import CAP, LEVELS, PERIODS, SEED, STEPS, initial_stock
from .graph import GRAPH, Graph


# ---------------------------------------------------------------- planning (transfers)
def greedy(g: Graph, count: int, period: int, window: int, imbalance, starts=None, free=None, cap: int = CAP):
    """Repeatedly take the transfer (van, from surplus zone a, to deficit zone b) that is not late,
    then has the fewest km per delivered scooter, then finishes earliest."""
    m = g.table(period)
    d = list(imbalance)
    plan = [[] for _ in range(count)]
    pos = list(starts) if starts is not None else list(g.city.homes[:count])
    free = list(free) if free is not None else [0] * count
    while any(n > 0 for n in d):
        best = None
        for v in range(count):
            for a in range(len(d)):
                for b in range(len(d)):
                    if d[a] <= 0 or d[b] >= 0:
                        continue
                    x, y = m[pos[v]][a], m[a][b]
                    if x is None or y is None:
                        continue
                    q = min(cap, d[a], -d[b])
                    fin = free[v] + x["min"] + y["min"]
                    late = max(0, fin - window)
                    score = (x["km"] + y["km"]) / q
                    if (best is None or late < best["late"] or (late == best["late"] and
                            (score < best["score"] or (score == best["score"] and fin < best["finish"])))):
                        best = {"v": v, "a": a, "b": b, "q": q, "late": late, "score": score, "finish": fin}
        if best is None:
            break
        v, a, b, q = best["v"], best["a"], best["b"], best["q"]
        plan[v].append({"a": a, "b": b, "q": q})
        pos[v] = b
        free[v] = best["finish"]
        d[a] -= q
        d[b] += q
    return plan


class LCG:
    """The frontend's random generator: seed = imul(seed, 1664525) + 1013904223 (mod 2^32)."""

    def __init__(self, seed: int = SEED):
        self.seed = seed

    def random(self) -> float:
        self.seed = (self.seed * 1664525 + 1013904223) & 0xFFFFFFFF
        return self.seed / 4294967296

    def pick(self, n: int) -> int:
        return math.floor(self.random() * n)


def improve(g: Graph, period: int, window: int, initial, steps: int = STEPS, seed: int = SEED):
    """Simulated annealing over the order and the van of each transfer (same as the frontend)."""
    m = g.table(period)
    homes = g.city.homes

    def cost(plan):
        km = 0.0
        longest = 0
        for v, jobs in enumerate(plan):
            pos, t = homes[v], 0
            for j in jobs:
                x, y = m[pos][j["a"]], m[j["a"]][j["b"]]
                km += x["km"] + y["km"]
                t += x["min"] + y["min"]
                pos = j["b"]
            longest = max(longest, t)
        return km + 1000 * max(0, longest - window)

    rng = LCG(seed)
    cur = initial
    value = cost(cur)
    best, best_value = cur, value
    for i in range(steps):
        nxt = [list(lst) for lst in cur]
        nonempty = [j for j, lst in enumerate(nxt) if lst]
        if not nonempty:
            break
        frm = nonempty[rng.pick(len(nonempty))]
        to = rng.pick(len(nxt))
        job = nxt[frm].pop(rng.pick(len(nxt[frm])))
        nxt[to].insert(rng.pick(len(nxt[to]) + 1), job)
        candidate = cost(nxt)
        temp = 4 * math.pow(.01, i / steps)
        if candidate <= value or rng.random() < math.exp((value - candidate) / temp):
            cur, value = nxt, candidate
            if value < best_value:
                best, best_value = cur, value
    return best


# ---------------------------------------------------------------- execution (timeline)
def schedule(g: Graph, van: dict, period: int, closed, now: float) -> dict:
    """Keep what happened before `now` (a van already on a road finishes it), then drive the
    remaining stops by A* in the current traffic, avoiding closed roads."""
    visits = [s for s in van["visits"] if s["at"] <= now]
    legs = [leg for leg in van["legs"] if leg["start"] < now]
    last = legs[-1] if legs else None
    pos = last["b"] if last else van["home"]
    t = max(now, last["end"] if last else 0)
    for j in range(len(visits), len(van["jobs"])):
        stop = van["jobs"][j]
        path = g.astar(pos, stop["z"], period, closed)
        if path is None:
            return {**van, "visits": visits, "legs": legs, "stuck": True}
        for edge in path:
            to = g.other_end(edge, pos)
            end = t + g.minutes(edge, period)
            legs.append({"edge": edge, "a": pos, "b": to, "start": t, "end": end, "job": j})
            pos, t = to, end
        visits.append({**stop, "at": t})
    return {**van, "visits": visits, "legs": legs, "stuck": False}


def fleet(g: Graph, plan, period: int, homes=None) -> list[dict]:
    homes = homes if homes is not None else g.city.homes
    return [schedule(g, {"home": homes[i], "stuck": False, "legs": [], "visits": [],
                         "jobs": [s for x in trips for s in ({"z": x["a"], "q": x["q"]}, {"z": x["b"], "q": -x["q"]})]},
                     period, (), 0) for i, trips in enumerate(plan)]


def van_km(g: Graph, v: dict) -> float:
    km = 0.0
    for leg in v["legs"]:
        km += g.roads[leg["edge"]].km
    return km


def total_km(g: Graph, vans) -> float:
    km = 0.0
    for v in vans:
        km += van_km(g, v)
    return km


def finish(v: dict) -> float:
    return max(0, v["legs"][-1]["end"] if v["legs"] else 0, v["visits"][-1]["at"] if v["visits"] else 0)


def horizon(vans) -> float:
    return max([0] + [finish(v) for v in vans])


def tmax(vans):
    return None if any(v["stuck"] for v in vans) else horizon(vans)


def state_at(initial, target, vans, t: float) -> dict:
    stock = list(initial)
    cargo = []
    for v in vans:
        load = 0
        for s in v["visits"]:
            if s["at"] <= t:
                stock[s["z"]] -= s["q"]
                load += s["q"]
        cargo.append(load)
    left = sum(max(0, target[i] - s) for i, s in enumerate(stock))
    return {"stock": stock, "cargo": cargo, "left": left}


# ---------------------------------------------------------------- the frontend's run
def scenario(level: int, period: int):
    lv = LEVELS[level]
    initial = initial_stock(lv.total)
    d = [n * lv.scale for n in PERIODS[period].d]
    target = [n - d[i] for i, n in enumerate(initial)]
    return lv, initial, d, target


def create_run(level: int, period: int, count: int, method: str = "greedy", g: Graph = GRAPH) -> dict:
    lv, initial, d, target = scenario(level, period)
    baseline = greedy(g, count, period, lv.window, d)
    fleets = {"greedy": fleet(g, baseline, period), "anneal": fleet(g, improve(g, period, lv.window, baseline), period)}
    bench = [{"method": k, "km": total_km(g, fleets[k]), "time": tmax(fleets[k]),
              "left": state_at(initial, target, fleets[k], lv.window)["left"]} for k in ("greedy", "anneal")]
    return {"c": {"level": level, "period": period, "count": count}, "method": method, "initial": initial,
            "target": target, "bench": bench, "vans": fleets[method], "t": 0, "closed": [], "oldEdges": [],
            "log": [{"at": 0, "text": "Plan ready. All roads open."}]}


def label(vans) -> str:
    t = tmax(vans)
    return "no path" if t is None else f"{fmt_num(t)} min"


def fmt_num(x) -> str:
    """Number as JavaScript prints it in a template string (5, 5.5, not 5.0)."""
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    if isinstance(x, float):                          # imported benchmarks have fractional minutes
        return f"{x:.2f}".rstrip("0").rstrip(".")
    return str(x)


def old_edges(old_vans, new_vans, t) -> list[int]:
    out: list[int] = []
    for v, nv in zip(old_vans, new_vans):
        nxt = {leg["edge"] for leg in nv["legs"] if leg["end"] > t}
        for leg in v["legs"]:
            if leg["end"] > t and leg["edge"] not in nxt and leg["edge"] not in out:
                out.append(leg["edge"])
    return out


def close_roads(run: dict, edges, g: Graph = GRAPH) -> dict:
    """Several roads close at once (one event of a benchmark): same stops, new paths."""
    closed = [*run["closed"], *[e for e in edges if e not in run["closed"]]]
    vans = [schedule(g, v, run["c"]["period"], closed, run["t"]) for v in run["vans"]]
    names = ", ".join(g.roads[e].name for e in edges)
    text = f"{names}: closed. Tmax: {label(run['vans'])} → {label(vans)}."
    return {**run, "closed": closed, "vans": vans, "oldEdges": old_edges(run["vans"], vans, run["t"]),
            "log": [*run["log"], {"at": run["t"], "text": text}]}


def toggle_road(run: dict, edge: int, g: Graph = GRAPH) -> dict:
    """Original behaviour: same stops, new paths (no reassignment between vans)."""
    opening = edge in run["closed"]
    closed = [e for e in run["closed"] if e != edge] if opening else [*run["closed"], edge]
    vans = [schedule(g, v, run["c"]["period"], closed, run["t"]) for v in run["vans"]]
    text = f"{g.roads[edge].name}: {'reopened' if opening else 'closed'}. Tmax: {label(run['vans'])} → {label(vans)}."
    return {**run, "closed": closed, "vans": vans, "oldEdges": old_edges(run["vans"], vans, run["t"]),
            "log": [*run["log"], {"at": run["t"], "text": text}]}
