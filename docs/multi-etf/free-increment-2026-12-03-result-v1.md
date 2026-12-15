# 2026-12-03のFree日足取得と監査

事前登録した [取得計画](../../data/results/jquants-free-increment-plan-2026-12-03-v1.json) に従い、保守的な12週間境界経過後に2026-09-10の日足を5候補について各1回取得した。[Freeデータ範囲](https://jpx-jquants.com/ja/spec/data-spec)と[利用頻度上限](https://jpx-jquants.com/ja/spec/rate-limits)は事前に再確認した。5回ともHTTP 200、各1行、再試行なし。原本は `data/raw/jquants-free-increment-20261203T032655478458Z/` にGit管理外で保存し、manifest SHA-256は `bddb8ad2555f50a4b7922f2121ff61d0d22ef25084467580c65b0a8911bf2e16`。認証情報はログに保存していない。

[原本監査](../../data/results/jquants-free-increment-audit-2026-12-03-v2.json)で各銘柄の日付・OHLCV・原本SHAとカレンダーを再確認し、[新索引](../../data/results/swing-source-snapshot-index-v8.json)と[固定期間coverage](../../data/results/swing-fixed-period-coverage-2026-12-03-v1.json)を作成した。固定期間698営業日のうち原本取得済みは各銘柄494日から495日、未取得は204日から203日。これは各銘柄の1日分で、合計5銘柄日が追加されたことを示す。開始前ウォームアップ60日を含む不足は各263日、5銘柄合計1,315銘柄日。価格・出来高の独立照合や過去時点での利用可能性はこれだけでは証明されない。

最初に作成した `data/results/jquants-free-increment-audit-2026-12-03-v1.json` には実行時点より約14秒先のas-ofを誤指定したため、採用しない。ファイルは履歴として保持し、実時計を読んで新規作成したv2のみを後続の証拠に登録した。元の原本や過去の監査結果は変更していない。

[readiness新版](../../data/results/research-readiness-2026-12-03-v1.json)と[原本再監査](../../data/results/readiness-original-audit-2026-12-03-v1.json)を保存し、登録証拠70件を確認した。最新の分配・企業行動資料も使った[停止専用市場研究点検](../../data/results/market-research-free-increment-2026-12-03-v1.json)では、450枠全除外、実行許可0、損益計算0。実データの収益性評価は行っていない。

次の候補である2026-09-11は、全5銘柄で未取得であることをcoverageとカレンダーで確認し、[12月4日用の取得計画](../../data/results/jquants-free-increment-plan-2026-12-04-v1.json)に事前登録した。SHA-256 `9957324c9a43796973d3dfe82707f670954c323bc8e3b27b7ded2cff3bc29208`。実行可能時刻は2026-12-04 00:00 UTC（日本時間09:00）以降で、最大5要求、開始間隔13秒以上、失敗時停止、再試行なし。事前登録のみで取得はしていない。

関連pytest83件成功・0件失敗。実注文、デモ注文、有料API、資金移動なし。
