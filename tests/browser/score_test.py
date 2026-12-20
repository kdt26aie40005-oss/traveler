# 段階4b：js/score.js のブラウザのテスト（Chrome を自動で動かす。使い方は browser_test.py と同じ）
#   python tests/browser/score_test.py
#   - score.js だけを読み込む確認用のページ（このテストの中で作る。ファイルは足さない）で、関数の答えを確かめる
#   - 公開版の画面（index.html）は score.js を読み込まず、今までどおり動くことを確かめる
import os
import sys
import threading
import time
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
if os.environ.get("TRAVELER_PYLIB"):
    sys.path.insert(0, os.environ["TRAVELER_PYLIB"])
try:
    from selenium import webdriver
    from selenium.webdriver.support.ui import WebDriverWait
except ImportError:
    print("Selenium が見つかりません。README の「ブラウザのテスト」の手順で入れてください。")
    sys.exit(2)

PAGE = b'<!doctype html><meta charset="utf-8"><title>score</title><script src="js/score.js"></script>'
REQUESTS = []


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=REPO, **k)

    def log_message(self, *a):
        pass

    def do_GET(self):
        REQUESTS.append(self.path)
        if self.path == "/__score_test__":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE)
            return
        super().do_GET()


srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
BASE = f"http://127.0.0.1:{srv.server_address[1]}/"
threading.Thread(target=srv.serve_forever, daemon=True).start()

opts = webdriver.ChromeOptions()
opts.add_argument("--headless=new")
opts.set_capability("goog:loggingPrefs", {"browser": "ALL"})
d = webdriver.Chrome(options=opts)
W = WebDriverWait(d, 15)
d.execute_cdp_cmd("Network.enable", {})
d.execute_cdp_cmd("Network.setBlockedURLs", {"urls": ["*open-meteo.com*", "*docs.google.com*"]})
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(("OK  " if ok else "NG  ") + name + (f"（{detail}）" if detail and not ok else ""))


def js(code):
    return d.execute_script(code)


try:
    d.get(BASE + "__score_test__")
    W.until(lambda _: js("return typeof Score") == "object")
    r = js("""return Score.crowd({crowd: {state: 'qualified', conf: 3, basis: 's', asOf: '2027-03-01',
              c: 0.314, pts: 24, ptsS: 22.5}})""")
    check("評価条件を満たす：点数を出す", r["text"] == "24.0点" and r["label"] == "評価条件を満たす"
          and r["basis"] == "アンケートだけで評価" and not r["provisional"], r)
    r = js("""return Score.crowd({crowd: {state: 'provisional', conf: 2, basis: 'es', asOf: '2027-03-01',
              c: 0.379, pts: 21.7, ptsS: 25.7, conflict: true}})""")
    check("暫定評価：「暫定」と食い違いの確認中", r["text"] == "21.7点（暫定）"
          and r["label"] == "暫定評価（食い違いの確認中）" and r["conflict"], r)
    r = js("return Score.crowd({crowd: {state: 'reference', conf: 1, basis: 's', asOf: '2027-03-01', pts: 30}})")
    check("参考情報あり：点数を出さない（欄に点数があっても）", r["pts"] is None and r["ptsS"] is None
          and "点数は出しません" in r["text"], r)
    r = js("return Score.crowd({crowd: {state: 'nodata', conf: 0, basis: null, asOf: '2027-03-01'}})")
    check("データなし：「混雑の情報はまだありません」", r["text"] == "混雑の情報はまだありません" and r["pts"] is None, r)
    check("crowd がない古いパック・壊れた欄では何も出さない",
          js("return [Score.crowd({}), Score.crowd({crowd: 'x'}), Score.crowd({crowd: {state: 'good'}}), Score.crowd(null)]")
          == [None, None, None, None])
    r = js("return Score.crowd({crowd: {state: 'provisional', conf: 2, basis: 's', asOf: '2027-03-01', pts: 'abc'}})")
    check("点数の欄が壊れていたら点数を出さない", r["pts"] is None and r["text"] == "暫定評価", r)
    r = js("""const s = {comfort: {wd: {am: [80, 2], day: null, pm: null}, off: {am: null, day: [33, 1], pm: null}}};
              return [Score.comfort(s, 'wd', 'am'), Score.comfort(s, 'wd', 'pm'), Score.comfort({}, 'off', 'day'),
                      Score.comfort(s, 'holiday', 'am')]""")
    check("快適度：ある区分は点数、ない区分は「情報不足」", r[0] == {"score": 80, "conf": 2, "text": "80点"}
          and r[1]["text"] == "情報不足" and r[2]["score"] is None and r[3] is None, r)
    r = js("""return Score.judge({judge: {status: 'certified', missing: ['知名度：未評価', 3]}})""")
    check("判定は段階4bでは必ず「評価中」", r == {"status": "evaluating", "label": "評価中", "missing": ["知名度：未評価"]}, r)
    r = js("""return [Score.isAnaba({famous: false}), Score.isAnaba({famous: true}),
                      Score.isAnaba({famous: false, judge: {status: 'general'}, crowd: {state: 'nodata'}}),
                      Score.isAnaba({famous: true, crowd: {state: 'qualified', pts: 30}})]""")
    check("穴場候補は今と同じ（famous だけで決める）", r == [True, False, True, False], r)
    r = js("return Score.summary({famous: false})")
    check("まとめ：合計点は出さず、知名度・魅力は未評価", r["total"] is None and r["fame"] == "未評価"
          and r["judge"]["label"] == "評価中" and r["crowd"] is None and r["anaba"], r)

    # 公開版の画面：score.js を読み込まない・今までどおり動く
    REQUESTS.clear()
    d.get(BASE + "index.html")
    W.until(lambda _: js("return !!document.querySelector('#g-next')"))
    for _ in range(6):   # はじめの案内（browser_test.py と同じ手順）
        if not js("return !!document.querySelector('#g-next')"):
            break
        js("document.querySelector('#g-next').click()")
        time.sleep(0.2)
    W.until(lambda _: js("return !!document.querySelector('[data-dl=\"kobe-sannomiya\"]')"))
    js("document.querySelector('[data-dl=\"kobe-sannomiya\"]').click()")
    W.until(lambda _: js("return !!document.querySelector('#tab-home .hero')"))
    time.sleep(1)
    check("公開版の画面が起動し、穴場の印が出る", js("return document.querySelectorAll('#tab-home [data-spot]').length") > 0)
    check("公開版の画面は score.js を読み込まない", js("return typeof Score") == "undefined"
          and not any("score.js" in p for p in REQUESTS), [p for p in REQUESTS if "score" in p])
    sw_text =d.execute_async_script("const done = arguments[0]; fetch('sw.js').then(r => r.text()).then(done)")
    check("オフラインの保存（sw.js）にも入れていない", "score.js" not in sw_text)
    errs = [l for l in d.get_log("browser") if l["level"] == "SEVERE" and "ERR_BLOCKED" not in l["message"]
            and "open-meteo" not in l["message"] and "favicon" not in l["message"]]
    check("コンソールにエラーがない", not errs, [e["message"][:160] for e in errs])
except Exception:
    traceback.print_exc()
    RESULTS.append(("テストの途中で止まった", False, ""))
finally:
    d.quit()
    srv.shutdown()

ng = [r for r in RESULTS if not r[1]]
print(f"\n結果：{len(RESULTS) - len(ng)}件 OK／{len(ng)}件 NG")
for n, _, det in ng:
    print("  NG:", n, det)
sys.exit(1 if ng else 0)
