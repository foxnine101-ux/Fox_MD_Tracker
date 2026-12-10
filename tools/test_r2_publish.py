# -*- coding: utf-8 -*-
"""tools/r2_publish.py の確かめ部分の試験(Cloudflare には何も置かない)。  python tools/test_r2_publish.py
  - 署名なし(いまの状態)で latest.json が作れる・URL は /dl/<版>/…
  - .sig の SHA-256・名前・版が exe と合わなければ置かない
  - 署名を使っているとき(PUBLIC_KEYS あり)は、.sig が無い・鍵が違う版は置かない。正しい .sig なら sig_url が入る
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import update_sign  # noqa: E402
import r2_publish as rp  # noqa: E402

FAIL = []


def ok(cond, name):
    print(("○ " if cond else "× ") + name)
    if not cond:
        FAIL.append(name)


def rejects(fn):
    try:
        fn()
        return False
    except SystemExit:
        return True


V = "2.99.1"
tmp = tempfile.mkdtemp(prefix="foxr2test_")
keys0 = list(update_sign.PUBLIC_KEYS)
try:
    exe, zp, sig = (os.path.join(tmp, n) for n in (rp.EXE, rp.ZIP, rp.EXE + ".sig"))
    open(exe, "wb").write(b"MZ" + os.urandom(5000))
    open(zp, "wb").write(b"PK" + os.urandom(3000))
    sha = rp.sha256(exe)

    update_sign.PUBLIC_KEYS[:] = []
    c = rp.check_files(V, tmp)
    j = rp.make_latest(V, c, "・メモ\r\n  - a", "2026-12-10")
    ok(c["exe_sha"] == sha and c["exe_size"] == 5002 and not c["has_sig"], "署名なしで確かめられる")
    ok(j["url"] == "/dl/2.99.1/Fox_MD_Tracker.exe" and j["zip"]["url"] == "/dl/2.99.1/Fox_MD_Tracker.zip", "URL は /dl/<版>/…")
    ok(j["sig_url"] is None and j["sha256"] == sha and j["zip"]["size"] == 3002, "sig_url なし・SHA-256 と大きさ")
    ok("\r" not in j["notes"] and j["page"] == "/", "改行をそろえる・page は配布ページ")

    secret = bytes(range(32))
    pub = update_sign.public_key(secret).hex()
    open(sig, "w", encoding="utf-8").write(update_sign.make_sig(secret, rp.EXE, V, "0" * 64))
    ok(rejects(lambda: rp.check_files(V, tmp)), ".sig の SHA-256 が exe と違えば置かない")
    open(sig, "w", encoding="utf-8").write(update_sign.make_sig(secret, rp.EXE, "2.99.0", sha))
    ok(rejects(lambda: rp.check_files(V, tmp)), ".sig の版が違えば置かない")
    open(sig, "w", encoding="utf-8").write(update_sign.make_sig(secret, rp.EXE, V, sha))
    c = rp.check_files(V, tmp)
    ok(c["has_sig"] and rp.make_latest(V, c, "", "d")["sig_url"] == "/dl/2.99.1/Fox_MD_Tracker.exe.sig", "合う .sig なら sig_url が入る")

    update_sign.PUBLIC_KEYS[:] = [pub]
    ok(not rejects(lambda: rp.check_files(V, tmp)), "署名を使っているとき、正しい .sig なら置ける")
    update_sign.PUBLIC_KEYS[:] = [update_sign.public_key(bytes(32)).hex()]
    ok(rejects(lambda: rp.check_files(V, tmp)), "署名を使っているとき、鍵が違えば置かない")
    update_sign.PUBLIC_KEYS[:] = [pub]
    os.remove(sig)
    ok(rejects(lambda: rp.check_files(V, tmp)), "署名を使っているとき、.sig が無ければ置かない")
    update_sign.PUBLIC_KEYS[:] = []

    open(zp, "wb").write(b"XX")
    ok(rejects(lambda: rp.check_files(V, tmp)), "zip でないものは置かない")
    ok(rp.vtuple("v2.58.114") > rp.vtuple("2.58.99"), "版の比べ方")
finally:
    update_sign.PUBLIC_KEYS[:] = keys0
    shutil.rmtree(tmp, ignore_errors=True)

print("\n失敗 %d 件" % len(FAIL) if FAIL else "\n全部 OK")
sys.exit(1 if FAIL else 0)
