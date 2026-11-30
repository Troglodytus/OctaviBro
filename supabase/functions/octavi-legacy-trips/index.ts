// Optional, explicitly requested MySkoda historical trip retrieval / import.
import { parseTrips } from "./parser.ts";
const URL_BASE=Deno.env.get("SUPABASE_URL")!;
const SERVICE=Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const ANON=Deno.env.get("SUPABASE_ANON_KEY")!;
const origin="https://troglodytus.github.io";
const headers={"Access-Control-Allow-Origin":origin,"Access-Control-Allow-Headers":"authorization, apikey, content-type, x-client-info","Access-Control-Allow-Methods":"POST, OPTIONS","Vary":"Origin","Cache-Control":"no-store","Content-Type":"application/json"};
const reply=(status:number,obj:unknown)=>new Response(JSON.stringify(obj),{status,headers});
async function db(path:string,method="GET",body?:unknown,prefer="return=minimal"){
 const r=await fetch(URL_BASE+"/rest/v1/"+path,{method,headers:{apikey:SERVICE,Authorization:"Bearer "+SERVICE,"Content-Type":"application/json",Prefer:prefer},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
 if(!r.ok)throw Error("database");const s=await r.text();return s?JSON.parse(s):null;
}
Deno.serve(async req=>{
 if(req.headers.get("origin")&&req.headers.get("origin")!==origin)return reply(403,{error:"Origin not allowed"});
 if(req.method==="OPTIONS")return new Response(null,{status:204,headers});
 if(req.method!=="POST")return reply(405,{error:"POST only"});
 try{
 const auth=req.headers.get("authorization")||"";
 if(!auth.startsWith("Bearer "))return reply(401,{error:"Sign in"});
 const u=await fetch(URL_BASE+"/auth/v1/user",{headers:{apikey:ANON,Authorization:auth},signal:AbortSignal.timeout(10000)});
 if(!u.ok)return reply(401,{error:"Invalid session"});
 const uid=(await u.json()).id;
 if(typeof uid!=="string"||!/^[a-f0-9-]{36}$/.test(uid))return reply(403,{error:"Unauthorized"});
 const owners=await db("octavi_owner?select=user_id");
 if(owners?.length!==1||owners[0].user_id!==uid)return reply(403,{error:"Account not authorized"});
 const text=await req.text();if(text.length>5000000)return reply(413,{error:"Import exceeds 5 MB"});
 let body;try{body=JSON.parse(text)}catch{return reply(400,{error:"Invalid JSON"})}
 let payload;
 if(body?.action==="sync"){
  const token=(Deno.env.get("MYSKODA_ACCESS_TOKEN")||"").trim();
  const vin=(Deno.env.get("SKODA_VIN")||"").trim().toUpperCase();
  if(!token||!/^[A-HJ-NPR-Z0-9]{17}$/.test(vin)||/[\r\n]/.test(token))return reply(409,{error:"Optional legacy access token is not configured. Import a local trip JSON instead."});
  const days=Number(body.days??7);if(!Number.isInteger(days)||days<1||days>30)return reply(400,{error:"Choose 1–30 days"});
  const end=new Date(),start=new Date(end.getTime()-days*86400000);
  const query=new URLSearchParams({timezone:"Europe/Berlin",from:start.toISOString(),to:end.toISOString()});
  const r=await fetch("https://mysmob.api.connect.skoda-auto.cz/api/v1/trip-statistics/"+vin+"/single-trips?"+query,{headers:{Authorization:"Bearer "+token,Accept:"application/json"},redirect:"error",signal:AbortSignal.timeout(30000)});
  if(!r.ok)return reply(409,{error:r.status===401||r.status===403?"Legacy access expired or denied; renew locally or use JSON import. No retry.":"Legacy service returned HTTP "+r.status+". No retry.",legacy_status:r.status});
  payload=await r.json();
 }else if(body?.action==="import"){payload=body.payload}
 else return reply(400,{error:"Unknown action"});
 let parsed;try{parsed=parseTrips(payload)}catch{return reply(422,{error:"Invalid MySkoda single-trip payload"})}
 if(parsed.rows.length){
  // ID is the stable upstream key. One atomic upsert, owner assigned on server.
  await db("octavi_legacy_trips?on_conflict=user_id,id","POST",parsed.rows.map((r:any)=>({...r,user_id:uid,received_at:new Date().toISOString()})),"resolution=merge-duplicates,return=minimal");
 }
 return reply(200,{saved:parsed.rows.length,skipped:parsed.skipped,duplicates:parsed.duplicates,total:parsed.total,source:body.action});
 }catch{return reply(502,{error:"Legacy import or sync failed safely. Existing trips preserved; no automatic retry."})}
});
