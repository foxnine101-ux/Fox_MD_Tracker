"""マップの DB(map_db)の試験。 python tools/test_map_db.py (一時フォルダに DB を作って消す。本物の記録には触らない)

作りものの塔(1つのマップに 5×5 の 25 階・ワープは同じマップの中)を、通信と同じ「行き先だけの歩き」で登る:
  1回目 → 表ができる(部屋 25・いちばん奥 25 階)。
  2回目 → 部屋が決まるたびに「いま○階」が正しい。座標だけの試験もほぼ当たる。
  被ダメ・状態異常がその階に付く / 閉じて開き直しても同じ / 書き出しにキャラ名・被ダメが入らない /
  dmg_core の通信(0091 マップ移動・0087 歩き)から流しても同じように覚える / MD の名前があとから届いても同じ表に入る /
  ワープの通信が来ない MD(4@ghc1 のように壁1枚をはさんだ近いワープ)でも、歩きの通信の「いるはずの所」とのずれで区切って同じ表ができ、2回目に区画が当たる。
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
    d.on_pos = lambda key, char, m, x, y, warp, **mv: db3.pos(key, char, m, x, y, warp, fm.conn[key]["md"], **mv)

    def mv(x0, y0, x1, y1, tick=0):
        b = bytes([x0 >> 2, ((x0 & 3) << 6) | (y0 >> 4), ((y0 & 15) << 4) | (x1 >> 6), ((x1 & 63) << 2) | (y1 >> 8), y1 & 255, 0x88])
        return struct.pack("<HI", 0x0087, tick & 0xFFFFFFFF) + b

    def warp(x, y, m=MAP):
        return struct.pack("<H16sHH", 0x0091, (m + ".gat").encode(), x, y)

    def walk_ms(a, b):
        dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
        return 150 * (max(dx, dy) + 0.4 * min(dx, dy))

    tick = 1000000
    cur = None
    for fl, x, y, w in climb(random.Random(11))[:40]:
        if w:
            d.feed("k", warp(x, y))
        else:
            tick += 300
            d.feed("k", mv(cur[0], cur[1], x, y, tick))
            tick += int(walk_ms(cur, (x, y)))
        cur = (x, y)
    n = db3.now_view()[0]
    db3_unit = n.get("unit")
    check("同じマップの中のワープの通信(0091)を数えて、跳びとは数えない", n.get("warps_in", 0) >= 5 and n.get("jumps") == 0,
          "通信 %s・跳び %s" % (n.get("warps_in"), n.get("jumps")))
    check("通信(0091・0087)から流しても部屋と階ができる", n.get("rooms", 0) >= 5 and n.get("floor") and n["floor"] >= 5,
          "部屋 %s・階 %s" % (n.get("rooms"), n.get("floor")))
    db3.close()

    # ワープの通信が来ない MD(4@ghc1 のように、1マップの部屋どうしが壁1枚をはさんだワープでつながる所)。
    # 4×4 の部屋(18マス・壁3マス)を順にめぐる。ワープは壁のすぐ手前のマス → 壁の向こう(4マス先)。
    # 歩きは 0087(出発点・行き先・サーバーの時刻)だけ。ときどき歩いている途中で次をクリックする・攻撃で手前に止まる。
    MD2 = "汚染された次元(試験)"
    GM = "4@ghc1"
    RS, WALL, NR = 18, 3, 16
    db4 = map_db.MapDB(os.path.join(tmp, "c.db"))
    fm2 = FakeMD()
    fm2.conn["k"]["md"] = MD2
    fm2.conn["k"]["map"] = GM
    d2 = dmg_core.DmgCore(fm2, {})
    d2.on_pos = lambda key, char, m, x, y, warp, **mv: db4.pos(key, char, m, x, y, warp, fm2.conn[key]["md"], **mv)
    ORDER = [0, 1, 2, 3, 7, 6, 5, 4, 8, 9, 10, 11, 15, 14, 13, 12]      # へびの形にめぐる

    def org(i):
        return 10 + (i % 4) * (RS + WALL), 10 + (i // 4) * (RS + WALL)

    def ghc_run(seed):
        """[(区画, 種類, x, y)]: "in" 入る / "walk" クリック / "door" ワープのマスへ歩く / "warp" 通信なしで着く。"""
        rng = random.Random(seed)
        doors = random.Random(4)                 # ワープの場所はマップで決まっている(回ごとに変わらない)
        out = []
        for k, i in enumerate(ORDER):
            x0, y0 = org(i)
            if k == 0:
                out.append((k + 1, "in", x0 + 2, y0 + 2))
            for _ in range(rng.randint(3, 6)):
                out.append((k + 1, "walk", x0 + rng.randint(1, RS - 2), y0 + rng.randint(1, RS - 2)))
            if k + 1 < len(ORDER):
                j = ORDER[k + 1]
                x1, y1 = org(j)
                if j == i + 1:      # 東の壁
                    py = y0 + doors.randint(6, 11)
                    out += [(k + 1, "door", x0 + RS - 1, py), (k + 2, "warp", x1, py)]
                elif j == i - 1:    # 西の壁
                    py = y0 + doors.randint(6, 11)
                    out += [(k + 1, "door", x0, py), (k + 2, "warp", x1 + RS - 1, py)]
                else:               # 南の壁
                    px = x0 + doors.randint(6, 11)
                    out += [(k + 1, "door", px, y0 + RS - 1), (k + 2, "warp", px, y1)]
        return out

    def drive(seed, interrupt):
        rng = random.Random(seed * 7 + 1)
        tk = 5000000
        cur, right, wrong, cut = None, 0, 0, False
        for sec, kind, x, y in ghc_run(seed):
            if kind == "in":
                d2.feed("k", warp(x, y, GM))
                cur = (x, y)
                continue
            if kind == "warp":
                cur = (x, y)                     # 通信なし。次のクリックの出発点がここになる
                tk += rng.randint(100, 2500)
                continue
            if not cut:                          # 歩き終わってから次のクリックまでの間(途中のクリックは間なし)
                tk += rng.randint(50, 1500)
            cut = False
            d2.feed("k", mv(cur[0], cur[1], x, y, tk))
            full = int(walk_ms(cur, (x, y)))
            r = rng.random()
            if kind == "door":                           # ワープのマスまで歩き切る
                tk += full
                cur = (x, y)
            elif interrupt and r < 0.25 and full > 600:      # 歩いている途中で次のクリック(道が少し曲がっていた)
                f = rng.uniform(0.2, 0.8)
                tk += int(full * f)
                if rng.random() < 0.5:                   # RO の道(ななめに進んでから縦か横)の途中
                    path = map_db._rpath(cur, (x, y))
                    ix, iy = path[int((len(path) - 1) * f)]
                    ix, iy = ix + rng.randint(-1, 1), iy + rng.randint(-1, 1)
                else:                                    # まっすぐの線から少しずれた所
                    ix = cur[0] + round((x - cur[0]) * f) + rng.randint(-2, 2)
                    iy = cur[1] + round((y - cur[1]) * f) + rng.randint(-2, 2)
                cur = (ix, iy)
                cut = True
            elif interrupt and r < 0.35 and full > 600:    # 攻撃・詠唱で手前で止まった(止まった通信なし)
                tk += full
                cur = (x - (1 if x > cur[0] else -1 if x < cur[0] else 0), y - (1 if y > cur[1] else -1 if y < cur[1] else 0))
            else:
                tk += full
                cur = (x, y)
            n = db4.now_view()[0]
            if n.get("floor"):
                if n["floor"] == sec:
                    right += 1
                else:
                    wrong += 1
        n = db4.now_view()[0]
        d2.feed("k", warp(150, 150, "prontera"))   # MD を出る → 回の終わり
        return n, right, wrong

    n1, _, _ = drive(21, True)
    v4 = db4.md_view(MD2)
    check("ワープの通信なし(壁1枚の近いワープ): 区画 16・奥 16", len(v4["rooms"]) == NR and v4["deep"] == NR,
          "部屋 %d・奥 %s・跳び %s" % (len(v4["rooms"]), v4["deep"], n1.get("jumps")))
    check("ワープの通信なし: 跳びを 15 回数えた(途中のクリック・手前で止まったのを跳びにしない)", n1.get("jumps") == NR - 1, str(n1.get("jumps")))
    check("塔でない MD の区切りは「区画」", v4["unit"] == "区画" and db3_unit == "階", "%s / %s" % (v4["unit"], db3_unit))
    n2, right, wrong = drive(22, True)
    check("ワープの通信なし 2回目: 区画がすべて正しい", wrong == 0 and right > 50, "正 %d・誤 %d" % (right, wrong))
    check("ワープの通信なし 2回目: 部屋が増えない", len(db4.md_view(MD2)["rooms"]) == NR, str(len(db4.md_view(MD2)["rooms"])))
    T2 = n2["test"]
    check("ワープの通信なし 2回目: 座標だけの試験で外れ 0", T2["bad"] == 0 and T2["n"] > 0, str(T2))
    db4.close()

    # 判定の単体: いるはずの所の考え方
    W = {"s": (10, 10), "d": (30, 10), "tick": 0, "t": 0, "spd": 150}
    check("歩き終わったはずなのに行き先と4マス違う → ワープ", map_db._warped(W, (34, 10), 9000, 9, "walk")[0])
    check("歩き終わって行き先にいる → ワープでない", not map_db._warped(W, (30, 10), 9000, 9, "walk")[0])
    check("歩いている途中(1.5秒で10マス)で次のクリック → ワープでない", not map_db._warped(W, (20, 11), 1500, 1.5, "walk")[0])
    check("0.3秒で12マス先 → ワープ", map_db._warped(W, (22, 10), 300, 0.3, "walk")[0])
    check("飛ばされた(01FF)は位置を直すだけ", not map_db._warped(W, (40, 40), 9000, 9, "slide")[0])
    W2 = {"s": (25, 45), "d": (16, 48), "tick": 0, "t": 0, "spd": 150}
    check("着く前後に横の壁ごしに4マス(ワープの通信なし) → ワープ", map_db._warped(W2, (16, 52), 2087, 2.1, "walk")[0])
    W3 = {"s": (10, 10), "d": (30, 18), "tick": 0, "t": 0, "spd": 150}
    check("RO の道(ななめ先)の途中でクリック → ワープでない", not map_db._warped(W3, (14, 14), 600, 0.6, "walk")[0])
    check("行き先を4マス通り越した所から → ワープ", map_db._warped(W, (34, 10), 2600, 2.6, "walk")[0])
    S = {"s": (10, 10), "d": (10, 10), "tick": None, "t": 0, "spd": 150}
    check("止まっていたのに3マス先から歩きはじめた → ワープ", map_db._warped(S, (13, 10), 1, 5.0, "walk")[0])
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("合格" if not fails else "不合格: " + " / ".join(fails))
sys.exit(1 if fails else 0)
