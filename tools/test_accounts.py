"""自分のアカウントID の見分け方の試験。 python tools/test_accounts.py (何も書き出さない。設定は一時フォルダ)

報告(2026-12-10): 「アカウントIDがいっぱいある」(画面のアカウントのプルダウンに関係ない ID が並ぶ)
実機の記録(Fox の旧本番 2026-11-30): 保存されていた ID 17 個のうち、キャラについている本物は 3102314・1838748 の 2 個だけ。
動作ログでは、増えたのは ①新しい接続(マップサーバー 5121/5122・ログイン 6900)の先頭を「生の4バイト = ID」と読んだとき
②接続の途中(0187 などの読み違い)。経験値の通信からのものは無かった。
→ ID と信じるのは「接続の始まりから見ていた接続の最初の4バイト」だけ。ほかは 2 つ以上の接続で同じ ID を見たら。
  保存されていた ID は、キャラについているもの・画面で手で決めたもの以外を片づける(目印が無ければ消さない)。
"""
import json, os, struct, sys, tempfile, threading
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import md_core  # noqa: E402
import md_tracker  # noqa: E402
import server_core  # noqa: E402

fails = []
quiet = lambda *a: None
REAL, REAL2 = 3102314, 1838748
ME = "192.168.1.10"


def check(label, ok):
    print(("OK  " if ok else "NG  ") + label)
    if not ok:
        fails.append(label)


class Tcp(object):
    def __init__(self, sport, seq):
        self.sport, self.seq = sport, seq


def sniffer(core):
    sn = md_tracker.Sniffer.__new__(md_tracker.Sniffer)
    sn.core, sn.lock, sn._syn, sn._cur_key = core, threading.Lock(), {}, None
    return sn


def first_data(sn, key, aid, seq, syn=None):
    """新しい接続の最初に届いたデータ: [生の4バイト][0283 ...]。syn = サーバーの SYN+ACK の番号(見ていなければ None)"""
    if syn is not None:
        sn._syn[key] = syn
    sn._cur_key = key
    data = struct.pack("<I", aid) + struct.pack("<HI", 0x0283, aid)
    return sn._strip_account(data, Tcp(key[1], seq))


def test_live():
    print("--- 通信から覚える ---")
    md_tracker.SERVERS = server_core.Servers(log=quiet)
    core = md_core.MDCore({}, log=quiet)
    sn = sniffer(core)
    kc = ("18.182.57.201", 6121, ME, 50001)
    rest = first_data(sn, kc, REAL, 1001, syn=1000)
    check("始まりから見ていたキャラ選択サーバーの最初の4バイトは本物", core.account_aids == {REAL} and core.conn_account.get(kc) == REAL and kc in core.char_conns)
    check("4バイトは外して読む", rest[:2] == b"\x83\x02")
    km = ("18.182.57.202", 5121, ME, 50002)
    first_data(sn, km, REAL2, 5001, syn=5000)
    check("マップサーバーの最初の4バイトも本物。ただしキャラ選択サーバーとはみなさない",
          REAL2 in core.account_aids and km not in core.char_conns and core.char_ports == {6121} and not core.is_char_conn(km))
    kmid = ("18.182.57.202", 5121, ME, 50003)
    first_data(sn, kmid, 83931136, 777777)                         # 途中から読み始めた接続(SYN を見ていない)
    check("途中から読み始めた接続の先頭は ID にしない(前は 83931136 が増えた)", 83931136 not in core.account_aids)
    klog = ("18.182.57.239", 6900, ME, 50004)
    first_data(sn, klog, 6294093, 9001, syn=9000)
    check("ログインサーバー(6900)の先頭は ID にしない(前は 6294093 が増え、6900 をキャラ選択のポートと覚えた)",
          6294093 not in core.account_aids and 6900 not in core.char_ports)
    klate = ("18.182.57.203", 5121, ME, 50005)
    first_data(sn, klate, 1000135, 4242, syn=1000)                 # SYN は見たが、最初のデータを取りこぼした(番号が合わない)
    check("最初のデータを取りこぼした接続の先頭は ID にしない", 1000135 not in core.account_aids)
    # 0187(読み違いのことがある): 1 つの接続だけでは覚えない・2 つの接続で同じ ID なら覚える
    k1, k2 = ("18.182.57.202", 5121, ME, 50010), ("18.182.57.205", 5122, ME, 50011)
    core.feed(k1, struct.pack("<HI", 0x0187, 721408))
    core.feed(k1, struct.pack("<HI", 0x0187, 721408))
    check("0187 の ID は 1 つの接続だけでは覚えない", 721408 not in core.account_aids)
    core.feed(k2, struct.pack("<HI", 0x0187, 721408))
    check("2 つの接続で同じ ID なら覚える", 721408 in core.account_aids)
    # 経験値の通信: 全体の ID にはしないが、その接続の「自分」には使う(途中から起動しても経験値は数える)
    k3 = ("18.182.57.206", 5121, ME, 50012)
    core.feed(k3, struct.pack("<HIqHH", 0x0ACC, 4444444, 100, 1, 0))
    check("経験値の通信の ID は、その接続の自分にだけ使う", 4444444 not in core.account_aids and core._c(k3).get("aid") == 4444444)


def test_clean():
    print("--- 保存してあった ID を片づける ---")
    saved = [100450, 107741, 267514, 300087, 401122, 550095, 721408, 1000135, 1000638, 1001083, 1001140, REAL2, REAL, 6294093, 11301596, 83931136, 147980288]
    with tempfile.TemporaryDirectory() as tmp:
        md_tracker.VIEW_SETTINGS_FILE = os.path.join(tmp, "表示の設定.json")
        md_tracker.ACCOUNTS_FILE = os.path.join(tmp, "accounts.json")
        md_tracker._ACC_LAST[0] = None
        json.dump({"charAcc": {"Alt@18.182.57.201": "1001140"}}, open(md_tracker.VIEW_SETTINGS_FILE, "w", encoding="utf-8"))
        core = md_core.MDCore({}, log=quiet)
        core.restore({"account_aids": saved, "char_ports": [6121, 6900, 5121],
                      "char_info": {"A@x": {"account": REAL}, "B@x": {"account": REAL}, "C@x": {"account": REAL2}, "D@x": {}}})
        check("前の版が覚えたポート(6900・5121)は使わない", core.char_ports == {6121})
        drop = md_tracker.clean_accounts(core)
        check("残るのは本物と手で決めたもの: {}".format(sorted(core.account_aids)), core.account_aids == {REAL, REAL2, 1001140})
        check("片づけたのは 14 個", len(drop) == 14)
        check("accounts.json にも残すものだけ", json.load(open(md_tracker.ACCOUNTS_FILE)) == sorted([REAL, REAL2, 1001140]))
        check("2回目は何もしない", md_tracker.clean_accounts(core) == [])
        os.remove(md_tracker.VIEW_SETTINGS_FILE)
        core2 = md_core.MDCore({}, log=quiet)
        core2.restore({"account_aids": [REAL, 721408], "char_info": {"A@x": {}}})
        check("本物の目印が1つも無いときは消さない", md_tracker.clean_accounts(core2) == [] and core2.account_aids == {REAL, 721408})
        # 片づけて ID が1つだけ残っても、アカウント不明のキャラをそのアカウントにしない(本物の2つめのアカウントを消したかもしれない)
        core3 = md_core.MDCore({}, log=quiet)
        core3.restore({"account_aids": [REAL, 267514], "chars": {"A@x": {"quests": {}, "seen": 1}, "U@x": {"quests": {}, "seen": 1}},
                       "char_info": {"A@x": {"account": REAL}, "U@x": {}}})
        md_tracker.clean_accounts(core3)
        p = md_tracker.build_payload(core3)["chars"]
        check("片づけて1つになっても、アカウント不明のキャラは不明のまま", core3.account_aids == {REAL} and p["A@x"].get("account") == REAL and "account" not in p["U@x"])
        check("片づけたことは保存される", md_core.MDCore({}, log=quiet).restore(core3.snapshot()) is None and core3.snapshot()["acc_pruned"] is True)
        core4 = md_core.MDCore({}, log=quiet)
        core4.restore({"account_aids": [REAL], "chars": {"U@x": {"quests": {}, "seen": 1}}, "char_info": {"U@x": {}}})
        check("初めから1つだけの人は今までどおり(不明のキャラもそのアカウント)", md_tracker.build_payload(core4)["chars"]["U@x"].get("account") == REAL)


def test_map_server():
    print("--- 前の版が、マップサーバーの IP をワールドとして記録していた ---")
    srv = server_core.Servers(log=quiet)
    srv.restore({"known": {"18.182.57.201": {"first": 100, "last": 300, "chars": ["Fox"]},
                           "18.182.57.202": {"first": 200, "last": 300, "chars": ["Fox"]}},
                 "names": {"18.182.57.201": "Breidablik"},
                 "addr": {"18.182.57.202:5121": "18.182.57.201", "18.182.57.202:5122": "18.182.57.202"}})
    check("マップサーバーの IP はワールドにまとめる", srv.canon("18.182.57.202") == "18.182.57.201" and [v["ip"] for v in srv.view()] == ["18.182.57.201"])
    k = ("18.182.57.202", 5121, ME, 50020)
    check("行き先として教わったマップサーバーの接続は、キャラ選択サーバーと言われても取り違えない",
          srv.new_conn(k, is_char=True) == "18.182.57.201" and list(srv.known) == ["18.182.57.201"])


test_live()
test_clean()
test_map_server()
print("失敗 {} 件".format(len(fails)) if fails else "すべて OK")
sys.exit(1 if fails else 0)
