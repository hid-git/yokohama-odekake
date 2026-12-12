#!/usr/bin/env python3
"""サイトの大きさを1日1行で tools/stats.csv に残す（build_pages.py の最後に呼ばれる。同じ日は上書き）。

列：
  date            日付
  events          日にちのあるイベント（kind:"limited"）の全部（3月末までの先の分も含む）
  events_2m       そのうち対象期間（DATES の日にち）に開かれるもの ＝ 情報の鮮度の目安
  play            通年の遊び場（ongoing で freeplay/paidplay/animal/ride）
  ongoing_other   通年のそのほかの施設
  ev_geo_pct      イベント・通年施設のうち会場の位置（VENUE_GEO）があるものの割合％
  spots           授乳室・おむつ替えのある施設（BABY）
  spot_addr       そのうち住所（SPOT_ADDR）が入っているもの
  shops           子連れで行けるお店（KIDS_SHOPS）
  clothes         ベビー服・子ども服・靴のお店（CLOTHES）
  facilities      施設をさがすの施設（tools/facilities.json）
"""
import csv, datetime, json, os, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tools", "stats.csv")
COLS = ["date", "events", "events_2m", "play", "ongoing_other", "ev_geo_pct", "spots", "spot_addr", "shops", "clothes", "facilities"]

JS = r"""
const fs = require('fs');
global.window = {}; global.document = {};
eval((fs.readFileSync(process.argv[1], 'utf8') + '\n' + fs.readFileSync(process.argv[1].replace(/data\.js$/, 'data-more.js'), 'utf8')).replace(/^const |^let /gm, 'var '));
const dates = new Set(DATES.map(d => d.k));
const lim = EVENTS.filter(e => e.kind === 'limited');
const ong = EVENTS.filter(e => e.kind === 'ongoing');
const play = ong.filter(e => e.freeplay || e.paidplay || e.animal || e.ride);
const geo = EVENTS.filter(e => VENUE_GEO.some(([re]) => re.test((e.venue || '') + ' ' + e.t)));
const spots = Object.values(BABY).flat();
console.log(JSON.stringify({
  events: lim.length,
  events_2m: lim.filter(e => (e.days || []).some(d => dates.has(d))).length,
  play: play.length,
  ongoing_other: ong.length - play.length,
  ev_geo_pct: Math.round(geo.length / EVENTS.length * 1000) / 10,
  spots: spots.length,
  spot_addr: spots.filter(s => SPOT_ADDR[s.n]).length,
  shops: KIDS_SHOPS.length,
  clothes: CLOTHES.length,
}));
"""


def main():
    r = subprocess.run(["node", "-e", JS, os.path.join(ROOT, "js", "data.js")], capture_output=True, text=True)
    if r.returncode != 0:
        print("stats: 数えられませんでした", r.stderr[-300:])
        return
    row = json.loads(r.stdout.strip().splitlines()[-1])
    fac = json.load(open(os.path.join(ROOT, "tools", "facilities.json"), encoding="utf-8"))
    row["facilities"] = len(fac if isinstance(fac, list) else fac.get("items", []))
    row["date"] = datetime.date.today().isoformat()
    rows = []
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            rows = [x for x in csv.DictReader(f) if x["date"] != row["date"]]
    rows.append({k: row.get(k, "") for k in COLS})
    rows.sort(key=lambda x: x["date"])
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    prev = rows[-2] if len(rows) > 1 else None
    def diff(k):
        return "" if not prev else f"({int(float(row[k]) - float(prev[k])):+d})" if k != "ev_geo_pct" else f"({float(row[k]) - float(prev[k]):+.1f})"
    print("規模  イベント{}{} 対象期間{}{} 遊び場{}{} 施設{}{} 位置{}%{} 授乳室など{}{}（住所{}） お店{}{}".format(
        row["events"], diff("events"), row["events_2m"], diff("events_2m"), row["play"], diff("play"),
        row["ongoing_other"], diff("ongoing_other"), row["ev_geo_pct"], diff("ev_geo_pct"),
        row["spots"], diff("spots"), row["spot_addr"], row["shops"], diff("shops")))


if __name__ == "__main__":
    main()
