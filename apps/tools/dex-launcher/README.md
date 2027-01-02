# dex-launcher

Duet 3 + スマホ + XREAL 1S の DeX 操作画面ランチャー。UI なし、
ライブラリ + CLI。Python 標準ライブラリのみ。設計は
`docs/issues/263/` を参照。

## 使い方

```bash
dex-launcher setup     # 初回セットアップ（接続先をローカル設定に保存）
dex-launcher run       # 起動（自動更新チェック付き）
dex-launcher version
dex-launcher update    # 手動更新
dex-launcher update --rollback
dex-launcher serve     # 統合アプリPWA用の受け口（localhost:8318）
```

接続先情報（スマホの LAN IP 等）は個人環境の情報なので、コードには
書かず、実機の `~/.config/dex-launcher/config.json` にだけ保存する。
この設定ファイルはリポジトリに入れない。未設定のまま起動すると
「未設定です」と表示して終了する。

スマホの LAN IP が DHCP で変わっても、同一サブネットを走査して
探し直す。判定は端末識別子（ro.serialno）の照合で、setup 時（または
次回接続成功時）にローカル設定ファイルへ記録する。未ペアリング端末は
adb shell が通らず識別子が取れないため掴まない。見つけたら設定
ファイルの IP を新しいものに更新する。

待機中（スマホ待ち・表示待ち）にアイコンをもう一度押すとキャンセル
して終了する。窓表示中の再押下は従来通り、閉じた後の開き直しに使う。
待機が10分を超えたらトーストで知らせて終了する（設定ファイルの
`wait_timeout_seconds` か環境変数 `DEX_WAIT_TIMEOUT_SECONDS` で変更可能、
0以下で無効）。

環境変数での上書きも可能: `XREAL_PHONE_IP`、`XREAL_PHONE_ADDR`、
`DEX_KEYBOARD`（uhid / sdk）、`DEX_LAUNCHER_NO_AUTO_UPDATE=1`、
`DEX_LAUNCHER_CONFIG`（設定ファイルのパス）、
`DEX_WAIT_TIMEOUT_SECONDS`（待機タイムアウト秒）。

## 初回配置（実機）

```bash
bash scripts/install.sh
```

以後は起動時に自動更新される。実機のファイルを直接編集しない。
配置後は一度だけ `dex-launcher setup` でスマホの IP を登録し、
必要なら adb ペアリングを行う。

依存: `fonts-ipafont-gothic`（待機トーストの日本語表示。
Duet 3 の Crostini には通知サービスが無いため、トーストは
tkinter 小窓で出す）。`libnotify-bin` は任意（通知サービスのある
環境ではそちらを使う）。

## テスト

```bash
python3 -m unittest discover -s tests -v
```

## 統合アプリPWAからの起動

`dex-launcher serve` は 127.0.0.1:8318 で待ち受ける小さな受け口。
統合アプリPWA「Museホーム」が Duet 3 上で開かれたとき、受け口へ
届けばヘッダーに「DeX接続」ボタンが出る。押すと `dex-launcher run`
を起動する（待機中の再押下＝キャンセル、表示中の再押下＝開き直し、
という従来の意味のまま）。状態は `GET /status` で返る。

- Origin は `https://*.ts.net` と localhost 系だけ許可。任意の
  Webサイトからは起動できない。
- 受け口は install.sh が自動起動（~/.config/autostart）に登録する。
  自動更新で版が変わっても、動いている受け口は次回 Crostini 起動
  まで旧版のまま（起動する本体は常に最新版）。
- ポート変更は環境変数 `DEX_LAUNCHER_AGENT_PORT`（PWA側は 8318 固定）。
