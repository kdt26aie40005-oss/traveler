// 持ち物チェックリスト（機能1）と、天気予報の取得
// - 旅の情報（日数・季節・国内/海外）とメンバー（年代）から、持ち物を選ぶ
// - 天気予報は「確かめる」を押したときだけ取得。雨なら傘などを足す（天気をアプリで予想はしない：気象業務法）
const Prep = (() => {
  // ---------- 持ち物の一覧 ----------
  // who：person（1人ずつ）／group（みんなで1つ）
  // when：表示する条件（t＝旅の情報、m＝メンバー、w＝天気）
  const AGES = { baby: "乳幼児（0〜2歳）", kid: "子ども", adult: "大人", senior: "シニア" };
  const CATS = ["必需品", "衣類", "身だしなみ", "季節・天気", "子ども", "シニア", "海外", "このアプリ"];
  const overnight = t => t.days >= 2;
  const ITEMS = [
    { id: "wallet", name: "財布（現金・カード）", cat: "必需品", who: "person", when: (t, m) => m.age !== "baby" && m.age !== "kid" },
    { id: "phone", name: "スマホ", cat: "必需品", who: "person", when: (t, m) => m.age === "adult" || m.age === "senior" },
    { id: "battery", name: "モバイルバッテリー", cat: "必需品", who: "group", when: () => true },
    { id: "charger", name: "充電器・ケーブル", cat: "必需品", who: "group", when: t => overnight(t) },
    { id: "insurance", name: "保険証（またはマイナ保険証）", cat: "必需品", who: "person", when: () => true },
    { id: "medicine", name: "いつもの薬", cat: "必需品", who: "person", when: () => true },
    { id: "hanky", name: "ハンカチ・ティッシュ", cat: "身だしなみ", who: "person", when: (t, m) => m.age !== "baby" },
    { id: "ecobag", name: "エコバッグ", cat: "必需品", who: "group", when: () => true },
    { id: "clothes", name: "着替え", cat: "衣類", who: "person", note: t => `${t.days - 1}日分`, when: t => overnight(t) },
    { id: "underwear", name: "下着・靴下", cat: "衣類", who: "person", note: t => `${t.days - 1}日分`, when: t => overnight(t) },
    { id: "pajamas", name: "パジャマ", cat: "衣類", who: "person", when: t => overnight(t) },
    { id: "shoes", name: "歩きやすい靴", cat: "衣類", who: "person", when: (t, m) => m.age !== "baby" },
    { id: "toothbrush", name: "歯ブラシ", cat: "身だしなみ", who: "person", when: t => overnight(t) },
    { id: "toiletry", name: "洗面用具・スキンケア", cat: "身だしなみ", who: "group", when: t => overnight(t) },
    { id: "sunscreen", name: "日焼け止め", cat: "季節・天気", who: "group", when: t => t.season === "summer" || t.season === "spring" },
    { id: "hat", name: "帽子", cat: "季節・天気", who: "person", when: t => t.season === "summer" },
    { id: "drink", name: "飲み物・水筒", cat: "季節・天気", who: "person", when: (t, m, w) => t.season === "summer" || (w && w.hot) },
    { id: "jacket", name: "羽織るもの", cat: "季節・天気", who: "person", when: t => t.season === "spring" || t.season === "autumn" },
    { id: "coat", name: "防寒着・手袋・マフラー", cat: "季節・天気", who: "person", when: (t, m, w) => t.season === "winter" || (w && w.cold) },
    { id: "kairo", name: "カイロ", cat: "季節・天気", who: "group", when: (t, m, w) => t.season === "winter" || (w && w.cold) },
    { id: "umbrella", name: "折りたたみ傘", cat: "季節・天気", who: "person", weather: true, when: (t, m, w) => w && w.rain },
    { id: "raincoat", name: "レインコート・タオル", cat: "季節・天気", who: "group", weather: true, when: (t, m, w) => w && w.heavyRain },
    { id: "heat", name: "熱中症対策（塩分・冷感タオル）", cat: "季節・天気", who: "group", weather: true, when: (t, m, w) => w && w.hot },
    { id: "diaper", name: "おむつ・おしりふき", cat: "子ども", who: "person", when: (t, m) => m.age === "baby" },
    { id: "milk", name: "ミルク・離乳食", cat: "子ども", who: "person", when: (t, m) => m.age === "baby" },
    { id: "carrier", name: "抱っこひも・ベビーカー", cat: "子ども", who: "person", when: (t, m) => m.age === "baby" },
    { id: "spare", name: "着替え（よごれたとき用）", cat: "子ども", who: "person", when: (t, m) => m.age === "baby" || m.age === "kid" },
    { id: "snack", name: "おやつ", cat: "子ども", who: "person", when: (t, m) => m.age === "kid" },
    { id: "toy", name: "待ち時間の遊び道具", cat: "子ども", who: "person", when: (t, m) => m.age === "kid" },
    { id: "nametag", name: "迷子札（連絡先を書いたもの）", cat: "子ども", who: "person", when: (t, m) => m.age === "kid" },
    { id: "okusuri", name: "お薬手帳", cat: "シニア", who: "person", when: (t, m) => m.age === "senior" },
    { id: "cane", name: "杖・折りたたみいす（使う方）", cat: "シニア", who: "person", when: (t, m) => m.age === "senior" },
    { id: "passport", name: "パスポート", cat: "海外", who: "person", when: t => t.abroad },
    { id: "plug", name: "変換プラグ", cat: "海外", who: "group", when: t => t.abroad },
    { id: "card", name: "海外で使えるカード・現地のお金", cat: "海外", who: "group", when: t => t.abroad },
    { id: "travelins", name: "海外旅行保険の書類", cat: "海外", who: "person", when: t => t.abroad },
    { id: "wifi", name: "海外用のSIM・Wi-Fi", cat: "海外", who: "group", when: t => t.abroad },
    { id: "pack", name: "地域パックの保存（このアプリ）", cat: "このアプリ", who: "group", note: () => "電波がなくても使えるように", when: () => true },
    { id: "backup", name: "旅の前にバックアップ（このアプリ）", cat: "このアプリ", who: "group", when: t => t.days >= 3 }
  ];

  // 出発日から季節を決める（3〜5月：春、6〜8月：夏、9〜11月：秋、12〜2月：冬）
  function season(dateStr) {
    const m = new Date(dateStr + "T00:00").getMonth() + 1;
    return m >= 3 && m <= 5 ? "spring" : m <= 8 && m >= 6 ? "summer" : m >= 9 && m <= 11 ? "autumn" : "winter";
  }
  const SEASONS = { spring: "春", summer: "夏", autumn: "秋", winter: "冬" };

  // 今の条件で必要な持ち物を並べる（物ごとに、必要な人の一覧をつける）
  function build(trip, members, wx) {
    const t = { ...trip, season: season(trip.start) };
    const list = [];
    ITEMS.forEach(it => {
      if (it.who === "group") {
        if (members.some(m => it.when(t, m, wx))) list.push({ ...it, people: null, noteText: it.note?.(t) });
      } else {
        const people = members.filter(m => it.when(t, m, wx));
        if (people.length) list.push({ ...it, people, noteText: it.note?.(t) });
      }
    });
    return list.sort((a, b) => CATS.indexOf(a.cat) - CATS.indexOf(b.cat));
  }
  // チェックの数え方：1人ずつの物は人数分、みんなで1つの物は1つ
  const keys = it => it.people ? it.people.map(m => `${it.id}:${m.id}`) : [`${it.id}:group`];

  // ---------- 天気予報（入手先を差し替えられるように、ここにまとめる） ----------
  // 開発中：Open-Meteo 無料版（商用利用は不可。公開・販売時は気象庁データなどに差し替える）
  const PROVIDERS = {
    openMeteo: {
      name: "Open-Meteo",
      credit: "天気予報：Open-Meteo.com（CC BY 4.0）",
      maxDays: 16,
      async get(lat, lng, start, days) {
        const end = new Date(start + "T00:00"); end.setDate(end.getDate() + days - 1);
        const q = new URLSearchParams({
          latitude: lat, longitude: lng, timezone: "Asia/Tokyo",
          daily: "precipitation_probability_max,temperature_2m_max,temperature_2m_min",
          start_date: start, end_date: Crowd.ymd(end)
        });
        const r = await fetch(`https://api.open-meteo.com/v1/forecast?${q}`);
        if (!r.ok) throw new Error("天気予報を取得できませんでした");
        const j = await r.json();
        return j.daily.time.map((d, i) => ({
          date: d, rain: j.daily.precipitation_probability_max[i],
          max: j.daily.temperature_2m_max[i], min: j.daily.temperature_2m_min[i]
        }));
      },
      // 1日分の時間ごとの予報（混雑予測で使う）
      async hourly(lat, lng, day) {
        const q = new URLSearchParams({
          latitude: lat, longitude: lng, timezone: "Asia/Tokyo",
          hourly: "precipitation_probability,temperature_2m", start_date: day, end_date: day
        });
        const r = await fetch(`https://api.open-meteo.com/v1/forecast?${q}`);
        if (!r.ok) throw new Error("天気予報を取得できませんでした");
        const j = await r.json();
        const out = {};
        j.hourly.time.forEach((t, i) => {
          out[+t.slice(11, 13)] = { prob: j.hourly.precipitation_probability[i], temp: j.hourly.temperature_2m[i] };
        });
        return out;
      }
    }
  };
  const provider = PROVIDERS.openMeteo;

  // 位置は約10km単位に丸めて送る（おおよその地域だけ。細かい現在地は送らない）
  const rough = x => Math.round(x * 10) / 10;

  async function weather(lat, lng, start, days) {
    const ahead = (new Date(start + "T00:00") - new Date(new Date().toDateString())) / 86400000;
    if (ahead < 0) throw new Error("出発日が過ぎています。出発日を直してください");
    if (ahead + days > provider.maxDays) throw new Error(`天気予報は、出発の${provider.maxDays - days + 1}日前から確かめられます`);
    const daily = await provider.get(rough(lat), rough(lng), start, days);
    // 持ち物の判断に使う目安（予報の数字をそのまま使い、アプリでは予想しない）
    const maxRain = Math.max(...daily.map(d => d.rain ?? 0));
    const flags = {
      rain: maxRain >= 40, heavyRain: maxRain >= 70,
      hot: Math.max(...daily.map(d => d.max)) >= 28, cold: Math.min(...daily.map(d => d.min)) <= 5
    };
    return { daily, ...flags, fetchedAt: Date.now(), start, days, credit: provider.credit };
  }

  // 時間ごとの天気予報：{ 時: { rain（降水確率50%以上か）, prob, temp } }。位置は約10km単位に丸める
  const RAIN_PROB = 50;
  async function hourly(lat, lng, day) {
    const h = await provider.hourly(rough(lat), rough(lng), day);
    Object.values(h).forEach(x => { x.rain = x.prob != null ? x.prob >= RAIN_PROB : null; });
    return h;
  }

  return { AGES, CATS, SEASONS, season, build, keys, weather, hourly, get credit() { return provider.credit; } };
})();
