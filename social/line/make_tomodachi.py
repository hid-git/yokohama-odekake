import base64, asyncio
from playwright.async_api import async_playwright
R='/home/claude/yokohama-odekake/'
logo='data:image/webp;base64,'+base64.b64encode(open(R+'img/logo.webp','rb').read()).decode()
qr='data:image/png;base64,'+base64.b64encode(open('/tmp/line_qr.png','rb').read()).decode()
G='#06C755'
base=f"""<style>*{{margin:0;box-sizing:border-box}}body{{font-family:'Noto Sans CJK JP','Noto Sans JP',sans-serif;color:#24323f}}
.bg{{position:absolute;inset:0;background:linear-gradient(180deg,#fff8ee 0%,#eefaf1 100%)}}
.qrbox{{background:#fff;border-radius:36px;box-shadow:0 10px 40px rgba(0,0,0,.08);text-align:center}}
.pill{{display:inline-block;background:{G};color:#fff;font-weight:900;border-radius:999px}}
.chk li{{list-style:none;font-weight:700}}
.chk li:before{{content:"✓ ";color:{G};font-weight:900}}</style>"""
story=base+f"""<body style="width:1080px;height:1920px;position:relative;overflow:hidden"><div class="bg"></div>
<div style="position:absolute;left:90px;right:90px;top:110px">
<img src="{logo}" style="height:120px">
<div style="margin-top:50px;font-size:46px;font-weight:700;color:{G}">LINE公式アカウント</div>
<div style="margin-top:20px;font-size:84px;font-weight:900;line-height:1.3">横浜の<br>週末おでかけ情報が<br>LINEに届く！</div>
<div style="margin-top:40px;font-size:42px;line-height:1.6">毎週金曜の夕方に、<br>今週末の子連れイベントを5つお届け</div>
<div class="qrbox" style="margin:50px auto 0;width:560px;padding:38px 0 34px">
<img src="{qr}" style="width:380px;height:380px;image-rendering:pixelated">
<div style="margin-top:14px;font-size:40px;font-weight:700;color:#7a8794">@402izwka</div>
<div class="pill" style="margin-top:22px;font-size:40px;padding:16px 44px">友だち追加は無料</div></div>
<ul class="chk" style="margin-top:44px;font-size:36px;line-height:1.8;padding:0">
<li>メニューから雨の日の行き先・授乳室も探せる</li><li>サイト：kidstrip.jp</li></ul>
</div></body>"""
wide=base+f"""<body style="width:1600px;height:900px;position:relative;overflow:hidden"><div class="bg"></div>
<div style="position:absolute;left:90px;top:80px;width:860px">
<img src="{logo}" style="height:96px">
<div style="margin-top:44px;font-size:38px;font-weight:700;color:{G}">LINE公式アカウント</div>
<div style="margin-top:10px;font-size:62px;font-weight:900;line-height:1.3">横浜の週末おでかけ情報が<br>LINEに届く！</div>
<div style="margin-top:28px;font-size:32px;line-height:1.6">毎週金曜の夕方に、<br>今週末の子連れイベントを5つお届け</div>
<ul class="chk" style="margin-top:30px;font-size:32px;line-height:1.8;padding:0">
<li>メニューから雨の日の行き先・授乳室も探せる</li><li>サイト：kidstrip.jp</li></ul></div>
<div class="qrbox" style="position:absolute;right:100px;top:150px;width:500px;padding:36px 0 34px">
<img src="{qr}" style="width:360px;height:360px;image-rendering:pixelated">
<div style="margin-top:10px;font-size:34px;font-weight:700;color:#7a8794">@402izwka</div>
<div class="pill" style="margin-top:18px;font-size:34px;padding:12px 36px">友だち追加は無料</div></div></body>"""
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(executable_path='/usr/bin/google-chrome')
        for name,html,w,h in [('kidstrip_line_tomodachi_story.png',story,1080,1920),('kidstrip_line_tomodachi_wide.png',wide,1600,900)]:
            pg=await b.new_page(viewport={'width':w,'height':h}); await pg.set_content(html); await pg.wait_for_timeout(300)
            await pg.screenshot(path='/tmp/lineqr/'+name)
        await b.close()
asyncio.run(main())
