# 株式ETF研究の作業方針

- 対象はローカルの過去データ検証と仮想取引のみ。実注文、デモ注文、有料APIは別途明示的な許可があるまで行わない。
- 現資金10万円、1取引損失予算100円を暫定基準とする。売買単位、ギャップ、約定ずれを反映し、実行不能な注文を利益に数えない。
- 銘柄、仮説、パラメータ、費用、開発期間、評価期間を成績確認前に固定する。試行履歴と失敗結果を残し、既視期間を未使用の評価期間と呼ばない。
- 評価は費用控除後の期待値、プロフィットファクター、シャープレシオ、不確実性、最大ドローダウン、期間外での再現性を確認する。件数不足や未計算指標は未確認・算出不能と明示する。
- ローカルAIは仮説と反証の検討に使い、数値計算と採否はPythonで照合する。省コストのため比較数と再試行を先に制限する。
- 日次OHLCから日中の約定価格や5分足の損切り順序を捏造しない。企業行動、分配金、売買単位変更、スプレッド、手数料、スリッページをデータに応じて扱う。
- FXプロジェクトのコード・データ・結果を暗黙に流用しない。

## Autonomous Execution Policy

- Work autonomously until all acceptance criteria are met.
- Minimize intermediate progress updates.
- Do not pause between implementation phases.
- Continue with testing, debugging, and verification.
- Resolve non-critical issues independently.
- Ask for approval only when strictly necessary.
- Provide one consolidated final report.
- Never claim completion without verification.
