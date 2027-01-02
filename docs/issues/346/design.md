# Design: Issue #346 分類器改善ループ v0.7.0

親 #298/#343。ウォッチ・スマホ間音声アシスタントにおける小型分類器（SmallClassifier）の自動改善ループを設計する。

## 全体アーキテクチャ

1. **記録収集（スマホコンパニオン）**
   - `ThreeStageGate`を通った全発話（実行・棄権）を `CompanionHubStore` 内の監査記録キュー（最大500件、30日期限）に保存。
   - バックエンドURL設定済みの場合、背景で `POST /api/classifier-audit/records` へバッチ送信。成功分をキューから削除。
   - PIIや発話本文はログに出さない。

2. **受け口（Unified PWA server.py）**
   - `POST /api/classifier-audit/records`: バッチ検証（件数・文字数上限、型）、`requestId`で重複排除、非公開領域のJSONLへ追記。
   - 90日超・上限超過分を自動削除。ログに発話本文を出さない（件数のみ）。新規公開面なし。

3. **監査・再学習パイプライン（`improvement_loop.py`）**
   - 非公開の記録JSONLを入力とし、環境変数 `DECISION_SERVICE_URL` / `DECISION_SERVICE_TOKEN` を用いて既存判定サービス `POST /v1/decide` (`profile=voice_action`) で監査。
   - 監査 `confidence >= 0.90` を採用。不一致を負例として重み付け。
   - 固定 held-out 28件で検証ゲート（誤実行増不可、正解減不可、採用例数 >= 20件）。
   - `--apply` 指定時かつゲート通過時のみ `SmallClassifierWeights.kt` を更新。 `--synthetic-demo` による合成証明モード完備。

4. **正規化不一致の解消**
   - Kotlin側で `java.text.Normalizer.Form.NFKC` を適用し、PythonのNFKC正規化と完全に一致させる。半角カナ等のテストを追加。

5. **ウォッチAPKへの重み同梱に関する影響評価**
   - `SmallClassifier` は `core` モジュールに属し、`wear` および `phone` から参照される。重みデータ（`SmallClassifierWeights.kt`）は軽量テキストチャンク（約87KB）であり、Wear OSアプリのバイナリサイズおよびメモリに悪影響を与えないため、モジュール分割を行わずにそのまま同梱を維持する。

6. **週次ジョブ運用手順（Muse向け）**
   - OCI（またはローカルストレージ）から記録JSONLを取得。
   - `python3 apps/tools/watch-assistant/tools/classifier/improvement_loop.py --records <非公開記録JSONL> --state <非公開状態JSON> --apply` を実行。監査は既存判定サービス集約（secondaryキー、無料枠）経由で、新規公開面・課金経路なし。
   - レポート（件数のみ、本文なし）を確認し、ゲート通過時のみ git commit / PR作成へ進む（「変化なし」の場合も報告）。

## Actions見積り・ロールバック

- 定期実行はGitHub Actionsを使わない（Muse週次ジョブ）。Actions 0分/月。CIは関連変更時のみ（watch-assistant / unified-pwa の既存ワークフロー）。
- 悪化時は旧重みへ戻す: git履歴から直前の `SmallClassifierWeights.kt` を復元し、通常の署名配布経路で再配布する。
- 保存場所・保持期間: スマホ内キュー最大500件・30日、OCI受け口の非公開データ領域90日・最大5000件。実発話を公開リポジトリに入れない。
