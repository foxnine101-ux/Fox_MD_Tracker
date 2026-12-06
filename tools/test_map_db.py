"""マップの DB(map_db)の試験。 python tools/test_map_db.py (一時フォルダに DB を作って消す。本物の記録には触らない)

作りものの塔(1つのマップに 5×5 の 25 階・ワープは同じマップの中)を、通信と同じ「行き先だけの歩き」で登る:
  1回目 → 表ができる(部屋 25・いちばん奥 25 階)。
  2回目 → 部屋が決まるたびに「いま○階」が正しい。座標だけの試験もほぼ当たる。
  被ダメ・状態異常がその階に付く / 閉じて開き直しても同じ / 書き出しにキャラ名・被ダメが入らない /
  dmg_core の通信(0091 マップ移動・0087 歩き)から流しても同じように覚える / MD の名前があとから届いても同じ表に入る /
  ワープの通信が来ない MD(1マップをワープで区切る所)でも、歩きはじめの位置の跳びで区切って同じ表ができ、2回目に区画が当たる。
"""
import os
import random
import shutil
import struct
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import map_db  # noqa: E402
import dmg_core  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("OK  " if ok else "NG  ") + label + (("  " + extra) if extra else ""))
    if not ok:
        fails.append(label)


SIZE, GAP, FLOORS = 30, 6, 25
MAP = "1@tower"
MD = "ネバーエンドタワー(試験)"
CHAR = "Fox_Test@1.2.3.4"


def room_xy(i):
    return 10 + (i % 5) * (SIZE + GAP), 10 + (i // 5) * (SIZE + GAP)


def climb(rng):
    """1回分: [(階, x, y, warp)]。各階: 入口(左下寄り)に着く → 3〜6回クリックで歩く → 出口へ歩く → 次の階へワープ。"""
    out = []
    for f in range(FLOORS):
        x0, y0 = room_xy(f)
        x, y = x0 + 2, y0 + 2
        out.append((f + 1, x, y, True))
        for _ in range(rng.randint(3, 6)):
            x = min(x0 + SIZE - 1, max(x0, x + rng.randint(-4, 12)))
            y = min(y0 + SIZE - 1, max(y0, y + rng.randint(-4, 12)))
            out.append((f + 1, x, y, False))
        out.append((f + 1, x0 + SIZE - 3, y0 + SIZE - 3, False))
    return out


tmp = tempfile.mkdtemp(prefix="mapdb_test_")
try:
    path = os.path.join(tmp, "MDマップ.db")
    db = map_db.MapDB(path)
    check("DB を開けた", db.ok)
    rng = random.Random(7)
    now = time.time() - 3600

    # 1回目
    hit_done = False
    for i, (fl, x, y, w) in enumerate(climb(rng)):
        now += 1.0
        db.pos("k1", CHAR, MAP, x, y, w, MD, now=now)
        if fl == 3 and not w and not hit_done:
            hit_done = True
            db.hit("k1", {"t": int(now), "char": CHAR, "src": "テストの敵", "skill": "ソウルストライク", "ele": "念", "kind": "魔法", "dmg": 5000})
    db.pos("k1", CHAR, "prontera", 150, 150, True, "", now=now + 1)          # MD を出る
    v = db.md_view(MD)
    check("1回目: 部屋 25", len(v["rooms"]) == FLOORS, "部屋 %d" % len(v["rooms"]))
    check("1回目: いちばん奥 25 階", v["deep"] == FLOORS, "奥 %s" % v["deep"])
    f3 = next((r for r in v["rooms"] if r["floor"] == 3), {})
    check("被ダメが 3 階に付いた", f3.get("hits") == 1 and f3.get("sum") == 5000)

    # 2回目(別の写しの塔・同じ座標)。部屋が決まった点ごとに、表示の階が正しいか
    rng2 = random.Random(99)
    right = wrong = 0
    for fl, x, y, w in climb(rng2):
        now += 1.0
        db.pos("k2", CHAR, MAP, x, y, w, MD, now=now)
        n = db.now_view()[0]
        if n.get("floor") is not None:
            if n["floor"] == fl:
                right += 1
            else:
                wrong += 1
    n = db.now_view()[0]
    T = n["test"]
    check("2回目: 階の表示がすべて正しい", wrong == 0 and right > 100, "正 %d・誤 %d" % (right, wrong))
    check("2回目: 座標だけの試験で外れ 0・当たり 90%以上", T["bad"] == 0 and T["n"] and T["ok"] / T["n"] >= 0.9,
          "当たり %d/%d・複数 %d・分からない %d" % (T["ok"], T["n"], T["multi"], T["unk"]))
    db.ail("k2", CHAR, "毒")
    db.pos("k2", CHAR, "prontera", 150, 150, True, "", now=now + 1)
    v = db.md_view(MD)
    check("2回目のあとも部屋 25(増えない)", len(v["rooms"]) == FLOORS)
    check("回の記録が 2 件", len(v["runs"]) == 2 and v["runs"][0]["new"] == 0, str([r["new"] for r in v["runs"]]))
    check("状態異常が いちばん奥の階に付いた", any(a["ail"] == "毒" for r in v["rooms"] if r["floor"] == FLOORS for a in r["ail"]))

    # 書き出し: キャラ名・被ダメは入らない
    ex = db.export(MD)
    s = str(ex)
    check("書き出しにキャラ名・被ダメが入らない", "Fox_Test" not in s and "ソウルストライク" not in s and len(ex["rooms"]) == FLOORS)
    db.close()

    # 開き直し
    db2 = map_db.MapDB(path)
    v2 = db2.md_view(MD)
    check("開き直しても部屋 25・奥 25 階", len(v2["rooms"]) == FLOORS and v2["deep"] == FLOORS)
    check("開き直しても被ダメが残る", sum(r["hits"] for r in v2["rooms"]) == 1, str(sum(r["hits"] for r in v2["rooms"])))

    # MD の名前があとから届く(02CD が遅れる)
    rng3 = random.Random(5)
    seq = climb(rng3)[:12]
    for i, (fl, x, y, w) in enumerate(seq):
        now += 1.0
        db2.pos("k3", CHAR, MAP, x, y, w, MD if i >= 4 else "", now=now)
    n = db2.now_view()[0]
    check("MD の名前が遅れて届いても同じ表で階が分かる", n.get("md") == MD and n.get("floor") == seq[-1][0], str(n.get("floor")))
    db2.pos("k3", CHAR, "prontera", 1, 1, True, "", now=now + 1)

    # 名前が届かない → 20 秒後にマップ名の表(@tower)
    for i, (fl, x, y, w) in enumerate(seq):
        now += 3.0
        db2.pos("k4", CHAR, "1@other", x, y, w, "", now=now)
    n = db2.now_view()[0]
    check("名前が届かなければ「@other」の表に入る", n.get("md") == "@other")
    db2.pos("k4", CHAR, "prontera", 1, 1, True, "", now=now + 1)

    # 消す
    db2.forget("@other")
    check("表を消せる", all(x["md"] != "@other" for x in db2.md_list()))

    # 速さ
    t0 = time.perf_counter()
    pts = climb(random.Random(3))
    for fl, x, y, w in pts:
        now += 1.0
        db2.pos("k5", CHAR, MAP, x, y, w, MD, now=now)
    per = (time.perf_counter() - t0) / len(pts) * 1e6
    check("1点 2 ミリ秒未満(通信を読むスレッドを止めない)", per < 2000, "%.0f マイクロ秒/点" % per)
    db2.close()

    # dmg_core の通信から流す
    class FakeMD(object):
        def __init__(self):
            self.conn = {"k": {"map": MAP, "md": MD, "aid": 1}}
            self.account_aids = set()

        def name_for(self, key):
            return CHAR

    db3 = map_db.MapDB(os.path.join(tmp, "b.db"))
    fm = FakeMD()
    d = dmg_core.DmgCore(fm, {})
    d.on_pos = lambda key, char, m, x, y, warp, src=None: db3.pos(key, char, m, x, y, warp, fm.conn[key]["md"], src=src)

    def mv(x0, y0, x1, y1):
        b = bytes([x0 >> 2, ((x0 & 3) << 6) | (y0 >> 4), ((y0 & 15) << 4) | (x1 >> 6), ((x1 & 63) << 2) | (y1 >> 8), y1 & 255, 0x88])
        return struct.pack("<HI", 0x0087, 0) + b

    def warp(x, y):
        return struct.pack("<H16sHH", 0x0091, (MAP + ".gat").encode(), x, y)

    cur = None
    for fl, x, y, w in climb(random.Random(11))[:40]:
        if w:
            d.feed("k", warp(x, y))
        else:
            d.feed("k", mv(cur[0], cur[1], x, y))
        cur = (x, y)
    n = db3.now_view()[0]
    db3_unit = n.get("unit")
    check("同じマップの中のワープの通信(0091)を数えて、跳びとは数えない", n.get("warps_in", 0) >= 5 and n.get("jumps") == 0,
          "通信 %s・跳び %s" % (n.get("warps_in"), n.get("jumps")))
    check("通信(0091・0087)から流しても部屋と階ができる", n.get("rooms", 0) >= 5 and n.get("floor") and n["floor"] >= 5,
          "部屋 %s・階 %s" % (n.get("rooms"), n.get("floor")))
    db3.close()

    # ワープの通信が来ない MD(1マップの中をワープで区切る・ghc4th のような所): 座標の跳びでワープとみなす
    MD2 = "魔法大会(試験)"
    db4 = map_db.MapDB(os.path.join(tmp, "c.db"))
    fm2 = FakeMD()
    fm2.conn["k"]["md"] = MD2
    d2 = dmg_core.DmgCore(fm2, {})
    d2.on_pos = lambda key, char, m, x, y, warp, src=None: db4.pos(key, char, m, x, y, warp, fm2.conn[key]["md"], src=src)

    def stop(x, y):
        return struct.pack("<HIHH", 0x0088, 1, x, y)

    def run_silent(seed, use_stop):
        """入るときだけ 0091。部屋から部屋へのワープは通信なし(次の歩きの出発点が着いたマス)。use_stop なら着いたとき 0088 も来る。"""
        cur, right, wrong = None, 0, 0
        for i, (fl, x, y, w) in enumerate(climb(random.Random(seed))):
            if w and i == 0:
                d2.feed("k", warp(x, y))
            elif w:
                if use_stop:
                    d2.feed("k", stop(x, y))
            else:
                d2.feed("k", mv(cur[0], cur[1], x, y))
            cur = (x, y)
            if not w:
                n = db4.now_view()[0]
                if n.get("floor"):
                    if n["floor"] == fl:
                        right += 1
                    else:
                        wrong += 1
        n = db4.now_view()[0]
        d2.feed("k", struct.pack("<H16sHH", 0x0091, b"prontera.gat", 150, 150))   # MD を出る → 回の終わり
        return n, right, wrong

    n1, _, _ = run_silent(21, False)
    v4 = db4.md_view(MD2)
    check("ワープの通信なし: 跳びで区切って部屋 25・奥 25", len(v4["rooms"]) == FLOORS and v4["deep"] == FLOORS,
          "部屋 %d・奥 %s・跳び %s" % (len(v4["rooms"]), v4["deep"], n1.get("jumps")))
    check("ワープの通信なし: 跳びを 24 回数えた", n1.get("jumps") == FLOORS - 1, str(n1.get("jumps")))
    check("塔でない MD の区切りは「区画」", v4["unit"] == "区画" and db3_unit == "階", "%s / %s" % (v4["unit"], db3_unit))
    n2, right, wrong = run_silent(22, True)
    check("ワープの通信なし 2回目(着いたとき 0088 あり): 区画がすべて正しい", wrong == 0 and right > 100, "正 %d・誤 %d" % (right, wrong))
    check("ワープの通信なし 2回目: 部屋が増えない", len(db4.md_view(MD2)["rooms"]) == FLOORS, str(len(db4.md_view(MD2)["rooms"])))
    T2 = n2["test"]
    check("ワープの通信なし 2回目: 座標だけの試験で外れ 0", T2["bad"] == 0 and T2["n"] > 0, str(T2))
    db4.close()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("合格" if not fails else "不合格: " + " / ".join(fails))
sys.exit(1 if fails else 0)
