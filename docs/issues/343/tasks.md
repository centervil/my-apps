# Tasks: Issue #343 - my-apps #343（親 #298）三段構成 第1・2段＋遅延判定接続 v0.6.0

- [ ] 1. コアロジック拡張：ルール判定の言い換え・揺れ網羅と単体テスト追加
- [ ] 2. 小型分類器の実装：純粋 Kotlin による文字 n-gram + ロジスティック回帰級分類器、同梱重み、生成スクリプト、閾値 0.80 テスト追加
- [ ] 3. 判定サービス実契約対応＆モック判定サーバの実装と unittest 追加
- [ ] 4. 判定待ちキュー・バックオフ再試行・10分期限超過通知・時間敏感操作の発話時刻補正の実装とテスト
- [ ] 5. tailnet 一時オン Tasker 連携 broadcast（TAILNET_ON_REQUEST / TAILNET_RESTORE_REQUEST）の実装とテスト
- [ ] 6. CompanionSettings / PROVISION broadcast 拡張（decisionBaseUrl / decisionToken）とプロビジョニングテスト拡張
- [ ] 7. Manifest 不変条件テスト（前景起動禁止・Activity不起動確認）の拡張と確認
- [ ] 8. docs/issues/298/design.md への第16章（#343 要約）追記と開発ログ作成
- [ ] 9. ビルド・テスト全実行、CI 合格確認、作業ブランチでの PR 作成
