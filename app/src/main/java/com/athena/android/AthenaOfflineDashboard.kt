package com.athena.android

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.launch

private val OfflineInk=Color(0xFF0B1020)
private val OfflinePanel=Color(0xFF151E32)
private val OfflineMuted=Color(0xFF9AA8BF)
private val OfflineTeal=Color(0xFF45D6B5)
private val OfflineAmber=Color(0xFFFFC66D)

private data class OfflineSnapshot(
    val counts:LocalCounts,
    val history:HistoryAudit,
    val actions:CorporateActionAudit,
    val movers:List<OfflineMover>,
    val research:List<LocalResearchCandidate>,
    val backtest:LocalBacktestSummary,
    val session:String?
)

@Composable
fun AthenaOfflineDashboardApp(context:Context,onOpenDataEngine:()->Unit) {
    val store= remember { AthenaLocalStore(context) }
    val scope= rememberCoroutineScope()
    var snapshot by remember { mutableStateOf<OfflineSnapshot?>(null) }
    var loading by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("Reading the tablet's local research database.") }
    suspend fun refresh() {
        loading=true
        try {
            snapshot=withContext(Dispatchers.IO) {
                OfflineSnapshot(store.counts(),store.historyAudit(),store.corporateActionAudit(),
                    store.offlineMovers(5),store.offlineResearchCandidates(5),store.localWalkForwardAudit(),store.latestLocalSession())
            }
            message="Local SQLite refreshed • no cloud database used."
        } catch(e:Exception) {
            message=e.message ?: "Could not read the local Athena database."
        } finally { loading=false }
    }
    LaunchedEffect(Unit) { refresh() }

    Column(Modifier.fillMaxSize().background(OfflineInk).verticalScroll(rememberScrollState()).padding(20.dp),
        verticalArrangement=Arrangement.spacedBy(14.dp)) {
        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.SpaceBetween,verticalAlignment=Alignment.CenterVertically) {
            Column {
                Text("ATHENA",fontSize=30.sp,fontWeight=FontWeight.Black,color=Color.White)
                Text("OFFLINE RESEARCH TERMINAL  •  0.6.0",fontSize=10.sp,color=OfflineTeal,letterSpacing=1.4.sp)
            }
            Column(horizontalAlignment=Alignment.End) {
                Text("DEVICE ONLY",fontSize=11.sp,color=OfflineTeal,fontWeight=FontWeight.Bold)
                Text("NEON DISCONNECTED",fontSize=9.sp,color=OfflineMuted)
            }
        }
        Card(colors=CardDefaults.cardColors(containerColor=OfflinePanel),shape=RoundedCornerShape(18.dp)) {
            Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(9.dp)) {
                Text("PRIVATE TABLET RESEARCH WORKSPACE",fontSize=11.sp,color=OfflineMuted)
                Text("Your data. Your storage. Your research.",fontSize=21.sp,color=Color.White,fontWeight=FontWeight.Bold)
                Text("Market data is downloaded directly from Upstox and saved in this device's SQLite database. Dashboard reads remain local, including when offline.",fontSize=12.sp,color=OfflineMuted)
                Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                    Button(onClick={onOpenDataEngine()},modifier=Modifier.weight(1f),colors=ButtonDefaults.buttonColors(containerColor=OfflineTeal,contentColor=OfflineInk)) {
                        Text("OPEN DATA ENGINE")
                    }
                    OutlinedButton(onClick={scope.launch { refresh() }},enabled=!loading) {
                        Text(if(loading) "READING…" else "REFRESH LOCAL")
                    }
                }
                Text(message,fontSize=10.sp,color=OfflineMuted)
            }
        }
        Text("LOCAL DATABASE",fontSize=12.sp,color=OfflineMuted,fontWeight=FontWeight.Bold,letterSpacing=1.5.sp)
        val data=snapshot
        Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
            OfflineMetric("NSE EQ",data?.counts?.instruments?.toString() ?: "—",Modifier.weight(1f))
            OfflineMetric("DAILY CANDLES",data?.counts?.candles?.toString() ?: "—",Modifier.weight(1f))
        }
        Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
            OfflineMetric("CORPORATE ACTIONS",data?.counts?.actionEvents?.toString() ?: "—",Modifier.weight(1f))
            OfflineMetric("WITH HISTORY",data?.counts?.instrumentsWithHistory?.toString() ?: "—",Modifier.weight(1f))
        }
        Card(colors=CardDefaults.cardColors(containerColor=OfflinePanel),shape=RoundedCornerShape(16.dp)) {
            Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(6.dp)) {
                Text("DATA HEALTH",fontWeight=FontWeight.Bold,color=OfflineTeal)
                Text("History: ${data?.history?.completedResponses ?: 0} successful • ${data?.history?.failedResponses ?: 0} failed • ${data?.history?.pendingResponses ?: 0} pending",fontSize=12.sp,color=Color.White)
                Text("Corporate actions: ${data?.actions?.checkedResponses ?: 0} checked • ${data?.actions?.failedResponses ?: 0} failed • ${data?.actions?.pendingResponses ?: 0} pending",fontSize=12.sp,color=Color.White)
                Text("Stored market session: ${data?.session ?: "No candles downloaded"}",fontSize=11.sp,color=OfflineMuted)
                Text("A downloaded record is not automatically training-ready. Coverage and chronological validation remain mandatory.",fontSize=10.sp,color=OfflineAmber)
            }
        }
        Card(colors=CardDefaults.cardColors(containerColor=OfflinePanel),shape=RoundedCornerShape(16.dp)) {
            Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
                Text("TOP 5 STORED DAILY MOVES",fontWeight=FontWeight.Bold,color=OfflineTeal)
                Text("Calculated only from the latest two stored daily candles per instrument. These are historical moves, not live quotes or predictions.",fontSize=10.sp,color=OfflineMuted)
                if(data?.movers.isNullOrEmpty()) {
                    Text("No locally stored two-session price series yet. Open Data Engine and download Upstox history.",fontSize=12.sp,color=OfflineMuted)
                } else {
                    data!!.movers.forEach { mover ->
                        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.SpaceBetween,verticalAlignment=Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(mover.symbol,fontWeight=FontWeight.Bold,color=Color.White)
                                Text(mover.name+" • "+mover.latestDate,fontSize=10.sp,color=OfflineMuted)
                            }
                            Column(horizontalAlignment=Alignment.End) {
                                Text(String.format(java.util.Locale.US,"₹%.2f",mover.close),color=Color.White,fontSize=12.sp)
                                Text(String.format(java.util.Locale.US,"%+.2f%%",mover.changePct),color=if(mover.changePct>=0)OfflineTeal else OfflineAmber,fontSize=12.sp,fontWeight=FontWeight.Bold)
                            }
                        }
                        HorizontalDivider(color=Color(0xFF27334A))
                    }
                }
            }
        }

        Card(colors=CardDefaults.cardColors(containerColor=OfflinePanel),shape=RoundedCornerShape(16.dp)) {
            Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
                Text("LOCAL RESEARCH SHORTLIST",fontWeight=FontWeight.Bold,color=OfflineTeal)
                Text("Calculated entirely on this tablet from stored daily candles. Ranking score is a transparent heuristic, not a probability, trained-model prediction or trade instruction.",fontSize=10.sp,color=OfflineMuted)
                if(data?.research.isNullOrEmpty()) {
                    Text("No eligible candidates yet. Import an official Small/Mid Cap ISIN classification CSV in Data Engine, then ensure each mapped instrument has at least 21 stored daily candles.",fontSize=12.sp,color=OfflineMuted)
                } else {
                    data!!.research.forEachIndexed { index,candidate ->
                        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.SpaceBetween,verticalAlignment=Alignment.CenterVertically) {
                            Column(Modifier.weight(1f),verticalArrangement=Arrangement.spacedBy(3.dp)) {
                                Text("${index+1}. ${candidate.symbol}",fontWeight=FontWeight.Bold,color=Color.White)
                                Text(candidate.name+" • "+candidate.session,fontSize=10.sp,color=OfflineMuted)
                                Text(candidate.rationale,fontSize=10.sp,color=OfflineMuted)
                            }
                            Column(horizontalAlignment=Alignment.End) {
                                Text(String.format(java.util.Locale.US,"₹%.2f",candidate.close),fontSize=12.sp,color=Color.White)
                                Text("Score "+String.format(java.util.Locale.US,"%.1f",candidate.score),fontSize=11.sp,color=OfflineTeal,fontWeight=FontWeight.Bold)
                            }
                        }
                        HorizontalDivider(color=Color(0xFF27334A))
                    }
                }
            }
        }


        Card(colors=CardDefaults.cardColors(containerColor=OfflinePanel),shape=RoundedCornerShape(16.dp)) {
            Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(6.dp)) {
                Text("ATHENA ENSEMBLE RELEASE GATE",fontWeight=FontWeight.Bold,color=OfflineAmber)
                Text("BLOCKED: the tablet currently has daily OHLCV history, but not the complete point-in-time training panel required by Athena's four-model ensemble.",fontSize=12.sp,color=Color.White)
                Text("Still required locally: verified historical Small/Mid-cap membership by session, corporate-action-adjusted training labels, written data-rights evidence, and the 19-feature training panel. Until these are imported and audited, the app shows local heuristic research only and releases no ensemble prediction.",fontSize=10.sp,color=OfflineMuted)
                Text("No probabilities, predicted returns or paper-trade admissions are fabricated.",fontSize=10.sp,color=OfflineAmber)
            }
        }
        Card(colors=CardDefaults.cardColors(containerColor=OfflinePanel),shape=RoundedCornerShape(16.dp)) {
            Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(6.dp)) {
                Text("LOCAL CHRONOLOGICAL SIMULATION",fontWeight=FontWeight.Bold,color=OfflineTeal)
                Text("A fixed momentum + volume screen is replayed across stored candles in date order. Each signal uses only data available on that date; outcome is measured five sessions later. This is a simple research baseline, not the Athena ensemble or a live forecast.",fontSize=10.sp,color=OfflineMuted)
                Text("Signals tested: ${data?.backtest?.testedSignals ?: 0}",fontSize=14.sp,color=Color.White,fontWeight=FontWeight.Bold)
                Text("Positive outcomes: ${data?.backtest?.winners ?: 0} • Historical win rate: ${String.format(java.util.Locale.US,"%.1f",data?.backtest?.winRatePct ?: 0.0)}%",fontSize=12.sp,color=Color.White)
                Text("Average 5-session return: ${String.format(java.util.Locale.US,"%+.2f",data?.backtest?.averageForwardReturnPct ?: 0.0)}% • Median: ${String.format(java.util.Locale.US,"%+.2f",data?.backtest?.medianForwardReturnPct ?: 0.0)}%",fontSize=12.sp,color=Color.White)
                Text("Signal period: ${data?.backtest?.firstSignalDate ?: "—"} to ${data?.backtest?.lastSignalDate ?: "—"}. Current cap membership is used retrospectively, so survivorship bias remains. Overlapping outcomes and execution costs are not corrected; this is not expected return.",fontSize=10.sp,color=OfflineAmber)
            }
        }
        Card(colors=CardDefaults.cardColors(containerColor=OfflinePanel),shape=RoundedCornerShape(16.dp)) {
            Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
                Text("OFFLINE OPERATING MODE",fontWeight=FontWeight.Bold,color=OfflineTeal)
                Text("• Neon is not used.\n• Render is not required for dashboard or research.\n• Upstox is contacted only for new/missing market sessions or initial downloads.\n• SQLite stores the corpus on this tablet.\n• Export/import protects the local database.\n• No live broker orders.",fontSize=12.sp,color=Color.White)
                Button(onClick={onOpenDataEngine()},modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=OfflineTeal,contentColor=OfflineInk)) {
                    Text("DOWNLOAD / MANAGE MARKET DATA")
                }
            }
        }
        Text("Last local refresh: ${data?.counts?.lastSync ?: "No sync recorded"}",fontSize=10.sp,color=OfflineMuted)
    }
}

@Composable
private fun OfflineMetric(label:String,value:String,modifier:Modifier=Modifier) {
    Card(modifier=modifier,colors=CardDefaults.cardColors(containerColor=OfflinePanel),shape=RoundedCornerShape(14.dp)) {
        Column(Modifier.fillMaxWidth().padding(14.dp),verticalArrangement=Arrangement.spacedBy(4.dp)) {
            Text(value,fontSize=22.sp,fontWeight=FontWeight.Bold,color=Color.White)
            Text(label,fontSize=9.sp,color=OfflineMuted)
        }
    }
}
