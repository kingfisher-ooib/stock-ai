# Free日足の追加取得・監査（2026-12-01）

事前登録した計画 `data/results/jquants-free-increment-plan-2026-12-01-v1.json` に従い、2026-09-08の日足を5銘柄について無料APIから各1回取得した。全5回がHTTP 200で各1行、再試行0回。原本と取得時刻・SHAはGit管理外の `data/raw/jquants-free-increment-20261201T034736802195Z/` に保存した。認証情報は記録していない。[プラン仕様](https://jpx-jquants.com/ja/spec/data-spec)と[レート上限](https://jpx-jquants.com/ja/spec/rate-limits)を取得前に再確認した。

原本の時刻、SHA、コード、日付、未調整OHLCVとカレンダーをオフライン再監査した。結果は `data/results/jquants-free-increment-audit-2026-12-01-v1.json`。固定索引v7と新しいcoverage・readinessを別版で作成し、元の索引・記録は変更していない。今回の1日は、独立した価格・出来高照合や過去時点の利用可能性を証明しない。

固定期間698営業日中、各銘柄の原本取得済みは493→494日、固定期間不足は205→204日。開始前追加60日を含む不足は各264日、5銘柄合計1320銘柄日。停止用preflight `data/results/market-research-preflight-2026-12-01-v1.json` は証拠66件を再検査し、5候補・450比較枠を全除外した。実市場の損益計算は0件。

エンジン接続を再確認したところ、現行 `Snapshot` と `run_swing_v4_gated` は合成専用の型と出所検証を前提としており、実市場資料をそのまま渡せない。実市場用の検証済み入力契約・日付別執行条件・エンジンへの接続は未完了であり、合成フラグの付替えで代用しない。残り14項目は変わらない。関連pytest56成功・0失敗。実注文・デモ注文・有料API・資金移動なし。
