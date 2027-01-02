package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class TimerMisjudgeTest {
    @Test
    fun feedbackMentioningTimerGoesToBackend() {
        // 2027-01-03 本人フィードバック再現: タイマーについて話している発話を
        // タイマー命令と誤判定して「時間を認識できませんでした」にしない。
        val phrases = listOf(
            "タイマー開くのはいいんだけど自作アプリが出てくる感じがあって変",
            "フィードバックしたらタイマーがエラーになる",
            "タイマーの時間が分かりませんとか言ってくるのはおかしい",
            "タイマーって言ったら一瞬自作アプリが出てくる",
            "アラーム開くのはいいけど表示が変だ",
        )
        for (phrase in phrases) {
            assertEquals(
                "expected AskBackend for '$phrase'",
                RouteDecision.AskBackend(phrase),
                CommandRouter.route(phrase),
            )
        }
    }

    @Test
    fun timerKeywordWithoutDurationOrCommandShapeGoesToBackend() {
        val phrases = listOf(
            "タイマーの話をしたい",
            "さっきのタイマーどうなったか確認したいんだけど",
            "アラームの話",
        )
        for (phrase in phrases) {
            assertEquals(
                "expected AskBackend for '$phrase'",
                RouteDecision.AskBackend(phrase),
                CommandRouter.route(phrase),
            )
        }
    }

    @Test
    fun shortTimerCommandWithoutDurationStillLocalError() {
        assertTrue(CommandRouter.route("タイマーかけて") is RouteDecision.LocalError)
        assertTrue(CommandRouter.route("タイマー") is RouteDecision.LocalError)
        assertTrue(CommandRouter.route("アラームかけて") is RouteDecision.LocalError)
    }

    @Test
    fun realTimerCommandsStillExecute() {
        assertEquals(
            RouteDecision.SetTimer(180, "3分タイマーを開始"),
            CommandRouter.route("3分タイマーかけて"),
        )
        assertEquals(
            RouteDecision.SetTimer(60, "1分タイマーを開始"),
            CommandRouter.route("タイマー1分"),
        )
    }
}

class UtteranceAccumulatorSegmentTest {
    @Test
    fun nextSegmentShortPhraseIsNotDroppedAsPrefix() {
        val acc = UtteranceAccumulator()
        acc.onPartial("タイマー開くのはいい")
        assertEquals("タイマー開くのはいい", acc.onFinal("タイマー開くのはいい"))
        // 次の区切りで短い発話が来ても前区切りの接頭辞として捨てない
        assertEquals("タイマー開くのはいい タイマー", acc.onPartial("タイマー"))
        assertEquals("タイマー開くのはいい タイマー", acc.currentText)
    }

    @Test
    fun segmentBoundaryCommitsPartial() {
        val acc = UtteranceAccumulator()
        acc.onPartial("音声が途中で")
        acc.beginNewSegment()
        assertEquals("音声が途中で 切れている", acc.onPartial("切れている"))
    }

    @Test
    fun partialRevisionReplacesInsteadOfDuplicating() {
        val acc = UtteranceAccumulator()
        acc.onPartial("タイマー開くのは")
        assertEquals("タイマー開くのはいい", acc.onPartial("タイマー開くのはいい"))
        assertEquals("タイマー開くのはいいけど", acc.onPartial("タイマー開くのはいいけど"))
    }
}
