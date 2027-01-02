package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class JapaneseTimeParserTest {
    @Test
    fun parsesMinutesAndSeconds() {
        assertEquals(180, JapaneseTimeParser.parseDurationSeconds("3分タイマー"))
        assertEquals(180, JapaneseTimeParser.parseDurationSeconds("タイマー3分"))
        assertEquals(90, JapaneseTimeParser.parseDurationSeconds("1分30秒タイマー"))
        assertEquals(10, JapaneseTimeParser.parseDurationSeconds("10秒タイマー"))
        assertEquals(3600, JapaneseTimeParser.parseDurationSeconds("1時間タイマー"))
        assertEquals(5400, JapaneseTimeParser.parseDurationSeconds("1時間30分タイマー"))
    }

    @Test
    fun parsesKanjiAndFullWidthDigits() {
        assertEquals(180, JapaneseTimeParser.parseDurationSeconds("三分タイマー"))
        assertEquals(10, JapaneseTimeParser.parseDurationSeconds("十秒タイマー"))
        assertEquals(1800, JapaneseTimeParser.parseDurationSeconds("三十分タイマー"))
        assertEquals(90, JapaneseTimeParser.parseDurationSeconds("１分３０秒タイマー"))
        assertEquals(5400, JapaneseTimeParser.parseDurationSeconds("一時間三十分タイマー"))
        assertEquals(23, JapaneseTimeParser.parseDurationSeconds("二十三秒タイマー"))
    }

    @Test
    fun rejectsMissingOrZeroOrTooLongDuration() {
        assertNull(JapaneseTimeParser.parseDurationSeconds("タイマー"))
        assertNull(JapaneseTimeParser.parseDurationSeconds("0秒タイマー"))
        assertNull(JapaneseTimeParser.parseDurationSeconds("0分タイマー"))
        assertNull(JapaneseTimeParser.parseDurationSeconds("25時間タイマー"))
    }

    @Test
    fun parsesAlarmTime() {
        assertEquals(JapaneseTimeParser.AlarmTime(7, 0), JapaneseTimeParser.parseAlarmTime("7時にアラーム"))
        assertEquals(JapaneseTimeParser.AlarmTime(7, 30), JapaneseTimeParser.parseAlarmTime("7時30分にアラーム"))
        assertEquals(JapaneseTimeParser.AlarmTime(19, 5), JapaneseTimeParser.parseAlarmTime("十九時五分にアラーム"))
        assertEquals(JapaneseTimeParser.AlarmTime(7, 0), JapaneseTimeParser.parseAlarmTime("七時にアラーム"))
    }

    @Test
    fun doesNotTreatHourDurationAsAlarmTime() {
        assertNull(JapaneseTimeParser.parseAlarmTime("1時間タイマー"))
        assertEquals(3600, JapaneseTimeParser.parseDurationSeconds("1時間タイマー"))
    }

    @Test
    fun ignoresOutOfRangeAlarmTime() {
        assertNull(JapaneseTimeParser.parseAlarmTime("24時にアラーム"))
        assertNull(JapaneseTimeParser.parseAlarmTime("7時60分にアラーム"))
    }
}

class CommandRouterTest {
    @Test
    fun routesTimerCommands() {
        assertEquals(
            RouteDecision.SetTimer(180, "3分タイマーを開始"),
            CommandRouter.route("3分タイマー"),
        )
        assertEquals(
            RouteDecision.SetTimer(10, "10秒タイマーを開始"),
            CommandRouter.route(" 十秒タイマー "),
        )
        assertEquals(
            RouteDecision.SetTimer(90, "1分30秒タイマーを開始"),
            CommandRouter.route("1分30秒タイマー"),
        )
    }

    @Test
    fun routesAlarmCommands() {
        assertEquals(
            RouteDecision.SetAlarm(7, 0, "7時にアラームを設定"),
            CommandRouter.route("7時にアラーム"),
        )
        assertEquals(
            RouteDecision.SetAlarm(7, 30, "7時30分にアラームを設定"),
            CommandRouter.route("アラームを7時30分に"),
        )
    }

    @Test
    fun forwardsNonLocalTextToBackend() {
        assertEquals(
            RouteDecision.AskBackend("今日の予定は？"),
            CommandRouter.route("今日の予定は？"),
        )
        assertEquals(
            RouteDecision.AskBackend("こんにちは"),
            CommandRouter.route("こんにちは"),
        )
    }

    @Test
    fun returnsLocalErrorForIncompleteTimerOrAlarm() {
        assertTrue(CommandRouter.route("タイマー") is RouteDecision.LocalError)
        assertTrue(CommandRouter.route("アラーム") is RouteDecision.LocalError)
        assertTrue(CommandRouter.route("1時間アラーム") is RouteDecision.LocalError)
    }

    @Test
    fun returnsEmptyForBlankText() {
        assertEquals(RouteDecision.Empty, CommandRouter.route("   "))
    }
}

class ReplyTextFormatterTest {
    @Test
    fun formatsDurations() {
        assertEquals("10秒", ReplyTextFormatter.durationText(10))
        assertEquals("1分30秒", ReplyTextFormatter.durationText(90))
        assertEquals("3分", ReplyTextFormatter.durationText(180))
        assertEquals("1時間", ReplyTextFormatter.durationText(3600))
        assertEquals("1時間2分3秒", ReplyTextFormatter.durationText(3723))
    }

    @Test
    fun formatsConfirmations() {
        assertEquals("3分タイマーを開始", ReplyTextFormatter.timerStarted(180))
        assertEquals("3分タイマーを内蔵タイマーで開始", ReplyTextFormatter.timerStartedFallback(180))
        assertEquals("7時にアラームを設定", ReplyTextFormatter.alarmSet(7, 0))
        assertEquals("7時5分にアラームを設定", ReplyTextFormatter.alarmSet(7, 5))
    }
}

class UpdatePolicyTest {
    private val sixHours = AssistantProtocol.UPDATE_CHECK_INTERVAL_MILLIS
    private val fifteenMinutes = AssistantProtocol.UPDATE_FAILURE_RETRY_INTERVAL_MILLIS

    @Test
    fun checksFirstTimeAndAfterSixHoursOnSuccess() {
        assertTrue(UpdatePolicy.shouldCheck(nowMillis = 1_000L, lastSuccessMillis = 0L, lastFailureMillis = 0L))
        assertFalse(UpdatePolicy.shouldCheck(nowMillis = 1_000L, lastSuccessMillis = 1_000L, lastFailureMillis = 0L))
        assertFalse(
            UpdatePolicy.shouldCheck(
                nowMillis = 1_000L + fifteenMinutes,
                lastSuccessMillis = 1_000L,
                lastFailureMillis = 0L,
            ),
        )
        assertFalse(
            UpdatePolicy.shouldCheck(
                nowMillis = 1_000L + sixHours - 1L,
                lastSuccessMillis = 1_000L,
                lastFailureMillis = 0L,
            ),
        )
        assertTrue(
            UpdatePolicy.shouldCheck(
                nowMillis = 1_000L + sixHours,
                lastSuccessMillis = 1_000L,
                lastFailureMillis = 0L,
            ),
        )
    }

    @Test
    fun manualLaunchForceBypassesThrottle() {
        assertTrue(
            UpdatePolicy.shouldCheck(
                nowMillis = 1_000L,
                lastSuccessMillis = 1_000L,
                lastFailureMillis = 0L,
                force = true,
            ),
        )
        assertTrue(
            UpdatePolicy.shouldCheck(
                nowMillis = 1_000L,
                lastSuccessMillis = 0L,
                lastFailureMillis = 1_000L,
                force = true,
            ),
        )
    }

    @Test
    fun retriesAfterShortIntervalOnFailureWithoutConsumingSixHourThrottle() {
        assertFalse(UpdatePolicy.shouldCheck(nowMillis = 1_000L, lastSuccessMillis = 0L, lastFailureMillis = 1_000L))
        assertFalse(
            UpdatePolicy.shouldCheck(
                nowMillis = 1_000L + fifteenMinutes - 1L,
                lastSuccessMillis = 0L,
                lastFailureMillis = 1_000L,
            ),
        )
        assertTrue(
            UpdatePolicy.shouldCheck(
                nowMillis = 1_000L + fifteenMinutes,
                lastSuccessMillis = 0L,
                lastFailureMillis = 1_000L,
            ),
        )
    }

    @Test
    fun retriesAfterDownloadOrInstallFailureEvenImmediatelyAfterCheckSuccess() {
        val checkSucceededAt = 10_000L
        val downloadFailedAt = 10_500L
        assertFalse(
            UpdatePolicy.shouldCheck(
                nowMillis = downloadFailedAt + fifteenMinutes - 1L,
                lastSuccessMillis = checkSucceededAt,
                lastFailureMillis = downloadFailedAt,
            ),
        )
        assertTrue(
            UpdatePolicy.shouldCheck(
                nowMillis = downloadFailedAt + fifteenMinutes,
                lastSuccessMillis = checkSucceededAt,
                lastFailureMillis = downloadFailedAt,
            ),
        )
        // 同一ミリ秒でチェック成功→ダウンロード失敗が起きた場合も失敗側を優先して15分後に再試行できる
        assertTrue(
            UpdatePolicy.shouldCheck(
                nowMillis = checkSucceededAt + fifteenMinutes,
                lastSuccessMillis = checkSucceededAt,
                lastFailureMillis = checkSucceededAt,
            ),
        )
    }

    @Test
    fun usesSixHourThrottleOnceCheckSucceedsAfterPriorFailure() {
        val oldFailure = 1_000L
        val newSuccess = 1_000L + fifteenMinutes
        assertFalse(
            UpdatePolicy.shouldCheck(
                nowMillis = newSuccess + fifteenMinutes,
                lastSuccessMillis = newSuccess,
                lastFailureMillis = oldFailure,
            ),
        )
        assertTrue(
            UpdatePolicy.shouldCheck(
                nowMillis = newSuccess + sixHours,
                lastSuccessMillis = newSuccess,
                lastFailureMillis = oldFailure,
            ),
        )
    }

    @Test
    fun doesNotFreezeForeverWhenClockRollsBack() {
        assertTrue(UpdatePolicy.shouldCheck(nowMillis = 500L, lastSuccessMillis = 1_000L, lastFailureMillis = 0L))
        assertTrue(UpdatePolicy.shouldCheck(nowMillis = 500L, lastSuccessMillis = 0L, lastFailureMillis = 1_000L))
        assertTrue(
            UpdatePolicy.shouldCheck(
                nowMillis = 1_500L,
                lastSuccessMillis = 1_000L,
                lastFailureMillis = 2_000L,
            ),
        )
        assertTrue(UpdatePolicy.shouldCheck(nowMillis = 1_000L, lastSuccessMillis = -5L, lastFailureMillis = -1L))
    }

    @Test
    fun computesRemainingRetryDelayOnlyDuringActiveFailureThrottle() {
        assertEquals(
            fifteenMinutes - 500L,
            UpdatePolicy.remainingFailureRetryDelayMillis(1_500L, lastSuccessMillis = 0L, lastFailureMillis = 1_000L),
        )
        assertNull(
            UpdatePolicy.remainingFailureRetryDelayMillis(
                1_000L + fifteenMinutes,
                lastSuccessMillis = 0L,
                lastFailureMillis = 1_000L,
            ),
        )
        assertNull(
            UpdatePolicy.remainingFailureRetryDelayMillis(2_000L, lastSuccessMillis = 1_500L, lastFailureMillis = 1_000L),
        )
        assertNull(
            UpdatePolicy.remainingFailureRetryDelayMillis(500L, lastSuccessMillis = 0L, lastFailureMillis = 1_000L),
        )
    }

    @Test
    fun comparesSemanticVersions() {
        assertTrue(UpdatePolicy.isNewer("0.1.0", "watch-assistant-v0.2.0"))
        assertTrue(UpdatePolicy.isNewer("0.1.0", "watch-assistant-v0.1.1"))
        assertTrue(UpdatePolicy.isNewer("0.9.0", "watch-assistant-v1.0.0"))
        assertTrue(UpdatePolicy.isNewer("0.1", "watch-assistant-v0.1.1"))
        assertFalse(UpdatePolicy.isNewer("0.2.0", "watch-assistant-v0.2.0"))
        assertFalse(UpdatePolicy.isNewer("0.2.0", "watch-assistant-v0.1.9"))
        assertFalse(UpdatePolicy.isNewer("0.2.0", "invalid-tag"))
    }

    @Test
    fun parsesVersionsWithAndWithoutPrefix() {
        assertEquals(listOf(0, 1, 0), UpdatePolicy.parseVersion("0.1.0"))
        assertEquals(listOf(0, 1, 0), UpdatePolicy.parseVersion("v0.1.0"))
        assertEquals(listOf(1, 2, 3), UpdatePolicy.parseVersion("watch-assistant-v1.2.3"))
        assertNull(UpdatePolicy.parseVersion("watch-assistant-v"))
        assertNull(UpdatePolicy.parseVersion("release-1"))
    }
}

class BackendEndpointTest {
    @Test
    fun normalizesValidUrls() {
        assertEquals("http://100.64.0.10:8787", BackendEndpoint.normalizeBaseUrl(" http://100.64.0.10:8787/ "))
        assertEquals(
            "https://example.invalid/base",
            BackendEndpoint.normalizeBaseUrl("https://example.invalid/base/"),
        )
    }

    @Test
    fun rejectsInvalidUrls() {
        assertNull(BackendEndpoint.normalizeBaseUrl(""))
        assertNull(BackendEndpoint.normalizeBaseUrl("100.64.0.10:8787"))
        assertNull(BackendEndpoint.normalizeBaseUrl("ftp://example.invalid"))
        assertNull(BackendEndpoint.normalizeBaseUrl("http://"))
        assertNull(BackendEndpoint.normalizeBaseUrl("http://:8787"))
        assertNull(BackendEndpoint.normalizeBaseUrl("http://example invalid"))
        assertNull(BackendEndpoint.normalizeBaseUrl("http://<Tailscale上のホスト>:8787"))
        assertNull(BackendEndpoint.normalizeBaseUrl("http://<tailscale-host>:8787"))
        assertNull(BackendEndpoint.normalizeBaseUrl("https://<host>/api"))
        assertNull(BackendEndpoint.normalizeBaseUrl("http://host<test>:8787"))
        assertNull(BackendEndpoint.normalizeBaseUrl("http://host>test:8787"))
    }

    @Test
    fun buildsChatAndQueueUrls() {
        assertEquals(
            "http://100.64.0.10:8787/api/chat",
            BackendEndpoint.chatUrl("http://100.64.0.10:8787/"),
        )
        assertEquals("", BackendEndpoint.chatUrl("not a url"))
        assertEquals(
            "http://100.64.0.10:8787/api/muse-queue/item?id=abc123",
            BackendEndpoint.queueItemUrl("http://100.64.0.10:8787", "abc123"),
        )
        assertEquals(
            "http://100.64.0.10:8787/api/muse-queue/ack",
            BackendEndpoint.queueAckUrl("http://100.64.0.10:8787/"),
        )
        assertEquals("", BackendEndpoint.queueItemUrl("bad", "abc"))
        assertEquals("", BackendEndpoint.queueAckUrl(""))
    }
}
