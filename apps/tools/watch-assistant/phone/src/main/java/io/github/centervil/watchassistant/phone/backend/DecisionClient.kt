package io.github.centervil.watchassistant.phone.backend

import io.github.centervil.watchassistant.core.BackendEndpoint
import io.github.centervil.watchassistant.core.DecisionResponse
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class DecisionCallResult(
    /** HTTP status, or 0 when no response was received (network failure). */
    val responseCode: Int,
    val response: DecisionResponse?,
    val latencyMillis: Long,
)

/**
 * Client for the decision service (apps/infra/decision-service):
 * POST {base}/v1/decide with a per-caller Bearer token.
 * The token and utterance text are never logged here.
 */
class DecisionClient(
    private val baseUrl: String,
    private val token: String,
) {
    fun decide(text: String): DecisionCallResult {
        val base = BackendEndpoint.normalizeBaseUrl(baseUrl)
            ?: return DecisionCallResult(0, null, 0L)
        val startedAt = System.nanoTime()
        fun elapsed(): Long = ((System.nanoTime() - startedAt) / 1_000_000L).coerceAtLeast(0L)
        var connection: HttpURLConnection? = null
        return try {
            val body = JSONObject().apply {
                put("profile", "voice_action")
                put("text", text.take(500))
            }.toString()
            connection = (URL("$base/v1/decide").openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = CONNECT_TIMEOUT_MILLIS
                readTimeout = READ_TIMEOUT_MILLIS
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
                if (token.isNotBlank()) {
                    setRequestProperty("Authorization", "Bearer $token")
                }
            }
            connection.outputStream.use { output ->
                output.write(body.toByteArray(Charsets.UTF_8))
            }
            val code = connection.responseCode
            val responseBody = try {
                val stream = if (code in 200..299) connection.inputStream else connection.errorStream
                stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            } catch (_: Throwable) {
                ""
            }
            val parsed = if (code == 200) parseResponse(responseBody) else null
            DecisionCallResult(code, parsed, elapsed())
        } catch (_: Throwable) {
            DecisionCallResult(0, null, elapsed())
        } finally {
            connection?.disconnect()
        }
    }

    private fun parseResponse(body: String): DecisionResponse? = try {
        val obj = JSONObject(body)
        val choice = obj.optString("choice", "")
        if (choice.isBlank()) {
            null
        } else {
            DecisionResponse(
                profile = obj.optString("profile", "voice_action"),
                choice = choice,
                confidence = obj.optDouble("confidence", 0.0),
                elapsedMs = obj.optLong("elapsed_ms", 0L),
            )
        }
    } catch (_: Throwable) {
        null
    }

    companion object {
        // Tailnet may still be coming up; keep attempts short so the queue
        // retry cadence, not one long hang, drives progress to the deadline.
        const val CONNECT_TIMEOUT_MILLIS = 3_000
        const val READ_TIMEOUT_MILLIS = 5_000
    }
}
