# NotebookLM セッション再取得手順 (NotebookLM Session Retrieval Procedure)

本書は、NotebookLM 自動化モジュール (`notebooklm-audio`) の実行に必要な認証情報（ストレージステート）を再取得し、環境に配置する手順を説明する。

## 前提条件
1. WSLの mirrored ネットワーク設定（`.wslconfig`）が有効であること。
2. Windows側（TH80 デスクトップ）からブラウザ操作ができること。

## 手順

### 1. Windows側でのサインイン保持
1. TH80 のデスクトップで `notebooklm-chrome.bat` を起動する。
2. `centervil.ai@gmail.com` アカウントで Google サインインを行う。
3. サインイン済みの状態で Chrome ウィンドウを開いたままにしておく。

### 2. WSL側でのセッション抽出
1. TH80 の WSL ターミナルを開く。
2. 以下のコマンドを実行して CDP 経由で storage state を抽出する：
   ```bash
   ~/run-extract-notebooklm.sh
   ```

### 3. 認証ファイルの配置とパーミッション設定
1. 生成された `notebooklm-auth.json` を dev-container および github-runner の `credentials/` ディレクトリに配置する。
2. 適切なパーミッション（読み取り専用・セキュリティ保護）を設定する：
   ```bash
   chmod 600 credentials/notebooklm-auth.json
   ```

### 4. セッション切れ（SESSION_EXPIRED）の検知と対応
- CLI が終了コード `2` (`SESSION_EXPIRED`) を返した場合、Google セッションが失効または未サインイン状態です。
- 上記手順 1 〜 3 を再度実行してセッションを更新してください。
