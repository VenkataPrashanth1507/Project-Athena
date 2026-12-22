package com.athena.android

import android.os.Bundle
import androidx.activity.ComponentActivity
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
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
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
                    AthenaHome()
                }
            }
        }
    }
}

@Composable
private fun AthenaHome() {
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
        ModuleRow("Market overview", "Waiting for verified market snapshot")
        ModuleRow("Instrument & ISIN audit", "Upstox instrument master required")
        ModuleRow("Corporate-action ledger", "Upstox Fundamentals evidence required")
        ModuleRow("Model validation", "Chronological walk-forward + locked holdout")
        ModuleRow("Paper portfolio", "No trades are sent by this app")

        Spacer(Modifier.height(8.dp))
        Text("ATHENA ANDROID  •  VERSION 0.1.0", color = Muted, fontSize = 10.sp, letterSpacing = 1.2.sp)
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
private fun ModuleRow(title: String, subtitle: String) {
    Row(
        modifier = Modifier.fillMaxWidth().background(Panel, RoundedCornerShape(13.dp)).padding(14.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(title, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            Text(subtitle, fontSize = 11.sp, color = Muted)
        }
        Text("›", color = Teal, fontSize = 24.sp)
    }
}
