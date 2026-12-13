"use strict";
// ===== 耐性タブの「いま」(リアルタイム)と「実測」(被ダメの記録を属性×種類に区分) + マップ自動読み込みの入り切り =====
// 03_resist.js の renderResist から呼ばれる(関数は呼ばれたときに探すので、読み込み順は 23_boot より前ならよい)。
// 「実測」= ゲーム内で実際に受けたダメージの記録(被ダメ記録)から出した値だけ。公式サイトのマップ情報は「公式」と分けて出す。
// 外には何も送らない(この PC の記録を整理して見せるだけ)。

// ---- マップ自動読み込み(歯車のメニューで入り切り。初期オフ) ----
// オンのとき: 耐性タブを見ている間、いまいるマップの公式情報がまだ無ければ、1回だけ自動で読み込む(1つのマップに決まるときだけ)。
// 公式サイトへの負荷対策: 同じファイルは1度しか頼まない・読み込み中/休み中は頼まない・調べるのは15秒に1回まで・取り込みは3秒あけの既存のしくみ。
const RZMAP = { cur: null, d: null, file: "", asked: new Set(), t: 0, busy: false, msg: "", sig: "" };
const mapAutoOn = () => !!SETTINGS.mapAuto;
function mapAutoToggle() {
  SETTINGS.mapAuto = !SETTINGS.mapAuto; saveSettings();
  RZMAP.asked.clear(); RZMAP.t = 0;
  if (TAB === "mapview") { const c = $("#mvauto"); if (c) c.checked = mapAutoOn(); }
  else if (DATA) render();
}

// いまいるマップを調べ、(オンなら)読み込みを頼み、取り込みずみの中身を RZMAP.d に置く。変わったら true
async function rzMapSync(force) {
  if (RZMAP.busy || (!force && Date.now() - RZMAP.t < 15000)) return false;
  RZMAP.busy = true; RZMAP.t = Date.now();
  let changed = false;
  try {
    const c = await fetch("/api/mapcur").then((r) => r.json());
    if (c.off) { RZMAP.msg = "公式サイトの機能が使えません"; return false; }
    const files = c.files || [];
    // MD の中は 1@ 2@ … の候補が複数あることがある → 1つに決まらなければ自動では読まない(耐性タブには候補のボタンを出す)
    const file = files.length === 1 ? files[0][0] : "";
    let d = null;
    if (file) d = await fetch("/api/map?file=" + encodeURIComponent(file)).then((r) => r.json());
    const have = !!(d && d.map);
    const st = (d && d.status) || { enabled: true };
    RZMAP.msg = "";
    if (!have && file && mapAutoOn() && c.live && !RZMAP.asked.has(file)) {
      if (!st.enabled) RZMAP.msg = "自動読み込みはオンですが、公式サイトからの取得がオフです（被ダメタブで入れられます）";
      else if (st.paused_until) RZMAP.msg = "サイトの調子が悪かったので、しばらく休んでいます";
      else if (d.job && d.job.state === "loading") RZMAP.msg = "読み込み中です";
      else {
        RZMAP.asked.add(file);            // 1回だけ頼む(失敗してもくり返さない。入り切りを切りかえるか、画面を読み込み直すまで)
        const r = await fetch("/api/map", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file }) }).then((x) => x.json()).catch(() => ({}));
        if (r.started === false) { RZMAP.asked.delete(file); RZMAP.msg = "いま別のマップを読み込み中です"; }
        else { RZMAP.msg = "読み込みを始めました"; RZMAP.t = Date.now() - 12000; }       // 数秒後にもう1度見に来る
      }
    } else if (!have && file && !mapAutoOn()) RZMAP.msg = "自動読み込みはオフです（歯車のメニューで入れられます）";
    else if (!file && files.length > 1) RZMAP.msg = "公式のマップの候補が複数あります。どれか選んで読み込んでください";
    else if (!file && c.map) RZMAP.msg = "公式のマップ一覧にまだ見つかりません";
    const sig = JSON.stringify([c.char, c.map, c.live, file, have && d.map.t, d && d.job && d.job.state, RZMAP.msg]);
    changed = sig !== RZMAP.sig;
    RZMAP.sig = sig; RZMAP.cur = c; RZMAP.file = file; RZMAP.d = have ? d.map : null; RZMAP.job = d ? d.job : null;
  } catch (e) { /* 通信できなければ前のまま */ }
  finally { RZMAP.busy = false; }
  return changed;
}

// いま(リアルタイム)の公式マップ情報の枠。#rzmap の中身だけを書きかえる(耐性カードや画像がちらつかないように)
function rzMapHtml() {
  const c = RZMAP.cur, m = RZMAP.d;
  if (!c) return `<div class="muted">いまいるマップを調べています…</div>`;
  if (!c.map) return `<div class="muted">まだいるマップが分かりません（ROでマップを移動すると出ます）</div>`;
  const head = `<b>${esc(cn(c.char))}</b>${c.live ? "" : ` <span class="muted">（最後にいた場所）</span>`} <span class="tag">${esc(c.map)}</span>${c.ledger ? ` <b>${esc(c.ledger)}</b>` : ""}`;
  const cand = (c.files || []).length > 1 ? (c.files || []).map(([f, n]) => `<button class="ghost" data-rzgo="${esc(f)}" title="${esc(f)}">${esc(n)} を見る</button>`).join(" ") : "";
  if (!m) return `<div>${head}</div><div class="muted" style="margin-top:4px">${esc(RZMAP.msg || "公式サイトのマップ情報は、まだ取り込んでいません")}${(c.files || []).length === 1 ? ` <button class="ghost" data-rzgo="${esc(c.files[0][0])}">読み込み画面で開く</button>` : ""}</div>${cand}`;
  const mons = (m.mons || []).slice(0, 40).map((x) => `<tr><td class="l">${esc(x.jname)}</td><td>${x.lv ? fmtN(x.lv) : "-"}</td><td>${eleTag(x.ele || "")}${x.ele ? "" : "-"}</td><td>${esc(x.race || "-")}</td><td>${esc(x.size || "-")}</td><td>${esc(x.cls || "-")}</td></tr>`).join("");
  return `<div>${head} <span class="muted">／ 公式情報 取り込み ${when(m.t)}</span> <button class="ghost" data-rzgo="${esc(RZMAP.file)}">詳しく</button></div>
    ${m.mons.length ? `<div class="panel tablewrap" style="margin-top:6px"><table><thead><tr><th class="l">出現モンスター（公式）</th><th>Lv</th><th>属性</th><th>種族</th><th>サイズ</th><th>種類</th></tr></thead><tbody>${mons}</tbody></table></div>${m.mons.length > 40 ? `<p class="hint">ほか ${m.mons.length - 40} 体</p>` : ""}` : `<p class="hint">公式サイトに、このマップの出現モンスターの情報はありません。</p>`}`;
}
function rzMapPaint() {
  const el = $("#rzmap"); if (!el) return;
  const h = rzMapHtml();
  if (el.dataset.h !== h) { el.dataset.h = h; el.innerHTML = h; }
}
// 耐性タブの「いま」から呼ぶ: 描いたあとに、調べて、変わったら枠だけ書きかえる
function rzMapStart() {
  rzMapPaint();
  rzMapSync().then((ch) => { if (ch || !($("#rzmap") || {}).dataset?.h) rzMapPaint(); });
}

// ---- 実測の区分: 場所(MD・フィールド) → 属性 × 種類 → 回数・最大・平均 ----
// 種類 = 物理・近接 / 物理・遠距離 / 物理 / 魔法 / 固定。属性はツールが技の番号から出したもの(通信には入っていない)。反射(属性なし)は除く。
const RZ_KINDS = ["物理・近接", "物理・遠距離", "物理", "魔法", "固定"];
function rzBreakdown(W) {
  // 返す: { rows: [{ele, kind, n, sum, max, who: Set(相手), boss: bool}], total }
  const map = new Map(); let total = 0;
  for (const [k, v] of Object.entries(W)) {
    const [who, skill] = k.split("|");
    const [kd, el] = kindOf(skill);
    if (el === "属性なし") continue;
    const m = (DATA.dmg_mobs || {})[who];
    const boss = !m || m.boss === undefined || m.boss === null || m.boss === "" ? null : String(m.boss) === "1";      // ボス=true・一般=false・モンスターの情報が無い=null(不明)
    const parts = [];
    if (kd.startsWith("物理") && (v[6] || v[7])) {
      if (v[6]) parts.push(["物理・近接", v[6]]);
      if (v[7]) parts.push(["物理・遠距離", v[7]]);
      const rest = v[1] - (v[6] || 0) - (v[7] || 0);
      if (rest > 0) parts.push(["物理", rest]);
    } else parts.push([kd || "不明", v[1]]);
    for (const [kind, sum] of parts) {
      const key = (el || "不明") + "|" + kind + "|" + (boss === null ? "?" : boss ? 1 : 0);
      const x = map.get(key) || { ele: el || "不明", kind, boss, n: 0, sum: 0, max: 0, who: new Set() };
      const share = v[1] ? sum / v[1] : 1;                // 近接/遠距離の合計から、回数を比で割る
      x.n += v[0] * share; x.sum += sum; x.max = Math.max(x.max, v[2]); if (parts.length > 1) x.approx = true; x.who.add(who);
      map.set(key, x); total += sum;
    }
  }
  const rows = [...map.values()].sort((a, b) => b.max - a.max);
  return { rows, total };
}
function rzBreakdownTable(W, opt = {}) {
  const B = rzBreakdown(W);
  if (!B.rows.length) return `<p class="hint">まだ受けた攻撃の記録がありません。</p>`;
  return `<table class="dm-t"><thead><tr><th class="l">属性</th><th class="l">種類</th><th class="l">相手</th><th class="l" title="相手がボスモンスターか一般モンスターか。ボスと一般では装備の軽減(ボスからの耐性・一般からの耐性)が別になる">区分</th><th>回数</th><th>最大</th><th>平均</th><th title="この場所で受けた合計ダメージのうちの割合">割合</th></tr></thead><tbody>${
    B.rows.slice(0, opt.limit || 99).map((x) => {
      const who = [...x.who];
      return `<tr><td class="l">${eleTag(x.ele === "不明" ? "" : x.ele)}${x.ele === "不明" ? `<span class="muted">不明</span>` : ""}</td><td class="l">${kindTag(x.kind)}</td><td class="l" title="${esc(who.join("、"))}">${esc(who.slice(0, 2).join("、"))}${who.length > 2 ? ` <span class="muted">ほか${who.length - 2}</span>` : ""}</td><td class="l">${x.boss === null ? `<span class="muted" title="このモンスターの情報(ボスか一般か)がまだありません">不明</span>` : x.boss ? `<b style="color:#c0392b">ボス</b>` : "一般"}</td><td>${fmtN(Math.round(x.n))}</td><td class="dm-max" ${x.approx ? 'title="近接・遠距離に分けた行の最大は、その技全体の最大です"' : ""}>${fmtN(x.max)}${x.approx ? "*" : ""}</td><td>${x.n ? fmtN(Math.round(x.sum / x.n)) : "-"}</td><td>${B.total ? Math.round(x.sum * 100 / B.total) : 0}%</td></tr>`;
    }).join("")}</tbody></table>`;
}
// 「実測」画面: 場所ごとのカード(最近受けた順ではなく、記録の多い順)。MD名で耐性シートと突き合わせ、必要な耐性を併記
function renderResistReal(chars) {
  const dm = dmgMerge(chars);
  const places = Object.entries(dm).map(([w, W]) => [w, W, Object.values(W).reduce((a, v) => a + v[0], 0)]).filter(([, , n]) => n).sort((a, b) => b[2] - a[2]);
  if (!places.length) return `<div class="rz-out">まだ被ダメの記録がありません。MDやフィールドで攻撃を受けると、属性・種類ごとに区分されてここにたまります。</div>`;
  const q = rnorm(RZ.qr || "");
  const shown = places.filter(([w]) => !q || rnorm(w).includes(q));
  return `<p class="hint">被ダメの記録（この PC で実際に受けた攻撃）を、場所ごとに「属性 × 種類」で区分しています。属性はツールが技から出したもの、「公式」の数字とは別です。「区分」は相手がボスか一般か(ボスと一般は別の行に分けています)。</p>
    <p><input class="rz-q" id="rzq" placeholder="場所で検索" value="${esc(RZ.qr || "")}"></p>` +
    shown.map(([w, W, n]) => {
      const E = resistMatch(RZ.entries, "", w) || resistFind(RZ.entries, w);
      return `<details class="rz-real" ${shown.length <= 3 ? "open" : ""}><summary><b>${esc(w)}</b> <span class="muted">受けた回数 ${fmtN(n)}</span>${E ? ` <span class="tag" title="耐性シートにある MD">耐性一覧あり</span>` : ""}</summary>${rzBreakdownTable(W, { limit: 30 })}</details>`;
    }).join("") || `<div class="rz-out">見つかりません。</div>`;
}
