"""「ログ送信」(古城の敵データ用): 敵が発信元なのに、エレメンタルマスター(EM)専用の技名が付いた被ダメを、古城サイト(abyss-castle)へ送る。

目的: みんなのログから「敵の魔法反射」を確かめる(反射の耐性があると被ダメが 1 になる → 回数と合計が同じ = 全部 1 ダメ)。
送るのは 敵名・技名・回数・合計ダメージ・場所 だけ。キャラ名・アカウント ID・IP は中身に入れない。
- 画面に送る中身を出し、本人が OK してから送る(preview → send。send は「見せた中身と同じか」を digest で確かめる)
- いたずら対策: 古城シートの合言葉(サイト側が確かめる)+ 同じ内容は二度送らない + 1分に1回まで(サイト側にも回数制限)
- 通信はこの PC → 古城サイトだけ。送り先は固定(画面から変えられない)。合言葉は保存しない(画面を開いている間だけ)
サイト側の受け口の設計案: docs/古城_敵ログ受け口_設計案.md
"""
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import netutil

SITE = "https://abyss-castle.foxnine101.workers.dev"
ALLOWED_HOSTS = ("abyss-castle.foxnine101.workers.dev", "abyss-castle.fuso-fox.com")
KIND = "mobhits"           # サイト側の受け口の名前: /api/sheet/<シート名>/mobhits
SCHEMA = 1
COLUMNS = ["mob", "skill", "n", "total", "where"]

# EM 専用の技(jRO の表記・skill_names.json にある番号 5369〜5373・5380・5389〜5393・6517)。足すときはここだけ
EM_SKILLS = ("コンフラグレーション", "ライトニングランド", "ベナムスワンプ", "ダイヤモンドストーム",
             "テラドライブ", "エレメンタルバスター", "サイキックストリーム")

MAX_ROWS = 400
MIN_INTERVAL = 60          # 秒。この PC からは 1 分に 1 回まで
# 敵名・技名・場所に使える文字(ひらがな・カタカナ・漢字・英数字・空白と一部の記号)。メール・URL・IDらしいものは通さない
_TEXT = re.compile(r"^[ 　0-9A-Za-z぀-ヿ㐀-鿿（）()①-⑳\[\]・/ー+\-_.']{1,60}$")
_BAD = re.compile(r"https?|@|://", re.I)
_SHEET_BAD = re.compile(r"[\x00-\x1f/\\?#%]")


def _clean(s):
    s = str(s or "").strip()
    return s if _TEXT.match(s) and not _BAD.search(s) else ""


def is_em_skill(skill):
    """技名が EM 専用か。「エレメンタルバスター(火)」のような属性つきの表記も同じ技として数える。"""
    base = re.split(r"[(（\[]", str(skill or ""), 1)[0].strip()
    return base in EM_SKILLS


def collect(stats, monnames, char_names):
    """DmgCore.stats(キャラ -> 場所 -> "相手|技" -> [回数, 合計, ...])から、送る行を作る。
    条件: ① 技が EM 専用 ② 相手が「モンスターとして見かけた名前」③ 相手がこの PC のキャラ名ではない。
    キャラは混ぜて数える(誰の記録かは行に残さない)。戻り値: [[敵名, 技名, 回数, 合計ダメージ, 場所], ...](回数の多い順)"""
    mons = set(monnames or ())
    mine = {c for c in set(char_names or ()) | set(stats or {}) if c}
    agg = {}
    for char, places in (stats or {}).items():
        for where, rows in (places or {}).items():
            for k, v in (rows or {}).items():
                if "|" not in k or not isinstance(v, (list, tuple)) or len(v) < 2:
                    continue
                who, skill = k.split("|", 1)
                if not is_em_skill(skill) or who not in mons or who in mine:
                    continue
                if any(len(c) >= 2 and c in (who + skill + str(where)) for c in mine):      # キャラ名が文字の中に混ざっていたら捨てる
                    continue
                mob, sk, wh = _clean(who), _clean(skill), _clean(where)
                if not (mob and sk and wh):
                    continue
                try:
                    n, tot = int(v[0]), int(v[1])
                except (TypeError, ValueError):
                    continue
                if n <= 0 or tot < 0:
                    continue
                a = agg.setdefault((mob, sk, wh), [0, 0])
                a[0] += n
                a[1] += tot
    rows = [[m, s, a[0], a[1], w] for (m, s, w), a in agg.items()]
    rows.sort(key=lambda r: (-r[2], r[0], r[1], r[4]))
    return rows[:MAX_ROWS]


def build_payload(rows, version):
    ver = version if re.match(r"^[0-9A-Za-z._-]{1,32}$", str(version or "")) else ""
    return {"app": "fox-md-tracker", "kind": KIND, "v": SCHEMA, "ver": ver, "columns": COLUMNS, "rows": rows}


def digest_of(payload):
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def sheet_ok(name):
    name = str(name or "").strip()
    return bool(name) and len(name) <= 40 and not _SHEET_BAD.search(name)


def pass_ok(p):
    p = str(p or "")
    return 4 <= len(p) <= 64


def post_url(sheet, site=SITE):
    host = urllib.parse.urlparse(site).hostname or ""
    if not site.startswith("https://") or host not in ALLOWED_HOSTS:
        raise ValueError("送り先が古城サイトではありません")
    return "{}/api/sheet/{}/{}".format(site.rstrip("/"), urllib.parse.quote(str(sheet).strip().lower(), safe=""), KIND)


class MobLog(object):
    """プレビュー(送る中身)と送信。状態はメモリだけ(合言葉・送った記録はファイルに残さない)。"""

    def __init__(self, get_inputs, version, log=None, opener=None, clock=None):
        self.get_inputs = get_inputs        # () -> (stats, monnames, char_names)。呼ぶ側が lock を取る
        self.version = version
        self.log = log or (lambda *a: None)
        self.opener = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout, context=netutil.CTX))
        self.clock = clock or time.time
        self.last_at = 0.0
        self.sent = set()                   # 送りおえた digest(同じ中身を二度送らない)

    def preview(self):
        stats, mons, chars = self.get_inputs()
        rows = collect(stats, mons, chars)
        p = build_payload(rows, self.version)
        return {"payload": p, "digest": digest_of(p), "count": len(rows), "site": SITE, "already": digest_of(p) in self.sent,
                "wait": max(0, int(MIN_INTERVAL - (self.clock() - self.last_at)))}

    def send(self, digest, sheet, password):
        """見せた中身(digest)と今の中身が同じときだけ送る。戻り値: {"ok": True, "rows": n} / {"ok": False, "error": 文}"""
        if not sheet_ok(sheet):
            return {"ok": False, "error": "古城のシート名を入れてください"}
        if not pass_ok(password):
            return {"ok": False, "error": "合言葉は4〜64文字です"}
        pv = self.preview()
        if not pv["count"]:
            return {"ok": False, "error": "送れる記録がありません"}
        if str(digest or "") != pv["digest"]:
            return {"ok": False, "error": "記録が増えたので、内容が変わりました。もう一度、送る中身を確かめてください", "changed": True}
        if pv["already"]:
            return {"ok": False, "error": "この内容はもう送りました(新しい記録が増えたらまた送れます)"}
        if pv["wait"]:
            return {"ok": False, "error": "続けて送れません。あと{}秒待ってください".format(pv["wait"])}
        try:
            url = post_url(sheet)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        body = json.dumps(pv["payload"], ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, body, {"content-type": "application/json", "user-agent": "fox-md-tracker/" + (self.version or "0"),
                                                 "x-sheet-pass-enc": urllib.parse.quote(str(password), safe="")}, method="POST")
        self.last_at = self.clock()
        try:
            with self.opener(req, 15) as r:
                r.read()
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8")).get("error") or ""
            except Exception:
                msg = ""
            self.log("[ログ送信] 断られました({})".format(e.code))
            return {"ok": False, "error": msg or "サイトが断りました({})".format(e.code)}
        except Exception as e:
            self.log("[ログ送信] つながりません: {}".format(type(e).__name__))
            return {"ok": False, "error": "つながりません({})".format(type(e).__name__)}
        self.sent.add(pv["digest"])
        self.log("[ログ送信] {}行を古城サイトへ送りました".format(pv["count"]))
        return {"ok": True, "rows": pv["count"]}
