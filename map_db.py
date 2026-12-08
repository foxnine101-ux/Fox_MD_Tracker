"""マップの DB(試験): MD の中で歩いた記録から「部屋・階」の表を自動で作り、階ごとに受けたダメージを貯める。

- 置き場所: この PC の「MDマップ.db」(SQLite。Python に最初から入っている)。配らない・GitHub に入れない。
- 中身: 歩いたマス・ワープのつながり・ワープで着いたマス(=出入口)・部屋ごとの被ダメ/状態異常・回ごとの「座標だけで当たったか」の数。
  ゲームの地図データ(.gat)・Claude・通信の中身そのものは入れない。
- 1回目に MD を通しで歩くと部屋(塔なら階)の表ができ、2回目からは「いま○階」が出る(md_pack.Pack の出入口と歩いたマスで当てる)。
- 公開版(通信なし・画面の座標だけ)の試験として、前の回までの表を使って「座標だけで当てたら当たったか」も同時に数える。
- 人に渡すとき用に、表だけを小さい JSON に書き出せる(md_pack.Pack.to_json。被ダメ・キャラ名は入れない)。

動き: 通信を読むスレッドから pos()/hit()/ail() が呼ばれる(すぐ返す。DB への書き込みは flush() でまとめて)。
"""
import json
import os
import re
import sqlite3
import threading
import time

import md_pack

MD_WAIT = 20          # MD の名前(02CD)を待つ秒数。届かなければ最初のマップ名で表を分ける
FLUSH_SEC = 10
HIT_KEEP_DAYS = 120
# ワープの通信が来ない MD(1マップの中をワープで区切る所)用: 歩きの通信(0087 の出発点・行き先・サーバーの時刻)から
# 「いまいるはずの所」を出し、そこにいなければワープとみなす。
WALK_MS = 150         # 歩く速さが分からないときの 1マスの時間(ミリ秒)
CURVE = 1.3           # 着いたはずの時間の余裕(壁を回る道は線より長い。遅くなる状態異常は 00B0 変数0 の速さで見る)
SLACK_MS = 300
OFF = 3               # 歩いている途中のクリックで、前の道(まっすぐの線・ななめ先の道)からこのマスより遠ければワープ
FAST = 0.6            # 速くなる支援の分(分かっている速さの 1/0.6 倍までは歩ける)
LOG_MAX = 3           # 1回の中で「ワープを受け取った・跳んだ」を動作ログに出す回数

SCHEMA = """
CREATE TABLE IF NOT EXISTS packs(md TEXT PRIMARY KEY, label TEXT, entry TEXT, seq INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS rooms(md TEXT, rid TEXT, map TEXT, n INTEGER, PRIMARY KEY(md, rid));
CREATE TABLE IF NOT EXISTS cells(md TEXT, rid TEXT, x INTEGER, y INTEGER, PRIMARY KEY(md, rid, x, y));
CREATE TABLE IF NOT EXISTS warps(md TEXT, a TEXT, b TEXT, n INTEGER, PRIMARY KEY(md, a, b));
CREATE TABLE IF NOT EXISTS doors(md TEXT, map TEXT, x INTEGER, y INTEGER, rid TEXT, PRIMARY KEY(md, map, x, y));
CREATE TABLE IF NOT EXISTS hits(md TEXT, rid TEXT, t INTEGER, char TEXT, src TEXT, skill TEXT, skid INTEGER,
                                ele TEXT, kind TEXT, dmg INTEGER, gear TEXT);
CREATE INDEX IF NOT EXISTS hits_md ON hits(md, rid);
CREATE TABLE IF NOT EXISTS ails(md TEXT, rid TEXT, t INTEGER, char TEXT, ail TEXT);
CREATE TABLE IF NOT EXISTS runs(md TEXT, t0 INTEGER, t1 INTEGER, char TEXT, pts INTEGER, ok INTEGER, multi INTEGER,
                                bad INTEGER, unknown INTEGER, rooms INTEGER, new_rooms INTEGER);
"""


def _cheb(a, b):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def _rpath(S, D):
    """RO の歩き方の道(障害物がなければ、ななめに進んでから縦か横にまっすぐ)。"""
    x, y = S
    out = [(x, y)]
    while (x, y) != tuple(D):
        x += (D[0] > x) - (D[0] < x)
        y += (D[1] > y) - (D[1] < y)
        out.append((x, y))
    return out


def _warped(w, src, tick, now, how):
    """ワープの通信なしで動いたか。w = 前の歩き {s, d, tick, t, spd}(止まっていれば s == d)。
    返す: (ワープとみなすか, 理由, マス数)。
    - 着いたはずの時間がたっている(または止まっていた) → 行き先(止まった所)と2マス以上違えばワープ
    - まだ歩いている途中 → 出発点から、その時間で歩ける以上に離れている・行き先を通り越して3マス以上先(出発点から行き先より2マス以上遠い)・前の道(まっすぐの線と RO のななめ先の道)から OFF マスより遠い
    飛ばされた(01FF)は位置を直すだけ(ワープにしない)。"""
    if w is None or src is None:
        return False, "", 0
    if tick is not None and w["tick"] is not None and 0 <= tick - w["tick"] < 600000:
        dt = tick - w["tick"]                           # どちらも歩きの通信 → サーバーの時刻で比べる(通信の遅れが入らない)
    else:
        dt = max(0.0, (now - w["t"]) * 1000)
    spd = max(w["spd"] or WALK_MS, 40)
    S, D = w["s"], w["d"]
    n, dg = _cheb(S, D), min(abs(S[0] - D[0]), abs(S[1] - D[1]))
    if how == "slide":                                   # 飛ばされた(01FF)は位置を直すだけ
        return False, "", 0
    if dt >= spd * (n + 0.4 * dg) * CURVE + SLACK_MS or n == 0:
        d = _cheb(src, D)
        return d >= 2, "止まっているはずの所", d
    reach = dt / (spd * FAST) + 2
    d0 = _cheb(src, S)
    off = min(_cheb(src, c) for c in _line(S[0], S[1], D[0], D[1]) + _rpath(S, D))
    if d0 > reach:
        return True, "歩ける距離より遠い", d0
    if d0 >= n + 2 and _cheb(src, D) >= 3:
        return True, "行き先を通り越した", _cheb(src, D)
    if off > OFF:
        return True, "前の道から遠い", off
    return False, "", 0


def _unit(md, label=""):
    """表の区切りの呼び方: 塔(タワー)は「階」、それ以外(1マップをワープで区切る MD・古城など)は「区画」。"""
    return "階" if re.search("塔|タワー|tower", (md or "") + (label or ""), re.I) else "区画"


def _base_key(m):
    """MD の名前が分からないときの表の名前: 「1@tower」→「@tower」(何番目の写しかは外す)。"""
    return re.sub(r"^\d+@", "@", m or "?")


def _line(x0, y0, x1, y1):
    """2点の間のマス(両端を含む。斜めにも1歩で進む RO の歩き方に合わせて、長いほうの差の数+1 個)。遠すぎる(40マス超)ときは間を足さない。"""
    n = max(abs(x1 - x0), abs(y1 - y0))
    if n == 0 or n > 40:
        return [(x0, y0), (x1, y1)]
    return [(x0 + round((x1 - x0) * i / n), y0 + round((y1 - y0) * i / n)) for i in range(n + 1)]


class MapDB(object):
    def __init__(self, path, log=None):
        self.path = path
        self.log = log or (lambda *a: None)
        self.lock = threading.RLock()
        self.packs = {}            # md → Pack
        self.dirty = set()
        self.labels = {}
        self.runs = {}             # 接続 → 回の状態
        self.q_hits, self.q_ails, self.q_runs = [], [], []
        self.t_flush = time.time()
        self.ok = True
        try:
            self.db = sqlite3.connect(path, check_same_thread=False, timeout=5)
            self.db.executescript(SCHEMA)
            self.db.execute("DELETE FROM hits WHERE t < ?", (int(time.time()) - HIT_KEEP_DAYS * 86400,))
            self.db.commit()
        except sqlite3.Error as e:
            self.ok = False
            self.db = None
            self.log("[マップDB] 開けませんでした: {}".format(e))

    # ---------- 表の読み書き ----------
    def pack(self, md):
        p = self.packs.get(md)
        if p is not None:
            return p
        p = md_pack.Pack(min_pts=1)          # 通信の座標は正確なので、ワープで着いて1歩でも部屋にする
        if self.db is not None:
            with self.lock:
                row = self.db.execute("SELECT label, entry, seq FROM packs WHERE md=?", (md,)).fetchone()
                if row:
                    self.labels[md] = row[0] or ""
                    p.entry, p._seq = row[1], row[2] or 0
                    cells = {}
                    for rid, x, y in self.db.execute("SELECT rid, x, y FROM cells WHERE md=?", (md,)):
                        cells.setdefault(rid, []).append((x, y))
                    for rid, m, n in self.db.execute("SELECT rid, map, n FROM rooms WHERE md=?", (md,)):
                        p.rooms[rid] = {"map": m, "cells": set(), "n": n, "floor": None}
                        p._add_cells(rid, [(0, m, x, y) for x, y in cells.get(rid, ())])
                    p.warps = {(a, b): n for a, b, n in self.db.execute("SELECT a, b, n FROM warps WHERE md=?", (md,))}
                    p._arrive = {(m, x, y): rid for m, x, y, rid in self.db.execute("SELECT map, x, y, rid FROM doors WHERE md=?", (md,))}
                    p._floors()
        self.packs[md] = p
        return p

    def _save_pack(self, md):
        p = self.packs.get(md)
        if p is None or self.db is None:
            return
        d = self.db
        d.execute("INSERT OR REPLACE INTO packs VALUES(?,?,?,?,?)", (md, self.labels.get(md, ""), p.entry, p._seq, int(time.time())))
        for t in ("rooms", "cells", "warps", "doors"):
            d.execute("DELETE FROM {} WHERE md=?".format(t), (md,))
        d.executemany("INSERT INTO rooms VALUES(?,?,?,?)", [(md, rid, r["map"], r["n"]) for rid, r in p.rooms.items()])
        d.executemany("INSERT INTO cells VALUES(?,?,?,?)", [(md, rid, x, y) for rid, r in p.rooms.items() for x, y in r["cells"]])
        d.executemany("INSERT INTO warps VALUES(?,?,?,?)", [(md, a, b, n) for (a, b), n in p.warps.items()])
        d.executemany("INSERT INTO doors VALUES(?,?,?,?,?)", [(md, m, x, y, rid) for (m, x, y), rid in p._arrive.items()])

    def flush(self, force=False):
        """たまった分を DB に書く(10秒に1回・回の終わり)。"""
        if self.db is None or (not force and time.time() - self.t_flush < FLUSH_SEC):
            return
        with self.lock:
            self.t_flush = time.time()
            if not (self.dirty or self.q_hits or self.q_ails or self.q_runs):
                return
            try:
                for md in list(self.dirty):
                    self._save_pack(md)
                self.db.executemany("INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)", self.q_hits)
                self.db.executemany("INSERT INTO ails VALUES(?,?,?,?,?)", self.q_ails)
                self.db.executemany("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?)", self.q_runs)
                self.db.commit()
                self.dirty.clear()
                self.q_hits, self.q_ails, self.q_runs = [], [], []
            except sqlite3.Error as e:
                self.log("[マップDB] 書けませんでした: {}".format(e))

    # ---------- 通信から(読むスレッド) ----------
    def pos(self, key, char, m, x, y, warp, md_name="", now=None, src=None, tick=None, speed=None, how=None):
        """自分の位置。warp=True はマップ移動の通信(0091/0092/0AC7。同じマップの中のワープも)。
        src = いま実際にいるマス(歩きはじめ 0087 の出発点・止まった 0088/01FF の位置)、tick = 0087 のサーバーの時刻(ミリ秒)、
        speed = 1マスの時間(ミリ秒)、how = "walk"(0087)/"stop"(0088)/"slide"(01FF)/"login"(02EB)。
        分かるときだけ、いるはずの所にいなければワープとみなす(同じマップの中のワープで通信が来ない MD 用。_warped)。"""
        now = now or time.time()
        with self.lock:
            r = self.runs.get(key)
            if not m or "@" not in m:
                if r:
                    self._end(key)
                return
            if r is not None and md_name and r.get("md_name") and md_name != r["md_name"]:
                self._end(key)                       # 別の MD に入りなおした
                r = None
            if r is not None and not r["char"] and char:
                r["char"] = char                     # 名前がまだ分からないうちに始まった回(ログイン直後など)
            if r is None or (warp and char and r["char"] != char):
                if r:
                    self._end(key)
                r = self.runs[key] = {"char": char, "t0": now, "first_map": m, "md": None, "buf": [],
                                      "entered": bool(warp), "seg": None, "prev": None, "rid": None,
                                      "state": None, "snap": None, "pts": 0, "ok": 0, "multi": 0, "bad": 0, "unk": 0,
                                      "rooms": set(), "new": 0, "jumps": 0, "warps_in": 0}
            r["t"] = now
            if r["md"] is None:
                if md_name or now - r["t0"] > MD_WAIT:
                    self._start(r, md_name)
                else:
                    r["buf"].append((m, x, y, warp, (src, tick, speed, how, now)))
                    return
            self._feed(r, m, x, y, warp, (src, tick, speed, how, now))

    def _start(self, r, md_name):
        md = md_name or _base_key(r["first_map"])
        r["md"], r["md_name"] = md, md_name
        if md_name:
            self.labels[md] = md_name
        p = self.pack(md)
        r["n0"] = len(p.rooms)
        r["snap"] = md_pack.Pack()           # 「座標だけ」の試験用: この回の前までの表の写し(この回で覚えた分で甘くならないように)
        r["snap"].rooms = {k: {"map": v["map"], "cells": set(v["cells"]), "n": v["n"], "floor": v["floor"]} for k, v in p.rooms.items()}
        r["snap"].warps = dict(p.warps)
        r["snap"]._index = {k: set(v) for k, v in p._index.items()}
        buf, r["buf"] = r["buf"], []
        for m, x, y, w, mv in buf:
            self._feed(r, m, x, y, w, mv)

    def _feed(self, r, m, x, y, warp, mv=None):
        src, tick, speed, how, now = mv or (None, None, None, None, time.time())
        p = self.pack(r["md"])
        seg = r["seg"]
        jump = False
        if not warp and seg is not None and m == seg["map"]:
            jump, why, d = _warped(r.get("wk"), src, tick, now, how)
            if jump and seg.get("rid") and seg["rid"] in p._index.get((m, int(src[0]), int(src[1])), ()):
                jump = False                         # いまの部屋で歩いたマスのすぐ隣 = 同じ部屋(攻撃や詠唱で手前で止まった・道が曲がった)
            if jump:                                 # 通信は来ないのに、いるはずの所にいない → ワープした
                r["jumps"] += 1
                if r["jumps"] <= LOG_MAX:
                    w = r["wk"]
                    self.log("[マップDB] {} {}: 座標が跳んだのでワープとみなしました({}) 前の歩き ({},{})→({},{}) / いま ({},{}) {}マス".format(
                        r["md"], m, why, w["s"][0], w["s"][1], w["d"][0], w["d"][1], src[0], src[1], d))
        elif warp and seg is not None and m == seg["map"]:
            r["warps_in"] += 1                       # 同じマップの中のワープでも 0091 などが届いた(jRO で届くかの確かめ)
            if r["warps_in"] <= LOG_MAX:
                self.log("[マップDB] {} {}: 同じマップの中のワープの通信を受け取りました → ({},{})".format(r["md"], m, x, y))
        ax, ay = src if jump else (x, y)            # 跳んだときは、着いたのは歩きはじめの位置
        new = seg is None or warp or jump or m != seg["map"]
        if new:
            first = r["entered"] and seg is None
            if seg is not None and seg["rid"]:
                r["prev"] = seg["rid"]               # 短すぎて部屋にしなかった区切りは飛ばして、その前の部屋からのワープにする
            r["seg"] = p.seg_begin(m, ax, ay, r["prev"], first)
            if jump:
                p.seg_add(r["seg"], ax, ay)
        last = r.get("last")
        if new and not jump:
            start = None                             # ワープで着いた点そのもの
        elif src is not None:
            start = src                              # 歩きはじめの位置が分かる → そこから行き先まで
        elif last and last[0] == m:
            start = (last[1], last[2])               # 歩きの通信は行き先だけなので、前の点からまっすぐの線で間のマスも足す(実際の道は少し曲がる)
        else:
            start = None
        if start is not None:
            for ix, iy in _line(start[0], start[1], x, y)[1:-1]:
                p.seg_add(r["seg"], ix, iy)
        spd = speed or (r["wk"]["spd"] if r.get("wk") else None)
        if how == "walk" and src is not None:
            r["wk"] = {"s": tuple(src), "d": (x, y), "tick": tick, "t": now, "spd": spd}
        else:                                       # 止まった・飛ばされた・ワープで着いた・ログイン → その場に止まっている
            r["wk"] = {"s": (x, y), "d": (x, y), "tick": None, "t": now, "spd": spd}
        r["last"] = (m, x, y)
        rid = p.seg_add(r["seg"], x, y)
        if rid:
            r["rid"] = rid
            r["rooms"].add(rid)
            self.dirty.add(r["md"])
        s = r["snap"]
        if s is not None and s.rooms:
            if jump:
                r["state"] = s.step(r["state"], ax, ay, True, True)
            r["state"] = s.step(r["state"], x, y, bool(new and not jump), True)
            if rid and rid in s.rooms:
                r["pts"] += 1
                st = r["state"] or set()
                if not st:
                    r["unk"] += 1
                elif st == {rid}:
                    r["ok"] += 1
                elif rid in st:
                    r["multi"] += 1
                else:
                    r["bad"] += 1

    def _end(self, key):
        r = self.runs.pop(key, None)
        if not r or not r.get("md"):
            return
        new = len(self.pack(r["md"]).rooms) - r.get("n0", 0)
        self.q_runs.append((r["md"], int(r["t0"]), int(r.get("t", r["t0"])), r["char"], r["pts"], r["ok"], r["multi"], r["bad"], r["unk"], len(r["rooms"]), new))
        self.dirty.add(r["md"])
        self.t_flush = 0

    def hit(self, key, rec):
        """被ダメ1件(dmg_core の recent と同じ形)。いまいる部屋に付けて残す。"""
        with self.lock:
            r = self.runs.get(key)
            if not r or not r.get("md") or not r.get("rid"):
                return
            self.q_hits.append((r["md"], r["rid"], int(rec.get("t") or time.time()), rec.get("char") or r["char"], rec.get("src") or "",
                                rec.get("skill") or "", rec.get("skid") or 0, rec.get("ele") or "", rec.get("kind") or "",
                                int(rec.get("dmg") or 0), rec.get("gear") or ""))

    def ail(self, key, name, ail):
        with self.lock:
            r = self.runs.get(key)
            if not r or not r.get("md") or not r.get("rid"):
                return
            self.q_ails.append((r["md"], r["rid"], int(time.time()), name or r["char"], ail))

    # ---------- 画面用 ----------
    def now_view(self):
        """いま MD にいる接続ごとの「部屋・階」と、座標だけの試験の数。"""
        out = []
        with self.lock:
            for key, r in self.runs.items():
                if not r.get("md"):
                    out.append({"char": r["char"], "md": "", "wait": 1})
                    continue
                p = self.pack(r["md"])
                rid = r.get("rid")
                room = p.rooms.get(rid) if rid else None
                st = sorted(r.get("state") or [])
                out.append({"char": r["char"], "md": r["md"], "label": self.labels.get(r["md"], ""), "rid": rid or "",
                            "floor": room["floor"] if room else None, "map": room["map"] if room else "",
                            "known": bool(rid and r["snap"] is not None and rid in r["snap"].rooms),
                            "guess": st[:4], "guess_n": len(st),
                            "guess_floor": sorted({p.rooms[g]["floor"] for g in st if g in p.rooms and p.rooms[g]["floor"]})[:4],
                            "test": {"n": r["pts"], "ok": r["ok"], "multi": r["multi"], "bad": r["bad"], "unk": r["unk"]},
                            "rooms": len(p.rooms), "deep": max([x["floor"] or 0 for x in p.rooms.values()] or [0]),
                            "unit": _unit(r["md"], self.labels.get(r["md"], "")), "jumps": r.get("jumps", 0), "warps_in": r.get("warps_in", 0)})
        return out

    def md_list(self):
        self.flush(True)
        if self.db is None:
            return []
        with self.lock:
            rows = self.db.execute("""SELECT p.md, p.label, p.updated, (SELECT COUNT(*) FROM rooms r WHERE r.md=p.md),
                       (SELECT COUNT(*) FROM runs u WHERE u.md=p.md), (SELECT COUNT(*) FROM hits h WHERE h.md=p.md)
                       FROM packs p ORDER BY p.updated DESC""").fetchall()
        return [{"md": a, "label": b or "", "updated": c, "rooms": d, "runs": e, "hits": f} for a, b, c, d, e, f in rows]

    def md_view(self, md):
        """1つの MD: 階(部屋)ごとの被ダメ(属性×種類・相手・技)と状態異常、回ごとの試験の数。"""
        self.flush(True)
        p = self.pack(md)
        floors = {}
        for rid, r in p.rooms.items():
            floors[rid] = {"rid": rid, "map": r["map"], "floor": r["floor"], "n": r["n"], "cells": len(r["cells"]),
                           "dmg": [], "src": [], "ail": [], "gear": [], "hits": 0, "sum": 0}
        if self.db is not None:
            with self.lock:
                q = self.db.execute
                for rid, ele, kind, n, s, mx in q("SELECT rid, ele, kind, COUNT(*), SUM(dmg), MAX(dmg) FROM hits WHERE md=? GROUP BY rid, ele, kind", (md,)):
                    f = floors.get(rid)
                    if f:
                        f["dmg"].append({"ele": ele, "kind": kind, "n": n, "sum": s, "max": mx})
                        f["hits"] += n
                        f["sum"] += s
                for rid, src, skill, n, s, mx in q("SELECT rid, src, skill, COUNT(*), SUM(dmg), MAX(dmg) FROM hits WHERE md=? GROUP BY rid, src, skill ORDER BY MAX(dmg) DESC", (md,)):
                    f = floors.get(rid)
                    if f and len(f["src"]) < 12:
                        f["src"].append({"src": src, "skill": skill, "n": n, "sum": s, "max": mx})
                for rid, gear, n, s in q("SELECT rid, gear, COUNT(*), SUM(dmg) FROM hits WHERE md=? AND gear<>'' GROUP BY rid, gear", (md,)):
                    f = floors.get(rid)
                    if f:
                        f["gear"].append({"gear": gear, "n": n, "sum": s})
                for rid, gear, src, skill, ele, kind, n, s, mx in q("SELECT rid, gear, src, skill, ele, kind, COUNT(*), SUM(dmg), MAX(dmg) FROM hits WHERE md=? GROUP BY rid, gear, src, skill, ele, kind", (md,)):
                    f = floors.get(rid)
                    if f is not None:
                        f.setdefault("rows", []).append([gear or "", src or "", skill or "", ele or "", kind or "", n, s, mx])   # 装備の目安(md_tracker._gear_hint)用。画面には出さない
                for rid, ail, n in q("SELECT rid, ail, COUNT(*) FROM ails WHERE md=? GROUP BY rid, ail", (md,)):
                    f = floors.get(rid)
                    if f:
                        f["ail"].append({"ail": ail, "n": n})
                runs = [dict(zip(("t0", "t1", "char", "pts", "ok", "multi", "bad", "unk", "rooms", "new"), r))
                        for r in q("SELECT t0, t1, char, pts, ok, multi, bad, unknown, rooms, new_rooms FROM runs WHERE md=? ORDER BY t0 DESC LIMIT 20", (md,))]
        else:
            runs = []
        for f in floors.values():
            f["dmg"].sort(key=lambda d: -d["sum"])
        rows = sorted(floors.values(), key=lambda f: (f["floor"] is None, f["floor"] or 0, f["rid"]))
        return {"md": md, "label": self.labels.get(md, ""), "unit": _unit(md, self.labels.get(md, "")), "entry": p.entry, "rooms": rows, "runs": runs,
                "warps": len(p.warps), "deep": max([r["floor"] or 0 for r in rows] or [0])}

    def export(self, md):
        """人に渡す用: 部屋の表だけ(歩いたマス・出入口・つながり)。被ダメ・キャラ名は入れない。"""
        self.flush(True)
        d = self.pack(md).to_json(self.labels.get(md) or md)
        d["doors"] = [[m, x, y, rid] for (m, x, y), rid in self.pack(md)._arrive.items()]
        return d

    def forget(self, md):
        """1つの MD の表と記録を消す(作り直したいとき)。"""
        with self.lock:
            self.packs.pop(md, None)
            self.dirty.discard(md)
            for key in [k for k, r in self.runs.items() if r.get("md") == md]:
                self.runs.pop(key, None)
            if self.db is not None:
                for t in ("packs", "rooms", "cells", "warps", "doors", "hits", "ails", "runs"):
                    self.db.execute("DELETE FROM {} WHERE md=?".format(t), (md,))
                self.db.commit()

    def close(self):
        self.flush(True)
        if self.db is not None:
            self.db.close()
            self.db = None


def _demo(path):
    """python map_db.py <db>: 中身の一覧を出す(読むだけ)。"""
    m = MapDB(path)
    print(json.dumps(m.md_list(), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
        _demo(sys.argv[1])
