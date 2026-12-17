# 金曜の「今週末5選」の自動投稿の素材

金曜の朝の更新で、`social/weekly/その金曜の日付（例 2026-12-11）/` に次の3つを入れて commit・push する。
GitHub Actions（`.github/workflows/social-post.yml`）が、その日の夕方に自動で投稿する。

- `line.txt` … LINE の配信文（17:30 に友だち全員へ配信）
- `reel.mp4` … `tools/short/make_short.py` で作った縦動画（18:30 に Instagram のリールとして投稿。https://kidstrip.jp/social/weekly/日付/reel.mp4 から渡す）
- `ig_caption.txt` … リールのキャプション（ハッシュタグ5つまで）

その金曜だけ止めたいときは、同じフォルダに `HOLD` という名前のファイルを置く。
LINE VOOM の投稿は自動にできないので、今までどおり手で載せる。

`youtube.txt` は YouTube ショートのタイトルと説明の控え（1行目がタイトル）。自動投稿はないので、利用者が手で載せる。
