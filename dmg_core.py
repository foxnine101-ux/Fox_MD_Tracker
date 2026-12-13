# -*- coding: utf-8 -*-
"""
被ダメージの記録(だれの・どの技で・どれくらい受けたか)。

  0x08C8  通常攻撃   src(4) target(4) 時刻(4) 速度(4) 速度(4) ダメージ(4) SP(1) ヒット数(2) 種類(1) 左手(4)
  0x01DE  スキル     スキルID(2) src(4) target(4) 時刻(4) 速度(4) 速度(4) ダメージ(4) Lv(2) ヒット数(2) 種類(1)
  0x09FD/0x09FE/0x09FF  まわりに出てきたもの(モンスターなど)。名前は決まった位置から最後まで(長さは名前しだい)
                        jRO の実際の通信で確かめた位置: 09FD=90 / 09FE=83 / 09FF=84
  0x0095/0x0A30         名前の返事(ID + 名前)
  0x0ADF                名前の返事(新しい形: ID + グループID + 名前)

自分あて(target が自分のアカウントID)だけを数える。
MDごと・キャラごとに「相手|技」でまとめて、回数・最大・合計・最後の時刻を覚える。

あとで直せるように:
  - seen  … 受けたスキルの番号ごとのまとめ(名前がわからない技を見つける・名前を付ける用)
  - fix   … 手で付けたスキル名(スキル名の手直し.json)。ラトリオのデータより優先
  - raw   … 通信そのもの(16進)と読み取った値。通信の形が合っているか確かめる用

種類と属性(skill_info.json = rAthena のスキルデータから。通信には入っていないので技の番号から決める):
  - 魔法 / 固定 / 物理 は技で決まる。モンスターの通常攻撃は 物理・無属性
  - 物理の近接/遠距離は、当たったときの距離(3セルより遠いと遠距離)で決まる。
    罠・射程3以下の技など技だけで決まるものはそれで、ほかは位置の通信から距離を出して決める(推定)
  - 「武器」属性の技は、モンスターが使うと無属性
"""
import map_ledger
import json
import re
import unicodedata
import struct
import time
from collections import deque

OP_ACT = 0x08C8
OP_SKILL = 0x01DE
OP_SPAWN = (0x09FD, 0x09FE, 0x09FF)
SPAWN_NAME_AT = {0x09FD: 90, 0x09FE: 83, 0x09FF: 84}   # 名前が始まる位置(その前は HP・ボスかどうか・体の見た目)
OP_NAME = 0x0095
OP_NAME_ALL = 0x0A30
OP_NAME_TITLE = 0x0ADF
OP_POS = {0x0086: "相手が動いた", 0x0087: "自分が動いた", 0x0088: "止まった", 0x01FF: "飛ばされた",
          0x0091: "マップ移動", 0x0092: "マップ移動(サーバー)", 0x0AC7: "マップ移動(サーバー2)", 0x02EB: "ログイン位置", 0x0080: "消えた"}
# 位置の読み方(jRO の実際の通信で確かめたもの)
#   0087 自分の移動 [時刻 4][移動 6]      0088/01FF [ID 4][x 2][y 2]      0091 [マップ名 16][x 2][y 2]
#   09FF/09FE 位置は 63 から3バイト   09FD 移動は 66 から6バイト・開始時刻は 37・速さは 13
SPAWN_POS_AT = {0x09FE: 63, 0x09FF: 63}
SPAWN_MOVE_AT = 66
SPAWN_TICK_AT = 37
NEAR = 3                # これ以下(セル)なら近接
SELF_SPEED = 150        # 自分の歩く速さ(ミリ秒/セル)。わからないのでふつうの値
# 状態異常(自分の頭の上のアイコン)と、ダメージの無い技
#   0983 [番号2][ID4][オン1][全体4][残り4][値4×3]  043F [番号2][ID4][オン1][残り4][値4×3]  0196 [番号2][ID4][オン1]
#   0229 [ID4][体の状態2][健康の状態2][効果4][PK1]   (石化・凍結・スタン・睡眠 / 毒・呪い・沈黙・混乱・暗闇・出血・猛毒・恐怖)
#   09CB [技2][Lv4][相手ID4][使った人ID4][結果1]  011A [技2][Lv2][相手ID4][使った人ID4][結果1]
#   07FB [使った人4][相手4][x2][y2][技2][属性4][詠唱時間4][..]   (詠唱開始)
OP_ICON = {0x0983: 9, 0x043F: 9, 0x0196: 9}     # 値: オン/オフの位置は 8
# エナジーコート(rAthena の EFST_ENERGYCOAT = 31)。かかっている間の被ダメ(物理・魔法)は SP の残りに応じて 6〜30% 減る
# (rAthena battle.cpp: リニューアルでは BF_WEAPON/BF_MAGIC が対象。固定ダメージなど種類のわからない攻撃は判定しない)
EFST_ENERGYCOAT = 31
# エナジーコートで軽減できないと、実機で確かめた技の番号(回数にも数えず「不明」扱い)。いまは空。
# 調べた結果(rAthena の skill_db / battle.cpp・2026-11-29): 軽減されないのは種類が Misc の技(キリングオーラ783・トラップ類・演奏/ダンス・
# 銭投げ・ワイドブラッド722 など)で、これは skill_info.json で「固定(X)」になっているので、もともと判定の外。
# アースクエイク653 は種類が Magic なので、ソース上は軽減される(旧クライアント=非リニューアルは物理だけが対象)。jRO で効かないと確かめたらここに足す
COAT_EXEMPT = set()
OP_OPT = 0x0229
OP_USE = {0x09CB: "<HiIIb", 0x011A: "<HhIIb"}
OP_CAST = 0x07FB
# 技の設置物(地面に置く技: ライトニングランド・Mストームガストなど)の出現 [op2][長さ2][設置物ID4][置いた人ID4][x2][y2][種類4]…
# 設置物の技の当たり(01DE)は、使った人が設置物IDになる → 置いた人の名前で記録する(jRO のリプレイで確認)
OP_UNIT = 0x09CA
# アイコン番号(rAthena の EFST_*) → 名前。状態異常・弱体化だけ
AILMENT_ICON = {
    875: "石化", 880: "石化", 876: "凍結", 877: "スタン", 878: "睡眠", 881: "火傷", 882: "拘束",
    883: "毒", 884: "呪い", 885: "沈黙", 886: "混乱", 887: "暗闇", 124: "出血", 890: "猛毒", 891: "恐怖",
    435: "深い眠り", 470: "ハウリング(マンドラゴラ)", 437: "冷凍", 351: "フロストミスティ",
    50: "武器脱衣", 51: "盾脱衣", 52: "鎧脱衣", 53: "兜脱衣", 420: "アクセ脱衣",
    8: "クァグマイア", 282: "スローキャスト", 286: "致命傷", 22: "レックスエーテルナ", 354: "マーシュオブアビス",
    45: "アンクルスネア", 129: "スパイダーウェブ", 737: "火傷",
    637: "回復不可", 1205: "深い暗闇", 1206: "深い沈黙", 1207: "倦怠", 1208: "凍傷", 1209: "気絶",
    1210: "感電", 1211: "結晶化", 1212: "発火", 1213: "不運", 1214: "致死毒", 1215: "憂鬱", 1216: "聖火",
}
OPT1_NAMES = {1: "石化", 2: "凍結", 3: "スタン", 4: "睡眠", 6: "石化", 7: "火傷", 8: "拘束"}
OPT2_NAMES = {0x0001: "毒", 0x0002: "呪い", 0x0004: "沈黙", 0x0008: "混乱", 0x0010: "暗闇", 0x0040: "出血",
              0x0080: "猛毒", 0x0100: "恐怖"}
CAUSE_SEC = 3           # 状態異常になる前この秒数以内に受けた技を「原因」とみなす
OP_VANISH, OP_PARAM, OP_REVIVE = 0x0080, 0x00B0, 0x0148     # 消えた(自分で理由1=死亡)・パラメータの変化(変数5=いまのHP・6=最大HP)・蘇生
DEATH_MAX = 100         # 死亡の記録の数
DEATH_SEC = 10.0        # 死亡の前にさかのぼる秒数(被ダメ・HP)
OPS = ({OP_VANISH, OP_PARAM, OP_REVIVE, OP_ACT, OP_SKILL, OP_NAME, OP_NAME_ALL, OP_NAME_TITLE, OP_OPT, OP_CAST, OP_UNIT} | set(OP_SPAWN) | set(OP_POS)
       | set(OP_ICON) | set(OP_USE))
POS_RAW_MAX = 60        # 位置の通信(距離で近接/遠距離を決めるための下調べ用)
UNKNOWN_NAME = "名前不明"
NO_NAME = "名前の無い相手"   # 名前が「#」から始まるもの(「#」の前が空)
RING_MAX = 400          # 名前がわからない相手を調べる用に、接続ごとに覚えておく最近の通信の数

RECENT_MAX = 300
MOBS_MAX = 20000
CLS_MAX = 8000          # ゲームのモンスター番号と名前の対応を覚える数の上限
PLAYERS_MAX = 5000       # モンスターとして見かけた名前を覚える数の上限
SAMPLE_MAX = 8          # 確かめ用に動作ログへ出す数(通信の種類ごと)
RAW_MAX = 150           # 確認用データに残す数(通信の種類ごと・新しいものを残す)
RAW_UNKNOWN_MAX = 300   # 名前がわからない技の通信は別に多めに残す


def good_name(s):
    """名前として読める文字だけか(化けた文字・制御文字・外字があればダメ)。"""
    if not s or len(s) > 24:
        return False
    for ch in s:
        o = ord(ch)
        if o < 0x20 or 0x7F <= o <= 0x9F or 0xE000 <= o <= 0xF8FF or o == 0xFFFD:
            return False
    return True


def shown_name(s):
    """まとめる用の名前。「#」より後ろ(討伐数を数えるサブクエ用の個体番号など)を外す
    (「暴食の変異Hプードル#4」→「暴食の変異Hプードル」)。番号ごとに行が分かれないようにする。"""
    if s and "#" in s:
        return s.split("#", 1)[0].strip() or NO_NAME
    return s


def _cstr(b):
    """名前の24バイトを文字にする。名前ではなさそうなら None。"""
    b = b.split(b"\x00", 1)[0]
    for raw in (b, b[:-1]):             # 長い名前はサーバーが途中(2バイト文字の真ん中)で切ることがある
        for enc in ("utf-8", "cp932"):    # ふつうは cp932。UTF-8 として正しく読めるときだけ UTF-8
            try:
                s = raw.decode(enc)
            except UnicodeDecodeError:
                continue
            if good_name(s):
                return s
    return None


def _posdir(b):
    return (b[0] << 2) | (b[1] >> 6), ((b[1] & 0x3F) << 4) | (b[2] >> 4)


def _movedata(b):
    return ((b[0] << 2) | (b[1] >> 6), ((b[1] & 0x3F) << 4) | (b[2] >> 4),
            ((b[2] & 0x0F) << 6) | (b[3] >> 2), ((b[3] & 0x03) << 8) | b[4])


def where_at(p, tick):
    """p = [x0, y0, x1, y1, 開始時刻, 速さ] の、時刻 tick での位置(歩き途中なら途中の位置)。"""
    x0, y0, x1, y1, st, spd = p
    if not st or not tick or (x0, y0) == (x1, y1):
        return x1, y1
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    total = spd * (max(dx, dy) + 0.4 * min(dx, dy))     # ななめは 1.4 倍かかる
    f = (tick - st) / total if total > 0 else 1
    if f >= 1:
        return x1, y1
    if f <= 0:
        return x0, y0
    return round(x0 + (x1 - x0) * f), round(y0 + (y1 - y0) * f)


def _named(skill):
    """名前の付いた技か(「通常攻撃」や、名前が分からない「スキル717」は、相手をしぼる手がかりにならない)。"""
    return bool(skill) and skill != "通常攻撃" and not re.match(r"^スキル\d+$", skill)


def _merge(x, v):
    """記録の行 v を x にまとめる [回数, 合計, 最大, 最後, ヒット, 近接の合計, 遠距離の合計, 最新のダメージ]
    (前の版の行は5つか7つ。[7] 最新のダメージ は足さずに、新しいほうを残す)"""
    while len(x) < len(v):
        x.append(0)
    newer = v[3] >= x[3]
    x[0] += v[0]; x[1] += v[1]; x[2] = max(x[2], v[2]); x[3] = max(x[3], v[3]); x[4] += v[4]
    for i in range(5, min(len(v), 7)):
        x[i] += v[i]
    if len(v) > 7 and v[7] and (newer or not x[7]):
        x[7] = v[7]
    for i in (8, 9, 10, 11):                # [8]=エナジーコートがかかっていた回数 [9]=軽減できる種類の攻撃を受けた回数 [10]=かかっていたときのダメージ合計 [11]=かかっていないときのダメージ合計
        if len(v) > i:
            while len(x) <= i:
                x.append(0)
            x[i] += v[i]


def load_skill_info(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    except Exception:
        return {}


# 資料で確かめた「M〇〇」(モンスター専用)の定義。コロコロラグナロク「MOB専用スキルについて」(https://www.kopeya.jp/korokororo/category42/)と、実測(736)
VERIFIED = {736: "念属性固定の地面設置範囲魔法(通常スキルのサイキックウェーブとは別物)", 173: "消費したHPと同量の火属性ダメージ・魔法扱い(属性耐性・種族耐性・DEFを貫通)",
            737: "非設置の聖属性範囲魔法"}


# モンスターが使う技(公式サイトの「使うスキル」の名前)→ 受ける状態異常(画面の状態異常の名前)。名前から読み取れるものと、
# コロコロラグナロク「MOB専用スキルについて」(https://www.kopeya.jp/korokororo/category42/)に書かれているものだけ。「警戒」(まだ受けていないが、この場所の敵が使う)に使う。
SKILL_AILMENT = {
    "ポイズンアタック": ["毒"], "ポイズンブロー": ["毒"], "スタンアタック": ["スタン"], "ワイドスタン": ["スタン"], "カースアタック": ["呪い"], "ワイドカース": ["呪い"],
    "ワイドストーン": ["石化"], "ストーンカース": ["石化"], "ペトリファイアタック": ["石化"], "サイレンスアタック": ["沈黙"], "ワイドサイレンス": ["沈黙"],
    "ブラインドアタック": ["暗闇"], "砂まき": ["暗闇"], "スリープアタック": ["睡眠"], "ワイドスリープ": ["睡眠"], "サンドマン": ["睡眠"],
    "ワイドコンフューズ": ["混乱"], "ワイドフリーズ": ["凍結"], "ブリーディングアタック": ["出血"], "ワイドブリーディング": ["出血"], "ハルシネーション": ["幻覚"],
    "Mハウリングオブマンドラゴラ": ["ハウリング(マンドラゴラ)"], "ドラゴンフィアー": ["スタン", "混乱", "沈黙", "出血"], "スローキャスト": ["スローキャスト"],
    "ワイドクリティカルウーンズ": ["致命傷"], "致命的な傷": ["致命傷"], "ストリップヘルム": ["兜脱衣"], "ストリップウェポン": ["武器脱衣"],
    "ストリップシールド": ["盾脱衣"], "フルストリップ": ["武器脱衣", "盾脱衣", "鎧脱衣", "兜脱衣"], "ホールドウェブ": ["スパイダーウェブ"], "アンクルスネア": ["アンクルスネア"],
    "レックスエーテルナ": ["レックスエーテルナ"], "ブレイクアーマー": ["装備破壊"], "ブレイクヘルム": ["装備破壊"], "ブレイクシールド": ["装備破壊"], "ウェポンブレイカー": ["装備破壊"],
    "ダークブレッシング": ["HPを1に(コーマ)"], "メンタルブレイカー": ["SP減少"], "オールステータスダウン": ["ステータスダウン"],
}


# 記録の状態異常の名前(通信のアイコンから付けた名前)→ ラトリオの名前。ゲームの表示名と違うものは、意味が近い推定の対応(est)
AIL_LABEL = {"暗闇": ("暗黒", False), "深い暗闇": ("漆黒", True), "深い沈黙": ("静寂", True), "倦怠": ("無気力", True), "致死毒": ("強毒", True), "不運": ("不幸", True)}
RAT_AIL = {"毒", "スタン", "凍結", "呪い", "暗黒", "睡眠", "沈黙", "混乱", "出血", "石化", "冷凍", "氷結", "発火", "恐怖", "深い眠り", "魅了", "狂乱", "無気力", "漆黒",
           "強毒", "激流", "憂鬱", "静寂", "火災", "急冷", "結晶化", "不幸"}


def ail_label(name):
    """状態異常の名前 → (ラトリオの名前, 推定の対応か)。ラトリオに無ければ ("", False)。"""
    if name in RAT_AIL:
        return name, False
    return AIL_LABEL.get(name, ("", False))


def load_json(path, conv=None):
    """skill_hits.json・skill_counter.json など、無ければ空の辞書。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return conv(d) if conv else d
    except (OSError, ValueError):
        return {}


def load_mob_ids(path):
    """mob_ids.json(ゲームのモンスター番号 → ID名。tools/make_mob_ids.py)。無ければ空。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return {int(k): v for k, v in d.items()}
    except (OSError, ValueError):
        return {}


def load_mob_info(path):
    """モンスターの名前 -> {lv, hp, race, size, ele, boss}(mob_info.json = ラトリオのデータから)。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def load_skill_names(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    except Exception:
        return {}


class DmgCore(object):
    def __init__(self, md, skill_names=None, log=None, fix=None, info=None, efix=None, mobs=None):
        self.md = md                        # md_core.MDCore(キャラ名・いる場所・自分のIDを借りる)
        self.skills = skill_names or {}     # ラトリオのデータ(番号 -> 名前)
        self.fix = dict(fix or {})          # 手で付けた名前(番号 -> 名前)。こっちが優先
        self.info = info or {}              # 番号 -> [種類, 属性, 射程, 印](skill_info.json)
        self.efix = dict(efix or {})        # 手で直した種類・属性(番号 -> {"ele":, "kind":})。こっちが優先
        self.mobs = mobs or {}              # モンスターの名前 -> {lv, hp, race, size, ele, boss}(mob_info.json)
        self.official = None                # ro_official.Official(公式サイトから集めた、この PC だけのデータ)。あれば mob_info より優先
        self._bc = {}                       # 借りた定義の覚え(borrow)
        self.hits_info = {}                 # 番号 -> 1回で当たるヒット数(skill_hits.json。ラトリオの定義で数が決まっているものだけ)
        self.ail_counter = {}               # ラトリオの名前の状態異常 -> 耐性が付く装備・カード(ail_counter.json)
        self.counter = {}                   # 技の名前 -> 軽減する装備・カード(skill_counter.json。ラトリオの説明文から)
        self.mob_ids = {}                   # ゲームのモンスター番号(クラス) -> ID名(同梱の mob_ids.json。公式ツールの ID と同じ)
        self.cls_name = {}                  # ゲームのモンスター番号 -> 通信で見えた名前(出現パケットから覚える。この対応が「結びつけ」)
        self.mob_seen = {}                  # 場所(MD) -> {見かけたモンスターの名前: 最後に見た時刻}(公式の情報を集める名簿)
        self.links = []                     # 手で結びつけた「ID○○ → 名前」を、次からも自動にする決まり [{where, skills, name}]
        self.id_used = set()                # 名前がわからず「ID○○」で記録した相手(あとで名前がわかったら付けかえる)
        self.seen = {}                      # "番号" -> {n, max, last, where, src, lv}
        self.raw = {}                       # "08C8"/"01DE"/"unknown" -> [{t, char, where, hex, ...}]
        self.gear = None                    # キャラ名 -> いまの装備のまとめ(char_core.CharCore.gear_profile)
        self.sets = {}                      # 装備セットID -> {"p": まとめ, "first": 時刻, "last": 時刻, "n": 回数}
        self.gstats = {}                    # キャラ -> MD -> 装備セットID -> "相手|技" -> 行(stats と同じ形)
        self.ails = {}                      # キャラ -> MD -> "状態異常|相手|技" -> [回数, 最後]
        self.acts = {}                      # キャラ -> MD -> "相手|技" -> [回数, 最後](ダメージの無い技)
        self.active = {}                    # 接続 -> いまかかっている状態異常の名前の集まり
        self.coat_on = {}                   # 接続 -> エナジーコートがかかっているか(アイコンの通信から。見えていなければ無し)
        self.last_act = {}                  # 接続 -> 最後に受けた技 (時刻, 相手, 技)
        self.pos = {}                       # ID -> [x0, y0, x1, y1, 開始時刻, 速さ](いるマップの中だけ)
        self.me = {}                        # 接続 -> 自分の [x0, y0, x1, y1, 開始時刻, 速さ]
        self.speed = {}                     # 接続 → 自分の歩く速さ(ミリ秒/マス。00B0 変数0 が届いたら)
        self.on_pos = None                  # 自分の位置が変わったら呼ぶ (接続, キャラ, マップ, x, y, ワープか)。マップの DB(map_db)用
        self.on_hit = None                  # 被ダメ1件ごとに呼ぶ (接続, recent と同じ形)
        self.on_ail = None                  # 状態異常にかかったら呼ぶ (接続, キャラ, 状態異常)
        self.log = log or (lambda *a: None)
        self.names = {}                     # 相手のID -> 名前
        self.spawn_kinds = {}                     # (接続, ID) -> 出現の種類(5 = モンスター。0 = プレイヤー など)
        self.monnames = set()               # モンスター(種類5)として見かけた名前(ダメージの無い技の相手を残すかの判断用)
        self.units = {}                     # 技の設置物のID -> 置いた人のID
        self.ring = {}                      # 接続 -> 最近の通信 [(op, 先頭)](名前がわからない相手を調べる用)
        self.stats = {}                     # キャラ -> MD -> "相手|技" -> [回数, 合計, 最大, 最後, ヒット数合計]
        self.recent = []                    # 最近の被ダメ
        self.deaths = []                    # 死亡の記録 [{t, char, where, hp, hits[], trace[], over, cause, revive}](自分の 0080 理由=1 が合図。2026-12-06 に実機で確認)
        self._dth = {}                      # 接続 -> {"seq": 通信の順番, "hp": [(順番, 時刻, HP)], "hits": [(順番, 時刻, 相手, 技, ダメージ, ヒット数)], "maxhp": 最大HP}
        self.samples = {}
        self.changed = False
        self.on_event = None                # (種類, 接続, 中身) を受け取る関数(loc_core の道のり記録。"hit" / "ail" / "mob")。無ければ何もしない

    def _emit(self, kind, key, d):
        if self.on_event is not None and key is not None:
            try:
                self.on_event(kind, key, d)
            except Exception:
                pass

    # ---------------- 保存 ----------------
    def snapshot(self):
        return {"stats": self.stats, "recent": self.recent[-RECENT_MAX:], "seen": self.seen,
                "sets": self.sets, "gstats": self.gstats, "ails": self.ails, "acts": self.acts,
                "mob_seen": self.mob_seen, "links": self.links, "cls_name": self.cls_name, "monnames": sorted(self.monnames)[-PLAYERS_MAX:],
                "deaths": self.deaths[-DEATH_MAX:]}

    def restore(self, d):
        if d:
            self.stats = d.get("stats") or {}
            self.recent = d.get("recent") or []
            self.deaths = d.get("deaths") or []
            self.seen = d.get("seen") or {}
            self.sets = d.get("sets") or {}
            self.gstats = d.get("gstats") or {}
            self.ails = d.get("ails") or {}
            self.acts = d.get("acts") or {}
            self.mob_seen = d.get("mob_seen") or {}
            self.links = d.get("links") or []
            self.monnames = set(d.get("monnames") or [])
            self.cls_name = {int(k): v for k, v in (d.get("cls_name") or {}).items()}
            # 「ID○○」のままの相手は、名前がわかったら付けかえられるように覚えておく
            for per_char in self.stats.values():
                for dd in per_char.values():
                    for k in dd:
                        who = k.split("|")[0]
                        if who.startswith("ID") and who[2:].isdigit():
                            self.id_used.add(int(who[2:]))
            self._fix_bad_names()
            self._fix_hash_names()

    def _fix_bad_names(self):
        """前の版で化けたまま記録した相手の名前を「名前不明」にまとめる。"""
        for per_char in self.stats.values():
            for d in per_char.values():
                for k in list(d):
                    who, _, skill = k.partition("|")
                    if who and not good_name(who):
                        v = d.pop(k)
                        nk = UNKNOWN_NAME + "|" + skill
                        if nk in d:
                            x = d[nk]
                            _merge(x, v)
                        else:
                            d[nk] = v
                        self.changed = True
        for r in self.recent:
            if r.get("src") and not good_name(r["src"]):
                r["src"] = UNKNOWN_NAME
                self.changed = True
        for v in self.seen.values():
            if v.get("src") and not good_name(v["src"]):
                v["src"] = UNKNOWN_NAME

    def _fix_hash_names(self):
        """前の版で「#」の後ろまで付けて記録した相手を、画面に出る名前にまとめる(1匹ずつ分かれていたのを1行に)。"""
        olds = set()
        for per_char in self.stats.values():
            for d in per_char.values():
                olds.update(k.split("|")[0] for k in d if "#" in k.split("|")[0])
        for per_char in self.acts.values():
            for d in per_char.values():
                olds.update(k.split("|")[0] for k in d if "#" in k.split("|")[0])
        for per_char in self.ails.values():
            for d in per_char.values():
                olds.update(k.split("|")[1] for k in d if "#" in k.split("|")[1])
        for r in self.recent:
            if "#" in (r.get("src") or ""):
                olds.add(r["src"])
        for old in olds:
            self._rename_who(old, shown_name(old))

    def rename_char(self, old, new):
        """キャラの名前を付けかえる(サーバーを分ける前の記録を「名前@サーバー」へ引き継ぐ用)。"""
        for d in (self.stats, self.gstats, self.ails, self.acts):
            if old not in d:
                continue
            if new not in d:
                d[new] = d.pop(old)
            else:                                        # 両方あれば、新しい方に無い場所だけ足す
                for where, v in d.pop(old).items():
                    d[new].setdefault(where, v)
        for r in self.recent + self.deaths:
            if r.get("char") == old:
                r["char"] = new
        for s in self.sets.values():
            if s.get("char") == old:
                s["char"] = new
        self.changed = True

    def drop_legacy_sets(self):
        """古い版が作った、全部の場所がそろっていない装備の記録(IDが「毒|地20…」のような中身の要約)を消す。いまの版は、全部そろった装備セットのときだけ記録する。
        消した装備セットの数を返す(被ダメの総数・相手と技ごとの集計は変えない。装備セットごとの内訳だけが減る)。"""
        def old(k):
            return "|" in str(k)
        gone = [k for k in self.sets if old(k)]
        for k in gone:
            del self.sets[k]
        for per_char in self.gstats.values():
            for sets in per_char.values():
                for k in [k for k in sets if old(k)]:
                    del sets[k]
        for r in self.recent:
            if old(r.get("gear")):
                r["gear"] = ""
        if gone:
            self.changed = True
        return len(gone)

    def remap_sets(self, mapping):
        """装備セットの ID を付けかえる(前の版の「キャラ:中身」→ 共通の 装備セット+シャドウセット)。同じになった行はまとめる。"""
        if not mapping:
            return
        for old, new in mapping.items():
            if old == new or old not in self.sets:
                continue
            o = self.sets.pop(old)
            n = self.sets.get(new)
            if n is None:
                self.sets[new] = o
            else:
                n["n"] = n.get("n", 0) + o.get("n", 0)
                n["first"] = min(n.get("first") or o.get("first") or 0, o.get("first") or n.get("first") or 0)
                if (o.get("last") or 0) > (n.get("last") or 0):
                    n.update(last=o.get("last"), p=o.get("p"), char=o.get("char"))
        for per_char in self.gstats.values():
            for sets in per_char.values():
                for old in [k for k in sets if k in mapping and mapping[k] != k]:
                    rows = sets.pop(old)
                    tgt = sets.setdefault(mapping[old], {})
                    for k, v in rows.items():
                        if k in tgt:
                            _merge(tgt[k], v)
                        else:
                            tgt[k] = v
        for r in self.recent:
            if r.get("gear") in mapping:
                r["gear"] = mapping[r["gear"]]
        self.changed = True

    def raw_snapshot(self):
        return {"note": "被ダメの通信の確認用。形が合っているか確かめるときに使います(自動で上書きされます)",
                "skill_names": len(self.skills), "fix": self.fix, "raw": self.raw}

    # ---------------- スキル名 ----------------
    def skill_name(self, skid):
        if not skid:
            return "通常攻撃"
        return self.fix.get(skid) or self.skills.get(skid) or "スキル{}".format(skid)

    def distance(self, key, src, tick):
        """攻撃した相手と自分の距離(セル)。わからなければ None。"""
        a, m = self.pos.get(src), self.me.get(key)
        if not a or not m:
            return None
        ax, ay = where_at(a, tick)
        mx, my = where_at(m, tick)
        return max(abs(ax - mx), abs(ay - my))

    def classify(self, skid, lv=0):
        """技の (種類, 属性)。手で直したものがあればそれ。"""
        kind, ele = self._classify(skid, lv)
        fx = self.efix.get(skid) or {}
        return fx.get("kind") or kind, fx.get("ele") or ele

    def set_attr(self, skid, ele, kind):
        """技の属性・種類を手で直す(空なら自動に戻す)。"""
        fx = {k: v for k, v in (("ele", ele), ("kind", kind)) if v}
        if fx:
            self.efix[skid] = fx
        else:
            self.efix.pop(skid, None)
        for r in self.recent:
            if r.get("skid") == skid:
                k2, e2 = self.classify(skid, r.get("lv") or 0)
                if not (r.get("est") and k2 == "物理"):
                    r["kind"] = k2
                r["ele"] = e2
        self.changed = True

    def _classify(self, skid, lv=0):
        """技の (種類, 属性)。種類: 魔法/固定/物理・近接/物理・遠距離/物理(距離しだい)/""(不明)"""
        if not skid:
            return "物理", "無"                  # モンスターの通常攻撃
        inf = self.info.get(skid)
        if not inf:
            inf = self.borrow(skid)[0]               # モンスター専用の「M〇〇」は、同じ名前の通常スキルから借りる
        if not inf:
            return "", ""
        t, ele, rng, mark = inf
        if isinstance(ele, list):
            ele = ele[lv - 1] if 0 < lv <= len(ele) else "/".join(dict.fromkeys(ele))
        if "I" in mark:
            ele = "属性なし"
        elif ele in ("武器", "付与"):
            ele = "無"                           # モンスターの武器の属性は無
        if t == "M":
            return "魔法", ele
        if t == "X":
            return "固定", ele
        if t != "W":
            return "", ele
        if "T" in mark or "S" in mark:
            return "物理・近接", ele
        if "L" in mark:
            return "物理・遠距離", ele
        r = max(rng) if isinstance(rng, list) else rng
        if 0 < r < 4:                            # 射程3以下 → 3セル以内でしか当たらない
            return "物理・近接", ele
        return "物理", ele

    def borrow(self, skid):
        """定義の無い「M〇〇」(モンスター専用)の技の定義を、「M」を外した同じ名前の通常スキルから借りる。
        種類・属性は同じことが多い(威力・範囲・詠唱は違うので、借りない)。(定義, 借りた元の番号) / (None, 0)"""
        nm = self.skill_name(skid)
        if not nm.startswith("M") or len(nm) < 2:
            return None, 0
        ck = (skid, nm)
        r = self._bc.get(ck)
        if r is None:
            r = (None, 0)
            for k, n in self.skills.items():
                if n == nm[1:] and k in self.info and self.info[k][0] in ("M", "W"):
                    r = (self.info[k], k)
                    break
            self._bc[ck] = r
        return r

    def borrow_state(self, skid):
        """「M〇〇」(モンスター専用)の定義を、「M」を外した同じ名前の通常スキルと比べる。
        {"state": 借り/確定/一致/食い違い/"" , "base": 元の番号, "hits_exp": 通常スキルのヒット数, "hits_meas": 通信で実測した 1回あたりのヒット数, "uses": 回数}
          借り   … 定義が無いので、通常スキルの種類・属性を借りている
          確定   … 借りていて、ヒット数(通常スキルで数が決まっているもの)が実測と合った(3回以上)
          一致   … 自分の定義がもともとあって、通常スキルの種類・属性と同じ
          食い違い … 自分の定義と通常スキルの種類・属性が違う(rAthena 由来の定義が jRO と違う可能性)"""
        out = {"state": "", "base": 0, "hits_exp": None, "hits_meas": None, "uses": 0}
        nm = self.skill_name(skid)
        if not skid or not nm.startswith("M") or len(nm) < 2:
            return out
        base = 0
        for k, n in self.skills.items():
            if n == nm[1:] and k in self.info and self.info[k][0] in ("M", "W"):
                base = k
                break
        if not base:
            return out
        uses = hits = 0
        for per_char in self.stats.values():
            for rows in per_char.values():
                for k, v in rows.items():
                    if k.endswith("|" + nm) and len(v) >= 5:
                        uses += v[0]
                        hits += v[4]
        per = round(hits / uses, 2) if uses else None
        exp = self.hits_info.get(base)
        hit_ok = exp is not None and per is not None and uses >= 3 and abs(per - exp) < 0.05
        out.update(base=base, hits_exp=exp, hits_meas=per, uses=uses)
        if skid in VERIFIED:
            out["state"], out["note"] = "確認ずみ", VERIFIED[skid]
        elif skid not in self.info:
            out["state"] = "確定" if hit_ok else "借り"
        else:
            out["state"] = "一致" if self._classify(skid) == self._classify(base) else "食い違い"
        return out

    def skill_view(self, name):
        """「技から見る」: 技の定義(確定・借り)・軽減する装備・敵ごと×装備ごとのダメージ(敵の ATK/MATK などと並べて、敵によるダメージの違いを見る)。"""
        ids = [int(k) for k in self.seen if self.skill_name(int(k)) == name] or ([0] if name == "通常攻撃" else [])
        skid = ids[0] if ids else 0
        kind, ele = self.classify(skid, (self.seen.get(str(skid)) or {}).get("lv") or 0) if ids else ("", "")
        st = self.borrow_state(skid) if skid else {"state": "", "base": 0, "hits_exp": None, "hits_meas": None, "uses": 0}
        agg = {}                                   # (相手, 場所, 装備) -> [回数, 合計, 最大, ヒット, 近接, 遠距離]
        near = far = 0
        for per_char in self.gstats.values():
            for where, sets in per_char.items():
                for sid, rows in sets.items():
                    for k, v in rows.items():
                        who, sk = k.split("|", 1)
                        if sk != name or len(v) < 5:
                            continue
                        a = agg.setdefault((who, where, sid), [0, 0, 0, 0])
                        a[0] += v[0]
                        a[1] += v[1]
                        a[2] = max(a[2], v[2])
                        a[3] += v[4]
                        if len(v) >= 7:
                            near += v[5]
                            far += v[6]
        off = self.official
        rows = []
        for (who, where, sid), a in agg.items():
            rows.append({"who": who, "where": where, "set": sid, "n": a[0], "max": a[2], "avg": round(a[1] / a[0]) if a[0] else 0,
                         "hits": round(a[3] / a[0], 1) if a[0] else 0, "mob": self._mob_stats(who)})
        rows.sort(key=lambda r: -r["max"])
        return {"name": name, "id": skid, "kind": kind, "ele": ele, "state": st["state"], "base": self.skill_name(st["base"]) if st["base"] else "",
                "base_kind": list(self._classify(st["base"])) if st["base"] else [], "hits_exp": st["hits_exp"], "hits_meas": st["hits_meas"], "uses": st["uses"], "note": st.get("note", ""), "near": near, "far": far, "counter": self.counter.get(name) or [],
                "rows": rows[:300], "official": off is not None}

    def place_guide(self, where):
        """「この場所の対策」: 受けた状態異常(実測)・警戒する状態異常(この場所の敵が使う技から)・ダメージの種類と属性の内訳(実測)。"""
        got = {}                                           # 状態異常 -> {"n": 回数, "src": {(相手, 技): 回数}}
        known = self._known_mobs()
        raws = self._raw_wheres(where)                     # 整えた名前になる元の名前すべて(「MD ct2」と「星座の塔」など)
        for per_char in self.ails.values():
            for k, v in [kv for w in raws for kv in (per_char.get(w) or {}).items()]:
                a, who, sk = (k.split("|") + ["", ""])[:3]
                if who and (who == "ID0" or not self._act_ok(who, known)):      # 仲間のプレイヤーの支援などを、原因にしない(前の記録にあるもの)
                    who = sk = ""
                g = got.setdefault(a, {"n": 0, "src": {}})
                g["n"] += v[0]
                g["src"][(who, sk)] = g["src"].get((who, sk), 0) + v[0]
        warn = {}                                          # 状態異常 -> {"mobs": {敵: [技]}}
        off = self.official
        for r in self.place_view().get(where, []):
            for sk in r["skills"]:
                for a in SKILL_AILMENT.get(sk, []):
                    warn.setdefault(a, {}).setdefault(r["name"], []).append(sk)
        ids = {}
        for k, n in self.skills.items():
            ids.setdefault(self.skill_name(k), k)
        by_kind, by_ele, near, far, total = {}, {}, 0, 0, 0
        top = {}
        for per_char in self.stats.values():
            for k, v in [kv for w in raws for kv in (per_char.get(w) or {}).items()]:
                who, sk = k.split("|", 1)
                kind, ele = self.classify(0) if sk == "通常攻撃" else self.classify(ids[sk]) if sk in ids else ("", "")      # 名前から番号が分からない技は「不明」
                if isinstance(ele, list):
                    ele = "/".join(dict.fromkeys(ele))
                by_kind[kind or "不明"] = by_kind.get(kind or "不明", 0) + v[1]
                by_ele[ele or "不明"] = by_ele.get(ele or "不明", 0) + v[1]
                total += v[1]
                if len(v) >= 7:
                    near += v[5]
                    far += v[6]
                t = top.setdefault(sk, [0, 0, kind or "不明", ele or "不明"])
                t[0] += v[0]
                t[1] = max(t[1], v[2])
        topl = sorted(([n] + t for n, t in top.items()), key=lambda x: -x[2])[:8]
        return {"where": where, "official": off is not None,
                "got": sorted(({"name": a, "label": ail_label(a)[0], "est": ail_label(a)[1], "n": g["n"], "src": sorted(([w, s2, c] for (w, s2), c in g["src"].items()), key=lambda x: -x[2])[:6]} for a, g in got.items()), key=lambda x: -x["n"]),
                "warn": sorted(({"name": a, "label": ail_label(a)[0], "est": ail_label(a)[1], "got": a in got, "mobs": [[m, sorted(set(s2))] for m, s2 in sorted(d.items())]} for a, d in warn.items()), key=lambda x: (x["got"], x["name"])),
                "damage": {"total": total, "kind": by_kind, "ele": by_ele, "near": near, "far": far}, "top": topl,
                "counter": {lb: self.ail_counter.get(lb, [])[:14] for lb in sorted({ail_label(a)[0] for a in list(got) + list(warn)} - {""})}}

    def _mob_stats(self, who):
        """相手の Lv・ATK・MATK・DEF・MDEF・属性・種族・サイズ(公式サイトの情報。強さ違いは 185/250 のように / でつなぐ)。"""
        recs = self.official.recs(who) if self.official is not None else []
        out = {}
        for k in ("lv", "atk", "matk", "def", "mdef", "ele", "race", "size", "cls"):
            vals = []
            for r in recs:
                v = r.get(k)
                if v not in (None, "", 0) and v not in vals:
                    vals.append(v)
            if vals:
                out[k] = vals[0] if len(vals) == 1 else "/".join(str(x) for x in vals)
        if not out:
            m = self.mobs.get(who) or {}
            out = {k: m[k] for k in ("lv", "ele", "race", "size") if k in m}
        return out

    def kinds(self):
        """画面用: 技の名前 -> [種類, 属性](記録の表は名前でまとめているので)。"""
        out = {"通常攻撃": list(self.classify(0))}   # (借りた定義も classify を通るので、Mダイヤモンドダストなども種類・属性が出る)
        for k, v in self.seen.items():
            sk = int(k)
            out[self.skill_name(sk)] = list(self.classify(sk, v.get("lv") or 0))
        return out

    def known(self, skid):
        return skid in self.fix or skid in self.skills

    def seen_list(self):
        """受けたスキルの一覧(画面の「技の一覧」用)。"""
        out = []
        for k, v in self.seen.items():
            sk = int(k)
            kind, ele = self.classify(sk, v.get("lv") or 0)
            akind, aele = self._classify(sk, v.get("lv") or 0)
            out.append(dict(v, id=sk, name=self.skill_name(sk), base=self.skills.get(sk, ""),
                            fixed=sk in self.fix, known=self.known(sk), kind=kind, ele=ele,
                            akind=akind, aele=aele, efix=self.efix.get(sk) or {}, borrow=self.borrow_state(sk)["state"]))
        out.sort(key=lambda r: (r["known"], -r.get("last", 0)))
        return out

    def rename(self, skid, name):
        """スキル skid に名前を付ける(空なら手直しをやめる)。これまでの記録の名前も付けかえる。"""
        old = self.skill_name(skid)
        name = (name or "").strip()[:40]
        if name and name != self.skills.get(skid):
            self.fix[skid] = name
        else:
            self.fix.pop(skid, None)
        new = self.skill_name(skid)
        if new == old:
            return False
        tail = "|" + old
        for per_char in self.stats.values():
            for d in per_char.values():
                for k in [k for k in d if k.endswith(tail)]:
                    v = d.pop(k)
                    nk = k[:-len(tail)] + "|" + new
                    if nk in d:              # 同じ名前の行があればまとめる
                        x = d[nk]
                        _merge(x, v)
                    else:
                        d[nk] = v
        for r in self.recent:
            if r.get("skid") == skid:
                r["skill"] = new
        self.changed = True
        return True

    def clear(self, char=None):
        if char:
            self.stats.pop(char, None)
            self.gstats.pop(char, None)
            self.ails.pop(char, None)
            self.acts.pop(char, None)
            self.recent = [r for r in self.recent if r.get("char") != char]
            self.deaths = [r for r in self.deaths if r.get("char") != char]
        else:
            self.stats, self.recent, self.gstats, self.sets, self.ails, self.acts = {}, [], {}, {}, {}, {}
            self.deaths = []
        self.changed = True

    # ---------------- 通信 ----------------
    def _sample(self, op, pkt):
        n = self.samples.get(op, 0)
        if n < SAMPLE_MAX:
            self.samples[op] = n + 1
            self.log("[被ダメ確認用] {:04X} 長さ{} {}".format(op, len(pkt), pkt[:200].hex()))

    def _mine(self, key, aid):
        c = self.md.conn.get(key) or {}
        return aid in self.md.account_aids or (c.get("aid") is not None and aid == c.get("aid"))

    def _where(self, key):
        c = self.md.conn.get(key) or {}
        m = c.get("map") or ""
        if not m and c.get("name"):        # この接続ではマップ移動の通信を見ていない → 同じキャラの別の接続で、いちばん新しく分かったマップを借りる
            best = None
            for o in list(self.md.conn.values()):
                if o is not c and o.get("name") == c["name"] and o.get("map") and (best is None or o.get("map_t", 0) > best.get("map_t", 0)):
                    best = o
            if best is not None:
                c = best
                m = c["map"]
        if "@" in m:
            return c.get("md") or ("MD " + m.split("@", 1)[1])
        return ("フィールド " + m) if m else "不明"

    def feed(self, key, pkt):
        if len(pkt) < 2:
            return
        op = pkt[0] | (pkt[1] << 8)
        if op not in (OP_ACT, OP_SKILL):
            r = self.ring.get(key)
            if r is None:
                r = self.ring[key] = deque(maxlen=RING_MAX)
            r.append((op, bytes(pkt[:200])))
        if op not in OPS:
            return
        try:
            if op == OP_PARAM or op == OP_REVIVE:
                self._life(key, op, pkt)
                return
            if op == OP_VANISH:
                self._life(key, op, pkt)        # 自分の死亡の合図。0x0080 は「相手が消えた」の処理(OP_POS)にも使うので、止めずに続ける
            if op in OP_ICON or op == OP_OPT or op in OP_USE or op == OP_CAST:
                self._status(key, op, pkt)
            elif op in OP_POS:
                self._pos(key, op, pkt)
                self._move(key, op, pkt)
            elif op in OP_SPAWN:
                self._spawn(op, pkt, key)
            elif op == OP_UNIT and len(pkt) >= 12:
                uid, owner = struct.unpack_from("<II", pkt, 4)
                if len(self.units) > MOBS_MAX:
                    self.units.clear()
                self.units[uid] = owner
            elif op in (OP_NAME, OP_NAME_ALL) and len(pkt) >= 30:
                aid = struct.unpack_from("<I", pkt, 2)[0]
                self._name(aid, pkt[6:30], op, pkt)
            elif op == OP_NAME_TITLE and len(pkt) >= 34:
                aid = struct.unpack_from("<I", pkt, 2)[0]
                self._name(aid, pkt[10:34], op, pkt)
            elif op == OP_ACT and len(pkt) >= 34:
                self._sample(op, pkt)
                src, tgt = struct.unpack_from("<II", pkt, 2)
                dmg = struct.unpack_from("<i", pkt, 22)[0]
                div = struct.unpack_from("<h", pkt, 27)[0]
                kind = pkt[29]
                left = struct.unpack_from("<i", pkt, 30)[0]
                if self._mine(key, tgt) and kind in (0, 4, 8, 9, 10):
                    self._took(key, src, tgt, 0, dmg + max(left, 0), div)
                if self._mine(key, tgt) and src != tgt:
                    tick = struct.unpack_from("<I", pkt, 10)[0]
                    dist = self.distance(key, src, tick)
                    self._raw(key, op, pkt, {"src": src, "dmg": dmg, "div": div, "kind": kind, "left": left,
                                             "dist": dist})
                    if kind in (0, 4, 8, 9, 10):
                        self._hit(key, src, 0, dmg + max(left, 0), div, kind == 10, dist=dist)
            elif op == OP_SKILL and len(pkt) >= 33:
                self._sample(op, pkt)
                skid = struct.unpack_from("<H", pkt, 2)[0]
                src, tgt = struct.unpack_from("<II", pkt, 4)
                dmg = struct.unpack_from("<i", pkt, 24)[0]
                lv, div = struct.unpack_from("<hh", pkt, 28)
                if self._mine(key, tgt):
                    self._took(key, src, tgt, skid, dmg, div)
                if self._mine(key, tgt) and src != tgt:
                    tick = struct.unpack_from("<I", pkt, 12)[0]
                    dist = self.distance(key, src, tick)
                    self._raw(key, op, pkt, {"skid": skid, "src": src, "dmg": dmg, "lv": lv, "div": div,
                                             "dist": dist}, unknown=not self.known(skid))
                    self._hit(key, src, skid, dmg, div, False, lv, dist=dist)
        except struct.error:
            pass

    # ---------------- 死亡の記録 ----------------
    def _st(self, key):
        d = self._dth.get(key)
        if d is None:
            d = self._dth[key] = {"seq": 0, "hp": [], "hits": [], "maxhp": 0}
        d["seq"] += 1
        return d

    def _took(self, key, src, tgt, skid, dmg, div):
        """自分への被ダメ(自分が自分に与えたもの = グランドクロスの自傷なども含む)を、死因の手がかりとして覚える(直近 DEATH_SEC 秒だけ)"""
        if dmg <= 0:
            return
        d = self._st(key)
        now = time.time()
        if src not in self.names and src in self.units:
            src = self.units[src]                     # 技の設置物の当たり → 置いた人(自分が置いたものなら自傷)
        skill = self.skill_name(skid) if skid else "通常攻撃"
        if src == tgt or self._mine(key, src):
            who = "自分"
        else:
            who = self.names.get(src) or self._rule_name(self._where(key), skill) or "ID{}".format(src)
        d["hits"].append((d["seq"], now, who, skill, dmg, max(div, 1)))
        while d["hits"] and (len(d["hits"]) > 60 or now - d["hits"][0][1] > DEATH_SEC * 3):
            d["hits"].pop(0)

    def _life(self, key, op, pkt):
        """HP(00B0 変数5・6)・自分の死亡(0080 理由1)・自分の蘇生(0148)。通信の形は 2026-12-06 の死亡調査で確認(jRO)"""
        c = self.md.conn.get(key) or {}
        aid = c.get("aid")
        now = time.time()
        if op == OP_PARAM and len(pkt) >= 8:
            vid, val = struct.unpack_from("<Hi", pkt, 2)
            if vid == 5:
                d = self._st(key)
                d["hp"].append((d["seq"], now, val))
                while d["hp"] and (len(d["hp"]) > 60 or now - d["hp"][0][1] > DEATH_SEC * 3):
                    d["hp"].pop(0)
            elif vid == 6:
                self._st(key)["maxhp"] = val
            elif vid == 0 and 20 <= val <= 1000:
                self.speed[key] = val                        # 歩く速さ(1マスのミリ秒。00B0 変数0。届いたときだけ)
        elif op == OP_VANISH and len(pkt) >= 7 and aid is not None and pkt[6] == 1 and struct.unpack_from("<I", pkt, 2)[0] == aid:
            self._death(key, now)
        elif op == OP_REVIVE and len(pkt) >= 8 and aid is not None and struct.unpack_from("<I", pkt, 2)[0] == aid:
            name = self.md.name_for(key)
            for r in reversed(self.deaths):
                if r.get("char") == name:
                    if not r.get("revive") and now - r["t"] < 1800:
                        r["revive"] = int(now)
                        self.changed = True
                    break

    def _death(self, key, now):
        name = self.md.name_for(key)
        if not name:
            return
        if self.deaths and self.deaths[-1].get("char") == name and now - self.deaths[-1]["t"] < 5:
            return                                           # 同じ死亡の二重取り
        d = self._st(key)
        hp = [x for x in d["hp"] if x[2] > 1]                # 死亡のあとは HP が 1 になる(実測)ので、直前の 2 以上の最後の値
        last_hp = hp[-1] if hp else None
        lo = now - DEATH_SEC
        hits = [h for h in d["hits"] if h[1] >= lo]
        after = [h for h in hits if last_hp is None or h[0] > last_hp[0]]       # 最後のHPの通信のあとに受けた分(HPに反映される前に死んだ分)
        pend = sum(h[4] for h in after)
        over = (pend - last_hp[2]) if (last_hp and after) else None            # 最後の一撃のあと、HPをどれだけ超えたか
        if hits:
            top = hits[-1]
            cause = "{}の{}".format("自分" if top[2] == "自分" else top[2], top[3])
            if top[2] == "自分":
                cause = "自傷（{}）".format(top[3])
        else:
            cause = "被ダメ以外（毒・アイテム・状態異常など。被ダメの通信が無かった）"
        rec = {"t": int(now), "char": name, "where": self._where(key), "hp": last_hp[2] if last_hp else None, "maxhp": d["maxhp"] or None,
               "over": over, "cause": cause,
               "hits": [[round(h[1] - now, 2), h[2], h[3], h[4], h[5]] for h in hits[-12:]],
               "trace": [[round(x[1] - now, 2), x[2]] for x in d["hp"] if x[1] >= lo][-15:], "revive": 0}
        self.deaths.append(rec)
        del self.deaths[:-DEATH_MAX]
        self.changed = True
        self.log("[死亡] {} 最後のHP {} / {} → {}".format(name, rec["hp"], cause, ("超過 {}".format(over) if over is not None else "超過なし/不明")))

    def _raw(self, key, op, pkt, parsed, unknown=False):
        """通信そのものを残す(あとで形を確かめる・直す用)。"""
        rec = {"t": int(time.time()), "char": self.md.name_for(key) or "", "where": self._where(key),
               "who": self.names.get(parsed.get("src"), ""), "hex": pkt[:80].hex(), "len": len(pkt)}
        rec.update(parsed)
        for tag, mx in (("{:04X}".format(op), RAW_MAX), ("unknown", RAW_UNKNOWN_MAX) if unknown else (None, 0)):
            if tag:
                lst = self.raw.setdefault(tag, [])
                lst.append(rec)
                del lst[:-mx]

    def _pos(self, key, op, pkt):
        """位置の通信を残すだけ(読み方を確かめてから距離に使う)。MD の中のときだけ。"""
        if op in (0x0091, 0x0092, 0x0AC7):
            self.coat_on.pop(key, None)         # マップ移動のあとは、かかっている効果のアイコンが送り直される
        c = self.md.conn.get(key) or {}
        if "@" not in (c.get("map") or ""):
            return
        lst = self.raw.setdefault("pos_{:04X}".format(op), [])
        lst.append({"t": int(time.time()), "ms": int(time.time() * 1000) % 100000000, "len": len(pkt),
                    "hex": pkt[:40].hex()})
        del lst[:-POS_RAW_MAX]

    def _status(self, key, op, pkt):
        """状態異常(自分のアイコン)と、自分に使われたダメージの無い技。"""
        now = time.time()
        tag = "st_{:04X}".format(op)
        if op in OP_ICON and len(pkt) >= 9:
            icon, aid = struct.unpack_from("<HI", pkt, 2)
            if not self._mine(key, aid):
                return
            on = pkt[8] != 0
            if icon == EFST_ENERGYCOAT:
                self.coat_on[key] = on
                self._raw_st(key, tag, pkt, {"icon": icon, "on": on, "name": "エナジーコート"}, keep=True)
                return
            name = AILMENT_ICON.get(icon)
            self._raw_st(key, tag, pkt, {"icon": icon, "on": on, "name": name or ""}, keep=bool(name))
            if name:
                self._ailment(key, name, on, now)
        elif op == OP_OPT and len(pkt) >= 15:
            aid, body, health = struct.unpack_from("<IHH", pkt, 2)
            if not self._mine(key, aid):
                return
            self._raw_st(key, tag, pkt, {"body": body, "health": health}, keep=bool(body or health))
            names = {OPT1_NAMES[body]} if body in OPT1_NAMES else set()
            names |= {n for bit, n in OPT2_NAMES.items() if health & bit}
            # 0229 は今の状態の全部なので、ここに無いもの(このしくみで分かるもの)は治った
            for n in set(OPT1_NAMES.values()) | set(OPT2_NAMES.values()):
                self._ailment(key, n, n in names, now, quiet=True)
        elif op in OP_USE and len(pkt) >= struct.calcsize(OP_USE[op]):
            skid, lv, tgt, src, res = struct.unpack_from(OP_USE[op], pkt, 2)
            if not self._mine(key, tgt) or src == tgt or self._mine(key, src):
                return
            kind = self.spawn_kinds.get((key, src), 5)
            self._raw_st(key, tag, pkt, {"skid": skid, "lv": lv, "src": src, "res": res, "kind": kind}, keep=True)      # 落とすものも確認用データには残す
            if kind != 5 or src == 0:                    # モンスターではない(仲間の支援・NPC など)・ID 0 は、ダメージの無い技に記録しない
                return
            skill = self.skill_name(skid)
            who = self.names.get(src)
            if not who:
                who = self._rule_name(self._where(key), skill)
                if who:
                    self.names[src] = who
            if not who:
                who = "ID{}".format(src)
                self.id_used.add(src)
            self.last_act[key] = (now, who, skill)
            name = self.md.name_for(key)
            if name:
                k = "{}|{}".format(who, skill)
                st = self.acts.setdefault(name, {}).setdefault(self._where(key), {}).setdefault(k, [0, 0])
                st[0] += 1
                st[1] = int(now)
                self.changed = True
        elif op == OP_CAST and len(pkt) >= 16:
            src, tgt = struct.unpack_from("<II", pkt, 2)
            skid = struct.unpack_from("<H", pkt, 14)[0]
            if self._mine(key, tgt) and not self._mine(key, src):
                self._raw_st(key, tag, pkt, {"skid": skid, "src": src}, keep=True)

    def _raw_st(self, key, tag, pkt, parsed, keep):
        if not keep:
            return
        lst = self.raw.setdefault(tag, [])
        rec = {"t": int(time.time()), "hex": pkt[:40].hex(), "len": len(pkt)}
        rec.update(parsed)
        lst.append(rec)
        del lst[:-POS_RAW_MAX]

    def _ailment(self, key, ail, on, now, quiet=False):
        act = self.active.setdefault(key, set())
        if not on:
            act.discard(ail)
            return
        if ail in act:                 # もうかかっている(アイコンと 0229 の両方で届く)
            return
        act.add(ail)
        name = self.md.name_for(key)
        if not name:
            return
        la = self.last_act.get(key)
        who, skill = (la[1], la[2]) if la and now - la[0] <= CAUSE_SEC else ("", "")
        if self.on_ail is not None:
            try:
                self.on_ail(key, name, ail)
            except Exception as e:
                self.log("[マップDB] 状態異常を渡せませんでした: {}".format(e))
        k = "{}|{}|{}".format(ail, who, skill)
        st = self.ails.setdefault(name, {}).setdefault(self._where(key), {}).setdefault(k, [0, 0])
        st[0] += 1
        st[1] = int(now)
        self.changed = True
        self._emit("ail", key, {"ail": ail, "src": who, "skill": skill})

    def _rename_who(self, old, new):
        """記録の中の相手の名前 old を new に付けかえる(同じ行があればまとめる)。"""
        def rekey(d, sep_first):
            for k in [k for k in d if k.split("|")[sep_first] == old]:
                parts = k.split("|")
                parts[sep_first] = new
                nk = "|".join(parts)
                v = d.pop(k)
                if nk not in d:
                    d[nk] = v
                elif len(v) >= 5:                     # 被ダメの行
                    _merge(d[nk], v)
                else:                                 # [回数, 最後] の行
                    d[nk][0] += v[0]
                    d[nk][1] = max(d[nk][1], v[1])
        for per_char in self.stats.values():
            for d in per_char.values():
                rekey(d, 0)
        for per_char in self.gstats.values():
            for sets in per_char.values():
                for d in sets.values():
                    rekey(d, 0)
        for per_char in self.acts.values():
            for d in per_char.values():
                rekey(d, 0)
        for per_char in self.ails.values():
            for d in per_char.values():
                rekey(d, 1)
        for r in self.recent:
            if r.get("src") == old:
                r["src"] = new
        for v in self.seen.values():
            if v.get("src") == old:
                v["src"] = new
        self.changed = True

    def _tell_pos(self, key, m, x, y, warp, **mv):
        """mv: src = いま実際にいるマス(歩きはじめの出発点・止まった位置)・tick = 0087 のサーバーの時刻・speed = 1マスのミリ秒・
        how = walk/stop/slide/login。ワープの通信が来ないときの判定(map_db._warped)に使う。"""
        if self.on_pos is None:
            return
        try:
            self.on_pos(key, self.md.name_for(key), m, x, y, warp, **mv)
        except Exception as e:                   # 試験の機能なので、ここで落ちても被ダメの記録は止めない
            self.log("[マップDB] 位置を渡せませんでした: {}".format(e))

    def _move(self, key, op, pkt):
        """位置を覚える(距離で近接/遠距離を決める用)。"""
        c = self.md.conn.get(key) or {}
        mine0 = self.me.get(key)
        self._move1(key, op, pkt, c)
        p = self.me.get(key)
        if p is not None and p is not mine0 and op in (0x0087, 0x0088, 0x01FF, 0x02EB):
            how = {0x0087: "walk", 0x0088: "stop", 0x01FF: "slide"}.get(op, "login")
            self._tell_pos(key, c.get("map") or "", p[2], p[3], False, src=(p[0], p[1]) if how != "login" else None,
                           tick=p[4] if how == "walk" else None, speed=self.speed.get(key), how=how)

    def _move1(self, key, op, pkt, c):
        if op == 0x0087 and len(pkt) >= 12:              # 自分が歩きはじめた
            x0, y0, x1, y1 = _movedata(pkt[6:12])
            self.me[key] = [x0, y0, x1, y1, struct.unpack_from("<I", pkt, 2)[0], self.speed.get(key) or SELF_SPEED]
        elif op in (0x0088, 0x01FF) and len(pkt) >= 10:   # 止まった・飛ばされた
            aid, x, y = struct.unpack_from("<IHH", pkt, 2)
            p = [x, y, x, y, 0, 0]
            if self._mine(key, aid) or aid == c.get("gid"):
                self.me[key] = p
            else:
                self.pos[aid] = p
        elif op in (0x0091, 0x0092, 0x0AC7) and len(pkt) >= 22:   # マップ移動(同じマップの中のワープも) → 前のマップの位置は捨てる
            x, y = struct.unpack_from("<HH", pkt, 18)
            self.pos.clear()
            self.me[key] = [x, y, x, y, 0, 0]
            m = pkt[2:18].split(b"\0", 1)[0].decode("ascii", "replace")
            self._tell_pos(key, m[:-4] if m.endswith(".gat") else m, x, y, True)
            return
        elif op == 0x02EB and len(pkt) >= 9:              # ログインした位置
            x, y = _posdir(pkt[6:9])
            self.pos.clear()
            self.me[key] = [x, y, x, y, 0, 0]
        elif op == 0x0080 and len(pkt) >= 6:              # 見えなくなった
            self.pos.pop(struct.unpack_from("<I", pkt, 2)[0], None)

    def me_now(self):
        """接続ごとの自分の位置(通信から): [{key, x, y, moving}]。歩いている途中は行き先の座標(座標キャプチャーのテスト用)。"""
        out = []
        for key, p in list(self.me.items()):
            out.append({"key": key, "x": p[2], "y": p[3], "moving": bool(p[4]) and (p[0], p[1]) != (p[2], p[3])})
        return out

    def _spawn_pos(self, op, pkt, aid):
        try:
            if op == 0x09FD and len(pkt) >= SPAWN_MOVE_AT + 6:
                x0, y0, x1, y1 = _movedata(pkt[SPAWN_MOVE_AT:SPAWN_MOVE_AT + 6])
                tick = struct.unpack_from("<I", pkt, SPAWN_TICK_AT)[0]
                spd = struct.unpack_from("<H", pkt, 13)[0] or 150
                self.pos[aid] = [x0, y0, x1, y1, tick, spd]
            elif op in SPAWN_POS_AT and len(pkt) >= SPAWN_POS_AT[op] + 3:
                x, y = _posdir(pkt[SPAWN_POS_AT[op]:SPAWN_POS_AT[op] + 3])
                self.pos[aid] = [x, y, x, y, 0, 0]
            if len(self.pos) > MOBS_MAX:
                self.pos.clear()
        except struct.error:
            pass

    def _raw_id(self, key, src):
        """名前がわからない相手のIDが入っている最近の通信を残す(どの通信で名前が来るのか調べる用)。"""
        b = struct.pack("<I", src)
        hits = []
        for op, pkt in reversed(self.ring.get(key) or ()):
            at = pkt.find(b, 2)
            if at >= 0:
                hits.append({"op": "{:04X}".format(op), "at": at, "len": len(pkt), "hex": pkt.hex()})
                if len(hits) >= 6:
                    break
        lst = self.raw.setdefault("id_src", [])
        lst.append({"t": int(time.time()), "id": src, "where": self._where(key), "found": hits})
        del lst[:-60]

    def _name(self, aid, raw24, op, pkt):
        name = _cstr(raw24)
        tag = "name_ok" if name else "name_bad"      # 名前の通信も残す(読む場所が合っているか確かめる用)
        lst = self.raw.setdefault(tag, [])
        lst.append({"t": int(time.time()), "op": "{:04X}".format(op), "id": aid, "name": name or "",
                    "len": len(pkt), "hex": pkt[:200].hex()})
        del lst[:-(RAW_MAX if name else RAW_UNKNOWN_MAX)]
        if name:
            name = shown_name(name)
            if len(self.names) > MOBS_MAX:
                self.names.clear()
            self.names[aid] = name
            if aid in self.id_used:                  # 「ID○○」で記録していた相手の名前がわかった
                self.id_used.discard(aid)
                self._rename_who("ID{}".format(aid), name)

    def _seen_mob(self, key, aid):
        """見かけたモンスター(種類 5)の名前を、いる場所ごとに覚える。公式サイトから情報を集めるときの名簿になる(フィールドは覚えない)。"""
        name = self.names.get(aid)
        if not name or name.startswith("#"):
            return
        where = self._where(key)
        if where.startswith("フィールド") or where == "不明":
            return
        d = self.mob_seen.setdefault(where, {})
        now = int(time.time())
        if name not in d:
            d[name] = now
            self.changed = True
        elif now - d[name] > 3600:
            d[name] = now

    def _spawn(self, op, pkt, key=None):
        # 0x09FD〜FF: [op 2][長さ 2][種類 1][ID 4][GID 4] … [最大HP 4][HP 4][ボス 1][体 2][名前(最後まで)]
        at = SPAWN_NAME_AT[op]
        if len(pkt) <= at:
            return
        self._sample(op, pkt)
        aid = struct.unpack_from("<I", pkt, 5)[0]
        self._spawn_pos(op, pkt, aid)
        self._name(aid, pkt[at:at + 24], op, pkt)
        if len(self.spawn_kinds) > MOBS_MAX:
            self.spawn_kinds.clear()
        self.spawn_kinds[(key, aid)] = pkt[4]                  # 接続ごとに覚える(別の接続の同じ番号と混ざらないように)
        if pkt[4] == 5:
            nm = self.names.get(aid)
            if nm and len(pkt) >= 25 and len(self.cls_name) < CLS_MAX:
                cls, sn = struct.unpack_from("<H", pkt, 23)[0], shown_name(nm)
                if sn and not sn.startswith("#") and self.cls_name.get(cls) != sn and (cls not in self.cls_name or cls in self.mob_ids):
                    self.cls_name[cls] = sn                      # 番号 → 名前(同じ番号で名前が変わるのは、強さ違いなどの別名。同梱の表にある番号は最新で上書き)
                    self.changed = True
            if nm and nm not in self.monnames and len(self.monnames) < PLAYERS_MAX:
                self.monnames.add(nm)
                self.changed = True
            if key is not None:
                self._seen_mob(key, aid)
                if self.on_event is not None and len(pkt) >= 25:
                    p = self.pos.get(aid)
                    self._emit("mob", key, {"cls": struct.unpack_from("<H", pkt, 23)[0], "name": shown_name(nm or ""),
                                            "x": p[2] if p else None, "y": p[3] if p else None})
        elif pkt[4] == 6 and key is not None and self.on_event is not None and len(pkt) >= 25:
            # ワープ・ギミックの NPC(種類 6): 古城の答え合わせ用に、名前・座標を道のり記録へ(loc_core が @ のマップでだけ・1マップ1回に絞る)。プレイヤー(0)は渡さない
            p = self.pos.get(aid)
            self._emit("npc", key, {"cls": struct.unpack_from("<H", pkt, 23)[0], "name": shown_name(self.names.get(aid) or ""),
                                    "x": p[2] if p else None, "y": p[3] if p else None, "op": "{:04X}".format(op)})

    def _gear_set(self, name, now):
        """いまの装備のまとめを、同じものは同じIDにして覚える。わからなければ ""。"""
        try:
            p = self.gear(name) if self.gear else None
        except Exception:
            p = None
        if not p or not p.get("known") or not p.get("sid"):
            return ""                       # 全部の場所がうまった装備(装備セット)のときだけ
        sid = p["sid"]
        s = self.sets.setdefault(sid, {"first": now, "n": 0})
        s["p"] = {k: p[k] for k in ("armor", "res", "def", "mdef")}   # 鎧属性・耐性・DEF・MDEF(最新)
        s["char"] = name
        s["last"] = now
        s["n"] += 1
        return sid

    def _hit(self, key, src, skid, dmg, div, crit, lv=0, dist=None):
        if dmg <= 0:
            return
        name = self.md.name_for(key)
        if not name:
            return
        if src not in self.names and src in self.units:
            src = self.units[src]                     # 技の設置物の当たり → 置いた人
        skill = self.skill_name(skid)
        where = self._where(key)
        who = self.names.get(src)
        if not who:
            who = self._rule_name(where, skill)             # 「次からも自動」にした結びつけがあれば、その名前
            if who:
                self.names[src] = who
        if not who:
            who = "ID{}".format(src)
            if src not in self.id_used:
                self._raw_id(key, src)
            self.id_used.add(src)
        self.last_act[key] = (time.time(), who, skill)
        now = int(time.time())
        if skid:
            sv = self.seen.setdefault(str(skid), {"n": 0, "max": 0, "last": 0})
            sv["n"] += 1
            sv["max"] = max(sv["max"], dmg)
            sv.update(last=now, where=where, src=who, lv=lv)
        k = "{}|{}".format(who, skill)
        st = self.stats.setdefault(name, {}).setdefault(where, {}).setdefault(k, [0, 0, 0, 0, 0])
        st[0] += 1
        st[1] += dmg
        st[2] = max(st[2], dmg)
        st[3] = now
        st[4] += max(div, 1)
        kind, ele = self.classify(skid, lv)
        est = False
        if kind == "物理" and dist is not None:       # 技だけで決まらない物理は、距離で決める(推定)
            kind, est = ("物理・近接" if dist <= NEAR else "物理・遠距離"), True
        if kind.startswith("物理・"):
            while len(st) < 7:
                st.append(0)
            st[5 if kind == "物理・近接" else 6] += dmg  # [5]=近接の合計 [6]=遠距離の合計
        while len(st) < 12:
            st.append(0)
        st[7] = dmg                                   # [7]=最新のダメージ
        coat = None                                   # エナジーコートが効く攻撃(物理・魔法)か。種類がわからない・固定ダメージは判定しない
        if (kind == "魔法" or kind.startswith("物理")) and skid not in COAT_EXEMPT:
            coat = 1 if self.coat_on.get(key) else 0
            st[9] += 1
            st[8] += coat
            st[10 if coat else 11] += dmg
        gid = self._gear_set(name, now)
        if gid:                                       # 装備セットごとにも同じ形で数える
            row = [1, dmg, dmg, now, max(div, 1), 0, 0, dmg, coat or 0, 0 if coat is None else 1, dmg if coat else 0, dmg if coat == 0 else 0]
            if kind.startswith("物理・"):
                row[5 if kind == "物理・近接" else 6] = dmg
            g = self.gstats.setdefault(name, {}).setdefault(where, {}).setdefault(gid, {})
            if k in g:
                _merge(g[k], row)
            else:
                g[k] = row
        self.recent.append({"t": now, "char": name, "md": where, "src": who, "skill": skill,
                            "skid": skid, "lv": lv, "dmg": dmg, "hits": max(div, 1), "crit": 1 if crit else 0,
                            "kind": kind, "ele": ele, "est": 1 if est else 0, "dist": dist, "gear": gid, "coat": coat})
        del self.recent[:-RECENT_MAX]
        self.changed = True
        if self.on_hit is not None:
            try:
                self.on_hit(key, self.recent[-1])
            except Exception as e:
                self.log("[マップDB] 被ダメを渡せませんでした: {}".format(e))
        self._emit("hit", key, self.recent[-1])

    # ---------------- ウェブ用 ----------------
    def for_char_gear(self, name, top=40):
        """キャラの被ダメまとめ(MDごと・装備セットごと)。"""
        out = {}
        for where, sets in (self.gstats.get(name) or {}).items():
            for gid, d in sets.items():
                rows = sorted(d.items(), key=lambda kv: -kv[1][2])[:top]
                out.setdefault(where, {})[gid] = {k: v for k, v in rows}
        return out

    def for_char_status(self, name):
        """キャラの状態異常と、ダメージの無い技(MDごと)。"""
        acts = {}
        known = self._known_mobs()
        for where, rows in (self.acts.get(name) or {}).items():
            keep = {k: v for k, v in rows.items() if self._act_ok(k.split("|")[0], known)}
            if keep:
                acts[where] = keep
        return self.ails.get(name) or {}, acts

    def _known_mobs(self):
        """モンスターだと分かっている名前(ダメージを受けた相手・見かけたもの・データがあるもの)。"""
        out = set()
        for per_char in self.stats.values():
            for d in per_char.values():
                out.update(k.split("|")[0] for k in d)
        for d in self.mob_seen.values():
            out.update(d)
        out.update(r.get("name") for r in self.links if r.get("name"))      # 「次からも自動」の決まりの名前
        return out

    def _act_ok(self, who, known):
        """ダメージの無い技の相手として残すか: ID○○(まだ分からない)・モンスターと分かっている名前(被ダメの相手・見かけたもの・データがあるもの)は残す。どのモンスターとも分からない名前(プレイヤーなど)は外す。"""
        if (who.startswith("ID") and who[2:].isdigit()) or who in known:
            return True
        if who in self.monnames or who in self.mobs or (self.official is not None and self.official.has(who)):
            return True
        return False

    # ---------------- 公式サイトの情報と、名前の分からない相手 ----------------
    def wanted(self):
        """公式サイトから集めるもの: {"names": [名前, …](大事な順), "maps": [[MD の名前, [入ったマップの後ろの部分, …]], …]}"""
        hits = {}
        for per_char in self.stats.values():
            for rows in per_char.values():
                for k, v in rows.items():
                    w = k.split("|")[0]
                    if w and not (w.startswith("ID") and w[2:].isdigit()) and not w.startswith("#"):
                        hits[w] = hits.get(w, 0) + v[0]
        names = sorted(hits, key=lambda n: (n in self.mobs, -hits[n]))             # 被ダメの相手が先。mob_info に無いものを先に
        seen = sorted(((t, n) for d in self.mob_seen.values() for n, t in d.items() if n not in hits), key=lambda x: (x[1] in self.mobs, -x[0]))
        for _, n in seen:
            if n not in names:
                names.append(n)
        maps, by = [], {}
        for h in getattr(self.md, "history", []) or []:
            md, m = h.get("md") or "", h.get("map") or ""
            if md and "@" in m:
                by.setdefault(md, [])
                suf = m.split("@", 1)[1]
                if suf not in by[md]:
                    by[md].append(suf)
        for md, sufs in by.items():
            maps.append([md, sufs])
        fields = {}                                      # @ の無いマップ(bl_ice など)。被ダメを受けた場所「フィールド ○○」の、○○が公式のマップのファイル名
        for per_char in self.stats.values():
            for where, rows in per_char.items():
                if where.startswith("フィールド ") and rows:
                    fields[where] = fields.get(where, 0) + sum(v[0] for v in rows.values())
        for where in sorted(fields, key=lambda w: -fields[w]):
            maps.append([where, [where[len("フィールド "):]]])
        return {"names": names, "maps": maps, "aegis": self.aegis_wanted()}

    def _suffixes(self, where):
        """その場所(MD の名前)で入ったマップの後ろの部分。「MD ct2」のような名前なら ct2 そのもの。"""
        if where.startswith("MD "):
            return [where[3:]]
        if where.startswith("フィールド "):
            return [where[len("フィールド "):]]
        out = []
        for h in getattr(self.md, "history", []) or []:
            if (h.get("md") or "") == where and "@" in (h.get("map") or ""):
                s = h["map"].split("@", 1)[1]
                if s not in out:
                    out.append(s)
        return out

    def _rule_name(self, where, skill):
        """「次からも自動」にした決まりのうち、この場所でこの技に当てはまるものが1つだけなら、その名前。"""
        hit = {r.get("name") for r in self.links if r.get("where") == where and skill in (r.get("skills") or [])}
        return next(iter(hit)) if len(hit) == 1 else None

    def unknown_groups(self, top=40):
        """名前の分からない相手(ID○○)を、場所と「使った技の組み合わせ」で1グループにまとめて、公式サイトの情報から候補を出す。
        ID は出てくるたびに変わる(1体ごとの番号)ので、1つずつ結びつけても次に効かない。同じ技を使う相手をまとめて決められるようにする。"""
        off = self.official
        norm = (lambda s: unicodedata.normalize("NFKC", str(s or "")).replace(" ", "")) if "unicodedata" in globals() else (lambda s: s)
        ids = {}                                       # 場所 -> ID名 -> {技: 回数}
        def add(where, k, n):
            who, _, skill = k.partition("|")
            if who.startswith("ID") and who[2:].isdigit():
                d = ids.setdefault(where, {}).setdefault(who, {})
                d[skill] = d.get(skill, 0) + n
        for per_char in self.stats.values():
            for where, rows in per_char.items():
                for k, v in rows.items():
                    add(where, k, v[0])
        for per_char in self.acts.values():
            for where, rows in per_char.items():
                for k, v in rows.items():
                    add(where, k, v[0])
        groups = []
        for where, per_id in ids.items():
            by = {}
            for who, sk in per_id.items():
                named = tuple(sorted(s for s in sk if _named(s)))
                g = by.setdefault(named, {"where": where, "named": named, "ids": [], "skills": {}})
                g["ids"].append(who)
                for s, n in sk.items():
                    g["skills"][s] = g["skills"].get(s, 0) + n
            pool = {}
            for n in (self.mob_seen.get(where) or {}):
                pool[n] = True
            if off is not None:
                mo = off.monsters_on(where, self._suffixes(where))
                if len(mo) <= getattr(off, "SMALL_MAP", 80):      # 一覧が大きいマップ(星座の塔など)は、全部入りなので候補にしない(見かけたものだけ)
                    for n in mo:
                        pool.setdefault(n, False)
            for g in by.values():
                used = {norm(s) for s in g["named"]}
                cands = []
                for n, seen in pool.items():
                    det = off is not None and off.detailed(n)        # 使うスキルまで分かっているか(スキルが無いモンスターでも、取れていれば True)
                    sk = {norm(s) for s in (off.skills_of(n) if off is not None else [])}
                    got = len(used & sk)
                    if used and det and not got:
                        continue                                  # 使うスキルが分かっていて、使った技が1つも合わないモンスターは候補にしない
                    cands.append({"name": n, "match": got, "total": len(used), "seen": bool(seen), "known": det, "extra": len(sk - used)})
                cands.sort(key=lambda c: (-(c["match"] / c["total"] if c["total"] else 0), not c["seen"], not c["known"], c["extra"], c["name"]))
                full = [c for c in cands if c["total"] and c["match"] == c["total"] and c["known"]]
                # 自動で決めるのは、その場所のモンスターの使うスキルが全部分かっていて(集めている途中ではなくて)、全部の技に当てはまるのが、見かけた1体だけのとき
                complete = bool(cands) and all(c["known"] for c in cands)
                auto = full[0]["name"] if complete and len(full) == 1 and full[0]["seen"] else None
                groups.append({"where": where, "ids": sorted(g["ids"]), "named": list(g["named"]),
                               "skills": sorted(g["skills"].items(), key=lambda kv: -kv[1]), "hits": sum(g["skills"].values()),
                               "cands": cands[:10], "auto": auto})
        groups.sort(key=lambda g: -g["hits"])
        return groups[:top]

    def link_ids(self, where, ids, name, remember=False, skills=None):
        """名前の分からない相手(ID○○)をまとめて name にする。remember なら、次からもこの場所でこれらの技を使う相手は name にする。"""
        n = 0
        for who in ids:
            if not (who.startswith("ID") and who[2:].isdigit()):
                continue
            self._rename_who(who, name)
            if name not in self.monnames and len(self.monnames) < PLAYERS_MAX:
                self.monnames.add(name)                  # 手で(または公式の一覧から)モンスターの名前だと決めたもの → ダメージの無い技の相手として残す
            aid = int(who[2:])
            self.names[aid] = name
            self.id_used.discard(aid)
            n += 1
        if remember and skills:
            self.links = [r for r in self.links if not (r.get("where") == where and r.get("name") == name)]
            self.links.append({"where": where, "skills": sorted(set(skills)), "name": name})
        if n:
            self.changed = True
        return n

    def apply_auto(self):
        """決まり(次からも自動)と、候補が1つに決まるものを、いまある ID○○ に当てる。何件つなげたかを返す。"""
        done = 0
        for g in self.unknown_groups(top=200):
            name = None
            sk = {s for s, _ in g["skills"]}
            hit = {r["name"] for r in self.links if r.get("where") == g["where"] and sk and sk <= set(r.get("skills") or [])}
            if len(hit) == 1:
                name = next(iter(hit))
            elif g["auto"]:
                name = g["auto"]
            if name:
                done += self.link_ids(g["where"], g["ids"], name)
                self.log("[被ダメ] 名前の分からない相手 {} 体を「{}」にしました({})".format(len(g["ids"]), name, g["where"]))
        return done

    def aegis_of(self, name):
        """通信で見えた名前 → 公式ツールの ID名(出現パケットの番号 → 同梱の表)。分からなければ ""。"""
        for cls, nm in self.cls_name.items():
            if nm == name and cls in self.mob_ids:
                return self.mob_ids[cls]
        return ""

    def aegis_wanted(self):
        """公式サイトから ID で直接取るもの [[ID名, 名前], …](被ダメの相手・見かけた順は気にせず、全部)。名前で探すより確実で、1件で済む。"""
        out, seen = [], set()
        for cls, nm in self.cls_name.items():
            ae = self.mob_ids.get(cls)
            if ae and ae not in seen:
                seen.add(ae)
                out.append([ae, nm])
        return out

    # ---- 場所の名前を整える(モンスタータブ): 実データ(MD の履歴: マップの後ろの部分 ↔ MD の名前)と、公式のマップ一覧で ----
    _CJK = re.compile(r"[぀-ヿ一-鿿]")

    def _place_maps(self):
        """(learned, eng, offn): learned = マップの後ろの部分 -> 日本語の MD の名前(履歴でいちばん多いもの)・eng = 日本語でない MD の名前 -> {後ろの部分: 回数}・
        offn = マップの後ろの部分 -> 公式のマップ名の頭(「幻影の迷宮 塔の地下」なら「幻影の迷宮」)。履歴・一覧の数が変わったときだけ作り直す。"""
        from collections import Counter
        hist = getattr(self.md, "history", []) or []
        off = self.official
        key = (len(hist), (hist[-1].get("t") if hist else 0), len(off.maplist) if off is not None else 0, int(time.time() // 86400), sum(1 for h in hist[-30:] if h.get("md")))      # 履歴は300件で頭打ちになるので、最後の時刻も見る。古い記録ほど票が軽いので日が変わったら作り直す
        if getattr(self, "_pm_key", None) == key:
            return self._pm
        offn = {}
        if off is not None:
            for f, n in off.maplist:
                if "@" in f:
                    offn.setdefault(f.split("@", 1)[1], Counter())[re.split(r"[ 　]", str(n), maxsplit=1)[0]] += 1
        heads = {s: c.most_common(1)[0][0] for s, c in offn.items()}      # マップの後ろの部分 -> 公式のマップ名の頭
        heads_all = {map_ledger.L.norm(v) for v in heads.values()}
        now, jp, jp_n, eng = time.time(), {}, {}, {}
        for h in hist:
            md, m = h.get("md") or "", h.get("map") or ""
            if "@" not in m or not md:
                continue
            s = m.split("@", 1)[1]
            if self._CJK.search(md):
                w = 0.5 ** (max(0.0, now - (h.get("t") or now)) / (7 * 86400))      # 古い記録ほど票を軽く(1週間で半分)
                jp.setdefault(s, Counter())[md] += w
                jp_n.setdefault(s, Counter())[md] += 1
            else:
                eng.setdefault(md, Counter())[s] += 1

        def _stale(s, md):      # 別のマップの公式名と同じ名前が、公式名の違うこのマップに付いている = 前の MD の名前の持ち越しの疑い(公式のマップ名にまかせる)
            own = heads.get(s)
            k = map_ledger.L.norm(md)
            return bool(own) and k in heads_all and k != map_ledger.L.norm(own)

        def _clear(c, raw):     # 票が割れているもの(前の MD の名前が残ったまま別のマップに入った記録が混じる)は採用しない: 1位が3回以上かつ(古さで重みをつけた票の)3/4 以上のときだけ
            top, w = c.most_common(1)[0]
            return raw[top] >= 3 and w * 4 >= sum(c.values()) * 3
        learned = {}
        for s, c in jp.items():
            for md in [m for m in c if _stale(s, m)]:
                del c[md]
            if c and _clear(c, jp_n[s]):
                learned[s] = c.most_common(1)[0][0]
        self._pm = (learned, eng, {s: c.most_common(1)[0][0] for s, c in offn.items()})
        map_ledger.learn(self._pm[0], self._pm[2], off.maplist if off is not None else [])      # 台帳に渡す(場所の名前の整理も、ほかの機能も、同じ台帳を引く)
        self._pm_key = key
        self._canon_cache = {}
        return self._pm

    def canon_where(self, where):
        """場所の名前を整えた名前。壊れた名前・分からない名前は「不明」。「MD ct2」や英語の MD 名は、履歴か公式の一覧から日本語の名前に。"""
        learned, eng, offn = self._place_maps()
        cc = getattr(self, "_canon_cache", None)
        if cc is None:
            cc = self._canon_cache = {}
        if where in cc:
            return cc[where]
        w = where or ""

        def jp_of(suf):
            return map_ledger.name_of(suf)        # 台帳(人が確かめた名前 → 履歴で学んだ名前 → 公式のマップ一覧)
        if not w or w == "不明":
            r = "不明"
        elif w.startswith("フィールド "):
            r = w if re.fullmatch(r"[A-Za-z0-9_.\-]{2,24}", w[len("フィールド "):]) else "不明"     # 通信の読みずれで壊れた名前は「不明」へ
        elif w.startswith("MD "):
            r = jp_of(w[3:]) or ("不明" if not w[3:].strip() else w)
        elif self._CJK.search(w):
            r = w
        else:                                           # 英語の MD 名: 同じ名前で入ったマップの後ろの部分から、日本語の名前が1つに決まれば
            votes = {}                                  # 日本語の名前ごとの回数。いちばん多いものが 2/3 以上を占めるときだけ採用(同点・拮抗は決めない)
            for s, n in eng.get(w, {}).items():
                j = jp_of(s)
                if j:
                    votes[j] = votes.get(j, 0) + n
            top = max(votes.items(), key=lambda kv: kv[1]) if votes else None
            r = top[0] if top and top[1] * 3 >= sum(votes.values()) * 2 else w
        cc[where] = r
        return r

    def place_labels(self):
        """画面用: 記録の中の場所の名前 -> 「日本語の名前（元のID）」。日本語に直せないもの・もともと日本語のものは入れない(キーは記録のまま。見せ方だけ)。"""
        ws = set(self.mob_seen)
        for d in (self.stats, self.ails, self.acts):
            for per in d.values():
                ws.update(per)
        for r in self.recent:
            ws.add(r.get("md") or "")
        for v in self.seen.values():
            ws.add(v.get("where") or "")
        out = {}
        for w in ws:
            if not w.startswith("MD "):      # 英語の MD 名の日本語化は票が汚れていて当てにならない(例: security area)ので、「MD ID」の形だけ
                continue
            c = self.canon_where(w)
            if c and c != w and c != "不明":
                out[w] = "{} [{}]".format(c, w[3:] if w.startswith("MD ") else w)
        return out

    def _raw_wheres(self, canon):
        """整えた名前 canon になる、記録の中の場所の名前すべて"""
        ks = {canon}
        for d in (self.stats, self.ails):
            for per in d.values():
                ks.update(per)
        ks.update(self.mob_seen)
        return [k for k in ks if self.canon_where(k) == canon]

    def place_view(self):
        """「モンスター情報」タブ用: 被ダメを受けた場所・見かけた場所ごとの、出てくるモンスター。
        {場所: [{name, lv, hp, ele, race, size, boss, skills, src: ["被ダメ"/"見かけた"/"公式"], official: 公式の情報があるか}]}"""
        places = {}

        raws = {}                                   # 整えた名前 -> 記録の中の元の名前

        def add(where, name, src):
            if not name or name.startswith("#") or (name.startswith("ID") and name[2:].isdigit()):
                return
            cw = self.canon_where(where)
            raws.setdefault(cw, set()).add(where)
            places.setdefault(cw, {}).setdefault(name, set()).add(src)
        for per_char in self.stats.values():
            for where, rows in per_char.items():
                for k in rows:
                    add(where, shown_name(k.split("|")[0]), "被ダメ")
        for where, d in self.mob_seen.items():
            for n in d:
                add(where, shown_name(n), "見かけた")
        off = self.official
        if off is not None:
            for where in list(places):
                sufs = []
                for raw in raws.get(where, {where}) | {where}:
                    sufs += [s for s in self._suffixes(raw) if s not in sufs]
                if not sufs:
                    continue
                mo = off.monsters_on(where, sufs)
                if 0 < len(mo) <= getattr(off, "SMALL_MAP", 80):      # 大きな一覧(全部入りのマップ)は、場所のモンスターとして出さない
                    for n in mo:
                        add(where, n, "公式")
        out = {}
        for where, names in places.items():
            rows = []
            for n, src in names.items():
                info = (off.info(n) if off is not None else None) or self.mobs.get(n) or {}
                rows.append({"name": n, "lv": info.get("lv"), "hp": info.get("hp"), "ele": info.get("ele"), "race": info.get("race"),
                             "size": info.get("size"), "boss": info.get("boss"), "skills": (off.skills_of(n) if off is not None else []),
                             "src": sorted(src, key=["被ダメ", "見かけた", "公式"].index), "official": bool(off is not None and off.has(n)), "aegis": self.aegis_of(n)})
            rows.sort(key=lambda r: (0 if "被ダメ" in r["src"] else 1, r["name"]))
            out[where] = rows
        return out

    def mob_view(self):
        """記録にある相手のうち、モンスターのデータがあるものだけ {名前: {lv, hp, race, size, ele, boss}}。"""
        who = {r.get("src") for r in self.recent}
        for per_char in self.stats.values():
            for d in per_char.values():
                who.update(k.split("|")[0] for k in d)
        out = {}
        for w in who:
            info = (self.official.info(w) if self.official is not None else None) or self.mobs.get(w)
            if info:
                out[w] = info
        return out

    def for_char(self, name, top=40):
        """キャラの被ダメまとめ(MDごと、最大ダメージ順に top 件)。"""
        out = {}
        for where, d in (self.stats.get(name) or {}).items():
            rows = sorted(d.items(), key=lambda kv: -kv[1][2])[:top]
            out[where] = {k: v for k, v in rows}
        return out
