# 最新coverageを含む原本再監査

2026-11-26。前回発見した旧readinessのコードSHA差分を、新しい研究報告版で明示的に解決し、最新coverageを原本から再監査した。旧版の原本・SHA・未コミット変更は上書きしていない。

## SHA差分の扱い

旧readiness v11に固定された `scripts/audit_swing_readiness.py` と `tests/test_readiness_audit.py` は、後続のチェックリスト機能追加に伴い現在の作業ツリーとSHAが異なっていた。`git show HEAD` の読み取りで、旧SHAに一致する版が既存コミットに残っていることを確認した。旧SHAを現行ファイルが満たしたことにしたり、ファイルをリセットしたりしていない。

新しい `data/results/research-readiness-2026-11-26-v12.json` には、2件の旧・現SHAを `historical_reference_replacements` として記録し、現行版を明示して固定した。その他の旧参照はすべて旧SHAと一致することを確認。2026-09-01〜02の新原本、snapshot index、coverage、前回の差分報告を別途追加した。

## 原本監査

v12を明示SHA `3df66ad585835db41e7769586163df52aa64b27a8335671e1c000abb80b2d866` で固定し、`audit_swing_readiness.py` を実行。登録された証拠50件のSHAを照合し、日足coverageを原本から再計算して保存済みcoverageと一致した。期間直前の60営業日も祝日原本・一般休場規則から再計算した。

|各候補|固定期間|raw取得済み|固定期間不足|追加warmup不足|合計不足|
|---|---:|---:|---:|---:|---:|
|1475・1306・1321・1346・2558|698|490|208|60|268|

各候補の独立価格照合は1営業日。5候補の不足は合計1,340銘柄日。検査済みrawと独立価格照合を混同しない。取引停止の例外、企業行動・分配金・費用・執行可能性や当時の公表時刻は、SHA一致だけでは証明されない。

- 原本監査：`data/results/readiness-originals-audit-2026-11-26-v2.json`
- 不足日一覧：`data/results/missing-observation-checklist-2026-11-26-v2.json`
- 状態参照版：`data/results/research-readiness-2026-11-26-v13.json`

v13はv12の監査結果を参照する版であり、v13自身を同じ監査で自己認証しない。未使用期間なし、採用戦略なし、実市場損益評価の許可はfalse。

## テスト・再現

readiness・coverage・不足日一覧の関連pytest60成功・0失敗（0.34秒）。前回の全体pytestは866成功・0失敗で、今回はアプリコード変更がないため全体は再実行していない。出力2件の件数とSHAをPythonで確認した。

```bash
cd /Users/yuki/dev/stock-pj
PYTHONPATH=src .venv/bin/python scripts/audit_swing_readiness.py \
  --readiness data/results/research-readiness-2026-11-26-v12.json \
  --readiness-sha256 3df66ad585835db41e7769586163df52aa64b27a8335671e1c000abb80b2d866 \
  --coverage data/results/swing-fixed-period-coverage-2026-11-26-v5.json \
  --config config/swing.yaml \
  --calendar data/results/multi-etf-full-calendar-audit-2026-11-21.json \
  --snapshot-index data/results/swing-source-snapshot-index-v4.json \
  --as-of 2026-11-25T23:49:03.884881+00:00 \
  --output data/results/readiness-originals-audit-2026-11-26-v3.json
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_readiness_audit.py tests/test_coverage_inventory.py tests/test_missing_requests.py
git diff --check
```

v3出力は今回作成していない。同名があれば新しい版名を選ぶ。さらにwarmup原本の固定期間外登録、各銘柄の売買単位・分割・分配金・情報時刻、執行費用と実市場契約が残る。実データ損益計算、実注文、デモ注文、有料API、資金移動、外部取得は今回0。変更は未コミット。残14／20。

## 状態版の表記訂正

v12/v13の `free_increment_acquisition` は旧2026-08-31取得の継承情報であり、新しい2日分は `raw_coverage_change` に記録されていた。読者が最新取得を誤認しないよう、旧版を保持したままv14で `previous_free_increment_acquisition` と `latest_free_increment_acquisition` に分けた。v14もv12の監査を参照する版で、v14自身の再監査を意味しない。
