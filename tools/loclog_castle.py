# -*- coding: utf-8 -*-
"""深淵の古城の答え合わせ: 道のり記録(通信から分かる本当の場所)を古城の「部屋 id」に直し、古城の現在地ツール(rooms.py)の判定と並べる。読むだけ。
  python tools/loclog_castle.py <道のり記録フォルダ(共有用の写しでもよい)> --castle <abyss-castle フォルダ> [--out 結果.json] [--rows N]

  変換の流れ(本当の場所):  1@ct_NN(古城のマップ。写しの番号 0oy1@… は外す)
      → 元マップ(abyss-castle の tools/research/ct.txt)→ その元マップにある部屋(tools/room-places.json)
      → 座標で1つに絞る(tools/locator/rooms.py の inside = 部屋の歩ける所に入るか)
  並べる相手:  画面の座標だけで決める rooms.py の step(いまいる部屋の候補, 飛ぶ前の座標, 着いた座標)。
      画面の読み取りが「飛んだ」と判定した行(sjump の frm → to)ごとに、通信のマップ移動の部屋と比べる。

  前提(**未確認**): 1@ct_NN は元マップを写したもので、座標は元マップと同じ(古城のツールの作りから見た推定。ゲームで確かめていない)。
  入力の「マップ名の頭の番号」(写しの番号 3文字)は tools/loclog_report.py の canon_map でそろえる。
  rooms.py には numpy が要る。無い・見つからないときは、部屋の絞り込み(座標)と rooms.py との比べは省いて、元マップの候補だけ出す。
"""
import glob
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from loclog_report import canon_map, SJUMP_WIN  # noqa: E402


def load_ct(path):
    """ct.txt: 「1@ct_00 yuno_fild01」の行 → {"1@ct_00": "yuno_fild01"}"""
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            p = line.split()
            if len(p) == 2:
                out[p[0]] = p[1]
    return out


def load_places(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_rooms(castle):
    """古城の tools/locator/rooms.py と rooms-data.json を読む。使えなければ None(numpy が無い・ファイルが無い)。"""
    d = os.path.join(castle, "tools", "locator")
    try:
        spec = importlib.util.spec_from_file_location("castle_rooms", os.path.join(d, "rooms.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.Rooms(os.path.join(d, "rooms-data.json"))
    except Exception as e:
        print("(rooms.py を読めないので、座標での絞り込みと rooms.py との比べは省きます: {})".format(e))
        return None


class Castle(object):
    def __init__(self, castle, rooms=True):
        self.ct = load_ct(os.path.join(castle, "tools", "research", "ct.txt"))
        self.places = load_places(os.path.join(castle, "tools", "room-places.json"))
        self.rooms = load_rooms(castle) if rooms else None
        self.by_map = {}
        for rid, p in self.places.items():
            self.by_map.setdefault(p.get("map"), []).append(str(rid))

    def name(self, rid):
        return (self.places.get(str(rid)) or {}).get("name", "")

    def where(self, m, x=None, y=None):
        """通信のマップ名 m・座標 (x, y) の部屋の候補。戻り値: (元マップ か None, [部屋 id], 絞れたか)
        元マップが分からない(ct.txt に無い)なら (None, [], False)。座標が無い・rooms.py が無いときは、元マップにある部屋を全部(絞れていない)。"""
        orig = self.ct.get(canon_map(m))
        if not orig:
            return None, [], False
        rids = self.by_map.get(orig, [])
        if self.rooms is None or x is None or y is None:
            return orig, rids, len(rids) == 1
        hit = [r for r in rids if r in self.rooms.R and self.rooms.inside(r, x, y)]
        return orig, (hit or rids), bool(hit)


def load_rows(folder):
    rows = []
    for f in sorted(glob.glob(os.path.join(folder, "*.jsonl"))):
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    rows.append(r)
    rows.sort(key=lambda r: r.get("t", 0))
    return rows


def convert(rows, castle):
    """戻り値: {"arrivals": 通信のマップ移動ごとの本当の部屋, "compare": 画面の飛びごとの比べ, "summary": …}"""
    arrivals = []
    for r in rows:
        if r.get("ev") == "map" and r.get("x") is not None:
            orig, rids, sure = castle.where(r.get("map"), r["x"], r["y"])
            if orig is None:
                continue
            arrivals.append({"t": r["t"], "c": r.get("c") or "", "map": canon_map(r["map"]), "orig": orig, "x": r["x"], "y": r["y"],
                             "rooms": rids, "names": [castle.name(i) for i in rids], "narrowed": sure})
    R = castle.rooms
    cur, compare = {}, []
    used = set()
    for r in rows:
        c = r.get("c") or ""
        if r.get("ev") == "enter":
            cur[c] = set(R.start) if R is not None else set()      # 入ったときは「橋」から(rooms.py の初期状態)
        elif r.get("ev") == "sjump":
            frm, to = r.get("frm"), r.get("to")
            near = [a for a in arrivals if a["c"] == c and abs(a["t"] - r["t"]) <= SJUMP_WIN]
            truth = near[0] if near else None
            if truth:
                used.add(id(truth))
            py, kind = None, "rooms.py なし"
            if R is not None and to:
                state = cur.get(c) or set(R.R)
                py, kind = R.step(state, tuple(frm) if frm else None, tuple(to))
                cur[c] = set(py)
            row = {"t": r["t"], "c": c, "frm": frm, "to": to, "kind": kind, "rooms_py": sorted(py, key=int) if py is not None else None,
                   "truth": truth["rooms"] if truth else None}
            if truth is None:
                row["result"] = "通信に飛びなし(画面だけの飛び)"
            elif py is None:
                row["result"] = "比べられない"
            elif set(truth["rooms"]) & set(py):
                row["result"] = "合い(一意)" if set(truth["rooms"]) == set(py) and len(py) == 1 else "合い(候補に入っている)"
            else:
                row["result"] = "違い"
            compare.append(row)
    missed = [a for a in arrivals if id(a) not in used]
    sm = {}
    for row in compare:
        sm[row["result"]] = sm.get(row["result"], 0) + 1
    return {"arrivals": arrivals, "compare": compare,
            "summary": {"arrivals": len(arrivals), "arrivals_narrowed": sum(1 for a in arrivals if a["narrowed"]), "screen_jumps": len(compare),
                        "result": sm, "arrivals_without_screen_jump": len(missed),
                        "assumption": "1@ct_NN の座標 = 元マップの座標(未確認)"}}


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    opt = {sys.argv[i]: sys.argv[i + 1] for i in range(1, len(sys.argv) - 1) if sys.argv[i].startswith("--")}
    if not a or "--castle" not in opt:
        print(__doc__)
        return 2
    cs = Castle(opt["--castle"])
    out = convert(load_rows(a[0]), cs)
    s = out["summary"]
    print("通信のマップ移動(古城のマップ) {} 件(座標で部屋が絞れた {}) / 画面の飛び {} 件: {} / 画面の飛びが無かった到着 {}".format(
        s["arrivals"], s["arrivals_narrowed"], s["screen_jumps"], "・".join("{} {}".format(k, v) for k, v in s["result"].items()) or "なし", s["arrivals_without_screen_jump"]))
    for row in out["compare"][:int(opt.get("--rows", 20))]:
        print("  {:.0f} {} {}→{} 本当={} rooms.py={}[{}] {}".format(row["t"], row["c"], row["frm"], row["to"], row["truth"], row["rooms_py"], row["kind"], row["result"]))
    if "--out" in opt:
        with open(opt["--out"], "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print("→", opt["--out"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
