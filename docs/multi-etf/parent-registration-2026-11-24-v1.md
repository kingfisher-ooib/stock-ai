# D3.2 親研究の固定登録

2026-11-24（日本時間）。固定450枠と出典を結び付ける登録APIを追加した。今回は合成テスト内の一時workspaceに登録しただけで、研究プロジェクト本体の実データ実験は登録していない。

## 入出力と検査

`src/stock_ai/backtest/parent_registration.py` に `ParentPlan` と `register_parent` を追加した。plan原本SHAを照合し、厳格schemaで未知項目・重複JSONキーを拒否する。固定configから450枠を再生成して、全case_idがちょうど1回ずつ現れることを要求する。

各枠の処置はPLANNEDかEXCLUDED。EXCLUDEDには固定銘柄集合の部分集合（元の優先順）と理由を必須とする。除外銘柄の代替は入力できない。PLANNEDには除外や除外理由を持たせない。各枠にinput/code/evidenceの3役割の参照を要求し、全pinの相対path・実ファイルSHA・重複・参照漏れを検査する。役割の宣言は資料内容の意味監査ではない。

登録bodyに固定matrix、正規化pin、全450処置を保存する。入力計画原本のSHA、作成時刻、親研究IDも保存する。任意の出力ディレクトリを受け取らず、workspace内の `data/parent-research-registry/` に固定する。

同じstoreの排他ロック中に既存登録を走査し、同じ計画内容は親IDだけ変更しても再登録を拒否する。pin IDや入力の並び順を変えても、ファイルの役割・正規path・SHAと各枠の参照に正規化して同一性を判断する。理由・入力・対象そのものが変わる場合は別内容であり、新しい親IDで管理する。これらを横断した実行回数はD3.3で制限する。

保存は既存 `_write_new` の排他的な原子公開を再利用する。同じ親IDは内容が違っても上書きしない。既存レコードには内容digestを付け、通常の改変を検出したら新登録を停止する。ローカルdigestは外部署名・WORMではなく、レコードとdigestの両方を悪意をもって書き換える操作まで防ぐ認証ではない。

## 許可の境界

authorized_runs=0、pnl_runs=0、qualified_for_real_data=false、global_attempt_ledger_implemented=falseを固定する。PLANNEDの存在は実行可能の証明ではない。原本SHAが合っても、公開時刻・適用区間・執行仮定・日足網羅性の監査は別途必要。

登録APIに実行・予算解放・自動再実行の経路はない。複数親研究を通じたグローバル予算、開始済み試行の消費・障害復旧・並行試行はD3.3/D3.4に残る。今回のロックは登録競合用で、試行台帳の実装完了とはしない。

## テストと完了判定

`tests/test_parent_registration.py` に合成workspace19ケース追加。450全除外とPLANNED、別ID/参照ラベル/順序変更の再登録、原本/登録改変、欠落/重複case、不明参照、役割不足、除外理由・銘柄順の異常、上書き、計画SHA・JSON重複キー、権限フラグ挿入を検査した。使用するinput/code/evidenceのファイルは合成文字列で、実際の研究入力として登録していない。

全体pytest734成功・0失敗（4.82秒）。既存の会計・実行器・市場原本・研究結果に変更なし。

```bash
cd /Users/yuki/dev/stock-pj
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_parent_registration.py
PYTHONPATH=src .venv/bin/python -m pytest -q
git diff --check
```

D3.2の固定登録APIと正常/異常検査を完了とする。具体的な実データ原本を使った親研究登録自体は未実施。D1.2は部分実装、D3.3/D3.4は未実装。次は固定store内の親研究を通じた試行数管理と、失敗/中断消費を実装する。

資金10万円・暫定損失予算100円・固定戦略を維持。外部取得・AI/実注文/デモ注文/有料API・資金移動・実データ損益計算0。採用戦略なし、変更は未コミット。

**残項目：17項目／全20項目（完了：D1.1、D3.1、D3.2）。**
