# Tasks: Issue 276

## 実装・自動検証（このリポジトリで完了）

- [x] 1. ブランチ `feat/276-unified-pwa` を作成し、`docs/issues/276/` の3文書を作成する
- [x] 2. `apps/unified-pwa/server.py`（stdlib `http.server`）を実装する
  - [x] 静的配信 `public/`、`/healthz`、`/api/state`、`/api/check`、`/api/chat`
  - [x] 環境変数（`WAITING_JSON` / `STATUS_JSON` / `MANGA_JSON` / `CHECKS_PATH` / `OPENCODE_BASE_URL` / `PORT`）
  - [x] waiting 内部情報の非公開、overnight 導出（done 直近/stuck/decision_needed）、欠損時 warnings
  - [x] checks 永続化（台帳不変、原子的書き込み）、chat の OpenCode 往復とエラー時 JSON
- [x] 3. `apps/unified-pwa/data/manga.json` を作成する（公開 URL・個人情報なし）
- [x] 4. `apps/unified-pwa/tests/test_server.py`（unittest）を作成する
- [x] 5. `apps/unified-pwa/public/` を実装する（単一 index.html + manifest + sw.js + icon.svg）
  - [x] メイン4画面タブ（朝の俯瞰／今日読むもの／判断・対応待ち／運用状況）
  - [x] デスクトップ右常時サイドバー＋状態ストリップ、スマホ下部畳めるチャットシート
  - [x] 自作チャット／Muse 埋め込み切替（iframe＋注記＋別タブリンク）
  - [x] 60秒ポーリング＋フォーカス復帰再取得、チェック楽観更新
  - [x] WCAG 2.2（44px タップ・コントラスト・フォーカス可視・セマンティクス）
- [x] 6. `apps/unified-pwa/deploy/` を作成する
  - [x] `install.sh`（clone/配置、env、systemd user service 有効化、tailscale serve）
  - [x] `update.sh`＋systemd timer（git pull、変更時のみ再起動）
  - [x] `sync-waiting.sh`（Muse VM → OCI、JSON検証・原子置換）
  - [x] `systemd/unified-pwa.service`、`unified-pwa-update.service`、`unified-pwa-update.timer`
  - [x] `deploy/README.md`（PWA追加手順、URL、運用、#274共通契約、既知の制約、UI/UX参照）
- [x] 7. `.github/workflows/unified-pwa.yml` を追加する（path filter、unittest、既存 CI 不変）
- [x] 8. ローカル検証
  - [x] `python3 -m unittest discover -s tests -v` → 9 tests OK
  - [x] `python3 -m py_compile server.py tests/test_server.py`
  - [x] `bash -n deploy/install.sh deploy/update.sh deploy/sync-waiting.sh`
  - [x] `node --check`（index.html インライン JS）
  - [x] 実データ（ローカル waiting.json / status.json）で起動し `/healthz`・`/api/state`・静的配信を確認
    - waiting 30件・overnight done 5/failed 1/approval 8・ops 127件・manga 4件・warnings なし
    - waiting の内部情報（`chat_id` / `checked_through_seq` / `source_seq`）が応答に含まれないこと
- [x] 9. `development_logs/2026-12-29-issue-276-session-1.md` を作成する
- [x] 10. コミット・プッシュ・PR 作成（PR本文に完了条件対応・UI/UX参照・Actions見積り・配置手順）

## マージ後・実環境（Muse / 本人が実施）

- [ ] 11. PR の CI（unified-pwa workflow）成功を確認し、レビューのうえ main へマージする
- [ ] 12. OCI ホストで `bash apps/unified-pwa/deploy/install.sh` を実行する
- [ ] 13. `tailscale serve --bg --https=3005 http://127.0.0.1:8317` と `https://<oci-host>:3005/` の疎通を確認する
- [ ] 14. Muse VM から `OCI_HOST=<oci-host> deploy/sync-waiting.sh` で waiting.json を同期し、画面反映を確認する
- [ ] 15. スマホ Android Chrome で PWA を追加し、4画面・チェック・下部チャットシート・Muse切替を実機確認する
- [ ] 16. Duet 3 ChromeOS で PWA を追加し、右常時サイドバー＋コンテンツ表示を実機確認する
- [ ] 17. DeX で PWA を追加し、ウィンドウ幅によるレイアウト切替と会話を実機確認する
- [ ] 18. サイドバーから修正指示を送り、OpenCode 経由で返答が返り、変更が反映される経路を確認する
- [ ] 19. 自動更新 timer（15分ごと）と main 更新後のサービス再起動を確認する
- [ ] 20. 実機での気づき・修正指示を Issue #276 に記録する
