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
        body = [l for l in lab if not l.startswith("#")]
        check(len(body) == 1 and len(body[0].split()) == 3 and body[0].split()[1:3] == ["101", "21"] and os.path.exists(os.path.join(tmp, "見本", body[0].split()[0])),
              "画面の見本: {}".format(lab))
        check(all(len(l.split("#")[0].split()) in (0, 3) for l in lab) and not any("#" in l and not l.startswith("#") for l in lab),
              "labels.txt は古城側の build_digits.py(「ファイル名 x y」の3つだけ)で読める形(説明は # の別の行)")
        # 見本の上限は1日ごと(前の日の分は数えない): 古い日付の画像を上限まで置いても、きょうは残せる
        old_sl = screen_loc.ScreenLoc("", loc, os.path.join(tmp, "見本2"))
        os.makedirs(os.path.join(tmp, "見本2"))
        for i in range(screen_loc.SAMPLES_MAX):
            Image.new("RGB", (4, 4)).save(os.path.join(tmp, "見本2", "1_{}_ok_0101000000.png".format(i)))
        old_sl._save(Image.new("RGB", (170, 60)), ("1@le101", 5, 6, True, None, KEY), (7, 6), "ng")
        check(old_sl.st["saved"] == 1, "見本の上限は1日ごと(前の日の300枚があっても、きょうの分は残る)")
        today_n = len([f for f in os.listdir(os.path.join(tmp, "見本2")) if f.endswith(".png") and f[:-4].rsplit("_", 1)[-1][:4] == __import__("time").strftime("%m%d")])
        old_sl2 = screen_loc.ScreenLoc("", loc, os.path.join(tmp, "見本2"))
        for i in range(screen_loc.SAMPLES_MAX + 5):
            old_sl2._save(Image.new("RGB", (170, 60)), ("1@le101", 100 + i, 6, True, None, KEY), (7, 6), "ng")
        check(old_sl2.st["saved"] == screen_loc.SAMPLES_MAX - today_n, "きょうの分が上限(300)に達したら、それ以上は残さない({} 枚)".format(old_sl2.st["saved"]))

    # ---------- 古城用の記録(npc・item・env)。@ のマップでだけ・それ以外は今までどおり ----------
    import shutil
    import loc_share
    tmp2 = os.path.join(tmp, "古城")
    md2 = md_core.MDCore(now_func=clock, log=lambda *a: None)
    md2._c(KEY).update(aid=AID, name="Fox_Castle")
    dmg2 = dmg_core.DmgCore(md2, {}, info={})
    mode2 = ["all"]            # 「どこでも」でも、@ の無いマップでは古城用の行を書かない
    loc2 = loc_core.LocLog(os.path.join(tmp2, "道のり記録"), md2, mode=lambda: mode2[0], clock=clock)
    dmg2.on_event = loc2.on_dmg
    inv = {5: 501, 6: 1750}
    loc2.item_lookup = lambda k, i: inv.get(i, 0)

    def feed2(pkt):
        md2.feed(KEY, pkt)
        dmg2.feed(KEY, pkt)
        loc2.feed(KEY, pkt)

    def spawn(kind, aid, cls, name, x, y, op=0x09FF):
        b = bytearray(110)
        struct.pack_into("<HH", b, 0, op, 110)
        b[4] = kind
        struct.pack_into("<I", b, 5, aid)
        struct.pack_into("<H", b, 23, cls)
        b[63], b[64], b[65] = (x >> 2), ((x & 3) << 6) | (y >> 4), ((y & 15) << 4)
        at = dmg_core.SPAWN_NAME_AT[op]
        b[at:at + len(name.encode("cp932"))] = name.encode("cp932")
        return bytes(b)

    def item_add(idx, cnt, itid):
        b = bytearray(70)
        struct.pack_into("<HHHI", b, 0, 0x0B41, idx, cnt, itid)
        return bytes(b)[:2] + struct.pack("<HHI", idx, cnt, itid) + bytes(70 - 10)

    def item_sub(reason, idx, cnt):
        return struct.pack("<HHHH", 0x07FA, reason, idx, cnt)

    def item_use(idx, itid, aid, left, res=1):
        return struct.pack("<HHIIHB", 0x01C8, idx, itid, aid, left, res)

    feed2(mapmove("prontera", 150, 180))
    feed2(spawn(6, 9001, 45, "warp", 150, 181))           # フィールド: 古城用の行は書かない
    feed2(item_add(5, 3, 501))
    feed2(item_sub(0, 5, 1))
    feed2(mapmove("0oy1@ct_05", 60, 70))                  # 古城のマップ(写しの番号つき)
    feed2(spawn(6, 9002, 45, "gimmick_a", 61, 72))
    feed2(spawn(6, 9003, 45, "gimmick_a", 61, 72))        # 同じ種類・名前・場所 → 1回だけ
    feed2(spawn(6, 9004, 46, "warp_b", 80, 90, op=0x09FE))
    feed2(spawn(0, 9005, 0, "OtherPlayer", 62, 72))       # プレイヤーは記録しない
    feed2(spawn(5, 9006, 1002, "ポリン", 63, 72))         # モンスターは今までどおり mob
    feed2(item_add(5, 3, 501))
    feed2(item_sub(0, 5, 1))
    feed2(item_sub(0, 5, 1))                              # 0.8 秒以内の同じ (番号, 理由) = 二重取り → 捨てる
    NOW[0] += 1
    feed2(item_sub(4, 6, 1))                              # 倉庫へ(理由4)
    feed2(item_use(5, 501, AID, 2))
    feed2(item_use(5, 501, 999, 2))                       # 自分ではない → 記録しない
    loc2.set_env({"cw": 1280, "ch": 720, "btn": [1100, 40], "bs": 0.93, "dpi": 144, "wdpi": 96, "scale": 150, "why": "find"})
    loc2.set_env({"cw": 1280, "ch": 720, "btn": [1100, 40], "bs": 0.88, "dpi": 144, "wdpi": 96, "scale": 150, "why": "resize"})   # スコアだけの違いは書かない
    loc2.set_env({"cw": 1920, "ch": 1080, "btn": [1700, 40], "bs": 0.95, "dpi": 144, "wdpi": 96, "scale": 150, "why": "resize"})    # 窓の大きさが変わった → 書く
    feed2(mapmove("prontera", 150, 180))
    loc2.set_env({"cw": 800, "ch": 600, "btn": None, "bs": 0.5, "why": "lost"})        # MD の外では env も書かない
    f2 = os.path.join(tmp2, "道のり記録")
    rows2 = [json.loads(l) for fn in sorted(os.listdir(f2)) for l in open(os.path.join(f2, fn), encoding="utf-8")]
    npcs = [r for r in rows2 if r["ev"] == "npc"]
    check([(r["name"], r["cls"], r["x"], r["y"]) for r in npcs] == [("gimmick_a", 45, 61, 72), ("warp_b", 46, 80, 90)],
          "ワープ・ギミックNPC: 名前・座標つきで1マップ1回(同じ物・プレイヤー・フィールドは書かない): {}".format([(r["name"], r["x"], r["y"]) for r in npcs]))
    check(all(r["map"] == "0oy1@ct_05" and "mn" in r for r in npcs), "NPC の行にマップ名がつく")
    check([r["ev"] for r in rows2 if r["ev"] == "mob"] == ["mob"], "モンスターは今までどおり(種類5)")
    its = [r for r in rows2 if r["ev"] == "item"]
    check([(r["act"], r.get("id"), r.get("n")) for r in its] == [("get", 501, 3), ("lose", 501, 1), ("lose", 1750, 1), ("use", 501, 1)],
          "アイテム: 拾う・消える(品は持ち物の一覧から)・使う / 二重取り・他人・フィールドは書かない: {}".format([(r["act"], r.get("id"), r.get("n")) for r in its]))
    check(its[0]["x"] == 60 and its[0]["y"] == 70 and its[2]["why"] == 4 and its[3]["ok"] == 1, "アイテムの座標・理由・結果")
    envs = [r for r in rows2 if r["ev"] == "env"]
    check(len(envs) == 2 and envs[0]["cw"] == 1280 and envs[0]["scale"] == 150 and envs[0]["bs"] == 0.93 and envs[1]["cw"] == 1920,
          "env: 窓の大きさ・拡大率・スコア。スコアだけの違いは書かない・MD の外は書かない: {}".format([(r["cw"], r["bs"], r["why"]) for r in envs]))
    check(not [r for r in rows2 if r["map"] == "prontera" and r["ev"] in ("npc", "item", "env")], "@ の無いマップでは古城用の行を書かない")
    mode2[0] = "off"
    feed2(mapmove("0oy1@ct_06", 1, 1))
    feed2(item_add(5, 1, 501))
    feed2(spawn(6, 9010, 47, "warp_c", 5, 5))
    n_off = len([1 for fn in sorted(os.listdir(f2)) if fn.endswith(".jsonl") for _ in open(os.path.join(f2, fn), encoding="utf-8")])
    check(n_off == len(rows2), "記録を止めている(off)間は古城用の行も書かない")
    mode2[0] = "all"

    # 共有用の写し
    loc2.note("scr", "0oy1@ct_05", KEY, read=[60, 70], q=0, truth=[60, 70], ok=1, bs=0.9)
    rows_all = [json.loads(l) for fn in sorted(os.listdir(f2)) for l in open(os.path.join(f2, fn), encoding="utf-8") if fn.endswith(".jsonl")]
    check(any(r.get("c") for r in rows_all), "元の記録にはキャラ名がある")
    sh = loc_share.make_share(f2, os.path.join(tmp2, "共有"))
    shrows = [json.loads(l) for fn in sorted(os.listdir(sh["dst"])) if fn.endswith(".jsonl") for l in open(os.path.join(sh["dst"], fn), encoding="utf-8")]
    blob = json.dumps(shrows, ensure_ascii=False)
    check("Fox_Castle" not in blob and "OtherPlayer" not in blob and '"gear"' not in blob, "共有用: キャラ名・装備の組み合わせが入っていない")
    check({r.get("c") for r in shrows if r.get("c")} == {"p1"} and len(shrows) == len(rows_all), "共有用: キャラは p1 に置きかえ・行の数は同じ({} 行)".format(len(shrows)))
    check(any(r["ev"] == "npc" and r["name"] == "gimmick_a" for r in shrows) and any(r["ev"] == "item" and r["id"] == 501 for r in shrows), "共有用: NPC・アイテムは残る")
    lab_in = "a.png 1 2   # ng 読み=(3, 2) マップ=1@x\nb.png 4 5\n# メモ\n"
    check(loc_share.clean_labels(lab_in).splitlines() == ["# ng 読み=(3, 2) マップ=1@x", "a.png 1 2", "b.png 4 5", "# メモ"], "labels.txt の行末の # を別の行に移す")
    try:
        loc_share.make_share(f2, os.path.join(f2, "中"))
        check(False, "出力先が元の記録の中なら断る")
    except ValueError:
        check(True, "出力先が元の記録の中なら断る")

    # まとめ: 写しの番号をそろえる・NPC とアイテム・見失ったジャンプ(別のマップへ/同じマップの中で)
    import importlib.util
    spec = importlib.util.spec_from_file_location("loclog_report", os.path.join(ROOT, "tools", "loclog_report.py"))
    rep_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rep_mod)
    check(rep_mod.canon_map("0oy1@ct_05") == "1@ct_05" and rep_mod.canon_map("1@ct_05") == "1@ct_05" and rep_mod.canon_map("prontera") == "prontera", "マップ名の頭の写しの番号をそろえる")
    rows_j = [
        {"t": 100, "ev": "walk", "c": "a", "x0": 10, "y0": 10, "x1": 12, "y1": 10, "map": "xa11@ct_05"},
        {"t": 101, "ev": "stop", "c": "a", "x": 12, "y": 10, "map": "xa11@ct_05"},
        {"t": 110, "ev": "stop", "c": "a", "x": 200, "y": 10, "map": "xa11@ct_05"},                              # 同じマップの中で飛ばされた(9秒で188マス。歩きで届くのは 10マス/秒+3)
        {"t": 120, "ev": "map", "c": "a", "map": "xb21@ct_05", "x": 5, "y": 5, "from": {"map": "xa11@ct_05", "x": 200, "y": 10}},   # 写しの番号が違うだけ = 同じマップ
        {"t": 130, "ev": "map", "c": "a", "map": "xb21@ct_06", "x": 5, "y": 5, "from": {"map": "xb21@ct_05", "x": 5, "y": 5}},     # 別のマップへ
    ]
    kinds = [k for _, k in rep_mod.find_jumps(rows_j)]
    check(kinds == ["same", "same", "other"], "飛んだ時刻を「同じマップの中で」と「別のマップへ」に分ける: {}".format(kinds))
    shutil.rmtree(tmp2, ignore_errors=True)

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
            f, x, y = l.split("#")[0].split()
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
