/**
 * KidsTrip お問い合わせフォーム → info@kidstrip.jp にメールで知らせる
 *
 * 使い方（Googleフォームの編集画面で1回だけ）：
 * 1. フォームの右上「︙」→「スクリプト エディタ」を開く
 * 2. 中身をすべて消して、このファイルの中身を貼り付けて保存
 * 3. 上の関数の選択で「setup」を選んで「実行」→ 許可の画面が出たら許可する
 *    （「このアプリは確認されていません」と出たら「詳細」→「（安全ではないページ）に移動」）
 * 4. 試しにフォームから送ってみて、info@kidstrip.jp にメールが届けば完了
 *
 * ・回答はすべての質問と答えをそのままメールの本文に入れる
 * ・フォームに「メールアドレス」の質問がある（またはメールアドレスを収集している）ときは、
 *   メールの「返信」でそのまま相手に返せるようにする
 * ・回答はこれまでどおりフォームの「回答」タブ（とリンクしたスプレッドシート）にも残る
 */

const NOTIFY_TO = "info@kidstrip.jp";

function setup() {
  const form = FormApp.getActiveForm();
  // 同じ通知が二重に動かないよう、前に作ったものは消してから作る
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === "notify")
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger("notify").forForm(form).onFormSubmit().create();
}

function notify(e) {
  const res = e.response;
  const when = Utilities.formatDate(res.getTimestamp(), "Asia/Tokyo", "yyyy/MM/dd HH:mm");
  let replyTo = res.getRespondentEmail ? res.getRespondentEmail() : "";
  const lines = [];
  res.getItemResponses().forEach(r => {
    const q = r.getItem().getTitle();
    let a = r.getResponse();
    if (Array.isArray(a)) a = a.join("、");
    a = String(a || "（空欄）");
    lines.push("■ " + q + "\n" + a + "\n");
    if (!replyTo && /メール|mail/i.test(q) && /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(a.trim())) replyTo = a.trim();
  });
  const first = (lines[0] || "").split("\n")[1] || "";
  const subject = "【KidsTrip お問い合わせ】" + first.slice(0, 30);
  const body = "KidsTrip のお問い合わせフォームに送信がありました（" + when + "）。\n\n" +
    lines.join("\n") +
    "\n----\nフォームの回答一覧：" + FormApp.getActiveForm().getEditUrl().replace(/\/edit.*$/, "/edit#responses");
  const opt = { to: NOTIFY_TO, subject: subject, body: body, name: "KidsTrip お問い合わせ" };
  if (replyTo) opt.replyTo = replyTo;
  MailApp.sendEmail(opt);
}
