# -*- coding: utf-8 -*-
"""death_probe.py — 死亡の合図を実機で調べるための記録(調べるだけ。画面・被ダメの記録・ゲームには何も足さない)。

2026-12-06: 死んだ(毒薬の瓶・囲まれて)のに、ツールの記録には何も残らなかった。死亡が通信のどの形で届くか分かっていない(未確認)ので、
直近10秒の通信を覚えておき、**死んだかもしれない合図**が来たら、その前後を `死亡調査.txt` に書き出す。次に死んだとき、それを見て本物の合図を決める。
合図(どれも仮説):
  ・自分のHP(00B0 の変数5)が、直前の値から 1 以下に落ちた
  ・自分の ID の 0080(消えた・理由つき)が来た
  ・0148(蘇生)が来た
書き出すのは通信の種類・長さと、HP・戦闘・移動などの一部の通信の先頭32バイトだけ(チャットなどは種類と長さのみ)。ファイルはこの PC の外に出さない(.gitignore)。
"""
import collections
import os
import struct
import time

# 数が多すぎて調べる価値の低い通信は覚えない(出現・名前の返事・倉庫の一覧など)
SKIP_OPS = {0x09FD, 0x09FE, 0x09FF, 0x0095, 0x0A30, 0x0ADF, 0x0B39, 0x0B09, 0x0B08, 0x0B0B, 0x0B41, 0x0983}
KEEP_SEC = 150.0        # 通信を覚えておく時間(手で書き出すとき用。死んでから開くまでの猶予。自動の合図は直近 BEFORE_SEC だけ書く)
BEFORE_SEC = 10.0       # 自動の合図の前に遡る時間
AFTER_SEC = 4.0         # 合図のあとに足す時間
QUIET_SEC = 20.0        # 1回書いたら、同じ接続ではこの間は書かない
MAX_BYTES = 1024 * 1024  # ファイルの大きさの上限(超えたら古いものを .1 に回す)
HEX_BYTES = 32
# 中身(16進)を残す通信は、HP・生き死に・戦闘・移動・状態・マップ移動に関係するものだけ。
# それ以外(チャット 008D/008E/0097/0109/017F・名前を含む通信など)は、種類と長さだけ残す(チャットは私的なもの)
HEX_OPS = {0x00B0, 0x00B1, 0x0ACB, 0x0ACC, 0x0080, 0x0148, 0x0119, 0x0196, 0x0229, 0x043F, 0x08C8, 0x01DE, 0x09CB, 0x011A, 0x0087, 0x0088, 0x01FF,
           0x0086, 0x0091, 0x0092, 0x0AC7, 0x0283, 0x0187, 0x007F, 0x0B72, 0x02B4, 0x0139, 0x013A, 0x0141, 0x00BD, 0x0100}


def _hx(op, pkt):
    return pkt[:HEX_BYTES].hex() if op in HEX_OPS else ""


class DeathProbe(object):
    def __init__(self, path, log=print, now=time.time):
        self.path = path
        self.log = log
        self.now = now
        self.ring = {}          # 接続 -> deque[(t, op, 長さ, 先頭の16進)]
        self.hp = {}            # 接続 -> 直前の自分のHP
        self.pending = {}       # 接続 -> {"t", "reason", "name", "before", "after", "until"}
        self.quiet = {}         # 接続 -> この時刻までは書かない
        self.n_dumps = 0

    def feed(self, key, pkt, name=None, aid=None):
        if len(pkt) < 2:
            return
        t = self.now()
        op = pkt[0] | (pkt[1] << 8)
        if self.pending:
            self._after(key, t, op, pkt)
        if op not in SKIP_OPS:
            r = self.ring.get(key)
            if r is None:
                r = self.ring[key] = collections.deque(maxlen=30000)
            r.append((t, op, len(pkt), _hx(op, pkt)))
            while r and t - r[0][0] > KEEP_SEC:
                r.popleft()
        reason = None
        try:
            if op == 0x00B0 and len(pkt) >= 8:
                vid, val = struct.unpack_from("<Hi", pkt, 2)
                if vid == 5:                                    # 5 = いまのHP
                    prev = self.hp.get(key)
                    self.hp[key] = val
                    if prev is not None and prev > 1 and val <= 1:
                        reason = "HP {} → {} (00B0)".format(prev, val)
            elif op == 0x0080 and len(pkt) >= 7 and aid and struct.unpack_from("<I", pkt, 2)[0] == aid:
                reason = "自分の 0080 (理由={})".format(pkt[6])
            elif op == 0x0148 and len(pkt) >= 8 and aid and struct.unpack_from("<I", pkt, 2)[0] == aid:
                reason = "自分の 0148 (蘇生)"
        except struct.error:
            return
        if reason and key not in self.pending and t >= self.quiet.get(key, 0):
            self.pending[key] = {"t": t, "reason": reason, "name": name or "?", "before": [e for e in self.ring.get(key, ()) if t - e[0] <= BEFORE_SEC], "after": [], "until": t + AFTER_SEC}
            self.quiet[key] = t + QUIET_SEC
            self.log("[死亡調査] 合図: {} ({})。前後の通信を 死亡調査.txt に書きます".format(reason, name or "?"))

    def _after(self, key, t, op, pkt):
        for k in list(self.pending):                       # 時間が過ぎたものは、その接続の次の通信を待たずに書く
            q = self.pending[k]
            if t >= q["until"]:
                self._write(self.pending.pop(k))
        p = self.pending.get(key)
        if p is not None and op not in SKIP_OPS:
            p["after"].append((t, op, len(pkt), _hx(op, pkt)))

    def dump_now(self, reason="手動"):
        """いま画面から頼まれたとき: いちばん新しく通信が来た接続の、直近 KEEP_SEC 秒を書く(自動の合図が出なかったときの保険)"""
        best = max(((r[-1][0], k) for k, r in self.ring.items() if r), default=None)
        if best is None:
            return False
        k, t = best[1], self.now()
        p = {"t": t, "reason": reason, "name": "?", "before": list(self.ring[k]), "after": [], "until": t}
        self._write(p)
        return True

    def flush_due(self):
        """通信が来なくなっても書き出せるように、ときどき呼ぶ(呼ばなくても次の通信で書く)。ついでに古い接続の覚えを捨てる"""
        t = self.now()
        for k in [k for k, r in self.ring.items() if not r or t - r[-1][0] > KEEP_SEC]:
            self.ring.pop(k, None)
            self.hp.pop(k, None)
        for k in list(self.pending):
            if t >= self.pending[k]["until"]:
                self._write(self.pending.pop(k))

    @staticmethod
    def _line(t0, t, op, n, hx):
        extra = ""
        try:
            b = bytes.fromhex(hx)
            if op == 0x00B0 and len(b) >= 8:
                extra = "  変数{}={}".format(*struct.unpack_from("<Hi", b, 2))
            elif op in (0x0080, 0x0148) and len(b) >= 7:
                extra = "  ID={} 理由={}".format(struct.unpack_from("<I", b, 2)[0], b[6])
        except Exception:
            pass
        return "  {:+7.2f}s {:04X} {:4d}B {}{}".format(t - t0, op, n, hx, extra)

    def _write(self, p):
        try:
            t0 = p["t"]
            lines = ["=== {} {} / {} ===".format(time.strftime("%m/%d %H:%M:%S", time.localtime(t0)), p["name"], p["reason"])]
            lines += [self._line(t0, *e) for e in p["before"] + p["after"]]
            if os.path.exists(self.path) and os.path.getsize(self.path) > MAX_BYTES:
                try:
                    os.replace(self.path, self.path + ".1")
                except OSError:
                    pass
            with open(self.path, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n\n")
            self.n_dumps += 1
        except Exception as e:
            self.log("[死亡調査] 書き出しに失敗: {!r}".format(e))
