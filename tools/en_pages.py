#!/usr/bin/env python3
"""英語版の専用ページ（/en/nursing-rooms/ など）を、en/index.html のデータから作る。

英語の検索の入口を増やすため（外部の点検で「英語のページが1枚だけ」と言われ、利用者と決めた。2026年12月30日）。
中身は en/index.html の SPOTS・EVENTS・BF・HOTELS と「Before you go」「Help & emergencies」の欄だけから作る
（新しいことは書かない）。build_pages.py が毎回呼ぶので、en/index.html を直せば専用ページも自動で合う。
"""
import datetime, html, json, os, re, subprocess

SITE = "https://kidstrip.jp/"
E = lambda s: html.escape(str(s or ""), quote=True)

PAGES = [
    ("nursing-rooms", "Nursing rooms & diaper changing"),
    ("hotels", "Family-friendly hotels"),
    ("rainy-day", "Rainy day with kids"),
    ("minatomirai", "Minato Mirai with kids"),
    ("emergency", "Help & emergencies"),
]


def _data(src):
    js = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
const out = {};
for (const name of ['AREAS','TYPES','SPOTS','EVENTS','BF','HOTELS']) {
  const i = src.indexOf('const ' + name + ' = '); if (i < 0) continue;
  let j = src.indexOf('=', i) + 1; while (src[j] === ' ') j++;
  const open = src[j], close = open === '[' ? ']' : '}'; let depth = 0, k = j, q = null;
  for (; k < src.length; k++) { const c = src[k];
    if (q) { if (c === '\\') { k++; continue; } if (c === q) q = null; continue; }
    if (c === '"' || c === "'" || c === '`') { q = c; continue; }
    if (c === open) depth++; else if (c === close) { depth--; if (!depth) break; } }
  out[name] = eval('(' + src.slice(j, k + 1) + ')');
}
console.log(JSON.stringify(out));
"""
    p = os.path.join(os.path.dirname(src), "index.html")
    return json.loads(subprocess.run(["node", "-e", js, p], capture_output=True, text=True, check=True).stdout)


def _section(src, sid):
    m = re.search(r'<section id="%s">(.*?)</section>' % sid, src, re.S)
    return m.group(1) if m else ""


def build(root):
    en = os.path.join(root, "en", "index.html")
    src = open(en, encoding="utf-8").read()
    D = _data(en)
    css = re.search(r"<style>(.*?)</style>", src, re.S).group(1)
    footer = re.search(r"<footer>.*?</footer>", src, re.S).group(0)
    track = re.search(r"// ---- usage recording.*?(?=</script>)", src, re.S).group(0)
    head_keep = "\n".join(l for l in src.split("\n")[:40] if re.search(r'rel="icon"|apple-touch-icon|google-adsense-account|twitter:site|twitter:card', l))
    today = datetime.date.today()
    AREAS = D.get("AREAS", {})
    nav = '<nav class="jump"><a href="/en/">Home</a>' + "".join(f'<a href="/en/{s}/">{E(t)}</a>' for s, t in PAGES) + "</nav>"

    def page(slug, title, desc, h1, lede, body, items=None, ja=None):
        url = f"{SITE}en/{slug}/"
        lds = [{"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                   {"@type": "ListItem", "position": 1, "name": "Yokohama with Kids", "item": SITE + "en/"},
                   {"@type": "ListItem", "position": 2, "name": h1, "item": url}]},
               {"@context": "https://schema.org", "@type": "WebPage", "name": h1, "url": url, "inLanguage": "en", "description": desc,
                "isPartOf": {"@type": "WebSite", "name": "KidsTrip", "url": SITE + "en/"}, "dateModified": today.isoformat()}]
        if items:
            lds.append({"@context": "https://schema.org", "@type": "ItemList", "name": h1, "numberOfItems": len(items),
                        "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n} | ({"url": u} if u else {}) for i, (n, u) in enumerate(items)]})
        ld = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>\n' for x in lds)
        jal = f'<p class="small">Japanese version with more places: <a href="{ja[0]}" hreflang="ja">{E(ja[1])}</a> (use your browser\'s translate).</p>' if ja else ""
        tr = track.replace('page: "en" + (location.hash || "").slice(0, 37)', f'page: "en/{slug}"').replace('const url = "https://kidstrip.jp/en/"', f'const url = "{url}"')
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>
{head_keep}
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{url}">
<meta property="og:title" content="{E(title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:type" content="article">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="en_US">
<meta property="og:image" content="https://kidstrip.jp/img/ogp.jpg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="KidsTrip — Yokohama with Kids">
{ld}<style>{css}
.bc {{ font-size:13px; color:var(--sub); margin:6px 0 0; }} .bc a {{ color:var(--sub); }}
table.bft {{ width:100%; border-collapse:collapse; font-size:14px; }} .bft th, .bft td {{ border-bottom:1px solid var(--line); padding:6px 4px; text-align:left; vertical-align:top; }}
.bft td {{ text-align:center; white-space:nowrap; }} .bfn {{ display:block; color:var(--sub); font-size:13px; font-weight:normal; }}
.spot {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:12px 14px; margin:10px 0; }}
</style>
</head>
<body>
<header>
  <p class="brandmark" style="margin:0 0 4px"><a href="/en/"><img src="/img/logo.webp" width="640" height="191" alt="KidsTrip — Yokohama with Kids" style="display:block;width:min(220px,58vw);height:auto"></a></p>
  <p class="bc"><a href="/en/">Yokohama with Kids</a> › {E(h1)}</p>
  <h1>{E(h1)}</h1>
  <p class="lede">{lede}</p>
  {nav}
  <div class="share"><button type="button" id="sh-native" hidden>📤 Share</button><button type="button" id="sh-copy">🔗 Copy link</button><span id="sh-msg" class="small" aria-live="polite"></span></div>
</header>
<main>
{body}
{jal}
<p><a href="/en/">← Back to the full Yokohama with Kids guide</a> (spots, events, search)</p>
</main>
{footer}
<script>
{tr}
</script>
</body>
</html>
"""

    mk = lambda v: {"Y": "✓", "N": "✕"}.get(v, "?")

    def bf_table(rows):
        return ('<table class="bft"><thead><tr><th scope="col">Place</th><th scope="col">Diaper<br>changing</th><th scope="col">Nursing<br>room</th><th scope="col">Hot<br>water</th><th scope="col">Stroller<br>rental</th></tr></thead><tbody>'
                + "".join(f'<tr><th scope="row" data-ev="{E(b["n"])}">{E(b["n"])} <span class="ja" lang="ja">{E(b["ja"])}</span>'
                          + (f'<span class="bfn">📍 {E(b["where"])}</span>' if b.get("where") else "") + (f'<span class="bfn">{E(b["note"])}</span>' if b.get("note") else "")
                          + f'</th><td>{mk(b.get("d"))}</td><td>{mk(b.get("f"))}</td><td>{mk(b.get("w"))}</td><td>{mk(b.get("s"))}</td></tr>' for b in rows) + "</tbody></table>")

    yes = lambda v: v and v not in ("?", "No", "—")

    def hotel_table(rows):
        hv = lambda v: E(v or "?")
        return ('<table class="bft hot"><thead><tr><th scope="col">Hotel</th><th scope="col">Crib</th><th scope="col">Bed guard</th><th scope="col">Kids sharing a bed</th><th scope="col">Microwave</th></tr></thead><tbody>'
                + "".join('<tr><th scope="row" data-ev="' + E(h["n"]) + '">'
                          + (f'<a href="{E(h["url"])}" target="_blank" rel="noopener">{E(h["n"])} ↗</a>' if h.get("url") else E(h["n"]))
                          + f' <span class="ja" lang="ja">{E(h["ja"])}</span>' + (f'<span class="bfn">{E(h["note"])}</span>' if h.get("note") else "")
                          + f'</th><td>{hv(h.get("c"))}</td><td>{hv(h.get("g"))}</td><td>{hv(h.get("s"))}</td><td>{hv(h.get("m"))}</td></tr>' for h in rows) + "</tbody></table>")

    def spot_card(s):
        return (f'<div class="spot" data-ev="{E(s["n"])}"><h3>{E(s["n"])} <span class="ja" lang="ja">{E(s.get("ja"))}</span></h3>'
                + (f'<p class="small">{E(AREAS.get(s.get("a"), ""))}</p>' if s.get("a") else "")
                + f'<p>{E(s.get("d"))}</p>'
                + (f'<p class="small"><b>Hours:</b> {E(s["hours"])}</p>' if s.get("hours") else "")
                + (f'<p class="small"><b>Price:</b> {E(s["price"])}</p>' if s.get("price") else "")
                + (f'<p class="small">💡 {E(s["tip"])}</p>' if s.get("tip") else "")
                + (f'<p><a href="{E(s["url"])}" target="_blank" rel="noopener">Official site ↗</a></p>' if s.get("url") else "") + "</div>")

    def by_area(rows, render):
        out = ""
        for k, lab in AREAS.items():
            rs = [r for r in rows if r.get("a") == k]
            if rs:
                out += f'<h2>{E(lab)} ({len(rs)})</h2>' + render(rs)
        rest = [r for r in rows if r.get("a") not in AREAS]
        if rest:
            out += f'<h2>Other areas ({len(rest)})</h2>' + render(rest)
        return out

    tips = _section(src, "tips")
    tip_ul = re.search(r"<ul>.*?</ul>", tips, re.S)
    tip_ul = tip_ul.group(0) if tip_ul else ""
    BF, HOTELS, SPOTS = D.get("BF", []), D.get("HOTELS", []), D.get("SPOTS", [])
    written = []

    lm_path = os.path.join(root, "tools", "en_pages.json")  # ページごとの最終更新日（中身が変わった日だけ sitemap の lastmod を変える）
    try:
        lm = json.load(open(lm_path, encoding="utf-8"))
    except Exception:
        lm = {}
    norm = lambda t: re.sub(r'"dateModified": "[^"]*"', "", t)

    def emit(slug, *a, **k):
        d = os.path.join(root, "en", slug)
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, "index.html")
        new = page(slug, *a, **k)
        old = open(f, encoding="utf-8").read() if os.path.exists(f) else ""
        if norm(old) != norm(new) or slug not in lm:
            lm[slug] = today.isoformat()
            open(f, "w", encoding="utf-8").write(new)
        written.append((f"{SITE}en/{slug}/", lm[slug]))

    # 1. 授乳室・おむつ替え
    n_f = sum(1 for b in BF if b.get("f") == "Y")
    n_w = sum(1 for b in BF if b.get("w") == "Y")
    dads = [b for b in BF if re.search(r"(?<!wo)men's restroom|fathers", (b.get("note") or "") + (b.get("where") or ""), re.I)]
    faq = ('<h2>Good to know</h2><div class="box"><ul>'
           '<li><b>Signs to look for:</b> <span lang="ja">授乳室</span> (nursing room), <span lang="ja">ベビー休憩室</span> / <span lang="ja">赤ちゃん休憩室</span> (baby room), <span lang="ja">おむつ交換台</span> (diaper changing table).</li>'
           f'<li><b>Can dads use them?</b> Some nursing rooms are women-only, but some places put changing tables in men\'s restrooms or have rooms open to fathers. In this list: {", ".join(E(b["n"]) for b in dads) or "see each note"}.</li>'
           f'<li><b>Hot water for formula:</b> {n_w} of the {len(BF)} places below have a hot-water dispenser (marked ✓ in “Hot water”).</li>'
           '</ul></div>')
    emit("nursing-rooms",
         f"Nursing Rooms & Diaper Changing in Yokohama — {len(BF)} Places by Area | KidsTrip",
         f"Where to find nursing rooms, diaper-changing tables and hot water for formula in Yokohama: {len(BF)} malls, museums, zoos and sights, with the floor and location, by area.",
         "Nursing rooms & diaper changing in Yokohama",
         f"{len(BF)} family-friendly places — malls, museums, zoos and sights — with where the baby room is, and whether there is hot water for formula ({n_f} have a nursing room). ✓ yes · ✕ no · ? not listed.",
         faq + by_area(BF, bf_table) + '<p class="meta">Source: Yokohama City barrier-free information and each facility\'s official page.</p>',
         items=[(b["n"], "") for b in BF], ja=("/spot/", "授乳室・おむつ替えのある施設（エリア別）"))

    # 2. ホテル
    emit("hotels",
         f"Family-Friendly Hotels in Yokohama — Cribs, Bed Guards & Co-sleeping ({len(HOTELS)} Hotels) | KidsTrip",
         f"Compare {len(HOTELS)} Yokohama hotels for families with babies and kids: crib, bed guard, kids sharing a bed (age and fee) and microwave, checked on each hotel's official page.",
         "Family-friendly hotels in Yokohama",
         f"{len(HOTELS)} hotels compared for babies and kids — cribs, bed guards, co-sleeping and microwaves, checked on each hotel's official FAQ or family page. Cribs and bed guards are limited: request them when you book. Tap a hotel name to open its official website. ✕ not available · ? not stated.",
         by_area(HOTELS, hotel_table),
         items=[(h["n"], h.get("url", "")) for h in HOTELS], ja=("/stay/", "子連れで泊まるホテル"))

    # 3. 雨の日
    rain = [s for s in SPOTS if "rain" in (s.get("ty") or [])]
    emit("rainy-day",
         f"Rainy Day in Yokohama with Kids — {len(rain)} Indoor Spots | KidsTrip",
         f"{len(rain)} indoor places in Yokohama for a rainy day with babies and kids: museums, indoor playgrounds, aquariums and malls, with hours, prices and tips.",
         "Rainy day in Yokohama with kids",
         f"{len(rain)} indoor spots that work on a rainy day, by area — with hours, prices and a practical tip for each.",
         by_area(rain, lambda rs: "".join(spot_card(s) for s in rs)),
         items=[(s["n"], s.get("url", "")) for s in rain], ja=("/matome/rainy/", "雨の日の屋内の遊び場（区ごと）"))

    # 4. みなとみらい
    mm_s = [s for s in SPOTS if s.get("a") == "mm"]
    mm_b = [b for b in BF if b.get("a") == "mm"]
    mm_h = [h for h in HOTELS if h.get("a") == "mm"]
    emit("minatomirai",
         f"Minato Mirai with Kids — {len(mm_s)} Spots, Nursing Rooms & Family Hotels | KidsTrip",
         f"Minato Mirai and Yokohama Station with kids: {len(mm_s)} spots, {len(mm_b)} places with nursing rooms and diaper changing, and {len(mm_h)} family-friendly hotels.",
         "Minato Mirai & Yokohama Station with kids",
         "The waterfront area most visitors stay in: flat walkways and big malls make it the easiest part of Yokohama with a stroller.",
         f'<h2>Spots kids love ({len(mm_s)})</h2>' + "".join(spot_card(s) for s in mm_s)
         + (f'<h2>Nursing rooms & diaper changing ({len(mm_b)})</h2>' + bf_table(mm_b) if mm_b else "")
         + (f'<h2>Family-friendly hotels ({len(mm_h)})</h2>' + hotel_table(mm_h) if mm_h else ""),
         items=[(s["n"], s.get("url", "")) for s in mm_s], ja=("/spot/area/mm/", "みなとみらいの授乳室・おむつ替え"))

    # 5. 救急・困ったとき
    help_box = re.search(r'<div class="box">.*?</div>', _section(src, "help"), re.S)
    emit("emergency",
         "Help & Emergencies in Yokohama with Kids — 119, Night Clinics, English Hotline | KidsTrip",
         "What to do if your child gets sick or hurt in Yokohama: 119 with interpreters, #7119 advice, the 24-hour Japan Visitor Hotline, night and holiday clinics, and pediatric emergency hospitals.",
         "Help & emergencies in Yokohama with kids",
         "Emergency numbers, English-speaking help lines, and where to take a sick child at night or on a holiday.",
         (help_box.group(0) if help_box else "") + '<h2>Before you go: 8 quick tips</h2><div class="box">' + tip_ul + "</div>",
         ja=("/#help", "困ったとき（病院・救急）"))
    json.dump(lm, open(lm_path, "w", encoding="utf-8"), indent=1, sort_keys=True)
    return written


if __name__ == "__main__":
    print("\n".join(u for u, _ in build(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
