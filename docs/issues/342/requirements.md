# 要件定義 (Requirements): Decision 1 判定サービス (#342)

親 Issue: centervil/my-apps#298（ウォッチ意図判定三段構成）

## 1. 目的と概要
ウォッチ・イヤホンの音声意図判定およびセキュリティニュース多軸判定を低遅延・低コスト・ゼロ出力トークンで実行するため、Google Decisions API（`gemini-decision-1`）を直接呼び出す独立マイクロサービス `apps/infra/decision-service` を構築する。

第1段となる本 Issue では判定サービス本体・デプロイ資材・単体テスト・CI ワークフローを実装する（既存の `apps/unified-pwa/server.py` や外部リポジトリの影試行スクリプトの移行は第2段以降で行う）。

## 2. 背景・制約事項
- **Decisions API 直接利用**: Decision 1 は LiteLLM 経由不可のため、`POST https://generativelanguage.googleapis.com/v1beta/decisions` を直接呼び出す。
- **キー分離（secondary 限定）**: 本サービスは `GEMINI_API_KEY_2..5` のみを保持し、primary 専用の `_1` は使用・参照しない。呼び出し側にキーを持たせない。
- **公開リポジトリ制約**: `my-apps` は公開リポジトリのため、秘密情報・PII・実ホスト名・実 IP アドレスを一切記録・コミットしない。
- **依存制約**: Python 標準ライブラリのみを使用し、新規の外部パッケージ依存を追加しない。
- **課金なし・テスト先行**: 無料枠内で動作し、単体テスト先行（TDD）および CI（GitHub Actions）通過を必須とする。

## 3. 機能要件

### 3.1. HTTP API
- `GET /healthz`:
  - 認証不要。`200 {"ok": true}` のみを返す。
- `POST /v1/decide`:
  - Bearer トークン認証必須（`Authorization: Bearer <token>`）。
  - `Content-Type: application/json` のみ受理、リクエストボディ上限 64KiB（超過時 `413`）。
  - リクエストに応じてサーバー側固定プロファイル（`voice_action` / `news_axes`）を実行する。呼び出し側からの任意質問・プロンプト注入は許可しない。
  - 応答ステータス: `200`, `400`（入力不正）, `401`（認証失敗）, `403`（プロファイル許可なし）, `413`（サイズ超過）, `429`（レート制限または上流全キー 429）, `502`（上流失敗/不正応答）, `503`（キー未設定等の構成不備）, `504`（上流タイムアウト）。
  - エラー応答本文は `{"error": "<短いコード>"}` のみとし、上流エラー本文・API キー・入力本文・トークンを一切含めない。

### 3.2. プロファイル仕様
1. **`voice_action`**:
   - 入力: `{"profile": "voice_action", "text": "..."}`（`text` は 1〜500 文字、空白のみ不可）。
   - Decisions API `choice` 質問 1 つ。選択肢は固定 12 種:
     `set_timer`, `set_alarm`, `stopwatch_start`, `stopwatch_stop`, `stopwatch_resume`, `stopwatch_reset`, `stopwatch_status`, `query_time`, `query_date`, `query_battery`, `open_flashlight`, `other`。
   - パラメータ抽出は行わず、使い方等のメタ質問は `other` に分類されるよう指示・基準を日本語で明記する。
   - 応答: `{"profile": "voice_action", "choice": "...", "confidence": 0.93, "probabilities": {...}, "elapsed_ms": 612}`。
2. **`news_axes`**:
   - 入力: `{"profile": "news_axes", "date": "YYYY-MM-DD", "candidates": [{"feed": "...", "title": "..."}, ...]}`。
   - `date` は `YYYY-MM-DD` 形式かつ有効な日付のみ。`candidates` は 1〜40 件、`feed` 1〜100 文字、`title` 1〜300 文字。
   - 既存の影試行で検証済みの 5 軸 `noul`（`domestic`, `harm`, `action`, `specific`, `novel`）の質問文・criteria・入力組み立て文言を変更せずそのまま移植する。質問キーは `c{i}_{axis}`。
   - 応答: `{"profile": "news_axes", "rows": [{"domestic": ..., "harm": ..., "action": ..., "specific": ..., "novel": ...}, ...], "elapsed_ms": ...}`。候補順を厳密に保持する（複合スコア・順位計算は呼び出し側）。

### 3.3. 認証・認可・即時失効・レート制限
- `callers.json`（環境変数 `CALLERS_PATH`、既定 `/run/secrets/callers.json`）に呼び出し側ごとのトークン SHA-256 ハッシュ、許可プロファイル配列、分単位レート上限を保持する。
- トークン照合は `hmac.compare_digest` による定数時間比較を行う。
- リクエストごとに `callers.json` の更新時刻等（`mtime`）を確認して再読込し、呼び出し側削除・ハッシュ差し替えが再起動なしで即時有効になること（即時失効）。
- 許可プロファイル外のリクエストは `403`。
- 呼び出し側ごとのスライディングウィンドウ（60秒、`rate_per_minute` 既定 60）でレート制限し、超過時は `429`。

### 3.4. 上流呼び出し・耐障害性・ログ
- 上流 URL は `https://generativelanguage.googleapis.com/v1beta/decisions` にコード上で固定（設定・リクエストで変更不可）。リダイレクト（3xx）は追わず失敗とする。
- `GEMINI_API_KEY_2..5` の設定済みキーを順に試行し、上流 `429` の場合のみ次のキーへローテーションする。その他エラー・タイムアウトは即失敗する。
- タイムアウト既定値: `voice_action` 1.5 秒、`news_axes` 30 秒（環境変数調整可・上限付き）。
- 上流応答の型・期待キー・`0..1` 範囲・`choice` 集合を検証し、不正時は `502`。
- 全リクエストを 1 行 JSON で `stdout` へ出力する（`ts`, `caller`, `profile`, `result`, `elapsed_ms`, `input_len`, `choice`/`confidence` または `candidates`, `upstream_status`, `key_slot`）。発話本文・候補タイトル・トークン・API キーは絶対に出力しない。

### 3.5. コンテナ・配置・更新・CI
- 非 root ユーザー（uid 10001）、`read_only: true`、`cap_drop: [ALL]`、`no-new-privileges`、リソース制限、tailnet IP 限定バインド（`0.0.0.0` 公開禁止）、`callers.json` の `:ro` マウントのみで動作すること。
- `deploy/install.sh` / `deploy/update.sh` / `deploy/provision-callers.py` / `deploy/systemd/` を整備し、値漏洩のないプロビジョニングと自動更新（失敗時ロールバック）を可能にする。
- `.github/workflows/decision-service.yml` で `paths` フィルタ付き CI（`unittest`、timeout 5分）を実行する。

## 4. 範囲外（今回の対象外）
- `apps/unified-pwa/server.py` の意図判定差し替え（第2段）。
- 影試行スクリプト（`private-ops`）の移行（後段）。
- OCI 実機へのデプロイ操作・実キーを用いた疎通確認。
- コミット・PR 作成・マージ操作（検証後の指示で実施）。
