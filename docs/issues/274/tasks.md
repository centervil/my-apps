# Tasks: Issue 274

## 実装・自動検証（このリポジトリで完了）
- [x] 1. 作業ブランチ `feat/274-watch-assistant-prototype` と worktree を用意する
- [x] 2. `apps/tools/watch-assistant/` に Gradle マルチモジュール構成（`:core`, `:wear`, `:phone`）を作成する
- [x] 3. `core` に時間解析・コマンドルーティング・プロトコル・更新判定・URL 正規化を実装し、JUnit テストを追加する
- [x] 4. `wear` に MainActivity（権限フロー、SpeechRecognizer、部分結果、ルーティング、TTS＋振動、遅延ログ）を実装する
- [x] 5. `wear` にタイマー／アラーム起動・フォールバックタイマー、アシスタントロール用サービス、タイル、コンプリケーション、ログ画面を実装する
- [x] 6. `wear` に Data Layer 送受信、更新確認（24時間間隔）・APK ダウンロード・PackageInstaller インストールを実装する
- [x] 7. `phone` に設定画面、HTTP バックエンドクライアント、Data Layer リスナーサービスを実装する
- [x] 8. `backend` に Python 標準ライブラリのみの echo サーバと unittest を実装する
- [x] 9. `.github/workflows/watch-assistant.yml`（PR/main のテスト＋debug APK、タグの署名付き release）を作成する
- [x] 10. ローカル自動検証:
  - [x] `gradle :core:test` 成功
  - [x] `python3 -m unittest -v`（backend）5テスト成功
  - [x] kotlinc 2.0.21 + android.jar API 34 + 依存クラスで core / wear / phone のコンパイル成功
  - [x] マニフェスト・リソース XML の構文チェック成功
- [x] 11. README（ビルド、初回配置、バックエンド起動、リリース、更新、ログ、トラブルシュート）を作成する
- [x] 12. `docs/issues/274/` の requirements / design / tasks と開発ログを作成する
- [x] 13. コミット・プッシュ・PR 作成（PR本文に検証済み範囲／未検証範囲／Actions 使用量見積りを記載）

## 実機検証（Muse / 本人が実施）
- [ ] 14. 初回配置: Releases の署名済み APK を ADB で phone / wear にインストールする
- [ ] 15. phone にバックエンド URL・トークンを設定し、Tailscale 経由で `/health` と echo 送信を確認する
- [ ] 16. ウォッチでアシスタントロールを設定し、長押しで自作アシスタントが出るか確認する（出ない場合はダブル押し／タイル／コンプリケーションで代替確認）
- [ ] 17. 「3分タイマー」で即時起動→聞き取り→Samsung 時計アプリのタイマーが鳴ることを確認する
- [ ] 18. 「7時にアラーム」でアラーム設定を確認する
- [ ] 19. 定型以外の発話で echo サーバの返答がウォッチで読み上げられることを確認する
- [ ] 20. ログ画面で遅延計測値（起動→聞き取り開始、発話終了→認識確定、確定→タイマー設定、バックエンド往復）を取得し、Gemini / Muse と比較記録する
- [ ] 21. 新バージョンをタグ付けしてリリースし、ウォッチの更新検知→ダウンロード→確認タップで更新できることを確認する（`REQUEST_INSTALL_PACKAGES` 許可を含む）
- [ ] 22. 実機結果を Issue #274 に記録する
