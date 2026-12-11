# -*- coding: utf-8 -*-
"""
記録のファイルを「読めなかったから空で作り直して上書き」しないための部品(OneDrive・Google Drive などの同期フォルダの中で動かすとき用)。

  2026-12-11 の調べ: 利用者は exe と記録を「ユーザーフォルダ\\OneDrive\\デスクトップ\\Fox_MD_Tracker」に置いていた。
  前の版は記録(md_state.json・char_state.json・サーバー.json・被ダメ記録.json・家計簿.json など)が読めないと
  「新しく作ります」で空から始め、次の保存で元のファイルを上書きしていた。空から始めると、サーバーの対応(どの IP が同じワールドか)も
  消えるので、キャラが「名前」だけ・別の IP で記録され直す(分裂)。

  読めない理由ごとの対処(read_json)。どれでも、元の中身を上書きで消すことはしない:
    ① ファイルが無い(missing)
        → 新しく始める。ただし保存の途中で止まって「.tmp」だけ残っていて、それが読めるならそれを使う。
          (保存は .tmp に書いてから os.replace で置きかえる = 置きかえは一瞬で終わるので、本物が途中で消えることはふつう無い)
    ② ほかのプロセスが開いていて開けない(locked: Windows のエラー 32 共有違反・33 ロック違反・5 アクセス拒否)
        → 少し待つ(0.25 → 0.5 → 1 → 2 → 4 秒。合計 8 秒ほど)。OneDrive のアップロード・ウイルス対策の検査は短く、
          このツール自身の保存は置きかえの一瞬しかつかまない。中身は無事なので、よけない・戻さない。
          待っても開けなければ、この起動の間はそのファイルを書かない(blocked)。
    ③ OneDrive の「クラウドのみ」で中身がこの PC に無い(cloud)
        → ファイルを開くと Windows(クラウドファイルの仕組み)が OneDrive に取り寄せを頼み、届くまで開く処理そのものが待つ。
          だから「待って読み直す」は要らない。開けなかったときのエラーで分ける:
            362 OneDrive が動いていない・404 OneDrive が途中で終わった・388 ネットにつながらない・386 サインインが要る・395 拒否
              → 待っても直らない(利用者が OneDrive を起動する・ネットにつなぐ必要がある)→ すぐ blocked
            387 資源不足・389 失敗・393 中止・398 取り消し → 一時的なことがあるので 3 秒あけて2回まで取り直す → だめなら blocked
          クラウドの中身は無事なので、よけない・戻さない・新しく作らない(新しく作ると、同期で衝突コピーができる)。
          あわせて md_tracker が記録のフォルダに「常にこのデバイスに保持」(pin_local)を付け、クラウドのみにならないようにする。
    ④ 中身が壊れている(corrupt: JSON として読めない・0 バイト・NUL ばかり。停電・強制終了・同期の取り違えで起きる)
        → 待っても直らない(同じ中身を読むだけ)。ただし、置きかえではなく直接書くファイル(accounts.json)を別のプロセスが
          書いている最中のこともあるので、0.5 秒あけて1回だけ読み直す。
          → 既存のバックアップから戻す: 「.tmp」(保存の途中のもの)・「記録のバックアップ」(読めた起動で 12 時間に1回とる)・
            「同期前のバックアップ」(記録の取り込みの前にとる)のうち、読めて一番新しいもの。壊れたファイルは「読めなかった記録」へよける。
          → バックアップが無ければ、壊れたファイルをよけてから新しく始める(aside)。よけられなければ blocked。
    blocked のファイルは、その起動の間 md_tracker の保存(_replace)・家計簿の保存が書かない。

    find_copies: 衝突コピーと「読めなかった記録」を探す(歯車の「修復」がまとめる)。
"""
import glob
import json
import os
import re
import shutil
import time

ASIDE_DIR = "読めなかった記録"
MERGED_DIR = "まとめ済みの写し"
BACKUP_DIR = "記録のバックアップ"
BACKUP_EVERY = 12 * 3600
BLOCKED = set()          # この起動の間は書かないファイル
ATTR_OFFLINE = 0x1000
ATTR_RECALL_ON_OPEN = 0x40000
ATTR_PINNED = 0x80000
ATTR_UNPINNED = 0x100000
ATTR_RECALL_ON_DATA_ACCESS = 0x400000      # OneDrive の「クラウドのみ」(中身はクラウドにだけある)
LOCK_ERRORS = (32, 33, 5)
LOCK_WAITS = (0.25, 0.5, 1, 2, 4)
CLOUD_NEEDS_USER = {362: "OneDrive が動いていません", 404: "OneDrive が途中で終わりました", 388: "ネットにつながっていません",
                    386: "OneDrive のサインインが要ります", 395: "OneDrive に断られました"}
CLOUD_RETRY = {387: "PC の資源が足りません", 389: "取り寄せに失敗しました", 393: "取り寄せが中止されました", 398: "取り寄せが取り消されました"}
CLOUD_WAIT = 3
CLOUD_RETRIES = 2


def _winerr(e):
    return getattr(e, "winerror", None)


def _parse(raw):
    """バイト列 → JSON。0 バイト・NUL ばかりも壊れているとみなす(ValueError)。"""
    if not raw.strip(b"\x00 \r\n\t"):
        raise ValueError("中身が空です({} バイト)".format(len(raw)))
    return json.loads(raw.decode("utf-8-sig"))


def _read(path, opener):
    with opener(path, "rb") as f:
        return _parse(f.read())


def read_json(path, log=print, restore=True, backup=True, opener=open, sleep=time.sleep):
    """(中身, 状態)。状態は "missing"・"ok"・"restored"(バックアップから戻した)・"aside"(壊れていて、よけて新しく始める)・
    "blocked"(開けない。この起動の間は書かない)。restore=False(衝突コピーを読むとき)は、よけも戻しもせず "corrupt" を返す。"""
    name = os.path.basename(path)
    if not os.path.exists(path):
        tmp = path + ".tmp"
        if restore and os.path.exists(tmp):
            try:
                d = _read(tmp, opener)
                os.replace(tmp, path)
                log("[記録] {} が無く、保存の途中の {}.tmp が残っていたので、それを使います".format(name, name))
                return d, "restored"
            except (OSError, ValueError):
                pass
        return None, "missing"
    cloud_tries = 0
    lock_i = 0
    reread = False
    while True:
        try:
            d = _read(path, opener)
            if backup:
                keep_backup(path)
            return d, "ok"
        except FileNotFoundError:
            return None, "missing"
        except ValueError as e:
            if not reread:                        # ④ 直接書いているファイルの書きかけかもしれないので1回だけ
                reread = True
                sleep(0.5)
                continue
            if not restore:
                return None, "corrupt"
            return _recover(path, e, log, opener)
        except OSError as e:
            w = _winerr(e)
            if not restore:                       # 写し(衝突コピーなど)を読むとき: 待たない・書かない印も付けない(修復で何秒も止めない)
                return None, "unreadable"
            if w in CLOUD_NEEDS_USER:             # ③ 待っても直らない
                return _block(path, log, "OneDrive のクラウドにだけある記録を取り寄せられません({}・エラー {})。"
                              "OneDrive を起動し、ネットにつないでから、ツールを起動し直してください".format(CLOUD_NEEDS_USER[w], w))
            if w in CLOUD_RETRY or (w not in LOCK_ERRORS and is_cloud_only(path)):
                if cloud_tries < CLOUD_RETRIES:
                    cloud_tries += 1
                    sleep(CLOUD_WAIT)
                    continue
                return _block(path, log, "OneDrive のクラウドにだけある記録を取り寄せられません({}・エラー {})".format(
                    CLOUD_RETRY.get(w, repr(e)), w))
            if lock_i < len(LOCK_WAITS):           # ② ほかのプロセスが開いている(とその他の読めない理由)→ 少し待つ
                sleep(LOCK_WAITS[lock_i])
                lock_i += 1
                continue
            return _block(path, log, "ほかのプログラム(OneDrive の同期・ウイルス対策など)が開いたままで読めません({!r})".format(e))


def _block(path, log, why):
    BLOCKED.add(os.path.abspath(path))
    name = os.path.basename(path)
    log("[記録] {}: {} → 元の記録を守るため、この起動の間は {} を書きません(中身は消していません)".format(name, why, name))
    return None, "blocked"


def _aside_path(path, root=None):
    root = root or os.path.join(os.path.dirname(path), ASIDE_DIR)
    os.makedirs(root, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(path))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dst, n = os.path.join(root, "{}_{}{}".format(stem, stamp, ext)), 1
    while os.path.exists(dst):
        dst = os.path.join(root, "{}_{}_{}{}".format(stem, stamp, n, ext))
        n += 1
    return dst


def backups_of(path):
    """path のバックアップの候補(新しい順): .tmp・記録のバックアップ・同期前のバックアップ"""
    folder, name = os.path.dirname(path), os.path.basename(path)
    cands = [path + ".tmp", os.path.join(folder, BACKUP_DIR, name)]
    cands += glob.glob(os.path.join(glob.escape(os.path.join(folder, "同期前のバックアップ")), "*", glob.escape(name)))
    out = []
    for c in cands:
        try:
            out.append((os.path.getmtime(c), c))
        except OSError:
            pass
    return [c for _, c in sorted(out, reverse=True)]


def _recover(path, err, log, opener):
    """④ 壊れている: 読めるバックアップのうち一番新しいものを元の場所に戻す。壊れたファイルはよける。無ければよけて新しく。"""
    name = os.path.basename(path)
    good = None
    for c in backups_of(path):
        try:
            d = _read(c, opener)
            when = time.strftime("%m/%d %H:%M", time.localtime(os.path.getmtime(c)))
            good = (c, d, when)
            break
        except (OSError, ValueError):
            continue
    try:
        dst = _aside_path(path)
        os.replace(path, dst)
    except OSError as e2:
        return _block(path, log, "中身が壊れていて({!r})、よけることもできません({!r})".format(err, e2))
    rel = os.path.relpath(dst, os.path.dirname(path))
    if good:
        c, d, when = good
        try:
            shutil.copy2(c, path) if not c.endswith(".tmp") else os.replace(c, path)
        except OSError as e3:
            return _block(path, log, "中身が壊れていて、バックアップを戻せません({!r})".format(e3))
        log("[記録] {} の中身が壊れていました({!r})。壊れたものは「{}」へよけ、バックアップ {}({}) から戻しました".format(
            name, err, rel, os.path.relpath(c, os.path.dirname(path)), when))
        return d, "restored"
    log("[記録] {} の中身が壊れていて({!r})、使えるバックアップもありません。壊れたものは「{}」へよけて、新しく始めます".format(name, err, rel))
    return None, "aside"


def keep_backup(path, every=BACKUP_EVERY):
    """読めたファイルを「記録のバックアップ」に写す(12 時間に1回。1ファイルにつき1つ)。失敗しても何もしない。"""
    try:
        dst = os.path.join(os.path.dirname(path), BACKUP_DIR, os.path.basename(path))
        if os.path.exists(dst) and time.time() - os.path.getmtime(dst) < every:
            return
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + ".tmp"
        shutil.copyfile(path, tmp)
        os.replace(tmp, dst)          # バックアップの書きかけを残さない
    except OSError:
        pass


def pin_local(paths):
    """OneDrive の「常にこのデバイスに保持」(PINNED)を付ける(クラウドのみにならないように)。Windows 以外・失敗は何もしない。付けた数を返す。"""
    if os.name != "nt":
        return 0
    try:
        import ctypes
        k = ctypes.windll.kernel32
    except Exception:
        return 0
    n = 0
    for p in paths:
        try:
            a = k.GetFileAttributesW(str(p))
            if a == 0xFFFFFFFF or (a & ATTR_PINNED and not a & ATTR_UNPINNED):
                continue
            if k.SetFileAttributesW(str(p), (a | ATTR_PINNED) & ~ATTR_UNPINNED & 0xFFFFFFFF):
                n += 1
        except Exception:
            pass
    return n


def blocked(path):
    return os.path.abspath(path) in BLOCKED


def is_cloud_only(path):
    """OneDrive などの「クラウドのみ」(中身がこの PC に無い)か。調べられなければ False。"""
    try:
        a = getattr(os.stat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(a & (ATTR_OFFLINE | ATTR_RECALL_ON_OPEN | ATTR_RECALL_ON_DATA_ACCESS))


def onedrive_root(path, env=None):
    """path が OneDrive の中なら、その OneDrive のフォルダ。違えば ""。"""
    env = os.environ if env is None else env
    p = os.path.normcase(os.path.abspath(path))
    for k in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        r = env.get(k)
        if r:
            r2 = os.path.normcase(os.path.abspath(r))
            if p == r2 or p.startswith(r2.rstrip("\\/") + os.sep):
                return r
    raw = os.path.abspath(path).replace("/", "\\").split("\\")
    for i, s in enumerate(raw):             # 環境変数が無くても、フォルダ名で(OneDrive・OneDrive - 会社名)
        sl = s.lower()
        if sl == "onedrive" or sl.startswith("onedrive - "):
            return "\\".join(raw[:i + 1])
    return ""


def find_copies(folder, names):
    """記録のファイル(names)の写しを探す: [(元の名前, 写しのパス)]。
    ① 衝突コピー: 同じフォルダの「md_state-PC名.json」「md_state-PC名-2.json」「md_state (1).json」など
    ② 「読めなかった記録」フォルダの「md_state_日時.json」(read_json がよけたもの)"""
    out = []
    try:
        here = os.listdir(folder)
    except OSError:
        here = []
    aside = os.path.join(folder, ASIDE_DIR)
    try:
        side = os.listdir(aside)
    except OSError:
        side = []
    for name in names:
        stem, ext = os.path.splitext(name)
        pat = re.compile(r"^" + re.escape(stem) + r"(?:-[^\\/]+| ?\(\d+\)| - [^\\/]+)" + re.escape(ext) + r"$", re.I)
        for f in sorted(here):
            if f != name and pat.match(f):
                out.append((name, os.path.join(folder, f)))
        pat2 = re.compile(r"^" + re.escape(stem) + r"_\d{8}_\d{6}(?:_\d+)?" + re.escape(ext) + r"$", re.I)
        for f in sorted(side):
            if pat2.match(f):
                out.append((name, os.path.join(aside, f)))
    return out


def put_away(path, folder, sub=""):
    """まとめ終わった写しを「まとめ済みの写し」(sub があればその中のフォルダ)へ移す(消さない)。移した先を返す。"""
    root = os.path.join(folder, MERGED_DIR, sub) if sub else os.path.join(folder, MERGED_DIR)
    os.makedirs(root, exist_ok=True)
    dst = os.path.join(root, os.path.basename(path))
    n = 1
    while os.path.exists(dst):
        stem, ext = os.path.splitext(os.path.basename(path))
        dst = os.path.join(root, "{}_{}{}".format(stem, n, ext))
        n += 1
    os.replace(path, dst)
    return dst
