# Watch Assistant エコーバックエンド（プロトタイプ）

Python 標準ライブラリのみで動く、スマホコンパニオンから呼ばれる検証用 HTTP サーバです。
受け取ったテキストに `エコー: ` を付けて返し、処理時間とサーバ時刻を JSON に含めます。

## 起動

```bash
# 同じPC内で試す場合
python3 echo_server.py --host 127.0.0.1 --port 8787

# Tailscale 経由でスマホから届くようにする場合（例: 0.0.0.0 で待受）
WATCH_ASSISTANT_TOKEN="任意の共有トークン" python3 echo_server.py --host 0.0.0.0 --port 8787
```

環境変数:

| 変数 | 既定値 | 説明 |
| --- | --- | --- |
| `WATCH_ASSISTANT_HOST` | `127.0.0.1` | 待受アドレス（`--host` が優先） |
| `WATCH_ASSISTANT_PORT` | `8787` | 待受ポート（`--port` が優先） |
| `WATCH_ASSISTANT_TOKEN` | 空（認証なし） | 設定すると `Authorization: Bearer <token>` 必須（`--token` が優先） |

本番用の公開サーバではなく、LAN / Tailscale 内での検証専用です。実アドレスやトークンを
リポジトリやログに書かないでください。

## API

- `GET /health` → `200 {"ok": true, "service": "watch-assistant-echo", "serverTime": "..."}`
- `POST /assistant/request`
  - リクエスト: `{"id": "<uuid>", "text": "今日の予定は？"}`
  - ヘッダ: `Content-Type: application/json`、トークン設定時は `Authorization: Bearer <token>`
  - 成功時: `200 {"id": "...", "ok": true, "text": "エコー: 今日の予定は？", "backendLatencyMs": 1, "serverTime": "2026-...Z"}`
  - 失敗時: `{"id": "...", "ok": false, "error": "...", "errorCode": "BAD_REQUEST|UNAUTHORIZED|NOT_FOUND|LENGTH_REQUIRED|PAYLOAD_TOO_LARGE", "backendLatencyMs": 0, "serverTime": "..."}`

本文は 16 KiB まで、テキストは前後の空白を除いて空でない必要があります。
発話内容そのものはサーバログに出さず、文字数のみ記録します。

## テスト

```bash
cd apps/tools/watch-assistant/backend
python3 -m unittest -v
```

## モック Muse サーバ（v0.4.0 コンパニオンハブ検証用）

`mock_muse_server.py` は `/api/chat`・`/api/muse-queue/item`・`/api/muse-queue/ack` を
標準ライブラリのみで実装した検証用モックです。詳細は `apps/tools/watch-assistant/README.md` を参照してください。

```bash
python3 mock_muse_server.py --host 127.0.0.1 --port 8787
# 投げ込みの回答遅延を短縮する例
MOCK_ANSWER_DELAY_SEC=1 python3 mock_muse_server.py
```
