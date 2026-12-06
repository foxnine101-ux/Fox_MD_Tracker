"""死亡の記録(dmg_core の _life/_death)の試験。 python tools/test_death_record.py (何も書き出さない)

2026-12-06 の実機の死亡調査(FoxNine・グランドクロスの自傷死 / FoxSeven・毒薬の瓶)の通信の形をそのまま流す:
  HP は 00B0 の変数5(被ダメのたびに届く)・自傷は 01DE(技254・自分→自分)・最後の一撃は HP の通信が来ず、
  自分の 0080 理由=1 のあとに HP=1 が届く・復活は自分の 0148。
"""
import os, struct, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import dmg_core  # noqa: E402

AID = 3102314
KEY = "k"
fails = []


class MD(object):
    def __init__(self):
        self.conn = {KEY: {"aid": AID, "map": "06y1@gol1b2", "md": "生体工学研究所の記録（4thモード）"}}
        self.account_aids = set()

    def name_for(self, key):
        return "FoxNine@18.182.57.201"


def check(label, ok):
    print(("OK  " if ok else "NG  ") + label)
    if not ok:
        fails.append(label)


def hp(v, var=5):
    return struct.pack("<HHi", 0x00B0, var, v)


def skill(src, tgt, dmg, skid=254, div=1):
    return struct.pack("<HHIIIIIiHHB", 0x01DE, skid, src, tgt, 1, 0, 400, dmg, 1, div, 6)


def vanish(i, reason):
    return struct.pack("<HIB", 0x0080, i, reason)


def new():
    d = dmg_core.DmgCore(MD(), {254: "グランドクロス"})
    return d


def feed(d, *pkts):
    for p in pkts:
        d.feed(KEY, p)


# 1. グランドクロスの自傷死: 1093 → (683) → 410 → (701・HPの通信なし) → 死亡 → HP=1
d = new()
feed(d, hp(78529, 6), hp(1093), skill(AID, AID, 683), hp(410), skill(AID, AID, 701), vanish(AID, 1), hp(1))
r = d.deaths[-1] if d.deaths else {}
check("死亡を1件記録", len(d.deaths) == 1)
check("最後のHP = 410", r.get("hp") == 410)
check("最後の一撃が 291 超過(701 - 410)", r.get("over") == 291)
check("原因は自傷(グランドクロス)", "自傷" in r.get("cause", "") and "グランドクロス" in r.get("cause", ""))
check("直前の被ダメ 2件", len(r.get("hits", [])) == 2 and r["hits"][-1][3] == 701)
check("最大HPが入る", r.get("maxhp") == 78529)
check("場所が入る", r.get("where") == "生体工学研究所の記録（4thモード）")

# 2. 復活(自分の 0148)
feed(d, hp(60328), struct.pack("<HIH", 0x0148, AID, 0))
check("復活の時刻が入る", bool(d.deaths[-1].get("revive")))

# 3. 毒薬の瓶: 被ダメの通信が無い
d = new()
feed(d, hp(1261), vanish(AID, 1), hp(1))
r = d.deaths[-1]
check("被ダメが無ければ「被ダメ以外」", "被ダメ以外" in r["cause"] and r["hp"] == 1261 and r["over"] is None)

# 4. 敵の攻撃
d = new()
feed(d, hp(3000), skill(777, AID, 3500, skid=0), vanish(AID, 1))
r = d.deaths[-1]
check("敵の攻撃: 相手と超過(3500 - 3000)", "ID777" in r["cause"] and r["over"] == 500)

# 5. 合図にならないもの
d = new()
feed(d, hp(3000), vanish(AID + 1, 1), vanish(AID, 0), vanish(AID, 2))
check("他人の 0080・理由が1でないものは死亡にしない", not d.deaths)
feed(d, vanish(AID, 1), vanish(AID, 1))
check("同じ死亡の二重取りをしない", len(d.deaths) == 1)

# 6. 保存と読み込み
d2 = new()
d2.restore(d.snapshot())
check("保存して読み直せる", len(d2.deaths) == 1 and d2.deaths[0]["char"] == d.deaths[0]["char"])

# 7. 既存の処理(0080 の「相手が消えた」)を止めていない
d = new()
d.pos[999] = [0, 0, 0, 0, 0, 0]
feed(d, vanish(999, 0))
check("0080 の既存の処理が動く(位置の記録が消える)", 999 not in d.pos)

print("\n失敗 {} 件".format(len(fails)) if fails else "\nすべて OK")
sys.exit(1 if fails else 0)
