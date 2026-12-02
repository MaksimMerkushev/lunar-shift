"""Simulation of a working day of the scooter service (brief, slides 21-22, 25).

* Only working days (no weekend demand profile).
* Demand by time slot follows the brief:
    morning  07-10  homes -> transport hubs, universities, offices
    daytime  10-17  -> business, shopping, parks
    evening  17-22  hubs/offices -> homes, leisure, shopping
    night    22-07  low demand in all directions
* A ride lasts 10-12 minutes (the brief's average rental); a client who finds no scooter in the zone
  is a lost ride.  Destinations follow a gravity model: attraction of the zone x exp(-km / 1.5).
* Charging is automatic (simplification 2): batteries are not tracked.

At the end of each slot the stock per zone is compared with the target for the next slot (scooters
proportional to the expected departures), which gives the imbalance the vans must fix.
"""
from __future__ import annotations

import math
import random

from .city import CITY, City
from .graph import GRAPH, Graph

SLOTS = (("morning", 7 * 60, 10 * 60), ("daytime", 10 * 60, 17 * 60), ("evening", 17 * 60, 22 * 60),
         ("night", 22 * 60, 31 * 60))
RIDE_MIN = (10, 12)

# departures per zone type and slot (rides per hour for the 150-scooter fleet) and attraction
ORIGIN = {
    "morning": {"residential": 30, "transport": 6, "business": 4, "leisure": 3, "shopping": 3},
    "daytime": {"residential": 8, "transport": 10, "business": 10, "leisure": 8, "shopping": 9},
    "evening": {"residential": 6, "transport": 22, "business": 18, "leisure": 8, "shopping": 9},
    "night": {"residential": 1, "transport": 1.5, "business": 1, "leisure": 1.5, "shopping": 1},
}
ATTRACT = {
    "morning": {"residential": 0.3, "transport": 3.0, "business": 3.0, "leisure": 0.4, "shopping": 0.5},
    "daytime": {"residential": 0.6, "transport": 0.8, "business": 2.0, "leisure": 2.0, "shopping": 2.2},
    "evening": {"residential": 3.0, "transport": 0.6, "business": 0.5, "leisure": 2.0, "shopping": 1.5},
    "night": {"residential": 1.0, "transport": 1.0, "business": 1.0, "leisure": 1.0, "shopping": 1.0},
}


def zone_km(g: Graph) -> list:
    m = g.table(0)
    Z = g.city.zones
    return [[m[a][b]["km"] for b in range(Z)] for a in range(Z)]


def rates(city: City, slot: str, fleet: int, demand: float = 1.0) -> list:
    k = fleet / 150 * demand
    return [ORIGIN[slot][t] * k / 60 for t in city.zone_types]        # departures per minute


def targets(city: City, slot: str, fleet: int) -> list[int]:
    """Scooters each zone should have when `slot` starts: proportional to its expected departures,
    rounded so that the total is the whole fleet (largest remainder)."""
    lam = rates(city, slot, fleet)
    share = [x / sum(lam) * fleet for x in lam]
    out = [math.floor(x) for x in share]
    for i in sorted(range(len(share)), key=lambda i: share[i] - out[i], reverse=True)[: fleet - sum(out)]:
        out[i] += 1
    return out


def poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= L:
            return k
        k += 1


def run_slot(city: City, km, stock: list, slot: str, start: int, end: int, fleet: int, rng: random.Random,
             demand: float = 1.0) -> dict:
    """Minute by minute: departures (Poisson), rides of 10-12 min, arrivals.  Mutates `stock`."""
    Z = city.zones
    lam = rates(city, slot, fleet, demand)
    attract = [ATTRACT[slot][t] for t in city.zone_types]
    arrivals: dict = {}
    served = lost = 0
    for minute in range(start, end):
        for z, n in arrivals.pop(minute, {}).items():
            stock[z] += n
        for o in range(Z):
            want = poisson(rng, lam[o])
            got = min(want, stock[o])
            lost += want - got
            served += got
            stock[o] -= got
            for _ in range(got):
                w = [attract[d] * math.exp(-km[o][d] / 1.5) if d != o else attract[d] * 0.2 for d in range(Z)]
                x = rng.random() * sum(w)
                for d in range(Z):
                    x -= w[d]
                    if x <= 0:
                        break
                back = minute + rng.randint(*RIDE_MIN)
                arrivals.setdefault(back, {}).setdefault(d, 0)
                arrivals[back][d] += 1
    for _, batch in sorted(arrivals.items()):         # rides still going at the slot end finish
        for z, n in batch.items():
            stock[z] += n
    return {"served": served, "lost": lost}


def working_day(fleet: int = 150, seed: int = 1, city: City = CITY, g: Graph = GRAPH, rebalance=None,
                demand: float = 1.0) -> dict:
    """Simulate one working day starting from the night targets.  `rebalance(slot, stock, target)`
    may return the stock after the vans' work (for the with/without comparison)."""
    rng = random.Random(seed)
    km = zone_km(g)
    stock = targets(city, "morning", fleet)
    out = {"slots": [], "served": 0, "lost": 0}
    for i, (slot, start, end) in enumerate(SLOTS):
        target = targets(city, slot, fleet)
        if rebalance is not None and i > 0:
            stock = rebalance(slot, list(stock), target)
        r = run_slot(city, km, stock, slot, start, end, fleet, rng, demand)
        nxt = SLOTS[(i + 1) % len(SLOTS)][0]
        out["slots"].append({"slot": slot, "served": r["served"], "lost": r["lost"], "stock_end": list(stock),
                             "next": nxt, "target_next": targets(city, nxt, fleet)})
        out["served"] += r["served"]
        out["lost"] += r["lost"]
    out["service"] = out["served"] / max(1, out["served"] + out["lost"])
    return out


def imbalances(fleet: int, seed: int, city: City = CITY, g: Graph = GRAPH, demand: float = 1.0) -> list[dict]:
    """(slot that starts next, stock, target) at the four slot boundaries of a simulated day."""
    day = working_day(fleet, seed, city, g, demand=demand)
    return [{"before": s["next"], "stock": s["stock_end"], "target": s["target_next"]} for s in day["slots"]]


def compare_days(fleet: int = 180, vans: int = 3, seeds=range(1, 11), method: str = "ants", demand: float = 1.0) -> dict:
    """Service level of simulated working days without and with rebalancing before every slot.
    With rebalancing the vans' plan (from `method`) is executed until the slot starts: later pickups are
    skipped, scooters already on board are still dropped at their planned zones."""
    from . import core, engine, planners
    from .city import HOMES

    g = GRAPH
    period_of = {"daytime": 1, "evening": 2, "night": 3}
    window = {"daytime": 45, "evening": 45, "night": 45}
    stats = {"km": 0.0, "late_windows": 0, "windows": 0}

    def rebalance(slot, stock, target):
        p = period_of[slot]
        d = [s - t for s, t in zip(stock, target)]
        P = planners.Problem(g, p, d, [planners.Van(h) for h in HOMES[:vans]], window[slot])
        base = core.greedy(g, vans, p, window[slot], d)
        res = planners.solve(P, method, engine.transfers_to_routes(base)) if method != "greedy" else \
            planners.decode(P, engine.transfers_to_routes(base))
        stats["km"] += res.km
        stats["windows"] += 1
        stats["late_windows"] += res.late > 0
        out = list(stock)
        for st in res.stops:
            for z, q, at in st:
                if at <= window[slot]:
                    out[z] -= q
        lost_in_vans = sum(stock) - sum(out)       # scooters still in a late van arrive with its late drops
        if lost_in_vans:
            for st in res.stops:
                for z, q, at in st:
                    if at > window[slot] and q < 0:
                        take = min(-q, lost_in_vans)
                        out[z] += take
                        lost_in_vans -= take
        return out

    res = {"without": [], "with": []}
    for s in seeds:
        res["without"].append(working_day(fleet, s, demand=demand)["service"])
        res["with"].append(working_day(fleet, s, rebalance=rebalance, demand=demand)["service"])
    n = len(list(seeds))
    return {"fleet": fleet, "vans": vans, "method": method, "days": n,
            "service_without": sum(res["without"]) / n, "service_with": sum(res["with"]) / n,
            "van_km_per_day": stats["km"] / n, "late_windows": stats["late_windows"], "windows": stats["windows"]}


if __name__ == "__main__":
    for fleet, vans in ((150, 2), (180, 3), (200, 5)):
        r = compare_days(fleet, vans)
        print(f"{fleet} scooters, {vans} vans, {r['days']} working days: served "
              f"{r['service_without']:.1%} without rebalancing -> {r['service_with']:.1%} with rebalancing "
              f"({r['method']}), van distance {r['van_km_per_day']:.1f} km/day, "
              f"late windows {r['late_windows']}/{r['windows']}")
