package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FillerFilterTest {
    @Test
    fun identifiesFillersOnly() {
        assertTrue(FillerFilter.isFillerOnly(""))
        assertTrue(FillerFilter.isFillerOnly("   "))
        assertTrue(FillerFilter.isFillerOnly("えー"))
        assertTrue(FillerFilter.isFillerOnly("えっと"))
        assertTrue(FillerFilter.isFillerOnly("あのー"))
        assertTrue(FillerFilter.isFillerOnly("あー"))
        assertTrue(FillerFilter.isFillerOnly("んー"))
        assertTrue(FillerFilter.isFillerOnly("うーん"))
        assertTrue(FillerFilter.isFillerOnly("え、あの、えーと"))
        assertTrue(FillerFilter.isFillerOnly("えーっと…"))
    }

    @Test
    fun doesNotClassifyMeaningfulCommandsAsFiller() {
        assertFalse(FillerFilter.isFillerOnly("3分タイマー"))
        assertFalse(FillerFilter.isFillerOnly("えーと3分タイマー"))
        assertFalse(FillerFilter.isFillerOnly("あのストップウォッチ止めて"))
        assertFalse(FillerFilter.isFillerOnly("今何時"))
        assertFalse(FillerFilter.isFillerOnly("タイマー"))
        assertFalse(FillerFilter.isFillerOnly("うん、明日"))
    }
}

class UtteranceAccumulatorTest {
    @Test
    fun accumulatesAndStitchesContinuousAndDisjointPartials() {
        val acc = UtteranceAccumulator()
        assertEquals("", acc.currentText)

        // Continuous prefix growth
        assertEquals("3分", acc.onPartial("3分"))
        assertEquals("3分タイマー", acc.onPartial("3分タイマー"))
        assertEquals("3分タイマー", acc.currentText)

        // Final result matches
        assertEquals("3分タイマー", acc.onFinal("3分タイマー"))
    }

    @Test
    fun stitchesDisjointPartialsWhenSegmentResets() {
        val acc = UtteranceAccumulator()
        acc.onPartial("3分後に")
        // Engine delivers a new segment without prefix
        acc.onPartial("教えて")
        assertEquals("3分後に 教えて", acc.currentText)

        val completed = acc.onFinal("教えて")
        assertEquals("3分後に 教えて", completed)
    }

    @Test
    fun resetsAccumulatedState() {
        val acc = UtteranceAccumulator()
        acc.onPartial("こんにちは")
        acc.reset()
        assertEquals("", acc.currentText)
    }
}
