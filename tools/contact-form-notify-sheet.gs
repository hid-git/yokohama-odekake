/**
 * KidsTrip お問い合わせ（回答のスプレッドシート側に入れる版）
 * → フォームの回答が入るたびに、中身を info@kidstrip.jp にメールで送る
 *
 * 使い方（回答のスプレッドシートで1回だけ）：
 * 1. スプレッドシートの上のメニュー「拡張機能」→「Apps Script」を開く
 * 2. 中身をすべて消して、このファイルの中身を貼り付けて保存
 * 3. 上の関数の選択で「setup」を選んで「実行」→ 許可の画面が出たら許可する
 *    （「このアプリは確認されていません」と出たら「詳細」→「（安全ではないページ）に移動」）
 * 4. 試しにフォームから送ってみて、info@kidstrip.jp にメールが届けば完了
 *
 * ※ フォーム側に contact-form-notify.gs も入れると、メールが2通届く。どちらか片方だけにする。
 */

const NOTIFY_TO = "info@kidstrip.jp";
// 回答が入るスプレッドシート（アドレスの /d/ と /edit の間）
const SHEET_ID = "1yA34lKi_UhR7f9CYDBd0pCkgBuTalzqX-7hUmDdsJxU";

function setup() {
  const ss = SpreadsheetApp.openById(SHEET_ID);
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === "notify")
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger("notify").forSpreadsheet(ss).onFormSubmit().create();
}

function notify(e) {
  const sheet = e.range.getSheet();
  const head = sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0];
  const vals = e.values || e.range.getValues()[0];
  let replyTo = "";
  const lines = [];
  let first = "";
  head.forEach((q, i) => {
    if (!q || /タイムスタンプ|Timestamp/i.test(q)) return;
    const a = String(vals[i] == null || vals[i] === "" ? "（空欄）" : vals[i]);
    if (!first && a !== "（空欄）") first = a;
    lines.push("■ " + q + "\n" + a + "\n");
    if (!replyTo && /メール|mail/i.test(q) && /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(a.trim())) replyTo = a.trim();
  });
  const when = Utilities.formatDate(new Date(), "Asia/Tokyo", "yyyy/MM/dd HH:mm");
  const body = "KidsTrip のお問い合わせフォームに送信がありました（" + when + "）。\n\n" +
    lines.join("\n") +
    "\n----\n回答のスプレッドシート：" + "https://docs.google.com/spreadsheets/d/" + SHEET_ID + "/edit";
  const opt = { to: NOTIFY_TO, subject: "【KidsTrip お問い合わせ】" + first.slice(0, 30), body: body, name: "KidsTrip お問い合わせ" };
  if (replyTo) opt.replyTo = replyTo;
  MailApp.sendEmail(opt);
}
