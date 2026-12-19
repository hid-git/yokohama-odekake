"""毎日のショートの1枚目にのせる、自作の簡単なイラスト（利用者の希望、2026年12月19日。
白地に文字だけの1枚目では、フィードで9割が次へ進んでいたため、絵で指を止めてもらう）。
イベント名・概要のことばから種類を選び、Pillow で図形だけで描く（ほかの人の絵・写真・キャラクターは使わない。
サンリオ・仮面ライダーなどのキャラクターのイベントも、そのキャラクターは描かず、プレゼント・星などで表す）。
使い方：from illust import pick, draw ; img = draw(pick(e), size)  → RGBA の正方形の画像
"""
import math
from PIL import Image, ImageDraw

S = 4  # 大きく描いて縮める（線をなめらかにするため）

RULES = [  # 上から順に、合ったものを使う
    ("santa", ["サンタ"]),
    ("newyear", ["お正月", "新春", "門松", "かどまつ", "初詣", "獅子舞", "書き初め", "餅つき", "もちつき", "鏡もち", "どんど"]),
    ("skate", ["スケート", "アイス"]),
    ("train", ["電車", "鉄道", "プラレール", "トレイン", "SL", "レール", "駅"]),
    ("animal", ["動物", "ズーラシア", "野毛山", "金沢動物園", "牧場", "ヒツジ", "うさぎ", "どうぶつ", "シーパラ", "水族館", "キリン"]),
    ("music", ["コンサート", "ライブ", "音楽", "リトミック", "ゴスペル", "ダンス", "合唱", "演奏", "ステージ", "おはなし会", "紙芝居", "絵本"]),
    ("tree", ["クリスマス", "Xmas", "X'mas", "ツリー", "イルミ", "ホリデー"]),
    ("craft", ["工作", "ワークショップ", "つくろう", "作ろう", "づくり", "作り", "お絵かき", "ぬりえ"]),
    ("snow", ["雪", "冬"]),
]


def pick(e):
    text = (e.get("t") or "") + " " + (e.get("sum") or "")
    title = e.get("t") or ""
    for name, words in RULES:   # まず題名だけで
        if any(w in title for w in words):
            return name
    for name, words in RULES:
        if any(w in text for w in words):
            return name
    return "gift"


def _c(d, cx, cy, r, fill, outline=None, w=0):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=outline, width=w)


def _sparkles(d, n, size, color=(255, 214, 102)):
    pts = [(0.12, 0.14), (0.86, 0.12), (0.9, 0.5), (0.08, 0.55), (0.18, 0.86), (0.84, 0.86)][:n]
    for fx, fy in pts:
        cx, cy, r = fx * size, fy * size, size * 0.035
        d.polygon([(cx, cy - r), (cx + r * 0.3, cy - r * 0.3), (cx + r, cy), (cx + r * 0.3, cy + r * 0.3),
                   (cx, cy + r), (cx - r * 0.3, cy + r * 0.3), (cx - r, cy), (cx - r * 0.3, cy - r * 0.3)], fill=color)


def santa(d, z):
    red, skin, white = (220, 60, 60), (255, 214, 180), (255, 255, 255)
    # 帽子
    d.polygon([(z * .25, z * .40), (z * .75, z * .40), (z * .62, z * .10)], fill=red)
    _c(d, z * .63, z * .09, z * .05, white)
    # 顔
    _c(d, z * .5, z * .52, z * .2, skin)
    d.rounded_rectangle([z * .22, z * .36, z * .78, z * .45], radius=z * .045, fill=white)
    # ひげ
    for i, (fx, fy, r) in enumerate([(.32, .62, .09), (.42, .70, .1), (.58, .70, .1), (.68, .62, .09), (.5, .76, .1)]):
        _c(d, z * fx, z * fy, z * r, white)
    # 目・鼻・ほお
    for fx in (.42, .58):
        _c(d, z * fx, z * .5, z * .02, (50, 50, 60))
    _c(d, z * .5, z * .57, z * .035, (240, 150, 140))
    d.rounded_rectangle([z * .4, z * .6, z * .6, z * .64], radius=z * .02, fill=white)


def tree(d, z):
    g = (46, 150, 90)
    for i, (top, bot, half) in enumerate([(.12, .38, .18), (.26, .56, .25), (.42, .76, .32)]):
        d.polygon([(z * .5, z * top), (z * (.5 - half), z * bot), (z * (.5 + half), z * bot)], fill=g)
    d.rectangle([z * .45, z * .76, z * .55, z * .88], fill=(140, 90, 50))
    st = z * .08; cx, cy = z * .5, z * .11
    pts = []
    for k in range(10):
        r = st if k % 2 == 0 else st * .45
        a = -math.pi / 2 + k * math.pi / 5
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    d.polygon(pts, fill=(255, 200, 60))
    for fx, fy, col in [(.42, .34, (230, 70, 70)), (.58, .48, (70, 130, 230)), (.38, .62, (255, 200, 60)),
                        (.6, .68, (230, 70, 70)), (.5, .54, (255, 255, 255)), (.3, .72, (70, 130, 230))]:
        _c(d, z * fx, z * fy, z * .028, col)


def gift(d, z):
    box, rib = (240, 110, 110), (255, 210, 90)
    d.rounded_rectangle([z * .2, z * .42, z * .8, z * .85], radius=z * .03, fill=box)
    d.rounded_rectangle([z * .16, z * .32, z * .84, z * .44], radius=z * .03, fill=(250, 130, 130))
    d.rectangle([z * .46, z * .32, z * .54, z * .85], fill=rib)
    _c(d, z * .4, z * .27, z * .08, None, rib, int(z * .03))
    _c(d, z * .6, z * .27, z * .08, None, rib, int(z * .03))
    _c(d, z * .5, z * .31, z * .035, rib)


def train(d, z):
    body, win = (70, 140, 220), (220, 240, 255)
    d.rounded_rectangle([z * .1, z * .3, z * .9, z * .72], radius=z * .08, fill=body)
    d.rectangle([z * .1, z * .6, z * .9, z * .64], fill=(255, 200, 60))
    for fx in (.18, .38, .58):
        d.rounded_rectangle([z * fx, z * .38, z * (fx + .15), z * .52], radius=z * .02, fill=win)
    d.rounded_rectangle([z * .76, z * .38, z * .86, z * .58], radius=z * .02, fill=win)
    for fx in (.25, .45, .65, .8):
        _c(d, z * fx, z * .76, z * .055, (60, 60, 70))
        _c(d, z * fx, z * .76, z * .02, (200, 200, 210))
    d.rectangle([z * .05, z * .82, z * .95, z * .84], fill=(150, 120, 90))


def animal(d, z):
    fur, in_ = (200, 140, 80), (240, 200, 160)
    for fx in (.3, .7):
        _c(d, z * fx, z * .28, z * .1, fur); _c(d, z * fx, z * .28, z * .05, in_)
    _c(d, z * .5, z * .52, z * .28, fur)
    _c(d, z * .5, z * .62, z * .13, in_)
    for fx in (.4, .6):
        _c(d, z * fx, z * .47, z * .028, (50, 40, 40))
    _c(d, z * .5, z * .57, z * .035, (60, 45, 40))
    for fx in (.33, .67):
        _c(d, z * fx, z * .6, z * .035, (245, 160, 150))


def music(d, z):
    col = (138, 92, 209)
    d.polygon([(z * .3, z * .25), (z * .75, z * .15), (z * .75, z * .25), (z * .3, z * .35)], fill=col)
    d.rectangle([z * .29, z * .25, z * .34, z * .7], fill=col)
    d.rectangle([z * .71, z * .15, z * .76, z * .6], fill=col)
    d.ellipse([z * .17, z * .64, z * .35, z * .78], fill=col)
    d.ellipse([z * .59, z * .54, z * .77, z * .68], fill=col)
    for fx, fy in [(.15, .3), (.85, .78), (.5, .88)]:
        _c(d, z * fx, z * fy, z * .025, (255, 200, 60))


def craft(d, z):
    d.rounded_rectangle([z * .15, z * .2, z * .7, z * .8], radius=z * .03, fill=(255, 255, 255), outline=(200, 200, 210), width=int(z * .01))
    _c(d, z * .35, z * .42, z * .1, (255, 180, 80))
    d.polygon([(z * .25, z * .72), (z * .45, z * .5), (z * .62, z * .72)], fill=(110, 190, 130))
    # クレヨン
    for i, col in enumerate([(230, 70, 70), (70, 130, 230), (255, 200, 60)]):
        x = z * (.72 + i * .07)
        d.rectangle([x, z * .35, x + z * .05, z * .78], fill=col)
        d.polygon([(x, z * .35), (x + z * .05, z * .35), (x + z * .025, z * .28)], fill=col)


def snow(d, z):
    _c(d, z * .5, z * .64, z * .22, (255, 255, 255), (200, 215, 235), int(z * .01))
    _c(d, z * .5, z * .34, z * .15, (255, 255, 255), (200, 215, 235), int(z * .01))
    for fx in (.45, .55):
        _c(d, z * fx, z * .31, z * .018, (50, 50, 60))
    d.polygon([(z * .5, z * .35), (z * .5, z * .39), (z * .6, z * .37)], fill=(240, 140, 60))
    d.rounded_rectangle([z * .36, z * .45, z * .64, z * .5], radius=z * .02, fill=(220, 60, 60))
    for fy in (.58, .68):
        _c(d, z * .5, z * fy, z * .02, (60, 90, 160))


def skate(d, z):
    snow(d, z)
    d.rounded_rectangle([z * .12, z * .86, z * .88, z * .9], radius=z * .02, fill=(150, 200, 240))


def newyear(d, z):
    # 門松の形（竹3本・松・台）
    g, g2 = (60, 150, 90), (40, 120, 70)
    for fx, top in [(.4, .16), (.5, .1), (.6, .2)]:
        d.polygon([(z * (fx - .05), z * .62), (z * (fx + .05), z * .62), (z * (fx + .05), z * (top + .05)), (z * (fx - .05), z * top)], fill=g)
        d.ellipse([z * (fx - .05), z * (top - .01), z * (fx + .05), z * (top + .05)], fill=(200, 230, 200))
    for fx, fy in [(.3, .58), (.7, .58), (.5, .6)]:
        _c(d, z * fx, z * fy, z * .1, g2)
    d.rounded_rectangle([z * .26, z * .62, z * .74, z * .88], radius=z * .03, fill=(200, 160, 100))
    for fy in (.68, .76, .84):
        d.rectangle([z * .26, z * fy, z * .74, z * (fy + .015)], fill=(150, 110, 60))
    _c(d, z * .5, z * .2, 1, None)
    d.polygon([(z * .2, z * .2), (z * .26, z * .14), (z * .32, z * .2), (z * .26, z * .26)], fill=(230, 70, 70))


DRAW = dict(santa=santa, tree=tree, gift=gift, train=train, animal=animal, music=music, craft=craft, snow=snow, skate=skate, newyear=newyear)


def draw(kind, size, bg=(255, 236, 214)):
    z = size * S
    im = Image.new("RGBA", (z, z), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    _c(d, z / 2, z / 2, z * .48, bg)
    _sparkles(d, 6, z)
    DRAW.get(kind, gift)(d, z)
    return im.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    import sys
    row = Image.new("RGB", (len(DRAW) * 300, 300), (255, 249, 240))
    for i, k in enumerate(DRAW):
        row.paste(draw(k, 300), (i * 300, 0), draw(k, 300))
    row.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/illust.png")
