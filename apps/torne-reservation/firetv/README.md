# Fire TV WebViewラッパー

中身はスマホと共用のWeb UI。ラッパーはランチャーアイコン、リモコン操作
（十字キー）、端末トークンの保持だけを担う薄い殻。

## ビルド（トークンはビルド時注入、リポジトリに入れない）

```sh
cd apps/torne-reservation/firetv
./gradlew assembleRelease \
  -PtorneUrl=https://example.ts.net \
  -PtorneToken=<端末ごとに発行したトークン>
```

Gradle wrapper が無い環境では Android Studio で開いてビルドする。
サーバー側にはトークンそのものではなく SHA-256 ハッシュを
`FIRETV_TOKEN_HASHES=<端末名>:<sha256hex>` として登録する。
失効は環境変数から該当端末を外して公開層を再起動する。

## 配置

Fire TV へサイドロードする（ADB経由）。配置は本番公開の前提が
揃ってから行う。トークンは抽出可能とみなし、権限は閲覧と予約のみ、
レート制限と即時失効で被害を限定する（security.md 3.3）。
