package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ClassifierAuditQueueTest {
    @Test
    fun addsRecordAndTrimsMaxAndExpiration() {
        val now = 1_000_000_000L
        var items = emptyList<ClassifierAuditRecord>()
        // i=1: utteredAt = now + 1000 = 1000001000
        items = ClassifierAuditQueuePolicy.addRecord(
            items,
            ClassifierAuditRecord(
                requestId = "req-1",
                source = "watch",
                text = "3分タイマー",
                classifierLabel = "timer",
                confidence = 0.95,
                executedAction = "timer",
                utteredAtEpochMs = now + 1000L,
            ),
            now + 15_000L,
        )
        assertEquals(1, items.size)
        assertFalse(items[0].followupWithin60s)

        // req-2: utteredAt = now + 2000 = 1000002000 (diff = 1000ms <= 60000 from req-1)
        items = ClassifierAuditQueuePolicy.addRecord(
            items,
            ClassifierAuditRecord(
                requestId = "req-2",
                source = "watch",
                text = "ストップ",
                classifierLabel = "stopwatch",
                confidence = 0.92,
                executedAction = "stopwatch",
                utteredAtEpochMs = now + 2000L,
            ),
            now + 17_000L,
        )
        assertEquals(2, items.size)
        assertTrue(items[0].followupWithin60s) // req-1 has followup req-2
        assertFalse(items[1].followupWithin60s) // req-2 has no followup yet
    }

    @Test
    fun expiresOldRecords() {
        val now = 10_000_000_000L
        val oldRecord = ClassifierAuditRecord(
            requestId = "old",
            source = "watch",
            text = "古い発話",
            classifierLabel = "timer",
            confidence = 0.9,
            executedAction = null,
            utteredAtEpochMs = now - ClassifierAuditQueuePolicy.RETENTION_MILLIS - 1000L,
        )
        val items = listOf(oldRecord)
        val expired = ClassifierAuditQueuePolicy.expireAndTrim(items, now)
        assertTrue(expired.isEmpty())
    }

    @Test
    fun codecRoundTrip() {
        val items = listOf(
            ClassifierAuditRecord("r1", "watch", "3分タイマー", "timer", 0.95,
                "timer", 123456789L, followupWithin60s = true),
            ClassifierAuditRecord("r2", "earbuds", "明日の天気は", "other", 0.4,
                null, 123456999L),
        )
        assertEquals(items, ClassifierAuditCodec.decode(ClassifierAuditCodec.encode(items)))
        assertTrue(ClassifierAuditCodec.decode("garbage").isEmpty())
    }
}
