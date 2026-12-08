#!/usr/bin/env python3
"""KidsTrip の Instagram 自動投稿。GitHub Actions（.github/workflows/social-post.yml）から動く。

  python3 tools/ig_post.py daily    … 毎朝のストーリーズ（X と同じイベントを1件。X が先に選んだものを使う）
  python3 tools/ig_post.py stop     … 中止の速報ストーリーズ（EVENTS の stop に新しく足された日）
  python3 tools/ig_post.py reel     … 金曜の「今週末5選」リール（social/weekly/金曜の日付/ の reel.mp4 と ig_caption.txt）
  python3 tools/ig_post.py seed     … いまある stop を投稿済みにするだけ
  python3 tools/ig_post.py refresh  … アクセストークンを延ばして表示する（ワークフローが Secrets に入れ直す）
  python3 tools/ig_post.py image daily|stop  … ストーリーズの画像だけ作る（確認用。/tmp に出す）

Instagram API with Instagram Login（graph.instagram.com）を使う。鍵は環境変数 IG_TOKEN。
鍵がないとき、または IG_DRY_RUN=1 のときは投稿しない（画像は作る）。
ストーリーズの画像は social/ig/ に保存して push し、raw.githubusercontent.com のアドレスを Instagram に渡す。
リールの動画は GitHub Pages（https://kidstrip.jp/social/weekly/…/reel.mp4）から渡す（金曜の朝に commit しておく）。
"""
import datetime as dt, json, os, subprocess, sys, textwrap, time, urllib.parse, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import x_post as X  # 日付・イベントの選び方・文の作り方は X と共通

ROOT = X.ROOT
STATE = ROOT / "tools" / "ig_posted.json"
XSTATE = ROOT / "tools" / "x_posted.json"
OUTDIR = ROOT / "social" / "ig"
RAW = "https://raw.githubusercontent.com/hid-git/yokohama-odekake/main/"
API = "https://graph.instagram.com/v21.0"
FONT_B = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
FONT_R = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"daily": {}, "stop": [], "reel": []}


def save_state(st):
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


# ---- ストーリーズの画像（1080x1920） ----
def wrap(draw, text, font, width, max_lines):
    lines, cur = [], ""
    for ch in text:
        if draw.textlength(cur + ch, font=font) > width and ch not in "、。，．）」』・…ー":
            lines.append(cur); cur = ch
            if len(lines) == max_lines:
                lines[-1] = lines[-1][:-1] + "…"
                return lines
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def story_image(ev, ids, when_label, kind, reason=""):
    from PIL import Image, ImageDraw, ImageFont
    W, H = 1080, 1920
    accent = (200, 66, 58) if kind == "stop" else (47, 158, 110)
    im = Image.new("RGB", (W, H), (255, 248, 238))
    d = ImageDraw.Draw(im)
    F = lambda size, bold=True: ImageFont.truetype(FONT_B if bold else FONT_R, size, index=0)
    # 上の帯
    d.rectangle([0, 0, W, 330], fill=accent)
    hw = when_label.split(" ")[0] if when_label.startswith(("今日", "あした")) else "今週"
    head = "中止のお知らせ" if kind == "stop" else f"{hw}のおでかけ"
    d.text((W // 2, 150), head, font=F(96), fill="white", anchor="mm")
    d.text((W // 2, 262), "KidsTrip｜横浜の子連れおでかけ", font=F(40, False), fill="white", anchor="mm")
    # イベントの画像（og/ID.jpg、1200x630）
    pid = ev.get("id") or ids.get(ev["t"])
    y = 400
    og = ROOT / "og" / f"{pid}.jpg"
    if pid and og.exists():
        o = Image.open(og).convert("RGB").resize((960, 504))
        im.paste(o, (60, y))
        if kind == "stop":
            st = Image.new("RGBA", (520, 200), (0, 0, 0, 0))
            sd = ImageDraw.Draw(st)
            sd.rounded_rectangle([6, 6, 514, 194], radius=24, outline=(200, 66, 58, 255), width=14, fill=(255, 255, 255, 215))
            sd.text((260, 100), "中止", font=F(130), fill=(200, 66, 58, 255), anchor="mm")
            st = st.rotate(12, expand=True)
            im.paste(st, (W // 2 - st.width // 2, y + 252 - st.height // 2), st)
        y += 504 + 60
    # 文
    x0, tw = 80, W - 210
    if kind == "stop":
        d.text((x0, y), f"{when_label}は{reason}", font=F(60), fill=accent); y += 100
    else:
        d.text((x0, y), when_label, font=F(56), fill=accent); y += 90
    for ln in wrap(d, ev["t"], F(64), tw, 3):
        d.text((x0, y), ln, font=F(64), fill=(35, 48, 63)); y += 86
    y += 16
    price = "無料" if ev.get("price") == "free" else X.short(ev.get("priceText"), 18)
    info = "・".join(filter(None, [ev.get("ward"), price, X.short(X.age_label(ev.get("ageText")), 16)]))
    for ln in wrap(d, info, F(42, False), tw, 2):
        d.text((x0, y), ln, font=F(42, False), fill=(70, 80, 95)); y += 62
    if kind != "stop":
        y += 24
        for ln in wrap(d, ev.get("sum", ""), F(40, False), tw, 4):
            d.text((x0, y), ln, font=F(40, False), fill=(70, 80, 95)); y += 60
    else:
        y += 24
        for ln in wrap(d, "主催・会場の公式の発表より。ほかの日の開催や振替は公式ページで確かめてください。", F(38, False), tw, 3):
            d.text((x0, y), ln, font=F(38, False), fill=(70, 80, 95)); y += 58
    # 下
    d.rectangle([0, H - 230, W, H], fill=(255, 255, 255))
    d.text((W // 2, H - 150), "くわしくは kidstrip.jp", font=F(56), fill=accent, anchor="mm")
    d.text((W // 2, H - 75), "プロフィールのリンクから", font=F(36, False), fill=(110, 120, 130), anchor="mm")
    return im


# ---- Instagram API ----
def token():
    return os.environ.get("IG_TOKEN", "")


def dry():
    return os.environ.get("IG_DRY_RUN") == "1" or not token()


def api(method, path, **params):
    params["access_token"] = token()
    data = urllib.parse.urlencode(params).encode()
    url = f"{API}/{path}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + data.decode())
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode()[:800].replace(token(), "***") if token() else e.read().decode()[:800]
        raise SystemExit(f"Instagram API のエラー {e.code}: {body}")


def publish(media_type, url_key, url, caption=None):
    me = api("GET", "me", fields="user_id,username")
    uid = me.get("user_id") or me.get("id")
    p = {"media_type": media_type, url_key: url}
    if caption:
        p["caption"] = caption
    if media_type == "REELS":
        p["share_to_feed"] = "true"
    c = api("POST", f"{uid}/media", **p)["id"]
    for _ in range(60):  # 動画の処理を待つ（最大10分）
        s = api("GET", c, fields="status_code").get("status_code")
        if s == "FINISHED":
            break
        if s == "ERROR":
            raise SystemExit("Instagram 側で処理に失敗しました（画像・動画の形式を確かめる）")
        time.sleep(10)
    r = api("POST", f"{uid}/media_publish", creation_id=c)
    print("Instagram に投稿しました:", me.get("username"), r)
    return True


def push_file(path, msg):
    """画像を commit して push し、raw のアドレスで読めるまで待つ。"""
    rel = path.relative_to(ROOT).as_posix()
    subprocess.run(["git", "add", rel], cwd=ROOT, check=True)
    subprocess.run(["git", "-c", "user.name=kidstrip-bot", "-c", "user.email=info@kidstrip.jp", "commit", "-q", "-m", msg], cwd=ROOT, check=True)
    for _ in range(3):
        if subprocess.run(["git", "pull", "--rebase", "-q"], cwd=ROOT).returncode == 0 and \
           subprocess.run(["git", "push", "-q"], cwd=ROOT).returncode == 0:
            break
        time.sleep(5)
    url = RAW + urllib.parse.quote(rel)
    for _ in range(12):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=20) as r:
                if r.status == 200:
                    return url
        except Exception:
            pass
        time.sleep(5)
    return url


def story(ev, ids, when_label, kind, name, reason=""):
    OUTDIR.mkdir(parents=True, exist_ok=True)
    im = story_image(ev, ids, when_label, kind, reason)
    path = OUTDIR / name
    im.save(path, "JPEG", quality=88)
    if dry():
        print("---- 投稿しない（DRY RUN／鍵なし）----", path)
        return False
    url = push_file(path, f"Instagramのストーリーズの画像（自動）：{name}")
    return publish("STORIES", "image_url", url)


def when(x, today):
    gap = (x - today).days
    return "今日" if gap == 0 else ("あした" if gap == 1 else X.label(x))


def daily(events, ids, st, today):
    key = today.isoformat()
    if key in st["daily"]:
        print("今日はもう投稿済み"); return False
    xs = json.loads(XSTATE.read_text(encoding="utf-8")) if XSTATE.exists() else {"daily": {}}
    pick = xs.get("daily", {}).get(key)
    ev, x = None, None
    if pick:  # X が選んだものと同じイベント
        for e in events:
            if (ids.get(e["t"]) or e["t"]) == pick:
                for md in e.get("days", []):
                    dd = X.to_date(md, today)
                    if 0 <= (dd - today).days <= 6 and not (e.get("stop") or {}).get(md):
                        ev, x = e, dd; break
            if ev: break
    if not ev:
        c = X.pick_daily(events, ids, today, set(st["daily"].values()))
        if not c:
            print("投稿できるイベントがない"); return False
        _, _, x, _, ev = c
    w = when(x, today)
    w = f"{w} {X.label(x)}" if w in ("今日", "あした") else w
    if story(ev, ids, w, "daily", f"{key}-daily.jpg"):
        st["daily"][key] = ids.get(ev["t"]) or ev["t"]
        return True
    return False


def stops(events, ids, st, today, seed=False):
    done, ch = set(st["stop"]), False
    for e in events:
        for md, why in (e.get("stop") or {}).items():
            k = f"{ids.get(e['t']) or e['t']}|{md}"
            if k in done:
                continue
            x = X.to_date(md, today)
            if seed or x < today:
                st["stop"].append(k); done.add(k); ch = True; continue
            if story(e, ids, X.label(x), "stop", f"{today.isoformat()}-stop-{len(st['stop'])}.jpg", why):
                st["stop"].append(k); done.add(k); ch = True
    return ch


def reel(st, today):
    folder = ROOT / "social" / "weekly" / today.isoformat()
    mp4, cap = folder / "reel.mp4", folder / "ig_caption.txt"
    if (folder / "HOLD").exists():
        print("HOLD があるので投稿しない"); return False
    if not (mp4.exists() and cap.exists()):
        print("今日のリールの素材がない:", folder); return False
    if today.isoformat() in st["reel"]:
        print("もう投稿済み"); return False
    caption = cap.read_text(encoding="utf-8").strip()
    url = f"{X.SITE}/social/weekly/{today.isoformat()}/reel.mp4"
    if dry():
        print("---- 投稿しない（DRY RUN／鍵なし）----", url, "\n" + caption); return False
    if publish("REELS", "video_url", url, caption):
        st["reel"].append(today.isoformat()); return True
    return False


def refresh():
    if not token():
        raise SystemExit("IG_TOKEN がない")
    q = urllib.parse.urlencode({"grant_type": "ig_refresh_token", "access_token": token()})
    with urllib.request.urlopen(f"https://graph.instagram.com/refresh_access_token?{q}", timeout=30) as r:
        j = json.loads(r.read().decode())
    print(j["access_token"])  # ワークフローがこれを Secrets に入れ直す（ログには出さない）
    print(f"あと {int(j.get('expires_in', 0)) // 86400} 日有効", file=sys.stderr)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "daily"
    today = dt.datetime.now(X.JST).date()
    if mode == "refresh":
        return refresh()
    events, ids, st = X.load_events(), X.event_ids(), load_state()
    if mode == "image":  # 確認用
        kind = sys.argv[2] if len(sys.argv) > 2 else "daily"
        c = X.pick_daily(events, ids, today, set())
        e = c[4] if kind == "daily" else next(e for e in events if e.get("stop"))
        story_image(e, ids, "今日 " + X.label(today), kind, "雨で中止").save(f"/tmp/ig_{kind}.jpg", quality=88)
        print(f"/tmp/ig_{kind}.jpg"); return
    if mode == "daily":
        ch = daily(events, ids, st, today)
    elif mode == "stop":
        ch = stops(events, ids, st, today)
    elif mode == "seed":
        ch = stops(events, ids, st, today, seed=True) or not STATE.exists()
    elif mode == "reel":
        ch = reel(st, today)
    else:
        sys.exit("mode は daily / stop / reel / seed / refresh / image")
    lim = (today - dt.timedelta(days=60)).isoformat()
    st["daily"] = {k: v for k, v in st["daily"].items() if k >= lim}
    if ch:
        save_state(st)


if __name__ == "__main__":
    main()
