package io.github.centervil.watchassistant.wear.complication

import android.app.PendingIntent
import android.content.Intent
import androidx.wear.watchface.complications.data.ComplicationData
import androidx.wear.watchface.complications.data.ComplicationType
import androidx.wear.watchface.complications.data.PlainComplicationText
import androidx.wear.watchface.complications.data.ShortTextComplicationData
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceService
import androidx.wear.watchface.complications.datasource.ComplicationRequest
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceService.ComplicationRequestListener
import io.github.centervil.watchassistant.wear.MainActivity

class WatchAssistantComplicationService : ComplicationDataSourceService() {
    override fun onComplicationRequest(
        request: ComplicationRequest,
        listener: ComplicationRequestListener,
    ) {
        listener.onComplicationData(buildData(request.complicationType))
    }

    override fun getPreviewData(type: ComplicationType): ComplicationData? = buildData(type)

    private fun buildData(type: ComplicationType): ComplicationData? {
        if (type != ComplicationType.SHORT_TEXT) return null
        val text = PlainComplicationText.Builder("話す").build()
        val description = PlainComplicationText.Builder("音声アシスタントを起動").build()
        val intent = Intent(this, MainActivity::class.java).apply {
            action = "io.github.centervil.watchassistant.action.START_LISTENING"
        }
        val pendingIntent = PendingIntent.getActivity(
            this,
            2,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        return ShortTextComplicationData.Builder(text = text, contentDescription = description)
            .setTapAction(pendingIntent)
            .build()
    }
}
