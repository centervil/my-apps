package io.github.centervil.watchassistant.wear.update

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
import io.github.centervil.watchassistant.core.UpdatePolicy
import io.github.centervil.watchassistant.wear.MainActivity
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.logging.WearSettings
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

data class AvailableUpdate(
    val versionName: String,
    val tag: String,
    val wearApkUrl: String,
)

class UpdateManager(context: Context, private val logger: EventLogger) {
    private val appContext = context.applicationContext
    private val settings = WearSettings(appContext)
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    fun checkOnLaunch(onUpdateAvailable: (AvailableUpdate) -> Unit) {
        val now = System.currentTimeMillis()
        if (!UpdatePolicy.shouldCheck(now, settings.lastUpdateCheckMillis)) return
        settings.lastUpdateCheckMillis = now
        logger.log(AssistantEvents.UPDATE_CHECK)
        executor.execute {
            try {
                val currentVersion = currentVersionName()
                val url = URL(
                    "https://api.github.com/repos/${AssistantProtocol.UPDATE_REPOSITORY}/releases?per_page=30",
                )
                val connection = (url.openConnection() as HttpURLConnection).apply {
                    connectTimeout = 8000
                    readTimeout = 10000
                    requestMethod = "GET"
                    setRequestProperty("Accept", "application/vnd.github+json")
                    setRequestProperty("User-Agent", "watch-assistant-wear")
                }
                try {
                    val code = connection.responseCode
                    if (code != 200) {
                        logger.log(
                            AssistantEvents.UPDATE_CHECK_FAILED,
                            meta = mapOf("reason" to "http_$code"),
                        )
                        return@execute
                    }
                    val body = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                    val update = parseLatestUpdate(body, currentVersion)
                    if (update == null) {
                        logger.log(AssistantEvents.UPDATE_NONE)
                    } else {
                        logger.log(
                            AssistantEvents.UPDATE_AVAILABLE,
                            meta = mapOf("version" to update.versionName),
                        )
                        mainHandler.post { onUpdateAvailable(update) }
                    }
                } finally {
                    connection.disconnect()
                }
            } catch (t: Throwable) {
                logger.log(
                    AssistantEvents.UPDATE_CHECK_FAILED,
                    meta = mapOf("reason" to t.javaClass.simpleName),
                )
            }
        }
    }

    fun downloadAndInstall(update: AvailableUpdate, onStatus: (String) -> Unit) {
        if (!appContext.packageManager.canRequestPackageInstalls()) {
            logger.log(AssistantEvents.UPDATE_PERMISSION_REQUIRED)
            mainHandler.post {
                onStatus("端末設定で「不明なアプリのインストール」を許可してから再度お試しください")
                openInstallPermissionSettings()
            }
            return
        }
        executor.execute {
            val file = File(appContext.cacheDir, "updates/watch-assistant-wear.apk")
            try {
                file.parentFile?.mkdirs()
                if (file.exists()) file.delete()
                logger.log(
                    AssistantEvents.UPDATE_DOWNLOAD,
                    meta = mapOf("version" to update.versionName),
                )
                val connection = (URL(update.wearApkUrl).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 10000
                    readTimeout = 30000
                    requestMethod = "GET"
                    instanceFollowRedirects = true
                    setRequestProperty("User-Agent", "watch-assistant-wear")
                }
                try {
                    val code = connection.responseCode
                    if (code != 200) {
                        logger.log(
                            AssistantEvents.UPDATE_INSTALL,
                            meta = mapOf("result" to "download_http_$code"),
                        )
                        mainHandler.post { onStatus("更新のダウンロードに失敗しました (HTTP $code)") }
                        return@execute
                    }
                    connection.inputStream.use { input ->
                        file.outputStream().use { output -> input.copyTo(output) }
                    }
                } finally {
                    connection.disconnect()
                }
                if (!file.exists() || file.length() <= 0L) {
                    logger.log(
                        AssistantEvents.UPDATE_INSTALL,
                        meta = mapOf("result" to "download_empty"),
                    )
                    mainHandler.post { onStatus("更新ファイルが空でした") }
                    return@execute
                }
                logger.log(
                    AssistantEvents.UPDATE_DOWNLOAD,
                    meta = mapOf("result" to "downloaded", "bytes" to file.length().toString()),
                )
                mainHandler.post {
                    onStatus("ダウンロード完了。インストール確認を開きます")
                    installApk(file, onStatus)
                }
            } catch (t: Throwable) {
                logger.log(
                    AssistantEvents.UPDATE_INSTALL,
                    meta = mapOf("result" to "download_error", "reason" to t.javaClass.simpleName),
                )
                mainHandler.post {
                    onStatus("更新のダウンロードに失敗しました: ${t.javaClass.simpleName}")
                }
            }
        }
    }

    fun notifyUpdateAvailable(update: AvailableUpdate) {
        try {
            val manager = appContext.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val channelId = CHANNEL_ID
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                manager.createNotificationChannel(
                    NotificationChannel(channelId, "更新", NotificationManager.IMPORTANCE_DEFAULT),
                )
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                appContext.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
                PackageManager.PERMISSION_GRANTED
            ) {
                return
            }
            val intent = Intent(appContext, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            }
            val pendingIntent = PendingIntent.getActivity(
                appContext,
                11,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            val notification = Notification.Builder(appContext, channelId)
                .setSmallIcon(android.R.drawable.ic_btn_speak_now)
                .setContentTitle("更新があります")
                .setContentText("v${update.versionName} を利用できます")
                .setContentIntent(pendingIntent)
                .setAutoCancel(true)
                .build()
            manager.notify(UPDATE_NOTIFICATION_ID, notification)
        } catch (t: Throwable) {
            logger.log(
                AssistantEvents.UPDATE_CHECK_FAILED,
                meta = mapOf("reason" to "notify_error"),
            )
        }
    }

    fun shutdown() {
        executor.shutdown()
    }

    private fun currentVersionName(): String {
        return try {
            val info = appContext.packageManager.getPackageInfo(appContext.packageName, 0)
            info.versionName ?: "0.0.0"
        } catch (_: Throwable) {
            "0.0.0"
        }
    }

    private fun parseLatestUpdate(json: String, currentVersion: String): AvailableUpdate? {
        val array = JSONArray(json)
        for (index in 0 until array.length()) {
            val release = array.optJSONObject(index) ?: continue
            if (release.optBoolean("draft", false) || release.optBoolean("prerelease", false)) continue
            val tag = release.optString("tag_name", "")
            if (!tag.startsWith(AssistantProtocol.RELEASE_TAG_PREFIX)) continue
            if (!UpdatePolicy.isNewer(currentVersion, tag)) continue
            val assets = release.optJSONArray("assets") ?: continue
            for (assetIndex in 0 until assets.length()) {
                val asset = assets.optJSONObject(assetIndex) ?: continue
                val name = asset.optString("name", "")
                if (!name.endsWith(".apk", ignoreCase = true)) continue
                if (!name.contains("wear", ignoreCase = true)) continue
                val downloadUrl = asset.optString("browser_download_url", "")
                if (downloadUrl.isEmpty()) continue
                val version = UpdatePolicy.parseVersion(tag)?.joinToString(".") ?: continue
                return AvailableUpdate(versionName = version, tag = tag, wearApkUrl = downloadUrl)
            }
        }
        return null
    }

    private fun installApk(file: File, onStatus: (String) -> Unit) {
        var sessionId: Int? = null
        try {
            val installer = appContext.packageManager.packageInstaller
            val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
                setSize(file.length())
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
                    meta = mapOf("result" to "session_committed"),
                )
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
                meta = mapOf("result" to "install_error", "reason" to t.javaClass.simpleName),
            )
            onStatus("更新のインストールを開始できませんでした: ${t.javaClass.simpleName}")
        }
    }

    private fun openInstallPermissionSettings() {
        try {
            val intent = Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:${appContext.packageName}"),
            ).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            appContext.startActivity(intent)
        } catch (_: Throwable) {
            logger.log(
                AssistantEvents.UPDATE_PERMISSION_REQUIRED,
                meta = mapOf("result" to "settings_open_failed"),
            )
        }
    }

    companion object {
        private const val CHANNEL_ID = "assistant_updates"
        private const val UPDATE_NOTIFICATION_ID = 3001
    }
}
