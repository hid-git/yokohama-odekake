/**
 * KidsTrip の X 自動投稿：最初の1回だけ使う「許可」の画面（Google Apps Script のウェブアプリ）。
 * 2026年12月以降に作った X のアプリは OAuth 2.0 でしか投稿できないので、ここで @KidsTrip_Y の許可をもらい、
 * 出てきた「リフレッシュトークン」を GitHub の Secrets（X_REFRESH_TOKEN）に入れる。
 * そのあとは GitHub Actions（tools/x_post.py）が自分でトークンを更新し続ける。
 *
 * 使い方：
 *  1. script.google.com で新しいプロジェクトを作り、このファイルの中身を貼る。
 *  2. 左の「プロジェクトの設定」→「スクリプト プロパティ」に X_CLIENT_ID と X_CLIENT_SECRET を入れる
 *     （X の Developer Console のアプリ → Keys & Tokens → OAuth 2.0 のクライアントID・シークレット）。
 *  3. 「デプロイ」→「新しいデプロイ」→ 種類「ウェブアプリ」、実行ユーザー「自分」、アクセス「全員」でデプロイし
 *     （「自分のみ」だと、Googleアカウントが複数ログインしたブラウザで開けないことがある。2026年12月6日）、
 *     出てきたウェブアプリのURL（…/exec）を、X のアプリの「ユーザー認証設定」のコールバックURLに入れる。
 *  4. そのURLを開いて「Xで許可する」を押し、@KidsTrip_Y で許可する。戻ってきた画面のリフレッシュトークンを
 *     GitHub の Secrets に X_REFRESH_TOKEN として入れる（この画面は閉じたら二度と出ない。人に見せない）。
 *  5. 許可が済んだら「デプロイを管理」でこのデプロイをアーカイブして止めておく（開いた人が許可の手続きを始められないように）。
 *     許可がやり直しになったとき（X_REFRESH_TOKEN が切れたとき）は、新しくデプロイして4をもう一度やる。
 */
var SCOPES = 'tweet.read tweet.write users.read offline.access';

function doGet(e) {
  var p = PropertiesService.getScriptProperties();
  var cid = p.getProperty('X_CLIENT_ID'), sec = p.getProperty('X_CLIENT_SECRET');
  var redirect = ScriptApp.getService().getUrl();
  if (!cid || !sec) return page('スクリプト プロパティに X_CLIENT_ID と X_CLIENT_SECRET を入れてください。');

  if (e && e.parameter && e.parameter.code) {
    var cache = CacheService.getScriptCache();
    var verifier = cache.get('v_' + e.parameter.state);
    if (!verifier) return page('許可の手続きが古くなりました。このページを開き直して、もう一度「Xで許可する」を押してください。');
    var res = UrlFetchApp.fetch('https://api.x.com/2/oauth2/token', {
      method: 'post', muteHttpExceptions: true,
      headers: { Authorization: 'Basic ' + Utilities.base64Encode(cid + ':' + sec) },
      payload: { grant_type: 'authorization_code', code: e.parameter.code, redirect_uri: redirect,
                 code_verifier: verifier, client_id: cid }
    });
    var j = {};
    try { j = JSON.parse(res.getContentText()); } catch (_) {}
    if (!j.refresh_token) return page('トークンを受け取れませんでした（' + res.getResponseCode() + '）：' + esc(res.getContentText()).slice(0, 300));
    return page('<b>許可できました。</b><br>下のリフレッシュトークンを、GitHub の Settings → Secrets and variables → Actions に ' +
      '<code>X_REFRESH_TOKEN</code> という名前で入れてください（人に見せない・この画面は閉じたら出ません）。' +
      '<p><textarea rows="4" style="width:100%" onclick="this.select()">' + esc(j.refresh_token) + '</textarea></p>' +
      '<p>許可された範囲：' + esc(j.scope || '') + '</p>');
  }

  var verifier = rand(64), state = rand(24);
  CacheService.getScriptCache().put('v_' + state, verifier, 600);
  var challenge = Utilities.base64EncodeWebSafe(
    Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, verifier, Utilities.Charset.US_ASCII)).replace(/=+$/, '');
  var url = 'https://x.com/i/oauth2/authorize?response_type=code' +
    '&client_id=' + encodeURIComponent(cid) +
    '&redirect_uri=' + encodeURIComponent(redirect) +
    '&scope=' + encodeURIComponent(SCOPES) +
    '&state=' + state + '&code_challenge=' + challenge + '&code_challenge_method=S256';
  return page('X で <b>@KidsTrip_Y</b> にログインした状態で、下のボタンを押してください。' +
    '<p><a target="_top" href="' + url + '" style="display:inline-block;padding:12px 20px;background:#1d9bf0;color:#fff;border-radius:999px;text-decoration:none">Xで許可する</a></p>' +
    '<p style="color:#666">このページのURL（コールバックURL）：<br><code>' + esc(redirect) + '</code></p>');
}

function rand(n) {
  var c = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~', s = '';
  for (var i = 0; i < n; i++) s += c.charAt(Math.floor(Math.random() * c.length));
  return s;
}
function esc(s) { return String(s).replace(/[&<>"]/g, function (m) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[m]; }); }
function page(body) {
  return HtmlService.createHtmlOutput('<div style="font-family:sans-serif;max-width:640px;margin:24px auto;line-height:1.7">' +
    '<h2>KidsTrip の X 自動投稿の許可</h2>' + body + '</div>').setTitle('KidsTrip X 許可')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
}
