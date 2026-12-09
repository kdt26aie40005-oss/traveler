// 混雑予想（デモ版）
// 曜日×時間帯の基本パターン ＋ 祝日・季節の補正。
// ※天気の補正、実データによる学習はまだ入っていません。
const Crowd = (() => {
  const HOLIDAYS = new Set([
    "2026-11-03", "2026-11-23", "2027-01-01", "2027-01-11",
    "2027-02-11", "2027-02-23", "2027-03-21", "2027-03-22"
  ]);
  // 時間帯の山（ピーク時刻と広がり）
  const CURVE = {
    shrine: { peak: 11.5, width: 3.0 },
    temple: { peak: 12.5, width: 2.8 },
    street: { peak: 14.0, width: 3.0 },
    nature: { peak: 11.0, width: 3.2 },
    museum: { peak: 13.5, width: 2.5 },
    history: { peak: 12.0, width: 3.0 }
  };
  // 月ごとの観光客の多さ（1月〜12月）
  const MONTH = [1.1, 0.7, 0.9, 1.2, 1.2, 1.1, 0.9, 0.9, 0.8, 1.0, 1.2, 1.1];

  const LEVELS = {
    low:    { key: "low",    label: "空いていそう", marks: "●○○" },
    mid:    { key: "mid",    label: "普通",         marks: "●●○" },
    high:   { key: "high",   label: "混んでいそう", marks: "●●●" },
    closed: { key: "closed", label: "時間外",       marks: "－" }
  };

  const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const isHoliday = d => HOLIDAYS.has(ymd(d));
  const isYearEnd = d => (d.getMonth() === 11 && d.getDate() >= 29) || (d.getMonth() === 0 && d.getDate() <= 3);

  function dayFactor(d) {
    if (isHoliday(d) || isYearEnd(d)) return 1.7;
    const w = d.getDay();
    if (w === 6) return 1.6;
    if (w === 0) return 1.5;
    if (w === 5) return 1.1;
    return 0.9;
  }

  function score(spot, date, hour) {
    const c = CURVE[spot.type] || CURVE.temple;
    const curve = Math.exp(-((hour - c.peak) ** 2) / (2 * c.width ** 2));
    const m = date.getMonth();
    let s = spot.pop * (0.25 + 0.75 * curve) * dayFactor(date) * MONTH[m];
    if (spot.season && spot.season[m + 1]) s *= spot.season[m + 1];
    if (spot.hatsumode && date.getMonth() === 0 && date.getDate() <= 3) s *= 2.5;
    return s;
  }

  function isOpen(spot, hour) {
    return hour >= spot.open[0] && hour < spot.open[1];
  }

  function level(spot, date, hour) {
    if (!isOpen(spot, hour)) return LEVELS.closed;
    const s = score(spot, date, hour);
    if (s < 0.45) return LEVELS.low;
    if (s < 0.85) return LEVELS.mid;
    return LEVELS.high;
  }

  // その日の目安：10〜16時の平均で判定
  function dayLevel(spot, date) {
    let sum = 0, n = 0;
    for (let h = 10; h < 16; h++) if (isOpen(spot, h + 0.5)) { sum += score(spot, date, h + 0.5); n++; }
    if (!n) return LEVELS.closed;
    const s = sum / n;
    return s < 0.45 ? LEVELS.low : s < 0.85 ? LEVELS.mid : LEVELS.high;
  }

  function hourly(spot, date) {
    const out = [];
    const from = Math.max(6, Math.ceil(spot.open[0]));
    const to = Math.min(21, Math.floor(spot.open[1]));
    for (let h = from; h < to; h++) out.push({ hour: h, level: level(spot, date, h + 0.5), score: score(spot, date, h + 0.5) });
    return out;
  }

  // 状況に応じて注意文を切り替える
  function notes(spot, date) {
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const days = Math.round((new Date(date).setHours(0, 0, 0, 0) - today) / 86400000);
    const list = [
      "この予想は確実ではありません。",
      "イベント開催日は予想が外れます。"
    ];
    if (spot.famous) list.push("人気のスポットは、予想より混むことがあります。");
    if (days >= 7) list.push("1週間より先は天気予報が反映されないため、ずれが大きくなります。");
    if (isHoliday(date) || isYearEnd(date)) list.push("祝日・年末年始は予想の幅が大きくなります。");
    list.push("お店・施設からのデータはまだありません（推定のみ）。");
    return list;
  }

  return { LEVELS, level, dayLevel, hourly, notes, isOpen, isHoliday, ymd };
})();
