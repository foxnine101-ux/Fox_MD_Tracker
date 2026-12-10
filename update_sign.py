# -*- coding: utf-8 -*-
"""
アップデートの「署名」(届いた exe が本当に Fox が出したものか確かめる)。

たとえ: 宅配の箱に、Fox だけが持っているハンコ(秘密の鍵)を押しておく。
アプリには、そのハンコの形(公開の鍵)だけを入れておき、届いた箱のハンコが合うかを見る。
GitHub が乗っ取られても、ハンコ(秘密の鍵)は Fox の PC にしか無いので、偽物の exe には正しいハンコを押せない。

  - 方式は Ed25519(RFC 8032)。標準ライブラリだけで書いた小さな実装(外の部品を足さない)
  - 署名するのは「どの名前のファイルか・どの版か・中身の SHA-256」の3つ
      → 古い本物の exe を新しい版のふりをさせる(版の付けかえ)のも見破れる
  - 署名ファイルは exe と同じリリースに「<exe の名前>.sig」で置く(中身は JSON)
  - 署名を作るのは tools/sign_release.py(Fox の PC で。秘密の鍵はリポジトリにも GitHub にも置かない)

PUBLIC_KEYS が空のあいだは「確かめない」(今までと同じ動き)。鍵を作ったら tools/sign_release.py keygen が
ここに公開の鍵を書き込む。そのあとに出した版からは、署名が合わない exe には入れ替えない。
"""
import hashlib
import json

# アプリが信じる「ハンコの形」(公開の鍵・16進64文字)。鍵を作り直すときは、新しい鍵を足して1回出してから古い鍵を外す
PUBLIC_KEYS = [
    "5c7cbdbccfe8a9087b13c7af45e0859cdee1d84ba3012875140281d36c1be4b8",
]

FORMAT = 1
_LABEL = "Fox_MD_Tracker update signature v1"


def message(asset, version, sha256_hex):
    """署名する中身(文字列を決まった形に並べたもの)"""
    return "{}\nasset={}\nversion={}\nsha256={}\n".format(_LABEL, asset, str(version).lstrip("vV"), sha256_hex.lower()).encode("utf-8")


def enforced():
    """署名を確かめる版かどうか(公開の鍵が入っていれば確かめる)"""
    return bool(PUBLIC_KEYS)


# ---------------- Ed25519(RFC 8032 の 5.1 をそのまま小さく書いたもの) ----------------
_p = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)          # √-1


def _inv(x):
    return pow(x, _p - 2, _p)


def _recover_x(y, sign):
    if y >= _p:
        return None
    x2 = (y * y - 1) * _inv(_d * y * y + 1) % _p
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p != 0:
        x = x * _I % _p
    if (x * x - x2) % _p != 0:
        return None
    if (x & 1) != sign:
        x = _p - x
    return x


_By = 4 * _inv(5) % _p
_Bx = _recover_x(_By, 0)
_B = (_Bx, _By, 1, _Bx * _By % _p)       # 基準の点(拡張座標 X, Y, Z, T)
_ZERO = (0, 1, 1, 0)


def _add(P, Q):
    A = (P[1] - P[0]) * (Q[1] - Q[0]) % _p
    B = (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C = 2 * P[3] * Q[3] * _d % _p
    D = 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s, P):
    Q = _ZERO
    while s > 0:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _equal(P, Q):
    if (P[0] * Q[2] - Q[0] * P[2]) % _p != 0:
        return False
    return (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _compress(P):
    zi = _inv(P[2])
    x, y = P[0] * zi % _p, P[1] * zi % _p
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _p)


def _h(m):
    return int.from_bytes(hashlib.sha512(m).digest(), "little")


def _expand(secret):
    if len(secret) != 32:
        raise ValueError("秘密の鍵は32バイト")
    h = hashlib.sha512(secret).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= (1 << 254)
    return a, h[32:]


def public_key(secret):
    """秘密の鍵(32バイト)→ 公開の鍵(32バイト)"""
    a, _ = _expand(secret)
    return _compress(_mul(a, _B))


def sign(secret, msg):
    """署名(64バイト)を作る"""
    a, prefix = _expand(secret)
    A = _compress(_mul(a, _B))
    r = _h(prefix + msg) % _L
    R = _compress(_mul(r, _B))
    h = _h(R + A + msg) % _L
    s = (r + h * a) % _L
    return R + int.to_bytes(s, 32, "little")


def verify(public, msg, signature):
    """署名が合っていれば True"""
    try:
        if len(public) != 32 or len(signature) != 64:
            return False
        A = _decompress(public)
        if A is None:
            return False
        Rs = signature[:32]
        R = _decompress(Rs)
        if R is None:
            return False
        s = int.from_bytes(signature[32:], "little")
        if s >= _L:
            return False
        h = _h(Rs + public + msg) % _L
        return _equal(_mul(s, _B), _add(R, _mul(h, A)))
    except Exception:
        return False


# ---------------- 署名ファイル(<exe>.sig)----------------
def sha256_file(path):
    d = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            d.update(chunk)
    return d.hexdigest()


def make_sig(secret, asset, version, sha256_hex):
    """署名ファイルの中身(JSON の文字列)"""
    sig = sign(secret, message(asset, version, sha256_hex))
    return json.dumps({"format": FORMAT, "asset": asset, "version": str(version).lstrip("vV"),
                       "sha256": sha256_hex.lower(), "key": public_key(secret).hex()[:16],
                       "sig": sig.hex()}, ensure_ascii=False, indent=1) + "\n"


def check_sig(sig_text, asset, version, sha256_hex, keys=None):
    """署名ファイルが、この exe(名前・版・中身)に対して、信じる鍵で押されたものか。
    戻り値: (合っているか, 理由)"""
    keys = PUBLIC_KEYS if keys is None else keys
    if not keys:
        return False, "公開の鍵が入っていません"
    try:
        d = json.loads(sig_text)
    except Exception:
        return False, "署名ファイルが読めません"
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        return False, "署名ファイルの形が違います"
    want_v = str(version).lstrip("vV")
    if d.get("asset") != asset or str(d.get("version")) != want_v:
        return False, "署名ファイルが別のファイル・別の版のものです"
    if str(d.get("sha256", "")).lower() != sha256_hex.lower():
        return False, "ダウンロードした exe の中身が、署名したものと違います"
    try:
        sig = bytes.fromhex(str(d.get("sig", "")))
    except ValueError:
        return False, "署名が読めません"
    msg = message(asset, want_v, sha256_hex)
    for k in keys:
        try:
            if verify(bytes.fromhex(k), msg, sig):
                return True, ""
        except ValueError:
            continue
    return False, "署名が合いません(Fox の鍵で押されたものではありません)"
