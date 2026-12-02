import test from "node:test";
import assert from "node:assert/strict";
import { createRun, toggleRoad, stateAt, tmax, totalKm, horizon, levels, CAP } from "../src/model.ts";

const config={level:0,period:0,count:2};
const near=(x:number,y:number)=>assert.ok(Math.abs(x-y)<1e-8,`${x} != ${y}`);

test("Control bridge: 5 km / 12 min -> 6 km / 17 min",()=>{
  const r=createRun(config);
  near(totalKm(r.vans),5);
  assert.equal(tmax(r.vans),12);
  const x=toggleRoad({...r,t:4},0);
  near(totalKm(x.vans),6);
  assert.equal(tmax(x.vans),17);
  assert.deepEqual(stateAt(x.initial,x.target,x.vans,4).cargo,[8,6]);
  assert.equal(stateAt(x.initial,x.target,x.vans,17).left,0);
});

test("A closure after entering the road does not teleport the van back",()=>{
  const r=createRun(config);
  const x=toggleRoad({...r,t:5},0);
  assert.equal(tmax(x.vans),12);
  assert.ok(x.vans[0].legs.some(l=>l.edge===0 && l.start===4 && l.end===8));
});

test("Closing both bridges reports that there is no path",()=>{
  const r=toggleRoad(toggleRoad(createRun(config),0),4);
  assert.equal(tmax(r.vans),null);
  const reopened=toggleRoad(r,0);
  assert.notEqual(tmax(reopened.vans),null);
});

test("The fleet and the capacity are preserved on all teaching inputs",()=>{
  for (const [level,s] of levels.entries()) for (let period=0;period<4;period++) {
    for (const method of ["greedy","anneal"] as const) {
      const r=createRun({level,period,count:s.vans},method);
      for (let t=0;t<=horizon(r.vans);t++) {
        const x=stateAt(r.initial,r.target,r.vans,t);
        assert.ok(x.stock.every(n=>n>=0));
        assert.ok(x.cargo.every(n=>n>=0 && n<=CAP));
        assert.equal([...x.stock,...x.cargo].reduce((a,b)=>a+b,0),s.total);
      }
      assert.equal(stateAt(r.initial,r.target,r.vans,horizon(r.vans)).left,0);
    }
  }
});
