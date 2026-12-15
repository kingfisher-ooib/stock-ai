# M1 実市場証拠preflightの入力契約

2026-11-24（日本時間）。残設計のD1.1に対応する証拠manifestの別バージョン契約と検査APIを実装した。M1全体と実データ実行器は未完了。

## 追加した機能

`src/stock_ai/data/market_preflight.py` に `MarketEvidenceManifest` と `preflight_market_evidence` を追加した。schema_versionは `stock-ai-market-evidence-preflight-1`、用途はevidence_inventory_only。合成スキーマからの自動変換や、実行可能とする入力フラグは受け付けない。既存 `swing_v3_schema.instant` と重複JSON検査を再利用する。

sourceはID、リポジトリ相対原本path、HTTPS URL、SHA-256、取得時刻、文書日、利用可能時刻または未確認、時刻根拠を持つ。itemはID、出典、固定候補コード、証拠種別、原本内の抽出箇所、単位基準、任意のquoted_amountを持つ。原本データそのものをOHLCVや企業行動へ変換する型はまだ実装していない。

型の厳格検査、余剰項目、重複JSONキー/ID、非標準の金額文字列、パス逸脱・シンボリックリンク逸脱・同じ原本への別名参照、不明source参照、未来の取得/公開/manifest時刻を拒否する。取得はmanifest作成以前、公開時刻は原本観測以前であることも検査する。observed根拠の時刻は取得時刻と一致させる。documented_publicationは入力者の宣言だけで真正性を確認済みにしない。

原本不在・SHA不一致・当時の利用可能時刻未確認はBLOCKEDのreason_codeとして返す。取得日時を当時の公表日時へ書き換えない。出典と抽出箇所を指定できても、市場事実・適用期間の意味監査は未実装という理由を各itemに付ける。実行契約も未実装なので、全ケースでqualified_for_real_data=false、PnL実行0。

## 検査結果

`tests/test_market_preflight.py` の合成証拠38件が成功。正常な原本でも実行許可を与えないこと、時刻矛盾、偽のPASSフラグ、旧スキーマ、不正金額、重複・原本改変/欠落・パス逸脱を確認した。数値や文書は合成fixtureであり、実際の市場資料の確認結果ではない。

全体 `PYTHONPATH=src .venv/bin/python -m pytest -q` は656成功・0失敗（4.63秒）。直前618件から38件追加。市場の収益性比較・外部取得・実注文・デモ注文・有料API・資金移動・AI呼出し0。既存の固定スキーマ・実行器・原本・結果は変更していない。

macOSでの検査：

```bash
cd /Users/yuki/dev/stock-pj
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_market_preflight.py
PYTHONPATH=src .venv/bin/python -m pytest -q
git diff --check
```

## 完了対象と残件

D1.1「合成形式とは別の厳格な証拠manifest契約・validator」は今回の実装と正常/異常系テストで完了とする。証拠種別ごとの市場レコード検査、原本の意味/PIT監査、日足coverageとwarmupの接続、企業行動の適用区間照合、開始条件の論理積はD1.2〜D1.5に残る。既存監査器にこのmanifestを置くだけで接続済みにはしない。CLI・具体的な実原本manifestの登録も今後の作業。

D1.2は出典・時刻・SHAの構造検査まで部分実装し、抽出の意味とPITの証拠検査は未完了。新規schemaへの全市場レコード登録を終えたわけではない。会計や戦略のリリース判定を緩和していない。

20項目の進捗は `data/results/remaining-design-progress-2026-11-24-v1.json` に固定する。資料を追加しただけの項目は完了にしていない。次はD1.2の出典・抽出/PIT監査と既存原本監査との接続。日足不足各270日、実データ用登録前の予算0、採用戦略なしを維持する。今回の変更は未コミット。

**残項目：19項目／全20項目（完了1：D1.1）。**
