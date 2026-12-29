package io.github.centervil.watchassistant.phone.backend

import io.github.centervil.watchassistant.core.BackendClient
import io.github.centervil.watchassistant.core.BackendEndpoint
import io.github.centervil.watchassistant.core.BackendResult
import io.github.centervil.watchassistant.core.ErrorCodes
import org.json.JSONObject
import java.io.IOException
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.net.URL

class HttpBackendClient(
    private val baseUrl: String,
    private val apiToken: String,
) : BackendClient {
    override fun postText(requestId: String, text: String): BackendResult {
        val endpoint = BackendEndpoint.requestUrl(baseUrl)
        if (endpoint.isEmpty()) {
            return BackendResult(
                ok = false,
                text = null,
                error = "バックエンドURLが未設定または不正です",
                errorCode = ErrorCodes.BAD_URL,
                latencyMillis = 0L,
                serverTime = null,
            )
        }
        val startedAt = System.nanoTime()
        fun elapsed(): Long = ((System.nanoTime() - startedAt) / 1_000_000L).coerceAtLeast(0L)
        var connection: HttpURLConnection? = null
        try {
            val body = JSONObject().apply {
                put("id", requestId)
                put("text", text)
                put("clientSentAt", System.currentTimeMillis())
            }.toString()
            connection = (URL(endpoint).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = CONNECT_TIMEOUT_MILLIS
                readTimeout = READ_TIMEOUT_MILLIS
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
                setRequestProperty("Accept", "application/json")
                setRequestProperty("User-Agent", "watch-assistant-phone")
                if (apiToken.isNotBlank()) {
                    setRequestProperty("Authorization", "Bearer $apiToken")
                }
            }
            connection.outputStream.use { output ->
                output.write(body.toByteArray(Charsets.UTF_8))
            }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val responseBody = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            val parsed = try {
                if (responseBody.isBlank()) null else JSONObject(responseBody)
            } catch (_: Throwable) {
                null
            }
            val latency = elapsed()
            if (code in 200..299) {
                if (parsed == null) {
                    return BackendResult(
                        ok = false,
                        text = null,
                        error = "バックエンドの応答を解析できませんでした",
                        errorCode = ErrorCodes.BAD_RESPONSE,
                        latencyMillis = latency,
                        serverTime = null,
                    )
                }
                val ok = parsed.optBoolean("ok", false)
                val replyText = optNullableString(parsed, "text")
                val serverTime = optNullableString(parsed, "serverTime")
                if (ok && !replyText.isNullOrBlank()) {
                    return BackendResult(
                        ok = true,
                        text = replyText,
                        error = null,
                        errorCode = null,
                        latencyMillis = latency,
                        serverTime = serverTime,
                    )
                }
                return BackendResult(
                    ok = false,
                    text = null,
                    error = optNullableString(parsed, "error")
                        ?: "バックエンドが成功以外を返しました",
                    errorCode = optNullableString(parsed, "errorCode") ?: ErrorCodes.BAD_RESPONSE,
                    latencyMillis = latency,
                    serverTime = serverTime,
                )
            }
            val errorMessage = parsed?.let { optNullableString(it, "error") }
                ?: "バックエンドが HTTP $code を返しました"
            val errorCode = parsed?.let { optNullableString(it, "errorCode") }
                ?: ErrorCodes.HTTP_ERROR
            return BackendResult(
                ok = false,
                text = null,
                error = errorMessage,
                errorCode = errorCode,
                latencyMillis = latency,
                serverTime = parsed?.let { optNullableString(it, "serverTime") },
            )
        } catch (_: SocketTimeoutException) {
            return BackendResult(
                ok = false,
                text = null,
                error = "バックエンドへの接続がタイムアウトしました",
                errorCode = ErrorCodes.TIMEOUT,
                latencyMillis = elapsed(),
                serverTime = null,
            )
        } catch (_: UnknownHostException) {
            return BackendResult(
                ok = false,
                text = null,
                error = "バックエンドのホストを解決できませんでした",
                errorCode = ErrorCodes.UNREACHABLE,
                latencyMillis = elapsed(),
                serverTime = null,
            )
        } catch (_: ConnectException) {
            return BackendResult(
                ok = false,
                text = null,
                error = "バックエンドに接続できませんでした",
                errorCode = ErrorCodes.UNREACHABLE,
                latencyMillis = elapsed(),
                serverTime = null,
            )
        } catch (_: IOException) {
            return BackendResult(
                ok = false,
                text = null,
                error = "バックエンドとの通信でネットワークエラーが発生しました",
                errorCode = ErrorCodes.NETWORK_ERROR,
                latencyMillis = elapsed(),
                serverTime = null,
            )
        } catch (t: Throwable) {
            return BackendResult(
                ok = false,
                text = null,
                error = "通信処理でエラー: ${t.javaClass.simpleName}",
                errorCode = ErrorCodes.NETWORK_ERROR,
                latencyMillis = elapsed(),
                serverTime = null,
            )
        } finally {
            connection?.disconnect()
        }
    }

    private fun optNullableString(obj: JSONObject, key: String): String? {
        if (!obj.has(key) || obj.isNull(key)) return null
        return obj.optString(key, "").takeIf { it.isNotEmpty() }
    }

    companion object {
        private const val CONNECT_TIMEOUT_MILLIS = 4000
        private const val READ_TIMEOUT_MILLIS = 8000
    }
}
