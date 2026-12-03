// Parse only documented MySkoda single-trip fields; never retain raw account data.
const numeric=(v,lo,hi)=>typeof v==="number"&&Number.isFinite(v)&&v>=lo&&v<=hi?v:null;
const currency=v=>typeof v==="string"&&/^[A-Z]{3}$/.test(v)?v:null;
const berlin=new Intl.DateTimeFormat("en-GB",{timeZone:"Europe/Berlin",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"});
function localTimestamp(date,clock){
 if(typeof date!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(date)||typeof clock!=="string")return null;
 if(/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(clock)){const t=Date.parse(clock);return Number.isFinite(t)?new Date(t).toISOString():null}
 if(!/^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?$/.test(clock))return null;
 const h=clock.length===5?clock+":00":clock;
 const base=Date.parse(date+"T"+h+"Z");if(!Number.isFinite(base))return null;
 const candidates=[60,120].map(offset=>new Date(base-offset*60000)).filter(d=>{const p=Object.fromEntries(berlin.formatToParts(d).map(x=>[x.type,x.value]));return p.year+"-"+p.month+"-"+p.day===date&&p.hour+":"+p.minute+":"+p.second===h});
 return candidates.length===1?candidates[0].toISOString():null; // ambiguous DST times are skipped, not guessed
}
function parseTrips(payload){
 if(!payload||!Array.isArray(payload.dailyTrips))throw Error("Expected MySkoda dailyTrips array");
 const rows=new Map();let skipped=0,duplicates=0,total=0;
 for(const d of payload.dailyTrips){if(!Array.isArray(d?.trips))continue;for(const t of d.trips){
  if(++total>5000)throw Error("Maximum 5000 trips per import");
  const key=t?.id,end=localTimestamp(d.date,t?.endTime),distance=numeric(t?.mileageInKm,0,5000),rate=numeric(t?.averageFuelConsumption,0,200);
  if(typeof key!=="string"||!key.trim()||key.length>128||!end||distance===null||Date.parse(end)>Date.now()+300000){skipped++;continue}
  const litres=rate===null?null:distance*rate/100;
  const row={id:key,occurred_at:end,local_date:d.date,end_local_time:t.endTime,distance,duration_min:numeric(t.travelTimeInMin,0,10080),average_consumption:rate,average_speed:numeric(t.averageSpeedInKmph,0,300),litres:litres===null||litres>10000?null:Math.round(litres*1e5)/1e5,start_mileage:numeric(t.startMileageInKm,0,3000000),end_mileage:numeric(t.endMileageInKm,0,3000000),fuel_cost:numeric(t.cost?.fuelCost?.cost,0,1000000),fuel_currency:currency(t.cost?.fuelCost?.costCurrency),price_per_unit:numeric(t.cost?.fuelCost?.pricePerUnit,0,10000),total_cost:numeric(t.cost?.totalCost,0,1000000),total_currency:currency(t.cost?.totalCostCurrency)};
  if(rows.has(key))duplicates++;rows.set(key,row)
 }}
 return{rows:[...rows.values()],skipped,duplicates,total}
}
if(typeof module!=="undefined")module.exports={parseTrips,localTimestamp};
