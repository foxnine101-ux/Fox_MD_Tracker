"use strict";
// ---------- 回廊(見出しのタブ「回廊」。サブタブ: まとめ / 日課 / 討伐・硬貨): 深淵の回廊の期間中に使うページ ----------
// ・まとめ   … 期間・週のリセット(火曜12:00)・ティアマト攻城戦の次の回・深淵のMDの入れる/入れない(実機のクエスト一覧から自動)
// ・日課     … 毎日/毎週の手でつけるチェック(項目は自分で足せる。日は05:00・週は火曜12:00で外れる)と、討伐クエストの報告回数(アカウントごと)
// ・討伐・硬貨 … 討伐クエストの報告回数と亡国の硬貨(coin_core.py・/api/coin)。通信から自動で数え、手で直せる
// (「週次キャラ」と「参加予定」のサブタブは 2026-12-17 に Fox の希望で削除。Python 側の kairou_core.py・/api/kairou は使われないまま残してある)
// 期間・時刻は去年(2025)の公式情報と今年の予告から。今年の公式の詳細が出たら KR_INFO を直す(docs/深淵の回廊_調べたこと.md)。
// 設定はみな SETTINGS(2台の同期に乗る)。
TABS.push(["kairou", "回廊"]);
TAB_GROUPS.kairou = [["krsum", "まとめ"], ["krday", "日課"], ["krcoin", "討伐・硬貨"]];
if (typeof TAB !== "undefined" && (TAB === "krweek" || TAB === "krsign")) { TAB = "krsum"; store.set("md_tab", TAB); }      // 削除したサブタブを最後に見ていた人は、まとめへ

const KR_INFO = {
  start: Date.parse("2026-12-15T00:00:00+09:00") / 1000,      // 予告: 12/15(火)メンテナンス後から(時刻は未発表)
  end: Date.parse("2027-01-12T00:00:00+09:00") / 1000,        // 予告: 1/12(火)のメンテナンス開始まで
  startLabel: "12/15(火)メンテナンス後", endLabel: "1/12(火)メンテナンス開始まで",
  siege: [15 * 60, 22 * 60 + 30],                              // ティアマト攻城戦の開始(分・日本時間)。2025年は毎日 15:00 と 22:30
  huntCap: 175,                                                // 討伐クエストの報告はアカウントで175回まで・火曜12:00に戻る(公式の文は「累計175回まで」「報告回数は火曜日の正午にリセット」)
  src: [["公式 特設ページ(2025)", "https://ragnarokonline.gungho.jp/special/corridor-of-the-abyss/"],
        ["公式 討伐クエスト(2025)", "https://ragnarokonline.gungho.jp/special/corridor-of-the-abyss/quest/"],
        ["公式 ティアマト攻城戦(2025)", "https://ragnarokonline.gungho.jp/special/corridor-of-the-abyss/tiamat-siege-battle/"]],
};
const KR_MD_RE = /深淵|ティアマト|シンソウ/;      // 「深淵の王墓」「深淵の古城」「深淵の試練場」「深淵の闘技場」など(クエスト名から)
const KR_DEF_ITEMS = [
  { id: "siege1", label: "ティアマト攻城戦 15:00", per: "day" },
  { id: "siege2", label: "ティアマト攻城戦 22:30", per: "day" },
  { id: "hunt", label: "討伐クエストの報告", per: "week" },
];
const KR_JST = 9 * 3600;

// 日本時間の「日付キー」(YYYYMMDD)
const krDay = (t) => new Date((t + KR_JST) * 1000).toISOString().slice(0, 10).replace(/-/g, "");
// 直近の週のリセット(火曜12:00 日本時間)の時刻(秒)
function krWeekStart(now) {
  const j = now + KR_JST, d = new Date(j * 1000);
  const dow = d.getUTCDay(), sod = j - (j % 86400);      // その日の0:00(日本時間を UTC として)
  let t = sod - ((dow - 2 + 7) % 7) * 86400 + 12 * 3600;
  if (t > j) t -= 7 * 86400;
  return t - KR_JST;
}
// 日のくぎり(05:00)・週のくぎり(火曜12:00)のキー
const krPeriod = (per, now) => (per === "week" ? "w" + krDay(krWeekStart(now)) : "d" + krDay(now - 5 * 3600));
// 次のティアマト攻城戦(開始の時刻・秒)
function krNextSiege(now) {
  const j = now + KR_JST, sod = j - (j % 86400);
  for (let k = 0; k < 3; k++) for (const m of KR_INFO.siege) { const t = sod + k * 86400 + m * 60 - KR_JST; if (t > now) return t; }
  return null;
}
const krLab = (day) => { const d = new Date(String(day) + "T00:00:00Z"); return isNaN(d) ? "" : `${d.getUTCMonth() + 1}/${d.getUTCDate()}(${WD[d.getUTCDay()]})`; };
const krHM = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const krItems = () => (Array.isArray(SETTINGS.kairouItems) && SETTINGS.kairouItems.length ? SETTINGS.kairouItems : KR_DEF_ITEMS);
function krChars(all) {      // 表に出ている全員(「週次キャラ」で絞る機能は削除した)
  return { list: all, picked: false };
}
const krLinks = () => KR_INFO.src.map(([l, u]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(l)}</a>`).join("　");
// 入力中は描き直さない(5秒ごとの読み直しで、打っている文字が消えないように)
const krTyping = () => { const a = document.activeElement; return !!(a && a.closest && a.closest(".krform")); };

function renderKairou(chars, now) {
  if (krTyping()) return;
  if (TAB === "krday") return krRenderDay(chars, now);
  if (TAB === "krcoin") return krRenderCoin(chars, now);
  return krRenderSum(chars, now);
}

// ---- まとめ ----
function krRenderSum(chars, now) {
  const I = KR_INFO;
  const phase = now < I.start ? "pre" : now < I.end ? "on" : "post";
  const ws = krWeekStart(now), nextWeek = ws + 7 * 86400, siege = krNextSiege(now);
  let h = `<div class="opts"><span>深淵の回廊の期間中に使うまとめです。期間と時刻は今年の予告と去年(2025年)の公式の情報なので、今年の公式の詳細が出たら確かめてください。</span></div><div class="cards">`;
  h += `<div class="panel card"><span class="muted">期間（予告）</span><b>${phase === "pre" ? `開始まで ${remain(I.start - now)}` : phase === "on" ? `終了まで ${remain(I.end - now)}` : "終了しました"}</b><span class="muted">${esc(I.startLabel)} 〜 ${esc(I.endLabel)}</span></div>`;
  h += `<div class="panel card"><span class="muted">週のリセット（火曜12:00）</span><b>あと ${remain(nextWeek - now)}</b><span class="muted">次は ${when(nextWeek)}</span></div>`;
  h += `<div class="panel card"><span class="muted">ティアマト攻城戦（2025年は毎日 ${I.siege.map(krHM).join("・")}）</span><b>${siege ? `${remain(siege - now)}後` : "ー"}</b><span class="muted">${siege ? `次は ${when(siege)}${phase === "on" ? "" : "（期間外）"}` : ""}</span></div></div>`;
  // 深淵のMD(実機のクエスト一覧から)
  const groups = buildGroups().filter((G) => G.role === "md" && KR_MD_RE.test(G.name));
  const { list, picked } = krChars(chars);
  h += `<details class="panel evbox" open><summary><b>深淵のMD</b><span class="evmeta">${picked ? "回廊で使うキャラ" : "表に出ている全員"}・実機のクエスト一覧から自動（最後に入った日時。緑 = いま入れる / ー = 記録なし）</span></summary>`;
  if (!groups.length) {
    h += `<p class="hint" style="margin:6px 12px">まだ深淵のMDの記録がありません。Fox_MD_Tracker を起動したまま深淵のMDに入ると、ここに出ます。</p>`;
  } else {
    h += `<div class="tablewrap"><table><thead><tr><th class="char evq">キャラ</th>${groups.map((G) => `<th>${iconImg(G.name, true)}${esc(G.label)}<span class="kind">${G.kind === "weekly" ? "週" : "日"}</span></th>`).join("")}</tr></thead><tbody>`;
    for (const c of list) {
      h += `<tr><td class="char evq">${esc(cn(c))}</td>` + groups.map((G) => {
        const e = endOf(c, G), t = krLastIn(c, G);
        const cls = e !== null && e > now ? "wait" : "okc";     // 色だけで「まだ入れない / 入れる」を分ける(残り時間は出さない)
        if (!t) return e === null ? `<td class="cell none">ー</td>` : `<td class="cell ${cls}">入場日時は不明</td>`;
        return `<td class="cell ${cls}">${when(t)}</td>`;
      }).join("") + `</tr>`;
    }
    h += `</tbody></table></div>`;
  }
  h += `</details>`;
  h += `<div class="panel" style="padding:10px 12px"><b>ほかのページ</b><div style="margin-top:6px;display:flex;gap:10px;flex-wrap:wrap;align-items:center">
    <button class="ghost" data-krgo="livepos">現在位置（試験）を開く</button>
    <a href="https://abyss-castle.foxnine101.workers.dev/" target="_blank" rel="noopener">深淵の古城（ルート分担の共有シート）</a>
    </div>
    <div class="muted" style="margin-top:8px">出典: ${krLinks()}</div></div>`;
  $("#view").innerHTML = h;
  krWire();
}
function krWire() {
  $("#view").querySelectorAll("[data-krgo]").forEach((b) => b.onclick = () => { TAB = b.dataset.krgo; store.set("md_tab", TAB); render(); });
}

// ---- 日課 ----
function krPrune(now) {      // 前の日・前の週のチェックは捨てる(同期で持ち回る量を増やさない)
  const cur = new Set([krPeriod("day", now), krPeriod("week", now)]);
  const o = SETTINGS.kairouChk || {};
  for (const k of Object.keys(o)) if (!cur.has(k.split("|")[0])) delete o[k];
  SETTINGS.kairouChk = o;
}
function krRenderDay(chars, now) {
  const items = krItems(), chk = SETTINGS.kairouChk || {};
  const { list, picked } = krChars(chars);
  let h = `<div class="opts"><span>チェックは手でつけます。毎日の項目は05:00、毎週の項目は火曜12:00に外れます。</span></div>`;
  h += `<div class="panel"><div class="tablewrap"><table><thead><tr><th class="char evq">キャラ</th>${items.map((it) => `<th>${esc(it.label)}<span class="kind">${it.per === "week" ? "週" : "日"}</span></th>`).join("")}</tr></thead><tbody>`;
  for (const c of list) {
    h += `<tr><td class="char evq">${esc(cn(c))}</td>` + items.map((it) => {
      const k = `${krPeriod(it.per, now)}|${it.id}|${c}`, on = !!chk[k];
      return `<td class="cell ${on ? "okc" : ""}"><label style="cursor:pointer;display:block"><input type="checkbox" data-krchk="${esc(k)}" ${on ? "checked" : ""}> ${on ? "済" : ""}</label></td>`;
    }).join("") + `</tr>`;
  }
  const done = (it) => list.filter((c) => chk[`${krPeriod(it.per, now)}|${it.id}|${c}`]).length;
  h += `</tbody><tfoot><tr><td>済んだ人数</td>${items.map((it) => `<td>${done(it)} / ${list.length}</td>`).join("")}</tr></tfoot></table></div></div>`;
  // 項目を足す・消す
  h += `<details class="panel evbox"><summary><b>項目を足す・消す</b><span class="evmeta">ここで変えた項目は、ほかの PC にも同期されます</span></summary><div class="list">`;
  h += items.map((it, i) => `<div class="row"><span class="nm">${esc(it.label)} <span class="muted">（${it.per === "week" ? "毎週" : "毎日"}）</span></span><button class="ghost" data-krdel="${i}">消す</button></div>`).join("");
  h += `<div class="row krform"><input class="lbl" id="krnew" maxlength="30" placeholder="項目の名前" style="width:220px"><select id="krper"><option value="day">毎日</option><option value="week">毎週</option></select><button data-kradd>足す</button><button class="ghost" data-krreset>はじめの項目に戻す</button></div></div></details>`;
  h += `<p class="hint">討伐クエストの報告回数と亡国の硬貨は、上の「討伐・硬貨」にあります。</p><div class="muted">出典: ${krLinks()}</div>`;
  $("#view").innerHTML = h;
  const V = $("#view");
  V.querySelectorAll("[data-krchk]").forEach((b) => b.onchange = () => { krPrune(now); SETTINGS.kairouChk = SETTINGS.kairouChk || {}; if (b.checked) SETTINGS.kairouChk[b.dataset.krchk] = 1; else delete SETTINGS.kairouChk[b.dataset.krchk]; saveSettings(); render(); });
  V.querySelectorAll("[data-krdel]").forEach((b) => b.onclick = () => { const arr = krItems().slice(); arr.splice(Number(b.dataset.krdel), 1); SETTINGS.kairouItems = arr.length ? arr : []; saveSettings(); render(); });
  const add = V.querySelector("[data-kradd]");
  if (add) add.onclick = () => {
    const lb = ($("#krnew").value || "").trim().slice(0, 30);
    if (!lb) return;
    const arr = krItems().slice();
    arr.push({ id: "u" + Date.now().toString(36), label: lb, per: $("#krper").value === "week" ? "week" : "day" });
    SETTINGS.kairouItems = arr; $("#krnew").value = ""; $("#krnew").blur(); saveSettings(); render();
  };
  const rs = V.querySelector("[data-krreset]");
  if (rs) rs.onclick = () => { if (!confirm("項目を、はじめの3つに戻しますか？（足した項目は消えます）")) return; delete SETTINGS.kairouItems; saveSettings(); render(); };
}

// ---- 討伐・硬貨 ----
// エリアごとの硬貨は公式の表で分かる分だけ(https://ragnarokonline.gungho.jp/special/corridor-of-the-abyss/quest/)。分からない所は空欄。
// 表層庭園・表層回廊はクライアントのクエスト表にはあるが、公式の表には無い。
const KR_AREAS = [["農場", 100], ["庭園", 1000], ["回廊", null], ["祭祀場", null], ["旧市街地", null], ["森林", null], ["渓谷", null], ["草原", null], ["洞窟", null], ["表層庭園", null], ["表層回廊", null]];
const KR_KIND = { gain: "入手", use: "使用", in: "倉庫・カートから出した", out: "倉庫・カートへ入れた" };
const KR_SRC = { flag: "報告の時間制限が付いた", list: "ログイン時の時間制限から", exp: "クエスト完了と経験値", readd: "依頼が消えてすぐ受け直された" };
let KR_COIN = null, KR_COIN_AT = 0, KR_COIN_BUSY = false;
async function krCoinLoad() {
  if (KR_COIN_BUSY) return;
  KR_COIN_BUSY = true;
  try { KR_COIN = await (await fetch("/api/coin")).json(); } catch (e) { KR_COIN = { err: String(e) }; }
  KR_COIN_BUSY = false; KR_COIN_AT = Date.now();
  if (TAB === "krcoin") render();
}
// アカウントごとの数: 今週(火曜12:00から)の自動の報告 + 手の直し。total は期間を通しての自動の報告
function krHuntCount(events, acc, now) {
  const ws = krWeekStart(now), key = "w" + krDay(ws) + "|" + acc;
  const mine = events.filter((e) => e.k === "report" && String(e.acc) === acc);
  const auto = mine.filter((e) => e.t >= ws).length;
  const adj = Number((SETTINGS.kairouHuntAdj || {})[key] || 0);
  // 前の版で手で数えた回数(SETTINGS.kairouHunt)は、期間の最初の週にだけ足す
  const carry = key.startsWith("w20261215|") ? Number((SETTINGS.kairouHunt || {})[acc] || 0) : 0;
  const n = Math.max(0, auto + carry + adj);
  return { key, auto, carry, adj, n, left: Math.max(0, KR_INFO.huntCap - n), total: mine.length };
}
function krRenderCoin(chars, now) {
  if (!KR_COIN || Date.now() - KR_COIN_AT > 5000) krCoinLoad();
  const D = KR_COIN;
  let h = `<div class="opts"><span>管理官の討伐クエストの報告回数を、クエストの状態の通信から数えます(硬貨の増減は使いません。シキナの依頼は数えません)。<b>まだ実機で確かめていない</b>ので、ゲーム内の回数と違うときは ±1 で直してください。硬貨の欄は参考です。</span></div>`;
  if (!D) { $("#view").innerHTML = h + `<div class="panel empty">読み込み中…</div>`; return; }
  if (D.off || D.err) { $("#view").innerHTML = h + `<div class="panel empty">読めませんでした。${esc(D.err || "起動ログの「[回廊]」を見てください。")}</div>`; return; }
  const ev = D.events || [], hold = D.hold || {};
  const accs = [...new Set(chars.map((c) => String(accOfChar(c) || "?")).concat(Object.keys(hold), ev.map((e) => String(e.acc))))].filter((a, i, all) => a !== "?" || all.length === 1 || ev.some((e) => String(e.acc) === "?"));
  const nextWeek = krWeekStart(now) + 7 * 86400;
  h += `<div class="cards"><div class="panel card"><span class="muted">次のリセット（火曜12:00）</span><b>あと ${remain(nextWeek - now)}</b><span class="muted">${when(nextWeek)}</span></div></div>`;
  h += `<div class="panel"><div class="tablewrap"><table><thead><tr><th class="char evq">アカウント</th><th>今週の報告</th><th>残り</th><th>手で直す</th><th>期間の合計（自動）</th><th>亡国の硬貨（参考）</th><th>手に入れた（参考）</th><th>使った（参考）</th></tr></thead><tbody>`;
  for (const a of accs) {
    const c = krHuntCount(ev, a, now), H = hold[a];
    const sum = (ks) => ev.filter((e) => String(e.acc) === a && ks.includes(e.k)).reduce((s, e) => s + e.n, 0);
    const where = H ? Object.entries(H.chars).filter(([, v]) => v.n).map(([nm, v]) => `${cn(nm)} ${v.n.toLocaleString()}`).concat(H.store ? [`倉庫 ${H.store.toLocaleString()}`] : []).join("・") : "";
    h += `<tr><td class="char evq">${esc(a === "?" ? "（不明）" : accLabel(a))}</td><td class="cell ${c.n >= KR_INFO.huntCap ? "okc" : ""}"><b>${c.n} / ${KR_INFO.huntCap}</b>${c.adj || c.carry ? `<span class="when">自動 ${c.auto}${c.carry ? `・前の手入力 ${c.carry}` : ""}${c.adj ? `・手 ${c.adj > 0 ? "+" : ""}${c.adj}` : ""}</span>` : ""}</td><td class="cell">${c.left}</td>`;
    h += `<td class="cell"><button class="ghost" data-krh="${esc(c.key)}" data-d="-1">−1</button> <button class="ghost" data-krh="${esc(c.key)}" data-d="1">＋1</button> <button class="ghost" data-krh="${esc(c.key)}" data-d="5">＋5</button></td><td class="cell">${c.total}</td>`;
    h += `<td class="cell">${H ? `<b>${H.total.toLocaleString()}</b>${where ? `<span class="when">${esc(where)}</span>` : ""}` : `<span class="none">ー</span>`}</td><td class="cell">${sum(["gain"]).toLocaleString()}</td><td class="cell">${sum(["use"]).toLocaleString()}</td></tr>`;
  }
  h += `</tbody></table></div></div><p class="hint">所持数は、持ち物の一覧（ログインで届く）と開いた倉庫の分です。カートと、一覧を受け取っていないキャラの分は入りません。</p>`;
  // 受注中(まだ報告していない依頼)
  const act = Object.entries(D.active || {}).flatMap(([nm, v]) => Object.values(v).map((x) => Object.assign({ nm }, x))).sort((x, y) => x.nm.localeCompare(y.nm) || x.since - y.since);
  h += `<details class="panel evbox" open><summary><b>受注中の依頼（未報告）</b><span class="evmeta">クエストの通信で見た管理官の依頼。週をまたいで持ち越した分も出ます</span></summary>`;
  h += act.length ? `<div class="tablewrap"><table><thead><tr><th class="char evq">キャラ</th><th>エリア</th><th>見た日時</th><th>討伐数（最後に見た値）</th></tr></thead><tbody>${act.map((x) => `<tr><td class="char evq">${esc(cn(x.nm))}</td><td class="evk">${esc(x.area)}</td><td class="evk">${when(x.since)}<span class="when">${x.how === "add" ? "受けた" : "一覧にあった"}</span></td><td class="evk">${x.prog ? Object.values(x.prog).map(([g, n]) => `${g}/${n}`).join("・") : "ー"}</td></tr>`).join("")}</tbody></table></div>` : `<p class="hint" style="margin:6px 12px">受注中の依頼は見ていません(マップを移動すると一覧が届きます)。</p>`;
  h += `</details>`;
  // エリア別
  const rep = ev.filter((e) => e.k === "report");
  h += `<details class="panel evbox" open><summary><b>エリア別の報告</b><span class="evmeta">硬貨の枚数は公式の表で分かる分だけ(参考)</span></summary><div class="tablewrap"><table><thead><tr><th class="char evq">エリア</th><th>1回の硬貨（公式）</th><th>報告した回数</th></tr></thead><tbody>`;
  h += KR_AREAS.map(([nm, n]) => `<tr><td class="char evq">${nm}</td><td class="cell">${n ? n.toLocaleString() : ""}</td><td class="cell">${rep.filter((e) => e.area === nm).length || ""}</td></tr>`).join("");
  const unknown = rep.filter((e) => !KR_AREAS.some((x) => x[0] === e.area)).length;
  h += `</tbody></table></div>${unknown ? `<p class="hint" style="margin:6px 12px">エリアの分からない報告: ${unknown}回</p>` : ""}</details>`;
  // 報告の記録
  const reps = rep.slice().sort((x, y) => y.t - x.t).slice(0, 50);
  h += `<details class="panel evbox" open><summary><b>報告の記録</b><span class="evmeta">新しい順に50件</span></summary>`;
  h += reps.length ? `<div class="tablewrap"><table><thead><tr><th>日時</th><th class="char evq">キャラ</th><th>エリア</th><th>見分けた方法</th></tr></thead><tbody>${reps.map((e) => `<tr><td class="evk">${when(e.t)}</td><td class="char evq">${esc(e.char ? cn(e.char) : "（不明）")}</td><td class="evk">${esc(e.area || "不明")}</td><td class="evk">${esc(KR_SRC[e.src] || "")}</td></tr>`).join("")}</tbody></table></div>` : `<p class="hint" style="margin:6px 12px">まだ報告は見ていません。</p>`;
  h += `</details>`;
  // シキナの依頼(報告回数には数えない)
  const shk = ev.filter((e) => e.k === "shikina").slice(-20).reverse();
  if (shk.length) h += `<details class="panel evbox" open><summary><b>シキナの依頼（175回には数えません）</b><span class="evmeta">クエスト一覧から消えた記録(報告か破棄かは区別していません)</span></summary><div class="tablewrap"><table><thead><tr><th>日時</th><th class="char evq">キャラ</th><th>エリア</th></tr></thead><tbody>${shk.map((e) => `<tr><td class="evk">${when(e.t)}</td><td class="char evq">${esc(e.char ? cn(e.char) : "（不明）")}</td><td class="evk">${esc((e.areas || []).join("・"))}</td></tr>`).join("")}</tbody></table></div></details>`;
  // 硬貨の動き(参考)
  const rows = ev.filter((e) => KR_KIND[e.k]).slice(-100).reverse();
  h += `<details class="panel evbox"><summary><b>硬貨の動き（参考）</b><span class="evmeta">新しい順に100件</span></summary>`;
  h += rows.length ? `<div class="tablewrap"><table><thead><tr><th>日時</th><th class="char evq">キャラ</th><th>内容</th><th>枚数</th></tr></thead><tbody>${rows.map((e) => `<tr><td class="evk">${when(e.t)}</td><td class="char evq">${esc(e.char ? cn(e.char) : "（不明）")}</td><td class="evk">${esc(KR_KIND[e.k] || e.k)}</td><td class="cell">${["use", "out"].includes(e.k) ? "−" : "+"}${Number(e.n).toLocaleString()}</td></tr>`).join("")}</tbody></table></div>` : `<p class="hint" style="margin:6px 12px">まだ硬貨の増減は見ていません。</p>`;
  h += `</details>`;
  const pts = (D.points || []).slice(-40).reverse();
  if (pts.length) h += `<details class="panel evbox"><summary><b>所持数の推移</b><span class="evmeta">数が変わったときの記録</span></summary><div class="tablewrap"><table><thead><tr><th>日時</th><th class="char evq">アカウント</th><th>所持数</th></tr></thead><tbody>${pts.map((p) => `<tr><td class="evk">${when(p.t)}</td><td class="char evq">${esc(accLabel(p.acc))}</td><td class="cell">${Number(p.n).toLocaleString()}</td></tr>`).join("")}</tbody></table></div></details>`;
  h += `<p class="hint">期間中(1/12まで)は、数え方を確かめる記録「回廊の記録.txt」をこの PC にだけ書きます(クエストの通信・回廊のマップの NPC の会話など。チャットは残さず、どこにも送りません)。</p>`;
  h += `<div class="muted">出典: ${krLinks()}</div>`;
  $("#view").innerHTML = h;
  $("#view").querySelectorAll("[data-krh]").forEach((b) => b.onclick = () => {
    const o = SETTINGS.kairouHuntAdj = SETTINGS.kairouHuntAdj || {}, k = b.dataset.krh, acc = k.slice(k.indexOf("|") + 1);
    const c = krHuntCount(ev, acc, now);
    const base = c.auto + c.carry;
    o[k] = Math.max(-base, Math.min(KR_INFO.huntCap - base, c.adj + Number(b.dataset.d)));
    saveSettings(); render();
  });
}
