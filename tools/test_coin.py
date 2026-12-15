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


def talk(text):
    b = text.encode("cp932") + b"\0"
    return struct.pack("<HHI", 0x00B4, 8 + len(b), 110000001) + b


def inv(items):
    body = b"".join(struct.pack("<HIBH", i, itid, 3, n) + b"\0" * 25 for i, itid, n in items)
    return struct.pack("<HHB", 0x0B09, 5 + len(body), 0) + body


def new(tag):
    md = md_core.MDCore(now_func=lambda: NOW[0], log=lambda *a: None)
    c = md._c(K)
    c.update(aid=AID, name=NAME, map=coin_core.CAMP_MAP)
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


# ---- 報告: 届く順がどちらでも1件 ----
md, chars, cl = new("a")
step(cl, 0, qdel(111), qexp(18000000), add(5, 100))
check("クエストが消える→経験値→硬貨 = 報告1件", kinds(cl), [("report", 100)])
check("消えたクエストの番号を残す", cl.events[0]["qid"], 111)
step(cl, 60, add(5, 1000), qdel(222))
check("硬貨→クエストが消える の順でも報告", kinds(cl)[-1], ("report", 1000))
step(cl, 60, add(5, 7))
check("合図が無ければ報告にしない(ただの入手)", kinds(cl)[-1], ("gain", 7))
step(cl, 30, qdel(333))
check("時間が離れた合図ではあとから報告にしない", kinds(cl)[-1], ("gain", 7))
step(cl, 60, qexp(100, kind=0), add(5, 3))
check("クエストではない経験値は合図にしない", kinds(cl)[-1], ("gain", 3))

# ---- pab_camp の外 ----
md, chars, cl = new("b")
md.conn[K]["map"] = "prontera"
step(cl, 60, qdel(1), add(5, 100))
check("管理官のいないマップでは報告にしない", kinds(cl), [("gain", 100)])
md.conn[K]["map"] = ""
step(cl, 60, talk("[管理官]"), qdel(1), add(5, 100))
check("マップが分からなくても、管理官との会話の直後なら報告", kinds(cl)[-1], ("report", 100))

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
md.conn[K]["map"] = coin_core.CAMP_MAP
step(cl, 5, qdel(9), add(7, 100), struct.pack("<HHI", 0x00F6, 3, 100))
check("pab_camp で倉庫から出しても報告にしない", kinds(cl)[-1], ("in", 100))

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
step(cl, 0, qdel(1), add(1, 100))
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
step(cl, 0, qdel(1), add(1, 100))
check("アカウント番号が記録に無いキャラも、増減と同じ行にまとめる", list(cl.holdings()), [str(AID)])

# ---- 実機の記録 ----
md, chars, cl = new("e")
chat = struct.pack("<HH", 0x0109, 24) + "ひみつの話".encode("cp932") + b"\0" * 10
step(cl, 0, chat, talk("[管理官]"), qdel(91234), add(3, 100), struct.pack("<HHI", 0x0ABC, 8, COIN), struct.pack("<HHI", 0x0ABD, 8, 0))
text = open(cl.logfile, encoding="utf-8").read()
check("クエストの番号を残す", "クエスト消えた 91234" in text, True)
check("会話を残す", "[管理官]" in text, True)
check("硬貨の通信の中身を残す", "op=0B41" in text and "硬貨" in text, True)
check("知らない通信に硬貨の番号があれば中身を残す", "op=0ABC len=8 硬貨の番号あり" in text, True)
check("知らない通信は番号と長さだけ", "op=0ABD len=8 (番号と長さだけ)" in text, True)
check("チャットは残さない", "0109" in text or "ひみつ".encode("cp932").hex() in text, False)
md.conn[K]["map"] = "prontera"
size = os.path.getsize(cl.logfile)
step(cl, 1, talk("町の会話"), struct.pack("<HHI", 0x0ABE, 8, 0))
check("pab の外の会話・知らない通信は残さない", os.path.getsize(cl.logfile), size)
NOW[0] = coin_core.LOG_TO + 1
md.conn[K]["map"] = coin_core.CAMP_MAP
step(cl, 0, qdel(5))
check("回廊の期間が過ぎたら記録を残さない", os.path.getsize(cl.logfile), size)

print("\n{}".format("全部OK" if not NG else "NG {}件: {}".format(len(NG), NG)))
sys.exit(1 if NG else 0)
