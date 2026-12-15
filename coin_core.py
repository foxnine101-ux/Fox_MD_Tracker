"""深淵の回廊: 討伐クエストの報告回数と亡国の硬貨の増減を数える。あわせて、まだ分からない通信を実機で取るための記録を残す。

- 通信は読むだけ。md_tracker が、char_core より先にここへ渡す(07FA は番号しか無いので、持ち物から消える前に品を調べる)。
- 保存は 回廊の硬貨.json、実機の記録は 回廊の記録.txt(どちらもこの PC だけ・.gitignore)。
- チャットは残さない(決めた通信だけ中身を書く。それ以外は通信番号と長さだけ)。
- 「報告」の判定は実機で未確認: 管理官のいる pab_camp で硬貨が増え、前後 SIGNAL_SEC 秒にクエストが消える/クエストの経験値が来る。
"""
import json
import os
import struct
import time

import md_core
import store_guard

COIN_IDS = {25749}                 # 亡国の硬貨(同梱の名前表)。今年の硬貨がこの番号かは実機で未確認
COIN_NAME = "亡国の硬貨"            # 名前がぴったり同じ番号も数える((2016S1) などの昔の硬貨は数えない)
CAMP_MAP = "pab_camp"              # プロンテラ深淵(管理官)
SIGNAL_SEC = 10                    # 硬貨の増加と「クエストが消えた・経験値」が、この秒数以内なら報告
MOVE_SEC = 3                       # 倉庫・カートから出した硬貨とみなす間隔
OFFICER_SEC = 120                  # マップが分からないときの代わり: 管理官との会話がこの秒数以内
MAX_EVENTS = 5000
MAX_POINTS = 3000
LOG_MAX = 4 * 1024 * 1024
LOG_FROM = 1797260400              # 2026-12-15 00:00 JST。実機の記録はこの期間だけ残す
LOG_TO = 1799766000                # 2027-01-13 00:00 JST

# 中身を残してよい通信(pab で始まるマップにいるとき)
HEX_OPS = {0x0B41, 0x07FA, 0x00AF, 0x0125, 0x00F6, 0x02B4, 0x0B0C, 0x09F9, 0x0ACC, 0x00B5, 0x00B6, 0x00B7}
QUEST_OPS = {md_core.OP_QUEST_ADD, md_core.OP_QUEST_ADD_OLD, md_core.OP_QUEST_DEL}
MAP_OPS = {md_core.OP_MAPMOVE, md_core.OP_SERVERMOVE, md_core.OP_SERVERMOVE2}
CHAT_OPS = {0x008D, 0x008E, 0x0097, 0x0098, 0x009A, 0x00C1, 0x0107, 0x0109, 0x017F, 0x01C3, 0x0291, 0x02C1, 0x09DD, 0x09DE, 0x09DF}


class CoinLog(object):
    def __init__(self, path, md=None, chars=None, logfile=None, now_func=time.time, log=print):
        self.path, self.md, self.chars, self.logfile = path, md, chars, logfile
        self.now, self.log = now_func, log
        self.blocked = lambda: False      # 読めなかった記録を上書きしないための確認(md_tracker が入れる)
        self.conn = {}                    # 接続ごと: 持ち物の番号 → 硬貨か、直前の合図
        self.dirty = False
        self._seen_ops = set()
        self._last_list = None
        self.load()

    # ---------- 保存 ----------
    def load(self):
        d, st = store_guard.read_json(self.path)
        d = d if st in ("ok", "restored") and isinstance(d, dict) else {}
        self.events = [e for e in d.get("events") or [] if isinstance(e, dict)]
        self.points = [p for p in d.get("points") or [] if isinstance(p, dict)]
        self.dirty = False

    def save(self, force=False):
        if not (self.dirty or force) or self.blocked():
            return False
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"events": self.events, "points": self.points}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        self.dirty = False
        return True

    # ---------- 通信 ----------
    def is_coin(self, itid):
        if itid in COIN_IDS:
            return True
        names = getattr(self.chars, "id2name", None) or {}
        return names.get(str(itid)) == COIN_NAME

    def _state(self, key, name):
        s = self.conn.get(key)
        if s is None or (name and s["name"] and s["name"] != name):      # 別のキャラになった接続の記録は持ち越さない
            s = self.conn[key] = {"name": name, "idx": {}, "sig_t": None, "qid": None, "pend": None, "officer_t": None, "move_t": None, "last": None}
        if name:
            s["name"] = name
        return s

    def _who(self, key):
        c = (getattr(self.md, "conn", None) or {}).get(key) or {}
        name = c.get("name") or ""
        info = (getattr(self.md, "char_info", None) or {}).get(name) or {}
        acc = c.get("aid") or info.get("account")
        return name, str(acc) if acc else "?", c.get("map") or ""

    def feed(self, key, pkt):
        if len(pkt) < 2:
            return
        op = pkt[0] | (pkt[1] << 8)
        now = self.now()
        name, acc, mapname = self._who(key)
        s = self._state(key, name)
        try:
            coin = self._count(key, s, op, pkt, now, name, acc, mapname)
        except (struct.error, IndexError):
            coin = False
        if LOG_FROM <= now < LOG_TO and self.logfile:
            try:
                self._record(key, op, pkt, now, name, mapname, coin)
            except (OSError, struct.error, IndexError):
                pass

    def _count(self, key, s, op, pkt, now, name, acc, mapname):
        """硬貨・報告を数える。硬貨に関係する通信なら True。"""
        if op == 0x0B41 and len(pkt) >= 10:
            idx, cnt, itid = struct.unpack_from("<HHI", pkt, 2)
            coin = self.is_coin(itid)
            s["idx"][idx] = coin
            if not coin or not cnt:
                return False
            moved = s["move_t"] is not None and now - s["move_t"] <= MOVE_SEC
            e = self._event(now, acc, name, "in" if moved else "gain", cnt, mapname)
            s["move_t"] = None
            s["last"] = None if moved else e
            if not moved and self._at_officer(s, mapname, now):
                if s["sig_t"] is not None and now - s["sig_t"] <= SIGNAL_SEC:
                    self._report(s, e)
                else:
                    s["pend"] = e
            return True
        if op == 0x07FA and len(pkt) >= 8:
            reason, idx, amt = struct.unpack_from("<HHH", pkt, 2)
            coin = s["idx"].get(idx)
            if coin is None and self.chars is not None and key in getattr(self.chars, "_items_synced", ()):
                coin = self.is_coin(self.chars.item_of(key, idx))
            if not coin or not amt:
                return False
            self._event(now, acc, name, "out" if reason in (4, 5) else "use", amt, mapname, reason=reason)
            return True
        if op == 0x0B09 and len(pkt) >= 5 and pkt[4] == 0:      # 持ち物の一覧(品): 番号と品を覚える
            for o in range(5, len(pkt) - 33, 34):
                idx, itid = struct.unpack_from("<HI", pkt, o)
                s["idx"][idx] = self.is_coin(itid)
            return False
        if op == 0x00F6 and len(pkt) >= 8:                      # 倉庫から出した(0B41 の後に届くこともある)
            amt = struct.unpack_from("<I", pkt, 4)[0]
            e = s["last"]
            if e is not None and now - e["t"] <= MOVE_SEC and e["n"] == amt:
                e["k"] = "in"
                e.pop("qid", None)
                s["last"] = s["pend"] = None
                self.dirty = True
            else:
                s["move_t"] = now
            return False
        if op == 0x0125:                                        # カートから消えた(このあと持ち物に入る)
            s["move_t"] = now
            return False
        if op == md_core.OP_NPC_TALK and len(pkt) > 8:
            if "管理官" in md_core.cstr(pkt[8:]):
                s["officer_t"] = now
            return False
        if op == md_core.OP_QUEST_DEL and len(pkt) >= 6:
            s["qid"] = struct.unpack_from("<I", pkt, 2)[0]
            self._signal(s, now)
            return False
        if op == md_core.OP_EXP_GAIN and len(pkt) >= 18:
            _aid, amount, _var, kind = struct.unpack_from("<IqHH", pkt, 2)
            if amount > 0 and kind == 1:                        # 1 = クエストの経験値
                self._signal(s, now)
            return False
        return False

    def _signal(self, s, now):
        s["sig_t"] = now
        e = s["pend"]
        if e is not None and now - e["t"] <= SIGNAL_SEC:
            self._report(s, e)

    def _report(self, s, e):
        e["k"] = "report"
        if s["qid"] is not None:
            e["qid"] = s["qid"]
        s["pend"] = None
        s["sig_t"] = None              # 1回の合図で数える報告は1件
        self.dirty = True
        self.log("[回廊] {}: 討伐クエストの報告 硬貨 +{}".format(e["char"] or "(キャラ不明)", e["n"]))

    def _at_officer(self, s, mapname, now):
        if mapname:
            return mapname.startswith(CAMP_MAP)
        return s["officer_t"] is not None and now - s["officer_t"] <= OFFICER_SEC

    def _event(self, now, acc, name, kind, n, mapname, **extra):
        e = dict({"t": int(now), "acc": acc, "char": name, "k": kind, "n": n, "map": mapname}, **extra)
        self.events.append(e)
        del self.events[:-MAX_EVENTS]
        self.dirty = True
        return e

    # ---------- 所持数 ----------
    def holdings(self):
        """アカウントごとの硬貨の数。持ち物の一覧・倉庫の一覧を受け取った分だけ(受け取っていないキャラは含まない)。"""
        out = {}
        if self.chars is None:
            return out

        seen = {e.get("char"): e.get("acc") for e in self.events if e.get("acc") not in (None, "?")}
        aids = getattr(self.md, "account_aids", None) or set()

        def acc_of(owner):      # アカウント番号が分からないキャラは、報告・増減の記録と同じ行にまとめる
            info = (getattr(self.md, "char_info", None) or {}).get(owner) or {}
            if info.get("account"):
                return str(info["account"])
            if owner in seen:
                return str(seen[owner])
            if not owner.isdigit() and len(aids) == 1:
                return str(next(iter(aids)))
            return str(owner)

        def get(a):
            return out.setdefault(a, {"chars": {}, "store": 0, "store_t": 0, "total": 0})

        for name, ch in self.chars.chars.items():
            if not ch.get("items_t"):
                continue
            n = sum(int(x.get("count") or 0) for x in ch.get("items") or [] if self.is_coin(x.get("itemId")))
            get(acc_of(name))["chars"][name] = {"n": n, "t": ch["items_t"]}
        for owner, slots in self.chars.stores.items():
            a = acc_of(owner)
            for v in slots.values():
                if v.get("inv") not in (2, 4):      # ギルド倉庫は自分の分ではない
                    continue
                h = get(a)
                h["store"] += sum(int(x.get("count") or 0) for x in v.get("items") or [] if self.is_coin(x.get("itemId")))
                h["store_t"] = max(h["store_t"], int(v.get("live") or v.get("t") or 0))
        for h in out.values():
            h["total"] = h["store"] + sum(c["n"] for c in h["chars"].values())
        return out

    def sample(self):
        """所持数が変わっていたら、推移に1点足す(硬貨を一度も見ていないアカウントは足さない)。"""
        last = {}
        for p in self.points:
            last[p.get("acc")] = p.get("n")
        for a, h in self.holdings().items():
            if h["total"] != last.get(a) and (h["total"] or a in last):
                self.points.append({"t": int(self.now()), "acc": a, "n": h["total"]})
                del self.points[:-MAX_POINTS]
                self.dirty = True

    def view(self):
        self.sample()
        return {"events": self.events, "points": self.points[-500:], "hold": self.holdings(), "now": int(self.now())}

    # ---------- 実機の記録 ----------
    def _write(self, now, name, mapname, text):
        try:
            if os.path.getsize(self.logfile) > LOG_MAX:
                os.replace(self.logfile, self.logfile + ".1")
        except OSError:
            pass
        with open(self.logfile, "a", encoding="utf-8") as f:
            f.write("{} {} map={} {}\n".format(time.strftime("%m-%d %H:%M:%S", time.localtime(now)), name or "?", mapname or "?", text))

    def _title(self, qid):
        try:
            return self.md.title(qid)
        except Exception:
            return ""

    def _record(self, key, op, pkt, now, name, mapname, coin):
        pab = mapname.startswith("pab")
        head = "op={:04X} len={}".format(op, len(pkt))
        if op in CHAT_OPS:
            return
        if op in QUEST_OPS and len(pkt) >= 6:
            qid = struct.unpack_from("<I", pkt, 2)[0]
            kind = "消えた" if op == md_core.OP_QUEST_DEL else "追加"
            return self._write(now, name, mapname, "{} クエスト{} {} 「{}」 {}".format(head, kind, qid, self._title(qid), pkt[:64].hex()))
        if op in MAP_OPS and len(pkt) >= 18:
            dest = md_core.cstr(pkt[2:18])
            if pab or dest.startswith("pab"):
                self._write(now, name, mapname, "{} 移動先={}".format(head, dest))
            return
        if coin:
            return self._write(now, name, mapname, "{} 硬貨 {}".format(head, pkt[:96].hex()))
        at = -1
        for i in COIN_IDS:
            at = pkt.find(struct.pack("<I", i))
            if at >= 0:
                break
        if at >= 0:                  # 交換の窓など、知らない通信に硬貨の番号が入っていた
            lo = max(0, at - 32)
            return self._write(now, name, mapname, "{} 硬貨の番号あり 位置{} {}".format(head, at, pkt[lo:at + 64].hex()))
        if not pab:
            return
        if op == md_core.OP_NPC_TALK and len(pkt) > 8:
            return self._write(now, name, mapname, "{} 会話 npc={} {}".format(head, struct.unpack_from("<I", pkt, 4)[0], md_core.cstr(pkt[8:])[:200]))
        if op in (md_core.OP_QUEST_LIST, md_core.OP_QUEST_LIST_OLD):
            q = md_core.parse_quest_list(pkt)
            hunts = sorted(x[0] for x in q or [] if x[4])      # 討伐数のあるクエストだけ
            if hunts and hunts != self._last_list:
                self._last_list = hunts
                self._write(now, name, mapname, "{} 討伐のあるクエスト {}".format(head, " / ".join("{}「{}」".format(i, self._title(i)) for i in hunts)))
            return
        if op in HEX_OPS:
            return self._write(now, name, mapname, "{} {}".format(head, pkt[:96].hex()))
        if (op, len(pkt)) not in self._seen_ops and len(self._seen_ops) < 600:
            self._seen_ops.add((op, len(pkt)))
            self._write(now, name, mapname, head + " (番号と長さだけ)")
