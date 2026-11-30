# NotebookLM セッション再取得手順 (NotebookLM Session Retrieval Procedure)

本書は、NotebookLM 自動化モジュール (`notebooklm-audio`) の実行に必要な認証情報（ストレージステート）の再取得と配置の手順を説明する。

## なぜセッションは切れるのか（2026-11-30 実測）

storage state のスナップショットは、抽出から数時間で失効するのが仕様である。

- SID / HSID / `__Secure-1PSID` 等の本体クッキーは有効期限が約2年先で、プロファイル側のサインイン自体は長命。
- 一方で `__Secure-1PSIDTS` / `__Secure-1PSIDRTS` 等の世代トークンは Google が継続的にローテーションしており、`PSIDRTS` は抽出時点で有効期限まで約10分しかなかった実測がある。サーバー側の世代が進むと、スナップショット側の世代は拒否され、未サインイン画面（/trynow）に着地する。

したがって恒久資産は TH80 の専用 Chrome プロファイル（`notebooklm-chrome-profile`）のサインインであり、スナップショットは「切れたら無人で取り直す」運用にする。

## 主経路：自動再取得（ユーザーの操作不要）

TH80 のスケジュールタスク `NotebookLmSessionRefresh` が、対話ログオンセッション内で再取得を行う（Samsung Reminder の `SamsungReminderRecover` と同方式）。

タスクの動作（`C:\Users\centervil\notebooklm-refresh\refresh.ps1`）：

1. CDP（localhost:9222）を確認し、専用 Chrome が未起動ならプロファイル付きで起動する。
2. WSL の `~/run-extract-notebooklm.sh` で storage state を抽出する。
3. 結果を `C:\Users\centervil\notebooklm-refresh\notebooklm-auth.json` に置き、成功マーカー `last-success.txt` を更新する。
4. 自分が起動した Chrome は終了する（元から起動していた場合はそのまま）。

運用側の手順：

1. SSH からタスクを起動する：`schtasks /Run /TN NotebookLmSessionRefresh`
2. `last-success.txt` の更新を確認し、`notebooklm-auth.json` を取得する。
3. dev-container と github-runner の `credentials/` に配置し、`chmod 600` を設定する。
4. CLI のプローブ（サインイン済みホームへの着地）で有効性を確認する。

## 手動フォールバック（プロファイルのサインイン自体が切れた場合のみ）

自動再取得の直後でもプローブが通らない場合は、プロファイル側のサインインが失効している。その場合のみユーザーの操作が必要になる。

1. TH80 のデスクトップで `notebooklm-chrome.bat` を起動する。
2. `centervil.ai@gmail.com` アカウントで Google サインインを行う。
3. サインイン済みの状態で Chrome ウィンドウを開いたままにする。
4. その後は主経路（自動再取得）で抽出・配置・確認を行う。

## セッション切れ（SESSION_EXPIRED）の検知

- CLI が終了コード `2` (`SESSION_EXPIRED`) を返した場合は、まず主経路の自動再取得を行うこと。ユーザーの操作が必要になるのは、手動フォールバックの条件を満たした場合に限る。

## 前提条件

- WSL の mirrored ネットワーク設定（`.wslconfig`）が有効であること（WSL から Windows 側 Chrome の CDP に到達するため）。
