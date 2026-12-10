// Fox_MD_Tracker の配布と自動更新(Worker「fox-md-update」)
//
//   GET /latest.json         最新版の情報(アプリの updater.py が読む)。?id=<ランダムな32文字>&v=<いまの版> が付いていれば台数を数える
//   GET /dl/<版>/<ファイル>  R2 の exe・zip・.sig を渡す
//   GET /                    メンバー向けの小さいダウンロードページ(最新 zip のリンクだけ)
//   GET /admin/versions      直近14日に確認しに来た版ごとの台数(Authorization: Bearer <ADMIN_TOKEN> が必要)
//
// 書き込みの口は無い。アップロードは開発者の PC の wrangler から R2 へ直接(tools/r2_publish.py)。
// R2 の中:  latest.json  /  releases/<版>/<ファイル>
// KV の中:  p:<番号> = ""(metadata {v: 版, d: "YYYY-MM-DD"})。14日で消える。PC 名・利用キー・IP は残さない

const KEEP_SEC = 14 * 24 * 3600;
const VER_RE = /^\d+\.\d+\.\d+$/;
const FILE_RE = /^[A-Za-z0-9_.-]+\.(exe|zip|sig)$/;
const ID_RE = /^[0-9a-f]{32}$/;
const PING_VER_RE = /^\d{1,4}(\.\d{1,5}){0,3}$/;

const TYPES = { exe: "application/vnd.microsoft.portable-executable", zip: "application/zip", sig: "application/json" };
const BASE_HEADERS = { "X-Robots-Tag": "noindex, nofollow", "X-Content-Type-Options": "nosniff" };

function json(obj, status = 200, extra = {}) {
  return new Response(JSON.stringify(obj, null, 1), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...BASE_HEADERS, ...extra },
  });
}

function text(body, status = 200, type = "text/plain; charset=utf-8", extra = {}) {
  return new Response(body, { status, headers: { "Content-Type": type, ...BASE_HEADERS, ...extra } });
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// latest.json の中の「/dl/…」を、いま来たアドレスからの絶対アドレスにする(独自ドメインに移っても中身を書きかえなくてよい)
function absolutize(info, origin) {
  const fix = (u) => (typeof u === "string" && u.startsWith("/") ? origin + u : u);
  const out = { ...info };
  for (const k of ["url", "sig_url", "page"]) if (k in out) out[k] = fix(out[k]);
  if (out.zip && typeof out.zip === "object") out.zip = { ...out.zip, url: fix(out.zip.url), sig_url: fix(out.zip.sig_url) };
  return out;
}

async function readLatest(env) {
  const obj = await env.RELEASES.get("latest.json");
  if (!obj) return null;
  try {
    return JSON.parse(await obj.text());
  } catch {
    return null;
  }
}

function today() {
  return new Date().toISOString().slice(0, 10);
}

// 台数の記録: 同じ番号・同じ版なら1日に1回だけ書く(KV の書き込みを減らす)。書くたびに14日の期限がのびる
async function recordPing(env, id, v) {
  const key = "p:" + id;
  const d = today();
  const cur = await env.PINGS.getWithMetadata(key);
  const m = cur && cur.metadata;
  if (m && m.v === v && m.d === d) return false;
  await env.PINGS.put(key, "", { expirationTtl: KEEP_SEC, metadata: { v, d } });
  return true;
}

async function sameSecret(a, b) {
  // 長さの違いや途中までの一致が時間に出ないよう、ハッシュどうしを比べる
  const enc = new TextEncoder();
  const [ha, hb] = await Promise.all([crypto.subtle.digest("SHA-256", enc.encode(a)), crypto.subtle.digest("SHA-256", enc.encode(b))]);
  const x = new Uint8Array(ha), y = new Uint8Array(hb);
  let diff = 0;
  for (let i = 0; i < x.length; i++) diff |= x[i] ^ y[i];
  return diff === 0;
}

async function adminVersions(request, env) {
  if (!env.ADMIN_TOKEN) return json({ error: "管理用トークンが設定されていません" }, 503);
  const auth = request.headers.get("Authorization") || "";
  const m = auth.match(/^Bearer\s+(\S+)$/);
  if (!m || !(await sameSecret(m[1], env.ADMIN_TOKEN))) return json({ error: "unauthorized" }, 401, { "WWW-Authenticate": "Bearer" });
  const versions = {};
  const days = {};
  let total = 0;
  let cursor;
  do {
    const page = await env.PINGS.list({ prefix: "p:", cursor });
    for (const k of page.keys) {
      const md = k.metadata || {};
      const v = md.v || "?";
      versions[v] = (versions[v] || 0) + 1;
      if (md.d) days[md.d] = (days[md.d] || 0) + 1;
      total++;
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  const sorted = Object.fromEntries(Object.entries(versions).sort((a, b) => cmpVer(b[0], a[0])));
  const lastSeen = Object.fromEntries(Object.entries(days).sort((a, b) => (a[0] < b[0] ? 1 : -1)));
  return json({ days: 14, total, versions: sorted, last_seen_by_day: lastSeen, generated: new Date().toISOString() });
}

function cmpVer(a, b) {
  const pa = String(a).split(".").map((n) => parseInt(n, 10) || 0);
  const pb = String(b).split(".").map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const d = (pa[i] || 0) - (pb[i] || 0);
    if (d) return d;
  }
  return 0;
}

async function download(request, env, ver, file) {
  if (!VER_RE.test(ver) || !FILE_RE.test(file)) return text("not found", 404);
  const obj = await env.RELEASES.get(`releases/${ver}/${file}`);
  if (!obj) return text("not found", 404);
  const ext = file.split(".").pop();
  const headers = {
    "Content-Type": TYPES[ext] || "application/octet-stream",
    "Content-Length": String(obj.size),
    "Content-Disposition": `attachment; filename="${file}"`,
    "Cache-Control": "public, max-age=86400, immutable",
    ETag: obj.httpEtag,
    ...BASE_HEADERS,
  };
  return new Response(request.method === "HEAD" ? null : obj.body, { status: 200, headers });
}

function fmtSize(n) {
  if (!n) return "";
  return (n / 1024 / 1024).toFixed(1) + " MB";
}

async function page(env, origin) {
  const info = await readLatest(env);
  const z = info && info.zip ? absolutize(info, origin).zip : null;
  const body = z && z.url
    ? `<p class="v">最新版 v${esc(info.version)}${info.date ? `(${esc(info.date)})` : ""}</p>
<p><a class="btn" href="${esc(z.url)}">${esc(z.name || "Fox_MD_Tracker.zip")} をダウンロード</a> <span class="s">${esc(fmtSize(z.size))}</span></p>
${z.sha256 ? `<p class="h">SHA-256: <code>${esc(z.sha256)}</code></p>` : ""}
<p>zip を開いて、中の「はじめに.txt」を読んでください。入れたあとはアプリが自動で新しい版を知らせます。</p>`
    : `<p>いまダウンロードできる版はありません。</p>`;
  const html = `<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>Fox_MD_Tracker ダウンロード</title>
<style>body{font-family:system-ui,sans-serif;max-width:40em;margin:2em auto;padding:0 1em;line-height:1.7;color:#222}
.btn{display:inline-block;padding:.6em 1.2em;background:#2563eb;color:#fff;border-radius:6px;text-decoration:none}
.s,.h{color:#666;font-size:.9em}code{word-break:break-all}</style></head>
<body><h1>Fox_MD_Tracker</h1>${body}</body></html>`;
  return text(html, 200, "text/html; charset=utf-8", { "Cache-Control": "no-cache" });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;
    if (request.method !== "GET" && request.method !== "HEAD") return text("method not allowed", 405, undefined, { Allow: "GET, HEAD" });

    if (path === "/latest.json") {
      const id = url.searchParams.get("id") || "";
      const v = url.searchParams.get("v") || "";
      if (ID_RE.test(id) && PING_VER_RE.test(v)) ctx.waitUntil(recordPing(env, id, v).catch(() => {}));
      const info = await readLatest(env);
      if (!info) return json({ error: "まだ公開された版がありません" }, 404);
      return json(absolutize(info, url.origin), 200, { "Cache-Control": "no-cache" });
    }
    const m = path.match(/^\/dl\/([^/]+)\/([^/]+)$/);
    if (m) {
      let ver, file;
      try {
        ver = decodeURIComponent(m[1]);
        file = decodeURIComponent(m[2]);
      } catch {
        return text("not found", 404); // 「%zz」のような壊れた % は 500 にせず 404
      }
      return download(request, env, ver, file);
    }
    if (path === "/") return page(env, url.origin);
    if (path === "/admin/versions") return adminVersions(request, env);
    if (path === "/robots.txt") return text("User-agent: *\nDisallow: /\n");
    return text("not found", 404);
  },
};

export { absolutize, cmpVer, recordPing };
