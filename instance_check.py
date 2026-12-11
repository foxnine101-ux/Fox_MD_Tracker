# -*- coding: utf-8 -*-
"""
「別の場所の Fox_MD_Tracker が動いていないか」「Windows 起動時の自動起動がどの exe を指しているか」を調べる(歯車の「修復」・二重起動のとき)。

  なぜ要るか(2026-12-11 の報告「キャラが分裂する・起動するとブラウザが勝手に開く・ショートカットを作って起動している」):
    - 自動起動のファイル(スタートアップの Fox_MD_Tracker.vbs)は、入れたときの exe の場所を書きこんだまま。
      exe を別のフォルダへ写して、そちらのショートカットから起動すると、Windows の起動時には「前の場所の exe」が裏で動き、
      ショートカットの方は「もう動いています」で終わって、前の場所の exe(古い版・別の記録)の画面が出る。
      記録はそれぞれの exe の隣にあるので、2つの場所に別々に貯まる。
    - 二重起動の防止(名前つき mutex)は同じ名前なので、別の場所の exe どうしでも片方しか動かない(どちらが動くかは起動の順)。
外に何も送らない。読むだけ(set_startup だけ書く)。
"""
import os
import re
import sys

EXE_NAME = "Fox_MD_Tracker.exe"


def startup_file():
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup", "Fox_MD_Tracker.vbs")


def read_startup(path=None):
    """自動起動のファイルが指している exe の場所。ファイルが無ければ None、読めない・形が違えば ""。"""
    path = path or startup_file()
    if not path or not os.path.exists(path):
        return None
    raw = b""
    try:
        with open(path, "rb") as f:
            raw = f.read(8192)
    except OSError:
        return ""
    text = ""
    for enc in ("utf-16", "utf-8-sig", "cp932"):
        try:
            text = raw.decode(enc)
            if "Run" in text:
                break
        except UnicodeDecodeError:
            continue
    m = re.search(r'Run\s+"""(.+?)""', text)
    return m.group(1) if m else ""


def same_path(a, b):
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def startup_status(exe=None, path=None):
    """{"on": 自動起動があるか, "target": 指している exe, "ok": いまの exe を指しているか}"""
    exe = exe or sys.executable
    t = read_startup(path)
    return {"on": t is not None, "target": t or "", "ok": t is None or same_path(t, exe)}


def other_exes(exe=None, name=EXE_NAME):
    """同じ名前で動いている、別の場所の exe の場所(重ならないように並べる)。Windows 以外・調べられないときは []。
    1つの exe でも PyInstaller は2つのプロセスになるので、場所が同じものは数えない。"""
    exe = exe or sys.executable
    out = []
    for p in _process_paths(name):
        if p and not same_path(p, exe) and not any(same_path(p, q) for q in out):
            out.append(p)
    return out


def _process_paths(name):
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes as w
    except Exception:
        return []

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD),
                    ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", w.DWORD), ("cntThreads", w.DWORD),
                    ("th32ParentProcessID", w.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", w.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.OpenProcess.restype = w.HANDLE
    snap = k.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == w.HANDLE(-1).value:
        return []
    paths = []
    try:
        e = PE()
        e.dwSize = ctypes.sizeof(PE)
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == name.lower() and e.th32ProcessID != os.getpid():
                h = k.OpenProcess(0x1000, False, e.th32ProcessID)          # PROCESS_QUERY_LIMITED_INFORMATION
                if h:
                    try:
                        buf = ctypes.create_unicode_buffer(1024)
                        n = w.DWORD(1024)
                        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                            paths.append(buf.value)
                    finally:
                        k.CloseHandle(h)
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    return paths
