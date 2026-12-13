"""記録済みの道のり記録(.jsonl)の見本で、まとめ・共有用の写し・古城の答え合わせが動くかの試験。 python tools/test_loc_sample.py
見本 tools/sample_data/loc_sample.jsonl は作り物(キャラ名 Sample_Char・本物の記録ではない)。古い版の行と、2026-12-13 の新しい行(npc・item・env)が混ざっている。
何も書き出さない(一時フォルダだけ使う)。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import loc_share  # noqa: E402

FAIL = []


def check(ok, msg):
    print(("OK  " if ok else "NG  ") + msg)
    if not ok:
        FAIL.append(msg)


tmp = tempfile.mkdtemp(prefix="locsample_")
src = os.path.join(tmp, "道のり記録")
os.makedirs(src)
shutil.copy(os.path.join(HERE, "sample_data", "loc_sample.jsonl"), os.path.join(src, "2026-12-13.jsonl"))
n_rows = sum(1 for _ in open(os.path.join(src, "2026-12-13.jsonl"), encoding="utf-8"))

# まとめ
r = subprocess.run([sys.executable, os.path.join(HERE, "loclog_report.py"), src], capture_output=True, text=True, encoding="utf-8")
check(r.returncode == 0, "loclog_report が動く: {}".format(r.stderr.strip()[-200:]))
rep = json.load(open(os.path.join(src, "まとめ.json"), encoding="utf-8"))
check(set(rep["maps"]) >= {"1@ct_55", "1@ct_60", "1@ct_50"}, "マップ名の頭の写しの番号(0ab)をそろえる: {}".format(sorted(rep["maps"])))
m60 = rep["maps"]["1@ct_60"]
check(m60["npcs"][0][1] == "warp_gate_01" and {(i["act"], i["id"]) for i in m60["items"]} == {("get", 6360), ("lose", 6360), ("use", 501)}, "NPC・アイテムのまとめ: {} {}".format(m60.get("npcs"), m60.get("items")))
check(rep["jumps"]["other"] == {"found": 2, "missed": 0} and rep["jumps"]["same"] == {"found": 0, "missed": 1}, "見失ったジャンプ: 別のマップへ・同じマップの中で: {}".format(rep["jumps"]))

# 共有用の写し
st = loc_share.make_share(src, os.path.join(tmp, "共有"), images=False)
sh = [json.loads(l) for l in open(os.path.join(st["dst"], "2026-12-13.jsonl"), encoding="utf-8")]
check(len(sh) == n_rows and "Sample_Char" not in json.dumps(sh, ensure_ascii=False) and not any("gear" in x for x in sh), "共有用の写し: 行は同じ数・キャラ名と装備の ID が無い")
check(any(x["ev"] == "env" and x["scale"] == 150 for x in sh) and any(x["ev"] == "npc" for x in sh), "共有用の写しにも環境・NPC は残る")

# 古城の答え合わせ(古城のフォルダがあれば)
r = subprocess.run([sys.executable, os.path.join(HERE, "test_loc_castle.py")], capture_output=True, text=True, encoding="utf-8")
check(r.returncode == 0, "古城の答え合わせの試験")
try:
    import loclog_castle
    cd = None
    sys.argv = [sys.argv[0]]
    import test_loc_castle
    cd = test_loc_castle.castle_dir()
    if cd:
        out = loclog_castle.convert(loclog_castle.load_rows(os.path.join(tmp, "共有")), loclog_castle.Castle(cd))
        check(out["summary"]["arrivals"] == 2 and out["summary"]["screen_jumps"] == 2, "見本の記録を古城の答え合わせに通す(共有用の写しのまま): {}".format(out["summary"]["result"]))
    else:
        print("(古城のフォルダが無いので、見本の答え合わせは飛ばします)")
except ImportError as e:
    print("(古城の答え合わせは飛ばします: {})".format(e))
shutil.rmtree(tmp, ignore_errors=True)
print("失敗 {} 件".format(len(FAIL)))
sys.exit(1 if FAIL else 0)
