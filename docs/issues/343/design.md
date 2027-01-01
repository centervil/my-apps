# Design: Issue #343 - my-apps #343（親 #298）三段構成 第1・2段＋遅延判定接続 v0.6.0

## 1. 概要とアーキテクチャ方針
本設計は、`apps/tools/watch-assistant` における三段構成の第1・2段および遅延判定接続（Issue #343、次リリース v0.6.0）の実現方式を定める。

- **第1段（ウォッチ内 / スマホ内ルール拡張）**: 既存の CommandRouter の純粋ロジックを拡張し、純粋な言い回し揺れ（ストップウォッチの「タイム計って」「計測開始」等、タイマーの「N分測って」「鳴らして」等、アラーム、時刻、日付、電池、ライト）を判定境界を壊さずに網羅。
- **第2段（スマホ内小型分類器）**: ルール判定が AskBackend になった発話に対し、スマホ側 core の純粋 Kotlin 実装（文字 2〜3 gram ＋ ロジスティック回帰級）で分類。新規依存なし。重みは assets/ソースに同梱。判定サービス実契約（#342）の閾値 0.80 を適用し、高信頼・決定的パース成功時のみ即実行。低信頼・曖昧発話は棄権して判定待ちキューへ。
- **遅延判定接続・キュー（phone）**: 棄権分を永続キュー（CompanionHubStore 拡張）へ入れ、Tasker 連携 broadcast（`io.github.centervil.watchassistant.action.TAILNET_ON_REQUEST` / `TAILNET_RESTORE_REQUEST`）で tailnet を一時オン。判定サービス（`POST {decisionBaseUrl}/v1/decide`, `profile: "voice_action"`, Bearer token）へ接続。4xx は再試行せず record+通知、429/5xx はバックオフ再試行、10分超過は記録＋通知で停止（投げ込みしない）。
- **時間敏感操作の発話時刻補正**: タイマー（残り秒数算出、<=0なら記録）、ストップウォッチ開始（遅延大は自前フォールバック）、アラーム、クエリ等で遅延を判定。
- **プロビジョニング拡張**: `CompanionSettings` に `decisionBaseUrl` / `decisionToken` 追加。PROVISION broadcast 拡張で decision のみコード検証付き受入。トークン非ログ出力。
- **前景起動禁止**: コンパニオンからの不要な Activity 起動禁止（manifest 不変条件テスト）。

## 2. 第1段: ウォッチ内ルール拡張
- `CommandRouter` および関連純粋ロジックを拡張し、以下の揺れを追加:
  - ストップウォッチ: 「タイム計って」「計測開始」「計測止めて」「ラップ」のほか「計って」単独は文脈なしで除外（時間指定はタイマー）。
  - タイマー: 「N分計って」「N分測って」「N分たったら鳴らして」「N分後に起こして」「タイマーN分」「N分のタイマーかけて」。
  - アラーム: 「N時にアラームかけて／セットして／鳴らして」「N時に起こして」。相対指定はタイマー優先。
  - 時刻 / 日付 / 電池 / ライトの多様な言い回し。他端末・寿命・部屋照明等の除外は維持。

## 3. 第2段: スマホ内小型分類器と重み同梱
- クラス: `timer`, `alarm`, `stopwatch`, `time`, `date`, `battery`, `flashlight`, `other`。
- 実装: `core/SmallClassifier.kt`（純粋 Kotlin、文字 2〜3 gram + ロジスティック回帰、新規依存なし）。重みデータは `core/src/main/resources/` または Kotlin コード内に定数/アセットとして同梱（数百KB級）。
- 生成スクリプト・学習データ: `core/scripts/train_small_classifier.py`（標準ライブラリ）に合成日本語フレーズによる学習・評価スクリプトを置き、再現手順を記述する。
- 閾値・測定結果: 検証フレーズ（言い換え＋紛らわしい負例）で測定した精度・棄権率を本設計書および PR 本文に記録する。誤実行（別クラスを高信頼で実行）を最優先で抑えるため、閾値は **0.80** に固定する。

## 4. 判定待ちキューと tailnet 一時オン・判定サービス接続
- **CompanionHubStore 拡張**:
  - 項目: `requestId`, `source`, `text`, `utteredAtEpochMs`, `attempts`, `nextAttemptAt`, `deadline`（10分）。
- **Tasker 連携 broadcast**:
  - キューに項目が入った際に `io.github.centervil.watchassistant.action.TAILNET_ON_REQUEST` を発行。
  - キューが空になったら `io.github.centervil.watchassistant.action.TAILNET_RESTORE_REQUEST` を発行。
- **判定サービス契約（#342 実契約）**:
  - Endpoint: `POST {decisionBaseUrl}/v1/decide`
  - Headers: `Authorization: Bearer <token>`, `Content-Type: application/json`
  - Request: `{"profile": "voice_action", "text": "<text>"}`
  - Response (200): `{"profile": "voice_action", "choice": "<choice>", "confidence": 0.93, "probabilities": {...}, "elapsed_ms": ...}`
  - Choice map: `set_timer`, `set_alarm`, `stopwatch_start`, `stopwatch_stop`, `stopwatch_resume`, `stopwatch_reset`, `stopwatch_status`, `query_time`, `query_date`, `query_battery`, `open_flashlight`, `other`。
  - 判定ロジック:
    - `choice != "other"` かつ `confidence >= 0.80` かつ決定的パース成功 → 即実行（時刻補正適用）。
    - `choice == "other"` または `confidence < 0.80` → `dispatch`（既存 `/api/chat` で Muse へ投げ込み）。
    - パース不能な action choice → `record`（記録のみ、投げ込みしない）。
    - エラー処理: `401/403/400/413` は再試行せず record ＋通知。`429/502/503/504`・接続失敗・タイムアウトは期限内バックオフ再試行。期限（10分）超過は記録＋通知で停止し投げ込みしない。
- **モック判定サーバ (`backend/mock_decision_server.py` または既存拡張)**:
  - profile / choice / confidence 形式を返すモックサーバを実装し、unittest を追加。

## 5. 時間敏感操作の発話時刻補正
- タイマー: 残り秒数 = 指定秒数 - (実行時刻 - 発話時刻)。残 `<= 0` なら実行せず記録。
- ストップウォッチ開始: 遅延が大きい場合は自前フォールバック（閾値 3000ms 等を定数化）。
- アラーム: 予定時刻を過ぎていたら実行せず記録。
- クエリ（時刻・日付・電池・ライト）: 遅延が 60 秒超なら実行せず記録。

## 6. プロビジョニング拡張
- `CompanionSettings`: `decisionBaseUrl`, `decisionToken` 追加。
- `ProvisioningManager` / `ProvisioningReceiver`: 既存 `PROVISION` broadcast 拡張。extras `decision_url` / `decision_token` を受け付ける。コード発行条件は「backend未設定 または decision未設定」に拡張。トークンをログに出さない。

## 7. 前景起動禁止・Manifest 不変条件
- コンパニオンからの不要な Activity 起動がないことを ManifestConfigTest で固定。

## 8. テスト・検証計画
- core JUnit テスト追加（ルール拡張、小型分類器閾値・棄権、キューポリシー、時間補正、判定サービスパーサー）。
- モック判定サーバの unittest。
- PR 作成・CI 合格確認。
