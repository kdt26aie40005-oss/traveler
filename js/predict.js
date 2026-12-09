// 混雑予測（試作・後の版で使う予定。公開時は隠す）
// - 開発者のPCで学習した結果（地域パックの model。tools/train_crowd.py が作る）を使い、スマホでは足し算するだけ
// - 使うもの：スポットのふだんの混み具合、時間帯（平日／土日祝）、月、天気予報（雨・気温）
// - LLMなどのAIは使わない。データのないスポットは、同じ種類の場所の平均から推定する
const Predict = (() => {
  const LEVELS = [
    { key: "low", label: "空いていそう", marks: "●○○" },
    { key: "mid", label: "普通", marks: "●●○" },
    { key: "high", label: "混んでいそう", marks: "●●●" }
  ];
  const CONF = {
    high: "この時間帯はデータが多めです。",
    mid: "データがまだ少なめのため、参考程度にしてください。",
    low: "データが少ないため、参考程度にしてください。",
    none: "このスポットのデータはないため、同じ種類の場所から推定しています。"
  };
  const SHOW = 0.04;   // これより小さい影響は、理由として出さない

  // wx：{ rain: true/false/null, temp: 気温/null }
  function estimate(model, spot, date, hour, wx = {}) {
    if (!model) return null;
    const i = Math.floor(hour) - model.hours[0];
    if (i < 0 || Math.floor(hour) > model.hours[1]) return null;   // 学習した時間帯の外
    const m = model.spots[spot.id], t = model.types[spot.type];
    if (!m && !t) return null;
    const off = Crowd.isDayOff(date);
    const src = m || t;
    const hv = src[off ? "off" : "wd"][i];
    if (hv == null) return null;   // この時間帯はデータがない
    const parts = {
      base: src.base,
      hour: hv,
      month: model.month[date.getMonth()] || 0,
      rain: wx.rain ? (model.rain[spot.type] || 0) : 0,
      temp: wx.temp == null ? 0 : model.temp.eff[model.temp.bins.filter(b => wx.temp >= b).length] || 0
    };
    const y = Math.min(1, Math.max(0, Object.values(parts).reduce((a, v) => a + v, 0)));
    const level = LEVELS[y < model.levels[0] ? 0 : y < model.levels[1] ? 1 : 2];
    const n = m ? m[off ? "nOff" : "nWd"][i] : 0;
    const conf = !m ? "none" : n >= 5 ? "high" : n >= 1 && m.n >= 30 ? "mid" : "low";
    return { y, level, conf, confText: CONF[conf], reasons: reasons(parts, date, hour, off, wx) };
  }

  function reasons(p, date, hour, off, wx) {
    const list = [];
    const day = off ? "土日・祝日" : "平日";
    if (Math.abs(p.hour) >= SHOW) list.push({ v: p.hour, t: `${day}の${Math.floor(hour)}時台は、ふだんより${p.hour > 0 ? "混みやすい" : "空きやすい"}` });
    if (Math.abs(p.month) >= SHOW) list.push({ v: p.month, t: `${date.getMonth() + 1}月は、人が${p.month > 0 ? "多い" : "少ない"}月` });
    if (wx.rain && Math.abs(p.rain) >= SHOW / 2) list.push({ v: p.rain, t: p.rain < 0 ? "雨の予報で、人が減りやすい" : "雨の日は、ここに人が集まりやすい" });
    if (Math.abs(p.temp) >= SHOW / 2) list.push({ v: p.temp, t: `この気温（${Math.round(wx.temp)}℃）だと、人が${p.temp > 0 ? "増え" : "減り"}やすい` });
    return list.sort((a, b) => Math.abs(b.v) - Math.abs(a.v)).slice(0, 3).map(x => x.t);
  }

  // 1日の時間帯ごとの予測（開いている時間だけ）
  function hourly(model, spot, date, wxByHour = {}) {
    const out = [];
    if (!model) return out;
    for (let h = Math.max(model.hours[0], Math.ceil(spot.open[0])); h <= model.hours[1] && h < spot.open[1]; h++) {
      const e = estimate(model, spot, date, h + 0.5, wxByHour[h] || {});
      if (e) out.push({ hour: h, ...e });
    }
    return out;
  }

  // 天気予報（1日分・時間ごと）。同じ日は覚えておいて、何度も取りに行かない
  const wxCache = {};
  async function weather(pack, date) {
    const key = `${pack.id}:${Crowd.ymd(date)}`;
    if (!(key in wxCache)) {
      wxCache[key] = Prep.hourly(pack.center[0], pack.center[1], Crowd.ymd(date)).catch(() => null);
    }
    return wxCache[key];
  }

  return { LEVELS, estimate, hourly, weather };
})();
