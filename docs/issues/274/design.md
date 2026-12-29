# Design: Issue 274 - Watch Assistant プロトタイプ

## 1. 全体アーキテクチャ

```text
[Galaxy Watch 5 / wear APK]
  MainActivity (SpeechRecognizer ja-JP)
    ├─ CommandRouter (core, 純粋Kotlin)
    │    ├─ SetTimer  → AlarmClock.ACTION_SET_TIMER → 失敗時 AlarmManager + FallbackTimerReceiver
    │    ├─ SetAlarm  → AlarmClock.ACTION_SET_ALARM
    │    ├─ LocalError / Empty → 画面・音声で案内
    │    └─ AskBackend → WearDataLayerTransport
    │                         │ MessageClient PATH=/assistant/request
    │                         ▼
[Smartphone / phone APK]  PhoneAssistantListenerService
    │  HttpBackendClient (BackendClient 実装)
    │  POST http://<tailscale-host>:8787/assistant/request (Bearer token 任意)
    ▼
[Backend / Python stdlib] echo_server.py (GET /health, POST /assistant/request)
    │  返答 JSON
    ▼
PhoneAssistantListenerService → MessageClient PATH=/assistant/response
    ▼
WearResponseListenerService → ResponseDispatcher → MainActivity → TTS + 振動 + 表示
```

ウォッチには Tailscale を入れず、案A（ウォッチ → Data Layer → スマホ → Tailscale → バックエンド）を採用する。ウォッチ側の通信は `core` の `AssistantTransport`、スマホ側の HTTP は `core` の `BackendClient` で抽象化しており、次段階で tsnet 内蔵や別トランスポートへ差し替えられる。

## 2. モジュール構成

配置先: `apps/tools/watch-assistant/`（pnpm workspace ではなく独立した Gradle プロジェクト。`apps/tools/` 配下の1ツールとして管理）

```text
apps/tools/watch-assistant/
├── settings.gradle.kts / build.gradle.kts / gradle.properties
├── core/     純粋 Kotlin ロジック＋ユニットテスト（Android 依存なし）
├── wear/     Wear OS アプリ（applicationId: io.github.centervil.watchassistant / namespace: ...wear）
├── phone/    スマホコンパニオン（applicationId: io.github.centervil.watchassistant / namespace: ...phone）
├── scripts/  tailnet 内の後署名ステップ（sign-release.sh。鍵生成はしない）
└── backend/  Python 標準ライブラリのみの echo サーバ＋unittest
```

- Gradle wrapper jar はリポジトリに置かず、CI では `gradle/actions/setup-gradle@v4`（Gradle 8.9）を使う。ローカルも同じ Gradle 8.9 を想定する。
- AGP 8.7.3 / Kotlin 2.0.21 / JDK 17 / compileSdk・targetSdk 34 / minSdk 30（Wear OS 5 相当）。
- wear と phone は同一 `applicationId` とし、実運用では同一署名鍵で署名する（Wearable Data Layer の要件）。namespace は衝突しないよう分ける。Gradle の release buildType は署名設定を持たず未署名 APK を出力し、後署名は tailnet 内のスクリプトで行う。
- 依存は最小限: `androidx.core:core-ktx:1.13.1`、`com.google.android.gms:play-services-wearable:18.1.0`、`androidx.wear.tiles:tiles:1.4.0`、`androidx.wear.watchface:watchface-complications-data-source:1.2.1`、`androidx.concurrent:concurrent-futures:1.2.0`。

## 3. 主要コンポーネントとインターフェース

### core（純粋ロジック、JUnit で検証可能）
- `JapaneseTimeParser`: 漢数字・全角数字を含む時間表現を解析。`parseDurationSeconds`（1〜24時間、0は無効）と `parseAlarmTime`（時0〜23、分0〜59）。「1時間タイマー」をアラーム時刻と誤認しないよう「時(?!間)」で判定。
- `CommandRouter`: `route(text): RouteDecision`
  - `SetTimer(seconds, confirmation)` / `SetAlarm(hour, minute, confirmation)` / `AskBackend(text)` / `LocalError(message)` / `Empty`
- `ReplyTextFormatter`: 確認文・時間表示の整形。
- `Protocol.kt`:
  - `AssistantProtocol`: Data Layer パス（`/assistant/request`, `/assistant/response`）、タイムアウト（20秒）、更新間隔（24時間）、リリースタグ接頭辞（`watch-assistant-v`）、リポジトリ（`centervil/my-apps`）。
  - `AssistantRequest(id, text, clientSentAtMillis)` / `AssistantResponse(id, ok, text, error, errorCode, backendLatencyMillis, serverTime)`
  - `TransportResult`（Success/Failure）、`AssistantTransport`（`send`, `cancel`）、`BackendResult`、`BackendClient`（`postText`）
  - `UpdatePolicy`: 24時間間隔判定、semver 比較（prefix/v 有無両対応）
  - `AssistantEvents`: 計測・監査用イベント名定数
- `BackendEndpoint`: スマホ設定の URL 正規化（http/https 限定、末尾スラッシュ除去）とリクエスト URL 生成。

### wear（Wear OS アプリ）
- `MainActivity`: 起動・`onNewIntent`（`ACTION_ASSIST` / `VOICE_COMMAND` / タイル・コンプリからの `START_LISTENING`）で即聞き取り開始。`RECORD_AUDIO` 権限フロー、部分結果表示、認識確定後のルーティング、TTS（ja-JP）＋振動、遅延ログ、更新ボタン、ログ画面遷移。
  - バックエンド待ちは20秒でタイムアウトし、`TransportResult.Failure` / エラー応答は日本語で画面・音声に表示。
- `assist/VoiceServices.kt`: `WatchAssistantVoiceInteractionService`、`WatchAssistantSessionService`（セッション開始時に MainActivity を起動して即 hide）、`WatchAssistantRecognitionService`（スタブ。`BIND_RECOGNITION_SERVICE` は公開 SDK に存在しないため permission 指定なし）。
- `timer/TimerLauncher`: `AlarmClock.ACTION_SET_TIMER` / `ACTION_SET_ALARM` の発行とフォールバック。
- `timer/FallbackTimerReceiver`: 通知＋振動でタイマー完了を通知。
- `messaging/WearDataLayerTransport` + `ResponseDispatcher`: 接続ノード選択（nearby 優先）、リクエスト送信、レスポンス待ち合わせ、キャンセル。
- `messaging/WearResponseListenerService`: `/assistant/response` を `ResponseDispatcher` へ渡す。
- `tile/WatchAssistantTileService`: 「話す」タイル。タップで `MainActivity` 起動（`launchAction`）。
- `complication/WatchAssistantComplicationService`: `SHORT_TEXT` コンプリケーション「話す」。タップで `MainActivity` 起動。
- `update/UpdateManager` + `UpdateInstallReceiver`: GitHub Releases API から `watch-assistant-v*` の最新非ドラフト・非プレリリースを取得し、`wear` を含む `.apk` アセットをダウンロードして `PackageInstaller` でインストール。確認 Intent は `Intent.EXTRA_INTENT` から起動。
- `logging/WearSettings` + `EventLogger`: `filesDir/assistant-events.log` に JSON 行で追記。256KB で `.1` にローテーション。`text` フィールドは設定チェックボックス（既定オフ）が有効な場合のみ保存。
- `speech/AssistantSpeaker`: Android TTS（ja-JP）。利用不可時は `tts_unavailable` を記録。
- `LogsActivity`: 直近200行の表示、更新、共有、発話テキスト保存トグル。

### phone（スマホコンパニオン）
- `MainActivity`: バックエンド URL（必須）と API トークン（任意）の設定画面。SharedPreferences（アプリ専用）に保存。
- `settings/CompanionSettings`: URL／トークンの読み書き。
- `backend/HttpBackendClient`: `HttpURLConnection` で POST（connect 4秒、read 8秒）。`Authorization: Bearer` はトークン入力時のみ付与。エラーを `ErrorCodes` に分類。
- `messaging/PhoneAssistantListenerService`: Data Layer メッセージ受信 → 設定未投入なら `NOT_CONFIGURED` 応答 → 別スレッドでバックエンドへ送信 → 元ノードへ JSON 応答を返送。

### backend
- `echo_server.py`: `ThreadingHTTPServer`。`GET /health`、`POST /assistant/request`。任意で Bearer トークン必須（`WATCH_ASSISTANT_TOKEN` / `--token`）。本文上限 16KiB。発話内容はログに出さず文字数のみ記録。返答は `エコー: <text>`、`backendLatencyMs`、`serverTime` を含む。

## 4. データフローとタイムアウト

1. 起動: `launchStartedAt` 記録 → 権限確認 → 聞き取り開始。`app_start`（source 付き）、`listen_start`（起動からの遅延）、`listen_ready` を記録。
2. 発話終了 `speech_end` と認識確定 `speech_result` を記録し、`speech_end_to_result` を計算。
3. ローカル実行: `route` → `timer_set`（認識確定からの遅延、mode=system/fallback）または `alarm_set`。フォールバックは `timer_fallback`（exact/inexact）。
4. バックエンド: `backend_send`（requestId, テキストは既定でマスク）→ ウォッチ20秒タイマー。応答で `backend_response`（往復遅延と `backendLatencyMs`）、失敗で `backend_error`、タイムアウトで `backend_timeout`。
5. 応答読み上げ後 `response_spoken`。
6. 更新: `update_check` → `update_available` / `update_none` / `update_check_failed` → `update_download` → `update_install` → `update_install_result`。

### エラーコード（`ErrorCodes`）
`NOT_CONFIGURED`, `UNREACHABLE`, `TIMEOUT`, `BAD_URL`, `HTTP_ERROR`, `BAD_RESPONSE`, `NETWORK_ERROR`, `NO_PHONE`, `SEND_FAILED`, `WATCH_TIMEOUT`。

## 5. 更新・リリース設計（署名方針: 中量案）

2026-12-29 の本人決定により、署名鍵は GitHub に出さず、CI は未署名ビルドとプロトタイプ用の
デバッグ署名ビルドまでとする。署名は tailnet 内のステップで行う（中量案）。

- **鍵の扱い**:
  - GitHub Actions secrets へ署名鍵・パスワードを登録しない。ワークフローから secrets 参照を除去済み。
  - 鍵生成・保管配置は、鍵・認証情報の保管設計（my-environment #230）が確定するまで保留する。
    設計確定前に鍵を生成・仮置きしない（このリポジトリの作業でも鍵を生成していない）。
  - 確定後の方針（予定）: keystore は暗号化して2箇所に保管し、パスワード・alias・証明書フィンガープリントは
    パスワードマネージャに記録する。具体的な保管先・パスは文書にもログにも書かない。
- **Gradle**:
  - `wear` / `phone` の release buildType は署名設定を持たず、未署名 APK（`*-release-unsigned.apk`）を出力する。
    以前あった環境変数（`WA_KEYSTORE_*`）から鍵を読む仕組みは撤去した。鍵を読むのは tailnet 後署名スクリプトのみ。
- **`.github/workflows/watch-assistant.yml`**:
  - `apps/tools/watch-assistant/**` またはワークフロー変更の PR / main push: backend unittest →
    Gradle `:core:test :wear:assembleDebug :phone:assembleDebug` → debug APK を artifact 保存（14日）。
  - `watch-assistant-v*` タグ push: `build` ジョブでテスト後、`release` ジョブで
    `:wear:assembleRelease :phone:assembleRelease :wear:assembleDebug :phone:assembleDebug` を実行。
    未署名 release APK が本当に未署名であること（`apksigner verify` が失敗すること）と、
    debug APK が検証可能であることを確認し、SHA256 を付けて GitHub Release を作成する。
  - 公開アセット:
    - `watch-assistant-wear-<version>-unsigned.apk`
    - `watch-assistant-phone-<version>-unsigned.apk`
    - `watch-assistant-wear-<version>-debug.apk`
    - `watch-assistant-phone-<version>-debug.apk`
    - `SHA256SUMS.txt`
  - Release notes に、未署名 APK はそのままではインストール不可であること、デバッグ署名 APK は
    CI ランナーごとに署名が変わり得て更新インストールが署名不一致で失敗し得ることを明記する。
  - タグは `watch-assistant-vMAJOR.MINOR.PATCH` 形式。`versionName=MAJOR.MINOR.PATCH`、
    `versionCode=MAJOR*10000+MINOR*100+PATCH`。path filter・concurrency・timeout は維持する。
- **tailnet 後署名（`scripts/sign-release.sh`）**:
  - 入力: 未署名 APK のパス（位置引数）、`WA_KEYSTORE_PATH`（リポジトリ外。必須）、`WA_KEY_ALIAS`（必須）。
    `WA_KEYSTORE_PASSWORD` / `WA_KEY_PASSWORD` は環境変数または非エコー対話入力で受け取り、
    コマンドライン引数・標準出力・ログに出さない（apksigner には `env:` パス指定を渡す）。
  - `WA_KEYSTORE_PATH` が未指定・不存在、またはリポジトリ内を指す場合はエラー終了し、
    鍵の保管設計（my-environment #230）確定待ちである旨を表示する。
  - 処理: `zipalign` → `apksigner sign` → `apksigner verify --print-certs` → SHA-256 出力（`.sha256` ファイル）。
  - 任意の `--upload <release-tag>` 指定時のみ `gh release upload` を実行する（既定はアップロードしない）。
  - 鍵生成機能は持たない。
- **アプリ内更新（実装済み・署名確定まで適用は未検証）**:
  - 起動時に `UpdatePolicy.shouldCheck(now, lastCheck)` が真なら GitHub Releases API を確認（24時間間隔）。
  - 現在の versionName より新しい `watch-assistant-v*` の `wear` 入り `.apk` アセットを検出したら、
    画面に「更新 vX.Y.Z」ボタンと通知を表示する。
  - タップで APK を cache にダウンロードし `PackageInstaller` セッションへコミット。
    `REQUEST_INSTALL_PACKAGES` 未許可なら設定画面へ誘導。確認 Intent 起動後にユーザーがインストールを承認する。
  - 現状の公開アセットは未署名またはデバッグ署名のため、本番署名（同一署名鍵）が確定するまで
    更新インストールの成功は保証しない。初回配置はデバッグ署名 APK を ADB で行う。

## 6. セキュリティ・プライバシー

- 署名鍵・keystore・実トークン・tailnet 実アドレス・鍵のパスはリポジトリ／ログ／PR本文に置かない。CI は署名鍵を扱わず、署名は tailnet 内のステップでのみ行う。
- バックエンドは Tailscale 内の待受を前提とし、任意の共有トークンで Bearer 認証可能。HTTP は平文のため、信頼できる tailnet 内または HTTPS 終端越しに使う。
- phone の設定はアプリ専用 SharedPreferences に保存。トークンをログや画面に出力しない。
- ウォッチのログは既定で発話テキストを含めない（`text` は「発話テキストを保存」オンの場合のみ）。ログ共有時は内容を確認するよう README に明記。
- `android:allowBackup="false"`、不要な exported コンポーネントなし（タイル／コンプリ／リスナーは必要な role のみ）。

## 7. テスト戦略

- core: JVM 単体テスト（`CoreLogicTest.kt`）。時間解析、ルーティング、整形、更新判定、URL 正規化。
- backend: Python `unittest`（`echo_server.py` の正常系、トークン認証、不正 JSON、欠損フィールド、404、413）。
- Android ロジックは純粋部分を core に寄せてテストし、残りはコンパイル検証＋CI の `assembleDebug` / `assembleRelease` で検証する。`scripts/sign-release.sh` は `bash -n`、引数不足・keystore 不在時のエラー動作、モックツールによる処理順・パスワード非露出をローカルで検証する。実機固有の挙動（音声認識、Samsung 時計アプリ、長押し起動、更新インストール、Tailscale 経由）は Muse / 本人が確認する。
- ローカル検証として、Android SDK の `android.jar`（API 34）と各依存クラスに対して kotlinc 2.0.21 で wear / phone の全ソースがコンパイルできることを確認済み。Gradle の Android ビルド本体は CI で実行する。

## 8. 既知の制約・次段階への申し送り
- スマホの Tailscale オフ時はタイムアウト／接続失敗を即座に音声で通知する（キューイングなし）。
- バックエンドは echo のみ。Muse 受け口・文脈共有 LLM は実測後に選定。
- フォールバックタイマーは正確なアラーム権限がない場合 inexact になり、Doze 中は遅延し得る。通知は Android 13+ の `POST_NOTIFICATIONS` 許可が必要。
- phone の受信サービスはバックエンド応答を別スレッドで処理するため、極端に長い処理ではプロセス終了リスクがある（タイムアウト8秒で緩和）。必要なら WorkManager 追加を検討するが、依存追加には承認が必要。
- タイルは静的な「話す」表示。更新確認は MainActivity 起動時のみ（タイル表示時の確認は未実装）。
- 本番署名の確定（my-environment #230）まで、署名済み APK の配布とアプリ内更新の適用確認は保留。CI のデバッグ署名 APK はランナーごとに署名が変わり得るため、更新インストールは署名不一致で失敗し得る。
