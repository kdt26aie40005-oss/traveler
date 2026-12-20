# crowd/ のマスターと地域の対応付けを確かめる（開発者のPCで実行する。ファイルは書き換えない）
#
# 使い方（作業フォルダで）：
#   python tools/crowd/validate.py
#   python tools/crowd/validate.py --unresolved-out private-data/crowd/build/unresolved_regions.csv
#       … 地域が決まっていないスポットの一覧を CSV に書き出す（Excel で開ける）
#   python tools/crowd/validate.py --obs-dir private-data/crowd
#       … 取り込んだデータ（spot_obs・region_obs・discovery_obs）の状態と種類も確かめる（あるものだけ）
#
# 管理者の観察（admin_observations.csv）は、--obs-dir の保存先、指定がなければ決まった保存先
# （private-data/crowd。common.STORE_DIR）を読む。ファイルがなければ「なし」と出すだけ（誤りにしない）。
# 承認の途中の印（.apply.lock）がある保存先は、取り込んだデータを読まずに誤りとして知らせる。
# --obs-dir の保存先は、元データを保存しない方針（2026-12-20）に合っているかも確かめる
# （raw/ がない・保存しない列が staging・本体・backup のどこでも空。一時ファイルが残っていれば注意）。
#
# 結果：
#   誤り（形の違う値・重複・鍵の取り違えなど）が1つでもあれば終了コード1。
#   地域が決まっていないスポット（未解決）は誤りにしない。数と一覧を出して、終了コード0。
#   祝日表の期限が近いときなどは「注意」として出す（終了コードは変えない）。
import argparse
import csv
import os
import sys
from collections import defaultdict
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


class Report:
    def __init__(self):
        self.errors = []      # (ファイル, 行, 文)
        self.warnings = []
        self.mapped = {}      # spotKey → [地域ID]
        self.unresolved = []  # 地域が決まっていない spotKey
        self.multi = []       # 2つ以上の地域に対応する spotKey
        self.infos = []       # 誤りでも注意でもないお知らせ（例：管理者の観察のファイルがまだない）

    def info(self, msg):
        self.infos.append(msg)

    def err(self, f, line, msg):
        self.errors.append((f, line, msg))

    def warn(self, f, line, msg):
        self.warnings.append((f, line, msg))


def _load(crowd_dir, name, rep):
    path = os.path.join(crowd_dir, name)
    if not os.path.exists(path):
        rep.err(name, 0, "ファイルがありません")
        return []
    header, rows = C.read_csv(path)
    if header != C.COLUMNS[name]:
        rep.err(name, 1, f"列が設計と違います（期待：{','.join(C.COLUMNS[name])}）")
        return []
    for r in rows:
        if r.get("_extra"):
            rep.err(name, r["_line"], "列が多すぎます（値の中の , は \" で囲んでください）")
    return rows


def _check_in(rep, f, r, col, allowed, required=True):
    v = r[col]
    if not v:
        if required:
            rep.err(f, r["_line"], f"{col} が空です")
        return
    if v not in allowed:
        rep.err(f, r["_line"], f"{col}「{v}」は使えない値です（{'／'.join(sorted(allowed))}）")


def check_sources(rows, rep, real=False):
    f = "sources.csv"
    ids = {}
    for r in rows:
        sid = r["source_id"]
        if real and C.is_mock_source(sid):
            rep.err(f, r["_line"], f"模擬の情報源「{sid}」は本番の crowd/sources.csv に入れられません（テストの見本だけに置きます）")
        if not C.SOURCE_ID_RE.match(sid):
            rep.err(f, r["_line"], f"source_id「{sid}」は英小文字・数字・ハイフンで書いてください")
        elif sid in ids:
            rep.err(f, r["_line"], f"source_id「{sid}」が重複しています（{ids[sid]}行目）")
        ids.setdefault(sid, r["_line"])
    for r in rows:
        line = r["_line"]
        if not r["name"]:
            rep.err(f, line, "name が空です")
        if not r["kind"]:
            rep.err(f, line, "kind が空です")
        _check_in(rep, f, r, "status", C.SOURCE_STATUS)
        _check_in(rep, f, r, "data_domain", C.SOURCE_DOMAINS)
        _check_in(rep, f, r, "source_kind", C.SOURCE_KINDS)
        _check_in(rep, f, r, "acquisition_method", C.ACQUISITION)
        _check_in(rep, f, r, "api_status", C.API_STATUS)
        _check_in(rep, f, r, "license_status", C.LICENSE_STATUS)
        _check_in(rep, f, r, "score_enabled", C.YES_NO)
        _check_in(rep, f, r, "auto_fetch", C.YES_NO)
        if r["origin_source_id"]:
            if r["origin_source_id"] == r["source_id"]:
                rep.err(f, line, "origin_source_id に自分自身は書けません")
            elif r["origin_source_id"] not in ids:
                rep.err(f, line, f"origin_source_id「{r['origin_source_id']}」が sources.csv にありません")
        if r["terms_checked_at"] and not C.parse_date(r["terms_checked_at"]):
            rep.err(f, line, "terms_checked_at は YYYY-MM-DD で書いてください")
        if r["data_domain"] == "crowd":
            # 混雑の情報源は、単位・指標・信頼性が計算に要る
            _check_in(rep, f, r, "unit_level", C.UNIT_LEVELS)
            _check_in(rep, f, r, "reliability", C.RELIABILITY)
            if not r["metric"]:
                rep.err(f, line, "混雑の情報源は metric が要ります")
            if r["score_enabled"] == "yes":
                rep.warn(f, line, "混雑の情報源の score_enabled は外部穴場スコアにしか使わないので、yes にしても意味がありません")
        elif r["data_domain"]:
            _check_in(rep, f, r, "unit_level", C.UNIT_LEVELS, required=False)
            if r["reliability"]:
                rep.err(f, line, "reliability は混雑の情報源（data_domain=crowd）だけに書きます")
        # 取得してよい情報源（status=active）の条件
        if r["status"] == "active":
            if not r["terms_checked_at"]:
                rep.err(f, line, "status=active には、利用条件を確かめた日（terms_checked_at）が要ります")
            if r["license_status"] != "confirmed":
                rep.err(f, line, "status=active には license_status=confirmed が要ります")
            if r["acquisition_method"] == "api" and r["api_status"] != "available":
                rep.err(f, line, "API で取る情報源を status=active にするには api_status=available が要ります")
    return {r["source_id"]: r for r in rows}


def check_regions(rows, packs, rep):
    f = "regions.csv"
    ids = {}
    for r in rows:
        rid, line = r["region_id"], r["_line"]
        if rid in packs.packs:
            rep.err(f, line, f"「{rid}」は地域パックの id です。地域IDは R＋自治体コード5桁か A- で書いてください")
        elif C.looks_like_spot_key(rid):
            rep.err(f, line, f"「{rid}」は spotKey です。地域IDではありません")
        elif not C.is_region_id(rid):
            rep.err(f, line, f"region_id「{rid}」の形が違います（R＋5桁、または A-名前）")
        if rid in ids:
            rep.err(f, line, f"region_id「{rid}」が重複しています（{ids[rid]}行目）")
        ids.setdefault(rid, line)
        if not r["name"]:
            rep.err(f, line, "name が空です")
        _check_in(rep, f, r, "level", C.REGION_LEVELS)
        if r["level"] == "area" and not C.AREA_ID_RE.match(rid):
            rep.err(f, line, "level=area の地域IDは A- で始めてください")
        if r["level"] in ("pref", "city", "ward") and not C.MUNI_ID_RE.match(rid):
            rep.err(f, line, f"level={r['level']} の地域IDは R＋自治体コード5桁にしてください")
    for r in rows:
        p = r["parent_id"]
        if p and p == r["region_id"]:
            rep.err(f, r["_line"], "parent_id に自分自身は書けません")
        elif p and p not in ids:
            rep.err(f, r["_line"], f"parent_id「{p}」が regions.csv にありません")
    return set(ids)


def check_spot_regions(rows, packs, region_ids, rep):
    f = "spot_regions.csv"
    seen = {}
    mapped = defaultdict(list)
    for r in rows:
        key, rid, line = r["spot_key"], r["region_id"], r["_line"]
        ok = True
        if C.is_region_id(key):
            rep.err(f, line, f"spot_key の欄に地域ID「{key}」が入っています（取り違え）")
            ok = False
        else:
            why = packs.check_spot_key(key)
            if why:
                rep.err(f, line, f"spot_key「{key}」：{why}")
                ok = False
        if rid in packs.packs:
            rep.err(f, line, f"region_id の欄に地域パックの id「{rid}」が入っています（混同）")
            ok = False
        elif C.looks_like_spot_key(rid):
            rep.err(f, line, f"region_id の欄に spotKey「{rid}」が入っています（取り違え）")
            ok = False
        elif not C.is_region_id(rid):
            rep.err(f, line, f"region_id「{rid}」の形が違います（R＋5桁、または A-名前）")
            ok = False
        elif rid not in region_ids:
            rep.err(f, line, f"region_id「{rid}」が regions.csv にありません")
            ok = False
        if r["how"] not in C.SPOT_REGION_HOW:
            _check_in(rep, f, r, "how", C.SPOT_REGION_HOW)
            ok = False
        if not C.parse_date(r["checked_at"]):
            rep.err(f, line, "checked_at は YYYY-MM-DD で書いてください（確かめた日）")
            ok = False
        pair = (key, rid)
        if pair in seen:
            rep.err(f, line, f"同じ組（{key} と {rid}）が重複しています（{seen[pair]}行目）")
            ok = False
        seen.setdefault(pair, line)
        if ok:
            mapped[key].append(rid)
    rep.mapped = dict(mapped)
    rep.unresolved = [k for k in packs.all_spot_keys() if k not in mapped]
    rep.multi = [k for k, v in mapped.items() if len(v) > 1]


def check_aliases(rows, packs, sources, rep):
    f = "aliases.csv"
    seen = {}
    for r in rows:
        line = r["_line"]
        if r["source_id"] not in sources:
            rep.err(f, line, f"source_id「{r['source_id']}」が sources.csv にありません")
        if not r["raw_name"]:
            rep.err(f, line, "raw_name が空です")
        if r["spot_key"] != "ignore":
            why = packs.check_spot_key(r["spot_key"])
            if why:
                rep.err(f, line, f"spot_key「{r['spot_key']}」：{why}（使わない名前は ignore と書きます）")
        k = (r["source_id"], r["raw_name"])
        if k in seen:
            rep.err(f, line, f"同じ情報源・同じ名前が重複しています（{seen[k]}行目）")
        seen.setdefault(k, line)


def check_events(rows, packs, region_ids, rep):
    f = "events.csv"
    seen = {}
    for r in rows:
        line = r["_line"]
        if not r["event_id"]:
            rep.err(f, line, "event_id が空です")
        elif r["event_id"] in seen:
            rep.err(f, line, f"event_id「{r['event_id']}」が重複しています（{seen[r['event_id']]}行目）")
        seen.setdefault(r["event_id"], line)
        if not r["name"]:
            rep.err(f, line, "name が空です")
        s, e = C.parse_date(r["start"]), C.parse_date(r["end"])
        if not s or not e:
            rep.err(f, line, "start・end は YYYY-MM-DD で書いてください")
        elif s > e:
            rep.err(f, line, "start が end より後です")
        # 1行に spotKey と地域IDの両方は持たない（③）
        if bool(r["spot_key"]) == bool(r["region_id"]):
            rep.err(f, line, "spot_key と region_id は、どちらか片方だけを書きます")
        if r["spot_key"]:
            why = packs.check_spot_key(r["spot_key"])
            if why:
                rep.err(f, line, f"spot_key「{r['spot_key']}」：{why}")
        if r["region_id"] and r["region_id"] not in region_ids:
            rep.err(f, line, f"region_id「{r['region_id']}」が regions.csv にありません")


def check_scales(rows, rep):
    f = "scales.csv"
    seen = {}
    for r in rows:
        line = r["_line"]
        if not r["scale_id"]:
            rep.err(f, line, "scale_id が空です")
        try:
            v = int(r["version"])
            if v < 0:
                raise ValueError
        except ValueError:
            rep.err(f, line, "version は0以上の整数で書いてください")
            v = None
        k = (r["scale_id"], v)
        if k in seen:
            rep.err(f, line, f"同じ scale_id と version が重複しています（{seen[k]}行目）")
        seen.setdefault(k, line)
        try:
            ls = [float(r[c]) for c in ("l1_max", "l2_max", "l3_max", "l4_max")]
            if any(b <= a for a, b in zip(ls, ls[1:])) or ls[0] < 0:
                rep.err(f, line, "l1_max〜l4_max は小さい順に並べてください")
        except ValueError:
            rep.err(f, line, "l1_max〜l4_max は数で書いてください")


def check_holidays(rows, rep, today):
    f = "holidays.csv"
    prev = None
    days = {}
    for r in rows:
        d = C.parse_date(r["date"])
        if not d:
            rep.err(f, r["_line"], "date は YYYY-MM-DD で書いてください")
            continue
        if d in days:
            rep.err(f, r["_line"], f"{d} が重複しています")
        elif prev and d < prev:
            rep.err(f, r["_line"], "日付の古い順に並べてください")
        if not r["name"]:
            rep.err(f, r["_line"], "name が空です")
        days[d] = r["name"]
        prev = d
    # 1年ずつまとめて入れる約束なので、途中の年が抜けていないか（毎年の元日があるか）を確かめる
    if days:
        for y in range(min(days).year, max(days).year + 1):
            if date(y, 1, 1) not in days:
                rep.err(f, 0, f"{y}年の祝日が入っていません（元日がない）。祝日表は1年ずつまとめて入れてください")
    w = C.Calendar(days).expiry_warning(today)
    if w:
        rep.warn(f, 0, w)


def check_ratings(rows, packs, rep):
    """知名度・魅力の評価（⑤の4）。読み込みと点検だけで、点数の計算はしない（段階4）"""
    f = "ratings.csv"
    seen = {}
    for r in rows:
        line = r["_line"]
        why = packs.check_spot_key(r["spot_key"])
        if why:
            rep.err(f, line, f"spot_key「{r['spot_key']}」：{why}")
        if r["axis"] not in C.RATING_ITEMS:
            rep.err(f, line, f"axis「{r['axis']}」は使えない値です（fame／appeal）")
            continue
        if r["item"] not in C.RATING_ITEMS[r["axis"]]:
            rep.err(f, line, f"item「{r['item']}」は {r['axis']} の観点にありません（{'／'.join(sorted(C.RATING_ITEMS[r['axis']]))}）")
        _check_in(rep, f, r, "status", C.RATING_STATUS)
        if r["status"] != "unrated":
            try:
                v = int(r["value"])
                if not 0 <= v <= C.RATING_MAX[r["axis"]] or str(v) != r["value"]:
                    raise ValueError
            except ValueError:
                rep.err(f, line, f"value「{r['value']}」：{r['axis']} は 0〜{C.RATING_MAX[r['axis']]} の整数で書きます")
        if r["checked_at"] and not C.parse_date(r["checked_at"]):
            rep.err(f, line, "checked_at は YYYY-MM-DD で書いてください")
        if r["status"] == "confirmed":
            if not r["sources"]:
                rep.err(f, line, "status=confirmed には、確かめた情報源（sources）が要ります")
            if not r["checked_at"]:
                rep.err(f, line, "status=confirmed には、確認日（checked_at）が要ります")
            if not r["evaluator"]:
                rep.err(f, line, "status=confirmed には、評価者（evaluator）が要ります")
        if r["version"] and not r["version"].isdigit():
            rep.err(f, line, "version は整数で書きます")
        key = (r["spot_key"], r["axis"], r["item"], r["version"])
        if key in seen:
            rep.err(f, line, f"同じスポット・観点・版の行が重複しています（{seen[key]}行目）")
        seen.setdefault(key, line)


def check_params(rows, rep):
    f = "params.csv"
    seen = {}
    for r in rows:
        line = r["_line"]
        if not r["name"]:
            rep.err(f, line, "name が空です")
        try:
            float(r["value"])
        except ValueError:
            rep.err(f, line, f"value「{r['value']}」は数で書きます")
        if not r["version"].isdigit():
            rep.err(f, line, "version は整数で書きます")
        key = (r["name"], r["version"])
        if key in seen:
            rep.err(f, line, f"同じ名前・版の行が重複しています（{seen[key]}行目）")
        seen.setdefault(key, line)
    missing = C.PARAM_NAMES - {r["name"] for r in rows}
    if missing:
        rep.err(f, 0, "取り込みに要る値がありません：" + "、".join(sorted(missing)))
    missing = C.EVAL_PARAM_NAMES - {r["name"] for r in rows}
    if missing:
        rep.err(f, 0, "混雑の評価（段階4b）に要る値がありません：" + "、".join(sorted(missing)))


def check_admin_observations(store, packs, rep):
    """管理者の現地の観察（⑤の3。private-data/crowd/admin_observations.csv）。読むだけで、集計には使わない"""
    name = "admin_observations.csv"
    path = C.store_file(store, name)
    if not os.path.exists(path):
        rep.info(f"管理者の観察：なし（ファイルがありません：{path}）")
        return
    header, rows = C.read_csv(path)
    if header != C.STORE_COLUMNS[name]:
        rep.err(name, 1, f"列が設計と違います（期待：{','.join(C.STORE_COLUMNS[name])}）")
        return
    seen = {}
    for r in rows:
        line = r["_line"]
        why = packs.check_spot_key(r["spot_key"])
        if why:
            rep.err(name, line, f"spot_key「{r['spot_key']}」：{why}")
        try:
            datetime.fromisoformat(r["visited_at"])
        except ValueError:
            rep.err(name, line, f"visited_at「{r['visited_at']}」が日時として読めません（例：2027-01-12T10:24:00+09:00）")
        if r["crowd"] not in ("1", "2", "3", "4", "5"):
            rep.err(name, line, f"crowd「{r['crowd']}」は 1〜5 で書きます")
        if r["comfort"] not in ("", "1", "2", "3", "4", "5"):
            rep.err(name, line, f"comfort「{r['comfort']}」は 1〜5 か空欄で書きます")
        if not r["observer"]:
            rep.err(name, line, "observer（観察した人）が空です")
        key = (r["spot_key"], r["visited_at"])
        if key in seen:
            rep.warn(name, line, f"同じスポット・同じ日時の観察が重複しています（{seen[key]}行目）")
        seen.setdefault(key, line)
    rep.info(f"管理者の観察：{len(rows)}件")


def check_store_privacy(store, rep):
    """元データを保存しない方針（2026-12-20）に合っているか。
    raw/ がない・保存しない列（common.NEVER_STORE）が staging・本体・写し（backup）のどこでも空・一時ファイルがない"""
    if os.path.exists(os.path.join(store, C.RAW_DIR)):
        rep.err(C.RAW_DIR + "/", 0, "原本の保存フォルダ raw/ があります。原本は保存しない方針です。中身を確かめて消してください")
    tmp = os.path.join(store, C.TMP_DIR)
    if os.path.exists(tmp):
        rep.warn(C.TMP_DIR + "/", 0, "一時ファイルが残っています（強制終了の跡）。次に fetch.py を動かすと消えます")
    places = [("", store), ("staging/", os.path.join(store, "staging"))]
    bdir = os.path.join(store, "backup")
    if os.path.isdir(bdir):
        places += [(f"backup/{d}/", os.path.join(bdir, d)) for d in sorted(os.listdir(bdir))]
    for label, folder in places:
        for name, cols in C.NEVER_STORE.items():
            path = os.path.join(folder, name)
            if not os.path.exists(path):
                continue
            header, rows = C.read_csv(path)
            for r in rows:
                filled = [c for c in cols if r.get(c)]
                if filled:
                    rep.err(label + name, r["_line"], f"保存しない列に値があります（{'・'.join(filled)}）")


def check_obs(obs_dir, packs, sources, region_ids, rep):
    """取り込んだデータ（段階3以降で作られる）。ファイルがなければ何もしない"""
    for name, key_col, no_col in (("spot_obs.csv", "spot_key", "region_id"),
                                  ("region_obs.csv", "region_id", "spot_key"),
                                  ("discovery_obs.csv", "spot_key", "region_id")):
        path = os.path.join(obs_dir, name)
        if not os.path.exists(path):
            continue
        header, rows = C.read_csv(path)
        if no_col in header:
            rep.err(name, 1, f"{name} に {no_col} の列は持たせません（スポットと地域を混ぜないため）")
        elif header != C.STORE_COLUMNS[name]:
            rep.err(name, 1, f"列が設計と違います（期待：{','.join(C.STORE_COLUMNS[name])}）")
        for r in rows:
            line = r["_line"]
            _check_in(rep, name, r, "status", C.ROW_STATUS)
            m = r.get("metric", "")
            dom = r.get("data_domain") or ("crowd" if name == "spot_obs.csv" else "")
            if m and dom in C.METRICS and m not in C.METRICS[dom] and header == C.STORE_COLUMNS.get(name):
                rep.err(name, line, f"metric「{m}」は {dom} の指標にありません")
            src = sources.get(r.get("source_id", ""))
            if not src:
                rep.err(name, line, f"source_id「{r.get('source_id', '')}」が sources.csv にありません")
                continue
            # spot_obs は混雑の数字だけ。ほかの2つは行ごとに data_domain を持つ
            row_domain = r.get("data_domain") or ("crowd" if name == "spot_obs.csv" else "")
            if not C.row_domain_ok(src["data_domain"], row_domain):
                rep.err(name, line, f"data_domain「{row_domain}」が情報源の「{src['data_domain']}」と合いません")
            k = r.get(key_col, "")
            if key_col == "spot_key":
                why = packs.check_spot_key(k)
                if why:
                    rep.err(name, line, f"spot_key「{k}」：{why}")
            elif k not in region_ids:
                rep.err(name, line, f"region_id「{k}」が regions.csv にありません")


JUDGE_STATUS_4A = {"evaluating"}   # 段階4a で書いてよい judge.status（外部情報だけでは認定しない。certified などは段階5以降）
CROWD_AXIS = {"nodata", "reference", "provisional", "qualified"}
RATING_AXIS = {"unrated", "provisional", "confirmed"}
DUP_NEAR_M = 100   # パックをまたいで、同じ名前のスポットがこの距離より近ければ注意（同じ場所を2つのパックに入れている可能性）


def _one_of(v, allowed):
    """文字列で、allowed のどれかか（配列・辞書が入っていても止まらない）"""
    return isinstance(v, str) and v in allowed


def check_pack_judge(packs, rep):
    """段階4：地域パックの judgeMode・judge の形（集計 aggregate.py が書く。今のアプリは読まない）"""
    for pid, p in packs.packs.items():
        f = "data/packs/" + p["file"]
        mode = p["judgeMode"]
        if mode is not None and mode != "legacy":
            rep.err(f, 0, f"judgeMode が「{mode}」です。段階4では legacy だけ（new への切り替えは段階5で別の承認を得てから）")
        for sid, s in p["spots"].items():
            if "judge" not in s:
                continue
            j = s["judge"]
            where = f"スポット {sid} の judge"
            if mode is None:
                rep.err(f, 0, f"{where} がありますが、パックに judgeMode がありません")
            if not isinstance(j, dict):
                rep.err(f, 0, f"{where} の形が違います")
                continue
            # どの欄も、文字列か確かめてから照合する（配列・辞書だと集合との照合や日付の確かめで TypeError になり、
            # 点検全体が止まるため）。誤りの文と件数は、文字列以外でも今までと同じ
            if not _one_of(j.get("status"), JUDGE_STATUS_4A):
                rep.err(f, 0, f"{where}：status「{j.get('status')}」は段階4では使えません（evaluating だけ）")
            axes = j.get("axes")
            if not isinstance(axes, dict) or not _one_of(axes.get("crowd"), CROWD_AXIS) \
                    or not _one_of(axes.get("fame"), RATING_AXIS) or not _one_of(axes.get("appeal"), RATING_AXIS):
                rep.err(f, 0, f"{where}：axes の形・値が違います")
            if not isinstance(j.get("missing"), list) or not all(isinstance(m, str) for m in j["missing"]):
                rep.err(f, 0, f"{where}：missing は文の一覧にしてください")
            since = j.get("since")
            if not (isinstance(since, str) and C.parse_date(since)):
                rep.err(f, 0, f"{where}：since は YYYY-MM-DD にしてください")


def _num(v, lo, hi):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _int(v, lo, hi):
    """lo〜hi の整数か（真偽値は整数として受け付けない）"""
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


# 状態ごとに使える信頼度（設計書⑤の4つの状態：データなし0／参考情報あり1／暫定評価2以上／評価条件を満たす3以上）
CONF_BY_STATE = {"nodata": {0}, "reference": {1}, "provisional": {2, 3, 4}, "qualified": {3, 4}}


def check_pack_crowd(packs, rep):
    """段階4b：地域パックの crowd・comfort の形（集計 aggregate.py が書く。今のアプリは読まない）。
    参考情報あり・データなしのスポットに点数があれば誤り（画面に点数を出さない約束）"""
    for pid, p in packs.packs.items():
        f = "data/packs/" + p["file"]
        for sid, s in p["spots"].items():
            if "crowd" in s:
                where = f"スポット {sid} の crowd"
                cr = s["crowd"]
                if p["judgeMode"] is None:
                    rep.err(f, 0, f"{where} がありますが、パックに judgeMode がありません")
                if not isinstance(cr, dict):
                    rep.err(f, 0, f"{where} の形が違います")
                else:
                    st = cr.get("state")
                    # 文字列か確かめてから照合する（配列・辞書だと集合との照合で TypeError になり、点検が止まるため）
                    if not isinstance(st, str):
                        rep.err(f, 0, f"{where}：state は文字列（{'・'.join(sorted(CROWD_AXIS))} のどれか）にしてください"
                                      f"（今は {type(st).__name__}）")
                    elif st not in CROWD_AXIS:
                        rep.err(f, 0, f"{where}：state「{st}」は使えません")
                    known = isinstance(st, str) and st in CROWD_AXIS   # 状態が分からないときは、状態による確かめをしない
                    conf = cr.get("conf")
                    conf_ok = _int(conf, 0, 4)
                    if not conf_ok:
                        rep.err(f, 0, f"{where}：conf は0〜4の整数にしてください")
                    elif known and conf not in CONF_BY_STATE[st]:
                        # 状態と信頼度の組み合わせ（設計書⑤の4つの状態）。conf の形が違うときは重ねて出さない
                        want = "・".join(str(x) for x in sorted(CONF_BY_STATE[st]))
                        rep.err(f, 0, f"{where}：state「{st}」の conf は {want} のどれかです（今は {conf}）")
                    basis = cr.get("basis")
                    if basis not in ("s", "e", "es", None):
                        rep.err(f, 0, f"{where}：basis は s・e・es のどれかにしてください")
                    elif known and st in ("provisional", "qualified") and basis is None:
                        rep.err(f, 0, f"{where}：点数のある state「{st}」では basis（s・e・es）が要ります")
                    as_of = cr.get("asOf")
                    if not (isinstance(as_of, str) and C.parse_date(as_of)):   # 文字列でないと日付の確かめで止まるため
                        rep.err(f, 0, f"{where}：asOf は YYYY-MM-DD にしてください")
                    if not known:
                        pass
                    elif st in ("provisional", "qualified"):
                        if not _num(cr.get("c"), 0, 1) or not _num(cr.get("pts"), 0, 35) \
                                or not (cr.get("ptsS") is None or _num(cr.get("ptsS"), -1000, 35)):
                            rep.err(f, 0, f"{where}：c（0〜1）・pts（0〜35）・ptsS の形が違います")
                    elif any(k in cr for k in ("c", "pts", "ptsS")):
                        rep.err(f, 0, f"{where}：{st} のスポットには点数（c・pts・ptsS）を書きません")
                    j = s.get("judge")
                    if known and isinstance(j, dict) and isinstance(j.get("axes"), dict) \
                            and j["axes"].get("crowd") != st:
                        rep.err(f, 0, f"{where}：state と judge.axes.crowd が合いません")
            if "comfort" in s:
                where = f"スポット {sid} の comfort"
                cf = s["comfort"]
                ok = isinstance(cf, dict) and set(cf) == {"wd", "off"}
                for d in ("wd", "off"):
                    v = cf.get(d) if ok else None
                    if not (isinstance(v, dict) and set(v) == {"am", "day", "pm"}):
                        ok = False
                        continue
                    for x in v.values():
                        # 真偽値（true・false）は数として受け付けない（Python では True も int の仲間のため _int で確かめる）
                        if x is not None and not (isinstance(x, list) and len(x) == 2 and _int(x[0], 0, 100)
                                                  and _int(x[1], 0, 3)):
                            ok = False
                if not ok:
                    rep.err(f, 0, f"{where}：{{\"wd\":{{\"am\":[点数0〜100, 信頼度0〜3] か null, ...}}, \"off\":{{...}}}} の形にしてください")


def check_cross_pack_duplicates(packs, rep):
    """パックをまたいで、同じ名前のスポットが近くにあれば注意（データは変えない。どちらも別のスポットとして扱われる）"""
    items = [(pid, sid, s) for pid, p in packs.packs.items() for sid, s in p["spots"].items()
             if isinstance(s.get("lat"), (int, float)) and isinstance(s.get("lng"), (int, float))]
    for i, (pa, sa, a) in enumerate(items):
        for pb, sb, b in items[i + 1:]:
            if pa != pb and a.get("name") and a.get("name") == b.get("name") \
                    and C.distance_m(a["lat"], a["lng"], b["lat"], b["lng"]) < DUP_NEAR_M:
                rep.warn("data/packs", 0, f"{pa}/{sa} と {pb}/{sb} は同じ名前（{a['name']}）で {DUP_NEAR_M}m より近くにあります。"
                         "同じ場所を2つのパックに入れていないか確かめてください（集計では別のスポットとして数えます）")


def validate(crowd_dir=C.CROWD_DIR, packs_dir=C.PACKS_DIR, obs_dir=None, today=None):
    rep = Report()
    packs = C.Packs(packs_dir)
    for pid, p in packs.packs.items():
        if p["pack_id_in_file"] != pid:
            rep.err("data/packs/" + p["file"], 0, f"index.json の id「{pid}」とファイルの id が違います")
    rows = {name: _load(crowd_dir, name, rep) for name in C.COLUMNS}
    real = os.path.normcase(os.path.abspath(crowd_dir)) == os.path.normcase(os.path.abspath(C.CROWD_DIR))
    sources = check_sources(rows["sources.csv"], rep, real=real)
    region_ids = check_regions(rows["regions.csv"], packs, rep)
    check_spot_regions(rows["spot_regions.csv"], packs, region_ids, rep)
    check_aliases(rows["aliases.csv"], packs, sources, rep)
    check_events(rows["events.csv"], packs, region_ids, rep)
    check_scales(rows["scales.csv"], rep)
    check_holidays(rows["holidays.csv"], rep, today or date.today())
    check_ratings(rows["ratings.csv"], packs, rep)
    check_pack_judge(packs, rep)
    check_pack_crowd(packs, rep)
    check_cross_pack_duplicates(packs, rep)
    if rows["params.csv"] or os.path.exists(os.path.join(crowd_dir, "params.csv")):
        check_params(rows["params.csv"], rep)
    # 管理者の観察は、指定した保存先（--obs-dir）か、本番の crowd/ を確かめるときは決まった保存先を読む
    store = obs_dir or (C.STORE_DIR if real else None)
    if store and os.path.exists(C.lock_path(store)):
        rep.err(C.LOCK_NAME, 0, "承認・取得・集計の処理が動いているか、途中で止まっている可能性があります。"
                "取り込んだデータは確かめません。動いていなければ、先に review.py --recover を実行してください")
        store = obs_dir = None
    if store:
        check_admin_observations(store, packs, rep)
    if obs_dir:
        check_obs(obs_dir, packs, sources, region_ids, rep)
        check_store_privacy(obs_dir, rep)
    rep.packs = packs
    return rep


def write_unresolved(rep, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:   # BOM 付き：Excel で文字化けしない
        w = csv.writer(f)
        w.writerow(["spot_key", "pack", "name", "type", "famous", "lat", "lng"])
        for k in rep.unresolved:
            s = rep.packs.spot(k)
            w.writerow([k, k.split("/", 1)[0], s.get("name", ""), s.get("type", ""),
                        "yes" if s.get("famous") else "no", s.get("lat", ""), s.get("lng", "")])


def main(argv=None):
    ap = argparse.ArgumentParser(description="crowd/ のマスターと地域の対応付けを確かめる")
    ap.add_argument("--unresolved-out", help="地域が決まっていないスポットの一覧を書き出す CSV")
    ap.add_argument("--obs-dir", help="取り込んだデータのフォルダ（例：private-data/crowd）")
    ap.add_argument("--crowd-dir", default=C.CROWD_DIR, help=argparse.SUPPRESS)   # テスト用
    ap.add_argument("--packs-dir", default=C.PACKS_DIR, help=argparse.SUPPRESS)   # テスト用
    a = ap.parse_args(argv)
    rep = validate(crowd_dir=a.crowd_dir, packs_dir=a.packs_dir, obs_dir=a.obs_dir)

    for f, line, msg in rep.errors:
        print(f"誤り  {f}{f' {line}行目' if line else ''}：{msg}")
    for f, line, msg in rep.warnings:
        print(f"注意  {f}{f' {line}行目' if line else ''}：{msg}")
    for msg in rep.infos:
        print(msg)

    total = len(rep.packs.all_spot_keys())
    print()
    print(f"地域の対応付け：全{total}か所のうち、対応済み {len(rep.mapped)}・"
          f"2つ以上の地域 {len(rep.multi)}・未解決 {len(rep.unresolved)}")
    per = defaultdict(lambda: [0, 0])
    for k in rep.packs.all_spot_keys():
        per[k.split("/", 1)[0]][0 if k in rep.mapped else 1] += 1
    for pid, (m, u) in per.items():
        print(f"  {pid}：対応済み {m}・未解決 {u}")
    if a.unresolved_out:
        write_unresolved(rep, a.unresolved_out)
        print(f"未解決の一覧：{a.unresolved_out}")
    print()
    print(f"誤り {len(rep.errors)}件・注意 {len(rep.warnings)}件")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
