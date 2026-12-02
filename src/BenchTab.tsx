// Benchmark tab: the hackathon's shared benchmark (benchmarks_v2, made by another team).
// Every case has its own city; we plan at minute 0, road closures arrive in real time, the vans
// re-plan, and the benchmark's own referee checks the result.  Same pixel style as the city map.
import { useEffect, useMemo, useState } from "react";
import { colors, reduceMotion, useSmoothTime } from "./CityMap";
import { PixelLoader, PLANNER_HINTS } from "./Loader";
import { sharedCases, sharedSolve, type Planner, type SharedMeta, type SharedSolve, type SharedVan } from "./api";

const TICK = 700;
const GROUPS: [string, string][] = [["easy", "Easy · 8 nodes"], ["medium", "Medium · 24 nodes"],
  ["hard", "Hard · 64 nodes"], ["edge", "Control cases"]];
const PERIODS: [string, string][] = [["morning", "Morning"], ["daytime", "Day"], ["evening", "Evening"], ["night", "Night"]];
const fmt = (x: number) => x.toLocaleString("en-US", { maximumFractionDigits: 2 });
const mins = (x: number | null | undefined) => (x === null || x === undefined ? "—" : fmt(x));

type Pt = { x: number; y: number };

// Grid coordinates from the case (km) -> SVG; cases without coordinates are laid out on a circle.
function layout(r: SharedSolve) {
  const nodes = r.case.nodes;
  const has = nodes.every(n => typeof n.x_km === "number" && typeof n.y_km === "number");
  const raw: Record<string, Pt> = {};
  nodes.forEach((n, i) => {
    raw[n.id] = has ? { x: n.x_km!, y: n.y_km! }
      : { x: Math.cos((2 * Math.PI * i) / nodes.length), y: Math.sin((2 * Math.PI * i) / nodes.length) };
  });
  const xs = Object.values(raw).map(p => p.x), ys = Object.values(raw).map(p => p.y);
  const w = Math.max(...xs) - Math.min(...xs) || 1, h = Math.max(...ys) - Math.min(...ys) || 1;
  const W = 700, H = Math.round(Math.min(620, Math.max(280, (W * h) / w))), pad = 46;
  const s = Math.min((W - 2 * pad) / w, (H - 2 * pad) / h);
  const ox = (W - w * s) / 2 - Math.min(...xs) * s, oy = (H - h * s) / 2 - Math.min(...ys) * s;
  const pos: Record<string, Pt> = {};
  for (const id in raw) pos[id] = { x: Math.round(ox + raw[id].x * s), y: Math.round(oy + raw[id].y * s) };
  return { W, H, pos };
}

function vanAt(v: SharedVan, start: Pt, at: (i: number) => Pt, t: number) {
  let p = start, dir = 1, moving = false;
  for (const l of v.legs) {
    if (l.start > t) break;
    const a = at(l.a), b = at(l.b);
    if (b.x !== a.x) dir = b.x < a.x ? -1 : 1;
    if (t < l.end) {
      const f = (t - l.start) / Math.max(l.end - l.start, 1e-9);
      return { p: { x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f }, dir, moving: true };
    }
    p = b;
  }
  return { p, dir, moving };
}

function BenchMap({ r, t, playing, epoch, van, onVan }:
  { r: SharedSolve; t: number; playing: boolean; epoch: number; van: number; onVan: (i: number) => void }) {
  const { vt, animating } = useSmoothTime(t, playing, TICK, epoch);
  const live = animating && !reduceMotion;
  const { W, H, pos } = useMemo(() => layout(r), [r]);
  const at = (i: number) => pos[r.node_ids[i]];
  const c = r.case;
  const edges = c.edges;
  const roads = useMemo(() => {                       // two directions -> one road on the map
    const seen = new Map<string, number[]>();
    edges.forEach((e, i) => {
      const k = [e.from, e.to].sort().join("|");
      seen.set(k, [...(seen.get(k) || []), i]);
    });
    return [...seen.values()];
  }, [edges]);
  const closedAt = new Map<string, number>();
  c.events.forEach(ev => ev.edge_ids.forEach(id => closedAt.set(id, Math.min(closedAt.get(id) ?? Infinity, ev.at_minute))));
  const isClosed = (i: number) => (closedAt.get(edges[i].id) ?? Infinity) <= vt;
  const seg = (a: Pt, b: Pt) => `M${a.x} ${a.y}L${b.x} ${b.y}`;
  const stock = r.initial.slice();
  r.vans.forEach(v => v.visits.forEach(s => { if (s.at <= t) stock[s.z] -= s.q; }));
  const many = c.stations.length > 24;
  const stationNode = new Set(c.stations.map(s => s.node_id));
  return <div className="map-scroll"><svg className={live ? "map live" : "map"} viewBox={`0 0 ${W} ${H}`}
    role="img" aria-label={`Benchmark city ${c.id}: stations, roads, closures and trucks`}>
    <defs>
      <pattern id="bgrid" width="20" height="20" patternUnits="userSpaceOnUse">
        <rect width="20" height="20" fill="var(--map-bg,#1b2031)" />
        <path d="M20 0H0V20" fill="none" stroke="#282e40" />
        <rect x="3" y="3" width="2" height="2" fill="#32374a" />
      </pattern>
    </defs>
    <rect width={W} height={H} fill="url(#bgrid)" />
    {roads.map(ids => {
      const e = edges[ids[0]], d = seg(pos[e.from], pos[e.to]);
      return <g key={ids.join("-")}>
        <path d={d} stroke="#111521" strokeWidth="10" />
        <path d={d} stroke="#50566d" strokeWidth="6" />
        <path d={d} stroke="#a3a3b6" strokeWidth="1" strokeDasharray="4 7" />
      </g>;
    })}
    {r.vans.map((v, i) => <g key={i} opacity={i === van ? 1 : .65}>
      {v.legs.filter(l => l.end > vt).map((l, j) => {
        const a = l.start < vt ? vanAt(v, at(l.a), at, vt).p : at(l.a);
        return <path key={j} d={seg(a, at(l.b))} className={i === van ? undefined : "march"} stroke={colors[i % colors.length]}
          strokeWidth={i === van ? 3.5 : 2.5} strokeDasharray={i === van ? undefined : "5 4"} />;
      })}
    </g>)}
    {roads.filter(ids => ids.some(isClosed)).map(ids => {
      const e = edges[ids[0]], a = pos[e.from], b = pos[e.to];
      return <g key={`x${ids.join("-")}`}>
        <path d={seg(a, b)} stroke="#ff889a" strokeWidth="3" strokeDasharray="7 5" />
        <g className="closed-mark" transform={`translate(${(a.x + b.x) / 2} ${(a.y + b.y) / 2})`}>
          <rect x="-8" y="-8" width="16" height="16" fill="#5c2d40" />
          <path d="M-4-4l8 8m0-8l-8 8" stroke="#ffb6bf" strokeWidth="2" />
        </g>
      </g>;
    })}
    {c.nodes.filter(n => !stationNode.has(n.id)).map(n =>
      <rect key={n.id} x={pos[n.id].x - 3} y={pos[n.id].y - 3} width="6" height="6" fill="#ccc5d8" pointerEvents="none" />)}
    {c.stations.map((st, z) => {
      const p = pos[st.node_id], d = stock[z] - st.target;
      const fill = d > 0 ? colors[0] : d < 0 ? colors[2] : "#c2c1cf";
      const roof = { residential: "#9989a3", transit: "#b4f3de", business: "#777ca7", leisure: "#98c7a1" }[st.kind || ""] || "#9989a3";
      return <g key={st.id} transform={`translate(${p.x} ${p.y})`} pointerEvents="none">
        <g shapeRendering="crispEdges">
          <rect x="-7" y="-9" width="14" height="13" fill="#555a76" />
          <rect x="-8" y="-12" width="16" height="4" fill={roof} />
          <path d="M-4 -5h3v3h-3zM2 -5h3v3H2z" fill="#f2dbab" />
        </g>
        <text className="map-num" y={many ? 15 : 17} fill={fill} style={many ? { fontSize: 9 } : undefined}>
          {many ? (d > 0 ? `+${d}` : d) : `${stock[z]}/${st.target}`}
        </text>
        {!many && <text className="map-num" y="29" fill="#9b9ab0" style={{ fontSize: 9 }}>{st.id}</text>}
      </g>;
    })}
    {r.vans.map((v, i) => {
      const start = pos[c.trucks[i].start_node_id];
      const { p, dir, moving } = vanAt(v, start, at, vt);
      const go = moving && live, bob = go ? Math.floor(vt * 4) % 2 : 0, spin = Math.floor(vt * 8) % 2, rear = dir < 0 ? 13 : -13;
      return <g key={i} transform={`translate(${Math.round(p.x)} ${Math.round(p.y) - 3})`} className="hit" onClick={() => onVan(i)}>
        <title>Select {v.truck}</title>
        {go && [0, 1, 2].map(k => {
          const age = (vt * 2.5 + k / 3) % 1, s = age < .5 ? 2 : 3;
          return <rect key={k} x={rear - dir * Math.round(age * 9) - 1} y={Math.round(3 - age * 7) - bob}
            width={s} height={s} fill="#8d8aa6" opacity={.55 * (1 - age)} shapeRendering="crispEdges" />;
        })}
        <g shapeRendering="crispEdges" transform={`translate(0 ${-bob})${dir < 0 ? " scale(-1 1)" : ""}`}>
          <path d="M-13-6H2v3h6l4 5v5h-25z" fill={colors[i % colors.length]} stroke="#151726" strokeWidth="2" />
          <path d="M3-1h4l2 3H3z" fill="#35374f" />
          <path d="M-10 5h5v4h-5zM5 5h5v4H5z" fill="#10131d" />
          {go && <path d={spin ? "M-8 6h1v1h-1zM7 6h1v1H7z" : "M-8 7h1v1h-1zM7 7h1v1H7z"} fill="#6b6f88" />}
        </g>
        <text className="map-num" y="-10" fill={colors[i % colors.length]}>V{i + 1}</text>
      </g>;
    })}
  </svg></div>;
}

export default function BenchmarkTab({ online, names }: { online: boolean; names: Record<Planner, string> }) {
  const [cases, setCases] = useState<SharedMeta[] | null>(null);
  const [group, setGroup] = useState("hard"), [period, setPeriod] = useState("morning");
  const [caseId, setCaseId] = useState("hard_morning_s11"), [method, setMethod] = useState<Planner>("ants");
  const [res, setRes] = useState<SharedSolve | null>(null), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const [t, setT] = useState(0), [playing, setPlaying] = useState(false), [epoch, setEpoch] = useState(0), [van, setVan] = useState(0);

  useEffect(() => { if (online) sharedCases().then(setCases).catch(e => setError(String(e.message || e))); }, [online]);
  const list = (cases || []).filter(c => c.difficulty === group && (group === "edge" || c.period === period));
  useEffect(() => {                                     // keep the picked case inside the filter
    if (list.length && !list.some(c => c.id === caseId)) setCaseId(list[0].id);
  }, [group, period, cases]);                           // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!online || !caseId) return;
    let alive = true;
    setBusy(true); setError(""); setPlaying(false);
    sharedSolve(caseId, method).then(r => {
      if (!alive) return;
      setRes(r); setT(0); setVan(0); setEpoch(e => e + 1);
    }).catch(e => { if (alive) setError(String(e.message || e)); }).finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [online, caseId, method]);
  const limit = res ? Math.ceil(res.final.time ?? 0) : 0;
  useEffect(() => {
    if (!playing) return;
    if (t >= limit) { setPlaying(false); return; }
    const id = window.setTimeout(() => setT(x => Math.min(limit, x + 1)), TICK);
    return () => window.clearTimeout(id);
  }, [playing, t, limit]);

  if (!online) return <section className="panel compare"><div className="inner">
    <p className="muted">The Benchmark tab needs the backend: run <b>npm run backend</b> and reload the page.</p></div></section>;

  const c = res?.case, v = res?.vans[van], ref = res?.referee;
  const cargo = v ? v.visits.filter(s => s.at <= t).reduce((n, s) => n + s.q, 0) : 0;
  const required = res ? res.initial.reduce((n, x, i) => n + Math.max(0, res.target[i] - x), 0) : 0;
  const left = res ? res.target.reduce((n, y, i) => {
    let x = res.initial[i];
    res.vans.forEach(w => w.visits.forEach(s => { if (s.at <= t && s.z === i) x -= s.q; }));
    return n + Math.max(0, y - x);
  }, 0) : 0;
  const events = res ? [...res.log.map(e => ({ at: e.at, text: e.text })),
    ...res.vans.flatMap((w, i) => w.visits.filter(s => s.at <= t).map(s => ({
      at: s.at, text: `V${i + 1} · ${res.case.stations[s.z].id}: ${s.q > 0 ? "picked up" : "dropped off"} ${Math.abs(s.q)} pcs`,
    })))].filter(e => e.at <= t).sort((a, b) => b.at - a.at) : [];

  return <>
    <section className="tools" aria-label="Benchmark case">
      <label>Benchmark group<select value={group} onChange={e => setGroup(e.target.value)}>
        {GROUPS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
      {group !== "edge" && <label>Period<select value={period} onChange={e => setPeriod(e.target.value)}>
        {PERIODS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>}
      <label>Case<select value={caseId} onChange={e => setCaseId(e.target.value)}>
        {list.map(x => <option key={x.id} value={x.id}>{x.id}</option>)}</select></label>
      <label>Planner<select value={method} onChange={e => setMethod(e.target.value as Planner)}>
        {(Object.keys(names) as Planner[]).map(m => <option key={m} value={m}>{names[m]}</option>)}</select></label>
      <div className="actions">
        <button className="primary" disabled={!res || busy || t >= limit} onClick={() => setPlaying(!playing)}>
          {playing ? "Ⅱ Pause" : t === 0 ? "▶ Start" : "▶ Resume"}</button>
        <button disabled={!res || busy || t >= limit} onClick={() => { setPlaying(false); setT(x => Math.min(limit, x + 1)); }}>+1 min</button>
        <button disabled={!res || busy} onClick={() => { setPlaying(false); setT(0); setEpoch(e => e + 1); }}>↺ Reset</button>
      </div>
    </section>

    <section className="stats">
      {[
        ["City", c ? `${c.nodes.length}` : "—", "nodes", c ? `${c.stations.length} stations · ${c.trucks.length} trucks` : "loading…"],
        ["Left to deliver", res ? left : "—", "pcs", res ? `of ${required} at minute ${t}` : ""],
        ["Total distance", res ? fmt(res.final.km) : "—", "km", "after real-time closures"],
        ["Makespan", res ? mins(res.final.time) : "—", "min", c ? `deadline ${c.deadline_minutes} min` : ""],
      ].map(([label, num, unit, hint]) => <article key={String(label)}>
        <span>{label}</span><strong>{num} <i>{unit}</i></strong><small>{hint}</small>
        {label === "Left to deliver" && res && <progress aria-label="Delivery progress" value={required - left} max={required || 1} />}
      </article>)}
    </section>

    <div className="layout">
      <section className="panel">
        <div className="panel-head"><div><small>05 / SHARED BENCHMARK</small><h2>{c ? c.id : "Benchmark city"}</h2></div>
          <span className={`tag ${ref && !ref.complete ? "warn" : ""}`}>
            {busy ? "Solving…" : error ? "Error" : ref ? (ref.complete ? "✓ Referee: complete" : "✗ Referee: incomplete") : "No referee"}</span></div>
        <div className="map-wrap">
          {res ? <BenchMap r={res} t={t} playing={playing} epoch={epoch} van={van} onVan={setVan} />
            : !busy && error && <div className="inner"><p className="muted">{error}</p></div>}
          {(busy || (!res && !error)) && <PixelLoader overlay={!!res} label={`Solving ${caseId} with ${names[method]}`}
            hints={["Reading the city graph…", PLANNER_HINTS[method], "Routing every van along the roads…",
              "Replaying the road closures in real time…", "Asking the benchmark's referee…"]} />}
        </div>
        <div className="legend"><span>now / target</span><b>+ pick up</b><i>− drop off</i><span>× closed (in real time)</span></div>
        <div className="event-box"><small>BENCHMARK REFEREE</small>
          <p>{ref ? (ref.error ? `Referee error: ${ref.error}`
            : `benchmarks_v2/benchmark.py replayed our routes: ${ref.complete ? "complete" : "incomplete"}, ${mins(ref.makespan_minutes)} min, ${mins(ref.distance_km)} km, unmet ${ref.unmet_target ?? "—"}.`)
            : "The referee checks capacity, stock, the paths and every road closure."}
            {c && c.events.length > 0 && ` Closures: ${c.events.map(e => `${e.edge_ids.join(" + ")} at ${e.at_minute} min`).join("; ")}.`}</p>
        </div>
      </section>

      <section className="panel">
        <div className="panel-head"><div><small>02 / FLEET</small><h2>Route sheet</h2></div></div>
        <div className="inner"><div className="vans">
          {res?.vans.map((w, i) => <button key={i} aria-pressed={van === i} onClick={() => setVan(i)}
            style={{ color: colors[i % colors.length], borderColor: van === i ? colors[i % colors.length] : undefined }}>V{i + 1}</button>)}
        </div>
        {v && <>
          <div className="load"><span>Cargo V{van + 1} ({v.truck})</span><b>{cargo} / 10</b></div>
          <div className="cells" aria-hidden="true">{Array.from({ length: 10 }, (_, i) =>
            <i key={i} style={{ background: i < cargo ? colors[van % colors.length] : undefined }} />)}</div>
          <ol className="stops">{v.jobs.map((j, k) => {
            const visit = v.visits[k];
            return <li key={k}>
              <div><b>{visit && visit.at <= t ? "✓ " : ""}{res!.case.stations[j.z].id}</b><time>{visit ? `${fmt(visit.at)} min` : "—"}</time></div>
              <strong className={j.q > 0 ? "mint" : "amber"}>{j.q > 0 ? "Pick up" : "Drop off"} {Math.abs(j.q)} pcs</strong>
            </li>;
          })}{!v.jobs.length && <li>Reserve truck. No assignments.</li>}</ol>
        </>}
        </div>
      </section>
    </div>

    <section className="panel journal"><div className="panel-head"><div><small>03 / SHIFT LOG</small><h2>Benchmark log</h2></div>
      {res && <span className="tag">{names[res.method]} · {fmt(res.ms)} ms</span>}</div>
      <div className="log" aria-live="polite">{events.map((e, i) => <p key={`${e.at}-${i}`}><time>{fmt(e.at)} min</time>{e.text}</p>)}</div>
    </section>
  </>;
}
