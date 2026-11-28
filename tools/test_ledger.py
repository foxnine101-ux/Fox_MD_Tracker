"""家計簿(ledger_core)の見分けの試験。 python tools/test_ledger.py (何も書き出さない。一時フォルダだけ使う)

2026-11-29 の動作ログの実測を、そのまま通信にして流す:
  07:57:02 所持金 82,089,476
  07:57:02 W倉庫を開いた(N鯖のキャラの 800K を為替にして運んだ)
  07:59:27 081C(47個 × 1個 500,000)+ 00B1 905,589,476   → 買取露店 +23,500,000 と、為替の換金(あとから反映)+800,000,000 に分かれる
  08:00:03 00F0(取引成立)のあと所持金の知らせなし        → 08:10 のログインの差 -300,000,000 が「取引」になる
"""
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ledger_core  # noqa: E402

NOW = [1795906622.0]
ledger_core.time.time = lambda: NOW[0]

NAME = "Fox_Eleven@18.182.57.201"


class MD(object):
    def __init__(self):
        self.char_info = {NAME: {"zeny": 82089476}}
        self.names = {}

    def name_for(self, key):
        return self.names.get(key)


def zeny(v):
    return struct.pack("<HHI", 0x00B1, 20, v)


def run():
    tmp = tempfile.mkdtemp()
    md = MD()
    L = ledger_core.Ledger(os.path.join(tmp, "家計簿.json"), md=md, id2name={"1001857": "ホーンテッドハウスプレイチケット"}, log=lambda *a: None)
    L.last[NAME] = md.char_info[NAME]["zeny"] = 82089576
    k1 = ("18.182.57.202", 5121, "192.168.0.7", 58645)
    md.names[k1] = NAME

    def feed(key, pkt, dt=0.0):
        NOW[0] += dt
        L.feed(key, pkt)

    k0 = ("18.182.57.203", 5121, "192.168.0.7", 54142)
    md.names[k0] = NAME
    feed(k0, zeny(82089576))                        # 07:57:02 W倉庫を開いた(使用料 100z と種類4の一覧)
    feed(k0, bytes.fromhex("090b2700" "04") + bytes(34))      # W倉庫(種類4)の一覧 0B09
    feed(k0, zeny(82089476), 0.1)
    NOW[0] += 2.0
    L.tick()
    assert [r["k"] for r in L.rows] == ["storage_fee"], L.rows
    L.rows = []
    L.forget(k0)
    md.char_info[NAME]["zeny"] = 82089476           # 本物では char_core が所持金の通信のたびに書く
    feed(k1, zeny(82089476), 35.0)                  # 07:57:37 マップ移動: この接続で最初の値(前回と同じ)
    s = L._c[k1]
    s["n41"][0x9A] = 1001857                         # 持ち物の番号 154 = チケット(本物は持ち物の一覧から引く)
    feed(k1, bytes.fromhex("1c089a002f0020a10700"), 110.0)     # 081C 07:59:27 の実物
    feed(k1, zeny(905589476), 0.05)
    NOW[0] += 2.0
    L.tick()
    rows = [(r["k"], r["d"], r.get("late")) for r in L.rows]
    assert rows == [("kawase_in", 800000000, 1), ("bs_sell", 23500000, None)], rows
    assert L.rows[1]["p"] == 500000, L.rows[1]
    assert L.rows[0]["b"] == 82089476 + 800000000 and L.rows[1]["b"] == 905589476

    # 取引: 成立したのに所持金の知らせが来ない
    feed(k1, bytes.fromhex("ec0000"), 27.0)
    feed(k1, bytes.fromhex("f00000"), 7.0)
    NOW[0] += 5.0
    L.tick()
    assert NAME in L.tpend, L.tpend
    L.forget(k1)

    # 08:10 にログインし直す: キャラ選択の一覧の所持金は 605,589,476
    NOW[0] += 600.0
    md.char_info[NAME]["zeny"] = 605589476
    k2 = ("18.182.57.203", 5121, "192.168.0.7", 51000)
    md.names[k2] = NAME
    feed(k2, zeny(605589476))
    NOW[0] += 2.0
    L.tick()
    r = L.rows[-1]
    assert (r["k"], r["d"], r.get("late")) == ("trade", -300000000, 1), r
    assert NAME not in L.tpend

    # 品も金額も合う、ふつうの買取露店の売上は分けない(07:55:57 の実物: 10個 × 731,000)
    k3 = ("18.182.57.202", 5121, "192.168.0.7", 60851)
    md.names[k3] = NAME
    md.char_info[NAME]["zeny"] = 74779896
    L.last[NAME] = 74779896
    n0 = len(L.rows)
    feed(k3, zeny(74779896), 10.0)
    L._c[k3]["n41"][0x98] = 1003260
    feed(k3, bytes.fromhex("1c0898000a0078270b00"), 1.0)
    feed(k3, zeny(74779896 + 7310000), 0.05)
    NOW[0] += 2.0
    L.tick()
    new = [(r["k"], r["d"]) for r in L.rows[n0:]]
    assert new == [("bs_sell", 7310000)], new

    # 取引で品だけもらってゼニーが動かなかったあと、知らせが来た取引(ゼニーをもらった)はふつうの「取引」
    n0 = len(L.rows)
    feed(k3, bytes.fromhex("f00000"), 30.0)
    feed(k3, zeny(74779896 + 7310000 + 1497000), 0.1)
    NOW[0] += 5.0
    L.tick()
    new = [(r["k"], r["d"], r.get("late")) for r in L.rows[n0:]]
    assert new == [("trade", 1497000, None)], new
    assert NAME not in L.tpend, L.tpend
    print("ok: 家計簿の試験 すべて合格")


if __name__ == "__main__":
    run()
