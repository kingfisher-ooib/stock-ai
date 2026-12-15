# 株式ETF研究

**複数ETF研究の現在地（2026-11-23）：採用戦略なし、実データの収益性は未判定。** [銘柄別の開始条件・到達点・残資料の基礎報告](docs/multi-etf/readiness-report-2026-11-22.md)と以下の最新設計・実装記録を参照してください。v1の実データ比較は約定モデルの問題で停止し、v2は合成検証専用です。以下の過去研究と最新状態を区別します。

2026-12-01：ユーザー承認に基づく[開始条件の見直し](docs/multi-etf/research-policy-v3-2026-12-01.md)を記録し、[実装・資料・前向き観測の進捗](docs/multi-etf/progress-v3-2026-12-01.md)を分離しました。126予定営業日のフォワード計画は条件付きで事前固定したもので、開始日・実行許可はありません。旧14項目は引き続き未完了です。

実口座の入金記録を必要としない[仮想分配金の合成処理](docs/multi-etf/synthetic-scheduled-distribution-2026-12-01-v1.md)をv4実験へ接続しました。実市場の企業行動・支払日・費用の確認や実データの損益評価は未完了です。

2026-12-01：Free日足の追加取得は[固定計画と共通起動器](docs/multi-etf/free-increment-2026-12-01-plan-v1.md)を準備済みです。指定された提供境界前の取得は行っておらず、データ取得後も別途品質監査が必要です。

2026-12-01：[9月8日分の5銘柄を取得・原本監査](docs/multi-etf/free-increment-2026-12-01-result-v1.md)しました。価格等の独立照合や企業行動・費用は未確認で、実市場の比較枠は全除外のままです。

実市場原本の接続準備として、[実観測時刻を保持する日足入力](docs/multi-etf/observed-history-bridge-2026-12-01-v1.md)を追加しました。原本のSHAと取得時刻を確認して読み込み、判断時点で未取得の日足は渡しません。実市場エンジンへの接続や損益評価を許可するものではありません。

指標用の分割調整履歴はv3・v4と合成フォワードで共通化済みです。観測時刻付きの日足型にも対応しますが、市場の分割履歴・営業日・費用の検証と実市場への実行接続は未完了です。

観測済み日足を共通の履歴処理に渡す試験用ブリッジも追加しました。必要な営業日・判断時刻を検査しますが、カレンダーと分割宣言は未認証として扱い、実市場での実行許可にはなりません。

固定された期間の全履歴と開始前60営業日を、固定期間・ウォームアップの各原本索引から読み直してこのブリッジへ渡せます。欠損や判断時点より後の取得があれば停止します。結果は未認証の試験用データです。

部分的な企業行動の記録も原本のハッシュ・取得時刻と照合して履歴へ渡せます。記録が全分割を網羅することや、原本の記載内容を今回再抽出したことを意味しません。

合成v3・v4の[評価初日にA/B/Cの注文が作られない不具合](docs/multi-etf/first-session-order-fix-2026-12-01-v1.md)を修正しました。初日の注文を前営業日の確定情報で凍結し、ギャップも考慮します。実市場の評価は未実施です。

実装更新：[追加warmup原本とreadinessの接続](docs/multi-etf/readiness-extra-warmup-2026-11-26-v1.md)。固定期間と別indexを原本から再監査し、重複を避けて不足を更新します。全pytest877成功・0失敗、残14／20。

部分実装：[固定期間外warmup原本の登録・監査](docs/multi-etf/extra-warmup-inventory-2026-11-26-v1.md)。固定期間と二重計上せず原本を再検査します。現在は追加warmup 0/60日、全pytest872成功・0失敗、残14／20。

再監査：[最新日足coverageと旧SHA差分の整理](docs/multi-etf/readiness-reaudit-2026-11-26-v1.md)。明示的に差分を記録したv12で原本・証拠50件を再検査し、各銘柄の不足268日を確認。関連pytest60成功・0失敗、実市場評価は未許可。最新状態は `data/results/research-readiness-2026-11-26-v14.json`、残14／20。

データ更新（2026-11-26）：[Free日足2営業日分の追加監査](docs/multi-etf/free-increment-2026-11-26-v1.md)。各銘柄490日取得、固定期間208日＋開始前60日不足。旧readinessのコード参照2件は後続変更があり、今回の差分報告は旧報告の全再認証ではありません。残14／20。

実装更新：[合成v4のゲート停止理由保存](docs/multi-etf/v4-gate-stop-evidence-2026-11-26-v1.md)。市場条件の停止と実装エラーを区別し、子・親へ理由を記録します。全pytest866成功・0失敗、残14／20。

追加検査：[合成v4の買売を伴う親子統合](docs/multi-etf/parent-v4-trading-test-2026-11-26-v1.md)。ギャップ損失とゲート失敗時の共有枠消費を確認。全pytest864成功・0失敗、残14／20。

実装更新：[合成v4子実験と親台帳の接続](docs/multi-etf/parent-v4-rehearsal-2026-11-26-v1.md)。親固定枠・ゲート・コードSHAを照合し、v3入口への迂回を拒否します。全pytest862成功・0失敗、残14／20。

実装更新：[合成v4の子実験登録](docs/multi-etf/experiment-v4-registration-2026-11-26-v1.md)。ゲート条件・原本・コードをSHA固定し失敗/中断を保存します。全pytest857成功・0失敗、残14／20。共有親台帳は未接続です。

実装更新：[合成v4の売却・期末決済ゲート](docs/multi-etf/swing-v4-sell-gate-2026-11-26-v1.md)。不明な値幅・単位等で現金化前に停止します。全pytest849成功・0失敗、残14／20。実市場証拠と登録実行器接続は未完了。

実装更新：[合成v4の注文前ゲート接続](docs/multi-etf/swing-v4-order-gate-2026-11-26-v1.md)。v3を維持し、別版で買付前のルール・時点・上下限を必須検査します。全pytest845成功・0失敗、残14／20。実市場用・登録実行器への接続は未完了。

部分実装：[D2.2日付別注文形状の検査](docs/multi-etf/order-shape-preflight-2026-11-26-v1.md)。ルール・企業行動・上下限が未知なら停止します。全pytest834成功・0失敗、残14／20。

追加実装：[合成入口の費用ゲート](docs/multi-etf/execution-cost-gate-2026-11-25-v1.md)。固定費用条件を確認し、実市場スコープを拒否します。全pytest823成功・0失敗、残14／20。

追加検査：[費用条件のpreflight接続](docs/multi-etf/execution-cost-preflight-2026-11-25-v1.md)。合成ギャップ取引の往復費用を照合し、資料未確認を停止理由に反映します。全pytest820成功・0失敗、残14／20。

追加検査：[D2.3売却・期末決済の費用](docs/multi-etf/execution-cost-sell-2026-11-25-v1.md)。保有・単位・売指値と往復費用を検査し、合成期末決済と照合。全pytest805成功・0失敗、残14／20。

部分実装：[D2.3買付費用の内訳検査](docs/multi-etf/execution-cost-check-2026-11-25-v1.md)。費用二重計上と指値・拘束額超過を検査します。全pytest798成功・0失敗、残14／20。

実装更新：[D3.5合成比較レポートの検証](docs/multi-etf/comparison-report-validation-2026-11-25-v1.md)。合成の正・ゼロ・負と5方式×5設定を検査し、全pytest790成功・0失敗。残14／20。実市場評価は未実施です。

追加検査：[合成比較の非正損益判定](docs/multi-etf/comparison-assessment-2026-11-25-v1.md)。費用後0以下は不採用、正の合成結果も採用しません。D3.5は部分実装、残15／20。

実装更新：[合成比較結果のSHA紐付け](docs/multi-etf/bound-comparison-report-2026-11-25-v1.md)。子結果の改変を検出し、照合済み指標と算出不能理由を一覧化します。全pytest785成功・0失敗、残15／20。

実装更新：[比較枠の診断一覧と日付別ルール検査](docs/multi-etf/comparison-and-dated-rule-checks-2026-11-25-v1.md)。結果の証拠紐付けと市場ルールの意味監査は未完了。全pytest783成功・0失敗、残15／20。

実装更新：[停止理由の集約と台帳整合性修正](docs/multi-etf/preflight-summary-2026-11-25-v1.md)。未確認の分類を停止として列挙し、既存開始記録に不整合があれば新規開始を拒否します。全pytest769成功・0失敗。D1.5は部分実装、残15／20です。

実装更新（2026-11-25）：[D3.4の共有台帳・合成実行器接続](docs/multi-etf/rehearsal-runner-2026-11-25-v1.md)。開始後の入力/コード/条件照合と終端記録、失敗・中断の消費を接続しました。全pytest759成功・0失敗、残15／20。親登録付きの合成入口専用で、実市場リリースは未実施です。

実装更新：[D3.3の親研究共有450枠台帳](docs/multi-etf/trial-ledger-2026-11-24-v1.md)。合成リハーサルで同一枠再試行・並行開始・失敗/中断後の予算回復を防ぎます。全pytest746成功・0失敗、残16／20。実行器接続はD3.4に残り、実市場実行許可は0です。

実装更新：[D3.2の親研究登録](docs/multi-etf/parent-registration-2026-11-24-v1.md)。450枠の処置・除外理由・入力/コード/証拠SHAを固定し、上書きとID替え再登録を拒否します。全pytest734成功・0失敗、残17／20。実データ研究の登録・実行は未実施で、実行許可は0です。

実装更新：[D3.1の固定比較450枠](docs/multi-etf/comparison-matrix-2026-11-24-v1.md)。既存の5設定・5方式・3期間・6銘柄集合を重複なく列挙し、設定SHAと再現性を検査します。全pytest715成功・0失敗、D3.1完了で残18／20。枠生成のみで実行登録・損益計算・実行許可は0です。

実装更新：[HTML通知の行単位原本照合](docs/multi-etf/html-preflight-2026-11-24-v1.md)。1475・1321の保存済み通知2件を再照合しました。追加15件を含め全pytest705成功・0失敗。静的セル一致と市場事実・公開時刻の認定を区別し、残19／20（D1.2部分実装）です。

実装更新：[MAXIS確定通知PDFの原本照合](docs/multi-etf/pdf-preflight-2026-11-24-v1.md)。限定テンプレートの読取器を追加し、保存済み原本2件を照合しました。公開時刻は未確認のまま、実行許可falseを維持します。全pytest690成功・0失敗、残19／20（D1.2部分実装）。

実装更新：[D1.2のJSON抽出値照合](docs/multi-etf/extraction-preflight-2026-11-24-v1.md)。証拠preflightに接続し、同じ原本レコード内の銘柄・金額・単位を厳密照合します。追加19件を含め全pytest675成功・0失敗。意味・公開時刻の独立監査と他形式は残り、D1.2は部分実装、残19／20です。

実装更新：[M1の実市場証拠preflight契約](docs/multi-etf/market-preflight-contract-2026-11-24-v1.md)。D1.1の別スキーマ・厳格validatorを実装し、追加38件を含む全pytest656成功・0失敗。市場事実の意味監査は残り、全出力で実行許可falseです。残項目は19／20（完了D1.1）。

残詳細設計（2026-11-24）：[実市場入力・執行・全体試行管理・フォワードの決定表](docs/multi-etf/remaining-design-2026-11-24-v1.md)。4領域20項目に入出力・停止条件・受入条件と資料待ちを整理しました。次の実装はM1の実市場証拠preflight専用契約です。開始日・観測日数等の登録時必須値は未登録で、実市場実行許可は0のままです。

最新設計（2026-11-23）：[研究用の統合設計と完了条件](docs/multi-etf/integration-design-2026-11-23-v1.md)。7要求と6段階の実装順序、後日確定分配金と判断時点の情報の分離、資金拘束・原価・税引前/端数停止の扱いを整理しました。実市場用契約・市場資料の確認は未完了です。対応表は `data/results/integration-design-coverage-2026-11-23-v7.json`、最新状態は `data/results/research-readiness-2026-11-23-v11.json`。

分配金更新：[1346の2024年・2026年1月確定通知](docs/multi-etf/maxis-final-notice-audit-2026-11-24-v1.md)。既存の282円・368円と支払予定日を同時期の確定通知でも照合しました。最新分配台帳は `data/results/multiyear-distribution-evidence-2026-11-24-v6.json`（23件維持）。権利落ち日・公開時刻・実際の現金利用日は未確認です。

追加調査：[候補ETFの適用予定銘柄一覧](docs/multi-etf/etf-symbol-tick-assignment-2026-11-24-v1.md)。JPX別紙で1321・1346・2558の2025-05-07からの1口ETF表適用予定を確認し、1475の保存済み変更通知も整理しました。予定と実施済み履歴を区別し、一覧にない候補の適用表は推定していません。

照合更新：[呼値資料と既存実装の整理](docs/multi-etf/tick-evidence-reconciliation-2026-11-24-v1.md)。11月22日に確認済みの改定前一般運用を再参照し、直近記録の参照不足を補いました。現行表と既存関数32件一致、適用外日付3件拒否、呼値関連pytest45件成功。残るのは銘柄別のテーブル割当・変更履歴等です。

追加調査：[2025年ETF呼値改定の新旧対照表](docs/multi-etf/etf-tick-amendment-audit-2026-11-24-v1.md)。新条文の9価格区分を現行表と照合し一致しました。旧欄の数値は別条項への参照で省略されており、改定前表の確認は継続中です。

追加調査（2026-11-24）：[ETFの価格帯別呼値と2025年改定日](docs/multi-etf/etf-tick-table-audit-2026-11-24-v1.md)。公式原本3件を保存し、現行表16価格帯・境界4件・丸め算術4件をPythonで確認しました。改定前履歴と銘柄ごとの適用範囲は未完了で、エンジンへの適用と実データ損益計算は行っていません。

追加調査：[1321の東証売買単位・呼値変更通知](docs/multi-etf/1321-lot-tick-audit-2026-11-23-v1.md)。2026-10-05の1口→10口とTOPIX500呼値テーブルへの変更を公式HTMLで照合し、原本2件のSHAを保存しました。現物価格切替日・価格帯別呼値・全期間の履歴は未確認です。

追加実装：[不足日足の月別取得チェックリスト](docs/multi-etf/missing-observation-checklist-2026-11-23-v1.md)。原本再監査から5銘柄各270日、計1,350銘柄日の必要日を列挙します。重複と取引なし日を区別し、外部取得・損益計算は行いません。全pytestは618成功・0失敗。

最新の追加実装：[原本からの開始条件再監査CLI](docs/multi-etf/readiness-originals-audit-2026-11-23-v1.md)。明示指定したv10報告について証拠37件のSHAと日足coverageを再監査し、各期間の開始前60営業日を再計算しました。集計の改変や参照差し替え・合格への書き換えを拒否します。追加28件を含む全pytestは612成功・0失敗。日足の不足は各270日のままで、実市場リリースと実データ損益計算は行っていません。

分配金の時点監査：[見込額と確定額・不整合日程の記録](docs/multi-etf/distribution-revision-audit-2026-11-23-v1.md)。1346の2025年7月見込391円と確定390円を別版として保存しました。現行BlackRock日程PDFは見出し年と掲載年の不一致等があり、過去の権利日取り込みには使用していません。公開時刻は未確認、既存の権利・改訂台帳テスト27件成功。実データ損益は未評価です。

最新監査：[無料範囲の1営業日追加取得](docs/multi-etf/free-increment-acquisition-2026-11-23-v1.md)。2026-08-31の5銘柄5本を取得・原本監査し、各488営業日へ更新しました。固定期間の不足は各210日、開始前60日を含めると270日です。独立価格照合は各1日のままです。[開始条件の再点検](docs/multi-etf/market-readiness-reassessment-2026-11-23-v1.md)で整理した企業行動・分配金・実市場用契約等の未確認事項は残り、実データ損益は計算していません。

v3の基礎部品：[I1入力スキーマ](docs/multi-etf/v3-schema-implementation-2026-11-23-v1.md)、[I2権利口数・分配金改訂](docs/multi-etf/v3-entitlement-implementation-2026-11-23-v1.md)、[I3現金・支払・注文別資金拘束](docs/multi-etf/v3-cash-implementation-2026-11-23-v1.md)。入金による未収残高の減少、二重使用防止、前日注文への当日資金流用防止を合成確認しました。実市場用契約は未完了で、実データの入口は閉じたままです。

保有部品：[I4ポジション・原価・分割調整](docs/multi-etf/v3-positions-implementation-2026-11-23-v1.md)。現金との照合、保有からの売却数量決定、分割時の総原価保存、売却後の分配帰属を実装しています。

統合実行器：[I5合成専用実行器](docs/multi-etf/v3-orchestrator-implementation-2026-11-23-v1.md)。I1〜I4を接続し、前日注文・日次制限・保有期限・期末決済・D/R曲線と未知額停止を検証しています。

最新実装：[I6会計照合・指標・実験登録・CLI](docs/multi-etf/v3-evaluation-implementation-2026-11-23-v1.md)。日次/最終会計、D/Rリスク、期待値CI、固定ケース/予算、失敗・中断保存まで合成確認し、全584テスト成功。I1〜I6の合成基盤は接続済みですが、実市場用契約・不足資料・研究比較セット全体の登録は未完了です。pytest外の新規比較と実データ評価は0件です。

最新実装：[企業行動台帳の合成検証](docs/multi-etf/corporate-ledger-implementation-2026-11-22-v1.md)。直前引け口数・市場切替後口数・未収分配金・現金を分ける独立部品を追加し、全373テスト成功。既存エンジンへの接続は未実施で、同日イベントと実データの拒否を維持しています。適格な実データ評価は0件です。撤回した過去の予備計算は保存しています。

分配金の照合状況：[分割時の権利口数・同日イベントの停止検証](docs/multi-etf/split-entitlement-audit-2026-11-22-v1.md)。金額観察23件、発行者資料に権利落ち日の記載があるもの5件。支払開始日の記載12件・予定11件、口座での現金利用可能日は未確認です。[基準日訂正](docs/multi-etf/remaining-distribution-audit-2026-11-22-v1.md)と[支払予定日照合](docs/multi-etf/maxis-payment-audit-2026-11-22-v1.md)も保持しています。

個別株の銘柄選定を避け、まず指数連動ETFを1銘柄に固定して、ローカルの過去データと仮想取引だけで検証する独立プロジェクト。

## ローカルAI推論環境

この環境は研究用です。証券会社への接続、実発注、デモ口座への注文、資金移動は実装していません。日足によるローカルの仮想売買計算のみ行います。LLMはBUY/SELL/HOLDの候補だけを返し、決定的な`RiskEngine`が注文候補を審査します。候補を送るBroker Adapterは存在しません。モデルの一致やconfidenceは収益性の証拠ではありません。

`RiskEngine`の買い判定には、総資産とは別の`available_cash`が必要です。未指定・不正な残高では買い候補を拒否します。買い時の見積手数料も指定する場合は`estimated_buy_fee_yen`を往復手数料の範囲内で指定します。既存の単一銘柄・日次完結の研究計算では、ポジションを持たない時の現金として残高を渡します。これは証券会社の実際の買付余力を認証するものではありません。

### 構成

`src/stock_ai/ai`にMLX APIクライアント、TimesFM/Chronosラッパー、予測結果の共通形式、Ensemble、`ResearchPipeline`を置きます。パイプラインは同じ`as_of_index`で両予測器と特徴量を呼び、LLMの出力を必ずRisk Engineへ渡します。`features`は確定済みOHLCVからテクニカル指標を計算し、`risk`は売買候補を制限します。`data/raw`, `processed`, `predictions`, `trades`は今後のローカルデータ置き場です。DuckDBは導入済みで、Parquetへの保存形式はデータ取得と検証計画を固定してから決めます。

### セットアップ（macOS Apple Silicon）

Python 3.12と`uv`が使える場合：

```bash
cd /Users/yuki/dev/stock-pj
uv sync --extra dev --python 3.12
source .venv/bin/activate
```

このマシンでは`uv`を`.uv-bootstrap`に、Python 3.12を`.python`に用意しました。グローバル環境を変更せず再同期できます：

```bash
UV_PYTHON_INSTALL_DIR="$PWD/.python" .uv-bootstrap/bin/uv sync --locked --extra dev --python 3.12
source .venv/bin/activate
```

`uv`の再導入が必要なら公式手順でインストールしてください。`uv`が使えない環境だけ`python3.12 -m venv .venv`と`.venv/bin/pip install -e '.[dev]'`を使います。`.env.example`を必要に応じて`.env`へコピーします。秘密情報は不要です。

### モデル・ライセンス・容量

|役割|採用モデル|精度・実行|チェックポイント概算|ライセンス|
|---|---|---|---:|---|
|LLM|`mlx-community/Qwen3-30B-A3B-Instruct-2507-4bit`|4bit MLX/Metal|17.2 GB|Apache-2.0|
|TimesFM|`google/timesfm-2.5-200m-pytorch`|PyTorch MPS優先、CPU代替|約0.93 GB|Apache-2.0|
|Chronos|`amazon/chronos-2`|PyTorch MPS優先、CPU代替|約0.48 GB|Apache-2.0|

実行時メモリは重み容量だけでなくKV cache、トークナイザ、PyTorch、Metalのワーク領域を含むため変動します。Qwenは概ね18～30GB、TimesFMは約1～3GB、Chronosは約1～3GBを目安とし、同時実行時は合算してください。これは事前見積もりであり、実測値とは分けて扱います。TimesFM 3の重みは非商用・非本番の条件があるため採用せず、パッケージ`timesfm==3.0.2`内の2.5実装とApache-2.0の2.5重みを使います。

2026-11-15実測（M5 Pro/48GB、ウォーム状態）：Qwenサーバーの`vmmap`物理フットプリント17.9GB、100項目・291出力トークンの固定プロンプトで最初の出力まで0.431秒、生成約92.9トークン/秒。初回の17.2GBダウンロードは約15分。TimesFM 2.5とChronos-2の5点予測は両方`mps`で成功しました。QwenはMLX/Metalで実行されます。これらはダミー入力での動作・速度測定であり、予測精度や売買成績を示しません。

モデル名は`.env`の`MLX_MODEL`、`TIMESFM_MODEL`、`CHRONOS_MODEL`で設定します。TimesFM/Chronosラッパーはライセンス確認済みIDのみ受け付けます。変更する場合はライセンスとAPIの再確認が必要です。

### 起動・停止・検証

初回はモデル約17.2GBを取得するため、スクリプトがモデル名と概算容量を表示してから起動します。APIは`127.0.0.1:8080`のみにbindします。

```bash
bash scripts/start_mlx_server.sh
```

別のターミナルで：

```bash
source .venv/bin/activate
python scripts/smoke_test.py
python scripts/test_mlx.py
python scripts/test_timesfm.py
python scripts/test_chronos.py
python scripts/benchmark_mlx.py
python -m pytest -q
```

サーバー停止は起動ターミナルで`Ctrl-C`です。Smoke Testは実際にモデルをロードしダミーデータを推論します。初回実行ではダウンロード時間がかかります。サーバー未起動、GPU制限、モデル取得失敗などは`FAILED`と原因・推奨対処を表示します。

### モデル保存場所・削除

標準保存先は`~/.cache/huggingface/hub`です。`HF_HOME`を指定した場合は`$HF_HOME/hub`です。MLX、TimesFM、Chronosは各Hubのスナップショットに入ります。使用量と対象を確認してから削除してください：

```bash
du -sh ~/.cache/huggingface
.venv/bin/hf cache ls
```

サーバーや推論プロセスを停止した後、`hf cache rm model/mlx-community/Qwen3-30B-A3B-Instruct-2507-4bit`のように対象モデルだけを削除します。TimesFMやChronosも`model/google/timesfm-2.5-200m-pytorch`、`model/amazon/chronos-2`に置き換えます。現行Hubは実体を共通blobに置くため、個々の`models--...`ディレクトリに対する`du`は容量を過小表示することがあります。`HF_HOME`を変更した環境では同じ環境変数を設定して`hf cache`を使います。

### 検証上の制約と次の段階

特徴量は`as_of_index`までの確定足のみで計算します。予測入力もその時点までの履歴に限定し、予測値には生成時刻、対象時刻、モデル版、入力範囲を将来保存します。評価期間は調整期間より後ろに時系列で分け、調整に使った期間を未使用期間として再利用しません。分割・配当調整や市場カレンダーも当時知り得た情報で再現します。

今回の固定ベースラインは、約定・費用・Risk Engineの適用順序を明示できる小さなPython実装で計算しました。将来外部ライブラリに移すなら`backtesting.py`を候補とし、単一ETFの日足で同じ約定条件を再現できるか照合します。`vectorbt`は大量のパラメータ比較で探索過多を招きやすいため保留します。いずれも現在は未導入です。

### 1475日足の探索的検証

**以下は過去の研究記録です。** 旧日中エンジンは寄付を見た数量決定と日足安値による確実な損切り約定を仮定しており、未監査の実市場データを再計算しないよう既定で停止します。関連する旧損益・感度分析スクリプトも実行時に停止し、過去の結果ファイルを上書きしません。

入力のSHA-256を照合して、取得時刻・仮定した利用可能時刻・出所を持つParquetを作成します。実際に2024～2026年の各時点でYahooの後日修正済み日足を入手できたという意味ではありません。通常の`load_bars_as_of`は実際の取得時刻で制限し、過去検証では`historical_assumption`を明示します。

```bash
python scripts/build_1475_snapshot.py
python scripts/run_1475_baseline.py
```

条件を事前固定した探索結果は[計画](docs/research-plan-2026-11-15.md)と[結果](docs/1475-exploratory-results-2026-11-15.md)を参照。片道5bpでは開発313件・純損益−914.65円、後方135件・−774.76円でした。採用ルールは0件です。実データの全面照合と執行費用の確認前に、利益を見込める検証結果とは扱いません。

次の低コスト検証では、トレンド、トレンド内押し目、出来高確認モメンタムの3ルールだけを事前固定し、同一の約定・リスク条件で比較します。主条件は片道5bpで、開発区間の取引数30以上、純損益>0円、PF>1、1取引期待値95%区間の下限>0円をすべて満たす必要があります。2026年は既に結果を見た参考区間であり、未使用評価ではありません。

```bash
PYTHONPATH=src python scripts/run_1475_three_signal_screen.py
```

設計は[3シグナル比較](docs/superpowers/specs/2026-11-15-three-signal-screen-design.md)、保存結果は`data/results/1475-three-signal-screen-2026-11-15.json`です。固定手数料0円は口座コース未確認の仮定であり、通過しても新しい未使用期間なしに採用しません。

2026-11-15の固定実行では3ルールとも不合格でした。主条件5bpの開発区間は、トレンド313件・−914.65円・PF 0.69、押し目73件・+113.66円・PF 1.18、出来高モメンタム53件・−323.78円・PF 0.43。押し目の1取引期待値95%区間は−4.14～+8.40円で0をまたぎ、既視の2026年区間も36件・−1.22円・PF 1.00だったため採用しません。比較後の閾値変更は行っていません。

### 1475ペーパーフォワード検証

**旧方式は停止中です。** 日足だけで日中の損切り約定を確定し、寄付を見て数量を決める問題があるため、実データの記録・損益評価には使用できません。既存の状態とログは保存しており、旧記録スクリプトは更新前に停止します。以下は過去の操作記録であり、再開手順ではありません。合成fixture専用の明示的なテスト呼び出しは実市場の前向き実績になりません。

旧方式では固定スナップショットから次の取引日用判断を凍結していました。

```bash
PYTHONPATH=src python scripts/init_1475_paper_forward.py
```

旧入力のJSON形式は次のとおりです。`source_observed_at_utc`は実際に確認したUTC時刻として扱われ、対象日の16:00 JSTより前の時刻は拒否されます。

```json
{
  "bar_date": "2026-11-16",
  "open": 0,
  "high": 0,
  "low": 0,
  "close": 0,
  "volume": 0,
  "source_observed_at_utc": "2026-11-16T07:00:00+00:00",
  "provenance": "取得元とファイル名"
}
```

旧方式は対象日の16:00 JST以降の観測と前日判断の時刻を用いていましたが、その検査では実市場データや約定を認証できません。次の旧コマンドは現在、追記せずに停止します。

```bash
PYTHONPATH=src python scripts/record_1475_forward_bar.py --input /path/to/1475-2026-11-16.json
```

旧一括取込のCSV形式は次の6列です。

```csv
bar_date,open,high,low,close,volume
2026-11-16,400.0,403.0,399.0,402.0,100000
2026-11-17,402.0,405.0,401.0,404.0,120000
```

次の旧一括取込コマンドも現在は追記せずに停止します。

```bash
PYTHONPATH=src python scripts/import_1475_forward_bars.py \
  --input /path/to/1475-new-bars.csv \
  --observed-at 2026-11-17T08:00:00+00:00
```

旧ログのハッシュと内容は引き続き読み取れますが、新しい実市場の記録には継ぎ足しません。

状態は`data/paper/1475-state.json`、ハッシュチェーン付き監査ログは`data/paper/1475-journal.jsonl`に保存され、Git管理外です。重複・過去日付、OHLCV不整合、時刻なし、元データまたはログの改変を検出した場合は更新しません。保存途中で停止して状態とログが不一致になった場合も処理を止め、証拠を自動削除・修復しません。ハッシュは偶発的変更の検出用で、外部署名ではありません。設計は[ペーパーフォワード設計](docs/superpowers/specs/2026-11-15-paper-forward-design.md)を参照してください。

[JPX月次表との照合と費用条件](docs/1475-data-and-cost-audit-2026-11-15.md)では、34ファイル・689日を月次集計で比較し、価格2項目と出来高2項目の差を確認しました。2価格だけの修正では固定ルールの損益は変わりません。再実行は`PYTHONPATH=src python scripts/audit_jpx_monthly.py`と`PYTHONPATH=src python scripts/run_1475_data_repair_sensitivity.py`です。元データと元の探索結果は保持します。

後続のETF月間平均33ファイルと1月15日の日報で差分を3日に絞りました。再実行は`PYTHONPATH=src python scripts/audit_jpx_etf_quotes.py`と`PYTHONPATH=src python scripts/run_1475_ohlcv_repair_sensitivity.py`。7項目の候補修正では開発区間の損益が約0.66円悪化し、既視の2026年区間は変わりません。3月29日の高値・日別出来高は一次資料未確認で、元データは変更していません。

楽天証券のSOR注文では「寄付」「引け」を選べませんが、ゼロコースでも寄付・引け注文は東証に発注できると公式FAQに明記されています。既存バックテストは約定成立や価格を保証する試算ではありません。Risk Engineは往復手数料見積りを1取引損失枠から控除して数量を決めます。超割コースの5万円以下・片道55円を仮適用した結果は[費用監査](docs/1475-data-and-cost-audit-2026-11-15.md)と`data/results/1475-cho-wari-fee-gate-2026-11-15.json`を参照。再実行は`PYTHONPATH=src python scripts/run_1475_fee_gate.py`。口座コース・実約定費用は未確認です。

公式資料：[MLX-LM server](https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/SERVER.md)、[Qwen MLXモデル](https://huggingface.co/mlx-community/Qwen3-30B-A3B-Instruct-2507-4bit)、[TimesFM 2.5](https://huggingface.co/google/timesfm-2.5-200m-pytorch)、[Chronos-2](https://huggingface.co/amazon/chronos-2)、[TimesFMライセンス方針](https://github.com/google-research/timesfm/blob/master/README.md)。

## 現在地（2026-11-15）

- 最初の調査候補はTOPIX連動ETFの1475。銘柄選択は研究上の固定であり、買付推奨ではない。
- 東証公表の売買単位は10口。2026-11-11の日報終値407.8円なら1単位4,078円。これは資金10万円での最低売買額の概算に限る。
- 1取引の損失予算は100円（資金10万円の0.1%）を暫定的に引き継ぐ。ギャップや約定ずれで実損失が上回る可能性がある。
- 楽天証券のゼロコースはSOR（Rクロスを含む）の利用同意などの条件を満たせば現物委託手数料0円。超割コースは5万円以下の1約定55円。利用者の口座コース、売買スプレッド、約定ずれは未確認。
- 東証の無料日報で日次OHLC、ETF気配提示統計で日次の気配情報を確認できる。過去5分・10分足のBid/Askを取得したわけではない。
- 1475は2024-08-08に市場価格と売買単位が変わり、受益権分割の効力発生日は2024-08-13。無料Yahoo日足698行の品質監査で8月8・9日の価格が約10分の1、2025-10-24がOHLCV欠損と判明。`data/results/data-quality-2026-11-15.json`を参照。
- 東証の日報で3営業日を置換した研究用日足698行を `data/processed/1475-daily-split-normalized-2024-2026.csv` に作成。再生成は `python3 scripts/prepare_daily_1475.py`。置換以外の日足は未全面照合、過去Bid/Ask・実約定データもない。`data/results/cleaning-manifest-2026-11-15.json` を参照。
- ローカルQwenへの仮説依頼は1回だけで候補なし。「予測パターンは存在しない」という回答内の断定は根拠不足として採用しない。その後、Pythonで固定した単純ベースラインを探索的に1回検証したが赤字。採用ルール0件。

## 次の作業

2026-11-21時点の状態。1475単独の日中研究と複数ETFスイング研究は別の検証として扱う。どちらも採用戦略はない。

1. **新規日足とフォワード**：旧1475ペーパーフォワードの追記は停止中。資料・取得時刻・執行条件を監査し、新しい複数銘柄用の登録と観測期間を固定してから別途検討する。
2. **一次資料の照合**：1475の2024-03-29の高値・終値は[JPX原本で確認済み](docs/multi-etf/1475-20240329-audit.md)。同日の出来高と他の日足差分は未確認。JPX過去日報の手動取得資料で5候補のOHLCVと企業行動・分配金を照合し、原本のハッシュと取得時刻を残す。
3. **執行費用の確定**：楽天証券の現物手数料コース、寄付・引けの実際の気配と約定可能性を確認する。月次平均スプレッドは寄付時の実費用として流用しない。
4. **研究の再判定**：上記の品質ゲートを満たした銘柄だけ、固定済み[複数ETFスイング計画](docs/multi-etf/plan.md)で評価する。2026年の既視区間を未使用期間と呼ばず、利益・PF・期待値区間が未計算の間は採用しない。現在の詳細な不足項目は[最終研究記録](docs/multi-etf/research-record-2026-11-21-final.md)に記載。

## 出典

- [東証：1475の売買単位変更](https://www.jpx.co.jp/news/1030/20240722-01.html)
- [東証：日報](https://www.jpx.co.jp/markets/statistics-equities/daily/index.html)
- [東証：ETF気配提示・取引状況](https://www.jpx.co.jp/equities/products/etfs/quoting-data/index.html)
- [東証：月間相場表](https://www.jpx.co.jp/markets/statistics-equities/price/)
- [東証：ETF気配提示・取引状況](https://www.jpx.co.jp/equities/products/etfs/quoting-data/)
- [東証：2024年1月15日の日報](https://www.jpx.co.jp/english/markets/statistics-equities/daily/o4sio70000005r5s-att/stq_20240115.pdf)
- [東証：2024年4月1日の日報](https://www.jpx.co.jp/markets/statistics-equities/daily/mklp770000003i2z-att/stq_20240401.pdf)
- [ブラックロック：1475ファクトシート](https://www.blackrock.com/jp/individual/ja/literature/fact-sheet/1475-ishares-core-topix-etf-fund-fact-sheet-ja-jp.pdf)
- [楽天証券：現物取引手数料](https://www.rakuten-sec.co.jp/web/domestic/stock/commission.html)
- [楽天証券：SOR注文の基本ルール](https://www.rakuten-sec.co.jp/web/domestic/sor/rule/ground_rules.html)
- [楽天証券：ゼロコースの寄付・引け注文FAQ](https://www.rakuten-sec.co.jp/web/info/info20230831-03.html)

## 複数ETFスイング研究（2026-11-21）

1475/1306/1321/1346/2558候補に対する研究基盤を追加しました。現金、配分上限付き単純保有、固定したA（トレンド）/B（押し目）/C（ブレイクアウト）を比較できます。初期資金10万円、最大3銘柄、損失予算100円、最大ポジション5%を専用の`config/swing.yaml`に設定しています。

**現時点は採用戦略なし。監査済み日足・企業行動・分配金・執行費用が未整備のため、実データによる収益性評価は未実施です。** 150通りの合成実行は実装テスト専用です。既存1475の結果、AI構成、ペーパーフォワード状態は保持しています。

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q
PYTHONPATH=src .venv/bin/python scripts/run_multi_etf_swing.py --output /tmp/multi-etf-exclusions-new.json
PYTHONPATH=src .venv/bin/python scripts/run_multi_etf_swing.py --synthetic --output /tmp/multi-etf-synthetic-new.json
```

出力は上書き禁止です。再実行時は新しい出力名を使ってください。
[事前固定計画](docs/multi-etf/plan.md)、[候補調査](docs/multi-etf/investigation.md)、[結果・リスク・開発優先順位](docs/multi-etf/results.md)、[入力仕様](docs/multi-etf/input-schema.md)を参照してください。

実データ整備の追加進捗：JPX原本67ファイルから5候補の174価格区間・165気配統計を抽出、1475の2026年210営業日のカレンダー一致を確認しました。公式NAV履歴は取引所OHLCVと区別して保存しています。[取得結果・残る不足・再実行手順](docs/multi-etf/data-progress-2026-11-21.md)を参照してください。追加後のpytestは99成功・0失敗です。

続く監査で、内閣府祝日CSVとJPX休場規則から1475の全698営業日（2024〜2026年11月13日）の日付一致を確認しました。旧日報URLの404と過去株価原本の手動取得方針を記録し、ローカル原本登録機能を追加しています。[全期間カレンダー監査・手動取得が必要な資料](docs/multi-etf/daily-access-2026-11-21.md)を参照してください。テストは114成功・0失敗。実データ収益性評価は未実施です。

## 最終研究記録（2026-11-21）

[最終記録](docs/multi-etf/research-record-2026-11-21-final.md)を追加しました。

**結論: 採用戦略なし。実データによる収益性評価は未実施。**

5銘柄（1475/1306/1321/1346/2558）すべてが実データ検証の開始条件を満たさないため、判断材料が得られていない。利益が確認できないことは確認できていない。

追加で確認した事項:
- JPX月次スプレッド統計から5銘柄の月次平均スプレッド・出来高を抽出（`data/results/multi-etf-spread-inventory-2026-11-21.json`）
- 1306/1321の野村AM NAV CSVから分配金（NAV基準）を抽出（`data/results/multi-etf-distribution-inventory-2026-11-21.json`）
- 1321/1346は5%配分上限で1単位が購入できないことを確認
- 1475/1306/2558（分割後）は資金面で可能だが、日足データが未整備

次の優先課題は、JPXの日足原本を手動取得し、1475/1306/2558の2024-2026年の日足OHLCV・企業行動・分配金・執行コストを揃えることです。

2026-11-21追加：J-Quantsから2025-10-24の5候補の調整前OHLCVを取得し、OHLC全20項目がユーザー提供JPX資料と一致しました。[取得・照合記録](docs/multi-etf/jquants-20251024-crosscheck-2026-11-21-v1.md)に出来高・出所・原本SHAを記録しています。一日分の部分確認であり、全期間の評価開始条件は未達です。過去に品質検査を回避した予備損益の採否結論は[訂正記録](docs/multi-etf/invalid-preliminary-results-correction-v1.md)のとおり撤回し、収益性判断不能・採用戦略なしを維持します。

保存済みJ-Quants原本を、APIキーなしで再監査する[オフライン監査CLI](docs/multi-etf/offline-jquants-audit-2026-11-21-v1.md)を追加しました。SHA・時点指定・固定5候補・未調整OHLCV・JPX価格記録との一致を検査し、不備を補完せず拒否します。一日分の確認からバックテスト合格へ昇格させません。追加33ケースを含むpytestは150成功・0失敗です。

続いて[時点指定・合成指定の検査](docs/multi-etf/snapshot-guard-fix-2026-11-21-v1.md)を修正しました。企業行動・記録済み単位情報のknown_atがas-ofより後なら読み取りを拒否し、市場由来の入力にsyntheticフラグを付けただけでは品質検査を通過させません。追加14ケースを含む最新pytestは164成功・0失敗です。

[執行時の時点・単位検査](docs/multi-etf/execution-guard-fix-2026-11-21-v1.md)も修正しました。現金・単純保有・最終日・準備履歴の観測時刻を事前検査し、売買単位をまたぐ前日注文を失効させ、未対応の単位未満売却を損益に計上しません。追加26ケースを含む最新pytestは190成功・0失敗です。

[固定期間の原本監査カバレッジ](docs/multi-etf/fixed-period-coverage-2026-11-21-v1.md)を出力するCLIを追加しました。元の祝日・休場規則と登録日足原本を再検査し、各銘柄698営業日のうち本監査通過1日・未完了697日を日付付きで保存しています。これは他の既存資料が存在しないという意味ではありません。追加15ケースを含む最新pytestは205成功・0失敗です。

[複数日・ページ分割原本の監査](docs/multi-etf/range-audit-2026-11-21-v1.md)に対応しました。原本の存在、価格照合完了、配信元の約定なし、未取得を分けて記録し、原本が揃っただけではバックテスト合格にしません。追加32ケースを含む最新pytestは237成功・0失敗。追加の市場データ取得は未実施です。

その後、[J-Quants Free範囲の原本取得](docs/multi-etf/free-range-acquisition-2026-11-21-v1.md)を実施しました。2024-08-29～2026-08-28の各487営業日、5銘柄合計2,435本を取得し、期間内の欠損・全null・OHLCV不整合はありませんでした。固定研究期間では各211営業日が未取得。別JPX資料による価格照合完了は各1日のままで、企業行動・分配金・費用等の条件も未達のため損益評価は未実施です。最新pytestは245成功・0失敗。実キーは.envだけに置き、.env.exampleには保存しません。

分配金の追加照合（2026-11-22）：[一次資料の確認記録](docs/multi-etf/distribution-audit-2026-11-22-v1.md)。1475の2025年2月・8月、1346の7月、2558の6月・12月の確定額を保存した。権利落ち日など未確認項目を残し、実データの戦略損益評価は開始していない。

2025年の検証開始条件：[分配金8件の台帳と開始時の買付可能性](docs/multi-etf/validation-readiness-2026-11-22-v1.md)。既存の最大ポジション比率5%では、確認した単位を仮適用した場合、1475以外は2025年の全寄付で開始時上限5,000円を超える。条件は変更せず、実データ損益は未評価。

楽天証券の公開条件と実装点検：[費用・約定仮定の確認記録](docs/multi-etf/broker-execution-review-2026-11-22-v1.md)。手数料0円の適用条件を保存し、単純保有に誤適用されていた日次損失決済を修正。pytest 247成功・0失敗。寄付価格の判明後に同じ寄付で判断・約定する仮定など、実行可能性の未解決点を記録した。実データ損益は未評価。

現行v1の実データ計算：[約定モデルの事前確認と次版設計案](docs/multi-etf/execution-preflight-2026-11-22-v1.md)。A/B/Cの寄付後情報を同じ寄付へ遡って使う問題が解消するまで、実データの比較を計算前に停止し、除外理由を保存する。合成テストは継続可能。pytest 251成功・0失敗。

v2の前日注文モデルを別実験として追加しました：[事前固定計画](docs/multi-etf/plan-v2.md)、[実装・テスト記録と実行手順](docs/multi-etf/v2-implementation-2026-11-22-v1.md)。寄付後情報による事後取消しをなくし、日次損失制限を終値判定・翌寄付処理へ変更。初期資金10万円・暫定損失予算100円を維持。合成比較30回、pytest 280成功・0失敗。v2も実データ入力を拒否し、収益性は未判定です。

呼値・値幅・配分の追加監査：[確認記録](docs/multi-etf/market-rules-audit-2026-11-22-v1.md)。2025年5月7日の制度変更を確認し、未確認の過去適用表・日次値幅・配分数量を推測しない独立検査を追加しました。改定後各163営業日、OHLC計3,260項目は、資料上の単位を仮適用した場合の呼値不整合0件。pytest 325成功・0失敗。実データの約定・収益性は未確認です。

権利日の再構成：[T+2ルールと確認済み確定日からの候補](docs/multi-etf/entitlement-reconstruction-2026-11-22-v1.md)。1475の2025年2月・8月について権利落ち候補2/6・8/7を別記録に保存し、直接確認済みの権利落ち日へ格上げしていません。既知の1306・1321スケジュールとの一致を確認。pytest 335成功・0失敗。

2026-11-26：[企業行動・分配金の不足一覧](docs/multi-etf/corporate-gap-inventory-2026-11-26-v1.md)を追加しました。既存の部分台帳23件について権利落ち日、公開時刻、口座での現金利用日などを整理しています。網羅性と原資料の時点は未確認で、実データ損益は評価していません。

2026-11-26：[約定シナリオの合成リハーサル](docs/multi-etf/fill-scenario-rehearsal-2026-11-26-v1.md)を追加しました。事前宣言の検査後に既存v4エンジンを呼び出しますが、親台帳への強制接続と実市場の約定証拠は未完了です。

2026-11-26：[親研究にシナリオを固定した合成リハーサル入口](docs/multi-etf/scenario-parent-rehearsal-2026-11-26-v1.md)を追加しました。旧入口は保持し、実市場への許可は与えません。

2026-11-26：[複数ETFフォワードの合成専用事前登録](docs/multi-etf/synthetic-forward-plan-2026-11-26-v1.md)を追加しました。実市場の観測・売買は開始しておらず、カレンダーと適時データの検証も未了です。

2026-11-26：[複数ETFフォワードの合成連続記録](docs/multi-etf/synthetic-forward-journal-2026-11-26-v1.md)を追加しました。欠測・時刻遅延時に停止し、実市場データの確認や注文は行いません。

2026-11-26：[合成フォワード記録の直前ハッシュ照合](docs/multi-etf/synthetic-forward-receipt-2026-11-26-v1.md)を追加しました。呼び出し側が独立に保持する受領値と照合し、末尾削除や並行追記の競合を検出します。

2026-11-26：[楽天証券の分配金受取と買付可能額の公開案内](docs/multi-etf/rakuten-distribution-cash-2026-11-26-v1.md)を確認しました。受取方法と口座への反映に依存するため、発行会社の支払開始日を現金利用時刻として扱っていません。

2026-11-26：[売買単位・分割区間の合成検査](docs/multi-etf/corporate-interval-synthetic-2026-11-26-v1.md)を追加しました。口数基準の切替の欠落や不一致を検出しますが、原資料の認証や実市場での適格判定は行いません。

2026-11-26：[合成スナップショットと企業行動区間検査の接続](docs/multi-etf/corporate-rehearsal-2026-11-26-v1.md)を追加しました。不整合時は合成エンジンの呼出し前に停止します。実市場への利用は不可です。

2026-11-26：[合成フォワードの停止理由と予定日数の集計](docs/multi-etf/synthetic-forward-summary-2026-11-26-v1.md)を追加しました。観測完了でも売買損益は算出していません。

2026-11-26：[親登録済み合成研究への企業行動ゲート接続](docs/multi-etf/parent-corporate-gate-2026-11-26-v1.md)を追加しました。対象入口で不整合なら試行開始前に停止します。実市場への実行許可はありません。

2026-11-26：[シナリオ付き親研究の共通入口ガード](docs/multi-etf/parent-guard-enforcement-2026-11-26-v1.md)を追加しました。共通入口からも企業行動の合成検査を必須化し、従来のシナリオなし研究は保持します。

2026-11-26：[1306・1321の2024年7月分配スケジュール](docs/multi-etf/nf-2024-exdate-schedule-2026-11-26-v1.md)を発行体の一次資料で確認しました。権利落ち日は予定として記録し、実施結果・公開時刻・口座での現金利用時刻は未確認です。

2026-11-26：[企業行動の不足一覧の自己申告判定](docs/multi-etf/corporate-gap-proof-fix-2026-11-26-v1.md)を修正しました。台帳上の日時や完了フラグだけでは原資料の時点・履歴の確認済みとしません。

2026-11-26：[分配金部分台帳の数値・日付検査](docs/multi-etf/corporate-numeric-validation-2026-11-26-v1.md)を強化しました。口数換算は丸めのない計算で照合し、形式検査を実市場の証拠認証とは扱いません。

2026-11-27：[J-Quants Freeの日足2営業日追加と再監査](docs/multi-etf/free-increment-2026-11-27-v1.md)を行いました。固定期間の原本は各銘柄492/698日、追加ウォームアップを含む不足は各266日で、実データ損益は未評価です。

2026-11-27：[2558の2024年12月分配金の見込・確定額](docs/multi-etf/2558-202412-revision-2026-11-27-v1.md)を発行体資料で照合しました。見込122円と確定126円は当時の1口基準で、当時の公開時刻・口座入金時刻は未確認です。

2026-11-27：[1346・2558の分配金見込額と確定額の追加照合](docs/multi-etf/maxis-estimate-revisions-2026-11-27-v1.md)を記録しました。見込と確定は別改訂で、2026年6月の2558は分割前の権利口数を基準にしています。

2026-11-27：[1346・2558の分配見込資料4件](docs/multi-etf/maxis-estimate-revisions-2026-11-27-v2.md)を追加し、確定額と別改訂で保存しました。当時の公表時刻は未確認です。

2026-11-27：[提供済みJPX原本の2024年3月価格部分抽出](docs/multi-etf/manual-jpx-march-extraction-2026-11-27-v1.md)を実施しました。5銘柄×20営業日の価格を抽出しましたが出来高は原本になく、実市場のOHLCV適格性は未確認です。

2026-11-27：[実データ評価に必要な資料と取得上の制約](docs/multi-etf/source-collection-blockers-2026-11-27-v1.md)を整理しました。2024年3月の提供済み原本から価格を追加抽出しましたが、日次出来高と全期間の資料は未収集です。

2026-11-27：[1475の2024年3月29日出来高に関する二次情報](docs/multi-etf/1475-volume-secondary-lead-2026-11-27-v1.md)を調査メモに記録しました。一次資料と単位が未確認のため、検証データには使用していません。

2026-11-27：[市場資料不足による450比較枠の事前除外](docs/multi-etf/blocked-parent-registration-2026-11-27-v1.md)を親研究に登録しました。実行と損益計算は0回で、進捗は実装と市場資料を分けて記録しています。

2026-11-27：[合成フォワード事前登録の固定条件検査](docs/multi-etf/synthetic-forward-fixed-config-2026-11-27-v1.md)を強化しました。変更後の設定に自分でハッシュを付け直しても、固定済みの資金・リスク・費用条件を通過できません。

2026-11-27：[開始条件の合成状態集計](docs/multi-etf/readiness-synthetic-matrix-2026-11-27-v1.md)を追加しました。必須項目の欠落を停止にし、合成PASSを実市場の実行許可に変換しません。

2026-11-27：[合成開始条件から固定比較枠・親登録への接続](docs/multi-etf/synthetic-readiness-parent-2026-11-27-v1.md)を追加しました。不適格候補を含む枠を除外し、合成PASSでも実市場の実行を許可しません。

2026-11-27：[合成v4の複数銘柄・ギャップ・売買単位変更](docs/multi-etf/v4-multisymbol-gaps-2026-11-27-v1.md)を追加検査しました。実市場の配分や収益性は未確認です。

2026-11-27：[合成注文ゲートの情報利用時刻](docs/multi-etf/synthetic-timed-order-gate-2026-11-27-v1.md)を追加しました。前日16時より遅い企業行動・値幅の宣言は実行前に拒否し、実市場の時点証拠とは区別します。

2026-11-27：[時刻付き合成注文ゲートの親台帳接続](docs/multi-etf/timed-parent-gate-2026-11-27-v1.md)を追加しました。前日の判断時刻を超えた合成宣言やv4入力との差異は子エンジン開始前に停止します。

合成の時点付き親台帳での費用照合と決済不能時停止の検証は [研究記録](docs/multi-etf/timed-parent-cost-reconciliation-2026-11-27-v1.md) を参照。実市場データの適格性や収益性を確認したものではありません。

合成約定シナリオの資料参照検査の範囲は [研究記録](docs/multi-etf/scenario-source-binding-2026-11-27-v1.md) を参照。

合成フォワード記録の任意入力ハッシュ照合と制約は [研究記録](docs/multi-etf/synthetic-forward-source-hash-2026-11-27-v1.md) を参照。

費用監査と実行設定の一致検査、および対象範囲は [研究記録](docs/multi-etf/cost-config-binding-2026-11-27-v1.md) を参照。

合成親研究での注文時刻・取引原価・損益の再照合は [研究記録](docs/multi-etf/synthetic-trade-chronology-audit-2026-11-27-v1.md) を参照。

合成ポートフォリオの分割後数量と取得・売却履歴の整合検査は [研究記録](docs/multi-etf/portfolio-ownership-integrity-2026-11-27-v1.md) を参照。

合成の決済指示に対する時刻・所有権検査は [研究記録](docs/multi-etf/exit-instruction-integrity-2026-11-27-v1.md) を参照。

合成の買付注文と取得記録を照合する検査は [研究記録](docs/multi-etf/filled-order-ownership-integrity-2026-11-27-v1.md) を参照。

合成買付予約の前日確定・資金拘束の再照合は [研究記録](docs/multi-etf/frozen-reservation-integrity-2026-11-27-v1.md) を参照。

テストの棚卸しと通常実行・全件実行の考え方は [研究記録](docs/multi-etf/test-suite-review-2026-11-27-v1.md) を参照。

合成の実行済み決済指示と売却記録の対応検査は [研究記録](docs/multi-etf/executed-exit-provenance-2026-11-27-v1.md) を参照。

合成フォワード用の連続スナップショット検査と未接続の制約は [研究記録](docs/multi-etf/synthetic-forward-snapshot-continuity-2026-11-28-v1.md) を参照。

合成日誌と連続スナップショットの任意接続、および残る制約は [研究記録](docs/multi-etf/synthetic-forward-snapshot-journal-2026-11-28-v1.md) を参照。

合成ポートフォリオの限定的なスナップショット更新とフォワード実行に必要な残課題は [研究記録](docs/multi-etf/synthetic-forward-portfolio-roll-2026-11-28-v1.md) を参照。

合成フォワードで翌営業日カレンダーと日足を分離する買付予約の範囲は [研究記録](docs/multi-etf/synthetic-forward-calendar-orders-2026-11-28-v1.md) を参照。

合成フォワードでの翌寄付売却と売却代金の利用時点は [研究記録](docs/multi-etf/synthetic-forward-sell-calendar-2026-11-28-v1.md) を参照。

合成フォワードの状態固定・復元と未接続の制約は [研究記録](docs/multi-etf/synthetic-forward-checkpoint-2026-11-28-v1.md) を参照。

合成日誌で前回状態を必須にする任意モードと制約は [研究記録](docs/multi-etf/synthetic-forward-checkpoint-mode-2026-11-28-v1.md) を参照。

合成フォワードの事前固定注文と寄付リプレイ、および未実装の制約は [研究記録](docs/multi-etf/synthetic-forward-gated-open-2026-11-28-v1.md) を参照。

合成寄付リプレイの前日比損失制限と未対応範囲は [研究記録](docs/multi-etf/synthetic-forward-daily-loss-2026-11-28-v1.md) を参照。

checkpointに固定した合成寄付リプレイと残る一貫性上の制約は [研究記録](docs/multi-etf/synthetic-forward-checkpoint-replay-2026-11-28-v1.md) を参照。

登録済みA/B/Cの合成判断とcheckpointリプレイへの接続は [研究記録](docs/multi-etf/synthetic-forward-strategy-decision-2026-11-28-v1.md) を参照。

合成日誌へ状態遷移を一体記録するリプレイと復旧範囲は [研究記録](docs/multi-etf/synthetic-forward-atomic-replay-2026-11-28-v1.md) を参照。

合成日誌リプレイの現金のみの初期状態とコードSHAの固定は [研究記録](docs/multi-etf/synthetic-forward-replay-integrity-2026-11-28-v1.md) を参照。

合成フォワードの複数セッション連続検査は [研究記録](docs/multi-etf/synthetic-forward-multisession-2026-11-28-v1.md) を参照。

合成フォワードの予定終了時決済と最終checkpointの扱いは [研究記録](docs/multi-etf/synthetic-forward-terminal-2026-11-28-v1.md) を参照。

既存バックテストと合成フォワードの期末登録期限の扱いは [研究記録](docs/multi-etf/synthetic-terminal-compatibility-2026-11-28-v1.md) を参照。

合成フォワードの終了後指標と保存条件は [研究記録](docs/multi-etf/synthetic-forward-metrics-2026-11-28-v1.md) を参照。

合成リプレイの集計コードを最初の観測時に固定する扱いは [研究記録](docs/multi-etf/synthetic-forward-report-pinning-2026-11-28-v1.md) を参照。

事前通知済みの合成分割と数量調整の範囲は [研究記録](docs/multi-etf/synthetic-forward-preannounced-split-2026-11-28-v1.md) を参照。

合成分割後の継続・期末決済・集計の検証は [研究記録](docs/multi-etf/synthetic-forward-split-completion-2026-11-28-v1.md) を参照。

合成フォワードの期間固定と停止結果の取り扱いは [研究記録](docs/multi-etf/forward-period-and-stop-report-2026-11-28-v1.md) を参照。

合成フォワードの登録・初期化とA/B/Cシグナルの接続検証は [研究記録](docs/multi-etf/synthetic-forward-abc-initialization-2026-11-28-v1.md) を参照。

合成フォワードの約定仮定の事前固定と未確認事項は [研究記録](docs/multi-etf/synthetic-forward-fill-scenario-2026-11-28-v1.md) を参照。

JSON原本の登録箇所と判断時刻を照合するBLOCKED専用診断は [研究記録](docs/multi-etf/json-point-in-time-triage-2026-11-28-v1.md) を参照。

複数形式の抽出箇所と判断時刻のBLOCKED専用診断は [研究記録](docs/multi-etf/multiformat-point-in-time-triage-2026-11-28-v1.md) を参照。

合成分配権利の独立した状態保存と再計算による検査は [研究記録](docs/multi-etf/synthetic-rights-checkpoint-2026-11-29-v1.md) を参照。通常のフォワード日誌との統合は未完了。

合成分配権利の再計算結果と日誌の観測記録の照合は [研究記録](docs/multi-etf/synthetic-rights-journal-binding-2026-11-29-v1.md) を参照。通常の戦略日誌での分配権利処理は未完了。

注文を実行しない合成分配権利の専用日誌モードと復旧は [研究記録](docs/multi-etf/synthetic-rights-journal-replay-2026-11-29-v1.md) を参照。通常の戦略モードへの統合は未完了。

同モードでの複数の合成権利落ち・分割の継続は [研究記録](docs/multi-etf/synthetic-rights-multiple-events-2026-11-29-v1.md) を参照。

手動価格監査と原本SHA・出典の紐付け検査は [研究記録](docs/multi-etf/manual-price-provenance-2026-11-29-v1.md) を参照。内容・取得時刻の独立確認は未完了。

実市場研究の原本再監査と全除外を保存する停止入口、および旧エンジンの実データ遮断は [研究記録](docs/multi-etf/market-research-fail-closed-2026-11-29-v1.md) を参照。実市場向けの正の実行経路は未実装。

停止入口における企業行動・分配金の部分資料再監査は [研究記録](docs/multi-etf/market-preflight-corporate-2026-11-29-v1.md) を参照。

停止入口における固定費用・約定仮定の監査は [研究記録](docs/multi-etf/market-preflight-cost-2026-11-29-v1.md) を参照。実際の口座費用・約定可能性は未確認。

呼値・売買単位の部分資料とその原本の再検査は [研究記録](docs/multi-etf/market-preflight-tick-2026-11-29-v1.md) を参照。全期間の適用や約定可能性は未確認。

事前検査に使用した監査コードのSHA固定は [研究記録](docs/multi-etf/market-preflight-runtime-2026-11-30-v1.md) を参照。

事前検査の入力不備による除外記録は [研究記録](docs/multi-etf/market-preflight-input-failure-2026-11-30-v1.md) を参照。

手動価格原本を研究停止入口で再検査する経路は [研究記録](docs/multi-etf/market-preflight-manual-price-2026-11-30-v1.md) を参照。原本内容・当時の公開時刻の独立確認は未完了。

J-Quants Freeの次回取得予定と実行条件は [研究記録](docs/multi-etf/free-increment-plan-2026-11-30-v1.md) を参照。取得は自動起動されていない。

2026-09-07の5候補のFree日足取得・原本再監査は [研究記録](docs/multi-etf/free-increment-2026-11-30-v1.md) を参照。全期間の品質・執行条件は未確認。

固定した費用条件と停止専用の市場研究事前点検の照合は [研究記録](docs/multi-etf/registered-cost-binding-2026-12-02-v1.md) を参照。実測費用・約定可能性と将来の実行器への接続は未確認。

合成分配権利を含む日誌の復旧から、固定戦略による次回仮想寄付までの限定接続は [研究記録](docs/multi-etf/synthetic-recovered-rights-opening-2026-12-02-v1.md) を参照。継続的な日誌への追記と実市場データの認証は未完了。

復旧した合成日誌に結び付く次回仮想寄付プレビューの保存・再計算は [研究記録](docs/multi-etf/synthetic-open-preview-recovery-2026-12-02-v1.md) を参照。１回のプレビューに限り、継続日誌への追記と実市場の認証は未完了。

分配権利を保持した合成日誌から、固定戦略の複数日継続と再計算による復旧は [研究記録](docs/multi-etf/synthetic-rights-continuation-2026-12-02-v1.md) を参照。新たな権利・分割と期末決済、実市場入力は未対応。

合成継続日誌での追加の分配・分割と事前指定された期末決済は [研究記録](docs/multi-etf/synthetic-rights-continuation-actions-terminal-2026-12-02-v1.md) を参照。起点の保有・注文の独立検証と実市場認証は未完了。

10万円の現金起点からの合成戦略注文・分配・期末の継続と停止記録は [研究記録](docs/multi-etf/synthetic-verified-origin-continuation-2026-12-02-v1.md) を参照。実観測・執行条件の認証は未完了。

注文・分配を含む合成継続日誌の評価と停止記録は [研究記録](docs/multi-etf/synthetic-rights-continuation-report-2026-12-02-v1.md) を参照。実市場での費用・成績と期間外再現性は未確認。

1321の2026年10月分割に関する東証の権利落ち一次資料と時点上の制約は [研究記録](docs/multi-etf/1321-jpx-exrights-audit-2026-12-02-v1.md) を参照。実データの収益性評価の開始条件は未充足。

1306の2026年分割前後の売買単位については [一次資料の照合記録](docs/multi-etf/1306-lot-split-evidence-2026-12-03-v1.md) を参照。期間全体の証拠と実市場適格性は未確認。

追加した企業行動資料を使った停止専用の市場研究再点検と分配日程の版に関する注意は [研究記録](docs/multi-etf/new-corporate-preflight-2026-12-03-v1.md) を参照。

1346の分配基準日の部分的な資料照合は [研究記録](docs/multi-etf/1346-record-dates-2026-12-03-v1.md) を参照。権利落ち日と資料の過去時点での利用可能性は未確認。

2558の分配基準日の部分的な資料照合は [研究記録](docs/multi-etf/2558-record-dates-2026-12-03-v1.md) を参照。権利落ち日と資料の過去時点での利用可能性は未確認。

2026-12-03の無料日足追加取得・原本監査と残存欠損は [研究記録](docs/multi-etf/free-increment-2026-12-03-result-v1.md) を参照。実データの収益性評価は未実施。

1306・1321の分配基準日に関する部分的な根拠と過去時点の制約は [研究記録](docs/multi-etf/nf-record-date-support-2026-12-03-v1.md) を参照。

日足監査コマンドは未来の監査時刻を拒否する。背景と直接関数を呼ぶ場合の制約は [研究記録](docs/multi-etf/audit-asof-guard-2026-12-03-v1.md) を参照。

5ETFの日足と東証月間相場表の区間集計を照合する診断と限界は [研究記録](docs/multi-etf/multi-etf-monthly-crosscheck-2026-12-03-v1.md) を参照。

提供済み東証2025年10月原本と5ETFの日足価格の比較・目視照合は [研究記録](docs/multi-etf/jpx-202510-price-crosscheck-2026-12-03-v1.md) を参照。出来高や過去の利用可能時刻は未確認。

2024年無料民間日足の品質・差異・不採用の理由は [研究記録](docs/multi-etf/secondary-2024-quality-investigation-2026-12-03-v1.md) を参照。

2024年の日足不足に対する取得候補と各経路の制約は [調査記録](docs/multi-etf/2024-daily-alternative-paths-2026-12-03-v1.md) に整理した。

合成フォワードの明示された売却未約定と保有継続は [研究記録](docs/multi-etf/synthetic-unfilled-exit-2026-12-03-v1.md) を参照。実市場や部分約定には未接続。
