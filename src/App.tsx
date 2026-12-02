import { useEffect, useRef, useState } from "react";
import CityMap, { colors, PixelTitle } from "./CityMap";
import {
  CAP, SEED, STEPS, levels, periods, roads, nodes, createRun, toggleRoad,
  stateAt, totalKm, vanKm, horizon, tmax, finish, minutes, clock,
  type Run, type Config, type Method,
} from "./model";
import BenchmarkTab from "./BenchTab";
import { PixelLoader, PLANNER_HINTS } from "./Loader";
import { health, plan as planOnServer, replan as replanOnServer, fleet, type AnyRun, type FleetAdvice, type Planner } from "./api";

const names:Record<Planner,string>={greedy:"Greedy",balanced:"Greedy (balanced)",anneal:"Greedy + annealing",
  tabu:"Tabu search",genetic:"Genetic",ants:"Ant colony (ACO)"};
const ART=["moon","dawn","day","sunset"];   // picture of each period (night, morning, day, evening)
const LOCAL:Planner[]=["greedy","anneal"];
const isLocal=(m:Planner):m is Method=>LOCAL.includes(m);
const localRun=(c:Config,m:Planner)=>createRun(c,isLocal(m)?m:"greedy") as AnyRun;
const fmt=(x:number)=>x.toLocaleString("en-US",{maximumFractionDigits:2});
const initial:Config={level:0,period:0,count:2};
const TICK=700;                      // ms per simulated minute
// Scheduled road events of a scenario: in "01 · Closed Bridge" Moon Bridge (road 0) closes at minute 4.
const SCHEDULED:Record<number,{t:number;edge:number}>={0:{t:4,edge:0}};

function exportRun(r:AnyRun, online:boolean) {
  const level=levels[r.c.level], p=periods[r.c.period], start=p.end-level.window;
  const at=(n:number)=>clock(start+n);
  const s=stateAt(r.initial,r.target,r.vans,r.t);
  const data={
    source:online?"lunar-shift-backend":"local-teaching-scenario", scenario:level.name, period:p.name, strategy:names[r.method],
    start:at(0), now:at(r.t), deadline:clock(p.end), tmaxMin:tmax(r.vans),
    knownRouteKm:+totalKm(r.vans).toFixed(2), remainingNow:s.left,
    closedRoads:r.closed.map(e=>roads[e].name),
    zones:s.stock.map((value,i)=>({name:nodes[i].name,initial:r.initial[i],target:r.target[i],current:value})),
    vans:r.vans.map((v,i)=>({
      id:`V${i+1}`, capacity:CAP, currentCargo:s.cargo[i], noPath:v.stuck,
      route:v.jobs.map((j,k)=>({
        zone:nodes[j.z].name, action:j.q>0?"pickup":"dropoff", count:Math.abs(j.q),
        arrival:v.visits[k]?at(v.visits[k].at):null,
        path:v.legs.filter(l=>l.job===k).map(l=>({
          from:nodes[l.a].name,to:nodes[l.b].name,road:roads[l.edge].name,
          depart:at(l.start),arrive:at(l.end),minutes:l.end-l.start,km:roads[l.edge].km,
        })),
      })),
    })),
    events:r.log,
  };
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
  const a=document.createElement("a"); a.href=url; a.download="lunar-shift-routes.json";
  document.body.appendChild(a); a.click(); a.remove();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
}

// Extra functionality: the smallest fleet (2-5 vans) that finishes before the next slot starts.
function FleetSizing({r,onUse}:{r:AnyRun;onUse:(count:number)=>void}) {
  const [advice,setAdvice]=useState<FleetAdvice|null>(null), [error,setError]=useState("");
  useEffect(()=>{
    let alive=true; setAdvice(null); setError("");
    fleet(r.c.level,r.c.period).then(a=>{ if (alive) setAdvice(a); }).catch(e=>{ if (alive) setError(String(e.message||e)); });
    return ()=>{ alive=false; };
  },[r.c.level,r.c.period]);
  const deadline=clock(periods[r.c.period].end), rec=advice?.recommended;
  const best=advice?.rows.find(x=>x.count===rec?.count);
  return <section className="panel compare">
    <div className="panel-head"><div><small>04 / FLEET SIZING</small><h2>How many vans do we need?</h2></div>
      <span className="tag">{levels[r.c.level].window} MIN WINDOW</span></div>
    <div className="inner">
      <p>Every planner is run with 2, 3, 4 and 5 vans; the best plan of each fleet size is shown.
        Rebalancing has to end before the next slot starts at <b>{deadline}</b>.</p>
      {advice ? <>
        <div className="table-scroll"><table><thead><tr>
          <th>Vans</th><th>Best algorithm</th><th>Distance</th><th>Tmax</th><th>Before {deadline}</th><th>Van-minutes</th>
        </tr></thead><tbody>
          {advice.rows.map(x=><tr key={x.count} className={x.count===rec?.count?"best-plan":undefined}>
            <td>{x.count} × {CAP} seats</td><td>{names[x.method]}</td><td>{fmt(x.km)} km</td><td>{x.time} min</td>
            <td>{x.on_time?"✓ on time":`late by ${x.late} min`}</td><td>{fmt(x.van_minutes)} min</td>
          </tr>)}
        </tbody></table></div>
        <div className="comparison-result" aria-live="polite">
          <span>Recommendation:</span>
          <strong>{rec&&best&&(rec.on_time
            ? `${rec.count} vans — the smallest fleet that finishes before ${deadline} (${fmt(best.km)} km, ${best.time} min).`
            : `even 5 vans are late. The fastest plan uses ${rec.count} vans (${best.time} min): start rebalancing ${rec.start_earlier} min earlier.`)}</strong>
          {rec && rec.count!==r.c.count && <button onClick={()=>onUse(rec.count)}>Use {rec.count} vans</button>}
        </div>
      </> : error ? <p className="muted">Fleet sizing needs the backend: {error}</p>
        : <PixelLoader label="Trying 2, 3, 4 and 5 vans" hints={["Planning with 2 vans…", "Planning with 3 vans…",
          "Planning with 4 vans…", "Planning with 5 vans…", "Picking the smallest fleet that is on time…"]}/>}
    </div>
  </section>;
}

function Comparison({r}:{r:AnyRun}) {
  const window=levels[r.c.level].window;
  const key=(row:AnyRun["bench"][number])=>[row.time===null?Infinity:Math.max(0,row.time-window),+row.km.toFixed(9),row.time??Infinity];
  const best=r.bench.map(key).reduce((a,b)=>(a[0]-b[0]||a[1]-b[1]||a[2]-b[2])<=0?a:b);
  const isBest=(row:AnyRun["bench"][number])=>key(row).every((x,i)=>x===best[i]);
  const winners=r.bench.filter(isBest);
  return <section className="panel compare">
    <div className="panel-head"><div><small>03 / EXPERIMENT</small><h2>Strategy comparison</h2></div>
      <span className="tag">SEED {SEED}</span></div>
    <div className="inner">
      <p>Same initial stock, traffic and vans. Plans are compared here
        <b> before manual road closures</b>; the interactive experiment stays in the dispatch desk.</p>
      <div className="table-scroll"><table><thead><tr>
        <th>Strategy</th><th>Not delivered by deadline</th><th>Distance</th><th>Tmax</th>
      </tr></thead><tbody>
        <tr><td>No transfers</td><td>{r.initial.reduce((n,x,i)=>n+Math.max(0,r.target[i]-x),0)} pcs</td>
          <td>0 km</td><td>—</td></tr>
        {r.bench.map(row=><tr key={row.method} className={isBest(row)?"best-plan":undefined}><td>{names[row.method]}</td>
          <td>{row.left} pcs</td><td>{fmt(row.km)} km</td><td>{row.time} min</td></tr>)}
      </tbody></table></div>
      <div className="comparison-result" aria-live="polite">
        <span>{winners.length===r.bench.length?"Result:":"Best plan:"}</span>
        <strong>{winners.length===r.bench.length?"all algorithms give the same plan":winners.map(row=>names[row.method]).join(", ")}</strong>
        <small>on time first, then fewer km, then the earliest finish</small>
      </div>
      <div className="explain">
        <article><small>01 / A*</small><h3>How to get there?</h3>
          <p>The path minimises minutes in current traffic. Closed roads are excluded from the search.</p></article>
        <article><small>02 / GREEDY</small><h3>What to move?</h3>
          <p>Picks the trip by the deadline and the extra distance per delivered scooter.</p></article>
        <article><small>03 / ANNEALING</small><h3>Can we do better?</h3>
          <p>Over {STEPS} iterations annealing changes the order of trips and which van does them. The best plan found is kept.</p></article>
      </div>
      <p className="muted">In the control case the strategies may coincide. These are teaching inputs, not official benchmark results.
        {r.bound!==undefined && ` Lower bound on loaded distance (transportation problem): ${fmt(r.bound)} km.`}</p>
    </div>
  </section>;
}

export default function App() {
  const [r,setR]=useState<AnyRun>(()=>localRun(initial,"greedy"));
  // Backend (backend/server.py): more planners and full re-planning; without it — the local model.
  const [online,setOnline]=useState(false);
  const [planners,setPlanners]=useState<Planner[]>(LOCAL);
  const [pending,setPending]=useState<{c:Config;method:Planner}|null>(null);
  const request=useRef(0), busy=useRef(false);
  const [epoch,setEpoch]=useState(0);   // a new plan restarts the animation
  const [tab,setTab]=useState<"desk"|"compare"|"bench">("desk");
  const [playing,setPlaying]=useState(false);
  const [van,setVan]=useState(0), [edge,setEdge]=useState(0);
  const level=levels[r.c.level], p=periods[r.c.period], start=p.end-level.window;
  const at=(n:number)=>clock(start+n);
  const {stock,cargo,left}=stateAt(r.initial,r.target,r.vans,r.t);
  const required=r.initial.reduce((n,x,i)=>n+Math.max(0,r.target[i]-x),0);
  const last=tmax(r.vans), limit=Math.min(level.window,horizon(r.vans));
  const v=r.vans[van], closed=r.closed.includes(edge);
  const status=left===0?"Balance reached":last===null?"Unreachable zone":
    r.t>=level.window?"Time is up":last>level.window?"Plan exceeds deadline":
    playing?"Vans en route":r.t===0?"Plan ready":"Paused";
  const events=[...r.log,...r.vans.flatMap((x,i)=>x.visits.filter(s=>s.at<=r.t).map(s=>({
    at:s.at,text:`V${i+1} · ${nodes[s.z].name}: ${s.q>0?"loaded":"unloaded"} ${Math.abs(s.q)} pcs`,
  })))].sort((a,b)=>b.at-a.at);

  useEffect(()=>{
    if (!playing) return;
    if (r.t>=limit) { setPlaying(false); return; }
    const id=window.setTimeout(()=>setR(old=>({...old,t:Math.min(limit,old.t+1)})),TICK);
    return ()=>window.clearTimeout(id);
  },[playing,r.t,limit]);

  function goLocal() {
    setOnline(false); setPlanners(LOCAL); setPending(null);
  }

  function load(c:Config, method:Planner, useServer:boolean) {
    const id=++request.current;
    if (!useServer) { setPending(null); setR(localRun(c,method)); setEpoch(e=>e+1); return; }
    setPending({c,method});
    planOnServer(c,method).then(x=>{
      if (id===request.current) { setPending(null); setR(x); setEpoch(e=>e+1); }
    }).catch(()=>{
      if (id===request.current) { goLocal(); setR(localRun(c,method)); setEpoch(e=>e+1); }
    });
  }

  const latest=useRef(r); latest.current=r;
  useEffect(()=>{
    health().then(h=>{
      setOnline(true); setPlanners(h.planners.map(p=>p.id));
      const cur=latest.current;          // replace the local plan only if nothing happened yet
      if (cur.t===0 && cur.closed.length===0) load(cur.c,cur.method,true);
    }).catch(()=>{});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[]);

  function reset(c:Config=shown.c, method:Planner=shown.method) {
    setPlaying(false); setVan(0); setEdge(0); load(c,method,online);
  }

  function toggle(e:number=edge):boolean {
    if (!online) { setR(x=>toggleRoad(x as unknown as Run,e) as AnyRun); return true; }
    if (busy.current || pending) return false;
    busy.current=true;
    const id=request.current, sent=r;
    replanOnServer(sent,e).then(x=>{
      if (id===request.current) setR(cur=>({...x,t:Math.max(cur.t,x.t)}));
    }).catch(()=>{
      if (id===request.current) { goLocal(); setR(cur=>toggleRoad(cur as unknown as Run,e) as AnyRun); }
    }).finally(()=>{ busy.current=false; });
    return true;
  }

  // the scenario's own road event happens by itself when the clock reaches it (once per plan)
  const fired=useRef(-1);
  const scheduled=SCHEDULED[r.c.level];
  useEffect(()=>{
    if (!scheduled || fired.current===epoch || pending || r.t<scheduled.t) return;
    if (r.closed.includes(scheduled.edge)) { fired.current=epoch; return; }
    if (toggle(scheduled.edge)) { fired.current=epoch; setEdge(scheduled.edge); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[r.t,r.c.level,epoch,pending,r.closed]);

  const shown=pending ?? {c:r.c,method:r.method};

  return <div className={`shift shift-${shown.c.period}`}>
    <header className="top"><div className="top-in">
      <div className="brand"><b aria-hidden="true">▦</b><div>SCOOTER<span>FLOW</span><small>INNOPOLIS / AI LAB</small></div></div>
      <nav aria-label="Sections">
        <button aria-pressed={tab==="desk"} onClick={()=>setTab("desk")}>Dispatch</button>
        <button aria-pressed={tab==="compare"} onClick={()=>{setPlaying(false);setTab("compare");}}>Comparison</button>
        <button aria-pressed={tab==="bench"} onClick={()=>{setPlaying(false);setTab("bench");}}>Benchmark</button>
      </nav>
      <span className="local">{online?"● BACKEND":"● LOCAL DEMO"}</span>
    </div></header>

    <main>
      <section className="hero"><div>
        <small>OPERATOR ROOM / WORKING DAY</small><PixelTitle/>
        <p>Rebalance the scooters before the next time slot starts.</p>
      </div>
      <img className="moon" src={`${import.meta.env.BASE_URL}${ART[shown.c.period]}.svg`} alt="" />
      <div className="clock"><small>CITY TIME</small><strong>{at(r.t)}</strong><span>deadline {clock(p.end)}</span></div>
      </section>

      {tab!=="bench" && <section className="tools" aria-label="Shift settings">
        <label>Scenario<select value={shown.c.level} onChange={e=>{
          const n=Number(e.target.value);reset({...shown.c,level:n,count:levels[n].vans},shown.method);
        }}>{levels.map((l,i)=><option key={i} value={i}>{l.name}</option>)}</select></label>
        <label>Period<select value={shown.c.period} onChange={e=>reset({...shown.c,period:+e.target.value},shown.method)}>
          {periods.map((x,i)=><option key={i} value={i}>{x.name}</option>)}</select></label>
        <label>Vans<select value={shown.c.count} onChange={e=>reset({...shown.c,count:+e.target.value},shown.method)}>
          {[2,3,4,5].map(n=><option key={n} value={n}>{n} × {CAP} seats</option>)}</select></label>
        <label>Planner<select value={shown.method} onChange={e=>reset(shown.c,e.target.value as Planner)}>
          {planners.map(m=><option key={m} value={m}>{names[m]}</option>)}
        </select></label>
        {tab==="desk" && <div className="actions">
          <button className="primary" disabled={r.t>=limit||pending!==null} onClick={()=>setPlaying(!playing)}>
            {playing?"Ⅱ Pause":r.t===0?"▶ Start":"▶ Resume"}</button>
          <button disabled={r.t>=limit||pending!==null} onClick={()=>{setPlaying(false);setR(x=>({...x,t:Math.min(limit,x.t+1)}));}}>+1 min</button>
          <button onClick={()=>reset()} title="Start the shift over">↺ Reset</button>
        </div>}
      </section>}

      {tab==="bench" ? <BenchmarkTab online={online} names={names}/> : tab==="compare" ? <><Comparison r={r}/>
        {online && <FleetSizing r={r} onUse={n=>reset({...shown.c,count:n},shown.method)}/>}</> : <>
        <section className="stats">
          {[
            ["Fleet",level.total,"pcs","in zones and vans"],
            ["Left to deliver",left,"pcs","to target stock"],
            [last===null?"Known part of route":"Plan distance",fmt(totalKm(r.vans)),"km","total over all vans"],
            ["Planned Tmax",last??"—","min","last van finishes"],
          ].map(([label,num,unit,hint])=><article key={String(label)}>
            <span>{label}</span><strong>{num} <i>{unit}</i></strong><small>{hint}</small>
            {label==="Left to deliver" && <progress aria-label="Delivery progress" title={`${required-left} / ${required} delivered`}
              value={required-left} max={required||1}/>}
          </article>)}
        </section>

        <div className="layout">
          <section className="panel">
            <div className="panel-head"><div><small>01 / CITY GRID</small><h2>City map</h2></div>
              <span className={`tag ${last===null || last>level.window?"warn":""}`}>{status}</span></div>
            <div className="map-wrap">
              <CityMap r={r as unknown as Run} stock={stock} van={van} edge={edge} onVan={setVan} onEdge={setEdge}
                playing={playing} tick={TICK} epoch={epoch}/>
              {pending && <PixelLoader overlay label={`Building the plan with ${names[pending.method]}`}
                hints={[PLANNER_HINTS[pending.method], "Routing every van along the roads…", "Counting scooters on board…"]}/>}
            </div>
            <div className="legend"><span>now / target</span><b>+ pick up</b><i>− deliver</i><span>× closed</span></div>
            <div className="event-box"><small>ROAD EVENT</small>
              <p>Pick a road section on the map or in the list.
                {scheduled && ` In this scenario ${roads[scheduled.edge].name} closes by itself at ${at(scheduled.t)}.`}</p>
              <div className="road-row"><select aria-label="Road section" value={edge} onChange={e=>setEdge(+e.target.value)}>
                {roads.map((rd,i)=><option key={i} value={i}>{rd.name} · {minutes(i,r.c.period)} min
                  {r.closed.includes(i)?" · closed":""}</option>)}
              </select><button className={closed?"open-road":"close-road"} onClick={()=>toggle()}>
                {closed?"Reopen road":"× Close road"}</button></div>
            </div>
          </section>

          <section className="panel">
            <div className="panel-head"><div><small>02 / FLEET</small><h2>Route sheet</h2></div></div>
            <div className="inner"><div className="vans">
              {r.vans.map((_,i)=><button key={i} aria-pressed={van===i} onClick={()=>setVan(i)}
                style={{color:colors[i],borderColor:van===i?colors[i]:undefined}}>V{i+1}</button>)}
            </div>
            <div className="load"><span>Cargo V{van+1}</span><b>{cargo[van]} / {CAP}</b></div>
            <div className="cells" aria-hidden="true">{Array.from({length:CAP},(_,i)=>
              <i key={i} style={{background:i<cargo[van]?colors[van]:undefined}}/>)}</div>
            <p className="route-note">{fmt(vanKm(v))} km · {v.stuck?"no full path":`finish ${at(finish(v))}`}</p>
            <ol className="stops">{v.jobs.map((j,k)=>{
              const visit=v.visits[k], legs=v.legs.filter(l=>l.job===k);
              const origin=k===0?v.home:v.jobs[k-1].z;
              return <li key={k}>
                <div><b>{visit && visit.at<=r.t?"✓ ":""}{nodes[j.z].name}</b><time>{visit?at(visit.at):"—"}</time></div>
                <strong className={j.q>0?"mint":"amber"}>{j.q>0?"Pick up":"Drop off"} {Math.abs(j.q)} pcs</strong>
                <p>{!visit?"No available path":legs.length?
                  `${[nodes[origin].name,...legs.map(l=>nodes[l.b].name)].join(" → ")} · ${legs.reduce((n,l)=>n+l.end-l.start,0)} min`:
                  "Van is already there"}</p>
              </li>;
            })}{!v.jobs.length && <li>Reserve van. No assignments.</li>}</ol>
            </div>
          </section>
        </div>

        <section className="panel journal"><div className="panel-head">
          <div><small>03 / SHIFT LOG</small><h2>Shift log</h2></div>
          <button onClick={()=>exportRun(r,online)}>↓ Route sheets JSON</button></div>
          <div className="log" aria-live="polite">{events.map((e,i)=>
            <p key={`${e.at}-${i}`}><time>{at(e.at)}</time>{e.text}</p>)}</div>
        </section>
      </>}
      <footer>Teaching simulation · loading is instant · changing settings starts a new shift</footer>
    </main>
  </div>;
}
