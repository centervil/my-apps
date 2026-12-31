package io.github.centervil.watchassistant.phone.update

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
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
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.CertificatePin
import io.github.centervil.watchassistant.core.GitHubRelease
import io.github.centervil.watchassistant.core.ReleaseAsset
import io.github.centervil.watchassistant.core.UpdateAssetSelector
import io.github.centervil.watchassistant.core.UpdateCheckOutcome
import io.github.centervil.watchassistant.core.UpdatePolicy
import io.github.centervil.watchassistant.core.UpdateSelectionStatus
import io.github.centervil.watchassistant.core.UpdateTarget
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.settings.CompanionSettings
import org.json.JSONArray
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

data class AvailableUpdate(
    val versionName: String,
    val tag: String,
    val assetName: String,
    val apkUrl: String,
)

class UpdateManager(context: Context, private val logger: EventLogger) {
    private val appContext = context.applicationContext
    private val settings = CompanionSettings(appContext)
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    fun checkOnLaunch(
        trigger: String,
        onUpdateAvailable: (AvailableUpdate) -> Unit = {},
        onStatus: (String) -> Unit = {},
    ) {
        executor.execute {
            val outcome = runCheckSynchronous(
                trigger = trigger,
                isForeground = true,
                onUpdateAvailable = onUpdateAvailable,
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
        onUpdateAvailable: (AvailableUpdate) -> Unit = {},
        onStatus: (String) -> Unit = {},
    ): UpdateCheckOutcome {
        if (!checkInProgress.compareAndSet(false, true)) {
            return UpdateCheckOutcome.SKIPPED_IN_PROGRESS
        }
        try {
            val now = System.currentTimeMillis()
            if (!UpdatePolicy.shouldCheck(
                    nowMillis = now,
                    lastSuccessMillis = settings.lastUpdateSuccessMillis,
                    lastFailureMillis = settings.lastUpdateFailureMillis,
                )
            ) {
                return UpdateCheckOutcome.SKIPPED_THROTTLED
            }
            logger.log(AssistantEvents.UPDATE_CHECK, meta = mapOf("trigger" to trigger))
            try {
                if (settings.updatePermissionPrompted && canInstallPackages()) {
                    settings.updatePermissionPrompted = false
                    logger.log(
                        AssistantEvents.UPDATE_PERMISSION_GRANTED,
                        meta = mapOf("result" to "resumed"),
                    )
                }
                val currentVersion = currentVersionName()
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
                val body = try {
                    val code = connection.responseCode
                    if (code != 200) {
                        settings.lastUpdateFailureMillis = System.currentTimeMillis()
                        logger.log(
                            AssistantEvents.UPDATE_CHECK_FAILED,
                            meta = mapOf("reason" to "http_$code"),
                        )
                        postStatus("更新確認に失敗しました", onStatus)
                        return UpdateCheckOutcome.FAILED
                    }
                    connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                } finally {
                    connection.disconnect()
                }
                val selection = UpdateAssetSelector.select(
                    releases = parseReleases(body),
                    currentVersionName = currentVersion,
                    target = UpdateTarget.PHONE,
                )
                settings.lastUpdateSuccessMillis = System.currentTimeMillis()
                return when (selection.status) {
                    UpdateSelectionStatus.UP_TO_DATE -> {
                        logger.log(
                            AssistantEvents.UPDATE_NONE,
                            meta = mapOf("reason" to "up_to_date"),
                        )
                        postStatus("最新です", onStatus)
                        UpdateCheckOutcome.UP_TO_DATE
                    }
                    UpdateSelectionStatus.NO_SIGNED_ASSET -> {
                        logger.log(
                            AssistantEvents.UPDATE_NONE,
                            meta = mapOf("reason" to "no_signed_asset"),
                        )
                        postStatus("最新です", onStatus)
                        UpdateCheckOutcome.NO_SIGNED_ASSET
                    }
                    UpdateSelectionStatus.UPDATE_AVAILABLE -> {
                        val selected = selection.update ?: return UpdateCheckOutcome.UP_TO_DATE
                        val update = AvailableUpdate(
                            versionName = selected.versionName,
                            tag = selected.tag,
                            assetName = selected.assetName,
                            apkUrl = selected.downloadUrl,
                        )
                        logger.log(
                            AssistantEvents.UPDATE_AVAILABLE,
                            meta = mapOf("version" to update.versionName, "tag" to update.tag),
                        )
                        logger.log(
                            AssistantEvents.UPDATE_ASSET_SELECTED,
                            meta = mapOf(
                                "target" to "phone",
                                "asset" to update.assetName,
                                "version" to update.versionName,
                            ),
                        )
                        mainHandler.post { onUpdateAvailable(update) }
                        if (canInstallPackages()) {
                            val installed = downloadAndInstallInternal(
                                update = update,
                                automatic = true,
                                onStatus = onStatus,
                            )
                            if (installed) {
                                UpdateCheckOutcome.UPDATE_INSTALLED
                            } else {
                                UpdateCheckOutcome.FAILED
                            }
                        } else {
                            handleMissingInstallPermission(
                                automatic = true,
                                allowOpenSettings = isForeground,
                                onStatus = onStatus,
                            )
                            UpdateCheckOutcome.PERMISSION_REQUIRED
                        }
                    }
                }
            } catch (t: Throwable) {
                settings.lastUpdateFailureMillis = System.currentTimeMillis()
                logger.log(
                    AssistantEvents.UPDATE_CHECK_FAILED,
                    meta = mapOf("reason" to t.javaClass.simpleName),
                )
                postStatus("更新確認に失敗しました", onStatus)
                return UpdateCheckOutcome.FAILED
            }
        } finally {
            checkInProgress.set(false)
        }
    }

    fun downloadAndInstall(
        update: AvailableUpdate,
        automatic: Boolean = true,
        onStatus: (String) -> Unit = {},
    ) {
        if (!canInstallPackages()) {
            handleMissingInstallPermission(
                automatic = automatic,
                allowOpenSettings = true,
                onStatus = onStatus,
            )
            return
        }
        executor.execute {
            if (!checkInProgress.compareAndSet(false, true)) return@execute
            try {
                downloadAndInstallInternal(update, automatic, onStatus)
            } finally {
                checkInProgress.set(false)
            }
        }
    }

    private fun downloadAndInstallInternal(
        update: AvailableUpdate,
        automatic: Boolean,
        onStatus: (String) -> Unit,
    ): Boolean {
        val file = File(appContext.cacheDir, "updates/watch-assistant-phone.apk")
        try {
            file.parentFile?.mkdirs()
            if (file.exists()) file.delete()
            logger.log(
                AssistantEvents.UPDATE_DOWNLOAD,
                meta = mapOf(
                    "version" to update.versionName,
                    "asset" to update.assetName,
                    "result" to "start",
                    "mode" to if (automatic) "auto" else "manual",
                ),
            )
            postStatus("更新 v${update.versionName} をダウンロード中", onStatus)
            val connection = (URL(update.apkUrl).openConnection() as HttpURLConnection).apply {
                connectTimeout = 10000
                readTimeout = 30000
                requestMethod = "GET"
                instanceFollowRedirects = true
                setRequestProperty("User-Agent", "watch-assistant-phone")
            }
            try {
                val code = connection.responseCode
                if (code != 200) {
                    settings.lastUpdateFailureMillis = System.currentTimeMillis()
                    logger.log(
                        AssistantEvents.UPDATE_DOWNLOAD,
                        meta = mapOf(
                            "version" to update.versionName,
                            "result" to "http_$code",
                        ),
                    )
                    postStatus("更新のダウンロードに失敗しました (HTTP $code)", onStatus)
                    return false
                }
                connection.inputStream.use { input ->
                    file.outputStream().use { output -> input.copyTo(output) }
                }
            } finally {
                connection.disconnect()
            }
            if (!file.exists() || file.length() <= 0L) {
                settings.lastUpdateFailureMillis = System.currentTimeMillis()
                logger.log(
                    AssistantEvents.UPDATE_DOWNLOAD,
                    meta = mapOf("version" to update.versionName, "result" to "empty"),
                )
                postStatus("更新ファイルが空でした", onStatus)
                return false
            }
            logger.log(
                AssistantEvents.UPDATE_DOWNLOAD,
                meta = mapOf(
                    "version" to update.versionName,
                    "asset" to update.assetName,
                    "result" to "downloaded",
                    "bytes" to file.length().toString(),
                ),
            )
            val verificationError = verifyDownloadedApk(file)
            if (verificationError != null) {
                settings.lastUpdateFailureMillis = System.currentTimeMillis()
                logger.log(
                    AssistantEvents.UPDATE_INSTALL,
                    meta = mapOf(
                        "version" to update.versionName,
                        "asset" to update.assetName,
                        "result" to verificationError,
                    ),
                )
                file.delete()
                postStatus("更新APKの検証に失敗しました: $verificationError", onStatus)
                return false
            }
            logger.log(
                AssistantEvents.UPDATE_INSTALL,
                meta = mapOf(
                    "version" to update.versionName,
                    "asset" to update.assetName,
                    "result" to "verified",
                ),
            )
            postStatus("更新 v${update.versionName} をインストール中", onStatus)
            val committed = installApk(file, update, onStatus)
            if (!committed) {
                settings.lastUpdateFailureMillis = System.currentTimeMillis()
            }
            return committed
        } catch (t: Throwable) {
            settings.lastUpdateFailureMillis = System.currentTimeMillis()
            logger.log(
                AssistantEvents.UPDATE_INSTALL,
                meta = mapOf(
                    "version" to update.versionName,
                    "result" to "download_error",
                    "reason" to t.javaClass.simpleName,
                ),
            )
            postStatus("更新のダウンロードに失敗しました: ${t.javaClass.simpleName}", onStatus)
            return false
        }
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
        postStatus("更新の許可が必要です（端末設定を確認してください）", onStatus)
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

    private fun notifyInstallPermissionRequired(): Boolean {
        return try {
            val manager =
                appContext.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                manager.createNotificationChannel(
                    NotificationChannel(CHANNEL_ID, "更新", NotificationManager.IMPORTANCE_DEFAULT),
                )
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                appContext.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
                PackageManager.PERMISSION_GRANTED
            ) {
                return false
            }
            val intent = installPermissionIntent()
            val pendingIntent = PendingIntent.getActivity(
                appContext,
                22,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            val notification = Notification.Builder(appContext, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("更新の許可が必要です")
                .setContentText("「不明なアプリのインストール」を許可すると自動更新されます")
                .setContentIntent(pendingIntent)
                .setAutoCancel(true)
                .build()
            manager.notify(PERMISSION_NOTIFICATION_ID, notification)
            true
        } catch (t: Throwable) {
            logger.log(
                AssistantEvents.UPDATE_PERMISSION_REQUIRED,
                meta = mapOf("trigger" to "auto", "result" to "notify_error"),
            )
            false
        }
    }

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

    private fun installApk(file: File, update: AvailableUpdate, onStatus: (String) -> Unit): Boolean {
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
                        "version" to update.versionName,
                        "asset" to update.assetName,
                        "result" to "session_committed",
                        "userActionNotRequired" to userActionNotRequired.toString(),
                        "updateOwnershipRequested" to updateOwnershipRequested.toString(),
                    ),
                )
                postStatus("更新 v${update.versionName} を適用しています", onStatus)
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
                    "version" to update.versionName,
                    "result" to "install_error",
                    "reason" to t.javaClass.simpleName,
                ),
            )
            postStatus("更新のインストールを開始できませんでした: ${t.javaClass.simpleName}", onStatus)
            false
        }
    }

    fun shutdown() {
        executor.shutdown()
    }

    private fun canInstallPackages(): Boolean =
        appContext.packageManager.canRequestPackageInstalls()

    private fun postStatus(message: String, onStatus: (String) -> Unit) {
        mainHandler.post {
            settings.updateStatus = message
            onStatus(message)
        }
    }

    private fun currentVersionName(): String {
        return try {
            val info = appContext.packageManager.getPackageInfo(appContext.packageName, 0)
            info.versionName ?: "0.0.0"
        } catch (_: Throwable) {
            "0.0.0"
        }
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
        private const val CHANNEL_ID = "companion_updates"
        private const val PERMISSION_NOTIFICATION_ID = 4002
        private val checkInProgress = AtomicBoolean(false)
    }
}
