# Tasks: Issue 298 - watch-assistant 自動更新

## 実装・自動検証（このリポジトリ）
- [x] 1. 現状確認（wear/phone の更新経路、manifest、versionCode ワークフロー、既存タグ）
- [x] 2. core 資産選択ポリシーのテストを先に追加（signed のみ・相手側除外・命名ゆれ・タグ不一致・draft/prerelease・署名済み無し）
- [x] 3. core `UpdateAssetSelector` 実装と更新間隔 6h 化、`UpdateManager` の選択ロジック置換
- [x] 4. core `CertificatePin` とテストを追加（正規化・一致判定）、APK ダウンロード後の照合を wear/phone に追加
- [x] 5. core プロビジョニング判定のテストを先に追加し、`ProvisioningPolicy` を実装
- [x] 6. wear 自動更新: 許可あり時の自動 DL/インストール、API 31+/34+ パラメータ、許可無しの初回のみ通知＋設定誘導、常時ログ
- [x] 7. phone companion 自動更新: `UpdateManager` / `UpdateInstallReceiver` / `EventLogger`、manifest 権限・receiver、最小の更新状態表示
- [x] 8. phone 常駐サービス起動時チェック（6h スロットル）を採用し実装
- [x] 9. phone 初回プロビジョニング: ワンタイムコード logcat、exported receiver、EventLogger 秘匿キー除外
- [x] 10. workflow の versionCode 単調性ガード追加（範囲・先頭ゼロ・上限）と design.md への根拠記載
- [x] 11. core テスト実行（Gradle `:core:test`）、wear/phone コンパイル確認、manifest XML 構文確認
- [x] 12. README / docs/issues/298 / 開発ログ更新、コミット・PR 作成（Actions 見積り・検証済み／未検証を明記）
- [x] 13. CI 成功確認（PR #303: Build and Test / Test and debug build / dex-launcher tests 全 pass）

## 検証・運用（Muse / 親）
- [ ] 14. 実機で署名済み Release を使い、許可済み端末での自動ダウンロード・インストールを確認
- [ ] 15. 許可未付与端末で初回のみ通知＋設定誘導が出ること、許可後の通常経路復帰を確認
- [ ] 16. phone companion の自動更新と設定保持、常駐サービス起動時チェックを確認
- [ ] 17. release 版 phone へのワンタイムコード broadcast プロビジョニングを確認
- [ ] 18. 署名不一致 APK が拒否されログに残ることを確認

## 追加: ウォッチUI改善（v0.3.0）
- [x] 19. 現状実測（Views MainActivity、3つの四角Button、partialView、TimerLauncher SKIP_UI、versionCode環境変数）と design.md 記録
- [x] 20. core UI 純粋ロジックのテストを先に追加（ArcStateMapper / TimerCountdown / WearUiPolicy / ソース不変条件）し red 確認
- [x] 21. core `WearUi.kt`（状態→弧モード、残り時間計算、タップ領域・弧ジオメトリ定数）を実装
- [x] 22. wear `ArcView`（聞き取り中=伸縮・明滅、処理中=回転、待機/結果/エラー=静止弱表示、pause/detach/destroy で停止）を実装
- [x] 23. wear `PillButton`（ピル/丸形状、48dp以上、Ripple）と `TimerRingView`（リング＋残り時間＋秒数）を実装
- [x] 24. MainActivity を最小表示へ再構成（時刻・アイコン・一文・部分結果中央即時表示、ログ/更新ボタン常設廃止、ログ取得経路維持）
- [x] 25. タイマー実行後に表示専用カウントダウン画面へ遷移（実行を先、表示は後。閉じる/もう一度、fallback完了画面）
- [x] 26. debug限定の状態固定注入（DebugUtterance.applyUiDirective）を追加し release は no-op のまま維持
- [x] 27. README / docs/issues/298 / 日本語開発ログ更新
- [x] 28. core テスト、wear コンパイル確認、Actions 使用量見積り（追加0分/月）を確認
- [ ] 29. CI 成功確認と PR 作成（Muse がマージ・タグ・署名・Release・実機/エミュレータ検証）
- [ ] 30. エミュレータで聞き取り中・部分結果・処理中・結果・エラー・タイマー画面の見た目と遷移を確認
- [x] 31. watch5 454x454 でタイマー画面ボタンが1行・全文表示されるよう、PillButton 文字14sp/左右余白8dp、リング96dp、ボタン高48dp・間隔6dpへ調整し、収まりテストを追加

## 追加: コンパニオンハブ＋スマホ側入口（v0.4.0）
- [x] 32. docs/issues/298 に v0.4.0 設計（/api/chat、queue永続化、ポーリング、ack、outbox、音声フォーカス、Android制約、debug注入）を記載
- [x] 33. core テスト先行追加（応答判定・ポーリング間隔/期限・queue codec/遷移・ack再試行・outbox・音声経路・分割・watchタイムアウト・不変条件）
- [x] 34. core `CompanionHub.kt` 実装と `AssistantProtocol`/`AssistantResponse` 更新
- [x] 35. phone HTTP クライアントを `/api/chat` 契約へ置換、即答/投げ込み/失敗の応答とログ
- [x] 36. phone queue/outbox 永続化、CompanionHubService（FGS・段階ポーリング・ack再試行）、起動/再起動復帰
- [x] 37. phone 返答配達（イヤホン判定、一時フォーカス、TTS分割、停止アクション、通知、未接続時ウォッチ送信）
- [x] 38. phone VoiceInteractionService / ASSIST 入口（即聞き取り・部分結果・ローカル定型・earbuds送信）
- [x] 39. wear 応答の dispatched 処理、タイムアウト7秒化、queue返答受信（振動+表示）
- [x] 40. debug 専用モックサーバー・注入 receiver・release 分離、backend テスト
- [x] 41. README / docs / 日本語開発ログ更新、core/backend テスト・コンパイル・DEX検査、PR 作成

## 追加: 更新スロットル／定期チェック／プレースホルダー／プロビジョニング配送（v0.4.1）
- [x] 42. core `UpdatePolicy` 再設計（成功6時間／失敗15分再試行、キー分離、時刻異常・同時実行ガード）とテスト
- [x] 43. WorkManager 定期チェック（phone/wear、CONNECTED制約、retry/backoff、冪等enqueue）と依存追加理由の design 記載
- [x] 44. ウォッチ `onNewIntent` での更新チェック＋定期 enqueue
- [x] 45. プレースホルダーURL拒否・未設定表示・プレースホルダー保存状態からのプロビジョニング受け付けとテスト
- [x] 46. プロビジョニング broadcast 受信ログ・category DEFAULT・サービス開始時 ensureCode・マニフェストテスト
- [x] 47. core テスト、phone/wear debug/release コンパイル確認（手動 kotlinc）、design/tasks 更新
- [ ] 48. CI 成功確認と PR マージ・タグ・署名・配布（Muse / 親）
- [ ] 49. 実機で自動更新到達とプロビジョニング配送（explicit または -p 指定）を確認（Muse / 親）

## 追加: ASSIST 再長押し不発修正（v0.4.2）
- [x] 50. core `AssistSessionPolicy` のテスト（`AssistSessionPolicyTest` / `AssistSessionInvariantTest`）を先行作成し red 確認
- [x] 51. core `AssistSessionPolicy.kt` と `AssistantEvents`（`assist_session_show` / `assist_launch` / `assist_launch_failed`）を実装
- [x] 52. wear `VoiceServices.kt` と phone `PhoneAssistServices.kt` / `AssistActivity.kt` を `onShow()` 起動・`setUiEnabled(false)`・`finish()`・構造化ログ対応へ修正
- [x] 53. `docs/issues/298/`（`setting_home_key_long_press` 訂正記録含む）と日本語開発ログを更新、core/backend テスト・`kotlinc` コンパイル確認
- [ ] 54. CI 合格確認・マージ・タグ `watch-assistant-v0.4.2`・署名・配布・実機2周検証（Muse / 親）

## 追加: ローカル定型拡大・返答非表示・高速モデル意図判定（v0.5.0）
- [x] 55. core `CommandRouter` 拡張（ストップウォッチ、時刻、日付、電池、タイマー/アラーム言い回し拡張、画面ライト）と JVM 単体テスト固定
- [x] 56. wear/phone ストップウォッチ状態管理・計算ロジック（`StopwatchState`, `StopwatchRecovery`）と永続化
- [x] 57. ウォッチ返答表示の停止（バックエンド応答・キュー配送のウォッチ表示/TTSなし化、ログ記録のみ、受け付け振動維持）
- [x] 58. サーバー側（`unified-pwa/server.py` `/api/chat`）の意図判定・JSONアクション生成とテスト固定（watch/earbuds、遅延予算内）
- [x] 59. 聞き取り準備中表示（`PREPARING` 状態・アークアニメーション・`onReadyForSpeech` で `LISTENING` 遷移）
- [x] 60. Samsung 純正時計アプリ連携（タイマー/アラームは `EXTRA_SKIP_UI=false` 遷移、ストップウォッチ起動優先、自前フォールバック）
- [x] 61. 無言5秒許容・部分結果蓄積/継ぎ足し（`UtteranceAccumulator`）・フィラーのみ拒否（`FillerFilter`）
- [x] 62. docs/issues/298/ requirements.md, design.md, tasks.md, README.md, 日本語開発ログ更新
- [x] 63. 全単体テスト・ビルドの確認、PR 作成（Actions 見積り明記）

## 追加: 自動更新が端末に届かない問題の恒久対策（v0.7.1）
- [x] 64. 原因確定: v0.4.1 は定期ジョブ登録が MainActivity 起動時と BOOT_COMPLETED のみで、手動
  インストール後に開かれず再起動も無かったため一度も登録されなかった（wear は BOOT レシーバ自体なし）。
  通知は POST_NOTIFICATIONS 未要求で出ず、インストール確認は背景 startActivity 依存だった
- [x] 65. phone / wear: Application.onCreate で定期ジョブ登録、MY_PACKAGE_REPLACED レシーバ
  （再登録＋即時チェック＋到達報告）、wear BOOT_COMPLETED レシーバ追加
- [x] 66. phone / wear MainActivity 起動時に POST_NOTIFICATIONS 要求。STATUS_PENDING_USER_ACTION は
  タップで確認画面を開く通知に変更（背景起動廃止）。権限待ち・失敗も通知、通知不可はログ明記
- [x] 67. 到達証明: 更新チェック時・更新直後に端末種別と現在バージョンをバックエンドへ報告
  （wear は Data Layer 経由で phone 中継）。unified-pwa に POST/GET /api/watch-assistant/version
  を追加し端末ごとの最新バージョンを保持
- [x] 68. core テスト（VersionReport / 通知判定 / manifest 不変条件）とサーバーテスト追加
- [ ] 69. CI・qa/review 合格後マージ、タグ watch-assistant-v0.7.1、OCI 署名、Release 配布
- [ ] 70. 本人がコンパニオンを一度開いた後、到達証明（GET /api/watch-assistant/version）で
  phone / wear のバージョン到達を確認
- [x] 71. QAブロッカーB1対応: wear MainActivity の起動経路でも POST_NOTIFICATIONS を要求
  （RECORD_AUDIO と同時にまとめて要求して requestPermissions の二重発行を回避）。
  ManifestConfigTest で phone / wear 双方の manifest・MainActivity・起動経路を検証
