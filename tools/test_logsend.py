"""ログ送信(logsend_core)の試験。 python tools/test_logsend.py (通信はしない。urlopen を差しかえる。一時フォルダにだけ書く)

- 個人情報を消す: キャラ名・アカウントID・キャラID・IP(RO のサーバーは残す)・PC のユーザー名/PC 名・フォルダ・メール・URL の ?以降・鍵の値・長い英数字
- JSON はキー・文字・数まで置きかえる / 鍵のファイル(NEVER_SEND)は、渡されても送らない
- zip の中に元の値が1つも残らない / 見せた zip と同じものを送る / 5MB・10分に1回・同じ内容は二度送らない・送り先は fox-md-logs だけ
- 画面の JavaScript の構文
"""
import io, json, os, subprocess, sys, tempfile, urllib.error, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import logsend_core as L  # noqa: E402

fails = []


def check(label, ok):
    print(("OK  " if ok else "NG  ") + label)
    if not ok:
        fails.append(label)


T = tempfile.mkdtemp(prefix="logsend_")
HOME = os.path.join(T, "Users", "tarou_yamada")
DATA = os.path.join(T, "データ")
os.makedirs(DATA)
KEY = "k3y-SECRETVALUE-9876543210"
LONG = "A" * 40
LOGTXT = "\n".join([
    "[MD] ログイン フォックス太郎@18.182.57.201 アカウント 1838748 キャラ 150123456",
    "[通信] 接続元 192.168.1.5 -> 18.182.57.201:6121 / 203.0.113.77 / 版 2.58.124",
    "[設定] 保存先 " + DATA + "\\md_state.json と C:\\Users\\tarou_yamada\\Desktop\\x と C:/Users/tarou_yamada/y",
    "[メール] tarou@example.com へ https://hooks.example.com/a/b?token=abcdef&k=1 と https://user:pw@host.example/x",
    "[鍵] " + KEY + " と " + LONG + " と 12345678901234567890 / PC=DESKTOP-ABCD123 ユーザー tarou_yamada",
    "[被ダメ] ミラ から ベータさん へ 1234 ダメージ",
])
STATE = {"chars": {"フォックス太郎@18.182.57.201": {"gid": 150123456, "名前": "フォックス太郎"}, "ベータ@18.182.57.201": {}},
         "account_aids": [1838748], "gid_name": {"150123456": "フォックス太郎"}, "note": "owner ベータ", "n": 1838748, "ok": True, "cnt": 5}
paths = {}
for n, c in (("動作ログ.txt", LOGTXT), ("エラーログ.txt", "エラー " + HOME + "\\a.py\n")):
    paths[n] = os.path.join(DATA, n)
    open(paths[n], "w", encoding="utf-8").write(c)
paths["md_state.json"] = os.path.join(DATA, "md_state.json")
json.dump(STATE, open(paths["md_state.json"], "w", encoding="utf-8"), ensure_ascii=False)
paths["設定.json"] = os.path.join(DATA, "設定.json")
json.dump({"ウェブの送信キー": KEY}, open(paths["設定.json"], "w", encoding="utf-8"))


def scrub():
    return L.Scrubber(char_names={"フォックス太郎@18.182.57.201", "ベータ@18.182.57.201"}, account_ids={"1838748"}, char_ids={"150123456"}, secrets=[KEY],
                      user_names={"tarou_yamada"}, pc_names={"DESKTOP-ABCD123"}, data_dirs=[("データ置き場", DATA), ("ユーザーフォルダ", HOME)])


files = [(paths["動作ログ.txt"], "text"), (paths["エラーログ.txt"], "text"), (paths["md_state.json"], "json"), (paths["設定.json"], "json"),
         (os.path.join(DATA, "無いファイル.txt"), "text")]
b = L.build(files, scrub(), "2.58.125")
z = zipfile.ZipFile(io.BytesIO(b["zip"]))
names = z.namelist()
allt = "\n".join(z.read(n).decode("utf-8") for n in names)
check("zip に manifest と3ファイル(設定.json と無いファイルは入らない)", sorted(names) == ["files/md_state.json", "files/エラーログ.txt", "files/動作ログ.txt", "manifest.json"])
check("設定.json は『送らない』と一覧に出る", any(f["name"] == "設定.json" and not f["sent"] for f in b["files"]))
for label, secret in (("キャラ名(フル)", "フォックス太郎"), ("キャラ名(2人目)", "ベータ"), ("アカウントID", "1838748"), ("キャラID", "150123456"), ("ローカルIP", "192.168.1.5"),
                      ("外部IP", "203.0.113.77"), ("ユーザー名", "tarou_yamada"), ("PC名", "DESKTOP-ABCD123"), ("メール", "tarou@example.com"),
                      ("URLのトークン", "abcdef"), ("URLのパスワード", "user:pw"), ("鍵の値", KEY), ("長い英数字", LONG), ("長い数字", "12345678901234567890"), ("データ置き場", DATA)):
    check("残らない: " + label, secret not in allt and secret not in "\n".join(n for n in names))
check("RO のサーバー IP は残す", "18.182.57.201" in allt)
check("版の番号(3つ並び)は IP と間違えない", "版 2.58.124" in allt)
check("キャラ名は同じ番号に置きかえる(同じキャラ=同じ番号)", allt.count("キャラ1") >= 3 and "キャラ2" in allt)
check("JSON のキーも置きかえる", "キャラ1@18.182.57.201" in z.read("files/md_state.json").decode("utf-8") or "キャラ" in z.read("files/md_state.json").decode("utf-8"))
st = json.loads(z.read("files/md_state.json").decode("utf-8"))
check("JSON の数のID(1838748)は置きかえる・ふつうの数と真偽は残す", st["n"] == "アカウントID1" and st["cnt"] == 5 and st["ok"] is True and st["account_aids"] == ["アカウントID1"])
man = json.loads(z.read("manifest.json").decode("utf-8"))
kinds = {r["kind"] for r in man["scrubbed"]}
for k in ("キャラ名", "アカウントID", "IP アドレス", "メールアドレス", "設定に入っている鍵・合言葉の値"):
    check("消した一覧に出る: " + k, k in kinds)
check("消した一覧には元の値を書かない", "tarou" not in json.dumps(man, ensure_ascii=False) and "1838748" not in json.dumps(man, ensure_ascii=False))
check("manifest に版と日付", man["ver"] == "2.58.125" and man["created"].endswith("Z"))
check("見本も消したあとの文字", all("フォックス太郎" not in ln for f in b["files"] for ln in f["sample"]))

# 大きいログは終わりだけ・5MB 以内
big = os.path.join(DATA, "大きい.txt")
with open(big, "w", encoding="utf-8") as f:
    for i in range(200000):
        f.write("行 %d フォックス太郎 abcdefghij%d\n" % (i, i * 7919))
b2 = L.build([(big, "text")], scrub(), "1")
check("大きいログは終わりだけで 5MB 以内", 0 < b2["zip_bytes"] <= L.MAX_ZIP and "終わり" in b2["files"][0]["note"])
check("終わりの行が残る", b"199999" in zipfile.ZipFile(io.BytesIO(b2["zip"])).read("files/大きい.txt"))
check("空なら zip を作らない", L.build([], scrub(), "1")["zip"] == b"")

# 送信
calls = []


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def ok_open(req, timeout):
    calls.append(req)
    return Resp(b'{"ok":true}')


clock = [1000.0]
ls = L.LogSend(lambda: (files, scrub()), "2.58.125", opener=ok_open, clock=lambda: clock[0])
check("プレビューの前は送れない", not ls.send("x")["ok"] and not calls)
pv = ls.preview()
check("プレビューに一覧・消したもの・送らないファイル", pv["files"] and pv["removed"] and "設定.json" in pv["never"])
check("見せた中身と違う digest は送らない", not ls.send("0" * 16)["ok"] and not calls)
r = ls.send(pv["digest"])
check("送れる", r["ok"] and len(calls) == 1)
req = calls[0]
check("送るのは見せた zip そのもの", req.data == ls.cache["zip"] and L.hashlib.sha256(req.data).hexdigest()[:16] == pv["digest"])
check("送り先は fox-md-logs の /upload・zip・版の見出し", req.full_url == L.SITE + "/upload" and req.get_header("Content-type") == "application/zip" and req.get_header("X-fox-ver") == "2.58.125")
check("見出し・URL に鍵や個人情報が無い", not any(s in (req.full_url + str(req.headers)) for s in ("tarou", KEY, "1838748", "Authorization")))
check("同じ中身は二度送らない", not ls.send(pv["digest"])["ok"] and len(calls) == 1)
clock[0] += 30
open(paths["動作ログ.txt"], "a", encoding="utf-8").write("新しい行\n")
pv2 = ls.preview()
check("ログが増えても 10 分以内は送れない", pv2["wait"] > 0 and not ls.send(pv2["digest"])["ok"] and len(calls) == 1)
clock[0] += 601
pv2 = ls.preview()
check("10分たてば送れる", ls.send(pv2["digest"])["ok"] and len(calls) == 2)
clock[0] += 1000
pv3 = ls.preview(); clock[0] += 1801
check("見せてから30分たった内容は送らない", not ls.send(pv3["digest"])["ok"])


def deny(req, timeout):
    raise urllib.error.HTTPError(req.full_url, 429, "x", {}, io.BytesIO('{"error":"続けて送れません。1時間あけてください"}'.encode("utf-8")))


ls2 = L.LogSend(lambda: (files, scrub()), "1", opener=deny, clock=lambda: 5000.0)
r = ls2.send(ls2.preview()["digest"])
check("受け口が断ったらその理由を返し、送った扱いにしない", not r["ok"] and "1時間" in r["error"] and not ls2.sent)
ls3 = L.LogSend(lambda: (files, scrub()), "1", opener=lambda q, t: (_ for _ in ()).throw(OSError("x")), clock=lambda: 9000.0)
check("つながらなくても落ちない", not ls3.send(ls3.preview()["digest"])["ok"])
for bad in ("http://fox-md-logs.foxnine101.workers.dev", "https://evil.example.com", "https://fox-md-logs.foxnine101.workers.dev.evil.com"):
    try:
        L.post_url(bad)
        check("送り先を固定 " + bad, False)
    except ValueError:
        check("送り先を固定 " + bad, True)

src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "logsend_core.py"), encoding="utf-8").read()
check("コードに Cloudflare のトークン・鍵らしいものが無い", not any(s in src for s in ("Bearer ", "cfut_", "API_TOKEN", "ADMIN_TOKEN")))

js = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "38_logsend.js")
try:
    check("web/38_logsend.js の構文", subprocess.run(["node", "--check", js], capture_output=True).returncode == 0)
except FileNotFoundError:
    print("-- node が無いので JavaScript の構文は未確認")
print("\n不合格 {} 件".format(len(fails)))
sys.exit(1 if fails else 0)
