package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecognitionServiceSelectorTest {
    private val self = "io.github.centervil.watchassistant/io.github.centervil.watchassistant.wear.assist.WatchAssistantRecognitionService"
    private val google = "com.google.android.googlequicksearchbox/com.google.android.voicesearch.serviceapi.GoogleRecognitionService"
    private val other = "com.example.recognizer/com.example.recognizer.RecognizerService"

    @Test
    fun usesSystemDefaultWhenItIsNotSelf() {
        val selection = RecognitionServiceSelector.select(
            defaultComponent = google,
            availableComponents = listOf(self, google),
            selfComponents = setOf(self),
        )
        assertEquals(google, selection.component)
        assertEquals(RecognitionServiceSelection.REASON_DEFAULT, selection.reason)
        assertTrue(selection.usable)
    }

    @Test
    fun avoidsSelfWhenSelfIsSystemDefault() {
        val selection = RecognitionServiceSelector.select(
            defaultComponent = self,
            availableComponents = listOf(self, google),
            selfComponents = setOf(self),
        )
        assertEquals(google, selection.component)
        assertEquals(RecognitionServiceSelection.REASON_FALLBACK, selection.reason)
    }

    @Test
    fun prefersDeterministicFallbackWhenMultipleNonSelfServicesExist() {
        val selection = RecognitionServiceSelector.select(
            defaultComponent = self,
            availableComponents = listOf(self, other, google),
            selfComponents = setOf(self),
        )
        assertEquals(other, selection.component)
        assertEquals(RecognitionServiceSelection.REASON_FALLBACK, selection.reason)
    }

    @Test
    fun reportsOnlySelfInsteadOfCreatingSelfLoop() {
        val selection = RecognitionServiceSelector.select(
            defaultComponent = self,
            availableComponents = listOf(self),
            selfComponents = setOf(self),
        )
        assertNull(selection.component)
        assertEquals(RecognitionServiceSelection.REASON_ONLY_SELF, selection.reason)
        assertFalse(selection.usable)
    }

    @Test
    fun reportsNoneWhenNoRecognitionServiceExists() {
        val selection = RecognitionServiceSelector.select(
            defaultComponent = null,
            availableComponents = emptyList(),
            selfComponents = emptySet(),
        )
        assertNull(selection.component)
        assertEquals(RecognitionServiceSelection.REASON_NONE, selection.reason)
    }

    @Test
    fun ignoresBlankAndDuplicateCandidates() {
        val selection = RecognitionServiceSelector.select(
            defaultComponent = "  ",
            availableComponents = listOf("", self, other, other),
            selfComponents = setOf(self),
        )
        assertEquals(other, selection.component)
        assertEquals(RecognitionServiceSelection.REASON_FALLBACK, selection.reason)
    }

    @Test
    fun fallsBackWhenNonSelfDefaultIsNotAvailable() {
        val selection = RecognitionServiceSelector.select(
            defaultComponent = "com.missing/.Recognizer",
            availableComponents = listOf(self, other),
            selfComponents = setOf(self),
        )
        assertEquals(other, selection.component)
        assertEquals(RecognitionServiceSelection.REASON_FALLBACK, selection.reason)
    }
}

class ListenLatencyMetricsTest {
    @Test
    fun excludesPermissionDialogWaitFromListenStart() {
        val metrics = ListenLatencyMetrics.listenStart(
            now = 22_069L,
            launchStartedAt = 1_000L,
            permissionReadyAt = 22_051L,
        )
        assertEquals(21_069L, metrics.totalMs)
        assertEquals(21_051L, metrics.permissionWaitMs)
        assertEquals(18L, metrics.excludingPermissionMs)
    }

    @Test
    fun reportsZeroPermissionWaitWhenPermissionWasAlreadyGranted() {
        val metrics = ListenLatencyMetrics.listenStart(
            now = 1_185L,
            launchStartedAt = 1_000L,
            permissionReadyAt = 1_000L,
        )
        assertEquals(185L, metrics.totalMs)
        assertEquals(0L, metrics.permissionWaitMs)
        assertEquals(185L, metrics.excludingPermissionMs)
    }

    @Test
    fun clampsInvalidClockValues() {
        val beforeLaunch = ListenLatencyMetrics.listenStart(
            now = 1_100L,
            launchStartedAt = 1_000L,
            permissionReadyAt = 900L,
        )
        assertEquals(100L, beforeLaunch.totalMs)
        assertEquals(0L, beforeLaunch.permissionWaitMs)
        assertEquals(100L, beforeLaunch.excludingPermissionMs)

        val afterNow = ListenLatencyMetrics.listenStart(
            now = 1_100L,
            launchStartedAt = 1_000L,
            permissionReadyAt = 1_200L,
        )
        assertEquals(100L, afterNow.totalMs)
        assertEquals(100L, afterNow.permissionWaitMs)
        assertEquals(0L, afterNow.excludingPermissionMs)
    }
}

class RoundScreenInsetsTest {
    @Test
    fun returnsZeroForNonRoundScreens() {
        assertEquals(0, RoundScreenInsets.insetPx(454, 454, isRound = false))
    }

    @Test
    fun computesInsetFromShorterSide() {
        assertEquals(67, RoundScreenInsets.insetPx(454, 454, isRound = true))
        assertEquals(67, RoundScreenInsets.insetPx(454, 600, isRound = true))
    }

    @Test
    fun returnsZeroForInvalidDimensions() {
        assertEquals(0, RoundScreenInsets.insetPx(0, 454, isRound = true))
        assertEquals(0, RoundScreenInsets.insetPx(454, -1, isRound = true))
    }
}
