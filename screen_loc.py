# -*- coding: utf-8 -*-
"""
画面の座標の読み取り(試験): ゲームの窓のミニマップの下に出る座標(例「172 89」)を、画面を取って読む。
深淵の古城の現在地ツール(abyss-castle の tools/locator/locate.py)を、このツールの中で動くように移したもの。

  ・画面を取って読むだけ。ゲームへの入力・メモリには触らない(通信を読まない一般公開版でも、この部分だけで動く)。
  ・このツールでは通信から本当の座標が分かる(loc_core.LocLog)ので、読んだ座標と並べて道のり記録に残し、
    読み違い・読めなかった・マップ移動の取りこぼしを数える(ev="scr" / "sjump")。
  ・読み違えた・読めなかった・見本と少し違った画面は、本当の座標をつけて「道のり記録/画面の見本/」に残す
    (古城の tools/locator の truth/ と labels.txt と同じ形。そのまま写せば数字の見本を増やせる)。
  ・使うのは numpy と Pillow だけ(opencv は使わない。目印さがしは FFT で同じ計算をする = OpenCV の TM_CCOEFF_NORMED)。
  ・表示の設定.json の locScreen が true のときだけ動く(初期はオフ)。

読み方(locate.py と同じ):
  座標の数字は、真っ白(255)の画素を真っ黒(0)で縁取った、ぼかしのないドット文字。
  「真っ白で、すぐ隣に真っ黒がある画素」だけを拾うと、背景に関係なく文字の形がそのまま取れる。
  文字はボタン列「+ − ≫ ●」の左上 (bx, by) から見て決まった升目に並ぶ: 1文字目は x=bx-45、間隔 6、x と y の間はさらに 8、行は by+4〜by+12。
"""
import json
import os
import sys
import threading
import time

try:
    import numpy as np
except Exception:          # numpy が無い(古い exe など)ときは、読み取りだけ使えない
    np = None

SAMPLE_BTN = (100, 20)      # 取った画像の中のボタン列の位置(locate.py と同じ。見本の画像もこの位置)
BOX = (-100, -20, 70, 40)   # ボタン列から見た、毎回取る範囲
BTN_OK = 0.6                # ボタン列の一致度がこれ以上なら見つかった
STEP = 0.3                  # 読む間隔(秒)
NG_STREAK = 3               # 止まっているのに本当の座標と違う読みが、これだけ続いたら「読み違い」
SAMPLES_MAX = 300           # 画面の見本を残す上限(**1日あたり**。2026-12-13 まではフォルダ全体で数えていて、300 たまると二度と残らなかった)
BS_EVERY = 10.0             # ボタン照合のスコアを測り直す間隔(秒。切り抜きの中でだけ探すので軽い)


# ---------------- 見本 ----------------
class Model(object):
    def __init__(self, path):
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        b = d["btn"]
        self.btn = np.array(b["px"], dtype=np.float64).reshape(b["h"], b["w"])
        self.gly = {c: np.array([[int(ch) for ch in s] for s in arr], dtype=bool).reshape(-1, 9, 6) for c, arr in d["glyphs"].items()}


# ---------------- 目印(ボタン列)さがし ----------------
def match_template(img, tpl):
    """img・tpl は灰色(2次元)。OpenCV の matchTemplate(..., TM_CCOEFF_NORMED) と同じ値を FFT で求める。
    戻り値: (一番いい一致度, (x, y))"""
    H, W = img.shape
    h, w = tpl.shape
    if H < h or W < w:
        return 0.0, None
    img = img.astype(np.float64)
    t = tpl - tpl.mean()
    tn = np.sqrt((t * t).sum())
    if tn == 0:
        return 0.0, None
    fh, fw = H + h - 1, W + w - 1
    corr = np.fft.irfft2(np.fft.rfft2(img, (fh, fw)) * np.conj(np.fft.rfft2(t, (fh, fw))), (fh, fw))[:H - h + 1, :W - w + 1]
    # 窓ごとの合計と2乗の合計(積分画像)
    ii = np.pad(img, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    i2 = np.pad(img * img, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    s = ii[h:, w:] - ii[:-h, w:] - ii[h:, :-w] + ii[:-h, :-w]
    s2 = i2[h:, w:] - i2[:-h, w:] - i2[h:, :-w] + i2[:-h, :-w]
    var = np.maximum(s2 - s * s / (h * w), 0)
    den = tn * np.sqrt(var)
    r = np.where(den > 1e-6, corr / np.where(den > 1e-6, den, 1), 0)
    y, x = np.unravel_index(int(np.argmax(r)), r.shape)
    return float(r[y, x]), (int(x), int(y))


def gray(rgb):
    rgb = np.asarray(rgb, dtype=np.float64)
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


def find_btn(model, rgb):
    """窓全体の画像から、右上 1/4 でボタン列を探す。戻り値: (一致度, (x, y) か None)"""
    rgb = np.asarray(rgb)
    h, w = rgb.shape[:2]
    if w < 400:
        sub, off = rgb, 0
    else:
        sub, off = rgb[:h // 2, w // 2:], w // 2
    sc, pos = match_template(gray(sub), model.btn)
    return sc, ((pos[0] + off, pos[1]) if pos else None)


# ---------------- 数字を読む ----------------
def _dilate3(m):
    p = np.pad(m, 1)
    out = np.zeros_like(m)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            out |= p[dy:dy + m.shape[0], dx:dx + m.shape[1]]
    return out


def text_mask(rgb):
    rgb = np.asarray(rgb)
    mn, mx = rgb.min(2), rgb.max(2)
    return (mn >= 245) & _dilate3(mx <= 20)


def _cell(m, by, x0):
    return m[by + 4:by + 13, x0:x0 + 6]


def _classify(model, g):
    best = None
    for c, arr in model.gly.items():
        d = int((arr != g).sum((1, 2)).min())
        if best is None or d < best[1]:
            best = (c, d)
    return best


def _read_num(model, m, by, x0):
    out = []
    for i in range(3):
        g = _cell(m, by, x0 + 6 * i)
        if g.shape != (9, 6) or g.sum() <= 2:
            break
        out.append(_classify(model, g))
    return out


def read(model, rgb, btn=SAMPLE_BTN):
    """座標の周りの画像 rgb(ボタン列が btn の位置)から読む。戻り値: (x, y, ずれ) か None。ずれ = 見本と違う画素の数(一番悪い文字)"""
    bx, by = btn
    m = text_mask(rgb)
    xs = _read_num(model, m, by, bx - 45)
    if not xs:
        return None
    ys = _read_num(model, m, by, bx - 45 + 6 * len(xs) + 8)
    if not ys:
        return None
    return int("".join(c for c, _ in xs)), int("".join(c for c, _ in ys)), max(d for _, d in xs + ys)


# ---------------- 本当の座標と比べる ----------------
def judge(read_xy, truths):
    """truths = [(map, x, y, 止まっているか, 歩き [x0,y0,x1,y1] か None, 接続)]。
    戻り値: (結果, いちばん近い本当の座標)  結果 = "ok" / "ng"(止まっているのに違う)/ "moving"(歩いている途中で、道の上ではない)/ None(比べる相手なし)"""
    if not truths:
        return None, None
    rx, ry = read_xy
    best = None
    for t in truths:
        m, x, y, still, w = t[:5]
        d = max(abs(rx - x), abs(ry - y))
        if w and not still:      # 歩いている途中: 画面の表示は通信より少し遅れるので、歩きの道の四角(±1)に入っていればよい
            if min(w[0], w[2]) - 1 <= rx <= max(w[0], w[2]) + 1 and min(w[1], w[3]) - 1 <= ry <= max(w[1], w[3]) + 1:
                d = 0
        if best is None or d < best[0]:
            best = (d, t)
    d, t = best
    if d == 0:
        return "ok", t
    return ("ng" if t[3] else "moving"), t


# ---------------- Windows の窓 ----------------
def _win():
    import ctypes
    import ctypes.wintypes as W
    return ctypes, W, ctypes.windll.user32, ctypes.windll.kernel32


def find_window():
    """Ragexe.exe の見えている窓(いちばん最初のもの)。"""
    ctypes, W, u32, k32 = _win()
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, W.HWND, W.LPARAM)
    def cb(h, _):
        if not u32.IsWindowVisible(h):
            return True
        pid = W.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        hp = k32.OpenProcess(0x1000, False, pid.value)
        if hp:
            buf = ctypes.create_unicode_buffer(512)
            n = W.DWORD(512)
            if k32.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(n)) and buf.value.lower().endswith("ragexe.exe"):
                r = W.RECT()
                u32.GetClientRect(h, ctypes.byref(r))
                if r.right > 300:
                    found.append(h)
            k32.CloseHandle(hp)
        return True
    u32.EnumWindows(cb, 0)
    return found[0] if found else None


def client_rect(h):
    ctypes, W, u32, _ = _win()
    r = W.RECT()
    u32.GetClientRect(h, ctypes.byref(r))
    p = W.POINT(0, 0)
    u32.ClientToScreen(h, ctypes.byref(p))
    return p.x, p.y, p.x + r.right, p.y + r.bottom


def dpi_info(h):
    """ゲームの窓の拡大率の見立て: {"dpi": 窓のあるモニターの実効 DPI(96 = 100%), "scale": %, "wdpi": 窓そのものの DPI}。
    wdpi が 96 のままで dpi が大きいときは、ゲームが拡大に対応していない(Windows が引き伸ばして映している)ので、取った画面の大きさが本当の画素と違う。
    分からない項目は入れない。"""
    out = {}
    try:
        ctypes, W, u32, _ = _win()
        try:
            out["wdpi"] = int(u32.GetDpiForWindow(h))
        except Exception:
            pass
        try:
            mon = u32.MonitorFromWindow(h, 2)
            dx, dy = W.UINT(), W.UINT()
            if ctypes.windll.shcore.GetDpiForMonitor(mon, 0, ctypes.byref(dx), ctypes.byref(dy)) == 0:
                out["dpi"] = int(dx.value)
        except Exception:
            pass
        if "dpi" not in out:
            try:
                out["dpi"] = int(u32.GetDpiForSystem())
            except Exception:
                pass
        if out.get("dpi"):
            out["scale"] = int(round(out["dpi"] * 100 / 96.0))
    except Exception:
        pass
    return out


def grab(h, box=None):
    from PIL import ImageGrab
    x0, y0, x1, y1 = client_rect(h)
    if box:
        bx0, by0, bx1, by1 = box
        return ImageGrab.grab((x0 + bx0, y0 + by0, x0 + bx1, y0 + by1), all_screens=True).convert("RGB")
    return ImageGrab.grab((x0, y0, x1, y1), all_screens=True).convert("RGB")


# ---------------- 裏で読み続ける ----------------
class ScreenLoc(object):
    def __init__(self, model_path, loc, folder, enabled=lambda: False, log=None):
        self.model_path = model_path
        self.loc = loc                      # loc_core.LocLog(本当の座標と、記録の書き先)
        self.folder = folder                # 画面の見本を置くフォルダ
        self.enabled = enabled              # () -> bool(表示の設定.json の locScreen)
        self.log = log or (lambda *a: None)
        self.model = None
        self.st = {"state": "off", "msg": "", "btn": 0.0, "read": None, "q": None, "truth": None,
                   "n": 0, "ok": 0, "ng": 0, "moving": 0, "nojudge": 0, "unread": 0, "jumps": 0, "saved": 0, "t": 0}
        self._saved_keys = set()
        self._thread = None
        self._bs = 0.0                      # 最近のボタン照合のスコア(道のり記録の scr にも付ける)
        self._env_key = None

    def status(self):
        return dict(self.st)

    def start(self):
        if self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="screen_loc", daemon=True)
        self._thread.start()

    def _set(self, state, msg=""):
        if self.st["state"] != state or self.st["msg"] != msg:
            self.st.update(state=state, msg=msg)
            if msg:
                self.log("[画面の座標] " + msg)

    def _publish_env(self, h, btn, why, only_if_changed=False):
        """窓の大きさ・Windows の拡大率・ボタンの位置とスコアを、道のり記録に教える(loc_core が @ のマップの中でだけ書く)。"""
        try:
            x0, y0, x1, y1 = client_rect(h)
            env = {"cw": x1 - x0, "ch": y1 - y0, "btn": list(btn) if btn else None, "bs": round(self._bs, 3)}
            env.update(dpi_info(h))
            key = (env["cw"], env["ch"], env.get("dpi"), env.get("wdpi"), tuple(env["btn"]) if env["btn"] else None)
            if only_if_changed and key == self._env_key:
                return
            self._env_key = key
            env["why"] = why
            self.loc.set_env(env)
        except Exception:
            pass

    def _bsx(self, m):
        """道のり記録の scr に付けるボタン照合のスコア(@ のマップの行だけ。ほかのマップの行は今までのまま)。"""
        return {"bs": round(self._bs, 3)} if "@" in (m or "") and self._bs else {}

    def _truths(self):
        out = []
        for key in list(self.loc.cur):
            p = self.loc.pos_of(key)
            if not p:
                continue
            w = (self.loc.cur.get(key) or {}).get("walk")
            out.append((p[0], p[1], p[2], p[3], w[:4] if w else None, key))
        return out

    def _save(self, img, truth, read_xy, why):
        """本当の座標をつけて、画面の見本を残す(古城の tools/locator の truth/ と labels.txt と同じ形)。"""
        k = (truth[1], truth[2], tuple(read_xy) if read_xy else None, why)
        if k in self._saved_keys:
            return
        self._saved_keys.add(k)
        try:
            os.makedirs(self.folder, exist_ok=True)
            today = time.strftime("%m%d")
            have = [f for f in os.listdir(self.folder) if f.endswith(".png") and f[:-4].rsplit("_", 1)[-1][:4] == today]      # 数えるのはきょう残した分だけ(ファイル名の最後が 月日時分秒)
            if len(have) >= SAMPLES_MAX:
                return
            fn = "{}_{}_{}_{}.png".format(truth[1], truth[2], why, time.strftime("%m%d%H%M%S"))
            img.save(os.path.join(self.folder, fn))
            with open(os.path.join(self.folder, "labels.txt"), "a", encoding="utf-8") as f:
                # 古城側の build_digits.py は「ファイル名 x y」の3つだけを読む(行の途中の # は読めず壊れる)ので、説明は # で始まる別の行に書く
                f.write("# {} 読み={} マップ={}\n{} {} {}\n".format(why, read_xy, truth[0], fn, truth[1], truth[2]))
            self.st["saved"] += 1
        except OSError:
            pass

    def _run(self):
        if sys.platform != "win32":
            return self._set("off", "")
        try:
            import ctypes
            ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # このスレッドだけ画面の本当の画素で数える(アプリの窓の大きさは変えない)
        except Exception:
            pass
        h = btn = last = prev = None
        t_last = t_bs = 0.0
        fails = 0
        ng_run = [None, 0]
        while True:
            try:
                if not self.enabled():
                    self._set("off", "")
                    h = btn = None
                    time.sleep(2)
                    continue
                if np is None:
                    self._set("error", "numpy が入っていないので、画面の座標は読めません")
                    time.sleep(10)
                    continue
                if self.model is None:
                    try:
                        self.model = Model(self.model_path)
                    except Exception as e:
                        self._set("error", "見本(screen_loc.json)が読めません: {}".format(e))
                        time.sleep(10)
                        continue
                if not h:
                    h = find_window()
                    btn = None
                    if not h:
                        self._set("nowin", "ゲームの窓が見つかりません")
                        time.sleep(3)
                        continue
                if btn is None:
                    sc, pos = find_btn(self.model, np.asarray(grab(h)))
                    self.st["btn"] = round(sc, 3)
                    if sc < BTN_OK:
                        self._set("nobtn", "座標が見つかりません(ミニマップを開いてください)")
                        time.sleep(1)
                        continue
                    btn = pos
                    self._bs = sc
                    self._set("run", "")
                    self.log("[画面の座標] 座標の場所を見つけました: {} 一致度 {:.3f}".format(btn, sc))
                    self._publish_env(h, btn, "find")
                bx, by = btn
                small = grab(h, (bx + BOX[0], by + BOX[1], bx + BOX[2], by + BOX[3]))
                arr = np.asarray(small)
                r = read(self.model, arr)
                if time.time() - t_bs >= BS_EVERY or r is None:      # ボタン照合のスコア(古城の答え合わせ用に、読み取りの環境として残す)
                    t_bs = time.time()
                    self._bs = find_btn(self.model, arr)[0]
                    self.st["bs"] = round(self._bs, 3)
                    if r is None and self._bs < BTN_OK:
                        self._publish_env(h, btn, "lost")
                        btn = None          # 窓の大きさが変わったなど。探し直す
                        continue
                    self._publish_env(h, btn, "resize", only_if_changed=True)
            except Exception as e:
                self._set("error", "画面を取れません: {}".format(e))
                h = btn = None
                time.sleep(2)
                continue
            now = time.time()
            self.st["t"] = int(now)
            self.st["n"] += 1
            truths = self._truths()
            if not r:
                fails += 1
                self.st["unread"] += 1
                self.st["read"] = None
                st = [t for t in truths if t[3]]
                if fails >= 3 and len(st) == 1 and fails % 10 == 3:      # 止まっているのに読めない: 見本を残す(読み込み画面の間はふつう止まっていない)
                    self._save(small, st[0], None, "unread")
                time.sleep(STEP)
                continue
            x, y, q = r
            self.st.update(read=[x, y], q=q)
            res, tr = judge((x, y), truths)
            self.st["truth"] = [tr[1], tr[2]] if tr else None
            if res is None:
                self.st["nojudge"] += 1
            else:
                self.st[res] += 1
            if res == "ng":
                ng_run = [(x, y), ng_run[1] + 1] if ng_run[0] == (x, y) else [(x, y), 1]
                if ng_run[1] == NG_STREAK:
                    self.loc.note("scr", tr[0], tr[5], read=[x, y], q=q, truth=[tr[1], tr[2]], ok=0, **self._bsx(tr[0]))
                    self._save(small, tr, (x, y), "ng")
            else:
                ng_run = [None, 0]
                if res == "ok" and q > 0 and tr[3]:
                    self._save(small, tr, (x, y), "q{}".format(q))      # 合っているが見本と少し違う形 → 見本を増やす材料
            # 2回続けて同じ値が読めたとき(見本とぴったりならすぐ)だけ採用する(locate.py と同じ)
            if (x, y) != last and (q <= 2 or (x, y) == prev):
                dt = now - t_last if last else 0
                dist = max(abs(x - last[0]), abs(y - last[1])) if last else 0
                jump = bool(last) and (dist > 10 * dt + 3 or (fails >= 2 and dist >= 1))
                if jump:
                    self.st["jumps"] += 1
                    self.loc.note("sjump", tr[0] if tr else "", tr[5] if tr else None, frm=list(last), to=[x, y], dt=round(dt, 2), fails=fails)
                self.loc.note("scr", tr[0] if tr else "", tr[5] if tr else None, read=[x, y], q=q,
                              truth=[tr[1], tr[2]] if tr else None, ok=(1 if res == "ok" else 0) if res else None, **self._bsx(tr[0] if tr else ""))
                last = (x, y)
                t_last = now
                fails = 0
            elif (x, y) == last:
                t_last = now
                fails = 0
            prev = (x, y)
            time.sleep(STEP)
