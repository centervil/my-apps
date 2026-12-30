package io.github.centervil.watchassistant.core

enum class UpdateTarget(val assetToken: String) {
    WEAR("wear"),
    PHONE("phone"),
}

data class ReleaseAsset(
    val name: String,
    val downloadUrl: String,
)

data class GitHubRelease(
    val tagName: String,
    val draft: Boolean = false,
    val prerelease: Boolean = false,
    val assets: List<ReleaseAsset> = emptyList(),
)

data class SelectedUpdate(
    val versionName: String,
    val tag: String,
    val assetName: String,
    val downloadUrl: String,
)

enum class UpdateSelectionStatus {
    UPDATE_AVAILABLE,
    UP_TO_DATE,
    NO_SIGNED_ASSET,
}

data class UpdateSelectionResult(
    val status: UpdateSelectionStatus,
    val update: SelectedUpdate? = null,
)

object UpdateAssetSelector {
    private val ASSET_NAME_PATTERN = Regex(
        "^(?:watch-assistant-)?(wear|phone)-v?([0-9]+(?:\\.[0-9]+){0,2})-signed\\.apk$",
        RegexOption.IGNORE_CASE,
    )

    fun select(
        releases: List<GitHubRelease>,
        currentVersionName: String,
        target: UpdateTarget,
    ): UpdateSelectionResult {
        var sawNewerRelease = false
        for (release in releases) {
            if (release.draft || release.prerelease) continue
            val tag = release.tagName.trim()
            if (!tag.startsWith(AssistantProtocol.RELEASE_TAG_PREFIX)) continue
            if (!UpdatePolicy.isNewer(currentVersionName, tag)) continue
            sawNewerRelease = true
            val tagVersion = UpdatePolicy.parseVersion(tag) ?: continue
            for (asset in release.assets) {
                val parsed = parseAsset(asset, target) ?: continue
                if (!versionsEqual(parsed.second, tagVersion)) continue
                return UpdateSelectionResult(
                    status = UpdateSelectionStatus.UPDATE_AVAILABLE,
                    update = SelectedUpdate(
                        versionName = tagVersion.joinToString("."),
                        tag = tag,
                        assetName = asset.name,
                        downloadUrl = asset.downloadUrl,
                    ),
                )
            }
        }
        return if (sawNewerRelease) {
            UpdateSelectionResult(UpdateSelectionStatus.NO_SIGNED_ASSET)
        } else {
            UpdateSelectionResult(UpdateSelectionStatus.UP_TO_DATE)
        }
    }

    fun isSignedApkFor(assetName: String, target: UpdateTarget): Boolean =
        parseAsset(ReleaseAsset(assetName, "placeholder"), target) != null

    private fun parseAsset(asset: ReleaseAsset, target: UpdateTarget): Pair<String, List<Int>>? {
        if (asset.downloadUrl.isBlank()) return null
        val match = ASSET_NAME_PATTERN.matchEntire(asset.name.trim()) ?: return null
        if (match.groupValues[1].lowercase() != target.assetToken) return null
        val version = match.groupValues[2]
            .split('.')
            .map { part -> part.toIntOrNull() ?: return null }
        if (version.isEmpty()) return null
        return asset.name to version
    }

    private fun versionsEqual(first: List<Int>, second: List<Int>): Boolean {
        val size = maxOf(first.size, second.size)
        for (index in 0 until size) {
            if (first.getOrElse(index) { 0 } != second.getOrElse(index) { 0 }) return false
        }
        return true
    }
}

object CertificatePin {
    const val EXPECTED_APK_SIGNING_CERT_SHA256 =
        "17:60:C3:1C:EF:91:37:72:C9:7A:94:89:68:6A:BD:43:E2:A7:BF:30:AD:EA:45:EE:E7:E1:F7:65:4D:A8:71:84"

    fun normalizeFingerprint(value: String?): String? {
        if (value == null) return null
        val compact = value.trim().replace(":", "").replace(" ", "").uppercase()
        if (compact.length != 64) return null
        if (!compact.all { it in '0'..'9' || it in 'A'..'F' }) return null
        return compact
    }

    fun matchesExpectedFingerprint(sha256Fingerprint: String?): Boolean {
        val actual = normalizeFingerprint(sha256Fingerprint) ?: return false
        val expected = normalizeFingerprint(EXPECTED_APK_SIGNING_CERT_SHA256) ?: return false
        return actual == expected
    }
}
