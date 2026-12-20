# 混雑アンケート（段階2）と既存機能のブラウザのテスト（Chrome を自動で動かす）
# 使い方・必要なものは README の「ブラウザのテスト」を見てください。
#   python tests/browser/browser_test.py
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

VER = re.search(r'const APP_VERSION = "([^"]+)"', open(os.path.join(REPO, "js", "app.js"), encoding="utf-8").read()).group(1)
POSTS = []


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=REPO, **k)

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8")
        if self.path.startswith("/fake/formResponse"):
            POSTS.append({k: v[0] for k, v in parse_qs(body).items()})
        self.send_response(200)
        self.end_headers()


srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}/"

pack = json.load(open(os.path.join(REPO, "data", "packs", "kobe.json"), encoding="utf-8"))
SP = {s["id"]: s for s in pack["spots"]}
A, B, C, D = "kitano", "ikuta", "nankinmachi", "meriken"
H = next(s["id"] for s in pack["spots"] if not s["famous"] and s.get("open", [0, 24])[0] <= 9 and s.get("open", [0, 24])[1] >= 18
         and all(((s["lat"] - SP[x]["lat"]) ** 2 + (s["lng"] - SP[x]["lng"]) ** 2) ** .5 > 0.004 for x in (A, B, C, D, "harborland", "minatogawa"))
         and s.get("desc"))

opts = webdriver.ChromeOptions()
opts.add_argument("--headless=new")
opts.add_argument("--window-size=420,900")
opts.set_capability("goog:loggingPrefs", {"browser": "ALL"})
d = webdriver.Chrome(options=opts)
W = WebDriverWait(d, 15)
cdp = d.execute_cdp_cmd
cdp("Network.enable", {})
cdp("Network.setBlockedURLs", {"urls": ["*open-meteo.com*", "*docs.google.com*"]})
cdp("Emulation.setTimezoneOverride", {"timezoneId": "America/New_York"})   # スマホの時計が日本以外でも、日本時間で送るか
cdp("Browser.grantPermissions", {"origin": BASE.rstrip("/"), "permissions": ["geolocation"]})

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(("OK  " if ok else "NG  ") + name + (f"（{detail}）" if detail and not ok else ""))


def at(spot_id, acc=10):
    s = SP[spot_id]
    cdp("Emulation.setGeolocationOverride", {"latitude": s["lat"] + 0.0002, "longitude": s["lng"], "accuracy": acc})


def js(code, *args):
    return d.execute_script(code, *args)


def ajs(code):
    return d.execute_async_script("const done = arguments[arguments.length - 1];(async () => {" + code + "})().then(done, e => done('ERR ' + e));")


def wait_css(sel, root=None):
    return W.until(lambda _: (root or d).find_element(By.CSS_SELECTOR, sel))


def gone(sel):
    return not d.find_elements(By.CSS_SELECTOR, sel)


def click(sel):
    el = wait_css(sel)
    js("arguments[0].scrollIntoView({block:'center'})", el)
    js("arguments[0].click()", el)


def set_form():
    js(f"""Survey.FORM.url = '{BASE}fake/viewform';
      Object.keys(Survey.FORM.entry).forEach(k => Survey.FORM.entry[k] = 'entry.' + k);""")


def state_survey():
    return ajs("const s = await Store.load(); return JSON.parse(JSON.stringify(s.survey || null));")


def open_spot(spot_id):
    js("document.querySelectorAll('.tabbar button').forEach(b => { if (b.dataset.tab === 'home') b.click(); })")
    click(f'#tab-home [data-spot="{spot_id}"]')
    wait_css("#sheet:not([hidden]) .sheet-title")


def close_sheet():
    click("#sheet .sheet-close")
    W.until(lambda _: js("return document.querySelector('#sheet').hidden"))


def tab(name):
    click(f'.tabbar [data-tab="{name}"]')


def photo(expect_geo_question=False):
    tab("camera")
    wait_css("#cam-file").send_keys(os.path.join(REPO, "icons", "icon-512.png"))
    W.until(lambda _: js("return !document.querySelector('#cam-shot').hidden"))
    js("document.querySelector('#cam-result').innerHTML = ''")
    click("#cam-shot")
    if expect_geo_question:
        click("#geo-yes")
    wait_css("#cam-result .result-box")
    time.sleep(0.3)


try:
    # ---------- はじめの案内と地域パック ----------
    d.get(BASE + "index.html")
    wait_css("#g-next")
    for _ in range(6):
        if gone("#g-next"):
            break
        click("#g-next")
        time.sleep(0.2)
    click('[data-dl="kobe-sannomiya"]')
    wait_css("#tab-home .hero")
    # 性格の質問は飛ばす（state に印を付けて読み込み直す）。前の版の回答（schema なし）を入れておく
    old_t = int(time.time() * 1000) - 3 * 3600 * 1000
    old = {"region": "kobe-sannomiya", "spot": "harborland", "t": old_t, "level": 3, "weather": "", "temp": "", "pred": "", "version": "0.17.1"}
    ajs(f"const s = await Store.load(); s.flags.personaAsked = true; s.survey = {{ list: [{json.dumps(old)}], queue: [{json.dumps(old)}], send: true }}; await Store.flush(); return 1;")
    d.refresh()
    wait_css("#tab-home .hero")
    set_form()

    # ---------- 初めて答えるとき：位置情報の説明（アンケート欄の中）→ そのまま快適度を聞く ----------
    at("minatogawa")
    open_spot("minatogawa")
    click("#survey [data-lv='3']")
    click("#survey #sv-geo-yes")
    cf = wait_css("#survey [data-cf]")
    check("位置情報の説明（アンケート欄の中）の後、そのまま快適度を聞く", js("return !document.querySelector('#sheet').hidden") and "minatogawa" == state_survey()["list"][0]["spot"])
    click("#sv-skip")
    W.until(lambda _: "送信しました" in d.find_element(By.CSS_SELECTOR, "#survey").text)
    check("快適度を飛ばしても回答は記録・送信される", POSTS and POSTS[-1].get("entry.spot") == "minatogawa" and "entry.comfort" not in POSTS[-1], POSTS[-1:] )
    close_sheet()

    # ---------- 時間帯・季節・祝日 ----------
    tb = js("return [6.99, 7, 9.99, 10, 15.99, 16, 18.99, 19].map(h => Crowd.timeBand(h))")
    check("Crowd.timeBand の境目（7・10・16・19時）", tb == ["out", "am", "am", "day", "day", "pm", "pm", "out"], tb)
    se = js("return [0,1,2,3,4,5,6,7,8,9,10,11].map(m => Crowd.season(new Date(2027, m, 15)))")
    check("Crowd.season（3〜5・6〜8・9〜11・12〜2月）", se == ["winter", "winter", "spring", "spring", "spring", "summer", "summer", "summer", "autumn", "autumn", "autumn", "winter"], se)
    hol = js("return [Crowd.isDayOff(new Date(2026, 8, 22)), Crowd.isDayOff(new Date(2027, 4, 4)), Crowd.isDayOff(new Date(2027, 4, 6)), Crowd.isDayOff(new Date(2025, 6, 21))]")
    check("アプリの休日表示（2026-09-22・2027-05-04・2025-07-21は休日、2027-05-06は平日）", hol == [True, True, False, True], hol)
    check("Fair.timeBand は別物のまま（昼・夕方・夜）", js("return typeof Fair.timeBand(new Date(2027,0,12,12), 34.69, 135.19).key") == "string")

    # ---------- デモ機能中は、アンケートを出さない・記録しない ----------
    n_list = len(state_survey()['list'])
    tab("camera")
    js(f"const s = document.querySelector('#demo-spot'); s.value = '{D}'; s.dispatchEvent(new Event('change'));")
    open_spot(D)
    sv = wait_css("#survey")
    check("デモ中：詳細画面に回答ボタンを出さない", not sv.find_elements(By.CSS_SELECTOR, "[data-lv]") and "お休み" in sv.text, sv.text)
    close_sheet()
    photo()
    check("デモ中：撮影後のカードを出さない", gone("#cam-survey"))
    check("デモ中：回答が増えない", len(state_survey()["list"]) == n_list)
    js("const s = document.querySelector('#demo-spot'); s.value = ''; s.dispatchEvent(new Event('change'));")

    # ---------- 撮影後のカード → 混み具合 → 快適度 → 送信（日本時間・schema 2） ----------
    at(A)
    photo()
    card = wait_css("#cam-survey")
    check("撮影後のカードが出る（本物の現在地・スポットの近く）", SP[A]["name"] in card.text, card.text[:60])
    labels = [b.text.replace("\n", "") for b in card.find_elements(By.CSS_SELECTOR, "[data-lv]")]
    check("混み具合の言葉（とても空いている〜とても混んでいる）", [l.lstrip("●○") for l in labels] == ["とても空いている", "空いている", "普通", "混んでいる", "とても混んでいる"], labels)
    n_posts = len(POSTS)
    t_before = int(time.time() * 1000)
    click("#cam-survey [data-lv='2']")
    wait_css("#cam-survey [data-cf]")
    s1 = state_survey()
    a = s1["list"][0]
    check("混み具合を押した時点で記録（快適度はまだ空・送信待ち）", a["spot"] == A and a["level"] == 2 and a["comfort"] is None and a["schema"] == 2 and a["open"] is True, a)
    check("快適度を待っている間は送らない", len(POSTS) == n_posts)
    clabels = [b.text.replace("\n", "").lstrip("●○") for b in d.find_elements(By.CSS_SELECTOR, "#cam-survey [data-cf]")]
    check("快適度の言葉（とても過ごしにくい〜とても快適）", clabels == ["とても過ごしにくい", "過ごしにくい", "普通", "快適", "とても快適"], clabels)
    click("#cam-survey [data-cf='4']")
    W.until(lambda _: "送信しました" in d.find_element(By.CSS_SELECTOR, "#cam-survey").text)
    time.sleep(0.5)
    new_posts = POSTS[n_posts:]
    p_old = next((p for p in POSTS if p.get("entry.spot") == "harborland"), None)
    p_new = next((p for p in new_posts if p.get("entry.spot") == A), None)
    check("前の版で記録した回答も送れる（schema 1・快適度なし）", p_old and p_old.get("entry.schema") == "1" and "entry.comfort" not in p_old and p_old.get("entry.version") == "0.17.1", p_old)
    jst = time.strftime("%Y-%m-%d %H:%M", time.gmtime(t_before / 1000 + 9 * 3600))
    jst2 = time.strftime("%Y-%m-%d %H:%M", time.gmtime(time.time() + 9 * 3600))
    check(f"新しい回答：schema 2・快適度4・混み具合2・版{VER}", p_new and p_new.get("entry.schema") == "2" and p_new.get("entry.comfort") == "4" and p_new.get("entry.level") == "2" and p_new.get("entry.version") == VER, p_new)
    check("日時は日本時間（スマホの時計はニューヨーク）", p_new and p_new.get("entry.datetime") in (jst, jst2), (p_new or {}).get("entry.datetime"))
    check("送るものに現在地が入っていない", p_new and not any(k for k in p_new if "lat" in k or "lng" in k) and set(p_new) <= {f"entry.{k}" for k in ["region", "spot", "datetime", "level", "weather", "temp", "pred", "version", "comfort", "schema"]}, sorted(p_new or {}))
    check("送信待ちが空になる", state_survey()["queue"] == [])
    # 同じスポットで、もう一度撮っても出さない（1日1回）
    photo()
    check("同じスポットのカードは1日1回", gone("#cam-survey"))
    # 撮影で state.lastFix が変わるのは今までどおり。アンケート用の現在地は state に保存しない
    st = ajs("const s = await Store.load(); return JSON.stringify(s);")
    check("アンケート用の現在地を保存しない（state に surveyFix がない）", "surveyFix" not in st)

    # ---------- 詳細画面：近くにいると分かっていれば、上に出す ----------
    at(B)
    open_spot(B)
    order = js("const b = document.querySelector('#sheet-body'); const kids = [...b.children]; return [kids.findIndex(e => e.id === 'survey'), kids.findIndex(e => e.tagName === 'P')]")
    check("近いと分かっていないときは、アンケートは下（今までの位置）", order[0] > order[1], order)
    click("#checkin")
    time.sleep(1)
    close_sheet()
    open_spot(B)
    order = js("const b = document.querySelector('#sheet-body'); const kids = [...b.children]; return [kids.findIndex(e => e.id === 'survey'), kids.findIndex(e => e.tagName === 'P')]")
    check("チェックインで近いと分かった後は、アンケートを上に出す", 0 <= order[0] < order[1], order)
    # 混み具合を押して、快適度の画面で閉じる → 混み具合は残り、快適度なしで送る
    n_posts = len(POSTS)
    click("#survey [data-lv='5']")
    wait_css("#survey [data-cf]")
    close_sheet()
    W.until(lambda _: len(POSTS) > n_posts)
    p = POSTS[-1]
    check("快適度の画面を閉じても回答は残り、快適度なしで送る", p.get("entry.spot") == B and p.get("entry.level") == "5" and "entry.comfort" not in p and p.get("entry.schema") == "2", p)
    s2 = state_survey()
    check("閉じた回答の記録：comfort は空・open は false", s2["list"][0]["spot"] == B and s2["list"][0]["comfort"] is None and s2["list"][0]["open"] is False, s2["list"][0])
    open_spot(B)
    check("同じスポットは60分あける（今までどおり）", "あと" in wait_css("#survey").text)
    close_sheet()

    # ---------- 機内モード：答えて、電波が戻ったら送る ----------
    at(C)
    open_spot(C)
    cdp("Network.emulateNetworkConditions", {"offline": True, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
    W.until(lambda _: js("return navigator.onLine === false"))
    n_posts = len(POSTS)
    click("#survey [data-lv='3']")
    wait_css("#survey [data-cf]")
    click("#sv-skip")
    W.until(lambda _: "電波が戻ったら" in d.find_element(By.CSS_SELECTOR, "#survey").text)
    check("電波がないときは送信待ちに残る", len(POSTS) == n_posts and len(state_survey()["queue"]) == 1)
    cdp("Network.emulateNetworkConditions", {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
    W.until(lambda _: len(POSTS) > n_posts)
    p = POSTS[-1]
    check("電波が戻ったら送る（快適度を飛ばした回答は快適度なし）", p.get("entry.spot") == C and p.get("entry.level") == "3" and "entry.comfort" not in p, p)
    time.sleep(0.5)
    check("送った後は送信待ちが空", state_survey()["queue"] == [])
    close_sheet()

    # ---------- 設定・版 ----------
    tab("settings")
    txt = wait_css("#tab-settings").text
    check(f"設定に版 {VER}", VER in txt)
    check("設定の送るものに「過ごしやすさ」", "過ごしやすさ" in txt)

    # ---------- 快適度を聞いている途中で読み込み直したとき ----------
    at(D)
    open_spot(D)
    click("#survey [data-lv='1']")
    wait_css("#survey [data-cf]")
    cdp("Network.emulateNetworkConditions", {"offline": True, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
    ajs("await Store.flush(); return 1;")
    cdp("Network.emulateNetworkConditions", {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
    n_posts = len(POSTS)
    d.refresh()
    wait_css("#tab-home .hero")
    s3 = state_survey()
    check("読み込み直すと、途中の回答は快適度なしで確定", all(not x.get("open") for x in s3["list"]) and s3["list"][0]["spot"] == D, s3["list"][0])
    set_form()
    js("window.dispatchEvent(new Event('online'))")
    W.until(lambda _: len(POSTS) > n_posts)
    check("確定した回答は次の機会に送る", POSTS[-1].get("entry.spot") == D and "entry.comfort" not in POSTS[-1], POSTS[-1])
    check("前の版の回答も読める（記録に残っている）", any(x["spot"] == "harborland" and "schema" not in x for x in s3["list"]))

    # ---------- 既存機能の確認 ----------
    tab("map")
    time.sleep(1.5)
    pins = js("return document.querySelectorAll('.leaflet-marker-icon').length")
    hole = js("return [...document.querySelectorAll('.leaflet-marker-icon')].filter(e => e.textContent.includes('穴')).length")
    check("地図にピンが出る・穴場のピンがある", pins >= 40 and hole >= 1, f"ピン{pins}・穴{hole}")
    tab("home")
    click('#tab-home [data-gacha]')
    time.sleep(2.5)
    sheet = d.find_element(By.CSS_SELECTOR, "#sheet-body").text
    check("ガチャが動く", len(sheet) > 20, sheet[:80])
    close_sheet()
    at(H)
    photo()
    res = d.find_element(By.CSS_SELECTOR, "#cam-result").text
    check(f"穴場（{SP[H]['name']}）で撮ると穴場のボーナス", "穴場" in res, res[:200])
    check("穴場で撮った後もカードが出る", bool(d.find_elements(By.CSS_SELECTOR, "#cam-survey")))
    # 地域パックの切り替え（鎌倉をダウンロードして使う）
    tab("settings")
    W.until(lambda _: d.find_elements(By.CSS_SELECTOR, "#s-packs button"))
    btns = d.find_elements(By.CSS_SELECTOR, "#s-packs button")
    names = [b.text for b in btns]
    dl = [b for b in btns if "ダウンロード" in b.text]
    if dl:
        js("arguments[0].click()", dl[0])
        time.sleep(2)
    W.until(lambda _: d.find_elements(By.CSS_SELECTOR, "#s-packs button"))
    use = [b for b in d.find_elements(By.CSS_SELECTOR, "#s-packs button") if "使う" in b.text]
    if use:
        js("arguments[0].click()", use[0])
        time.sleep(2)
        wait_css("#tab-home .hero")
    check("地域パックを切り替えられる", bool(use) and "神戸" not in js("return document.querySelector('#tab-home .sub').textContent"),
          f"ボタン：{names}")
    # 電波なしで起動（Service Worker）
    time.sleep(1)
    cdp("Network.emulateNetworkConditions", {"offline": True, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
    d.refresh()
    try:
        wait_css("#tab-home .hero")
        ok = True
    except Exception:
        ok = False
    check("電波なしで起動できる", ok)
    cdp("Network.emulateNetworkConditions", {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})

    errs = [l for l in d.get_log("browser") if l["level"] == "SEVERE"
            and "open-meteo" not in l["message"] and "ERR_BLOCKED" not in l["message"] and "ERR_INTERNET_DISCONNECTED" not in l["message"]
            and "favicon" not in l["message"]]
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
