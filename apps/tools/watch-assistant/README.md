# Watch Assistant（Galaxy Watch 5 プロトタイプ）

Wear OS ウォッチで一発起動→即聞き取りし、タイマー／アラームは時計内で実行、それ以外は
スマホ経由（Tailscale 前提）でバックエンドへ送って返答を読み上げる自作アシスタントの第1段階です。
詳細な設計は [docs/issues/274/design.md](../../../docs/issues/274/design.md) を参照してください。

## 構成

```text
apps/tools/watch-assistant/
├── core/     時間解析・ルーティング・プロトコル・更新判定（純粋 Kotlin、JVM テスト）
├── wear/     Wear OS アプリ（音声認識、タイマー、Tile、Complication、更新、ログ）
├── phone/    スマホコンパニオン（Data Layer 受信 → HTTP → 応答返送、設定画面）
└── backend/  Python 標準ライブラリのみの echo サーバ
```

- applicationId は wear / phone 共通で `io.github.centervil.watchassistant`（Data Layer のため同一署名でビルド）。
- minSdk 30 / compileSdk・targetSdk 34 / JDK 17 / Kotlin 2.0.21 / AGP 8.7.3 / Gradle 8.9。

## ローカルでのビルド・テスト

Android SDK（API 34、build-tools）と JDK 17、Gradle 8.9 が必要です。Gradle wrapper は同梱していないため、
Gradle 8.9 を直接使うか `gradle wrapper --gradle-version 8.9` で生成してください（wrapper jar はコミットしない方針）。

```bash
# core テスト
cd apps/tools/watch-assistant
gradle :core:test

# debug APK
gradle :wear:assembleDebug :phone:assembleDebug

# release APK（署名 secrets が未設定なら debug 署名になる。配布用は CI を使う）
WA_VERSION_NAME=0.1.0 WA_VERSION_CODE=100 \
WA_KEYSTORE_PATH=/path/to/release.keystore \
WA_KEYSTORE_PASSWORD=... WA_KEY_ALIAS=... WA_KEY_PASSWORD=... \
gradle :wear:assembleRelease :phone:assembleRelease

# backend テスト
cd backend
python3 -m unittest -v
```

## バックエンド（echo）の起動

Tailscale 内のホスト（PC 等）で実行します。公開インターネットへ直接公開しないでください。

```bash
cd apps/tools/watch-assistant/backend
WATCH_ASSISTANT_TOKEN="<共有トークン>" python3 echo_server.py --host 0.0.0.0 --port 8787
```

- 動作確認: `curl http://<tailscale-host>:8787/health`
- トークンを設定した場合は `Authorization: Bearer <共有トークン>` が必須になります。
- リポジトリやログに実際の tailnet アドレス・トークンを書かないでください。

## 初回配置手順（手動）

1. **バックエンドを起動**する（上記）。
2. **スマホに phone APK を配置**: スマホの USB デバッグを有効にし、PC から
   `adb install -r watch-assistant-phone-<version>.apk`。
   ※ Releases から取得する場合は署名済み APK を使ってください。
3. **スマホの Tailscale をオン**にし、コンパニオンアプリを開いて以下を保存する:
   - バックエンド URL: `http://<tailscale-host>:8787`（末尾スラッシュ不要、http/https 必須）
   - API トークン: バックエンドで設定した共有トークン（未設定なら空欄）
4. **ウォッチに wear APK を配置**: ウォッチの開発者向けオプションでワイヤレスデバッグを有効にし、
   PC からペアリング／接続してインストールする。
   ```bash
   adb pair <watch-ip>:<pair-port>
   adb connect <watch-ip>:<debug-port>
   adb -s <watch-serial> install -r watch-assistant-wear-<version>.apk
   ```
   （初回は USB 接続や開発用ケーブルが使える場合はそちらでも可。機種・OS 版により手順は異なります。）
5. **ウォッチでアプリを一度起動**し、マイク権限を許可する（必要なら通知権限も許可）。
6. **アシスタントロールを設定**する: ウォッチの設定アプリからデフォルトのアシスタントを
   「Watch Assistant」に変更する（Settings → Apps → Default apps → アシスタント 等。名称は OS 版により異なる）。
   確認用 ADB コマンド例:
   ```bash
   adb -s <watch-serial> shell cmd role get-role-holders android.app.role.ASSISTANT
   # 変更例（UI から設定できない場合の確認用。形式が合わなければ設定画面を使う）
   adb -s <watch-serial> shell cmd role add-role-holder android.app.role.ASSISTANT \
     io.github.centervil.watchassistant/io.github.centervil.watchassistant.wear.assist.WatchAssistantVoiceInteractionService
   ```
7. **起動プローブ**: ウォッチのホームボタン長押しで候補に「Watch Assistant」が出るか確認し、
   Issue #274 に結果を記録する。出ない場合は、次の代替起動を使う:
   - タイル: タイル一覧から「話す」（Watch Assistant）を追加
   - コンプリケーション: ウォッチフェイスのカスタマイズで「音声アシスタント」（SHORT_TEXT）を配置
   - ウォッチのアプリ一覧／ダブル押しショートカットから Watch Assistant を起動

## 使い方とルーティング

- 起動直後に `SpeechRecognizer`（ja-JP）が開始され、部分結果が画面に表示されます。
- 対応する定型コマンド:
  - タイマー: 「3分タイマー」「1分30秒タイマー」「1時間タイマー」「三分タイマー」など
- アラーム: 「7時にアラーム」「7時30分にアラーム」「十九時五分にアラーム」など
- 上記以外のテキストはスマホ経由でバックエンドへ送られ、返答が読み上げ・表示されます。
- 「タイマー」だけ等の不完全な発話はローカルでエラー案内します。
- タイマーは `AlarmClock.ACTION_SET_TIMER`（`EXTRA_SKIP_UI=true`）を時計アプリへ渡します。
  受け手がない／拒否された場合はアプリ内フォールバック（`AlarmManager`＋通知＋振動）になります。

## スマホ側の注意（Tailscale オフ時）

スマホの Tailscale がオフ、またはバックエンドに届かない場合、ウォッチは応答待ちのタイムアウト
（ウォッチ側20秒、スマホ側 connect 4秒/read 8秒）後に日本語のエラーを画面と音声で通知します。
キューイングや公開経路へのフォールバックは第1段階では未実装です。

## リリースとアプリ内更新

1. リポジトリの GitHub Secrets に署名情報を登録する（**運用者が実施**。リポジトリには置かない）:
   - `WATCH_ASSISTANT_KEYSTORE_BASE64`（keystore ファイルの base64）
   - `WATCH_ASSISTANT_KEYSTORE_PASSWORD`
   - `WATCH_ASSISTANT_KEY_ALIAS`
   - `WATCH_ASSISTANT_KEY_PASSWORD`
2. バージョンタグを push すると `.github/workflows/watch-assistant.yml` の release ジョブが
   署名済み wear / phone APK をビルドし、`apksigner verify` と SHA256 を付けて GitHub Release を作成する:
   ```bash
   git tag watch-assistant-v0.2.0
   git push origin watch-assistant-v0.2.0
   ```
   - タグ形式は `watch-assistant-vMAJOR.MINOR.PATCH` のみ有効。
   - `versionName=MAJOR.MINOR.PATCH`、`versionCode=MAJOR*10000+MINOR*100+PATCH` を自動設定。
   - secrets が不足している場合、release ジョブは失敗して未署名 APK を公開しない。
   - 公開アセット: `watch-assistant-wear-<version>.apk`、`watch-assistant-phone-<version>.apk`、`SHA256SUMS.txt`。
3. ウォッチアプリは起動時に24時間間隔で GitHub Releases を確認し、現在より新しい
   `watch-assistant-v*`（draft / prerelease を除く）に `wear` を含む `.apk` があれば
   「更新 vX.Y.Z」ボタンと通知を表示する。
4. ボタンを押すと APK をダウンロードして `PackageInstaller` の確認画面を開く。
   初回は「不明なアプリのインストール」許可が必要で、未許可なら設定画面へ案内する。
   インストール可否は確認画面でユーザーが承認する。

PR / main push では同じワークフローが backend テスト・core テスト・debug APK ビルドを実行し、
debug APK を Actions の artifact（14日保存）として保存します。

## ログと遅延計測

- 保存先: アプリ内部ストレージ `filesDir/assistant-events.log`（JSON 行、256KB で `.1` にローテーション）。
- ウォッチの「ログ」ボタンから直近200行を表示・共有できます。
- 計測イベント:
  - `app_start` → `listen_start` / `listen_ready`: 起動〜聞き取り開始
  - `speech_end` → `speech_end_to_result`（`speech_result` 時）: 発話終了〜認識確定
  - `route` → `timer_set` / `alarm_set`（`latencyMs`）: 認識確定〜実行完了
  - `backend_send` → `backend_response`（`latencyMs`、`backendLatencyMs`）/ `backend_error` / `backend_timeout`: 往復
- 発話テキストは既定ではログに保存しません。ログ画面の「発話テキストを保存」をオンにした場合のみ保存されます。
  共有前に内容を確認してください。

## トラブルシュート

| 症状 | 確認点 |
| --- | --- |
| 「スマホ側のバックエンドURLが未設定です」 | phone コンパニオンで URL を保存したか。`http://` または `https://` で始まるか |
| `UNREACHABLE` / タイムアウト | スマホの Tailscale がオンか、バックエンドが待受しているか、URL のホスト・ポートが正しいか |
| `UNAUTHORIZED` | phone の API トークンとバックエンドの `WATCH_ASSISTANT_TOKEN` が一致しているか |
| 「スマホと接続されていません」 | ウォッチとスマホの Bluetooth 接続、両アプリが同一署名・同一 applicationId でインストールされているか |
| 「音声認識を利用できません」 | ウォッチに音声認識サービスがあるか（Wear OS の言語設定・オフライン音声認識） |
| タイマーが鳴らない（フォールバック時） | 通知権限、`alarmManager.canScheduleExactAlarms()` の状態（不正確アラームは遅延し得る） |
| 更新ボタンが出ない | アプリの versionName より新しいタグか、24時間経過しているか、Release が draft/prerelease でないか、アセット名に `wear` と `.apk` が含まれるか |
| 更新のインストール画面が出ない | ウォッチで「不明なアプリのインストール」を許可したか、ダウンロードログ（`update_install`）を確認 |

## 既知の制約・次段階

- echo 以外のバックエンド（Muse 受け口、文脈共有 LLM）は未接続。実測後に選定する。
- スマホ Tailscale オフ時のキューイング／フォールバックは未実装（即時エラー通知のみ）。
- タイル表示時の更新確認は未実装（MainActivity 起動時のみ）。
- Wear OS 実機での挙動（Samsung 時計アプリの `EXTRA_SKIP_UI`、長押しアシスタント候補、更新インストール）は
  未検証。Issue #274 に実機結果を記録する。
