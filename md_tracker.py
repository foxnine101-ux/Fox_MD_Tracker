# -*- coding: utf-8 -*-
"""
md_tracker.py  —  Fox_MD_Tracker (ROのMDクールタイム自動記録ツール)

ROの通信を「読むだけ」で、キャラごとの MD の再入場できる時刻を記録して、
自分用のウェブページ(Netlify)に送ります。ゲームには何も送りません。

  python md_tracker.py            … 常駐(通信を読み続ける)
  python md_tracker.py --replay X … リプレイファイル X(.rrf)を読むだけ(確認用)
  python md_tracker.py --once     … 今ある記録をウェブに送るだけ
"""
import argparse
import atexit
import collections
import json
import os
import re
import shutil
import struct
import sys
import threading
import time
import urllib.parse
import urllib.request

import netutil
import lantern_core

HERE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
if not getattr(sys, "frozen", False):
    sys.path.insert(0, HERE)     # exe のときは足さない(同じ場所の .py=edition.py など が、同梱の部品より先に読まれて、公開版が開発版になり自動更新が止まるため)
# 記録・設定・ラトリオなど「利用者のデータ」を置く場所。ふつうは exe(またはこのファイル)と同じ場所。
# 環境変数 FOX_MD_HOME があればそこ(開発用: ソースから動かしても、リポジトリを汚さず、別の場所のデータで動く)。
# 同梱の部品(id2name.json など)・アップデートの入れ替えは HERE のまま。
DATA_HOME = os.path.abspath(os.environ.get("FOX_MD_HOME") or HERE)
if DATA_HOME != HERE:
    os.makedirs(DATA_HOME, exist_ok=True)

import guild_packet as gp   # 通信の切り分け(ギルドトラッカーと共通)
import market_core          # 相場(公式ツールの露店の取引履歴。この PC だけに覚える)
import zatta_core           # 身内の共有相場(RO相場自動記録が貯めたもの)を受け取るだけ
import ledger_core          # 家計簿(ゼニーの増減と動いた品。この PC だけ)
import kairou_core          # 深淵の回廊タブの参加予定(MD予定ボットの日付の募集を読むだけ)
import logsend_core         # 「ログ送信」(自動更新の逆): ログ・記録から個人情報を抜いて、確認のうえ Fox の受け口(Worker fox-md-logs)へ送る
import coin_core            # 深淵の回廊: 討伐クエストの報告回数と亡国の硬貨(+まだ分からない通信の実機の記録)
import death_probe          # 死亡の合図の調査(直近10秒の通信を、死んだかもしれないときだけ 死亡調査.txt に書く。この PC だけ)
import md_core
import muscle_core         # マッスルマーチ(24th)の20分サイクルと通知のタイミング
import quest_names
import server_core          # どのサーバー(ワールド)の通信か。記録しないサーバーを読み飛ばす
import repair_core          # 歯車の「修復」: 全機能のデータを点検して直す
import store_guard          # 記録が読めないとき空で作り直して上書きしない・衝突コピーを探す(OneDrive などの中で動かすとき)
import instance_check       # 別の場所の exe が動いていないか・自動起動の行き先(歯車の「修復」・二重起動のとき)
import ratorio_core         # ROラトリオHub(計算機)をフォークから取り込んで配る
import loc_core             # 道のり記録(試験): MD の中のマップ移動・座標・被ダメを1行ずつ残す(この PC だけ)
import screen_loc           # 画面の座標の読み取り(試験): ミニマップ下の座標を画面から読んで、通信の座標と比べる
import loc_share            # 道のり記録からキャラ名などを抜いた「共有用の写し」を作る(古城の答え合わせのデータを渡す用)
try:
    import char_core          # キャラのステ・装備を拾う(無くても動く)
except Exception:
    char_core = None

VERSION = "2.58.125"
try:
    from edition import DEV   # 開発版かどうか(ビルドで書きかわる)
except Exception:
    DEV = False
EDITION = "開発版" if DEV else "公開版"
CONFIG_FILE = os.path.join(DATA_HOME, "設定.json")
STATE_FILE = os.path.join(DATA_HOME, "md_state.json")
CHAR_STATE_FILE = os.path.join(DATA_HOME, "char_state.json")
DMG_FILE = os.path.join(DATA_HOME, "被ダメ記録.json")
MARKET_FILE = os.path.join(DATA_HOME, "相場.json")      # 相場(露店の取引履歴。この PC だけ。配らない)
LEDGER_FILE = os.path.join(DATA_HOME, "家計簿.json")      # 家計簿(この PC だけ)
KAIROU_FILE = os.path.join(DATA_HOME, "回廊の連携.json")      # 回廊タブの参加予定: MD予定ボットの住所・合言葉・受け取った分(この PC だけ・同期しない)
COIN_FILE = os.path.join(DATA_HOME, "回廊の硬貨.json")      # 討伐クエストの報告と亡国の硬貨の増減(この PC だけ)
COIN_LOG_FILE = os.path.join(DATA_HOME, "回廊の記録.txt")      # 回廊の通信を実機で調べる記録(この PC だけ・回廊の期間だけ)
SHARED_FILE = os.path.join(DATA_HOME, "共有相場.json")      # 身内の共有相場(受け取ったもの。この PC だけ)
LOC_DIR = os.path.join(DATA_HOME, "道のり記録")      # 道のり記録(日ごとの .jsonl と、画面の見本/)。この PC だけ。どこにも送らない
OFFICIAL_FILE = os.path.join(DATA_HOME, "公式モンスター.json")      # RO公式ツールから集めたモンスター情報(この PC だけ。配らない)
LANTERN_FILE = os.path.join(DATA_HOME, "ランタンハント.json")      # ランタンの座標の一覧(利用者が貼り付けた・取り込んだもの。同梱しない・配らない)
SANDBAG_FILE = os.path.join(DATA_HOME, "サンドバックマン記録.json")   # サンドバックマンの計算結果の記録 {records: [{id, key, t, slot, job, model, sb, res, note}]}
SANDBAG_MAX = 200
SHARED_LINKS_FILE = os.path.join(DATA_HOME, "共有の結びつけ.json")      # 配布元が承認した、ゲームのアイテム番号 → ラトリオの名前 {v, links, t}
SIM_CHARS_FILE = os.path.join(DATA_HOME, "計算機のキャラ.json")       # 計算機(キャラ・装備のシミュ)で作ったキャラ {ID: {name, model, updated}}
ITEM_FIX_FILE = os.path.join(DATA_HOME, "アイテム名の手直し.json")     # 手で付けた(スクショから読んだ)アイテム名 {"番号": "名前"}
SKILL_FIX_FILE = os.path.join(DATA_HOME, "スキル名の手直し.json")     # 手で付けたスキル名 {"番号": "名前"}
DMG_RAW_FILE = os.path.join(DATA_HOME, "被ダメ_確認用データ.json")   # 通信そのもの(形を確かめる用)
NAMES_CACHE = os.path.join(DATA_HOME, "quest_names_cache.json")
LOCK_FILE = os.path.join(os.environ.get("TEMP", "/tmp"), "md_tracker.lock")
LOG_FILE = os.path.join(DATA_HOME, "動作ログ.txt")
DEATHS_SHOW = 60      # 画面に送る死亡の記録の数
DEATH_FILE = os.path.join(DATA_HOME, "死亡調査.txt")      # 死亡の合図の調査(この PC だけ・.gitignore)

_print = print


GUI = sys.stdout is None or "--tray" in sys.argv   # 黒い画面なし(タスクトレイ常駐)
if sys.stdout is None:   # exe(--noconsole)だと出力先が無い → 部品のエラー表示で落ちないように
    sys.stdout = sys.stderr = open(os.path.join(DATA_HOME, "エラーログ.txt"), "a", encoding="utf-8", buffering=1)
TRAY = None
SHOW_HOOK = None   # 専用の窓を前に出す関数(窓があるとき)
UPD = None         # updater.Updater(アップデート)
CALC_DATA = {}     # calc_data.json(属性の相性表など。ラトリオのデータから tools/make_calc_data.py で作る)
RATORIO = ratorio_core.Ratorio(os.path.join(DATA_HOME, "ラトリオ"), log=print)   # 計算機(ROラトリオHub)。/ratorio/… で配る
QUIT_HOOK = None   # アプリを終える関数(アップデートの入れ替え用)
LIC = None        # license_core.License(利用キー)
QUIT_ALL = None    # 画面の「アプリを終了」から呼ぶ(トレイの「終了」と同じ)


LOG_MAX = 5 * 1024 * 1024      # 動作ログがこの大きさを超えたら「動作ログ.1.txt」に回して新しく始める(古いものは1つだけ残す = 最大でも約10MB。1日で約1MB)
_log_n = 0


LOG_KEEP = False           # True のとき(自分用のトグル): 回したログを捨てずに 動作ログ保存/ に日付つきで取っておく
LOG_KEEP_DIR = os.path.join(DATA_HOME, "動作ログ保存")


def _log_rotate():
    try:
        if os.path.getsize(LOG_FILE) > LOG_MAX:
            if LOG_KEEP:
                os.makedirs(LOG_KEEP_DIR, exist_ok=True)
                os.replace(LOG_FILE, os.path.join(LOG_KEEP_DIR, "動作ログ_" + time.strftime("%Y%m%d_%H%M%S") + ".txt"))
            else:
                os.replace(LOG_FILE, os.path.splitext(LOG_FILE)[0] + ".1.txt")
    except OSError:
        pass


def set_log_keep(on):
    """動作ログの長期保存の入り切り(設定.json の「動作ログを長期保存」も書きかえる。送信キーなど、ほかの項目はそのまま)。"""
    global LOG_KEEP
    LOG_KEEP = bool(on)
    try:
        d = {}
        if os.path.exists(CONFIG_FILE):
            d, st = store_guard.read_json(CONFIG_FILE, validate=_is_dict)
            if st not in ("ok", "restored"):
                raise OSError("設定.json が読めないので、書きかえません")      # 読めないのに書くと、送信キーが消える
        d["動作ログを長期保存"] = LOG_KEEP
        _write_json(CONFIG_FILE, d, indent=2)
    except Exception as e:
        print("[設定] 動作ログの長期保存の設定を書けませんでした:", e)
    print("[設定] 動作ログの長期保存: {}".format("オン(動作ログ保存フォルダに取っておく)" if LOG_KEEP else "オフ"))


def print(*a, **k):  # noqa: A001  画面とファイルの両方に出す
    global _log_n
    if not GUI:
        _print(*a, **k)
    _log_n += 1
    if _log_n % 100 == 1:                  # 100回に1回だけ大きさを見る
        _log_rotate()
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(time.strftime("%m/%d %H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
    except Exception:
        pass

DEFAULT_CONFIG = {
    "_説明": "空欄(\"\")はおまかせ。変えたら起動し直してね",
    "ROフォルダ": "",
    "ウェブのURL": "",
    "ウェブの送信キー": "",
    "ウェブに送る": True,
    "アップデートを確認": True,
    "耐性シートURL": "",
    "ネットワーク名": "",
    "動作ログを長期保存": False,      # 自分用。True にすると、動作ログを捨てずに「動作ログ保存」フォルダへ日付つきで取っておく(配布版は False)
}
RO_DIRS = [r"C:\Gravity\Ragnarok", r"C:\Program Files (x86)\Gravity\Ragnarok",
           r"C:\Program Files\Gravity\Ragnarok", r"D:\Gravity\Ragnarok"]


def _is_dict(x):
    return isinstance(x, dict)


def _guarded(path, default, validate=None):
    """JSON を、読めない理由ごとの対処つきで読む(store_guard)。読めたら中身・読めなければ default。
    開けないとき(blocked)は、そのファイルを書かなくなる(元の中身を、読めなかった default で上書きしない)。"""
    d, st = store_guard.read_json(path, validate=validate)
    return d if st in ("ok", "restored") else default


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_FILE):
        d, st = store_guard.read_json(CONFIG_FILE, validate=_is_dict)      # 壊れていれば、バックアップから戻す(送信キーなどを失わない)
        if st in ("ok", "restored"):
            cfg.update(d)
        else:
            print("設定.json が読めませんでした({})。元のファイルは消さず、初期の設定で動きます".format(st))
    else:
        # ギルドトラッカーの設定が近くにあれば、ウェブ以外(ROフォルダ等)はそっちを参考にする
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        print("設定.json を作りました。(ウェブに送らないなら空欄のままでOK)")
    return cfg


def _ro_dirs_from_registry():
    """インストーラーが残した情報(アンインストール一覧)から、ラグナロクオンラインの場所を探す。"""
    out = []
    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for sub in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
                try:
                    k = winreg.OpenKey(root, sub)
                except OSError:
                    continue
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        s = winreg.OpenKey(k, winreg.EnumKey(k, i))
                        nm = str(winreg.QueryValueEx(s, "DisplayName")[0])
                        if "Ragnarok" in nm or "ラグナロク" in nm:
                            for v in ("InstallLocation", "InstallDir"):
                                try:
                                    out.append(str(winreg.QueryValueEx(s, v)[0]).strip('"'))
                                except OSError:
                                    pass
                    except OSError:
                        continue
    except Exception:
        pass
    return out


def find_ro_dir(cfg):
    """ROのフォルダ(中に System があるもの)。設定.json → よくある場所 → インストール情報 → ほかのドライブの Gravity/Ragnarok の順に探す。"""
    cands = [cfg.get("ROフォルダ")] + RO_DIRS + _ro_dirs_from_registry()
    for d in list(cands):
        if d:
            cands += [os.path.join(d, "Ragnarok"), os.path.join(d, "Gravity", "Ragnarok")]      # 1つ上のフォルダを指定していても見つける
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        for sub in (r"Gravity\Ragnarok", r"Games\Gravity\Ragnarok", r"Program Files (x86)\Gravity\Ragnarok", r"Program Files\Gravity\Ragnarok"):
            cands.append(letter + ":" + chr(92) + sub)
    for d in cands:
        if d and os.path.isdir(os.path.join(d, "System")):
            return d
    return None


_MUTEX = None
MUTEX_NAME = "Local\\Fox_MD_Tracker_single_instance"     # 別の場所の exe どうしでも同じ名前(片方しか動かない)


def single_instance():
    """二重起動の防止。Windows は名前つきの排他(mutex)を使う: プロセスが終われば OS が自動で解放するので、
    強制終了・再起動のあとに「番号を書いたファイル」が残って、別のソフトが同じ番号を使い回していても、起動を断らない。"""
    global _MUTEX
    if os.name == "nt":
        try:
            import ctypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateMutexW.restype = ctypes.c_void_p
            k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            h = k.CreateMutexW(None, False, MUTEX_NAME)
            if h:
                if ctypes.get_last_error() == 183:      # ERROR_ALREADY_EXISTS = 別の Fox_MD_Tracker が動いている
                    return False
                _MUTEX = h                                  # 持ち続ける(プロセスの終わりで解放される)
                return True
            if ctypes.get_last_error() == 5:            # ERROR_ACCESS_DENIED = 管理者として動いている別の Fox_MD_Tracker が持っている
                return False                            # (前は番号ファイルの確認へ進み、番号ファイルを書かない mutex 側とすれ違って2つ動いていた)
        except Exception as e:
            print("二重起動の確認(mutex)に失敗。番号ファイルで確認します:", e)
    try:
        if os.path.exists(LOCK_FILE):
            with open(LOCK_FILE) as f:
                pid = int(f.read().strip() or 0)
            if pid and pid != os.getpid() and _alive(pid):
                return False
        with open(LOCK_FILE, "w") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    return True


def _alive(pid):
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------
#  記録の保存とウェブ送信
# ---------------------------------------------------------------
def save_state(core):
    tmp = STATE_FILE + ".tmp"
    text = json.dumps(core.snapshot(), ensure_ascii=False)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())          # 停電で、置きかえたファイルが空になっていないように
    _replace(tmp, STATE_FILE)
    save_accounts(core)


def load_servers():
    """見たことのあるサーバーと、表示の設定の「記録しないサーバー」を読む。"""
    d, st = store_guard.read_json(SERVERS_FILE)      # 読めないまま空で始めると、同じワールドの IP の対応が消えて分裂する
    if st in ("ok", "restored"):
        SERVERS.restore(d)
    SERVERS.set_ignore(_view_read().get("ignoreServers"))


def _view_read():
    """表示の設定.json を、読めない理由ごとの対処つきで読む(辞書。読めなければ {})。通信のたびの読み込み(_view_value)は速さのため、これを使わない"""
    return _guarded(VIEW_SETTINGS_FILE, {}, _is_dict)


_VIEW_CACHE = {"t": 0.0, "d": {}}


def _view_value(name, default=None):
    """表示の設定.json の値を1つ読む(通信のたびに呼ばれるので、読み直すのは5秒に1回)。"""
    now = time.time()
    if now - _VIEW_CACHE["t"] > 5:
        _VIEW_CACHE["t"] = now
        try:
            with open(VIEW_SETTINGS_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            _VIEW_CACHE["d"] = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            _VIEW_CACHE["d"] = {}
    v = _VIEW_CACHE["d"].get(name)
    return default if v is None else v


def _view_flag(name):
    """表示の設定.json の真偽の設定を1つ読む(読めなければ False)。"""
    try:
        with open(VIEW_SETTINGS_FILE, "r", encoding="utf-8") as f:
            return bool(json.load(f).get(name))
    except (OSError, ValueError, AttributeError):
        return False


def on_char_rename(old, new):
    """サーバーを分ける前の「名前」だけの記録を「名前@サーバー」へ引き継いだ(装備・被ダメも付けかえる)。"""
    if CHARS is not None:
        CHARS.rename_char(old, new)
    if DMG is not None:
        DMG.rename_char(old, new)
    if COIN is not None:
        COIN.rename_char(old, new)


def merge_server_records(core, old, new):
    """同じワールドが別の IP で記録されていた: 「名前@古い IP」の記録を「名前@代表の IP」へ付けかえる(MD・キャラ・装備・被ダメ・家計簿・倉庫)。
    両方に同じキャラの記録があれば、新しい方を元にまとめる。何度呼んでも同じ(付けかえるものが無ければ何もしない)。"""
    suf_o, suf_n = "@" + old, "@" + new
    fix = lambda n: n[:-len(suf_o)] + suf_n if isinstance(n, str) and n.endswith(suf_o) else n
    names = set(k for k in list(core.chars) + list(core.char_info) if fix(k) != k)
    names |= set(h.get("char") for h in core.history if fix(h.get("char")) != h.get("char"))
    names |= set(v for d in (core.gid_name, core.aid_name) for v in d.values() if fix(v) != v)
    if CHARS is not None:
        names |= set(k for k in CHARS.chars if fix(k) != k)
    if DMG is not None:
        names |= set(k for d in (DMG.stats, DMG.gstats, DMG.ails, DMG.acts) for k in d if fix(k) != k)
    if COIN is not None:
        names |= set(k for k in COIN.active if fix(k) != k)
    for n in sorted(names):
        core.rename_char(n, fix(n))
        if CHARS is not None:
            CHARS.rename_char(n, fix(n))
        if DMG is not None:
            DMG.rename_char(n, fix(n))
        if COIN is not None:
            COIN.rename_char(n, fix(n))
    for side, n in list(core.currents.items()):
        core.currents[side] = fix(n)
    for c in core.conn.values():
        if c.get("name"):
            c["name"] = fix(c["name"])
    core._claimed = set(fix(n) for n in core._claimed)
    nv = migrate_view_settings(fix)
    ns = (CHARS.rename_srv(old, new) if CHARS is not None else 0)
    nl = (LEDGER.rename_srv(old, new) if LEDGER is not None else 0)
    if names or ns or nl:
        core.changed = True
        print("[サーバー] {} の記録を {} へ付けかえました: キャラ {}人・倉庫 {}枠・家計簿 {}件".format(old, new, len(names), ns, nl))
    if nv:
        print("[サーバー] {} のキャラの画面の設定(アカウント・色・隠す・並び など) {}件を {} へ付けかえました".format(old, nv, new))
    return len(names) + ns + nl + nv


_CHAR_SETTING_MAPS = ("charAcc", "charColor", "hwExp", "carryIgnore")     # 表示の設定.json の {キャラ: 値}
_CHAR_SETTING_LISTS = ("hiddenChars", "charOrder")                        # 表示の設定.json の [キャラ, ...]


def migrate_view_settings(fix):
    """表示の設定.json のキャラごとの設定を、付けかえた名前(fix(古い名前))へ移す。両方あれば新しい名前の方を残す(持ち物の無視はまとめる)。"""
    v = _view_read()
    if not v:
        return 0
    n = 0
    for k in _CHAR_SETTING_MAPS:
        d = v.get(k)
        if not isinstance(d, dict):
            continue
        for c in [c for c in d if fix(c) != c]:
            val = d.pop(c)
            if k == "carryIgnore" and isinstance(d.get(fix(c)), list) and isinstance(val, list):
                d[fix(c)] = sorted(set(d[fix(c)]) | set(val), key=str)
            else:
                d.setdefault(fix(c), val)
            n += 1
    for k in _CHAR_SETTING_LISTS:
        L = v.get(k)
        if not isinstance(L, list) or not any(fix(c) != c for c in L):
            continue
        out = []
        for c in L:
            c = fix(c)
            if c not in out:
                out.append(c)
        n += sum(1 for c in L if fix(c) != c)
        v[k] = out
    if n:
        try:
            _write_json(VIEW_SETTINGS_FILE, v, indent=1)
            _VIEW_CACHE["t"] = 0.0
        except OSError as e:
            print("[サーバー] 画面の設定を付けかえられませんでした(次の起動でやり直します):", e)
            return 0
    return n


def clean_accounts(core):
    """保存してあるアカウントID の読み違いを片づける(画面で手で決めた・名前を付けたアカウントは残す)。"""
    keep = set()
    try:
        v = _view_read()
        keep |= set(str(a) for a in (v.get("charAcc") or {}).values())
        keep |= set(str(a) for a in (v.get("accNames") or {}))
    except (OSError, ValueError, AttributeError):
        pass
    drop = core.clean_accounts(keep)
    if drop:
        save_accounts(core)
    return drop


def apply_server_alias(core):
    """まとめた IP(SERVERS.alias)の記録が残っていれば付けかえる(起動時・記録の取り込みのあと)。"""
    n = 0
    for old in sorted(SERVERS.alias):
        new = SERVERS.canon(old)
        if new != old:
            n += merge_server_records(core, old, new)
    return n


def _all_char_names(core):
    """記録に出てくるキャラ名を全部(MD・キャラの情報・入場履歴・装備・被ダメ・家計簿)。"""
    names = set(core.chars) | set(core.char_info)
    names |= set(h.get("char") for h in core.history)
    names |= set(v for d in (core.gid_name, core.aid_name) for v in d.values())
    if CHARS is not None:
        names |= set(CHARS.chars)
    if DMG is not None:
        for d in (DMG.stats, DMG.gstats, DMG.ails, DMG.acts):
            names |= set(d)
    if LEDGER is not None:
        with LEDGER.lock:
            names |= set(r.get("c") for r in LEDGER.rows)
    return set(n for n in names if isinstance(n, str) and n)


def _gid_of(core, name):
    g = (core.char_info.get(name) or {}).get("gid")
    if g:
        return str(g)
    return next((str(k) for k, v in core.gid_name.items() if v == name), None)


def plan_plain_merge(core):
    """サーバーを分ける前(v2.58.9x まで)の「名前」だけの記録 → 同じキャラの「名前@サーバー」の記録へ。
    起動時の引き継ぎ(md_core._claim)は「名前@サーバー」の記録がまだ無いときだけなので、両方できてしまうと
    同じキャラが「名前」と「名前@サーバー」の2人に分かれたまま残っていた(2026-12-11 Resi の記録: Fox_Eleven と Fox_Eleven@.201)。
    行き先は ① 同じ名前の「名前@サーバー」が1人だけ → その人(ただし GID が両方分かっていて違えば別のキャラ → まとめない)
            ② 2人以上(同じ名前のキャラが別のワールドにいる)→ GID が同じ人。決まらなければまとめない
    戻り値: ([(古い名前, 新しい名前)], [(名前, 理由)])"""
    names = _all_char_names(core)
    by_base = {}
    for n in names:
        if "@" in n:
            by_base.setdefault(n.rsplit("@", 1)[0], set()).add(n)
    plan, skip = [], []
    for p in sorted(n for n in names if "@" not in n):
        cands = sorted(by_base.get(p) or ())
        if not cands:
            continue                                 # まだ「名前@サーバー」の記録が無い → 次にログインしたとき _claim が引き継ぐ
        g = _gid_of(core, p)
        if len(cands) == 1:
            cg = _gid_of(core, cands[0])
            if g and cg and g != cg:
                skip.append((p, "キャラの番号(GID)がちがう({} と {})。作り直したキャラなど".format(g, cg)))
                continue
            plan.append((p, cands[0]))
            continue
        same = [c for c in cands if g and _gid_of(core, c) == g]
        if len(same) == 1:
            plan.append((p, same[0]))
        else:
            skip.append((p, "同じ名前のキャラが {} つのワールドにいて、どちらか決まらない".format(len(cands))))
    return plan, skip


def rename_char_everywhere(core, old, new):
    """キャラ old の記録を全部 new へ付けかえる(両方あればまとめる)。"""
    core.rename_char(old, new)
    if CHARS is not None:
        CHARS.rename_char(old, new)
    if DMG is not None:
        DMG.rename_char(old, new)
    if LEDGER is not None:
        LEDGER.rename_char(old, new)
    if COIN is not None:
        COIN.rename_char(old, new)
    for side, n in list(core.currents.items()):
        if n == old:
            core.currents[side] = new
    for c in core.conn.values():
        if c.get("name") == old:
            c["name"] = new
    core._claimed.discard(old)
    core._claimed.add(new)
    migrate_view_settings(lambda n: new if n == old else n)
    core.changed = True


def link_orphan_ips(core):
    """記録の「名前@IP」にだけ残っていて、サーバーの一覧(SERVERS.known)に無い IP(サーバー.json が読めず作り直された・
    衝突コピーから戻した記録など)。マップサーバーの行き先(addr)でその IP を教えたワールドが1つだけなら、そこへまとめる。"""
    ips = set(n.rsplit("@", 1)[1] for n in _all_char_names(core) if "@" in n)
    n = 0
    for ip in sorted(ips):
        if SERVERS.canon(ip) != ip or ip in SERVERS.known:
            continue
        worlds = set(SERVERS.canon(v) for a, v in SERVERS.addr.items() if v and a.rpartition(":")[0] == ip)
        if len(worlds) == 1 and SERVERS.link(ip, worlds.pop(), "記録にだけ残っていたマップサーバーの IP"):
            n += 1
    return n + link_ips_by_gid(core)


def link_ips_by_gid(core):
    """ワールド名が分からない IP(一覧に無い・名前が取れていない)の記録に、名前も GID も同じキャラが
    ワールド名の分かっている IP にいれば、同じワールド(同じキャラは1つのワールドにしかいない)。行き先が1つに決まるときだけまとめる。
    (ワールドが違えば GID が重なることはありうるので、名前も同じことを条件にする)"""
    names = [n for n in _all_char_names(core) if "@" in n]
    named = {}
    for n in names:
        b, ip = n.rsplit("@", 1)
        c = SERVERS.canon(ip)
        g = _gid_of(core, n)
        if g and SERVERS.names.get(c):
            named.setdefault((b, g), set()).add(c)
    out = 0
    seen = set()
    for n in sorted(names):
        c = SERVERS.canon(n.rsplit("@", 1)[1])
        if c in seen or SERVERS.names.get(c):
            continue
        seen.add(c)
        worlds = set()
        for m in names:
            mb, mip = m.rsplit("@", 1)
            g = _gid_of(core, m) if SERVERS.canon(mip) == c else None
            if g:
                worlds |= named.get((mb, g), set())
        if len(worlds) == 1 and SERVERS.link(c, worlds.pop(), "名前と GID が同じキャラがいる"):
            out += 1
    return out


def record_files():
    """「修復」で写し(衝突コピー・読めなかった記録)をまとめる記録のファイル"""
    return [SERVERS_FILE, STATE_FILE, CHAR_STATE_FILE, DMG_FILE, ACCOUNTS_FILE]


def _merge_copy(core, base, d):
    """記録の写し d(base の形)を、いまの記録へまとめる。同じキャラは今までのまとめと同じ決まり(MD は最後に見た方・CT は両方、
    装備は更新の新しい方、被ダメは無い場所だけ足す)。いまの記録を消すことはない。まとめたキャラの数を返す。"""
    tag = "\x00写し\x00"
    n = 0
    if base == os.path.basename(STATE_FILE):
        tmp = md_core.MDCore({}, log=lambda *a: None)
        tmp.restore(d)
        for name in set(tmp.chars) | set(tmp.char_info):
            if name in tmp.chars:
                core.chars[tag + name] = tmp.chars[name]
            if name in tmp.char_info:
                core.char_info[tag + name] = tmp.char_info[name]
            core.rename_char(tag + name, name)
            n += 1
        have = set((h.get("char"), h.get("t"), h.get("map")) for h in core.history)
        add = [h for h in tmp.history if (h.get("char"), h.get("t"), h.get("map")) not in have]
        if add:
            core.history = sorted(core.history + add, key=lambda h: h.get("t") or 0)[-md_core.HISTORY_MAX:]
        for dst, src in ((core.gid_name, tmp.gid_name), (core.aid_name, tmp.aid_name), (core.quest_meta, tmp.quest_meta)):
            for k, v in src.items():
                dst.setdefault(k, v)
        core.account_aids |= set(tmp.account_aids)
    elif base == os.path.basename(CHAR_STATE_FILE) and CHARS is not None:
        for name, v in (d.get("chars") or {}).items():
            CHARS.chars[tag + name] = v
            CHARS.rename_char(tag + name, name)
            n += 1
        for key in ("sets", "shadows", "sim_links"):
            for k, v in (d.get(key) or {}).items():
                getattr(CHARS, key).setdefault(k, v)
        for owner, slots in (d.get("stores") or {}).items():
            mine = CHARS.stores.setdefault(owner, {})
            for k, v in slots.items():
                if k not in mine or (v.get("t") or 0) > (mine[k].get("t") or 0):
                    mine[k] = v
        CHARS.changed = True
    elif base == os.path.basename(DMG_FILE) and DMG is not None:
        names = set()
        for key in ("stats", "gstats", "ails", "acts"):
            mine = getattr(DMG, key)
            for name, places in (d.get(key) or {}).items():
                names.add(name)
                if name not in mine:
                    mine[name] = places
                elif isinstance(places, dict) and isinstance(mine[name], dict):
                    for w, v in places.items():
                        mine[name].setdefault(w, v)
        for k, v in (d.get("sets") or {}).items():
            DMG.sets.setdefault(k, v)
        DMG.changed = True
        n = len(names)
    elif base == os.path.basename(SERVERS_FILE):
        for k in ("names", "alias", "addr"):
            mine = getattr(SERVERS, k)
            for a, b in (d.get(k) or {}).items():
                mine.setdefault(a, b)
        for ip, v in (d.get("known") or {}).items():
            if SERVERS.canon(ip) not in SERVERS.known:
                SERVERS.known[SERVERS.canon(ip)] = v
        SERVERS.changed = True
        n = 0
    elif base == os.path.basename(ACCOUNTS_FILE):
        core.account_aids |= set(int(x) for x in d or [])
    core.changed = True
    return n


def merge_record_copies(core, put_away=True):
    """衝突コピー(md_state-PC名.json など)と「読めなかった記録」を、いまの記録へまとめる。まとめた写しは「まとめ済みの写し」へ移す(消さない)。
    サーバーの対応を先に入れる(そのあとの IP のまとめ直しで、写しの「名前@IP」も付けかわる)。
    戻り値: [{"file": 写しの名前, "chars": まとめたキャラの数} または {"file", "error"}]"""
    names = [os.path.basename(p) for p in record_files()]
    copies = store_guard.find_copies(DATA_HOME, names)
    copies.sort(key=lambda x: (names.index(x[0]), x[1]))
    out = []
    if copies:
        try:
            records_backup()
        except Exception as e:
            print("[修復] バックアップを取れませんでした:", e)
    for base, path in copies:
        rel = os.path.relpath(path, DATA_HOME)
        target = {os.path.basename(f): f for f in record_files()}[base]
        if store_guard.blocked(target) or (target == CHAR_STATE_FILE and CHARS is None) or (target == DMG_FILE and DMG is None):
            out.append({"file": rel, "error": "{} がこの起動で読めていないので、まとめません(ツールを起動し直してから、もう一度押してください)".format(base)})
            continue
        d, st = store_guard.read_json(path, restore=False, backup=False)      # 写しは戻さない・よけない(読めなければ残しておく)
        if st == "corrupt":         # 中身が壊れている写しは、まとめられない。毎回出ないよう片づける(消さない)
            try:
                store_guard.put_away(path, DATA_HOME, "壊れていた写し")
                out.append({"file": rel, "error": "中身が壊れていて読めません(「{}」の中の「壊れていた写し」へ移しました)".format(store_guard.MERGED_DIR)})
            except OSError:
                out.append({"file": rel, "error": "中身が壊れていて読めません"})
            continue
        if st != "ok":
            out.append({"file": rel, "error": "読めません(OneDrive の同期が終わってから、もう一度押してください)"})
            continue
        try:
            n = _merge_copy(core, base, d)
        except Exception as e:
            out.append({"file": rel, "error": repr(e)})
            continue
        if put_away:
            try:
                store_guard.put_away(path, DATA_HOME)
            except OSError as e:
                print("[修復] {} を片づけられませんでした(次の修復でもう一度まとめます。同じ中身なので増えません): {}".format(rel, e))
        out.append({"file": rel, "chars": n})
        print("[修復] 記録の写し {} をまとめました(キャラ {}人)".format(rel, n))
    return out


def storage_diag():
    """記録の置き場所の調べ: OneDrive の中か・クラウドのみのファイル・衝突コピーなどの写し・この起動で書かないファイル。"""
    files = record_files() + [LEDGER_FILE]
    return {"onedrive": store_guard.onedrive_root(DATA_HOME),
            "cloud_only": [os.path.basename(p) for p in files if os.path.exists(p) and store_guard.is_cloud_only(p)],
            "copies": [os.path.relpath(p, DATA_HOME) for _, p in store_guard.find_copies(DATA_HOME, [os.path.basename(p) for p in files])],
            "blocked": sorted(os.path.basename(p) for p in store_guard.BLOCKED)}


def startup_diag():
    """起動のしかたの調べ(画面の「修復」と動作ログ用): この exe・自動起動の行き先・別の場所で動いている exe・記録の置き場所。"""
    st = instance_check.startup_status()
    return {"version": VERSION, "exe": sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__),
            "frozen": bool(getattr(sys, "frozen", False)), "data": DATA_HOME,
            "startup": st, "others": instance_check.other_exes() if getattr(sys, "frozen", False) else [],
            "storage": storage_diag()}


# ---------------------------------------------------------------
#  修復(歯車): トラッカーの全機能のデータを点検して直す(repair_core.py が中心。ここは「何を点検するか」の表)
# ---------------------------------------------------------------
BUNDLED_JSON = ["calc_data.json", "gear_info.json", "id2name.json", "item_link.json", "item_names_fix.json", "mob_ids.json", "mob_info.json",
                "option_names.json", "packet_lengths.json", "skill_counter.json", "skill_hits.json", "skill_info.json", "skill_names.json",
                "skill_tree.json", "ail_counter.json", "screen_loc.json", "ratorio_cdn/map.json"]
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _is_list(x):
    return isinstance(x, list)


def repair_specs(core, lock):
    """修復が点検する機能の一覧: [repair_core.Feature, …]。メモリの中の記録(core など)は lock を取って触る。"""
    RC = repair_core
    S = RC.Spec

    def locked(fn):
        def run(*a):
            with lock:
                return fn(*a)
        return run

    def merge(base):
        def go(d):
            with lock:
                _merge_copy(core, base, d)
                core.changed = True
        return go

    def resave_accounts():
        _ACC_LAST[0] = None
        save_accounts(core)

    fts = []
    # --- 記録の本体(MD・キャラ・被ダメ・サーバー) ---
    fts.append(RC.Feature("md", "MD・クエストの記録", [
        S(STATE_FILE, label="md_state.json", validate=_is_dict, resave=locked(lambda: save_state(core)), merge_in=merge(os.path.basename(STATE_FILE))),
        S(ACCOUNTS_FILE, label="accounts.json", validate=_is_list, resave=locked(resave_accounts), merge_in=merge(os.path.basename(ACCOUNTS_FILE)))]))
    if CHARS is not None:
        fts.append(RC.Feature("chars", "キャラ・装備の記録", [
            S(CHAR_STATE_FILE, label="char_state.json", validate=_is_dict, resave=locked(save_chars), merge_in=merge(os.path.basename(CHAR_STATE_FILE)))]))
    if DMG is not None:
        fts.append(RC.Feature("dmg", "被ダメ・対策の記録", [
            S(DMG_FILE, label="被ダメ記録.json", validate=_is_dict, resave=locked(save_dmg), merge_in=merge(os.path.basename(DMG_FILE))),
            S(DMG_RAW_FILE, label="被ダメ_確認用データ.json", validate=_is_dict, regenerable=True, stateless=True)]))
    fts.append(RC.Feature("servers", "サーバーの対応(同じワールドのまとめ)", [
        S(SERVERS_FILE, label="サーバー.json", validate=_is_dict, resave=locked(save_servers), merge_in=merge(os.path.basename(SERVERS_FILE)))]))
    # --- 家計簿・相場 ---
    if LEDGER is not None:
        fts.append(RC.Feature("ledger", "家計簿", [
            S(LEDGER_FILE, label="家計簿.json", validate=lambda x: isinstance(x, dict) and isinstance(x.get("rows", []), list),
              resave=LEDGER.resave, merge_in=LEDGER.merge_file)]))
    if MARKET is not None:
        def market_resave():
            MARKET.dirty = True
            MARKET.save()
        fts.append(RC.Feature("market", "相場(露店の取引履歴)", [
            S(MARKET_FILE, label="相場.json", validate=_is_dict, resave=market_resave, reload=MARKET.load),
            S(MARKET.count_path, label="相場_取得回数.json", validate=_is_dict, regenerable=True, reload=MARKET.load)]))
    if SHARED is not None:
        fts.append(RC.Feature("shared", "共有相場(身内の相場)", [
            S(SHARED_FILE, label="共有相場.json", validate=lambda x: isinstance(x, dict) and isinstance(x.get("items"), dict),
              resave=SHARED.save, reload=SHARED.load, regenerable=True)]))
    # --- MD マップ DB・道のり記録 ---
    if MAPDB is not None:
        fts.append(RC.Feature("mapdb", "MD のマップ DB(部屋・階の表・階ごとの被ダメ)", [
            S(MAPDB_FILE, kind="sqlite", label="MDマップ.db", flush=lambda: MAPDB.flush(True), close=MAPDB.close_for_repair,
              reopen=MAPDB.reopen, backup=MAPDB.backup)]))
    fts.append(RC.Feature("loc", "道のり記録(試験)", [
        S(LOC_DIR, kind="jsonl-dir", label="道のり記録\\*.jsonl", release=(LOC.release if LOC is not None else None))]))
    # --- 回廊・公式・ランタン ---
    if KAIROU is not None:
        fts.append(RC.Feature("kairou", "回廊タブの参加予定", [
            S(KAIROU_FILE, label="回廊の連携.json", validate=_is_dict, resave=KAIROU.save, reload=KAIROU.load)]))
    if COIN is not None:
        fts.append(RC.Feature("coin", "回廊の討伐報告・亡国の硬貨", [
            S(COIN_FILE, label="回廊の硬貨.json", validate=_is_dict, resave=locked(lambda: COIN.save(force=True)), reload=COIN.load)]))

    def official_custom(fix):
        out = []
        d = os.path.join(DATA_HOME, "公式マップ")
        bad = []
        try:
            for f in os.listdir(d):
                if f.lower().endswith(".png"):
                    p = os.path.join(d, f)
                    try:
                        with open(p, "rb") as fh:
                            head = fh.read(8)
                    except OSError:
                        continue
                    if head != PNG_MAGIC:
                        bad.append(p)
        except OSError:
            pass
        if not bad:
            out.append((RC.OK, "公式マップの画像", "問題なし"))
        elif not fix:
            out.append((RC.TODO, "公式マップの画像", "壊れた画像が {} 枚あります。「読めなかった記録」へよけて、開くとき取り直します".format(len(bad))))
        else:
            n = 0
            for p in bad:
                try:
                    store_guard.aside(p, os.path.join(DATA_HOME, store_guard.ASIDE_DIR, "公式マップ"))
                    n += 1
                except OSError:
                    pass
            out.append((RC.FIXED if n == len(bad) else RC.FAILED, "公式マップの画像",
                        "壊れた画像 {} 枚をよけました(開くとき公式から取り直します)".format(n) if n == len(bad) else "壊れた画像 {} 枚のうち {} 枚しかよけられませんでした".format(len(bad), n)))
        return out
    if OFFICIAL is not None:
        def official_resave():
            OFFICIAL.changed = True
            OFFICIAL.save()
        fts.append(RC.Feature("official", "公式のモンスター情報・マップ画像", [
            S(OFFICIAL_FILE, label="公式モンスター.json", validate=_is_dict, resave=official_resave, reload=OFFICIAL.load, regenerable=True)],
            custom=official_custom))
    fts.append(RC.Feature("lantern", "ランタンハント", [S(LANTERN_FILE, label="ランタンハント.json", validate=_is_dict, stateless=True)]))
    # --- 計算機・名前の手直し ---
    fts.append(RC.Feature("calc", "計算機・名前の手直し", [
        S(SIM_CHARS_FILE, label="計算機のキャラ.json", validate=_is_dict, stateless=True),
        S(SANDBAG_FILE, label="サンドバックマン記録.json", validate=_is_dict, stateless=True),
        S(ITEM_FIX_FILE, label="アイテム名の手直し.json", validate=_is_dict, stateless=True),
        S(SKILL_FIX_FILE, label="スキル名の手直し.json", validate=_is_dict, stateless=True),
        S(SHARED_LINKS_FILE, label="共有の結びつけ.json", validate=lambda x: isinstance(x, dict) and isinstance(x.get("links"), dict), stateless=True, regenerable=True)]))
    # --- 設定・利用キー・画面 ---
    fts.append(RC.Feature("config", "設定(設定.json)", [S(CONFIG_FILE, label="設定.json", validate=_is_dict, stateless=True)]))
    if LIC is not None:
        fts.append(RC.Feature("license", "利用キー", [
            S(LIC.path, label=os.path.basename(LIC.path), validate=_is_dict, resave=LIC._save, reload=LIC.load)]))
    geo = os.path.join(DATA_HOME, "窓の位置.json")
    fts.append(RC.Feature("view", "画面の設定・窓の位置", [
        S(VIEW_SETTINGS_FILE, label="表示の設定.json", validate=_is_dict, stateless=True),
        S(geo, label="窓の位置.json", validate=_is_dict, stateless=True, regenerable=True)]))

    def ratorio_custom(fix):
        r = RATORIO
        try:
            files = ((r.manifest or {}).get("files") or {})
            missing = [p for p in files if not os.path.isfile(os.path.join(r.folder, *p.split("/")))]
        except Exception as e:
            return [(RC.FAILED, "計算機のファイル", "調べられませんでした: {!r}".format(e))]
        if not r.manifest:
            return [(RC.OK, "計算機のファイル", "まだ取り込んでいません(画面の「計算機」から取り込めます)")]
        if not missing:
            return [(RC.OK, "計算機のファイル", "問題なし({} 個がそろっています)".format(len(files)))]
        if not fix:
            return [(RC.TODO, "計算機のファイル", "{} 個のファイルが欠けています。取り直します(公式のフォークから・裏で)".format(len(missing)))]
        try:
            r.update()
            return [(RC.FIXED, "計算機のファイル", "{} 個のファイルが欠けていたので、取り直しを始めました(裏で数分かかります)".format(len(missing)))]
        except Exception as e:
            return [(RC.FAILED, "計算機のファイル", "{} 個が欠けていますが、取り直しを始められませんでした: {!r}".format(len(missing), e))]
    mf = os.path.join(RATORIO.folder, ratorio_core.MANIFEST) if RATORIO is not None else ""
    if RATORIO is not None:
        fts.append(RC.Feature("ratorio", "計算機(ROラトリオHub)の本体", [
            S(mf, label=ratorio_core.MANIFEST, validate=_is_dict, regenerable=True,
              reload=lambda: setattr(RATORIO, "manifest", RATORIO._load_manifest()))], custom=ratorio_custom))

    def misc_custom(fix):
        out = []
        p = os.path.join(DATA_HOME, "アップデート確認の番号.txt")
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    v = f.read().strip().lower()
                good = bool(re.fullmatch(r"[0-9a-f]{32}", v))
            except OSError as e:
                return [(RC.FAILED, "アップデート確認の番号.txt", "読めません: {}".format(e))]
            if good:
                out.append((RC.OK, "アップデート確認の番号.txt", "問題なし"))
            elif not fix:
                out.append((RC.TODO, "アップデート確認の番号.txt", "形が違います。作り直します"))
            else:
                try:
                    store_guard.aside(p)
                    out.append((RC.FIXED, "アップデート確認の番号.txt", "形が違ったのでよけました(次のアップデート確認で作り直します)"))
                except OSError as e:
                    out.append((RC.FAILED, "アップデート確認の番号.txt", "よけられません: {}".format(e)))
        return out
    fts.append(RC.Feature("misc", "クエスト名の控え・アップデートの番号", [
        S(NAMES_CACHE, label="quest_names_cache.json", validate=_is_dict, stateless=True, regenerable=True)], custom=misc_custom))
    fts.append(RC.Feature("bundled", "同梱データ(exe の中の表・画面)", custom=bundled_custom))
    fts.append(RC.Feature("place", "記録の置き場所(書き込み・空き容量・OneDrive)", custom=place_custom))
    return fts


def bundled_custom(fix):
    """exe(またはソース)に同梱のデータ・画面が読めるか。壊れていれば、直せない(アップデートか入れ直しで直る)"""
    RC = repair_core
    bad, missing, n = [], [], 0
    for name in BUNDLED_JSON:
        p = resource(name)
        if not p:
            missing.append(name)
            continue
        try:
            with open(p, "rb") as f:
                json.loads(f.read().decode("utf-8-sig"))
            n += 1
        except (OSError, ValueError) as e:
            bad.append("{}({})".format(name, type(e).__name__))
    app = resource("app.html")
    if not app:
        missing.append("app.html")
    else:
        try:
            with open(app, "r", encoding="utf-8") as f:
                html = f.read()
            for src in re.findall(r'<script src="(web/[A-Za-z0-9_]+\.js)"', html):
                p = resource(src)
                if not p or os.path.getsize(p) == 0:
                    missing.append(src)
                else:
                    n += 1
        except OSError as e:
            bad.append("app.html({})".format(type(e).__name__))
    if not bad and not missing:
        return [(RC.OK, "同梱ファイル", "問題なし({} 個を確認)".format(n))]
    why = []
    if bad:
        why.append("壊れている: " + "、".join(bad))
    if missing:
        why.append("見つからない: " + "、".join(missing))
    return [(RC.FAILED, "同梱ファイル", "; ".join(why) + "。exe の中身なので、ここでは直せません。アップデート(または exe の入れ直し)で直ります")]


def place_custom(fix):
    """記録を置いているフォルダ: 書けるか・空き容量・OneDrive の中か・クラウドのみのファイル"""
    RC = repair_core
    out = []
    probe = os.path.join(DATA_HOME, "_書き込み確認_{}.tmp".format(os.getpid()))
    try:
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        out.append((RC.OK, "書き込み", "問題なし"))
    except OSError as e:
        out.append((RC.FAILED, "書き込み", "記録のフォルダ({})に書けません({})。フォルダの権限・読み取り専用・ウイルス対策の制限を確かめてください。書けないと記録が保存されません".format(DATA_HOME, e)))
    try:
        free = shutil.disk_usage(DATA_HOME).free
        if free < 100 * 1024 * 1024:
            out.append((RC.FAILED, "空き容量", "あと {} MB しかありません。保存に失敗することがあります。ディスクを空けてください".format(free // 1048576)))
        else:
            out.append((RC.OK, "空き容量", "問題なし(あと {:.1f} GB)".format(free / 1073741824)))
    except OSError:
        pass
    sd = storage_diag()
    if sd["onedrive"]:
        out.append((RC.FAILED, "OneDrive", "記録が OneDrive の中にあります。同期とぶつかると記録が読めなかったり、写しができて分かれたりします。"
                    "ツールを終了してから、フォルダごと OneDrive の外(例: C:\\Fox_MD_Tracker)へ移し、ショートカットを作り直してください(自動では移せません)"))
    else:
        out.append((RC.OK, "OneDrive", "外(正常)"))
    files = [p for p in record_files() + [LEDGER_FILE, MARKET_FILE, KAIROU_FILE, SHARED_FILE, CONFIG_FILE, VIEW_SETTINGS_FILE] if os.path.exists(p)]
    cloud = [p for p in files if store_guard.is_cloud_only(p)]
    if not cloud:
        out.append((RC.OK, "クラウドのみのファイル", "なし"))
    elif not fix:
        out.append((RC.TODO, "クラウドのみのファイル", "{} 個が OneDrive のクラウドにだけあります(「常にこのデバイスに保持」にします)".format(len(cloud))))
    else:
        store_guard.pin_local([DATA_HOME] + cloud)
        left = [os.path.basename(p) for p in cloud if store_guard.is_cloud_only(p)]
        out.append((RC.FIXED, "クラウドのみのファイル", "「常にこのデバイスに保持」にしました") if not left else
                   (RC.FAILED, "クラウドのみのファイル", "{} は、まだクラウドのみです。OneDrive を起動し、ネットにつないでください".format("、".join(left))))
    if sd["copies"]:
        out.append((RC.OK, "同期の写し(衝突コピー)", "{} 個あります(記録の本体の分は修復でまとめます。ほかの機能の写しは自動ではまとめず、そのまま残しています)".format(len(sd["copies"]))))
    return out


def repair_all(core, lock, fix=True):
    """歯車の「修復」: 全機能を点検・修復する。戻り値は 機能ごとの結果(repair_core.run)+ 分裂まとめ・自動起動の結果(下の特別な2つ)。
    fix=False は下見(何も書きかえない)。呼ぶ側は lock を持たないこと(中で必要なときだけ取る)。"""
    RC = repair_core
    res = RC.run(repair_specs(core, lock), fix)
    return res


def split_features(split, preview=False):
    """repair_split の結果(preview=True のときは GET の下見の形)から、画面に出す2つの機能の結果を作る:
    「キャラ・サーバーの分裂」と「Windows 起動時の自動起動」"""
    RC = repair_core
    items = []
    if preview:
        m, s = split.get("merged") or [], split.get("skipped") or []
        items.append(RC._item("名前だけの古い記録", RC.TODO if m else RC.OK, "{} 人を「名前@サーバー」へまとめます".format(len(m)) if m else "まとめるものはありません"))
        if s:
            items.append(RC._item("別のキャラとして残すもの", RC.OK, "{} 人(GID が違うなど、別のキャラなので残します)".format(len(s))))
        copies = (split.get("diag") or {}).get("storage", {}).get("copies") or []
        items.append(RC._item("記録の写し(衝突コピーなど)", RC.TODO if copies else RC.OK, "{} 個をまとめます".format(len(copies)) if copies else "なし"))
    else:
        recs = split.get("records") or 0
        merged = split.get("merged") or []
        sb, sa = split.get("servers_before") or 0, split.get("servers_after") or 0
        items.append(RC._item("サーバー(同じワールドの IP)", RC.FIXED if sa < sb else RC.OK,
                              "サーバー {} → {} 個にまとめました".format(sb, sa) if sa < sb else "分かれているものはありません"))
        items.append(RC._item("別の IP に分かれていた記録", RC.FIXED if recs else RC.OK, "{} 件を付けかえました".format(recs) if recs else "なし"))
        items.append(RC._item("名前だけの古い記録", RC.FIXED if merged else RC.OK, "{} 人を「名前@サーバー」へまとめました".format(len(merged)) if merged else "まとめるものはありません"))
        if split.get("skipped"):
            items.append(RC._item("別のキャラとして残したもの", RC.OK, "{} 人(別のキャラなので残しました)".format(len(split["skipped"]))))
        for c in split.get("copies") or []:
            if c.get("error"):
                items.append(RC._item("記録の写し " + c["file"], RC.FAILED, "まとめられませんでした: " + c["error"]))
            else:
                items.append(RC._item("記録の写し " + c["file"], RC.FIXED, "まとめました(キャラ {} 人。写しは「まとめ済みの写し」へ移しました)".format(c.get("chars"))))
    feats = [RC.summarize("split", "キャラ・サーバーの分裂(まとめ直し)", items)]
    diag = split.get("diag") or {}
    st = diag.get("startup") or {}
    others = diag.get("others") or []
    sitems = []
    if not diag.get("frozen"):
        sitems.append(RC._item("自動起動", RC.OK, "開発版(ソースから動かしているため調べません)"))
    elif not st.get("on"):
        sitems.append(RC._item("自動起動", RC.OK, "なし(Windows 起動時には起動しません)"))
    elif split.get("fixed_startup"):
        sitems.append(RC._item("自動起動", RC.FIXED, "別の exe を指していたので、この exe に直しました"))
    elif st.get("ok"):
        sitems.append(RC._item("自動起動", RC.OK, "この exe を指しています(正常)"))
    elif preview:
        sitems.append(RC._item("自動起動", RC.TODO, "別の exe を指しています({})。この exe に直します".format(st.get("target") or "読めません")))
    else:
        sitems.append(RC._item("自動起動", RC.FAILED, "別の exe を指していて、直せませんでした({})".format(st.get("target") or "読めません")))
    if others:
        sitems.append(RC._item("別の場所で動いている exe", RC.FAILED,
                               "{}。記録がそれぞれの場所に別々に貯まります。使わない方を右下のアイコンから終了し、ショートカットを作り直してください(自動では止めません)".format("、".join(others))))
    feats.append(RC.summarize("startup", "Windows 起動時の自動起動・二重起動", sitems))
    return feats




def repair_split(core, fix_startup=True):
    """歯車の「修復」: 分かれたサーバー・キャラ・記録を1つにまとめ直す(何度押しても同じ。まとめるものが無ければ何もしない)。
    ① 同じワールドの IP をまとめ直す(ワールド名が同じ・マップサーバーの IP だった = 起動時と同じ PR #24 の処理)→ 記録を付けかえ
    ② 「名前」だけの古い記録を「名前@サーバー」へ(plan_plain_merge)
    ③ 自動起動が別の場所の exe を指していたら、いまの exe に直す(公開版の exe のときだけ)
    ⓪ 衝突コピー・読めなかった記録(OneDrive などの中で動かしたとき)を、いまの記録へまとめる(merge_record_copies)
    呼ぶ側が lock を持つこと。保存は呼んだ側(save_after_repair)。"""
    copies = merge_record_copies(core)
    before = len(SERVERS.known)
    cnt = [0]
    hook = SERVERS.on_merge

    def counted(old, new):                       # link の中でまとめた分の記録の付けかえも数える
        r = hook(old, new) if hook else merge_server_records(core, old, new)
        cnt[0] += r or 0
        return r
    SERVERS.on_merge = counted
    try:
        SERVERS.merge_by_name()
        SERVERS.merge_map_servers()
        link_orphan_ips(core)
        recs = apply_server_alias(core) + cnt[0]
    finally:
        SERVERS.on_merge = hook
    plan, skip = plan_plain_merge(core)
    for old, new in plan:
        rename_char_everywhere(core, old, new)
        print("[修復] {} の記録を {} へまとめました".format(old, new))
    for p, why in skip:
        print("[修復] {} はまとめませんでした: {}".format(p, why))
    if CHARS is not None:
        try:
            CHARS.claim_all()
        except Exception as e:
            print("[修復] 装備の受け渡しの片づけに失敗:", e)
    diag = startup_diag()
    fixed_startup = False
    st = diag["startup"]
    if fix_startup and diag["frozen"] and st["on"] and not st["ok"]:
        try:
            import tray
            tray.set_startup(True)
            fixed_startup = True
            print("[修復] Windows 起動時の自動起動を、この exe に直しました(前: {})".format(st["target"]))
            diag["startup"] = instance_check.startup_status()
        except Exception as e:
            print("[修復] 自動起動を直せませんでした:", e)
    SERVERS.changed = True
    core.changed = True
    out = {"ok": True, "servers_before": before, "servers_after": len(SERVERS.known), "records": recs,
           "merged": [[o, n] for o, n in plan], "skipped": [[p, w] for p, w in skip],
           "fixed_startup": fixed_startup, "diag": diag, "worlds": dict(SERVERS.names), "copies": copies}
    print("[修復] サーバー {}→{}・IP の付けかえ {}件・名前だけの記録のまとめ {}件・まとめなかった {}件・自動起動の直し {}".format(
        before, out["servers_after"], recs, len(plan), len(skip), "あり" if fixed_startup else "なし"))
    return out


def save_after_repair(core):
    save_servers()
    save_state(core)
    save_accounts(core)
    save_dmg()
    save_chars()


def save_servers():
    try:
        _write_json(SERVERS_FILE, SERVERS.snapshot(), indent=1)
    except Exception as e:
        SERVERS.changed = True      # 次の回でもう一度書く
        print("[サーバー] 保存できませんでした:", e)


ACCOUNTS_FILE = os.path.join(DATA_HOME, "accounts.json")


def load_accounts(core):
    """自分のアカウントID(起動し直しても、すぐ自分のキャラを見分けられるように)。"""
    d, st = store_guard.read_json(ACCOUNTS_FILE, validate=_is_list)
    try:
        if st in ("ok", "restored"):
            core.account_aids |= set(int(x) for x in d)
    except Exception:
        pass


_ACC_LAST = [None]


def save_accounts(core):
    text = json.dumps(sorted(core.account_aids))
    if text == _ACC_LAST[0] or store_guard.blocked(ACCOUNTS_FILE):            # 変わっていなければ書かない(Google Drive の同期を増やさない)
        return
    try:
        if store_guard.write_text(ACCOUNTS_FILE, text):      # .tmp に書いて置きかえる(途中で止まっても、半端なファイルを残さない)
            _ACC_LAST[0] = text
    except Exception:
        pass


NYAR_FIX_FILE = os.path.join(DATA_HOME, "nyar_fix.json")


def apply_nyar_fix(core):
    """nyar_fix.json があれば、ニャル様の回数をその内容で上書きする(1回だけ。終わったら名前を変える)。"""
    if not os.path.exists(NYAR_FIX_FILE):
        return
    try:
        with open(NYAR_FIX_FILE, "r", encoding="utf-8") as f:
            fix = json.load(f)
        for name, ny in fix.items():
            core._char(name)["nyar"] = ny
            print("[ニャル様] {} の今週の回数を {} に補正しました".format(name, ny.get("count")))
        core.changed = True
        os.replace(NYAR_FIX_FILE, NYAR_FIX_FILE + ".done")
    except Exception as e:
        print("nyar_fix.json を読めませんでした:", e)


def load_state(core):
    d, st = store_guard.read_json(STATE_FILE)
    if st in ("ok", "restored"):
        try:
            core.restore(d)
        except Exception as e:
            print("記録ファイルの中身が変です(新しく作ります):", e)


def build_payload(core, history=100):
    chars = {}
    used = set()
    where = core.where()
    for name, ch in core.chars.items():
        qs = {str(q): v["end"] for q, v in ch["quests"].items()}
        used.update(ch["quests"].keys())
        chars[name] = {"seen": ch.get("seen", 0), "quests": qs}
        entered = {str(q): v["entered"] for q, v in ch["quests"].items() if v.get("entered")}
        if entered:
            chars[name]["entered"] = entered      # クエストを受けた瞬間を見た時刻(MD なら入場した日時)。回廊タブの「最後に入った日時」に使う
        info = dict(core.char_info.get(name, {}))
        if info.get("account") is None and len(core.account_aids) == 1 and not core.acc_pruned:
            info["account"] = next(iter(core.account_aids))   # アカウントが1つだけならそれ(読み違いの ID を片づけて1つになったときは、本物の2つめのアカウントを消したかもしれないので、しない)
        for k in ("lv", "jobLv", "job", "account"):
            if info.get(k) is not None:
                chars[name][k] = info[k]
        if char_core is not None and info.get("job") is not None:
            chars[name]["jobName"] = char_core.job_name(info["job"])
        if ch.get("nyar"):
            chars[name]["nyar"] = ch["nyar"]
        if ch.get("deliv"):
            chars[name]["deliv"] = json.loads(json.dumps(ch["deliv"]))      # 24th ファンシーの納品の記録(品・個数・時刻)
        if ch.get("muscle"):
            chars[name]["muscle"] = json.loads(json.dumps(ch["muscle"]))      # 24th マッスルマーチ: 参加回数・経験値の累計・履歴
        if ch.get("anniv"):
            chars[name]["anniv"] = ch["anniv"]      # 24th: 夏美・ファンシーの討伐クエストの「現れた・消えた」
        if name in where:
            chars[name]["at"] = where[name]
        if DMG is not None:
            d = DMG.for_char(name)
            if d:
                chars[name]["dmg"] = d          # 被ダメのまとめ(MDごと)
            ail, act = DMG.for_char_status(name)
            if ail:
                chars[name]["ail"] = ail        # 受けた状態異常(MDごと)
            if act:
                chars[name]["act"] = act        # ダメージの無い技(MDごと)
            g = DMG.for_char_gear(name)
            if g:
                chars[name]["dmg_g"] = g        # 被ダメのまとめ(MDごと・装備セットごと)
        # イベント用クエスト: {ID: [イベント名, 種類]} (キャラの中に入れるとサーバー側の変更なしで届く)
        ev = {str(q): [core.events[q]["g"], core.events[q]["s"]] for q in ch["quests"] if q in core.events}
        if ev:
            chars[name]["ev"] = ev
    titles = {str(q): core.title(q) for q in used}
    spans = {str(q): core.quest_meta.get(q, {}).get("span", 0) for q in used}
    return {"version": VERSION, "edition": EDITION, "updated": int(time.time()), "chars": chars,
            "titles": titles, "spans": spans, "history": core.history[-history:], "accounts": sorted(core.account_aids),
            "anniv": {"nat": [md_core.ANNIV_NAT_FIRST, md_core.ANNIV_NAT_COUNT], "fancy": {str(q): m for q, m in md_core.ANNIV_FANCY_Q.items()},
                      "pharos": md_core.ANNIV_PHAROS_ENTRY}}


# ---------------------------------------------------------------
#  PCだけで見るリアルタイム画面 http://127.0.0.1:8788/
#  (この PC の中だけ。ネットには出ない・Netlifyのクレジットも使わない)
# ---------------------------------------------------------------
LIVE_PORT = 8788
SERVERS_FILE = os.path.join(DATA_HOME, "サーバー.json")   # 見たことのあるサーバー(キャラ選択サーバーの IP)と、そこで遊んだキャラ
# 開発者の PC だけ: 取り出したゲームの地図(.gat)の大きさを読む(読むだけ・配らない・書かない)。無ければ大きさは不明
# 順に探す: Yuel の元データ(F:)→ 他の PC に同期で届く写し(C:・受信専用)。環境変数 RO_DATA_DIR(RO_data フォルダ)があればそこだけ
_GAT_DIRS = [os.path.join(d, "data") for d in ([os.environ["RO_DATA_DIR"]] if os.environ.get("RO_DATA_DIR")
                                               else ["F:/Claude_Data/RO_data", "C:/Claude_Data/RO_data"])]
_GAT_SIZE = {}


def _gat_size(name):
    """マップ名 → [横, 縦](マスの数)。.gat が無ければ None。先頭は 'GRAT' [版2][横4][縦4]。"""
    if name in _GAT_SIZE:
        return _GAT_SIZE[name]
    r = None
    if re.match(r"^[\w@.\-]+$", name or ""):
        for d in _GAT_DIRS:
            try:
                with open(os.path.join(d, name + ".gat"), "rb") as fh:
                    h = fh.read(14)
                if h[:4] == b"GRAT":
                    r = list(struct.unpack_from("<II", h, 6))
                    break
            except OSError:
                pass
    _GAT_SIZE[name] = r
    return r


_GAT_GRID = {}


def _gat_grid(name):
    """マップ名 → {w, h, rle}: 通れるマス(種類 0・3)かどうかを、行(y=0 が南)を順に並べて「通れない・通れる・…」の連続の長さにしたもの。この PC の .gat だけから作る(配らない)。"""
    if name in _GAT_GRID:
        return _GAT_GRID[name]
    r = None
    if re.match(r"^[\w@.\-]+$", name or ""):
        for d in _GAT_DIRS:
            try:
                with open(os.path.join(d, name + ".gat"), "rb") as fh:
                    b = fh.read()
            except OSError:
                continue
            if b[:4] != b"GRAT":
                continue
            w, h = struct.unpack_from("<II", b, 6)
            if not (0 < w <= 1024 and 0 < h <= 1024) or len(b) < 14 + w * h * 20:
                continue
            runs, cur, n = [], False, 0
            for i in range(w * h):
                t = struct.unpack_from("<I", b, 14 + i * 20 + 16)[0]
                ok = t in (0, 3)
                if ok == cur:
                    n += 1
                else:
                    runs.append(n); cur = ok; n = 1
            runs.append(n)
            r = {"w": w, "h": h, "rle": runs}
            break
    _GAT_GRID[name] = r
    return r


def _pos_now(core):
    """いちばん新しくマップに入ったキャラの位置: {char, map, md, x, y, moving, live, size, t}。通信がまだなら {}。"""
    cur = [n for n in core.currents.values() if n]
    best = None
    for me in (DMG.me_now() if DMG is not None else []):
        c = core.conn.get(me["key"]) or {}
        n, m = c.get("name"), c.get("map")
        if not n or not m:
            continue
        t = c.get("map_t", 0)
        if best is None or t >= best[0]:
            best = (t, n, m, c, me)
    if not best:
        return {}
    t, n, m, c, me = best
    return {"char": n, "map": m, "md": c.get("md", "") if "@" in m else "", "x": me["x"], "y": me["y"], "moving": me["moving"],
            "live": n in cur, "size": _gat_size(m), "t": int(time.time())}


def _set_label(sid):
    """装備セットID(「装備+シャドウ」も)→ 画面に出す名前(記号・名前・自動の名前)。"""
    if CHARS is None or not sid:
        return ""
    out = []
    for part, table in zip(str(sid).split("+"), (CHARS.sets, CHARS.shadows)):
        st = table.get(part) or {}
        out.append(st.get("tag") or st.get("name") or st.get("auto") or part[:6])
    return " + ".join(out)


def _gear_hint(rooms):
    """階(部屋)ごとの被ダメの属性の割合から、登録した装備セット・シャドウセットのうち、耐性で多く減らせそうなものを並べる。
    目安 = Σ(その属性の割合 × 耐性%)。鎧の属性(属性の相性表)・DEF・MDEF・種族やサイズの軽減は入れていない(未対応)。固定ダメージ・属性なしは数えない。"""
    if CHARS is None:
        return
    cand = []
    for kind, table in (("main", CHARS.sets), ("shadow", CHARS.shadows)):
        for sid, st in table.items():
            if not st.get("tag"):
                continue                               # 手で登録した装備セットだけ(履歴は数が多いので出さない)
            try:
                prof = CHARS.items_profile(st.get("items"))
            except Exception:
                continue
            cand.append((kind, sid, st.get("tag") or "", st.get("name") or st.get("auto") or "", prof.get("res") or {}))
    for f in rooms:
        tot, by = 0, {}
        for d in f.get("dmg") or []:
            if d["kind"] == "固定" or not d["ele"] or d["ele"] == "属性なし":
                continue
            by[d["ele"]] = by.get(d["ele"], 0) + d["sum"]
            tot += d["sum"]
        if not tot:
            continue
        f["share"] = sorted(([e, round(v * 100 / tot)] for e, v in by.items()), key=lambda x: -x[1])
        rank = {"main": [], "shadow": []}
        for kind, sid, tag, name, res in cand:
            cut = sum(v / tot * min(res.get(e, 0), 100) for e, v in by.items())
            if cut > 0:
                rank[kind].append({"sid": sid, "tag": tag, "name": name, "cut": round(cut, 1),
                                   "res": {e: res[e] for e in by if res.get(e)}})
        f["hint"] = {k: sorted(v, key=lambda x: -x["cut"])[:3] for k, v in rank.items()}
        for g in f.get("gear") or []:
            g["label"] = _set_label(g["gear"])


VIEW_SETTINGS_FILE = os.path.join(DATA_HOME, "表示の設定.json")   # ローカル表示の設定(MDの分類・キャラの並び など)


def resource(name):
    """同梱ファイル。ソースから動かすときは スクリプトの隣 → 無ければ同梱。exe(公開版)は 同梱 → 無ければ exe の隣(古い写しを先に読まないため)。"""
    pk = getattr(sys, "_MEIPASS", None)
    # exe(公開版)は、同梱のものを先に使う。exe と同じフォルダに古い画面・データの写しが残っていても、それを読んで古い画面になったり新しい機能が出なくなったりしないように(11/25 アニバタブが出ない不具合)。ソースから動かすときは今までどおり隣のファイル
    for d in ((pk, HERE) if getattr(sys, "frozen", False) else (HERE, pk)):
        if d and os.path.exists(os.path.join(d, name)):
            return os.path.join(d, name)
    return None


def load_cdn_map():
    """ラトリオが外部(CDN)から読む部品の写し(ratorio_cdn/)。{元の URL: ファイル名}。無ければ空(= 今までどおり外部から読む)。"""
    try:
        with open(resource("ratorio_cdn/map.json"), "r", encoding="utf-8") as f:
            m = json.load(f)
        return {u: n for u, n in m.items() if resource("ratorio_cdn/" + os.path.basename(n))}
    except (OSError, ValueError, TypeError):
        return {}


CDN_MAP = load_cdn_map()
CDN_MIME = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".woff2": "font/woff2"}


def local_url():
    return "http://127.0.0.1:{}/".format(LIVE_PORT)
_SHEET_CACHE = {"t": 0, "url": "", "body": None}


def _sheet_csv(url):
    """耐性シート(CSV)を取ってくる。60秒はキャッシュ。"""
    c = _SHEET_CACHE
    if c["body"] is not None and c["url"] == url and time.time() - c["t"] < 60:
        return c["body"]
    req = urllib.request.Request(url, headers={"User-Agent": "Fox_MD_Tracker"})
    with urllib.request.urlopen(req, timeout=10, context=netutil.CTX) as r:
        body = r.read()
    if b"<html" in body[:500].lower():
        raise ValueError("シートが公開されていません")
    c.update(t=time.time(), url=url, body=body)
    return body


def start_live_server(core, lock, cfg):
    import http.server
    import socketserver

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype, cache="no-store"):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _file(self, name, ctype):
            path = resource(name)
            if not path:
                return self._send(404, name + " がありません", "text/plain; charset=utf-8")
            with open(path, "rb") as f:
                return self._send(200, f.read(), ctype)

        def _local_only(self):
            """ほかのサイトから勝手に書き換えられないように(この PC のページからだけ受け付ける)。
            Origin が "null"(中身の見えない枠・データ URL など、出どころを隠したページ)は通さない。
            このアプリの窓(127.0.0.1:8788)は同じ出どころなので、Origin は無いか http://127.0.0.1:8788 になる。"""
            if self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):     # ブラウザが「よそのサイトから」と教えてくれたとき
                return False
            o = self.headers.get("Origin")
            return o in (None, "") or o.rstrip("/") in ("http://127.0.0.1:%d" % LIVE_PORT, "http://localhost:%d" % LIVE_PORT)

        def _host_ok(self):
            """宛先の名前(Host)がこの PC の住所かどうか。
            悪いサイトが自分のドメインを 127.0.0.1 に向け直す手口(DNS リバインディング)だと Host がそのドメインになるので断る。"""
            h = (self.headers.get("Host") or "").strip().lower()
            return h in ("127.0.0.1:%d" % LIVE_PORT, "localhost:%d" % LIVE_PORT)

        def _bad_host(self):
            return self._send(403, "forbidden (host)", "text/plain")

        def _settings(self):
            return _view_read()      # 壊れていればバックアップから戻して読む(空を画面に渡して、画面が空で上書きしないように)

        def do_GET(self):
            if not self._host_ok():
                return self._bad_host()
            path = self.path.split("?")[0]
            if path in ("/", "/index.html", "/app.html"):
                return self._file("app.html", "text/html; charset=utf-8")
            m = re.fullmatch(r"/web/([A-Za-z0-9_]+\.js)", path)         # 画面の中身(機能ごとに分けた JavaScript)
            if m:
                return self._file("web/" + m.group(1), "text/javascript; charset=utf-8")
            if DEV and path in ("/live", "/live.html"):   # 耐性リアルタイムは開発版だけ
                return self._file("live.html", "text/html; charset=utf-8")
            if path == "/api/repair" and self._local_only():      # 「修復」の前の下見: まとめる予定と起動のしかた(何も書きかえない)
                with lock:
                    plan, skip = plan_plain_merge(core)
                    out = {"servers": len(SERVERS.known), "aliases": len(SERVERS.alias), "worlds": dict(SERVERS.names),
                           "merged": [[o, n] for o, n in plan], "skipped": [[p, w] for p, w in skip]}
                out["diag"] = startup_diag()
                try:      # 全機能の点検(何も書きかえない)
                    res = repair_all(core, lock, fix=False)
                    feats = split_features(out, preview=True) + res["features"]
                    out["features"], out["summary"] = feats, repair_core.tally(feats)
                except Exception as e:
                    print("[修復] 下見に失敗:", repr(e))
                    out["features_error"] = str(e)
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/links" and self._local_only():
                d = load_shared_links()
                return self._send(200, json.dumps({"v": d.get("v"), "links": d.get("links"), "t": d.get("t")}, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/death-probe" and self._local_only():      # 死んだあとに開くと、直前60秒の通信を 死亡調査.txt に書く(自動の合図が出なかったときの保険)
                with lock:
                    ok = bool(PROBE is not None and PROBE.dump_now("手動(/api/death-probe)"))
                return self._send(200, json.dumps({"ok": ok, "file": os.path.basename(DEATH_FILE)}, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/license" and self._local_only():
                return self._send(200, json.dumps(LIC.status() if LIC else {"state": "off"}, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/data":
                settings = self._settings()
                with lock:
                    data = build_payload(core, history=300)
                    if DMG is not None:
                        data["dmg_recent"] = DMG.recent[-200:]
                        data["dmg_deaths"] = DMG.deaths[-DEATHS_SHOW:]      # 死亡の記録(最後のHP・直前の被ダメ・原因)
                        data["dmg_places"] = DMG.place_labels()      # 場所の名前 -> 「日本語の名前（元のID）」(画面の見せ方だけ。記録のキーは変えない)
                        data["dmg_skills"] = DMG.seen_list()
                        data["dmg_kinds"] = DMG.kinds()
                        data["dmg_sets"] = DMG.sets
                        data["dmg_mobs"] = DMG.mob_view()   # 相手のモンスターの種族・サイズ・属性など(公式サイトの情報があればそれ)
                        data["mob_groups"] = DMG.unknown_groups()   # 名前の分からない相手(ID○○)を、使った技ごとにまとめたもの+候補
                        if OFFICIAL is not None:
                            data["official"] = OFFICIAL.status(OFFICIAL.pending(DMG.wanted()))
                            with OFFICIAL.lock:                 # 裏の作業が書き足している最中に読まない
                                data["official_names"] = sorted({r.get("jname") for r in OFFICIAL.mobs.values() if r.get("jname")})
                    data["servers"] = SERVERS.view()          # 見たことのあるサーバー(設定の「記録しない」用)
                    if CHARS is not None:
                        data["equip"] = CHARS.equip_view()
                        data["now_chars"] = [n for n in core.currents.values() if n]      # いまログインしているキャラ(つながっている通信ごと)
                        data["inv_t"] = max([c.get("items_t") or 0 for c in CHARS.chars.values()] + [s.get("t") or 0 for st in CHARS.stores.values() for s in st.values()] + [0])      # インベントリの更新時刻(画面が読み直す目印)
                        data["ledger_t"] = LEDGER.t if LEDGER is not None else 0      # 家計簿の更新時刻
                    data["calc"] = CALC_DATA                  # 属性の相性表など(計算機の被ダメの検証用)
                    if DMG is not None:
                        data["skill_names"] = {k: DMG.skill_name(int(k)) for ch in (CHARS.chars.values() if CHARS is not None else [])
                                               for k in (ch.get("skills") or {})}   # 覚えているスキルの名前
                    body = json.dumps({"data": data, "settings": settings}, ensure_ascii=False)      # 記録の辞書をそのまま持っているので、ロックの中で文字にする
                return self._send(200, body, "application/json; charset=utf-8")
            if path.startswith("/ratorio/"):          # 計算機(ROラトリオHub)のファイル
                rest, cache, pre = path[len("/ratorio/"):], "no-store", "/ratorio/"
                if rest.startswith("v-"):             # /ratorio/v-<取り込んだ版>/… は中身が変わらない → ブラウザに覚えさせる(計算係の起動が、2回目から速くなる)
                    tok, _, rest = rest.partition("/")
                    cache, pre = "public, max-age=31536000, immutable", "/ratorio/" + tok + "/"
                if rest.startswith("_cdn/"):          # 外部(CDN)の部品の写し(アプリに同梱)
                    name = os.path.basename(rest)
                    full = resource("ratorio_cdn/" + name)
                    if not full or not os.path.isfile(full):
                        return self._send(404, "not found", "text/plain")
                    with open(full, "rb") as f:
                        return self._send(200, f.read(), CDN_MIME.get(os.path.splitext(name)[1].lower(), "application/octet-stream"), cache)
                hit = RATORIO.resolve(rest)
                if not hit:
                    return self._send(404, "not found", "text/plain")
                with open(hit[0], "rb") as f:
                    body = f.read()
                # ラトリオは起動のたびに外部(CDN)から グラフ・画像化・アイコン の部品を読む。そこが遅い・つながらないと起動が止まるので、
                # 同梱した写しを読むように URL を読みかえる(写しが無い URL はそのまま)
                if CDN_MAP and b"https://cdn" in body and hit[1].startswith("text/"):
                    for u, n in CDN_MAP.items():
                        body = body.replace(u.encode("utf-8"), (pre + "_cdn/" + n).encode("utf-8"))
                return self._send(200, body, hit[1], cache)
            if path == "/api/itemnames" and self._local_only():      # アイテム番号 → 名前(計算機の装備を手で結びつけるときの候補)
                with lock:
                    names = dict(CHARS.id2name) if CHARS is not None else {}
                return self._send(200, json.dumps(names, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/loc" and self._local_only():          # 道のり記録(試験): 記録の数・いまの位置・いまのマップの被ダメ・画面の座標の読み取りの成績
                out = LOC.view(SCREEN.status() if SCREEN is not None else None) if LOC is not None else {"mode": "off", "today": {}, "live": [], "err": "使えません"}
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/ledger" and self._local_only():       # 家計簿。タブを開いたときだけ読む(days=何日分。無ければ全部)
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                try:
                    days = int((q.get("days") or ["0"])[0])
                except ValueError:
                    days = 0
                out = LEDGER.view(days or None) if LEDGER is not None else {"rows": [], "names": {}, "kinds": {}, "t": 0}
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/kairou" and self._local_only():       # 回廊タブの参加予定。fetch=1 なら古いとき(5分)だけ取りにいく(合言葉は返さない)
                if KAIROU is None:
                    return self._send(200, b'{"off": true}', "application/json; charset=utf-8")
                if "fetch=1" in self.path:
                    KAIROU.refresh()
                return self._send(200, json.dumps(KAIROU.view(), ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/coin" and self._local_only():         # 回廊タブの討伐報告・亡国の硬貨
                with lock:
                    out = json.dumps(COIN.view() if COIN is not None else {"off": True}, ensure_ascii=False)
                return self._send(200, out, "application/json; charset=utf-8")
            if path == "/api/inv" and self._local_only():          # インベントリ(持ち物と倉庫)。タブを開いたときだけ読む
                with lock:
                    out = CHARS.inv_view() if CHARS is not None else {"chars": {}, "stores": {}, "names": {}}
                    body = json.dumps(out, ensure_ascii=False)
                return self._send(200, body, "application/json; charset=utf-8")
            if path == "/api/wh-prices" and self._local_only():   # 倉庫整理: 30日の代表値(身内の共有相場と、自分で取った相場)と、少しずつ取りにいく状況。通信はしない
                out = {"shared": SHARED.s30() if SHARED is not None else {}, "own": MARKET.s30() if MARKET is not None else {},
                       "push": {"on": _view_flag("mkPush"), "n": SHARED.pushed if SHARED is not None else 0, "err": SHARED.push_err if SHARED is not None else "",
                                "key": bool(SHARED is not None and LIC is not None and LIC.data_key("zatta-write", fetch=False))},
                       "crawl": MARKET.crawl_state() if MARKET is not None else {"on": False, "left": 0}}
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/market" and self._local_only() and MARKET is not None:       # 相場。id=アイテム番号・refresh=1 で取り直し(裏で取る。画面は少し待ってまた読む)
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if q.get("brief"):                       # 一覧用: 覚えている相場の要約(通信はしない)。自分で取ったものが無い・古い品は共有相場で埋める
                    return self._send(200, json.dumps(market_brief(), ensure_ascii=False), "application/json; charset=utf-8")
                try:
                    iid = int((q.get("id") or ["0"])[0])
                except ValueError:
                    iid = 0
                if iid <= 0:
                    return self._send(400, b"{}", "application/json")
                if q.get("ask"):
                    MARKET.ask(iid, force=bool(q.get("refresh")))
                view = MARKET.view(iid)
                nm = ((view.get("rec") or {}).get("name") or "").strip()
                if nm and CHARS is not None:                # 公式の品名で、名前の表に無い番号の名前がわかる → この PC に覚える
                    with lock:
                        if str(iid) not in CHARS.id2name and CHARS.add_official_names({str(iid): nm}):
                            save_item_name(str(iid), nm)
                            view["learned"] = nm
                return self._send(200, json.dumps(view, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/itemlink" and self._local_only():      # ゲームのアイテム番号 → ラトリオの番号(同梱の item_link.json)
                try:
                    with open(resource("item_link.json") or "", "rb") as f:
                        return self._send(200, f.read(), "application/json; charset=utf-8", "max-age=3600")
                except OSError:
                    return self._send(200, b"{}", "application/json")
            if path == "/api/sktree" and self._local_only():       # 公式スキルツリー用の対応表(同梱の skill_tree.json。tools/make_skill_tree.py が公式から1回だけ作る)
                try:
                    with open(resource("skill_tree.json") or "", "rb") as f:
                        return self._send(200, f.read(), "application/json; charset=utf-8", "max-age=3600")
                except OSError:
                    return self._send(200, b"{}", "application/json")
            if path == "/api/lantern" and self._local_only():      # ランタンハント(ハロウィンのタブ)
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if q.get("fetch") and OFFICIAL is not None and not OFFICIAL.maplist:       # 公式のマップ一覧が無ければ、1回だけ取る(裏で。マップ ID を引くため)
                    threading.Thread(target=OFFICIAL.fetch_maplist, daemon=True).start()
                with lock:
                    out = lantern_payload()
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/sandbag":            # サンドバックマンの記録(この PC に保存)
                return self._send(200, json.dumps({"records": load_sandbag()}, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/simchars":           # 計算機のキャラ(この PC に保存)
                try:
                    d = load_sim_chars_strict()
                except (OSError, ValueError) as e:
                    return self._send(503, json.dumps({"error": str(e)}), "application/json; charset=utf-8")
                return self._send(200, json.dumps(d, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/ratorio":
                st = RATORIO.check() if "check=1" in self.path else RATORIO.status()
                return self._send(200, json.dumps(st, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/update":
                st = UPD.status() if UPD else {"current": VERSION, "state": "off", "can_install": False}
                return self._send(200, json.dumps(st, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/__show":
                (SHOW_HOOK or open_browser)()
                return self._send(200, "ok", "text/plain")
            if path.startswith("/mapimg/"):           # 公式のマップの画像(この PC に取り込んだもの)
                full = OFFICIAL.img_path(urllib.parse.unquote(path[len("/mapimg/"):])) if OFFICIAL is not None else ""
                if not full or not os.path.isfile(full):
                    return self._send(404, "not found", "text/plain")
                with open(full, "rb") as f:
                    return self._send(200, f.read(), "image/png" if full.endswith(".png") else "image/jpeg", "public, max-age=86400")
            if path == "/api/placeguide":          # 「この場所の対策」
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                with lock:
                    out = DMG.place_guide((q.get("where") or [""])[0]) if DMG is not None else {}
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/skillview":          # 「技から見る」: 技の定義・軽減する装備・敵ごとのダメージ
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                with lock:
                    out = DMG.skill_view((q.get("name") or [""])[0]) if DMG is not None else {}
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/mobplaces":          # 「モンスター情報」タブ: 場所ごとのモンスター
                with lock:
                    out = {"places": DMG.place_view() if DMG is not None else {}, "official": OFFICIAL.status() if OFFICIAL is not None else None}
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path in ("/api/map", "/api/maps", "/api/mapcur"):
                if OFFICIAL is None:
                    return self._send(200, json.dumps({"off": True}), "application/json")
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if path == "/api/maps":            # マップの一覧から探す
                    out = {"rows": OFFICIAL.map_search((q.get("q") or [""])[0]), "have": len(OFFICIAL.maplist)}
                    try:                            # 台帳併記(候補1): 台帳の名前も一緒に返す(公式の結果は変えない。台帳が壊れても従来どおり返す)
                        import map_ledger
                        led = {}
                        for r in out["rows"]:
                            if "@" in r[0]:
                                continue            # 接頭辞つき(1@ 入口・3@〜5@ など)は、同じ ID でも別のマップ(例: 1@lg100=試練の門)。2@ も lg/le 以外では台帳と名前が食い違う(例: 2@ct_00 = 地下祭壇)ので、接頭辞つきには台帳の名前を付けない
                            nm = map_ledger.name_of(r[0])
                            if nm and nm != r[1]:
                                led[r[0]] = nm
                        if led:
                            out["ledger"] = led
                        extra = map_ledger.md_search((q.get("q") or [""])[0])
                        if extra:                   # 公式の結果に出ているマップは、台帳側では出さない(同じマップが二重に見えないように)
                            have_ids = {str(r[0]).split("@")[-1] for r in out["rows"] if "@" not in r[0] or r[0].split("@", 1)[0] == "2"}      # 台帳の名前は本体(接頭辞なし・2@)の名前。1@ など別のマップが出ているだけでは、本体を省かない
                            extra = [e for e in extra if e[0] not in have_ids]
                        if extra:
                            out["ledger_rows"] = extra
                    except Exception:
                        pass
                elif path == "/api/mapcur":        # いまいるマップ(通信から分かったもの) → 公式のマップの候補
                    with lock:
                        w = core.where()
                        cur = [n for n in core.currents.values() if n]
                    cand = sorted(((v["t"], n, v) for n, v in w.items()), reverse=True)
                    cand = [c for c in cand if c[1] in cur] or cand
                    out = {"char": "", "map": "", "files": []}
                    if cand:
                        _, n, v = cand[0]
                        out = {"char": n, "map": v["map"], "md": v.get("md", ""), "live": n in cur, "files": OFFICIAL.map_files_by_suffix(v["map"])}
                        try:                        # 台帳併記(候補1): いまいるマップの台帳名(判定には使わない)
                            import map_ledger
                            nm = map_ledger.name_of(v["map"])
                            if nm:
                                out["ledger"] = nm
                        except Exception:
                            pass
                else:                              # 取り込んだマップの中身と、読み込みの様子
                    f = (q.get("file") or [""])[0]
                    out = {"map": OFFICIAL.map_view(f) if f else None, "job": dict(OFFICIAL.map_job), "status": OFFICIAL.status()}
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/mapgrid":             # 試験: マップの通れる所の図(この PC の .gat から。配らない)
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                return self._send(200, json.dumps(_gat_grid((q.get("map") or [""])[0]) or {}, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/mapdb":               # 試験: マップの DB(いまの部屋・階、MD ごとの表、階ごとの被ダメと装備の目安)
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if MAPDB is None:
                    return self._send(200, json.dumps({"off": 1}), "application/json; charset=utf-8")
                md = (q.get("md") or [""])[0]
                if (q.get("export") or [""])[0] and md:
                    body = json.dumps(MAPDB.export(md), ensure_ascii=False)
                    return self._send(200, body, "application/json; charset=utf-8")
                with lock:
                    now = MAPDB.now_view()
                if not md and now:
                    md = next((n["md"] for n in now if n.get("md")), "")
                out = {"now": now, "list": MAPDB.md_list(), "md": md}
                if md:
                    v = MAPDB.md_view(md)
                    with lock:
                        _gear_hint(v["rooms"])
                    out["view"] = v
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/api/pos":                 # 自分の位置(マップ名と座標)。古城・星座の塔・幻影・ファロスなどの細かいマップの「いま」表示と、座標キャプチャーの試験用
                with lock:
                    out = _pos_now(core)
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if path == "/now.json":
                with lock:
                    w = core.where()
                    cur = [n for n in core.currents.values() if n]
                return self._send(200, json.dumps({"now": int(time.time()), "where": w, "current": cur}, ensure_ascii=False),
                                  "application/json; charset=utf-8")
            if path == "/sheet.csv":
                url = resist_csv_url(cfg.get("耐性シートURL"))
                try:
                    return self._send(200, _sheet_csv(url), "text/csv; charset=utf-8")
                except Exception as e:
                    return self._send(502, "シートを読めませんでした: {}".format(e), "text/plain; charset=utf-8")
            return self._send(404, "not found", "text/plain")

        def do_POST(self):
            if not self._host_ok():
                return self._bad_host()
            if self.path.startswith("/api/update") and self._local_only():
                if UPD is None:
                    return self._send(400, "off", "text/plain")
                if "do=install" in self.path:
                    st = UPD.download_and_install(QUIT_HOOK or (lambda: os._exit(0)))
                else:
                    st = UPD.check()
                return self._send(200, json.dumps(st, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/kairou" and self._local_only():      # 回廊タブの参加予定: {do: "refresh"} で取り直し / {url, token, guild, clear} で設定(token が空なら前のまま)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 5000)).decode("utf-8"))
                    if KAIROU is None or not isinstance(b, dict):
                        raise ValueError("使えません")
                    if b.get("do") == "refresh":
                        KAIROU.refresh(force=True)
                    else:
                        KAIROU.configure(url=b.get("url"), token=b.get("token"), guild=b.get("guild"), clear_token=bool(b.get("clear")))
                        print("[回廊] 参加予定の連携を設定しました(合言葉は{})".format("入っています" if KAIROU.d["token"] else "空です"))
                    return self._send(200, json.dumps(KAIROU.view(), ensure_ascii=False), "application/json; charset=utf-8")
                except (ValueError, TypeError) as e:
                    return self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/logsend" and self._local_only():      # ログ送信: {do:"preview"} で送るものを作って返す / {do:"send", digest} で、見せたものをそのまま送る
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 2000)).decode("utf-8") or "{}") if n else {}
                    if LOGSEND is None or not isinstance(b, dict):
                        raise ValueError("使えません")
                    out = LOGSEND.send(b.get("digest")) if b.get("do") == "send" else LOGSEND.preview()
                    return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
                except (ValueError, TypeError) as e:
                    return self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/mapdb" and self._local_only():          # マップの DB: 1つの MD の表を消す(作り直したいとき)
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}
                except ValueError:
                    body = {}
                if MAPDB is not None and body.get("do") == "forget" and body.get("md"):
                    MAPDB.forget(str(body["md"]))
                    print("[マップDB] 「{}」の表を消しました".format(body["md"]))
                return self._send(200, json.dumps({"ok": MAPDB is not None}), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/loc-share" and self._local_only():      # 道のり記録 → キャラ名などを抜いた共有用の写し(元は書きかえない)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 10000)).decode("utf-8") or "{}") if n else {}
                    st = loc_share.make_share(LOC_DIR, os.path.join(DATA_HOME, "道のり記録_共有用"), images=bool(isinstance(b, dict) and b.get("images")))
                    print("[道のり記録] 共有用の写しを作りました: 行{} キャラ{}人を p1.. に・捨てた項目{}".format(st["rows"], st["chars"], st["dropped_fields"]))
                    return self._send(200, json.dumps(st, ensure_ascii=False), "application/json; charset=utf-8")
                except Exception as e:
                    return self._send(200, json.dumps({"err": str(e)}, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/muscle-test" and self._local_only():      # マッスルマーチ: 通知の試し打ち(Windows の通知が出るか確かめる)
                tray_ = globals().get("TRAY")
                ok = bool(tray_) and tray_.notify("通知のテストです。これが出ていれば、マッスルマーチの通知も出ます", "マッスルマーチ")
                err = "" if ok else (getattr(tray_, "last_error", "") if tray_ else "トレイが起動していません")
                print("[マッスルマーチ] 通知のテスト: {}{}".format("送りました(画面に出るかは Windows の設定しだい)" if ok else "送れませんでした 理由=", err))
                return self._send(200, json.dumps({"ok": ok, "err": err}, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/market-crawl" and self._local_only():   # 倉庫整理: 相場を少しずつ取りにいく {on, ids}(ids は取りにいく順。新しい記録がある品は飛ばす)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 200000)).decode("utf-8"))
                    if MARKET is None or not isinstance(b, dict):
                        raise ValueError
                    st = MARKET.crawl([int(x) for x in (b.get("ids") or [])[:2000] if str(x).isdigit()], on=bool(b.get("on")))
                    if b.get("on"):
                        print("[相場] 倉庫整理: 少しずつ取りにいきます 残り{}品(1品{}秒おき・今日{}/{}品)".format(st["left"], st["gap"], st["today"], st["day_max"]))
                    return self._send(200, json.dumps(st, ensure_ascii=False), "application/json; charset=utf-8")
                except (ValueError, TypeError):
                    return self._send(400, b"{}", "application/json")
            if self.path.split("?")[0] == "/api/equipset" and self._local_only():
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 200000)).decode("utf-8"))
                    if CHARS is None:
                        raise ValueError
                    out = {"ok": True}
                    with lock:
                        if isinstance(b.get("simlink"), dict):   # 計算機の名前をゲームのアイテム番号に結びつける: {simlink: {name, id}}(id: 番号 / 0 = 結びつけない / null = 消す)
                            v = b["simlink"].get("id")
                            CHARS.link_sim(str(b["simlink"].get("name") or ""), None if v is None else int(v))
                        elif isinstance(b.get("sim"), dict):      # 計算機の装備を登録: {sim: {shadow, items, data}, take: 上書きする相手の ID, links: {名前: 番号}}
                            sim = b["sim"]
                            for nm, iid in list((b.get("links") or {}).items())[:200]:
                                if str(nm) not in CHARS.sim_links and str(iid).isdigit():
                                    CHARS.sim_links[str(nm)[:80]] = int(iid)
                            out["sid"] = CHARS.put_sim_set(bool(sim.get("shadow")), sim.get("items") or [], sim.get("data") or {})
                            CHARS.register_set(out["sid"], str(b.get("take") or ""))
                            s_ = CHARS._table(out["sid"]).get(out["sid"]) or {}
                            out["unlinked"] = sum((it.get("itemId") is None) for it in s_.get("items") or [])
                        elif b.get("register"):                 # 履歴の1つを登録: {sid, register: 1, take}
                            CHARS.register_set(str(b["sid"]), str(b.get("take") or ""))
                        elif b.get("unregister"):
                            CHARS.unregister_set(str(b["sid"]))
                        elif b.get("delete"):
                            CHARS.delete_set(str(b.get("char") or ""), str(b["sid"]))
                        elif "tag" in b:
                            CHARS.set_tag(str(b["sid"]), str(b.get("tag") or ""))
                        elif "color" in b:
                            CHARS.set_color(str(b["sid"]), str(b.get("color") or ""))
                        else:
                            CHARS.rename_set(str(b.get("char") or ""), str(b["sid"]), str(b.get("name") or ""))
                        save_chars()
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, json.dumps(out), "application/json")
            if self.path.split("?")[0] == "/api/moblink" and self._local_only():
                # 名前の分からない相手をまとめて結びつける: {where, ids: ["ID123", …], name, remember: bool, skills: [...]}
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 20000)).decode("utf-8"))
                    if DMG is None:
                        raise ValueError
                    name = str(b.get("name") or "").strip()[:60]
                    if not name:
                        raise ValueError
                    with lock:
                        k = DMG.link_ids(str(b.get("where") or ""), [str(x) for x in (b.get("ids") or [])][:500], name,
                                         remember=bool(b.get("remember")), skills=[str(x) for x in (b.get("skills") or [])][:30])
                        DMG.changed = True
                        save_dmg()
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, json.dumps({"ok": True, "n": k}), "application/json")
            if self.path.split("?")[0] == "/api/records" and self._local_only():
                # 記録(キャラ・装備・MD)を預ける・取り込む窓口(手動): {op: "export"} / {op: "preview", remote} / {op: "apply", mode: "add"|"replace", remote}
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 6000000)).decode("utf-8"))
                    with lock:
                        op = b.get("op")
                        if op == "export":
                            out = {"ok": True, "records": records_export(core, bool(b.get("dmg")))}
                        elif op in ("preview", "apply"):
                            if not isinstance(b.get("remote"), dict):
                                raise ValueError("預けてある記録の形が違います")
                            if op == "preview":
                                out = dict(records_preview(core, b["remote"], bool(b.get("dmg"))), ok=True)
                            else:
                                out = dict(records_apply(core, b["remote"], "replace" if b.get("mode") == "replace" else "add", bool(b.get("dmg"))), ok=True)
                        else:
                            raise ValueError("op")
                except Exception as e:
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), "application/json; charset=utf-8")
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/sync" and self._local_only():
                # 2台の同期の窓口(暗号化は画面側): {op: "get", since} / {op: "put", base, data}
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 4000000)).decode("utf-8"))
                    if LIC is None:
                        raise RuntimeError("利用キーの機能が使えません")
                    slot = "rec" if b.get("slot") == "rec" else ""
                    out = LIC.sync_get(b.get("since"), slot) if b.get("op") == "get" else LIC.sync_put(b.get("base"), str(b.get("data") or ""), slot)
                except Exception as e:
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), "application/json; charset=utf-8")
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/links" and self._local_only():
                # 共有の結びつけ: {propose: {番号: 名前}} で提案 / {refresh: 1} で今すぐ取り直す
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 200000)).decode("utf-8"))
                    out = {"ok": True}
                    if LIC is None:
                        raise RuntimeError("利用キーの機能が使えません")
                    if isinstance(b.get("propose"), dict):
                        out["added"] = LIC.links_propose(b["propose"])
                    if b.get("refresh"):
                        out["msg"] = refresh_shared_links(True, lock)
                except Exception as e:
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), "application/json; charset=utf-8")
                d = load_shared_links()
                out.update({"v": d.get("v"), "n": len(d.get("links") or {}), "t": d.get("t")})
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/license" and self._local_only():
                # 利用キー: {key} で登録 / {release: 1} でこの PC をはずす / {check: 1} で今すぐ確認
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 2000)).decode("utf-8"))
                    if LIC is None:
                        raise ValueError
                    st = LIC.release() if b.get("release") else LIC.check() if b.get("check") else LIC.activate(b.get("key"))
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, json.dumps(st, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/repair" and self._local_only():
                # 歯車の「修復」: 分かれたサーバー・キャラ・記録を1つにまとめ直す・自動起動の行き先を直す
                try:
                    res = repair_all(core, lock, fix=True)      # ① 全機能のファイルを点検・修復(壊れたものは先によける。そのあと保存で上書きしない)
                    with lock:
                        out = repair_split(core)             # ② 分裂のまとめ・衝突コピー・自動起動
                        save_after_repair(core)
                    feats = split_features(out) + res["features"]
                    out["features"], out["summary"] = feats, repair_core.tally(feats)
                    print("[修復] 全機能の点検: 問題なし {ok}・直した {fixed}・直せない {failed}".format(**out["summary"]))
                    for f in feats:
                        for it in f["items"]:
                            if it["status"] in ("fixed", "failed"):
                                print("[修復]   {} / {}: {} {}".format(f["label"], it["name"], "直した" if it["status"] == "fixed" else "直せない", it["text"]))
                except Exception as e:
                    print("[修復] 失敗:", repr(e))
                    out = {"ok": False, "error": str(e)}
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/quit" and self._local_only():
                # 画面の「アプリを終了」(トレイの「終了」と同じ)
                def _bye():
                    time.sleep(0.4)
                    try:
                        (QUIT_ALL or (lambda: os._exit(0)))()
                    except Exception:
                        os._exit(0)
                threading.Thread(target=_bye, daemon=True).start()
                return self._send(200, json.dumps({"ok": True}), "application/json")
            if self.path.split("?")[0] == "/api/map" and self._local_only():
                # 公式サイトからマップを1つ読み込む: {file: "1@23inf"}。裏で動かす(進み具合は GET /api/map?file=…)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 2000)).decode("utf-8"))
                    if OFFICIAL is None:
                        raise ValueError
                    started = OFFICIAL.start_map(str(b.get("file") or ""))
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, json.dumps({"ok": True, "started": started}), "application/json")
            if self.path.split("?")[0] == "/api/official" and self._local_only():
                # 公式サイトからの収集: {enabled: bool} で入り切り、{run: 1} で「今すぐ調べる」(休み中でなければ)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 2000)).decode("utf-8"))
                    if OFFICIAL is None or DMG is None:
                        raise ValueError
                    started = False
                    if "enabled" in b:
                        OFFICIAL.enabled = bool(b["enabled"])
                        OFFICIAL.save()
                    if b.get("run"):
                        with lock:
                            w = DMG.wanted()
                            if CHARS is not None:
                                w["items"] = [u["id"] for u in CHARS.unknown_items(wide=True)]
                        started = OFFICIAL.kick(w)
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, json.dumps({"ok": True, "started": started}), "application/json")
            if self.path.split("?")[0] == "/api/log" and self._local_only():
                # 画面側の状況を動作ログに残す(計算係の起動にかかった時間・失敗したときの様子など)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 4000)).decode("utf-8"))
                    print("[画面] " + str(b.get("msg") or "")[:600].replace("\n", " "))
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, '{"ok":true}', "application/json")
            if self.path.split("?")[0] == "/api/lantern" and self._local_only():
                # ランタンの一覧: {action: "text", set, text} 貼り付け / {action: "sheet", set, url} スプレッドシートから / {action: "clear", set} / {action: "mapid", name, id} 手で決めたマップ ID
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 1000000)).decode("utf-8"))
                    act, sk = str(b.get("action") or ""), str(b.get("set") or "lantern")
                    if sk not in ("lantern", "more"):
                        raise ValueError
                    try:
                        items, msg = lantern_core.read_import(act, sk, b, _lantern_fetch_text, log=print)
                    except lantern_core.Msg as m:
                        return self._send(200, json.dumps({"ok": False, "msg": str(m)}, ensure_ascii=False), "application/json; charset=utf-8")
                    with lock:
                        d = load_lantern()
                        msg = lantern_core.apply_action(d, act, sk, b, items, msg)
                        _write_json(LANTERN_FILE, d)
                        out = dict(lantern_payload(load_lantern()), ok=True, msg=msg)       # 保存したものを読み直して返す(同梱の初期値・「消した」の扱いも、読み込みと同じ)
                except Exception as e:
                    print("[ランタン] 取り込みに失敗:", e)
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/sandbag" and self._local_only():
                # サンドバックマンの記録: {add: 記録} / {delete: ID} / {note: [ID, 文]}。同じ中身(key)の記録は1つにまとめる。最大 SANDBAG_MAX 件(古いものから消える)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 400000)).decode("utf-8"))
                    with lock:
                        recs = load_sandbag()
                        out = {"ok": True}
                        if isinstance(b.get("add"), dict):
                            r = b["add"]
                            if not isinstance(r.get("model"), dict) or not r.get("key"):
                                raise ValueError
                            r["id"] = "r" + format(int(time.time() * 1000), "x")
                            r["t"] = int(time.time())
                            r.setdefault("note", "")
                            old = next((x for x in recs if x.get("key") == r["key"]), None)
                            if old is not None:
                                old["t"] = r["t"]                 # 同じ中身は新しく作らず、日時だけ更新して先頭へ
                                recs.remove(old)
                                recs.insert(0, old)
                                out["id"] = old["id"]
                            else:
                                recs.insert(0, r)
                                out["id"] = r["id"]
                            del recs[SANDBAG_MAX:]
                        elif b.get("delete"):
                            recs = [x for x in recs if x.get("id") != str(b["delete"])]
                        elif isinstance(b.get("note"), list) and len(b["note"]) == 2:
                            for x in recs:
                                if x.get("id") == str(b["note"][0]):
                                    x["note"] = str(b["note"][1])[:200]
                        else:
                            raise ValueError
                        _write_json(SANDBAG_FILE, {"records": recs})
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, json.dumps(out), "application/json")
            if self.path.split("?")[0] == "/api/simchars" and self._local_only():
                # 計算機のキャラを保存・削除: {id, name, model} / {id, delete: 1}
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 800000)).decode("utf-8"))
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                if b.get("quarantine"):          # 壊れたファイルを別名にして、作り直せるようにする(画面の「作り直す」ボタン)
                    try:
                        with lock:
                            name = quarantine_sim_chars()
                        print("[計算機] 壊れたスロットのファイルを別名にしました:", name)
                        return self._send(200, json.dumps({"ok": True, "name": name}, ensure_ascii=False), "application/json; charset=utf-8")
                    except OSError as e:
                        return self._send(503, json.dumps({"error": str(e)}), "application/json; charset=utf-8")
                try:
                    cid = str(b["id"])[:40]
                    with lock:
                        chars = load_sim_chars_strict()          # 読めないときは書かない(1スロットだけ書いて、ほかを消さないように)
                        if b.get("delete"):
                            chars.pop(cid, None)
                        else:
                            if not isinstance(b.get("model"), dict):
                                raise ValueError
                            chars[cid] = {"name": str(b.get("name") or "")[:40], "model": b["model"], "updated": int(time.time())}
                            if isinstance(b.get("saved"), dict):      # スロットに「保存」したときの中身(model は作業中の中身)
                                chars[cid]["saved"] = b["saved"]
                        _write_json(SIM_CHARS_FILE, chars)
                except (OSError, ValueError) as e:
                    if isinstance(e, (json.JSONDecodeError, OSError)) or str(e).startswith("計算機"):      # 読めない(ファイル側の問題)は 503・送られた中身の問題は 400
                        return self._send(503, json.dumps({"error": str(e)}), "application/json; charset=utf-8")
                    return self._send(400, "bad data", "text/plain")
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, '{"ok":true}', "application/json")
            if self.path.split("?")[0] == "/api/ratorio" and self._local_only():
                # 計算機(ROラトリオHub)をフォークから取り込む・更新する
                return self._send(200, json.dumps(RATORIO.update(), ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/jslog" and self._local_only():
                # 画面(JavaScript)のエラーを エラーログ.txt に残す(原因を調べる用): {m: メッセージ, s: スタック, tab, simv}
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 6000)).decode("utf-8"))
                    print("[画面のエラー] {} タブ={} {} | {}".format(time.strftime("%m/%d %H:%M:%S"), b.get("tab"), b.get("simv"), str(b.get("m"))[:300]), flush=True)
                    print("    " + str(b.get("s") or "").replace("\n", "\n    ")[:1800], flush=True)
                except Exception:
                    pass
                return self._send(200, "{}", "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/ocr" and self._local_only():
                # スクリーンショット(画像そのもの)から文字を読む → {"name": 1行目から出した名前, "lines": 読めた行}
                try:
                    import ocr_core
                    n = int(self.headers.get("Content-Length") or 0)
                    if not 0 < n <= ocr_core.MAX_IMAGE:
                        raise RuntimeError("画像が大きすぎるか、空です")
                    lines = ocr_core.read_lines(self.rfile.read(n))
                    out = {"ok": True, "name": ocr_core.guess_name(lines), "lines": [ocr_core.tidy(x) for x in lines]}
                except Exception as e:
                    out = {"ok": False, "error": str(e)}
                return self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            if self.path.split("?")[0] == "/api/ledger" and self._local_only():      # 家計簿の品を手で決める: {t, c, i, name}(名前か番号。空 = 品不明に戻す)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 10000)).decode("utf-8"))
                    if LEDGER is None:
                        raise ValueError
                    nm = str(b.get("name") or "").strip()
                    if nm[:2] == "ID" and nm[2:].isdigit():      # 名前の分からない品は「ID番号」と出しているので、そのまま入れても通す
                        nm = nm[2:]
                    if not nm:
                        iid = 0
                    elif nm.isdigit():
                        iid = int(nm)
                    else:
                        tbl = (CHARS.id2name if CHARS is not None else None) or LEDGER.id2name or {}
                        hit = sorted({int(k) for k, v in list(tbl.items()) if v == nm and str(k).isdigit()})
                        if len(hit) != 1:
                            near = sorted({v for v in list(tbl.values()) if nm in str(v)}, key=len)[:12] if not hit else []
                            return self._send(200, json.dumps({"ok": False, "many": hit[:12], "near": near}, ensure_ascii=False), "application/json; charset=utf-8")
                        iid = hit[0]
                    if not LEDGER.set_item(int(b["t"]), str(b["c"]), int(b.get("i") or 0), iid, b.get("d")):
                        raise ValueError
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, '{"ok":true}', "application/json")
            if self.path.split("?")[0] == "/api/itemname" and self._local_only():
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 10000)).decode("utf-8"))
                    if CHARS is None:
                        raise ValueError
                    with lock:
                        if not CHARS.set_item_name(b["id"], str(b.get("name") or "")):
                            raise ValueError
                        save_item_name(str(b["id"]), CHARS.id2name[str(b["id"])])
                        save_chars()
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, '{"ok":true}', "application/json")
            if self.path.split("?")[0] == "/api/skillname" and self._local_only():
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    b = json.loads(self.rfile.read(min(n, 10000)).decode("utf-8"))
                    sk = int(b["id"])
                    if DMG is None or sk <= 0:
                        raise ValueError
                    with lock:
                        if "name" in b:
                            DMG.rename(sk, str(b.get("name") or ""))
                        if "ele" in b or "kind" in b:
                            fx = DMG.efix.get(sk) or {}
                            DMG.set_attr(sk, str(b.get("ele", fx.get("ele")) or ""), str(b.get("kind", fx.get("kind")) or ""))
                        save_skill_fix()
                        save_dmg()
                except Exception:
                    return self._send(400, "bad data", "text/plain")
                return self._send(200, '{"ok":true}', "application/json")
            if self.path.split("?")[0] != "/api/data" or not self._local_only():
                return self._send(403, "forbidden", "text/plain")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                s = json.loads(self.rfile.read(min(n, 300000)).decode("utf-8"))
                if not isinstance(s, dict):
                    raise ValueError
                _write_json(VIEW_SETTINGS_FILE, s, indent=1)      # 起動で読めなかったときは書かない(_replace)
                with lock:
                    SERVERS.set_ignore(s.get("ignoreServers"))
            except Exception:
                return self._send(400, "bad data", "text/plain")
            return self._send(200, '{"ok":true}', "application/json")

        def do_DELETE(self):
            if not self._host_ok():
                return self._bad_host()
            if self.path.startswith("/api/dmg") and self._local_only():
                from urllib.parse import urlparse, parse_qs
                who = (parse_qs(urlparse(self.path).query).get("char") or [""])[0]
                with lock:
                    if DMG is not None:
                        DMG.clear(who or None)
                        save_dmg()
                return self._send(200, '{"ok":true}', "application/json")
            if not self.path.startswith("/api/data") or not self._local_only():
                return self._send(403, "forbidden", "text/plain")
            from urllib.parse import urlparse, parse_qs
            name = (parse_qs(urlparse(self.path).query).get("char") or [""])[0]
            with lock:
                if core.chars.pop(name, None) is not None:
                    core.changed = True
            return self._send(200, '{"ok":true}', "application/json")

    class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        request_queue_size = 256      # 同時に待てる接続の数。既定の 5 だと、計算係(ラトリオ)が約250ファイルを一気に取りに来たときに一部が断られて、起動に失敗する
        allow_reuse_address = True

        def handle_error(self, request, client_address):
            # 画面を閉じた・更新した直後に、相手が先に切るのはふつう(エラーログを汚すだけ)。それ以外のエラーだけ残す
            if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
                return
            super().handle_error(request, client_address)

    try:
        srv = S(("127.0.0.1", LIVE_PORT), H)
    except OSError as e:
        print("リアルタイム画面を開けませんでした(ポート{}が使用中?): {}".format(LIVE_PORT, e))
        return None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if DEV:
        print("この PC で見るページ: {}  (リアルタイム耐性は {}live)".format(local_url(), local_url()))
    else:
        print("この PC で見るページ: {}".format(local_url()))
    return srv


RESIST_SHEET_ID = "1AFcb8-JhY5tklH2j-NntGX6ZvSmzix3GYTC6UaVVseA"


def resist_csv_url(s):
    """シートのURL/ID → CSVのURL(ウェブ版と同じルール)"""
    import re
    s = (s or "").strip() or RESIST_SHEET_ID
    if "output=csv" in s or "tqx=out:csv" in s:
        return s
    m = re.search(r"/d/(e/)?([\w-]{20,})", s) or re.match(r"^()([\w-]{20,})$", s)
    if not m:
        return ""
    if m.group(1):
        return "https://docs.google.com/spreadsheets/d/e/{}/pub?output=csv".format(m.group(2))
    return "https://docs.google.com/spreadsheets/d/{}/gviz/tq?tqx=out:csv&headers=1&sheet=MD%E8%80%90%E6%80%A7".format(m.group(2))


def web_on(cfg):
    """ウェブ(Netlify)に送るか。「ウェブに送る」が false なら送らない(URLは残したまま止められる)。"""
    return cfg.get("ウェブに送る", True) is not False and bool((cfg.get("ウェブのURL") or "").strip())


def upload(cfg, payload):
    if not web_on(cfg):
        return None
    url = (cfg.get("ウェブのURL") or "").strip().rstrip("/")
    key = (cfg.get("ウェブの送信キー") or "").strip()
    if not url or not key:
        return None
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url + "/api/upload", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "x-upload-token": key})
    try:
        with urllib.request.urlopen(req, timeout=20, context=netutil.CTX) as r:
            return r.status == 200
    except Exception as e:
        print("[ウェブ] 送信に失敗:", e)
        return False


# ---------------------------------------------------------------
#  通信を読む
# ---------------------------------------------------------------
OP_0B39 = bytes((0x39, 0x0B))      # 0B39(装備の一覧)の先頭2バイト
OP_07FA = bytes((0xFA, 0x07))      # 07FA(持ち物から消えた)の先頭2バイト
OP_0B09 = bytes((0x09, 0x0B))      # 0B09(装備でない品の一覧)の先頭2バイト


class _Scanner(gp.StreamScanner):
    def __init__(self, core, key, lock):
        gp.StreamScanner.__init__(self, lambda e: None)
        self.core, self.key, self.lock = core, key, lock
        # 確認用(ログイン時に装備の一覧を取りこぼす原因調べ): この接続の最初の20秒に何が起きたか
        self.dg = {"t": time.time(), "bytes": 0, "pk": 0, "head": "", "lose": [], "gap": 0, "lost_len": [], "list": [], "prev": [], "at": ""}

    def _dg_on(self):
        return time.time() - self.dg["t"] < 20

    def feed(self, data):
        d = self.dg
        if self._dg_on():
            if not d["head"]:
                d["head"] = bytes(data[:16]).hex()
            d["bytes"] += len(data)
        gp.StreamScanner.feed(self, data)

    def _gap(self):
        if self._dg_on():
            self.dg["gap"] += 1
        gp.StreamScanner._gap(self)

    def _lose(self, op):
        d = self.dg
        if self._dg_on() and self.synced and d["prev"] and d["at"].count("直前") < 2:
            # 正しく切り分けていた途中で見失ったとき(2回まで): 直前に切り分けた通信と、その後ろの生のバイト(どの通信の長さがずれたのかを見るため)。
            # まだ切り分けを始めていないもの(synced でない)は数えない
            last = d["prev"][-1][2]
            i = self.buf.rfind(last)
            d["at"] += (" || " if d["at"] else "") + "直前 {} / 後ろ {}".format(" ".join("{:04X}({}バイト):{}".format(o, n, b[:96].hex()) for (o, n, b) in d["prev"][-3:]),
                                               (self.buf[i + len(last):i + len(last) + 64] if i >= 0 else self.buf[:64]).hex())      # 見つからない = 前の受け取りの最後で切れた → いまの先頭が続き
        d["prev"] = []
        if self._dg_on() and len(self.dg["lose"]) < 8:
            self.dg["lose"].append(("{:04X}".format(op) if op is not None else "抜け", round(time.time() - self.dg["t"], 1), self.dg["bytes"]))
        gp.StreamScanner._lose(self, op)

    def _learn(self, distance):
        if self._dg_on() and len(self.dg["lost_len"]) < 8:
            self.dg["lost_len"].append(distance)
        return gp.StreamScanner._learn(self, distance)

    def dg_text(self):
        """12秒たっても装備の一覧が届かなかったときに動作ログへ出す、この接続の様子。"""
        d = self.dg
        return "受け取った {}バイト・切り分けた {}個・見失い {}(原因の通信・秒・それまでのバイト) 見失った長さ {}・つなぎ目の抜け {}回・一覧の通信 {}・最初の16バイト {}{}".format(
            d["bytes"], d["pk"], d["lose"] or "なし", d["lost_len"] or "なし", d["gap"], " ".join(d["list"]) or "なし", d["head"] or "なし",
            " / 見失った場所: " + d["at"] if d["at"] else "")

    def _scan_lost(self, region):
        """見失った区間から、倉庫に入れた通信(07FA 理由4・1個)だけは形を確かめて拾う(RO Storage Manager と同じ考え方。通信のつなぎ目の途中に埋もれていることがある)。"""
        gp.StreamScanner._scan_lost(self, region)
        if CHARS is None:
            return
        self._scan_equip_list(region)
        self._scan_item_list(region)
        i = region.find(OP_07FA)
        while i != -1:
            if i + 8 <= len(region):
                reason, idx, amt = struct.unpack_from("<HHH", region, i + 2)
                if reason == 4 and amt == 1 and 2 <= idx <= 4000:
                    with self.lock:
                        try:
                            CHARS.feed(self.key, bytes(region[i:i + 8]))
                        except Exception:
                            pass
            i = region.find(OP_07FA, i + 1)

    def _scan_item_list(self, region):
        """見失った区間に埋もれた品の一覧(0B09: 種類 + 34バイト×N)を、長さと中身の形を確かめて拾う(倉庫の一覧の取りこぼし対策)。"""
        i = region.find(OP_0B09)
        while i != -1:
            ok, ln = False, 0
            if i + 5 <= len(region):
                ln, kind = struct.unpack_from("<HB", region, i + 2)
                body = ln - 5
                size = next((z for z in char_core.ITEM_SIZES if body > 0 and body % z == 0), 0)
                n = body // size if size else 0
                if kind <= 4 and size and 0 < n <= 100 and i + ln <= len(region):
                    ok = all(0 <= struct.unpack_from("<H", region, i + 5 + size * k)[0] < 4000 and struct.unpack_from("<I", region, i + 7 + size * k)[0] > 0
                             and struct.unpack_from("<H", region, i + 12 + size * k)[0] > 0 for k in range(n))
                    if ok:
                        print("[倉庫] 見失った区間から、品の一覧(0B09 種類={}・{}件)を拾いました(見失った元の通信 {})".format(
                            kind, n, "{:04X}".format(self.lost_op) if self.lost_op is not None else "つなぎ目の抜け"))
                        with self.lock:
                            try:
                                CHARS.feed(self.key, bytes(region[i:i + ln]))
                            except Exception:
                                pass
            i = region.find(OP_0B09, i + (ln if ok else 1))

    def _scan_equip_list(self, region):
        """見失った区間に埋もれた装備の一覧(0B39: 種類 + 68バイト×N)を、長さと中身の形を確かめて拾う(ログイン時の一覧を取りこぼす対策)。"""
        i = region.find(OP_0B39)
        while i != -1:
            ok = False
            if i + 5 <= len(region):
                ln, kind = struct.unpack_from("<HB", region, i + 2)
                n = (ln - 5) // 68
                if kind <= 4 and ln == 5 + 68 * n and 0 <= n <= 100 and i + ln <= len(region):
                    ok = all(0 < struct.unpack_from("<H", region, i + 5 + 68 * k)[0] < 4000 and struct.unpack_from("<I", region, i + 7 + 68 * k)[0] > 0 for k in range(n))
                    if ok:
                        print("[装備] 見失った区間から、装備の一覧(0B39 種類={}・{}件)を拾いました(見失った元の通信 {}・この接続の見失い {})".format(
                            kind, n, "{:04X}".format(self.lost_op) if self.lost_op is not None else "つなぎ目の抜け", self.dg["lose"] or "なし"))
                        with self.lock:
                            try:
                                CHARS.feed(self.key, bytes(region[i:i + ln]))
                            except Exception:
                                pass
            i = region.find(OP_0B39, i + (ln if ok else 1))

    def _handle(self, pkt):
        if self._dg_on() and len(pkt) >= 2:
            self.dg["prev"] = (self.dg["prev"] + [(pkt[0] | (pkt[1] << 8), len(pkt), bytes(pkt))])[-3:]
        if self._dg_on() and len(pkt) >= 4:
            self.dg["pk"] += 1
            op0 = pkt[0] | (pkt[1] << 8)
            if op0 in (0x0B08, 0x0B09, 0x0B39, 0x0B0B) and len(self.dg["list"]) < 12:
                self.dg["list"].append("{:04X}{}".format(op0, "/{}".format(pkt[4]) if op0 != 0x0B0B and len(pkt) > 4 else ""))
        with self.lock:
            SERVERS.packet(self.key, pkt)            # マップへの行き先(どのサーバーか引き継ぐ用)は必ず読む
            if SERVERS.ignored(self.key):
                return                               # 記録しないサーバー(露店用など)
        if len(pkt) >= 2:
            op = pkt[0] | (pkt[1] << 8)
            if op in md_core.WANT_OPS or op in (0x08C8, 0x01DE, 0x09FD, 0x09FE, 0x09FF, 0x0095, 0x0A30, 0x0ADF, 0x0983, 0x0229, 0x09CB, 0x0B39, 0x0999, 0x099A, 0x07FA, 0x00F4, 0x01C4, 0x0A0A, 0x0B41, 0x00F6, 0x00F2):   # 被ダメ・装備・倉庫関係も数える
                STATS["ops"][op] = STATS["ops"].get(op, 0) + 1
            _OP_TOTAL[op] = _OP_TOTAL.get(op, 0) + 1
            if op in (0x00F6, 0x099A):                       # 倉庫から取り出した・装備を外した: 直後 2.5 秒は、ふだん見ない通信を記録する(確認用。取り出した装備の通信が、0B41 以外で届いていないかを調べる)
                _TAKE_WIN[0] = time.time() + 2.5
            elif time.time() < _TAKE_WIN[0] and _OP_TOTAL[op] < 40 and (op, len(pkt)) not in _TAKE_SEEN and _TAKE_LOGS[0] < 80:
                _TAKE_SEEN.add((op, len(pkt)))
                _TAKE_LOGS[0] += 1
                print("[倉庫] 取り出しの前後の、ふだん見ない通信 {:04X} {}バイト: {}".format(op, len(pkt), pkt[:48].hex()))
        if len(pkt) >= 2 and time.time() < getattr(self.core, "muscle_diag_until", 0):      # マッスルマーチの報酬の前後(チェックポイントが消えてから30秒): 持ち物に入った品と、ふだん見ない通信を動作ログに残す(コインがどの通信で届くか調べる確認用)
            try:
                op3 = pkt[0] | (pkt[1] << 8)
                if _MM_DIAG["until"] != self.core.muscle_diag_until:
                    _MM_DIAG.update(until=self.core.muscle_diag_until, seen=set(), n=0)
                if op3 == 0x0B41 and len(pkt) >= 10 and _MM_DIAG["n"] < 60:
                    _MM_DIAG["n"] += 1
                    print("[マッスルマーチ] 報酬の前後: 持ち物に品が入った(0B41) アイテム{} ×{} 番号{} 先頭: {}".format(struct.unpack_from("<I", pkt, 6)[0], struct.unpack_from("<H", pkt, 4)[0], struct.unpack_from("<H", pkt, 2)[0], pkt[:40].hex()))
            except Exception:
                pass
        if CHARS is not None and _ZENY_LOGS[0] < 30 and len(pkt) >= 6:      # 確認用: 覚えているゼニーの値が、ログイン時にどの通信で届くか探す(すべての通信を見る)
            try:
                for nm, v in CHARS.known_zeny():
                    j = pkt.find(struct.pack("<I", v))
                    if j >= 0:
                        _ZENY_LOGS[0] += 1
                        print("[キャラ] ゼニー {} を含む通信 {:04X} {}バイト 位置{}: {}".format(v, pkt[0] | (pkt[1] << 8), len(pkt), j, pkt[:40].hex()))
                        break
            except Exception:
                pass
        if len(pkt) >= 5 and CHARS is not None:
            try:
                op2 = pkt[0] | (pkt[1] << 8)
                if op2 == 0x0B09 and pkt[4] >= 2:           # 倉庫の一覧: 始まり(0B08)を見ていない一覧なら、直前の通信を残す(倉庫の見分け方を調べる確認用)
                    ls = CHARS._lst.get(self.key)
                    if (ls is None or time.time() - ls["t"] > 5.0) and _RING_LOGS[0] < 10:
                        _RING_LOGS[0] += 1
                        print("[倉庫] 診断 始まり(0B08)なしの一覧。直前の通信: " + " | ".join("{:04X}/{}B/{:.1f}s前:{}".format(o, n, time.time() - t, h) for t, o, n, h in list(_RING)[-14:]))
                elif _OP_TOTAL.get(op2, 0) < 40 or op2 in (0x0B08, 0x0B0B):
                    _RING.append((time.time(), op2, len(pkt), pkt[:10].hex()))
            except Exception:
                pass
        with self.lock:
            try:
                self.core.feed(self.key, pkt)
            except Exception as e:
                STATS["errors"] += 1
                if STATS["errors"] <= 5:
                    import traceback
                    print("[解析エラー]", repr(e), traceback.format_exc().splitlines()[-2:])
            if DMG is not None:
                try:
                    DMG.feed(self.key, pkt)
                except Exception:
                    pass
            if LOC is not None:                       # 道のり記録(MDCore と被ダメのあと: マップ名は MDCore が読んだものを使う)
                try:
                    LOC.feed(self.key, pkt)
                except Exception:
                    pass
            if LEDGER is not None:                    # 家計簿は char_core より先に(消えた品の番号を、消える前の持ち物から引く)
                try:
                    LEDGER.feed(self.key, pkt)
                except Exception as e:
                    STATS["errors"] += 1
                    if STATS["errors"] <= 5:
                        print("[家計簿] 解析エラー", repr(e))
            if COIN is not None:                      # 回廊の硬貨は char_core より先に(消えた品の番号を、消える前の持ち物から引く)
                try:
                    COIN.feed(self.key, pkt)
                except Exception as e:
                    STATS["errors"] += 1
                    if STATS["errors"] <= 5:
                        print("[回廊] 硬貨の解析エラー", repr(e))
            if CHARS is not None:
                try:
                    CHARS.feed(self.key, pkt)
                except Exception:
                    pass
            c = self.core.conn.get(self.key)
            if PROBE is not None:
                try:
                    PROBE.feed(self.key, pkt, c.get("name") if c else None, c.get("aid") if c else None)
                except Exception:
                    pass
            if c and c.get("name"):
                SERVERS.note_char(self.key, c["name"])   # このサーバーで遊んだキャラ(設定で見分ける用)


SNIFFER = None      # 通信を聞いているもの(run_loop が、通信が来ないとき聞く回線を広げるのに使う)
STATS = {"segments": 0, "ops": {}, "errors": 0, "conns": set()}
_ZENY_LOGS = [0]
_RING, _RING_LOGS = collections.deque(maxlen=40), [0]      # 直前の通信(めったに来ない種類だけ)・記録の回数(倉庫の見分け方の確認用)
_OP_HOUR, _OP_PREV = [time.time()], {}      # 通信の種類の記録(1時間ごと): 前に書いた時刻・そのときの回数


def used_ops():
    """アプリが中身を読んでいる通信の種類(記録の「使っている/使っていない」の見分け用)。"""
    u = set(md_core.WANT_OPS)
    try:
        import dmg_core
    except Exception:
        dmg_core = None
    for m, attr in ((char_core, "WANT_OPS"), (dmg_core, "OPS"), (server_core, "OP_TO_MAP"), (ledger_core, "OPS")):
        try:
            u |= set(getattr(m, attr))
        except Exception:
            pass
    return u


def log_op_census():
    """この1時間に届いた通信の種類と回数を、すべて動作ログに書く(使っているもの・使っていないものに分けて、多い順)。"""
    cur = dict(_OP_TOTAL)
    d = {k: v - _OP_PREV.get(k, 0) for k, v in cur.items() if v - _OP_PREV.get(k, 0) > 0}
    _OP_PREV.clear()
    _OP_PREV.update(cur)
    if not d:
        return
    u = used_ops()
    fmt = lambda xs: ", ".join("{:04X}×{}".format(k, v) for k, v in sorted(xs, key=lambda x: (-x[1], x[0])))
    a, b = [x for x in d.items() if x[0] in u], [x for x in d.items() if x[0] not in u]
    print("[通信の種類] この1時間: {}種類・{}回(使っている {}種類・{}回 / 使っていない {}種類・{}回)".format(
        len(d), sum(d.values()), len(a), sum(v for _, v in a), len(b), sum(v for _, v in b)))
    print("[通信の種類] 使っている: " + (fmt(a) or "なし"))
    print("[通信の種類] 使っていない: " + (fmt(b) or "なし"))


_MM_DIAG = {"until": 0.0, "seen": set(), "n": 0}      # マッスルマーチの報酬の前後の確認用(1回の走りで最大60行)
_MM_NOISE = {0x00B0, 0x00B4, 0x0ACB, 0x0ACC, 0x09FD, 0x09FE, 0x09FF, 0x0229, 0x01DE, 0x0983, 0x09CB, 0x0095, 0x0A30, 0x0ADF, 0x0087, 0x0088, 0x01FF, 0x007F, 0x08C8, 0x0187, 0x0091, 0x0092, 0x0AC7}      # 絶えず流れる通信(動き・出現・名前・経験値の値)は除く
_OP_TOTAL, _TAKE_WIN, _TAKE_SEEN, _TAKE_LOGS = {}, [0.0], set(), [0]      # 通信の種類ごとの回数・取り出しの直後の窓・記録ずみ・記録の回数(取り出しの前後の通信の確認用)
CHARS = None   # char_core.CharCore (あれば)
MARKET = None  # market_core.Market
SHARED = None  # zatta_core.Shared(身内の共有相場)
LEDGER = None  # ledger_core.Ledger(家計簿)
KAIROU = None  # kairou_core.Kairou(回廊タブの参加予定)
LOGSEND = None  # logsend_core.LogSend(「ログ送信」。状態はメモリだけ)
COIN = None    # coin_core.CoinLog(回廊の討伐報告・亡国の硬貨)
PROBE = None   # death_probe.DeathProbe(死亡の合図の調査)


def _logsend_secret_values():
    """設定にある鍵・合言葉などの文字(送るものから消す「探し物」にだけ使う。これらのファイル自体は送らない)。"""
    out = []

    def walk(v):
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    for name in ("設定.json", "利用キー.json", "回廊の連携.json", "共有の結びつけ.json"):
        if name.endswith(".json"):
            try:
                with open(os.path.join(DATA_HOME, name), "rb") as f:
                    walk(json.loads(f.read().decode("utf-8-sig")))
            except (OSError, ValueError):
                pass
    return out


def _logsend_inputs(lock_=None):
    """(送ってよいファイルの一覧, 個人情報を消す係)。ファイルは「ログ類と、被ダメ・入場履歴などの記録」だけ(allowlist)。"""
    texts = [LOG_FILE, os.path.splitext(LOG_FILE)[0] + ".1.txt", os.path.join(DATA_HOME, "エラーログ.txt"), os.path.join(HERE, "アップデートログ.txt"),
             DEATH_FILE, COIN_LOG_FILE]
    jsons = [DMG_FILE, DMG_RAW_FILE, STATE_FILE, CHAR_STATE_FILE, COIN_FILE]
    names, aids, gids = set(), set(), set()
    core_ = _LOGSEND_CORE[0]
    if core_ is not None:
        with _LOGSEND_LOCK[0]:
            names |= set(core_.chars) | {str(v) for v in core_.gid_name.values()}
            aids |= {str(a) for a in core_.account_aids}
            gids |= {str(g) for g in core_.gid_name}
            if DMG is not None:
                names |= set(DMG.stats)
    users, pcs = logsend_core.local_identity()
    sc = logsend_core.Scrubber(char_names=names, account_ids=aids, char_ids=gids, secrets=_logsend_secret_values(), user_names=users, pc_names=pcs,
                               data_dirs=[("データ置き場", DATA_HOME), ("インストール先", HERE), ("ユーザーフォルダ", os.path.expanduser("~"))],
                               server_ips=set(getattr(SERVERS, "known", {}) or {}))
    return [(p, "text") for p in texts] + [(p, "json") for p in jsons], sc


_LOGSEND_CORE = [None]
_LOGSEND_LOCK = [threading.Lock()]


def market_brief():
    """画面の一覧用の相場: {番号: [時刻, 直近, その日, 中央値, 出どころ]}。出どころ "m" = 自分で取った・"s" = 身内の共有相場。
    日付の新しい方を使う(同じ日なら自分で取った方)。"""
    own = MARKET.brief() if MARKET is not None else {}
    sh = SHARED.brief() if SHARED is not None else {}
    out = {}
    for k in set(own) | set(sh):
        a, b = own.get(k), sh.get(k)
        if a and (not b or str(a[2] or "")[:10] >= str(b[2] or "")):
            out[k] = list(a) + ["m"]
            if out[k][3] is None and b:         # 少しずつ取った記録には中央値が無い → 共有相場の中央値で補う
                out[k][3] = b[3]
        else:
            out[k] = list(b) + ["s"]
    return out
SERVERS = server_core.Servers(log=print)   # どのサーバーの通信か(記録しないサーバーを読み飛ばす)
DMG = None     # dmg_core.DmgCore (被ダメの記録)
MAPDB = None   # map_db.MapDB (試験: MD の中で歩いた記録から部屋・階の表を作り、階ごとの被ダメを貯める。この PC の「MDマップ.db」)
MAPDB_FILE = os.path.join(DATA_HOME, "MDマップ.db")
LOC = None     # loc_core.LocLog (道のり記録・試験)
SCREEN = None  # screen_loc.ScreenLoc (画面の座標の読み取り・試験)
OFFICIAL = None  # ro_official.Official (公式サイトから集めたモンスター情報)


def _write_json(path, obj, indent=None):
    tmp = path + ".tmp"
    text = json.dumps(obj, ensure_ascii=False, indent=indent)      # 先に文字にしてから1回で書く(json.dump は細かく何千回も書くので遅い)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    _replace(tmp, path)


def _replace(tmp, path):
    """一時ファイルを本物に置きかえる。Google Drive などが一瞬ファイルをつかんでいて断られたら、少し待って2回まで試し直す。
    起動時に読めず、よけることもできなかったファイル(store_guard.BLOCKED)は書かない(元の記録を空で上書きしない)"""
    if store_guard.blocked(path):
        try:
            os.remove(tmp)
        except OSError:
            pass
        return
    for i in range(3):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 2:
                raise
            time.sleep(0.2 * (i + 1))


def save_dmg():
    if DMG is None:
        return
    try:
        _write_json(DMG_FILE, DMG.snapshot())
        if DMG.raw:
            _write_json(DMG_RAW_FILE, DMG.raw_snapshot(), indent=1)
    except Exception as e:
        DMG.changed = True          # 次の回でもう一度書く
        print("[被ダメ] 保存に失敗:", e)


def records_export(core, dmg=False):
    """預ける記録(MD の記録・キャラ・装備。dmg=True なら被ダメの記録も)。lock の中で呼ぶ。キーを並べた形にそろえ、その PC 限りの値(持ち物の番号・名前の分からない通信の置き場)は外す"""
    import records_sync
    cs = CHARS.snapshot() if CHARS is not None else {}
    cs.pop("updated", None)            # 保存のたびに変わる時刻は、中身ではないので外す
    rec = {"md": core.snapshot(), "cs": cs}
    if dmg and DMG is not None:
        rec["dmg"] = DMG.snapshot()
    return records_sync.prepare(rec)


def records_backup():
    """記録を書きかえる前に、いまのファイルを「同期前のバックアップ」に写す(新しい7つだけ残す)"""
    import shutil
    root = os.path.join(DATA_HOME, "同期前のバックアップ")
    stamp, n = time.strftime("%Y%m%d_%H%M%S"), 0
    dst = os.path.join(root, stamp)
    while os.path.exists(dst):                     # 同じ秒にもう一度作るときは、上書きせず番号をつける
        n += 1
        dst = os.path.join(root, "{}_{}".format(stamp, n))
    os.makedirs(dst)
    for f in (STATE_FILE, CHAR_STATE_FILE, DMG_FILE):
        if os.path.exists(f):
            shutil.copy2(f, dst)
    for old in sorted(os.listdir(root))[:-7]:
        shutil.rmtree(os.path.join(root, old), ignore_errors=True)
    return dst


def records_preview(core, remote, dmg=False):
    """取り込む前の確認用: いまの数・預けてある数・足されるキャラの名前・いま遊んでいるキャラ。lock の中で呼ぶ"""
    import records_sync
    local, remote = records_export(core, dmg), records_sync.prepare(remote)
    live = sorted({n for n in core.currents.values() if n})
    added = sorted(set((remote.get("cs") or {}).get("chars") or {}) - set((local.get("cs") or {}).get("chars") or {}))
    out = {"local": records_sync.counts(local), "remote": records_sync.counts(remote), "add_chars": added[:30], "n_add_chars": len(added), "live": live}
    if dmg and DMG is not None and remote.get("dmg"):
        out["dmg_remote_chars"] = records_sync.dmg_counts(remote["dmg"])
        out["dmg_add_chars"] = len(records_sync.dmg_new_chars(local.get("dmg"), remote["dmg"]))
    return out


def records_apply(core, remote, mode, dmg=False):
    """預けてある記録を、この PC に取り込む。mode = "add"(無いものだけ足す) / "replace"(置きかえる)。lock の中で呼ぶ。
    書きかえる前にバックアップを取り、途中で失敗したら元に戻す。いま遊んでいるキャラと、名前の分からない通信の置き場は、元の記録を残す"""
    import copy
    import records_sync
    use_dmg = bool(dmg and DMG is not None and remote.get("dmg"))           # 被ダメの記録は、含めると指定したときだけ
    local = records_export(core, use_dmg)
    remote = records_sync.prepare(remote)
    merged = records_sync.replace_with(local, remote) if mode == "replace" else records_sync.add_only(local, remote)
    if use_dmg:
        merged["dmg"] = remote["dmg"] if mode == "replace" else records_sync.dmg_add_only(local.get("dmg"), remote["dmg"])
    # 変わらない項目と、遊んでいるキャラ・名前の分からない置き場は、持ち物の番号つきの元の記録をそのまま残す
    live = {n for n in core.currents.values() if n} | {records_sync.UNKNOWN}
    for n, e in list(merged["md"]["chars"].items()):
        if n in core.chars and e == local["md"]["chars"].get(n):
            merged["md"]["chars"][n] = copy.deepcopy(core.chars[n])
    for n, e in list(merged["cs"]["chars"].items()):
        if CHARS is not None and n in CHARS.chars and e == local["cs"]["chars"].get(n):
            merged["cs"]["chars"][n] = copy.deepcopy(CHARS.chars[n])
    for n in live:                    # 遊んでいるキャラと名前の分からない置き場は、預けてある記録に無くても、この PC の元の記録をそのまま残す
        if n in core.chars:
            merged["md"]["chars"][n] = copy.deepcopy(core.chars[n])
        if CHARS is not None and n in CHARS.chars:
            merged["cs"]["chars"][n] = copy.deepcopy(CHARS.chars[n])
    if records_sync.prepare(merged) == local:
        return {"changed": False}
    old_md, old_cs = copy.deepcopy(core.snapshot()), (copy.deepcopy(CHARS.snapshot()) if CHARS is not None else None)
    old_dmg = copy.deepcopy(DMG.snapshot()) if use_dmg else None
    backup = records_backup()
    try:
        core.restore(merged["md"])
        if CHARS is not None:
            CHARS.restore(merged["cs"])
            CHARS.changed = True
        save_state(core)
        if CHARS is not None:
            _write_json(CHAR_STATE_FILE, CHARS.snapshot())          # 保存の失敗を、ここでは握りつぶさない(失敗したら元に戻す)
        if use_dmg:
            DMG.restore(merged["dmg"])
            DMG.changed = True
            _write_json(DMG_FILE, DMG.snapshot())
    except Exception:
        core.restore(old_md)
        if CHARS is not None and old_cs is not None:
            CHARS.restore(old_cs)
        if old_dmg is not None:
            DMG.restore(old_dmg)
        raise
    apply_server_alias(core)          # 預けてあった記録に、まとめる前の「名前@古い IP」があれば付けかえる
    clean_accounts(core)              # 預けてあった記録の、読み違いのアカウントID も片づける
    print("[同期] 預けてある記録を取り込みました({}): MD {}人・キャラ {}人・装備セット {}個(バックアップ: {})".format(
        "置きかえ" if mode == "replace" else "足す", len(merged["md"]["chars"]), len(merged["cs"]["chars"]), len(merged["cs"]["sets"]), os.path.basename(backup)))
    return {"changed": True}


def save_all(core, lock):
    """終了のときの保存。MD・被ダメ・キャラを1つずつ書く(1つ失敗しても残りは書く。保存は間をあけているので、終了時が最後の頼り)"""
    for nm, fn in (("MD の記録", lambda: save_state(core)), ("被ダメ", save_dmg), ("キャラ", save_chars), ("回廊の硬貨", lambda: COIN is not None and COIN.save())):
        try:
            with lock:
                fn()
        except Exception as e:
            print("[保存] 終了時に{}を書けませんでした: {!r}".format(nm, e))


def save_chars():
    """キャラの記録を書く。書けたら True"""
    if CHARS is None:
        return True
    try:
        _write_json(CHAR_STATE_FILE, CHARS.snapshot())
        return True
    except Exception as e:
        print("[キャラ] 保存に失敗:", e)
        return False


def prune_equip_history():
    """装備セットの履歴の自動片づけ(起動時と1日おき)。被ダメの記録・計算機のスロットが使っているものは残す。"""
    if CHARS is None or DMG is None:                     # 被ダメの記録が読めていないときは、参照が分からないので片づけない
        return
    try:
        sim = load_sim_chars_strict()                        # あるのに読めないときは例外 → 片づけない
        n_old = DMG.drop_legacy_sets()                   # 全部そろっていない古い形の記録は、先に消す(参照が無くなった履歴も、このあと片づく)
        if n_old:
            print("[被ダメ] 全部そろっていない古い装備の記録を {} 件消しました".format(n_old))
        blob = json.dumps(DMG.snapshot(), ensure_ascii=False) + json.dumps(sim, ensure_ascii=False)
        if os.path.exists(SANDBAG_FILE) and store_guard.read_json(SANDBAG_FILE, validate=_is_dict)[1] not in ("ok", "restored"):
            raise OSError("サンドバックマン記録が読めない")      # 読めないときは片づけない(サンドバックが使っている装備を消さないため)
        blob += json.dumps(load_sandbag(), ensure_ascii=False)
        if CHARS.prune_sets(blob):
            save_chars()
    except Exception as e:
        print("[キャラ] 履歴の片づけに失敗:", e)


def load_skill_fix():
    """スキル名の手直し.json → (名前, 種類・属性)。中身は {"番号": "名前"} か {"番号": {"name", "ele", "kind"}}"""
    names, attrs = {}, {}
    try:
        for k, v in _guarded(SKILL_FIX_FILE, {}, _is_dict).items():
            if isinstance(v, dict):
                if str(v.get("name") or "").strip():
                    names[int(k)] = str(v["name"])
                a = {x: v[x] for x in ("ele", "kind") if v.get(x)}
                if a:
                    attrs[int(k)] = a
            elif str(v).strip():
                names[int(k)] = str(v)
    except Exception as e:
        print("[被ダメ] スキル名の手直しが読めませんでした:", e)
    return names, attrs


def _lantern_blob():
    """同梱の座標(lantern_seed.bin)の中身。無ければ None。"""
    p = resource("lantern_seed.bin")
    if not p:
        return None
    with open(p, "rb") as f:
        return f.read()


def load_lantern():
    """ランタンハント.json + 同梱の座標(利用キーで開く)。中身の決まりは lantern_core.load"""
    return lantern_core.load(LANTERN_FILE, _lantern_blob, lambda: LIC.data_key("lantern") if LIC is not None else "")


def lantern_payload(d=None):
    """画面に渡す形(lantern_core.payload)"""
    ml = OFFICIAL.maplist if OFFICIAL is not None else []
    return lantern_core.payload(d or load_lantern(), ml, OFFICIAL is not None, bool(LIC is not None and LIC.data_key("lantern", fetch=False)))


def _lantern_fetch_text(u):
    req = urllib.request.Request(u, headers={"User-Agent": "Fox_MD_Tracker (personal)"})
    with urllib.request.urlopen(req, timeout=20, context=netutil.CTX) as r:
        return r.read(3000000).decode("utf-8", "replace")


def load_sandbag():
    """サンドバックマン記録.json → [記録, …](新しい順)"""
    d = _guarded(SANDBAG_FILE, None, lambda x: isinstance(x, dict))
    r = d.get("records") if d else None
    return r if isinstance(r, list) else []


_SHARED_LOCK = threading.Lock()


def load_shared_links():
    """共有の結びつけ.json → {v, links, t}"""
    d = _guarded(SHARED_LINKS_FILE, None, lambda x: isinstance(x, dict) and isinstance(x.get("links"), dict))
    if d:
        return d
    return {"v": -1, "links": {}, "t": 0}


def refresh_shared_links(force=False, lock=None):
    """配布元から承認ずみの表を取る(1日1回。変わっていなければ何もしない)。返り値 = 状態の文"""
    if LIC is None:
        return "利用キーの機能が使えません"
    with _SHARED_LOCK:                                  # 裏の更新と「今すぐ更新」が重ならないように
        d = load_shared_links()
        if not force and time.time() - d.get("t", 0) < 20 * 3600:
            return "最近確認ずみです"
        try:
            r = LIC.links_get(d.get("v", -1))
        except Exception as e:
            return str(e)
        d["t"] = int(time.time())
        if r is not None:
            d["v"], d["links"] = r["v"], r["links"]
            print("[共有の結びつけ] 更新しました: {}件(版 {})".format(len(d["links"]), d["v"]))
        _write_json(SHARED_LINKS_FILE, d)
        if lock is not None:                       # 装備セットを書きかえるので、通信を読むスレッドと同時にならないよう、データの鍵を取る
            with lock:
                apply_shared_links(d)
        else:
            apply_shared_links(d)
        return "更新しました" if r is not None else "変わりありません"


def apply_shared_links(d=None):
    """共有の表を、装備の名前の引き当て(char_core)に渡す(参照するだけ。保存はしない)"""
    try:
        if CHARS is not None:
            CHARS.set_shared_links((d or load_shared_links()).get("links") or {})
    except Exception as e:
        print("[共有の結びつけ] 反映できませんでした:", e)


def quarantine_sim_chars():
    """壊れて読めない 計算機のキャラ.json を、別名(壊れた_日時)に退避して、空から作り直せるようにする。退避したファイル名を返す"""
    if not os.path.exists(SIM_CHARS_FILE):
        return ""
    dst = os.path.join(os.path.dirname(SIM_CHARS_FILE), "計算機のキャラ.壊れた_{}.json".format(time.strftime("%Y%m%d_%H%M%S")))
    os.replace(SIM_CHARS_FILE, dst)
    return os.path.basename(dst)


def load_sim_chars_strict():
    """計算機のキャラ.json。あるのに読めない(OneDrive の一瞬のロックなど)ときは「空」と答えず例外にする(空と勘違いして、ほかの分を消さないように)"""
    if not os.path.exists(SIM_CHARS_FILE):
        return {}
    d, st = store_guard.read_json(SIM_CHARS_FILE, validate=_is_dict)      # 壊れていればバックアップから戻す
    if st == "blocked":
        raise OSError("計算機のキャラ.json が開けません(OneDrive の同期などが終わってから、もう一度)")
    if st == "aside":
        raise ValueError("計算機のキャラ.json が壊れていて、戻せるバックアップもありません(壊れたものは「読めなかった記録」にあります)")
    return d if d is not None else {}


def load_sim_chars():
    """計算機のキャラ.json → {ID: {name, model, updated}}"""
    return _guarded(SIM_CHARS_FILE, {}, _is_dict)


def load_item_fix():
    """アイテム名の手直し.json → {"番号": "名前"}"""
    try:
        # 仮の名前("Item #…"・番号と同じ名前)は空値と同じに飛ばす(判定は char_core.is_placeholder_name)
        return {str(k): str(v) for k, v in _guarded(ITEM_FIX_FILE, {}, _is_dict).items() if str(k).isdigit() and str(v).strip()
                and not (char_core is not None and char_core.is_placeholder_name(v, k))}
    except Exception as e:
        print("[キャラ] アイテム名の手直しが読めませんでした:", e)
        return {}


def save_item_name(iid, name):
    """アイテムの名前を1つ覚える(アイテム名の手直し.json に足す)。"""
    fix = load_item_fix()
    fix[str(iid)] = name
    _write_json(ITEM_FIX_FILE, fix, indent=1)
    print("[キャラ] アイテムの名前を覚えました: {} = {}".format(iid, name))


def save_skill_fix():
    out = {}
    for k in sorted(set(DMG.fix) | set(DMG.efix)):
        a = DMG.efix.get(k) or {}
        out[str(k)] = dict(a, name=DMG.fix[k]) if a and k in DMG.fix else (a if a else DMG.fix[k])
    _write_json(SKILL_FIX_FILE, out, indent=1)


def split_account_prefix(data, lengths):
    """キャラ選択サーバーは、つないだ直後に「名前なしの4バイト(アカウントID)」を送ってくる。
    それを見分けて (AID, 残り) を返す。違えば (None, data)。"""
    if len(data) < 4:
        return None, data
    op = data[0] | (data[1] << 8)
    if op in lengths:
        return None, data
    if len(data) == 4 or (len(data) >= 6 and (data[4] | (data[5] << 8)) in lengths):
        aid = int.from_bytes(data[:4], "little")
        if 0 < aid < 0x7FFFFFFF:
            return aid, data[4:]
    return None, data


class Sniffer(object):
    def __init__(self, core, lock, iface=None):
        self.core, self.lock, self.iface = core, lock, iface
        self.scanners = {}
        self._syn = {}          # 接続 -> サーバーの SYN+ACK の番号(接続の始まりから見ている接続の、最初のデータを見分ける)
        self.sniffer = None
        self.t0 = time.time()
        self.widened = False

    def widen(self):
        """経路で選んだ回線に通信が1つも来ないとき、IP を持つ全部の回線で聞く(VPN・ゲーム用の仮想回線(TAP)が経路に選ばれて、実際の通信は別の回線を通る PC 向け)。"""
        from scapy.all import AsyncSniffer, conf
        self.widened = True
        ifs = []
        for i in conf.ifaces.values():
            ip = str(getattr(i, "ip", "") or "")
            if ip and not ip.startswith(("127.", "169.254.", "0.")):
                ifs.append(i)
        if len(ifs) < 2:
            print("[通信] 回線が1つしか見つからないので、聞く回線は変えません")
            return
        try:
            if self.sniffer is not None:
                self.sniffer.stop()
        except Exception:
            pass
        print("[通信] 通信が1つも来ないので、全部の回線で聞き直します: " + " / ".join("{}({})".format(getattr(i, "name", ""), getattr(i, "ip", "")) for i in ifs))
        self.sniffer = AsyncSniffer(filter="tcp and src net {}".format(gp.RO_SERVER_NET), prn=self._on, store=False, iface=ifs)
        self.sniffer.start()

    def start(self):
        from scapy.all import AsyncSniffer
        kw = {"filter": "tcp and src net {}".format(gp.RO_SERVER_NET), "prn": self._on, "store": False}
        if not self.iface:
            self.iface = pick_iface()
        if self.iface:
            kw["iface"] = self.iface
        print("[通信] 使うネットワーク:", self.iface or "(おまかせ)")
        self.sniffer = AsyncSniffer(**kw)
        self.sniffer.start()
        time.sleep(1.5)
        err = getattr(self.sniffer, "exception", None)
        if err is not None or not getattr(self.sniffer, "running", True):
            raise RuntimeError("通信の読み取りを始められませんでした: {}".format(err))

    def _strip_account(self, data, tcp):
        aid, rest = split_account_prefix(data, gp.load_lengths())
        if aid is not None:
            key = self._cur_key
            isn = self._syn.pop(key, None)
            # アカウントID と信じるのは、接続の始まり(SYN+ACK)から見ていて、これがその接続の最初のデータのときだけ。
            # 途中から読み始めた接続の先頭・ログインサーバー(6900)の先頭は、たまたま同じ形になった別のデータ(前の版で関係ない ID が増えた元)
            fresh = isn is not None and tcp.seq == (isn + 1) & 0xFFFFFFFF and tcp.sport not in server_core.LOGIN_PORTS
            with self.lock:
                if not SERVERS.ignored(key):
                    if fresh:
                        self.core.account(aid, key, "接続の最初の4バイト {}".format(tcp.sport))
                    else:
                        self.core.note_aid(aid, key, "途中から読んだ接続の先頭")
            return rest
        return data

    def _on(self, p):
        try:
            from scapy.layers.inet import IP, TCP
            if IP not in p or TCP not in p:
                return
            ip, tcp = p[IP], p[TCP]
            if not ip.src.startswith(gp.RO_SERVER_PREFIX):
                return
            key = (ip.src, tcp.sport, ip.dst, tcp.dport)
            if int(tcp.flags) & 0x02:          # SYN(サーバーの SYN+ACK)= 新しい接続。パソコン側のポートは使い回されるので、前の接続の続きと取り違えないよう古い記録を捨てる
                self._syn[key] = tcp.seq
                if len(self._syn) > 200:
                    self._syn.pop(next(iter(self._syn)))
                with self.lock:
                    old = self.scanners.pop(key, None)
                    if old is not None:
                        self.core.forget_conn(key)
                        if CHARS is not None:
                            CHARS._synced.discard(key)
                            CHARS._items_synced.discard(key)
                            CHARS._lst.pop(key, None)
                            CHARS._title.pop(key, None)
                        if LEDGER is not None:
                            LEDGER.forget(key)          # 持ち物の番号は接続ごと(前の接続で覚えた番号を使わない)
                        for k in [k for k in _EQ_WATCH if k[0] == key]:
                            _EQ_WATCH.pop(k, None)
                            _EQ_LOGGED.discard(k)
                        print("[通信] 同じポートで接続し直されました。前の接続の記録を捨てます: {}:{} → {}:{}".format(*key))
                return
            data = gp.tcp_data(ip, tcp)      # 0 の詰め物を外す(外さないと、確認応答のたびに流れが6バイトずれていた)
            if not data:
                return
            if tcp.sport in server_core.LOGIN_PORTS:
                with self.lock:
                    SERVERS.login_data(key, data)    # ワールドの一覧(ワールド名とキャラ選択サーバーの IP)
            STATS["segments"] += 1
            if key not in STATS["conns"]:
                STATS["conns"].add(key)
                print("[通信] 新しい接続: {}:{} → {}:{}".format(*key))
            sc = self.scanners.get(key)
            if sc is None:
                with self.lock:
                    SERVERS.new_conn(key, is_char=self.core.is_char_conn(key))
                    if not SERVERS.ignored(key):
                        self.core._c(key)      # 新しい接続を覚える(キャラ選択サーバーなら、いまのキャラをリセット)
                sc = _Scanner(self.core, key, self.lock)
                self.scanners[key] = sc
                self._cur_key = key
                full = len(data)
                data = self._strip_account(data, tcp)
                if not data:
                    sc.next_seq = (tcp.seq + 4) & 0xFFFFFFFF
                    return
                if full != len(data):
                    sc.feed_segment((tcp.seq + 4) & 0xFFFFFFFF, data)
                    return
            sc.feed_segment(tcp.seq, data)
            with self.lock:
                if not SERVERS.ignored(key):
                    self.core.raw(key, data)
        except Exception as e:
            print("[通信] 読み取りエラー:", e)


def pick_iface():
    """ROのサーバーへ向かう回線(ルート)を選ぶ。わからなければ None(おまかせ)。"""
    try:
        from scapy.all import conf
        r = conf.route.route(gp.RO_SERVER_PREFIX + "201")
        ifc = r[0]
        name = getattr(ifc, "description", None) or getattr(ifc, "name", None) or ifc
        print("[通信] ROサーバーへの経路: 回線={} 自分のIP={}".format(name, r[1]))
        try:
            for i in conf.ifaces.values():
                print("[通信]   回線候補: {} / {} / {}".format(getattr(i, "name", ""), getattr(i, "description", ""), getattr(i, "ip", "")))
        except Exception:
            pass
        return ifc
    except Exception as e:
        print("[通信] 経路がわかりませんでした:", e)
        return None


def ensure_scapy():
    try:
        __import__("scapy")   # 入っているか試すだけ
        return True
    except ImportError:
        if getattr(sys, "frozen", False):
            return False
        print("scapy を入れています…")
        import subprocess
        subprocess.call([sys.executable, "-m", "pip", "install", "--user", "scapy"])
        try:
            __import__("scapy")   # 入っているか試すだけ
            return True
        except ImportError:
            return False


def run_replay(core, path):
    clock = [0.0]
    t0 = os.path.getmtime(path) - 3600
    core.now = lambda: t0 + clock[0] / 1000.0
    sc = _Scanner(core, "replay", threading.Lock())
    for t, p in gp.read_rrf_packets(path):
        clock[0] = t
        sc.feed(p)
        core.tick()
    clock[0] += 10000
    core.tick()
    core.now = time.time


def main():
    global CHARS
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--tray", action="store_true")
    ap.add_argument("--hidden", action="store_true")   # 窓を出さずにトレイだけ(Windows起動時の自動起動)   # 黒い画面なしでタスクトレイに常駐
    args = ap.parse_args()
    print("Fox_MD_Tracker v{} ({})".format(VERSION, EDITION))
    if not (args.replay or args.once) and not single_instance():
        # 記録を読む前に確かめる(前は記録を全部読んで、まとめ直し・保存までしてから確かめていた: 動いている方の記録を2つめが書きかえていた)
        print("もう動いています。")
        if not args.hidden:
            show_running()
        if not GUI:
            time.sleep(3)
        return
    cfg = load_config()
    global LOG_KEEP
    LOG_KEEP = bool(cfg.get("動作ログを長期保存", False))
    ro = find_ro_dir(cfg)
    names = {}
    if ro:
        names = quest_names.load_quest_names(os.path.join(ro, "System"), NAMES_CACHE)
        print("クエスト名: {}件 ({})".format(len(names), ro))
    else:
        print("ROのフォルダが見つかりません。設定.json の「ROフォルダ」に書いてください(例 C:\\\\Gravity\\\\Ragnarok)")
        try:                                                  # 前に読めたときの控えがあれば、クエストの名前だけは控えから使う(イベントクエスト・段階は出ない)
            with open(NAMES_CACHE, "r", encoding="utf-8") as f:
                names = {int(k): v for k, v in json.load(f).get("names", {}).items()}
            if names:
                print("クエスト名: 前回の控えから {}件".format(len(names)))
        except Exception:
            pass
    core = md_core.MDCore(names, log=print)
    if ro:
        core.stages = quest_names.nlwd_stages(os.path.join(ro, "System"))
        try:
            core.events = quest_names.event_info(os.path.join(ro, "System"))
            print("イベントクエスト: {}件".format(len(core.events)))
        except Exception as e:
            print("イベントクエストを読めませんでした:", e)
    load_state(core)
    load_accounts(core)
    load_servers()
    try:
        with open(resource("calc_data.json") or "", "r", encoding="utf-8") as f:
            CALC_DATA.update(json.load(f))
    except (OSError, ValueError) as e:
        print("[計算機] calc_data.json が読めませんでした:", e)
    core.qual = SERVERS.qualify               # キャラは「名前@サーバー」で記録する(サーバーごとに分ける)
    core.on_rename = on_char_rename
    apply_nyar_fix(core)
    if char_core is not None:
        CHARS = char_core.CharCore(md=core, log=print)
        CHARS.id2name.update(load_item_fix())          # この PC で付けたアイテム名
        try:
            d, st = store_guard.read_json(CHAR_STATE_FILE)
            if st in ("ok", "restored"):
                CHARS.restore(d)
            CHARS.claim_all()
        except Exception as e:
            print("[キャラ] 記録が読めませんでした(新しく作ります):", e)

    global MARKET
    MARKET = market_core.Market(MARKET_FILE, log=print)
    global DMG
    try:
        import dmg_core
        SKFIX = load_skill_fix()
        DMG = dmg_core.DmgCore(core, dmg_core.load_skill_names(resource("skill_names.json") or ""), log=print,
                               fix=SKFIX[0], efix=SKFIX[1], info=dmg_core.load_skill_info(resource("skill_info.json") or ""),
                               mobs=dmg_core.load_mob_info(resource("mob_info.json") or ""))
        d, st = store_guard.read_json(DMG_FILE)
        if st in ("ok", "restored"):
            DMG.restore(d)
        print("被ダメの記録: スキル名 {}件 (手直し {}件) / モンスター {}件".format(len(DMG.skills), len(DMG.fix), len(DMG.mobs)))
        try:
            import ro_official
            global OFFICIAL
            OFFICIAL = ro_official.Official(OFFICIAL_FILE, log=print)
            DMG.official = OFFICIAL
            DMG.mob_ids = dmg_core.load_mob_ids(resource("mob_ids.json") or "")
            DMG.hits_info = dmg_core.load_json(resource("skill_hits.json") or "", lambda d: {int(k): v for k, v in d.items()})
            DMG.counter = dmg_core.load_json(resource("skill_counter.json") or "")
            DMG.ail_counter = dmg_core.load_json(resource("ail_counter.json") or "")
            print("公式モンスター情報(この PC に集めたもの): {}件".format(len(OFFICIAL.mobs)))
        except Exception as e:
            print("公式モンスター情報が使えません:", e)
        try:
            import map_db
            global MAPDB
            MAPDB = map_db.MapDB(MAPDB_FILE, log=print)
            if MAPDB.ok:
                DMG.on_pos = lambda key, char, m, x, y, warp, **mv: MAPDB.pos(key, char, m, x, y, warp, (core.conn.get(key) or {}).get("md", ""),
                                                                                       hint=lambda: map_db.quest_hint(core, char), **mv)
                DMG.on_hit = MAPDB.hit
                DMG.on_ail = MAPDB.ail
                atexit.register(MAPDB.close)
                print("マップの DB(試験): {} の MD の表".format(len(MAPDB.md_list())))
        except Exception as e:
            print("[マップDB] 使えません:", e)
            MAPDB = None
        if CHARS is not None:
            DMG.gear = CHARS.gear_profile              # 当たったときの装備(鎧の属性・耐性・DEF・MDEF)も覚える
            if CHARS.set_map:                          # 前の版の装備セットIDを、共通の 装備セット+シャドウセット に付けかえ
                DMG.remap_sets(CHARS.set_map)
                save_dmg()
                save_chars()
    except Exception as e:
        print("[被ダメ] 使えません:", e)
        DMG = None

    global LOC, SCREEN
    try:
        LOC = loc_core.LocLog(LOC_DIR, core, mode=lambda: str(_view_value("locRec", "md")), log=print)
        if DMG is not None:
            DMG.on_event = LOC.on_dmg                  # 被ダメ・状態異常・見かけたモンスター・ワープ NPC を、マップと座標つきで道のり記録にも残す
        LOC.item_lookup = lambda k, i: CHARS.item_of(k, i) if CHARS is not None else 0      # 07FA(持ち物から消えた)の品を、消える前の持ち物の一覧から引く(古城用・@ のマップだけ)
    except Exception as e:
        print("[道のり記録] 使えません:", e)
        LOC = None
    if LOC is not None and not args.replay:
        try:
            SCREEN = screen_loc.ScreenLoc(resource("screen_loc.json") or "", LOC, os.path.join(LOC_DIR, "画面の見本"),
                                          enabled=lambda: bool(_view_value("locScreen", False)), log=print)
            SCREEN.start()
        except Exception as e:
            print("[画面の座標] 使えません:", e)
            SCREEN = None

    if args.replay:
        run_replay(core, args.replay)
        save_state(core)
        print(json.dumps(build_payload(core), ensure_ascii=False)[:500])
        r = upload(cfg, build_payload(core))
        print("ウェブ送信:", {None: "未設定", True: "OK", False: "失敗"}[r])
        return
    if args.once:
        r = upload(cfg, build_payload(core))
        print("ウェブ送信:", {None: "未設定", True: "OK", False: "失敗"}[r])
        return

    if not gp.npcap_available():
        if GUI:
            import tray
            if tray.message("通信を読むための部品「Npcap」が入っていません。\nインストール画面を開きますか？\n(画面の案内どおりに進めてOK)",
                            yesno=True):
                proc = None
                try:
                    proc = gp.install_npcap()
                except Exception as e:
                    tray.message("自動で開けませんでした。https://npcap.com/ から入れてください。\n" + str(e), kind="warn")
                for _ in range(400):                    # 最大20分、入るのを待つ。インストーラーが終わるまで待つ(途中で wpcap.dll だけ先に現れても、まだ使えない)
                    done = proc.poll() is not None if hasattr(proc, "poll") else gp.npcap_available()
                    if done and gp.npcap_available():
                        break
                    time.sleep(3)
                time.sleep(2)                           # 入れ終わった直後は、ドライバの準備が済むのを少し待つ
            if not gp.npcap_available():
                tray.message("Npcap が入っていないので終了します。入れてからもう一度起動してね。", kind="warn")
                return
        else:
            print("Npcap(通信を読む部品)が入っていません。インストール画面を開きます。")
            try:
                gp.install_npcap()
            except Exception as e:
                print("自動で開けませんでした。 https://npcap.com/ から入れてください:", e)
            input("インストールが終わったら Enter を押してね…")
    if not ensure_scapy():
        fail("scapy(通信を読む部品)が使えません。")
        return

    global LIC
    try:
        import license_core
        LIC = license_core.License(DATA_HOME, cfg.get("利用キー確認先") or None, log=print)
    except Exception as e:
        print("[利用キー] 使えません:", e)
        LIC = None
    global PROBE
    try:
        PROBE = death_probe.DeathProbe(DEATH_FILE, log=print)
    except Exception as e:
        print("[死亡調査] 使えません:", e)
        PROBE = None
    global LEDGER
    try:
        LEDGER = ledger_core.Ledger(LEDGER_FILE, chars=CHARS, md=core, log=print)
        LEDGER.blocked = lambda: store_guard.blocked(LEDGER_FILE)
    except Exception as e:
        print("[家計簿] 使えません:", e)
        LEDGER = None
    # 同じワールドが別の IP で記録されていたらまとめる(前の版の記録の付けかえ・これからの分)
    SERVERS.on_merge = lambda old, new: merge_server_records(core, old, new)
    core.same_world = lambda key, old: SERVERS.link(SERVERS.conn.get(key), old.rsplit("@", 1)[1], "同じキャラ {}".format(old.rsplit("@", 1)[0]))
    try:
        if apply_server_alias(core):
            save_servers()
    except Exception as e:
        print("[サーバー] まとめられませんでした:", e)
    try:
        clean_accounts(core)
    except Exception as e:
        print("[MD] アカウントID を片づけられませんでした:", e)
    global LOGSEND
    _LOGSEND_CORE[0] = core
    try:
        LOGSEND = logsend_core.LogSend(_logsend_inputs, VERSION, log=print)
    except Exception as e:
        print("[ログ送信] 使えません:", e)
        LOGSEND = None
    global KAIROU
    try:
        KAIROU = kairou_core.Kairou(KAIROU_FILE, log=print)
    except Exception as e:
        print("[回廊] 使えません:", e)
        KAIROU = None
    global COIN
    try:
        COIN = coin_core.CoinLog(COIN_FILE, md=core, chars=CHARS, logfile=COIN_LOG_FILE, log=print)
        COIN.blocked = lambda: store_guard.blocked(COIN_FILE)
    except Exception as e:
        print("[回廊] 硬貨の記録は使えません:", e)
        COIN = None
    global SHARED
    try:
        SHARED = zatta_core.Shared(SHARED_FILE, key=lambda: LIC.data_key("zatta") if LIC is not None else "", log=print,
                                   drop=lambda: LIC.drop_data_key("zatta") if LIC is not None else None,
                                   wkey=lambda: LIC.data_key("zatta-write") if LIC is not None and _view_flag("mkPush") else "",
                                   wdrop=lambda: LIC.drop_data_key("zatta-write") if LIC is not None else None)
        SHARED.start()
        if MARKET is not None:      # トラッカーで取った相場を、拡張の DB(身内の共有相場)にも送る。画面の設定 mkPush がオンで、書き込み用の合言葉をもらえたときだけ
            MARKET.on_daily = lambda rows: SHARED.push(rows) if SHARED is not None and rows and _view_flag("mkPush") else None
    except Exception as e:
        print("[共有相場] 使えません:", e)
        SHARED = None
    lock = threading.Lock()
    _LOGSEND_LOCK[0] = lock
    start_live_server(core, lock, cfg)   # 画面は先に出す(Npcapが無くても見られるように)
    if OFFICIAL is not None and DMG is not None:
        def _apply_item_names(names):                    # 公式から集めたアイテムの名前を、装備の名前の表に足す(表にある名前・手で付けた名前は変えない)
            with lock:
                if CHARS is not None and CHARS.add_official_names(names):
                    print("[公式] アイテムの名前を {} 件、反映しました".format(len(names)))
        OFFICIAL.on_items = _apply_item_names
        _apply_item_names(OFFICIAL.item_names())         # 前に集めた分
        def _wanted():
            with lock:
                w = DMG.wanted()
                if CHARS is not None:
                    w["items"] = [u["id"] for u in CHARS.unknown_items(wide=True)]      # 名前の分からないアイテム(新しい装備など)も、公式のアイテムのページから
                return w
        OFFICIAL.start(_wanted)          # しばらくしてから、足りないモンスター情報を公式サイトからゆっくり集める(裏の作業)
    sn = Sniffer(core, lock, cfg.get("ネットワーク名") or None)
    global SNIFFER
    SNIFFER = sn
    try:
        for _try in range(10):                          # Npcap を入れた直後や、インストール中は、すぐには始められないことがある → 少し待って何度か試す
            try:
                sn.start()
                break
            except Exception as e:
                if _try == 9:
                    raise
                print("通信の読み取りを始められませんでした。3秒後にもう一度試します:", e)
                time.sleep(3)
    except Exception as e:
        print(e)
        fail("通信の読み取りを始められませんでした。\nNpcap が入っているか確認してね (https://npcap.com/)\n\n{}".format(e))
        return
    print("[起動] v{} データの置き場所: {} / 作業フォルダ: {} / exe: {}".format(VERSION, DATA_HOME, os.getcwd(), sys.executable))     # 「ファイルがデスクトップに出る」などの調査用
    try:
        d = startup_diag()
        st = d["startup"]
        print("[起動] 自動起動: {} / 別の場所で動いている exe: {}".format(
            ("なし" if not st["on"] else "この exe" if st["ok"] else "別の exe を指しています → " + (st["target"] or "読めません")),
            ", ".join(d["others"]) or "なし"))
        sd = d["storage"]
        print("[起動] 記録の置き場所: {} / クラウドのみ: {} / 衝突コピーなどの写し: {} / この起動で書かないファイル: {}".format(
            "OneDrive の中(同期とぶつかると記録が読めない・衝突コピーができることがあります。OneDrive の外へフォルダごと移すのがおすすめ)"
            if sd["onedrive"] else "OneDrive の外", ", ".join(sd["cloud_only"]) or "なし", ", ".join(sd["copies"]) or "なし",
            ", ".join(sd["blocked"]) or "なし"))
        if sd["onedrive"]:      # 「常にこのデバイスに保持」(attrib +P と同じ)。記録がクラウドのみにならないように
            n = store_guard.pin_local([DATA_HOME] + [p for p in record_files() + [LEDGER_FILE] if os.path.exists(p)])
            if n:
                print("[起動] OneDrive の「常にこのデバイスに保持」を記録のフォルダに付けました({} 個)".format(n))
    except Exception as e:
        print("[起動] 起動のしかたを調べられませんでした:", e)
    print("通信を読んでいます。ROでログイン・マップ移動するとCTが記録されます。")
    local_only = upload(cfg, build_payload(core)) is None
    if local_only:
        print("※ ウェブには送りません(この PC だけで記録・表示します)")

    stop = threading.Event()
    if LIC is not None:
        LIC.start_background(stop)

        with lock:
            apply_shared_links()        # 前に取ってあった表を、まず反映
        def _links_loop():
            if stop.wait(60):
                return
            while True:
                try:
                    refresh_shared_links(lock=lock)
                except Exception as e:
                    print("[共有の結びつけ] 取れませんでした:", e)
                if stop.wait(6 * 3600):
                    return
        threading.Thread(target=_links_loop, daemon=True).start()
    def _muscle_loop():
        """マッスルマーチの通知(24th)。選んだ時刻(訓練の1分前・開始など)に、右下のアイコンから Windows の通知を出す。画面を閉じていても鳴る。「表示の設定.json」の mmNotify が true のときだけ(初期はミュート)。どの時刻で鳴らすかは mmWhen(キーの一覧。無ければ「1分前」と「開始」)"""
        mn = muscle_core.MuscleNotifier()
        while not stop.wait(1):
            try:
                if not muscle_core.in_notify_window(time.time()):
                    continue      # 通知の時刻でなければ設定ファイルは読まない
                vs = {}
                try:
                    with open(VIEW_SETTINGS_FILE, "r", encoding="utf-8") as f:
                        vs = json.load(f)
                    on = bool(vs.get("mmNotify"))
                    pts = muscle_core.wanted_points(vs.get("mmWhen"))
                except (OSError, ValueError, AttributeError):
                    on, pts = False, set(muscle_core.DEFAULT_POINTS)
                tray_ = globals().get("TRAY")
                snd = vs.get("mmSound", True) if isinstance(vs, dict) else True      # 通知と一緒に音も鳴らす(初期はオン。Windows の集中モードなどで通知の表示が隠れても気づけるように)
                for msg in mn.poll(time.time(), not on, pts):
                    ok = bool(tray_) and tray_.notify(msg, "マッスルマーチ")
                    if snd and os.name == "nt":
                        try:
                            import winsound
                            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                        except Exception as e:
                            core.log("[マッスルマーチ] 音を鳴らせませんでした: {}".format(e))
                    core.log("[マッスルマーチ] 通知 {}: {}{}".format("を送りました(画面に出るかは Windows の設定しだい)" if ok else "を送れませんでした", msg, "" if ok else " 理由=" + (getattr(tray_, "last_error", "") if tray_ else "トレイが起動していません(画面なしの動作)")))
            except Exception as e:
                print("[マッスルマーチ通知] 失敗:", e)
    threading.Thread(target=_muscle_loop, daemon=True).start()
    def _mapdb_loop():
        """マップの DB に、たまった分を10秒に1回書く(通信を読むスレッドでは書かない)。"""
        while not stop.wait(5):
            if MAPDB is not None:
                try:
                    MAPDB.flush()
                except Exception as e:
                    print("[マップDB] 書けませんでした:", e)
    threading.Thread(target=_mapdb_loop, daemon=True).start()
    if GUI:
        global TRAY
        import tray
        if tray.Tray.available():
            def status():
                with lock:
                    n = len(core.chars)
                    cur = [x for x in core.currents.values() if x]
                return "キャラ {}人{}".format(n, " / プレイ中: " + cur[0] if cur else "")
            # 専用の窓(pywebview)。使えなければブラウザで開く
            app = None
            try:
                import appwin
                if appwin.AppWindow.available():
                    app = appwin.AppWindow(local_url(), DATA_HOME, show=not args.hidden, log=print,
                                           on_hide=lambda: TRAY and TRAY.notify("右下のアイコンに隠れました。ダブルクリックでまた開けます。終了は右クリックから。", "Fox_MD_Tracker"))
                else:
                    print("[窓] 専用の窓の部品(pywebview)が使えないので、画面はブラウザで開きます。理由:", getattr(appwin, "IMPORT_ERR", "") or "不明")
            except Exception as e:
                print("[窓] 使えません:", e)
            auto_open = (not args.hidden) and cfg.get("起動時にブラウザで開く", True) is not False      # 専用の窓が使えないときだけ関係する。設定.json に "起動時にブラウザで開く": false と書くと、自動では開かない

            def quit_all():
                stop.set()
                if app is not None:
                    app.quit()
            global QUIT_ALL
            QUIT_ALL = lambda: (quit_all(), TRAY.icon.stop() if TRAY and TRAY.icon else None)

            global UPD, QUIT_HOOK
            try:
                if DEV:
                    raise RuntimeError("開発版はリリースから更新しません(公開版で上書きされるため)")
                import updater
                UPD = updater.Updater(VERSION, cfg.get("アップデート元") or None, HERE, log=print,
                                      on_found=lambda info: TRAY and TRAY.notify(
                                          "新しい版 v{} があります。画面の上か、右クリックの「アップデート」から更新できます。".format(info["version"]),
                                          "Fox_MD_Tracker"))
                if UPD.frozen():
                    UPD.cleanup()
                if cfg.get("アップデートを確認", True) is not False:
                    UPD.start_background(stop)
            except Exception as e:
                print("[アップデート] 使えません:", e)
                UPD = None

            def quit_for_update():
                quit_all()
                try:
                    TRAY.icon.stop()
                except Exception:
                    pass
            QUIT_HOOK = quit_for_update

            def upd_text():
                if UPD is None:
                    return ""
                if UPD.state == "available":
                    return "アップデート (v{})".format(UPD.latest["version"])
                if UPD.state == "downloading":
                    return "アップデート中… {}%".format(UPD.progress)
                return "アップデートを確認 (いまは v{})".format(VERSION)

            def upd_act():
                if UPD is None:
                    return
                if UPD.state == "available":
                    UPD.download_and_install(quit_for_update)
                else:
                    st = UPD.check()
                    msg = {"none": "最新版です (v{})".format(VERSION), "available": "新しい版 v{} があります".format((st.get("latest") or {}).get("version"))}.get(st["state"], st.get("error") or "")
                    TRAY.notify(msg, "Fox_MD_Tracker")
            TRAY = tray.Tray(resource("tray.png") or resource("icon.ico"), local_url(), (local_url() + "live") if DEV else "",
                             ((cfg.get("ウェブのURL") or "").strip() if web_on(cfg) else ""), LOG_FILE, DATA_HOME,
                             on_quit=quit_all, status=status, open_main=(app.show if app else None),
                             update=(upd_text, upd_act),
                             extras=[("動作ログを長期保存(自分用)", lambda: set_log_keep(not LOG_KEEP), lambda: LOG_KEEP)])
            th = threading.Thread(target=run_loop, args=(core, lock, cfg, stop), daemon=True)
            th.start()
            if store_guard.BLOCKED:          # 記録が読めず、この起動の間は保存しない → 気づけるよう1回知らせる
                _bl = ", ".join(sorted(os.path.basename(x) for x in store_guard.BLOCKED))
                threading.Timer(5, lambda: TRAY and TRAY.notify(
                    "記録({})が読めないので、この起動の間は保存しません。OneDrive の同期が終わってから、ツールを起動し直してください".format(_bl),
                    "Fox_MD_Tracker")).start()
            if app is not None:
                global SHOW_HOOK
                SHOW_HOOK = app.show
                threading.Thread(target=TRAY.run, daemon=True).start()   # トレイは別の流れで
                try:
                    app.start()            # 窓(メインの流れ)。「終了」で戻ってくる
                    ok = True
                except Exception as e:
                    print("[窓] 開けませんでした(ブラウザで開きます):", e)
                    ok = False
                    SHOW_HOOK = None
                if ok or stop.is_set():
                    stop.set()
                    try:
                        TRAY.icon.stop()
                    except Exception:
                        pass
                    th.join(5)
                    save_all(core, lock)
                    return
                TRAY.open_main = lambda: open_browser()
                print("[窓] 専用の窓を開けなかったので、ブラウザで開きます" if auto_open else "[窓] 専用の窓を開けませんでした。右下のアイコンから画面を開けます")
                if auto_open:
                    open_browser()
                while not stop.wait(1):    # トレイ(別の流れ)の「終了」を待つ
                    pass
            else:
                if local_only and auto_open:
                    print("[窓] ブラウザで画面を開きます")
                    open_browser()
                threading.Timer(2, lambda: TRAY.notify("右下のアイコンから画面を開けます。終了もここから。", "Fox_MD_Trackerを起動しました")).start()
                TRAY.run()                 # 「終了」が押されるまでここで待つ
            stop.set()
            th.join(5)
            save_all(core, lock)
            return
    print("(このウィンドウは最小化でOK。閉じると止まります)")
    if local_only:
        open_browser()
    try:
        run_loop(core, lock, cfg, stop)
    finally:
        save_all(core, lock)


def show_running():
    """2つめの起動: 動いている方の窓を前に出す。
    Windows の起動直後(自動起動の方がまだ記録を読んでいて、画面のサーバーが開いていない)にショートカットから起動すると、
    前は3秒で諦めてブラウザを開いていた(「起動するとブラウザが勝手に開く」)→ 20秒まで待ち、それでもだめならブラウザは開かずにお知らせだけ。
    動いている方が別の場所の exe なら、そのことを知らせる(ショートカットが別のフォルダの exe を指している)。"""
    others = []
    try:
        others = instance_check.other_exes() if getattr(sys, "frozen", False) else []
    except Exception:
        pass
    shown = False
    for _ in range(20):
        try:
            urllib.request.urlopen(local_url() + "__show", timeout=3).read()
            shown = True
            break
        except Exception:
            time.sleep(1)
    print("[起動] もう動いている方の窓を{}".format("前に出しました" if shown else "出せませんでした"), "/ 別の場所で動いている exe:", others or "なし")
    msg = ""
    if others:
        msg = ("別の場所の Fox_MD_Tracker がすでに動いています。\n\n動いている方: {}\nいま開いた方: {}\n\n"
               "記録はそれぞれの exe のフォルダに別々に貯まります。使う方を1つに決めて、ショートカットをそちらに作り直してください"
               "(画面の歯車 → 「修復」で、Windows 起動時の自動起動もそちらに合わせられます)。").format(others[0], sys.executable)
    elif not shown:
        msg = "Fox_MD_Tracker はもう動いています(起動の途中かもしれません)。\n少し待ってから、画面右下のアイコンから開いてください。"
    if msg and GUI:
        try:
            import tray
            tray.message(msg, kind="warn" if others else "info")
        except Exception:
            pass
    elif msg:
        print(msg)


def open_browser():
    try:
        import webbrowser
        webbrowser.open(local_url())
    except Exception:
        pass


def fail(msg):
    """続けられないエラー: 黒い画面なら表示して Enter 待ち、トレイ版ならお知らせ窓。"""
    print(msg)
    if GUI:
        import tray
        tray.message(msg, kind="error")
    else:
        input("Enter で終了")


_EQ_WATCH, _EQ_LOGGED = {}, set()
STATE_SAVE_SEC = 5      # MD の記録(md_state.json)を書く間隔の下限(秒)
CHARS_SAVE_SEC = 20     # キャラの記録(char_state.json・1.7MB ほど)を書く間隔の下限(秒)。終了のときは必ず書く


_LOOP_ERR = [0.0, 0]


def _loop_err(e):
    """run_loop の1回分で起きたエラーを動作ログに残す(同じことがくり返すときは60秒に1回まで)。止まらずに次の1秒へ進む"""
    _LOOP_ERR[1] += 1
    if time.time() - _LOOP_ERR[0] >= 60:
        _LOOP_ERR[0] = time.time()
        import traceback
        print("[見張り] エラーが起きましたが、止まらずに続けます({}回目): {}\n{}".format(_LOOP_ERR[1], repr(e), traceback.format_exc()))


def run_loop(core, lock, cfg, stop):
    last_up = 0
    dirty_since = None
    last_stat = time.time()
    last_dmg_save = 0
    coin_err_t = 0
    last_state_save = last_chars_save = -1e9      # time.monotonic() で数える(PC の時計が戻っても保存が止まらない)
    last_link = 0
    last_prune = time.time() - 86400 + 180      # 起動の3分後に1回、そのあとは1日おき(起動の途中・複数起動のときに書かないように)
    last_backup = time.time() - 3600 + 600      # 起動の10分後に1回、そのあとは1時間おきに「バックアップの時期か」を見る(実際の間隔は12時間)
    while not stop.wait(1):
        try:
            if time.time() - last_backup > 3600:
                last_backup = time.time()
                try:      # 動かしている間も、全機能のファイルのバックアップを12時間ごとに取る(起動のときだけにしない)。読めて形も正しいものだけ
                    n = repair_core.backup_all([sp for ft in repair_specs(core, lock) for sp in ft.specs])
                    if n:
                        print("[バックアップ] {} 個のファイルを「{}」に写しました".format(n, store_guard.BACKUP_DIR))
                except Exception as e:
                    print("[バックアップ] 取れませんでした:", e)
            if time.time() - last_prune > 86400:
                last_prune = time.time()
                with lock:
                    prune_equip_history()
            if PROBE is not None:
                with lock:
                    PROBE.flush_due()
            if COIN is not None:                      # 硬貨の所持数の推移を見て、変わっていれば保存
                for _fn in (COIN.sample, COIN.save):      # 片方の失敗でもう片方を止めない
                    try:
                        with lock:
                            _fn()
                    except Exception as e:
                        if time.time() - coin_err_t > 600:
                            coin_err_t = time.time()
                            print("[回廊] 硬貨の記録を保存できませんでした:", e)
            if DMG is not None and DMG.changed and time.time() - last_dmg_save > 30:
                with lock:
                    DMG.changed = False
                    save_dmg()
                last_dmg_save = time.time()
            if DMG is not None and time.time() - last_link > 60:
                last_link = time.time()
                with lock:
                    try:
                        if DMG.apply_auto():
                            DMG.changed = True
                    except Exception as e:
                        print("[被ダメ] 名前の自動の紐付けでエラー:", e)
            if CHARS is not None:
                # ログインして12秒たっても装備の一覧(0B39)が届いていない接続を、マップの名前つきで動作ログに残す(「イズルードだと取れない」などの原因調べ用)
                with lock:
                    for key, c in list(core.conn.items()):
                        n = c.get("name")
                        if not n:
                            continue
                        k = (key, n)
                        t0 = _EQ_WATCH.setdefault(k, time.time())
                        if k not in _EQ_LOGGED and time.time() - t0 > 12:
                            _EQ_LOGGED.add(k)
                            if key not in CHARS._synced:
                                ch_ = CHARS.chars.get(n)
                                if ch_ is not None and not ch_.get("eq_stale"):
                                    ch_["eq_stale"] = True       # 一覧が届かないまま遊んでいる間は、前の記録を「古い記録」として扱う(持ったまま判定を当てにしない)
                                    CHARS.changed = True
                                sc_ = SNIFFER.scanners.get(key) if SNIFFER is not None else None
                                print("[装備] ログインして12秒たっても装備の一覧が届いていません: {} マップ={} / この接続: {}".format(n, c.get("map") or "不明", sc_.dg_text() if sc_ is not None else "通信の記録なし"))
                            else:
                                sc_ = SNIFFER.scanners.get(key) if SNIFFER is not None else None
                                odd = sc_ is not None and (sc_.dg["lose"] or sc_.dg["gap"] or "0B08/0" not in sc_.dg["list"])      # 届いたが、始まり(0B08)が抜けた・途中で見失った
                                print("[装備] 装備の一覧を受け取っています: {} マップ={}{}".format(n, c.get("map") or "不明", " / この接続: " + sc_.dg_text() if odd else ""))
            sn = SNIFFER
            if sn is not None and not sn.widened and not STATS["segments"] and time.time() - sn.t0 > 75 and not cfg.get("ネットワーク名"):
                try:
                    sn.widen()
                except Exception as e:
                    print("[通信] 回線を広げられませんでした:", e)
            if time.time() - last_stat > 60:
                last_stat = time.time()
                ops = ", ".join("{:04X}×{}".format(k, v) for k, v in sorted(STATS["ops"].items()))
                print("[状況] 届いたかたまり {} / 接続 {} / 大事な通信: {} / キャラ {} / エラー {}".format(
                    STATS["segments"], len(STATS["conns"]), ops or "なし", ", ".join(core.chars) or "なし", STATS["errors"]))
                if time.time() - _OP_HOUR[0] >= 3600:
                    _OP_HOUR[0] = time.time()
                    log_op_census()
                if core.exp_stats:
                    print("[状況] 経験値の通信(varID/種類: 回数・最大): " + ", ".join(
                        "{}: {}回・{:,}".format(k, v[0], v[1]) for k, v in sorted(core.exp_stats.items())))
            with lock:
                try:
                    core.tick()
                except Exception as e:      # ここで止まると、後ろの保存が毎秒飛ばされる
                    _loop_err(e)
                # 保存は間をあける(戦闘中は毎秒書き直していて、Google Drive の同期でゲームの回線が混んでいた)。
                # 書けなかったとき(Google Drive がファイルをつかんでいる等)は印を残して次に書き直す。ここで止まると以後なにも保存されない
                if core.changed and time.monotonic() - last_state_save >= STATE_SAVE_SEC:
                    last_state_save = time.monotonic()
                    try:
                        save_state(core)
                        core.changed = False
                    except Exception as e:
                        print("[保存] MD の記録を書けませんでした(あとで書き直します):", repr(e))
                    dirty_since = dirty_since or time.time()
                if CHARS is not None and CHARS.changed and time.monotonic() - last_chars_save >= CHARS_SAVE_SEC:
                    last_chars_save = time.monotonic()
                    CHARS.changed = False
                    if not save_chars():
                        CHARS.changed = True
                if SERVERS.changed:
                    SERVERS.changed = False
                    save_servers()
            if LEDGER is not None:
                try:
                    LEDGER.tick()                         # 前後の品が出そろった取引をまとめる・20秒に1回まで保存
                except Exception as e:
                    print("[家計簿] まとめられませんでした:", repr(e))
            # 変化があったら少しまとめてから送る(ログイン直後の連続更新を1回に)
            if dirty_since and time.time() - dirty_since > 8 and time.time() - last_up > 15:
                with lock:
                    payload = build_payload(core)
                r = upload(cfg, payload)
                if r is not False:
                    dirty_since = None
                    last_up = time.time()
                    if r:
                        print(time.strftime("%H:%M"), "ウェブ更新 ({}キャラ)".format(len(payload["chars"])))
                else:
                    last_up = time.time()  # 失敗したら15秒おいて再挑戦
        except Exception as e:      # 1回のエラーでこの見張り役(保存・画面への送信)が止まると、以後なにも保存されなくなる → 書き残して続ける
            _loop_err(e)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as e:     # トレイ版で黙って落ちないように
        import traceback
        print(traceback.format_exc())
        if GUI:
            import tray
            tray.message("エラーで止まりました。動作ログ.txt を Claude に見せてね。\n\n{}".format(e), kind="error")
        else:
            raise
