package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class AssistSessionPolicyTest {
    @Test
    fun newSessionNeverLaunchesActivity() {
        val decision = AssistSessionPolicy.onNewSession()
        assertFalse(decision.shouldLaunchActivity)
        assertTrue(decision.shouldDisableUiOnCreate)
    }

    @Test
    fun everyShowAlwaysLaunchesRegardlessOfCountOrFinishedState() {
        for (count in 1..5) {
            val activeDecision = AssistSessionPolicy.onShow(showCount = count, alreadyFinished = false)
            assertTrue("showCount=$count should launch", activeDecision.shouldLaunchActivity)

            val finishedDecision = AssistSessionPolicy.onShow(showCount = count, alreadyFinished = true)
            assertTrue("showCount=$count on finished session should still launch", finishedDecision.shouldLaunchActivity)
        }
    }

    @Test
    fun cleanupAfterLaunchUsesFinishWhenSupportedAndFallsBackToHide() {
        assertEquals(
            AssistSessionCleanup.FINISH,
            AssistSessionPolicy.cleanupAfterLaunch(AssistLaunchOutcome.LAUNCHED, finishSupported = true),
        )
        assertEquals(
            AssistSessionCleanup.FINISH,
            AssistSessionPolicy.cleanupAfterLaunch(AssistLaunchOutcome.FAILED, finishSupported = true),
        )
        assertEquals(
            AssistSessionCleanup.HIDE,
            AssistSessionPolicy.cleanupAfterLaunch(AssistLaunchOutcome.LAUNCHED, finishSupported = false),
        )
    }

    @Test
    fun eventNamesMatchConventions() {
        assertEquals("assist_session_show", AssistantEvents.ASSIST_SESSION_SHOW)
        assertEquals("assist_launch", AssistantEvents.ASSIST_LAUNCH)
        assertEquals("assist_launch_failed", AssistantEvents.ASSIST_LAUNCH_FAILED)
    }

    @Test
    fun handlerDisablesUiLaunchesAndFinishesOnEveryShow() {
        val trace = mutableListOf<String>()
        val actions = object : AssistSessionActions {
            override fun disableUi() {
                trace += "disableUi"
            }

            override fun logShow(showFlags: Int, showCount: Int) {
                trace += "logShow:$showFlags:$showCount"
            }

            override fun launchActivity() {
                trace += "launchActivity"
            }

            override fun logLaunchSuccess(showCount: Int) {
                trace += "logLaunchSuccess:$showCount"
            }

            override fun logLaunchFailure(reason: String, showCount: Int) {
                trace += "logLaunchFailure:$reason:$showCount"
            }

            override fun finishSession() {
                trace += "finish"
            }

            override fun hideSession() {
                trace += "hide"
            }
        }
        val handler = AssistSessionHandler(actions)
        handler.onCreate()
        handler.onShow(showFlags = 3)
        handler.onShow(showFlags = 3)
        handler.onShow(showFlags = 1)

        assertEquals(3, handler.showCount)
        assertTrue(handler.finished)
        assertEquals(
            listOf(
                "disableUi",
                "logShow:3:1",
                "launchActivity",
                "logLaunchSuccess:1",
                "finish",
                "logShow:3:2",
                "launchActivity",
                "logLaunchSuccess:2",
                "finish",
                "logShow:1:3",
                "launchActivity",
                "logLaunchSuccess:3",
                "finish",
            ),
            trace,
        )
    }

    @Test
    fun handlerLogsReasonAndStillFinishesWhenLaunchFails() {
        val trace = mutableListOf<String>()
        val actions = object : AssistSessionActions {
            override fun disableUi() {
                trace += "disableUi"
            }

            override fun logShow(showFlags: Int, showCount: Int) {
                trace += "logShow:$showFlags:$showCount"
            }

            override fun launchActivity() {
                throw SecurityException("blocked")
            }

            override fun logLaunchSuccess(showCount: Int) {
                trace += "logLaunchSuccess:$showCount"
            }

            override fun logLaunchFailure(reason: String, showCount: Int) {
                trace += "logLaunchFailure:$reason:$showCount"
            }

            override fun finishSession() {
                trace += "finish"
            }

            override fun hideSession() {
                trace += "hide"
            }
        }
        val handler = AssistSessionHandler(actions)
        handler.onShow(showFlags = 2)

        assertEquals(
            listOf(
                "logShow:2:1",
                "logLaunchFailure:SecurityException:1",
                "finish",
            ),
            trace,
        )
    }

    @Test
    fun handlerFallsBackToHideIfFinishThrows() {
        val trace = mutableListOf<String>()
        val actions = object : AssistSessionActions {
            override fun disableUi() = Unit
            override fun logShow(showFlags: Int, showCount: Int) = Unit
            override fun launchActivity() {
                trace += "launch"
            }

            override fun logLaunchSuccess(showCount: Int) {
                trace += "success:$showCount"
            }

            override fun logLaunchFailure(reason: String, showCount: Int) = Unit
            override fun finishSession() {
                throw IllegalStateException("finish unsupported")
            }

            override fun hideSession() {
                trace += "hide"
            }
        }
        val handler = AssistSessionHandler(actions)
        handler.onShow(showFlags = 0)

        assertFalse(handler.finished)
        assertEquals(listOf("launch", "success:1", "hide"), trace)
    }
}

class AssistSessionInvariantTest {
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
    fun wearAndPhoneSessionServicesDoNotLaunchInOnNewSessionAndUseOnShowWithFinish() {
        val sources = listOf(
            "wear/src/main/java/io/github/centervil/watchassistant/wear/assist/VoiceServices.kt",
            "phone/src/main/java/io/github/centervil/watchassistant/phone/assist/PhoneAssistServices.kt",
        )
        for (path in sources) {
            val content = rootFile(path).readText()
            val newSessionStart = content.indexOf("override fun onNewSession")
            val sessionClassStart = content.indexOf("VoiceInteractionSession(")
            assertTrue("$path must declare onNewSession", newSessionStart >= 0)
            assertTrue("$path must declare VoiceInteractionSession subclass", sessionClassStart > newSessionStart)
            val newSessionBlock = content.substring(newSessionStart, sessionClassStart)
            assertFalse(
                "$path onNewSession must not call startActivity",
                newSessionBlock.contains("startActivity"),
            )
            assertTrue("$path must call setUiEnabled(false)", content.contains("setUiEnabled(false)"))
            assertTrue("$path must call finish()", content.contains("finish()"))
            assertTrue("$path must use AssistSessionHandler", content.contains("AssistSessionHandler"))
            assertTrue("$path must use EventLogger", content.contains("EventLogger"))
            assertTrue("$path must log ASSIST_SESSION_SHOW", content.contains("ASSIST_SESSION_SHOW"))
            assertTrue("$path must log ASSIST_LAUNCH", content.contains("ASSIST_LAUNCH"))
            assertTrue("$path must log ASSIST_LAUNCH_FAILED", content.contains("ASSIST_LAUNCH_FAILED"))
            assertTrue("$path must use Intent.ACTION_ASSIST", content.contains("Intent.ACTION_ASSIST"))
        }
    }

    @Test
    fun wearMainActivityPreservesAssistAppStartLogging() {
        val main = rootFile("wear/src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt").readText()
        assertTrue(main.contains("AssistantEvents.APP_START"))
        assertTrue(main.contains("Intent.ACTION_ASSIST -> \"assist\""))
    }
}
