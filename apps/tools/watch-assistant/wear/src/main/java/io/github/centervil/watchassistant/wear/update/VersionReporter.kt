package io.github.centervil.watchassistant.wear.update

import android.content.Context
import com.google.android.gms.wearable.Wearable
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.VersionReportPolicy
import io.github.centervil.watchassistant.wear.logging.EventLogger

/**
 * Sends the running wear version to the phone over the Data Layer; the
 * phone relays it to the companion backend as update-reach proof
 * (#298). The watch has no backend URL of its own. Fire-and-forget:
 * a missing phone node is logged, never retried inline.
 */
object VersionReporter {

    fun reportWear(context: Context, logger: EventLogger, trigger: String) {
        val appContext = context.applicationContext
        val report = try {
            val info = appContext.packageManager.getPackageInfo(appContext.packageName, 0)
            VersionReportPolicy.sanitize(
                device = VersionReportPolicy.DEVICE_WEAR,
                versionName = info.versionName ?: "0.0.0",
                versionCode = info.longVersionCode,
                trigger = trigger,
                reportedAtEpochMs = System.currentTimeMillis(),
            )
        } catch (_: Throwable) {
            null
        } ?: return
        val payload = VersionReportPolicy.toJson(report).toByteArray(Charsets.UTF_8)
        try {
            Wearable.getNodeClient(appContext).connectedNodes
                .addOnSuccessListener { nodes ->
                    val nearby = nodes.filter { it.isNearby }
                    val node = nearby.ifEmpty { nodes }.firstOrNull()
                    if (node == null) {
                        logger.log(
                            AssistantEvents.VERSION_REPORT,
                            meta = mapOf(
                                "device" to "wear",
                                "version" to report.versionName,
                                "trigger" to report.trigger,
                                "result" to "no_phone_node",
                            ),
                        )
                        return@addOnSuccessListener
                    }
                    Wearable.getMessageClient(appContext)
                        .sendMessage(node.id, AssistantProtocol.PATH_VERSION_REPORT, payload)
                        .addOnSuccessListener {
                            logger.log(
                                AssistantEvents.VERSION_REPORT,
                                meta = mapOf(
                                    "device" to "wear",
                                    "version" to report.versionName,
                                    "trigger" to report.trigger,
                                    "result" to "sent_to_phone",
                                ),
                            )
                        }
                        .addOnFailureListener { e ->
                            logger.log(
                                AssistantEvents.VERSION_REPORT,
                                meta = mapOf(
                                    "device" to "wear",
                                    "version" to report.versionName,
                                    "trigger" to report.trigger,
                                    "result" to "send_failed",
                                    "error" to e.javaClass.simpleName,
                                ),
                            )
                        }
                }
                .addOnFailureListener { e ->
                    logger.log(
                        AssistantEvents.VERSION_REPORT,
                        meta = mapOf(
                            "device" to "wear",
                            "version" to report.versionName,
                            "trigger" to report.trigger,
                            "result" to "node_lookup_failed",
                            "error" to e.javaClass.simpleName,
                        ),
                    )
                }
        } catch (t: Throwable) {
            logger.log(
                AssistantEvents.VERSION_REPORT,
                meta = mapOf(
                    "device" to "wear",
                    "version" to report.versionName,
                    "trigger" to report.trigger,
                    "result" to "send_error",
                    "error" to t.javaClass.simpleName,
                ),
            )
        }
    }
}
