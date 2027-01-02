package io.github.centervil.watchassistant.core

/**
 * Makes watch-side update events observable from the phone (#298).
 *
 * The v0.7.5 relay reached the watch and the install stage failed,
 * but the failure reason (PackageInstaller status/message, or
 * pending-user-action) existed only in the watch-local log, which
 * cannot be read from the background. The watch now forwards every
 * `update_*` event to the phone over the Data Layer as it happens,
 * and the phone re-logs the new lines (deduplicated) into its own
 * log, which is the surface already used to observe phone-side
 * update events. No utterance text or secrets are forwarded: only
 * the allowlisted keys below survive.
 */
object UpdateLogForwardPolicy {
    /** Events that were already uploaded before update forwarding. */
    private val LEGACY_UPLOAD_EVENTS = setOf(
        AssistantEvents.TIMER_SET,
        AssistantEvents.TIMER_FALLBACK,
        AssistantEvents.TIMER_FIRED,
        AssistantEvents.LISTEN_ERROR,
    )

    fun isUpdateEvent(event: String): Boolean = event.startsWith("update_")

    fun shouldUpload(event: String): Boolean =
        isUpdateEvent(event) || event in LEGACY_UPLOAD_EVENTS

    private val EVENT_NAME_PATTERN = Regex(""""event"\s*:\s*"([^"]+)"""")

    fun eventNameOfLine(line: String): String? =
        EVENT_NAME_PATTERN.find(line)?.groupValues?.get(1)

    fun isUpdateLine(line: String): Boolean {
        val event = eventNameOfLine(line) ?: return false
        return isUpdateEvent(event)
    }

    /** Keys allowed to survive the watch -> phone re-log. */
    val ALLOWED_KEYS = setOf(
        "time",
        "event",
        "trigger",
        "result",
        "status",
        "statusCode",
        "message",
        "version",
        "bytes",
        "reason",
        "kind",
        "error",
        "sessionId",
        "channelImportance",
        "userActionNotRequired",
        "updateOwnershipRequested",
        "source",
    )

    /**
     * Stable-enough dedupe key for a log line. The watch re-sends a
     * recent window on every update event, so the phone must drop
     * lines it has already re-logged.
     */
    fun dedupeKey(line: String): String {
        var hash = 1125899906842597L
        for (ch in line) {
            hash = hash * 31L + ch.code
        }
        return "${line.length}:${hash.toString(16)}"
    }

    /**
     * Returns the update lines in [lines] whose dedupe key is not in
     * [seenKeys], together with the updated key set (oldest keys are
     * dropped beyond [maxSeenKeys] so storage stays bounded).
     */
    fun selectNewUpdateLines(
        lines: List<String>,
        seenKeys: List<String>,
        maxSeenKeys: Int = 300,
    ): Pair<List<String>, List<String>> {
        val seen = LinkedHashSet(seenKeys)
        val fresh = mutableListOf<String>()
        for (line in lines) {
            if (!isUpdateLine(line)) continue
            val key = dedupeKey(line)
            if (seen.add(key)) {
                fresh += line
            }
        }
        val trimmed = if (seen.size > maxSeenKeys) {
            seen.toList().takeLast(maxSeenKeys)
        } else {
            seen.toList()
        }
        return fresh to trimmed
    }
}

/**
 * PackageInstaller status codes, named so the forwarded log line is
 * readable without a lookup table (#298). Values mirror
 * android.content.pm.PackageInstaller STATUS_* constants; core stays
 * Android-free so this is testable on the JVM.
 */
object InstallResultPolicy {
    const val STATUS_SUCCESS = 0
    const val STATUS_PENDING_USER_ACTION = -1

    fun statusName(status: Int): String = when (status) {
        STATUS_SUCCESS -> "success"
        STATUS_PENDING_USER_ACTION -> "pending_user_action"
        1 -> "failure"
        2 -> "failure_blocked"
        3 -> "failure_aborted"
        4 -> "failure_invalid"
        5 -> "failure_conflict"
        6 -> "failure_storage"
        7 -> "failure_incompatible"
        8 -> "failure_timeout"
        else -> "unknown_$status"
    }

    fun isFailure(status: Int): Boolean =
        status != STATUS_SUCCESS && status != STATUS_PENDING_USER_ACTION
}
