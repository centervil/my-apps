package app.torne.reservation;

import android.app.Activity;
import android.os.Bundle;
import android.view.KeyEvent;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * Thin WebView shell around the shared web UI.
 * The per-device token is injected at build time (BuildConfig) and exposed
 * to our own page only through TorneBridge; it is never committed to git.
 * Token extraction is assumed possible: the server scopes it to view +
 * reserve, rate-limits it, and can revoke it per device.
 */
public class MainActivity extends Activity {
    private WebView webView;

    public static class TorneBridge {
        @JavascriptInterface
        public String token() {
            return BuildConfig.TORNE_TOKEN;
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(true);
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                // Stay inside the reservation app origin.
                return !url.startsWith(BuildConfig.TORNE_URL);
            }
        });
        webView.addJavascriptInterface(new TorneBridge(), "TorneBridge");
        setContentView(webView);
        webView.loadUrl(BuildConfig.TORNE_URL);
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && webView.canGoBack()) {
            webView.goBack();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }
}
