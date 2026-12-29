# Issue 276: 統合アプリ（PWA）— 最初の版

正本の Issue: centervil/my-apps#276

## 背景・目的

タスクリスト（対応待ち台帳）、今日読めるマンガへの入口、判断リスト、各種運用の状況を1つの PWA に統合し、横幅の広い端末では常時サイドバーでエージェントと会話できるようにする。アプリを渡り歩かず、必要なときに必要な形で必要な量だけ操作できるインターフェースを、既存3試作の吸収先として最初の版から実環境へ配置する。

## ユーザー要件（Issue #276 由来）

1. **デバイス分担**:
   - スマホ（Android Chrome）: 同機能・レイアウト違い。下部の畳めるチャットシート（初期は閉じる。状態ストリップは見える）。機能は削らない。
   - タブレット（Duet 3 / ChromeOS）・DeX: コンテンツ主役＋右側常時サイドバー（約 21:9 ではコンテンツ＋サイドバー、最大 640px 目安）。「見ながら話す」ができる。
2. **メイン4画面**:
   - 朝の俯瞰: 夜中の進捗（完了／失敗・停滞／承諾待ちの3分類、タップで中身）→ 今日の判断・タスク。
   - 今日読むもの: マンガ等の入口カード（リンク、読んだら消すチェック）。
   - 判断・対応待ち: チェックリスト（チェックで消える＋拾い待ち表示）。正本の台帳は書き換えない。
   - 運用状況: my-life `projects/dashboard/status.json` の items 要約。
3. **サイドバー**:
   - 上部に状態ストリップ（承諾待ち件数・夜中進捗要約）。
   - 会話欄＋入力。自作チャットと Muse 埋め込み（`https://muse.ai` iframe＋別タブリンク＋注記）を切替可能。既定は自作チャット。
4. **PWA**: インストール可能（manifest / service worker / icon）。Tailscale serve の HTTPS で配信。60秒ごと＋フォーカス復帰時に `/api/state` を再取得し、再デプロイなしでデータ更新が画面に出る。
5. **会話契約**: ウォッチアシスタント #274 と共通化する前提で、`source` によって経路を分ける `POST /api/chat` 契約を README に明記する。
6. **配置・自動更新**: OCI ホストへ初回配置できるスクリプト・手順、systemd user service、git pull＋変更時再起動の自動更新 timer、Muse VM から `waiting.json` を同期するスクリプトを含める。

## 機能要件（実装スコープ）

- `apps/unified-pwa/server.py`（Python 標準ライブラリのみ）:
  - 静的配信 `public/`、`GET /healthz`、`GET /api/state`、`POST /api/check`、`POST /api/chat`
  - 環境変数: `WAITING_JSON`、`STATUS_JSON`、`MANGA_JSON`（既定 `data/manga.json`）、`CHECKS_PATH`、`OPENCODE_BASE_URL`（既定 `http://127.0.0.1:3002`）、`PORT`（既定 `8317`）
  - 待ち受けは `127.0.0.1`。ファイル欠損・破損時は空配列＋`warnings` で画面を落とさない
- データの扱い:
  - データ正本を持たない。`WAITING_JSON` は `items[]` の `number` / `title` / `thread` のみ返し、`note` / `chat_id` 等の内部情報を返さない
  - `POST /api/check` は `CHECKS_PATH` のみ更新し、台帳・status.json・manga.json は変更しない
  - チェック状態は waiting（番号キー）と manga（id キー）で永続化
- チャット:
  - `POST /api/chat {source, text, session_id?}` → OpenCode Web API（`POST /session`、`POST /session/{id}/message`）→ `{reply, session_id}`
  - タイムアウト・接続失敗・上流エラーも JSON で返し、サーバを落とさない
- フロント:
  - 単一 `index.html` + `manifest.webmanifest` + `sw.js` + `icon.svg`
  - 4画面タブ、状態ストリップ、自作チャット／Muse 切替、スマホ下部シート
  - タップ領域 44px 以上、コントラスト、フォーカス可視、ランドマーク／タブ／ライブリージョン
- データ: `data/manga.json`（GIANT KILLING／頭文字D はマガポケ、ジャンプ＋等の公開トップ URL。個人情報なし）
- テスト: `tests/test_server.py`（unittest）で state 集約・内部情報非漏洩・overnight 導出・欠損時 warnings・check 永続化・chat 契約（urlopen モック）とエラー時 JSON を検証
- CI: `.github/workflows/unified-pwa.yml`（path filter: `apps/unified-pwa/**`、unittest 実行、既存 `ci.yml` は変更しない）
- 配置・運用: `deploy/install.sh`、`deploy/update.sh`、systemd unit/timer、`deploy/sync-waiting.sh`、`deploy/README.md`
- ドキュメント: `docs/issues/276/` の3文書と `development_logs/` の日本語ログ

## 非機能要件・制約

- 新規依存ライブラリ追加なし（Python 標準ライブラリのみ、フロントは素の HTML/CSS/JS）
- 課金なし、実名・個人情報・秘密情報をリポジトリに含めない
- 既存アプリ・既存 CI を変更しない
- UI/UX は my-environment `docs/agent-ops/ui-ux-reference-policy.md` に従い、Material 3（supporting pane）、デジタル庁デザインシステム、WCAG 2.2 を参照
- GitHub Actions は my-environment `docs/agent-ops/github-actions-policy.md` に従い、path filter で実行を限定（見積り: 1回約1分、月20回で約20分）

## 受け入れ条件（完了条件への到達）

本実装PRで満たすもの:

- [x] `apps/unified-pwa/` にサーバ・PWA フロント・マンガデータ・テスト・配置スクリプト・手順書が存在する
- [x] `python3 -m unittest discover -s tests -v` がローカルで全件成功する
- [x] `/api/state` が既存データ（waiting.json / status.json / manga.json）から4画面分を集約し、欠損時も warnings で動作継続する
- [x] チェック操作が `CHECKS_PATH` に永続化され、台帳を書き換えない
- [x] `/api/chat` が OpenCode API と往復し、エラー時も JSON を返す。#274 と共通化できる契約を README に記載する
- [x] OCI 初回配置・自動更新・waiting 同期のスクリプトと手順がある
- [x] CI ワークフローが追加され、既存 CI を変更していない

Muse が実施する検証・配置（このPRの完了条件）:

- [ ] PR の CI が成功する
- [ ] マージ後、OCI ホストで `deploy/install.sh` を実行し、`tailscale serve` 経由で HTTPS 表示できる
- [ ] Muse VM から `deploy/sync-waiting.sh` で `waiting.json` を同期し、画面に反映される
- [ ] スマホ Android Chrome／Duet 3 ChromeOS／DeX で PWA を追加して開ける
- [ ] 4画面に既存データが表示され、チェック操作・サイドバー会話・Muse 切替が動作する
- [ ] 自動更新 timer が動作し、main 更新後に再起動される

## スコープ外

- 実機での PWA インストール・実環境デプロイ・マージ（Muse 担当）
- 既存3試作の削除・吸収後の片付け
- 完全な生成UI化、プッシュ通知、ユーザー認証、複数ユーザー対応
