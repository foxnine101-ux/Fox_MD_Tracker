# -*- coding: utf-8 -*-
"""
md_core.py
ROの通信(サーバー → 自分)から、キャラごとの「MDのクールタイム(再入場できる時刻)」を拾う中身。
通信のつかまえ方(Npcap/scapy)とは切り離してあるので、リプレイファイルでもテストできる。

使うパケット (jROの実データで形を確認済み):
  0x0B72  キャラ選択画面のキャラ一覧   1人175byte: GID@0, 名前@108(24), 最後のマップ@142(16)
  0x0071  選んだキャラでマップへ        GID@2, マップ名@6(16)
  0x0283  マップに入った: 自分のAID
  0x0095  ID → 名前 (自分のAIDなら自分のキャラ名)
  0x0AFF  クエスト一覧(ログイン/マップ移動のたび) 1件=ID u32, 有効 u8, サーバー現在時刻 u32, 期限 u32, 討伐数 u16 (+討伐情報)
  0x0B0C  クエスト追加 (MDに入ると「〇〇入場時間制限」が増える)
  0x02B4  クエスト削除
  0x0091 / 0x0092  マップ移動 (「@」が入ったマップ = MDの中)
  0x02CD  MD情報 (MDの内部名)

「〇〇入場時間制限」クエストの期限 = そのMDにまた入れるようになる時刻。
サーバーが毎回ぜんぶ送ってくるので、手でチェックしなくてもCTがわかる。
"""
import re
import struct
import time

import muscle_core

OP_CHARLIST = 0x0B72
OP_CHAR_TO_MAP = 0x0071
OP_CHAR_TO_MAP2 = 0x0AC5
OP_AID = 0x0283
OP_NAME = 0x0095
OP_NAME_ALL = 0x0A30
OP_QUEST_LIST = 0x0AFF
OP_QUEST_LIST_OLD = 0x09F8
OP_QUEST_ADD = 0x0B0C
OP_QUEST_ADD_OLD = 0x09F9
OP_QUEST_DEL = 0x02B4
OP_MAPMOVE = 0x0091
OP_SERVERMOVE = 0x0092
OP_SERVERMOVE2 = 0x0AC7
OP_MD_INFO = 0x02CD
OP_NPC_TALK = 0x00B4    # NPCの会話文 (op, 長さ, NPCのID, 文章)
OP_PING_AID = 0x0187
OP_PARAM = 0x00B0       # ステータスの値が変わった (varID u16, 値 i32)。11 = BaseLv
OP_LONGPARAM2 = 0x0ACB  # 大きい値が変わった (varID u16, 値 i64)。1 = Base経験値
OP_ITEM_ADD = 0x0B41    # 持ち物への追加 (+2 持ち物の番号 u16・+4 個数 u16・+6 アイテム番号 u32。70バイト)。マッスルマーチのコインなどの報酬を数える
OP_EXP_GAIN = 0x0ACC    # 経験値をもらった (AID u32, 量 i64, varID u16, 種類 u16[1=クエスト])

# ---- ニャル様のラッキーお散歩デイズ (2026/09/29メンテ後〜10/20メンテ前) ----
# 1回あたりの Base経験値 (BaseLv帯ごと)。公式ページの表より
NYAR_EXP = [(270, 63280000000), (260, 42750000000), (250, 29250000000),
            (240, 20650000000), (230, 15450000000), (220, 11250000000)]
NYAR_WEEK_LIMIT = 420   # 1キャラ・1アカウントとも 1週間に420回まで (火曜12:00リセット)

# ファンシーの納品物: アイテム番号 → 納品の個数(ミッションによって違う)。web/27_fancy.js の FANCY と同じ。次の周年で変わったら作りなおす
ANNIV_FANCY_ITEMS = {511: (15, 20), 512: (20,), 514: (5,), 515: (10, 20), 516: (10, 20), 517: (20, 25), 519: (10, 20), 520: (5,), 521: (15,), 539: (10,), 548: (10,), 567: (10,), 568: (5, 10), 574: (1,), 576: (10,), 577: (10, 15, 20), 579: (30,), 580: (15,), 581: (10,), 582: (10, 30), 587: (5,), 619: (1,), 736: (3, 10), 737: (10,), 905: (20,), 966: (5, 10), 1023: (50,), 1035: (10,), 1036: (10,), 1037: (10,), 6049: (1,), 6073: (5,), 6096: (10,), 6112: (2,), 6211: (5,), 6217: (10,), 6250: (15,), 6259: (5,), 6261: (20,), 6262: (20,), 6263: (3,), 6573: (10,), 6574: (2,), 7063: (15,), 7068: (5,), 7115: (15,), 7123: (10,), 7164: (10,), 7194: (10,), 7265: (5,), 7266: (15,), 7286: (10,), 7326: (15,), 7452: (10,), 7456: (10,), 7457: (5, 10, 20), 7482: (10,), 7511: (10,), 11516: (20,), 11520: (5,), 11616: (10, 20), 12049: (1,), 12050: (1,), 12076: (2,), 12344: (3,), 12436: (5,), 12573: (5,), 12638: (1,), 12814: (5,), 22985: (1,), 25127: (10,), 25128: (10,), 25129: (10,), 25130: (10,), 25131: (10,), 25766: (10,), 25896: (10,), 25899: (10,), 1000093: (1,), 1000094: (1,), 1000095: (1,), 1000096: (1,), 1000097: (1,), 1000824: (10,), 1001085: (15,), 1001232: (15,), 1001987: (10,)}
MUSCLE_SUPPORT_ITEMS = frozenset(range(101710, 101716))      # マッスルマーチ中に拾う支援物資(帰還の羽・ブルーブル・イエローブル・フラッシュ爆弾・ブラックホール・マッスルスター)。報酬ではない(2026-11-25 動作ログで確認)
MUSCLE_ITEM_PRE = 30           # 経験値より先に届いたアイテムを、この秒数以内なら同じ回の報酬として数える
MUSCLE_ITEM_WAIT = 60          # 報酬のアイテムが経験値のあとに届くとき(実測: 約8秒後)、経験値からこの秒数以内のものだけ数える
DELIV_MIN_EXP = 100000000      # 納品のごほうびの経験値の1通信の最小(動作ログの実測: 納品1回 = 1,050,000,000 ×数十通信。Lv239)
DELIV_WAIT = 6                 # 品が消えてから、この秒数以内に経験値が来たら納品とみなす(実測は約1秒)
# ---- 24thアニバーサリー(2026/11/24〜2027/01/12) ----
# クエスト番号 → 何のクエストか。番号はゲームのクエスト表(OngoingQuestInfoList_True)で、討伐する相手の名前を公式の表と1つずつ突き合わせて確かめた
# (夏美 30件・ファンシー 226件が全部一致。ミッション23と24は番号が飛ぶので個別に書く)。ここに入れるのは番号と順番だけ
ANNIV_NAT_FIRST, ANNIV_NAT_COUNT = 90315, 30          # 夏美の討伐クエスト(公式の表の順に 1〜30)
ANNIV_FANCY_RUNS = [(1, 90443, 90453), (2, 90454, 90462), (3, 90463, 90471), (4, 90472, 90480), (5, 90481, 90489),
                    (6, 90490, 90498), (7, 90499, 90507), (8, 90508, 90516), (9, 90517, 90526), (10, 90527, 90538),
                    (11, 90539, 90547), (12, 90548, 90557), (13, 90558, 90566), (14, 90567, 90575), (15, 90576, 90584),
                    (16, 90585, 90594), (17, 90595, 90603), (18, 90604, 90612), (19, 90613, 90621), (20, 90622, 90630),
                    (21, 90631, 90639), (22, 90640, 90648), (23, 91022, 91030), (24, 90649, 90650), (24, 90653, 90661)]
ANNIV_PHAROS_ENTRY = 134953      # ファロス・ライトハウス・アドベンチャー 入場時間制限(期限 = 次の火曜12時)
ANNIV_FANCY_Q = {}
for _m, _a, _b in ANNIV_FANCY_RUNS:
    for _q in range(_a, _b + 1):
        ANNIV_FANCY_Q[_q] = _m
ANNIV_WATCH = set(range(ANNIV_NAT_FIRST, ANNIV_NAT_FIRST + ANNIV_NAT_COUNT)) | set(ANNIV_FANCY_Q)


def nyar_quest_count(title):
    """NLWDクエスト1つを報告したときの経験値獲得回数(公式の表より)。対象外なら 0。"""
    import re
    t = title.replace("　", " ")
    if "NLWD" not in t or t.startswith("NLWD"):     # 「NLWD 〇〇 1回目」はミッションの外枠
        return 0
    if t.startswith("【"):   # 【東部】【西部】【草原】【火炎】【氷河】… は「どれか1つ」のサブクエスト(数えるのは枠のほう)
        return 0
    num = lambda: int((re.search(r"(\d+)", t) or [0, 0])[1]) if re.search(r"\d+", t) else 0
    if "ゲフェニア" in t or "ヴァルキリーレルム" in t or "バイオスフィア" in t:
        return 3
    if "シュラン" in t or "デミフレイヤ" in t:
        return 5
    if "ティアラ姫" in t or "サクライ" in t or "ラスガンド" in t or "侵食されたタン" in t:
        return 8
    if "夢幻の迷宮" in t:
        f = num()
        return 4 if f >= 102 else 3 if f >= 75 else 2
    if "ベテルギウス" in t:
        return 3
    if "星座の塔" in t:
        return 2 if num() == 75 else 1
    if "呪いに汚染された欠片" in t or "暴食の力の回収" in t:
        return 3 if num() >= 11 else 2
    if "アムダライス" in t or "大神官" in t:
        return 4
    if "ヒメルメズ" in t or "ヴェルゼブブ" in t or "憤怒のコア実験体" in t:
        return 6
    if "神獣" in t or "金の竜" in t or "憤怒の思念体" in t:
        return 3
    if "リゲル" in t:
        return 5
    if "傲慢のエナジー" in t:
        return 4 if num() >= 550 else 3
    if "暴走したタナトス" in t:
        return 12
    if "傲慢なタナトス" in t:
        return 8
    return 0


def nyar_exp_for(lv):
    for lo, exp in NYAR_EXP:
        if lv and lv >= lo:
            return exp
    return None


def week_start(t):
    """t を含む週の始まり(火曜 12:00 JST)の UNIX時刻。"""
    jst = t + 9 * 3600
    day = int(jst // 86400)               # 1970/01/01(木)=0
    wd = (day + 3) % 7                    # 月=0 … 火=1
    start_day = day - ((wd - 1) % 7)
    s = start_day * 86400 + 12 * 3600 - 9 * 3600
    if s > t:
        s -= 7 * 86400
    return s    # サーバーからの生存確認。中身は自分のアカウントID
CHAR_PORTS_DEFAULT = {6121}   # jROのキャラ選択サーバーのポート

WANT_OPS = {
    OP_CHARLIST, OP_CHAR_TO_MAP, OP_CHAR_TO_MAP2, OP_AID, OP_NAME, OP_NAME_ALL,
    OP_QUEST_LIST, OP_QUEST_LIST_OLD, OP_QUEST_ADD, OP_QUEST_ADD_OLD, OP_QUEST_DEL,
    OP_MAPMOVE, OP_SERVERMOVE, OP_SERVERMOVE2, OP_MD_INFO, OP_PING_AID,
    OP_PARAM, OP_LONGPARAM2, OP_EXP_GAIN, OP_NPC_TALK, OP_ITEM_ADD,
}

CHAR_ENTRY = 175
HISTORY_MAX = 300


MAP_NAME_OK = re.compile(r"[A-Za-z0-9_@.\-]{2,24}")      # マップ名として正しい形(英数字・_・@)


def _merge_extra(merged, top, low):
    """同じキャラの記録を2つまとめるとき、足していく記録(納品・マッスルマーチ・アニバ)は両方を合わせる。top = 最後に見た方。"""
    a, b = low.get("deliv"), top.get("deliv")
    if a and b:
        seen = {(d.get("t"), d.get("id"), d.get("n")): d for d in a + b}
        merged["deliv"] = sorted(seen.values(), key=lambda d: d.get("t") or 0)[-300:]
    a, b = low.get("muscle"), top.get("muscle")
    if a and b:
        hist = {h.get("cycle"): h for h in a.get("hist", [])}
        hist.update({h.get("cycle"): h for h in b.get("hist", [])})
        both = {h.get("cycle") for h in a.get("hist", [])} & {h.get("cycle") for h in b.get("hist", [])}
        items = dict(a.get("items") or {})
        for k, v in (b.get("items") or {}).items():
            items[k] = items.get(k, 0) + v
        n = a.get("n", 0) + b.get("n", 0) - len(both)
        exp = a.get("exp", 0) + b.get("exp", 0)
        for h in a.get("hist", []):
            if h.get("cycle") in both:      # 同じ回が両方にある分は、二重に足さない
                exp -= h.get("exp", 0)
                for k, v in (h.get("items") or {}).items():
                    items[k] = items.get(k, 0) - v
        merged["muscle"] = {"n": n, "exp": exp, "hist": sorted(hist.values(), key=lambda h: h.get("cycle") or 0)[-300:],
                            "items": {k: v for k, v in items.items() if v > 0}}
    a, b = low.get("anniv"), top.get("anniv")
    if a and b:
        seen = dict(a.get("seen") or {})
        for k, t in (b.get("seen") or {}).items():
            seen[k] = min(t, seen.get(k, t))
        gone = dict(a.get("gone") or {})
        gone.update(b.get("gone") or {})
        held = {str(q) for q in merged.get("quests") or {}}
        merged["anniv"] = {"seen": seen, "gone": {k: v for k, v in gone.items() if k not in held}}


def cstr(b):
    b = b.split(b"\x00", 1)[0]
    try:
        return b.decode("cp932")
    except UnicodeDecodeError:
        return b.decode("cp932", "replace")


def good_name(s):
    return bool(s) and len(s) <= 24 and all(ord(c) >= 0x20 for c in s) and "�" not in s


def parse_quest_list(pkt):
    """0x0AFF / 0x09F8。討伐情報の1件の大きさは長さから逆算する。"""
    if len(pkt) < 8:
        return None
    (count,) = struct.unpack_from("<I", pkt, 4)
    if count > 5000:
        return None
    # まず討伐数だけ拾って、討伐情報1件の大きさを決める
    def walk(hsize):
        out, o = [], 8
        for _ in range(count):
            if o + 15 > len(pkt):
                return None
            qid, act, now, end, hc = struct.unpack_from("<IBIIH", pkt, o)
            o += 15 + hc * hsize
            out.append((qid, act, now, end, hc))
        return out if o == len(pkt) else None
    got = walk(0)
    if got is not None:
        return got
    for hsize in (44, 48, 42, 46, 40, 50, 52, 36, 32, 30, 28, 24, 12):
        got = walk(hsize)
        if got is not None:
            return got
    return None


class MDCore(object):
    """通信1本ごと(=接続ごと)の状態 + キャラ全体の記録。"""

    def __init__(self, quest_names=None, now_func=time.time, log=print):
        self.names = quest_names or {}
        self.now = now_func
        self.log = log
        self.chars = {}         # 名前 -> {"quests": {qid: {...}}, "seen": 時刻, "gid": ...}
        self.gid_name = {}      # キャラ選択画面で見たGID -> 名前
        self.qual = None        # (接続, 名前) -> 記録に使う名前(「名前@サーバー」)。md_tracker が入れる
        self.on_rename = None   # (古い名前, 新しい名前): 古い記録を引き継いだとき(ほかの記録も付けかえる用)
        self.same_world = None  # (接続, 前の記録の名前「名前@IP」): キャラ選択の一覧に、別の IP で記録した同じキャラ(同じ GID・名前)がいた → 同じワールド
        self._claimed = set()   # 引き継ぎを確かめた名前
        self.selected = None    # 直前にキャラ選択で選んだキャラ名 (時刻, 名前)
        self.aid_name = {}      # AID -> いまそのAIDで遊んでいるキャラ名
        self.account_aids = set()  # 自分のアカウントID(確かなものだけ。account() の説明)
        self.aid_cand = {}         # 確かめ中のアカウントID -> そのIDを見た接続(2つ以上の接続で見たら確か)
        self.acc_pruned = False    # 読み違いのアカウントID を片づけたことがある(残った ID が1つでも「アカウント不明のキャラもそれ」とはしない)
        self.currents = {}      # 自分側のIP -> いま遊んでいるキャラ名(ROを2つ起動しても混ざりにくく)
        self.last_account = None
        self.char_conns = set()  # キャラ選択サーバーとの接続(ここから来たキャラ選択・一覧だけ信じる)
        self.char_ports = set(CHAR_PORTS_DEFAULT)
        self.wait_gid = {}      # 自分側IP -> (名前待ちのGID, 時刻)
        self.conn_account = {}  # キャラ選択サーバーの接続 -> アカウントID
        self.char_info = {}     # キャラ名 -> {"gid", "lv", "job", "account"}
        self.stages = {}        # ニャル様クエストID -> 段階(進行中/完了/討伐)
        self.events = {}        # イベント用クエストID -> {"g": イベント名, "s": 種類}
        self.muscle_diag_until = 0.0     # マッスルマーチ: チェックポイントが消えてからこの時刻まで、報酬の前後の通信を動作ログに出す(md_tracker が見る)
        self.fancy_hunt_t = {}   # ファンシーの討伐を報告した(討伐クエストが消えた)最後の時刻 キャラ → 秒(保存しない。マッスルマーチの経験値と取り違えないため)
        self.deliv_pend = {}    # ファンシーの納品: キャラ → [[時刻, アイテム番号, 個数]](品が消えて、経験値の確認待ち。保存しない)
        self.muscle_item_pend = {}   # マッスルマーチ: 経験値より先に届いたコイン等を一時置き キャラ → [(品番号, 個数, 秒)](保存しない)
        self.muscle_cp = {}     # マッスルマーチ: キャラ → チェックポイントのクエストが最後に消えた時刻(保存しない)
        self.exp_stats = {}     # 確認用: 経験値通信 "種類/区分" -> [回数, 最大量]
        self.raw_tail = {}      # 接続 -> 前のかたまりの末尾(境目をまたぐ並びも探すため)  # キャラ選択サーバーのポート(途中から読み始めても判定できるように)
        self.conn = {}          # 接続 -> {"aid":, "name":, "pending": [...], "map":, "md":}
        self.next_map = {}      # "IP:ポート"(マップサーバーの行き先) -> (マップ名, 時刻)。新しい接続はマップ名を教わらないので引き継ぐ
        self.history = []       # MD入場の記録
        self.md_auto = {}       # マップの後ろの部分(「@never」) -> MD の名前。02CD(MD の名前)が空で届く MD(ネバーエンドタワーなど)を、入場制限のクエスト名から決めて覚えたもの
        self._unk_logged = set()    # 名前の表に無いクエストを動作ログに出した番号(1回ずつ)
        self.quest_meta = {}    # qid -> {"title":, "span": 最大の残り秒}
        self.changed = False

    # ---------- 外から呼ぶ ----------
    def feed(self, conn_key, pkt):
        if len(pkt) < 2:
            return
        (op,) = struct.unpack_from("<H", pkt, 0)
        if op not in WANT_OPS:
            return
        try:
            self._handle(conn_key, op, pkt)
        except struct.error:
            pass

    def tick(self):
        """一覧が届き終わったか(3秒来なければ終わり)を確かめる。定期的に呼ぶ。"""
        now = self.now()
        for key, c in list(self.conn.items()):
            rep = c.get("report")
            if rep and now - max(rep["t"], c.get("exp_last_t", 0)) > 3:
                c["report"] = None
                self._judge_report(c, rep)
        for key, c in list(self.conn.items()):
            if c["batch"] is not None and now - c["batch_t"] > 3:
                self._close_batch(key, c)

    def _close_batch(self, key, c):
        if c["batch"] is None:
            return
        batch, ok = c["batch"], c["batch_ok"]
        c["batch"] = None
        if ok:
            self._queue(key, c, ("sync", batch, self.now()))

    @staticmethod
    def _side(key):
        return key[2] if isinstance(key, tuple) and len(key) >= 3 else ""

    @property
    def current(self):   # 互換用(テスト・表示)
        return next(iter(self.currents.values()), None) if len(self.currents) == 1 else None

    def account(self, aid, conn_key=None, why=""):
        """接続の始まりから見ていた接続の、最初の生の4バイト = 自分のアカウントID(キャラ選択サーバー・マップサーバーとも、つないだ直後に送ってくる)。
        確かなので、すぐ覚える。キャラ選択サーバーの接続(ポート 6121)なら、その接続のアカウントにもする。
        途中から読み始めた接続の先頭・0187・経験値の通信の ID は読み違いのことがある(2026-10〜11 の実機の記録で 17 個のうち本物は 2 個)ので note_aid へ。"""
        if not 100000 <= aid < 0x7FFFFFFF:
            return
        if conn_key is not None and isinstance(conn_key, tuple) and len(conn_key) >= 2 and conn_key[1] in CHAR_PORTS_DEFAULT:
            self.char_conns.add(conn_key)        # マップサーバー(5121 など)の接続をキャラ選択サーバーと取り違えない
            self.conn_account[conn_key] = aid
        self.last_account = aid
        self.aid_cand.pop(aid, None)
        if aid not in self.account_aids:
            self.account_aids.add(aid)
            self.log("[MD] アカウントID: {}{}".format(aid, "({})".format(why) if why else ""))

    def note_aid(self, aid, key, why=""):
        """読み違いかもしれないアカウントID: 2つ以上の接続で同じ ID を見たら確か(読み違いの数字は別の接続でそろわない)。"""
        if not 100000 <= aid < 0x7FFFFFFF:
            return False
        if aid in self.account_aids:
            return True
        seen = self.aid_cand.setdefault(aid, set())
        seen.add(key)
        if len(seen) >= 2:
            self.account(aid, why="{}・{}つの接続で同じ ID".format(why, len(seen)) if why else "")
            return True
        if len(self.aid_cand) > 50:
            self.aid_cand.pop(next(iter(self.aid_cand)))
        return False

    def clean_accounts(self, keep=()):
        """保存してあるアカウントID から、読み違いの ID を片づける。
        本物の目印 = キャラについているアカウント(キャラ選択の一覧で分かったもの)と、画面で手で決めた・名前を付けたアカウント(keep)。
        目印が1つも無いときは、本物か分からないので消さない。消した ID を返す。"""
        sure = {int(v["account"]) for v in self.char_info.values() if str(v.get("account") or "").isdigit()}
        sure |= {int(a) for a in keep if str(a).isdigit()}
        if not sure:
            return []
        drop = sorted(a for a in self.account_aids if a not in sure)
        if drop:
            self.account_aids -= set(drop)
            self.acc_pruned = True
            if self.last_account in drop:
                self.last_account = None
            self.changed = True
            self.log("[MD] 読み違いのアカウントID を {}個 片づけました(残すもの: {}): {}".format(len(drop), ", ".join(map(str, sorted(self.account_aids))), ", ".join(map(str, drop))))
        return drop

    def raw(self, key, data):
        """解読とは別に、届いた生データから「自分のID+キャラID+名前」の並びを探す。
        解読がズレた区間でもキャラ名を取りこぼさないための保険。"""
        if not self.account_aids:
            return
        side = self._side(key)
        buf = self.raw_tail.get(key, b"") + data
        self.raw_tail[key] = buf[-40:]
        found = None
        cc = self.conn.get(key)
        own = cc.get("aid") if cc else None
        for aid in ([own] if own is not None else self.account_aids):      # この接続の AID が分かっていれば、それだけ(近くにいる自分の別アカウントのキャラと取り違えない)
            a = struct.pack("<I", aid)
            i = buf.find(a)
            while i != -1 and found is None:
                # [AID][GID][名前24] (マップに入った直後に届く)
                if i + 8 + 24 <= len(buf):
                    gid = struct.unpack_from("<I", buf, i + 4)[0]
                    name = cstr(buf[i + 8:i + 32])
                    if 0 < gid < 0x7FFFFFFF and good_name(name) and len(name) >= 2 and (
                            gid in self.gid_name or self.wait_gid.get(side, (None,))[0] == gid):
                        found = (gid, name)
                # 0x0095 [AID][名前24] (自分の名前)
                if found is None and i >= 2 and buf[i - 2:i] == b"\x95\x00" and i + 4 + 24 <= len(buf):
                    name = cstr(buf[i + 4:i + 28])
                    if good_name(name) and len(name) >= 2:
                        found = (None, name)
                i = buf.find(a, i + 1)
            if found:
                break
        if not found:
            return
        gid, name = found
        name = self._q(key, name)
        if gid is not None and self.gid_name.get(gid) != name:
            self.gid_name[gid] = name
        w = self.wait_gid.get(side)
        if w and (gid is None or w[0] == gid):
            self.wait_gid.pop(side, None)
        if self.currents.get(side) != name:
            self.currents[side] = name
            self.log("[MD] キャラ名を確定(生データ): {}".format(name))
        c = self._c(key)
        if not c["name"] or c["name"] != name:
            self._set_name(key, c, name)

    def is_char_conn(self, key):
        if key in self.char_conns:
            return True
        return isinstance(key, tuple) and len(key) >= 2 and key[1] in self.char_ports

    def name_for(self, key):
        """その接続で遊んでいるキャラ名(わからなければ None)。"""
        c = self.conn.get(key)
        if c and c.get("name"):
            return self._claim(c["name"])
        return self._claim(self.currents.get(self._side(key)))

    def _q(self, key, name):
        """記録に使う名前(サーバーごとに分ける「名前@サーバー」)。"""
        return self.qual(key, name) if self.qual and name else name

    def _claim(self, name):
        """「名前@サーバー」を初めて使うとき、サーバーを分ける前の「名前」だけの記録があれば引き継ぐ。"""
        if not name or name in self._claimed:
            return name
        self._claimed.add(name)
        plain = name.rsplit("@", 1)[0] if "@" in name else None
        if plain and plain in self.chars and name not in self.chars:
            self.rename_char(plain, name)
            self.log("[サーバー] {} の記録を {} として引き継ぎました".format(plain, name))
            if self.on_rename:
                self.on_rename(plain, name)
        return name

    def rename_char(self, old, new):
        """キャラの記録の名前を付けかえる(MDのCT・キャラの情報・入場履歴)。
        両方に記録があるとき(同じワールドが別の IP で記録されていた)は、最後に見た方を元にまとめる。"""
        newer_old = False
        if old in self.chars:
            a = self.chars.pop(old)
            b = self.chars.get(new)
            if b is None:
                self.chars[new] = a
            else:
                newer_old = (a.get("seen") or 0) > (b.get("seen") or 0)
                top, low = (a, b) if newer_old else (b, a)
                qs = dict(low.get("quests") or {})
                qs.update(top.get("quests") or {})
                merged = dict(low)
                merged.update(top)
                merged["quests"] = qs
                _merge_extra(merged, top, low)
                self.chars[new] = merged
        if old in self.char_info:
            io_, in_ = self.char_info.pop(old), self.char_info.get(new) or {}
            low, top = (in_, io_) if newer_old else (io_, in_)
            info = dict(low)
            info.update(top)                     # 最後に見た方を上に
            for k in ("lv", "jobLv"):            # Lv は届いた時刻で新しい方
                pick = max((d for d in (low, top) if d.get(k) is not None), key=lambda d: d.get(k + "_t") or 0, default=None)
                if pick is not None and (pick.get(k + "_t") or 0) > (info.get(k + "_t") or 0):
                    info[k], info[k + "_t"] = pick[k], pick[k + "_t"]
            self.char_info[new] = info
        for h in self.history:
            if h.get("char") == old:
                h["char"] = new
        for d in (self.gid_name, self.aid_name, self.currents):
            for k, v in list(d.items()):
                if v == old:
                    d[k] = new
        self.changed = True

    def snapshot(self):
        return {
            "chars": self.chars,
            "quest_meta": {str(k): v for k, v in self.quest_meta.items()},
            "history": self.history[-HISTORY_MAX:],
            "gid_name": {str(k): v for k, v in self.gid_name.items()},
            "char_ports": sorted(self.char_ports),
            "char_info": self.char_info,
            "account_aids": sorted(self.account_aids),
            "acc_pruned": self.acc_pruned,
            "md_auto": self.md_auto,
        }

    def restore(self, data):
        if not data:
            return
        self.chars = data.get("chars", {})
        for c in self.chars.values():
            c["quests"] = {int(k): v for k, v in c.get("quests", {}).items()}
        self.quest_meta = {int(k): v for k, v in data.get("quest_meta", {}).items()}
        self.history = data.get("history", [])
        self.gid_name = {int(k): v for k, v in data.get("gid_name", {}).items()}
        self.acc_pruned = bool(data.get("acc_pruned")) or self.acc_pruned
        self.md_auto = {k: v for k, v in (data.get("md_auto") or {}).items() if isinstance(k, str) and isinstance(v, str) and v}
        self.char_ports |= set(data.get("char_ports", [])) & CHAR_PORTS_DEFAULT     # 前の版が読み違いで覚えたポート(6900・5121 など)は使わない
        self.char_info = data.get("char_info", {})
        self.account_aids |= set(data.get("account_aids", []))   # ゲーム中に起動し直しても自分を見分けられるように
        for c in self.chars.values():
            if "anniv" not in c:
                self._anniv_backfill(c)
            self._muscle_clean(c)

    def forget_conn(self, key):
        """同じ(IP・ポートの組)で新しい接続が始まった。古い接続の記録(名前・場所・アカウント)を捨てる(新しい接続の読み取りに持ち越さない)。"""
        self.conn.pop(key, None)
        self.conn_account.pop(key, None)

    # ---------- 中身 ----------
    def _c(self, key):
        c = self.conn.get(key)
        if c is None and self.is_char_conn(key):
            # キャラ選択画面に戻った → 次のキャラが決まるまで「いまのキャラ」は不明(前のキャラと混ぜない)
            side = self._side(key)
            if self.currents.get(side):
                self.log("[MD] キャラ選択画面へ: {} の記録をいったん止めます".format(self.currents[side]))
            self.currents[side] = None
        if c is None:
            c = {"aid": None, "name": None, "pending": [], "map": "", "md": "",
                 "batch": None, "batch_t": 0, "batch_ok": True}
            # マップサーバーへの新しい接続には、マップ名が届かない(行き先のマップ名は前の接続の 0071/0092/0AC7 に入っている)。
            # 教わった行き先(IP・ポート)がこの接続と同じで、60秒以内なら、そのマップから始める(動作ログの「マップ=不明」の原因)
            if isinstance(key, tuple) and len(key) >= 2:
                nm = self.next_map.pop("{}:{}".format(key[0], key[1]), None)
                if nm and 0 <= self.now() - nm[1] <= 60:
                    c["map"], c["map_t"] = nm
            self.conn[key] = c
        return c

    def _note_next_map(self, pkt, m, now):
        """0071/0AC5/0092/0AC7 の行き先(IP@22・ポート@26)に、行き先のマップ名を覚える。"""
        if len(pkt) >= 28 and m:
            (port,) = struct.unpack_from("<H", pkt, 26)
            self.next_map["{}.{}.{}.{}:{}".format(*pkt[22:26], port)] = (m, now)
            for k in [k for k, v in self.next_map.items() if now - v[1] > 60]:
                del self.next_map[k]

    def where(self):
        """キャラごとの「いまいる場所」: {名前: {"map", "md"(MDの中だけ), "t"}}"""
        out = {}
        for c in self.conn.values():
            n, m = c.get("name"), c.get("map")
            if not n or not m:
                continue
            t = c.get("map_t", 0)
            if n not in out or t >= out[n]["t"]:
                out[n] = {"map": m, "md": self.md_name(c) if "@" in m else "", "t": int(t)}
        return out

    def md_name(self, c):
        """接続 c の「いまいる MD の名前」。通信(02CD)で届いた名前を使い、空のとき(ネバーエンドタワーなど)は自動で決める:
        ① 入って少しのあいだ(クエスト一覧が届いたあと)なら「…入場時間制限」のクエスト名 → マップの後ろの部分(@never)に覚える(`md_auto`・保存する)
        ② 覚えていればそれ。どちらも無ければ空(耐性タブの「判定キーに〇〇を書き足してね」はこのときだけ)。
        マップ名の頭(写しの番号 0oy1)は入るたびに変わるので、覚えるのは「@」から後ろだけ。"""
        m = c.get("map") or ""
        if "@" not in m:
            return ""
        if c.get("md"):
            return c["md"]
        sfx = "@" + m.split("@", 1)[1]
        name = c.get("name")
        if name:
            import map_db       # 遅く読む(map_db は sqlite などを読み込むので、使うときだけ)
            hint = map_db.quest_hint(self, name, since_min=(c.get("map_t") or 0) - 20)
            if hint and self.md_auto.get(sfx) != hint:
                self.md_auto[sfx] = hint
                self.log("[MD] {}: MD の名前が空なので、入場制限のクエストから「{}」(マップ {})にします".format(name, hint, sfx))
                self.changed = True
        return self.md_auto.get(sfx, "")

    def keep_no_ct(self, qid):
        """期限なしでも覚えるクエスト(ニャル様・イベント)"""
        return qid in self.events or qid in ANNIV_WATCH or "NLWD" in self.title(qid)

    def title(self, qid):
        return self.names.get(qid) or "クエスト{}".format(qid)

    _QKEY = re.compile(r"[^0-9A-Za-z぀-ヿ一-鿿]")

    def _md_by_quest(self, ch, name, cur, now):
        """入場の前後60秒に付いた「…入場時間制限」のクエストと、通信で受けた MD の名前(cur)を突き合わせる。
        MD に入ると、その MD の入場制限のクエストが付く。cur が空なら、履歴にある同じ MD の名前を1つに決まるときだけ使う。
        cur がクエストと食い違うとき(前の MD の名前の持ち越し)は、履歴から決まればその名前・決まらなければ空にする(誤った名前を覚えさせない)。
        クエストが無い・英語の名前・クエスト名と合う名前は cur のまま(クエストは名前の出どころにはせず、食い違いを直すためにだけ使う)。"""
        keys = []
        for qid, q in (ch.get("quests") or {}).items():
            t = self.title(qid)
            if "入場時間制限" in t and -20 <= (q.get("since") or 0) - now <= 30:      # 入場の少し前〜あとに付いたものだけ(すぐ別の MD に入り直したとき、前の MD の制限と取り違えない)
                k = self._QKEY.sub("", t.replace("入場時間制限", ""))
                if k:
                    keys.append(k)
        if not keys:
            return cur
        ck = self._QKEY.sub("", cur or "")
        if cur and not re.search(r"[぀-ヿ一-鿿]", cur):
            return cur                      # 英語の名前(security area など)はクエスト名(日本語)と突き合わせられないので触らない
        if ck and any(k in ck or ck in k for k in keys):
            return cur
        cands = set()
        for h in self.history:
            hm = h.get("md") or ""
            hk = self._QKEY.sub("", hm)
            if hk and re.search(r"[぀-ヿ一-鿿]", hm) and any(k in hk for k in keys):
                cands.add(hm)
        new = next(iter(cands)) if len(cands) == 1 else ""
        if new != cur:
            self.log("[MD] {}: 入場制限のクエスト({})と MD の名前「{}」が合わないので「{}」にします".format(name, "・".join(keys), cur, new or "(不明)"))
        return new

    def _handle(self, key, op, pkt):
        now = self.now()
        if op in (OP_CHARLIST, OP_CHAR_TO_MAP, OP_CHAR_TO_MAP2) and not self.is_char_conn(key):
            return   # ゲーム中の通信に偶然まざった同じ並びは無視
        if op == OP_PING_AID:
            (aid,) = struct.unpack_from("<I", pkt, 2)
            if len(pkt) == 6 and 100000 <= aid < 0x7FFFFFFF:
                if self.note_aid(aid, key, "0187") and self.is_char_conn(key):
                    self.conn_account[key] = aid   # 途中から読み始めても、この接続のアカウントがわかる
                c = self._c(key)
                if c["aid"] is None:
                    c["aid_hint"] = aid
            return
        if op == OP_CHARLIST:
            body = pkt[4:]
            for i in range(len(body) // CHAR_ENTRY):
                e = body[i * CHAR_ENTRY:(i + 1) * CHAR_ENTRY]
                (gid,) = struct.unpack_from("<I", e, 0)
                name = cstr(e[108:132])
                if 0 < gid < 0x7FFFFFFF and good_name(name):
                    old, qn = self.gid_name.get(gid), self._q(key, name)
                    if old and old != qn and "@" in old and "@" in qn and old.rsplit("@", 1)[0] == name and self.same_world:
                        self.same_world(key, old)          # 同じキャラが別の IP で記録されていた → 同じワールドとしてまとめる
                        qn = self._q(key, name)
                    name = qn
                    self.gid_name[gid] = name
                    self._claim(name)          # キャラ選択画面に出たキャラは全員このサーバー → 前の記録を引き継ぐ
                    # 1人175byte: 職@84 BaseLv@92 (jROの実データで確認)
                    job, lv = struct.unpack_from("<HH", e, 84)[0], struct.unpack_from("<H", e, 92)[0]
                    info = self.char_info.setdefault(name, {})
                    info.update({"gid": gid, "job": job})
                    if 1 <= lv <= 300:
                        info["lv"] = lv
                        info["lv_t"] = int(now)            # いつ届いた Lv か(マップの通信の Lv と、新しい方を出す)
                    (zeny,) = struct.unpack_from("<I", e, 12)       # 所持ゼニー(キャラ選択の一覧に入っている。ログイン時に取れる。jROの実データで確認: 11000972)
                    info["zeny"] = zeny
                    (jlv,) = struct.unpack_from("<I", e, 24)      # JobLv(ふだんの通信では流れてこない。上がったときだけ 00B0 の 55)
                    if 1 <= jlv <= 100:
                        info["jobLv"] = jlv
                        info["jobLv_t"] = int(now)
                    acc = self.conn_account.get(key)
                    if acc:
                        info["account"] = acc
                    self.changed = True
            return
        if op in (OP_CHAR_TO_MAP, OP_CHAR_TO_MAP2):
            (gid,) = struct.unpack_from("<I", pkt, 2)
            m = cstr(pkt[6:22]) if len(pkt) >= 22 else ""
            m = m[:-4] if m.endswith(".gat") else m
            if MAP_NAME_OK.fullmatch(m):
                self._note_next_map(pkt, m, now)
            name = self.gid_name.get(gid)
            self.log("[MD] キャラ選択: GID {} → {}".format(gid, name or "(名前不明・自分の名前の通信待ち)"))
            self.selected = (now, name) if name else None
            acc = self.conn_account.get(key)
            if name and acc:
                self.char_info.setdefault(name, {})["account"] = acc
            if not name:
                self.wait_gid[self._side(key)] = (gid, now)   # 名前はマップ側の生データから探す
            self.currents[self._side(key)] = name   # 名前不明なら None にして、前のキャラと混ざらないようにする
            if self.last_account is not None:
                self.aid_name.pop(self.last_account, None)   # このアカウントはキャラが変わった
            return
        c = self._c(key)
        if op == OP_AID:
            self._close_batch(key, c)
            (aid,) = struct.unpack_from("<I", pkt, 2)
            c["aid"] = aid
            c["name"] = None
            self.note_aid(aid, key, "0283")
            # キャラ選択直後ならそのキャラ。マップ移動(同じキャラのまま)なら前と同じ名前
            if self.selected and now - self.selected[0] < 120:
                self._set_name(key, c, self.selected[1])
                self.selected = None
            elif aid in self.aid_name:
                self._set_name(key, c, self.aid_name[aid])   # 同じキャラのままマップ移動
            return
        if op in (OP_NAME, OP_NAME_ALL):
            (aid,) = struct.unpack_from("<I", pkt, 2)
            # 自分の別アカウントのキャラが近くにいる(取引の相手など)と、その名前の通信も届く。この接続の AID が分かっていれば、それと同じときだけ自分
            # (2026-11-29 の動作ログ: Fox_Eleven の接続が、横にいた別アカウントの Fox_Zero に2秒だけ付けかわり、クエスト一覧が Fox_Zero に入っていた)
            mine = aid == c["aid"] if c["aid"] is not None else aid in self.account_aids
            if mine:
                name = cstr(pkt[6:30])
                if good_name(name):
                    name = self._q(key, name)
                    c["aid"] = aid
                    self.currents[self._side(key)] = name
                    if aid in self.account_aids and self.char_info.get(name, {}).get("account") != aid:
                        self.char_info.setdefault(name, {})["account"] = aid   # 自分の名前の通信 = このアカウントのキャラ
                        self.changed = True
                    if name != c["name"]:
                        self._set_name(key, c, name)
            return
        if op in (OP_QUEST_LIST, OP_QUEST_LIST_OLD):
            # 一覧は何個かのパケットに分かれて届く → まとめてから「消えたクエスト」を判定する
            q = parse_quest_list(pkt)
            if c["batch"] is None:
                c["batch"] = set()
                c["batch_ok"] = True
            c["batch_t"] = now
            if q is None:
                c["batch_ok"] = False
                return
            c["batch"].update(x[0] for x in q)
            self._queue(key, c, ("list", q, now))
            return
        if op in (OP_QUEST_ADD, OP_QUEST_ADD_OLD):
            qid, act, qnow, end = struct.unpack_from("<IBII", pkt, 2)
            if c["batch"] is not None:
                c["batch"].add(qid)      # 一覧のまとめ待ちの間に届いた追加は、一覧に無くても「消えた」にしない
            self._queue(key, c, ("add", (qid, act, qnow, end), now))
            return
        if op == OP_QUEST_DEL:
            (qid,) = struct.unpack_from("<I", pkt, 2)
            self._queue(key, c, ("del", qid, now, key))
            return
        if op == OP_PARAM and len(pkt) >= 8:
            var, val = struct.unpack_from("<Hi", pkt, 2)
            if var == 11 and 1 <= val <= 300:          # BaseLv
                name = self.name_for(key)
                if name:
                    info = self.char_info.setdefault(name, {})
                    info["lv_t"] = int(now)
                    if info.get("lv") != val:
                        info["lv"] = val
                        self.changed = True
            return
        if op == OP_ITEM_ADD and len(pkt) >= 70:
            _idx, cnt, itid = struct.unpack_from("<HHI", pkt, 2)
            self._muscle_item(c, self.name_for(key), itid, cnt, now)
            return
        if op == OP_EXP_GAIN and len(pkt) >= 18:
            aid, amount, var, kind = struct.unpack_from("<IqHH", pkt, 2)
            # 経験値の通信は自分あてだけ → ここのIDは自分のアカウントID(途中から起動しても覚えられる)
            if c.get("aid") is None and 100000 <= aid < 0x7FFFFFFF and not self.is_char_conn(key):
                c["aid"] = aid
                self.note_aid(aid, key, "経験値の通信")
            st = self.exp_stats.setdefault("{}/{}".format(var, kind), [0, 0])
            st[0] += 1
            st[1] = max(st[1], amount)
            if var == 1 and amount > 0 and (aid in self.account_aids or aid == c.get("aid")):
                self._exp_gain(key, amount, kind, "0ACC")
            return
        if op == OP_LONGPARAM2 and len(pkt) >= 12:
            var, val = struct.unpack_from("<Hq", pkt, 2)
            if var == 1:                                # Base経験値の現在値
                last = c.get("base_exp")
                c["base_exp"] = val
                if last is not None and val > last and now - c.get("exp_gain_t", 0) > 3:
                    self._exp_gain(key, val - last, None, "0ACB差分")
            return
        if op == OP_NPC_TALK and len(pkt) > 8:
            self._npc_talk(key, c, cstr(pkt[8:]), now)
            return
        if op == OP_MD_INFO:
            c["md"] = cstr(pkt[2:63])
            c["md_t"] = self.now()
            return
        if op in (OP_MAPMOVE, OP_SERVERMOVE, OP_SERVERMOVE2):
            m = cstr(pkt[2:18])
            if m.endswith(".gat"):
                m = m[:-4]
            if not MAP_NAME_OK.fullmatch(m):        # 通信の読みずれで、マップ名ではない文字が来ることがある(「フィールド �」の原因)。捨てる
                return
            prev = c["map"]
            if "@" in m and m != prev and now - c.get("md_t", 0) > 3:
                c["md"] = ""            # 新しい MD に入ったのに、前の MD の名前が残る(02CD は入ったあとに届く)のを防ぐ。入る直前(3秒以内)に届いた名前は残す
            c["map"] = m
            c["map_t"] = now
            if ("@" in m) != ("@" in prev):
                self.changed = True          # MDに入った/出た → ウェブの「いまいる場所」を更新
            if "@" in m and "@" not in prev:
                self._queue(key, c, ("enter", m, now))
            elif "@" in m and "@" in prev:
                # MDの中のマップ移動(ファロスの階移動など)。入った時にしか出ない上の行では分からないので、毎回ログに出す
                self._queue(key, c, ("move", m, prev, op, now))
            if op != OP_MAPMOVE:
                # サーバー移動は、行き先の新しい接続でもこのマップから始める(_c)
                self._note_next_map(pkt, m, now)
            return

    def _exp_gain(self, key, amount, kind, src):
        """もらった経験値が「ニャル様の1回分 × 整数」ならミッション報告として数える。
        1回の報告で何個かの通信に分かれて届く場合に備えて、3秒以内のまとまり(合計)でも判定する。"""
        c = self._c(key)
        now = self.now()
        c["exp_gain_t"] = now
        name = self.name_for(key)
        lv = self.char_info.get(name, {}).get("lv") if name else None
        if amount >= 1000000000:
            self.log("[経験値] {} (Lv{}) +{:,} {}".format(name or "(キャラ不明)", lv or "?", amount, src))
        b = c.get("burst")
        if not b or now - b[1] > 3:
            b = [now, now, 0, 0]          # 開始, 最後, 合計, 個数
        b[1] = now
        b[2] += amount
        b[3] += 1
        c["burst"] = b
        if b[2] >= 10000000000:
            c["big_exp_t"] = now          # 報告らしい大きな経験値(合計100億以上)が来た
            c["big_exp_total"] = b[2]
        # 報告ひとまとまりの経験値(20秒あけば区切り)
        if now - c.get("exp_last_t", -99) > 20:
            c["rep_exp"] = 0
        c["rep_exp"] = c.get("rep_exp", 0) + amount
        c["exp_last_t"] = now
        self._muscle_record(c, name, amount, now)
        self._deliv_confirm(c, name, amount, now)

    def note_item_used(self, name, itid, cnt, now):
        """持ち物から品が消えた(07FA 理由0。char_core から呼ぶ)。ファンシーの納品物で、個数が納品の数と同じなら、経験値が来るかの確認待ちに入れる。"""
        if not name or cnt not in ANNIV_FANCY_ITEMS.get(itid, ()):
            return
        pend = [e for e in self.deliv_pend.get(name, []) if now - e[0] <= DELIV_WAIT]
        pend.append([now, itid, cnt])
        self.deliv_pend[name] = pend[-8:]
        self.log("[ファンシー] {}: 納品物が持ち物から消えた アイテム{} ×{}(このあと経験値が来れば納品)".format(name, itid, cnt))

    def _deliv_confirm(self, c, name, amount, now):
        """品が消えた直後(DELIV_WAIT 秒以内)に大きな経験値が来たら、ファンシーの納品1回とみなして記録する。1回の納品で経験値は何十もの通信に分かれて届くので、確認待ちの1件を1回だけ使う。
        記録は ch["deliv"] = [{"t", "id", "n"}](300件まで・md_state.json)。どのミッションの納品かは画面が順番から決める。"""
        pend = self.deliv_pend.get(name)
        if not name or not pend or amount < DELIV_MIN_EXP:
            return
        if c.get("map") in muscle_core.VENUE_MAPS:      # マッスルマーチの会場の中の経験値は、納品の報酬ではない(事前に納品物を用意して、走りながら使う場合の取り違え防止)
            pend.clear()
            return
        pend[:] = [e for e in pend if now - e[0] <= DELIV_WAIT]
        if not pend:
            return
        t, itid, cnt = pend.pop(0)
        ch = self._char(name)
        d = ch.get("deliv")
        if not isinstance(d, list):
            d = ch["deliv"] = []
        d.append({"t": int(t), "id": itid, "n": cnt})
        del d[:-300]
        self.changed = True
        self.log("[ファンシー] {}: 納品 アイテム{} ×{}".format(name, itid, cnt))

    @staticmethod
    def _muscle_clean(ch):
        """v2.58.91〜95 は、走っている間に拾う支援物資(101710〜101715)も報酬として数えていた。保存ずみの記録から外す。"""
        m = ch.get("muscle")
        if not isinstance(m, dict):
            return
        for d in [m.get("items")] + [h.get("items") for h in m.get("hist", [])]:
            if isinstance(d, dict):
                for k in [k for k in d if k.isdigit() and int(k) in MUSCLE_SUPPORT_ITEMS]:
                    del d[k]

    def _muscle_entry(self, c, name, now, create=True):
        """マッスルマーチの報酬の記録(キャラ・サイクルごとに1件)を返す。条件に合わなければ None。
        条件: 会場(rag_fes1 / jro22ani1)で、訓練の時間帯に、チェックポイントのクエストが消えた直後(90秒以内)。
        同じサイクルの報酬は1回の参加にまとめる(経験値は順位に応じて何十もの通信に分かれて届くため)。履歴はキャラごと(md_state.json)。"""
        if not name or c.get("map") not in muscle_core.VENUE_MAPS:
            return None
        if now - self.muscle_cp.get(name, -999) > 90 or not muscle_core.is_hit_window(now):
            return None
        ch = self._char(name)
        m = ch.get("muscle")
        if not isinstance(m, dict):
            m = ch["muscle"] = {"n": 0, "exp": 0, "hist": []}
        m.setdefault("items", {})
        cycle = int(now) // muscle_core.CYCLE
        h = m["hist"]
        if not (h and h[-1].get("cycle") == cycle):
            if not create:
                return None
            h.append({"t": int(now), "cycle": cycle, "exp": 0, "cnt": 0, "items": {}})
            m["n"] += 1
            del h[:-300]
            self.log("[マッスルマーチ] {}: 参加 {}回目".format(name, m["n"]))
        self.changed = True
        return m

    def _muscle_record(self, c, name, amount, now):
        """マッスルマーチの参加を数える(経験値)。Base経験値の合計だけ。"""
        if amount <= 0:
            return
        if now - self.fancy_hunt_t.get(name, -999) <= 15:      # ファンシーの討伐報告の経験値は、マッスルマーチの報酬ではない(報告を先に済ませて、走りながら…の取り違え防止)
            return
        m = self._muscle_entry(c, name, now)
        if m is None:
            return
        e = m["hist"][-1]
        e["exp"] += amount
        e["cnt"] += 1
        e["tx"] = int(now)          # 最後に経験値が届いた時刻(アイテムの報酬は、この後に届く)
        m["exp"] += amount
        for itid, cnt, t in self.muscle_item_pend.pop(name, []):     # 経験値より先に届いていたコイン等
            if now - t <= MUSCLE_ITEM_PRE:
                self._muscle_item_add(m, e, name, itid, cnt)

    def _muscle_item(self, c, name, itid, cnt, now):
        """マッスルマーチの報酬のアイテム(コインなど)を数える。経験値と同じ条件(_muscle_entry)のときだけ。累計は m["items"]、サイクルごとは履歴の items(アイテム番号 → 個数)。
        コインは経験値より先に届くことも、後に届くこともある(実測: 11:08は後・12:28と12:48は同じ秒の直前)。先に届いたものは一時置きして、経験値が届いたときに合流させる。"""
        if not itid or cnt <= 0 or itid in MUSCLE_SUPPORT_ITEMS:
            return
        if not name or c.get("map") not in muscle_core.VENUE_MAPS:
            return
        if now - self.muscle_cp.get(name, -999) > 90 or not muscle_core.is_hit_window(now):
            return                                          # 会場で、チェックポイントが消えた直後の訓練時間帯だけ
        m = self._muscle_entry(c, name, now, create=False)
        e = m["hist"][-1] if m is not None else None
        if e is None or e.get("cnt", 0) <= 0:               # この回の経験値がまだ → 一時置き(走っている間に拾う品は、チェックポイントが消える前なので、ここには来ない)
            pend = [x for x in self.muscle_item_pend.get(name, []) if now - x[2] <= MUSCLE_ITEM_PRE]
            pend.append((itid, cnt, now))
            self.muscle_item_pend[name] = pend[-20:]
            return
        if now - e.get("tx", 0) > MUSCLE_ITEM_WAIT:
            return
        self._muscle_item_add(m, e, name, itid, cnt)

    def _muscle_item_add(self, m, e, name, itid, cnt):
        k = str(itid)
        e.setdefault("items", {})
        e["items"][k] = e["items"].get(k, 0) + cnt
        m["items"][k] = m["items"].get(k, 0) + cnt
        self.log("[マッスルマーチ] {}: 報酬のアイテム {} ×{}".format(name, self.names_item(itid), cnt))

    def names_item(self, itid):
        """動作ログ用: アイテム番号の表示(名前の表は画面側が持っているので番号だけ)"""
        return "ID{}".format(itid)

    def _judge_report(self, c, rep):
        """報告で消えたクエストから、達成していた分だけを数える。
        - 段階があるクエスト: 「完了」段階のIDが消えたものだけ
        - 討伐クエスト(IDが1つ): 経験値の合計と合う組み合わせを選ぶ(1回分の経験値はキャラごとに学習)"""
        import itertools
        name = rep["name"]
        lv = self.char_info.get(name, {}).get("lv")
        sure, unsure, seen = [], [], set()
        for qid in rep["dels"]:
            t = self.title(qid)
            n = nyar_quest_count(t)
            if not n or t in seen:
                continue
            st = self.stages.get(qid, "")
            if st == "進行中":
                continue                      # 未達成のまま片付けられた
            if st == "完了":
                seen.add(t); sure.append((t, n))
            elif (t, n) not in unsure:
                unsure.append((t, n))
        # 同じ名前の「完了」があれば討伐側は捨てる
        unsure = [(t, n) for t, n in unsure if t not in seen]
        ch = self._char(name)
        per = ch.get("exp_per_count")          # このキャラの1回分の実際の経験値(経験値アップ込み)
        exp = c.get("rep_exp", 0)
        chosen = list(unsure)
        if unsure and per:
            target = exp / per - sum(n for _, n in sure)
            best = None
            for r in range(len(unsure) + 1):
                for comb in itertools.combinations(unsure, r):
                    d = abs(sum(n for _, n in comb) - target)
                    if best is None or d < best[0]:
                        best = (d, comb)
            chosen = list(best[1])
        total = sum(n for _, n in sure) + sum(n for _, n in chosen)
        if total and exp and (not unsure or not per):
            ch["exp_per_count"] = exp / float(total)   # 確実な報告から1回分を覚える
        if total:
            skipped = [t for t, _ in unsure if (t, dict(unsure)[t]) not in chosen]
            self._nyar_count(name, total, lv, c, "クエスト報告", " / ".join(t for t, _ in sure + chosen))
            if skipped:
                self.log("[ニャル様] {}: 未達成と判断: {}".format(name, " / ".join(skipped)))

    def _nyar_count(self, name, n, lv, c, src, quest=""):
        now = self.now()
        ws = week_start(now)
        ny = self._char(name).setdefault("nyar", {})
        if ny.get("week") != ws:
            ny.clear()
            ny.update({"week": ws, "count": 0, "log": []})
        ny["count"] += n
        ny["log"].append({"t": int(now), "n": n, "lv": lv, "map": c.get("map", ""), "q": quest})
        del ny["log"][:-200]
        self.changed = True
        self.log("[ニャル様] {}: 報告 {}回分 (今週 {}/{})  {}".format(name, n, ny["count"], NYAR_WEEK_LIMIT, src))

    def _npc_talk(self, key, c, text, now):
        """ニャル様の会話から公式の回数とミッションの状況を読む(いちばん正確)。
        例: [103/420]【アカウントの経験値獲得回数】 / [0/420]【このキャラクターの経験値獲得回数】 / [未受注] 浸食されたゲフェニア 1回目"""
        import re
        t = re.sub(r"\^[0-9a-fA-F]{6}", "", text).strip()
        name = self.name_for(key)
        if not name:
            return
        m = re.match(r"\[(\d+)\s*[／/]\s*(\d+)\]\s*【(アカウント|このキャラクター)の経験値獲得回数】", t)
        ws = week_start(now)
        ny = self._char(name).setdefault("nyar", {})
        if ny.get("week") != ws:
            ny.clear()
            ny.update({"week": ws, "count": 0, "log": []})
        if m:
            n = int(m.group(1))
            if m.group(3) == "アカウント":
                ny["acc_official"] = {"n": n, "t": int(now)}
                self.log("[ニャル様] {}: アカウントの今週の回数(公式) {}/{}".format(name, n, m.group(2)))
            else:
                if ny.get("count") != n:
                    self.log("[ニャル様] {}: このキャラの今週の回数を公式の {} に合わせました(記録は {})".format(name, n, ny.get("count")))
                ny["count"] = n
                ny["official"] = {"n": n, "t": int(now)}
            self.changed = True
            return
        m = re.match(r"\[([^\]]{2,6})\]\s*(.+?)\s*$", t)
        if m and ("回目" in m.group(2) or any(k in m.group(2) for k in ("迷宮", "塔", "殿堂", "次元", "特異点", "別荘", "墓", "不死者", "最後"))):
            ms = ny.setdefault("missions", {})
            if ms.get(m.group(2)) != m.group(1):
                ms[m.group(2)] = m.group(1)
                self.changed = True

    def _set_name(self, key, c, name):
        name = self._claim(name)
        if c.get("name") != name:
            self.log("[MD] この接続のキャラ: {} (AID {})".format(name, c.get("aid")))
        c["name"] = name
        if c["aid"] is not None:
            self.aid_name[c["aid"]] = name
        pend, c["pending"] = c["pending"], []
        for item in pend:
            self._apply(name, item)

    def _queue(self, key, c, item):
        cur = self.currents.get(self._side(key))
        if not c["name"] and cur and c["aid"] is None:
            self._set_name(key, c, cur)   # AIDが来ない接続は、いま遊んでいるキャラの続き
        if c["name"]:
            self._apply(c["name"], item)
        else:
            c["pending"].append(item)
            del c["pending"][:-60]

    def _char(self, name):
        ch = self.chars.get(name)
        if ch is None:
            ch = {"quests": {}, "seen": 0}
            self.chars[name] = ch
            self.log("[MD] 新しいキャラ: {}".format(name))
        return ch

    def _meta(self, qid, remain):
        m = self.quest_meta.get(qid)
        if m is None:
            m = {"title": self.title(qid), "span": 0}
            self.quest_meta[qid] = m
        m["title"] = self.title(qid)
        if remain > m.get("span", 0):
            m["span"] = int(remain)

    def _sync_missions(self, name, ch):
        """ニャル様の会話で覚えたミッション状況を、クエストの最新状態で上書きする
        (会話の内容は次に話しかけるまで更新されないので、古いまま残らないように)"""
        ny = ch.get("nyar") or {}
        ms = ny.get("missions")
        if not ms or ny.get("week") != week_start(self.now()):
            return
        for qid in ch["quests"]:
            t = self.title(qid)
            if not (t.startswith("NLWD") or t.startswith("【報告済】NLWD")):
                continue
            done = t.startswith("【報告済】")
            key = t.replace("【報告済】", "").replace("NLWD", "", 1).strip()
            new = "報告済み" if done else "未報告"
            if ms.get(key) != new and not (not done and ms.get(key) == "報告済み"):
                ms[key] = new
                self.changed = True

    def _apply(self, name, item):
        kind = item[0]
        ch = self._char(name)
        before = set(ch["quests"]) if kind in ("list", "sync", "add", "del") else None
        try:
            self._apply2(name, item, ch)
        finally:
            if kind in ("list", "add", "sync"):
                self._sync_missions(name, ch)
            if before is not None:
                try:
                    now_q = set(ch["quests"])
                    for q in sorted((now_q ^ before)):      # マッスルマーチの順走・逆走の見分け用(チェックポイントが現れる・消える順を動作ログに残す)
                        t_ = self.title(q)
                        if "チェックポイント" in t_:
                            self.log("[マッスルマーチ] {}: {} {} 番号={} ({})".format(name, t_, "現れた" if q in now_q else "消えた", q, kind))
                except Exception:
                    pass
                try:
                    self._anniv_track(ch, before, kind, int(item[2] if kind == "del" else item[-1]), item[1] if kind == "del" else None, name)
                except Exception as e:      # アニバの記録で本体を止めない
                    self.log("[アニバ] 記録に失敗: {}".format(e))

    def _anniv_backfill(self, ch):
        """アニバの記録を付ける前から受けていた分: 同じかたまり(夏美の30件・ファンシーの1ミッション)のうち、一部だけ一覧にあるなら、無いものは報告して終わったとみなす(推定)。
        かたまりは受けるときに全部いっぺんに付くため。1度だけ(anniv がまだ無いキャラ)。"""
        have = set(ch.get("quests", {}))
        groups = [list(range(ANNIV_NAT_FIRST, ANNIV_NAT_FIRST + ANNIV_NAT_COUNT))]
        byM = {}
        for q, m in ANNIV_FANCY_Q.items():
            byM.setdefault(m, []).append(q)
        groups += byM.values()
        t = int(ch.get("seen", 0))
        seen, gone = {}, {}
        for g in groups:
            if not (have & set(g)):
                continue
            for q in g:
                if q in have:
                    seen[str(q)] = t
                else:
                    gone[str(q)] = {"t": t, "by": "sync"}
        if seen or gone:
            ch["anniv"] = {"seen": seen, "gone": gone}

    def _anniv_track(self, ch, before, kind, t, dq=None, name=None):
        """24thの夏美・ファンシーの討伐クエストが「現れた」「消えた(=報告して終わった)」を、キャラごとに覚える。
        seen[クエスト番号] = 初めて見た時刻 / gone[クエスト番号] = {"t": 消えた時刻, "by": "del"(消える通信を見た) か "sync"(一覧から無くなっていた)}。
        一覧の取りこぼしで消えたように見えることもあるので、"sync" は画面で「推定」と出す。受け直して戻ってきたら gone は消す。"""
        now = set(ch["quests"])
        an = ch.get("anniv")
        if an is None and not (now & ANNIV_WATCH) and not (before & ANNIV_WATCH):
            return
        if an is None:
            an = ch["anniv"] = {"seen": {}, "gone": {}}
        seen, gone = an.setdefault("seen", {}), an.setdefault("gone", {})
        for q in now & ANNIV_WATCH:
            k = str(q)
            if k not in seen:
                seen[k] = t
                self.changed = True
            if k in gone:
                del gone[k]
                self.changed = True
        removed = (before - now) & ANNIV_WATCH
        if kind == "del" and dq in ANNIV_WATCH:
            removed.add(dq)      # 一覧に無いまま「消えた」通信が来ても、報告したことは残す
        if name and any(q in ANNIV_FANCY_Q for q in removed):
            self.fancy_hunt_t[name] = self.now()
        for q in removed:
            k = str(q)
            if k not in gone:
                gone[k] = {"t": t, "by": "del" if kind == "del" else "sync"}
                self.changed = True

    def _apply2(self, name, item, ch):
        kind = item[0]
        ch["seen"] = int(item[2] if item[0] == "del" else item[-1])
        self.changed = True
        if kind == "list":
            _, q, now = item
            for qid, act, qnow, end, _hc in q:
                if end <= 0:
                    if self.keep_no_ct(qid):     # ニャル様・イベントのクエストは期限なしでも覚える
                        self._meta(qid, 0)
                        ch["quests"][qid] = {"end": 0, "since": ch["quests"].get(qid, {}).get("since") or int(now), "nlwd": 1}
                    else:
                        ch["quests"].pop(qid, None)
                        if qid not in self.names and qid not in self._unk_logged and qid > 90000:
                            self._unk_logged.add(qid)      # クライアントの表に無いクエスト(夏美の納品などが出てくるかもしれない)。番号を動作ログに残す
                            self.log("[アニバ] {}: 名前の表に無いクエスト {} (討伐数 {}件)".format(name, qid, _hc))
                    continue   # 期限の無いクエストは関係なし
                ref = qnow or now
                self._meta(qid, end - ref)
                old = ch["quests"].get(qid, {})
                ch["quests"][qid] = {"end": int(end),
                                     "since": old.get("since") if old.get("end") == end else int(ref)}
                if old.get("end") == end and old.get("entered"):
                    ch["quests"][qid]["entered"] = old["entered"]     # 受けた瞬間を見ていた分だけ残す(一覧で初めて見たものはいつ受けたか分からない)
        elif kind == "sync":
            _, batch, now = item
            gone = [k for k in ch["quests"] if k not in batch]
            if len(gone) >= 5 and len(gone) == len(ch["quests"]):
                # 一覧に期限つきのクエストが1つも無いのに、記録には5つ以上ある = 一覧の途中までしか読めていない可能性が高い
                # (ログイン直後の通信を取りこぼすとこうなる)。ここで全部消すと週次などのCTが消えるので、記録は残す
                self.log("[MD] {}: 届いた一覧が不自然に少ない(期限つき0件)ので、これまでの記録 {}件 は消さずに残します".format(name, len(gone)))
                gone = []
            for qid in gone:
                if "チェックポイント" in self.title(qid):
                    self.muscle_cp[name] = now          # マッスルマーチ: 「消える」通信を取りこぼして一覧の読み直しで消えた場合も、参加の目印にする
                    self.muscle_diag_until = self.now() + 30
                del ch["quests"][qid]
            self.log("[MD] {}: クエスト一覧を受信 (CT付き {}件)".format(name, len(ch["quests"])))
        elif kind == "add":
            _, (qid, act, qnow, end), now = item
            if "NLWD" in self.title(qid):
                self.log("[ニャル様] {}: クエスト付与 {} (期限 {})".format(name, self.title(qid), _fmt(end) if end > 0 else "なし"))
            if end <= 0 and self.keep_no_ct(qid):
                self._meta(qid, 0)
                ch["quests"][qid] = {"end": 0, "since": int(now), "nlwd": 1}
            if end > 0:
                ref = qnow or now
                self._meta(qid, end - ref)
                ch["quests"][qid] = {"end": int(end), "since": int(ref), "entered": int(ref)}   # entered = 受けた瞬間を見た(MD なら入場した日時)
                self.log("[MD] {}: {} → {}".format(name, self.title(qid), _fmt(end)))
                if "入場時間制限" in self.title(qid):      # 入場の記録のあとに届いた入場制限で、直前(60秒以内)の入場の MD の名前を見直す
                    for cc in list(self.conn.values()):
                        if cc.get("name") == name:
                            self.md_name(cc)      # 名前が空の MD(ネバーエンドタワーなど)は、いまのクエストから名前を決めて覚える
                    for h in reversed(self.history):
                        if now - h.get("t", 0) > 60:
                            break
                        if h.get("char") == name and "@" in (h.get("map") or ""):
                            h["md"] = self._md_by_quest(ch, name, h.get("md") or "", h.get("t") or now)
                            if not h["md"]:
                                h["md"] = self.md_auto.get("@" + h["map"].split("@", 1)[1], "")
        elif kind == "del":
            qid, now = item[1], item[2]
            if "NLWD" in self.title(qid):
                self.log("[ニャル様] {}: クエスト終了 {}".format(name, self.title(qid)))
                cc = self.conn.get(item[3]) if len(item) > 3 else None
                if cc is not None and now - cc.get("big_exp_t", -99) <= 15:
                    rep = cc.get("report") or {"name": name, "dels": [], "t": now}
                    cc["report"] = rep
                    rep["dels"].append(qid)
                    rep["t"] = now
            if "チェックポイント" in self.title(qid):
                self.muscle_cp[name] = now          # マッスルマーチ: 参加の記録の目印(経験値が来る約8秒前に消える)
                self.muscle_diag_until = self.now() + 30
            if ch["quests"].pop(qid, None) is not None:
                self.log("[MD] {}: {} が消えました(また入れる)".format(name, self.title(qid)))
        elif kind == "enter":
            _, m, now = item
            conn_md, best = "", -1
            for cc in self.conn.values():
                if cc["name"] == name and cc["md"] and cc.get("md_t", 0) >= best:      # いちばん新しく MD の名前を受けた接続のものを使う(古い接続の名前を拾わない)
                    conn_md, best = cc["md"], cc.get("md_t", 0)
            conn_md = self._md_by_quest(ch, name, conn_md, now)
            if not conn_md:
                conn_md = self.md_auto.get("@" + m.split("@", 1)[1], "")      # 名前が空で届く MD は、前に覚えた名前(入場制限のクエストから決めたもの)
            self.history.append({"char": name, "map": m, "md": conn_md, "t": int(now)})
            del self.history[:-HISTORY_MAX]
            self.log("[MD] {} がMDに入りました: {}".format(name, m))
        elif kind == "move":
            _, m, prev, op, now = item
            self.log("[MD移動] {}: {} → {}{} (0x{:04X})".format(
                name, prev, m, "(同じマップ)" if m == prev else "", op))


def _fmt(t):
    import datetime as dt
    return dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=9))).strftime("%m/%d %H:%M")
