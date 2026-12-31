# Tasks: Issue 299 - 共通受け口の source 一般化（音声入口合流）

## 実装・自動検証（このリポジトリ）
- [x] 1. 現状確認（server.py の source 分岐、muse-queue、chat-log、テスト）と #298 設計正本の確認
- [x] 2. docs/issues/299 の requirements / design / tasks を作成
- [x] 3. テスト先行: watch/earbuds の即答・prefix・現在時刻・PWA文脈非添付のテスト追加（red確認）
- [x] 4. テスト先行: watch/earbuds の [[MUSE]] 振り分け・キュー source・画面状態非添付のテスト追加
- [x] 5. テスト先行: 失敗／タイムアウトのフォールバック・投げ込み失敗の記録・理由返却のテスト追加
- [x] 6. テスト先行: 入口別タイムアウト予算（合計予算、PWA不変）のテスト追加
- [x] 7. テスト先行: [[EDIT]] 音声無効、watch-assistant alias 正規化のテスト追加
- [x] 8. テスト先行: 応答取得 GET /api/muse-queue/item、既読 POST /api/muse-queue/ack、既存契約互換のテスト追加
- [x] 9. テスト先行: chat-log source、PWA履歴分離、サーバーログ（source/result/elapsed_ms、本文非複製）のテスト追加
- [x] 10. 実装: source 正規化・入口別 prefix・全 source 共通フロー・入口別中継文・EDIT制限
- [x] 11. 実装: 入口別タイムアウト予算（合計予算）とフォールバック
- [x] 12. 実装: queue source/acked 記録、応答取得・既読 API、返答の chat-log source
- [x] 13. 実装: 投げ込み失敗の記録・理由返却、chat-log/agent-events 記録、サーバーログ
- [x] 14. PWA 退行確認（既存テスト全件、履歴分離、画面状態添付、予算・prefix 不変）
- [x] 15. deploy/README.md の共通チャット契約・応答取得・記録・予算を更新
- [x] 16. 日本語開発ログ development_logs/2026-12-31-issue-299-session-1.md を作成
- [x] 17. ローカルテスト全件成功、コミット・PR 作成（Actions 見積り・検証済み／未検証を明記）

## 検証・運用（Muse / 親）
- [ ] 18. PR の CI（Unified PWA workflow）成功確認
- [ ] 19. 検証クライアント／コンパニオンから source=watch/earbuds で即答・振り分け・応答取得・既読の疎通確認
- [ ] 20. PWA 実画面での退行なし確認
- [ ] 21. マージ・OCI 本番反映・実機確認（署名鍵・実機デプロイは別設計の確定待ち）
