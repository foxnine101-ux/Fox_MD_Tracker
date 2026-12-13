# -*- coding: utf-8 -*-
"""
スキルのLv・精錬・ベースLv・ステータスで変わる属性耐性を、gear_info.json の各アイテムに "dy" として書き足す。

  node tools/probe_resist_heal.mjs <ラトリオのフォルダ> > probe_out.json
  python tools/make_resist_dynamic.py <ラトリオのフォルダ> probe_out.json [gear_info.json]

  ラトリオは「条件つきの属性耐性」を engine/status/resist-heal.js の ApplyAdditionalResistElement() に直接書いている。
  probe_resist_heal.mjs はその関数を、装備・精錬・スキルLv・ベースLv を1つずつ変えながら動かして、増減を表にする。
  この表を jRO のアイテム番号につなぎ(名前で。make_gear_info_ratorio.py と同じ)、gear_info.json の "dy" に入れる。
  "dy": {
    "b": {属性: %}                      条件なしで足す分(関数に直接書かれているもの)
    "r": {部位: {属性: [精錬0〜20の増減]}}  部位 h=頭 b=鎧 s=肩 f=靴 d=盾 w=右手武器 w2=左手武器
    "l": {属性: [[ベースLv○以上, %], …]}   ベースLvの段
    "k": {ゲームのスキル番号: {属性: [スキルLv0〜10の増減]}}
    "t": [[属性, [素ステータス…], 割る数, 掛ける数]]   floor(素ステータスの合計 ÷ 割る数) × 掛ける数
    "u": [[素ステータス, ○以上, {属性: %}]]
  }
  条件の入らないもの: 矢(装備の記録に無い)・職業・セット効果(複数の装備の組み合わせ)・名前の無い擬似行。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_gear_info_ratorio as G

ELES = G.ELES
SLOT = {"n_A_HEAD_DEF_PLUS": "h", "n_A_BODY_DEF_PLUS": "b", "n_A_SHOULDER_DEF_PLUS": "s", "n_A_SHOES_DEF_PLUS": "f",
        "n_A_SHIELD_DEF_PLUS": "d", "n_A_Weapon_ATKplus": "w", "n_A_Weapon2_ATKplus": "w2"}
# 素ステータスで決まるもの(ラトリオの関数に直接書いてある。probe は精錬・スキル・Lv だけ動かすのでここで手で足す)。キーは jRO のアイテム番号
STAT_RULES = {
    "480045": {"t": [["闇", ["STR", "LUK"], 18, 7], ["不死", ["STR", "LUK"], 18, 7], ["火", ["AGI", "VIT"], 18, 7],
                     ["水", ["AGI", "VIT"], 18, 7], ["風", ["INT", "DEX"], 18, 7], ["地", ["INT", "DEX"], 18, 7]]},      # ガーディアンオブソウル
    "490068": {"u": [["DEX", 125, {"火": 5, "水": 5, "風": 5, "地": 5}]]},                                               # リングオブヴィーナス(アクセ1のとき)
}


def vec_to_map(v):
    return {ELES[i]: x for i, x in enumerate(v) if x}


def tables(tb):
    """[[10個]…](段ごとの増減) → {属性: [段ごとの値]}。ぜんぶ0の属性は捨てる。"""
    out = {}
    for i, e in enumerate(ELES):
        col = [row[i] for row in tb]
        if any(col):
            while len(col) > 1 and col[-1] == col[-2]:      # 末尾の同じ値は省く(足りない分は最後の値を使う)
                col.pop()
            out[e] = col
    return out


def skill_ids(folder, skill_names):
    """ラトリオのスキル番号 → ゲームのスキル番号(名前が同じもの全部)。"""
    rows, _ = G.read_rows(os.path.join(folder, "engine", "skill", "skill.dat.js"))
    by_game = {}
    for k, v in skill_names.items():
        by_game.setdefault(v, []).append(int(k))
    out = {}
    for r in rows:
        if len(r) >= 4 and isinstance(r[2], str) and r[2] in by_game:
            out[r[0]] = by_game[r[2]]
    return out


def main(folder, probe_path, gear_path):
    sys.stdout.reconfigure(encoding="utf-8")
    P = json.load(open(probe_path, encoding="utf-8"))
    C, out = P["C"], P["out"]
    by_name = G.load_jro_ids(folder)
    names = {}
    for kind, fn, ni in (("装備", "item.dat.js", G.ITEM_NAME), ("カード", "card.dat.js", G.CARD_NAME)):
        rows, _ = G.read_rows(os.path.join(folder, "engine", "equip", fn))
        for r in rows:
            if len(r) > ni and isinstance(r[ni], str):
                names[(kind, r[0])] = r[ni]
    sk_names = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skill_names.json"), encoding="utf-8"))
    sk_map = skill_ids(folder, sk_names)
    base_char = (out.get("__char__") or {}).get("sk") or {}
    gear = json.load(open(gear_path, encoding="utf-8"))
    for g in gear.values():
        g.pop("dy", None)
        g.pop("rs", None)
    dy_all, skipped, no_skill = {}, [], set()
    for key, rec in out.items():
        if key == "__char__" or key.startswith("?"):
            continue
        kind = "カード" if key[0] == "C" else "装備"
        raw = key[2:]
        v = int(raw) if raw.isdigit() else C.get(raw)
        if "SET_ID" in raw:
            skipped.append((key, "セット効果"))
            continue
        nm = names.get((kind, v))
        ids = G.lookup(by_name, nm, kind) if nm and nm != "0" else None
        if not ids:
            skipped.append((key, "名前が無い擬似行" if not nm or nm == "0" else "jROの番号が見つからない: " + nm))
            continue
        dy = {}
        if rec.get("b"):
            dy["b"] = vec_to_map(rec["b"])
        for s, tb in (rec.get("ref") or {}).items():
            t = tables(tb)
            if t:
                dy.setdefault("r", {})[SLOT[s]] = t
        if rec.get("lv"):
            lv = {}
            for L, d in rec["lv"]:
                for i, e in enumerate(ELES):
                    lv.setdefault(e, []).append([L, d[i]])
            lv = {e: [x for x in rows if True] for e, rows in lv.items() if any(x[1] for x in rows)}
            if lv:
                dy["l"] = lv
        for sname, tb in (rec.get("sk") or {}).items():
            base = base_char.get(sname)
            if base:      # スキルそのものの効果(スキンテンパリング・フェイス)は装備の分ではない
                tb = [[a - b for a, b in zip(r1, r2)] for r1, r2 in zip(tb, base)]
            t = tables(tb)
            if not t:
                continue
            gids = sk_map.get(C.get(sname))
            if not gids:
                no_skill.add(sname)
                continue
            for gid in gids:
                dy.setdefault("k", {})[str(gid)] = t
        for iid in ids:
            d = dict(dy)
            for k, val in STAT_RULES.get(str(iid), {}).items():
                d[k] = val
            if d:
                dy_all.setdefault(str(iid), {}).update(d)
    for iid, extra in STAT_RULES.items():
        dy_all.setdefault(iid, {}).update(extra)
    for iid, dy in dy_all.items():
        gear.setdefault(iid, {})["dy"] = dy
    with open(gear_path, "w", encoding="utf-8", newline="") as f:
        json.dump(gear, f, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps({"dyを書いたアイテム": len(dy_all), "入れなかった": len(skipped), "名前に対応するスキルが無い": sorted(no_skill)}, ensure_ascii=False))
    for k, why in skipped:
        print("  skip", k, why)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gear_info.json"))
