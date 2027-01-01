# タスクリスト (Tasks): Decision 1 判定サービス (#342)

- [x] 設計文書作成 (`docs/issues/342/requirements.md`, `design.md`, `tasks.md`)
- [x] 単体テスト先行作成 (`apps/infra/decision-service/tests/test_server.py`) と Red 確認
- [x] 判定サービス本体実装 (`apps/infra/decision-service/server.py`) とテスト Green 確認
- [x] コンテナ・デプロイ資材実装 (`Dockerfile`, `docker-compose.yml`, `.env.example`, `callers.example.json`, `deploy/*`, `deploy/systemd/*`, `README.md`)
- [x] `provision-callers.py` テスト追加 (`tests/test_provision_callers.py`) と全テスト通過確認
- [x] CI ワークフロー作成 (`.github/workflows/decision-service.yml`)
- [x] 構成検証（`unittest`、Python 構文検査、シェルスクリプト構文検査、Compose YAML 構文確認、機密値非混入確認）と開発ログ記録 (`development_logs/2027-01-01-issue-342-session-1.md`)
  - 注: 作業環境上に `docker` CLI が未導入のため、`docker compose config` 実コマンドおよび実コンテナビルドはローカル未検証（GitHub Actions および OCI デプロイ先で検証対象）。
- [x] 第2段: `apps/unified-pwa/server.py` の `watch`/`earbuds` 判定を Decision 1 判定サービス経由へ統合（Config/決定的パース/`enforce`/`shadow`/`off`）
- [x] 第2段: `apps/unified-pwa/deploy/README.md` 環境変数表追記
- [x] 第2段: `apps/unified-pwa/tests/test_server.py` 単体テスト追加（TDD Red→Green）および既存テスト全通過確認
- [x] 第2段: 開発ログ記録 (`development_logs/2027-01-01-issue-342-session-2.md`)

- [x] QAブロッカーB2: `deploy/install.sh` の接続先URLを `$CONFIG_DIR/url`（`$bind_ip` と `$PORT`）へ書き出すよう修正し、実行テストを追加 (`tests/test_install_script.py`)
- [x] QAブロッカーB1: 静的配信証拠での404は本PR差分起因でないことを実測で反証（サーバ起動時 `/api/state` 200、静的配信時 404 を再現。PR #344 コメント）。
