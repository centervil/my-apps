# Design: Issue 299 - 共通受け口の source 一般化（音声入口合流）

## 1. 着手時の実測確認

`apps/unified-pwa/server.py` を確認し、指示の現状と一致した。

- `POST /api/chat {source, text}` は `SOURCE_PREFIXES` に `unified-pwa` / `watch-assistant` のみ。
- `[[MUSE]]` 振り分け・失敗時フォールバック・chat-log 記録・画面状態／操作ログ／表示データの添付は
  `source == "unified-pwa"` の分岐内だけ。
- 他 source は即答のみで、例外時は 502、user/assistant の chat-log 記録はない。
- `muse-queue.json` の項目に source は無く、返答は `/api/muse-queue/reply` で chat-log に追記されるだけ。
- コンパニオンが queue_id で状態・返答を取得する API、既読管理は無い。
- 即答モデルは `config.chat_timeout`（既定30秒）をセッション作成とメッセージ送信の各呼び出しに使う。
  音声の ack 予算には長すぎる。

## 2. source モデルと互換 alias

- 正式 source は `unified-pwa` / `watch` / `earbuds` の3つ。
- 既存の `watch-assistant` は **互換 alias** として受け付け、内部では `watch` に正規化する。
  - 理由: 既存ウォッチ側クライアント（#274）を同時更新しない段階移行でも動き続けるため。
  - 正規化後の source を chat-log / muse-queue / agent-events / サーバーログに記録する。
  - 移行方法: ウォッチ／コンパニオンの更新時に `source: "watch"` へ切り替える。
    `watch-assistant` は当分残し、別 Issue で削除判断する。
- 未知 source と source 欠落は従来どおり 400。
- `SOURCE_PREFIXES` には alias キーも同内容で残し、既存参照を壊さない。

## 3. 入口別 prefix と添付範囲

| source | 役割・prefix 方針 | 添付 | [[EDIT]] |
| --- | --- | --- | --- |
| unified-pwa | 現行の常駐エージェント定義を変更しない | 現在時刻、直近会話、表示データ、画面状態、直近操作 | 有効（編集ジョブ） |
| watch | 投げ込み中心。即答は最小限で簡潔。迷うものは `[[MUSE]]` | 現在時刻のみ | 無効 |
| earbuds | 耳で聞く前提。即答は読み上げやすく簡潔。迷うものは `[[MUSE]]` | 現在時刻のみ | 無効 |

- 音声 source の prefix には `[[EDIT]]` の説明を入れない。万一モデルが `[[EDIT]]` で始めた場合も、
  編集ジョブは起動せず、内容を handoff note として Muse 投げ込みへ回す（依頼を落とさない）。
- 音声 source へ `screen_state` が送られても保存・添付しない（PWA の最新画面状態も持ち込まない）。
- muse-queue 項目の `screen_state` / `screen_state_summary` / `recent_activity` /
  `recent_activity_summary` は `unified-pwa` のみ実データを入れる。音声は空（`None` / `""` / `[]`）。
- 現在時刻（JST）は全 source で注入する。

## 4. 共通フロー

全 source 共通:

1. source 正規化・入力検証。
2. user 依頼を chat-log へ記録（`source` 付き）。
3. 現在時刻＋入口別 prefix＋（PWA のみ文脈）で即答モデルへ1往復。
4. 即答成功:
   - `[[MUSE]]` で始まる → Muse へ投げ込み、入口別の中継文を即返す。
   - （PWA のみ）`[[EDIT]]` → 編集ジョブ。
   - それ以外 → assistant 返答を chat-log へ記録して返す。
5. 即答失敗・タイムアウト:
   - 音声・PWA とも Muse へ投げ込み、入口別のフォールバック中継文を返す。
   - 例外種別を chat-log の system 項目 extra と agent-events detail に残す。
6. 投げ込み自体の失敗:
   - user 依頼は既に記録済み。system 項目に `event=dispatch_failed` と失敗理由を残し、
     agent-events にも `dispatch_failed` を記録し、HTTP 200 で理由を含む返答を返す。
   - 502 で依頼・履歴が消える経路は残さない。
7. chat-log / agent-events / サーバーログへ結果を記録。

中継文（固定文言、サーバー側で決定）:

- `unified-pwa`: 既存文言を維持。
- `watch`: `Museに聞いてます。`（最短の受け付け）
- `earbuds`: `Museに聞いてます。返ってきたら読み上げます。`（耳で聞く前提）

## 5. タイムアウト予算

- 定数:
  - `WATCH_CHAT_TIMEOUT = 2.0` 秒
  - `EARBUDS_CHAT_TIMEOUT = 3.0` 秒
- 根拠（発話終了→ack の遅延予算）:
  - 音声体験では発話終了後、体感3秒以内に何らかの音声／振動の応答（ack）が必要。
  - watch は投げ込み中心で即答の期待が小さいため 2.0 秒で打ち切る。
  - earbuds は即答の価値があるため 3.0 秒まで許容するが、それ以上は待たせず投げ込みへ落とす。
  - PWA は画面で進捗を見せられるため現行 `CHAT_TIMEOUT`（既定30秒）を変更しない。
- 予算はセッション作成＋メッセージ送信の **合計** に適用する。
  `_opencode_reply` に `total_timeout` を渡し、各 HTTP 呼び出しの timeout を残り時間から計算する。
  残りが尽きたら例外にして即フォールバックする。
- 音声の即答失敗は例外種別（TimeoutError 等）を記録し、待たずに投げ込み＋中継文を返す。
- モデル多段フォールバック（設計メモ、本スライス範囲外）:
  - 無料モデル前提で、429/503 はリトライ待ちを入れず即「投げてます」へ切り替える方針を維持する。
  - 将来は無料モデルの順序付きフォールバックを入口別予算内で行う。予算超過・429/503 は
    即 Muse 投げ込みへ落とし、ユーザーを待たせない。実装時に 429/503 の判別と
    モデルごとの予算配分を設計する。

## 6. キューと応答取得

muse-queue 項目:

- 既存フィールドに加え `source`（正規化済み）、`acked`（bool）、`acked_at`（ISO or null）を記録。
- 既存 `/api/muse-queue`（GET）、`/api/muse-queue/pending`（GET）、
  `/api/muse-queue`（POST）、`/api/muse-queue/reply`（POST）の契約・挙動は維持する。
- `POST /api/muse-queue` は任意で `source` を受け付ける（未指定は `unified-pwa`、未知は 400）。
- `/api/muse-queue/reply` で chat-log に追記する muse 返答にも項目の source を付ける。

コンパニオン向け追加 API:

### `GET /api/muse-queue/item?id=<queue_id>`

- 200:
  ```json
  {
    "ok": true,
    "id": "...",
    "source": "watch",
    "status": "pending | answered",
    "reply": "",
    "created_at": "...",
    "answered_at": null,
    "acked": false,
    "acked_at": null
  }
  ```
- 未知 id は 404 `{"ok": false, "error": "queue item not found"}`、id 欠落は 400。

### `POST /api/muse-queue/ack {"id": "<queue_id>"}`

- `status == "answered"` の項目に `acked=true`, `acked_at=ISO` を付ける（冪等）。
- 既読済みの再呼び出しは 200 で `already_acked: true` を返す。
- pending 項目への ack は 409（返答到着前の既読化を防ぐ）。
- 未知 id は 404。
- 既読はコンパニオンが読み上げ完了後に呼び、二重読み上げを防ぐ。

## 7. 記録・ログ

chat-log:

- すべての新規項目に `source`（正規化済み）を付与する。
- user（依頼）、assistant（即答）、system（中継・失敗）、muse（返答）を残す。
- fallback / dispatch / dispatch_failed の system 項目 extra に
  `event`、`failure`（例外種別）、`queue_id`、`elapsed_ms` を残す。
- `/api/chat/history?source=` は指定 source の記録のみ返す（source 欠落の旧項目は `unified-pwa` 扱い）。
  PWA の履歴・pending 表示に音声 source の記録や待ち件数が混ざらない。
- `/api/muse-queue` 系の一覧は従来どおり全件を返す（source フィールド付き）。

サーバーログ:

- 1リクエスト1行の構造化テキストを stdout に出す（flush あり）。
  例: `chat source=watch result=dispatch elapsed_ms=412 queue_id=abc123 text_len=12`
- `result` は `self_answer` / `dispatch` / `fallback` / `edit` / `dispatch_failed`。
- 発話本文はログに複製せず、文字数のみ（`text_len`）を出す。
- 失敗時は例外種別（`failure=TimeoutError` 等）を出す。

## 8. テスト方針

`apps/unified-pwa/tests/test_server.py` に追加:

- watch / earbuds 即答: prefix が入口別、現在時刻あり、PWA 用文脈なし、chat-log source 記録、
  音声 payload の screen_state を保存・添付しない。
- watch / earbuds の `[[MUSE]]` 振り分け: queue 項目 source、画面状態／操作ログ非添付、
  中継文、chat-log/agent-events source。
- 即答失敗・タイムアウトのフォールバック: dispatch、記録（failure）、中継文。
- 音声タイムアウト予算: watch/earbuds の定数、合計予算が両 HTTP 呼び出しに適用されること、
  PWA は従来の予算・呼び出しのまま。
- `[[EDIT]]` は音声では編集ジョブを起動せず Muse 投げ込み。
- watch-assistant alias が watch に正規化される。
- 投げ込み失敗時: 502 にならず、user/system 記録と理由が残る。
- 応答取得 API: pending/answered 取得、ack 冪等、pending ack 409、未知 id 404、
  既存 `/api/muse-queue` 契約の互換。
- PWA 退行なし: 既存テスト全件、PWA 履歴に音声項目が混ざらない、PWA の画面状態添付継続。
- サーバーログ: source・result・elapsed_ms が出て、発話本文が複製されない。

## 9. Actions 使用量見積り

- 新規ワークフロー・定期実行・dispatch は追加しない（追加 0 分/月）。
- 既存 `Unified PWA` workflow（PR/push path filter 済み）のみ。1回約2〜3分（unittest＋frontend test＋build）。
  月20回想定で約40〜60分/月（無料枠 2,000 分/月の約2〜3%）。

## 10. 検討した代替案

- `watch-assistant` を削除して即座に `watch` のみにする: 既存ウォッチ／コンパニオンの同時更新が
  必要になり移行リスクが高いため、互換 alias を残して正規化する案を採用。
- 音声入力を PWA と同じ文脈付きプロンプトへ通す: 入口ごとの役割が混ざり、表示データ・操作ログの
  添付が音声へ漏れるため不採用。共通化は部品まで。
- 音声タイムアウトを単一値にする: ウォッチは投げ込み中心、イヤホンは即答価値があり、
  許容予算が違うため入口別定数にした。
- 既読をクライアントローカルに持つ: コンパニオン再起動で二重読み上げが起きるため、
  サーバー側キュー項目に既読印を持たせる。
- フォールバック失敗も 502 で返す: 依頼・記録が消える運用原則違反になるため、
  記録を残して 200 で理由を返す。
