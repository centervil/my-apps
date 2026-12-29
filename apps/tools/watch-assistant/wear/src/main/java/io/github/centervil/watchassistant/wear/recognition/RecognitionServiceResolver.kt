package io.github.centervil.watchassistant.wear.recognition

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.provider.Settings
import android.speech.RecognitionService
import io.github.centervil.watchassistant.core.RecognitionServiceSelection
import io.github.centervil.watchassistant.core.RecognitionServiceSelector
import io.github.centervil.watchassistant.wear.assist.WatchAssistantRecognitionService

object RecognitionServiceResolver {
    private const val SETTING_VOICE_RECOGNITION_SERVICE = "voice_recognition_service"

    fun resolve(context: Context): RecognitionServiceSelection {
        val available = try {
            context.packageManager
                .queryIntentServices(Intent(RecognitionService.SERVICE_INTERFACE), 0)
                .mapNotNull { resolveInfo ->
                    resolveInfo.serviceInfo?.let { serviceInfo ->
                        ComponentName(serviceInfo.packageName, serviceInfo.name).flattenToString()
                    }
                }
        } catch (_: Throwable) {
            emptyList()
        }

        val default = try {
            Settings.Secure.getString(
                context.contentResolver,
                SETTING_VOICE_RECOGNITION_SERVICE,
            )
        } catch (_: Throwable) {
            null
        }?.trim()?.takeIf { it.isNotEmpty() }?.let { raw ->
            ComponentName.unflattenFromString(raw)?.flattenToString() ?: raw
        }

        val selfComponents = available
            .filter { ComponentName.unflattenFromString(it)?.packageName == context.packageName }
            .toSet() +
            ComponentName(context, WatchAssistantRecognitionService::class.java).flattenToString()

        return RecognitionServiceSelector.select(
            defaultComponent = default,
            availableComponents = available,
            selfComponents = selfComponents,
        )
    }
}
