"""歯車の「修復」と、二重起動・自動起動の調べの試験。
python tools/test_repair.py (何も書き出さない。家計簿・画面の設定・自動起動のファイルは一時フォルダ)

報告(2026-12-11 Fox): 「キャラが分裂するのがまだ治らない / 起動するとブラウザが勝手に開く / ショートカットを作って起動している /
                      歯車の中に修復する機能をつけたい」
① サーバーを分ける前の「名前」だけの記録は、「名前@サーバー」の記録がまだ無いときしか引き継がれない(md_core._claim)。
   両方できると同じキャラが2人のまま残る(Resi の記録: Fox_Eleven と Fox_Eleven@18.182.57.201)→ 修復で GID を見てまとめる
② 2つめの起動は、記録を全部読んで保存までしてから二重起動に気づいていた / 動いている方の画面がまだ開いていないと3秒でブラウザを開いていた
③ 自動起動のファイルは入れたときの exe の場所のまま → 別の場所の exe を指していたら、修復でいまの exe に直す
"""
import json, os, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import char_core  # noqa: E402
import dmg_core  # noqa: E402
import instance_check  # noqa: E402
import ledger_core  # noqa: E402
import md_core  # noqa: E402
import md_tracker  # noqa: E402
import server_core  # noqa: E402

fails = []
quiet = lambda *a: None
B1, B2, NOA = "18.182.57.201", "18.182.57.202", "18.182.57.231"


def check(label, ok):
    print(("OK  " if ok else "NG  ") + label)
    if not ok:
        fails.append(label)


def setup(tmp):
    srv = server_core.Servers(log=quiet)
    core = md_core.MDCore({}, log=quiet)
    core.qual = srv.qualify
    chars = char_core.CharCore(md=core, log=quiet)
    dmg = dmg_core.DmgCore(core, {}, log=quiet)
    led = ledger_core.Ledger(os.path.join(tmp, "家計簿.json"), chars=chars, md=core, log=quiet)
    md_tracker.SERVERS, md_tracker.CHARS, md_tracker.DMG, md_tracker.LEDGER = srv, chars, dmg, led
    srv.on_merge = lambda old, new: md_tracker.merge_server_records(core, old, new)
    md_tracker.VIEW_SETTINGS_FILE = os.path.join(tmp, "表示の設定.json")
    md_tracker.DATA_HOME = tmp                     # 修復は記録の写しを DATA_HOME で探す・バックアップも作る → 一時フォルダ
    for k in ("STATE_FILE", "CHAR_STATE_FILE", "DMG_FILE", "SERVERS_FILE", "ACCOUNTS_FILE", "LEDGER_FILE"):
        setattr(md_tracker, k, os.path.join(tmp, os.path.basename(getattr(md_tracker, k))))
    return srv, core, chars, dmg, led


def test_plain_merge(tmp):
    print("--- 「名前」だけの古い記録と「名前@サーバー」の記録に分かれたキャラ ---")
    srv, core, chars, dmg, led = setup(tmp)
    with open(md_tracker.VIEW_SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({"charColor": {"Fox_Eleven": "#111"}, "hiddenChars": ["Fox_Eleven", "Fox_Eleven@" + B1], "charOrder": ["Fox_Five", "Fox_Five@" + B1]}, f)
    core.restore({"chars": {"Fox_Eleven": {"quests": {"1": {"end": 10}}, "seen": 100},
                            "Fox_Eleven@" + B1: {"quests": {"2": {"end": 20}}, "seen": 300},
                            "Solo": {"quests": {}, "seen": 50}},
                  "char_info": {"Fox_Eleven": {"account": 7}, "Fox_Eleven@" + B1: {"account": 7, "gid": 11, "lv": 256, "lv_t": 300},
                                "Fox_Five": {"gid": 15, "lv": 234}, "Fox_Five@" + B1: {"gid": 15, "lv": 250},
                                "Fox_Nine": {"gid": 92, "lv": 98}, "Fox_Nine@" + B1: {"gid": 91, "lv": 260}, "Fox_Nine@" + NOA: {"gid": 92, "lv": 99},
                                "Twin": {"lv": 1}, "Twin@" + B1: {"gid": 1}, "Twin@" + NOA: {"gid": 2},
                                "Diff": {"gid": 5}, "Diff@" + B1: {"gid": 6}},
                  "gid_name": {"11": "Fox_Eleven@" + B1},
                  "history": [{"char": "Fox_Eleven", "map": "x", "t": 100}]})
    chars.restore({"chars": {"Fox_Eleven": {"stats": {}, "derived": {"BaseLv": 200}, "updated": 100},
                             "Fox_Eleven@" + B1: {"stats": {}, "derived": {"BaseLv": 256}, "updated": 300}}})
    dmg.stats["Fox_Eleven"] = {"prt": {"n": 1}}
    dmg.stats["Fox_Eleven@" + B1] = {"gef": {"n": 2}}
    led.rows.append({"t": 100, "c": "Fox_Eleven", "k": "npc", "d": 10, "b": 10})
    srv.restore({"known": {B1: {"first": 1}, NOA: {"first": 2}}, "names": {B1: "Breidablik", NOA: "Noatun"}})

    plan, skip = md_tracker.plan_plain_merge(core)
    check("予定: {}".format(plan), sorted(plan) == sorted([("Fox_Eleven", "Fox_Eleven@" + B1), ("Fox_Five", "Fox_Five@" + B1),
                                                           ("Fox_Nine", "Fox_Nine@" + NOA)]))
    check("まとめない: {}".format([p for p, _ in skip]), sorted(p for p, _ in skip) == ["Diff", "Twin"])
    out = md_tracker.repair_split(core, fix_startup=False)
    check("修復の結果 ok・3人", out["ok"] and len(out["merged"]) == 3)
    check("MD の記録は1人(CT は両方)", "Fox_Eleven" not in core.chars and set(map(str, core.chars["Fox_Eleven@" + B1]["quests"])) == {"1", "2"})
    check("「サーバーなし」の記録はまとめる相手がいなければ残す(次のログインで引き継ぐ)", "Solo" in core.chars)
    check("キャラの情報もまとめる(Lv は新しい方)", "Fox_Five" not in core.char_info and core.char_info["Fox_Five@" + B1]["lv"] == 250)
    check("同じ名前が2つのワールドにいるときは GID で選ぶ", "Fox_Nine" not in core.char_info and core.char_info["Fox_Nine@" + B1]["lv"] == 260)
    check("GID が違う・決まらないものは残す", "Diff" in core.char_info and "Twin" in core.char_info)
    check("入場履歴も付けかえ", core.history[0]["char"] == "Fox_Eleven@" + B1)
    check("装備は更新の新しい方", set(chars.chars) == {"Fox_Eleven@" + B1} and chars.chars["Fox_Eleven@" + B1]["derived"]["BaseLv"] == 256)
    check("被ダメはまとめる", set(dmg.stats) == {"Fox_Eleven@" + B1} and set(dmg.stats["Fox_Eleven@" + B1]) == {"prt", "gef"})
    check("家計簿も付けかえ", led.rows[0]["c"] == "Fox_Eleven@" + B1)
    v = json.load(open(md_tracker.VIEW_SETTINGS_FILE, encoding="utf-8"))
    check("画面の設定も付けかえ(重なりは1つに)", v["charColor"] == {"Fox_Eleven@" + B1: "#111"} and v["hiddenChars"] == ["Fox_Eleven@" + B1]
          and v["charOrder"] == ["Fox_Five@" + B1])
    out2 = md_tracker.repair_split(core, fix_startup=False)
    check("2回目は何もしない", out2["merged"] == [] and out2["records"] == 0)


def test_server_repair(tmp):
    print("--- 修復でサーバーのまとめ直し(起動時と同じ処理)を手で走らせる ---")
    srv, core, chars, dmg, led = setup(tmp)
    with open(md_tracker.VIEW_SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({}, f)
    core.restore({"chars": {"Fox@" + B1: {"quests": {}, "seen": 1}, "Fox@" + B2: {"quests": {"9": {"end": 9}}, "seen": 2}}})
    # 起動時のまとめ(restore)の前に on_merge が無かった・保存しそこねた、など記録だけ残っている形
    srv.known = {B1: {"first": 1}, B2: {"first": 2}}
    srv.names = {B1: "Breidablik", B2: "Breidablik"}
    out = md_tracker.repair_split(core, fix_startup=False)
    check("同じワールド名の IP をまとめて記録も付けかえ: {}".format(sorted(core.chars)),
          sorted(core.chars) == ["Fox@" + B1] and out["servers_after"] == 1 and out["records"] >= 1)


def test_startup_file(tmp):
    print("--- 自動起動のファイル(Fox_MD_Tracker.vbs)の行き先 ---")
    p = os.path.join(tmp, "Fox_MD_Tracker.vbs")
    exe = r"C:\Users\x\Desktop\Fox_MD_Tracker\Fox_MD_Tracker.exe"
    with open(p, "w", encoding="utf-16") as f:          # tray.set_startup と同じ書き方
        f.write('CreateObject("WScript.Shell").Run """{}"" --hidden", 0, False\r\n'.format(exe))
    check("行き先を読める", instance_check.read_startup(p) == exe)
    check("同じ exe なら ok", instance_check.startup_status(exe=exe.upper(), path=p) == {"on": True, "target": exe, "ok": True})
    st = instance_check.startup_status(exe=r"D:\新しいフォルダ\Fox_MD_Tracker.exe", path=p)
    check("別の場所の exe なら ok でない", st["on"] and not st["ok"])
    check("ファイルが無ければ「なし」で ok", instance_check.startup_status(exe=exe, path=os.path.join(tmp, "none.vbs")) == {"on": False, "target": "", "ok": True})
    with open(p, "wb") as f:
        f.write(b"\x00\x01garbage")
    check("読めない形なら行き先は空(ok でない)", instance_check.read_startup(p) == "" and not instance_check.startup_status(exe=exe, path=p)["ok"])


def test_other_exes():
    print("--- 別の場所で動いている exe を見つける(Windows のみ) ---")
    if os.name != "nt":
        print("(Windows でないので飛ばします)")
        return
    name = os.path.basename(sys.executable)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    try:
        time.sleep(0.5)
        same = instance_check.other_exes(exe=sys.executable, name=name)        # この PC のほかの python は出てもよい
        check("同じ場所の exe は数えない", not any(instance_check.same_path(f, sys.executable) for f in same))
        found = instance_check.other_exes(exe=r"C:\どこか別\x.exe", name=name)
        check("別の場所として見える: {}".format(found), any(instance_check.same_path(f, sys.executable) for f in found) and len(found) == len(set(map(os.path.normcase, found))))
    finally:
        child.kill()


def test_single_instance():
    print("--- 二重起動の防止(mutex) ---")
    if os.name != "nt":
        print("(Windows でないので飛ばします)")
        return
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    mx = "Local\\Fox_MD_Tracker_test_{}".format(os.getpid())      # 本物のツールが動いている PC でも試せるように、試験用の名前
    code = ("import sys, time; sys.path.insert(0, r'{}'); import md_tracker as m; m.MUTEX_NAME = r'{}'; print(m.single_instance(), flush=True); "
            "time.sleep(float(sys.argv[1]))").format(root, mx)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    a = subprocess.Popen([sys.executable, "-c", code, "6"], stdout=subprocess.PIPE, text=True, env=env)
    try:
        first = a.stdout.readline().strip()
        b = subprocess.run([sys.executable, "-c", code, "0"], stdout=subprocess.PIPE, text=True, env=env, timeout=60)
        check("1つめは動く({})・2つめは「もう動いています」({})".format(first, b.stdout.strip()), first == "True" and b.stdout.strip() == "False")
    finally:
        a.kill()


def test_show_running():
    print("--- 2つめの起動: 動いている方の画面が開いていなくても、ブラウザを勝手に開かない ---")
    opened, tries = [], []
    real = (md_tracker.urllib.request.urlopen, md_tracker.time.sleep, md_tracker.open_browser, md_tracker.GUI)

    def no_server(*a, **k):
        tries.append(1)
        raise OSError("connection refused")
    md_tracker.urllib.request.urlopen = no_server
    md_tracker.time.sleep = lambda s: None
    md_tracker.open_browser = lambda: opened.append(1)
    md_tracker.GUI = False
    try:
        md_tracker.show_running()
    finally:
        md_tracker.urllib.request.urlopen, md_tracker.time.sleep, md_tracker.open_browser, md_tracker.GUI = real
    check("20回(約20秒)まで待つ: {}回".format(len(tries)), len(tries) == 20)
    check("ブラウザは開かない", opened == [])


def test_order():
    print("--- 二重起動の確認は記録を読む前 ---")
    src = open(md_tracker.__file__, encoding="utf-8").read()
    main = src[src.index("def main():"):]
    check("single_instance が load_state より前", main.index("single_instance()") < main.index("load_state(core)"))


def test_read_guard(tmp):
    print("--- 記録が読めないとき: 理由ごとの対処。元の中身は上書きしない ---")
    import store_guard
    logs = []
    nosleep = lambda s: None

    def put(path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def raising(path, errs, then=open):
        """最初の len(errs) 回は errs のエラー(winerror つき OSError)を出し、そのあとは本物の open"""
        n = [0]

        def op(p, mode="r", **kw):
            if os.path.abspath(p) == os.path.abspath(path) and n[0] < len(errs):
                n[0] += 1
                e = OSError(errs[n[0] - 1], "test")
                e.winerror = errs[n[0] - 1]
                raise e
            return then(p, mode, **kw)
        return op, n

    p = os.path.join(tmp, "md_state.json")
    # ① 無い
    check("無いファイルは missing", store_guard.read_json(p, log=logs.append) == (None, "missing"))
    put(p + ".tmp", '{"chars": {"T": {}}}')
    check("無くて保存の途中の .tmp が読めれば、それを使う",
          store_guard.read_json(p, log=logs.append) == ({"chars": {"T": {}}}, "restored") and os.path.exists(p) and not os.path.exists(p + ".tmp"))
    put(p, '{"chars": {"A": {}}}')
    check("読めれば ok", store_guard.read_json(p, log=logs.append, backup=False) == ({"chars": {"A": {}}}, "ok"))
    # ② ほかのプロセスが開いている(32 共有違反): 待てば読める。中身はそのまま・よけない
    op, n = raising(p, [32, 32, 33])
    waits = []
    check("書き込み中(エラー 32・33)は待ってから読む", store_guard.read_json(p, log=logs.append, opener=op, sleep=waits.append, backup=False)
          == ({"chars": {"A": {}}}, "ok") and waits == [0.25, 0.5, 1])
    op, n = raising(p, [32] * 20)
    waits = []
    st = store_guard.read_json(p, log=logs.append, opener=op, sleep=waits.append)[1]
    check("ずっと開けなければ blocked(合計 {} 秒待つ)・ファイルはそのまま".format(sum(waits)),
          st == "blocked" and store_guard.blocked(p) and os.path.exists(p) and sum(waits) < 10 and not os.path.isdir(os.path.join(tmp, store_guard.ASIDE_DIR)))
    store_guard.BLOCKED.clear()
    # ③ クラウドのみ: 開く処理が取り寄せを待つので、OneDrive が動いていない・ネットが無いは待たずに blocked
    for code in (362, 388):
        op, n = raising(p, [code] * 5)
        waits = []
        st = store_guard.read_json(p, log=logs.append, opener=op, sleep=waits.append)[1]
        check("クラウドのみでエラー {} は待たずに blocked(よけない・新しく作らない)".format(code),
              st == "blocked" and waits == [] and n[0] == 1 and os.path.exists(p))
        store_guard.BLOCKED.clear()
    op, n = raising(p, [389])
    waits = []
    check("取り寄せの失敗(389)は 3 秒あけて取り直す", store_guard.read_json(p, log=logs.append, opener=op, sleep=waits.append, backup=False)
          == ({"chars": {"A": {}}}, "ok") and waits == [3])
    op, n = raising(p, [389] * 5)
    st = store_guard.read_json(p, log=logs.append, opener=op, sleep=nosleep)[1]
    check("取り直してもだめなら blocked(2回まで)", st == "blocked" and n[0] == 3)
    store_guard.BLOCKED.clear()
    # ④ 壊れている: 1回だけ読み直す(直接書くファイルの書きかけ)
    put(p, '{"chars": {"A"')
    cnt = [0]

    def write_done(s):
        cnt[0] += 1
        put(p, '{"chars": {"B": {}}}')
    check("壊れていたら 0.5 秒あけて1回だけ読み直す", store_guard.read_json(p, log=logs.append, sleep=write_done, backup=False)
          == ({"chars": {"B": {}}}, "ok") and cnt[0] == 1)
    # 壊れたまま → 記録のバックアップから戻す(壊れたものはよける)
    store_guard.keep_backup(p)
    bk = os.path.join(tmp, store_guard.BACKUP_DIR, "md_state.json")
    check("読めたときに「記録のバックアップ」をとる", json.load(open(bk, encoding="utf-8")) == {"chars": {"B": {}}})
    put(p, "\x00" * 50)          # 停電・強制終了で NUL だけ
    d, st = store_guard.read_json(p, log=logs.append, sleep=nosleep)
    side = os.listdir(os.path.join(tmp, store_guard.ASIDE_DIR))
    check("壊れていればバックアップから戻す・壊れたものはよける: {}".format(side),
          st == "restored" and d == {"chars": {"B": {}}} and json.load(open(p, encoding="utf-8")) == d and len(side) == 1)
    # 「同期前のバックアップ」のほうが新しければそちら
    sb = os.path.join(tmp, "同期前のバックアップ", "20991231_000000")
    os.makedirs(sb)
    put(os.path.join(sb, "md_state.json"), '{"chars": {"C": {}}}')
    os.utime(bk, (1, 1))
    put(p, "{")
    check("一番新しい読めるバックアップから戻す", store_guard.read_json(p, log=logs.append, sleep=nosleep)[0] == {"chars": {"C": {}}})
    # バックアップが無い → よけて新しく
    q2 = os.path.join(tmp, "被ダメ記録.json")
    put(q2, '{"broken')
    d, st = store_guard.read_json(q2, log=logs.append, sleep=nosleep)
    check("バックアップが無ければ、よけて新しく(aside)", st == "aside" and d is None and not os.path.exists(q2))
    check("よけた写しは修復の対象に見える", "被ダメ記録.json" in [b for b, _ in store_guard.find_copies(tmp, ["被ダメ記録.json"])])
    # 衝突コピーを読むとき(restore=False)は、よけも戻しもしない
    put(q2, "{")
    check("写しを読むときは corrupt を返すだけ", store_guard.read_json(q2, restore=False, backup=False, sleep=nosleep) == (None, "corrupt") and open(q2).read() == "{")
    # よけることもできない → この起動の間は書かない
    q = os.path.join(tmp, "サーバー.json")
    put(q, "{")
    real = store_guard.os.replace

    def no_move(a, b):
        raise PermissionError("locked")
    store_guard.os.replace = no_move
    try:
        st = store_guard.read_json(q, log=logs.append, sleep=nosleep)[1]
    finally:
        store_guard.os.replace = real
    check("よけられなければ blocked", st == "blocked" and store_guard.blocked(q))
    md_tracker.SERVERS_FILE = q
    md_tracker.SERVERS = server_core.Servers(log=quiet)
    md_tracker.SERVERS.known = {B1: {"first": 1}}
    md_tracker.save_servers()
    check("blocked のファイルは保存で上書きしない(元の中身のまま・一時ファイルも残さない)",
          open(q, encoding="utf-8").read() == "{" and not os.path.exists(q + ".tmp"))
    store_guard.BLOCKED.clear()
    os.remove(q)
    check("OneDrive の中か(環境変数)", store_guard.onedrive_root(r"C:\Users\u\OneDrive\デスクトップ\Fox_MD_Tracker", env={"OneDrive": r"C:\Users\u\OneDrive"}) == r"C:\Users\u\OneDrive")
    check("OneDrive の中か(フォルダ名・会社用)", store_guard.onedrive_root(r"C:\Users\u\OneDrive - Contoso\Desktop\x", env={}) == r"C:\Users\u\OneDrive - Contoso")
    check("OneDrive の外", store_guard.onedrive_root(r"C:\Fox_MD_Tracker", env={"OneDrive": r"C:\Users\u\OneDrive"}) == "")
    check("ふつうのファイルはクラウドのみではない", not store_guard.is_cloud_only(md_tracker.__file__))
    if os.name == "nt":
        pin = os.path.join(tmp, "pin.json")
        put(pin, "{}")
        store_guard.pin_local([pin])
        check("「常にこのデバイスに保持」を付けても中身はそのまま", os.stat(pin).st_file_attributes & store_guard.ATTR_PINNED and open(pin).read() == "{}")
        os.remove(pin)
    for x in (p, q2):
        if os.path.exists(x):
            os.remove(x)
    import shutil
    for dname in (store_guard.ASIDE_DIR, store_guard.BACKUP_DIR, "同期前のバックアップ"):
        shutil.rmtree(os.path.join(tmp, dname), ignore_errors=True)


def test_find_copies(tmp):
    print("--- 衝突コピーの見つけ方 ---")
    import store_guard
    d = os.path.join(tmp, "copies")
    os.makedirs(os.path.join(d, store_guard.ASIDE_DIR))
    for f in ("md_state.json", "md_state-DESKTOP-ABC.json", "md_state-DESKTOP-ABC-2.json", "md_state (1).json", "md_state.json.tmp",
              "md_state_backup.json", "char_state-PC.json", "被ダメ記録-PC.json", "サーバー-PC.json"):
        open(os.path.join(d, f), "w").close()
    open(os.path.join(d, store_guard.ASIDE_DIR, "md_state_20261211_101010.json"), "w").close()
    got = sorted(os.path.relpath(p, d) for _, p in store_guard.find_copies(d, ["md_state.json", "char_state.json", "被ダメ記録.json", "サーバー.json"]))
    want = sorted(["md_state-DESKTOP-ABC.json", "md_state-DESKTOP-ABC-2.json", "md_state (1).json", "char_state-PC.json", "被ダメ記録-PC.json",
                   "サーバー-PC.json", os.path.join(store_guard.ASIDE_DIR, "md_state_20261211_101010.json")])
    check("衝突コピー・(1)・よけた記録を見つけ、.tmp や別名は拾わない: {}".format(got), got == want)


def test_merge_copies(tmp):
    print("--- 修復で衝突コピーをまとめる(OneDrive が作った md_state-PC名.json など) ---")
    import store_guard
    d = os.path.join(tmp, "merge")
    os.makedirs(d)
    srv, core, chars, dmg, led = setup(d)
    with open(md_tracker.VIEW_SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({}, f)
    srv.restore({"known": {B1: {"first": 1}}, "names": {B1: "Breidablik"}})
    core.restore({"chars": {"A@" + B1: {"quests": {"1": {"end": 10}}, "seen": 100}}, "char_info": {"A@" + B1: {"gid": 1, "lv": 200, "lv_t": 100}}})
    chars.restore({"chars": {"A@" + B1: {"stats": {}, "derived": {"BaseLv": 200}, "updated": 100}}})
    # 衝突コピー: A はもっと新しい記録、B はマップサーバーの IP(.202)で記録されていた
    json.dump({"chars": {"A@" + B1: {"quests": {"2": {"end": 20}}, "seen": 300}, "B@" + B2: {"quests": {"3": {"end": 30}}, "seen": 200}},
               "char_info": {"A@" + B1: {"gid": 1, "lv": 210, "lv_t": 300}, "B@" + B2: {"gid": 2}},
               "history": [{"char": "B@" + B2, "map": "m", "t": 200}]},
              open(os.path.join(d, "md_state-OTHERPC.json"), "w", encoding="utf-8"))
    json.dump({"chars": {"B@" + B2: {"stats": {}, "derived": {"BaseLv": 99}, "updated": 200}}},
              open(os.path.join(d, "char_state-OTHERPC.json"), "w", encoding="utf-8"))
    json.dump({"known": {B2: {"first": 5}}, "names": {}, "addr": {B2 + ":5121": B1}},
              open(os.path.join(d, "サーバー-OTHERPC.json"), "w", encoding="utf-8"))
    out = md_tracker.repair_split(core, fix_startup=False)
    check("写しを3つまとめた: {}".format(out["copies"]), len(out["copies"]) == 3 and all("error" not in c for c in out["copies"]))
    check("同じキャラは CT を両方・Lv は新しい方", set(map(str, core.chars["A@" + B1]["quests"])) == {"1", "2"} and core.char_info["A@" + B1]["lv"] == 210)
    check("写しにだけいたキャラも入り、マップサーバーの IP は Breidablik へまとまる: {}".format(sorted(core.chars)),
          sorted(core.chars) == ["A@" + B1, "B@" + B1] and "B@" + B1 in chars.chars and core.history[-1]["char"] == "B@" + B1)
    left = sorted(os.listdir(d))
    check("まとめた写しは「まとめ済みの写し」へ移す(消さない): {}".format(left), not any("OTHERPC" in f for f in left)
          and len(os.listdir(os.path.join(d, store_guard.MERGED_DIR))) == 3)
    check("書きかえる前のバックアップを取る", os.path.isdir(os.path.join(d, "同期前のバックアップ")))
    check("2回目は写しなし", md_tracker.repair_split(core, fix_startup=False)["copies"] == [])
    # サーバーの一覧に無い IP(.204)が記録にだけ残っている。行き先の表では Breidablik のマップサーバー
    B4 = "18.182.57.204"
    core.chars["C@" + B4] = {"quests": {}, "seen": 1}
    srv.addr[B4 + ":5130"] = B1
    md_tracker.repair_split(core, fix_startup=False)
    check("記録にだけ残るマップサーバーの IP も行き先の表でまとめる", "C@" + B1 in core.chars and "C@" + B4 not in core.chars)
    core.chars["D@18.182.57.99"] = {"quests": {}, "seen": 1}
    md_tracker.repair_split(core, fix_startup=False)
    check("行き先の表に無い IP はそのまま", "D@18.182.57.99" in core.chars)
    # 行き先の表に無いが、名前も GID も同じキャラが Breidablik にいる → 同じワールド
    core.chars["E@" + B1] = {"quests": {}, "seen": 1}
    core.chars["E@18.182.57.98"] = {"quests": {}, "seen": 2}
    core.char_info["E@" + B1] = {"gid": 777}
    core.char_info["E@18.182.57.98"] = {"gid": 777}
    md_tracker.repair_split(core, fix_startup=False)
    check("名前と GID が同じキャラがいる IP はそのワールドへまとめる", "E@" + B1 in core.chars and "E@18.182.57.98" not in core.chars)
    core.chars["F@" + B1] = {"quests": {}, "seen": 1}
    core.chars["F@18.182.57.97"] = {"quests": {}, "seen": 2}
    core.char_info["F@" + B1] = {"gid": 1}
    core.char_info["F@18.182.57.97"] = {"gid": 2}
    md_tracker.repair_split(core, fix_startup=False)
    check("GID がちがえばまとめない", "F@18.182.57.97" in core.chars)


def test_unreadable_then_repair(tmp):
    print("--- 起動時に読めなかった記録を、修復で取り戻す ---")
    d = os.path.join(tmp, "unread")
    os.makedirs(d)
    srv, core, chars, dmg, led = setup(d)
    with open(md_tracker.VIEW_SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({}, f)
    full = {"chars": {"Old@" + B1: {"quests": {"7": {"end": 70}}, "seen": 50}}}
    with open(md_tracker.STATE_FILE, "w", encoding="utf-8") as f:
        f.write(json.dumps(full)[:-3])               # 同期の最中で途中までしか読めない
    real = md_tracker.store_guard.time.sleep
    md_tracker.store_guard.time.sleep = lambda s: None
    try:
        md_tracker.load_state(core)
    finally:
        md_tracker.store_guard.time.sleep = real
    check("読めない → 空で始めるが、元のファイルはよけてある", core.chars == {} and not os.path.exists(md_tracker.STATE_FILE))
    aside = os.path.join(d, md_tracker.store_guard.ASIDE_DIR)
    f0 = os.path.join(aside, os.listdir(aside)[0])
    with open(f0, "w", encoding="utf-8") as f:       # 同期が終わって中身が読めるようになった
        json.dump(full, f)
    core.restore({"chars": {"New@" + B1: {"quests": {}, "seen": 60}}})
    md_tracker.save_state(core)
    out = md_tracker.repair_split(core, fix_startup=False)
    check("修復で読めなかった記録も戻る: {}".format(sorted(core.chars)), sorted(core.chars) == ["New@" + B1, "Old@" + B1] and len(out["copies"]) == 1)

    print("--- レビューの指摘: 行き先が書けないときはまとめない・壊れた写しは片づける・家計簿を2回目の失敗で上書きしない ---")
    sg = md_tracker.store_guard
    cp = os.path.join(d, "md_state-PC2.json")
    with open(cp, "w", encoding="utf-8") as f:
        json.dump({"chars": {"Z@" + B1: {"quests": {}, "seen": 1}}}, f)
    sg.BLOCKED.add(os.path.abspath(md_tracker.STATE_FILE))
    try:
        out = md_tracker.merge_record_copies(core)
    finally:
        sg.BLOCKED.clear()
    check("md_state.json が書けない起動では、写しをまとめず移さない", "Z@" + B1 not in core.chars and os.path.exists(cp) and "error" in out[0])
    real_chars = md_tracker.CHARS
    cc = os.path.join(d, "char_state-PC2.json")
    with open(cc, "w", encoding="utf-8") as f:
        json.dump({"chars": {}}, f)
    md_tracker.CHARS = None
    try:
        out = md_tracker.merge_record_copies(core)
    finally:
        md_tracker.CHARS = real_chars
    check("キャラの記録が読み込めていない起動では、char_state の写しを移さない", os.path.exists(cc))
    os.remove(cc)
    with open(cp, "w", encoding="utf-8") as f:
        f.write("{broken")
    out = md_tracker.merge_record_copies(core)
    check("壊れた写しは「壊れていた写し」へ片づけ、次は出ない",
          not os.path.exists(cp) and os.path.isdir(os.path.join(d, sg.MERGED_DIR, "壊れていた写し")) and md_tracker.merge_record_copies(core) == [])
    import ledger_core as lc
    lp = os.path.join(d, "家計簿_bom.json")
    with open(lp, "w", encoding="utf-8-sig") as f:
        json.dump({"rows": [{"t": 9e9, "x": 1}]}, f)
    led2 = lc.Ledger(lp, log=quiet)
    check("BOM つきの家計簿も読める", len(led2.rows) == 1 and not led2._load_failed)
    with open(lp, "w", encoding="utf-8") as f:
        f.write("{x")
    led3 = lc.Ledger(lp, log=quiet)
    led3._dirty = True
    led3.save(force=True)
    asd = os.path.join(d, sg.ASIDE_DIR)
    kept = [f for f in (os.listdir(asd) if os.path.isdir(asd) else []) if f.startswith("家計簿_bom")]
    check("壊れた家計簿は、バックアップが無ければ「読めなかった記録」へよけて新しく始める(元の中身は消さない)",
          len(kept) == 1 and open(os.path.join(asd, kept[0]), encoding="utf-8").read() == "{x" and not led3._load_failed)


with tempfile.TemporaryDirectory() as tmp:
    test_plain_merge(tmp)
    test_server_repair(tmp)
    test_startup_file(tmp)
    test_read_guard(tmp)
    test_find_copies(tmp)
    test_merge_copies(tmp)
    test_unreadable_then_repair(tmp)
test_other_exes()
test_single_instance()
test_show_running()
test_order()
print("失敗 {} 件".format(len(fails)) if fails else "すべて OK")
sys.exit(1 if fails else 0)
