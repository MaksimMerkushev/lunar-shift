"""Lunar Bench: benchmark instances, our solver and a referee for any team's plan.

    python3 -m backend.bench generate            # write bench/instances/*.json
    python3 -m backend.bench table               # every planner on every instance -> results/
    python3 -m backend.bench solve  bench/instances/hard_s1_daytime.json --method ants --out plan.json
    python3 -m backend.bench evaluate bench/instances/hard_s1_daytime.json plan.json

Instance format (JSON, "lunar-bench/1"):
    city      nodes [{name, x, y}] (the first `zones` nodes are zones), roads [{a, b, km, min, main,
              name, oneway, time_min}], traffic; time_min = minutes in this period's traffic
    window    minutes the vans have before the next time slot starts; start_clock = minute of day
    capacity, vans [{start: node}], initial / target scooters per zone
    blocks    [{t, road}]: road `road` closes at minute `t` of the window (real-time event)

Plan format (what a team submits):  {"vans": [{"stops": [{"zone": z, "q": q}, ...]}, ...]}
    q > 0 = pick up q scooters, q < 0 = drop off -q.

The referee drives every van along fastest paths in the period's traffic; when a block event
happens, vans finish the road they are on and drive around the closed road (stops stay as
submitted).  It checks capacity, that no zone goes below zero, that every imbalance is resolved,
and reports total km and the makespan (time of the last van) - the brief's final metric.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import core, engine, planners, simulation
from .city import CAP, CITY, HOMES, LEVELS, NODES, PERIODS, ROADS, City, Node, Road
from .graph import Graph

FORMAT = "lunar-bench/1"
ROOT = Path(__file__).resolve().parents[1]
TIERS = {
    "easy": {"fleet": 150, "vans": 2, "window": 60, "demand": 0.5, "blocks": 0},
    "medium": {"fleet": 180, "vans": 3, "window": 60, "demand": 0.8, "blocks": 1},
    "hard": {"fleet": 200, "vans": 5, "window": 45, "demand": 1.2, "blocks": 2},
}
NIGHT_WINDOW = 120                    # before the morning: the bulk of the rebalancing happens overnight
PERIOD_OF = {"morning": 0, "daytime": 1, "evening": 2, "night": 3}     # traffic of the window before the slot
SLOT_START = {"morning": 7 * 60, "daytime": 10 * 60, "evening": 17 * 60, "night": 22 * 60}


def clock(m: float) -> str:
    m = int(round(m)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


# ---------------------------------------------------------------- instance <-> city
def city_json(period: int) -> dict:
    g = Graph(CITY)
    return {"zones": CITY.zones, "zone_types": list(CITY.zone_types),
            "nodes": [{"name": n.name, "x": n.x, "y": n.y} for n in NODES],
            "roads": [{"a": r.a, "b": r.b, "km": r.km, "min": r.min, "main": r.main, "name": r.name,
                       "oneway": r.oneway, "time_min": g.minutes(e, period)} for e, r in enumerate(ROADS)],
            "traffic": PERIODS[period].traffic,
            "traffic_rule": "time_min = round(min * (1 + traffic)) on main roads, round(min * (1 + traffic/4)) elsewhere"}


def load(inst: dict) -> tuple[City, Graph]:
    if inst.get("format") != FORMAT:
        raise ValueError(f"the instance format must be {FORMAT}")
    c = inst["city"]
    nodes = tuple(Node(n["name"], float(n["x"]), float(n["y"])) for n in c["nodes"])
    roads = tuple(Road(int(r["a"]), int(r["b"]), float(r["km"]), float(r["min"]), bool(r.get("main", False)),
                       str(r.get("name", f"road {i}")), bool(r.get("oneway", False))) for i, r in enumerate(c["roads"]))
    zones = int(c["zones"])
    if not (1 <= zones <= len(nodes) <= 500 and len(roads) <= 3000 and len(inst.get("blocks", [])) <= 50):
        raise ValueError("instance too large: up to 500 nodes, 3000 roads, 50 events")
    for r in roads:
        if not (0 <= r.a < len(nodes) and 0 <= r.b < len(nodes)):
            raise ValueError("a road refers to a node that does not exist")
    starts = tuple(int(v["start"]) for v in inst["vans"])
    if not (2 <= len(starts) <= 5) or any(not 0 <= s < len(nodes) for s in starts):
        raise ValueError("2-5 vans standing on graph nodes are required")
    if len(inst["initial"]) != zones or len(inst["target"]) != zones:
        raise ValueError("initial and target must be given for every zone")
    if any(not isinstance(x, int) or x < 0 for x in [*inst["initial"], *inst["target"]]):
        raise ValueError("initial and target: non-negative integers")
    for ev in inst.get("blocks", []):
        if not 0 <= int(ev["road"]) < len(roads) or not 0 <= float(ev["t"]) <= 24 * 60:
            raise ValueError("blocks: road is a road index, t is a minute of the window")
    city = City(nodes=nodes, roads=roads, zones=zones, homes=starts, traffic=(float(c.get("traffic", 0)),),
                period_names=(inst.get("period", {}).get("name", ""),), cap=int(inst.get("capacity", CAP)),
                zone_types=tuple(c.get("zone_types", ["zone"] * zones)))
    g = Graph(city)
    if "time_min" in c["roads"][0]:                     # minutes given explicitly win over the rule
        g._min[0] = [int(r.get("time_min", g._min[0][i])) for i, r in enumerate(c["roads"])]
        vals = [g._min[0][e] / d for e, r in enumerate(roads) if (d := g.distance(r.a, r.b)) > 0]
        g.rate[0] = min(vals) if vals else 0.0
    return city, g


def _auto_blocks(inst: dict, n: int) -> list:
    """Close the busiest roads of the greedy plan while the vans are on the way."""
    if n == 0:
        return []
    city, g = load({**inst, "blocks": []})
    run = solve(inst | {"blocks": []}, "greedy")["_run"]
    out = []
    for k in range(n):
        t = 6 + 8 * k
        use: dict = {}
        for v in run["vans"]:
            for leg in v["legs"]:
                if leg["start"] >= t and leg["edge"] not in [b["road"] for b in out]:
                    use[leg["edge"]] = use.get(leg["edge"], 0) + 1
        if use:
            road = max(sorted(use), key=lambda e: use[e])
            out.append({"t": t, "road": road, "name": g.roads[road].name})
    return out


def make_instance(tier: str, seed: int, boundary: dict) -> dict:
    cfg = TIERS[tier]
    before = boundary["before"]
    period = PERIOD_OF[before]
    window = NIGHT_WINDOW if before == "morning" else cfg["window"]
    inst = {"format": FORMAT, "name": f"{tier}_s{seed}_{before}", "tier": tier, "seed": seed,
            "source": f"simulated working day: {cfg['fleet']} scooters, demand x{cfg['demand']}, rides 10-12 min",
            "period": {"name": PERIODS[period].name, "before_slot": before, "slot_start": clock(SLOT_START[before])},
            "start_clock": SLOT_START[before] - window, "window": window, "capacity": CAP,
            "city": city_json(period), "vans": [{"start": h} for h in HOMES[:cfg["vans"]]],
            "initial": boundary["stock"], "target": boundary["target"], "blocks": []}
    inst["blocks"] = _auto_blocks(inst, cfg["blocks"])
    return inst


def ui_instance(level: int, period: int) -> dict:
    """The 12 scenarios of the web app (what the demo shows) in the same format."""
    lv, initial, d, target = core.scenario(level, period)
    inst = {"format": FORMAT, "name": f"ui_level{level + 1}_{['morning', 'daytime', 'evening', 'night'][period]}",
            "tier": ["easy", "medium", "hard"][level], "source": f"web app scenario «{lv.name}», «{PERIODS[period].name}»",
            "period": {"name": PERIODS[period].name}, "start_clock": PERIODS[period].end - lv.window,
            "window": lv.window, "capacity": CAP, "city": city_json(period),
            "vans": [{"start": h} for h in HOMES[:lv.vans]], "initial": initial, "target": target, "blocks": []}
    if level == 0 and period == 0:
        inst["blocks"] = [{"t": 4, "road": 0, "name": ROADS[0].name}]        # the demo: 06:44, Moon Bridge
    else:
        inst["blocks"] = _auto_blocks(inst, level)
    return inst


def generate(out_dir: Path = ROOT / "bench" / "instances", seeds=(1, 2, 3)) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for tier, cfg in TIERS.items():
        for seed in seeds:
            for b in simulation.imbalances(cfg["fleet"], seed, demand=cfg["demand"]):
                inst = make_instance(tier, seed, b)
                p = out_dir / f"{inst['name']}.json"
                p.write_text(json.dumps(inst, ensure_ascii=False, indent=1))
                paths.append(p)
    for level in range(len(LEVELS)):
        for period in range(len(PERIODS)):
            inst = ui_instance(level, period)
            p = out_dir / f"{inst['name']}.json"
            p.write_text(json.dumps(inst, ensure_ascii=False, indent=1))
            paths.append(p)
    return paths


# ---------------------------------------------------------------- our solver
def _base_run(inst, vans, method):
    return {"c": {"level": 0, "period": 0, "count": len(vans)}, "method": method, "initial": list(inst["initial"]),
            "target": list(inst["target"]), "vans": vans, "t": 0, "closed": [], "oldEdges": [],
            "log": [{"at": 0, "text": "Plan ready. All roads open."}], "window": inst["window"]}


def solve(inst: dict, method: str = "ants") -> dict:
    if method not in engine.PLANNERS:
        raise ValueError(f"unknown planner: {method}")
    city, g = load(inst)
    starts = list(city.homes)
    d = [a - b for a, b in zip(inst["initial"], inst["target"])]
    window = inst["window"]
    vans = engine.plan(g, method, 0, window, d, starts, inst["initial"], inst["target"], city.cap)
    run = _base_run(inst, vans, method)
    planned = engine.summary(run["initial"], run["target"], vans, window, g)
    allocation = route_sheets(inst, g, run)
    for ev in sorted(inst.get("blocks", []), key=lambda e: e["t"]):
        run = engine.replan({**run, "t": ev["t"]}, int(ev["road"]), g)
    final = engine.summary(run["initial"], run["target"], run["vans"], window, g)
    return {"instance": inst.get("name"), "method": method, "planned": _metrics(planned, inst),
            "metrics": _metrics(final, inst), "allocation_plan": allocation["allocation"],
            "route_sheets": route_sheets(inst, g, run)["vans"], "events": run["log"],
            "plan": {"vans": [{"stops": [{"zone": j["z"], "q": j["q"]} for j in v["jobs"]]} for v in vans]},
            "_run": run}


def _metrics(sm: dict, inst: dict) -> dict:
    return {"total_km": round(sm["km"], 3), "makespan_min": sm["time"], "unresolved": sm["unresolved"],
            "left_at_deadline": sm["left"], "on_time": sm["time"] is not None and sm["time"] <= inst["window"]}


def route_sheets(inst: dict, g: Graph, run: dict) -> dict:
    """Allocation plan (which van serves which zones) and a route sheet per van with travel times."""
    start = inst.get("start_clock", 0)
    zones = [n.name for n in g.nodes]
    vans, allocation = [], []
    for i, v in enumerate(run["vans"]):
        cargo = 0
        stops = []
        for k, j in enumerate(v["jobs"]):
            visit = v["visits"][k] if k < len(v["visits"]) else None
            cargo += j["q"] if visit else 0
            legs = [leg for leg in v["legs"] if leg["job"] == k]
            stops.append({"n": k + 1, "zone": zones[j["z"]], "action": "pickup" if j["q"] > 0 else "dropoff",
                          "count": abs(j["q"]), "arrival_min": visit["at"] if visit else None,
                          "arrival": clock(start + visit["at"]) if visit else None, "cargo_after": cargo if visit else None,
                          "path": [{"road": g.roads[leg["edge"]].name, "from": zones[leg["a"]], "to": zones[leg["b"]],
                                    "depart": clock(start + leg["start"]), "arrive": clock(start + leg["end"]),
                                    "minutes": leg["end"] - leg["start"], "km": g.roads[leg["edge"]].km} for leg in legs]})
        vans.append({"van": f"V{i + 1}", "start": zones[v["home"]], "km": round(core.van_km(g, v), 3),
                     "finish_min": core.finish(v), "finish": clock(start + core.finish(v)), "no_path": v["stuck"], "stops": stops})
        allocation.append({"van": f"V{i + 1}", "zones": [f"{s['zone']} {'+' if s['action'] == 'pickup' else '−'}{s['count']}"
                                                          for s in stops]})
    return {"vans": vans, "allocation": allocation}


# ---------------------------------------------------------------- referee
def evaluate(inst: dict, plan: dict) -> dict:
    """Score a team's plan with the same rules for everybody."""
    city, g = load(inst)
    starts = list(city.homes)
    violations = []
    if "vans" not in plan and isinstance(plan.get("plan"), dict):      # accept the output of `solve` as is
        plan = plan["plan"]
    raw = plan.get("vans", [])
    if len(raw) != len(starts):
        violations.append(f"the plan has {len(raw)} vans, the instance has {len(starts)}")
    vans = []
    for i, s in enumerate(starts):
        jobs = []
        cargo = 0
        for st in (raw[i]["stops"] if i < len(raw) else []):
            z, q = int(st["zone"]), int(st["q"])
            if not 0 <= z < city.zones:
                violations.append(f"V{i + 1}: zone {z} does not exist")
                continue
            cargo += q
            if not 0 <= cargo <= city.cap:
                violations.append(f"V{i + 1}: load {cargo} outside 0..{city.cap} after zone {g.nodes[z].name}")
            jobs.append({"z": z, "q": q})
        vans.append(core.schedule(g, {"home": s, "stuck": False, "legs": [], "visits": [], "jobs": jobs}, 0, (), 0))
    closed = []
    for ev in sorted(inst.get("blocks", []), key=lambda e: e["t"]):
        closed.append(int(ev["road"]))
        vans = [core.schedule(g, v, 0, closed, ev["t"]) for v in vans]
    h = core.horizon(vans)
    for t in range(0, int(h) + 1):
        st = core.state_at(inst["initial"], inst["target"], vans, t)
        bad = [g.nodes[z].name for z, n in enumerate(st["stock"]) if n < 0]
        if bad:
            violations.append(f"minute {t}: fewer than zero scooters in {', '.join(bad)}")
            break
    end = core.state_at(inst["initial"], inst["target"], vans, h)
    if any(v["stuck"] for v in vans):
        violations.append("after a closure a van has no path to its next zone")
    tm = core.tmax(vans)
    return {"valid": not violations and end["left"] == 0, "violations": violations,
            "total_km": round(core.total_km(g, vans), 3), "makespan_min": tm, "unresolved": end["left"],
            "on_time": tm is not None and tm <= inst["window"]}


# ---------------------------------------------------------------- results table
def table(inst_dir: Path = ROOT / "bench" / "instances", out_dir: Path = ROOT / "results") -> list[dict]:
    rows = []
    for p in sorted(inst_dir.glob("*.json")):
        inst = json.loads(p.read_text())
        for m in engine.PLANNERS:
            r = solve(inst, m)
            ref = evaluate(inst, r["plan"])
            rows.append({"instance": inst["name"], "tier": inst["tier"], "method": m, "window": inst["window"],
                         "blocks": len(inst.get("blocks", [])), **{f"plan_{k}": v for k, v in r["planned"].items()},
                         **{f"final_{k}": v for k, v in r["metrics"].items()}, "referee_valid": ref["valid"]})
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "benchmark.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    (out_dir / "benchmark.md").write_text(markdown(rows))
    return rows


def markdown(rows: list[dict]) -> str:
    out = ["# Lunar Bench — results", "",
           "Averages over the instances of each tier. Distance and makespan are after the real-time road closures.", "",
           "| Tier | Planner | Instances | Distance, km | Makespan, min | On time | All resolved |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for tier in ("easy", "medium", "hard"):
        for m in engine.PLANNERS:
            rs = [r for r in rows if r["tier"] == tier and r["method"] == m and not r["instance"].startswith("ui_")]
            if not rs:
                continue
            km = sum(r["final_total_km"] for r in rs) / len(rs)
            mk = [r["final_makespan_min"] for r in rs if r["final_makespan_min"] is not None]
            ok = sum(r["final_on_time"] for r in rs)
            res = sum(r["final_unresolved"] == 0 for r in rs)
            out.append(f"| {tier} | {engine.NAMES[m]} | {len(rs)} | {km:.2f} | {sum(mk) / max(1, len(mk)):.1f} | "
                       f"{ok}/{len(rs)} | {res}/{len(rs)} |")
    out += ["", "## Scenarios of the web app", "",
            "| Instance | Planner | Distance, km | Makespan, min | Window, min | Closures |", "| --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        if r["instance"].startswith("ui_"):
            out.append(f"| {r['instance']} | {engine.NAMES[r['method']]} | {r['final_total_km']:.2f} | "
                       f"{r['final_makespan_min']} | {r['window']} | {r['blocks']} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m backend.bench")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate")
    sub.add_parser("table")
    s = sub.add_parser("solve")
    s.add_argument("instance")
    s.add_argument("--method", default="ants", choices=engine.PLANNERS)
    s.add_argument("--out")
    e = sub.add_parser("evaluate")
    e.add_argument("instance")
    e.add_argument("plan")
    a = ap.parse_args(argv)
    if a.cmd == "generate":
        print("\n".join(str(p.relative_to(ROOT)) for p in generate()))
    elif a.cmd == "table":
        rows = table()
        print(markdown(rows))
    elif a.cmd == "solve":
        res = solve(json.loads(Path(a.instance).read_text()), a.method)
        res.pop("_run")
        text = json.dumps(res, ensure_ascii=False, indent=1)
        Path(a.out).write_text(text) if a.out else print(text)
    elif a.cmd == "evaluate":
        res = evaluate(json.loads(Path(a.instance).read_text()), json.loads(Path(a.plan).read_text()))
        print(json.dumps(res, ensure_ascii=False, indent=1))
        sys.exit(0 if res["valid"] else 1)


if __name__ == "__main__":
    main()
