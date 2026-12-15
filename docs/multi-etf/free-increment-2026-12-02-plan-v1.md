# Free日足の追加取得準備（2026-12-02）

2026-09-09の5候補は、2026-12-01の固定期間coverageでいずれも未取得。12週間の保守的UTC境界 `2026-12-02T00:00:00+00:00` より前に、新しい取得計画を登録した。原本・旧coverageは変更していない。

計画 `data/results/jquants-free-increment-plan-2026-12-02-v1.json` のSHA-256は `3c477395168357d2640b4e113eb3919c4c5adc0af9330f9bbc8bee483e73ecaa`。5候補各1件、13秒以上の間隔、再試行なし、失敗時停止。境界前は認証情報を読まずAPIを呼ばない。現時点で取得・API呼出しは行っていない。

境界後にFree条件と未取得状態を再確認したうえで以下を一度実行する。実際に取得できた場合も、独立したOHLCV照合、過去時点の情報、企業行動、費用を証明するものではない。

```bash
PYTHONPATH=src .venv/bin/python scripts/collect_free_increment.py \
  --plan data/results/jquants-free-increment-plan-2026-12-02-v1.json \
  --plan-sha256 3c477395168357d2640b4e113eb3919c4c5adc0af9330f9bbc8bee483e73ecaa
```

取得後は新規原本とSHAを監査してcoverageを別版で更新し、研究の事前条件に照合する。実市場損益計算と実注文は行っていない。残り14項目は変わらない。

境界前の起動確認は `Free availability boundary not reached; no API calls` で停止した。費用検査・合成寄付・取得起動器の関連テスト43件成功・0件失敗。`git diff --check` は問題なし。
