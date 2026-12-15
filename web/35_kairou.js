"use strict";
// ---------- 回廊(見出しのタブ「回廊」。サブタブ: まとめ / 日課 / 週次キャラ / 参加予定): 深淵の回廊の期間中に使うページ ----------
// ・まとめ   … 期間・週のリセット(火曜12:00)・ティアマト攻城戦の次の回・深淵のMDの入れる/入れない(実機のクエスト一覧から自動)
// ・日課     … 毎日/毎週の手でつけるチェック(項目は自分で足せる。日は05:00・週は火曜12:00で外れる)と、討伐クエストの報告回数(アカウントごと)
// ・討伐・硬貨 … 討伐クエストの報告回数と亡国の硬貨(coin_core.py・/api/coin)。通信から自動で数え、手で直せる
// ・週次キャラ … 回廊で使うキャラを決めて、今週ログインしたか(クエスト一覧を受け取った時刻)を見る
// ・参加予定 … MD予定ボット(Discord の /md参加予定)の日付の募集を読むだけで出す(kairou_core.py・/api/kairou)。参加スプレッドシートへのリンクも置ける
// 期間・時刻は去年(2025)の公式情報と今年の予告から。今年の公式の詳細が出たら KR_INFO を直す(docs/深淵の回廊_調べたこと.md)。
// 設定はみな SETTINGS(2台の同期に乗る)。参加予定の合言葉だけは Python 側のファイル(この PC だけ)に置き、画面には出さない。
TABS.push(["kairou", "回廊"]);
TAB_GROUPS.kairou = [["krsum", "まとめ"], ["krday", "日課"], ["krcoin", "討伐・硬貨"], ["krweek", "週次キャラ"], ["krsign", "参加予定"]];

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
const KR_SHEET_RE = /^https:\/\/docs\.google\.com\/spreadsheets\/d\/[A-Za-z0-9_-]+(\/[A-Za-z0-9_\-\/#=?&.]*)?$/;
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
function krChars(all) {      // 回廊で使うキャラ(決めていなければ、表に出ている全員)
  const pick = new Set(SETTINGS.kairouChars || []);
  const mine = all.filter((c) => pick.has(c));
  return { list: mine.length ? mine : all, picked: mine.length > 0 };
}
const krLinks = () => KR_INFO.src.map(([l, u]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(l)}</a>`).join("　");
// 入力中は描き直さない(5秒ごとの読み直しで、打っている文字が消えないように)
const krTyping = () => { const a = document.activeElement; return !!(a && a.closest && a.closest(".krform")); };

function renderKairou(chars, now) {
  if (krTyping()) return;
  if (TAB === "krday") return krRenderDay(chars, now);
  if (TAB === "krcoin") return krRenderCoin(chars, now);
  if (TAB === "krweek") return krRenderWeek(chars, now);
  if (TAB === "krsign") return krRenderSign(now);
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
    ${krSheetLink()}</div>
    <div class="muted" style="margin-top:8px">出典: ${krLinks()}</div></div>`;
  $("#view").innerHTML = h;
  krWire();
}
function krSheetLink() {
  const u = SETTINGS.kairouSheet || "";
  return KR_SHEET_RE.test(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener">参加スプレッドシート</a>` : "";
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
  let h = `<div class="opts"><span>チェックは手でつけます。毎日の項目は05:00、毎週の項目は火曜12:00に外れます。${picked ? "" : "「週次キャラ」で回廊で使うキャラを決めると、そのキャラだけになります。"}</span></div>`;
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
const KR_SRC = { flag: "報告の時間制限が付いた", list: "ログイン時の時間制限から", exp: "クエスト完了と経験値" };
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

// ---- 週次キャラ ----
function krRenderWeek(chars, now) {
  const ws = krWeekStart(now), pick = new Set(SETTINGS.kairouChars || []);
  const rows = chars.map((c) => { const ch = (DATA.chars || {})[c] || {}; return { c, ch, seen: Number(ch.seen || 0), on: pick.has(c) }; });
  const mine = rows.filter((r) => r.on), base = mine.length ? mine : rows;
  const okN = base.filter((r) => r.seen >= ws).length;
  rows.sort((a, b) => (b.on - a.on) || ((a.seen >= ws) - (b.seen >= ws)));      // 回廊で使うキャラ → その中でまだログインしていないキャラを上に
  let h = `<div class="opts"><span>今週（${when(ws)} から）ログインしたかを、ゲームがクエスト一覧を送ってきた時刻で見ます。左の印を付けたキャラが「回廊で使うキャラ」になり、まとめ・日課もそのキャラだけになります。</span></div>`;
  h += `<div class="cards"><div class="panel card"><span class="muted">${mine.length ? "回廊で使うキャラ" : "表に出ている全員"}のうち今週ログインした人数</span><b>${okN} / ${base.length}</b><span class="muted">まだ: ${base.length - okN}人</span></div></div>`;
  h += `<div class="panel"><div class="tablewrap"><table><thead><tr><th>回廊で使う</th><th class="char evq">キャラ</th><th>Lv・職</th><th>アカウント</th><th>今週</th></tr></thead><tbody>`;
  for (const r of rows) {
    const job = [r.ch.lv ? "Lv" + r.ch.lv : "", r.ch.jobName || ""].filter(Boolean).join(" ");
    h += `<tr><td class="cell"><input type="checkbox" data-krpick="${esc(r.c)}" ${r.on ? "checked" : ""}></td><td class="char evq">${esc(cn(r.c))}</td><td class="evk">${esc(job || "ー")}</td><td class="evk">${esc(accLabel(accOfChar(r.c)))}</td>`;
    h += r.seen >= ws ? `<td class="cell okc">ログイン済<span class="when">${when(r.seen)}</span></td>` : `<td class="cell ${r.on ? "wait" : "none"}">まだ${r.seen ? `<span class="when">最後 ${when(r.seen)}</span>` : ""}</td>`;
    h += `</tr>`;
  }
  h += `</tbody></table></div></div><p class="hint">ワールド・アカウントのプルダウンで絞ったキャラだけが出ます。隠したキャラは出ません。</p>`;
  $("#view").innerHTML = h;
  $("#view").querySelectorAll("[data-krpick]").forEach((b) => b.onchange = () => {
    const s = new Set(SETTINGS.kairouChars || []);
    if (b.checked) s.add(b.dataset.krpick); else s.delete(b.dataset.krpick);
    SETTINGS.kairouChars = [...s]; saveSettings(); render();
  });
}

// ---- 参加予定(MD予定ボットの日付の募集) ----
let KR_SIGN = null, KR_SIGN_AT = 0, KR_SIGN_BUSY = false, KR_SIGN_MSG = "";
async function krSignLoad(how) {      // how: "" = 覚えている分だけ / "fetch" = 古ければ取る / "refresh" = 取り直す
  if (KR_SIGN_BUSY) return;
  KR_SIGN_BUSY = true;
  try {
    const r = how === "refresh"
      ? await fetch("/api/kairou", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ do: "refresh" }) })
      : await fetch("/api/kairou" + (how === "fetch" ? "?fetch=1" : ""));
    KR_SIGN = await r.json();
  } catch (e) { KR_SIGN_MSG = "ツールから読めませんでした: " + e; }
  KR_SIGN_BUSY = false; KR_SIGN_AT = Date.now();
  if (TAB === "krsign") render();
}
function krRenderSign(now) {
  if (!KR_SIGN || Date.now() - KR_SIGN_AT > 60000) krSignLoad("fetch");
  const S = KR_SIGN;
  let h = `<div class="opts"><span>Discord の <b>/md参加予定</b> で立てた募集（14日分）を、MD予定ボットから読むだけで出します。参加の登録は Discord のボタンでします。</span></div>`;
  if (!S) { $("#view").innerHTML = h + `<div class="panel empty">${KR_SIGN_MSG ? esc(KR_SIGN_MSG) : "読み込み中…"}</div>`; return; }
  if (S.off) { $("#view").innerHTML = h + `<div class="panel empty">このツールでは使えません（起動ログの「[回廊]」を見てください）。</div>`; return; }
  if (S.ready) {
    h += `<div class="opts"><button data-krref ${S.fetching || KR_SIGN_BUSY ? "disabled" : ""}>更新</button><span>${S.t ? `受け取り ${when(S.t)}` : "まだ受け取っていません"}</span>${S.err ? `<span class="warn">${esc(S.err)}</span>` : ""}${krSheetLink()}</div>`;
    const evs = (S.data && S.data.events) || [];
    const td = (S.data && S.data.today) || krDay(now).replace(/(\d{4})(\d\d)(\d\d)/, "$1-$2-$3");
    if (!evs.length) h += `<div class="panel empty">${S.data ? "このサーバーには、まだ日付の募集がありません。" : "受け取った募集はまだありません。"}</div>`;
    evs.forEach((ev, i) => h += krEventBox(ev, td, i === 0));
  } else {
    h += `<div class="panel" style="padding:10px 12px">まだ MD予定ボットとつないでいません。下の「つなぐ設定」に、ボットの住所・サーバーID・読むための合言葉を入れてください。</div>`;
  }
  h += krSetupBox(S);
  if (KR_SIGN_MSG) h += `<p class="hint warn">${esc(KR_SIGN_MSG)}</p>`;
  $("#view").innerHTML = h;
  const V = $("#view");
  const ref = V.querySelector("[data-krref]");
  if (ref) ref.onclick = () => { ref.disabled = true; krSignLoad("refresh"); };
  const sv = V.querySelector("[data-krsave]");
  if (sv) sv.onclick = async () => {
    const body = { url: $("#krurl").value.trim(), guild: $("#krguild").value.trim(), token: $("#krtok").value.trim() };
    const sheet = $("#krsheet").value.trim();
    if (sheet && !KR_SHEET_RE.test(sheet)) { KR_SIGN_MSG = "スプレッドシートの住所は https://docs.google.com/spreadsheets/d/… の形で入れてください。"; document.activeElement.blur(); return render(); }
    SETTINGS.kairouSheet = sheet; saveSettings();
    try {
      const r = await fetch("/api/kairou", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = await r.json();
      if (!r.ok) KR_SIGN_MSG = j.error || "保存できませんでした";
      else { KR_SIGN = j; KR_SIGN_MSG = "保存しました。"; if (j.ready) krSignLoad("refresh"); }
    } catch (e) { KR_SIGN_MSG = "保存できませんでした: " + e; }
    if (document.activeElement) document.activeElement.blur();
    render();
  };
  const cl = V.querySelector("[data-krclear]");
  if (cl) cl.onclick = async () => {
    if (!confirm("この PC に入れた合言葉を消しますか？")) return;
    const r = await fetch("/api/kairou", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clear: true }) });
    KR_SIGN = await r.json(); KR_SIGN_MSG = "合言葉を消しました。"; render();
  };
}
function krEventBox(ev, today, open) {
  const days = ev.days || [];
  const future = days.filter((d) => d.day >= today), top = Math.max(0, ...future.map((d) => d.count || 0));
  const url = /^https:\/\/discord\.com\/channels\/\d+\/\d+\/\d+$/.test(ev.url || "") ? ev.url : "";
  let h = `<details class="panel evbox" ${open ? "open" : ""}><summary><b>🌀 ${esc(ev.title || "募集")}</b><span class="evmeta">${esc(krLab(ev.start_day))} から14日分${url ? ` ・ <a href="${esc(url)}" target="_blank" rel="noopener">Discordで開く</a>` : ""}</span></summary>`;
  if (ev.note) h += `<p class="hint" style="margin:0 12px 6px">${esc(ev.note)}</p>`;
  h += `<div class="tablewrap"><table><thead><tr><th>日</th><th>時間</th><th>人数</th><th class="evq" style="text-align:left">名前（希望チーム）</th></tr></thead><tbody>`;
  for (const d of days) {
    const past = d.day < today, star = !past && top > 0 && d.count === top;
    const lab = krLab(d.day);
    const names = (d.names || []).map((p) => esc(p.name) + (p.team ? `<span class="muted">（${esc(p.team)}）</span>` : "")).join("、");
    h += `<tr style="${past ? "opacity:.45" : ""}"><td class="evk"${d.day === today ? ` style="font-weight:700;color:var(--ink)"` : ""}>${lab}${d.day === today ? " 今日" : ""}</td><td class="cell">${esc(d.time || "")}</td>`;
    h += `<td class="cell ${d.count ? (star ? "okc" : "") : "none"}">${d.count ? d.count + "人" : "ー"}${star ? " ⭐" : ""}</td><td class="l" style="text-align:left">${names || `<span class="none">ー</span>`}</td></tr>`;
  }
  return h + `</tbody></table></div></details>`;
}
function krSetupBox(S) {
  const s = S || {};
  return `<details class="panel evbox" ${s.ready ? "" : "open"}><summary><b>つなぐ設定</b><span class="evmeta">${s.ready ? "設定ずみ" : "未設定"}・合言葉はこの PC だけに保存し、画面・同期には出しません</span></summary>
    <div class="list krform">
      <div class="row"><span class="nm">MD予定ボットの住所</span><input class="lbl" id="krurl" style="width:340px" placeholder="https://md-bot.○○.workers.dev" value="${esc(s.url || "")}"></div>
      <div class="row"><span class="nm">サーバーID <span class="muted">（Discord でサーバー名を右クリック →「サーバーIDをコピー」）</span></span><input class="lbl" id="krguild" style="width:220px" inputmode="numeric" value="${esc(s.guild || "")}"></div>
      <div class="row"><span class="nm">読むための合言葉 <span class="muted">（ボットの READ_TOKEN と同じもの。${s.token ? "入っています。変えるときだけ入れてください" : "まだ入っていません"}）</span></span><input class="lbl" id="krtok" type="password" autocomplete="off" style="width:220px" placeholder="${s.token ? "（変えないなら空のまま）" : ""}"></div>
      <div class="row"><span class="nm">参加スプレッドシート <span class="muted">（任意。Google スプレッドシートの住所。リンクを置くだけ）</span></span><input class="lbl" id="krsheet" style="width:340px" placeholder="https://docs.google.com/spreadsheets/d/…" value="${esc(SETTINGS.kairouSheet || "")}"></div>
      <div class="row"><button data-krsave>保存</button>${s.token ? `<button class="ghost" data-krclear>合言葉を消す</button>` : ""}</div>
    </div></details>`;
}
