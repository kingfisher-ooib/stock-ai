# J-Quants Free日足1営業日追加と再監査

2026-11-30（日本時間）。事前固定した取得計画 `data/results/jquants-free-increment-plan-2026-11-30-v1.json` に従い、2026-09-07の5候補についてFreeで利用可能な日足APIを各1回呼び出した。5回ともHTTP 200、各1行、再試行0回。認証情報を原本・ログに保存していない。JPX過去株価PDFの自動取得は行っていない。

原本はGit管理外の `data/raw/jquants-free-increment-20261130T015507171846Z/`。各ファイルのSHA、取得時刻、銘柄・日付、未調整OHLCV、重複・カレンダーをオフラインで再検査した。正式な監査結果は `data/results/jquants-free-increment-audit-2026-11-30-v2.json`。元の索引・原本を残して新索引、coverage、readiness、ウォームアップ再監査、未取得日チェックリストを別版で作成した。

注意：最初に作成した `data/results/jquants-free-increment-audit-2026-11-30-v1.json` は、作成時刻より後の監査境界 `02:00 UTC` を指定したため無効とする。削除・上書きせず保持し、後続の索引・readinessには使用していない。v2は実際の再監査時刻を使用した。

各候補の固定期間698営業日について、原本のある日数は492→493日、固定期間の未取得は206→205日。追加ウォームアップは各60日未取得のままで、合計未取得は各266→265日、5銘柄合計1,330→1,325銘柄日。新たな1日分は原本の形式・整合を確認したもので、独立した価格・出来高の一次資料照合、当時の公開時刻、企業行動、費用や約定条件の確認ではない。

新readinessの原本・登録証拠62件を再監査し、研究停止入口では5銘柄・450枠を全除外した。主な結果は `data/results/swing-fixed-period-coverage-2026-11-30-v1.json`、`data/results/readiness-with-extra-warmup-2026-11-30-v1.json`、`data/results/missing-observation-checklist-2026-11-30-v1.json`、`data/results/market-research-preflight-2026-11-30-v6.json`。

関連pytest 51成功・0失敗。全体テストは前回の1235成功・0失敗からコード変更がないため再実行していない。実市場を含む残り14項目は変わらない。実データの戦略損益評価、実注文、デモ注文、有料API利用、資金移動なし。
