#!/usr/bin/env python3
"""KidsTrip の LINE 公式アカウントの金曜の配信（自動）。GitHub Actions（.github/workflows/social-post.yml）から動く。

  python3 tools/line_post.py weekly   … social/weekly/今日の日付/line.txt を友だち全員に配信（broadcast）
  python3 tools/line_post.py quota    … 今月の無料枠と使った数を表示

Messaging API を使う。鍵は環境変数 LINE_TOKEN（チャネルアクセストークン（長期））。
鍵がないとき、または LINE_DRY_RUN=1 のときは送らずに文を表示するだけ。
同じ金曜には1回しか送らない（tools/line_sent.json に残す）。social/weekly/日付/HOLD があれば送らない。
送る前に、今月の残りの通数が友だちの数より少ないときは送らずに止める（月200通の無料枠を超えないため）。
"""
import datetime as dt, json, os, sys, urllib.request, uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "tools" / "line_sent.json"
JST = dt.timezone(dt.timedelta(hours=9))
API = "https://api.line.me/v2/bot"


def call(method, path, body=None, headers=None):
    h = {"Authorization": f"Bearer {os.environ['LINE_TOKEN']}"}
    if body is not None:
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    req = urllib.request.Request(f"{API}/{path}", data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            t = r.read().decode()
            return json.loads(t) if t else {}
    except urllib.error.HTTPError as e:
        raise SystemExit(f"LINE API のエラー {e.code}: {e.read().decode()[:500]}")


def quota(today):
    q = call("GET", "message/quota")
    used = call("GET", "message/quota/consumption").get("totalUsage", 0)
    y = (today - dt.timedelta(days=2)).strftime("%Y%m%d")  # 友だち数は前々日の分なら必ず出る
    f = call("GET", f"insight/followers?date={y}")
    friends = f.get("targetedReaches") or f.get("followers") or 0
    limit = q.get("value") if q.get("type") == "limited" else None
    return limit, used, friends


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "weekly"
    today = dt.datetime.now(JST).date()
    has_key = bool(os.environ.get("LINE_TOKEN"))
    if mode == "quota":
        if not has_key:
            sys.exit("LINE_TOKEN がない")
        print("無料枠・使った数・友だち（届く人）:", quota(today)); return
    folder = ROOT / "social" / "weekly" / today.isoformat()
    txt = folder / "line.txt"
    if (folder / "HOLD").exists():
        print("HOLD があるので送らない"); return
    if not txt.exists():
        print("今日の配信文がない:", txt); return
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"sent": []}
    if today.isoformat() in st["sent"]:
        print("もう送った"); return
    text = txt.read_text(encoding="utf-8").strip()
    if os.environ.get("LINE_DRY_RUN") == "1" or not has_key:
        print("---- 送らない（DRY RUN／鍵なし）----\n" + text); return
    limit, used, friends = quota(today)
    print(f"今月の無料枠 {limit}・使った数 {used}・届く人 {friends}")
    if limit is not None and used + friends > limit:
        raise SystemExit(f"今月の残り（{limit - used}通）が届く人（{friends}人）より少ないので送らない。有料プランか回数を見直す")
    call("POST", "message/broadcast", {"messages": [{"type": "text", "text": text[:5000]}]},
         {"X-Line-Retry-Key": str(uuid.uuid5(uuid.NAMESPACE_URL, "kidstrip-line-" + today.isoformat()))})
    print("LINE で配信しました")
    st["sent"].append(today.isoformat())
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
