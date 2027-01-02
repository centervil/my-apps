# ログイン前画面の撮影証拠（2027-01-03、PR #393）

中央QAゲートの証拠パックは認証後画面のみを撮影するため、修正対象の
ログイン前画面は別途撮影した。

## 方法

実サーバー（`apps/torne-reservation/server.py`）をローカル起動し、
実GISスクリプト（`accounts.google.com/gsi/client` の実物、取得元のみ
ローカル差し替え）で描画。未認証状態（`/api/state` が401）で
ログイン前画面を表示し、headless Chromiumで撮影した。

## 結果

- スマホ 390x844: 巨大グラデーション画像なし。Gロゴ付き
  「Sign in with Google」ボタンがカード内に正常表示。
  はみ出し・重なりなし
- PC 1280x900: 同上。本人スクリーンショットと同じPC幅で再発なし
- Fire TV 1920x1080: 同上
- 描画失敗時（GISスクリプト欠落）: 「ログインボタンを読み込め
  ませんでした。通信環境を確認して、画面を再読み込みしてください。」
  と表示され、空白や巨大画像にならない
- 修正前CSPでの再現: 同じ巨大グラデーション画像が出ることを確認
  （原因特定の根拠）
- DOM確認: GISが注入する
  `<style id="googleidentityservice_button_styles">` にnonceが付き、
  CSPで遮断されず適用される。ボタン要素は300px幅で描画

画像ファイルは `~/workspace/qa-agent-trial/evidence/torne-reservation/2027-01-03-login/`
（login-mobile / login-pc / login-tv / login-failure / gsi-plain）。
