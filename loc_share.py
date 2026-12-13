# -*- coding: utf-8 -*-
"""
道のり記録(loc_core.py が残す YYYY-MM-DD.jsonl)から、キャラ名などを抜いた「共有用の写し」を作る。
古城の答え合わせのデータを、ほかの人・別のセッションに渡すときに使う。元の記録は書きかえない(読むだけ)。

  python loc_share.py <道のり記録フォルダ> [出力フォルダ] [--images]
  出力フォルダを省略すると <道のり記録フォルダ>の隣の「道のり記録_共有用」。

抜くもの・変えるもの:
  ・キャラ名(c)→「p1」「p2」…(同じキャラは同じ番号。誰かは分からなくなる)。ほかの項目の中にキャラ名が出てきたら、それも置きかえる
  ・被ダメの gear(装備の組み合わせの ID)・書式にない項目はぜんぶ捨てる(許す項目を ev ごとに決めた書き方 = ALLOW。足し忘れた項目は共有されない側に倒れる)
  ・画面の見本(--images)は 170×60 の座標の切り抜きだけ。labels.txt は「ファイル名 x y」の行と # の説明行に整える
残るもの: 時刻・マップ・座標・MD の名前・モンスターや NPC の名前・被ダメの種類・アイテム番号・画面の読み取りの成績・窓の大きさ
"""
import glob
import json
import os
import re
import shutil
import sys

COMMON = ("v", "t", "ev", "map", "md", "run")
ALLOW = {
    "enter": (),
    "map": ("from", "fw", "x", "y", "op"),
    "walk": ("x0", "y0", "x1", "y1"),
    "stop": ("x", "y", "op"),
    "hit": ("src", "skill", "skid", "lv", "dmg", "hits", "crit", "kind", "ele", "est", "dist", "coat", "x", "y"),
    "ail": ("ail", "src", "skill", "x", "y"),
    "mob": ("cls", "name", "x", "y"),
    "npc": ("cls", "name", "mn", "x", "y", "op"),
    "item": ("act", "id", "n", "idx", "why", "left", "ok", "x", "y"),
    "env": ("why", "cw", "ch", "btn", "bs", "dpi", "wdpi", "scale"),
    "scr": ("read", "q", "truth", "ok", "bs"),
    "sjump": ("frm", "to", "dt", "fails"),
}


def _short(name):
    """「名前@サーバー」→ 名前(置きかえの探し物にする)"""
    return str(name or "").split("@", 1)[0].strip()


def read_rows(folder):
    """フォルダの .jsonl を日付の順に読む。戻り値: [(ファイル名, [行の dict])]"""
    out = []
    for f in sorted(glob.glob(os.path.join(folder, "*.jsonl"))):
        rows = []
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    rows.append(r)
        out.append((os.path.basename(f), rows))
    return out


def anonymize(files):
    """files = read_rows の戻り値。戻り値: ([(ファイル名, [共有用の行])], {"rows", "dropped_rows", "chars", "dropped_fields"})"""
    names = {}
    for _, rows in files:
        for r in rows:
            n = _short(r.get("c"))
            if n and n not in names:
                names[n] = "p{}".format(len(names) + 1)
    pats = [(re.compile(re.escape(n)), a) for n, a in sorted(names.items(), key=lambda kv: -len(kv[0])) if len(n) >= 2]

    def scrub(v):
        if isinstance(v, str):
            for p, a in pats:
                v = p.sub(a, v)
            return v
        if isinstance(v, list):
            return [scrub(x) for x in v]
        return v
    out, st = [], {"rows": 0, "dropped_rows": 0, "chars": len(names), "dropped_fields": 0}
    for fn, rows in files:
        keep = []
        for r in rows:
            ev = r.get("ev")
            allow = ALLOW.get(ev)
            if allow is None:
                st["dropped_rows"] += 1
                continue
            o = {}
            for k in COMMON + allow:
                if k in r:
                    o[k] = scrub(r[k])
            st["dropped_fields"] += len([k for k in r if k not in o and k not in ("c",)])
            n = _short(r.get("c"))
            if n:
                o["c"] = names[n]
            keep.append(o)
            st["rows"] += 1
        out.append((fn, keep))
    return out, st


def clean_labels(text):
    """labels.txt の行末の「# …」を、前の行の「# …」に移す(古城側の build_digits.py は「ファイル名 x y」の3つだけを読む)。"""
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            out.append(line.rstrip())
            continue
        body, _, note = line.partition("#")
        parts = body.split()
        if len(parts) != 3:
            continue
        if note.strip():
            out.append("# " + note.strip())
        out.append(" ".join(parts))
    return "\n".join(out) + ("\n" if out else "")


def make_share(src, dst=None, images=False):
    """src の道のり記録から dst に共有用の写しを作る。戻り値: 数のまとめ(+ "dst")。dst の中の古い共有用ファイルは作り直す。"""
    src = os.path.abspath(src)
    dst = os.path.abspath(dst or os.path.join(os.path.dirname(src), os.path.basename(src) + "_共有用"))
    if dst == src or dst.startswith(src + os.sep):
        raise ValueError("出力先は元の記録の外にしてください")
    files, st = anonymize(read_rows(src))
    os.makedirs(dst, exist_ok=True)
    for old in glob.glob(os.path.join(dst, "*.jsonl")):
        os.remove(old)
    for fn, rows in files:
        if not rows:
            continue
        with open(os.path.join(dst, fn), "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    st["files"] = sum(1 for _, rows in files if rows)
    lab = os.path.join(src, "画面の見本", "labels.txt")
    st["samples"] = 0
    if images and os.path.exists(lab):
        sd = os.path.join(dst, "画面の見本")
        os.makedirs(sd, exist_ok=True)
        with open(lab, encoding="utf-8") as f:
            text = clean_labels(f.read())
        with open(os.path.join(sd, "labels.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        for line in text.splitlines():
            if line.startswith("#"):
                continue
            fn = line.split()[0]
            p = os.path.join(src, "画面の見本", fn)
            if os.path.isfile(p):
                shutil.copy2(p, os.path.join(sd, fn))
                st["samples"] += 1
    with open(os.path.join(dst, "共有用の説明.txt"), "w", encoding="utf-8") as f:
        f.write(__doc__.strip() + "\n")
    st["dst"] = dst
    return st


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    st = make_share(args[0], args[1] if len(args) > 1 else None, images="--images" in sys.argv)
    print("共有用の写し: 行 {} / ファイル {} / キャラ {}人を p1.. に / 捨てた行 {} / 捨てた項目 {} / 画面の見本 {}".format(
        st["rows"], st["files"], st["chars"], st["dropped_rows"], st["dropped_fields"], st["samples"]))
    print("→", st["dst"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
