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

class SilencePolicyTest {
    @org.junit.Test
    fun doesNotFinalizeBeforeFiveSecondsOfSilence() {
        // 発話活動 t=1000、認識サービスが t=2500 で区切っても送信しない
        org.junit.Assert.assertFalse(SilencePolicy.shouldFinalize(2_500L, 1_000L, true))
        org.junit.Assert.assertTrue(
            SilencePolicy.shouldContinue(2_500L, 0L, 1_000L, true),
        )
        org.junit.Assert.assertEquals(3_500L, SilencePolicy.remainingSilenceMillis(2_500L, 1_000L))
    }

    @org.junit.Test
    fun finalizesAfterFiveSecondsOfSilence() {
        org.junit.Assert.assertTrue(SilencePolicy.shouldFinalize(6_000L, 1_000L, true))
        org.junit.Assert.assertFalse(
            SilencePolicy.shouldContinue(6_000L, 0L, 1_000L, true),
        )
    }

    @org.junit.Test
    fun fillerOnlyNeverFinalizesButSessionCaps() {
        org.junit.Assert.assertFalse(SilencePolicy.shouldFinalize(30_000L, 1_000L, false))
        org.junit.Assert.assertTrue(SilencePolicy.shouldContinue(30_000L, 0L, 1_000L, false))
        org.junit.Assert.assertFalse(SilencePolicy.shouldContinue(60_000L, 0L, 1_000L, false))
    }
}
