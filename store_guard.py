# -*- coding: utf-8 -*-
"""
記録のファイルを「読めなかったから空で作り直して上書き」しないための部品(OneDrive・Google Drive などの同期フォルダの中で動かすとき用)。

  2026-12-11 の調べ: 利用者は exe と記録を「ユーザーフォルダ\\OneDrive\\デスクトップ\\Fox_MD_Tracker」に置いていた。
  前の版は記録(md_state.json・char_state.json・サーバー.json・被ダメ記録.json・家計簿.json など)が読めないと
  「新しく作ります」で空から始め、次の保存で元のファイルを上書きしていた。OneDrive では次のときに読めないことがある:
    - クラウドだけに置かれている(ファイルの中身がこの PC に無い。ネットが切れていると開けない・取り寄せに時間がかかる)
    - 同期の最中でつかまれている(書きこみ中・アップロード中)
  空から始めると、サーバーの対応(どの IP が同じワールドか)も消えるので、キャラが「名前」だけ・別の IP で記録され直す(分裂)。
  また、2台の PC で同じフォルダを使ったり、書きこみが同期とぶつかると、OneDrive は「md_state-PC名.json」のような衝突コピーを作る。
  ツールは衝突コピーを読まないので、そちらに入った記録は見えなくなる。

  → read_json: 何回か待って読み直す。それでも読めなければ、元のファイルを「読めなかった記録」フォルダへ移してから空で始める
                 (上書きで消さない。移せなければ、この起動の間はそのファイルを書かない = BLOCKED)。
    find_copies: 衝突コピーと「読めなかった記録」を探す(歯車の「修復」がまとめる)。
"""
import json
import os
import re
import time

ASIDE_DIR = "読めなかった記録"
MERGED_DIR = "まとめ済みの写し"
BLOCKED = set()          # この起動の間は書かないファイル(読めず、よけておくこともできなかったもの)
ATTR_OFFLINE = 0x1000
ATTR_RECALL_ON_OPEN = 0x40000
ATTR_RECALL_ON_DATA_ACCESS = 0x400000      # OneDrive の「クラウドのみ」(中身はクラウドにだけある)


def read_json(path, tries=5, wait=1.0, log=print, aside_root=None, sleep=time.sleep):
    """(中身, 状態)。状態は "missing"(ファイルが無い)・"ok"・"aside"(読めず、よけて空で始める)・"blocked"(読めず、よけられない → 書かない)。"""
    if not os.path.exists(path):
        return None, "missing"
    err = None
    for i in range(max(1, tries)):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f), "ok"
        except (OSError, ValueError) as e:
            err = e
            if i + 1 < tries:
                sleep(wait)
    name = os.path.basename(path)
    hint = "(OneDrive の「クラウドのみ」や同期の最中かもしれません)" if is_cloud_only(path) or onedrive_root(path) else ""
    root = aside_root or os.path.join(os.path.dirname(path), ASIDE_DIR)
    try:
        os.makedirs(root, exist_ok=True)
        stem, ext = os.path.splitext(name)
        dst = os.path.join(root, "{}_{}{}".format(stem, time.strftime("%Y%m%d_%H%M%S"), ext))
        n = 1
        while os.path.exists(dst):
            dst = os.path.join(root, "{}_{}_{}{}".format(stem, time.strftime("%Y%m%d_%H%M%S"), n, ext))
            n += 1
        os.replace(path, dst)          # 移すだけ(中身を読まなくてもできる。クラウドのみでも消えない)
        log("[記録] {} が読めませんでした{}: {!r} → 上書きで消さないよう「{}」へよけて、新しく始めます。歯車の「修復」でまとめ直せます".format(
            name, hint, err, os.path.relpath(dst, os.path.dirname(path))))
        return None, "aside"
    except OSError as e2:
        BLOCKED.add(os.path.abspath(path))
        log("[記録] {} が読めず{}、よけることもできませんでした: {!r} / {!r} → この起動の間は {} を書きません(元の記録を守るため)。"
            "ツールを終了して OneDrive の同期が終わってから起動し直してください".format(name, hint, err, e2, name))
        return None, "blocked"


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


def put_away(path, folder):
    """まとめ終わった写しを「まとめ済みの写し」へ移す(消さない)。移した先を返す。"""
    root = os.path.join(folder, MERGED_DIR)
    os.makedirs(root, exist_ok=True)
    dst = os.path.join(root, os.path.basename(path))
    n = 1
    while os.path.exists(dst):
        stem, ext = os.path.splitext(os.path.basename(path))
        dst = os.path.join(root, "{}_{}{}".format(stem, n, ext))
        n += 1
    os.replace(path, dst)
    return dst
