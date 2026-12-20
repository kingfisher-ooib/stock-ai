# 合成リハーサル LaunchAgent 解除TODO

対象は `com.yuki.stock-pj.after-close-paper-rehearsal` のみ。MARKETSPEED取得LaunchAgentや他のジョブは対象外とする。

解除が必要になる条件:

- 合成パイロットの定期実行を終了する
- 新しい実験ID・ポリシーへ移行する
- ローカル環境を廃止または移設する

実行手順:

```bash
launchctl bootout gui/$(id -u) \
  ~/Library/LaunchAgents/com.yuki.stock-pj.after-close-paper-rehearsal.plist
rm ~/Library/LaunchAgents/com.yuki.stock-pj.after-close-paper-rehearsal.plist
```

確認手順:

```bash
launchctl print gui/$(id -u)/com.yuki.stock-pj.after-close-paper-rehearsal
```

上記確認が「service not found」となれば解除完了。`data/after-close-paper/` の台帳、受入レポート、`data/automation/` のログは監査証跡として保持し、削除しない。
