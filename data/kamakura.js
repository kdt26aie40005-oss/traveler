// 地域パック（デモ用）：鎌倉
// ※位置はおおよそ。人気度(pop)・営業時間などはデモ用の仮の値です。
window.REGION = {
  id: "kamakura-demo",
  name: "鎌倉",
  version: "デモ 2026-12",
  base: { name: "鎌倉駅", lat: 35.3190, lng: 139.5506 },
  center: [35.3210, 139.5520],
  zoom: 14,
  // type: shrine(神社) / temple(寺) / street(通り・街) / nature(自然・公園)
  // famous: 有名スポット / それ以外を「穴場」として扱う
  spots: [
    { id: "hachimangu", name: "鶴岡八幡宮", type: "shrine", famous: true, pop: 0.95, lat: 35.3259, lng: 139.5565, open: [6, 20], hatsumode: true,
      desc: "鎌倉を代表する神社。週末の昼前後はとくに混みやすい。", facilities: ["トイレ", "車いす（一部）"] },
    { id: "daibutsu", name: "高徳院（鎌倉大仏）", type: "temple", famous: true, pop: 0.95, lat: 35.3167, lng: 139.5357, open: [8, 17],
      desc: "大仏で有名なお寺。修学旅行や団体客が多い。", facilities: ["トイレ"] },
    { id: "hasedera", name: "長谷寺", type: "temple", famous: true, pop: 0.85, lat: 35.3126, lng: 139.5333, open: [8, 17], season: { 6: 1.6 },
      desc: "あじさいの季節は大変混む。海を見渡せる展望台がある。", facilities: ["トイレ", "休憩所"] },
    { id: "komachi", name: "小町通り", type: "street", famous: true, pop: 1.0, lat: 35.3207, lng: 139.5530, open: [10, 18],
      desc: "駅前の商店街。食べ歩きの人で午後は混雑しやすい。", facilities: ["トイレ（周辺）"] },
    { id: "meigetsuin", name: "明月院", type: "temple", famous: true, pop: 0.75, lat: 35.3361, lng: 139.5511, open: [9, 16], season: { 6: 1.8 },
      desc: "「あじさい寺」として知られる。6月は行列ができる。", facilities: ["トイレ"] },

    { id: "hokokuji", name: "報国寺", type: "temple", famous: false, pop: 0.45, lat: 35.3196, lng: 139.5729, open: [9, 16], season: { 11: 1.2, 12: 1.2 },
      desc: "竹の庭が美しいお寺。抹茶をいただける。朝が静か。", facilities: ["トイレ", "休憩所"] },
    { id: "jomyoji", name: "浄妙寺", type: "temple", famous: false, pop: 0.25, lat: 35.3201, lng: 139.5689, open: [9, 16],
      desc: "落ち着いた境内と茶室のあるお寺。", facilities: ["トイレ"] },
    { id: "sugimotodera", name: "杉本寺", type: "temple", famous: false, pop: 0.2, lat: 35.3218, lng: 139.5675, open: [8, 16],
      desc: "苔むした石段が印象的な、鎌倉で最も古いと伝わるお寺。", facilities: [] },
    { id: "kamakuragu", name: "鎌倉宮", type: "shrine", famous: false, pop: 0.3, lat: 35.3261, lng: 139.5651, open: [9, 16],
      desc: "八幡宮から歩いて行ける神社。比較的ゆったり。", facilities: ["トイレ"] },
    { id: "zuisenji", name: "瑞泉寺", type: "temple", famous: false, pop: 0.2, lat: 35.3290, lng: 139.5753, open: [9, 17], season: { 11: 1.3, 12: 1.3 },
      desc: "奥まった場所にある花の寺。紅葉の時期も比較的静か。", facilities: ["トイレ"] },
    { id: "goryo", name: "御霊神社", type: "shrine", famous: false, pop: 0.3, lat: 35.3133, lng: 139.5391, open: [8, 17],
      desc: "江ノ電が鳥居の前を走る小さな神社。", facilities: [] },
    { id: "kosokuji", name: "光則寺", type: "temple", famous: false, pop: 0.2, lat: 35.3144, lng: 139.5352, open: [8, 17],
      desc: "大仏・長谷寺のすぐ近くにある、花の多い静かなお寺。", facilities: [] },
    { id: "zeniarai", name: "銭洗弁財天", type: "shrine", famous: false, pop: 0.5, lat: 35.3260, lng: 139.5413, open: [8, 16.5],
      desc: "洞窟の湧き水でお金を洗う神社。坂道が多い。", facilities: ["トイレ"] },
    { id: "sasuke", name: "佐助稲荷神社", type: "shrine", famous: false, pop: 0.25, lat: 35.3237, lng: 139.5410, open: [8, 17],
      desc: "赤い鳥居が続く山あいの神社。足元に注意。", facilities: [] },
    { id: "genjiyama", name: "源氏山公園", type: "nature", famous: false, pop: 0.3, lat: 35.3263, lng: 139.5450, open: [0, 24],
      desc: "広い公園。ひと休みや子どもの遊び場に。", facilities: ["トイレ", "公園"] },
    { id: "jufukuji", name: "寿福寺", type: "temple", famous: false, pop: 0.15, lat: 35.3245, lng: 139.5503, open: [9, 16],
      desc: "駅から近いのに静かな参道。", facilities: [] },
    { id: "eishoji", name: "英勝寺", type: "temple", famous: false, pop: 0.25, lat: 35.3256, lng: 139.5490, open: [9, 16],
      desc: "竹林と花が楽しめるお寺。", facilities: ["トイレ"] }
  ]
};
