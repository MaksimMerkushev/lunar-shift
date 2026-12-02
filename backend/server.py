"""HTTP API of the backend (Python standard library only, no installs).

    python3 -m backend.server                 # http://127.0.0.1:8000  (API + built frontend from dist/)
    python3 -m backend.server --host 0.0.0.0  # let other teams on the network use the API

GET  /api/health                     planners and the city
POST /api/plan     {level, period, count, method}        plan for a scenario of the web app
POST /api/replan   {run, edge}                            close/open road `edge` at minute run.t, re-plan
POST /api/fleet    {level, period}                        extra: smallest fleet (2-5 vans) that finishes in time
GET  /api/shared/cases               the shared benchmark (benchmarks_v2): list of cases
GET  /api/shared/cases/<id>          one case
POST /api/shared/solve {id, method}  our plan for a case, its timeline and the verdict of their referee
GET  /api/instances                  benchmark instances (bench/instances)
GET  /api/instances/<name>           one instance
POST /api/solve    {instance, method}                     our solution for a Lunar Bench or shared-benchmark (v2) case
POST /api/evaluate {instance, plan}                       referee: check and score a team's plan
GET  /api/benchmark                  results table (results/benchmark.json)
"""
from __future__ import annotations

import argparse
import json
import math
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import bench, engine, shared_bench
from .city import CAP, LEVELS, NODES, PERIODS, ROADS

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
MAX_BODY = 2_000_000
VERSION = "1.0"


def _int(x, lo, hi, what):
    if isinstance(x, bool) or not isinstance(x, int) or not lo <= x <= hi:
        raise ValueError(f"{what}: expected an integer {lo}..{hi}")
    return x


def _num(x, lo, hi, what):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not lo <= x <= hi:
        raise ValueError(f"{what}: expected a number {lo}..{hi}")
    return x


def validate_run(run) -> dict:
    """The browser sends back the run it shows; check every field before using it."""
    if not isinstance(run, dict):
        raise ValueError("run: expected an object")
    c = run.get("c") or {}
    level = _int(c.get("level"), 0, len(LEVELS) - 1, "c.level")
    _int(c.get("period"), 0, len(PERIODS) - 1, "c.period")
    count = _int(c.get("count"), 2, 5, "c.count")
    if run.get("method") not in engine.PLANNERS:
        raise ValueError("method: unknown planner")
    _num(run.get("t"), 0, 24 * 60, "t")
    Z, N, E = 6, len(NODES), len(ROADS)
    for key in ("initial", "target"):
        v = run.get(key)
        if not isinstance(v, list) or len(v) != Z:
            raise ValueError(f"{key}: expected {Z} numbers")
        for x in v:
            _int(x, 0, 10_000, key)
    if sum(run["initial"]) != LEVELS[level].total:
        raise ValueError("initial: does not match the fleet size of the scenario")
    closed = run.get("closed")
    if not isinstance(closed, list) or len(set(closed)) != len(closed):
        raise ValueError("closed: expected a list of roads without repeats")
    for e in closed:
        _int(e, 0, E - 1, "closed")
    vans = run.get("vans")
    if not isinstance(vans, list) or len(vans) != count:
        raise ValueError("vans: the number of vans does not match the scenario")
    for v in vans:
        if not isinstance(v, dict):
            raise ValueError("vans: expected an object")
        _int(v.get("home"), 0, N - 1, "van.home")
        if not isinstance(v.get("stuck"), bool):
            raise ValueError("van.stuck: expected true/false")
        for j in v.get("jobs") or []:
            _int(j.get("z"), 0, Z - 1, "job.z")
            _int(j.get("q"), -CAP, CAP, "job.q")
        for s in v.get("visits") or []:
            _int(s.get("z"), 0, Z - 1, "visit.z")
            _int(s.get("q"), -CAP, CAP, "visit.q")
            _num(s.get("at"), 0, 24 * 60, "visit.at")
        for leg in v.get("legs") or []:
            _int(leg.get("edge"), 0, E - 1, "leg.edge")
            _int(leg.get("a"), 0, N - 1, "leg.a")
            _int(leg.get("b"), 0, N - 1, "leg.b")
            _num(leg.get("start"), 0, 24 * 60, "leg.start")
            _num(leg.get("end"), 0, 24 * 60, "leg.end")
            _int(leg.get("job"), 0, 10_000, "leg.job")
        if not all(isinstance(v.get(k), list) for k in ("jobs", "visits", "legs")) or len(v["visits"]) > len(v["jobs"]):
            raise ValueError("van: jobs/visits/legs are broken")
    log = run.get("log")
    if not isinstance(log, list) or len(log) > 500:
        raise ValueError("log: expected a list (up to 500 entries)")
    return {**run, "window": LEVELS[level].window}          # the deadline comes from the scenario, not the client


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def log_message(self, fmt, *args):
        if self.path.startswith("/api/"):
            super().log_message(fmt, *args)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def send_json(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            raise ValueError("request body is empty or too large")
        data = json.loads(self.rfile.read(n).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        return data

    def do_GET(self):
        path = urlparse(self.path).path
        if not path.startswith("/api/"):
            if not DIST.exists():
                return self.send_json(404, {"error": "the frontend is not built: npm run build (or npm run dev)"})
            return super().do_GET()
        try:
            if path == "/api/health":
                return self.send_json(200, {"ok": True, "version": VERSION,
                                            "planners": [{"id": m, "name": engine.NAMES[m]} for m in engine.PLANNERS],
                                            "levels": len(LEVELS), "periods": len(PERIODS), "roads": len(ROADS)})
            if path == "/api/instances":
                d = ROOT / "bench" / "instances"
                return self.send_json(200, sorted(p.stem for p in d.glob("*.json")))
            if path.startswith("/api/instances/"):
                name = path.rsplit("/", 1)[-1]
                p = ROOT / "bench" / "instances" / f"{name}.json"
                if not name.replace("_", "").isalnum() or not p.exists():
                    return self.send_json(404, {"error": "no such instance"})
                return self.send_json(200, json.loads(p.read_text()))
            if path == "/api/shared/cases":                              # Benchmark tab: the shared benchmark
                return self.send_json(200, shared_bench.case_index())
            if path.startswith("/api/shared/cases/"):
                return self.send_json(200, shared_bench.load_case_by_id(path.rsplit("/", 1)[-1]))
            if path == "/api/benchmark":
                p = ROOT / "results" / "benchmark.json"
                if not p.exists():
                    return self.send_json(404, {"error": "run first: python3 -m backend.bench table"})
                return self.send_json(200, json.loads(p.read_text()))
            return self.send_json(404, {"error": "no such method"})
        except (KeyError, ValueError, TypeError) as exc:
            return self.send_json(400, {"error": str(exc)})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            data = self.body()
            if path == "/api/plan":
                return self.send_json(200, engine.create_run(_int(data.get("level"), 0, len(LEVELS) - 1, "level"),
                                                             _int(data.get("period"), 0, len(PERIODS) - 1, "period"),
                                                             _int(data.get("count"), 2, 5, "count"),
                                                             str(data.get("method", "greedy"))))
            if path == "/api/shared/solve":                              # Benchmark tab: solve + their referee
                method = str(data.get("method", "ants"))
                if method not in engine.PLANNERS:
                    raise ValueError("method: unknown planner")
                return self.send_json(200, shared_bench.solve_for_ui(str(data.get("id", "")), method))
            if path == "/api/fleet":                                     # extra: how many vans are needed
                return self.send_json(200, engine.fleet_advice(_int(data.get("level"), 0, len(LEVELS) - 1, "level"),
                                                               _int(data.get("period"), 0, len(PERIODS) - 1, "period")))
            if path == "/api/replan":
                run = validate_run(data.get("run"))
                edge = _int(data.get("edge"), 0, len(ROADS) - 1, "edge")
                return self.send_json(200, engine.replan(run, edge))
            if path == "/api/solve":
                inst, method = data["instance"], str(data.get("method", "ants"))
                if shared_bench.is_shared_case(inst):                 # the hackathon's shared benchmark (v2)
                    res = shared_bench.solve_case(inst, method)
                    return self.send_json(200, {k: res[k] for k in ("case_id", "method", "solution", "final", "log", "ms")})
                res = bench.solve(inst, method)
                res.pop("_run", None)
                return self.send_json(200, res)
            if path == "/api/evaluate":
                return self.send_json(200, bench.evaluate(data["instance"], data["plan"]))
            return self.send_json(404, {"error": "no such method"})
        except (KeyError, ValueError, TypeError, IndexError, json.JSONDecodeError) as exc:
            return self.send_json(400, {"error": str(exc) or exc.__class__.__name__})


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m backend.server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args(argv)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"Lunar Shift backend: http://{a.host}:{a.port}  (API: /api/health)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
