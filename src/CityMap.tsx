import { useEffect, useRef, useState } from "react";
import { nodes, roads, minutes, position, type Run, type Van } from "./model";

export const colors=["#9beac5","#c3aaff","#ffd08d","#89d9ff","#ff9ebc"];

export const reduceMotion=typeof window!=="undefined" &&
  (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false);

// Smooth time for drawing: the model steps by minutes, the vans move at the screen's frame rate.
// While playing, time flows continuously (one minute per `tick` ms); when paused, "+1 min" glides
// there in 300 ms; a new plan (epoch) jumps straight to its start.
export function useSmoothTime(t:number, playing:boolean, tick:number, epoch:number) {
  const [state,setState]=useState({vt:t,animating:false});
  const cur=useRef(t), lastT=useRef(t), lastEpoch=useRef(epoch);
  useEffect(()=>{
    const jump=reduceMotion || epoch!==lastEpoch.current || t<lastT.current;
    lastEpoch.current=epoch; lastT.current=t;
    if (jump) { cur.current=t; setState({vt:t,animating:false}); if (reduceMotion) return; }
    const v0=cur.current, start=performance.now();
    let raf=0;
    const step=(now:number)=>{
      let v=v0, more=false;
      if (playing) { v=Math.min(t+1,v0+(now-start)/tick); more=true; }
      else if (v0<t) { const k=Math.min(1,(now-start)/300); v=v0+(t-v0)*(1-(1-k)**3); more=k<1; }
      cur.current=v;
      setState({vt:v,animating:more});
      if (more) raf=requestAnimationFrame(step);
    };
    raf=requestAnimationFrame(step);
    return ()=>cancelAnimationFrame(raf);
  },[t,playing,tick,epoch]);
  return state;
}

// Where the van is, where it faces (the last road with a horizontal shift) and whether it is moving.
function motion(v:Van, t:number) {
  let dir=1, moving=false;
  for (const l of v.legs) {
    if (l.start>t) break;
    const dx=nodes[l.b].x-nodes[l.a].x;
    if (dx!==0) dir=dx<0?-1:1;
    if (t<l.end) { moving=true; break; }
  }
  return {p:position(v,t),dir,moving};
}

// Real 5×7 pixel letters for the title; no external font.
const glyphs:Record<string,number[]>={
  L:[16,16,16,16,16,16,31], U:[17,17,17,17,17,17,14], N:[17,25,21,19,17,17,17],
  A:[14,17,17,31,17,17,17], R:[30,17,17,30,20,18,17], S:[15,16,16,14,1,1,30],
  H:[17,17,17,31,17,17,17], I:[14,4,4,4,4,4,14], F:[31,16,16,30,16,16,16], T:[31,4,4,4,4,4,4],
};
export function PixelTitle() {
  const text="LUNAR SHIFT";
  return <h1 aria-label="Lunar Shift"><svg aria-hidden="true"
    viewBox={`0 0 ${text.length*6-1} 7`} shapeRendering="crispEdges">
    {[...text].map((ch,i) => (glyphs[ch]??[]).map((bits,y) =>
      [0,1,2,3,4].map(x => (bits & (16>>x)) !== 0 &&
        <rect key={`${i}-${y}-${x}`} x={i*6+x} y={y} width="1" height="1"
          fill={i<6 ? "#f1eadb" : "#c5b0ff"}/>)))}
  </svg></h1>;
}

function Building({id}:{id:number}) {
  if (id===2) return <g shapeRendering="crispEdges">
    <path fill="#467565" d="M-18 4v-7h4v-7h4v-9h5v9h4v7h4v7z"/>
    <path fill="#98c7a1" d="M-3 4v-6h4v-7h3v-9h5v9h3v7h4v6z"/>
    <path fill="#cfb18a" d="M-9 3h3v5h-3zM5 4h3v4H5z"/>
  </g>;
  if (id===5) return <g shapeRendering="crispEdges">
    <rect x="-14" y="-9" width="28" height="16" fill="#928296"/>
    <path fill="#f2be8d" d="M-17-9l4-8h26l4 8z"/>
    <path fill="#ae7282" d="M-9-16h5v7h-8zM2-16h5l3 7H2z"/>
    <rect x="-9" y="-5" width="18" height="8" fill="#302b40"/>
  </g>;
  return <g shapeRendering="crispEdges">
    <rect x="-14" y="-15" width="24" height="22" fill={id===0?"#777ca7":"#9989a3"}/>
    <rect x="-11" y="-20" width="18" height="5" fill="#b9b0ce"/>
    <rect x="10" y="-8" width="7" height="15" fill="#64617f"/>
    {[-10,-3,4].map(x=><path key={x} d={`M${x} -11h3v3h-3zM${x} -4h3v3h-3z`} fill="#f2dbab"/>)}
    {id===4 && <rect x="-3" y="-25" width="5" height="5" fill="#b4f3de"/>}
  </g>;
}

type Props={r:Run; stock:number[]; van:number; edge:number;
  onVan:(i:number)=>void; onEdge:(i:number)=>void;
  playing?:boolean; tick?:number; epoch?:number};
export default function CityMap({r,stock,van,edge,onVan,onEdge,playing=false,tick=700,epoch=0}:Props) {
  const {vt,animating}=useSmoothTime(r.t,playing,tick,epoch);
  const live=animating && !reduceMotion;
  function line(e:number) {
    const a=nodes[roads[e].a],b=nodes[roads[e].b];
    return `M${a.x} ${a.y}L${b.x} ${b.y}`;
  }
  // The rest of the route: the current road from the van to its end, in the driving direction.
  function rest(v:Van) {
    return v.legs.filter(l=>l.end>vt).map(l=>{
      const a=l.start<vt?position(v,vt):nodes[l.a], b=nodes[l.b];
      return `M${a.x} ${a.y}L${b.x} ${b.y}`;
    });
  }
  return <div className="map-scroll"><svg className={live?"map live":"map"} viewBox="0 0 700 320"
    role="img" aria-label="City map: scooter stock, roads and van positions">
    <defs>
      <pattern id="grid" width="20" height="20" patternUnits="userSpaceOnUse">
        <rect width="20" height="20" fill="var(--map-bg,#1b2031)"/>
        <path d="M20 0H0V20" fill="none" stroke="#282e40"/>
        <rect x="3" y="3" width="2" height="2" fill="#32374a"/>
      </pattern>
      <pattern id="water" width="30" height="16" patternUnits="userSpaceOnUse">
        <rect width="30" height="16" fill="var(--water,#292d49)"/>
        <path d="M3 4h12m5 8h7" stroke="#565775" strokeWidth="2"/>
      </pattern>
    </defs>
    <rect width="700" height="320" fill="url(#grid)"/>
    <path d="M314 0h100v44h-12v62h-15v59h16v53h-11v61h19v41H304v-41h-13v-64h13v-53h-14v-59h12V40h12z"
      fill="url(#water)" stroke="#65647f" strokeWidth="3"/>
    {[[20,25],[150,28],[465,28],[540,30],[28,155],[142,206],
      [550,207],[640,151],[157,278],[474,280]].map(([x,y])=>
      <g key={`${x}-${y}`} transform={`translate(${x} ${y})`}>
        <path d="M0 9h7V4h12v5h6v13H0zM29 15h4v-5h10v5h4v7H29z" fill="#34394d"/>
        <path d="M5 12h3v3H5zM12 12h3v3h-3zM35 16h3v3h-3z" fill="#595770"/>
      </g>)}

    {roads.map((_,e)=><g key={e}>
      <path d={line(e)} stroke="#111521" strokeWidth="12"/>
      <path d={line(e)} stroke={edge===e?"#9586a4":"#50566d"} strokeWidth="7"/>
      <path d={line(e)} stroke="#a3a3b6" strokeWidth="1" strokeDasharray="4 7"/>
    </g>)}
    {r.oldEdges.map(e=><path key={e} d={line(e)} stroke="#b2abb9" strokeWidth="4" strokeDasharray="2 6"/>)}
    {r.vans.map((v,i)=><g key={i} opacity={i===van?1:.65}>
      {rest(v).map((d,j)=><path key={j} d={d} className={i===van?undefined:"march"}
        stroke={colors[i]} strokeWidth={i===van?3.5:2.5} strokeDasharray={i===van?undefined:"5 4"}/>)}
      {i===van && live && rest(v).map((d,j)=><path key={`f${j}`} d={d} className="flow"
        stroke="#f1ecdf" strokeOpacity=".55" strokeWidth="1.5" strokeDasharray="2 7"/>)}
    </g>)}
    {r.closed.map(e=>{
      const a=nodes[roads[e].a], b=nodes[roads[e].b];
      return <g key={e}>
        <path d={line(e)} stroke="#ff889a" strokeWidth="3" strokeDasharray="7 5"/>
        <g className="closed-mark" transform={`translate(${(a.x+b.x)/2} ${(a.y+b.y)/2})`}>
          <rect x="-9" y="-9" width="18" height="18" fill="#5c2d40"/>
          <path d="M-4-4l8 8m0-8l-8 8" stroke="#ffb6bf" strokeWidth="2"/>
        </g>
      </g>;
    })}
    {roads.map((rd,e)=><path key={e} d={line(e)} stroke="transparent" strokeWidth="18"
      className="hit" onClick={()=>onEdge(e)}>
      <title>{rd.name} · {minutes(e,r.c.period)} min</title>
    </path>)}

    {nodes.map((n,i)=>{
      if (i>=stock.length) return <rect key={i} x={n.x-3} y={n.y-3}
        width="6" height="6" fill="#ccc5d8" pointerEvents="none"/>;
      const d=stock[i]-r.target[i];
      return <g key={i} transform={`translate(${n.x} ${n.y})`} pointerEvents="none">
        <Building id={i}/>
        <text className="map-name" y="23">{n.name}</text>
        <text className="map-num" y="38" fill={d>0?colors[0]:d<0?colors[2]:"#c2c1cf"}>
          {stock[i]}/{r.target[i]} · {d>0?`+${d}`:d}
        </text>
      </g>;
    })}
    {r.vans.map((v,i)=>{
      const {p,dir,moving}=motion(v,vt);
      const go=moving && live;
      const bob=go ? Math.floor(vt*4)%2 : 0;                 // the body bobs by one pixel
      const spin=Math.floor(vt*8)%2;                          // wheel "spokes"
      const rear=dir<0?13:-13;
      // the van stands on the road: centred on it, wheels on its lower edge
      return <g key={i} transform={`translate(${Math.round(p.x)} ${Math.round(p.y)-3})`}
        className="hit" onClick={()=>onVan(i)}>
        <title>Select V{i+1}</title>
        {go && [0,1,2].map(k=>{                              // pixel exhaust behind the van
          const age=(vt*2.5+k/3)%1, s=age<.5?2:3;
          return <rect key={k} x={rear-dir*Math.round(age*9)-1} y={Math.round(3-age*7)-bob}
            width={s} height={s} fill="#8d8aa6" opacity={.55*(1-age)} shapeRendering="crispEdges"/>;
        })}
        <g shapeRendering="crispEdges" transform={`translate(0 ${-bob})${dir<0?" scale(-1 1)":""}`}>
          <path d="M-13-6H2v3h6l4 5v5h-25z" fill={colors[i]} stroke="#151726" strokeWidth="2"/>
          <path d="M3-1h4l2 3H3z" fill="#35374f"/>
          <path d="M-10 5h5v4h-5zM5 5h5v4H5z" fill="#10131d"/>
          {go && <path d={spin?"M-8 6h1v1h-1zM7 6h1v1H7z":"M-8 7h1v1h-1zM7 7h1v1H7z"} fill="#6b6f88"/>}
        </g>
        <text className="map-num" y="-10" fill={colors[i]}>V{i+1}</text>
      </g>;
    })}
    {live && r.vans.map((v,i)=>v.visits.filter(s=>vt>=s.at && vt-s.at<1.4).map((s,k)=>{
      const dt=vt-s.at, n=nodes[s.z];                       // "+8" / "−8" pops up over the zone
      return <text key={`pop-${i}-${k}`} className="map-num" x={n.x} y={Math.round(n.y-30-dt*12)}
        fill={s.q>0?colors[0]:colors[2]} opacity={Math.max(0,1-dt/1.4)} pointerEvents="none">
        {s.q>0?`+${s.q}`:`−${-s.q}`}
      </text>;
    }))}
  </svg></div>;
}
