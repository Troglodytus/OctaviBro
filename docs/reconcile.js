/* Reconcile immutable public snapshots and MySkoda trip records. No network. */
(function(root){
"use strict";
const n=v=>v==null||v===""||!Number.isFinite(Number(v))?null:Number(v);
const time=v=>Date.parse(v);
const sum=a=>a.reduce((s,v)=>s+v,0);
const sorted=(a,key)=>[...a].sort((x,y)=>time(key(x))-time(key(y)));
const validPos=d=>d?.state==="PARKED"&&typeof d.latitude==="number"&&typeof d.longitude==="number"&&Math.abs(d.latitude)<=90&&Math.abs(d.longitude)<=180;
const dist=(a,b)=>{const rad=Math.PI/180,dy=(a[0]-b[0])*rad,dx=(a[1]-b[1])*rad,h=Math.sin(dy/2)**2+Math.cos(a[0]*rad)*Math.cos(b[0]*rad)*Math.sin(dx/2)**2;return 6371*2*Math.asin(Math.sqrt(Math.min(1,h)))};
const unique=(a)=>[...new Set(a)];
function inputs(snapshots){
 const odo=sorted(snapshots.filter(s=>s.section==="odometer"&&n(s.data?.mileageInKm)!=null),s=>s.captured_at).map(s=>({m:n(s.data.mileageInKm),t:time(s.captured_at),received:time(s.received_at),at:s.captured_at}));
 const fuel=sorted(snapshots.filter(s=>s.section==="fuelStatus"&&n(s.data?.primaryEngineRange?.currentFuelLevelInPercent)!=null),s=>s.captured_at);
 const parking=sorted(snapshots.filter(s=>s.section==="parkingPosition"&&validPos(s.data)),s=>s.captured_at);
 const weather=snapshots.filter(s=>s.section==="weather");
 const anchors=[];
 for(const p of parking){
  const retrieved=p.data.time_basis==="retrieved_at",pt=time(p.captured_at),pr=time(p.received_at);
  const sameBatch=odo.filter(o=>Number.isFinite(pr)&&Math.abs(o.received-pr)<=3000&&o.t<=pt+120000);
  let o=sameBatch.sort((a,b)=>Math.abs(a.received-pr)-Math.abs(b.received-pr))[0],m=n(p.data.odometer_km);
  if(m==null&&!o&&!retrieved){o=odo.filter(o=>Math.abs(o.t-pt)<=120000).sort((a,b)=>Math.abs(a.t-pt)-Math.abs(b.t-pt))[0]}
  if(m==null)m=o?.m??null;
  if(m==null)continue;
  const odot=time(p.data.odometer_captured_at);
  anchors.push({m,t:pt,received:pr,odoTime:Number.isFinite(odot)?odot:o?.t??null,position:[p.data.latitude,p.data.longitude],retrieved,at:p.captured_at});
 }
 return {odo,fuel,anchors,weather};
}
function endpoint(ctx,m,arrival,departure,side){
 if(m==null||!Number.isFinite(arrival))return null;
 const low=side==="end"?arrival-120000:arrival-7*86400000;
 const high=side==="end"?Math.min(departure??Infinity,arrival+36*3600000):arrival+120000;
 const a=ctx.anchors.filter(p=>p.m===m&&p.t>=low&&p.t<=high&&(!Number.isFinite(p.odoTime)||p.odoTime<=high+120000));
 if(!a.length)return null;
 // Equal mileage is the primary constraint. Conflicting positions are not guessed.
 if(a.some(p=>dist(p.position,a[0].position)>.3))return null;
 a.sort((x,y)=>side==="start"?y.t-x.t:Math.abs(x.t-arrival)-Math.abs(y.t-arrival));
 const p=a[0];return {...p,label:(side==="start"?"Start":"End")+" · "+(p.retrieved?"mileage-linked parking (retrieval time)":"mileage-linked vehicle capture"),confidence:p.retrieved?"inferred":"matched"};
}
function fuelAt(ctx,m,t,side){
 if(m==null||!Number.isFinite(t))return null;
 const candidates=ctx.odo.filter(o=>o.m===m&&(side==="start"?o.t<=t+120000&&o.t>=t-7*86400000:o.t>=t-120000&&o.t<=t+36*3600000)).sort((a,b)=>side==="start"?b.t-a.t:Math.abs(a.t-t)-Math.abs(b.t-t));
 for(const o of candidates){const f=ctx.fuel.filter(x=>Math.abs(time(x.captured_at)-o.t)<=120000).sort((a,b)=>Math.abs(time(a.captured_at)-o.t)-Math.abs(time(b.captured_at)-o.t))[0];if(f){const pct=n(f.data.primaryEngineRange.currentFuelLevelInPercent);if(pct>=0&&pct<=100)return{pct,at:f.captured_at,range:n(f.data.totalRangeInKm),adblue:n(f.data.adBlueRange)}}}return null
}
function tripWeather(ctx,trip,park){
 if(!park)return null;
 const end=time(trip.occurred_at);
 // The weather sample must be near the trip in time AND linked to the endpoint's retrieval batch.
 const w=ctx.weather.filter(s=>Math.abs(time(s.captured_at)-end)<=3600000&&Math.abs(time(s.received_at)-park.received)<=5000).sort((a,b)=>Math.abs(time(a.captured_at)-end)-Math.abs(time(b.captured_at)-end))[0];
 if(!w)return null;
 return {temperature:n(w.data.temperature_2m),precipitation:n(w.data.precipitation),wind:n(w.data.wind_speed_10m),weatherCode:n(w.data.weather_code),humidity:n(w.data.relative_humidity_2m),weatherAt:w.captured_at};
}
function reconcile(snapshots,legacy,manual,raw,referencePrice=null){
 const ctx=inputs(snapshots),trips=sorted(legacy,s=>s.occurred_at),enriched=[];
 for(let i=0;i<trips.length;i++){
  const t=trips[i],end=time(t.occurred_at),duration=n(t.duration_min),start=duration!=null?end-duration*60000:null,m0=n(t.start_mileage),m1=n(t.end_mileage),next=trips[i+1],nextStart=next&&n(next.duration_min)!=null?time(next.occurred_at)-n(next.duration_min)*60000:null;
  let a=endpoint(ctx,m0,start??end,null,"start"),b=endpoint(ctx,m1,end,nextStart,"end");
  const prev=enriched.at(-1);
  if(!a&&prev&&prev.end_mileage!=null&&m0===n(prev.end_mileage)&&prev.endPoint&&time(prev.occurred_at)<=end&&prev.endPoint.t<=(start??end)+120000){a={...prev.endPoint,label:"Start · preceding trip's mileage-linked endpoint"}}
  // Reject conflicting endpoints if their straight-line separation is grossly incompatible with reported mileage.
  if(a&&b&&dist(a.position,b.position)>Math.max(3,Number(t.distance)*1.25+2)){a=null;b=null}
  const fa=fuelAt(ctx,m0,start??end,"start"),fb=fuelAt(ctx,m1,end,"end"),weather=tripWeather(ctx,t,b);
  const receipts=manual.filter(e=>e.kind==="refuel"&&start!=null&&time(e.occurred_at)>=start&&time(e.occurred_at)<=end);
  enriched.push({...t,id:"legacy:"+t.id,kind:"trip",legacy:true,note:"MyŠkoda reported trip",trip_start:null,estimated_start:start==null?null:new Date(start).toISOString(),startPoint:a,endPoint:b,startFuel:fa?.pct??null,endFuel:fb?.pct??null,startRange:fa?.range??null,endRange:fb?.range??null,refuelCount:receipts.length,...(weather||{})});
 }
 // Manual records stay stored. Suppress only convincing duplicates (same end time and distance), not an entire day.
 const matchedManual=new Set(),manualTrips=manual.filter(e=>e.kind==="trip");
 for(const t of enriched){const candidates=manualTrips.filter(m=>!matchedManual.has(m.id)&&Math.abs(time(m.occurred_at)-time(t.occurred_at))<=10*60000&&Math.abs(Number(m.distance)-Number(t.distance))<=Math.max(2,Number(t.distance)*.03)).sort((a,b)=>Math.abs(time(a.occurred_at)-time(t.occurred_at))-Math.abs(time(b.occurred_at)-time(t.occurred_at)));if(candidates.length){const m=candidates[0];matchedManual.add(m.id);if(!t.startPoint&&n(m.start_lat)!=null&&n(m.start_lon)!=null)t.startPoint={position:[n(m.start_lat),n(m.start_lon)],label:"Start · matched manual record"};if(!t.endPoint&&n(m.end_lat)!=null&&n(m.end_lon)!=null)t.endPoint={position:[n(m.end_lat),n(m.end_lon)],label:"End · matched manual record"};}}
 const recorded=sorted([...enriched,...manualTrips.filter(m=>!matchedManual.has(m.id))],t=>t.occurred_at);
 const residual=[],covered=[],calibration=[];
 for(const r of raw.filter(r=>r.km>0)){
  const a=n(r.startOdometer),b=n(r.endOdometer);if(a==null||b==null||b<=a)continue;
  const candidates=enriched.filter(t=>{const x=n(t.start_mileage),y=n(t.end_mileage),end=time(t.occurred_at),start=t.estimated_start?time(t.estimated_start):end;return x!=null&&y!=null&&y>x&&x<b&&y>a&&end>=time(r.start)-120000&&start<=time(r.end)+120000});
  const spans=candidates.map(t=>[Math.max(a,n(t.start_mileage)),Math.min(b,n(t.end_mileage))]).sort((x,y)=>x[0]-y[0]);
  const merged=[];for(const s of spans){const p=merged.at(-1);if(p&&s[0]<=p[1])p[1]=Math.max(p[1],s[1]);else merged.push([...s])}
  const cover=sum(merged.map(s=>s[1]-s[0])),remaining=(b-a)-cover;
  const gaps=[];let cursor=a;for(const s of merged){if(s[0]>cursor)gaps.push([cursor,s[0]]);cursor=Math.max(cursor,s[1])}if(cursor<b)gaps.push([cursor,b]);
  const complete=candidates.every(t=>n(t.start_mileage)>=a&&n(t.end_mileage)<=b&&n(t.litres)!=null)&&sum(spans.map(s=>s[1]-s[0]))===cover;
  const actual=complete&&candidates.length?sum(candidates.map(t=>n(t.litres))):null;
  if(remaining===0){covered.push({...r,coveredKm:cover,tripCount:candidates.length,reportedFuel:actual});if(actual!=null&&r.used!=null)calibration.push({start:r.start,end:r.end,gaugeFuel:r.used,tripFuel:actual,error:r.used-actual,km:r.km});continue}
  // A manual record with no mileage endpoints cannot safely be combined with odometer residuals.
  const possibleManual=recorded.some(t=>!t.legacy&&time(t.occurred_at)>time(r.start)-120000&&time(t.occurred_at)<=time(r.end)+120000);
  let rr={...r,km:remaining,coveredKm:cover,gaps,tripCount:candidates.length,originalKm:r.km,source:"uncovered",possibleManual};
  if(cover>0){
   const f=complete&&actual!=null&&r.used!=null?r.used-actual:null;
   const good=f!=null&&f>=0&&100*f/remaining<=40;
   rr={...rr,used:good?f:null,low:good&&r.low!=null?Math.max(0,r.low-actual):null,high:good&&r.high!=null?Math.max(0,r.high-actual):null,rate:good?100*f/remaining:null,cost:good&&r.price!=null?f*r.price:null,modelled:r.modelled!=null?r.modelled*remaining/r.km:null,quality:"Partially covered; "+remaining+" km unresolved"+(good?"; conditional residual fuel":"; fuel unresolved")};
   // Public gauge values belong to the entire interval, not the uncovered subsegment.
   rr.fromFuel=null;rr.toFuel=null;rr.temperature=null;rr.precipitation=null;rr.wind=null;rr.weatherCode=null;
  }
  if(possibleManual)rr.quality+="; manual trip may overlap";
  residual.push(rr);
 }
 const actualRows=enriched.map(t=>({source:"recorded",start:t.estimated_start,end:t.occurred_at,km:n(t.distance),used:n(t.litres),rate:n(t.average_consumption),cost:t.fuel_currency==="EUR"?n(t.fuel_cost):referencePrice!=null&&n(t.litres)!=null?n(t.litres)*referencePrice:null,temperature:t.temperature??null,precipitation:t.precipitation??null,wind:t.wind??null,weatherCode:t.weatherCode??null,averageSpeed:n(t.average_speed),duration:n(t.duration_min),toFuel:t.endFuel,endOdometer:n(t.end_mileage)}));
 // Best-available totals combine only legacy records plus odometer gaps, never manual records of unknown overlap.
 const combined=sorted([...actualRows,...residual],r=>r.end);
 return {recorded,residual,covered,calibration,actualRows,combined,matchedManual:matchedManual.size,anchors:ctx.anchors};
}
function bestSummary(rows){
 const valid=rows.filter(r=>r.km>0),fuel=valid.filter(r=>r.used!=null),priced=valid.filter(r=>r.cost!=null),km=sum(valid.map(r=>r.km)),fk=sum(fuel.map(r=>r.km)),pk=sum(priced.map(r=>r.km)),litres=sum(fuel.map(r=>r.used)),cost=sum(priced.map(r=>r.cost));
 return {km,litres:fuel.length?litres:null,rate:fk?100*litres/fk:null,fuelCoverage:km?100*fk/km:null,cost:priced.length?cost:null,costCoverage:km?100*pk/km:null,costPer100:pk?100*cost/pk:null,recordedKm:sum(valid.filter(r=>r.source==="recorded").map(r=>r.km)),uncoveredKm:sum(valid.filter(r=>r.source!=="recorded").map(r=>r.km))};
}
const api={reconcile,bestSummary};if(typeof module!=="undefined")module.exports=api;else root.OctaviReconcile=api;
})(typeof globalThis!=="undefined"?globalThis:this);