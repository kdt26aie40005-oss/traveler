// 電波がなくても開けるようにするための仕組み（Service Worker）
const VERSION = "v0.16.0";
const APP = "app-" + VERSION;
const TILES = "tiles";
const FILES = [
  "./", "index.html", "css/style.css", "js/app.js", "js/crowd.js", "js/store.js", "js/packs.js", "js/fair.js", "js/chara.js", "js/trips.js", "js/prep.js", "js/gacha.js", "js/game.js", "js/predict.js", "js/survey.js",
  "manifest.webmanifest", "privacy.html", "terms.html", "css/doc.css", "icons/icon.svg", "icons/icon-192.png",
  "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css",
  "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"
];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(APP).then(c => c.addAll(FILES.map(f => new Request(f, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys =>
    Promise.all(keys.filter(k => k !== APP && k !== TILES).map(k => caches.delete(k)))
  ).then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET") return;

  // 地図の画像：一度見た場所は保存しておき、電波がなくても表示
  if (url.hostname === "cyberjapandata.gsi.go.jp") {
    e.respondWith(caches.open(TILES).then(async c => {
      const hit = await c.match(e.request);
      if (hit) return hit;
      try {
        const res = await fetch(e.request);
        if (res.ok) c.put(e.request, res.clone());
        return res;
      } catch (err) { return Response.error(); }
    }));
    return;
  }

  // アプリ本体：ネットを先に試し、だめなら保存した物を使う
  // no-cache：ブラウザに残った古いファイル（最大10分）を使わず、毎回サーバーに新しい版がないか確かめる
  const fresh = url.origin === location.origin ? { cache: "no-cache" } : {};
  e.respondWith(
    fetch(e.request, fresh).then(res => {
      if (res.ok && (url.origin === location.origin || url.hostname === "unpkg.com")) {
        const copy = res.clone();
        caches.open(APP).then(c => c.put(e.request, copy));
      }
      return res;
    }).catch(() => caches.match(e.request, { ignoreSearch: true }))
  );
});
