// fox-md-update Worker の試験(偽の R2・KV で動かす)。  node update-worker/test/worker.test.mjs
import worker from "../src/index.js";

let fails = 0;
function ok(cond, name) {
  console.log((cond ? "○ " : "× ") + name);
  if (!cond) fails++;
}

class FakeR2 {
  constructor() { this.m = new Map(); }
  put(k, data) { this.m.set(k, new TextEncoder().encode(data)); }
  async get(k) {
    const b = this.m.get(k);
    if (!b) return null;
    return { size: b.length, httpEtag: '"e"', body: new Blob([b]).stream(), text: async () => new TextDecoder().decode(b) };
  }
}
class FakeKV {
  constructor() { this.m = new Map(); this.writes = 0; }
  async getWithMetadata(k) { const e = this.m.get(k); return e ? { value: e.value, metadata: e.metadata } : { value: null, metadata: null }; }
  async put(k, value, opt = {}) { this.writes++; this.ttl = opt.expirationTtl; this.m.set(k, { value, metadata: opt.metadata }); }
  async list({ prefix, cursor }) {
    const keys = [...this.m.keys()].filter((k) => k.startsWith(prefix)).sort();
    const start = cursor ? parseInt(cursor, 10) : 0;
    const page = keys.slice(start, start + 2).map((name) => ({ name, metadata: this.m.get(name).metadata }));
    const done = start + 2 >= keys.length;
    return { keys: page, list_complete: done, cursor: done ? undefined : String(start + 2) };
  }
}

const env = { RELEASES: new FakeR2(), PINGS: new FakeKV(), ADMIN_TOKEN: "test-admin-token-xyz" };
const waits = [];
const ctx = { waitUntil: (p) => waits.push(p) };
const call = async (path, init = {}) => { const r = await worker.fetch(new Request("https://u.example" + path, init), env, ctx); await Promise.all(waits.splice(0)); return r; };

// 公開前
let r = await call("/latest.json");
ok(r.status === 404, "公開前の latest.json は 404");

const latest = {
  version: "2.58.114", date: "2026-12-09", notes: "・テスト", page: "https://github.com/foxnine101-ux/Fox_MD_Tracker/releases/tag/v2.58.114",
  asset: "Fox_MD_Tracker.exe", url: "/dl/2.58.114/Fox_MD_Tracker.exe", size: 5, sha256: "ab", sig_url: null,
  zip: { name: "Fox_MD_Tracker.zip", url: "/dl/2.58.114/Fox_MD_Tracker.zip", size: 3, sha256: "cd" },
};
env.RELEASES.put("latest.json", JSON.stringify(latest));
env.RELEASES.put("releases/2.58.114/Fox_MD_Tracker.exe", "MZabc");
env.RELEASES.put("releases/2.58.114/Fox_MD_Tracker.zip", "PK!");

r = await call("/latest.json");
let j = await r.json();
ok(r.status === 200 && j.version === "2.58.114", "latest.json が読める");
ok(j.url === "https://u.example/dl/2.58.114/Fox_MD_Tracker.exe", "exe の URL が絶対アドレスになる");
ok(j.zip.url === "https://u.example/dl/2.58.114/Fox_MD_Tracker.zip", "zip の URL も絶対アドレス");
ok(j.page.startsWith("https://github.com/"), "絶対アドレスの page はそのまま");
ok(j.sig_url === null, "署名なしは null のまま");
ok(env.PINGS.writes === 0, "番号が無ければ数えない");

r = await call("/dl/2.58.114/Fox_MD_Tracker.exe");
ok(r.status === 200 && (await r.text()) === "MZabc" && r.headers.get("Content-Length") === "5", "exe をダウンロードできる");
r = await call("/dl/2.58.114/Fox_MD_Tracker.zip", { method: "HEAD" });
ok(r.status === 200 && r.headers.get("Content-Type") === "application/zip", "HEAD で zip の情報");
ok((await call("/dl/2.58.114/nai.exe")).status === 404, "無いファイルは 404");
ok((await call("/dl/..%2F/latest.json")).status === 404, "変な版は 404");
ok((await call("/dl/2.58.114/a.txt")).status === 404, "exe・zip・sig 以外は 404");
ok((await call("/dl/2.58.114/%E0%A4%A.exe")).status === 404 && (await call("/dl/%zz/Fox_MD_Tracker.exe")).status === 404, "壊れた % は 500 でなく 404");
ok((await call("/latest.json", { method: "POST" })).status === 405, "書き込みの口は無い(POST は 405)");

// 台数
const id1 = "0123456789abcdef0123456789abcdef", id2 = "fedcba9876543210fedcba9876543210", id3 = "11111111111111111111111111111111";
await call(`/latest.json?id=${id1}&v=2.58.114`);
await call(`/latest.json?id=${id1}&v=2.58.114`);
ok(env.PINGS.writes === 1, "同じ日・同じ版は1回だけ書く");
ok(env.PINGS.ttl === 14 * 24 * 3600, "14日で消える");
await call(`/latest.json?id=${id1}&v=2.58.115`);
ok(env.PINGS.writes === 2, "版が変われば書き直す");
await call(`/latest.json?id=${id2}&v=2.58.114`);
await call(`/latest.json?id=${id3}&v=2.58.110`);
await call(`/latest.json?id=NOTHEX&v=2.58.114`);
await call(`/latest.json?id=${"2".repeat(32)}&v=<script>`);
ok(env.PINGS.writes === 4, "形の違う番号・版は数えない");

ok((await call("/admin/versions")).status === 401, "トークンなしは 401");
ok((await call("/admin/versions", { headers: { Authorization: "Bearer wrong" } })).status === 401, "違うトークンは 401");
r = await call("/admin/versions", { headers: { Authorization: "Bearer test-admin-token-xyz" } });
j = await r.json();
ok(r.status === 200 && j.total === 3, "台数の合計(ページをまたいで数える)");
ok(j.versions["2.58.115"] === 1 && j.versions["2.58.114"] === 1 && j.versions["2.58.110"] === 1, "版ごとの台数");
ok(Object.keys(j.versions)[0] === "2.58.115", "新しい版から並ぶ");
const env2 = { ...env, ADMIN_TOKEN: undefined };
ok((await worker.fetch(new Request("https://u.example/admin/versions"), env2, ctx)).status === 503, "トークン未設定なら 503");

r = await call("/");
const html = await r.text();
ok(r.status === 200 && html.includes("https://u.example/dl/2.58.114/Fox_MD_Tracker.zip") && html.includes("v2.58.114"), "ダウンロードページに最新 zip のリンク");
ok(!html.includes(".exe"), "ページは zip だけ");
ok((await call("/nothing")).status === 404, "ほかは 404");

console.log(fails ? `\n失敗 ${fails} 件` : "\n全部 OK");
process.exit(fails ? 1 : 0);
