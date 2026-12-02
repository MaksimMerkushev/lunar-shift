export const CAP = 10;
export const SEED = 42;
export const STEPS = 240;
export type Method = "greedy" | "anneal";
export type Config = { level: number; period: number; count: number };

const node = (name: string, x: number, y: number) => ({ name, x, y });
export const nodes = [
  node("Tech Park", 80, 80),       node("Dormitories", 620, 80),
  node("Park", 80, 252),           node("South Quarter", 620, 252),
  node("Station", 202, 168),        node("Market", 504, 168),
  node("West Gate", 261, 80), node("East Gate", 431, 80),
  node("West Ramp", 261, 252),node("East Ramp", 431, 252),
];
const road = (a: number, b: number, km: number, min: number, main: boolean, name: string) =>
  ({ a, b, km, min, main, name });
export const roads = [
  road(6,7,1,4,true,"Moon Bridge"),       road(0,6,1,4,true,"Engineers Street"),
  road(7,1,1,4,true,"University Street"),  road(2,8,.6,3,false,"Park Alley"),
  road(8,9,.7,3,true,"South Bridge"),      road(9,3,.7,3,false,"South Street"),
  road(6,4,.45,2,false,"Station Lane"),
  road(4,8,.5,2,false,"West Embankment"),
  road(7,5,.6,3,false,"Trade Ramp"), road(5,9,.5,3,false,"East Embankment"),
  road(0,2,1.4,7,false,"Science Boulevard"), road(1,3,1.5,7,false,"Residential Street"),
  road(5,1,.85,3,false,"Market Street"),road(0,4,.8,3,false,"Station Road"),
];

export const levels = [
  { name: "01 · Closed Bridge", total: 150, scale: 1, window: 20, vans: 2 },
  { name: "02 · City Hour", total: 180, scale: 2, window: 45, vans: 3 },
  { name: "03 · Full Fleet",   total: 200, scale: 3, window: 55, vans: 5 },
];
// d = initial stock minus target: positive means pick up.
export const periods = [
  { name: "Night → Morning",  end: 420,  traffic: 0,   d: [8,-8,6,-6,0,0] },
  { name: "Morning → Day",  end: 600,  traffic: .7,  d: [-7,7,-3,6,1,-4] },
  { name: "Day → Evening", end: 1020, traffic: .35, d: [6,3,-2,3,-8,-2] },
  { name: "Evening → Night", end: 1320, traffic: .85, d: [-4,5,3,4,-4,-4] },
];
const homes = [0,2,4,1,5];

export const clock = (n: number) =>
  `${String(Math.floor(n/60)%24).padStart(2,"0")}:${String(n%60).padStart(2,"0")}`;
export const minutes = (e: number, p: number) =>
  Math.round(roads[e].min * (1 + periods[p].traffic * (roads[e].main ? 1 : .25)));

const distance = (a: number, b: number) =>
  Math.hypot(nodes[a].x-nodes[b].x, nodes[a].y-nodes[b].y);
const rate = periods.map((_,p) =>
  Math.min(...roads.map((r,e) => minutes(e,p)/distance(r.a,r.b))));

// h = straight-line distance × a lower bound of minutes per map unit.
export function astar(a: number, b: number, p: number, closed: number[]): number[] | null {
  const open = new Set([a]);
  const g = nodes.map(() => Infinity), parent = nodes.map(() => -1);
  g[a] = 0;
  while (open.size) {
    let u = -1, best = Infinity;
    for (const x of open) {
      const f = g[x] + rate[p]*distance(x,b);
      if (f < best) { best = f; u = x; }
    }
    if (u === b) {
      const edges: number[] = [];
      while (u !== a) {
        const e = parent[u], r = roads[e];
        edges.push(e); u = r.a === u ? r.b : r.a;
      }
      return edges.reverse();
    }
    open.delete(u);
    roads.forEach((r,e) => {
      if (closed.includes(e)) return;
      const v = r.a === u ? r.b : r.b === u ? r.a : -1;
      if (v < 0) return;
      const next = g[u] + minutes(e,p);
      if (next < g[v]) { g[v] = next; parent[v] = e; open.add(v); }
    });
  }
  return null;
}

type Transfer = { a: number; b: number; q: number };
type Plan = Transfer[][];
type Cell = { km: number; min: number };
const cache = new Map<number, Cell[][]>();
function table(p: number) {
  const saved = cache.get(p);
  if (saved) return saved;
  const matrix = nodes.map((_,a) => nodes.map((__,b) => {
    const edges = astar(a,b,p,[]);
    if (!edges) throw Error("The base map must be connected");
    return {
      km: edges.reduce((n,e) => n + roads[e].km, 0),
      min: edges.reduce((n,e) => n + minutes(e,p), 0),
    };
  }));
  cache.set(p,matrix);
  return matrix;
}

function greedy(c: Config, imbalance: number[]): Plan {
  const m = table(c.period), d = [...imbalance];
  const plan: Plan = Array.from({length:c.count}, () => []);
  const pos = homes.slice(0,c.count), free = pos.map(() => 0);
  while (d.some(n => n > 0)) {
    let best: (Transfer & { v:number; late:number; score:number; finish:number }) | null = null;
    for (let v=0; v<c.count; v++) for (let a=0; a<d.length; a++) for (let b=0; b<d.length; b++) {
      if (d[a] <= 0 || d[b] >= 0) continue;
      const q = Math.min(CAP,d[a],-d[b]);
      const x = m[pos[v]][a], y = m[a][b];
      const finish = free[v] + x.min + y.min;
      const late = Math.max(0,finish-levels[c.level].window);
      const score = (x.km+y.km)/q;
      if (!best || late < best.late || (late === best.late &&
        (score < best.score || (score === best.score && finish < best.finish)))) {
        best = { v,a,b,q,late,score,finish };
      }
    }
    if (!best) break;
    const { v,a,b,q,finish } = best;
    plan[v].push({a,b,q}); pos[v] = b; free[v] = finish;
    d[a] -= q; d[b] += q;
  }
  return plan;
}

// Neighbour: move one transfer to another position, possibly to another van.
// The batch stays the same, so the scooter balance and the capacity are preserved.
function improve(c: Config, initial: Plan): Plan {
  const m = table(c.period);
  function cost(plan: Plan) {
    let km=0, longest=0;
    plan.forEach((jobs,v) => {
      let pos=homes[v], t=0;
      for (const j of jobs) {
        const x=m[pos][j.a], y=m[j.a][j.b];
        km+=x.km+y.km; t+=x.min+y.min; pos=j.b;
      }
      longest=Math.max(longest,t);
    });
    return km + 1000*Math.max(0,longest-levels[c.level].window);
  }
  let seed=SEED;
  const random = () => ((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
  const pick = (n:number) => Math.floor(random()*n);
  let cur=initial, value=cost(cur), best=cur, bestValue=value;
  for (let i=0; i<STEPS; i++) {
    const next=cur.map(list => [...list]);
    const nonempty=next.map((list,j) => list.length ? j : -1).filter(j => j>=0);
    if (!nonempty.length) break;
    const from=nonempty[pick(nonempty.length)], to=pick(next.length);
    const [job]=next[from].splice(pick(next[from].length),1);
    next[to].splice(pick(next[to].length+1),0,job);
    const candidate=cost(next), temp=4*Math.pow(.01,i/STEPS);
    if (candidate <= value || random() < Math.exp((value-candidate)/temp)) {
      cur=next; value=candidate;
      if (value < bestValue) { best=cur; bestValue=value; }
    }
  }
  return best;
}

type Stop = { z:number; q:number };
type Leg = { edge:number; a:number; b:number; start:number; end:number; job:number };
export type Van = {
  home:number; jobs:Stop[]; visits:(Stop & { at:number })[]; legs:Leg[]; stuck:boolean;
};

function schedule(v: Van, period: number, closed: number[], now: number): Van {
  const visits=v.visits.filter(s => s.at <= now);
  // Also keep the road that has been started but not finished yet.
  const legs=v.legs.filter(l => l.start < now);
  const last=legs.at(-1);
  let pos=last?.b ?? v.home, t=Math.max(now,last?.end ?? 0);
  for (let j=visits.length; j<v.jobs.length; j++) {
    const stop=v.jobs[j], path=astar(pos,stop.z,period,closed);
    if (path === null) return {...v,visits,legs,stuck:true};
    for (const edge of path) {
      const rd=roads[edge], to=rd.a===pos ? rd.b : rd.a;
      const end=t+minutes(edge,period);
      legs.push({edge,a:pos,b:to,start:t,end,job:j});
      pos=to; t=end;
    }
    visits.push({...stop,at:t});
  }
  return {...v,visits,legs,stuck:false};
}

function fleet(plan: Plan, period: number): Van[] {
  return plan.map((trips,i) => schedule({
    home:homes[i], stuck:false, legs:[], visits:[],
    jobs:trips.flatMap(x => [{z:x.a,q:x.q},{z:x.b,q:-x.q}]),
  },period,[],0));
}

export const vanKm = (v:Van) => v.legs.reduce((n,l) => n+roads[l.edge].km,0);
export const totalKm = (vs:Van[]) => vs.reduce((n,v) => n+vanKm(v),0);
export const finish = (v:Van) => Math.max(0,v.legs.at(-1)?.end ?? 0,v.visits.at(-1)?.at ?? 0);
export const horizon = (vs:Van[]) => Math.max(0,...vs.map(finish));
export const tmax = (vs:Van[]) => vs.some(v => v.stuck) ? null : horizon(vs);

export function stateAt(initial:number[], target:number[], vs:Van[], t:number) {
  const stock=[...initial];
  const cargo=vs.map(v => {
    let load=0;
    for (const s of v.visits) if (s.at <= t) { stock[s.z]-=s.q; load+=s.q; }
    return load;
  });
  const left=stock.reduce((n,s,i) => n+Math.max(0,target[i]-s),0);
  return {stock,cargo,left};
}
export function position(v:Van,t:number) {
  let pos=v.home;
  for (const l of v.legs) {
    if (t < l.start) break;
    if (t < l.end) {
      const f=(t-l.start)/(l.end-l.start), a=nodes[l.a], b=nodes[l.b];
      return {x:a.x+(b.x-a.x)*f, y:a.y+(b.y-a.y)*f};
    }
    pos=l.b;
  }
  return nodes[pos];
}

export function createRun(c:Config, method:Method="greedy") {
  const level=levels[c.level], extra=level.total-150;
  const initial=[35,22,27,23,19,24].map((n,i) =>
    n+Math.floor(extra/6)+Number(i<extra%6));
  const d=periods[c.period].d.map(n => n*level.scale);
  const target=initial.map((n,i) => n-d[i]);
  const baseline=greedy(c,d);
  const fleets={greedy:fleet(baseline,c.period), anneal:fleet(improve(c,baseline),c.period)};
  const bench=(["greedy","anneal"] as Method[]).map(key => ({
    method:key, km:totalKm(fleets[key]), time:tmax(fleets[key]),
    left:stateAt(initial,target,fleets[key],level.window).left,
  }));
  return {
    c,method,initial,target,bench,vans:fleets[method],t:0,
    closed:[] as number[], oldEdges:[] as number[],
    log:[{at:0,text:"Plan ready. All roads open."}],
  };
}
export type Run = ReturnType<typeof createRun>;

export function toggleRoad(r:Run, edge:number): Run {
  const opening=r.closed.includes(edge);
  const closed=opening ? r.closed.filter(e => e!==edge) : [...r.closed,edge];
  const vans=r.vans.map(v => schedule(v,r.c.period,closed,r.t));
  const oldEdges=[...new Set(r.vans.flatMap((v,i) => {
    const next=new Set(vans[i].legs.filter(l => l.end>r.t).map(l => l.edge));
    return v.legs.filter(l => l.end>r.t && !next.has(l.edge)).map(l => l.edge);
  }))];
  const label=(vs:Van[]) => tmax(vs)===null ? "no path" : `${tmax(vs)} min`;
  const text=`${roads[edge].name}: ${opening?"reopened":"closed"}. `+
    `Tmax: ${label(r.vans)} → ${label(vans)}.`;
  return {...r,closed,vans,oldEdges,log:[...r.log,{at:r.t,text}]};
}
