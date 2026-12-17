"use strict";
// ---------- ログ送信(自動更新の逆)。「更新」の横のボタン。送るものを見せて、本人が OK したときだけ、Fox の受け口へ送る ----------
// 何が送られるか(消したものの一覧・各ファイルの見本)を出す。送るのは、ここで見せたものと同じ zip(サーバー側 logsend_core が覚えている)。合言葉は無い。
function lsClose() { const d = $("#logsenddlg"); if (d) d.remove(); }
async function lsApi(body) {
  const r = await fetch("/api/logsend", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.json();
}
const lsKB = (n) => (n >= 1e6 ? (n / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1000)) + " KB");
function lsDraw(pv, msg, done) {
  lsClose();
  const files = pv.files || [];
  const sendable = files.filter((f) => f.sent);
  const rows = files.map((f) => `<tr><td>${esc(f.name)}</td><td style="text-align:right">${f.sent ? esc(lsKB(f.size_out)) : "—"}</td><td>${esc(f.note || (f.sent ? "" : ""))}</td></tr>`).join("");
  const rem = (pv.removed || []).map((r) => `<li>${esc(r.kind)}: ${esc(r.count)} か所</li>`).join("");
  const samples = sendable.map((f) => `<details><summary>${esc(f.name)} の終わりの見本（消したあと）</summary><pre style="max-height:160px;overflow:auto;white-space:pre-wrap">${esc((f.sample || []).join("\n"))}</pre></details>`).join("");
  const html = `<div id="logsenddlg" style="position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:9999;display:flex;align-items:center;justify-content:center">
    <div class="panel" style="background:var(--panel,#1e2230);max-width:760px;width:94vw;max-height:90vh;overflow:auto;padding:16px;border-radius:8px">
      <h3 style="margin:0 0 8px">ログ送信</h3>
      <p class="muted" style="margin:0 0 8px"><b>これを送ります</b>: このツールのログ・記録から、個人情報を抜いたものを zip にして、開発者（Fox）の受け口 <code>${esc(pv.site)}</code> へ上げます（自動更新の逆向きです）。送る前に自分で確かめられます。</p>
      ${sendable.length ? `<table class="tbl" style="width:100%"><thead><tr><th>ファイル</th><th>送る大きさ</th><th>メモ</th></tr></thead><tbody>${rows}</tbody></table>
        <div class="muted">zip にした大きさ: ${esc(lsKB(pv.zip_bytes))}（上限 ${esc(lsKB(pv.limit))}）</div>
        <h4 style="margin:10px 0 4px">消した・置きかえたもの（数だけ。元の値は残しません）</h4>
        ${rem ? `<ul style="margin:0 0 6px 1.2em">${rem}</ul>` : `<div class="muted">消すものは見つかりませんでした。</div>`}
        <div class="muted">キャラ名は「キャラ1…」、アカウントID は「アカウントID1…」に置きかえます。<b>送らないファイル</b>（鍵が入っているため）: ${esc((pv.never || []).join("・"))}</div>
        ${samples}`
        : `<div class="empty">送れるログ・記録がまだありません。</div>`}
      <div id="logsendmsg" style="min-height:1.4em;margin-top:8px;${done ? "color:var(--ok,#6c6)" : "color:var(--bad,#e88)"}">${esc(msg || (pv.already ? "この内容はもう送りました。" : (pv.wait ? "続けて送れません。あと" + Math.ceil(pv.wait / 60) + "分待ってください。" : "")))}</div>
      <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:8px">
        <button class="ghost" id="logsendcancel">${done ? "閉じる" : "やめる"}</button>
        ${done ? "" : `<button id="logsendok" ${sendable.length && !pv.already && !pv.wait ? "" : "disabled"}>この内容で送る</button>`}
      </div>
    </div></div>`;
  document.body.insertAdjacentHTML("beforeend", html);
  $("#logsendcancel").onclick = lsClose;
  const ok = $("#logsendok");
  if (ok) ok.onclick = async () => {
    ok.disabled = true; $("#logsendmsg").textContent = "送っています…";
    let res;
    try { res = await lsApi({ do: "send", digest: pv.digest }); } catch (e) { res = { ok: false, error: "この PC のツールにつながりません" }; }
    if (res.ok) lsDraw(pv, `送りました（${lsKB(res.bytes)}）。ありがとうございます。`, true);
    else if (res.changed) { let pv2 = null; try { pv2 = await lsApi({ do: "preview" }); } catch {} lsDraw(pv2 || pv, res.error, false); }
    else { $("#logsendmsg").textContent = res.error || "送れませんでした"; ok.disabled = false; }
  };
}
async function lsOpen() {
  const b = $("#logsend"); if (b) { b.disabled = true; b.textContent = "準備中…"; }
  let pv = null;
  try { pv = await lsApi({ do: "preview" }); } catch {}
  if (b) { b.disabled = false; b.textContent = "ログ送信"; }
  if (!pv || !pv.files) { alert("送る内容を作れませんでした（ログ送信が使えない状態です）。"); return; }
  lsDraw(pv, "", false);
}
(function lsInit() {
  const b = $("#logsend");
  if (!b) return;
  if (typeof LOCAL !== "undefined" && LOCAL) b.hidden = false;      // この PC のツールの画面だけ
  b.onclick = lsOpen;
})();
