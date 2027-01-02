# Design: Issue 298 - watch-assistant 自動更新

## 1. 着手時の実測確認
指示の現状と実コードを照合し、食い違いは無かった。

- wear `UpdateManager`: 起動時、`UpdatePolicy.shouldCheck`（24時間）で GitHub Releases を取得し、
  `wear` を含む `.apk` の先頭を選んでいた（unsigned / debug を掴みうる）。`downloadAndInstall` は
  通知＋手動ボタン起点で、`canRequestPackageInstalls` が偽なら設定画面を開いていた。
- phone companion: 更新チェックなし、`REQUEST_INSTALL_PACKAGES` なし。
- applicationId は両者 `io.github.centervil.watchassistant`。versionCode/Name は
  `WA_VERSION_CODE`/`WA_VERSION_NAME`、既定 1 / 0.1.0。
- Release 資産は `watch-assistant-{wear,phone}-{version}-{unsigned,debug}.apk`。署名済みは
  tailnet 署名で `watch-assistant-{wear,phone}-{version}-signed.apk`。署名証明書 SHA-256 は親から共有済み。
- `.github/workflows/watch-assistant.yml` の `Prepare version` に
  `versionCode = major*10000 + minor*100 + patch` が既に実装済みだった。

## 2. 資産選択ポリシー（core）
`core/UpdateSelection.kt` に純粋ロジックを置き、wear/phone 共通で利用する。

- 対象: `UpdateTarget.WEAR` / `UpdateTarget.PHONE`。
- 資産名の受理形式（大文字小文字は無視）:
  `^(?:watch-assistant-)?(wear|phone)-v?([0-9]+(\.[0-9]+){0,2})-signed\.apk$`
  - `watch-assistant-` 接頭辞は省略可、バージョンの `v` 接頭辞は省略可（命名ゆれを許容）。
  - 自分側トークン以外（phone 実行時に wear 等）は拒否。
  - `-signed.apk` 以外（`-unsigned.apk`、`-debug.apk`、`-unsigned-signed.apk` 等）は拒否。
  - 資産バージョンは Release タグのバージョンと数値的に一致することを要求（例: `0.2` と `0.2.0` は一致）。
- Release 走査: draft / prerelease と `watch-assistant-v` 以外のタグを除外。現在 versionName より新しいものだけを対象。
- 結果は `UPDATE_AVAILABLE` / `UP_TO_DATE` / `NO_SIGNED_ASSET`。署名済み資産が無い Release は
  `NO_SIGNED_ASSET`（「更新なし」）として扱い、例外にしない。新しい Release に署名済み資産が無くても、
  それより古い署名済み Release が現在より新しければそちらを選ぶ（現実的なフォールバック）。
- 既存 `UpdateManager` の「wear を含む先頭」ロジックは全廃し、本ポリシーに置換した。

## 3. 署名証明書のピン留め
- `core/CertificatePin` に確定済み SHA-256 フィンガープリント定数を持ち、コロン有無・大文字小文字・
  空白を正規化して照合する（64桁 hex 以外は不合格）。
- ダウンロード後、インストール前に `PackageManager.getPackageArchiveInfo(..., GET_SIGNING_CERTIFICATES)` で
  APK の署名情報を取得し、パッケージ名一致・単一署名・SHA-256 一致を確認する。
- 不一致・署名なし・解析不能ならインストールせず、`update_install` に
  `result=invalid_apk|package_mismatch|no_signature|fingerprint_mismatch|verify_error_*` を記録して終了する。
- 照合判定（正規化・一致判定）は core の単体テストで固定する。

## 4. 自動更新フロー（wear / phone 共通の方針）
チェック:
- 起動時（wear MainActivity / phone MainActivity）と、phone はコンパニオンサービス起動時にも実行。
- 間隔は 6 時間（`AssistantProtocol.UPDATE_CHECK_INTERVAL_MILLIS = 6h`）。
  - 根拠: GitHub API 未認証は 60 req/hour/IP。端末あたり最大 4 req/day で十分余裕がある。
    電池・通信負荷も小さく、更新反映も 6 時間以内に収まる。高頻度ポーリングや Actions の
    heartbeat／定期実行は使わない。
- チェック開始時に `lastUpdateCheckMillis` を保存するため、失敗しても同一間隔内で再試行ループしない。
  次回チェック（6 時間後）に再試行され、同じ失敗での無限リトライにはならない。
- 失敗・通信エラー・HTTP 非 200 は `update_check_failed` に理由を残し、例外を外へ出さない。

インストール:
- `canRequestPackageInstalls()` が真なら、ユーザー操作なしでダウンロード→検証→`PackageInstaller` に進む。
- API 31+ で `SessionParams.setRequireUserAction(USER_ACTION_NOT_REQUIRED)` を try/catch 付きで試行する
  （対応しない実装・OEM で例外になっても通常の確認フローへフォールバックするため）。
- API 34+ で `SessionParams.setRequestUpdateOwnership(true)` を try/catch 付きで試行する。
  API 34 で追加された API で、自アプリを更新の owner として要求し、将来の無人更新をOS側に認識させる目的。
  `canRequestPackageInstalls` や OS/OEM のポリシーを回避するものではないため、失敗してもセッションは継続し、
  `update_install` に `updateOwnershipRequested` の成否を記録する。API 31〜33 や未対応環境では
  `STATUS_PENDING_USER_ACTION` が返った場合に `UpdateInstallReceiver` が確認 Intent を起動する従来経路を残す。
- 許可が無い場合:
  - 通知＋設定画面誘導を**初回のみ**行う。`updatePermissionPrompted` を SharedPreferences に永続化し、
    2 回目以降はログ（`result=already_prompted`）だけにして毎回騒がない。
  - 通知も設定画面起動も失敗した場合はフラグを戻し、次回に再試行できるようにする。
  - 許可が下りた状態で次回チェック／インストール試行に入るとフラグを解除し
    `update_permission_granted` を記録して通常の自動経路に戻る。
- 手動ボタン（wear の既存 UI）を押した場合はユーザー操作起点なので設定画面を開く。

ログ（wear は既存 `EventLogger`、phone は同等の `phone.logging.EventLogger`、JSON 行・256KB ローテーション）:
- `update_check`（trigger）
- `update_available`（version, tag）
- `update_none`（reason=up_to_date|no_signed_asset）
- `update_check_failed`（reason）
- `update_asset_selected`（target, asset, version）
- `update_download`（result=start|downloaded|http_*|empty|error, version, asset, bytes）
- `update_install`（result=verified|fingerprint_mismatch|...|session_committed|install_error 等）
- `update_install_result`（success / status / message / pending_user_action_*）
- `update_permission_required` / `update_permission_granted`
- 秘匿情報（code / URL / token 等）は EventLogger 側でもキー名で除外する。

## 5. phone companion の追加要件
- manifest に `REQUEST_INSTALL_PACKAGES` と `POST_NOTIFICATIONS`、`UpdateInstallReceiver` を追加。
- `UpdateManager` は wear と同等（対象は `PHONE` 資産、キャッシュ名は phone 用）。
- 設定 UI は既存画面に「更新状態: ...」を 1 行追加するのみ。履歴 UI は作らない。
- 常駐サービス起動時チェック: `PhoneAssistantListenerService.onCreate()` で 6 時間スロットル付きチェックを
  **採用**した。理由: コンパニオンはユーザーが設定画面を開かないと起動されず、ウォッチからの Data Layer
  受信時にはプロセスが起動するため、そこで更新確認すれば意識せず更新が進む。6 時間スロットルで
  サービス生成が頻発しても GitHub API を叩きすぎない。

## 6. 初回プロビジョニング経路（phone）
背景: release 版コンパニオンは `run-as` 不可で、ADB から設定ファイルを直接書き込めない。
UI 操作なしで backend URL を投入する経路を追加する。

- 判定ロジックは `core/ProvisioningPolicy` に置き単体テストで固定:
  - `isConfigured(backendUrl)`: 空でなければ設定済み。
  - コード: 32 文字の紛らわしい文字を除いたアルファベットから 12 文字生成（約 60 bit）。
  - 有効期限: 10 分。時計巻き戻し（now < issuedAt）も期限切れ扱い。
  - 最大失敗試行: 5 回。上限到達でコード消去＋ロック状態を永続化し、以降は正しいコードでも拒否。
  - 比較は `MessageDigest.isEqual` による定数時間比較。
  - URL は既存 `BackendEndpoint.normalizeBaseUrl` で検証・正規化。コード一致後の URL 不正ではコードを消費しない。
- 経路:
  - phone の MainActivity / PhoneAssistantListenerService 起動時、未設定ならコードを生成して
    **logcat のみ**に出力（`WatchAssistantProvisioning` タグ、`provisioning_code=...`）。
    コード・URL は EventLogger / ファイルへは書かない（キー名フィルタでも除外）。
  - 受信は exported な `ProvisioningReceiver`（action `io.github.centervil.watchassistant.action.PROVISION`）。
    extras は `code` と `backend_url`。例:
    `adb shell am broadcast -a io.github.centervil.watchassistant.action.PROVISION --es code <code> --es backend_url <url>`
  - 設定済み・ロック中・期限切れ・コード不一致・URL 不正はすべて拒否し、`provisioning_result` に
    判定名のみ記録する。成功時は URL を保存（既存 API トークンは保持）し、コードを消費して状態を消す。
  - ロックアウト時の復旧はアプリデータのクリア／再インストール（ロックを放置で解除しない）。
- 脅威モデル: 他アプリからの無断設定を防ぐため「未設定時のみ」「短命」「高エントロピー」「試行制限」
  を組み合わせる。logcat 読み取りは ADB／特権アクセスのみで、公開リポジトリ・永続ログには出ない。
- wear 側の確認: wear に保存する外部設定はバックエンド URL 等が無く、初回設定問題は phone の
  backend URL のみ。wear のマイク権限・アシスタントロール・不明なアプリのインストール許可は
  OS 設定/ADB の初回操作であり、本プロビジョニング経路の対象外（README の初回配置手順に従う）。

## 7. versionCode 単調増加
既存の `Prepare version` 実装を確認し、二重実装はしていない。

- 算出式: `versionCode = MAJOR*10000 + MINOR*100 + PATCH`（タグ `watch-assistant-vMAJOR.MINOR.PATCH`）。
- 既存タグ: 着手時点で `watch-assistant-v*` の Release／タグは無し（親が v0.1.0 を並行作成中）。
  v0.1.0 の versionCode は 100 で、Gradle 既定値 1 より大きく、以後の 0.2.0=200、1.0.0=10000 も単調増加。
- 単調性が崩れるケース: MINOR/PATCH が 100 以上（桁上がり衝突）、先頭ゼロ（`0.01.0` 等）、Int 上限超過。
  これらは従来の正規表現では通っていたため、**不足として** workflow に検証を追加した（式は変更なし）:
  - 先頭ゼロなしの正規表現 `^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$`
  - `MINOR <= 99 && PATCH <= 99`
  - `1 <= versionCode <= 2100000000`
- タグ形式の逸脱は release ジョブを失敗させ、Release を作らない（fail fast）。

## 8. Actions 使用量見積り
- 新規ワークフロー・定期実行・dispatch・heartbeat は追加しない。追加の Actions 実行分は **0 分/月**。
- 既存 `Watch Assistant` workflow の PR/push 実行（1 回約 2〜3 分、無料枠 2,000 分/月）のみで、
  今回の変更でジョブ数・実行時間の増加はほぼ無い。タグリリースは既存どおり。

## 9. テスト方針
- core JUnit: 資産選択（signed のみ、相手側除外、命名ゆれ、タグ不一致、draft/prerelease、署名済み無し、
  フォールバック）、証明書照合正規化、更新間隔 6h、プロビジョニング（未設定判定・コード照合・期限・
  試行制限・URL 検証）、既存テスト退行なし。
- Android 側は kotlinc + android.jar + 依存 jar で wear/phone のコンパイル確認、manifest XML 構文確認。
- CI: 既存 `Watch Assistant` workflow の `:core:test` と debug/release ビルド、DEX 検査。
- 実機インストール・署名済み資産での実更新・実機プロビジョニングは未検証（Muse／親が実施）。

## 10. 検討した代替案
- 24 時間維持: 更新反映が遅く「何も意識しなくても」の体験に合わないため 6 時間に短縮。
- 署名済み Release が無い場合にエラー通知: 署名基盤移行期に毎回騒がしいため「更新なし」扱い。
- 資産名に `wear` を含むだけで判定: unsigned/debug を掴む事故が再発するため厳格な正規表現とタグ照合を採用。
- 証明書照合なし: 不正・別署名 APK をインストール試行し得るため、確定フィンガープリント照合を追加。
- phone のプロビジョニングを UI 入力のみ: release で無人投入できないため、ワンタイムコード付き broadcast を採用。

## 11. ウォッチUI改善（v0.3.0）

### 11.1 着手時の実測確認（指示との照合）
- wear `MainActivity` は Views ベース（Compose なし）。retry / update / logs の3つの `Button` が横並びで、
  細長い四角の常設ボタンだった。`partialView` はあるが小さな TextView で、ログボタン常設・
  部分結果は最小化されていた。指示どおり。
- `TimerLauncher` は `AlarmClock.ACTION_SET_TIMER` に `EXTRA_SKIP_UI=true` を渡し、実行後も画面は不変だった。
- versionCode/Name は `WA_VERSION_CODE` / `WA_VERSION_NAME`（既定 1 / 0.1.0）、タグから
  `major*10000+minor*100+patch` で算出。次版 v0.3.0 は versionCode 300。指示どおり。
- 追加実測: `MainActivity` の `timer_fired` 受信後も `ensurePermissionThenStart()` が続けて呼ばれ、
  完了表示が聞き取り開始で上書きされ得た。UI改善の一環として、`timer_fired` 時は完了画面を表示して
  聞き取りを開始しないよう修正した。

### 11.2 状態モデルと縁アーク（core 純粋ロジック）
- core `WearUi.kt`:
  - `AssistantUiState { IDLE, LISTENING, PROCESSING, RESULT, ERROR }`
  - `ArcMode { HIDDEN, STATIC_WEAK, LISTENING, PROCESSING }`（`animated` 付き）
  - `ArcStateMapper.map(state)`:
    - `LISTENING` -> `ArcMode.LISTENING`（アニメーション）
    - `PROCESSING` -> `ArcMode.PROCESSING`（アニメーション）
    - `IDLE` / `RESULT` / `ERROR` -> `ArcMode.STATIC_WEAK`（静止・低不透明度）
- wear `ui/ArcView`:
  - 画面端に沿う弧を `Canvas.drawArc` で描画（発光用の太い半透明弧＋主弧の2重描き）。
  - 聞き取り中: 青系。`ValueAnimator` で弧の角度（80°〜230°）と不透明度を往復させ、下縁で伸縮・明滅。
  - 処理中: 橙系。固定幅110°の弧を `ValueAnimator` で360°回転。聞き取り中と色・動きとも明確に区別。
  - 待機/結果/エラー: 静止した弱い弧（α48、アニメーターなし）。
  - アニメーターは `setMode` のたびに既存を cancel し、`onDetachedFromWindow` / `onWindowVisibilityChanged` /
    `onVisibilityChanged` / Activity の `onPause` / `onDestroy` で停止する。`onResume` 時のみ再開する。
  - 状態は `MainActivity.setUiState()` から `ArcView.setState()` 経由で `ArcStateMapper` に連動。
  - 画面離脱（タイマー画面へ切替）時は `ArcMode.HIDDEN` にしてアニメーションを止める。

### 11.3 最小表示・ボタン・部分結果
- メイン画面は黒背景＋縁アーク＋RoundInset の縦レイアウト:
  - 時刻（HH:mm、1分ごと更新・resume 中のみ）
  - アイコン（既存 `ic_launcher` 22dp）
  - 中央テキスト（部分結果/認識結果/返答。auto-size 14〜24sp、最大3行）
  - 補助一文（状態。最大1行）
  - 文脈ボタン「もう一度」（PillButton、エラー/結果時のみ表示）
- ログボタンはメインUIから撤去。`EventLogger` は常時記録、`LogsActivity` と `LogUploader` は残す
  （manifest の `.LogsActivity` も維持）。ログは Data Layer アップロード/ADB 等の既存経路で取得できる。
- 更新ボタンも常設しない。自動更新（6時間・起動時、`UpdateManager`）が本線であり、インストール許可が
  無い場合は既存の初回通知＋設定誘導が手動導線の役割を果たすため、専用ボタンは不要と判断した。
  `UpdateManager.checkOnLaunch` は従来どおり呼び、ログ・自動DL/インストール・通知経路を維持する。
- 部分結果: 既存 `onPartialResults` で `centerView` に即時反映（中央・大）。確定時は `beginRouting` が
  確定テキストを中央に置き、結果/エラー表示へ自然に置き換える。
- ボタン: 新規 `ui/PillButton`（`TextView` 派生）。`GradientDrawable` の `cornerRadius = height/2` で
  ピル/丸形状、`PillButton` の `onMeasure` で 48dp 以上を保証、`RippleDrawable` で押下フィードバック。
  メインの「もう一度」は高さ48dp、タイマー画面の「閉じる」「もう一度」は高さ52dp。
  高さ・サイズは core `WearUiPolicy` の定数（`MIN_TOUCH_TARGET_DP=48` 等）を利用。
- 丸画面: 両画面とも `RoundInsetLinearLayout` で丸インセット＋system bar/cutout を padding に反映。
  タイマー画面は 104dp リング＋52dp ボタン行（合計約158dp）で、実測した丸インセット内（約170dp）に収まる。

### 11.4 タイマー結果画面（実行を先、表示は後）
- タイマー定型（system/fallback とも）は従来どおり先に `timerLauncher.startTimer()` を実行し、
  その後に TTS/振動/ログと結果画面表示を行う。表示待ちでタイマー開始を遅らせない。
- 専用画面 `TimerRingView`:
  - 残り時間リング（背景リング＋進捗弧）＋中央に `M:SS`（1時間以上は `H:MM:SS`）＋下に「残り N秒」/「完了」。
  - 下部にピル型の丸い「閉じる」「もう一度」ボタン。閉じるは Activity 終了、もう一度は同じ秒数で
    `timerLauncher.startTimer()` を先に再実行してからカウントダウンを再開する。
- カウントダウン値は core `TimerCountdown.remainingSeconds(endElapsedMillis, nowElapsedMillis)` で
  終了時刻（`SystemClock.elapsedRealtime` 基準）から算出する**表示専用**の値。
  - system タイマーの正本は時計アプリ（`ACTION_SET_TIMER`）、fallback の正本は `AlarmManager`＋
    `FallbackTimerReceiver`。本アプリの表示は実行・停止・延長を一切行わず、二重管理しない。
  - 画面のティッカーは表示中かつ resume 中のみ250ms間隔で動き、pause/destroy/画面切替で停止する。
  - fallback 発火時は既存の `Timer` 完了フロー（通知＋`timer_fired` intent）で完了画面を表示する。
- 代替案:
  - 時計アプリの画面へそのまま遷移（`EXTRA_SKIP_UI=false`）: 黒画面の途切れや戻り導線が機種依存になり、
    実行速度・既存実機検証（SKIP_UIで成立）を崩すため不採用。自前の表示専用カウントダウンを採用。
  - 自前タイマーへ完全移行: 時計アプリ側と二重管理になり、バックグラウンド精度・既存実績を損なうため不採用。

### 11.5 Wear OS 公式ガイド参照と採用箇所
Web 参照可能だったため以下を参照（2026-12-31）:
- Material 3 Expressive for Wear（概要・Embrace round / Motion / Shape）:
  https://developer.android.com/design/ui/wear/guides/get-started
- Material 3 Expressive 適用（shape/motion、edge 周りの表現）:
  https://developer.android.com/design/ui/wear/guides/get-started/apply
- Wear OS ボタン（タップ領域・ボタン階層・サイズ）:
  https://developer.android.com/training/wearables/compose/buttons
- Wear OS アプリ品質ガイドライン（48x48dp タップ領域 WO-V2 等）:
  https://developer.android.com/develop/quality-guidelines/wear-app-quality.html
- Wear OS 画面サイズ（最小 192dp を意識、外周マージン、丸画面）:
  https://developer.android.com/training/wearables/design/screen-shapes
- Wear OS 向け Material3 の ARC タイポグラフィ/形状:
  https://developer.android.com/training/wearables/compose/migrate-to-material3

採用した原則と箇所:
- **Embrace round / 丸画面最適化**: 画面端に沿う弧（`ArcView`）、丸インセット内に収まる中央寄せレイアウト、
  残り時間リング（`TimerRingView`）。
- **タッチターゲット 48dp 以上**: `WearUiPolicy.MIN_TOUCH_TARGET_DP=48` と `PillButton` の最小寸法保証。
- **丸みのあるボタン/ボタン階層**: ピル型 `PillButton`、主操作「もう一度」/副操作「閉じる」を色・配置で分離。
- **Expressive motion**: 聞き取り中=伸縮・明滅、処理中=回転、状態遷移に連動。画面離脱で停止。
- **最小限の情報とタイポグラフィ階層**: 時刻（小）・アイコン・中央の大きな一文・補助一文。
- **小さい画面優先**: 192dp 級でも収まるよう固定要素を抑え、中央テキストは auto-size。
- 注: 本アプリは既存方針（新規依存なし）のため Compose Material3 コンポーネントは使わず、
  Views + 標準 `Canvas` / `ValueAnimator` / `GradientDrawable` で原則を踏襲した。

### 11.6 デバッグ状態固定（debug 限定・本番経路に影響なし）
- `wear/src/debug` の `DebugUtterance.applyUiDirective()` に以下 intent extra を追加:
  - `io.github.centervil.watchassistant.DEBUG_UI_STATE`
    (`listening` / `partial` / `processing` / `result` / `error` / `timer`)
  - `io.github.centervil.watchassistant.DEBUG_UI_TEXT`（部分結果/結果/エラー文言）
  - `io.github.centervil.watchassistant.DEBUG_UI_TIMER_SECONDS`（`timer` 時の秒数）
- 状態固定時は音声認識を開始せず、ログに `debug_ui_state` を記録（本文は保存しない）。
- release variant の `DebugUtterance` は同じシグネチャの no-op で、extra 名・文字列を含まない
  （core テストで release/main ソースにマーカーが無いことを固定。CI の既存 DEX 検査も維持）。

### 11.7 テスト方針・Actions 使用量
- 追加 core テスト `WearUiTest.kt`（テスト先行で red 確認後実装）:
  - `ArcStateMapper`: 聞き取り中/処理中の区別とアニメーション有無、待機/結果/エラーは非アニメーション。
  - `TimerCountdown`: 残り秒数の切り上げ・0クランプ、時刻フォーマット、進捗クランプ。
  - `WearUiPolicy`: 48dp タップ領域、弧角度、リングサイズ。
  - ソース不変条件: メインUIに LogsActivity/ログボタン/更新ボタン/フレームワーク Button が無いこと、
    PillButton の角丸・48dp保証・Ripple、ArcView の停止処理、LogsActivity/LogUploader/EventLogger 維持、
    manifest の nosensor 維持、release/main に debug マーカーが無いこと、タイマー実行→画面表示の順序。
- 既存 core テスト・backend テスト・CI（`watch-assistant.yml`）は変更なしで実行。
- Android 側は kotlinc + android.jar API 34 + 依存 jar で wear main+debug / main+release をコンパイル確認。
- Actions 使用量見積り: 新規ワークフロー・定期実行・dispatch は追加しない。追加分は 0 分/月。
  PR CI は既存 `Watch Assistant` の1回（目安 2〜4 分、従来同等）のみ。
- 未検証: 実機/エミュレータでの見た目・アニメーション・タップ感・タイマー遷移は Muse が確認する。

### 11.8 Muse エミュレータ検証後の修正（タイマー画面ボタン崩れ）
- Muse の watch5 AVD（454x454）検証で、部分結果・処理中・結果・タイマー画面遷移（`timer_set latencyMs=72`）は
  確認できたが、タイマー画面下部の「閉じる」が2行折り返し、「もう一度」が「もう…」と省略されていた。
- 原因: 454px（密度2.0で227dp）の丸画面では、`RoundScreenInsets` の左右インセット（各67px）を引くと
  コンテンツ幅が320px（160dp）しかない。従来は15sp・左右padding 14dp・ボタン間6dpで
  2ボタン合計が約167dpとなり、160dpを超えていた。
- 修正方針（タップ領域48dp以上・丸画面収まりを維持）:
  - `PillButton`: 文字14sp、左右padding 8dp（`WearUiPolicy.PILL_BUTTON_TEXT_SIZE_SP=14f`、
    `PILL_BUTTON_HORIZONTAL_PADDING_DP=8`）。`maxLines=1` / ellipsize END は維持。
  - タイマー画面: リング径104→96dp、ボタン高さ52→48dp（`TIMER_BUTTON_HEIGHT_DP=48`）、
    ボタン間6dp、リング下マージン2dp。
  - 見積り: ボタン幅は「閉じる」3文字=58dp、「もう一度」4文字=72dp、間6dpで合計136dp（160dpに対し24dp余裕）。
    縦は96+2+48=146dp（160dpに対し14dp余裕）。実測比率で丸の弦内にも収まる。
- 再発防止テスト: `WearUiPolicyTest.timerButtonRowFitsWatch5RoundContentWithFullLabelsOnOneLine` で
  454x454（インセット67px・密度2.0）のコンテンツ幅/高さに対しボタン行・列が余裕を持って収まることを固定。
  併せて `WearUiInvariantTest` で PillButton がポリシー定数を使うこと、タイマー画面がポリシー定数を使うことを固定。

## 12. コンパニオンハブ＋スマホ側入口（v0.4.0）

### 12.1 着手時の実測確認
- phone `PhoneAssistantListenerService` は Data Layer `/assistant/request` を受け、
  `HttpBackendClient.postText` で旧 echo 形式 `POST /assistant/request {id,text,clientSentAt}` を呼んでいた。
- phone には queue 永続化・ポーリング・音声フォーカス・TTS・通知・アシスタント入口が無かった。
- wear は `AssistantProtocol.REQUEST_TIMEOUT_MILLIS=20_000` で無言待ちし、応答の `dispatched` を見ていなかった。
- #299 で `POST /api/chat {source,text}` → `{reply,dispatched,queue_id}`、`GET /api/muse-queue/item?id=`、
  `POST /api/muse-queue/ack {id}` が実装・本番反映済み。
- phone/ wear は同一 applicationId・同一署名前提。phone の release は `run-as` 不可。

### 12.2 コンパニオン→共通受け口
- phone は Data Layer `PATH_REQUEST`（watch 内部トランスポート。旧 echo HTTP ではない）を受けたら
  `POST {backend}/api/chat` に `{"source":"watch","text":...}` を送る。旧 echo HTTP `/assistant/request` 呼び出しは廃止。
  互換は不要（#299 の `watch-assistant` alias はサーバー側に残るが、v0.4.0 は `watch` を送る）。
- 応答の解釈は core `ChatOutcomeClassifier` で固定する:
  - `dispatched=false` かつ `reply` 非空 → 即答。Data Layer 応答（`ok=true,text=reply,dispatched=false`）を返す。
  - `dispatched=true` かつ `queue_id` 非空 → 投げ込み。中継文 `reply` を即 Data Layer 応答（`dispatched=true,queueId`）で返す。
    watch は従来どおり表示/TTS/振動し、待機を終了する（聞き取り・オーディオは既存経路で解放）。
    同時に phone は queue_id を永続化し、ポーリングを開始する。
  - HTTP 非 2xx / 応答不正 / 到達不可 / タイムアウト → 失敗。watch にエラー応答を返し、表示+振動（既存 `finishWithReply`）させる。
- HTTP タイムアウト: connect 1.5s、read 4.0s（最大 5.5s）。watch 側の無言タイムアウトは 20s→7s に短縮し、
  失敗時も即エラー表示+振動する。サーバー側音声予算（watch 2.0s / earbuds 3.0s）と合わせ体感を壊さない。
- 失敗時ログ: `chat_send` / `chat_self_answer` / `chat_dispatched` / `chat_failed` を phone `EventLogger` に残す。
  発話本文はログに複製せず `text_len` のみ（記録の正本はサーバー側 chat-log）。

### 12.3 再送キュー（outbox）の上限・期限・二重送信防止
- 送達が確実に失敗した場合のみ永続 outbox に入れる（再送対象）:
  - DNS 解決不能・接続拒否・接続タイムアウト等、リクエストボディを送る前の失敗。
  - 送信後にタイムアウト/切断/HTTP 5xx/応答不正となった場合は「サーバーに届いて処理された可能性」があるため
    自動再送しない（二重投げ込み・二重即答を防ぐ）。watch には失敗を返しログに残す。
- 上限: `OUTBOX_MAX_ITEMS=5`（超過時は最古を `outbox_dropped reason=evicted` でログして破棄）、
  `OUTBOX_MAX_ATTEMPTS=5`、期限 `OUTBOX_DEADLINE_MILLIS=10分`、再送間隔 30s→60s→120s→240s。
- 重複防止: `requestId` をキーに outbox 内で一意。直近処理済み requestId を最大50件保持し、
  同じ Data Layer リクエストの再配達は無視（`duplicate_request` ログ）。
- outbox 消化はハブサービス起動時・受信時・次回スケジュールで行う。期限超過/試行上限は
  `outbox_dropped reason=expired|max_attempts` でログして終了。

### 12.4 queue 永続化・ポーリング・状態遷移
- 永続化形式は core `MuseQueueCodec`（1行1項目、フィールドは URL-safe Base64）で文字列化し、
  phone の SharedPreferences に保存する。再起動で消えない。
- 状態: `PENDING`（投げ込み済み・返答待ち）→ `ANSWERED`（返答取得済み・未配達）→ `DELIVERED`（配達着手済み・ack待ち）→ 消去（ack成功）。
  - `PENDING`: `GET /api/muse-queue/item?id=` を段階的間隔でポーリング。
    15秒（〜60秒）→30秒（〜5分）→上限60秒。全体期限2時間。期限超過は `queue_poll_expired` で消去。
  - `ANSWERED`: 配達処理へ。配達着手前に `DELIVERED` を永続化する（at-most-once。再起動しても読み上げを繰り返さない）。
  - `DELIVERED`: ack のみ再試行（5s→10s→20s…上限60s、`QUEUE_ACK_DEADLINE=24時間`）。
    ack 失敗は `queue_ack_failed` をログし、読み上げ自体は繰り返さない。期限超過は `queue_ack_expired` で消去。
- ack 成功は項目を消去。ack はサーバー側で冪等（pending 409 / answered 200 / already_acked）。
- ポーリングは Actions と無関係（端末内処理）。GitHub Actions の定期実行は追加しない。

### 12.5 フォアグラウンドサービスと Android 制約
- `CompanionHubService` を `dataSync` 型のフォアグラウンドサービスとして実装。
  queue または outbox に処理対象がある間だけ起動し、空になったら `stopSelf()`。
  常時通知は最小限（低重要度・ongoing「Museの返答を待っています」）で、待機が無いときは出さない。
- 起動契機: 投げ込み発生時 / outbox 追加時 / MainActivity 起動時に処理対象があるとき /
  BOOT_COMPLETED（保留項目があるとき）。`onStartCommand` はスケジュールされた次時刻に
  `ScheduledExecutorService` でポーリング・ack・outbox を処理する。
- Android 制約への設計判断:
  - Android 12+ のバックグラウンドからの FGS 起動制限があるため、`startForegroundService` は try/catch し、
    拒否時は `hub_start_failed` をログして永続 queue を残す。次回のアプリ起動・Data Layer 受信・boot で再開する。
  - Android 14+ で必要な FGS 種別は `dataSync`。Android 15 の dataSync 6時間/24時間制限内に収まるよう
    ポーリング期限を2時間とする。
  - 電池最適化（Doze/OEM 殺害）は FGS で緩和するが保証しない。`REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` は
    追加しない（権限・ストア要件を重くするため）。端末側の電池制限で遅延・停止し得ることを未検証制約として明記。
  - 追加権限は最小限: `FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_DATA_SYNC`、`RECEIVE_BOOT_COMPLETED`、
    スマホ側アシスタント用の `RECORD_AUDIO`、タイマー/アラーム用の `com.android.alarm.permission.SET_ALARM`。
    `POST_NOTIFICATIONS` は既存。いずれも通常権限または実行時ダイアログで、課金・特権は無い。

### 12.6 返答の配達（耳／未接続）
- イヤホン接続判定は `AudioManager.getDevices(GET_DEVICES_OUTPUTS)` に
  Bluetooth A2DP / Bluetooth SCO / 有線ヘッドセット / USB ヘッドセットが含まれるかで行う（接続=装着前提）。
  判定は core `AudioRoutePolicy`、配達手順は core `DeliveryPolicy.plan(headsetConnected)` で固定。
- 接続時:
  1. `AudioFocusRequest`（`AUDIOFOCUS_GAIN_TRANSIENT`、AudioAttributes `USAGE_ASSISTANT`/`CONTENT_SPEECH`）を取得。
     duck は採用しない: 返答を確実に聞き取れることと、返却後に再生アプリが自動再開する挙動を優先する。
     duck/pause の実挙動は再生アプリ依存のため実機確認項目。
  2. 通知（停止アクション付き）を出す。停止アクションは読み上げを中断しフォーカスを返却して ack へ進む
     （耳を塞がない割り込み手段）。
  3. 返答を文境界で最大120文字に分割（`ReplyTextChunker`）し、TTS（ja-JP）で順次読み上げ。
  4. 完了・エラー・中断・フォーカス喪失のいずれでも `abandonAudioFocusRequest` してフォーカスを返却。
  5. 完了後に `POST /api/muse-queue/ack`。失敗は再試行し、読み上げは繰り返さない。
- 未接続時:
  - TTS・フォーカス取得・スマホスピーカー出力は行わない（無音）。
  - 通知（返答テキスト）とサーバー chat-log 記録のみ。加えて Data Layer `PATH_QUEUE_REPLY` で
    接続中ウォッチへ返答を送り、ウォッチは振動+表示する（アプリ非前面でも振動、前面なら表示/TTS）。
    ウォッチ不在・送信失敗は `reply_watch_send_failed` をログ。
  - その後に ack。
- ログ: `reply_delivery_start` / `reply_focus_acquired` / `reply_focus_released` / `reply_notification_posted` /
  `reply_tts_start` / `reply_tts_done` / `reply_tts_interrupted` / `reply_watch_sent` / `queue_ack` /
  `queue_ack_failed`。返答本文はログに保存せず長さのみ。

### 12.7 スマホ側アシスタント入口（Buds 長押し）
- phone に `PhoneVoiceInteractionService` / `PhoneVoiceInteractionSessionService` / `AssistActivity` を追加し、
  デフォルトアシスタント候補に出るようにする。`AssistActivity` は `ACTION_ASSIST` でも起動可能。
- 起動直後に `SpeechRecognizer`（ja-JP、部分結果）を開始し、部分結果を画面に即時表示。
- 確定後は既存 core `CommandRouter` を再利用:
  - タイマー/アラームは `AlarmClock.ACTION_SET_TIMER` / `ACTION_SET_ALARM`（SKIP_UI）でローカル即実行し、
    確認文を即返す。受け手が無い場合はエラー文言（スマホ側はフォールバックタイマー未実装のため範囲外）。
  - それ以外は `POST /api/chat {source:"earbuds",text}`。
    - 即答: イヤホン接続時はフォーカス一時取得→TTS→返却。未接続時はスマホスピーカーで鳴らさず画面表示のみ。
    - 投げ込み: サーバー中継文「Museに聞いてます。返ってきたら読み上げます。」を即読み上げ/表示して
      フォーカスを即返却し、queue を永続化してハブサービスへ渡し、Activity を終了する。返答は 12.6 と同じ経路。
    - 到達不可等: 即エラー表示+振動（可能なら TTS）、ログ。
- 画面ロック中・画面オフ: `AssistActivity` に `showWhenLocked` / `turnScreenOn` を設定し、
  VoiceInteractionSession 経由の起動を試みる。ただしロック画面での音声認識・Activity 起動は
  OS/OEM・デフォルトアシスタント設定・キーガード設定に依存し、保証できない（未検証制約として記録）。
- 権限: `RECORD_AUDIO`（実行時許可が必要。未許可ならエラー表示と設定誘導）、`SET_ALARM`（通常）。

### 12.8 ウォッチ側の変更
- Data Layer 応答に `dispatched` / `queueId` を追加し、`Dispatcher`/`MainActivity` でログ `backend_dispatched` を残す。
  投げ込み応答でも既存 `finishWithReply` で表示/TTS/振動して待機終了する（20秒待ちは廃止、7秒へ短縮）。
- `PATH_QUEUE_REPLY` 受信サービスを追加。前面なら既存 UI へ返答を表示+TTS、背面でも振動し、
  取得できなかった場合は通知（権限あり時）と保留保存で次回起動時に表示する。
- 既存 UI（v0.3.0）、タイマー定型、自動更新、プロビジョニング、権限・ロール、orientation、debug 発話注入は維持。

### 12.9 デバッグ検証手段（本番経路に影響なし）
- `backend/mock_muse_server.py`（標準ライブラリのみ）: `/api/chat`、`/api/muse-queue/item`、`/api/muse-queue/ack`、`/health`。
  発話に「投げ込み」を含むと dispatch（中継文、`queue_id` 発行）、それ以外は即答。返答は
  `MOCK_ANSWER_DELAY_SEC`（既定5秒）後に answered になる。ack は冪等、pending へは 409。
- phone debug ビルドのみの `DebugHubReceiver`（`phone/src/debug` と `src/debug/AndroidManifest.xml`）:
  - `DEBUG_INJECT_REPLY`（extras: `reply`, `force_headset`）: ANSWERED 項目を注入して配達経路を実行。
  - `DEBUG_STOP_REPLY`: 読み上げ中断（通知の停止アクションと同じ処理）。
  - release APK には receiver・クラス・文字列を含めない（variant source set 分離 + DEX 検査）。
- wear の既存 `DEBUG_UTTERANCE` で「即答」「投げ込み」「到達不可」を確認できる。

## 13. 更新スロットル再設計・WorkManager定期実行・プレースホルダー防止・プロビジョニング配送堅牢化（v0.4.1）

### 13.1 背景と実測課題
- v0.4.0 実機到達後の実測で以下の課題が判明した:
  1. バックエンド URL 未設定時に入力欄へプレースホルダー `http://<Tailscale上のホスト>:8787` がそのまま入っており、設定済みと誤認され保存も可能だった。`<...>` を通してしまうため `ProvisioningPolicy.isConfigured` が true になり、プロビジョニングが `rejected_already_configured` でブロックされた。
  2. プロビジョニング broadcast（action `io.github.centervil.watchassistant.action.PROVISION`）で、明示 component または package 指定がない暗黙 broadcast の場合に受信されない疑い、および receiver 側で action 不一致時に無言 return しログが追えない問題があった。
  3. 更新チェックで開始時に時刻を先書きしていたため、Doze 中の通信失敗でも 6 時間スロットルを消費し沈黙した。またウォッチは `onNewIntent`（再起動等）でチェックしていなかった。

### 13.2 更新ポリシーの再設計（失敗時15分再試行・成功6時間）
- core `UpdatePolicy`:
  - 成功時刻（`lastSuccessMillis`）と失敗時刻（`lastFailureMillis`）を分離。
  - HTTP 200 かつ資産選択完了（`UP_TO_DATE` / `NO_SIGNED_ASSET` / `UPDATE_AVAILABLE`）のみを成功として扱い、成功時刻を記録（次回は 6 時間後）。
  - HTTP 非 200・例外・ダウンロード失敗・インストールセッション失敗は失敗時刻を記録し、15 分（`UPDATE_FAILURE_RETRY_INTERVAL_MILLIS`）後に再試行可能。
  - 設定キー: `last_update_success_ms` / `last_update_failure_ms` を新設し、旧キー `last_update_check_ms` は廃止・引き継がない（更新直後に即時チェック可能）。
  - 同時実行ガード: `AtomicBoolean` による `checkInProgress` で起動時・定期 Worker・手動ダウンロードが重なっても二重実行しない。
  - 時刻巻き戻し（`now < lastSuccess` または `now < lastFailure`）時も永久停止せず即時チェックを許可。

### 13.3 WorkManager による端末内定期チェック
- 依存追加: `androidx.work:work-runtime-ktx:2.9.1`（wear / phone 両方）。
  - 採用根拠: Doze 中の通信制約（`NetworkType.CONNECTED`）待機、端末再起動後の持続性、OS 互換性（Android 14/15 への適合）。
  - GitHub Actions への影響: 端末内 WorkManager であり、GitHub Actions の実行分・新規ワークフロー・dispatch は一切発生しない（追加 0 分/月）。
- スケジュール設計:
  - 定期: 6 時間周期（`PeriodicWorkRequest`、`ExistingPeriodicWorkPolicy.KEEP`、`NetworkType.CONNECTED` 制約）。
  - 再試行: Worker 失敗時は `Result.retry()`（Exponential Backoff 15分〜）、またスロットル中かつ失敗再試行残時間がある場合は遅延付き OneTimeWork（`ExistingWorkPolicy.KEEP`）で 15 分級の再試行を担保。
  - enqueue 契機: phone は `MainActivity.onCreate` および `CompanionBootReceiver`、wear は `MainActivity.onCreate` と `onNewIntent`。冪等な unique work のため何度呼んでも安全。
- 実行分離:
  - `UpdateManager.runCheckSynchronous` でチェック本体をバックグラウンドスレッドから直接呼び出し、結果を `UpdateCheckOutcome` で返す。
  - バックグラウンド実行（`isForeground=false`）時にインストール許可がない場合は設定画面を勝手に開かず、通知に留める（起動時チェックの既存挙動は維持）。

### 13.4 ウォッチ onNewIntent 更新チェック
- `MainActivity.onNewIntent` で `trigger = "relaunch"` として `updateManager.checkOnLaunch` を実行。同時に `UpdateScheduler.enqueuePeriodic` も呼ぶ。

### 13.5 プレースホルダー URL の完全拒否と UI 改善
- `BackendEndpoint.normalizeBaseUrl`: `<` または `>` を含む文字列を即座に拒否（null）。
- `ProvisioningPolicy.isConfigured`: `BackendEndpoint.normalizeBaseUrl(backendUrl) != null` に厳格化。プレースホルダー保存状態でも未設定扱い。
- phone `MainActivity`:
  - プレースホルダーは hint にのみ出し、入力欄 text には入れない。
  - 保存済み URL が正規化不能な場合は空欄とし、状態表示は「未設定：バックエンドURLを入力して保存してください」と明記。
  - プロビジョニングもプレースホルダー保存状態から受け付け可能（`rejected_already_configured` にならない）。

### 13.6 プロビジョニング broadcast の堅牢化
- `ProvisioningReceiver`:
  - 受信時に必ず `provisioning_broadcast_received` ログを出力（`hasAction`, `actionMatched`）。code や URL 等の機密値はログに出さない。
  - action 不一致時も無言 return せず、`rejected_action_mismatch` としてログに記録。
  - manifest の intent-filter に `<category android:name="android.intent.category.DEFAULT" />` を追加。`android:exported="true"` は維持。
- コード生成契機追加:
  - `CompanionHubService.onCreate` でも `ProvisioningManager.ensureCode()` を呼び、MainActivity を開かなくてもコードが発行される経路を確保。
- broadcast 送信手順（Muse 検証用）:
  - 明示 component 配送:
    `adb shell am broadcast -n io.github.centervil.watchassistant/.phone.provision.ProvisioningReceiver -a io.github.centervil.watchassistant.action.PROVISION --es code <code> --es backend_url http://<host>:8787`
  - パッケージ指定配送:
    `adb shell am broadcast -p io.github.centervil.watchassistant -a io.github.centervil.watchassistant.action.PROVISION --es code <code> --es backend_url http://<host>:8787`
  - 期待ログ: `provisioning_broadcast_received` → `provisioning_result=accepted`（設定後 `statusView` が「設定済み」に変化）。

### 13.7 Actions 使用量見積り
- 新規ワークフロー・定期実行・dispatch は追加しない。端末内 WorkManager 定期実行のため追加の Actions 実行分は **0 分/月**。
- CI は既存 PR/push ワークフローのみで、無料枠（2,000分/月）への影響なし。

## 14. ASSIST 再長押し不発修正（セッション再利用対応、v0.4.2）

### 14.1 実機実測背景と訂正記録
- ウォッチ v0.4.1 (401) 実機検証（2026-12-31 17:56）で、1回目のホームボタン長押しは `app_start(source=assist)` から聞き取りまで正常起動し Back で終了したが、2回目以降の長押しでは `WearAssistManager` が `launchVoiceInteractionService: launched` を出す一方で `app_start` が一切出ず、`dumpsys voiceinteraction` に `Active session` が `mShown=false` で残存する事象が確認された。
- 原因:
  - wear `assist/VoiceServices.kt` の `WatchAssistantSessionService.onNewSession()` でのみ `MainActivity` を起動し、`WatchAssistantSession.onShow()` は `hide()` のみを呼んでいた。
  - OS が既存 `VoiceInteractionSession` を再利用すると `onNewSession()` は呼ばれず `onShow()` のみが呼ばれるため、2回目以降が起動しなかった。
  - phone `phone/assist/PhoneAssistServices.kt` も同一構造（`onNewSession()` 起動のみ＋`onShow()` は `hide()` のみ）であり、Buds 長押し等で同様の不発が起きる状態だった。
- **重要訂正（設定値に関する記録・コード変更なし）**:
  - ウォッチの `setting_home_key_long_press` は `googlevoiceassistant/googlevoiceassistant` が正常値（「デジタルアシスタント」トークン）。これを自アプリ名に書き換えるとウォッチ設定 UI 上「未割当」となる。本設定値には一切変更を加えない。

### 14.2 設計とライフサイクル修正（wear / phone 共通）
- core 純粋ロジック `core/AssistSessionPolicy.kt`:
  - `AssistSessionPolicy.onNewSession()`: `shouldLaunchActivity = false`、`shouldDisableUiOnCreate = true` を返す（`onNewSession` はセッション生成のみで起動しない）。
  - `AssistSessionPolicy.onShow(showCount, alreadyFinished)`: `showCount` や `alreadyFinished` に関わらず常に `shouldLaunchActivity = true` を返す（「show が来たら毎回起動」）。
  - `AssistSessionPolicy.cleanupAfterLaunch(outcome, finishSupported)`: `finishSupported=true` なら `AssistSessionCleanup.FINISH`、未対応時は `HIDE` を返す。
  - `AssistSessionHandler`: `onCreate()` → `onShow(showFlags)` の実行順序（UI 無効化、`assist_session_show` 記録、Activity 起動、`assist_launch` または `assist_launch_failed` 記録、後始末 `finish()`／例外時 `hide()` フォールバック）を統括する。
- wear `WatchAssistantSessionService` / `WatchAssistantSession`、phone `PhoneAssistantSessionService` / `PhoneAssistantSession`:
  - `onNewSession()` では Activity を起動せず、`VoiceInteractionSession` の生成のみ行う（二重起動防止）。
  - `onCreate()` で `setUiEnabled(false)` を呼び、セッション自身のオーバーレイ UI を出さない。
  - `onShow(args, showFlags)` 内で `AssistSessionHandler.onShow(showFlags)` を呼び、`Intent.ACTION_ASSIST`（`FLAG_ACTIVITY_NEW_TASK or FLAG_ACTIVITY_CLEAR_TOP or FLAG_ACTIVITY_SINGLE_TOP`）で `MainActivity`（wear）／`AssistActivity`（phone）を毎回起動する。
  - Activity 起動後に `VoiceInteractionSession.finish()` を呼び出し、残存セッションを残さない。
    - `android.jar`（compileSdk 34 / `javap` 確認）および `kotlinc` で `VoiceInteractionSession.finish()` の利用可否を確認済み。実行時に例外が出た場合のみ `hide()` へフォールバックする。
    - `finish()` 済みセッションへ万一 `onShow()` が再来しても、`AssistSessionPolicy.onShow()` は毎回起動判定となる。
- phone `AssistActivity.onNewIntent`:
  - 既存の `AssistActivity`（`singleTop`）が生存している間に再長押しで `onNewIntent` が届いた場合も、保留中の終了タイマー・TTS・音声フォーカス・`SpeechRecognizer` をリセットして `startListening()` を再開するよう補強した。

### 14.3 構造化ログ（EventLogger）
- wear / phone とも既存の `EventLogger` により以下を常時記録（機微情報は記録しない）:
  - `assist_session_show`: `target` (`wear`|`phone`), `showFlags`, `hasArgs`, `showCount`
  - `assist_launch`: `target`, `action` (`android.intent.action.ASSIST`), `showCount`
  - `assist_launch_failed`: `target`, `reason`（例外クラス名等）, `showCount`
- wear `MainActivity` の既存 `app_start`（`source=assist`）ログは維持する。

### 14.4 バージョン・テスト・Actions 見積り
- バージョンは既存タグ駆動（`WA_VERSION_NAME` / `WA_VERSION_CODE`、v0.4.2 は `402`）を維持し、コード内ハードコードは行わない。wear / phone 同一版・同一署名前提を維持。
- core テスト `AssistSessionPolicyTest` / `AssistSessionInvariantTest` を先行追加し、繰り返し `onShow` で毎回起動すること、`onNewSession` で起動しないこと、`onCreate` で `setUiEnabled(false)` すること、`finish()` と失敗時 `hide()` フォールバック、`EventLogger` イベント記録を検証・固定。
- Actions 使用量見積り: 新規ワークフロー・定期実行・dispatch は追加しない（追加 0 分/月）。

## 15. ローカル定型拡大・返答非表示・高速モデル意図判定（v0.5.0）

### 15.1 背景
- 定型（ストップウォッチ、時刻、日付・曜日、電池残量、タイマー/アラーム言い回し拡張、画面ライト）をローカル即実行拡大。
- ウォッチ発話時の返答画面表示/TTSを停止し投げ込み専用化（振動+受け付け確認のみ）。
- 未該当発話はサーバー側（`apps/unified-pwa/server.py` `/api/chat`）で高速モデルに1回意図判定させ、端末制御アクション（`set_timer`, `set_alarm`, `stopwatch`, `query_time`, `query_date`, `query_battery`, `open_flashlight`）が取れれば端末でローカル実行。遅延予算は watch 2.0s / earbuds 3.0s。判定不能・不正出力は投げ込みへフォールバック。
- 音声入力改善: 起動時は `PREPARING`（聞き取り準備中）アークを表示し、`onReadyForSpeech` で `LISTENING`（どうぞ話してください）へ遷移。無言5秒許容（`EXTRA_SPEECH_INPUT_*_SILENCE_LENGTH_MILLIS` 5000L）と部分結果蓄積・継ぎ足し（`UtteranceAccumulator`）、フィラーのみ拒否（`FillerFilter`）。
- タイマー/アラームは Samsung 純正時計アプリ画面へ遷移（`EXTRA_SKIP_UI=false`）。ストップウォッチも Samsung 純正時計アプリ起動を優先し、利用不能時のみ自前カウントダウン/ストップウォッチへフォールバック。

### 15.2 定型対象範囲一覧表
| 定型種別 | 判定フレーズ例 / 言い回し | 実行動作 | 見送り / 保留理由 |
| --- | --- | --- | --- |
| ストップウォッチ | ストップウォッチ, 起動, 開始, 止めて, 再開, リセット, 何秒 | Samsung純正時計アプリ起動優先, フォールバック時アプリ内永続画面 | wear-phone間状態同期は今回対象外 |
| 現在時刻 | 今何時, 何時ですか, 時刻を教えて | ローカル即時確認＋表示/短TTS | 特になし |
| 日付・曜日 | 今日何日, 何曜日, 日付を教えて | ローカル即時確認＋表示/短TTS | 特になし |
| 電池残量 | 電池残量, バッテリー何パーセント | ローカル即時確認＋表示/短TTS | 特になし |
| タイマー拡張 | 3分計って, 3分後に教えて, 3分タイマーかけて | Samsung純正時計アプリ画面遷移（SKIP_UI=false）, アプリ内画面フォールバック | 特になし |
| アアラーム拡張 | 7時に起こして, 7時にアラームセットして | Samsung純正時計アプリ画面遷移（SKIP_UI=false） | 特になし |
| 懐中電灯 | 懐中電灯, ライトつけて, 画面を白くして | wear: 白画面全画面化+輝度最大, phone: 対象外表示 | phone端末の物理ライトオンは見送り（対象外明示） |

## 16. 三段構成 第1・2段＋遅延判定接続（v0.6.0、Issue #343）

### 16.1 概要
- **第1段（ウォッチ内ルール拡張）**: `CommandRouter` でストップウォッチ、タイマー、アラーム、時刻、日付、電池、ライトの言い換え揺れを網羅。
- **第2段（スマホ内小型分類器）**: `SmallClassifier`（純粋 Kotlin、文字 2〜3 gram ＋ ロジスティック回帰級、同梱重み）により信頼度閾値 `0.90`（検証28件で測定、誤実行0）で判定。高信頼・決定的パース成功時は即実行、低信頼・その他は棄権して判定待ちキューへ。
- **遅延判定接続（phone）**:
  - 棄権分を永続キュー（`CompanionHubStore` 拡張）に投入。
  - Tasker 連携 broadcast（`io.github.centervil.watchassistant.action.TAILNET_ON_REQUEST` / `TAILNET_RESTORE_REQUEST`）で tailnet を一時オン。
  - 判定サービス契約（#342 実契約、`POST {decisionBaseUrl}/v1/decide`, `profile: "voice_action"`, Bearer token）に接続。
  - 4xx は再試行せず record ＋通知、429/5xx はバックオフ再試行。10分期限超過時は記録＋通知で停止（投げ込みしない）。
  - 時間敏感操作の発話時刻補正（タイマー・ストップウォッチ・アラーム・クエリ等の遅延超過チェック）。
- **プロビジョニング拡張**: `CompanionSettings` に `decisionBaseUrl` / `decisionToken` 追加。既存 `PROVISION` broadcast 拡張で decision のみコード検証付き受入。トークン非ログ出力。
- **前景起動禁止**: コンパニオンからの不要な Activity 起動禁止（manifest 不変条件テスト）。
- **Actions 使用量**: 新規ワークフロー・定期実行・dispatch 追加なし（追加 0 分/月）。




## 17. 聞き取り状態表示（文字なし区別、2027-01-02 本人指摘）

本人の言葉: 「文字読まないとわかんないなダメ。そもそも小さくて読めないし。文字じゃなくて、今は聞いてないよねっていうのがわからないとダメ」

### 17.1 状態と見た目（モック相当の定義）
| 状態 | 色 | 形 | 動き | 振動 |
| --- | --- | --- | --- | --- |
| 準備中（聞いていない） | 灰色 #757575 | 細い破線リング | ゆっくり回転、光らない | なし |
| 聞き取り中（話せる） | 緑 #00E676 | 太い実線アーク（画面下部）＋発光 | 脈打つ（開き80〜230度） | 開始瞬間に40ms |
| 処理中 | 橙 | 実線アーク | 回転 | なし |

区別は色・形・動き・振動の4要素で、文字は補助に過ぎない。Gemini参考体験（下部アークが状態を示す、部分結果は中央）を踏襲し、準備中だけを意図的に「アークでない」見た目にして誤認を防ぐ。Wear OSガイドラインの glanceable（一瞥で分かる）原則に沿う。

### 17.2 更新チェック間隔
定期1時間・スロットル1時間・失敗時15分・手動起動時スロットル無視。旧版の6時間が長く感じた原因。毎時通信1回の電池消費と到達速度の釣り合いで1時間を維持する。

### 17.3 沈黙許容（2027-01-02 実機フィードバックで修正）
従来は認識サービスへのヒント（EXTRA_SPEECH_INPUT_*_SILENCE_LENGTH_MILLIS=5000）任せで、onResults で即送信していたため実機では効いていなかった。`SilencePolicy` で最後の発話活動から5秒の沈黙をこちら側で測る。認識サービスが区切っても即送信せず、聞き直して続きを拾い、5秒沈黙して初めて送信する。フィラーのみ・無音の区切りでも切らない（上限60秒）。

## 18. ウォッチ更新はスマホ経由（2027-01-03 実測で設計欠陥確定）

実測: v0.7.3 がウォッチへ到達しなかった。長押し起動の痕跡（到達報告）は入ったが wear 署名APKのダウンロードは0。ウォッチ更新チェックはウォッチ自身が api.github.com へ直接HTTPS接続する作りだったが、Bluetooth接続中はWi-Fiが切れ、Bluetoothプロキシ経由の直接通信は実際には通っていない。発話と到達報告は Data Layer（Bluetooth）でスマホ中継し Wi-Fi 不要で通っている。

### 18.1 方式比較
- **スマホ経由（採用）**: スマホが GitHub から署名済み wear APK を取得し、証明書ピン留め検証のうえ Data Layer ChannelClient でウォッチへ渡す。ウォッチは SHA-256 と証明書ピンを再検証してインストールする。Bluetooth接続中（通常状態）でも届く。発話・到達報告と同じ経路に寄る。
- 次善策（更新チェック時に Wi-Fi 明示要求）: ウォッチの電池消費と接続待ちが増え、Wi-Fi が無い場所では届かない。通常状態が Bluetooth 接続である以上、例外経路を主経路にしない。

### 18.2 経路
1. ウォッチの更新チェック（起動時・定期1時間）は直接取得せず、現在版を添えてスマホへ `/assistant/update_request` を送る。
2. スマホは到達報告（version_report）受信時にも、スロットル付きで同じ確認を行う。到達報告が来た＝Bluetooth で届く状態なので、その場で渡せる。
3. スマホは署名済み wear アセットのみ選択し、証明書ピンを検証してから、メタ情報（版・SHA-256・サイズ）を `/assistant/update_meta` で送り、APK本体を `/assistant/update_apk` チャネルで送る。
4. ウォッチは版が現在より新しいこと・サイズ・SHA-256・証明書ピンを再検証してから PackageInstaller へ渡す。確認が必要な場合はタップ1回の通知で示す（既存 UpdateInstallReceiver）。
5. 到達証明は従来どおり到達報告記録。配布・送信と到達を混同しない。

Actions 使用量: 新規ワークフロー・定期実行追加なし（追加 0 分/月）。

## 19. 中継更新の失敗観測と確認導線（2027-01-03 v0.7.5 実測）

実測: v0.7.5 はスマホからウォッチへ中継送信成功（01:25:46 `update_relay_offer result=sent`）したが両端末とも 0.7.4 のまま。本人はウォッチでインストール誘導が出て失敗したと報告。失敗理由はウォッチ内ログにしか無く背景から読めなかった。

### 19.1 特定できた欠陥と、断定できない点
- 確定: 長押しが既存 Activity への `onNewIntent`（trigger=relaunch）で届くと更新チェックがスロットルされ、中継が始まらなかった（01:19）。手動起動は launch / relaunch / manual / watch_request のいずれも強制チェックとする（`UpdatePolicy.isManualTrigger`、テスト固定）。
- 確定: ウォッチの `update_*` イベントがスマホへ転送されず、PackageInstaller の status/message が観測不能だった。
- 断定不可: インストール段階の失敗理由そのもの。手動インストール（installerPackageName=null）では `USER_ACTION_NOT_REQUIRED` が効かず確認待ち（STATUS_PENDING_USER_ACTION）になるのが前提で、誘導表示までは進んだとみられるが、その後の失敗が確認タップ後の STATUS_FAILURE_* か、確認通知自体の問題かは当時の記録では切り分けられない。次回は 19.2 で必ず分かる。
- スマホ自身の更新は service トリガーのスロットルで進まず、通知チャネル importance=NONE で確認通知が見えない可能性があった。

### 19.2 対策
1. ウォッチは `update_*` イベント（中継受信・検証・セッション・インストール結果 status/message/sessionId・許可・通知）を発生時点でスマホへ転送し、スマホは重複除去のうえ許可キーだけを自ログへ `wear_update_*` として再記録する。発話本文・秘密値は転送しない。
2. 確認待ちは、アプリが前面なら確認画面を直接開き、そうでなければ高重要度チャネルの常駐通知（タップ1回）で示す。チャネルが importance=NONE に遮断されていたら「表示した」と偽らず `channel_blocked` を記録して再試行を予約する。
3. インストール失敗は失敗時刻を記録し、失敗通知（タップで手動強制チェック＝再送）と上限付き自動再試行（連続2回まで）を持つ。失敗通知だけで終わらせない。
4. ウォッチの長押し（update_request）でスマホ自身の更新チェックも強制実行し、両端末が同じ1操作で進む。

Actions 使用量: 新規ワークフロー・定期実行追加なし（追加 0 分/月）。
