"""ログ送信(moblog_core)の試験。 python tools/test_moblog.py (通信はしない。urlopen を差しかえる)

- EM専用技だけ・敵(モンスターとして見かけた名前)だけ・キャラ名/ID が混ざる行は捨てる・キャラをまたいで合算
- 送る中身にキャラ名・アカウントID が入らない / 送り先は古城サイトだけ
- 見せた中身(digest)と違えば送らない / 同じ中身は二度送らない / 1分に1回 / 合言葉・シート名の確かめ
- 画面の JavaScript(web/38_moblog.js)の構文
"""
import io, json, os, subprocess, sys, urllib.error
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import moblog_core as M  # noqa: E402

fails = []


def check(label, ok):
    print(("OK  " if ok else "NG  ") + label)
    if not ok:
        fails.append(label)


STATS = {
    "フォックス": {"深淵の古城": {
        "キメラ|コンフラグレーション": [3, 3, 1, 0, 3],          # 反射耐性あり: 1ダメ
        "キメラ|ライトニングランド": [2, 5200, 3000, 0, 2],
        "キメラ|通常攻撃": [9, 900, 120, 0, 9],                  # EM専用技ではない
        "フォックス|エレメンタルバスター": [1, 10, 10, 0, 1],      # 発信元が自分(キャラ)
        "ミラ|エレメンタルバスター(火)": [4, 4, 1, 0, 4],
        "ヒトミ|コンフラグレーション": [1, 99, 99, 0, 1],          # モンスターとして見かけていない(プレイヤー)
    }},
    "ベータ": {"深淵の古城": {"キメラ|コンフラグレーション": [2, 2, 1, 0, 2]},
              "ベータの部屋": {"メール abc@x.com|コンフラグレーション": [1, 1, 1, 0, 1]}},
}
MONS = {"キメラ", "ミラ", "メール abc@x.com"}
CHARS = {"フォックス", "ベータ", "アカウント12345"}

rows = M.collect(STATS, MONS, CHARS)
by = {(r[0], r[1], r[4]): r for r in rows}
check("EM専用技だけ拾う(通常攻撃は除く)", ("キメラ", "通常攻撃", "深淵の古城") not in by)
check("キャラをまたいで合算(コンフラ 3+2 回・合計 3+2)", by.get(("キメラ", "コンフラグレーション", "深淵の古城"), [0, 0, 0, 0])[2:4] == [5, 5])
check("ライトニングランドの回数と合計", by.get(("キメラ", "ライトニングランド", "深淵の古城"), [0, 0, 0, 0])[2:4] == [2, 5200])
check("属性つきの表記も同じ技として数える", ("ミラ", "エレメンタルバスター(火)", "深淵の古城") in by)
check("発信元が自分のキャラの行は捨てる", not any(r[0] == "フォックス" for r in rows))
check("モンスターとして見かけていない相手は捨てる", not any(r[0] == "ヒトミ" for r in rows))
check("メールらしい名前の行は捨てる", not any("@" in json.dumps(r, ensure_ascii=False) for r in rows))
payload = M.build_payload(rows, "2.58.125")
txt = json.dumps(payload, ensure_ascii=False)
check("中身にキャラ名が入らない", "フォックス" not in txt and "ベータ" not in txt and "アカウント" not in txt)
check("列は5つだけ", payload["columns"] == ["mob", "skill", "n", "total", "where"] and all(len(r) == 5 for r in payload["rows"]))
check("キャラ名が場所に混ざる行も捨てる", not M.collect({"フォックス": {"フォックスの家": {"キメラ|コンフラグレーション": [1, 1, 1]}}}, {"キメラ"}, {"フォックス"}))
check("回数の多い順", rows == sorted(rows, key=lambda r: (-r[2], r[0], r[1], r[4])))
check("EM技名の一覧に3つの代表技", all(s in M.EM_SKILLS for s in ("コンフラグレーション", "ライトニングランド", "エレメンタルバスター")))

for bad in ("http://abyss-castle.foxnine101.workers.dev", "https://evil.example.com", "https://abyss-castle.foxnine101.workers.dev.evil.com"):
    try:
        M.post_url("s", bad)
        check("送り先を古城サイトだけにする " + bad, False)
    except ValueError:
        check("送り先を古城サイトだけにする " + bad, True)
check("送り先の形", M.post_url("秘密結社").endswith("/api/sheet/%E7%A7%98%E5%AF%86%E7%B5%90%E7%A4%BE/mobhits"))

calls = []


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def make(opener, stats=STATS, t=[1000.0]):
    return M.MobLog(lambda: (stats, MONS, CHARS), "2.58.125", opener=opener, clock=lambda: t[0]), t


def ok_open(req, timeout):
    calls.append(req)
    return Resp(b'{"ok":true}')


ml, t = make(ok_open)
pv = ml.preview()
check("プレビューに件数と digest", pv["count"] == len(rows) and len(pv["digest"]) == 16)
check("シート名が空は断る", not ml.send(pv["digest"], "", "pass1234")["ok"])
check("合言葉が短いのは断る", not ml.send(pv["digest"], "s", "abc")["ok"])
check("ここまで通信していない", not calls)
check("見せた中身と違えば送らない", ml.send("0" * 16, "s", "pass1234").get("changed") is True and not calls)
r = ml.send(pv["digest"], "秘密結社", "pass1234")
check("送れる", r["ok"] and r["rows"] == len(rows) and len(calls) == 1)
req = calls[0]
check("本文にキャラ名なし・合言葉なし", b"pass1234" not in req.data and "フォックス".encode() not in req.data)
check("合言葉は見出しだけ(URL に入れない)", "pass1234" in req.get_header("X-sheet-pass-enc") and "pass1234" not in req.full_url)
check("同じ中身は二度送らない", not ml.send(pv["digest"], "秘密結社", "pass1234")["ok"] and len(calls) == 1)
check("送ったあとのプレビューは already", ml.preview()["already"])
STATS2 = json.loads(json.dumps(STATS)); STATS2["フォックス"]["深淵の古城"]["キメラ|コンフラグレーション"][0] += 1
ml.get_inputs = lambda: (STATS2, MONS, CHARS)
pv2 = ml.preview()
r = ml.send(pv2["digest"], "秘密結社", "pass1234")
check("記録が増えても1分以内は送れない", not r["ok"] and "待" in r["error"] and len(calls) == 1)
t[0] += 61
check("1分たてば送れる", ml.send(pv2["digest"], "秘密結社", "pass1234")["ok"] and len(calls) == 2)


def deny(req, timeout):
    raise urllib.error.HTTPError(req.full_url, 403, "x", {}, io.BytesIO('{"error":"合言葉が違います"}'.encode("utf-8")))


ml2, _ = make(deny)
r = ml2.send(ml2.preview()["digest"], "s", "wrong-pass")
check("サイトが断ったらその理由を返す・送った扱いにしない", not r["ok"] and "合言葉" in r["error"] and not ml2.sent)
ml3, _ = make(lambda req, timeout: (_ for _ in ()).throw(OSError("x")))
check("つながらないときも落ちない", not ml3.send(ml3.preview()["digest"], "s", "pass1234")["ok"])
ml4 = M.MobLog(lambda: ({}, (), ()), "1", opener=ok_open)
check("記録が無ければ送らない", not ml4.send(ml4.preview()["digest"], "s", "pass1234")["ok"])

js = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "38_moblog.js")
try:
    p = subprocess.run(["node", "--check", js], capture_output=True, text=True)
    check("web/38_moblog.js の構文", p.returncode == 0)
except FileNotFoundError:
    print("-- node が無いので JavaScript の構文は未確認")

print("\n不合格 {} 件".format(len(fails)))
sys.exit(1 if fails else 0)
