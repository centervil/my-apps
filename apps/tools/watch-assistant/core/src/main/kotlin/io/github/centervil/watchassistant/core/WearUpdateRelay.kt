package io.github.centervil.watchassistant.core

/**
 * Watch updates are relayed through the phone (#298).
 *
 * The watch used to fetch releases directly over HTTPS, but while it is
 * Bluetooth-connected to the phone its Wi-Fi is off and that direct
 * connection does not actually pass, so updates never arrived. The
 * phone has real internet access and already relays utterances and
 * version reports over the Data Layer, so it downloads the signed wear
 * APK and hands it to the watch over a Data Layer channel. The watch
 * still verifies the SHA-256 and the signing-certificate pin itself
 * before installing; the phone is transport, not a trust root.
 */
object WearUpdateRelayProtocol {
    const val PATH_UPDATE_REQUEST = "/assistant/update_request"
    const val PATH_UPDATE_META = "/assistant/update_meta"
    const val PATH_UPDATE_CHANNEL = "/assistant/update_apk"

    /** Refuse absurd payloads before writing them to watch storage. */
    const val MAX_APK_BYTES = 64L * 1024 * 1024
}

data class WearUpdateOffer(
    val versionName: String,
    val sha256Hex: String,
    val sizeBytes: Long,
)

object WearUpdateOfferPolicy {
    /**
     * Returns a rejection reason, or null when the offer may be
     * received. Version must be strictly newer than what is running,
     * so a replayed or stale offer cannot downgrade the watch.
     */
    fun rejectionReason(offer: WearUpdateOffer, currentVersionName: String): String? {
        if (UpdatePolicy.parseVersion(offer.versionName) == null) return "bad_version"
        if (!UpdatePolicy.isNewer(currentVersionName, offer.versionName)) return "not_newer"
        val sha = offer.sha256Hex.trim().lowercase()
        if (sha.length != 64 || !sha.all { it in '0'..'9' || it in 'a'..'f' }) {
            return "bad_sha256"
        }
        if (offer.sizeBytes <= 0L || offer.sizeBytes > WearUpdateRelayProtocol.MAX_APK_BYTES) {
            return "bad_size"
        }
        return null
    }

    fun sha256Matches(expectedHex: String, actualHex: String): Boolean =
        expectedHex.trim().lowercase() == actualHex.trim().lowercase()
}
