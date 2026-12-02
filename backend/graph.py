"""Directed weighted road graph: edge weight = travel time in the current period's traffic.

* Every road is two arcs (a -> b and b -> a) unless it is one-way.
* minutes(e, p) depends on the period: main roads x(1 + traffic), other roads x(1 + traffic / 4).
* A closed road (accident, repairs) disappears from the search.
* A* with an admissible heuristic: straight-line distance x the smallest "minutes per map unit"
  over all roads, so it never overestimates and the path is optimal.

The A* is a line-by-line port of src/model.ts (same open-set order and tie-breaking), so the
backend and the browser find exactly the same paths.
"""
from __future__ import annotations

import heapq
import math

from .city import CITY, City


def js_round(x: float) -> int:
    """Math.round of JavaScript (halves go up), unlike Python's banker's rounding."""
    return math.floor(x + 0.5)


class Graph:
    def __init__(self, city: City = CITY, exact_minutes=None, fast: bool = False):
        """exact_minutes[p][e] overrides the traffic rule (imported benchmarks give minutes per period).
        fast=True (imported graphs of any size): one Dijkstra tree per source serves both the all-pairs
        table and the paths, ties broken by fewer km, like the shared benchmark's referee."""
        self.city = city
        self.nodes = city.nodes
        self.roads = city.roads
        self.n = len(city.nodes)
        self.fast = fast
        P = len(city.traffic)
        if exact_minutes is not None:
            self._min = [list(row) for row in exact_minutes]
        else:
            self._min = [[js_round(r.min * (1 + city.traffic[p] * (1 if r.main else .25))) for r in self.roads]
                         for p in range(P)]
        self.adj = [[] for _ in range(self.n)]           # roads that can be driven out of each node
        for e, r in enumerate(self.roads):
            self.adj[r.a].append(e)
            if not r.oneway:
                self.adj[r.b].append(e)
        self._trees: dict = {}
        rates = []
        for p in range(P):
            vals = [self._min[p][e] / d for e, r in enumerate(self.roads) if (d := self.distance(r.a, r.b)) > 0]
            rates.append(min(vals) if vals else 0.0)
        self.rate = rates
        self._tables: dict = {}

    # ------------------------------------------------------------ weights
    def minutes(self, e: int, p: int) -> int:
        return self._min[p][e]

    def distance(self, a: int, b: int) -> float:
        na, nb = self.nodes[a], self.nodes[b]
        return math.hypot(na.x - nb.x, na.y - nb.y)

    def other_end(self, e: int, u: int) -> int:
        r = self.roads[e]
        return r.b if r.a == u else r.a

    def arc(self, e: int, u: int) -> int:
        """Head of the arc of road e leaving u, or -1 if road e cannot be driven from u."""
        r = self.roads[e]
        if r.a == u:
            return r.b
        if r.b == u and not r.oneway:
            return r.a
        return -1

    # ------------------------------------------------------------ search
    def tree(self, s: int, p: int, closed=()) -> tuple[dict, dict]:
        """Dijkstra from s on (minutes, km): best cost and the road used to reach every node."""
        key = (s, p, frozenset(closed))
        if key in self._trees:
            return self._trees[key]
        closed = key[2]
        best = {s: (0.0, 0.0)}
        parent: dict = {}
        heap = [(0.0, 0.0, s)]
        while heap:
            m, km, u = heapq.heappop(heap)
            if (m, km) != best[u]:
                continue
            for e in self.adj[u]:
                if e in closed:
                    continue
                v = self.arc(e, u)
                c = (m + self._min[p][e], km + self.roads[e].km)
                if c < best.get(v, (math.inf, math.inf)):
                    best[v] = c
                    parent[v] = e
                    heapq.heappush(heap, (c[0], c[1], v))
        self._trees[key] = (best, parent)
        return best, parent

    def astar(self, a: int, b: int, p: int, closed=(), record: list | None = None,
              heuristic: bool = True) -> list[int] | None:
        if self.fast and record is None:
            best, parent = self.tree(a, p, closed)
            if b not in best:
                return None
            edges, u = [], b
            while u != a:
                e = parent[u]
                edges.append(e)
                u = self.other_end(e, u)
            return edges[::-1]
        return self._astar(a, b, p, closed, record, heuristic)

    def _astar(self, a: int, b: int, p: int, closed=(), record: list | None = None,
               heuristic: bool = True) -> list[int] | None:
        """Edges of the fastest path a -> b, or None if b is unreachable (roads closed).
        heuristic=False turns A* into plain Dijkstra; ``record`` receives the expanded nodes."""
        closed = set(closed)
        open_ = {a: None}                      # insertion-ordered set, like a JS Set
        g = [math.inf] * self.n
        parent = [-1] * self.n
        g[a] = 0
        rate = self.rate[p] if heuristic else 0.0
        while open_:
            u, best = -1, math.inf
            for x in open_:
                f = g[x] + rate * self.distance(x, b)
                if f < best:
                    best, u = f, x
            if u == b:
                edges = []
                while u != a:
                    e = parent[u]
                    edges.append(e)
                    u = self.other_end(e, u)
                return edges[::-1]
            del open_[u]
            if record is not None:
                record.append(u)
            for e in range(len(self.roads)):
                if e in closed:
                    continue
                v = self.arc(e, u)
                if v < 0:
                    continue
                nxt = g[u] + self.minutes(e, p)
                if nxt < g[v]:
                    g[v] = nxt
                    parent[v] = e
                    if v not in open_:
                        open_[v] = None
        return None

    def dijkstra_expanded(self, a: int, b: int, p: int, closed=()) -> int:
        """Nodes expanded by plain Dijkstra (A* with h = 0), for the A* vs Dijkstra comparison."""
        rec: list = []
        self.astar(a, b, p, closed, rec, heuristic=False)
        return len(rec)

    def path_cost(self, edges, p: int) -> tuple[float, int]:
        km = 0.0
        mins = 0
        for e in edges:
            km += self.roads[e].km
            mins += self.minutes(e, p)
        return km, mins

    def table(self, p: int, closed=()) -> list[list[dict | None]]:
        """All-pairs fastest paths: {"km", "min", "edges"} or None if unreachable."""
        if self.fast:
            return LazyTable(self, p, closed)
        key = (p, tuple(sorted(set(closed))))
        if key in self._tables:
            return self._tables[key]
        out = []
        for a in range(self.n):
            row = []
            for b in range(self.n):
                edges = self.astar(a, b, p, closed)
                if edges is None:
                    row.append(None)
                else:
                    km, mins = self.path_cost(edges, p)
                    row.append({"km": km, "min": mins, "edges": edges})
            out.append(row)
        self._tables[key] = out
        return out


class LazyTable:
    """table() for big imported graphs: a row (one Dijkstra tree) is computed when first used."""

    def __init__(self, g: Graph, p: int, closed=()):
        self.g, self.p, self.closed = g, p, frozenset(closed)
        self.rows: dict = {}

    def __getitem__(self, a: int) -> list:
        if a not in self.rows:
            best, _ = self.g.tree(a, self.p, self.closed)
            self.rows[a] = [{"min": best[b][0], "km": best[b][1]} if b in best else None for b in range(self.g.n)]
        return self.rows[a]


GRAPH = Graph()
