package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class UpdateAssetSelectorTest {
    private fun asset(name: String, url: String = "https://example.invalid/$name") =
        ReleaseAsset(name = name, downloadUrl = url)

    private fun release(
        tag: String,
        vararg assets: ReleaseAsset,
        draft: Boolean = false,
        prerelease: Boolean = false,
    ) = GitHubRelease(tagName = tag, draft = draft, prerelease = prerelease, assets = assets.toList())

    @Test
    fun selectsOnlyOwnTargetSignedApk() {
        val release = release(
            "watch-assistant-v0.2.0",
            asset("watch-assistant-wear-0.2.0-unsigned.apk"),
            asset("watch-assistant-wear-0.2.0-debug.apk"),
            asset("watch-assistant-phone-0.2.0-signed.apk"),
            asset("watch-assistant-wear-0.2.0-signed.apk"),
        )

        val wear = UpdateAssetSelector.select(listOf(release), "0.1.0", UpdateTarget.WEAR)
        assertEquals(UpdateSelectionStatus.UPDATE_AVAILABLE, wear.status)
        assertNotNull(wear.update)
        assertEquals("watch-assistant-wear-0.2.0-signed.apk", wear.update?.assetName)
        assertEquals("0.2.0", wear.update?.versionName)
        assertEquals("watch-assistant-v0.2.0", wear.update?.tag)

        val phone = UpdateAssetSelector.select(listOf(release), "0.1.0", UpdateTarget.PHONE)
        assertEquals(UpdateSelectionStatus.UPDATE_AVAILABLE, phone.status)
        assertEquals("watch-assistant-phone-0.2.0-signed.apk", phone.update?.assetName)
    }

    @Test
    fun neverSelectsUnsignedOrDebugAssets() {
        val release = release(
            "watch-assistant-v0.2.0",
            asset("watch-assistant-wear-0.2.0-unsigned.apk"),
            asset("watch-assistant-wear-0.2.0-debug.apk"),
            asset("watch-assistant-wear-0.2.0-signed.apk.bak"),
            asset("watch-assistant-wear-0.2.0-unsigned-signed.apk"),
            asset("watch-assistant-wear-0.2.0-debug-signed.apk"),
            asset("watch-assistant-wear-0.2.0-signed.apk.sha256"),
        )

        val result = UpdateAssetSelector.select(listOf(release), "0.1.0", UpdateTarget.WEAR)
        assertEquals(UpdateSelectionStatus.NO_SIGNED_ASSET, result.status)
        assertNull(result.update)
    }

    @Test
    fun doesNotSelectOtherTargetAsset() {
        val phoneOnly = release(
            "watch-assistant-v0.2.0",
            asset("watch-assistant-phone-0.2.0-signed.apk"),
        )
        val wearResult = UpdateAssetSelector.select(listOf(phoneOnly), "0.1.0", UpdateTarget.WEAR)
        assertEquals(UpdateSelectionStatus.NO_SIGNED_ASSET, wearResult.status)
        assertNull(wearResult.update)

        val wearOnly = release(
            "watch-assistant-v0.2.0",
            asset("watch-assistant-wear-0.2.0-signed.apk"),
        )
        val phoneResult = UpdateAssetSelector.select(listOf(wearOnly), "0.1.0", UpdateTarget.PHONE)
        assertEquals(UpdateSelectionStatus.NO_SIGNED_ASSET, phoneResult.status)
        assertNull(phoneResult.update)
    }

    @Test
    fun acceptsDocumentedNamingVariations() {
        val cases = listOf(
            "watch-assistant-wear-0.2.0-signed.apk",
            "wear-0.2.0-signed.apk",
            "watch-assistant-wear-v0.2.0-signed.apk",
            "WATCH-ASSISTANT-WEAR-0.2.0-SIGNED.APK",
            "watch-assistant-wear-0.2-signed.apk",
        )
        for (name in cases) {
            val result = UpdateAssetSelector.select(
                listOf(release("watch-assistant-v0.2.0", asset(name))),
                "0.1.0",
                UpdateTarget.WEAR,
            )
            assertEquals("should select $name", UpdateSelectionStatus.UPDATE_AVAILABLE, result.status)
            assertEquals(name, result.update?.assetName)
        }
    }

    @Test
    fun rejectsNamesThatAreNotCanonicalShape() {
        val rejected = listOf(
            "watch-assistant-wear-0.2.0.apk",
            "watch-assistant-wear-0.2.0-signed-debug.apk",
            "watch-assistant-wear-0.2.0.1-signed.apk",
            "watch-assistant-wear-signed.apk",
            "firmware-wear-0.2.0-signed.apk",
        )
        for (name in rejected) {
            assertFalse(name, UpdateAssetSelector.isSignedApkFor(name, UpdateTarget.WEAR))
        }
    }

    @Test
    fun requiresAssetVersionToMatchReleaseTag() {
        val mismatched = release(
            "watch-assistant-v0.2.0",
            asset("watch-assistant-wear-0.1.9-signed.apk"),
        )
        val result = UpdateAssetSelector.select(listOf(mismatched), "0.1.0", UpdateTarget.WEAR)
        assertEquals(UpdateSelectionStatus.NO_SIGNED_ASSET, result.status)
        assertNull(result.update)
    }

    @Test
    fun releaseWithoutSignedAssetIsNoUpdateNotError() {
        val release = release(
            "watch-assistant-v0.2.0",
            asset("watch-assistant-wear-0.2.0-unsigned.apk"),
            asset("watch-assistant-phone-0.2.0-debug.apk"),
        )
        val result = UpdateAssetSelector.select(listOf(release), "0.1.0", UpdateTarget.WEAR)
        assertEquals(UpdateSelectionStatus.NO_SIGNED_ASSET, result.status)
        assertNull(result.update)
    }

    @Test
    fun skipsDraftAndPrereleaseAndUpToDateReleases() {
        val releases = listOf(
            release("watch-assistant-v0.4.0", asset("watch-assistant-wear-0.4.0-signed.apk"), draft = true),
            release("watch-assistant-v0.3.0", asset("watch-assistant-wear-0.3.0-signed.apk"), prerelease = true),
            release("watch-assistant-v0.2.0", asset("watch-assistant-wear-0.2.0-signed.apk")),
            release("watch-assistant-v0.1.0", asset("watch-assistant-wear-0.1.0-signed.apk")),
        )
        val result = UpdateAssetSelector.select(releases, "0.2.0", UpdateTarget.WEAR)
        assertEquals(UpdateSelectionStatus.UP_TO_DATE, result.status)
        assertNull(result.update)
    }

    @Test
    fun fallsBackToOlderSignedReleaseWhenNewestHasNoSignedAsset() {
        val releases = listOf(
            release("watch-assistant-v0.3.0", asset("watch-assistant-wear-0.3.0-unsigned.apk")),
            release("watch-assistant-v0.2.0", asset("watch-assistant-wear-0.2.0-signed.apk")),
        )
        val result = UpdateAssetSelector.select(releases, "0.1.0", UpdateTarget.WEAR)
        assertEquals(UpdateSelectionStatus.UPDATE_AVAILABLE, result.status)
        assertEquals("0.2.0", result.update?.versionName)
    }

    @Test
    fun ignoresNonReleaseTagPrefix() {
        val release = release(
            "release-0.2.0",
            asset("watch-assistant-wear-0.2.0-signed.apk"),
        )
        val result = UpdateAssetSelector.select(listOf(release), "0.1.0", UpdateTarget.WEAR)
        assertEquals(UpdateSelectionStatus.UP_TO_DATE, result.status)
        assertNull(result.update)
    }

    @Test
    fun ignoresAssetWithoutDownloadUrl() {
        val release = release(
            "watch-assistant-v0.2.0",
            asset("watch-assistant-wear-0.2.0-signed.apk", url = ""),
        )
        val result = UpdateAssetSelector.select(listOf(release), "0.1.0", UpdateTarget.WEAR)
        assertEquals(UpdateSelectionStatus.NO_SIGNED_ASSET, result.status)
        assertNull(result.update)
    }
}

class CertificatePinTest {
    @Test
    fun matchesExpectedFingerprintInSeveralFormats() {
        assertTrue(CertificatePin.matchesExpectedFingerprint(CertificatePin.EXPECTED_APK_SIGNING_CERT_SHA256))
        assertTrue(
            CertificatePin.matchesExpectedFingerprint(
                CertificatePin.EXPECTED_APK_SIGNING_CERT_SHA256.lowercase(),
            ),
        )
        assertTrue(
            CertificatePin.matchesExpectedFingerprint(
                CertificatePin.EXPECTED_APK_SIGNING_CERT_SHA256.replace(":", ""),
            ),
        )
        assertTrue(
            CertificatePin.matchesExpectedFingerprint(
                " " + CertificatePin.EXPECTED_APK_SIGNING_CERT_SHA256.replace(":", " ") + " ",
            ),
        )
    }

    @Test
    fun rejectsDifferentMalformedOrMissingFingerprint() {
        assertFalse(CertificatePin.matchesExpectedFingerprint(null))
        assertFalse(CertificatePin.matchesExpectedFingerprint(""))
        assertFalse(CertificatePin.matchesExpectedFingerprint("not-a-fingerprint"))
        assertFalse(
            CertificatePin.matchesExpectedFingerprint(
                "00".repeat(32),
            ),
        )
        assertFalse(
            CertificatePin.matchesExpectedFingerprint(
                CertificatePin.EXPECTED_APK_SIGNING_CERT_SHA256.dropLast(2),
            ),
        )
    }

    @Test
    fun expectedFingerprintIsNormalizedSha256Hex() {
        val normalized = CertificatePin.normalizeFingerprint(CertificatePin.EXPECTED_APK_SIGNING_CERT_SHA256)
        assertNotNull(normalized)
        assertEquals(64, normalized!!.length)
        assertTrue(normalized.all { it in '0'..'9' || it in 'A'..'F' })
    }
}

class UpdateIntervalTest {
    @Test
    fun checkIntervalIsSixHours() {
        assertEquals(6L * 60 * 60 * 1000, AssistantProtocol.UPDATE_CHECK_INTERVAL_MILLIS)
    }
}
