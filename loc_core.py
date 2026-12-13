# -*- coding: utf-8 -*-
"""
道のり記録(試験): MD の中で「どのマップの・どの座標で・何が起きたか」を、通信から1行ずつファイルに残す。

ねらい(2026-12-05 利用者の希望):
  1. 深淵の古城の現在地ツール(画面のミニマップ下の座標を読む)を、古城の開催前に幻影の迷宮・ファロスなどで試す。
     このツールは通信から本当の座標が分かるので、画面で読んだ座標と並べて残せば、読み違い・移動の取りこぼしを数えられる(screen_loc.py)。
  2. いずれ「通信を読まない、画面だけの一般公開版」を出すための材料を集める。
     ・マップの歩ける所(歩いた道)と、ワープの出口→入口の座標(どのマップからどのマップへ、どこで飛んだか)
       = 画面の座標だけで「いまどの階・部屋か」を決めるためのデータ。考え方は古城の rooms-data.json と同じだが、
         **形は違う**(tools/loclog_report.py の maps.walked は、ゲームの座標のまま・原点は歩いた範囲の最小の x・y・行は y が増える向き。
         rooms-data.json は部屋の絵の左上が原点・行は H-1-y の向き。写すときは tools/loclog_castle.py の変換を通す)
     ・画面で読んだ数字の見本(本当の座標つき。古城の tools/locator/truth と同じ形で残す)
  3. 将来の「いまいる階で受けているダメージに合わせて、耐性・装備を提案する」機能の下準備。
     被ダメ・状態異常・見かけたモンスターを、マップ(階)と座標つきで残す。

ファイル: DATA_HOME/道のり記録/YYYY-MM-DD.jsonl(1行 = 1つの出来事の JSON。この PC だけ。どこにも送らない)
  共通: v(形の版)・t(UNIX 時刻・小数)・ev(種類)・c(キャラ名)・map(マップ ID。例 1@le101)・md(MD の名前。分かれば)
  ev="enter" … MD に入った(run = この MD の1回分の番号。同じ run の行が1回分)
  ev="map"   … マップ移動。from {map, x, y}(移動の直前にいたはずの所。歩いている途中なら途中の位置の見積もり)・
               fw(直前の歩き [x0, y0, x1, y1, 歩き始めてからの ms])・x, y(着いた所)・op(通信の番号)
  ev="walk"  … 歩いた(0087。x0, y0 → x1, y1)。歩ける所の材料
  ev="stop"  … 止まった・飛ばされた(0088/01FF。x, y・op)
  ev="hit"   … 受けたダメージ(dmg_core の被ダメの記録と同じ中身 + その時の座標 x, y)
  ev="ail"   … 状態異常になった(ail・src・skill + x, y)
  ev="mob"   … そのマップに入ってから初めて見かけたモンスター(cls = モンスター番号・name・x, y)
  ev="scr"   … 画面の座標の読み取り(screen_loc.py)。read [x, y]・q(見本とのずれ)・truth [x, y]・ok(@ のマップでは bs = そのときのボタン照合のスコア)
  ev="sjump" … 画面の座標から「マップ移動」と判定した(screen_loc.py)。from・to・dt・fails
  --- 深淵の古城用(2026-12-13。**@ のマップの中でだけ**書く。それ以外のマップの記録は変えない) ---
  ev="npc"   … ワープ・ギミックの NPC(出現の種類 6)を、そのマップで初めて見かけた(cls・name・x・y・mn = マップの日本語名)。プレイヤーは記録しない
  ev="item"  … 持ち物の増減(act = get: 0B41 拾った・買った・取り出した / lose: 07FA 消えた(why = 理由 0=使った・納品 4=倉庫 5=カート)/
               use: 01C8 使った(jRO で届くかは未確認。ok = 結果)。id = アイテム番号(07FA は持ち物の一覧から引く。引けなければ無し)・n・idx・x・y)
  ev="env"   … 画面の読み取りの環境(MD に入ったとき・変わったとき): cw/ch = ゲームの窓の中の大きさ(画素)・dpi/scale = Windows の拡大率・
               bs = ボタン照合のスコア・btn = ボタン列の位置・why = find/lost/resize/enter
記録するのは、表示の設定.json の locRec が "md"(MD の中だけ・初期値)か "all"(どこでも)のとき。"off" で止まる。
"""
import json
import os
import struct
import threading
import time

V = 1
OP_WALK = 0x0087
OP_STOP = (0x0088, 0x01FF)
OP_MOVE = (0x0091, 0x0092, 0x0AC7)
OP_LOGIN_POS = 0x02EB
OP_ITEM_ADD = 0x0B41        # 持ち物に増えた(古城用。@ のマップでだけ記録)
OP_ITEM_SUB = 0x07FA        # 持ち物から消えた
OP_ITEM_USE = 0x01C8        # アイテムを使った(rAthena の形。jRO で届くかは未確認)
OPS = {OP_WALK, OP_LOGIN_POS, OP_ITEM_ADD, OP_ITEM_SUB, OP_ITEM_USE} | set(OP_STOP) | set(OP_MOVE)
SELF_SPEED = 150            # 自分の歩く速さ(ミリ秒/セル)。通信から分からないので、ふつうの値(dmg_core と同じ)
WALK_MIN_GAP = 0.25         # 同じ歩きの通信が続けて届いたときに、記録を間引く秒数
MOB_RUN_MAX = 400           # 1つのマップにいる間に記録するモンスターの種類の上限
NPC_RUN_MAX = 300           # 1つのマップにいる間に記録するワープ・ギミック NPC の上限
ITEM_DUP_SEC = 0.8          # 同じ (番号, 理由) の 07FA がこの秒数以内に続いたら二重取りとみて捨てる(char_core と同じ)
LIVE_HITS_MAX = 400         # 画面に出す「いまのマップの被ダメ」のために覚えておく数


def _posdir(b):
    return (b[0] << 2) | (b[1] >> 6), ((b[1] & 0x3F) << 4) | (b[2] >> 4)


def _movedata(b):
    return ((b[0] << 2) | (b[1] >> 6), ((b[1] & 0x3F) << 4) | (b[2] >> 4),
            ((b[2] & 0x0F) << 6) | (b[3] >> 2), ((b[3] & 0x03) << 8) | b[4])


def _cstr(b):
    return bytes(b).split(b"\0", 1)[0].decode("cp932", "replace")


def walk_at(w, now):
    """w = [x0, y0, x1, y1, 受け取った時刻(秒)]。now の時点で、歩きのどこまで来ているかの見積もり(ななめは 1.4 倍かかる)。
    戻り値: (x, y, 着いたか)"""
    x0, y0, x1, y1, t0 = w
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    total = SELF_SPEED * (max(dx, dy) + 0.4 * min(dx, dy)) / 1000.0
    f = (now - t0) / total if total > 0 else 1.0
    if f >= 1:
        return x1, y1, True
    f = max(f, 0.0)
    return round(x0 + (x1 - x0) * f), round(y0 + (y1 - y0) * f), False


class LocLog(object):
    def __init__(self, folder, md, mode=lambda: "md", log=None, clock=time.time):
        self.folder = folder                # 記録を置くフォルダ(道のり記録)
        self.md = md                        # md_core.MDCore(キャラ名・いるマップ・自分の ID を借りる)
        self.mode = mode                    # () -> "md" / "all" / "off"
        self.log = log or (lambda *a: None)
        self.now = clock
        self.lock = threading.Lock()
        self.cur = {}                       # 接続 -> {"map", "x", "y", "walk": [x0, y0, x1, y1, 受け取った時刻] か None, "t"}
        self.runs = {}                      # 接続 -> {"run": 番号, "map0": 入ったマップ}
        self.n = {}                         # 今日の種類ごとの行数(画面の表示用)
        self.live = {}                      # マップ -> [被ダメ(画面の「いまの階」用)]
        self.err = ""
        self._f = None
        self._day = ""
        self.item_lookup = None             # (接続, 持ち物の番号) -> アイテム番号(char_core.CharCore.item_of。07FA は品の番号が通信に無いので、消える前に持ち物の一覧から引く)
        self.env = {}                       # 画面の読み取りの環境(窓の大きさ・拡大率・ボタン照合のスコア)。screen_loc が教える
        self._env_at = {}                   # 接続 -> 最後に env を書いたときの環境(同じものを繰り返し書かない)
        self._last_sub = {}                 # 接続 -> (番号, 理由, 時刻)

    # ---------------- 書く ----------------
    def _target(self, m):
        mode = self.mode() or "md"
        if mode == "off" or not m:
            return False
        return mode == "all" or "@" in m

    def _write(self, rec):
        day = time.strftime("%Y-%m-%d", time.localtime(rec["t"]))
        try:
            if self._f is None or day != self._day:
                if self._f:
                    self._f.close()
                os.makedirs(self.folder, exist_ok=True)
                self._f = open(os.path.join(self.folder, day + ".jsonl"), "a", encoding="utf-8")
                if day != self._day:
                    self.n = {}
                self._day = day
            self._f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
            self._f.flush()
            self.n[rec["ev"]] = self.n.get(rec["ev"], 0) + 1
            self.err = ""
        except OSError as e:
            if not self.err:
                self.log("[道のり記録] 書けませんでした:", e)
            self.err = str(e)

    def release(self):
        """開いている今日の記録ファイルを閉じる(修復が壊れた行を除いて置きかえるため。次に書くとき、また開く)"""
        with self.lock:
            try:
                if self._f:
                    self._f.close()
            except OSError:
                pass
            self._f = None

    def _rec(self, key, ev, m, **kw):
        c = self.md.conn.get(key) or {}
        rec = {"v": V, "t": round(self.now(), 3), "ev": ev, "c": self.md.name_for(key) or "", "map": m}
        md = self.md.md_name(c) if "@" in (m or "") and hasattr(self.md, "md_name") else c.get("md")
        if md and "@" in (m or ""):
            rec["md"] = md
        r = self.runs.get(key)
        if r and "@" in (m or ""):
            rec["run"] = r["run"]
        rec.update(kw)
        with self.lock:
            self._write(rec)
        return rec

    # ---------------- 通信 ----------------
    def _mine(self, key, aid):
        c = self.md.conn.get(key) or {}
        return aid in self.md.account_aids or (c.get("aid") is not None and aid == c.get("aid")) or aid == c.get("gid")

    def pos_of(self, key):
        """接続 key の、いまの位置の見積もり (map, x, y, 止まっているか)。分からなければ None。"""
        p = self.cur.get(key)
        if not p or p.get("x") is None:
            return None
        if p.get("walk"):
            x, y, done = walk_at(p["walk"], self.now())
            return p["map"], x, y, done
        return p["map"], p["x"], p["y"], True

    def feed(self, key, pkt):
        """md_core.MDCore.feed のあとに呼ぶ(マップ名は MDCore が読んだものを使う)。"""
        if len(pkt) < 2:
            return
        op = pkt[0] | (pkt[1] << 8)
        if op not in OPS:
            return
        try:
            self._feed(key, op, pkt)
        except (struct.error, IndexError):
            pass

    def _feed(self, key, op, pkt):
        now = self.now()
        p = self.cur.setdefault(key, {"map": "", "x": None, "y": None, "walk": None, "t": 0})
        if op in OP_MOVE and len(pkt) >= 22:
            m = (self.md.conn.get(key) or {}).get("map") or _cstr(pkt[2:18]).replace(".gat", "")
            x, y = struct.unpack_from("<HH", pkt, 18)
            prev = self.pos_of(key)
            fw = None
            if p.get("walk"):
                w = p["walk"]
                fw = [w[0], w[1], w[2], w[3], int((now - w[4]) * 1000)]
            pm = p.get("map") or ""
            if m != pm and "@" in m and "@" not in pm:
                self._enter(key, m)
            elif "@" not in m:
                self.runs.pop(key, None)
            if self._target(m) or self._target(pm):
                kw = {"x": x, "y": y, "op": "{:04X}".format(op)}
                if prev:
                    kw["from"] = {"map": prev[0], "x": prev[1], "y": prev[2]}
                if fw:
                    kw["fw"] = fw
                self._rec(key, "map", m, **kw)
            p.update(map=m, x=x, y=y, walk=None, t=now, mobs=set(), npcs=set())
        elif op == OP_LOGIN_POS and len(pkt) >= 9:
            x, y = _posdir(pkt[6:9])
            m = (self.md.conn.get(key) or {}).get("map") or p.get("map") or ""
            p.update(map=m, x=x, y=y, walk=None, t=now)
        elif op == OP_WALK and len(pkt) >= 12:
            x0, y0, x1, y1 = _movedata(pkt[6:12])
            m = (self.md.conn.get(key) or {}).get("map") or p.get("map") or ""
            last = p.get("walk")
            p.update(map=m, x=x1, y=y1, walk=[x0, y0, x1, y1, now], t=now)
            if self._target(m) and not (last and last[2:4] == [x1, y1] and now - last[4] < WALK_MIN_GAP):
                self._rec(key, "walk", m, x0=x0, y0=y0, x1=x1, y1=y1)
        elif op in (OP_ITEM_ADD, OP_ITEM_SUB, OP_ITEM_USE):
            self._item(key, op, pkt, p, now)
        elif op in OP_STOP and len(pkt) >= 10:
            aid, x, y = struct.unpack_from("<IHH", pkt, 2)
            if not self._mine(key, aid):
                return
            m = (self.md.conn.get(key) or {}).get("map") or p.get("map") or ""
            p.update(map=m, x=x, y=y, walk=None, t=now)
            if self._target(m):
                self._rec(key, "stop", m, x=x, y=y, op="{:04X}".format(op))

    def _enter(self, key, m):
        rid = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.now())) + "-" + str(abs(hash(key)) % 1000)
        self.runs[key] = {"run": rid, "map0": m}
        if self._target(m):
            self._rec(key, "enter", m)
            self._env_write(key, m, "enter", force=True)

    def _castle(self, m):
        """古城用の記録(npc・item・env)を書く場所か: @ の入ったマップ(MD の中)で、記録が止まっていないとき。
        「どこでも」にしても、@ の無いマップ(町・フィールド)では書かない。"""
        return "@" in (m or "") and (self.mode() or "md") != "off"

    def _mapn(self, m):
        """マップの日本語名(台帳にあれば)。無ければ空。"""
        try:
            import map_ledger
            return map_ledger.name_of(m) or ""
        except Exception:
            return ""

    def _item(self, key, op, pkt, p, now):
        m = (self.md.conn.get(key) or {}).get("map") or p.get("map") or ""
        if not self._castle(m):
            return
        pos = self.pos_of(key)
        xy = {"x": pos[1], "y": pos[2]} if pos else {}
        if op == OP_ITEM_ADD and len(pkt) >= 10:
            idx, cnt, itid = struct.unpack_from("<HHI", pkt, 2)
            self._rec(key, "item", m, act="get", id=itid, n=cnt, idx=idx, **xy)
        elif op == OP_ITEM_SUB and len(pkt) >= 8:
            reason, idx, amt = struct.unpack_from("<HHH", pkt, 2)
            last = self._last_sub.get(key)
            self._last_sub[key] = (idx, reason, now)
            if last and last[:2] == (idx, reason) and now - last[2] < ITEM_DUP_SEC:
                return
            iid = 0
            if self.item_lookup is not None:
                try:
                    iid = int(self.item_lookup(key, idx) or 0)
                except Exception:
                    iid = 0
            kw = dict(act="lose", why=reason, n=amt, idx=idx)
            if iid:
                kw["id"] = iid
            kw.update(xy)
            self._rec(key, "item", m, **kw)
        elif op == OP_ITEM_USE and len(pkt) >= 15:
            idx, itid, aid, left, res = struct.unpack_from("<HIIHB", pkt, 2)
            if self._mine(key, aid):
                self._rec(key, "item", m, act="use", id=itid, n=1, idx=idx, left=left, ok=res, **xy)

    def set_env(self, env):
        """画面の読み取り(screen_loc)から、窓の大きさ・拡大率・ボタン照合のスコアを教わる。変わったとき、@ のマップにいるキャラがいれば記録する。"""
        same = lambda e: {k: v for k, v in e.items() if k not in ("why", "bs")}      # スコアは測るたびに少し動くので、窓・拡大率・ボタンの位置が変わったときだけ書く
        changed = same(env) != same(self.env)
        self.env = dict(env)
        if not changed:
            return
        for key in list(self.cur):
            m = (self.cur.get(key) or {}).get("map") or ""
            if self._castle(m):
                self._env_write(key, m, env.get("why") or "resize")

    def _env_write(self, key, m, why, force=False):
        if not self.env or not self._castle(m):
            return
        body = {k: v for k, v in self.env.items() if k != "why"}
        if not force and {k: v for k, v in self._env_at.get(key, {}).items() if k != "bs"} == {k: v for k, v in body.items() if k != "bs"}:
            return
        self._env_at[key] = dict(body)
        self._rec(key, "env", m, why=why, **body)

    # ---------------- dmg_core から ----------------
    def on_dmg(self, kind, key, d):
        """dmg_core.DmgCore.on_event から呼ばれる。kind = "hit" / "ail" / "mob"。"""
        p = self.pos_of(key)
        m = p[0] if p else ((self.md.conn.get(key) or {}).get("map") or "")
        if not self._target(m):
            return
        xy = {"x": p[1], "y": p[2]} if p else {}
        if kind == "hit":
            keep = {k: d.get(k) for k in ("src", "skill", "skid", "lv", "dmg", "hits", "crit", "kind", "ele", "est", "dist", "gear", "coat")}
            keep.update(xy)
            self._rec(key, "hit", m, **keep)
            lst = self.live.setdefault(m, [])
            lst.append({"t": int(self.now()), "dmg": d.get("dmg") or 0, "ele": d.get("ele") or "", "kind": d.get("kind") or "",
                        "src": d.get("src") or "", "skill": d.get("skill") or "", "c": self.md.name_for(key) or ""})
            del lst[:-LIVE_HITS_MAX]
        elif kind == "ail":
            keep = {k: d.get(k) for k in ("ail", "src", "skill")}
            keep.update(xy)
            self._rec(key, "ail", m, **keep)
        elif kind == "npc":
            if not self._castle(m):
                return
            seen = self.cur.setdefault(key, {"map": m, "x": None, "y": None, "walk": None, "t": 0}).setdefault("npcs", set())
            sig = (d.get("cls"), d.get("name") or "", d.get("x"), d.get("y"))
            if sig in seen or len(seen) >= NPC_RUN_MAX:      # 同じマップにいる間は、同じ NPC(種類・名前・場所が同じ)は最初の1回だけ
                return
            seen.add(sig)
            keep = {"cls": d.get("cls"), "name": d.get("name") or "", "mn": self._mapn(m), "op": d.get("op")}
            if d.get("x") is not None:
                keep.update(x=d["x"], y=d["y"])
            self._rec(key, "npc", m, **keep)
        elif kind == "mob":
            seen = self.cur.setdefault(key, {"map": m, "x": None, "y": None, "walk": None, "t": 0}).setdefault("mobs", set())
            if d.get("cls") in seen or len(seen) >= MOB_RUN_MAX:      # 同じマップにいる間は、種類ごとに最初の1回だけ
                return
            seen.add(d.get("cls"))
            keep = {"cls": d.get("cls"), "name": d.get("name") or ""}
            if d.get("x") is not None:
                keep.update(x=d["x"], y=d["y"])
            self._rec(key, "mob", m, **keep)

    # ---------------- 画面の読み取りから(screen_loc.py) ----------------
    def note(self, ev, m, key=None, **kw):
        rec = {"v": V, "t": round(self.now(), 3), "ev": ev, "map": m or ""}
        if key is not None:
            rec["c"] = self.md.name_for(key) or ""
        rec.update(kw)
        with self.lock:
            self._write(rec)

    # ---------------- 画面用 ----------------
    def view(self, screen=None):
        live = []
        for key in list(self.cur):
            p = self.pos_of(key)
            if not p:
                continue
            m, x, y, still = p
            c = self.md.conn.get(key) or {}
            hits = list(self.live.get(m) or [])
            agg = {}
            for h in hits:
                k = "{}|{}".format(h["kind"] or "種類不明", h["ele"] or "属性不明")
                a = agg.setdefault(k, [0, 0, 0])
                a[0] += 1
                a[1] += h["dmg"]
                a[2] = max(a[2], h["dmg"])
            live.append({"c": self.md.name_for(key) or "", "map": m, "md": c.get("md") or "", "x": x, "y": y, "still": still,
                         "target": self._target(m),
                         "dmg": sorted(([k, v[0], v[1], v[2]] for k, v in agg.items()), key=lambda r: -r[2])[:12]})
        size, files = 0, 0
        try:
            for f in os.listdir(self.folder):
                if f.endswith(".jsonl"):
                    files += 1
                    size += os.path.getsize(os.path.join(self.folder, f))
        except OSError:
            pass
        return {"mode": self.mode() or "md", "today": dict(self.n), "files": files, "size": size, "folder": self.folder,
                "err": self.err, "live": live, "screen": screen}
