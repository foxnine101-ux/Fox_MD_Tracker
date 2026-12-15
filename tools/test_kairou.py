"""回廊タブの参加予定(kairou_core)の試験。 python tools/test_kairou.py (通信はしない。一時フォルダにだけ書く)

- 住所・サーバーIDの確かめ / 合言葉を画面に返さない / 空の合言葉は前のまま / 住所が変わったら前の受け取り分を捨てる
- 取りにいく: 成功・401・404・つながらない(urlopen を差しかえる)/ 5分以内は取り直さない / 合言葉を Authorization にだけ付ける
- 画面の JavaScript(web/35_kairou.js)の週のくぎり(火曜12:00)・日のくぎり(05:00)・攻城戦の次の回を node で確かめる
"""
import io, json, os, subprocess, sys, tempfile, urllib.error
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import kairou_core  # noqa: E402
import md_core  # noqa: E402

fails = []


def check(label, ok):
    print(("OK  " if ok else "NG  ") + label)
    if not ok:
        fails.append(label)


T = tempfile.mkdtemp(prefix="kairou_")
P = os.path.join(T, "回廊の連携.json")
k = kairou_core.Kairou(P)
check("はじめは未設定", not k.view()["ready"])
for bad in ("http://x.workers.dev", "https://user:pw@x.dev", "https://x.dev/?a=1", "ftp://x"):
    try:
        k.configure(url=bad)
        check("だめな住所を断る " + bad, False)
    except ValueError:
        check("だめな住所を断る " + bad, True)
try:
    k.configure(guild="abc")
    check("数字でないサーバーIDを断る", False)
except ValueError:
    check("数字でないサーバーIDを断る", True)
k.configure(url="https://md-bot.example.workers.dev/", token="tok-123", guild="503270453981216769")
v = k.view()
check("住所の最後の / を外す", v["url"] == "https://md-bot.example.workers.dev")
check("設定ずみ", v["ready"] and v["token"] is True)
check("画面に合言葉を返さない", "tok-123" not in json.dumps(v))
for badt in ("あいう", "a b"):
    try:
        k.configure(token=badt)
        check("半角でない・空白入りの合言葉を断る " + badt, False)
    except ValueError:
        check("半角でない・空白入りの合言葉を断る " + badt, True)
k.configure(url=v["url"], token="", guild=v["guild"])
check("空の合言葉は前のまま", k.d["token"] == "tok-123")

seen = {}
DATA = {"today": "2026-12-03", "fetched_at": 1, "events": [{"id": "1", "title": "深淵の回廊", "start_day": "2026-12-01", "days": []}]}


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def ok_open(req, timeout=None, context=None):
    seen["url"], seen["auth"], seen["timeout"] = req.full_url, req.get_header("Authorization"), timeout
    return Resp(json.dumps(DATA).encode("utf-8"))


kairou_core.urllib.request.urlopen = ok_open
r = k.refresh()
check("受け取れる", r and r["data"]["events"][0]["title"] == "深淵の回廊" and not r["err"])
check("住所とサーバーID", seen["url"] == "https://md-bot.example.workers.dev/signup?guild=503270453981216769&limit=3")
check("合言葉は Authorization にだけ", seen["auth"] == "Bearer tok-123" and "tok-123" not in seen["url"])
check("待つのは10秒まで", seen["timeout"] == 10)
seen.clear()
check("5分以内は取り直さない", k.refresh() is None and not seen)
check("「更新」でも10秒以内は取りにいかない", k.refresh(force=True) is None and not seen)
k.d["t"] -= 11
check("「更新」なら10秒たてば取りにいく", k.refresh(force=True) is not None and seen)
k2 = kairou_core.Kairou(P)
check("ファイルから読み直せる(受け取り分も)", k2.view()["data"]["events"][0]["id"] == "1" and k2.d["token"] == "tok-123")


def err_open(code):
    def f(req, timeout=None, context=None):
        raise urllib.error.HTTPError(req.full_url, code, "x", {}, None)
    return f


for code, word in ((401, "合言葉"), (404, "見つかりません"), (500, "HTTP 500")):
    kairou_core.urllib.request.urlopen = err_open(code)
    k.d["t"] = 0
    r = k.refresh()
    check("HTTP {} はエラーを出して前の分を残す".format(code), word in r["err"] and r["data"]["events"][0]["id"] == "1")


def down(req, timeout=None, context=None):
    raise urllib.error.URLError("timed out")


kairou_core.urllib.request.urlopen = down
k.d["t"] = 0
check("つながらない", "つながりません" in k.refresh()["err"])
kairou_core.urllib.request.urlopen = lambda req, timeout=None, context=None: Resp(b"<html>")
k.d["t"] = 0
check("形の違う返事", "読めません" in k.refresh()["err"])
k.configure(url="https://other.example.dev", guild="503270453981216769")
check("住所が変わったら前の受け取り分を捨てる", k.view()["data"] is None)
k.configure(clear_token=True)
check("合言葉を消せる", not k.view()["ready"] and k.d["token"] == "")
check("合言葉が無いと取りにいかない", k.refresh(force=True) is None)

# ---- 最後に入った日時(md_core の entered) ----
NM = "Fox_Eight@18.182.57.201"
QK = 18101
mc = md_core.MDCore(quest_names={QK: "深淵の回廊 入場時間制限"}, now_func=lambda: 1797000000.0, log=lambda *a: None)
chm = mc._char(NM)
mc._apply2(NM, ("add", (QK, 0, 1797000000, 1797072000), 1797000000), chm)
check("入場制限を受けた瞬間を見たら entered が付く", chm["quests"][QK].get("entered") == 1797000000)
mc._apply2(NM, ("list", [(QK, 0, 1797003600, 1797072000, 0)], 1797003600), chm)
check("一覧の読み直し(期限が同じ)では entered が残る", chm["quests"][QK].get("entered") == 1797000000)
mc2 = md_core.MDCore(quest_names={QK: "深淵の回廊 入場時間制限"}, now_func=lambda: 1797000000.0, log=lambda *a: None)
ch2 = mc2._char(NM)
mc2._apply2(NM, ("list", [(QK, 0, 1797003600, 1797072000, 0)], 1797003600), ch2)
check("ログイン時の一覧で初めて見たものは entered を付けない(いつ入ったか分からない)", "entered" not in ch2["quests"][QK])

# ---- 画面の時刻の計算(node) ----
JS = r"""
const vm = require("vm"), fs = require("fs");
const ctx = { TABS: [], TAB_GROUPS: {}, SETTINGS: {}, console };
vm.createContext(ctx);
// 入場日時の関数(krKey・krSameMd・krLastIn)は、週次・デイリーの表と共通にするため web/01_base.js にある(2026-12-13)
const base = fs.readFileSync(process.argv[3], "utf8"), ba = base.indexOf("const krKey"), bb = base.indexOf("// キャラ c の グループ G の「また入れる時刻」");
if (ba < 0 || bb < ba) throw new Error("01_base.js に krLastIn が見つかりません");
vm.runInContext(base.slice(ba, bb), ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8") + "\nObject.assign(this, { KR_SHEET_RE, krPeriod, krDay });", ctx);
const j = (s) => Date.parse(s) / 1000;
const out = {
  wsTueBefore: ctx.krWeekStart(j("2026-12-15T11:59:00+09:00")) === j("2026-12-08T12:00:00+09:00"),
  wsTueAfter: ctx.krWeekStart(j("2026-12-15T12:00:00+09:00")) === j("2026-12-15T12:00:00+09:00"),
  wsMon: ctx.krWeekStart(j("2026-12-21T23:00:00+09:00")) === j("2026-12-15T12:00:00+09:00"),
  dayBefore5: ctx.krPeriod("day", j("2026-12-16T04:59:00+09:00")) === "d20261215",
  dayAfter5: ctx.krPeriod("day", j("2026-12-16T05:00:00+09:00")) === "d20261216",
  week: ctx.krPeriod("week", j("2026-12-17T10:00:00+09:00")) === "w20261215",
  siegeNoon: ctx.krNextSiege(j("2026-12-16T12:00:00+09:00")) === j("2026-12-16T15:00:00+09:00"),
  siegeEve: ctx.krNextSiege(j("2026-12-16T15:00:00+09:00")) === j("2026-12-16T22:30:00+09:00"),
  siegeNight: ctx.krNextSiege(j("2026-12-16T23:00:00+09:00")) === j("2026-12-17T15:00:00+09:00"),
  tab: ctx.TABS.some((t) => t[0] === "kairou") && ctx.TAB_GROUPS.kairou.length === 5,
  sheetOk: ctx.KR_SHEET_RE.test("https://docs.google.com/spreadsheets/d/abcDEF_123-x/edit#gid=0"),
  sheetNg: !ctx.KR_SHEET_RE.test("https://evil.example/spreadsheets/d/x") && !ctx.KR_SHEET_RE.test("javascript:alert(1)"),
};
ctx.DATA = { history: [{ char: "A", md: "深淵の回廊", t: 100 }, { char: "A", md: "シミュレーション戦闘", t: 500 }, { char: "B", md: "深淵の回廊", t: 300 }],
             chars: { A: { entered: { "9": 200 } }, B: {}, C: {} } };
const G = { name: "深淵の回廊", qids: ["9"] };
out.lastEntered = vm.runInContext("krLastIn", ctx)("A", G) === 200;
out.lastHistory = vm.runInContext("krLastIn", ctx)("B", G) === 300;
out.lastNone = vm.runInContext("krLastIn", ctx)("C", G) === 0;
out.sameMd = vm.runInContext("krSameMd", ctx)("深淵の回廊　（ハード）", "深淵の回廊") && !vm.runInContext("krSameMd", ctx)("", "深淵の回廊");
// 討伐の報告回数: 火曜12:00 からの分だけを数え、手の直しを足す(期間の合計は別)
const now = j("2026-12-23T10:00:00+09:00"), ev = [
  { k: "report", acc: "1", t: j("2026-12-16T20:00:00+09:00"), n: 100 },
  { k: "report", acc: "1", t: j("2026-12-22T12:00:00+09:00"), n: 100 },
  { k: "report", acc: "1", t: j("2026-12-22T13:00:00+09:00"), n: 1000 },
  { k: "gain", acc: "1", t: j("2026-12-22T13:00:00+09:00"), n: 5 },
  { k: "report", acc: "2", t: j("2026-12-22T13:00:00+09:00"), n: 100 }];
ctx.SETTINGS.kairouHuntAdj = { "w20261222|1": 3 };
const hc = vm.runInContext("krHuntCount", ctx)(ev, "1", now);
out.huntWeek = hc.n === 5 && hc.left === 170 && hc.total === 3 && hc.key === "w20261222|1";
ctx.SETTINGS.kairouHunt = { "1": 40 };
const first = vm.runInContext("krHuntCount", ctx)([], "1", j("2026-12-16T10:00:00+09:00"));
const second = vm.runInContext("krHuntCount", ctx)([], "1", now);
out.huntCarry = first.n === 40 && second.carry === 0;
console.log(JSON.stringify(out));
"""
js = os.path.join(T, "t.js")
with open(js, "w", encoding="utf-8") as f:
    f.write(JS)
src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "35_kairou.js")
try:
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "01_base.js")
    res = json.loads(subprocess.run(["node", js, src, base], capture_output=True, text=True, timeout=30).stdout)
    for name, ok in res.items():
        check("画面: " + name, ok)
except (OSError, ValueError, subprocess.SubprocessError) as e:
    check("画面の計算(node が要ります): {}".format(e), False)

print("合格" if not fails else "不合格: {}件".format(len(fails)))
sys.exit(1 if fails else 0)
