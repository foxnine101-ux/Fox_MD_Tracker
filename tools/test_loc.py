"""道のり記録(loc_core)と画面の座標の読み取り(screen_loc)の試験。 python tools/test_loc.py [古城の tools/locator フォルダ]
何も書き出さない(一時フォルダだけ使う)。本物の md_core・dmg_core に通信を流して、道のり記録の行を確かめる。
古城のフォルダを渡すと、truth/ の画像(目で読んだ正しい座標つき)を全部読んで、読み違いが 0 かも確かめる。
"""
import json
import os
import struct
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import md_core      # noqa: E402
import dmg_core     # noqa: E402
import loc_core     # noqa: E402
import screen_loc   # noqa: E402

NOW = [1796000000.0]
clock = lambda: NOW[0]   # noqa: E731
KEY = ("192.168.0.2", 50000, "18.182.57.1", 5121)
AID = 2000001
FAIL = []


def check(ok, msg):
    print(("OK  " if ok else "NG  ") + msg)
    if not ok:
        FAIL.append(msg)


def mapmove(m, x, y):
    return struct.pack("<H", 0x0091) + m.encode("cp932").ljust(16, b"\0") + struct.pack("<HH", x, y)


def movedata(x0, y0, x1, y1):
    return bytes([x0 >> 2, ((x0 & 3) << 6) | (y0 >> 4), ((y0 & 15) << 4) | (x1 >> 6), ((x1 & 63) << 2) | (y1 >> 8), y1 & 255, 0x88])


def walk(x0, y0, x1, y1):
    return struct.pack("<HI", 0x0087, 1234) + movedata(x0, y0, x1, y1)


def stop(aid, x, y):
    return struct.pack("<HIHH", 0x0088, aid, x, y)


def hit(src, dmg, skid=0):
    if skid:   # 01DE スキル
        b = struct.pack("<HHIIIIIihhB", 0x01DE, skid, src, AID, 0, 0, 0, dmg, 1, 1, 6)
        return b + b"\0" * (33 - len(b))
    b = struct.pack("<HIIIII", 0x08C8, src, AID, 0, 0, 0) + struct.pack("<i", dmg) + b"\0" + struct.pack("<hB", 1, 0) + struct.pack("<i", 0)
    return b


def main():
    tmp = tempfile.mkdtemp()
    md = md_core.MDCore(now_func=clock, log=lambda *a: None)
    c = md._c(KEY)
    c.update(aid=AID, name="Fox_Test")
    dmg = dmg_core.DmgCore(md, {}, info={})
    mode = ["md"]
    loc = loc_core.LocLog(os.path.join(tmp, "道のり記録"), md, mode=lambda: mode[0], clock=clock)
    dmg.on_event = loc.on_dmg

    def feed(pkt):
        md.feed(KEY, pkt)
        dmg.feed(KEY, pkt)
        loc.feed(KEY, pkt)

    feed(mapmove("prontera", 150, 180))          # フィールド: 記録しない(md のとき)
    feed(walk(150, 180, 155, 180))
    NOW[0] += 0.4
    feed(mapmove("1@le100", 40, 50))             # MD に入った
    feed(walk(40, 50, 40, 60))
    NOW[0] += 0.75                               # 5マス目のあたり(150ms/セル)
    feed(mapmove("1@le101", 100, 20))            # 歩いている途中でワープ
    feed(stop(AID, 101, 21))
    feed(stop(99, 5, 5))                         # 自分ではない → 記録しない
    feed(hit(5001, 1234))
    feed(hit(5002, 3000, skid=19))               # ファイアーボルト(番号 19)
    NOW[0] += 1
    feed(mapmove("prontera", 150, 180))          # MD から出た(出たことは記録する)

    day = [f for f in os.listdir(os.path.join(tmp, "道のり記録"))]
    rows = [json.loads(l) for l in open(os.path.join(tmp, "道のり記録", day[0]), encoding="utf-8")]
    evs = [r["ev"] for r in rows]
    check(evs == ["enter", "map", "walk", "map", "stop", "hit", "hit", "map"], "行の並び: {}".format(evs))
    m2 = rows[3]
    check(m2["map"] == "1@le101" and (m2["x"], m2["y"]) == (100, 20), "ワープの着いた所: {} {} {}".format(m2["map"], m2["x"], m2["y"]))
    check(m2["from"]["map"] == "1@le100" and m2["from"]["x"] == 40 and 54 <= m2["from"]["y"] <= 56,
          "ワープした所(歩きの途中の見積もり): {}".format(m2["from"]))
    check(m2.get("fw", [None])[:4] == [40, 50, 40, 60], "直前の歩き: {}".format(m2.get("fw")))
    check(rows[0]["run"] == rows[3]["run"] == rows[5]["run"], "同じ1回分の番号")
    h = rows[6]
    check(h["dmg"] == 3000 and (h["x"], h["y"]) == (101, 21) and h["map"] == "1@le101", "被ダメの座標とマップ: {}".format(h))
    check(rows[7]["map"] == "prontera" and "run" not in rows[7] and rows[7]["from"]["map"] == "1@le101", "MD から出た行")
    v = loc.view()
    check(v["today"].get("hit") == 2 and v["live"] and v["live"][0]["map"] == "prontera", "画面用のまとめ: {}".format(v["today"]))
    mode[0] = "off"
    feed(mapmove("1@le100", 40, 50))
    check(len(open(os.path.join(tmp, "道のり記録", day[0]), encoding="utf-8").read().splitlines()) == len(rows), "off のときは書かない")

    # 画面の読み取りの記録と、まとめの道具
    loc.note("scr", "1@le101", KEY, read=[101, 21], q=0, truth=[101, 21], ok=1)
    loc.note("scr", "1@le101", KEY, read=[107, 21], q=3, truth=[101, 21], ok=0)
    NOW[0] += 0.5
    loc.note("sjump", "1@le100", KEY, frm=[101, 21], to=[40, 50], dt=0.9, fails=3)
    import subprocess
    out = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "loclog_report.py"), os.path.join(tmp, "道のり記録")],
                         capture_output=True, text=True, encoding="utf-8")
    rep = json.load(open(os.path.join(tmp, "道のり記録", "まとめ.json"), encoding="utf-8"))
    le100 = rep["maps"].get("1@le100") or {}
    check(le100.get("warps_out") and le100["warps_out"][0]["to_map"] == "1@le101" and le100["warps_out"][0]["to"] == [100, 20],
          "まとめ: 1@le100 から 1@le101 へのワープ {}".format(le100.get("warps_out")))
    check((le100.get("walked") or {}).get("n", 0) >= 11, "まとめ: 1@le100 の歩いたマス {}".format((le100.get("walked") or {}).get("n")))
    check(sum(r[2] for r in rep["maps"]["1@le101"]["dmg"]) == 4234 and abs(sum(r[4] for r in rep["maps"]["1@le101"]["dmg"]) - 100) < 0.2, "まとめ: 1@le101 の被ダメ {}".format(rep["maps"]["1@le101"].get("dmg")))
    check(rep["screen"]["ok"] == 1 and rep["screen"]["ng"] == 1 and rep["screen"]["map_moves_found"] >= 1 and rep["screen"]["map_moves_missed"] == 0,
          "まとめ: 画面の読みの成績 {}".format(rep["screen"]))
    print("   ", out.stdout.strip().replace("\n", "\n    "))

    # 画面の見本を残す(本当の座標つき・古城の truth/ と labels.txt の形)
    if screen_loc.np is not None:
        from PIL import Image
        sl = screen_loc.ScreenLoc("", loc, os.path.join(tmp, "見本"))
        sl._save(Image.new("RGB", (170, 60)), ("1@le101", 101, 21, True, None, KEY), (107, 21), "ng")
        sl._save(Image.new("RGB", (170, 60)), ("1@le101", 101, 21, True, None, KEY), (107, 21), "ng")   # 同じものは1回だけ
        lab = open(os.path.join(tmp, "見本", "labels.txt"), encoding="utf-8").read().splitlines()
        check(len(lab) == 1 and lab[0].split()[1:3] == ["101", "21"] and os.path.exists(os.path.join(tmp, "見本", lab[0].split()[0])),
              "画面の見本: {}".format(lab))

    # 本当の座標との比べ方
    check(screen_loc.judge((10, 20), [("m", 10, 20, True, None, KEY)])[0] == "ok", "止まっていて同じ → ok")
    check(screen_loc.judge((10, 21), [("m", 10, 20, True, None, KEY)])[0] == "ng", "止まっていて違う → ng")
    check(screen_loc.judge((12, 20), [("m", 15, 20, False, [10, 20, 20, 20], KEY)])[0] == "ok", "歩いている道の上 → ok")
    check(screen_loc.judge((12, 25), [("m", 15, 20, False, [10, 20, 20, 20], KEY)])[0] == "moving", "歩いている途中で道の外 → moving")

    # 画面の読み取り(古城の見本の画像があれば)
    if len(sys.argv) > 1 and screen_loc.np is not None:
        import numpy as np
        from PIL import Image
        src = sys.argv[1]
        model = screen_loc.Model(os.path.join(ROOT, "screen_loc.json"))
        good = bad = 0
        for l in open(os.path.join(src, "labels.txt"), encoding="utf8"):
            if l.startswith("#") or not l.strip():
                continue
            f, x, y = l.split()
            img = np.array(Image.open(os.path.join(src, "truth", f)).convert("RGB"))
            r = screen_loc.read(model, img)
            if r and (r[0], r[1]) == (int(x), int(y)):
                good += 1
            else:
                bad += 1
                print("    読み違い", f, (x, y), r)
        check(bad == 0, "見本の画像 {} 枚を読む(合った {}・違った {})".format(good + bad, good, bad))
        # 窓全体の中からボタン列を探す: 見本の画像を、ランダムな背景の大きな画面の右上に貼る
        rng = np.random.default_rng(1)
        for i, f in enumerate(sorted(os.listdir(os.path.join(src, "truth")))[:8]):
            img = np.array(Image.open(os.path.join(src, "truth", f)).convert("RGB"))
            big = rng.integers(0, 200, (720, 1280, 3)).astype(np.uint8)
            ox, oy = 1000 + i * 7, 30 + i * 3
            big[oy:oy + img.shape[0], ox:ox + img.shape[1]] = img
            sc, pos = screen_loc.find_btn(model, big)
            check(sc >= screen_loc.BTN_OK and pos == (ox + 100, oy + 20), "大きな画面からボタン列を探す {} 一致度 {:.3f} 位置 {}".format(f, sc, pos))
        try:
            import cv2
            g = screen_loc.gray(big).astype(np.float32)
            r = cv2.matchTemplate(g, model.btn.astype(np.float32), cv2.TM_CCOEFF_NORMED)
            _, mx, _, ml = cv2.minMaxLoc(r)
            sc, pos = screen_loc.match_template(g, model.btn)
            check(abs(sc - mx) < 1e-3 and pos == ml, "OpenCV と同じ答え ({:.4f}/{} と {:.4f}/{})".format(sc, pos, mx, ml))
        except ImportError:
            print("    (opencv が無いので、OpenCV との比べはしない)")
    print("失敗 {} 件".format(len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
