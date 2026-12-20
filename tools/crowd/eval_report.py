# 混雑の評価を開発者が確かめるための表示（段階4b。読むだけ。ファイルは書かない・ネットにつながらない）
#
# aggregate.py が作った build/spot_summary.json・region_summary.json を読み、条件で絞って画面に出します。
# 利用者の画面（アプリ）には出ません。開発者のPCで動かすだけです。
#
# 使い方（作業フォルダで）：
#   python tools/crowd/eval_report.py                     … 状態ごとの数とアンケートの数
#   python tools/crowd/eval_report.py --spot <spotKey>    … 1つのスポットの評価の中身（式の途中の値・外部情報・足りない物）
#   python tools/crowd/eval_report.py --region <地域ID>   … 地域ごとの状態の数と、その地域のスポット（点数の平均は出さない）
#   python tools/crowd/eval_report.py --slots [--spot <spotKey>]   … 曜日・時間帯ごとの快適度（情報不足の区分も出す）
#   python tools/crowd/eval_report.py --list low|old|conflict|nodata|reference|provisional|qualified
#       … low＝回答が3日分未満、old＝2年以内の回答がない、conflict＝食い違いの確認中、ほかは状態
#   --build <フォルダ> で読む場所を変えられます（初めは private-data/crowd/build）
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import crowd_eval as EV  # noqa: E402

LISTS = {
    "low": lambda s: "few_answers" in s["evaluation"]["flags"],
    "old": lambda s: "old_survey" in s["evaluation"]["flags"] or "古い" in "".join(s["evaluation"]["missing"]),
    "conflict": lambda s: s["evaluation"]["conflict"] is not None,
}
for _st in EV.STATES:
    LISTS[_st] = (lambda st: lambda s: s["evaluation"]["state"] == st)(_st)


def load(build, name):
    path = os.path.join(build, name)
    if not os.path.exists(path):
        raise C.StoreError(f"{name} がありません。先に python tools/crowd/aggregate.py を実行してください")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not str(data.get("version", "")).startswith("agg-4b"):
        raise C.StoreError(f"{name} は段階4bより前の集計です。python tools/crowd/aggregate.py で作り直してください")
    return data


def fmt(v, unit=""):
    return "—" if v is None else f"{v}{unit}"


def line(s):
    ev = s["evaluation"]
    sv = ev["survey"] or {}
    pts = f"{ev['score']}点" if ev["state"] in ("provisional", "qualified") else "点数なし"
    return (f"  {s['spotKey']}（{s['name']}）：{ev['label']}・信頼度{ev['level']}・{pts}・"
            f"回答 {sv.get('days', 0)}日分/{sv.get('responses', 0)}件" + (f"・{ev['basisNote']}" if ev["basisNote"] else ""))


def show_summary(spots, out):
    ec, sv = spots["evaluationCounts"], spots["survey"]
    out(f"集計した日：{spots['asOf']}（{spots['version']}・{spots['method']}）")
    out("混雑の評価：" + "・".join(f"{EV.LABELS[k]} {ec[k]}" for k in EV.STATES) + f"（全{ec['total']}か所）")
    out(f"  食い違いの確認中 {ec['conflict']}・回答が少ない {ec['fewAnswers']}・古い回答だけ {ec['oldSurvey']}")
    if not sv["file"]:
        out("アンケート：回答のファイルがありません（0件として集計）")
    else:
        out(f"アンケート：{sv['rows']}件（使った {sv['used']}件・外した {sv['excluded']}件）")
        for k, v in sv["excludedBy"].items():
            out(f"  外した理由：{EV.REASONS.get(k, k)} {v}件")
    out("※ 開発用の確かめです。点数は穴場の判定・公開版の画面には使っていません")


def show_spot(s, out):
    ev = s["evaluation"]
    out(line(s).strip())
    out(f"  評価値 c：{fmt(ev['c'])}　混雑の少なさの点：{fmt(ev['score'])}　実測で確かめた点：{fmt(ev['scoreS'])}")
    out(f"  結果：{ {'pass': '混雑の軸は合格', 'fail': '混雑の軸は不合格（十分な証拠で混んでいる）', 'pending': '保留'}[ev['result']] }"
        f"　信頼度：{ev['level']}（アンケート {ev['surveyLevel']}・外部情報 {ev['externalLevel']}）")
    sv = ev["survey"]
    if sv:
        out(f"  アンケート：c_S {sv['c']}・n_S {sv['nS']}・n_S' {sv['nSp']}・ρ {sv['rho']}・σ {sv['sigma']}・"
            f"{sv['days']}日分/{sv['responses']}件・区分 {sv['slots']}・{'/'.join(sv['dayTypes'])}・"
            f"季節 {'/'.join(sv['seasons'])}・一番新しい {sv['newest']}（{sv['newestDays']}日前）・"
            f"最初と最後 {sv['spanDays']}日・1日の最大 {sv['maxDayShare']}")
        for k, v in sv["segments"].items():
            out(f"    {k}：平均 {v['m']}・重み {v['w']}・{v['days']}日分・π {v['pi']}")
    else:
        out("  アンケート：なし")
    ex = ev["external"]
    out(f"  外部情報：c_E {fmt(ex['c'])}・n_E {ex['n']}")
    for i in ex["items"]:
        state = f"使った（n {i['n']}）" if i["used"] else f"使っていない：{i.get('reason', '')}"
        out(f"    {i['sourceId']} {i['metric']}={i.get('value')}（信頼性 {i.get('reliability') or '—'}・"
            f"{fmt(i.get('ageYears'), '年前')}）：{state}")
    if ev["conflict"]:
        out(f"  食い違い：差 {ev['conflict']['diff']}（基準 {ev['conflict']['threshold']}）。管理者の確認待ち")
    for m in ev["missing"]:
        out(f"  足りない物：{m}")
    if ev["flags"]:
        out(f"  印：{' '.join(ev['flags'])}")


def show_slots(spot_list, out):
    for s in spot_list:
        out(f"  {s['spotKey']}（{s['name']}）")
        for x in s["slots"]:
            if x["score"] is None:
                out(f"    {x['day']}-{x['band']}：{x['note']}")
            else:
                out(f"    {x['day']}-{x['band']}（{x['season']}）：{x['score']}点・信頼度{x['conf']}・{x['days']}日分")


def run(build, args, out=print):
    spots = load(build, "spot_summary.json")
    if args.region:
        regions = load(build, "region_summary.json")
        reg = next((r for r in regions["regions"] if r["regionId"] == args.region), None)
        if reg is None:
            raise C.StoreError(f"地域「{args.region}」は region_summary.json にありません")
        d = reg["crowdEval"]["direct"]
        out(f"{reg['regionId']}（{reg['name']}）：直接結ばれたスポット {d['total']}か所　"
            + "・".join(f"{EV.LABELS[k]} {d[k]}" for k in EV.STATES))
        out(f"  {reg['note']}。スポットの点数の平均は作りません")
        # どのスポットがその地域に入るかは aggregate_spots.csv の regions の列から（スポットの集計は地域を持たない）
        _, rows = C.read_csv(os.path.join(build, "aggregate_spots.csv"))
        members = {r["spot_key"] for r in rows if args.region in r["regions"].split()}
        for s in spots["spots"]:
            if s["spotKey"] in members:
                out(line(s))
        return 0
    if args.slots:
        show_slots([s for s in spots["spots"] if not args.spot or s["spotKey"] == args.spot], out)
        return 0
    if args.spot:
        s = next((x for x in spots["spots"] if x["spotKey"] == args.spot), None)
        if s is None:
            raise C.StoreError(f"スポット「{args.spot}」は spot_summary.json にありません")
        show_spot(s, out)
        return 0
    if args.list:
        hit = [s for s in spots["spots"] if LISTS[args.list](s)]
        out(f"{args.list}：{len(hit)}か所")
        for s in hit:
            out(line(s))
        return 0
    show_summary(spots, out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="混雑の評価を開発者が確かめる（段階4b。読むだけ）")
    ap.add_argument("--build", default=os.path.join(C.STORE_DIR, "build"))
    ap.add_argument("--spot")
    ap.add_argument("--region")
    ap.add_argument("--slots", action="store_true")
    ap.add_argument("--list", choices=sorted(LISTS))
    a = ap.parse_args(argv)
    try:
        return run(a.build, a)
    except C.StoreError as e:
        print(f"止めました：{e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
