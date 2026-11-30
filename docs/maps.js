/* OSM raster viewer with attribution and coordinate fallback. No vehicle requests. */
(function(root){
"use strict";
const valid=p=>Array.isArray(p)&&p.length===2&&Number.isFinite(p[0])&&Number.isFinite(p[1])&&Math.abs(p[0])<=85&&Math.abs(p[1])<=180;
const world=(p,z)=>{const n=256*2**z,lat=p[0]*Math.PI/180;return[(p[1]+180)/360*n,(1-Math.log(Math.tan(lat)+1/Math.cos(lat))/Math.PI)/2*n]};
function mount(host,points=[],{height=230,connect=false}={}){
 const ps=points.filter(p=>valid(p.position));host.replaceChildren();
 if(!ps.length){const p=document.createElement("p");p.className="map-note";p.textContent="No position available.";host.append(p);return()=>host.replaceChildren()}
 const canvas=document.createElement("canvas");canvas.setAttribute("aria-label","Map of reported locations");canvas.setAttribute("role","img");const tools=document.createElement("div");tools.className="map-tools";const info=document.createElement("p");info.className="map-note";const attribution=document.createElement("a");attribution.href="https://www.openstreetmap.org/copyright";attribution.target="_blank";attribution.rel="noopener noreferrer";attribution.textContent="© OpenStreetMap contributors";
 host.append(canvas,tools,info);const ctx=canvas.getContext("2d");let active=true,zoom=14,center=world(ps[0].position,zoom),cache=new Map(),W=400,H=height;
 function fit(){const w=ps.map(p=>world(p.position,0));const xs=w.map(p=>p[0]),ys=w.map(p=>p[1]),dx=Math.max(...xs)-Math.min(...xs),dy=Math.max(...ys)-Math.min(...ys);zoom=ps.length===1?14:Math.max(1,Math.min(15,Math.floor(Math.log2(Math.min(Math.max(30,W-60)/Math.max(dx,.00001),(H-45)/Math.max(dy,.00001))))));center=[(Math.min(...xs)+Math.max(...xs))/2*2**zoom,(Math.min(...ys)+Math.max(...ys))/2*2**zoom];draw()}
 function draw(){if(!active)return;const dpr=Math.min(devicePixelRatio||1,2);canvas.width=Math.round(W*dpr);canvas.height=Math.round(H*dpr);ctx.setTransform(dpr,0,0,dpr,0,0);ctx.fillStyle="#26343e";ctx.fillRect(0,0,W,H);const left=center[0]-W/2,top=center[1]-H/2,n=2**zoom;let errors=0,loaded=0;for(let x=Math.floor(left/256);x<=Math.floor((left+W)/256);x++)for(let y=Math.floor(top/256);y<=Math.floor((top+H)/256);y++){if(y<0||y>=n)continue;const key=zoom+"/"+((x%n+n)%n)+"/"+y;let item=cache.get(key);if(!item){if(cache.size>=80)cache.delete(cache.keys().next().value);const img=new Image();item={img,state:"loading"};cache.set(key,item);img.onload=()=>{item.state="ok";draw()};img.onerror=()=>{item.state="error";draw()};img.referrerPolicy="strict-origin-when-cross-origin";img.src="https://tile.openstreetmap.org/"+key+".png"}const px=x*256-left,py=y*256-top;if(item.state==="ok"){ctx.drawImage(item.img,px,py,256,256);loaded++}else{ctx.strokeStyle="#42545f";ctx.strokeRect(px,py,256,256);if(item.state==="error")errors++}}
 const coords=ps.map(p=>{const [x,y]=world(p.position,zoom);return[x-left,y-top]});if(connect&&coords.length>1){ctx.beginPath();ctx.setLineDash([6,5]);ctx.strokeStyle="#e18a37";ctx.lineWidth=3;coords.forEach((p,i)=>i?ctx.lineTo(...p):ctx.moveTo(...p));ctx.stroke();ctx.setLineDash([])}
 coords.forEach(([x,y],i)=>{if(x<0||y<0||x>W||y>H)return;ctx.beginPath();ctx.arc(x,y,7,0,Math.PI*2);ctx.fillStyle=i===0?"#417b65":"#e18a37";ctx.fill();ctx.strokeStyle="#fff";ctx.lineWidth=2;ctx.stroke();ctx.font="bold 11px system-ui";ctx.fillStyle="#131b22";ctx.fillText(String(i+1),x+10,y-8)});
 info.textContent=errors?"Some map tiles unavailable; coordinates remain valid.":loaded?"":"Loading map tiles…";info.hidden=!info.textContent;
 }
 const button=(label,fn)=>{const b=document.createElement("button");b.type="button";b.textContent=label;b.onclick=fn;tools.append(b)};
 function change(d){const z=Math.max(1,Math.min(18,zoom+d));center=center.map(v=>v*2**(z-zoom));zoom=z;draw()}
 button("+",()=>change(1));button("−",()=>change(-1));button("Fit",fit);tools.append(attribution);
 let drag=null;canvas.addEventListener("pointerdown",e=>{if(e.pointerType==="touch")return;drag=[e.clientX,e.clientY,...center];canvas.setPointerCapture(e.pointerId)});canvas.addEventListener("pointermove",e=>{if(drag){center=[drag[2]-e.clientX+drag[0],drag[3]-e.clientY+drag[1]];draw()}});canvas.addEventListener("pointerup",()=>drag=null);canvas.addEventListener("pointercancel",()=>drag=null);
 const resize=()=>{const width=host.clientWidth;if(width>0&&width!==W){W=width;fit()}};const observer=new ResizeObserver(resize);observer.observe(host);W=host.clientWidth||400;fit();
 return()=>{active=false;observer.disconnect();cache.clear();host.replaceChildren()};
}
root.OctaviMap={mount};
})(window);