package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ThreeStageRouterTest {
    private fun route(text: String) = CommandRouter.route(text)

    @Test
    fun stopwatchPhrasingVariations() {
        assertEquals(
            RouteDecision.Stopwatch(StopwatchAction.START),
            route("ストップウォッチで計って"),
        )
        assertEquals(RouteDecision.Stopwatch(StopwatchAction.START), route("タイム計って"))
        assertEquals(RouteDecision.Stopwatch(StopwatchAction.START), route("計測開始"))
        assertEquals(RouteDecision.Stopwatch(StopwatchAction.STOP), route("計測止めて"))
        assertEquals(RouteDecision.Stopwatch(StopwatchAction.RESUME), route("計測再開"))
        assertEquals(RouteDecision.Stopwatch(StopwatchAction.RESET), route("計測リセット"))
    }

    @Test
    fun measureAloneIsNotAbsorbed() {
        // 「計って」単独は文脈なしでは吸わない（分類器/判定へ回す）。
        assertTrue(route("計って") is RouteDecision.AskBackend)
    }

    @Test
    fun timerPhrasingVariations() {
        fun seconds(text: String): Int {
            val decision = route(text)
            assertTrue("$text -> $decision", decision is RouteDecision.SetTimer)
            return (decision as RouteDecision.SetTimer).durationSeconds
        }
        assertEquals(180, seconds("3分計って"))
        assertEquals(180, seconds("3分測って"))
        assertEquals(180, seconds("3分たったら鳴らして"))
        assertEquals(180, seconds("3分後に起こして"))
        assertEquals(180, seconds("タイマー3分"))
        assertEquals(180, seconds("3分のタイマーかけて"))
    }

    @Test
    fun relativeAlarmStaysTimer() {
        assertTrue(route("3分後にアラーム") is RouteDecision.SetTimer)
    }

    @Test
    fun alarmPhrasingVariations() {
        fun alarm(text: String): RouteDecision.SetAlarm {
            val decision = route(text)
            assertTrue("$text -> $decision", decision is RouteDecision.SetAlarm)
            return decision as RouteDecision.SetAlarm
        }
        assertEquals(7, alarm("7時にアラームかけて").hour)
        assertEquals(7, alarm("7時にアラームセットして").hour)
        assertEquals(7, alarm("7時に鳴らして").hour)
        assertEquals(7, alarm("7時に起こして").hour)
        assertEquals(30, alarm("7時30分に起こして").minute)
    }

    @Test
    fun timeAndDateVariations() {
        assertEquals(RouteDecision.QueryTime, route("今何分"))
        assertEquals(RouteDecision.QueryTime, route("何時何分"))
        assertEquals(RouteDecision.QueryTime, route("時刻確認"))
        assertEquals(RouteDecision.QueryDate, route("今日は何曜日"))
        assertEquals(RouteDecision.QueryDate, route("何月何日"))
    }

    @Test
    fun batteryVariationsAndExclusions() {
        assertEquals(RouteDecision.QueryBattery, route("電池あとどれくらい"))
        assertEquals(RouteDecision.QueryBattery, route("充電何パーセント"))
        assertEquals(RouteDecision.QueryBattery, route("バッテリー残り"))
        assertTrue(route("スマホの電池残量") is RouteDecision.AskBackend)
        assertTrue(route("電池の寿命は") is RouteDecision.AskBackend)
    }

    @Test
    fun flashlightVariationsAndExclusions() {
        assertEquals(RouteDecision.OpenFlashlight, route("ライト点けて"))
        assertEquals(RouteDecision.OpenFlashlight, route("明かりつけて"))
        assertEquals(RouteDecision.OpenFlashlight, route("画面明るくして"))
        assertTrue(route("部屋の明かりつけて") is RouteDecision.AskBackend)
        assertTrue(route("リビングの照明をつけて") is RouteDecision.AskBackend)
    }

    @Test
    fun metaQuestionsStayBackend() {
        assertTrue(route("タイマーの使い方") is RouteDecision.AskBackend)
        assertTrue(route("ストップウォッチのおすすめ") is RouteDecision.AskBackend)
    }
}
