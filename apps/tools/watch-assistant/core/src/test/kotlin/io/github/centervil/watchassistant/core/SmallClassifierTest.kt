package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SmallClassifierTest {
    @Test
    fun testClassifierThresholdAndConfidence() {
        val (choice, conf) = SmallClassifier.classify("3分タイマーかけて")
        assertEquals("timer", choice)
        assertTrue(conf >= SmallClassifier.THRESHOLD)

        val (otherChoice, _) = SmallClassifier.classify("明日の天気はどうかな")
        assertEquals("other", otherChoice)
    }
}
