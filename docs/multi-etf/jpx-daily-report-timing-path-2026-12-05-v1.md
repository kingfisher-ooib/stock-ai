# JPX日報経路の固定判断時刻適合性監査

2026年12月5日時点。JPX「東京証券取引所日報 ご利用の手引き」を原本保存し、固定戦略の同日16:00 JST判断に間に合う日足経路かを監査した。

公式案内は、日報を「立会日の翌営業日に掲載」とし、相場表には個別銘柄の四本値・売買高等を掲載すると明記する。したがってJPX株式相場表は日次OHLCVの事後照合には使用できるが、同じ立会日の16:00 JST判断入力には間に合わない。

原本は `data/raw/manual-jpx-daily-report-guide-20261205-v1/` に保存した。HTML SHA-256は `c19fbf99c94bb21f8869c46d47701b9dc1bd4fc1d50c6b2e0575ed4d04e3648c`、manifest SHA-256は `67e96e8f8ae7af8beb3fce54b6f5da3075d8c3d2380439ab971c1b85b14171ed`。

監査結果は `data/results/jpx-daily-report-observation-timing-audit-2026-12-05-v1.json`（SHA-256 `3a465a460a067c24c4716225f9e02051fac029ff039a7c46f2ae865f9766c96a`）。状態は `PATH_NOT_TIMELY_FOR_FIXED_DECISION`、観測読込・状態初期化・アダプター呼出し・注文・認可run・損益runはすべて0。

この結果を必須接続したフォワード開始登録v3は `data/results/market-forward-start-registration-2026-12-05-v3.json`（SHA-256 `ae52c30f9f2fb4a75319bf2a7c4baf43623b6a83e20abd72be2c237f201397c5`）。JPX日報経路を適時経路へ昇格せず、観測・執行より前に停止する。

D4.2の候補経路監査として記録するが、「判断時刻に間に合う実データ経路」は確認できていないため、小項目完了には数えない。
