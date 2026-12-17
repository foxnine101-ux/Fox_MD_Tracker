// Fox_MD_Tracker の「ログ送信」の受け口(Worker「fox-md-logs」)
//
//   POST /upload   トラッカーが個人情報を抜いて作った zip をそのまま R2 に置く。合言葉は無い(信用できる人にだけ配っている前提)。
//   GET  /         動いているかの確認だけ(中身は返さない)
//
// 読み出しの口は無い(Fox が自分の PC の wrangler で R2 から取る)。Worker は書くだけ。
// R2 の中:  logs/<YYYY-MM-DD>/<HHMMSS>-<ランダム8文字>.zip(customMetadata: ver・at)/ rl/<日付>/<IP のハッシュ>/<番号>(回数制限の印。空のファイル)
// 守り: 1通 5MB まで・zip だけ(先頭の印を確かめる)・同じ相手から1時間に3回まで・全体で1日100通まで。
//       IP は生では残さない(ハッシュにした印だけ。1日で消す設定をおすすめ)。名前・合言葉・鍵は持たない。
// 中身の個人情報の除去は送る前にトラッカー側でやる(moblog でなく logsend_core.py)。ここでは中身を読まない。

export const MAX_BYTES = 5 * 1024 * 1024;
export const PER_IP_HOUR = 3;
export const PER_DAY = 100;
const VER_RE = /^\d{1,4}(\.\d{1,5}){0,3}$/;
const BASE = { "X-Robots-Tag": "noindex, nofollow", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store" };

const json = (obj, status = 200, extra = {}) =>
  new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json; charset=utf-8", ...BASE, ...extra } });

async function hashIp(ip, salt) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(salt + "|" + ip));
  return [...new Uint8Array(buf)].slice(0, 8).map((b) => b.toString(16).padStart(2, "0")).join("");
}

// 本文を最大 MAX_BYTES まで読む(Content-Length が嘘でも、超えたらそこで止める)
async function readLimited(request) {
  const chunks = [];
  let n = 0;
  const reader = request.body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    n += value.length;
    if (n > MAX_BYTES) { try { await reader.cancel(); } catch {} return null; }
    chunks.push(value);
  }
  const out = new Uint8Array(n);
  let o = 0;
  for (const c of chunks) { out.set(c, o); o += c.length; }
  return out;
}

async function countPrefix(bucket, prefix, cap) {
  let n = 0, cursor;
  do {
    const page = await bucket.list({ prefix, cursor, limit: 1000 });
    n += page.objects.length;
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor && n < cap);
  return n;
}

async function upload(request, env) {
  if (request.method !== "POST") return json({ error: "POST only" }, 405, { Allow: "POST" });
  if ((request.headers.get("content-type") || "").split(";")[0].trim() !== "application/zip") return json({ error: "zip だけ受け付けます" }, 415);
  const len = Number(request.headers.get("content-length") || 0);
  if (!len) return json({ error: "大きさがわかりません" }, 411);
  if (len > MAX_BYTES) return json({ error: "大きすぎます(5MB まで)" }, 413);
  if (!request.body) return json({ error: "中身がありません" }, 400);

  const now = new Date();
  const day = now.toISOString().slice(0, 10);
  const hour = now.toISOString().slice(0, 13);
  const ip = request.headers.get("cf-connecting-ip") || "unknown";
  const ih = await hashIp(ip, (env.HASH_SALT || "fox-md-logs") + "|" + day);

  if ((await countPrefix(env.LOGS, `logs/${day}/`, PER_DAY)) >= PER_DAY) return json({ error: "今日は受け付けた数がいっぱいです。明日また送ってください" }, 429, { "Retry-After": "3600" });
  if ((await countPrefix(env.LOGS, `rl/${hour}/${ih}/`, PER_IP_HOUR)) >= PER_IP_HOUR) return json({ error: "続けて送れません。1時間あけてください" }, 429, { "Retry-After": "3600" });

  const body = await readLimited(request);
  if (!body) return json({ error: "大きすぎます(5MB まで)" }, 413);
  if (body.length < 30 || body[0] !== 0x50 || body[1] !== 0x4b || body[2] !== 0x03 || body[3] !== 0x04) return json({ error: "zip ではありません" }, 400);

  const rand = [...crypto.getRandomValues(new Uint8Array(4))].map((b) => b.toString(16).padStart(2, "0")).join("");
  const key = `logs/${day}/${now.toISOString().slice(11, 19).replace(/:/g, "")}-${rand}.zip`;
  const ver = request.headers.get("x-fox-ver") || "";
  await env.LOGS.put(key, body, {
    httpMetadata: { contentType: "application/zip" },
    customMetadata: { ver: VER_RE.test(ver) ? ver : "", at: now.toISOString() },
  });
  await env.LOGS.put(`rl/${hour}/${ih}/${rand}`, new Uint8Array(0));
  return json({ ok: true, id: key.slice(5), bytes: body.length });
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path === "/upload") return upload(request, env);
    if (path === "/") return new Response("fox-md-logs", { headers: { "Content-Type": "text/plain; charset=utf-8", ...BASE } });
    if (path === "/robots.txt") return new Response("User-agent: *\nDisallow: /\n", { headers: { "Content-Type": "text/plain" } });
    return json({ error: "not found" }, 404);
  },
};
