# 設計仕様書 (Design): トルネ録画予約アプリ (#333)

## 1. アーキテクチャ構成
`apps/torne-reservation/` 配下に以下を配置する：
- `server.py`: Python標準ライブラリ（または既存 `unified-pwa` 準拠の構成）によるバックエンドサーバー。公開層・中継層のアダプタ境界を持つ。
- `frontend/`: Vite + React + TypeScript によるWeb UI（スマホ / Fire TV両対応のフォーカス・タッチ設計）。
- `data/`: モック用EPGキャッシュ、録画一覧、予約一覧、設定ファイルのフィクスチャ。
- `tests/`: 状態遷移と予約データ（`pvr_reserve_list.reg`）生成の単体テスト（PythonまたはTS）。

## 2. サーバー & アダプタ設計
- `PublicLayerAdapter`: 外部からの公開リクエストを受け付け、認証を行う。
- `RelayAdapter`: TH80中継層を模したアダプタ。PS3の電源状態管理、`pvr_reserve_list.reg` のバイナリ生成・書き込みモック、トルネ起動・終了（タイマーセット）のシミュレーションを行う。

## 3. 認証設計
- 環境変数または設定ファイルからホワイトリスト（Googleアカウントメール等）および有効なFire TV端末トークンを読み込む。
- 未認証の場合は401 Unauthorizedまたはログイン画面を返却。モックではテスト用に認証バイパスやテスト用トークンを提供。

## 4. 予約データバイナリ仕様 (`pvr_reserve_list.reg`)
- ヘッダ: 予約件数（2バイト / 4バイト、リトルエンディアン）
- スロット (56バイト/件):
  - SerialNumber
  - EventId
  - ServiceId
  - StorageId (`254403752` = 外付けHDD, `0` = 本体HDD)
  - RecordingOption (`0x11` = 3倍, `0x10` = DR [未検証・見込み])
  - 開始時刻 / 終了時刻 (Unix time または PS3時刻表現)

## 5. テスト戦略
- 状態遷移（起動 → 番組選択 → 確認 → 受付 → 裏でのタイマーセット成功/失敗 → 電源オフ）の網羅的単体テスト。
- `pvr_reserve_list.reg` のバイナリパーサ・ジェネレータのテスト（エンディアン、RecordingOption 0x11/0x10 の正しさ検証）。
- CI（GitHub Actions）でテストが自動実行されること。
