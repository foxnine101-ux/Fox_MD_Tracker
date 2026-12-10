"""同じワールドのまとめ(server_core の alias)と、Lv の「いちばん新しく届いた値」の試験。
python tools/test_server_merge.py (何も書き出さない。家計簿は一時フォルダ)

報告(2026-12-10): ① 2つのワールドしか使っていないのに「サーバー1・2・3」に分かれ、ログインしているワールドに表示を切りかえないといけない
                  ② キャラの Lv が更新されない(キャラ選択画面に戻っても直らない)
① 同じワールドのキャラ選択サーバーの IP が別(複数・変わった)だと、別サーバーとして「名前@IP」で記録されていた。
   → ワールド名が同じ IP・同じキャラ(GID と名前)がいる IP をまとめ、前の記録も代表の IP へ付けかえる。
② マップの通信の BaseLv(00B0)が、キャラ選択の一覧の Lv より常に優先されていた(取りこぼした Lv 上がりが直らない)。
   → 届いた時刻の新しい方を出す。
"""
import json, os, struct, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import char_core  # noqa: E402
import dmg_core  # noqa: E402
import ledger_core  # noqa: E402
import md_core  # noqa: E402
import md_tracker  # noqa: E402
import server_core  # noqa: E402

fails = []
quiet = lambda *a: None
B1, B2, B3, NOA, UNK = "18.182.57.201", "18.182.57.202", "18.182.57.203", "18.182.57.231", "18.182.57.204"
ME = "192.168.1.10"


def check(label, ok):
    print(("OK  " if ok else "NG  ") + label)
    if not ok:
        fails.append(label)


class Clock(object):
    t = 1800000000

    def __call__(self):
        return self.t


def charlist(chars):
    """キャラ選択の一覧 0B72: [(gid, 名前, BaseLv, JobLv)]"""
    body = b""
    for gid, name, lv, jlv in chars:
        e = bytearray(175)
        struct.pack_into("<I", e, 0, gid)
        struct.pack_into("<I", e, 12, 1000)
        struct.pack_into("<I", e, 24, jlv)
        struct.pack_into("<H", e, 84, 4252)
        struct.pack_into("<H", e, 92, lv)
        nm = name.encode("cp932")
        e[108:108 + len(nm)] = nm
        body += bytes(e)
    return struct.pack("<HH", 0x0B72, 4 + len(body)) + body


def worldlist(worlds):
    """ログインサーバーのワールド一覧(生データ): IP(4) ポート(2) 名前(20) …"""
    out = b"\x00" * 47
    for ip, name in worlds:
        out += bytes(int(x) for x in ip.split(".")) + struct.pack("<H", 6121) + name.encode("cp932").ljust(20, b"\x00") + b"\x00" * 134
    return out


def setup(tmp, clock):
    srv = server_core.Servers(log=quiet)
    core = md_core.MDCore({}, now_func=clock, log=quiet)
    core.qual = srv.qualify
    chars = char_core.CharCore(md=core, log=quiet)
    dmg = dmg_core.DmgCore(core, {}, log=quiet)
    led = ledger_core.Ledger(os.path.join(tmp, "家計簿.json"), chars=chars, md=core, log=quiet)
    md_tracker.SERVERS, md_tracker.CHARS, md_tracker.DMG, md_tracker.LEDGER = srv, chars, dmg, led
    srv.on_merge = lambda old, new: md_tracker.merge_server_records(core, old, new)
    core.same_world = lambda key, old: srv.link(srv.conn.get(key), old.rsplit("@", 1)[1], "同じキャラ")
    return srv, core, chars, dmg, led


def status(chars, core, name):
    return chars._status_view(name, chars.chars.get(name) or {})


def test_old_records(tmp):
    print("--- 前の版の記録: 同じワールド(Breidablik)が 2 つの IP に分かれていた ---")
    md_tracker.VIEW_SETTINGS_FILE = os.path.join(tmp, "表示の設定.json")
    with open(md_tracker.VIEW_SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({"charAcc": {"Bar@" + B2: "1838748"}, "charColor": {"Fox@" + B1: "#111", "Fox@" + B2: "#222"},
                   "hiddenChars": ["Bar@" + B2, "Vend@" + NOA], "charOrder": ["Fox@" + B2, "Vend@" + NOA, "Fox@" + B1, "Bar@" + B2],
                   "carryIgnore": {"Fox@" + B1: [1], "Fox@" + B2: [2]}, "hwExp": {"Bar@" + B2: {"d": 1}}, "other": 5}, f)
    clock = Clock()
    srv, core, chars, dmg, led = setup(tmp, clock)
    core.restore({"chars": {"Fox@" + B1: {"quests": {"1": {"end": 10}}, "seen": 100},
                            "Fox@" + B2: {"quests": {"2": {"end": 20}}, "seen": 300},
                            "Bar@" + B2: {"quests": {}, "seen": 250},
                            "Vend@" + NOA: {"quests": {}, "seen": 260}},
                  "char_info": {"Fox@" + B1: {"lv": 250, "lv_t": 100, "account": 7}, "Fox@" + B2: {"lv": 260, "lv_t": 300}},
                  "gid_name": {"11": "Fox@" + B2, "12": "Bar@" + B2},
                  "history": [{"char": "Fox@" + B2, "map": "x", "t": 300}]})
    chars.restore({"chars": {"Fox@" + B1: {"stats": {}, "derived": {"BaseLv": 250}, "updated": 100},
                             "Fox@" + B2: {"stats": {}, "derived": {"BaseLv": 260}, "updated": 300}},
                   "stores": {"7": {B2 + "#2|メイン": {"inv": 2, "title": "メイン", "items": [], "eq": [], "t": 300, "by": "Fox@" + B2, "srv": B2}}}})
    dmg.stats["Bar@" + B2] = {"prt": {"n": 1}}
    led.rows.append({"t": 300, "c": "Fox@" + B2, "k": "npc", "d": 10, "b": 10})
    srv.restore({"known": {B1: {"first": 100, "last": 200, "chars": ["Fox"]}, B2: {"first": 150, "last": 300, "chars": ["Bar", "Fox"]},
                           NOA: {"first": 120, "last": 260, "chars": ["Vend"]}},
                 "names": {B1: "Breidablik", B2: "Breidablik", NOA: "Noatun"}, "addr": {"1.2.3.4:5121": B2}, "last": B2})
    check("名前が同じ IP をまとめる(代表は先に見た {})".format(B1), srv.canon(B2) == B1 and srv.alias == {B2: B1})
    check("Noatun は別のまま", srv.canon(NOA) == NOA)
    md_tracker.apply_server_alias(core)
    keys = set(core.chars)
    check("MD の記録の付けかえ: {}".format(sorted(keys)), keys == {"Fox@" + B1, "Bar@" + B1, "Vend@" + NOA})
    f = core.chars["Fox@" + B1]
    check("同じキャラは最後に見た方を元にまとめる(CT は両方)", f["seen"] == 300 and set(map(str, f["quests"])) == {"1", "2"})
    check("キャラの情報もまとめる(Lv は新しい方・アカウントは残る)", core.char_info["Fox@" + B1].get("lv") == 260 and core.char_info["Fox@" + B1].get("account") == 7)
    check("GID・入場履歴も付けかえ", core.gid_name[11] == "Fox@" + B1 and core.history[0]["char"] == "Fox@" + B1)
    check("装備・ステータスは更新の新しい方", set(chars.chars) == {"Fox@" + B1} and chars.chars["Fox@" + B1]["derived"]["BaseLv"] == 260)
    check("倉庫のワールドも付けかえ", list(chars.stores["7"]) == [B1 + "#2|メイン"] and chars.stores["7"][B1 + "#2|メイン"]["srv"] == B1
          and chars.stores["7"][B1 + "#2|メイン"]["by"] == "Fox@" + B1)
    check("被ダメ・家計簿も付けかえ", "Bar@" + B1 in dmg.stats and led.rows[0]["c"] == "Fox@" + B1)
    v = srv.view()
    check("画面のサーバーは 2 つ(Breidablik に {} を含む)".format(B2), [x["ip"] for x in v] == [B1, NOA] and v[0]["aliases"] == [B2])
    check("マップの行き先も代表へ", srv.addr["1.2.3.4:5121"] == B1 and srv.last == B1)
    v = json.load(open(md_tracker.VIEW_SETTINGS_FILE, encoding="utf-8"))
    check("画面の設定(アカウント・色・隠す・並び・持ち物の無視・経験値)も付けかえる",
          v["charAcc"] == {"Bar@" + B1: "1838748"} and v["charColor"] == {"Fox@" + B1: "#111"}
          and v["hiddenChars"] == ["Bar@" + B1, "Vend@" + NOA] and v["charOrder"] == ["Fox@" + B1, "Vend@" + NOA, "Bar@" + B1]
          and v["carryIgnore"] == {"Fox@" + B1: [1, 2]} and v["hwExp"] == {"Bar@" + B1: {"d": 1}} and v["other"] == 5)
    check("2回目は何もしない", md_tracker.apply_server_alias(core) == 0)


def test_live(tmp):
    print("--- 遊んでいる最中: 新しい IP がワールド名で/同じキャラでまとまる ---")
    clock = Clock()
    srv, core, chars, dmg, led = setup(tmp, clock)
    k1 = (B1, 6121, ME, 50001)
    srv.login_data(("L", 6900, ME, 1), worldlist([(B1, "Breidablik"), (B3, "Breidablik"), (NOA, "Noatun")]))
    srv.new_conn(k1)
    core.feed(k1, charlist([(11, "Fox", 250, 50)]))
    check("最初の IP: Fox@{}".format(B1), "Fox@" + B1 in core.char_info)
    clock.t += 60
    k3 = (B3, 6121, ME, 50002)                  # 同じワールドの別の IP(ログインのワールド一覧で同じ名前)
    srv.new_conn(k3)
    core.feed(k3, charlist([(11, "Fox", 251, 50), (12, "Bar", 100, 10)]))
    check("ワールド名が同じ IP はまとまる", srv.canon(B3) == B1 and set(core.char_info) == {"Fox@" + B1, "Bar@" + B1})
    check("サーバーは 1 つ", [x["ip"] for x in srv.view()] == [B1])
    clock.t += 60
    k4 = (UNK, 6121, ME, 50003)                 # ワールド名が届かなかった IP(ツールをログインのあとに起動したなど)
    srv.new_conn(k4)
    core.feed(k4, charlist([(12, "Bar", 101, 10)]))
    check("名前が分からなくても、同じキャラ(GID・名前)がいればまとまる", srv.canon(UNK) == B1 and set(core.char_info) == {"Fox@" + B1, "Bar@" + B1})
    check("記録に使う名前も代表の IP", srv.qualify(k4, "Bar") == "Bar@" + B1 and core.char_info["Bar@" + B1]["lv"] == 101)
    clock.t += 60
    k5 = ("18.182.57.205", 6121, ME, 50004)       # 名前も分からず、知っているキャラもいない IP は別のまま
    srv.new_conn(k5)
    core.feed(k5, charlist([(99, "Other", 50, 10)]))
    check("手がかりの無い IP は別のサーバーのまま", srv.canon("18.182.57.205") == "18.182.57.205" and "Other@18.182.57.205" in core.char_info)
    k6 = (NOA, 6121, ME, 50005)                  # 別のワールドに同じ名前のキャラ(GID は別)
    srv.new_conn(k6)
    core.feed(k6, charlist([(77, "Fox", 99, 10)]))
    check("別のワールドの同じ名前のキャラ(GID が別)はまとめない", srv.canon(NOA) == NOA and "Fox@" + NOA in core.char_info)
    k7 = ("18.182.57.129", 6121, ME, 50006)      # ワールド名が違う(Sigrun)のに、たまたま同じ GID・名前のキャラがいても、まとめない
    srv.names["18.182.57.129"] = "Sigrun"
    srv.new_conn(k7)
    core.feed(k7, charlist([(11, "Fox", 10, 1)]))
    check("ワールド名が違えば、同じキャラがいてもまとめない", srv.canon("18.182.57.129") == "18.182.57.129" and "Fox@18.182.57.129" in core.char_info)
    srv.set_ignore([B3])                          # 前の版で、まとめる前の IP(余分に出ていた方)を「記録しない」にしていた
    check("まとめる前の IP の「記録しない」で、まとめた先のワールドを止めない", not srv.ignored(k1) and not srv.ignored(k3) and not srv.ignored(k4))
    srv.set_ignore([B1])
    check("代表の IP の「記録しない」は、まとめた IP の接続にも効く(画面のチェックと同じ)", srv.ignored(k1) and srv.ignored(k3) and srv.ignored(k4) and not srv.ignored(k6))


def test_lv(tmp):
    print("--- Lv: いちばん新しく届いた値を出す ---")
    clock = Clock()
    real_time = time.time
    char_core.time.time = clock
    try:
        srv, core, chars, dmg, led = setup(tmp, clock)
        kc, km = (B1, 6121, ME, 50001), (B1, 5121, ME, 50010)
        srv.new_conn(kc)
        core.feed(kc, charlist([(11, "Fox", 250, 50)]))
        name = "Fox@" + B1
        core._set_name(km, core._c(km), name)
        chars.feed(km, struct.pack("<HHi", 0x00B0, 5, 1000))     # キャラの記録を作る(HP の通信)
        check("キャラ選択の一覧の Lv: 250", status(chars, core, name)["lv"] == 250)
        clock.t += 100
        chars.feed(km, struct.pack("<HHi", 0x00B0, 11, 251))
        chars.feed(km, struct.pack("<HHi", 0x00B0, 55, 51))
        st = status(chars, core, name)
        check("マップの通信で上がった Lv: 251 / Job 51", st["lv"] == 251 and st["jobLv"] == 51)
        clock.t += 100                             # ツールが見ていない間に 255 まで上がった → キャラ選択に戻る
        core.feed(kc, charlist([(11, "Fox", 255, 53)]))
        st = status(chars, core, name)
        check("キャラ選択に戻ると一覧の Lv に直る: 255 / Job 53(前は 251 のままだった)", st["lv"] == 255 and st["jobLv"] == 53)
        clock.t += 100
        chars.feed(km, struct.pack("<HHi", 0x00B0, 11, 256))
        check("そのあと上がれば 256", status(chars, core, name)["lv"] == 256)
        # 前の版の記録(時刻なし): キャラ選択の一覧の Lv を優先
        chars.chars["Old@" + B1] = {"stats": {}, "derived": {"BaseLv": 240, "JobLv": 40}, "updated": 1}
        core.char_info["Old@" + B1] = {"lv": 245, "jobLv": 45}
        st = status(chars, core, "Old@" + B1)
        check("時刻の無い前の版の記録は一覧の Lv: 245 / 45", st["lv"] == 245 and st["jobLv"] == 45)
        chars.chars["Only@" + B1] = {"stats": {}, "derived": {"BaseLv": 230}, "updated": 1}
        check("一覧に無いキャラはマップの通信の Lv: 230", status(chars, core, "Only@" + B1)["lv"] == 230)
        # 名前が決まる前に届いた Lv(名前待ちの記録)も、時刻つきで合流する
        km2 = (B1, 5121, ME, 50011)
        clock.t += 100
        chars.feed(km2, struct.pack("<HHi", 0x00B0, 11, 257))
        core._set_name(km2, core._c(km2), name)
        chars.feed(km2, struct.pack("<HHi", 0x00B0, 5, 900))
        check("名前待ちの間に届いた Lv も新しい方: 257", status(chars, core, name)["lv"] == 257)
    finally:
        char_core.time.time = real_time


def test_map_server_ring(tmp):
    """2026-12-10 の利用者のログ: Breidablik のマップサーバー 18.182.57.201〜.205 のうち .202〜.205 が前の版で
    1つずつ「ワールド」として記録され、行き先を教え合っていた(.203 の接続が .205 を、.205 の接続が .202 を …)。
    v2.58.115 の起動時のまとめ(1つの IP ごとに「教えたワールドが1つだけ」)ではまとまらず、
    同じキャラ(なりえーる・AID 1946509)が name@.203/.204/.205 に分かれて残っていた。"""
    print("--- マップサーバーがいくつもあるワールド(Breidablik .201〜.205)が分かれていた ---")
    W = ["18.182.57.20%d" % i for i in range(1, 6)]          # W[0] = キャラ選択サーバー(.201)
    md_tracker.VIEW_SETTINGS_FILE = os.path.join(tmp, "表示の設定_ring.json")
    with open(md_tracker.VIEW_SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({"charColor": {"なりえーる@" + W[2]: "#123"}}, f)

    def records(core):
        ch = {"なりえーる@" + ip: {"quests": {str(i): {"end": 10 + i}}, "seen": 100 + i} for i, ip in enumerate(W)}
        ch["Vend@" + NOA] = {"quests": {}, "seen": 50}
        core.restore({"chars": ch, "char_info": {"なりえーる@" + W[3]: {"lv": 260, "lv_t": 500}},
                      "gid_name": {"1946509": "なりえーる@" + W[1]}})

    # ① 行き先のつながりの中にキャラ選択サーバー(.201・ワールド名あり)がいる → 起動時に全部 .201 へ
    clock = Clock()
    srv, core, chars, dmg, led = setup(tmp, clock)
    records(core)
    ring = {W[2] + ":5126": W[1], W[4] + ":5122": W[2], W[1] + ":5121": W[4], W[3] + ":5142": W[2],
            W[2] + ":5121": W[3], W[4] + ":5136": W[0]}
    addr = dict(ring)
    addr["18.182.57.232:5121"] = NOA
    srv.restore({"known": {W[1]: {"first": 10}, W[2]: {"first": 20}, W[3]: {"first": 30}, W[4]: {"first": 40},
                           W[0]: {"first": 900}, NOA: {"first": 5}},
                 "names": {W[0]: "Breidablik", NOA: "Noatun"}, "addr": addr, "last": W[1]})
    check("起動時に .202〜.205 が全部 .201(Breidablik)へ: {}".format(sorted(srv.alias.items())),
          all(srv.canon(ip) == W[0] for ip in W) and srv.canon(NOA) == NOA)
    check("代表はワールド名のあるキャラ選択サーバー(先に見たマップサーバーではない)", sorted(x["ip"] for x in srv.view()) == sorted([W[0], NOA]))
    md_tracker.apply_server_alias(core)
    check("同じキャラは1人にまとまる: {}".format(sorted(core.chars)), sorted(core.chars) == sorted(["なりえーる@" + W[0], "Vend@" + NOA]))
    n = core.chars["なりえーる@" + W[0]]
    check("CT は全部の IP の分が残る", set(map(str, n["quests"])) == {"0", "1", "2", "3", "4"})
    check("キャラの情報も付けかえ", core.char_info["なりえーる@" + W[0]].get("lv") == 260)
    v = json.load(open(md_tracker.VIEW_SETTINGS_FILE, encoding="utf-8"))
    check("画面の設定も付けかえ", v["charColor"] == {"なりえーる@" + W[0]: "#123"})
    check("マップの行き先も代表へ", all(srv.canon(x) == W[0] for k, x in srv.addr.items() if k.startswith("18.182.57.20")))

    # ② つながりにキャラ選択サーバーがいない(.202〜.205 だけで教え合う)→ 起動時はかたまりを1つに、
    #    遊んでいる最中に .202 が .201 と同じワールドと分かった(同じキャラ)ら、かたまりごと .201 へ
    with open(md_tracker.VIEW_SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({}, f)
    clock = Clock()
    srv, core, chars, dmg, led = setup(tmp, clock)
    records(core)
    ring2 = {k: x for k, x in ring.items() if x != W[0]}
    srv.restore({"known": {W[1]: {"first": 10}, W[2]: {"first": 20}, W[3]: {"first": 30}, W[4]: {"first": 40}},
                 "names": {W[0]: "Breidablik"}, "addr": ring2, "last": W[1]})
    check("起動時: ワールドが分からないマップサーバーどうしは1つに(先に見た .202)",
          all(srv.canon(ip) == W[1] for ip in W[1:]))
    md_tracker.apply_server_alias(core)
    check("このときの記録: {}".format(sorted(core.chars)), sorted(core.chars) == sorted(["なりえーる@" + W[0], "なりえーる@" + W[1], "Vend@" + NOA]))
    k = (W[0], 6121, ME, 50100)
    srv.new_conn(k)
    core.feed(k, charlist([(1946509, "なりえーる", 260, 50)]))
    check("同じキャラで .202 が .201 と同じと分かると、かたまりごと .201 へ: {}".format(sorted(srv.alias.items())),
          all(srv.canon(ip) == W[0] for ip in W))
    check("記録も1人に: {}".format(sorted(core.chars)), sorted(core.chars) == sorted(["なりえーる@" + W[0], "Vend@" + NOA]))
    km = (W[4], 5122, ME, 50101)
    srv.new_conn(km)
    check("そのあと .205 のマップサーバーにつないでも .201 の記録", srv.qualify(km, "なりえーる") == "なりえーる@" + W[0])

    # ③ 行き先のつながりが別のワールドにまたがる(2つのワールドを同時に遊んで取り違えた)→ まとめない
    srv = server_core.Servers(log=quiet)
    srv.restore({"known": {W[0]: {"first": 1}, NOA: {"first": 2}, W[2]: {"first": 3}},
                 "names": {W[0]: "Breidablik", NOA: "Noatun"},
                 "addr": {W[2] + ":5121": W[0], W[2] + ":5122": NOA}})
    check("別のワールドにまたがるかたまりはまとめない", srv.canon(W[2]) == W[2] and srv.canon(NOA) == NOA and srv.canon(W[0]) == W[0])
    # ④ 前の版の1つずつのまとめ(行き先のワールドが1つだけ)も今までどおり
    srv = server_core.Servers(log=quiet)
    srv.restore({"known": {NOA: {"first": 1}, "18.182.57.232": {"first": 2}}, "names": {NOA: "Noatun"},
                 "addr": {"18.182.57.232:5121": NOA}})
    check("Noatun .232 → .231 は今までどおり", srv.canon("18.182.57.232") == NOA)


with tempfile.TemporaryDirectory() as tmp:
    test_old_records(tmp)
    test_live(tmp)
    test_lv(tmp)
    test_map_server_ring(tmp)
print("失敗 {} 件".format(len(fails)) if fails else "すべて OK")
sys.exit(1 if fails else 0)
