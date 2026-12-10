# -*- coding: utf-8 -*-
"""updater.py(自動アップデート)の試験。この PC の中だけで動く(偽の Worker と偽の GitHub を立てる)。
    python tools/test_updater.py
  - Worker が答えれば Worker を使う(GitHub は見ない)・ランダムな番号と版だけを送る
  - Worker がつながらない / 壊れた答え / 404 → GitHub を使う
  - GitHub がつながらなくても Worker で確認・ダウンロードできる
  - 「アップデート元」が GitHub のリポジトリなら Worker を見ない。URL ならその Worker
  - ダウンロードの大きさ・MZ・SHA-256 の確かめ・Worker で落としそこねたら同じ版を GitHub から
"""
import hashlib
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import updater  # noqa: E402
import update_sign  # noqa: E402

FAIL = []


def ok(cond, name):
    print(("○ " if cond else "× ") + name)
    if not cond:
        FAIL.append(name)


EXE = b"MZ" + b"\0" * 1_200_000            # 本物らしい大きさの偽 exe
SHA = hashlib.sha256(EXE).hexdigest()


class Fake(object):
    """1つのポートで、Worker と GitHub のふりをする。mode を切りかえて壊す"""
    def __init__(self):
        self.hits = []
        self.worker = "ok"       # ok / 404 / garbage / nodl
        self.github = "ok"       # ok / 404 / 500
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                fake.hits.append((u.path, dict(urllib.parse.parse_qsl(u.query)), dict(self.headers)))
                if u.path == "/w/latest.json":
                    if fake.worker == "404":
                        return self.send(404, b'{"error":"x"}')
                    if fake.worker == "garbage":
                        return self.send(200, b"<html>oops</html>", "text/html")
                    return self.send(200, json.dumps({
                        "version": "2.60.0", "notes": "w", "asset": "Fox_MD_Tracker.exe",
                        "url": "/w/dl/2.60.0/Fox_MD_Tracker.exe", "size": len(EXE), "sha256": fake.sha or SHA,
                        "sig_url": "/w/dl/2.60.0/Fox_MD_Tracker.exe.sig" if fake.sig else None}).encode())
                if u.path in ("/w/dl/2.60.0/Fox_MD_Tracker.exe.sig", "/gh/dl/Fox_MD_Tracker.exe.sig") and fake.sig:
                    return self.send(200, fake.sig.encode(), "application/json")
                if u.path == "/w/dl/2.60.0/Fox_MD_Tracker.exe":
                    if fake.worker == "nodl":
                        return self.send(404, b"not found", "text/plain")
                    return self.send(200, EXE, "application/octet-stream")
                if u.path == "/gh/repos/foxnine101-ux/Fox_MD_Tracker/releases/latest" or \
                        u.path == "/gh/repos/someone/fork/releases/latest":
                    if fake.github == "404":
                        return self.send(404, b'{"message":"Not Found"}')
                    if fake.github == "500":
                        return self.send(500, b"{}")
                    base = "http://127.0.0.1:%d" % fake.port
                    assets = [{"name": "Fox_MD_Tracker.exe", "size": len(EXE),
                               "browser_download_url": base + "/gh/dl/Fox_MD_Tracker.exe"}]
                    if fake.sig:
                        assets.append({"name": "Fox_MD_Tracker.exe.sig", "size": len(fake.sig),
                                       "browser_download_url": base + "/gh/dl/Fox_MD_Tracker.exe.sig"})
                    return self.send(200, json.dumps({
                        "tag_name": "v2.60.0", "body": "g", "html_url": base + "/page", "assets": assets}).encode())
                if u.path == "/gh/dl/Fox_MD_Tracker.exe":
                    return self.send(200, EXE, "application/octet-stream")
                self.send(404, b"nf", "text/plain")

        self.sha = None
        self.sig = None          # 置く .sig の中身(None なら置かない)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def paths(self):
        return [h[0] for h in self.hits]


def closed_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


F = Fake()
BASE = "http://127.0.0.1:%d" % F.port
DEAD = "http://127.0.0.1:%d" % closed_port()
updater.GITHUB_API = BASE + "/gh"
tmp = tempfile.mkdtemp(prefix="foxupd_")
logs = []


def U(source=None, version="2.58.114", count=True):
    u = updater.Updater(version, source, tmp, log=logs.append, count=count)
    if source is None:            # 既定の Worker のかわりに偽の Worker
        u.base = BASE + "/w"
    return u


KEYS0 = list(update_sign.PUBLIC_KEYS)
update_sign.PUBLIC_KEYS[:] = []          # 1)〜7) は署名を使わないときの動き
try:
    # 既定の設定
    d = updater.Updater("2.58.114", None, tmp, log=logs.append)
    ok(d.base == updater.DEFAULT_UPDATE_URL and d.repo == updater.DEFAULT_REPO, "既定は Worker が先・GitHub は本家")
    ok(updater.DEFAULT_UPDATE_URL == "https://fox-md-update.foxnine101.workers.dev", "Worker のアドレス")

    # 1) Worker が答える
    F.hits.clear()
    u = U()
    st = u.check()
    ok(st["state"] == "available" and st["source"] == "cloudflare", "Worker が答えれば Worker を使う")
    ok(not any(p.startswith("/gh/") for p in F.paths()), "そのとき GitHub は見ない")
    q = F.hits[0][1]
    ok(set(q) == {"id", "v"} and q["v"] == "2.58.114" and len(q["id"]) == 32, "送るのはランダムな番号と版だけ")
    ok(st["latest"]["url"] == BASE + "/w/dl/2.60.0/Fox_MD_Tracker.exe", "相対の URL を Worker のアドレスで補う")
    idf = os.path.join(tmp, updater.ID_FILE)
    ok(os.path.exists(idf) and open(idf, encoding="utf-8").read().strip() == q["id"], "番号を exe の隣に保存")
    F.hits.clear()
    U().check()
    ok(F.hits[0][1]["id"] == q["id"], "次の起動でも同じ番号を使う")
    F.hits.clear()
    U(count=False).check()
    ok("id" not in F.hits[0][1], "count=False なら番号を送らない")

    # 2) GitHub がつながらなくても Worker で更新できる
    updater.GITHUB_API = DEAD + "/gh"
    u = U()
    st = u.check()
    ok(st["state"] == "available" and st["source"] == "cloudflare", "GitHub がつながらなくても Worker で確認できる")
    new = os.path.join(tmp, "new.exe")
    ok(u.fetch_exe_any(new) == len(EXE) and open(new, "rb").read(2) == b"MZ", "GitHub がつながらなくても Worker からダウンロードできる")
    F.sha = "0" * 64
    u = U()
    u.check()
    try:
        u.fetch_exe_any(new)
        ok(False, "SHA-256 が合わなければ入れ替えない")
    except ValueError as e:
        ok("SHA-256" in str(e), "SHA-256 が合わなければ入れ替えない")
    F.sha = None
    updater.GITHUB_API = BASE + "/gh"

    # 3) Worker がつながらない・壊れている → GitHub
    for mode, label in (("dead", "つながらない"), ("404", "404 を返す"), ("garbage", "壊れた答えを返す")):
        F.hits.clear()
        logs.clear()
        u = U()
        if mode == "dead":
            u.base = DEAD
        else:
            F.worker = mode
        st = u.check()
        ok(st["state"] == "available" and st["source"] == "github" and st["latest"]["version"] == "2.60.0",
           "Worker が%sときは GitHub で確認できる" % label)
        ok(any("GitHub を見ます" in x for x in logs), "  (動作ログに GitHub を見たと出す)")
        F.worker = "ok"
    u = U()
    u.base = DEAD
    u.check()
    ok(u.fetch_exe_any(new) == len(EXE) and u.latest["source"] == "github", "Worker がつながらなくても GitHub からダウンロードできる")

    # 4) 確認は Worker、ダウンロードのときに Worker のファイルが無い → 同じ版を GitHub から
    u = U()
    u.check()
    F.worker = "nodl"
    logs.clear()
    ok(u.fetch_exe_any(new) == len(EXE) and u.latest["source"] == "github", "Worker で落とせなければ同じ版を GitHub から")
    F.worker = "ok"

    # 5) どちらもだめ
    updater.GITHUB_API = DEAD + "/gh"
    u = U()
    u.base = DEAD
    st = u.check()
    ok(st["state"] == "error" and "確認できませんでした" in st["error"], "どちらもつながらなければエラー")
    updater.GITHUB_API = BASE + "/gh"
    F.worker, F.github = "404", "404"
    st = U().check()
    ok(st["state"] == "error" and st["error"] == "まだ公開された版がありません", "どちらも 404 なら「まだ公開された版がありません」")
    F.worker, F.github = "ok", "ok"

    # 6) 「アップデート元」で上書き
    F.hits.clear()
    u = U("someone/fork")
    st = u.check()
    ok(u.base is None and st["source"] == "github" and not any(p.startswith("/w/") for p in F.paths()),
       "「アップデート元」がリポジトリなら GitHub だけ")
    F.hits.clear()
    u = U(BASE + "/w/")
    st = u.check()
    ok(u.base == BASE + "/w" and st["source"] == "cloudflare", "「アップデート元」が URL ならその Worker")

    # 7) 同じ版なら知らせない
    st = U(version="2.60.0").check()
    ok(st["state"] == "none", "同じ版なら知らせない")

    # 8) 署名を使うとき(PUBLIC_KEYS あり)
    sk = bytes(range(32))
    update_sign.PUBLIC_KEYS[:] = [update_sign.public_key(sk).hex()]
    st = U().check()
    ok(st["state"] == "none", "署名を使うとき、.sig の無い版は知らせない")
    F.sig = update_sign.make_sig(sk, "Fox_MD_Tracker.exe", "2.60.0", SHA)
    u = U()
    st = u.check()
    ok(st["state"] == "available" and st["latest"]["sig_url"] == BASE + "/w/dl/2.60.0/Fox_MD_Tracker.exe.sig",
       "署名を使うとき、Worker の .sig を見つける")
    u.fetch_exe_any(new)
    try:
        u._check_signature(new)
        ok(True, "Worker の .sig で本物と確かめられる")
    except ValueError as e:
        ok(False, "Worker の .sig で本物と確かめられる(%s)" % e)
    u = U()
    u.base = DEAD
    st = u.check()
    u.fetch_exe_any(new)
    try:
        u._check_signature(new)
        ok(st["source"] == "github", "Worker がつながらなくても GitHub の .sig で確かめられる")
    except ValueError as e:
        ok(False, "Worker がつながらなくても GitHub の .sig で確かめられる(%s)" % e)
    F.sig = update_sign.make_sig(bytes(32), "Fox_MD_Tracker.exe", "2.60.0", SHA)   # 別の鍵
    u = U()
    u.check()
    u.fetch_exe_any(new)
    try:
        u._check_signature(new)
        ok(False, "別の鍵の署名なら入れ替えない")
    except ValueError:
        ok(True, "別の鍵の署名なら入れ替えない")
    F.sig = None
finally:
    update_sign.PUBLIC_KEYS[:] = KEYS0
    F.srv.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)

print("\n失敗 %d 件" % len(FAIL) if FAIL else "\n全部 OK")
sys.exit(1 if FAIL else 0)
