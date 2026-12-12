#!/usr/bin/env python3
"""位置（緯度経度）の点検。js/data.js の位置を、書いてある住所を国土地理院の住所検索で引いた位置と比べる。

使い方：python3 tools/geo_audit.py        （結果を tools/geo_audit.md に書く）
決まり（CLAUDE.md の「位置は住所から引く」と同じ）：住所検索の結果に番地・号の数字があるときだけ比べる。
150m以上ずれているものを「ずれ」として出す。広い施設は住所の位置が敷地の真ん中からずれるので、自動では直さない。
"""
import json, os, re, subprocess, sys, time, math, urllib.parse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = "/tmp/gsi_cache.json"
JS = r"""
const fs=require('fs');global.window={};global.document={};
const src=fs.readFileSync(process.argv[1],'utf8')+'\n'+fs.readFileSync(process.argv[1].replace(/data\.js$/,'data-more.js'),'utf8');
eval(src.replace(/^const |^let /gm,'var '));
const out=[];
const ADR=/横浜市([^\s、。（()）・]{1,4}区)\s*([^\s、。（()）・]*?[一-龥ぁ-んァ-ヶー々ヶケ]\d+(?:[-－]\d+)*)/;
// SPOT_GEO（授乳室などの施設）
const sg0=src.indexOf('const SPOT_GEO'), sg1=src.indexOf('\n};',sg0), sgb=src.slice(sg0,sg1);
for(const [n,g] of Object.entries(SPOT_GEO)){
  const i=sgb.indexOf(JSON.stringify(n)+':['); let line=i<0?'':sgb.slice(i,sgb.indexOf('\n',i)<0?sgb.length:sgb.indexOf('\n',i));
  const cm=(line.slice(line.indexOf(']')+1).split(/,\s*"/)[0].match(/\/\*([^*]*)\*\//)||[])[1]||'';
  const a=SPOT_ADDR[n]; out.push({kind:'授乳室など', n, g, ward:a&&a.ward, st:a&&a.st, note:cm.trim()});
}
for(const [arr,kind] of [[KIDS_SHOPS,'ごはん'],[CLOTHES,'服・靴'],[BABYFOOD_SHOPS,'ごはん'],[FOOD_COURTS,'フードコート'],[BIKE_LOTS,'駐輪場']]){
  for(const x of arr){ let ward=x.ward, st=null;
    const t=(x.addr||'')+' '+(x.k||'')+' '+(x.d||'');
    const m=t.match(ADR); if(m){ward=m[1]; st=m[2].replace(/－/g,'-');}
    out.push({kind,n:x.n,g:x.g||null,ward,st,note:x.gsrc||''});
  }
}
// VENUE_GEO（イベントの会場）
const used=new Map();
for(const e of EVENTS){ const s=(e.venue||'')+' '+e.t; const hit=VENUE_GEO.find(([r])=>r.test(s)); const key=hit?hit[0].source:null;
  if(!key){ out.push({kind:'イベント（位置なし）',n:e.t,g:null,ward:e.ward,st:null,note:e.venue}); continue; }
  if(!used.has(key)) used.set(key,{g:hit[1],evs:[]}); used.get(key).evs.push(e); }
const cut=src.indexOf('以下は以前からのおおよその位置');
for(const [key,v] of used){ let ward=null,st=null;
  for(const e of v.evs){ const m=((e.venue||'').match(ADR)); if(m){ward=m[1];st=m[2];break;}
    const m2=(e.venue||'').match(/（(?:[^（）]*?)([^\s（）、・]*?[一-龥ぁ-んァ-ヶー々ヶケ]\d+(?:-\d+)+)/); if(m2){ward=e.ward;st=m2[1];break;} }
  const pos=src.indexOf('[/'+key+'/'); const ln=pos<0?'':src.slice(pos,src.indexOf('\n',pos)); const cmm=(ln.match(/\/\*([^*]*)\*\//)||[])[1]||'';
  out.push({kind:'イベント会場',n:'/'+key+'/（'+v.evs.length+'件：'+v.evs[0].t.slice(0,30)+'）',g:v.g,ward,st,note:cmm.trim()||(pos>cut?'以前からのおおよその位置':'')});
}
process.stdout.write(JSON.stringify(out));
"""
def gsi(q, cache):
    if q in cache: return cache[q]
    r = subprocess.run(["curl", "-s", "-m", "20", "https://msearch.gsi.go.jp/address-search/AddressSearch?q=" + urllib.parse.quote(q)], capture_output=True, text=True).stdout
    try: j = json.loads(r)
    except Exception: return None
    cache[q] = j; time.sleep(0.12); return j
def main():
    recs = json.loads(subprocess.run(["node", "-e", JS, os.path.join(ROOT, "js", "data.js")], capture_output=True, text=True, check=True).stdout)
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    for x in recs:
        x["res"] = None
        if not x["g"]: x["stat"] = "位置なし"; continue
        if re.search("プラスコード", x.get("note") or ""): x["stat"] = "利用者のプラスコード"; continue
        if not x.get("st") and re.search("国土地理院", x.get("note") or ""): x["stat"] = "合っている"; continue
        if not (x.get("st") and x.get("ward")): x["stat"] = "住所なし"; continue
        if x["st"].startswith(x["ward"]): x["st"] = x["st"][len(x["ward"]):]
        x["st"] = re.sub(r"^.*?(?:区)", "", x["st"]) if re.match(r"^\S{1,4}区", x["st"]) else x["st"]
        j = gsi("横浜市" + x["ward"] + x["st"], cache) or []
        hit = next((h for h in j if x["ward"] in h["properties"]["title"] and re.search(r"[０-９0-9]+(番|号)", h["properties"]["title"])), None)
        if not hit: x["stat"] = "住所検索で番地まで出ない"; continue
        lo, la = hit["geometry"]["coordinates"]
        d = math.hypot((la - x["g"][0]) * 111000, (lo - x["g"][1]) * 91000)
        x["res"] = [round(la, 6), round(lo, 6), hit["properties"]["title"].replace("神奈川県横浜市", ""), round(d)]
        x["stat"] = "ずれ" if d >= 150 else "合っている"
    json.dump(cache, open(CACHE, "w"), ensure_ascii=False)
    json.dump(recs, open("/tmp/geo_audit.json", "w"), ensure_ascii=False)
    from collections import Counter, defaultdict
    L = ["# 位置の点検（tools/geo_audit.py）", "", "国土地理院の住所検索（番地・号まで出たもの）と比べた結果。ずれ＝150m以上。", ""]
    kinds = list(dict.fromkeys(x["kind"] for x in recs))
    L.append("| 種類 | 全部 | プラスコード | 合っている | ずれ | 住所なし・番地まで出ない | 位置なし |"); L.append("|---|---|---|---|---|---|---|")
    for k in kinds:
        c = Counter(x["stat"] for x in recs if x["kind"] == k)
        L.append(f"| {k} | {sum(c.values())} | {c['利用者のプラスコード']} | {c['合っている']} | {c['ずれ']} | {c['住所なし'] + c['住所検索で番地まで出ない']} | {c['位置なし']} |")
    L += ["", "## ずれ（150m以上）", ""]
    for x in sorted([x for x in recs if x["stat"] == "ずれ"], key=lambda x: -x["res"][3]):
        L.append(f"- {x['res'][3]}m　{x['kind']}　{x['n']}（{x['ward']}{x['st']} → {x['res'][2]}）")
    L += ["", "## 位置なし", ""]
    for x in recs:
        if x["stat"] == "位置なし": L.append(f"- {x['kind']}　{x['n']}　{x.get('note') or ''}")
    L += ["", "## 住所がない・番地まで出ないので点検できていないもの（区ごと）", ""]
    by = defaultdict(list)
    for x in recs:
        if x["stat"] in ("住所なし", "住所検索で番地まで出ない") and not (x.get("note") and re.search("国土地理院|プラスコード|利用者", x["note"])):
            by[x.get("ward") or "区が分からない"].append(f"{x['kind']}：{x['n']}")
    for w in sorted(by):
        L.append(f"### {w}（{len(by[w])}）"); L += ["- " + s for s in by[w]]; L.append("")
    open(os.path.join(ROOT, "tools", "geo_audit.md"), "w").write("\n".join(L) + "\n")
    for k in kinds:
        c = Counter(x["stat"] for x in recs if x["kind"] == k); print(k, dict(c))
if __name__ == "__main__":
    main()
