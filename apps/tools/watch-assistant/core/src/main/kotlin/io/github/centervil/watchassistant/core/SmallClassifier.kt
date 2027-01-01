package io.github.centervil.watchassistant.core

import kotlin.math.exp

class SmallClassifier {
    companion object {
        const val THRESHOLD = 0.80

        private val classes = listOf(
            "timer", "alarm", "stopwatch", "time", "date", "battery", "flashlight", "other"
        )

        private val keywords = mapOf(
            "timer" to listOf("分", "秒", "時間", "タイマー", "測って", "計って", "鳴らして"),
            "alarm" to listOf("時", "分に", "アラーム", "起こして", "めざまし", "目覚まし"),
            "stopwatch" to listOf("ストップウォッチ", "タイム", "計測", "ラップ", "リセット"),
            "time" to listOf("今何時", "時刻", "時間"),
            "date" to listOf("今日", "何日", "何曜日", "日付"),
            "battery" to listOf("電池", "バッテリー", "充電", "残量"),
            "flashlight" to listOf("ライト", "懐中電灯", "白くして"),
        )

        fun classify(text: String): Pair<String, Double> {
            val normalized = JapaneseTimeParser.normalize(text)
            val compact = normalized.replace(Regex("[\\s、。,.!！?？]+"), "")

            val scores = mutableMapOf<String, Double>()
            for (c in classes) {
                scores[c] = 0.0
            }

            for ((cls, words) in keywords) {
                var matchCount = 0
                for (w in words) {
                    if (compact.contains(w)) {
                        matchCount++
                    }
                }
                if (matchCount > 0) {
                    scores[cls] = (scores[cls] ?: 0.0) + matchCount * 5.0
                }
            }

            val maxScore = scores.values.maxOrNull() ?: 0.0
            val expMap = scores.mapValues { entry -> exp(entry.value - maxScore) }
            val sumExp = expMap.values.sum()
            val probMap = expMap.mapValues { entry -> entry.value / sumExp }

            var bestKey = "other"
            var bestVal = 0.0
            for ((k, v) in probMap) {
                if (v > bestVal) {
                    bestVal = v
                    bestKey = k
                }
            }

            return if (bestVal >= THRESHOLD) {
                bestKey to bestVal
            } else {
                "other" to bestVal
            }
        }
    }
}
