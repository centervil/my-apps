package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class ChatOutcomeClassifierTest {
    @Test
    fun classifiesSelfAnswer() {
        val outcome = ChatOutcomeClassifier.classify(
            httpStatus = 200,
            reply = "こんにちは",
            dispatched = false,
            queueId = null,
            error = null,
            requestWritten = true,
        )
        assertEquals(ChatOutcome.SelfAnswer("こんにちは"), outcome)
    }

    @Test
    fun classifiesDispatchWithQueueId() {
        val outcome = ChatOutcomeClassifier.classify(
            httpStatus = 200,
            reply = "Museに聞いてます。",
            dispatched = true,
            queueId = "abc123",
            error = null,
            requestWritten = true,
        )
        assertEquals(ChatOutcome.Dispatched("Museに聞いてます。", "abc123"), outcome)
    }

    @Test
    fun rejectsDispatchWithoutQueueId() {
        val outcome = ChatOutcomeClassifier.classify(
            httpStatus = 200,
            reply = "Museに聞いてます。",
            dispatched = true,
            queueId = "",
            error = null,
            requestWritten = true,
        )
        assertTrue(outcome is ChatOutcome.Failure)
        assertEquals(ErrorCodes.BAD_RESPONSE, (outcome as ChatOutcome.Failure).errorCode)
        assertFalse(outcome.retryable)
    }

    @Test
    fun rejectsBlankReplyAndHttpErrors() {
        val blank = ChatOutcomeClassifier.classify(200, "  ", false, null, null, true)
        assertEquals(ErrorCodes.BAD_RESPONSE, (blank as ChatOutcome.Failure).errorCode)
        assertFalse(blank.retryable)

        val http = ChatOutcomeClassifier.classify(502, null, false, null, "bad gateway", true)
        assertEquals(ErrorCodes.HTTP_ERROR, (http as ChatOutcome.Failure).errorCode)
        assertEquals("bad gateway", http.message)
        assertFalse("HTTP response means server may have processed request", http.retryable)
    }

    @Test
    fun onlyPreSendNetworkFailuresAreSafelyRetryable() {
        val connectFail = ChatOutcomeClassifier.networkFailure(ErrorCodes.UNREACHABLE, "接続できません", requestWritten = false)
        assertTrue(connectFail.retryable)
        val afterWrite = ChatOutcomeClassifier.networkFailure(ErrorCodes.TIMEOUT, "タイムアウト", requestWritten = true)
        assertFalse(afterWrite.retryable)
        val notConfigured = ChatOutcomeClassifier.networkFailure(ErrorCodes.NOT_CONFIGURED, "未設定", requestWritten = false)
        assertFalse(notConfigured.retryable)
    }
}

class PollScheduleTest {
    @Test
    fun stepsIntervalFromFifteenSecondsToSixtySeconds() {
        assertEquals(15_000L, PollSchedule.intervalMillis(0L))
        assertEquals(15_000L, PollSchedule.intervalMillis(59_999L))
        assertEquals(30_000L, PollSchedule.intervalMillis(60_000L))
        assertEquals(30_000L, PollSchedule.intervalMillis(299_999L))
        assertEquals(60_000L, PollSchedule.intervalMillis(300_000L))
        assertEquals(60_000L, PollSchedule.intervalMillis(10_000_000L))
    }

    @Test
    fun expiresAtTwoHourDeadline() {
        val dispatched = 1_000_000L
        assertFalse(PollSchedule.isExpired(dispatched, dispatched + CompanionProtocol.POLL_DEADLINE_MILLIS - 1))
        assertTrue(PollSchedule.isExpired(dispatched, dispatched + CompanionProtocol.POLL_DEADLINE_MILLIS))
        assertNull(PollSchedule.nextPollAtMillis(dispatched, dispatched + CompanionProtocol.POLL_DEADLINE_MILLIS))
        assertEquals(
            dispatched + CompanionProtocol.POLL_DEADLINE_MILLIS,
            PollSchedule.nextPollAtMillis(dispatched, dispatched + CompanionProtocol.POLL_DEADLINE_MILLIS - 1),
        )
    }

    @Test
    fun ackRetryBacksOffAndCaps() {
        assertEquals(5_000L, AckRetry.delayMillis(1))
        assertEquals(10_000L, AckRetry.delayMillis(2))
        assertEquals(20_000L, AckRetry.delayMillis(3))
        assertEquals(40_000L, AckRetry.delayMillis(4))
        assertEquals(60_000L, AckRetry.delayMillis(5))
        assertEquals(60_000L, AckRetry.delayMillis(20))
    }
}

class MuseQueueTest {
    private val t0 = 1_700_000_000_000L

    @Test
    fun persistsAndRestoresQueueAcrossRestart() {
        val items = listOf(
            QueuedReply(
                id = "q1",
                source = "watch",
                status = QueueStatus.ANSWERED,
                reply = "一行目。\n二行目\tタブもOK",
                dispatchedAtMillis = t0,
                nextPollAtMillis = null,
                answeredAtMillis = t0 + 1_000,
                ackAttempts = 2,
                nextAckAtMillis = t0 + 9_000,
            ),
            QueuedReply(
                id = "q2",
                source = "earbuds",
                status = QueueStatus.DELIVERED,
                reply = "Museからの返答です。",
                dispatchedAtMillis = t0 + 5_000,
                nextPollAtMillis = null,
                deliveredAtMillis = t0 + 8_000,
                ackAttempts = 0,
                nextAckAtMillis = t0 + 8_000,
            ),
        )
        val encoded = MuseQueueCodec.encode(items)
        assertEquals(items, MuseQueueCodec.decode(encoded))
    }

    @Test
    fun codecSkipsMalformedLinesAndEmptyInput() {
        assertEquals(emptyList<QueuedReply>(), MuseQueueCodec.decode(""))
        assertEquals(emptyList<QueuedReply>(), MuseQueueCodec.decode("broken\nv1\tbad"))
        val valid = MuseQueueCodec.encode(
            listOf(QueuedReply("id", "watch", QueueStatus.PENDING, "", t0, t0 + 15_000)),
        )
        val decoded = MuseQueueCodec.decode("garbage\n$valid\n")
        assertEquals(1, decoded.size)
        assertEquals("id", decoded.first().id)
    }

    @Test
    fun dispatchesDeduplicateByQueueIdAndPersistPending() {
        val added = MuseQueue.addDispatched(emptyList(), "q1", "watch", t0)
        assertEquals(1, added.size)
        assertEquals(QueueStatus.PENDING, added[0].status)
        assertEquals(t0 + 15_000L, added[0].nextPollAtMillis)
        val duplicate = MuseQueue.addDispatched(added, "q1", "watch", t0 + 100)
        assertEquals(added, duplicate)
    }

    @Test
    fun pollTransitionsPendingToAnsweredAndSchedulesNextPoll() {
        val pending = MuseQueue.addDispatched(emptyList(), "q1", "watch", t0)
        val stillPending = MuseQueue.onPollPending(pending, "q1", answered = false, reply = "", now = t0 + 15_000)
        assertEquals(QueueStatus.PENDING, stillPending[0].status)
        assertEquals(t0 + 30_000L, stillPending[0].nextPollAtMillis)

        val answered = MuseQueue.onPollPending(stillPending, "q1", answered = true, reply = "答え", now = t0 + 30_000)
        assertEquals(QueueStatus.ANSWERED, answered[0].status)
        assertEquals("答え", answered[0].reply)
        assertEquals(t0 + 30_000, answered[0].answeredAtMillis)
        assertNull(answered[0].nextPollAtMillis)
    }

    @Test
    fun deliveredStateSurvivesAckFailureWithoutRedelivery() {
        val answered = MuseQueue.addAnswered(emptyList(), "q1", "earbuds", "返答本文", t0)
        assertEquals(QueueStatus.ANSWERED, answered[0].status)
        val delivered = MuseQueue.markDelivered(answered, "q1", t0 + 5_000)
        assertEquals(QueueStatus.DELIVERED, delivered[0].status)
        assertEquals(t0 + 5_000, delivered[0].deliveredAtMillis)
        assertEquals(t0 + 5_000, delivered[0].nextAckAtMillis)
        val ackFailed = MuseQueue.onAckFailure(delivered, "q1", t0 + 5_000)
        assertEquals(QueueStatus.DELIVERED, ackFailed[0].status)
        assertEquals(1, ackFailed[0].ackAttempts)
        assertEquals(t0 + 10_000, ackFailed[0].nextAckAtMillis)
        val restored = MuseQueueCodec.decode(MuseQueueCodec.encode(ackFailed))
        assertEquals(QueueStatus.DELIVERED, restored[0].status)
        assertEquals("返答本文", restored[0].reply)
        val acked = MuseQueue.onAckSuccess(restored, "q1")
        assertTrue(acked.isEmpty())
    }

    @Test
    fun markDeliveredIsIdempotentForDuplicateCalls() {
        val delivered = MuseQueue.addAnswered(emptyList(), "q1", "watch", "r", t0)
            .let { MuseQueue.markDelivered(it, "q1", t0 + 100) }
        val again = MuseQueue.markDelivered(delivered, "q1", t0 + 200)
        assertEquals(delivered, again)
    }

    @Test
    fun expirySeparatesPollingAndAckDeadlines() {
        val pending = MuseQueue.addDispatched(emptyList(), "q1", "watch", t0)
        val answered = MuseQueue.addAnswered(pending, "q2", "earbuds", "r", t0)
        val withQ3 = MuseQueue.addAnswered(answered, "q3", "watch", "r", t0)
        val delivered = MuseQueue.markDelivered(withQ3, "q3", t0)
        val result = MuseQueue.expire(
            delivered,
            t0 + CompanionProtocol.POLL_DEADLINE_MILLIS + 1,
        )
        assertEquals(setOf("q1", "q2"), result.expired.map { it.id }.toSet())
        assertEquals(setOf("q3"), result.remaining.map { it.id }.toSet())

        val ackExpired = MuseQueue.expire(
            result.remaining,
            t0 + CompanionProtocol.ACK_DEADLINE_MILLIS + CompanionProtocol.POLL_DEADLINE_MILLIS + 1,
        )
        assertEquals(setOf("q3"), ackExpired.ackExpired.map { it.id }.toSet())
        assertTrue(ackExpired.remaining.isEmpty())
    }

    @Test
    fun dueSelectorsPickReadyWorkAndNextWakeup() {
        val pending = MuseQueue.addDispatched(emptyList(), "q1", "watch", t0)
        assertTrue(MuseQueue.dueForPoll(pending, t0 + 14_999).isEmpty())
        assertEquals(listOf("q1"), MuseQueue.dueForPoll(pending, t0 + 15_000).map { it.id })
        val answered = MuseQueue.addAnswered(pending, "q2", "watch", "r", t0)
        assertEquals(listOf("q2"), MuseQueue.dueForDelivery(answered).map { it.id })
        val delivered = MuseQueue.markDelivered(answered, "q2", t0 + 16_000)
        assertEquals(listOf("q2"), MuseQueue.dueForAck(delivered, t0 + 16_000).map { it.id })
        assertEquals(t0 + 15_000L, MuseQueue.nextWakeupAt(pending))
    }
}

class OutboxPolicyTest {
    private val t0 = 1_700_000_000_000L

    @Test
    fun deduplicatesRequestIdAndCapsItemsEvictingOldest() {
        var items = emptyList<OutboxRequest>()
        for (i in 1..6) {
            val res = OutboxPolicy.enqueue(
                items,
                OutboxRequest("r$i", "watch", "text $i", t0 + i, nextAttemptAtMillis = t0 + i),
                now = t0 + i,
            )
            assertEquals(if (i == 6) "r1" else null, res.evicted?.requestId)
            items = res.items
        }
        assertEquals(5, items.size)
        assertEquals(listOf("r2", "r3", "r4", "r5", "r6"), items.map { it.requestId })
        val dup = OutboxPolicy.enqueue(items, OutboxRequest("r4", "watch", "text 4", t0, nextAttemptAtMillis = t0), t0 + 10)
        assertEquals(items, dup.items)
        assertNull(dup.evicted)
    }

    @Test
    fun enqueueSchedulesFirstRetryAfterInitialBackoff() {
        val result = OutboxPolicy.enqueue(
            emptyList(),
            OutboxRequest("r1", "watch", "question", t0, nextAttemptAtMillis = t0),
            now = t0,
        )
        assertEquals(0, result.items.single().attempts)
        assertEquals(t0 + CompanionProtocol.OUTBOX_RETRY_BASE_MILLIS, result.items.single().nextAttemptAtMillis)
    }

    @Test
    fun ambiguousFailuresAreNotRetried() {
        val items = OutboxPolicy.enqueue(
            emptyList(),
            OutboxRequest("r1", "watch", "question", t0, nextAttemptAtMillis = t0),
            t0,
        ).items
        val result = OutboxPolicy.onFailure(items, "r1", ErrorCodes.TIMEOUT, safeToRetry = false, now = t0 + 5_000)
        assertTrue(result.items.isEmpty())
        assertEquals("not_safe_to_retry", result.droppedReason)
    }

    @Test
    fun safeFailuresBackOffUntilMaxAttemptsOrDeadline() {
        var items = OutboxPolicy.enqueue(
            emptyList(),
            OutboxRequest("r1", "watch", "question", t0, nextAttemptAtMillis = t0),
            t0,
        ).items
        val r1 = OutboxPolicy.onFailure(items, "r1", ErrorCodes.UNREACHABLE, true, t0 + 1_000)
        assertEquals("r1", r1.items.single().requestId)
        assertEquals(1, r1.items.single().attempts)
        assertEquals(t0 + 31_000, r1.items.single().nextAttemptAtMillis)
        assertNull(r1.droppedReason)
        items = r1.items
        val r2 = OutboxPolicy.onFailure(items, "r1", ErrorCodes.UNREACHABLE, true, t0 + 31_000)
        assertEquals(t0 + 91_000, r2.items.single().nextAttemptAtMillis)
        items = r2.items
        val r3 = OutboxPolicy.onFailure(items, "r1", ErrorCodes.UNREACHABLE, true, t0 + 91_000)
        assertEquals(t0 + 211_000, r3.items.single().nextAttemptAtMillis)
        items = r3.items
        val r4 = OutboxPolicy.onFailure(items, "r1", ErrorCodes.UNREACHABLE, true, t0 + 211_000)
        assertEquals(t0 + 451_000, r4.items.single().nextAttemptAtMillis)
        items = r4.items
        val r5 = OutboxPolicy.onFailure(items, "r1", ErrorCodes.UNREACHABLE, true, t0 + 451_000)
        assertTrue(r5.items.isEmpty())
        assertEquals("max_attempts", r5.droppedReason)
    }

    @Test
    fun deadlineDropsOldRequestsAndCodecRoundTrips() {
        val items = OutboxPolicy.enqueue(
            emptyList(),
            OutboxRequest("r1", "earbuds", "本文\n二行", t0, nextAttemptAtMillis = t0),
            t0,
        ).items
        val late = OutboxPolicy.expire(items, t0 + CompanionProtocol.OUTBOX_DEADLINE_MILLIS)
        assertTrue(late.items.isEmpty())
        assertEquals(listOf("r1"), late.dropped.map { it.requestId })
        assertEquals(items, OutboxCodec.decode(OutboxCodec.encode(items)))
    }

    @Test
    fun recentRequestIdsDeduplicateRepeatedDeliveries() {
        var ids = emptyList<String>()
        ids = RecentRequestIds.add(ids, "r1", max = 2)
        ids = RecentRequestIds.add(ids, "r2", max = 2)
        assertTrue(RecentRequestIds.contains(ids, "r1"))
        ids = RecentRequestIds.add(ids, "r2", max = 2)
        assertEquals(listOf("r1", "r2"), ids)
        ids = RecentRequestIds.add(ids, "r3", max = 2)
        assertEquals(listOf("r2", "r3"), ids)
        assertFalse(RecentRequestIds.contains(ids, "r1"))
    }
}

class AudioDeliveryPolicyTest {
    @Test
    fun detectsAnyHeadsetOutput() {
        assertTrue(AudioRoutePolicy.isHeadsetConnected(listOf(AudioOutputKind.BLUETOOTH_A2DP)))
        assertTrue(AudioRoutePolicy.isHeadsetConnected(listOf(AudioOutputKind.BUILTIN_SPEAKER, AudioOutputKind.BLUETOOTH_SCO)))
        assertTrue(AudioRoutePolicy.isHeadsetConnected(listOf(AudioOutputKind.WIRED_HEADSET)))
        assertTrue(AudioRoutePolicy.isHeadsetConnected(listOf(AudioOutputKind.USB_HEADSET)))
        assertFalse(AudioRoutePolicy.isHeadsetConnected(listOf(AudioOutputKind.BUILTIN_SPEAKER)))
        assertFalse(AudioRoutePolicy.isHeadsetConnected(emptyList()))
    }

    @Test
    fun headsetPlanFocusesBeforeSpeakingAndReleasesBeforeAck() {
        val plan = DeliveryPolicy.plan(headsetConnected = true)
        assertTrue(plan.useTts)
        assertTrue(plan.requestFocus)
        assertTrue(plan.notify)
        assertFalse(plan.sendWatchReply)
        assertTrue(plan.ack)
        assertEquals(
            listOf(
                DeliveryStep.REQUEST_TRANSIENT_FOCUS,
                DeliveryStep.POST_NOTIFICATION,
                DeliveryStep.SPEAK,
                DeliveryStep.RELEASE_FOCUS,
                DeliveryStep.ACK,
            ),
            plan.steps,
        )
        assertTrue(plan.steps.indexOf(DeliveryStep.REQUEST_TRANSIENT_FOCUS) < plan.steps.indexOf(DeliveryStep.SPEAK))
        assertTrue(plan.steps.indexOf(DeliveryStep.SPEAK) < plan.steps.indexOf(DeliveryStep.RELEASE_FOCUS))
        assertTrue(plan.steps.indexOf(DeliveryStep.RELEASE_FOCUS) < plan.steps.indexOf(DeliveryStep.ACK))
    }

    @Test
    fun noHeadsetPlanNeverUsesTtsFocusOrSpeakerAndNotifiesWatch() {
        val plan = DeliveryPolicy.plan(headsetConnected = false)
        assertFalse(plan.useTts)
        assertFalse(plan.requestFocus)
        assertTrue(plan.notify)
        assertTrue(plan.sendWatchReply)
        assertTrue(plan.ack)
        assertEquals(
            listOf(
                DeliveryStep.POST_NOTIFICATION,
                DeliveryStep.SEND_WATCH_REPLY,
                DeliveryStep.ACK,
            ),
            plan.steps,
        )
    }
}

class ReplyTextChunkerTest {
    @Test
    fun keepsShortTextAsSingleChunk() {
        assertEquals(listOf("こんにちは。"), ReplyTextChunker.split("こんにちは。", 120))
        assertEquals(listOf("一文目。二文目。"), ReplyTextChunker.split("一文目。二文目。", 120))
        assertTrue(ReplyTextChunker.split("   ").isEmpty())
    }

    @Test
    fun splitsLongTextAtSentenceBoundariesAndEnforcesLimit() {
        val sentences = (1..20).map { "これは${it}番目の文章です。" }.joinToString("")
        val chunks = ReplyTextChunker.split(sentences, maxChars = 40)
        assertTrue(chunks.size > 1)
        assertTrue(chunks.all { it.length <= 40 })
        assertEquals(sentences, chunks.joinToString(""))
    }

    @Test
    fun hardSplitsSingleVeryLongSentenceWithoutLosingContent() {
        val text = "あ".repeat(250)
        val chunks = ReplyTextChunker.split(text, maxChars = 100)
        assertEquals(listOf(100, 100, 50), chunks.map { it.length })
        assertEquals(text, chunks.joinToString(""))
    }
}

class CompanionInvariantTest {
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
    fun watchTimeoutIsShortenedAndProtocolUsesChatEndpoint() {
        assertTrue(AssistantProtocol.REQUEST_TIMEOUT_MILLIS <= 7_000L)
        assertEquals("/api/chat", CompanionProtocol.PATH_CHAT)
        assertEquals("/api/muse-queue/item", CompanionProtocol.PATH_QUEUE_ITEM)
        assertEquals("/api/muse-queue/ack", CompanionProtocol.PATH_QUEUE_ACK)
        assertEquals("watch", CompanionProtocol.SOURCE_WATCH)
        assertEquals("earbuds", CompanionProtocol.SOURCE_EARBUDS)
    }

    @Test
    fun phoneUsesChatEndpointAndNoOldEchoRequestPath() {
        val client = rootFile("phone/src/main/java/io/github/centervil/watchassistant/phone/backend/HttpBackendClient.kt").readText()
        assertTrue(client.contains("/api/chat") || client.contains("PATH_CHAT") || client.contains("BackendEndpoint.chatUrl"))
        val allowed = rootFile("phone/src/main/java/io/github/centervil/watchassistant/phone/backend/HttpBackendClient.kt").readText()
        assertFalse(allowed.contains("/assistant/request"))
    }

    @Test
    fun phoneManifestDeclaresAssistantEntryForegroundServiceAndMinimalPermissions() {
        val manifest = rootFile("phone/src/main/AndroidManifest.xml").readText()
        assertTrue(manifest.contains("android.permission.RECORD_AUDIO"))
        assertTrue(manifest.contains("android.permission.FOREGROUND_SERVICE"))
        assertTrue(manifest.contains("android.permission.FOREGROUND_SERVICE_DATA_SYNC"))
        assertTrue(manifest.contains("android.permission.RECEIVE_BOOT_COMPLETED"))
        assertTrue(manifest.contains("android.service.voice.VoiceInteractionService"))
        assertTrue(manifest.contains("android.intent.action.ASSIST"))
        assertFalse(manifest.contains("REQUEST_IGNORE_BATTERY_OPTIMIZATIONS"))
    }

    @Test
    fun releaseSourcesContainNoDebugInjectionMarkers() {
        val files = listOf(
            "phone/src/release/java/io/github/centervil/watchassistant/phone/debug/DebugCompanion.kt",
            "phone/src/main/java/io/github/centervil/watchassistant/phone/MainActivity.kt",
            "phone/src/main/java/io/github/centervil/watchassistant/phone/messaging/PhoneAssistantListenerService.kt",
        )
        val markers = listOf("DEBUG_INJECT_REPLY", "DEBUG_STOP_REPLY", "debug_inject_reply")
        for (path in files) {
            val file = rootFile(path)
            if (!file.exists()) continue
            val text = file.readText()
            for (marker in markers) {
                assertFalse("$path must not contain $marker", text.contains(marker))
            }
        }
    }
}
