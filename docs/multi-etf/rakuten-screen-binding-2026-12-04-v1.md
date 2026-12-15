# MARKETSPEED画面証拠のCSV結合監査

ユーザー提供のMARKETSPEED for Mac画面2枚を、git管理外の原本としてSHA-256固定し、1306・1321の2024年1〜8月CSVへ結合した。画面には両銘柄とも `東証P`、`日々`、`修正株価`、検索範囲 `2024-05-01`〜`2024-05-31` が表示されている。口座情報も含むため、PNG原本は `data/raw/` にのみ保存し、再配布対象にしない。

## 可視行の照合

各画面から明瞭に読める2024年5月13日〜31日の15営業日、合計30銘柄日を転記し、固定済みCSV原本と再照合した。出来高は30/30行で完全一致した。画面のOHLCは `修正株価` 表示であり、1306はCSV価格を10で除して0.1円単位へ切り捨て、1321は100で除して0.1円単位へ切り捨てた値と30/30行で一致した。したがって、対象CSVと画面の銘柄対応、および可視行におけるCSVが修正前スケールであることを強く裏付ける。

監査結果は [rakuten-screen-binding-2026-12-04-v1.json](../../data/results/rakuten-screen-binding-2026-12-04-v1.json)、原本索引は [rakuten-screen-source-index-2026-12-04-v1.json](../../data/results/rakuten-screen-source-index-2026-12-04-v1.json)。統合readinessは [rakuten-readiness-integrated-2026-12-04-v3.json](../../data/results/rakuten-readiness-integrated-2026-12-04-v3.json) に再生成した。

## 実行器への接続

市場研究入口へ画面原本索引とSHA-256を必須入力として追加し、入口内部でPNG、画面manifest、CSV manifest、CSV原本を再監査する。接続結果は [market-research-rakuten-screen-bound-2026-12-04-v8.json](../../data/results/market-research-rakuten-screen-bound-2026-12-04-v8.json)。固定450比較枠はすべて除外、許可run 0、損益計算0である。

## 認証しない事項

- スクリーンショットはCSV保存ボタンの実行を記録していないため、画面とCSVの暗号学的な出力操作結合ではない。
- 画像撮影時刻と既存CSVの実出力時刻は不明。
- 出来高の単位、立会内・ToSTNeT等の対象範囲は不明。
- 可視30行以外の価格基準を画面だけで認証しない。
- 1306・1321の2024年5月のJPX月間出来高差の原因を推定せず、値も修正しない。
- 個別停止履歴と個別日OHLCVの独立認証は未完了で、実市場品質ゲートを通さない。

14項目は6/14、小項目は30/42のまま。これは既存の未確認を縮小する証拠強化であり、完了条件の緩和ではない。
