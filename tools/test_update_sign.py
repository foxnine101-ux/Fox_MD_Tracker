# -*- coding: utf-8 -*-
"""update_sign.py(アップデートの署名)の試験。  python tools/test_update_sign.py
  - RFC 8032 の見本の値と同じ答えになるか
  - 作った署名が通る / 1文字でも違えば通らない(中身・名前・版・鍵・署名)
  - cryptography が入っていれば、それとも答え合わせする(入っていなければ飛ばす)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import update_sign as us  # noqa: E402

FAIL = []


def ok(cond, name):
    print(("○ " if cond else "× ") + name)
    if not cond:
        FAIL.append(name)


# RFC 8032 7.1 の TEST 1〜3
VECTORS = [
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
     "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
]
for i, (sk, pk, msg, sig) in enumerate(VECTORS, 1):
    sk, pk, msg, sig = bytes.fromhex(sk), bytes.fromhex(pk), bytes.fromhex(msg), bytes.fromhex(sig)
    ok(us.public_key(sk) == pk, "RFC 8032 TEST %d 公開の鍵" % i)
    ok(us.sign(sk, msg) == sig, "RFC 8032 TEST %d 署名" % i)
    ok(us.verify(pk, msg, sig), "RFC 8032 TEST %d 確かめる" % i)
    ok(not us.verify(pk, msg + b"x", sig), "RFC 8032 TEST %d 中身が違えば通らない" % i)

# 署名ファイル
secret = bytes(range(32))
other = bytes(range(1, 33))
pub = us.public_key(secret).hex()
sha = "ab" * 32
text = us.make_sig(secret, "Fox_MD_Tracker.exe", "2.60.1", sha)
ok(us.check_sig(text, "Fox_MD_Tracker.exe", "2.60.1", sha, keys=[pub])[0], "署名ファイルが通る")
ok(us.check_sig(text, "Fox_MD_Tracker.exe", "v2.60.1", sha.upper(), keys=[pub])[0], "v つき・大文字の SHA でも通る")
ok(not us.check_sig(text, "Fox_MD_Tracker.exe", "2.60.1", "cd" * 32, keys=[pub])[0], "exe の中身が違えば通らない")
ok(not us.check_sig(text, "MDTracker.exe", "2.60.1", sha, keys=[pub])[0], "ファイルの名前が違えば通らない")
ok(not us.check_sig(text, "Fox_MD_Tracker.exe", "2.60.2", sha, keys=[pub])[0], "版が違えば通らない(古い本物の付けかえ)")
ok(not us.check_sig(text, "Fox_MD_Tracker.exe", "2.60.1", sha, keys=[us.public_key(other).hex()])[0], "別の鍵では通らない")
ok(not us.check_sig(text, "Fox_MD_Tracker.exe", "2.60.1", sha, keys=[])[0], "鍵が無ければ通らない")
ok(us.check_sig(text, "Fox_MD_Tracker.exe", "2.60.1", sha, keys=[us.public_key(other).hex(), pub])[0], "鍵が2つ(入れかえ中)でも通る")
d = json.loads(text)
d["version"] = "2.60.2"
ok(not us.check_sig(json.dumps(d), "Fox_MD_Tracker.exe", "2.60.2", sha, keys=[pub])[0], "署名ファイルの版だけ書きかえても通らない")
d = json.loads(text)
d["sig"] = d["sig"][:-2] + ("00" if d["sig"][-2:] != "00" else "01")
ok(not us.check_sig(json.dumps(d), "Fox_MD_Tracker.exe", "2.60.1", sha, keys=[pub])[0], "署名を1バイト変えたら通らない")
forged = us.make_sig(other, "Fox_MD_Tracker.exe", "2.60.1", sha)
ok(not us.check_sig(forged, "Fox_MD_Tracker.exe", "2.60.1", sha, keys=[pub])[0], "別の鍵で作った偽の署名は通らない")
ok(not us.check_sig("not json", "Fox_MD_Tracker.exe", "2.60.1", sha, keys=[pub])[0], "壊れたファイルは通らない")
ok(not us.verify(bytes(32), b"m", bytes(64)), "ゼロの鍵・ゼロの署名は通らない")
ok(not us.verify(bytes.fromhex(pub), b"m", bytes(32) + (us._L).to_bytes(32, "little")), "s が大きすぎる署名は通らない")

# cryptography との答え合わせ(入っているときだけ)
try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    import secrets
    for n in range(20):
        sk = secrets.token_bytes(32)
        m = secrets.token_bytes(n * 7)
        k = Ed25519PrivateKey.from_private_bytes(sk)
        theirs = k.sign(m)
        from cryptography.hazmat.primitives import serialization
        pk = k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        if us.public_key(sk) != pk or us.sign(sk, m) != theirs or not us.verify(pk, m, theirs):
            ok(False, "cryptography と答えが違う(%d 回目)" % n)
            break
        Ed25519PublicKey.from_public_bytes(pk).verify(us.sign(sk, m), m)
    else:
        ok(True, "cryptography と20回答え合わせ")
except ImportError:
    print("- cryptography が無いので答え合わせは飛ばしました")

print("\n全部 OK" if not FAIL else "\n失敗 %d 件" % len(FAIL))
sys.exit(1 if FAIL else 0)
