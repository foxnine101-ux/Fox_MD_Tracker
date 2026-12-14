"""2026-12-14 の全体バグチェックで直した不具合の試験。 python tools/test_bugcheck_1214.py (何も残さない)"""
import http.client
import os
import struct
import sys
import tempfile
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import char_core        # noqa: E402
import guild_packet     # noqa: E402
import kairou_core      # noqa: E402
import ledger_core      # noqa: E402
import md_core          # noqa: E402
import store_guard      # noqa: E402

fails = []


def check(label, got, want):
    ok = got == want
    print(("OK  " if ok else "NG  ") + label + ("" if ok else "  got={!r} want={!r}".format(got, want)))
    if not ok:
        fails.append(label)


# ---- A: クエスト一覧のまとめ待ちの間に届いた追加 ----
NOW = [1796549000.0]
NAME = "Foo@1.2.3.4"


def quest_list(qids, end):
    body = b"".join(struct.pack("<IBIIH", q, 1, int(NOW[0]), end, 0) for q in qids)
    return struct.pack("<HHI", 0x0AFF, 8 + len(body), len(qids)) + body


c = md_core.MDCore(now_func=lambda: NOW[0], log=lambda *a: None)
cn = c._c("k")
cn["name"], cn["aid"] = NAME, 1
end = int(NOW[0]) + 3600
c._handle("k", 0x0AFF, quest_list([5001], end))
NOW[0] += 1
c._handle("k", 0x0B0C, struct.pack("<HIBII", 0x0B0C, 5002, 1, int(NOW[0]), end) + bytes(94))
NOW[0] += 5
c.tick()
check("一覧の直後に受けたクエストが残る", sorted(c.chars[NAME]["quests"]), [5001, 5002])

# ---- B: 同じキャラの記録を2つまとめる ----
c = md_core.MDCore(now_func=lambda: NOW[0], log=lambda *a: None)
c.chars["a"] = {"quests": {}, "seen": 1, "deliv": [{"t": 10, "id": 1, "n": 1}],
                "muscle": {"n": 2, "exp": 30, "items": {"9": 3}, "hist": [
                    {"cycle": 1, "exp": 10, "items": {"9": 1}}, {"cycle": 2, "exp": 20, "items": {"9": 2}}]},
                "anniv": {"seen": {"7": 5}, "gone": {}}}
c.chars["b"] = {"quests": {}, "seen": 2, "deliv": [{"t": 20, "id": 2, "n": 1}],
                "muscle": {"n": 2, "exp": 60, "items": {"9": 6}, "hist": [
                    {"cycle": 2, "exp": 20, "items": {"9": 2}}, {"cycle": 3, "exp": 40, "items": {"9": 4}}]},
                "anniv": {"seen": {"8": 6}, "gone": {}}}
c.rename_char("a", "b")
m = c.chars["b"]
check("納品の記録を両方残す", [d["t"] for d in m["deliv"]], [10, 20])
check("マッスルは同じ回を二重に足さない", (m["muscle"]["n"], m["muscle"]["exp"], m["muscle"]["items"]), (3, 70, {"9": 7}))
check("アニバの記録を両方残す", sorted(m["anniv"]["seen"]), ["7", "8"])


# ---- C: 通信のつなぎ直し ----
def scanner():
    sc = guild_packet.StreamScanner(lambda e: None, lengths={})
    got = []
    sc.feed = got.append
    return sc, got


sc, got = scanner()
sc.feed_segment(100, b"ab")
sc.feed_segment(104, b"efgh")             # 102-103 が抜けている
sc.feed_segment(102, b"cdef")             # 送り直しは区切りが違い、ためてある 104 の途中まで
check("区切りの違う送り直しでも止まらない", (b"".join(got), sc.next_seq, sc.pending), (b"abcdefgh", 108, {}))

sc, got = scanner()
t = [0.0]
sc.clock = lambda: t[0]
sc.feed_segment(100, b"ab")
sc.feed_segment(104, b"ef")
t[0] = 5
sc.feed_segment(106, b"gh")
check("10秒までは抜けを待つ", b"".join(got), b"ab")
t[0] = 11
sc.feed_segment(110, b"kl")               # 108-109 も抜けている
check("抜けが埋まらなければ先へ進む", b"".join(got), b"abefgh")
sc.feed_segment(108, b"ij")
check("2つ目の抜けより先の分は捨てない", b"".join(got), b"abefghijkl")


# ---- D: 07FA の二重取りよけは接続ごと ----
core = md_core.MDCore(log=lambda *a: None)
cc = char_core.CharCore(md=core, log=lambda *a: None)
seen = []
cc.log = lambda *a: seen.append(a)
pkt = struct.pack("<HHHH", 0x07FA, 0, 5, 1)
cc.feed(("a", 1), pkt)
cc.feed(("b", 2), pkt)
cc.feed(("a", 1), pkt)        # 同じ接続の二重取りは今までどおり捨てる
check("別の接続の同じ番号は捨てない", cc._diag07, 2)


# ---- F: 家計簿の保存に失敗したら、次の回でもう一度 ----
with tempfile.TemporaryDirectory() as d:
    lg = ledger_core.Ledger(os.path.join(d, "l.json"), log=lambda *a: None)
    lg._dirty = True
    with mock.patch.object(store_guard, "write_text", side_effect=OSError("x")):
        lg.save(force=True)
    check("保存に失敗しても次に書く", lg._dirty, True)

    # ---- G: 回廊の参加予定 ----
    k = kairou_core.Kairou(os.path.join(d, "k.json"))
    k.d.update(url="https://x.example", token="t", guild="123456")
    with mock.patch("urllib.request.urlopen", side_effect=http.client.IncompleteRead(b"")):
        try:
            k.refresh(force=True)
        except http.client.IncompleteRead:
            pass
    check("途中で切れても取得中のまま固まらない", (k.fetching, bool(k.d["err"])), (False, True))

print("NG {}件".format(len(fails)) if fails else "ALL OK")
sys.exit(1 if fails else 0)
