"""md_pack の試験(作りものの塔で)。python tools/test_md_pack.py

1. 塔(1マップ): 同じ形の階 25 個を 5×5 に並べ、階の順番は枠の並びとバラバラ。
   通信つきの記録 1 回で覚えて、別の日の記録を「座標だけ」で追ったとき、何階かが当たるか。
2. 塔(2マップ): 1〜25 階と 26〜50 階が別のマップで、同じ座標を使い回す(座標だけでは区別できない)。
   直前の階からのつながりで当たるか / 途中から見始めた(直前が分からない)ときにどうなるか。
3. 保存して読み直しても同じ答えになるか・大きさ・速さ。
"""
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import md_pack  # noqa: E402

ROOM, GAP, GRID = 30, 6, 5


def slot_origin(slot):
    return (slot % GRID) * (ROOM + GAP), (slot // GRID) * (ROOM + GAP)


def run(order, rnd, t0=0.0, floors_per_map=25):
    """order[i] = i 階目が置かれている枠。入口(3,3)に着き、ランダムに歩いて出口(26,26)からワープ。"""
    rows, t = [], t0
    for i, slot in enumerate(order):
        m = "1@tower" if i < floors_per_map else "2@tower"
        ox, oy = slot_origin(slot)
        x, y = 3, 3
        for k in range(rnd.randint(20, 60)):
            rows.append((t, m, ox + x, oy + y, 1 if (k == 0 and i > 0) else 0))
            x = min(ROOM - 2, max(1, x + rnd.choice((-1, 0, 1))))
            y = min(ROOM - 2, max(1, y + rnd.choice((-1, 0, 1))))
            t += 0.15
        while (x, y) != (26, 26):                      # 出口へ歩く
            x += (x < 26) - (x > 26)
            y += (y < 26) - (y > 26)
            rows.append((t, m, ox + x, oy + y, 0))
            t += 0.15
        t += 2.0                                       # 読み込み画面
    return rows


def floors_of(rows_with_map, pk, cands, truth_floor):
    ok = amb = bad = 0
    for (t, m, x, y, w), c, f in zip(rows_with_map, cands, truth_floor):
        fl = {pk.rooms[r]["floor"] for r in c}
        if fl == {f}:
            ok += 1
        elif f in fl:
            amb += 1
        else:
            bad += 1
    return ok, amb, bad


def truth(order, rnd_rows):
    """各点の正しい階(行の並びから、ワープごとに +1)。"""
    segs = md_pack.jumps(rnd_rows)
    out = []
    for i, s in enumerate(segs):
        out += [i + 1] * len(s)
    return out


def check(name, cond):
    print(("OK  " if cond else "NG  ") + name)
    return cond


def main():
    good = True
    rnd = random.Random(7)

    # 1. 塔(1マップ)
    order = list(range(25))
    rnd.shuffle(order)
    learn_rows = run(order, random.Random(1))
    pk = md_pack.Pack()
    pk.learn(learn_rows)
    good &= check("塔1: 部屋が 25 個できる(実際 %d)" % len(pk.rooms), len(pk.rooms) == 25)
    good &= check("塔1: いちばん奥が 25 階", max(r["floor"] for r in pk.rooms.values()) == 25)
    test_rows = run(order, random.Random(2))
    tr = truth(order, test_rows)
    c = pk.follow([(t, x, y, w) for t, m, x, y, w in test_rows])
    ok, amb, bad = floors_of(test_rows, pk, c, tr)
    print("    座標だけで追った: 当たり %d・候補が複数 %d・外れ %d(全 %d 点)" % (ok, amb, bad, len(test_rows)))
    good &= check("塔1: 座標だけで全部の点の階が当たる", bad == 0 and amb == 0)
    # 途中から見始めても(直前の部屋なし)当たる: 1マップなら枠の座標が階ごとに別
    mid = len(test_rows) // 2
    c2 = pk.follow([(t, x, y, w) for t, m, x, y, w in test_rows[mid:]])
    ok2, amb2, bad2 = floors_of(test_rows[mid:], pk, c2, tr[mid:])
    good &= check("塔1: 途中から見始めても当たる(外れ %d・複数 %d)" % (bad2, amb2), bad2 == 0 and amb2 == 0)

    # 1b. マップ名なし(画面の座標だけ)で覚えても、1マップの塔なら同じ表になる
    pkn = md_pack.Pack()
    pkn.learn([(t, None, x, y, w) for t, m, x, y, w in learn_rows])
    good &= check("塔1: マップ名なしで覚えても部屋 25・奥が 25 階", len(pkn.rooms) == 25 and max(r["floor"] for r in pkn.rooms.values()) == 25)
    # 1c. rate(): 覚えた表で座標だけの当たり率を出す
    pkr = md_pack.Pack()
    tr_ids = pkr.learn(learn_rows)
    pkr2 = md_pack.Pack()
    pkr2.learn(learn_rows)
    r_ok, r_bad, r_n = pkr2.rate([(t, x, y, w) for t, m, x, y, w in learn_rows], tr_ids)
    good &= check("塔1: 当たり率の計算 %.0f%%・外れ %.0f%%" % (r_ok * 100, r_bad * 100), r_ok == 1.0 and r_bad == 0.0)

    # 2. 塔(2マップ・同じ座標を使い回す)
    order2 = [rnd.randrange(25) for _ in range(50)]
    order2 = list(range(25)) + list(range(25))
    random.Random(3).shuffle(order2[:25])
    a, b = list(range(25)), list(range(25))
    random.Random(4).shuffle(a)
    random.Random(5).shuffle(b)
    order2 = a + b
    pk2 = md_pack.Pack()
    pk2.learn(run(order2, random.Random(11)))
    pk2.learn(run(order2, random.Random(12)))      # 2回覚えても部屋は増えない
    good &= check("塔2: 部屋が 50 個(実際 %d)" % len(pk2.rooms), len(pk2.rooms) == 50)
    test2 = run(order2, random.Random(13))
    tr2 = truth(order2, test2)
    c3 = pk2.follow([(t, x, y, w) for t, m, x, y, w in test2], start=pk2.entry)
    ok3, amb3, bad3 = floors_of(test2, pk2, c3, tr2)
    print("    入口から追った: 当たり %d・候補が複数 %d・外れ %d" % (ok3, amb3, bad3))
    good &= check("塔2: 入口から追えば全部当たる", bad3 == 0 and amb3 == 0)
    start = sum(1 for f in tr2 if f <= 30)        # 31 階の途中から見始める
    c4 = pk2.follow([(t, x, y, w) for t, m, x, y, w in test2[start:]])
    ok4, amb4, bad4 = floors_of(test2[start:], pk2, c4, tr2[start:])
    first_ok = next((i for i, cc in enumerate(c4) if len(cc) == 1), None)
    print("    31 階の途中から: 当たり %d・候補が複数 %d・外れ %d(1つに決まったのは %s 点目から)" % (ok4, amb4, bad4, first_ok))
    good &= check("塔2: 途中からでも外れは出ない(決まらない間は候補2つ・次のワープで決まる)", bad4 == 0 and amb4 < 200)

    # 2b. ワープの合図なし(座標の飛び方だけ)で追うと: 隣の枠へのワープ(13マス)を歩きと区別できない
    c6 = pk2.follow([(t, x, y) for t, m, x, y, w in test2], start=pk2.entry)
    ok6, amb6, bad6 = floors_of(test2, pk2, c6, tr2)
    print("    合図なし・座標の飛び方だけ: 当たり %d・候補が複数 %d・外れ %d" % (ok6, amb6, bad6))
    good &= check("塔2: ワープの合図が無くても外れ 1% 未満", bad6 < len(test2) * 0.01)

    # 3. 保存・読み直し・大きさ・速さ
    js = json.dumps(pk2.to_json(md="作りものの塔"), ensure_ascii=False)
    pk3 = md_pack.Pack.from_json(json.loads(js))
    c5 = pk3.follow([(t, x, y, w) for t, m, x, y, w in test2], start=pk3.entry)
    good &= check("保存して読み直しても同じ答え", [sorted(pk3.rooms[r]["floor"] for r in cc) for cc in c5] ==
                  [sorted(pk2.rooms[r]["floor"] for r in cc) for cc in c3])
    print("    パックの大きさ: %.1f KB(50 部屋)" % (len(js.encode()) / 1024))
    pts = [(t, x, y, w) for t, m, x, y, w in test2]
    t0 = time.perf_counter()
    for _ in range(5):
        pk3.follow(pts)
    dt = (time.perf_counter() - t0) / (5 * len(pts)) * 1e6
    print("    1点あたり %.1f マイクロ秒" % dt)
    good &= check("1点 1ミリ秒未満(画面読みは 0.3 秒に1回)", dt < 1000)

    print("合格" if good else "不合格")
    sys.exit(0 if good else 1)


if __name__ == "__main__":
    main()
