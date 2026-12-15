# Free日足の2営業日追加と停止理由

2026-11-26（日本時間）。既存のFree利用許可に基づき、事前登録した2026-09-01〜09-02を5候補について取得した。期間・候補は成績ではなく、固定期間内の未取得日と12週間遅延から決定した。JPX過去日足PDFの自動取得は行っていない。

[Freeの日足提供期間](https://jpx-jquants.com/ja/spec/data-spec)と[毎分5回の制限](https://jpx-jquants.com/ja/spec/rate-limits)を確認。最大5リクエスト、開始間隔13秒以上、再試行0、追加ページ取得0で事前登録。5銘柄すべてHTTP200で各2行。原本、取得時刻、URL、SHA、計画、collectorとオフライン監査スクリプトはGit管理外の `data/raw/jquants-free-increment-20261125T225801244334Z/` に保存。キー・ヘッダーは保存していない。

原本を既存監査器で再読込し、SHA・コード・対象営業日・未調整OHLCV・重複・欠損と旧snapshotとの重複を照合した。5銘柄×2日＝10行が追加され、各銘柄の固定期間rawは488→490日、不足は210→208日となった。開発開始前の追加warmup不足60日を加えると各268日。独立価格照合は各1日のまま。warmupの60日は11月23日の原本再監査から継承し、今回別途warmupを新規取得していない。

成果物：

- `data/results/jquants-free-increment-plan-2026-11-26-v1.json`
- `data/results/jquants-free-increment-audit-2026-11-26-v1.json`
- `data/results/swing-source-snapshot-index-v4.json`
- `data/results/swing-fixed-period-coverage-2026-11-26-v5.json`
- `data/results/incremental-coverage-blockers-2026-11-26-v1.json`

旧readiness v11に記録された37件以上の参照を照合したところ、`scripts/audit_swing_readiness.py` と `tests/test_readiness_audit.py` が、その後のユーザー作業によって旧SHAから変更されていた。旧成果物や変更を上書きせず、今回の結果は独立した差分報告として保存した。旧readinessの全証拠を今回再監査済みとは扱わない。差分の旧・現SHAはblockers JSONへ記録した。

原本10行とcoverage更新の監査成功。アプリコード変更なしのためpytestは再実行していない。直前は866成功・0失敗。売買単位・分割・分配金・当時の公表時刻・現金利用日・費用・執行条件・実市場契約は引き続き未完了。新規取得した価格行は単位・権利履歴の完全性や約定配分を証明しない。

実市場損益計算・実注文・デモ注文・有料API・資金移動・AI呼出し0。過去の撤回済み予備計算は維持。採用戦略なし。変更は未コミット。残項目14／20。
