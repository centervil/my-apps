package io.github.centervil.watchassistant.wear.update

import android.net.Uri
import com.google.android.gms.wearable.ChannelClient
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.WearUpdateOffer
import io.github.centervil.watchassistant.core.WearUpdateRelayProtocol
import io.github.centervil.watchassistant.wear.logging.EventLogger
import org.json.JSONObject
import java.io.File

/**
 * Receives a signed wear APK relayed by the phone (#298): first a
 * metadata message (version, SHA-256, size), then the APK itself
 * over a Data Layer channel, which works over Bluetooth while the
 * watch Wi-Fi is off. Verification and install happen in
 * [UpdateManager.verifyAndInstallReceived].
 */
class WearUpdateListenerService : WearableListenerService() {
    private lateinit var logger: EventLogger

    override fun onCreate() {
        super.onCreate()
        logger = EventLogger(applicationContext)
    }

    override fun onMessageReceived(messageEvent: MessageEvent) {
        if (messageEvent.path != WearUpdateRelayProtocol.PATH_UPDATE_META) return
        try {
            val obj = JSONObject(String(messageEvent.data, Charsets.UTF_8))
            val offer = WearUpdateOffer(
                versionName = obj.optString("version", ""),
                sha256Hex = obj.optString("sha256", ""),
                sizeBytes = obj.optLong("size", 0L),
            )
            pendingOffer = offer
            logger.log(
                AssistantEvents.UPDATE_RELAY_OFFER,
                meta = mapOf(
                    "version" to offer.versionName,
                    "bytes" to offer.sizeBytes.toString(),
                ),
            )
        } catch (t: Throwable) {
            logger.log(
                AssistantEvents.UPDATE_RELAY_REJECTED,
                meta = mapOf("reason" to "bad_meta_${t.javaClass.simpleName}"),
            )
        }
    }

    override fun onChannelOpened(channel: ChannelClient.Channel) {
        if (channel.path != WearUpdateRelayProtocol.PATH_UPDATE_CHANNEL) return
        val offer = pendingOffer
        if (offer == null) {
            logger.log(
                AssistantEvents.UPDATE_RELAY_REJECTED,
                meta = mapOf("reason" to "channel_without_meta"),
            )
            Wearable.getChannelClient(applicationContext).close(channel)
            return
        }
        val dir = File(cacheDir, "updates").apply { mkdirs() }
        val file = File(dir, "watch-assistant-wear-relay.apk")
        if (file.exists()) file.delete()
        val channelClient = Wearable.getChannelClient(applicationContext)
        channelClient.receiveFile(channel, Uri.fromFile(file), false)
            .addOnSuccessListener {
                channelClient.registerChannelCallback(
                    channel,
                    object : ChannelClient.ChannelCallback() {
                        override fun onInputClosed(
                            closedChannel: ChannelClient.Channel,
                            closeReason: Int,
                            appSpecificErrorCode: Int,
                        ) {
                            channelClient.unregisterChannelCallback(this)
                            pendingOffer = null
                            if (closeReason == ChannelClient.ChannelCallback.CLOSE_REASON_NORMAL) {
                                UpdateManager(applicationContext, logger)
                                    .verifyAndInstallReceived(file, offer)
                            } else {
                                logger.log(
                                    AssistantEvents.UPDATE_RELAY_REJECTED,
                                    meta = mapOf(
                                        "version" to offer.versionName,
                                        "reason" to "channel_closed_$closeReason",
                                    ),
                                )
                                file.delete()
                            }
                        }
                    },
                )
            }
            .addOnFailureListener { error ->
                pendingOffer = null
                logger.log(
                    AssistantEvents.UPDATE_RELAY_REJECTED,
                    meta = mapOf(
                        "version" to offer.versionName,
                        "reason" to "receive_failed_${error.javaClass.simpleName}",
                    ),
                )
            }
    }

    companion object {
        @Volatile
        private var pendingOffer: WearUpdateOffer? = null
    }
}
