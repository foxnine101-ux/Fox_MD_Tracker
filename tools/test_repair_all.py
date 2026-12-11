"""歯車の「修復」= トラッカーの全機能のデータを点検して直す、の試験。
python tools/test_repair_all.py [本物の記録の写しのフォルダ]   (何も書き出さない。すべて一時フォルダ)
  本物の記録の写し: 省略すると C:\\GoogleDrive\\Claude\\Fox_dev_data\\Fox_MD_Tracker(あれば)。無ければ作りものの記録で試す。
  設定.json・利用キー.json(送信キー・利用キーが入る)は、写しても開かない。作りものの中身を使う。

見ること:
 A. 部品(store_guard): 形の検査・バックアップの世代・書く前の blocked・SQLite の整合性チェックと戻し・道のり記録の壊れた行
 B. 点検エンジン(repair_core): 機能ごとに「問題なし/直した/直せない(理由)」・元を上書きしない
 C. 全機能の通し(md_tracker.repair_specs): 本物の記録の写しで、全ファイルを壊して、直るか・中身が戻るか・2回目は何もしないか
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import store_guard as sg  # noqa: E402
import repair_core as rc  # noqa: E402

fails = []
quiet = lambda *a: None


def check(label, ok, extra=""):
    print(("OK  " if ok else "NG  ") + label + ((" " + str(extra)) if (extra and not ok) else ""))
    if not ok:
        fails.append(label)


def put(path, text, enc="utf-8"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding=enc) as f:
        f.write(text)


def rd(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def corrupt(path):
    """JSON として読めない形にする(途中で切れた+ごみ)"""
    with open(path, "rb") as f:
        b = f.read()
    with open(path, "wb") as f:
        f.write(b[: max(1, len(b) // 2)] + b"\x00\x00{,,")


def reset():
    sg.BLOCKED.clear()
    sg.STATE.clear()


# =====================================================================
def test_guard(tmp):
    print("--- A. 部品: 形の検査・バックアップの世代・書く前の blocked ---")
    reset()
    p = os.path.join(tmp, "a.json")
    put(p, "[1,2]")
    d, st = sg.read_json(p, log=quiet, validate=lambda x: isinstance(x, dict))
    check("形が違う(辞書のはずが配列)は壊れている扱い → よけて新しく(バックアップ無し)", st == "aside" and not os.path.exists(p), st)
    put(p, '{"x": 1}')
    d, st = sg.read_json(p, log=quiet, validate=lambda x: isinstance(x, dict))
    check("形が合えば ok・STATE に覚える", st == "ok" and sg.STATE[os.path.abspath(p)] == "ok")
    bk = os.path.join(tmp, sg.BACKUP_DIR, "a.json")
    check("読めたらバックアップを取る", os.path.exists(bk))
    # 世代: 12 時間たったら、新しいバックアップ・1つ前は .prev
    os.utime(bk, (time.time() - 13 * 3600,) * 2)
    put(p, '{"x": 2}')
    sg.read_json(p, log=quiet)
    check("12時間たつと新しいバックアップ・古い方は .prev に残る", rd(bk) == '{"x": 2}' and rd(bk + ".prev") == '{"x": 1}')
    # 壊れたものはバックアップしない(良いバックアップを潰さない)
    os.utime(bk, (time.time() - 13 * 3600,) * 2)
    put(p, '{"x": ')
    check("壊れたファイルはバックアップに写さない", sg.keep_backup(p, validate=lambda x: isinstance(x, dict)) is False and rd(bk) == '{"x": 2}')
    d, st = sg.read_json(p, log=quiet)
    check("壊れていたら、一番新しい読めるバックアップから戻す・壊れたものは読めなかった記録へ", st == "restored" and d == {"x": 2}
          and any(f.startswith("a_") for f in os.listdir(os.path.join(tmp, sg.ASIDE_DIR))))
    os.remove(bk)
    put(bk + ".prev", '{"x": 0}')
    put(p, "{bad")
    d, st = sg.read_json(p, log=quiet)
    check("新しい方が無くても、1つ前の世代(.prev)から戻す", st == "restored" and d == {"x": 0})
    # write_text
    q = os.path.join(tmp, "w.json")
    check("write_text は書く", sg.write_text(q, "{}") is True and rd(q) == "{}" and not os.path.exists(q + ".tmp"))
    sg.BLOCKED.add(os.path.abspath(q))
    check("blocked のファイルには書かない・元のまま", sg.write_text(q, '{"new":1}') is False and rd(q) == "{}")
    reset()

    print("--- A. 部品: SQLite の整合性チェック・動いたままのバックアップ・戻し・救出 ---")
    db = os.path.join(tmp, "t.db")

    def mk(path, n=300):
        c = sqlite3.connect(path)
        c.execute("CREATE TABLE hits(id INTEGER PRIMARY KEY, md TEXT, note TEXT)")
        c.execute("CREATE TABLE packs(md TEXT PRIMARY KEY, label TEXT)")
        c.executemany("INSERT INTO hits(md, note) VALUES(?,?)", [("m", "n" * 80 + str(i)) for i in range(n)])
        c.execute("INSERT INTO packs VALUES('m','x')")
        c.commit()
        return c
    con = mk(db)
    check("正常な DB は整合性チェックを通る", sg.sqlite_check(db) == (True, ""))
    check("無い DB は問題なし", sg.sqlite_check(os.path.join(tmp, "none.db")) == (True, ""))
    check("開いたまま(書き込み接続あり)でバックアップが取れる", sg.sqlite_backup(db, conn=con, force=True) is True
          and sg.sqlite_check(os.path.join(tmp, sg.BACKUP_DIR, "t.db"))[0])
    check("12時間以内は取り直さない", sg.sqlite_backup(db, conn=con) is False)
    con.close()
    with open(db, "r+b") as f:        # 途中のページを壊す(ファイルは開けるが、中身がおかしい)
        for pg in (2, 3, 4):
            f.seek(4096 * pg + 100)
            f.write(b"\xff" * 3000)
    ok, why = sg.sqlite_check(db)
    check("途中が壊れた DB は整合性チェックで見つかる", ok is False, why)
    r = sg.sqlite_recover(db, log=quiet)
    c2 = sqlite3.connect(db)
    check("壊れたら、バックアップから戻す(行数が戻る)・壊れたものはよける", r[0] == "restored" and c2.execute("SELECT COUNT(*) FROM hits").fetchone()[0] == 300
          and any(f.startswith("t_") for f in os.listdir(os.path.join(tmp, sg.ASIDE_DIR))), r)
    c2.close()
    with open(db, "wb") as f:
        f.write(b"this is not a database" * 50)
    check("SQLite でないファイルも見つかる", sg.sqlite_check(db)[0] is False)
    shutil.rmtree(os.path.join(tmp, sg.BACKUP_DIR))
    r = sg.sqlite_recover(db, log=quiet)
    check("バックアップも救出も無理なら、よけて新しく始める(消さない)", r[0] == "aside" and not os.path.exists(db), r)
    # 救出: 一部だけ壊れた DB をバックアップ無しで
    con = mk(db, 2000)
    con.close()
    size = os.path.getsize(db)
    with open(db, "r+b") as f:
        f.seek(size - 4096 * 3)
        f.write(b"\xff" * 4096 * 2)
    ok, _ = sg.sqlite_check(db)
    r = sg.sqlite_recover(db, log=quiet)
    if ok:
        check("(壊し方が整合性に出なかった)", True)
    else:
        c3 = sqlite3.connect(db)
        n = c3.execute("SELECT COUNT(*) FROM hits").fetchone()[0] if r[0] == "salvaged" else -1
        c3.close()
        check("バックアップが無く一部だけ壊れていれば、読めた行だけ救出する(0 行より多い・元の行数以下)",
              r[0] == "salvaged" and 0 < n <= 2000 and sg.sqlite_check(db)[0], (r, n))

    # 書き込みの途中で止まった DB(hot journal)は、壊れているのではなく、SQLite が自分で取り消せる → 壊れた扱いにしない(古いバックアップへ戻さない)
    hj = os.path.join(tmp, "h.db")
    c = sqlite3.connect(hj)
    c.execute("CREATE TABLE x(a)")
    c.executemany("INSERT INTO x VALUES(?)", [(i,) for i in range(3000)])
    c.commit()
    c.close()
    import subprocess
    subprocess.run([sys.executable, "-c", "import sqlite3,os\nc=sqlite3.connect(r'{}', isolation_level=None)\nc.execute('PRAGMA cache_size=10')\nc.execute('begin')\n"
                    "[c.execute('insert into x values(?)',(i,)) for i in range(20000)]\nos._exit(0)".format(hj)], check=False)
    had = os.path.exists(hj + "-journal")
    c = sqlite3.connect(hj)
    ok = sg.sqlite_check(hj)[0]
    n = sqlite3.connect(hj).execute("SELECT COUNT(*) FROM x").fetchone()[0]
    check("書き込みの途中で止まった DB(書きかけ)は、壊れた扱いにせず取り消して問題なし(journal 有り: {})".format(had), ok and n == 3000, (ok, n))
    c.close()

    print("--- A. 部品: 道のり記録(1行1記録)の壊れた行 ---")
    jl = os.path.join(tmp, "loc", "2026-12-12.jsonl")
    put(jl, '{"a":1}\n{"a":2}\n{"a":3', )
    n, bad = sg.jsonl_check(jl)
    check("途中で切れた最後の行を見つける", n == 3 and bad == [3], (n, bad))
    keep, drop, dst = sg.jsonl_fix(jl)
    check("壊れた行だけ除く・元はよける(消さない)", (keep, drop) == (2, 1) and rd(jl) == '{"a":1}\n{"a":2}\n' and rd(dst).endswith('{"a":3'), (keep, drop))
    check("直ったあとは壊れた行なし", sg.jsonl_check(jl) == (2, []))


# =====================================================================
class Fake(object):
    """メモリの中の記録を持つ作りもの(Market などの代わり)"""
    def __init__(self, path):
        self.path = path
        self.data = {}
        self.writes = 0
        self.loaded = 0
        self.load()

    def load(self):
        self.loaded += 1
        d, st = sg.read_json(self.path, log=quiet, validate=lambda x: isinstance(x, dict))
        self.data = d if st in ("ok", "restored") else {}

    def save(self):
        self.writes += 1
        sg.write_text(self.path, json.dumps(self.data))


def test_engine(tmp):
    print("--- B. 点検エンジン: 理由ごとに 問題なし / 直した / 直せない ---")
    reset()
    S, F = rc.Spec, rc.Feature
    isd = lambda x: isinstance(x, dict)

    def one(sp, fix=True):
        return rc.run_feature(F("t", "試験", [sp]), fix)

    # 無い
    p = os.path.join(tmp, "e1.json")
    r = one(S(p, validate=isd))
    check("まだ無いファイルは問題なし", r["status"] == "ok")
    # 正常
    fk = Fake(p)
    fk.data = {"k": 1}
    fk.save()
    reset()
    fk = Fake(p)
    sp = S(p, validate=isd, resave=fk.save, reload=fk.load)
    check("正常なら問題なし(バックアップも取る)", one(sp)["status"] == "ok" and os.path.exists(os.path.join(tmp, sg.BACKUP_DIR, "e1.json")))
    # 起動で読めたあとに壊れた → メモリから書き直す(バックアップより新しい)
    fk.data = {"k": 2}
    corrupt(p)
    r = one(sp, fix=False)
    before = open(p, "rb").read()
    r = one(sp, fix=False)
    check("下見はファイルを変えない", open(p, "rb").read() == before and r["status"] == "todo")
    r = one(sp)
    check("起動で読めたファイルが壊れたら、壊れたものをよけて、メモリの最新で書き直す", r["status"] == "fixed" and json.loads(rd(p)) == {"k": 2}
          and any(f.startswith("e1_") for f in os.listdir(os.path.join(tmp, sg.ASIDE_DIR))), r)
    check("2回目は問題なし(何度押しても同じ)", one(sp)["status"] == "ok")
    # 起動で読めなかった(aside)→ メモリは空 → バックアップから戻して reload
    reset()
    sg.STATE[os.path.abspath(p)] = "aside"
    corrupt(p)
    fk2 = Fake.__new__(Fake)
    fk2.path, fk2.data, fk2.writes, fk2.loaded = p, {}, 0, 0
    sp2 = S(p, validate=isd, resave=fk2.save, reload=fk2.load)
    bk = os.path.join(tmp, sg.BACKUP_DIR, "e1.json")
    put(bk, '{"k": 1}')
    r = one(sp2)
    check("起動で読めていなかったときは、バックアップから戻して、メモリへ読み込む", r["status"] == "fixed" and fk2.data == {"k": 1} and json.loads(rd(p)) == {"k": 1}, (r, fk2.data))
    # 消えた
    os.remove(p)
    reset()
    sg.STATE[os.path.abspath(p)] = "missing"
    r = one(sp2)
    check("ファイルが消えていて、バックアップがあれば戻す", r["status"] == "fixed" and os.path.exists(p), r)
    # 戻せない
    p3 = os.path.join(tmp, "e3.json")
    put(p3, '{"a": 1}')
    corrupt(p3)
    reset()
    r = one(S(p3, validate=isd, stateless=True))
    check("壊れていて使えるバックアップが無い → 直せない(理由つき)・壊れたものは残してある", r["status"] == "failed" and "バックアップ" in r["reason"]
          and any(f.startswith("e3_") for f in os.listdir(os.path.join(tmp, sg.ASIDE_DIR))), r)
    p4 = os.path.join(tmp, "e4.json")
    put(p4, '{"a": 1}')
    corrupt(p4)
    r = one(S(p4, validate=isd, stateless=True, regenerable=True))
    check("取り直せるデータ(キャッシュなど)は、作り直しで「直した」", r["status"] == "fixed", r)
    # 開けない → 起動でも読めなかった(blocked)→ 取り込めるときだけ書き込みを再開
    p5 = os.path.join(tmp, "e5.json")
    put(p5, '{"m": 5}')
    reset()
    sg.BLOCKED.add(os.path.abspath(p5))
    sg.STATE[os.path.abspath(p5)] = "blocked"
    fk5 = Fake.__new__(Fake)
    fk5.path, fk5.data, fk5.writes, fk5.loaded = p5, {}, 0, 0
    r = one(S(p5, validate=isd, resave=fk5.save))      # 取り込む手段(reload/merge_in/stateless)が無い
    check("起動で読めなかったファイルは、取り込む手段が無ければ書き込みを再開しない(空で本物を上書きしないため)",
          r["status"] == "failed" and sg.blocked(p5) and rd(p5) == '{"m": 5}', r)
    r = one(S(p5, validate=isd, resave=fk5.save, reload=fk5.load))
    check("取り込めるなら(reload)、読み込んでから書き込みを再開する", r["status"] == "fixed" and fk5.data == {"m": 5} and not sg.blocked(p5), r)
    sg.BLOCKED.add(os.path.abspath(p5))
    got = []
    r = one(S(p5, validate=isd, merge_in=lambda d: got.append(d)))
    check("merge_in でも取り込んで再開する", r["status"] == "fixed" and got == [{"m": 5}] and not sg.blocked(p5), r)
    sg.BLOCKED.add(os.path.abspath(p5))
    r = one(S(p5, validate=isd, stateless=True))
    check("メモリに持たないファイルは、読めれば再開するだけ", r["status"] == "fixed" and not sg.blocked(p5), r)
    # 待っても開けない
    p6 = os.path.join(tmp, "e6.json")
    put(p6, '{"z": 1}')
    real_sleep, real_read = time.sleep, sg._read

    def busy_read(path, opener, validate=None):
        if os.path.abspath(path) == os.path.abspath(p6):
            e = OSError(32, "used by another process")
            e.winerror = 32
            raise e
        return real_read(path, opener, validate)
    sg._read = busy_read
    time.sleep = lambda s: None
    try:
        r = one(S(p6, validate=isd, stateless=True), fix=False)
        check("下見: ほかのプログラムが開いていて読めない → 直す予定(開き直す)", r["status"] == "todo", r)
        r = one(S(p6, validate=isd, stateless=True))
    finally:
        sg._read = real_read
        time.sleep = real_sleep
    check("待っても開けない → 直せない(理由・中身は消さない)・そのファイルは書かない", r["status"] == "failed" and sg.blocked(p6) and rd(p6) == '{"z": 1}', r)
    reset()
    # 例外が出ても、機能の結果として失敗を返す(修復全体は止まらない)
    boom = S(os.path.join(tmp, "e7.json"), validate=isd, resave=lambda: 1 / 0)
    put(boom.path, '{"a":1}')
    reset()
    sg.STATE[os.path.abspath(boom.path)] = "ok"
    corrupt(boom.path)
    r = one(boom)
    check("修復の途中で例外が出ても、直せない(理由)として返す", r["status"] == "failed" and "ZeroDivision" in r["reason"], r)
    # 集計
    res = rc.run([F("a", "A", [S(os.path.join(tmp, "none1.json"))]), F("b", "B", [S(p3, validate=isd, stateless=True)])], fix=False)
    check("集計 (問題なし/直す予定/直せない の数)", res["summary"]["ok"] + res["summary"]["todo"] + res["summary"]["failed"] == 2, res["summary"])


# =====================================================================
REAL_DEFAULT = r"C:\GoogleDrive\Claude\Fox_dev_data\Fox_MD_Tracker"
SECRET = ("設定.json", "利用キー.json")
COPY = ["accounts.json", "char_state.json", "md_state.json", "quest_names_cache.json", "サンドバックマン記録.json", "サーバー.json", "公式モンスター.json",
        "共有の結びつけ.json", "共有相場.json", "家計簿.json", "窓の位置.json", "表示の設定.json", "被ダメ_確認用データ.json", "被ダメ記録.json", "計算機のキャラ.json"]


def test_all(tmp, real):
    print("--- C. 全機能の通し(本物の記録の写し: {}) ---".format(real or "作りもの"))
    reset()
    import char_core, dmg_core, md_core, md_tracker as mt, ledger_core, market_core, kairou_core, zatta_core, ro_official, map_db, loc_core, license_core, server_core, ratorio_core
    D = os.path.join(tmp, "data")
    os.makedirs(D)
    n_real = 0
    for f in COPY:
        if real and os.path.exists(os.path.join(real, f)):
            shutil.copy(os.path.join(real, f), os.path.join(D, f))
            n_real += 1
    if real:
        check("本物の記録の写しを {} ファイル使う".format(n_real), n_real >= 8)
    else:                       # 作りもの
        put(os.path.join(D, "md_state.json"), json.dumps({"v": 1, "chars": {"A@1.1.1.1": {"seen": 1, "quests": {}}}}))
        put(os.path.join(D, "家計簿.json"), json.dumps({"v": 1, "t": 1, "rows": [{"t": time.time(), "c": "A", "k": "sell", "d": 100, "b": 1000, "it": []}], "last": {}, "bsl": [], "tp": {}}))
        put(os.path.join(D, "サンドバックマン記録.json"), json.dumps({"records": []}))
        put(os.path.join(D, "表示の設定.json"), json.dumps({"x": 1}))
        put(os.path.join(D, "アイテム名の手直し.json"), json.dumps({"1": "a"}))
    put(os.path.join(D, "設定.json"), json.dumps({"ネットワーク名": "", "メモ": "試験用の作りもの"}))        # 本物は開かない
    put(os.path.join(D, "利用キー.json"), json.dumps({"key": "TEST", "name": "試験", "last_ok": 1, "bad": ""}))
    put(os.path.join(D, "回廊の連携.json"), json.dumps({"url": "https://example.com", "token": "t", "guild": "g", "data": None, "t": 1, "err": ""}))
    put(os.path.join(D, "ランタンハント.json"), json.dumps({"sets": {}, "manual": {}}))
    put(os.path.join(D, "アイテム名の手直し.json"), json.dumps({"1": "a"})) if not os.path.exists(os.path.join(D, "アイテム名の手直し.json")) else None
    put(os.path.join(D, "スキル名の手直し.json"), json.dumps({"1": "b"}))
    put(os.path.join(D, "相場.json"), json.dumps({"123": {"t": time.time(), "summary": {}, "trades": []}}))
    put(os.path.join(D, "道のり記録", "2026-12-12.jsonl"), '{"v":1,"t":1}\n{"v":1,"t":2}\n')

    for k in ("STATE_FILE", "CHAR_STATE_FILE", "DMG_FILE", "MARKET_FILE", "LEDGER_FILE", "KAIROU_FILE", "SHARED_FILE", "OFFICIAL_FILE", "LANTERN_FILE", "SANDBAG_FILE",
              "SHARED_LINKS_FILE", "SIM_CHARS_FILE", "ITEM_FIX_FILE", "SKILL_FIX_FILE", "DMG_RAW_FILE", "NAMES_CACHE", "CONFIG_FILE", "VIEW_SETTINGS_FILE", "SERVERS_FILE",
              "ACCOUNTS_FILE", "MAPDB_FILE", "LOC_DIR", "NYAR_FIX_FILE"):
        setattr(mt, k, os.path.join(D, os.path.basename(getattr(mt, k))))
    mt.DATA_HOME = D
    # 起動のときと同じ順で読む
    mt.SERVERS = server_core.Servers(log=quiet)
    mt.load_servers()
    core = md_core.MDCore({}, log=quiet)
    core.qual = mt.SERVERS.qualify
    mt.load_state(core)
    mt.load_accounts(core)
    mt.CHARS = char_core.CharCore(md=core, log=quiet)
    d, st = sg.read_json(mt.CHAR_STATE_FILE)
    if st in ("ok", "restored"):
        mt.CHARS.restore(d)
    mt.DMG = dmg_core.DmgCore(core, {}, log=quiet)
    d, st = sg.read_json(mt.DMG_FILE)
    if st in ("ok", "restored"):
        mt.DMG.restore(d)
    mt.MARKET = market_core.Market(mt.MARKET_FILE, log=quiet)
    mt.OFFICIAL = ro_official.Official(mt.OFFICIAL_FILE, log=quiet)
    mt.MAPDB = map_db.MapDB(mt.MAPDB_FILE, log=quiet)
    mt.LEDGER = ledger_core.Ledger(mt.LEDGER_FILE, chars=mt.CHARS, md=core, log=quiet)
    mt.KAIROU = kairou_core.Kairou(mt.KAIROU_FILE, log=quiet)
    mt.SHARED = zatta_core.Shared(mt.SHARED_FILE, log=quiet)
    mt.LIC = license_core.License(D, log=quiet)
    mt.LOC = loc_core.LocLog(mt.LOC_DIR, core, log=quiet)
    mt.RATORIO = ratorio_core.Ratorio(os.path.join(D, "ラトリオ"), log=quiet)
    mt.LIC_PATH = mt.LIC.path
    # MD マップ DB に中身を入れる
    mt.MAPDB.db.execute("INSERT OR REPLACE INTO packs VALUES(?,?,?,?,?)", ("0@never", "試験の塔", None, 0, int(time.time())))
    mt.MAPDB.db.commit()
    lock = __import__("threading").Lock()
    # 起動のとき読めたものの状態
    check("起動で読めた記録の状態が覚えられている", sg.STATE.get(os.path.abspath(mt.STATE_FILE)) in ("ok", "restored", None))

    def status(res):
        return {f["id"]: f["status"] for f in res["features"]}

    res = mt.repair_all(core, lock, fix=False)
    bad = {k: v for k, v in status(res).items() if v not in ("ok",)}
    check("下見(何も書きかえない)で、全機能が問題なし", not bad, bad)
    names = {f["id"] for f in res["features"]}
    want = {"md", "chars", "dmg", "servers", "ledger", "market", "shared", "mapdb", "loc", "kairou", "official", "lantern", "calc", "config", "license", "view", "ratorio", "misc", "bundled", "place"}
    check("点検する機能が全部そろっている", want <= names, want - names)
    res = mt.repair_all(core, lock, fix=True)
    check("直す押下でも、問題が無ければ何も直さない(全部 問題なし)", all(v == "ok" for v in status(res).values()), {k: v for k, v in status(res).items() if v != "ok"})
    bdir = os.path.join(D, sg.BACKUP_DIR)
    got = set(os.listdir(bdir)) if os.path.isdir(bdir) else set()
    check("読めたファイルは全部バックアップされた", {"md_state.json", "設定.json", "利用キー.json", "家計簿.json", "相場.json", "回廊の連携.json", "MDマップ.db"} <= got, sorted(got))

    # ---- 1つずつ壊す ----
    json_targets = [
        ("md", mt.STATE_FILE), ("md", mt.ACCOUNTS_FILE), ("chars", mt.CHAR_STATE_FILE), ("dmg", mt.DMG_FILE), ("servers", mt.SERVERS_FILE),
        ("ledger", mt.LEDGER_FILE), ("market", mt.MARKET_FILE), ("shared", mt.SHARED_FILE), ("kairou", mt.KAIROU_FILE), ("official", mt.OFFICIAL_FILE),
        ("lantern", mt.LANTERN_FILE), ("calc", mt.SIM_CHARS_FILE), ("calc", mt.SANDBAG_FILE), ("calc", mt.ITEM_FIX_FILE), ("calc", mt.SKILL_FIX_FILE),
        ("config", mt.CONFIG_FILE), ("license", mt.LIC.path), ("view", mt.VIEW_SETTINGS_FILE), ("misc", mt.NAMES_CACHE),
    ]
    for fid, path in json_targets:
        if not os.path.exists(path):
            continue
        name = os.path.basename(path)
        # バックアップが取れていないものは、いまのファイルを写しにする
        if not os.path.exists(os.path.join(bdir, name)):
            sg.keep_backup(path)
        before = open(path, "rb").read()
        corrupt(path)
        res = mt.repair_all(core, lock, fix=True)
        st = status(res)[fid]
        try:
            json.loads(rd(path))
            readable = True
        except ValueError:
            readable = False
        check("{} を壊す → 直る({})・読める".format(name, st), st == "fixed" and readable, (st, [i for f in res["features"] if f["id"] == fid for i in f["items"]]))
        if fid in ("config", "view", "calc", "lantern", "misc"):      # メモリに持たないもの: バックアップの中身そのままに戻る
            check("{} は壊れる前の中身そのままに戻る".format(name), open(path, "rb").read() == before)
        asd = os.path.join(D, sg.ASIDE_DIR)
        stem = os.path.splitext(name)[0]
        check("{} の壊れた元は消さずによけてある".format(name), os.path.isdir(asd) and any(f.startswith(stem + "_") for f in os.listdir(asd)))
        res = mt.repair_all(core, lock, fix=True)
        check("{} 直したあとの2回目は問題なし".format(name), status(res)[fid] == "ok", status(res)[fid])

    # ---- 起動のとき読めなかった(blocked)記録: 読めるようになったら取り込んで再開 ----
    n0 = len(mt.LEDGER.rows)
    sg.BLOCKED.add(os.path.abspath(mt.LEDGER_FILE))
    sg.STATE[os.path.abspath(mt.LEDGER_FILE)] = "blocked"
    mt.LEDGER._load_failed = True
    mt.LEDGER.rows = []
    res = mt.repair_all(core, lock, fix=True)
    check("起動で開けなかった家計簿が読めるようになったら、中身を取り込んで書き込みを再開", status(res)["ledger"] == "fixed" and len(mt.LEDGER.rows) == n0 and not sg.blocked(mt.LEDGER_FILE)
          and not mt.LEDGER._load_failed, (status(res)["ledger"], len(mt.LEDGER.rows), n0))
    sg.BLOCKED.add(os.path.abspath(mt.MARKET_FILE))
    sg.STATE[os.path.abspath(mt.MARKET_FILE)] = "blocked"
    mt.MARKET.data = {}
    res = mt.repair_all(core, lock, fix=True)
    check("相場も、読めるようになったら読み込んで再開", status(res)["market"] == "fixed" and mt.MARKET.data and not sg.blocked(mt.MARKET_FILE))
    # 記録の本体(blocked)は、写しと同じ決まりでメモリへ足す
    nchars = len(core.chars)
    sg.BLOCKED.add(os.path.abspath(mt.STATE_FILE))
    sg.STATE[os.path.abspath(mt.STATE_FILE)] = "blocked"
    res = mt.repair_all(core, lock, fix=True)
    check("MD の記録も、読めるようになったら足し込んで再開(キャラが減らない)", status(res)["md"] == "fixed" and len(core.chars) >= nchars and not sg.blocked(mt.STATE_FILE), (status(res)["md"], len(core.chars), nchars))

    # ---- SQLite ----
    n_before = mt.MAPDB.db.execute("SELECT COUNT(*) FROM packs").fetchone()[0]
    sg.sqlite_backup(mt.MAPDB_FILE, conn=mt.MAPDB.db, force=True)
    mt.MAPDB.db.close()
    with open(mt.MAPDB_FILE, "wb") as f:
        f.write(b"garbage" * 3000)
    mt.MAPDB.db = None
    res = mt.repair_all(core, lock, fix=True)
    st = status(res)["mapdb"]
    n_after = mt.MAPDB.db.execute("SELECT COUNT(*) FROM packs").fetchone()[0] if mt.MAPDB.db is not None else -1
    check("MD マップ DB を壊す → バックアップから戻して開き直す(中身が戻る)", st == "fixed" and n_after == n_before and sg.sqlite_check(mt.MAPDB_FILE)[0], (st, n_before, n_after))
    res = mt.repair_all(core, lock, fix=True)
    check("MD マップ DB 直したあとの2回目は問題なし", status(res)["mapdb"] == "ok")
    shutil.rmtree(bdir)
    mt.MAPDB.close_for_repair()
    with open(mt.MAPDB_FILE, "wb") as f:
        f.write(b"garbage" * 3000)
    res = mt.repair_all(core, lock, fix=True)
    check("MD マップ DB にバックアップが無く壊れていたら → 直せない(理由)・壊れた元は残す・新しい DB で動き続ける",
          status(res)["mapdb"] == "failed" and mt.MAPDB.ok and mt.MAPDB.db is not None, status(res)["mapdb"])

    # ---- 道のり記録 ----
    jl = os.path.join(mt.LOC_DIR, "2026-12-12.jsonl")
    mt.LOC._f = open(jl, "a", encoding="utf-8")        # 今日の分を開いたまま
    mt.LOC._f.write('{"v":1,"t":3}\n{"v":1,"t":4')
    mt.LOC._f.flush()
    res = mt.repair_all(core, lock, fix=True)
    check("道のり記録の壊れた行(途中で切れた行)を除く(開いたままでも)", status(res)["loc"] == "fixed" and sg.jsonl_check(jl) == (3, []) and mt.LOC._f is None, status(res)["loc"])

    # ---- 窓の位置・取り直せるキャッシュ・壊れた画像 ----
    geo = os.path.join(D, "窓の位置.json")
    put(geo, '{"width": 1, "height": 2, "x": 0, "y": 0, "max": false}')
    corrupt(geo)
    res = mt.repair_all(core, lock, fix=True)
    check("窓の位置.json が壊れても(バックアップが無くても)、作り直しで直る", status(res)["view"] == "fixed", [i for f in res["features"] if f["id"] == "view" for i in f["items"]])
    os.makedirs(os.path.join(D, "公式マップ"), exist_ok=True)
    put(os.path.join(D, "公式マップ", "x.png"), "not a png")
    res = mt.repair_all(core, lock, fix=True)
    check("壊れたマップ画像はよけて、取り直せるようにする", status(res)["official"] == "fixed" and not os.path.exists(os.path.join(D, "公式マップ", "x.png")))

    # ---- 同梱データ・置き場所 ----
    res = mt.repair_all(core, lock, fix=True)
    check("同梱データ(exe の中)は読める", status(res)["bundled"] == "ok", [i for f in res["features"] if f["id"] == "bundled" for i in f["items"]])
    old = list(mt.BUNDLED_JSON)
    mt.BUNDLED_JSON.append("存在しない表.json")
    res = mt.repair_all(core, lock, fix=True)
    r = [f for f in res["features"] if f["id"] == "bundled"][0]
    check("同梱データが見つからない → 直せない(理由: 入れ直し・アップデート)", r["status"] == "failed" and "アップデート" in r["reason"], r)
    mt.BUNDLED_JSON[:] = old
    real_dh = mt.DATA_HOME
    mt.DATA_HOME = os.path.join(tmp, "存在しないフォルダ")
    res = mt.repair_all(core, lock, fix=True)
    r = [f for f in res["features"] if f["id"] == "place"][0]
    mt.DATA_HOME = real_dh
    check("記録のフォルダに書けない → 直せない(理由)", r["status"] == "failed" and "書けません" in r["reason"], r)
    # OneDrive の中(環境変数で見分ける)は、直せない(自動では移せない)と出す
    os.environ["OneDrive"] = tmp
    try:
        res = mt.repair_all(core, lock, fix=True)
        r = [f for f in res["features"] if f["id"] == "place"][0]
    finally:
        del os.environ["OneDrive"]
    check("記録が OneDrive の中 → 直せない(理由: 外へ移す)", r["status"] == "failed" and "OneDrive" in r["reason"], r)

    # ---- 分裂のまとめ・自動起動の結果の画面用の形 ----
    split = mt.repair_split(core, fix_startup=False)
    feats = mt.split_features(split)
    ids = [f["id"] for f in feats]
    check("分裂のまとめと自動起動も、機能として結果が出る", ids == ["split", "startup"] and all(f["status"] in ("ok", "fixed", "failed") for f in feats), feats)
    pv = mt.split_features({"merged": [["A", "A@1.1.1.1"]], "skipped": [], "diag": {"frozen": True, "startup": {"on": True, "ok": False, "target": "X.exe"}, "others": []}}, preview=True)
    check("下見では「直す予定」になる", pv[0]["status"] == "todo" and pv[1]["status"] == "todo")

    # ---- 動作ログ用・集計 ----
    check("集計できる", sum(rc.tally(res["features"]).values()) == len(res["features"]))
    mt.MAPDB.close()


def main():
    real = sys.argv[1] if len(sys.argv) > 1 else (REAL_DEFAULT if os.path.isdir(REAL_DEFAULT) else "")
    for fn, args in ((test_guard, ()), (test_engine, ()), (test_all, (real,))):
        tmp = tempfile.mkdtemp(prefix="fox_repair_all_")
        try:
            fn(tmp, *args)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("失敗 {} 件".format(len(fails)))
    for f in fails:
        print("  NG:", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
