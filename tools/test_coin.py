"""回廊の討伐報告・亡国の硬貨(coin_core)の試験。 python tools/test_coin.py (通信はしない。一時フォルダにだけ書く。通信は作りもの)"""
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import char_core    # noqa: E402
import coin_core    # noqa: E402
import md_core      # noqa: E402

NG = []


def check(label, got, want):
    ok = got == want
    print(("OK " if ok else "NG ") + label + ("" if ok else "  実際={!r} 期待={!r}".format(got, want)))
    if not ok:
        NG.append(label)


T = tempfile.mkdtemp()
NOW = [float(coin_core.LOG_FROM + 3600 * 20)]
K = ("10.0.0.1", 5000, "10.0.0.2", 6000)
NAME = "テスト"
AID = 2000001
COIN = 25749


def add(idx, n, itid=COIN):
    p = struct.pack("<HHHI", 0x0B41, idx, n, itid)
    return p + b"\0" * (70 - len(p))


def sub(idx, n, reason=0):
    return struct.pack("<HHHH", 0x07FA, reason, idx, n)


def qdel(qid):
    return struct.pack("<HI", 0x02B4, qid)


def qexp(amount, kind=1):
    return struct.pack("<HIqHH", 0x0ACC, AID, amount, 1, kind)


def qadd(qid, end):
    return struct.pack("<HIBII", 0x0B0C, qid, 1, int(NOW[0]), int(end)) + b"\0\0"


def qlist(entries):
    body = b"".join(struct.pack("<IBIIH", qid, 1, int(NOW[0]), int(end), 0) for qid, end in entries)
    return struct.pack("<HHI", 0x0AFF, 8 + len(body), len(entries)) + body


def reps(cl):
    return [(e.get("area"), e["src"]) for e in cl.events if e["k"] == "report"]


def talk(text):
    b = text.encode("cp932") + b"\0"
    return struct.pack("<HHI", 0x00B4, 8 + len(b), 110000001) + b


def inv(items):
    body = b"".join(struct.pack("<HIBH", i, itid, 3, n) + b"\0" * 25 for i, itid, n in items)
    return struct.pack("<HHB", 0x0B09, 5 + len(body), 0) + body


def new(tag):
    md = md_core.MDCore(now_func=lambda: NOW[0], log=lambda *a: None)
    c = md._c(K)
    c.update(aid=AID, name=NAME, map="pab_camp")
    md.char_info[NAME] = {"account": AID}
    chars = char_core.CharCore(md=md, id2name={str(COIN): "亡国の硬貨", "501": "赤ポーション"}, log=lambda *a: None)
    cl = coin_core.CoinLog(os.path.join(T, tag + ".json"), md=md, chars=chars, logfile=os.path.join(T, tag + ".txt"), now_func=lambda: NOW[0], log=lambda *a: None)
    return md, chars, cl


def kinds(cl):
    return [(e["k"], e["n"]) for e in cl.events]


def step(cl, sec, *pkts):
    NOW[0] += sec
    for p in pkts:
        cl.feed(K, p)


# ---- 報告: クエストの状態だけで数える ----
F = coin_core.FLAG_QID
md, chars, cl = new("a")
step(cl, 0, add(5, 100), add(5, 1000))
check("硬貨がいくら増えても報告にしない", reps(cl), [])
step(cl, 60, qdel(97714), qadd(F, NOW[0] + 1260), qexp(18000000))
check("討伐依頼が消える→時間制限が付く = 報告1件(硬貨なし)", reps(cl), [("農場", "flag")])
step(cl, 1300, qadd(F, NOW[0] + 2500), qdel(97704))
check("時間制限が先に届いてもエリアが付く", reps(cl)[-1], ("庭園", "flag"))
step(cl, 1300, qdel(97706), qexp(100), qexp(50))
check("時間制限が来なくても、討伐依頼の完了+経験値で数える(1件だけ)", reps(cl)[2:], [("回廊", "exp")])
step(cl, 2, qadd(F, NOW[0] + 1200))
check("経験値で数えたあとに時間制限が来ても増えない", len(reps(cl)), 3)
step(cl, 1300, qexp(100), qdel(97710))
check("経験値が先でも数える", reps(cl)[-1], ("森林", "exp"))
n = len(reps(cl))
step(cl, 60, qdel(97705))
step(cl, 60, qexp(100))
check("破棄(消えるだけ)は数えない・離れた経験値とは結ばない", len(reps(cl)), n)
step(cl, 60, qdel(97720), qexp(100), qdel(12345), qexp(100))
check("シキナの依頼・ほかのクエストは数えない", len(reps(cl)), n)
# ---- 実機の記録(2026-12-16 23:50)の並び: 依頼が消える → すぐ追加し直される → 討伐数の更新 → 硬貨 → 経験値(kind=0)。時間制限は来ない ----
md2, chars2, c2 = new("real")
step(c2, 0, inv([(7, COIN, 2)]))
step(c2, 30, qdel(97710), qadd(97710, 0), struct.pack("<HHIIHH", 0x08FE, 16, 97710, 10363, 250, 0), add(7, 1000), *[qexp(1750000000, kind=0) for _ in range(20)])
check("実機の並び: 消えてすぐ追加し直された = 報告1件(時間制限なし)", reps(c2), [("森林", "readd")])
check("実機の並び: 硬貨は増減として別に残る", [(e["k"], e["n"]) for e in c2.events if e["k"] != "report"], [("gain", 1000)])
step(c2, 20, qdel(97705))
step(c2, 20, qadd(97706, 0))
check("消えるだけ(破棄)・別の依頼の追加は数えない", len(reps(c2)), 1)
step(c2, 20, qdel(97704))
step(c2, 20, qadd(97704, 0))
check("離れて(20秒後)追加し直されても数えない", len(reps(c2)), 1)
step(c2, 30, qdel(97712), qadd(97712, 0))
step(c2, 1, qadd(F, NOW[0] + 1200))
check("追加し直し→時間制限が来ても1件のまま", len(reps(c2)), 2)
md2, chars2, c2 = new("real2")
step(c2, 0, qdel(97720), qadd(97720, 0))
check("シキナの依頼の消えて追加は数えない", reps(c2), [])
step(cl, 60, qdel(97707), qexp(100, kind=0))
check("クエストではない経験値は合図にしない", len(reps(cl)), n)

# ---- シキナの依頼: 175回には数えないが、残す(2026-12-15 の実機で 97720〜97723 がまとめて消えた) ----
md, chars, cl = new("s")
step(cl, 0, qdel(97720), qdel(97721), qdel(97722), qdel(97723))
check("シキナの依頼はまとめて1件", [(e["k"], e["areas"]) for e in cl.events], [("shikina", ["庭園", "祭祀場", "回廊", "旧市街地"])])
check("175回の報告には数えない", reps(cl), [])
step(cl, 1, qexp(100))
check("あとの経験値があっても報告にしない", reps(cl), [])
step(cl, 60, qdel(97720))
check("時間があけば別の1件", len(cl.events), 2)
md, chars, cl = new("s2")
md.names = {99003: "深淵の回廊 シキナの討伐依頼（新エリア）"}
step(cl, 0, qdel(99003))
check("番号が違ってもシキナはクエスト名で分ける", [(e["k"], e["areas"]) for e in cl.events], [("shikina", ["新エリア"])])

# ---- 時間制限の間の破棄は数えない ----
md, chars, cl = new("t")
step(cl, 0, qadd(F, NOW[0] + 1200), qdel(97714))
step(cl, 300, qdel(97704), qexp(100))
check("時間制限の間の 破棄+経験値 は数えない", reps(cl), [("農場", "flag")])
step(cl, 1000, qdel(97706), qexp(100))
check("時間制限が切れたあとは数える", len(reps(cl)), 2)

# ---- 受注・途中・報告・持ち越し ----
def act(cl):
    return {(v["area"], v["how"]) for v in cl.active.get(NAME, {}).values()}


def prog(qid, ident, need, got):
    return struct.pack("<HHH", 0x09FA, 18, 1) + struct.pack("<IIHH", qid, ident, need, got)


md, chars, cl = new("u")
step(cl, 0, qlist([(97704, 0), (97720, 0), (501, 0)]))
check("前から受けていた依頼を一覧で拾う(シキナは入れない)", act(cl), {("庭園", "list")})
check("受けただけでは報告にしない", reps(cl), [])
step(cl, 60, qadd(97714, 0))
check("受けた通信で拾う", act(cl), {("庭園", "list"), ("農場", "add")})
step(cl, 5, prog(97714, 7, 200, 35))
check("途中の討伐数", cl.active[NAME]["97714"]["prog"], {"7": [35, 200]})
step(cl, 5, prog(97714, 7, 200, 999), struct.pack("<HH", 0x09FA, 5) + b"x")
check("形や値が合わない更新は読まない", cl.active[NAME]["97714"]["prog"], {"7": [35, 200]})
cl.save()
md2, chars2, cl2 = new("u")
check("起動し直しても受注中が残る(持ち越し)", act(cl2), {("庭園", "list"), ("農場", "add")})
step(cl2, 700000, qlist([(97704, 0)]), qlist([(97714, 0)]))
step(cl2, 10, qdel(1))
check("分かれて届く一覧はまとめて見る(週をまたいでも残る)", {a for a, _ in act(cl2)}, {"庭園", "農場"})
step(cl2, 60, qdel(97704), qadd(F, NOW[0] + 1200), qexp(100))
check("持ち越した依頼の報告は、報告した週の1件", (reps(cl2), {a for a, _ in act(cl2)}), ([("庭園", "flag")], {"農場"}))
step(cl2, 60, qlist([(501, 0)]))
step(cl2, 10, qdel(1))
check("見ていない間に無くなった依頼は外す(報告には数えない)", (act(cl2), len(reps(cl2))), (set(), 1))
step(cl2, 60, qadd(97705, 0))
step(cl2, 60, struct.pack("<HHI", 0x0AFF, 9, 3) + b"x", qdel(1))
step(cl2, 10, qdel(1))
check("読めない一覧では消さない", {a for a, _ in act(cl2)}, {"祭祀場"})

md, chars, cl = new("v")
step(cl, 0, qadd(97714, 0))
cl.rename_char(NAME, NAME + "@新")
check("キャラの付けかえに受注中も付いていく", (list(cl.active), list(cl.active[NAME + "@新"])), ([NAME + "@新"], ["97714"]))
md, chars, cl = new("v2")
for i in range(50):
    step(cl, 1, prog(97714, 7, 200, i))
check("討伐数の更新の記録は最初の5件だけ", open(cl.logfile, encoding="utf-8").read().count("討伐数の更新"), 5)

# ---- ログイン時の一覧 ----
md, chars, cl = new("b")
end = NOW[0] + 600
step(cl, 0, qlist([(F, end)]))
step(cl, 30, qlist([(F, end)]))
check("一覧に時間制限が残っていれば1件(送り直しは数えない)", reps(cl), [(None, "list")])
check("報告した時刻は期限の20分前", cl.events[0]["t"], int(end - 1200))
step(cl, 700, qlist([(F, end)]))
check("切れた時間制限は数えない", len(reps(cl)), 1)
md, chars, cl = new("b2")
md.conn[K]["name"] = None
step(cl, 0, qlist([(F, NOW[0] + 900)]))
md.conn[K]["name"] = NAME
step(cl, 1, qdel(1))
check("名前が決まる前の一覧は、決まってから数える", [e["char"] for e in cl.events], [NAME])

md, chars, cl = new("b25")
step(cl, 0, qdel(97714), qexp(10))
step(cl, 30, qlist([(F, NOW[0] + 1170)]))
check("経験値で数えた報告は、あとの一覧でもう一度数えない", reps(cl), [("農場", "exp")])

# ---- 番号が増えても名前で拾う ----
md, chars, cl = new("b3")
md.names = {99001: "深淵の回廊 討伐依頼（新エリア）", 99002: coin_core.FLAG_TITLE, 99003: "深淵の回廊 シキナの討伐依頼（庭園）"}
step(cl, 0, qdel(99001), qexp(10))
step(cl, 1300, qadd(99002, NOW[0] + 2500))
step(cl, 1300, qdel(99003), qexp(10))
check("番号が違ってもクエスト名で見分ける", reps(cl), [("新エリア", "exp"), (None, "flag")])

# ---- 前の試用版の記録 ----
md, chars, cl = new("b4")
cl.events = [{"t": 1, "acc": "1", "char": "a", "k": "report", "n": 100}]
cl.save(force=True)
check("硬貨で判定した古い「報告」は入手に戻す", coin_core.CoinLog(cl.path).events[0]["k"], "gain")

# ---- 使う・倉庫 ----
md, chars, cl = new("c")
step(cl, 0, inv([(7, COIN, 500), (8, 501, 10)]))
step(cl, 1, sub(8, 1))
check("硬貨でない品は数えない", kinds(cl), [])
step(cl, 1, sub(7, 200))
check("持ち物から消えた硬貨 = 使った", kinds(cl), [("use", 200)])
step(cl, 5, sub(7, 100, reason=4))
check("倉庫へ入れた分は使ったにしない", kinds(cl)[-1], ("out", 100))
step(cl, 5, add(7, 100), struct.pack("<HHI", 0x00F6, 3, 100))
check("倉庫から出した分(00F6 が後)は入手にしない", kinds(cl)[-1], ("in", 100))
step(cl, 5, struct.pack("<HHI", 0x0125, 3, 50), add(7, 50))
check("カートから出した分は入手にしない", kinds(cl)[-1], ("in", 50))

# ---- 所持数・推移・保存 ----
md, chars, cl = new("d")
chars.chars[NAME] = {"items": [{"index": 1, "itemId": COIN, "count": 1100}], "items_t": 1}
chars.stores[str(AID)] = {"2|a": {"inv": 2, "items": [{"itemId": COIN, "count": 40}], "t": 1},
                          "3|g": {"inv": 3, "items": [{"itemId": COIN, "count": 999}], "t": 1}}
h = cl.holdings()[str(AID)]
check("持ち物+自分の倉庫(ギルド倉庫は入れない)", (h["total"], h["store"]), (1140, 40))
cl.sample()
cl.sample()
check("同じ数なら推移は1点", [p["n"] for p in cl.points], [1140])
chars.chars[NAME]["items"] = []
chars.stores.clear()
cl.sample()
check("0 になったことも残す", [p["n"] for p in cl.points], [1140, 0])
step(cl, 0, qdel(97714), qexp(5), add(1, 100))
check("保存できる", cl.save(), True)
again = coin_core.CoinLog(cl.path, md=md, chars=chars)
check("読み直しても同じ", (again.events, again.points), (cl.events, cl.points))
cl.blocked = lambda: True
cl.dirty = True
check("読めなかった記録は上書きしない", cl.save(), False)

md, chars, cl = new("d2")
md.char_info.clear()
md.account_aids.clear()
chars.chars[NAME] = {"items": [{"index": 1, "itemId": COIN, "count": 100}], "items_t": 1}
step(cl, 0, add(1, 100))
check("アカウント番号が記録に無いキャラも、増減と同じ行にまとめる", list(cl.holdings()), [str(AID)])

# ---- 実機の記録 ----
md, chars, cl = new("e")
chat = struct.pack("<HH", 0x0109, 24) + "ひみつの話".encode("cp932") + b"\0" * 10
step(cl, 0, qlist([(97714, 0), (coin_core.FLAG_QID, NOW[0] + 100)]), chat, talk("[管理官]"), qdel(91234), add(3, 100), struct.pack("<HHI", 0x0ABC, 8, COIN), struct.pack("<HHI", 0x0ABD, 8, 0))
text = open(cl.logfile, encoding="utf-8").read()
check("クエストの番号を残す", "クエスト消えた 91234" in text, True)
check("一覧の深淵クエストを残す", "97714「" in text and "123605「" in text, True)
check("会話を残す", "[管理官]" in text, True)
check("硬貨の通信の中身を残す", "op=0B41" in text and "硬貨" in text, True)
check("知らない通信に硬貨の番号があれば中身を残す", "op=0ABC len=8 硬貨の番号あり" in text, True)
check("知らない通信は番号と長さだけ", "op=0ABD len=8 (番号と長さだけ)" in text, True)
check("チャットは残さない", "0109" in text or "ひみつ".encode("cp932").hex() in text, False)
md.conn[K]["map"] = "prontera"
size = os.path.getsize(cl.logfile)
step(cl, 1, talk("町の会話"), struct.pack("<HHI", 0x0ABE, 8, 0), struct.pack("<HHI", 0x09EB, 8, COIN))
check("pab の外の会話・知らない通信は残さない", os.path.getsize(cl.logfile), size)
NOW[0] = coin_core.LOG_TO + 1
md.conn[K]["map"] = "pab_camp"
step(cl, 0, qdel(5))
check("回廊の期間が過ぎたら記録を残さない", os.path.getsize(cl.logfile), size)

print("\n{}".format("全部OK" if not NG else "NG {}件: {}".format(len(NG), NG)))
sys.exit(1 if NG else 0)
