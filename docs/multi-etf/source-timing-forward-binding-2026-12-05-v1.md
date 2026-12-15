# 公表時刻・当時版の未認証結果をフォワード入口へ接続

2026年12月5日時点。D1.2の完了条件を変更せず、「過去時点の公表時刻と、その時点で利用可能だった版を独立資料で確認できない」という結果を、実市場フォワード開始登録の必須停止条件へ接続した。

`config/market-source-timing-policy-v1.json` は、取得時刻を過去の公表時刻として扱わず、PDF内部メタデータも公表時刻として扱わない。readiness、楽天原本索引、JPX日次価格監査、JPX株式相場表監査の4証拠pinを市場preflightから再確認する。

時点checkpointは `data/results/market-source-timing-checkpoint-2026-12-05-v1.json`（SHA-256 `fda5e8580519ea03a7e170caded0c935916a84ada551f64d327538297365d2eb`）。過去公表時刻認証false、判断時点版認証false、実行許可0、損益run 0である。方針SHA-256は `a2b460d53afa01b296f0fa9c7b2b6728cf17b66472a613ab4632567852a3f1c9`。

このcheckpointを必須入力にした最終開始登録は `data/results/market-forward-start-registration-2026-12-05-v2.json`（SHA-256 `dcfb88249c6f881e608066ee4c4aa96a415f94401ae3e6e3c9395a08e7a675a7`）。時点情報が未認証のため、観測読込・状態初期化・執行アダプター呼出し・注文・指標・損益より前に停止する。

これによりD1.2の「認証結果を実市場入口へ接続」は完了とする。一方、肝心の過去公表時刻・当時版の独立検証は未完であり、D1.2全体を完了にはしない。
