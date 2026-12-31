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
