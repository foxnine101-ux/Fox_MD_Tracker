"""「ログ送信」= 自動更新の逆。トラッカーのログ・記録ファイルを、個人情報を抜いて Fox の Cloudflare(Worker「fox-md-logs」→ R2)へ上げる。

流れ: build() で「送るもの」を作って画面に見せる(ファイル・大きさ・消したものの一覧・抜き出しの見本)→ 本人が OK → send() が、見せたものと同じ zip をそのまま送る。
- 送るのは allowlist(ログ類と被ダメ・入場履歴などの記録)だけ。設定.json・利用キー.json・回廊の連携.json などの「鍵が入っているファイル」は、
  そもそも対象に入れない(NEVER_SEND。中身は消す用の「探し物」としてだけ読む)
- 消す・置きかえるもの(Scrubber): キャラ名 → キャラN / アカウントID → アカウントIDN / キャラID(GID)→ キャラIDN / PC のユーザー名・PC 名・
  ユーザーフォルダ・データの置き場所 / IP(RO のサーバー以外)/ メール / URL の ?以降 / 設定に入っている鍵の値 / 長い英数字(鍵っぽいもの)/ 15桁以上の数字
- 合言葉は無い(Fox が信用する人にだけ配る前提)。代わりに 5MB まで・10分に1回・同じ内容は二度送らない(Worker 側にも 1時間3回・1日100通の上限)
- 通信は 送り先(fox-md-logs.foxnine101.workers.dev)だけ。Cloudflare の鍵・トークンはこのコードにもファイルにも無い(受け口は誰でも書き込めるだけの口)
"""
import getpass
import hashlib
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
import zipfile

import netutil

SITE = "https://fox-md-logs.foxnine101.workers.dev"
ALLOWED_HOSTS = ("fox-md-logs.foxnine101.workers.dev",)
MAX_ZIP = 5 * 1024 * 1024           # Worker の上限(5MB)と同じ。zip にした大きさ
MIN_INTERVAL = 600                  # 秒。この PC からは 10 分に1回まで
TAILS = (1_500_000, 500_000, 150_000)      # 文字のログは「終わりの」この大きさだけ。zip が 5MB を超えるときは短い方へ
JSON_MAX = 6_000_000                # 記録(json)の元の大きさの上限。超えたら送らない(一覧に理由を出す)
SAMPLE_LINES = 12                   # 画面で見せる、消したあとの見本の行数(ファイルごと)

# 鍵が入っているので、送らない・勝手に入れさせないファイル(試験でも確かめる)
NEVER_SEND = ("設定.json", "利用キー.json", "回廊の連携.json", "共有の結びつけ.json", "家計簿.json", "accounts.json", "計算機のキャラ.json",
              "ランタンハント.json", "表示の設定.json", "update_id.txt")

# 開発者の PC で見つけた、ゲームのサーバー(RO の公開サーバー)の IP。これは個人情報ではないので残す
RO_IP_PREFIXES = ("18.182.57.",)

_IPV4 = re.compile(r"(?<![0-9.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![0-9])")
_IPV6 = re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}\b")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_URLQ = re.compile(r"(https?://[^\s\"'<>?#]+)[?#][^\s\"'<>]*")
_URLUSER = re.compile(r"(https?://)[^\s/@\"'<>]+@")
_WINHOME = re.compile(r"([A-Za-z]:[\\/]+Users[\\/]+)([^\\/\s\"'<>:*?|]+)", re.I)
_LONGTOK = re.compile(r"(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{32,}(?![A-Za-z0-9_\-])")
_LONGNUM = re.compile(r"(?<![0-9])\d{15,}(?![0-9])")


class Scrubber(object):
    """文字・JSON から個人情報を抜く。何をいくつ置きかえたかを counts に数える(値そのものは残さない)。"""

    def __init__(self, char_names=(), account_ids=(), char_ids=(), secrets=(), user_names=(), pc_names=(), data_dirs=(), server_ips=()):
        self.counts = {}
        self.char_map, self.acc_map, self.gid_map = {}, {}, {}
        names = set()
        for n in char_names:
            n = str(n or "").strip()
            if not n:
                continue
            names.add(n)
            short = n.split("@", 1)[0].strip()
            if short:
                names.add(short)
        for i, n in enumerate(sorted(names, key=lambda s: (-len(s), s))):      # 長い名前を先に(短い名前が長い名前の一部のとき壊さない)
            self.char_map[n] = None
        k = 0
        by_short = {}
        for n in sorted(self.char_map, key=lambda s: (len(s), s)):
            short = n.split("@", 1)[0].strip()
            if short not in by_short:
                k += 1
                by_short[short] = "キャラ{}".format(k)
            self.char_map[n] = by_short[short]
        self.acc_map = {str(a): "アカウントID{}".format(i + 1) for i, a in enumerate(sorted({str(a) for a in account_ids if str(a).strip()}))}
        self.gid_map = {str(g): "キャラID{}".format(i + 1) for i, g in enumerate(sorted({str(g) for g in char_ids if str(g).strip()}))}
        self.id_map = {**self.acc_map, **self.gid_map}
        self.secrets = sorted({str(s) for s in secrets if isinstance(s, str) and len(s) >= 8}, key=lambda s: (-len(s), s))
        self.users = sorted({u for u in user_names if u and len(u) >= 3}, key=lambda s: (-len(s), s))
        self.pcs = sorted({u for u in pc_names if u and len(u) >= 3}, key=lambda s: (-len(s), s))
        dirs = []
        for label, p in data_dirs:
            p = str(p or "").rstrip("\\/")
            if len(p) >= 4:
                dirs.append((label, p))
        self.dirs = sorted(dirs, key=lambda t: -len(t[1]))
        self.server_ips = set(server_ips)
        self._name_re = re.compile("|".join(re.escape(n) for n in sorted((n for n in self.char_map if len(n) >= 2), key=lambda s: (-len(s), s)))) if any(len(n) >= 2 for n in self.char_map) else None
        self._id_re = re.compile(r"(?<![0-9])(" + "|".join(re.escape(i) for i in sorted(self.id_map, key=lambda s: (-len(s), s))) + r")(?![0-9])") if self.id_map else None

    def _hit(self, kind, n=1):
        self.counts[kind] = self.counts.get(kind, 0) + n

    def text(self, s):
        if not s:
            return s
        for label, p in self.dirs:                       # データの置き場所・インストール先(\ でも / でも)
            for form in {p, p.replace("\\", "/")}:
                if form in s:
                    self._hit("フォルダの場所(" + label + ")", s.count(form))
                    s = s.replace(form, "<" + label + ">")
        s = _WINHOME.sub(lambda m: (self._hit("PCのユーザー名(フォルダ名)"), m.group(1) + "<PCユーザー>")[1], s)
        for u in self.users:
            n = len(re.findall(re.escape(u), s, re.I))
            if n:
                self._hit("PCのユーザー名", n)
                s = re.sub(re.escape(u), "<PCユーザー>", s, flags=re.I)
        for u in self.pcs:
            n = len(re.findall(re.escape(u), s, re.I))
            if n:
                self._hit("PCの名前", n)
                s = re.sub(re.escape(u), "<PC名>", s, flags=re.I)
        for sec in self.secrets:
            if sec in s:
                self._hit("設定に入っている鍵・合言葉の値", s.count(sec))
                s = s.replace(sec, "<秘密>")
        s = _EMAIL.sub(lambda m: (self._hit("メールアドレス"), "<メール>")[1], s)
        s = _URLUSER.sub(lambda m: (self._hit("URL の中のユーザー名・パスワード"), m.group(1) + "<消去>@")[1], s)
        s = _URLQ.sub(lambda m: (self._hit("URL の ? 以降(トークンなど)"), m.group(1) + "?<消去>")[1], s)
        if self._name_re:
            s = self._name_re.sub(lambda m: (self._hit("キャラ名"), self.char_map[m.group(0)])[1], s)
        if self._id_re:
            def idr(m):
                self._hit("アカウントID" if m.group(1) in self.acc_map else "キャラID")
                return self.id_map[m.group(1)]
            s = self._id_re.sub(idr, s)

        def ip(m):
            a = m.group(0)
            if any(int(g) > 255 for g in m.groups()):          # 版の番号(2.58.124.1 など)や IP でない並び
                return a
            if a in self.server_ips or a in ("127.0.0.1", "0.0.0.0") or any(a.startswith(p) for p in RO_IP_PREFIXES):      # ゲームのサーバー・この PC 自身は個人情報ではない
                return a
            self._hit("IP アドレス")
            return "<IP>"
        s = _IPV4.sub(ip, s)
        s = _IPV6.sub(lambda m: (self._hit("IP アドレス"), "<IP>")[1], s)
        s = _LONGNUM.sub(lambda m: (self._hit("15桁以上の数字(ID・トークンの疑い)"), "<ID>")[1], s)
        s = _LONGTOK.sub(lambda m: (self._hit("長い英数字(鍵・トークンの疑い)"), "<長い文字列>")[1], s)
        return s

    def value(self, v):
        """JSON の中身を、キー・文字・数(ID と同じ数)まで再帰で置きかえる。"""
        if isinstance(v, dict):
            return {self._key(k): self.value(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self.value(x) for x in v]
        if isinstance(v, str):
            if v in self.char_map and len(v) < 2:               # 1文字の名前は「ぴったり同じとき」だけ
                self._hit("キャラ名")
                return self.char_map[v]
            return self.text(v)
        if isinstance(v, int) and not isinstance(v, bool) and str(v) in self.id_map:
            self._hit("アカウントID" if str(v) in self.acc_map else "キャラID")
            return self.id_map[str(v)]
        return v

    def _key(self, k):
        if k in self.char_map and len(k) < 2:
            self._hit("キャラ名")
            return self.char_map[k]
        return self.text(str(k))


def _read_text(path, tail):
    """文字のログの終わり tail バイトぶん(行の途中から始まらないよう、最初の行は捨てる)。"""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        cut = size > tail
        if cut:
            f.seek(size - tail)
        data = f.read()
    txt = data.decode("utf-8", errors="replace")
    if cut:
        txt = txt.split("\n", 1)[1] if "\n" in txt else ""
    return txt, cut


def build(files, scrubber, version, clock=None):
    """files: [(ファイルの場所, "text" か "json")]。戻り値: {"zip": bytes, "digest", "files": [{name, size_in, size_out, note, sample}], "removed": [{kind, count}], "zip_bytes"}"""
    clock = clock or time.time
    for tail in TAILS:
        sc = Scrubber.__new__(Scrubber)
        sc.__dict__.update(scrubber.__dict__)
        sc.counts = {}
        entries, shown = [], []
        for path, kind in files:
            name = os.path.basename(path)
            if name in NEVER_SEND:
                shown.append({"name": name, "size_in": 0, "size_out": 0, "note": "鍵が入っているファイルなので送りません", "sample": [], "sent": False})
                continue
            try:
                size = os.path.getsize(path)
            except OSError:
                continue                                      # 無いファイルは黙って飛ばす
            if size == 0:
                continue
            note = ""
            try:
                if kind == "json":
                    if size > JSON_MAX:
                        shown.append({"name": name, "size_in": size, "size_out": 0, "note": "大きすぎるので送りません({:.1f}MB)".format(size / 1e6), "sample": [], "sent": False})
                        continue
                    with open(path, "rb") as f:
                        out = json.dumps(sc.value(json.loads(f.read().decode("utf-8-sig"))), ensure_ascii=False, indent=1)
                else:
                    raw, cut = _read_text(path, tail)
                    out = sc.text(raw)
                    note = "終わりの {} KB だけ".format(tail // 1000) if cut else ""
            except (OSError, ValueError) as e:
                shown.append({"name": name, "size_in": size, "size_out": 0, "note": "読めませんでした({})".format(type(e).__name__), "sample": [], "sent": False})
                continue
            # ファイル名にも名前が入りうるので、名前も通す
            arc = "files/" + sc.text(name)
            entries.append((arc, out))
            shown.append({"name": sc.text(name), "size_in": size, "size_out": len(out.encode("utf-8")), "note": note,
                          "sample": [ln[:200] for ln in out.splitlines()[-SAMPLE_LINES:]], "sent": True})
        if not entries:
            return {"zip": b"", "digest": "", "files": shown, "removed": [], "zip_bytes": 0}
        removed = [{"kind": k, "count": n} for k, n in sorted(sc.counts.items(), key=lambda t: -t[1])]
        manifest = {"app": "fox-md-tracker-logs", "v": 1, "ver": version, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(clock())),
                    "files": [{"name": a, "bytes": len(t.encode("utf-8"))} for a, t in entries], "scrubbed": removed,
                    "mapping_note": "キャラ名 → キャラN、アカウントID → アカウントIDN、キャラID → キャラIDN(元の値は含まれません)"}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
            for a, t in entries:
                z.writestr(a, t)
        data = buf.getvalue()
        if len(data) <= MAX_ZIP or tail == TAILS[-1]:
            return {"zip": data, "digest": hashlib.sha256(data).hexdigest()[:16], "files": shown, "removed": removed, "zip_bytes": len(data)}
    return {"zip": b"", "digest": "", "files": [], "removed": [], "zip_bytes": 0}


def post_url(site=SITE):
    from urllib.parse import urlparse
    u = urlparse(site)
    if u.scheme != "https" or (u.hostname or "") not in ALLOWED_HOSTS:
        raise ValueError("送り先が Fox の受け口ではありません")
    return site.rstrip("/") + "/upload"


class LogSend(object):
    """プレビュー(作った zip を覚える)と送信。状態はメモリだけ。"""

    def __init__(self, make_inputs, version, log=None, opener=None, clock=None):
        self.make_inputs = make_inputs       # () -> (files, Scrubber)。呼ぶ側が lock を取って作る
        self.version = version
        self.log = log or (lambda *a: None)
        self.opener = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout, context=netutil.CTX))
        self.clock = clock or time.time
        self.last_at = 0.0
        self.sent = set()
        self.cache = None                    # {"digest", "zip"} 見せたものをそのまま送る

    def preview(self):
        files, sc = self.make_inputs()
        b = build(files, sc, self.version, self.clock)
        self.cache = {"digest": b["digest"], "zip": b["zip"], "at": self.clock()} if b["zip"] else None
        return {"digest": b["digest"], "files": b["files"], "removed": b["removed"], "zip_bytes": b["zip_bytes"], "site": SITE,
                "already": b["digest"] in self.sent, "wait": max(0, int(MIN_INTERVAL - (self.clock() - self.last_at))),
                "limit": MAX_ZIP, "never": list(NEVER_SEND)}

    def send(self, digest):
        c = self.cache
        if not c or not digest or c["digest"] != str(digest) or self.clock() - c["at"] > 1800:
            return {"ok": False, "error": "見せた内容が古いか、もうありません。もう一度「ログ送信」を押して、内容を確かめてください", "changed": True}
        if len(c["zip"]) > MAX_ZIP:
            return {"ok": False, "error": "大きすぎます"}
        if c["digest"] in self.sent:
            return {"ok": False, "error": "この内容はもう送りました(ログが増えたらまた送れます)"}
        wait = int(MIN_INTERVAL - (self.clock() - self.last_at))
        if wait > 0:
            return {"ok": False, "error": "続けて送れません。あと{}分待ってください".format((wait + 59) // 60)}
        try:
            url = post_url()
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        req = urllib.request.Request(url, c["zip"], {"content-type": "application/zip", "content-length": str(len(c["zip"])),
                                                     "x-fox-ver": self.version or "", "user-agent": "fox-md-tracker/" + (self.version or "0")}, method="POST")
        self.last_at = self.clock()
        try:
            with self.opener(req, 60) as r:
                r.read()
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8")).get("error") or ""
            except Exception:
                msg = ""
            self.log("[ログ送信] 断られました({})".format(e.code))
            return {"ok": False, "error": msg or "受け口が断りました({})".format(e.code)}
        except Exception as e:
            self.log("[ログ送信] つながりません: {}".format(type(e).__name__))
            return {"ok": False, "error": "つながりません({})".format(type(e).__name__)}
        self.sent.add(c["digest"])
        self.log("[ログ送信] {} バイトの zip を送りました".format(len(c["zip"])))
        return {"ok": True, "bytes": len(c["zip"])}


def local_identity():
    """この PC のユーザー名・PC 名(消す探し物)。"""
    users = {getpass.getuser(), os.environ.get("USERNAME", ""), os.path.basename(os.path.expanduser("~"))}
    return {u for u in users if u}, {os.environ.get("COMPUTERNAME", ""), os.environ.get("HOSTNAME", "")} - {""}
