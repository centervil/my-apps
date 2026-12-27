# Design: Issue #263 Duet 3用DeXランチャー

## 1. 配置と構成

`apps/tools/dex-launcher/` に Python 標準ライブラリのみで実装する。
pytest は既存 pyproject に無いため、テストは標準 unittest で書く。

```text
apps/tools/dex-launcher/
├── dex_launcher/
│   ├── core.py      # 純粋ロジック（表示選択・状態遷移・判定）
│   ├── adapters.py  # adb / scrcpy / xdotool アダプタ（差し替え可能）
│   ├── app.py       # オーケストレーション（DexLauncher）
│   └── __main__.py  # CLI: run / version / update
├── tests/           # unittest（デグレ事例を固定）
├── scripts/
│   ├── install.sh               # 初回配置（1回だけ）
│   └── dex-launcher-update.sh   # 自動更新
└── dex-xreal.desktop
```

将来のスーパーアプリからは `DexLauncher` をライブラリとして使い、
`on_phase` コールバックで状態表示を受け取る。CLI はその薄い入口。

## 2. ロジックの切り出し

外部コマンドに触るのは adapters だけ。判定はすべて core の純粋関数・
状態クラスに置き、スタブなしでテストできる。

- `select_display`: 内蔵 (id=0) 以外で最も横幅が大きい表示。
  UltraWide 3840x1080 でも選べるよう解像度では絞らない
- `DisplayTracker`: 稼働中の表示 id 変更は2回連続で見えてから採用
  （一時表示の点滅で再起動を繰り返さない）。初回は即採用
- `LauncherState`: 窓が出る前は無期限に待つ。出た窓が猶予（6秒）を超えて
  不在なら終了、その間に再押下の合図があれば開き直す
- 二重起動はロックファイルの PID 生存で判定し、既存プロセスへ
  再押下ファイルで合図を送る
- 音声切り戻し判定（usb_headset 検出）とタップ座標計算も純粋関数

窓の前面化は scrcpy 起動後に xdotool `windowactivate` を試みる
（無い環境では何もしない）。キーボード方式は環境変数 `DEX_KEYBOARD`
で切り替え可能とし、既定は実績のある uhid。sdk + prefer-text は
M・U キー対策として実機検証後に既定を切り替える。

待機状態の表示は UI を持たないため、状態ファイル
`/tmp/xreal-dex-state` への書き出しと `on_phase` コールバックのみ。
トースト表示はスーパーアプリ側の責務とする。

## 3. 自動更新デプロイ

実機（Duet 3 Crostini）側が新しい版を拾って更新する。

- 配置先 `~/.local/share/dex-launcher/` に `versions/<version>-<sha>/`
  として各版を置き、`current` シンボリックリンクで現行版を指す。
  `VERSION` ファイルに現行バージョンを記録する
- 起動時に `dex-launcher-update --check-and-apply` を実行し、
  my-apps の main から sparse-checkout で対象パスだけ取得する。
  新版は unittest を通った場合のみ有効化し、失敗時は現行版のまま
  起動を続ける（更新失敗で使えなくならない）
- 更新が適用されたら新版で再実行する。`DEX_LAUNCHER_NO_AUTO_UPDATE=1`
  で無効化できる
- ロールバックは `dex-launcher update --rollback` で前の版へ戻す
- 初回だけ `scripts/install.sh` を手動実行する。以後は自動更新のみで、
  実機のファイルを直接編集しない

前提: 実機から my-apps リポジトリへ git で到達できること
（SSH 鍵または認証済み https）。到達できない場合は更新を諦めて
現行版で起動する。

## 4. CI

`.github/workflows/ci.yml` に `dex-launcher-test` ジョブを追加し、
unittest を必須にする。既存ジョブは変更しない。

## 5. ログ・トレース・トースト（2026-12-27 追加）

- 構造化ログ: 全イベント（起動、更新確認、状態遷移、接続先発見、
  表示観測、scrcpy 起動、音声切り戻し、終了、エラー）を JSON Lines で
  `~/.local/state/dex-launcher/dex-launcher.jsonl` に常時ダンプ。
  1MB×3ファイルでローテーション。個人情報・シリアルは書かない。
  書き込み失敗で本体は止めない
- トレース: `dex-launcher trace` で直近ログ＋環境情報＋表示一覧・
  窓一覧の生出力を1ファイルにまとめる。不具合時はこのファイルを渡す
- フィクスチャ再生: トレースはセクション形式で記録し、テストで
  読み戻して core のパーサに再生できる。実機トレースを
  `tests/fixtures/` に置けば回帰テストになる
- トースト: 待機状態は notify-send で小さく通知する（ChromeOS の
  通知として出る）。無い環境では何もしない。同じ文言は連打しない。
  大きな窓は作らない。将来スーパーアプリ側で表示する場合は
  on_phase コールバックに差し替える


接続先情報は個人環境の情報のため、コードにハードコードせず、実機の `~/.config/dex-launcher/config.json` にだけ保存する（リポジトリに入れない）。初回は `dex-launcher setup` で登録する。

## 6. スマホ再発見（LAN IP 変更対応、2026-12-27 追加）

- 接続先 IP はローカル設定ファイルにだけ保存するが、DHCP で変わりうる
- setup 時（既存設定では次回接続成功時）に端末識別子（ro.serialno）を
  ローカル設定ファイルに記録する。リポジトリ・ログには入れない
- 設定 IP で繋がらなければ同一サブネット（/24）の生存ホストを
  ポート走査し、adb connect できた候補を識別子照合で判定する。
  未ペアリング端末は shell が通らず識別子が取れないため掴まない。
  設定 IP が別端末に割り当てられていた場合も不一致として掴まない
- 一致したら設定ファイルの IP を更新する。走査は重いため初回と
  12回ごとに間引き、待機中はトースト（「スマホを探し直しています…」）
  とログで状態を示す
- 識別子照合・候補選択・サブネット列挙は core の純粋関数、
  走査と adb は adapters に置く

## 待機キャンセルとタイムアウト（2026-12-27）

- 待機中（スマホ待ち・探し直し・表示待ち）の再押下はキャンセルとして
  終了する。窓表示中の再押下は従来通り、閉じた後の開き直し用に残す
  （フェーズで意味を変えるトグル）
- 待機タイムアウトは既定10分。設定ファイル `wait_timeout_seconds` /
  環境変数 `DEX_WAIT_TIMEOUT_SECONDS` で変更可能、0以下で無効。
  窓が出たら期限をリセットする
- トースト文言に「（もう一度押すと終了）」を含め、ログに
  cancel / timeout イベントを記録する
