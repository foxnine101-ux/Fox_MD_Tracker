// 「道のり(試験)」: バトルのサブタブ。MD の中のマップ移動・座標・被ダメを1行ずつ残す記録(loc_core.py)と、
// 画面のミニマップ下の座標の読み取り(screen_loc.py・深淵の古城の現在地ツールを移したもの)の試験。
// 設定は SETTINGS.locRec("md" = MD の中だけ・初期 / "all" = どこでも / "off")と SETTINGS.locScreen(画面の座標を読む。初期はオフ)。
// 中身は /api/loc を、このタブを開いている間だけ2秒おきに読む。
let LOC_DATA = null, LOC_POLL = 0, LOC_SHARE_MSG = "";
const LOC_EV = { enter: "MDに入った", map: "マップ移動", walk: "歩き", stop: "止まった", hit: "被ダメ", ail: "状態異常", mob: "モンスター", npc: "ワープ・ギミックNPC", item: "アイテム", env: "画面の環境", scr: "画面の読み", sjump: "画面で移動を判定" };
const LOC_STATE = { off: "オフ", run: "読み取り中", nowin: "ゲームの窓が見つかりません", nobtn: "座標が見つかりません（ミニマップを開いてください）", error: "エラー" };
function locPct(a, b) { return b ? Math.round(a * 1000 / b) / 10 + "%" : "-"; }
function locSize(n) { return n >= 1048576 ? (n / 1048576).toFixed(1) + "MB" : Math.ceil(n / 1024) + "KB"; }
async function locFetch() {
  try { LOC_DATA = await fetch("/api/loc", { cache: "no-store" }).then((r) => r.json()); } catch (e) { LOC_DATA = { err: e.message, live: [], today: {} }; }
}
function locHtml(d) {
  const mode = SETTINGS.locRec || "md", scr = d.screen;
  const today = Object.entries(d.today || {}).map(([k, n]) => `${esc(LOC_EV[k] || k)} ${fmtN(n)}`).join("・") || "まだありません";
  const live = (d.live || []).map((p) => `<div class="panel" style="padding:8px 12px;margin-top:8px">
      <b>${esc(cn(p.c) || "キャラ不明")}</b> <span class="muted">${esc(p.md || "")}</span>
      <div>マップ <b>${esc(p.map || "-")}</b>　座標 <b style="font-variant-numeric:tabular-nums">${p.x} ${p.y}</b> <span class="muted">${p.still ? "止まっている" : "歩いている"}${p.target ? "・記録中" : "・記録の対象外"}</span></div>
      ${p.dmg.length ? `<div class="tablewrap"><table><thead><tr><th>種類・属性</th><th>回数</th><th>合計</th><th>最大</th></tr></thead><tbody>${p.dmg.map(([k, n, s, mx]) => `<tr><td>${esc(k.replace("|", "・"))}</td><td class="n">${fmtN(n)}</td><td class="n">${fmtN(s)}</td><td class="n">${fmtN(mx)}</td></tr>`).join("")}</tbody></table></div>
        <div class="muted" style="font-size:12px">このマップ（階）で、ツールを起動してから受けたダメージ。どの耐性が効くかの目安（将来の「その階に合わせた装備の提案」の下準備）。</div>` : ""}
    </div>`).join("");
  const sc = !scr ? `<div class="muted">この画面の読み取りは使えません（ゲームを再生して試すときなど）。</div>`
    : `<div>状態: <b>${esc(LOC_STATE[scr.state] || scr.state)}</b>${scr.msg ? ` <span class="muted">${esc(scr.msg)}</span>` : ""}</div>
      <div>読んだ座標 <b style="font-variant-numeric:tabular-nums">${scr.read ? scr.read.join(" ") : "-"}</b>${scr.q ? `（見本とのずれ ${scr.q}）` : ""}　通信の座標 <b>${scr.truth ? scr.truth.join(" ") : "-"}</b></div>
      <div class="muted">読んだ回数 ${fmtN(scr.n)}・合っていた ${fmtN(scr.ok)}（${locPct(scr.ok, scr.ok + scr.ng)}）・止まっているのに違った ${fmtN(scr.ng)}・歩いている途中でずれた ${fmtN(scr.moving)}・読めなかった ${fmtN(scr.unread)}・比べる相手なし ${fmtN(scr.nojudge)}・画面で移動を判定 ${fmtN(scr.jumps)}・見本を残した ${fmtN(scr.saved)}</div>`;
  return `<div class="opts"><span>深淵の古城の現在地ツール（画面の座標を読む）を、幻影の迷宮・ファロスなどで試すための記録です。記録はこの PC の「道のり記録」フォルダにだけ残り、どこにも送りません。</span></div>
    <div class="panel" style="padding:10px 14px;max-width:820px">
      <b>道のり記録</b>（マップ移動・座標・被ダメ・状態異常・見かけたモンスター）
      <div style="margin:6px 0">${[["md", "MD の中だけ"], ["all", "どこでも"], ["off", "記録しない"]].map(([k, l]) => `<label style="margin-right:14px"><input type="radio" name="locrec" value="${k}" ${mode === k ? "checked" : ""}> ${l}</label>`).join("")}</div>
      <div class="muted">今日の記録: ${today}　/ ファイル ${fmtN(d.files || 0)}個・${locSize(d.size || 0)}${d.err ? `　<span style="color:#e66">書けません: ${esc(d.err)}</span>` : ""}</div>
      <div class="muted" style="font-size:12px">${esc(d.folder || "")}</div>
      <div class="muted" style="margin-top:6px">MD の中（マップ名に @ がある所）では、ワープ・ギミックNPC・アイテムの拾う/使う・窓の大きさと拡大率・ボタン照合のスコアも残ります（深淵の古城の答え合わせ用）。</div>
      <div style="margin-top:8px"><button class="ghost" id="locShare">キャラ名を抜いた共有用の写しを作る</button> <label class="muted"><input type="checkbox" id="locShareImg"> 画面の見本（170×60の切り抜き）も入れる</label> <span id="locShareMsg" class="muted">${esc(LOC_SHARE_MSG)}</span></div>
    </div>
    <div class="panel" style="padding:10px 14px;margin-top:10px;max-width:820px">
      <label><input type="checkbox" id="locScr" ${SETTINGS.locScreen ? "checked" : ""}> <b>画面の座標も読む（試験）</b></label>
      <span class="muted">ミニマップを開いておいてください。画面を取って読むだけで、ゲームには触りません。読み違い・読めなかった画面は、正しい座標つきで「道のり記録/画面の見本」に残します。</span>
      <div style="margin-top:6px">${sc}</div>
    </div>
    <div style="max-width:820px"><b style="display:block;margin-top:12px">いまの位置</b>${live || `<div class="muted">まだ位置が分かりません（ゲームの通信が届くと出ます）。</div>`}</div>`;
}
function renderLoc() {
  const v = $("#view");
  if (!LOC_DATA) { v.innerHTML = `<div class="muted">読み込み中…</div>`; locFetch().then(() => { if (TAB === "loc") renderLoc(); }); }
  else {
    v.innerHTML = locHtml(LOC_DATA);
    v.querySelectorAll("input[name=locrec]").forEach((r) => r.onchange = () => { SETTINGS.locRec = r.value; saveSettings(); });
    const c = document.getElementById("locScr"); if (c) c.onchange = () => { SETTINGS.locScreen = c.checked; saveSettings(); };
    const sb = document.getElementById("locShare");
    if (sb) sb.onclick = async () => {
      const msg = document.getElementById("locShareMsg"); LOC_SHARE_MSG = msg.textContent = "作っています…";
      try {
        const r = await fetch("/api/loc-share", { method: "POST", body: JSON.stringify({ images: document.getElementById("locShareImg").checked }) }).then((x) => x.json());
        LOC_SHARE_MSG = msg.textContent = r.err ? "作れませんでした: " + r.err : `できました（${fmtN(r.rows)}行・キャラ${r.chars}人を p1.. に置きかえ）→ ${r.dst}`;
      } catch (e) { LOC_SHARE_MSG = msg.textContent = "作れませんでした: " + e.message; }
    };
  }
  if (!LOC_POLL) LOC_POLL = setInterval(async () => {
    if (TAB !== "loc") { clearInterval(LOC_POLL); LOC_POLL = 0; LOC_DATA = null; return; }      // 別のタブへ移った
    await locFetch();
    if (TAB === "loc" && !document.activeElement?.closest?.("#view input")) renderLoc();
  }, 2000);
}
