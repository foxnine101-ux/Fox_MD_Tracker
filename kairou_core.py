# -*- coding: utf-8 -*-
"""
深淵の回廊タブの「参加予定」: MD予定ボット(Discord の /md参加予定)の日付の募集を、読むだけで受け取る。

- 受け取り先は MD予定ボットの Worker の GET /signup?guild=<サーバーID>(合言葉 READ_TOKEN を Authorization: Bearer で渡す)
- 設定(住所・合言葉・サーバーID)は 回廊の連携.json(この PC だけ・.gitignore)。画面にも同期にも合言葉は出さない・送らない
- 取りにいくのは画面で「回廊」タブの参加予定を開いたとき(前回から5分たっていれば)と、「更新」を押したときだけ。裏で定期的には取らない
- 受け取ったものは同じファイルに覚えて、つながらないときは前回の分を出す
"""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import netutil
import store_guard

TIMEOUT = 10
STALE = 5 * 60          # 開いたときに取り直す目安(秒)
MIN_GAP = 10            # 「更新」を続けて押しても、これより短い間隔では取りにいかない(秒)


def _clean_url(u):
    u = str(u or "").strip().rstrip("/")
    if not u:
        return ""
    p = urllib.parse.urlparse(u)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise ValueError("住所は https:// から始まる Worker の住所を入れてください(例 https://md-bot.○○.workers.dev)")
    return "https://" + p.netloc + p.path


class Kairou(object):
    def __init__(self, path, log=None):
        self.path = path
        self.log = log or (lambda *a: None)
        self.lock = threading.Lock()
        self.fetching = False
        self.d = {"url": "", "token": "", "guild": "", "data": None, "t": 0, "err": ""}
        self.load()

    def load(self):
        """読めないとき(開けない・壊れている)は、store_guard が対処する(戻す・書かない)。合言葉の入った記録を空で上書きしない"""
        d, st = store_guard.read_json(self.path, log=self.log, validate=lambda x: isinstance(x, dict))
        if st in ("ok", "restored"):
            try:
                for k in ("url", "token", "guild", "err"):
                    self.d[k] = str(d.get(k) or "")
                self.d["t"] = int(d.get("t") or 0)
                self.d["data"] = d.get("data") if isinstance(d.get("data"), dict) else None
            except (ValueError, TypeError):
                pass

    def save(self):
        store_guard.write_text(self.path, json.dumps(self.d, ensure_ascii=False))

    def ready(self):
        return bool(self.d["url"] and self.d["token"] and self.d["guild"])

    def view(self):
        """画面に出す分。合言葉そのものは出さない(入っているかだけ)"""
        with self.lock:
            d = self.d
            return {"url": d["url"], "guild": d["guild"], "token": bool(d["token"]), "ready": self.ready(),
                    "t": d["t"], "err": d["err"], "data": d["data"], "fetching": self.fetching,
                    "stale": time.time() - d["t"] > STALE}

    def configure(self, url=None, token=None, guild=None, clear_token=False):
        """設定を変える。token が空なら前のまま(clear_token で消す)。住所やサーバーが変わったら前の受け取り分は捨てる"""
        with self.lock:
            nu = _clean_url(url) if url is not None else self.d["url"]
            ng = str(guild if guild is not None else self.d["guild"]).strip()
            if ng and not (ng.isdigit() and 5 <= len(ng) <= 25):
                raise ValueError("サーバーIDは数字だけです(Discord でサーバー名を右クリック →「サーバーIDをコピー」)")
            if nu != self.d["url"] or ng != self.d["guild"]:
                self.d.update(data=None, t=0, err="")
            self.d["url"], self.d["guild"] = nu, ng
            if clear_token:
                self.d["token"] = ""
            elif token:
                t = str(token).strip()
                if len(t) > 500 or not all(33 <= ord(c) < 127 for c in t):
                    raise ValueError("合言葉は半角の英数字・記号だけです(空白・全角は入れられません)")
                self.d["token"] = t
            self.save()

    def refresh(self, force=False):
        """取りにいく(呼んだスレッドで待つ。最長 TIMEOUT 秒)。戻り値は view()"""
        with self.lock:
            if not self.ready() or self.fetching:
                return None
            if time.time() - self.d["t"] < (MIN_GAP if force else STALE):
                return None
            self.fetching = True
            url = "{}/signup?{}".format(self.d["url"], urllib.parse.urlencode({"guild": self.d["guild"], "limit": 3}))
            token = self.d["token"]
        err, data = "", None
        try:
            req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "User-Agent": "Fox_MD_Tracker", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=netutil.CTX) as r:
                body = r.read(2 * 1024 * 1024)
            data = json.loads(body.decode("utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("events"), list):
                raise ValueError("返事の形が違います")
        except urllib.error.HTTPError as e:
            err = {401: "合言葉が違います(MD予定ボットの READ_TOKEN と同じものを入れてください)",
                   404: "見つかりません(ボットに読むだけの口がまだ無い・READ_TOKEN が未設定・サーバーIDが参加募集を使えるサーバーでない のどれか)"}.get(e.code, "ボットの返事がエラーでした(HTTP {})".format(e.code))
        except (urllib.error.URLError, OSError) as e:
            err = "つながりませんでした({})".format(getattr(e, "reason", e))
        except ValueError as e:
            err = "返事を読めませんでした({})".format(e)
        except Exception as e:          # 返事が途中で切れた(IncompleteRead)など。ここで抜けると「取得中」のまま固まる
            err = "返事を受け取れませんでした({})".format(e)
        with self.lock:
            self.fetching = False
            self.d["t"] = int(time.time())
            self.d["err"] = err
            if data is not None:
                self.d["data"] = data
            try:
                self.save()
            except OSError:
                pass
        self.log("[回廊] 参加予定を{}".format("受け取りました 募集{}件".format(len(data["events"])) if data is not None else "受け取れませんでした: " + err))
        return self.view()
