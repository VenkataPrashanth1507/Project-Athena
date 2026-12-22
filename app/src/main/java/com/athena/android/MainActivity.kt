package com.athena.android

import android.os.Bundle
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
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val Ink = Color(0xFF0B1020)
private val Panel = Color(0xFF151E32)
private val Muted = Color(0xFF9AA8BF)
private val Teal = Color(0xFF45D6B5)
private val Amber = Color(0xFFFFC66D)

private data class AthenaModule(
    val title: String,
    val subtitle: String,
    val status: String,
    val summary: String,
    val sections: List<Pair<String, String>>
)

private val modules = listOf(
    AthenaModule(
        title = "Market overview",
        subtitle = "Waiting for verified market snapshot",
        status = "AWAITING DATA",
        summary = "This screen will show the latest verified NSE-listed market snapshot sourced through the configured Upstox connection. No prices are displayed until a snapshot has been received and checked.",
        sections = listOf(
            "Data required" to "A timestamped Upstox market snapshot, instrument identifiers, and source metadata.",
            "Displayed after sync" to "Verified index and watch-universe context, market breadth where supported, and the snapshot timestamp.",
            "Current limitation" to "The Android app does not yet connect to the Athena backend. No live or delayed prices are available in this build."
        )
    ),
    AthenaModule(
        title = "Instrument & ISIN audit",
        subtitle = "Upstox instrument master required",
        status = "NOT IMPORTED",
        summary = "The audit will reconcile the Upstox instrument master against Athena's research universe before any symbol is eligible for analysis.",
        sections = listOf(
            "Data required" to "The authorized Upstox instrument master and its source date/version.",
            "Audit checks" to "Instrument-token uniqueness, symbol and exchange mapping, ISIN coverage where supplied, duplicates, and unresolved records.",
            "Current limitation" to "No instrument file has been imported into this app. Unresolved mappings must remain visible rather than being guessed."
        )
    ),
    AthenaModule(
        title = "Corporate-action ledger",
        subtitle = "Upstox Fundamentals evidence required",
        status = "AWAITING EVIDENCE",
        summary = "Corporate actions must be supported by source evidence before historical prices or model features can be adjusted.",
        sections = listOf(
            "Data required" to "Authorized Upstox Fundamentals corporate-action records and their retrieval metadata.",
            "Ledger fields" to "Instrument identity, action type, announcement and effective dates when available, source evidence, and processing state.",
            "Current limitation" to "No corporate-action evidence is loaded in this APK. Missing evidence will not be treated as confirmation that no action occurred."
        )
    ),
    AthenaModule(
        title = "Model validation",
        subtitle = "Chronological walk-forward + locked holdout",
        status = "BLOCKED",
        summary = "Model training and predictions remain disabled until the required historical data and validation gates pass.",
        sections = listOf(
            "Validation design" to "Chronological walk-forward evaluation plus a separate locked holdout that is not used for tuning.",
            "Required reporting" to "Coverage, sample sizes, benchmark comparisons, calibration, and performance metrics calculated from the actual validation outputs.",
            "Current limitation" to "No validated model results are available in this app. No accuracy, return, or confidence figures are being invented."
        )
    ),
    AthenaModule(
        title = "Paper portfolio",
        subtitle = "No trades are sent by this app",
        status = "EMPTY",
        summary = "This module is reserved for simulated research positions. It cannot place orders with a broker.",
        sections = listOf(
            "Operating mode" to "Paper and research only. No live order placement is implemented.",
            "Future records" to "A paper position should retain its research rationale, timestamp, entry reference, risk plan, exit, and realized or unrealized result.",
            "Current limitation" to "No paper positions have been imported or created in this build."
        )
    )
)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(
                primary = Teal,
                secondary = Amber,
                background = Ink,
                surface = Panel,
                onBackground = Color.White,
                onSurface = Color.White
            )) {
                Surface(modifier = Modifier.fillMaxSize(), color = Ink) {
                    AthenaApp()
                }
            }
        }
    }
}

@Composable
private fun AthenaApp() {
    var selectedModule by remember { mutableStateOf<AthenaModule?>(null) }

    BackHandler(enabled = selectedModule != null) {
        selectedModule = null
    }

    if (selectedModule == null) {
        AthenaHome(onOpenModule = { selectedModule = it })
    } else {
        ModuleDetailScreen(
            module = selectedModule!!,
            onBack = { selectedModule = null }
        )
    }
}

@Composable
private fun AthenaHome(onOpenModule: (AthenaModule) -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Ink)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column {
                Text("ATHENA", fontSize = 27.sp, fontWeight = FontWeight.Black, color = Color.White)
                Text("ANDROID RESEARCH TERMINAL", fontSize = 10.sp, letterSpacing = 2.sp, color = Muted)
            }
            Text("LOCAL", color = Teal, fontSize = 12.sp, fontWeight = FontWeight.Bold)
        }

        Card(
            colors = CardDefaults.cardColors(containerColor = Panel),
            shape = RoundedCornerShape(20.dp)
        ) {
            Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Research workspace", color = Muted, fontSize = 13.sp)
                Text("Your market research, on this device.", fontSize = 21.sp, fontWeight = FontWeight.Bold)
                Text(
                    "Offline-first foundation installed. No market feed or prediction is claimed until verified data is connected.",
                    color = Muted,
                    fontSize = 13.sp,
                    lineHeight = 19.sp
                )
            }
        }

        Text("SYSTEM STATUS", color = Muted, fontSize = 11.sp, letterSpacing = 1.8.sp, fontWeight = FontWeight.Bold)
        StatusCard("Local workspace", "READY", "App launched successfully on Android.", Teal)
        StatusCard("Upstox data feed", "NOT CONNECTED", "No credentials or live market data are stored in this APK.", Amber)
        StatusCard("Historical corpus", "NOT IMPORTED", "Import and reconcile the private Upstox corpus before research.", Amber)
        StatusCard("Prediction engine", "BLOCKED", "Training and predictions remain disabled until data and validation gates pass.", Amber)

        Text("DAILY DISCOVERY", color = Muted, fontSize = 11.sp, letterSpacing = 1.8.sp, fontWeight = FontWeight.Bold)
        Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(18.dp)) {
            Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                Text("No verified candidates yet", fontSize = 17.sp, fontWeight = FontWeight.Bold)
                Text(
                    "Athena will show up to five eligible small- and mid-cap research candidates only after a complete, validated Upstox data snapshot is available.",
                    color = Muted,
                    fontSize = 13.sp,
                    lineHeight = 19.sp
                )
                Text("PAPER / RESEARCH ONLY  •  NO LIVE ORDERS", color = Teal, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            }
        }

        Text("MODULES", color = Muted, fontSize = 11.sp, letterSpacing = 1.8.sp, fontWeight = FontWeight.Bold)
        modules.forEach { module ->
            ModuleRow(module = module, onClick = { onOpenModule(module) })
        }

        Spacer(Modifier.height(8.dp))
        Text("ATHENA ANDROID  •  VERSION 0.1.1", color = Muted, fontSize = 10.sp, letterSpacing = 1.2.sp)
    }
}

@Composable
private fun StatusCard(title: String, status: String, detail: String, accent: Color) {
    Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(16.dp)) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text(title, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                Text(status, color = accent, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            }
            Text(detail, color = Muted, fontSize = 12.sp, lineHeight = 17.sp)
        }
    }
}

@Composable
private fun ModuleRow(module: AthenaModule, onClick: () -> Unit) {
    Card(
        onClick = onClick,
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = Panel),
        shape = RoundedCornerShape(13.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(14.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                Text(module.title, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                Text(module.subtitle, fontSize = 11.sp, color = Muted)
            }
            Text("›", color = Teal, fontSize = 24.sp)
        }
    }
}

@Composable
private fun ModuleDetailScreen(module: AthenaModule, onBack: () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Ink)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        TextButton(onClick = onBack) {
            Text("‹  ALL MODULES", color = Teal, fontWeight = FontWeight.Bold)
        }

        Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text("ATHENA  /  MODULE", color = Muted, fontSize = 10.sp, letterSpacing = 1.8.sp)
            Text(module.title, color = Color.White, fontSize = 26.sp, fontWeight = FontWeight.Bold)
            Text(module.status, color = Amber, fontSize = 11.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
        }

        Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(18.dp)) {
            Text(
                module.summary,
                modifier = Modifier.padding(18.dp),
                color = Color.White,
                fontSize = 14.sp,
                lineHeight = 21.sp
            )
        }

        Text("MODULE DETAILS", color = Muted, fontSize = 11.sp, letterSpacing = 1.8.sp, fontWeight = FontWeight.Bold)
        module.sections.forEach { (heading, body) ->
            Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(15.dp)) {
                Column(
                    Modifier.fillMaxWidth().padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(7.dp)
                ) {
                    Text(heading, color = Teal, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                    Text(body, color = Muted, fontSize = 13.sp, lineHeight = 19.sp)
                }
            }
        }

        TextButton(onClick = onBack) {
            Text("‹  BACK TO ATHENA", color = Teal, fontWeight = FontWeight.Bold)
        }
        Text("ATHENA ANDROID  •  VERSION 0.1.1", color = Muted, fontSize = 10.sp, letterSpacing = 1.2.sp)
    }
}
