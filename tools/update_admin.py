# -*- coding: utf-8 -*-
"""Worker「fox-md-update」の管理(開発者の PC で使う)。

  python tools/update_admin.py versions    … 直近14日に確認しに来た版ごとの台数を表示する
  python tools/update_admin.py set-token   … 管理用トークンを作り直して、この PC に保存し Worker のシークレットに入れる

管理用トークンの置き場所: 環境変数 FOX_UPDATE_ADMIN_FILE か、ふだんは
  <ユーザーのフォルダ>\\.fox_md_tracker\\fox-md-update_管理トークン.txt
  - リポジトリ・GitHub・Google Drive など同期されるフォルダには置かない。中身は表示しない・人に送らない
  - なくしたら set-token で作り直せばよい(前のトークンは使えなくなる)
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKER_URL = "https://fox-md-update.foxnine101.workers.dev"


def token_path():
    p = os.environ.get("FOX_UPDATE_ADMIN_FILE")
    if p:
        return os.path.abspath(p)
    return os.path.join(os.path.expanduser("~"), ".fox_md_tracker", "fox-md-update_管理トークン.txt")


def load_token():
    p = token_path()
    if not os.path.exists(p):
        sys.exit("管理用トークンがありません(先に python tools/update_admin.py set-token): " + p)
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    sys.exit("管理用トークンのファイルが読めません: " + p)


def cmd_set_token():
    p = token_path()
    try:
        inside = os.path.commonpath([os.path.abspath(p), ROOT]) == ROOT
    except ValueError:
        inside = False
    if inside:
        sys.exit("トークンをリポジトリの中に置かないでください: " + p)
    tok = secrets.token_urlsafe(32)
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    r = subprocess.run([npx, "--yes", "wrangler@4", "secret", "put", "ADMIN_TOKEN"], input=tok,
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       cwd=os.path.join(ROOT, "update-worker"))
    if r.returncode:
        sys.exit("Worker にシークレットを入れられませんでした:\n" + (r.stderr or r.stdout)[-1500:].replace(tok, "***"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write("# Worker fox-md-update の管理用トークン(/admin/versions 用)。人に見せない・送らない・同期フォルダに置かない\n")
        f.write(tok + "\n")
    print("管理用トークンを作り直して Worker に入れました。保存先: " + p)


def cmd_versions():
    req = urllib.request.Request(WORKER_URL + "/admin/versions",
                                 headers={"Authorization": "Bearer " + load_token(), "User-Agent": "Fox_MD_Tracker-admin"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        sys.exit("見られませんでした (HTTP %d)" % e.code)
    print("直近%d日に確認しに来た台数: %d 台" % (d["days"], d["total"]))
    for v, n in d["versions"].items():
        print("  v%-12s %4d 台" % (v, n))
    if d.get("last_seen_by_day"):
        print("最後に来た日ごと:")
        for day, n in d["last_seen_by_day"].items():
            print("  %s %4d 台" % (day, n))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "versions":
        cmd_versions()
    elif cmd == "set-token":
        cmd_set_token()
    else:
        sys.exit(__doc__)
