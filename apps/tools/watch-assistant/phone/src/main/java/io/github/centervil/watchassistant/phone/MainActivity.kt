package io.github.centervil.watchassistant.phone

import android.app.Activity
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import io.github.centervil.watchassistant.core.BackendEndpoint
import io.github.centervil.watchassistant.phone.settings.CompanionSettings

class MainActivity : Activity() {
    private lateinit var settings: CompanionSettings
    private lateinit var urlInput: EditText
    private lateinit var tokenInput: EditText
    private lateinit var statusView: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        settings = CompanionSettings(this)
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
        urlInput = EditText(this).apply {
            hint = "http://<Tailscale上のホスト>:8787"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setSingleLine(true)
            setText(settings.backendUrl)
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
            text = if (settings.isConfigured()) "設定済み" else "未設定"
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
        setContentView(scroll)
        urlInput.visibility = View.VISIBLE
    }

    private fun save() {
        val normalized = BackendEndpoint.normalizeBaseUrl(urlInput.text?.toString().orEmpty())
        if (normalized == null) {
            statusView.text = "URLは http:// または https:// で始まる形式で入力してください"
            return
        }
        settings.save(normalized, tokenInput.text?.toString()?.trim().orEmpty())
        urlInput.setText(normalized)
        statusView.text = "保存しました"
    }
}
