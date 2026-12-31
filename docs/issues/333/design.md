# 設計仕様書 (Design): トルネ録画予約アプリ (#333)

## 1. アーキテクチャ構成
`apps/torne-reservation/` 配下に以下を配置する：
- `server.py`: Python標準ライブラリ（ThreadingHTTPServer）による単一バックエンドサーバー（公開層・中継層の役割分離をコード構造で表現）。
- `public/index.html`: Vanilla JS + HTML5によるWeb UI（スマホ / Fire TV両対応のフォーカス・タッチ設計、無操作タイマー搭載）。
- `data/`: モック用EPGキャッシュ、録画一覧、予約一覧、設定ファイルのフィクスチャ（実行時生成）。
- `tests/test_server.py`: 状態遷移と予約データ（`pvr_reserve_list.reg`）生成・パースの単体テスト。

## 2. サーバー & アダプタ設計
- `PublicLayer`: 外部からの公開リクエストを受け付け、安全側の認証（既定拒否・未設定時は401）を行う。
- `RelayAdapter (TorneReservationState)`: TH80中継層を模したアダプタ。PS3の電源状態管理、`pvr_reserve_list.reg` のバイナリ生成・書き込みモック（50スロット固定出力）、トルネ起動・終了（タイマーセット）のシミュレーション（成否可変モック）を行う。

## 3. 認証設計
- 環境変数 `GOOGLE_WHITELIST` または `FIRETV_TOKENS` からホワイトリスト・トークンを読み込む。
- 環境変数が未設定の場合は誰も通らない（401 Unauthorized）。テスト環境では `MOCK_AUTH_BYPASS=1` が明示されたときのみ認証を素通りさせる。

## 4. 予約データバイナリ仕様 (`pvr_reserve_list.reg`)
- 全体: ヘッダ8バイト + 50スロット×56バイト = 2808バイト固定。空きスロットはゼロ埋め
- ヘッダ: 第1ワードはバージョン（バイト列 00 00 00 01）、第2ワードは件数をリトルエンディアンで書く
- スロット（各フィールドはビッグエンディアン）:
  - offset 0: SerialNumber u32
  - offset 4: SerialNumber u32（同じ値をもう一度）
  - offset 8: EventId u16
  - offset 10: ServiceId u16
  - offset 12: AbsoluteChannel u32
  - offset 16: StorageId u32（0=本体HDD、254403752=外付けHDD）
  - offset 20: RecordingOption u32（3倍: 0x00110000 ［実証済み］、DR: 0x00100000 ［見込み・実機未検証］）
  - offset 24: 開始時刻 u64（JSTの壁時計をUTCとして扱ったepoch秒）
  - offset 32: 終了時刻 u64
  - offset 40: 実開始時刻 u64
  - offset 48: 実終了時刻 u64

## 5. テスト戦略
- 状態遷移（起動 → 番組選択 → 確認 → 受付 → 裏でのタイマーセット成功/失敗 → 電源オフ、無操作タイマーによる自動電源オフ）の網羅的単体テスト。
- `pvr_reserve_list.reg` のバイナリパーサ・ジェネレータのテスト（50スロット固定、生バイトオフセットおよびRecordingOption第2バイトの直接検証）。
- 認証の既定拒否テスト（401）。
- CI（GitHub Actions）でテストが自動実行されること。
