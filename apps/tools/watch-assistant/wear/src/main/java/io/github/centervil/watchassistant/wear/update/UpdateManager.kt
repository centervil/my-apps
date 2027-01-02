package io.github.centervil.watchassistant.wear.update

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.CertificatePin
import io.github.centervil.watchassistant.core.UpdateCheckOutcome
import io.github.centervil.watchassistant.core.UpdatePolicy
import io.github.centervil.watchassistant.core.WearUpdateOffer
import io.github.centervil.watchassistant.core.WearUpdateOfferPolicy
import io.github.centervil.watchassistant.core.WearUpdateRelayProtocol
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.logging.WearSettings
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Watch updates arrive via the phone (#298).
 *
 * Direct HTTPS from the watch does not pass while it is
 * Bluetooth-connected to the phone (Wi-Fi is off then), which is the
 * normal state, so a check here only asks the phone over the Data
 * Layer. The phone downloads the signed wear APK and sends it back
 * over a Data Layer channel; [verifyAndInstallReceived] re-verifies
 * SHA-256 and the signing-certificate pin on the watch before
 * installing, so the phone is transport, not a trust root.
 */
class UpdateManager(context: Context, private val logger: EventLogger) {
    private val appContext = context.applicationContext
    private val settings = WearSettings(appContext)
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    fun checkOnLaunch(
        trigger: String = "launch",
        onStatus: (String) -> Unit = {},
    ) {
        executor.execute {
            val outcome = runCheckSynchronous(
                trigger = trigger,
                isForeground = true,
                force = UpdatePolicy.isManualTrigger(trigger),
                onStatus = onStatus,
            )
            if (outcome == UpdateCheckOutcome.FAILED) {
                UpdateScheduler.enqueueRetry(appContext, logger = logger)
            }
        }
    }

    fun runCheckSynchronous(
        trigger: String,
        isForeground: Boolean,
        force: Boolean = false,
        onStatus: (String) -> Unit = {},
    ): UpdateCheckOutcome {
        if (!checkInProgress.compareAndSet(false, true)) {
            return UpdateCheckOutcome.SKIPPED_IN_PROGRESS
        }
        try {
            // Reach proof first: even a throttled or failing check shows
            // which version is actually running on this device (#298).
            try {
                VersionReporter.reportWear(appContext, logger, trigger)
            } catch (_: Throwable) {
            }
            val now = System.currentTimeMillis()
            if (!UpdatePolicy.shouldCheck(
                    nowMillis = now,
                    lastSuccessMillis = settings.lastUpdateSuccessMillis,
                    lastFailureMillis = settings.lastUpdateFailureMillis,
                    force = force,
                )
            ) {
                logger.log(
                    AssistantEvents.UPDATE_CHECK,
                    meta = mapOf("trigger" to trigger, "result" to "throttled"),
                )
                postStatus("更新確認は間隔を空けて実行します", onStatus)
                return UpdateCheckOutcome.SKIPPED_THROTTLED
            }
            logger.log(AssistantEvents.UPDATE_CHECK, meta = mapOf("trigger" to trigger))
            if (settings.updatePermissionPrompted && canInstallPackages()) {
                settings.updatePermissionPrompted = false
                logger.log(
                    AssistantEvents.UPDATE_PERMISSION_GRANTED,
                    meta = mapOf("result" to "resumed"),
                )
            }
            if (!canInstallPackages()) {
                handleMissingInstallPermission(
                    automatic = true,
                    allowOpenSettings = isForeground,
                    onStatus = onStatus,
                )
                return UpdateCheckOutcome.PERMISSION_REQUIRED
            }
            return requestRelayUpdate(trigger, onStatus)
        } finally {
            checkInProgress.set(false)
        }
    }

    private fun requestRelayUpdate(
        trigger: String,
        onStatus: (String) -> Unit,
    ): UpdateCheckOutcome {
        return try {
            val nodes = Tasks.await(
                Wearable.getNodeClient(appContext).connectedNodes,
                10,
                TimeUnit.SECONDS,
            )
            val node = nodes.firstOrNull { it.isNearby } ?: nodes.firstOrNull()
            if (node == null) {
                settings.lastUpdateFailureMillis = System.currentTimeMillis()
                logger.log(
                    AssistantEvents.UPDATE_RELAY_REQUEST,
                    meta = mapOf("trigger" to trigger, "result" to "no_phone"),
                )
                postStatus("スマホと接続されていません", onStatus)
                return UpdateCheckOutcome.FAILED
            }
            val payload = JSONObject().apply {
                put("version", currentVersionName())
                put("trigger", trigger)
            }.toString().toByteArray(Charsets.UTF_8)
            Tasks.await(
                Wearable.getMessageClient(appContext).sendMessage(
                    node.id,
                    WearUpdateRelayProtocol.PATH_UPDATE_REQUEST,
                    payload,
                ),
                10,
                TimeUnit.SECONDS,
            )
            settings.lastUpdateSuccessMillis = System.currentTimeMillis()
            logger.log(
                AssistantEvents.UPDATE_RELAY_REQUEST,
                meta = mapOf(
                    "trigger" to trigger,
                    "result" to "sent",
                    "version" to currentVersionName(),
                ),
            )
            postStatus("スマホ経由で更新を確認しています", onStatus)
            UpdateCheckOutcome.RELAY_REQUESTED
        } catch (t: Throwable) {
            settings.lastUpdateFailureMillis = System.currentTimeMillis()
            logger.log(
                AssistantEvents.UPDATE_RELAY_REQUEST,
                meta = mapOf(
                    "trigger" to trigger,
                    "result" to "failed",
                    "reason" to t.javaClass.simpleName,
                ),
            )
            postStatus("更新確認に失敗しました", onStatus)
            UpdateCheckOutcome.FAILED
        }
    }

    /**
     * Installs an APK received from the phone over the Data Layer
     * channel, after re-verifying offer freshness, size, SHA-256 and
     * the signing-certificate pin on the watch itself.
     */
    fun verifyAndInstallReceived(file: File, offer: WearUpdateOffer) {
        executor.execute {
            if (!checkInProgress.compareAndSet(false, true)) {
                logger.log(
                    AssistantEvents.UPDATE_RELAY_REJECTED,
                    meta = mapOf("version" to offer.versionName, "reason" to "in_progress"),
                )
                return@execute
            }
            try {
                val rejection = WearUpdateOfferPolicy.rejectionReason(offer, currentVersionName())
                    ?: when {
                        !file.exists() || file.length() <= 0L -> "empty"
                        file.length() != offer.sizeBytes -> "size_mismatch"
                        !WearUpdateOfferPolicy.sha256Matches(offer.sha256Hex, sha256Hex(file)) ->
                            "sha256_mismatch"
                        else -> verifyDownloadedApk(file)
                    }
                if (rejection != null) {
                    settings.lastUpdateFailureMillis = System.currentTimeMillis()
                    logger.log(
                        AssistantEvents.UPDATE_RELAY_REJECTED,
                        meta = mapOf("version" to offer.versionName, "reason" to rejection),
                    )
                    file.delete()
                    return@execute
                }
                if (!canInstallPackages()) {
                    logger.log(
                        AssistantEvents.UPDATE_PERMISSION_REQUIRED,
                        meta = mapOf("trigger" to "relay", "result" to "notified"),
                    )
                    notifyInstallPermissionRequired()
                    return@execute
                }
                logger.log(
                    AssistantEvents.UPDATE_RELAY_RECEIVED,
                    meta = mapOf(
                        "version" to offer.versionName,
                        "bytes" to file.length().toString(),
                        "result" to "verified",
                    ),
                )
                val committed = installApk(file, offer.versionName)
                if (!committed) {
                    settings.lastUpdateFailureMillis = System.currentTimeMillis()
                }
            } catch (t: Throwable) {
                settings.lastUpdateFailureMillis = System.currentTimeMillis()
                logger.log(
                    AssistantEvents.UPDATE_RELAY_REJECTED,
                    meta = mapOf(
                        "version" to offer.versionName,
                        "reason" to t.javaClass.simpleName,
                    ),
                )
            } finally {
                checkInProgress.set(false)
            }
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

    private fun handleMissingInstallPermission(
        automatic: Boolean,
        allowOpenSettings: Boolean,
        onStatus: (String) -> Unit,
    ) {
        if (!automatic) {
            logger.log(
                AssistantEvents.UPDATE_PERMISSION_REQUIRED,
                meta = mapOf("trigger" to "manual", "result" to "settings_opened"),
            )
            postStatus("端末設定で「不明なアプリのインストール」を許可してください", onStatus)
            mainHandler.post { openInstallPermissionSettings() }
            return
        }
        if (settings.updatePermissionPrompted) {
            logger.log(
                AssistantEvents.UPDATE_PERMISSION_REQUIRED,
                meta = mapOf("trigger" to "auto", "result" to "already_prompted"),
            )
            postStatus("更新の許可待ちです", onStatus)
            return
        }
        settings.updatePermissionPrompted = true
        logger.log(
            AssistantEvents.UPDATE_PERMISSION_REQUIRED,
            meta = mapOf("trigger" to "auto", "result" to "prompted"),
        )
        postStatus("更新の許可が必要です", onStatus)
        val notified = notifyInstallPermissionRequired()
        if (!allowOpenSettings) {
            if (!notified) {
                settings.updatePermissionPrompted = false
                logger.log(
                    AssistantEvents.UPDATE_PERMISSION_REQUIRED,
                    meta = mapOf(
                        "trigger" to "auto_background",
                        "result" to "notify_unavailable",
                    ),
                )
            } else {
                logger.log(
                    AssistantEvents.UPDATE_PERMISSION_REQUIRED,
                    meta = mapOf(
                        "trigger" to "auto_background",
                        "result" to "notified_only",
                    ),
                )
            }
            return
        }
        mainHandler.post {
            val opened = openInstallPermissionSettings()
            if (!notified && !opened) {
                settings.updatePermissionPrompted = false
                logger.log(
                    AssistantEvents.UPDATE_PERMISSION_REQUIRED,
                    meta = mapOf(
                        "trigger" to "auto",
                        "result" to "guidance_failed",
                    ),
                )
            }
        }
    }

    private fun notifyInstallPermissionRequired(): Boolean =
        UpdateNotifier.notifyPermissionRequired(appContext, logger, installPermissionIntent())

    private fun installPermissionIntent(): Intent =
        Intent(
            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
            Uri.parse("package:${appContext.packageName}"),
        ).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }

    private fun openInstallPermissionSettings(): Boolean {
        return try {
            appContext.startActivity(installPermissionIntent())
            true
        } catch (_: Throwable) {
            false
        }
    }

    private fun verifyDownloadedApk(file: File): String? {
        return try {
            val info = appContext.packageManager.getPackageArchiveInfo(
                file.absolutePath,
                PackageManager.GET_SIGNING_CERTIFICATES,
            ) ?: return "invalid_apk"
            if (info.packageName != appContext.packageName) return "package_mismatch"
            val signingInfo = info.signingInfo ?: return "no_signature"
            val signers = signingInfo.apkContentsSigners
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

    private fun installApk(file: File, versionName: String): Boolean {
        var sessionId: Int? = null
        return try {
            val installer = appContext.packageManager.packageInstaller
            var userActionNotRequired = false
            var updateOwnershipRequested = false
            val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
                setSize(file.length())
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    try {
                        setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
                        userActionNotRequired = true
                    } catch (t: Throwable) {
                        logger.log(
                            AssistantEvents.UPDATE_INSTALL,
                            meta = mapOf(
                                "result" to "require_user_action_error",
                                "reason" to t.javaClass.simpleName,
                            ),
                        )
                    }
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                    try {
                        setRequestUpdateOwnership(true)
                        updateOwnershipRequested = true
                    } catch (t: Throwable) {
                        logger.log(
                            AssistantEvents.UPDATE_INSTALL,
                            meta = mapOf(
                                "result" to "request_update_ownership_error",
                                "reason" to t.javaClass.simpleName,
                            ),
                        )
                    }
                }
            }
            sessionId = installer.createSession(params)
            val session = installer.openSession(sessionId)
            try {
                session.openWrite("base.apk", 0, file.length()).use { output ->
                    file.inputStream().use { input -> input.copyTo(output) }
                    session.fsync(output)
                }
                val resultIntent = Intent(appContext, UpdateInstallReceiver::class.java)
                    .setPackage(appContext.packageName)
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                    (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0)
                val pendingIntent = PendingIntent.getBroadcast(appContext, sessionId, resultIntent, flags)
                session.commit(pendingIntent.intentSender)
                logger.log(
                    AssistantEvents.UPDATE_INSTALL,
                    meta = mapOf(
                        "version" to versionName,
                        "result" to "session_committed",
                        "userActionNotRequired" to userActionNotRequired.toString(),
                        "updateOwnershipRequested" to updateOwnershipRequested.toString(),
                    ),
                )
                true
            } finally {
                session.close()
            }
        } catch (t: Throwable) {
            sessionId?.let { id ->
                try {
                    appContext.packageManager.packageInstaller.abandonSession(id)
                } catch (_: Throwable) {
                }
            }
            logger.log(
                AssistantEvents.UPDATE_INSTALL,
                meta = mapOf(
                    "version" to versionName,
                    "result" to "install_error",
                    "reason" to t.javaClass.simpleName,
                ),
            )
            false
        }
    }

    fun shutdown() {
        executor.shutdown()
    }

    private fun canInstallPackages(): Boolean =
        appContext.packageManager.canRequestPackageInstalls()

    private fun postStatus(message: String, onStatus: (String) -> Unit) {
        mainHandler.post { onStatus(message) }
    }

    private fun currentVersionName(): String {
        return try {
            val info = appContext.packageManager.getPackageInfo(appContext.packageName, 0)
            info.versionName ?: "0.0.0"
        } catch (_: Throwable) {
            "0.0.0"
        }
    }

    companion object {
        private val checkInProgress = AtomicBoolean(false)
    }
}
