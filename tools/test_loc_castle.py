"""古城の答え合わせの変換(tools/loclog_castle.py)の試験。 python tools/test_loc_castle.py [abyss-castle フォルダ]
何も書き出さない(一時フォルダだけ使う)。古城のフォルダを渡さないときは、C:\\GoogleDrive\\Claude\\abyss-castle の git(origin/main)から ct.txt などを一時フォルダに取り出す。
どちらも無ければ、この試験は飛ばす(失敗にはしない)。
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import loclog_castle  # noqa: E402

FILES = ["tools/research/ct.txt", "tools/room-places.json", "tools/locator/rooms.py", "tools/locator/rooms-data.json"]
FAIL = []


def check(ok, msg):
    print(("OK  " if ok else "NG  ") + msg)
    if not ok:
        FAIL.append(msg)


def castle_dir():
    if len(sys.argv) > 1:
        return sys.argv[1]
    repo = r"C:\GoogleDrive\Claude\abyss-castle"
    if not os.path.isdir(os.path.join(repo, ".git")):
        return None
    tmp = tempfile.mkdtemp(prefix="castle_")
    for f in FILES:
        r = subprocess.run(["git", "-C", repo, "show", "origin/main:" + f], capture_output=True)
        if r.returncode != 0:
            return None
        p = os.path.join(tmp, *f.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(r.stdout)
    return tmp


def main():
    cd = castle_dir()
    if not cd:
        print("(古城のフォルダが無いので、この試験は飛ばします)")
        return 0
    cs = loclog_castle.Castle(cd)
    check(cs.ct.get("1@ct_60") == "yuno_in02" and cs.ct.get("1@ct_55") == "sch_gld", "ct.txt: 1@ct_60 → yuno_in02, 1@ct_55 → sch_gld")
    check("2" in cs.by_map.get("yuno_in02", []) and cs.name("2").startswith("城門"), "room-places.json: yuno_in02 に部屋2(城門)")
    R = cs.rooms
    if R is None:
        print("(numpy が無いので rooms.py との比べは飛ばします)")
        return 0

    def cell(rid):
        """部屋 rid の歩ける所の1マス(ゲームの座標)。rooms.py の inside と同じ向き(gy = H-1-ly-y)で作る"""
        r = R.R[rid]
        x, y = r["pos"][0]
        ys, xs = r["walk"].nonzero()
        i = len(xs) // 2
        return int(xs[i] + x), int(r["H"] - 1 - ys[i] - y)
    b, r2 = cell("1"), cell("2")
    check(R.inside("1", *b) and R.inside("2", *r2), "歩ける所の1マスを部屋の向きで作れた(橋 {} / 城門 {})".format(b, r2))
    check(cs.where("0ab1@ct_60", *r2)[1][:1] == ["2"] and cs.where("0ab1@ct_60", *r2)[0] == "yuno_in02", "0ab1@ct_60(写しの番号つき)+ 座標 → 元マップ yuno_in02・部屋2")
    check(cs.where("prontera", 1, 1) == (None, [], False), "古城のマップでなければ対象外")
    rows = [
        {"t": 1000.0, "ev": "enter", "c": "p1", "map": "0ab1@ct_55"},
        {"t": 1010.0, "ev": "map", "c": "p1", "map": "0ab1@ct_60", "x": r2[0], "y": r2[1], "from": {"map": "0ab1@ct_55", "x": b[0], "y": b[1]}},
        {"t": 1010.4, "ev": "sjump", "c": "p1", "map": "0ab1@ct_60", "frm": list(b), "to": list(r2), "dt": 3.0, "fails": 2},
        {"t": 1020.0, "ev": "map", "c": "p1", "map": "0ab1@ct_60", "x": r2[0], "y": r2[1], "from": {"map": "0ab1@ct_60", "x": 5, "y": 5}},     # 画面の飛びが無い到着
        {"t": 1030.0, "ev": "sjump", "c": "p1", "map": "0ab1@ct_60", "frm": [5, 5], "to": list(r2), "dt": 3.0, "fails": 2},
    ]
    out = loclog_castle.convert(rows, cs)
    s = out["summary"]
    check(s["arrivals"] == 2 and s["screen_jumps"] == 2, "到着 2 件・画面の飛び 2 件: {}".format(s))
    c0 = out["compare"][0]
    check(c0["truth"] and "2" in c0["truth"] and c0["rooms_py"] == ["2"] and c0["result"].startswith("合い"), "橋 → 城門: 本当 {} と rooms.py {} が合う: {}".format(c0["truth"], c0["rooms_py"], c0["result"]))
    check(out["compare"][1]["result"] == "通信に飛びなし(画面だけの飛び)" and s["arrivals_without_screen_jump"] == 1,
          "通信の到着から3秒以上離れた画面の飛びは「画面だけの飛び」・画面の飛びが無かった到着は数える: {}".format(out["compare"][1]["result"]))
    # 共有用の写しを通しても、同じ答え
    check(json.dumps(out, ensure_ascii=False).count("p1") >= 1, "共有用の名前(p1)のまま扱える")
    print("失敗 {} 件".format(len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
