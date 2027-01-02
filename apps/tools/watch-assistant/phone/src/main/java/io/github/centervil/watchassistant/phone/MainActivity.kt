package io.github.centervil.watchassistant.phone

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import io.github.centervil.watchassistant.core.BackendEndpoint
import io.github.centervil.watchassistant.phone.hub.CompanionHubService
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.provision.ProvisioningManager
import io.github.centervil.watchassistant.phone.settings.CompanionSettings
import io.github.centervil.watchassistant.phone.update.UpdateManager
import io.github.centervil.watchassistant.phone.update.UpdateScheduler

class MainActivity : Activity() {
    private lateinit var settings: CompanionSettings
    private lateinit var urlInput: EditText
    private lateinit var tokenInput: EditText
    private lateinit var statusView: TextView
    private lateinit var updateStatusView: TextView
    private lateinit var updateManager: UpdateManager

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        settings = CompanionSettings(this)
        val logger = EventLogger(this)
        updateManager = UpdateManager(applicationContext, logger)
        UpdateScheduler.enqueuePeriodic(applicationContext, logger)
        ProvisioningManager(applicationContext, logger).ensureCode()
        CompanionHubService.startIfNeeded(applicationContext)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 48, 48, 48)
        }
        val title = TextView(this).apply {
            text = "Watch Assistant Companion"
            textSize = 22f
        }
        val description = TextView(this).apply {
            text = "時計からの問い合わせをバックエンドへ中継します。"
            textSize = 14f
        }
        val urlLabel = TextView(this).apply {
            text = "バックエンドURL"
            textSize = 16f
        }
        val configuredUrl = BackendEndpoint.normalizeBaseUrl(settings.backendUrl)
        urlInput = EditText(this).apply {
            hint = "http://<Tailscale上のホスト>:8787"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setSingleLine(true)
            setText(configuredUrl.orEmpty())
        }
        val urlNote = TextView(this).apply {
            text = "http:// または https:// で始まるURLを入力してください。"
            textSize = 12f
        }
        val tokenLabel = TextView(this).apply {
            text = "APIトークン（任意）"
            textSize = 16f
        }
        tokenInput = EditText(this).apply {
            hint = "バックエンドでトークンを設定した場合に入力"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            setSingleLine(true)
            setText(settings.apiToken)
        }
        val tokenNote = TextView(this).apply {
            text = "トークンはこの端末内にのみ保存されます。"
            textSize = 12f
        }
        val saveButton = Button(this).apply {
            text = "保存"
            setOnClickListener { save() }
        }
        statusView = TextView(this).apply {
            textSize = 14f
            text = if (configuredUrl != null) {
                "設定済み"
            } else {
                "未設定：バックエンドURLを入力して保存してください"
            }
        }
        updateStatusView = TextView(this).apply {
            textSize = 14f
            text = "更新状態: " + settings.updateStatus.ifBlank { "未確認" }
        }
        val versionView = TextView(this).apply {
            textSize = 14f
            val own = try {
                packageManager.getPackageInfo(packageName, 0).versionName ?: "不明"
            } catch (_: Throwable) {
                "不明"
            }
            val wear = settings.lastWearVersionName.ifBlank { "未受信" }
            text = "バージョン: スマホ v$own / ウォッチ v$wear"
        }
        val scroll = ScrollView(this).apply {
            addView(root)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.MATCH_PARENT,
            )
        }
        root.addView(title)
        root.addView(description)
        root.addView(urlLabel)
        root.addView(urlInput)
        root.addView(urlNote)
        root.addView(tokenLabel)
        root.addView(tokenInput)
        root.addView(tokenNote)
        root.addView(saveButton)
        root.addView(statusView)
        root.addView(updateStatusView)
        root.addView(versionView)
        setContentView(scroll)
        urlInput.visibility = View.VISIBLE
        // Update confirmations/failures are notifications; without this
        // grant they are silently dropped on Android 13+ (#298).
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(
                arrayOf(Manifest.permission.POST_NOTIFICATIONS),
                REQUEST_POST_NOTIFICATIONS,
            )
        }
        updateManager.checkOnLaunch(
            trigger = "launch",
            onStatus = { message ->
                runOnUiThread {
                    if (!isFinishing && !isDestroyed) {
                        updateStatusView.text = "更新状態: $message"
                    }
                }
            },
        )
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQUEST_POST_NOTIFICATIONS) {
            val granted = grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED
            EventLogger(this).log(
                "notification_permission_result",
                meta = mapOf("result" to if (granted) "granted" else "denied"),
            )
        }
    }

    override fun onDestroy() {
        updateManager.shutdown()
        super.onDestroy()
    }

    private fun save() {
        val normalized = BackendEndpoint.normalizeBaseUrl(urlInput.text?.toString().orEmpty())
        if (normalized == null) {
            statusView.text = "URLは http:// または https:// で始まる有効な形式で入力してください（未設定のまま）"
            return
        }
        settings.save(normalized, tokenInput.text?.toString()?.trim().orEmpty())
        urlInput.setText(normalized)
        statusView.text = "設定済み（保存しました）"
    }

    private companion object {
        const val REQUEST_POST_NOTIFICATIONS = 1001
    }
}
