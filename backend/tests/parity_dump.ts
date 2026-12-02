// Runs the frontend model (src/model.ts) on every scenario and prints JSON.
// Used by backend/tests/test_parity.py:  npx tsx backend/tests/parity_dump.ts
import { createRun, toggleRoad, nodes, roads, levels, periods, type Method } from "../../src/model.ts";

const runs: unknown[] = [];
const toggles: unknown[] = [];
for (let level = 0; level < levels.length; level++)
  for (let period = 0; period < periods.length; period++)
    for (let count = 2; count <= 5; count++)
      for (const method of ["greedy", "anneal"] as Method[]) {
        const r = createRun({ level, period, count }, method);
        runs.push(r);
        for (const t of [0, 2, 4, 5, 7, 10, 16]) {
          for (let e = 0; e < roads.length; e++) {
            const x = toggleRoad({ ...r, t }, e);
            const y = toggleRoad({ ...x, t: t + 3 }, (e + 4) % roads.length);
            toggles.push({ key: [level, period, count, method, t, e], x, y });
          }
        }
      }
console.log(JSON.stringify({ city: { nodes, roads, levels, periods }, runs, toggles }));
