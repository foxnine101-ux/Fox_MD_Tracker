"""MDパック(試作): 歩いた記録から「どの階・どの部屋か」を当てる表を作り、座標だけで今いる所を当てる。

ねらい
- 古城・ネバーエンドタワー・星座の塔のように、同じ形の部屋(階)がいくつも並び、ワープでつながっている MD 用。
- 作る側(開発者の PC): 通信から読んだ「マップ名 + 座標」の記録(現在位置(試験)の CSV と同じ形)を渡すと、
  部屋(=ワープとワープの間に歩いたマスのかたまり)・ワープのつながり・入口から何個目か(塔なら何階か)を自動で作る。
  Claude も通信の中身もパックには入らない。入るのは「歩いたマス」と「ワープの前後の座標」だけ(ゲームの地図データ .gat は入れない)。
- 使う側(公開版・通信なし): 画面から読んだ座標だけを順に渡すと、パックとつながりから今の部屋・階を返す。
  座標だけでは決まらないとき(別のマップで同じ座標が使われているなど)は、直前の部屋からワープでつながる部屋を優先する。

標準ライブラリだけ。1件の判定は部屋の数に比例する軽い計算(ワープのあとだけ全部屋を見る)。
"""
import base64
import json

WALK = 10        # 1秒に歩けるマスの目安(これを超えて飛んだらワープとみなす。古城の現在地ツールと同じ)
SLACK = 3        # 読み取りのずれ・斜め歩きのゆとり
NEAR = 1         # 歩いたマスを太らせる幅(通った所の脇も同じ部屋とみなす。隣の階と壁1枚でくっつかないよう小さめ)
MIN_PTS = 3      # これより少ない点のかたまりは、通りすがり(読み込み中の残り)として部屋にしない
LOBBY_CELLS = 12  # 塔の入口(待合所)とみなす小ささ(歩いたマスの数)。ネバーエンドタワーの待合所は 3 マス(2026-12-08 の実機の表)


def _key(m, x, y):
    return (m or "?", int(x), int(y))


def jumps(rows):
    """記録 [(t, map, x, y[, warp]), …](時刻順)を、ワープの間ごとの区切りに分ける。
    5つ目(warp)が付いている記録は、それを正とする(通信の 0091/0092 や、現在地ツールの「読み込み画面のあとに座標が変わった」)。
    付いていない記録は、マップ名が変わった / 歩きで届く距離を超えて座標が飛んだ、でワープとみなす。
    届く距離は時間で増やすが 1.5 秒で頭打ち(止まっていたあとのクリック歩き(最大 15 マスほど)をワープと間違えないよう、
    逆に 18 マスより近い同じマップの中のワープは見落とす → だから通信・読み込み画面の合図があればそちらを使う)。"""
    flagged = any(len(r) > 4 and r[4] is not None for r in rows)
    segs, cur, prev = [], [], None
    for r in rows:
        t, m, x, y = r[0], r[1] or "?", int(r[2]), int(r[3])
        if prev is not None:
            pt, pm, px, py = prev
            if flagged:
                cut = bool(len(r) > 4 and r[4]) or m != pm
            else:
                reach = min(max(t - pt, 0.3), 1.5) * WALK + SLACK
                cut = m != pm or max(abs(x - px), abs(y - py)) > reach
            if cut:
                segs.append(cur)
                cur = []
        cur.append((t, m, x, y))
        prev = (t, m, x, y)
    if cur:
        segs.append(cur)
    return segs


def _grow(cells, r=NEAR):
    out = set()
    for m, x, y in cells:
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                out.add((m, x + dx, y + dy))
    return out


class Pack(object):
    """部屋: id → {map, cells(set of (x,y)), n, floor}。ワープ: (from, to) → 回数。"""

    def __init__(self, min_pts=MIN_PTS):
        self.min_pts = min_pts    # 部屋にする最低の点の数(通信の正確な記録なら 1 でよい。画面読みは読み込み中の残りを捨てるため 3)
        self.tower = False        # 塔(区切りが「階」)なら True: 入口が待合所なら 0 階(=入口)にして、最初の本当の階を 1 階にする
        self.rooms = {}
        self.warps = {}
        self.entry = None
        self._seq = 0
        self._index = {}          # (map, x, y) → set(部屋id)  太らせたマス
        self._arrive = {}         # (map, x, y) → 部屋id  ワープで着いたマス(同じ出入口から入れば同じ部屋。歩いたマスが重ならなくてもまとめる)

    # ---------- 作る ----------
    def _new_room(self, m):
        self._seq += 1
        rid = "R%d" % self._seq
        self.rooms[rid] = {"map": m, "cells": set(), "n": 0, "floor": None}
        return rid

    def _add_cells(self, rid, pts):
        r = self.rooms[rid]
        for _, m, x, y in pts:
            r["cells"].add((x, y))
        for c in _grow({(r["map"], x, y) for x, y in r["cells"]}):
            self._index.setdefault(c, set()).add(rid)

    def seg_begin(self, m, x, y, prev=None, first=False, visited=None):
        """ワープで着いた(または記録の始まりの)1点目。部屋はまだ決めない(短い通りすがりを部屋にしないため)。
        visited = この回ですでにいた部屋(塔だけ渡す)。そこへ戻るワープ(塔を出るときに下の階へ戻される など)はつながりにしない。
        返す: 区切りの状態 {map, ax, ay, prev(直前の部屋), first(入口から入ったか), pts, rid}。
        部屋が決まると edge(足したつながり)・door(足した出入口)が入る(MD を出るワープだったと分かったら drop_arrival で取り消す)。"""
        return {"map": m or "?", "ax": int(x), "ay": int(y), "prev": prev, "first": first, "pts": [], "rid": None,
                "visited": visited, "edge": None, "door": None}

    def seg_add(self, st, x, y):
        """区切りに1点足す。MIN_PTS 点たまったところで部屋を決め(同じ出入口 > 歩いたマスの重なり > 新しい部屋)、
        そのあとは歩いたマスを足していく。部屋が決まっていれば部屋id を返す(まだなら None)。"""
        m, x, y = st["map"], int(x), int(y)
        if st["rid"] is None:
            st["pts"].append((x, y))
            if len(st["pts"]) < self.min_pts:
                return None
            hit = {}
            for px, py in st["pts"]:
                for rid in self._index.get((m, px, py), ()):
                    hit[rid] = hit.get(rid, 0) + 1
            ax, ay = st["ax"], st["ay"]
            same_door = next((self._arrive[(m, ax + dx, ay + dy)] for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                              if (m, ax + dx, ay + dy) in self._arrive), None)
            rid = same_door or (max(hit, key=hit.get) if hit else self._new_room(m))
            st["rid"] = rid
            back = rid in (st.get("visited") or ())          # 塔: この回ですでにいた部屋へ戻った(出口のワープ) → 出入口・つながりにしない
            if st["prev"] is not None and not back and (m, ax, ay) not in self._arrive:
                self._arrive[(m, ax, ay)] = rid
                st["door"] = (m, ax, ay)
            self._add_cells(rid, [(0, m, px, py) for px, py in st["pts"]])
            self.rooms[rid]["n"] += 1
            if st["prev"] is None:
                if st["first"]:
                    self.entry = self.entry or rid
            elif st["prev"] != rid and not back:
                self.warps[(st["prev"], rid)] = self.warps.get((st["prev"], rid), 0) + 1
                st["edge"] = (st["prev"], rid)
            st["pts"] = []
            self._floors()
            self._xy_dirty()
            return rid
        r = self.rooms[st["rid"]]
        if (x, y) not in r["cells"]:
            r["cells"].add((x, y))
            for c in _grow({(m, x, y)}):
                self._index.setdefault(c, set()).add(st["rid"])
            self._xy_dirty()
        return st["rid"]

    def drop_arrival(self, st):
        """区切り st のワープを「MD を出るときのワープ」として取り消す(足したつながりと出入口を外す)。取り消したら True。"""
        done = False
        e = st.get("edge")
        if e and e in self.warps:
            self.warps[e] -= 1
            if self.warps[e] <= 0:
                del self.warps[e]
            done = True
        d = st.get("door")
        if d and self._arrive.get(d) == st.get("rid"):
            del self._arrive[d]
            done = True
        st["edge"] = st["door"] = None
        if done:
            self._floors()
        return done

    def _xy_dirty(self):
        if hasattr(self, "_xy"):
            del self._xy

    def learn(self, rows, first=True):
        """1回分の記録(マップ名つき)を足す。同じマップで歩いたマスが重なる区切りは同じ部屋にまとめる。
        first=True なら記録の始まり = 入口(MD に入ったところ)とみなす。
        返り値: 記録の各点がどの部屋になったか(短すぎて部屋にしなかった点は None)。"""
        prev, out = None, []
        for i, seg in enumerate(jumps(rows)):
            if len(seg) < self.min_pts:
                out += [None] * len(seg)
                continue
            st = self.seg_begin(seg[0][1], seg[0][2], seg[0][3], prev, first and prev is None)
            for _, _, x, y in seg:
                self.seg_add(st, x, y)
            prev = st["rid"]
            out += [prev] * len(seg)
        return out

    def lobby(self):
        """塔の入口が待合所か: 塔で、入口の部屋が小さい(LOBBY_CELLS マス以下)か、入口から行く部屋がどれも別のマップ。
        ネバーエンドタワーは待合所(○○○8@never)から 1 階(○○○1@never)へワープする(2026-11-29 の動作ログ・6回とも同じ)。"""
        if not self.tower or not self.entry or self.entry not in self.rooms:
            return False
        e = self.rooms[self.entry]
        nxt = [self.rooms[b]["map"] for a, b in self.warps if a == self.entry and b in self.rooms]
        return len(e["cells"]) <= LOBBY_CELLS or bool(nxt and all(m != e["map"] for m in nxt))

    def _floors(self):
        """入口から何回ワープしたか(いちばん少ない回数)= 階。塔なら「何階」、古城なら「入口から何部屋目」。
        塔の入口が待合所(lobby)なら入口は 0(画面では「入口」)にして、最初の本当の階を 1 階にする。
        区画(古城・ghc4th など)は入口の部屋も 1 つ目の区画なので 1 のまま。"""
        for r in self.rooms.values():
            r["floor"] = None
        if not self.entry or self.entry not in self.rooms:
            return
        nxt = {}
        for a, b in self.warps:
            nxt.setdefault(a, []).append(b)
        self.rooms[self.entry]["floor"] = 0 if self.lobby() else 1
        q = [self.entry]
        while q:
            a = q.pop(0)
            for b in nxt.get(a, ()):
                if self.rooms[b]["floor"] is None:
                    self.rooms[b]["floor"] = self.rooms[a]["floor"] + 1
                    q.append(b)

    # ---------- 座標だけで当てる ----------
    TWIN = 0.5   # 外枠がこれ以上重なる部屋どうしは「同じ形の部屋かもしれない」とみなす

    def build_xy(self):
        """座標だけの索引を作る(使う側で1回だけ)。
        同じ形の部屋(別のマップで同じ座標を使う塔の階など)は、それぞれの記録でたまたま歩いたマスが違うだけで
        片方に決めてしまわないよう、外枠が大きく重なる部屋どうしを「双子」として、片方に当たればもう片方も候補に残す。"""
        self._xy = {}
        for (m, x, y), rids in self._index.items():
            self._xy.setdefault((x, y), set()).update(rids)
        box = {}
        for rid, r in self.rooms.items():
            xs = [x for x, _ in r["cells"]]
            ys = [y for _, y in r["cells"]]
            box[rid] = (min(xs), min(ys), max(xs), max(ys))
        self._twins = {}
        ids = sorted(box)
        for i, a in enumerate(ids):
            ax0, ay0, ax1, ay1 = box[a]
            for b in ids[i + 1:]:
                bx0, by0, bx1, by1 = box[b]
                ix = min(ax1, bx1) - max(ax0, bx0) + 1
                iy = min(ay1, by1) - max(ay0, by0) + 1
                if ix <= 0 or iy <= 0:
                    continue
                inter = ix * iy
                small = min((ax1 - ax0 + 1) * (ay1 - ay0 + 1), (bx1 - bx0 + 1) * (by1 - by0 + 1))
                if inter >= self.TWIN * small:
                    self._twins.setdefault(a, set()).add(b)
                    self._twins.setdefault(b, set()).add(a)

    def where(self, x, y, prev=None):
        """座標だけ(マップ名なし)→ 候補の部屋id の集合(歩いたマスの近く+その双子)。どこにも当たらなければ空(=分からない)。
        prev(直前にいたかもしれない部屋の集合)からワープでつながる部屋があれば、それだけに絞る。"""
        if not hasattr(self, "_xy"):
            self.build_xy()
        hit = self._xy.get((x, y), set())
        cand = set(hit)
        for r in hit:
            cand |= self._twins.get(r, set())
        if prev and len(cand) > 1:
            linked = {r for r in cand if any((p, r) in self.warps for p in prev)}
            if linked:
                cand = linked
        return cand

    def rate(self, rows, truth):
        """座標だけで追ったときに、正しい部屋1つに決まった点の割合(0〜1)と、外れ(正解が候補に無い)の割合。
        rows は (t, x, y[, warp])、truth は各点の正しい部屋id(None は数えない)。"""
        got = self.follow(rows)
        n = ok = bad = 0
        for c, tr in zip(got, truth):
            if tr is None:
                continue
            n += 1
            if c == [tr]:
                ok += 1
            elif tr not in c:
                bad += 1
        return (ok / n if n else None), (bad / n if n else None), n

    def step(self, state, x, y, warped, flagged=True):
        """座標だけで追う1歩。state(いるかもしれない部屋の集合。None/空 = 分からない)→ 新しい state。
        - ワープでない間は、同じ部屋にいるはずなので、点ごとの候補と重ねて絞る(歩くほど決まる)。
        - ワープのあとは、直前の候補からワープでつながる部屋を優先する。
        - 合図なし(flagged=False)で、今の候補のどの部屋の外にも出たときもワープとみなす(近い枠へのワープの見落とし対策)。"""
        here = self.where(x, y, None)
        if not state:
            return here
        if warped:
            return self.where(x, y, state) or here
        keep = state & here
        if keep:
            return keep
        if here and not flagged:
            return self.where(x, y, state) or here
        return state

    def follow(self, rows, start=None):
        """座標だけの記録 [(t, x, y[, warp]), …] を順に追って、各点の候補の部屋id のリスト(並べたもの)を返す。
        最初は全部屋(start を渡せばその部屋から)。warp が無い記録は座標の飛び方でワープを見る。"""
        if not hasattr(self, "_xy"):
            self.build_xy()
        flagged = any(len(r) > 3 and r[3] is not None for r in rows)
        out, state, prev = [], ({start} if start else None), None
        for r in rows:
            t, x, y = r[0], int(r[1]), int(r[2])
            if prev is None:
                warped = False
            elif flagged:
                warped = bool(len(r) > 3 and r[3])
            else:
                warped = max(abs(x - prev[1]), abs(y - prev[2])) > min(max(t - prev[0], 0.3), 1.5) * WALK + SLACK
            state = self.step(state, x, y, warped, flagged)
            out.append(sorted(state))
            prev = (t, x, y)
        return out

    # ---------- 保存(JSON) ----------
    def to_json(self, md=""):
        rooms = []
        for rid, r in sorted(self.rooms.items(), key=lambda kv: int(kv[0][1:])):
            xs = [x for x, _ in r["cells"]]
            ys = [y for _, y in r["cells"]]
            x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
            w, h = x1 - x0 + 1, y1 - y0 + 1
            bits = bytearray((w * h + 7) // 8)
            for x, y in r["cells"]:
                i = (y - y0) * w + (x - x0)
                bits[i >> 3] |= 1 << (i & 7)
            rooms.append({"id": rid, "map": r["map"], "floor": r["floor"], "n": r["n"], "box": [x0, y0, w, h],
                          "mask": base64.b64encode(bytes(bits)).decode()})
        return {"v": 1, "md": md, "entry": self.entry, "tower": self.tower, "rooms": rooms,
                "warps": [[a, b, n] for (a, b), n in sorted(self.warps.items())]}

    @classmethod
    def from_json(cls, d):
        p = cls()
        for r in d.get("rooms") or []:
            x0, y0, w, h = r["box"]
            bits = base64.b64decode(r["mask"])
            cells = {(x0 + i % w, y0 + i // w) for i in range(w * h) if bits[i >> 3] >> (i & 7) & 1}
            p.rooms[r["id"]] = {"map": r["map"], "cells": set(), "n": r.get("n", 0), "floor": r.get("floor")}
            p._add_cells(r["id"], [(0, r["map"], x, y) for x, y in cells])
            p._seq = max(p._seq, int(r["id"][1:]))
        p.warps = {(a, b): n for a, b, n in d.get("warps") or []}
        p.entry = d.get("entry")
        p.tower = bool(d.get("tower"))
        return p


def load_csv(path):
    """現在位置(試験)の CSV(t,char,map,md,x,y,moving)→ [(t, map, x, y), …]。"""
    import csv
    out = []
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            try:
                out.append((float(r["t"]), r["map"], int(r["x"]), int(r["y"])))
            except (KeyError, ValueError):
                pass
    return out


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("使い方: python md_pack.py <座標記録.csv>… <出力.json>")
        sys.exit(1)
    pk = Pack()
    for p in sys.argv[1:-1]:
        pk.learn(load_csv(p))
    with open(sys.argv[-1], "w", encoding="utf-8") as f:
        json.dump(pk.to_json(), f, ensure_ascii=False)
    fl = sorted((r["floor"] or 0) for r in pk.rooms.values())
    print("部屋 %d・ワープ %d・いちばん奥 %s" % (len(pk.rooms), len(pk.warps), fl[-1] if fl else "-"))
