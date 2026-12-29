package io.github.centervil.watchassistant.wear.tile

import android.content.ComponentName
import androidx.concurrent.futures.CallbackToFutureAdapter
import androidx.wear.protolayout.ActionBuilders
import androidx.wear.protolayout.DimensionBuilders
import androidx.wear.protolayout.LayoutElementBuilders
import androidx.wear.protolayout.ModifiersBuilders
import androidx.wear.protolayout.TimelineBuilders
import androidx.wear.protolayout.TypeBuilders
import androidx.wear.tiles.RequestBuilders
import androidx.wear.tiles.TileBuilders
import androidx.wear.tiles.TileService
import com.google.common.util.concurrent.ListenableFuture
import io.github.centervil.watchassistant.wear.MainActivity

class WatchAssistantTileService : TileService() {
    override fun onTileRequest(
        requestParams: RequestBuilders.TileRequest,
    ): ListenableFuture<TileBuilders.Tile> {
        return CallbackToFutureAdapter.getFuture<TileBuilders.Tile> { completer ->
            completer.set(createTile())
            "watch-assistant-tile"
        }
    }

    private fun createTile(): TileBuilders.Tile {
        val action = ActionBuilders.launchAction(ComponentName(this, MainActivity::class.java))
        val clickable = ModifiersBuilders.Clickable.Builder()
            .setId("open_assistant")
            .setOnClick(action)
            .build()
        val modifiers = ModifiersBuilders.Modifiers.Builder()
            .setClickable(clickable)
            .build()
        val text = LayoutElementBuilders.Text.Builder()
            .setText(TypeBuilders.StringProp.Builder("話す").build())
            .build()
        val box = LayoutElementBuilders.Box.Builder()
            .setWidth(DimensionBuilders.expand())
            .setHeight(DimensionBuilders.expand())
            .setModifiers(modifiers)
            .addContent(text)
            .build()
        val timeline = TimelineBuilders.Timeline.fromLayoutElement(box)
        return TileBuilders.Tile.Builder()
            .setResourcesVersion("1")
            .setTileTimeline(timeline)
            .setFreshnessIntervalMillis(0L)
            .build()
    }
}
