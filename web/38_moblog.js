"use strict";
// ---------- ログ送信(古城の敵データ用)。「更新」の横のボタン。送る中身を出して、本人が OK したときだけ送る ----------
// 送るのは 敵名・技名・回数・合計ダメージ・場所 だけ(キャラ名・アカウントID は入れない)。合言葉は保存しない(この画面を開いている間だけ覚える)。
// サーバー側: moblog_core.py(/api/moblog)。送る直前にもう一度中身を作り直し、ここで見せた中身(digest)と違えば送らない
let MOBLOG_PASS = "";
function moblogCloseDlg() { const d = $("#moblogdlg"); if (d) d.remove(); }
async function moblogApi(body) {
  const r = await fetch("/api/moblog", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.json();
}
function moblogDrawDlg(pv, msg, done) {
  moblogCloseDlg();
  const rows = (pv.payload && pv.payload.rows) || [];
  const show = rows.slice(0, 60);
  const sheet = (() => { try { return localStorage.getItem("md_moblog_sheet") || ""; } catch { return ""; } })();
  const tr = show.map((r) => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td style="text-align:right">${esc(r[2])}</td><td style="text-align:right">${esc(r[3])}</td><td>${esc(r[4])}</td></tr>`).join("");
  const html = `<div id="moblogdlg" style="position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:9999;display:flex;align-items:center;justify-content:center">
    <div class="panel" style="background:var(--panel,#1e2230);max-width:760px;width:94vw;max-height:90vh;overflow:auto;padding:16px;border-radius:8px">
      <h3 style="margin:0 0 8px">ログ送信（古城の敵データ）</h3>
      <p class="muted" style="margin:0 0 8px">敵が使った エレメンタルマスター専用の技（コンフラグレーション・ライトニングランド・エレメンタルバスターなど）の記録です。「敵の魔法反射」を、みんなの記録から確かめるために送ります。<br>
      <b>送るのは下の表の5項目だけ</b>です（キャラ名・アカウントID は入っていません）。送り先: <code>${esc(pv.site)}</code></p>
      ${rows.length ? `<table class="tbl" style="width:100%"><thead><tr><th>敵</th><th>技</th><th>回数</th><th>合計ダメージ</th><th>場所</th></tr></thead><tbody>${tr}</tbody></table>
        <div class="muted">${rows.length > show.length ? `${show.length}行まで表示（全部で ${rows.length} 行を送ります）` : `全部で ${rows.length} 行`}</div>
        <details style="margin:6px 0"><summary>送る中身そのまま（JSON）</summary><pre style="max-height:200px;overflow:auto;white-space:pre-wrap">${esc(JSON.stringify(pv.payload, null, 1))}</pre></details>`
        : `<div class="empty">送れる記録がまだありません（敵が EM 専用の技を使った記録が出るとここに並びます）。</div>`}
      <div style="margin:10px 0;display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <label>古城のシート名 <input id="moblogsheet" value="${esc(sheet)}" maxlength="40" style="width:11em"></label>
        <label>合言葉 <input id="moblogpass" type="password" value="${esc(MOBLOG_PASS)}" maxlength="64" style="width:11em" autocomplete="off"></label>
      </div>
      <div id="moblogmsg" style="min-height:1.4em;${done ? "color:var(--ok,#6c6)" : "color:var(--bad,#e88)"}">${esc(msg || (pv.already ? "この内容はもう送りました。" : ""))}</div>
      <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:8px">
        <button class="ghost" id="moblogcancel">${done ? "閉じる" : "やめる"}</button>
        ${done ? "" : `<button id="moblogok" ${rows.length && !pv.already ? "" : "disabled"}>この内容で送る</button>`}
      </div>
    </div></div>`;
  document.body.insertAdjacentHTML("beforeend", html);
  $("#moblogcancel").onclick = moblogCloseDlg;
  const ok = $("#moblogok");
  if (ok) ok.onclick = async () => {
    const sheet2 = $("#moblogsheet").value.trim(), pass = $("#moblogpass").value;
    ok.disabled = true; $("#moblogmsg").textContent = "送っています…";
    let res;
    try { res = await moblogApi({ do: "send", digest: pv.digest, sheet: sheet2, pass }); } catch (e) { res = { ok: false, error: "この PC のツールにつながりません" }; }
    if (res.ok) {
      MOBLOG_PASS = pass;
      try { localStorage.setItem("md_moblog_sheet", sheet2); } catch {}
      moblogDrawDlg(pv, `送りました（${res.rows} 行）。ありがとうございます。`, true);
    } else if (res.changed) {
      let pv2 = null; try { pv2 = await moblogApi({ do: "preview" }); } catch {}
      MOBLOG_PASS = pass;
      moblogDrawDlg(pv2 || pv, res.error, false);
    } else {
      MOBLOG_PASS = pass;
      $("#moblogmsg").textContent = res.error || "送れませんでした";
      ok.disabled = false;
    }
  };
}
async function moblogOpen() {
  let pv;
  try { pv = await moblogApi({ do: "preview" }); } catch { pv = null; }
  if (!pv || !pv.payload) { alert("送る中身を作れませんでした（ログ送信が使えない状態です）。"); return; }
  moblogDrawDlg(pv, "", false);
}
(function moblogInit() {
  const b = $("#moblog");
  if (!b) return;
  if (typeof LOCAL !== "undefined" && LOCAL) b.hidden = false;      // この PC のツールの画面だけ(共有・読み取り専用の画面には出さない)
  b.onclick = moblogOpen;
})();
