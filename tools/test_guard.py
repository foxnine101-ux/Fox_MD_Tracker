"""「対策」タブ(guard_core.py と md_tracker の /api/guard まわり)の試験。 python tools/test_guard.py (何も書き出さない)

1. guard_core の計算: 倍率・割り戻し・カット率・判定・違うところ・死亡の見直し
2. md_tracker の _guard_view / _guard_overview / _gear_hint を、作りものの被ダメ記録と装備セットで通す
3. 本物の CharCore で、カードの耐性から items_profile が出て、比べに使えること
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import guard_core as G  # noqa: E402

fails = []


def check(label, ok):
    print(("OK  " if ok else "NG  ") + label)
    if not ok:
        fails.append(label)


# 属性の表(calc_data.json の ele と同じ向き: table[鎧の属性][攻撃の属性] = %)
TABLE = {"無": {e: 100 for e in G.ELES}, "念": dict({e: 100 for e in G.ELES}, 無=25, 念=125), "聖": dict({e: 100 for e in G.ELES}, 聖=0, 闇=125)}

# ---------- 1. guard_core ----------
P0 = {"armor": "無", "res": {}, "x": {}}
PN = {"armor": "無", "res": {"念": 70}, "x": {}}                       # 念70%
PG = {"armor": "念", "res": {}, "x": {}}                               # 念鎧
PX = {"armor": "無", "res": {"念": 200}, "x": {"種族:人間": 30, "魔法": 10, "遠距離": 20, "ボス": 15}}
check("倍率: 素の装備は 無属性の攻撃をそのまま", G.mult("物理・近接", "無", {}, P0, TABLE) == 1.0)
check("倍率: 念70% は念の攻撃を 0.3 倍", abs(G.mult("魔法", "念", {}, PN, TABLE) - 0.3) < 1e-9)
check("倍率: 念鎧は無属性の物理を 0.25 倍", abs(G.mult("物理・近接", "無", {}, PG, TABLE) - 0.25) < 1e-9)
check("倍率: 耐性は上限95%", abs(G.mult("魔法", "念", {}, {"armor": "無", "res": {"念": 200}}, {"無": {"念": 100}}) - 0.05) < 1e-9)
m = G.mult("魔法", "念", {"race": "人間", "boss": 1}, PX, {"無": {"念": 100}})
check("倍率: 種族・ボス・魔法も掛かる", abs(m - 0.05 * 0.7 * 0.85 * 0.9) < 1e-9)
check("倍率: 遠距離は物理・遠距離だけ", abs(G.mult("物理・遠距離", "無", {}, PX, TABLE) - 0.8) < 1e-9 and G.mult("物理・近接", "無", {}, PX, TABLE) == 1.0)
check("倍率: 固定・属性なし・種類不明は比べない", G.mult("固定", "無", {}, P0, TABLE) is None and G.mult("魔法", "属性なし", {}, P0, TABLE) is None and G.mult("", "無", {}, P0, TABLE) is None)
check("倍率: 属性が並んでいたら平均", abs(G.mult("魔法", "念/無", {}, PN, TABLE) - (0.3 + 1.0) / 2) < 1e-9)
check("属性の分け方", G.eles_of("火/風") == ["火", "風"] and G.eles_of("属性なし") == [] and G.eles_of("") == [])

sp = G.split_rows([{"kind": "物理", "ele": "無", "sum": 1000, "n": 10, "near": 600, "far": 300}])
check("物理を近接・遠距離・残りに分ける", [(r["kind"], r["sum"]) for r in sp] == [("物理・近接", 600), ("物理・遠距離", 300), ("物理", 100)])

# 念の魔法 3000(素の装備で受けた) + 無属性の物理 1000(素) + 固定 500
rows = [{"gear": "A", "src": "ウィスパー", "skill": "Mソウルストライク", "kind": "魔法", "ele": "念", "mob": {}, "n": 3, "sum": 3000, "max": 1500},
        {"gear": "A", "src": "オーク", "skill": "通常攻撃", "kind": "物理・近接", "ele": "無", "mob": {}, "n": 5, "sum": 1000, "max": 300},
        {"gear": "A", "src": "オーク", "skill": "毒の霧", "kind": "固定", "ele": "毒", "mob": {}, "n": 1, "sum": 500, "max": 500},
        {"gear": "", "src": "オーク", "skill": "通常攻撃", "kind": "物理・近接", "ele": "無", "mob": {}, "n": 1, "sum": 200, "max": 200},
        {"gear": "A", "src": "?", "skill": "?", "kind": "", "ele": "", "mob": {}, "n": 1, "sum": 100, "max": 100}]
cands = [{"id": "A", "label": "素", "prof": P0}, {"id": "N", "label": "念70", "prof": PN}, {"id": "G", "label": "念鎧", "prof": PG}]
ev = G.evaluate(rows, cands, TABLE, {"A": P0})
check("合計・固定・記録なし・不明を分けて数える", (ev["total"], ev["raw"], ev["fixed"], ev["nogear"], ev["unknown"]) == (4800, 4000, 500, 200, 100))
cut = {c["id"]: c["cut"] for c in ev["cands"]}
# 念70: 3000*0.3 + 1000 = 1900 → 52.5% / 念鎧: 3000*1.25 + 1000*0.25 = 4000 → 0% / 素: 0%
check("カット率: 念70% がいちばん", ev["cands"][0]["id"] == "N" and cut["N"] == 52.5 and cut["A"] == 0.0 and cut["G"] == 0.0)
check("受けた割合: 念の魔法 75%・無の物理 25%", ev["share"] == [["念", "魔法", 75], ["無", "物理・近接", 25]])
check("危ない攻撃: 軽減前の一撃が大きい順", [t["src"] for t in ev["top"]] == ["ウィスパー", "オーク"] and ev["top"][0]["raw_max"] == 1500)
check("一撃の見込み: 念70% なら 450", G.hit_under(ev["top"][0], PN, TABLE) == 450)
# 割り戻し: 念70% を着て受けた 900 は、軽減前 3000
ev2 = G.evaluate([dict(rows[0], gear="N", sum=900, max=450)], cands, TABLE, {"N": PN})
check("割り戻し: 着ていた装備の軽減で軽減前に戻す", ev2["raw"] == 3000 and {c["id"]: c["est"] for c in ev2["cands"]}["A"] == 3000)
check("ほぼ 0 の倍率で受けた分は割り戻さない(聖鎧で聖)", G.evaluate([dict(rows[0], gear="Z", ele="聖")], cands, TABLE, {"Z": {"armor": "聖"}})["raw"] == 0)
check("判定 ◎○△", [G.judge(50, 52)[0], G.judge(40, 49)[0], G.judge(10, 52)[0]] == ["◎", "○", "△"])
gp = G.gaps(ev["share"], P0, PN, TABLE)
check("違うところ: 念の受ける割合 100% → 30%", len(gp) == 1 and gp[0]["ele"] == "念" and gp[0]["now"]["rate"] == 100 and gp[0]["best"]["rate"] == 30 and gp[0]["pct"] == 75)
check("違うところ: 同じなら出さない", G.gaps(ev["share"], PN, PN, TABLE) == [])
hits = [[-3, "ウィスパー", "Mソウルストライク", 1500, 1], [-2, "オーク", "通常攻撃", 300, 1], [-1, "自分", "グランドクロス", 200, 1], [0, "?", "?", 100, 1]]
kinds = {"Mソウルストライク": ["魔法", "念"], "通常攻撃": ["物理・近接", "無"]}
real, est, skip = G.survive(hits, P0, PN, {}, kinds, TABLE, 2000)
check("死亡の見直し: 念70% なら 2100 → 1050", (real, est, skip) == (2100, 1050, 100))
check("死亡の見直し: 着ていた装備が分からなければ全部そのまま", G.survive(hits, None, PN, {}, kinds, TABLE, 2000) == (2100, 2100, 1900))

# ---------- 2. md_tracker の画面用のまとめ ----------
import md_tracker as mt  # noqa: E402
import char_core  # noqa: E402
PROFS = {"setA": {"armor": "", "res": {}, "x": {}}, "setN": {"armor": "", "res": {"念": 70}, "x": {}}, "shG": {"armor": "念", "res": {}, "x": {}}}


class FakeChars(object):
    def __init__(self):
        self.sets = {"setA": {"items": ["setA"], "tag": "A", "chars": {"テスト": {}}}, "setN": {"items": ["setN"], "tag": "B", "chars": {"テスト": {}}},
                     "setU": {"items": ["setA"], "auto": "+0ｺｯﾄﾝ", "chars": {"テスト": {}}}}
        self.shadows = {"shG": {"items": ["shG"], "tag": "S1", "chars": {"テスト": {}}}}
        self.chars = {"テスト": {"equips": [{"wear": 16, "k": "setA"}], "cur_set": "setA", "cur_shadow": "", "derived": {"MaxHP": 2000}}}

    def items_profile(self, items):
        out = {"armor": "", "res": {}, "x": {}}
        for k in items:
            k = k.get("k") if isinstance(k, dict) else k
            p = PROFS[k]
            out["armor"] = p["armor"] or out["armor"]
            for e, v in p["res"].items():
                out["res"][e] = out["res"].get(e, 0) + v
        return out

    def _worn(self, ch):
        return [{"name": "ゴーストリングカード"}]

    def _item_view(self, it):
        return {"name": it["name"], "cards": []}


PLACE = "MD 星座の塔"


class FakeDmg(object):
    def __init__(self):
        r = lambda n, s, mx, t: [n, s, mx, t, n, 0, 0, t, 0, 0, 0, 0]
        self.stats = {"テスト": {"MD 1@ws": {"ウィスパー|Mソウルストライク": r(4, 3900, 1500, 1000), "オーク|通常攻撃": r(5, 1000, 300, 990), "オーク|毒の霧": r(1, 500, 500, 980)},
                               "フィールド プロンテラ": {"オーク|通常攻撃": r(1, 50, 50, 500)}, "不明": {"オーク|通常攻撃": r(1, 50, 50, 10)}}}
        self.gstats = {"テスト": {"MD 1@ws": {"setA": {"ウィスパー|Mソウルストライク": r(3, 3000, 1500, 1000), "オーク|通常攻撃": r(5, 1000, 300, 990), "オーク|毒の霧": r(1, 500, 500, 980)},
                                               "setN+shG": {"ウィスパー|Mソウルストライク": r(1, 900, 900, 800)}}}}
        self.deaths = [{"t": 1001, "char": "テスト", "where": "MD 1@ws", "hp": 1, "maxhp": 2000, "gear": "setA", "trace": [[-5, 2000]],
                        "hits": [[-3, "ウィスパー", "Mソウルストライク", 1500, 1], [-1, "ウィスパー", "Mソウルストライク", 1500, 1]]},
                       {"t": 900, "char": "テスト", "where": "フィールド プロンテラ", "hp": 1, "maxhp": 2000, "hits": []}]

    def kinds(self):
        return {"通常攻撃": ["物理・近接", "無"], "Mソウルストライク": ["魔法", "念"], "毒の霧": ["固定", "毒"]}

    def mob_view(self):
        return {}

    def canon_where(self, w):
        return PLACE if w == "MD 1@ws" else w

    def _where(self, key):
        return "MD 1@ws"

    def place_guide(self, place):
        return {"got": [{"name": "stun", "label": "スタン", "n": 2, "src": [["オーク", "スタンアタック"]]}],
                "counter": {"スタン": [["カード", "ゴーストリングカード", 100, ""], ["カード", "オークヒーローカード", 100, ""]]}}


class FakeCore(object):
    conn = {"k": {"name": "テスト", "map": "1@ws"}}
    currents = {"k": "テスト"}


mt.CHARS, mt.DMG = FakeChars(), FakeDmg()
mt.CALC_DATA["ele"] = {"": TABLE["無"], **TABLE}
v = mt._guard_view(FakeCore(), "テスト", "")
check("場所: いまいる場所を選ぶ・「不明」は出さない", v["place"] == PLACE and v["here"] == PLACE and [p for p, _ in v["places"]] == [PLACE, "フィールド プロンテラ"])
ids = {c["id"]: c for c in v["eval"]["cands"]}
check("比べる装備: 登録した記号つき × シャドウ + 着ていた装備(登録していない setU は入らない)", set(ids) == {"setA+shG", "setN+shG", "setA"} and "setU" not in ids)
check("いちばん良い: B(念70) + S1", v["best"] == "setN+shG" and ids["setN+shG"]["label"] == "B + S1")
check("いまの装備: A(印 now)", v["nowid"] == "setA" and ids["setA"].get("now") and v["judge"]["mark"] == "△")
check("よく着ていた: A(9回)", v["most"] == "setA" and ids["setA"]["n"] == 9)
check("違うところ: 念を受ける割合 100% → 38%(念鎧125% × 念70%)", v["gaps"] and v["gaps"][0]["ele"] == "念" and v["gaps"][0]["now"]["rate"] == 100 and v["gaps"][0]["best"]["rate"] == 38)
check("記録の無い分・固定の分を分けて数える", v["eval"]["nogear"] == 0 and v["eval"]["fixed"] == 500 and v["eval"]["total"] == 5400)
check("死亡: その場所の死亡だけ・着ていた装備で見直す", len(v["deaths"]) == 1 and v["deaths"][0]["gear_label"] == "A" and v["deaths"][0]["real"] == 3000)
d0 = v["deaths"][0]
check("死亡: B + S1 なら 3000 → 1125(念鎧で念は125%・念70% → 0.375)で耐えられた見込み", d0["est"] == 1125 and d0["live"] is True)
check("状態異常: いまの装備に対策あり", v["ails"] and v["ails"][0]["have"] == ["ゴーストリングカード"])
check("最大HP・ログイン中", v["maxhp"] == 2000 and v["live"] is True)
check("危ない攻撃: B+S1 で受けた 900 は軽減前 2400 → いまの装備なら 2400・いちばん良い装備なら 900", v["eval"]["top"][0]["raw_max"] == 2400 and v["eval"]["top"][0]["now"] == 2400 and v["eval"]["top"][0]["best"] == 900)
v2 = mt._guard_view(FakeCore(), "", "フィールド プロンテラ")
check("全キャラ・装備の記録が無い場所: 比べられない分として数える", v2["place"] == "フィールド プロンテラ" and v2["eval"]["nogear"] == 50 and v2["eval"]["raw"] == 0 and "judge" not in v2)
ov = mt._guard_overview(FakeCore(), "テスト")
check("全部の場所: いちばん良い装備とよく着ていた装備", ov[0]["place"] == PLACE and ov[0]["best"] == "B + S1" and ov[0]["most"] == "A" and ov[1].get("none") == 1)
import json  # noqa: E402
json.dumps(v, ensure_ascii=False)
json.dumps(ov, ensure_ascii=False)
check("JSON にできる", True)
rooms = [{"rows": [["setA", "ウィスパー", "Mソウルストライク", "念", "魔法", 3, 3000, 1500]], "gear": [{"gear": "setA", "n": 3}]}]
mt._gear_hint(rooms)
check("階の表の目安も同じ計算: B + S1 がいちばん", rooms[0]["hint"]["main"][0]["tag"] == "B + S1" and rooms[0]["share"] == [["念", 100]] and rooms[0]["gear"][0]["label"] == "A" and "rows" not in rooms[0])

# ---------- 3. 本物の CharCore で items_profile ----------
cc = char_core.CharCore(md=None, log=lambda *x: None)
prof = cc.items_profile([{"itemId": 2302, "wear": 16, "refine": 0, "cards": [{"id": 4047}]}])      # コットンシャツ + ゴーストリングカード
check("本物の装備: ゴーストリングカードで念鎧", prof.get("armor") == "念")
mm = G.mult("物理・近接", "無", {}, prof, json.load(open(mt.resource("calc_data.json"), encoding="utf-8"))["ele"])
check("本物の属性の表: 念鎧は無属性の物理を 25%", mm is not None and abs(mm - 0.25) < 1e-9)

print("\n" + ("全部 OK" if not fails else "NG %d 件: %s" % (len(fails), fails)))
sys.exit(1 if fails else 0)
