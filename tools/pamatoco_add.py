#!/usr/bin/env python3
"""パマトコのハマハグ協賛店舗・施設（利用者が送った検索結果・くわしいページの画面）を BABY に足す。
使い方: python3 tools/pamatoco_add.py rows.tsv
rows.tsv: エリアキー<TAB>名前<TAB>区<TAB>町名番地<TAB>建物・階(空可)<TAB>種類のひとこと<TAB>where<TAB>d<TAB>f<TAB>w<TAB>ex（｜区切り）<TAB>note のつづき<TAB>url
d/f/w は true/false/null。住所は国土地理院の住所検索で引き、番・号まで合ったときだけ SPOT_GEO に入れる。SPOT_ADDR にも入れる。
"""
import sys, json, re, urllib.parse, urllib.request, datetime
P = "js/data.js"; T = datetime.date.today()
SRC = f'src:"パマトコ（横浜市子育て応援アプリ）のハマハグ協賛店舗・施設のページ。利用者が送った画面（{T.year}年{T.month}月{T.day}日）"'
s = open(P).read(); geo = []; addr = []
for line in open(sys.argv[1]):
    line = line.rstrip("\n")
    if not line or line.startswith("#"): continue
    area, n, ward, st, sub, kind, where, d, f, w, ex, more, url = line.split("\t")
    if f'n:"{n}"' in s: print("すでにある:", n); continue
    exl = [x for x in ex.split("｜") if x] + ["ハマハグ協賛（パマトコ）"]
    note = f"{ward}{st}{(' ' + sub) if sub else ''}。{kind}。{more}（パマトコのハマハグ協賛のページ）。"
    ent = f'    {{ n:"{n}", where:"{where}", d:{d}, f:{f}, w:{w}, ex:{json.dumps(exl, ensure_ascii=False)},\n      note:"{note}", url:"{url or "https://pamatoco.city.yokohama.lg.jp/"}", {SRC} }},\n'
    key = f'  "{area}": [\n'; assert s.count(key) == 1, area
    s = s.replace(key, key + ent, 1)
    try:
        dd = json.load(urllib.request.urlopen("https://msearch.gsi.go.jp/address-search/AddressSearch?q=" + urllib.parse.quote(f"横浜市{ward}{st}"), timeout=15))
        t = dd[0]["properties"]["title"]; lon, lat = dd[0]["geometry"]["coordinates"]
        if re.search(r"(番|号)", t): geo.append(f'  "{n}":[{lat:.6f},{lon:.6f}], /* 国土地理院の住所検索：{t}（{T.isoformat()}） */\n')
        print("追加:", n, t)
    except Exception as e: print("追加:", n, "位置なし", e)
    addr.append(f'  "{n}": {{ ward:"{ward}", st:"{st}"{(", sub:" + json.dumps(sub, ensure_ascii=False)) if sub else ""}, src:"https://pamatoco.city.yokohama.lg.jp/", via:"パマトコのハマハグ協賛店舗・施設のページ（利用者が送った画面、{T.isoformat()}）", checked:"{T.isoformat()}" }},\n')
s = s.replace("const SPOT_GEO = {\n", "const SPOT_GEO = {\n" + "".join(geo), 1)
open(P, "w").write(s)
# 施設の住所（SPOT_ADDR）は 2026年12月12日から js/data-more.js にある
M = "js/data-more.js"; m = open(M).read()
assert m.count("const SPOT_ADDR = {\n") == 1
m = m.replace("const SPOT_ADDR = {\n", "const SPOT_ADDR = {\n" + "".join(addr), 1)
open(M, "w").write(m)
