package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class ArcStateMapperTest {
    @Test
    fun mapsListeningToAnimatedListeningArc() {
        val mode = ArcStateMapper.map(AssistantUiState.LISTENING)
        assertEquals(ArcMode.LISTENING, mode)
        assertTrue(mode.animated)
    }

    @Test
    fun mapsPreparingToDistinctAnimatedArc() {
        val preparing = ArcStateMapper.map(AssistantUiState.PREPARING)
        val listening = ArcStateMapper.map(AssistantUiState.LISTENING)
        val processing = ArcStateMapper.map(AssistantUiState.PROCESSING)
        assertEquals(ArcMode.PREPARING, preparing)
        assertTrue(preparing.animated)
        assertNotEquals(listening, preparing)
        assertNotEquals(processing, preparing)
    }

    @Test
    fun mapsProcessingToDistinctAnimatedArc() {
        val processing = ArcStateMapper.map(AssistantUiState.PROCESSING)
        val listening = ArcStateMapper.map(AssistantUiState.LISTENING)
        assertEquals(ArcMode.PROCESSING, processing)
        assertTrue(processing.animated)
        assertNotEquals(listening, processing)
    }

    @Test
    fun keepsIdleResultAndErrorNonAnimated() {
        for (state in listOf(
            AssistantUiState.IDLE,
            AssistantUiState.RESULT,
            AssistantUiState.ERROR,
        )) {
            val mode = ArcStateMapper.map(state)
            assertFalse("state=$state should not animate", mode.animated)
            assertTrue(mode == ArcMode.STATIC_WEAK || mode == ArcMode.HIDDEN)
        }
    }

    @Test
    fun mapsEveryDeclaredState() {
        for (state in AssistantUiState.values()) {
            val mode = ArcStateMapper.map(state)
            assertTrue(mode in ArcMode.values())
        }
    }
}

class TimerCountdownTest {
    @Test
    fun computesRemainingSecondsCeilingToWholeSeconds() {
        assertEquals(180, TimerCountdown.remainingSeconds(180_000L, 0L))
        assertEquals(180, TimerCountdown.remainingSeconds(180_000L, 1L))
        assertEquals(180, TimerCountdown.remainingSeconds(180_000L, 999L))
        assertEquals(179, TimerCountdown.remainingSeconds(180_000L, 1_000L))
        assertEquals(179, TimerCountdown.remainingSeconds(180_000L, 1_001L))
    }

    @Test
    fun clampsAtZeroWhenElapsedOrOvershot() {
        assertEquals(0, TimerCountdown.remainingSeconds(1_000L, 1_000L))
        assertEquals(0, TimerCountdown.remainingSeconds(1_000L, 2_000L))
        assertEquals(0, TimerCountdown.remainingSeconds(0L, 0L))
    }

    @Test
    fun formatsClockForMinutesAndHours() {
        assertEquals("3:00", TimerCountdown.formatClock(180))
        assertEquals("0:09", TimerCountdown.formatClock(9))
        assertEquals("0:00", TimerCountdown.formatClock(0))
        assertEquals("59:59", TimerCountdown.formatClock(3599))
        assertEquals("1:00:00", TimerCountdown.formatClock(3600))
        assertEquals("1:00:05", TimerCountdown.formatClock(3605))
        assertEquals("0:00", TimerCountdown.formatClock(-5))
    }

    @Test
    fun computesClampedProgressFraction() {
        assertEquals(1f, TimerCountdown.progressFraction(180, 180), 0.0001f)
        assertEquals(0.5f, TimerCountdown.progressFraction(180, 90), 0.0001f)
        assertEquals(0f, TimerCountdown.progressFraction(180, 0), 0.0001f)
        assertEquals(1f, TimerCountdown.progressFraction(180, 999), 0.0001f)
        assertEquals(0f, TimerCountdown.progressFraction(0, 0), 0.0001f)
    }
}

class WearUiPolicyTest {
    @Test
    fun touchTargetMeetsWearGuideline() {
        assertTrue(WearUiPolicy.MIN_TOUCH_TARGET_DP >= 48)
        assertTrue(WearUiPolicy.PRIMARY_BUTTON_HEIGHT_DP >= WearUiPolicy.MIN_TOUCH_TARGET_DP)
        assertTrue(WearUiPolicy.isValidTouchTarget(WearUiPolicy.MIN_TOUCH_TARGET_DP))
        assertFalse(WearUiPolicy.isValidTouchTarget(WearUiPolicy.MIN_TOUCH_TARGET_DP - 1))
    }

    @Test
    fun arcGeometryIsWithinCircle() {
        assertTrue(WearUiPolicy.ARC_SWEEP_MIN_DEGREES > 0f)
        assertTrue(WearUiPolicy.ARC_SWEEP_MAX_DEGREES > WearUiPolicy.ARC_SWEEP_MIN_DEGREES)
        assertTrue(WearUiPolicy.ARC_SWEEP_MAX_DEGREES <= 360f)
        assertTrue(WearUiPolicy.TIMER_RING_SIZE_DP >= 88)
    }

    @Test
    fun timerButtonRowFitsWatch5RoundContentWithFullLabelsOnOneLine() {
        val insetPx = RoundScreenInsets.insetPx(454, 454, isRound = true)
        val contentWidthDp = (454 - 2 * insetPx) / 2.0f
        val contentHeightDp = (454 - 2 * insetPx) / 2.0f
        val closeWidthDp = WearUiPolicy.pillButtonWidthDp("閉じる".length)
        val repeatWidthDp = WearUiPolicy.pillButtonWidthDp("もう一度".length)
        val rowWidthDp = closeWidthDp + repeatWidthDp + WearUiPolicy.TIMER_BUTTON_GAP_DP
        val columnHeightDp = WearUiPolicy.TIMER_RING_SIZE_DP +
            WearUiPolicy.TIMER_BUTTON_TOP_MARGIN_DP +
            WearUiPolicy.TIMER_BUTTON_HEIGHT_DP
        assertTrue(
            "button row $rowWidthDp dp must fit in $contentWidthDp dp",
            rowWidthDp <= contentWidthDp - 12f,
        )
        assertTrue(
            "timer column $columnHeightDp dp must fit in $contentHeightDp dp",
            columnHeightDp <= contentHeightDp - 8f,
        )
        assertTrue(WearUiPolicy.TIMER_BUTTON_HEIGHT_DP >= WearUiPolicy.MIN_TOUCH_TARGET_DP)
    }
}

class WearUiInvariantTest {
    private fun wearFile(relativePath: String): File {
        val candidates = listOf(
            File("../wear/$relativePath"),
            File("wear/$relativePath"),
            File("apps/tools/watch-assistant/wear/$relativePath"),
        )
        return candidates.firstOrNull { it.exists() }
            ?: error("missing wear file: $relativePath")
    }

    @Test
    fun mainUiHasNoPersistentLogOrUpdateButton() {
        val main = wearFile("src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt").readText()
        assertFalse("main UI must not link to LogsActivity", main.contains("LogsActivity"))
        assertFalse("main UI must not have a persistent log button", main.contains("logsButton"))
        assertFalse("main UI must not have a persistent update button", main.contains("updateButton"))
        assertFalse("main UI must not use slim framework Button widgets", main.contains("android.widget.Button"))
        assertTrue("main UI should draw the edge arc", main.contains("ArcView"))
        assertTrue("main UI should use pill buttons", main.contains("PillButton"))
    }

    @Test
    fun pillButtonEnforcesTouchTargetAndRoundedShape() {
        val pill = wearFile("src/main/java/io/github/centervil/watchassistant/wear/ui/PillButton.kt").readText()
        assertTrue(pill.contains("cornerRadius"))
        assertTrue(pill.contains("MIN_TOUCH_TARGET_DP"))
        assertTrue(pill.contains("RippleDrawable"))
        assertTrue(pill.contains("PILL_BUTTON_TEXT_SIZE_SP"))
        assertTrue(pill.contains("PILL_BUTTON_HORIZONTAL_PADDING_DP"))
        assertTrue(pill.contains("maxLines = 1"))
    }

    @Test
    fun timerButtonsUsePolicySizingAndStaySingleLine() {
        val main = wearFile("src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt").readText()
        assertTrue(main.contains("TIMER_BUTTON_HEIGHT_DP"))
        assertTrue(main.contains("TIMER_BUTTON_GAP_DP"))
        assertTrue(main.contains("TIMER_BUTTON_TOP_MARGIN_DP"))
        assertTrue(main.contains("TIMER_RING_SIZE_DP"))
    }

    @Test
    fun arcViewStopsAnimationOnDetachAndModeChange() {
        val arc = wearFile("src/main/java/io/github/centervil/watchassistant/wear/ui/ArcView.kt").readText()
        assertTrue(arc.contains("onDetachedFromWindow"))
        assertTrue(arc.contains("cancel()"))
        assertTrue(arc.contains("ArcStateMapper"))
    }

    @Test
    fun preparingAndListeningAreDistinguishableWithoutText() {
        val arc = wearFile("src/main/java/io/github/centervil/watchassistant/wear/ui/ArcView.kt").readText()
        // 準備中は灰色の破線、聞き取り中は緑の太い実線。文字を読まなくても区別できること。
        assertTrue(arc.contains("DashPathEffect"))
        assertTrue(arc.contains("PREPARING_COLOR = 0xFF757575"))
        assertTrue(arc.contains("LISTENING_COLOR = 0xFF00E676"))
        val main = wearFile("src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt").readText()
        val readyIdx = main.indexOf("AssistantEvents.LISTEN_READY")
        assertTrue(readyIdx >= 0)
        assertTrue(main.substring(0, readyIdx).takeLast(400).contains("Haptics.vibrate(this@MainActivity, 40L)"))
    }

    @Test
    fun logsRetrievalPathRemainsAvailable() {
        val manifest = wearFile("src/main/AndroidManifest.xml").readText()
        assertTrue(manifest.contains(".LogsActivity"))
        assertTrue(manifest.contains("screenOrientation=\"nosensor\""))
        assertTrue(wearFile("src/main/java/io/github/centervil/watchassistant/wear/LogsActivity.kt").exists())
        assertTrue(wearFile("src/main/java/io/github/centervil/watchassistant/wear/logging/LogUploader.kt").exists())
        assertTrue(wearFile("src/main/java/io/github/centervil/watchassistant/wear/logging/EventLogger.kt").exists())
    }

    @Test
    fun releaseDebugUtteranceContainsNoInjectionMarkers() {
        val release = wearFile("src/release/java/io/github/centervil/watchassistant/wear/debug/DebugUtterance.kt").readText()
        val main = wearFile("src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt").readText()
        val markers = listOf("DEBUG_UTTERANCE", "DEBUG_UI_STATE", "DEBUG_UI_TEXT", "debug_inject")
        for (marker in markers) {
            assertFalse("release source must not contain $marker", release.contains(marker))
            assertFalse("main source must not contain debug marker $marker", main.contains(marker))
        }
    }

    @Test
    fun timerScreenUsesEndTimeBasedDisplayOnlyCountdown() {
        val main = wearFile("src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt").readText()
        assertTrue(main.contains("TimerCountdown.remainingSeconds"))
        assertTrue(main.contains("TimerRingView"))
        val startIdx = main.indexOf("timerLauncher.startTimer(decision.durationSeconds)")
        val displayIdx = main.indexOf("showTimerScreen(decision.durationSeconds)")
        assertTrue("timer launch must exist", startIdx >= 0)
        assertTrue("timer result screen must be shown after launch", displayIdx > startIdx)
        val ring = wearFile("src/main/java/io/github/centervil/watchassistant/wear/ui/TimerRingView.kt").readText()
        assertTrue(ring.contains("TimerCountdown.formatClock"))
        assertTrue(ring.contains("TimerCountdown.progressFraction"))
    }
}
