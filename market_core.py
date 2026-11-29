# -*- coding: utf-8 -*-
"""
相場(露店の取引履歴): RO公式ツール(rotool.gungho.jp)のアイテムページと同じデータを、この PC にだけ覚える。

  /item_trade_log_filtered_search/?item_id=<番号>&make_flag=0          → 取引の一覧(新しい順。全ワールド・全期間)
  /item_trade_log_summary_filtered_search/?item_id=<番号>&make_flag=0  → {max, min, median, …}(単価・通常価格)
単価 = price ÷ item_count(通常価格)。Noatun 価格はそれをさらに 1000 で割った値(公式ページと同じ計算)。

サイトに負荷をかけない: 1件ずつ・前の通信から 3秒以上あける・同じ品は 6時間は取り直さない・画面の「相場」ボタンを押したときだけ。
取った内容は 相場.json(この PC だけ。配布・公開しない)に保存する。
"""
import html
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

import netutil

BASE = "https://rotool.gungho.jp"
UA = "Fox_MD_Tracker (personal local cache; 1 request / 3+ sec; no redistribution)"
MIN_GAP = 3.0          # 通信と通信の間(秒)
FRESH = 6 * 3600       # この間は取り直さない
KEEP = 60              # 1回に取る取引は、新しい順に何件まで取り込むか
TRADES_MAX = 400       # 1つの品について、取り込んだ取引を何件まで覚えておくか(取り直すたびに足していく。重なりは捨てる。グラフ用)
HIST_MAX = 400         # 取り直すたびの 中央値・最低・最高 の記録を何回ぶん覚えておくか(グラフ用)
TIMEOUT = 20
# ---- 倉庫整理の「少しずつ取りにいく」(画面でオンにしたときだけ) ----
CRAWL_GAP = 60         # 1品ごとの間(秒)。1品 = 公式への通信1回(取引の一覧だけ。概要と品のページは取らない)
CRAWL_DAY_MAX = 200    # 1日(日本時間)に取りにいく品の上限
CRAWL_FRESH = 7 * 86400        # 取引のある品は、この間は取り直さない
CRAWL_FRESH_NONE = 30 * 86400  # 取引が1件も無かった品は、この間は取り直さない
CRAWL_REST = 30 * 60           # 公式が混んでいる(429・5xx)ときに休む時間
STAT_DAYS = 30                 # 代表値(中央値など)に使う日数


class Market(object):
    def __init__(self, path, clock=time.time, sleep=time.sleep, log=None):
        self.path = path
        self.data = {}           # アイテム番号(文字) -> {t, summary, trades, err}
        self.busy = {}           # アイテム番号(文字) -> 取りにいっている最中
        self.lock = threading.Lock()
        self._pace = threading.Lock()
        self._last = 0.0
        self._clock, self._sleep = clock, sleep
        self.log = log or (lambda *a: None)
        self.dirty = False
        self.queue = []          # 少しずつ取りにいく品の番号(先頭から)
        self.crawl_on = False
        self.rest_until = 0.0
        self.fails = {}            # 少しずつ取りにいって失敗した回数
        self.crawl_err = ""
        self._crawler = None
        self.on_daily = None     # 取引の一覧を取れたとき、日ごとの値(拡張の DB と同じ形)を渡す先。md_tracker が身内の共有相場へ送る
        self.count_path = os.path.splitext(path)[0] + "_取得回数.json"     # 公式への通信の回数(日本時間の日ごと)。成功・失敗・「相場」ボタンも全部数える
        self.counts = {"day": "", "n": 0}
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                self.data = d
        except (OSError, ValueError):
            self.data = {}
        try:
            with open(self.count_path, "r", encoding="utf-8") as f:
                c = json.load(f)
            if isinstance(c, dict) and isinstance(c.get("n"), int):
                self.counts = {"day": str(c.get("day") or ""), "n": c["n"]}
        except (OSError, ValueError):
            pass

    def save(self):
        if not self.dirty:
            return
        tmp = self.path + ".tmp"
        try:
            with self.lock:                         # 書くのも1つずつ(同時に書いて、片方の記録が消えないように)
                text = json.dumps(self.data, ensure_ascii=False, separators=(",", ":"))
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(tmp, self.path)
                self.dirty = False
        except OSError as e:
            self.log("[相場] 保存できませんでした: {}".format(e))

    def view(self, iid):
        """画面用: 覚えている相場と、いま取りにいっているか。"""
        k = str(iid)
        with self.lock:
            r = self.data.get(k)
            return {"id": k, "busy": k in self.busy, "rec": r, "age": int(self._clock() - r["t"]) if r and r.get("t") else None}

    def ask(self, iid, force=False):
        """取りにいく(裏のスレッドで)。新しければ何もしない。すでに取りにいっていれば何もしない。公式が混んでいて休んでいる間も取りにいかない。"""
        k = str(int(iid))
        with self.lock:
            r = self.data.get(k)
            if k in self.busy or self._clock() < self.rest_until:
                return
            if r and r.get("t") and not r.get("err") and (r.get("name") or r.get("pg")) and not (r.get("ct") and not r.get("summary")) and self._clock() - r["t"] < FRESH and not force:      # 名前が無く、品のページも見ていない古い記録は、名前のために取り直す
                return
            if r and r.get("t") and force and self._clock() - r["t"] < 60:       # 連打で何度も取りにいかない
                return
            self.busy[k] = True
        threading.Thread(target=self._run, args=(k,), daemon=True).start()

    # ---- 取りにいく ----
    def _fetch(self, path, text=False):
        with self._pace:                                   # 全体で3秒以上あける
            wait = self._last + MIN_GAP - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._last = self._clock()
            self._count()
        req = urllib.request.Request(BASE + path, headers={"User-Agent": UA, "Accept-Language": "ja", "Accept": "text/html" if text else "application/json"})
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=netutil.CTX))      # クッキーは送らない
        with opener.open(req, timeout=TIMEOUT) as r:
            body = r.read().decode("utf-8", "replace")
            return body if text else json.loads(body)

    @staticmethod
    def _tkey(t):
        return (t.get("d"), t.get("n"), t.get("p"), t.get("map"), t.get("w"), t.get("r"), t.get("g"), tuple(t.get("c") or ()))

    def merge(self, old, new):
        """前に覚えた取引に、新しく取れた取引を足す(同じ取引は1つに)。新しい順・TRADES_MAX 件まで。"""
        seen, out = set(), []
        for t in list(new) + list(old or []):
            k = self._tkey(t)
            if k in seen:
                continue
            seen.add(k)
            out.append(t)
        out.sort(key=lambda t: str(t.get("d") or ""), reverse=True)
        return out[:TRADES_MAX]

    def brief(self):
        """画面の一覧用: {アイテム番号: [取った時刻, 直近の売価(単価), その日時, 中央値]}。覚えているものだけ(通信はしない)。"""
        out = {}
        with self.lock:
            for k, r in self.data.items():
                if not r or not r.get("t"):
                    continue
                tr = (r.get("trades") or [None])[0]
                last = int(tr["p"] / max(1, tr["n"])) if tr else None
                out[k] = [r["t"], last, tr["d"] if tr else "", (r.get("summary") or {}).get("median")]
        return out

    def s30(self):
        """倉庫整理用: {番号: [取った時刻, 30日の件数, 中央値, q1, 最安, 最高]}。30日の代表値を持つ記録だけ。"""
        out = {}
        with self.lock:
            for k, r in self.data.items():
                st = isinstance(r, dict) and r.get("t") and r.get("s30")
                if st:
                    out[k] = [r["t"], st.get("n", 0), st.get("med"), st.get("q1"), st.get("min"), st.get("max")]
        return out

    @staticmethod
    def shape(log, summary):
        """公式の返事 → 保存する形(取引は新しい順に KEEP 件)。"""
        trades = []
        if isinstance(log, list):
            rows = sorted((x for x in log if isinstance(x, dict)), key=lambda x: str(x.get("log_date") or ""), reverse=True)
            for x in rows[:KEEP]:
                try:
                    cnt = max(1, int(x.get("item_count") or 1))
                    price = int(x.get("price") or 0)
                except (TypeError, ValueError):
                    continue
                trades.append({"d": str(x.get("log_date") or "")[:16], "n": cnt, "p": price, "map": x.get("mapname") or "",
                               "w": x.get("world") or "", "r": int(x.get("refining_level") or 0), "g": int(x.get("GradeLevel") or 0),
                               "c": [c for c in (x.get("card1"), x.get("card2"), x.get("card3"), x.get("card4")) if c]})
        summ = None
        if isinstance(summary, dict) and summary.get("median") is not None:
            summ = {k: summary.get(k) for k in ("median", "min", "max", "min_date", "max_date")}
        return trades, summ, (len(log) if isinstance(log, list) else 0)

    @staticmethod
    def _jst_day(t):
        return time.strftime("%Y-%m-%d", time.gmtime(t + 9 * 3600))

    @classmethod
    def stats(cls, log, now, days=STAT_DAYS):
        """取引の一覧(公式の返事そのまま)から、直近 days 日の単価の {n, med, q1, min, max}。取引が無ければ n=0。
        中央値 = 真ん中の値(値付けミスの高値・投げ売りに引っぱられにくい)。q1 = 安い方から 1/4 の値(早く売りたいときの目安)。"""
        since = cls._jst_day(now - days * 86400)
        ps = []
        for x in log if isinstance(log, list) else []:
            if not isinstance(x, dict) or str(x.get("log_date") or "")[:10] < since:
                continue
            try:
                ps.append(int(x.get("price") or 0) // max(1, int(x.get("item_count") or 1)))
            except (TypeError, ValueError):
                continue
        ps = sorted(p for p in ps if p > 0)
        if not ps:
            return {"n": 0, "days": days}
        q = lambda f: ps[min(len(ps) - 1, int(f * (len(ps) - 1) + 0.5))]
        return {"n": len(ps), "med": q(0.5), "q1": q(0.25), "min": ps[0], "max": ps[-1], "days": days}

    @staticmethod
    def daily_rows(k, log):
        """取引の一覧 → 拡張「RO相場自動記録」が身内の DB(zatta の price_daily)へ送るのと同じ形の、日ごとの値(通常価格 kind=n だけ)。
        公式ページの「通常価格」の表 = 全ワールドの取引・単価 = price ÷ item_count(2026-11-29 に公式ページと突き合わせて確認)。
        中央値は拡張と同じ(偶数件なら真ん中2つの平均を四捨五入)。一覧は新しい順に1000件で切れるので、1000件あれば一番古い日は捨てる(途中までしかない)。
        精錬・カード・超越の絞り込みなし(空)・make_flag=0 だけ。Noatun価格(kind=a)は表示の丸め方が確かめられていないので送らない。"""
        if not isinstance(log, list) or not str(k).isdigit():
            return []
        by = {}
        for x in log:
            if not isinstance(x, dict):
                continue
            d = str(x.get("log_date") or "")[:10]
            if not re.match(r"^\d{4}-\d\d-\d\d$", d):
                continue
            try:
                p = int(x.get("price") or 0) // max(1, int(x.get("item_count") or 1))
            except (TypeError, ValueError):
                continue
            if p > 0:
                by.setdefault(d, []).append(p)
        days = sorted(by)
        if len(log) >= 1000 and days:
            days = days[1:]
        out = []
        for d in days:
            a = sorted(by[d])
            h = len(a) // 2
            med = a[h] if len(a) % 2 else int((a[h - 1] + a[h]) / 2.0 + 0.5)
            out.append({"id": int(k), "make": 0, "refine": "", "card": "", "grade": "", "kind": "n", "day": d,
                        "cnt": len(a), "med": med, "min": a[0], "max": a[-1]})
        return out

    def crawl_need(self, k):
        """少しずつ取りにいく必要があるか(新しい記録があれば取らない)。"""
        r = self.data.get(str(k))
        if not r or not r.get("t") or r.get("err"):
            return True
        age = self._clock() - r["t"]
        if "s30" not in r:                       # 「相場」ボタンで取った古い形(30日の代表値が無い)でも、6時間以内なら使い回す
            return age > FRESH
        return age > (CRAWL_FRESH_NONE if not (r["s30"] or {}).get("n") else CRAWL_FRESH)

    def _count(self):
        """公式への通信を1回数える(つながる前に数えるので、失敗した通信も入る)。"""
        day = self._jst_day(self._clock())
        with self.lock:
            if self.counts["day"] != day:
                self.counts = {"day": day, "n": 0}
            self.counts["n"] += 1
            c = dict(self.counts)
        try:
            tmp = self.count_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(c, f)
            os.replace(tmp, self.count_path)
        except OSError:
            pass

    def crawl_today(self):
        """今日(日本時間)の公式への通信の回数。少しずつ取りにいくのは、これが CRAWL_DAY_MAX に届いたら止まる。"""
        day = self._jst_day(self._clock())
        with self.lock:
            return self.counts["n"] if self.counts["day"] == day else 0

    def crawl(self, ids, on=True):
        """倉庫整理の画面から: 取りにいく品の一覧を置きかえる(必要なものだけ・並びはそのまま)。on=False で止める。"""
        with self.lock:
            self.crawl_on = bool(on)
            self.fails = {}
            if on:
                self.crawl_err = "" if self._clock() >= self.rest_until else self.crawl_err
            seen, q = set(), []
            for i in ids or []:
                k = str(i)
                if k.isdigit() and int(k) > 0 and k not in seen and self.crawl_need(k):
                    seen.add(k)
                    q.append(k)
            self.queue = q[:2000] if self.crawl_on else []
            start = self.crawl_on and self.queue and self._crawler is None       # 動いているスレッドは、終わるときに lock の中で None に戻す
            if start:
                self._crawler = threading.Thread(target=self._crawl_loop, name="market-crawl", daemon=True)
        st = self.crawl_state()                  # 取りにいき始める前の残り
        if start:
            self._crawler.start()
        return st

    def crawl_state(self):
        with self.lock:
            st = {"on": self.crawl_on, "left": len(self.queue), "gap": CRAWL_GAP, "day_max": CRAWL_DAY_MAX,
                  "rest": max(0, int(self.rest_until - self._clock())), "err": self.crawl_err}
        st["today"] = self.crawl_today()
        return st

    def _crawl_loop(self):
        while True:
            with self.lock:
                if not self.crawl_on or not self.queue:
                    self.crawl_on = False if not self.queue else self.crawl_on      # 取り終わったらオフに戻す(画面のボタンも戻る)
                    self._crawler = None
                    return
            if self._clock() < self.rest_until or self.crawl_today() >= CRAWL_DAY_MAX:
                self._sleep(30)
                continue
            with self.lock:
                k = self.queue.pop(0)
                busy = k in self.busy
                if busy:
                    self.queue.append(k)       # 「相場」ボタンで取りにいっている最中 → 後回し
                else:
                    self.busy[k] = True
            if busy:
                self._sleep(5)
                continue
            self._run(k, light=True)
            self._sleep(CRAWL_GAP)

    def _page_name(self, k):
        try:
            h = self._fetch("/item/{}/".format(k), text=True)
        except Exception:
            return ""
        m = re.search(r"<title>\s*(.*?)\s*\|\s*RO公式ツール\s*</title>", h, re.S)
        return html.unescape(m.group(1)).strip() if m else ""

    def _run(self, k, light=False):
        """light = 倉庫整理の「少しずつ」: 取引の一覧だけ取る(公式への通信は1回)。概要(全期間の中央値)と品のページは取らない。"""
        err = ""
        try:
            q = urllib.parse.urlencode({"item_id": k, "make_flag": 0})
            log = self._fetch("/item_trade_log_filtered_search/?" + q)
            with self.lock:
                old = self.data.get(k) or {}
            summary = None if light else self._fetch("/item_trade_log_summary_filtered_search/?" + q)
            trades, summ, total = self.shape(log, summary)
            if light and not summ:
                summ = old.get("summary")
            name = next((str(x.get("item_name")).strip() for x in log if isinstance(x, dict) and x.get("item_name")), "") if isinstance(log, list) else ""
            pg = False
            if not name and not light:                      # 取引が1件もない品でも、公式の品のページはある → 名前だけ、そこから読む
                name, pg = self._page_name(k), True
            trades = self.merge(old.get("trades"), trades)              # 取り直すたびに足していく(あとでグラフにするため、取った取引は捨てない)
            hist = list(old.get("hist") or [])
            if summ and not light:
                hist.append([int(self._clock()), summ.get("median"), summ.get("min"), summ.get("max")])
            rec = {"t": int(self._clock()), "summary": summ, "trades": trades, "total": total, "none": log == "none", "name": name or old.get("name") or "", "pg": pg or bool(old.get("pg")), "hist": hist[-HIST_MAX:],      # name = 公式の品名(番号から名前を調べるのに使う)
                   "s30": self.stats(log, self._clock())}
            if light:
                rec["ct"] = int(self._clock())                  # 少しずつ取りにいった時刻(1日の上限を数える)
        except Exception as e:                              # つながらない・形が違う など。前の記録は消さない
            err = "{}: {}".format(type(e).__name__, e)
            code = getattr(e, "code", 0) or 0
            if code == 429 or 500 <= code < 600:            # 公式が混んでいる → 少しずつ取りにいくのを30分休む
                with self.lock:
                    self.rest_until = self._clock() + CRAWL_REST
                    self.crawl_err = "公式が混んでいるようなので {} 分休みます({})".format(CRAWL_REST // 60, code)
                if light:
                    with self.lock:
                        self.fails[k] = self.fails.get(k, 0) + 1
                        if self.fails[k] < 3:           # 後ろに回す(同じ品でいつも失敗しても、ほかの品が進むように)。3回失敗したらあきらめる
                            self.queue.append(k)
            elif light and code in (401, 403):          # 公式に断られた → 取りにいくのをやめる
                with self.lock:
                    self.crawl_on = False
                    self.queue = []
                    self.crawl_err = "公式に断られたので、取りにいくのを止めました({})".format(code)
            self.log("[相場] {} が取れませんでした: {}".format(k, err))
            rec = None
        if rec is not None and self.on_daily:
            try:
                self.on_daily(self.daily_rows(k, log))
            except Exception as e:
                self.log("[相場] 日ごとの値を渡せませんでした: {}".format(e))
        with self.lock:
            if rec is not None:
                self.data[k] = rec
                self.dirty = True
            elif k in self.data:
                self.data[k]["err"] = err
            else:
                self.data[k] = {"t": 0, "err": err, "trades": [], "summary": None}
            self.busy.pop(k, None)
        self.save()
