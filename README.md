# Scooter Flow / Lunar Shift

Prototype for the Introduction to AI hackathon (Innopolis University, Fall 2026):
"Smart rebalancing and routing of shared scooters".

- **Frontend**: React + Vite. Pixel-art style, smooth 60 fps animation, English UI.
- **Backend**: Python, standard library only — nothing to install.

## Run

Requires Node.js 22.12+ and Python 3.10+.

    npm install
    npm run backend          # terminal 1: API on http://127.0.0.1:8000
    npm run dev              # terminal 2: the UI; /api requests go to the backend

One command (for the defense): `npm run build`, then `npm run backend`, and open http://127.0.0.1:8000.

The header shows the mode: **● BACKEND** — the server is running; **● LOCAL DEMO** — no server, the UI computes
with the original model (`src/model.ts`), only Greedy and Greedy + annealing are available.

On Windows use `python` instead of `python3` (e.g. `python -m backend.server`).

## Checks

    npm test                 # tests of the original model (frontend)
    npm run test:backend     # backend tests: invariants, API, parity with the frontend, shared benchmark
    npm run build

`backend/tests/test_parity.py` runs `src/model.ts` and the Python port on all 96 scenarios and 9,408 road
closures and requires identical results: Greedy and Greedy + annealing give the same plan in the browser and on
the server.

## What the backend does

| Brief requirement (slides 21–25) | Where |
| --- | --- |
| The city map is a weighted graph, weight = travel time | `backend/graph.py`: directed graph (a road = 2 arcs, one-way roads possible) |
| Weights change with traffic | edge time depends on the period: main roads ×(1 + traffic), other roads ×(1 + traffic/4) |
| Real-time road closures with prompt re-planning | `engine.replan`: median ~35 ms, max 0.24 s |
| Which zones each van visits and how many scooters to pick up / drop off; all imbalances resolved; total distance minimised; capacity 10 | `backend/planners.py` |
| Optimal order of zones and the path between them on the graph, with traffic | order: metaheuristics; path: A* |
| Allocation plan, route sheet with travel times, final metric (makespan) | UI + `python3 -m backend.bench solve` |
| 150–200 scooters, 2–5 vans, 10–12 min rentals, working days, automatic charging | scenarios + `backend/simulation.py` |
| Benchmark easy / medium / hard | shared benchmark `benchmarks_v2/` + our Lunar Bench (`backend/bench.py`) |
| Demonstration of the system at work | van animation in the UI, Benchmark tab, working-day simulation |

### Algorithms from the course (Intro to AI lectures and tutorials)

The task generalises the TSP of tutorial 6: several "salesmen" with capacity 10 who pick up and deliver
scooters (vehicle routing with pickups and deliveries).

| Algorithm | Where in the course | How it is used |
| --- | --- | --- |
| **A\*** | week 6; admissible and consistent heuristics — weeks 5–6 | path between zones by travel time in current traffic, closed roads excluded. h = straight-line distance × the smallest "minutes per map unit" over all roads: never overestimates and is consistent, so the path is optimal (a test compares it with Dijkstra) |
| **Greedy** | week 5 | the trip that is not late with the fewest km per scooter (as in the original UI) |
| **Greedy (balanced)** | week 5 | idea from a colleague's variant: trip price = (km + 0.3 × how much the overall finish time grows) / scooters, so work spreads over the vans. The metaheuristics start from the better of the two greedy plans |
| **Simulated annealing** | week 6, tutorial 6 | Metropolis criterion exp(−Δ/T), geometric cooling; over the order and van of each trip (as in the original UI) and over stop sequences when re-planning |
| **Tabu search** | week 6, tutorial 6 | candidate list from the neighbourhood (swap, move, reverse a segment), tabu tenure, aspiration criterion, best solution kept |
| **Genetic algorithm** | weeks 9–10 | ordered gene (like a TSP tour), tournament selection, partially-mapped crossover (PMX), mutation, elitism. A test reproduces the PMX example of week 10, slides 21–28 |
| **Ant colony optimisation** | week 11, tutorial 10 | Ant System: next zone with probability ∝ τ^α·η^β, η = 1/km; evaporation τ ← (1−ρ)τ; every ant deposits Q/L_k; plus an elitist ant |

Supporting parts (not from the course): **event decoder** — the vans drive at the same time; at a zone short of
scooters a van drops off, at a zone with a surplus it picks up no more than its free space and no more than the
other zones still need. Capacity is never exceeded and no stock goes below zero. **Lower bound on distance** —
a transportation problem (minimum-cost flow): loaded distance ≥ scooter-km / 10.

Objective (in order of importance): unresolved scooters → minutes late for the next slot → total km → makespan.
Every metaheuristic starts from the better of the two greedy plans and never returns anything worse.

### Re-planning when a road closes

What has been done stays done; a van already on a road finishes that road. Three candidates are compared:
1) the same stops with new A* paths (the original behaviour of the UI);
2) the remaining work (stock left + scooters on board) re-dispatched greedily among all vans;
3) the chosen metaheuristic, started from 2.
The best one wins. Checked on 12,096 closures: never worse than 1, better in 46% of the cases.

## Extra functionality (bonus)

**Fleet sizing — "How many vans do we need?"** (Comparison tab, panel "04 / FLEET SIZING", `POST /api/fleet`).
The brief allows 2–5 vans, and how many to send out is the operator's decision: an extra van costs money, a
missing one makes the vans late for the next slot. The system runs every planner with 2, 3, 4 and 5 vans, keeps
the best plan of each fleet size (on time first, then fewer km, then earlier finish) and recommends **the smallest
fleet that finishes before the next slot starts**. If no fleet makes it, it recommends the fastest one and says how
many minutes earlier the rebalancing should start. The "Use N vans" button applies the advice.

Examples: "02 · City Hour", "Morning → Day" — 3 vans are needed (2 vans are 3 min late);
"01 · Closed Bridge", "Morning → Day" — even 5 vans are late, start 3 min earlier.

**Benchmark tab** — the cities of the shared benchmark in the UI, with the verdict of its own referee (see below).

Also beyond the requirements: our own benchmark (Lunar Bench) with a referee, working-day simulation, task
reassignment between vans after a closure, scheduled road event in scenario 01, lower bound on distance.

## Demo script

1. Scenario "01 · Closed Bridge", "Night → Morning", 2 vans, "Greedy". At 06:40: 5 km, Tmax 12 min.
   "▶ Start" (or "+1 min" ×4): at 06:44 Moon Bridge closes by itself — a scheduled event of the scenario —
   and the plan is recomputed: 6 km, Tmax 17 min (as in the original model; the detour is optimal). In the other
   scenarios roads are closed by hand: pick a road and press "× Close road".
2. Scenario "02 · City Hour", "Morning → Day", 3 vans, "Ant colony (ACO)". At 09:15: 16.9 km, Tmax 40 min (window 45 min).
   "+1 min" ×8, at 09:23 close "Market Street": Tmax 42 min — still in time; the log says "Remaining tasks reassigned
   between vans". Keeping the old stops and only driving around would take 51 min — 6 min late.
3. "Comparison" tab: all six planners on the same scenario, the best one highlighted, the lower bound on distance;
   below it — Fleet sizing: how many vans are needed (3 for scenario 02, button "Use 3 vans").
4. "Benchmark" tab: a case of the shared benchmark, e.g. hard_morning_s11 — an 8×8 city, two closures in real time,
   the verdict of its referee "✓ Referee: complete".

## Shared hackathon benchmark (benchmarks_v2)

The benchmark made by another team is in `benchmarks_v2/`, unchanged (checksums match its `manifest.json`; only its
2,000 example solutions and the Python cache were not copied). 1,000 working-day cases (easy 331, medium 330,
hard 330 and 9 control cases), each with its own city (8, 24 or 64 nodes, directed edges, separate times for
morning, day, evening and night), 2–5 empty vans with 10 seats, a hard deadline and 1–2 closures during the trip.
Its referee is `benchmarks_v2/benchmark.py`.

    npm run bench:shared                 # all 1,000 cases × 6 planners, checked by their referee (~6 min) -> results/shared_benchmark_v2.md
    python3 -m backend.shared_bench solve benchmarks_v2/cases/hard_morning_s11.json --method ants --output solution.json
    python3 benchmarks_v2/benchmark.py evaluate benchmarks_v2/cases/hard_morning_s11.json solution.json

**Benchmark tab in the UI** (needs the backend): pick the group (easy / medium / hard / control), the period and
the case — the system plans it with the chosen planner and draws the case's city in the same pixel style; closures
appear on the map at their minute, the vans drive along their actual paths, and the "✓ Referee: complete" badge and
the line under the map show the verdict of `benchmarks_v2/benchmark.py` (minutes, km, undelivered scooters).
API: `GET /api/shared/cases`, `GET /api/shared/cases/<id>`, `POST /api/shared/solve {id, method}`.

How the adapter works (`backend/shared_bench.py`): stations become zones, trucks become our vans, edges become
directed roads with their minutes. The plan is made at minute 0 without knowing about the closures; at each event
the system re-plans, as in the UI. The solution contains the paths actually driven (`edge_ids`), so their referee
checks our routing, the entry time on every edge and the closures. `POST /api/solve` accepts the same format.

Result (6,000 solutions: 1,000 cases × 6 planners, checked by their referee): 0 errors, 6,000 of 6,000 complete.
Averages:

| Group | Their greedy: km / min | Our greedy | Tabu | Ant colony (ACO) |
| --- | --- | --- | --- | --- |
| easy | 18.39 / 25.0 | 12.83 / 20.6 | 9.81 / 16.5 | **9.20 / 13.4** |
| medium | 71.80 / 61.8 | 41.04 / 47.8 | 31.15 / 36.3 | **25.64 / 24.9** |
| hard | 216.46 / 112.1 | 112.54 / 89.4 | 89.65 / 69.0 | **65.36 / 40.9** |

Full table for all planners: `results/shared_benchmark_v2.md`; per case: `results/shared_benchmark_v2.csv`.
The control case `edge_closure_detour` gives exactly the 8 min and 4.9 km expected by their README.
If a van has no stops left after a closure, it physically finishes the road it is on; the solution format cannot
express such a tail without a stop, so for 113 of the 6,000 solutions the referee counts 0.65–2.85 km less than we do.

## Lunar Bench (our own benchmark)

    python3 -m backend.bench generate      # 48 instances in bench/instances
    python3 -m backend.bench table         # every planner on every instance -> results/benchmark.md
    python3 -m backend.bench solve bench/instances/hard_s1_daytime.json --method ants --out plan.json
    python3 -m backend.bench evaluate bench/instances/hard_s1_daytime.json plan.json

* easy — 150 scooters, 2 vans, 60-min window; medium — 180, 3, 60 min, 1 closure; hard — 200, 5, 45 min, 2 closures.
  Before the morning the window is 120 min (the bulk of the rebalancing happens at night). 3 seeds × 4 slot boundaries.
* The imbalances come from a simulated working day: demand by period from the brief, 10–12 min rides, a gravity model.
* `ui_*` — the 12 scenarios of the web app in the same format.
* The instance and plan formats are described at the top of `backend/bench.py`. The referee (`evaluate`) checks
  capacity, non-negative stock and that every imbalance is resolved, and reports km and makespan with real-time closures.
* API for other teams: `python3 -m backend.server --host 0.0.0.0`, then `POST /api/solve`, `POST /api/evaluate`.

Working-day simulation with and without rebalancing: `python3 -m backend.simulation` (results in `results/simulation.md`).

## Structure

- `src/model.ts` — the original model (local mode); only its texts were translated to English.
- `src/CityMap.tsx`, `src/styles.css` — the map in the original pixel style, with animation: vans move smoothly at the
  screen's frame rate (the model still steps by minutes), turn in the driving direction, bob by one pixel, spin their
  wheels and leave pixel exhaust; "+8" / "−8" pops up over a zone; routes march; closures blink. Animations are off
  when the system asks for reduced motion. Each period has its own colour theme and picture (night keeps the original,
  then dawn, day, sunset); a progress bar under "Left to deliver"; the best plan is highlighted in the Comparison tab.
  Themes, pictures and the highlight are ideas from a colleague's variant.
- `src/App.tsx` — the dispatch desk: backend calls, planner choice, fleet sizing, scheduled road event.
- `src/api.ts` — API client.
- `src/BenchTab.tsx` — Benchmark tab: shared benchmark cities, playback, the referee's verdict.
- `src/Loader.tsx` — pixel-art loading animation (a van on the road, scooters loaded cell by cell, blinking LOADING,
  rotating hints per algorithm) shown while a benchmark case is solved, fleet sizing runs or a new plan is built.
- `backend/` — `city.py` (the city), `graph.py` (graph, A*), `core.py` (port of the model), `planners.py` (algorithms),
  `engine.py` (planning, re-planning, fleet sizing), `simulation.py`, `bench.py`, `shared_bench.py` (shared benchmark),
  `server.py`, `tests/`.
- `benchmarks_v2/` — the shared benchmark (another team's work, unchanged; its own README is in Russian).

## Assumptions

The city is simplified (slide 25): 6 zones and 4 junctions. Loading is instant. Road weights are fixed within a period.
Demand is synthetic. Scooter batteries are not modelled — charging is automatic according to the brief (future work).
Teaching inputs, not the organisers' official data. The global optimum is not guaranteed; the lower bound shows how
far from ideal a plan can be.
