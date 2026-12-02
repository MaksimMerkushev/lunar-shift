// Pixel-art loading animation in the style of the city map: a van drives along a road, scooters
// are loaded into its cargo bay one by one, and "LOADING" blinks in the same 5×7 pixel letters.
// Hints rotate while the work runs.  With reduced motion everything stands still.
import { useEffect, useState } from "react";

const GLYPHS: Record<string, number[]> = {
  L: [16, 16, 16, 16, 16, 16, 31], O: [14, 17, 17, 17, 17, 17, 14], A: [14, 17, 17, 31, 17, 17, 17],
  D: [30, 17, 17, 17, 17, 17, 30], I: [14, 4, 4, 4, 4, 4, 14], N: [17, 25, 21, 19, 17, 17, 17],
  G: [14, 17, 16, 23, 17, 17, 15],
};

export const PLANNER_HINTS: Record<string, string> = {
  greedy: "Picking the cheapest trip for each van…",
  balanced: "Balancing the work between the vans…",
  anneal: "Annealing: cooling the plan down…",
  tabu: "Tabu search: skipping recently tried moves…",
  genetic: "Genetic algorithm: crossing routes over with PMX…",
  ants: "Ants are laying pheromone on the roads…",
};

function PixelWord({ text }: { text: string }) {
  return <svg className="loader-word" viewBox={`0 0 ${text.length * 6 + 11} 7`} shapeRendering="crispEdges" aria-hidden="true">
    {[...text].map((ch, i) => (GLYPHS[ch] ?? []).map((bits, y) => [0, 1, 2, 3, 4].map(x => (bits & (16 >> x)) !== 0 &&
      <rect key={`${i}-${y}-${x}`} x={i * 6 + x} y={y} width="1" height="1" fill="var(--paper)" />)))}
    {[0, 1, 2].map(k => <rect key={k} className="loader-dot" style={{ animationDelay: `${k * .25}s` }}
      x={text.length * 6 + k * 4} y="6" width="1" height="1" fill="var(--lilac)" />)}
  </svg>;
}

export function PixelLoader({ label, hints = [], overlay = false }: { label: string; hints?: string[]; overlay?: boolean }) {
  const [k, setK] = useState(0);
  useEffect(() => {
    if (hints.length < 2) return;
    const id = window.setInterval(() => setK(x => (x + 1) % hints.length), 1100);
    return () => window.clearInterval(id);
  }, [hints.length]);
  return <div className={overlay ? "loader loader-overlay" : "loader"} role="status" aria-live="polite" aria-label={label}>
    <div className="loader-box">
      <svg className="loader-scene" viewBox="0 0 160 46" shapeRendering="crispEdges" aria-hidden="true">
        <rect x="0" y="24" width="160" height="12" fill="#111521" />
        <rect x="0" y="26" width="160" height="8" fill="#50566d" />
        <path className="loader-lane" d="M0 30H160" stroke="#a3a3b6" strokeWidth="1" strokeDasharray="4 7" />
        {[0, 1, 2].map(i => <rect key={i} className="loader-puff" style={{ animationDelay: `${i * .3}s` }}
          x="58" y="22" width="3" height="3" fill="#8d8aa6" />)}
        <g transform="translate(80 23)"><g className="loader-van">
          <path d="M-13-6H2v3h6l4 5v5h-25z" fill="var(--mint)" stroke="#151726" strokeWidth="2" />
          <path d="M3-1h4l2 3H3z" fill="#35374f" />
          <path d="M-10 5h5v4h-5zM5 5h5v4H5z" fill="#10131d" />
          <path className="loader-hub" d="M-8 6h1v1h-1zM7 6h1v1H7z" fill="#6b6f88" />
          <path className="loader-hub loader-hub-2" d="M-8 7h1v1h-1zM7 7h1v1H7z" fill="#6b6f88" />
        </g></g>
        {Array.from({ length: 10 }, (_, i) => <rect key={i} className="loader-cell" style={{ animationDelay: `${i * .14}s` }}
          x={41 + i * 8} y="40" width="6" height="4" />)}
      </svg>
      <PixelWord text="LOADING" />
      <p className="loader-label">{label}</p>
      {hints.length > 0 && <p className="loader-hint" key={k}>{hints[k % hints.length]}</p>}
    </div>
  </div>;
}
