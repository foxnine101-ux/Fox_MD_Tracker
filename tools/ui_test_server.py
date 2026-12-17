"""画面のテスト用サーバー(本物の exe とは別: ポート 18788)。保存は一時フォルダに逃がすので、リポジトリも本物のデータも汚さない。

使い方:
  python tools/ui_test_server.py                     # 空のデータで起動(クラウドでも動く)
  python tools/ui_test_server.py --data <本物のデータのフォルダ> --ratorio <ラトリオのフォルダ>
      --data: md_state.json / char_state.json / 被ダメ記録.json を「読むだけ」(書かない)。設定.json は開かない
      --ratorio: 取り込み済みのラトリオ(計算機の中身)。無ければ計算機は使えない(画面の確認だけならなくてよい)
起動したら http://127.0.0.1:18788/ をブラウザで開く。止めるときは Ctrl+C。
"""
import argparse, json, os, sys, tempfile, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
ap = argparse.ArgumentParser()
ap.add_argument("--data", default="")
ap.add_argument("--ratorio", default="")
ap.add_argument("--port", type=int, default=18788)
ap.add_argument("--mapdb-demo", action="store_true", help="階の表(試験)に作りものの塔(25階・2回分・被ダメつき)を入れる")
a = ap.parse_args()

import md_tracker as mt, md_core, char_core, dmg_core
T = tempfile.mkdtemp(prefix="fox_ui_")
for k in ("CONFIG_FILE", "STATE_FILE", "CHAR_STATE_FILE", "DMG_FILE", "SKILL_FIX_FILE", "DMG_RAW_FILE", "LOG_FILE", "ACCOUNTS_FILE",
          "NYAR_FIX_FILE", "SERVERS_FILE", "VIEW_SETTINGS_FILE", "ITEM_FIX_FILE", "SIM_CHARS_FILE", "OFFICIAL_FILE", "SANDBAG_FILE", "LANTERN_FILE", "MARKET_FILE", "SHARED_FILE", "LEDGER_FILE", "KAIROU_FILE", "COIN_FILE", "COIN_LOG_FILE"):
    if hasattr(mt, k):
        setattr(mt, k, os.path.join(T, os.path.basename(getattr(mt, k))))
if a.data:      # 計算機のスロット・家計簿も、本物の写しを一時フォルダに入れて読む(本物のファイルは書かない)
    import shutil
    for _f in (mt.SIM_CHARS_FILE, mt.LEDGER_FILE, mt.MARKET_FILE, mt.SHARED_FILE):      # 相場(自分で取った・身内の共有)も写しを読む
        _sc = os.path.join(a.data, os.path.basename(_f))
        if os.path.exists(_sc):
            shutil.copy(_sc, _f)
if a.data and os.path.exists(os.path.join(a.data, "公式モンスター.json")):      # 公式のマップ一覧(ランタンのマップ ID を引く用)。写しを一時フォルダに置いて読む(取りにいく処理は動かさない)
    import shutil, ro_official
    shutil.copy(os.path.join(a.data, "公式モンスター.json"), mt.OFFICIAL_FILE)
    mt.OFFICIAL = ro_official.Official(mt.OFFICIAL_FILE, log=lambda *x: None)
mt.LIVE_PORT = a.port
mt.CALC_DATA.update(json.load(open(mt.resource("calc_data.json"), encoding="utf-8")))
if a.ratorio:
    import ratorio_core
    mt.RATORIO = ratorio_core.Ratorio(a.ratorio, log=print)


def rd(name):
    p = os.path.join(a.data, name)
    return json.load(open(p, encoding="utf-8")) if a.data and os.path.exists(p) else None


names = {int(k): v for k, v in ((rd("quest_names_cache.json") or {}).get("names") or {}).items()}
core = md_core.MDCore(names, log=lambda *x: None)
if rd("md_state.json"):
    core.restore(rd("md_state.json"))
# app.html は 8788 を「本物の exe」と見なす箇所があるので、テスト用ポートに読みかえた写しを配る
html = open(mt.resource("app.html"), encoding="utf-8").read().replace('location.port === "8788"', 'location.port === "%d"' % a.port)
open(os.path.join(T, "app.html"), "w", encoding="utf-8").write(html)
os.makedirs(os.path.join(T, "web"), exist_ok=True)           # 画面の中身(web/*.js)も同じ読みかえをして配る
_webdir = os.path.dirname(mt.resource("app.html")) + os.sep + "web"
for _f in os.listdir(_webdir):
    if _f.endswith(".js"):
        _js = open(os.path.join(_webdir, _f), encoding="utf-8").read().replace('location.port === "8788"', 'location.port === "%d"' % a.port)
        open(os.path.join(T, "web", _f), "w", encoding="utf-8").write(_js)
_orig = mt.resource
mt.resource = lambda n: os.path.join(T, n) if n == "app.html" or n.startswith("web/") else _orig(n)
mt.CHARS = char_core.CharCore(md=core, log=print)
if rd("char_state.json"):
    mt.CHARS.restore(rd("char_state.json"))
    mt.CHARS.claim_all()      # 本物の起動と同じ: 倉庫経由で受け渡した装備の古い記録を片づける
import market_core
mt.MARKET = market_core.Market(mt.MARKET_FILE, log=print)
import zatta_core
mt.SHARED = zatta_core.Shared(mt.SHARED_FILE)      # 受け取りは動かさない(見本だけ)
if os.environ.get("FOX_SEED_INV"):
    mt.SHARED.merge([[501, 0, "", "", "", "n", zatta_core._day_ago(1), 12, 150, 120, 200], [607, 0, "", "", "", "n", zatta_core._day_ago(3), 4, 52000, 50000, 55000]])
import kairou_core
if os.environ.get("FOX_SEED_KAIROU"):      # 回廊タブの参加予定の見本(通信はしない。設定ずみ・受け取りずみの形だけ)
    _d0 = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 9 * 3600 - 2 * 86400))
    _ds = [time.strftime("%Y-%m-%d", time.gmtime(time.mktime(time.strptime(_d0, "%Y-%m-%d")) + n * 86400 + 43200)) for n in range(14)]
    _nm = [[], [{"name": "Fox", "team": "王城"}], [], [{"name": "Fox", "team": "王城"}, {"name": "Resi", "team": ""}, {"name": "テスト", "team": "教会"}]] + [[]] * 10
    json.dump({"url": "https://example.invalid", "token": "sample-token", "guild": "123456789012345678", "t": int(time.time()), "err": "",
               "data": {"today": _ds[2], "events": [{"id": "1", "title": "深淵の回廊", "note": "", "start_day": _d0, "url": "https://discord.com/channels/1/2/3",
                                                      "days": [{"day": d, "time": "22:30" if i == 3 else "21:00", "count": len(_nm[i]), "names": _nm[i]} for i, d in enumerate(_ds)]}]}},
              open(mt.KAIROU_FILE, "w", encoding="utf-8"), ensure_ascii=False)
mt.KAIROU = kairou_core.Kairou(mt.KAIROU_FILE, log=print)
import coin_core
mt.COIN = coin_core.CoinLog(mt.COIN_FILE, md=core, chars=mt.CHARS, logfile=mt.COIN_LOG_FILE, log=print)
if os.environ.get("FOX_SEED_COIN"):      # 回廊タブの討伐報告・硬貨の見本(作りもの)
    _n = next(iter(mt.CHARS.chars), "テスト")
    core._char(_n)["seen"] = int(time.time())
    core.char_info.setdefault(_n, {}).setdefault("account", 2000001)
    _a = str((core.char_info.get(_n) or {}).get("account") or "?")
    _t = int(time.time())
    mt.COIN.events = [{"t": _t - 5000, "acc": _a, "char": _n, "k": "report", "n": 0, "map": "pab_camp", "src": "flag", "qid": 97714, "area": "農場"},
                      {"t": _t - 3000, "acc": _a, "char": _n, "k": "report", "n": 0, "map": "pab_camp", "src": "exp", "qid": 97704, "area": "庭園"},
                      {"t": _t - 2500, "acc": _a, "char": _n, "k": "shikina", "n": 0, "map": "pab_camp", "areas": ["庭園", "祭祀場", "回廊", "旧市街地"]},
                      {"t": _t - 2000, "acc": _a, "char": _n, "k": "gain", "n": 1100, "map": "pab_camp"},
                      {"t": _t - 1000, "acc": _a, "char": _n, "k": "use", "n": 500, "map": "pab_camp"}]
    mt.COIN.active = {_n: {"97706": {"area": "回廊", "since": _t - 90000, "how": "list"}, "97714": {"area": "農場", "since": _t - 600, "how": "add", "prog": {"1": [35, 200]}}}}
    mt.CHARS.chars.setdefault(_n, {}).update(items=[{"index": 1, "itemId": 25749, "count": 600}], items_t=_t)
import ledger_core
mt.LEDGER = ledger_core.Ledger(mt.LEDGER_FILE, chars=mt.CHARS, md=core, log=print)
if os.environ.get("FOX_SEED_INV"):      # 家計簿の見本
    _c = next(iter(mt.CHARS.chars), "テスト")
    _t = int(time.time())
    mt.LEDGER.rows = [{"t": _t - 90000, "c": _c, "k": "vend_sell", "d": 150000, "b": 2150000, "it": [[607, -3, 0]], "p": 50000},
                      {"t": _t - 3600, "c": _c, "k": "vend_buy", "d": -3000, "b": 2147000, "it": [[501, 10, 0]], "p": 300},
                      {"t": _t - 1800, "c": _c, "k": "bs_sell", "d": 2500, "b": 2149500, "it": [[512, -5, 0]], "p": 500},
                      {"t": _t - 600, "c": _c, "k": "mail", "d": 200000, "b": 2349500},
                      {"t": _t - 300, "c": _c, "k": "other_out", "d": -1000, "b": 2348500, "ops": ["0A0B"]},
                      {"t": _t - 200, "c": _c, "k": "unseen", "d": 50000, "b": 2398500}]
    mt.LEDGER.t = _t
if os.environ.get("FOX_SEED_INV"):      # インベントリ画面の確認用: 見本の持ち物と倉庫を入れる
    _n = next(iter(mt.CHARS.chars), "テスト")
    mt.CHARS.chars.setdefault(_n, {"stats": {}, "derived": {}, "statusPoint": None, "equips": [], "updated": 1})
    mt.CHARS.chars[_n]["items"] = [{"index": 5, "itemId": 501, "count": 100}, {"index": 6, "itemId": 503, "count": 20}]; mt.CHARS.chars[_n]["items_t"] = 1793700000
    _acc = ((core.char_info.get(_n) or {}).get("account")) or _n
    mt.CHARS.stores[str(_acc)] = {"2|メイン": {"inv": 2, "title": "メイン", "items": [{"index": 1, "itemId": 512, "count": 300}], "eq": [], "t": 1793700000, "by": _n},
                                  "4|W倉庫": {"inv": 4, "title": "W倉庫", "items": [{"index": 1, "itemId": 607, "count": 5}], "eq": [], "t": 1793700000, "by": _n}}
mt.DMG = dmg_core.DmgCore(core, dmg_core.load_skill_names(mt.resource("skill_names.json")), info=dmg_core.load_skill_info(mt.resource("skill_info.json")),
                          mobs=dmg_core.load_mob_info(mt.resource("mob_info.json")))
mt.DMG.official = getattr(mt, "OFFICIAL", None)          # 本物の起動と同じに(場所の名前を公式の一覧で整える)
mt.DMG.hits_info = dmg_core.load_json(mt.resource("skill_hits.json") or "", lambda d: {int(k): v for k, v in d.items()})
mt.DMG.counter = dmg_core.load_json(mt.resource("skill_counter.json") or "")
mt.DMG.ail_counter = dmg_core.load_json(mt.resource("ail_counter.json") or "")
mt.DMG.mob_ids = dmg_core.load_mob_ids(mt.resource("mob_ids.json") or "")
if rd("被ダメ記録.json"):
    mt.DMG.restore(rd("被ダメ記録.json"))
    mt.DMG.remap_sets(mt.CHARS.set_map)
import map_db
mt.MAPDB = map_db.MapDB(os.path.join(T, "MDマップ.db"))           # 階の表(試験)。一時フォルダ
if a.mapdb_demo:
    import random
    _now = time.time() - 7200
    for _run, _seed in (("d1", 1), ("d2", 2)):
        _r = random.Random(_seed)
        for _f in range(25):
            _x0, _y0 = 10 + (_f % 5) * 36, 10 + (_f // 5) * 36
            _x, _y = _x0 + 2, _y0 + 2
            _now += 1; mt.MAPDB.pos(_run, "テスト", "1@tower", _x, _y, True, "ネバーエンドタワー(作りもの)", now=_now)
            for _i in range(5):
                _x = min(_x0 + 29, max(_x0, _x + _r.randint(-3, 10))); _y = min(_y0 + 29, max(_y0, _y + _r.randint(-3, 10)))
                _now += 1; mt.MAPDB.pos(_run, "テスト", "1@tower", _x, _y, False, "ネバーエンドタワー(作りもの)", now=_now)
                if _run == "d1" and _f % 4 == 1:
                    mt.MAPDB.hit(_run, {"t": int(_now), "src": "作りものの敵%d" % _f, "skill": "ソウルストライク" if _f % 8 == 1 else "", "ele": "念" if _f % 8 == 1 else "無",
                                        "kind": "魔法" if _f % 8 == 1 else "物理・近接", "dmg": 3000 + _f * 100})
        if _run == "d1":
            mt.MAPDB.pos(_run, "テスト", "prontera", 1, 1, True, "", now=_now + 1)
import loc_core      # noqa: E402  道のり記録(試験)。記録は一時フォルダへ
mt.LOC = loc_core.LocLog(os.path.join(T, "道のり記録"), core, mode=lambda: str(mt._view_value("locRec", "md")))
mt.DMG.on_event = mt.LOC.on_dmg
if os.environ.get("FOX_SEED_LOC"):      # 道のり(試験)タブの確認用: 見本の位置・被ダメ・画面の読み取りの成績を入れる
    import struct as _st
    _k = ("127.0.0.1", 1, "127.0.0.2", 2)
    _c = core._c(_k); _c.update(aid=1, name=next(iter(core.chars), "テスト"), md="幻影の迷宮")
    _p = _st.pack("<H", 0x0091) + b"1@le101".ljust(16, b"\0") + _st.pack("<HH", 120, 88)
    core.feed(_k, _p); mt.LOC.feed(_k, _p)
    for _d in ({"dmg": 5200, "kind": "魔法", "ele": "水"}, {"dmg": 3100, "kind": "物理・近接", "ele": "無"}, {"dmg": 4800, "kind": "魔法", "ele": "水"}):
        mt.LOC.on_dmg("hit", _k, dict(_d, src="ドラウナー", skill="Mウォーターボール"))

    class _FakeScreen(object):
        def status(self):
            return {"state": "run", "msg": "", "btn": 0.97, "read": [120, 88], "q": 0, "truth": [120, 88], "n": 412, "ok": 380, "ng": 2,
                    "moving": 21, "nojudge": 3, "unread": 6, "jumps": 4, "saved": 2, "t": int(time.time())}
    mt.SCREEN = _FakeScreen()
print("chars:", len(core.chars), "sets:", len(mt.CHARS.sets), "保存先(一時):", T, flush=True)
if a.data:      # サーバー(ワールド)と画面の設定も写しを読む(歯車の「修復」の確認用。本物のファイルは書かない)
    import shutil
    for _f in (mt.SERVERS_FILE, mt.VIEW_SETTINGS_FILE):
        _sc = os.path.join(a.data, os.path.basename(_f))
        if os.path.exists(_sc):
            shutil.copy(_sc, _f)
    import store_guard      # 衝突コピー・読めなかった記録の写しも(修復がまとめる対象)
    for _b, _p in store_guard.find_copies(a.data, [os.path.basename(x) for x in mt.record_files()]):
        _dst = os.path.join(T, os.path.relpath(_p, a.data))
        os.makedirs(os.path.dirname(_dst), exist_ok=True)
        shutil.copy(_p, _dst)
    mt.load_servers()
mt.DATA_HOME = T        # 修復のバックアップ・写しの片づけも一時フォルダで(リポジトリに作らない)
core.qual = mt.SERVERS.qualify
mt.SERVERS.on_merge = lambda old, new: mt.merge_server_records(core, old, new)
import moblog_core
_ML = threading.Lock()
if os.environ.get("FOX_SEED_MOBLOG"):      # ログ送信の見本(EM専用技を敵が撃った記録。通信はしない: 送るボタンは本物の古城サイトへは行かない見本のシート名で失敗する)
    mt.DMG.stats = {"見本キャラ": {"深淵の古城": {"キメラ|コンフラグレーション": [5, 5, 1, 0, 5], "キメラ|ライトニングランド": [2, 5200, 3000, 0, 2], "ミラ|エレメンタルバスター": [4, 4, 1, 0, 4]}}}
    mt.DMG.monnames = {"キメラ", "ミラ"}


def _ml_inputs():
    with _ML:
        return mt.DMG.stats, set(mt.DMG.monnames), set(core.chars)


mt.MOBLOG = moblog_core.MobLog(_ml_inputs, mt.VERSION, log=print)
mt.start_live_server(core, _ML, {})
print("ready: http://127.0.0.1:%d/" % a.port, flush=True)
try:
    while True:
        time.sleep(3600)
except KeyboardInterrupt:
    pass
