// 混みやすい傾向（最初の版の方針：混雑の「予想」は出さず、一般的な傾向だけを伝える）
// - 有名スポットだけ、地域パックの busy（混みやすい時間・月・ひとこと）から説明文を作る
// - 「落ち着きやすい時間帯」＝平日、または朝10時まで（どこでも当てはまる目安）
// - 正確な今の混雑は、Googleマップへのリンクで見てもらう
// ※本物の混雑予想（機能6）は、データがそろってから後の版で入れる
const Crowd = (() => {
  // 祝日表：この行は自動で作っています。手で直さず、crowd/holidays.csv を直してから
  // python tools/crowd/gen_holidays.py --write を実行してください
  const HOLIDAYS = new Set([
    "2025-01-01", "2025-01-13", "2025-02-11", "2025-02-23", "2025-02-24", "2025-03-20", "2025-04-29",
    "2025-05-03", "2025-05-04", "2025-05-05", "2025-05-06", "2025-07-21", "2025-08-11", "2025-09-15",
    "2025-09-23", "2025-10-13", "2025-11-03", "2025-11-23", "2025-11-24",
    "2026-01-01", "2026-01-12", "2026-02-11", "2026-02-23", "2026-03-20", "2026-04-29", "2026-05-03",
    "2026-05-04", "2026-05-05", "2026-05-06", "2026-07-20", "2026-08-11", "2026-09-21", "2026-09-22",
    "2026-09-23", "2026-10-12", "2026-11-03", "2026-11-23",
    "2027-01-01", "2027-01-11", "2027-02-11", "2027-02-23", "2027-03-21", "2027-03-22", "2027-04-29",
    "2027-05-03", "2027-05-04", "2027-05-05", "2027-07-19", "2027-08-11", "2027-09-20", "2027-09-23",
    "2027-10-11", "2027-11-03", "2027-11-23"
  ]);
  const QUIET_UNTIL = 10;   // この時刻までは、休日でも比較的落ち着いていることが多い

  const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const isHoliday = d => HOLIDAYS.has(ymd(d));
  const isYearEnd = d => (d.getMonth() === 11 && d.getDate() >= 29) || (d.getMonth() === 0 && d.getDate() <= 3);
  const isDayOff = d => d.getDay() === 0 || d.getDay() === 6 || isHoliday(d) || isYearEnd(d);

  // 落ち着きやすい時間帯か（平日、または朝早い時間）
  const quietTime = (date, hour) => !isDayOff(date) || hour < QUIET_UNTIL;

  // 有名スポットが、混みやすい時間帯に入っているか（休日の混みやすい時間、または混みやすい月の同じ時間）
  function busyTime(spot, date, hour) {
    const b = spot.famous && spot.busy;
    if (!b) return false;
    const inHours = hour >= b.hours[0] && hour < b.hours[1];
    const inMonth = (b.months || []).includes(date.getMonth() + 1);
    return inHours && (isDayOff(date) || inMonth);
  }

  // 混みやすい傾向の説明（有名スポットだけ。穴場は空の配列）
  function trend(spot) {
    const b = spot.famous && spot.busy;
    if (!b) return [];
    const list = [`土日・祝日の${b.hours[0]}時〜${b.hours[1]}時ごろは混みやすい傾向があります。`];
    if (b.months && b.months.length) list.push(`${b.months.join("・")}月は、平日も混みやすくなります。`);
    if (b.note) list.push(b.note);
    list.push(`朝早い時間（${QUIET_UNTIL}時ごろまで）や平日は、比較的落ち着いていることが多いです。`);
    return list;
  }
  // 一覧に出す短いひとこと
  const trendShort = spot => spot.famous && spot.busy ? `土日の${spot.busy.hours[0]}〜${spot.busy.hours[1]}時ごろは混みがち` : "";

  function isOpen(spot, hour) {
    return hour >= spot.open[0] && hour < spot.open[1];
  }

  // 混雑の集計で使う時間帯・季節の分け方（tools/crowd/common.py の time_band・season と同じ）
  // ※ Fair.timeBand（日の出・日の入りで昼／夕方／夜に分ける、撮影の判定用）とは別物
  // 時間帯：am（7〜10時）／day（10〜16時）／pm（16〜19時）／out（それ以外）。hour は小数可（9.5＝9時30分）
  function timeBand(hour) {
    if (hour >= 7 && hour < 10) return "am";
    if (hour >= 10 && hour < 16) return "day";
    if (hour >= 16 && hour < 19) return "pm";
    return "out";
  }
  // 季節：spring（3〜5月）／summer（6〜8月）／autumn（9〜11月）／winter（12〜2月）
  function season(date) {
    const m = date.getMonth() + 1;
    return m >= 3 && m <= 5 ? "spring" : m >= 6 && m <= 8 ? "summer" : m >= 9 && m <= 11 ? "autumn" : "winter";
  }

  return { QUIET_UNTIL, quietTime, busyTime, trend, trendShort, isOpen, isHoliday, isDayOff, ymd, timeBand, season };
})();
