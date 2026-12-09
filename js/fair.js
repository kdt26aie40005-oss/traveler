// 不正防止と、成長の判定（撮影ボタンを押したときに1回だけ判定する）
// 判定の順番：位置情報 → 位置の誤差 → 移動の速さ → スポットの近くか → 1日1回 → 営業時間 → 時間帯 → 似た写真
const Fair = (() => {
  const RAD = Math.PI / 180;
  const ACC_MAX = 100;          // 位置の誤差がこれ(m)より大きいときは判定しない
  const ACC_APPROX = 1000;      // これより大きいときは「おおよその位置」になっている可能性（iPhoneの「正確な位置情報」OFFなど）
  const NEAR_M = 150;           // スポットの近くとみなす距離(m)。地域パックの spot.r で個別に変えられる
  const SPEED_MAX = 70;         // ありえない速さ(m/秒)。約250km/h（新幹線でも撮影時の移動としては不自然）
  const SPEED_MIN_DIST = 1000;  // 1km未満の移動は、位置のぶれとみなして速さを見ない
  const HASH_KEEP = 30;         // 似た写真の判定に使う、最近の写真の数
  const HASH_SIMILAR = 6;       // 64点中、違う点がこれ以下なら「似た写真」

  // ---------- 日の出・日の入り（緯度・経度と日付から計算。電波なしで可） ----------
  // 計算式：Sunrise equation（国立天文台の暦との差は数分以内）
  function sunTimes(date, lat, lng) {
    const noon = new Date(date); noon.setHours(12, 0, 0, 0);
    const J = noon.getTime() / 86400000 + 2440587.5;
    const n = Math.round(J - 2451545.0 + 0.0008);
    const Js = n - lng / 360;
    const M = (357.5291 + 0.98560028 * Js) % 360;
    const C = 1.9148 * Math.sin(M * RAD) + 0.02 * Math.sin(2 * M * RAD) + 0.0003 * Math.sin(3 * M * RAD);
    const L = (M + C + 180 + 102.9372) % 360;
    const Jt = 2451545.0 + Js + 0.0053 * Math.sin(M * RAD) - 0.0069 * Math.sin(2 * L * RAD);
    const sinD = Math.sin(L * RAD) * Math.sin(23.4397 * RAD);
    const cosD = Math.cos(Math.asin(sinD));
    const cosW = (Math.sin(-0.833 * RAD) - Math.sin(lat * RAD) * sinD) / (Math.cos(lat * RAD) * cosD);
    const w = Math.acos(Math.min(1, Math.max(-1, cosW))) / RAD;
    const toDate = j => new Date((j - 2440587.5) * 86400000);
    return { rise: toDate(Jt - w / 360), set: toDate(Jt + w / 360) };
  }

  // 日の入り後に「夕方」とみなす時間：夏至2時間〜冬至3時間（日付に合わせて少しずつ変える）
  function eveningHours(date) {
    const start = new Date(date.getFullYear(), 0, 0);
    const doy = Math.floor((date - start) / 86400000);
    return 2.5 - 0.5 * Math.cos(2 * Math.PI * (doy - 172) / 365);
  }

  // 時間帯：day（昼）／twilight（日の出前30分〜日の出、日の入り〜夕方の終わり）／night（それ以外）
  function timeBand(now, lat, lng) {
    const { rise, set } = sunTimes(now, lat, lng);
    const t = now.getTime();
    if (t >= rise.getTime() && t <= set.getTime()) return { key: "day", rise, set };
    if (t >= rise.getTime() - 30 * 60000 && t < rise.getTime()) return { key: "twilight", rise, set };
    if (t > set.getTime() && t <= set.getTime() + eveningHours(now) * 3600000) return { key: "twilight", rise, set };
    return { key: "night", rise, set };
  }

  // ---------- 似た写真（画像ハッシュ：9×8に縮めて、となりの明るさを比べる） ----------
  function dhash(source, sx, sy, sw, sh) {
    const c = document.createElement("canvas"); c.width = 9; c.height = 8;
    const g = c.getContext("2d");
    g.drawImage(source, sx, sy, sw, sh, 0, 0, 9, 8);
    const d = g.getImageData(0, 0, 9, 8).data;
    const lum = i => d[i * 4] * 0.299 + d[i * 4 + 1] * 0.587 + d[i * 4 + 2] * 0.114;
    let bits = "";
    for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) bits += lum(y * 9 + x) > lum(y * 9 + x + 1) ? "1" : "0";
    return bits;
  }
  const hamming = (a, b) => { let n = 0; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++; return n; };

  function distM(a, b) {
    const dLat = (b.lat - a.lat) * RAD, dLng = (b.lng - a.lng) * RAD;
    const x = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * RAD) * Math.cos(b.lat * RAD) * Math.sin(dLng / 2) ** 2;
    return 2 * 6371000 * Math.asin(Math.sqrt(x));
  }

  // 夜に撮ったときの、あなぽの一言（責めずに、安全と次回につなげる。順番に表示）
  const NIGHT_LINES = [
    "暗い道は危ないよ。明るくなったら、また一緒に探しに行こう！",
    "今日はたくさん歩いたね。続きは明日のお楽しみ！",
    "夜の景色もきれいだね。でも成長は、明るい時間にとっておこう。",
    "足もとに気をつけてね。明日の朝、空いている穴場に行ってみない？"
  ];

  // ---------- 判定 ----------
  // fix：{ lat, lng, acc } または { error: "denied" | "unavailable" }
  // 戻り値：grow（成長するか）, band, spot, notes（画面に出す説明）, retry（もう一度試してほしいとき）
  function judge(state, { fix, now, spots, hash }) {
    const v = { grow: false, band: null, spot: null, notes: [], retry: false, line: null, similar: false };
    state.flags = state.flags || {};

    if (!fix || fix.error === "denied") {
      v.notes.push("位置情報を使っていないため、成長・限定衣装・穴場ボーナスはお休みです。");
      if (!state.flags.deniedNotice) {
        state.flags.deniedNotice = true;
        v.notes.push("使いたくなったら、設定の「撮影するときに位置情報を使う」をONにしてください（スマホ側で許可を変える必要があることもあります）。");
      }
      return v;
    }
    if (fix.error) {
      v.retry = true;
      v.notes.push("現在地をうまく取れませんでした。少し待ってから、もう一度撮ってみてください。");
      return v;
    }
    if (fix.acc > ACC_MAX) {
      v.retry = true;
      v.notes.push(`現在地の誤差が大きいため（約${Math.round(fix.acc)}m）、今回は判定しませんでした。空が見える場所で、もう一度試してください。`);
      if (fix.acc > ACC_APPROX) v.notes.push("iPhoneの方：設定アプリ →「プライバシーとセキュリティ」→「位置情報サービス」→ ブラウザ（Safariなど）→「正確な位置情報」をONにしてください。");
      return v;
    }

    // 移動の速さ：前回の撮影場所・時刻から、ありえない速さで動いていないか
    const last = state.lastFix;
    const here = { lat: fix.lat, lng: fix.lng, t: Date.now() };   // 速さは実際の時刻で計算（デモの時刻変更の影響を受けない）
    state.lastFix = here;
    if (last) {
      const d = distM(last, here), sec = Math.max(1, (here.t - last.t) / 1000);
      if (d >= SPEED_MIN_DIST && d / sec > SPEED_MAX) {
        v.notes.push(state.flags.speedWarned
          ? "前回の撮影場所からの移動が速すぎるため、今回は成長しませんでした。"
          : "あれっ、前回の撮影場所からすごい速さで移動したみたい。位置がうまく取れていないのかも。今回は成長をお休みするね。次の撮影では、きっと大丈夫！");
        state.flags.speedWarned = true;
        return v;
      }
    }

    // スポットの近くか
    const near = spots.map(s => ({ s, d: distM(here, s) })).sort((a, b) => a.d - b.d)[0];
    if (!near || near.d > (near.s.r || NEAR_M)) {
      v.notes.push(`観光スポットから離れているため、今回は成長しませんでした${near ? `（いちばん近い「${near.s.name}」まで約${Math.round(near.d)}m）` : ""}。`);
      return v;
    }
    const spot = v.spot = near.s;

    // 同じ場所は1日1回まで
    const ymd = Crowd.ymd(now);
    if (state.lastShot[spot.id] === ymd) {
      v.notes.push(`「${spot.name}」での成長は今日はもう済んでいます（1日1回まで）。ほかの穴場にも行ってみよう！`);
      return v;
    }

    // 営業時間：分かるスポットは、閉まっている時間を優先して判定
    const h = now.getHours() + now.getMinutes() / 60;
    if (spot.open && !spot.hoursGuess && spot.open[1] < 24 && (h < spot.open[0] || h >= spot.open[1])) {
      v.notes.push(`「${spot.name}」は閉まっている時間のため、今回は成長しませんでした。`);
      return v;
    }

    // 時間帯（日の出・日の入り）
    v.band = timeBand(now, spot.lat, spot.lng);
    if (v.band.key === "night") {
      state.nightIdx = ((state.nightIdx || 0) + 1) % NIGHT_LINES.length;
      v.line = NIGHT_LINES[state.nightIdx];
      return v;
    }

    // ここまで来たら成長する
    v.grow = true;
    v.quiet = Crowd.quietTime(now, h);   // 平日、または朝早い時間
    state.lastShot[spot.id] = ymd;

    // 似た写真：最近の写真とほぼ同じなら、経験値を減らす
    if (hash) {
      state.hashes = state.hashes || [];
      v.similar = state.hashes.some(x => hamming(x, hash) <= HASH_SIMILAR);
      state.hashes = [hash, ...state.hashes].slice(0, HASH_KEEP);
    }
    return v;
  }

  return { judge, timeBand, sunTimes, dhash, NIGHT_LINES };
})();
