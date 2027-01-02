package io.github.centervil.watchassistant.phone.update

import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.CertificatePin
import io.github.centervil.watchassistant.core.GitHubRelease
import io.github.centervil.watchassistant.core.ReleaseAsset
import io.github.centervil.watchassistant.core.UpdateAssetSelector
import io.github.centervil.watchassistant.core.UpdateSelectionStatus
import io.github.centervil.watchassistant.core.UpdateTarget
import io.github.centervil.watchassistant.core.WearUpdateRelayProtocol
import io.github.centervil.watchassistant.phone.logging.EventLogger
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Relays signed wear updates through the phone (#298).
 *
 * The watch cannot fetch releases itself while Bluetooth-connected
 * (its Wi-Fi is off and direct HTTPS does not pass), so the phone
 * checks GitHub, downloads the signed wear APK, verifies the
 * certificate pin, and sends it to the watch over a Data Layer
 * channel. The watch re-verifies SHA-256 and the pin before
 * installing.
 */
class WearUpdateRelay(context: Context, private val logger: EventLogger) {
    private val appContext = context.applicationContext
    private val executor = Executors.newSingleThreadExecutor()

    /**
     * @param wearVersion version currently running on the watch, as
     * reported by the watch itself.
     * @param force true for an explicit watch update request; false
     * for opportunistic checks piggybacked on version reports, which
     * are throttled to the normal update interval.
     */
    fun checkAndRelay(nodeId: String, wearVersion: String, trigger: String, force: Boolean) {
        executor.execute {
            if (!inProgress.compareAndSet(false, true)) return@execute
            try {
                runCheck(nodeId, wearVersion, trigger, force)
            } catch (t: Throwable) {
                logger.log(
                    AssistantEvents.UPDATE_RELAY_OFFER,
                    meta = mapOf(
                        "trigger" to trigger,
                        "result" to "failed",
                        "reason" to t.javaClass.simpleName,
                    ),
                )
            } finally {
                inProgress.set(false)
            }
        }
    }

    fun shutdown() {
        executor.shutdown()
    }

    private fun runCheck(nodeId: String, wearVersion: String, trigger: String, force: Boolean) {
        val prefs = appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        if (!force && now - prefs.getLong(KEY_LAST_CHECK, 0L) <
            AssistantProtocol.UPDATE_CHECK_INTERVAL_MILLIS
        ) {
            return
        }
        prefs.edit().putLong(KEY_LAST_CHECK, now).apply()
        val body = fetchReleases() ?: run {
            logger.log(
                AssistantEvents.UPDATE_RELAY_OFFER,
                meta = mapOf("trigger" to trigger, "result" to "fetch_failed"),
            )
            return
        }
        val selection = UpdateAssetSelector.select(
            releases = parseReleases(body),
            currentVersionName = wearVersion,
            target = UpdateTarget.WEAR,
        )
        if (selection.status != UpdateSelectionStatus.UPDATE_AVAILABLE) {
            logger.log(
                AssistantEvents.UPDATE_RELAY_OFFER,
                meta = mapOf(
                    "trigger" to trigger,
                    "result" to selection.status.name.lowercase(),
                    "wearVersion" to wearVersion,
                ),
            )
            return
        }
        val update = selection.update ?: return
        val file = File(appContext.cacheDir, "updates/watch-assistant-wear-relay.apk")
        file.parentFile?.mkdirs()
        if (file.exists()) file.delete()
        if (!download(update.downloadUrl, file)) {
            logger.log(
                AssistantEvents.UPDATE_RELAY_OFFER,
                meta = mapOf(
                    "trigger" to trigger,
                    "version" to update.versionName,
                    "result" to "download_failed",
                ),
            )
            return
        }
        val verifyError = verifyApk(file)
        if (verifyError != null) {
            logger.log(
                AssistantEvents.UPDATE_RELAY_OFFER,
                meta = mapOf(
                    "trigger" to trigger,
                    "version" to update.versionName,
                    "result" to verifyError,
                ),
            )
            file.delete()
            return
        }
        val sha256 = sha256Hex(file)
        val meta = JSONObject().apply {
            put("version", update.versionName)
            put("sha256", sha256)
            put("size", file.length())
        }.toString().toByteArray(Charsets.UTF_8)
        Tasks.await(
            Wearable.getMessageClient(appContext).sendMessage(
                nodeId,
                WearUpdateRelayProtocol.PATH_UPDATE_META,
                meta,
            ),
            15,
            TimeUnit.SECONDS,
        )
        val channelClient = Wearable.getChannelClient(appContext)
        val channel = Tasks.await(
            channelClient.openChannel(nodeId, WearUpdateRelayProtocol.PATH_UPDATE_CHANNEL),
            15,
            TimeUnit.SECONDS,
        )
        try {
            Tasks.await(
                channelClient.sendFile(channel, Uri.fromFile(file)),
                5,
                TimeUnit.MINUTES,
            )
        } finally {
            try {
                Tasks.await(channelClient.close(channel), 15, TimeUnit.SECONDS)
            } catch (_: Throwable) {
            }
        }
        logger.log(
            AssistantEvents.UPDATE_RELAY_OFFER,
            meta = mapOf(
                "trigger" to trigger,
                "version" to update.versionName,
                "bytes" to file.length().toString(),
                "result" to "sent",
            ),
        )
    }

    private fun fetchReleases(): String? {
        val url = URL(
            "https://api.github.com/repos/${AssistantProtocol.UPDATE_REPOSITORY}/releases?per_page=30",
        )
        val connection = (url.openConnection() as HttpURLConnection).apply {
            connectTimeout = 8000
            readTimeout = 10000
            requestMethod = "GET"
            setRequestProperty("Accept", "application/vnd.github+json")
            setRequestProperty("User-Agent", "watch-assistant-phone")
        }
        return try {
            if (connection.responseCode != 200) {
                null
            } else {
                connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            }
        } finally {
            connection.disconnect()
        }
    }

    private fun download(url: String, file: File): Boolean {
        val connection = (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 10000
            readTimeout = 30000
            requestMethod = "GET"
            instanceFollowRedirects = true
            setRequestProperty("User-Agent", "watch-assistant-phone")
        }
        return try {
            if (connection.responseCode != 200) {
                false
            } else {
                connection.inputStream.use { input ->
                    file.outputStream().use { output -> input.copyTo(output) }
                }
                file.exists() && file.length() > 0L &&
                    file.length() <= WearUpdateRelayProtocol.MAX_APK_BYTES
            }
        } finally {
            connection.disconnect()
        }
    }

    private fun verifyApk(file: File): String? {
        return try {
            val info = appContext.packageManager.getPackageArchiveInfo(
                file.absolutePath,
                PackageManager.GET_SIGNING_CERTIFICATES,
            ) ?: return "invalid_apk"
            if (info.packageName != appContext.packageName) return "package_mismatch"
            val signers = info.signingInfo?.apkContentsSigners
            if (signers == null || signers.isEmpty()) return "no_signature"
            if (signers.size != 1) return "fingerprint_mismatch"
            val digest = MessageDigest.getInstance("SHA-256").digest(signers[0].toByteArray())
            val hex = digest.joinToString("") { String.format("%02X", it) }
            if (!CertificatePin.matchesExpectedFingerprint(hex)) return "fingerprint_mismatch"
            null
        } catch (t: Throwable) {
            "verify_error_${t.javaClass.simpleName}"
        }
    }

    private fun sha256Hex(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val read = input.read(buffer)
                if (read <= 0) break
                digest.update(buffer, 0, read)
            }
        }
        return digest.digest().joinToString("") { String.format("%02x", it) }
    }

    private fun parseReleases(json: String): List<GitHubRelease> {
        val array = JSONArray(json)
        val releases = mutableListOf<GitHubRelease>()
        for (index in 0 until array.length()) {
            val obj = array.optJSONObject(index) ?: continue
            val assetArray = obj.optJSONArray("assets") ?: JSONArray()
            val assets = mutableListOf<ReleaseAsset>()
            for (assetIndex in 0 until assetArray.length()) {
                val assetObj = assetArray.optJSONObject(assetIndex) ?: continue
                val name = assetObj.optString("name", "")
                if (name.isEmpty()) continue
                assets += ReleaseAsset(
                    name = name,
                    downloadUrl = assetObj.optString("browser_download_url", ""),
                )
            }
            releases += GitHubRelease(
                tagName = obj.optString("tag_name", ""),
                draft = obj.optBoolean("draft", false),
                prerelease = obj.optBoolean("prerelease", false),
                assets = assets,
            )
        }
        return releases
    }

    companion object {
        private const val PREFS = "wear_update_relay"
        private const val KEY_LAST_CHECK = "last_check_millis"
        private val inProgress = AtomicBoolean(false)
    }
}
