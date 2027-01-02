package io.github.centervil.watchassistant.phone.backend

import io.github.centervil.watchassistant.core.ActionIntentParser
import io.github.centervil.watchassistant.core.BackendEndpoint
import io.github.centervil.watchassistant.core.ChatOutcome
import io.github.centervil.watchassistant.core.ChatOutcomeClassifier
import io.github.centervil.watchassistant.core.ClassifierAuditRecord
import io.github.centervil.watchassistant.core.CompanionProtocol
import io.github.centervil.watchassistant.core.ErrorCodes
import io.github.centervil.watchassistant.core.VersionReport
import io.github.centervil.watchassistant.core.VersionReportPolicy
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.net.URL

data class ChatCallResult(
    val outcome: ChatOutcome,
    val latencyMillis: Long,
)

sealed interface QueuePollResult {
    data class Pending(val source: String?) : QueuePollResult
    data class Answered(
        val reply: String,
        val source: String?,
        val alreadyAcked: Boolean,
    ) : QueuePollResult
    data class Failure(
        val errorCode: String,
        val message: String,
        val httpStatus: Int? = null,
    ) : QueuePollResult
}

sealed interface QueueAckResult {
    data class Success(val alreadyAcked: Boolean) : QueueAckResult
    data class Failure(val errorCode: String, val message: String) : QueueAckResult
}

class HttpBackendClient(
    private val baseUrl: String,
    private val apiToken: String,
) {
    fun postChat(source: String, text: String): ChatCallResult {
        val endpoint = BackendEndpoint.chatUrl(baseUrl)
        if (endpoint.isEmpty()) {
            return ChatCallResult(
                ChatOutcome.Failure(
                    errorCode = ErrorCodes.BAD_URL,
                    message = "バックエンドURLが未設定または不正です",
                    retryable = false,
                ),
                latencyMillis = 0L,
            )
        }
        val startedAt = System.nanoTime()
        fun elapsed(): Long = ((System.nanoTime() - startedAt) / 1_000_000L).coerceAtLeast(0L)
        var requestWritten = false
        var connection: HttpURLConnection? = null
        try {
            val body = JSONObject().apply {
                put("source", source)
                put("text", text)
            }.toString()
            connection = openConnection(endpoint, "POST", apiToken).apply {
                doOutput = true
            }
            requestWritten = true
            connection.outputStream.use { output ->
                output.write(body.toByteArray(Charsets.UTF_8))
            }
            val code = connection.responseCode
            val responseBody = readBody(connection, code)
            val parsed = parseJson(responseBody)
            val actionObj = if (code in 200..299) parsed?.optJSONObject("action") else null
            val rawActionType = actionObj?.let { optNullableString(it, "type") }
                ?: if (code in 200..299) optNullableString(parsed, "actionType") else null
            val hasAction = actionObj != null || rawActionType != null
            val actionDecision = if (hasAction) {
                ActionIntentParser.parse(
                    actionType = rawActionType,
                    seconds = optIntOrNull(actionObj, "seconds"),
                    hour = optIntOrNull(actionObj, "hour"),
                    minute = optIntOrNull(actionObj, "minute"),
                    stopwatchAction = actionObj?.let {
                        optNullableString(it, "command") ?: optNullableString(it, "action")
                    },
                )
            } else {
                null
            }
            val outcome = ChatOutcomeClassifier.classify(
                httpStatus = code,
                reply = if (code in 200..299) optNullableString(parsed, "reply") else null,
                dispatched = parsed?.optBoolean("dispatched", false) ?: false,
                queueId = optNullableString(parsed, "queue_id"),
                error = optNullableString(parsed, "error"),
                requestWritten = requestWritten,
                hasAction = hasAction,
                actionDecision = actionDecision,
                rawActionType = rawActionType,
            )
            return ChatCallResult(outcome, elapsed())
        } catch (_: SocketTimeoutException) {
            return ChatCallResult(
                ChatOutcomeClassifier.networkFailure(
                    ErrorCodes.TIMEOUT,
                    "バックエンドへの通信がタイムアウトしました",
                    requestWritten,
                ),
                elapsed(),
            )
        } catch (_: UnknownHostException) {
            return ChatCallResult(
                ChatOutcomeClassifier.networkFailure(
                    ErrorCodes.UNREACHABLE,
                    "バックエンドのホストを解決できませんでした",
                    requestWritten,
                ),
                elapsed(),
            )
        } catch (_: ConnectException) {
            return ChatCallResult(
                ChatOutcomeClassifier.networkFailure(
                    ErrorCodes.UNREACHABLE,
                    "バックエンドに接続できませんでした",
                    requestWritten,
                ),
                elapsed(),
            )
        } catch (_: IOException) {
            return ChatCallResult(
                ChatOutcomeClassifier.networkFailure(
                    ErrorCodes.NETWORK_ERROR,
                    "バックエンドとの通信でネットワークエラーが発生しました",
                    requestWritten,
                ),
                elapsed(),
            )
        } catch (t: Throwable) {
            return ChatCallResult(
                ChatOutcomeClassifier.networkFailure(
                    ErrorCodes.NETWORK_ERROR,
                    "通信処理でエラー: ${t.javaClass.simpleName}",
                    requestWritten,
                ),
                elapsed(),
            )
        } finally {
            connection?.disconnect()
        }
    }

    fun pollQueueItem(queueId: String): QueuePollResult {
        val endpoint = BackendEndpoint.queueItemUrl(baseUrl, queueId)
        if (endpoint.isEmpty()) {
            return QueuePollResult.Failure(ErrorCodes.BAD_URL, "バックエンドURLが未設定または不正です")
        }
        var connection: HttpURLConnection? = null
        try {
            connection = openConnection(endpoint, "GET", apiToken)
            val code = connection.responseCode
            val responseBody = readBody(connection, code)
            val parsed = parseJson(responseBody)
            if (code !in 200..299 || parsed == null) {
                return QueuePollResult.Failure(
                    ErrorCodes.HTTP_ERROR,
                    optNullableString(parsed, "error") ?: "バックエンドが HTTP $code を返しました",
                    httpStatus = code,
                )
            }
            val status = parsed.optString("status", "")
            val source = optNullableString(parsed, "source")
            return when (status) {
                "pending" -> QueuePollResult.Pending(source)
                "answered" -> {
                    val reply = optNullableString(parsed, "reply").orEmpty().trim()
                    if (reply.isEmpty()) {
                        QueuePollResult.Failure(ErrorCodes.BAD_RESPONSE, "返答本文が空です", httpStatus = code)
                    } else {
                        QueuePollResult.Answered(
                            reply = reply,
                            source = source,
                            alreadyAcked = parsed.optBoolean("acked", false),
                        )
                    }
                }
                else -> QueuePollResult.Failure(
                    ErrorCodes.BAD_RESPONSE,
                    "未知のキュー状態です",
                    httpStatus = code,
                )
            }
        } catch (_: SocketTimeoutException) {
            return QueuePollResult.Failure(ErrorCodes.TIMEOUT, "ポーリングがタイムアウトしました")
        } catch (_: UnknownHostException) {
            return QueuePollResult.Failure(ErrorCodes.UNREACHABLE, "バックエンドのホストを解決できませんでした")
        } catch (_: ConnectException) {
            return QueuePollResult.Failure(ErrorCodes.UNREACHABLE, "バックエンドに接続できませんでした")
        } catch (_: IOException) {
            return QueuePollResult.Failure(ErrorCodes.NETWORK_ERROR, "ポーリングで通信エラーが発生しました")
        } catch (t: Throwable) {
            return QueuePollResult.Failure(ErrorCodes.NETWORK_ERROR, "通信処理でエラー: ${t.javaClass.simpleName}")
        } finally {
            connection?.disconnect()
        }
    }

    fun ackQueue(queueId: String): QueueAckResult {
        val endpoint = BackendEndpoint.queueAckUrl(baseUrl)
        if (endpoint.isEmpty()) {
            return QueueAckResult.Failure(ErrorCodes.BAD_URL, "バックエンドURLが未設定または不正です")
        }
        var connection: HttpURLConnection? = null
        try {
            val body = JSONObject().apply { put("id", queueId) }.toString()
            connection = openConnection(endpoint, "POST", apiToken).apply {
                doOutput = true
            }
            connection.outputStream.use { output ->
                output.write(body.toByteArray(Charsets.UTF_8))
            }
            val code = connection.responseCode
            val responseBody = readBody(connection, code)
            val parsed = parseJson(responseBody)
            if (code in 200..299 && parsed != null && parsed.optBoolean("ok", false)) {
                return QueueAckResult.Success(parsed.optBoolean("already_acked", false))
            }
            return QueueAckResult.Failure(
                ErrorCodes.HTTP_ERROR,
                optNullableString(parsed, "error") ?: "ack が HTTP $code を返しました",
            )
        } catch (_: SocketTimeoutException) {
            return QueueAckResult.Failure(ErrorCodes.TIMEOUT, "ack がタイムアウトしました")
        } catch (_: IOException) {
            return QueueAckResult.Failure(ErrorCodes.NETWORK_ERROR, "ack で通信エラーが発生しました")
        } catch (t: Throwable) {
            return QueueAckResult.Failure(ErrorCodes.NETWORK_ERROR, "通信処理でエラー: ${t.javaClass.simpleName}")
        } finally {
            connection?.disconnect()
        }
    }

    /** Upload classifier audit records; true only on server acceptance. */
    fun postClassifierAudit(records: List<ClassifierAuditRecord>): Boolean {
        val endpoint = BackendEndpoint.classifierAuditUrl(baseUrl)
        if (endpoint.isEmpty() || records.isEmpty()) return false
        var connection: HttpURLConnection? = null
        return try {
            val arr = JSONArray()
            for (r in records) {
                arr.put(JSONObject().apply {
                    put("requestId", r.requestId); put("source", r.source)
                    put("text", r.text); put("classifierLabel", r.classifierLabel)
                    put("confidence", r.confidence)
                    put("executedAction", r.executedAction ?: JSONObject.NULL)
                    put("utteredAtEpochMs", r.utteredAtEpochMs)
                    put("followupWithin60s", r.followupWithin60s)
                })
            }
            val body = JSONObject().put("records", arr).toString()
            connection = openConnection(endpoint, "POST", apiToken).apply { doOutput = true }
            connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            val code = connection.responseCode
            val parsed = parseJson(readBody(connection, code))
            code in 200..299 && parsed?.optBoolean("ok", false) == true
        } catch (_: Throwable) {
            false
        } finally {
            connection?.disconnect()
        }
    }

    /** Report current device version as update-reach proof (#298). */
    fun postVersionReport(report: VersionReport): Boolean {
        val endpoint = BackendEndpoint.versionReportUrl(baseUrl)
        if (endpoint.isEmpty()) return false
        var connection: HttpURLConnection? = null
        return try {
            val body = VersionReportPolicy.toJson(report)
            connection = openConnection(endpoint, "POST", apiToken).apply { doOutput = true }
            connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            val code = connection.responseCode
            val parsed = parseJson(readBody(connection, code))
            code in 200..299 && parsed?.optBoolean("ok", false) == true
        } catch (_: Throwable) {
            false
        } finally {
            connection?.disconnect()
        }
    }

    private fun openConnection(endpoint: String, method: String, token: String): HttpURLConnection =
        (URL(endpoint).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = CompanionProtocol.HTTP_CONNECT_TIMEOUT_MILLIS
            readTimeout = CompanionProtocol.HTTP_READ_TIMEOUT_MILLIS
            setRequestProperty("Accept", "application/json")
            setRequestProperty("User-Agent", "watch-assistant-phone")
            if (token.isNotBlank()) {
                setRequestProperty("Authorization", "Bearer $token")
            }
            if (method == "POST") {
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
            }
        }

    private fun readBody(connection: HttpURLConnection, code: Int): String {
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        return stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
    }

    private fun parseJson(body: String): JSONObject? = try {
        if (body.isBlank()) null else JSONObject(body)
    } catch (_: Throwable) {
        null
    }

    private fun optIntOrNull(obj: JSONObject?, key: String): Int? {
        if (obj == null || !obj.has(key) || obj.isNull(key)) return null
        val value = obj.opt(key)
        return when (value) {
            is Number -> value.toInt()
            is String -> value.toIntOrNull()
            else -> null
        }
    }

    private fun optNullableString(obj: JSONObject?, key: String): String? {
        if (obj == null || !obj.has(key) || obj.isNull(key)) return null
        return obj.optString(key, "").takeIf { it.isNotEmpty() }
    }
}
