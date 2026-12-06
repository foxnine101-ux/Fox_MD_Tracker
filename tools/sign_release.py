# -*- coding: utf-8 -*-
"""アップデートの署名(update_sign.py)を作る・押す・確かめる道具。Fox の PC で使う。

  python tools/sign_release.py keygen          … 署名の鍵を1回だけ作る(秘密の鍵はリポジトリの外に保存)。
                                                公開の鍵を update_sign.py の PUBLIC_KEYS に書き込む
  python tools/sign_release.py sign 2.60.1     … GitHub のリリース v2.60.1 の exe に署名して .sig を置く
  python tools/sign_release.py verify 2.60.1   … リリースの exe と .sig が合っているか確かめる(鍵は要らない)
  python tools/sign_release.py pubkey          … 秘密の鍵から公開の鍵を表示する

秘密の鍵の置き場所: 環境変数 FOX_SIGN_KEY_FILE か、ふだんは
  <ユーザーのフォルダ>\\.fox_md_tracker\\Fox_MD_Tracker_署名鍵.txt
  - リポジトリ・GitHub・Google Drive など同期されるフォルダには置かない(盗まれると偽物に署名できてしまう)
  - なくすと署名できなくなる(→ 利用者は配布ページから手で入れ直すことになる)。USB メモリなどに控えを1つ
  - 中身は表示しない・人に送らない
"""
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import update_sign  # noqa: E402

REPO = "foxnine101-ux/Fox_MD_Tracker"
ASSETS = ["Fox_MD_Tracker.exe", "MDTracker.exe"]   # MDTracker.exe は改名前の版のための同じもの


def key_path():
    p = os.environ.get("FOX_SIGN_KEY_FILE")
    if p:
        return os.path.abspath(p)
    return os.path.join(os.path.expanduser("~"), ".fox_md_tracker", "Fox_MD_Tracker_署名鍵.txt")


def load_secret():
    p = key_path()
    if not os.path.exists(p):
        return None
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if re.fullmatch(r"[0-9a-fA-F]{64}", line):
            return bytes.fromhex(line)
    sys.exit("署名の鍵のファイルが読めません: " + p)


def gh(*args, check=True):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode:
        sys.exit("失敗: gh %s\n%s%s" % (" ".join(args), r.stdout, r.stderr))
    return r


def cmd_keygen():
    p = key_path()
    if os.path.exists(p):
        sys.exit("もう鍵があります(作り直さない): " + p)
    try:
        inside = os.path.commonpath([os.path.abspath(p), ROOT]) == ROOT
    except ValueError:                      # Windows でドライブが違うとき
        inside = False
    if inside:
        sys.exit("鍵をリポジトリの中に置かないでください: " + p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    secret = secrets.token_bytes(32)
    pub = update_sign.public_key(secret).hex()
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("# Fox_MD_Tracker のアップデート署名の秘密の鍵。人に見せない・送らない・同期フォルダに置かない\n")
        f.write(secret.hex() + "\n")
    _add_public_key(pub)
    print("鍵を作りました: " + p)
    print("公開の鍵: " + pub + "(update_sign.py の PUBLIC_KEYS に入れました)")
    print("このファイルの控えを USB メモリなどに1つ取っておいてください(なくすと署名できなくなります)")


def _add_public_key(pub):
    path = os.path.join(ROOT, "update_sign.py")
    src = open(path, encoding="utf-8").read()
    m = re.search(r"^PUBLIC_KEYS = \[(.*?)\]", src, flags=re.M | re.S)
    if not m:
        sys.exit("update_sign.py に PUBLIC_KEYS が見つかりません")
    keys = re.findall(r'"([0-9a-f]{64})"', m.group(1))
    if pub in keys:
        return
    keys.append(pub)
    body = "PUBLIC_KEYS = [\n" + "".join('    "%s",\n' % k for k in keys) + "]"
    src = src[:m.start()] + body + src[m.end():]
    open(path, "w", encoding="utf-8", newline="").write(src)


def _download(tag, names, folder):
    for n in names:
        gh("release", "download", tag, "--repo", REPO, "-p", n, "-D", folder, "--clobber")


def cmd_sign(version):
    secret = load_secret()
    if secret is None:
        sys.exit("署名の鍵がありません(先に keygen): " + key_path())
    pub = update_sign.public_key(secret).hex()
    if pub not in update_sign.PUBLIC_KEYS:
        print("注意: この鍵の公開の鍵が update_sign.py に入っていません(アプリはこの署名を信じません)")
    v = version.lstrip("vV")
    tag = "v" + v
    tmp = tempfile.mkdtemp(prefix="foxsign_")
    try:
        names = [n for n in ASSETS if gh("release", "view", tag, "--repo", REPO, "--json", "assets",
                                           "-q", '.assets[] | select(.name == "%s") | .name' % n).stdout.strip()]
        if not names:
            sys.exit("リリース %s に exe がありません" % tag)
        _download(tag, names, tmp)
        sigs = []
        for n in names:
            exe = os.path.join(tmp, n)
            sha = update_sign.sha256_file(exe)
            text = update_sign.make_sig(secret, n, v, sha)
            ok, why = update_sign.check_sig(text, n, v, sha, keys=[pub])
            if not ok:
                sys.exit("自分で作った署名が合いません: " + why)
            sp = exe + ".sig"
            open(sp, "w", encoding="utf-8", newline="\n").write(text)
            sigs.append(sp)
            print("署名しました: %s (sha256 %s…)" % (n, sha[:12]))
        gh("release", "upload", tag, "--repo", REPO, "--clobber", *sigs)
        print("リリース %s に署名を置きました" % tag)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_verify(version):
    v = version.lstrip("vV")
    tag = "v" + v
    tmp = tempfile.mkdtemp(prefix="foxsign_")
    bad = 0
    try:
        for n in ASSETS:
            r = gh("release", "download", tag, "--repo", REPO, "-p", n, "-p", n + ".sig", "-D", tmp, "--clobber",
                   check=False)
            exe, sp = os.path.join(tmp, n), os.path.join(tmp, n + ".sig")
            if r.returncode or not os.path.exists(exe):
                continue
            if not os.path.exists(sp):
                print("× %s: 署名がありません" % n)
                bad += 1
                continue
            ok, why = update_sign.check_sig(open(sp, encoding="utf-8").read(), n, v, update_sign.sha256_file(exe))
            print(("○ %s: 署名が合っています" % n) if ok else ("× %s: %s" % (n, why)))
            bad += 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    sys.exit(1 if bad else 0)


def main():
    a = sys.argv[1:]
    if a[:1] == ["keygen"] and len(a) == 1:
        cmd_keygen()
    elif a[:1] == ["sign"] and len(a) == 2:
        cmd_sign(a[1])
    elif a[:1] == ["verify"] and len(a) == 2:
        cmd_verify(a[1])
    elif a[:1] == ["pubkey"] and len(a) == 1:
        s = load_secret()
        print(update_sign.public_key(s).hex() if s else "鍵がありません: " + key_path())
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
