# Design: Issue 276 - 統合アプリ（PWA）最初の版

## 1. 全体アーキテクチャ

```text
[スマホ Chrome / Duet 3 / DeX PWA]
  public/index.html (4タブ + 状態ストリップ + サイドバー/下部シート)
    │ GET /api/state (60秒 + focus/visibilitychange)
    │ POST /api/check {kind, id, checked}
    │ POST /api/chat {source, text, session_id?}
    ▼
[server.py : 127.0.0.1:8317 (Python stdlib ThreadingHTTPServer)]
    ├─ 静的配信: public/ (index.html, manifest.webmanifest, sw.js, icon.svg)
    ├─ WAITING_JSON  ── items[].number/title/thread のみ公開（内部情報は返さない）
    ├─ STATUS_JSON   ── items[] から done直近 / stuck / decision_needed / ops要約
    ├─ MANGA_JSON    ── items[] + checks.manga
    ├─ CHECKS_PATH   ── waiting/manga のチェック状態を原子的に保存
    └─ OPENCODE_BASE_URL ── POST /session → POST /session/{id}/message
                              │
                              ▼
                       [OpenCode Web API : 127.0.0.1:3002]
    ▲
    │ 外部公開なし（127.0.0.1 バインド）
[tailscale serve --https=3005 http://127.0.0.1:8317] ── tailnet 内の端末のみ
```

データの正本は既存ファイル（台帳・my-life status.json・manga.json）に置き、サーバは集約とチェック状態の別保存のみを担当する。サーバ・PWA・部署スクリプトは追加依存なし（Python 標準ライブラリ＋素の HTML/CSS/JS）。

## 2. サーバ設計（`apps/unified-pwa/server.py`）

### 2.1 設定

`load_config()` が環境変数から `Config` を構築する。

| 環境変数 | 既定 | 備考 |
| --- | --- | --- |
| `WAITING_JSON` | `data/waiting.json` | 対応待ち台帳 |
| `STATUS_JSON` | `data/status.json` | my-life ダッシュボード status |
| `MANGA_JSON` | `data/manga.json` | マンガ入口カード |
| `CHECKS_PATH` | `data/checks.json` | チェック状態 |
| `OPENCODE_BASE_URL` | `http://127.0.0.1:3002` | 末尾スラッシュ除去 |
| `OPENCODE_TIMEOUT` | `120` | 秒。不正値は既定に戻す |
| `PORT` | `8317` | 不正値は既定に戻す |
| `HOST` | `127.0.0.1` | 外部公開しない |

### 2.2 API

#### `GET /healthz`
`{"ok": true, "service": "unified-pwa", "time": ISO8601}`

#### `GET /api/state`
レスポンス全体:

```json
{
  "generated_at": "ISO8601",
  "waiting": [{"number": 20, "title": "...", "thread": "...", "checked": false}],
  "overnight": {
    "done": [{"id": "...", "title": "...", "status": "done", "next_action": "...", "completed_at": "..."}],
    "failed": [{"id": "...", "title": "...", "status": "stuck", "next_action": "..."}],
    "approval": [{"id": "...", "title": "...", "status": "decision_needed", "next_action": "...", "due": "..."}]
  },
  "ops": [{"id": "...", "title": "...", "kind": "...", "status": "...", "status_label": "...", "next_action": "...", "due": "...", "updated_at": "..."}],
  "manga": [{"id": "...", "title": "...", "url": "https://...", "note": "...", "checked": false}],
  "counts": {"waiting": 0, "approval": 0},
  "warnings": []
}
```

導出規則:

- **waiting**: `items[]` から `number` / `title` / `thread` のみ取り出す。`note` / `chat_id` / `source_seq` / `checked_through_seq` 等は一切返さない。`checked` は `CHECKS_PATH` の `waiting[str(number)]` から付与。
- **overnight.done**: `status == "done"` を `completed_at`（無ければ `updated_at`）降順で並べ、直近 `OVERNIGHT_DONE_LIMIT = 5` 件。
- **overnight.failed**: `status == "stuck"` の全件。
- **overnight.approval**: `status == "decision_needed"` の全件。
- **ops**: `status.json` の全 items を要約（`next_action` は文字列またはオブジェクトの `what` を文字列化）。
- **manga**: `id` 必須。`url` は `http://` / `https://` のみ許可（それ以外は空文字）。`checked` は `CHECKS_PATH` の `manga[id]`。
- **counts.waiting**: 未チェックの waiting 件数。**counts.approval**: `overnight.approval` 件数。
- **warnings**: ファイル欠損・JSON 破損・`items` 配列欠落を日本語で列挙。ファイルが無い/壊れていても空配列で応答し、画面は落ちない。`checks.json` の不在は正常（初回配置）として警告しない。

#### `POST /api/check`
リクエスト: `{"kind": "waiting" | "manga", "id": <number|string>, "checked": <bool>}`

- 検証失敗は 400 JSON。
- `threading.Lock` 下で `load_checks()` → 更新 → `save_checks()`（同一ディレクトリの一時ファイル＋`os.replace` で原子的書き込み）。
- レスポンス: `{"ok": true, "kind": "...", "id": ..., "checked": ...}`。
- 台帳・status.json・manga.json は一切書き換えない。保存失敗は 500 JSON。

#### `POST /api/chat`（#274 共通契約）
リクエスト: `{"source": "unified-pwa" | "watch-assistant", "text": "...", "session_id": "任意"}`

処理:

1. `source` に応じた文脈プレフィクスを選択（未知の source は 400）。現時点ではどちらも OpenCode へ送るが、`source` をルーティングキーにすることで将来別バックエンドへ分岐可能。
2. `session_id` が無ければ `POST {base}/session` に `{"title": "<source> chat"}` を送り、応答の `id` を取得。
3. `POST {base}/session/{id}/message` に `{"parts": [{"type": "text", "text": prefix + text}]}` を送信。
4. 応答の `parts[]` のうち type=text の `text` を連結（無ければ `reply`/`text`/`content` 文字列）して `reply` とする。
5. 成功: `{"reply": "...", "session_id": "..."}`（200）。
6. 失敗は例外を握りつぶさず JSON で返す:
   - 入力不正: 400 `{"ok": false, "error": "..."}`
   - 接続不可・HTTP エラー・応答不正: 502 `{"ok": false, "error": "...", "session_id": "既知なら"}`
   - タイムアウト: 504 同上
   - `urlopen` はモジュール属性として保持し、テストでモック可能にする。

### 2.3 静的配信とセキュリティ

- `public/` 配下のみ配信。`Path.resolve()` 後に `public_dir` の配下であることを検証（パストラバーサル拒否）。
- `index.html` / `sw.js` / `manifest.webmanifest` は `Cache-Control: no-cache`、その他は短時間キャッシュ。
- すべての JSON レスポンスに `Cache-Control: no-store`、`X-Content-Type-Options: nosniff`。
- ハンドラ全体を try/except で包み、想定外例外でも 500 JSON を返してプロセスを落とさない。
- 秘密情報・実ホスト名はコード/ドキュメントにハードコードしない。

## 3. フロントエンド設計（`public/`）

### 3.1 レイアウト

- **デスクトップ（横幅 900px 以上）**: CSS Grid `minmax(0, 1fr) clamp(360px, 33vw, 640px)`。
  - 左: メインコンテンツ（最大 1400px、4タブ）。
  - 右: sticky な supporting pane（会話サイドバー、常時表示）。上部に状態ストリップ。
- **スマホ（900px 未満）**: 1カラム。サイドバーは `position: fixed; bottom: 0` の下部シート。
  - 初期状態は閉じ（`.sheet-open` なし）、状態ストリップと開閉ボタンだけが見える。
  - 開閉ボタンで会話・Muse 切替を表示。`aria-expanded` / `aria-controls` を同期。
- メイン4画面は `role="tablist"` / `role="tab"` / `role="tabpanel"`。左右キー・Home/End でタブ移動。
  - 朝の俯瞰: 夜中の進捗3分類（`<details>` でタップ展開、次の一手・期限・状態）→ 今日の判断・タスク（承諾待ち＋未対応件数、判断タブへのボタン）。
  - 今日読むもの: マンガカード（リンクは別タブ＋`rel="noopener noreferrer"`、読んだチェックで「読んだもの」へ移動）。
  - 判断・対応待ち: チェックリスト。チェックで「拾い待ち（チェック済み）」へ移動、解除で戻る。
  - 運用状況: 状態サマリ＋絞り込み（すべて／要対応／進行中／完了）付き一覧。
- 状態ストリップ: 承諾待ち件数・夜中（完了/失敗件数）・未対応件数。
- サイドバー: 自作チャット（`POST /api/chat`、`sessionStorage` に `session_id` 保持、送信中表示、エラーはバブル表示）と Muse 埋め込み（`iframe https://muse.ai`＋注記＋別タブリンク）を `aria-pressed` で切替。既定は自作。

### 3.2 データ更新と描画

- 初回読み込み時に `GET /api/state`。
- `setInterval(fetchState, 60000)`、`visibilitychange`（表示復帰）、`window.focus` で再取得。
- 取得失敗時は既存表示を保持しつつエラーバナーを表示（次回再試行）。
- チェック操作は楽観更新→`POST /api/check`、失敗時は元に戻してエラーバナー。
- 描画は DOM API の `textContent` のみで構築し（HTML 文字列連結なし）、外部データ由来の XSS を避ける。
- 状態ストリップの件数はローカルのチェック状態から再計算し、楽観更新と整合させる。

### 3.3 PWA

- `manifest.webmanifest`: 名前・テーマ色・standalone・`/icon.svg`（any maskable）。
- `sw.js`: app shell をキャッシュ。ナビゲーションは network-first（更新を即反映）＋キャッシュフォールバック、静的資産はキャッシュ優先＋背景更新、`/api/*` と `/healthz` はキャッシュ対象外。`CACHE_NAME` で世代管理。
- `index.html` に `serviceWorker.register('/sw.js')` を追加。

### 3.4 アクセシビリティ・UI/UX 参照

- 参照: Material Design 3 supporting pane（広い画面の右常時ペイン＋狭い画面の下部シート）、デジタル庁デザインシステム（色・一覧・判断画面のトークン/部品方針）、WCAG 2.2。
- 実装: タップ領域 44px 以上（ボタン・タブ・チェック行・リンク）、明確なコントラスト（本文 `#1a1b1f` / 背景 `#fdfbff`、プライマリ `#0b57d0`）、`:focus-visible` 3px アウトライン、スキップリンク、`aria-live` / `role="status"` / `role="alert"`、`prefers-reduced-motion` 対応。

## 4. データ（`data/manga.json`）

`{"items": [{"id", "title", "url", "note"}]}`。初期版は GIANT KILLING／頭文字D（マガポケ）＋ジャンプ＋／サンデーうぇぶりの公開トップ URL。個人情報なし。作品個別 URL が必要になればこのファイルを更新する（サーバ再起動不要）。

## 5. 配置・運用設計（`deploy/`）

- `install.sh`:
  - `~/workspace/my-apps` を clone（既存 main なら `--ff-only` 更新）。
  - `~/workspace/unified-pwa-data/`、`~/.config/unified-pwa/env` を作成（`chmod 600`、絶対パス）。
  - systemd user unit 3ファイルを配置し、`unified-pwa.service` と `unified-pwa-update.timer` を `enable --now`。
  - `loginctl enable-linger` を試行、`/healthz` を待機確認。
  - `tailscale serve --bg --https=3005 http://127.0.0.1:8317` を実行。失敗時は必要コマンドを表示。
- `systemd/unified-pwa.service`: `EnvironmentFile=%h/.config/unified-pwa/env`、`ExecStart=/usr/bin/env python3 .../server.py`、`Restart=on-failure`。
- `update.sh` + `unified-pwa-update.service` + `.timer`:
  - timer は 15分ごと（`OnCalendar=*:0/15`, `RandomizedDelaySec=60`, `Persistent=true`）。
  - 作業ツリー dirty ならスキップ（エラー終了）。main でなければエラー。変更が無ければ何もしない。
  - `git pull --ff-only origin main` 後に HEAD が変わった場合のみ `systemctl --user restart unified-pwa.service`。
- `sync-waiting.sh`（Muse VM で実行）:
  - 送信前に JSON 検証＋`items` 配列確認。
  - `ssh mkdir` → `scp` で一時ファイル → `ssh mv` の原子置換。サーバ再起動不要。
  - `OCI_HOST`（または引数）、`SOURCE`、`REMOTE_PATH`、`SSH_OPTS` を環境変数で指定可能。
- `deploy/README.md`: 環境変数、初回配置、自動更新、同期、Android Chrome / Duet 3 / DeX の PWA 追加手順、#274 共通契約、既知の制約、UI/UX 参照、テスト方法。

## 6. テスト・CI

- `tests/test_server.py`（unittest、モック/一時ファイル、HTTP 統合テスト）:
  - healthz
  - state 集約・waiting 内部情報非漏洩・overnight 導出（done 直近・stuck・decision_needed）・manga の URL 検証・counts
  - done の件数上限と並び順
  - 欠損/破損ファイルで warnings＋空配列
  - check 永続化・state 反映・台帳不変・不正入力 400
  - chat の session 作成→message 送信（プレフィクス付与）、session 再利用、source ルーティング、URL エラー/タイムアウト/HTTP エラー/入力不正の JSON 応答
- ローカル検証: `python3 -m unittest discover -s tests -v`、`py_compile`、`bash -n`、`node --check`（インライン JS）、実データを用いたローカル起動での `/api/state` / 静的配信確認。
- CI: `.github/workflows/unified-pwa.yml`。`pull_request` / `push(main)` の path filter を `apps/unified-pwa/**` と workflow 自身に限定。`python3 -m unittest discover -s tests -v`。実行時間見積り: 1回約1分、月20回で約20分（無料枠2,000分/月の約1%）。
- 既存 `ci.yml` その他ワークフローは変更しない。

## 7. 既知の制約・将来拡張

- アプリ層認証なし。127.0.0.1 バインド＋tailscale serve が境界。
- OpenCode が同じホストで動いていない場合、チャットは 502/504 JSON を返す（画面は落ちない）。
- Muse 埋め込みは `muse.ai` 側の iframe 制約・ログインに依存し得るため、別タブリンクを常設。
- waiting.json の同期は Muse VM 側の定期実行（cron 等）に委ねる。本PRでは手順スクリプトのみ提供。
- 実機検証・実環境配置・マージは Muse が実施する。
