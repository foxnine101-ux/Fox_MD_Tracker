# -*- coding: utf-8 -*-
"""
歯車の「修復」の中心: トラッカーが保存・読み込みしている機能ごとに、データを点検して直し、結果を返す。

  結果は機能ごとに3つのどれか:
    ok     = 問題なし
    fixed  = 直した(何をしたかを items に書く)
    failed = 直せない(理由を items に書く。元の中身はどの場合も消さない)
  下見(fix=False)では、直すべきものが「todo」(これから直す)になり、何も書きかえない。

  どのファイルも同じ考え方で守る(store_guard.py が部品):
    ・読めない理由ごとの対処(無い / ほかが開いている / OneDrive のクラウドのみ / 壊れている)
    ・読めて形も正しいものだけバックアップ(12時間ごと・1つ前の世代も残す)
    ・壊れたら一番新しい読めるバックアップから戻す(壊れた元は「読めなかった記録」へよける。上書きで消さない)
    ・SQLite は整合性チェックもする(MD マップ DB)
  メモリの中に正しい記録を持っているとき(起動で読めたファイルが、あとで壊れたとき)は、バックアップより新しいので、メモリから書き直す。
  起動で読めなかった(blocked)ファイルを再び書けるようにするのは、その中身をメモリへ取り込めたときだけ
  (取り込まずに書くと、空の記録で本物を上書きしてしまうため)。

  Spec = 点検する1つのファイル(JSON・SQLite・道のり記録のフォルダ)・Feature = 画面に出す機能1つ(Spec をいくつか持つ)。
  Spec の hooks(どれも無くてよい):
    resave()        メモリの中身でファイルを書き直す(メモリが正しいとき)
    reload()        ファイルを読み直してメモリに入れる(Market.load など。メモリは読めていなかったときの空)
    merge_in(d)     ファイルの中身 d を、いまのメモリへ足す(家計簿以外の記録。同じ中身を何度足しても増えない)
    stateless=True  メモリに持たず、使うたびにファイルを読む(読めるようになれば、書き込みを再開するだけでよい)
    regenerable=True 壊れていて戻せなくても、作り直せるもの(キャッシュ・窓の位置など)→ 作り直しで「直した」とする
"""
import glob
import os
import shutil
import time

import store_guard

OK, FIXED, FAILED, TODO = "ok", "fixed", "failed", "todo"
quiet = lambda *a: None


class Spec(object):
    def __init__(self, path, kind="json", label="", validate=None, regenerable=False, stateless=False,
                 resave=None, reload=None, merge_in=None, flush=None, close=None, reopen=None, backup=None, release=None, encoding_note=""):
        self.path, self.kind = path, kind
        self.label = label or os.path.basename(path)
        self.validate, self.regenerable, self.stateless = validate, regenerable, stateless
        self.resave, self.reload, self.merge_in = resave, reload, merge_in
        self.flush, self.close, self.reopen, self.backup, self.release = flush, close, reopen, backup, release


class Feature(object):
    def __init__(self, fid, label, specs=None, custom=None):
        self.id, self.label = fid, label
        self.specs = specs or []
        self.custom = custom          # custom(fix) -> [(status, text), ...]  ファイルでは調べられないもの(自動起動・置き場所など)


def _when(t):
    return time.strftime("%m/%d %H:%M", time.localtime(t))


def _item(label, status, text):
    return {"name": label, "status": status, "text": text}


def _cut(logs):
    """store_guard のログ(「[記録] 〜」)から、画面に出す理由の文だけ取り出す"""
    for s in reversed(logs):
        s = str(s)
        if "→" in s:
            return s.split("]", 1)[-1].split("→", 1)[0].strip().split(": ", 1)[-1]
        return s.split("]", 1)[-1].strip()
    return ""


def _copy_back(src, path):
    if src.endswith(".tmp"):
        os.replace(src, path)
    else:
        shutil.copy2(src, path)


def check_json(sp, fix=True):
    """JSON のファイル1つ。(状態, 文) を返す"""
    path = sp.path
    ap = os.path.abspath(path)
    st0 = store_guard.STATE.get(ap)
    was_blocked = store_guard.blocked(path)
    authoritative = st0 in ("ok", "restored") and not was_blocked and sp.resave is not None
    probe, ps = store_guard.read_json(path, log=quiet, restore=False, backup=False, validate=sp.validate)

    def resume(d):
        """起動で読めなかったファイルが読めるようになった: 中身をメモリへ取り込んでから、書き込みを再開する"""
        if sp.reload is not None:
            sp.reload()
        elif sp.merge_in is not None:
            sp.merge_in(d)
        elif not sp.stateless:
            return False
        store_guard.unblock(path)
        if sp.merge_in is not None and sp.resave is not None:
            sp.resave()
        return True

    if ps == "unreadable":
        if not fix:
            return TODO, "いま開けません(ほかのプログラムが開いている・OneDrive のクラウドのみ・権限など)。直すを押すと、待って開き直します"
        logs = []
        d, st = store_guard.read_json(path, log=logs.append, restore=True, backup=False, validate=sp.validate)
        if st == "blocked":
            return FAILED, "開けません: {}。中身は消していません。原因が片づいてから(OneDrive の同期が終わってから)、もう一度押してください".format(_cut(logs))
        probe, ps = d, st
        if st == "restored":
            return FIXED, "壊れていたのでバックアップから戻しました(壊れたものは「{}」へよけました)".format(store_guard.ASIDE_DIR)
        if st == "aside":
            if sp.regenerable:
                return FIXED, "中身が壊れていたので、壊れたものは「{}」へよけ、作り直します(取り直せるデータです)".format(store_guard.ASIDE_DIR)
            return FAILED, "中身が壊れていて、使えるバックアップが無いので、元に戻せません。壊れたものは「{}」にとってあります(新しく始めます)".format(store_guard.ASIDE_DIR)
    if ps == "ok":
        if was_blocked:
            if not fix:
                return TODO, "起動のとき読めなかったファイルが、いまは読めます。中身をメモリへ取り込んで、書き込みを再開します"
            if resume(probe):
                return FIXED, "起動のとき読めなかったファイルが読めるようになったので、中身を取り込んで書き込みを再開しました"
            return FAILED, "起動のとき読めなかったファイルです(いまは読めます)。空の記録で上書きしないよう、ツールを起動し直すまで書きません"
        if fix:
            store_guard.keep_backup(path, validate=sp.validate)
        return OK, "問題なし"
    if ps == "missing":
        found = store_guard.latest_backup(path, sp.validate)
        if found is None:
            return OK, "まだありません(使い始めると作られます)"
        src, d, mt = found
        if not fix:
            return TODO, "ファイルが消えています。バックアップ({})から戻します".format(_when(mt))
        if authoritative:
            sp.resave()
            return FIXED, "ファイルが消えていたので、いまの記録から書き直しました"
        _copy_back(src, path)
        store_guard.STATE[ap] = "restored"
        if sp.reload is not None:
            sp.reload()
        elif sp.merge_in is not None:
            sp.merge_in(d)
            if sp.resave is not None:
                sp.resave()
        return FIXED, "ファイルが消えていたので、バックアップ({})から戻しました".format(_when(mt))
    if ps == "corrupt":
        if not fix:
            if authoritative:
                return TODO, "中身が壊れています。壊れたものは「{}」へよけて、いまの記録から書き直します".format(store_guard.ASIDE_DIR)
            found = store_guard.latest_backup(path, sp.validate)
            return TODO, ("中身が壊れています。バックアップ({})から戻します".format(_when(found[2])) if found
                          else "中身が壊れています(使えるバックアップが無く、戻せません)")
        if authoritative:
            dst = store_guard.aside(path)
            sp.resave()
            store_guard.STATE[ap] = "ok"
            return FIXED, "中身が壊れていたので、壊れたものは「{}」へよけ、いまの記録から書き直しました".format(os.path.relpath(dst, os.path.dirname(path)))
        logs = []
        d, st = store_guard.read_json(path, log=logs.append, restore=True, backup=False, validate=sp.validate)
        if st == "restored":
            if sp.reload is not None:
                sp.reload()
            elif sp.merge_in is not None:
                sp.merge_in(d)
                if sp.resave is not None:
                    sp.resave()
            if was_blocked:
                store_guard.unblock(path)
            return FIXED, "中身が壊れていたので、壊れたものは「{}」へよけ、バックアップから戻しました".format(store_guard.ASIDE_DIR)
        if st == "aside":
            if sp.regenerable:
                return FIXED, "中身が壊れていたので、壊れたものは「{}」へよけ、作り直します(取り直せるデータです)".format(store_guard.ASIDE_DIR)
            return FAILED, "中身が壊れていて、使えるバックアップが無いので、元に戻せません。壊れたものは「{}」にとってあります(新しく始めます)".format(store_guard.ASIDE_DIR)
        return FAILED, "中身が壊れていて直せません: {}".format(_cut(logs) or st)
    return FAILED, "調べられませんでした({})".format(ps)


def check_sqlite(sp, fix=True):
    path = sp.path
    if sp.flush is not None:
        try:
            sp.flush()
        except Exception:
            pass
    ok, why = store_guard.sqlite_check(path)
    if ok:
        if fix:
            try:
                (sp.backup or (lambda: store_guard.sqlite_backup(path)))()
            except Exception:
                pass
        return OK, "問題なし(整合性チェック済み)" if os.path.exists(path) else "まだありません(使い始めると作られます)"
    if not fix:
        return TODO, "整合性チェックに通りません({})。バックアップから戻します".format(why[:80])
    if sp.close is not None:
        sp.close()
    r = store_guard.sqlite_recover(path, log=quiet)
    if sp.reopen is not None:
        sp.reopen()
    if r[0] == "restored":
        return FIXED, "壊れていた({})ので、壊れたものは「{}」へよけ、バックアップ({})から戻しました".format(why[:60], store_guard.ASIDE_DIR, _when(r[2]))
    if r[0] == "salvaged":
        return FIXED, "壊れていて使えるバックアップも無いので、読めた {} 行だけを新しい DB に写しました(残りは失われました。壊れたものは「{}」にあります)".format(r[1], store_guard.ASIDE_DIR)
    if r[0] == "aside":
        return FAILED, "壊れていて({})、使えるバックアップも救出できる行も無いので、元に戻せません。壊れたものは「{}」にとってあります(新しく始めます)".format(why[:60], store_guard.ASIDE_DIR)
    return FAILED, "壊れていて直せません: {}".format(r[1] if len(r) > 1 else "")


def check_jsonl_dir(sp, fix=True):
    """道のり記録のような「1行1記録」のファイルが入ったフォルダ。壊れた行(停電などで途中までの行)を除く。"""
    folder = sp.path
    files = sorted(glob.glob(os.path.join(glob.escape(folder), "*.jsonl")))
    if not files:
        return OK, "まだありません(使い始めると作られます)"
    bad_files, fixed, dropped, errs = [], 0, 0, []
    released = False
    for f in files:
        try:
            n, bad = store_guard.jsonl_check(f)
        except OSError as e:
            errs.append("{}: 読めません({})".format(os.path.basename(f), e))
            continue
        if not bad:
            continue
        bad_files.append((f, len(bad)))
        if fix:
            if sp.release is not None and not released:
                sp.release()
                released = True
            try:
                _, d, _dst = store_guard.jsonl_fix(f)
                fixed += 1
                dropped += d
            except OSError as e:
                errs.append("{}: 直せません({})".format(os.path.basename(f), e))
    if errs:
        return FAILED, "; ".join(errs[:3]) + (" ほか" if len(errs) > 3 else "")
    if not bad_files:
        return OK, "問題なし({} 日分の記録の全行を確認)".format(len(files))
    if not fix:
        return TODO, "壊れた行があります({} ファイル・{} 行)。除いて書き直します(元のファイルは「{}」へよけます)".format(
            len(bad_files), sum(n for _, n in bad_files), store_guard.ASIDE_DIR)
    return FIXED, "壊れた行 {} 行を除きました({} ファイル。元のファイルは「道のり記録\\{}」へよけてあります)".format(dropped, fixed, store_guard.ASIDE_DIR)


def run_feature(ft, fix=True):
    items = []
    for sp in ft.specs:
        try:
            if sp.kind == "sqlite":
                st, tx = check_sqlite(sp, fix)
            elif sp.kind == "jsonl-dir":
                st, tx = check_jsonl_dir(sp, fix)
            else:
                st, tx = check_json(sp, fix)
        except Exception as e:
            st, tx = FAILED, "調べている途中で失敗しました: {!r}".format(e)
        items.append(_item(sp.label, st, tx))
    if ft.custom is not None:
        try:
            for st, label, tx in ft.custom(fix):
                items.append(_item(label, st, tx))
        except Exception as e:
            items.append(_item(ft.label, FAILED, "調べている途中で失敗しました: {!r}".format(e)))
    return summarize(ft.id, ft.label, items)


def summarize(fid, label, items):
    sts = [i["status"] for i in items]
    st = FAILED if FAILED in sts else TODO if TODO in sts else FIXED if FIXED in sts else OK
    reason = "; ".join("{}: {}".format(i["name"], i["text"]) for i in items if i["status"] == FAILED)
    return {"id": fid, "label": label, "status": st, "items": items, "reason": reason}


def run(features, fix=True):
    out = [run_feature(ft, fix) for ft in features]
    return {"features": out, "summary": tally(out)}


def tally(feats):
    s = {OK: 0, FIXED: 0, FAILED: 0, TODO: 0}
    for f in feats:
        s[f["status"]] = s.get(f["status"], 0) + 1
    return s


def backup_all(specs):
    """12 時間ごとのバックアップ(動かしている間も、起動のときだけにならないように)。読めて形も正しいものだけ写す。写した数を返す。"""
    n = 0
    for sp in specs:
        try:
            if sp.kind == "sqlite":
                n += 1 if (sp.backup or (lambda: store_guard.sqlite_backup(sp.path)))() else 0
            elif sp.kind == "json" and os.path.exists(sp.path):
                n += 1 if store_guard.keep_backup(sp.path, validate=sp.validate) else 0
        except Exception:
            pass
    return n
