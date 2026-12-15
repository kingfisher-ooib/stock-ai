# D1.2 JSON原本の抽出値照合（部分実装）

2026-11-24（日本時間）。既存M1証拠manifest検査に接続する、JSON原本の宣言フィールド照合を追加した。

## 実装

`src/stock_ai/data/extraction_preflight.py` に別バージョンのExtractionPlanと `audit_json_extractions` を追加した。planのSHA、manifestのSHA、原本のSHAを順番に照合する。最初に既存 `preflight_market_evidence` を呼び、時刻・パス・原本の構造検査を再利用する。原本の再読込にもSHAと境界を確認する。

planはitem_id、JSON Pointerによるレコード位置、銘柄・金額・単位の各フィールド名と期待値を指定する。期待値はmanifestの該当itemと矛盾してはならない。金額や単位を別行から拾わず、同じレコードの文字列表現で照合する。数値と文字列を黙って相互変換しない。1口と10口、分割前後の基準は宣言されたunit_basisと完全一致させる。

重複・未知item、異なる銘柄/金額/単位の宣言は拒否。原本欠落/改変、不正JSON、重複JSONキー、解決不能なPointer、別フィールド、数値型と文字列型の不一致は理由付きで照合不成立とする。未検査itemのIDを出力し、planに書かなかった項目を検査済みとしない。

返すfield_matchは指定したJSONフィールドの照合に限る。フィールド名の市場上の意味・発行者の真正性・改訂履歴の網羅性・当時の公開時刻は認定しない。semantic_certificationとpublication_time_certificationはfalse。全体statusはBLOCKED、qualified_for_real_data=false、損益実行0を維持する。

既存の抽出箇所を表す自由記述extraction_locatorと、新planの厳密なrecord_pointerは自動同一視しない。reportに実際に使用したPointerを保存する。PDF/HTML/XLSXの表や文章を汎用JSONとみなす入力変換は追加していない。

## 検査

`tests/test_extraction_preflight.py` に合成JSON原本19ケースを追加。正常照合でも市場評価を解禁しないこと、単位/金額/銘柄違い、別行・別フィールド、非標準配列添字、重複キー、不正JSON、原本改変、plan SHA不一致、再現性を確認した。

追加19成功・0失敗。全体 `PYTHONPATH=src .venv/bin/python -m pytest -q` は675成功・0失敗（4.53秒）。市場データを用いた抽出値の実証や実データ損益比較は今回実施していない。テスト用の文字列は合成データであり、価格・分配実績として保存していない。

```bash
cd /Users/yuki/dev/stock-pj
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_extraction_preflight.py
PYTHONPATH=src .venv/bin/python -m pytest -q
git diff --check
```

## 残件と完了判定

D1.2は部分実装。今回のコードはJSONの特定フィールドの一致まで。PDF/HTML等の形式別抽出・既存原本監査器との意味的接続、発行者/資料の対象確認、公開時刻根拠の独立照合が残る。利用可能時刻を宣言するだけで過去の判断へ使用可能にしない。全体20項目の新しい完了は0で、D1.1のみ完了のまま。

既存仕様・スキーマ・原本・研究結果を変更していない。初期資金10万円・損失予算100円を維持する。外部取得・AI呼出し・実データ損益計算・実注文・デモ注文・有料API・資金移動0。採用戦略なし。変更は未コミット。

**残項目：19項目／全20項目（完了：D1.1、D1.2は部分実装）。**
