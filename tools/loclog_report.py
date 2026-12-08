# -*- coding: utf-8 -*-
"""道のり記録(loc_core.py が残す .jsonl)をまとめる。読むだけ(元の記録は書きかえない)。
使い方: python tools/loclog_report.py <道のり記録フォルダ> [出力の json]
  出力(省略時は <フォルダ>/まとめ.json):
  ・maps    … マップ(階)ごと: 歩いたマス(歩ける所の材料。古城の rooms-data.json と同じ 1 ビット/マスの形: w, h, x0, y0, walk=base64)・
              ワープ(ここから → どこへ。出た座標と着いた座標・回数)・被ダメの種類と属性のまとめ・状態異常・見かけたモンスター
              → 一般公開版(画面の座標だけ)で「いまどの階か」を決める材料と、「その階に合わせた耐性・装備の提案」の材料
  ・screen  … 画面の座標の読み取りの成績: 読んだ回数・通信の座標と合っていた/違った・マップ移動の見つけ漏れ(通信のマップ移動の前後3秒に、画面で移動を判定したか)
"""
import base64
import glob
import json
import os
import sys
from collections import defaultdict


def cells(x0, y0, x1, y1):
    """歩きの始まりから終わりまでの、通ったマス(まっすぐ進んだとみなす)。"""
    n = max(abs(x1 - x0), abs(y1 - y0))
    if n == 0:
        return [(x0, y0)]
    return [(round(x0 + (x1 - x0) * i / n), round(y0 + (y1 - y0) * i / n)) for i in range(n + 1)]


def bitmap(cs):
    xs = [c[0] for c in cs]
    ys = [c[1] for c in cs]
    x0, y0 = min(xs), min(ys)
    w, h = max(xs) - x0 + 1, max(ys) - y0 + 1
    bits = bytearray((w * h + 7) // 8)
    for x, y in cs:
        i = (y - y0) * w + (x - x0)
        bits[i >> 3] |= 0x80 >> (i & 7)
    return {"x0": x0, "y0": y0, "w": w, "h": h, "n": len(cs), "walk": base64.b64encode(bytes(bits)).decode()}


def main():
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else os.path.join(src, "まとめ.json")
    rows = []
    for f in sorted(glob.glob(os.path.join(src, "*.jsonl"))):
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    rows.sort(key=lambda r: r.get("t", 0))
    walk = defaultdict(set)
    warps = defaultdict(int)
    dmg = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    ails = defaultdict(lambda: defaultdict(int))
    mobs = defaultdict(dict)
    md_of = {}
    pmoves, sjumps = [], []
    scr = {"read": 0, "ok": 0, "ng": 0, "nojudge": 0}
    for r in rows:
        ev, m = r.get("ev"), r.get("map") or ""
        if r.get("md") and m:
            md_of[m] = r["md"]
        if ev == "walk":
            walk[m].update(cells(r["x0"], r["y0"], r["x1"], r["y1"]))
        elif ev in ("stop", "enter") and r.get("x") is not None:
            walk[m].add((r["x"], r["y"]))
        elif ev == "map":
            walk[m].add((r["x"], r["y"]))
            fr = r.get("from") or {}
            if fr.get("map"):
                warps[(fr["map"], fr["x"], fr["y"], m, r["x"], r["y"])] += 1
            pmoves.append(r["t"])
        elif ev == "hit":
            a = dmg[m]["{}|{}".format(r.get("kind") or "種類不明", r.get("ele") or "属性不明")]
            a[0] += 1
            a[1] += r.get("dmg") or 0
            a[2] = max(a[2], r.get("dmg") or 0)
        elif ev == "ail":
            ails[m][r.get("ail") or "?"] += 1
        elif ev == "mob":
            mobs[m][str(r.get("cls"))] = r.get("name") or ""
        elif ev == "scr":
            scr["read"] += 1
            if r.get("ok") is None:
                scr["nojudge"] += 1
            elif r["ok"]:
                scr["ok"] += 1
            else:
                scr["ng"] += 1
        elif ev == "sjump":
            sjumps.append(r["t"])
    maps = {}
    for m in sorted(set(walk) | set(dmg) | set(mobs)):
        d = {"md": md_of.get(m, "")}
        if walk.get(m):
            d["walked"] = bitmap(walk[m])
        d["warps_out"] = [{"from": [k[1], k[2]], "to_map": k[3], "to": [k[4], k[5]], "n": n} for k, n in warps.items() if k[0] == m]
        if dmg.get(m):
            tot = sum(v[1] for v in dmg[m].values()) or 1
            d["dmg"] = sorted(([k, v[0], v[1], v[2], round(v[1] * 100 / tot, 1)] for k, v in dmg[m].items()), key=lambda x: -x[2])
        if ails.get(m):
            d["ail"] = dict(ails[m])
        if mobs.get(m):
            d["mobs"] = mobs[m]
        maps[m] = d
    # 画面で移動を判定したか: 通信のマップ移動の前後3秒に「sjump」があれば見つけた(画面の読み取りを動かしていた時間だけ数える)
    found = missed = 0
    if sjumps:
        t0, t1 = sjumps[0] - 60, sjumps[-1] + 60
        for t in pmoves:
            if t0 <= t <= t1:
                if any(abs(s - t) <= 3 for s in sjumps):
                    found += 1
                else:
                    missed += 1
    extra = sum(1 for s in sjumps if not any(abs(s - t) <= 3 for t in pmoves))
    out = {"rows": len(rows), "maps": maps,
           "screen": dict(scr, map_moves_found=found, map_moves_missed=missed, screen_jumps_without_map_move=extra)}
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("行 {} / マップ {} / 画面の読み {} (合った {}・違った {}) / マップ移動 見つけた {}・見落とし {}・画面だけ {}".format(
        len(rows), len(maps), scr["read"], scr["ok"], scr["ng"], found, missed, extra))
    for m, d in maps.items():
        top = "・".join("{}{}%".format(k.replace("|", "/"), p) for k, _, _, _, p in d.get("dmg", [])[:3])
        print("  {} {} 歩いたマス {} ワープ {} {}".format(m, d["md"], (d.get("walked") or {}).get("n", 0), len(d["warps_out"]), top))
    print("→", dst)


if __name__ == "__main__":
    main()
