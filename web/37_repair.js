// ---------------- 修復(歯車のメニュー): 分かれたサーバー・キャラ・記録を1つにまとめ直す ----------------
// 押すと、まず下見(GET /api/repair: まとめる予定と起動のしかた。何も書きかえない)→「まとめ直す」で実行(POST /api/repair)。
// 何度押しても同じ(まとめるものが無ければ何もしない)。
function repairName(n, worlds) {
  const i = String(n).lastIndexOf("@");
  if (i < 0) return esc(n) + '<span class="muted">（サーバー不明の古い記録）</span>';
  const ip = n.slice(i + 1);
  return esc(n.slice(0, i)) + '<span class="muted">（' + esc((worlds || {})[ip] || ip) + "）</span>";
}
function repairDiagHtml(d) {
  if (!d) return "";
  const st = d.startup || {};
  const rows = [
    ["この exe", esc(d.exe) + "（v" + esc(d.version) + "）"],
    ["記録の置き場所", esc(d.data)],
    ["Windows 起動時の自動起動", !d.frozen ? "（開発版のため調べません）" : !st.on ? "なし" : st.ok ? "この exe（正常）" : '<b class="bad">別の exe を指しています</b>：' + esc(st.target || "読めません")],
    ["別の場所で動いている exe", (d.others || []).length ? '<b class="bad">' + d.others.map(esc).join("<br>") + "</b>" : "なし"],
  ];
  const sd = d.storage || {};
  rows.push(["OneDrive", sd.onedrive ? '<b class="bad">OneDrive の中です</b>' : "外（正常）"]);
  if ((sd.cloud_only || []).length) rows.push(["クラウドのみの記録", '<b class="bad">' + sd.cloud_only.map(esc).join("、") + "</b>"]);
  if ((sd.copies || []).length) rows.push(["記録の写し（衝突コピーなど）", sd.copies.map(esc).join("<br>")]);
  if ((sd.blocked || []).length) rows.push(["この起動で書かない記録", '<b class="bad">' + sd.blocked.map(esc).join("、") + "</b>（読めなかったため。同期が終わってから起動し直してください）"]);
  return '<table class="repairtbl">' + rows.map(([k, v]) => `<tr><th>${k}</th><td>${v}</td></tr>`).join("") + "</table>";
}
function repairListHtml(j, done) {
  const m = j.merged || [], s = j.skipped || [];
  let h = "";
  if (m.length) h += "<div>" + (done ? "まとめたキャラ（" : "まとめるキャラ（") + m.length + "人）:</div><ul>" + m.map(([o, n]) => `<li>${repairName(o, j.worlds)} → ${repairName(n, j.worlds)}</li>`).join("") + "</ul>";
  if (s.length) h += "<div>" + (done ? "まとめなかった" : "まとめない") + "キャラ（別のキャラなので残します）:</div><ul>" + s.map(([p, w]) => `<li>${esc(p)} <span class="muted">${esc(w)}</span></li>`).join("") + "</ul>";
  return h;
}
async function showRepair() {
  document.querySelectorAll(".licdlg").forEach((e) => e.remove());
  const d = document.createElement("div"); d.className = "licdlg";
  d.innerHTML = `<div class="licbox" style="max-width:640px"><div class="infoh"><b>修復（分かれたキャラ・サーバーをまとめ直す）</b><a class="infox" title="閉じる">×</a></div><div class="infob" id="repairbody"><span class="spin">調べています…</span></div></div>`;
  d.onclick = (e) => { if (e.target === d || e.target.closest(".infox")) d.remove(); };
  document.body.appendChild(d);
  const body = d.querySelector("#repairbody");
  let j;
  try { j = await (await fetch("/api/repair")).json(); } catch (e) { body.innerHTML = "調べられませんでした: " + esc(e.message || e); return; }
  const frozen = !!(j.diag || {}).frozen;      // ソースから動かしているとき(開発用)は、自動起動の行き先を直さない・注意も出さない
  const st = frozen ? (j.diag || {}).startup || {} : {}, others = (j.diag || {}).others || [];
  const plan = repairListHtml(j), sd = (j.diag || {}).storage || {};
  body.innerHTML = `<p>同じワールドなのに別のサーバーに分かれた記録や、同じキャラが「名前だけ」と「名前（サーバー）」の2人に分かれた記録を、1つにまとめ直します。何度押しても大丈夫です。</p>
    ${plan || '<p class="muted">名前だけの古い記録で、まとめるものはありません（サーバーのまとめ直しは押すと確かめます）。</p>'}
    <div style="margin-top:8px"><b>起動のしかた</b></div>${repairDiagHtml(j.diag)}
    ${st.on && !st.ok ? '<p class="bad">自動起動が別の場所の exe を指しています。「まとめ直す」で、この exe に直します。</p>' : ""}
    ${(sd.copies || []).length ? '<p>OneDrive などが作った記録の写し（' + sd.copies.length + ' 個）も、いまの記録へまとめます（写しは「まとめ済みの写し」フォルダへ移します。消しません）。</p>' : ""}
    ${sd.onedrive ? '<p class="bad">記録が OneDrive の中にあります。同期とぶつかると記録が読めなかったり、写しができて記録が分かれることがあります。ツールを終了してから、フォルダごと OneDrive の外（例: C:\\Fox_MD_Tracker）へ移し、ショートカットを作り直すのがおすすめです。</p>' : ""}
    ${others.length ? '<p class="bad">別の場所の Fox_MD_Tracker も動いています。記録はそれぞれの場所に別々に貯まります。使わない方は右下のアイコンから終了し、ショートカットをこの exe に作り直してください。</p>' : ""}
    <div style="margin-top:10px;display:flex;gap:8px"><button id="repairgo">まとめ直す</button><button class="ghost" id="repairno">閉じる</button></div>`;
  d.querySelector("#repairno").onclick = () => d.remove();
  d.querySelector("#repairgo").onclick = async (ev) => {
    ev.target.disabled = true; ev.target.textContent = "まとめ直しています…";
    let r;
    try { r = await (await fetch("/api/repair", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).json(); } catch (e) { r = { ok: false, error: e.message || String(e) }; }
    if (!r || !r.ok) { body.innerHTML = '<p class="bad">まとめ直せませんでした: ' + esc((r && r.error) || "不明") + "</p>"; return; }
    const lines = [
      "サーバー: " + r.servers_before + " → " + r.servers_after + " 個",
      "別の IP に分かれていた記録の付けかえ: " + r.records + " 件",
      "名前だけの古い記録のまとめ: " + (r.merged || []).length + " 人",
      r.fixed_startup ? "Windows 起動時の自動起動を、この exe に直しました" : "",
      ...(r.copies || []).map((c) => "記録の写し " + c.file + (c.error ? ": まとめられませんでした（" + c.error + "）" : ": まとめました（キャラ " + c.chars + " 人）")),
    ].filter(Boolean);
    body.innerHTML = '<p><b>まとめ直しました。</b></p><ul>' + lines.map((x) => "<li>" + esc(x) + "</li>").join("") + "</ul>" + repairListHtml(r, true) +
      '<div style="margin-top:8px"><b>起動のしかた</b></div>' + repairDiagHtml(r.diag) +
      '<div style="margin-top:10px"><button id="repairok">閉じる</button></div>';
    d.querySelector("#repairok").onclick = () => d.remove();
    load(true);
  };
}
