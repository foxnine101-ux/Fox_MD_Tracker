"""run_loop が1回のエラーで止まらないことの試験(保存の失敗・tick の中のエラー)。python tools/test_run_loop.py"""
import os, sys, threading, time, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import md_tracker as mt
T = tempfile.mkdtemp()
mt.STATE_FILE = os.path.join(T, "md_state.json"); mt.ACCOUNTS_FILE = os.path.join(T, "a.json")
mt.STATE_SAVE_SEC = 0
calls = {"n": 0, "ok": 0, "failed": 0}
class Core:
    changed = True; chars = {}; conn = {}; exp_stats = {}; account_aids = set()
    def tick(self):
        calls["n"] += 1
        if calls["n"] == 2: raise RuntimeError("tick の中のエラー(テスト)")
    def snapshot(self): return {}
real = mt.save_state
def flaky(core):
    if not calls["failed"]:
        calls["failed"] = 1; raise PermissionError("Drive がつかんでいる(テスト)")
    real(core); calls["ok"] += 1; core.changed = True
mt.save_state = flaky
mt.CHARS = None; mt.DMG = None; mt.LEDGER = None; mt.SNIFFER = None
stop = threading.Event()
th = threading.Thread(target=mt.run_loop, args=(Core(), threading.Lock(), {}, stop)); th.start()
time.sleep(5.5); stop.set(); th.join()
print("tick回数", calls["n"], "保存できた回数", calls["ok"], "生きていたか", calls["n"] >= 5)
assert calls["n"] >= 5 and calls["ok"] >= 1
print("OK")
