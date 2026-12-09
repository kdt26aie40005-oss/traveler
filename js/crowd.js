// 混みやすい傾向（最初の版の方針：混雑の「予想」は出さず、一般的な傾向だけを伝える）
// - 有名スポットだけ、地域パックの busy（混みやすい時間・月・ひとこと）から説明文を作る
// - 「落ち着きやすい時間帯」＝平日、または朝10時まで（どこでも当てはまる目安）
// - 正確な今の混雑は、Googleマップへのリンクで見てもらう
// ※本物の混雑予想（機能6）は、データがそろってから後の版で入れる
const Crowd = (() => {
  const HOLIDAYS = new Set([
    "2026-11-03", "2026-11-23", "2027-01-01", "2027-01-11",
    "2027-02-11", "2027-02-23", "2027-03-21", "2027-03-22"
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

  return { QUIET_UNTIL, quietTime, busyTime, trend, trendShort, isOpen, isHoliday, isDayOff, ymd };
})();
