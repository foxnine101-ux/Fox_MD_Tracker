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

  2026-12-12: 記録だけでなく、トラッカーが保存する全部(家計簿・相場・設定・利用キー・MD マップ DB・道のり記録など)を同じ考え方で守る。
    validate: 中身の形(辞書か・必要な項目があるか)も調べ、形が違えば「壊れている」と同じに扱う(read_json・バックアップの選び方の両方)
    STATE: 起動のとき各ファイルがどう読めたか(ok・restored・missing・aside・blocked)。修復が「メモリの中身が正か」を決めるのに使う
    write_text: 書く前に blocked を見る・.tmp に書いて fsync してから置きかえる(停電で半端なファイルを残さない)
    keep_backup: 読めて形も正しいものだけバックアップする。1つ前の世代(.prev)も残す(空の記録で良いバックアップを潰さない)
    SQLite(MD マップ DB): sqlite_check(整合性チェック)・sqlite_backup(動いたままの安全なバックアップ)・sqlite_recover(壊れたら
      一番新しい読めるバックアップから戻す→無ければ読める分だけ救出→それも無ければ新しく)
    jsonl_check/jsonl_fix: 1行1記録のファイル(道のり記録)の壊れた行(停電で途中までの行など)を見つける・除く(元はよけておく)
"""
import glob
import json
import os
import re
import shutil
import sqlite3
import time

ASIDE_DIR = "読めなかった記録"
MERGED_DIR = "まとめ済みの写し"
BACKUP_DIR = "記録のバックアップ"
BACKUP_EVERY = 12 * 3600
BLOCKED = set()          # この起動の間は書かないファイル
STATE = {}               # 絶対パス -> 最後の read_json(restore=True) の結果の状態
PREV_SUFFIX = ".prev"    # バックアップの1つ前の世代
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


def _parse(raw, validate=None):
    """バイト列 → JSON。0 バイト・NUL ばかりも壊れているとみなす(ValueError)。validate(d) が False か例外なら、形が違う = 壊れている(ValueError)。"""
    if not raw.strip(b"\x00 \r\n\t"):
        raise ValueError("中身が空です({} バイト)".format(len(raw)))
    d = json.loads(raw.decode("utf-8-sig"))
    if validate is not None:
        try:
            good = validate(d)
        except Exception as e:
            raise ValueError("中身の形が違います({!r})".format(e))
        if good is False:
            raise ValueError("中身の形が違います")
    return d


def _read(path, opener, validate=None):
    with opener(path, "rb") as f:
        return _parse(f.read(), validate)


def read_json(path, log=print, restore=True, backup=True, opener=open, sleep=time.sleep, validate=None):
    """(中身, 状態)。restore=True のときは、結果の状態を STATE に覚える(修復が使う)。"""
    d, st = _read_json(path, log, restore, backup, opener, sleep, validate)
    if restore:
        STATE[os.path.abspath(path)] = st
    return d, st


def _read_json(path, log, restore, backup, opener, sleep, validate):
    """(中身, 状態)。状態は "missing"・"ok"・"restored"(バックアップから戻した)・"aside"(壊れていて、よけて新しく始める)・
    "blocked"(開けない。この起動の間は書かない)。restore=False(衝突コピーを読むとき)は、よけも戻しもせず "corrupt" を返す。
    validate=形を調べる関数(中身 → False か例外なら壊れている扱い。バックアップを選ぶときも同じ)。"""
    name = os.path.basename(path)
    if not os.path.exists(path):
        tmp = path + ".tmp"
        if restore and os.path.exists(tmp):
            try:
                d = _read(tmp, opener, validate)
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
            d = _read(path, opener, validate)
            if backup:
                keep_backup(path, validate=validate)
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
            return _recover(path, e, log, opener, validate)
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
    cands = [path + ".tmp", os.path.join(folder, BACKUP_DIR, name), os.path.join(folder, BACKUP_DIR, name + PREV_SUFFIX)]
    cands += glob.glob(os.path.join(glob.escape(os.path.join(folder, "同期前のバックアップ")), "*", glob.escape(name)))
    out = []
    for c in cands:
        try:
            out.append((os.path.getmtime(c), c))
        except OSError:
            pass
    return [c for _, c in sorted(out, reverse=True)]


def _recover(path, err, log, opener, validate=None):
    """④ 壊れている: 読めるバックアップのうち一番新しいものを元の場所に戻す。壊れたファイルはよける。無ければよけて新しく。"""
    name = os.path.basename(path)
    good = None
    for c in backups_of(path):
        try:
            d = _read(c, opener, validate)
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


def keep_backup(path, every=BACKUP_EVERY, validate=None):
    """読めて形も正しいファイルを「記録のバックアップ」に写す(12 時間に1回。1ファイルにつき、いまの1つと1つ前の世代 .prev)。
    読めない・形が違うものは写さない(良いバックアップを壊れたもので潰さない)。失敗しても何もしない。"""
    try:
        dst = os.path.join(os.path.dirname(path), BACKUP_DIR, os.path.basename(path))
        if os.path.exists(dst) and time.time() - os.path.getmtime(dst) < every:
            return False
        if validate is not None:
            _read(path, open, validate)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + ".tmp"
        shutil.copyfile(path, tmp)
        if os.path.exists(dst):
            os.replace(dst, dst + PREV_SUFFIX)      # 1つ前の世代へ(新しい方が空に近いとき、1つ前が残る)
        os.replace(tmp, dst)          # バックアップの書きかけを残さない
        return True
    except (OSError, ValueError):
        return False


def write_text(path, text, encoding="utf-8"):
    """書く前に blocked を見る(blocked なら書かず False)。.tmp に書いて fsync してから置きかえる。Google Drive などが一瞬つかんでいたら
    少し待って2回まで試し直す。書いたら True。"""
    if blocked(path):
        return False
    tmp = path + ".tmp"
    with open(tmp, "w", encoding=encoding) as f:
        f.write(text)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    for i in range(3):
        try:
            os.replace(tmp, path)
            return True
        except PermissionError:
            if i == 2:
                raise
            time.sleep(0.2 * (i + 1))
    return True


def aside(path, root=None):
    """壊れたファイルを「読めなかった記録」へよける(消さない)。よけた先を返す。"""
    dst = _aside_path(path, root)
    os.replace(path, dst)
    return dst


def unblock(path):
    BLOCKED.discard(os.path.abspath(path))


def latest_backup(path, validate=None):
    """読めて形も正しい一番新しいバックアップ: (パス, 中身, 時刻) か None"""
    for c in backups_of(path):
        try:
            return c, _read(c, open, validate), os.path.getmtime(c)
        except (OSError, ValueError):
            continue
    return None


# ---------------- SQLite(MD マップ DB) ----------------
def _sqlite_ro(path):
    uri = "file:" + path.replace("\\", "/").replace("?", "%3f").replace("#", "%23") + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=5)


def sqlite_check(path):
    """整合性チェック(PRAGMA integrity_check)。(True, "") か (False, 理由)。開けない・SQLite のファイルでない・壊れている → False。
    無いファイルは (True, "")(まだ作られていない)。"""
    if not os.path.exists(path):
        return True, ""
    if os.path.exists(path + "-journal") or os.path.exists(path + "-wal"):
        # 前回の書き込みの途中で止まった「書きかけ」(hot journal)は、読み取り専用では取り消せない。普通に開いて SQLite に片づけさせてから調べる
        # (これを飛ばすと、壊れていない DB を「壊れている」と見て、古いバックアップに戻してしまう)
        try:
            c0 = sqlite3.connect(path, timeout=5)
            try:
                c0.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
            finally:
                c0.close()
        except sqlite3.Error as e:
            return False, str(e)
    try:
        con = _sqlite_ro(path)
        try:
            rows = [r[0] for r in con.execute("PRAGMA integrity_check").fetchall()]
        finally:
            con.close()
    except sqlite3.Error as e:
        return False, str(e)
    if rows == ["ok"]:
        return True, ""
    return False, "; ".join(str(x) for x in rows[:3])


def sqlite_backup(path, conn=None, every=BACKUP_EVERY, force=False):
    """動いている DB を、SQLite のバックアップの仕組みで「記録のバックアップ」に写す(書き込み中でも途中の形にならない)。
    12 時間に1回・整合性が取れているときだけ。1つ前の世代(.prev)も残す。写したら True。"""
    try:
        dst = os.path.join(os.path.dirname(path), BACKUP_DIR, os.path.basename(path))
        if not force and os.path.exists(dst) and time.time() - os.path.getmtime(dst) < every:
            return False
        if not os.path.exists(path):
            return False
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + ".tmp"
        if os.path.exists(tmp):
            os.remove(tmp)
        src = conn if conn is not None else _sqlite_ro(path)
        out = sqlite3.connect(tmp)
        try:
            src.backup(out)
        finally:
            out.close()
            if conn is None:
                src.close()
        ok, _ = sqlite_check(tmp)
        if not ok:
            os.remove(tmp)
            return False
        if os.path.exists(dst):
            os.replace(dst, dst + PREV_SUFFIX)
        os.replace(tmp, dst)
        return True
    except (OSError, sqlite3.Error):
        return False


def _sqlite_extras(path):
    return [path + x for x in ("-journal", "-wal", "-shm") if os.path.exists(path + x)]


def sqlite_salvage(src, dst):
    """壊れた DB から、読める表・行だけを新しい DB へ写す。写せた行数を返す(0 なら救出できなかった)。"""
    n = 0
    try:
        con = sqlite3.connect(src, timeout=5)
        out = sqlite3.connect(dst)
    except sqlite3.Error:
        return 0
    try:
        try:
            objs = con.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall()
        except sqlite3.Error:
            return 0
        for typ, name, sql in objs:
            if typ == "table":
                try:
                    out.execute(sql)
                except sqlite3.Error:
                    continue
                try:
                    cur = con.execute('SELECT * FROM "{}"'.format(name.replace('"', '""')))
                    cols = len(cur.description)
                    ins = 'INSERT OR IGNORE INTO "{}" VALUES({})'.format(name.replace('"', '""'), ",".join("?" * cols))
                    while True:
                        try:
                            row = cur.fetchone()
                        except sqlite3.Error:
                            break              # ここから先は読めない(読めた分だけ)
                        if row is None:
                            break
                        out.execute(ins, row)
                        n += 1
                except sqlite3.Error:
                    pass
        for typ, name, sql in objs:
            if typ in ("index", "trigger", "view"):
                try:
                    out.execute(sql)
                except sqlite3.Error:
                    pass
        out.commit()
    finally:
        con.close()
        out.close()
    return n


def sqlite_recover(path, log=print):
    """整合性が取れなくなった DB を直す(開いている接続は呼ぶ側が先に閉じる)。壊れた DB は「読めなかった記録」へよける(消さない)。
    ① 整合性が取れる一番新しいバックアップから戻す ② 無ければ、読める分だけ救出して新しく作る ③ それも無ければ空から。
    戻り値: ("restored", バックアップの名前, 時刻) / ("salvaged", 行数) / ("aside",) / ("blocked", 理由)"""
    folder, name = os.path.dirname(path), os.path.basename(path)
    cands = []
    for c in (os.path.join(folder, BACKUP_DIR, name), os.path.join(folder, BACKUP_DIR, name + PREV_SUFFIX)):
        try:
            cands.append((os.path.getmtime(c), c))
        except OSError:
            pass
    try:
        dst = _aside_path(path)
        os.replace(path, dst)
        for x in _sqlite_extras(path):
            os.replace(x, dst + x[len(path):])
    except OSError as e:
        BLOCKED.add(os.path.abspath(path))
        return ("blocked", "壊れた DB をよけられません({!r})".format(e))
    for mt, c in sorted(cands, reverse=True):
        if sqlite_check(c)[0]:
            try:
                shutil.copy2(c, path)
            except OSError as e:
                BLOCKED.add(os.path.abspath(path))
                return ("blocked", "バックアップを戻せません({!r})".format(e))
            log("[記録] {} が壊れていました。壊れたものは「{}」へよけ、バックアップ {} から戻しました".format(name, ASIDE_DIR, os.path.basename(c)))
            return ("restored", os.path.basename(c), mt)
    tmp = path + ".salvage"
    n = sqlite_salvage(dst, tmp)
    if n > 0:
        try:
            os.replace(tmp, path)
            log("[記録] {} が壊れていて使えるバックアップも無いので、読めた {} 行だけを新しい DB に写しました(壊れたものは「{}」にあります)".format(name, n, ASIDE_DIR))
            return ("salvaged", n)
        except OSError:
            pass
    try:
        os.remove(tmp)
    except OSError:
        pass
    log("[記録] {} が壊れていて、バックアップも救出もできません。壊れたものは「{}」へよけて、新しく始めます".format(name, ASIDE_DIR))
    return ("aside",)


# ---------------- 1行1記録のファイル(道のり記録 *.jsonl) ----------------
def jsonl_check(path):
    """(行数, 壊れた行の番号(1 から)の一覧)。読めなければ OSError。空行は数えない。"""
    n, bad = 0, []
    with open(path, "rb") as f:
        for i, line in enumerate(f, 1):
            if not line.strip(b"\x00 \r\n\t"):
                if line.strip(b" \r\n\t"):
                    bad.append(i)          # NUL ばかりの行
                continue
            n += 1
            try:
                json.loads(line.decode("utf-8"))
            except ValueError:
                bad.append(i)
    return n, bad


def jsonl_fix(path):
    """壊れた行を除いて書き直す。元のファイルは「読めなかった記録」へよける(消さない)。(残した行数, 除いた行数, よけた先)。
    呼ぶ側が、そのファイルを開いたままにしていないこと(Windows では開いたままだと置きかえられない)。"""
    keep, dropped = [], 0
    with open(path, "rb") as f:
        for line in f:
            if not line.strip(b"\x00 \r\n\t"):
                if line.strip(b" \r\n\t"):
                    dropped += 1
                continue
            try:
                json.loads(line.decode("utf-8"))
                keep.append(line if line.endswith(b"\n") else line + b"\n")
            except ValueError:
                dropped += 1
    if not dropped:
        return len(keep), 0, ""
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(b"".join(keep))
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    dst = _aside_path(path, os.path.join(os.path.dirname(path), ASIDE_DIR))
    os.replace(path, dst)
    os.replace(tmp, path)
    return len(keep), dropped, dst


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
