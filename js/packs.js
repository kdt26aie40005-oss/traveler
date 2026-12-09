// 地域パック（機能5）：行き先のデータを旅行前にダウンロードし、電波がなくても使えるようにする
// - 一覧（data/packs/index.json）から選んでダウンロードし、スマホの中（IndexedDB）に保存
// - 消えても、もう一度ダウンロードすれば元に戻る
const Packs = (() => {
  const BASE = "data/packs/";
  const OLD_DAYS = 180;   // データの時点からこれより日数がたったら「古いかもしれない」と表示

  // 配信している地域の一覧（電波がないときは null）
  async function catalog() {
    try {
      const r = await fetch(BASE + "index.json", { cache: "no-cache" });
      if (!r.ok) return null;
      return (await r.json()).packs || [];
    } catch (e) { return null; }
  }

  // 中身が地域パックの形になっているか（壊れたデータを保存しないように）
  function valid(p) {
    return p && typeof p.id === "string" && typeof p.name === "string" && Array.isArray(p.spots) && p.spots.length
      && p.base && typeof p.base.lat === "number" && Array.isArray(p.center);
  }

  async function download(entry) {
    const r = await fetch(BASE + entry.file, { cache: "no-cache" });
    if (!r.ok) throw new Error("ダウンロードできませんでした。電波のよい場所で、もう一度お試しください");
    const text = await r.text();
    let pack;
    try { pack = JSON.parse(text); } catch (e) { pack = null; }
    if (!valid(pack)) throw new Error("地域パックの中身が正しくありませんでした。時間をおいてお試しください");
    pack.downloadedAt = Date.now();
    pack.sizeKB = Math.round(new Blob([text]).size / 102.4) / 10;
    await Store.putPack(pack);
    return pack;
  }

  // 使う地域パック（選んでいる地域。なければ最初の1つ。1つもなければ null）
  async function current(state) {
    const all = await Store.listPacks();
    return all.find(p => p.id === state.settings.region) || all[0] || null;
  }

  // 新しい版があるか（一覧の updated が保存した物より新しい、または版の名前が違う）
  const newer = (entry, pack) => !!entry && !!pack && (entry.updated > (pack.updated || "") || (!!entry.version && entry.version !== pack.version));

  function dateJa(ymd) {
    if (!ymd) return "不明";
    const [y, m, d] = ymd.split("-").map(Number);
    return d ? `${y}年${m}月${d}日` : `${y}年${m}月`;
  }
  const isOld = pack => !!pack.updated && (Date.now() - new Date(pack.updated).getTime()) / 86400000 > OLD_DAYS;

  return { catalog, download, current, newer, dateJa, isOld, list: () => Store.listPacks(), remove: id => Store.deletePack(id) };
})();
