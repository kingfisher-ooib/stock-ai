# 株式ETF少額手動取引パイロット

研究用14項目の合格条件を変更せず、実データ研究の完了を待たずに「注文前検査・数量計算・手動約定記録」の運用手順だけを小さく開始する別経路である。システムは銘柄や売買時点を推奨せず、ユーザーが選んだ意図を検査する。注文API、MARKETSPEEDの注文画面、AppleScript発注、資金移動には接続しない。

固定上限は口座基準10万円、1取引モデル損失100円、建玉1、1日1注文、建玉上限1万円、最大保有7暦日。現物買いだけを対象とする。数量は、損失予算、現金、建玉上限から求めた最小ロット数を、認証済み売買単位へ切り下げる。逆指値はギャップ時に100円を超える損失を防げないため、100円は保証額ではなく注文前モデル上限である。

注文票を作るには、ユーザーが選択した銘柄、15分以内の価格と市場状態、現在の売買単位と呼値、値幅制限、注文受付状態、保有期限までの企業行動・分配金確認、現金残高、手数料、スプレッド、スリッページ、往復費用予約、指値、保護的退出価格が必要である。不明、古い、未認証、制限中、既存建玉あり、当日注文済み、未解決注文あり、当日損失100円到達のいずれかでは注文票を作らない。

入力雛形は `config/small-start-manual-intent-template-v1.json`。値を新しいJSONへコピーして埋め、次のコマンドで新規注文票を作成する。

```bash
.venv/bin/python scripts/build_small_start_manual_ticket.py \
  --intent /absolute/path/to/intent.json \
  --output /absolute/path/to/new-ticket.json
```

出力が `READY_FOR_USER_MANUAL_ENTRY_NOT_STRATEGY_VALIDATION` の場合だけ、記載数量と指値をユーザーが証券画面へ手動入力できる。直前に価格と市場状態を再確認し、保護的退出も手動で入力・確認する。システムは注文を送らない。`BLOCKED_NO_MANUAL_TICKET` の場合は `reason_codes` を解消するまで注文しない。

手動注文後は、証券会社の明示的な受付・約定結果から報告JSONを作り、次のコマンドで新規受領記録を保存する。注文番号そのものは保存せずSHA-256を保存する。OHLCVから約定を推測しない。

```bash
.venv/bin/python scripts/record_small_start_manual_outcome.py \
  --ticket /absolute/path/to/ticket.json \
  --report /absolute/path/to/broker-report.json \
  --output /absolute/path/to/new-receipt.json
```

部分約定、退出未設定、受付後未解決では新規注文を停止する。受領記録は損益を計算せず、研究成績、実データ損益、14項目の完了率へ算入しない。

要件定義は `docs/multi-etf/small-start-manual-pilot-usdm-2026-12-15-v1.csv`、固定方針は `config/small-start-manual-pilot-v1.json`、監査結果は `data/results/small-start-manual-pilot-2026-12-15-v1.json`。
