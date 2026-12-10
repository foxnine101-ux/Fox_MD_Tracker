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
    # ---------- ネバーエンドタワーの形(2026-12-08 の実機の表から): MD の名前(02CD)が空・マップ名は回ごとに写しの番号が変わる ----------
    # 待合所(○○○8@never・3マス・5秒)→ 1階 → … 同じマップの中のワープで4階ずつ、マップは ○○○1〜○○○7@never(28階)。
    # 出るときは最上階から下の階(○○○6@never の、すでにいた部屋)へ戻され、すぐ外へ(サーバーが変わるので別の接続)。
    check("表の名前: 0oy1@never・0oy3〜0oy7@never → @never", {map_db._base_key("0oy%d@never" % i) for i in (1, 3, 4, 5, 6, 7)} == {"@never"})
    check("表の名前: 00w1@slug・04e1@slug → @slug", map_db._base_key("00w1@slug") == map_db._base_key("04e1@slug") == "@slug")
    check("部屋のマップ名: 0oy3@never → 3@never(1@tower はそのまま)", map_db._room_map("0oy3@never") == "3@never" and map_db._room_map("1@tower") == "1@tower")
    check("ネバーエンドタワーは名前が無くても「階」", map_db._unit("@never", "") == "階" and map_db._unit("@slug", "") == "区画")
    TF = 28

    def tower_run(inst, rng):
        """[(本当の階(0 = 待合所), マップ名, x, y, warp, 秒)]"""
        out = [(0, inst + "8@never", 50, 50, True, 1.0), (0, inst + "8@never", 51, 50, False, 2.0), (0, inst + "8@never", 52, 50, False, 2.0)]
        for k in range(TF):
            m = "%s%d@never" % (inst, k // 4 + 1)
            x0, y0 = room_xy(k % 4)
            x, y = x0 + 2, y0 + 2
            out.append((k + 1, m, x, y, True, 1.0))
            for _ in range(rng.randint(3, 6)):
                x = min(x0 + SIZE - 1, max(x0, x + rng.randint(-4, 12)))
                y = min(y0 + SIZE - 1, max(y0, y + rng.randint(-4, 12)))
                out.append((k + 1, m, x, y, False, 1.0))
            out.append((k + 1, m, x0 + SIZE - 3, y0 + SIZE - 3, False, 1.0))
        x0, y0 = room_xy(3)
        out.append((24, inst + "6@never", x0 + 2, y0 + 2, True, 1.0))     # 出口: 24 階(○○○6 の最後の階)の入口へ戻される
        return out

    logs = []
    db5 = map_db.MapDB(os.path.join(tmp, "tower.db"), log=logs.append)
    T5 = "Fox_Tower@1.2.3.4"
    t = time.time() - 7200
    for fl, m, x, y, w, dt in tower_run("0oy", random.Random(1)):
        t += dt
        db5.pos("t1", T5, m, x, y, w, "", now=t, hint=(lambda: "ネバーエンドタワー") if fl >= 1 else (lambda: ""))
    t += 2
    db5.pos("t2", T5, "prontera", 150, 150, True, "", now=t)             # 別の接続で外に出た
    L = db5.md_list()
    check("1回目: 表は「@never」1つ(回ごとの番号つきの表を作らない)", [x["md"] for x in L] == ["@never"], str([x["md"] for x in L]))
    check("1回目: 見出しは入場制限のクエスト名「ネバーエンドタワー」", L and L[0]["label"] == "ネバーエンドタワー", L and L[0]["label"])
    check("別の接続で外に出たら、前の接続の回も終わる", not db5.runs, str(list(db5.runs)))
    v5 = db5.md_view("@never")
    fl0 = [r for r in v5["rooms"] if r["floor"] == 0]
    fl1 = [r for r in v5["rooms"] if r["floor"] == 1]
    check("入口(待合所)は 0(=入口)で、1 階は 1 つ目の本当の階", len(fl0) == 1 and fl0[0]["map"] == "8@never" and len(fl1) == 1 and fl1[0]["map"] == "1@never",
          str([(r["floor"], r["map"], r["cells"]) for r in v5["rooms"]][:3]))
    check("1回目: 部屋 29(待合所+28階)・いちばん奥 28 階", len(v5["rooms"]) == TF + 1 and v5["deep"] == TF, "部屋 %d・奥 %s" % (len(v5["rooms"]), v5["deep"]))
    check("出るときのワープ(最上階→下の階)はつながりにしない(つながり 28 本)", v5["warps"] == TF and ("R29", "R25") not in db5.pack("@never").warps,
          "つながり %d" % v5["warps"])
    check("部屋のマップ名に写しの番号が残らない", all(not map_db._old_key(r["map"]) for r in v5["rooms"]))

    # 2回目: 写しの番号が変わる(0pz)・週の2回目なのでクエストは付かない
    right = wrong = 0
    bad = []
    for fl, m, x, y, w, dt in tower_run("0pz", random.Random(2))[:-1]:
        t += dt
        db5.pos("t3", T5, m, x, y, w, "", now=t, hint=lambda: "")
        n = db5.now_view()[0]
        if n.get("floor") is not None:
            if n["floor"] == fl:
                right += 1
            else:
                wrong += 1
                bad.append((fl, n["floor"]))
    n = db5.now_view()[0]
    check("2回目: 同じ「@never」の表を使う", n.get("md") == "@never" and n.get("label") == "ネバーエンドタワー", "%s / %s" % (n.get("md"), n.get("label")))
    check("2回目: 「いま○階」がすべて正しい(入口は入口・1階は1階)", wrong == 0 and right > 150, "正 %d・誤 %d %s" % (right, wrong, bad[:5]))
    T = n["test"]
    check("2回目: 座標だけの試験で当たりがある(1回目の表が使えている)", T["n"] > 100 and T["ok"] > 0, str(T))
    db5.pos("t3", T5, "prontera", 150, 150, True, "", now=t + 1)
    check("2回目のあとも部屋 29(増えない)", len(db5.md_view("@never")["rooms"]) == TF + 1)
    # 3回目: 出口(下の階)に戻されてから 30 秒歩き回って出た(出る直前の判定には当たらない)→ すでにいた部屋へ戻るワープなのでつながりにしない
    run3 = tower_run("0qa", random.Random(3))
    x0, y0 = room_xy(3)
    for fl, m, x, y, w, dt in run3 + [(24, "0qa6@never", x0 + 4 + i, y0 + 6, False, 6.0) for i in range(5)]:
        t += dt
        db5.pos("t4", T5, m, x, y, w, "", now=t)
    db5.pos("t4", T5, "prontera", 150, 150, True, "", now=t + 1)
    check("下の階へ戻されて歩き回っても、戻るワープはつながりにしない(つながり 28 本のまま)", db5.md_view("@never")["warps"] == TF, str(db5.md_view("@never")["warps"]))
    db5.close()
    db5 = map_db.MapDB(os.path.join(tmp, "tower.db"))
    v5 = db5.md_view("@never")
    check("開き直しても入口 0・奥 28 階・見出しが残る", v5["deep"] == TF and v5["rooms"][0]["floor"] == 0 and v5["label"] == "ネバーエンドタワー")
    db5.close()

    # 区画の MD(名前なし・@slug): 出る直前にワープで着いて動かなかった所は出口 → つながりにしない。区画の数え方は入口が 1 のまま
    db6 = map_db.MapDB(os.path.join(tmp, "slug.db"), log=logs.append)
    S6 = "Fox_Slug@1.2.3.4"
    t = time.time() - 3600

    def slug_run(inst, key):
        global_t = [t]
        seq = []
        for k in range(4):
            x0, y0 = 10 + k * 40, 10
            seq += [(inst + "1@slug", x0 + 2, y0 + 2, True)] + [(inst + "1@slug", x0 + 2 + j * 3, y0 + 5, False) for j in range(1, 5)]
        seq.append((inst + "1@slug", 200, 200, True))                    # 出口へワープ → すぐ外へ
        for m, x, y, w in seq:
            global_t[0] += 2
            db6.pos(key, S6, m, x, y, w, "", now=global_t[0])
        db6.pos(key, S6, "prontera", 150, 150, True, "", now=global_t[0] + 3)
        return global_t[0] + 10

    t = slug_run("00w", "s1")
    t = slug_run("04e", "s2")
    L6 = db6.md_list()
    v6 = db6.md_view("@slug")
    check("00w1@slug と 04e1@slug は同じ「@slug」の表", [x["md"] for x in L6] == ["@slug"] and v6["runs"] and len(v6["runs"]) == 2, str([x["md"] for x in L6]))
    check("区画: 入口は区画1・奥は区画4(出口へのワープはつながりにしない)", v6["warps"] == 3 and v6["deep"] == 4 and min(r["floor"] or 99 for r in v6["rooms"]) == 1,
          "つながり %d・奥 %s" % (v6["warps"], v6["deep"]))
    check("出口のワープを外したことを動作ログに出す", any("出口" in s for s in logs))
    db6.close()

    # 前の版の DB(回ごとの表「0oy1@never」「0ab1@never」)を開くと、部屋の多いほうが「@never」に移る
    import sqlite3
    op = os.path.join(tmp, "old.db")
    c = sqlite3.connect(op)
    c.executescript(map_db.SCHEMA)
    c.executemany("INSERT INTO packs VALUES(?,?,?,?,?)", [("0oy1@never", "", "R1", 2, 100), ("0ab1@never", "", "R1", 1, 200), ("汚染された次元", "汚染された次元", "R1", 1, 50)])
    c.executemany("INSERT INTO rooms VALUES(?,?,?,?)", [("0oy1@never", "R1", "0oy8@never", 1), ("0oy1@never", "R2", "0oy1@never", 1),
                                                       ("0ab1@never", "R1", "0ab8@never", 1), ("汚染された次元", "R1", "4@ghc1", 1)])
    c.executemany("INSERT INTO cells VALUES(?,?,?,?)", [("0oy1@never", "R1", 50, 50), ("0oy1@never", "R2", 12, 12), ("0ab1@never", "R1", 50, 50), ("汚染された次元", "R1", 5, 5)])
    c.executemany("INSERT INTO warps VALUES(?,?,?,?)", [("0oy1@never", "R1", "R2", 1)])
    c.executemany("INSERT INTO doors VALUES(?,?,?,?,?)", [("0oy1@never", "0oy1@never", 12, 12, "R2")])
    c.execute("INSERT INTO hits(md, rid, t, dmg) VALUES('0oy1@never', 'R2', ?, 100)", (int(time.time()),))
    c.commit()
    c.close()
    mlog = []
    db7 = map_db.MapDB(op, log=mlog.append)
    L7 = {x["md"]: x for x in db7.md_list()}
    check("前の版の表: 部屋の多い「0oy1@never」が「@never」に移り、もう1つは残る", set(L7) == {"@never", "0ab1@never", "汚染された次元"} and L7["@never"]["rooms"] == 2 and L7["@never"]["hits"] == 1,
          str({k: v["rooms"] for k, v in L7.items()}))
    v7 = db7.md_view("@never")
    check("前の版の表: マップ名から写しの番号を外し、入口が 0・1 階が 1", sorted((r["map"], r["floor"]) for r in v7["rooms"]) == [("1@never", 1), ("8@never", 0)],
          str([(r["map"], r["floor"]) for r in v7["rooms"]]))
    check("前の版の表: 名前のある表には触らない", db7.md_view("汚染された次元")["rooms"][0]["map"] == "4@ghc1")
    db7.close()
    db7 = map_db.MapDB(op)
    check("前の版の表: 2回目に開いても何も変えない", {x["md"] for x in db7.md_list()} == {"@never", "0ab1@never", "汚染された次元"})
    db7.close()

    # 入場制限のクエスト名(md_core の形をまねる)
    class FakeCore(object):
        chars = {T5: {"quests": {1: {"since": 1000}, 2: {"since": 400}, 3: {"since": 990}}}}

        def now(self):
            return 1030

        def title(self, q):
            return {1: "ネバーエンドタワー　入場時間制限", 2: "古い　入場時間制限", 3: "ネバーエンドタワー　再入場可能時間"}[q]
    check("入場制限のクエスト名から見出し「ネバーエンドタワー」", map_db.quest_hint(FakeCore(), T5) == "ネバーエンドタワー")
    check("付いてから時間がたったクエストは使わない", map_db.quest_hint(FakeCore(), "誰か") == "" and
          (lambda fc: (setattr(fc, "now", lambda: 1300), map_db.quest_hint(fc, T5))[1])(FakeCore()) == "")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("合格" if not fails else "不合格: " + " / ".join(fails))
sys.exit(1 if fails else 0)
