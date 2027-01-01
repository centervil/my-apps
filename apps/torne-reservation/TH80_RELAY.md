# TH80中継エージェント 設計・アダプタ仕様

## 概要
TH80中継層は、公開層（OCI / Tailscale Funnel）と宅内PS3・トルネ環境を安全に仲介するアダプタ構成の常駐エージェントである。
Python標準ライブラリのみで動作し、tailnet側インターフェースでのみ待ち受ける。

## 機能要件とアダプタ境界
1. **PS3電源管理**:
   - 起動: Bluetooth偽装起動スクリプトを環境変数 `PS3_BLUETOOTH_START_SCRIPT` から実行。
   - 状態確認: webMAN HTTP (`http://<ps3_ip>/cpursx.ps3` 等、timeout 20秒以上、連打禁止、トルネ終了後60〜90秒は待機)。
   - 電源オフ: `/shutdown.ps3?vsh`。無操作タイムアウトでも電源オフ。
   - 応答なし時: 「本体の電源ボタンで再起動が必要」と状態に明示。
2. **EPG・録画・予約取得**:
   - FTPクライアントを用い、PS3内（または外付けHDD上）の `PvrContent.db` と `pvr_reserve_list.reg` を読み取り専用で取得。
3. **予約書き込み**:
   - DB更新＋ `pvr_reserve_list.reg` 生成を行いアップロード。再ダウンロードによりSHA-256ハッシュの一致を検証。
   - 書き込みはトルネ終了後・XMB状態でのみ許可。鍵付き録画には一切触らない。
4. **トルネ通常起動・終了**:
   - 仮想パッド操作 ＋ `/xmb.ps3$exit` による通常起動・終了。直接起動でタイマーセットを代用しない。

## Windows自動起動（タスクスケジューラ想定） & 自動更新（Pull型）
- Windowsタスクスケジューラ登録スクリプト例 (`scripts/install-th80-relay.ps1` 相当):
  ```powershell
  Register-ScheduledTask -TaskName "TorneTH80Relay" -Action (New-ScheduledTaskAction -Execute "python.exe" -Argument "C:\torne-relay\relay_agent.py") -Trigger (New-ScheduledTaskTrigger -AtStartup) -RunLevel Highest
  ```
- 自動更新: GitHub Actions等を使わず、エージェント側が定期的にGitHub / 内部レポジトリから pull し再起動する Pull 型メカニズムを採用。
