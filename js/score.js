// 穴場スコアの読み取り（段階4b。設計書第4版⑥の「新規 js/score.js」）
// - 地域パックの crowd・comfort・judge（tools/crowd/aggregate.py が書く）を読んで、画面に出す言葉と数にするだけ。計算はしない
// - 今は混雑の項目だけが本物。知名度と魅力はまだ評価していないので、全体は必ず「評価中」を返す
// - 参考情報あり・データなしでは点数を返さない（データが少ないことを「空いている」証拠にしない）
// - 今の穴場の判定（famous が false なら穴場候補）は変えない。isAnaba は今と同じ答えを返す
// ※ 段階4bでは index.html・sw.js に入れていない（公開版の画面・オフラインの動きは変わらない）。
//   開発版の画面に出すのは、別の承認を得てから
const Score = (() => {
  const STATES = ["nodata", "reference", "provisional", "qualified"];
  const LABEL = {
    nodata: "データなし",
    reference: "参考情報あり",
    provisional: "暫定評価",
    qualified: "評価条件を満たす"
  };
  const BASIS = { s: "アンケートだけで評価", e: "外部情報だけで評価", es: "アンケートと外部情報で評価" };
  const DAYS = ["wd", "off"];
  const BANDS = ["am", "day", "pm"];
  const isNum = v => typeof v === "number" && isFinite(v);

  // 混雑の少なさ（35点）。crowd の欄がない古いパックでは null（何も出さない）
  function crowd(spot) {
    const c = spot && spot.crowd;
    if (!c || typeof c !== "object" || !STATES.includes(c.state)) return null;
    const scored = c.state === "provisional" || c.state === "qualified";
    const pts = scored && isNum(c.pts) ? c.pts : null;
    const out = {
      state: c.state,
      label: c.state === "provisional" && c.conflict ? "暫定評価（食い違いの確認中）" : LABEL[c.state],
      conf: Number.isInteger(c.conf) ? c.conf : 0,
      pts,
      ptsS: scored && isNum(c.ptsS) ? c.ptsS : null,
      provisional: c.state === "provisional",
      conflict: !!c.conflict,
      basis: BASIS[c.basis] || "",
      asOf: c.asOf || ""
    };
    if (c.state === "nodata") out.text = "混雑の情報はまだありません";
    else if (c.state === "reference") out.text = "参考情報あり（点数は出しません）";
    else if (pts === null) out.text = out.label;   // 点数の欄が壊れているときは点数を出さない
    else out.text = `${pts.toFixed(1)}点${out.provisional ? "（暫定）" : ""}`;
    return out;
  }

  // 訪問日時別の快適度（100点。穴場スコアとは別）。回答のない区分は「情報不足」（推定で埋めない）
  function comfort(spot, day, band) {
    if (!DAYS.includes(day) || !BANDS.includes(band)) return null;
    const cf = spot && spot.comfort;
    const v = cf && cf[day] && cf[day][band];
    if (!Array.isArray(v) || !isNum(v[0])) return { score: null, conf: 0, text: "情報不足" };
    return { score: v[0], conf: Number.isInteger(v[1]) ? v[1] : 0, text: `${v[0]}点` };
  }

  // 新しい判定（judge）。段階4bでは必ず「評価中」（知名度・魅力が未評価のため）
  function judge(spot) {
    const j = spot && spot.judge;
    if (!j || typeof j !== "object") return null;
    return {
      status: "evaluating",
      label: "評価中",
      missing: Array.isArray(j.missing) ? j.missing.filter(m => typeof m === "string") : []
    };
  }

  // 今の穴場の判定（穴場候補）。judgeMode が何であっても、段階4bでは famous だけで決める（今と同じ）
  function isAnaba(spot) {
    return !!spot && !spot.famous;
  }

  // スポットのまとめ（開発版の確かめ用）
  function summary(spot) {
    return {
      anaba: isAnaba(spot),
      judge: judge(spot) || { status: "evaluating", label: "評価中", missing: [] },
      crowd: crowd(spot),
      fame: "未評価",
      appeal: "未評価",
      total: null   // 3項目がそろうまで合計点は出さない
    };
  }

  return { STATES, LABEL, crowd, comfort, judge, isAnaba, summary };
})();
