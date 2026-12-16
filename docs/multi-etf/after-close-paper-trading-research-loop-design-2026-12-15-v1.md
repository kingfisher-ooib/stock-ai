# 引け後銘柄選定・仮想売買・研究循環アプリ設計 v1（レビュー反映版）

## 1. 目的と設計判定

本設計は、要件定義 `after-close-paper-trading-research-loop-usdm-2026-12-15-v2.csv` を実装へ落とすための境界、データ契約、状態遷移、保存形式、テスト方針を固定する。

初版コミット `0b091f9` への設計レビューで検出した、企業行動順序、日付横断排他、イベント原子性、履歴readiness、出来高比率衝突、買い上限、排他的公開、停止建玉、コード再現性の指摘を反映した。初版はGit履歴に保持する。

初期実装で起動できるのは `SYNTHETIC_REHEARSAL` だけとする。既存の `market_research_gate.run_market_research_preflight` は現時点で `ALL_EXCLUDED`、`qualified_for_real_data=false`、`authorized_runs=0`、`pnl_runs=0` を返すため、`MARKET_OBSERVATION` は開始できない。この停止を設定値や手入力の真偽値で迂回する経路は設計しない。

本アプリは証券会社への注文機能を持たない。始値を参照する処理は研究上のモデル約定であり、実約定、全量約定、注文受付、配分を意味しない。

## 2. 対象と対象外

### 2.1 対象

- 固定5 ETFの引け後スナップショット検査
- Pythonによる決定的な候補選定
- 翌営業日寄付を参照するモデル注文・モデル決済
- 追記専用イベント台帳と復旧チェックポイント
- 費用控除後のモデル損益と固定分類による分析
- ローカルAIによる決定後の説明、反例、次版仮説
- ループバック限定の読取ダッシュボード
- 合成リハーサルと、将来の条件付き実市場観測

### 2.2 対象外

- 実注文、デモ注文、資金移動
- 証券会社API、注文画面、MARKETSPEEDの注文操作
- 日中ストップ、5分足約定、部分約定の推定
- AIによる候補、数量、合否、損益の決定
- 観測途中の戦略自動変更、自動再探索、自動昇格
- FXコード、FXデータ、別資産結果の流用
- 既存原本、監査結果、少額手動パイロット台帳の変更

## 3. 全体構成

```mermaid
flowchart LR
    A[MARKETSPEED CSV / 固定fixture] --> B[Snapshot Binder]
    B --> C[Readiness Port]
    C -->|PASSした銘柄だけ| D[Feature + Selection Engine]
    C -->|BLOCKED| Z[停止イベント]
    D --> E[Portfolio State Machine]
    E --> F[Append-only Ledger]
    F --> G[Accounting + Analysis]
    D --> H[Local AI Explainer]
    H --> F
    F --> I[Read-only Dashboard API]
    I --> J[Mac App / WKWebView]

    K[既存 market_research_gate] --> C
    L[既存 cash_v3 / positions_v3 / cost checks] --> E
    M[既存 compute_features] --> D
```

依存方向は常に `app/CLI → paper_loop → 既存のdata/backtest` とする。既存モジュールから新アプリを参照させない。

## 4. 新規モジュール境界

新規コードは `src/stock_ai/paper_loop/` に分離する。

| モジュール | 責務 | 禁止事項 |
|---|---|---|
| `contracts.py` | Enum、dataclass、厳格なJSON契約、canonical hash | I/O、AI呼出し |
| `policy.py` | `after-close-paper-v1`設定の厳格読込とSHA照合 | 既定値による欠損補完 |
| `snapshot.py` | 原本参照、取得時刻、日付、SHA、OHLCVの束縛 | 原本変更、未知値補完 |
| `readiness.py` | 合成宣言または正式PASS manifestの検証 | bool一個による許可 |
| `selection.py` | 特徴、A/B/C、出来高比、順位、NO_TRADE | AI出力の採用 |
| `state_machine.py` | 注文、モデル約定、建玉、退出の許可遷移 | 未定義遷移の黙認 |
| `portfolio.py` | 現金、予約、最大3建玉、企業行動の接続 | 同日売却代金の再利用 |
| `accounting.py` | Decimal会計、費用、含み・確定損益 | floatによる金額計算 |
| `ledger.py` | 排他的な新規イベント、hash chain、復旧 | 上書き、in-place訂正 |
| `orchestrator.py` | 日次段階の順序制御と冪等性 | 個別ロジックの再実装 |
| `ai_explainer.py` | Ollamaへの説明要求と出力検査 | 候補変更、外部AI |
| `analysis.py` | 固定分類、件数、指標、コホート状態 | 自動昇格 |

アプリ層は次を新設する。

- `src/stock_ai/app/after_close_paper_web.py`
- `src/stock_ai/app/after_close_static/`
- `scripts/register_after_close_paper_experiment.py`
- `scripts/run_after_close_paper_day.py`
- `scripts/run_after_close_paper_web.py`
- `automation/macos/StockPJAfterClosePaper/App.swift`

既存の少額手動パイロットとはポート、サービスID、静的ファイル、保存先を共有しない。

## 5. 固定設定

設定は `config/after-close-paper-v1.json` として事前登録する。実装時に次の形を厳格検査し、未知キーと欠損キーを拒否する。

```json
{
  "schema": "stock-ai-after-close-paper-policy-1",
  "experiment_id": "after-close-paper-v1",
  "allowed_symbols": ["1475", "1306", "1321", "1346", "2558"],
  "initial_cash_yen": "100000",
  "trade_risk_yen": "100",
  "max_position_ratio": "0.05",
  "max_positions": 3,
  "max_holding_sessions": 5,
  "history_sessions": 60,
  "volume_lookback_sessions": 20,
  "prior20_volume_ratio_minimum": "1.5",
  "entry_cap_ratio": "1.01",
  "spread_bps": "6",
  "slippage_bps": "2",
  "fee_per_side_yen": "0",
  "decision_data_deadline_jst": "16:00:00",
  "ai_may_change_decision": false,
  "broker_adapter_allowed": false,
  "automatic_promotion_allowed": false
}
```

`spread_bps / 2 + slippage_bps = 5bp`を片道モデル影響とする。手数料0円は合成上の固定仮定であり、`MARKET_OBSERVATION`では費用条件を含む正式PASS manifestが必要となる。

設定登録時に、要件v2、`docs/multi-etf/plan.md`、設定、対象コードのSHAを保存する。既存の複数ETF実験IDは再利用しない。

## 6. 実行モードとreadiness契約

### 6.1 SYNTHETIC_REHEARSAL

- 入力の全sourceへ `synthetic=true` を要求する。
- fixture IDとfixture SHAを保存する。
- readinessは合成専用スキーマだけを受け付ける。
- 出力へ `qualified_for_market_observation=false` を常に保存する。
- 損益は `synthetic_modeled_pnl` としてのみ集計する。

### 6.2 MARKET_OBSERVATION

新しい `stock-ai-after-close-readiness-1` manifestを要求する。manifestは既存監査器の出力を参照し、次のカテゴリを銘柄別・対象日別に持つ。

- `ohlcv_calendar`
- `trading_halt`
- `lot_history`
- `tick_and_price_limit`
- `corporate_actions`
- `distributions`
- `execution_cost`
- `model_fill_assumption`
- `period_classification`

全カテゴリに次を要求する。

- `status == "PASS"`
- 空でないevidence ID
- evidence SHA
- `known_at <= decision_at`
- 対象銘柄、対象営業日、設定SHAの一致

`ohlcv_calendar`は判断日だけでなく、特徴計算に使う判断日を含む61営業日の全窓を覆わなければならない。manifestに`coverage_start`、`coverage_end`、順序付き営業日配列のSHA、順序付きbar参照のSHA、窓内の価格・出来高尺度ID、企業行動IDを持たせる。1日でも未認証、known-at超過、尺度不明があれば当該銘柄をPASSにしない。

PASS manifestを発行できるのは、registryで固定した監査器ID、監査器コードmanifest SHA、schema版の組合せだけとする。`app`、`CLI`、`paper_loop`はmanifestを発行できず、検証と参照だけを行う。

現在の `stock-ai-market-research-preflight-1` は `qualified_for_real_data=false` のためPASS manifestへ変換しない。将来の正式な監査器だけが新manifestを発行できる。アプリやCLIに `--force`、`--assume-pass`、手入力PASSを設けない。

## 7. 日次処理順序

判断日DのCSVはDの引け後に完成する。Dの始値はDの引け後に初めて日足原本から利用できるため、D-1に凍結した意図のモデル約定もDの引け後処理で記録する。

```mermaid
sequenceDiagram
    participant Raw as D日CSV/fixture
    participant Run as Daily Orchestrator
    participant Gate as Readiness
    participant State as Portfolio FSM
    participant Select as Python Selector
    participant Ledger as Event Ledger
    participant AI as Local AI

    Raw->>Run: 完了マーカー・SHA・取得時刻
    Run->>Gate: D日スナップショット
    Gate-->>Run: 銘柄別PASS/BLOCKED
    Run->>State: D寄付前の企業行動・単位・権利を適用
    Run->>State: D-1のPENDING_EXITをD始値で照合
    Run->>State: D-1のPENDING_OPENを予約現金とD始値で照合
    State->>Ledger: MODEL_CLOSED / MODEL_FILLED / CANCELLED / POSITION_EVENT_BLOCKED
    Run->>State: D終値評価
    Run->>Select: Dまでの確定履歴
    Select->>Ledger: NO_TRADEまたはD+1 ORDER_INTENT/EXIT_INTENT
    Select->>AI: 決定済みスナップショット
    AI-->>Ledger: 説明またはNO_DECISION_EXPLANATION
    Run->>Ledger: チェックポイント・分析スナップショット
```

順序は固定する。

1. 実験登録とポリシーSHAを照合する。
2. 同一experiment ID・modeの大域排他ロックを取得し、開始時tail hashをCAS条件として固定する。
3. 原本、取得完了、時刻、営業日、readinessを検査する。
4. 既存企業行動エンジンの登録順序に従い、当日寄付前に必要な権利捕捉、分割、単位basis変更を`PRE_OPEN_CORPORATE`段階で完了する。未知イベントでは約定へ進まない。
5. 前営業日に凍結した退出を当日始値で先に照合する。売却代金の利用可能日は翌営業日とする。
6. 前営業日に予約済みの現金だけを使い、凍結した買いを当日始値で照合する。
7. 当日終値で建玉の参考時価を記録する。
8. 固定退出条件を評価し、翌営業日のEXIT_INTENTを作る。
9. 空き枠について候補を選定し、翌営業日のORDER_INTENTを作る。
10. AI説明を任意で追加する。
11. チェックポイントを新規保存し、再計算照合する。
12. 分析とダッシュボード用読取モデルを新規保存する。
13. 開始時tailが変わっていないことを再検査して公開し、ロックを解放する。

手順3以前の失敗では候補を作らない。手順4以後の部分ファイルは公開せず、確定済みイベントまでを復旧点とする。

モデル約定関数へ渡すのは`OpenObservation`だけとする。これはsymbol、session、open、取引停止状態、値幅、lot/basis、known-at、source SHAを持つ。D日のhigh、low、close、volumeを含む完全なbarを渡さず、寄付処理が引け後情報を条件分岐へ使えない型境界にする。完全barは寄付処理完了後の終値評価段階で初めて渡す。

## 8. 候補選定アルゴリズム

### 8.1 入力

各銘柄に、当日を含む61営業日以上の確定OHLCVを要求する。企業行動を跨ぐ出来高尺度が未認証なら除外する。

特徴は既存 `stock_ai.features.technical.compute_features` の式をコードSHA付きで再利用する。ただし同関数の`volume_ratio`と`volume_sma20`は当日を含む末尾20本であり、本戦略の共通出来高ゲートには使用しない。共通ゲートは、浮動小数の丸めに依存しない次の整数比較で別に判定する。

```text
20 × current_volume × 2 >= 3 × sum(previous_20_volumes)
```

これは `current_volume >= 1.5 × mean(previous_20_volumes)` と同値である。既存特徴との名称衝突を避け、表示・順位・台帳では`prior20_volume_ratio`というDecimal文字列だけを使用する。既存関数が返す`volume_ratio`は入力schemaから除外する。

### 8.2 A/B/C

`docs/multi-etf/plan.md` の式をそのまま用いる。

- A: `close > SMA20 > SMA60` かつ `MACD histogram > 0`
- B: `SMA20 > SMA60`、`close < SMA20`、`40 <= RSI14 <= 50`
- C: `SMA20 > SMA60`、`close > max(previous 20 highs)`、共通出来高ゲート通過

`stock_ai.backtest.signals.REGISTERED_SIGNALS` は式が異なるため、この新戦略では流用しない。A/B/Cの計算関数を新パッケージ内に明示し、plan文書SHAとゴールデンテストへ束縛する。

### 8.3 適格性と順位

候補適格条件は次の論理積とする。

1. readiness PASS
2. 履歴とOHLCV検査PASS
3. 出来高共通ゲートPASS
4. A/B/Cの少なくとも1つがtrue
5. 同一銘柄の建玉と未解決買い意図がない
6. 残り建玉枠がある

順位キーは次のtupleを昇順ソートできる形へ正規化する。

```text
(-true_signal_count, -prior20_volume_ratio, -turnover_yen, fixed_symbol_index)
```

採用数は `max_positions - open_positions - pending_open_count` までとする。候補0は正常な `NO_TRADE` である。

## 9. 数量、モデル買付、モデル退出

### 9.1 ORDER_INTENT

判断日Dに、D+1向けの次を凍結する。

- 数量
- 前日終値の101%である買い上限
- `前日終値 - ATR14` の損切り参照値
- 売買単位とbasis ID
- 片道価格影響、手数料
- 現金予約
- 失効条件
- ポリシー、入力、source manifest SHA

数量はリスク100円、5%建玉上限、利用可能現金の最小から売買単位へ切り下げる。最小単位を買えない場合は意図を作らず `CANCELLED_SIZE` 診断を保存する。

### 9.2 MODEL_FILLED

D+1始値が取得され、readinessがPASSし、次を満たす場合だけ作る。

- 取引停止でない
- 呼値と値幅が認証済み
- `modeled_effective_price = 始値 × (1 + 5bp)`が買い上限以下
- 始値が損切り参照値より上
- 予約現金内でモデル価格と手数料を払える

`reference_open`と`modeled_effective_price = reference_open × (1 + 5bp)`を別フィールドで保存する。呼値・値幅は市場観測値である`reference_open`に対して検査し、5bpを加えた分析上の実効価格を取引可能な呼値とは表現しない。買い上限と現金予約は`modeled_effective_price`で検査する。状態名、API、画面のすべてで実約定と呼ばない。

### 9.3 EXIT_INTENTとMODEL_CLOSED

次の優先順で退出理由を決める。

1. `STOP_SIGNAL`: 終値が損切り参照値以下
2. `SMA_EXIT`: 終値がSMA20以下
3. `TIME_EXIT`: 5営業日到達

翌営業日始値が認証できた場合、`reference_open`と`modeled_effective_price = reference_open × (1 - 5bp)`を別保存して決済する。停止日は `PENDING_EXIT` を維持する。企業行動または分配処理が未知なら `POSITION_EVENT_BLOCKED` とし、価格や確定損益を作らない。

売却代金はモデル決済日の新規買付へ使わず、次の営業日から利用可能にする。

## 10. 状態機械

```mermaid
stateDiagram-v2
    [*] --> BLOCKED_DATA: readiness/原本失敗
    [*] --> NO_TRADE: 適格候補0
    [*] --> PENDING_OPEN: ORDER_INTENTイベント
    PENDING_OPEN --> POSITION_OPEN: MODEL_FILLEDイベントで現金・建玉を原子的更新
    PENDING_OPEN --> CANCELLED_GAP
    PENDING_OPEN --> CANCELLED_SIZE
    PENDING_OPEN --> CANCELLED_EVENT: 未知・対象企業行動
    POSITION_OPEN --> PENDING_EXIT: EXIT_INTENTイベント
    POSITION_OPEN --> POSITION_EVENT_BLOCKED: 未知イベント
    PENDING_EXIT --> CLOSED: MODEL_CLOSEDイベントで現金・建玉・損益を原子的更新
    PENDING_EXIT --> PENDING_EXIT: 取引停止
    PENDING_EXIT --> POSITION_EVENT_BLOCKED: 未知イベント
    POSITION_EVENT_BLOCKED --> POSITION_OPEN: RESOLUTIONイベント
    POSITION_EVENT_BLOCKED --> PENDING_EXIT: RESOLUTIONイベント・既存退出意図あり
    CLOSED --> [*]
    BLOCKED_DATA --> [*]
    NO_TRADE --> [*]
```

`BLOCKED_DATA`は候補前の停止、`CANCELLED_*`は有効な意図のモデル約定前失効である。`POSITION_EVENT_BLOCKED`は終端ではなく、現金、数量、basis、取得原価、未収権利を保持した評価不能サブ状態である。過去イベントを直接書き換えず、解決時は新runの`RESOLUTION`イベントで`POSITION_OPEN`または`PENDING_EXIT`へ戻す。

`MODEL_FILLED`は現金予約の決済と建玉生成を一つのevent applyで行い、`MODEL_CLOSED`は建玉除去、売却代金の翌営業日利用予約、損益確定を一つのevent applyで行う。別々の永続イベントに分割しない。途中で例外になったeventは公開せず、replay可能な直前tailを維持する。

## 11. イベント契約

すべてのJSONはUTF-8、重複キー拒否、キー順canonical JSON、末尾改行ありとする。金額と比率はDecimal文字列、数量は整数、時刻はUTCのRFC 3339、営業日はISO日付で保存する。

共通event envelopeは次とする。

```json
{
  "schema": "stock-ai-after-close-event-1",
  "event_id": "...",
  "event_type": "ORDER_INTENT",
  "experiment_id": "after-close-paper-v1",
  "mode": "SYNTHETIC_REHEARSAL",
  "trade_date": "2026-12-15",
  "sequence": 1,
  "stage": "INTENT_FREEZE",
  "idempotency_key": "...",
  "recorded_at": "2026-12-15T07:05:00Z",
  "parent_event_sha256": null,
  "expected_parent_event_sha256": null,
  "policy_sha256": "...",
  "source_manifest_sha256": "...",
  "input_sha256": "...",
  "payload": {},
  "record_hash": "..."
}
```

`record_hash`は自身を除くcanonical envelopeのSHA-256とする。chainの範囲は`experiment_id + mode`全体であり、日付ごとにリセットしない。`sequence`はこのchain内で単調増加する。公開時に現在tailが`expected_parent_event_sha256`と一致しなければCONFLICTで停止する。

`idempotency_key`は`experiment_id、mode、trade_date、stage、subject_id`のcanonical hashとする。同じkeyかつ同じ`input_sha256`は既存eventを返し、同じkeyで異なる入力はCONFLICTにする。別runの訂正は対象event IDとhashをpayloadへ持つ。

主要payloadは次の専用schemaで検査する。

- `stock-ai-after-close-source-snapshot-1`
- `stock-ai-after-close-readiness-1`
- `stock-ai-after-close-features-1`
- `stock-ai-after-close-selection-1`
- `stock-ai-after-close-order-intent-1`
- `stock-ai-after-close-model-fill-1`
- `stock-ai-after-close-position-1`
- `stock-ai-after-close-exit-intent-1`
- `stock-ai-after-close-model-close-1`
- `stock-ai-after-close-ai-explanation-1`
- `stock-ai-after-close-analysis-1`
- `stock-ai-after-close-checkpoint-1`

## 12. 保存構造と排他制御

```text
data/after-close-paper/
├── registry/
│   └── after-close-paper-v1-<sha-prefix>.json
├── events/
│   ├── synthetic/<trade-date>/<global-sequence>-<event-id>.json
│   └── market/<trade-date>/<global-sequence>-<event-id>.json
├── checkpoints/
│   └── <mode>/<trade-date>/<sequence>-checkpoint.json
├── views/
│   └── <mode>/<trade-date>/<sequence>-dashboard.json
├── audits/
│   └── <timestamp>-acceptance.json
└── locks/
    └── <experiment-id>-<mode>.lock
```

- evidenceとなるJSONは`O_CREAT|O_EXCL`相当で新規作成する。
- `latest.json`のような上書きポインタを置かない。最新は検証済みsequenceから導出する。
- 書込は同一ディレクトリに`O_CREAT|O_EXCL`で一時ファイルを作り、内容とファイルをfsyncする。その後、同一filesystem内のhard linkで確定名を作る。確定名が存在すればlinkは失敗させ、置換しない。ディレクトリをfsyncした後だけ一時名をunlinkする。通常の上書き可能なrenameは使わない。
- 一時ファイルは読取ビューから除外する。
- lockは証拠ではない一時制御ファイルとし、PID、開始時刻、run IDを持つ。
- stale lockはPID不在とタイムアウトを検査しても自動削除せず、別の回復コマンドで監査イベントを残して解放する。

## 13. チェックポイントと復旧

チェックポイントは次を含む。

- event chain tail hash
- 現金残高と利用可能日
- 現在建玉
- pending open / pending exit
- 分配債権
- 適用済み企業行動ID
- source、policy、source manifest SHA
- 再計算結果hash
- experiment ID・mode全体のglobal sequence
- 前営業日checkpoint hash

ロード時に初期状態から全eventを再生し、チェックポイントの状態とhashが一致した場合だけ採用する。不一致は `CHECKPOINT_MISMATCH` として停止する。チェックポイントだけから状態を信用しない。

### 13.1 source manifest

`source_manifest_sha256`はGit HEADだけを意味しない。実験登録時に、実際にimport対象となる許可済みPythonファイル、設定、要件、plan、schemaの相対パスとバイトSHA-256を昇順で保存する。さらにPython実行ファイル、`sys.version`、プラットフォーム、インストール済み直接依存の名前・版を保存し、そのcanonical JSON全体をhashする。

Git commit IDとworktree statusは診断情報として併記するが、未コミット状態でも実際のバイトSHAが一致しなければ登録済みコードとは扱わない。日次開始時と終了時にmanifest対象ファイルを再hashし、一つでも変化した場合は`SOURCE_CHANGED_DURING_RUN`で公開前に停止する。

## 14. ローカルAI境界

`ai_explainer.py`だけが `127.0.0.1:11434` のOllamaへ接続できる。モデルは初期設定で `qwen3-coder:30b` とし、モデルdigestをOllamaのローカル情報から保存する。

AIへ渡すのは次だけである。

- Pythonが確定した候補と順位
- 固定特徴とreason code
- 既知の制約と未確認事項
- 集計済みの分析値

原本パス、秘密情報、口座情報、注文画面情報は渡さない。出力schemaは次へ限定する。

```json
{
  "summary": "string",
  "candidate_notes": [{"symbol": "1475", "explanation": "string", "risks": ["string"]}],
  "counterexamples": ["string"],
  "next_version_hypotheses": ["string"]
}
```

`candidate_notes.symbol`はPython候補集合の部分集合でなければ出力全体を拒否する。AI出力後に選定hashを再計算し、前後不一致なら `AI_DECISION_TAMPER_ATTEMPT` として説明を破棄する。AI停止、タイムアウト、不正JSONは `NO_DECISION_EXPLANATION` であり、Python判断を変更しない。

## 15. 会計と分析

金額計算はDecimalで行う。

```text
entry_cash = model_entry_price × quantity + entry_fee
net_exit_cash = model_exit_price × quantity - exit_fee
realized_modeled_pnl = net_exit_cash - entry_cash + certified_distributions
```

未受領分配金は現金に含めず債権として分離する。分配根拠が未知なら0円補完せず`POSITION_EVENT_BLOCKED`にする。

分析は固定分類で行う。

- volume ratio帯
- turnover帯
- A/B/C組合せ
- entry gap帯
- 市場指数状態
- 退出理由
- 戦略版

件数30未満は`INSUFFICIENT_SAMPLE`とする。最低60 JPX営業日かつ30 `MODEL_CLOSED`までコホートを凍結する。AI仮説は別台帳へ保存するだけで、設定、再実行、昇格を起動しない。完全未使用期間がない間、研究状態は`EXPLORATORY`である。

## 16. Web APIとMacアプリ

Webサーバーは `127.0.0.1:8766` のみにbindし、サービスIDを `stock-pj-after-close-paper` とする。v1 APIはGETだけとする。

読取実装は `SYNTHETIC_REHEARSAL` 専用である。`/api/summary` は台帳を再生して一致した追記専用checkpointだけを表示し、checkpointがない・破損している・台帳より古い場合はイベントや損益を表示せず、それぞれの停止状態を返す。ここでいう損益は常に `synthetic_modeled_pnl_only` と明示する。`/api/day`、`/api/positions`、`/api/evidence`、`/api/analysis`、`/api/audit` は、同じ検証済みcheckpointと一致する合成台帳だけを読取る。市場モード、注文、設定変更、原本の書込みを行うendpointは公開しない。

| Method | Path | 内容 |
|---|---|---|
| GET | `/api/health` | service ID、状態、禁止操作カウンタ0 |
| GET | `/api/summary` | 最新の検証済みdashboard view |
| GET | `/api/day/<date>` | ISO日付で絞った日次タイムライン |
| GET | `/api/positions` | モデル建玉、pending、未決済売却代金 |
| GET | `/api/analysis` | 固定分類と件数不足表示 |
| GET | `/api/audit` | hash chain、FSM、checkpointの監査結果 |
| GET | `/api/evidence/<event-id>` | allowlist検査済みevent IDの合成event表示 |

POST、PUT、PATCH、DELETEは405を返す。CSPは`default-src 'self'`、`connect-src 'self'`、`frame-ancestors 'none'`とする。JSONとHTMLは`Cache-Control: no-store`。event IDと日付はallowlistで検査し、パストラバーサルを拒否する。

Macアプリは既存少額パイロットと同じ所有権パターンを再利用するが、別アプリ、別ポート、別health契約とする。

- 正しいhealthだけ再利用する。
- 別サービスが8766を使用中なら相手を停止しない。
- 自分が起動したPythonだけ終了する。
- WebViewは`http://127.0.0.1:8766/`以外へ遷移しない。
- アプリに日次実行、注文、設定変更ボタンを置かない。

## 17. スケジュール境界

初期実装は手動CLIによる合成リハーサルとし、launchdを登録しない。受入条件完了後に別承認を得た場合だけ、平日16時05分のlaunchd候補を作る。runnerはJPX営業日と16時00分までの取得完了を再検査するため、予定時刻だけで実行を許可しない。

Macがスリープして遅延起動した場合、当日スナップショットの取得完了時刻が16時00分を超えていれば`STALE_OR_INCOMPLETE_DATA`で停止する。過去日の意図を遡って生成しない。

## 18. 異常時の扱い

| 異常 | 結果 |
|---|---|
| 原本SHA不一致 | `BLOCKED_DATA` |
| readiness不合格 | 銘柄別`DATA_BLOCKED`、全銘柄なら`BLOCKED_DATA` |
| 16時超過取得 | `STALE_OR_INCOMPLETE_DATA` |
| 履歴不足 | `INSUFFICIENT_HISTORY` |
| 企業行動不明 | 建玉ありは`POSITION_EVENT_BLOCKED`、買付前は`CANCELLED_EVENT` |
| 始値欠損・停止 | pending維持または取消。価格を作らない |
| 同一run同一入力 | 既存確定結果を返す |
| 同一keyで異なる入力 | `CONFLICT` |
| 二重起動 | `ALREADY_RUNNING` |
| event chain破損 | `LEDGER_INTEGRITY_FAILED` |
| checkpoint不一致 | `CHECKPOINT_MISMATCH` |
| AI停止・不正出力 | `NO_DECISION_EXPLANATION` |
| Webポート競合 | `PORT_OCCUPIED`。相手を停止しない |

例外をNO_TRADEへ変換しない。NO_TRADEは正常に全ゲートを通過した後、適格候補が0の場合だけである。

## 19. テスト構成

テストは次へ分離する。

```text
tests/paper_loop/
├── test_contracts.py
├── test_policy.py
├── test_snapshot.py
├── test_readiness.py
├── test_selection.py
├── test_state_machine.py
├── test_portfolio.py
├── test_accounting.py
├── test_ledger.py
├── test_recovery.py
├── test_ai_explainer.py
├── test_analysis.py
├── test_web.py
└── test_end_to_end.py
```

テスト層は次の順で実行する。

1. 単体: schema、固定式、状態遷移、会計
2. 契約: 既存readiness、cash、costモジュールとの境界
3. 合成統合: NO_TRADE、買付、損失、利益、ギャップ取消、停止、企業行動
4. ゴールデン: 候補順位、event hash、損益、dashboard view
5. 異常系: 破損、重複、競合、クラッシュ、AI不正、ポート競合
6. 回帰: 全pytest、Web静的検査、Swiftビルド、署名検査、`git diff --check`

要件ACとの対応は `after-close-paper-trading-research-loop-traceability-2026-12-15-v1.csv` に固定する。

## 20. 実装順序

### Phase 1: 合成コア

- contracts、policy、ledger
- selectionと状態機械
- accounting
- 合成end-to-end

完了条件はAC-03、AC-04、AC-06、AC-07、AC-08、AC-09の合成範囲である。

### Phase 2: 読取アプリ

- dashboard view
- GET専用Web API
- Macアプリ

完了条件はAC-01とAC-10である。

### Phase 3: AI説明

- Ollama client
- schema検査
- 前後decision hash照合

完了条件はAC-05である。AI失敗でも合成コアのテスト結果を変更しない。

### Phase 4: readiness接続

- 現在のfail-closed preflightを読取接続
- 全銘柄BLOCKED表示
- 将来PASS manifestの契約テスト

現在の完了状態は「MARKET_OBSERVATION 0件、実データ損益0件」が正しい。PASS証拠が揃うまで実市場モードを実行する実装は有効化しない。

### Phase 5: 全受入・任意スケジュール候補

- AC-01〜AC-12
- 全回帰
- 監査JSON
- ユーザー承認後だけlaunchd候補

## 21. 設計上の不変条件

1. AIはPython決定を変更できない。
2. readiness不合格から候補、注文意図、損益を作れない。
3. 始値はモデル約定参照であり、実約定ではない。
4. 原本、既存台帳、過去eventを上書きしない。
5. 未確認の企業行動、分配、費用、価格を0や前回値で補完しない。
6. 同一入力の再実行でeventを重複生成しない。
7. 観測結果で同じ戦略版を変更しない。
8. 完全未使用期間がない間は採用済みにしない。
9. 実注文、デモ注文、資金移動、有料APIの呼出しは常に0件である。
10. 既存14項目の完了条件と進捗率を変更しない。
