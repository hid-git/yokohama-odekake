#!/usr/bin/env python3
"""しばらく確かめ直していない（asof が古い）項目を、近く開かれる順に出す。

  python3 tools/stale.py            # イベントは21日・通年施設は60日より古いもの（カードの「少し前の情報です」と同じ。2026年12月30日、利用者と決めた）
  python3 tools/stale.py 7 --json   # 7日より古いもの、JSONで
毎朝の更新で上から10件ずつ公式で開き直し、変わっていなければ asof だけ今日にする（CLAUDE.md の 3.5）。
"""
import datetime, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = r"""
const fs = require('fs'); global.window = {}; global.document = {};
eval((fs.readFileSync(process.argv[1], 'utf8') + '\n' + fs.readFileSync(process.argv[1].replace(/data\.js$/, 'data-more.js'), 'utf8')).replace(/^const |^let /gm, 'var '));
console.log(JSON.stringify(EVENTS.map(e => ({t: e.t, kind: e.kind, days: e.days || [], asof: e.asof || '', url: e.url || '', src: e.src || ''}))));
"""


def main():
    arg = next((a for a in sys.argv[1:] if a.isdigit()), None)
    lim_old, ong_old = (int(arg), int(arg)) if arg else (21, 60)
    today = datetime.date.today()
    ev = json.loads(subprocess.run(["node", "-e", JS, os.path.join(ROOT, "js", "data.js")], capture_output=True, text=True, check=True).stdout)

    def asof(s):
        import re
        m = re.search(r"(\d{4})年(\d+)月(\d+)日", s)
        return datetime.date(int(m[1]), int(m[2]), int(m[3])) if m else None

    def nextday(days):
        out = []
        for d in days:
            try:
                m, dd = map(int, d.split("/"))
            except ValueError:
                continue
            y = today.year if m >= today.month - 6 else today.year + 1
            dt = datetime.date(y, m, dd)
            if dt >= today:
                out.append(dt)
        return min(out) if out else None

    rows = []
    for e in ev:
        a = asof(e["asof"])
        age = (today - a).days if a else 999
        if age <= (lim_old if e["kind"] == "limited" else ong_old):
            continue
        nd = nextday(e["days"]) if e["kind"] == "limited" else None
        rows.append({**e, "age": age, "next": nd.isoformat() if nd else ""})
    rows.sort(key=lambda r: (r["kind"] != "limited", r["next"] or "9999", -r["age"]))
    if "--json" in sys.argv:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    lim = [r for r in rows if r["kind"] == "limited"]
    print(f"イベント{lim_old}日・通年施設{ong_old}日より古い：イベント{len(lim)}件・通年施設{len(rows) - len(lim)}件")
    for r in rows:
        print(f"{r['next'] or '通年':10} {r['age']:3}日前 {r['t'][:40]} | {r['url']}")


if __name__ == "__main__":
    main()
