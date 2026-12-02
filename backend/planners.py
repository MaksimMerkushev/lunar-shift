"""Rebalancing as a vehicle routing problem with pickups and deliveries (capacity 10).

A plan is a sequence of zone visits for every van.  Quantities are not part of the search: the
event-driven decoder lets all vans drive at the same time and, in order of arrival, a van

* drops   min(cargo, deficit still open) at a zone that lacks scooters,
* picks   min(free space, surplus, deficit not yet covered by any van's cargo) at a surplus zone,

so capacity is never exceeded, no zone goes below zero and nobody picks scooters that no zone
needs.  Objective (smaller is better), in this order:

    scooters left unresolved  >>  minutes late for the next slot  >>  total km  >>  makespan

Algorithms from the course: greedy dispatcher (core.greedy), simulated annealing (core.improve),
tabu search, a genetic algorithm with order crossover and ant colony optimisation.  Every result
goes through the same decoder; if a metaheuristic ever leaves scooters unresolved, a greedy repair
finishes the job, so "all imbalances resolved" holds whenever the roads allow it.
"""
from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field

from .graph import Graph

UNRESOLVED_W = 1e7
UNREACHABLE_W = 1e5
LATE_W = 1e3
TMAX_W = 1e-3
SEP = -1                     # van separator in the token sequence


@dataclass
class Van:
    start: int               # node where the van can start driving
    t0: float = 0            # minute when it can start driving
    load: int = 0            # scooters already on board
    end0: float = 0          # finish time if it gets no new stops


@dataclass
class Problem:
    g: Graph
    period: int
    d: list                  # stock - target per zone (positive = surplus)
    vans: list               # [Van]
    window: float
    closed: tuple = ()
    cap: int = 10
    seed: int = 7
    M: list = field(init=False)

    def __post_init__(self):
        self.M = self.g.table(self.period, self.closed)
        self.Z = len(self.d)
        self.V = len(self.vans)


@dataclass
class Result:
    routes: list             # zone sequence per van (as searched)
    stops: list              # per van [(zone, q, arrival)]
    km: float
    tmax: float
    unresolved: int
    unreachable: int
    late: float
    cost: float


# ---------------------------------------------------------------- decoder
def decode(P: Problem, routes) -> Result:
    s = [max(x, 0) for x in P.d]
    r = [max(-x, 0) for x in P.d]
    need = sum(r)
    cargo = sum(v.load for v in P.vans)
    pos = [v.start for v in P.vans]
    t = [v.t0 for v in P.vans]
    load = [v.load for v in P.vans]
    idx = [0] * P.V
    stops = [[] for _ in range(P.V)]
    km = 0.0
    unreachable = 0
    heap = []

    def push(v):
        nonlocal km, unreachable
        while idx[v] < len(routes[v]):
            z = routes[v][idx[v]]
            cell = P.M[pos[v]][z]
            if cell is None:
                unreachable += 1
                idx[v] += 1
                continue
            heapq.heappush(heap, (t[v] + cell["min"], v))
            return

    for v in range(P.V):
        push(v)
    while heap:
        at, v = heapq.heappop(heap)
        z = routes[v][idx[v]]
        km += P.M[pos[v]][z]["km"]
        pos[v], t[v] = z, at
        q = 0
        if r[z] > 0 and load[v] > 0:
            q = -min(load[v], r[z])
            r[z] += q
            need += q
            cargo += q
            load[v] += q
        elif s[z] > 0 and load[v] < P.cap:
            q = min(P.cap - load[v], s[z], need - cargo)
            if q > 0:
                s[z] -= q
                cargo += q
                load[v] += q
            else:
                q = 0
        stops[v].append((z, q, at))
        idx[v] += 1
        push(v)
    ends = [stops[v][-1][2] if stops[v] else P.vans[v].end0 for v in range(P.V)]
    tmax = max([0] + ends)
    unresolved = sum(r)
    late = max(0, tmax - P.window)
    cost = UNRESOLVED_W * unresolved + UNREACHABLE_W * unreachable + LATE_W * late + km + TMAX_W * tmax
    return Result([list(x) for x in routes], stops, km, tmax, unresolved, unreachable, late, cost)


def clean(P: Problem, res: Result) -> Result:
    """Drop visits that move nothing (or cannot be reached) as long as the plan does not get worse."""
    best = res
    changed = True
    while changed:
        changed = False
        for v in range(P.V):
            for k in range(len(best.stops[v]) - 1, -1, -1):
                if best.stops[v][k][1] != 0:
                    continue
                routes = [[z for z, _, _ in st] for st in best.stops]
                del routes[v][k]
                cand = decode(P, routes)
                if cand.cost <= best.cost + 1e-9:
                    best, changed = cand, True
                    break
            if changed:
                break
    if best.unreachable:                 # stops that were skipped never appear in .stops
        best = decode(P, [[z for z, _, _ in st] for st in best.stops])
    return best


# ---------------------------------------------------------------- greedy with cargo on board
def greedy_routes(P: Problem, routes=None) -> list:
    """Greedy dispatcher generalised to vans that already carry scooters and start at different
    places/times (used for re-planning and to repair).  Appends to `routes` if given."""
    routes = [list(r) for r in (routes or [[] for _ in range(P.V)])]
    base = decode(P, routes)
    s = [max(x, 0) for x in P.d]
    r = [max(-x, 0) for x in P.d]
    pos = [v.start for v in P.vans]
    t = [v.t0 for v in P.vans]
    load = [v.load for v in P.vans]
    for v, st in enumerate(base.stops):
        for z, q, at in st:
            if q > 0:
                s[z] -= q
            else:
                r[z] += q
            load[v] += q
            pos[v], t[v] = z, at
    M = P.M
    for _ in range(4 * (sum(r) + 1) + 10):
        if sum(r) == 0:
            break
        best = None
        for v in range(P.V):
            if load[v] > 0:                                  # deliver what is on board first
                for b in range(P.Z):
                    if r[b] <= 0 or M[pos[v]][b] is None:
                        continue
                    y = M[pos[v]][b]
                    q = min(load[v], r[b])
                    fin = t[v] + y["min"]
                    key = (max(0, fin - P.window), y["km"] / q, fin)
                    if best is None or key < best[0]:
                        best = (key, v, None, b, q)
                continue
            for a in range(P.Z):
                if s[a] <= 0 or M[pos[v]][a] is None:
                    continue
                for b in range(P.Z):
                    if r[b] <= 0 or M[a][b] is None:
                        continue
                    x, y = M[pos[v]][a], M[a][b]
                    q = min(P.cap, s[a], r[b])
                    fin = t[v] + x["min"] + y["min"]
                    key = (max(0, fin - P.window), (x["km"] + y["km"]) / q, fin)
                    if best is None or key < best[0]:
                        best = (key, v, a, b, q)
        if best is None:
            break
        _, v, a, b, q = best
        if a is not None:
            routes[v].append(a)
            s[a] -= q
            t[v] += M[pos[v]][a]["min"]
            pos[v] = a
            load[v] += q
        routes[v].append(b)
        t[v] += M[pos[v]][b]["min"]
        pos[v] = b
        r[b] -= q
        load[v] -= q
    return routes


def balanced_greedy(g, count: int, period: int, imbalance, starts, cap: int = 10, time_weight: float = 0.3, closed=()):
    """Greedy dispatcher that also watches the makespan (idea from the colleague's variant of the project).

    Like the original greedy it repeatedly takes one transfer "van -> surplus zone a -> deficit zone b",
    but the price of a transfer is  (km to a and on to b + time_weight * minutes the overall finish
    time grows) / scooters moved,  so work spreads over the vans instead of piling onto one.
    Returns transfers [{"a", "b", "q"}] like core.greedy."""
    m = g.table(period, closed)
    d = list(imbalance)
    plan = [[] for _ in range(count)]
    pos = list(starts)
    times = [0.0] * count
    while any(n > 0 for n in d):
        best = None
        longest = max(times)
        for v in range(count):
            for a in range(len(d)):
                if d[a] <= 0 or m[pos[v]][a] is None:
                    continue
                for b in range(len(d)):
                    if d[b] >= 0 or m[a][b] is None:
                        continue
                    q = min(cap, d[a], -d[b])
                    x, y = m[pos[v]][a], m[a][b]
                    end = times[v] + x["min"] + y["min"]
                    extra = max(longest, end) - longest
                    key = ((x["km"] + y["km"] + time_weight * extra) / q, end)
                    if best is None or key < best[0]:
                        best = (key, v, a, b, q, end)
        if best is None:
            break
        _, v, a, b, q, end = best
        plan[v].append({"a": a, "b": b, "q": q})
        pos[v], times[v] = b, end
        d[a] -= q
        d[b] += q
    return plan


def repair(P: Problem, res: Result) -> Result:
    """Finish an incomplete plan with the greedy dispatcher (a few rounds, because the decoder can
    split loads differently from what the greedy step assumed)."""
    for _ in range(5):
        if res.unresolved == 0:
            break
        fixed = decode(P, greedy_routes(P, [[z for z, _, _ in st] for st in res.stops]))
        if fixed.cost >= res.cost:
            break
        res = fixed
    return res


# ---------------------------------------------------------------- token sequences
def to_tokens(P: Problem, routes) -> list:
    """Routes -> one sequence with V-1 separators, plus one spare visit per unbalanced zone placed
    next to an existing visit (free to move; it lets the search split or merge loads)."""
    seq = []
    for v, r in enumerate(routes):
        if v:
            seq.append(SEP)
        seq.extend(r)
    for z in range(P.Z):
        if P.d[z] == 0:
            continue
        where = seq.index(z) if z in seq else len(seq)
        seq.insert(where, z)
    return seq


def from_tokens(P: Problem, seq) -> list:
    routes, cur = [], []
    for x in seq:
        if x == SEP:
            routes.append(cur)
            cur = []
        else:
            cur.append(x)
    routes.append(cur)
    while len(routes) < P.V:
        routes.append([])
    return routes[:P.V]


def local_pair(n: int, rng: random.Random) -> tuple[int, int, int]:
    """A move between nearby positions (kind 0 swap, 1 insert, 2 reverse); one in ten is a long move.
    On long plans random long moves almost always break the plan, local ones refine it."""
    i = rng.randrange(n)
    if rng.random() < 0.1:
        return rng.randrange(3), i, rng.randrange(n)
    kind = rng.randrange(3)
    j = i + (1 if kind == 0 and rng.random() < 0.5 else rng.randint(-6, 6))
    return kind, i, min(n - 1, max(0, j))


def neighbour(seq, rng: random.Random) -> list:
    s = list(seq)
    n = len(s)
    if n < 2:
        return s
    i, j = rng.randrange(n), rng.randrange(n)
    kind = rng.random()
    if kind < 0.4:
        s[i], s[j] = s[j], s[i]
    elif kind < 0.8:
        s.insert(j, s.pop(i))
    else:
        i, j = min(i, j), max(i, j)
        s[i:j + 1] = s[i:j + 1][::-1]
    return s


def evaluate(P: Problem, seq) -> Result:
    return decode(P, from_tokens(P, seq))


# ---------------------------------------------------------------- metaheuristics
def anneal(P: Problem, init_routes, iters: int = 3000) -> Result:
    """Simulated annealing on visit sequences (used for re-planning with cargo on board)."""
    rng = random.Random(P.seed)
    cur = to_tokens(P, init_routes)
    cur_r = evaluate(P, cur)
    best, best_r = cur, cur_r
    t0 = 1.5
    for i in range(iters):
        temp = t0 * (0.002 / t0) ** (i / iters)
        cand = neighbour(cur, rng)
        cr = evaluate(P, cand)
        if cr.cost <= cur_r.cost or rng.random() < math.exp((cur_r.cost - cr.cost) / temp):
            cur, cur_r = cand, cr
            if cr.cost < best_r.cost:
                best, best_r = cand, cr
    return best_r


def tabu(P: Problem, init_routes, iters: int = 250, sample: int = 40, tenure: int = 10) -> Result:
    """Tabu search: best of `sample` random moves each step; recently moved visits are tabu
    unless the move beats the best plan found (aspiration)."""
    rng = random.Random(P.seed)
    cur = to_tokens(P, init_routes)
    ids = list(range(len(cur)))                       # identity of every token, for the tabu list
    best_r = evaluate(P, cur)
    tabu_until: dict = {}
    for it in range(iters):
        chosen = None
        for _ in range(sample):
            n = len(cur)
            kind, i, j = local_pair(n, rng)
            if i == j:
                continue
            s, sid = list(cur), list(ids)
            if kind == 0:
                s[i], s[j] = s[j], s[i]
                sid[i], sid[j] = sid[j], sid[i]
            elif kind == 1:
                s.insert(j, s.pop(i))
                sid.insert(j, sid.pop(i))
            else:
                a, b = min(i, j), max(i, j)
                s[a:b + 1] = s[a:b + 1][::-1]
                sid[a:b + 1] = sid[a:b + 1][::-1]
            res = evaluate(P, s)
            moved = (ids[i], ids[j])
            is_tabu = any(tabu_until.get(m, -1) > it for m in moved)
            if is_tabu and res.cost >= best_r.cost:
                continue
            if chosen is None or res.cost < chosen[0].cost:
                chosen = (res, s, sid, moved)
        if chosen is None:
            continue
        res, cur, ids, moved = chosen
        for m in moved:
            tabu_until[m] = it + tenure
        if res.cost < best_r.cost:
            best_r = res
    return best_r


def pmx(p1: list, p2: list, a: int, b: int) -> list:
    """Partially-mapped crossover (lecture 10): the child keeps p1[a..b]; the other genes come from
    p2, and a gene already in the segment is replaced by following the mapping p1[i] -> p2[i]."""
    n = len(p1)
    child = [None] * n
    child[a:b + 1] = p1[a:b + 1]
    seg = set(p1[a:b + 1])
    mapping = {p1[i]: p2[i] for i in range(a, b + 1)}
    for i in list(range(a)) + list(range(b + 1, n)):
        g = p2[i]
        while g in seg:
            g = mapping[g]
        child[i] = g
    return child


def genetic(P: Problem, init_routes, pop_size: int = 40, generations: int = 120, p_mut: float = 0.3) -> Result:
    """Genetic algorithm on token permutations (an ordered gene, like a TSP tour - lecture 10):
    tournament selection (lecture 9), partially-mapped crossover PMX on token identities (keeps every
    visit exactly once - lecture 10), swap/insert mutation, elitism."""
    rng = random.Random(P.seed)
    base = to_tokens(P, init_routes)
    n = len(base)

    def materialise(perm):
        return [base[k] for k in perm]

    def mutate(perm):
        p = list(perm)
        if n > 1:
            i, j = rng.randrange(n), rng.randrange(n)
            if rng.random() < 0.5:
                p[i], p[j] = p[j], p[i]
            else:
                p.insert(j, p.pop(i))
        return p

    ident = list(range(n))
    pop = [ident] + [mutate(mutate(ident)) for _ in range(pop_size // 2)]
    while len(pop) < pop_size:
        p = list(ident)
        rng.shuffle(p)
        pop.append(p)
    scored = sorted(((evaluate(P, materialise(p)), p) for p in pop), key=lambda x: x[0].cost)
    for _ in range(generations):
        nxt = [scored[0][1], scored[1][1]]
        while len(nxt) < pop_size:
            def pick():
                return min(rng.sample(scored, 3), key=lambda x: x[0].cost)[1]
            child = pmx(pick(), pick(), *sorted(rng.sample(range(n), 2))) if n > 1 else pick()
            if rng.random() < p_mut:
                child = mutate(child)
            nxt.append(child)
        scored = sorted(((evaluate(P, materialise(p)), p) for p in nxt), key=lambda x: x[0].cost)
    return scored[0][0]


def ants(P: Problem, init_routes=None, iters: int = 80, n_ants: int = 16, alpha: float = 1.0, beta: float = 2.0,
         rho: float = 0.2, Q: float = 10.0, elite: float = 2.0) -> Result:
    """Ant colony optimisation, Ant System of lecture 11 / tutorial 10 with an elitist ant.

    * every ant builds all routes at once (the van that is free first moves next) and picks the
      next zone j from i with probability  tau_ij^alpha * eta_ij^beta / sum(...),  eta_ij = 1 / km_ij,
      only among zones where it can drop (if loaded) or pick (if it has room and someone needs it);
    * evaporation:  tau_ij = (1 - rho) * tau_ij;
    * every ant k deposits  Q / L_k  on the transitions it used (L_k = km + minutes late);
    * the best plan so far gets an extra  elite * Q / L_best  (Elitist Ant System)."""
    rng = random.Random(P.seed)
    N, Z = P.g.n, P.Z
    tau = [[1.0] * Z for _ in range(N)]
    best = decode(P, init_routes) if init_routes is not None else None

    def length(res: Result) -> float:
        return 1.0 + res.km + res.late + 10.0 * res.unresolved

    def deposit(res: Result, amount: float):
        for v, st in enumerate(res.stops):
            prev = P.vans[v].start
            for z, _, _ in st:
                tau[prev][z] += amount
                prev = z

    for _ in range(iters):
        colony = [decode(P, construct(P, tau, rng, alpha, beta)) for _ in range(n_ants)]
        it_best = min(colony, key=lambda r: r.cost)
        if best is None or it_best.cost < best.cost:
            best = it_best
        for row in tau:                                   # evaporation
            for z in range(Z):
                row[z] *= 1 - rho
        for res in colony:                                # Ant System: every ant deposits Q / L_k
            deposit(res, Q / length(res))
        deposit(best, elite * Q / length(best))           # elitist ant
    return best


def construct(P: Problem, tau, rng: random.Random, alpha: float, beta: float) -> list:
    s = [max(x, 0) for x in P.d]
    r = [max(-x, 0) for x in P.d]
    need, cargo = sum(r), sum(v.load for v in P.vans)
    pos = [v.start for v in P.vans]
    t = [v.t0 for v in P.vans]
    load = [v.load for v in P.vans]
    routes = [[] for _ in range(P.V)]
    active = set(range(P.V))
    while need > 0 and active:
        v = min(active, key=lambda k: (t[k], k))
        options = []
        for z in range(P.Z):
            cell = P.M[pos[v]][z]
            if cell is None:
                continue
            useful = (r[z] > 0 and load[v] > 0) or (s[z] > 0 and load[v] < P.cap and need - cargo > 0)
            if useful:
                w = (tau[pos[v]][z] ** alpha) * ((1.0 / (0.05 + cell["km"])) ** beta)
                options.append((w, z))
        if not options:
            active.discard(v)
            continue
        total = sum(w for w, _ in options)
        x = rng.random() * total
        for w, z in options:
            x -= w
            if x <= 0:
                break
        cell = P.M[pos[v]][z]
        t[v] += cell["min"]
        pos[v] = z
        routes[v].append(z)
        if r[z] > 0 and load[v] > 0:
            q = min(load[v], r[z])
            r[z] -= q
            need -= q
            cargo -= q
            load[v] -= q
        else:
            q = min(P.cap - load[v], s[z], need - cargo)
            s[z] -= q
            cargo += q
            load[v] += q
    return routes


SEARCH = {"anneal": anneal, "tabu": tabu, "genetic": genetic, "ants": ants}


def solve(P: Problem, method: str, init_routes) -> Result:
    """Run a metaheuristic from `init_routes` (repaired first, so the search starts from a plan that
    resolves everything) and never return anything worse than that start."""
    start = clean(P, repair(P, decode(P, init_routes)))
    res = SEARCH[method](P, [[z for z, _, _ in st] for st in start.stops])
    res = clean(P, repair(P, res))
    return res if res.cost < start.cost - 1e-9 else start


# ---------------------------------------------------------------- lower bound
def transport_bound(P: Problem) -> float:
    """Minimum scooter-km to move every surplus to the deficits (transportation problem, solved
    exactly by successive shortest paths).  A van carries at most `cap` scooters, so loaded van-km
    >= scooter-km / cap: no plan can drive fewer loaded km than this bound."""
    supply = [max(x, 0) for x in P.d]
    demand = [max(-x, 0) for x in P.d]
    flow_cost = 0.0
    S = [a for a in range(P.Z) if supply[a]]
    D = [b for b in range(P.Z) if demand[b]]
    if not S or not D:
        return 0.0
    cost = {(a, b): (P.M[a][b]["km"] if P.M[a][b] else math.inf) for a in S for b in D}
    flow = {(a, b): 0 for a in S for b in D}
    left = sum(supply)
    while left > 0 and sum(demand) > 0:
        # Bellman-Ford on the residual graph: source -> S -> D (+ backward arcs) -> sink
        nodes = ["s"] + [("a", a) for a in S] + [("b", b) for b in D] + ["t"]
        dist = {x: math.inf for x in nodes}
        prev = {}
        dist["s"] = 0.0
        arcs = []
        for a in S:
            if supply[a] > 0:
                arcs.append(("s", ("a", a), 0.0))
        for (a, b), c in cost.items():
            if c < math.inf:
                arcs.append((("a", a), ("b", b), c))
                if flow[(a, b)] > 0:
                    arcs.append((("b", b), ("a", a), -c))
        for b in D:
            if demand[b] > 0:
                arcs.append((("b", b), "t", 0.0))
        for _ in range(len(nodes)):
            upd = False
            for u, w, c in arcs:
                if dist[u] + c < dist[w] - 1e-12:
                    dist[w] = dist[u] + c
                    prev[w] = (u, c)
                    upd = True
            if not upd:
                break
        if dist["t"] == math.inf:
            break
        path = []
        x = "t"
        while x != "s":
            u, c = prev[x]
            path.append((u, x))
            x = u
        amt = math.inf
        for u, w in path:
            if u == "s":
                amt = min(amt, supply[w[1]])
            elif w == "t":
                amt = min(amt, demand[u[1]])
            elif u[0] == "b":
                amt = min(amt, flow[(w[1], u[1])])
        amt = int(amt)
        for u, w in path:
            if u == "s":
                supply[w[1]] -= amt
            elif w == "t":
                demand[u[1]] -= amt
            elif u[0] == "a":
                flow[(u[1], w[1])] += amt
                flow_cost += amt * cost[(u[1], w[1])]
            else:
                flow[(w[1], u[1])] -= amt
                flow_cost -= amt * cost[(w[1], u[1])]
        left -= amt
    return flow_cost / P.cap
