# -*- coding: utf-8 -*-
"""新しいマップサーバーの接続が、行き先のマップ名から始まるか(動作ログの「マップ=不明」)の試験。
    python tools/test_next_map.py

2026-12-10 の利用者のログ: 「装備の一覧を受け取っています: … マップ=不明」が多い(v2.58.115 で 34件 / マップ名つき 23件)。
マップサーバーへの新しい接続にはマップ名が届かない(行き先のマップ名は、前の接続の 0071/0AC5・0092/0AC7 に入っている)。
md_core は 0092 のマップ名を _last_map に入れていたが、どこからも使っていなかった。
→ 行き先の IP:ポート ごとに覚えて(next_map)、同じ IP:ポートの新しい接続をそのマップから始める。
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import md_core  # noqa: E402

FAIL = []


def ok(cond, name):
    print(("OK  " if cond else "NG  ") + name)
    if not cond:
        FAIL.append(name)


class Clock(object):
    t = 1800000000

    def __call__(self):
        return self.t


def dest(op, head, mapname, ip, port):
    """0071/0AC5: GID(4)@2 マップ名(16)@6 IP(4)@22 ポート(2)@26 / 0092/0AC7: マップ名(16)@2 x@18 y@20 IP@22 ポート@26"""
    pkt = bytearray(28 if op in (0x0071, 0x0092) else 156)
    struct.pack_into("<H", pkt, 0, op)
    if op in (0x0071, 0x0AC5):
        struct.pack_into("<I", pkt, 2, head)
        pkt[6:6 + len(mapname)] = mapname.encode()
    else:
        pkt[2:2 + len(mapname)] = mapname.encode()
        struct.pack_into("<HH", pkt, 18, 100, 120)
    pkt[22:26] = bytes(int(x) for x in ip.split("."))
    struct.pack_into("<H", pkt, 26, port)
    return bytes(pkt)


ME = "192.168.1.10"
clock = Clock()
core = md_core.MDCore({}, now_func=clock, log=lambda *a: None)

# キャラ選択 → マップ(0071)
kc = ("18.182.57.201", 6121, ME, 50000)
core.feed(kc, dest(0x0071, 1946509, "prontera.gat", "18.182.57.203", 5126))
k1 = ("18.182.57.203", 5126, ME, 50001)
core._c(k1)
ok(core.conn[k1]["map"] == "prontera", "キャラ選択から入ったマップサーバーの接続は、0071 の行き先のマップから始まる")

# マップサーバーの移動(0092): 前の接続で教わった行き先へ
clock.t += 30
core.feed(k1, dest(0x0092, 0, "0ep1@23inf.gat", "18.182.57.205", 5122))
ok(core.conn[k1]["map"] == "0ep1@23inf", "前の接続にも行き先のマップ(今までどおり)")
k2 = ("18.182.57.205", 5122, ME, 50002)
core._c(k2)
ok(core.conn[k2]["map"] == "0ep1@23inf" and core.conn[k2].get("map_t") == clock.t, "0092 の行き先の新しい接続は、そのマップから始まる")

# 0AC7(新しい形)
clock.t += 10
core.feed(k2, dest(0x0AC7, 0, "moc_para01", "18.182.57.202", 5121))
k3 = ("18.182.57.202", 5121, ME, 50003)
core._c(k3)
ok(core.conn[k3]["map"] == "moc_para01", "0AC7 の行き先も")

# 行き先と違う接続・時間がたった接続には付けない
clock.t += 5
core.feed(k3, dest(0x0092, 0, "geffen", "18.182.57.204", 5142))
k4 = ("18.182.57.203", 5142, ME, 50004)          # IP が違う
core._c(k4)
ok(core.conn[k4]["map"] == "", "行き先の IP:ポートと違う接続には付けない")
clock.t += 61
k5 = ("18.182.57.204", 5142, ME, 50005)
core._c(k5)
ok(core.conn[k5]["map"] == "", "60秒より前の行き先は使わない")

# 1回使ったら消える(同じ行き先へのあとの接続に古いマップを付けない)
clock.t += 1
core.feed(k5, dest(0x0092, 0, "payon", "18.182.57.203", 5126))
k6 = ("18.182.57.203", 5126, ME, 50006)
k7 = ("18.182.57.203", 5126, ME, 50007)
core._c(k6)
core._c(k7)
ok(core.conn[k6]["map"] == "payon" and core.conn[k7]["map"] == "", "行き先は1回だけ使う")
ok(not core.next_map or all(clock.t - v[1] <= 60 for v in core.next_map.values()), "古い行き先は片づける")

# 壊れたマップ名は覚えない
core.feed(k6, dest(0x0092, 0, "\x01\x02", "18.182.57.209", 5121))
ok("18.182.57.209:5121" not in core.next_map, "壊れたマップ名は覚えない")

# MD のマップから始まった接続で、同じ MD の中の移動は「入場」ではなく「移動」
clock.t += 1
core.feed(k6, dest(0x0092, 0, "1@tower", "18.182.57.205", 5130))
k8 = ("18.182.57.205", 5130, ME, 50008)
c8 = core._c(k8)
c8["name"] = "なりえーる"
before = len(core.history)
core.feed(k8, struct.pack("<H", 0x0091) + b"2@tower".ljust(16, b"\0") + struct.pack("<HH", 50, 50))
ok(c8["map"] == "2@tower" and len(core.history) == before,
   "MD から始まった接続の中の移動を、入場に数え直さない(入場の記録 {}→{})".format(before, len(core.history)))
k9 = ("18.182.57.205", 5131, ME, 50009)          # 比べる: MD の外から MD へ入る移動は今までどおり入場
c9 = core._c(k9)
c9["name"] = "なりえーる"
c9["map"] = "prontera"
core.feed(k9, struct.pack("<H", 0x0091) + b"1@tower".ljust(16, b"\0") + struct.pack("<HH", 50, 50))
ok(len(core.history) == before + 1, "MD の外から入る移動は今までどおり入場に数える(入場の記録 {})".format(len(core.history)))

print("\n失敗 {} 件".format(len(FAIL)) if FAIL else "\nすべて OK")
sys.exit(1 if FAIL else 0)
