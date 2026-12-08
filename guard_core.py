"""「対策」: その場所で、死なない装備をちゃんと着ていたか・いま着ているか・次はどれにするか。

受けたダメージ(装備で減ったあとの数字)を、当たったときの装備の軽減で割り戻して「軽減前」にし、
別の装備の軽減をかけ直して比べる(被ダメシミュ web/12_sim_dmgcheck.js の simStages と同じ考え)。

装備で変わる軽減だけを入れる(どれも装備・カード・エンチャント・ランダムOPから出した目安):
  鎧の属性の相性(calc_data.json の ele[鎧][攻撃]) × 属性耐性(上限95%) × 種族 × ボス/一般 × サイズ × 遠距離(物理・遠距離だけ) × 魔法(魔法だけ)
入れていないもの: DEF・MDEF・RES・MRES(ステータスしだい)、セット効果・条件つきの効果、スキル・薬などの一時的な効果。
固定ダメージ・「属性なし」(反射など)は装備では減らないので、比べる数に入れず「装備では減らせない分」として別に数える。
種類や属性が分からない攻撃も比べる数に入れない(「分からない分」)。

標準ライブラリだけ。md_tracker から呼ぶ(画面は web/37_guard.js)。試験: tools/test_guard.py
"""

ELES = ("無", "水", "地", "火", "風", "毒", "聖", "闇", "念", "不死")
RES_CAP = 95          # 属性耐性の上限(%)
MIN_MULT = 0.02       # これより小さい倍率で受けたダメージは割り戻さない(ほぼ 0 で割ると数字が暴れる。装備のまとめが違っている疑い)
NEAR_DIFF = 3.0       # いちばん良い装備とのカットの差がこれ以内なら「◎」
OK_DIFF = 10.0        # これ以内なら「○」(それより大きいと「△ もっと良いのがある」)


def _first(v):
    return str(v if v is not None else "").split("/")[0].strip()


def _pct(v):
    return max(0.0, 1.0 - (v or 0) / 100.0)


def eles_of(ele):
    """攻撃の属性(「火/風」のように並んでいることがある)→ 属性のリスト。比べられないもの(空・不明・属性なし)は []。"""
    out = []
    for e in str(ele or "").split("/"):
        e = e.strip()
        if e in ELES and e not in out:
            out.append(e)
    return out


def mult(kind, ele, mob, prof, table):
    """装備 prof で受けたときの倍率(1 = そのまま)。装備で減らない・分からない攻撃は None。
    kind: 物理・近接/物理・遠距離/物理/魔法/固定。ele: 攻撃の属性。mob: {race, size, boss}(分からなければ {})。
    prof: {"armor": 鎧の属性, "res": {属性: %}, "x": {"種族:人間": %, "ボス": %, "サイズ:大": %, "遠距離": %, "魔法": %}}"""
    if kind == "固定" or not kind:
        return None
    es = eles_of(ele)
    if not es:
        return None
    armor = (prof or {}).get("armor") or "無"
    res = (prof or {}).get("res") or {}
    x = (prof or {}).get("x") or {}
    m = 0.0
    for e in es:                                      # 属性が並んでいるときは平均
        tbl = ((table or {}).get(armor) or {}).get(e)
        m += (100 if tbl is None else tbl) / 100.0 * _pct(min(res.get(e, 0), RES_CAP))
    m /= len(es)
    mob = mob or {}
    race, size, boss = _first(mob.get("race")), _first(mob.get("size")), str(mob.get("boss", ""))
    if race:
        m *= _pct(x.get("種族:" + race))
    if boss[:1] in ("0", "1"):
        m *= _pct(x.get("ボス" if boss[:1] == "1" else "一般"))
    if size:
        m *= _pct(x.get("サイズ:" + size))
    if kind == "物理・遠距離":
        m *= _pct(x.get("遠距離"))
    if kind == "魔法":
        m *= _pct(x.get("魔法"))
    return m


def split_rows(rows):
    """物理で近接/遠距離の合計([near]/[far])があるものは2つに分ける。"""
    out = []
    for r in rows:
        kind = r.get("kind") or ""
        near, far, tot = r.get("near") or 0, r.get("far") or 0, r.get("sum") or 0
        if kind.startswith("物理") and (near or far) and tot:
            rest = max(0, tot - near - far)
            for k, s in (("物理・近接", near), ("物理・遠距離", far), (kind, rest)):
                if s > 0:
                    q = dict(r)
                    q.update(kind=k, sum=s, n=max(1, round((r.get("n") or 1) * s / tot)))
                    out.append(q)
        else:
            out.append(r)
    return out


def evaluate(rows, cands, table, profs=None):
    """場所1つ(や階1つ)の比べ。
    rows: [{"gear": 当たったときの装備ID("" = 記録なし), "src", "skill", "kind", "ele", "mob": {...}, "n", "sum", "max", "near", "far"}]
    cands: [{"id", "label", "prof"}](比べる装備)。profs: {装備ID: prof}(当たったときの装備の軽減。割り戻し用)
    返す: {"total": 受けた合計, "raw": 割り戻した軽減前の合計(比べられる分), "fixed": 装備では減らない分, "unknown": 分からない分,
           "nogear": 装備の記録が無い分, "share": [[属性, 種類, %]], "cands": [{"id", "label", "cut", "n", "top": [...]}], "top": [危ない攻撃]}"""
    profs = profs or {}
    rows = split_rows(rows)
    total = fixed = unknown = nogear = raw_sum = 0.0
    used = []                                          # (row, 軽減前の合計, 軽減前の最大)
    share = {}
    for r in rows:
        s = float(r.get("sum") or 0)
        total += s
        kind, ele = r.get("kind") or "", r.get("ele") or ""
        if kind == "固定" or ele == "属性なし":
            fixed += s
            continue
        if not kind or not eles_of(ele):
            unknown += s
            continue
        gp = profs.get(r.get("gear") or "")
        if gp is None:
            nogear += s
            continue
        m0 = mult(kind, ele, r.get("mob"), gp, table)
        if m0 is None or m0 < MIN_MULT:
            unknown += s
            continue
        raw, rmax = s / m0, float(r.get("max") or 0) / m0
        raw_sum += raw
        used.append((r, raw, rmax))
        key = ("/".join(eles_of(ele)), kind)
        share[key] = share.get(key, 0) + raw
    out_c = []
    for c in cands:
        est = 0.0
        for r, raw, _ in used:
            est += raw * mult(r.get("kind"), r.get("ele"), r.get("mob"), c.get("prof"), table)
        cut = (1 - est / raw_sum) * 100 if raw_sum else 0.0
        out_c.append(dict(c, cut=round(cut, 1), est=round(est)))
    out_c.sort(key=lambda c: -c["cut"])
    # 危ない攻撃: 軽減前の一撃が大きい順(攻撃ごとにまとめる)
    big = {}
    for r, raw, rmax in used:
        k = (r.get("src") or "", r.get("skill") or "", r.get("kind") or "")
        b = big.get(k)
        if b is None or rmax > b["raw_max"]:
            big[k] = {"src": k[0], "skill": k[1], "kind": k[2], "ele": "/".join(eles_of(r.get("ele"))), "mob": r.get("mob") or {},
                      "raw_max": rmax, "n": (b or {}).get("n", 0)}
        big[k]["n"] += r.get("n") or 0
    top = sorted(big.values(), key=lambda b: -b["raw_max"])[:6]
    return {"total": round(total), "raw": round(raw_sum), "fixed": round(fixed), "unknown": round(unknown), "nogear": round(nogear),
            "share": sorted(([e, k, round(v * 100 / raw_sum)] for (e, k), v in share.items()), key=lambda x: -x[2]) if raw_sum else [],
            "cands": out_c, "top": [dict(b, raw_max=round(b["raw_max"])) for b in top]}


def hit_under(top_row, prof, table):
    """危ない攻撃の一撃を、装備 prof で受けたときの目安。"""
    m = mult(top_row["kind"], top_row["ele"], top_row.get("mob"), prof, table)
    return None if m is None else round(top_row["raw_max"] * m)


def judge(now_cut, best_cut):
    """いまの装備の判定: ("◎"|"○"|"△", 説明)。"""
    d = best_cut - now_cut
    if d <= NEAR_DIFF:
        return "◎", "いちばん良い装備とほぼ同じ"
    if d <= OK_DIFF:
        return "○", "もう少し減らせる装備がある"
    return "△", "もっと減らせる装備がある"


def gaps(share, now, best, table, top=3):
    """いまといちばん良い装備で違うところ(受けた攻撃の多い属性から): [{"ele", "pct", "now": {"armor", "res"}, "best": {...}}]"""
    out = []
    seen = []
    for e, _, _ in share:
        for x in e.split("/"):
            if x not in seen:
                seen.append(x)
    tot = {}
    for e, _, p in share:
        for x in e.split("/"):
            tot[x] = tot.get(x, 0) + p
    for e in seen[:top]:
        def side(p):
            p = p or {}
            arm = p.get("armor") or "無"
            res = (p.get("res") or {}).get(e, 0)
            tbl = ((table or {}).get(arm) or {}).get(e, 100)
            return {"armor": arm, "res": res, "tbl": tbl, "rate": round(tbl * _pct(min(res, RES_CAP)))}     # rate = その属性の攻撃を受ける割合(%)
        a, b = side(now), side(best)
        if a != b:
            out.append({"ele": e, "pct": tot.get(e, 0), "now": a, "best": b})
    return out


def survive(hits, gear_prof, cand_prof, mobs, kinds, table, start_hp):
    """死亡の直前の被ダメ hits([[秒, 相手, 技, ダメージ, ヒット]])を、別の装備で受けたら合計いくつだったか。
    返す: (実際の合計, その装備の目安の合計, 割り戻せなかった分)。回復は数えないので、厳しめの目安。"""
    real = est = skip = 0
    for h in hits or []:
        who, skill, dmg = h[1], h[2], h[3] or 0
        real += dmg
        if who == "自分":
            est += dmg                                   # 自傷は装備で変わらないとみなす
            continue
        kind, ele = (kinds or {}).get(skill) or ("", "")
        mob = (mobs or {}).get(who) or {}
        m0 = mult(kind, ele, mob, gear_prof, table) if gear_prof else None
        m1 = mult(kind, ele, mob, cand_prof, table)
        if m0 is None or m1 is None or m0 < MIN_MULT:
            est += dmg
            skip += dmg
            continue
        est += dmg / m0 * m1
    return real, round(est), skip
