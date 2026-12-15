# D1.2 HTML表の原本照合（部分実装）

2026-11-24（日本時間）。保存済みJPX通知に対する行単位の静的HTML照合を追加した。

## 実装

`src/stock_ai/data/html_preflight.py` の `match_html_row` はHTMLParserでテーブル・行・セルを区別し、指定列に候補コードが完全一致する一意の行を照合する。NFKCと空白除去を行い、b等のセル内マークアップは結合する。script/style/commentと表外の文章をセル値に使わない。二重候補、入れ子table、列/行結合、未閉鎖構造等は拒否し、曖昧な表を自動復元しない。

`audit_html_item` は既存M1の証拠preflightに接続し、manifest・原本のSHAとパス・時刻を確認してから、指定行のセル列全体と期待値を比較する。期待するセルは監査側が明示する宣言であり、市場上の意味や出典の真正性を自動認証しない。表の物理的な位置と列を結果へ保存する。

静的テキストの照合で、CSS・ブラウザ実行後の表示や非表示までは確認しないためrendered_visibility_certification=falseを明示する。itemの自由記述の単位や抽出箇所を、照合済みセルから自動的に適用日付きルールへ変換しない。日付を表外から暗黙に拾って全期間へ割り当てない。

## 保存済み原本への適用

既存 `data/raw/multi-etf-official-20261121-v1/` の1475・1321通知を再利用し、外部再取得は0。

|通知|列指定|確認できた行の内容|
|---|---|---|
|1475 2024年7月22日通知|コード列0|1475、単位1口→10口、その他表→TOPIX500表|
|1321 2026年9月15日通知|コード列1|10月5日、1321、単位1口→10口、1口ETF表→TOPIX500表|

結果は `data/results/jpx-html-row-audit-2026-11-24-v1.json`。入力manifestは `data/results/jpx-html-evidence-manifest-2026-11-24-v1.json`。監査スクリプトはGit管理外の `data/raw/jpx-html-preflight-local-20261124-v1/audit-script.py`。再実行時は出力版名を変更する。

両原本のSHAと行のセルが一致した。通知原本の取得日時を過去の公開時刻へ転記せず、available_at=nullを保持した。出力は全件BLOCKED、qualified_for_real_data=false。既存の資料上の確認と同じ行をプログラムで再照合したもので、実施後の状態・全期間の変更履歴を新たに認証したものではない。

## テストと進捗

`tests/test_html_preflight.py` に合成HTML15ケース追加。表外/他銘柄の値、script/comment、誤った期待値、二重行、未知の列結合・入れ子・未閉鎖構造、不正な列指定、原本改変を検査した。全体pytestは705成功・0失敗（4.56秒）。別途、保存済み実HTML2件の原本照合成功。実データの戦略損益は計算していない。

```bash
cd /Users/yuki/dev/stock-pj
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_html_preflight.py
PYTHONPATH=src .venv/bin/python -m pytest -q
git diff --check
```

D1.2は部分実装。JSON、限定MAXIS PDF、静的HTML表の3経路がある。XLSX等の既存抽出監査との接続、公開時刻の独立根拠、対象・単位・適用区間の意味監査は未完了。資料/照合経路を増やしただけで項目を完了に数えない。D1.3以降のcoverage・市場ルール監査・全体予算管理も別作業として残る。

初期資金10万円・損失予算100円・戦略条件を維持。外部取得・AI呼出し・実注文・デモ注文・有料API・資金移動・実データ損益計算0。採用戦略なし。変更は未コミット。

**残項目：19項目／全20項目（D1.2部分実装）。**
