# dex-launcher

Duet 3 + スマホ + XREAL 1S の DeX 操作画面ランチャー。UI なし、
ライブラリ + CLI。Python 標準ライブラリのみ。設計は
`docs/issues/263/` を参照。

## 使い方

```bash
dex-launcher run       # 起動（自動更新チェック付き）
dex-launcher version
dex-launcher update    # 手動更新
dex-launcher update --rollback
```

環境変数: `XREAL_PHONE_IP`（既定 192.168.11.4）、`XREAL_PHONE_ADDR`、
`DEX_KEYBOARD`（uhid / sdk）、`DEX_LAUNCHER_NO_AUTO_UPDATE=1`。

## 初回配置（実機）

```bash
bash scripts/install.sh
```

以後は起動時に自動更新される。実機のファイルを直接編集しない。

依存: `fonts-ipafont-gothic`（待機トーストの日本語表示。
Duet 3 の Crostini には通知サービスが無いため、トーストは
tkinter 小窓で出す）。`libnotify-bin` は任意（通知サービスのある
環境ではそちらを使う）。

## テスト

```bash
python3 -m unittest discover -s tests -v
```
