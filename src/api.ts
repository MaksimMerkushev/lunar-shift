// Client of the Python backend (backend/server.py).  Without the backend the app keeps working on
// the local model (src/model.ts) and the header shows LOCAL DEMO.
import type { Config, Method, Run } from "./model";

export type Planner = Method | "balanced" | "tabu" | "genetic" | "ants";
export type BenchRow = { method: Planner; km: number; time: number | null; left: number; ms?: number };
export type AnyRun = Omit<Run, "method" | "bench"> & {
  method: Planner; bench: BenchRow[]; bound?: number; window?: number;
};
export type PlannerInfo = { id: Planner; name: string };

const TIMEOUT_MS = 10000;

async function call<T>(path: string, body?: unknown): Promise<T> {
  const ctl = new AbortController();
  const timer = window.setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const init: RequestInit = body === undefined ? { signal: ctl.signal } : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: ctl.signal,
    };
    const res = await fetch(`api/${path}`, init);
    const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
    if (!res.ok || data.error) throw new Error(data.error ?? `HTTP ${res.status}`);
    return data as T;
  } finally {
    window.clearTimeout(timer);
  }
}

export const health = () => call<{ ok: boolean; planners: PlannerInfo[] }>("health");
export const plan = (c: Config, method: Planner) => call<AnyRun>("plan", { ...c, method });
export const replan = (run: AnyRun, edge: number) => call<AnyRun>("replan", { run, edge });

// Extra: how many vans are needed for a scenario (every planner with 2-5 vans).
export type FleetRow = { count: number; method: Planner; km: number; time: number | null; late: number | null;
  on_time: boolean; van_minutes: number };
export type FleetAdvice = { level: number; period: number; window: number; deadline: number; rows: FleetRow[];
  recommended: { count: number; on_time: boolean; start_earlier: number | null } };
export const fleet = (level: number, period: number) => call<FleetAdvice>("fleet", { level, period });

// The shared benchmark of the hackathon (benchmarks_v2): case list, our plan and their referee's verdict.
export type SharedMeta = { id: string; difficulty: string; period: string; stations: number; trucks: number; closures: number };
export type SharedCase = {
  id: string; difficulty: string; period: string; deadline_minutes: number;
  nodes: { id: string; x_km?: number; y_km?: number }[];
  edges: { id: string; from: string; to: string; distance_km: number }[];
  stations: { id: string; node_id: string; kind?: string; available: number; target: number }[];
  trucks: { id: string; start_node_id: string }[];
  events: { at_minute: number; edge_ids: string[] }[];
};
export type SharedLeg = { edge: number; a: number; b: number; start: number; end: number; job: number };
export type SharedVan = { truck: string; legs: SharedLeg[]; jobs: { z: number; q: number }[];
  visits: { z: number; q: number; at: number }[] };
export type SharedSolve = {
  case: SharedCase; method: Planner; node_ids: string[]; vans: SharedVan[]; initial: number[]; target: number[];
  final: { km: number; time: number | null; unresolved: number; late: number | null };
  log: { at: number; text: string }[]; ms: number;
  referee: { complete: boolean; unmet_target?: number; makespan_minutes?: number; distance_km?: number; error?: string } | null;
};
export const sharedCases = () => call<SharedMeta[]>("shared/cases");
export const sharedSolve = (id: string, method: Planner) => call<SharedSolve>("shared/solve", { id, method });
