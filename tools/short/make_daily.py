"""毎日のYouTubeショート（1件だけ・約11秒）を作る。利用者がその日の夕方〜夜にYouTubeへ手で載せる（利用者と決めた、2026年12月19日。
ショートは見られるまで数時間〜1日かかるので「今日これから」ではなく「あした」のイベントを、親があしたの予定を考える夜に出す）。

使い方：python3 tools/short/make_daily.py [YYYY-MM-DD]
  あした開かれる limited から1件（なければあさって）を、Xと同じ点のつけ方（人が集まる会場・キャラクター・無料など）で選ぶ。
  その朝にXで紹介したものと、今までにショートにしたもの（tools/yt_picked.json）は選ばない。
  出力：social/daily/日付/short.mp4・youtube.txt（タイトルと説明）と social/daily/latest.json（https://kidstrip.jp/yt/ が読む）。
  7日より前のフォルダは消す（リポジトリが重くならないように）。
作り：最初の1枚で「いつ・どこ・何」が大きく分かる形（ショートは最初の1〜2秒で見続けるかが決まるため）。
  ①題名の画面 3.2秒 → ②くわしく（OG画像・場所・時間・料金）4.8秒 → ③最後の画面 2.8秒。どれもゆっくりなめらかに寄る（Pillow で1フレームずつ作る）。
文はすべて js/data.js の内容から（推測しない）。BGM は tools/short/bgm.py（自作の曲）。
"""
import datetime as dt, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import x_post as X  # noqa: E402

W, H = 1080, 1920
FONT_B = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
FONT_R = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
ACC = [(232, 93, 74), (58, 123, 213), (47, 158, 110), (212, 160, 23), (138, 92, 209), (224, 116, 43)]
DURS = [3.2, 4.8, 2.8]
KEEP_DAYS = 7


def F(size, bold=True):
    from PIL import ImageFont
    return ImageFont.truetype(FONT_B if bold else FONT_R, size, index=0)


def wrap(d, text, font, width, max_lines):
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur); cur = ""; continue
        if d.textlength(cur + ch, font=font) > width and ch not in "、。）」』・…ーっゃゅょ":
            lines.append(cur); cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][:-1] + "…"
    return lines


def fit_title(d, t, width, sizes=(124, 112, 100, 90, 80, 72), max_lines=4):
    # 最後の行が2〜3字だけ残る（「てくる」など）のを避け、ひとつ小さい字にする
    for s in sizes:
        ls = wrap(d, t, F(s), width, 99)
        if len(ls) <= max_lines and (len(ls) == 1 or len(ls[-1]) >= 5 or s == sizes[-1]):
            return s, ls
    s = sizes[-1]
    return s, wrap(d, t, F(s), width, max_lines)


def split_title(t):
    """「題名（会場）」を題名と会場に分ける（1枚目は題名を大きく、会場は下に）。"""
    if t.endswith("）") and "（" in t:
        i = t.rfind("（")
        return t[:i], t[i + 1:-1]
    return t, ""


def chips(e):
    out = []
    if e.get("price") == "free":
        out.append("無料")
    if e.get("resv") is False:
        out.append("予約なし")
    a = e.get("age") or []
    if a and a[0] == 0 and (len(a) < 2 or a[1] >= 1):
        out.append("0歳から")
    if e.get("rain") == "ok" and "屋内" in (e.get("place") or ""):
        out.append("雨でもOK")
    return out[:3]


def bg(color):
    from PIL import Image
    im = Image.new("RGB", (W, H), (255, 249, 240))
    return im


def frame1(e, when, acc):
    from PIL import ImageDraw
    im = bg(acc); d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 360], fill=acc)
    d.text((W // 2, 150), when, font=F(104), fill="white", anchor="mm")
    d.text((W // 2, 272), f"横浜・{e.get('ward', '')}", font=F(64), fill="white", anchor="mm")
    title, venue = split_title(e["t"])
    s, ls = fit_title(d, title, W - 170)
    vls = wrap(d, venue, F(54, False), W - 160, 2) if venue else []
    cs = chips(e)
    total = len(ls) * int(s * 1.28) + len(vls) * 82 + (154 if cs else 0)
    y = 360 + max(60, (H - 360 - 300 - total) // 2)   # 帯の下と下の名前のあいだの真ん中に
    for ln in ls:
        d.text((W // 2, y), ln, font=F(s), fill=(35, 48, 63), anchor="ma"); y += int(s * 1.28)
    for ln in vls:
        y += 10
        d.text((W // 2, y), ln, font=F(54, False), fill=(90, 100, 112), anchor="ma"); y += 72
    y += 50
    if cs:
        f = F(58); pad = 34; gap = 26
        ws = [d.textlength(c, font=f) + pad * 2 for c in cs]
        x = (W - (sum(ws) + gap * (len(cs) - 1))) / 2
        for c, w in zip(cs, ws):
            d.rounded_rectangle([x, y, x + w, y + 104], radius=52, fill="white", outline=acc, width=6)
            d.text((x + w / 2, y + 52), c, font=f, fill=acc, anchor="mm"); x += w + gap
    d.text((W // 2, H - 190), "横浜の子連れおでかけ", font=F(50, False), fill=(110, 120, 130), anchor="mm")
    d.text((W // 2, H - 115), "KidsTrip", font=F(64), fill=acc, anchor="mm")
    return im


def frame2(e, pid, acc, asof):
    from PIL import Image, ImageDraw
    im = bg(acc); d = ImageDraw.Draw(im)
    y = 300
    og = ROOT / "og" / f"{pid}.jpg"
    if pid and og.exists():
        o = Image.open(og).convert("RGB")
        o = o.resize((960, int(960 * o.height / o.width)))
        im.paste(o, ((W - 960) // 2, y)); y += o.height + 70
    rows = [("場所", e.get("venue", "")), ("時間", e.get("time", "")), ("料金", e.get("priceText", "")), ("対象", X.age_label(e.get("ageText", "")))]
    for k, v in rows:
        v = (v or "").strip()
        if not v:
            continue
        d.rounded_rectangle([60, y, 210, y + 76], radius=18, fill=acc)
        d.text((135, y + 38), k, font=F(44), fill="white", anchor="mm")
        ls = wrap(d, v, F(48, False), W - 300, 2)
        yy = y + 6
        for ln in ls:
            d.text((240, yy), ln, font=F(48, False), fill=(35, 48, 63)); yy += 66
        y = max(y + 96, yy + 24)
        if y > H - 520:
            break
    s = X.short_sent(e.get("sum"), 60)
    if s and y < H - 420:
        y += 20
        for ln in wrap(d, s, F(50), W - 140, 4):
            d.text((70, y), ln, font=F(50), fill=(60, 70, 85)); y += 72
    d.text((W // 2, H - 120), f"{asof}時点の公式情報から。行く前に公式ページで確かめてね", font=F(32, False), fill=(120, 130, 140), anchor="mm")
    return im


def frame3(acc):
    from PIL import Image, ImageDraw
    im = bg(acc); d = ImageDraw.Draw(im)
    logo = ROOT / "img" / "logo.webp"
    y = 430
    try:
        lg = Image.open(logo).convert("RGBA")
        lg = lg.resize((int(lg.width * 220 / lg.height), 220))
        im.paste(lg, ((W - lg.width) // 2, y), lg); y += 300
    except Exception:
        y += 100
    for ln, s, c in [("毎日1つ、横浜の", 80, (35, 48, 63)), ("子連れイベントを紹介", 80, (35, 48, 63)),
                     ("", 40, None), ("保存して、おでかけ前に見返してね", 56, acc), ("", 40, None),
                     ("くわしくは", 52, (90, 100, 112)), ("「KidsTrip 横浜」で検索", 70, (35, 48, 63))]:
        if ln:
            d.text((W // 2, y), ln, font=F(s), fill=c, anchor="ma")
        y += int(s * 1.45)
    return im


def render(frames, out):
    from PIL import Image
    tmp = Path(tempfile.mkdtemp(prefix="daily_"))
    parts = []
    for i, (im, dur) in enumerate(zip(frames, DURS)):
        jp = tmp / f"f{i}.jpg"; im.save(jp, quality=92)
        # ゆっくり寄る（1.00→1.03倍）。ffmpeg の zoompan は位置を1ピクセル単位に丸めるのでガタガタ揺れて見えた（利用者から、2026年12月19日）。
        # 1フレームずつ小数の位置で切り出して縮める（Pillow の resize の box）ので、なめらかに寄る。
        # 最初の画面は白からのフェードを入れない（サムネイルが白くならないように）
        fade = f"fade=t=out:st={dur - 0.25}:d=0.25:color=white" + ("" if i == 0 else ",fade=t=in:st=0:d=0.2:color=white")
        v = tmp / f"v{i}.mp4"
        n = int(round(dur * 30))
        big = im.convert("RGB")
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "30", "-i", "-",
                              "-vf", f"{fade},format=yuv420p", "-c:v", "libx264", "-crf", "24", "-preset", "veryfast", str(v)], stdin=subprocess.PIPE)
        for k in range(n):
            z = 1 + 0.03 * (k / max(1, n - 1)) ** 0.9
            cw, ch = W / z, H / z
            x0, y0 = (W - cw) / 2, (H - ch) / 2
            fr = big.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + cw, y0 + ch))
            p.stdin.write(fr.tobytes())
        p.stdin.close(); p.wait()
        if p.returncode:
            raise SystemExit("ffmpeg に失敗")
        parts.append(f"file '{v}'")
    (tmp / "list.txt").write_text("\n".join(parts))
    silent = tmp / "silent.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(tmp / "list.txt"), "-c", "copy", str(silent)], check=True)
    wav = tmp / "bgm.wav"
    subprocess.run([sys.executable, str(HERE / "bgm.py"), str(sum(DURS)), str(wav)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-i", str(wav), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "128k", "-af", "volume=0.8", "-shortest", str(out)], check=True)
    return tmp


def main():
    today = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.datetime.now(X.JST).date()
    key = today.isoformat()
    xst = json.loads((ROOT / "tools" / "x_posted.json").read_text(encoding="utf-8"))
    ypath = ROOT / "tools" / "yt_picked.json"
    yst = json.loads(ypath.read_text(encoding="utf-8")) if ypath.exists() else {"daily": {}, "names": {}}
    if key in yst["daily"] and (ROOT / "social" / "daily" / key / "short.mp4").exists():
        print("今日の分はもうある:", yst["names"].get(key)); return
    events = X.load_events()
    ids = X.event_ids()
    posted = set(yst["daily"].values()) | set(yst["names"].values())
    for d_, pid_ in xst.get("daily", {}).items():  # この7日にXで紹介したものも選ばない（ちがうイベントで見つけてもらう）
        if 0 <= (today - dt.date.fromisoformat(d_)).days <= 7:
            posted |= {pid_, xst.get("names", {}).get(d_)}
    c = None
    for gap in (1, 2):  # あした。なければあさって
        day = today + dt.timedelta(days=gap)
        only = []
        for v in events:
            ds = [md for md in (v.get("days") or []) if X.to_date(md, today) == day]
            if ds:
                v2 = dict(v); v2["days"] = ds; only.append(v2)
        c = X.pick_daily(only, ids, today, posted, yst)
        if c:
            break
    if not c:
        print("あした・あさってのイベントがない"); return
    _, _, x, md, e = c
    e = next(v for v in events if v["t"] == e["t"])
    pid = e.get("id") or ids.get(e["t"]) or ""
    dated = True
    when = ("あした " if (x - today).days == 1 else "") + X.label(x)
    acc = ACC[today.toordinal() % len(ACC)]
    asof = e.get("asof") or today.strftime("%Y年%-m月%-d日")
    frames = [frame1(e, when, acc), frame2(e, pid, acc, asof), frame3(acc)]
    outdir = ROOT / "social" / "daily" / key
    outdir.mkdir(parents=True, exist_ok=True)
    tmp = render(frames, outdir / "short.mp4")
    frames[0].save(outdir / "cover.jpg", quality=85)
    title_main, _ = split_title(e["t"])
    datelab = X.label(x) if dated else "開催中"
    title = f"{title_main}【{datelab}・{e.get('ward', '')}】横浜の子連れおでかけ #Shorts"
    if len(title) > 100:
        title = f"{title_main[:60]}…【{datelab}・{e.get('ward', '')}】 #Shorts"
    price = "無料" if e.get("price") == "free" else X.short(e.get("priceText"), 30)
    info = "・".join(filter(None, [e.get("ward"), price, X.age_short(e.get("ageText"), 20)]))
    tags = " ".join(filter(None, ["#子連れおでかけ #横浜イベント #子連れ横浜", X.place_tags(e)]))
    desc = "\n".join(v for v in [
        f"{when} {e['t']}", info, X.short_sent(e.get("sum"), 120), "",
        f"時間：{e.get('time', '')}" if e.get("time") else None,
        "行く前に公式ページで最新の情報を確かめてね。", "",
        "毎日1つ、横浜の子連れおでかけ・イベントを紹介しています。",
        "くわしくは「KidsTrip 横浜」で検索、またはチャンネルのプロフィールのリンクから", "",
        tags] if v is not None)
    (outdir / "youtube.txt").write_text(f"【タイトル】\n{title}\n\n【説明】\n{desc}\n", encoding="utf-8")
    latest = {"date": key, "video": f"/social/daily/{key}/short.mp4", "cover": f"/social/daily/{key}/cover.jpg",
              "title": title, "desc": desc, "event": e["t"], "page": f"/event/{pid}/"}
    (ROOT / "social" / "daily" / "latest.json").write_text(json.dumps(latest, ensure_ascii=False, indent=1), encoding="utf-8")
    yst["daily"][key] = pid or e["t"]; yst["names"][key] = e["t"]
    ypath.write_text(json.dumps(yst, ensure_ascii=False, indent=1), encoding="utf-8")
    # 古い日の動画を消す
    for p in (ROOT / "social" / "daily").iterdir():
        if p.is_dir():
            try:
                if (today - dt.date.fromisoformat(p.name)).days > KEEP_DAYS:
                    shutil.rmtree(p)
            except ValueError:
                pass
    print(outdir / "short.mp4", f"{sum(DURS):.1f}s", "frames:", tmp)
    print(title)


if __name__ == "__main__":
    main()
