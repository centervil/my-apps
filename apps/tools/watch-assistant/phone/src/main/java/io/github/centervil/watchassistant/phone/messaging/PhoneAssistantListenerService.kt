package io.github.centervil.watchassistant.phone.messaging

import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import io.github.centervil.watchassistant.core.ActionIntentParser
import io.github.centervil.watchassistant.core.ActionPayload
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.ChatOutcome
import io.github.centervil.watchassistant.core.CompanionEvents
import io.github.centervil.watchassistant.core.CompanionProtocol
import io.github.centervil.watchassistant.core.ErrorCodes
import io.github.centervil.watchassistant.core.MuseQueue
import io.github.centervil.watchassistant.core.OutboxPolicy
import io.github.centervil.watchassistant.core.OutboxRequest
import io.github.centervil.watchassistant.phone.backend.HttpBackendClient
import io.github.centervil.watchassistant.phone.hub.CompanionHubService
import io.github.centervil.watchassistant.phone.hub.CompanionHubStore
import io.github.centervil.watchassistant.phone.hub.ThreeStageGate
import io.github.centervil.watchassistant.phone.hub.ThreeStageOutcome
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.provision.ProvisioningManager
import io.github.centervil.watchassistant.phone.settings.CompanionSettings
import io.github.centervil.watchassistant.core.UpdateLogForwardPolicy
import io.github.centervil.watchassistant.core.WearUpdateRelayProtocol
import io.github.centervil.watchassistant.phone.update.UpdateManager
import io.github.centervil.watchassistant.phone.update.WearUpdateRelay
import io.github.centervil.watchassistant.phone.update.UpdateScheduler
import io.github.centervil.watchassistant.phone.update.VersionReporter
import org.json.JSONObject
import java.util.concurrent.Executors

class PhoneAssistantListenerService : WearableListenerService() {
    private val executor = Executors.newSingleThreadExecutor()
    private lateinit var updateManager: UpdateManager
    private lateinit var wearUpdateRelay: WearUpdateRelay
    private lateinit var logger: EventLogger
    private lateinit var store: CompanionHubStore

    override fun onCreate() {
        super.onCreate()
        logger = EventLogger(applicationContext)
        store = CompanionHubStore(applicationContext)
        ProvisioningManager(applicationContext, logger).ensureCode()
        updateManager = UpdateManager(applicationContext, logger)
        wearUpdateRelay = WearUpdateRelay(applicationContext, logger)
        UpdateScheduler.enqueuePeriodic(applicationContext, logger)
        updateManager.checkOnLaunch(trigger = "service")
    }

    override fun onMessageReceived(messageEvent: MessageEvent) {
        if (messageEvent.path == AssistantProtocol.PATH_LOG_UPLOAD) {
            handleLogUpload(messageEvent.data)
            return
        }
        if (messageEvent.path == AssistantProtocol.PATH_VERSION_REPORT) {
            val raw = String(messageEvent.data, Charsets.UTF_8)
            val sourceNodeId = messageEvent.sourceNodeId
            executor.execute {
                VersionReporter.relayWear(applicationContext, logger, raw)
                // Piggyback: a watch that reports its version is
                // reachable over Bluetooth right now, which is exactly
                // when a relayed update can be delivered (#298).
                val wearVersion = try {
                    JSONObject(raw).optString("versionName", "")
                } catch (_: Throwable) {
                    ""
                }
                if (wearVersion.isNotEmpty()) {
                    wearUpdateRelay.checkAndRelay(
                        nodeId = sourceNodeId,
                        wearVersion = wearVersion,
                        trigger = "version_report",
                        force = false,
                    )
                }
            }
            return
        }
        if (messageEvent.path == WearUpdateRelayProtocol.PATH_UPDATE_REQUEST) {
            val raw = String(messageEvent.data, Charsets.UTF_8)
            val obj = try {
                JSONObject(raw)
            } catch (_: Throwable) {
                return
            }
            val wearVersion = obj.optString("version", "")
            if (wearVersion.isEmpty()) return
            wearUpdateRelay.checkAndRelay(
                nodeId = messageEvent.sourceNodeId,
                wearVersion = wearVersion,
                trigger = obj.optString("trigger", "watch_request"),
                force = true,
            )
            // The same manual long-press also drives the phone's own
            // update check (forced). Otherwise the phone only ever
            // checks on the throttled "service" trigger and stays on
            // the old version while the watch moves (#298).
            updateManager.checkOnLaunch(trigger = "watch_request")
            return
        }
        if (messageEvent.path != AssistantProtocol.PATH_REQUEST) return
        val raw = String(messageEvent.data, Charsets.UTF_8)
        val request = try {
            JSONObject(raw)
        } catch (_: Throwable) {
            return
        }
        val id = request.optString("id", "")
        val text = request.optString("text", "")
        if (id.isEmpty() || text.isEmpty()) return
        val sourceNodeId = messageEvent.sourceNodeId
        executor.execute {
            val response = handleRequest(id, text) ?: return@execute
            val payload = JSONObject().apply {
                put("id", id)
                put("ok", response.ok)
                if (response.text != null) put("text", response.text)
                if (response.error != null) put("error", response.error)
                if (response.errorCode != null) put("errorCode", response.errorCode)
                put("backendLatencyMs", response.latencyMillis)
                if (response.serverTime != null) put("serverTime", response.serverTime)
                put("dispatched", response.dispatched)
                if (response.queueId != null) put("queue_id", response.queueId)
                if (response.action != null) {
                    val actionJson = JSONObject().apply {
                        put("type", response.action.type)
                        response.action.seconds?.let { put("seconds", it) }
                        response.action.hour?.let { put("hour", it) }
                        response.action.minute?.let { put("minute", it) }
                        response.action.command?.let { put("command", it) }
                    }
                    put("action", actionJson)
                }
            }.toString().toByteArray(Charsets.UTF_8)
            try {
                Wearable.getMessageClient(applicationContext)
                    .sendMessage(sourceNodeId, AssistantProtocol.PATH_RESPONSE, payload)
            } catch (t: Throwable) {
                logger.log(
                    "response_send_failed",
                    meta = mapOf(
                        "requestId" to id,
                        "error" to t.javaClass.simpleName,
                    ),
                )
            }
        }
    }

    override fun onDestroy() {
        updateManager.shutdown()
        wearUpdateRelay.shutdown()
        executor.shutdown()
        super.onDestroy()
    }

    private fun handleLogUpload(data: ByteArray) {
        executor.execute {
            try {
                val raw = String(data, Charsets.UTF_8)
                val obj = JSONObject(raw)
                val logsDir = java.io.File(applicationContext.filesDir, "watch_logs")
                if (!logsDir.exists()) logsDir.mkdirs()
                val logFile = java.io.File(logsDir, "received_watch.log")
                logFile.appendText("--- Upload at ${obj.optLong("timestamp")} ---\n", Charsets.UTF_8)
                val lines = mutableListOf<String>()
                val arr = obj.optJSONArray("logs")
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val line = arr.getString(i)
                        lines += line
                        logFile.appendText(line + "\n", Charsets.UTF_8)
                    }
                }
                forwardWearUpdateLines(lines)
            } catch (_: Throwable) {
            }
        }
    }

    /**
     * Re-logs new watch `update_*` lines into the phone log so the
     * watch install outcome (status/message/session) is observable
     * from the phone surface; the watch-local log and
     * received_watch.log are both app-private and unreadable from
     * the background (#298). Only allowlisted keys survive, and the
     * resent window is deduplicated by persisted keys.
     */
    private fun forwardWearUpdateLines(lines: List<String>) {
        val prefs = applicationContext.getSharedPreferences(
            "wear_update_log_dedupe",
            android.content.Context.MODE_PRIVATE,
        )
        val seenKeys = prefs.getString("seen_keys", "")
            ?.split("\n")
            ?.filter { it.isNotEmpty() }
            ?: emptyList()
        val (fresh, updatedSeen) = UpdateLogForwardPolicy.selectNewUpdateLines(lines, seenKeys)
        if (fresh.isEmpty()) return
        prefs.edit().putString("seen_keys", updatedSeen.joinToString("\n")).apply()
        for (line in fresh) {
            val meta = mutableMapOf<String, String>()
            try {
                val obj = JSONObject(line)
                for (key in UpdateLogForwardPolicy.ALLOWED_KEYS) {
                    if (key == "event") continue
                    val value = obj.optString(key, "")
                    if (value.isNotEmpty()) meta[key] = value.take(300)
                }
                meta["source"] = "wear"
                logger.log(
                    "wear_" + obj.optString("event", "update_unknown"),
                    meta = meta,
                )
            } catch (_: Throwable) {
                logger.log(
                    "wear_update_unparsable",
                    meta = mapOf("source" to "wear"),
                )
            }
        }
    }

    private data class ResponseData(
        val ok: Boolean,
        val text: String?,
        val error: String?,
        val errorCode: String?,
        val latencyMillis: Long,
        val serverTime: String? = null,
        val dispatched: Boolean = false,
        val queueId: String? = null,
        val action: ActionPayload? = null,
    )

    private fun handleRequest(id: String, text: String): ResponseData? {
        val recentIds = store.recentRequestIds()
        if (recentIds.contains(id)) {
            logger.log(
                CompanionEvents.DUPLICATE_REQUEST,
                meta = mapOf("requestId" to id, "source" to CompanionProtocol.SOURCE_WATCH),
            )
            return null
        }
        val settings = CompanionSettings(applicationContext)
        if (!settings.isConfigured()) {
            store.recordRequestId(id)
            logger.log(
                CompanionEvents.CHAT_FAILED,
                latencyMs = 0L,
                meta = mapOf(
                    "requestId" to id,
                    "source" to CompanionProtocol.SOURCE_WATCH,
                    "errorCode" to ErrorCodes.NOT_CONFIGURED,
                    "retryable" to "false",
                ),
            )
            return ResponseData(
                ok = false,
                text = null,
                error = "スマホ側のバックエンドURLが未設定です",
                errorCode = ErrorCodes.NOT_CONFIGURED,
                latencyMillis = 0L,
            )
        }
        when (val stage = ThreeStageGate.enter(
            applicationContext, logger, store, settings, id,
            CompanionProtocol.SOURCE_WATCH, text,
        )) {
            is ThreeStageOutcome.Executed -> {
                store.recordRequestId(id)
                val payload = ActionIntentParser.toPayload(stage.decision)
                return ResponseData(
                    ok = true,
                    text = null,
                    error = null,
                    errorCode = null,
                    latencyMillis = 0L,
                    action = payload,
                )
            }
            ThreeStageOutcome.Queued -> {
                store.recordRequestId(id)
                return ResponseData(
                    ok = true,
                    text = "判定しています",
                    error = null,
                    errorCode = null,
                    latencyMillis = 0L,
                )
            }
            ThreeStageOutcome.Legacy -> Unit
        }
        logger.log(
            CompanionEvents.CHAT_SEND,
            meta = mapOf(
                "requestId" to id,
                "source" to CompanionProtocol.SOURCE_WATCH,
                "textLen" to text.length.toString(),
            ),
        )
        val result = HttpBackendClient(settings.backendUrl, settings.apiToken)
            .postChat(CompanionProtocol.SOURCE_WATCH, text)
        val latency = result.latencyMillis
        store.recordRequestId(id)
        return when (val outcome = result.outcome) {
            is ChatOutcome.SelfAnswer -> {
                logger.log(
                    CompanionEvents.CHAT_SELF_ANSWER,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to id,
                        "source" to CompanionProtocol.SOURCE_WATCH,
                        "replyLen" to outcome.reply.length.toString(),
                    ),
                )
                ResponseData(
                    ok = true,
                    text = outcome.reply,
                    error = null,
                    errorCode = null,
                    latencyMillis = latency,
                )
            }
            is ChatOutcome.Dispatched -> {
                logger.log(
                    CompanionEvents.CHAT_DISPATCHED,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to id,
                        "source" to CompanionProtocol.SOURCE_WATCH,
                        "queueId" to outcome.queueId,
                        "replyLen" to outcome.reply.length.toString(),
                    ),
                )
                val now = System.currentTimeMillis()
                store.updateQueue { items ->
                    MuseQueue.addDispatched(items, outcome.queueId, CompanionProtocol.SOURCE_WATCH, now)
                }
                logger.log(
                    CompanionEvents.QUEUE_PERSISTED,
                    meta = mapOf(
                        "queueId" to outcome.queueId,
                        "source" to CompanionProtocol.SOURCE_WATCH,
                    ),
                )
                CompanionHubService.start(applicationContext)
                ResponseData(
                    ok = true,
                    text = outcome.reply,
                    error = null,
                    errorCode = null,
                    latencyMillis = latency,
                    dispatched = true,
                    queueId = outcome.queueId,
                )
            }
            is ChatOutcome.LocalAction -> {
                val actionPayload = ActionIntentParser.toPayload(outcome.decision)
                logger.log(
                    CompanionEvents.CHAT_ACTION,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to id,
                        "source" to CompanionProtocol.SOURCE_WATCH,
                        "actionType" to (actionPayload?.type ?: "unknown"),
                    ),
                )
                ResponseData(
                    ok = true,
                    text = outcome.reply.ifEmpty { null },
                    error = null,
                    errorCode = null,
                    latencyMillis = latency,
                    action = actionPayload,
                )
            }
            is ChatOutcome.RejectedAction -> {
                logger.log(
                    CompanionEvents.CHAT_ACTION_REJECTED,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to id,
                        "source" to CompanionProtocol.SOURCE_WATCH,
                        "actionType" to (outcome.rawActionType ?: ""),
                    ),
                )
                ResponseData(
                    ok = true,
                    text = outcome.fallbackReply,
                    error = null,
                    errorCode = null,
                    latencyMillis = latency,
                )
            }
            is ChatOutcome.Failure -> {
                logger.log(
                    CompanionEvents.CHAT_FAILED,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to id,
                        "source" to CompanionProtocol.SOURCE_WATCH,
                        "errorCode" to outcome.errorCode,
                        "retryable" to outcome.retryable.toString(),
                    ),
                )
                if (outcome.retryable) {
                    val now = System.currentTimeMillis()
                    var evicted: OutboxRequest? = null
                    store.updateOutbox { items ->
                        val result = OutboxPolicy.enqueue(
                            items = items,
                            request = OutboxRequest(
                                requestId = id,
                                source = CompanionProtocol.SOURCE_WATCH,
                                text = text,
                                createdAtMillis = now,
                                nextAttemptAtMillis = now,
                            ),
                            now = now,
                        )
                        evicted = result.evicted
                        result.items
                    }
                    if (evicted != null) {
                        logger.log(
                            CompanionEvents.OUTBOX_DROPPED,
                            meta = mapOf(
                                "requestId" to evicted?.requestId.orEmpty(),
                                "source" to CompanionProtocol.SOURCE_WATCH,
                                "reason" to "queue_full",
                            ),
                        )
                    }
                    logger.log(
                        CompanionEvents.OUTBOX_ENQUEUED,
                        meta = mapOf(
                            "requestId" to id,
                            "source" to CompanionProtocol.SOURCE_WATCH,
                        ),
                    )
                    CompanionHubService.start(applicationContext)
                    val message = "届きませんでした。あとで再送します"
                    ResponseData(
                        ok = false,
                        text = message,
                        error = outcome.message,
                        errorCode = outcome.errorCode,
                        latencyMillis = latency,
                    )
                } else {
                    ResponseData(
                        ok = false,
                        text = outcome.message,
                        error = outcome.message,
                        errorCode = outcome.errorCode,
                        latencyMillis = latency,
                    )
                }
            }
        }
    }
}
