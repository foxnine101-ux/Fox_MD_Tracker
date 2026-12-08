"use strict";
// ===== 現在位置(試験): 通信から読んだ自分の「マップ名と座標」を、公式のマップ画像の上にリアルタイムで出す =====
// 深淵の古城(王城ティアマト)・星座の塔・幻影・ファロスのように、細かく別のマップに分かれている場所の「いまここ」用の試験画面。
// 座標は通信(0087/0088/0091/0092 など)から取った正確な値。古城の現在地ツール(abyss-castle/tools/locator = 画面の座標を読む)と並べて精度を測る用に、記録(CSV)も出せる。
// 位置の画像上の置き方は「画像がマップ全体(横×縦マス)を写している・上が北(y が大きいほう)」という仮定(未確認 → 画面に出す)。
// 外には何も送らない。公式サイトからの画像の取り込みは、押したときだけ(マップ読み込みと同じしくみ)。
const LP = { timer: 0, cur: null, file: "", img: "", imgFor: "", seen: {}, trail: [], rec: false, log: [], last: "", busy: false, msg: "", wait: 0, tImg: 0, files: [] };
const LP_TRAIL = 300, LP_LOG = 5000;
const lpJson = (u, body) => fetch(u, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined).then((r) => r.json());

function renderLivePos() {
  if ($("#lp")) { lpStart(); return; }          // 作ってあるときは作り直さない(画像・記録が消えないように)
  $("#view").innerHTML = `<div id="lp"><h2>現在位置（試験）</h2>
    <p class="hint">ゲームの通信から読んだ、自分のいるマップと座標を、この PC の地図データから描いた「通れる所の図」（無ければ公式のマップ画像）の上に出します（1秒ごと）。通信は読むだけで、ゲームには何もしません。
    通れる所の図はマス目どおりに描くので、位置はずれません。公式画像を使うときだけ「画像がマップ全体を写していて、上が北」と仮定しています（未確認）。</p>
    <div class="panel" style="padding:10px"><div id="lpinfo" class="muted">位置を調べています…</div>
      <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:8px;align-items:center">
        <button id="lprec" class="ghost">● 記録を始める</button><button id="lpcsv" class="ghost">CSV で保存</button><button id="lpclr" class="ghost">記録を消す</button>
        <span id="lpn" class="muted"></span></div></div>
    ${mdbBox()}
    <div id="lpmap" style="margin-top:10px"></div></div>`;
  $("#lp").onclick = (e) => {
    if (e.target.closest("#lprec")) { LP.rec = !LP.rec; lpRecBtn(); return; }
    if (e.target.closest("#lpclr")) { LP.log = []; LP.trail = []; lpPaint(true); return; }
    if (e.target.closest("#lpcsv")) return lpCsv();
    if (e.target.closest("#lpload") && LP.file) { LP.msg = "読み込みを頼んでいます…"; lpJson("/api/map", { file: LP.file }).then((r) => { LP.msg = r.started === false ? "いま別のマップを読み込み中です" : "読み込みを始めました。数十秒かかります"; LP.wait = 1; LP.imgFor = ""; }).catch(() => { LP.msg = "読み込みを頼めませんでした（公式サイトからの取得がオフかもしれません。被ダメタブで入れられます）"; }); return; }
    const b = e.target.closest("[data-lpf]"); if (b) { LP.file = b.dataset.lpf; LP.imgFor = ""; lpPaint(true); }
  };
  lpRecBtn(); lpStart();
}
function lpRecBtn() { const b = $("#lprec"); if (b) b.textContent = LP.rec ? "■ 記録を止める" : "● 記録を始める"; }
let LP_GEN = 0;
function lpStart() { clearTimeout(LP.timer); const g = ++LP_GEN; lpTick(g); }
async function lpTick(g) {
  clearTimeout(LP.timer);
  if (g !== LP_GEN || TAB !== "livepos" || !$("#lp")) return;
  if (!document.hidden && !LP.busy) {
    LP.busy = true;
    try { await lpPoll(); } catch (e) { /* 通信できなければ前のまま */ } finally { LP.busy = false; }
    mdbPoll();                                    // 階の表(34_mapdb.js)は3秒に1回
  }
  if (g === LP_GEN) LP.timer = setTimeout(() => lpTick(g), 1000);
}
async function lpPoll() {
  const p = await lpJson("/api/pos");
  const prev = LP.cur;
  LP.cur = p && p.map ? p : null;
  if (!LP.cur) { lpPaint(true); return; }
  const mapChanged = !prev || prev.map !== p.map;
  if (mapChanged) { LP.trail = []; LP.imgFor = ""; LP.file = ""; LP.msg = ""; LP.wait = 0; }
  const key = p.map + "|" + p.x + "|" + p.y;
  if (key !== LP.last) {
    LP.last = key;
    LP.trail.push([p.x, p.y]); if (LP.trail.length > LP_TRAIL) LP.trail.shift();
    const s = LP.seen[p.map] = LP.seen[p.map] || [0, 0]; s[0] = Math.max(s[0], p.x); s[1] = Math.max(s[1], p.y);
    if (LP.rec) { LP.log.push([Math.floor(Date.now() / 1000), p.char, p.map, p.md || "", p.x, p.y, p.moving ? 1 : 0]); if (LP.log.length > LP_LOG) LP.log.shift(); }
  }
  if (LP.imgFor !== p.map || (LP.wait && !LP.img && Date.now() - (LP.tImg || 0) > 4000)) await lpFindImage(p);          // マップが変わったときだけ、公式のマップ画像を探す(取り込みずみのものだけ。サイトには聞かない)
  lpPaint(mapChanged);
}
async function lpFindImage(p) {
  LP.imgFor = p.map; LP.img = ""; LP.tImg = Date.now(); LP.grid = null;
  LP.grid = await lpJson("/api/mapgrid?map=" + encodeURIComponent(p.map)).catch(() => null);
  if (LP.grid && !LP.grid.w) LP.grid = null;
  const c = await lpJson("/api/mapcur").catch(() => null);
  if (!c || c.off) return;
  const files = c.files || [];
  if (!LP.file) LP.file = files.length === 1 ? files[0][0] : "";
  LP.files = files;
  if (LP.file) {
    const d = await lpJson("/api/map?file=" + encodeURIComponent(LP.file)).catch(() => null);
    if (d && d.map && d.map.img) { LP.img = d.map.img; LP.wait = 0; LP.msg = ""; }
    else if (d && d.job && d.job.file === LP.file && d.job.state === "error") { LP.msg = d.job.msg || "読み込めませんでした"; LP.wait = 0; }
  }
}
function lpSize(p) {
  if (LP.grid && LP.grid.w) return { w: LP.grid.w, h: LP.grid.h, known: true };
  if (p.size && p.size[0] && p.size[1]) return { w: p.size[0], h: p.size[1], known: true };
  const s = LP.seen[p.map] || [0, 0], m = Math.max(s[0], s[1], 50) + 10;       // 大きさが分からないとき: 通ったところから推定(正方形)
  return { w: m, h: m, known: false };
}
function lpPaint(force) {
  const info = $("#lpinfo"), mp = $("#lpmap"); if (!info || !mp) return;
  const p = LP.cur;
  $("#lpn") && ($("#lpn").textContent = `記録 ${LP.log.length} 件`);
  if (!p) { info.textContent = "まだ位置が分かりません（ROにログインしてマップを移動すると出ます）"; mp.innerHTML = ""; return; }
  const sz = lpSize(p);
  const ledger = p.ledger ? ` <b>${esc(p.ledger)}</b>` : "";
  info.innerHTML = `<b>${esc(cn(p.char))}</b>${p.live ? "" : ` <span class="muted">（最後にいた場所）</span>`} <span class="tag">${esc(p.map)}</span>${ledger}${p.md ? ` <span class="muted">${esc(p.md)}</span>` : ""}　座標 <b style="font-size:18px">${p.x}, ${p.y}</b>${p.moving ? " <span class=\"muted\">（移動中・行き先）</span>" : ""}　<span class="muted">マップの大きさ ${sz.w}×${sz.h}${sz.known ? "" : "（不明・通った所から推定）"}</span>`;
  // 画像の枠は、マップが変わったとき・画像が決まったときだけ作り直す(点だけ動かす)
  const sig = [p.map, LP.img, !!LP.grid, LP.file, sz.w, sz.h, (LP.files || []).length].join("|");
  if (force || mp.dataset.sig !== sig) {
    mp.dataset.sig = sig;
    const cand = (LP.files || []).length > 1 && !LP.file ? `<div>公式のマップの候補: ${(LP.files || []).map(([f, n]) => `<button class="ghost" data-lpf="${esc(f)}">${esc(n)}</button>`).join(" ")}</div>` : "";
    const none = LP.img || LP.grid ? "" : `<div class="muted" style="margin:6px 0">${esc(LP.msg || "このマップの画像は、まだ取り込んでいません。")} ${LP.file ? `<button id="lpload" class="ghost">公式サイトから読み込む</button>` : ""}</div>${cand}`;
    mp.innerHTML = `${none}<div id="lpbox" style="position:relative;display:inline-block;max-width:min(640px,100%);background:#0003;border-radius:6px;line-height:0">
      ${LP.grid ? `<canvas id="lpcv" width="${sz.w}" height="${sz.h}" style="width:640px;max-width:100%;height:auto;border-radius:6px;display:block;image-rendering:pixelated"></canvas>` : LP.img ? `<img src="/mapimg/${encodeURIComponent(LP.img)}" alt="" style="max-width:100%;height:auto;width:640px;border-radius:6px;display:block">` : `<div style="width:520px;max-width:100%;aspect-ratio:${sz.w}/${sz.h}"></div>`}
      <svg id="lpsvg" viewBox="0 0 ${sz.w} ${sz.h}" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none"><polyline id="lptr" fill="none" stroke="#ffd54a" stroke-width="${Math.max(sz.w, sz.h) / 250}" stroke-opacity=".7"/><circle id="lpdot" r="${Math.max(sz.w, sz.h) / 90}" fill="#ff3b30" stroke="#fff" stroke-width="${Math.max(sz.w, sz.h) / 400}"/></svg></div>`;
  }
  if (LP.grid && (force || mp.dataset.cv !== sig)) { mp.dataset.cv = sig; lpDrawGrid(); }
  const tr = $("#lptr"), dot = $("#lpdot"); if (!tr || !dot) return;
  const pl = !LP.grid && LP.img ? lpPlace(sz) : null;             // 公式画像: 置き方を歩いた所から自動で選ぶ
  const svg = $("#lpsvg");
  if (pl) {
    const vb = `0 0 ${pl.W} ${pl.H}`; if (svg.getAttribute("viewBox") !== vb) svg.setAttribute("viewBox", vb);
    const at = (x, y) => pl.xy(x + 0.5, y + 0.5);
    tr.setAttribute("points", LP.trail.map(([x, y]) => at(x, y).join(",")).join(" "));
    const [cx, cy] = at(p.x, p.y); dot.setAttribute("cx", cx); dot.setAttribute("cy", cy);
    const k = Math.max(pl.W, pl.H); tr.setAttribute("stroke-width", k / 250); dot.setAttribute("r", k / 90); dot.setAttribute("stroke-width", k / 400);
    info.insertAdjacentHTML("beforeend", `<div class="muted" style="margin-top:4px" title="画像の上で、歩いたマスが通れる所(背景でない色)に乗った割合。多いほうの置き方を使います">画像の置き方: ${pl.label}</div>`);
    return;
  }
  const vb0 = `0 0 ${sz.w} ${sz.h}`; if (svg && svg.getAttribute("viewBox") !== vb0) svg.setAttribute("viewBox", vb0);
  const Y = (y) => sz.h - y;               // 上が北(y が大きいほう)
  tr.setAttribute("points", LP.trail.map(([x, y]) => `${x + 0.5},${Y(y) - 0.5}`).join(" "));
  dot.setAttribute("cx", p.x + 0.5); dot.setAttribute("cy", Y(p.y) - 0.5);
}
// ---- 公式のマップ画像の「どのピクセルが何マス目か」 ----
// マップはマス目(横 w × 縦 h)。画像の大きさ W×H が分かれば、置き方は2通りの計算だけで決まる:
//   引き伸ばし: 画像全体 = マップ全体(px = x/w×W、py = (h−y)/h×H)
//   ミニマップ式: 長いほうの辺に合わせて縮め、短いほうは真ん中に寄せる(RO のミニマップの描き方。max = max(w,h)、px = ((max−w)/2 + x)×W/max、py = ((max−h)/2 + h − y)×H/max)
// どちらかは、歩いたマス(必ず通れる所)が画像の「背景でない色」に何割乗るかで自動で選ぶ(30マス以上歩いてから。それまでは引き伸ばしで仮置き)。
const LPI = { src: "", W: 0, H: 0, px: null, bg: null, busy: false };
function lpImgData() {
  if (LPI.src === LP.img || LPI.busy) return;
  LPI.busy = true; const src = LP.img; const im = new Image();
  im.onload = () => {
    try {
      const cv = document.createElement("canvas"); cv.width = im.naturalWidth; cv.height = im.naturalHeight;
      const ctx = cv.getContext("2d"); ctx.drawImage(im, 0, 0);
      LPI.px = ctx.getImageData(0, 0, cv.width, cv.height).data; LPI.W = cv.width; LPI.H = cv.height;
      const c = (x, y) => { const o = (y * LPI.W + x) * 4; return [LPI.px[o], LPI.px[o + 1], LPI.px[o + 2], LPI.px[o + 3]]; };
      LPI.bg = c(0, 0);                                          // 左上の隅の色 = 背景(外側)とみなす
    } catch (e) { LPI.px = null; LPI.W = im.naturalWidth; LPI.H = im.naturalHeight; }
    LPI.src = src; LPI.busy = false; lpPaint(true);
  };
  im.onerror = () => { LPI.src = src; LPI.busy = false; LPI.W = 0; };
  im.src = "/mapimg/" + encodeURIComponent(src);
}
function lpPlaceFns(w, h, W, H) {
  const m = Math.max(w, h);
  return {
    stretch: (x, y) => [x / w * W, (h - y) / h * H],
    mini: (x, y) => [((m - w) / 2 + x) * W / m, ((m - h) / 2 + h - y) * H / m],
  };
}
function lpPlace(sz) {
  if (LPI.src !== LP.img) { lpImgData(); return null; }
  if (!LPI.W || !LPI.H || !sz.known) return null;
  const F = lpPlaceFns(sz.w, sz.h, LPI.W, LPI.H);
  const pts = [...new Set(LP.trail.map(([x, y]) => x + "," + y))].map((k) => k.split(",").map(Number));
  const score = {};
  if (LPI.px && pts.length >= 30) {
    const bg = LPI.bg;
    for (const k of Object.keys(F)) {
      let on = 0;
      for (const [x, y] of pts) {
        const [px, py] = F[k](x + 0.5, y + 0.5), ix = Math.floor(px), iy = Math.floor(py);
        if (ix < 0 || iy < 0 || ix >= LPI.W || iy >= LPI.H) continue;
        const o = (iy * LPI.W + ix) * 4, d = Math.abs(LPI.px[o] - bg[0]) + Math.abs(LPI.px[o + 1] - bg[1]) + Math.abs(LPI.px[o + 2] - bg[2]) + Math.abs(LPI.px[o + 3] - bg[3]);
        if (d > 40) on++;
      }
      score[k] = on / pts.length;
    }
  }
  const sure = score.stretch !== undefined && Math.abs(score.stretch - score.mini) >= 0.1;
  const mode = sure ? (score.mini > score.stretch ? "mini" : "stretch") : "stretch";
  const name = { stretch: "画像全体に引き伸ばし", mini: "ミニマップ式（長い辺に合わせて中央寄せ）" };
  const label = sz.w === sz.h ? "正方形のマップなので、どちらの置き方でも同じ" :
    score.stretch === undefined ? `${name.stretch}（仮。歩いたマスが30を超えたら自動で確かめます・いま ${pts.length}）` :
      `${name[mode]}${sure ? "" : "（差が小さいので仮）"}　通れる所に乗った割合: 引き伸ばし ${Math.round(score.stretch * 100)}%・ミニマップ式 ${Math.round(score.mini * 100)}%`;
  return { W: LPI.W, H: LPI.H, xy: F[mode], label, mode };
}
function lpCsv() {
  if (!LP.log.length) { alert("記録がありません。「記録を始める」を押してから動いてください。"); return; }
  const csv = "﻿t,char,map,md,x,y,moving\n" + LP.log.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(",")).join("\n");
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  a.download = "座標記録_" + new Date().toISOString().slice(0, 19).replace(/[:T]/g, "") + ".csv"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
// この PC の .gat から作った「通れる所の図」を canvas に描く(通れる = 明るい・通れない = 暗い。上が北)
function lpDrawGrid() {
  const g = LP.grid, cv = $("#lpcv"); if (!g || !cv) return;
  const ctx = cv.getContext("2d"), im = ctx.createImageData(g.w, g.h), d = im.data;
  let i = 0, ok = false;
  for (const n of g.rle) {
    for (let k = 0; k < n; k++, i++) {
      const x = i % g.w, y = Math.floor(i / g.w), o = ((g.h - 1 - y) * g.w + x) * 4;        // y=0 が南 → 画像では下
      d[o] = ok ? 214 : 28; d[o + 1] = ok ? 222 : 32; d[o + 2] = ok ? 232 : 40; d[o + 3] = 255;
    }
    ok = !ok;
  }
  ctx.putImageData(im, 0, 0);
}
