# OpenStreetMap からスポットを取り込んで、地域パックに足す（開発者のPCで実行する）
#
# 使い方（作業フォルダで）：
#   python tools/osm_import.py data/packs/kamakura.json
#   python tools/osm_import.py data/packs/kamakura.json --cache osm.json   … 取得済みのデータを使う
#
# - 手で作ったスポット（"src" がないもの）はそのまま残し、位置だけOSMの正確な値に直す（"checked" 付きは位置も直さない）
# - OSMから足したスポット（"src": "osm"）は、実行するたびに作り直す
#   ただし、集計が書いた欄（judge・crowd・comfort。tools/crowd/aggregate.py）は、同じ id のスポットに前のパックから引き継ぐ。
#   OSM から消えたスポットにそれらの欄があったときは、画面に一覧を出す（集計の元データは private-data に残っている）
#   パック全体の欄（model・judgeMode・crowdMeta など）は、今までどおりそのまま残る
# - データの出典：© OpenStreetMap contributors（ODbL）。パックの sources に書き込む
import json
import math
import re
import sys
import urllib.parse
import urllib.request
from datetime import date

OVERPASS = "https://overpass-api.de/api/interpreter"
NEAR_SAME_M = 800     # 同じ名前ならこの距離までは同じ場所とみなす
INSIDE_M = 80         # 先に選んだスポットにこれより近いものは、境内の建物などとみなして外す
CURATED_NEAR_M = 150  # 手作りのスポットの近くにある同じ種類のものは、別名の同じ場所とみなして外す
SKIP_NAMES = {"富士山", "防火水そう",  # 見える物の名前が付いているだけの展望地、観光地ではない物など
              "神戸市水の科学博物館", "神戸らんぷミュージアム", "神戸市文書館",  # 閉館・移転した施設（2026-12 確認）
              # 観光地ではない物・名前が説明文になっている物・手作りのスポットと同じ場所（2026-12-14 京都・奈良・浅草）
              "納骨堂", "Salvation Army Kyoto Corps", "撮り鉄", "Best Breakfast Point",
              "Ancien réservoir d'eau du Haut District", "- 夕日見処ポイント", "神石「出現石」or「額塚」", "国宝館", "奈良公園",
              "View of Tokyo Skytree from Sumida River Walk", "View of Tokyo Skytree across Sumida river", "ダールルアルカム・マスジド",
              # 確認して外した物（2026-12-14、子エージェントの調査）
              "宝蔵寺", "得浄明院",                      # 京都：ふだんは非公開
              "見初社",                                  # 奈良：門が閉じていて参拝できない
              # 場所の名前ではない物・重複・観光地ではない物（2026-12-14 紹介文の確認で外した）
              "景観百選(富士山)", "吉沢川紅葉", "富士山ビューポイント", "Breakfast Point", "東山山頂公園 展望台", "関西医科大学解剖体慰霊碑", "A lot of lined stoned lanterns",
              "市立鎌倉国宝館", "鎌倉文学館", "源氏山",    # 鎌倉：長期休館・休館・源氏山公園と重複
              "通覚寺", "永見寺", "天嶽院", "萬隆寺", "源光寺", "本然寺", "皆應寺", "東光院", "善龍寺", "満照寺", "遍照院", "玉宗寺"}  # 浅草：見学の案内が見つからない・見どころが墓地だけ
RENAME = {"神戸らんぷミュージフム": "神戸らんぷミュージアム",  # OSMの名前の誤字（OSM本体の修正も検討）
          "白毫寺 (Byakugō-ji)": "白毫寺"}
SAME_PLACE_M = 300    # 手作りのスポットの名前で始まる物（「○○神社宝物殿」など）は、この距離までは同じ場所の一部とみなす
CARRY_KEYS = ("judge", "crowd", "comfort")   # 取り込み直しても消さない欄（集計 aggregate.py が書く。段階4）

# 種類ごとの営業時間の目安（OSMに書かれていないとき。画面では「未確認」と出す）
HOURS_GUESS = {"temple": [9, 16], "shrine": [9, 17], "museum": [10, 16], "nature": [7, 17], "history": [9, 17]}
DESC = {
    "temple": "お寺。くわしい紹介はまだありません。",
    "shrine": "神社。くわしい紹介はまだありません。",
    "museum": "美術館・資料館。休館日は公式の情報で確かめてください。",
    "nature": "景色や自然を楽しめる場所。くわしい紹介はまだありません。",
    "history": "歴史にまつわる場所。くわしい紹介はまだありません。",
}


def query(bbox):
    s, w, n, e = bbox
    b = f"({s},{w},{n},{e})"
    q = f"""[out:json][timeout:60];(
      nwr["amenity"="place_of_worship"]["name"]{b};
      nwr["tourism"~"^(museum|viewpoint)$"]["name"]{b};
      nwr["historic"~"^(archaeological_site|tomb|manor)$"]["name"]{b};
      nwr["leisure"~"^(park|garden)$"]["name"]{b};
      nwr["natural"~"^(peak|beach)$"]["name"]{b};
    );out center tags;"""
    data = urllib.parse.urlencode({"data": q}).encode()
    req = urllib.request.Request(OVERPASS, data=data, headers={"User-Agent": "anaba-sanpo-dev/0.1"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def dist_m(a, b):
    t = math.pi / 180
    dlat, dlng = (b[0] - a[0]) * t, (b[1] - a[1]) * t
    x = math.sin(dlat / 2) ** 2 + math.cos(a[0] * t) * math.cos(b[0] * t) * math.sin(dlng / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(x))


def kind(t):
    """取り込む種類と優先度（小さいほど先に選ぶ）。取り込まないものは None"""
    wiki = bool(t.get("wikipedia") or t.get("wikidata"))
    name = t.get("name", "")
    if "休館" in name or "閉館" in name:
        return None
    if t.get("amenity") == "place_of_worship":
        r = {"buddhist": "temple", "shinto": "shrine"}.get(t.get("religion"))
        if r:
            return (r, 1) if wiki else None            # 記事のないものは境内の小さなお堂が多い
        return ("history", 2) if wiki else None        # 教会・モスクなど（歴史のある建物として）
    if t.get("tourism") == "museum":
        return ("museum", 2)
    if t.get("natural") in ("peak", "beach") or t.get("tourism") == "viewpoint":
        return ("nature", 3)
    if t.get("historic") in ("archaeological_site", "tomb"):
        return ("history", 3)
    if t.get("historic") == "manor" and wiki:
        return ("history", 3)
    if t.get("leisure") in ("park", "garden") and wiki:
        return ("nature", 3)
    return None


def hours(t):
    """opening_hours が「9:00-16:30」のような単純な形なら読む。読めなければ None"""
    oh = t.get("opening_hours", "").strip()
    if oh == "24/7":
        return [0, 24]
    m = re.fullmatch(r"(?:Mo-Su\s+)?(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})", oh)
    if not m:
        return None
    a, b = int(m[1]) + int(m[2]) / 60, int(m[3]) + int(m[4]) / 60
    return [round(a, 2), round(b, 2)] if a < b else None


def clean(name):
    """「光触寺(Kosokuji-Temple)」のような英語の添え書きを消す"""
    return re.sub(r"\s*[(（][A-Za-z0-9 .'\-]+[)）]\s*$", "", name).strip()


def norm(name):
    return re.sub(r"[\s（）()　]", "", name)


def carry(spot, old):
    """前のパックの同じ id のスポットから、集計の欄を写す"""
    if old:
        for k in CARRY_KEYS:
            if k in old:
                spot[k] = old[k]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    path = argv[0]
    cache = argv[argv.index("--cache") + 1] if "--cache" in argv else None
    with open(path, encoding="utf-8") as f:
        pack = json.load(f)
    before = {s["id"]: s for s in pack["spots"] if s.get("src") == "osm"}

    curated = [s for s in pack["spots"] if s.get("src") != "osm"]
    lats = [s["lat"] for s in curated]
    lngs = [s["lng"] for s in curated]
    pad = 0.012
    bbox = pack.get("bbox") or [min(lats) - pad, min(lngs) - pad, max(lats) + pad, max(lngs) + pad]

    if cache:
        with open(cache, encoding="utf-8") as f:
            osm = json.load(f)
    else:
        osm = query(bbox)

    cands = []
    for e in osm["elements"]:
        t = e.get("tags", {})
        k = kind(t)
        if not k:
            continue
        lat = e.get("lat", e.get("center", {}).get("lat"))
        lng = e.get("lon", e.get("center", {}).get("lon"))
        if lat is None:
            continue
        cands.append({"e": e, "t": t, "type": k[0], "prio": k[1], "ll": (lat, lng),
                      "wiki": bool(t.get("wikipedia") or t.get("wikidata"))})
    cands.sort(key=lambda c: (c["prio"], not c["wiki"], c["e"]["type"] != "way"))

    # 手で作ったスポットに当たるものは、位置を直すのに使って取り込まない
    fixed = 0
    for s in curated:
        for c in cands:
            if c.get("used"):
                continue
            n1, n2 = norm(s["name"]), norm(c["t"]["name"])
            if (n1 in n2 or n2 in n1) and dist_m((s["lat"], s["lng"]), c["ll"]) < NEAR_SAME_M:
                c["used"] = True
                # 通りは線なので、中心の位置に直さない。確かめ済み（"checked"）のスポットも、確かめた位置のまま
                if s.get("type") != "street" and not s.get("checked"):
                    s["lat"], s["lng"] = round(c["ll"][0], 5), round(c["ll"][1], 5)
                    fixed += 1
                break

    chosen = []
    taken = [(s["name"], (s["lat"], s["lng"])) for s in curated]
    for c in cands:
        if c.get("used"):
            continue
        name, ll = clean(c["t"]["name"]), c["ll"]
        name = RENAME.get(name, name)
        if name in SKIP_NAMES:
            continue
        if any(norm(name).startswith(norm(s["name"])) and dist_m((s["lat"], s["lng"]), ll) < SAME_PLACE_M for s in curated):
            continue
        if any(s.get("type") == c["type"] and dist_m((s["lat"], s["lng"]), ll) < CURATED_NEAR_M for s in curated):
            continue
        if any(norm(n) == norm(name) and dist_m(p, ll) < NEAR_SAME_M for n, p in taken):
            continue
        if any(dist_m(p, ll) < INSIDE_M for _, p in taken):
            continue
        h = hours(c["t"])
        spot = {
            "id": f"osm-{c['e']['type'][0]}{c['e']['id']}",
            "name": name,
            "type": c["type"],
            "famous": False,
            "pop": 0.3 if c["wiki"] else 0.2,
            "lat": round(ll[0], 5),
            "lng": round(ll[1], 5),
            "open": h or HOURS_GUESS[c["type"]],
            "desc": DESC[c["type"]],
            "facilities": ["車いす可"] if c["t"].get("wheelchair") == "yes" else [],
            "src": "osm",
        }
        if not h:
            spot["hoursGuess"] = True
        carry(spot, before.get(spot["id"]))
        chosen.append(spot)
        taken.append((name, ll))

    pack["spots"] = curated + chosen
    pack["bbox"] = [round(v, 4) for v in bbox]
    pack["updated"] = date.today().isoformat()
    credit = "スポットの名前・位置：© OpenStreetMap contributors（ODbL）"
    pack["sources"] = [x for x in pack.get("sources", []) if "OpenStreetMap" not in x] + [credit]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(pack, f, ensure_ascii=False, separators=(",", ":"))

    by = {}
    for s in chosen:
        by[s["type"]] = by.get(s["type"], 0) + 1
    print(f"手作りのスポット {len(curated)}件（位置を直した {fixed}件）＋ OSMから {len(chosen)}件 = {len(pack['spots'])}件")
    print("OSMからの内訳：", by)
    kept = {s["id"] for s in chosen}
    lost = [s for sid, s in before.items() if sid not in kept and any(k in s for k in CARRY_KEYS)]
    for s in lost:
        print(f"  ⚠ OSM から消えたスポット：{s['id']}（{s['name']}）。集計の欄（{'・'.join(k for k in CARRY_KEYS if k in s)}）は"
              "パックから外れました。元のデータは private-data に残っています")
    return {"chosen": [s["id"] for s in chosen], "lost": [s["id"] for s in lost]}


if __name__ == "__main__":
    main()
