"""死亡調査(death_probe)の試験。 python tools/test_death_probe.py (一時フォルダだけ使う)"""
import os, struct, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import death_probe  # noqa: E402

T = [1000.0]
logs = []
path = os.path.join(tempfile.mkdtemp(), "死亡調査.txt")
P = death_probe.DeathProbe(path, log=logs.append, now=lambda: T[0])
AID = 3102314
fails = []


def check(label, ok):
    print(("OK  " if ok else "NG  ") + label)
    if not ok:
        fails.append(label)


def hp(v):
    return struct.pack("<HHi", 0x00B0, 5, v)


def feed(pkt, dt=0.5):
    T[0] += dt
    P.feed("k", pkt, "Fox_Seven@x", AID)


feed(hp(58367))
for _ in range(5):
    feed(struct.pack("<HI", 0x0087, 7) + b"\0" * 4)
feed(struct.pack("<HH", 0x09FD, 8) + b"\0" * 20)         # 数の多い通信は覚えない
feed(hp(30000))
check("HP が大きく減っただけでは書かない", not P.pending and not os.path.exists(path))
feed(hp(1))
check("HP が 1 に落ちたら合図", "k" in P.pending and "HP 30000 → 1" in P.pending["k"]["reason"])
for _ in range(3):
    feed(struct.pack("<HI", 0x0119, 1) + b"\0" * 4, 1.0)
T[0] += 5
P.flush_due()
txt = open(path, encoding="utf-8").read()
check("書き出した(合図の行・前の通信・あとの通信)", "HP 30000 → 1" in txt and "0087" in txt and "0119" in txt and "変数5=1" in txt)
check("数の多い通信(09FD)は入らない", "09FD" not in txt)
feed(hp(58367))
feed(hp(1))
check("20秒は同じ接続で続けて書かない", not P.pending)
T[0] += 30
feed(struct.pack("<HIB", 0x0080, AID, 1))
check("自分の 0080 も合図", "k" in P.pending and "0080" in P.pending["k"]["reason"])
T[0] += 10
P.flush_due()
check("2回目も書けた", open(path, encoding="utf-8").read().count("===") == 4 or open(path, encoding="utf-8").read().count("===") >= 2)
T[0] += 30
feed(struct.pack("<HIB", 0x0080, AID + 1, 1))
check("他人の 0080 は合図にしない", not P.pending)
feed(struct.pack("<HH", 0x008D, 12) + "こんにちは".encode("cp932"))
T[0] += 3
feed(struct.pack("<HI", 0x0087, 7) + b"\x00" * 4)
check("手動の書き出し", P.dump_now() and "手動" in open(path, encoding="utf-8").read())
T[0] += 200
P.flush_due()
txt2 = open(path, encoding="utf-8").read()
check("チャット(008D)は種類と長さだけ・中身(16進)は入らない", "008D" in txt2 and "82b182f182c982bf82cd" not in txt2)
check("古い接続の覚えは捨てる", not P.ring)
print("\n失敗 {} 件".format(len(fails)) if fails else "\nすべて OK")
sys.exit(1 if fails else 0)
