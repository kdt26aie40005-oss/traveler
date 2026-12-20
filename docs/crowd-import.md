# 外部の情報の取り込み（段階3a：模擬データでの練習）

設計：「さんぽ道 混雑情報収集・穴場判定 設計案 第4版」の②③④⑤の6。
段階3aでは、**模擬（作り物）のデータだけ**で、取り込みの流れ全体（取得 → 形をそろえる → 結び付け → 確認 → 承認）を動かします。
本物の情報源からの取り込み（段階3b）・集計と地域パックへの反映（段階4）・穴場スコア（段階6）は、まだしません。

- ネットには接続しません。どのスクリプトにも、ネットにつなぐ部分はありません
- 口コミの本文・写真の位置（緯度・経度）・投稿者の名前は、どのファイルにも保存しません（投稿者は `h:` で始まる記号に変えます）
- 地域パック（`data/packs/`）・別名表（`crowd/aliases.csv`）・情報源の表（`crowd/sources.csv`）は、スクリプトが書き換えません

## 1. 保存先

取り込んだデータは `private-data/crowd/` に置きます（GitHub に上がりません）。
**段階3aでは、本番の保存先は作りません。** 練習は、名前が `-mock` で終わるフォルダで行います。

| 決まり | 内容 |
|---|---|
| 模擬の情報源 | id が `mock-` で始まる。**名前が `-mock` で終わる保存先にしか書けない** |
| 本物の情報源 | `-mock` の保存先には書けない。本番の `crowd/sources.csv` に `mock-` の情報源を入れると、点検（validate.py）で誤りになる |
| 記録の方法 | 模擬の取得は、`fetch_log.csv` の method が `mock` になる |

保存先の中身：

```
<保存先>/
  fetch_log.csv            取得の記録（後ろに足すだけ）
  raw/<情報源>/<取得のid>/  受け取ったファイルそのまま（同じフォルダがあれば止める）
  staging/                 承認前の行（後ろに足すだけ。承認しても消さない）
    spot_obs.csv・region_obs.csv・discovery_obs.csv・discovery_source_details.csv
    skipped.csv            行を作らなかった理由
    check_flags.csv        確認の印（check.py が作り直す）
  spot_obs.csv など        本体（承認した行。review.py --apply だけが書く）
  reviews.csv              承認の記録（後ろに足すだけ）
  unmatched.csv            スポットに結べていない行の一覧（作り直す）
  review_sheets/           確認用の表（毎回、新しい名前で作る）
  build/sources_status.csv 情報源ごとの状態（作り直す）
  backup/<日時>/            承認の前の写しと作業の記録（manifest.json）
  admin_observations.csv   管理者の現地の観察（人が書く。スクリプトは読むだけ）
```

## 2. 流れ（練習のしかた）

作業フォルダ（traveler）で、上から順に動かします。例の保存先は `private-data/crowd-mock` です。

```
python tools/crowd/init_store.py --store private-data/crowd-mock
python tools/crowd/fetch.py mock-museum --file tests/crowd/fixtures/import/museum.csv --store private-data/crowd-mock
python tools/crowd/normalize.py F20261220-001 --store private-data/crowd-mock
python tools/crowd/check.py --store private-data/crowd-mock
python tools/crowd/review.py --make --store private-data/crowd-mock
python tools/crowd/review.py --apply private-data/crowd-mock/review_sheets/review_20261220-01.csv --store private-data/crowd-mock --by 自分の名前
```

`F20261220-001`（取得の id）や表の名前は、前のスクリプトが画面に出すものを使います。
※ テスト用の `crowd/sources.csv` にある模擬の情報源は、テストの中だけで使います。本番の `crowd/sources.csv` には入れません。
そのため、上の流れを本番の `crowd/` で動かすと「sources.csv にない情報源です」と記録されて止まります（これが正しい動きです）。

### 2-1. 保存先を用意する（init_store.py）
フォルダと、見出しだけの CSV を作ります。**すでにあるファイルは開きません**（中身があってもなくても、そのまま）。

### 2-2. 取得と記録（fetch.py）
受け取ったファイルを、手を加えずに `raw/` に写し、`fetch_log.csv` に1行足します。

| result | 意味 |
|---|---|
| `ok` | 取り込んだ |
| `duplicate` | 前と同じファイル（sha256 が同じ）。保存もその先の処理もしない |
| `refused` | 取り込めない情報源。理由が note に入る（ファイルは保存しない） |
| `error` | ファイルが読めない・形が違う |

取り込めない情報源：sources.csv にない／status が active でない／利用条件を確かめた日（terms_checked_at）がない／
license_status が confirmed でない／API の情報源で api_status が available でない／読み方（adapter）がない。
段階3aの読み方は模擬（`tools/crowd/adapters/mock.py`）だけなので、本物の情報源はすべて `refused` になります。

### 2-3. 形をそろえる（normalize.py）
決まった形の行にして、スポットと結び付けてから `staging/` に足します（status は `pending` か `hold`）。

- 値・単位が読めない行は、捨てずに `hold`（保留）。取れなかった項目は行を作らない（0 にしない）
- 指標（metric）と単位は決まった物だけ（`common.py` の METRICS）
- **混雑への言及率（crowd_mention_rate）は参考用**。保存・承認はできますが、混雑の判定や穴場スコアには使いません
- 本文を分析した指標（crowd_mention_rate・positive_rate など）は、分析した件数が `review_min_text`（20件）より少なければ作りません。
  本物の情報源では、sources.csv が `license_status=confirmed` で、terms_note に「本文の分析：可」と書いてあるときだけ受け付けます
- 写真は外部の id で重複を除き、スポットごとに「枚数・投稿者の人数・最近5年の枚数」を数えます。ライセンスが空の写真は別の行で `hold`
- 同じ取得を2回処理しようとしたら止めます

### 2-4. 結び付け（match.py の中で使う）
| 順番 | 統計・口コミ・公式 | 写真 |
|---|---|---|
| 1 | spotKey（id） | 位置があれば一番近いスポット（300m 以内）＝ `geo` |
| 2 | 別名表（crowd/aliases.csv）＝ `alias` | spotKey ＝ `id` |
| 3 | 名前と位置（候補が1つで 300m 以内）＝ `name_geo` | 別名表 ＝ `alias` |
| 4 | — | 位置がないときだけ、名前（候補が1つ）＝ `name` |

どれでも決まらなければ `unmatched`。新しいスポットは作りません。
`python tools/crowd/match.py --store <保存先>` で、結べていない行の一覧（unmatched.csv）を作り直せます。
距離（300m）などの値は `crowd/params.csv` にあります（どれも設計書の仮の値。決めた人は「(未定)」）。

### 2-5. 確認（check.py）
まだ判断していない行に印を付けます（行そのものは変えません）。

`duplicate`（同じ値の重複）・`revision`（値の改訂）・`dup_external`（同じ写真を2回数えている）・
`old_reject`（5年より前）・`old`（2年より前）・`big_change`（前の期間から50%を超えて変化）・
`source_not_usable`（情報源が今は使えない）・`unmatched`・`reference_only`（参考用の指標）・`hold`

### 2-6. 確認用の表を作る（review.py --make）
`review_sheets/review_日付-番号.csv` を**毎回新しい名前で**作ります（今ある表は開きません）。
Excel で開き、`decision` 列に次のどれかを書いて、**「CSV UTF-8（コンマ区切り）」で保存**します。

| decision | すること |
|---|---|
| `approve` | 承認。スポットに結べていない行・使えない情報源の行は承認できない |
| `reject` | 却下（行は消さず、status を rejected に） |
| `hold` | 保留 |
| `rematch:<spotKey>` | 結び直し（例 `rematch:kamakura/hase`）。spot_key・match（manual）・match_score（1.0）だけを変える |

空欄の行は何もしません。`suggest` 列は目安です（自動では決めません）。

### 2-7. 承認を反映する（review.py --apply）
表に誤りが1つでもあれば、**何も変えずに**止めます。誤りがなければ、次のように1つの処理として書き換えます。

1. `.apply.lock`（承認の途中の印）を置く
2. 新しい中身を作り、変える前のファイルをすべて `backup/<日時>/` に写して、作業の記録（manifest.json）を残す
3. ファイルを置き換え、予定どおりの中身か確かめる
4. 印を消す

**途中で失敗したら、変えたファイルをすべて写しから元に戻します**（一部のファイルだけ変わった状態を残しません）。
変えてよいのは、決めた行の status（または結び直しの3つの列）だけです。ほかの行・列は変えず、行も消しません。
理由は `reviews.csv` に残ります。

## 3. 承認の途中で止まったとき（review.py --recover）

電源が切れたなどで `.apply.lock` が残ると、ほかのスクリプトは次のように止まります。

| スクリプト | 印があるとき |
|---|---|
| init_store・fetch・normalize・check・match・sources_status・review --make・review --apply | 何も読み書きせずに止まり、`--recover` を案内する |
| validate.py --obs-dir | 取り込んだデータを点検せず、誤りとして知らせる |

```
python tools/crowd/review.py --recover --store <保存先>
```

作業の記録（manifest.json）にある対象ファイル（本体4つと reviews.csv）だけを、写しから元に戻します。
保存先の外のファイルや、対象でないファイルの名前が記録にあれば、何もせずに止まります。何回動かしても同じ結果になります。

## 4. 情報源ごとの状態（sources_status.py）

```
python tools/crowd/sources_status.py --store <保存先>
```

情報源ごとに「今取り込めるか・できない理由・最後の取得の結果」を `build/sources_status.csv` と画面に出します。
`crowd/sources.csv` には何も書き足しません。

## 5. 人が書くファイル（読み込みと点検だけ）

| ファイル | 中身 | 点検 |
|---|---|---|
| `crowd/params.csv` | 取り込みに使う値（名前ごとに一番新しい版を使う） | 数で書いてあるか・必要な値がそろっているか |
| `crowd/ratings.csv` | 知名度（fame：0〜2）と魅力（appeal：0〜3）の評価。今は見出しだけ | 観点の名前・値の範囲・確認済みに要る項目 |
| `<保存先>/admin_observations.csv` | 管理者の現地の観察（混み具合 1〜5・過ごしやすさ） | ないときは「なし」と出すだけ（誤りにしない） |

観点の名前：
- fame：official_site・guidebook・model_course・search_trend・general_recognition
- appeal：scenery・history・culture・nature・art・architecture・experience・atmosphere・locality・learning

点検は `python tools/crowd/validate.py`（取り込んだデータも見るときは `--obs-dir <保存先>`）。

## 6. テスト

```
python -m unittest discover -s tests/crowd
```

模擬データは `tests/crowd/fixtures/import/` にあります。テストは一時フォルダ（名前が `-mock` で終わる）だけを使い、本番の保存先には触れません。
承認の処理は、置き換えの何番目で失敗しても・強制終了しても、対象のファイルがすべて元に戻ることを確かめています。
