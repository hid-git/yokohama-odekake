// 施設（BABY）が、位置とちがうエリアの欄に入っていないか調べる：node tools/area_audit.js （2026年12月18日、泉区の施設75か所が「港南台」に入っていたのを直したときに作った）
const vm=require('vm'),fs=require('fs');const c={window:{},document:{},console};vm.createContext(c);
const s=fs.readFileSync('js/data.js','utf8');const an=(s.slice(0,s.indexOf('k:"kounandai"')).match(/const (\w+) = \[(?![\s\S]*const \w+ = \[)/)||[])[1];
vm.runInContext(s+`;globalThis.B=BABY;globalThis.A=${an};globalThis.G=SPOT_GEO;globalThis.V=VENUE_GEO`,c);
const d=(a,b)=>Math.hypot((a[0]-b[0])*111,(a[1]-b[1])*111*Math.cos(.618));
const geo=n=>c.G[n]||(c.V.find(([r])=>r.test(n))||[])[1];
const cen=Object.fromEntries(c.A.map(x=>[x.k,x]));
const mv=[];
for(const k in c.B){if(k=='hoji'||k=='other'||!cen[k])continue;for(const b of c.B[k]){const g=geo(b.n);if(!g)continue;const own=d(g,cen[k].c);const best=c.A.filter(x=>cen[x.k]).map(x=>[d(g,x.c),x.k]).sort((p,q)=>p[0]-q[0])[0];if(own>4&&own-best[0]>2)mv.push([k,best[1],own.toFixed(1),best[0].toFixed(1),b.n])}}
const h={};mv.forEach(m=>{const k=m[0]+'→'+m[1];(h[k]=h[k]||[]).push(m)});
if (!mv.length) console.log("エリアのずれなし"); for(const k in h)console.log(k,h[k].length,h[k].slice(0,5).map(m=>m[4].slice(0,22)+' '+m[2]+'/'+m[3]).join(' ; '));

