#!/usr/bin/env python3
"""中身が薄くて noindex になっているページ（tools/pages.json の thin）を出す。
毎朝の更新で上から5件を公式で確かめて埋める（場所（何階）・おむつ替え・授乳室・お湯・説明）。
コンビニ・駅・銀行など同じ形のものは後に回し、モール・公共施設・お店を先に出す。"""
import json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
p = json.load(open(os.path.join(ROOT, "tools", "pages.json"), encoding="utf-8"))
LATER = re.compile(r"セブン|ローソン|ファミリーマート|ミニストップ|駅|銀行|信用金庫|JA |ＪＡ|保育園|ナーサリー")
rows = []
for kind in ("spot", "event"):
    for pid, v in p.get(kind, {}).items():
        if v.get("thin") and not v.get("ended"):
            n = v.get("name", "")
            rows.append((1 if LATER.search(n) else 0, kind, v.get("chars", 0), n, f"/{kind}/{pid}/"))
rows.sort()
n = int(sys.argv[1]) if len(sys.argv) > 1 else 30
print(f"noindex（中身が薄い）：施設{sum(1 for r in rows if r[1]=='spot')}・イベント{sum(1 for r in rows if r[1]=='event')}ページ")
for r in rows[:n]:
    print(f"{r[1]:5} {r[3]}  {r[4]}")
