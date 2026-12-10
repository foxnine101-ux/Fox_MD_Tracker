# -*- coding: utf-8 -*-
"""
どのサーバー(ワールド)の通信かを見分ける。「記録しない」サーバー(露店用など)の通信は記録に回さない。

  jRO の実際の通信で確かめたこと(2026-10-10):
    サーバーごとにキャラ選択サーバーの住所が違う(例 18.182.57.201:6121 と 18.182.57.231:6121)。
    → サーバーは「キャラ選択サーバーの IP」で見分ける。

  マップの接続はキャラ選択の接続から行き先を教わるので、その住所でサーバーを引き継ぐ:
    0x0071 / 0x0AC5  キャラ選択 → マップへ   GID(4)@2 マップ名(16)@6 IP(4)@22 ポート(2)@26
    0x0092 / 0x0AC7  マップサーバーの移動     マップ名(16)@2 x(2)@18 y(2)@20 IP(4)@22 ポート(2)@26
  行き先がわからない接続は、最後にキャラ選択をしたサーバーのものとする(同時に2つのサーバーで遊ぶことはほとんど無い前提)。

  同じワールドなのにキャラ選択サーバーの IP が別(複数ある・変わった)のときは、1つのサーバーにまとめる(alias: IP -> 代表の IP)。
    ① ログインのワールド一覧で、同じワールド名の IP どうし
    ② ワールド名が分からなくても、キャラ選択の一覧に「同じキャラ(同じ GID・同じ名前)」がいる IP どうし(md_core が link を呼ぶ)
  代表は先に見た IP(今までの記録の「名前@IP」がそのまま使える)。まとめたら on_merge(古い IP, 代表) で記録を付けかえる。
  どちらでも決まらない IP は、別のサーバーのまま(画面では「サーバーN」)。
"""
import struct
import time

OP_TO_MAP = (0x0071, 0x0AC5, 0x0092, 0x0AC7)
CHAR_PORT = 6121
LOGIN_PORTS = (6900,)
CHARS_MAX = 12          # サーバーごとに覚えておくキャラ名(画面でどのサーバーか見分ける用)
# ログインサーバーが送ってくるワールドの一覧(ワールドを選ぶ画面)には、ワールドごとに
#   キャラ選択サーバーの IP(4) ポート(2) ワールド名(20) … が並ぶ。通信の形(0x0069/0x0AC4 など)によらず
#   「18.182.57.x + ポート6121 + 名前」の並びを生のデータから探してワールド名を覚える
RO_NET = bytes([18, 182, 57])


class Servers(object):
    def __init__(self, log=None):
        self.log = log or (lambda *a: None)
        self.ignore = set()     # 記録しないサーバー(キャラ選択サーバーの IP)
        self.known = {}         # IP -> {"first": 時刻, "last": 時刻, "chars": [名前...]}
        self.conn = {}          # 接続 -> サーバー(わからなければ None)
        self.addr = {}          # "IP:ポート"(マップサーバー) -> サーバー
        self.last = None        # 最後にキャラ選択をしたサーバー
        self.names = {}         # IP -> ワールド名(ログインサーバーのワールド一覧から)
        self._tail = {}         # ログインの接続 -> 前のかたまりの末尾(境目をまたぐ並び用)
        self.alias = {}         # IP -> 同じワールドの代表の IP(同じワールドで IP が別のとき)
        self.on_merge = None    # (古い IP, 代表の IP): まとめたとき(記録の「名前@古い IP」を付けかえる用)
        self._merging = False   # merge_map_servers の最中(link からの呼び直しを止める)
        self.changed = False

    # ---------- 保存 ----------
    def snapshot(self):
        return {"known": self.known, "addr": self.addr, "last": self.last, "names": self.names, "alias": self.alias}

    def restore(self, d):
        if d:
            self.known = d.get("known") or {}
            self.addr = d.get("addr") or {}
            self.last = d.get("last")
            self.names = d.get("names") or {}
            self.alias = d.get("alias") or {}
        self.merge_by_name()        # 前の版で、同じワールドが IP ごとに分かれて記録されていたらまとめる
        self.merge_map_servers()    # 前の版で、マップサーバーの IP をワールドとして記録していたらまとめる

    # ---------- 同じワールドをまとめる ----------
    def canon(self, ip):
        """同じワールドの代表の IP(まとめていなければ、そのまま)。"""
        seen = set()
        while ip in self.alias and ip not in seen:
            seen.add(ip)
            ip = self.alias[ip]
        return ip

    def link(self, a, b, why=""):
        """IP a と b は同じワールド → 1つにまとめる。まとめたら代表の IP、まとめなかったら None。"""
        if not a or not b:
            return None
        a, b = self.canon(a), self.canon(b)
        if a == b:
            return None
        na, nb = self.names.get(a), self.names.get(b)
        if na and nb and na != nb:                   # ワールド名が両方分かっていて違う → 別のワールド(まとめない)
            self.log("[サーバー] {}({}) と {}({}) は別のワールドなのでまとめません{}".format(a, na, b, nb, "({})".format(why) if why else ""))
            return None
        ka, kb = self.known.get(a) or {}, self.known.get(b) or {}
        # 代表はワールド名の分かっている IP(キャラ選択サーバー)。どちらも同じなら先に見た IP(今までの記録をそのまま使う)、
        # それも同じなら IP の小さい方(毎回同じに決まるように)。マップサーバーの IP を代表にしない
        fa, fb = ka.get("first") or float("inf"), kb.get("first") or float("inf")
        root, old = (a, b) if (not na, fa, a) <= (not nb, fb, b) else (b, a)
        self.alias[old] = root
        for k, v in list(self.alias.items()):
            if v == old:
                self.alias[k] = root
        ko = self.known.pop(old, None)
        if ko is not None:
            kr = self.known.setdefault(root, {"first": ko.get("first"), "chars": []})
            kr["first"] = min(x for x in (kr.get("first"), ko.get("first")) if x) if (kr.get("first") or ko.get("first")) else None
            kr["last"] = max(kr.get("last") or 0, ko.get("last") or 0) or None
            chars = kr.setdefault("chars", [])
            for n in ko.get("chars") or []:
                if n not in chars:
                    chars.append(n)
            del chars[CHARS_MAX:]
        for d in (self.addr, self.conn):
            for k, v in list(d.items()):
                if v == old:
                    d[k] = root
        if self.last == old:
            self.last = root
        if old in self.names and root not in self.names:
            self.names[root] = self.names[old]
        self.changed = True
        self.log("[サーバー] {} と {} は同じワールド{}なので、{} にまとめます{}".format(
            old, root, "「{}」".format(self.names.get(root)) if self.names.get(root) else "", root, "({})".format(why) if why else ""))
        if self.on_merge:
            self.on_merge(old, root)
        if not self._merging:
            self.merge_map_servers()    # まとめたことで、マップサーバーのかたまりの行き先のワールドが決まることがある
        return root

    def merge_map_servers(self):
        """ワールド名の無い IP が、実はマップサーバー(キャラ選択サーバーが教えた行き先 = addr に IP:ポート がある)なら、
        行き先を教えたワールドへまとめる(前の版は、読み違いのアカウントID でマップサーバーの接続をキャラ選択サーバーとみなすことがあった)。

        同じワールドのマップサーバーがいくつもあると(Breidablik は 18.182.57.201〜.205)、前の版ではその1つ1つが
        「ワールド」として記録され、行き先を教え合っていた(.203 の接続が .205 を教え、.205 の接続が .202 を教え…)。
        1つの IP ごとに「教えたワールドが1つだけ」を見ると、どれも2つ以上になってまとまらない(2026-12-10 の利用者のログ)。
        → 行き先のつながり(マップサーバーの IP ↔ それを教えたサーバー)を1つのかたまりとして見て、
          ・かたまりの中のワールド名が1つ → 名前の無い IP を全部そのワールドへ
          ・名前が無い → 全部を1つに(代表は先に見た IP。あとでワールドが分かれば、そのときまとまる)
          ・名前が2つ以上 → まとめない(2つのワールドを同時に遊んで行き先を取り違えたかもしれないので)"""
        if self._merging:
            return 0
        self._merging = True
        try:
            return self._merge_map_servers()
        finally:
            self._merging = False

    def _merge_map_servers(self):
        par = {}

        def find(x):
            par.setdefault(x, x)
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x

        for a, v in list(self.addr.items()):
            h, _, port = a.rpartition(":")
            if not v or not h or not port.isdigit() or int(port) == CHAR_PORT:
                continue
            x, y = self.canon(h), self.canon(v)
            if x != y:
                par[find(x)] = find(y)
        groups = {}
        for x in list(par):
            groups.setdefault(find(x), []).append(x)
        n = 0
        for members in groups.values():
            names = {self.names.get(m) for m in members if self.names.get(m)}
            if len(names) > 1:
                self.log("[サーバー] マップサーバーの行き先が別のワールド({})にまたがるのでまとめません: {}".format(
                    "・".join(sorted(names)), ", ".join(sorted(members))))
                continue
            named = [m for m in members if self.names.get(m)]
            loose = sorted((m for m in members if m in self.known and not self.names.get(m)),
                           key=lambda m: ((self.known[m].get("first") or float("inf")), m))
            if named:
                target = self.canon(named[0])
            elif len(loose) >= 2:
                target = loose[0]
            else:
                continue
            for m in loose:
                if self.canon(m) != self.canon(target) and self.link(m, target, "マップサーバーの IP だった"):
                    n += 1
        return n

    def merge_by_name(self):
        """ログインで届いたワールド名が同じ IP どうしをまとめる(記録のある IP だけ)。"""
        by = {}
        for ip in sorted(self.known, key=lambda i: (self.known[i].get("first") or 0, i)):
            nm = self.names.get(ip)
            if not nm:
                continue
            if nm in by:
                self.link(ip, by[nm], "ワールド名が同じ")
            else:
                by[nm] = self.canon(ip)

    def qualify(self, key, name):
        """記録に使うキャラ名: 「名前@サーバー」。サーバーがわからなければ名前のまま。"""
        srv = self.conn.get(key)
        if srv is None and key not in self.conn:
            srv = self.new_conn(key)
        srv = self.canon(srv) if srv else srv
        return "{}@{}".format(name, srv) if srv and name else name

    def set_ignore(self, ips):
        new = set(str(x) for x in ips or [])
        if new != self.ignore:
            self.log("[サーバー] 記録しないサーバー: {}".format(", ".join(sorted(new)) or "なし"))
        self.ignore = new

    # ---------- 通信 ----------
    def new_conn(self, key, is_char=None):
        """新しい接続がどのサーバーのものか決める。key = (サーバーIP, ポート, 自分のIP, 自分のポート)"""
        if key in self.conn or not isinstance(key, tuple) or len(key) < 2:
            return self.conn.get(key)
        ip, port = key[0], key[1]
        a = "{}:{}".format(ip, port)
        if port in LOGIN_PORTS:
            srv = None
        elif port != CHAR_PORT and a in self.addr:
            srv = self.addr[a]                  # キャラ選択サーバーが教えたマップサーバーの行き先(キャラ選択サーバーとはみなさない)
        elif is_char if is_char is not None else port == CHAR_PORT:
            srv = self.canon(ip)
            now = int(time.time())
            k = self.known.get(srv)
            if k is None:
                k = self.known[srv] = {"first": now, "chars": []}
                self.log("[サーバー] 新しいサーバー: {}{}".format(srv, "(ワールド {})".format(self.names[srv]) if self.names.get(srv) else ""))
                nm = self.names.get(srv)
                other = next((i for i in self.known if i != srv and nm and self.names.get(i) == nm), None)
                if other:
                    srv = self.link(srv, other, "ワールド名が同じ") or self.canon(srv)
            k = self.known[srv]
            self.last = srv
            k["last"] = now
            self.changed = True
        else:
            srv = self.addr.get(a, self.last)
        self.conn[key] = srv
        if self._is_ignored(srv):
            self.log("[サーバー] {}:{} は記録しないサーバー({})の接続なので読み飛ばします".format(ip, port, srv))
        return srv

    def _is_ignored(self, srv):
        """記録しないサーバーか。代表の IP そのものが「記録しない」のときだけ(画面のチェックと同じ)。
        まとめる前の IP(マップサーバーや同じワールドの2つめの IP を「記録しない」にしていたもの)では、まとめた先のワールドを止めない。"""
        return srv is not None and self.canon(srv) in self.ignore

    def packet(self, key, pkt):
        """マップへの行き先(IP・ポート)を覚える。記録しないサーバーの通信もこれだけは読む。"""
        if len(pkt) < 28:
            return
        op = pkt[0] | (pkt[1] << 8)
        if op not in OP_TO_MAP:
            return
        srv = self.conn.get(key)
        if srv is None:
            return
        ip = ".".join(str(b) for b in pkt[22:26])
        (port,) = struct.unpack_from("<H", pkt, 26)
        a = "{}:{}".format(ip, port)
        if self.addr.get(a) != srv:
            self.addr[a] = srv
            self.changed = True

    def login_data(self, key, data):
        """ログインサーバーから届いた生のデータから、ワールド名とキャラ選択サーバーの IP を拾う。"""
        buf = self._tail.get(key, b"") + bytes(data)
        self._tail[key] = buf[-32:]
        i = buf.find(RO_NET)
        while 0 <= i and i + 26 <= len(buf):
            (port,) = struct.unpack_from("<H", buf, i + 4)
            if port == CHAR_PORT:
                raw = buf[i + 6:i + 26].split(b"\x00", 1)[0]
                try:
                    name = raw.decode("cp932").strip()
                except UnicodeDecodeError:
                    name = ""
                if 2 <= len(name) <= 20 and all(ch.isprintable() for ch in name):
                    ip = "{}.{}.{}.{}".format(*buf[i:i + 4])
                    if self.names.get(ip) != name:
                        self.names[ip] = name
                        self.changed = True
                        self.log("[サーバー] ワールド {} = {}".format(name, ip))
                        if ip in self.known:
                            self.merge_by_name()
            i = buf.find(RO_NET, i + 1)

    def ignored(self, key):
        return self._is_ignored(self.conn.get(key))

    def note_char(self, key, name):
        """この接続で遊んでいるキャラ名を、そのサーバーの名前一覧に入れる(画面で見分ける用)。"""
        srv = self.conn.get(key)
        k = self.known.get(self.canon(srv)) if srv else None
        if not k or not name:
            return
        chars = k.setdefault("chars", [])
        if chars and chars[0] == name:
            return
        if name in chars:
            chars.remove(name)
        chars.insert(0, name)
        del chars[CHARS_MAX:]
        self.changed = True

    def view(self):
        """画面用: [{ip, first, last, chars, ignore}](新しく使った順)"""
        out = []
        for ip, k in sorted(self.known.items(), key=lambda kv: -(kv[1].get("last") or 0)):
            out.append({"ip": ip, "name": self.names.get(ip, ""), "first": k.get("first"), "last": k.get("last"),
                        "chars": k.get("chars") or [], "ignore": self._is_ignored(ip),
                        "aliases": sorted(a for a in self.alias if self.canon(a) == ip)})
        return out
