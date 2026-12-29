package io.github.centervil.watchassistant.wear

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.util.applyRoundInsets

class LogsActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val logger = EventLogger(this)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.BLACK)
        }
        root.applyRoundInsets((8 * resources.displayMetrics.density).toInt())
        val title = TextView(this).apply {
            text = "ログ"
            setTextColor(Color.WHITE)
            textSize = 16f
        }
        val transcriptToggle = CheckBox(this).apply {
            text = "発話テキストを保存"
            setTextColor(Color.WHITE)
            textSize = 12f
            isChecked = logger.transcriptEnabled
            setOnCheckedChangeListener { _, checked ->
                logger.transcriptEnabled = checked
                logger.log(
                    "log_setting_changed",
                    meta = mapOf("transcript" to checked.toString()),
                )
            }
        }
        val content = TextView(this).apply {
            setTextColor(Color.parseColor("#E0E0E0"))
            textSize = 10f
            typeface = Typeface.MONOSPACE
        }
        fun refresh() {
            val lines = logger.readRecent(200)
            content.text = if (lines.isEmpty()) "ログはありません" else lines.joinToString("\n")
        }
        val scroll = ScrollView(this).apply {
            addView(content)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        val refreshButton = Button(this).apply {
            text = "更新"
            textSize = 12f
            setOnClickListener { refresh() }
        }
        val shareButton = Button(this).apply {
            text = "共有"
            textSize = 12f
            setOnClickListener {
                val text = content.text?.toString().orEmpty()
                val shareIntent = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, text)
                }
                try {
                    startActivity(Intent.createChooser(shareIntent, "ログを共有"))
                } catch (_: Throwable) {
                    try {
                        startActivity(shareIntent)
                    } catch (_: Throwable) {
                    }
                }
            }
        }
        val closeButton = Button(this).apply {
            text = "閉じる"
            textSize = 12f
            setOnClickListener { finish() }
        }
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        row.addView(refreshButton)
        row.addView(shareButton)
        row.addView(closeButton)
        root.addView(title)
        root.addView(transcriptToggle)
        root.addView(scroll)
        root.addView(row)
        setContentView(root)
        refresh()
        content.visibility = View.VISIBLE
    }
}
