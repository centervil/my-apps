# Watch Assistant（Galaxy Watch 5 プロトタイプ）

Wear OS ウォッチで一発起動→即聞き取りし、タイマー／アラームは時計内で実行、それ以外は
スマホ経由（Tailscale 前提）でバックエンドへ送って返答を読み上げる自作アシスタントです。
v0.4.0 でスマホ側にコンパニオンハブ（`/api/chat` 受け口、queue 永続化・段階ポーリング・ack再試行・outbox再送・返答配達）と
ASSIST 入口（Buds 長押し等）を追加しました。詳細な設計は
[docs/issues/274/design.md](../../../docs/issues/274/design.md) と
[docs/issues/298/design.md](../../../docs/issues/298/design.md) の第12章を参照してください。

## 構成

```text
apps/tools/watch-assistant/
├── core/     時間解析・ルーティング・プロトコル・更新判定（純粋 Kotlin、JVM テスト）
├── wear/     Wear OS アプリ（音声認識、タイマー、Tile、Complication、更新、ログ）
├── phone/    スマホコンパニオン（Data Layer 受信、コンパニオンハブ、ASSIST 入口、設定画面）
├── scripts/  tailnet 内で実行する後署名スクリプト（鍵生成はしない）
└── backend/  Python 標準ライブラリのみの echo サーバ・モック Muse サーバ
```

- applicationId は wear / phone 共通で `io.github.centervil.watchassistant`（Data Layer の要件。実運用では同一署名鍵で署名する）。
- minSdk 30 / compileSdk・targetSdk 34 / JDK 17 / Kotlin 2.0.21 / AGP 8.7.3 / Gradle 8.9。
- release buildType は未署名でビルドする。署名は CI ではなく tailnet 内で後署名する（下記「署名方針」参照）。

## ローカルでのビルド・テスト

Android SDK（API 34、build-tools）と JDK 17、Gradle 8.9 が必要です。Gradle wrapper は同梱していないため、
Gradle 8.9 を直接使うか `gradle wrapper --gradle-version 8.9` で生成してください（wrapper jar はコミットしない方針）。

```bash
# core テスト
cd apps/tools/watch-assistant
gradle :core:test

# debug APK（デバッグ署名。プロトタイプの初回配置用）
gradle :wear:assembleDebug :phone:assembleDebug

# release APK（未署名で出力される。このままではインストール不可）
WA_VERSION_NAME=0.1.0 WA_VERSION_CODE=100 \
gradle :wear:assembleRelease :phone:assembleRelease
# 出力例: wear/build/outputs/apk/release/wear-release-unsigned.apk

# backend テスト
cd backend
python3 -m unittest -v
```

## 署名方針と tailnet 内での後署名

- 署名鍵は GitHub（Actions secrets を含む）に出さない。CI は未署名 release APK と
  プロトタイプ用のデバッグ署名 APK までをビルドする。
- 本番署名は tailnet 内のステップで、CI が作った未署名 APK に後署名する。
- 署名鍵の生成・保管配置は、鍵・認証情報の保管設計（my-environment #230）の確定まで保留する。
  確定するまで鍵を生成・仮置きしない。将来の保管方針は「keystore は暗号化して2箇所保管、
  パスワード・alias・証明書フィンガープリントはパスワードマネージャに記録」を想定する
  （具体的な保管先・パスはここには書かない）。
- 後署名スクリプト: `scripts/sign-release.sh`（鍵生成機能はない）
  ```bash
  WA_KEYSTORE_PATH=<リポジトリ外のkeystoreパス> \
  WA_KEY_ALIAS=<alias> \
  scripts/sign-release.sh wear/build/outputs/apk/release/wear-release-unsigned.apk \
    --out dist/watch-assistant-wear-<version>-signed.apk
  ```
  - パスワードは環境変数 `WA_KEYSTORE_PASSWORD` / `WA_KEY_PASSWORD`、または対話入力（画面に表示しない）で渡す。
    コマンドライン引数・ログには出さない。
  - 処理: `zipalign` → `apksigner sign` → `apksigner verify` → SHA-256 を出力（`.sha256` ファイルも生成）。
  - `--upload watch-assistant-v<version>` を付けた場合のみ `gh release upload` を実行する（既定はアップロードしない）。
  - `WA_KEYSTORE_PATH` が未指定・ファイル不在の場合、またはリポジトリ内を指す場合はエラーで終了する。
    鍵の保管設計（my-environment #230）確定待ちである旨を表示する。
  - APK ツールは PATH または `ANDROID_HOME` / `ANDROID_SDK_ROOT` の build-tools、または
    `WA_ZIPALIGN` / `WA_APKSIGNER` で指定する。

## バックエンド（echo）の起動

Tailscale 内のホスト（PC 等）で実行します。公開インターネットへ直接公開しないでください。

```bash
cd apps/tools/watch-assistant/backend
WATCH_ASSISTANT_TOKEN="<共有トークン>" python3 echo_server.py --host 0.0.0.0 --port 8787
```

- 動作確認: `curl http://<tailscale-host>:8787/health`
- トークンを設定した場合は `Authorization: Bearer <共有トークン>` が必須になります。
- リポジトリやログに実際の tailnet アドレス・トークンを書かないでください。

## バックエンド（モック Muse）の起動

コンパニオンハブの即答・投げ込み（queue）・ack を手元で検証するための標準ライブラリ製モックです。

```bash
cd apps/tools/watch-assistant/backend
MOCK_MUSE_TOKEN="<共有トークン>" MOCK_ANSWER_DELAY_SEC=5   python3 mock_muse_server.py --host 0.0.0.0 --port 8787
```

環境変数:

| 変数 | 既定値 | 説明 |
| --- | --- | --- |
| `MOCK_MUSE_HOST` | `127.0.0.1` | 待受アドレス（`--host` が優先） |
| `MOCK_MUSE_PORT` | `8787` | 待受ポート（`--port` が優先） |
| `MOCK_MUSE_TOKEN` | 空（認証なし） | 設定すると `Authorization: Bearer <token>` 必須（`--token` が優先） |
| `MOCK_ANSWER_DELAY_SEC` | `5` | 投げ込み項目が answered になるまでの秒数（`--answer-delay` が優先） |
| `MOCK_DISPATCH_TRIGGER` | `投げ込み` | この文字列を含む発話を投げ込み扱いにする（`--trigger` が優先） |

- `POST /api/chat` `{source: "watch"|"earbuds", text}`: 通常は即答（`dispatched: false`）、
  `text` に `投げ込み` を含むと `dispatched: true` と `queue_id` を返します。
- `GET /api/muse-queue/item?id=<id>`: `pending` / `answered`（`reply` 付き）を返します。
- `POST /api/muse-queue/ack` `{id}`: answered なら冪等成功（`already_acked`）、pending は 409、未知 id は 404。
- 発話本文・返答本文はログに出さず、文字数・状態のみ記録します。テストは `python3 -m unittest -v` で実行されます。

## 初回配置手順（手動）

1. **バックエンドを起動**する（上記）。
2. **スマホに phone APK を配置**: スマホの USB デバッグを有効にし、PC から
   `adb install -r watch-assistant-phone-<version>-debug.apk`。
   - 初回配置には、GitHub Actions の artifact（`watch-assistant-debug-apks`）または
     Releases のデバッグ署名 APK を使ってください。
   - Release 添付の `-unsigned.apk` は**未署名のためインストールできません**。
3. **スマホの Tailscale をオン**にし、コンパニオンアプリを開いて以下を保存する:
   - バックエンド URL: `http://<tailscale-host>:8787`（末尾スラッシュ不要、http/https 必須）
   - API トークン: バックエンドで設定した共有トークン（未設定なら空欄）
4. **ウォッチに wear APK を配置**: ウォッチの開発者向けオプションでワイヤレスデバッグを有効にし、
   PC からペアリング／接続してインストールする。
   ```bash
   adb pair <watch-ip>:<pair-port>
   adb connect <watch-ip>:<debug-port>
   adb -s <watch-serial> install -r watch-assistant-wear-<version>-debug.apk
   ```
   - デバッグ署名 APK はプロトタイプ初回配置用です。CI ランナーごとに署名が変わり得るため、
     後から別ビルドの APK へ更新インストールすると署名不一致で失敗する可能性があります。
     本番署名が確定するまでは、必要に応じてアンインストール後に再配置してください。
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

- 画面は最小限（時刻・アイコン・一文程度）です。細長い四角ボタンは廃止し、操作ボタンは
  48dp 以上のタップ領域を持つピル型/丸（`PillButton`）です。ログボタン・更新ボタンは常設しません。
- 聞き取り中は丸画面の縁に沿う弧（`ArcView`）が伸縮・明滅し、認識確定後の処理中は回転する弧に変わります。
  待機/結果/エラー時は静止した弱い弧になります。アニメーションは画面離脱・pause・終了で停止します。
- 起動直後に `SpeechRecognizer`（ja-JP）が開始され、部分結果が中央に大きく即時表示されます。
  確定後は結果表示へ自然に置き換わります。
- 対応する定型コマンド:
  - タイマー: 「3分タイマー」「1分30秒タイマー」「1時間タイマー」「三分タイマー」など
- アラーム: 「7時にアラーム」「7時30分にアラーム」「十九時五分にアラーム」など
- 上記以外のテキストはスマホ経由でバックエンドへ送られ、返答が読み上げ・表示されます。
- 「タイマー」だけ等の不完全な発話はローカルでエラー案内します。
- タイマーは `AlarmClock.ACTION_SET_TIMER`（`EXTRA_SKIP_UI=true`）を時計アプリへ渡し、
  実行後に表示専用のカウントダウン画面（残り時間リング・残り秒数・「閉じる」「もう一度」）へ遷移します。
  受け手がない／拒否された場合はアプリ内フォールバック（`AlarmManager`＋通知＋振動）になります。
  カウントダウンは終了時刻基準の表示専用で、時計アプリ/`AlarmManager` 側のタイマーを操作しません。
- 音声認識はデフォルトの暗黙解決ではなく、自アプリの `RecognitionService` スタブを除いて選んだ
  明示コンポーネントを使います（アシスタントロール付与後に自スタブがデフォルト化しても自己ループしないため）。
  選定結果はログの `listen_start.recognizer` / `recognizerReason` に出ます。自スタブ以外の認識サービスが
  無い端末では「音声認識を利用できません」と表示します。
- 画面は丸型ベゼル内に収まるよう、丸型インセットと system bar / display cutout を padding に反映します。

## スマホ側アシスタント入口とコンパニオンハブ（v0.4.0）

- スマホのデフォルトアシスタントに `Watch Assistant`（phone 側の `PhoneAssistantVoiceInteractionService`）を設定すると、
  Buds 長押し等の ASSIST 起動で `AssistActivity` が即時に ja-JP 部分結果を表示しながら聞き取ります。
  必要権限はマイク（`RECORD_AUDIO`）と通知（`POST_NOTIFICATIONS`）です。
  ADB での確認例:
  ```bash
  adb shell cmd role add-role-holder android.app.role.ASSISTANT \
    io.github.centervil.watchassistant/io.github.centervil.watchassistant.phone.assist.PhoneAssistantVoiceInteractionService
  ```
- タイマー・アラームはスマホ内で `AlarmClock.ACTION_SET_TIMER` / `ACTION_SET_ALARM`（`EXTRA_SKIP_UI=true`）を実行し、
  入力は `earbuds` として送信しません。それ以外は `POST /api/chat`（`source: "earbuds"`）へ送ります。
  即答時はイヤホン接続なら一時フォーカス＋TTS、未接続なら画面表示（振動あり）で終了します。
  投げ込み時は中継文を即返し、queue に永続化して `CompanionHubService` が返答を待ちます。
- ウォッチからの依頼は `source: "watch"` で即答/投げ込みを返します。投げ込み時はスマホが queue を15秒→30秒→60秒間隔
  （全体2時間）でポーリングし、回答後に配達します。
- 返答配達:
  - イヤホン（A2DP/SCO/有線/USB）接続時: 一時フォーカス取得 → 停止アクション付き通知 → TTS（ja-JP、120文字分割）→ フォーカス解放 → ack。
  - 未接続時: TTS・スピーカー・フォーカス取得は行わず、通知＋Data Layer `/assistant/queue_reply` で
    ウォッチを振動・表示させてから ack。ウォッチ側は背面なら pending に保存し、次回起動/通知タップ相当で表示します。
  - ack は冪等で5秒から60秒上限の再試行（期限24時間）。配達着手前に状態を永続化し、再読み上げを防止します。
- 送信前の確実な失敗（未接続・名前解決不可等）のみ outbox に最大5件・試行5回・期限10分・30/60/120/240秒で再送します。
  送信後のタイムアウトやHTTPエラーは二重送信防止のため自動再送しません。直近のリクエストID 50件で重複を防止します。
- スマホの `CompanionHubService` は `foregroundServiceType="dataSync"` の最小通知で処理中のみ常駐し、
  起動時・受信時・アプリ起動時・`BOOT_COMPLETED` で必要な場合に再開します。Android 12+ の FGS 起動制限や
  メーカー独自の電池最適化で止まる場合があるため、その場合はログ（`hub_start_failed` 等）を確認してください。
  `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` は要求しません。
- ログには発話本文・返答本文を残さず、`textLen` / `replyLen` / `queueId` / `source` / 状態・遅延のみ記録します。
  発話・返答の本文の正本はサーバー側の chat-log です。

## デバッグ用の発話テキスト注入（debug ビルドのみ）

debug ビルドでは、音声認識を介さずに intent extra で発話テキストを注入できます。エミュレータで
タイマー定型→`TimerLauncher`、バックエンド送信、返答表示の経路を確認する用途です。
マイク権限や `SpeechRecognizer` は通りません。

```bash
adb shell am start -S \
  -n io.github.centervil.watchassistant/io.github.centervil.watchassistant.wear.MainActivity \
  --es io.github.centervil.watchassistant.DEBUG_UTTERANCE "3分タイマー"
# 例: バックエンド送信経路
adb shell am start -S \
  -n io.github.centervil.watchassistant/io.github.centervil.watchassistant.wear.MainActivity \
  --es io.github.centervil.watchassistant.DEBUG_UTTERANCE "こんにちは"
```

- ログでは `debug_inject` イベントが出て、`route` / `timer_set` / `alarm_set` / `backend_send` /
  `backend_response` / `backend_error` / `backend_timeout` / `response_spoken` に `input=debug_inject` が付きます
  （`text` は「発話テキストを保存」がオフなら保存されません）。
- スクリーンショット確認用に、debug ビルドでは UI 状態を固定できます（音声認識は開始しません。
  ログに `debug_ui_state` を記録）。`DEBUG_UI_STATE` は `listening` / `partial` / `processing` /
  `result` / `error` / `timer`:
  ```bash
  # 聞き取り中・部分結果の例
  adb shell am start -S \
    -n io.github.centervil.watchassistant/io.github.centervil.watchassistant.wear.MainActivity \
    --es io.github.centervil.watchassistant.DEBUG_UI_STATE partial \
    --es io.github.centervil.watchassistant.DEBUG_UI_TEXT "タイマー3分"
  # 処理中・結果・エラーは DEBUG_UI_STATE=processing|result|error
  # タイマー結果画面（残り180秒）の例
  adb shell am start -S \
    -n io.github.centervil.watchassistant/io.github.centervil.watchassistant.wear.MainActivity \
    --es io.github.centervil.watchassistant.DEBUG_UI_STATE timer \
    --ei io.github.centervil.watchassistant.DEBUG_UI_TIMER_SECONDS 180
  ```
  タイマー定型の遷移確認は従来どおり `DEBUG_UTTERANCE "3分タイマー"` を使います。
- **release 分離**: `wear/src/debug` と `wear/src/release` の variant source set で `DebugUtterance` を分離しています。
  release 側は常に `false` を返す no-op で、extra 名・注入処理・ログ文字列を含みません（`BuildConfig.DEBUG` の
  実行時分岐ではなく、release の DEX にコード自体を入れない方式）。release APK での確認方法:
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
  CI の build ジョブ（PR/main）と release ジョブ（タグ）でも同じ DEX 文字列検査を行い、マーカーが含まれていれば失敗します。

### スマホ側の返答注入・停止（debug ビルドのみ）

phone の debug ビルドには検証用の `DebugHubReceiver` があり、モックサーバーの返答を待たずに配達経路を確認できます。
release ビルドには receiver もマーカー文字列も含まれず、CI の DEX 検査で `DEBUG_INJECT_REPLY` /
`DEBUG_STOP_REPLY` / `debug_inject_reply` が検出された場合は失敗します。

```bash
# 返答を注入して配達（イヤホン判定は端末状態に従う。force_headset=true|false で上書き可）
adb shell am broadcast -a io.github.centervil.watchassistant.DEBUG_INJECT_REPLY \
  --es reply "Museからのデバッグ返答です。" --es force_headset true
# 読み上げ中に停止アクション相当を実行
adb shell am broadcast -a io.github.centervil.watchassistant.DEBUG_STOP_REPLY
```

- 注入された項目は `answered` として保存され、サービスが `delivered` にしてから配達・ack を試みます。
- 読み上げ停止・割り込み時は `reply_tts_interrupted`、フォーカス取得/解放は `reply_focus_acquired` /
  `reply_focus_released`、通知は `reply_notification_posted` としてログに残ります。

## スマホ側の注意（Tailscale オフ時）

スマホの Tailscale がオフ、またはバックエンドに届かない場合、ウォッチは応答待ちタイムアウト
（ウォッチ側7秒、スマホ側 HTTP connect 1.5秒/read 4.0秒）後に短い日本語エラーを画面・振動・音声で通知します。
スマホは未設定・到達不能など送信前の失敗を outbox に保存し、復帰後に最大5回まで再送します。
送信後のタイムアウトや HTTP エラーは二重送信防止のため自動再送しません。返答のキューイングと配達は
`CompanionHubService` が行いますが、OS の電池最適化等で停止した場合は次回起動時に永続化状態から再開します。

## リリースとアプリ内更新

> **署名方針（2026-12-29 決定）**: 署名鍵は GitHub に出さない。GitHub Actions secrets に鍵を登録する設計は採らない。
> CI は未署名 release APK とデバッグ署名 APK までを作り、本番署名は tailnet 内の後署名ステップで行う。
> 鍵の生成・保管配置は、鍵・認証情報の保管設計（my-environment #230）が確定するまで保留する。

1. バージョンタグを push すると `.github/workflows/watch-assistant.yml` の release ジョブが
   署名関連の secrets を使わずに以下をビルドし、SHA256 を付けて GitHub Release を作成する:
   ```bash
   git tag watch-assistant-v0.2.0
   git push origin watch-assistant-v0.2.0
   ```
   - タグ形式は `watch-assistant-vMAJOR.MINOR.PATCH` のみ有効。
   - `versionName=MAJOR.MINOR.PATCH`、`versionCode=MAJOR*10000+MINOR*100+PATCH` を自動設定。
   - 公開アセット:
     - `watch-assistant-wear-<version>-unsigned.apk`
     - `watch-assistant-phone-<version>-unsigned.apk`
     - `watch-assistant-wear-<version>-debug.apk`
     - `watch-assistant-phone-<version>-debug.apk`
     - `SHA256SUMS.txt`
   - `-unsigned.apk` は**そのままではインストール不可**。tailnet 内で `scripts/sign-release.sh` により後署名する。
   - 署名済みアセットは `watch-assistant-{wear,phone}-<version>-signed.apk` として Release に追加される。
   - `-debug.apk` は**デバッグ署名**で、プロトタイプの初回配置用。CI ランナーごとに署名が変わり得るため、
     アプリ内更新の対象にはしない。
   - リリースノートには、署名鍵の保管設計（my-environment #230）確定まで本番署名を行わないこと、
     署名確定まで更新適用を保証しないことを記載する。
2. 本番署名（設計確定後）: tailnet 内で `scripts/sign-release.sh` を実行し、
   未署名 APK を署名して `apksigner verify` と SHA-256 を確認する。
   必要なら `--upload watch-assistant-v<version>` で Release に署名済み APK を追加する
   （スクリプトの既定はアップロードしない）。詳しい環境変数は上記「署名方針と tailnet 内での後署名」を参照。
3. wear / phone は定期ジョブ（WorkManager、1 時間間隔）＋起動時確認で GitHub Releases を確認し、
   現在より新しい `watch-assistant-v*`（draft / prerelease を除く）に**自分側の `-signed.apk`** があれば
   自動でダウンロード・検証・インストールを開始する。
   - 定期ジョブの登録は Application クラスの `onCreate`（どの入口からプロセスが起きても登録）と
     `MY_PACKAGE_REPLACED`（更新直後に再登録＋即時チェック）、`BOOT_COMPLETED`（wear / phone 両方）で行う。
     手動インストール後にアプリを開かなくても、更新直後・再起動・サービス起動のいずれかで登録される。
     （v0.4.1 は登録条件が MainActivity 起動と再起動のみで、開かれないまま定期チェックが一度も
     登録されず v0.5.0〜v0.7.0 が届かなかった。#298 で恒久対策。）
   - 到達証明: 更新チェック時と更新直後に、端末種別（phone / wear）と現在バージョンをコンパニオン
     設定のバックエンドへ `POST /api/watch-assistant/version` で報告する（wear は Data Layer 経由で
     phone が中継）。受け口は端末ごとの最新バージョンを保持し、`GET /api/watch-assistant/version`
     で確認できる。バックエンド URL 未設定時はログのみでスキップする。
   - 資産選択は core の `UpdateAssetSelector`。unsigned / debug、相手側の資産、Release タグとバージョンが
     一致しない資産は選ばない。署名済み資産が無い Release は「更新なし」扱いで何も起きない。
   - ダウンロード後、確定済み署名証明書 SHA-256 と照合し、不一致ならインストールせずログに残す。
   - インストール許可（「不明なアプリのインストール」）が無い場合は、初回のみ通知＋設定画面誘導を行う。
     状態は端末内に永続化され、毎回は鳴らさない。許可後は通常の自動経路に戻る。
   - ログは `update_check` / `update_available` / `update_asset_selected` / `update_download` /
     `update_install` / `update_install_result` / `update_permission_required` 等で観察できる。
4. wear のメイン UI に常設の「更新」ボタンは置かない（自動更新が本線）。インストール許可が無い場合は
   初回の通知＋設定画面誘導が手動導線になる。API 31+ では `USER_ACTION_NOT_REQUIRED`、API 34+ では
   `setRequestUpdateOwnership` を試行し、OS が確認画面を要求した場合は背景起動に頼らず
   タップで確認画面を開く通知を出す（`UpdateInstallReceiver`）。インストール失敗も通知する。
   通知権限（`POST_NOTIFICATIONS`）は phone / wear とも MainActivity で要求し、権限が無く通知を
   出せない場合はログ（`update_notification.result=notification_permission_missing`）に明記する。
5. phone コンパニオンの初回プロビジョニング（release 版で `run-as` 不可の方向け）:
   - 未設定時にアプリ／サービス起動でワンタイムコードを生成し、logcat（タグ
     `WatchAssistantProvisioning`、`provisioning_code=...`）にのみ出力する（10 分有効・1 回限り・5 回失敗でロック）。
   - 同じコードを使って broadcast でバックエンド URL を投入する:
     ```bash
     adb shell am broadcast -a io.github.centervil.watchassistant.action.PROVISION \
       -p io.github.centervil.watchassistant \
       --es code <code> --es backend_url http://<tailscale-host>:8787
     ```
   - 注意: package 指定（`-p`）のない暗黙 broadcast は Android の暗黙 broadcast 制限で配送されない。必ず `-p` 指定か明示 component（`-n io.github.centervil.watchassistant/.phone.provision.ProvisioningReceiver`）で送る。受信時は `provisioning_broadcast_received` と `provisioning_result=...` が logcat に出る。
   - 設定済みの端末では受け付けない。コード・URL はアプリの永続ログには記録しない。
     ロックアウト時はアプリデータのクリア／再インストールで復旧する。

PR / main push では同じワークフローが backend テスト・core テスト・debug APK ビルドを実行し、
debug APK を Actions の artifact（14日保存）として保存します。

## ログと遅延計測

- 保存先: アプリ内部ストレージ `filesDir/assistant-events.log`（JSON 行、256KB で `.1` にローテーション）。
- メイン UI からログボタンは撤去したが、`EventLogger` は常時記録し、`LogsActivity` と
  `LogUploader`（Data Layer 経由の吸い上げ）は取得経路として残しています。
- 計測イベント:
  - `app_start` → `listen_start` / `listen_ready`: 起動〜聞き取り開始
    - `listen_start.latencyMs` は**権限ダイアログ待ちを含む**起動からの総時間です。`permissionWaitMs` と
      `includesPermissionWait` が付きます（`measure=launch_to_listen_start`）。
  - `listen_start_after_permission.latencyMs`: 権限確定後〜聞き取り開始（**権限待ち除外**）。
    遅延比較にはこちら（または `permissionWaitMs=0` の `listen_start`）を使ってください
    （`measure=permission_ready_to_listen_start`）。
  - `speech_end` → `speech_end_to_result`（`speech_result` 時）: 発話終了〜認識確定
  - `route` → `timer_set` / `alarm_set`（`latencyMs`）: 認識確定〜実行完了
  - `backend_send` → `backend_response`（`latencyMs`、`backendLatencyMs`）/ `backend_error` / `backend_timeout`: 往復
  - 各ログの `input` は通常発話が `speech`、debug 注入が `debug_inject` です。`listen_start.recognizer` に
    選択した音声認識サービス、`recognizerReason` に選択理由（`default` / `fallback` / `only_self` / `none`）が入ります。
- 発話テキストは既定ではログに保存しません。ログ画面の「発話テキストを保存」をオンにした場合のみ保存されます。
  ログ画面は丸型インセットを適用しているため、チェックボックスやボタンがベゼルに切れません。
  共有前に内容を確認してください。

## トラブルシュート

| 症状 | 確認点 |
| --- | --- |
| 「スマホ側のバックエンドURLが未設定です」 | phone コンパニオンで URL を保存したか。`http://` または `https://` で始まるか |
| `UNREACHABLE` / タイムアウト | スマホの Tailscale がオンか、バックエンドが待受しているか、URL のホスト・ポートが正しいか |
| `UNAUTHORIZED` | phone の API トークンとバックエンドの `WATCH_ASSISTANT_TOKEN` が一致しているか |
| 「スマホと接続されていません」 | ウォッチとスマホの Bluetooth 接続、両アプリが同一署名・同一 applicationId でインストールされているか |
| 「音声認識を利用できません」 | ウォッチに自アプリ以外の音声認識サービスがあるか（Wear OS の言語設定・オフライン音声認識）。ログの `speech_unavailable.reason`（`only_self` なら自スタブのみ）と `listen_start.recognizer` を確認 |
| 音声認識が即 `ERROR_SPEECH_TIMEOUT` になる | `listen_start.recognizer` が自アプリの `WatchAssistantRecognitionService` を指していないか確認（通常は自スタブを除外して明示選択する） |
| タイマーが鳴らない（フォールバック時） | 通知権限、`alarmManager.canScheduleExactAlarms()` の状態（不正確アラームは遅延し得る） |
| 更新が検知されない | アプリの versionName より新しいタグか、6時間経過しているか、Release が draft/prerelease でないか、`watch-assistant-{wear,phone}-<version>-signed.apk` が Release にあるか（ログの `update_none.reason` を確認） |
| 更新のインストールが始まらない | 「不明なアプリのインストール」許可の有無、ログの `update_permission_required` / `update_install`（`fingerprint_mismatch` 等）を確認 |
| 更新APKの検証に失敗する | ログの `update_install.result`（`fingerprint_mismatch` / `no_signature` / `package_mismatch`）を確認。署名済み資産が確定フィンガープリントと一致しているか確認 |
| phone の初回設定を無人投入したい | 未設定状態でアプリ／サービスを起動し、logcat の `provisioning_code` を取得して `PROVISION` broadcast を送る。設定済みなら拒否される |
| `-unsigned.apk` をインストールできない | 未署名のため。tailnet 内で `scripts/sign-release.sh` により後署名するか、初回配置は `-debug.apk` を使う |

## 既知の制約・次段階

- 署名鍵の生成・保管配置と本番署名は、鍵・認証情報の保管設計（my-environment #230）の確定待ち。
  それまで CI は未署名 release APK とデバッグ署名 APK のみを配布し、更新適用は未検証・未保証。
- echo 以外のバックエンド（Muse 受け口、文脈共有 LLM）は未接続。実測後に選定する。
- スマホ Tailscale オフ時のキューイング／フォールバックは未実装（即時エラー通知のみ）。
- タイル表示時の更新確認は未実装（MainActivity 起動時のみ）。タイルのプレビュー metadata
  （`androidx.wear.tiles.PREVIEW`）は追加済み。
- Wear OS 実機での挙動（Samsung 時計アプリの `EXTRA_SKIP_UI`、長押しアシスタント候補、実音声認識/TTS、
  Data Layer 往復、更新インストール）は未検証。Issue #274 に実機結果を記録する。
