# -*- coding: utf-8 -*-
"""screen_loc.json(画面の座標を読む見本)を作る。
元は深淵の古城リポジトリの現在地ツール(tools/locator)の btn.png と glyphs.npz。
使い方: python tools/make_screen_loc.py <abyss-castle の tools/locator フォルダ>
  ・btn = 目印にする「+ − ≫ ●」のボタン列(灰色 0〜255・幅 w・高さ h)
  ・glyphs = 数字 0〜9 の形の見本(9行×6列の 0/1 を "0101.." の54文字に。1文字に複数の見本がある)
  ・道のり記録/画面の見本/ に溜まった画像で見本を増やすときは、古城側の truth/・labels.txt に写して build_digits.py → これを実行し直す
    (labels.txt は「ファイル名 x y」の行 + # で始まる別の行の説明。2026-12-13 より前の行末の「# …」は、写す前に loc_share.clean_labels で直す: 古城の build_digits.py は f,x,y=l.split() で、行末の # があると壊れる)
"""
import json, os, sys
import numpy as np
from PIL import Image
src = sys.argv[1]
b = np.array(Image.open(os.path.join(src, "btn.png")).convert("L"))
z = np.load(os.path.join(src, "glyphs.npz"))
out = {"from": "abyss-castle tools/locator (btn.png, glyphs.npz)",
       "btn": {"w": int(b.shape[1]), "h": int(b.shape[0]), "px": b.flatten().tolist()},
       "glyphs": {c: ["".join("1" if v else "0" for v in g.flatten()) for g in z[c]] for c in sorted(z.files)}}
dst = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "screen_loc.json")
with open(dst, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
print(dst, {c: len(v) for c, v in out["glyphs"].items()})
