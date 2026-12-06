"""md_pack を、古城の部屋の形(abyss-castle の tools/locator/rooms-data.json)で試す作りものの通し試験。
python tools/sim_castle_pack.py <rooms-data.json のパス> [覚える回数=3]

- 部屋の形・元マップ・元マップ上の置き場所・つながりは rooms-data.json(古城の絆のデータから作った参考の値)。
  置き場所の候補が複数ある部屋(塔の枠など)は、同じマップの部屋どうしで重ならないよう順に割り当てる(本当の割り当ては未確認)。
- 通信つきの記録(マップ名+座標+ワープの合図)を、つながりをランダムにたどる歩きで作り、何回か覚えさせる。
- 別の歩きを「座標だけ」(マップ名なし)で追い、部屋が当たる割合を出す。つながりを使わない場合とも比べる。
ゲームの通信・画面には触らない。結果は数字だけ出す。
"""
import base64
import zlib
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import md_pack  # noqa: E402


def load(path):
    d = json.load(open(path, encoding="utf-8"))
    rooms, used = {}, {}
    for rid in sorted(d["rooms"], key=int):
        r = d["rooms"][rid]
        bits = base64.b64decode(r["walk"])
        w, h = r["w"], r["h"]
        cells = [(lx, ly) for ly in range(h) for lx in range(w) if bits[(ly * w + lx) >> 3] >> (7 - ((ly * w + lx) & 7)) & 1]
        k = used.get(r["map"], 0)
        used[r["map"]] = k + 1
        px, py = r["pos"][k % len(r["pos"])]
        game = [(px + lx, r["H"] - 1 - (py + ly)) for lx, ly in cells]
        if game:
            rooms[rid] = {"map": r["map"], "cells": game, "set": set(game), "name": r["name"]}
    nb = {}
    for a, b in d["links"]:
        if a in rooms and b in rooms:
            nb.setdefault(a, []).append(b)
            nb.setdefault(b, []).append(a)
    return rooms, nb


def walk(rooms, nb, rnd, hops, start):
    """部屋の中をランダムに歩き、つながりをたどってワープ。着く所は (出発の部屋, 着く部屋) ごとに決まった1マス。"""
    rows, truth, t, cur, prev = [], [], 0.0, start, None
    for _ in range(hops):
        r = rooms[cur]
        arr = random.Random(zlib.crc32(("%s>%s" % (prev, cur)).encode())).choice(r["cells"])
        x, y = arr
        first = True
        for _ in range(rnd.randint(15, 40)):
            rows.append((t, r["map"], x, y, 1 if (first and prev is not None) else 0))
            truth.append(cur)
            first = False
            opts = [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (x + dx, y + dy) in r["set"]]
            x, y = rnd.choice(opts) if opts else (x, y)
            t += 0.3
        t += 2.0
        nxt = nb.get(cur) or [cur]
        prev, cur = cur, rnd.choice(nxt)
    return rows, truth


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join("..", "abyss-castle", "tools", "locator", "rooms-data.json")
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    rooms, nb = load(path)
    start = next(k for k, v in rooms.items() if v["name"] == "橋")
    pk = md_pack.Pack()
    for i in range(runs):
        rows, _ = walk(rooms, nb, random.Random(100 + i), 400, start)
        pk.learn(rows)
    rows, truth = walk(rooms, nb, random.Random(999), 300, start)
    # 覚えた部屋 → 本当の部屋(いちばん多く重なるもの)
    to_true = {}
    for rid, r in pk.rooms.items():
        best = max(rooms, key=lambda k: len(rooms[k]["set"] & r["cells"]) if rooms[k]["map"] == r["map"] else -1)
        to_true[rid] = best
    seen = {to_true[r] for r in pk.rooms}
    print("部屋(本当 %d)のうち、覚えた記録で歩いたもの %d・覚えた部屋 %d・ワープ %d" % (len(rooms), len(seen), len(pk.rooms), len(pk.warps)))

    def score(cands, label):
        ok = amb = bad = skip = unk = 0
        for c, tr in zip(cands, truth):
            if tr not in seen:
                skip += 1
                continue
            got = {to_true[r] for r in c}
            if not got:
                unk += 1
            elif got == {tr}:
                ok += 1
            elif tr in got:
                amb += 1
            else:
                bad += 1
        n = ok + amb + bad + unk
        print("  %s: 1部屋に当たる %.1f%%・候補が複数 %.1f%%・分からない %.1f%%・外れ %.1f%%(%d 点。覚えていない部屋の %d 点は除く)" % (
            label, 100.0 * ok / n, 100.0 * amb / n, 100.0 * unk / n, 100.0 * bad / n, n, skip))

    score(pk.follow([(t, x, y, w) for t, m, x, y, w in rows], start=pk.entry), "座標+つながり(入口から・合図あり)")
    score(pk.follow([(t, x, y) for t, m, x, y, w in rows], start=pk.entry), "座標+つながり(入口から・合図なし)")
    mid = len(rows) // 3
    truth_all = truth
    truth = truth_all[mid:]
    score(pk.follow([(t, x, y, w) for t, m, x, y, w in rows[mid:]]), "座標+つながり(途中から・合図あり)")
    pk.build_xy()
    score([sorted(pk.where(x, y)) for t, m, x, y, w in rows[mid:]], "座標だけ(つながりを使わない)")


if __name__ == "__main__":
    main()
