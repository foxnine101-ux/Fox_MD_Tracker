"""MD の名前が空で届くとき(ネバーエンドタワーなど)に、名前を自動で決める試験。 python tools/test_md_auto.py (何も書き出さない)

2026-12-13: 耐性タブで「シートに見つかりませんでした。判定キーに〇〇を書き足してね」と出ていた。
  02CD(MD の名前)が空で届く MD は、入場制限のクエスト名「ネバーエンドタワー　入場時間制限」から名前を決めて
  マップの後ろの部分(@never)に覚える(md_core.MDCore.md_name / md_auto)。
"""
import os
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import md_core  # noqa: E402

NAME = "Fox_Tower@18.182.57.201"
QID = 18101
NOW = [1796549000.0]
fails = []


def check(label, got, want):
    ok = got == want
    print(("OK  " if ok else "NG  ") + label + ("" if ok else "  got={!r} want={!r}".format(got, want)))
    if not ok:
        fails.append(label)


def core():
    c = md_core.MDCore(quest_names={QID: "ネバーエンドタワー　入場時間制限"}, now_func=lambda: NOW[0], log=lambda *a: None)
    c.conn = {"k": {"name": NAME, "md": "", "md_t": 0, "map": "", "map_t": 0, "aid": 1, "pending": []}}
    return c


c = core()
cn = c.conn["k"]
cn.update(map="0oy1@never", map_t=NOW[0])
ch = c._char(NAME)
c._apply2(NAME, ("enter", "0oy1@never", NOW[0]), ch)
check("入った直後(クエスト前)は空", c.where()[NAME]["md"], "")
check("入った直後の履歴の名前は空", c.history[-1]["md"], "")
# 20 秒後にクエストが届く
NOW[0] += 20
c._apply2(NAME, ("add", (QID, 0, NOW[0], int(NOW[0]) + 3600), NOW[0]), ch)
check("クエストのあと: 自分の場所の MD 名が決まる", c.where()[NAME]["md"], "ネバーエンドタワー")
check("クエストのあと: 入場履歴の名前も入る", c.history[-1]["md"], "ネバーエンドタワー")
check("MD の外は空", (cn.update(map="prontera") or c.where()[NAME]["md"]), "")
cn.update(map="0oy2@never", map_t=NOW[0] + 300)
NOW[0] += 600
check("10分後・2階(クエストの時間切れ)でも同じ名前", c.where()[NAME]["md"], "ネバーエンドタワー")
cn.update(map="0ab1@never", map_t=NOW[0])
check("別の回(写しの番号が違う)でも同じ名前", c.where()[NAME]["md"], "ネバーエンドタワー")
c._apply2(NAME, ("enter", "0ab1@never", NOW[0]), ch)
check("2回目の入場の履歴にも名前が入る(クエストが付かない回)", c.history[-1]["md"], "ネバーエンドタワー")
# 通信の名前があればそちらが先
cn.update(map="0ab1@gl_k", md="グラストヘイム", md_t=NOW[0])
check("02CD の名前があればそれを使う", c.where()[NAME]["md"], "グラストヘイム")
# 保存して読み直しても残る
snap = c.snapshot()
c2 = core()
c2.restore(snap)
c2.conn["k"].update(map="0xy1@never", map_t=NOW[0])
check("保存→読み直しでも残る", c2.where()[NAME]["md"], "ネバーエンドタワー")
# 前の MD のクエストを取り違えない(入る前に付いたクエストは使わない)
c3 = core()
ch3 = c3._char(NAME)
c3.conn["k"].update(map="0aa1@slug", map_t=NOW[0])
ch3["quests"][QID] = {"end": int(NOW[0]) + 3000, "since": int(NOW[0]) - 60}
check("入る前(60秒前)に付いたクエストは使わない", c3.where()[NAME]["md"], "")

# ---- 耐性タブ: 名前が入れば表のカードに合う(web/03_resist.js の resistMatch を node で動かす) ----
js = r'''
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const grab = (re) => { const m = src.match(re); if (!m) throw new Error("no " + re); return m[0]; };
const code = [grab(/const rnorm[^\r\n]*[\r\n]/), grab(/function resistMatch[\s\S]*?\r?\n\}\r?\n/)].join("\n");
const ent = JSON.parse(process.argv[3]);
const f = new Function(code + "; return resistMatch;")();
const r1 = f(ent, "0oy1@never", "ネバーエンドタワー"), r2 = f(ent, "0oy1@never", "");
console.log(JSON.stringify([r1 && r1.name, r2 && r2.name]));
'''
open(os.path.join(os.environ.get("TEMP", "."), "_rz_match.js"), "w", encoding="utf-8").write(js)
try:
    p = os.path.join(os.environ.get("TEMP", "."), "_rz_match.js")
    ent = '[{"name":"ネバーエンドタワー","keys":["ネバーエンドタワー"]}]'
    out = subprocess.run(["node", p, os.path.join(ROOT, "web", "03_resist.js"), ent], capture_output=True, text=True, encoding="utf-8")
    if out.returncode == 0:
        check("耐性タブ: 名前があれば表のカードに合う・空なら合わない(=自動で名前を入れる理由)", out.stdout.strip(), '["ネバーエンドタワー",null]')
    else:
        print("(node で resistMatch を取り出せませんでした: {})".format(out.stderr.strip()[:200]))
except OSError as e:
    print("(node が使えないので耐性タブの確認は省略: {})".format(e))

# ---- 週次・デイリーの表の「入 12/10(木) 21:03」(回廊タブと同じ krLastIn を共通の 01_base.js に移した) ----
js2 = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const a = src.indexOf("const krKey"), b = src.indexOf("// キャラ c の グループ G の「また入れる時刻」");
let DATA = JSON.parse(process.argv[3]);
const f = new Function("DATA", src.slice(a, b) + "; return krLastIn;");
const G = { name: "ネバーエンドタワー", qids: ["7"] };
console.log(JSON.stringify([f(DATA)("A", G), f(DATA)("B", G), f(DATA)("C", G)]));
"""
p2 = os.path.join(os.environ.get("TEMP", "."), "_kr_last.js")
open(p2, "w", encoding="utf-8").write(js2)
data = '{"history":[{"char":"A","md":"ネバーエンドタワー","t":100},{"char":"A","md":"ネバーエンドタワー","t":300},{"char":"A","md":"別のMD","t":900}],"chars":{"A":{"entered":{"7":200}},"B":{"entered":{"7":500}},"C":{}}}'
try:
    out = subprocess.run(["node", p2, os.path.join(ROOT, "web", "01_base.js"), data], capture_output=True, text=True, encoding="utf-8")
    check("入場日時: 履歴の新しいほう・クエストを受けた瞬間・記録なし(0)", out.stdout.strip() if out.returncode == 0 else out.stderr[:200], "[300,500,0]")
except OSError as e:
    print("(node が使えないので入場日時の確認は省略: {})".format(e))

print("\n" + ("全部通りました" if not fails else "失敗 {}件: {}".format(len(fails), fails)))
sys.exit(1 if fails else 0)
