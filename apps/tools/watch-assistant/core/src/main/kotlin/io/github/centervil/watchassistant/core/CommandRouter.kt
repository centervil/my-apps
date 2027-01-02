package io.github.centervil.watchassistant.core

enum class StopwatchAction {
    START,
    STOP,
    RESUME,
    RESET,
    STATUS,
}

sealed interface RouteDecision {
    data class SetTimer(val durationSeconds: Int, val confirmation: String) : RouteDecision
    data class SetAlarm(val hour: Int, val minute: Int, val confirmation: String) : RouteDecision
    data class Stopwatch(val action: StopwatchAction) : RouteDecision
    data object QueryTime : RouteDecision
    data object QueryDate : RouteDecision
    data object QueryBattery : RouteDecision
    data object OpenFlashlight : RouteDecision
    data class AskBackend(val text: String) : RouteDecision
    data class LocalError(val message: String) : RouteDecision
    data object Empty : RouteDecision
}

object ReplyTextFormatter {
    fun durationText(totalSeconds: Int): String {
        val hours = totalSeconds / 3600
        val minutes = (totalSeconds % 3600) / 60
        val seconds = totalSeconds % 60
        val parts = mutableListOf<String>()
        if (hours > 0) parts += "${hours}時間"
        if (minutes > 0) parts += "${minutes}分"
        if (seconds > 0) parts += "${seconds}秒"
        return if (parts.isEmpty()) "0秒" else parts.joinToString("")
    }

    fun timerStarted(totalSeconds: Int): String =
        "${durationText(totalSeconds)}タイマーを開始"

    fun timerStartedFallback(totalSeconds: Int): String =
        "${durationText(totalSeconds)}タイマーを内蔵タイマーで開始"

    fun alarmSet(hour: Int, minute: Int): String =
        if (minute == 0) "${hour}時にアラームを設定" else "${hour}時${minute}分にアラームを設定"
}

object CommandRouter {
    private const val TIMER_KEYWORD = "タイマ"
    private const val ALARM_KEYWORD = "アラーム"

    internal val META_EXCLUSION_KEYWORDS = listOf(
        "使い方", "つかいかた", "設定方法", "やり方", "方法", "とは", "意味", "おすすめ",
        "選び方", "値段", "価格", "比較", "レビュー", "仕組み", "違い", "なぜ", "どうして",
    )

    private val STOPWATCH_CANONICAL_REGEX = Regex("ストップ\\s*ウ[オォ]?ッチ")
    private val STOPWATCH_FILLER_REGEX = Regex("^(?:を|の|は|が|って|して|お願い|お願いします|ください|[。、.!！?？\\s])*$")

    private val TIME_QUERY_PATTERNS = listOf(
        Regex("^(?:今|いま|現在)?(?:って)?(?:何時|なんじ)(?:何分|なんぷん)?(?:ですか|ですかね|なの|かな|だよ)?[？?！!。]*$"),
        Regex("^(?:今|いま)(?:って)?(?:何分|なんぷん)(?:ですか|なの|かな)?[？?！!。]*$"),
        Regex("^(?:現在時刻|時刻|今の時間|今の時刻|時間)(?:を|は)?(?:教えて|おしえて|確認|知りたい|何時)?(?:ください|ですか)?[？?！!。]*$"),
    )

    private val DATE_QUERY_PATTERNS = listOf(
        Regex("^(?:今日|きょう)(?:は|って|の)?(?:何日|なんにち|何月何日|日付|何曜日|なんようび|曜日)(?:ですか|ですかね|なの|かな)?[？?！!。]*$"),
        Regex("^(?:何日|なんにち|何曜日|なんようび|何月何日)(?:ですか|ですかね|なの|かな)?[？?！!。]*$"),
        Regex("^(?:今日の日付|日付|今日の曜日|曜日)(?:を|は)?(?:教えて|おしえて|確認|知りたい)?(?:ください|ですか)?[？?！!。]*$"),
    )

    private val BATTERY_TARGETS = listOf("電池", "バッテリー", "バッテリ", "充電")
    private val BATTERY_ASK_WORDS = listOf(
        "残量", "残り", "あと", "何パーセント", "何%", "どれくらい", "どのくらい", "どれぐらい", "いくつ", "教えて", "確認",
    )
    internal val BATTERY_EXCLUSIONS = listOf(
        "スマホ", "携帯", "イヤホン", "寿命", "減る", "理由", "交換", "充電器", "買い", "膨張", "壊れ",
    )

    private val FLASHLIGHT_PHRASES = setOf(
        "懐中電灯", "懐中電灯つけて", "懐中電灯をつけて", "懐中電灯を点けて", "懐中電灯オン",
        "ライトつけて", "ライトをつけて", "ライトを点けて", "ライト点けて", "ライトオン",
        "明かりつけて", "明かりをつけて", "明かりを点けて", "明かり点けて",
        "画面明るくして", "画面を明るくして",
        "画面を白くして", "画面白くして", "白画面にして",
    )
    internal val FLASHLIGHT_EXCLUSIONS = listOf(
        "部屋", "家", "リビング", "寝室", "玄関", "電気", "照明", "カメラ", "フラッシュ",
    )

    private val RELATIVE_TIMER_REGEX = Regex(
        "(?:時間|分|秒)(?:半)?\\s*(?:後|ご|たったら|経ったら|したら|で)\\s*(?:に)?\\s*(?:教えて|おしえて|鳴らして|ならして|知らせて|しらせて|アラーム|タイマー|呼んで|起こして|おこして)",
    )
    private val MEASURE_TIMER_REGEX = Regex("(?:計|測|はか)(?:って|る|ろう)")
    private val ALARM_WAKE_REGEX = Regex("(?:目覚まし|めざまし|起こして|おこして)")
    private val ALARM_RING_REGEX = Regex("[0-9]+時(?:[0-9]+分)?(?:に)?(?:鳴らして|ならして|セットして|かけて)")
    internal val NON_COMMAND_CONTEXT_WORDS = listOf(
        "終わる", "かかる", "会議", "予定", "出発", "到着", "着く", "電車", "バス", "天気", "映画", "ゲーム", "動画",
    )

    // 挙動について話している発話（フィードバック・感想・不具合報告）。
    // 「タイマー開くのはいいんだけど自作アプリが出てくる」のような発話を
    // キーワードだけでタイマー命令と誤判定しないための除外。
    internal val FEEDBACK_MARKER_WORDS = listOf(
        "フィードバック", "エラー", "おかしい", "変だ", "変な", "言ったら", "って言",
        "出てくる", "一瞬", "自作", "けど", "のに", "開くのは", "感じが", "直してほしい",
    )

    // 時間・時刻が取れない短い命令形だけをローカルエラーにする。
    // それ以外（長い文・感想・質問）は判定側へ回す。
    private val TIMER_COMMAND_WORDS = listOf(
        "かけて", "セット", "開始", "スタート", "つけて", "起動", "開いて", "お願い", "ください",
    )
    private val ALARM_COMMAND_WORDS = listOf(
        "かけて", "セット", "開始", "つけて", "起動", "開いて", "お願い", "ください", "起こして", "おこして",
    )

    fun route(rawText: String, stopwatchActive: Boolean = false): RouteDecision {
        val text = rawText.trim()
        if (text.isEmpty()) return RouteDecision.Empty

        val normalized = JapaneseTimeParser.normalize(text)
        val compact = normalized.replace(Regex("[\\s、。,.!！?？]+"), "")

        if (META_EXCLUSION_KEYWORDS.any { compact.contains(it) }) {
            return RouteDecision.AskBackend(text)
        }

        if (FEEDBACK_MARKER_WORDS.any { compact.contains(it) }) {
            return RouteDecision.AskBackend(text)
        }

        routeStopwatch(normalized, compact, stopwatchActive)?.let { return it }

        if (TIME_QUERY_PATTERNS.any { it.matches(compact) }) {
            return RouteDecision.QueryTime
        }
        if (DATE_QUERY_PATTERNS.any { it.matches(compact) }) {
            return RouteDecision.QueryDate
        }
        if (isBatteryQuery(compact)) {
            return RouteDecision.QueryBattery
        }
        if (isFlashlightQuery(compact)) {
            return RouteDecision.OpenFlashlight
        }

        if (NON_COMMAND_CONTEXT_WORDS.any { compact.contains(it) }) {
            return RouteDecision.AskBackend(text)
        }

        // Relative timer phrases (including "3分後にアラーム") take precedence over alarm keyword
        if (RELATIVE_TIMER_REGEX.containsMatchIn(normalized) || MEASURE_TIMER_REGEX.containsMatchIn(normalized)) {
            val seconds = JapaneseTimeParser.parseDurationSeconds(text)
            if (seconds != null) {
                return RouteDecision.SetTimer(seconds, ReplyTextFormatter.timerStarted(seconds))
            }
        }

        if (normalized.contains(TIMER_KEYWORD)) {
            val seconds = JapaneseTimeParser.parseDurationSeconds(text)
            if (seconds != null) {
                return RouteDecision.SetTimer(seconds, ReplyTextFormatter.timerStarted(seconds))
            }
            // 時間が取れない場合は、短い命令形のときだけローカルエラー。
            // 長い文や感想・質問はタイマー命令と決めつけず判定側へ回す。
            val isShortCommand = compact.length <= 14 &&
                (TIMER_COMMAND_WORDS.any { compact.contains(it) } || compact == "タイマー" ||
                    Regex("[0-9]+(?:時間|分|秒|時)").containsMatchIn(compact))
            if (!isShortCommand) {
                return RouteDecision.AskBackend(text)
            }
            return RouteDecision.LocalError("タイマーの時間を認識できませんでした")
        }

        if (normalized.contains(ALARM_KEYWORD) || ALARM_WAKE_REGEX.containsMatchIn(normalized) ||
            ALARM_RING_REGEX.containsMatchIn(normalized)
        ) {
            val time = JapaneseTimeParser.parseAlarmTime(text)
            if (time == null) {
                val isShortCommand = compact.length <= 14 &&
                    (ALARM_COMMAND_WORDS.any { compact.contains(it) } || compact == "アラーム" ||
                        Regex("[0-9]+(?:時間|分|秒|時)").containsMatchIn(compact))
                if (!isShortCommand) {
                    return RouteDecision.AskBackend(text)
                }
                return RouteDecision.LocalError("アラームの時刻を認識できませんでした")
            }
            return RouteDecision.SetAlarm(time.hour, time.minute, ReplyTextFormatter.alarmSet(time.hour, time.minute))
        }

        return RouteDecision.AskBackend(text)
    }

    private fun routeStopwatch(
        normalized: String,
        compact: String,
        stopwatchActive: Boolean,
    ): RouteDecision.Stopwatch? {
        if (STOPWATCH_CANONICAL_REGEX.containsMatchIn(normalized)) {
            val tail = STOPWATCH_CANONICAL_REGEX.replace(normalized, "").replace(Regex("[\\s、。,.!！?？]+"), "")
            return when {
                tail.contains("リセット") || tail.contains("ゼロに戻") || tail.contains("0に戻") ||
                    tail.contains("クリア") || tail.contains("初期化") ->
                    RouteDecision.Stopwatch(StopwatchAction.RESET)
                tail.contains("再開") || tail.contains("リジューム") || tail.contains("続き") ->
                    RouteDecision.Stopwatch(StopwatchAction.RESUME)
                tail.contains("停止") || tail.contains("一時停止") || tail.contains("止めて") ||
                    tail.contains("とめて") || tail.contains("ストップ") || tail.contains("ポーズ") ->
                    RouteDecision.Stopwatch(StopwatchAction.STOP)
                tail.contains("何秒") || tail.contains("何分") || tail.contains("経過") ||
                    tail.contains("確認") || tail.contains("どれくらい") ->
                    RouteDecision.Stopwatch(StopwatchAction.STATUS)
                tail.contains("起動") || tail.contains("開始") || tail.contains("始めて") ||
                    tail.contains("はじめて") || tail.contains("スタート") || tail.contains("つけて") ||
                    tail.contains("動かして") || tail.contains("計って") || tail.contains("測って") ||
                    STOPWATCH_FILLER_REGEX.matches(tail) ->
                    RouteDecision.Stopwatch(StopwatchAction.START)
                else -> null
            }
        }

        routeMeasureStopwatch(compact)?.let { return it }

        if (!stopwatchActive) return null

        val cleaned = compact
            .removeSuffix("ください")
            .removeSuffix("お願いします")
            .removeSuffix("お願い")
            .removeSuffix("して")
        return when (cleaned) {
            "止めて", "とめて", "停止", "一時停止", "ストップ" ->
                RouteDecision.Stopwatch(StopwatchAction.STOP)
            "再開" ->
                RouteDecision.Stopwatch(StopwatchAction.RESUME)
            "リセット", "ゼロに戻", "0に戻", "クリア" ->
                RouteDecision.Stopwatch(StopwatchAction.RESET)
            "何秒", "今何秒", "何秒経った", "何秒たった", "経過", "経過時間", "経過を教えて" ->
                RouteDecision.Stopwatch(StopwatchAction.STATUS)
            else -> null
        }
    }

    private fun routeMeasureStopwatch(compact: String): RouteDecision.Stopwatch? {
        val hasMeasureWord = compact.contains("計測") || compact.startsWith("タイム")
        if (!hasMeasureWord) return null
        if (JapaneseTimeParser.parseDurationSeconds(compact) != null) return null
        return when {
            compact.contains("リセット") || compact.contains("ゼロに戻") || compact.contains("クリア") ->
                RouteDecision.Stopwatch(StopwatchAction.RESET)
            compact.contains("再開") || compact.contains("続き") ->
                RouteDecision.Stopwatch(StopwatchAction.RESUME)
            compact.contains("止めて") || compact.contains("とめて") || compact.contains("停止") ||
                compact.contains("ストップ") ->
                RouteDecision.Stopwatch(StopwatchAction.STOP)
            compact.contains("経過") || compact.contains("何秒") || compact.contains("何分") ||
                compact.contains("ラップ") ->
                RouteDecision.Stopwatch(StopwatchAction.STATUS)
            compact.contains("開始") || compact.contains("スタート") || compact.contains("計って") ||
                compact.contains("測って") || compact.contains("始めて") ->
                RouteDecision.Stopwatch(StopwatchAction.START)
            else -> null
        }
    }

    private fun isBatteryQuery(compact: String): Boolean {
        if (BATTERY_EXCLUSIONS.any { compact.contains(it) }) return false
        if (!BATTERY_TARGETS.any { compact.contains(it) }) return false
        return BATTERY_ASK_WORDS.any { compact.contains(it) }
    }

    private fun isFlashlightQuery(compact: String): Boolean {
        if (FLASHLIGHT_EXCLUSIONS.any { compact.contains(it) }) return false
        return FLASHLIGHT_PHRASES.contains(compact)
    }
}
