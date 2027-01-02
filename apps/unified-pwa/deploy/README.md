# Museホーム（統合アプリPWA）運用・配置ガイド

Issue #276 の統合 PWA（`apps/unified-pwa/`、表示名「Museホーム」）を OCI ホストへ初回配置し、自動更新・PWA 追加・データ同期を行うための手順です。
フロントエンドは React + Vite + TypeScript + Material UI（Issue #289、2026-12-30 本人承諾）。画面は「今日／本棚／要対応／状態」（仮名で様子見中）。
個人情報・実ホスト名・トークンはこのファイルには記載しません。

## 構成

```text
apps/unified-pwa/
├── server.py                  Python 標準ライブラリのみの HTTP サーバ（127.0.0.1:8317）
├── frontend/                  React + Vite + TypeScript + Material UI（画面の正本）
│   ├── src/                   App・画面（今日/本棚/要対応/状態）・サイドバー・操作ログ
│   └── public/                manifest + icon.svg + sw.js（ビルド時にコピー）
├── public/                    ビルド成果物（gitignore。build-frontend.sh が生成）
├── legacy/                    旧バニラJS版（検証完了まで退役させず、ロールバック用に保持）
├── data/manga.json            追跡作品の入口カード
├── tests/test_server.py       unittest
└── deploy/
    ├── build-frontend.sh      フロントビルド（public/ へ原子的に差し替え、版刻印）
    ├── install.sh             OCI 初回配置（clone・env・systemd user・tailscale serve）
    ├── update.sh              自動更新（git pull→ビルド、変更時のみ再起動）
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
| `CHAT_TIMEOUT` | `30` | 常駐エージェント応答のタイムアウト秒。超過時はMuseへフォールバック |
| `EDIT_TIMEOUT` | `240` | アプリ内UI修正ジョブのタイムアウト秒。失敗時はMuseへフォールバック |
| `CHAT_MODEL_PROVIDER` / `CHAT_MODEL_ID` | 未指定 | 未指定ならOpenCode既定の高速モデル。課金モデルは本人承認が要る |
| `CHAT_LOG_PATH` | `apps/unified-pwa/data/chat-log.json` | サイドバー会話履歴の保存先 |
| `REPO_DIR` | アプリの2つ上のディレクトリ | 本番未反映変更（live_edit）の検出対象リポジトリ |
| `PUBLIC_DIR` | `apps/unified-pwa/public` | 静的配信ディレクトリ。旧版へ戻す場合は `legacy/` を指定して再起動 |
| `DECISION_SERVICE_URL` | 未指定 | Decision 1 判定サービスのベース URL（未設定時は従来経路のみ） |
| `DECISION_SERVICE_TOKEN` | 未指定 | Decision 1 判定サービスの Bearer トークン（ログ・応答へは出力しない） |
| `DECISION_MODE` | `off` | アクション判定モード (`off` / `shadow` / `enforce`、URL未設定時は `off`) |
| `DECISION_THRESHOLD` | `0.80` | Decision 1 アクション判定の確信度閾値（0.0〜1.0） |
| `DECISION_TIMEOUT` | `1.5` | Decision 1 呼び出しのタイムアウト秒 |

## OCI ホストへの初回配置

前提: OCI ホストに `git`、`python3`（3.10 以上目安）、Node.js（`^20.19.0 || >=22.12.0`、フロントビルド用）、`curl`、`tailscale` が入っており、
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
- HEAD が変わった場合のみ `deploy/build-frontend.sh`（npm ci＋ビルド）→ `systemctl --user restart unified-pwa.service`
  - ビルド失敗時は旧 `public/` のまま再起動し、画面は旧版で動き続ける（ログに警告）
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
- フロント変更はビルド後リロードで反映。バージョンはビルド時に自動刻印され（日付＋git短縮SHA、未コミット変更時は `-liveHHMMSS` 付き）、クライアント／`public/version.json`／SWキャッシュ名に同じ版が入る。版が変わると開いている画面が自動リロードする（Service Worker はナビゲーションを network-first、`/api/*` はキャッシュしない）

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

- メイン4画面タブ: 今日（Today型）/ 本棚（ライブラリ型）/ 要対応（インボックス型）/ 状態（ステータスページ型）。部品は Material UI に統一
- サイドバー上部: 状態ストリップ（承諾待ち件数・夜中進捗・未対応件数）
- サイドバー: アプリ常駐エージェントが表示データの質問・使い方・見た目の小さな変更をアプリ内で処理し、本人の文脈・承諾・アプリ外データが要るものだけMuseへディスパッチされ、返答が同じ欄に追記される（2026-12-31設計変更）
- チェック操作は即時に画面へ反映し、`POST /api/check` で永続化。要対応のチェック済み項目は「拾い待ち」に移動、マンガは「読んだもの」へ移動

## 共通チャット契約（ウォッチアシスタント #274 と共通化前提）

`POST /api/chat` は `source` で経路・文脈を分けます。ウォッチ側バックエンドも同じ契約で実装できます。

リクエスト:

```json
{
  "source": "unified-pwa",
  "text": "今日の判断待ちは？"
}
```

レスポンス（成功）:

```json
{
  "reply": "エージェントの返答テキスト（ディスパッチ時は中継文）",
  "dispatched": false
}
```

エラー時も JSON を返し、サーバは落ちません（HTTP 4xx/5xx）:

```json
{
  "ok": false,
  "error": "理由"
}
```

- `source` の値でルート・振り分け基準文（prefix）・文脈を分ける:
  - `unified-pwa`: 統合アプリ用の常駐エージェント prefix。画面状態・操作ログ・表示データ・直近会話を添付し、`[[EDIT]]` でアプリ内UI修正ジョブを起動する
  - `watch`: 時計用。投げ込み中心で短い受け付け。現在時刻のみ添付し、`[[EDIT]]` は起動しない
  - `earbuds`: イヤホン用。耳で聞く前提の読み上げやすい簡潔な返答。現在時刻のみ添付し、`[[EDIT]]` は起動しない
  - `watch-assistant`: 既存ウォッチクライアント向けの互換 alias。内部では `watch` として扱い、記録にも `watch` で残す
  - 現在時刻（JST）は全 source に注入する。画面状態・操作ログ・表示データの添付は `unified-pwa` のみ
- 未指定の `session_id` では `POST {OPENCODE_BASE_URL}/session` でセッションを作成し、
  続けて `POST {OPENCODE_BASE_URL}/session/{id}/message` に
  `{"parts":[{"type":"text","text":"文脈プレフィクス + text"}]}` を送信します
- OpenCode 応答の `parts[].text` を連結して `reply` とします
- セッションは継続しません（速度優先のステートレス応答）。会話履歴はサーバー側チャットログに残ります
- 全 source で、依頼（user）・返答（assistant/muse）・中継／失敗（system）を source 付きで chat-log に残します。
  即答失敗・タイムアウト時はMuseへ投げ込み（fallback）、投げ込み自体に失敗した場合も依頼と理由を記録して HTTP 200 で理由を返します（502 で消える経路は残さない）
- `dispatched: true` の場合はMuseへ振り分け済みで、`queue_id` が付きます。`editing: true` の場合はアプリ内UI修正ジョブが走っており、結果はチャット履歴へ追記されます（`editing` は `unified-pwa` のみ）
- `[[EDIT]]` は `unified-pwa` のみ有効。音声 source で返ってきた場合は編集ジョブを起動せず、引き継ぎメモとしてMuseへ投げ込みます
- 音声 source の即答タイムアウト予算（セッション作成＋メッセージ送信の合計）:
  `watch` = 2.0 秒、`earbuds` = 3.0 秒。超えたら待たずに投げ込み＋中継文を返します。
  `unified-pwa` は従来どおり `CHAT_TIMEOUT`（既定30秒）です
- サーバーログに `chat source=<source> result=<self_answer|dispatch|fallback|edit|dispatch_failed> elapsed_ms=<ms> ...` を出します。発話本文は複製せず `text_len` のみ記録します

### Muse キューとコンパニオン向け応答取得

- muse-queue 項目には `source`（正規化済み）、`status`（`pending` / `answered`）、`reply`、
  `acked` / `acked_at` を記録します。`source` 未指定の既存 API は `unified-pwa` 扱いです
- 既存の `GET /api/muse-queue`、`GET /api/muse-queue/pending`、`POST /api/muse-queue`、
  `POST /api/muse-queue/reply` の契約は維持しています（項目に source 等のフィールドが増えるのみ）
- コンパニオンは `queue_id` で応答を取得します:
  - `GET /api/muse-queue/item?id=<queue_id>` →
    `{ok, id, source, status, reply, created_at, answered_at, acked, acked_at}`。
    未知 id は 404、id 欠落は 400
  - `POST /api/muse-queue/ack {"id": "<queue_id>"}` → answered 項目に既読印を付ける（冪等）。
    再呼び出しは `already_acked: true`、pending 項目は 409、未知 id は 404。
    読み上げ完了後に呼び、二重読み上げを防ぎます
- 返答が書き戻されると、項目の source を付けて chat-log にも `muse` として追記されます

## 既知の制約

- サーバは依存追加なし（Python 標準ライブラリのみ）。フロントは React / Material UI 等の無料依存のみ（`frontend/package.json`）。単一プロセス・単一 `checks.json` で、認証はアプリ層に持たない（127.0.0.1 バインド＋Tailscale serve 前提）
- `status.json` の `done` は `completed_at`（無ければ `updated_at`）降順で直近5件のみ「夜中の進捗」に出す。全件は運用状況タブに要約表示
- `waiting.json` は `number` / `title` / `thread` のみ公開し、`note` / `chat_id` 等は返さない。正本は台帳側で、チェック状態は `CHECKS_PATH` に別保存
- ファイルが無い・壊れている場合は空配列＋`warnings` を返して画面は動作継続
- Muse 埋め込みは `https://muse.ai` 側の iframe 制限（X-Frame-Options/CSP）やログイン状態に依存する。表示できない場合は同梱の「別タブで開く」リンクを使う
- Service Worker は `/api/*` と `/healthz` をキャッシュしない。静的資産のみキャッシュし、ナビゲーションは network-first。キャッシュ名はビルド時に版から自動生成（手動バンプ不要）。ハッシュ付き `assets/` は immutable キャッシュ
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
cd frontend && npm ci && npm test && npm run build
```

CI: `.github/workflows/unified-pwa.yml`（`apps/unified-pwa/**` 変更時のみ、unittest＋フロントテスト＋ビルドを実行）。


## サイドバー常駐エージェントとMuseディスパッチ（2026-12-31設計変更）

本人の実機フィードバックに基づく設計。文脈注入した永続セッションは応答が遅く
（実測：挨拶1往復25秒）廃止し、文脈なし即答にしたら今度は何でもMuseへ
投げるようになった（2026-12-31指摘）。アプリの中に住むエージェントとして、
アプリに閉じた話は最大限アプリ内で処理する。

- 毎メッセージにコンパクトなアプリ知識（4画面・データ源・編集範囲・即反映手順）と、
  表示データの要約（要対応・承諾待ち・停止・直近完了・本棚未読・鮮度、上限3,000字）、
  画面状態、直近操作、直近会話、現在時刻を注入する。メッセージごとに新規セッション
  （directory=`/tmp`、モデル未指定＝OpenCode既定の高速モデル）で即答する。
- 自分で処理する：表示データから判断できる質問、使い方・仕様の質問、一般知識。
- 見た目の小さな変更（文言・色・大きさ・並び・表示/非表示）は `[[EDIT]]` マーカーで
  サーバー側の非同期編集ジョブになる。編集セッションはアプリディレクトリで動き、
  編集範囲は `frontend/src/` に限定（範囲外の変更は自動で戻す）。サーバーが
  `deploy/build-frontend.sh --fast` でビルドし、失敗したら変更を戻してMuseへ
  フォールバックする。成功分は本番未反映変更として表示され、固まったら担当が
  PR＋テストで正規反映する（コミット・pushはしない）。進捗は `edit_pending` で表示。
- Museへ回すのは次だけ：本人の文脈・好み・経緯が要る判断、承諾・お金・第三者・
  不可逆、アプリ外の実データ確認、機能追加・データ源やAPIの変更・大きな作り替え、
  表示データを見ても自信がない場合。`[[MUSE]]` マーカーでMuseキューへ投入し、
  本人には即座に中継文を返す。返答はチャット履歴へ追記される。
- エージェントがタイムアウト・エラー（既定30秒、`CHAT_TIMEOUT`）の場合も
  Museへフォールバックする。
- 会話履歴はサーバー側 `data/chat-log.json`（`CHAT_LOG_PATH`）に残る。
  役割は user / assistant（常駐エージェント）/ muse / system（中継文）。
- モデルを変える場合は `CHAT_MODEL_PROVIDER` / `CHAT_MODEL_ID`。
  課金が絡むモデル選択は本人の事前承認が要る。
- 旧・文脈注入（`build-context.py` / `sync-context.sh` / `context-preferences.md`）は
  廃止。定期同期ジョブ側の文脈再生成・同期も不要になった。

## 即時変更（本番直接編集）とリポジトリ反映の運用

アプリの修正指示はClaudeへディスパッチされる。反映は次の2段階で行う。

1. **即時変更**：ClaudeがOCI上の稼働コード（`~/workspace/my-apps/apps/unified-pwa/`）を
   直接編集して即反映する。リポジトリへはpushしない。
   - フロント変更は `frontend/src/` を編集し、
     `bash deploy/build-frontend.sh --fast`（npm ci 省略、数秒）でビルドして
     リロードで反映。版が自動で変わるため、開いている画面も自動リロードする。
     `public/` はビルド成果物なので直接編集しない。
   - `server.py` の変更は `systemctl --user restart unified-pwa` が要る。
   - 編集前に動作確認（`python3 -m unittest discover -s tests`、
     `cd frontend && npm test`、実画面/API確認）。
   - 未反映の本番変更は `/api/state` の `live_edit` に出て、状態ストリップに
     「本番未反映の変更 N件」と表示される。自動更新タイマーは作業ツリーが
     汚れている間スキップする（上書き防止）ため、未反映の間はmainの更新も止まる。
   - 壊れた場合の戻し方：`git -C ~/workspace/my-apps checkout -- apps/unified-pwa`
     （未追跡ファイルは `git -C ~/workspace/my-apps clean -fd apps/unified-pwa`）
     してから `bash apps/unified-pwa/deploy/build-frontend.sh --fast` で再ビルド。
     `server.py` を戻したらサービス再起動。
   - 新フロント自体が壊れた場合の緊急ロールバック：env に
     `PUBLIC_DIR=~/workspace/my-apps/apps/unified-pwa/legacy` を設定して
     サービス再起動すると旧バニラJS版に戻る（APIは共通）。
2. **正規反映**：変更が固まったら、Claudeが本番差分をブランチ化し、
   PR＋テスト＋CIを通してmainへマージする。マージ後はOCI側チェックアウトを
   `git pull --ff-only` でmainに合わせ（作業ツリーをきれいにして）、
   自動更新タイマーを再び効かせる。

誰がいつPR化するか：即時変更を行ったClaude（担当スレッド）が、変更の区切りごとに
その場でPR化まで担う。本人が「固まった」と言った時点でも同様。
未反映表示が残り続ける状態を放置しない。

## 定期同期

waiting.json の定期同期は、Muse側の既存ジョブ
`dashboard-status-refresh`（6時間ごと、夜間除く）に相乗りしている（実行枠節約のため）。
文脈ファイルの同期は廃止済み。

## 操作ログと画面状態（エージェント参照用、2026-12-30追加）

本人の指示で、PWA操作中のログを随時記録し、エージェント会話の際に
「いまユーザーが見ている状態」を常に参照できるようにした。
データは本人のものとしてtailnet内のOCIホストにのみ置き、外部へ出さない。

- クライアントは操作イベント（`app_open` / `tab_switch` / `check_toggle` /
  `chat_send` / `sheet_toggle` / `ops_filter_change` / `details_toggle` /
  `link_open` / `visibility`）をバッファして `POST /api/activity`
  （`{"events": [...]}`、最大100件/バッチ）へ随時送る。時刻・タブ・端末
  （id/ラベル/viewport）・詳細付き。
- 保存先は `data/activity-log.jsonl`（環境変数 `ACTIVITY_LOG_PATH`）。
  保持は最大5,000件かつ14日までで、追記時に古いものから捨てる。
- 画面状態は構造化スナップショット（表示中タブ、画面内に見えている項目の
  件名最大30件、開いている詳細、件数、チャット開閉、スクロール位置）を
  `POST /api/screen-state` で送り、端末ごとに最新1件だけ
  `data/screen-state.json`（`SCREEN_STATE_PATH`）に保持する（最大8端末）。
  タブ切替・60秒間隔・画面離脱時・チャット送信時に更新される。
- チャット送信時は `screen_state` が添付され、即時エージェントの
  プロンプトに画面要約＋直近操作10件が入る。Museへディスパッチされる
  キュー項目にも `screen_state` / `screen_state_summary` /
  `recent_activity`（直近30件）/ `recent_activity_summary` が添付される。
- Muse（hook経路）参照用API：
  - `GET /api/context?limit=50` … `{screen_state, screen_state_summary,
    recent_activity, recent_activity_summary}` を一括で返す（推奨）。
  - `GET /api/activity?limit=100`（最大500）、`GET /api/screen-state` も可。
  - hook `unified-pwa-muse-queue` の指示文には、質問処理前に
    `GET http://127.0.0.1:8317/api/context` で直近ログと画面状態を
    取得して参照する手順を組み込むこと。

## データ鮮度・同期・本棚（2026-12-30 本人フィードバック、Issue #294）

- `/api/state` は `sources`（waiting / status / manga / checks の最終更新時刻と経過分）を返す。画面はタブごとに対象データの時点を表示し、2時間以上古い場合は警告表示する。古いデータを現在のものとして見せない。
- 運用データ（status.json）は OCI 上で `unified-pwa-status-refresh.timer` が毎時再生成する（`deploy/refresh-status.sh`。my-life の refresh.py をスクラッチコピーで実行し、`~/workspace/unified-pwa-data/status.json` へ書く。サーバの `STATUS_JSON` はこちらを指す）。Muse 側 cron の6時間間隔＋夜間スキップに依存しない。
- 対応待ち台帳（waiting.json）は引き続き Muse VM が正本で `sync-waiting.sh` で同期する。鮮度は画面に表示される。
- 状態はすべてサーバー側に残る：要対応チェック・本棚の既読は `CHECKS_PATH`、本棚カードは `MANGA_CARDS_PATH`、会話・操作ログ・画面状態もサーバー保存。端末ローカルに残るのは端末IDのみで、チェック・既読は全端末で一致する。
- 本棚は未読話カード（Duet3入口の形）。カードは作品・話・話ページURLを持ち、サイトホームへのリンクは置かない。新話の追加は `POST /api/manga/cards`（`id` / `app` / `series` / `episode` / `url` / `status_label` 等）でサーバー側ファイルへ入り、全端末に反映される。初期カードは `data/manga.json`。
- 話リンクは `target=_blank` にしない。インストール済みPWAで同一ウィンドウ遷移すると Chrome がPWAの上に Custom Tab 的なブラウザバーを出して開き、✕で戻れる。`target=_blank` は別ブラウザのタブへ切り替わる。

## サイドバーエージェント監視（2026-12-31 本人指示）

常駐エージェントが自己回答・UI編集を自分で行うようになったため、
Museと息が合わなくならないよう、全行動をMuseが監視できる形にした。
本人への通知はしない（記録のみ）。

- 記録対象：`self_answer`（自己回答）/ `dispatch`（Museへ）/
  `fallback`（即時エージェント失敗でMuseへ）/ `edit_started` /
  `edit_completed` / `edit_failed`。本人の発言・エージェントの返答・
  queue_id / job_id / 変更ファイル / 失敗理由 / 所要時間付き。
- 保存先は `data/agent-events.jsonl`（環境変数 `AGENT_EVENTS_PATH`）。
  連番 `seq` 付きで最大5,000件保持（件数のみで切り捨て、seqは巻き戻らない）。
- 差分取得：`GET /api/agent-events?since=<seq>&limit=100`（最大500）。
  応答は `{events, summary, next_cursor, latest_seq, oldest_seq, has_more, gap}`。
  次回は `since=next_cursor` で取りこぼし・重複なしに続きが取れる。
  切り捨てでカーソルの先が消えていた場合は `gap=true` で明示される。
  `summary` はそのまま読める1行1イベントのテキスト。
- Muse側は hook で定期的に差分を拾い、担当スレッドの文脈に積む。
  新規イベントが無いときはエージェントを起こさない。
  通常は無言で記録のみとし、`edit_failed` / `fallback` の多発など
  異常だけを本人へ報告する。

## 運用の自動化（2026-12-31 本人指示：Muse依存を減らす）

担当スレッド（Muse）の手作業だった運用は、OCI上のタイマーで回す。
Museの実行枠は使わない。

- **本番直接編集の自動正規反映**：`unified-pwa-auto-formalize.timer`（15分ごと）が
  `deploy/auto-formalize.sh` を実行する。未反映変更が安定して検知されたら
  （編集中を掴まないよう同じ差分を2回見てから）、ブランチ化→PR→CIと
  qa/reviewの両方待ち→両方通ればsquashマージ→OCIチェックアウトをmainへ
  同期→再ビルド・再起動、まで人の介在なしで進む。qa/reviewはQAゲートが
  CIより数分遅れて付けるため、CIだけでマージを試みるとブランチ保護に
  弾かれる（2027-01-02 PR #350で実測）。
  - CI/QA失敗時はマージせずPRを開いたまま残し、本番の未反映変更を作業ツリーへ
    復元する（本番は編集後のコードで動き続ける）。同じ差分は再試行しない。
  - 待ちは1回30分まで。時間切れは失敗扱いにせず、PRを保留として覚えて
    次回タイマーで同じPRの待ちを再開する（新規PRは作らない）。再開は
    最大8回までで、超えたら失敗として残し健全性確認に異常として出る。
  - アプリ外の変更がある場合は手を出さない。1日4件まで（Actions分数の上限管理。リポジトリ全体のCIも回るため、
    1件あたりPRのCI約2〜3分、mainが動いていなければマージ側は `[skip ci]` で
    同じツリーの再実行を省く）。
- **健全性の自動確認**：`unified-pwa-health.timer`（毎時）が
  `deploy/health-check.py` を実行する。サービス応答、データ鮮度
  （対応待ち13時間／運用データ2時間）、Museキューの滞留（30分）、
  アプリ内修正の失敗多発、自動正規反映の停止を機械的に検知する。
  異常は `data/health.json` に書かれ、`/api/state` の warnings として
  アプリ画面に出る。あわせて異常ごとにGitHub Issueを1件開き、解消で自動で閉じる。
  正常時は無言（常時通知はしない）。
- **Museに残る役割**：判断・承諾が要るディスパッチ回答（本人の文脈が要るもの）、
  大きな方向転換、健全性IssueやCI失敗PRへの対処。それ以外（即時回答、
  アプリ内修正、その正規反映、鮮度・不具合の検知、本棚カード追加）は
  自動で回る。

<!-- 自動正規反映の検証（2026-12-31）: 未反映変更が自動でPR・マージされるか -->

保留PRの状態は ~/.local/state/unified-pwa-auto/pending-pr に残る。
