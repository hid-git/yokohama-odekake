#!/usr/bin/env python3
"""かながわ子育て応援パスポートの協力施設（利用者が送った検索結果の画面）を BABY に足す。
使い方: python3 tools/kpass_add.py rows.tsv
rows.tsv: 1行1件「エリアキー<TAB>名前<TAB>住所（横浜市○区…）<TAB>業種のひとこと<TAB>応援サービス（空白区切り）」
- 住所は国土地理院の住所検索で引き、番地まで合ったときだけ SPOT_GEO に入れる。
- 同じ名前がすでにあれば飛ばす。
"""
import sys, json, re, urllib.parse, urllib.request, datetime
P = "js/data.js"
TODAY = datetime.date.today()
SRC = 'src:"かながわ子育て応援パスポート（神奈川県の子育て家庭の外出応援サイト）の協力施設情報。利用者が送った検索結果の画面（%d年%d月%d日）"' % (TODAY.year, TODAY.month, TODAY.day)
URL = 'url:"https://www.pref.kanagawa.jp/docs/sy8/kosodateshien.html"'

def geo(addr):
    q = urllib.parse.quote(addr.split("　")[0].split(" ")[0])
    try:
        d = json.load(urllib.request.urlopen("https://msearch.gsi.go.jp/address-search/AddressSearch?q=" + q, timeout=15))
    except Exception:
        return None, ""
    if not d: return None, ""
    t = d[0]["properties"]["title"]; lon, lat = d[0]["geometry"]["coordinates"]
    if not re.search(r"[0-9０-９]+(番|号)", t): return None, t
    return [round(lat, 6), round(lon, 6)], t

s = open(P).read()
geo_lines = []
for line in open(sys.argv[1]):
    line = line.rstrip("\n")
    if not line or line.startswith("#"): continue
    area, n, addr, kind, sv = line.split("\t")
    if f'n:"{n}"' in s:
        # すでにある施設：お湯の提供が登録されていて、w が null なら true にする
        if "粉ミルク用のお湯" in sv:
            i = s.index(f'n:"{n}"'); j = s.index("\n", i)
            row = s[i:j]
            if "w:null" in row:
                s = s[:i] + row.replace("w:null", "w:true", 1) + s[j:]
                print("お湯を○に:", n); continue
        print("すでにある:", n); continue
    f = "授乳・調乳スペース" in sv; d = "おむつ替えスペース" in sv; w = "粉ミルク用のお湯" in sv
    parts = []
    if f: parts.append("授乳・調乳スペース")
    if d: parts.append("おむつ替えスペース")
    where = "／".join(parts) + "（場所は公式ページに記載なし）"
    ex = [x for x in ["キッズコーナー", "子ども用トイレ・ベビーキープ", "粉ミルク用のお湯の提供", "ベビーカーの貸し出し", "ベビーカーのままでの入店配慮", "荷物一時預かり", "離乳食の温め", "離乳食・幼児食の持込可", "離乳食・お子様メニューあり", "ベビーチェアあり", "宅配無料・割引"] if x in sv]
    short = addr.replace("横浜市", "")
    note = f"{short}。{kind}。かながわ子育て応援パスポートの協力施設で、{'、'.join(parts + ex)}があると登録されている（場所・使い方は店で確かめて）。"
    ent = f'    {{ n:"{n}", where:"{where}", d:{str(d).lower() if d else "null"}, f:{str(f).lower() if f else "null"}, w:{"true" if w else "null"}, ex:{json.dumps(ex, ensure_ascii=False)},\n      note:"{note}", {URL}, {SRC} }},\n'
    key = f'  "{area}": [\n'
    assert s.count(key) == 1, area
    s = s.replace(key, key + ent, 1)
    g, t = geo(addr)
    if g:
        geo_lines.append(f'  "{n}":[{g[0]},{g[1]}], /* 国土地理院の住所検索：{t}（{TODAY.isoformat()}） */\n')
    print("追加:", n, g, t)
if geo_lines:
    s = s.replace("const SPOT_GEO = {\n", "const SPOT_GEO = {\n" + "".join(geo_lines), 1)
open(P, "w").write(s)
