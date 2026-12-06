"""公式の詳細が取れなかった(d=0)名前を、毎回取り直さない試験。 python tools/test_official_retry.py (何も書かない)"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ro_official  # noqa: E402

T = [1000000.0]
calls = []


def fetch(url):
    calls.append(url)
    return None


o = ro_official.Official(os.path.join(os.environ.get("TEMP", "."), "_ro_test.json"), log=lambda *a: None, fetch=fetch, sleep=lambda s: None, clock=lambda: T[0])
o.mobs["G_X"] = {"jname": "テスト", "d": 0, "t": int(T[0])}
o.mobs["G_Y"] = {"jname": "テスト2", "t": int(T[0])}
fails = []


def check(l, g, w):
    ok = g == w
    print(("OK  " if ok else "NG  ") + l + ("" if ok else " got={!r} want={!r}".format(g, w)))
    if not ok:
        fails.append(l)


check("取れなかった直後は要らない", o._need_detail("G_X"), False)
check("未取得は要る", o._need_detail("G_Y"), True)
check("pending: 取れなかったものは数えない", o.pending({"names": ["テスト"]}), 0)
T[0] += ro_official.MISS_KEEP + 5
check("14日後は取り直す", o._need_detail("G_X"), True)
check("pending: 14日後は数える", o.pending({"names": ["テスト"]}), 1)
o.mobs["G_Z"] = {"d": 1, "t": 1}
check("取れたものは要らない", o._need_detail("G_Z"), False)
print("\n失敗 {} 件".format(len(fails)) if fails else "\nすべて OK")
sys.exit(1 if fails else 0)
