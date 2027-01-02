# Requirements: Issue #346 分類器改善ループ v0.7.0

親 #298/#343。ウォッチ・スマホ間音声アシスタントにおける小型分類器の自動改善ループ（記録 → バックエンド監査 → 学習データ化 → 再学習 → 検証ゲート → 配布可否判定）を実装する。

## 目的・背景
- 第2段スマホ内小型分類器（SmallClassifier）の精度維持・向上を自動化し、人的労力をかけずに、未処理記録が20件以上溜まった時にだけループを回す（件数駆動。時間駆動の定期実行と空振り報告はしない）。
- ユーザーフィードバック入力を期待せず、背景処理で完結させる。
- PII、実発話、実アドレス、秘密情報をリポジトリ・ログ・PRに一切残さない。

## 要件定義

### 1. 記録（スマホコンパニオン、背景のみ）
- ThreeStageGateを通った全発話（実行・棄権とも）を監査記録としてスマホ内キューに保存する。
- 記録項目: `requestId`, `source`, `text`, `classifierLabel`, `confidence`, `executedAction`（実行した動作種別 or null/abstained）, `utteredAt`。
- 補助情報: 次の発話が60秒以内に来たら前記録に `followupWithin60s=true` を付与する（必須ではない）。本文は追加しない。
- キューはアプリ専用領域、最大500件・30日で自動削除（既存CompanionHubStoreの流儀に合わせる）。
- backend URL設定済みなら背景で `POST /api/classifier-audit/records` へバッチ送信し、成功分をキューから削除する。失敗時は保持して次回再送。画面は一切出さない。
- 既存のbackend接続情報（URL/トークン）を再利用し、新しい秘密を埋め込まない。

### 2. 受け口（apps/unified-pwa/server.py）
- エンドポイント: `POST /api/classifier-audit/records`
- バッチ検証（件数・文字数上限、型）、`requestId`で重複排除、非公開データ領域のJSONLへ追記。
- 90日超・上限超過分を自動削除。ログに発話本文を出さない（件数のみ）。
- 既存の認証・公開範囲を広げない（tailnet前提の現行受け口と同じ扱い）。新しい公開面を作らない。
- テスト追加（検証、重複、保持期間削除、本文非ログ）。

### 3. 監査・再学習パイプライン（apps/tools/watch-assistant/tools/classifier/improvement_loop.py、stdlibのみ）
- 入力: 記録JSONL（非公開パスを引数で受ける）、状態ファイル（監査済みrequestId等、非公開）。
- 監査: 既存判定サービス `POST /v1/decide` (`profile=voice_action`) を呼び出す。URL/トークンは環境変数 `DECISION_SERVICE_URL` / `DECISION_SERVICE_TOKEN`（値をログ・報告に出さない）。
- 選択肢（choice）を分類器ラベルへ写像: `set_timer`→`timer`, `set_alarm`→`alarm`, `stopwatch_*`→`stopwatch`, `query_time`→`time`, `query_date`→`date`, `query_battery`→`battery`, `open_flashlight`→`flashlight`, `other`→`other`。
- 学習データ化: 監査 `confidence >= 0.90` のみ採用。実行動作と監査ラベル不一致は負例として重み付け（複製上限あり）、一致・棄権からの正例も上限付きで採用。曖昧は捨てる。
- 再学習: 既存 `train_classifier.py` の合成データ＋採用例で候補モデルを学習。`train_classifier.py` を再利用可能な形に refactor（既存の再生成手順と測定表を壊さない）。
- 検証ゲート: 固定held-out 28件で旧モデルと比較。誤実行が増えたら不採用、正しく実行できる件数が減ったら不採用。採用例が閾値（既定20件）未満なら「変化なし」で重みを書き換えない。
- 出力: 件数だけのレポート（JSON/Markdown、発話本文なし）: 記録数、監査数、採用数、負例数、ゲート結果、配布可否。`--apply` 指定時かつゲート通過時のみ `SmallClassifierWeights.kt` を書き換える。
- 合成証明モード: `--synthetic-demo` で、合成記録＋モック監査（フィクスチャ）で一巡し、ゲート判定まで出ることをテストで固定。実ネットワーク・実キー不要。
- テスト追加（写像、曖昧棄却、負例重み、ゲート不採用、変化なし、レポート本文なし）。

### 4. 正規化不一致の修正
- 学習側NFKCと推論側（`JapaneseTimeParser.normalize` ＋ `SmallClassifier`）の不一致を解消。Kotlin側でNFKC相当（`java.text.Normalizer`）を適用し、半角カナ等のテスト追加。重み再生成し、held-out測定が悪化しないこと。

### 5. ウォッチAPKへの重み同梱
- `SmallClassifier`/`Weights` がcore経由でwearに入る影響を確認。影響をdesignに記録する。

### 6. バージョン・ドキュメント
- 次リリース v0.7.0（`versionCode 700`、既存タグ規則通り）。
- `docs/issues/346/` に `requirements.md`, `design.md`, `tasks.md` を作成。件数駆動hookの手順書をdesignに記載。
