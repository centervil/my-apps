package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VersionReportTest {

    @Test
    fun sanitizeAcceptsPhoneAndWearReports() {
        val phone = VersionReportPolicy.sanitize(
            device = "phone",
            versionName = "0.7.1",
            versionCode = 701,
            trigger = "package_replaced",
            reportedAtEpochMs = 1_800_000_000_000,
        )
        assertEquals("phone", phone?.device)
        assertEquals("0.7.1", phone?.versionName)
        assertEquals(701L, phone?.versionCode)
        assertEquals("package_replaced", phone?.trigger)

        val wear = VersionReportPolicy.sanitize(
            device = " WEAR ",
            versionName = "v0.7.1",
            versionCode = 701,
            trigger = "periodic_worker",
            reportedAtEpochMs = 1_800_000_000_000,
        )
        assertEquals("wear", wear?.device)
    }

    @Test
    fun sanitizeRejectsUnknownDeviceAndMalformedVersion() {
        assertNull(
            VersionReportPolicy.sanitize("tablet", "0.7.1", 701, "launch", 1L),
        )
        assertNull(
            VersionReportPolicy.sanitize("phone", "latest", 701, "launch", 1L),
        )
        assertNull(
            VersionReportPolicy.sanitize("phone", "0.7.1\"}", 701, "launch", 1L),
        )
        assertNull(
            VersionReportPolicy.sanitize("phone", null, 701, "launch", 1L),
        )
        assertNull(
            VersionReportPolicy.sanitize("phone", "0.7.1", -1, "launch", 1L),
        )
        assertNull(
            VersionReportPolicy.sanitize("phone", "0.7.1", 701, "launch", 0L),
        )
    }

    @Test
    fun sanitizeNormalizesUnknownTriggerToOther() {
        val report = VersionReportPolicy.sanitize(
            device = "phone",
            versionName = "0.7.1",
            versionCode = 701,
            trigger = "some_future_trigger",
            reportedAtEpochMs = 1L,
        )
        assertEquals("other", report?.trigger)
    }

    @Test
    fun toJsonCarriesOnlyVersionFields() {
        val report = VersionReport(
            device = "wear",
            versionName = "0.7.1",
            versionCode = 701,
            trigger = "boot",
            reportedAtEpochMs = 1_800_000_000_000,
        )
        val json = VersionReportPolicy.toJson(report)
        assertEquals(
            "{\"device\":\"wear\",\"versionName\":\"0.7.1\",\"versionCode\":701," +
                "\"trigger\":\"boot\",\"reportedAtEpochMs\":1800000000000}",
            json,
        )
    }

    @Test
    fun versionReportUrlUsesBackendBase() {
        assertEquals(
            "http://host:8317/api/watch-assistant/version",
            BackendEndpoint.versionReportUrl("http://host:8317/"),
        )
        assertEquals("", BackendEndpoint.versionReportUrl(""))
        assertEquals("", BackendEndpoint.versionReportUrl("not-a-url"))
    }

    @Test
    fun notificationDecisionRequiresGrantOnAndroid13Plus() {
        assertEquals(
            UpdateNotificationPolicy.Decision.LOG_ONLY,
            UpdateNotificationPolicy.decide(sdkInt = 33, postNotificationsGranted = false),
        )
        assertEquals(
            UpdateNotificationPolicy.Decision.SHOW,
            UpdateNotificationPolicy.decide(sdkInt = 33, postNotificationsGranted = true),
        )
        assertEquals(
            UpdateNotificationPolicy.Decision.SHOW,
            UpdateNotificationPolicy.decide(sdkInt = 32, postNotificationsGranted = false),
        )
        assertTrue(AssistantProtocol.PATH_VERSION_REPORT.startsWith("/assistant/"))
    }
}
