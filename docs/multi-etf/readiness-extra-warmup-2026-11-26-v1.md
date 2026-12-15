# 追加ウォームアップ原本とreadinessの接続

2026-11-26。固定期間外warmupの別indexを、既存readiness原本再監査と接続した。`audit_readiness_with_warmup` は基準readinessとcoverage/indexを既存監査器で検証し、追加indexのSHAを別途要求。追加原本は既存のrange監査器で再読込する。基準の固定期間raw件数と再集計結果が一致しない場合は停止する。

追加原本により取得できた日だけ、該当銘柄のwarmup_periodsと合計欠損を更新。固定期間内の不足日やprovider no-tradeを期間外取得と混同しない。no-tradeは価格ではないため、欠損とは別欄に記録し、市場停止・実データ適格の証拠とはしない。基準readinessを改変せず、追加分の監査結果として返す。合格経路・損益計算はない。

CLI `scripts/audit_readiness_warmup.py` は入力SHAと新しい出力名を必要とし、出力の上書き・パス逸脱を拒否する。空の追加indexで実原本を再監査した `data/results/readiness-with-extra-warmup-2026-11-26-v1.json` は、各候補の固定期間490日・追加warmup 0/60日・合計不足268日を確認。実市場適格false。

合成テスト5件追加。追加原本の1日取得をシミュレーションし、元の基準を変えずに対象銘柄のみ減算、index改変・逸脱・CLI上書きを拒否する。うち1件はsynthetic J-Quants JSON/manifestを用い、実際のraw監査器を通して原本改変を拒否した。全pytest877成功・0失敗（11.92秒）。

D1.3はreadiness接続まで進んだが、追加ウォームアップの実原本60日・他の不足日、個別の取引停止情報・別形式の登録経路は未完了。データ不足を埋めるまでは完了に数えない。実データ損益・実注文・外部取得0。旧原本・旧結果維持、変更未コミット。残14／20。
