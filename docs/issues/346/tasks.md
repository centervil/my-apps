# Tasks: Issue #346 分類器改善ループ v0.7.0

- [x] 1. 正規化不一致の修正とテスト（Kotlin / Python）
- [x] 2. スマホコンパニオン側の監査記録キューとバックエンドバッチ送信の実装・テスト
- [x] 3. Unified PWA サーバーの `POST /api/classifier-audit/records` 受け口の実装・テスト
- [x] 4. 監査・再学習パイプライン (`improvement_loop.py`) の実装と `--synthetic-demo` テスト
- [x] 5. バージョン v0.7.0（versionCode 700）設定とビルド・テスト検証
- [x] 6. ドキュメントの整備とPR作成
- [x] 7. 起動条件を件数駆動へ変更（未処理20件以上でhook起動、採用不足分は持ち越し＋不足分押し出し、19件/20件境界テスト）
