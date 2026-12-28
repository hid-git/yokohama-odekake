"""毎日のYouTubeショート（1件約10秒。あしたが土・日・祝日なら3本、ほかは1本）を作る。利用者がその日の夕方〜夜にYouTubeへ手で載せる（利用者と決めた、2026年12月19日。
ショートは見られるまで数時間〜1日かかるので「今日これから」ではなく「あした」のイベントを、親があしたの予定を考える夜に出す）。

使い方：python3 tools/short/make_daily.py [YYYY-MM-DD]
  あした開かれる limited から1件（なければあさって）を、Xと同じ点のつけ方（人が集まる会場・キャラクター・無料など）で選ぶ。
  その朝にXで紹介したものと、今までにショートにしたもの（tools/yt_picked.json）は選ばない。
  出力：social/daily/日付/short.mp4・youtube.txt（タイトルと説明）と social/daily/latest.json（https://kidstrip.jp/yt/ が読む）。
  7日より前のフォルダは消す（リポジトリが重くならないように）。
作り：最初の1枚で「いつ・どこ・何」が大きく分かる形（ショートは最初の1〜2秒で見続けるかが決まるため）。
  ①題名の画面 2.0秒（2026年12月21日までは3.2秒） → ②くわしく（OG画像・場所・時間・料金）4.8秒 → ③最後の画面 2.8秒。どれもゆっくりなめらかに寄る（Pillow で1フレームずつ作る）。
文はすべて js/data.js の内容から（推測しない）。BGM は tools/short/bgm.py（自作の曲）。
"""
import datetime as dt, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import re as _re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))
import x_post as X  # noqa: E402

W, H = 1080, 1920
FONT_B = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
FONT_R = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
ACC = [(232, 93, 74), (58, 123, 213), (47, 158, 110), (212, 160, 23), (138, 92, 209), (224, 116, 43)]
DURS = [2.0, 4.8, 2.8]   # ①は3.2秒だった。1回あたり約3.6秒しか見られていなかったので、場所・時間・料金を早く出す（利用者の希望、2026年12月21日から試し中）
KEEP_DAYS = 7


# ショートで見られやすい題材（1枚目でぱっと伝わる動物・キャラクター・作って持ち帰れるもの・見て楽しいもの）を少し上げ、
# 説明が要る小さな実験・講座は少し下げる（12/26 シーパラの干支・光るスライム77回、馬48回に対し、12/27 の15分のミニ実験は1日で1回。利用者と見た、2026年12月28日）
HOOK_UP = _re.compile(r"動物|ズーラシア|野毛山|金沢動物園|牧場|馬|ポニー|うさぎ|干支|水族館|シーパラ|スライム|スクイーズ|キーホルダー|作り|づくり|工作|大道芸|獅子舞|餅つき|もちつき|ショー|パフォーマンス|スケート|凧|サンタ|キャラクター")
HOOK_DOWN = _re.compile(r"ミニ実験|実験|講座|講演|相談|説明会|教室（大人|赤ちゃん学級|おはなし会")


def short_hook(e):
    t = e.get("t", "")
    sc = (3 if HOOK_UP.search(t) else 0) - (3 if HOOK_DOWN.search(t) else 0)
    # 1〜2日だけの催しは「あしたがチャンス」が伝わるので少し上げる（何週間も続くものは急ぐ理由が弱い。ただしシーパラの干支展示（約2週間）も77回見られたので小さく。2026年12月28日）
    sc += 1 if len(e.get("days") or []) <= 2 else 0
    return sc


def F(size, bold=True):
    from PIL import ImageFont
    return ImageFont.truetype(FONT_B if bold else FONT_R, size, index=0)


def wrap(d, text, font, width, max_lines):
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur); cur = ""; continue
        if d.textlength(cur + ch, font=font) > width and ch not in "、。）」』・…ーっゃゅょ":
            # 「9:30」「17:00」「Room201」のような英数字のかたまりは途中で切らず、かたまりごと次の行へ
            import re as _re
            m = _re.search(r"[0-9A-Za-z:.,/]+$", cur)
            if m and _re.match(r"[0-9A-Za-z:.,/]", ch) and m.start() > 0:
                lines.append(cur[:m.start()]); cur = cur[m.start():] + ch
            else:
                lines.append(cur); cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][:-1] + "…"
    return lines


def phrases(t):
    """題名を意味のまとまりに分ける（BudouX。「キッズわくわく／クリスマス抽選会」のように、単語の途中で改行しないため。2026年12月19日）。
    空白でまず分け、「わくわく」「もこもこ」のようなくり返しの言葉は分けない。BudouX がなければ1字ずつ。"""
    import re as _re
    try:
        import budoux
        P = budoux.load_default_japanese_parser()
    except Exception:
        return list(t)
    out = []
    for ch in t.split(" "):
        if not ch:
            continue
        ps = list(P.parse(ch))
        spans = [(m.start(), m.end()) for m in _re.finditer(r"([ぁ-ゖァ-ヺ]{2})\1", ch)]
        spans += [(m.start(), m.end()) for m in _re.finditer(r"えいご[A-Za-z]*", ch)]   # 「えい／ごPARK」と切れたため（2026年12月21日）
        merged = True
        while merged:
            merged = False; pos = 0
            for i in range(len(ps) - 1):
                pos += len(ps[i])
                if any(a < pos < b for a, b in spans):
                    ps[i:i + 2] = [ps[i] + ps[i + 1]]; merged = True; break
        ps[-1] += " "
        out += ps
    if out:
        out[-1] = out[-1].rstrip()
    return out


def wrap_phrases(d, t, font, width, info=None):
    """意味のまとまりごとに行に詰める。1つのまとまりが1行に入らないときは、ひらがな・漢字とカタカナの境目、それでもだめなら字で切る。"""
    import re as _re
    lines, cur = [], ""
    for ph in phrases(t):
        if d.textlength((cur + ph).rstrip(), font=font) <= width:
            cur += ph; continue
        if cur.strip():
            lines.append(cur.rstrip()); cur = ""
        if d.textlength(ph.rstrip(), font=font) <= width:
            cur = ph; continue
        for piece in [x for x in _re.split(r"(?<=[ぁ-ん一-龥])(?=[ァ-ヴー]{2,})", ph) if x]:
            if d.textlength((cur + piece).rstrip(), font=font) <= width:
                cur += piece; continue
            if cur.strip():
                lines.append(cur.rstrip()); cur = ""
            if d.textlength(piece.rstrip(), font=font) <= width:
                cur = piece
            else:
                sub = wrap(d, piece, font, width, 99)
                lines += sub[:-1]; cur = sub[-1]
                if info is not None:
                    info["split"] = True   # まとまりの途中で切った
    if cur.strip():
        lines.append(cur.rstrip())
    return lines


def fit_lines(d, text, font, width, max_lines):
    """max_lines に入らないときは「…」で切らず、入る範囲の最後の区切り（、。／・）で切る。かっこが開いたままなら閉じる。"""
    ls = wrap(d, text, font, width, 99)
    if len(ls) <= max_lines:
        return ls
    room = "".join(ls[:max_lines])
    cut = max(room.rfind(c) for c in "、。／")
    if cut >= 6:
        t = room[:cut]
    else:
        t = room[:-1]
    if t.count("（") > t.count("）"):
        t += "）"
    ls = wrap(d, t, font, width, 99)
    while len(ls) > max_lines:   # 閉じかっこで1行あふれたら少し削る
        t = t[:-2] + ("）" if t.endswith("）") else "")
        ls = wrap(d, t, font, width, 99)
    return ls


def fit_title(d, t, width, sizes=(124, 112, 100, 90, 80, 72, 66, 60), max_lines=4):
    # 最後の行が2〜3字だけ残る（「てくる」など）のを避け、ひとつ小さい字にする
    for s in sizes:
        info = {}
        ls = wrap_phrases(d, t, F(s), width, info)
        widest = max(d.textlength(ln, font=F(s)) for ln in ls)   # 行の終わりの禁則で幅をこえた行がないか
        if info.get("split") and s != sizes[-1]:
            continue   # まとまりの途中で切れるなら、ひとつ小さい字にする
        if len(ls) <= max_lines and widest <= width and (len(ls) == 1 or len(ls[-1]) >= 3 or s == sizes[-1]):
            return s, ls
    s = sizes[-1]
    return s, wrap_phrases(d, t, F(s), width)[:max_lines]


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
    if e.get("rain") == "ok" and "屋内" in (e.get("place") or ""):
        out.append("雨でもOK")
    return out[:3]


def age_badge(e):
    """何歳向けかを1枚目に大きく出す（利用者の希望、2026年12月20日）。対象が公式に書いていないものは出さない。"""
    if not X.age_label(e.get("ageText", "")):
        return ""
    a = e.get("age") or []
    if len(a) < 2:
        return ""
    lo, hi = a[0], a[1]
    def up(h):
        return {6: "未就学児", 12: "小学生", 15: "中学生", 18: "高校生"}.get(h)
    if hi >= 99:
        return "0歳から・だれでも" if lo == 0 else f"{lo}歳から"
    if lo == 0 and hi == 0:
        return "0歳（赤ちゃん）"
    if lo == 0:
        return f"0歳〜{up(hi)}" if up(hi) and hi > 6 else (f"0〜{hi}歳" if hi < 6 else "0歳〜未就学児")
    if lo >= 6 and hi == 12:
        return "小学生"
    if lo >= 6 and up(hi):
        return f"小学生〜{up(hi)}" if lo <= 7 else f"{lo}歳〜{up(hi)}"
    return f"{lo}歳〜{up(hi)}" if up(hi) and hi > 6 else f"{lo}〜{hi}歳"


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
    # 帯のすぐ下に、イベントの種類に合わせた自作のイラスト（tools/short/illust.py）。白地に文字だけだと
    # フィードで9割が次へ進んでいたため、絵で指を止めてもらう（利用者の希望、2026年12月19日）
    top = 360; ill = None; isz = 0; vf = F(54, False)
    try:
        import illust
        kind = illust.pick(e)
        for isz in (560, 460, 380):   # 題名が長いときは絵を小さくして、題名を意味のまとまりで入れる
            top = 400 + isz + 30
            s, ls = fit_title(d, title, W - 160, sizes=(104, 96, 88, 80, 72, 66, 60), max_lines=4)
            vf = F(50, False)
            vls = wrap(d, venue, vf, W - 160, 1) if venue else []
            cs = chips(e); ab = age_badge(e)
            total = len(ls) * int(s * 1.28) + len(vls) * 82 + (154 if cs else 0) + (150 if ab else 0)
            if top + total <= H - 260:
                break
        ill = illust.draw(kind, isz)
        im.paste(ill, ((W - isz) // 2, 400), ill)
    except Exception:
        top = 360
        s, ls = fit_title(d, title, W - 200)
        vf = F(54, False)
        vls = wrap(d, venue, vf, W - 160, 2) if venue else []
        cs = chips(e); ab = age_badge(e)
        total = len(ls) * int(s * 1.28) + len(vls) * 82 + (154 if cs else 0) + (150 if ab else 0)
    y = top + max(20 if top > 360 else 60, (H - top - 300 - total) // 2)   # 上と下の名前のあいだの真ん中に
    for ln in ls:
        d.text((W // 2, y), ln, font=F(s), fill=(35, 48, 63), anchor="ma"); y += int(s * 1.28)
    for ln in vls:
        y += 10
        d.text((W // 2, y), ln, font=vf, fill=(90, 100, 112), anchor="ma"); y += 72
    y += 50
    if ab:   # 何歳向けかを色の帯で大きく
        f = F(66); txt = f"対象 {ab}"; w = d.textlength(txt, font=f) + 90
        d.rounded_rectangle([(W - w) / 2, y, (W + w) / 2, y + 118], radius=59, fill=acc)
        d.text((W // 2, y + 59), txt, font=f, fill="white", anchor="mm"); y += 150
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
    price = "無料" if e.get("price") == "free" and len(e.get("priceText") or "") > 12 else e.get("priceText", "")
    rows = [("場所", e.get("venue", "")), ("時間", e.get("time", "")), ("料金", price), ("対象", X.age_label(e.get("ageText", "")))]
    f = F(44, False)
    for k, v in rows:
        v = (v or "").strip()
        if not v:
            continue
        d.rounded_rectangle([60, y, 200, y + 70], radius=18, fill=acc)
        d.text((130, y + 35), k, font=F(40), fill="white", anchor="mm")
        ls = fit_lines(d, v, f, W - 300, 3)
        yy = y + 6
        for ln in ls:
            d.text((228, yy), ln, font=f, fill=(35, 48, 63)); yy += 60
        y = max(y + 90, yy + 22)
        if y > H - 520:
            break
    s = X.short_sent(e.get("sum"), 60)
    if s and y < H - 420:
        y += 20
        for ln in wrap(d, s, F(48), W - 160, 4):
            d.text((80, y), ln, font=F(48), fill=(60, 70, 85)); y += 68
    # 下の一言は2行に分けて、端で切れないように（寄る動きで端が少し切れるため、左右に余白を残す。2026年12月19日）
    for i, ln in enumerate([f"{asof}時点の公式情報から", "行く前に公式ページで確かめてね"]):
        d.text((W // 2, H - 150 + i * 48), ln, font=F(34, False), fill=(120, 130, 140), anchor="mm")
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
    for ln, s, c in [("毎日、横浜の子連れ", 80, (35, 48, 63)), ("イベントを紹介", 80, (35, 48, 63)),
                     ("", 40, None), ("SUB", 0, None), ("保存して、おでかけ前に見返してね", 56, acc), ("", 40, None),
                     ("くわしくは", 52, (90, 100, 112)), ("「KidsTrip 横浜」で検索", 70, (35, 48, 63))]:
        if ln == "SUB":   # チャンネル登録のお願い（利用者の希望、2026年12月20日）
            f = F(62); txt = "チャンネル登録よろしくね！"; w = d.textlength(txt, font=f) + 100
            d.rounded_rectangle([(W - w) / 2, y, (W + w) / 2, y + 130], radius=65, fill=(204, 0, 0))
            d.text((W // 2, y + 65), txt, font=f, fill="white", anchor="mm"); y += 190
            continue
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


def holidays():
    """js/data.js の DATES で祝日（c:"hol"）になっている日（"12/23" の形）。"""
    import re
    txt = (ROOT / "js" / "data.js").read_text(encoding="utf-8")
    m = re.search(r"const DATES\s*=\s*\[(.*?)\];", txt, re.S)
    return set(re.findall(r'k:"(\d+/\d+)"[^}]*c:"hol"', m.group(1))) if m else set()


def how_many(today):
    """あしたが土・日・祝日なら3本、ほかは1本（利用者と決めた、2026年12月19日：日〜木は1本、金・土と祝日の前の日は3本）。"""
    tm = today + dt.timedelta(days=1)
    return 3 if tm.weekday() >= 5 or f"{tm.month}/{tm.day}" in holidays() else 1


def day_time(t, x):
    """「12/2 10:45・13:00、12/21 11:00」のように日ごとの時間が並ぶときは、その日の分だけにする（終わった日の回を説明に出さない）。"""
    import re as _re
    md = f"{x.month}/{x.day}"
    segs = [g.strip() for g in _re.split(r"[、，,／]", t) if g.strip()]
    dated = [g for g in segs if _re.match(r"\d{1,2}/\d{1,2}", g)]
    if len(dated) < 2:
        return t
    keep = [g for g in segs if not _re.match(r"\d{1,2}/\d{1,2}", g) or _re.match(md + r"(?!\d)", g)]
    keep = [_re.sub(r"^" + md + r"(?!\d)\s*", "", g) for g in keep]
    return "、".join(k for k in keep if k) or t


def describe(e, x, today, n_total):
    when = {0: "今日 ", 1: "あした "}.get((x - today).days, "") + X.label(x)
    title_main, _ = split_title(e["t"])
    datelab = X.label(x)
    title = f"{title_main}【{datelab}・{e.get('ward', '')}】横浜の子連れおでかけ #Shorts"
    if len(title) > 100:
        title = f"{title_main[:60]}…【{datelab}・{e.get('ward', '')}】 #Shorts"
    price = "無料" if e.get("price") == "free" else X.short(e.get("priceText"), 30)
    info = "・".join(filter(None, [e.get("ward"), price, X.age_short(e.get("ageText"), 20)]))
    tags = " ".join(filter(None, ["#子連れおでかけ #横浜イベント #子連れ横浜", X.place_tags(e)]))
    desc = "\n".join(v for v in [
        f"{when} {e['t']}", info, X.short_sent(e.get("sum"), 120), "",
        f"時間：{day_time(e.get('time', ''), x)}" if e.get("time") else None,
        "行く前に公式ページで最新の情報を確かめてね。", "",
        "毎日、横浜の子連れおでかけ・イベントを紹介しています。チャンネル登録よろしくね！",
        "くわしくは「KidsTrip 横浜」で検索、またはチャンネルのプロフィールのリンクから", "",
        tags] if v is not None)
    return when, title, desc


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    today = dt.date.fromisoformat(args[0]) if args else dt.datetime.now(X.JST).date()
    today_mode = "--today" in sys.argv   # 手で作るとき用：「今日」のイベントで作る（利用者が朝に上げるとき。2026年12月19日）
    key = today.isoformat()
    xst = json.loads((ROOT / "tools" / "x_posted.json").read_text(encoding="utf-8"))
    ypath = ROOT / "tools" / "yt_picked.json"
    yst = json.loads(ypath.read_text(encoding="utf-8")) if ypath.exists() else {"daily": {}, "names": {}}
    yst.setdefault("extra", {})
    if key in yst["daily"] and (ROOT / "social" / "daily" / key / "short.mp4").exists():
        print("今日の分はもうある:", yst["names"].get(key)); return
    events = X.load_events()
    ids = X.event_ids()
    posted = set(yst["daily"].values()) | set(yst["names"].values())
    for lst in yst["extra"].values():
        posted |= set(lst)
    for d_, pid_ in xst.get("daily", {}).items():  # この7日にXで紹介したものも選ばない（ちがうイベントで見つけてもらう）
        if 0 <= (today - dt.date.fromisoformat(d_)).days <= 7:
            posted |= {pid_, xst.get("names", {}).get(d_)}
    n = how_many(today - dt.timedelta(days=1)) if today_mode else how_many(today)
    import re as _re
    now_min = dt.datetime.now(X.JST).hour * 60 + dt.datetime.now(X.JST).minute
    picked, venues = [], set()
    # 同じ催しを会場違いで何本も出さない（仮面ライダーのキャンペーンが3会場で3本になり、2本目以降はほぼ見られなかった。
    # 利用者の希望、2026年12月20日）。題名のかっこの前が同じものは、その日1本・7日以内にショートにしたものも外す
    def series(t):
        return _re.sub(r"\s+", "", split_title(t)[0])
    used = set()
    for d_, t_ in list(yst.get("names", {}).items()) + [(d_, t_) for d_, ts in yst["extra"].items() for t_ in ts]:
        try:
            if 0 <= (today - dt.date.fromisoformat(d_)).days <= 7 and t_:
                used.add(series(t_))
        except ValueError:
            pass
    for gap in ((0,) if today_mode else (1, 2)):  # あした。足りなければあさって（--today のときは今日だけ）
        day = today + dt.timedelta(days=gap)
        while len(picked) < n:
            only = []
            for v in events:
                if X.big_key(v) in venues or series(v["t"]) in used:   # 同じ日に同じ会場・同じ催しを2本にしない
                    continue
                ds = [md for md in (v.get("days") or []) if X.to_date(md, today) == day]
                if ds and gap == 0:   # 今日のものは、もう終わった時間のものを外す
                    hm = [int(h) * 60 + int(m) for h, m in _re.findall(r"(\d{1,2}):(\d{2})", v.get("time") or "")]
                    if hm and max(hm) <= now_min + 30:
                        ds = []
                if ds:
                    v2 = dict(v); v2["days"] = ds; only.append(v2)
            c = X.pick_daily(only, ids, today, posted, yst, bonus=short_hook)
            if not c:
                break
            e = next(v for v in events if v["t"] == c[4]["t"])
            picked.append((c[2], e)); posted.add(e["t"]); venues.add(X.big_key(e)); used.add(series(e["t"]))
        if len(picked) >= n:
            break
    if not picked:
        print("あした・あさってのイベントがない"); return
    outdir = ROOT / "social" / "daily" / key
    outdir.mkdir(parents=True, exist_ok=True)
    items = []
    for i, (x, e) in enumerate(picked):
        sfx = "" if i == 0 else str(i + 1)
        pid = e.get("id") or ids.get(e["t"]) or ""
        when, title, desc = describe(e, x, today, len(picked))
        acc = ACC[(today.toordinal() + i) % len(ACC)]
        asof = e.get("asof") or today.strftime("%Y年%-m月%-d日")
        frames = [frame1(e, when, acc), frame2(e, pid, acc, asof), frame3(acc)]
        render(frames, outdir / f"short{sfx}.mp4")
        frames[0].save(outdir / f"cover{sfx}.jpg", quality=85)
        (outdir / f"youtube{sfx}.txt").write_text(f"【タイトル】\n{title}\n\n【説明】\n{desc}\n", encoding="utf-8")
        items.append({"video": f"/social/daily/{key}/short{sfx}.mp4", "cover": f"/social/daily/{key}/cover{sfx}.jpg",
                      "title": title, "desc": desc, "event": e["t"], "page": f"/event/{pid}/"})
        print(outdir / f"short{sfx}.mp4", "|", title)
    latest = {"date": key, "items": items}
    latest.update({k: items[0][k] for k in ("video", "cover", "title", "desc", "event", "page")})  # 前の形でも読めるように
    (ROOT / "social" / "daily" / "latest.json").write_text(json.dumps(latest, ensure_ascii=False, indent=1), encoding="utf-8")
    first = picked[0][1]
    yst["daily"][key] = first.get("id") or ids.get(first["t"]) or first["t"]; yst["names"][key] = first["t"]
    if len(picked) > 1:
        yst["extra"][key] = [e["t"] for _, e in picked[1:]]
    ypath.write_text(json.dumps(yst, ensure_ascii=False, indent=1), encoding="utf-8")
    # 古い日の動画を消す
    for p in (ROOT / "social" / "daily").iterdir():
        if p.is_dir():
            try:
                if (today - dt.date.fromisoformat(p.name)).days > KEEP_DAYS:
                    shutil.rmtree(p)
            except ValueError:
                pass


if __name__ == "__main__":
    main()
