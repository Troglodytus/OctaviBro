/* Calendar and tank statistics; pure functions, no network. */
(function(root){"use strict";
const n=v=>v==null||v===""||!Number.isFinite(Number(v))?null:Number(v),sum=a=>a.reduce((s,v)=>s+v,0);
const tz=new Intl.DateTimeFormat("en-GB",{timeZone:"Europe/Vienna",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",hourCycle:"h23"});
function local(t){const d=new Date(t);if(!Number.isFinite(+d))return null;const p=Object.fromEntries(tz.formatToParts(d).map(x=>[x.type,x.value]));return {day:p.year+"-"+p.month+"-"+p.day,hour:Number(p.hour)}}
function key(d,g){if(g==="day")return d;if(g==="month")return d.slice(0,7);if(g==="year")return d.slice(0,4);const x=new Date(d+"T00:00:00Z");x.setUTCDate(x.getUTCDate()+4-(x.getUTCDay()||7));return x.getUTCFullYear()+"-W"+String(Math.ceil(((+x-Date.UTC(x.getUTCFullYear(),0,1))/86400000+1)/7)).padStart(2,"0")}
function receiptPrice(e){const l=n(e.litres),c=n(e.total),p=n(e.unit_price);return l>0&&c!=null?c/l:p>0?p:null}
function calculate(rows,events,recorded,capacity,lo,hi,group,reference=null){
 const receipts=events.filter(e=>e.kind==="refuel").sort((a,b)=>Date.parse(a.occurred_at)-Date.parse(b.occurred_at));
 const inside=t=>{const d=local(t)?.day;return d&&d>=lo&&d<=hi};
 const priceAt=t=>{const p=receipts.filter(e=>Date.parse(e.occurred_at)<=Date.parse(t)&&receiptPrice(e)!=null).at(-1);return p?receiptPrice(p):n(reference)>0?n(reference):null};
 const enriched=rows.filter(r=>inside(r.end)&&n(r.km)>0).map(r=>{const p=priceAt(r.end);return {...r,km:n(r.km),used:n(r.used),cost:n(r.used)!=null&&p!=null?n(r.used)*p:null}});
 const bins=new Map(),get=d=>{const k=key(d,group);if(!bins.has(k))bins.set(k,{key:k,km:0,recordedKm:0,litres:0,fuelKm:0,cost:0,costKm:0,paid:0,bought:0,receipts:0,paidN:0,boughtN:0}) ;return bins.get(k)};
 for(const r of enriched){const b=get(local(r.end).day);b.km+=r.km;if(r.source==="recorded")b.recordedKm+=r.km;if(r.used!=null){b.litres+=r.used;b.fuelKm+=r.km}if(r.cost!=null){b.cost+=r.cost;b.costKm+=r.km}}
 for(const e of receipts.filter(e=>inside(e.occurred_at))){const b=get(local(e.occurred_at).day);b.receipts++;if(n(e.total)!=null){b.paid+=n(e.total);b.paidN++}if(n(e.litres)!=null){b.bought+=n(e.litres);b.boughtN++}}
 const finish=b=>({...b,rate:b.fuelKm?100*b.litres/b.fuelKm:null,coverage:b.km?100*b.fuelKm/b.km:null,priceCoverage:b.km?100*b.costKm/b.km:null,per100:b.costKm?100*b.cost/b.costKm:null,litres:b.fuelKm?b.litres:null,cost:b.costKm?b.cost:null,paid:b.paidN?b.paid:null,bought:b.boughtN?b.bought:null});
 const base={km:0,recordedKm:0,litres:0,fuelKm:0,cost:0,costKm:0,paid:0,bought:0,receipts:0,paidN:0,boughtN:0};for(const b of bins.values())for(const k of Object.keys(base))base[k]+=b[k];
 const total=finish(base),periods=[...bins.values()].sort((a,b)=>a.key.localeCompare(b.key)).map(finish);
 const cycles=[];let anchor=null,between=[];for(const e of receipts){if(anchor)between.push(e);if(!e.full_tank)continue;if(anchor&&inside(e.occurred_at)){const a=n(anchor.odometer),b=n(e.odometer);if(a!=null&&b!=null&&b>a&&between.every(x=>n(x.litres)>0)){const l=sum(between.map(x=>n(x.litres)));cycles.push({end:e.occurred_at,km:b-a,litres:l,rate:100*l/(b-a),cost:between.every(x=>n(x.total)!=null)?sum(between.map(x=>n(x.total))):null,partialFills:between.length-1})}}anchor=e;between=[]}
 const tankKm=cycles.filter(c=>c.partialFills===0).map(c=>c.km);
 const trips=recorded.filter(r=>inside(r.occurred_at)&&n(r.distance)>=0),heat=Array.from({length:7},()=>Array(12).fill(0)),weekday=Array(7).fill(0),hours=Array(12).fill(0);
 for(const t of trips){const p=local(t.occurred_at);if(!p)continue;const w=(new Date(p.day+"T00:00:00Z").getUTCDay()+6)%7;heat[w][Math.floor(p.hour/2)]++;weekday[w]+=n(t.distance);hours[Math.floor(p.hour/2)]++}
 const distribution=trips.filter(t=>n(t.distance)>0&&n(t.litres)!=null).map(t=>100*n(t.litres)/n(t.distance)).sort((a,b)=>a-b);
 const quantile=q=>{if(!distribution.length)return null;const i=(distribution.length-1)*q,j=Math.floor(i);return distribution[j]+(distribution[Math.min(j+1,distribution.length-1)]-distribution[j])*(i-j)};
 const rolling=[7,30,90].map(days=>{const end=Date.parse(hi+"T00:00:00Z"),start=new Date(end-(days-1)*86400000).toISOString().slice(0,10),r=enriched.filter(x=>local(x.end).day>=start),f=r.filter(x=>x.used!=null);const km=sum(f.map(x=>x.km));return{days,km:sum(r.map(x=>x.km)),rate:km?100*sum(f.map(x=>x.used))/km:null}});
 const range=total.rate>0&&capacity>0?100*capacity/total.rate:null;
 return {total,periods,cycles,averageTankKm:tankKm.length?sum(tankKm)/tankKm.length:null,tankSamples:tankKm.length,range,price:priceAt(hi+"T23:59:59+01:00"),heat,weekday,hours,tripCount:trips.length,distribution,median:quantile(.5),p10:quantile(.1),p90:quantile(.9),rolling,activeDays:new Set(trips.map(t=>local(t.occurred_at).day)).size,longest:trips.length?Math.max(...trips.map(t=>n(t.distance))):null};
}
const api={calculate,local,key};if(typeof module!=="undefined")module.exports=api;else root.OctaviDashboard=api;
})(typeof globalThis!=="undefined"?globalThis:this);