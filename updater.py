# -*- coding: utf-8 -*-
"""
アップデート(新しい Fox_MD_Tracker.exe を受け取って入れ替える)。

  - まず Cloudflare の Worker「fox-md-update」の最新版の情報を見に行く
      https://fox-md-update.foxnine101.workers.dev/latest.json
    つながらない・壊れた答えのときだけ、今までどおり GitHub の「リリース」を見る(公開リポジトリのあいだはログイン不要)
      https://api.github.com/repos/<リポジトリ>/releases/latest
    設定.json の「アップデート元」で上書きできる: "https://…"(Worker のアドレス)か "持ち主/リポジトリ"(GitHub だけを見る)
  - Worker には、exe の隣の「アップデート確認の番号.txt」のランダムな番号といまの版だけを送る
    (版ごとの台数を数えるため。14日で消える。PC 名・利用キーは送らない)
  - 新しい版があれば知らせる → 「アップデート」で
      1) Fox_MD_Tracker.new.exe にダウンロード
      2) 小さいバッチ(Fox_MD_Tracker_update.bat)を黒い画面なしで起動して、このアプリを終了
      3) バッチが exe を入れ替えて、新しい exe を起動する
  - 入れ替える前に「署名」(update_sign.py)を確かめる。アプリに公開の鍵が入っている版では、
    リリースに <exe の名前>.sig が無い・合わないときは入れ替えない(偽物の exe を入れないため)
  - exe で動いているとき(PyInstaller)だけ使える。python で直接動かしているときは確認だけ。
"""
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import netutil
import update_sign

DEFAULT_REPO = "foxnine101-ux/Fox_MD_Tracker"
GITHUB_API = "https://api.github.com"
DEFAULT_UPDATE_URL = "https://fox-md-update.foxnine101.workers.dev"   # Cloudflare の Worker(update-worker/)
ID_FILE = "アップデート確認の番号.txt"   # 台数を数えるためのランダムな番号(exe の隣)
INFO_MAX = 256 * 1024         # latest.json の大きさの上限
ASSET_NAME = "Fox_MD_Tracker.exe"
ASSET_OLD = "MDTracker.exe"   # 改名前の名前(古い版のリリース用)
CHECK_EVERY = 6 * 3600
SIG_MAX = 64 * 1024           # 署名ファイルの大きさの上限(ふつうは 400 バイトくらい)


def vtuple(v):
    """"v2.1.0" → (2, 1, 0)"""
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4]) or (0,)


def _same_exe(pid, exe):
    """pid のプロセスが同じ exe ファイルかどうか(Windows)。わからなければ False。"""
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wintypes.DWORD(1024)
            if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return False
            return os.path.normcase(os.path.abspath(buf.value)) == os.path.normcase(os.path.abspath(exe))
        finally:
            k.CloseHandle(h)
    except Exception:
        return False


def _clean_env():
    """新しい exe を起動するための環境変数。
    1つにまとめた exe(PyInstaller)は、自分の子に「展開先フォルダ」などを環境変数で伝えている。
    それを持ったまま新しい exe を起動すると、古い版の(もう消える)フォルダを使おうとして起動できない。"""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith("_PYI_") and k.upper() != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


class Updater(object):
    def __init__(self, version, source=None, folder=None, log=print, on_found=None, count=True):
        """source: 設定.json の「アップデート元」。
        なし → Worker(DEFAULT_UPDATE_URL)を先に、だめなら GitHub(DEFAULT_REPO)
        "https://…" → その Worker を先に、だめなら GitHub(DEFAULT_REPO)
        "持ち主/リポジトリ" → その GitHub のリリースだけ(フォークなど。Worker は見ない)"""
        self.version = version
        src = (source or "").strip()
        if re.match(r"(?i)https?://", src):
            self.base, self.repo = src.rstrip("/"), DEFAULT_REPO
        elif src:
            self.base, self.repo = None, src.strip("/")
        else:
            self.base, self.repo = DEFAULT_UPDATE_URL, DEFAULT_REPO
        self.count = count
        self._cid = None
        self.source = ""            # いちばん最近の確認がどこから取れたか(cloudflare / github)
        self.folder = folder or os.path.dirname(os.path.abspath(sys.executable))
        self.log = log
        self.on_found = on_found or (lambda info: None)
        self.latest = None          # {"version", "url", "size", "notes", "page"}
        self.state = "idle"         # idle / checking / none / available / downloading / ready / error
        self.error = ""
        self.progress = 0
        self.last_check = 0
        self.lock = threading.Lock()

    def cleanup(self):
        """前回のアップデートの残り(.new.exe / _update.bat)を片付ける。"""
        for n in ("Fox_MD_Tracker.new.exe", "MDTracker.new.exe", "MDTracker_update.bat"):
            p = os.path.join(self.folder, n)
            try:
                if os.path.exists(p):
                    os.remove(p)
                    self.log("[アップデート] 前回の残りを片付けました: " + n)
            except OSError:
                pass

    @staticmethod
    def frozen():
        return bool(getattr(sys, "frozen", False)) and os.name == "nt"

    def status(self):
        return {"current": self.version, "state": self.state, "error": self.error, "progress": self.progress,
                "latest": self.latest, "can_install": self.frozen(), "repo": self.repo,
                "base": self.base, "source": self.source}

    def client_id(self):
        """台数を数えるためのランダムな番号(32文字)。exe の隣に保存して使い回す。書けなければこの起動のあいだだけ"""
        if self._cid:
            return self._cid
        p = os.path.join(self.folder, ID_FILE)
        try:
            with open(p, encoding="utf-8") as f:
                v = f.read().strip().lower()
            if re.fullmatch(r"[0-9a-f]{32}", v):
                self._cid = v
                return v
        except OSError:
            pass
        v = secrets.token_hex(16)
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(v + "\n")
        except OSError:
            pass
        self._cid = v
        return v

    def _get_json(self, url, timeout=15, headers=None):
        h = {"User-Agent": "Fox_MD_Tracker/" + self.version}
        h.update(headers or {})
        req = urllib.request.Request(url, headers=h)
        with urllib.request.urlopen(req, timeout=timeout, context=netutil.CTX) as r:
            raw = r.read(INFO_MAX + 1)
        if len(raw) > INFO_MAX:
            raise ValueError("答えが大きすぎます")
        return json.loads(raw.decode("utf-8"))

    def _from_worker(self):
        """Worker の /latest.json。形がおかしければ ValueError(→ GitHub を見る)"""
        q = {"v": self.version}
        if self.count:
            q["id"] = self.client_id()
        base = self.base + "/"
        d = self._get_json(urllib.parse.urljoin(base, "latest.json") + "?" + urllib.parse.urlencode(q))
        if not isinstance(d, dict) or not d.get("version") or not d.get("url"):
            raise ValueError("最新版の情報の形が違います")

        def absu(u):
            if not u:
                return None
            u = urllib.parse.urljoin(base, str(u))
            if not re.match(r"(?i)https?://", u):
                raise ValueError("アドレスの形が違います")
            return u
        sha = str(d.get("sha256") or "").lower()
        return {"version": str(d["version"]).lstrip("vV"), "notes": str(d.get("notes") or "")[:2000],
                "page": d.get("page"), "url": absu(d.get("url")), "size": d.get("size"),
                "asset": d.get("asset") or ASSET_NAME, "sig_url": absu(d.get("sig_url")),
                "sha256": sha if re.fullmatch(r"[0-9a-f]{64}", sha) else None, "source": "cloudflare"}

    def _from_github(self):
        rel = self._get_json("{}/repos/{}/releases/latest".format(GITHUB_API, self.repo),
                             headers={"Accept": "application/vnd.github+json"})
        ver = rel.get("tag_name") or rel.get("name") or ""
        assets = rel.get("assets", [])
        asset = next((a for a in assets if a.get("name") == ASSET_NAME), None) or \
            next((a for a in assets if a.get("name") == ASSET_OLD), None)
        sig = asset and next((a for a in assets if a.get("name") == asset.get("name") + ".sig"), None)
        return {"version": ver.lstrip("vV"), "notes": (rel.get("body") or "")[:2000],
                "page": rel.get("html_url"), "url": asset and asset.get("browser_download_url"),
                "size": asset and asset.get("size"), "asset": asset and asset.get("name"),
                "sig_url": sig and sig.get("browser_download_url"), "sha256": None, "source": "github"}

    @staticmethod
    def _why(e):
        if isinstance(e, urllib.error.HTTPError):
            return "HTTP {}".format(e.code)
        return str(getattr(e, "reason", None) or e)[:200]

    def fetch_latest(self):
        """最新版の情報。Worker → (だめなら)GitHub の順。どちらもだめなら例外(最後の例外)"""
        errs = []
        if self.base:
            try:
                return self._from_worker()
            except Exception as e:
                errs.append(e)
                self.log("[アップデート] Cloudflare で確認できなかったので GitHub を見ます({})".format(self._why(e)))
        try:
            return self._from_github()
        except Exception as e:
            errs.append(e)
        if all(isinstance(e, urllib.error.HTTPError) and e.code == 404 for e in errs):
            raise errs[-1]
        raise RuntimeError(" / ".join(self._why(e) for e in errs))

    # ---------------- 確認 ----------------
    def check(self):
        with self.lock:
            if self.state in ("downloading", "ready"):
                return self.status()
            self.state, self.error = "checking", ""
        try:
            info = self.fetch_latest()
            self.source = info.get("source") or ""
            self.last_check = time.time()
            newer = vtuple(info["version"]) > vtuple(self.version) and info["url"]
            if newer and update_sign.enforced() and not info["sig_url"]:
                # 署名の無い版は知らせない(リリース直後で署名がまだ置かれていないこともある → 次の確認で見る)
                if self.latest is None or self.latest.get("version") != info["version"]:
                    self.log("[アップデート] v{} は署名がまだ無いので、置かれるまで待ちます".format(info["version"]))
                self.latest, self.state = info, "none"
            elif newer:
                was = self.latest and self.latest.get("version")
                self.latest, self.state = info, "available"
                if was != info["version"]:
                    self.log("[アップデート] 新しい版があります: v{} (いまは v{})".format(info["version"], self.version))
                    self.on_found(info)
            else:
                self.latest, self.state = info, "none"
        except urllib.error.HTTPError as e:
            self.state = "error"
            self.error = "まだ公開された版がありません" if e.code == 404 else "確認できませんでした (HTTP {})".format(e.code)
        except Exception as e:
            self.state, self.error = "error", "確認できませんでした: {}".format(e)
        return self.status()

    def start_background(self, stop_event):
        def loop():
            time.sleep(20)                       # 起動直後は少し待つ
            while not stop_event.is_set():
                self.check()
                if stop_event.wait(CHECK_EVERY):
                    break
        threading.Thread(target=loop, daemon=True).start()

    # ---------------- 入れ替え ----------------
    def download_and_install(self, quit_app):
        """ダウンロード → 入れ替え用バッチを起動 → quit_app() でこのアプリを終える。"""
        if not self.frozen():
            self.state, self.error = "error", "exe で動かしているときだけアップデートできます"
            return self.status()
        if not (self.latest and self.latest.get("url")):
            self.check()
            if self.state != "available":
                return self.status()
        with self.lock:
            if self.state in ("downloading", "ready"):
                return self.status()
            self.state, self.progress, self.error = "downloading", 0, ""
        threading.Thread(target=self._install, args=(quit_app,), daemon=True).start()
        return self.status()

    def _check_signature(self, path):
        """ダウンロードした exe の署名を確かめる。合わなければ ValueError(呼び出し元が exe を消す)。
        公開の鍵が入っていない版(署名を使い始める前)は、今までどおり確かめない。"""
        if not update_sign.enforced():
            return
        sig_url = self.latest.get("sig_url")
        if not sig_url:
            raise ValueError("署名ファイルが無いので入れ替えません")
        req = urllib.request.Request(sig_url, headers={"User-Agent": "Fox_MD_Tracker/" + self.version})
        with urllib.request.urlopen(req, timeout=30, context=netutil.CTX) as r:
            raw = r.read(SIG_MAX + 1)
        if len(raw) > SIG_MAX:
            raise ValueError("署名ファイルが大きすぎます")
        ok, why = update_sign.check_sig(raw.decode("utf-8", "replace"), self.latest.get("asset") or "",
                                        self.latest.get("version") or "", update_sign.sha256_file(path))
        if not ok:
            raise ValueError("署名を確かめられませんでした({})".format(why))
        self.log("[アップデート] 署名を確かめました(本物の exe です)")

    def fetch_exe(self, new):
        """self.latest の exe を new にダウンロードして、大きさ・MZ・(あれば)SHA-256 を確かめる。合わなければ ValueError"""
        req = urllib.request.Request(self.latest["url"], headers={"User-Agent": "Fox_MD_Tracker/" + self.version})
        h = hashlib.sha256()
        with urllib.request.urlopen(req, timeout=60, context=netutil.CTX) as r, open(new, "wb") as f:
            total = int(r.headers.get("Content-Length") or self.latest.get("size") or 0)
            got = 0
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if total:
                    self.progress = int(got * 100 / total)
        size = os.path.getsize(new)
        if size < 1000000 or (self.latest.get("size") and size != self.latest["size"]):
            raise ValueError("ダウンロードが途中で切れたみたい({}バイト)".format(size))
        with open(new, "rb") as f:
            if f.read(2) != b"MZ":
                raise ValueError("exe ではないファイルでした")
        if self.latest.get("sha256") and h.hexdigest() != self.latest["sha256"]:
            raise ValueError("ダウンロードした exe の中身が最新版の情報と合いません(SHA-256)")
        return size

    def fetch_exe_any(self, new):
        """fetch_exe。Worker で確かめたあとに Worker が止まった・ファイルが無いときは、同じ版が GitHub にあればそちらから"""
        try:
            return self.fetch_exe(new)
        except Exception as e:
            if self.latest.get("source") != "cloudflare":
                raise
            self.log("[アップデート] Cloudflare からダウンロードできなかったので GitHub を試します({})".format(self._why(e)))
            try:
                gh = self._from_github()
            except Exception:
                raise e
            if gh.get("version") != self.latest.get("version") or not gh.get("url"):
                raise e
            self.latest, self.progress = gh, 0
            return self.fetch_exe(new)

    def _install(self, quit_app):
        exe = os.path.abspath(sys.executable)
        new = os.path.join(self.folder, "Fox_MD_Tracker.new.exe")
        try:
            self.fetch_exe_any(new)
            self._check_signature(new)
            bat = os.path.join(self.folder, "Fox_MD_Tracker_update.bat")
            log = os.path.join(self.folder, "アップデートログ.txt")
            pids = [os.getpid()]
            try:
                pp = os.getppid()          # exe(1つにまとめた形)は「親+子」の2つで動いている
                if pp and pp != os.getpid() and _same_exe(pp, exe):
                    pids.append(pp)        # 親も同じ exe のときだけ待つ(エクスプローラー等は絶対に止めない)
            except Exception:
                pass
            # 黒い画面なしで動くので timeout は使えない → ping で1秒ずつ待つ
            sleep1 = "ping -n 2 127.0.0.1 > nul"
            lines = ["@echo off",
                     "rem Fox_MD_Tracker のアップデート(自動で作られて、終わったら消えます)",
                     'echo %date% %time% アップデート開始 >> "{}"'.format(log)]
            for pid in pids:
                lines += ["set n=0",
                          ":wait{}".format(pid),
                          'tasklist /FI "PID eq {0}" 2> nul | find " {0} " > nul || goto gone{0}'.format(pid),
                          "set /a n+=1",
                          'if %n% geq 25 (echo 終わらないので止めます {0} >> "{1}" & taskkill /F /PID {0} >> "{1}" 2>&1 & goto gone{0})'.format(pid, log),
                          sleep1,
                          "goto wait{}".format(pid),
                          ":gone{}".format(pid)]
            lines += ["set n=0",
                      ":retry",
                      'move /y "{}" "{}" >> "{}" 2>&1 && goto moved'.format(new, exe, log),
                      "set /a n+=1",
                      'if %n% geq 30 (echo 入れ替えできませんでした >> "{}" & goto start)'.format(log),
                      sleep1,
                      "goto retry",
                      ":moved",
                      'echo 入れ替えました >> "{}"'.format(log),
                      ":start",
                      'start "" "{}"'.format(exe),
                      'del "%~f0"',
                      ""]
            with open(bat, "w", encoding="cp932", errors="replace") as f:
                f.write("\r\n".join(lines))
            self.state, self.progress = "ready", 100
            self.log("[アップデート] v{} をダウンロードしました。入れ替えて起動し直します".format(self.latest["version"]))
            # 黒い画面を出さない / 別グループにする。
            # DETACHED_PROCESS だと cmd に画面が無く、中で動く ping や tasklist が毎回黒い画面を出してしまう
            flags = 0x08000000 | 0x00000200
            subprocess.Popen(["cmd", "/c", bat], cwd=self.folder, creationflags=flags, close_fds=True,
                             env=_clean_env())
            time.sleep(0.5)
            # 終わりきらないことがあるので、少し待っても残っていたら強制的に終える
            # (daemon にしないと、ふつうに終われたときも8秒待ってしまう)
            t = threading.Timer(8, lambda: os._exit(0))
            t.daemon = True
            t.start()
            try:
                quit_app()
            except Exception:
                pass
        except Exception as e:
            self.state, self.error = "error", "アップデートできませんでした: {}".format(e)
            self.log("[アップデート] " + self.error)
            try:
                os.remove(new)
            except OSError:
                pass
