package io.github.centervil.watchassistant.core

/**
 * Reach proof for self-update (#298): each device reports its current
 * version to the companion backend when an update check runs and right
 * after MY_PACKAGE_REPLACED, so "the distributed build actually arrived
 * on the device" is observable instead of inferred from download counts.
 * The payload carries no secrets and no utterance content.
 */
data class VersionReport(
    val device: String,
    val versionName: String,
    val versionCode: Long,
    val trigger: String,
    val reportedAtEpochMs: Long,
)

object VersionReportPolicy {
    const val DEVICE_PHONE = "phone"
    const val DEVICE_WEAR = "wear"

    val DEVICES = setOf(DEVICE_PHONE, DEVICE_WEAR)

    /** Known report triggers; anything else is normalized to "other". */
    val TRIGGERS = setOf(
        "launch",
        "service",
        "periodic_worker",
        "package_replaced",
        "boot",
        "manual",
        "other",
    )

    private val VERSION_NAME_PATTERN =
        Regex("""^v?[0-9]+(\.[0-9]+){0,3}(-[A-Za-z0-9.]+)?$""")

    fun sanitize(
        device: String?,
        versionName: String?,
        versionCode: Long,
        trigger: String?,
        reportedAtEpochMs: Long,
    ): VersionReport? {
        val cleanDevice = device?.trim()?.lowercase() ?: return null
        if (cleanDevice !in DEVICES) return null
        val cleanVersion = versionName?.trim() ?: return null
        if (cleanVersion.length > 32 || !VERSION_NAME_PATTERN.matches(cleanVersion)) {
            return null
        }
        if (UpdatePolicy.parseVersion(cleanVersion) == null) return null
        if (versionCode < 0L || versionCode > 2_100_000_000L) return null
        if (reportedAtEpochMs <= 0L) return null
        val cleanTrigger = trigger?.trim()?.lowercase()
            ?.takeIf { it in TRIGGERS } ?: "other"
        return VersionReport(
            device = cleanDevice,
            versionName = cleanVersion,
            versionCode = versionCode,
            trigger = cleanTrigger,
            reportedAtEpochMs = reportedAtEpochMs,
        )
    }

    /** JSON body shared by phone (backend POST) and wear (Data Layer). */
    fun toJson(report: VersionReport): String =
        "{" +
            "\"device\":\"${report.device}\"," +
            "\"versionName\":\"${report.versionName}\"," +
            "\"versionCode\":${report.versionCode}," +
            "\"trigger\":\"${report.trigger}\"," +
            "\"reportedAtEpochMs\":${report.reportedAtEpochMs}" +
            "}"
}

/**
 * Whether an update notification can actually be shown. On Android 13+
 * a missing POST_NOTIFICATIONS grant makes notify() a silent no-op, so
 * callers must log explicitly instead of assuming the user was told.
 */
object UpdateNotificationPolicy {
    enum class Decision { SHOW, LOG_ONLY }

    const val POST_NOTIFICATIONS_REQUIRED_SDK = 33

    fun decide(sdkInt: Int, postNotificationsGranted: Boolean): Decision =
        if (sdkInt >= POST_NOTIFICATIONS_REQUIRED_SDK && !postNotificationsGranted) {
            Decision.LOG_ONLY
        } else {
            Decision.SHOW
        }
}
