"""Instagramリール・YouTubeショート用の縦動画（1080x1920）を作る。

使い方：python3 tools/short/make_short.py spec.json 出力.mp4
spec.json の形（例は tools/short/example.json）：
  {"theme":"rain"|"sun"|"xmas"|"newyear",   色と飾りが変わる
   "date":"12/5(土)・6(日)",                 冒頭の小さい行
   "title":"雨でも\\n行ける！\\n横浜の\\n子連れ屋内\\nスポット5選",
   "box":"☔ 6日(日)は雨の予報\\n降水確率70%", "boxsrc":"日本気象協会 tenki.jp・12月2日発表"（なくてもよい）,
   "asof":"2026年12月3日",
   "items":[{"ward":"中区","days":"12/5(土)・6(日)","t":"題名\\n2行目","venue":"会場\\n2行目",
             "time":"11:00〜17:00","price":"参加無料","note":"ひとこと（データにあることだけ）"}, …]}  3〜6件
文はすべて js/data.js の公式の内容から書く（推測しない）。BGMは tools/short/bgm.py で作る自作の曲（theme が xmas のときは bgm_xmas.py：ジングルベル（パブリックドメイン）を鈴とオルゴールの音で）。
"""
import html, json, os, random, subprocess, sys, tempfile
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LOGO = "file://" + os.path.join(ROOT, "img", "logo.webp")
E = html.escape
COLORS = ["#e85d4a", "#3a7bd5", "#2f9e6e", "#d4a017", "#8a5cd1", "#e0742b"]
THEMES = {
    "rain":    ("linear-gradient(180deg,#eaf4ff 0%,#fff8ee 100%)", "#3a7bd5", "drop"),
    "sun":     ("linear-gradient(180deg,#fff6d8 0%,#eafaf0 100%)", "#e0a100", "dot"),
    "xmas":    ("linear-gradient(180deg,#fdeeee 0%,#eef8f0 100%)", "#c8423a", "star"),
    "newyear": ("linear-gradient(180deg,#fff1ea 0%,#fffaf0 100%)", "#c8423a", "dot"),
}
DUR_INTRO, DUR_CARD, DUR_END, FADE = 4.0, 4.5, 4.0, 0.3


def css(th):
    bg, accent, _ = THEMES[th]
    return f"""
*{{margin:0;padding:0;box-sizing:border-box}}
body{{width:1080px;height:1920px;font-family:'Noto Sans CJK JP',sans-serif;overflow:hidden;background:{bg};color:#23303f;position:relative}}
.deco{{position:absolute;opacity:.12;background:{accent}}}
.drop{{border-radius:50% 50% 50% 0;transform:rotate(-45deg)}}
.dot{{border-radius:50%}}
.star{{clip-path:polygon(50% 0,61% 35%,98% 35%,68% 57%,79% 91%,50% 70%,21% 91%,32% 57%,2% 35%,39% 35%)}}
.wrap{{position:absolute;left:90px;right:150px;top:230px}}
.logo{{position:absolute;left:90px;top:120px;height:80px}}
.n{{display:inline-block;font-size:64px;font-weight:900;color:#fff;border-radius:60px;padding:6px 40px;margin-bottom:34px}}
.days{{font-size:50px;font-weight:900;margin-bottom:20px}}
.ward{{display:inline-block;font-size:40px;font-weight:700;border:4px solid;border-radius:14px;padding:4px 20px;margin-left:16px;vertical-align:middle}}
h1{{line-height:1.22;font-weight:900;margin:24px 0 40px;white-space:pre-line}}
.box{{background:#fff;border-radius:36px;padding:44px 46px;box-shadow:0 10px 0 rgba(0,0,0,.06)}}
.row{{display:grid;grid-template-columns:110px 1fr;font-size:40px;line-height:1.45;margin-bottom:26px;white-space:pre-line}}
.row b{{color:#7a8794;font-size:36px;padding-top:4px}}
.note{{font-size:44px;line-height:1.5;font-weight:700;margin-top:44px;white-space:pre-line}}
.foot{{font-size:32px;color:#7a8794;margin-top:40px;line-height:1.5}}
.big{{font-size:120px;font-weight:900;line-height:1.2;white-space:pre-line}}
.sub{{font-size:56px;font-weight:700;line-height:1.5;color:{accent}}}
.wx{{margin-top:70px;background:#fff;border-radius:36px;padding:40px 46px;font-size:48px;line-height:1.6;white-space:pre-line}}
"""


def deco(th):
    kind = THEMES[th][2]
    random.seed(3)
    return "".join(f'<div class="deco {kind}" style="left:{random.randint(-40,1040)}px;top:{random.randint(-40,1880)}px;width:{s}px;height:{s}px"></div>'
                   for s in [random.randint(30, 90) for _ in range(14)])


def page(th, inner):
    return f"<html><head><meta charset='utf-8'><style>{css(th)}</style></head><body>{deco(th)}{inner}</body></html>"


def build(spec, out):
    th = spec.get("theme", "rain")
    items = spec["items"]
    k = len(items)
    pages = []
    box = ""
    if spec.get("box"):
        src = f'\n<span style="font-size:36px;color:#7a8794">{E(spec["boxsrc"])}</span>' if spec.get("boxsrc") else ""
        box = f'<div class="wx">{E(spec["box"])}{src}</div>'
    pages.append(page(th, f'<img class="logo" src="{LOGO}"><div class="wrap" style="top:360px"><div class="sub" style="margin:0 0 30px">{E(spec["date"])}</div><div class="big">{E(spec["title"])}</div>{box}</div>'))
    for i, it in enumerate(items):
        c = COLORS[i % len(COLORS)]
        fs = min(86, int(830 / max(len(x) for x in it["t"].split("\n"))))
        pages.append(page(th, f"""<img class="logo" src="{LOGO}"><div class="wrap">
<div class="n" style="background:{c}">{i+1} / {k}</div>
<div class="days">{E(it['days'])}<span class="ward" style="color:{c};border-color:{c}">{E(it['ward'])}</span></div>
<h1 style="font-size:{fs}px">{E(it['t'])}</h1>
<div class="box"><div class="row"><b>場所</b>{E(it['venue'])}</div><div class="row"><b>時間</b>{E(it['time'])}</div><div class="row" style="margin-bottom:0"><b>料金</b>{E(it['price'])}</div></div>
<div class="note">{E(it.get('note',''))}</div>
<div class="foot">{E(spec['asof'])}時点の公式情報から。行く前に公式ページで確かめてね</div></div>"""))
    accent = THEMES[th][1]
    # 外部の効果音を使うときのクレジット（CC BY 4.0。tools/short/se/README.md）
    credit = '<div style="font-size:34px;color:#7a8794;margin-top:70px">効果音：OtoLogic（CC BY 4.0）</div>' if th == "xmas" and os.path.exists(os.path.join(HERE, "se", "otologic_sleigh_bells04-10_136bpm.mp3")) else ""
    pages.append(page(th, f"""<div class="wrap" style="top:420px"><img src="{LOGO}" style="height:150px;margin-bottom:70px">
<div style="font-size:84px;font-weight:900;line-height:1.35">ほかにも<br>{E(spec.get('endline','今週末のイベント'))}<br>たくさん載ってます</div>
<div style="margin-top:60px;font-size:92px;font-weight:900;color:{accent}">kidstrip.jp</div>
<div style="font-size:46px;line-height:1.6;margin-top:50px">横浜の子連れおでかけ・イベント一覧<br>「KidsTrip」で検索</div>{credit}</div>"""))

    tmp = tempfile.mkdtemp(prefix="short_")
    durs = [DUR_INTRO] + [DUR_CARD] * k + [DUR_END]
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        for i, h in enumerate(pages):
            f = os.path.join(tmp, f"s{i}.html")
            open(f, "w").write(h)
            pg.goto("file://" + f); pg.wait_for_timeout(300)
            pg.screenshot(path=os.path.join(tmp, f"s{i}.jpg"), type="jpeg", quality=92)
        b.close()
    lst = []
    for i, d in enumerate(durs):
        v = os.path.join(tmp, f"v{i}.mp4")
        # 1枚目は白からのフェードを入れず、題名の画面からすぐ始める（投稿アプリのサムネイルが真っ白にならないように。2026年12月18日）
        fin = "" if i == 0 else f"fade=t=in:st=0:d={FADE}:color=white,"
        vf = f"format=yuv420p,loop=-1:1,trim=duration={d},{fin}fade=t=out:st={d-FADE}:d={FADE}:color=white"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "30", "-i", os.path.join(tmp, f"s{i}.jpg"), "-vf", vf,
                        "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30", v + ".tmp.mp4"], check=True)
        os.rename(v + ".tmp.mp4", v)
        lst.append(f"file '{v}'")
    open(os.path.join(tmp, "list.txt"), "w").write("\n".join(lst))
    silent = os.path.join(tmp, "silent.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", os.path.join(tmp, "list.txt"), "-c", "copy", silent], check=True)
    total = sum(durs)
    wav = os.path.join(tmp, "bgm.wav")
    subprocess.run([sys.executable, os.path.join(HERE, "bgm_xmas.py" if spec.get("theme") == "xmas" else "bgm.py"), str(total), wav], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "160k", "-af", "volume=0.8", "-shortest", out + ".tmp.mp4"], check=True)
    os.rename(out + ".tmp.mp4", out)
    print(out, f"{total:.1f}s", "frames:", tmp)


if __name__ == "__main__":
    build(json.load(open(sys.argv[1])), sys.argv[2])
