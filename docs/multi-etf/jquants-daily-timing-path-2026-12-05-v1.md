# J-Quants日足経路の固定判断時刻適合性監査

2026年12月5日時点。J-Quants公式「提供データの更新タイミング」を原本保存し、株価四本値の日次更新が固定戦略の同日16:00 JST判断に間に合うかを監査した。

公式表は株価四本値を日次、更新時刻を「16:30頃」と案内する。これは16:00より後であり、「頃」は時刻保証でもない。そのため、J-Quants日足は同日16:00判断入力へ使用せず、時刻基準を後ろへ変更しない。今回APIは呼び出しておらず、有料契約もしていない。

原本は `data/raw/manual-jquants-update-schedule-20261205-v1/` に保存した。HTML SHA-256は `e48bd8c47c98e5b987d7964dd9f519fd79e6e20a8eb569a3323fce965d724933`、manifest SHA-256は `04295a5a3bf53cb263f2985692c689a309c2b7dc812d78afa5828253faffae8c`。取得時刻は原本取得の監査情報であり、過去の公開時刻には読み替えない。

監査結果は `data/results/jquants-daily-observation-timing-audit-2026-12-05-v1.json`（SHA-256 `d3375cbc46b2547b5590985bf35e7a7b936e2ff2aff6cbd89b5b0ffb45a50184`）。状態は `PATH_NOT_TIMELY_FOR_FIXED_DECISION`、観測読込・状態初期化・アダプター呼出し・注文・認可run・損益runはすべて0。

この結果を必須接続したフォワード開始登録v4は `data/results/market-forward-start-registration-2026-12-05-v4.json`（SHA-256 `3270ebeefee0090ef591aa1cfe129003a0d0cd37ba7d54328e7fe1b380ff000d`）。経路IDと公表関係の組合せを固定し、適時フラグ、注文、指標、損益の後付けを異常系で拒否する。

JPX日報（翌営業日）とJ-Quants日足（16:30頃）の無料公式経路はいずれも固定16:00判断に間に合わない。D4.2の候補経路監査として記録するが、「判断時刻に間に合う実データ経路」は確認できていないため、小項目完了には数えない。
