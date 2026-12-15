# J-Quants Free日足2営業日追加・原本再監査

2026-11-27（日本時間）。[Freeプランの利用可能期間](https://jpx-jquants.com/ja/spec/data-spec)と[毎分5回の上限](https://jpx-jquants.com/ja/spec/rate-limits)を確認した。UTCの12週間前以前で、固定研究期間内の未取得日だった2026-09-03〜09-04を、事前固定した5銘柄に対して取得。期間や銘柄は成績を参照せず、[事前取得計画](../../data/results/jquants-free-increment-plan-2026-11-27-v1.json)に固定した。最大5回、開始間隔13秒以上、再試行0、追加ページ取得0。全5回HTTP 200、各2行。JPX過去株価PDFの自動取得は行っていない。

原本、取得時刻、URL、SHA、計画、collectorとオフライン監査コードはGit管理外の `data/raw/jquants-free-increment-20261127T083145921201Z/` に保存。認証情報・HTTPヘッダーは保存しない。原本の銘柄・日付・SHA・重複・日足整合を再監査し、既存スナップショット索引を保持した新しい版でcoverageを再計算した。

| 各候補ETF | 固定期間の営業日 | 原本取得済み | 固定期間不足 | 追加ウォームアップ不足 | 合計不足 |
|---|---:|---:|---:|---:|---:|
|1475・1306・1321・1346・2558|698|492|206|60|266|

固定期間の取得済みは各490→492日、不足は208→206日。追加ウォームアップは別原本indexを再監査して各60日不足のまま。独立した一次資料の価格照合は各銘柄1営業日のままで、API原本が存在することを独立照合済みとは扱わない。5銘柄合計1,330銘柄日の不足が残る。

主な成果物：

- `data/results/jquants-free-increment-audit-2026-11-27-v1.json`
- `data/results/swing-source-snapshot-index-v5.json`
- `data/results/swing-fixed-period-coverage-2026-11-27-v6.json`
- `data/results/research-readiness-2026-11-27-v15.json`
- `data/results/readiness-originals-audit-2026-11-27-v1.json`
- `data/results/missing-observation-checklist-2026-11-27-v1.json`
- `data/results/readiness-with-extra-warmup-2026-11-27-v1.json`

readiness v15の登録証拠57件のSHAを確認し、固定日足coverageを原本から再計算して一致させた。監査結果は別ファイルに記録し、v15自身を自己認証したことにはしない。関連pytestは65成功・0失敗。価格以外にも売買単位・分割・分配金・当時の公開時刻・口座での現金利用・執行費用・約定条件が未確認。実データ損益計算・実注文・デモ注文・有料API・資金移動は0。採用戦略なし、未コミット、残14/20。
