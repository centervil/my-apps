package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.w3c.dom.Element
import java.io.File
import javax.xml.parsers.DocumentBuilderFactory

class ManifestConfigTest {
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
    fun verifyWearManifestExistsAndContainsPermissions() {
        val content = rootFile("wear/src/main/AndroidManifest.xml").readText()
        assertTrue(content.contains("com.android.alarm.permission.SET_ALARM"))
        assertTrue(content.contains("android.permission.SCHEDULE_EXACT_ALARM"))
        assertTrue(content.contains("screenOrientation=\"nosensor\""))
    }

    @Test
    fun verifyPhoneManifestDeclaresProvisioningReceiverWithExportedActionAndDefaultCategory() {
        val manifestFile = rootFile("phone/src/main/AndroidManifest.xml")
        val doc = DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(manifestFile)
        val receivers = doc.getElementsByTagName("receiver")
        var provisioningReceiver: Element? = null
        for (i in 0 until receivers.length) {
            val element = receivers.item(i) as? Element ?: continue
            if (element.getAttribute("android:name") == ".provision.ProvisioningReceiver") {
                provisioningReceiver = element
                break
            }
        }
        assertNotNull("ProvisioningReceiver must be declared in phone manifest", provisioningReceiver)
        assertEquals("true", provisioningReceiver!!.getAttribute("android:exported"))

        val filters = provisioningReceiver.getElementsByTagName("intent-filter")
        assertTrue("ProvisioningReceiver must have an intent-filter", filters.length > 0)
        val filter = filters.item(0) as Element

        val actions = (0 until filter.getElementsByTagName("action").length).map { idx ->
            (filter.getElementsByTagName("action").item(idx) as Element).getAttribute("android:name")
        }
        assertTrue(
            "ProvisioningReceiver intent-filter must declare action PROVISION",
            actions.contains("io.github.centervil.watchassistant.action.PROVISION"),
        )

        val categories = (0 until filter.getElementsByTagName("category").length).map { idx ->
            (filter.getElementsByTagName("category").item(idx) as Element).getAttribute("android:name")
        }
        assertTrue(
            "ProvisioningReceiver intent-filter must declare category DEFAULT",
            categories.contains("android.intent.category.DEFAULT"),
        )
    }

    @Test
    fun verifyWorkManagerDependenciesAndUpdateInvariants() {
        val phoneGradle = rootFile("phone/build.gradle.kts").readText()
        val wearGradle = rootFile("wear/build.gradle.kts").readText()
        assertTrue(phoneGradle.contains("androidx.work:work-runtime-ktx:2.9."))
        assertTrue(wearGradle.contains("androidx.work:work-runtime-ktx:2.9."))

        val companionSettings = rootFile(
            "phone/src/main/java/io/github/centervil/watchassistant/phone/settings/CompanionSettings.kt",
        ).readText()
        assertTrue(companionSettings.contains("ProvisioningPolicy.isConfigured"))
        assertTrue(companionSettings.contains("last_update_success_ms"))
        assertTrue(companionSettings.contains("last_update_failure_ms"))
        assertFalse(companionSettings.contains("last_update_check_ms"))

        val wearSettings = rootFile(
            "wear/src/main/java/io/github/centervil/watchassistant/wear/logging/WearSettings.kt",
        ).readText()
        assertTrue(wearSettings.contains("last_update_success_ms"))
        assertTrue(wearSettings.contains("last_update_failure_ms"))
        assertFalse(wearSettings.contains("last_update_check_ms"))

        val phoneMain = rootFile(
            "phone/src/main/java/io/github/centervil/watchassistant/phone/MainActivity.kt",
        ).readText()
        assertTrue(phoneMain.contains("BackendEndpoint.normalizeBaseUrl(settings.backendUrl)"))
        assertTrue(phoneMain.contains("未設定"))
        assertTrue(phoneMain.contains("UpdateScheduler.enqueuePeriodic"))

        val phoneBoot = rootFile(
            "phone/src/main/java/io/github/centervil/watchassistant/phone/hub/CompanionBootReceiver.kt",
        ).readText()
        assertTrue(phoneBoot.contains("UpdateScheduler.enqueuePeriodic"))

        val phoneListener = rootFile(
            "phone/src/main/java/io/github/centervil/watchassistant/phone/messaging/PhoneAssistantListenerService.kt",
        ).readText()
        assertTrue(phoneListener.contains("UpdateScheduler.enqueuePeriodic"))

        val wearMain = rootFile(
            "wear/src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt",
        ).readText()
        assertTrue(wearMain.contains("UpdateScheduler.enqueuePeriodic"))
        assertTrue(wearMain.contains("trigger = \"relaunch\""))

        val hubService = rootFile(
            "phone/src/main/java/io/github/centervil/watchassistant/phone/hub/CompanionHubService.kt",
        ).readText()
        assertTrue(hubService.contains("ProvisioningManager"))
        assertTrue(hubService.contains("ensureCode()"))

        val provisioningReceiver = rootFile(
            "phone/src/main/java/io/github/centervil/watchassistant/phone/provision/ProvisioningReceiver.kt",
        ).readText()
        assertTrue(provisioningReceiver.contains("rejected_action_mismatch"))
        assertTrue(provisioningReceiver.contains("provisioning_broadcast_received"))
    }

    @Test
    fun phoneManifestHasNoExtraActivitiesForDecisionFlow() {
        // #343 acceptance: no foreground launch / screen transition /
        // settings screen from the decision flow. The only activities are
        // the launcher entry and the assist entry the user invokes.
        val content = rootFile("phone/src/main/AndroidManifest.xml").readText()
        val activityNames = Regex("""<activity\s+android:name="([^"]+)"""")
            .findAll(content).map { it.groupValues[1] }.toSet()
        assertEquals(setOf(".MainActivity", ".assist.AssistActivity"), activityNames)
        assertFalse(content.contains("android.settings"))
        assertFalse(content.contains("setting_home_key_long_press"))
    }

    @Test
    fun updateRegistrationSurvivesWithoutManualLaunch() {
        // #298: periodic update checks must be registered from the
        // Application class and MY_PACKAGE_REPLACED on both devices,
        // not only from MainActivity, or an installed-but-never-opened
        // build never updates again.
        val phoneManifest = rootFile("phone/src/main/AndroidManifest.xml").readText()
        assertTrue(phoneManifest.contains("android:name=\".CompanionApplication\""))
        assertTrue(phoneManifest.contains(".update.PackageReplacedReceiver"))
        assertTrue(
            phoneManifest.contains("android.intent.action.MY_PACKAGE_REPLACED"),
        )
        assertTrue(phoneManifest.contains("/assistant/version_report"))

        val wearManifest = rootFile("wear/src/main/AndroidManifest.xml").readText()
        assertTrue(wearManifest.contains("android:name=\".WearApplication\""))
        assertTrue(wearManifest.contains(".update.PackageReplacedReceiver"))
        assertTrue(wearManifest.contains(".update.BootReceiver"))
        assertTrue(wearManifest.contains("android.permission.RECEIVE_BOOT_COMPLETED"))
        assertTrue(wearManifest.contains("android.intent.action.BOOT_COMPLETED"))

        val phoneApp = rootFile(
            "phone/src/main/java/io/github/centervil/watchassistant/phone/CompanionApplication.kt",
        ).readText()
        assertTrue(phoneApp.contains("UpdateScheduler.enqueuePeriodic"))

        val wearApp = rootFile(
            "wear/src/main/java/io/github/centervil/watchassistant/wear/WearApplication.kt",
        ).readText()
        assertTrue(wearApp.contains("UpdateScheduler.enqueuePeriodic"))
    }

    @Test
    fun installConfirmationUsesNotificationNotBackgroundStart() {
        // #298: background startActivity for the install confirm screen
        // is silently blocked. The confirm activity may only be
        // started directly while the app is in the foreground (the
        // user just invoked it); otherwise both receivers must notify.
        for (side in listOf("phone", "wear")) {
            val receiver = rootFile(
                "$side/src/main/java/io/github/centervil/watchassistant/$side/update/UpdateInstallReceiver.kt",
            ).readText()
            assertTrue(receiver.contains("notifyInstallConfirm"))
            assertTrue(receiver.contains("isAppForeground(context) &&"))
            // The direct start is guarded by the foreground check and
            // falls back to the notification when it does not run.
            assertTrue(
                receiver.indexOf("isAppForeground") <
                    receiver.indexOf("startActivity"),
            )
            // Install outcomes must be logged with status name/code so
            // the failure reason is observable (#298 v0.7.5).
            assertTrue(receiver.contains("InstallResultPolicy.statusName"))
            assertTrue(receiver.contains("\"sessionId\""))
        }
        // Both MainActivities must request POST_NOTIFICATIONS, or update
        // notifications are silently dropped on Android 13+ (#298).
        val phoneMain = rootFile(
            "phone/src/main/java/io/github/centervil/watchassistant/phone/MainActivity.kt",
        ).readText()
        assertTrue(phoneMain.contains("Manifest.permission.POST_NOTIFICATIONS"))
        assertTrue(phoneMain.contains("requestPermissions"))

        val wearMain = rootFile(
            "wear/src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt",
        ).readText()
        assertTrue(wearMain.contains("Manifest.permission.POST_NOTIFICATIONS"))
        assertTrue(wearMain.contains("requestNotificationPermissionIfNeeded()"))
    }

    @Test
    fun notificationPermissionRequestedOnLaunchForBothSides() {
        // #298: both phone and wear update notifications are silently
        // dropped on Android 13+ without POST_NOTIFICATIONS. Both
        // MainActivity launch paths must request it, not only timers.
        for (side in listOf("phone", "wear")) {
            val manifest = rootFile("$side/src/main/AndroidManifest.xml").readText()
            assertTrue(
                "$side manifest must declare POST_NOTIFICATIONS",
                manifest.contains("android.permission.POST_NOTIFICATIONS"),
            )
            val main = rootFile(
                "$side/src/main/java/io/github/centervil/watchassistant/$side/MainActivity.kt",
            ).readText()
            assertTrue(
                "$side MainActivity must reference POST_NOTIFICATIONS",
                main.contains("Manifest.permission.POST_NOTIFICATIONS"),
            )
            assertTrue(
                "$side MainActivity must request permissions",
                main.contains("requestPermissions"),
            )
            assertTrue(
                "$side MainActivity must log the notification permission result",
                main.contains("notification_permission_result"),
            )
        }
        val wearMain = rootFile(
            "wear/src/main/java/io/github/centervil/watchassistant/wear/MainActivity.kt",
        ).readText()
        val launchBlock = functionBlock(wearMain, "private fun ensurePermissionThenStart()")
        assertTrue(
            "wear launch path must request POST_NOTIFICATIONS",
            launchBlock.contains("Manifest.permission.POST_NOTIFICATIONS"),
        )
        assertTrue(
            "wear launch path must call requestPermissions",
            launchBlock.contains("requestPermissions"),
        )
    }

    private fun functionBlock(source: String, signature: String): String {
        val start = source.indexOf(signature)
        assertTrue("missing function: $signature", start >= 0)
        val bodyStart = source.indexOf('{', start)
        assertTrue("missing function body: $signature", bodyStart >= 0)
        var depth = 0
        for (index in bodyStart until source.length) {
            when (source[index]) {
                '{' -> depth++
                '}' -> {
                    depth--
                    if (depth == 0) return source.substring(start, index + 1)
                }
            }
        }
        error("unclosed function: $signature")
    }
}
