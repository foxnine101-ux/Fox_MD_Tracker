"use strict";
// ---------- 倉庫整理(インベントリの中のサブタブ「倉庫整理」) ----------
// ① まとめられる品: 同じ品が別の倉庫(メイン・サブ・W倉庫)に分かれている → 1つにまとめると枠があく
//    同じ倉庫の中で2枠以上に分かれている品は、期限つきなどで重ならない品かもしれないので別に出す
// ② 安すぎる品: 1枠の値打ち(30日の中央値 × 個数)がしきい値より低い品。取引が少ない品は「相場うすい」で分けて、安いと決めつけない
// ③ 相場を少しずつ: 身内の共有相場(拡張「RO相場自動記録」の DB)→ 自分で取った相場 → それでも無い品だけ、公式へ 60秒に1品(1日200品まで)
//    取りにいくのは画面のボタンでオンにしたときだけ。装備は精錬やカードで値段が大きく変わるので②③は装備以外だけ
let WH = null, WH_T = 0, WH_LOADING = false, WH_POLL = 0;      // WH = /api/wh-prices の返事 {shared, own, crawl}
let WH_CUT = +(store.get("md_whcut") || 100000);
const WH_THIN = 3;      // 30日でこれより少ない取引の品は「相場うすい」
const WH_CUTS = [10000, 50000, 100000, 500000, 1000000];

function whLoad(force) {
  if (WH_LOADING || (!force && WH && Date.now() - WH_T < 15000)) return;
  WH_LOADING = true;
  fetch("/api/wh-prices").then((r) => r.json()).then((d) => { WH = d; WH_T = Date.now(); }).catch(() => { WH = WH || { shared: {}, own: {}, crawl: {} }; WH_T = Date.now(); })
    .finally(() => { WH_LOADING = false; if (TAB === "inv" && INVSUB === "wh") render(); });
}
function whPollStart() {      // 取りにいっている間は 20秒おきに読み直す(この画面を見ているときだけ)
  if (WH_POLL) return;
  WH_POLL = setInterval(() => {
    if (TAB !== "inv" || INVSUB !== "wh") { clearInterval(WH_POLL); WH_POLL = 0; return; }
    if (!(WH && WH.crawl && WH.crawl.on)) { clearInterval(WH_POLL); WH_POLL = 0; return; }      // 取り終わった・止めた
    whLoad(true);
  }, 20000);
}

// 1つの品の30日の代表値。身内の共有相場を先に使い、無ければ自分で取った相場
function whPrice(id) {
  const k = String(id), s = WH && WH.shared && WH.shared[k], o = WH && WH.own && WH.own[k];
  if (s && s[1] > 0) return { src: "s", n: s[1], med: s[2], q1: o && o[1] ? o[3] : null, min: s[3], max: s[4], day: s[5] };
  if (o) return { src: "m", n: o[1], med: o[2], q1: o[3], min: o[4], max: o[5], t: o[0] };
  return null;
}

// 倉庫ごとの「装備ではない品」を集める(衣装倉庫・ギルド倉庫は自分だけの物ではないので外す)
function whSlots(c) {
  return invStoreSlots(c).filter((s) => s.st && s.label !== "衣装倉庫" && s.label !== "ギルド倉庫");
}
function whGroups(slots) {
  const g = new Map();      // 番号 → {id, name, type, total, where: [{label, n, slots}]}
  for (const s of slots) for (const x of s.st.items || []) {
    let e = g.get(x.itemId);
    if (!e) g.set(x.itemId, e = { id: x.itemId, name: invName(x.itemId), type: x.type, total: 0, where: [] });
    let w = e.where.find((v) => v.label === s.label);
    if (!w) e.where.push(w = { label: s.label, n: 0, slots: 0 });
    w.n += x.count || 1; w.slots += 1; e.total += x.count || 1;
  }
  return [...g.values()];
}

function whMergeTable(groups) {
  const cross = groups.filter((e) => e.where.length > 1).map((e) => {
    const to = [...e.where].sort((a, b) => b.n - a.n)[0];
    return { ...e, to, free: e.where.reduce((a, w) => a + w.slots, 0) - to.slots };
  }).sort((a, b) => b.free - a.free || a.name.localeCompare(b.name, "ja"));
  const inner = groups.filter((e) => e.where.some((w) => w.slots > 1)).sort((a, b) => a.name.localeCompare(b.name, "ja"));
  const free = cross.reduce((a, e) => a + e.free, 0);
  let h = `<div style="margin:6px 0 4px;font-weight:bold">別の倉庫に分かれている品　<span class="ok">${cross.length} 種類・まとめると ${fmtN(free)} 枠あきます</span></div>`;
  h += cross.length ? `<div class="tablewrap"><table class="invt"><thead><tr><th>アイテム</th><th class="n">合計</th><th>いまの場所（個数）</th><th>まとめ先のおすすめ</th><th class="n">あく枠</th></tr></thead><tbody>${cross.map((e) =>
    `<tr><td>${esc(e.name)}</td><td class="n">${fmtN(e.total)}</td><td>${e.where.map((w) => `${esc(w.label)} ×${fmtN(w.n)}`).join("<br>")}</td><td>${esc(e.to.label)}<span class="sub">（いちばん多く入っている所）</span></td><td class="n">${fmtN(e.free)}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="muted" style="padding:6px 0">別の倉庫に分かれている品はありません。</div>`;
  if (inner.length) h += `<div style="margin:14px 0 4px;font-weight:bold">同じ倉庫の中で2枠以上に分かれている品　<span class="muted" style="font-weight:normal">${inner.length} 種類</span></div>
    <div class="muted" style="margin-bottom:4px">期限つき・取引できない品などは、ゲームの中で重ならない（まとめられない）ことがあります。いったん持ち物に出して入れ直すと重なる品もあります。</div>
    <div class="tablewrap"><table class="invt"><thead><tr><th>アイテム</th><th>倉庫（枠の数・個数）</th></tr></thead><tbody>${inner.map((e) =>
    `<tr><td>${esc(e.name)}<span class="sub">　重ならないかも</span></td><td>${e.where.filter((w) => w.slots > 1).map((w) => `${esc(w.label)}：${w.slots}枠・×${fmtN(w.n)}`).join("<br>")}</td></tr>`).join("")}</tbody></table></div>`;
  return h;
}

function whCheapRows(groups) {
  const rows = [];
  for (const e of groups) for (const w of e.where) {
    const p = whPrice(e.id), per = w.n / Math.max(1, w.slots);
    const val = p && p.med != null ? p.med * per : null;
    const st = !p ? "none" : !p.n ? "zero" : p.n < WH_THIN ? "thin" : val < WH_CUT ? "cheap" : "ok";
    rows.push({ ...e, w, p, val, st });
  }
  return rows;
}
const WH_ST = { cheap: ["warn", "安い（置く意味うすいかも）"], thin: ["muted", "相場うすい（取引が少ない）"], zero: ["muted", "30日 取引なし（売れないかも）"], none: ["muted", "まだ相場なし"], ok: ["ok", ""] };

function whCheapTable(rows) {
  const cheap = rows.filter((r) => r.st === "cheap").sort((a, b) => a.val - b.val);
  const other = rows.filter((r) => r.st === "thin" || r.st === "zero").sort((a, b) => a.name.localeCompare(b.name, "ja"));
  const line = (r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.w.label)}${r.w.slots > 1 ? `<span class="sub">（${r.w.slots}枠）</span>` : ""}</td><td class="n">${fmtN(r.w.n)}</td>
    <td class="n" title="${r.p ? (r.p.src === "s" ? `身内の共有相場（拡張の DB）の直近30日・いちばん新しい日 ${esc(r.p.day || "")}` : `自分で取った相場の直近30日・取得 ${esc(when(r.p.t))}`) : ""}">${r.p && r.p.med != null ? mktYen(r.p.med) : "-"}${r.p && r.p.src === "s" ? `<span class="sub" title="身内の共有相場">共</span>` : ""}</td>
    <td class="n muted" title="安い方から 1/4 の値（早く売りたいときの目安）。自分で取った相場のときだけ出ます">${r.p && r.p.q1 != null ? mktYen(r.p.q1) : "-"}</td><td class="n muted">${r.p ? fmtN(r.p.n) : "-"}</td>
    <td class="n ${WH_ST[r.st][0]}">${r.val != null ? mktYen(r.val) : "-"}</td><td class="${WH_ST[r.st][0]}">${WH_ST[r.st][1]}</td></tr>`;
  const head = `<thead><tr><th>アイテム</th><th>倉庫</th><th class="n">個数</th><th class="n" title="直近30日の取引の中央値（1個あたり）">中央値</th><th class="n">安め(1/4)</th><th class="n" title="直近30日の取引の件数">件数</th><th class="n" title="中央値 × 1枠の個数">1枠の値打ち</th><th></th></tr></thead>`;
  let h = `<div style="margin:6px 0 4px;font-weight:bold">1枠の値打ちが ${mktYen(WH_CUT)} より低い品　<span class="warn">${cheap.length} 枠</span></div>`;
  h += cheap.length ? `<div class="tablewrap"><table class="invt">${head}<tbody>${cheap.map(line).join("")}</tbody></table></div>` : `<div class="muted" style="padding:6px 0">ありません（相場の分かっている品のうち）。</div>`;
  if (other.length) h += `<details style="margin-top:10px"><summary>相場うすい・30日 取引なしの品（${other.length} 枠）</summary><div class="muted" style="margin:4px 0">取引が少ない品は、安いのではなく「めったに出ない」だけのこともあるので、上の一覧には入れていません。</div><div class="tablewrap"><table class="invt">${head}<tbody>${other.map(line).join("")}</tbody></table></div></details>`;
  return h;
}

function whCrawlBar(rows) {
  const c = (WH && WH.crawl) || {}, need = [...new Set(rows.filter((r) => r.st === "none").sort((a, b) => b.w.slots - a.w.slots || b.w.n - a.w.n).map((r) => r.id))];
  const known = new Set(rows.filter((r) => r.st !== "none").map((r) => r.id)).size, all = new Set(rows.map((r) => r.id)).size;
  const state = c.on ? (c.rest ? `<span class="warn">${esc(c.err || "休んでいます")}（あと ${Math.ceil(c.rest / 60)} 分）</span>` : c.today >= c.day_max ? `<span class="warn">今日の上限 ${fmtN(c.day_max)} 品に届いたので、明日また続けます</span>` : c.left ? `取りにいっています… 残り ${fmtN(c.left)} 品（${c.gap}秒に1品・今日 ${fmtN(c.today)} / ${fmtN(c.day_max)} 品）` : "取り終わりました") : "";
  return `<div class="invbar"><span>相場が分かる品 <b>${fmtN(known)}</b> / ${fmtN(all)} 種類</span>
    <button class="ghost" id="whcrawl" data-need="${need.join(",")}" ${!c.on && !need.length ? "disabled" : ""} title="身内の共有相場（拡張の DB）にも、自分で取った相場にも無い品だけ、公式ツールの露店の取引を ${c.gap || 60} 秒に1品ずつ取りにいきます（1日 ${c.day_max || 200} 品まで・この画面で止められます）">${c.on ? "止める" : `相場を少しずつ取りにいく（${fmtN(need.length)} 品）`}</button>
    <span class="muted">${state}</span>
    ${whPushBox()}
    <label class="muted">しきい値 <select id="whcut">${WH_CUTS.map((v) => `<option value="${v}" ${v === WH_CUT ? "selected" : ""}>${mktYen(v)}</option>`).join("")}</select></label></div>`;
}

function whPushBox() {      // 取った相場を拡張の DB(身内の共有相場)にも送るか(SETTINGS.mkPush。初期はオフ)
  const p = (WH && WH.push) || {}, on = !!SETTINGS.mkPush;
  const st = !on ? "" : p.err ? `<span class="warn">送れませんでした: ${esc(p.err)}</span>` : p.n ? `送った日 ${fmtN(p.n)}` : p.key ? "" : "（送るための合言葉をまだもらっていません。取れたときにもらいにいきます）";
  return `<label class="muted" title="このツールが公式から取った相場（日ごとの 件数・中央値・最安・最高）を、拡張「RO相場自動記録」の DB にも足します。キャラ名・持っている個数は送りません。ただし倉庫整理で取りにいくのは倉庫にある品なので、送った品の番号から「誰かが持っている」ことは推測できます"><input type="checkbox" id="whpush" ${on ? "checked" : ""}> 取った相場を拡張の DB にも送る</label> <span class="muted">${st}</span>`;
}

function renderWarehouse(chars) {
  if (!INV || INV_T !== ((DATA && DATA.inv_t) || 0)) invLoad();
  whLoad(false);
  if (!INV || !WH) { $("#view").innerHTML = `<div class="panel empty">読み込んでいます…</div>`; return; }
  const cur = nowChar() || lastChar();
  if (!INV_CHAR || !chars.includes(INV_CHAR)) INV_CHAR = cur && chars.includes(cur) ? cur : (chars.find((c) => INV.chars[c]) || chars[0] || "");
  const all = invStoreSlots(INV_CHAR), slots = whSlots(INV_CHAR), groups = whGroups(slots);
  const sel = `<select id="invchar">${chars.map((c) => `<option value="${esc(c)}" ${c === INV_CHAR ? "selected" : ""}>${esc(cn(c))}${c === nowChar() ? "（いまログイン中）" : ""}</option>`).join("")}</select>`;
  const miss = all.filter((s) => !s.st && s.label !== "衣装倉庫" && s.label !== "ギルド倉庫").map((s) => s.label);
  const note = `<div class="muted" style="margin-bottom:6px">${esc(cn(INV_CHAR))} のアカウントの倉庫（${slots.map((s) => esc(s.label)).join("・") || "まだ読めていません"}）の「装備ではない品」を見ています。${miss.length ? `<span class="warn">まだ読めていない倉庫: ${miss.map(esc).join("・")}（ゲームで開くと入ります）</span>` : ""}<br>相場は、身内の共有相場（拡張「RO相場自動記録」の DB）を先に使い、無い品だけ自分で取った相場を使います。代表値は直近30日の取引の<b>中央値</b>（値付けミスの高値や投げ売りに引っぱられにくい）です。</div>`;
  if (!slots.length) { $("#view").innerHTML = `${invNav(all)}<div class="invbar">${sel}</div>${note}<div class="panel empty">このアカウントの倉庫は、まだ読めていません。<br>ツールを動かしたまま、ゲームで倉庫を開くと記録されます。</div>`; whBind(); return; }
  const rows = whCheapRows(groups);
  $("#view").innerHTML = `${invNav(all)}<div class="invbar">${sel}</div>${note}
    <div class="panel" style="margin-bottom:10px;padding:10px 12px"><div style="font-size:15px;font-weight:bold;margin-bottom:4px">まとめられる品</div>${whMergeTable(groups)}</div>
    <div class="panel" style="padding:10px 12px"><div style="font-size:15px;font-weight:bold;margin-bottom:4px">安すぎる品</div>${whCrawlBar(rows)}${whCheapTable(rows)}</div>`;
  whBind();
  if (WH.crawl && WH.crawl.on) whPollStart();
}
function whBind() {
  const v = $("#view");
  v.querySelectorAll("[data-invsub]").forEach((b) => b.onclick = () => { INVSUB = b.dataset.invsub; store.set("md_invsub", INVSUB); render(); });
  const ic = $("#invchar"); if (ic) ic.onchange = () => { INV_CHAR = ic.value; render(); };
  const pb = $("#whpush"); if (pb) pb.onchange = () => { SETTINGS.mkPush = pb.checked; saveSettings(); render(); };
  const cut = $("#whcut"); if (cut) cut.onchange = () => { WH_CUT = +cut.value; store.set("md_whcut", String(WH_CUT)); render(); };
  const cb = $("#whcrawl");
  if (cb) cb.onclick = async () => {
    const on = !(WH && WH.crawl && WH.crawl.on), ids = (cb.dataset.need || "").split(",").filter(Boolean).map(Number);
    cb.disabled = true;
    const st = await fetch("/api/market-crawl", { method: "POST", body: JSON.stringify({ on, ids: on ? ids : [] }) }).then((r) => r.json()).catch(() => null);
    if (st && WH) WH.crawl = st;
    if (on) whPollStart();
    render();
  };
}
