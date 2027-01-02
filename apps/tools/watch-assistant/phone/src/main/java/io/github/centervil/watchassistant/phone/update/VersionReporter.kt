package io.github.centervil.watchassistant.phone.update

import android.content.Context
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.VersionReport
import io.github.centervil.watchassistant.core.VersionReportPolicy
import io.github.centervil.watchassistant.phone.backend.HttpBackendClient
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.settings.CompanionSettings
import org.json.JSONObject

/**
 * Reports the running version to the companion backend (tailnet) so
 * update reach is provable per device (#298). Wear reports arrive via
 * the Data Layer and are relayed here. No secrets or utterance content
 * are sent; an unset backend URL skips silently with a log line only.
 * All functions block on HTTP: call from a background thread.
 */
object VersionReporter {

    fun reportPhone(context: Context, logger: EventLogger, trigger: String): Boolean {
        val appContext = context.applicationContext
        val report = currentReport(appContext, VersionReportPolicy.DEVICE_PHONE, trigger)
            ?: return false
        return post(appContext, logger, report)
    }

    /** Relay a wear report received over the Data Layer. */
    fun relayWear(context: Context, logger: EventLogger, rawJson: String): Boolean {
        val appContext = context.applicationContext
        val report = try {
            val obj = JSONObject(rawJson)
            VersionReportPolicy.sanitize(
                device = obj.optString("device", ""),
                versionName = obj.optString("versionName", ""),
                versionCode = obj.optLong("versionCode", -1L),
                trigger = obj.optString("trigger", ""),
                reportedAtEpochMs = obj.optLong("reportedAtEpochMs", 0L),
            )
        } catch (_: Throwable) {
            null
        }
        if (report == null || report.device != VersionReportPolicy.DEVICE_WEAR) {
            logger.log(
                AssistantEvents.VERSION_REPORT,
                meta = mapOf("device" to "wear", "result" to "invalid_payload"),
            )
            return false
        }
        val settings = CompanionSettings(appContext)
        settings.lastWearVersionName = report.versionName
        settings.lastWearVersionCode = report.versionCode
        return post(appContext, logger, report)
    }

    private fun currentReport(context: Context, device: String, trigger: String): VersionReport? {
        return try {
            val info = context.packageManager.getPackageInfo(context.packageName, 0)
            VersionReportPolicy.sanitize(
                device = device,
                versionName = info.versionName ?: "0.0.0",
                versionCode = info.longVersionCode,
                trigger = trigger,
                reportedAtEpochMs = System.currentTimeMillis(),
            )
        } catch (_: Throwable) {
            null
        }
    }

    private fun post(context: Context, logger: EventLogger, report: VersionReport): Boolean {
        val settings = CompanionSettings(context)
        val baseUrl = settings.normalizedBackendUrl()
        if (baseUrl.isEmpty()) {
            logger.log(
                AssistantEvents.VERSION_REPORT,
                meta = mapOf(
                    "device" to report.device,
                    "version" to report.versionName,
                    "trigger" to report.trigger,
                    "result" to "skipped_no_backend_url",
                ),
            )
            return false
        }
        val ok = try {
            HttpBackendClient(baseUrl, settings.apiToken).postVersionReport(report)
        } catch (_: Throwable) {
            false
        }
        logger.log(
            AssistantEvents.VERSION_REPORT,
            meta = mapOf(
                "device" to report.device,
                "version" to report.versionName,
                "trigger" to report.trigger,
                "result" to if (ok) "reported" else "report_failed",
            ),
        )
        return ok
    }
}
