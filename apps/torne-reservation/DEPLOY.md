# デプロイ・復旧・停止スイッチ手順 (#333)

**前提ゲート: `docs/issues/333/security.md` のブロッカー8件が満たされ、
QA判定とセキュリティ判定を通るまで Funnel を有効化しない。**
この手順書の実行（本番公開）は、本人操作前提（Google OAuthクライアント作成、
tailnet funnelポリシー、TH80 Wi-Fi接続）が揃ってから行う。

## 構成

- 公開層: OCI上のコンテナ（`docker-compose.yml`）。ホストのポートは開けない。
  Tailscaleサイドカーと同じネットワーク名前空間で動き、公開はFunnel経由のみ
- 中継: TH80上の `relay.py`。tailnetアドレスでのみ待ち受け、公開層からの
  HMAC署名付きリクエストだけを受ける。PS3へ届くのは中継だけ
- スマホ: ブラウザ（PWA）。Fire TV: `firetv/` のWebViewラッパーAPK

## 秘密の準備（リポジトリに入れない、権限600の .env）

| 変数 | 内容 |
|---|---|
| `PUBLIC_BASE_URL` | Funnelの安定URL（例 `https://example.ts.net`） |
| `GOOGLE_CLIENT_ID` | Google OAuthクライアントID（秘密ではない。シークレットは不要） |
| `GOOGLE_ALLOWED_SUBS` | 許可するGoogle `sub`（カンマ区切り） |
| `SESSION_SECRET` | セッションCookie署名鍵（32バイト以上の乱数） |
| `FIRETV_TOKEN_HASHES` | `端末名:sha256hex`（カンマ区切り） |
| `RELAY_URL` | 中継のtailnet URL（例 `http://100.x.y.z:8319`） |
| `RELAY_SHARED_SECRET` | 公開層⇔中継の共有秘密（両側同値） |
| `TS_AUTHKEY` | 公開ノード用Tailscale認証キー（タグ付き・使い捨て推奨） |

中継側（TH80）: `RELAY_SHARED_SECRET`（同値）、`RELAY_BIND_HOST`（tailnet
アドレス）、`PS3_HOST`、`PS3_FTP_USER`、`PS3_FTP_PASSWORD`、
`PS3_WAKE_COMMAND`（Bluetooth偽装起動ヘルパーのJSON配列）。
TH80がPS3のLANへ未接続の間は `PS3_TRANSPORT=ssh`＋`PS3_SSH_TARGET` 等で
踏み台経由にする（詳細は `TH80_RELAY.md`）。Wi-Fi接続後は
`PS3_TRANSPORT=direct` に戻す。

秘密は認証情報台帳へ登録し、年1回＋侵害疑い時にローテーションする。
共有秘密は公開層と中継の両方を同時に替える。

## Google OAuthクライアント（本人作業）

1. Google Cloud Console で OAuth クライアント（ウェブ）を作成し、
   承認済み JavaScript 生成元に `<PUBLIC_BASE_URL>` を登録する
   （リダイレクトURIとクライアントシークレットは不要。ログインは
   Google Identity Services のIDトークンをサーバー側で検証する）
2. クライアントIDを `.env` の `GOOGLE_CLIENT_ID` へ入れて再起動する
3. 家族の各アカウントで一度ログインを試み、監査ログの `auth_denied` に
   残った `sub` を `GOOGLE_ALLOWED_SUBS` へ登録して再起動する
   （メールアドレスでは照合しない）

## tailnet ACL（公開ノードの到達先を中継1ポートに限定）

ポリシーにタグとFunnel属性、到達制限を入れる（例。実アドレスは書かない）:

```jsonc
{
  "tagOwners": { "tag:torne-public": ["autogroup:admin"] },
  "nodeAttrs": [
    { "target": ["tag:torne-public"], "attr": ["funnel"] }
  ],
  "acls": [
    // 公開ノード → TH80の中継ポートのみ。それ以外は既定拒否のまま
    { "action": "accept", "src": ["tag:torne-public"],
      "dst": ["<TH80のtailnetアドレス>:8319"] }
  ]
}
```

### ACL実効検証（デプロイ時に必須）

公開層コンテナ内から次を確認し、結果を記録する:

- サイドカーがカーネルモードで動いている（`tailscale status --json` の
  `TUN: true`、`tailscale0` インターフェースあり）。ユーザースペース
  モード（`TS_USERSPACE` 未設定時の既定）だと通信がホストのidentityで
  出て、tag:torne-public のACLが効かない（2027-01-02実測）
- 送信元アドレスが公開ノード自身のtailnetアドレスである

- 中継ポート（8319）へ接続できる
- TH80の他ポート（SSH等）へ接続できない
- 他のtailnetノードへ接続できない
- 宅内LANアドレスへ接続できない

1つでも想定外に届いたらFunnelを有効化せず、ACLを直して再検証する。

## デプロイ手順

1. OCIでリポジトリを取得し、`apps/torne-reservation/` に権限600の `.env` を置く
2. `docker compose build && docker compose up -d`
3. tailnet内から公開層へ到達し、未認証で何も返らないこと（401）、
   GoogleログインとFire TVトークンが通ることを確認
4. ACL実効検証（上記）
5. 中継（TH80）を起動し、番組表キャッシュと予約の往復を確認
6. **ここまで通ってから** Funnel を有効化:
   `docker compose exec tailscale tailscale funnel --bg 8318`
7. 外部ネットワーク（スマホのモバイル回線）からログインと予約を確認

自動更新: イメージ再ビルド＋テスト通過後に `docker compose up -d` で
入れ替える。月1回のベースイメージ更新（Dockerfileのdigest更新）と、
重大脆弱性時の臨時更新を行う。更新が止まっていないことを月次で機械確認する。

## 停止スイッチ（2種、独立）

1. 公開停止: `docker compose exec tailscale tailscale funnel --https=443 off`
   （または `docker compose stop`）
2. 中継受付停止: TH80の中継データディレクトリに `RELAY_STOP` ファイルを作る
   （公開層を信用しない遮断。予約・起動要求を503で拒否する）

半年に1回、実際に止めて戻す訓練をする。

## 侵害疑い時の初動

1. 停止スイッチ1で公開を止める
2. 停止スイッチ2で中継を遮断する
3. 全セッション失効（公開層データの `sessions.json` を空にする）、
   Fire TVトークン全失効（`FIRETV_TOKEN_HASHES` を空にする）、
   `SESSION_SECRET` と `RELAY_SHARED_SECRET` をローテーション
4. 監査ログ（公開層 `audit.log`、中継 `relay_audit.log`）で影響範囲を確認。
   不正な予約があれば取り消す。削除機能がないため録画は無事なはず
5. クリーンなイメージで再デプロイし、ACL実効と認証を再検証してから公開再開

## バックアップと復旧

- 公開層データ（予約キュー、監査ログ）と中継データ（ジョブ、監査ログ）は
  日次バックアップ。EPGキャッシュは再取得可能なので対象外
- 構成はコード化済み（compose、ACL、手順書）。公開層は再デプロイで復元できる
- 復元確認: バックアップから予約キューを戻し、状態表示が一致することを確認

## モニタリング

- 死活: OCI側タイマーで公開URLと中継疎通を定期確認（Actionsの高頻度
  ポーリングはしない）。落ちたら Discord #要対応 へ投稿し、対応待ち台帳に
  登録して復旧まで担い、解決投稿で閉じる
- セキュリティイベント: 認証失敗の急増（監査ログの `auth_failure`）、
  許可外アカウントの試行（`auth_denied`）、中継の署名失敗
  （`relay_auth_failure`）を検知して同じ経路で通知
- 日次サマリーに「認証失敗 n件・予約 n件・異常なし/あり」を含める
- 脆弱性スキャン: `.github/workflows/torne-security-scan.yml`（週次＋PR時）、
  Dependabot有効化済み

## QAゲートの画面証拠
- 本アプリは中央QAゲートのTier2撮影対象（`.qa/apps.yaml`宣言）。
  PRでは全画面撮影＋目視判定が入り、撮影に失敗した場合は判定不能で止まる。
