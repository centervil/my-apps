package io.github.centervil.watchassistant.phone.delivery

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import com.google.android.gms.wearable.Wearable
import io.github.centervil.watchassistant.core.AudioOutputKind
import io.github.centervil.watchassistant.core.AudioRoutePolicy
import io.github.centervil.watchassistant.core.CompanionEvents
import io.github.centervil.watchassistant.core.CompanionProtocol
import io.github.centervil.watchassistant.core.DeliveryPlan
import io.github.centervil.watchassistant.core.DeliveryPolicy
import io.github.centervil.watchassistant.core.QueuedReply
import io.github.centervil.watchassistant.core.ReplyTextChunker
import io.github.centervil.watchassistant.phone.logging.EventLogger
import org.json.JSONObject
import java.util.Locale

class ReplyDeliveryManager(
    context: Context,
    private val logger: EventLogger,
) {
    private val appContext = context.applicationContext
    private val handler = Handler(Looper.getMainLooper())
    private val notificationManager =
        appContext.getSystemService(NotificationManager::class.java)
    private val audioManager = appContext.getSystemService(AudioManager::class.java)

    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var ttsFailed = false
    private val ttsReadyCallbacks = mutableListOf<(Boolean) -> Unit>()

    private var active: ActiveDelivery? = null
    @Volatile
    private var activeFlag = false
    private var generationCounter = 0L

    private class ActiveDelivery(
        val token: Long,
        val item: QueuedReply,
        val plan: DeliveryPlan,
        val onFinished: (String) -> Unit,
    ) {
        var finished = false
        var focusRequested = false
        var focusAcquired = false
        var focusRequest: AudioFocusRequest? = null
        var notificationPosted = false
        var ttsActive = false
        var ttsStarted = false
        var ttsChunks = 0
        var ttsLastUtteranceId: String? = null
        var ttsWatchdog: Runnable? = null
        var watchSendCompleted = false
        var watchWatchdog: Runnable? = null
    }

    fun deliver(
        item: QueuedReply,
        forceHeadset: Boolean? = null,
        onFinished: (String) -> Unit = {},
    ) {
        handler.post { startDelivery(item, forceHeadset, onFinished) }
    }

    fun isActive(): Boolean = activeFlag

    fun shutdown() {
        handler.post {
            interrupt("shutdown")
            activeFlag = false
            tts?.shutdown()
            tts = null
            ttsReady = false
        }
    }

    private fun startDelivery(
        item: QueuedReply,
        forceHeadset: Boolean?,
        onFinished: (String) -> Unit,
    ) {
        if (active != null) {
            logger.log(
                CompanionEvents.REPLY_DELIVERY_START,
                meta = mapOf("queueId" to item.id, "result" to "busy"),
            )
            onFinished("busy")
            return
        }
        val headset = forceHeadset ?: detectHeadsetConnected()
        val plan = DeliveryPolicy.plan(headset, item.source)
        generationCounter += 1L
        val delivery = ActiveDelivery(generationCounter, item, plan, onFinished)
        active = delivery
        activeFlag = true
        activeManager = this
        logger.log(
            CompanionEvents.REPLY_DELIVERY_START,
            meta = mapOf(
                "queueId" to item.id,
                "source" to item.source,
                "headset" to plan.headsetConnected.toString(),
                "replyLen" to item.reply.length.toString(),
            ),
        )
        if (!plan.useTts && !plan.requestFocus && !plan.notify && !plan.sendWatchReply) {
            logger.log(
                CompanionEvents.REPLY_DELIVERY_SKIPPED,
                meta = mapOf(
                    "queueId" to item.id,
                    "source" to item.source,
                    "reason" to "watch_throw_in_only",
                ),
            )
            finishDelivery(delivery, "skipped_watch")
            return
        }

        if (plan.requestFocus) {
            requestTransientFocus(delivery)
            if (plan.notify) postNotification(delivery)
            if (!delivery.focusAcquired) {
                logger.log(
                    CompanionEvents.REPLY_TTS_UNAVAILABLE,
                    meta = mapOf("queueId" to delivery.item.id, "reason" to "focus_denied"),
                )
                finishDelivery(delivery, "focus_denied")
                return
            }
            ensureTts { ready ->
                if (delivery.token != active?.token || delivery.finished) return@ensureTts
                if (!ready) {
                    logger.log(
                        CompanionEvents.REPLY_TTS_UNAVAILABLE,
                        meta = mapOf("queueId" to delivery.item.id, "reason" to "engine_unavailable"),
                    )
                    finishDelivery(delivery, "tts_unavailable")
                    return@ensureTts
                }
                speakChunks(delivery)
            }
            return
        }
        if (plan.notify) postNotification(delivery)
        if (plan.sendWatchReply) {
            sendWatchReply(delivery)
        } else {
            finishDelivery(delivery, "ok")
        }
    }

    private fun requestTransientFocus(delivery: ActiveDelivery) {
        val attributes = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ASSISTANT)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
            .build()
        val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
            .setAudioAttributes(attributes)
            .setAcceptsDelayedFocusGain(false)
            .setWillPauseWhenDucked(false)
            .setOnAudioFocusChangeListener { change ->
                handler.post { handleFocusChange(delivery, change) }
            }
            .build()
        delivery.focusRequested = true
        delivery.focusRequest = request
        val result = try {
            audioManager.requestAudioFocus(request)
        } catch (t: Throwable) {
            logger.log(
                CompanionEvents.REPLY_FOCUS_DENIED,
                meta = mapOf(
                    "queueId" to delivery.item.id,
                    "reason" to t.javaClass.simpleName,
                ),
            )
            AudioManager.AUDIOFOCUS_REQUEST_FAILED
        }
        if (result == AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
            delivery.focusAcquired = true
            logger.log(
                CompanionEvents.REPLY_FOCUS_ACQUIRED,
                meta = mapOf("queueId" to delivery.item.id, "usage" to "assistant"),
            )
        } else {
            logger.log(
                CompanionEvents.REPLY_FOCUS_DENIED,
                meta = mapOf("queueId" to delivery.item.id, "result" to result.toString()),
            )
        }
    }

    private fun handleFocusChange(delivery: ActiveDelivery, change: Int) {
        if (delivery.token != active?.token || delivery.finished) return
        if (change == AudioManager.AUDIOFOCUS_LOSS ||
            change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT ||
            change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK
        ) {
            delivery.focusAcquired = false
            interrupt("focus_loss")
        }
    }

    private fun releaseFocus(delivery: ActiveDelivery) {
        if (!delivery.focusRequested) return
        try {
            delivery.focusRequest?.let { audioManager.abandonAudioFocusRequest(it) }
        } catch (_: Throwable) {
        }
        logger.log(
            CompanionEvents.REPLY_FOCUS_RELEASED,
            meta = mapOf(
                "queueId" to delivery.item.id,
                "hadFocus" to delivery.focusAcquired.toString(),
            ),
        )
        delivery.focusAcquired = false
        delivery.focusRequested = false
    }

    private fun ensureTts(onReady: (Boolean) -> Unit) {
        if (ttsReady) {
            onReady(true)
            return
        }
        if (ttsFailed) {
            onReady(false)
            return
        }
        ttsReadyCallbacks += onReady
        if (tts != null) return
        tts = TextToSpeech(appContext) { status ->
            handler.post {
                val engine = tts
                if (status != TextToSpeech.SUCCESS || engine == null) {
                    ttsFailed = true
                    notifyTtsReady(false)
                    return@post
                }
                val langResult = engine.setLanguage(Locale.JAPANESE)
                if (langResult == TextToSpeech.LANG_MISSING_DATA ||
                    langResult == TextToSpeech.LANG_NOT_SUPPORTED
                ) {
                    logger.log(
                        CompanionEvents.REPLY_TTS_UNAVAILABLE,
                        meta = mapOf("reason" to "language_unsupported"),
                    )
                    ttsFailed = true
                    notifyTtsReady(false)
                    return@post
                }
                engine.setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ASSISTANT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build(),
                )
                engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) = Unit

                    override fun onDone(utteranceId: String?) {
                        handler.post { handleTtsDone(utteranceId) }
                    }

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) {
                        handler.post { handleTtsError(utteranceId) }
                    }

                    override fun onError(utteranceId: String?, errorCode: Int) {
                        handler.post { handleTtsError(utteranceId) }
                    }

                    override fun onStop(utteranceId: String?, interrupted: Boolean) {
                        handler.post { handleTtsStopped(utteranceId) }
                    }
                })
                ttsReady = true
                notifyTtsReady(true)
            }
        }
    }

    private fun notifyTtsReady(ready: Boolean) {
        val callbacks = ttsReadyCallbacks.toList()
        ttsReadyCallbacks.clear()
        for (callback in callbacks) callback(ready)
    }

    private fun speakChunks(delivery: ActiveDelivery) {
        val engine = tts
        if (engine == null || !ttsReady) {
            finishDelivery(delivery, "tts_unavailable")
            return
        }
        val chunks = ReplyTextChunker.split(delivery.item.reply)
        if (chunks.isEmpty()) {
            finishDelivery(delivery, "empty_reply")
            return
        }
        val prefix = "reply-${delivery.token}-"
        delivery.ttsChunks = chunks.size
        delivery.ttsLastUtteranceId = "$prefix${chunks.lastIndex}"
        delivery.ttsActive = true
        delivery.ttsStarted = true
        logger.log(
            CompanionEvents.REPLY_TTS_START,
            meta = mapOf(
                "queueId" to delivery.item.id,
                "chunks" to chunks.size.toString(),
                "replyLen" to delivery.item.reply.length.toString(),
                "language" to "ja-JP",
            ),
        )
        for ((index, chunk) in chunks.withIndex()) {
            if (!delivery.ttsActive) return
            val mode = if (index == 0) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD
            val result = engine.speak(chunk, mode, null, "$prefix$index")
            if (result == TextToSpeech.ERROR) {
                handleTtsError("$prefix$index")
                return
            }
        }
        val watchdog = Runnable {
            if (delivery.token == active?.token && delivery.ttsActive && !delivery.finished) {
                delivery.ttsActive = false
                try {
                    engine.stop()
                } catch (_: Throwable) {
                }
                logger.log(
                    CompanionEvents.REPLY_TTS_INTERRUPTED,
                    meta = mapOf("queueId" to delivery.item.id, "reason" to "timeout"),
                )
                finishDelivery(delivery, "tts_timeout")
            }
        }
        delivery.ttsWatchdog = watchdog
        val timeoutMs = (30_000L + chunks.size * 15_000L).coerceAtMost(180_000L)
        handler.postDelayed(watchdog, timeoutMs)
    }

    private fun handleTtsDone(utteranceId: String?) {
        val delivery = active ?: return
        if (delivery.finished || !delivery.ttsActive) return
        if (utteranceId == null || !utteranceId.startsWith("reply-${delivery.token}-")) return
        if (utteranceId != delivery.ttsLastUtteranceId) return
        delivery.ttsActive = false
        delivery.ttsWatchdog?.let { handler.removeCallbacks(it) }
        logger.log(
            CompanionEvents.REPLY_TTS_DONE,
            meta = mapOf(
                "queueId" to delivery.item.id,
                "chunks" to delivery.ttsChunks.toString(),
                "replyLen" to delivery.item.reply.length.toString(),
            ),
        )
        finishDelivery(delivery, "ok")
    }

    private fun handleTtsError(utteranceId: String?) {
        val delivery = active ?: return
        if (delivery.finished || !delivery.ttsActive) return
        if (utteranceId != null && !utteranceId.startsWith("reply-${delivery.token}-")) return
        delivery.ttsActive = false
        delivery.ttsWatchdog?.let { handler.removeCallbacks(it) }
        try {
            tts?.stop()
        } catch (_: Throwable) {
        }
        logger.log(
            CompanionEvents.REPLY_TTS_INTERRUPTED,
            meta = mapOf("queueId" to delivery.item.id, "reason" to "tts_error"),
        )
        finishDelivery(delivery, "tts_error")
    }

    private fun handleTtsStopped(utteranceId: String?) {
        val delivery = active ?: return
        if (delivery.finished || !delivery.ttsActive) return
        if (utteranceId != null && !utteranceId.startsWith("reply-${delivery.token}-")) return
        delivery.ttsActive = false
        delivery.ttsWatchdog?.let { handler.removeCallbacks(it) }
        logger.log(
            CompanionEvents.REPLY_TTS_INTERRUPTED,
            meta = mapOf("queueId" to delivery.item.id, "reason" to "engine_stopped"),
        )
        finishDelivery(delivery, "engine_stopped")
    }

    private fun postNotification(delivery: ActiveDelivery) {
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Museからの返答",
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "バックエンドからの返答通知"
        }
        notificationManager.createNotificationChannel(channel)
        val builder = Notification.Builder(appContext, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Museからの返答")
            .setContentText(delivery.item.reply.take(80))
            .setStyle(Notification.BigTextStyle().bigText(delivery.item.reply.take(2000)))
            .setAutoCancel(true)
            .setCategory(Notification.CATEGORY_MESSAGE)
            .setOnlyAlertOnce(true)
        if (delivery.plan.useTts) {
            val stopIntent = Intent(appContext, ReplyStopReceiver::class.java).apply {
                action = ReplyStopReceiver.ACTION_STOP_REPLY
            }
            val stopPendingIntent = PendingIntent.getBroadcast(
                appContext,
                delivery.item.id.hashCode(),
                stopIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            builder.addAction(
                Notification.Action.Builder(
                    Icon.createWithResource(appContext, android.R.drawable.ic_media_pause),
                    "停止",
                    stopPendingIntent,
                ).build(),
            )
        }
        try {
            notificationManager.notify(NOTIFICATION_ID, builder.build())
            delivery.notificationPosted = true
        } catch (t: Throwable) {
            logger.log(
                CompanionEvents.REPLY_NOTIFICATION_POSTED,
                meta = mapOf(
                    "queueId" to delivery.item.id,
                    "posted" to "false",
                    "error" to t.javaClass.simpleName,
                ),
            )
            return
        }
        logger.log(
            CompanionEvents.REPLY_NOTIFICATION_POSTED,
            meta = mapOf("queueId" to delivery.item.id, "posted" to "true"),
        )
    }

    private fun sendWatchReply(delivery: ActiveDelivery) {
        val payload = JSONObject().apply {
            put("queue_id", delivery.item.id)
            put("source", delivery.item.source)
            put("reply", delivery.item.reply)
        }.toString().toByteArray(Charsets.UTF_8)
        val watchdog = Runnable {
            if (delivery.token == active?.token && !delivery.watchSendCompleted && !delivery.finished) {
                delivery.watchSendCompleted = true
                logger.log(
                    CompanionEvents.REPLY_WATCH_SEND_FAILED,
                    meta = mapOf("queueId" to delivery.item.id, "reason" to "timeout"),
                )
                finishDelivery(delivery, "watch_send_timeout")
            }
        }
        delivery.watchWatchdog = watchdog
        handler.postDelayed(watchdog, 5_000L)
        try {
            Wearable.getNodeClient(appContext).connectedNodes.addOnCompleteListener { nodesTask ->
                val nodes = if (nodesTask.isSuccessful) nodesTask.result else emptyList()
                if (nodes.isEmpty()) {
                    handler.post { completeWatchSend(delivery, "no_nodes", null) }
                    return@addOnCompleteListener
                }
                val node = nodes.first()
                Wearable.getMessageClient(appContext)
                    .sendMessage(node.id, CompanionProtocol.PATH_QUEUE_REPLY, payload)
                    .addOnCompleteListener { sendTask ->
                        if (sendTask.isSuccessful) {
                            handler.post { completeWatchSend(delivery, "sent", node.id) }
                        } else {
                            handler.post {
                                completeWatchSend(
                                    delivery,
                                    "send_failed:${sendTask.exception?.javaClass?.simpleName ?: "unknown"}",
                                    node.id,
                                )
                            }
                        }
                    }
            }
        } catch (t: Throwable) {
            completeWatchSend(delivery, "exception:${t.javaClass.simpleName}", null)
        }
    }

    private fun completeWatchSend(delivery: ActiveDelivery, result: String, nodeId: String?) {
        if (delivery.token != active?.token || delivery.watchSendCompleted || delivery.finished) return
        delivery.watchSendCompleted = true
        delivery.watchWatchdog?.let { handler.removeCallbacks(it) }
        if (result == "sent") {
            logger.log(
                CompanionEvents.REPLY_WATCH_SENT,
                meta = mapOf(
                    "queueId" to delivery.item.id,
                    "bytes" to delivery.item.reply.length.toString(),
                ),
            )
        } else {
            logger.log(
                CompanionEvents.REPLY_WATCH_SEND_FAILED,
                meta = mapOf("queueId" to delivery.item.id, "reason" to result),
            )
        }
        finishDelivery(delivery, if (result == "sent") "ok" else "watch_send_failed")
    }

    private fun interrupt(reason: String) {
        val delivery = active ?: return
        if (delivery.finished) return
        if (delivery.ttsActive) {
            delivery.ttsActive = false
            delivery.ttsWatchdog?.let { handler.removeCallbacks(it) }
            try {
                tts?.stop()
            } catch (_: Throwable) {
            }
            logger.log(
                CompanionEvents.REPLY_TTS_INTERRUPTED,
                meta = mapOf("queueId" to delivery.item.id, "reason" to reason),
            )
        }
        delivery.watchWatchdog?.let { handler.removeCallbacks(it) }
        finishDelivery(delivery, "interrupted:$reason")
    }

    private fun finishDelivery(delivery: ActiveDelivery, result: String) {
        if (delivery.finished) return
        delivery.finished = true
        delivery.ttsWatchdog?.let { handler.removeCallbacks(it) }
        delivery.watchWatchdog?.let { handler.removeCallbacks(it) }
        releaseFocus(delivery)
        if (active?.token == delivery.token) active = null
        if (activeManager === this) activeManager = null
        activeFlag = false
        delivery.onFinished(result)
    }

    fun detectHeadsetConnected(): Boolean {
        val kinds = try {
            audioManager.getDevices(AudioManager.GET_DEVICES_OUTPUTS).map { device ->
                when (device.type) {
                    AudioDeviceInfo.TYPE_BLUETOOTH_A2DP -> AudioOutputKind.BLUETOOTH_A2DP
                    AudioDeviceInfo.TYPE_BLUETOOTH_SCO -> AudioOutputKind.BLUETOOTH_SCO
                    AudioDeviceInfo.TYPE_WIRED_HEADSET,
                    AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
                    -> AudioOutputKind.WIRED_HEADSET
                    AudioDeviceInfo.TYPE_USB_HEADSET -> AudioOutputKind.USB_HEADSET
                    AudioDeviceInfo.TYPE_BUILTIN_SPEAKER -> AudioOutputKind.BUILTIN_SPEAKER
                    AudioDeviceInfo.TYPE_BUILTIN_EARPIECE -> AudioOutputKind.BUILTIN_EARPIECE
                    else -> AudioOutputKind.OTHER
                }
            }
        } catch (_: Throwable) {
            emptyList()
        }
        return AudioRoutePolicy.isHeadsetConnected(kinds)
    }

    companion object {
        private const val CHANNEL_ID = "companion_reply"
        private const val NOTIFICATION_ID = 2001

        @Volatile
        private var activeManager: ReplyDeliveryManager? = null

        fun stopActive() {
            val manager = activeManager ?: return
            manager.handler.post { manager.interrupt("stop_action") }
        }
    }
}
