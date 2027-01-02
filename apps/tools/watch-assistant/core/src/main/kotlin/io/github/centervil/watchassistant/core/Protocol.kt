package io.github.centervil.watchassistant.core

object AssistantProtocol {
    const val PATH_REQUEST = "/assistant/request"
    const val PATH_RESPONSE = "/assistant/response"
    const val PATH_LOG_UPLOAD = "/assistant/log_upload"
    const val PATH_VERSION_REPORT = "/assistant/version_report"
    const val REQUEST_TIMEOUT_MILLIS = CompanionProtocol.WATCH_RESPONSE_TIMEOUT_MILLIS
    const val UPDATE_CHECK_INTERVAL_MILLIS = 1L * 60 * 60 * 1000
    const val UPDATE_FAILURE_RETRY_INTERVAL_MILLIS = 15L * 60 * 1000
    const val RELEASE_TAG_PREFIX = "watch-assistant-v"
    const val UPDATE_REPOSITORY = "centervil/my-apps"
}

object ErrorCodes {
    const val NOT_CONFIGURED = "NOT_CONFIGURED"
    const val UNREACHABLE = "UNREACHABLE"
    const val TIMEOUT = "TIMEOUT"
    const val BAD_URL = "BAD_URL"
    const val HTTP_ERROR = "HTTP_ERROR"
    const val BAD_RESPONSE = "BAD_RESPONSE"
    const val NETWORK_ERROR = "NETWORK_ERROR"
    const val NO_PHONE = "NO_PHONE"
    const val SEND_FAILED = "SEND_FAILED"
    const val WATCH_TIMEOUT = "WATCH_TIMEOUT"
}

data class AssistantRequest(
    val id: String,
    val text: String,
    val clientSentAtMillis: Long,
)

data class AssistantResponse(
    val id: String,
    val ok: Boolean,
    val text: String?,
    val error: String?,
    val errorCode: String?,
    val backendLatencyMillis: Long?,
    val serverTime: String?,
    val dispatched: Boolean = false,
    val queueId: String? = null,
    val actionType: String? = null,
    val actionSeconds: Int? = null,
    val actionHour: Int? = null,
    val actionMinute: Int? = null,
    val actionStopwatch: String? = null,
)

sealed interface TransportResult {
    data class Success(val response: AssistantResponse) : TransportResult
    data class Failure(val errorCode: String, val message: String) : TransportResult
}

interface AssistantTransport {
    fun send(request: AssistantRequest, callback: (TransportResult) -> Unit)
    fun cancel(requestId: String)
}

data class BackendResult(
    val ok: Boolean,
    val text: String?,
    val error: String?,
    val errorCode: String?,
    val latencyMillis: Long,
    val serverTime: String?,
)

interface BackendClient {
    fun postText(requestId: String, text: String): BackendResult
}

enum class UpdateCheckOutcome {
    SKIPPED_THROTTLED,
    SKIPPED_IN_PROGRESS,
    UP_TO_DATE,
    NO_SIGNED_ASSET,
    UPDATE_INSTALLED,
    PERMISSION_REQUIRED,
    RELAY_REQUESTED,
    FAILED,
}

object UpdatePolicy {
    /**
     * Triggers that mean the user explicitly invoked the app just now
     * (long-press, launcher, or the watch asking the phone). These
     * bypass the throttle: a manual launch is the user asking to
     * check now. "relaunch" is onNewIntent for an already-running
     * activity, which is exactly what a long-press produces when the
     * app is still alive; treating it as non-manual throttled the
     * v0.7.5 relay so the update never started (#298). Background
     * triggers (service, periodic_worker, version_report, boot) stay
     * throttled.
     */
    private val MANUAL_TRIGGERS = setOf("launch", "relaunch", "manual", "watch_request")

    fun isManualTrigger(trigger: String): Boolean = trigger in MANUAL_TRIGGERS

    fun shouldCheck(
        nowMillis: Long,
        lastSuccessMillis: Long,
        lastFailureMillis: Long,
        force: Boolean = false,
    ): Boolean {
        // A manual launch is the user asking to check now; throttling it
        // leaves a stale status and no way to pull a pending update (#298).
        if (force) return true
        if (lastSuccessMillis <= 0L && lastFailureMillis <= 0L) return true
        if (lastSuccessMillis > 0L && nowMillis < lastSuccessMillis) return true
        if (lastFailureMillis > 0L && nowMillis < lastFailureMillis) return true
        if (lastFailureMillis > 0L && lastFailureMillis >= lastSuccessMillis) {
            return nowMillis - lastFailureMillis >= AssistantProtocol.UPDATE_FAILURE_RETRY_INTERVAL_MILLIS
        }
        return nowMillis - lastSuccessMillis >= AssistantProtocol.UPDATE_CHECK_INTERVAL_MILLIS
    }

    fun remainingFailureRetryDelayMillis(
        nowMillis: Long,
        lastSuccessMillis: Long,
        lastFailureMillis: Long,
    ): Long? {
        if (lastFailureMillis <= 0L || lastFailureMillis < lastSuccessMillis) return null
        if (nowMillis < lastFailureMillis) return null
        val elapsed = nowMillis - lastFailureMillis
        val remaining = AssistantProtocol.UPDATE_FAILURE_RETRY_INTERVAL_MILLIS - elapsed
        return if (remaining > 0L) remaining else null
    }

    fun parseVersion(tagOrVersion: String): List<Int>? {
        val withoutPrefix = tagOrVersion.trim().removePrefix(AssistantProtocol.RELEASE_TAG_PREFIX)
        val withoutV = withoutPrefix.removePrefix("v")
        val core = withoutV.substringBefore('-')
        if (core.isEmpty()) return null
        val parts = core.split('.')
        if (parts.any { it.isEmpty() || !it.all { ch -> ch in '0'..'9' } }) return null
        val numbers = parts.map { it.toIntOrNull() ?: return null }
        return numbers
    }

    fun isNewer(currentVersionName: String, latestTag: String): Boolean {
        val current = parseVersion(currentVersionName) ?: return false
        val latest = parseVersion(latestTag) ?: return false
        val size = maxOf(current.size, latest.size)
        for (index in 0 until size) {
            val currentPart = current.getOrElse(index) { 0 }
            val latestPart = latest.getOrElse(index) { 0 }
            if (latestPart > currentPart) return true
            if (latestPart < currentPart) return false
        }
        return false
    }
}

object AssistantEvents {
    const val APP_START = "app_start"
    const val LISTEN_START = "listen_start"
    const val LISTEN_START_AFTER_PERMISSION = "listen_start_after_permission"
    const val LISTEN_READY = "listen_ready"
    const val LISTEN_ERROR = "listen_error"
    const val SPEECH_END = "speech_end"
    const val SPEECH_RESULT = "speech_result"
    const val SPEECH_END_TO_RESULT = "speech_end_to_result"
    const val ROUTE = "route"
    const val TIMER_SET = "timer_set"
    const val TIMER_FALLBACK = "timer_fallback"
    const val TIMER_FIRED = "timer_fired"
    const val ALARM_SET = "alarm_set"
    const val BACKEND_SEND = "backend_send"
    const val BACKEND_RESPONSE = "backend_response"
    const val BACKEND_ERROR = "backend_error"
    const val BACKEND_TIMEOUT = "backend_timeout"
    const val BACKEND_DISPATCHED = "backend_dispatched"
    const val QUEUE_REPLY_RECEIVED = "queue_reply_received"
    const val RESPONSE_SPOKEN = "response_spoken"
    const val UPDATE_CHECK = "update_check"
    const val UPDATE_AVAILABLE = "update_available"
    const val UPDATE_NONE = "update_none"
    const val UPDATE_CHECK_FAILED = "update_check_failed"
    const val UPDATE_ASSET_SELECTED = "update_asset_selected"
    const val UPDATE_DOWNLOAD = "update_download"
    const val UPDATE_INSTALL = "update_install"
    const val UPDATE_INSTALL_RESULT = "update_install_result"
    const val UPDATE_PERMISSION_REQUIRED = "update_permission_required"
    const val UPDATE_PERMISSION_GRANTED = "update_permission_granted"
    const val UPDATE_PACKAGE_REPLACED = "update_package_replaced"
    const val UPDATE_NOTIFICATION = "update_notification"
    const val VERSION_REPORT = "version_report"
    const val UPDATE_RELAY_REQUEST = "update_relay_request"
    const val UPDATE_RELAY_OFFER = "update_relay_offer"
    const val UPDATE_RELAY_RECEIVED = "update_relay_received"
    const val UPDATE_RELAY_REJECTED = "update_relay_rejected"
    const val PROVISIONING_CODE_ISSUED = "provisioning_code_issued"
    const val PROVISIONING_BROADCAST_RECEIVED = "provisioning_broadcast_received"
    const val PROVISIONING_RESULT = "provisioning_result"
    const val TTS_UNAVAILABLE = "tts_unavailable"
    const val SPEECH_UNAVAILABLE = "speech_unavailable"
    const val ASSIST_SESSION_SHOW = "assist_session_show"
    const val ASSIST_LAUNCH = "assist_launch"
    const val ASSIST_LAUNCH_FAILED = "assist_launch_failed"
    const val STOPWATCH_ACTION = "stopwatch_action"
    const val LOCAL_INFO_SHOWN = "local_info_shown"
    const val FLASHLIGHT_OPEN = "flashlight_open"
    const val FLASHLIGHT_CLOSE = "flashlight_close"
    const val BACKEND_REPLY_SUPPRESSED = "backend_reply_suppressed"
    const val ACTION_INTENT_EXECUTED = "action_intent_executed"
    const val ACTION_INTENT_REJECTED = "action_intent_rejected"
}
