# 不足日足の取得チェックリスト

2026-11-23。固定条件を維持し、原本再監査から銘柄別・月別の不足日一覧を生成した。既存原本・監査報告は変更していない。

## 変更と検査

`src/stock_ai/data/missing_requests.py`で不足日の和集合を月別に整理する。`scripts/audit_swing_readiness.py`に`--missing-checklist`を追加し、明示SHAで固定した報告から原本監査を実行した後だけ一覧を出力する。coverageは再読込時にもSHA照合する。出力の上書きは拒否する。既存CLIの標準動作と概要のchecked_evidence_countは保持する。

`tests/test_missing_requests.py`で重複排除・月分割・取引なし日の分離・停止状態・件数不整合・再現性を検査し、既存CLIテストにも一覧出力を追加した。全pytestは618成功・0失敗（4.51秒）。実データ損益比較は未実行。

## 生成結果

`data/results/missing-observation-checklist-2026-11-23-v1.json`に5銘柄それぞれの不足270日を記録。合計1,350銘柄日で、同じ日が複数銘柄で欠けることを含む。月数は各14か月。

|対象|範囲|各銘柄不足|
|---|---|---:|
|開発前ウォームアップ|2023-10-04〜12-29|60|
|固定開発期間|2024-01-04〜08-28|161|
|固定既視参考期間|2026-09-01〜11-13|49|

一覧は原本取得作業の依頼単位であり、月全体が欠損している意味ではない。JSONのmissing_sessionsに必要日を列挙した。NAV・調整済み系列を未調整の取引所OHLCVの代替にしない。提供元が取引なしと報告した日は別欄であり、価格の補間要求に含めない。

## macOSでの再現

リポジトリ直下で以下を実行する。出力v2は今回未作成。同名がある場合は新しい版名を選ぶ。

```bash
PYTHONPATH=src .venv/bin/python scripts/audit_swing_readiness.py \
  --readiness data/results/research-readiness-2026-11-23-v10.json \
  --readiness-sha256 d30144ad51da9fe216eed6dd45aae8c92ecc3502862450bae0542706af327edb \
  --coverage data/results/swing-fixed-period-coverage-2026-11-23-v4.json \
  --config config/swing.yaml \
  --calendar data/results/multi-etf-full-calendar-audit-2026-11-21.json \
  --snapshot-index data/results/swing-source-snapshot-index-v3.json \
  --as-of 2026-11-23T08:49:47.653704+00:00 \
  --missing-checklist \
  --output data/results/missing-observation-checklist-2026-11-23-v2.json
PYTHONPATH=src .venv/bin/python -m pytest -q
git diff --check
```

入力v10・日足原本・祝日原本を再監査している。v11や最新の市場事実を独立認証するものではない。生成関数単体は証拠監査器ではなく、CLIが先に実行する原本監査を前提とする。

## 残る開始条件

次は不足原本を利用条件に沿って取得し、URL・取得時刻・SHA-256・価格と出来高の単位を保存する。JPXで自動取得を控えるよう案内される過去日足原本は手動取得する。追加ウォームアップ原本を登録する経路も必要。日足が揃っても、企業行動・売買単位・分配金・判断時点情報・費用と執行仮定・実市場入力契約・全比較集合の事前登録が残る。

今回の外部取得・実データ損益計算・AI呼出し・実注文・デモ注文・資金移動・有料API・コミット・プッシュは0。初期資金10万円・暫定損失予算100円を維持し、ギャップによる超過損失の可能性も維持する。採用戦略なし。適格な実データ評価は0件で、撤回済みの過去の予備計算は保存している。
