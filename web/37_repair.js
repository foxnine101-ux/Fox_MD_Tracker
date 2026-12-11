// ---------------- 修復(歯車のメニュー): トラッカーの全機能のデータを点検して直す ----------------
// 押すと、まず下見(GET /api/repair: 機能ごとの点検結果と、まとめる予定・起動のしかた。何も書きかえない)→「点検して直す」で実行(POST /api/repair)。
// 結果は機能ごとに「問題なし／直した／直せない（理由）」。何度押しても同じ(直すものが無ければ何もしない)。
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
const REPAIR_ST = { ok: ["問題なし", "#3a9a5b"], fixed: ["直した", "#2f7fd1"], todo: ["直します", "#c8a000"], failed: ["直せない", "#e05252"] };
function repairFeaturesHtml(feats, done) {
  if (!feats || !feats.length) return "";
  const rows = feats.map((f) => {
    const [txt, col] = REPAIR_ST[f.status] || ["?", "inherit"];
    const label = f.status === "todo" && done ? "直せない" : txt;
    const detail = (f.items || []).filter((i) => f.status === "ok" ? false : i.status !== "ok").map((i) => {
      const [t2, c2] = REPAIR_ST[i.status] || ["?", "inherit"];
      return `<div style="margin-left:2px"><span style="color:${c2}">●</span> ${esc(i.name)}: ${esc(i.text)}</div>`;
    }).join("");
    const okNote = f.status === "ok" ? '<span class="muted">' + esc((f.items || []).map((i) => i.text).filter((t, k, a) => a.indexOf(t) === k && t !== "問題なし").slice(0, 1).join("")) + "</span>" : "";
    return `<tr><th style="white-space:normal">${esc(f.label)}</th><td><b style="color:${col}">${label}</b> ${okNote}${detail}</td></tr>`;
  }).join("");
  return '<table class="repairtbl" style="width:100%">' + rows + "</table>";
}
function repairSummary(sm, done) {
  if (!sm) return "";
  const p = [`問題なし ${sm.ok || 0}`];
  if (done) p.push(`直した ${sm.fixed || 0}`); else p.push(`直す予定 ${sm.todo || 0}`);
  p.push(`<span style="color:${(sm.failed || 0) ? "#e05252" : "inherit"}">直せない ${sm.failed || 0}</span>`);
  return "<p><b>" + p.join("　") + "</b></p>";
}
async function showRepair() {
  document.querySelectorAll(".licdlg").forEach((e) => e.remove());
  const d = document.createElement("div"); d.className = "licdlg";
  d.innerHTML = `<div class="licbox" style="max-width:640px"><div class="infoh"><b>修復（全機能のデータを点検して直す）</b><a class="infox" title="閉じる">×</a></div><div class="infob" id="repairbody"><span class="spin">調べています…</span></div></div>`;
  d.onclick = (e) => { if (e.target === d || e.target.closest(".infox")) d.remove(); };
  document.body.appendChild(d);
  const body = d.querySelector("#repairbody");
  let j;
  try { j = await (await fetch("/api/repair")).json(); } catch (e) { body.innerHTML = "調べられませんでした: " + esc(e.message || e); return; }
  const frozen = !!(j.diag || {}).frozen;      // ソースから動かしているとき(開発用)は、自動起動の行き先を直さない・注意も出さない
  const st = frozen ? (j.diag || {}).startup || {} : {}, others = (j.diag || {}).others || [];
  const plan = repairListHtml(j), sd = (j.diag || {}).storage || {};
  body.innerHTML = `<p>記録・家計簿・相場・設定・MD のマップ DB・道のり記録など、トラッカーが保存しているものを全部点検します。読めない・壊れているものは、一番新しい読めるバックアップから戻します（壊れた元は「読めなかった記録」へよけます。消しません）。分かれたキャラ・サーバーのまとめ直しもします。何度押しても大丈夫です。</p>
    ${repairSummary(j.summary, false)}${repairFeaturesHtml(j.features, false)}
    ${j.features_error ? '<p class="bad">点検の下見に失敗しました: ' + esc(j.features_error) + "</p>" : ""}
    ${plan}
    <div style="margin-top:8px"><b>起動のしかた</b></div>${repairDiagHtml(j.diag)}
    ${st.on && !st.ok ? '<p class="bad">自動起動が別の場所の exe を指しています。「まとめ直す」で、この exe に直します。</p>' : ""}
    ${(sd.copies || []).length ? '<p>OneDrive などが作った記録の写し（' + sd.copies.length + ' 個）も、いまの記録へまとめます（写しは「まとめ済みの写し」フォルダへ移します。消しません）。</p>' : ""}
    ${sd.onedrive ? '<p class="bad">記録が OneDrive の中にあります。同期とぶつかると記録が読めなかったり、写しができて記録が分かれることがあります。ツールを終了してから、フォルダごと OneDrive の外（例: C:\\Fox_MD_Tracker）へ移し、ショートカットを作り直すのがおすすめです。</p>' : ""}
    ${others.length ? '<p class="bad">別の場所の Fox_MD_Tracker も動いています。記録はそれぞれの場所に別々に貯まります。使わない方は右下のアイコンから終了し、ショートカットをこの exe に作り直してください。</p>' : ""}
    <div style="margin-top:10px;display:flex;gap:8px"><button id="repairgo">点検して直す</button><button class="ghost" id="repairno">閉じる</button></div>`;
  d.querySelector("#repairno").onclick = () => d.remove();
  d.querySelector("#repairgo").onclick = async (ev) => {
    ev.target.disabled = true; ev.target.textContent = "点検して直しています…（数十秒かかることがあります）";
    let r;
    try { r = await (await fetch("/api/repair", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).json(); } catch (e) { r = { ok: false, error: e.message || String(e) }; }
    if (!r || !r.ok) { body.innerHTML = '<p class="bad">直せませんでした: ' + esc((r && r.error) || "不明") + "</p>"; return; }
    const lines = [
      "サーバー: " + r.servers_before + " → " + r.servers_after + " 個",
      "別の IP に分かれていた記録の付けかえ: " + r.records + " 件",
      "名前だけの古い記録のまとめ: " + (r.merged || []).length + " 人",
      r.fixed_startup ? "Windows 起動時の自動起動を、この exe に直しました" : "",
      ...(r.copies || []).map((c) => "記録の写し " + c.file + (c.error ? ": まとめられませんでした（" + c.error + "）" : ": まとめました（キャラ " + c.chars + " 人）")),
    ].filter(Boolean);
    body.innerHTML = '<p><b>点検が終わりました。</b></p>' + repairSummary(r.summary, true) + repairFeaturesHtml(r.features, true) +
      '<details style="margin-top:6px"><summary>くわしい内容</summary><ul>' + lines.map((x) => "<li>" + esc(x) + "</li>").join("") + "</ul></details>" + repairListHtml(r, true) +
      '<div style="margin-top:8px"><b>起動のしかた</b></div>' + repairDiagHtml(r.diag) +
      '<div style="margin-top:10px"><button id="repairok">閉じる</button></div>';
    d.querySelector("#repairok").onclick = () => d.remove();
    load(true);
  };
}
