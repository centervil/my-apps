package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SmallClassifierTest {
    @Test
    fun classifyTimerWithHighConfidence() {
        val result = SmallClassifier.classify("3分タイマーかけて")
        assertEquals("timer", result.label)
        assertTrue(result.confidence >= SmallClassifier.THRESHOLD)
    }

    @Test
    fun classifyOtherForGeneralQuestion() {
        val result = SmallClassifier.classify("明日の天気はどうかな")
        assertEquals("other", result.label)
    }

    @Test
    fun executableDecisionParsesParametersDeterministically() {
        val decision = SmallClassifier.executableDecision("5分だけ計っといて")
        assertTrue(decision is RouteDecision.SetTimer)
        assertEquals(300, (decision as RouteDecision.SetTimer).durationSeconds)
    }

    @Test
    fun abstainsOnTrickyNegatives() {
        // Held-out false-execution candidates from the threshold measurement.
        assertNull(SmallClassifier.executableDecision("今何時ごろに着く"))
        assertNull(SmallClassifier.executableDecision("電池の寿命はどれくらい"))
        assertNull(SmallClassifier.executableDecision("タイマーのおすすめは"))
        assertNull(SmallClassifier.executableDecision("リビングの照明をつけて"))
        assertNull(SmallClassifier.executableDecision("明日の天気は"))
    }

    @Test
    fun abstainsWhenParametersCannotBeParsed() {
        assertNull(SmallClassifier.executableDecision("タイマーかけて"))
    }

    @Test
    fun testNfkcNormalizationAndHalfWidthKatakana() {
        // Full-width numbers / half-width kana normalization parity with Python NFKC
        val norm1 = JapaneseTimeParser.normalize("３分タイマー")
        assertEquals("3分タイマー", norm1)
        val decision = SmallClassifier.executableDecision("３分タイマーかけて")
        assertTrue(decision is RouteDecision.SetTimer)
        assertEquals(180, (decision as RouteDecision.SetTimer).durationSeconds)
    }
}
