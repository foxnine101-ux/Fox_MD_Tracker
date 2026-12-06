"""MD の名前の決め方の試験。 python tools/test_md_place.py (何も書き出さない)

2026-12-06 の件: gol1b2(生体実験棟(4th))が、履歴で「シミュレーション戦闘」と覚えられて被ダメ画面に出た。
  ・md_core: 入場の前後60秒の「…入場時間制限」のクエストと合わない MD の名前は直す・空なら履歴の名前で埋める
  ・map_ledger: gol1b2 / gol2b2 はマップの名前を固定(MD の名前ではない)
  ・dmg_core._place_maps: 古い記録ほど票を軽く・別のマップの公式名と同じ名前が付いた持ち越しは採用しない
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import map_ledger  # noqa: E402
import md_core  # noqa: E402
import dmg_core  # noqa: E402

NAME = "Fox_Eight@18.182.57.201"
MD4 = "生体工学研究所の記録（4thモード）"
SIM = "シミュレーション戦闘"
NOW = [1796549000.0]
fails = []


def check(label, got, want):
    ok = got == want
    print(("OK  " if ok else "NG  ") + label + ("" if ok else "  got={!r} want={!r}".format(got, want)))
    if not ok:
        fails.append(label)


# ---- 1. 台帳 ----
check("台帳 gol1b2", map_ledger.name_of("06y1@gol1b2"), "生体実験棟(4th)")
check("台帳 gol2b2", map_ledger.name_of("gol2b2"), "死体保管所(4th)")

# ---- 2. md_core: クエストとの突き合わせ ----
QID_4TH, QID_SIM = 18001, 18002
names = {QID_4TH: "生体工学研究所の記録‐4th‐入場時間制限", QID_SIM: "シミュレーション戦闘‐入場時間制限"}


def core():
    c = md_core.MDCore(quest_names=dict(names), now_func=lambda: NOW[0], log=lambda *a: None)
    c.history = [{"char": NAME, "map": "0eh1@gol1b2", "md": MD4, "t": 1}, {"char": NAME, "map": "0u31@jca_2", "md": SIM, "t": 2}]
    return c


def enter(c, quest, cur_md, order="quest_first"):
    ch = c._char(NAME)
    c.conn = {"k": {"name": NAME, "md": cur_md, "md_t": 5}}
    ch["quests"] = {}
    if quest and order == "quest_first":
        ch["quests"][quest] = {"end": int(NOW[0]) + 300, "since": int(NOW[0]) - 5}
    c._apply2(NAME, ("enter", "06y1@gol1b2", NOW[0]), ch)
    if quest and order == "quest_after":      # 入場のあとに入場制限が届く(18:16:35 入場 → 18:16:55 クエスト)
        c._apply2(NAME, ("add", (quest, 0, NOW[0] + 20, int(NOW[0]) + 320), NOW[0] + 20), ch)
    return c.history[-1]["md"]


check("クエストなし・名前そのまま", enter(core(), None, SIM), SIM)
check("4th の制限・持ち越しの「シミュ」→ 4th", enter(core(), QID_4TH, SIM), MD4)
check("4th の制限・名前が空 → 4th", enter(core(), QID_4TH, ""), MD4)
check("4th の制限・名前が合っている → そのまま", enter(core(), QID_4TH, MD4), MD4)
check("シミュの制限・名前がシミュ → そのまま", enter(core(), QID_SIM, SIM), SIM)
check("入場のあとに制限が届く(空 → 4th)", enter(core(), QID_4TH, "", "quest_after"), MD4)
c = core()
c.history = [{"char": NAME, "map": "x@herbs2", "md": MD4, "t": 1}, {"char": NAME, "map": "y@herbs2", "md": "生体工学研究所の記録（4th別名）", "t": 2}]
check("履歴の名前が2つに割れる → 空(決めつけない)", enter(c, QID_4TH, SIM), "")

check("英語の名前は触らない", enter(core(), QID_4TH, "security area"), "security area")
c = core()
ch = c._char(NAME)
ch["quests"] = {QID_SIM: {"end": int(NOW[0]) + 300, "since": int(NOW[0]) - 50}}      # 50秒前に別の MD(シミュ)に入った名残
c.conn = {"k": {"name": NAME, "md": MD4, "md_t": 5}}
c._apply2(NAME, ("enter", "06y1@gol1b2", NOW[0]), ch)
check("すぐ別の MD に入り直しても、前の MD の制限で上書きしない", c.history[-1]["md"], MD4)

# ---- 3. dmg_core._place_maps ----


class Off(object):
    maplist = [["1@gol1b2", "生体実験棟(4th)"], ["1@jca_1", SIM], ["1@jca_2", SIM], ["1@herbs2", "隠された花園（保安区域）"], ["1@wtgsb", "旧バルター号捜索"]]


class MD(object):
    history = []


def place(hist):
    d = dmg_core.DmgCore(MD())
    d.official = Off()
    MD.history = hist
    return d._place_maps()[0]


now = time.time()
D = 86400


def H(mp, md, days_ago):
    return {"char": NAME, "map": "0aa1@" + mp, "md": md, "t": int(now - days_ago * D)}


# 持ち越し: 38回「シミュ」が gol1b2 に付いた(公式名は 生体実験棟) → 採用しない
check("持ち越しの名前は覚えない(gol1b2・残った票で 4th)", place([H("gol1b2", SIM, 3) for _ in range(38)] + [H("gol1b2", MD4, 7) for _ in range(4)]).get("gol1b2"), MD4)
check("持ち越しだけなら何も覚えない(gol1b2)", "gol1b2" in place([H("gol1b2", SIM, 3) for _ in range(38)]), False)
# 公式名の違う4th: herbs2 は公式名と別でも、ほかのマップの公式名ではないので覚える
check("herbs2 の 4th は覚える", place([H("herbs2", MD4, 3) for _ in range(5)]).get("herbs2"), MD4)
# jca は公式名と同じなので残る
check("jca_1 のシミュは覚える", place([H("jca_1", SIM, 3) for _ in range(5)]).get("jca_1"), SIM)
# 古い記録ほど軽い: 40日前に10回・昨日から5回 → 新しいほうが勝つ(重みなしなら 10:5 で決まらない)
mix = [H("herbs2", SIM + "2", 40) for _ in range(10)] + [H("herbs2", MD4, 1) for _ in range(5)]
check("古い票が軽い(新しい名前に切り替わる)", place(mix).get("herbs2"), MD4)
# 票が割れたままなら決めない(直近で拮抗)
check("拮抗は決めない", "herbs2" in place([H("herbs2", MD4, 1) for _ in range(3)] + [H("herbs2", MD4 + "別", 1) for _ in range(3)]), False)
# 3回に満たなければ決めない
check("2回だけは決めない", "herbs2" in place([H("herbs2", MD4, 1) for _ in range(2)]), False)

print("\n失敗 {} 件".format(len(fails)) if fails else "\nすべて OK")
sys.exit(1 if fails else 0)
