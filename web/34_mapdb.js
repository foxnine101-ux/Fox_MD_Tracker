"use strict";
// ===== 階の表(試験): MD の中で歩いた記録から作った「部屋・階」の表と、階ごとに受けたダメージ =====
// 33_livepos.js(現在位置(試験))の画面の下に出す。中身はこの PC の「MDマップ.db」(SQLite)。外には何も送らない。
// 1回目に通しで歩くと表ができ、2回目からは「いま○階」が出る。「座標だけ」の数は、公開版(通信なし・画面の座標だけ)で当てたらどうだったかの試験。
// 装備の目安は「対策」タブと同じ考え方(guard_core.py): 受けたダメージを当たったときの装備の軽減で割り戻し、登録した装備セット×シャドウセットの軽減(鎧の属性の相性・属性耐性・種族・ボス/一般・サイズ・遠距離・魔法)をかけ直して比べる。DEF・MDEF は入れていない。
const MDB = { t: 0, busy: false, sig: "", md: "", d: null, kill: "" };

function mdbBox() { return `<div id="mdb" class="panel" style="padding:10px;margin-top:10px"><div class="muted">階の表を読んでいます…</div></div>`; }

async function mdbPoll(force) {
  if (MDB.busy || (!force && Date.now() - MDB.t < 3000) || !$("#mdb")) return;
  MDB.busy = true; MDB.t = Date.now();
  try {
    const d = await fetch("/api/mapdb" + (MDB.md ? "?md=" + encodeURIComponent(MDB.md) : "")).then((r) => r.json());
    const sig = JSON.stringify(d);
    if (sig !== MDB.sig || force) { MDB.sig = sig; MDB.d = d; mdbPaint(); }
  } catch (e) { /* 通信できなければ前のまま */ } finally { MDB.busy = false; }
}

const mdbPct = (a, n) => n ? Math.round(a * 100 / n) + "%" : "-";
// 区切りの呼び方: 塔は「3階」、1マップをワープで区切る MD・古城などは「区画3」(入口から何回ワープしたか)
const mdbF = (f, unit) => f ? (unit === "階" ? f + "階" : "区画" + f) : "?";
function mdbNow(n) {
  if (n.wait) return `<b>${esc(n.char)}</b>: MD の名前を待っています…`;
  const where = n.floor ? `<b style="font-size:1.25em">${mdbF(n.floor, n.unit)}</b> <span class="muted">(部屋 ${esc(n.rid)}・${esc(n.map)})</span>` : `<span class="muted">部屋を決めています…</span>`;
  const first = n.known ? "" : ` <span class="tag" title="前の回までの表に無い部屋。いま覚えています">はじめての部屋</span>`;
  const T = n.test || {};
  const test = T.n ? `<div class="muted" style="margin-top:4px" title="前の回までの表だけで、座標だけ(マップ名なし)で当てたら、通信で分かった部屋と合っていたか">座標だけで当てた試験: 当たり ${mdbPct(T.ok, T.n)}・候補が複数 ${mdbPct(T.multi, T.n)}・外れ ${mdbPct(T.bad, T.n)}・分からない ${mdbPct(T.unk, T.n)}（${fmtN(T.n)} 点）${n.guess_floor && n.guess_floor.length ? `　いまの候補: ${n.guess_floor.map((f) => mdbF(f, n.unit)).join("・")}` : ""}</div>`
    : `<div class="muted" style="margin-top:4px">${n.rooms ? "前の回までの表で、座標だけで当てる試験をしています（この部屋を歩くと数が出ます）" : `1回目: 歩いた所から表を作っています。2回目から「いま${n.unit === "階" ? "○階" : "どの区画か"}」と、座標だけの試験の数が出ます`}</div>`;
  return `<div><b>${esc(n.char)}</b> ${esc(n.label || n.md)}: ${where}${first} <span class="muted">表: 部屋 ${fmtN(n.rooms)}・いちばん奥 ${n.deep ? mdbF(n.deep, n.unit) : "-"}</span>${(n.warps_in || n.jumps) ? ` <span class="muted" title="同じマップの中のワープで、通信が届いた回数と、通信は無かったが座標が跳んだのでワープとみなした回数">ワープ: 通信 ${n.warps_in || 0}・跳び ${n.jumps || 0}</span>` : ""}${test}</div>`;
}

function mdbFloorRow(f, unit) {
  const share = (f.share || []).slice(0, 4).map(([e, p]) => `${eleTag(e)}${p}%`).join(" ");
  const top = (f.src || []).slice(0, 2).map((s) => `${esc(s.src)}${s.skill ? "・" + esc(s.skill) : ""} <span class="muted">最大 ${fmtN(s.max)}</span>`).join("<br>");
  const H = f.hint || {};
  const hint = ["main", "shadow"].map((k) => (H[k] || []).slice(0, 2).map((h) => `<span><b>${esc(h.tag)}</b>${h.name ? " " + esc(h.name) : ""} <span class="muted">−${h.cut}%</span></span>`).join(" / ")).filter(Boolean).join("<br>");
  const ail = (f.ail || []).map((a) => `${esc(a.ail)}×${a.n}`).join(" ");
  const worn = (f.gear || []).sort((a, b) => b.n - a.n).slice(0, 2).map((g) => esc(g.label || "")).filter(Boolean).join("・");
  return `<tr><td>${mdbF(f.floor, unit)}</td><td class="l"><span class="muted">${esc(f.rid)}</span> ${esc(f.map)}</td><td>${fmtN(f.hits)}</td><td>${fmtN(f.sum)}</td><td class="l">${share || '<span class="muted">-</span>'}</td><td class="l">${top || '<span class="muted">-</span>'}</td><td class="l">${hint || (f.hits ? '<span class="muted">比べられる装備なし</span>' : "")}${worn ? `<div class="muted">着ていた: ${worn}</div>` : ""}</td><td class="l">${ail}</td></tr>`;
}

function mdbPaint() {
  const box = $("#mdb"); if (!box) return;
  const d = MDB.d || {};
  if (d.off) { box.innerHTML = `<div class="muted">階の表（マップの DB）が使えません（動作ログに理由があります）。</div>`; return; }
  const now = (d.now || []).map(mdbNow).join("") || `<div class="muted">いま MD の中にいません。「@」の付いたマップに入ると、歩いた所から階の表を作り始めます。</div>`;
  const list = d.list || [];
  const sel = list.length ? `<select id="mdbsel">${list.map((x) => `<option value="${esc(x.md)}" ${x.md === d.md ? "selected" : ""}>${esc(x.label || x.md)}（部屋 ${x.rooms}・${x.runs}回）</option>`).join("")}</select>` : "";
  const V = d.view;
  let body = "";
  if (V) {
    const R = (V.runs || [])[0];
    body = `<div style="margin:8px 0;display:flex;flex-wrap:wrap;gap:8px;align-items:center">${sel}
        <span class="muted">部屋 ${fmtN(V.rooms.length)}・ワープ ${fmtN(V.warps)}・いちばん奥 ${V.deep ? mdbF(V.deep, V.unit) : "-"}</span>
        <button class="ghost" id="mdbexp" title="部屋の表だけ（歩いたマス・出入口・つながり）を JSON で保存。被ダメ・キャラ名は入りません">表を書き出す</button>
        <button class="ghost" id="mdbdel">${MDB.kill === V.md ? "本当に消す（もう一度押す）" : "この表を消す"}</button></div>
      ${R ? `<p class="muted">前の回（${esc(R.char)}）: 通った部屋 ${R.rooms}・新しく覚えた部屋 ${R.new}${R.pts ? `・座標だけの試験 当たり ${mdbPct(R.ok, R.pts)}・外れ ${mdbPct(R.bad, R.pts)}` : ""}</p>` : ""}
      <table class="dm-t"><thead><tr><th>${V.unit === "階" ? "階" : "区画"}</th><th class="l">部屋</th><th>受けた回数</th><th>合計</th><th class="l">属性の割合</th><th class="l">痛かった相手・技</th><th class="l" title="この部屋で受けた攻撃を、登録した装備セット×シャドウセットなら何%カットできるかの目安（鎧の属性の相性・属性耐性・種族・ボス・サイズ・遠距離・魔法。DEF・MDEF は入っていません）。くわしくは「対策」タブ">減らせそうな装備</th><th class="l">状態異常</th></tr></thead>
      <tbody>${V.rooms.map((f) => mdbFloorRow(f, V.unit)).join("")}</tbody></table>
      <p class="hint">階・区画の番号 = 入口（MD に入った部屋）から何回ワープしたか（いちばん少ない回数）。塔ならそのまま何階、1マップをワープで区切る MD や古城なら入口から何番目の区画です。同じマップの中のワープで通信が来なくても、前の歩きの時刻から「いまいるはずの所」を出し、そこから外れていたら（着いたはずなのに行き先と2マス以上違う・歩ける距離より遠い・行き先を通り越した・道から3マスより横）ワープとみなします。壁1枚ごしの近いワープも拾えます。同じ形の部屋が並ぶ所は、1回目に通らなかった部屋は「?」になります。</p>`;
  } else if (sel) body = `<div style="margin:8px 0">${sel}</div>`;
  box.innerHTML = `<h3 style="margin:0 0 6px">階の表（試験）</h3>${now}${body}`;
}

document.addEventListener("change", (e) => {
  if (e.target && e.target.id === "mdbsel") { MDB.md = e.target.value; MDB.kill = ""; mdbPoll(true); }
});
document.addEventListener("click", (e) => {
  if (!e.target || !e.target.closest) return;
  if (e.target.closest("#mdbexp") && MDB.d && MDB.d.md) {
    const md = MDB.d.md;
    fetch("/api/mapdb?export=1&md=" + encodeURIComponent(md)).then((r) => r.text()).then((t) => {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([t], { type: "application/json" }));
      a.download = "階の表_" + md.replace(/[\\/:*?"<>|@]/g, "_") + ".json"; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    });
  }
  if (e.target.closest("#mdbdel") && MDB.d && MDB.d.md) {
    const md = MDB.d.md;
    if (MDB.kill !== md) { MDB.kill = md; mdbPaint(); return; }
    MDB.kill = "";
    fetch("/api/mapdb", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ do: "forget", md }) })
      .then(() => { MDB.md = ""; mdbPoll(true); });
  }
});
