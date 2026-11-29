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
    m._count()          # 本物の _fetch と同じく、つながる前に数える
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
check(m.crawl_today() == 4, "今日の公式への通信 = 4(失敗した1回も数える) 実際 {}".format(m.crawl_today()))
check(not m.crawl_state()["on"] and m._crawler is None, "取り終わったらオフに戻る")
m._run("100")      # 「相場」ボタンで取り直しても、数は減らない
check(m.crawl_today() == 7, "「相場」ボタンの通信(一覧・概要・品のページ)も数える 実際 {}".format(m.crawl_today()))
m2c = market_core.Market(os.path.join(d, "相場.json"), clock=clock, sleep=lambda s: None)
check(m2c.crawl_today() == 7, "通信の回数は再起動しても残る")
m.rest_until = NOW[0] + 600
n0 = len(calls)
m.ask(777)
check(len(calls) == n0 and "777" not in m.busy, "休んでいる間は「相場」ボタンでも取りにいかない")
m.rest_until = 0
s30 = m.s30()
check(s30["100"][1:] == [5, 110, 100, 90, 800000], "画面用の s30 実際 {}".format(s30.get("100")))
check(os.path.exists(os.path.join(d, "相場.json")), "相場.json に保存")

# 3) 止める
m2 = market_core.Market(os.path.join(d, "b.json"), clock=clock, sleep=lambda s: None)
m2._fetch = lambda p, text=False: []
st = m2.crawl([1, 2, 3], on=False)
check(not st["on"] and m2._crawler is None, "オフのときは取りにいかない")
# 3b) いつも失敗する品は3回であきらめて、ほかの品は進む・断られたら止まる
def run_with(code, ids, name):
    mm = market_core.Market(os.path.join(d, name), clock=clock, sleep=lambda s: NOW.__setitem__(0, NOW[0] + s))
    seen = []

    def f(p, text=False):
        seen.append(p)
        if "item_id=1&" in p:
            raise urllib.error.HTTPError(p, code, "x", None, None)
        return []
    mm._fetch = f
    mm.crawl(ids)
    t = mm._crawler
    if t:
        t.join(5)
    return mm, seen


mm, seen = run_with(500, [1, 2, 3], "e.json")
check(len([c for c in seen if "item_id=1&" in c]) == 3 and "2" in mm.data and "3" in mm.data, "500 の品は後ろに回して3回まで {}".format(seen))
mm, seen = run_with(403, [1, 2, 3], "f.json")
check(len(seen) == 1 and not mm.crawl_state()["on"] and mm.crawl_state()["err"], "403 は止める {}".format(seen))
light = market_core.Market(os.path.join(d, "g.json"), clock=clock, sleep=lambda s: None)
light.data["9"] = {"t": NOW[0] - 100, "ct": NOW[0] - 100, "name": "x", "summary": None, "trades": []}
asked = []
light._run = lambda k: asked.append(k)
light.ask(9)
time.sleep(0.2)
check(asked == ["9"], "少しずつ取った記録は「相場」ボタンで取り直す")

# 4) 拡張の DB と同じ形の日ごとの値(2026-11-29 に公式ページの「時間の宝石」で、単価 = price ÷ item_count が表の値と一致するのを確認)
real = [{"log_date": "2026-11-29 13:58:59.000", "price": 11400000, "item_count": "20", "world": "Noatun"},
        {"log_date": "2026-11-29 13:03:07.000", "price": "32000000", "item_count": "40", "world": "Breidablik"},
        {"log_date": "2026-11-28 13:18:49.000", "price": 235410000, "item_count": "413", "world": "Noatun"},
        {"log_date": "2026-11-28 13:18:13.000", "price": 28500000, "item_count": "50", "world": "Noatun"}]
rows = market_core.Market.daily_rows("25865", real)
check([(r["day"], r["cnt"], r["med"], r["min"], r["max"]) for r in rows] == [("2026-11-28", 2, 570000, 570000, 570000), ("2026-11-29", 2, 685000, 570000, 800000)],
      "日ごとの値(偶数件は真ん中2つの平均) 実際 {}".format(rows))
check(all(r["kind"] == "n" and r["make"] == 0 and r["refine"] == "" and r["id"] == 25865 for r in rows), "通常価格・絞り込みなしの形")
check(market_core.Market.daily_rows("25865", real * 250)[0]["day"] == "2026-11-29", "1000件あるときは一番古い日を捨てる")
got = []
m3 = market_core.Market(os.path.join(d, "c.json"), clock=clock, sleep=lambda s: None)
m3._fetch = lambda p, text=False: real
m3.on_daily = got.append
m3._run("25865", light=True)
check(len(got) == 1 and len(got[0]) == 2, "取れたら日ごとの値を渡す")

# 5) 身内の DB へ送る(通信は差しかえ): 合言葉が無ければ送らない・同じ件数は送り直さない・手元にも足す
import zatta_core  # noqa: E402
sh = zatta_core.Shared(os.path.join(d, "sh.json"))
check(sh.push(rows) == -1, "合言葉が無ければ送らない")
sent = []


class _R(object):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"{}"


zatta_core.urllib.request.urlopen = lambda req, timeout=0, context=None: (sent.append((req.full_url, req.get_method(), req.data)), _R())[1]
sh.wkey = lambda: "w" * 64
recent = [dict(r, day=zatta_core._day_ago(1)) for r in rows[:1]]
check(sh.push(recent) == 1 and sent[0][0].endswith("/daily") and sent[0][1] == "POST", "POST /daily で送る")
import json as _json  # noqa: E402
body = _json.loads(sent[0][2])
check(set(body[0]) == {"id", "make", "refine", "card", "grade", "kind", "day", "cnt", "med", "min", "max"}, "送るのは品・日・件数・値段だけ {}".format(sorted(body[0])))
check(sh.push(recent) == 0 and len(sent) == 1, "同じ件数は送り直さない")
check(sh.push([dict(rows[0], day=zatta_core._day_ago(90))]) == 0 and len(sent) == 1, "60日より古い日は送らない(DB にはねられる)")
check(sh.s30().get("25865", [0, 0])[1] == 2, "送った値は手元の共有相場にも入る")
print("失敗 {} 件".format(check.bad))
sys.exit(1 if check.bad else 0)
