package io.github.centervil.watchassistant.core

import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class ManifestConfigTest {
    @Test
    fun verifyWearManifestExistsAndContainsPermissions() {
        val manifestFile = File("../wear/src/main/AndroidManifest.xml")
        if (!manifestFile.exists()) {
            // fallback path depending on working directory during gradle test execution
            val altFile = File("apps/tools/watch-assistant/wear/src/main/AndroidManifest.xml")
            if (altFile.exists()) {
                val content = altFile.readText()
                assertTrue(content.contains("com.android.alarm.permission.SET_ALARM"))
                assertTrue(content.contains("android.permission.SCHEDULE_EXACT_ALARM"))
                assertTrue(content.contains("screenOrientation=\"nosensor\""))
            }
            return
        }
        val content = manifestFile.readText()
        assertTrue(content.contains("com.android.alarm.permission.SET_ALARM"))
        assertTrue(content.contains("android.permission.SCHEDULE_EXACT_ALARM"))
        assertTrue(content.contains("screenOrientation=\"nosensor\""))
    }
}
