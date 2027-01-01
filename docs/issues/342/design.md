# 設計仕様書 (Design): Decision 1 判定サービス (#342)

## 1. アーキテクチャ概要
`apps/infra/decision-service/` に Python 標準ライブラリのみで動作する HTTP サーバー（`ThreadingHTTPServer`）を配置し、Alpine コンテナ内で非 root ユーザー（uid 10001）として稼働させる。

```text
[tailnet callers]
  (unified-pwa / candidate-f-shadow)
         |  Bearer token (per-caller)
         v  Bind: ${DECISION_BIND_IP}:8318
+----------------------------------------------+
| decision-service container (uid 10001, RO)   |
|  - server.py (stdlib only)                   |
|  - /run/secrets/callers.json (:ro, mtime監視)|
|  - env: GEMINI_API_KEY_2..5 (no _1)          |
+----------------------------------------------+
         |  x-goog-api-key (fixed URL, no redirect)
         v
https://generativelanguage.googleapis.com/v1beta/decisions
```

## 2. コンポーネント設計 (`server.py`)

### 2.1. 設定 (`Config`)
- `HOST` (既定 `0.0.0.0`: コンテナ内待ち受け用。ホスト公開側は `docker-compose.yml` で tailnet IP に固定)
- `PORT` (既定 `8318`)
- `CALLERS_PATH` (既定 `/run/secrets/callers.json`)
- `VOICE_ACTION_TIMEOUT_SEC` (既定 `1.5`、許容範囲 `0.1..10.0`)
- `NEWS_AXES_TIMEOUT_SEC` (既定 `30.0`、許容範囲 `0.5..120.0`)
- `GEMINI_API_KEY_2..5` のみ走査し、`(slot, key)` のタプルリストを構築（`GEMINI_API_KEY_1` および無印 `GEMINI_API_KEY` は一切参照しない）。
- `UPSTREAM_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"` はコード定数として固定し、環境変数等による上書き手段を設けない（単体テスト用に `DecisionServer` / `UpstreamClient` へ呼び出し関数を依存注入できる構造のみ用意する）。

### 2.2. 認証・即時失効・レート制限 (`CallerStore`, `SlidingWindowLimiter`)
- **即時失効 (`CallerStore`)**:
  - リクエストごとに `os.stat(callers_path)` で `(st_mtime_ns, st_size, st_ino)` を比較し、変更があればロック下で JSON を再読込する。
  - ファイルが存在しない・JSON 不正の場合は `CallerConfigError` として `503`（構成不備）を返す。ファイルが有効で呼び出し側が 0 件または不一致の場合は `401` を返す。
  - `Authorization: Bearer <token>` から得たトークンの SHA-256 hex ダイジェストを、登録済み全呼び出し側の `token_sha256` と `hmac.compare_digest` で比較する。
- **認可**:
  - リクエスト `profile` がサーバー定義済みプロファイル集合に無ければ `400` (`invalid_profile`)。
  - 認証された caller の `profiles` リストに含まれない場合は `403` (`profile_forbidden`)。
- **レート制限 (`SlidingWindowLimiter`)**:
  - caller 名ごとの `deque[float]`（`time.monotonic()`）を保持し、現在時刻から 60 秒より古いタイムスタンプを除去する。
  - 残件数が `caller.rate_per_minute`（既定 `60`）以上であれば `429` (`rate_limited`)。通過したリクエストのみ現在時刻を記録する。

### 2.3. プロファイル定義（サーバー固定）
1. **`voice_action`**:
   - 入力検証: `text` が `str` であり `text.strip()` が非空かつ `1 <= len(text) <= 500`。違反は `400`。
   - 質問構成: `type="choice"`、12 選択肢（`set_timer`, `set_alarm`, `stopwatch_start`, `stopwatch_stop`, `stopwatch_resume`, `stopwatch_reset`, `stopwatch_status`, `query_time`, `query_date`, `query_battery`, `open_flashlight`, `other`）。
   - `instructions` および各選択肢 `criteria` にパラメータ非抽出・一般質問/メタ質問は `other` とする旨を日本語で明記。
   - 応答検証: `answers["voice_action"]` に対し、`choice` が 12 選択肢内、`confidence` が有限数値 `0.0..1.0`、`probabilities` が非空 dict かつ全キーが 12 選択肢内・全値が有限数値 `0.0..1.0` であることを確認。違反は `502`。
2. **`news_axes`**:
   - 入力検証: `date` が `YYYY-MM-DD` かつ実在日付、`candidates` が要素数 `1..40` のリスト、各要素の `feed` が 1〜100 文字（非空白）、`title` が 1〜300 文字（非空白）。違反は `400`。
   - 入力組み立て: 1 行目 `以下は{date}頃のセキュリティニュース候補一覧である。`、続けて各候補 `候補{i}: [{feed}] {title}`（`i` は 1 始まり `1..N`）。
   - 質問キー: `c{i}_{axis}`（`axis` は `domestic`, `harm`, `action`, `specific`, `novel`）。指示文言・`true_description`・`false_description` は要件定義の測定済み文言を一字一句変えずに固定。
   - 応答検証: すべての `c{i}_{axis}` について `noul` が有限数値 `0.0..1.0` であることを確認（`confidence` が存在する場合も `0.0..1.0` を確認）。違反は `502`。候補順の配列 `rows` として返却。

### 2.4. 上流通信とエラー処理
- `urllib.request.build_opener` に 3xx を拒否するカスタム `HTTPRedirectHandler` を登録して `urlopen(..., timeout=timeout)` を実行する。
- 設定済みキー（slot 2..5）が 0 件の場合は即 `503` (`keys_not_configured`)。
- 上流 HTTP `429` のみ次の slot へローテーションし、全設定済みキーが `429` の場合は `429` (`upstream_rate_limited`) を返す。
- タイムアウト（`TimeoutError` / `socket.timeout` / `URLError` 起因タイムアウト）はリトライせず即 `504` (`upstream_timeout`)。
- その他の HTTP ステータス（3xx 含む）・通信エラー・JSON パース失敗・スキーマ不正は即 `502` (`upstream_error` / `invalid_upstream_response`)。
- 例外メッセージや返却 JSON には上流の本文・キー・入力本文を一切乗せず、`{"error": "<code_only>"}` のみを返す。

### 2.5. 構造化ログ（stdout 1行 JSON）
- `BaseHTTPRequestHandler.log_message` を抑制し、リクエストごとに 1 行 JSON を `stdout` へ `flush` 付きで出力する。
- 出力項目: `ts`, `caller`, `profile`, `result`, `elapsed_ms`, `input_len`, `upstream_status`, `key_slot`、および `voice_action` 時の `choice`, `confidence`、`news_axes` 時の `candidates`。
- 発話本文・候補タイトル・トークン・API キーはデータ構造上ログ生成関数へ渡さない設計とし、誤出力を構造的に防止する。

## 3. デプロイ・セキュリティ設計
- **Dockerfile**: `python:3.12-alpine`、uid/gid `10001` の非 root ユーザー、`server.py` のみコピー、`HEALTHCHECK` は Python 標準ライブラリで `/healthz` を検証。
- **docker-compose.yml**: `read_only: true`、`tmpfs: [/tmp]`、`cap_drop: [ALL]`、`no-new-privileges:true`、`mem_limit: 256m`、`pids_limit: 64`、json-file ログローテーション（`10m x 3`）。公開ポートは `${DECISION_BIND_IP:?DECISION_BIND_IP required}:8318:8318` に限定。
- **パーミッション設計**:
  - `~/.config/decision-service/` は `700`、`tokens/` は `700`、`.token` と `.env` は `600`。
  - `callers.json` は SHA-256 ハッシュのみを格納し、`0644`（atomic replace）で配置することで、親ディレクトリ `700` によるホスト側保護を維持しつつコンテナ内の非 root uid `10001` からの `:ro` 読み取りを成立させる。
- **自動更新 (`deploy/update.sh`)**:
  - `git pull` は行わず、`HEAD` と `deployed_commit` マーカー、および `apps/infra/decision-service` の差分のみを見て再ビルド・起動・`/healthz` 検証を行う。
  - 作業ツリーが汚れている場合はスキップし、ヘルスチェック失敗時は直前イメージ `decision-service:previous` へロールバックする。

## 4. テスト戦略・CI・Actions 見積り
- **単体テスト (`tests/test_server.py`)**:
  - すべてオフライン（上流 HTTP 呼び出しとログ出力を依存注入でモック）で実行し、実ネットワーク通信を行わない。
  - 認証（なし/不正/即時失効）・認可（403）・レート制限（429）・サイズ超過（413）・入力検証（400）・`voice_action` 正常系・`news_axes` 質問文言/キー組み立てと `rows` 順序・429 キーローテーション・全キー 429・タイムアウト 504・不正応答 502・3xx リダイレクト拒否・ログ非漏洩（本文/タイトル/トークン/キー不在）を網羅する。
  - 追加で `deploy/provision-callers.py` のプロビジョニング・ローテーション・失効・ファイル権限・stdout 非漏洩もテストする。
- **CI (`.github/workflows/decision-service.yml`)**:
  - `pull_request` および `push` (`main`) に対し、`apps/infra/decision-service/**` と本ワークフロー自体を `paths` フィルタに指定。
  - `timeout-minutes: 5`、`unittest` 実行（標準ライブラリのみのためセットアップ高速）。
  - **GitHub Actions 使用量見積り**: `paths` フィルタにより関連変更時のみ起動し、定期実行・dispatch は追加しない。1 回の実行時間は約 1 分（切り上げ 1〜2 分見込み）、月数回〜十数回程度の変更を想定すると月間 10〜30 分程度であり、無料枠 2,000 分/月に対して十分軽微。
