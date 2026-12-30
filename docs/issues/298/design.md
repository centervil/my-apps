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
