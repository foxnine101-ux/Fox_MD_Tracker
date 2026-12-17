// fox-md-logs Worker の試験(偽の R2 で動かす)。  node log-worker/test/worker.test.mjs
import worker, { MAX_BYTES, PER_IP_HOUR, PER_DAY } from "../src/index.js";

let fails = 0;
const ok = (c, n) => { console.log((c ? "○ " : "× ") + n); if (!c) fails++; };

class FakeR2 {
  constructor() { this.m = new Map(); }
  async put(k, v, opt = {}) { this.m.set(k, { v: new Uint8Array(v), opt }); }
  async list({ prefix, cursor, limit = 1000 }) {
    const keys = [...this.m.keys()].filter((k) => k.startsWith(prefix)).sort();
    const s = cursor ? +cursor : 0;
    return { objects: keys.slice(s, s + limit).map((key) => ({ key })), truncated: s + limit < keys.length, cursor: String(s + limit) };
  }
}
const zip = (n = 200) => { const b = new Uint8Array(n); b.set([0x50, 0x4b, 0x03, 0x04]); return b; };
const mk = () => ({ LOGS: new FakeR2() });
const post = (env, body, h = {}, ip = "203.0.113.5") => worker.fetch(new Request("https://l.example/upload", {
  method: "POST", body, headers: { "content-type": "application/zip", "content-length": String(body.length), "cf-connecting-ip": ip, "x-fox-ver": "2.58.125", ...h } }), env);

let env = mk();
let r = await post(env, zip());
let j = await r.json();
ok(r.status === 200 && j.ok && /^\d{4}-\d\d-\d\d\/\d{6}-[0-9a-f]{8}\.zip$/.test(j.id), "zip を置ける");
const keys = [...env.LOGS.m.keys()];
const logKey = keys.find((k) => k.startsWith("logs/"));
ok(logKey && env.LOGS.m.get(logKey).opt.customMetadata.ver === "2.58.125", "版だけ印に残す");
ok(!keys.some((k) => k.includes("203.0.113.5")), "IP は生で残さない");
ok(!JSON.stringify([...env.LOGS.m.values()].map((e) => e.opt)).includes("203.0.113"), "印にも IP が無い");

r = await post(env, new Uint8Array(200).fill(65));
ok(r.status === 400, "zip でない中身は断る");
r = await post(env, zip(), { "content-type": "text/plain" });
ok(r.status === 415, "zip 以外の種類は断る");
r = await post(env, zip(MAX_BYTES + 1), {}, "198.51.100.1");
ok(r.status === 413, "5MB 超は断る(Content-Length)");
r = await post(env, zip(), { "x-fox-ver": "<script>" }, "198.51.100.2");
j = await r.json();
ok([...env.LOGS.m.values()].every((e) => !e.opt.customMetadata || !e.opt.customMetadata.ver.includes("<")), "版の印は数字だけ");
r = await worker.fetch(new Request("https://l.example/upload"), env);
ok(r.status === 405, "GET は断る");
r = await worker.fetch(new Request("https://l.example/x"), env);
ok(r.status === 404, "知らない道は 404");

// 同じ相手から1時間に3回まで
env = mk();
const st = [];
for (let i = 0; i < PER_IP_HOUR + 1; i++) st.push((await post(env, zip(), {}, "192.0.2.9")).status);
ok(st.slice(0, PER_IP_HOUR).every((s) => s === 200) && st[PER_IP_HOUR] === 429, "同じ相手は1時間に3回まで");
r = await post(env, zip(), {}, "192.0.2.10");
ok(r.status === 200, "別の相手は送れる");

// 1日の全体の上限
env = mk();
const day = new Date().toISOString().slice(0, 10);
for (let i = 0; i < PER_DAY; i++) env.LOGS.m.set(`logs/${day}/x${String(i).padStart(4, "0")}.zip`, { v: new Uint8Array(1), opt: {} });
r = await post(env, zip(), {}, "192.0.2.77");
ok(r.status === 429, "1日の全体の上限で断る");

// Content-Length が嘘でも、読む量を5MBで止める
env = mk();
const big = new Uint8Array(MAX_BYTES + 10); big.set([0x50, 0x4b, 0x03, 0x04]);
r = await worker.fetch(new Request("https://l.example/upload", { method: "POST", body: big, headers: { "content-type": "application/zip", "content-length": "1000", "cf-connecting-ip": "192.0.2.50" } }), env).catch(() => null);
ok(!r || r.status === 413 || r.status === 400, "長さを偽っても大きいものは置かない");
ok(![...env.LOGS.m.keys()].some((k) => k.startsWith("logs/")), "置かれていない");

console.log(fails ? `\n不合格 ${fails} 件` : "\n全部 OK");
process.exit(fails ? 1 : 0);
