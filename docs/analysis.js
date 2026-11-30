/* Deterministic, reproducible snapshot analysis. No network. */
(function(root){
"use strict";
const finite=x=>typeof x==="number"&&Number.isFinite(x);
const time=x=>Date.parse(x);
const sum=a=>a.reduce((s,x)=>s+x,0);
const avg=a=>a.length?sum(a)/a.length:null;
const med=a=>{a=[...a].sort((x,y)=>x-y);return a.length?(a[(a.length-1)>>1]+a[a.length>>1])/2:null};
const corr=(a,b)=>{if(a.length<5)return null;const x=avg(a),y=avg(b),xx=sum(a.map(v=>(v-x)**2)),yy=sum(b.map(v=>(v-y)**2));return xx>0&&yy>0?sum(a.map((v,i)=>(v-x)*(b[i]-y)))/Math.sqrt(xx*yy):null};
function derive(snapshots,events,capacity,assumed,referencePrice=null){
 const sorted=(section,key)=>snapshots.filter(s=>s.section===section&&finite(key(s))&&Number.isFinite(time(s.captured_at))).map(s=>({t:s.captured_at,v:key(s),received:s.received_at})).sort((a,b)=>time(a.t)-time(b.t));
 const odo=sorted("odometer",s=>s.data?.mileageInKm),fuel=sorted("fuelStatus",s=>s.data?.primaryEngineRange?.currentFuelLevelInPercent).filter(r=>r.v>=0&&r.v<=100);
 const weather=snapshots.filter(s=>s.section==="weather"&&finite(s.data?.temperature_2m));
 const ref=events.filter(e=>e.kind==="refuel"),priced=ref.filter(e=>finite(Number(e.litres))&&Number(e.litres)>0&&e.total!=null&&finite(Number(e.total)));
 const weighted=finite(referencePrice)&&referencePrice>0?referencePrice:priced.length?sum(priced.map(e=>Number(e.total)))/sum(priced.map(e=>Number(e.litres))):null;
 const nearest=(arr,t,limit,field="t")=>{let best=null,gap=Infinity;for(const x of arr){const g=Math.abs(time(x[field])-time(t));if(g<gap){gap=g;best=x}}return gap<=limit?best:null};
 const out=[];
 for(let i=1;i<odo.length;i++){
  const a=odo[i-1],b=odo[i],km=b.v-a.v,hours=(time(b.t)-time(a.t))/3600000;
  if(!(hours>0)||km<0||km/hours>200)continue;
  const fa=nearest(fuel,a.t,120000),fb=nearest(fuel,b.t,120000);
  const receipts=ref.filter(e=>time(e.occurred_at)>time(a.t)&&time(e.occurred_at)<=time(b.t));
  const unknown=receipts.some(e=>e.litres==null||!finite(Number(e.litres))||Number(e.litres)<=0);
  const added=unknown?null:sum(receipts.map(e=>Number(e.litres)));
  let used=null,low=null,high=null,rate=null,quality="missing gauge/capacity";
  const delta=fa&&fb&&fa.t!==fb.t?fa.v-fb.v:null;
  if(unknown)quality="receipt quantity missing";
  else if(delta!=null&&delta<0&&added===0)quality="possible unrecorded refuel";
  else if(capacity>0&&delta!=null&&added!=null){
    const net=delta*capacity/100+added;
    const err=capacity/100;
    if(net<0||net+err<0)quality="inconsistent fuel balance";
    else if(km>0&&net/km*100>40)quality="implausible fuel balance";
    else if(km===0)quality="stationary interval";
    else{used=net;low=Math.max(0,net-err);high=net+err;rate=100*used/km;quality=net<=err?"low gauge resolution":hours>24?"long interval; possible missed refuels":"conditional gauge estimate";}
  }
  // Weather describes the retrieval/parking context only, never actual route conditions.
  const w=nearest(weather,b.received||b.t,3600000,"captured_at");
  out.push({start:a.t,end:b.t,startOdometer:a.v,endOdometer:b.v,km,hours,receiptCount:receipts.length,weatherCode:w?.data.weather_code??null,fromFuel:fa?.v??null,toFuel:fb?.v??null,added,used,low,high,rate,quality,modelled:km>0&&assumed>0?km*assumed/100:null,price:weighted,cost:used!=null&&weighted!=null?used*weighted:null,temperature:w?.data.temperature_2m??null,precipitation:w?.data.precipitation??null,wind:w?.data.wind_speed_10m??null});
 }return out;
}
function summarize(rows,trips){
 const driving=rows.filter(r=>r.km>0),valid=driving.filter(r=>r.used!=null),priced=valid.filter(r=>r.cost!=null),weather=valid.filter(r=>r.temperature!=null&&r.rate!=null);
 const km=sum(driving.map(r=>r.km)),covered=sum(valid.map(r=>r.km)),used=sum(valid.map(r=>r.used));
 const rate=covered?100*used/covered:null;
 const cleanTrips=trips.filter(t=>Number(t.distance)>=0),fuelTrips=cleanTrips.filter(t=>t.litres!=null&&Number(t.distance)>0),tk=sum(cleanTrips.map(t=>Number(t.distance))),fk=sum(fuelTrips.map(t=>Number(t.distance))),tl=sum(fuelTrips.map(t=>Number(t.litres)));
 const timed=cleanTrips.filter(t=>Number(t.duration_min)>0),minutes=sum(timed.map(t=>Number(t.duration_min)));
 return {km,intervals:driving.length,covered,coverage:km?100*covered/km:null,used:valid.length?used:null,low:valid.length?sum(valid.map(r=>r.low)):null,high:valid.length?sum(valid.map(r=>r.high)):null,rate,medianRate:med(valid.map(r=>r.rate)),cost:priced.length?sum(priced.map(r=>r.cost)):null,costKm:priced.length?sum(priced.map(r=>r.cost))/sum(priced.map(r=>r.km)):null,meanDistance:avg(driving.map(r=>r.km)),longest:driving.length?Math.max(...driving.map(r=>r.km)):null,modelled:driving.some(r=>r.modelled!=null)?sum(driving.filter(r=>r.modelled!=null).map(r=>r.modelled)):null,weatherN:weather.length,meanTemp:avg(weather.map(r=>r.temperature)),correlation:corr(weather.map(r=>r.temperature),weather.map(r=>r.rate)),tripCount:cleanTrips.length,tripKm:tk,tripFuel:fuelTrips.length?tl:null,tripRate:fk?100*tl/fk:null,tripMean:avg(cleanTrips.map(t=>Number(t.distance))),tripMedian:med(cleanTrips.map(t=>Number(t.distance))),tripLongest:cleanTrips.length?Math.max(...cleanTrips.map(t=>Number(t.distance))):null,tripHours:timed.length?minutes/60:null,tripSpeed:minutes?60*sum(timed.map(t=>Number(t.distance)))/minutes:null,timedTrips:timed.length};
}
const api={derive,summarize};if(typeof module!=="undefined")module.exports=api;else root.OctaviAnalysis=api;
})(typeof globalThis!=="undefined"?globalThis:this);