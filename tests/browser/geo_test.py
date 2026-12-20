# 位置情報と混雑アンケートのブラウザのテスト（Chrome を自動で動かす）
# 使い方・必要なものは README の「ブラウザのテスト」を見てください。
#   python tests/browser/geo_test.py
# 確かめること：
#   位置情報の説明（用途ごと）・断ったときに設定が変わらない・理由の表示（OFF／ブラウザで拒否／取れない／時間切れ／誤差／距離）
#   誤差100m・距離150mの境目・同じ欄での再許可・設定の状態表示・試験モード（送らない・混ざらない・間隔とカードに影響しない）
#   試験モードの公開範囲（localhost・127.0.0.1 だけ。ほかのアドレスや RELEASE=true では出ない）・チェックイン・撮影
import json
import os
import re
import sys
import threading
import time
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
if os.environ.get("TRAVELER_PYLIB"):   # Selenium を別のフォルダに入れたとき
    sys.path.insert(0, os.environ["TRAVELER_PYLIB"])
try:
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
except ImportError:
    print("Selenium が見つかりません。README の「ブラウザのテスト」の手順で入れてください。")
    sys.exit(2)

APP_JS = open(os.path.join(REPO, "js", "app.js"), encoding="utf-8").read()
VER = re.search(r'const APP_VERSION = "([^"]+)"', APP_JS).group(1)
POSTS = []

# 配信のときだけ js/app.js を書き換える道（テスト用。リポジトリのファイルは変えない）
#   /rel/ …… RELEASE を true にする（公開版の確認）
#   /ui/ …… 試験モードの欄を、条件に関係なく表示する（選んだときの再確認を試す）
#   /raw/ …… 欄を表示し、選んだときの再確認も外す（使う直前の再確認を試す）
UI_FROM = '${testAllowed() && on("survey") ? `<h3>開発用'
UI_TO = '${on("survey") ? `<h3>開発用'
PICK_FROM = 'testGeo = testAllowed() && e.target.value in TEST_GEO ? e.target.value : "";'
PICK_TO = 'testGeo = e.target.value;'
VARIANTS = {
    "rel": [("const RELEASE = false;", "const RELEASE = true;")],
    "ui": [(UI_FROM, UI_TO)],
    "raw": [(UI_FROM, UI_TO), (PICK_FROM, PICK_TO)],
}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=REPO, **k)

    def log_message(self, *a):
        pass

    def do_GET(self):
        m = re.match(r"^/(rel|ui|raw)/(.*)$", self.path.split("?")[0])
        if not m:
            return super().do_GET()
        rel = m.group(2) or "index.html"
        p = os.path.join(REPO, rel)
        if not os.path.isfile(p):
            return self.send_error(404)
        data = open(p, "rb").read()
        if rel == "js/app.js":
            for a, b in VARIANTS[m.group(1)]:
                if a.encode() not in data:   # 書き換える場所がなければ、テストが空振りしないよう止める
                    return self.send_error(500, "variant target not found")
                data = data.replace(a.encode(), b.encode())
        self.send_response(200)
        self.send_header("Content-Type", self.guess_type(p))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8")
        if "formResponse" in self.path:
            POSTS.append({k: v[0] for k, v in parse_qs(body).items()})
        self.send_response(200)
        self.end_headers()


srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
# localhost 以外のアドレスの代わり（公開サイト github.io などを想定）。Chrome の中だけで 127.0.0.1 に向ける
OTHER_HOST = "traveler-pages.test"

pack = json.load(open(os.path.join(REPO, "data", "packs", "kobe.json"), encoding="utf-8"))
SP = {s["id"]: s for s in pack["spots"]}
# ホームに出る有名なスポット（どれも互いに150mより離れている）
A, B, C, D, E, F = "kitano", "ikuta", "nankinmachi", "meriken", "minatogawa", "harborland"
for x in (A, B, C, D, E, F):
    assert SP[x].get("r") in (None, 150), f"{x} の判定の距離が150mではない"

RESULTS = []
d = W = cdp = None
HOST = "127.0.0.1"


def base(host=None):
    return f"http://{host or HOST}:{PORT}/"


def origin(host=None):
    return base(host).rstrip("/")


def start_browser():
    global d, W, cdp
    opts = webdriver.ChromeOptions()
    opts.add_argument("--headless=new")
    opts.add_argument("--window-size=420,900")
    opts.add_argument(f"--host-resolver-rules=MAP {OTHER_HOST} 127.0.0.1")
    # http でも位置情報などが使えるように、このアドレスだけ安全な場所として扱う（本物の公開サイトは https）
    opts.add_argument(f"--unsafely-treat-insecure-origin-as-secure={origin(OTHER_HOST)}")
    opts.set_capability("goog:loggingPrefs", {"browser": "ALL"})
    d = webdriver.Chrome(options=opts)
    W = WebDriverWait(d, 15)
    cdp = d.execute_cdp_cmd
    cdp("Network.enable", {})
    cdp("Network.setBlockedURLs", {"urls": ["*open-meteo.com*", "*docs.google.com*"]})


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(("OK  " if ok else "NG  ") + name + (f"（{detail}）" if detail and not ok else ""))


def perm(setting, host=None):
    cdp("Browser.setPermission", {"origin": origin(host), "permission": {"name": "geolocation"}, "setting": setting})


def at(spot_id, acc=10, dlat=0.0002):
    s = SP[spot_id]
    cdp("Emulation.setGeolocationOverride", {"latitude": s["lat"] + dlat, "longitude": s["lng"], "accuracy": acc})


def js(code, *args):
    return d.execute_script(code, *args)


def ajs(code):
    return d.execute_async_script("const done = arguments[arguments.length - 1];(async () => {" + code + "})().then(done, e => done('ERR ' + e));")


def wait_css(sel):
    return W.until(lambda _: d.find_element(By.CSS_SELECTOR, sel))


def gone(sel):
    return not d.find_elements(By.CSS_SELECTOR, sel)


def click(sel):
    el = wait_css(sel)
    js("arguments[0].scrollIntoView({block:'center'})", el)
    js("arguments[0].click()", el)


def text(sel):
    els = d.find_elements(By.CSS_SELECTOR, sel)
    return els[0].text if els else ""


def st():
    return ajs("const s = await Store.load(); return JSON.parse(JSON.stringify({ useGeo: s.settings.useGeo, survey: s.survey || null }));")


def reset_real():
    """本物の回答の記録・送信待ち・カードの印を空にする（同じスポットを続けて使えるように）。試験の記録は残す"""
    ajs("const s = await Store.load(); s.survey.list = []; s.survey.queue = []; s.survey.card = {}; await Store.flush(); return 1;")


def checkins():
    return ajs("const t = await Store.listTrips(); return t.flatMap(x => x.points).filter(p => p.kind === 'checkin').length;")


def set_form():
    js(f"""Survey.FORM.url = '{base()}fake/viewform';
      Object.keys(Survey.FORM.entry).forEach(k => Survey.FORM.entry[k] = 'entry.' + k);""")


def tab(name):
    click(f'.tabbar [data-tab="{name}"]')


def open_spot(spot_id):
    tab("home")
    click(f'#tab-home [data-spot="{spot_id}"]')
    wait_css("#sheet:not([hidden]) .sheet-title")


def close_sheet():
    if not js("return document.querySelector('#sheet').hidden"):
        click("#sheet .sheet-close")
        W.until(lambda _: js("return document.querySelector('#sheet').hidden"))


def wait_text(sel, words, t=10):
    end = time.time() + t
    while time.time() < end:
        if all(w in text(sel) for w in words):
            return True
        time.sleep(0.2)
    return False


def setup(path="", host="127.0.0.1"):
    """はじめの案内を進めて神戸の地域パックを入れる（案内が済んでいれば飛ばす）"""
    global HOST
    HOST = host
    d.get(base() + path + "index.html")
    W.until(lambda _: d.find_elements(By.CSS_SELECTOR, "#g-next") or d.find_elements(By.CSS_SELECTOR, "#tab-home .hero"))
    if d.find_elements(By.CSS_SELECTOR, "#g-next"):
        for _ in range(6):
            if gone("#g-next"):
                break
            click("#g-next")
            time.sleep(0.2)
        click('[data-dl="kobe-sannomiya"]')
        wait_css("#tab-home .hero")
        ajs("const s = await Store.load(); s.flags.personaAsked = true; s.survey = { list: [], queue: [], send: true }; await Store.flush(); return 1;")
        d.refresh()
        wait_css("#tab-home .hero")
    # 同じアドレスで別の道（/ui/ など）を開くと、その道の Service Worker に切り替わったときに
    # アプリが1回だけ自動で読み込み直す。テストの途中で読み込み直されないよう、切り替わるまで待つ
    sw = base() + path + "sw.js"
    W.until(lambda _: js("return navigator.serviceWorker.controller && navigator.serviceWorker.controller.scriptURL") == sw)
    time.sleep(1)
    wait_css("#tab-home .hero")
    set_form()


def pick_test(key):
    tab("settings")
    js(f"const s = document.querySelector('#s-test-geo'); s.value = '{key}'; s.dispatchEvent(new Event('change'));")
    time.sleep(0.2)
    wait_css("#s-test-geo")   # 設定の画面を描き直し終わるまで待つ


def test_value():
    return wait_css("#s-test-geo").get_attribute("value")


def photo_start():
    tab("camera")
    wait_css("#cam-file").send_keys(os.path.join(REPO, "icons", "icon-512.png"))
    W.until(lambda _: js("return !document.querySelector('#cam-shot').hidden"))
    js("document.querySelector('#cam-result').innerHTML = ''")
    click("#cam-shot")


def console_errors():
    return [l for l in d.get_log("browser") if l["level"] == "SEVERE" and "open-meteo" not in l["message"]
            and "ERR_BLOCKED" not in l["message"] and "favicon" not in l["message"]]


try:
    start_browser()
    perm("granted")
    setup()

    # ---------- アンケートの説明はアンケート用。詳細画面は残る。「今はやめておく」は設定を変えない ----------
    at(A)
    open_spot(A)
    click("#survey [data-lv='3']")
    wait_css("#survey #sv-geo-yes")
    sv = text("#survey")
    check("説明：アンケートの説明はアンケート用の文", "混雑アンケートで、位置情報を使います" in sv and "撮影の瞬間" not in sv, sv[:80])
    check("説明：アンケート欄の中に出る（詳細画面は残る）", SP[A]["name"] in text("#sheet .sheet-title") and gone("#geo-yes"))
    click("#survey #sv-geo-no")
    W.until(lambda _: "中止しました" in text("#survey"))
    s0 = st()
    check("断る：「今はやめておく」でアンケートだけ中止（位置情報の設定は未選択のまま）", s0["useGeo"] is None and s0["survey"]["list"] == [], s0["useGeo"])
    check("断る：中止の理由がアンケート欄に残り、ボタンも残る", "変わっていません" in text("#survey") and not gone("#survey [data-lv]"))
    close_sheet()
    # 撮影の説明は前の版と同じ。アンケートで断った後も、撮影では前のとおり聞かれる
    photo_start()
    wait_css("#geo-no")
    ph = text("#sheet-body")
    check("断る：アンケートで断った後も、撮影では前の版の説明が出る", "撮影の瞬間だけ、位置情報を使います" in ph and "使わずに撮る" in ph, ph[:60])
    click("#geo-no")
    wait_css("#cam-result .result-box")
    check("撮影：「使わずに撮る」は前のとおり設定をOFFに保存", st()["useGeo"] is False)
    check("撮影：結果のお知らせ（位置情報を使っていない）は前のとおり", "位置情報を使っていないため" in text("#cam-result"))

    # ---------- アプリ内の設定がOFF ----------
    open_spot(A)
    click("#survey [data-lv='3']")
    ok = wait_text("#survey .survey-why", ["位置情報がOFF", "位置情報を使う"])
    check("OFF：アプリの設定がOFFのときは、その理由と設定の案内", ok, text("#survey .survey-why"))
    check("OFF：記録しない", st()["survey"]["list"] == [])
    close_sheet()

    # ---------- 設定画面とブラウザの許可 ----------
    tab("settings")
    W.until(lambda _: text("#s-geo-status"))
    check("設定：名前が「位置情報を使う（…混雑アンケート）」", "位置情報を使う（キャラの成長・限定衣装・チェックイン・混雑アンケート）" in text("#tab-settings"))
    check("設定：OFFのときの表示", "OFFです" in text("#s-geo-status"))
    perm("denied")
    click("#s-geo")   # ONにする
    ok = wait_text("#s-geo-status", ["拒否されています", "アプリの設定はONですが"])
    check("設定：アプリでONでも、ブラウザで拒否なら警告と手順を出す", ok and "Android" in text("#s-geo-status"), text("#s-geo-status")[:120])
    check("設定：スイッチは ON（アプリの設定）", js("return document.querySelector('#s-geo').checked") and st()["useGeo"] is True)

    # ---------- ブラウザで拒否（アプリはON） ----------
    open_spot(A)
    click("#survey [data-lv='3']")
    ok = wait_text("#survey .survey-why", ["ブラウザ", "許可されていません"])
    why = text("#survey .survey-why")
    check("拒否：理由と再許可の手順（Android・iPhone）", ok and "Android" in why and "iPhone" in why, why[:120])
    check("拒否：「アプリの設定をON」とは案内しない", "位置情報を使う」をON" not in why)
    check("拒否：記録しない", st()["survey"]["list"] == [])
    # 同じアンケート欄のまま、ブラウザで許可に戻して、同じボタンをもう一度押す
    perm("granted")
    at(A)
    n = len(POSTS)
    click("#survey [data-lv='3']")
    ok = bool(wait_css("#survey [data-cf]"))
    check("再許可：同じアンケート欄で、もう一度押すと答えられる（別のスポットに移らない）", ok and SP[A]["name"] in text("#sheet .sheet-title"))
    click("#sv-skip")
    W.until(lambda _: len(POSTS) > n)
    check("再許可：回答が記録・送信される", POSTS[-1].get("entry.spot") == A and st()["survey"]["list"][0]["spot"] == A, POSTS[-1])
    close_sheet()
    reset_real()
    # チェックイン・撮影でも拒否のとき
    perm("denied")
    open_spot(A)
    click("#checkin")
    check("拒否：チェックインもブラウザの許可を案内", wait_text("#toast", ["ブラウザ"]), text("#toast"))
    close_sheet()
    photo_start()
    wait_css("#cam-result .result-box")
    check("拒否：撮影は前のとおり（成長はお休み）", "位置情報を使っていないため" in text("#cam-result"))
    perm("granted")
    tab("settings")
    check("設定：許可に戻すと表示も変わる", wait_text("#s-geo-status", ["ブラウザでも許可"]), text("#s-geo-status"))

    # ---------- 位置が取れない・時間切れ ----------
    cdp("Emulation.setGeolocationOverride", {})   # 位置が取れない状態
    open_spot(B)
    click("#survey [data-lv='2']")
    check("取れない：理由（GPS を確かめる）", wait_text("#survey .survey-why", ["GPS"], 15), text("#survey .survey-why"))
    check("取れない：記録しない", st()["survey"]["list"] == [])
    close_sheet()
    # 時間切れ：ブラウザの位置の取得を「時間切れ（code 3）」で返すように差し替える
    js("window.__gcp = navigator.geolocation.getCurrentPosition;"
       "navigator.geolocation.getCurrentPosition = (ok, ng) => setTimeout(() => ng({ code: 3, message: 'Timeout expired' }), 50);")
    open_spot(B)
    click("#survey [data-lv='2']")
    check("時間切れ：理由（時間がかかった）", wait_text("#survey .survey-why", ["時間がかかりました"]), text("#survey .survey-why"))
    check("時間切れ：記録しない・送らない", st()["survey"]["list"] == [] and st()["survey"]["queue"] == [])
    check("時間切れ：もう一度押せるようにボタンが残る", not gone("#survey [data-lv]"))
    js("navigator.geolocation.getCurrentPosition = window.__gcp;")
    close_sheet()

    # ---------- 誤差（100m まで）と距離（150m まで） ----------
    at(B, acc=250)
    open_spot(B)
    click("#survey [data-lv='2']")
    check("誤差：約250m のときは理由を出す", wait_text("#survey .survey-why", ["誤差", "250m"]), text("#survey .survey-why"))
    at(B, acc=101)
    click("#survey [data-lv='2']")
    check("誤差：101m のときは答えられない", wait_text("#survey .survey-why", ["誤差", "101m"]), text("#survey .survey-why"))
    check("誤差：101m のときは記録しない", st()["survey"]["list"] == [])
    at(B, acc=100)
    n = len(POSTS)
    click("#survey [data-lv='2']")
    check("誤差：100m ちょうどなら答えられる（同じ欄で）", bool(wait_css("#survey [data-cf]")))
    click("#sv-skip")
    W.until(lambda _: len(POSTS) > n)
    check("誤差：100m の回答が記録・送信される", POSTS[-1].get("entry.spot") == B and POSTS[-1].get("entry.version") == VER, POSTS[-1])
    close_sheet()
    reset_real()
    at(C, dlat=0.01)
    open_spot(C)
    click("#survey [data-lv='4']")
    check("距離：遠いときは距離と理由（150m以内）を残す", wait_text("#survey .survey-why", ["離れています", "150m以内"]), text("#survey .survey-why"))
    at(C, dlat=160 / 111000)
    click("#survey [data-lv='4']")
    check("距離：160m 離れていると答えられない", wait_text("#survey .survey-why", ["約160m"]), text("#survey .survey-why"))
    check("距離：遠いときは記録しない", st()["survey"]["list"] == [])
    at(C, dlat=140 / 111000)
    n = len(POSTS)
    click("#survey [data-lv='4']")
    check("距離：140m なら答えられる", bool(wait_css("#survey [data-cf]")))
    click("#sv-skip")
    W.until(lambda _: len(POSTS) > n)
    close_sheet()
    reset_real()

    # ---------- チェックイン ----------
    n_ck = checkins()
    at(E, dlat=0.01)
    open_spot(E)
    click("#checkin")
    check("チェックイン：遠いときは理由を出す", wait_text("#toast", ["離れています"]), text("#toast"))
    time.sleep(0.3)
    check("チェックイン：遠いときは記録しない", checkins() == n_ck)
    at(E, acc=101)
    click("#checkin")
    check("チェックイン：誤差101m のときは記録しない", wait_text("#toast", ["誤差"]) and checkins() == n_ck, text("#toast"))
    at(E)
    click("#checkin")
    check("チェックイン：近くにいればできる", wait_text("#toast", ["チェックインしました"]), text("#toast"))
    time.sleep(0.3)
    check("チェックイン：記録がちょうど1件増える", checkins() == n_ck + 1, checkins())
    close_sheet()

    # ---------- 試験モード（このブラウザは 127.0.0.1） ----------
    tab("settings")
    check("公開範囲：127.0.0.1・RELEASE=false では試験モードが出る", not gone("#s-test-geo"))
    pick_test("near")
    cdp("Emulation.setGeolocationOverride", {})   # 本物の位置は取れない状態にしておく
    before = st()["survey"]
    n = len(POSTS)
    open_spot(D)
    check("試験：アンケート欄に試験モードの帯", "試験モード" in text("#survey .test-banner"))
    click("#survey [data-lv='5']")
    wait_css("#survey [data-cf]")
    click("#survey [data-cf='2']")
    check("試験：完了の文（送信していない）", wait_text("#survey", ["試験用の記録にだけ保存"]))
    time.sleep(0.5)
    after = st()["survey"]
    check("試験：回答は試験用の記録にだけ入る", len(after["test"]) == 1 and after["test"][0]["spot"] == D and after["test"][0]["comfort"] == 2 and after["test"][0]["test"] is True, after.get("test"))
    check("試験：本物の記録・送信待ち・カードの印は変わらない", after["list"] == before["list"] and after["queue"] == before["queue"] and after.get("card") == before.get("card"))
    check("試験：何も送られない", len(POSTS) == n)
    close_sheet()
    open_spot(D)
    check("試験：60分の間隔に関係しない（すぐまた答えられる）", not gone("#survey [data-lv]") and "あと" not in text("#survey"))
    close_sheet()
    pick_test("far")
    open_spot(D)
    click("#survey [data-lv='5']")
    check("試験：遠い位置では距離制限で答えられない", wait_text("#survey .survey-why", ["離れています"]))
    close_sheet()
    for key, word in (("browser", "ブラウザ"), ("unavailable", "GPS"), ("inaccurate", "誤差")):
        pick_test(key)
        open_spot(D)
        click("#survey [data-lv='5']")
        check(f"試験：{key} の理由が出る", wait_text("#survey .survey-why", [word]), text("#survey .survey-why"))
        close_sheet()
    check("試験：試験の記録は1件のまま・何も送られない", len(st()["survey"]["test"]) == 1 and len(POSTS) == n)
    # 試験の記録は最大10件
    pick_test("near")
    for i in range(11):
        open_spot([A, B, C, D, E, F][i % 6])
        click("#survey [data-lv='3']")
        wait_css("#survey [data-cf]")
        click("#sv-skip")
        wait_text("#survey", ["試験用の記録にだけ保存"])
        close_sheet()
    s_t = st()["survey"]
    check("試験：試験の記録は最大10件", len(s_t["test"]) == 10, len(s_t["test"]))
    check("試験：11回答えても本物の記録・送信待ちは空のまま・何も送られない", s_t["list"] == [] and s_t["queue"] == [] and len(POSTS) == n)
    # 試験で答えたスポットでも、本物の位置で撮れば、撮影後のカードがいつもどおり出る
    pick_test("")
    at(D)
    photo_start()
    wait_css("#cam-result .result-box")
    card = wait_css("#cam-survey")
    check("試験の後の撮影：本物の位置で撮れば、撮影後のカードが出る", SP[D]["name"] in card.text, card.text[:60])
    check("試験の後の撮影：カードに試験モードの帯は出ない", gone("#cam-survey .test-banner"))
    n = len(POSTS)
    click("#cam-survey [data-lv='1']")
    wait_css("#cam-survey [data-cf]")
    click("#sv-skip")
    W.until(lambda _: len(POSTS) > n)
    s_r = st()["survey"]
    check("試験の後の撮影：カードの回答は本物の記録に入り、送られる", POSTS[-1].get("entry.spot") == D and s_r["list"][0]["spot"] == D and not s_r["list"][0].get("test"), POSTS[-1])
    check("試験の後の撮影：試験の記録は変わらない（10件）", len(s_r["test"]) == 10)
    photo_start()
    wait_css("#cam-result .result-box")
    time.sleep(0.3)
    check("試験の後の撮影：同じスポットのカードは1日1回（いつもどおり）", gone("#cam-survey"))
    open_spot(D)
    check("試験の後：本物の回答の後は、いつもどおり60分あける", "あと" in text("#survey"))
    check("試験：OFFのときは帯が出ない", gone("#survey .test-banner"))
    close_sheet()
    # 読み込み直すとOFF
    pick_test("near")
    d.refresh()
    wait_css("#tab-home .hero")
    tab("settings")
    check("試験：読み込み直すとOFFに戻る", test_value() == "")
    click("#s-test-clear")
    time.sleep(0.4)
    check("試験：試験の回答を消せる", st()["survey"]["test"] == [])

    # ---------- チェックインの「今はやめておく」 ----------
    ajs("const s = await Store.load(); s.settings.useGeo = null; await Store.flush(); return 1;")
    d.refresh()
    wait_css("#tab-home .hero")
    at(F)
    n_ck = checkins()
    open_spot(F)
    click("#checkin")
    wait_css("#geo-no")
    ck = text("#sheet-body")
    check("チェックイン：説明はチェックイン用の文", "チェックインのときだけ" in ck and "今はやめておく" in ck, ck[:60])
    click("#geo-no")
    time.sleep(0.5)
    check("チェックイン：「今はやめておく」は設定を変えず、記録もしない", st()["useGeo"] is None and checkins() == n_ck)

    errs = console_errors()
    check("コンソールにエラーがない（127.0.0.1）", not errs, [e["message"][:160] for e in errs])

    # ---------- 試験モードの公開範囲 ----------
    # localhost（RELEASE=false）：出る
    setup(host="localhost")
    tab("settings")
    check("公開範囲：localhost・RELEASE=false では試験モードが出る", not gone("#s-test-geo"))
    # localhost 以外のアドレス（RELEASE=false のまま）：出ない
    setup(host=OTHER_HOST)
    check("公開範囲：テスト用のアドレスで開けている", js("return location.hostname") == OTHER_HOST)
    tab("settings")
    check("公開範囲：localhost 以外（RELEASE=false のまま）では試験モードが出ない", gone("#s-test-geo") and "試験モード" not in text("#tab-settings"))
    # 欄を無理に出しても、選んだときに条件を確かめて OFF に戻す
    setup("ui/", host=OTHER_HOST)
    tab("settings")
    check("公開範囲：（確認用）欄を無理に出した版で開けている", not gone("#s-test-geo"))
    pick_test("near")
    check("公開範囲：localhost 以外では、選んでも OFF に戻る", test_value() == "")
    # 選んだときの確認も外した版：使う直前に条件を確かめて、試験の位置を使わない
    setup("raw/", host=OTHER_HOST)
    perm("granted", OTHER_HOST)
    pick_test("near")
    check("公開範囲：（確認用）選んだときの確認を外した版で、選べている", test_value() == "near")
    ajs("const s = await Store.load(); s.settings.useGeo = true; s.survey.list = []; await Store.flush(); return 1;")
    at(D, dlat=0.01)   # 本物の位置は遠く
    open_spot(D)
    check("公開範囲：使う直前の確認で、試験モードの帯は出ない", gone("#survey .test-banner"))
    click("#survey [data-lv='3']")
    ok = wait_text("#survey .survey-why", ["離れています"])
    s_o = st()["survey"]
    check("公開範囲：使う直前の確認で、試験の位置ではなく本物の位置で判定する", ok and not s_o.get("test") and s_o["list"] == [], text("#survey .survey-why"))
    close_sheet()
    errs = console_errors()
    check("コンソールにエラーがない（localhost・ほかのアドレス）", not errs, [e["message"][:160] for e in errs])

    # RELEASE=true（localhost）：出ない。保存データとアプリの仕組みを分けるため、新しいブラウザで開く
    d.quit()
    start_browser()
    setup("rel/", host="localhost")
    check("公開範囲：RELEASE=true で動いている（見る時間の選択がない）", gone("#hour"))
    tab("settings")
    check("公開範囲：RELEASE=true では localhost でも試験モードが出ない", gone("#s-test-geo") and "試験モード" not in text("#tab-settings"))
    errs = console_errors()
    check("コンソールにエラーがない（RELEASE=true）", not errs, [e["message"][:160] for e in errs])
except Exception:
    traceback.print_exc()
    RESULTS.append(("テストの途中で止まった", False, ""))
finally:
    if d:
        d.quit()
    srv.shutdown()

ng = [r for r in RESULTS if not r[1]]
print(f"\n結果：{len(RESULTS) - len(ng)}件 OK／{len(ng)}件 NG")
for nm, _, det in ng:
    print("  NG:", nm, det)
sys.exit(1 if ng else 0)
