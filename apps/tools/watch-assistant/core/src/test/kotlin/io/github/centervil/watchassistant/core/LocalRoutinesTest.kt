package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class LocalRoutinesRoutingTest {
    @Test
    fun routesStopwatchStartAndStandaloneVariants() {
        val startPhrases = listOf(
            "ストップウォッチ",
            "ストップウォッチ起動",
            "ストップウォッチを起動",
            "ストップウォッチを起動して",
            "ストップウォッチ開始",
            "ストップウォッチを開始",
            "ストップウォッチ始めて",
            "ストップウォッチを始めて",
            "ストップウォッチはじめて",
            "ストップウォッチスタート",
            "ストップウォッチをスタート",
            "ストップウオッチ",
            "ストップ ウォッチ 起動",
        )
        for (phrase in startPhrases) {
            assertEquals(
                "expected START for '$phrase'",
                RouteDecision.Stopwatch(StopwatchAction.START),
                CommandRouter.route(phrase),
            )
        }
    }

    @Test
    fun routesStopwatchResumeStopResetAndStatusVariants() {
        assertEquals(
            RouteDecision.Stopwatch(StopwatchAction.RESUME),
            CommandRouter.route("ストップウォッチ再開"),
        )
        assertEquals(
            RouteDecision.Stopwatch(StopwatchAction.RESUME),
            CommandRouter.route("ストップウォッチを再開して"),
        )

        val stopPhrases = listOf(
            "ストップウォッチ停止",
            "ストップウォッチを停止",
            "ストップウォッチ止めて",
            "ストップウォッチを止めて",
            "ストップウォッチとめて",
            "ストップウォッチストップ",
            "ストップウォッチをストップ",
            "ストップウォッチ一時停止",
            "ストップウォッチを一時停止",
        )
        for (phrase in stopPhrases) {
            assertEquals(
                "expected STOP for '$phrase'",
                RouteDecision.Stopwatch(StopwatchAction.STOP),
                CommandRouter.route(phrase),
            )
        }

        val resetPhrases = listOf(
            "ストップウォッチリセット",
            "ストップウォッチをリセット",
            "ストップウォッチゼロに戻して",
            "ストップウォッチをゼロに戻して",
            "ストップウォッチを0に戻して",
            "ストップウォッチクリア",
        )
        for (phrase in resetPhrases) {
            assertEquals(
                "expected RESET for '$phrase'",
                RouteDecision.Stopwatch(StopwatchAction.RESET),
                CommandRouter.route(phrase),
            )
        }

        val statusPhrases = listOf(
            "ストップウォッチ何秒",
            "ストップウォッチ今何秒",
            "ストップウォッチの経過",
            "ストップウォッチ経過",
            "ストップウォッチの経過を教えて",
            "ストップウォッチ確認",
        )
        for (phrase in statusPhrases) {
            assertEquals(
                "expected STATUS for '$phrase'",
                RouteDecision.Stopwatch(StopwatchAction.STATUS),
                CommandRouter.route(phrase),
            )
        }
    }

    @Test
    fun routesContextualStopwatchCommandsOnlyWhenStopwatchIsActive() {
        val activeStop = listOf("止めて", "とめて", "停止", "一時停止", "ストップ")
        for (phrase in activeStop) {
            assertEquals(
                "active stop '$phrase'",
                RouteDecision.Stopwatch(StopwatchAction.STOP),
                CommandRouter.route(phrase, stopwatchActive = true),
            )
            assertEquals(
                "inactive '$phrase' should go to backend",
                RouteDecision.AskBackend(phrase),
                CommandRouter.route(phrase, stopwatchActive = false),
            )
        }

        assertEquals(
            RouteDecision.Stopwatch(StopwatchAction.RESUME),
            CommandRouter.route("再開", stopwatchActive = true),
        )
        assertEquals(
            RouteDecision.AskBackend("再開"),
            CommandRouter.route("再開", stopwatchActive = false),
        )

        for (phrase in listOf("リセット", "ゼロに戻して", "0に戻して")) {
            assertEquals(
                RouteDecision.Stopwatch(StopwatchAction.RESET),
                CommandRouter.route(phrase, stopwatchActive = true),
            )
        }
        for (phrase in listOf("何秒", "今何秒", "何秒経った", "経過", "経過時間")) {
            assertEquals(
                RouteDecision.Stopwatch(StopwatchAction.STATUS),
                CommandRouter.route(phrase, stopwatchActive = true),
            )
            assertEquals(
                RouteDecision.AskBackend(phrase),
                CommandRouter.route(phrase, stopwatchActive = false),
            )
        }

        // Unrelated stop phrases must still go to backend even when stopwatch is active
        assertEquals(
            RouteDecision.AskBackend("音楽止めて"),
            CommandRouter.route("音楽止めて", stopwatchActive = true),
        )
    }

    @Test
    fun routesTimeQueriesAndForwardsAmbiguousTimeQuestions() {
        val localTimePhrases = listOf(
            "今何時",
            "今何時？",
            "いま何時ですか",
            "何時ですか",
            "何時？",
            "時刻を教えて",
            "現在時刻",
            "現在時刻を教えて",
            "今の時間を教えて",
            "時間を教えて",
            "今何時何分",
        )
        for (phrase in localTimePhrases) {
            assertEquals(
                "expected QueryTime for '$phrase'",
                RouteDecision.QueryTime,
                CommandRouter.route(phrase),
            )
        }

        val backendTimePhrases = listOf(
            "ニューヨークは今何時",
            "電車の時刻を教えて",
            "バスの時刻",
            "何時に帰る",
            "何時に起きればいい",
            "営業時間を教えて",
            "タイマーの時間を教えて",
        )
        for (phrase in backendTimePhrases) {
            assertEquals(
                "expected AskBackend for '$phrase'",
                RouteDecision.AskBackend(phrase),
                CommandRouter.route(phrase),
            )
        }
    }

    @Test
    fun routesDateAndDayQueriesAndExcludesSpecialDayQuestions() {
        val localDatePhrases = listOf(
            "今日何日",
            "今日は何日",
            "今日何日ですか",
            "何日ですか",
            "何曜日",
            "今日は何曜日",
            "今日は何曜日ですか？",
            "今日の日付",
            "日付を教えて",
            "今日の曜日",
        )
        for (phrase in localDatePhrases) {
            assertEquals(
                "expected QueryDate for '$phrase'",
                RouteDecision.QueryDate,
                CommandRouter.route(phrase),
            )
        }

        val backendDatePhrases = listOf(
            "今日は何の日",
            "今日は何の日ですか",
            "明日は何曜日",
            "クリスマスは何曜日",
            "あと何日",
        )
        for (phrase in backendDatePhrases) {
            assertEquals(
                "expected AskBackend for '$phrase'",
                RouteDecision.AskBackend(phrase),
                CommandRouter.route(phrase),
            )
        }
    }

    @Test
    fun routesBatteryQueriesAndExcludesTroubleshooting() {
        val localBatteryPhrases = listOf(
            "電池残量",
            "電池の残量",
            "電池あとどれくらい",
            "電池何パーセント",
            "バッテリー残量",
            "バッテリー何パーセント",
            "バッテリーは何%ですか",
            "バッテリー残量を教えて",
            "充電残量",
            "充電何パーセント",
        )
        for (phrase in localBatteryPhrases) {
            assertEquals(
                "expected QueryBattery for '$phrase'",
                RouteDecision.QueryBattery,
                CommandRouter.route(phrase),
            )
        }

        val backendBatteryPhrases = listOf(
            "バッテリーの寿命を伸ばす方法",
            "電池がすぐ減る理由",
            "電池交換はどこ",
            "スマホのバッテリー大丈夫かな",
            "充電器の選び方",
        )
        for (phrase in backendBatteryPhrases) {
            assertEquals(
                "expected AskBackend for '$phrase'",
                RouteDecision.AskBackend(phrase),
                CommandRouter.route(phrase),
            )
        }
    }

    @Test
    fun routesFlashlightQueriesAndExcludesHomeLighting() {
        for (phrase in listOf("懐中電灯", "懐中電灯つけて", "ライトつけて", "ライトを点けて", "画面を白くして")) {
            assertEquals(
                "expected OpenFlashlight for '$phrase'",
                RouteDecision.OpenFlashlight,
                CommandRouter.route(phrase),
            )
        }
        for (phrase in listOf("部屋のライトつけて", "電気つけて", "照明をつけて", "懐中電灯のおすすめ")) {
            assertEquals(
                "expected AskBackend for '$phrase'",
                RouteDecision.AskBackend(phrase),
                CommandRouter.route(phrase),
            )
        }
    }

    @Test
    fun routesExpandedTimerAndAlarmVariationsWithoutBreakingBoundaries() {
        assertEquals(
            RouteDecision.SetTimer(180, "3分タイマーを開始"),
            CommandRouter.route("3分計って"),
        )
        assertEquals(
            RouteDecision.SetTimer(90, "1分30秒タイマーを開始"),
            CommandRouter.route("1分30秒測って"),
        )
        assertEquals(
            RouteDecision.SetTimer(180, "3分タイマーを開始"),
            CommandRouter.route("3分後に教えて"),
        )
        assertEquals(
            RouteDecision.SetTimer(180, "3分タイマーを開始"),
            CommandRouter.route("3分たったら教えて"),
        )
        assertEquals(
            RouteDecision.SetTimer(180, "3分タイマーを開始"),
            CommandRouter.route("3分後にアラーム"),
        )
        assertEquals(
            RouteDecision.SetTimer(180, "3分タイマーを開始"),
            CommandRouter.route("3分タイマーかけて"),
        )
        assertEquals(
            RouteDecision.SetTimer(210, "3分30秒タイマーを開始"),
            CommandRouter.route("3分半タイマー"),
        )

        assertEquals(
            RouteDecision.SetAlarm(7, 0, "7時にアラームを設定"),
            CommandRouter.route("7時に起こして"),
        )
        assertEquals(
            RouteDecision.SetAlarm(7, 30, "7時30分にアラームを設定"),
            CommandRouter.route("7時半に起こして"),
        )
        assertEquals(
            RouteDecision.SetAlarm(7, 0, "7時にアラームを設定"),
            CommandRouter.route("7時にアラームかけて"),
        )
        assertEquals(
            RouteDecision.SetAlarm(7, 0, "7時にアラームを設定"),
            CommandRouter.route("7時にアラームセットして"),
        )
        assertEquals(
            RouteDecision.SetAlarm(19, 0, "19時にアラームを設定"),
            CommandRouter.route("午後7時にアラーム"),
        )
        assertEquals(
            RouteDecision.SetAlarm(7, 30, "7時30分にアラームを設定"),
            CommandRouter.route("目覚ましを7時30分に"),
        )

        // Contextual / meta boundaries MUST go to backend
        val backendPhrases = listOf(
            "明日の天気は",
            "タイマーの使い方を教えて",
            "アラームの設定方法",
            "ストップウォッチの使い方",
            "3分で終わる",
            "10分後に会議がある",
            "7時に起きる予定",
            "10分くらいかかる",
        )
        for (phrase in backendPhrases) {
            assertEquals(
                "expected AskBackend for '$phrase'",
                RouteDecision.AskBackend(phrase),
                CommandRouter.route(phrase),
            )
        }
    }
}

class StopwatchLogicTest {
    @Test
    fun calculatesElapsedAcrossStartStopResumeResetAndClockRollback() {
        val idle = StopwatchState()
        assertFalse(idle.isActive)
        assertEquals(0L, idle.elapsedMillis(1_000L))

        val started = idle.start(nowElapsedMillis = 1_000L)
        assertTrue(started.running)
        assertTrue(started.isActive)
        assertEquals(0L, started.elapsedMillis(1_000L))
        assertEquals(5_300L, started.elapsedMillis(6_300L))

        // Calling start again while running must not reset accumulated or startedAt
        val startAgain = started.start(nowElapsedMillis = 6_300L)
        assertEquals(started, startAgain)

        val stopped = started.stop(nowElapsedMillis = 6_300L)
        assertFalse(stopped.running)
        assertTrue(stopped.isActive)
        assertEquals(5_300L, stopped.elapsedMillis(10_000L))

        val resumed = stopped.resume(nowElapsedMillis = 20_000L)
        assertTrue(resumed.running)
        assertEquals(5_300L, resumed.elapsedMillis(20_000L))
        assertEquals(12_800L, resumed.elapsedMillis(27_500L))

        // Reboot / clock rollback guard: never produce negative delta
        assertEquals(5_300L, resumed.elapsedMillis(500L))

        val reset = resumed.reset()
        assertFalse(reset.running)
        assertFalse(reset.isActive)
        assertEquals(0L, reset.elapsedMillis(30_000L))
    }

    @Test
    fun formatsDisplayAndSpokenElapsedDurations() {
        assertEquals("0:00.0", StopwatchFormatter.formatDisplay(0L))
        assertEquals("0:05.3", StopwatchFormatter.formatDisplay(5_390L))
        assertEquals("12:34.9", StopwatchFormatter.formatDisplay(754_920L))
        assertEquals("1:00:00", StopwatchFormatter.formatDisplay(3_600_000L))
        assertEquals("1:02:03", StopwatchFormatter.formatDisplay(3_723_400L))

        assertEquals("0秒", StopwatchFormatter.formatSpokenDuration(0L))
        assertEquals("3.4秒", StopwatchFormatter.formatSpokenDuration(3_400L))
        assertEquals("12秒", StopwatchFormatter.formatSpokenDuration(12_300L))
        assertEquals("1分5秒", StopwatchFormatter.formatSpokenDuration(65_000L))
    }

    @Test
    fun formatsLocalInfoShortReplies() {
        assertEquals("9時ちょうどです", LocalInfoFormatter.formatTime(9, 0))
        assertEquals("14時5分です", LocalInfoFormatter.formatTime(14, 5))
        assertEquals("12月31日 木曜日です", LocalInfoFormatter.formatDate(12, 31, 5))
        assertEquals("電池残量は82%です", LocalInfoFormatter.formatBattery(82, isCharging = false))
        assertEquals("電池残量は82%（充電中）です", LocalInfoFormatter.formatBattery(82, isCharging = true))
        assertEquals("電池残量を取得できませんでした", LocalInfoFormatter.formatBattery(-1, isCharging = false))
    }

    @Test
    fun recoversStopwatchStateAcrossSameBootAndReboot() {
        val (sameBoot, sameChanged) = StopwatchRecovery.loadOrRecover(
            running = true,
            accumulatedMillis = 5_000L,
            startedAtElapsedMillis = 10_000L,
            savedBootWallMillis = 1_700_000_000_000L,
            savedStartedWallMillis = 1_700_000_010_000L,
            nowElapsedMillis = 25_000L,
            nowWallMillis = 1_700_000_025_000L,
        )
        assertFalse(sameChanged)
        assertTrue(sameBoot.running)
        assertEquals(20_000L, sameBoot.elapsedMillis(25_000L))

        // Simulated reboot: elapsedRealtime reset to 2_000, wall clock advanced by 30_000ms
        val (rebooted, rebootChanged) = StopwatchRecovery.loadOrRecover(
            running = true,
            accumulatedMillis = 5_000L,
            startedAtElapsedMillis = 10_000L,
            savedBootWallMillis = 1_700_000_000_000L,
            savedStartedWallMillis = 1_700_000_010_000L,
            nowElapsedMillis = 2_000L,
            nowWallMillis = 1_700_000_040_000L,
        )
        assertTrue(rebootChanged)
        assertTrue(rebooted.running)
        assertEquals(35_000L, rebooted.elapsedMillis(2_000L))
    }
}

class ActionIntentParserAndThrowInTest {
    @Test
    fun parsesAllValidStructuredActions() {
        assertEquals(
            RouteDecision.SetTimer(180, "3分タイマーを開始"),
            ActionIntentParser.parse("set_timer", seconds = 180),
        )
        assertEquals(
            RouteDecision.SetAlarm(7, 30, "7時30分にアラームを設定"),
            ActionIntentParser.parse("set_alarm", hour = 7, minute = 30),
        )
        assertEquals(
            RouteDecision.Stopwatch(StopwatchAction.START),
            ActionIntentParser.parse("stopwatch", stopwatchAction = "start"),
        )
        assertEquals(
            RouteDecision.Stopwatch(StopwatchAction.STOP),
            ActionIntentParser.parse("stopwatch", stopwatchAction = "stop"),
        )
        assertEquals(
            RouteDecision.Stopwatch(StopwatchAction.RESET),
            ActionIntentParser.parse("stopwatch", stopwatchAction = "reset"),
        )
        assertEquals(
            RouteDecision.QueryTime,
            ActionIntentParser.parse("query_time"),
        )
        assertEquals(
            RouteDecision.QueryDate,
            ActionIntentParser.parse("query_date"),
        )
        assertEquals(
            RouteDecision.QueryBattery,
            ActionIntentParser.parse("query_battery"),
        )
        assertEquals(
            RouteDecision.OpenFlashlight,
            ActionIntentParser.parse("open_flashlight"),
        )
    }

    @Test
    fun rejectsUnknownActionAndInvalidParameters() {
        assertNull(ActionIntentParser.parse("unknown_action"))
        assertNull(ActionIntentParser.parse(null))
        assertNull(ActionIntentParser.parse("set_timer", seconds = 0))
        assertNull(ActionIntentParser.parse("set_timer", seconds = 999_999))
        assertNull(ActionIntentParser.parse("set_alarm", hour = 24, minute = 0))
        assertNull(ActionIntentParser.parse("set_alarm", hour = 7, minute = 60))
        assertNull(ActionIntentParser.parse("stopwatch", stopwatchAction = "fly"))
    }

    @Test
    fun roundTripsRouteDecisionsThroughActionPayload() {
        val decisions = listOf(
            RouteDecision.SetTimer(180, "3分タイマーを開始"),
            RouteDecision.SetAlarm(7, 30, "7時30分にアラームを設定"),
            RouteDecision.Stopwatch(StopwatchAction.START),
            RouteDecision.Stopwatch(StopwatchAction.STOP),
            RouteDecision.QueryTime,
            RouteDecision.QueryDate,
            RouteDecision.QueryBattery,
            RouteDecision.OpenFlashlight,
        )
        for (decision in decisions) {
            val payload = ActionIntentParser.toPayload(decision)
            assertNotNull("expected payload for $decision", payload)
            val reparsed = ActionIntentParser.parse(
                actionType = payload!!.type,
                seconds = payload.seconds,
                hour = payload.hour,
                minute = payload.minute,
                stopwatchAction = payload.command,
            )
            assertEquals(decision, reparsed)
        }
        assertNull(ActionIntentParser.toPayload(RouteDecision.AskBackend("x")))
        assertNull(ActionIntentParser.toPayload(RouteDecision.Empty))
    }

    @Test
    fun classifierHandlesLocalActionAndRejectedActionSafely() {
        val valid = ChatOutcomeClassifier.classify(
            httpStatus = 200,
            reply = "3分タイマーを開始",
            dispatched = false,
            queueId = null,
            error = null,
            requestWritten = true,
            hasAction = true,
            actionDecision = RouteDecision.SetTimer(180, "3分タイマーを開始"),
            rawActionType = "set_timer",
        )
        assertEquals(
            ChatOutcome.LocalAction(RouteDecision.SetTimer(180, "3分タイマーを開始"), "3分タイマーを開始"),
            valid,
        )

        val rejected = ChatOutcomeClassifier.classify(
            httpStatus = 200,
            reply = "受け付けました",
            dispatched = false,
            queueId = null,
            error = null,
            requestWritten = true,
            hasAction = true,
            actionDecision = null,
            rawActionType = "unknown_cmd",
        )
        assertEquals(ChatOutcome.RejectedAction("unknown_cmd", "受け付けました"), rejected)
    }

    @Test
    fun deliveryPolicyNeverDeliversOrSpeaksForWatchSource() {
        for (headset in listOf(true, false)) {
            val plan = DeliveryPolicy.plan(headsetConnected = headset, source = CompanionProtocol.SOURCE_WATCH)
            assertFalse(plan.useTts)
            assertFalse(plan.requestFocus)
            assertFalse(plan.notify)
            assertFalse(plan.sendWatchReply)
            assertTrue(plan.ack)
            assertEquals(listOf(DeliveryStep.ACK), plan.steps)
        }
    }

    @Test
    fun stopwatchButtonsFitWatch5RoundContentOnOneLine() {
        val insetPx = RoundScreenInsets.insetPx(454, 454, isRound = true)
        val contentWidthDp = (454 - 2 * insetPx) / 2.0f
        val toggleWidthDp = maxOf(
            WearUiPolicy.MIN_TOUCH_TARGET_DP.toFloat(),
            WearUiPolicy.pillButtonWidthDp("停止".length),
        )
        val resetWidthDp = WearUiPolicy.pillButtonWidthDp("リセット".length)
        val rowWidthDp = toggleWidthDp + resetWidthDp + WearUiPolicy.STOPWATCH_BUTTON_GAP_DP
        assertTrue(
            "stopwatch button row $rowWidthDp dp must fit in $contentWidthDp dp",
            rowWidthDp <= contentWidthDp - 12f,
        )
        assertTrue(WearUiPolicy.STOPWATCH_BUTTON_HEIGHT_DP >= WearUiPolicy.MIN_TOUCH_TARGET_DP)
    }
}

class LocalRoutinesInvariantTest {
    private fun rootFile(relativePath: String): File {
        val candidates = listOf(
            File("../$relativePath"),
            File(relativePath),
            File("apps/tools/watch-assistant/$relativePath"),
        )
        return candidates.firstOrNull { it.exists() }
            ?: error("missing file: $relativePath")
    }

    @Test
    fun wearAndPhoneHandleAllNewRoutesAndActionIntent() {
        val wearMain = rootFile("wear/src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt").readText()
        val phoneAssist = rootFile("phone/src/main/java/io/github/centervil/watchassistant/phone/assist/AssistActivity.kt").readText()
        for (content in listOf(wearMain, phoneAssist)) {
            assertTrue(content.contains("RouteDecision.Stopwatch"))
            assertTrue(content.contains("RouteDecision.QueryTime"))
            assertTrue(content.contains("RouteDecision.QueryDate"))
            assertTrue(content.contains("RouteDecision.QueryBattery"))
            assertTrue(content.contains("RouteDecision.OpenFlashlight"))
            assertTrue(content.contains("stopwatchActive"))
        }
        assertTrue(wearMain.contains("BACKEND_REPLY_SUPPRESSED"))
        assertTrue(wearMain.contains("受け付けました"))
        assertTrue(phoneAssist.contains("ChatOutcome.LocalAction"))
    }

    @Test
    fun wearNeverDisplaysOrLaunchesQueueRepliesFromBackend() {
        val listener = rootFile("wear/src/main/java/io/github/centervil/watchassistant/wear/messaging/WearQueueReplyListenerService.kt").readText()
        assertFalse("WearQueueReplyListenerService must not launch MainActivity", listener.contains("startActivity"))
        assertFalse("WearQueueReplyListenerService must not deliver to UI bridge", listener.contains("deliverIfActive"))
        assertTrue(listener.contains("QUEUE_REPLY_RECEIVED"))
    }

    @Test
    fun phoneCompanionSupportsWatchSuppressionActionIntentAndStopwatchPersistence() {
        val delivery = rootFile("phone/src/main/java/io/github/centervil/watchassistant/phone/delivery/ReplyDeliveryManager.kt").readText()
        assertTrue(delivery.contains("DeliveryPolicy.plan(headset, item.source)"))
        assertTrue(delivery.contains("REPLY_DELIVERY_SKIPPED"))

        val client = rootFile("phone/src/main/java/io/github/centervil/watchassistant/phone/backend/HttpBackendClient.kt").readText()
        assertTrue(client.contains("ActionIntentParser.parse"))

        val listener = rootFile("phone/src/main/java/io/github/centervil/watchassistant/phone/messaging/PhoneAssistantListenerService.kt").readText()
        assertTrue(listener.contains("ChatOutcome.LocalAction"))
        assertTrue(listener.contains("ChatOutcome.RejectedAction"))

        val settings = rootFile("phone/src/main/java/io/github/centervil/watchassistant/phone/settings/CompanionSettings.kt").readText()
        assertTrue(settings.contains("loadStopwatch"))
        assertTrue(settings.contains("saveStopwatch"))
    }
}
