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


with tempfile.TemporaryDirectory() as tmp:
    test_plain_merge(tmp)
    test_server_repair(tmp)
    test_startup_file(tmp)
test_other_exes()
test_single_instance()
test_show_running()
test_order()
print("失敗 {} 件".format(len(fails)) if fails else "すべて OK")
sys.exit(1 if fails else 0)
