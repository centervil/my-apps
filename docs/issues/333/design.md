# 設計仕様書 (Design): トルネ録画予約アプリ (#333) - 第2段階

## 1. アーキテクチャ構成
`apps/torne-reservation/` 配下に以下を配置する：
- `server.py`: Python標準ライブラリ（ThreadingHTTPServer）による単一バックエンドサーバー（公開層・中継層の役割分離をコード構造で表現）。
- `public/index.html`: Vanilla JS + HTML5によるWeb UI（スマホ / Fire TV両対応のフォーカス・タッチ設計、初回EPG即時取得、鮮度表示、予約状態トレース、ID非表示）。
- `Dockerfile`, `docker-compose.yml`: OCI用コンテナ＋Tailscale Funnel サイドカー構成。
- `DEPLOY.md`: 初回デプロイ、Google OAuth、Funnel ACL、環境変数、Fire TVサイドロード、障害時復旧・キルスイッチの手順。
- `TH80_RELAY.md`, `FIRETV_APK.md`: 中継アダプタ仕様とAndroidラッパーAPK仕様。
- `tests/test_server.py`: 状態遷移と予約データ（`pvr_reserve_list.reg`）生成・パースの単体テスト。

## 2. サーバー & アダプタ設計
- `PublicLayer`: 外部からの公開リクエストを受け付け、安全側の認証（Googleホワイトリスト／Fire TV端末トークン：既定拒否、未設定時は401）を行う。
- `RelayAdapter (TorneReservationState)`: TH80中継層を模したアダプタ。PS3の電源状態管理、`pvr_reserve_list.reg` のバイナリ生成・書き込みモック（50スロット固定出力）、トルネ起動・終了（タイマーセット）のシミュレーション（成否可変モック）、TH80接続状態（停止中対応）の表示を行う。

## 3. 認証設計
- 環境変数 `GOOGLE_WHITELIST` または `FIRETV_TOKENS` からホワイトリスト・トークンを読み込む。
- 環境変数が未設定の場合は誰も通らない（401 Unauthorized）。テスト環境では `MOCK_AUTH_BYPASS=1` が明示されたときのみ認証を素通りさせる。

## 4. 予約データバイナリ仕様 (`pvr_reserve_list.reg`)
- 全体: ヘッダ8バイト + 50スロット×56バイト = 2808バイト固定。空きスロットはゼロ埋め。
- ヘッダ: 第1ワードはバージョン（バイト列 `00 00 00 01`）、第2ワードは件数をリトルエンディアン (`<I`) で書く。
- スロット（各フィールドはビッグエンディアン `>`）:
  - `SerialNumber` u32 (オフセット0, 4)
  - `EventId` u16 (オフセット8)
  - `ServiceId` u16 (オフセット10)
  - `AbsoluteChannel` u32 (オフセット12)
  - `StorageId` u32 (オフセット16。0=本体HDD, 254403752=外付けHDD)
  - `RecordingOption` u32 (オフセット20。3倍: `0x00110000` -> `00 11 00 00`, DR: `0x00100000` -> `00 10 00 00` [見込み・実機未検証])
  - `StartTime` u64 (オフセット24)
  - `EndTime` u64 (オフセット32)
  - `ActualStartTime` u64 (オフセット40)
  - `ActualEndTime` u64 (オフセット48)

## 5. テスト戦略
- 状態遷移・予約バイナリ生成パースの単体テスト、既定拒否テスト。
- CI（GitHub Actions）による自動検証。
- **実機・デプロイ・DR符号化は未検証** であることをPR本文に明記。
