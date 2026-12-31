package io.github.centervil.watchassistant.phone.provision

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.phone.logging.EventLogger

class ProvisioningReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        val logger = EventLogger(context)
        val action = intent?.action
        val hasAction = !action.isNullOrBlank()
        val actionMatched = action == ACTION_PROVISION
        logger.log(
            AssistantEvents.PROVISIONING_BROADCAST_RECEIVED,
            meta = mapOf(
                "hasAction" to hasAction.toString(),
                "actionMatched" to actionMatched.toString(),
            ),
        )
        Log.i(
            ProvisioningManager.TAG,
            "provisioning_broadcast_received has_action=$hasAction matched=$actionMatched",
        )
        if (!actionMatched) {
            logger.log(
                AssistantEvents.PROVISIONING_RESULT,
                meta = mapOf("status" to "rejected_action_mismatch"),
            )
            Log.i(ProvisioningManager.TAG, "provisioning_result=rejected_action_mismatch")
            return
        }
        ProvisioningManager(context, logger).handleIntent(intent)
    }

    companion object {
        const val ACTION_PROVISION =
            "io.github.centervil.watchassistant.action.PROVISION"
    }
}
