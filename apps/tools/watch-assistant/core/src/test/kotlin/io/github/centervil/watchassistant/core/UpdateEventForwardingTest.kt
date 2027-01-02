package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class UpdateEventForwardingTest {
    @Test
    fun manualTriggersIncludeRelaunchAndWatchRequest() {
        // A long-press while the activity is still alive arrives as
        // onNewIntent ("relaunch"); it must force a check exactly
        // like a cold "launch" (#298 v0.7.5 relay never started).
        assertTrue(UpdatePolicy.isManualTrigger("launch"))
        assertTrue(UpdatePolicy.isManualTrigger("relaunch"))
        assertTrue(UpdatePolicy.isManualTrigger("manual"))
        assertTrue(UpdatePolicy.isManualTrigger("watch_request"))
        assertFalse(UpdatePolicy.isManualTrigger("service"))
        assertFalse(UpdatePolicy.isManualTrigger("periodic_worker"))
        assertFalse(UpdatePolicy.isManualTrigger("version_report"))
        assertFalse(UpdatePolicy.isManualTrigger("boot"))
        assertFalse(UpdatePolicy.isManualTrigger("package_replaced"))
    }

    @Test
    fun everyUpdateEventIsUploaded() {
        val updateEvents = listOf(
            AssistantEvents.UPDATE_CHECK,
            AssistantEvents.UPDATE_RELAY_REQUEST,
            AssistantEvents.UPDATE_RELAY_OFFER,
            AssistantEvents.UPDATE_RELAY_RECEIVED,
            AssistantEvents.UPDATE_RELAY_REJECTED,
            AssistantEvents.UPDATE_INSTALL,
            AssistantEvents.UPDATE_INSTALL_RESULT,
            AssistantEvents.UPDATE_PERMISSION_REQUIRED,
            AssistantEvents.UPDATE_PERMISSION_GRANTED,
            AssistantEvents.UPDATE_PACKAGE_REPLACED,
            AssistantEvents.UPDATE_NOTIFICATION,
        )
        for (event in updateEvents) {
            assertTrue(event, UpdateLogForwardPolicy.shouldUpload(event))
            assertTrue(event, UpdateLogForwardPolicy.isUpdateEvent(event))
        }
        // Legacy uploads keep working; unrelated events stay local.
        assertTrue(UpdateLogForwardPolicy.shouldUpload(AssistantEvents.TIMER_SET))
        assertTrue(UpdateLogForwardPolicy.shouldUpload(AssistantEvents.LISTEN_ERROR))
        assertFalse(UpdateLogForwardPolicy.shouldUpload(AssistantEvents.SPEECH_RESULT))
        assertFalse(UpdateLogForwardPolicy.shouldUpload(AssistantEvents.APP_START))
    }

    @Test
    fun selectNewUpdateLinesDedupesResentWindow() {
        val installResult =
            """{"time":"2027-01-03T01:26:00.000+09:00","event":"update_install_result","status":"failure_invalid","statusCode":"4","message":"x"}"""
        val relayReceived =
            """{"time":"2027-01-03T01:25:50.000+09:00","event":"update_relay_received","version":"0.7.5","result":"verified"}"""
        val speech =
            """{"time":"2027-01-03T01:25:00.000+09:00","event":"speech_result","textLen":"10"}"""

        val (first, seenAfterFirst) = UpdateLogForwardPolicy.selectNewUpdateLines(
            lines = listOf(speech, relayReceived),
            seenKeys = emptyList(),
        )
        assertEquals(listOf(relayReceived), first)

        // The watch re-sends its recent window on the next event;
        // only the genuinely new line survives.
        val (second, _) = UpdateLogForwardPolicy.selectNewUpdateLines(
            lines = listOf(speech, relayReceived, installResult),
            seenKeys = seenAfterFirst,
        )
        assertEquals(listOf(installResult), second)
    }

    @Test
    fun selectNewUpdateLinesBoundsSeenKeys() {
        val lines = (1..10).map { i ->
            """{"time":"t$i","event":"update_check","trigger":"launch"}"""
        }
        val (fresh, seen) = UpdateLogForwardPolicy.selectNewUpdateLines(
            lines = lines,
            seenKeys = emptyList(),
            maxSeenKeys = 4,
        )
        assertEquals(10, fresh.size)
        assertEquals(4, seen.size)
    }

    @Test
    fun installStatusNamesCoverPendingAndFailures() {
        assertEquals("success", InstallResultPolicy.statusName(0))
        assertEquals("pending_user_action", InstallResultPolicy.statusName(-1))
        assertEquals("failure_blocked", InstallResultPolicy.statusName(2))
        assertEquals("failure_invalid", InstallResultPolicy.statusName(4))
        assertEquals("failure_conflict", InstallResultPolicy.statusName(5))
        assertEquals("unknown_99", InstallResultPolicy.statusName(99))
        assertFalse(InstallResultPolicy.isFailure(0))
        assertFalse(InstallResultPolicy.isFailure(-1))
        assertTrue(InstallResultPolicy.isFailure(1))
        assertTrue(InstallResultPolicy.isFailure(6))
    }

    @Test
    fun forwardedKeysExcludeContentAndSecrets() {
        for (key in listOf("text", "token", "url", "code", "api_token", "backend_url")) {
            assertFalse(key, key in UpdateLogForwardPolicy.ALLOWED_KEYS)
        }
        assertTrue("status" in UpdateLogForwardPolicy.ALLOWED_KEYS)
        assertTrue("message" in UpdateLogForwardPolicy.ALLOWED_KEYS)
        assertTrue("sessionId" in UpdateLogForwardPolicy.ALLOWED_KEYS)
    }
}
