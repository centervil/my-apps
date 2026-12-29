package io.github.centervil.watchassistant.wear.messaging

import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import io.github.centervil.watchassistant.core.AssistantProtocol

class WearResponseListenerService : WearableListenerService() {
    override fun onMessageReceived(messageEvent: MessageEvent) {
        if (messageEvent.path == AssistantProtocol.PATH_RESPONSE) {
            ResponseDispatcher.dispatch(String(messageEvent.data, Charsets.UTF_8))
        }
    }
}
