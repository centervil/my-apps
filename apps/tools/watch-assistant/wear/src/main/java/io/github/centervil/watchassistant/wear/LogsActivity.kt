package io.github.centervil.watchassistant.wear

import android.app.Activity
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.os.Bundle
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.util.RoundInsetLinearLayout

class LogsActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val logger = EventLogger(this)
        val root = RoundInsetLinearLayout(this, dp(8)).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.BLACK)
        }
        val title = TextView(this).apply {
            text = "ログ"
            setTextColor(Color.WHITE)
            textSize = 14f
            includeFontPadding = false
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
            setPadding(0, 0, 0, dp(2))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            )
        }
        val transcriptToggle = CheckBox(this).apply {
            text = "発話テキストを保存"
            setTextColor(Color.WHITE)
            textSize = 11f
            minWidth = 0
            minimumWidth = 0
            minHeight = 0
            minimumHeight = 0
            maxLines = 2
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(2), 0, dp(2))
            isChecked = logger.transcriptEnabled
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            )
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
            textSize = 9.5f
            typeface = Typeface.MONOSPACE
            setHorizontallyScrolling(false)
            setLineSpacing(0f, 1.1f)
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.Q) {
                breakStrategy = android.graphics.text.LineBreaker.BREAK_STRATEGY_SIMPLE
                hyphenationFrequency = android.text.Layout.HYPHENATION_FREQUENCY_NONE
            }
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            )
        }
        fun refresh() {
            val lines = logger.readRecent(200)
            content.text = if (lines.isEmpty()) "ログはありません" else lines.joinToString("\n")
        }
        val scroll = ScrollView(this).apply {
            isFillViewport = true
            isHorizontalScrollBarEnabled = false
            addView(content)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                0,
                1f,
            ).apply {
                topMargin = dp(2)
                bottomMargin = dp(4)
            }
        }
        fun createActionButton(label: String, onClick: () -> Unit): Button = Button(this).apply {
            text = label
            setTextColor(Color.WHITE)
            isAllCaps = false
            includeFontPadding = false
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
            minWidth = 0
            minimumWidth = 0
            minHeight = 0
            minimumHeight = 0
            setPadding(dp(2), dp(6), dp(2), dp(6))
            setAutoSizeTextTypeUniformWithConfiguration(
                8,
                11,
                1,
                TypedValue.COMPLEX_UNIT_SP,
            )
            val shape = GradientDrawable().apply {
                this.shape = GradientDrawable.RECTANGLE
                cornerRadius = dp(6).toFloat()
                setColor(Color.parseColor("#2C2C2E"))
            }
            background = RippleDrawable(
                ColorStateList.valueOf(Color.parseColor("#44FFFFFF")),
                shape,
                shape,
            )
            setOnClickListener { onClick() }
        }
        val refreshButton = createActionButton("更新") { refresh() }
        val shareButton = createActionButton("共有") {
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
        val closeButton = createActionButton("閉じる") { finish() }
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            )
        }
        fun buttonLayoutParams(marginStartDp: Int = 0) = LinearLayout.LayoutParams(
            0,
            ViewGroup.LayoutParams.WRAP_CONTENT,
            1f,
        ).apply {
            if (marginStartDp > 0) marginStart = dp(marginStartDp)
        }
        row.addView(refreshButton, buttonLayoutParams())
        row.addView(shareButton, buttonLayoutParams(3))
        row.addView(closeButton, buttonLayoutParams(3))
        root.addView(title)
        root.addView(transcriptToggle)
        root.addView(scroll)
        root.addView(row)
        setContentView(root)
        refresh()
        content.visibility = View.VISIBLE
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()
}
