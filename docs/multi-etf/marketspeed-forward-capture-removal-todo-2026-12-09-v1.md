# MARKETSPEED定刻取得の撤去TODO

2026年12月9日登録。これは将来の撤去作業を忘れないためのTODOであり、現時点では実行しない。

## 実行条件

- 正式登録した実市場runの126予定営業日が終了している。
- 予定終了後の監査・照合が完了し、追加取得が不要と確認できている。
- 実行中の録画・CSV保存処理がない。
- 撤去前にユーザーへ確認する。

上流の品質ゲートを通過できず実市場runを開始しないと決定した場合も、保存済み証拠を監査してから同じ撤去手順を使う。観測漏れや成績を理由に126日を延長しない。

## 撤去手順

- [ ] `launchctl print gui/$(id -u)/com.yuki.stock-pj.marketspeed-forward-capture` で状態と最終実行回数を記録する。
- [ ] 最終runのmanifest、CSV、録画、取得時刻、SHA-256、停止理由を監査し、撤去記録から参照する。
- [ ] `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.yuki.stock-pj.marketspeed-forward-capture.plist` で登録を解除する。
- [ ] `~/Library/LaunchAgents/com.yuki.stock-pj.marketspeed-forward-capture.plist` を削除する。
- [ ] `~/Applications/StockPJMarketspeedCapture.app` を削除する。
- [ ] `launchctl print` が対象ラベルを見つけないことと、次の15:25に起動しないことを確認する。
- [ ] 撤去日時、最終実行、削除対象、確認結果を新しい監査JSONへ保存する。
- [ ] 関連文書の状態を「撤去済み」へ更新し、`git diff --check` と関連テストを実行する。

## 保持するもの

撤去時も、リポジトリ内の実装・設定・テスト、`data/raw/marketspeed-*` のCSV・録画・manifest、`data/results/` の監査結果、標準出力・標準エラーログは自動削除しない。原本と監査証跡の削除はこのTODOの範囲外とする。

実注文、デモ注文、資金移動、パスキー操作は撤去作業にも含めない。コミット・プッシュは別途指示がない限り行わない。
