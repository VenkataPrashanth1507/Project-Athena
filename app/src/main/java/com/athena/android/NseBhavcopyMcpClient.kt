package com.athena.android

import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.time.LocalDate
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

data class NseMcpSnapshot(
    val connected: Boolean,
    val server: String,
    val tools: List<String>,
    val breadth: String?,
    val note: String
)

/**
 * Read-only client for NSE's official Streamable HTTP Bhavcopy MCP.
 * NSE MCP data is informational only: it is deliberately never written
 * into Athena's model-training or Upstox corpus tables.
 */
class NseBhavcopyMcpClient {
    private val endpoint = "https://mcp.nseindia.in/bhavcopy/cm/mcp"
    private var sessionId: String? = null
    private var requestId = 0

    private data class HttpResult(val code: Int, val body: String, val session: String?)

    private fun post(payload: JSONObject, protocolHeader: Boolean = true): HttpResult {
        val conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 20_000
            readTimeout = 35_000
            doOutput = true
            setRequestProperty("Content-Type", "application/json")
            setRequestProperty("Accept", "application/json, text/event-stream")
            if (protocolHeader) setRequestProperty("MCP-Protocol-Version", "2025-03-26")
            sessionId?.let { setRequestProperty("Mcp-Session-Id", it) }
        }
        try {
            conn.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val raw = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            val sid = conn.getHeaderField("Mcp-Session-Id")
            if (!sid.isNullOrBlank()) sessionId = sid
            val body = if (raw.contains("data:")) {
                raw.lineSequence().filter { it.startsWith("data:") }
                    .joinToString("\n") { it.removePrefix("data:").trim() }
            } else raw
            return HttpResult(code, body, sid)
        } finally {
            conn.disconnect()
        }
    }

    private fun rpc(method: String, params: JSONObject = JSONObject()): JSONObject {
        val id = ++requestId
        val payload = JSONObject().put("jsonrpc", "2.0").put("id", id)
            .put("method", method).put("params", params)
        val response = post(payload)
        if (response.code !in 200..299) {
            throw IllegalStateException("NSE MCP HTTP ${response.code}: ${response.body.take(220)}")
        }
        val json = try { JSONObject(response.body) } catch (_: Exception) {
            throw IllegalStateException("NSE MCP returned an unreadable response.")
        }
        if (json.has("error")) {
            val error = json.optJSONObject("error")
            throw IllegalStateException(error?.optString("message") ?: "NSE MCP request failed.")
        }
        return json.optJSONObject("result") ?: JSONObject()
    }

    private fun notifyInitialized() {
        val payload = JSONObject().put("jsonrpc", "2.0")
            .put("method", "notifications/initialized").put("params", JSONObject())
        val response = post(payload)
        if (response.code !in 200..299) {
            throw IllegalStateException("NSE MCP initialization notification failed (HTTP ${response.code}).")
        }
    }

    suspend fun connectAndRead(): NseMcpSnapshot = withContext(Dispatchers.IO) {
        sessionId = null
        requestId = 0
        val init = rpc("initialize", JSONObject()
            .put("protocolVersion", "2025-03-26")
            .put("capabilities", JSONObject())
            .put("clientInfo", JSONObject().put("name", "Athena Tablet").put("version", "0.3.3")))
        val negotiated = init.optString("protocolVersion", "unknown")
        notifyInitialized()
        val toolsResult = rpc("tools/list")
        val toolsArray = toolsResult.optJSONArray("tools") ?: JSONArray()
        val names = (0 until toolsArray.length()).mapNotNull { i ->
            toolsArray.optJSONObject(i)?.optString("name")?.takeIf { it.isNotBlank() }
        }
        val breadthTool = (0 until toolsArray.length()).mapNotNull { i -> toolsArray.optJSONObject(i) }
            .firstOrNull { it.optString("name") == "get_market_breadth" }
        var breadthText: String? = null
        var note = "Connected. ${names.size} tools discovered. Negotiated MCP ${negotiated}."
        if (breadthTool != null) {
            val schema = breadthTool.optJSONObject("inputSchema") ?: JSONObject()
            val properties = schema.optJSONObject("properties") ?: JSONObject()
            val required = schema.optJSONArray("required") ?: JSONArray()
            val args = JSONObject()
            var supported = true
            for (i in 0 until required.length()) {
                val key = required.optString(i)
                if (key.contains("date", true)) args.put(key, LocalDate.now().toString())
                else if (properties.optJSONObject(key)?.optJSONArray("enum")?.length() == 1) {
                    args.put(key, properties.getJSONObject(key).getJSONArray("enum").get(0))
                } else supported = false
            }
            if (supported) {
                try {
                    val result = rpc("tools/call", JSONObject().put("name", "get_market_breadth").put("arguments", args))
                    val content = result.optJSONArray("content") ?: JSONArray()
                    val parts = (0 until content.length()).mapNotNull { i ->
                        content.optJSONObject(i)?.optString("text")?.takeIf { it.isNotBlank() }
                    }
                    breadthText = parts.joinToString("\n").take(2600).ifBlank { result.toString().take(2600) }
                    note = "Connected. ${names.size} tools discovered. Market breadth request returned. Data is display-only."
                } catch (e: Exception) {
                    note = "MCP connected; tool discovery succeeded. Breadth query not run: ${e.message ?: "request error"}"
                }
            } else {
                note = "Connected. ${names.size} tools discovered. Breadth tool requires additional inputs; no guesswork applied."
            }
        }
        NseMcpSnapshot(true, endpoint, names, breadthText, note)
    }
}
