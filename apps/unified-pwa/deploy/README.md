# 統合アプリ（PWA）運用・配置ガイド

Issue #276 の統合 PWA（`apps/unified-pwa/`）を OCI ホストへ初回配置し、自動更新・PWA 追加・データ同期を行うための手順です。
個人情報・実ホスト名・トークンはこのファイルには記載しません。

## 構成

```text
apps/unified-pwa/
├── server.py                  Python 標準ライブラリのみの HTTP サーバ（127.0.0.1:8317）
├── public/                    単一 index.html + manifest + sw.js + icon.svg
├── data/manga.json            追跡作品の入口カード
├── tests/test_server.py       unittest
└── deploy/
    ├── install.sh             OCI 初回配置（clone・env・systemd user・tailscale serve）
    ├── update.sh              自動更新（git pull、変更時のみ再起動）
    ├── sync-waiting.sh        Muse VM → OCI へ waiting.json を同期
    ├── systemd/
    │   ├── unified-pwa.service
    │   ├── unified-pwa-update.service
    │   └── unified-pwa-update.timer
    └── README.md              本ファイル
```

サーバはデータの正本を持ちません。環境変数で指定した既存ファイルをリクエストごとに読み、
`/api/state` に集約して返します。`POST /api/check` はチェック状態だけを `CHECKS_PATH` に保存し、
台帳（`WAITING_JSON`）自体は書き換えません。

### 環境変数

| 変数 | 既定値 | 内容 |
| --- | --- | --- |
| `WAITING_JSON` | `apps/unified-pwa/data/waiting.json` | 対応待ち台帳。`items[]` の `number` / `title` / `thread` のみ返し、`note` / `chat_id` 等の内部情報は返さない |
| `STATUS_JSON` | `apps/unified-pwa/data/status.json` | my-life の `projects/dashboard/status.json` |
| `MANGA_JSON` | `apps/unified-pwa/data/manga.json` | 今日読むもののカード定義 |
| `CHECKS_PATH` | `apps/unified-pwa/data/checks.json` | waiting / manga のチェック状態の永続化先 |
| `OPENCODE_BASE_URL` | `http://127.0.0.1:3002` | OpenCode Web API のベース URL |
| `OPENCODE_TIMEOUT` | `120` | OpenCode API 呼び出しのタイムアウト秒 |
| `PORT` | `8317` | 待ち受けポート（既定バインドは `127.0.0.1`） |

## OCI ホストへの初回配置

前提: OCI ホストに `git`、`python3`（3.10 以上目安）、`curl`、`tailscale` が入っており、
`systemd --user` が使えること。Tailscale 上でホスト名が解決できること。

```bash
cd ~/workspace/my-apps
bash apps/unified-pwa/deploy/install.sh
```

`install.sh` は次を行います。

1. `~/workspace/my-apps` が無ければ `https://github.com/centervil/my-apps.git` を clone（既存なら main を `--ff-only` で更新）
2. `~/workspace/unified-pwa-data/` と `~/.config/unified-pwa/env` を作成
   - `WAITING_JSON=~/workspace/unified-pwa-data/waiting.json`
   - `STATUS_JSON=~/workspace/my-life/projects/dashboard/status.json`
   - `CHECKS_PATH=~/workspace/unified-pwa-data/checks.json`
   - `PORT=8317`、`OPENCODE_BASE_URL=http://127.0.0.1:3002`
   - 実際の env ファイルには `$HOME` を展開した絶対パスが書き込まれます
3. systemd user unit を `~/.config/systemd/user/` に配置し、`unified-pwa.service` と
   `unified-pwa-update.timer` を `enable --now`
4. `loginctl enable-linger` を試行（失敗時は `sudo loginctl enable-linger $USER` を案内）
5. `http://127.0.0.1:8317/healthz` を確認
6. `tailscale serve --bg --https=3005 http://127.0.0.1:8317` を実行
   - 権限不足などで失敗した場合は、表示された `sudo tailscale serve --bg --https=3005 http://127.0.0.1:8317` を実行してください

補足:

- `OPENCODE_BASE_URL` が別ホスト/ポートの場合は `~/.config/unified-pwa/env` を編集して
  `systemctl --user restart unified-pwa.service` してください。
- チャットを使うには OpenCode Web API（既定 `127.0.0.1:3002`）が同じホストで起動している必要があります。
- 待ち受けは `127.0.0.1` のみで、外部公開は Tailscale 経由（tailnet 内）に限定されます。
- 状態確認:
  ```bash
  systemctl --user status unified-pwa.service
  journalctl --user -u unified-pwa -f
  curl -fsS http://127.0.0.1:8317/healthz
  ```

## 自動更新

`unified-pwa-update.timer` が15分ごとに `deploy/update.sh` を実行します。

- `git fetch origin main` → 変更があれば `git pull --ff-only origin main`
- HEAD が変わった場合のみ `systemctl --user restart unified-pwa.service`
- 作業ツリーに未コミット変更がある場合はスキップしてエラー終了（手動変更を上書きしない）

手動確認:

```bash
systemctl --user list-timers unified-pwa-update.timer
systemctl --user start unified-pwa-update.service
journalctl --user -u unified-pwa-update.service -n 50
```

データと画面の反映:

- `/api/state` はリクエストごとにファイルを読むため、台帳・status.json・checks.json の更新は再デプロイ不要
- 画面は60秒ごと＋フォーカス復帰時に `/api/state` を再取得
- main マージ後のサーバ変更は timer による再起動で反映（最大15分＋遅延）
- フロント変更はリロードで反映（Service Worker はナビゲーションを network-first、`/api/*` はキャッシュしない）

## 対応待ち台帳（waiting.json）の同期

`waiting.json` は Muse 側 VM が生成する正本です。OCI へは `deploy/sync-waiting.sh` で送ります。

```bash
# Muse 側 VM で実行（OCI ホストの tailscale 名を指定）
bash ~/workspace/my-apps/apps/unified-pwa/deploy/sync-waiting.sh
```

- 送信前に JSON として読み、`items` 配列があることを検証
- `scp` で一時ファイルへ送り、`ssh` で `mv` する原子置換（サーバ再起動は不要）
- 送信元既定: `~/workspace/unified-pwa-data/waiting.json`
- 送信先既定: OCI の `~/workspace/unified-pwa-data/waiting.json`
- 別パスは `SOURCE=... REMOTE_PATH=...`、SSH オプションは `SSH_OPTS=...` で指定
- tailnet 内 SSH が通っていることが前提です。定期同期は Muse 側の cron 等から本スクリプトを呼び出してください

## PWA の追加手順（端末別）

URL: `https://<oci-tailscale-host>:3005/`

Tailscale 接続済みの端末で開いてください（`tailscale serve` の HTTPS 証明書が使われます）。
初回はページを開いて読み込ませてから追加します。

### スマホ（Android Chrome）

1. Tailscale を On にして Chrome で `https://<oci-tailscale-host>:3005/` を開く
2. 右上メニュー →「アプリをインストール」または「ホーム画面に追加」→「インストール」
3. ホーム画面のアイコンから起動（standalone 表示）
4. 900px 未満では下部に畳めるチャットシートが表示される。状態ストリップは閉じていても見える。開閉ボタンで会話・Muse 切替を表示

インストール項目が出ない場合: ページを再読込、Tailscale 接続と HTTPS URL を確認、Chrome のサイト設定で通知/ストレージが許可されているか確認。

### Duet 3（ChromeOS）

1. ブラウザで `https://<oci-tailscale-host>:3005/` を開く
2. アドレスバー右のインストールアイコン、またはメニュー →「インストール」/「アプリとしてインストール」
3. シェルフにピン留めして起動
4. 横幅 900px 以上では右側に会話サイドバーが常時表示される（コンテンツ主役、サイドバー最大 640px 目安）

### DeX

1. DeX の Chrome で `https://<oci-tailscale-host>:3005/` を開く
2. メニュー →「アプリをインストール」→ インストール
3. ウィンドウを横に広げる（900px 以上）と右側常時サイドバー、狭めると下部の畳めるチャットシートに切り替わる

### 共通の画面構成

- メイン4画面タブ: 朝の俯瞰 / 今日読むもの / 判断・対応待ち / 運用状況
- サイドバー上部: 状態ストリップ（承諾待ち件数・夜中進捗・未対応件数）
- サイドバー: エージェント（即時、文脈注入済みの永続OpenCodeセッション）と Museに聞く（非同期キュー）を切替。muse.ai埋め込みは実機で不可が確定し撤去（2026-12-30）
- チェック操作は即時に画面へ反映し、`POST /api/check` で永続化。対応待ちのチェック済み項目は「拾い待ち」に移動、マンガは「読んだもの」へ移動

## 共通チャット契約（ウォッチアシスタント #274 と共通化前提）

`POST /api/chat` は `source` で経路・文脈を分けます。ウォッチ側バックエンドも同じ契約で実装できます。

リクエスト:

```json
{
  "source": "unified-pwa",
  "text": "今日の判断待ちは？",
  "session_id": "任意。前回の返答に含まれるID"
}
```

レスポンス（成功）:

```json
{
  "reply": "エージェントの返答テキスト",
  "session_id": "ses_..."
}
```

エラー時も JSON を返し、サーバは落ちません（HTTP 4xx/5xx）:

```json
{
  "ok": false,
  "error": "理由",
  "session_id": "分かっていれば含む"
}
```

- `source` の値でルートを分ける:
  - `unified-pwa`: 統合アプリ用の文脈プレフィクスを付与
  - `watch-assistant`: 音声で読み上げやすい簡潔な返答を促すプレフィクスを付与
  - 現在はどちらも OpenCode Web API へ転送。将来 `source` ごとに別バックエンドへ振り分け可能
- 未指定の `session_id` では `POST {OPENCODE_BASE_URL}/session` でセッションを作成し、
  続けて `POST {OPENCODE_BASE_URL}/session/{id}/message` に
  `{"parts":[{"type":"text","text":"文脈プレフィクス + text"}]}` を送信します
- OpenCode 応答の `parts[].text` を連結して `reply` とします
- タイムアウトは HTTP 504、接続不可・上流エラーは HTTP 502 の JSON で返します
- 同じ `session_id` を渡すと会話セッションを継続します（UI は `sessionStorage` に保持）

## 既知の制約

- 依存追加なし（Python 標準ライブラリのみ）。単一プロセス・単一 `checks.json` で、認証はアプリ層に持たない（127.0.0.1 バインド＋Tailscale serve 前提）
- `status.json` の `done` は `completed_at`（無ければ `updated_at`）降順で直近5件のみ「夜中の進捗」に出す。全件は運用状況タブに要約表示
- `waiting.json` は `number` / `title` / `thread` のみ公開し、`note` / `chat_id` 等は返さない。正本は台帳側で、チェック状態は `CHECKS_PATH` に別保存
- ファイルが無い・壊れている場合は空配列＋`warnings` を返して画面は動作継続
- Muse 埋め込みは `https://muse.ai` 側の iframe 制限（X-Frame-Options/CSP）やログイン状態に依存する。表示できない場合は同梱の「別タブで開く」リンクを使う
- Service Worker は `/api/*` と `/healthz` をキャッシュしない。静的資産のみキャッシュし、ナビゲーションは network-first。静的資産のキャッシュ名は `public/sw.js` の `CACHE_NAME` で管理
- 実機での PWA インストール・Tailscale 経由表示・OpenCode チャット応答は、マージ後の初回配置で Muse が確認する
- マンガカードの URL は各サービスの公開トップ/入口。作品個別の深い URL は必要に応じて `data/manga.json` を更新する

## UI/UX 参照

- Material Design 3: supporting pane（広い画面ではコンテンツ主＋右補助ペイン、狭い画面では下部シート）
- デジタル庁デザインシステム（DADS）: 色トークン・一覧・判断画面のコンポーネント方針
- WCAG 2.2: タップ領域 44px 以上、コントラスト、キーボードフォーカス可視、ランドマーク・タブ・状態通知のセマンティクス

## テスト

```bash
cd apps/unified-pwa
python3 -m unittest discover -s tests -v
```

CI: `.github/workflows/unified-pwa.yml`（`apps/unified-pwa/**` 変更時のみ unittest を実行）。


## サイドバーチャットの文脈注入

サイドバーのエージェントは、OCI上のOpenCode永続セッション（directory＝my-appsリポジトリ）で動く。
セッション開始時に `~/.config/unified-pwa/context.md`（生成物）を文脈として注入する。
生成物は手書き編集せず、正本から再生成する：

```bash
python3 apps/unified-pwa/deploy/build-context.py \
  --agent-ops-dir ~/workspace/my-environment/docs/agent-ops \
  --out /tmp/unified-pwa-context.md
bash apps/unified-pwa/deploy/sync-context.sh /tmp/unified-pwa-context.md
```

文脈の内容が変わるとサーバーがハッシュで検知し、次回メッセージで新セッションへ切り替える。
モデルは環境変数 `CHAT_MODEL_PROVIDER` / `CHAT_MODEL_ID`（既定 gemini-proxy / gemini-flash-2。
OpenCode無料枠は枯渇するため既定モデルにしない）。

## Museに聞く（非同期キュー）

サイドバーから Muse 本人へ非同期で聞く経路。質問は `POST /api/muse-queue` で
OCI上のキュー（data/muse-queue.json）へ入り、Muse側のhookが
`GET /api/muse-queue/pending` をポーリングして検知し、処理後に
`POST /api/muse-queue/reply` で返信を書き戻す。サイドバーは30秒ポーリングで表示する。

## 定期同期

waiting.json と文脈ファイルの定期同期は、Muse側の既存ジョブ
`dashboard-status-refresh`（6時間ごと、夜間除く）に相乗りしている（実行枠節約のため）。
