#!/usr/bin/env python3
"""KidsTrip の個別ページを作る（毎日の更新で、commit の前に実行する）。

  python3 tools/build_pages.py

- index.html をブラウザで開いてデータ（js/data.js の EVENTS・BABY など）を読み、
  event/<ID>/index.html（イベントごと）と spot/<ID>/index.html（赤ちゃん設備のある施設ごと）を作る。
- 一覧から外れたイベント・施設のページは消さずに「掲載終了」のページにする（送られたリンクが切れないように）。
- sitemap.xml を全ページぶん作り直す。lastmod は中身が変わった日だけ新しくする（記録は tools/pages.json）。
- index.html の目印（<!--PAGES:START--> 〜 <!--PAGES:END-->、<!--LD:START--> 〜 <!--LD:END-->）の間を書き直す。
"""
import glob, datetime, hashlib, html, json, os, re, sys
import urllib.parse
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://kidstrip.jp/"
TODAY = datetime.date.today()
MANIFEST = os.path.join(ROOT, "tools", "pages.json")
TRACK_URL_RE = re.compile(r'const TRACK_URL = "([^"]*)"')
E = lambda s: html.escape(str(s if s is not None else ""), quote=True)


def hash_id(t):  # index.html の hashId と同じ（FNV-1a 32bit → 36進数）
    h = 0x811c9dc5
    for ch in t:
        h ^= ord(ch)
        h = (h * 16777619) & 0xffffffff
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while True:
        h, r = divmod(h, 36)
        out = digits[r] + out
        if h == 0:
            return out


def load_data():
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = b.new_page()
        pg.goto("file://" + os.path.join(ROOT, "index.html"))
        pg.wait_for_timeout(800)
        # お店・服のお店・施設の住所は js/data-more.js にあり、はじめの表示のあとで読む（2026年12月12日に分けた）ので、届くまで待つ
        pg.evaluate("() => (typeof loadMore === 'function' ? loadMore() : null)")
        pg.wait_for_function("typeof KIDS_SHOPS !== 'undefined' && typeof SPOT_ADDR !== 'undefined'", timeout=20000)
        d = pg.evaluate("""() => ({
          // 2か月より先の日（js/app.js の RANGE_END で laterDays に分けたもの）も個別ページ・構造化データには戻す（2026年12月9日。先の日だけのイベントが通年施設あつかいになっていたため）
          events: EVENTS.map(e => Object.assign({}, e, { area: FOOD_OF[e.t] || "", days: (e.days || []).concat(e.laterDays || []) })),
          baby: BABY,
          chains: (typeof BABYFOOD_CHAINS !== "undefined" ? BABYFOOD_CHAINS : []).map(c => ({ n: c.n, t: c.t || "", src: c.src || "", url: c.url || "" })),
          shops: KIDS_SHOPS.map(x => ({ n: x.n, gen: x.gen || "", k: x.k || "", tags: x.tags || [], src: x.src || "", ward: x.ward || "", url: x.url || "", d: x.d || "", g: x.g || null })),
          areas: Object.assign(Object.fromEntries(FOOD_AREAS.map(a => [a.k, (FOOD[a.k] && FOOD[a.k].name) || a.name || ""])), { hoji: "法事・お葬式のとき（葬祭ホール）" }),
          rain: RAIN_LABEL,
          weekends: WEEKENDS,
          // 個別ページを厚くするための、データから出せる周りの情報（推測はしない）
          extra: (() => {
            const strip = h => (h || "").split(/<[^>]+>/).map(x => x.trim()).filter(Boolean);
            const mins = (a, b) => Math.max(1, Math.round(distM(a, b) * 1.3 / 70));
            const ev = {}, sp = {};
            // 施設の位置：SPOT_GEO にないものは、会場の位置（VENUE_GEO）の名前で引く
            const SPOT_GEO_ALL = {};
            // 法事・お葬式のとき（BABY.hoji）の施設は、イベントの「近くのおむつ替え」には出さない（利用者の希望、2026年12月5日）
            Object.entries(BABY).forEach(([k, list]) => { if (k === "hoji") return; list.forEach(b => { const g = SPOT_GEO[b.n] || (VENUE_GEO.find(([re]) => re.test(b.n)) || [])[1]; if (g) SPOT_GEO_ALL[b.n] = g; }); });
            EVENTS.forEach(e => {
              const k = accessKey(e), a = k ? ACCESS[k] : null, g = venueGeo(e);
              ev[e.id] = {
                geo: g || null,
                acc: strip(accPoints(e, k, a)),
                food: kidsFoodNear(e).slice(0, 8).map(x => ({ n: x.sh.n, gen: x.sh.gen || "", min: x.min, tags: x.sh.tags.slice(0, 3) })),
                courts: foodCourtNear(e).slice(0, 3).map(x => ({ n: x.c.n, min: x.min })),
                clothes: g ? CLOTHES.filter(c => c.g).map(c => ({ n: c.n, url: c.url, hours: c.hours, kinds: c.kinds || [], min: mins(g, c.g) })).filter(x => x.min <= 15).sort((p, q) => p.min - q.min).slice(0, 5) : [],
                spots: g ? Object.entries(SPOT_GEO_ALL).map(([n, sg]) => ({ n, min: mins(g, sg) })).filter(x => x.min <= 10).sort((p, q) => p.min - q.min).slice(0, 6) : [],
                // 歩いて10分以内に1つもないとき（郊外の会場）は、いちばん近いものを距離つきで出す（2026年12月6日。下位の薄いページを厚くするため）
                farSpots: g ? Object.entries(SPOT_GEO_ALL).map(([n, sg]) => ({ n, km: Math.round(distM(g, sg) / 100) / 10 })).filter(x => x.km <= 5).sort((p, q) => p.km - q.km).slice(0, 4) : [],
                farFood: g ? KIDS_SHOPS.filter(sh => sh.g).map(sh => ({ n: sh.n, gen: sh.gen || "", km: Math.round(distM(g, sh.g) / 100) / 10, tags: sh.tags.slice(0, 2) })).filter(x => x.km <= 5).sort((p, q) => p.km - q.km).slice(0, 4) : [],
              };
            });
            const seen = new Set();
            Object.values(BABY).forEach(list => list.forEach(b => {
              if (seen.has(b.n)) return; seen.add(b.n);
              const g = SPOT_GEO[b.n] || (VENUE_GEO.find(([re]) => re.test(b.n)) || [])[1]; const p = PAPA[b.n];
              sp[b.n] = {
                geo: g || null,
                // 座標の出どころ：own＝施設の名前で登録（未確認）、borrowed＝会場の名前のパターンで借りた、official＝公式で確かめた
                geoSrc: !g ? "" : (typeof GEO_SRC !== "undefined" && GEO_SRC[b.n] === "official") ? "official" : SPOT_GEO[b.n] ? "own" : "borrowed",
                addr: (typeof SPOT_ADDR !== "undefined" && SPOT_ADDR[b.n]) || null,
                papa: p ? { label: PAPA_LABEL[p.v] || "", t: p.t || "" } : null,
                food: g ? KIDS_SHOPS.filter(sh => sh.g).map(sh => ({ n: sh.n, gen: sh.gen || "", min: mins(g, sh.g), tags: sh.tags.slice().sort((p, q) => (/離乳食|温め/.test(q) ? 1 : 0) - (/離乳食|温め/.test(p) ? 1 : 0)).slice(0, 3) })).filter(x => x.min <= 10).sort((p, q) => p.min - q.min).slice(0, 8) : [],
                courts: g ? FOOD_COURTS.map(c => ({ n: c.n, min: mins(g, c.g) })).filter(x => x.min <= 10).sort((p, q) => p.min - q.min).slice(0, 3) : [],
                farFood: g ? KIDS_SHOPS.filter(sh => sh.g).map(sh => ({ n: sh.n, gen: sh.gen || "", km: Math.round(distM(g, sh.g) / 100) / 10, tags: sh.tags.slice(0, 2) })).filter(x => x.km <= 5).sort((p, q) => p.km - q.km).slice(0, 4) : [],
                farSpots: g ? Object.entries(SPOT_GEO_ALL).filter(([n]) => n !== b.n).map(([n, sg]) => ({ n, km: Math.round(distM(g, sg) / 100) / 10 })).filter(x => x.km > 0.7 && x.km <= 5).sort((p, q) => p.km - q.km).slice(0, 3) : [],
                clothes: g ? CLOTHES.filter(c => c.g).map(c => ({ n: c.n, url: c.url, hours: c.hours, kinds: c.kinds || [], min: mins(g, c.g) })).filter(x => x.min <= 15).sort((p, q) => p.min - q.min).slice(0, 5) : [],
                events: g ? EVENTS.map(e => ({ e, g2: venueGeo(e) })).filter(x => x.g2 && mins(g, x.g2) <= 15).map(x => ({ id: x.e.id, min: mins(g, x.g2) })).sort((p, q) => p.min - q.min).slice(0, 10) : [],
              };
            }));
            return { ev, sp };
          })(),
        })""")
        b.close()
    return d


def year_of(m):
    return TODAY.year if m >= TODAY.month - 1 else TODAY.year + 1


def iso(k):
    m, d = map(int, k.split("/"))
    return datetime.date(year_of(m), m, d)


def jp_date(k):
    dt = iso(k)
    return f"{dt.month}月{dt.day}日({'月火水木金土日'[dt.weekday()]})"


def when_text(e):
    if e["kind"] == "ongoing":
        return (e["period"] if ("確認" in e["period"] or "いつでも" in e["period"]) else "会期 " + e["period"]) if e.get("period") else "開催中"
    st = e.get("stop") or {}
    return "・".join(jp_date(k) + (f"（{st[k]}）" if k in st else "") for k in e["days"])


CSS = """
.finder{margin:12px 0 6px;display:flex;flex-wrap:wrap;gap:6px;align-items:center}.finder label{font-weight:700;font-size:.95em;width:100%}.finder input{flex:1;min-width:0;font-size:16px;padding:8px 10px;border:1px solid #c9d3dc;border-radius:8px}
.toc{margin:6px 0 12px;font-size:.9em;line-height:2}.toc a{display:inline-block;margin:0 8px 0 0;white-space:nowrap}
.gkcmp th[scope=row]{white-space:nowrap}.gkcmp td{font-size:.92em}
.fac li{padding:8px 10px;margin:6px 0}
.gk{list-style:none;padding:0}.gk li{border:1px solid #e5e5e5;border-radius:10px;padding:10px 12px;margin:8px 0;line-height:1.7}.gk h3{margin:0 0 2px;font-size:1.02em}
:root{--paper:#f8fafc;--card:#fff;--ink:#18222e;--muted:#5b6875;--line:#dde3e9;--accent:#0a6f95;--accent-soft:#e2f0f6;--ok:#2e7d4f;--bad:#b3372b}
.ksearch{display:flex;gap:6px;margin:8px 0 4px}.ksearch input{flex:1;min-width:0;font:inherit;font-size:16px;padding:9px 14px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--ink)}.ksearch button{font:inherit;font-size:14px;font-weight:700;padding:8px 16px;border:0;border-radius:999px;background:var(--accent);color:#fff;cursor:pointer}:root[data-theme="dark"] .ksearch button{color:#11171e}@media (prefers-color-scheme: dark){:root:not([data-theme="light"]) .ksearch button{color:#11171e}}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font-family:"Zen Kaku Gothic New","Hiragino Kaku Gothic ProN","Yu Gothic","Meiryo",sans-serif;line-height:1.7}
.wrap{max-width:760px;margin:0 auto;padding:16px}
.top{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px}.top img{width:min(200px,50vw);height:auto;display:block}
.crumb{font-size:12.5px;color:var(--muted);margin:4px 0 10px}.crumb a{color:var(--muted)}
h1{font-size:22px;line-height:1.4;margin:0 0 6px}h2{font-size:17px;margin:22px 0 8px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.ended{background:#fbf0d9;color:#7a5200;border-radius:12px;padding:10px 12px;margin:0 0 12px;font-weight:700}
table.info{width:100%;border-collapse:collapse;font-size:14.5px}table.info th{width:6.5em;text-align:left;color:var(--muted);font-weight:700;vertical-align:top;padding:6px 8px 6px 0}table.info td{padding:6px 0;border-bottom:1px solid var(--line)}
.lead{margin:2px 0 8px;font-size:14.5px;line-height:1.65;color:var(--ink)}.nextbox{margin:14px 0 0}.nextbox h2{margin:0 0 4px;font-size:15px}.nextbox .btns{margin:4px 0}
.sum{margin:10px 0}.tip{background:var(--accent-soft);border-radius:10px;padding:8px 10px;font-size:14px}
.btns{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 4px}.btn{display:inline-block;padding:7px 14px;border-radius:999px;border:1px solid var(--accent);color:var(--accent);background:var(--card);text-decoration:none;font-weight:700;font-size:14px;cursor:pointer;font-family:inherit}
.btn.main{background:var(--accent);color:#fff}.leadshare{margin:.2em 0 .6em}.leadshare .btn{padding:.35em .9em;font-size:.9em}.btn.line{background:#06c755;border-color:#06c755;color:#fff}.btn.xbtn{background:#000;border-color:#000;color:#fff}
table.bm{width:100%;border-collapse:collapse;font-size:13.5px;background:var(--card)}table.bm th,table.bm td{border-bottom:1px solid var(--line);padding:6px 4px}table.bm thead th{font-size:12px;color:var(--muted);text-align:center}table.bm thead th:first-child,table.bm tbody th{text-align:left}
td.y{color:var(--ok);text-align:center;font-weight:700}td.n{color:var(--bad);text-align:center;font-weight:700}td.u{color:var(--muted);text-align:center}
.legend,.small{font-size:12px;color:var(--muted)}ul.food .tag{font-size:11.5px;margin-left:6px;padding:1px 7px;border-radius:999px;background:#f1f4f7;color:#3b5266}ul.links{padding-left:1.2em}ul.links li{margin:4px 0}
.chips{display:flex;flex-wrap:wrap;gap:6px;list-style:none;padding:0;margin:8px 0}.chips li{font-size:12.5px;padding:2px 10px;border-radius:999px;background:var(--accent-soft);color:var(--accent);font-weight:700}
.linebox{margin:28px 0 0;padding:14px 16px;border:1px solid #06c75555;border-radius:12px;background:#06c7550f;text-align:center}.linebox p{margin:0 0 10px;font-size:14px}.linebtn{display:inline-block;background:#06c755;color:#fff!important;font-weight:bold;padding:10px 18px;border-radius:999px;text-decoration:none}footer{margin:28px 0 8px;font-size:12px;color:var(--muted)}
details.fold{border:1px solid rgba(128,128,128,.35);border-radius:10px;margin:8px 0;padding:6px 10px}.fold>summary{cursor:pointer;list-style:none}.fold>summary::-webkit-details-marker{display:none}.fold>summary::before{content:"▶ ";color:var(--accent);font-size:12px}.fold[open]>summary::before{content:"▼ "}.fold>summary .fsum{display:inline;font-size:16px;margin:0}.fold[open]>summary{margin-bottom:6px}.mlead{margin:4px 0 8px}.mlead summary{cursor:pointer;color:var(--accent);font-weight:700;font-size:14px}.mlead[open] summary{margin-bottom:4px}
a{color:var(--link)}
:root{--link:#0b57b5;color-scheme:light}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--paper:#11171e;--card:#19212b;--ink:#e8edf2;--muted:#9aa8b5;--line:#2a3542;--accent:#5cb8dc;--accent-soft:#15303d;--ok:#6cc690;--bad:#f08a7e;--link:#8cc4ff;color-scheme:dark}
:root:not([data-theme="light"]) .ended{background:#382c14;color:#ffd9a8}:root:not([data-theme="light"]) ul.food .tag{background:#243140;color:#c5d3e0}:root:not([data-theme="light"]) .gk li{border-color:var(--line)}:root:not([data-theme="light"]) .finder input{background:var(--card);color:var(--ink);border-color:var(--line)}:root:not([data-theme="light"]) .btn.main{color:#0c1a22}}
:root[data-theme="dark"]{--paper:#11171e;--card:#19212b;--ink:#e8edf2;--muted:#9aa8b5;--line:#2a3542;--accent:#5cb8dc;--accent-soft:#15303d;--ok:#6cc690;--bad:#f08a7e;--link:#8cc4ff;color-scheme:dark}
:root[data-theme="dark"] .ended{background:#382c14;color:#ffd9a8}:root[data-theme="dark"] ul.food .tag{background:#243140;color:#c5d3e0}:root[data-theme="dark"] .gk li{border-color:var(--line)}:root[data-theme="dark"] .finder input{background:var(--card);color:var(--ink);border-color:var(--line)}:root[data-theme="dark"] .btn.main{color:#0c1a22}
"""

SHARE_JS = """document.addEventListener("click",async ev=>{const b=ev.target.closest("[data-share]");if(!b)return;const url=location.href.split("?")[0]+"?ref=share",title=document.title;
if(navigator.share){try{await navigator.share({title,url})}catch(_){}return}
try{await navigator.clipboard.writeText(url);b.textContent="コピーしました"}catch(_){b.textContent=url}});"""


def track_js(track_url, page):
    if not track_url:
        return ""
    return """(function(){var U=%s;if(!/(github\\.io|kidstrip\\.jp)$/.test(location.hostname))return;var v="";try{v=localStorage.getItem("vid")||"";if(!v){v=Math.random().toString(36).slice(2,10);localStorage.setItem("vid",v)}}catch(_){}try{if(localStorage.getItem("me")==="1")v="自分_"+v}catch(_){}
var ua=navigator.userAgent,dev=/iPhone|iPod/.test(ua)?"iPhone":/iPad/.test(ua)?"iPad":/Android/.test(ua)?(/Mobile/.test(ua)?"Androidスマホ":"Androidタブレット"):"PC",app=/\\bLine\\//i.test(ua)?"LINEアプリ内":/Instagram/.test(ua)?"Instagramアプリ内":/FBAN|FBAV/.test(ua)?"Facebookアプリ内":"ブラウザ",tz="";try{tz=Intl.DateTimeFormat().resolvedOptions().timeZone||""}catch(_){}
function t(type,value,target){var ref="";try{var q=new URLSearchParams(location.search);ref=[q.get("utm_source")||q.get("ref")||"",q.get("utm_campaign")||"",q.get("utm_content")||""].filter(Boolean).join("/");if(!ref)ref=document.referrer?new URL(document.referrer).hostname:""}catch(_){}var body=JSON.stringify({type:type,value:String(value||"").slice(0,200),target:String(target||"").slice(0,200),dev:dev,app:app,ref:ref.slice(0,100),vid:v,page:%s,lang:(navigator.language||"").slice(0,10),tz:tz.slice(0,40),jp:tz?(tz==="Asia/Tokyo"?"日本":"海外"):"",ua:ua.slice(0,160),bot:navigator.webdriver?"1":""});try{navigator.sendBeacon?navigator.sendBeacon(U,new Blob([body],{type:"text/plain"})):fetch(U,{method:"POST",body:body,mode:"no-cors",keepalive:true})}catch(_){}}
t("pageview",document.title);document.addEventListener("click",function(ev){var a=ev.target.closest("a,[data-share]");if(!a)return;var h=a.getAttribute("href")||"",n=document.querySelector("h1")?document.querySelector("h1").textContent:"";
if(a.hasAttribute("data-share"))return t("copy_link","個別ページ",n);if(a.dataset.act==="route")return t("route","Googleマップ（出発：未入力・個別ページ）",n);if(a.dataset.act==="line")return t("line_add",a.dataset.lab||"",location.pathname);if(a.dataset.act)return t(a.dataset.act,a.href,n);if(/line\\.me\\/R\\/share/.test(h))return t("line_share",a.dataset.lab||"個別ページ",n);if(/^matome\\//.test(%s)&&/^\\/(event|spot)\\/[^\\/]+\\/$/.test(h))return t("matome_item",h,n);if(/^https?:/.test(h)&&h.indexOf(location.hostname)<0)return t("outlink",a.href,n)})})();""" % (json.dumps(track_url), json.dumps(page), json.dumps(page))


FINDER_JS = r"""(function(){var q=document.getElementById('kf');if(!q)return;var art=q.closest('article');var hs=[].slice.call(art.querySelectorAll('h2[id^="s"]'));
function rows(b){var a=[],us=[];if(b.matches('ul,ol'))us.push(b);us=us.concat([].slice.call(b.querySelectorAll('ul,ol')));us.forEach(function(u){a=a.concat([].slice.call(u.children))});[].slice.call(b.querySelectorAll('tr')).forEach(function(r){if(r.querySelector('td'))a.push(r)});return a}
function det(h){return h.parentNode&&h.parentNode.tagName==='SUMMARY'?h.parentNode.parentNode:null}
function blk(h){var d=det(h);if(d)return [].slice.call(d.children).filter(function(c){return c.tagName!=='SUMMARY'});var a=[],el=h.nextElementSibling;while(el&&el.tagName!=='H2'&&el.tagName!=='DETAILS'){a.push(el);el=el.nextElementSibling}return a}
q.addEventListener('input',function(){var v=q.value.trim().toLowerCase(),tot=0;hs.forEach(function(h){var n=0,bs=blk(h);bs.forEach(function(b){rows(b).forEach(function(r){var ok=!v||r.textContent.toLowerCase().indexOf(v)>=0;r.style.display=ok?'':'none';if(ok)n++})});var sh=!v||n>0,d=det(h);if(d){if(d.dataset.o===undefined)d.dataset.o=d.open?'1':'';d.style.display=sh?'':'none';d.open=v?sh:!!d.dataset.o}else{h.style.display=sh?'':'none';bs.forEach(function(b){b.style.display=sh?'':'none'})}tot+=n});
document.getElementById('kfn').textContent=v?(tot?tot+'件見つかりました':'見つかりませんでした（ことばを短くしてみてください）'):'';document.getElementById('ktoc').style.display=v?'none':''})})();"""


# たたんだ欄（details.fold）の中へのリンク（目次・#ye0 など）を押したら、その欄を開く
FOLD_JS = r"""<script>(function(){function op(){var id=decodeURIComponent(location.hash.slice(1));if(!id)return;var t=document.getElementById(id);for(var d=t&&t.closest('details');d;d=d.parentNode.closest('details'))d.open=true;if(t)t.scrollIntoView()}window.addEventListener('hashchange',op);op()})();</script>"""


def add_finder(body, label, ph):
    """長い一覧ページ（区ごとの施設・/event/・/spot/）に、目次と「ことばで絞り込む」欄を入れる。JSが動かなくても一覧はそのまま読める"""
    heads = []
    def sub(m):
        txt = re.sub(r"<[^>]+>", "", m.group(2))
        if txt.startswith("ほかの区"): return m.group(0)
        heads.append(txt); return f'<h2{m.group(1)} id="s{len(heads)}">{m.group(2)}</h2>'
    body = re.sub(r"<h2((?: class=\"fsum\")?)>(.*?)</h2>", sub, body)
    if len(heads) < 3: return body
    toc = '<nav class="toc" id="ktoc" aria-label="もくじ"><b>もくじ：</b>' + "".join(f'<a href="#s{i + 1}">{E(h)}</a>' for i, h in enumerate(heads)) + "</nav>"
    box = (f'<div class="finder"><label for="kf">{E(label)}</label><input id="kf" type="search" placeholder="{E(ph)}" autocomplete="off">'
           '<span id="kfn" class="small" aria-live="polite"></span></div>')
    i = body.find(' id="s1">'); i = body.rfind("<h2", 0, i)
    j = body.rfind('<details class="fold">', 0, i)
    if j >= 0 and "</details>" not in body[j:i]: i = j
    return body[:i] + box + toc + body[i:] + f"<script>{FINDER_JS}</script>"


# 個別ページ（event/ID・spot/ID）のロゴの下の検索欄。トップの検索（/?s=ことば）へ送る。ref=kensaku で「来た場所」に出る
# （検索から来た人の8割以上が1ページで帰るので、ほかの授乳室・イベントを探す入口に。利用者と決めた、2026年12月13日）
KSEARCH = '<form class="ksearch" action="/" method="get" role="search"><input type="hidden" name="ref" value="kensaku"><input name="s" type="search" placeholder="🔎 授乳室・イベントをさがす" aria-label="授乳室・おむつ替え・イベントをさがす" enterkeyhint="search"><button type="submit">さがす</button></form>\n'
def page(title, desc, path, body, ld, noindex=False, track_url="", tpage="", og=None, og_alt=None):
    if path in ("event/", "spot/", "eki/") or (path.startswith("area/") and path.count("/") == 2) or re.match(r"event/\d{4}-\d{2}/$", path):
        body = add_finder(body, *{"event/": ("イベント名・会場・区で絞り込む", "例：クリスマス、動物園、中区"), "spot/": ("エリア・区の名前で絞り込む", "例：横浜駅、センター北、中区"), "eki/": ("駅の名前で絞り込む", "例：横浜、新横浜、戸塚")}.get("event/" if re.match(r"event/\d{4}-\d{2}/$", path) else path, ("施設の名前・種類・町名で絞り込む", "例：プレイルーム、公園、町の名前")))
    url = SITE + path
    up = "../" * path.strip("/").count("/") + "../"
    robots = '<meta name="robots" content="noindex">\n' if noindex else ""
    lds = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>\n' for x in ld)
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<script>try{{var t=localStorage.getItem("theme");if(t==="dark"||t==="light")document.documentElement.setAttribute("data-theme",t)}}catch(_){{}}</script>
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
{robots}<link rel="canonical" href="{url}">
<meta property="og:type" content="{"article" if re.match(r"(event|spot)/[^/]+/$", path) else "website"}">
<meta property="og:site_name" content="KidsTrip">
<meta property="og:title" content="{E(title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}{og or "img/ogp.jpg"}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{E(og_alt) if og_alt else "KidsTrip（キッズトリップ）のロゴ。観覧車やお城を背景に、両手を広げて喜ぶ4人家族のイラスト"}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:site" content="@KidsTrip_Y">
<meta name="google-adsense-account" content="ca-pub-6853210574264022">
<link rel="icon" type="image/png" sizes="192x192" href="{up}img/favicon-192.png">
<link rel="icon" type="image/png" sizes="48x48" href="{up}img/favicon-48.png">
<link rel="icon" href="{up}img/favicon.png">
<link rel="apple-touch-icon" href="{up}img/apple-touch-icon.png">
{lds}<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<div class="top"><a href="/"><img src="{up}img/logo.webp" width="640" height="191" alt="KidsTrip（キッズトリップ）トップへ"></a><a class="btn" href="/">イベント一覧へ</a></div>
{KSEARCH if re.match(r"(event|spot)/[^/]+/$", path) else ""}{body}
{FOLD_JS if 'class="fold"' in body else ""}<aside class="linebox"><p>毎週金曜に、横浜の今週末の子連れおでかけ情報をLINEでお届けします（無料）。</p><a class="linebtn" href="https://line.me/R/ti/p/@402izwka" target="_blank" rel="noopener" data-act="line" data-lab="ページ下">LINEで友だち追加して受け取る</a></aside>
<footer><p>KidsTrip（キッズトリップ）横浜の子連れおでかけ・イベント一覧。施設・主催者の公式情報などをもとに要約しています。内容は変わることがあるので、出かける前に必ず公式ページで確認してください。</p>
<p>サイトをよくするため、押されたボタン・リンクの回数を、名前などの個人情報なしで記録しています。</p>
<p class="small"><a href="/event/">イベント一覧</a>　<a href="/area/">区ごとの施設・遊び場</a>　<a href="/spot/">授乳室・おむつ替えのある施設</a>　<a href="/eki/">駅のおむつ替え</a>　<a href="/matome/">特集・まとめ</a><br><a href="/about/">このサイトについて</a>　<a href="/contact/">お問い合わせ</a>　<a href="/privacy/">プライバシーポリシー</a>　<a href="https://www.instagram.com/kidstrip_yokohama/" target="_blank" rel="noopener" data-act="sns" data-lab="instagram">Instagram</a>　<a href="https://x.com/KidsTrip_Y" target="_blank" rel="noopener" data-act="sns" data-lab="x">X</a>　<a href="https://www.youtube.com/@kidstrip_yokohama" target="_blank" rel="noopener" data-act="sns" data-lab="youtube">YouTube</a>　<a href="https://line.me/R/ti/p/@402izwka" target="_blank" rel="noopener" data-act="sns" data-lab="line">LINE（毎週金曜に週末のおでかけ情報）</a></p></footer>
</div>
<script>{SHARE_JS}{track_js(track_url, tpage)}</script>
</body>
</html>
"""


def x_url(text, url):
    # Xで送る（intent。料金はかからない）。本文はイベント名・日にち・区だけで短く、via で @KidsTrip_Y を付ける
    from urllib.parse import urlencode
    return "https://x.com/intent/tweet?" + urlencode({"text": text, "url": url, "via": "KidsTrip_Y"})


def line_url(text):
    from urllib.parse import quote
    return "https://line.me/R/share?text=" + quote(text)


def mark(v):
    return '<td class="y">○</td>' if v is True else '<td class="n">×</td>' if v is False else '<td class="u">？</td>'


def short(n):
    return re.sub(r"[（(].*$", "", n).strip()


def matrix(list_, spot_ids):
    if not list_:
        return ""
    rows = "".join(f'<tr><th scope="row"><a href="/spot/{spot_ids[b["n"]]}/">{E(short(b["n"]))}</a></th>{mark(b.get("d"))}{mark(b.get("f"))}{mark(b.get("w"))}{mark(b.get("mw"))}</tr>' for b in list_)
    return f'<table class="bm"><thead><tr><th>場所</th><th>おむつ替え</th><th>授乳室</th><th>お湯</th><th>レンジ</th></tr></thead><tbody>{rows}</tbody></table><p class="legend">○ あり　× なし　？ 調べた範囲で確認できず</p>'


def crumbs(items):
    html_ = " ＞ ".join(f'<a href="{u}">{E(n)}</a>' if u else E(n) for n, u in items)
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, **({"item": SITE + u.lstrip("/")} if u else {})} for i, (n, u) in enumerate(items)]}
    return f'<p class="crumb">{html_}</p>', ld


def og_when(e):
    ds = sorted(iso(k) for k in (e.get("days") or []))
    if e.get("kind") == "ongoing" or not ds:
        return "いつでも行ける" if e.get("kind") == "ongoing" else "日にちは公式で確認"
    f = lambda x: f"{x.month}/{x.day}（{'月火水木金土日'[x.weekday()]}）"
    return f(ds[0]) if len(ds) == 1 else f"{f(ds[0])}〜{f(ds[-1])}"


OG_HTML = """<!doctype html><html lang="ja"><head><meta charset="utf-8"><style>
html,body{margin:0;width:1200px;height:630px;font-family:"Noto Sans CJK JP","Noto Sans JP",sans-serif}
.w{box-sizing:border-box;width:1200px;height:630px;padding:56px 64px;display:flex;flex-direction:column;justify-content:space-between;
background:linear-gradient(135deg,#e2f0f6 0%,#fff6e5 100%);border:18px solid #0a6f95}
.tag{display:inline-block;background:#0a6f95;color:#fff;font-size:30px;font-weight:700;padding:6px 18px;border-radius:999px}
.t{font-size:TSIZEpx;font-weight:900;line-height:1.25;color:#17324a;margin:18px 0 0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.m{font-size:38px;font-weight:700;color:#0a6f95}
.v{font-size:28px;color:#3b5266;margin-top:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.f{display:flex;align-items:center;justify-content:space-between}
.f img{height:84px}.f span{font-size:26px;color:#3b5266}
</style></head><body><div class="w"><div><span class="tag">TAG</span><div class="t">TITLE</div></div>
<div><div class="m">WHEN</div><div class="v">VENUE</div></div>
<div class="f"><img src="LOGO"><span>横浜の子連れおでかけ・イベント一覧</span></div></div></body></html>"""


def render_og(events, man_og):
    """イベントごとのOG画像（1200x630のJPEG）を og/ID.jpg に作る。中身が変わったものだけ作り直す。"""
    os.makedirs(os.path.join(ROOT, "og"), exist_ok=True)
    todo = []
    new = {}
    for e in events:
        w = (e.get("ward") or "").split("・")[0]
        tag = ("無料" if e["price"] == "free" else "") + ("　" if e["price"] == "free" else "") + (w or "横浜市")
        key = hashlib.sha1("|".join([e["t"], og_when(e), tag, e["venue"], "v2"]).encode()).hexdigest()[:12]
        new[e["id"]] = key
        if man_og.get(e["id"]) != key or not os.path.exists(os.path.join(ROOT, "og", e["id"] + ".jpg")):
            todo.append((e, tag))
    if todo:
        logo = "file://" + os.path.join(ROOT, "img", "logo.webp")
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
            pg = b.new_page(viewport={"width": 1200, "height": 630})
            for e, tag in todo:
                n = len(e["t"])
                size = 72 if n <= 18 else 62 if n <= 28 else 54 if n <= 40 else 46
                html_s = (OG_HTML.replace("TSIZE", str(size)).replace("TAG", E(tag)).replace("TITLE", E(e["t"]))
                          .replace("WHEN", E(og_when(e) + ("　" + e["time"] if e.get("kind") == "limited" and len(e.get("time", "")) <= 14 else "")))
                          .replace("VENUE", E(e["venue"])).replace("LOGO", logo))
                tmp = os.path.join(ROOT, "og", "_tmp.html")
                open(tmp, "w", encoding="utf-8").write(html_s)
                pg.goto("file://" + tmp)
                pg.wait_for_timeout(50)
                pg.screenshot(path=os.path.join(ROOT, "og", e["id"] + ".jpg"), type="jpeg", quality=78)
            b.close()
        os.remove(os.path.join(ROOT, "og", "_tmp.html"))
    return new, len(todo)


def render_og_spots(spots, spot_ids, areas, man_og):
    """赤ちゃん設備のある施設ごとのOG画像（og/spot-ID.jpg）。名前・設備の○×？・エリアが変わったものだけ作り直す。"""
    sym = lambda v: "○" if v is True else "×" if v is False else "？"
    todo, new = [], {}
    for n, (b, area) in spots.items():
        sid = spot_ids[n]
        when = f"おむつ替え{sym(b.get('d'))}　授乳室{sym(b.get('f'))}　お湯{sym(b.get('w'))}"
        venue = areas.get(area, "") + ("・" + b["where"] if b.get("where") else "")
        key = hashlib.sha1("|".join([n, when, venue, "s1"]).encode()).hexdigest()[:12]
        new[sid] = key
        if man_og.get(sid) != key or not os.path.exists(os.path.join(ROOT, "og", f"spot-{sid}.jpg")):
            todo.append((sid, short(n) + "の授乳室・おむつ替え", when, venue))
    if todo:
        logo = "file://" + os.path.join(ROOT, "img", "logo.webp")
        tmp = os.path.join(ROOT, "og", "_tmp.html")
        with sync_playwright() as p:
            br = p.chromium.launch(executable_path="/usr/bin/google-chrome")
            pg = br.new_page(viewport={"width": 1200, "height": 630})
            for sid, t, when, venue in todo:
                size = 72 if len(t) <= 18 else 62 if len(t) <= 28 else 54
                open(tmp, "w", encoding="utf-8").write(OG_HTML.replace("TSIZE", str(size)).replace("TAG", "赤ちゃん設備").replace("TITLE", E(t))
                                                     .replace("WHEN", E(when)).replace("VENUE", E(venue)).replace("LOGO", logo))
                pg.goto("file://" + tmp); pg.wait_for_timeout(50)
                pg.screenshot(path=os.path.join(ROOT, "og", f"spot-{sid}.jpg"), type="jpeg", quality=78)
            br.close()
        os.remove(tmp)
    return new, len(todo)


WARD_ORDER_ALL = ["鶴見区","神奈川区","西区","中区","南区","港南区","保土ケ谷区","旭区","磯子区","金沢区","港北区","緑区","青葉区","都筑区","戸塚区","栄区","泉区","瀬谷区"]


def play_ok(x):
    return x.get("kind") == "ongoing" and x.get("price") == "free" and (x.get("freeplay") or x.get("animal") or x.get("ride"))


def food_list(food, courts):
    if not food and not courts:
        return ""
    li = "".join(f'<li><b>{E(f["n"])}</b>' + (f'（{E(f["gen"])}）' if f.get("gen") else "") + f'　ベビーカーで約{f["min"]}分' +
                 ("".join(f'<span class="tag">{E(t)}</span>' for t in f.get("tags") or [])) + "</li>" for f in food)
    li += "".join(f'<li><b>{E(c["n"])}</b>（フードコート）　ベビーカーで約{c["min"]}分</li>' for c in courts)
    return (f'<h2>歩いて10分以内の子連れで入りやすいごはん</h2><ul class="links food">{li}</ul>'
            '<p class="small">時間はベビーカーで歩いたときのめやす（直線距離から計算）。メニューや営業時間は行く前にお店で確かめてください。</p>')


def far_food_html(far):
    """歩いて10分以内にお店がないとき、5km以内のいちばん近いお店を距離つきで出す。"""
    if not far:
        return ""
    li = "".join(f'<li><b>{E(f["n"])}</b>' + (f'（{E(f["gen"])}）' if f.get("gen") else "") + f'　約{f["km"]}km' +
                 "".join(f'<span class="tag">{E(t)}</span>' for t in f.get("tags") or []) + "</li>" for f in far)
    return (f'<h2>いちばん近い子連れで入りやすいごはん（歩いて10分より先）</h2><ul class="links food">{li}</ul>'
            '<p class="small">歩いて10分以内に、このサイトに載せているお店がないため、近い順に出しています。距離は直線のめやす（車・バスで行く距離のこともあります）。営業時間はお店で確かめてください。</p>')


def far_spots_html(far, spot_ids, title="いちばん近いおむつ替え・授乳室（歩いて10分より先）"):
    if not far:
        return ""
    li = "".join((f'<li><a href="/spot/{spot_ids[f["n"]]}/">{E(f["n"])}</a>' if f["n"] in spot_ids else f'<li>{E(f["n"])}') + f'　約{f["km"]}km</li>' for f in far)
    return (f'<h2>{E(title)}</h2><ul class="links">{li}</ul>'
            '<p class="small">距離は直線のめやす。場所（何階のどこか）・お湯・パパも使えるかは、それぞれのページで。</p>')


def clothes_list(cl):
    if not cl:
        return ""
    li = "".join(f'<li><a href="{E(c["url"])}" target="_blank" rel="noopener">{E(c["n"])}</a>' + (f'<span class="tag">{E("・".join("子どもの靴" if x == "靴" else x for x in c["kinds"]))}</span>' if c.get("kinds") else '<span class="tag">取り扱いは公式で未確認</span>') + f'　{E(c["hours"])}　ベビーカーで約{c["min"]}分</li>' for c in cl)
    return (f'<h2>歩いて15分以内でベビー服・子ども服・靴が買えるお店</h2><ul class="links food">{li}</ul>'
            '<p class="small">急なおもらし・汚れの着替えや、靴を忘れたときに。時間は直線距離からのめやす。在庫・営業時間はお店で確かめてください（出典：各チェーン公式の店舗検索）。</p>')


def circles_html(x):
    cs = x.get("circles") or []
    if not cs:
        return ""
    li = "".join(f'<li><b>{E(c["n"])}</b>：{E(c["what"])}／{E(c["when"])}／対象：{E(c["age"])}</li>' for c in cs)
    link = f'<a href="{E(x["circlesUrl"])}" target="_blank" rel="noopener">サークル紹介</a>' if x.get("circlesUrl") else "サークル紹介"
    return (f'<h2>ここで活動している子ども向けサークル</h2><ul class="links">{li}</ul>'
            f'<p class="small">活動日は団体の登録時の情報で、変わっていることがあります。入会・見学は施設に問い合わせてください（{link}・{E(x.get("circlesAsof", ""))}）。</p>')


YOKOHAMA_WARDS = ["鶴見区", "神奈川区", "西区", "中区", "南区", "港南区", "保土ケ谷区", "旭区", "磯子区", "金沢区", "港北区", "緑区", "青葉区", "都筑区", "戸塚区", "栄区", "泉区", "瀬谷区"]


def split_venue(venue):
    """会場の文字列から、施設名と住所を分ける（例：「立場地区センター（泉区中田北1-9-14）」→ 名前・区・番地）。住所がなければ番地は空。"""
    # 区は横浜市の18区の名前だけを拾う（「野毛地区センター」の「地区」や「南公会堂、南区」を区と取りちがえないように。2026年12月9日）
    m = re.search(r"（([^（）]*?[・、])?(?:横浜市)?(" + "|".join(YOKOHAMA_WARDS) + r")([^（）]*?\d[^（）]*)）", venue or "")
    if not m:
        return (venue or "").strip(), "", ""
    keep = f"（{m.group(1).rstrip('・、')}）" if m.group(1) else ""
    name = re.sub(r"\s+", " ", (venue[:m.start()] + keep + venue[m.end():])).strip(" ・") or venue
    return name, m.group(2), m.group(3).strip()


KANJI_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def norm_street(s):
    """構造化データの streetAddress 用に、町名＋番地だけを算用数字とハイフンで返す（建物名・階・説明は落とす。/spot/ の SPOT_ADDR と同じ書き方）。
    例：「藤が丘1-24-7 ファミリーコーポマルイ208」→「藤が丘1-24-7」、「本牧三丁目5番1号」→「本牧3-5-1」。番地が読めなければ空。"""
    s = (s or "").translate(str.maketrans("０１２３４５６７８９－ー―", "0123456789---"))
    s = re.sub(r"([一二三四五六七八九十]+)丁目", lambda m: str(sum(KANJI_NUM[c] for c in m.group(1)) if m.group(1) != "十" else 10) + "-", s)
    s = re.sub(r"(\d+)丁目", r"\1-", s)
    s = re.sub(r"(\d+)番地?の?", r"\1-", s)
    s = re.sub(r"(\d+)号", r"\1", s)
    m = re.match(r"\s*([^\d\s・。、,]+?)(\d+(?:-\d+)*)", s)
    return (m.group(1) + m.group(2)).rstrip("-") if m else ""


WARD_NEAR = {"鶴見区":["神奈川区","港北区"],"神奈川区":["鶴見区","港北区","西区","保土ケ谷区"],"西区":["神奈川区","中区","南区","保土ケ谷区"],"中区":["西区","南区","磯子区"],"南区":["西区","中区","磯子区","港南区","保土ケ谷区"],"港南区":["南区","磯子区","金沢区","栄区","戸塚区","保土ケ谷区"],"保土ケ谷区":["神奈川区","西区","南区","港南区","戸塚区","旭区","緑区"],"旭区":["保土ケ谷区","緑区","瀬谷区","泉区","戸塚区"],"磯子区":["中区","南区","港南区","金沢区"],"金沢区":["磯子区","港南区","栄区"],"港北区":["鶴見区","神奈川区","都筑区","緑区"],"緑区":["港北区","都筑区","青葉区","旭区","保土ケ谷区"],"青葉区":["都筑区","緑区"],"都筑区":["港北区","緑区","青葉区"],"戸塚区":["保土ケ谷区","港南区","栄区","泉区","旭区"],"栄区":["港南区","金沢区","戸塚区"],"泉区":["戸塚区","旭区","瀬谷区"],"瀬谷区":["旭区","泉区"]}


def related_ids(e, d):
    """同じ日に、同じ区・となりの区で開かれるイベント（別の日のものは出さない。利用者の希望、2026年12月2日）"""
    w1 = (e.get("ward") or "").split("・")[0]
    if w1 not in WARD_NEAR or e["kind"] != "limited":
        return []
    near = set(WARD_NEAR[w1])
    est = e.get("stop") or {}
    mine = [k for k in e.get("days") or [] if iso(k) >= TODAY and k not in est]
    rows = []
    for x in d["events"]:
        if x["id"] == e["id"] or x["kind"] != "limited" or x["t"] == e["t"]:
            continue
        xw = (x.get("ward") or "").split("・")[0]
        if xw != w1 and xw not in near:
            continue
        st = x.get("stop") or {}
        both = [k for k in mine if k in (x.get("days") or []) and k not in st]
        if both:
            rows.append((xw != w1, iso(both[0]), x, both))
    rows.sort(key=lambda r: (r[0], r[1], r[2]["t"]))
    same = [r for r in rows if not r[0]][:6]
    rows = same + [r for r in rows if r[0]][:8 - len(same)]
    rows.sort(key=lambda r: (r[1], r[0]))
    return rows


# スーパー銭湯・温泉（/matome/sento/ に集める施設と、そこへ戻るリンクを出す施設。2026年12月12日）
SENTO_RE = r"温泉|銭湯|浴場|おふろの王様|おふろの国|極楽湯|万葉倶楽部|ユーランド|満天の湯"
SENTO_SPOT_NG = r"食事処|山水草木|ホテル|海水浴|海の公園"
SENTO_LINK = '<p class="sentolink"><a class="btn" href="/matome/sento/" data-act="related">♨ 横浜の子連れで行けるスーパー銭湯・温泉をくらべる（おむつ替え・お湯・何歳から）</a></p>'


def related_html(e, d, rows):
    if not rows:
        return ""
    w1 = (e.get("ward") or "").split("・")[0]
    li = "".join(f'<li><a href="/event/{x["id"]}/" data-act="related">{E(x["t"])}</a>（{E("・".join(jp_date(k) for k in both[:3]))}{"ほか" if len(both) > 3 else ""}・{E(x["ward"].split("・")[0])}）</li>' for _, _, x, both in rows)
    more = (f'<a class="btn" href="/area/{WARD_SLUG[w1]}/" data-act="related">{E(w1)}の施設・遊び場とイベント</a>' if w1 in WARD_SLUG else "") + '<a class="btn" href="/matome/weekend/" data-act="related">今週末のイベントをまとめて見る</a>'
    return f'<h2>同じ日に{E(w1)}・となりの区で開かれる親子イベント</h2><ul class="links">{li}</ul>'


def event_page(e, d, spot_ids, track_url):
    path = f"event/{e['id']}/"
    ward1 = e["ward"].split("・")[0]
    wsuf = "" if (e.get("ward") or "").split("・")[0] in e["t"] else f"（{e['ward']}）"  # 名前に区名が入っていれば二重に付けない
    if e["kind"] == "ongoing":  # 通年の施設・遊び場：検索結果に「会期」ではなく中身が出るように
        title = f"{e['t']}{wsuf}｜横浜の子連れおでかけ｜KidsTrip"
        desc = f"{e['sum']}（{e['venue']}・{re.sub(r'（.*?）', '', e.get('priceText', ''))[:30]}）"[:120]
    else:
        title = f"{e['t']}{wsuf}｜横浜の子連れイベント｜KidsTrip"
        desc = f"{when_text(e)[:60]}　{e['venue']}。{e['sum']}"[:120]
    if len(title) > 32:  # 長い名前は、スマホの検索結果（30字くらいで切れる）で名前が切れないよう、真ん中の「横浜の子連れ…」を省く（2026年12月3日に60字から32字に。Search Consoleで長い題名のクリック率が低かったため）
        title = f"{e['t']}{wsuf}｜KidsTrip"
    if len(desc) < 60:  # 短い説明は、データにある料金・対象・雨の日を足して2行ぶんにする（データにないことは書かない）
        extra = "・".join(x for x in [re.sub(r"（.*?）", "", e.get("priceText") or "")[:30], "対象：" + e["ageText"] if e.get("ageText") else "", (e.get("rainText") or "")[:25]] if x)
        if extra:
            desc = f"{desc.rstrip('。')}。{extra}。"[:120]
    if len(desc) < 60:  # それでも短いときは、データにある区・会場・時間・予約を足す（2026年12月7日、説明60字未満が18件と指摘されたため）
        more = "・".join(x for x in [f"{e['ward']}の{e['venue']}" if e.get("venue") and e["venue"] not in desc else "", ("時間：" + e["time"][:25]) if e.get("time") and e["time"][:10] not in desc else "", (e.get("resvText") or "")[:25]] if x)
        if more:
            desc = f"{desc.rstrip('。')}。{more}。"[:120]
    area = e.get("area") or ""
    babies = d["baby"].get(area, [])
    if e["kind"] == "ongoing" and ward1 in WARD_SLUG:
        ch, cld = crumbs([("トップ", "/"), ("区ごとの施設・遊び場", "/area/"), (ward1, f"/area/{WARD_SLUG[ward1]}/"), (e["t"], "")])
    else:
        ch, cld = crumbs([("トップ", "/"), ("施設・遊び場" if e["kind"] == "ongoing" else "イベント一覧", "/area/" if e["kind"] == "ongoing" else "/event/"), (e["t"], "")])
    chips = "".join(f"<li>{E(x)}</li>" for x in [
        {"free": "無料", "admission": "入園料のみ", "paid": "有料"}.get(e["price"], "料金要確認"), e["ageText"], e["place"], d["rain"].get(e["rain"], "")] if x)
    resv = f'<a class="btn" data-act="resv" href="{E(e["resvUrl"])}" target="_blank" rel="noopener">予約ページへ</a>' if e.get("resvUrl") else ""
    url = SITE + path
    share_text = f"【{e['t']}】\n{when_text(e)}　{e['time']}\n場所：{e['ward']}・{e['venue']}" + (f"\n対象：{e['ageText']}" if e.get('ageText') else "") + (f"\n料金：{e['priceText']}" if e.get('priceText') else "") + f"\n{url}?ref=share"
    x_text = f"{e['t']}（{when_text(e)}・{e['ward']}）"
    if len(x_text) > 90:
        x_text = x_text[:89] + "…"
    others = [x for x in d["events"] if x.get("area") == area and area and x["id"] != e["id"]][:8]
    ex = d["extra"]["ev"].get(e["id"], {})
    # 通年の会場（子育て支援者の会場など）：同じ愛称のほかの会場と、歩いて15分くらいで行けるこれからのイベント（2026年12月7日。1会場ずつに分けたページを厚くするため。年度内（3月末まで）にためた分も出る）
    sib_html = near_lim_html = ""
    if e["kind"] == "ongoing":
        lab = e["t"].split("（")[0]
        sibs = [x for x in d["events"] if x["id"] != e["id"] and x.get("kind") == "ongoing" and x["t"].split("（")[0] == lab and x.get("ward") == e.get("ward")] if "（" in e["t"] else []
        if sibs:
            sib_html = f'<h2>{E(e["ward"])}の「{E(lab)}」ほかの会場</h2><ul class="links">' + "".join(f'<li><a href="/event/{x["id"]}/">{E(x["t"])}</a>（{E(x.get("time", "")[:30])}）</li>' for x in sorted(sibs, key=lambda x: x.get("time", ""))) + "</ul>"
        g0 = ex.get("geo")
        if g0:
            import math
            def _min(a, b):
                dy = (a[0] - b[0]) * 111000; dx = (a[1] - b[1]) * 111000 * math.cos(math.radians(a[0]))
                return max(1, round(math.hypot(dx, dy) * 1.3 / 70))
            near = []
            for x in d["events"]:
                if x.get("kind") != "limited" or not x.get("days"):
                    continue
                g2 = (d["extra"]["ev"].get(x["id"]) or {}).get("geo")
                if not g2:
                    continue
                fut = [k for k in x["days"] if iso(k) >= TODAY]
                if not fut:
                    continue
                m = _min(g0, g2)
                if m <= 15:
                    near.append((iso(fut[0]), m, x))
            near.sort(key=lambda t: (t[0], t[1]))
            if near:
                near_lim_html = '<h2>歩いて15分くらいで行ける、これからのイベント</h2><ul class="links">' + "".join(f'<li><a href="/event/{x["id"]}/">{E(x["t"])}</a>（{E(when_text(x)[:30])}・歩いて約{m}分）</li>' for _, m, x in near[:10]) + "</ul>"
    spot_rows = [b for nm in [x["n"] for x in ex.get("spots", [])] for b in [d["_spot_by_name"].get(nm)] if b]
    near_spots_html = ('<h2>歩いて10分以内のおむつ替え・授乳室・お湯</h2>' + matrix(spot_rows, spot_ids)) if spot_rows else ""
    # 経路のボタン（Googleマップの乗換案内。会場が1か所に決まっているときだけ。js/app.js の routable と同じ決まり）
    _v = re.sub(r"\s*(B?\d+|[０-９]+)\s*(F|Ｆ|階).*$", "", re.sub(r"（.*?）|「.*?」", "", e.get("venue") or "")).strip()
    route_btn = "" if (e.get("officialOnly") or not _v or re.search(r"各区|各地|市内各|\d+会場|か所|区内の会場|日によって違う|集合：|／|ほか|など", e.get("venue") or "")) else (
        '<a class="btn" data-act="route" href="https://www.google.com/maps/dir/?api=1&amp;travelmode=transit&amp;destination=' + urllib.parse.quote(_v + " 横浜") + '" target="_blank" rel="noopener">🚃 経路を調べる（Googleマップ）</a>')
    # エリアの施設が多いとき（関内・中華街は97か所）は、会場から歩いて10分以内だけを出し、全体は授乳室の一覧へ（2026年12月4日）
    if babies and spot_rows and len(babies) > 8:
        baby_sec = near_spots_html + f'<p class="small">{E(d["areas"].get(area, ""))}のエリア全体（{len(babies)}か所）は<a href="/spot/">授乳室・おむつ替えのある施設の一覧</a>や、<a href="/?e={E(e["id"])}">一覧で見る</a>のカードの中で見られます。</p>'
    elif babies:
        baby_sec = f'<h2>近くのおむつ替え・授乳室・お湯（{E(d["areas"].get(area, ""))}）</h2>' + matrix(babies, spot_ids)
    else:
        baby_sec = near_spots_html
    acc_html = ('<h2>行き方のめやす</h2><ul class="links">' + "".join(f"<li>{E(x)}</li>" for x in ex["acc"]) + "</ul>") if ex.get("acc") else ""
    food_html = food_list(ex.get("food", []), ex.get("courts", []))
    if not ex.get("food") and not ex.get("courts"):
        food_html = far_food_html(ex.get("farFood", []))
    if not babies and not spot_rows:
        baby_sec = far_spots_html(ex.get("farSpots", []), spot_ids)
    w1 = (e.get("ward") or "").split("・")[0]
    plays = [x for x in d["events"] if play_ok(x) and x["id"] != e["id"] and w1 and w1 in (x.get("ward") or "")]
    plays.sort(key=lambda x: (not str(x.get("place", "")).startswith("屋内"), x["t"]))
    play_html = (f'<h2>{E(w1)}の無料で遊べる場所（雨の日は屋内から）</h2><ul class="links">' + "".join(
        f'<li><a href="/event/{x["id"]}/">{E(x["t"])}</a>（{E(str(x.get("place", "")).replace("（", "・").split("・")[0])}）</li>' for x in plays[:8]) + "</ul>") if plays else ""
    sn = d.get("_spot_of_ev", {}).get(e["id"])
    same_spot = (f'<p class="tip">👶 {E(short(sn))}の授乳室・おむつ替え・お湯の場所（何階のどこか・パパも使えるか）は、<a href="/spot/{spot_ids[sn]}/">{E(short(sn))}の授乳室・おむつ替えのページ</a>にまとめています。</p>') if sn else ""
    rel = related_ids(e, d)
    rel_ids = {r[2]["id"] for r in rel}
    sameday_html = ""
    if e["kind"] == "limited" and e.get("days"):
        d0 = e["days"][0]
        same = [x for x in d["events"] if x["id"] != e["id"] and x["id"] not in rel_ids and x["kind"] == "limited" and d0 in (x.get("days") or [])]
        same.sort(key=lambda x: (w1 not in (x.get("ward") or ""), x["t"]))
        if same:
            sameday_html = (f'<h2 id="sameday">{E(jp_date(d0))}に開かれるほかの親子イベント</h2><ul class="links">' + "".join(
                f'<li><a href="/event/{x["id"]}/">{E(x["t"])}</a>（{E(x["ward"])}）</li>' for x in same[:8]) + "</ul>")
    # ひとことの要点（日時・場所・料金・対象・予約・雨の日を1行で。検索・AIの引用で最初に読まれるところ。2026年12月12日、利用者と決めた）
    _price = re.sub(r"（.*?）", "", e.get("priceText") or "")[:30] or {"free": "無料", "admission": "入園料のみ", "paid": "有料"}.get(e["price"], "")
    _when = (when_text(e) + "　" + e["time"]) if e["kind"] == "limited" else (e.get("period") or e["time"])
    if len(_when) > 70:  # 長いときは文の切れ目で切る（数字の途中で切らない）
        _c = _when[:70]; _i = max(_c.rfind("。"), _c.rfind("）"), _c.rfind("、"))
        _when = _c[:_i + 1].rstrip("。、") if _i > 20 else _c + "…"
    _resv = {True: "予約が必要", False: "予約なし", "some": "一部は予約が必要"}.get(e.get("resv"), "")
    lead = "。".join(x for x in [f"{_when}", f"{e['ward']}の{re.sub(r'（.*?）', '', e['venue'])[:40]}", _price and f"料金：{_price}", e.get("ageText") and f"対象：{e['ageText'][:30]}", _resv, d['rain'].get(e['rain'], '') and f"雨の日：{d['rain'].get(e['rain'], '')}"] if x) + "。"
    # このあと見るもの（1ページで帰る人が84%だったため、近くの授乳室・同じ日のイベント・今週末の特集・区の遊び場へつなぐ。2026年12月12日）
    nb = len(spot_rows) if spot_rows else len(babies)
    nxt = []
    if nb:
        nxt.append(f'<a class="btn" href="#baby" data-act="related">👶 近くの授乳室・おむつ替え（{nb}か所）</a>')
    elif ex.get("farSpots"):
        nxt.append('<a class="btn" href="#baby" data-act="related">👶 いちばん近い授乳室・おむつ替え</a>')
    if sameday_html:
        nxt.append(f'<a class="btn" href="#sameday" data-act="related">📅 {E(jp_date(e["days"][0]))}のほかの親子イベント</a>')
    nxt.append('<a class="btn" href="/matome/weekend/" data-act="related">🗓 今週末のおでかけ特集</a>')
    if w1 in WARD_SLUG:
        nxt.append(f'<a class="btn" href="/area/{WARD_SLUG[w1]}/" data-act="related">🛝 {E(w1)}の施設・遊び場とイベント</a>')
    if re.search(SENTO_RE, e["t"]) and not re.search(SENTO_SPOT_NG, e["t"]):
        nxt.append('<a class="btn" href="/matome/sento/" data-act="related">♨ ほかのスーパー銭湯・温泉もくらべる</a>')
    next_html = '<section class="nextbox"><h2>このあと見る</h2><div class="btns">' + "".join(nxt) + "</div></section>"
    body = f"""{ch}
<article class="card">
<h1>{E(e['t'])}</h1>
<p class="lead">{E(lead)}</p>
{'' if e.get('noShare') else '<p class="leadshare"><a class="btn line" data-lab="個別ページ（要点の下）" href="' + E(line_url(share_text)) + '" target="_blank" rel="noopener">💬 LINEで家族に送る</a></p>'}
{('<p class="small">✓ ' + E(e['asof']) + 'に公式で確認</p>') if e.get('asof') else ''}
{('<p class="tip">主催から「公式の情報を見てほしい」とのお願いがあるため、くわしい行き方・交通規制・当日の開催などは主催の公式ページで確認してください。</p><div class="btns"><a class="btn main" data-act="official" href="' + E(e['url']) + '" target="_blank" rel="noopener">' + E(e.get('officialLabel') or '主催の公式ページを開く') + '</a></div>') if e.get('officialOnly') else ''}
<ul class="chips">{chips}</ul>
<table class="info">
<tr><th>日にち</th><td>{E(when_text(e))}</td></tr>
<tr><th>時間</th><td>{E(e['time'])}</td></tr>
<tr><th>場所</th><td>{E(e['ward'])}・{E(e['venue'])}</td></tr>
<tr><th>料金</th><td>{E(e['priceText'])}</td></tr>
<tr><th>対象</th><td>{E(e['ageText'])}</td></tr>
<tr><th>予約</th><td>{E(e['resvText'])}</td></tr>
<tr><th>雨の日</th><td>{E(d['rain'].get(e['rain'], ''))}{'' if (e.get('rainText') or '').strip() in ('', d['rain'].get(e['rain'], '')) else '（' + E(e['rainText']) + '）'}</td></tr>
</table>
<p class="sum">{E(e['sum'])}</p>
{f'<p class="tip">💡 {E(e["tip"])}</p>' if e.get('tip') else ''}
<p class="small">{("情報の時点：" + E(e["asof"]) + "　") if e.get("asof") else ""}出典：{E(e['src'])}</p>
<div class="btns"><a class="btn main" data-act="official" href="{E(e['url'])}" target="_blank" rel="noopener">公式ページで確認</a>{resv}{route_btn}
<a class="btn" href="/?e={E(e['id'])}" rel="nofollow">一覧で見る（行き方・近くのごはん）</a>
{'' if e.get('noShare') else '<button type="button" class="btn" data-share="1">🔗 リンクを送る・コピー</button>\n<a class="btn line" href="' + E(line_url(share_text)) + '" target="_blank" rel="noopener">LINEで送る</a>\n<a class="btn xbtn" data-act="x_share" href="' + E(x_url(x_text, url + "?ref=share")) + '" target="_blank" rel="noopener">𝕏 Xで送る</a>'}</div>
</article>
{next_html}
{related_html(e, d, rel)}
{same_spot}
<section id="baby">{baby_sec}</section>
{acc_html}
{food_html}
{clothes_list(ex.get("clothes", []))}
{circles_html(e)}
{play_html}
{sib_html}
{near_lim_html}
{sameday_html}
{('<h2>近くのほかのイベント</h2><ul class="links">' + ''.join(f'<li><a href="/event/{x["id"]}/">{E(x["t"])}</a>（{E(when_text(x)[:30])}）</li>' for x in others) + '</ul>') if others else ''}
"""
    ld = [cld]
    vname, vward, vstreet = split_venue(e["venue"])
    vstreet = norm_street(vstreet)
    addr = {"@type": "PostalAddress", **({"streetAddress": vstreet} if vstreet else {}), "addressLocality": "横浜市" + (vward or ward1), "addressRegion": "神奈川県", "addressCountry": "JP"}
    g = (ex or {}).get("geo")
    geo = {"@type": "GeoCoordinates", "latitude": g[0], "longitude": g[1]} if g else None
    if e["kind"] == "limited" and e["days"]:
        # 開催日ごとに Event を1つずつ出す（毎週・毎月の催しを「初日〜最終日の連続開催」と読まれないように。
        # これからの日の近い順に最大12日。2026年12月9日、外部の点検で「Googleには1ページ1日しか伝わっていない」と指摘されたため）
        days_all = sorted(iso(k) for k in e["days"])
        days = [x for x in days_all if x >= TODAY] or days_all
        timed = isinstance(e.get("start"), int) and 0 < e["start"] < 1440 and re.search(r"\d", e["time"]) and not re.search(r"／|・\d|、\d", e["time"])
        yen = [int(x.replace(",", "")) for x in re.findall(r"(\d[\d,]*)\s*円", e.get("priceText", ""))]
        for dday in days[:12]:
            start = dday.isoformat()
            if timed:
                start += "T%02d:%02d:00+09:00" % divmod(e["start"], 60)
            ev = {"@context": "https://schema.org", "@type": "Event", "name": e["t"], "startDate": start, "endDate": dday.isoformat(),
                  "eventStatus": "https://schema.org/EventCancelled" if (e.get("cancelled") or (e.get("stop") or {}).get(f"{dday.month}/{dday.day}")) else "https://schema.org/EventScheduled",
                  "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
                  "location": {"@type": "Place", "name": vname, "address": addr, **({"geo": geo} if geo else {})},
                  "description": e["sum"], "image": [SITE + "img/ogp.jpg"], "url": url, "isAccessibleForFree": e["price"] == "free", "inLanguage": "ja"}
            # 料金（offers）：無料は0円、有料は料金の欄にある「○円」のいちばん安い金額。分からないものは入れない
            if e["price"] == "free" or yen:
                ev["offers"] = {"@type": "Offer", "price": 0 if e["price"] == "free" else min(yen), "priceCurrency": "JPY", "url": e.get("resvUrl") or e.get("url") or url,
                                "availability": "https://schema.org/InStock"}
            ld.append(ev)
    elif e["kind"] == "ongoing":
        # 通年の施設・遊び場・公園：Event ではなく場所として出す（公園は Park）
        typ = "Park" if re.search(r"公園|広場|ふるさと村", e["t"]) and e.get("place", "").startswith("屋外") else "TouristAttraction"
        pl = {"@context": "https://schema.org", "@type": typ, "name": e["t"], "description": e["sum"], "url": url, "image": [SITE + "img/ogp.jpg"],
              "address": addr, **({"geo": geo} if geo else {}),
              "isAccessibleForFree": e["price"] == "free", "publicAccess": True, "touristType": "子ども連れの家族", "inLanguage": "ja"}
        # 地図リンク：/spot/ と同じく、施設名（＋会場に書いた住所）で探す。会場が1か所に決まらないものには付けない
        if _v and not re.search(r"各区|各地|市内各|\d+会場|か所|区内の会場|日によって違う|集合：|／|ほか|など", e.get("venue") or ""):
            pl["hasMap"] = "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(re.sub(r"\s*(B?\d+|[０-９]+)\s*(F|Ｆ|階).*$", "", re.sub(r"[（(].*?[）)]", "", vname)).strip() + (f" 横浜市{vward}{vstreet}" if vstreet else f" 横浜市{vward or ward1}"))
        ld.append(pl)
    og = f"og/{e['id']}.jpg"
    for x in ld:
        if "image" in x: x["image"] = [SITE + og]
    return path, page(title, desc, path, body, ld, track_url=track_url, tpage=path, og=og,
                      og_alt=f"{e['t']}（{og_when(e)}・{ward1 or '横浜市'}）"), e["t"]


STAY_ROWS = (("bed", "ベビーベッド"), ("guard", "ベッドガード"), ("soine", "添い寝・子どもの料金"), ("amen", "子ども用アメニティ・貸し出し"), ("food", "子どもの食事"), ("mw", "電子レンジ・ポット"), ("park", "駐車場"))


STAY_N = 0  # 子連れで泊まるホテルの数（トップの特集の「ホテル」に出す）
# 楽天トラベルの予約リンク（楽天アフィリエイト。利用者と決めた、2026年12月30日。/stay/ だけに小さく出す）
RAKUTEN_AFF = "5bac058d.d57dd962.5bac058e.bf980471"
RAKUTEN_HOTEL = {  # BABY の名前の先頭 → 楽天トラベルの宿番号（楽天トラベルのページで確かめたもの）
    "横浜ベイホテル東急": "2003", "ヨコハマ グランド インターコンチネンタル": "5731", "ウェスティンホテル横浜": "183942",
    "ヒルトン横浜": "187474", "ヒルトン・ガーデン・イン横浜": "198625", "ザ・カハラ・ホテル": "187395",
    "三井ガーデンホテル横浜みなとみらいプレミア": "184792", "横浜東急REIホテル": "178443", "京急EXホテル みなとみらい横浜": "189139",
    "ナビオス横浜": "14800", "横浜みなとみらい万葉倶楽部": "50200", "ニューオータニイン横浜プレミアム": "104678",
    "横浜桜木町ワシントンホテル": "5242", "絹の湯 ホテルテラス横浜桜木町": "106151", "横浜マンダリンホテル": "239",
    "横浜ベイシェラトン": "1598", "リッチモンドホテル横浜駅前": "165714", "ハイアット リージェンシー 横浜": "178689",
    "ホテルJALシティ関内": "53714", "ダイワロイネットホテル横浜公園": "80777", "プロスタイル旅館 横浜馬車道": "167945",
    "ホテルニューグランド": "2013", "ローズホテル横浜": "18148", "エスカル横浜": "18980", "新横浜プリンスホテル": "19191",
    "新横浜グレイスホテル": "13847", "横浜テクノタワーホテル": "7587",
}
def rakuten_href(name):
    import urllib.parse as _u
    no = next((v for k, v in RAKUTEN_HOTEL.items() if name.startswith(k)), None)
    if not no:
        return ""
    dest = f"https://travel.rakuten.co.jp/HOTEL/{no}/{no}.html?cid=tr_af_1632"
    return f"https://hb.afl.rakuten.co.jp/hgc/{RAKUTEN_AFF}/?pc={_u.quote(dest, safe='')}&link_type=text"


def _hotel_official():
    """英語版 en/index.html の HOTELS（公式と確かめたホテルのサイト）から、日本語名→公式サイト"""
    try:
        m = re.search(r"const HOTELS = (\[.*?\]);\n", open(os.path.join(ROOT, "en", "index.html"), encoding="utf-8").read(), re.S)
        ja = lambda u: (u.replace("marriott.com/en-us/", "marriott.com/ja/").replace("hilton.com/en/", "hilton.com/ja/").replace("hyatt.com/hyatt-regency/en-US/", "hyatt.com/ja-JP/hotel/japan/hyatt-regency-yokohama/")
                        .replace("hyatt.com/ja-JP/hotel/japan/hyatt-regency-yokohama/hndry-hyatt-regency-yokohama", "hyatt.com/ja-JP/hotel/japan/hyatt-regency-yokohama/hndry")
                        .replace("://en.washington-hotels.jp/", "://www.washington-hotels.jp/"))  # 日本語版は日本語のページへ
        return {h["ja"]: ja(h["url"]) for h in json.loads(m.group(1)) if h.get("url")}
    except Exception:
        return {}


HOTEL_OFFICIAL = None


def hotel_official(name):
    global HOTEL_OFFICIAL
    if HOTEL_OFFICIAL is None:
        HOTEL_OFFICIAL = _hotel_official()
    return next((u for k, u in HOTEL_OFFICIAL.items() if name.startswith(k) or k.startswith(name)), "")


def rakuten_btn(name):
    """施設ページのボタンの並び（公式ページ・地図の横）に出す予約ボタン。目立たせすぎない白いボタン（利用者、2026年12月30日）"""
    href = rakuten_href(name)
    return f'<a class="btn" data-act="resv" href="{href}" target="_blank" rel="nofollow sponsored noopener">🛏 楽天トラベルで予約<span class="small">（PR）</span></a>\n' if href else ""


def rakuten_link(name):
    """予約の1行：公式サイト・楽天トラベル（PR）を並べる（利用者、2026年12月30日「公式・楽天・アゴダが並んでればいい」。アゴダは登録後に足す）"""
    href, off = rakuten_href(name), hotel_official(name)
    parts = ([f'<a href="{E(off)}" target="_blank" rel="noopener">公式サイト</a>'] if off else []) + ([f'<a href="{href}" target="_blank" rel="nofollow sponsored noopener">楽天トラベル</a>（PR）'] if href else [])
    if not parts:
        return ""
    return f'<p class="small" style="color:#6b7280;margin:2px 0 8px">予約：{"・".join(parts)}</p>'


def stay_html(st, h="h2", head=True):
    """ホテルの「泊まるとき」（ベビーベッド・ベッドガード・添い寝など）。書いていないものは「公式ページに記載なし」"""
    if not st: return ""
    rows = "".join(f'<tr><th>{lab}</th><td>{E(st.get(k) or "公式ページに記載なし")}</td></tr>' for k, lab in STAY_ROWS if k != "park" or st.get(k))
    return ((f'<{h} id="stay">🛏 泊まるとき（ベビーベッド・ベッドガード・添い寝）</{h}>' if head else "") + f'<table class="info">{rows}</table>'
            f'<p class="small">出典：{E(st.get("src", ""))}（{E(st.get("checked", ""))}確認）。台数に限りがあるものは、予約のときにホテルへ頼んでおくと安心です。</p>')


def _addr_src(ad, b):
    """住所の出典。src がアドレスならリンク、文の中にアドレスがあればそれをリンク、ない（「○○公式（利用者が送った本文）」など）ときは施設の公式ページ（url）へ、それもなければ文だけ（2026年12月30日、利用者が開いたら「ページが見つかりません」になったため）"""
    src = ad.get("src") or ""
    m = re.search(r"https?://[^\s　）)」、。]+", src)
    if re.match(r"https?://", src):
        return f'<a href="{E(src)}" target="_blank" rel="noopener">公式ページ</a>'
    if m:
        return f'<a href="{E(m.group(0))}" target="_blank" rel="noopener">公式ページ</a>・{E(src)}'
    if re.match(r"https?://", b.get("url") or ""):
        return f'<a href="{E(b["url"])}" target="_blank" rel="noopener">公式ページ</a>・{E(src)}'
    return E(src)


# お宮参り・七五三の神社・お寺（tools/shrines.json。各神社・お寺の公式ページで確かめたもの。2027年1月1日、利用者と決めた：
# 祖父母が泊まりに来てお宮参り・七五三に行くとき、ホテルと神社を行き来できるように。初詣のイベントは1/3で終わるので、別のデータとして持つ）
SHRINES = json.load(open(os.path.join(ROOT, "tools", "shrines.json"), encoding="utf-8")) if os.path.exists(os.path.join(ROOT, "tools", "shrines.json")) else []
def _geo_m(a, b):
    import math
    dy = (a[0] - b[0]) * 111000; dx = (a[1] - b[1]) * 111000 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)
def shrine_id(s):
    return "s" + hash_id("神社:" + s["n"])
def _dist_txt(m):
    return f"歩いて約{max(1, round(m * 1.3 / 70))}分" if m <= 1500 else f"直線で約{m / 1000:.1f}km"
def shrine_near_html(g):
    """ホテルのページに出す「近くのお宮参り・七五三の神社・お寺」（近い3か所、10km以内）"""
    if not g or not SHRINES: return ""
    xs = sorted(((_geo_m(g, x["g"]), x) for x in SHRINES if x.get("g")), key=lambda t: t[0])
    xs = [t for t in xs if t[0] <= 10000][:3]
    if not xs: return ""
    li = "".join(f'<li><a href="/matome/omiyamairi/#{shrine_id(x)}">{E(x["n"])}</a>（{E(x["ward"])}・{_dist_txt(m)}）</li>' for m, x in xs)
    return ('<h2>近くのお宮参り・七五三の神社・お寺</h2><p class="small">実家の家族が泊まりに来て、お宮参りや七五三に行くときに。ご祈祷の受付時間・初穂料・予約は'
            '<a href="/matome/omiyamairi/">お宮参り・七五三の特集</a>にまとめています。</p><ul class="links">' + li + '</ul>')

def spot_page(b, area, d, spot_ids, track_url):
    sid = spot_ids[b["n"]]
    path = f"spot/{sid}/"
    has = [n for n, v in (("おむつ替え", b.get("d")), ("授乳室", b.get("f")), ("調乳のお湯", b.get("w")), ("離乳食のレンジ", b.get("mw"))) if v is True]
    # 検索する人は「何階？」を知りたいので、場所（○F・○階）が分かる施設は題名でそれを伝える
    floor = re.search(r"\d\s*[FＦ階]", b.get("where") or "")
    # 同じ駅・施設に場所違いの項目（「京急 横浜駅（北）」「（中央）」など）があるときは、かっこ書きを残して題名・説明が重ならないようにする
    nm = b["n"] if sum(1 for k in spot_ids if short(k) == short(b["n"])) > 1 else short(b["n"])
    # 検索する人は「何階？」を知りたいので、題名に答え（階）を入れる（2026年12月3日、Search Consoleで「○○ 授乳室」が6〜9位なのにクリック率1%前後だったため）
    fl = []
    for m in re.finditer(r"(\d+号館)?\s*(B?\d+)\s*[FＦ階]", b.get("where") or ""):
        tok = (m.group(1) or "") + m.group(2) + "F"
        if tok not in fl:
            fl.append(tok)
    amen = "・".join(n for n, v in (("お湯", b.get("w")), ("レンジ", b.get("mw"))) if v is True)
    tail = f"｜{amen}あり｜KidsTrip" if amen else "｜KidsTrip"
    if fl:
        # 授乳室かおむつ替えのどちらかだけの施設は、あるものだけを題名に（ないものを「ある」と読まれないように。2026年12月13日、利用者の希望）
        what = "授乳室・おむつ替え" if b.get("f") is True or b.get("d") is not True else "おむつ交換台"
        if b.get("f") is True and b.get("d") is not True:
            what = "授乳室"
        title = f"{nm}の{what}は{'・'.join(fl[:3])}{'ほか' if len(fl) > 3 else ''}{tail}"
    elif b.get("d") is True or b.get("f") is True:
        # 階が分からない施設は、問いと答え（確かめられた設備）の形にする（2026年12月12日。785ページが同じ形の題名で画一的と外部の点検で指摘されたため）
        hs = [{"調乳のお湯": "お湯", "離乳食のレンジ": "レンジ"}.get(x, x) for x in has]
        title = f"{nm}に授乳室・おむつ替えはある？｜{'・'.join(hs)}あり｜KidsTrip"
    else:
        title = f"{nm}の授乳室・おむつ替え・お湯{'・電子レンジ' if b.get('mw') else ''}｜KidsTrip"
    # 検索結果で答え（どこにあるか）が先に見えるように、場所から書く（エリア名のかっこは入れない）
    sx0 = d["extra"]["sp"].get(b["n"], {})
    pp0 = sx0.get("papa") or {}
    desc = (f"【{nm}の授乳室・おむつ替え】{b['where']}。" if b.get("where") else f"{nm}の赤ちゃん設備。") + ("・".join("おむつ替え（オムツ交換台）" if x == "おむつ替え" else x for x in has) + "あり。" if has else "") + (f"パパ：{re.sub(r'^[^ぁ-んァ-ン一-龥A-Za-z]+', '', pp0['label']).strip()}。" if pp0.get("label") and "未確認" not in pp0["label"] else "")
    desc = desc[:150]
    ch, cld = crumbs([("トップ", "/"), ("授乳室・おむつ替えのある施設", "/spot/")] + ([(SPOT_AREA_PAGES[area], f"/spot/area/{area}/")] if area in SPOT_AREA_PAGES else []) + [(short(b["n"]), "")])
    se = d.get("_ev_of_spot", {}).get(b["n"])
    same_ev = (f'<p class="tip">🎟 {E(short(b["n"]))}の料金・開いている時間・遊び方・行き方は、<a href="/event/{se["id"]}/">{E(se["t"])}のページ</a>にまとめています。</p>') if se else ""
    evs = [x for x in d["events"] if x.get("area") == area][:10]
    sx = d["extra"]["sp"].get(b["n"], {})
    pp = sx.get("papa")
    papa_html = f'<h2>パパも使える？</h2><p><b>{E(pp["label"])}</b>　{E(pp["t"])}</p>' if pp and pp.get("label") else ""
    ev_by_id = {x["id"]: x for x in d["events"]}
    geo_ev = [ev_by_id[x["id"]] for x in sx.get("events", []) if x["id"] in ev_by_id and ev_by_id[x["id"]] not in evs]
    near_ev_html = ('<h2>歩いて15分くらいで行けるイベント・遊び場</h2><ul class="links">' + "".join(
        f'<li><a href="/event/{x["id"]}/">{E(x["t"])}</a>（{E(when_text(x)[:30])}）</li>' for x in geo_ev[:8]) + "</ul>") if geo_ev else ""
    near = [x for x in d["baby"].get(area, []) if x["n"] != b["n"]]
    # 同じエリアの表は、この施設から近い順に10か所まで（エリア全部を並べると、どのページの終わりも同じ長い表になるため。2026年12月13日）
    _g = sx.get("geo")
    if _g and area == "other":
        # 「そのほかの地域」の施設（病院など）は、エリアを問わず近くの施設から探す（法事の施設は除く。2026年12月30日、点検で近くの表が出ていなかったため）
        near = [x for a2, xs in d["baby"].items() if a2 != "hoji" for x in xs if x["n"] != b["n"]]
    if _g:
        import math
        def _km(x):
            g2 = (d["extra"]["sp"].get(x["n"]) or {}).get("geo")
            if not g2:
                return None
            dy = (g2[0] - _g[0]) * 111.0
            dx = (g2[1] - _g[1]) * 111.0 * math.cos(math.radians(_g[0]))
            return math.hypot(dx, dy)
        near = sorted([(k, x) for x in near for k in [_km(x)] if k is not None and k <= 3.0], key=lambda t: t[0])
        near = [x for _, x in near[:10]]
    elif area == "other" or len(near) > 10:
        near = []  # 位置が分からない施設では、関係の薄い長い表を出さない
    ex = "".join(f"<li>{E(x)}</li>" for x in b.get("ex") or [])
    ad = sx.get("addr")
    from urllib.parse import quote
    if sx.get("geoSrc") == "official":
        map_url = f"https://www.google.com/maps/search/?api=1&query={sx['geo'][0]},{sx['geo'][1]}"
    else:  # 座標が確かめられていないときは名前（＋公式の住所）で探す
        map_url = "https://www.google.com/maps/search/?api=1&query=" + quote(short(b["n"]) + (f" 横浜市{ad['ward']}{ad['st']}" if ad else " 横浜"))
    addr_row = (f'<tr><th>住所</th><td>{("〒" + E(ad["zip"]) + " ") if ad.get("zip") else ""}神奈川県横浜市{E(ad["ward"])}{E(ad["st"])}{("（" + E(ad["sub"]) + "）") if ad.get("sub") else ""}'
                f'<div class="small">（{_addr_src(ad, b)}{("・" + E(ad["via"])) if ad.get("via") else ""}・{E(ad["checked"])}確認）</div></td></tr>') if ad else ""
    body = f"""{ch}
<article class="card">
<h1>{E(b['n'])}の授乳室・おむつ替え・お湯</h1>
<table class="bm"><thead><tr><th>場所</th><th>おむつ替え</th><th>授乳室</th><th>お湯</th><th>レンジ</th></tr></thead><tbody><tr><th>{E(short(b['n']))}</th>{mark(b.get('d'))}{mark(b.get('f'))}{mark(b.get('w'))}{mark(b.get('mw'))}</tr></tbody></table>
<p class="legend">○ あり　× なし　？ 調べた範囲で確認できず</p>
<h2>{"授乳室・おむつ替えの場所" if (b.get("d") or b.get("f")) else "場所"}{"と住所" if ad else ""}</h2>
<table class="info"><tr><th>場所</th><td>{E(b.get('where'))}</td></tr><tr><th>エリア</th><td>{E(d['areas'].get(area, ''))}</td></tr>{addr_row}{('<tr><th>電子レンジ</th><td>' + E(b.get('mwText')) + '</td></tr>') if b.get('mwText') else ''}</table>
{f'<ul class="chips">{ex}</ul>' if ex else ''}
<p class="sum">{E(b.get('note'))}</p>
<p class="small">出典：{E(b.get('src'))}</p>
<div class="btns"><a class="btn main" data-act="official" href="{E(b.get('url'))}" target="_blank" rel="noopener">公式ページで確認</a>
<a class="btn" data-act="route" href="{E(map_url)}" target="_blank" rel="noopener">地図で見る</a>
{(f'<a class="btn" data-act="official" href="{E(hotel_official(b["n"]))}" target="_blank" rel="noopener">🏨 公式サイトで予約</a>' + chr(10)) if b.get("stay") and hotel_official(b["n"]) else ""}{rakuten_btn(b["n"]) if b.get("stay") else ""}<button type="button" class="btn" data-share="1">🔗 リンクを送る・コピー</button>
<a class="btn line" href="{E(line_url(f"【{b['n']}】授乳室・おむつ替え" + chr(10) + SITE + path + "?ref=share"))}" target="_blank" rel="noopener">LINEで送る</a>
<a class="btn xbtn" data-act="x_share" href="{E(x_url(f"{b['n']}の授乳室・おむつ替え"[:90], SITE + path + "?ref=share"))}" target="_blank" rel="noopener">𝕏 Xで送る</a></div>
</article>
{SENTO_LINK if (re.search(SENTO_RE, b["n"]) and not re.search(SENTO_SPOT_NG, b["n"])) else ""}
{stay_html(b.get("stay"))}{rakuten_link(b["n"]) if b.get("stay") else ""}{'<p class="small"><a href="/stay/">子連れで泊まるホテルの一覧（ほかのホテルと比べる）</a></p>' if b.get("stay") else ""}
{shrine_near_html((d["extra"]["sp"].get(b["n"]) or {}).get("geo")) if b.get("stay") else ""}
{same_ev}
{papa_html}
{food_list(sx.get("food", []), sx.get("courts", [])) or far_food_html(sx.get("farFood", []))}
{far_spots_html(sx.get("farSpots", []), spot_ids, "近くのほかのおむつ替え・授乳室（5km以内・近い順）")}
{clothes_list(sx.get("clothes", []))}
{(('<h2>近くのほかの赤ちゃん設備（約3km以内・近い順）</h2>' if _g else '<h2>同じエリアのほかの赤ちゃん設備</h2>') + matrix(near, spot_ids)) if near else ''}
{near_ev_html}
{('<h2>このあたりのイベント</h2><ul class="links">' + ''.join(f'<li><a href="/event/{x["id"]}/">{E(x["t"])}</a>（{E(when_text(x)[:30])}）</li>' for x in evs) + '</ul>') if evs else ''}
"""
    # 説明が短いとき（「駅にトイレなし。」など）は、ページにある中身（設備の有無・近くの授乳室・ごはん・イベント）を足して60字以上にする
    if len(desc) < 60:
        nos = [n for n, v in (("おむつ替えの台", b.get("d")), ("授乳室", b.get("f")), ("調乳のお湯", b.get("w"))) if v is False]
        if nos and not re.search(r"トイレなし|記載なし|未確認", b.get("where") or ""): desc += "・".join(nos) + "はなし。"
        more = [x for x, ok in (("近くの授乳室・おむつ替え", near), ("子連れで入れるごはん", sx.get("food") or sx.get("courts")), ("イベント・遊び場", evs or geo_ev)) if ok]
        if more: desc += f"{d['areas'].get(area, '') or 'このあたり'}の" + "・".join(more) + "も載せています。"
        desc = desc[:150]
    feats = [{"@type": "LocationFeatureSpecification", "name": n, "value": v} for n, v in (("おむつ替え", b.get("d")), ("授乳室", b.get("f")), ("調乳のお湯", b.get("w")), ("離乳食用の電子レンジ", b.get("mw"))) if isinstance(v, bool)]
    og = f"og/spot-{sid}.jpg"
    place = {"@context": "https://schema.org", "@type": spot_type(b["n"]), "name": short(b["n"]), "description": desc, "url": SITE + path, "image": [SITE + og],
             "address": {"@type": "PostalAddress", **({"streetAddress": ad["st"]} if ad else {}), "addressLocality": "横浜市" + (ad["ward"] if ad else ""),
                         "addressRegion": "神奈川県", **({"postalCode": ad["zip"]} if ad and ad.get("zip") else {}), "addressCountry": "JP"},
             "amenityFeature": feats, "publicAccess": True}
    if b.get("url"): place["sameAs"] = b["url"]
    # 借りた座標（会場の名前のパターンから）は構造化データに出さない。地図リンクに座標を使うのは公式で確かめたものだけ
    if sx.get("geo") and sx.get("geoSrc") != "borrowed": place["geo"] = {"@type": "GeoCoordinates", "latitude": sx["geo"][0], "longitude": sx["geo"][1]}
    place["hasMap"] = map_url
    return path, page(title, desc, path, body, [cld, place], track_url=track_url, tpage=path, og=og,
                      og_alt=f"{short(b['n'])}の赤ちゃん設備（おむつ替え・授乳室・お湯）"), b["n"]


# 施設ページの構造化データの型（名前から。合わないものは Place のまま）。上から順に見る
SPOT_TYPES = [
    (r"セブン-イレブン|ローソン|デイリーヤマザキ|ファミリーマート", "ConvenienceStore"),
    (r"ホテル|宿|海員会館", "Hotel"), (r"映画館|シネマ", "MovieTheater"), (r"カラオケ|万葉倶楽部", "EntertainmentBusiness"),
    (r"薬局|クリエイトエス・ディー", "Pharmacy"), (r"クリニック", "MedicalClinic"), (r"デンタル|歯科", "Dentist"), (r"一時預かり", "ChildCare"),
    (r"美容室|美容院|ヘアサロン|理容", "HairSalon"), (r"ネイル", "NailSalon"),
    (r"POLA|ノエビア|整体|鍼灸|治療院|アロマ|Luce", "HealthAndBeautyBusiness"),
    (r"チャイナドレス", "Store"),
    (r"子育て支援拠点|とことこ|地区センター|コミュニティハウス|ケアプラザ|あーすぷらざ|防災センター", "CivicStructure"),
    (r"ベビーケアスペース", "TrainStation"), (r"YCAT|エア・ターミナル", "BusStation"), (r"客船ターミナル", "BoatTerminal"),
    (r"動物園|ズーラシア", "Zoo"), (r"シーパラダイス|アクアリウム|水族館", "Aquarium"), (r"図書館", "Library"),
    (r"象の鼻テラス|中華街|大世界|マリンタワー|レストラン船|キリンビール|ストロベリーパーク|フォレストアドベンチャー|ウォーターパーク", "TouristAttraction"),
    (r"コスモワールド", "AmusementPark"),
    (r"外交官の家|イギリス館|番館|エリスマン邸|開港記念会館|大倉山記念館", "LandmarksOrHistoricalBuildings"), (r"總持寺", "BuddhistTemple"),
    (r"博物館|美術館|資料館|記念館|資料室|ミュージアム|文学館|科学館|保存館|技術館|文化館|ギャラリー|ニュースパーク|プラネタリア|博覧館|人形の家|文庫|氷川丸|日本丸|ライブラリー|Mulabo|Beauty Park", "Museum"),
    (r"公園|三溪園|こどもの国", "Park"),
    (r"スタジアム|アリーナ|球技場", "StadiumOrArena"), (r"プール|武道館|スポーツセンター", "SportsActivityLocation"),
    (r"能楽堂|にぎわい座|ホール", "PerformingArtsTheater"), (r"パシフィコ", "EventVenue"),
    (r"区役所|市役所|県庁|赤十字", "GovernmentBuilding"),
    (r"百貨店|高島屋|そごう", "DepartmentStore"),
    (r"モール|ららぽーと|ワールドポーターズ|クイーンズスクエア|ランドマークプラザ|MARK IS|ルミネ|ジョイナス|モアーズ|ポルタ|シァル|CIAL|トレッサ|アウトレット|東急スクエア|ニュウマン|コレットマーレ|ベイクォーター|ソラトス|ミオカ|みなも|TOKYU S\.C|カエデウォーク|テラス|ビブレ|スカイビル|アソビル|BASEGATE|モディ|サクラス|トツカーナ|アベニュー|LICOPA|イオン|アピタ|S\.C\.|MARINE & WALK|赤レンガ倉庫|ハンマーヘッド|HOME'S|キュービックプラザ|プリンスペペ|港南台バース|港南台バーズ|ウィング上大岡|ブランチ|ショッピングストリート|元町スカイビル", "ShoppingCenter"),
    (r"スーパー|パルケ", "GroceryStore"), (r"ドン・キホーテ|ヨドバシ|ノジマ|CeeU|眼鏡|文具|履物|自然食品|さゆり堂|杉本家|タッチまいはぁと|チャイナドレス", "Store"),
]


def spot_type(n):
    for rx, t in SPOT_TYPES:
        if re.search(rx, n):
            return t
    return "Place"


MIN_CHARS = 400  # 本文（タグ・スクリプトを除いた文字数）がこれより少ないページは noindex・sitemapから外す


def body_chars(htmltext):
    s = re.sub(r"(?s)<(script|style|head)[^>]*>.*?</\1>", "", htmltext)
    s = re.sub(r"(?s)<footer.*?</footer>", "", s)
    return len(re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", s))))


# 本文のうち、そのページだけの中身の字数（2026年12月23日、AdSense の「修正が必要」を受けて。利用者と決めた）。
# 「近くの○○」「このあと見る」など自動の一覧から下と、20ページ以上に同じ文がある決まり文句は数えない。
# これが少ないページ（施設ページ OWN_MIN["spot"]・イベントページ OWN_MIN["event"] 未満）は、設備や説明が足りて厚くなるまで noindex・sitemapから外す。
OWN_MIN = {"spot": 150, "event": 200}
_NEAR_RX = re.compile(r'<(?:section|div)[^>]*class="nextbox"|<h2[^>]*>\s*(?:歩いて|近くの|このあと見る|同じ日に|[^<]{0,12}の無料で遊べる場所|これからの)')


def _own_sents(htmltext):
    s = re.sub(r"(?s)<(script|style|head)[^>]*>.*?</\1>", "", htmltext)
    s = re.sub(r"(?s)<footer.*?</footer>", "", s)
    m = _NEAR_RX.search(s)
    if m:
        s = s[:m.start()]
    t = html.unescape(re.sub(r"<[^>]+>", "\n", s))
    return [x.strip() for x in re.split(r"[。\n]", t) if x.strip()]


def thin_sets(built):
    """body_chars が MIN_CHARS 未満か、そのページだけの中身が OWN_MIN 未満のページの id（種類ごと）"""
    sents = {k: {pid: _own_sents(h) for pid, (_, h, _) in built[k].items()} for k in built}
    cnt = {}
    for k in sents:
        for v in sents[k].values():
            for x in set(v):
                cnt[x] = cnt.get(x, 0) + 1
    out = {}
    for k in built:
        out[k] = set()
        for pid, (_, h, _) in built[k].items():
            own = sum(len(re.sub(r"\s", "", x)) for x in sents[k][pid] if cnt[x] < 20)
            if body_chars(h) < MIN_CHARS or own < OWN_MIN.get(k, 0):
                out[k].add(pid)
    return out


def _norm(x):
    return re.sub(r"[\s　（）()「」『』・〜~\-—:：、。,.!！?？'\"]", "", x or "").lower()


def en_links(d, spots, spot_ids):
    p = os.path.join(ROOT, "en", "index.html")
    if not os.path.exists(p):
        return
    src = open(p, encoding="utf-8").read()
    jas = []
    ev0 = src.find("const EVENTS")
    ev1 = src.find("];", ev0) if ev0 >= 0 else -1
    for m in re.finditer(r'\bn:\s*"((?:[^"\\]|\\.)*)",\s*ja:\s*"((?:[^"\\]|\\.)*)"(?:,\s*a:\s*"(\w+)")?', src):
        is_ev = ev0 <= m.start() <= ev1
        jas.append((m.group(1).replace('\\"', '"'), m.group(2), "event" if is_ev else "spot", "events" if is_ev else (m.group(3) or "other")))
    for m in re.finditer(r'"a": "(\w+)", "n": "((?:[^"\\]|\\.)*)", "ja": "((?:[^"\\]|\\.)*)"', src):
        jas.append((m.group(2).replace('\\"', '"'), m.group(3), "spot", m.group(1)))
    ev_keys = [(_norm(re.split(r"[（(]", e["t"])[0]), _norm(e["t"]), "event", e["id"], e["t"]) for e in d["events"]]
    sp_keys = [(_norm(re.split(r"[（(]", n)[0]), _norm(n), "spot", spot_ids[n], short(n)) for n in spots]
    found, seen = [], set()
    for en, ja, prefer, area in jas:
        j = _norm(ja)
        if len(j) < 3:
            continue
        best = None
        for core, full, kind, pid, name in sp_keys + ev_keys:
            if len(core) < 3:
                continue
            # かっこの中だけに名前が出てくるもの（例：「キッズガーデン（ヨルノヨ × …）」）には結びつけない
            if j == core or j == full or (len(j) >= 4 and (j in core or core in j)):
                score = (0 if kind == prefer else 1, abs(len(core) - len(j)))
                if best is None or score < best[0]:
                    best = (score, kind, pid, name)
        if best and (best[1], best[2]) not in seen:
            seen.add((best[1], best[2]))
            found.append((en, best[1], best[2], best[3], area))
    # 同じ場所が「案内ページ（/event/）」と「授乳室・おむつのページ（/spot/）」の両方に出るときは、/spot/ の方に印を付けて区別する
    def base(x): return re.split(r"\s+(?:&|—|-|\()", x)[0].strip().lower()
    ev_bases = {base(f[0]) for f in found if f[1] == "event"}
    AREA_ORDER = [("mm", "Minato Mirai & Yokohama Station"), ("kannai", "Chinatown, Yamashita & Kannai"), ("north", "North Yokohama (Shin-Yokohama)"),
                  ("zoo", "Zoos & aquariums"), ("park", "Big parks & suburbs"), ("south", "Big parks & suburbs"), ("other", "Big parks & suburbs"), ("events", "Seasonal events")]
    groups = {}
    for en, k, pid, name, area in found:
        label = dict(AREA_ORDER).get(area, "Big parks & suburbs")
        extra = ' <span class="ja">· nursing rooms &amp; diapers</span>' if k == "spot" and base(en) in ev_bases else ""
        groups.setdefault(label, []).append(f'<li><a href="/{k}/{pid}/" hreflang="ja">{E(en)}</a> <span class="jp">JP</span>{extra} <span class="ja" lang="ja">{E(name)}</span></li>')
    order = []
    for _, lab in AREA_ORDER:
        if lab not in order: order.append(lab)
    items = "".join(f'<details class="jagrp"><summary>{E(lab)} ({len(groups[lab])})</summary><ul class="jalinks">{"".join(groups[lab])}</ul></details>' for lab in order if lab in groups)
    hubs = ('<p class="jahubs">Full lists (in Japanese, use your browser\'s translate): '
            '<a href="/spot/" hreflang="ja">All nursing rooms &amp; diaper changing spots by area</a> <span class="jp">JP</span> · '
            '<a href="/event/" hreflang="ja">All family events by month</a> <span class="jp">JP</span> · '
            '<a href="/area/" hreflang="ja">Places to go with kids, by ward</a> <span class="jp">JP</span> · '
            '<a href="/eki/" hreflang="ja">Diaper changing at stations</a> <span class="jp">JP</span> · '
            '<a href="/matome/weekend/" hreflang="ja">This weekend</a> <span class="jp">JP</span></p>'
            + ('<p class="jahubs">Nursing rooms &amp; diaper changing by area (JP): ' + " · ".join(f'<a href="/spot/area/{k}/" hreflang="ja">{v}</a>' for k, v in EN_SPOT_AREAS if k in SPOT_AREA_PAGES) + '</p>'))
    block = ('<!--JA:START--><section id="ja-pages">' + hubs + '<details class="fold"><summary><h2 class="fsum">More details (in Japanese)'
             f'<span class="sub">{len(found)} Japanese pages (spots &amp; events), grouped by area — tap to open</span></h2></summary>'
             '<p>Each page below (marked <span class="jp">JP</span>) is in Japanese, with the official link, access, nearby family restaurants, and nursing rooms / diaper changing within walking distance. Use your browser\'s translate feature.</p>'
             f'{items}</details></section><!--JA:END-->')
    if "<!--JA:START-->" in src:
        src = re.sub(r"(?s)<!--JA:START-->.*?<!--JA:END-->", lambda _: block, src)
    else:
        src = src.replace('  <section id="baby">', block + '\n  <section id="baby">', 1)
    open(p, "w", encoding="utf-8").write(src)


ENDED_DIR = os.path.join(ROOT, "tools", "ended")


def save_ended_body(kind, pid):
    """一覧から外れた日に、それまでのページの本文（カード）を tools/ended/ に残す（掲載終了ページで「開催時の情報」として見せる）"""
    out = os.path.join(ENDED_DIR, f"{pid}.html")
    src = os.path.join(ROOT, kind, pid, "index.html")
    if os.path.exists(out) or not os.path.exists(src):
        return
    s = open(src, encoding="utf-8").read()
    if "掲載終了" in s:
        return
    m = re.search(r'(?s)<article class="card">.*?</article>', s)
    if m:
        os.makedirs(ENDED_DIR, exist_ok=True)
        open(out, "w", encoding="utf-8").write(m.group(0))


def ended_page(kind, pid, name, d=None):
    path = f"{kind}/{pid}/"
    what = "イベント" if kind == "event" else "施設の情報"
    saved = ""
    fp = os.path.join(ENDED_DIR, f"{pid}.html")
    if os.path.exists(fp):
        saved = open(fp, encoding="utf-8").read()
    ward = ""
    past = ""
    if saved:
        mw = re.search(r"<th>場所</th><td>([^<・]+区)", saved)
        ward = mw.group(1) if mw else ""
        md = re.search(r"<th>日にち</th><td>([^<]*)</td>", saved)
        last = md.group(1) if md else ""
        # 開催時のカードから、共有ボタンや一覧へのリンクを外し、公式ページへのボタンだけ残す
        card = re.sub(r'(?s)^<article class="card">', "", saved)
        card = re.sub(r'(?s)</article>$', "", card)
        card = re.sub(r"(?s)<h1>.*?</h1>", "", card)
        card = re.sub(r'<a class="btn"[^>]*href="/\?e=[^"]*"[^>]*>.*?</a>', "", card)
        card = re.sub(r'(?s)<button[^>]*data-share[^>]*>.*?</button>', "", card)
        card = re.sub(r'(?s)<a class="btn line"[^>]*>.*?</a>', "", card)
        card = re.sub(r'(?s)<a class="btn xbtn"[^>]*>.*?</a>', "", card)
        card = card.replace("公式ページで確認", "公式ページ（次の開催のお知らせもここで）")
        past = f'<h2>開催していたときの情報</h2><p class="small">ここから下は、掲載していたときの内容です（{E(last)}）。次の開催の日にちや料金は変わることがあるので、公式ページで確かめてください。</p>{card}'
    rel = ""
    if d is not None and kind == "event":
        evs = d["events"]
        same = [e for e in evs if ward and e.get("ward") == ward and e.get("kind") == "limited"][:8]
        play = [e for e in evs if ward and e.get("ward") == ward and e.get("kind") == "ongoing" and e.get("price") == "free" and (e.get("freeplay") or e.get("animal") or e.get("ride"))][:6]
        if not same:
            same = [e for e in evs if e.get("kind") == "limited"][:8]
        lab = f"{ward}で" if ward and any(e.get("ward") == ward for e in same) else "横浜で"
        rel += f'<h2>{E(lab)}これから開かれる親子イベント</h2><ul class="links">' + "".join(
            f'<li><a href="/event/{e["id"]}/">{E(e["t"])}</a>（{E(e.get("ward", ""))}）</li>' for e in same) + "</ul>"
        if play:
            rel += f'<h2>{E(ward)}の無料で遊べる場所</h2><ul class="links">' + "".join(
                f'<li><a href="/event/{e["id"]}/">{E(e["t"])}</a></li>' for e in play) + "</ul>"
    # 同じ区の「子連れで行ける施設・遊び場」へのボタン（2026年12月9日、外部の点検で掲載終了ページから区のページへの導線がないと指摘されたため）
    area_btn = f'<a class="btn" href="/area/{WARD_SLUG[ward]}/">{E(ward)}の施設・遊び場・イベント</a>' if ward in WARD_SLUG else ""
    body = f"""<p class="crumb"><a href="/">トップ</a> ＞ <a href="/">イベント</a> ＞ {E(name)}（掲載終了）</p>
<article class="card"><p class="ended">この{what}は終わりました。いまは一覧に出していません</p><h1>{E(name)}</h1>
<p>開催が終わったか、情報を確かめられなくなったため、一覧から外しました。同じ{E(ward) if ward else "地域"}でこれから開かれるイベントや、無料で遊べる場所を下にまとめています。</p>
<div class="btns"><a class="btn main" href="/">いまのイベントを見る</a>{area_btn}<a class="btn" href="/#foodall">ごはん・おむつを見る</a></div></article>
{rel}{past}"""
    og = f"og/{pid}.jpg" if kind == "event" and os.path.exists(os.path.join(ROOT, "og", f"{pid}.jpg")) else None
    return path, page(f"{name}（掲載終了）｜KidsTrip", f"{name}の掲載は終わりました。開催していたときの情報と、{ward or '横浜'}でこれから開かれる親子イベントをまとめています。", path, body, [], noindex=True, og=og)


ABOUT_BODY = """<p class="crumb"><a href="/">トップ</a> ＞ このサイトについて</p>
<article class="card">
<h1>このサイトについて</h1>
<p>KidsTrip（キッズトリップ）は、横浜で子どもと出かける家族のための、イベントとおでかけ情報の一覧です。週末・祝日を中心に、0歳から小学生くらいまでの親子が楽しめる催しと、近くのおむつ替え・授乳室・調乳のお湯、子連れで入りやすいごはんをまとめています。毎日情報を見直しています。</p>
<h2>このサイトをつくった理由</h2>
<p>横浜で子どもと出かけるとき、「今週末どこに行こう」というイベントの情報と、「行った先でおむつを替えられるか、授乳できるか、お湯はあるか」という情報は、施設・区役所・主催者のページにばらばらに載っています。小さい子を連れていると、その両方を出かける前に調べるのはたいへんです。KidsTripは、この2つを1か所で探せるようにするためにつくりました。イベントのページには近くの授乳室・おむつ替え・子連れで入りやすいごはんを、施設のページには近くで開かれるイベントを、あわせて出しています。</p>
<h2>載せているもの</h2>
<ul>
<li>週末・祝日の親子向けイベント（クリスマス・年末年始・春休みなど、平日に多い時期は平日も）。今日から2か月先までを一覧に出し、3月末までに日にちが決まっているものも先に載せています。</li>
<li>授乳室・おむつ替え・調乳のお湯・電子レンジがある施設とお店（モール・駅・公共施設・ホテルなど700か所以上）。何階のどこにあるか、パパも入れるかも、公式に書いてあるものを載せています。</li>
<li>無料の遊び場（地区センターのプレイルーム・地域子育て支援拠点・こどもログハウス・プレイパークなど）と、区ごとの施設・公園。</li>
<li>子連れで入りやすいお店（キッズメニュー・離乳食の持ち込み・ベビーチェアなど）、ベビー服・子ども服のお店、子連れで泊まれるホテル（ベビーベッド・添い寝など）。</li>
</ul>
<p>毎週金曜には、その週末のおでかけ5選を<a href="https://www.youtube.com/@kidstrip_yokohama" target="_blank" rel="noopener" data-act="sns" data-lab="youtube">YouTube</a>と<a href="https://www.instagram.com/kidstrip_yokohama/" target="_blank" rel="noopener" data-act="sns" data-lab="instagram">Instagram</a>の短い動画と、<a href="/line/" data-act="line" data-lab="このサイトについて">LINE</a>でも紹介しています。</p>
<h2>情報の集め方</h2>
<ul>
<li>出典にするのは、①施設・お店・主催者の公式、②横浜市・区・神奈川県などの行政、③新聞・地域ニュース、④実際に行った人から直接聞いた情報（「利用者の情報」と書きます）です。</li>
<li>まとめサイトやブログ、SNSは見つけるきっかけにだけ使い、必ず会場や主催者の公式ページまでたどって、日にち・時間・料金・予約・雨の日の扱いを確かめてから載せます。確かめられないものは載せず、公式の発表を待ちます。</li>
<li>料金・時間・予約が分からないときは、推測で書かずに「公式ページに記載なし」とします。情報が食い違うときは「情報が分かれています」と書きます。</li>
<li>グルメサイトなどの機械的な収集はしていません。</li>
</ul>
<h2>確かめ直しと更新の頻度</h2>
<ul>
<li>毎朝、一覧の期間をずらし、終わったイベントを外し、新しいイベントを足しています。</li>
<li>今日と次の週末に開かれるイベントは、毎日公式ページを開き直して、中止・時間や料金の変更・整理券・雨の日の扱いが変わっていないかを確かめます。金曜の朝には、その週末のイベントをまとめて確かめ直します。</li>
<li>2週間以上確かめていないイベント・施設は、優先して公式ページで見直しています。</li>
<li>各イベント・施設には「✓ ○月○日に公式で確認」と、最後に確かめた日を出しています。日がたっているものは「少し前の情報です」と表示が変わります。</li>
</ul>
<h2>間違いの訂正</h2>
<ul>
<li>間違いに気づいたら、<a href="/contact/">お問い合わせ</a>から教えてください。いただいた内容は、施設・主催者の公式ページで確かめてから直します。</li>
<li>中止が分かったイベントは、すぐに外さず「⛔ 中止」と赤で表示し、出かける前に気づけるようにしています。</li>
<li>主催者・施設の方から、掲載内容を直したい・掲載をやめたいというご連絡をいただいたときは、確かめたうえで対応します。</li>
</ul>
<h2>広告・協賛について</h2>
<p>このサイトでは、今後、広告や企業の協賛の枠を設けることがあります。そのときは、本文と分けて「広告」「PR」と分かるように表示します。イベントや施設を載せるかどうか、どう書くかは、広告や協賛の有無で変えません。広告・協賛の枠については<a href="/ad/">広告・協賛の掲載のご案内</a>をご覧ください。</p>
<h2>内容について</h2>
<p>各ページの文章は、元のページをもとにこのサイトが短くまとめたものです。必ず元のページへのリンクを付けています。内容は予告なく変わったり、中止になったりすることがあります。出かける前に、必ず公式ページで最新の情報を確かめてください。免責については<a href="/privacy/">プライバシーポリシー</a>の「5. 免責」をご覧ください。</p>
<h2>運営者</h2>
<p>KidsTrip は個人で運営しています（会社や団体ではありません）。ご連絡はお問い合わせフォームか、メール（<a href="mailto:info@kidstrip.jp">info@kidstrip.jp</a>）でお願いします。</p>
<h2>文章と画像の扱い</h2>
<p>他のサイトの文章を長く写したり、写真を転載したりはしていません。このサイトの文章・イラストを使いたいときは、お問い合わせからご連絡ください。</p>
<h2>投稿の扱い</h2>
<p>いまは、このサイトで投稿を受け付けていません。設備の情報の追加・訂正は、お問い合わせフォームからお送りください。いただいた情報は、確かめたうえで「利用者の情報（○年○月）」として載せることがあります。送ってくださった方の名前などは載せません。事実と違うもの、ほかの人の権利を傷つけるもの、宣伝だけのものは載せません。</p>
<h2>使われ方の記録</h2>
<p>サイトをよくするため、表示されたページ、検索した言葉、押されたボタン・リンク、端末とブラウザの種類（スマホ・PCなど。機械による自動アクセスを分けるため）、どのサイトから来たか、日本からのアクセスかどうか（時間帯の設定から判定）を記録しています。名前・メールアドレス・正確な位置などの個人情報は記録しません。Cookieは使わず、同じ人の訪問をまとめて数えるために、ランダムな番号だけをブラウザに保存しています。「近くで探す」の現在地は、画面の中で距離を計算するためだけに使い、記録するのは「横浜市のあたり」などの大まかな区分だけです。広告とCookieの扱いを含め、くわしくは<a href="/privacy/">プライバシーポリシー</a>をご覧ください。</p>
<h2>お問い合わせ・掲載のご相談</h2>
<p>イベント情報の追加・訂正、掲載や協賛のご相談、サイトへのご質問は、お問い合わせフォーム（Googleフォーム。ログインは不要です）か、メール（<a href="mailto:info@kidstrip.jp">info@kidstrip.jp</a>）でどうぞ。</p>
<div class="btns"><a class="btn main" href="FORM_URL" target="_blank" rel="noopener">お問い合わせフォーム</a><a class="btn" href="/">イベント一覧へ</a><a class="btn" href="/en/">English</a></div>
</article>"""


PRIVACY_BODY = """<p class="crumb"><a href="/">トップ</a> ＞ プライバシーポリシー</p>
<article class="card">
<h1>プライバシーポリシー</h1>
<p>KidsTrip（キッズトリップ、以下「このサイト」）は、利用する方の情報を次のとおり扱います。</p>
<h2>1. 集める情報と使い道</h2>
<p>サイトをよくするために、次の情報を記録しています。名前・メールアドレス・電話番号・正確な位置など、個人を特定できる情報は記録しません。</p>
<ul>
<li>表示されたページ、検索した言葉、使った絞り込み、押されたボタン・リンク</li>
<li>端末の種類（スマホ・PCなど）と、ブラウザの種類（ユーザーエージェント。機械による自動アクセスと人のアクセスを分けるため）</li>
<li>どのサイトから来たか（参照元のドメイン）</li>
<li>端末の言語と時間帯の設定（日本からのアクセスかどうかのめやす）</li>
<li>「近くで探す」「出発駅」で選んだ駅、または「横浜市のあたり」などの大まかな区分（現在地の座標は送りません）</li>
</ul>
<p>記録は運営者のGoogleスプレッドシートにため、どのページや機能がよく使われているかを調べて、掲載内容や使いやすさを直すためだけに使います。法令にもとづく場合を除き、第三者に渡しません。</p>
<h2>2. ブラウザに保存する情報</h2>
<p>このサイトは、次の情報を利用する方のブラウザの中（ローカルストレージ）に保存します。運営者のサーバーには送られません（1の記録で使う番号を除く）。ブラウザの設定から、いつでも消せます。</p>
<ul>
<li>同じ人の訪問をまとめて数えるための、ランダムな番号</li>
<li>お気に入り（☆）に入れたイベント</li>
<li>前回の検索・絞り込みの条件（60日で消えます）</li>
</ul>
<h2>3. 広告について</h2>
<p>このサイトでは、第三者配信の広告サービス（Google アドセンスなど）を利用することがあります。広告配信事業者は、利用する方の興味に合わせた広告を表示するため、Cookie（クッキー）を使うことがあります。Cookieを使うことで、このサイトや他のサイトへの過去のアクセス情報にもとづいた広告が表示されます。Cookieには、名前・住所・メールアドレス・電話番号は含まれません。</p>
<ul>
<li>Google がCookieを使って広告を配信するしくみ：<a href="https://policies.google.com/technologies/ads?hl=ja" target="_blank" rel="noopener">広告 – ポリシーと規約 – Google</a></li>
<li>パーソナライズ広告は、<a href="https://adssettings.google.com/" target="_blank" rel="noopener">Google の広告設定</a>で無効にできます。また、<a href="https://www.aboutads.info/" target="_blank" rel="noopener">www.aboutads.info</a> で、第三者配信事業者のCookieを無効にできます。</li>
</ul>
<p>また、楽天アフィリエイト（楽天グループ株式会社のアフィリエイトプログラム）を利用しています。「子連れで泊まるホテル」の一覧と各ホテルのページの「楽天トラベル（PR）」のリンクから予約があると、このサイトに紹介料が支払われます。予約する方の料金は変わりません。広告のリンクには「PR」と書いています。リンク先では楽天がCookieを使うことがあります。</p>
<p>Booking.com のアフィリエイト（CJ Affiliate〈Commission Junction LLC〉が運営するアフィリエイトプログラム）を利用することがあります。「Booking.com（PR）」のリンクを押して予約があると、このサイトに紹介料が支払われます。予約する方の料金は変わりません。このリンクを押すと、どのサイトから来た予約かを数えるために、CJ・Booking.com がCookieなどでブラウザの情報（リンクを押した日時・IPアドレス・ブラウザの種類など）を記録します。このサイトがCJに名前・連絡先などを渡すことはありません。CJでの情報の扱いと、記録を止める方法は、<a href="https://www.cj.com/legal/privacy" target="_blank" rel="noopener">CJのプライバシーポリシー</a>と<a href="https://www.cj.com/dsr" target="_blank" rel="noopener">Your Privacy Choices</a>をご覧ください。ブラウザの設定でCookieを削除・拒否することもできます。</p>
<h2>4. 外部のサービスとリンク</h2>
<p>お問い合わせにはGoogleフォームを、地図・経路にはGoogleマップへのリンクを使っています。これらのサービスでの情報の扱いは、各サービスの方針に従います。このサイトから移動した先のサイトの内容や情報の扱いについて、このサイトは責任を負いません。</p>
<h2>5. 免責</h2>
<p>このサイトの情報は、施設・主催者の公式情報などをもとに、できるだけ正確になるよう確かめて載せていますが、正確さ・新しさを保証するものではありません。出かける前に、必ず公式ページで最新の情報を確かめてください。このサイトの情報を使って生じた損害について、運営者は責任を負いかねます。</p>
<h2>6. 著作権</h2>
<p>このサイトの文章・イラストの著作権は運営者にあります。引用の範囲をこえて使いたいときは、お問い合わせからご連絡ください。</p>
<h2>7. このポリシーの変更</h2>
<p>このポリシーは、必要に応じて予告なく変えることがあります。変えたときは、このページでお知らせします。</p>
<h2>8. お問い合わせ</h2>
<p>このポリシーについてのお問い合わせは、お問い合わせフォームか、メール（<a href="mailto:info@kidstrip.jp">info@kidstrip.jp</a>）でどうぞ。</p>
<p class="small">制定日：2026年11月16日</p>
<div class="btns"><a class="btn main" href="FORM_URL" target="_blank" rel="noopener">お問い合わせフォーム</a><a class="btn" href="/about/">このサイトについて</a><a class="btn" href="/">イベント一覧へ</a></div>
</article>"""


def privacy_page(track_url, form_url):
    path = "privacy/"
    ld = {"@context": "https://schema.org", "@type": "WebPage", "name": "プライバシーポリシー｜KidsTrip", "url": SITE + path, "inLanguage": "ja",
          "publisher": {"@type": "Organization", "name": "KidsTrip", "url": SITE, "logo": SITE + "img/logo.webp"}}
    return path, page("プライバシーポリシー｜KidsTrip（キッズトリップ）", "KidsTrip（キッズトリップ）のプライバシーポリシー。集める情報と使い道、ブラウザに保存する情報、広告（Cookie）、外部サービス、免責について。",
                      path, PRIVACY_BODY.replace("FORM_URL", E(form_url)), [ld], track_url=track_url, tpage=path)


def about_page(track_url, form_url):
    path = "about/"
    ld = {"@context": "https://schema.org", "@type": "AboutPage", "name": "KidsTrip について", "url": SITE + path, "inLanguage": "ja",
          "publisher": {"@type": "Organization", "name": "KidsTrip", "url": SITE, "logo": SITE + "img/logo.webp"}}
    return path, page("このサイトについて｜KidsTrip（キッズトリップ）", "KidsTrip（キッズトリップ）の運営方針。情報の集め方と出典、内容の扱い、使われ方の記録、お問い合わせの窓口について。",
                      path, ABOUT_BODY.replace("FORM_URL", E(form_url)), [ld], track_url=track_url, tpage=path)

# ---- 学童・放課後（tools/gakudo.json から gakudo/ と gakudo/区/ のページを作る）----
GAKUDO_JSON = os.path.join(ROOT, "tools", "gakudo.json")
WARD_SLUG = {"鶴見区":"tsurumi","神奈川区":"kanagawa","西区":"nishi","中区":"naka","南区":"minami","港南区":"konan","保土ケ谷区":"hodogaya","旭区":"asahi","磯子区":"isogo","金沢区":"kanazawa","港北区":"kohoku","緑区":"midori","青葉区":"aoba","都筑区":"tsuzuki","戸塚区":"totsuka","栄区":"sakae","泉区":"izumi","瀬谷区":"seya"}
GTYPE = {"kids": "放課後キッズクラブ（小学校の中）", "club": "放課後児童クラブ（学童保育・学校の外）", "hamakko": "はまっ子ふれあいスクール（特別支援学校）"}
GAKUDO_SRC = "https://www.city.yokohama.lg.jp/kosodate-kyoiku/hokago/hokagokids/houkago-kids.html"
GAKUDO_FEES = f"""<h2>キッズクラブと学童のちがい</h2>
<table class="bm gkcmp"><thead><tr><th></th><th>放課後キッズクラブ</th><th>放課後児童クラブ（学童保育）</th></tr></thead><tbody>
<tr><th scope="row">場所</th><td>通っている小学校の中（市立小学校すべてにある）</td><td>学校の外（一軒家・マンションの一室など）</td></tr>
<tr><th scope="row">使える子</th><td>その小学校に通う1〜6年生ならだれでも（16時までの「わくわく」）。17時・19時までの「すくすく」は、仕事などで放課後に家に大人がいない家庭の子だけ</td><td>仕事などで放課後に家に大人がいない家庭の子だけ</td></tr>
<tr><th scope="row">学区</th><td>その小学校の子だけ（学区に住んで私立に通う子も）</td><td>決まりなし（どの学校からでも通える）</td></tr>
<tr><th scope="row">時間</th><td>市内どこでも同じ。平日は放課後〜19時まで</td><td>クラブごとに違う。20時・21時まで開いているところも</td></tr>
<tr><th scope="row">料金</th><td>市内どこでも同じ。無料・月2,000円・月5,000円の3つ</td><td>クラブごとに違う（キッズより高めのことが多い）</td></tr>
<tr><th scope="row">運営</th><td>市が選んだ法人（会社・NPOなど）</td><td>保護者会（運営委員会）・NPO・会社など。保護者がお手伝いするクラブもある</td></tr>
<tr><th scope="row">雰囲気</th><td>学校の中なので移動がなく安心。大勢で遊ぶ</td><td>少人数で家庭的なところが多い。送迎・お弁当があるクラブも</td></tr>
<tr><th scope="row">申し込み</th><td colspan="2">どちらも区役所ではなく、各クラブへ直接</td></tr>
</tbody></table>
<p class="small">ざっくり言うと、キッズクラブは「学校の中の、みんなが使える放課後の場所」、学童は「学校の外の、働く家庭のための第二の家」です。出典：<a href="https://www.city.yokohama.lg.jp/kosodate-kyoiku/hokago/hokagokenzen/houkago.html" target="_blank" rel="noopener">横浜市「初めての人へ（放課後の居場所の概要）」</a>・<a href="https://www.city.yokohama.lg.jp/kosodate-kyoiku/hokago/hokagokids/houkago-kids.html" target="_blank" rel="noopener">横浜市「放課後キッズクラブ」</a></p>
<h2>放課後キッズクラブの区分と料金（市内共通）</h2>
<table class="bm"><thead><tr><th>区分</th><th>使える人</th><th>時間</th><th>料金（月）</th></tr></thead><tbody>
<tr><th scope="row">わくわく（区分1）</th><td>その小学校に通う1〜6年生ならだれでも</td><td>平日 放課後〜16時（土曜なし・学校が休みの日は2時間ほど）</td><td>無料</td></tr>
<tr><th scope="row">すくすく ゆうやけ（区分2A）</th><td>仕事などで放課後に家に大人がいない家庭の子</td><td>平日 放課後〜17時／土曜 8時30分〜17時／休みの日 8時〜17時</td><td>2,000円（7・8月は2,500円）</td></tr>
<tr><th scope="row">すくすく ほしぞら（区分2B）</th><td>同上</td><td>平日 放課後〜19時／土曜 8時30分〜19時／休みの日 8時〜19時</td><td>5,000円（7・8月は5,500円）</td></tr>
</tbody></table>
<p class="small">ほかに、おやつ代（実費ほど）と保険料（年800円以下）がかかります。就学援助・市民税所得割の非課税・生活保護の世帯は、ゆうやけが無料、ほしぞらが2,500円（7・8月は3,000円）になります。わくわくの子が用事でたまに遅くなる日は、すくすくに空きがあれば「スポット利用」（1回800円＋おやつ代、19時まで）ができます。日曜・祝日・年末年始（12/29〜1/3）は休みです。すくすくに申し込むときは就労証明書などが要ります。申し込みは区役所ではなく、各クラブへ直接。出典：<a href="{GAKUDO_SRC}" target="_blank" rel="noopener">横浜市「放課後キッズクラブ」</a></p>
<h2>放課後児童クラブ（学童保育）とは</h2>
<p>一軒家やマンションの一室など学校の外にあり、保護者会・NPO・会社などが運営しています。仕事などで放課後に家に大人がいない家庭の小学生が対象で、学区の決まりはありません。時間・料金・送迎・お弁当などはクラブごとに違うので、各クラブに問い合わせてください（多くのクラブは平日の午後に電話がつながります）。</p>"""


def gakudo_card(r):
    from urllib.parse import quote
    where = r["addr"] or (r["schools"] + ("" if r["schools"].endswith(("学園", "学校")) else "小学校") + "の中" if r["schools"] else "")
    mq = quote(f'横浜市{r["ward"]}{r["addr"]}' if r["addr"] else f'横浜市{r["ward"]} {r["name"].split("放課後")[0]}')
    tel = r["tel"]
    bits = [f'<li><h3>{E(r["name"])}</h3><div class="small">{E(GTYPE[r["type"]])}</div>']
    if where: bits.append(f'<div>📍 {E(where)}　<a href="https://www.google.com/maps/search/?api=1&amp;query={mq}" target="_blank" rel="noopener">地図</a></div>')
    if tel: bits.append(f'<div>☎ <a href="tel:{E(tel)}">{E(tel)}</a></div>')
    if r["hours"]: bits.append(f'<div>🕘 {E(r["hours"])}</div>')
    if r["schools"] and r["type"] == "club": bits.append(f'<div>🏫 主な小学校：{E(r["schools"])}</div>')
    if r["operator"]: bits.append(f'<div>運営：{E(r["operator"])}</div>')
    if r.get("note"): bits.append(f'<div>📝 {E(r["note"])}</div>')
    bits.append(f'<div class="small">出典：<a href="{E(r["src"])}" target="_blank" rel="noopener">横浜市{E(r["ward"])}の案内</a>（{E(r["asof"])}）</div></li>')
    return "".join(bits)


def gakudo_pages(track_url):
    if not os.path.exists(GAKUDO_JSON):
        return []
    rows = json.load(open(GAKUDO_JSON, encoding="utf-8"))
    out = []
    wards = [w for w in WARD_SLUG if any(r["ward"] == w for r in rows)]
    def cnt(xs, t): return sum(1 for r in xs if r["type"] == t)
    links = "".join(f'<li><a href="/gakudo/{WARD_SLUG[w]}/">{w}</a>（キッズ{cnt(xs,"kids")}・学童{cnt(xs,"club")}）</li>' for w in wards for xs in [[r for r in rows if r["ward"] == w]])
    asof = rows[0]["asof"] if rows else ""
    body = f"""<article class="ev"><p class="crumb"><a href="/">トップ</a> ＞ 学童・放課後キッズクラブ</p>
<h1>横浜市の学童・放課後キッズクラブ一覧</h1>
<p>横浜市18区の放課後キッズクラブ（{cnt(rows,"kids")}か所）と放課後児童クラブ（学童保育・{cnt(rows,"club")}か所）を、各区役所の案内ページからまとめました。区を選ぶと、住所・電話・主な小学校が見られます。トップの「🎒 学童・放課後」では、小学校名で探したり、いくつかの質問に答えてどの区分が合いそうかの目安を見たりできます。</p>
<div class="btns"><a class="btn main" href="/#gakudo">小学校名で探す・区分の目安を見る</a></div>
<h2>区ごとの一覧</h2><ul>{links}</ul>
{GAKUDO_FEES}
<p class="small">情報の時点：{E(asof)}。空き状況・料金・時間は変わることがあるので、必ず各クラブ・区役所に確かめてください。</p></article>"""
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": "横浜市の学童・放課後キッズクラブ一覧", "url": SITE + "gakudo/", "inLanguage": "ja"}
    gitems = {"@context": "https://schema.org", "@type": "ItemList", "name": "横浜市の区ごとの学童・放課後キッズクラブ一覧", "numberOfItems": len(wards),
              "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}gakudo/{WARD_SLUG[w]}/", "name": f"{w}の学童・放課後キッズクラブ一覧"} for i, w in enumerate(wards)]}
    out.append(("gakudo/", page(f"横浜市の学童・放課後キッズクラブ一覧（全{len(rows)}か所・区ごと）｜KidsTrip", f"横浜市18区の放課後キッズクラブ{cnt(rows,'kids')}か所と学童（放課後児童クラブ）{cnt(rows,'club')}か所の住所・電話・主な小学校。わくわく・ゆうやけ・ほしぞらの区分と料金も。", "gakudo/", body, [ld, crumbs([("トップ", "/"), ("学童・放課後キッズクラブ", "")])[1], gitems], track_url=track_url, tpage="gakudo/")))
    for w in wards:
        xs = [r for r in rows if r["ward"] == w]
        sec = "".join(f'<h2>{E(GTYPE[t])}（{n}）</h2><ul class="gk">' + "".join(gakudo_card(r) for r in xs if r["type"] == t) + "</ul>"
                      for t in ("kids", "club", "hamakko") for n in [cnt(xs, t)] if n)
        miss = ""
        body = f"""<article class="ev"><p class="crumb"><a href="/">トップ</a> ＞ <a href="/gakudo/">学童・放課後キッズクラブ</a> ＞ {w}</p>
<h1>{w}の学童・放課後キッズクラブ一覧</h1>
<p>{w}の放課後キッズクラブ{cnt(xs,"kids")}か所と放課後児童クラブ（学童保育）{cnt(xs,"club")}か所です。キッズクラブはその小学校に通う子（学区に住んで私立に通う子も）が使えます。学童は学区の決まりがなく、「主な小学校」はそのクラブに通っている子の多い学校です。</p>
<div class="btns"><a class="btn main" href="/#gakudo">区分の目安を見る</a><a class="btn" href="/gakudo/">ほかの区</a></div>
{sec}{miss}{GAKUDO_FEES}
<p class="small">情報の時点：{E(asof)}（{w}の案内ページから）。空き状況・料金・時間は変わることがあるので、必ず各クラブに確かめてください。</p></article>"""
        ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{w}の学童・放課後キッズクラブ一覧", "url": f"{SITE}gakudo/{WARD_SLUG[w]}/", "inLanguage": "ja"}
        out.append((f"gakudo/{WARD_SLUG[w]}/", page(f"{w}の学童・放課後キッズクラブ一覧（{len(xs)}か所）｜KidsTrip", f"{w}の放課後キッズクラブ{cnt(xs,'kids')}か所と学童（放課後児童クラブ）{cnt(xs,'club')}か所の住所・電話・主な小学校・開所時間。区分（わくわく・ゆうやけ・ほしぞら）と料金も。", f"gakudo/{WARD_SLUG[w]}/", body, [ld, crumbs([("トップ", "/"), ("学童・放課後キッズクラブ", "/gakudo/"), (w, "")])[1], {"@context": "https://schema.org", "@type": "ItemList", "name": f"{w}の放課後キッズクラブ・学童", "numberOfItems": len(xs), "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": {"@type": "ChildCare", "name": r["name"], **({"telephone": r["tel"]} if r.get("tel") else {}), "address": {"@type": "PostalAddress", **({"streetAddress": r["addr"]} if r.get("addr") else {}), "addressLocality": "横浜市" + w, "addressRegion": "神奈川県", "addressCountry": "JP"}}} for i, r in enumerate(xs)]}], track_url=track_url, tpage=f"gakudo/{WARD_SLUG[w]}/")))
    return out


def play_kind(x):
    t = x["t"]
    if "地区センター" in t: return "地区センターのプレイルーム"
    if "子育て支援拠点" in t or "つどいの広場" in t or "親子の広場" in t: return "子育て支援拠点・親子の広場"
    if "ログハウス" in t: return "こどもログハウス"
    if "プレイパーク" in t or "公園" in t or str(x.get("place", "")).startswith("屋外"): return "公園・屋外の遊び場"
    return "施設・モール・博物館など"


FAC_JSON = os.path.join(ROOT, "tools", "facilities.json")
FAC_TYPE = {"hiroba": "子育てひろば（保育園・こども園の園庭開放・育児講座）", "park": "公園", "library": "図書館", "community": "コミュニティハウス", "sports": "スポーツセンター", "pool": "屋内プール", "outdoor": "野外活動センター", "careplaza": "地域ケアプラザ", "pool_summer": "屋外プール（夏だけ）", "chokubai": "農産物直売所（JA横浜）"}
FAC_ORDER = ["hiroba", "park", "library", "community", "sports", "pool", "outdoor", "careplaza", "pool_summer", "chokubai"]


def fac_rows():
    return json.load(open(FAC_JSON, encoding="utf-8")) if os.path.exists(FAC_JSON) else []


def fac_li(r, ev=None):
    from urllib.parse import quote
    mq = quote(f'横浜市{r["ward"]}{r["addr"]}' if r.get("addr") else f'横浜市{r["ward"]} {r["name"]}')
    bits = [f'<li><b>{E(r["name"])}</b>']
    if ev: bits.append(f'（<a href="/event/{ev["id"]}/">くわしいページ</a>）')
    if r["type"] == "park" and (r.get("kind") or r.get("area")): bits.append('<span class="small">（' + "・".join(x for x in [E(r.get("kind") or ""), f'{r["area"]:,}㎡' if r.get("area") else ""] if x) + '）</span>')
    sub = []
    if r.get("addr"): sub.append(f'📍 {E(r["addr"])} <a href="https://www.google.com/maps/search/?api=1&amp;query={mq}" target="_blank" rel="noopener">地図</a>')
    if r.get("tel"): sub.append(f'☎ <a href="tel:{E(r["tel"])}">{E(r["tel"])}</a>')
    if r.get("hours"): sub.append(f'🕘 {E(r["hours"])}')
    if r.get("closed"): sub.append(f'休み：{E(r["closed"])}')
    if r.get("kids"): sub.append(f'👶 {E(r["kids"])}')
    if r.get("note"): sub.append(f'📝 {E(r["note"])}')
    if sub: bits.append('<div class="small">' + "　".join(sub) + "</div>")
    bits.append("</li>")
    return "".join(bits)


def fac_sections(w, ong):
    """区のページに足す、市の施設の一覧（公園・図書館・コミュニティハウスなど）。tools/facilities.json から"""
    rows = [r for r in fac_rows() if r["ward"] == w]
    if not rows: return "", 0
    out, n = [], 0
    for t in FAC_ORDER:
        xs = [r for r in rows if r["type"] == t]
        if not xs: continue
        n += len(xs)
        lis = "".join(fac_li(r, next((e for e in ong if r["name"] in e["t"]), None)) for r in xs)
        note = {"park": "市の公園一覧表（令和8年3月31日現在）の大きな公園と、区役所の公園紹介ページに載っている公園。トイレ・遊具は区のページに書いてあるものだけ載せています（書いていない公園は空欄）。",
                "hiroba": "保育園・認定こども園が、園に通っていない就学前の子と保護者に向けて、園庭・園舎の開放、育児相談、育児講座、園児との交流保育をしています（横浜市の「子育てひろば」）。日時は園ごとに違うので、園か区のこども家庭支援課に確かめてください。",
                "careplaza": "高齢の方の相談が中心の施設ですが、子育てサロンや親子の集まりを開いている館もあります。各館に確かめてください。",
                "community": "小・中学校の中などにある、図書コーナーや研修室のある施設。だれでも無料で使えます（開館日は館ごと）。",
                "chokubai": "JA横浜の農産物直売所「ハマッ子」と店舗「メルカート」。おでかけの帰りに地元の野菜を買えます。授乳室・おむつ替えは各店に確かめてください（JA横浜公式の直売所一覧から）。"}.get(t, "")
        out.append(f'<h2>{FAC_TYPE[t]}（{len(xs)}）</h2>' + (f'<p class="small">{note}</p>' if note else "") + f'<ul class="gk fac">{lis}</ul>')
    src = '<p class="small">出典：横浜市の公園一覧表・図書館一覧・地域ケアプラザ紹介・子育てひろばの実施施設一覧、各区役所の公園紹介・コミュニティハウスの案内、はまスポ（横浜市スポーツ施設案内）、横浜市の屋内プールの案内。2026年11月時点。住所・電話・時間が空いているものは、各施設のページで確かめてください。</p>'
    return "".join(out) + src, n


def area_pages(d, track_url, spots=None, spot_ids=None):
    """区ごとの「子連れで行ける施設・遊び場」ページ（/area/区/）と、その入口（/area/）。通年の施設は /event/ のURLのまま、ここからつなぐ。"""
    out = []
    evs = d["events"]
    def wards_of(e): return str(e.get("ward") or "").split("・")
    ong = [e for e in evs if e.get("kind") == "ongoing" and not e["t"].startswith("各区")]
    lim = [e for e in evs if e.get("kind") == "limited" and e.get("days")]
    def li(e, extra=""):
        price = {"free": "無料", "admission": "入園料のみ", "paid": "有料"}.get(e.get("price"), "料金は要確認")
        return f'<li><a href="/event/{e["id"]}/">{E(e["t"])}</a>（{E(price)}{("・" + E(extra)) if extra else ""}）<div class="small">{E(e.get("sum", "")[:70])}</div></li>'
    rows = []
    fac_n = {}
    for w, slug in WARD_SLUG.items():
        xs = [e for e in ong if w in wards_of(e)]
        ys = sorted([e for e in lim if w in wards_of(e)], key=lambda e: (iso(e["days"][0]), e.get("start") or 0))
        if not xs and not ys: continue
        rows.append((w, slug, len(xs), len(ys), len([e for e in xs if e.get("price") == "free"]), {k: sum(1 for e in xs if e.get("price") == "free" and play_kind(e) == k) for k in ["地区センターのプレイルーム", "子育て支援拠点・親子の広場", "こどもログハウス", "公園・屋外の遊び場", "施設・モール・博物館など"]},
                     ys[0] if ys else None))
        kinds = ["地区センターのプレイルーム", "子育て支援拠点・親子の広場", "こどもログハウス", "公園・屋外の遊び場", "施設・モール・博物館など"]
        free = [e for e in xs if e.get("price") == "free"]
        paid = [e for e in xs if e.get("price") != "free"]
        sec = "".join(f'<h2>{k}（{len(g)}）</h2><ul class="links">' + "".join(li(e, str(e.get("place", "")).split("（")[0]) for e in sorted(g, key=lambda e: e["t"])) + "</ul>"
                      for k in kinds for g in [[e for e in free if play_kind(e) == k]] if g)
        if paid:
            sec += f'<h2>有料・入園料のいる施設（料金要確認のものも）（{len(paid)}）</h2><ul class="links">' + "".join(li(e, str(e.get("place", "")).split("（")[0]) for e in sorted(paid, key=lambda e: e["t"])) + "</ul>"
        # この区の授乳室・おむつ替えのある施設（住所の区が分かるものだけ。法事は除く）。区のページから /spot/ へつなぐため（点検の指摘、2026年12月23日）
        bws = []
        for nm_, (b_, a_) in (spots or {}).items():
            if a_ == "hoji" or nm_ not in (spot_ids or {}): continue
            if ((((d.get("extra") or {}).get("sp") or {}).get(nm_) or {}).get("addr") or {}).get("ward") == w: bws.append(b_)
        if bws:
            _ac = {}
            for nm_, (b_, a_) in (spots or {}).items():
                if a_ in SPOT_AREA_PAGES and ((((d.get("extra") or {}).get("sp") or {}).get(nm_) or {}).get("addr") or {}).get("ward") == w: _ac[a_] = _ac.get(a_, 0) + 1
            _aks = [k for k, c in sorted(_ac.items(), key=lambda x: (x[0] == "other", -x[1])) if c >= 2]
            if _aks:
                sec += f'<h2>{w}のあたりの授乳室・おむつ替え（エリアごと）</h2><p>何階のどこにあるか・パパも使えるか・電子レンジがある所は、エリアのページで：{spot_area_links(_aks)}</p>'
            bws.sort(key=lambda b_: (0 if b_.get("f") is True else 1 if b_.get("d") is True else 2, b_["n"]))
            sec += (f'<details class="fold"><summary><h2 class="fsum">{w}の授乳室・おむつ替えのある施設（{len(bws)}か所）</h2></summary>'
                    f'<p class="small">住所が{w}と確かめられた施設・お店だけです（授乳室のある所を先に）。エリアごとの一覧は<a href="/spot/">授乳室・おむつ替えのある施設（エリア別）</a>で。</p>' + matrix(bws, spot_ids) + "</details>")
        fsec, fn = fac_sections(w, xs)
        sec += fsec
        fac_n[w] = fn
        if ys:
            sec += f'<h2>{w}でこれから開かれる親子イベント（{len(ys)}）</h2><ul class="links">' + "".join(
                f'<li><a href="/event/{e["id"]}/">{E(e["t"])}</a>（{E(when_text(e)[:30])}）</li>' for e in ys[:20]) + "</ul>"
            if len(ys) > 20: sec += f'<p class="small">ほか{len(ys) - 20}件は<a href="/">トップの一覧</a>で日にち・区を選ぶと見られます。</p>'
        other = "".join(f'<a href="/area/{s2}/">{w2}</a> ' for w2, s2 in WARD_SLUG.items() if w2 != w)
        path = f"area/{slug}/"
        ch, cld = crumbs([("トップ", "/"), ("区ごとの施設・遊び場", "/area/"), (w, "")])
        body = f"""{ch}
<article class="card"><h1>{w}の子連れで行ける施設・遊び場</h1>
<p>{w}で、0歳から小学生の子どもと行ける施設・遊び場を{len(xs)}か所まとめました。無料のものは{len(free)}か所です。{f"そのほか、市の公園・図書館・コミュニティハウス・スポーツセンター・地域ケアプラザなど{fn}か所も下に並べています（タブ「🏛 施設をさがす」でも探せます）。" if fn else ""}雨の日は屋内のプレイルームや子育て支援拠点、晴れた日は公園やこどもログハウスへ。開館日・時間は施設ごとに違うので、名前を押して確かめてください。</p>
<div class="btns"><a class="btn main" href="/#play">無料の遊び場を区で絞り込む</a><a class="btn" href="/#shisetsu">施設を名前で探す</a>{f'<a class="btn" href="/gakudo/{slug}/">{w}の学童・キッズクラブ</a>' if os.path.exists(GAKUDO_JSON) else ''}</div>
{sec}
<h2>ほかの区</h2><p class="small">{other}</p></article>"""
        items = [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}event/{e['id']}/", "name": e["t"]} for i, e in enumerate(sorted(free, key=lambda e: (kinds.index(play_kind(e)), e["t"])) + sorted(paid, key=lambda e: e["t"]) + ys[:20])]
        ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{w}の子連れで行ける施設・遊び場", "url": SITE + path, "inLanguage": "ja"}, cld,
              {"@context": "https://schema.org", "@type": "ItemList", "name": f"{w}の子連れで行ける施設・遊び場", "numberOfItems": len(items), "itemListElement": items}]
        out.append((path, page(f"{w}の子連れで行ける施設・遊び場・キッズスペース・公園（{len(xs) + fn}か所）｜KidsTrip",
                               f"{w}で0歳〜小学生と行ける施設・遊び場・キッズスペース{len(xs)}か所（地区センターのプレイルーム・子育て支援拠点・こどもログハウス・室内遊び場・公園など）と、これから開かれる親子イベント。",
                               path, body, ld, track_url=track_url, tpage=path)))
    ch, cld = crumbs([("トップ", "/"), ("区ごとの施設・遊び場", "")])
    tn = sum(r[2] for r in rows); tf = sum(r[4] for r in rows); te = len(lim); tfac = sum(fac_n.get(r[0], 0) for r in rows)
    def wline(w, slug, n, m, nf, kc, ny):
        parts = "・".join(f"{k.replace('地区センターの', '').replace('・親子の広場', '').replace('・屋外の遊び場', '').replace('・モール・博物館など', '')}{c}" for k, c in kc.items() if c)
        nxt = f"いちばん近いイベントは{when_text(ny)[:20]}の「{ny['t'][:30] + ('…' if len(ny['t']) > 30 else '')}」。" if ny else "いまはこの区で日にちの決まったイベントを載せていません。"
        fnw = fac_n.get(w, 0)
        return (f'<li><a href="/area/{slug}/"><b>{w}</b></a>：施設・遊び場・公園{n + fnw}か所（遊び場・施設{n}か所（うち無料{nf}か所{("：" + parts) if parts else ""}）{f"＋市の公園・図書館など{fnw}か所" if fnw else ""}）、これからの親子イベント{m}件。{E(nxt)}</li>')
    body = f"""{ch}
<article class="card"><h1>横浜市の区ごとの子連れで行ける施設・遊び場</h1>
<p>横浜市18区の、子どもと行ける施設・遊び場（地区センターのプレイルーム・子育て支援拠点・こどもログハウス・公園・動物園など）を区ごとにまとめました。いま載せているのは施設・遊び場・公園{tn + tfac}か所（遊び場・施設{tn}か所（うち無料{tf}か所）と、市の公園・図書館・コミュニティハウスなど{tfac}か所。区のページの題名の数と同じ数え方です）と、これから開かれる親子イベント{te}件です。区を選ぶと、種類ごとの一覧と、その区でこれから開かれるイベントが見られます。</p>
<p>雨の日は屋内の地区センターのプレイルームや子育て支援拠点、晴れた日は公園やこどもログハウスが便利です。開館日・時間は施設ごとに違うので、各施設のページから公式ページで確かめてください。</p>
<h2>区ごとの件数と特徴</h2>
<ul class="links">{"".join(wline(*r) for r in rows)}</ul>
<h2>エリアごとの授乳室・おむつ替え</h2><p>おでかけ先の授乳室・おむつ替え・お湯・電子レンジは、エリアごとのページで探せます：{spot_area_links()}</p>
<p class="small">情報の時点：{TODAY.year}年{TODAY.month}月{TODAY.day}日（毎日更新）。件数はこのサイトに載せているものだけで、区内のすべての施設ではありません。</p></article>"""
    items = [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}area/{r[1]}/", "name": f"{r[0]}の子連れで行ける施設・遊び場"} for i, r in enumerate(rows)]
    out.append(("area/", page(f"横浜市の区ごとの子連れで行ける施設・遊び場・公園（{len(rows)}区・{tn + tfac}か所）｜KidsTrip", f"横浜市18区ごとに、子どもと行ける施設・遊び場・公園{tn + tfac}か所（遊び場・施設{tn}か所のうち無料{tf}か所）と、これから開かれる親子イベントをまとめました。", "area/", body,
                              [{"@context": "https://schema.org", "@type": "CollectionPage", "name": "横浜市の区ごとの子連れで行ける施設・遊び場", "url": SITE + "area/", "inLanguage": "ja"}, cld,
                               {"@context": "https://schema.org", "@type": "ItemList", "name": "横浜市の区ごとの子連れで行ける施設・遊び場", "numberOfItems": len(items), "itemListElement": items}], track_url=track_url, tpage="area/")))
    return out


# ---- 特集・まとめ記事（/matome/）：毎日 EVENTS から自動で作り直す。文は決まった形で、データにないことは書かない（2026年11月）
SPOT_AREA_PAGES = {}  # エリアのキー → 名前（spot/area/キー/ を作ったエリア）


EN_SPOT_AREAS = [("yokohama", "Yokohama Station"), ("mm", "Minato Mirai / Sakuragicho"), ("akarenga", "Red Brick Warehouse / Shinko"), ("yamashita", "Yamashita Park / Chinatown / Motomachi"),
                 ("kannai", "Kannai / Bashamichi"), ("honmoku", "Sankeien"), ("shinyokohama", "Shin-Yokohama"), ("zoorasia", "Zoorasia"), ("kanazawa", "Hakkeijima / Kanazawa"),
                 ("kodomonokuni", "Kodomo no Kuni"), ("lalaport", "LaLaport Yokohama"), ("centerkita", "Center-Kita"), ("tressa", "Tressa Yokohama")]


def spot_area_links(keys=None, sep="・"):
    """エリアごとの授乳室のページ（spot/area/キー/）へのリンク。区・/area/・/matome/・トップ・英語版から入口を増やすため（外部の点検、2026年12月27日）"""
    ks = [k for k in (keys if keys is not None else SPOT_AREA_PAGES) if k in SPOT_AREA_PAGES]
    return sep.join(f'<a href="/spot/area/{k}/">{E(SPOT_AREA_PAGES[k])}</a>' for k in ks)
MATOME_COUNT = {}  # path → 件数（トップの「📰 特集」に出す）
MATOME_LINKS = []  # (path, 題名)。matome_pages が埋め、index.html のページ一覧に使う

def _matome_order():
    """トップの「📰 特集」の並び。12/26〜1/11 は「お正月・休館日」を「今日」の次に出し、
    クリスマスの特集はトップから外す（年末年始は「今開いている所」が一番探されるため。利用者の希望、2026年12月30日）。"""
    links = list(MATOME_LINKS)
    md = (TODAY.month, TODAY.day)
    if md >= (12, 26) or md <= (1, 11):
        key = lambda c: c.split("/")[1] if "/" in c else c
        ny = [x for x in links if key(x[0]) == "newyear"]
        xm = [x for x in links if key(x[0]) == "christmas"]
        rest = [x for x in links if x not in ny and x not in xm]
        head = [x for x in rest if key(x[0]) == "today"]
        rest = [x for x in rest if x not in head]
        links = head + ny + rest  # クリスマスの特集は12/26からトップに出さない（ページは残す。利用者の希望、2026年12月30日）
    return links

PRICE_JA = {"free": "無料", "admission": "入園料・入館料のみ", "paid": "有料", "unknown": "料金は要確認"}


def _up_days(e):
    return [k for k in (e.get("days") or []) if iso(k) >= TODAY]


def _hm(m):
    return f"{m // 60}:{m % 60:02d}" if isinstance(m, int) and m > 0 else ""


def matome_item(e, day=None):
    st = (e.get("stop") or {}).get(day) if day else None
    ds = _up_days(e)
    when = "" if day else (("・".join(jp_date(k) for k in ds[:4]) + ("ほか" if len(ds) > 4 else "")) if ds else when_text(e))
    bits = [x for x in [when, E(e.get("ward", "")), E(PRICE_JA.get(e.get("price"), "料金は要確認")), "雨でもOK" if e.get("rain") == "ok" else "", E(e.get("ageText", ""))] if x]
    venue = split_venue(e.get("venue", ""))[0] if e.get("venue") else ""
    return (f'<li><a href="/event/{e["id"]}/"><b>{E(e["t"])}</b></a>' + (f' <b style="color:var(--bad)">⛔ {E(st)}</b>' if st else "") +
            f'<div class="small">{" ・ ".join(bits)}{("　会場：" + E(venue)) if venue else ""}</div>'
            f'<div>{E(e.get("sum", ""))}</div></li>')


YE_PAT = re.compile(r"年末年始|年末|年始|元日|元旦|正月|三が日|大みそか|大晦日|12/2[6-9]|12/3[01]|(?<![\d/])1/[1-7](?![\d])")
YE_CORE = re.compile(r"年末|年始|元日|元旦|正月|三が日|大みそか|大晦日|12/2[6-9]|12/3[01]|(?<![\d/])1/[1-3](?![\d])")
YE_CLOSED = re.compile(r"休|閉館|閉園|以外は開館|以外は開園|営業しない")


def yearend_note(texts, closed=None, period=None):
    """年末年始の休み・営業時間の書いてある部分だけを、データの文からそのまま抜き出す（推測で足さない）。
    period（会期）は「○○以外は開館」のような休みの書き方のときだけ使う（会期の始まり・終わりの日は休みではないので）"""
    segs = []
    src = [(t, False) for t in texts] + ([(period, True)] if period else [])
    for t, is_period in src:
        for seg in re.split(r"[。\n]", str(t or "")):
            seg = seg.strip(" 　、")
            if not seg or not YE_CORE.search(seg):
                continue
            if is_period and not YE_CLOSED.search(seg):
                continue
            if not is_period and not (YE_CLOSED.search(seg) or re.search(r"\d+:\d+|確認", seg)):
                continue
            if len(seg) > 90:
                m = YE_CORE.search(seg); a = max(0, m.start() - 40); seg = ("…" if a else "") + seg[a:a + 90] + "…"
            if seg not in segs:
                segs.append(seg)
    cd = [k for k in (closed or []) if YE_CORE.search(k) and "/" in k]
    if cd and not any(YE_CLOSED.search(x) for x in segs):
        segs.insert(0, "休み：" + "・".join(cd))
    if not segs:
        return None, ""
    txt = "／".join(segs[:2])
    clauses = re.split(r"[、，／]", txt)
    kind = "closed" if any(YE_CORE.search(c) and YE_CLOSED.search(c) for c in clauses) else ("check" if "確認" in re.sub(r"（[^（）]*\d+年\d+月\d+日確認）", "", txt) else "open")
    return kind, txt

def yearend_days(txt):
    """「12/28〜1/4以外は開館」「12/26〜31休み」「1/1は休業」「12/31・1/1休み」「休み：1/1」から、年末年始（12/24〜1/7）に休む日を取り出す。
    日にちのすぐ後ろに「休」「以外は開」が続くものだけ（会期の「12/12〜1/17（年末年始の休館をのぞく）」などは数えない）。読めないときは空"""
    import datetime as _dt
    def od(m, d):
        try: return _dt.date(2026 if m == 12 else 2027, m, d)
        except ValueError: return None
    lo, hi = _dt.date(2026, 12, 24), _dt.date(2027, 1, 7)
    D = r"(?<![\d/])(1[12]|[1-9])/(\d{1,2})(?:\s*[〜~～\-]\s*(?:(1[12]|[1-9])/)?(\d{1,2}))?(?![\d/])"
    TAIL = re.compile(r"^(?:\s*[・、]\s*(?:1[12]|[1-9])/\d{1,2}(?:\s*[〜~～\-]\s*(?:(?:1[12]|[1-9])/)?\d{1,2})?)*\s*(?:は|が|も)?\s*(?:休|お休み|以外は開|閉)")
    out = set()
    for c in re.split(r"[、，／]", txt):
        if not YE_CLOSED.search(c):
            continue
        head = bool(re.match(r"\s*(?:休み|休館日?|休園日?)\s*[：:は]", c))
        for m in re.finditer(D, c):
            if not (head or TAIL.match(c[m.end():])):
                continue
            m1, d1 = int(m.group(1)), int(m.group(2))
            a, b = od(m1, d1), (od(int(m.group(3) or m.group(1)), int(m.group(4))) if m.group(4) else None)
            b = b or a
            if a and b and a <= b:
                x = a
                while x <= b:
                    if lo <= x <= hi: out.add(x)
                    x += _dt.timedelta(days=1)
    return sorted(out)


def yearend_label(days):
    if not days: return "年末年始に休み（日にちは各施設で確かめてください）"
    f = lambda x: f"{x.month}/{x.day}"
    if len(days) == 1: return f"{f(days[0])}だけ休み"
    if (days[-1] - days[0]).days == len(days) - 1: return f"{f(days[0])}〜{f(days[-1])}休み"
    return "・".join(f(x) for x in days) + "休み"


def _by_day(evs, days):
    sec, n = "", 0
    for k in days:
        xs = sorted([e for e in evs if k in (e.get("days") or [])], key=lambda e: (e.get("start") or 9999, e["t"]))
        if not xs: continue
        n += len(xs)
        sec += f'<h2 id="s{k.replace("/", "-")}">{jp_date(k)}（{len(xs)}件）</h2><ul class="links">' + "".join(matome_item(e, k) for e in xs) + "</ul>"
    return sec, n


def _by_first(evs):
    xs = sorted(evs, key=lambda e: (iso(_up_days(e)[0]), e.get("start") or 9999, e["t"]))
    months = []
    for e in xs:
        mo = f"{iso(_up_days(e)[0]).month}月"
        if not months or months[-1][0] != mo: months.append((mo, []))
        months[-1][1].append(e)
    return "".join(f'<h2 id="s{mo}">{mo}（{len(g)}件）</h2><ul class="links">' + "".join(matome_item(e) for e in g) + "</ul>" for mo, g in months)


def matome_pages(d, track_url):
    MATOME_LINKS.clear()
    evs = d["events"]
    lim = [e for e in evs if e.get("kind") == "limited" and _up_days(e)]
    ong = [e for e in evs if e.get("kind") == "ongoing" and not e["t"].startswith("各区")]
    seasonal = [e for e in ong if re.search(r"\d+/\d+", str(e.get("period") or ""))]  # 会期のある期間イベント（イルミネーションなど）
    asof = f"{TODAY.year}年{TODAY.month}月{TODAY.day}日"
    out, cards = [], []
    note = '<p class="small">情報の時点：' + asof + '（毎日、施設・主催者の公式ページをもとに自動で作り直しています）。中止・変更があることもあるので、出かける前に必ず各イベントの公式ページで確かめてください。</p>'

    def emit(slug, h1, title, desc, lead, sec, items, extra="", count=None, ld_list=None):
        path = f"matome/{slug}/"
        ch, cld = crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), (h1, "")])
        body = f"""{ch}
<article class="card"><h1>{E(h1)}</h1>
<details class="mlead"><summary>この特集について</summary>{lead}</details>
<div class="btns"><a class="btn main" href="/">日にち・区で絞り込む</a><a class="btn" href="/matome/">ほかの特集</a></div>
{sec}{extra}
{note}</article>"""
        ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "url": SITE + path, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld,
              {"@context": "https://schema.org", "@type": "ItemList", "name": h1, "numberOfItems": len(items),
               "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}event/{e['id']}/", "name": e["t"]} for i, e in enumerate(items)]}]
        if ld_list is not None:  # 区ごとのページに分けた特集は、ItemList を区のページと近いイベントだけにする（1ページを軽くするため。2026年12月25日）
            ld[2] = {"@context": "https://schema.org", "@type": "ItemList", "name": h1, "numberOfItems": len(ld_list),
                     "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": u, "name": n} for i, (u, n) in enumerate(ld_list)]}
        out.append((path, page(title, desc, path, body, ld, noindex=not items, track_url=track_url, tpage=path)))
        MATOME_LINKS.append((path, h1))
        cards.append((path, h1, desc, len(items) if count is None else count))
        MATOME_COUNT[path] = cards[-1][3]

    def count_line(xs):
        nf = sum(1 for e in xs if e.get("price") == "free"); nr = sum(1 for e in xs if e.get("rain") == "ok")
        return f"無料のものは{nf}件、雨でも開かれるものは{nr}件です。"

    # 0) 今日（2026年12月24日、利用者と決めた。「今日 イベント 横浜 子供」で探す人の入口。毎朝の build で作り直す）
    def _open_on(e, day):
        md = re.findall(r"(\d{1,2})/(\d{1,2})", str(e.get("period") or ""))
        if len(md) < 2: return False
        try: return iso(f"{md[0][0]}/{md[0][1]}") <= day <= iso(f"{md[-1][0]}/{md[-1][1]}")
        except Exception: return False
    tk = f"{TODAY.month}/{TODAY.day}"
    nx = TODAY + datetime.timedelta(days=1); nk = f"{nx.month}/{nx.day}"
    t_items = [e for e in lim if tk in (e.get("days") or [])]
    n_items = [e for e in lim if nk in (e.get("days") or [])]
    sec_t, nt = _by_day(lim, [tk])
    sec_n, _ = _by_day(lim, [nk])
    if not t_items:
        sec_t = f'<h2 id="s{tk.replace("/", "-")}">{jp_date(tk)}（0件）</h2><p>今日開かれる日にち限定のイベントは、いま載せているなかにはありません。下の「期間中ならいつでも行けるイベント」や、あしたのイベントを見てください。</p>'
    sea_t = [e for e in seasonal if _open_on(e, TODAY) and e not in t_items][:20]
    extra = (f'<h2 id="sseason">今日も開かれている期間中のイベント（{len(sea_t)}件）</h2><ul class="links">' + "".join(matome_item(e) for e in sea_t) + "</ul>") if sea_t else ""
    if n_items:
        extra += f'<p class="small">ここから下は、あした（{jp_date(nk)}）のイベントです。</p>' + sec_n
    lead = (f"<p>今日（{jp_date(tk)}）に横浜市内で開かれる0歳〜小学生の親子向けイベントを{nt}件、始まる時間の順にまとめました。{count_line(t_items) if t_items else ''}"
            "そのあとに、会期中ならいつでも行けるイベント（イルミネーション・スケートなど）と、あしたのイベントも並べています。"
            "名前を押すと、時間・料金・予約・雨の日の扱いと、近くの授乳室・ごはんが見られます。</p><p>このページは毎朝作り直しています。当日の中止・整理券の終了もあるので、出かける前に各イベントの公式ページで確かめてください。</p>")
    emit("today", f"今日（{jp_date(tk)}）の横浜 子連れおでかけ・イベント", f"今日の横浜 子連れイベント（{jp_date(tk)}・{nt}件）｜KidsTrip",
         f"今日{jp_date(tk)}に横浜市内で開かれる親子向けイベント{nt}件を時間順に。開催中のイルミネーションなど・あしたの予定も。無料・雨でもOK・対象年齢も一目で。",
         lead, sec_t, t_items + sea_t + n_items, extra, count=nt)

    # 1) 今週末
    wk = next((w for w in d.get("weekends") or [] if iso(w["ds"][-1]) >= TODAY), None)
    if wk:
        days = [k for k in wk["ds"] if iso(k) >= TODAY]
        sec, _ = _by_day(lim, days)
        items = [e for e in lim if set(days) & set(e.get("days") or [])]
        n = len(items)
        sea = [e for e in seasonal if e not in items][:15]
        extra = (f'<h2 id="sseason">期間中ならいつでも行けるイベント（{len(sea)}件）</h2><ul class="links">' + "".join(matome_item(e) for e in sea) + "</ul>") if sea else ""
        lead = (f"<p>{E(wk['h'])}に、横浜市内で開かれる0歳〜小学生の親子向けイベントを{n}件、日にちごと・始まる時間の順にまとめました（2日とも開かれるものは両方の日に出ています）。{count_line(items)}"
                "名前を押すと、時間・料金・予約・雨の日の扱いと、近くの授乳室・ごはんが見られます。</p><p>クリスマスの時期はモールの工作やサンタのグリーティング、地区センターのおはなし会なども多く、整理券や予約がいるものもあります。気になるものは早めに公式ページを見ておくと安心です。</p>")
        emit("weekend", f"今週末（{wk['h']}）の横浜 子連れおでかけ・イベントまとめ", f"今週末の横浜 子連れイベントまとめ（{wk['h']}・{n}件）｜KidsTrip",
             f"{wk['h']}に横浜市内で開かれる親子向けイベント{n}件を、日にち・時間順に。無料・雨でもOK・対象年齢も一目で。", lead, sec, items, extra, count=n)

    def kw(e, pat): return re.search(pat, e["t"] + " " + str(e.get("sum", "")))
    # 2) クリスマス
    xm = [e for e in lim if kw(e, r"クリスマス|Xmas|X'mas|サンタ|ツリー|ノエル|リース")]
    xs_on = [e for e in seasonal if kw(e, r"クリスマス|Xmas|X'mas|サンタ|ツリー|イルミネーション|ノエル")]
    extra = (f'<h2 id="sillumi">期間中ずっと楽しめるクリスマスツリー・イルミネーション（{len(xs_on)}件）</h2><ul class="links">' + "".join(matome_item(e) for e in xs_on) + "</ul>") if xs_on else ""
    lead = (f"<p>横浜市内で開かれる、子どもと楽しめるクリスマスのイベントを{len(xm)}件、日にち順にまとめました。サンタクロースやキャラクターのグリーティング、リースやツリーの工作、クリスマスのおはなし会など。{count_line(xm)}"
            f"{'下のほうには、期間中ならいつでも見られるツリー・イルミネーション' + str(len(xs_on)) + '件も並べています。' if xs_on else ''}</p>"
            "<p>工作やグリーティングは整理券・事前申込みのものが多く、すぐに定員になることもあります。12/24・25の平日に開かれるものもあるので、日にちを確かめてください。</p>")
    emit("christmas", "横浜のクリスマスイベントまとめ【子連れ・親子向け】", f"横浜のクリスマスイベント 子連れ・親子向けまとめ（{len(xm)}件）｜KidsTrip",
         f"横浜市内の子ども・親子向けクリスマスイベント{len(xm)}件。サンタのグリーティング、リース・ツリーの工作、おはなし会、イルミネーションなど。", lead, _by_first(xm), xm + xs_on, extra, count=len(xm))

    # 3) 雨の日（2026年12月2日：いつでも行ける屋内の遊び場・施設を、種類と区ごとに先に並べる。利用者の希望）
    rn = [e for e in lim if e.get("rain") == "ok" and re.search(r"屋内|館内|室内", str(e.get("place", "")))]
    rp = [e for e in ong if e.get("price") == "free" and play_ok(e) and re.search(r"屋内|館内|室内", str(e.get("place", "")))]
    def _indoor(e):
        return e.get("rain") == "ok" or re.search(r"屋内|館内|室内", str(e.get("place", "")))
    def _seasonal(e):
        return bool(re.search(r"\d+/\d+〜", str(e.get("period", ""))))
    rin = [e for e in ong if _indoor(e) and not e.get("freeplay") and "休館中" not in str(e.get("period", ""))]
    paid = [e for e in rin if e.get("paidplay") and not _seasonal(e)]
    facil = [e for e in rin if not e.get("paidplay") and not _seasonal(e)]
    seas = [e for e in rin if _seasonal(e)]
    def _by_ward(xs):
        wards = list(WARD_SLUG.keys())
        key = lambda e: (wards.index(e["ward"].split("・")[0]) if e.get("ward", "").split("・")[0] in wards else 99, e["t"])
        h, cur = "", None
        for e in sorted(xs, key=key):
            w = e.get("ward", "").split("・")[0] or "そのほか"
            if w != cur:
                h += ("</ul></details>" if cur is not None else "") + f'<details class="fold"><summary><h3 class="fsum">{E(w)}（{sum(1 for x in xs if (x.get("ward", "").split("・")[0] or "そのほか") == w)}）</h3></summary><ul class="links">'
                cur = w
            h += matome_item(e)
        return h + ("</ul></details>" if cur is not None else "")
    places = ""
    if paid:
        places += f'<h2 id="spaid">有料の屋内遊び場・キッズパーク（{len(paid)}か所）</h2><p>ボールプール・トランポリン・砂場などのある、時間制の屋内遊び場です。料金・対象年齢は名前を押して確かめてください。</p>' + _by_ward(paid)
    if facil:
        places += f'<h2 id="sfacil">博物館・科学館・水族館など 屋内で楽しめる施設（{len(facil)}か所）</h2><p>見学や体験ができる施設です。入館無料のところもあります。休館日は施設ごとに違います。</p>' + _by_ward(facil)
    if seas:
        places += f'<h2 id="sseason">いま開いている期間限定の屋内の展示・催し（{len(seas)}件）</h2>' + _by_ward(seas)
    extra = (f'<h2 id="splay">雨の日の無料の室内遊び場（{len(rp)}か所）</h2><p>地区センターのプレイルーム、子育て支援拠点、親と子のつどいの広場など、無料の室内遊び場です。区ごとの一覧から探せます：' +
             " ".join(f'<a href="/area/{sl}/">{w}</a>' for w, sl in WARD_SLUG.items() if os.path.exists(os.path.join(ROOT, "area", sl))) + "</p>") if rp else ""
    toc = ('<p class="small">もくじ：' + " ／ ".join(x for x in [
        f'<a href="#spaid">有料の屋内遊び場</a>' if paid else "", f'<a href="#sfacil">博物館・科学館など</a>' if facil else "",
        f'<a href="#sseason">期間限定の展示</a>' if seas else "", '<a href="#sevents">雨でも開かれるイベント</a>' if rn else "",
        '<a href="#splay">無料の室内遊び場</a>' if rp else ""] if x) + "</p>")
    lead = (f"<p>雨の日でも子どもと行ける、横浜市内の屋内の遊び場・施設とイベントをまとめました。いつでも行ける有料の屋内遊び場が{len(paid)}か所、博物館・科学館などの施設が{len(facil)}か所、"
            f"いま開いている期間限定の屋内の展示が{len(seas)}件、雨でも開かれる日にちの決まったイベントが{len(rn)}件、無料の室内遊び場が{len(rp)}か所です。</p>"
            "<p>区ごとのページに分けています。休館日・料金・対象年齢は施設ごとに違うので、名前を押して公式ページで確かめてください。</p>")
    # 区ごとのページに分ける（2026年12月25日、利用者と決めた。1ページが540KBと重かったため）。ここは区の一覧と7日以内のイベントだけ
    def _rw(e):
        w_ = (e.get("ward") or "").split("・")[0]
        return w_ if w_ in WARD_SLUG and "・" not in (e.get("ward") or "") else ""
    r_all = paid + facil + seas + rn
    r_wards = [w_ for w_ in WARD_SLUG if any(_rw(e) == w_ for e in r_all)]
    r_misc = [e for e in r_all if not _rw(e)]
    r_soon = sorted([e for e in rn if iso(_up_days(e)[0]) <= TODAY + datetime.timedelta(days=7)], key=lambda e: (iso(_up_days(e)[0]), e.get("start") or 9999, e["t"]))
    r_rows, r_ld = [], []
    for w_ in r_wards:
        sl = WARD_SLUG[w_]
        p_, f_, s_, r_ = ([e for e in xs if _rw(e) == w_] for xs in (paid, facil, seas, rn))
        n_play = sum(1 for e in rp if (e.get("ward") or "").split("・")[0] == w_)
        rpath = f"matome/rainy/{sl}/"
        parts = ""
        if p_: parts += f'<h2 id="spaid">{w_}の有料の屋内遊び場・キッズパーク（{len(p_)}か所）</h2><ul class="links">' + "".join(matome_item(e) for e in p_) + "</ul>"
        if f_: parts += f'<h2 id="sfacil">{w_}の博物館・科学館など 屋内で楽しめる施設（{len(f_)}か所）</h2><ul class="links">' + "".join(matome_item(e) for e in f_) + "</ul>"
        if s_: parts += f'<h2 id="sseason">{w_}でいま開いている期間限定の屋内の展示・催し（{len(s_)}件）</h2><ul class="links">' + "".join(matome_item(e) for e in s_) + "</ul>"
        if r_: parts += f'<h2 id="sevents">{w_}で雨でも開かれる屋内の親子イベント（{len(r_)}件）</h2>' + _by_first(r_)
        parts += (f'<h2 id="splay">{w_}の無料の室内遊び場（{n_play}か所）</h2><p>地区センターのプレイルーム・子育て支援拠点・親と子のつどいの広場などは、<a href="/area/{sl}/">{w_}の子連れで行ける施設・遊び場</a>のページにまとめています。</p>' if n_play else
                  f'<p><a href="/area/{sl}/">{w_}の子連れで行ける施設・遊び場</a>のページもあわせて見てください。</p>')
        rnav = "・".join(f'<a href="/matome/rainy/{WARD_SLUG[x]}/">{x}</a>' for x in r_wards if x != w_)
        ch_, cld_ = crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), ("雨の日の特集", "/matome/rainy/"), (w_, "")])
        n_pl = len(p_) + len(f_)
        rbody = f"""{ch_}
<article class="card"><h1>{w_}の雨の日も行ける 屋内の遊び場・子連れイベント</h1>
<p>{w_}で、雨の日でも子どもと行ける屋内の遊び場・施設と、雨でも開かれる親子イベントをまとめました。有料の屋内遊び場が{len(p_)}か所、博物館・科学館などの施設が{len(f_)}か所、期間限定の屋内の展示が{len(s_)}件、日にちの決まった屋内のイベントが{len(r_)}件です。休館日・料金・対象年齢は施設ごとに違うので、名前を押して公式ページで確かめてください。</p>
<div class="btns"><a class="btn main" href="/matome/rainy/">雨の日の特集（ほかの区）</a><a class="btn" href="/area/{sl}/">{w_}の施設・遊び場</a><a class="btn" href="/">日にち・区で絞り込む</a></div>
{parts}
<h2>ほかの区の雨の日</h2><p>{rnav}</p>
{note}</article>"""
        r_items = p_ + f_ + s_ + r_
        rld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{w_}の雨の日も行ける屋内の遊び場・子連れイベント", "url": SITE + rpath, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld_,
               {"@context": "https://schema.org", "@type": "ItemList", "name": f"{w_}の雨の日も行ける屋内の遊び場・子連れイベント", "numberOfItems": len(r_items),
                "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}event/{e['id']}/", "name": e["t"]} for i, e in enumerate(r_items)]}]
        out.append((rpath, page(f"{w_}の雨の日も行ける 屋内の遊び場・子連れイベント（{n_pl}か所・{len(r_)}件）｜KidsTrip",
                                f"雨の日に子どもと行ける{w_}の屋内の遊び場{len(p_)}か所、博物館・科学館など{len(f_)}か所、屋内の親子イベント{len(r_)}件。休館日・料金・対象年齢は各ページで。",
                                rpath, rbody, rld, noindex=not r_items, track_url=track_url, tpage=rpath)))
        r_rows.append(f'<li><a href="/{rpath}"><b>{w_}</b></a>：' + "・".join(x for x in [f"屋内遊び場{len(p_)}" if p_ else "", f"施設{len(f_)}" if f_ else "", f"期間限定{len(s_)}" if s_ else "", f"イベント{len(r_)}" if r_ else ""] if x) + "</li>")
        r_ld.append((SITE + rpath, f"{w_}の雨の日も行ける屋内の遊び場・子連れイベント"))
    toc = ('<p class="small">もくじ：<a href="#sward">区ごとに見る</a>' + (' ／ <a href="#ssoon">7日以内の雨でも開かれるイベント</a>' if r_soon else "") + (' ／ <a href="#smisc">区をまたぐもの</a>' if r_misc else "") + (' ／ <a href="#splay">無料の室内遊び場</a>' if rp else "") + "</p>")
    sec = (toc + f'<h2 id="sward">区ごとに見る（{len(r_wards)}区）</h2><p>区を選ぶと、その区の有料の屋内遊び場・博物館などの施設・期間限定の展示・雨でも開かれるイベントがまとめて見られます。</p><ul class="links">' + "".join(r_rows) + "</ul>"
           + (f'<h2 id="ssoon">7日以内に開かれる、雨でも大丈夫な屋内の親子イベント（{len(r_soon)}件）</h2><ul class="links">' + "".join(matome_item(e) for e in r_soon) + "</ul>" if r_soon else "")
           + (f'<h2 id="smisc">いくつかの区・会場にまたがるもの（{len(r_misc)}件）</h2><ul class="links">' + "".join(matome_item(e) for e in r_misc) + "</ul>" if r_misc else ""))
    r_ld += [(f"{SITE}event/{e['id']}/", e["t"]) for e in r_soon + r_misc]
    emit("rainy", "雨の日も行ける 横浜の屋内の遊び場・子連れイベントまとめ", f"雨の日も行ける 横浜の屋内の遊び場・子連れイベント（{len(paid) + len(facil)}か所・{len(rn)}件）｜KidsTrip",
         f"雨の日に子どもと行ける横浜の屋内の遊び場{len(paid)}か所、博物館・科学館など{len(facil)}か所、屋内イベント{len(rn)}件、無料の室内遊び場{len(rp)}か所。", lead, sec, paid + facil + seas + rn, extra,
         count=len(paid) + len(facil) + len(seas) + len(rn), ld_list=r_ld)

    # 4) 無料
    fr = [e for e in lim if e.get("price") == "free"]
    lead = (f"<p>参加費のいらない、横浜市内の親子向けイベントを{len(fr)}件、日にち順にまとめました。区の地区センター・図書館のおはなし会、モールのワークショップ、公園のイベントなど。雨でも開かれるものは{sum(1 for e in fr if e.get('rain') == 'ok')}件です。</p>"
            "<p>無料でも、事前の申込み・整理券がいるものや、材料がなくなりしだい終わるものがあります。名前を押して、予約の欄を確かめてください。</p>")
    emit("free", "無料で参加できる 横浜の子連れイベントまとめ", f"無料の横浜 子連れイベントまとめ（{len(fr)}件）｜KidsTrip",
         f"参加無料の横浜市内の親子向けイベント{len(fr)}件。おはなし会、モールの工作、公園のイベントなどを日にち順に。区・予約の要不要も。", lead, _by_first(fr), fr)

    # 5) 赤ちゃん（0〜2歳）
    def baby_ok(e):
        a = e.get("age") or [0, 99]
        return a[0] == 0 and a[1] <= 3 or kw(e, r"赤ちゃん|0歳|ベビー|乳幼児|親子ふれあい")
    bb = [e for e in lim if baby_ok(e)]
    lead = (f"<p>0歳〜2歳くらいの赤ちゃん・小さな子と行ける、横浜市内の親子向けイベントを{len(bb)}件まとめました（対象が0歳から3歳くらいまでのものと、赤ちゃん向けと書いてあるもの）。わらべうた・リトミック・おはなし会・親子の広場など。{count_line(bb)}</p>"
            '<p>授乳室・おむつ替えの場所は、各イベントのページの「近くのおむつ替え」や、<a href="/spot/">授乳室・おむつ替えのある施設一覧</a>で確かめられます。</p>')
    emit("baby", "赤ちゃん（0〜2歳）と行ける 横浜の親子イベントまとめ", f"赤ちゃん・0〜2歳と行ける横浜の親子イベント（{len(bb)}件）｜KidsTrip",
         f"0〜2歳の赤ちゃんと行ける横浜市内の親子イベント{len(bb)}件。わらべうた、リトミック、おはなし会など。近くの授乳室・おむつ替えも。", lead, _by_first(bb), bb)

    # 6) 年末年始・お正月
    ny = [e for e in lim if kw(e, r"お正月|正月|書き初め|書初|餅つき|もちつき|初詣|凧|たこあげ|門松|しめ縄|干支|新春|新年|年末|カウントダウン")]
    # 年末年始に休む・時間が変わる施設（通年の施設・遊び場と、授乳室・おむつ替えのある施設。データに書いてあるものだけ）
    ye = {"closed": [], "open": [], "check": []}
    for e in ong:
        k, txt = yearend_note([e.get("time"), e.get("tip"), e.get("sum"), e.get("rainText")], e.get("closed"), e.get("period"))
        if k:
            ye[k].append((e.get("ward") or "区の記載なし", e["t"], f'/event/{e["id"]}/', txt))
    seen_sp = set(); sids = d.get("_spot_ids") or {}
    for area, lst in d["baby"].items():
        for b in lst:
            if b["n"] in seen_sp or b["n"] in d.get("_ev_of_spot", {}):
                continue
            seen_sp.add(b["n"])
            k, txt = yearend_note([v for v in b.values() if isinstance(v, str)])
            if k:
                ye[k].append((d["areas"].get(area, area) or area, b["n"], f'/spot/{sids[b["n"]]}/' if b["n"] in sids else "", txt))
    ye = {k: list({r[1]: r for r in v}.values()) for k, v in ye.items()}  # 同じ名前は1つに
    n_ye = sum(len(v) for v in ye.values())

    def ye_list(rows, nav=False):
        wl = list(WARD_SLUG)
        uniq = {}
        for r in rows: uniq.setdefault(r[1], r)
        rows = sorted(uniq.values(), key=lambda r: (wl.index(r[0]) if r[0] in wl else len(wl), r[0], r[1]))
        groups = list(dict.fromkeys(r[0] for r in rows))
        html, cur = "", None
        if nav and len(groups) > 3:
            html += '<p class="small">' + " ".join(f'<a href="#ye{i}">{E(g)}</a>' for i, g in enumerate(groups)) + "</p>"
        for w, n, href, txt in rows:
            if w != cur:
                lab = w if w in wl else f"{w}（授乳室・おむつ替えのある施設など）"
                html += ("</ul></details>" if cur is not None else "") + '<details class="fold"><summary>' + (f'<h3 class="fsum" id="ye{groups.index(w)}">' if nav else '<h3 class="fsum">') + f'{E(lab)}（{sum(1 for r in rows if r[0] == w)}）</h3></summary><ul class="links">'; cur = w
            nm = f'<a href="{href}"><b>{E(n)}</b></a>' if href else f"<b>{E(n)}</b>"
            html += f'<li>{nm}<div class="small">{E(txt)}</div></li>'
        return html + ("</ul></details>" if cur is not None else "")
    # 年明けから長く休む施設（リニューアル工事など。データに「○年1月○日から…休園」とあるもの）
    long_cl = []
    for e in ong:
        for seg in re.split(r"。", str(e.get("sum", "")) + "。" + str(e.get("tip", ""))):
            if re.search(r"(?:20\d\d年)?1月\d+日から[^。]*休(?:園|館)|(?<![\d/])1/\d{1,2}から[^。]*休(?:園|館)", seg):
                long_cl.append((e, seg.strip())); break
    ye_html = ""
    if long_cl:
        ye_html += ('<h2 id="slong">年明けから長く休む施設</h2><ul class="links">' + "".join(
            f'<li><a href="/event/{e["id"]}/"><b>{E(e["t"])}</b></a><span class="small">（{E(e.get("ward", ""))}）</span><div class="small">{E(seg)}</div></li>' for e, seg in long_cl) + "</ul>")
    if n_ye:
        wl = list(WARD_SLUG)
        grp = {}
        for r in {r[1]: r for r in ye["closed"]}.values():
            ds = yearend_days(r[3])
            grp.setdefault(tuple(ds), []).append(r)
        keys = sorted(grp, key=lambda k: (not k, k[0] if k else None, -len(k)))
        nav = '<p class="small">' + " ".join(f'<a href="#yc{i}">{E(yearend_label(list(k)))}（{len(grp[k])}）</a>' for i, k in enumerate(keys)) + "</p>"
        body_c = ""
        for i, k in enumerate(keys):
            rows = sorted(grp[k], key=lambda r: (wl.index(r[0]) if r[0] in wl else len(wl), r[0], r[1]))
            body_c += f'<details class="fold"><summary><h3 class="fsum" id="yc{i}">{E(yearend_label(list(k)))}（{len(rows)}か所）</h3></summary><ul class="links">'
            for w, n, href, txt in rows:
                nm = f'<a href="{href}"><b>{E(n)}</b></a>' if href else f"<b>{E(n)}</b>"
                body_c += f'<li>{nm}<span class="small">（{E(w)}）</span><div class="small">{E(txt)}</div></li>'
            body_c += "</ul></details>"
        ye_html += (f'<h2 id="sclosed">年末年始に休む施設・遊び場（{sum(len(v) for v in grp.values())}か所）</h2>'
                   '<p class="small">各施設の公式ページに書いてある年末年始の休みを、休む日ごとに分けて載せています（休む日はふだんの休館日を除いた年末年始の分だけ）。書いていない施設は、ここに出ていなくても休むことがあります。</p>' + nav + body_c)
        if ye["open"]:
            ye_html += f'<h2 id="sopen">年末年始に時間が変わる・営業の日が書いてある施設（{len(ye["open"])}か所）</h2>' + ye_list(ye["open"])
        if ye["check"]:
            ye_html += f'<h2 id="scheck">年末年始の日にちは公式で確かめてほしい施設（{len(ye["check"])}か所）</h2>' + ye_list(ye["check"])
    if ny or n_ye:
        lead = (f"<p>年末年始・お正月に、横浜市内で子どもと楽しめるイベントを{len(ny)}件まとめました。お正月飾りの工作、書き初め、もちつき、新春のイベントなど。{count_line(ny)}</p>"
                f"<p>年末年始は施設の休館日が多く、開館日もふだんと違うことがあります。下のほうに、年末年始に休む施設・遊び場（{len(ye['closed'])}か所）と、時間が変わる施設を区ごとに並べています。出かける前に公式ページでも確かめてください。</p>")
        emit("newyear", "年末年始・お正月の横浜 子連れイベントと休館日まとめ", f"年末年始・お正月の横浜 子連れイベントと休館日（{len(ny)}件・休む施設{len(ye['closed'])}か所）｜KidsTrip",
             f"横浜市内の年末年始・お正月の親子イベント{len(ny)}件と、年末年始に休む施設・遊び場{len(ye['closed'])}か所。お正月飾りの工作、書き初め、もちつきなど。", lead, _by_first(ny), ny, ye_html, count=len(ny))

    # スーパー銭湯・温泉（子連れで行ける温浴施設。2026年12月12日、外部の点検で「個別ページはあるのに入口がない」と指摘されたため）
    SENTO = SENTO_RE
    s_ev = [e for e in ong if re.search(SENTO, e["t"]) and not re.search(r"ステージ|ゆず湯|パーティ|" + SENTO_SPOT_NG, e["t"])]
    s_lim = [e for e in lim if re.search(SENTO, e["t"] + " " + str(e.get("venue", "")))]
    sbn = d.get("_spot_by_name", {})
    s_sp = [b for n, b in sbn.items() if re.search(SENTO, n) and not re.search(SENTO_SPOT_NG, n)]
    def _key(x): return re.sub(r"（.*?）|\s", "", x)[:10]
    rows, seen = [], set()
    for e in s_ev:
        sp = next((b for b in s_sp if _key(b["n"]) == _key(e["t"])), None)
        rows.append((e, sp)); seen.add(_key(e["t"]))
    for b in s_sp:
        if _key(b["n"]) not in seen:
            rows.append((None, b)); seen.add(_key(b["n"]))
    if rows:
        def mk(v): return {True: "○", False: "×"}.get(v, "？")
        tr = ""
        for e, b in rows:
            nm = short(e["t"]) if e else short(b["n"])
            links = []
            if e: links.append(f'<a href="/event/{e["id"]}/">料金・時間</a>')
            if b: links.append(f'<a href="/spot/{hash_id(b["n"])}/">おむつ替え・お湯</a>')
            ward = (e or {}).get("ward") or ((((d.get("extra") or {}).get("sp") or {}).get(b["n"]) or {}).get("addr") or {}).get("ward", "") if b else (e or {}).get("ward") or ""
            price = re.sub(r"（.*?）", "", (e or {}).get("priceText") or "公式ページで確認")[:60]
            age = ((e or {}).get("ageText") or "公式ページで確認")[:30]
            tr += (f'<tr><th scope="row">{E(nm)}<div class="small">{E(ward)}</div><div class="small">{"・".join(links)}</div></th>'
                   f'<td>{mk(b.get("d")) if b else "？"}</td><td>{mk(b.get("w")) if b else "？"}</td><td class="small">{E(age)}</td><td class="small">{E(price)}</td></tr>')
        table = ('<table class="bm"><thead><tr><th>施設</th><th>おむつ替え</th><th>お湯</th><th>何歳から</th><th>子どもの料金など</th></tr></thead><tbody>' + tr +
                 '</tbody></table><p class="legend">○ あり　× なし　？ 調べた範囲で確認できず。料金・時間は変わることがあるので、行く前に各施設の公式ページで確かめてください。</p>')
        detail = ""
        for e, b in rows:
            nm = short(e["t"]) if e else short(b["n"])
            bits = []
            if e:
                bits.append(f'<p>{E(e["sum"])}</p>')
                if e.get("tip"): bits.append(f'<p class="small">💡 {E(e["tip"])}</p>')
                bits.append(f'<p class="small">時間：{E(e["time"])}</p>')
            if b:
                bits.append(f'<p class="small">赤ちゃんの設備：{E(b.get("where") or "公式ページに記載なし")}' + (("。" + "・".join(E(x) for x in (b.get("ex") or [])[:4])) if b.get("ex") else "") + "</p>")
            detail += f'<h3>{E(nm)}</h3>' + "".join(bits) + '<p class="small">' + "　".join(([f'<a href="/event/{e["id"]}/">{E(nm)}のくわしいページ</a>'] if e else []) + ([f'<a href="/spot/{hash_id(b["n"])}/">{E(nm)}の授乳室・おむつ替え</a>'] if b else [])) + "</p>"
        ev_html = (f'<h2>温浴施設で開かれる親子イベント（{len(s_lim)}件）</h2><ul class="links">' + "".join(matome_item(e) for e in s_lim) + "</ul>") if s_lim else ""
        h1 = "横浜の子連れで行けるスーパー銭湯・温泉まとめ（おむつ替え・お湯・何歳から）"
        lead = (f"<p>横浜市内で、赤ちゃん・小さい子と一緒に行けるスーパー銭湯・日帰り温泉を{len(rows)}か所まとめました。おむつ替えの台、粉ミルクのお湯、何歳から入れるか、子どもの料金を、各施設の公式ページで確かめた範囲で並べています。</p>"
                "<p>おむつが取れていない子は大浴場に入れず、ベビーバスや家族風呂を使う施設が多いです。キッズルームや食事処の有無も施設ごとに違うので、下の一覧から各施設のページを見てください。</p>")
        path = "matome/sento/"
        ch2, cld2 = crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), (h1, "")])
        body2 = f"""{ch2}
<article class="card"><h1>{E(h1)}</h1>
<details class="mlead" open><summary>この特集について</summary>{lead}</details>
<h2>施設の一覧（{len(rows)}か所）</h2>{table}
<h2>施設ごとのくわしい内容</h2>{detail}
{ev_html}
<div class="btns"><a class="btn" href="/spot/">授乳室・おむつ替えのある施設の一覧</a><a class="btn" href="/matome/">ほかの特集</a></div>
{note}</article>"""
        title2 = f"横浜 子連れで行けるスーパー銭湯・温泉{len(rows)}か所（おむつ替え・お湯・何歳から）｜KidsTrip"
        desc2 = f"横浜市内の子連れで行けるスーパー銭湯・日帰り温泉{len(rows)}か所。おむつ替え・粉ミルクのお湯・何歳から入れるか・子どもの料金を公式で確かめて一覧に。"
        urls = [(f"{SITE}event/{e['id']}/" if e else f"{SITE}spot/{hash_id(b['n'])}/", short(e["t"]) if e else short(b["n"])) for e, b in rows]
        ld2 = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "url": SITE + path, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld2,
               {"@context": "https://schema.org", "@type": "ItemList", "name": h1, "numberOfItems": len(urls),
                "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": u, "name": n} for i, (u, n) in enumerate(urls)]}]
        out.append((path, page(title2, desc2, path, body2, ld2, track_url=track_url, tpage=path)))
        MATOME_LINKS.append((path, h1))
        cards.append((path, h1, desc2, len(rows)))
        MATOME_COUNT[path] = len(rows)

    # ベビーカーで入りやすい施設・お店（データの文に「ベビーカーのまま」などと書いてあるものを自動で集める。2026年12月14日、利用者の希望）
    BC_RE = r"ベビーカーのまま|ベビーカーで入|ベビーカーごと|ベビーカーも入|ベビーカー.{0,6}(入店|入館|入れる|OK|可)"
    def _bc_text(*parts):
        for t in parts:
            for seg in re.split(r"[。／\n]", t or ""):
                if re.search(BC_RE, seg) and not re.search(r"不可|入れず|入れない|ＮＧ|NG|ご遠慮|たたんで", seg):
                    return re.sub(r"（[^）]*(利用者|公式|確認|ページ)[^）]*）", "", seg).strip()[:90]
        return ""
    bc_sp = {}
    for area, lst in d["baby"].items():
        if area == "hoji":
            continue
        for b in lst:
            t = _bc_text(b.get("where"), *(b.get("ex") or []), b.get("note"))
            if t and re.search(BC_RE, t):
                bc_sp.setdefault(area, []).append((b, t))
    bc_sh = []
    for x in d.get("shops", []):
        t = _bc_text(x.get("k"), " ".join(x.get("tags") or []))
        if t:
            bc_sh.append((x, t))
    n_sp = sum(len(v) for v in bc_sp.values())
    if n_sp + len(bc_sh) >= 10:
        sids = {b["n"]: hash_id(b["n"]) for lst in d["baby"].values() for b in lst}
        def mk2(v): return {True: "○", False: "×"}.get(v, "？")
        # 主要な駅（横浜駅・みなとみらい・新横浜）と観光地（新港・関内・山下公園・八景島・三溪園など）を先に、あとは件数の多い順、「そのほかの地域」は最後（利用者の希望、2026年12月14日）
        _first = ["横浜駅", "みなとみらい", "新横浜", "新港", "関内", "山下公園", "八景島", "三溪園", "センター北", "トレッサ"]  # 主要な駅・観光地。あとは件数の多い順
        def _ord(a):
            nm = d["areas"].get(a, "") or ""
            for i, k in enumerate(_first):
                if nm.startswith(k):
                    return (0, i, 0)
            return (2, 0, 0) if (a == "other" or nm.startswith("そのほか")) else (1, -len(bc_sp[a]), 0)
        order = sorted([a for a in d["baby"].keys() if a in bc_sp], key=_ord)
        sec = ""
        for a in order:
            rows = "".join(f'<tr><th scope="row"><a href="/spot/{sids[b["n"]]}/">{E(short(b["n"]))}</a><div class="small">{E(t)}</div></th><td>{mk2(b.get("d"))}</td><td>{mk2(b.get("f"))}</td><td>{mk2(b.get("w"))}</td></tr>' for b, t in bc_sp[a])
            sec += (f'<details class="fold"><summary><h3 class="fsum">{E(d["areas"].get(a, "") or "そのほか")}（{len(bc_sp[a])}か所）</h3></summary><table class="bm"><thead><tr><th>場所</th><th>おむつ替え</th><th>授乳室</th><th>お湯</th></tr></thead><tbody>{rows}</tbody></table></details>')
        shop_html = ""
        if bc_sh:
            shop_html = (f'<h2>ベビーカーで入りやすいお店（ごはん・カフェ {len(bc_sh)}軒）</h2><details class="fold"><summary><h3 class="fsum">お店の一覧を開く（{len(bc_sh)}軒）</h3></summary><ul class="links">' +
                         "".join(f'<li><b>{E(x["n"])}</b>{("（" + E(x["gen"]) + "）") if x.get("gen") else ""}<div class="small">{E(t)}</div></li>' for x, t in bc_sh) + "</ul></details>")
        # ベビーカーの貸し出しがある所（2026年12月27日。「近く ベビーカー 貸出」の検索に合わせる）
        RENT_RE = r"ベビーカー.{0,6}(貸し?出|レンタル|貸与)"
        rent = []
        for area_, lst_ in d["baby"].items():
            if area_ == "hoji":
                continue
            for b in lst_:
                for seg in [b.get("where") or "", *(b.get("ex") or []), b.get("note") or ""]:
                    m = next((x for x in re.split(r"[。／\n]", seg) if re.search(RENT_RE, x) and not re.search(r"なし|ない|記載なし|休止|終了", x)), "")
                    if m:
                        for _ in range(3):
                            m = re.sub(r"[（(][^（）()]*(利用者|公式|確認|ページ|パマトコ|画面|\d{4}年)[^（）()]*[）)]", "", m)
                        rent.append((area_, b, m.strip()[:90]))
                        break
        rent_html = ""
        if rent:
            rg = {}
            for a_, b, t in rent:
                rg.setdefault(a_, []).append((b, t))
            rent_html = (f'<h2 id="rent">ベビーカーの貸し出しがある所（{len(rent)}か所・エリア別）</h2><p>モール・博物館・動物園などで、ベビーカーを借りられる所です。台数に限りがあり、ほとんどは館内だけで使えます（外に持ち出せない）。</p>'
                         + "".join(f'<details class="fold"><summary><h3 class="fsum">{E(d["areas"].get(a_, "") or "そのほか")}（{len(rg[a_])}か所）</h3></summary><ul class="links">'
                                   + "".join(f'<li><a href="/spot/{sids[b["n"]]}/"><b>{E(short(b["n"]))}</b></a><div class="small">{E(t)}</div></li>' for b, t in rg[a_]) + "</ul></details>" for a_ in sorted(rg, key=lambda a_: -len(rg[a_]))))
        h1 = "横浜 ベビーカーで行ける・入れる施設・お店まとめ（授乳室・おむつ替えつき）"
        lead = (f"<p>横浜市内で「ベビーカーのまま入れる」「ベビーカーごと入店OK」と、施設やお店が書いている場所を{n_sp + len(bc_sh)}か所まとめました（施設{n_sp}か所・お店{len(bc_sh)}軒）。授乳室・おむつ替え・お湯があるかも一緒に並べています。</p>"
                "<p>多くは横浜市の子育て応援アプリ「パマトコ」のハマハグ協賛店舗・施設のページや、各施設の公式ページに書いてあることからです。混む時間や売り場によってはたたむようお願いされることもあるので、行く前にお店に確かめてください。</p>")
        path = "matome/babycar/"
        ch3, cld3 = crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), (h1, "")])
        body3 = f"""{ch3}
<article class="card"><h1>{E(h1)}</h1>
<details class="mlead" open><summary>この特集について</summary>{lead}</details>
<h2>ベビーカーで入りやすい施設（{n_sp}か所・エリア別）</h2><p class="small">見たいエリアを押すと開きます。</p>{sec}
<p class="legend">○ あり　× なし　？ 調べた範囲で確認できず</p>
{rent_html}
{shop_html}
<div class="btns"><a class="btn" href="/spot/">授乳室・おむつ替えのある施設の一覧</a><a class="btn" href="/eki/">駅のおむつ替え</a><a class="btn" href="/matome/">ほかの特集</a></div>
{note}</article>"""
        title3 = f"横浜 ベビーカーOKで行ける施設・お店{n_sp + len(bc_sh)}か所・ベビーカー貸し出し{len(rent)}か所｜KidsTrip"
        desc3 = f"横浜市内でベビーカーOK（ベビーカーのまま行ける・入れる）施設{n_sp}か所・お店{len(bc_sh)}軒と、ベビーカーの貸し出し（レンタル）がある所{len(rent)}か所。授乳室・おむつ替え・ミルクのお湯があるかもエリア別に一覧に。"
        urls3 = [(f"{SITE}spot/{sids[b['n']]}/", short(b["n"])) for a in order for b, _ in bc_sp[a]]
        ld3 = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "url": SITE + path, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld3,
               {"@context": "https://schema.org", "@type": "ItemList", "name": h1, "numberOfItems": len(urls3),
                "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": u, "name": n} for i, (u, n) in enumerate(urls3)]}]
        out.append((path, page(title3, desc3, path, body3, ld3, track_url=track_url, tpage=path)))
        MATOME_LINKS.append((path, h1))
        cards.append((path, h1, desc3, n_sp + len(bc_sh)))
        MATOME_COUNT[path] = n_sp + len(bc_sh)

    # キッズスペース・室内の遊び場（2026年12月27日。「近く キッズスペース」の検索でKidsTripが出ず、いこーよの「○区 キッズスペース」のページが上位だったため）
    KS_RE = r"キッズスペース|キッズコーナー|キッズルーム|キッズラウンジ|キッズパーク|キッズエリア|プレイルーム|プレイコーナー|あそびば|遊び場|あそびのひろば|すぽひろば"
    def _ks_text(*parts):
        for t in parts:
            for seg in re.split(r"[。／\n]", t or ""):
                if re.search(KS_RE, seg) and not re.search(r"記載なし|なし|ない|閉鎖|休止|終了|検索|の結果から|砂場|複合遊具|公園の遊具|外遊び", seg):
                    for _ in range(3):
                        seg = re.sub(r"[（(][^（）()]*(利用者|公式|確認|ページ|パマトコ|画面|\d{4}年)[^（）()]*[）)]", "", seg)
                    seg = seg.strip()
                    while seg.count("（") > seg.count("）"): seg = seg[:seg.rindex("（")].rstrip()
                    return seg[:100]
        return ""
    ks_free = [e for e in ong if e.get("price") == "free" and e.get("freeplay") and re.search(r"屋内|館内|室内", str(e.get("place", "")))]
    ks_paid = [e for e in ong if e.get("paidplay") and _indoor(e) and not _seasonal(e) and "休館中" not in str(e.get("period", ""))]
    _ks_names = {re.sub(r"（.*?）", "", e["t"]).strip() for e in ks_free + ks_paid} | {short(e["t"]) for e in ks_free + ks_paid}
    ks_sp = {}
    for area, lst in d["baby"].items():
        if area == "hoji":
            continue
        for b in lst:
            if short(b["n"]) in _ks_names:  # 上の無料・有料の遊び場と同じ所は出さない
                continue
            t = _ks_text(b.get("where"), *(b.get("ex") or []), b.get("note"))
            if t:
                ks_sp.setdefault(area, []).append((b, t))
    ks_sh = []
    for x in d.get("shops", []):
        t = _ks_text(" ".join(x.get("tags") or []), x.get("k"), x.get("t"), x.get("d"))
        if t:
            ks_sh.append((x, t))
    n_ksp = sum(len(v) for v in ks_sp.values())
    if len(ks_free) + len(ks_paid) + n_ksp >= 20:
        sids = {b["n"]: hash_id(b["n"]) for lst in d["baby"].values() for b in lst}
        _first = ["横浜駅", "みなとみらい", "新横浜", "新港", "関内", "山下公園", "八景島", "センター北", "トレッサ"]
        def _ord2(a):
            nm = d["areas"].get(a, "") or ""
            for i, k in enumerate(_first):
                if nm.startswith(k):
                    return (0, i, 0)
            return (2, 0, 0) if (a == "other" or nm.startswith("そのほか")) else (1, -len(ks_sp[a]), 0)
        sp_sec = ""
        for a in sorted(ks_sp, key=_ord2):
            sp_sec += (f'<details class="fold"><summary><h3 class="fsum">{E(d["areas"].get(a, "") or "そのほか")}（{len(ks_sp[a])}か所）</h3></summary><ul class="links">'
                       + "".join(f'<li><a href="/spot/{sids[b["n"]]}/"><b>{E(short(b["n"]))}</b></a><div class="small">{E(t)}</div></li>' for b, t in ks_sp[a]) + "</ul></details>")
        sh_html = ""
        if ks_sh:
            sh_html = (f'<h2 id="kshop">キッズスペース・キッズコーナーのあるお店（ごはん・カフェ {len(ks_sh)}軒）</h2><details class="fold"><summary><h3 class="fsum">お店の一覧を開く（{len(ks_sh)}軒）</h3></summary><ul class="links">'
                       + "".join(f'<li><b>{E(x["n"])}</b>{("（" + E(x["gen"]) + "）") if x.get("gen") else ""}<div class="small">{E(t)}</div></li>' for x, t in ks_sh) + "</ul></details>")
        def _ks_ward(xs):
            """名前と時間・対象だけの短い一覧（ページを軽くするため）"""
            wards = list(WARD_SLUG.keys())
            g = {}
            for e in xs:
                g.setdefault(e.get("ward", "").split("・")[0] or "そのほか", []).append(e)
            h = ""
            for w in sorted(g, key=lambda w: wards.index(w) if w in wards else 99):
                h += (f'<details class="fold"><summary><h3 class="fsum">{E(w)}（{len(g[w])}か所）</h3></summary><ul class="links">'
                      + "".join(f'<li><a href="/event/{e["id"]}/"><b>{E(e["t"])}</b></a><div class="small">{E(str(e.get("time", ""))[:50])}' + (f'・{E(str(e.get("ageText", ""))[:30])}' if e.get("ageText") else "") + "</div></li>" for e in sorted(g[w], key=lambda e: e["t"])) + "</ul></details>")
            return h
        tot = len(ks_free) + len(ks_paid) + n_ksp + len(ks_sh)
        h1 = "横浜のキッズスペース・室内の遊び場（無料・有料）区ごとの一覧"
        lead = (f"<p>横浜市内で、子どもを遊ばせられるキッズスペース・キッズコーナー・室内の遊び場を{tot}か所まとめました。無料で遊べる地区センターのプレイルームや地域子育て支援拠点などが{len(ks_free)}か所、ボールプールなどのある有料のキッズパークが{len(ks_paid)}か所、モール・駅・施設の中のキッズスペースが{n_ksp}か所、キッズスペースのあるお店が{len(ks_sh)}軒です。</p>"
                "<p>無料の遊び場は、開いている曜日・時間や休館日、対象の年齢が施設ごとに違います。モールのキッズスペースは、混む日に人数や時間を区切ることがあります。名前を押すと、くわしいページ（時間・休み・行き方・近くの授乳室）が見られます。</p>")
        toc = "・".join(x for x in [f'<a href="#kfree">無料の室内の遊び場（{len(ks_free)}）</a>' if ks_free else "", f'<a href="#kpaid">有料の室内の遊び場（{len(ks_paid)}）</a>' if ks_paid else "",
                                     f'<a href="#kmall">モール・施設のキッズスペース（{n_ksp}）</a>' if n_ksp else "", f'<a href="#kshop">お店（{len(ks_sh)}）</a>' if ks_sh else ""] if x)
        path = "matome/kidsspace/"
        ch4, cld4 = crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), (h1, "")])
        body4 = f"""{ch4}
<article class="card"><h1>{E(h1)}</h1>
<details class="mlead" open><summary>この特集について</summary>{lead}</details>
<p class="small">目次：{toc}</p>
{f'<h2 id="kfree">無料で遊べる室内の遊び場・キッズスペース（{len(ks_free)}か所・区ごと）</h2><p>地区センターのプレイルーム、地域子育て支援拠点、こどもログハウス、モールの無料の遊び場などです。区を押すと開きます。</p>' + _ks_ward(ks_free) if ks_free else ''}
{f'<h2 id="kpaid">有料の室内の遊び場・キッズパーク（{len(ks_paid)}か所・区ごと）</h2><p>ボールプール・トランポリン・大きな遊具のあるキッズパークや、親と子のつどいの広場（1回100〜300円ほど）、屋内プールなどです。料金・対象年齢は名前を押して確かめてください。</p>' + _ks_ward(ks_paid) if ks_paid else ''}
{f'<h2 id="kmall">モール・駅・施設の中のキッズスペース・キッズコーナー（{n_ksp}か所・エリア別）</h2><p class="small">買い物や授乳のついでに寄れる所です。見たいエリアを押すと開きます。</p>' + sp_sec if n_ksp else ''}
{sh_html}
<div class="btns"><a class="btn main" href="/matome/rainy/">雨の日の屋内の遊び場（区ごと）</a><a class="btn" href="/area/">区ごとの施設・遊び場</a><a class="btn" href="/spot/">授乳室・おむつ替え</a><a class="btn" href="/matome/">ほかの特集</a></div>
{note}</article>"""
        n_pl = tot - len(ks_sh)  # 題名の数は施設だけにして、お店は別に書く（点検で、題名の数と見出しの合計が合わないと言われたため。2026年12月30日）
        title4 = f"横浜のキッズスペース・室内の遊び場 {n_pl}か所＋お店{len(ks_sh)}軒（無料・有料・区ごと）｜KidsTrip"
        desc4 = f"横浜市内のキッズスペース・キッズコーナー・室内の遊び場{tot - len(ks_sh)}か所とお店{len(ks_sh)}軒。無料のプレイルーム・子育て支援拠点{len(ks_free)}か所、有料のキッズパーク{len(ks_paid)}か所、モールのキッズスペース、お店を区・エリア別に。"
        urls4 = [(f"{SITE}event/{e['id']}/", e["t"]) for e in ks_free + ks_paid] + [(f"{SITE}spot/{sids[b['n']]}/", short(b["n"])) for a in ks_sp for b, _ in ks_sp[a]]
        ld4 = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "url": SITE + path, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld4,
               {"@context": "https://schema.org", "@type": "ItemList", "name": h1, "numberOfItems": len(urls4),
                "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": u, "name": n} for i, (u, n) in enumerate(urls4)]}]
        out.append((path, page(title4, desc4, path, body4, ld4, track_url=track_url, tpage=path)))
        MATOME_LINKS.append((path, h1))
        cards.append((path, h1, desc4, tot))
        MATOME_COUNT[path] = tot

    # 子連れランチ・キッズメニューのお店（2026年12月27日。お店の一覧はトップのタブの中にしかなく、「近く キッズメニュー」「子連れ ランチ」で入れるページがなかったため）
    WARD_RE = r"(鶴見|神奈川|西|中|南|港南|保土ケ谷|旭|磯子|金沢|港北|緑|青葉|都筑|戸塚|栄|泉|瀬谷)区"
    LF = [("キッズメニュー", r"キッズメニュー|お子様メニュー|お子さまメニュー|キッズセット|お子様ランチ|お子さまランチ"),
          ("離乳食メニュー", r"^離乳食$|離乳食が無料|特製の離乳食|^離乳食（|離乳食メニュー|離乳食の提供|ベビーフード"), ("離乳食の持ち込みOK", r"離乳食.{0,4}持ち込み|^持ち込みOK"), ("離乳食の温め", r"離乳食の温め|温めOK"),
          ("ミルクのお湯", r"^お湯|お湯あり|粉ミルク"), ("ベビーチェア", r"ベビーチェア|キッズチェア|お子さまシート|子ども用.{0,3}いす|子ども用食器"),
          ("お座敷・小上がり", r"お座敷|小上がり"), ("キッズスペース", r"キッズスペース|キッズルーム|キッズコーナー"),
          ("おむつ替え", r"おむつ交換台|おむつ替え"), ("ベビーカーOK", r"ベビーカー"), ("テイクアウト", r"テイクアウト")]
    lunch = {}
    for x in d.get("shops", []):
        tg = [t for t in (x.get("tags") or []) if not re.search(r"なし|記載なし|不可", t)]
        fl = [lab for lab, rx in LF if any(re.search(rx, t) for t in tg) or (lab == "キッズメニュー" and re.search(rx, x.get("k") or ""))]
        if not [f_ for f_ in fl if f_ not in ("テイクアウト", "ベビーカーOK")]:
            continue
        m = re.search(WARD_RE, x.get("ward") or "") or re.search(WARD_RE, x.get("k") or "") or re.search(WARD_RE, x.get("d") or "")
        w = (m.group(0) if m else "区を確かめていないお店")
        lunch.setdefault(w, []).append((x, fl))
    nl = sum(len(v) for v in lunch.values())
    if nl >= 30:
        wards_ = list(WARD_SLUG.keys())
        ks_ = sorted(lunch, key=lambda w: wards_.index(w) if w in wards_ else 99)
        cnt = {lab: sum(1 for v in lunch.values() for _, fl in v if lab in fl) for lab, _ in LF}
        _spn = {b["n"]: hash_id(b["n"]) for lst in d["baby"].values() for b in lst}
        def _li_l(x, fl):
            nm_ = f'<b>{E(x["n"])}</b>' + (f'（{E(x["gen"])}）' if x.get("gen") else "")
            if x["n"] in _spn:  # 同じ名前の施設ページ（授乳室・おむつ替え）があればそちらへ
                nm_ = f'<a href="/spot/{_spn[x["n"]]}/">{nm_}</a>'
            elif x.get("url", "").startswith("http"):
                nm_ = f'<a href="{E(x["url"])}" target="_blank" rel="noopener nofollow">{nm_}</a>'
            first = re.split(r"(?<=。)", x.get("k") or x.get("d") or "")[0][:70]
            return f'<li>{nm_}<div class="small">{"・".join(E(f_) for f_ in fl)}</div>' + (f'<div class="small">{E(first)}</div>' if first else "") + "</li>"
        sec_l = "".join(f'<details class="fold"><summary><h3 class="fsum">{E(w)}（{len(lunch[w])}軒）</h3></summary><ul class="links">'
                        + "".join(_li_l(x, fl) for x, fl in sorted(lunch[w], key=lambda t: (-len(t[1]), t[0]["n"]))) + "</ul></details>" for w in ks_)
        h1 = "横浜の子連れランチ・キッズメニューのお店（ベビーカーOK・離乳食持ち込み・お座敷・キッズスペース）区ごと"
        lead = (f"<p>横浜市内で、子ども連れで入りやすいお店を{nl}軒、区ごとにまとめました。キッズメニューがあるお店{cnt['キッズメニュー']}軒、ベビーカーで入れるお店{cnt['ベビーカーOK']}軒、お店が離乳食を出しているお店{cnt['離乳食メニュー']}軒、離乳食の持ち込みOK{cnt['離乳食の持ち込みOK']}軒、ベビーチェア{cnt['ベビーチェア']}軒、お座敷・小上がり{cnt['お座敷・小上がり']}軒、キッズスペース{cnt['キッズスペース']}軒、おむつ替え{cnt['おむつ替え']}軒です。</p>"
                "<p>お店の公式ページや、横浜市の子育て応援アプリ「パマトコ」のハマハグ協賛店舗のページなどに書いてあることから集めています。メニューや営業時間は変わることがあるので、行く前にお店の案内を見てください。アレルギーの情報は載せていません（各お店の最新の案内で確かめてください）。</p>")
        path = "matome/lunch/"
        ch5, cld5 = crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), (h1, "")])
        body5 = f"""{ch5}
<article class="card"><h1>{E(h1)}</h1>
<details class="mlead" open><summary>この特集について</summary>{lead}</details>
<h2>区ごとのお店（{nl}軒）</h2><p class="small">区を押すと開きます。設備の多いお店から並べています。店名を押すとお店の公式ページが開きます。</p>{sec_l}
<div class="btns"><a class="btn main" href="/#foodall">近くのごはん・おむつを地図で探す</a><a class="btn" href="/matome/kidsspace/">キッズスペース・室内の遊び場</a><a class="btn" href="/spot/">授乳室・おむつ替え</a><a class="btn" href="/matome/">ほかの特集</a></div>
{note}</article>"""
        title5 = f"横浜の子連れランチ {nl}軒｜ベビーカーOK・キッズメニュー・離乳食持ち込み・お座敷のお店｜KidsTrip"
        desc5 = f"横浜市内の子連れで入りやすいお店{nl}軒を区ごとに。ベビーカーOK{cnt['ベビーカーOK']}軒、キッズメニュー{cnt['キッズメニュー']}軒、離乳食メニュー{cnt['離乳食メニュー']}軒、離乳食の持ち込みOK{cnt['離乳食の持ち込みOK']}軒、ベビーチェア、お座敷・小上がり、キッズスペース、おむつ替えの有無も。"
        _li5 = []
        for w in ks_:
            for x, _ in lunch[w]:
                u = f"{SITE}spot/{_spn[x['n']]}/" if x["n"] in _spn else (x.get("url") if (x.get("url") or "").startswith("http") else "")
                _li5.append({"@type": "ListItem", "position": len(_li5) + 1, "name": x["n"], **({"url": u} if u else {})})
        ld5 = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "url": SITE + path, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld5,
               {"@context": "https://schema.org", "@type": "ItemList", "name": h1, "numberOfItems": len(_li5), "itemListElement": _li5}]
        out.append((path, page(title5, desc5, path, body5, ld5, track_url=track_url, tpage=path)))
        MATOME_LINKS.append((path, h1))
        cards.append((path, h1, desc5, nl))
        MATOME_COUNT[path] = nl

    # 離乳食が食べられるお店（2026年12月28日。「横浜 離乳食 提供あり」「離乳食 レストラン」の検索でKidsTripが出ず、離乳食のチェーンの情報がトップのタブの中にしかなかったため、利用者と決めた）
    if nl >= 30:
        def _first(x, n=90):
            return re.split(r"(?<=。)", x.get("k") or x.get("d") or "")[0][:n]
        def _nm(x):
            nm_ = f'<b>{E(x["n"])}</b>' + (f'（{E(x["gen"])}）' if x.get("gen") else "")
            if x["n"] in _spn: return f'<a href="/spot/{_spn[x["n"]]}/">{nm_}</a>'
            if (x.get("url") or "").startswith("http"): return f'<a href="{E(x["url"])}" target="_blank" rel="noopener nofollow">{nm_}</a>'
            return nm_
        rf_menu = [(w, x) for w in ks_ for x, fl in lunch[w] if "離乳食メニュー" in fl]
        rf_warm = {w: [x for x, fl in lunch[w] if "離乳食の温め" in fl] for w in ks_}
        rf_bring = {w: [x for x, fl in lunch[w] if "離乳食の持ち込みOK" in fl and "離乳食の温め" not in fl] for w in ks_}
        n_warm = sum(len(v) for v in rf_warm.values()); n_bring = sum(len(v) for v in rf_bring.values())
        ch_rf = [c for c in d.get("chains", []) if re.search(r"離乳食|ベビーフード", c["t"])]
        ch_give = [c for c in ch_rf if re.search(r"離乳食[^。]{0,20}(無料|円)|ベビーフード|離乳食が無料|離乳食（", c["t"]) and not re.search(r"離乳食[^。]{0,20}休止", c["t"])]
        ch_other = [c for c in ch_rf if c not in ch_give]
        def _chli(c):
            src_ = f'<a href="{E(c["url"])}" target="_blank" rel="noopener nofollow">{E(c["src"])}</a>' if c.get("url") else E(c["src"])
            return f'<li><b>{E(c["n"])}</b><div class="small">{E(c["t"].lstrip("🥣🥖 "))}</div><div class="small">情報元：{src_}</div></li>'
        mw_by = {}
        for a_, lst in d["baby"].items():
            if a_ == "hoji": continue
            k_ = sum(1 for b in lst if b.get("mw") is True)
            if k_: mw_by[a_] = (k_, len(lst))
        mw_tot = sum(v[0] for v in mw_by.values())
        mw_li = "".join(f'<li><a href="/spot/area/{a_}/#mw">{E(d["areas"].get(a_) or a_)}</a>（{k_}か所）</li>' if n_ >= 3 else f'<li>{E(d["areas"].get(a_) or a_)}（{k_}か所）</li>'
                        for a_, (k_, n_) in sorted(mw_by.items(), key=lambda t: -t[1][0]))
        def _fold(dct, ttl):
            return "".join(f'<details class="fold"><summary><h3 class="fsum">{E(w)}（{len(v)}軒）</h3></summary><ul class="links">'
                           + "".join(f'<li>{_nm(x)}<div class="small">{E(_first(x, 70))}</div></li>' for x in sorted(v, key=lambda x: x["n"])) + "</ul></details>" for w, v in dct.items() if v)
        h1r = "横浜で離乳食の提供があるお店・離乳食が無料のチェーンと、持ち込み・温めOKのお店"
        n_all = len(rf_menu) + n_warm + n_bring
        leadr = (f"<p>赤ちゃんと外食するときに、お店で離乳食を出してくれるか・持っていった離乳食を温めてくれるか・持ち込んでよいかを、横浜市内のお店と全国チェーンの公式の案内からまとめました。お店が離乳食を出している横浜市内のお店{len(rf_menu)}軒、離乳食・ベビーフードのあるチェーン{len(ch_give)}、温めてくれるお店{n_warm}軒、持ち込みOKのお店{n_bring}軒、離乳食を温められる電子レンジがある施設{mw_tot}か所です。</p>"
                 "<p>離乳食の中身・何か月向けか・無料かどうかは、お店やチェーンによって違い、変わることもあります。行く前にお店の最新の案内を見てください。アレルギーの情報は載せていません（各お店の最新の案内で確かめてください）。</p>")
        toc = '<p class="small">' + " ・ ".join(x for x in [f'<a href="#teikyo">離乳食を出すお店（{len(rf_menu)}）</a>', f'<a href="#chain">チェーン（{len(ch_give)}）</a>', f'<a href="#atatame">温めOK（{n_warm}）</a>', f'<a href="#mochikomi">持ち込みOK（{n_bring}）</a>', f'<a href="#renji">電子レンジがある施設（{mw_tot}）</a>'] if x) + "</p>"
        sec_menu = '<ul class="links">' + "".join(f'<li>{_nm(x)}（{E(w)}）<div class="small">{E(_first(x))}</div></li>' for w, x in rf_menu) + "</ul>"
        bodyr = f"""{crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), (h1r, "")])[0]}
<article class="card"><h1>{E(h1r)}</h1>
<details class="mlead" open><summary>この特集について</summary>{leadr}</details>
{toc}
<h2 id="teikyo">横浜市内で離乳食を出しているお店（{len(rf_menu)}軒）</h2>{sec_menu}
<h2 id="chain">離乳食・ベビーフードがあるチェーン店（{len(ch_give)}）</h2><p class="small">各チェーンの公式の案内から。横浜市内のどの店で出しているかは、各チェーンの店舗ページで確かめてください。</p><ul class="links">{"".join(_chli(c) for c in ch_give)}</ul>
{('<h3>離乳食の持ち込み・温めについて書いてあるチェーン</h3><ul class="links">' + "".join(_chli(c) for c in ch_other) + "</ul>") if ch_other else ""}
<h2 id="atatame">持っていった離乳食を温めてくれるお店（{n_warm}軒・区ごと）</h2><p class="small">区を押すと開きます。</p>{_fold(rf_warm, "温め")}
<h2 id="mochikomi">離乳食の持ち込みOKのお店（{n_bring}軒・区ごと）</h2><p class="small">温めについては書いていないお店です。温めてほしいときはお店に聞いてください。</p>{_fold(rf_bring, "持ち込み")}
<h2 id="renji">離乳食を温められる電子レンジがある施設（{mw_tot}か所）</h2><p class="small">モール・百貨店・公共施設などのベビー休憩室の電子レンジ。エリアを押すと、エリアのページの「電子レンジがある所」が開きます。</p><ul class="links">{mw_li}</ul>
<div class="btns"><a class="btn main" href="/matome/lunch/">子連れランチ・キッズメニュー</a><a class="btn" href="/#meal">月齢ごとの食事の目安</a><a class="btn" href="/spot/">授乳室・おむつ替え</a><a class="btn" href="/matome/">ほかの特集</a></div>
{note}</article>"""
        pathr = "matome/rinyushoku/"
        titler = f"横浜 離乳食の提供があるお店・無料のチェーン｜持ち込み・温めOK {n_all}軒｜KidsTrip"
        descr = f"横浜で赤ちゃんと外食するときに。離乳食を出しているお店{len(rf_menu)}軒と、離乳食が無料・ベビーフードのあるチェーン{len(ch_give)}、離乳食の温めOK{n_warm}軒・持ち込みOK{n_bring}軒、電子レンジがある施設{mw_tot}か所。"
        _lir = []
        for w, x in rf_menu:
            u = f"{SITE}spot/{_spn[x['n']]}/" if x["n"] in _spn else (x.get("url") if (x.get("url") or "").startswith("http") else "")
            _lir.append({"@type": "ListItem", "position": len(_lir) + 1, "name": x["n"], **({"url": u} if u else {})})
        for c in ch_give:
            _lir.append({"@type": "ListItem", "position": len(_lir) + 1, "name": c["n"], **({"url": c["url"]} if c.get("url") else {})})
        ldr = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": h1r, "url": SITE + pathr, "inLanguage": "ja", "dateModified": TODAY.isoformat()},
               crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), (h1r, "")])[1],
               {"@context": "https://schema.org", "@type": "ItemList", "name": h1r, "numberOfItems": len(_lir), "itemListElement": _lir}]
        out.append((pathr, page(titler, descr, pathr, bodyr, ldr, track_url=track_url, tpage=pathr)))
        MATOME_LINKS.append((pathr, h1r))
        cards.append((pathr, h1r, descr, n_all))
        MATOME_COUNT[pathr] = n_all

    # おむつを忘れたときに買える所（2026年12月24日、利用者と決めた。データの文に「おむつの自販機」「おむつが買える」などとある施設を自動で集める）
    OM_DIA = r"(紙?おむつ|紙?オムツ|おしりふき|ウェットシート)(?!交換|替え|がえ|用|台|の交換|を替|をかえ)"
    OM_BUY = r"自販機|自動販売機|販売|小分け|買え|売って|売り場|ばら売り"
    def _om_text(*parts):
        for t in parts:
            for seg in re.split(r"[。／\n]", t or ""):
                if re.search(OM_DIA, seg) and re.search(OM_BUY, seg) and not re.search(r"記載なし|なし|ない|ゴミ箱|ごみ箱|飲み物", seg):
                    for _ in range(3):
                        seg = re.sub(r"[（(][^（）()]*(利用者|公式|確認|ページ|パマトコ|画面|\d{4}年)[^（）()]*[）)]", "", seg)
                    seg = seg.strip()
                    while seg.count("（") > seg.count("）"): seg = seg[:seg.rindex("（")].rstrip()
                    return seg[:100]
        return ""
    DRUG = r"クリエイト|ドラッグ|薬局|ウエルシア|マツモトキヨシ|マツキヨ|ツルハ|サンドラッグ|スギ薬局|ココカラ|トモズ"
    om_sp, om_drug = {}, {}
    for area, lst in d["baby"].items():
        if area == "hoji":
            continue
        for b in lst:
            t = _om_text(b.get("where"), *(b.get("ex") or []), b.get("note"))
            if t:
                (om_drug if re.search(DRUG, b["n"]) else om_sp).setdefault(area, []).append((b, t))
    n_om = sum(len(v) for v in om_sp.values()); n_dr = sum(len(v) for v in om_drug.values())
    if n_om + n_dr >= 10:
        sids = {b["n"]: hash_id(b["n"]) for lst in d["baby"].values() for b in lst}
        _first = ["横浜駅", "みなとみらい", "新横浜", "新港", "関内", "山下公園", "八景島", "三溪園", "センター北", "トレッサ"]
        def _ord2(a, src):
            nm = d["areas"].get(a, "") or ""
            for i, k in enumerate(_first):
                if nm.startswith(k):
                    return (0, i, 0)
            return (2, 0, 0) if (a == "other" or nm.startswith("そのほか")) else (1, -len(src[a]), 0)
        def _li3(b, t):
            return f'<li><a href="/spot/{sids[b["n"]]}/"><b>{E(short(b["n"]))}</b></a>：{E(t)}</li>'
        sec = "".join(f'<h3>{E(d["areas"].get(a, "") or "そのほか")}（{len(om_sp[a])}か所）</h3><ul class="links">' + "".join(_li3(b, t) for b, t in om_sp[a]) + "</ul>"
                      for a in sorted(om_sp, key=lambda a: _ord2(a, om_sp)))
        dsec = "".join(f'<details class="fold"><summary><h3 class="fsum">{E(d["areas"].get(a, "") or "そのほか")}（{len(om_drug[a])}店）</h3></summary><ul class="links">' + "".join(_li3(b, t) for b, t in om_drug[a]) + "</ul></details>"
                       for a in sorted(om_drug, key=lambda a: _ord2(a, om_drug)))
        h1 = "おむつを忘れた！横浜でおむつ・おしりふきが買える所（自販機・売店・ドラッグストア）"
        lead = (f"<p>出かけた先でおむつが足りなくなったときのために、横浜市内で紙おむつ・おしりふきが買える所を{n_om + n_dr}か所まとめました。モール・動物園・区役所などの、授乳室の近くにあるおむつの自販機や、館内の売店・小分けパックを売っているお店が{n_om}か所、おむつ替えの台があるドラッグストアが{n_dr}店です。</p>"
                "<p>施設やお店の公式ページ、横浜市の子育て応援アプリ「パマトコ」の掲載、利用者から教えてもらった情報をもとにしています。自販機は売り切れや入れ替えもあるので、心配なときは予備を1〜2枚持っていくと安心です。</p>")
        path = "matome/omutsu/"
        ch4, cld4 = crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), ("おむつが買える所", "")])
        body4 = f"""{ch4}
<article class="card"><h1>{E(h1)}</h1>
<details class="mlead" open><summary>この特集について</summary>{lead}</details>
<h2>授乳室の近くの自販機・館内の売店で買える所（{n_om}か所）</h2>{sec}
{f'<h2>おむつが買えるドラッグストア（{n_dr}店・エリア別）</h2><p class="small">見たいエリアを押すと開きます。</p>' + dsec if dsec else ''}
<p class="small">ほかにもおむつが買える所を知っていたら、<a href="/contact/">お問い合わせ</a>から教えてください。</p>
<div class="btns"><a class="btn main" href="/spot/">授乳室・おむつ替えのある施設</a><a class="btn" href="/eki/">駅のおむつ替え</a><a class="btn" href="/matome/">ほかの特集</a></div>
{note}</article>"""
        title4 = f"おむつを忘れたら｜横浜でおむつ・おしりふきが買える所{n_om + n_dr}か所（自販機・売店）｜KidsTrip"
        desc4 = f"横浜でおむつを忘れたときに。紙おむつ・おしりふきの自販機や売店がある施設{n_om}か所と、おむつ替えの台があるドラッグストア{n_dr}店をエリア別に。授乳室の近くで買える所も。"
        urls4 = [(f"{SITE}spot/{sids[b['n']]}/", short(b["n"])) for src in (om_sp, om_drug) for a in src for b, _ in src[a]]
        ld4 = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "url": SITE + path, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld4,
               {"@context": "https://schema.org", "@type": "ItemList", "name": h1, "numberOfItems": len(urls4),
                "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": u, "name": n} for i, (u, n) in enumerate(urls4)]}]
        out.append((path, page(title4, desc4, path, body4, ld4, track_url=track_url, tpage=path)))
        MATOME_LINKS.append((path, h1))
        cards.append((path, h1, desc4, n_om + n_dr))
        MATOME_COUNT[path] = n_om + n_dr

    # お宮参り・七五三の神社・お寺（2027年1月1日、利用者と決めた。祖父母が泊まりに来るときのホテル選びとつなぐ）
    if SHRINES:
        slug = "omiyamairi"; path = f"matome/{slug}/"
        h1 = "横浜のお宮参り・七五三の神社・お寺（ご祈祷・初穂料・近くの授乳室とホテル）"
        ch5, cld5 = crumbs([("トップ", "/"), ("特集・まとめ", "/matome/"), (h1, "")])
        sp5 = d["extra"]["sp"]; sids5 = d.get("_spot_ids") or {}; byn = d.get("_spot_by_name") or {}
        hotels = [(n, sp5[n]["geo"]) for n, b in byn.items() if b.get("stay") and sp5.get(n, {}).get("geo")]
        babies = [(n, sp5[n]["geo"]) for n, b in byn.items() if (b.get("d") is True or b.get("f") is True) and sp5.get(n, {}).get("geo") and not b.get("stay")]
        KO = re.compile(r"個室|お座敷|座敷|小上がり|掘りごたつ")
        shops5 = [x for x in d["shops"] if x.get("g") and KO.search(" ".join(x.get("tags") or []) + " " + (x.get("k") or ""))]
        row = lambda k, v: f'<tr><th>{k}</th><td>{E(v)}</td></tr>' if v else ""
        def _stay_marks(st):
            ok = lambda v: bool(v) and not str(v).startswith("公式ページに記載なし") and not str(v).startswith("客室になし")
            m = [lab for k, lab in (("bed", "ベビーベッド"), ("soine", "添い寝"), ("mw", "電子レンジ")) if ok((st or {}).get(k))]
            return ("・" + "・".join(m) + "あり") if m else ""
        parts, toc = [], []
        for x in sorted(SHRINES, key=lambda x: x["kind"] != "神社"):
            g = x["g"]; sid = shrine_id(x)
            toc.append(f'<a href="#{sid}">{E(x["n"])}</a>（{E(x["ward"])}）')
            ht = sorted((_geo_m(g, hg), n) for n, hg in hotels)[:3]
            bb = sorted((_geo_m(g, bg), n) for n, bg in babies)
            bb = [t for t in bb if t[0] <= 1000][:4]
            fo = sorted((_geo_m(g, f["g"]), f["n"]) for f in shops5)
            fo = [t for t in fo if t[0] <= 1500][:3]
            lk = lambda n: f'<a href="/spot/{sids5[n]}/">{E(short(n))}</a>' if n in sids5 else E(short(n))
            parts.append(f"""<section class="card" id="{sid}"><h2>{E(x["n"])}（{E(x["ward"])}・{E(x["kind"])}）</h2>
<table class="info">{row("場所", x.get("addr"))}{row("お宮参り", x.get("miya"))}{row("七五三", x.get("shichi"))}{row("待合室・授乳", x.get("wait"))}{row("駐車場", x.get("park"))}{row("衣装・写真", x.get("photo"))}</table>
{f'<p class="tip">💡 {E(x["note"])}</p>' if x.get("note") else ""}
{('<p><b>🛏 祖父母が泊まるホテル（近い順）</b>：' + "・".join(f'{lk(n)}（{_dist_txt(m)}{_stay_marks(byn[n].get("stay"))}）' for m, n in ht) + '。<a href="/stay/">ほかのホテルとくらべる</a></p>') if ht else ""}
{('<p><b>🚼 近くの授乳室・おむつ替え</b>：' + "・".join(f'{lk(n)}（{_dist_txt(m)}）' for m, n in bb) + '</p>') if bb else ""}
{('<p><b>🍽 個室・お座敷のあるお店（会食に）</b>：' + "・".join(f'{E(n)}（{_dist_txt(m)}）' for m, n in fo) + '</p>') if fo else ""}
<p class="small">情報の時点：{E(x["asof"])}　出典：{E(x["src"])}</p>
<div class="btns"><a class="btn main" data-act="official" href="{E(x["url"])}" target="_blank" rel="noopener">公式ページで確認</a></div></section>""")
        n5 = len(SHRINES)
        body5 = f"""{ch5}
<article class="card"><h1>{E(h1)}</h1>
<details class="mlead" open><summary>この特集について</summary><p>横浜市内の神社・お寺{n5}か所の、お宮参り（初宮詣）と七五三のご祈祷の受付時間・初穂料・予約を、それぞれの公式ページで確かめてまとめました。近くの授乳室・おむつ替えと、実家のおじいちゃん・おばあちゃんが泊まれるホテル（ベビーベッド・添い寝など）も一緒に出しています。公式ページに書いていないことは「公式ページに記載なし」としています。初穂料や受付は変わることがあるので、行く前に各公式ページで確かめてください。</p></details>
<div class="btns"><a class="btn main" href="/stay/">子連れで泊まるホテルの一覧</a><a class="btn" href="/spot/">授乳室・おむつ替え</a><a class="btn" href="/matome/">ほかの特集</a></div>
<p>{"・".join(toc)}</p></article>
{"".join(parts)}
<article class="card"><h2>祖父母が泊まりに来るなら</h2><p>お宮参り・七五三で実家の家族が泊まりに来るときは、神社の近くか、乗り換えなしで行けるホテルが楽です。横浜市内のホテル{sum(1 for b in byn.values() if b.get("stay"))}か所のベビーベッド・ベッドガード・添い寝の料金・電子レンジを、公式ページで確かめて<a href="/stay/">子連れで泊まるホテルの一覧</a>にまとめています。各ホテルのページには、近くのお宮参り・七五三の神社と授乳室も出ています。</p><div class="btns"><a class="btn main" href="/stay/">🛏 子連れで泊まるホテルの一覧</a></div></article>
<article class="card">{note}<p class="small">載っていない神社・お寺や、間違いに気づいたら<a href="/contact/">お問い合わせ</a>から教えてください。</p></article>"""
        title5 = f"横浜のお宮参り・七五三の神社・お寺{n5}か所｜初穂料・予約・近くの授乳室とホテル｜KidsTrip"
        desc5 = f"横浜市内の神社・お寺{n5}か所のお宮参り（初宮詣）・七五三のご祈祷の受付時間・初穂料・予約を公式ページで確かめて一覧に。近くの授乳室・おむつ替え、祖父母が泊まれるホテル、会食のお店も。"
        ld5 = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "url": SITE + path, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld5,
               {"@context": "https://schema.org", "@type": "ItemList", "name": h1, "numberOfItems": n5,
                "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}{path}#{shrine_id(x)}", "name": x["n"]} for i, x in enumerate(SHRINES)]}]
        out.append((path, page(title5, desc5, path, body5, ld5, track_url=track_url, tpage=path)))
        MATOME_LINKS.append((path, h1))
        cards.append((path, h1, desc5, n5))
        MATOME_COUNT[path] = n5

    # 入口 /matome/
    ch, cld = crumbs([("トップ", "/"), ("特集・まとめ", "")])
    lis = "".join(f'<li><a href="/{p_}"><b>{E(h)}</b></a>（{n}件）<div class="small">{E(ds)}</div></li>' for p_, h, ds, n in cards)
    body = f"""{ch}
<article class="card"><h1>横浜の子連れおでかけ 特集・まとめ</h1>
<p>KidsTripに載せている横浜市内の親子向けイベントを、テーマごとにまとめた特集です。今日のイベント、今週末のイベント、クリスマス、雨の日、無料、赤ちゃんと行けるものなど。どの特集も毎日の更新に合わせて自動で作り直すので、いつ開いてもこれから開かれるものだけが並びます。</p>
<p>日にち・区・無料かどうかなどで自由に絞り込むときは<a href="/">トップの一覧</a>、いつでも行ける施設・公園は<a href="/area/">区ごとの施設・遊び場</a>からどうぞ。</p>
<h2>特集の一覧</h2><ul class="links">{lis}<li><a href="/stay/"><b>横浜の子連れで泊まるホテル（ベビーベッド・ベッドガード・添い寝）</b></a>（{sum(1 for b in (d.get("_spot_by_name") or {}).values() if b.get("stay"))}か所）<div class="small">観光・帰省、お宮参りや七五三で祖父母が泊まりに来るときのホテル選びに。</div></li></ul>
<h2>エリアごとの授乳室・おむつ替え</h2><p>{spot_area_links()}</p>
{note}</article>"""
    out.append(("matome/", page("横浜の子連れおでかけ 特集・まとめ｜KidsTrip", "横浜の親子向けイベントをテーマ別に。今日・今週末のイベント、クリスマス、雨の日、無料、赤ちゃんと行けるイベントなど。毎日更新。", "matome/", body,
                                [{"@context": "https://schema.org", "@type": "CollectionPage", "name": "横浜の子連れおでかけ 特集・まとめ", "url": SITE + "matome/", "inLanguage": "ja"}, cld,
                                 {"@context": "https://schema.org", "@type": "ItemList", "name": "特集・まとめ", "numberOfItems": len(cards),
                                  "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": SITE + c[0], "name": c[1]} for i, c in enumerate(cards)]}],
                                track_url=track_url, tpage="matome/")))
    return out


EKI_LINES = [
    ("JR東日本", ["JR"], [
        ("京浜東北線・根岸線", "鶴見 新子安 東神奈川 横浜 桜木町 関内 石川町 山手 根岸 磯子 新杉田 洋光台 港南台 本郷台"),
        ("横浜線", "大口 菊名 新横浜 小机 鴨居 中山 十日市場 長津田"),
        ("横須賀線", "保土ケ谷 東戸塚 戸塚"),
        ("鶴見線", "国道 鶴見小野 弁天橋 浅野 安善 新芝浦 海芝浦")]),
    ("JR東海（新幹線）", ["JR東海 "], [("東海道新幹線", "新横浜")]),
    ("京急", ["京急 ", ""], [("京急本線・逗子線", "生麦 京急鶴見 花月総持寺 鶴見市場 京急新子安 子安 神奈川新町 京急東神奈川 神奈川 横浜 戸部 日ノ出町 黄金町 南太田 井土ヶ谷 弘明寺 上大岡 屏風浦 杉田 京急富岡 能見台 金沢文庫 金沢八景 六浦")]),
    ("相鉄", ["相鉄線 "], [
        ("相鉄本線", "横浜 平沼橋 西横浜 天王町 星川 和田町 上星川 西谷 鶴ケ峰 二俣川 希望ケ丘 三ツ境 瀬谷"),
        ("いずみ野線", "南万騎が原 緑園都市 弥生台 いずみ野 いずみ中央 ゆめが丘"),
        ("新横浜線", "羽沢横浜国大 新横浜")]),
    ("東急", ["東急 ", "東急東横線・みなとみらい線 "], [
        ("東横線", "横浜 反町 東白楽 白楽 妙蓮寺 菊名 大倉山 綱島 日吉"),
        ("新横浜線", "新横浜 新綱島"),
        ("田園都市線", "たまプラーザ あざみ野 江田 市が尾 藤が丘 青葉台 田奈 長津田"),
        ("こどもの国線", "恩田 こどもの国")]),
    ("市営地下鉄", ["市営地下鉄 ", "市営地下鉄ブルーライン "], [
        ("ブルーライン", "あざみ野 中川 センター北 センター南 仲町台 新羽 北新横浜 新横浜 岸根公園 片倉町 三ッ沢上町 三ッ沢下町 横浜 高島町 桜木町 関内 伊勢佐木長者町 阪東橋 吉野町 蒔田 弘明寺 上大岡 港南中央 上永谷 下永谷 舞岡 戸塚 踊場 中田 立場 下飯田"),
        ("グリーンライン", "中山 川和町 都筑ふれあいの丘 センター南 センター北 北山田 東山田 高田 日吉本町 日吉")]),
    ("みなとみらい線", ["みなとみらい線 ", "東急東横線・みなとみらい線 "], [("みなとみらい線", "横浜 新高島 みなとみらい 馬車道 日本大通り 元町・中華街")]),
    ("シーサイドライン", ["シーサイドライン "], [("シーサイドライン", "新杉田 南部市場 鳥浜 並木北 並木中央 幸浦 産業振興センター 福浦 市大医学部 八景島 海の公園柴口 海の公園南口 野島公園 金沢八景")]),
]


STATION_NAV = []


def eki_station_pages(d, spots, spot_ids, track_url):
    """駅ごとのページ（/eki/ID/）：駅から歩いて約10分（直線800m）の授乳室・おむつ替え、キッズスペース・遊び場、子連れランチのお店、これからのイベント。
    2026年12月27日、利用者と決めた（「○○駅 授乳室」「○○駅 キッズスペース」のような駅名の検索の入口を作るため）。中身が少ない駅は作らない。"""
    import math
    STATION_NAV.clear()
    def dist(a, b):
        dy = (a[0] - b[0]) * 111000; dx = (a[1] - b[1]) * 111000 * math.cos(math.radians(a[0]))
        return math.hypot(dx, dy)
    wmin = lambda m: max(1, round(m * 1.3 / 70))
    sp = d["extra"]["sp"]; evx = d["extra"]["ev"]
    names, seen = [], set()
    for _, _, lines in EKI_LINES:
        for _, sts in lines:
            for st in sts.split():
                if st not in seen:
                    seen.add(st); names.append(st)
    def st_geo(st):
        gs = [sp[n]["geo"] for n in spots if sp.get(n, {}).get("geo") and re.search(rf"(^|[ ・　]){re.escape(st)}駅", n.replace("冨", "富"))]
        if not gs: return None
        return [sum(g[0] for g in gs) / len(gs), sum(g[1] for g in gs) / len(gs)]
    today = TODAY
    def upcoming(e):
        for x in e.get("days") or []:
            m = re.match(r"(\d+)/(\d+)", x)
            if not m: continue
            mo, dd = int(m.group(1)), int(m.group(2))
            y = today.year + (1 if mo < today.month - 3 else 0)
            try:
                if datetime.date(y, mo, dd) >= today: return True
            except ValueError: pass
        return False
    LF2 = [("キッズメニュー", r"キッズメニュー|お子様メニュー|お子さまメニュー|キッズセット"), ("離乳食持ち込みOK", r"離乳食.{0,4}持ち込み|^持ち込みOK"),
           ("お湯", r"^お湯|お湯あり"), ("ベビーチェア", r"ベビーチェア|キッズチェア|お子さまシート"), ("お座敷", r"お座敷|小上がり"),
           ("キッズスペース", r"キッズスペース|キッズルーム|キッズコーナー"), ("おむつ替え", r"おむつ交換台|おむつ替え")]
    out, made = [], []
    for st in names:
        g = st_geo(st)
        if not g: continue
        R = 800
        bab = sorted([(dist(g, sp[n]["geo"]), n) for n in spots if sp.get(n, {}).get("geo") and (spots[n][0].get("d") is True or spots[n][0].get("f") is True) and dist(g, sp[n]["geo"]) <= R])
        plays = sorted([(dist(g, evx[e["id"]]["geo"]), e) for e in d["events"] if e.get("kind") == "ongoing" and (e.get("freeplay") or e.get("paidplay")) and evx.get(e["id"], {}).get("geo") and dist(g, evx[e["id"]]["geo"]) <= R], key=lambda t: t[0])
        shops = []
        for x in d.get("shops", []):
            if not x.get("g"): continue
            dm = dist(g, x["g"])
            if dm > R: continue
            tg = [t for t in (x.get("tags") or []) if not re.search(r"なし|記載なし|不可", t)]
            fl = [lab for lab, rx in LF2 if any(re.search(rx, t) for t in tg)]
            if fl: shops.append((dm, x, fl))
        shops.sort(key=lambda t: t[0])
        evs = sorted([(dist(g, evx[e["id"]]["geo"]), e) for e in d["events"] if e.get("kind") == "limited" and evx.get(e["id"], {}).get("geo") and dist(g, evx[e["id"]]["geo"]) <= R and upcoming(e)], key=lambda t: t[0])
        if len(bab) < 5 or (len(plays) + len(shops)) < 2:
            continue
        sid = hash_id("駅:" + st); path = f"eki/{sid}/"
        nf = sum(1 for _, n in bab if spots[n][0].get("f") is True); nw = sum(1 for _, n in bab if spots[n][0].get("w") is True); nmw = sum(1 for _, n in bab if spots[n][0].get("mw") is True)
        def bli(dm, n):
            b = spots[n][0]
            tags = [t for t, ok in (("授乳室", b.get("f")), ("おむつ替え", b.get("d")), ("お湯", b.get("w")), ("電子レンジ", b.get("mw"))) if ok is True]
            wh = re.sub(r"（[^）]*(公式|確認|利用者|パマトコ)[^）]*）", "", b.get("where") or "")[:80]
            return (f'<li><a href="/spot/{spot_ids[n]}/"><b>{E(short(n))}</b></a>（歩いて約{wmin(dm)}分）<div class="small">{"・".join(tags)}' + (f'：{E(wh)}' if wh and not wh.startswith("公式ページに記載なし") else "") + "</div></li>")
        sec = f'<h2 id="baby">{E(st)}駅の近くの授乳室・おむつ替え（{len(bab)}か所）</h2><p class="small">授乳室{nf}か所・ミルクのお湯{nw}か所・電子レンジ{nmw}か所。近い順。</p><ul class="links">' + "".join(bli(dm, n) for dm, n in bab[:30]) + "</ul>"
        if len(bab) > 30: sec += f'<p class="small">ほかに{len(bab) - 30}か所あります。</p>'
        if plays:
            sec += (f'<h2 id="play">{E(st)}駅の近くのキッズスペース・遊び場（{len(plays)}か所）</h2><ul class="links">'
                    + "".join(f'<li><a href="/event/{e["id"]}/"><b>{E(e["t"])}</b></a>（歩いて約{wmin(dm)}分・{"無料" if e.get("price") == "free" else "有料"}）<div class="small">{E(str(e.get("time", ""))[:50])}</div></li>' for dm, e in plays[:15]) + "</ul>")
        if shops:
            sec += (f'<h2 id="lunch">{E(st)}駅の近くの子連れランチ・キッズメニューのお店（{len(shops)}軒）</h2><ul class="links">'
                    + "".join(f'<li><b>{E(x["n"])}</b>' + (f'（{E(x["gen"])}）' if x.get("gen") else "") + f'（歩いて約{wmin(dm)}分）<div class="small">{"・".join(fl)}</div></li>' for dm, x, fl in shops[:20]) + "</ul>")
        if evs:
            sec += (f'<h2 id="event">{E(st)}駅の近くでこれから開かれる親子イベント（{len(evs)}件）</h2><ul class="links">'
                    + "".join(f'<li><a href="/event/{e["id"]}/"><b>{E(e["t"])}</b></a><div class="small">{E(when_text(e)[:40])}・歩いて約{wmin(dm)}分</div></li>' for dm, e in evs[:12]) + "</ul>")
        toc = "・".join(x for x in [f'<a href="#baby">授乳室・おむつ替え（{len(bab)}）</a>', f'<a href="#play">キッズスペース・遊び場（{len(plays)}）</a>' if plays else "",
                                     f'<a href="#lunch">子連れランチ（{len(shops)}）</a>' if shops else "", f'<a href="#event">イベント（{len(evs)}）</a>' if evs else ""] if x)
        ch, cld = crumbs([("トップ", "/"), ("駅のおむつ替え一覧", "/eki/"), (f"{st}駅", "")])
        h1 = f"{st}駅の近くの授乳室・おむつ替え・キッズスペース・子連れランチ"
        body = f"""{ch}
<article class="card"><h1>{E(h1)}</h1>
<p>{E(st)}駅から歩いて約10分（直線で800mまで）の、授乳室・おむつ替えのある施設{len(bab)}か所、キッズスペース・遊び場{len(plays)}か所、キッズメニューや離乳食の持ち込みができるお店{len(shops)}軒、これから開かれる親子イベント{len(evs)}件をまとめました。歩く時間は直線の距離からのめやすです。</p>
<p class="small">目次：{toc}</p>
{sec}
<p class="small">設備やメニューは変わることがあるので、出かける前に各施設・お店の案内も見てください。間違いに気づいたら<a href="/contact/">お問い合わせ</a>から教えてください。</p>
<div class="btns"><a class="btn main" href="/eki/">ほかの駅</a><a class="btn" href="/spot/">エリアごとの授乳室</a><a class="btn" href="/matome/kidsspace/">キッズスペース</a><a class="btn" href="/matome/lunch/">子連れランチ</a></div></article>"""
        title = f"{st}駅の授乳室・おむつ替え・キッズスペース・子連れランチ（歩いて10分）｜KidsTrip"
        desc = f"{st}駅の近くの授乳室・おむつ替え（オムツ替え）{len(bab)}か所、キッズスペース・遊び場{len(plays)}か所、キッズメニューのある子連れランチ{len(shops)}軒、親子イベント{len(evs)}件。何階のどこか・お湯・電子レンジも。"
        _it = [(f"{SITE}spot/{spot_ids[n]}/", short(n)) for _, n in bab[:30]] + [(f"{SITE}event/{e['id']}/", e["t"]) for _, e in plays[:15]]
        ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "url": SITE + path, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld,
              {"@context": "https://schema.org", "@type": "ItemList", "name": f"{st}駅の近くの授乳室・おむつ替え・遊び場", "numberOfItems": len(_it),
               "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": u, "name": n} for i, (u, n) in enumerate(_it)]}]
        out.append((path, page(title, desc, path, body, ld, track_url=track_url, tpage=path)))
        made.append((st, path, len(bab)))
    if made:
        STATION_NAV.append(f'<h2 id="stations">駅ごとのページ（授乳室・キッズスペース・子連れランチ・{len(made)}駅）</h2><p class="small">駅から歩いて約10分の所をまとめたページです。</p><p>'
                           + "・".join(f'<a href="/{p_}">{E(st)}</a>' for st, p_, _ in made) + "</p>"
                           + f'<p class="small">駅ごとの案内は、駅から歩いて約10分以内に授乳室・おむつ替えが5か所以上あり、遊び場か子連れで入りやすいお店もある{len(made)}駅だけ作っています（上の表の{len(names)}駅のうち、まわりの施設が少ない駅は表だけ）。</p>')
        STATION_NAV.append(len(made))
    return out


def eki_page(d, spots, spot_ids, track_url):
    """駅のおむつ替え一覧（/eki/）。BABY の駅の項目を、会社・路線ごとに駅の順に並べる"""
    names = list(spots.keys())
    def norm(x): return x.replace("冨", "富")
    def find(prefixes, st):
        hit = []
        for n in names:
            for pf in prefixes:
                if not n.startswith(pf): continue
                rest = norm(n[len(pf):])
                if pf == "" and not rest.startswith("京急"): continue
                if rest.startswith(norm(st) + "駅") and n not in hit:
                    hit.append(n)
        if not hit and st == "日吉本町":
            hit = [n for n in names if "日吉本町駅" in n]
        return hit
    def cell(b):
        dv = b.get("d"); w = b.get("where", "")
        if "トイレなし" in w: return '<td class="n">×<br><span class="small">トイレなし</span></td>'
        txt = "○" if dv is True else "×" if dv is False else "？"
        cls = "y" if dv is True else "n" if dv is False else "u"
        sub = "改札外" if "改札外だけ" in w or "改札外のトイレ" in w else "改札内・外" if "改札内・改札外" in w else ""
        return f'<td class="{cls}">{txt}' + (f'<br><span class="small">{sub}</span>' if sub else "") + "</td>"
    secs = []; seen = set(); total = 0; yes = 0; listed = []
    for co, pfs, lines in EKI_LINES:
        rows = []
        for ln, sts in lines:
            r = []
            for st in sts.split():
                hs = find(pfs, st)
                if not hs:
                    r.append(f'<tr><th scope="row">{E(st)}</th><td class="u">？</td><td class="small">まだ調べていない</td></tr>'); continue
                for n in hs:
                    b, _ = spots[n]
                    key = (co, ln, n)
                    if key in seen: continue
                    if not any(k[2] == n for k in seen): total += 1; yes += b.get("d") is True
                    seen.add(key)
                    suf = n.split("駅", 1)[1] if "駅" in n else ""
                    suf = re.sub(r"^・[^駅]*駅", "", suf).strip().lstrip("の")
                    label = st + ((suf if suf.startswith("（") else " " + suf) if suf else "")
                    memo = re.sub(r"（くわしい場所は[^）]*）", "", b.get("where", ""))[:60]
                    r.append(f'<tr><th scope="row"><a href="/spot/{spot_ids[n]}/">{E(label)}</a></th>{cell(b)}<td class="small">{E(memo)}</td></tr>')
                    if n not in listed: listed.append(n)
            if r: rows.append(f'<h3>{E(ln)}</h3><table class="bm"><thead><tr><th>駅</th><th>おむつ替え</th><th>場所・メモ</th></tr></thead><tbody>{"".join(r)}</tbody></table>')
        secs.append(f'<details class="fold"><summary><h2 class="fsum">{E(co)}</h2></summary>' + "".join(rows) + "</details>")
    ch, cld = crumbs([("トップ", "/"), ("授乳室・おむつ替えのある施設", "/spot/"), ("駅のおむつ替え一覧", "")])
    body = f"""{ch}
<article class="card"><h1>横浜市内の駅のおむつ替え一覧（路線別）</h1>
<p>横浜市内の駅のトイレに、おむつ替えの台（ベビーベッド・ベビーシート）があるかを、路線ごとに駅の順に並べました。○はおむつ替えができる駅、×はできない駅（駅にトイレがない駅も）、？は情報が分かれている・確かめられていない駅です。特に書いていなければ、おむつ替えの台は改札の中のトイレにあります。駅の名前を押すと、エレベーターの場所や、近くの授乳室・ごはんが見られます。</p>
<p>出典は、交通エコロジー・モビリティ財団の「らくらくおでかけネット」と、各鉄道会社の公式ページ（京急の設備一覧・相鉄の駅のページ・JR東日本のベビー休憩室の一覧など）です。設備は工事などで変わることがあるので、出かける前に駅や各社のページでも確かめてください。</p>
<div class="btns"><a class="btn main" href="/spot/">授乳室のある施設の一覧</a><a class="btn" href="/#foodall">近くのおむつ替えを地図で探す</a></div>
<p class="small">見たい鉄道会社を押すと開きます。</p>
{"".join(secs)}
{STATION_NAV[0] if STATION_NAV else ""}
<p class="small">間違いに気づいたら<a href="/contact/">お問い合わせ</a>から教えてください。</p></article>"""
    title = (f"横浜市内の駅のおむつ替え一覧（路線別{total}駅・駅ごとの案内{STATION_NAV[1]}駅）｜KidsTrip" if STATION_NAV else f"横浜市内の駅のおむつ替え一覧（路線別・{total}駅）｜KidsTrip")
    desc = f"横浜市内の駅{total}か所のトイレにおむつ替えの台があるかを、JR・京急・相鉄・東急・市営地下鉄・みなとみらい線・シーサイドラインの路線ごとに。トイレがない駅、改札の外にある駅も。"
    return [("eki/", page(title, desc, "eki/", body, [{"@context": "https://schema.org", "@type": "CollectionPage", "name": "横浜市内の駅のおむつ替え一覧", "url": SITE + "eki/", "inLanguage": "ja"}, cld,
        {"@context": "https://schema.org", "@type": "ItemList", "name": "横浜市内の駅のおむつ替え一覧", "numberOfItems": len(listed),
         "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}spot/{spot_ids[n]}/", "name": n} for i, n in enumerate(listed)]}], track_url=track_url, tpage="eki/"))]


def index_pages(d, spots, spot_ids, track_url, form_url):
    """一覧ページ：/event/（日にちのあるイベント）・/spot/（赤ちゃん設備のある施設）・/contact/（お問い合わせ）"""
    out = []
    lim = sorted([e for e in d["events"] if e.get("kind") == "limited" and e.get("days")], key=lambda e: (iso(e["days"][0]), e.get("start") or 0, e["t"]))
    # 月ごとに分ける：/event/ は月のページへの入口と直近のイベント、/event/YYYY-MM/ にその月から始まるもの全部（1ページを軽くするため。点検の指摘、2026年12月23日）
    months = []
    for e in lim:
        dt0 = iso(e["days"][0]); key = dt0.strftime("%Y-%m"); mo = dt0.strftime("%Y年%-m月")
        if not months or months[-1][0] != key: months.append((key, mo, []))
        months[-1][2].append(e)
    thin_ev = d.get("_thin", {}).get("event", set())
    def eli(e): return f'<li><a href="/event/{e["id"]}/">{E(e["t"])}</a>（{E(when_text(e)[:30])}・{E(e.get("ward", ""))}）</li>'
    mnav = '<ul class="links">' + "".join(f'<li><a href="/event/{k}/"><b>{mo}から始まるイベント</b></a>（{len(xs)}件）</li>' for k, mo, xs in months) + "</ul>"
    for i, (k, mo, xs) in enumerate(months):
        path = f"event/{k}/"
        ch, cld = crumbs([("トップ", "/"), ("イベント一覧", "/event/"), (mo, "")])
        prv = f'<a class="btn" href="/event/{months[i-1][0]}/">← {months[i-1][1]}</a>' if i else ""
        nxt = f'<a class="btn" href="/event/{months[i+1][0]}/">{months[i+1][1]} →</a>' if i + 1 < len(months) else ""
        body = f"""{ch}
<article class="card"><h1>横浜の子連れイベント {mo}（{len(xs)}件）</h1>
<p>横浜市内で{mo}に始まる、0歳〜小学生の親子向けイベント{len(xs)}件を、日にちの順に並べました。名前を押すと、日にち・時間・料金・予約・雨の日の扱いと、近くの授乳室・ごはんが見られます。日にち・区・無料かどうかで絞り込むときは<a href="/">トップの一覧</a>から。</p>
<div class="btns"><a class="btn main" href="/">日にち・区で絞り込む</a><a class="btn" href="/event/">ほかの月</a>{prv}{nxt}</div>
<h2>{mo}から始まるイベント（{len(xs)}件）</h2><ul class="links">{"".join(eli(e) for e in xs)}</ul>
<h2>ほかの月のイベント</h2>{mnav}
<p class="small">内容は変わることがあるので、出かける前に必ず各イベントの公式ページで確かめてください。</p></article>"""
        items = [{"@type": "ListItem", "position": j + 1, "url": f"{SITE}event/{e['id']}/", "name": e["t"]} for j, e in enumerate([e for e in xs if e["id"] not in thin_ev])]
        out.append((path, page(f"横浜の子連れイベント {mo}（{len(xs)}件・日にち順）｜KidsTrip", f"横浜市内で{mo}に始まる0歳〜小学生の親子向けイベント{len(xs)}件を日にち順に。区のおはなし会や無料の工作、モール・ホールの催しなど。",
                               path, body, [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"横浜の子連れイベント {mo}", "url": SITE + path, "inLanguage": "ja"}, cld,
                                            {"@context": "https://schema.org", "@type": "ItemList", "name": f"横浜の子連れイベント {mo}", "numberOfItems": len(items), "itemListElement": items}],
                               track_url=track_url, tpage=path)))
    # 過ぎた月のページは、イベント一覧へ移す案内にする（noindex）
    cur = {k for k, _, _ in months}
    for dd in glob.glob(os.path.join(ROOT, "event", "[0-9][0-9][0-9][0-9]-[0-9][0-9]")):
        if os.path.basename(dd) not in cur:
            to = SITE + "event/"
            open(os.path.join(dd, "index.html"), "w", encoding="utf-8").write(f'<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="robots" content="noindex"><link rel="canonical" href="{to}"><meta http-equiv="refresh" content="0; url={to}"><title>イベント一覧に移動しました｜KidsTrip</title></head><body><p><a href="{to}">イベント一覧に移動しました</a></p></body></html>')
    soon = [e for e in lim if iso(e["days"][0]) <= TODAY + datetime.timedelta(days=7)] if lim else []
    soon = soon[:40] if len(soon) >= 10 else lim[:20]
    ch, cld = crumbs([("トップ", "/"), ("イベント一覧", "")])
    body = f"""{ch}
<article class="card"><h1>横浜の子連れイベント一覧（月ごと・日にち順）</h1>
<p>横浜市内で、これから開かれる0歳〜小学生の親子向けイベント{len(lim)}件を、始まる月ごとのページに分けて並べました。月を選ぶと、その月に始まるイベントが日にちの順に見られます。名前を押すと、日にち・時間・料金・予約・雨の日の扱いと、近くの授乳室・ごはんが見られます。日にち・区・無料かどうかで絞り込むときは<a href="/">トップの一覧</a>から。いつでも行ける施設・公園は<a href="/area/">区ごとの施設・遊び場</a>にまとめています。</p>
<div class="btns"><a class="btn main" href="/">日にち・区で絞り込む</a><a class="btn" href="/area/">区ごとの施設・遊び場</a><a class="btn" href="/matome/weekend/">今週末の特集</a></div>
<h2>月ごとのイベント</h2>{mnav}
<h2>まもなく始まるイベント（{len(soon)}件）</h2><ul class="links">{"".join(eli(e) for e in soon)}</ul>
<p class="small">ほかのイベントは、上の月ごとのページで見られます。内容は変わることがあるので、出かける前に必ず各イベントの公式ページで確かめてください。</p></article>"""
    items = [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}event/{k}/", "name": f"横浜の子連れイベント {mo}"} for i, (k, mo, _) in enumerate(months)]
    out.append(("event/", page(f"横浜の子連れイベント一覧（{len(lim)}件・月ごと）｜KidsTrip", f"横浜市内でこれから開かれる0歳〜小学生の親子向けイベント{len(lim)}件を、月ごとに日にち順で。クリスマス・お正月のイベントや区のおはなし会、無料の工作など。",
                               "event/", body, [{"@context": "https://schema.org", "@type": "CollectionPage", "name": "横浜の子連れイベント一覧", "url": SITE + "event/", "inLanguage": "ja"}, cld,
                                                {"@context": "https://schema.org", "@type": "ItemList", "name": "横浜の子連れイベント一覧（月ごと）", "numberOfItems": len(items), "itemListElement": items}],
                               track_url=track_url, tpage="event/")))
    # 赤ちゃん設備のある施設（エリアごと。いちばん最初に出てくるエリアに入れる）
    by_area = {}
    for n, (b, area) in spots.items():
        by_area.setdefault(area, []).append(b)
    order = list(d["baby"].keys())
    def _area_wards(a):
        """エリアの施設の住所の区（2か所以上あるもの、多い順に3区まで）を、区のページへのリンクにする（2026年12月23日）"""
        if a == "hoji": return ""
        cnt = {}
        for b in by_area.get(a, []):
            w_ = ((((d.get("extra") or {}).get("sp") or {}).get(b["n"]) or {}).get("addr") or {}).get("ward")
            if w_ in WARD_SLUG: cnt[w_] = cnt.get(w_, 0) + 1
        ws = [w_ for w_, c in sorted(cnt.items(), key=lambda x: -x[1]) if c >= 2][:3]
        return ('<p class="small">区ごとの施設・遊び場：' + "・".join(f'<a href="/area/{WARD_SLUG[w_]}/">{w_}</a>' for w_ in ws) + '</p>') if ws else ""
    # /spot/ はエリアごとのページへの入口だけにする（2026年12月25日、利用者と決めた。1,755か所を1ページに並べて500KBあったため）。施設の表は各エリアのページに
    def _arow(a):
        xs = by_area[a]
        nf_ = sum(1 for b in xs if b.get("f") is True); nw__ = sum(1 for b in xs if b.get("w") is True); nmw__ = sum(1 for b in xs if b.get("mw") is True)
        sub = "・".join(x for x in [f"授乳室{nf_}" if nf_ else "", f"お湯{nw__}" if nw__ else "", f"電子レンジ{nmw__}" if nmw__ else ""] if x)
        return (f'<li><a href="/spot/area/{a}/"><b>{E(d["areas"].get(a, "") or "そのほか")}</b></a>（{len(xs)}か所）' + (f'<div class="small">{sub}</div>' if sub else "") + _area_wards(a).replace('<p class="small">', '<div class="small">').replace("</p>", "</div>") + "</li>")
    sec = (f'<h2 id="areas">エリアを選ぶ（{sum(1 for a in order if a in SPOT_AREA_PAGES and by_area.get(a))}エリア）</h2><p class="small">エリアを押すと、何階のどこにあるか・パパも使えるか・電子レンジがある所と、施設ごとの○×の表が見られます。</p><ul class="links">'
           + "".join(_arow(a) for a in order if a in SPOT_AREA_PAGES and by_area.get(a)) + "</ul>"
           + "".join(f'<details class="fold"><summary><h2 class="fsum">{E(d["areas"].get(a, "") or "そのほか")}（{len(by_area[a])}か所）</h2></summary>'
                     + ('<p class="small">子どもを連れてお葬式・法事に行くときのために。ふだんのエリアの一覧や近くの施設には出していません。</p>' if a == "hoji" else "") + matrix(by_area[a], spot_ids) + "</details>"
                     for a in order if by_area.get(a) and a not in SPOT_AREA_PAGES))
    nw = sum(1 for b, _ in spots.values() if b.get("w") is True)
    nmw = sum(1 for b, _ in spots.values() if b.get("mw") is True)
    ch, cld = crumbs([("トップ", "/"), ("授乳室・おむつ替えのある施設", "")])
    body = f"""{ch}
<article class="card"><h1>横浜の授乳室・おむつ替えのある施設一覧（エリア別）</h1>
<p>横浜市内の、おむつ替え（オムツ替え・おむつ交換台）・授乳室・調乳のお湯・離乳食を温める電子レンジがある施設{len(spots)}か所を、エリアごとのページに分けてまとめました（お湯が確かめられた施設は{nw}か所、電子レンジは{nmw}か所）。エリアのページで施設の名前を押すと、何階のどこにあるか、パパも使えるか、近くのごはん・子ども服のお店が見られます。○×は施設の公式ページなどで確かめたもので、「？」は調べた範囲で確認できなかったものです。</p>
<div class="btns"><a class="btn main" href="/#foodall">近くのごはん・おむつを地図で探す</a><a class="btn" href="/eki/">駅のおむつ替え一覧（路線別）</a><a class="btn" href="/stay/">子連れで泊まるホテル</a><a class="btn" href="/matome/sento/">子連れで行けるスーパー銭湯・温泉</a></div>
{sec}
<p class="small">設備は工事などで変わることがあります。間違いに気づいたら<a href="/contact/">お問い合わせ</a>から教えてください。</p></article>"""
    items = [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}spot/area/{a}/", "name": f"{SPOT_AREA_PAGES[a]}の授乳室・おむつ替え"} for i, a in enumerate([a for a in order if a in SPOT_AREA_PAGES and by_area.get(a)])]
    out.append(("spot/", page(f"横浜の授乳室・おむつ替えのある施設一覧（{len(spots)}か所・エリア別）｜KidsTrip", f"横浜市内の授乳室・おむつ替え（オムツ交換台）・調乳のお湯・電子レンジがある施設{len(spots)}か所をエリア別に。みなとみらい・横浜駅・中華街・新横浜などのモール・駅・博物館の何階にあるか、パパも使えるか。",
                              "spot/", body, [{"@context": "https://schema.org", "@type": "CollectionPage", "name": "横浜の授乳室・おむつ替えのある施設一覧", "url": SITE + "spot/", "inLanguage": "ja"}, cld,
                                              {"@context": "https://schema.org", "@type": "ItemList", "name": "横浜の授乳室・おむつ替えのある施設", "numberOfItems": len(items), "itemListElement": items}],
                              track_url=track_url, tpage="spot/")))
    # エリアごとの授乳室のページ（spot/area/キー/。2026年12月24日、利用者と決めた。「横浜 授乳室」の検索で横浜駅などの答えになるページがなかったため）
    thin_sp = d.get("_thin", {}).get("spot", set())
    for a in order:
        xs = list({b["n"]: b for b in reversed(by_area.get(a) or [])}.values())[::-1]  # 同じ名前の施設が2つあるときは1つに（題名の数とリンクの数を揃える。2026年12月27日、点検から）
        nm_full = d["areas"].get(a, "") or ""
        if a not in SPOT_AREA_PAGES: continue
        nm = re.sub(r"（.*?）", "", nm_full).strip()
        if nm.startswith("そのほか"): nm = "横浜市内のそのほかの地域"
        path = f"spot/area/{a}/"
        nf = sum(1 for b in xs if b.get("f") is True); nd = sum(1 for b in xs if b.get("d") is True)
        nw_ = sum(1 for b in xs if b.get("w") is True); nmw_ = sum(1 for b in xs if b.get("mw") is True)
        def _papa(b):
            lb = (((d.get("extra") or {}).get("sp") or {}).get(b["n"]) or {}).get("papa") or {}
            return re.sub(r'^[^ぁ-んァ-ン一-龥A-Za-z]+', '', lb.get("label") or "").strip() if lb.get("label") and "未確認" not in lb.get("label") else ""
        # 何階のどこかが分かる授乳室を先に（授乳室あり→お湯→レンジ→名前の順）
        main_ = sorted([b for b in xs if b.get("where") and (b.get("f") is True or b.get("d") is True) and not re.match(r"公式ページに記載なし", b.get("where") or "")],
                       key=lambda b: (bool(re.search(r"保育園|こども園|幼稚園|クリニック|歯科|医院|整骨院|鍼灸|NPO|法人|薬局|美容|サロン|ホーム Visual|ショールーム|住宅", b["n"])),  # 近所の人向けの所は後に
                                      not re.search(r"\d\s*[FＦ階]|[BＢ]\d|改札", b.get("where") or ""),  # 何階・改札が書いてある（モール・駅・百貨店）を先に
                                      b.get("f") is not True, b.get("w") is not True, b.get("mw") is not True, short(b["n"])))[:40]
        def _li(b):
            tags = [t for t, ok in (("授乳室", b.get("f")), ("おむつ替え", b.get("d")), ("お湯", b.get("w")), ("電子レンジ", b.get("mw"))) if ok is True]
            pp = _papa(b)
            return (f'<li><a href="/spot/{spot_ids[b["n"]]}/"><b>{E(short(b["n"]))}</b></a>：{E(b["where"][:120])}'
                    + (f'<div class="small">{"・".join(tags)}あり' + (f'。パパ：{E(pp)}' if pp else "") + '</div>' if tags or pp else "") + "</li>")
        lst = "".join(_li(b) for b in main_)
        # パパも使える・電子レンジがある所（2026年12月24日、利用者と決めた。「横浜駅 授乳室 男性可」「電子レンジ」のような条件の検索に合わせる）
        def _papa_full(b):
            return (((d.get("extra") or {}).get("sp") or {}).get(b["n"]) or {}).get("papa") or {}
        papa_ok = [b for b in xs if re.search(r"OK|ベビールーム", _papa_full(b).get("label") or "")]
        papa_ok.sort(key=lambda b: (not re.search(r"\d\s*[FＦ階]|[BＢ]\d|改札", b.get("where") or ""), short(b["n"])))
        _sn = [short(b["n"]) for b in papa_ok]
        papa_li = "".join(f'<li><a href="/spot/{spot_ids[b["n"]]}/"><b>{E(short(b["n"]) if _sn.count(short(b["n"])) == 1 else b["n"])}</b></a>：{E(re.sub(r"^[^ぁ-んァ-ン一-龥A-Za-z]+", "", _papa_full(b)["label"]).strip())}' + (f'<div class="small">{E((_papa_full(b).get("t") or "")[:100])}</div>' if _papa_full(b).get("t") else "") + "</li>" for b in papa_ok)
        mw_ok = sorted([b for b in xs if b.get("mw") is True], key=lambda b: short(b["n"]))
        def _mwt(t):
            t = t or ""
            for _ in range(3):
                t = re.sub(r"[（(][^（）()]*(確認|出典|公式|情報|画面|ページ|パマトコ|利用者|\d{4}年)[^（）()]*[）)]", "", t).strip()
            while t.count("）") > t.count("（"): t = t[::-1].replace("）", "", 1)[::-1]
            while t.count(")") > t.count("("): t = t[::-1].replace(")", "", 1)[::-1]
            return t
        mw_li = "".join(f'<li><a href="/spot/{spot_ids[b["n"]]}/"><b>{E(short(b["n"]))}</b></a>' + (f'：{E(_mwt(b.get("mwText"))[:100])}' if _mwt(b.get("mwText")) else "") + "</li>" for b in mw_ok)
        # 調乳のお湯がある所（2026年12月27日。「近く お湯 ミルク」の検索で、ママパパマップの「調乳用のお湯がある施設」のページが上位だったため）
        _CVS = r"セブン|ローソン|ファミリーマート|ミニストップ|デイリーヤマザキ|NewDays|ニューデイズ"
        w_all = [b for b in xs if b.get("w") is True]
        w_cvs = [b for b in w_all if re.search(_CVS, b["n"])]
        w_ok = sorted([b for b in w_all if b not in w_cvs],
                      key=lambda b: (bool(re.search(r"保育園|こども園|幼稚園|クリニック|歯科|医院|薬局|美容|サロン|ショールーム|住宅", b["n"])),
                                     not re.search(r"\d\s*[FＦ階]|[BＢ]\d|改札", b.get("where") or ""), b.get("mw") is not True, short(b["n"])))
        _wn = [short(b["n"]) for b in w_ok]
        w_li = "".join(f'<li><a href="/spot/{spot_ids[b["n"]]}/"><b>{E(short(b["n"]) if _wn.count(short(b["n"])) == 1 else b["n"])}</b></a>'
                       + (f'：{E((b.get("where") or "")[:100])}' if b.get("where") and not re.match(r"公式ページに記載なし", b.get("where") or "") else "")
                       + ('<div class="small">電子レンジもあり</div>' if b.get("mw") is True else "") + "</li>" for b in w_ok[:40])
        w_more = (f'<p class="small">ほかに{len(w_ok) - 40}か所。下の一覧の表の「お湯」の欄で見られます。</p>' if len(w_ok) > 40 else "")
        w_cvs_p = (f'<p class="small">コンビニ{len(w_cvs)}か所でも、粉ミルク用のお湯がもらえます（店員さんに声をかける）。下の一覧の表に入っています。</p>' if w_cvs else "")
        toc = "・".join(x for x in [
            f'<a href="#where">何階のどこにある？（{len(main_)}）</a>' if lst else "",
            f'<a href="#papa">パパも使える（{len(papa_ok)}）</a>' if papa_ok else "",
            f'<a href="#oyu">ミルクのお湯がある（{len(w_all)}）</a>' if w_all else "",
            f'<a href="#mw">電子レンジがある（{len(mw_ok)}）</a>' if mw_ok else "",
            f'<a href="#all">一覧の表（{len(xs)}）</a>'] if x)
        def _all_tbl(xs):
            """施設が多いエリア（そのほかの地域）は、住所の区ごとにたたむ（2026年12月25日）"""
            g = {}
            for b in xs:
                w_ = ((((d.get("extra") or {}).get("sp") or {}).get(b["n"]) or {}).get("addr") or {}).get("ward")
                g.setdefault(w_ if w_ in WARD_SLUG else "住所の区を確かめていない施設", []).append(b)
            ks = [w_ for w_ in WARD_SLUG if w_ in g] + [k for k in g if k not in WARD_SLUG]
            return '<p class="small">区を押すと開きます。</p>' + "".join(f'<details class="fold"><summary><h3 class="fsum">{E(k)}（{len(g[k])}か所）</h3></summary>' + (f'<p class="small"><a href="/area/{WARD_SLUG[k]}/">{E(k)}の子連れで行ける施設・遊び場</a></p>' if k in WARD_SLUG else "") + matrix(g[k], spot_ids) + "</details>" for k in ks)
        others = [a2 for a2 in order if a2 != a and a2 in SPOT_AREA_PAGES]
        nav = "・".join(f'<a href="/spot/area/{a2}/">{E(re.sub(r"（.*?）", "", d["areas"].get(a2, "")))}</a>' for a2 in others)
        ch, cld = crumbs([("トップ", "/"), ("授乳室・おむつ替えのある施設", "/spot/"), (nm, "")])
        body = f"""{ch}
<article class="card"><h1>{E(nm)}の授乳室・おむつ替え・ベビー休憩室（{len(xs)}か所）</h1>
<p>{E(nm_full)}のあたりで、授乳室・おむつ替え（オムツ替え・おむつ交換台）・調乳のお湯・離乳食を温める電子レンジが使える施設{len(xs)}か所をまとめました。授乳室が確かめられたのは{nf}か所、おむつ替えは{nd}か所、お湯は{nw_}か所、電子レンジは{nmw_}か所、パパも使えるのは{len(papa_ok)}か所です。はじめに、何階のどこにあるかが分かる施設を、授乳室・お湯・電子レンジがそろっている順に並べています。名前を押すと、パパも使えるか、近くのごはん・子ども服のお店、近くのイベントが見られます。</p>
<div class="btns"><a class="btn main" href="/spot/">ほかのエリアの授乳室</a><a class="btn" href="/eki/">駅のおむつ替え一覧</a><a class="btn" href="/matome/today/">今日の子連れイベント</a></div>
{_area_wards(a)}
<p class="small">目次：{toc}</p>
{f'<h2 id="where">何階のどこにある？（{len(main_)}か所）</h2><ul class="links">{lst}</ul>' if lst else ''}
{f'<h2 id="papa">{E(nm)}でパパも使える授乳室・おむつ替え（{len(papa_ok)}か所）</h2><p>男性トイレや多機能トイレにおむつ交換台がある、またはパパも入れるベビールームがある施設です。授乳のための個室は女性だけの所が多いので、くわしくは各施設のページで。</p><ul class="links">{papa_li}</ul>' if papa_ok else ''}
{f'<h2 id="oyu">{E(nm)}で粉ミルクの調乳のお湯がある所（{len(w_all)}か所）</h2><p>赤ちゃん休憩室の調乳用の給湯器・ポットや、お湯をもらえる施設です。施設の時間外は使えないので、夜は営業時間を確かめてから。</p>' + (f'<ul class="links">{w_li}</ul>' if w_ok else '') + w_more + w_cvs_p if w_all else ''}
{f'<h2 id="mw">{E(nm)}で離乳食を温める電子レンジがある所（{len(mw_ok)}か所）</h2><ul class="links">{mw_li}</ul>' if mw_ok else ''}
<h2 id="all">{E(nm)}の授乳室・おむつ替えの一覧（{len(xs)}か所）</h2>
{_all_tbl(xs) if len(xs) > 150 else matrix(xs, spot_ids)}
<p class="small">○×は施設の公式ページや横浜市のバリアフリー情報などで確かめたもので、「？」は調べた範囲で確認できなかったものです。設備は工事などで変わることがあるので、出かける前に各施設の案内も見てください。間違いに気づいたら<a href="/contact/">お問い合わせ</a>から教えてください。</p>
<h2>ほかのエリアの授乳室・おむつ替え</h2><p>{nav}</p></article>"""
        items = [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}spot/{spot_ids[b['n']]}/", "name": short(b["n"])} for i, b in enumerate([b for b in xs if spot_ids[b["n"]] not in thin_sp])]
        title = f"{nm}の授乳室・おむつ替え・ベビー休憩室 {len(xs)}か所｜何階・お湯・電子レンジ｜KidsTrip"
        desc = f"{nm}の授乳室・おむつ替え（オムツ替え・おむつ交換台）・ベビールーム（赤ちゃん休憩室）{len(xs)}か所。何階のどこにあるか、パパも使える所（{len(papa_ok)}か所）、調乳のお湯（{nw_}か所）・電子レンジ（{nmw_}か所）を一覧で。モール・駅・百貨店のベビー休憩室。"
        out.append((path, page(title, desc, path, body, [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{nm}の授乳室・おむつ替え", "url": SITE + path, "inLanguage": "ja", "dateModified": TODAY.isoformat()}, cld,
                                                          {"@context": "https://schema.org", "@type": "ItemList", "name": f"{nm}の授乳室・おむつ替えのある施設（説明のくわしい{len(items)}か所）", "numberOfItems": len(items), "itemListElement": items}],
                               track_url=track_url, tpage=path)))
    # 子連れで泊まれるホテル（BABY の stay があるもの）
    stays = [(n, b) for n, (b, _) in spots.items() if b.get("stay")]
    global STAY_N
    STAY_N = len(stays)
    if stays:
        ch, cld = crumbs([("トップ", "/"), ("授乳室・おむつ替えのある施設", "/spot/"), ("子連れで泊まるホテル", "")])
        def cellv(v):
            if not v: return '<td class="u">？</td>'
            if v.startswith("公式ページに記載なし"): return '<td class="u">？</td>'
            if v.startswith("客室になし"): return '<td class="u">△</td>'
            return '<td class="y">○</td>'
        trs = "".join(f'<tr><th style="min-width:7.5em"><a href="/spot/{spot_ids[n]}/#stay">{E(short(n))}</a></th>{cellv(b["stay"].get("bed"))}{cellv(b["stay"].get("guard"))}{cellv(b["stay"].get("soine"))}{cellv(b["stay"].get("mw"))}</tr>' for n, b in stays)
        body = f"""{ch}
<article class="card"><h1>横浜の子連れで泊まるホテル（ベビーベッド・ベッドガード・添い寝）</h1>
<p>横浜市内のホテルの、赤ちゃん・子ども向けの用意（ベビーベッド・ベッドガード・添い寝の料金・子ども用アメニティ・電子レンジ）を、ホテルの公式ページで確かめてまとめました（{len(stays)}か所）。観光で横浜に来る家族だけでなく、お宮参りや七五三で実家のおじいちゃん・おばあちゃんが泊まりに来るときや、近場のホテルで1泊するときの宿選びにも使えます。ホテルの名前を押すと、くわしい内容と、近くの授乳室・ごはん・イベントが出ます。？は公式ページに記載がないものです。ベビーベッドなどは数に限りがあるので、予約のときに頼んでおいてください。</p>
<p class="small" style="color:#6b7280">一部のリンクは広告（PR）です。</p>
<div class="btns"><a class="btn main" href="/spot/">授乳室・おむつ替えのある施設</a><a class="btn" href="/matome/omiyamairi/">お宮参り・七五三の神社・お寺</a><a class="btn" href="/matome/weekend/">今週末のおでかけ</a></div>
<table class="bm"><thead><tr><th>ホテル</th><th>ベビーベッド</th><th>ベッドガード</th><th>添い寝</th><th>電子レンジ</th></tr></thead><tbody>{trs}</tbody></table>
<p class="legend">○ あり　△ 条件つき（客室にはなく、頼むと温めてくれるなど）　？ 公式ページに記載なし</p>
{"".join(f'<h2>{E(short(n))}</h2>' + stay_html(b["stay"], head=False) + rakuten_link(n) + f'<p><a href="/spot/{spot_ids[n]}/">{E(short(n))}のページへ</a></p>' for n, b in stays)}
<p class="small">間違いに気づいたら<a href="/contact/">お問い合わせ</a>から教えてください。</p></article>"""
        out.append(("stay/", page(f"横浜の子連れで泊まるホテル（ベビーベッド・ベッドガード・添い寝）｜KidsTrip",
                                  f"横浜市内のホテル{len(stays)}か所の、ベビーベッド・ベッドガード・添い寝の料金・子ども用アメニティ・電子レンジを、公式ページで確かめて一覧に。みなとみらい・桜木町・中華街の子連れの宿選びや、お宮参り・七五三で祖父母が泊まりに来るとき、近場の1泊に。",
                                  "stay/", body, [{"@context": "https://schema.org", "@type": "CollectionPage", "name": "横浜の子連れで泊まるホテル", "url": SITE + "stay/", "inLanguage": "ja"}, cld,
                                                  {"@context": "https://schema.org", "@type": "ItemList", "name": "横浜の子連れで泊まるホテル", "numberOfItems": len(stays),
                                                   "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}spot/{spot_ids[n]}/", "name": short(n)} for i, (n, _) in enumerate(stays)]}],
                                  track_url=track_url, tpage="stay/")))
    ch, cld = crumbs([("トップ", "/"), ("お問い合わせ", "")])
    body = f"""{ch}
<article class="card"><h1>お問い合わせ</h1>
<p>KidsTrip（キッズトリップ）へのお問い合わせは、下のお問い合わせフォーム（Googleフォーム）か、メール（<a href="mailto:info@kidstrip.jp">info@kidstrip.jp</a>）でお送りください。フォームはGoogleアカウントがなくても送れます。</p>
<h2>こんなときにどうぞ</h2>
<ul class="links"><li>イベントの日にち・時間・料金などが公式と違っていた</li><li>授乳室・おむつ替え・お湯・電子レンジの場所や有無が違っていた、なくなっていた</li><li>主催者・施設の方で、掲載内容を直したい・掲載をやめてほしい</li><li>サイトの使い方で分かりにくいところがある</li><li>広告の掲載・タイアップのご相談（企業・団体の方）</li></ul>
<p>いただいた内容は、施設・主催者の公式ページで確かめてから直します。いただいた情報の扱いは<a href="/privacy/">プライバシーポリシー</a>のとおりです。</p>
<h2>送るときに書いてほしいこと</h2>
<ul class="links"><li>どのページのことか（ページのアドレス、またはイベント名・施設名）</li><li>どこが違っていたか（例：「授乳室は2階ではなく3階」「12/20は中止になった」）</li><li>分かれば、確かめた公式ページのアドレスや、いつ行って気づいたか</li><li>返事がほしいときは、返信先のメールアドレス（フォームの場合）</li></ul>
<h2>よくある質問</h2>
<h3>情報の間違いを知らせたら、すぐ直りますか？</h3>
<p>このサイトは、施設・主催者の公式ページを出典にしています。教えていただいた内容は、まず公式ページで確かめてから直します。公式ページにまだ載っていないことは、確かめられるまで「公式ページに記載なし」のままにすることがあります。行ってみて分かったこと（授乳室の場所が変わっていた、など）は、「利用者の情報」と書いて載せることもあります。</p>
<h3>イベントや施設を載せてほしいときは？</h3>
<p>主催者・施設の方からの掲載の依頼も受けつけています。イベント名・日にち・時間・会場・料金・対象年齢・予約の要不要と、内容が載っている公式ページのアドレスを送ってください。0歳〜小学生の親子が横浜市内で楽しめるものを中心に載せています。内容によっては載せられないことがあります。</p>
<h3>掲載をやめてほしい・内容を直してほしいときは？</h3>
<p>主催者・施設の方は、ページのアドレスと理由を書いて送ってください。確かめたうえで、直すか掲載をやめます。</p>
<h3>返事はもらえますか？</h3>
<p>個人で運営しているため、返事までに時間がかかることがあります。すべてのお問い合わせに返事ができないこともありますが、いただいた内容はすべて読んでいます。</p>
<h3>個人の情報は書いたほうがいいですか？</h3>
<p>情報の訂正だけなら、お名前などは書かなくてかまいません。サイトには、送ってくださった方のお名前やメールアドレスは載せません。</p>
<div class="btns"><a class="btn main" href="{E(form_url)}" target="_blank" rel="noopener">お問い合わせフォームを開く</a><a class="btn" href="mailto:info@kidstrip.jp">メールで送る</a><a class="btn" href="/about/">このサイトについて</a><a class="btn" href="/ad/">広告・協賛の掲載のご案内</a></div></article>"""
    out.append(("contact/", page("お問い合わせ｜KidsTrip（キッズトリップ）", "KidsTrip（キッズトリップ）へのお問い合わせ。イベント・授乳室などの情報の間違い、掲載内容の修正・掲載の取りやめの依頼は、お問い合わせフォームからどうぞ。",
                                 "contact/", body, [{"@context": "https://schema.org", "@type": "ContactPage", "name": "お問い合わせ｜KidsTrip", "url": SITE + "contact/", "inLanguage": "ja"}, cld],
                                 track_url=track_url, tpage="contact/")))
    # 広告・協賛の掲載のご案内（2026年12月24日、利用者と決めた。企業の枠の最初の2社に見せる入口。料金・数字は載せず「お問い合わせ」で）
    n_ev = len([e for e in d["events"] if e.get("kind") == "limited" and _up_days(e)]); n_sp = len(spots)
    ch, cld = crumbs([("トップ", "/"), ("広告・協賛の掲載のご案内", "")])
    body = f"""{ch}
<article class="card"><h1>広告・協賛の掲載のご案内</h1>
<p>KidsTrip（キッズトリップ）は、横浜市内の0歳〜小学生の親子に向けて、授乳室・おむつ替えのある施設と、子連れで行けるイベントをまとめているサイトです。いまは、これから開かれる親子向けのイベント{n_ev}件と、授乳室・おむつ替えのある施設{n_sp}か所を載せています。毎日、施設・主催者の公式ページをもとに更新しています。</p>
<p>見に来るのは、横浜で赤ちゃん・小さな子を育てているお母さん・お父さんが中心です。「横浜駅 授乳室」「今日 イベント 横浜」のように、出かける前や出かけた先で調べて来る人が多いサイトです。週末のおでかけ情報は、LINE・Instagram・X・YouTubeでも毎週お届けしています。</p>
<h2>掲載できる枠</h2>
<ul class="links">
<li><b>イベント一覧の中の企業の枠</b>：トップのイベント一覧で、イベントとイベントの間に、ロゴ・会社名・ひとことを入れた帯を出します。左上に「PR」と表示し、1ページに出るのは2社までです。</li>
<li><b>特集ページの枠</b>：「今週末のおでかけ」「雨の日」などの特集ページの途中や終わりに入れる枠です。</li>
<li><b>週末のお試し枠</b>：週末だけ短い期間で出す枠です。はじめての方向けです。</li>
</ul>
<p>表示の回数・押された回数は記録していて、掲載のあとにお伝えできます。料金・期間・いまのサイトの数字は、お問い合わせいただいたときにお伝えします。</p>
<h2>広告の出し方の決まり</h2>
<ul class="links">
<li>広告は本文と分けて、「広告」「PR」と分かるように出します。リンクには広告であることを示す印（rel="sponsored"）を付けます。</li>
<li>画面いっぱいに出る広告、画面の下に張りつく広告は使いません。授乳室の場所・イベントの日時など、探しに来た情報より上には置きません。</li>
<li>イベントや施設を載せるかどうか、どう書くかは、広告や協賛の有無で変えません。</li>
<li>「このサイトについて」「プライバシーポリシー」「お問い合わせ」のページには広告を置きません。</li>
</ul>
<h2>お受けしていないもの</h2>
<ul class="links">
<li>商品の紹介記事を書いてほしいという依頼、アフィリエイト・アンバサダー制度へのお誘い（紹介する人を集める形のもの）</li>
<li>ペットを連れた方向けの催しなど、親子で参加できないもの</li>
<li>事実と違う内容、ほかの人の権利を傷つける内容、子どもに向かない内容</li>
</ul>
<h2>広告ではなく、無料で載せられるもの</h2>
<p>親子向けのイベントを開く方、キッズメニュー・離乳食の温め・授乳室など子連れ向けのサービスがあるお店・施設の方は、広告でなくても載せられます（料金はかかりません）。公式ページで日時・内容を確かめたうえで、ほかのイベント・施設と同じ決まりで載せます。くわしくは<a href="/contact/">お問い合わせ</a>のページをご覧ください。</p>
<h2>お申し込み・ご相談の流れ</h2>
<ol><li>お問い合わせフォームかメールで、会社名・ご担当の方・載せたい内容（何を・いつからいつまで）・会社やサービスの公式ページを送ってください。</li><li>内容を確かめて、枠・期間・料金をご案内します。</li><li>ロゴの画像と文を送っていただき、決めた期間に掲載します。終わったら、表示と押された回数をお知らせします。</li></ol>
<p>個人で運営しているため、お返事までに数日かかることがあります。</p>
<div class="btns"><a class="btn main" href="{E(form_url)}" target="_blank" rel="noopener">お問い合わせフォームを開く</a><a class="btn" href="mailto:info@kidstrip.jp">メールで送る</a><a class="btn" href="/about/">このサイトについて</a></div></article>"""
    out.append(("ad/", page("広告・協賛の掲載のご案内｜KidsTrip（キッズトリップ）", "横浜の子連れおでかけ・授乳室のサイト KidsTrip（キッズトリップ）への広告・協賛の掲載のご案内。イベント一覧の中の企業の枠、特集ページの枠、週末のお試し枠。親子向けイベント・子連れ向けのお店の掲載は無料です。",
                            "ad/", body, [{"@context": "https://schema.org", "@type": "WebPage", "name": "広告・協賛の掲載のご案内｜KidsTrip", "url": SITE + "ad/", "inLanguage": "ja"}, cld],
                            track_url=track_url, tpage="ad/")))
    return out


def main():
    d = load_data()
    src = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    m = TRACK_URL_RE.search(open(os.path.join(ROOT, "js", "data.js"), encoding="utf-8").read()) or TRACK_URL_RE.search(src)
    track_url = m.group(1) if m else ""
    fm = re.search(r'class="contactbtn" href="([^"]+)"', src)
    ap, ah = about_page(track_url, fm.group(1) if fm else "/")
    os.makedirs(os.path.join(ROOT, ap), exist_ok=True)
    open(os.path.join(ROOT, ap, "index.html"), "w", encoding="utf-8").write(ah)
    pp, ph = privacy_page(track_url, fm.group(1) if fm else "/")
    os.makedirs(os.path.join(ROOT, pp), exist_ok=True)
    open(os.path.join(ROOT, pp, "index.html"), "w", encoding="utf-8").write(ph)
    man = json.load(open(MANIFEST, encoding="utf-8")) if os.path.exists(MANIFEST) else {"event": {}, "spot": {}}
    # 施設（BABY）：名前ごとに1ページ。最初に出てきたエリアを使う
    spots, spot_ids = {}, {}
    for area, lst in d["baby"].items():
        for b in lst:
            if b["n"] not in spots:
                spots[b["n"]] = (b, area)
                spot_ids[b["n"]] = hash_id(b["n"])
    d["_spot_by_name"] = {n: b for n, (b, area) in spots.items()}
    # 同じ施設が /event/（料金・時間・遊び方）と /spot/（授乳室・おむつ替え）の両方にあるとき、互いにリンクする
    ong = {_norm(short(e["t"])): e for e in d["events"] if e.get("kind") == "ongoing"}
    d["_ev_of_spot"], d["_spot_of_ev"] = {}, {}
    for n in spots:
        e = ong.get(_norm(short(n)))
        if e and len(_norm(short(n))) >= 3:
            d["_ev_of_spot"][n] = e
            d["_spot_of_ev"][e["id"]] = n
    d["_spot_ids"] = spot_ids
    built = {"event": {}, "spot": {}}
    for e in d["events"]:
        path, htmltext, name = event_page(e, d, spot_ids, track_url)
        built["event"][e["id"]] = (path, htmltext, name)
    _cnt = {}
    for n, (b, area) in spots.items(): _cnt[area] = _cnt.get(area, 0) + 1
    for a, c in _cnt.items():
        nm_ = d["areas"].get(a, "") or ""
        if a != "hoji" and c >= 3 and nm_:
            SPOT_AREA_PAGES[a] = re.sub(r"（.*?）", "", nm_).strip()  # 「そのほかの地域」もページにする（/spot/ を入口だけにしたため。2026年12月25日）
    for n, (b, area) in spots.items():
        path, htmltext, name = spot_page(b, area, d, spot_ids, track_url)
        built["spot"][spot_ids[n]] = (path, htmltext, name)
    # 本文が薄くて noindex になるページ（sitemap から外すもの）。一覧ページの ItemList からも外して、sitemap と数を揃える
    d["_thin"] = thin_sets(built)
    gk_man = {}
    for gp, gh in gakudo_pages(track_url) + area_pages(d, track_url, spots, spot_ids) + matome_pages(d, track_url) + index_pages(d, spots, spot_ids, track_url, fm.group(1) if fm else "/") + eki_station_pages(d, spots, spot_ids, track_url) + eki_page(d, spots, spot_ids, track_url):
        os.makedirs(os.path.join(ROOT, gp), exist_ok=True)
        open(os.path.join(ROOT, gp, "index.html"), "w", encoding="utf-8").write(gh)
        hh = hashlib.sha1(gh.encode()).hexdigest()[:12]
        old = man.get("gakudo", {}).get(gp, {})
        gk_man[gp] = {"hash": hh, "lastmod": old.get("lastmod", TODAY.isoformat()) if old.get("hash") == hh else TODAY.isoformat()}
        # 記録のスプレッドシートの「ページ別」で、まとめ記事・一覧・区のページも型・字数を並べられるように
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", gh, re.S)
        tm = re.search(r'"@type": "(?!BreadcrumbList|ListItem|PostalAddress|GeoCoordinates|Offer|Organization)(\w+)"', gh)
        gk_man[gp].update({"name": re.sub(r"<[^>]+>", "", h1.group(1)).strip()[:60] if h1 else "", "type": tm.group(1) if tm else "",
                           "chars": body_chars(gh), "links": len(set(re.findall(r'href="/(?:event|spot)/[^"/]+/"', gh)))})
    today = TODAY.isoformat()
    new_man = {"event": {}, "spot": {}}
    for kind in ("event", "spot"):
        for pid, (path, htmltext, name) in built[kind].items():
            thin = pid in d["_thin"][kind]
            if thin and 'name="robots"' not in htmltext:  # 中身が薄いページは、厚くなるまで検索に出さない（sitemapにも入れない）
                htmltext = htmltext.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n<meta name="robots" content="noindex">', 1)
            h = hashlib.sha1(re.sub(r"情報の時点：[^<]*", "", htmltext).encode()).hexdigest()[:12]
            old = man.get(kind, {}).get(pid, {})
            lm = old.get("lastmod", today) if old.get("hash") == h and not old.get("ended") else today
            new_man[kind][pid] = {"name": name, "hash": h, "lastmod": lm, "added": old.get("added") or (old.get("lastmod") if old else today)}
            # 記録のスプレッドシートで、ページ別の表示回数と並べるための情報（型・本文の字数・ほかの個別ページへのリンク数）
            tm = re.search(r'"@type": "(?!BreadcrumbList|ListItem|PostalAddress|GeoCoordinates|LocationFeatureSpecification|Offer|Place"|Organization)(\w+)"', htmltext) or re.search(r'"@type": "(Place)"', htmltext)
            new_man[kind][pid].update({"type": tm.group(1) if tm else "", "chars": body_chars(htmltext),
                                       "links": len(set(re.findall(r'href="/(?:event|spot)/[^"/]+/"', htmltext)))})
            if thin:
                new_man[kind][pid]["thin"] = True
            out = os.path.join(ROOT, path, "index.html")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            open(out, "w", encoding="utf-8").write(htmltext)
        for pid, old in man.get(kind, {}).items():  # 一覧から外れたもの
            if pid in built[kind]:
                continue
            base = re.sub(r"-\d+$", "", pid)
            if base != pid and base in built[kind]:  # 同じものが二重に入ってできた「-2」などは、元のページへ移す（重複ページにしない）
                path = f"{kind}/{pid}/"
                to = f"{SITE}{kind}/{base}/"
                htmltext = f'<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="robots" content="noindex"><link rel="canonical" href="{to}"><meta http-equiv="refresh" content="0; url={to}"><title>移動しました｜KidsTrip</title></head><body><p><a href="{to}">こちらのページに移動しました</a></p></body></html>'
                out = os.path.join(ROOT, path, "index.html")
                os.makedirs(os.path.dirname(out), exist_ok=True)
                open(out, "w", encoding="utf-8").write(htmltext)
                new_man[kind][pid] = dict(old, ended=True, moved=base, lastmod=old.get("lastmod", today))
                continue
            save_ended_body(kind, pid)
            path, htmltext = ended_page(kind, pid, old.get("name", ""), d)
            out = os.path.join(ROOT, path, "index.html")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            open(out, "w", encoding="utf-8").write(htmltext)
            new_man[kind][pid] = dict(old, ended=True, lastmod=old.get("lastmod", today) if old.get("ended") else today)
    new_man["gakudo"] = gk_man
    # 同じ座標を2つ以上の施設が使っている組（片方は借り物かもしれない。公式で確かめるまで official にしない）
    pts = {}
    for n in spots:
        g = d["extra"]["sp"].get(n, {}).get("geo")
        if g: pts.setdefault(f"{g[0]:.4f},{g[1]:.4f}", []).append(n)
    new_man["geo_dup"] = {k: v for k, v in sorted(pts.items()) if len(v) > 1}
    for v in new_man["geo_dup"].values():
        for n in v:
            if d["extra"]["sp"][n].get("geoSrc") == "official": print("注意：同じ座標の組に official があります →", " / ".join(v))
    new_man["og"], og_made = render_og(d["events"], man.get("og", {}))
    new_man["og_spot"], og_spot = render_og_spots(spots, spot_ids, d["areas"], man.get("og_spot", {}))
    og_made += og_spot
    json.dump(new_man, open(MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)

    # sitemap
    urls = [(SITE, today, "daily"), (SITE + "en/", man.get("_en", today), "weekly"), (SITE + "about/", "2026-11-16", "monthly"), (SITE + "privacy/", "2026-11-16", "yearly")]
    for gp, v in sorted(gk_man.items()):
        urls.append((SITE + gp, v["lastmod"], "monthly"))
    # 英語版の専用ページ（/en/nursing-rooms/ など。tools/en_pages.py。2026年12月30日）
    import en_pages
    for u, lm_ in en_pages.build(ROOT):
        urls.append((u, lm_, "weekly"))
    for kind in ("event", "spot"):
        for pid, v in sorted(new_man[kind].items()):
            if not v.get("ended") and not v.get("thin"):
                urls.append((f"{SITE}{kind}/{pid}/", v["lastmod"], "weekly"))
    # sitemap は種類ごとに分ける（URLは変えない）。sitemap.xml はそれらをまとめる索引
    def urlset(us):
        return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(
            f"  <url><loc>{u}</loc><lastmod>{lm}</lastmod><changefreq>{cf}</changefreq></url>\n" for u, lm, cf in us) + "</urlset>\n"
    IDX = {SITE + "event/", SITE + "spot/"} | {u for u, _, _ in urls if re.search(r"/event/\d{4}-\d{2}/$", u)}  # /matome/ は /event/ を含まないので、ふつうのページ（sitemap-pages）に入る  # 一覧ページはふつうのページとして扱う
    def is_event(u):
        if "/event/" not in u or u in IDX: return False
        return new_man["event"].get(u.rstrip("/").split("/")[-1], {}).get("type") == "Event"
    groups = {"sitemap-events.xml": [x for x in urls if is_event(x[0])],
              "sitemap-spots.xml": [x for x in urls if x[0] not in IDX and (("/event/" in x[0] and not is_event(x[0])) or "/spot/" in x[0])],
              "sitemap-pages.xml": [x for x in urls if x[0] in IDX or ("/event/" not in x[0] and "/spot/" not in x[0])]}
    for fn, us in groups.items():
        open(os.path.join(ROOT, fn), "w", encoding="utf-8").write(urlset(us))
    sm = '<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(
        f"  <sitemap><loc>{SITE}{fn}</loc><lastmod>{max([x[1] for x in us] or [today])}</lastmod></sitemap>\n" for fn, us in groups.items()) + "</sitemapindex>\n"
    open(os.path.join(ROOT, "sitemap.xml"), "w", encoding="utf-8").write(sm)

    # 英語版：英語で載せている場所・イベント・赤ちゃん設備から、日本語の個別ページへのリンク（<!--JA:START-->〜<!--JA:END-->）
    en_links(d, spots, spot_ids)

    # index.html：ページへのリンク一覧と、構造化データ（ItemList・Organization）
    ev_live = [e for e in d["events"]]
    # トップの「ページ一覧」は入口（一覧・特集・区・ホテル・駅・学童）だけにする。個別のページへは各一覧ページとサイトマップからたどれる
    # （トップの文字を減らすため。2026年12月4日、利用者と決めた）
    HUBS = [("/event/", "イベント一覧（日にち順）"), ("/matome/", "特集・まとめ"), ("/area/", "区ごとの施設・遊び場"), ("/spot/", "授乳室・おむつ替えのある施設"),
            ("/eki/", "駅のおむつ替え一覧（路線別）"), ("/stay/", "子連れで泊まるホテル"), ("/gakudo/", "学童・放課後キッズクラブ")]
    hubs = [(u, t) for u, t in HUBS if os.path.exists(os.path.join(ROOT, u.strip("/"), "index.html"))]
    links = ('<details class="fold pagelinks"><summary>ページ一覧</summary><div class="fbody"><ul class="plinks">'
             + "".join(f'<li><a href="{u}">{E(t)}</a></li>' for u, t in hubs) + "</ul>"
             '<h3 class="fsum-static">特集・まとめ</h3><ul class="plinks">' + "".join(f'<li><a href="/{mp}">{E(mt)}</a></li>' for mp, mt in MATOME_LINKS) + "</ul>"
             '<h3 class="fsum-static">区ごとの施設・遊び場</h3><ul class="plinks">' + "".join(f'<li><a href="/area/{sl}/">{w}</a></li>' for w, sl in WARD_SLUG.items() if os.path.exists(os.path.join(ROOT, "area", sl))) + "</ul>"
             '<h3 class="fsum-static">エリアごとの授乳室・おむつ替え</h3><ul class="plinks">' + "".join(f'<li><a href="/spot/area/{k}/">{E(v)}</a></li>' for k, v in SPOT_AREA_PAGES.items()) + "</ul></div></details>")
    org = {"@context": "https://schema.org", "@type": "Organization", "name": "KidsTrip", "alternateName": "キッズトリップ", "url": SITE, "logo": SITE + "img/logo.webp", "sameAs": ["https://www.instagram.com/kidstrip_yokohama/", "https://x.com/KidsTrip_Y", "https://www.youtube.com/@kidstrip_yokohama", "https://line.me/R/ti/p/@402izwka"]}
    # 新着イベント（載せた日が新しい順に20件）：トップから個別ページへの静的リンク
    def dlabel(e):
        ds = e.get("days") or []
        return (ds[0] + ("〜" if len(ds) > 1 else "")) if ds else ("開催中" if e.get("kind") == "ongoing" else "")
    def dkey(e):
        ds = e.get("days") or []
        if not ds: return 9999
        mo, dd = map(int, ds[0].split("/"))
        return (mo + (12 if mo < TODAY.month - 1 else 0)) * 40 + dd
    # 載せた日が新しい順。同じ日なら、日にちのあるイベント（近い順）→ いつでも行ける場所
    newest = sorted(ev_live, key=lambda e: (-int(new_man["event"][e["id"]]["added"].replace("-", "")), e.get("kind") != "limited", dkey(e), e["id"]))[:20]
    def nli(e):
        dl = dlabel(e)
        return f'<li><a href="/event/{e["id"]}/">{E(e["t"])}</a>' + (f'<span class="d">{E(dl)}</span>' if dl else "") + "</li>"
    # 新着はたたんでおき、「いつの更新で何件増えたか」だけ見せる
    last_add = max((new_man["event"][e["id"]]["added"] for e in ev_live), default=TODAY.isoformat())
    n_last = sum(1 for e in ev_live if new_man["event"][e["id"]]["added"] == last_add)
    ly, lm_, ld_ = map(int, last_add.split("-"))
    newhtml = ('<section class="newev" id="newev" aria-label="新着イベント"><details class="fold"><summary><h2 class="fsum">🆕 新しく載せたイベント'
               f'<span class="newcnt">{lm_}月{ld_}日の更新で{n_last}件</span></h2></summary><div class="fbody"><ul>' + "".join(nli(e) for e in newest) + "</ul></div></details></section>")
    # 区ごとの無料の遊び場（タブ「🛝 無料の遊び場」）：JSが動く前・検索エンジン向けの静的な一覧。js/app.js の playOk と同じ条件
    WARD_ORDER = ["鶴見区","神奈川区","西区","中区","南区","港南区","保土ケ谷区","旭区","磯子区","金沢区","港北区","緑区","青葉区","都筑区","戸塚区","栄区","泉区","瀬谷区"]
    play = [e for e in ev_live if e.get("kind") == "ongoing" and e.get("price") == "free" and (e.get("freeplay") or e.get("animal") or e.get("ride"))]
    def pwards(e): return ["市内のまとめ"] if e["t"].startswith("各区") else str(e.get("ward") or "").split("・")
    def pname(e): return re.sub(r"（([^（）]*区)の地域子育て支援拠点）$", "（子育て支援拠点）", re.sub(r"（[^（）]*区）$", "", e["t"]))
    playhtml = '<div id="play-static"><ul>' + "".join(
        f'<li><a href="/area/{WARD_SLUG[w]}/">{w}の施設・遊び場</a>（無料の遊び場{len(xs)}か所）</li>'
        for w in WARD_ORDER for xs in [[e for e in play if w in pwards(e)]] if xs) + "</ul></div>"
    # js/app.js の ?v= を中身のハッシュに合わせる（変えたときだけブラウザが読み直す）
    appv = hashlib.sha1(open(os.path.join(ROOT, "js", "app.js"), "rb").read()).hexdigest()[:10]
    src = re.sub(r'src="js/app\.js\?v=[0-9a-f]*"', f'src="js/app.js?v={appv}"', src)
    datav = hashlib.sha1(open(os.path.join(ROOT, "js", "data.js"), "rb").read()).hexdigest()[:10]
    src = re.sub(r'src="js/data\.js\?v=[0-9a-f]*"', f'src="js/data.js?v={datav}"', src)
    morev = hashlib.sha1(open(os.path.join(ROOT, "js", "data-more.js"), "rb").read()).hexdigest()[:10]
    src = re.sub(r'window\.KT_MORE="js/data-more\.js\?v=[0-9a-f]*"', f'window.KT_MORE="js/data-more.js?v={morev}"', src)
    if os.path.exists(GAKUDO_JSON):
        gkv = hashlib.sha1(open(GAKUDO_JSON, "rb").read()).hexdigest()[:10]
        src = re.sub(r'data-src="/tools/gakudo\.json\?v=[0-9a-f]*"', f'data-src="/tools/gakudo.json?v={gkv}"', src)
    if os.path.exists(FAC_JSON):
        fcv = hashlib.sha1(open(FAC_JSON, "rb").read()).hexdigest()[:10]
        src = re.sub(r'data-src="/tools/facilities\.json\?v=[0-9a-f]*"', f'data-src="/tools/facilities.json?v={fcv}"', src)
    src = re.sub(r"<!--PLAY:START-->.*?<!--PLAY:END-->", lambda _: f"<!--PLAY:START-->{playhtml}<!--PLAY:END-->", src, flags=re.S)
    # トップの「📰 特集」：まとめ記事への入口（横にスクロールする丸いボタン）
    MSHORT = {"today": "今日", "weekend": "今週末", "christmas": "クリスマス", "rainy": "雨の日", "free": "無料", "baby": "赤ちゃんと", "newyear": "お正月・休館日", "sento": "銭湯・温泉", "babycar": "ベビーカーで入れる", "kidsspace": "キッズスペース", "lunch": "子連れランチ", "rinyushoku": "離乳食", "omutsu": "おむつが買える所", "omiyamairi": "お宮参り・七五三"}
    mhtml = ('<section class="matome" aria-label="特集・まとめ"><h2>📰 特集<a href="/matome/" data-act="matome">すべての特集</a></h2><ul>' + "".join(
        f'<li><a href="/{c}" data-act="matome">{E(MSHORT.get(c.split("/")[1], t))}' + (f'<span>{MATOME_COUNT[c]}件</span>' if MATOME_COUNT.get(c) else "") + "</a></li>" for c, t in _matome_order()[:6]) + (f'<li><a href="/stay/" data-act="matome">🛏 泊まるホテル<span>{STAY_N}軒</span></a></li>' if STAY_N else "") + '<li><a href="/matome/" data-act="matome">ほかの特集 ›</a></li></ul></section>')  # ホテルの入口がトップになかったため（利用者、2026年12月30日）  # トップは6つまで（多いと「今日」「お正月」が埋もれるため。2026年12月30日）
    src = re.sub(r"<!--MATOME:START-->.*?<!--MATOME:END-->", lambda _: f"<!--MATOME:START-->{mhtml}<!--MATOME:END-->", src, flags=re.S)
    # トップの構造化データの ItemList は、画面に出ている新着イベント（20件）と同じものにする
    item_list = {"@context": "https://schema.org", "@type": "ItemList", "name": "横浜の子連れイベント（新しく載せたもの）", "numberOfItems": len(newest),
                 "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}event/{e['id']}/", "name": e["t"]} for i, e in enumerate(newest)]}
    src = re.sub(r"<!--NEW:START-->.*?<!--NEW:END-->", lambda _: f"<!--NEW:START-->{newhtml}<!--NEW:END-->", src, flags=re.S)
    ld = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in (org, item_list))
    src = re.sub(r"<!--PAGES:START-->.*?<!--PAGES:END-->", lambda _: f"<!--PAGES:START-->{links}<!--PAGES:END-->", src, flags=re.S)
    src = re.sub(r"<!--LD:START-->.*?<!--LD:END-->", lambda _: f"<!--LD:START-->{ld}<!--LD:END-->", src, flags=re.S)
    open(os.path.join(ROOT, "index.html"), "w", encoding="utf-8").write(src)
    print(f"住所 {sum(1 for n in spots if d['extra']['sp'].get(n, {}).get('addr'))}/{len(spots)}  同じ座標の組 {len(new_man['geo_dup'])}")
    # 題名・説明が同じページ（検索で重複と見られる）が出たら知らせる。駅・施設を二重に登録したときや、名前のかっこ書きを落としたときに起きる
    seen_t, seen_d = {}, {}
    for top in ("event", "spot", "area", "eki", "matome", "gakudo"):
        for f in sorted(glob.glob(os.path.join(ROOT, top, "**", "index.html"), recursive=True)):
            h = open(f, encoding="utf-8").read(20000)
            if 'content="noindex' in h: continue
            rel = os.path.relpath(os.path.dirname(f), ROOT) + "/"
            mt = re.search(r"<title>(.*?)</title>", h, re.S); md = re.search(r'<meta name="description" content="(.*?)"', h)
            if mt: seen_t.setdefault(mt.group(1), []).append(rel)
            if md: seen_d.setdefault(md.group(1), []).append(rel)
    for kind, m in (("題名", seen_t), ("説明", seen_d)):
        for k, v in m.items():
            if len(v) > 1: print(f"注意：{kind}が同じページ →", " / ".join(v), "|", k[:50])
    print(f"og {og_made}  event {len(built['event'])}  spot {len(built['spot'])}  ended {sum(1 for k in ('event','spot') for v in new_man[k].values() if v.get('ended'))}  sitemap {len(urls)}")
    try:  # サイトの大きさを tools/stats.csv に1日1行で残す（tools/stats.py）
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import stats; stats.main()
    except Exception as ex:
        print("stats: 失敗", ex)


if __name__ == "__main__":
    sys.exit(main())
