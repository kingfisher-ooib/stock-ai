# D1.2 MAXIS確定通知PDFの原本照合（部分実装）

2026-11-24（日本時間）。JSON照合に続き、保存済みPDF原本から銘柄・分配額・口数単位・文書日・支払開始予定日を取り出して証拠manifestと照合する経路を追加した。

## 実装と対象範囲

`src/stock_ai/data/pdf_preflight.py` の `extract_maxis_final_page` はMAXISの確定通知の限定テンプレート用。発行者名・通知タイトル・確定表現、文書日と予定日が一意であること、銘柄コードを含む同一行に口数と金額があることを検査する。他ETFの行から額を借りず、複数行・複数候補行・未知テンプレートは未解決とする。NFKCで全角表現を正規化するが、金額の桁区切りは別途検査する。

`audit_maxis_pdf_item` は既存preflightを呼んでmanifestのSHA、時刻、path、source参照を検査し、読み直した原本のSHAを照合してから指定ページを抽出する。宣言金額・単位・文書日が異なる場合は照合不成立。抽出結果は返すが、誤った入力を自動修正して実行へ流さない。

pypdfは任意の読取依存。プロジェクトの.venvには現時点で未導入のため、その環境での実PDF読取はpdf_reader_unavailableとしてBLOCKEDになる。今回の実原本照合にはpypdf入りの既存Codex同梱Pythonを使用し、プロジェクト依存やlockファイルを変更していない。アダプターの恒久的な依存追加・CLI化は未実施。

このアダプターは公開時刻、権利日、現金利用可能日を抽出・認定しない。予定日を実際の支払日へ置き換えない。発行者の本文表記チェックは発行者サイトの真正性の独立認証ではない。全出力status=BLOCKED、qualified_for_real_data=false。後続の期間・企業行動・執行条件の監査へ自動昇格させない。

## 保存済み実原本への適用

外部再取得なし。前回保存した確定通知2件を使用した。

|対象|コード行の額|単位|支払開始予定日|原本照合|
|---|---:|---:|---|---|
|1346 2024年1月分|282円|1口|2024-02-22|一致|
|1346 2026年1月分|368円|1口|2026-02-24|一致|

原本と目視確認は `maxis-final-notice-audit-2026-11-24-v1.md` を参照。今回のコードは同じ原本を再抽出している。実市場証拠manifestを `data/results/maxis-market-evidence-manifest-2026-11-24-v1.json`、レポートを `data/results/maxis-pdf-preflight-audit-2026-11-24-v1.json` に新規保存した。実行スクリプトはGit管理外の `data/raw/maxis-pdf-preflight-local-20261124-v1/audit-script.py` に保持した。再実行する場合は同名出力を上書きせず新しい版名に変更する。

manifestのunit_basis=quoted_units:1は文書中の引用単位を表すだけで、分割前後の権利口数へ変換済みという意味ではない。両sourceのavailable_atはnull、availability_basisはunconfirmed。文書日だけで当時の判断入力には使えない。

## テストと残件

合成テキストと合成parserを使う追加pytest15件成功。コード/額/単位の誤参照、別発行者、見込表現、重複候補行、不正日付、ページ違い、読取依存不在、原本SHA不一致を検査した。合成parserテストとは別に、同梱Pythonで実原本2件の金額と予定日を照合し成功した。

全体pytestは690成功・0失敗（4.51秒）。プロジェクトpytest自体で実PDFライブラリを動かしたという意味ではない。

```bash
cd /Users/yuki/dev/stock-pj
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_pdf_preflight.py
PYTHONPATH=src .venv/bin/python -m pytest -q
git diff --check
```

D1.2は部分実装のまま。HTML・XLSX等の既存抽出器との監査接続、他発行者/他PDF形式の明示的な対応範囲、公開時刻と適用区間の独立した根拠確認が残る。D1.1以外の項目を完了として減らさない。

初期資金10万円・暫定損失予算100円・固定戦略は維持。外部取得、実データ損益計算、実注文、デモ注文、有料API、資金移動、AI呼出し0。実PDFの文書値抽出は戦略の損益評価ではない。採用戦略なし。変更は未コミット。

**残項目：19項目／全20項目（D1.2部分実装）。**
