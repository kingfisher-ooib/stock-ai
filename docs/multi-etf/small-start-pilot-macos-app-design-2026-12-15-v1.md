# 少額パイロット Macアプリ設計 v1

## 1. 目的

既存の少額パイロットWeb画面を、ターミナル操作やURL入力なしでFinderまたはDockから1回で起動できるMacアプリにする。既存のPython判定器、ローカル台帳、安全条件を変更せず、起動と終了だけをMacアプリが管理する。

## 2. 対象と対象外

対象は次の範囲に限定する。

- `StockPJSmallStartPilot.app` の起動でローカルサーバーを準備する。
- アプリ内の `WKWebView` に `http://127.0.0.1:8765/` を表示する。
- 既存サーバーが同じパイロットであることをヘルス応答で確認して再利用する。
- アプリが起動したサーバーだけを、アプリ終了時に停止する。
- 起動失敗、ポート競合、サーバー異常を画面に表示し、注文前判定へ進ませない。

次は対象外とする。

- 証券会社への接続、注文送信、デモ注文、資金移動。
- MARKETSPEEDのGUI操作や認証操作。
- 戦略推奨、実データ損益評価、研究ゲートの変更。
- Macログイン時の自動起動、常駐、launchd登録。

## 3. 維持する安全条件

- HTTPサーバーは `127.0.0.1` のみにバインドする。
- READY/BLOCKEDの唯一の判定源は既存の `small_start_manual_pilot` とする。
- アプリ側で数量、費用、損失上限の合格判定を再実装しない。
- チケットと結果は新規JSONとして保存し、原本や既存台帳を上書きしない。
- WebViewは `127.0.0.1:8765` 以外への遷移を拒否する。
- サーバーの識別に、固定サービスIDを含む `/api/health` 応答を使う。単にポートが開いているだけでは再利用しない。
- アプリが起動していない既存プロセスを終了しない。

## 4. 構成

```text
Finder / Dock
      |
      v
StockPJSmallStartPilot.app (AppKit + WKWebView)
      |  1. /api/health を照合
      |  2. 必要な場合だけ子プロセスを起動
      v
run_small_start_pilot_web.py --no-browser
      |
      +--> 127.0.0.1:8765
      |        |
      |        +--> 既存のPython READY/BLOCKED判定器
      |        +--> data/small-start-manual-pilot/ へ新規保存
      |
      +--> data/automation/small-start-pilot-app.log
```

Macアプリは研究ロジックを持たない。起動、同一サービス確認、WebView表示、所有した子プロセスの終了だけを担当する。

## 5. 起動状態遷移

| 状態 | 判定 | 動作 |
|---|---|---|
| STARTING | アプリ起動直後 | 起動画面を表示し、ヘルス確認を開始 |
| REUSING | 正しいサービスが既に応答 | 既存サーバーを所有せずWebViewを表示 |
| LAUNCHING | ポート未使用 | Pythonを子プロセスとして起動し、最大10秒待機 |
| READY | 正しいヘルス応答を確認 | パイロット画面を表示 |
| BLOCKED | ポート応答が別サービス | サーバーを起動せずエラー表示 |
| FAILED | Python不在、早期終了、時間超過 | エラー表示し、注文前画面へ進ませない |
| TERMINATING | アプリ終了 | 自分が起動した子プロセスだけを終了 |

## 6. ヘルス契約

`GET /api/health` は認証不要のローカル読取専用APIとし、次の固定識別値を返す。

```json
{
  "service": "stock-pj-small-start-pilot",
  "status": "ready",
  "orders_sent": 0,
  "broker_adapter_calls": 0
}
```

MacアプリはHTTP 200と全固定値が一致した場合だけ既存サーバーを再利用する。異なる内容、JSON不正、タイムアウトは同一サービスとみなさない。

## 7. プロセス所有権

- Macアプリが `Process` で起動したPythonだけを `ownedProcess` として保持する。
- 既存の正常サーバーを再利用した場合は `ownedProcess` を持たない。
- アプリ終了時は `ownedProcess` が実行中の場合だけ終了要求を送る。
- 強制終了、広いプロセス名検索、`pkill` は使わない。
- Pythonの標準出力と標準エラーは既存ログへ追記し、台帳とは分離する。

## 8. 失敗時の扱い

- ポート競合では相手プロセスを停止せず、競合を表示する。
- `.venv` または起動スクリプトが無い場合はエラー表示する。
- 10秒以内に正しいヘルス応答がなければWebViewを表示しない。
- WebViewの外部遷移要求は破棄する。
- 失敗をREADY、注文可能、研究完了として記録しない。

## 9. 配布と撤去

ビルド元は `automation/macos/StockPJSmallStartPilot/`、成果物は `automation/macos/StockPJSmallStartPilot.app` とする。検証後に `/Users/yuki/Applications/StockPJSmallStartPilot.app` へ新規配置または同アプリだけを更新する。

撤去時はアプリ本体だけを削除対象にできる。`data/small-start-manual-pilot/`、`data/automation/`、研究資料、原本、監査結果は削除しない。

## 10. 検証条件

- ヘルスAPIの正常、404、セキュリティヘッダーをテストする。
- Macアプリが固定ループバック以外へ遷移しないことをソース検査する。
- アプリに証券API、MARKETSPEED、AppleScript、注文送信処理が含まれないことを検査する。
- Swiftビルド、コード署名検証、既存Webテスト、全体テスト、`git diff --check` を実行する。
- 実機でアプリを起動し、ヘルス応答とパイロット画面表示を確認する。
- 実注文、デモ注文、資金移動、実データ損益評価の実行回数が0であることを維持する。
