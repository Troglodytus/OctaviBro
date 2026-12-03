// Manual sync or one authenticated daily cron attempt. No vehicle write endpoints.
const url=Deno.env.get("SUPABASE_URL")!;
const role=Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const anon=Deno.env.get("SUPABASE_ANON_KEY")!;
const origin="https://troglodytus.github.io";
const headers={"Access-Control-Allow-Origin":origin,"Access-Control-Allow-Headers":"authorization, apikey, content-type, x-client-info","Access-Control-Allow-Methods":"POST, OPTIONS","Vary":"Origin","Cache-Control":"no-store","Content-Type":"application/json"};
const reply=(status:number,data:unknown)=>new Response(JSON.stringify(data),{status,headers});
const db=async(path:string,method="GET",body?:unknown,prefer="return=minimal")=>{
 const r=await fetch(url+"/rest/v1/"+path,{method,headers:{apikey:role,Authorization:"Bearer "+role,"Content-Type":"application/json",Prefer:prefer},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(10000)});
 if(!r.ok)throw Error("database"); const t=await r.text();return t?JSON.parse(t):null;
};
const pick=(o:any,keys:string[])=>Object.fromEntries(keys.filter(k=>["number","string","boolean"].includes(typeof o?.[k])).map(k=>[k,o[k]]));
const safe=(o:any,keys:string[])=>Object.fromEntries(Object.entries(pick(o,keys)).filter(([k,v])=>typeof v!=="string"||/^[A-Z0-9_ -]{1,60}$/i.test(v as string)));
function delay(v:string|null){if(!v)return 0;const n=Number(v);return Number.isFinite(n)?Math.max(0,n):Math.max(0,(Date.parse(v)-Date.now())/1000)||0}
Deno.serve(async req=>{
 if(req.headers.get("origin")&&req.headers.get("origin")!==origin)return reply(403,{error:"Origin not allowed"});
 if(req.method==="OPTIONS")return new Response(null,{status:204,headers});
 if(req.method!=="POST")return reply(405,{error:"POST only"});
 let uid="", token="", claimed=false, cooldown=0, status:any={error:"Sync failed"},success=false,dailyDay="",dailyOutcome="failed",usableCount=0;
 try{
  const cron=req.headers.get("x-octavi-cron");
  if(cron!==null){
    if(!/^[a-f0-9]{64}$/.test(cron))return reply(403,{error:"Invalid schedule"});
    uid=await db("rpc/octavi_daily_authorize","POST",{p_token:cron});
    if(!uid)return reply(403,{error:"Schedule denied or already attempted"});
    dailyDay=new Date().toISOString().slice(0,10);
    try{await db("octavi_daily_history?on_conflict=user_id,day_utc","POST",[{user_id:uid,day_utc:dailyDay,outcome:"started"}],"resolution=ignore-duplicates,return=minimal");}catch{/* telemetry must not block retrieval */}
  }else{
  const auth=req.headers.get("authorization")||"";
  if(!auth.startsWith("Bearer "))return reply(401,{error:"Sign in"});
  const user=await fetch(url+"/auth/v1/user",{headers:{apikey:anon,Authorization:auth},signal:AbortSignal.timeout(10000)});
  if(!user.ok)return reply(401,{error:"Invalid session"});
  uid=(await user.json()).id;
  }
  if(!/^[a-f0-9-]{36}$/.test(uid))return reply(403,{error:"Unauthorized"});
  const owners=await db("octavi_owner?select=user_id&user_id=eq."+uid);
  if(!owners?.length)return reply(403,{error:"Account not authorized"});
  const vin=(Deno.env.get("SKODA_VIN")||"").trim().toUpperCase(),key=(Deno.env.get("SKODA_API_KEY")||"").trim();
  if(!/^[A-HJ-NPR-Z0-9]{17}$/.test(vin)||!key||/[\r\n]/.test(key))return reply(503,{error:"Set SKODA_VIN and SKODA_API_KEY in Supabase secrets"});
  token=crypto.randomUUID();
  claimed=await db("rpc/octavi_claim","POST",{p_user:uid,p_token:token});
  if(!claimed){dailyOutcome="skipped";return reply(429,{error:"Another sync is running or Škoda cooldown is active"});}
  const target="https://public.api.connect.skoda-auto.cz/api/v1/vehicles/"+vin+"?include=status%2CfuelStatus%2Codometer%2CactiveVentilation%2CparkingPosition";
  const r=await fetch(target,{method:"GET",headers:{"X-API-Key":key,Accept:"application/json"},redirect:"error",signal:AbortSignal.timeout(30000)});
  cooldown=delay(r.headers.get("Retry-After"));
  if(r.status===429||r.headers.get("RateLimit-Remaining")==="0")cooldown=Math.max(cooldown,delay(r.headers.get("RateLimit-Reset")));
  status={http_status:r.status,remaining:r.headers.get("RateLimit-Remaining"),errors:[],trigger:cron!==null?"daily":"manual"};
  if(!r.ok)return reply(502,{...status,error:"Škoda rejected request; no retry"});
  const p=await r.json();if(!p.vehicle||typeof p.vehicle!=="object")return reply(502,{error:"Unexpected vehicle response"});
  const codes=(Array.isArray(p.errors)?p.errors:[]).map((e:any)=>e?.type).filter((e:any)=>typeof e==="string"&&/^[A-Z_]{1,80}$/.test(e));
  status.errors=codes;
  status.version="parking-v3";
  status.section_diagnostics={};
  const rows=[];
  const observedAt=new Date().toISOString();
  for(const [section,prefix] of [["status","VEHICLE_STATUS"],["fuelStatus","FUEL_STATUS"],["odometer","ODOMETER"],["activeVentilation","ACTIVE_VENTILATION"],["parkingPosition","PARKING_POSITION"]]){
   const s=p.vehicle[section];
   if(!s||typeof s!=="object"||Array.isArray(s)){status.section_diagnostics[section]="omitted_or_null";continue;}
   if(codes.some((c:string)=>c.startsWith(prefix+"_"))){status.section_diagnostics[section]="section_error";continue;}
   const ts=s.carCapturedTimestamp;
   const hasCapture=typeof ts==="string"&&/(Z|[+-]\d\d:\d\d)$/.test(ts)&&Number.isFinite(Date.parse(ts))&&Date.parse(ts)<=Date.now()+300000;
   if(!hasCapture&&section!=="parkingPosition"){status.section_diagnostics[section]="missing_or_invalid_capture_time";continue;}
   const recordedAt=hasCapture?new Date(ts).toISOString():observedAt;
   let data:any;
   if(section==="status")data={overall:safe(s.overall,["doorsLocked","locked","doors","windows","lights","reliableLockStatus"]),detail:safe(s.detail,["sunroof","trunk","bonnet"])};
   else if(section==="fuelStatus")data={...safe(s,["adBlueRange","carType","totalRangeInKm"]),primaryEngineRange:safe(s.primaryEngineRange,["currentFuelLevelInPercent","currentSoCInPercent","engineType","remainingRangeInKm"]),secondaryEngineRange:safe(s.secondaryEngineRange,["currentFuelLevelInPercent","engineType","remainingRangeInKm"])};
   else if(section==="odometer")data=pick(s,["mileageInKm"]);
   else if(section==="parkingPosition"){
     data={...safe(s,["state"]),time_basis:hasCapture?"vehicle_capture":"retrieved_at"};
     const lat=s.gpsCoordinates?.latitude,lon=s.gpsCoordinates?.longitude;
     if(s.state!=="IN_MOTION"&&typeof lat==="number"&&typeof lon==="number"&&Number.isFinite(lat)&&Number.isFinite(lon)&&Math.abs(lat)<=90&&Math.abs(lon)<=180){
       data.latitude=lat;data.longitude=lon;
       // Retain a same-response odometer anchor, including when a round trip ends at the same parking spot.
       const o=p.vehicle.odometer,ot=o?.carCapturedTimestamp,km=o?.mileageInKm;
       if(!codes.some((c:string)=>c.startsWith("ODOMETER_"))&&typeof km==="number"&&Number.isFinite(km)&&km>=0&&typeof ot==="string"&&Number.isFinite(Date.parse(ot))&&Date.parse(ot)<=Date.now()+300000&&(!hasCapture||Math.abs(Date.parse(ot)-Date.parse(ts))<=120000)){
         data.odometer_km=km;data.odometer_captured_at=new Date(ot).toISOString();data.odometer_basis="same_response";
       }
     }
     status.section_diagnostics[section]=s.state==="IN_MOTION"?"in_motion_no_position":data.latitude===undefined?"no_coordinates":hasCapture?"coordinates_with_capture_time":"coordinates_with_retrieval_time";
     // Without a capture timestamp, the reported location may be cached; avoid repeatedly recording identical observations.
     if(!hasCapture){
       const prior=await db("octavi_snapshots?select=data&user_id=eq."+uid+"&section=eq.parkingPosition&order=captured_at.desc&limit=1");
       const old=prior?.[0]?.data;
       if(old&&old.state===data.state&&old.latitude===data.latitude&&old.longitude===data.longitude&&old.odometer_km===data.odometer_km){status.section_diagnostics[section]+="_unchanged";continue;}
     }
   }else data=safe(s,["state","durationInSeconds"]);
   if(!status.section_diagnostics[section])status.section_diagnostics[section]="usable";
   rows.push({user_id:uid,section,captured_at:recordedAt,data});
  }
  if(rows.length)await db("octavi_snapshots?on_conflict=user_id,section,captured_at","POST",rows,"resolution=ignore-duplicates,return=minimal");
  usableCount=Object.values(status.section_diagnostics).filter(v=>v==="usable"||String(v).startsWith("coordinates_with")).length;
  dailyOutcome=usableCount?"data_received":"no_vehicle_data";
  success=usableCount>0;status.sections=rows.map(r=>r.section);
  // Weather is a separate best-effort public request, using a coarse 0.1-degree grid only.
  const park=p.vehicle.parkingPosition;
  const lat=park?.gpsCoordinates?.latitude,lon=park?.gpsCoordinates?.longitude;
  if(park?.state==="PARKED"&&typeof lat==="number"&&typeof lon==="number"&&Math.abs(lat)<=90&&Math.abs(lon)<=180){
    try{
      const hour=observedAt.slice(0,13)+":00:00Z";
      const existing=await db("octavi_snapshots?select=id&user_id=eq."+uid+"&section=eq.weather&captured_at=eq."+encodeURIComponent(hour)+"&limit=1");
      if(!existing?.length){
        const q=new URLSearchParams({latitude:(Math.round(lat*10)/10).toFixed(1),longitude:(Math.round(lon*10)/10).toFixed(1),current:"temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,weather_code",timezone:"UTC"});
        const w=await fetch("https://api.open-meteo.com/v1/forecast?"+q,{redirect:"error",signal:AbortSignal.timeout(6000)});
        if(w.ok){
          const j=await w.json(),v=j.current;
          if(v&&typeof v.temperature_2m==="number"){
            await db("octavi_snapshots?on_conflict=user_id,section,captured_at","POST",[{user_id:uid,section:"weather",captured_at:hour,data:{...pick(v,["temperature_2m","relative_humidity_2m","precipitation","wind_speed_10m","weather_code"]),source:"Open-Meteo",time_basis:"retrieval_hour",location_basis:"coarse_parking_grid"}}],"resolution=ignore-duplicates,return=minimal");
            status.weather="stored";
          }
        }
      }else status.weather="cached";
    }catch{status.weather="unavailable";}
  }return reply(200,status);
 }catch{return reply(502,{error:"Sync failed safely. No automatic retry."});}
 finally{if(dailyDay&&uid){try{await db("octavi_daily_history?user_id=eq."+uid+"&day_utc=eq."+dailyDay,"PATCH",{outcome:dailyOutcome,http_status:status.http_status??null,usable_sections:usableCount,note:dailyOutcome==="data_received"?"Usable vehicle sections; may be cached":dailyOutcome==="no_vehicle_data"?"No usable vehicle sections returned":dailyOutcome==="skipped"?"Lease or server cooldown":"Request failed; no retry"});}catch{/* telemetry only */}}if(claimed){try{await db("octavi_sync_state?user_id=eq."+uid+"&lease_token=eq."+token,"PATCH",{lease_until:new Date().toISOString(),lease_token:null,cooldown_until:new Date(Date.now()+cooldown*1000).toISOString(),last_status:status,...(success?{last_success:new Date().toISOString()}:{})});}catch{/* lease expires safely */}}}
});