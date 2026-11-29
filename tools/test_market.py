"""相場(market_core)の「少しずつ取りにいく」と30日の代表値の試験。 python tools/test_market.py
公式には一切つながない(_fetch を差しかえる)。一時フォルダだけ使う。"""
import os
import sys
import tempfile
import time
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import market_core  # noqa: E402

NOW = [1795906622.0]          # 2026-11-29 日本時間の昼ごろ
clock = lambda: NOW[0]
slept = []


def day(n):
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(NOW[0] + 9 * 3600 - n * 86400))


def check(cond, msg):
    print(("OK  " if cond else "NG  ") + msg)
    if not cond:
        check.bad += 1


check.bad = 0

# 1) 30日の代表値: 31日より前は外す・個数で割った単価・値付けミスの高値に引っぱられない
log = [{"log_date": day(1), "price": 1000, "item_count": 10}, {"log_date": day(2), "price": 120, "item_count": 1},
       {"log_date": day(3), "price": 110, "item_count": 1}, {"log_date": day(5), "price": 90, "item_count": 1},
       {"log_date": day(6), "price": 800000, "item_count": 1}, {"log_date": day(40), "price": 5, "item_count": 1}]
st = market_core.Market.stats(log, NOW[0])
check(st["n"] == 5, "30日の件数 = 5(40日前は外す) 実際 {}".format(st["n"]))
check(st["med"] == 110, "中央値 = 110(800,000 の値付けミスに引っぱられない) 実際 {}".format(st["med"]))
check(st["q1"] == 100 and st["min"] == 90 and st["max"] == 800000, "安め(1/4)=100・最安 90・最高 800,000 実際 {}".format(st))
check(market_core.Market.stats([], NOW[0])["n"] == 0, "取引なし → n=0")

# 2) 少しずつ取りにいく: 1品=通信1回(取引の一覧だけ)・新しい記録のある品は飛ばす・混んでいたら休む
d = tempfile.mkdtemp()
calls = []
m = market_core.Market(os.path.join(d, "相場.json"), clock=clock, sleep=lambda s: (slept.append(s), NOW.__setitem__(0, NOW[0] + s)))
m.data["300"] = {"t": NOW[0] - 3600, "s30": {"n": 4, "med": 50}, "trades": [], "summary": None}       # 1時間前に取った → 飛ばす
m.data["400"] = {"t": NOW[0] - 10 * 86400, "s30": {"n": 0}, "trades": [], "summary": None}            # 10日前・取引なし → 30日は取り直さない
m.data["500"] = {"t": NOW[0] - 10 * 86400, "s30": {"n": 3, "med": 9}, "trades": [], "summary": None}  # 10日前・取引あり → 取り直す


def fake(path, text=False):
    calls.append(path)
    if "item_id=666" in path and calls.count(path) == 1:
        raise urllib.error.HTTPError(path, 429, "Too Many Requests", None, None)
    return log if "item_id=100" in path else []


m._fetch = fake
st = m.crawl([100, 300, 400, 500, 100, 666], on=True)
check(st["left"] == 3, "取りにいくのは 100・500・666 の3品(重なり・新しい品は飛ばす) 実際 {}".format(st["left"]))
m._crawler.join(5)
check(all("summary" not in c and "/item/" not in c for c in calls), "公式への通信は取引の一覧だけ(概要・品のページは取らない) {}".format(calls))
check(len([c for c in calls if "item_id=100" in c]) == 1 and len([c for c in calls if "item_id=500" in c]) == 1, "1品 = 通信1回")
check(any(s >= market_core.CRAWL_GAP for s in slept), "品と品の間は {}秒あける".format(market_core.CRAWL_GAP))
check(len([c for c in calls if "item_id=666" in c]) == 2, "429 のあと30分休んで、取れなかった品はもう一度")
check(m.data["100"]["s30"]["med"] == 110 and m.data["100"].get("ct"), "取れた品に30日の代表値と取りにいった時刻")
check(m.data["666"]["s30"]["n"] == 0, "取引の無い品は n=0 で覚える(30日は取り直さない)")
check(not m.crawl_need("666") and not m.crawl_need("100"), "取ったばかりの品は、もう取りにいかない")
check(m.crawl_today() == 3, "今日取りにいった数 = 3 実際 {}".format(m.crawl_today()))
s30 = m.s30()
check(s30["100"][1:] == [5, 110, 100, 90, 800000], "画面用の s30 実際 {}".format(s30.get("100")))
check(os.path.exists(os.path.join(d, "相場.json")), "相場.json に保存")

# 3) 止める
m2 = market_core.Market(os.path.join(d, "b.json"), clock=clock, sleep=lambda s: None)
m2._fetch = lambda p, text=False: []
st = m2.crawl([1, 2, 3], on=False)
check(not st["on"] and m2._crawler is None, "オフのときは取りにいかない")
print("失敗 {} 件".format(check.bad))
sys.exit(1 if check.bad else 0)
