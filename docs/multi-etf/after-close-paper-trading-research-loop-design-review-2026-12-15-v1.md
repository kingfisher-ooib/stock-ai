# 引け後仮想売買アプリ設計レビュー v1

## 判定

初版設計コミット `0b091f9` は安全境界と責任分離は妥当だったが、実装前に修正すべき9件の設計不整合があったため要修正とした。現行の設計書とトレーサビリティ表へ修正を反映した。

## 指摘と処置

| 指摘 | 処置 |
|---|---|
| モデル約定後に企業行動を処理していた | 寄付前の権利・分割・単位basis処理を先行し、退出、予約済み買付、終値評価の順へ変更 |
| 日付別lockで日付横断chainが分岐し得た | experiment ID・mode単位の大域lock、global sequence、expected tail CASを追加 |
| MODEL_FILLEDと建玉生成が別遷移だった | fillは現金と建玉、closeは建玉除去と現金と損益を各1イベントで原子的に適用 |
| readinessが判断日だけを対象にしていた | 特徴計算に使う61営業日全体の順序付き日付・bar・尺度・企業行動hashを必須化 |
| 既存compute_featuresのvolume_ratioと定義が衝突した | 既存値を不使用とし、当日除外の`prior20_volume_ratio`へ分離 |
| 始値だけを101%上限と比較していた | 5bp加算後の`modeled_effective_price`を上限・現金予約と比較し、始値と別保存 |
| renameによる上書き可能性があった | fsync済み一時ファイルからhard linkで確定名を排他的公開し、通常renameを禁止 |
| EVENT_BLOCKEDが終端で建玉を失い得た | `POSITION_EVENT_BLOCKED`を保有維持サブ状態とし、RESOLUTIONで復帰 |
| code SHAの構成が未定義だった | 対象ファイルのバイトSHA、Python・依存版を含むsource manifestを定義し、実行前後に照合 |

## レビュー後の状態

設計指摘は文書上解消した。これは実装完了、AC合格、MARKET_OBSERVATION開始許可を意味しない。初期実装は引き続き`SYNTHETIC_REHEARSAL`だけを対象とする。
