# -*- coding: utf-8 -*-
"""スキルLv・精錬・ベースLv・ステータスで変わる属性耐性(gear_info の "dy")の試験。  python tools/test_resist_dynamic.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import char_core as C

cc = C.CharCore()
bad = 0


def W(i, w, r=0, t=4, cards=()):
    return {"itemId": i, "wear": w, "refine": r, "type": t, "cards": [{"id": c} for c in cards], "options": []}


def check(name, got, want):
    global bad
    ok = got == want
    bad += 0 if ok else 1
    print(("OK  " if ok else "NG  ") + name + ("" if ok else "  got=%r want=%r" % (got, want)))


ST = {k: {"base": 1} for k in ("STR", "AGI", "VIT", "INT", "DEX", "LUK")}
# 禁忌の魔導書: サモンの習得Lv×10%。スキルが無ければ0
cc.chars = {"a": {"equips": [W(28943, 32)], "skills": {"2457": 5, "2458": 3}, "stats": ST}}
check("禁忌 火5水3", cc.gear_profile("a")["res"], {"火": 50, "水": 30})
cc.chars["a"]["skills"] = {}
check("禁忌 スキル無し", cc.gear_profile("a")["res"], {})
# マッドハッター: 頭の精錬×5%闇。ガーディアンオブソウル: 素STR+LUK÷18×7
cc.chars = {"b": {"equips": [W(19107, 256, 10), W(480045, 8)], "skills": {}, "stats": dict(ST, STR={"base": 100}, LUK={"base": 80})}}
check("マッドハッター+GoS", cc.gear_profile("b")["res"], {"念": -7, "聖": -7, "闇": 50 + 70, "不死": 70})
# スキルそのもの: スキンテンパリング4 → 無+4 火+16 / フェイス3 → 聖+15
cc.chars = {"c": {"equips": [], "skills": {"109": 4, "248": 3}, "stats": ST}}
check("スキンテンパリング・フェイス", cc.gear_profile("c")["res"], {"無": 4, "火": 16, "聖": 15})
# ベースLv: イルシオンウィングI(無+5・Lv170以上)
cc.chars = {"d": {"equips": [W(20933, 4)], "skills": {}, "stats": ST, "derived": {"BaseLv": 175}}}
check("イルシオンウィング Lv175", cc.gear_profile("d")["res"].get("無"), 20)
cc.chars["d"]["derived"] = {"BaseLv": 150}
check("イルシオンウィング Lv150", cc.gear_profile("d")["res"].get("無"), 15)
# 装備セット(キャラ無し)は精錬の分だけ。スキル・Lv・ステータスは入れない
p = cc.items_profile([W(19107, 256, 6), W(28943, 32)])
check("セットの耐性は精錬のみ", p["res"], {"闇": 30})
print("失敗 %d 件" % bad if bad else "すべて OK")
sys.exit(1 if bad else 0)
