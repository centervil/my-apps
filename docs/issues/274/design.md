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
  - `SpeechRecognizer` はデフォルト引数ではなく、`recognition/RecognitionServiceResolver` が自パッケージのスタブを除いて選んだ明示コンポーネントで生成する（8.2 参照）。
  - debug ビルドのみ `wear/debug/DebugUtterance` 経由の intent extra 発話注入を受け付ける（release は no-op。8.3 参照）。
- `assist/VoiceServices.kt`: `WatchAssistantVoiceInteractionService`、`WatchAssistantSessionService`（セッション開始時に MainActivity を起動して即 hide）、`WatchAssistantRecognitionService`（アシスタントロール資格に必要な宣言用スタブ。`BIND_RECOGNITION_SERVICE` は公開 SDK に存在しないため permission 指定なし。8.2 参照）。
- `recognition/RecognitionServiceResolver`: 利用可能な `RecognitionService` と `Settings.Secure` のデフォルト認識サービスから、自スタブを避けた明示コンポーネントを解決する。
- `util/RoundInsets.kt`: 丸型画面の安全正方形インセットと systemBars/displayCutout を各画面ルートの padding に適用する。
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

1. 起動: `launchStartedAt` 記録 → 権限確認 → 聞き取り開始。`app_start`（source 付き）、`listen_start`（起動からの遅延。権限ダイアログ待ちを含む）、`listen_start_after_permission`（権限確定後からの遅延。権限待ち除外）、`listen_ready` を記録（8.5 参照）。
2. 発話終了 `speech_end` と認識確定 `speech_result`（`input=speech`）を記録し、`speech_end_to_result` を計算。debug 注入時は `debug_inject` → `route` 以降に `input=debug_inject` を付与する。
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
- core: エミュレータ検証修正用の単体テスト（`EmulatorFixTest.kt`）。認識サービスの自スタブ除外・フォールバック・only_self/none、`listen_start` の権限待ち分離、丸型インセット計算。
- backend: Python `unittest`（`echo_server.py` の正常系、トークン認証、不正 JSON、欠損フィールド、404、413）。
- Android ロジックは純粋部分を core に寄せてテストし、残りはコンパイル検証＋CI の `assembleDebug` / `assembleRelease` で検証する。`scripts/sign-release.sh` は `bash -n`、引数不足・keystore 不在時のエラー動作、モックツールによる処理順・パスワード非露出をローカルで検証する。実機固有の挙動（音声認識、Samsung 時計アプリ、長押し起動、更新インストール、Tailscale 経由）は Muse / 本人が確認する。
- debug 注入入口の release 分離は、variant source set の分離に加え、release APK の DEX に `DEBUG_UTTERANCE` / `debug_inject` の文字列が含まれないことをローカル手順と CI の build ジョブ（PR/main）および release ジョブ（タグ）で確認する（8.3 参照）。
- ローカル検証として、Android SDK の `android.jar`（API 34）と各依存クラスに対して kotlinc 2.0.21 で wear / phone の全ソースがコンパイルできることを確認済み。Gradle の Android ビルド本体は CI で実行する。

## 8. エミュレータ検証で見つかった不具合の修正（2026-12-29）

対象: Issue #274 のエミュレータ検証結果コメント（8188965352）の項目1〜5。
実機必須の確認項目は残るが、以下を実装・テストした。

### 8.1 丸型画面のベゼル欠け

- `core.RoundScreenInsets.insetPx` / `resolvePadding`: 丸型画面では短辺に `BoxInsetLayout` 相当の係数 `0.146467` を掛けて切り上げた px を安全インセットとする（454px なら 67px）。`resolvePadding` で基底 padding、丸型インセット、`systemBars() or displayCutout()` の最大値を算出する。
- `wear.util.RoundInsetLinearLayout`（および `applyRoundInsets`）: `MainActivity` と `LogsActivity` のルートビューに採用し、初期化時・`onMeasure` 時・`onApplyWindowInsets` 時に `resolvePadding` を適用する。通常の `addOnLayoutChangeListener` のみでは `ScrollView` + `MATCH_PARENT` 等の初回計測でインセット適用前の幅で子要素が計測される可能性があるため、`onMeasure` 時点で確実に安全正方形インセットを確定させる。
- ログ画面（`LogsActivity`）の追加対策:
  - タイトル「ログ」、チェックボックス「発話テキストを保存」、スクロール領域、`更新 / 共有 / 閉じる` のボタン行をすべて `RoundInsetLinearLayout` 内に配置。
  - チェックボックスは `minWidth/minHeight = 0`・`padding = 0` で左端切れを防止。
  - ログ本文 `TextView` は `FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT)`、`setHorizontallyScrolling(false)`、`BREAK_STRATEGY_SIMPLE`、`9.5sp` でインセット幅内に折り返して表示（横スクロール不要）。
  - 下部ボタン行の3ボタン（更新/共有/閉じる）は `weight = 1f` の等幅配置とし、マテリアル標準ボタンの最小幅/最小高さ・広めの内部インセットによるはみ出しを避けるため `minWidth/minHeight = 0`、角丸 `GradientDrawable` 背景、`AutoSize`（8〜11sp）を設定した。

### 8.2 自前 RecognitionService スタブの自己ループ risk

- 前提（Android の要件）: `VoiceInteractionServiceInfo` は metadata の `sessionService` と `recognitionService` が無いと parse error になり、`VoiceInteractionManagerService` も `getRecognitionService() == null` の VIA をアシスタントとして採用しない。したがって `ROLE_ASSISTANT` の資格を満たすには、自パッケージの `WatchAssistantRecognitionService` と `voice_interaction_service.xml` の `recognitionService` 指定を残す必要がある（スタブ廃止は不可）。
- 採用方式: `SpeechRecognizer.createSpeechRecognizer(context)`（暗黙のデフォルト）をやめ、`RecognitionServiceResolver` + `core.RecognitionServiceSelector` で明示コンポーネントを選ぶ。
  1. `Settings.Secure` の `voice_recognition_service` を `ComponentName` 形式に正規化し、自パッケージ以外ならそれを優先する。
  2. デフォルトが自パッケージ（ロール付与後に起き得る）または未設定の場合、`PackageManager.queryIntentServices(RecognitionService.SERVICE_INTERFACE)` の候補から自パッケージのサービスを除外し、`flattenToString` の昇順で最初の非自サービスを明示指定する。
  3. 非自サービスが1つも無い場合は `SpeechRecognizer` を生成せず、`speech_unavailable`（`reason=only_self` または `none`）を表示して自己ループを避ける。
- 選定結果は `listen_start` / `listen_start_after_permission` の `recognizer` と `recognizerReason` に記録する。
- 代替案比較:
  - **Google の認識サービスを固定 component 指定**: 端末・地域・OS 版で component 名が異なり、未搭載・無効化時に復旧できない。動的選択で同じ目的を達成できるため不採用。
  - **自スタブと recognitionService metadata を削除**: `VoiceInteractionServiceInfo` の parse error / VIA 不採用により ASSISTANT ロール資格を満たさないため不採用。
  - **システムのデフォルト認識設定を書き換えて自スタブを外す**: 他アプリの設定変更権限と副作用があり、ロール付与時のシステム挙動にも依存するため不採用。
- 実機ではロール付与前後で `listen_start.recognizer` が自パッケージ外を指し、実音声認識が継続することを確認する（未検証・実機必須）。

### 8.3 debug 限定の発話テキスト注入入口

- debug ビルドのみ、`MainActivity` が intent extra `io.github.centervil.watchassistant.DEBUG_UTTERANCE` を受け付ける。空文字は無視して通常フローへ戻る。
  ```bash
  adb shell am start -S -n io.github.centervil.watchassistant/io.github.centervil.watchassistant.wear.MainActivity \
    --es io.github.centervil.watchassistant.DEBUG_UTTERANCE "3分タイマー"
  ```
- 経路: `debug_inject` ログ（`text` は発話保存設定がオフならマスク、`length` と `input=debug_inject` は常時）→ `beginRouting` → `routeRecognizedText`（`route.input=debug_inject`）→ `TimerLauncher` / `WearDataLayerTransport` → 返答表示。`timer_set` / `alarm_set` / `backend_send` / `backend_response` / `backend_error` / `backend_timeout` / `response_spoken` にも `input=debug_inject` を付与し、注入経路であることをログで判別できる。権限ダイアログと `SpeechRecognizer` を通らないため、エミュレータでタイマー定型・バックエンド送信・返答表示を通し検証できる。
- release 分離: Gradle の variant source set で同名 `wear.debug.DebugUtterance` を分離する（`BuildConfig.DEBUG` の実行時分岐ではなく、release の DEX に注入コード自体を入れない方式）。
  - `wear/src/debug/java/.../DebugUtterance.kt`: extra 読み取り、`debug_inject` ログ、コールバック呼び出し。
  - `wear/src/release/java/.../DebugUtterance.kt`: 常に `false` を返す no-op。extra 名・ログ文字列・ハンドラを含まない。
  - `MainActivity` 共通コードは `DebugUtterance.injectIfPresent(...)` を呼ぶのみ。
- release APK での確認方法:
  ```bash
  cd apps/tools/watch-assistant
  gradle :wear:assembleRelease
  python3 - <<'PY'
  import zipfile
  apk = 'wear/build/outputs/apk/release/wear-release-unsigned.apk'
  needles = (b'DEBUG_UTTERANCE', b'debug_inject')
  with zipfile.ZipFile(apk) as z:
      dex = b''.join(z.read(n) for n in z.namelist() if n.endswith('.dex'))
  assert not any(n in dex for n in needles), 'debug injection marker found'
  print('release APK has no debug injection marker')
  PY
  ```
  CI の build ジョブ（PR/main）と release ジョブ（タグ）でも同じ DEX 文字列検査を実行し、マーカーがあれば失敗させる。ローカルでは debug/release のコンパイルクラスを比較し、release 側に `DEBUG_UTTERANCE` / `debug_inject` が含まれないことを確認済み。

### 8.4 タイルプレビュー metadata

- `WatchAssistantTileService` に `<meta-data android:name="androidx.wear.tiles.PREVIEW" android:resource="@drawable/tile_preview" />` を追加し、`tile_preview.xml`（黒背景＋マイクの vector drawable）を用意した。`Tile component has no preview metadata key` 警告を解消する。

### 8.5 listen_start.latencyMs の権限ダイアログ待ち

- 計測定義を2つに分離し、`core.ListenLatencyMetrics` に集約した（JUnit で検証）。
  - `listen_start.latencyMs`: 起動〜聞き取り開始の総時間（権限ダイアログ待ちを含む。従来互換）。`measure=launch_to_listen_start`、`includesPermissionWait`、`permissionWaitMs` を付与。
  - `listen_start_after_permission.latencyMs`: 権限確定（許可済みなら起動時刻、ダイアログ許可なら許可時刻、設定画面からの再試行なら再試行時刻）〜聞き取り開始。権限待ちを除外した比較用の値。`measure=permission_ready_to_listen_start` を付与。
- 遅延比較には `listen_start_after_permission.latencyMs`（または `listen_start.latencyMs` の `permissionWaitMs=0` のケース）を使う旨を README に明記した。

## 9. 既知の制約・次段階への申し送り
- スマホの Tailscale オフ時はタイムアウト／接続失敗を即座に音声で通知する（キューイングなし）。
- バックエンドは echo のみ。Muse 受け口・文脈共有 LLM は実測後に選定。
- フォールバックタイマーは正確なアラーム権限がない場合 inexact になり、Doze 中は遅延し得る。通知は Android 13+ の `POST_NOTIFICATIONS` 許可が必要。
- phone の受信サービスはバックエンド応答を別スレッドで処理するため、極端に長い処理ではプロセス終了リスクがある（タイムアウト8秒で緩和）。必要なら WorkManager 追加を検討するが、依存追加には承認が必要。
- タイルは静的な「話す」表示。更新確認は MainActivity 起動時のみ（タイル表示時の確認は未実装）。
- 本番署名の確定（my-environment #230）まで、署名済み APK の配布とアプリ内更新の適用確認は保留。CI のデバッグ署名 APK はランナーごとに署名が変わり得るため、更新インストールは署名不一致で失敗し得る。

## 10. 実機不具合修正（#274追加対応：2026-12-30）

### 10.1 修正の背景と対応内容
1. **SET_ALARM権限追加**: `wear/src/main/AndroidManifest.xml` に `<uses-permission android:name="com.android.alarm.permission.SET_ALARM" />` を追加。Samsung時計等で ACTION_SET_TIMER 起動時の `SecurityException` を解消し、SystemTimer 経路が確実に動作するようにした。
2. **フォールバック正確性と exact alarm 対応**:
   - `canScheduleExactAlarms()` が false の場合でも、`AlarmManager.setAlarmClock()` を優先して用いることで発火遅延（例: 60秒が92秒になる問題）を抑制し、失敗時は inexact フォールバックとする。
   - `timer_set` / `timer_fallback` ログに `mode`（`system` / `exact` / `alarm_clock` / `inexact_fallback`）および例外種別（`reason`）を記録。
   - フォールバック時表示を「アシスタント内蔵タイマーで開始」へ明確化。
3. **フォールバック時の通知・フルスクリーン表示と振動分離**:
   - `FallbackTimerReceiver` でフルスクリーン通知 (`setFullScreenIntent`) を有効化し、タイマー完了時に視覚的・触覚的に確実に把握できるようにした。
   - 開始時の確認振動を 120ms（短め）、発火時の完了振動を 1200ms（長め）に分離。
4. **画面向きの固定 (`nosensor`)**:
   - 全 Activity (`MainActivity`, `LogsActivity`) に `android:screenOrientation="nosensor"` および `android:configChanges="orientation|screenSize|screenLayout|keyboardHidden"` を指定。ジャイロによる回転や再生成を防ぐ。
   - `FLAG_KEEP_SCREEN_ON` は聞き取り中およびエラー時等の操作中に限定し、完了時（`finishWithReply`）やエラー（`onSpeechError`）時に確実にクリアするよう制御。
5. **Data Layer 経由のログ自動吸い上げ**:
   - ウォッチ側で重要イベント時に `LogUploader.uploadRecentLogs` を通じて直近のログを Data Layer メッセージ (`/assistant/log_upload`) 経由でスマホへ自動転送。スマホ側の `PhoneAssistantListenerService` で受信し、スマホ内ファイル（`filesDir/watch_logs/received_watch.log`）に蓄積する。

