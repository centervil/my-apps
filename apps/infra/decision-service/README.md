# Decision 1 判定サービス (`apps/infra/decision-service`)

Google Decisions API（`gemini-decision-1`）を直接呼び出す、Python 標準ライブラリ製の軽量 HTTP 判定サービスです。

## 構成

```text
apps/infra/decision-service/
├── server.py                      # HTTP サーバー本体（標準ライブラリのみ）
├── Dockerfile                     # python:3.12-alpine / 非 root (uid 10001)
├── docker-compose.yml             # read_only / cap_drop ALL / tailnet IP 限定バインド
├── .env.example                   # 環境変数テンプレート（プレースホルダのみ）
├── callers.example.json           # 呼び出し側定義のテンプレート
├── deploy/
│   ├── install.sh                 # 初回配置（キー抽出・プロビジョニング・起動・timer有効化）
│   ├── update.sh                  # 差分検知時のみの自動再ビルド＋失敗時ロールバック
│   ├── provision-callers.py       # 呼び出し側トークン発行・ローテーション・即時失効
│   └── systemd/
│       ├── decision-service-update.service
│       └── decision-service-update.timer
└── tests/
    ├── test_server.py
    └── test_provision_callers.py
```

## API

### `GET /healthz`
- 認証不要。
- 応答: `200 {"ok": true}`

### `POST /v1/decide`
- 必須ヘッダー:
  - `Authorization: Bearer <token>`
  - `Content-Type: application/json`
- ボディ上限: 64KiB（超過時 `413`）

#### プロファイル 1: `voice_action`
リクエスト:
```json
{
  "profile": "voice_action",
  "text": "3分タイマーをセットして"
}
```
- `text` は 1〜500 文字（空白のみ不可）。
- 選択肢はサーバー側で固定（`set_timer`, `set_alarm`, `stopwatch_start`, `stopwatch_stop`, `stopwatch_resume`, `stopwatch_reset`, `stopwatch_status`, `query_time`, `query_date`, `query_battery`, `open_flashlight`, `other`）。パラメータ抽出は行わず、一般質問やメタ質問は `other` になります。

応答 (`200`):
```json
{
  "profile": "voice_action",
  "choice": "set_timer",
  "confidence": 0.93,
  "probabilities": {"set_timer": 0.93, "other": 0.05},
  "elapsed_ms": 612
}
```

#### プロファイル 2: `news_axes`
リクエスト:
```json
{
  "profile": "news_axes",
  "date": "2027-01-01",
  "candidates": [
    {"feed": "FeedA", "title": "記事タイトル"}
  ]
}
```
- `date` は `YYYY-MM-DD` 形式、`candidates` は 1〜40 件（`feed` 最大 100 文字、`title` 最大 300 文字）。
- 5 軸 `noul`（`domestic`, `harm`, `action`, `specific`, `novel`）を評価し、候補順を保持して返します（複合スコア・順位付けは呼び出し側の責務）。

応答 (`200`):
```json
{
  "profile": "news_axes",
  "rows": [
    {"domestic": 0.9, "harm": 0.8, "action": 0.7, "specific": 0.85, "novel": 0.6}
  ],
  "elapsed_ms": 840
}
```

#### エラー応答
すべて `{"error": "<短いコード>"}` のみを返し、上流レスポンス本文・API キー・入力本文・トークンは含めません。

| ステータス | 内容 |
| --- | --- |
| `400` | 入力不正・Content-Type 不正・未定義プロファイル |
| `401` | Bearer トークン欠落・不一致・失効済み |
| `403` | 当該呼び出し側に許可されていないプロファイル |
| `413` | リクエストボディ 64KiB 超過 |
| `429` | 呼び出し側レート制限超過、または全 secondary キーで上流 429 |
| `502` | 上流通信失敗・リダイレクト・スキーマ不正応答 |
| `503` | API キー未設定または `callers.json` 構成不備 |
| `504` | 上流タイムアウト（`voice_action` 既定 1.5 秒 / `news_axes` 既定 30 秒） |

## 認証・失効手順

呼び出し側トークンの SHA-256 ハッシュのみを `callers.json` に保存し、トークン本体はホスト側の `~/.config/decision-service/tokens/<name>.token`（`0600`）に分離保存します。サーバーはリクエストごとに `callers.json` の更新（`mtime` 等）を監視するため、**再起動なしで即時失効**が反映されます。

```bash
# デフォルト呼び出し側 (unified-pwa, candidate-f-shadow) の用意（既存は維持）
python3 deploy/provision-callers.py --ensure-defaults

# トークンのローテーション（旧トークンは即座に 401 になる）
python3 deploy/provision-callers.py --rotate unified-pwa

# 呼び出し側の失効・削除
python3 deploy/provision-callers.py --revoke candidate-f-shadow

# 登録済み一覧の確認（ハッシュやトークンは表示されない）
python3 deploy/provision-callers.py --list
```

## 配置・更新手順（OCI ホスト想定）

```bash
# 初回配置（proxy の .env から secondary キー 2..5 のみ抽出、tailnet IP バインド、起動、timer 登録）
bash apps/infra/decision-service/deploy/install.sh
```

- `install.sh` は接続先 URL（`http://<Tailscale IPv4>:<PORT>`）を `~/.config/decision-service/url`（mode `0600`）へ書き出します。
- 自動更新（`decision-service-update.timer`、15 分周期）は `deploy/update.sh` を実行します。
- `update.sh` は `git pull` を行わず、`HEAD` と配置済みマーカー（`~/.config/decision-service/deployed_commit`）の差分に `apps/infra/decision-service/` が含まれる場合のみ再ビルド・再起動・`/healthz` 確認を行います。
- 作業ツリーが汚れている場合はスキップし、更新後の `/healthz` が失敗した場合は直前イメージ（`decision-service:previous`）へロールバックします。

## ログ項目

すべての判定リクエストは `stdout` へ 1 行 JSON として出力されます。発話本文・候補タイトル・Bearer トークン・Gemini API キーは一切記録しません。

- `ts`: ISO8601 UTC タイムスタンプ
- `caller`: 呼び出し側名（未認証時は `null`）
- `profile`: 要求プロファイル名
- `result`: `"ok"` またはエラーコード
- `elapsed_ms`: 処理時間（ミリ秒）
- `input_len`: 入力文字数
- `choice` / `confidence`: `voice_action` 成功時のみ
- `candidates`: `news_axes` 時の候補件数
- `upstream_status`: 上流 HTTP ステータスまたは `"timeout"` / `"transport_error"`
- `key_slot`: 使用した secondary キー番号（`2`〜`5`）

## セキュリティ前提

- **tailnet 限定公開**: `docker-compose.yml` は `${DECISION_BIND_IP:?DECISION_BIND_IP required}:8318:8318` で Tailscale IPv4 のみにバインドし、`0.0.0.0` 公開を禁止します。
- **外向き通信先固定**: `server.py` 内で `https://generativelanguage.googleapis.com/v1beta/decisions` を固定定数として定義し、環境変数・リクエストからの変更を許しません。リダイレクト（3xx）も追跡せず失敗扱いにします。
- **キー所在と分離**: Gemini API キーは本コンテナの環境変数（`~/.config/decision-service/.env`、mode `0600`）のみが保持します。参照するのは secondary 用 `GEMINI_API_KEY_2..5` のみで、primary 用の `_1` は一切参照しません。
- **コンテナ最小権限**: `python:3.12-alpine`、非 root（`uid 10001`）、`read_only: true`、`cap_drop: [ALL]`、`no-new-privileges: true`、ホストの Docker ソケット非マウント、`callers.json` の `:ro` マウントのみで稼働します。

## GitHub Actions 使用量見積り

- `.github/workflows/decision-service.yml` は `apps/infra/decision-service/**` およびワークフロー自身に対する `pull_request` / `push`（`main`）でのみ発火する `paths` フィルタ付きです。定期実行や dispatch はありません。
- Python 標準ライブラリのみの `unittest` と構文検査を実行するため、1 回あたり約 1 分（課金切り上げ 1〜2 分見込み）、月間でも数分〜十数分程度で無料枠（2,000 分/月）への影響は極小です。
