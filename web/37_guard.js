"use strict";
// ===== 対策(バトルのサブタブのいちばん左): その場所で「死なない装備をちゃんと着ていたか・いま着ているか・次はどれにするか」 =====
// 中身は Python の guard_core.py(/api/guard)。受けたダメージを、当たったときの装備の軽減で割り戻して「軽減前」にし、
// ほかの装備(手で登録した装備セット × シャドウセット)の軽減をかけ直して比べる。入れているのは装備で変わる軽減だけ
// (鎧の属性の相性・属性耐性・種族・ボス/一般・サイズ・遠距離・魔法)。DEF・MDEF・ステータス・スキルや薬は入れていない目安。
// くわしい記録は今までどおり「耐性」「被ダメ」のサブタブ(この画面から飛べる)。
// タブは 01_base.js の TAB_GROUPS.battle の先頭に入れてある(読み込み中にほかのファイルの関数を呼ばないため、ここでは足さない)
const GD = { char: "", auto: true, place: "", d: null, sig: "", busy: false, t: 0, all: null, allBusy: false, allKey: "" };
const GD_CSS = `
.gd-now{display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap}
.gd-mark{font-size:2.6em;line-height:1;font-weight:bold;min-width:1.2em;text-align:center}
.gd-mark.m0{color:#2b8a3e}.gd-mark.m1{color:#e67700}.gd-mark.m2{color:#c92a2a}
.gd-big{font-size:1.1em}
.gd-bar{display:inline-block;height:9px;border-radius:5px;background:#4dabf7;vertical-align:middle;margin-right:6px}
.gd-bar.best{background:#2b8a3e}.gd-bar.now{background:#e67700}
.gd-chips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.gd-chip{border:1px solid var(--line,#ccc);border-radius:12px;padding:2px 8px;white-space:nowrap}
.gd-dead{color:#c92a2a;font-weight:bold}.gd-warn{color:#e67700}.gd-ok{color:#2b8a3e;font-weight:bold}
.gd-sec{margin-top:12px}
.gd-sec h3{margin:0 0 6px}
.gd-place{cursor:pointer}.gd-place:hover{background:rgba(77,171,247,.12)}
`;
if (!document.getElementById("gd-css")) { const st = document.createElement("style"); st.id = "gd-css"; st.textContent = GD_CSS; document.head.appendChild(st); }

const gdPct = (v) => v == null ? "-" : (Math.round(v * 10) / 10) + "%";
// カット率: マイナス(鎧の属性の相性で、かえって多く受ける)は「◯% 増える」と出す
const gdCut = (v) => v == null ? "-" : v < 0 ? `<span class="gd-dead">${gdPct(-v)} 増える</span>` : gdPct(v) + " カット";
function gdKey() { return GD.char + "|" + GD.place; }

async function gdPoll(force) {
  if (GD.busy || (!force && Date.now() - GD.t < 4000) || !$("#gd")) return;
  GD.busy = true; GD.t = Date.now();
  try {
    const q = `?char=${encodeURIComponent(GD.char)}&place=${encodeURIComponent(GD.place)}`;
    const d = await fetch("/api/guard" + q).then((r) => r.json());
    const sig = JSON.stringify(d);
    if (sig !== GD.sig || force) { GD.sig = sig; GD.d = d; gdPaint(); }
  } catch (e) { /* 通信できなければ前のまま */ } finally { GD.busy = false; }
}
async function gdLoadAll() {
  const key = GD.char;
  if (GD.allBusy) return;
  GD.allBusy = true; gdPaint();
  try {
    const d = await fetch(`/api/guard?all=1&char=${encodeURIComponent(GD.char)}&place=${encodeURIComponent(GD.place)}`).then((r) => r.json());
    GD.all = d.all || []; GD.allKey = key;
  } catch (e) { GD.all = null; } finally { GD.allBusy = false; gdPaint(); }
}

function renderGuard(chars) {
  const withDmg = chars.filter((c) => Object.keys((DATA.chars[c] || {}).dmg || {}).length);
  if (GD.auto) { const nc = nowChar(); GD.char = nc && withDmg.includes(nc) ? nc : (GD.char && withDmg.includes(GD.char) ? GD.char : (withDmg[0] || "")); }
  if (GD.char && !withDmg.includes(GD.char)) GD.char = withDmg[0] || "";
  if ($("#gd") && $("#gdc") && $("#gdc").value === GD.char) { gdPoll(); return; }       // 作ってあるときは作り直さない(5秒ごとの読み直しで選んだものが消えないように)
  $("#view").innerHTML = `<div id="gd"><div class="opts"><label>キャラ <select id="gdc">${withDmg.map((c) => `<option value="${esc(c)}" ${c === GD.char ? "selected" : ""}>${esc(cn(c))}</option>`).join("")}<option value="" ${GD.char ? "" : "selected"}>すべて</option></select></label>
    <label>場所 <select id="gdp"><option value="">いまいる場所（なければ最後に被ダメを受けた場所）</option></select></label>
    <button class="ghost" id="gdall">全部の場所を見る</button>
    <span class="muted">くわしい記録: <a href="#" data-gdgo="dmg">被ダメ</a>・<a href="#" data-gdgo="resist">耐性</a></span></div>
    <div id="gdbody"><div class="panel empty">読んでいます…</div></div></div>`;
  $("#gdc").onchange = (e) => { GD.char = e.target.value; GD.auto = false; GD.place = ""; GD.all = null; GD.sig = ""; gdPoll(true); };
  $("#gdp").onchange = (e) => { GD.place = e.target.value; GD.sig = ""; gdPoll(true); };
  $("#gdall").onclick = () => { if (GD.all && GD.allKey === GD.char) { GD.all = null; gdPaint(); } else gdLoadAll(); };
  $("#gd").onclick = (e) => {
    const go = e.target.closest("[data-gdgo]");
    if (go) { e.preventDefault(); TAB = go.dataset.gdgo; store.set("md_tab", TAB); if (TAB === "dmg") { DMG_CHAR = GD.char; DMG_CHAR_AUTO = false; } render(); return; }
    const pl = e.target.closest("[data-gdpl]");
    if (pl) { GD.place = pl.dataset.gdpl; GD.sig = ""; gdPoll(true); window.scrollTo({ top: 0, behavior: "smooth" }); }
  };
  if (GD.d) gdPaint();
  gdPoll(true);
}

// 受ける割合(属性の相性 × 耐性)の見せ方: 「念鎧・念70% → 31%」
const gdSide = (s) => `${eleTag(s.armor)}鎧${s.res ? `・耐性${s.res}%` : ""} → <b>${s.rate}%</b>`;

function gdPaint() {
  const box = $("#gdbody"); if (!box) return;
  const d = GD.d;
  const sel = $("#gdp");
  if (sel && d) {
    const opts = `<option value="" ${GD.place ? "" : "selected"}>いまいる場所（なければ最後に被ダメを受けた場所）</option>` + (d.places || []).map(([p]) => `<option value="${esc(p)}" ${p === GD.place ? "selected" : ""}>${p === d.here ? "📍 " : ""}${esc(p)}</option>`).join("");
    if (sel.innerHTML !== opts) sel.innerHTML = opts;
  }
  const allBtn = $("#gdall"); if (allBtn) allBtn.textContent = GD.allBusy ? "計算しています…" : GD.all && GD.allKey === GD.char ? "全部の場所を閉じる" : "全部の場所を見る";
  if (!d) return;
  if (d.off) { box.innerHTML = `<div class="panel empty">被ダメの記録か装備の記録が使えません（動作ログに理由があります）。</div>`; return; }
  if (!d.place) { box.innerHTML = `<div class="panel empty">まだ被ダメの記録がありません。Fox_MD_Tracker を起動したまま狩りをすると、場所ごとの対策がここに出ます。</div>` + gdAllHtml(); return; }
  const E = d.eval || {}, C = E.cands || [], byId = Object.fromEntries(C.map((c) => [c.id, c]));
  const best = byId[d.best], now = byId[d.nowid], most = byId[d.most];
  const lab = (c) => c ? `<b>${esc(c.label)}</b>` : "";
  let h = `<h2 style="margin:8px 0 4px">${esc(d.place)}${d.place === d.here ? ' <span class="tag">いまここ</span>' : ""}</h2>`;
  // ① いまの装備はここに合っているか
  h += `<div class="panel gd-sec" style="padding:10px"><h3>いまの装備はここに合ってる？</h3>`;
  if (!E.raw) {
    h += `<div class="muted">この場所で受けた攻撃のうち、装備と比べられるもの（属性・種類が分かって、そのときの装備セットの記録があるもの）がまだありません。${E.nogear ? "装備セットがそろっていないとき（メイン10か所がうまっていない）の記録は比べられません。" : ""}</div>`;
  } else if (d.judge && now) {
    const J = d.judge, m = J.mark === "◎" ? 0 : J.mark === "○" ? 1 : 2;
    h += `<div class="gd-now"><div class="gd-mark m${m}">${J.mark}</div><div><div class="gd-big">${d.live ? "いま" : "最後に見た装備"}（${lab(now)}）だと、ここで受けた攻撃を <b>${gdCut(now.cut)}</b>${J.same ? "。これがいちばん良い装備です。" : `。<br>いちばん良いのは ${lab(best)} で <b>${gdCut(best.cut)}</b>。`}</div>
      ${!J.same && (d.gaps || []).length ? `<div style="margin-top:6px">${d.gaps.map((g) => `<div>${eleTag(g.ele)}の攻撃（受けた分の${g.pct}%）を受ける割合: いま ${gdSide(g.now)}　／　${esc(best.label)} なら ${gdSide(g.best)}</div>`).join("")}</div>` : ""}
      </div></div>`;
  } else if (best) {
    h += `<div>いちばん良いのは ${lab(best)} で <b>${gdCut(best.cut)}</b>。${GD.char ? "いま着ている装備の記録がありません（ログインすると出ます）。" : "キャラを選ぶと、いまの装備と比べられます。"}</div>`;
  }
  if (E.raw && most && best && most.id !== best.id) {
    h += `<div style="margin-top:8px" class="muted">ここでよく着ていたのは ${lab(most)}（${fmtN(most.n)}回・${gdCut(most.cut)}）。${best.cut - most.cut > 3 ? `${esc(best.label)} にすると、受けるダメージがさらに約 ${Math.round(best.cut - most.cut)} ポイント減る目安です。` : "いちばん良い装備とほとんど同じです。"}</div>`;
  }
  h += `</div>`;
  // ② ここで痛いもの
  if (E.total) {
    const tot = E.total || 1, fx = Math.round(E.fixed * 100 / tot), un = Math.round(E.unknown * 100 / tot), ng = Math.round(E.nogear * 100 / tot);
    h += `<div class="panel gd-sec" style="padding:10px"><h3>ここで痛いもの</h3>
      <div class="gd-chips">${(E.share || []).filter((s) => s[2] > 0).slice(0, 8).map(([e, k, p]) => `<span class="gd-chip">${eleTag(e)} ${kindTag(k)} <b>${p}%</b></span>`).join("")}</div>
      ${fx || un || ng ? `<div class="muted">${[fx ? `装備では減らせない攻撃（固定ダメージ・反射など） ${fx}%` : "", un ? `属性・種類が分からない攻撃 ${un}%` : "", ng ? `装備セットの記録が無いときの攻撃 ${ng}%` : ""].filter(Boolean).join("　")}（上の割合と比べには入っていません）</div>` : ""}`;
    if ((E.top || []).length) {
      const hp = d.maxhp, cell = (v) => v == null ? `<span class="muted">-</span>` : `${fmtN(v)}${hp ? ` <span class="${v >= hp ? "gd-dead" : v >= hp * 0.5 ? "gd-warn" : "muted"}">${v >= hp ? "☠" : Math.round(v * 100 / hp) + "%"}</span>` : ""}`;
      h += `<div class="tablewrap" style="margin-top:6px"><table class="dm-t"><thead><tr><th class="l">相手・技</th><th class="l">種類・属性</th><th title="受けたダメージを、そのときの装備の軽減で割り戻した目安">一撃（軽減前）</th>${now ? `<th>いまの装備</th>` : ""}${best ? `<th>${esc(best.label)}</th>` : ""}${most && most.id !== (best || {}).id && most.id !== (now || {}).id ? `<th>${esc(most.label)}</th>` : ""}</tr></thead><tbody>`;
      for (const t of E.top) h += `<tr><td class="l">${esc(t.src)}${t.skill && t.skill !== "通常攻撃" ? "・" + esc(t.skill) : ""}${mobTag(t.src)}</td><td class="l">${kindTag(t.kind)}${eleTag(t.ele)}</td><td>${fmtN(t.raw_max)}</td>${now ? `<td>${cell(t.now)}</td>` : ""}${best ? `<td>${cell(t.best)}</td>` : ""}${most && most.id !== (best || {}).id && most.id !== (now || {}).id ? `<td>${cell(t.most)}</td>` : ""}</tr>`;
      h += `</tbody></table></div>${hp ? `<p class="hint">% は最大HP（${fmtN(hp)}）に対する割合。☠ は一撃で倒れる目安です。</p>` : ""}`;
    }
    h += `</div>`;
  }
  // ③ 装備の成績
  const shown = C.filter((c) => c.tag || c.n).slice(0, 10);
  if (E.raw && shown.length) {
    const mx = Math.max(...shown.map((c) => c.cut), 1);
    h += `<div class="panel gd-sec" style="padding:10px"><h3>装備ごとの成績（ここで受けた攻撃を何%カットできるか）</h3><div class="tablewrap"><table class="dm-t"><thead><tr><th class="l">装備</th><th class="l">鎧・いちばん高い耐性</th><th>ここで受けた回数</th><th class="l">カット</th></tr></thead><tbody>`;
    for (const c of shown) {
      const marks = [c.id === d.best ? "★いちばん良い" : "", c.now ? "👕いま" : "", c.id === d.most ? "よく着ていた" : ""].filter(Boolean).join(" ");
      const topRes = Object.entries(c.res || {}).sort((a, b) => b[1] - a[1]).slice(0, 2).map(([e, v]) => `${eleTag(e)}${v}%`).join(" ");
      h += `<tr><td class="l"><b>${esc(c.label)}</b> <span class="muted">${marks}</span></td><td class="l">${eleTag(c.armor)}鎧 ${topRes}</td><td>${c.n ? fmtN(c.n) : `<span class="muted">-</span>`}</td><td class="l" style="min-width:12em"><span class="gd-bar ${c.id === d.best ? "best" : c.now ? "now" : ""}" style="width:${Math.max(2, Math.round(Math.max(0, c.cut) * 120 / mx))}px"></span>${gdCut(c.cut)}</td></tr>`;
    }
    h += `</tbody></table></div><p class="hint">比べているのは、手で登録した装備セット（記号つき）とシャドウセットの組み合わせ（そのキャラが着たことのあるもの）と、ここで実際に着ていた装備です。</p></div>`;
  }
  // ④ ここで倒れたとき
  if ((d.deaths || []).length) {
    h += `<div class="panel gd-sec" style="padding:10px"><h3>ここで倒れたとき</h3><div class="tablewrap"><table class="dm-t"><thead><tr><th>時刻</th><th class="l">キャラ</th><th class="l">そのときの装備</th><th>直前10秒の被ダメ</th><th class="l">${best ? esc(best.label) + " なら" : "いちばん良い装備なら"}</th></tr></thead><tbody>`;
    for (const x of d.deaths) {
      const st = x.start ? ` <span class="muted">/ HP ${fmtN(x.start)}</span>` : "";
      let verdict = `<span class="muted">${x.gear ? "比べられません" : "装備の記録がありません（この版から記録します）"}</span>`;
      if (x.est != null) verdict = `${fmtN(x.est)} ${x.live === true ? `<span class="gd-ok">耐えられた見込み</span>` : x.live === false ? `<span class="gd-dead">それでも足りない</span>` : ""}${x.skip ? ` <span class="muted">（比べられない分 ${fmtN(x.skip)} を含む）</span>` : ""}`;
      h += `<tr><td class="muted">${when(x.t)}</td><td class="l">${esc(cn(x.char || ""))}</td><td class="l">${x.gear_label ? esc(x.gear_label) : `<span class="muted">-</span>`}</td><td>${fmtN(x.real)}${st}</td><td class="l">${verdict}</td></tr>`;
    }
    h += `</tbody></table></div><p class="hint">倒れる前10秒に受けたダメージを、いちばん良い装備で受けたらいくつだったかの目安です（回復は数えていないので厳しめ）。「それでも足りない」ときは、装備より立ち回り・回復・状態異常の対策を見直すところです。</p></div>`;
  }
  // ⑤ 状態異常
  if ((d.ails || []).length) {
    h += `<div class="panel gd-sec" style="padding:10px"><h3>ここで受けた状態異常</h3>${d.ails.map((a) => {
      const src = (a.src || []).filter((s) => s[1]).map((s) => `${esc(s[0])}の${esc(s[1])}`).slice(0, 2).join("・");
      const have = (a.have || []).length ? `<span class="gd-ok">いまの装備に対策あり: ${a.have.map(esc).join("・")}</span>` : (a.counter || []).length ? `<span class="muted">対策の例: ${a.counter.slice(0, 4).map((c) => esc(c[1]) + (c[2] ? ` ${c[2]}%` : "")).join("・")}</span>` : "";
      return `<div style="margin:3px 0"><b>${esc(a.label || a.name)}</b> ×${fmtN(a.n)}${src ? ` <span class="muted">（${src}）</span>` : ""}　${have}</div>`;
    }).join("")}<p class="hint">状態異常の対策は、装備の名前で見た目安です（耐性の数字は計算していません）。</p></div>`;
  }
  // ⑥ みんなのおすすめ(耐性シート)
  const RE = typeof resistMatch === "function" ? (resistMatch(RZ.entries, "", d.place) || resistFind(RZ.entries, d.place)) : null;
  if (RE) {
    const rows = (RE.rows || []).filter((r) => r.armor || r.shoulder).slice(0, 6);
    if (rows.length) h += `<div class="panel gd-sec" style="padding:10px"><h3>みんなのおすすめ（耐性シート）</h3>${rows.map((r) => `<div>${r.scene ? `<span class="muted">${esc(r.scene)}</span> ` : ""}${r.armor ? esc(r.armor) : ""} ${r.shoulder ? esc(r.shoulder) : ""}</div>`).join("")}<p class="hint">攻略サイトのまとめ（耐性タブのシート）です。上の成績は自分が実際に受けた攻撃から出しているので、食い違うときは記録の多い方が当てになります。</p></div>`;
  }
  h += gdAllHtml();
  h += `<p class="hint">しくみ: 受けたダメージを、当たったときの装備の軽減で割り戻して「軽減前」にし、ほかの装備の軽減をかけ直して比べています。入れているのは装備で変わる軽減だけ（鎧の属性の相性・属性耐性（上限95%）・種族・ボス/一般・サイズ・遠距離・魔法）。DEF・MDEF・ステータス・セット効果・スキルや薬は入れていないので目安です。</p>`;
  box.innerHTML = h;
}

function gdAllHtml() {
  if (!GD.all || GD.allKey !== GD.char) return "";
  if (!GD.all.length) return `<div class="panel empty gd-sec">場所の記録がありません。</div>`;
  let h = `<div class="panel gd-sec" style="padding:10px"><h3>全部の場所</h3><div class="tablewrap"><table class="dm-t"><thead><tr><th class="l">場所</th><th class="l">よく着ていた装備</th><th class="l">いちばん良い装備</th><th title="いちばん良い装備にすると、カットが何ポイント増えるか">差</th><th>最後</th></tr></thead><tbody>`;
  for (const r of GD.all) {
    const diff = r.best_cut != null && r.most_cut != null ? r.best_cut - r.most_cut : null;
    h += `<tr class="gd-place" data-gdpl="${esc(r.place)}"><td class="l">${esc(r.place)}</td>${r.none ? `<td class="l muted" colspan="3">比べられる記録がありません</td>` : `<td class="l">${r.most ? `${esc(r.most)} <span class="muted">${gdCut(r.most_cut)}</span>` : `<span class="muted">-</span>`}</td><td class="l">${esc(r.best)} <span class="muted">${gdCut(r.best_cut)}</span></td><td>${diff == null ? "-" : diff > 10 ? `<b class="gd-dead">+${Math.round(diff)}</b>` : diff > 3 ? `<b>+${Math.round(diff)}</b>` : `<span class="gd-ok">ほぼ同じ</span>`}</td>`}<td class="muted">${when(r.last)}</td></tr>`;
  }
  return h + `</tbody></table></div><p class="hint">行を押すと、その場所の対策を出します。</p></div>`;
}

setInterval(() => { if (DATA && !document.hidden && TAB === "guard") gdPoll(); }, 15000);
