# UTM仮想Macの限定ホスト実行経路 v1

## 目的

ホストMacからUTMの仮想Macへ、MARKETSPEEDの読み取り専用取得を要求する経路を作る。UTMのApple仮想化では `utmctl exec` が使えず、VirtioFSだけではゲスト内のコマンドを起動できないためである。

この文書は準備済み構成を記録する。2026-12-20 にゲスト内のRemote Loginを有効化し、ゲスト画面で取得したED25519公開鍵とホストからの鍵走査値が一致したため、専用known_hostsへ登録した。固定コマンドによる要求ファイル作成も確認した。ゲストLaunchAgentによる要求消費と実機5銘柄取得は未検証である。これらを実施しただけでは品質認証、日足の確定性、実データ損益計算の許可を意味しない。

## 構成

```text
ホスト: scripts/marketspeed_utm_host_control.py
  └─ SSH（専用ed25519鍵・既知ホスト固定・パスワード禁止）
       └─ ゲスト: 固定 command= の stock-pj-capture-request
            └─ VirtioFS の control/inbox に日付だけの要求JSONを原子的に作成
                 └─ ゲストAquaセッションの LaunchAgent
                      └─ 既存 run_capture.rb（日々・原株価、5銘柄、注文0）
                           └─ VirtioFS out/ に READY.json を最後に作成
                                └─ ホスト既存 importer がハッシュ検証して隔離コピー
```

SSH自体は要求ファイルを置くだけであり、任意のシェルコマンド、ポート転送、TTY、Agent forwarding、X11 forwardingは許可しない。同一取引日の未処理要求は1件に制限する。ゲストAgentは処理中断を再実行せず、`REQUEST_INTERRUPTED_BEFORE_RESULT` として記録する。GUIのアクセシビリティ操作は、ゲストのログイン済みAquaセッションに限定する。したがって、SSHの親プロセスにTCC権限を付与してMARKETSPEEDを操作する構成ではない。

要求の処理結果は一度だけ書き込み、runnerの終了コードと最大2 KiBの診断出力を残す。観測JSONは同一ディレクトリの一時ファイルへ完全に書き込み、fsyncした後にrenameする。途中停止・文字コード不正があっても、0バイトの観測記録を公開しない。

ゲスト側インストーラを再実行した場合、既存LaunchAgentは `kickstart -k` で再起動する。更新したRuby方針がメモリ上の旧プロセスに残らないためであり、要求の再送・再実行ではない。

Agentは起動時および最長60秒ごとに、自己の `/usr/bin/osascript` がMARKETSPEEDのウインドウ集合を読めるかを検査し、`control/agent-health.json` に記録する。単にSystem Eventsのプロセス一覧を読めるだけでは合格にしない。ホスト送信器は `ACCESSIBILITY_READY` 以外では新規要求を送らない。したがって、TCC拒否が判明している環境で毎日失敗する要求を積み上げない。

## 事前条件と安全上の境界

- UTMはNAT/共有ネットワークのままにし、外部公開のポート転送は追加しない。
- パスワード認証を使わない。秘密鍵はホストの `~/.ssh/stock-pj-utm-capture_ed25519` にだけ保存し、プロジェクト・VirtioFS・ログへコピーしない。
- 実行可能な遠隔要求は `capture --date YYYY-MM-DD` だけである。日付はゲスト側でも再検査する。
- 要求器と既存取得器はいずれも注文・デモ注文・資金移動を実装しない。`orders=0` 以外の要求は拒否する。
- ゲストの画面ロック、未ログイン、アクセシビリティ拒否、ネットワーク切断、5銘柄不完了では `READY.json` を生成しない。

## 実施済みの接続基盤

2026-12-20 に、ゲストの「リモートログイン」が有効であることを設定画面で確認した。ゲスト側の `ssh-keyscan localhost` が返したED25519公開鍵と、ホスト側から `192.168.64.2:22` を走査して得た公開鍵のbase64値は一致した。確認したホスト鍵フィンガープリントは `SHA256:xrgN0sBBmD/3b9p5jOjVoQQKmt+jE7NkKV04rnE4RY0` であり、専用の `~/.ssh/stock-pj-utm-capture_known_hosts`（モード0600）に登録した。

これは接続先固定の根拠であり、MARKETSPEED画面操作・データ品質・日足確定性の認証ではない。

## 初回セットアップ手順（ゲスト側で一度だけ）

この手順はRemote Loginを有効化するため、実行時に仮想Macの管理者パスワードが必要になる。ホストから外部公開する操作ではないが、VM内のSSHサービスを開始するセキュリティ変更であるため、実施前に利用者が内容を確認する。

1. ホストで専用鍵の公開鍵だけをVirtioFSへ配置する。

   ```sh
   cd /Users/yuki/dev/stock-pj
   .venv/bin/python scripts/prepare_marketspeed_utm_host_control.py
   .venv/bin/python scripts/prepare_marketspeed_utm_bridge.py
   ```

2. 仮想MacのTerminalで、現在ログインしているゲストユーザーとして限定鍵と実行器を配置する。

   ```sh
   cd "/Volumes/My Shared Files/utm-visitor-bridge"
   zsh tools/automation/utm/guest/install_host_control.sh
   ```

3. 仮想Macの「一般 → 共有 → リモートログイン」で、Remote Loginを有効化する。パスワードログインはこの構成で使用しない。

   ```sh
   sudo systemsetup -setremotelogin on
   ```

4. ホストで、ゲストTerminalの `ssh-keyscan localhost` が示すED25519公開鍵を、ホストから対象IPへ走査した公開鍵と照合してから、専用known_hostsファイルへ登録する。macOSゲストでは通常の `/etc/ssh/ssh_host_ed25519_key.pub` が存在しないため、存在を仮定しない。ここは中間者接続を防ぐため、省略しない。

5. 上記の照合後、単日要求をdry-runではなく送る。

   ```sh
   .venv/bin/python scripts/marketspeed_utm_host_control.py --date 2026-12-18
   ```

要求受付と取得成功は別である。`data/utm-visitor-bridge/control/results/` の終了記録、`out/<run>/READY.json`、ホストimporterの検査を順に確認する。

## 未検証事項

- 更新済みLaunchAgentによる要求消費と、再起動後の自動復帰。
- LaunchAgentのTCC帰属とアクセシビリティ操作。
- 5銘柄の実機完走、原株価、CSVと楽天CSVの期間比較、当日確定日足の期限、連続5営業日。

## 2026-12-20 の隔離実行記録

更新後のAgentはホスト要求 `20261220T114208Z-1328819051` を一度だけ消費し、結果JSON・runner出力・観測JSONを残した。取得は失敗（exit status 2）であり、`GUEST_FAILURE.txt` の実測理由は `osascriptには補助アクセスは許可されません。 (-25211)` であった。これはゲストTerminalでの対話操作ではなく、LaunchAgentが起動した `/usr/bin/ruby` / `/usr/bin/osascript` のTCC帰属にアクセシビリティ権限がないためである。

この結果により、要求の重複実行防止・終了記録・0バイト観測防止は動作を確認できた。一方で、無人GUI取得は不合格のままである。一般用途の `/usr/bin/ruby` または `/usr/bin/osascript` へ広範なアクセシビリティ権限を付与することは、最小権限の要件に反する可能性があるため自動では行わない。専用署名アプリへUI操作を移すか、利用者がこの権限拡大を明示承認するまで、本番スケジュールは登録しない。

これらが確認されるまで、既存の本番取得を置換・停止せず、UTMデータは `UNVERIFIED` の実験結果として隔離する。
