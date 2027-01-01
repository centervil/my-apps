# Fire TV WebViewラッパーAPK

## 1. 概要
Fire TV端末上で全画面表示し、リモコンの十字キー・決定・戻るキー操作に対応する最小限のAndroid WebViewラッパーAPK。
Google Playストアを通さず、ADB経由でサイドロード (`adb install`) する。

## 2. Android プロジェクト構造 (`apps/torne-reservation/android-wrapper/`)
- `app/build.gradle`: WebView依存関係および `minSdk 24`, `targetSdk 34`。
- `app/src/main/AndroidManifest.xml`: インターネット権限 (`INTERNET`)、常時点灯不要。
- `app/src/main/java/com/example/torneapp/MainActivity.kt`:
  ```kotlin
  package com.example.torneapp

  import android.os.Bundle
  import android.webkit.WebView
  import android.webkit.WebViewClient
  import androidx.appcompat.app.AppCompatActivity

  class MainActivity : AppCompatActivity() {
      override fun onCreate(savedInstanceState: Bundle?) {
          super.onCreate(savedInstanceState)
          val webView = WebView(this)
          setContentView(webView)
          webView.settings.javaScriptEnabled = true
          webView.settings.domStorageEnabled = true
          webView.webViewClient = WebViewClient()

          // 接続先URLと端末トークンをヘッダー注入またはURLパラメータに付与
          val targetUrl = "https://<your-tailnet-ts.net-or-ip>/index.html"
          val token = "YOUR_FIRETV_TOKEN"
          
          val extraHeaders = mapOf("X-FireTV-Token" to token)
          webView.loadUrl(targetUrl, extraHeaders)
      }

      override fun onBackPressed() {
          // Fire TV 戻るキーで履歴戻るまたはアプリ終了
          val webView = findViewById<WebView>(android.R.id.content)
          // 省略
          super.onBackPressed()
      }
  }
  ```

## 3. ビルド・サイドロード手順
1. Android StudioまたはGradle CLIでビルド:
   ```bash
   ./gradlew assembleDebug
   ```
2. Fire TVの開発者オプションを有効化し、ADB接続:
   ```bash
   adb connect <firetv-ip>
   adb install app/build/outputs/apk/debug/app-debug.apk
   ```
3. 起動後、リモコン操作で番組表閲覧および録画予約を行う。
