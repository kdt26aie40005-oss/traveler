// 歩いた距離と旅の記録（機能4）
// - 旅は日ごとに自動で分ける（その日に初めて撮影・チェックインした時点で始まる）
// - 距離は、撮影・チェックインした地点の間の距離を足す（スマホの歩数は読めないため）
const Trips = (() => {
  const ROUTE = 1.3;          // 道のりは、まっすぐの距離の約1.3倍（「徒歩○分」と同じ目安）
  const MIN_STEP = 30;        // これ(m)未満の移動は、位置のぶれとみなして数えない
  const VEHICLE = 2.5;        // 平均の速さがこれ(m/秒＝時速9km)より速い区間は、乗り物とみなして数えない
  const THUMB = 320;          // 写真の縮小版の長い辺(px)

  function distM(a, b) {
    const t = Math.PI / 180;
    const dLat = (b.lat - a.lat) * t, dLng = (b.lng - a.lng) * t;
    const x = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * t) * Math.cos(b.lat * t) * Math.sin(dLng / 2) ** 2;
    return 2 * 6371000 * Math.asin(Math.sqrt(x));
  }

  // 旅の距離（m）と、乗り物とみなした区間の数
  function measure(points) {
    let walk = 0, rides = 0;
    for (let i = 1; i < points.length; i++) {
      const a = points[i - 1], b = points[i];
      const d = distM(a, b);
      if (d < MIN_STEP) continue;
      const sec = Math.max(1, (b.t - a.t) / 1000);
      if (d / sec > VEHICLE) { rides++; continue; }
      walk += d * ROUTE;
    }
    return { walk, rides };
  }

  // 地点を1つ足す（その日の旅がなければ作る）
  // p：{ lat, lng, t, kind: "photo" | "checkin", spotId }
  async function addPoint(region, p) {
    const id = Crowd.ymd(new Date(p.t));
    const trip = (await Store.getTrip(id)) || { id, region: region.id, regionName: region.name, points: [], spots: [], photos: 0 };
    if (p.lat != null) trip.points.push(p);   // 位置がない写真は、枚数だけ数える
    if (p.spotId && !trip.spots.includes(p.spotId)) trip.spots.push(p.spotId);
    if (p.kind === "photo") trip.photos++;
    trip.dist = measure(trip.points).walk;
    await Store.putTrip(trip);
    return trip;
  }

  // 写真の縮小版を保存（旅の画面とまとめカードで使う。位置情報は入れない）
  async function addThumb(tripId, canvas, t) {
    const k = Math.min(1, THUMB / Math.max(canvas.width, canvas.height));
    const c = document.createElement("canvas");
    c.width = Math.round(canvas.width * k); c.height = Math.round(canvas.height * k);
    c.getContext("2d").drawImage(canvas, 0, 0, c.width, c.height);
    const blob = await new Promise(r => c.toBlob(r, "image/jpeg", 0.8));
    await Store.putPhoto({ id: `${tripId}-${t}`, tripId, t, blob });
  }

  // ---------- 身近なものに例える ----------
  const SCALES = [
    { m: 634, label: "東京スカイツリー", unit: "本分の高さ" },
    { m: 3776, label: "富士山", unit: "個分の高さ" },
    { m: 34500, label: "山手線", unit: "周" },
    { m: 42195, label: "フルマラソン", unit: "回分" },
    { m: 515000, label: "東京〜大阪（新幹線）", unit: "回分" }
  ];
  // いちばん「1以上」で大きいものに例える（足りなければスカイツリー）
  function compare(m) {
    const s = [...SCALES].reverse().find(x => m >= x.m) || SCALES[0];
    const n = m / s.m;
    return `${s.label}${n >= 10 ? Math.round(n) : n.toFixed(1)}${s.unit}`;
  }
  // 節目（次の目標）
  const MILESTONES = [1000, 5000, 10000, 21097, 42195, 100000, 200000, 500000, 1000000];
  const nextMilestone = m => MILESTONES.find(x => x > m) || null;
  const km = m => m >= 1000 ? `${(m / 1000).toFixed(1)}km` : `${Math.round(m)}m`;

  // ---------- 足あとの図（地図の画像は使わず、点と線だけで描く） ----------
  function drawFootprints(ctx, points, x, y, w, h, color = "#2f6f4f") {
    if (!points.length) return;
    const lats = points.map(p => p.lat), lngs = points.map(p => p.lng);
    const minLat = Math.min(...lats), maxLat = Math.max(...lats), minLng = Math.min(...lngs), maxLng = Math.max(...lngs);
    const kx = Math.cos(((minLat + maxLat) / 2) * Math.PI / 180);   // 経度の縮み（東西の長さを正しく）
    const spanX = Math.max((maxLng - minLng) * kx, 1e-4), spanY = Math.max(maxLat - minLat, 1e-4);
    const s = Math.min(w / spanX, h / spanY) * 0.85;
    const ox = x + w / 2 - ((minLng + maxLng) / 2 - minLng) * kx * s, oy = y + h / 2 + ((minLat + maxLat) / 2 - minLat) * s;
    const P = p => [ox + (p.lng - minLng) * kx * s, oy - (p.lat - minLat) * s];
    ctx.save();
    ctx.strokeStyle = color; ctx.lineWidth = Math.max(2, w / 120); ctx.setLineDash([w / 40, w / 60]); ctx.lineCap = "round";
    ctx.beginPath(); points.forEach((p, i) => { const [px, py] = P(p); i ? ctx.lineTo(px, py) : ctx.moveTo(px, py); }); ctx.stroke();
    ctx.setLineDash([]);
    points.forEach((p, i) => {
      const [px, py] = P(p);
      ctx.fillStyle = i === 0 ? "#fff" : color; ctx.strokeStyle = color; ctx.lineWidth = Math.max(2, w / 150);
      ctx.beginPath(); ctx.arc(px, py, Math.max(4, w / 45), 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    });
    ctx.restore();
  }

  // ---------- 旅のまとめカード（SNSで共有する画像） ----------
  async function summaryCard(trip, spotNames, thumbs) {
    const W = 1080, H = 1350;
    const c = document.createElement("canvas"); c.width = W; c.height = H;
    const g = c.getContext("2d");
    const font = (px, bold) => `${bold ? "bold " : ""}${px}px system-ui, -apple-system, "Hiragino Sans", "Noto Sans JP", sans-serif`;
    g.fillStyle = "#f7f8f5"; g.fillRect(0, 0, W, H);
    g.fillStyle = "#2f6f4f"; g.fillRect(0, 0, W, 230);
    g.fillStyle = "#fff"; g.font = font(44, true); g.fillText("穴場さんぽ", 60, 90);
    const [y, mo, d] = trip.id.split("-").map(Number);
    g.font = font(64, true); g.fillText(`${trip.regionName}さんぽ`, 60, 180);
    g.font = font(36); g.textAlign = "right"; g.fillText(`${y}年${mo}月${d}日`, W - 60, 90); g.textAlign = "left";

    // 数字3つ
    const stats = [["歩いた距離（目安）", km(trip.dist || 0)], ["行ったスポット", `${trip.spots.length}か所`], ["写真", `${trip.photos}枚`]];
    stats.forEach(([label, val], i) => {
      const x = 60 + i * 330;
      g.fillStyle = "#fff"; g.fillRect(x, 270, 300, 170);
      g.fillStyle = "#5b6b62"; g.font = font(28); g.fillText(label, x + 24, 320);
      g.fillStyle = "#1f2a24"; g.font = font(64, true); g.fillText(val, x + 24, 405);
    });

    // 足あと
    g.fillStyle = "#fff"; g.fillRect(60, 480, 960, 440);
    g.fillStyle = "#5b6b62"; g.font = font(28); g.fillText("足あと", 84, 525);
    drawFootprints(g, trip.points, 80, 540, 920, 360);

    // 行ったスポット
    g.fillStyle = "#1f2a24"; g.font = font(32, true);
    const names = spotNames.slice(0, 4).join("・") + (spotNames.length > 4 ? ` ほか${spotNames.length - 4}か所` : "");
    if (names) g.fillText(names.length > 30 ? names.slice(0, 29) + "…" : names, 60, 980);

    // 写真（最大4枚）
    const imgs = await Promise.all(thumbs.slice(0, 4).map(t => createImageBitmap(t.blob).catch(() => null)));
    imgs.filter(Boolean).forEach((im, i) => {
      const s = 225, x = 60 + i * 245, yy = 1020;
      const k = Math.max(s / im.width, s / im.height), sw = s / k, sh = s / k;
      g.drawImage(im, (im.width - sw) / 2, (im.height - sh) / 2, sw, sh, x, yy, s, s);
    });

    g.fillStyle = "#5b6b62"; g.font = font(28);
    g.fillText("#穴場さんぽ　まだ知らない場所へ。", 60, H - 60);
    return new Promise(r => c.toBlob(r, "image/jpeg", 0.9));
  }

  return { addPoint, addThumb, measure, compare, nextMilestone, km, drawFootprints, summaryCard, distM };
})();
