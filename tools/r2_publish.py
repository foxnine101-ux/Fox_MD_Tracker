# -*- coding: utf-8 -*-
"""GitHub のリリースの exe・zip・.sig を Cloudflare の R2(バケット fox-md-releases)にも置いて、
latest.json(アプリと配布ページが見る「最新版の情報」)を書きかえる。開発者の PC(Resi)で使う。

  python tools/r2_publish.py 2.58.115            … リリース v2.58.115 を R2 に置いて latest.json を書きかえる
  python tools/r2_publish.py 2.58.115 --dry-run  … ダウンロードと確かめだけ(R2 には置かない)
  python tools/r2_publish.py 2.58.115 --dir <フォルダ>  … GitHub から取らずに、そのフォルダのファイルを使う

  - release.py が Actions の成功と署名のあとに自動で呼ぶ。作業ツリー(worktree)で公開したときは手でこれを動かす
  - 置く順番: ファイル → Worker から同じ大きさで取れるか確かめる → 最後に latest.json(途中で失敗しても利用者は壊れない)
  - 書き込みは wrangler(npx wrangler r2 object put --remote)。Cloudflare にログイン済み(wrangler login)か、
    環境変数 CLOUDFLARE_API_TOKEN(R2 の編集の権限)が要る。トークンの値は表示しない・ファイルに書かない
  - wrangler で置けるのは1ファイル 315MB まで
  - 署名(update_sign.PUBLIC_KEYS に鍵がある版)を使っているときは、.sig が無い・合わない版は置かない
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import update_sign  # noqa: E402

REPO = "foxnine101-ux/Fox_MD_Tracker"
BUCKET = "fox-md-releases"
WORKER_URL = "https://fox-md-update.foxnine101.workers.dev"
WORKER_DIR = os.path.join(ROOT, "update-worker")
EXE = "Fox_MD_Tracker.exe"
ZIP = "Fox_MD_Tracker.zip"
MAX_PUT = 315 * 1024 * 1024
TYPES = {".exe": "application/vnd.microsoft.portable-executable", ".zip": "application/zip",
         ".sig": "application/json", ".json": "application/json"}


def vtuple(v):
    return tuple(int(x) for x in str(v).lstrip("vV").split(".") if x.isdigit())


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, check=True, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    if check and r.returncode:
        raise SystemExit("失敗: %s\n%s%s" % (" ".join(cmd[:6]), r.stdout[-2000:], r.stderr[-2000:]))
    return r


def wrangler(*args):
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if not npx:
        raise SystemExit("npx が見つかりません(Node.js を入れてください)")
    return run([npx, "--yes", "wrangler@4", *args], cwd=WORKER_DIR)


def http_get(url, method="GET", timeout=60):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "Fox_MD_Tracker-release"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, dict(r.headers), (r.read() if method == "GET" else b"")


def current_latest(worker):
    try:
        st, _, body = http_get(worker + "/latest.json", timeout=20)
        return json.loads(body.decode("utf-8")) if st == 200 else None
    except Exception:
        return None


def fetch_release(version, folder):
    """GitHub のリリースから exe・zip・exe.sig を取る。返り値: (公開メモ, 公開日)"""
    tag = "v" + version
    r = run(["gh", "release", "view", tag, "--repo", REPO, "--json", "assets,body,publishedAt"])
    rel = json.loads(r.stdout)
    names = {a["name"] for a in rel.get("assets", [])}
    for n in (EXE, ZIP):
        if n not in names:
            raise SystemExit("リリース %s に %s がありません" % (tag, n))
    want = [EXE, ZIP] + ([EXE + ".sig"] if EXE + ".sig" in names else [])
    for n in want:
        run(["gh", "release", "download", tag, "--repo", REPO, "-p", n, "-D", folder, "--clobber"])
    return rel.get("body") or "", (rel.get("publishedAt") or "")[:10]


def check_files(version, folder):
    """大きさ・形・署名を確かめて、latest.json に書く値を返す"""
    exe, zp, sig = (os.path.join(folder, n) for n in (EXE, ZIP, EXE + ".sig"))
    for p in (exe, zp):
        if not os.path.isfile(p):
            raise SystemExit("ファイルがありません: " + p)
        if os.path.getsize(p) > MAX_PUT:
            raise SystemExit("%s が 315MB を超えています(wrangler で置けません)" % os.path.basename(p))
    with open(exe, "rb") as f:
        if f.read(2) != b"MZ":
            raise SystemExit("exe ではありません: " + exe)
    with open(zp, "rb") as f:
        if f.read(2) != b"PK":
            raise SystemExit("zip ではありません: " + zp)
    exe_sha, zip_sha = sha256(exe), sha256(zp)
    has_sig = os.path.isfile(sig)
    if has_sig:
        text = open(sig, encoding="utf-8").read()
        try:
            d = json.loads(text)
        except ValueError:
            raise SystemExit(".sig が JSON ではありません")
        if d.get("sha256") != exe_sha or d.get("asset") != EXE or str(d.get("version")).lstrip("vV") != version:
            raise SystemExit(".sig の中身(名前・版・SHA-256)が exe と合いません")
        if update_sign.enforced():
            good, why = update_sign.check_sig(text, EXE, version, exe_sha)
            if not good:
                raise SystemExit(".sig を確かめられません: " + why)
    elif update_sign.enforced():
        raise SystemExit("署名を使っているのに %s.sig がありません(先に python tools/sign_release.py sign %s)" % (EXE, version))
    return {"exe_size": os.path.getsize(exe), "exe_sha": exe_sha, "zip_size": os.path.getsize(zp),
            "zip_sha": zip_sha, "has_sig": has_sig}


def make_latest(version, c, notes, date):
    dl = "/dl/%s/" % version
    # page は配布ページ(GitHub のリリースのページはリポジトリを非公開にすると見られなくなるため)
    return {"format": 1, "version": version, "date": date, "notes": notes.replace("\r\n", "\n")[:2000], "page": "/",
            "asset": EXE, "url": dl + EXE, "size": c["exe_size"], "sha256": c["exe_sha"],
            "sig_url": (dl + EXE + ".sig") if c["has_sig"] else None,
            "zip": {"name": ZIP, "url": dl + ZIP, "size": c["zip_size"], "sha256": c["zip_sha"]}}


def put(key, path):
    ext = os.path.splitext(path)[1].lower()
    wrangler("r2", "object", "put", "%s/%s" % (BUCKET, key), "--file", path, "--remote",
             "--content-type", TYPES.get(ext, "application/octet-stream"))


def publish(version, folder=None, dry_run=False, force=False, worker=WORKER_URL, notes=None, date=None):
    version = version.lstrip("vV")
    tmp = None
    try:
        if folder is None:
            tmp = folder = tempfile.mkdtemp(prefix="foxr2_")
            notes0, date0 = fetch_release(version, folder)
            notes = notes if notes is not None else notes0
            date = date or date0
        c = check_files(version, folder)
        latest = make_latest(version, c, notes or "", date or datetime.date.today().isoformat())
        print("確かめました: exe %s バイト / zip %s バイト / 署名 %s" % (
            format(c["exe_size"], ","), format(c["zip_size"], ","), "あり" if c["has_sig"] else "なし"))
        cur = current_latest(worker)
        if cur and vtuple(cur.get("version", "0")) > vtuple(version) and not force:
            raise SystemExit("いまの最新版 v%s より古い版です(--force で上書き)" % cur.get("version"))
        if dry_run:
            print(json.dumps(latest, ensure_ascii=False, indent=1))
            print("--dry-run なので R2 には置きません")
            return latest
        names = [EXE, ZIP] + ([EXE + ".sig"] if c["has_sig"] else [])
        for n in names:
            put("releases/%s/%s" % (version, n), os.path.join(folder, n))
            print("R2 に置きました: releases/%s/%s" % (version, n))
        # Worker から同じ大きさで取れるか(latest.json を書きかえる前に)
        for n in names:
            want = os.path.getsize(os.path.join(folder, n))
            for i in range(5):
                try:
                    st, h, _ = http_get("%s/dl/%s/%s" % (worker, version, n), method="HEAD", timeout=30)
                    if st == 200 and int(h.get("Content-Length") or -1) == want:
                        break
                except Exception:
                    pass
                time.sleep(3)
            else:
                raise SystemExit("Worker から %s を取れません(latest.json は書きかえていません)" % n)
        lp = os.path.join(folder, "latest.json")
        with open(lp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(latest, f, ensure_ascii=False, indent=1)
        put("latest.json", lp)
        got = current_latest(worker)
        if not got or got.get("version") != version or got.get("sha256") != c["exe_sha"]:
            raise SystemExit("latest.json を置いたのに Worker の答えが v%s になりません" % version)
        print("latest.json を v%s にしました: %s/latest.json" % (version, worker))
        return latest
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("version")
    ap.add_argument("--dir", help="GitHub から取らずに、このフォルダの exe・zip・.sig を使う")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="いまの最新版より古い版でも latest.json を書きかえる")
    ap.add_argument("--worker", default=WORKER_URL)
    a = ap.parse_args()
    publish(a.version, a.dir, a.dry_run, a.force, a.worker.rstrip("/"))


if __name__ == "__main__":
    main()
