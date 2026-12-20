# 外部の情報の取り込み（段階3a：模擬データでの練習）

設計：「さんぽ道 混雑情報収集・穴場判定 設計案 第4版」の②③④⑤の6。
段階3aでは、**模擬（作り物）のデータだけ**で、取り込みの流れ全体（取得・形をそろえる・結び付け → 確認 → 承認）を動かします。
本物の情報源からの取り込み（段階3b）・穴場スコア（段階6）は、まだしません。
承認済みのデータの集計（段階4a。開発用）は [crowd-aggregate.md](crowd-aggregate.md) にあります。

- ネットには接続しません。どのスクリプトにも、ネットにつなぐ部分はありません
- データベース・有料のサービス・サーバーは使いません。保存は今までどおり CSV です
- 地域パック（`data/packs/`）・別名表（`crowd/aliases.csv`）・情報源の表（`crowd/sources.csv`）は、スクリプトが書き換えません

## 0. 元データ・個人情報を保存しない方針（2026-12-20 決定）

外部の情報の元データや個人情報は、基本的に保存しません。**次の物は、保存先のどのファイルにも残しません。**

| 保存しない物 | どう扱うか |
|---|---|
| 受け取ったファイルの原本 | 保存先に写さない（`raw/` フォルダも作らない）。直接読んで、記憶の中で形をそろえる |
| 口コミの本文 | 読み方（adapter）の段階で読まずに捨てる |
| 投稿者名・投稿者の id（ハッシュにした物も含む） | 投稿者の人数を数えるのに記憶の中で使うだけ |
| 写真の位置（緯度・経度） | スポットとの結び付けに記憶の中で使うだけ |
| 写真ごとの URL・写真の id（external_id） | この取得の中での重複除きに記憶の中で使うだけ |
| 原本の場所（raw_path・raw_reference） | 原本がないので書かない |

設計の列（`fetch_log.csv` の raw_path、`discovery_source_details.csv` の external_id・author_id・source_url・raw_reference）は、
形を変えないために**列は残して、いつも空欄**にします。値が入っていると、点検（validate.py）が誤りにし、承認（review.py）も止まります。

**残す物**（個人情報ではなく、管理に要る物）：

| 残す物 | 理由 |
|---|---|
| 集計した数（枚数・投稿者の人数・件数・割合など）、期間、spotKey、結び方、状態 | 段階4で使う |
| 取得の記録（日時・情報源・ファイル全体の sha256・大きさ・読み方・行数・結果） | 同じファイルの二重取り込みを防ぐ。sha256 から中身は戻せない。ただし、同じファイルを持っている人なら、そのファイルが取り込まれたかを照らし合わせられる（保存先は GitHub に上げない private-data なので、小さいリスクとして受け入れる） |
| 写真1枚ごとのライセンス名・公開日（`discovery_source_details.csv`） | 数えてよい写真かの確認 |
| 結べなかった行の「対象名」（場所の名前） | 管理者が結び直すため |

### 設計書第4版からの変更点

| 設計書第4版（または段階3aの計画） | 変更後（2026-12-20・21） |
|---|---|
| ④の1・2：受け取ったファイルを手を加えずに `raw/<情報源>/<取得のid>/` に保存する | 保存しない。`raw/` は作らない。fetch_log の raw_path は空欄 |
| ④の3：保存した原本を読んで形をそろえる（取得と別の手順） | 取得と一続きの処理にした（`fetch.py` だけで staging まで進む。`normalize.py` は部品） |
| ⑤の6：写真ごとに external_id・author_id（ハッシュ）・source_url・raw_reference を残す | 4つとも空欄。ライセンス名・公開日だけを残す |
| ⑤の6：写真の参照で「どの写真を数えたか」を後から確かめる | 写真の id と URL を残さないので、**後から確かめることはできない**（数と、ライセンス名・公開日だけが残る） |
| ⑤の6：口コミの参照は Place ID（場所の id）だけを残す | 今は口コミの参照でも external_id を空欄にしている（段階3aでは口コミの参照行を作らないので影響はない）。Place ID を残すかは、**段階3b以降で決め直す** |
| 取得をまたいで写真の重複を除く | この取得の中だけで除く（写真の id を残さないため） |
| contributor_count（投稿者の人数） | **取得単位の人数**。別の取得の人数と足し合わせると、同じ人を2回数えることがある。photo_count・photo_recent_count も同じ（行の note に「取得単位の数」、確認の印に `per_fetch`）。この3つは写真1枚ずつの行（record=photo）からだけ数え、集計済みの値の行（record=obs）では受け付けない（skipped.csv に理由。2026-12-21 決定） |
| 段階3aの計画（2026-12-20 承認）：結べなかった写真は、原本の位置を見直して結び直せる | 位置を残さないので、場所の名前（または「位置が遠い」「位置なし」）だけを見て結び直すか、却下する |
| ④の2：fetch_log の列（rows_spot・rows_region・rows_unmatched） | rows_spot と rows_unmatched はスポットの統計（spot_obs）だけを数え、写真・口コミ・公式（discovery_obs）は**新しい列** rows_discovery・rows_unmatched_discovery に分けた（2026-12-21 決定。2-2 の表） |
| ④の1〜3：取得・保存・形をそろえるは、それぞれ後ろに書き足す | staging の各ファイルと fetch_log を、承認と同じ仕組みで**1つの処理**として書き換える（2026-12-21 決定。2-2） |

### 受け取ったファイル・一時ファイルについて

- **受け取ったファイル（`--file` で渡す物）は、スクリプトは消しません。** 保存先の外の物を操作しないためです。中身も変えません。
  取り込みが終わって要らなくなったら、**ご自分で消してください**（画面にも案内が出ます）。
- 通常は一時ファイルを作りません（記憶の中だけで処理します）。
  これから一時ファイルが要る読み方を足すときは、保存先の `tmp/` に作り、成功しても失敗しても最後に消します（`common.temp_dir`）。
- 電源が切れる・強制終了するなどで処理が途中で止まると、`tmp/` に一時ファイルが残ることがあります。
  次に `fetch.py` を動かしたときの最初に消します。残っているあいだは、`validate.py --obs-dir` が注意として知らせます。
- **ファイルを消しても、ディスクから完全に消し去ることは保証できません**（Windows の普通の削除は、中身を上書きしません）。
  本物の個人情報を含むファイルは、できるだけ作らない・受け取ったら早めに消す、で扱ってください。

## 1. 保存先

取り込んだデータは `private-data/crowd/` に置きます（GitHub に上がりません）。
**段階3aでは、本番の保存先（`private-data/crowd/`）に取り込みの結果を書きません**（`validate.py --unresolved-out` が作り直す
`build/unresolved_regions.csv` などの点検の出力を除く。これは段階2からある出力で、取り込みとは関係ありません）。練習は、名前が `-mock` で終わるフォルダで行います。

| 決まり | 内容 |
|---|---|
| 模擬の情報源 | id が `mock-` で始まる。**名前が `-mock` で終わる保存先にしか書けない** |
| 本物の情報源 | `-mock` の保存先には書けない。本番の `crowd/sources.csv` に `mock-` の情報源を入れると、点検（validate.py）で誤りになる |
| 記録の方法 | 模擬の取得は、`fetch_log.csv` の method が `mock` になる |

保存先の中身：

```
<保存先>/
  fetch_log.csv            取得の記録（後ろに足すだけ。原本の場所 raw_path は空欄）
  staging/                 承認前の行（後ろに足すだけ。承認しても消さない）
    spot_obs.csv・region_obs.csv・discovery_obs.csv・discovery_source_details.csv
    skipped.csv            行を作らなかった理由（元の行番号と理由だけ）
    check_flags.csv        確認の印（check.py が作り直す）
  spot_obs.csv など        本体（承認した行。review.py --apply だけが書く）
  reviews.csv              承認の記録（後ろに足すだけ）
  unmatched.csv            スポットに結べていない行の一覧（作り直す）
  review_sheets/           確認用の表（毎回、新しい名前で作る）
  build/sources_status.csv 情報源ごとの状態（作り直す）
  backup/<日時>-apply01/    承認の前の写しと作業の記録（manifest.json）
  backup/<日時>-fetch01/    取得の前の写し（staging/… と fetch_log）と作業の記録（staging に書いた取得だけ）
  admin_observations.csv   管理者の現地の観察（人が書く。スクリプトは読むだけ）
  （tmp/                   一時ファイル。通常はない。残っていれば次の fetch.py が消す）
```

`raw/` はありません。あれば点検（validate.py --obs-dir）が誤りにします。

## 2. 流れ（練習のしかた）

作業フォルダ（traveler）で、上から順に動かします。例の保存先は `private-data/crowd-mock` です。

```
python tools/crowd/init_store.py --store private-data/crowd-mock
python tools/crowd/fetch.py mock-museum --file tests/crowd/fixtures/import/museum.csv --store private-data/crowd-mock
python tools/crowd/check.py --store private-data/crowd-mock
python tools/crowd/review.py --make --store private-data/crowd-mock
python tools/crowd/review.py --apply private-data/crowd-mock/review_sheets/review_20261220-01.csv --store private-data/crowd-mock --by 自分の名前
```

表の名前は、前のスクリプトが画面に出すものを使います。
※ テスト用の `crowd/sources.csv` にある模擬の情報源は、テストの中だけで使います。本番の `crowd/sources.csv` には入れません。
そのため、上の流れを本番の `crowd/` で動かすと「sources.csv にない情報源です」と記録されて止まります（これが正しい動きです）。

### 2-1. 保存先を用意する（init_store.py）
フォルダと、見出しだけの CSV を作ります。**すでにあるファイルは開きません**（中身があってもなくても、そのまま）。`raw/` は作りません。

### 2-2. 取得・形をそろえる・結び付け（fetch.py。一続きの処理）
受け取ったファイルを直接読み、記憶の中で形をそろえてスポットと結び付け、`staging/` と `fetch_log.csv` に足します。

- 処理の最初に `.apply.lock`（途中の印）を置き、終わったら外します。印がすでにあれば、何もせずに止まります（2つ同時には動かせません）
- staging の各ファイルと fetch_log は、承認と同じ仕組み（`tools/crowd/txn.py`）で**1つの処理**として書き換えます。
  新しい中身を全部作ってから、変える前のファイルを `backup/<日時>-fetch01/` に写して置き換えます。
  途中で失敗したら、staging も fetch_log も全部元に戻ります（一部のファイルだけ書かれた行や、半分だけ書かれた行は残りません）
- 断った・重複・エラーのときは、fetch_log に記録を1行足すだけです（staging は変えません）。ファイル1つだけの置き換えは、それだけで
  「足す前」か「足した後」のどちらかになり途中の形が残らないので、**写し（backup）は作りません**。処理のあいだ印を置くこと、
  Excel で開いていたときに元のまま止まることは同じです

| result | 意味 |
|---|---|
| `ok` | 取り込んだ（staging まで進んだ） |
| `duplicate` | 前と同じファイル（ファイル全体の sha256 が同じ）。その先の処理はしない |
| `refused` | 取り込めない情報源。理由が note に入る |
| `error` | ファイルが読めない・形が違う・形をそろえる途中で止まった（staging には何も書かない。note には誤りの種類だけを残し、元の値は書かない） |

取り込めない情報源：sources.csv にない／status が active でない／利用条件を確かめた日（terms_checked_at）がない／
license_status が confirmed でない／API の情報源で api_status が available でない／読み方（adapter）がない。
段階3aの読み方は模擬（`tools/crowd/adapters/mock.py`）だけなので、本物の情報源はすべて `refused` になります。

fetch_log の行数の列（2026-12-21 決定）：

| 列 | 意味 |
|---|---|
| rows_spot | staging に足した spot_obs（スポット単位の混雑の統計）の行数 |
| rows_region | staging に足した region_obs（地域単位）の行数 |
| rows_unmatched | spot_obs のうち、スポットに結べなかった行数 |
| rows_discovery | staging に足した discovery_obs（写真・口コミ・公式）の行数（設計書から足した列） |
| rows_unmatched_discovery | discovery_obs のうち、スポットに結べなかった行数（設計書から足した列） |

行を作らなかった物（形が違う・件数が足りないなど）は数えず、`staging/skipped.csv` に理由を残します。
前の形（新しい2列がない）の fetch_log.csv がある保存先では、「列が設計と違います」で何も書かずに止まります。

取得の記録（fetch_log.csv の result=ok）がない取得の行が staging にあると、check.py が `no_fetch_log` の印を付けます。
取得は1つの処理になったので、手で CSV を書き換えたときくらいしか起きません。この行は承認・結び直しができません（2-5）。

形をそろえるときの決まり：
- 値・単位が読めない行は、捨てずに `hold`（保留）。取れなかった項目は行を作らない（0 にしない）
- 指標（metric）と単位は決まった物だけ（`common.py` の METRICS）
- **混雑への言及率（crowd_mention_rate）は参考用**。保存・承認はできますが、混雑の判定や穴場スコアには使いません
- 本文を分析した指標（crowd_mention_rate・positive_rate など）は、分析した件数が `review_min_text`（20件）より少なければ作りません。
  本物の情報源では、sources.csv が `license_status=confirmed` で、terms_note に「本文の分析：可」と書いてあるときだけ受け付けます
- 写真は、この取得の中だけで写真の id による重複を除き、スポットごとに「枚数・投稿者の人数・最近5年の枚数」を数えます（取得単位の数）。
  ライセンスが空の写真は別の行で `hold`。写真1枚ごとに、ライセンス名と公開日だけを `discovery_source_details.csv` に残します

### 2-3. 結び付けの順番（match.py）
| 順番 | 統計・口コミ・公式 | 写真 |
|---|---|---|
| 1 | spotKey（id） | 位置があれば一番近いスポット（300m 以内）＝ `geo` |
| 2 | 別名表（crowd/aliases.csv）＝ `alias` | spotKey ＝ `id` |
| 3 | 名前と位置（候補が1つで 300m 以内）＝ `name_geo` | 別名表 ＝ `alias` |
| 4 | — | 位置がないときだけ、名前（候補が1つ）＝ `name` |

どれでも決まらなければ `unmatched`。新しいスポットは作りません。位置は結び付けに使うだけで、書き残しません。
`python tools/crowd/match.py --store <保存先>` で、結べていない行の一覧（unmatched.csv）を作り直せます。
距離（300m）などの値は `crowd/params.csv` にあります（どれも設計書の仮の値。決めた人は「(未定)」）。

### 2-4. 確認（check.py）
まだ判断していない行に印を付けます（行そのものは変えません）。

`duplicate`（同じ値の重複）・`revision`（値の改訂）・`old_reject`（5年より前）・`old`（2年より前）・
`big_change`（前の期間から50%を超えて変化）・`source_not_usable`（情報源が今は使えない）・`unmatched`・
`reference_only`（参考用の指標）・`hold`・`no_fetch_log`（記録のない取得の行）・`per_fetch`（取得単位の数）

写真の id を残さないので、別の取得で同じ写真を数えていないかは確かめられません。

### 2-5. 確認用の表を作る（review.py --make）
`review_sheets/review_日付-番号.csv` を**毎回新しい名前で**作ります（今ある表は開きません）。
Excel で開き、`decision` 列に次のどれかを書いて、**「CSV UTF-8（コンマ区切り）」で保存**します。

| decision | すること |
|---|---|
| `approve` | 承認。スポットに結べていない行・使えない情報源の行・取得の記録がない行（`no_fetch_log`）は承認できない |
| `reject` | 却下（行は消さず、status を rejected に） |
| `hold` | 保留 |
| `rematch:<spotKey>` | 結び直し（例 `rematch:kamakura/hase`）。spot_key・match（manual）・match_score（1.0）だけを変える。取得の記録がない行はできない |

空欄の行は何もしません。`suggest` 列は目安です（自動では決めません）。
目安は、`no_fetch_log`・`old_reject`・`duplicate` の印があれば `reject`、`unmatched`・`source_not_usable`・`hold` の印があれば `hold` です。

### 2-6. 承認を反映する（review.py --apply）
表に誤りが1つでもあれば、**何も変えずに**止めます。保存しない列に値がある行（前の作りで作った行など）があるときも止めます。
誤りがなければ、次のように1つの処理として書き換えます。

1. `.apply.lock`（途中の印）を置く（表を読む前に置くので、読んでいるあいだに取得が割り込むことはありません）
2. 新しい中身を作り、変える前のファイルをすべて `backup/<日時>-apply01/` に写して、作業の記録（manifest.json）を残す
3. ファイルを置き換え、予定どおりの中身か確かめる
4. 印を消す

**途中で失敗したら、変えたファイルをすべて写しから元に戻します**（一部のファイルだけ変わった状態を残しません）。
変えてよいのは、決めた行の status（または結び直しの3つの列）だけです。ほかの行・列は変えず、行も消しません。
理由は `reviews.csv` に残ります。backup に写すのは本体と reviews.csv だけなので、保存しない情報は backup にも入りません。

**CSV を Excel などで開いたまま**取得や承認をすると、Windows では置き換えができず（PermissionError）、
「〇〇 を書き換えられませんでした。Excel などのアプリでファイルを開いていないか確かめ、閉じてからもう一度実行してください（変更はすべて元に戻しました）」と出て止まります。
このときも全部元に戻り、印も外れています。ファイルを閉じてから、もう一度動かしてください。

## 3. 承認・取得の途中で止まったとき（review.py --recover）

電源が切れたなどで `.apply.lock` が残ると、ほかのスクリプトは次のように止まります。

| スクリプト | 印があるとき |
|---|---|
| init_store・fetch・check・match・sources_status・review --make・review --apply・aggregate（段階4a） | 何も読み書きせずに止まり、`--recover` を案内する |
| validate.py --obs-dir | 取り込んだデータを点検せず、誤りとして知らせる |

```
python tools/crowd/review.py --recover --store <保存先>
```

作業の記録（manifest.json）にある対象ファイルだけを、写しから元に戻します。対象は次の11個だけです。

- 本体：spot_obs・region_obs・discovery_obs・discovery_source_details、reviews.csv
- 取得：staging/ の spot_obs・region_obs・discovery_obs・discovery_source_details・skipped、fetch_log.csv

- 保存先の外を指す名前（`..` や絶対パス）や、対象でない名前が記録に1つでもあれば、**1つも戻さずに**止まります
- 作業の記録が壊れている（読めない・形が違う）ときも、何もせずに止まり、手で確かめるよう案内します
- 置き換える前のまま（置き換えに失敗したファイルなど）のファイルには触りません
- 何回動かしても同じ結果になります
- 取得の記録1行だけを書く途中で止まったとき（写しを作らない場合）は、印を外すだけです。fetch_log.csv は足す前か足した後の形で、壊れていません
- 仕組みを `txn.py` に移す前（commit 94073d6 まで）の作業記録も同じ形なので、そのまま戻せます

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

点検は `python tools/crowd/validate.py`（取り込んだデータも見るときは `--obs-dir <保存先>`。
`raw/` がないか・保存しない列が staging・本体・backup のどこでも空か・一時ファイルが残っていないか、も確かめます）。

## 6. テスト

```
python -m unittest discover -s tests/crowd
```

模擬データは `tests/crowd/fixtures/import/` にあります。架空の投稿者名・写真の id・写真の URL・位置・口コミの本文を、わざと入れてあります。
テストは、それらが保存先のどのファイル（CSV・JSON・backup・一時ファイル。どのフォルダも除かない）にも残らないことを確かめます。
テストは一時フォルダ（名前が `-mock` で終わる）だけを使い、本番の保存先には触れません。受け取ったファイルが変わらず消えないことも確かめます。
承認と取得の処理は、置き換えの何番目で失敗しても・強制終了しても・Excel で開いたままでも、対象のファイルがすべて元に戻ることを確かめています（`test_txn.py`・`test_check_review.py`）。

## 7. 未対応・仮の値

| # | 内容 | 今の扱い |
|---|---|---|
| 1 | 承認・却下した行を取り消す手順がない | 確認用の表には「承認待ち」と「保留」の行だけが出る。承認・却下した行の判断を変える手順は作っていない |
| 2 | match_score の値は仮の値 | 位置で結んだとき＝距離から計算（`max(0.5, 1 − 距離 ÷ match_radius_m ÷ 2)`）、名前と位置＝0.9、名前だけ＝0.7、id・別名表・手で結び直し＝1.0。設計書に式はなく、段階3aで決めた仮の値 |
| 3 | 名前のスポットから遠い位置の写真 | 推測で結ばず「結べない（unmatched）」にしている（位置があるのに名前のスポットから match_radius_m より遠いとき） |
| 4 | 本物の情報源は取り込めない | 読み方（adapter）が模擬（mock）しかないので、本物の情報源はすべて refused になる（段階3bで情報源ごとに足す） |
| 5 | 古い backup を片付ける仕組みがない | 承認と、staging に書いた取得（result=ok）のたびに `backup/<日時>-apply01/`・`-fetch01/` が1つ増え、消さない。中身は保存しない情報を含まない CSV だけ |
| 6 | staging が大きくなったときの重さ | 取得のたびに、staging の各ファイルと fetch_log を全部読み、後ろに足した新しい中身を全部記憶の中で作り、全部書き直し、元の中身を backup に全部写す。staging が大きくなるほど、時間・記憶（メモリ）・backup のディスクが増える（承認も本体で同じ）。staging は承認しても行を消さないので、増え続ける。段階3aの模擬データでは問題にならない。本物のデータで大きくなったら、staging を取得ごとのファイルに分ける・承認済みの行を別に移すなどを検討する |
