package com.athena.android

import android.os.Bundle
import android.util.Base64
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.text.NumberFormat
import java.util.Locale

private val Ink = Color(0xFF0B1020)
private val Panel = Color(0xFF151E32)
private val Muted = Color(0xFF9AA8BF)
private val Teal = Color(0xFF45D6B5)
private val Amber = Color(0xFFFFC66D)
private val Red = Color(0xFFFF8585)
private const val API_BASE = "https://project-athena-dashboard.onrender.com"

private data class ApiResult(val data: JSONObject?, val error: String? = null)
private data class AthenaData(
    val serviceHealth: ApiResult,
    val provider: ApiResult,
    val research: ApiResult,
    val fundamentals: ApiResult,
    val watchlist: ApiResult,
    val eodReview: ApiResult,
    val discovery: ApiResult,
    val watchlistSnapshot: ApiResult,
    val tradeFilter: ApiResult,
    val refreshedAt: String
)

private enum class AthenaModule(val title: String, val subtitle: String) {
    MARKET("Market overview", "Verified Upstox snapshot and private research ranks"),
    INSTRUMENTS("Instrument & ISIN audit", "Corpus coverage and reconciliation evidence"),
    CORPORATE("Corporate-action ledger", "Upstox Fundamentals evidence and coverage"),
    VALIDATION("Model validation", "Training gate, walk-forward and locked holdout"),
    PAPER("Paper portfolio", "Research-only risk gate and simulated positions")
}

private class AthenaApi {
    suspend fun get(path: String, password: String? = null): JSONObject = withContext(Dispatchers.IO) {
        val connection = (URL(API_BASE + path).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 60_000
            readTimeout = 60_000
            setRequestProperty("Accept", "application/json")
            setRequestProperty("Cache-Control", "no-cache")
            if (password != null) {
                val credentials = Base64.encodeToString("athena:$password".toByteArray(Charsets.UTF_8), Base64.NO_WRAP)
                setRequestProperty("Authorization", "Basic $credentials")
            }
        }
        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code == 401) throw IllegalStateException("Dashboard password was rejected (HTTP 401).")
            if (code == 503 && body.contains("ATHENA_DASHBOARD_PASSWORD")) {
                throw IllegalStateException("The Athena backend is missing its dashboard password configuration.")
            }
            if (code !in 200..299) {
                val detail = try { JSONObject(body).optString("error").takeIf { it.isNotBlank() } } catch (_: Exception) { null }
                throw IllegalStateException(detail ?: "Athena API returned HTTP $code for $path.")
            }
            JSONObject(body)
        } finally {
            connection.disconnect()
        }
    }

    suspend fun authenticate(password: String) {
        get("/api/mobile/session", password)
    }

    private suspend fun safe(path: String, password: String? = null): ApiResult = try {
        ApiResult(get(path, password))
    } catch (error: Exception) {
        ApiResult(null, error.message ?: "Request failed.")
    }

    suspend fun load(password: String): AthenaData = coroutineScope {
        val serviceHealth = async { safe("/health") }
        val provider = async { safe("/health/market-data") }
        val research = async { safe("/api/upstox/research-report", password) }
        val fundamentals = async { safe("/api/fundamental/research-report", password) }
        val watchlist = async { safe("/api/watchlist", password) }
        val eod = async { safe("/api/watchlist/eod-review/latest", password) }
        val discovery = async { safe("/api/live/free-research", password) }
        val snapshot = async { safe("/api/upstox/watchlist-snapshot", password) }
        val trade = async { safe("/api/trade-filter/snapshot", password) }
        AthenaData(
            serviceHealth.await(), provider.await(), research.await(), fundamentals.await(), watchlist.await(),
            eod.await(), discovery.await(), snapshot.await(), trade.await(),
            java.text.SimpleDateFormat("dd MMM yyyy, HH:mm:ss", Locale.getDefault()).format(java.util.Date())
        )
    }
}

@Composable
fun AthenaDashboardApp(onOpenLocalEngine: () -> Unit) {
    val api = remember { AthenaApi() }
    val scope = rememberCoroutineScope()
    var passwordInput by remember { mutableStateOf("") }
    var activePassword by remember { mutableStateOf<String?>(null) }
    var data by remember { mutableStateOf<AthenaData?>(null) }
    var selected by remember { mutableStateOf<AthenaModule?>(null) }
    var loading by remember { mutableStateOf(false) }
    var loginError by remember { mutableStateOf<String?>(null) }
    var refreshError by remember { mutableStateOf<String?>(null) }

    fun connect() {
        if (passwordInput.isBlank() || loading) return
        loading = true
        loginError = null
        scope.launch {
            try {
                api.authenticate(passwordInput)
                activePassword = passwordInput
                passwordInput = ""
                data = api.load(activePassword!!)
            } catch (error: Exception) {
                loginError = error.message ?: "Unable to connect to Athena."
                activePassword = null
            } finally {
                loading = false
            }
        }
    }

    fun refresh() {
        val secret = activePassword ?: return
        if (loading) return
        loading = true
        refreshError = null
        scope.launch {
            try { data = api.load(secret) }
            catch (error: Exception) { refreshError = error.message ?: "Refresh failed." }
            finally { loading = false }
        }
    }

    LaunchedEffect(activePassword) {
        val sessionPassword = activePassword
        if (sessionPassword != null) {
            while (true) {
                delay(60_000)
                if (activePassword == sessionPassword && !loading) {
                    loading = true
                    try { data = api.load(sessionPassword); refreshError = null }
                    catch (error: Exception) { refreshError = error.message ?: "Automatic refresh failed." }
                    finally { loading = false }
                }
            }
        }
    }

    BackHandler(enabled = selected != null) { selected = null }

    when {
        activePassword == null -> LoginScreen(
            password = passwordInput,
            onPasswordChange = { passwordInput = it; loginError = null },
            loading = loading,
            error = loginError,
            onConnect = { connect() },
            onOpenLocalEngine = onOpenLocalEngine
        )
        selected != null -> ModuleScreen(
            module = selected!!,
            data = data,
            onBack = { selected = null },
            onRefresh = { refresh() },
            loading = loading
        )
        else -> DashboardScreen(
            data = data,
            loading = loading,
            error = refreshError,
            onOpen = { selected = it },
            onRefresh = { refresh() },
            onLogout = { activePassword = null; data = null; selected = null },
            onOpenLocalEngine = onOpenLocalEngine
        )
    }
}

@Composable
private fun LoginScreen(
    password: String,
    onPasswordChange: (String) -> Unit,
    loading: Boolean,
    error: String?,
    onConnect: () -> Unit,
    onOpenLocalEngine: () -> Unit
) {
    Column(
        Modifier.fillMaxSize().background(Ink).verticalScroll(rememberScrollState()).padding(28.dp),
        verticalArrangement = Arrangement.Center
    ) {
        Text("ATHENA", fontSize = 34.sp, fontWeight = FontWeight.Black, color = Color.White)
        Text("ANDROID RESEARCH TERMINAL", color = Muted, fontSize = 11.sp, letterSpacing = 2.sp)
        Spacer(Modifier.height(28.dp))
        Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(20.dp)) {
            Column(Modifier.fillMaxWidth().padding(22.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Text("Connect to your Athena backend", fontSize = 21.sp, fontWeight = FontWeight.Bold)
                Text("Use the same dashboard password configured privately on the Athena Render service. The password is held in memory only while this app is open and is not saved in the APK or local storage.", color = Muted, fontSize = 13.sp, lineHeight = 19.sp)
                OutlinedTextField(
                    value = password,
                    onValueChange = onPasswordChange,
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("Athena dashboard password") },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password)
                )
                if (error != null) Text(error, color = Red, fontSize = 12.sp)
                TextButton(onClick = onOpenLocalEngine, modifier = Modifier.fillMaxWidth()) { Text("OPEN TABLET DATA ENGINE  ›", color = Teal, fontWeight = FontWeight.Bold) }
                Button(
                    onClick = onConnect,
                    enabled = password.isNotBlank() && !loading,
                    modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(containerColor = Teal, contentColor = Ink)
                ) {
                    if (loading) CircularProgressIndicator(color = Ink, strokeWidth = 2.dp, modifier = Modifier.height(18.dp))
                    else Text("CONNECT TO ATHENA", fontWeight = FontWeight.Bold)
                }
                Text("Secure HTTPS connection • Upstox-only data • No broker orders", color = Muted, fontSize = 11.sp)
            }
        }
    }
}

@Composable
private fun DashboardScreen(
    data: AthenaData?,
    loading: Boolean,
    error: String?,
    onOpen: (AthenaModule) -> Unit,
    onRefresh: () -> Unit,
    onLogout: () -> Unit,
    onOpenLocalEngine: () -> Unit
) {
    val corpus = data?.research?.data?.optJSONObject("marketData")
    val model = data?.research?.data?.optJSONObject("modelChallenger")
    val upstox = data?.provider?.data?.optJSONObject("providers")?.optJSONObject("upstox")
    val discoveryRows = data?.discovery?.data?.optJSONArray("rows")
    Column(Modifier.fillMaxSize().background(Ink).verticalScroll(rememberScrollState()).padding(20.dp), verticalArrangement = Arrangement.spacedBy(13.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Column {
                Text("ATHENA", fontSize = 27.sp, fontWeight = FontWeight.Black)
                Text("ANDROID RESEARCH TERMINAL", color = Muted, fontSize = 10.sp, letterSpacing = 2.sp)
            }
            Column(horizontalAlignment = Alignment.End) {
                Text("BACKEND", color = Teal, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = onLogout) { Text("LOG OUT", color = Muted, fontSize = 10.sp) }
            }
        }
        Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(18.dp)) {
            Column(Modifier.padding(17.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                Text("Private research workspace", color = Muted, fontSize = 12.sp)
                Text("Connected to Project Athena", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                Text("Backend refresh: ${data?.refreshedAt ?: "not yet refreshed"}", color = Muted, fontSize = 11.sp)
                if (loading) CircularProgressIndicator(color = Teal, strokeWidth = 2.dp, modifier = Modifier.height(20.dp))
                Button(onClick = onRefresh, enabled = !loading, colors = ButtonDefaults.buttonColors(containerColor = Teal, contentColor = Ink)) {
                    Text("REFRESH VERIFIED DATA", fontWeight = FontWeight.Bold)
                }
                if (error != null) Text(error, color = Red, fontSize = 12.sp)
            }
        }
        Text("SYSTEM STATUS", color = Muted, fontSize = 11.sp, letterSpacing = 1.8.sp, fontWeight = FontWeight.Bold)
        val serviceOk = data?.serviceHealth?.data?.optBoolean("ok", false) == true
        val providerStatus = data?.provider?.data?.optString("overallStatus", "UNKNOWN")?.uppercase() ?: "UNKNOWN"
        val providerError = data?.provider?.data?.optString("error")?.takeIf { it.isNotBlank() }
        val researchError = data?.research?.error ?: data?.research?.data?.optString("error")?.takeIf { it.isNotBlank() }
        StatusCard("Backend API", if (serviceOk) "ONLINE" else "UNAVAILABLE", if (serviceOk) "Render health check passed. Authenticated mobile session established." else data?.serviceHealth?.error ?: "Backend health check failed.", if (serviceOk) Teal else Red)
        StatusCard("Upstox corpus", providerStatus, providerError ?: "Stored candles: ${upstox?.optLong("candleRows", 0L) ?: 0L} • Corporate actions: ${upstox?.optLong("corporateActionRows", 0L) ?: 0L}", if (providerStatus == "CONNECTED") Teal else Amber)
        StatusCard("History coverage", corpus?.optString("ingestionStatus", "UNKNOWN") ?: if (researchError != null) "DATA UNAVAILABLE" else "UNKNOWN", if (corpus != null) "Matched ${corpus.optLong("matchedInstruments", 0L)} • Processed ${corpus.optLong("processedInstruments", 0L)} • Missing ${corpus.optLong("missingInstruments", 0L)}" else researchError ?: providerError ?: "Awaiting authenticated corpus report.", Amber)
        StatusCard("Prediction release gate", if (model?.optBoolean("releaseReady", false) == true) "RELEASE READY" else "BLOCKED / NOT RELEASED", "No probabilities or predicted returns are displayed unless the backend explicitly permits them.", if (model?.optBoolean("releaseReady", false) == true) Teal else Amber)
        Text("DAILY DISCOVERY", color = Muted, fontSize = 11.sp, letterSpacing = 1.8.sp, fontWeight = FontWeight.Bold)
        val count = discoveryRows?.length() ?: 0
        Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(16.dp)) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(if (count > 0) "$count research ranks received" else "No verified candidates returned", fontSize = 17.sp, fontWeight = FontWeight.Bold)
                Text("Only backend-provided Upstox small/mid-cap research ranks are shown. A rank is not a probability, confidence score or trade instruction.", color = Muted, fontSize = 12.sp, lineHeight = 18.sp)
                if (count > 0) {
                    for (i in 0 until minOf(count, 5)) {
                        val row = discoveryRows!!.optJSONObject(i) ?: continue
                        Text("${row.optInt("rank", i + 1)}. ${row.optString("symbol", "—")}  •  ${row.optString("marketCapClass", "class unavailable")}", color = Teal, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
                Text("PAPER / RESEARCH ONLY • NO LIVE ORDERS", color = Teal, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            }
        }
        Text("MODULES", color = Muted, fontSize = 11.sp, letterSpacing = 1.8.sp, fontWeight = FontWeight.Bold)
        AthenaModule.values().forEach { module -> ModuleRow(module.title, module.subtitle) { onOpen(module) } }
        Spacer(Modifier.height(6.dp))
        Text("Data remains private to this account. Last successful screen refresh: ${data?.refreshedAt ?: "—"}", color = Muted, fontSize = 10.sp)
        Text("ATHENA ANDROID • VERSION 0.3.5", color = Muted, fontSize = 10.sp, letterSpacing = 1.2.sp)
    }
}

@Composable
private fun ModuleScreen(module: AthenaModule, data: AthenaData?, onBack: () -> Unit, onRefresh: () -> Unit, loading: Boolean) {
    val research = data?.research?.data
    val marketData = research?.optJSONObject("marketData")
    val challenger = research?.optJSONObject("modelChallenger")
    val provider = data?.provider?.data
    val upstox = provider?.optJSONObject("providers")?.optJSONObject("upstox")
    val snapshot = data?.watchlistSnapshot?.data
    val discovery = data?.discovery?.data
    val trade = data?.tradeFilter?.data
    val fundamentals = data?.fundamentals?.data
    Column(Modifier.fillMaxSize().background(Ink).verticalScroll(rememberScrollState()).padding(20.dp), verticalArrangement = Arrangement.spacedBy(13.dp)) {
        TextButton(onClick = onBack) { Text("‹  ALL MODULES", color = Teal, fontWeight = FontWeight.Bold) }
        Text("ATHENA  /  MODULE", color = Muted, fontSize = 10.sp, letterSpacing = 1.8.sp)
        Text(module.title, fontSize = 26.sp, fontWeight = FontWeight.Bold)
        Text("LIVE BACKEND DATA • ${data?.refreshedAt ?: "NOT LOADED"}", color = Teal, fontSize = 10.sp, fontWeight = FontWeight.Bold)
        Button(onClick = onRefresh, enabled = !loading, colors = ButtonDefaults.buttonColors(containerColor = Teal, contentColor = Ink)) {
            Text(if (loading) "REFRESHING…" else "REFRESH MODULE DATA", fontWeight = FontWeight.Bold)
        }
        when (module) {
            AthenaModule.MARKET -> {
                val rows = discovery?.optJSONArray("rows")
                val stocks = snapshot?.optJSONArray("stocks")
                val snapshotStatus = snapshot?.optString("status")?.takeIf { it.isNotBlank() }
                    ?: data?.watchlistSnapshot?.error ?: "unavailable"
                val snapshotSource = snapshot?.optString("source")?.takeIf { it.isNotBlank() }
                    ?: "Upstox Full Market Quotes V3"
                val snapshotTime = snapshot?.optString("receivedAt")?.takeIf { it.isNotBlank() }
                    ?: snapshot?.optString("capturedAt")?.takeIf { it.isNotBlank() } ?: "—"
                DataCard("Upstox quote snapshot", "Status: $snapshotStatus")
                DataCard("Source and timestamp", "$snapshotSource • $snapshotTime")
                DataCard("Coverage", "Saved instruments: ${snapshot?.optInt("candidateCount", 0) ?: 0} • Quotes received: ${snapshot?.optInt("quotesReceived", 0) ?: 0}")
                Text("TOP PRIVATE RESEARCH RANKS", color = Muted, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                if (rows == null || rows.length() == 0) DataCard("No research ranks", discovery?.optString("status", data?.discovery?.error ?: "No report available") ?: "No report available")
                else for (i in 0 until minOf(rows.length(), 5)) {
                    val row = rows.optJSONObject(i) ?: continue
                    DataCard("${row.optInt("rank", i + 1)} • ${row.optString("symbol", "—")}", "Class: ${row.optString("marketCapClass", "—")} • Rank score: ${row.opt("consensusScore") ?: "not supplied"} • LTP: ${money(row.opt("ltp"))} • Change: ${percent(row.opt("changePct"))} • Quote fresh: ${row.optBoolean("quoteFresh", false)}")
                }
                if (stocks != null && stocks.length() > 0) {
                    Text("WATCHLIST QUOTES", color = Muted, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                    for (i in 0 until minOf(stocks.length(), 20)) {
                        val row = stocks.optJSONObject(i) ?: continue
                        DataCard(row.optString("symbol", "—"), "LTP: ${money(row.opt("ltp"))} • Change: ${percent(row.opt("changePct"))} • Status: ${row.optString("status", "—")}")
                    }
                }
                DataCard("Data limitation", "Only the saved watchlist and the private Upstox research report are queried. Missing, stale or unavailable quotes remain blank; no market-wide coverage is implied.")
            }
            AthenaModule.INSTRUMENTS -> {
                DataCard("Corpus status", upstox?.optString("corpusStatus", "unknown") ?: "No provider health returned")
                DataCard("Universe coverage", "Universe: ${upstox?.optLong("universeInstruments", 0L) ?: 0L} • Matched: ${upstox?.optLong("matchedInstruments", 0L) ?: 0L} • Processed: ${upstox?.optLong("processedInstruments", 0L) ?: 0L} • Missing: ${upstox?.optLong("missingInstruments", 0L) ?: 0L}")
                DataCard("Stored history", "Instruments with history: ${upstox?.optLong("instrumentsWithHistory", 0L) ?: 0L} • Without history: ${upstox?.optLong("instrumentsWithoutHistory", 0L) ?: 0L} • Candle rows: ${upstox?.optLong("candleRows", 0L) ?: 0L}")
                DataCard("History dates", "First session: ${upstox?.optString("firstSession", "—") ?: "—"} • Latest session: ${upstox?.optString("latestSession", "—") ?: "—"}")
                DataCard("Master metadata", "Instrument master source and ISIN mapping are provided by the backend. The app does not infer or repair unresolved identities.")
                if (data?.provider?.error != null || data?.provider?.data?.optString("error")?.isNotBlank() == true) DataCard("Provider health error", data?.provider?.error ?: data?.provider?.data?.optString("error", "Provider health degraded").orEmpty())
                if (data?.research?.error != null) DataCard("Research report error", data.research.error)
            }
            AthenaModule.CORPORATE -> {
                DataCard("Stored corporate-action rows", "${upstox?.optLong("corporateActionRows", 0L) ?: 0L}")
                DataCard("Instruments with events", "${upstox?.optLong("corporateActionInstrumentCount", 0L) ?: 0L}")
                DataCard("Effective-date coverage", "First: ${upstox?.optString("firstCorporateActionDate", "—") ?: "—"} • Latest: ${upstox?.optString("latestCorporateActionDate", "—") ?: "—"}")
                DataCard("Fundamental report", "Status: ${fundamentals?.optString("status", data?.fundamentals?.error ?: "unavailable") ?: "unavailable"} • Stored: ${fundamentals?.optJSONObject("report")?.optString("storedAt", "—") ?: "—"}")
                if (data?.provider?.data?.optString("error")?.isNotBlank() == true) DataCard("Database status", data?.provider?.data?.optString("error").orEmpty())
                if (data?.fundamentals?.error != null) DataCard("Fundamental API error", data.fundamentals.error)
                DataCard("Evidence caveat", "Upstox Fundamentals event rows are not automatically proof of complete historical coverage or adjustment semantics. Raw candles remain unadjusted; do not infer that an empty result proves no corporate action.")
                val report = fundamentals?.optJSONObject("report")
                if (report != null) DataCard("Report fields", compactJson(report))
            }
            AthenaModule.VALIDATION -> {
                DataCard("Model status", challenger?.optString("status", "not_started") ?: "No model report returned")
                DataCard("Release gate", "Training started: ${challenger?.optBoolean("trainingStarted", false) ?: false} • Release ready: ${challenger?.optBoolean("releaseReady", false) ?: false} • Probabilities allowed: ${challenger?.optBoolean("probabilitiesAllowed", false) ?: false} • Predicted returns allowed: ${challenger?.optBoolean("predictedReturnsAllowed", false) ?: false}")
                DataCard("Training rows", challenger?.opt("trainingRows")?.toString() ?: "Not supplied")
                DataCard("Walk-forward", compactJson(challenger?.optJSONObject("walkForward")))
                DataCard("Universe coverage", compactJson(challenger?.optJSONObject("universeCoverage")))
                if (data?.research?.error != null) DataCard("Backend report unavailable", data?.research?.error.orEmpty())
                DataCard("Validation evidence", "Only backend-reported chronological walk-forward and locked-holdout results are displayed. No local metric is estimated or fabricated.")
            }
            AthenaModule.PAPER -> {
                DataCard("Trade filter", "Status: ${trade?.optString("status", data?.tradeFilter?.error ?: "unavailable") ?: "unavailable"} • Mode: ${trade?.optString("mode", "—") ?: "—"}")
                DataCard("Admission counts", "Conditional paper eligible: ${trade?.optInt("conditionalPaperEligible", 0) ?: 0} • Research only: ${trade?.optInt("researchOnly", 0) ?: 0} • Untradeable: ${trade?.optInt("untradeable", 0) ?: 0}")
                DataCard("Open positions", "No paper-position endpoint is currently exposed by the backend. The app will not invent holdings or P&L.")
                if (data?.tradeFilter?.error != null) DataCard("Trade-filter API error", data?.tradeFilter?.error.orEmpty())
                DataCard("Safety", "Research and paper mode only. This app has no broker order-placement capability. Trade admission remains fail-closed unless backend gates explicitly permit it.")
                val limits = trade?.optJSONArray("dataLimitations")
                if (limits != null) DataCard("Backend limitations", arrayText(limits))
            }
        }
        TextButton(onClick = onBack) { Text("‹  BACK TO ATHENA", color = Teal, fontWeight = FontWeight.Bold) }
        Text("ATHENA ANDROID • VERSION 0.3.5", color = Muted, fontSize = 10.sp, letterSpacing = 1.2.sp)
    }
}

@Composable
private fun StatusCard(title: String, status: String, detail: String, accent: Color) {
    Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(15.dp)) {
        Column(Modifier.fillMaxWidth().padding(15.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text(title, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                Text(status, color = accent, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            }
            Text(detail, color = Muted, fontSize = 12.sp, lineHeight = 17.sp)
        }
    }
}

@Composable
private fun ModuleRow(title: String, subtitle: String, onClick: () -> Unit) {
    Card(onClick = onClick, modifier = Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(13.dp)) {
        Row(Modifier.fillMaxWidth().padding(15.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                Text(title, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                Text(subtitle, fontSize = 11.sp, color = Muted)
            }
            Text("›", color = Teal, fontSize = 24.sp)
        }
    }
}

@Composable
private fun DataCard(title: String, detail: String) {
    Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(14.dp)) {
        Column(Modifier.fillMaxWidth().padding(15.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(title, color = Teal, fontSize = 13.sp, fontWeight = FontWeight.Bold)
            Text(detail, color = Muted, fontSize = 12.sp, lineHeight = 18.sp)
        }
    }
}

private fun money(value: Any?): String {
    val number = (value as? Number)?.toDouble() ?: return "—"
    return "₹" + String.format(Locale.US, "%,.2f", number)
}

private fun percent(value: Any?): String {
    val number = (value as? Number)?.toDouble() ?: return "—"
    return String.format(Locale.US, "%+.2f%%", number)
}

private fun compactJson(value: JSONObject?): String {
    if (value == null || value.length() == 0) return "Not supplied by backend."
    val parts = mutableListOf<String>()
    val keys = value.keys()
    while (keys.hasNext() && parts.size < 12) {
        val key = keys.next()
        val item = value.opt(key)
        when (item) {
            is JSONArray -> parts.add("$key: list(${item.length()})")
            is JSONObject -> parts.add("$key: object(${item.length()})")
            else -> parts.add("$key: $item")
        }
    }
    return parts.joinToString("\n")
}

private fun arrayText(value: JSONArray): String =
    (0 until minOf(value.length(), 8)).joinToString("\n") { "• ${value.optString(it)}" }
