package io.github.centervil.watchassistant.phone.delivery

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.github.centervil.watchassistant.phone.logging.EventLogger

class ReplyStopReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_STOP_REPLY) return
        EventLogger(context).log("reply_stop_requested")
        ReplyDeliveryManager.stopActive()
    }

    companion object {
        const val ACTION_STOP_REPLY = "io.github.centervil.watchassistant.action.STOP_REPLY"
    }
}
