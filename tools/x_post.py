#!/usr/bin/env python3
"""KidsTrip の X（旧Twitter）自動投稿。GitHub Actions（.github/workflows/x-post.yml）から動く。

  python3 tools/x_post.py daily   … 1日1回のイベント紹介（近い日のイベントから1件を選ぶ）
  python3 tools/x_post.py stop    … 中止の速報（EVENTS の stop に新しく足された日を投稿）
  python3 tools/x_post.py seed    … いまある stop を「投稿済み」にするだけ（最初の1回・大量投稿を防ぐ）

鍵（OAuth 2.0：X_CLIENT_ID・X_CLIENT_SECRET・X_REFRESH_TOKEN。2026年12月以降に作ったアプリはこちら。
古いアプリの OAuth 1.0a：X_API_KEY・X_API_SECRET・X_ACCESS_TOKEN・X_ACCESS_SECRET）が環境変数にないとき、
または X_DRY_RUN=1 のときは、投稿せずに文を表示するだけ（tools/x_posted.json も変えない）。
投稿したものは tools/x_posted.json に残し、同じものを二度投稿しない。
文はデータ（js/data.js）にあることだけで作る（推測しない）。
"""
import base64, datetime as dt, hashlib, hmac, json, os, random, re, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "tools" / "x_posted.json"
SITE = "https://kidstrip.jp"
JST = dt.timezone(dt.timedelta(hours=9))
WEEK = "月火水木金土日"
TAGS = "#横浜イベント #子連れおでかけ"


def load_events():
    js = (r"const fs=require('fs'),vm=require('vm');const c={};vm.createContext(c);"
          r"vm.runInContext(fs.readFileSync('js/data.js','utf8')+';globalThis.E=EVENTS',c);"
          r"process.stdout.write(JSON.stringify(c.E))")
    out = subprocess.run(["node", "-e", js], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def event_ids():
    pages = json.loads((ROOT / "tools" / "pages.json").read_text(encoding="utf-8"))
    ids = {}
    for pid, v in pages.get("event", {}).items():
        ids.setdefault(v.get("name"), pid)
    return ids


def to_date(md, today):
    m, d = map(int, md.split("/"))
    x = dt.date(today.year, m, d)
    if x < today - dt.timedelta(days=180):
        x = dt.date(today.year + 1, m, d)
    return x


def label(x):
    return f"{x.month}/{x.day}({WEEK[x.weekday()]})"


def weighted_len(s):
    # X の文字数：URL は23字、全角などは2として数える（上限280）
    import re
    n = 0
    parts = re.split(r"(https?://\S+)", s)
    for p in parts:
        if p.startswith("http"):
            n += 23
        else:
            for ch in p:
                o = ord(ch)
                n += 1 if (o <= 0x10FF or 0x2000 <= o <= 0x200D or 0x2010 <= o <= 0x201F or 0x2032 <= o <= 0x2037) else 2
    return n


NOLINK = "くわしくはプロフィールのリンクから"


# 会場・まちの名前のハッシュタグ（その場所で探している人に見つかるように。利用者の希望、2026年12月19日）。
# 上から順に、会場名・題名に合ったものを最大2つ。合わなければ区の名前（#港北区 など）。
PLACE_TAGS = [
    (r"赤レンガ", "#横浜赤レンガ倉庫"), (r"ワールドポーターズ", "#横浜ワールドポーターズ"), (r"ランドマーク", "#ランドマークプラザ"),
    (r"MARK IS", "#MARKISみなとみらい"), (r"クイーンズスクエア", "#クイーンズスクエア横浜"), (r"コレットマーレ", "#コレットマーレ"),
    (r"ハンマーヘッド", "#横浜ハンマーヘッド"), (r"山下公園", "#山下公園"), (r"大さん橋", "#大さん橋"), (r"横浜公園", "#横浜公園"),
    (r"BASEGATE", "#BASEGATE横浜関内"), (r"パシフィコ", "#パシフィコ横浜"), (r"象の鼻", "#象の鼻テラス"), (r"マリンタワー", "#横浜マリンタワー"),
    (r"中華街", "#横浜中華街"), (r"ららぽーと", "#ららぽーと横浜"), (r"トレッサ", "#トレッサ横浜"), (r"ノースポート", "#ノースポートモール"),
    (r"モザイクモール", "#モザイクモール港北"), (r"ソラトス", "#ゆめが丘ソラトス"), (r"たまプラーザ", "#たまプラーザ"),
    (r"ベイクォーター", "#横浜ベイクォーター"), (r"アピタテラス", "#アピタテラス横浜綱島"), (r"アソビル", "#アソビル"),
    (r"ズーラシア", "#ズーラシア"), (r"野毛山動物園", "#野毛山動物園"), (r"金沢動物園", "#金沢動物園"), (r"こどもの国", "#こどもの国"),
    (r"八景島", "#八景島シーパラダイス"), (r"三溪園", "#三溪園"), (r"アンパンマン", "#横浜アンパンマンこどもミュージアム"),
    (r"カップヌードル", "#カップヌードルミュージアム"), (r"宇宙科学館", "#はまぎんこども宇宙科学館"), (r"原鉄道", "#原鉄道模型博物館"),
    (r"日産スタジアム", "#日産スタジアム"), (r"横浜アリーナ", "#横浜アリーナ"),
    (r"みなとみらい|グランモール|MMテラス|シンフォステージ", "#みなとみらい"), (r"関内|馬車道|伊勢佐木", "#関内"),
    (r"元町", "#元町"), (r"新横浜", "#新横浜"), (r"センター北|センター南", "#センター北"), (r"横浜駅|高島屋|そごう|ジョイナス|ニュウマン|スカイビル", "#横浜駅"),
]


def place_tags(e, n=2):
    import re as _re
    v = f"{e.get('venue', '')} {e.get('t', '')}"
    out = []
    for pat, tag in PLACE_TAGS:
        if _re.search(pat, v) and tag not in out:
            out.append(tag)
        if len(out) >= n:
            break
    if not out and e.get("ward"):
        out.append("#" + e["ward"])
    return " ".join(out)


def fit(lines, url, limit=280, extra=""):
    """lines を上から入るだけ入れ、最後に URL（なければ NOLINK の一言）とタグ。入らない行は短くする。
    X の API はリンク付きの投稿が1回0.20ドル、リンクなしが0.015ドルなので、ふだんの紹介はリンクなし、
    中止の速報だけリンク付きにしている（利用者の方針、2026年12月6日）。本文に kidstrip.jp などのドメインも書かない（リンクとみなされるため）。"""
    tail = f"\n{url or NOLINK}\n{TAGS}" + (f" {extra}" if extra else "")
    if not url:  # リンクなしの投稿では、文の中のドメイン（例：xxx.com・xxx.jp）も消す
        import re
        lines = [re.sub(r"(https?://)?[A-Za-z0-9.-]+\.(jp|com|net|org|info|io|me|tv|co)(/\S*)?", "", ln).strip() for ln in lines]
    out = []
    for ln in lines:
        trial = "\n".join(out + [ln]) + tail
        if weighted_len(trial) <= limit:
            out.append(ln)
            continue
        # 短くして入れられるなら入れる
        room = limit - weighted_len("\n".join(out + [""]) + tail) - 2
        cut = ""
        for ch in ln:
            if weighted_len(cut + ch) > room:
                break
            cut += ch
        # 文の途中で切れないよう、入る範囲の最後の「。」までにする（なければ「…」で切る）
        dot = cut.rfind("。")
        if dot >= 7:
            out.append(cut[:dot + 1])
        elif len(cut) >= 8:
            out.append(cut + "…")
        break
    return "\n".join(out) + tail


def url_for(ev, ids, campaign):
    pid = ev.get("id") or ids.get(ev["t"])
    path = f"/event/{pid}/" if pid else "/"
    return f"{SITE}{path}?utm_source=x&utm_campaign={campaign}"


def age_label(t):
    """対象の文から「記載なし」の部分を外す（「対象は公式ページに記載なし」をSNSに出さない）。"""
    import re as _re
    t = _re.sub(r"[（(][^（）()]*記載なし[^（）()]*[）)]", "", t or "").strip()
    return "" if (not t or "記載なし" in t) else t

def age_short(t, n=14):
    """対象を n 字までに。途中で「…」と切れないよう、まず（ ）の中を外し、それでも長ければ「・」「、」の切れ目までにする。"""
    import re as _re
    t = age_label(t)
    if len(t) <= n:
        return t
    t2 = _re.sub(r"[（(][^（）()]*[）)]?", "", t).strip()
    if t2 and len(t2) <= n:
        return t2
    t2 = t2 or t
    first = t2.split("。")[0]
    if first and len(first) <= n and "。" in t2:
        return first
    for sep in ("・", "、", "／", " "):
        cut = t2[:n].rfind(sep)
        if cut >= 4:
            return t2[:cut] + "など"
    return ""


def short(s, n=60):
    s = (s or "").strip()
    return s if len(s) <= n else s[:n] + "…"


def short_sent(s, n=70):
    """概要を n 字までに。文の途中で切れないよう、入る範囲の最後の「。」で切る（なければ「…」）。"""
    s = (s or "").strip()
    if len(s) <= n:
        return s
    dot = s[:n].rfind("。")
    return s[:dot + 1] if dot >= 10 else s[:n] + "…"


# ---- X API（OAuth 1.0a ユーザー認証で POST /2/tweets） ----
def oauth_header(method, url, keys):
    p = {
        "oauth_consumer_key": keys["X_API_KEY"], "oauth_nonce": base64.b16encode(os.urandom(16)).decode(),
        "oauth_signature_method": "HMAC-SHA1", "oauth_timestamp": str(int(time.time())),
        "oauth_token": keys["X_ACCESS_TOKEN"], "oauth_version": "1.0",
    }
    q = lambda s: urllib.parse.quote(s, safe="~")
    base = "&".join([method, q(url), q("&".join(f"{q(k)}={q(v)}" for k, v in sorted(p.items())))])
    key = f"{q(keys['X_API_SECRET'])}&{q(keys['X_ACCESS_SECRET'])}"
    p["oauth_signature"] = base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth " + ", ".join(f'{q(k)}="{q(v)}"' for k, v in sorted(p.items()))


_BEARER = None


def oauth2_bearer():
    """OAuth 2.0（ユーザー認証）のアクセストークンを、保存してあるリフレッシュトークンから作る。
    2026年12月1日以降に作ったXのアプリは OAuth 1.0a が使えないため（Developer Console の表示）。
    リフレッシュトークンは使うたびに新しいものに替わる（古いものは使えなくなる）ので、
    受け取った新しいものをすぐ GitHub の Secrets（X_REFRESH_TOKEN）に入れ直す（GH_TOKEN＝GH_PAT が要る）。"""
    global _BEARER
    if _BEARER:
        return _BEARER
    cid, sec, rt = (os.environ.get(k, "") for k in ("X_CLIENT_ID", "X_CLIENT_SECRET", "X_REFRESH_TOKEN"))
    body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": rt, "client_id": cid}).encode()
    auth = base64.b64encode(f"{cid}:{sec}".encode()).decode()
    req = urllib.request.Request("https://api.x.com/2/oauth2/token", data=body, method="POST",
                                 headers={"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            j = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Xのトークンの更新に失敗 {e.code}: {e.read().decode()[:300]}（tools/x-oauth-apps-script.gs でもう一度許可して X_REFRESH_TOKEN を入れ直す）")
    new_rt = j.get("refresh_token")
    if new_rt and new_rt != rt:
        repo = os.environ.get("GITHUB_REPOSITORY", "hid-git/yokohama-odekake")
        r = subprocess.run(["gh", "secret", "set", "X_REFRESH_TOKEN", "--repo", repo], input=new_rt, text=True, capture_output=True)
        if r.returncode != 0:
            print("注意：新しい X_REFRESH_TOKEN を Secrets に保存できなかった（GH_PAT を確かめる）。次の回は許可のやり直しが要る:", r.stderr[:300], file=sys.stderr)
        else:
            print("X_REFRESH_TOKEN を新しいものに入れ直した")
    _BEARER = j["access_token"]
    return _BEARER


def has_keys():
    o2 = all(os.environ.get(k) for k in ("X_CLIENT_ID", "X_CLIENT_SECRET", "X_REFRESH_TOKEN"))
    o1 = all(os.environ.get(k) for k in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET"))
    return "oauth2" if o2 else ("oauth1" if o1 else None)


def post(text):
    mode = has_keys()
    if os.environ.get("X_DRY_RUN") == "1" or not mode:
        print("---- 投稿しない（DRY RUN／鍵なし）----\n" + text + f"\n（{weighted_len(text)}/280）")
        return False
    url = "https://api.x.com/2/tweets"
    if mode == "oauth2":
        authz = f"Bearer {oauth2_bearer()}"
    else:
        keys = {k: os.environ[k] for k in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")}
        authz = oauth_header("POST", url, keys)
    req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(), method="POST",
                                 headers={"Authorization": authz, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print("投稿しました:", r.read().decode()[:300])
            return True
    except urllib.error.HTTPError as e:
        print("投稿に失敗:", e.code, e.read().decode()[:500], file=sys.stderr)
        raise


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"daily": {}, "stop": []}


def save_state(st):
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


# 人が多く集まる会場・キャラクター（サイトでもよく開かれる）を優先し、近所の人向けの会場は後に回す（利用者の希望、2026年12月18日）
BIG = re.compile(r"赤レンガ|ワールドポーターズ|ランドマーク|MARK IS|クイーンズスクエア|みなとみらい東急|コレットマーレ|ハンマーヘッド|山下公園|大さん橋|横浜公園|BASEGATE|パシフィコ|グランモール|象の鼻|マリンタワー|中華街|"
                 r"ららぽーと|トレッサ|ノースポート|モザイクモール|ソラトス|たまプラーザ テラス|ベイクォーター|そごう|高島屋|ジョイナス|ニュウマン|アソビル|キュービックプラザ|アピタテラス|南部市場|IKEA|"
                 r"ズーラシア|野毛山動物園|金沢動物園|こどもの国|八景島|三溪園|アンパンマン|カップヌードル|宇宙科学館|原鉄道|人形の家|日産スタジアム|横浜アリーナ|Kアリーナ")
CHARA = re.compile(r"パウ・?パトロール|レゴ|トーマス|プラレール|すみっコ|ポケモン|サンリオ|ブルーイ|ムーミン|ドラえもん|ディズニー|シナぷしゅ|マインクラフト|プリキュア|仮面ライダー|サンタ|出初式|花火")
LOCAL = re.compile(r"地区センター|コミュニティハウス|コミュニティ・?スクール|ケアプラザ|子育て支援拠点|つどいの広場|保育園|図書館|区役所|公会堂|町内会館|自治会館|スポーツ会館|ログハウス|プレイパーク")


def pull(e):
    """集まりやすさの点。会場名（なければ題名）で決める。"""
    v = f"{e.get('venue', '')} {e['t']}"
    if LOCAL.search(v):
        return 1 if CHARA.search(e["t"]) else -3
    return (5 if BIG.search(v) else 0) + (2 if CHARA.search(e["t"]) else 0)


def base(t):
    """題名から（ ）の中・年・月・回の数字を外した形。月ごと・年ごとに項目が分かれた同じ催しを見分ける。"""
    t = re.sub(r"[（(].*?[）)]", "", t or "")
    return re.sub(r"第?[0-9０-９]+(年|月|回|日)?|[\s　!！?？・〜~「」『』【】♪★☆]", "", t)


def big_key(e):
    m = BIG.search(f"{e.get('venue', '')} {e['t']}")
    return m.group(0) if m else (e.get("venue") or "")[:8]


def seen(events, ids, st, today):
    """これまでに紹介したもの：同じ催しの名前（base＋会場）と、7日以内に紹介した会場。"""
    names = dict(st.get("names", {}))
    pages = json.loads((ROOT / "tools" / "pages.json").read_text(encoding="utf-8")).get("event", {})
    by_id = {ids.get(e["t"]) or e["t"]: e for e in events}
    bases, recent = set(), set()
    for d, pid in st["daily"].items():
        e = by_id.get(pid)
        t = names.get(d) or (e and e["t"]) or pages.get(pid, {}).get("name")
        if not t:
            continue
        b = base(t)
        bases.add((b, big_key(e or {"t": t})))
        bases.add((b, big_key({"t": t})))
        if 0 <= (today - dt.date.fromisoformat(d)).days <= 7:
            recent.add(big_key(e or {"t": t}))
    return bases, recent


_RANK = None


def rank():
    """サイトでこの7日によく見られたイベント（見た人の数）。記録のApps Scriptの ?rank=7 から。取れないときは空（今までどおり選ぶ）。"""
    global _RANK
    if _RANK is not None:
        return _RANK
    _RANK = {}
    try:
        m = re.search(r'const TRACK_URL = "(https://script\.google\.com/[^"]+)"', (ROOT / "js" / "data.js").read_text(encoding="utf-8"))
        with urllib.request.urlopen(m.group(1) + "?rank=7", timeout=60) as r:
            j = json.loads(r.read().decode())
        for k, n in (j.get("ids") or []) + (j.get("names") or []):
            _RANK[str(k)] = _RANK.get(str(k), 0) + int(n)
        print(f"アクセスの順位：{len(_RANK)}件", file=sys.stderr)
    except Exception as ex:  # 順位がなくても投稿は止めない
        print("アクセスの順位は取れなかった（今までどおり選ぶ）:", type(ex).__name__, file=sys.stderr)
    return _RANK


def popular(e, ids):
    n = rank().get(ids.get(e["t"]), 0) + rank().get(e["t"], 0)
    return min(6, 1 + n // 2) if n >= 2 else 0


LONG_DAYS = (1, 3)  # 火・木は、何週間も続くもの（赤レンガのスケートなど）から選ぶ（利用者の希望、2026年12月18日）


def period_end(e, today):
    """会期のある ongoing の最後の日。会期の中でなければ None。長すぎるもの（半年より長い）は催しとみなさない。"""
    m = re.match(r"(?:(\d{4})/)?(\d{1,2})/(\d{1,2})〜(?:(\d{4})/)?(\d{1,2})/(\d{1,2})", e.get("period") or "")
    if not m:
        return None
    y1, m1, d1, y2, m2, d2 = m.groups()
    try:
        a = dt.date(int(y1), int(m1), int(d1)) if y1 else to_date(f"{m1}/{d1}", today)
        b = dt.date(int(y2), int(m2), int(d2)) if y2 else dt.date(a.year + (int(m2) < a.month), int(m2), int(d2))
    except ValueError:
        return None
    return b if a <= today < b and (b - a).days <= 183 else None


def pick_long(events, ids, today, posted_ids, st):
    bases, recent = seen(events, ids, st, today)
    cands = []
    for e in events:
        end = period_end(e, today) if e.get("kind") == "ongoing" else None
        if not end or e.get("officialOnly") or e.get("noShare") or e.get("stop") or f"{today.month}/{today.day}" in (e.get("closed") or []):
            continue
        if ids.get(e["t"]) in posted_ids or e["t"] in posted_ids or (base(e["t"]), big_key(e)) in bases or (base(e["t"]), big_key({"t": e["t"]})) in bases:
            continue
        if pull(e) < 5:  # 大きな会場のものだけ
            continue
        txt = " ".join(str(e.get(k) or "") for k in ("period", "time", "tip"))
        if re.search(WEEK[today.weekday()] + r"[^。／]{0,12}休", txt) or re.search(r"土日|平日だけ|の平日", (e.get("period") or "") + e["t"]):
            continue  # その曜日が休みのもの・曜日が決まっているものは「開催中」と出さない
        sc = pull(e) + popular(e, ids) + (2 if (end - today).days <= 14 else 0) + (1 if e.get("price") == "free" else 0)
        sc -= 8 if big_key(e) in recent else 0
        cands.append((sc, random.random(), end, None, e))
    cands.sort(key=lambda c: (-c[0], c[1]))
    return cands[0] if cands and cands[0][0] > 0 else None


def pick_daily(events, ids, today, posted_ids, st=None, bonus=None):
    bases, recent = seen(events, ids, st, today) if st else (set(), set())
    cands = []
    for e in events:
        if st and ((base(e["t"]), big_key(e)) in bases or (base(e["t"]), big_key({"t": e["t"]})) in bases):
            continue  # 名前の月・年がちがうだけの同じ催しも、二度紹介しない
        if e.get("kind") != "limited" or e.get("officialOnly") or e.get("noShare"):
            continue
        if e["t"] in posted_ids or (ids.get(e["t"]) in posted_ids):
            continue
        for md in e.get("days", []):
            x = to_date(md, today)
            gap = (x - today).days
            if not 0 <= gap <= 6 or (e.get("stop") or {}).get(md):
                continue
            sc = 0
            sc += 3 if x.weekday() >= 5 else 0          # 週末を優先
            sc += 2 if gap <= 1 else (1 if gap <= 3 else 0)
            sc += 2 if e.get("price") == "free" else 0
            sc += 1 if e.get("resv") is False else 0
            sc += 1 if (e.get("age") or [99])[0] <= 2 else 0
            sc += 2 if (e.get("age") or [0, 99])[-1] <= 12 else 0   # 子ども向けのものを優先
            sc += 1 if e.get("place", "").startswith("屋内") else 0
            sc += pull(e) + popular(e, ids)
            sc += bonus(e) if bonus else 0
            sc -= 8 if big_key(e) in recent else 0     # 7日以内に紹介した会場は、ほかになければ
            cands.append((sc, random.random(), x, md, e))
            break
    cands.sort(key=lambda c: (-c[0], c[1]))
    return cands[0] if cands else None


def daily(events, ids, st, today):
    key = today.isoformat()
    if key in st["daily"]:
        print("今日はもう投稿済み:", st["daily"][key])
        return False
    posted = set(st["daily"].values())
    c = pick_long(events, ids, today, posted, st) if today.weekday() in LONG_DAYS else None
    c = c or pick_daily(events, ids, today, posted, st)
    if not c:
        print("投稿できるイベントがない")
        return False
    _, _, x, md, e = c
    when = "今日" if x == today else ("あした" if (x - today).days == 1 else "")
    head = f"📅 {when}{label(x)} {e['t']}" if md else f"📅 開催中（{label(x)}まで） {e['t']}"
    price = "無料" if e.get("price") == "free" else short(e.get("priceText"), 14)
    info = "・".join(filter(None, [e.get("ward"), price, age_short(e.get("ageText"), 14)]))
    lines = [head, info, short_sent(e.get("sum"), 70)]
    text = fit(lines, None, extra=place_tags(e))  # ふだんの紹介はリンクなし（料金を抑えるため）
    if post(text):
        st["daily"][key] = ids.get(e["t"]) or e["t"]
        st.setdefault("names", {})[key] = e["t"]
        return True
    return False


def stops(events, ids, st, today, seed=False):
    done = set(st["stop"])
    changed = False
    for e in events:
        for md, why in (e.get("stop") or {}).items():
            k = f"{ids.get(e['t']) or e['t']}|{md}"
            if k in done:
                continue
            x = to_date(md, today)
            if seed or x < today:
                st["stop"].append(k); done.add(k); changed = True
                continue
            lines = [f"⛔ 速報：{label(x)}の「{e['t']}」は{why}", "（主催・会場の公式の発表より）"]
            text = fit(lines, url_for(e, ids, "stop"))
            if post(text):
                st["stop"].append(k); done.add(k); changed = True
    return changed


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "daily"
    today = dt.datetime.now(JST).date()
    events, ids, st = load_events(), event_ids(), load_state()
    if mode == "daily":
        ch = daily(events, ids, st, today)
        if ch:
            save_state(st)  # 先に残す（このあとで失敗しても二重に投稿しないように）
        ch = stops(events, ids, st, today) or ch  # 順番待ちで消えた速報があれば、ここで拾う（同じプロセスで：トークンは1回しか使えないため）
    elif mode == "stop":
        ch = stops(events, ids, st, today)
    elif mode == "seed":
        ch = stops(events, ids, st, today, seed=True) or not STATE.exists()
    else:
        sys.exit("mode は daily / stop / seed")
    # 記録は約1年残す（同じ催しを二度紹介しないため。1年たてば、次の年の同じ催しは紹介してよい）
    lim = (today - dt.timedelta(days=330)).isoformat()
    for k0 in ("daily", "names"):
        if k0 in st:
            st[k0] = {k: v for k, v in st[k0].items() if k >= lim}
    if ch:
        save_state(st)


if __name__ == "__main__":
    main()
