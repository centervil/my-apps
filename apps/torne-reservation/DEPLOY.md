# トルネ録画予約アプリ デプロイ・運用手順書 (DEPLOY.md)

## 1. 概要
本アプリ（`apps/torne-reservation/`）は上のコンテナ（公開層）および Tailscale Funnel により安全に外部公開し、中継層（TH80）経由でPS3＋トルネの録画予約を行うシステムである。
- **実機・デプロイ・DR符号化は未検証**。
- 公開層コンテナとTailscaleサイドカーを稼働させ、宅内へのinboundポート開放は行わない。

---

## 2. 初回デプロイ手順

### 2.1. Google OAuthクライアント作成
1. Google Cloud Consoleでプロジェクトを作成し、OAuth同意画面を設定。
2. ウェブアプリケーション用OAuthクライアントIDを作成。
3. リダイレクトURIに `https://<your-ts-net-name>.ts.net/` を登録。
4. クライアントIDとシークレットを控える。

### 2.2. Tailscale Funnel用 ACL設定
TailnetのACL設定で、Funnel属性を有効化する。
```json
{
  "acls": [
    { "action": "accept", "src": ["*"], "dst": ["tag:torne-server:443"] }
  ],
  "nodeAttrs": [
    {
      "target": ["tag:torne-server"],
      "attr": { "funnel": ["https://*:443"] }
    }
  ]
}
```
※ 公開ノードから tailnet 内へは中継ポート以外届かない制限を保持する。

### 2.3. 環境変数設定 (.env)
環境変数ファイルを作成する（リポジトリには含めないこと）。以下の example 形式を参照すること。
```env
GOOGLE_WHITELIST=user1@example.com,user2@example.com
FIRETV_TOKENS=example-token-hash-or-secret-xyz
TS_AUTHKEY=tskey-auth-example-...
```

### 2.4. コンテナ起動
```bash
docker compose up -d
```

### 2.5. Fire TVへのサイドロード
`FIRETV_APK.md` の手順に従い、Android WebViewラッパーAPKをビルドして `adb install` する。

---

## 3. 更新手順
1. ソースコードの変更をgit pull。
2. コンテナイメージの再ビルドと再起動:
   ```bash
   docker compose build --no-cache
   docker compose up -d
   ```

---

## 4. 障害時復旧 & キルスイッチ (停止スイッチ)

### 4.1. PS3無応答時の復旧
PS3およびwebMANがフリーズ・無応答の場合：
- 画面上に「本体の電源ボタンで再起動が必要」と状態が明示されます。
- 現地に赴き、PS3本体の電源ボタンを長押し強制終了後、再起動してください。

### 4.2. 緊急停止スイッチ (キルスイッチ)
システムを即時停止またはアクセス遮断する場合：
1. **公開層の完全停止**:
   ```bash
   docker compose down
   ```
2. **Tailscale Funnelの強制オフ**:
   Tailscale管理コンソールまたはCLIからFunnelを無効化 (`tailscale funnel off`)。

---

## 5. 運用上の注意
- 削除機能は一切搭載していません（鍵付き録画を守るため）。
- 再生操作は非要件です。
