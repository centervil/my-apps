# Design: Issue #343 三段構成 第1・2段＋遅延判定接続（v0.6.0）

親 #298。第3段の判定サービス本体は #342（本番稼働中、enforce、閾値 0.80、
p50 0.415 秒）。本件はルール拡張・スマホ内小型分類器・判定待ちキューと
tailnet 一時オン・判定接続を実装する。

## 全体像

1. 第1段 ルール（ウォッチ内／スマホ内 `CommandRouter`）: 言い回し揺れを拡張。
   メタ質問・文脈系は従来通り backend 行き（AskBackend）。
2. 第2段 スマホ内小型分類器: AskBackend になった発話だけをスマホで分類。
   高信頼＋決定的パース成功＋除外境界通過のときだけ即実行。棄権分は
   判定待ちキューへ。分類器単独では Muse へ投げ込まない。
3. 第3段 遅延判定: 永続キュー＋Tasker 経由 tailnet 一時オン＋判定サービス
   `POST /v1/decide`。判定が済むまで `/api/chat` へ送らない。
   期限 10 分超過・実行不可は記録＋通知で止め、投げ込みしない。

判定設定（URL／呼び出し側個別トークン）が未投入の端末では、従来通り
`/api/chat` 直送に倒れる（`decision_not_configured` をログ）。

## 第1段 ルール拡張

- ストップウォッチ: 「ストップウォッチで計って」「タイム計って」「計測開始」
  「計測止めて」「計測再開」「計測リセット」等。「計って」単独は文脈なしでは
  吸わない（時間指定があればタイマー）。境界は `ThreeStageRouterTest` で固定。
- タイマー: 「N分計って」「N分測って」「N分たったら鳴らして」「N分後に起こして」
  「タイマーN分」「N分のタイマーかけて」。相対指定はアラームよりタイマー優先。
- アラーム: 「N時にアラームかけて／セットして／鳴らして」「N時に起こして」。
- 時刻: 「今何分」「何時何分」「時刻確認」。日付: 「今日は何曜日」「何月何日」。
- 電池: 「電池あとどれくらい」「充電何パーセント」「バッテリー残り」。
  スマホ／イヤホン／寿命／交換等の除外は維持。
- ライト: 「ライト点けて」「明かりつけて」「画面明るくして」。
  部屋・照明等の除外は維持。
- Samsung 純正タイマー／ストップウォッチ画面への切替は現行維持。
  長押し割当（`setting_home_key_long_press` 等）には一切触れない。

## 第2段 小型分類器

- 文字 2〜3 gram＋ロジスティック回帰。推論は core の純粋 Kotlin
  （`SmallClassifier.kt`）、新規依存なし。重みは生成物
  `SmallClassifierWeights.kt`（約 87KB、チャンク文字列＋遅延パース。
  map リテラルは JVM メソッドサイズ上限を超えるため）。
- クラス: timer / alarm / stopwatch / time / date / battery / flashlight / other。
- 学習データは合成日本語フレーズのみ（実発話・実名・PII なし）。
  再生成: `python3 apps/tools/watch-assistant/tools/classifier/train_classifier.py`
  （標準ライブラリのみ。学習 378 件、語彙 1,081、重みと測定表を出力）。
- 実行条件: 信頼度 >= 閾値、ルーターの除外境界（メタ質問・文脈語・
  電池／ライト除外）を通過、パラメータの決定的パース
  （`JapaneseTimeParser`）成功。いずれか欠ければ棄権。
- 閾値測定（学習に使わない検証 28 件 = 言い換え 18＋紛らわしい負例 10。
  実行 = other 以外を閾値以上で実行）:

  | 閾値 | 正しく実行 | 棄権 | 誤実行 | 別クラス実行 |
  | --- | --- | --- | --- | --- |
  | 0.70 | 15/28 | 12 | 1 | 0 |
  | 0.80 | 15/28 | 12 | 1 | 0 |
  | 0.85 | 15/28 | 12 | 1 | 0 |
  | 0.90 | 14/28 | 13 | 1 | 0 |
  | 0.95 | 10/28 | 18 | 0 | 0 |

  誤実行 1 件（「今何時ごろに着く」→ time）は除外境界ガード
  （文脈語「着く」）で棄権に倒れるため、ガード込みでは閾値 0.90 で
  誤実行 0/28。誤実行抑止を優先し閾値は **0.90** を採用
  （判定サービスの 0.80 とは別物）。

## 第3段 判定待ちキュー＋tailnet 一時オン＋判定接続

- 永続キュー: `CompanionHubStore` に `DecisionQueueCodec` で保存
  （再起動跨ぎ）。項目: requestId / source / text / utteredAtEpochMs /
  attempts / nextAttemptAt / deadline（発話から 10 分）。最大 5 件。
- 入口: ウォッチ発話（`PhoneAssistantListenerService`）とイヤホン発話
  （`AssistActivity`）の両方で `ThreeStageGate` を通す。棄権時は即時に
  「判定しています」と応答し、結果は後段で届く。
- tailnet 一時オン: コンパニオンは Tasker 宛て（package 明示）broadcast
  `io.github.centervil.watchassistant.action.TAILNET_ON_REQUEST` を送るだけ。
  キューが空になったら `...action.TAILNET_RESTORE_REQUEST` を送る。
  再試行のたびに ON 要求を再送する（Tasker 側 wasOn チェックで冪等）。
- 判定サービス契約（#342 実契約、正本は
  `apps/infra/decision-service/README.md`）:
  - `POST {decisionBaseUrl}/v1/decide`、`Authorization: Bearer <個別トークン>`、
    `Content-Type: application/json`、ボディ上限 64KiB。
  - 要求: `{"profile": "voice_action", "text": "<発話>"}`（1〜500 文字）。
  - 応答 200: `{"profile": "voice_action", "choice": "...",
    "confidence": 0.93, "probabilities": {...}, "elapsed_ms": 612}`。
  - choice: set_timer / set_alarm / stopwatch_start / stopwatch_stop /
    stopwatch_resume / stopwatch_reset / stopwatch_status / query_time /
    query_date / query_battery / open_flashlight / other。
  - 写像（閾値 0.80、#342 実測で確定）:
    - choice != other かつ confidence >= 0.80 かつ決定的パース成功 → 実行。
    - choice == other または confidence < 0.80 → `/api/chat` で投げ込み。
    - パース不能な action → record（記録のみ、投げ込みしない）。
    - 400/401/403/413 → 再試行せず record＋通知（理由コードをログ）。
    - 429/5xx/接続失敗/タイムアウト → 期限内バックオフ再試行
      （15 秒→30 秒→60 秒→120 秒上限、deadline で頭打ち）。
    - 期限超過 → 記録＋通知、投げ込みしない。通知文に発話全文は載せない
      （文字数のみ）。
  - パラメータ（秒数・時刻）はサービスに作らせずスマホ側で決定的パース。
- モック判定サーバ: `backend/mock_decision_server.py`（標準ライブラリのみ、
  実契約形式、本文をログに出さない、unittest 付き）。
- 実行経路: ウォッチ発話は `PATH_QUEUE_REPLY` に action を載せて返送し、
  ウォッチ側リスナーが Samsung 純正タイマー／アラーム／自前ストップ
  ウォッチで実行する。イヤホン発話はスマホで実行
  （タイマー／アラームは `EXTRA_SKIP_UI=true`）し、結果を読み上げ／通知。

### 発話時刻補正

- タイマー: 残り = 指定秒数 −（実行時刻−発話時刻）。残り <= 0 は記録のみ。
- ストップウォッチ開始: 遅延 5 秒以上は経過を種まきした自前表示で開始
  （Samsung 純正は経過を引き継げないため）。5 秒未満は通常経路。
- アラーム: 発話後に最初に来る該当時刻が判定時点で過ぎていたら記録のみ
  （翌日分は実行する）。
- 時刻／日付／電池／ライト: 遅延 60 秒超は実行せず記録。

## プロビジョニング

- `CompanionSettings` に `decisionBaseUrl` / `decisionToken`。
- 既存 PROVISION broadcast を拡張し extras `decision_url` /
  `decision_token` を受け付ける。コード発行条件は「backend 未設定
  または decision 未設定」。backend 設定済み端末では backend_url の
  変更を拒否し、decision のみコード検証付きで受け付ける。
  TTL・ロック・試行上限は既存規則通り。トークンはログに出さない。
- 呼び出し側トークンの発行（判定サービス側 `provision-callers.py
  --ensure watch-assistant --profiles voice_action`）と実機投入は運用側。
  実 URL・実トークン・実 IP はリポジトリに書かない。

## 本人に見える変化（事前報告材料）

- tailnet 一時オン中は **VPN アイコンが表示され、Tailscale の通知が出る**。
  判定が終わってキューが空になると、自分で接続した分だけ切断して戻す。
  本人がオンにしていたセッションは切らない（Tasker 側 wasOn 判定）。
- 曖昧な発話では「判定しています」と即応答し、実行／投げ込みは数秒〜
  数十秒遅れることがある。タイマーは遅延分を差し引いて開始する。
- 判定できなかった発話は通知 1 件（文字数のみ）で知らせる。
- スマホ画面は奪わない: 前景起動・画面遷移・設定画面表示はしない
  （manifest 不変条件テストで activity が既存 2 件のみであることを固定）。

## Tasker 側手順（本人の端末設定）

プロファイル 2 件（イベント: Intent Received）:

1. アクション `io.github.centervil.watchassistant.action.TAILNET_ON_REQUEST`
   → タスク「WA tailnet on」:
   - 変数 `%WAWasOn` に現在の接続状態を記録する
     （既接続チェック。例: Tailscale の状態取得、または
     `ip addr` に tailscale インターフェースがあるか）。
   - 未接続なら Send Intent: Action `com.tailscale.ipn.CONNECT_VPN`、
     Package `com.tailscale.ipn`、Class
     `com.tailscale.ipn.AutomationActivity`（2026-12-12 健康データ送信で
     実証済み経路）。接続完了まで数秒待つ。
2. アクション `io.github.centervil.watchassistant.action.TAILNET_RESTORE_REQUEST`
   → タスク「WA tailnet restore」:
   - `%WAWasOn` が未接続だった場合のみ Send Intent:
     Action `com.tailscale.ipn.DISCONNECT_VPN`、Package / Class は同上。
   - 本人がオンにしていた場合は何もしない。

XML 例（インポート用ではなく構成の参考。変数名・待機秒数は端末に合わせる）:

```xml
<!-- Profile: Intent Received
     Action = io.github.centervil.watchassistant.action.TAILNET_ON_REQUEST
     Task: WA tailnet on
       1. Variable Set %WAWasOn = (既接続なら 1、未接続なら 0)
       2. If %WAWasOn = 0: Send Intent
            Action  = com.tailscale.ipn.CONNECT_VPN
            Package = com.tailscale.ipn
            Class   = com.tailscale.ipn.AutomationActivity
       3. Wait 5 seconds
     Profile: Intent Received
     Action = io.github.centervil.watchassistant.action.TAILNET_RESTORE_REQUEST
     Task: WA tailnet restore
       1. If %WAWasOn = 0: Send Intent
            Action  = com.tailscale.ipn.DISCONNECT_VPN
            Package = com.tailscale.ipn
            Class   = com.tailscale.ipn.AutomationActivity
-->
```

Tasker が受け取れない場合でもキューは期限まで再試行し、期限超過で
記録＋通知に倒れる（無限に待たない）。

## テスト・CI

- core テスト: ルール拡張の揺れ／境界、分類器の閾値・棄権・誤実行抑止、
  キューポリシー（期限・バックオフ・補正計算・コーデック）、契約パース、
  プロビジョニング拡張、manifest 不変条件。既存テスト退行なし。
- backend モック判定サーバの unittest。
- GitHub Actions: 新規ワークフロー追加なし（追加 0 分/月）。
