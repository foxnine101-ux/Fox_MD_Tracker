# -*- coding: utf-8 -*-
"""
身内の共有相場: 「RO相場自動記録」(ユーザースクリプト・Worker zatta)が貯めた日ごとの相場を、受け取るだけ。

- 受け取るときに送るのは「前回受け取った時刻」だけ。品の番号も持ち物も送らない(全員が同じものを受け取るので、誰が何を持っているかは分からない)
- 書き込み(push・設定 mkPush がオンのときだけ): このツールが公式から取った相場の日ごとの値(品の番号・日・件数・中央値・最安・最高)を POST /daily で送る。
  キャラ・アカウント・持ち物の個数・端末名は送らない。ただし取りにいく品は倉庫で相場の無い品なので、送る品の番号とその時刻から「誰かの倉庫にその品がある」ことは推測できる(利用者の了承ずみ・2026-11-29)
- 合言葉(読むだけのもの)は利用キーの Worker から渡される(License.data_key("zatta"))。トラッカーには書かない
- 15分おきに /lastupdate を見て、変わっていたら /latest?since= で差分だけ受け取る。直近 KEEP_DAYS 日分だけ覚える
- 取ったものは 共有相場.json(この PC)に保存。画面の「直近の売価・中央値」で、自分で取った相場が無い・古いときに使う
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import netutil

URL = "https://zatta.foxnine101.workers.dev"
EVERY = 15 * 60       # 確かめる間隔(秒)
FIRST = 20            # 起動してから最初に確かめるまで(秒)
KEEP_DAYS = 60        # 覚えておく日数
MED_DAYS = 30         # 「中央値」に使う日数
TIMEOUT = 20


def _day_ago(n):
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 9 * 3600 - n * 86400))


class Shared(object):
    def __init__(self, path, key=lambda: "", log=None, url=URL, drop=lambda: None, wkey=lambda: "", wdrop=lambda: None):
        self.path, self.key, self.log, self.url, self.drop = path, key, log or (lambda *a: None), url, drop      # drop = 覚えた合言葉を捨てる(401 のとき。次にもらい直す)
        self.wkey, self.wdrop = wkey, wdrop       # 書き込み用の合言葉(POST /daily だけ)。利用キーの Worker から受け取る。無ければ送らない
        self.sent = {}                            # "番号/日" -> 送った件数(同じ件数なら送り直さない)
        self.push_err = ""
        self.pushed = 0
        self.lock = threading.Lock()
        self._save_lock = threading.Lock()        # 15分ごとの受け取りと、送ったあとの保存が同時に同じ .tmp に書かないように
        self.d = {"t": "", "items": {}}      # items: {アイテム番号: {日: [件数, 中央値, 最安, 最高]}}(通常のワールド・絞り込みなしの値だけ)
        self.err = ""
        self.checked = 0.0
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("items"), dict):
                self.d = {"t": str(d.get("t") or ""), "items": d["items"]}
        except (OSError, ValueError):
            pass

    def save(self):
        tmp = self.path + ".tmp"
        with self._save_lock:
            with self.lock:
                s = json.dumps(self.d, ensure_ascii=False, separators=(",", ":"))
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(s)
            os.replace(tmp, self.path)

    def _get(self, path, tok):
        req = urllib.request.Request(self.url + path, headers={"Authorization": "Bearer " + tok, "User-Agent": "Fox_MD_Tracker"})
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=netutil.CTX) as r:
            return json.loads(r.read().decode("utf-8"))

    def push(self, rows):
        """トラッカーで取った相場(日ごとの値・拡張と同じ形)を身内の DB へ送る。送るのは 品の番号・日・件数・中央値・最安・最高 だけ
        (キャラ・アカウント・持ち物の個数・端末名は送らない)。DB 側は「同じ日は件数が多い方」を残すので、少ない件数で上書きはしない。
        手元にすでに同じか多い件数の日は送らない。合言葉が無ければ何もしない。送れた行の数を返す(-1 = 合言葉なし)。"""
        tok = (self.wkey() or "").strip()
        if not tok:
            return -1
        up, lo, hi = [], _day_ago(KEEP_DAYS - 1), _day_ago(0)      # DB の書き込みだけの合言葉は直近60日・通常価格・1日1000件までしか受けない(1行でも外れると全部はねられる)
        with self.lock:
            for r in rows or []:
                if not (lo <= r.get("day", "") <= hi and r.get("kind") == "n" and 0 < r.get("cnt", 0) <= 1000):
                    continue
                k = "{}/{}".format(r["id"], r["day"])
                have = (self.d["items"].get(str(r["id"])) or {}).get(r["day"])
                if self.sent.get(k, 0) >= r["cnt"] or (have and have[0] >= r["cnt"]):
                    continue
                up.append(r)
        n = 0
        for i in range(0, len(up), 400):
            part = up[i:i + 400]
            req = urllib.request.Request(self.url + "/daily", data=json.dumps(part).encode("utf-8"), method="POST",
                                         headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json", "User-Agent": "Fox_MD_Tracker"})
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT, context=netutil.CTX) as res:
                    res.read()
            except urllib.error.HTTPError as e:
                with self.lock:
                    self.push_err = "HTTP {}".format(e.code)
                if e.code in (401, 403):       # 合言葉が変わった・書き込みが許されていない → 捨てて次にもらい直す
                    self.wdrop()
                self.log("[共有相場] 送れませんでした:", self.push_err)
                return n
            except Exception as e:
                with self.lock:
                    self.push_err = str(e)[:120]
                self.log("[共有相場] 送れませんでした:", e)
                return n
            with self.lock:
                for r in part:
                    self.sent["{}/{}".format(r["id"], r["day"])] = r["cnt"]
            self.merge([[r["id"], 0, "", "", "", "n", r["day"], r["cnt"], r["med"], r["min"], r["max"]] for r in part])      # 手元の共有相場にも足す
            n += len(part)
        if n:
            with self.lock:
                self.pushed += n
                self.push_err = ""
            try:
                self.save()
            except OSError as e:
                self.log("[共有相場] 保存できませんでした:", e)
            self.log("[共有相場] トラッカーで取った相場を {} 日分 送りました".format(n))
        return n

    def merge(self, rows):
        """/latest の行 [番号, make, 精錬, カード, 超越, 種類, 日, 件数, 中央値, 最安, 最高] を足す。同じ日は件数が多い方。"""
        n = 0
        with self.lock:
            it = self.d["items"]
            for r in rows:
                if len(r) < 11 or r[1] != 0 or r[2] or r[3] or r[4] or r[5] != "n":
                    continue
                k, day, cnt = str(r[0]), r[6], r[7]
                cur = it.setdefault(k, {}).get(day)
                if not cur or cnt >= cur[0]:
                    it[k][day] = [cnt, r[8], r[9], r[10]]
                    n += 1
            old = _day_ago(KEEP_DAYS)
            for k in list(it):
                for day in [x for x in it[k] if x < old]:
                    del it[k][day]
                if not it[k]:
                    del it[k]
        return n

    def poll(self):
        """1回確かめる。受け取った行数を返す(合言葉が無ければ -1)。"""
        tok = (self.key() or "").strip()
        if not tok:
            self.err = "nokey"
            return -1
        self.checked = time.time()
        try:
            last = self._get("/lastupdate", tok).get("t") or ""
        except urllib.error.HTTPError as e:
            if e.code == 401:      # 合言葉が変わった → 覚えたものを捨てて、次にもらい直す
                self.drop()
                self.err = "401"
                return -1
            raise
        if last and last == self.d["t"]:
            self.err = ""
            return 0
        since, got, done = self.d["t"], 0, False
        for _ in range(20):      # 続きがあれば続けて(1回 5000 行まで)
            r = self._get("/latest?" + urllib.parse.urlencode({"since": since}), tok)
            got += self.merge(r.get("rows") or [])
            since = r.get("next") or since
            if not r.get("more"):
                done = True
                break
        if done and last > since:      # 最後まで受け取れた: 60日より古い日の更新は返らないので、時刻は /lastupdate に合わせる(毎回取り直さない)
            since = last
        with self.lock:
            self.d["t"] = since
        self.save()
        self.err = ""
        return got

    def run(self):
        time.sleep(FIRST)
        while True:
            try:
                n = self.poll()
                if n > 0:
                    self.log("[共有相場] {} 件の新しい値を受け取りました".format(n))
            except Exception as e:
                self.err = str(e)[:120]
                self.log("[共有相場] 受け取れませんでした:", e)
            time.sleep(EVERY)

    def start(self):
        threading.Thread(target=self.run, name="zatta", daemon=True).start()

    def brief(self):
        """{番号: [受け取った時刻(秒), いちばん新しい日の中央値, その日, 直近 MED_DAYS 日の中央値(件数で重みづけ)]}"""
        out, since = {}, _day_ago(MED_DAYS)
        with self.lock:
            for k, days in self.d["items"].items():
                ks = sorted(days)
                if not ks:
                    continue
                lastd = ks[-1]
                pts = sorted((v[1], v[0]) for d, v in days.items() if d >= since and v[1] is not None)
                med = None
                if pts:
                    half, acc = sum(c for _, c in pts) / 2.0, 0
                    for p, c in pts:
                        acc += c
                        if acc >= half:
                            med = p
                            break
                out[k] = [self.checked, days[lastd][1], lastd, med]
        return out

    def s30(self):
        """倉庫整理用: {番号: [受け取った時刻, 直近 MED_DAYS 日の件数, 中央値(件数で重みづけ), 最安, 最高, いちばん新しい日]}。
        日ごとの値しか無いので、中央値は「日ごとの中央値」を件数で重みづけした真ん中(本当の中央値に近い)。"""
        out, since = {}, _day_ago(MED_DAYS)
        with self.lock:
            for k, days in self.d["items"].items():
                rows = [(d, v) for d, v in days.items() if d >= since and v and v[1] is not None]
                if not rows:
                    continue
                pts = sorted((v[1], v[0] or 0) for _, v in rows)
                n = sum(c for _, c in pts)
                med, acc = pts[-1][0], 0
                for p, c in pts:
                    acc += c
                    if acc >= n / 2.0:
                        med = p
                        break
                mins = [v[2] for _, v in rows if v[2] is not None]
                maxs = [v[3] for _, v in rows if v[3] is not None]
                out[k] = [self.checked, n, med, min(mins) if mins else None, max(maxs) if maxs else None, max(d for d, _ in rows)]
        return out

    def status(self):
        with self.lock:
            return {"t": self.d["t"], "items": len(self.d["items"]), "err": self.err, "checked": self.checked}
