package com.athena.android

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

data class LocalCounts(val instruments: Long, val candles: Long, val actionEvents: Long, val instrumentsWithHistory: Long, val lastSync: String?)
data class OfflineMover(val symbol:String,val name:String,val latestDate:String,val close:Double,val previousClose:Double,val changePct:Double,val volume:Long)
data class LocalBacktestSummary(val testedSignals:Long,val winners:Long,val winRatePct:Double,val averageForwardReturnPct:Double,val medianForwardReturnPct:Double,val firstSignalDate:String?,val lastSignalDate:String?)
data class LocalResearchCandidate(val symbol:String,val name:String,val session:String,val close:Double,val score:Double,val momentum5:Double,val momentum20:Double,val volumeRatio:Double,val volatility:Double,val rationale:String)
data class LocalInstrument(val key: String, val isin: String, val symbol: String, val name: String)
data class FundamentalTask(val isin:String,val symbol:String,val dataset:String)
data class IntradayCandleRow(val timestamp:String,val open:Double,val high:Double,val low:Double,val close:Double,val volume:Long,val oi:Double?)
data class CandleRow(val timestamp: String, val open: Double, val high: Double, val low: Double, val close: Double, val volume: Long, val oi: Double?)
data class HistoryAudit(
    val completedResponses: Long, val failedResponses: Long, val pendingResponses: Long,
    val instrumentsWithCandles: Long, val successfulEmptyResponses: Long,
    val below250Rows: Long, val rows250To399: Long, val rows400To499: Long, val rows500Plus: Long,
    val medianRowsPerInstrument: Long, val earliestSession: String?, val latestSession: String?
)
data class CorporateActionAudit(
    val checkedResponses: Long, val failedResponses: Long, val pendingResponses: Long,
    val instrumentsWithEvents: Long, val eventRows: Long,
    val earliestEffectiveDate: String?, val latestEffectiveDate: String?
)

class AthenaLocalStore(context: Context) : SQLiteOpenHelper(context, "athena-local.db", null, 4) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE instruments(instrument_key TEXT PRIMARY KEY,isin TEXT NOT NULL UNIQUE,symbol TEXT NOT NULL,name TEXT NOT NULL,segment TEXT NOT NULL,instrument_type TEXT NOT NULL,master_asof TEXT NOT NULL,history_status TEXT NOT NULL DEFAULT 'pending',history_rows INTEGER NOT NULL DEFAULT 0,history_updated_at TEXT,history_first_date TEXT,history_last_date TEXT)")
        db.execSQL("CREATE TABLE candles(instrument_key TEXT NOT NULL,session_date TEXT NOT NULL,candle_timestamp TEXT NOT NULL,open REAL NOT NULL,high REAL NOT NULL,low REAL NOT NULL,close REAL NOT NULL,volume INTEGER NOT NULL,open_interest REAL,source TEXT NOT NULL DEFAULT 'Upstox Historical Candle V3',fetched_at TEXT NOT NULL,PRIMARY KEY(instrument_key,session_date))")
        db.execSQL("CREATE INDEX candles_date_idx ON candles(session_date)")
        db.execSQL("CREATE TABLE corporate_actions(isin TEXT NOT NULL,event_hash TEXT NOT NULL,event_name TEXT NOT NULL,effective_date TEXT,amount REAL,ratio TEXT,raw_json TEXT NOT NULL,fetched_at TEXT NOT NULL,PRIMARY KEY(isin,event_hash))")
        db.execSQL("CREATE TABLE sync_state(state_key TEXT PRIMARY KEY,state_value TEXT NOT NULL,updated_at TEXT NOT NULL)")
        db.execSQL("CREATE TABLE fundamental_snapshots(dataset_key TEXT NOT NULL,isin TEXT NOT NULL,symbol TEXT NOT NULL,raw_json TEXT NOT NULL,fetched_at TEXT NOT NULL,PRIMARY KEY(dataset_key,isin))")
        db.execSQL("CREATE TABLE intraday_candles(instrument_key TEXT NOT NULL,interval_minutes INTEGER NOT NULL,session_date TEXT NOT NULL,candle_timestamp TEXT NOT NULL,open REAL NOT NULL,high REAL NOT NULL,low REAL NOT NULL,close REAL NOT NULL,volume INTEGER NOT NULL,open_interest REAL,source TEXT NOT NULL DEFAULT 'Upstox Historical Candle V3',fetched_at TEXT NOT NULL,PRIMARY KEY(instrument_key,interval_minutes,candle_timestamp))")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) {
            db.execSQL("ALTER TABLE instruments ADD COLUMN history_first_date TEXT")
            db.execSQL("ALTER TABLE instruments ADD COLUMN history_last_date TEXT")
            // The new date columns are populated by subsequent per-instrument syncs.
            // Existing history rows are untouched; the global date range is read directly
            // from the existing candles table by the audit query.
        }
        if (oldVersion < 3) {
            db.execSQL("CREATE TABLE IF NOT EXISTS fundamental_snapshots(dataset_key TEXT NOT NULL,isin TEXT NOT NULL,symbol TEXT NOT NULL,raw_json TEXT NOT NULL,fetched_at TEXT NOT NULL,PRIMARY KEY(dataset_key,isin))")
        }
        if (oldVersion < 4) {
            db.execSQL("CREATE TABLE IF NOT EXISTS intraday_candles(instrument_key TEXT NOT NULL,interval_minutes INTEGER NOT NULL,session_date TEXT NOT NULL,candle_timestamp TEXT NOT NULL,open REAL NOT NULL,high REAL NOT NULL,low REAL NOT NULL,close REAL NOT NULL,volume INTEGER NOT NULL,open_interest REAL,source TEXT NOT NULL DEFAULT 'Upstox Historical Candle V3',fetched_at TEXT NOT NULL,PRIMARY KEY(instrument_key,interval_minutes,candle_timestamp))")
        }
        if (oldVersion < 4) {
            // Legacy v2/v3 databases contain only partial initial history. Requeue all
            // instruments for the full Jan-2000-to-present rebuild without deleting rows.
            db.execSQL("UPDATE instruments SET history_status='pending',history_updated_at=NULL")
        }
    }

    fun upsertInstruments(rows: List<LocalInstrument>, asOf: String) {
        val db=writableDatabase; db.beginTransaction()
        try { rows.forEach { r ->
            val v=ContentValues().apply { put("symbol",r.symbol); put("name",r.name); put("master_asof",asOf) }
            val changed=db.update("instruments",v,"instrument_key=?",arrayOf(r.key))
            if(changed==0) {
                val insert=ContentValues().apply {
                    put("instrument_key",r.key); put("isin",r.isin); put("symbol",r.symbol); put("name",r.name)
                    put("segment","NSE_EQ"); put("instrument_type","EQ"); put("master_asof",asOf)
                }
                db.insertWithOnConflict("instruments",null,insert,SQLiteDatabase.CONFLICT_IGNORE)
            }
        }; db.setTransactionSuccessful() }
        finally { db.endTransaction() }
        setState("instrument_master_asof",asOf)
    }

    fun nextIncrementalHistoryBatch(limit:Int,throughDate:String):List<LocalInstrument> {
        val out=mutableListOf<LocalInstrument>()
        val sql="SELECT i.instrument_key,i.isin,i.symbol,i.name FROM instruments i " +
            "JOIN candles c ON c.instrument_key=i.instrument_key " +
            "LEFT JOIN sync_state s ON s.state_key='incremental_checked_'||i.instrument_key " +
            "LEFT JOIN sync_state e ON e.state_key='incremental_error_'||i.instrument_key " +
            "GROUP BY i.instrument_key HAVING MAX(c.session_date) < ? AND (MAX(s.state_value) IS NULL OR MAX(s.state_value) < ?) " +
            "AND (MAX(e.state_value) IS NULL OR MAX(e.state_value) < ?) " +
            "ORDER BY MAX(c.session_date),i.symbol LIMIT ?"
        readableDatabase.rawQuery(sql,arrayOf(throughDate,throughDate,throughDate,limit.toString())).use { c ->
            while(c.moveToNext()) out+=LocalInstrument(c.getString(0),c.getString(1),c.getString(2),c.getString(3))
        }
        return out
    }

    fun incrementalFailureCount():Long=readableDatabase.rawQuery("SELECT COUNT(*) FROM sync_state WHERE state_key LIKE 'incremental_error_%'",null).use { if(it.moveToFirst())it.getLong(0) else 0L }
    fun retryIncrementalFailures()=writableDatabase.delete("sync_state","state_key LIKE 'incremental_error_%'",null)

    fun markIncrementalChecked(instrumentKey:String,throughDate:String) {
        setState("incremental_checked_"+instrumentKey,throughDate)
        writableDatabase.delete("sync_state","state_key=?",arrayOf("incremental_error_"+instrumentKey))
    }
    fun markIncrementalFailed(instrumentKey:String,throughDate:String,message:String) {
        setState("incremental_error_"+instrumentKey,throughDate+"|"+message.take(160))
    }

    fun latestCandleDate(instrumentKey:String):String?=readableDatabase.rawQuery(
        "SELECT MAX(session_date) FROM candles WHERE instrument_key=?",arrayOf(instrumentKey)
    ).use { if(it.moveToFirst()&&!it.isNull(0))it.getString(0) else null }

    fun candleCount(instrumentKey:String):Long=readableDatabase.rawQuery(
        "SELECT COUNT(*) FROM candles WHERE instrument_key=?",arrayOf(instrumentKey)
    ).use { if(it.moveToFirst())it.getLong(0) else 0L }

    fun nextHistoryBatch(limit:Int):List<LocalInstrument> {
        val out=mutableListOf<LocalInstrument>()
        readableDatabase.rawQuery("SELECT instrument_key,isin,symbol,name FROM instruments WHERE history_status='pending' ORDER BY symbol LIMIT ?",arrayOf(limit.toString())).use { c ->
            while(c.moveToNext()) out+=LocalInstrument(c.getString(0),c.getString(1),c.getString(2),c.getString(3))
        }; return out
    }

    fun saveCandles(i:LocalInstrument,rows:List<CandleRow>,markComplete:Boolean=true) {
        val db=writableDatabase; db.beginTransaction()
        try {
            rows.forEach { r -> val v=ContentValues().apply {
                put("instrument_key",i.key); put("session_date",r.timestamp.take(10)); put("candle_timestamp",r.timestamp)
                put("open",r.open); put("high",r.high); put("low",r.low); put("close",r.close); put("volume",r.volume)
                if(r.oi==null) putNull("open_interest") else put("open_interest",r.oi)
                put("fetched_at",java.time.Instant.now().toString())
            }; db.insertWithOnConflict("candles",null,v,SQLiteDatabase.CONFLICT_REPLACE) }
            val first=scalarString("SELECT MIN(session_date) FROM candles WHERE instrument_key='${i.key.replace("'","''")}'")
            val last=scalarString("SELECT MAX(session_date) FROM candles WHERE instrument_key='${i.key.replace("'","''")}'")
            val total=db.rawQuery("SELECT COUNT(*) FROM candles WHERE instrument_key=?",arrayOf(i.key)).use { if(it.moveToFirst())it.getLong(0) else 0L }
            val v=ContentValues().apply {
                put("history_status",if(markComplete) "complete" else "pending"); put("history_rows",total)
                put("history_updated_at",java.time.Instant.now().toString())
                if(first==null) putNull("history_first_date") else put("history_first_date",first)
                if(last==null) putNull("history_last_date") else put("history_last_date",last)
            }
            db.update("instruments",v,"instrument_key=?",arrayOf(i.key)); db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }

    private fun historyCursorKey(instrumentKey:String)="history_next_to_"+instrumentKey

    fun historyCursor(instrumentKey:String,defaultTo:String):String =
        getState(historyCursorKey(instrumentKey)) ?: defaultTo

    fun checkpointHistorySlice(i:LocalInstrument,rows:List<CandleRow>,nextTo:String?,complete:Boolean) {
        saveCandles(i,rows,markComplete=complete)
        if(complete) writableDatabase.delete("sync_state","state_key=?",arrayOf(historyCursorKey(i.key)))
        else if(nextTo!=null) setState(historyCursorKey(i.key),nextTo)
    }

    /** Restart coverage without deleting already stored candles. */
    fun restartFullHistoryCoverage() {
        val db=writableDatabase
        db.beginTransaction()
        try {
            db.execSQL("UPDATE instruments SET history_status='pending',history_updated_at=NULL")
            db.delete("sync_state","state_key LIKE 'history_next_to_%'",null)
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }

    fun markHistoryError(i:LocalInstrument,msg:String) {
        val v=ContentValues().apply { put("history_status","error"); put("history_updated_at",msg.take(180)) }
        writableDatabase.update("instruments",v,"instrument_key=?",arrayOf(i.key))
    }

    fun saveActions(isin:String,events:List<org.json.JSONObject>) {
        val db=writableDatabase; db.beginTransaction()
        try { events.forEach { e ->
            val raw=e.toString()
            val hash=java.security.MessageDigest.getInstance("SHA-256").digest(raw.toByteArray()).joinToString("") { "%02x".format(it) }
            val v=ContentValues().apply {
                put("isin",isin); put("event_hash",hash); put("event_name",e.optString("name","Unknown"))
                put("effective_date",e.optString("expiry_date").takeIf { x->x.isNotBlank() })
                if(e.isNull("amount"))putNull("amount") else put("amount",e.optDouble("amount"))
                put("ratio",e.optString("ratio").takeIf { x->x.isNotBlank()&&x!="null" })
                put("raw_json",raw); put("fetched_at",java.time.Instant.now().toString())
            }
            db.insertWithOnConflict("corporate_actions",null,v,SQLiteDatabase.CONFLICT_REPLACE)
        }; db.setTransactionSuccessful() } finally { db.endTransaction() }
    }

    fun markActionsChecked(isin:String)=setState("actions_checked_"+isin,java.time.Instant.now().toString())

    fun nextIntradayBatch(limit:Int=20):List<LocalInstrument> {
        val out=mutableListOf<LocalInstrument>()
        readableDatabase.rawQuery("SELECT i.instrument_key,i.isin,i.symbol,i.name FROM instruments i JOIN sync_state cap ON cap.state_key='cap_class_'||i.isin AND cap.state_value IN ('Small Cap','Mid Cap') LEFT JOIN sync_state done ON done.state_key='intraday_complete_'||i.instrument_key LEFT JOIN sync_state err ON err.state_key='intraday_error_'||i.instrument_key WHERE done.state_key IS NULL AND err.state_key IS NULL ORDER BY i.symbol LIMIT ?",arrayOf(limit.toString())).use { c ->
            while(c.moveToNext())out+=LocalInstrument(c.getString(0),c.getString(1),c.getString(2),c.getString(3))
        }
        return out
    }

    fun intradayCursor(key:String,defaultTo:String):String=getState("intraday_next_to_"+key)?:defaultTo

    fun saveIntradaySlice(i:LocalInstrument,rows:List<IntradayCandleRow>,nextTo:String?) {
        val db=writableDatabase
        db.beginTransaction()
        try {
            rows.forEach { r ->
                val v=ContentValues().apply {
                    put("instrument_key",i.key);put("interval_minutes",30);put("session_date",r.timestamp.take(10));put("candle_timestamp",r.timestamp)
                    put("open",r.open);put("high",r.high);put("low",r.low);put("close",r.close);put("volume",r.volume)
                    if(r.oi==null)putNull("open_interest")else put("open_interest",r.oi)
                    put("fetched_at",java.time.Instant.now().toString())
                }
                db.insertWithOnConflict("intraday_candles",null,v,SQLiteDatabase.CONFLICT_REPLACE)
            }
            if(nextTo==null) {
                db.delete("sync_state","state_key=?",arrayOf("intraday_next_to_"+i.key))
                setState("intraday_complete_"+i.key,"true")
            } else setState("intraday_next_to_"+i.key,nextTo)
            db.setTransactionSuccessful()
        } finally {db.endTransaction()}
    }

    fun markIntradayFailed(key:String,message:String)=setState("intraday_error_"+key,message.take(160))
    fun retryFailedIntraday()=writableDatabase.delete("sync_state","state_key LIKE 'intraday_error_%'",null)
    fun restartIntradayCoverage() {
        val db=writableDatabase;db.beginTransaction()
        try {
            db.delete("sync_state","state_key LIKE 'intraday_complete_%' OR state_key LIKE 'intraday_next_to_%' OR state_key LIKE 'intraday_error_%'",null)
            db.setTransactionSuccessful()
        } finally {db.endTransaction()}
    }
    fun intradayCounts():Pair<Long,Long> {
        val db=readableDatabase
        val rows=db.rawQuery("SELECT COUNT(*) FROM intraday_candles",null).use{if(it.moveToFirst())it.getLong(0)else 0L}
        val complete=db.rawQuery("SELECT COUNT(*) FROM sync_state WHERE state_key LIKE 'intraday_complete_%'",null).use{if(it.moveToFirst())it.getLong(0)else 0L}
        return rows to complete
    }

    private val fundamentalDatasets=listOf("profile","balance_sheet","cash_flow","income_statement_yearly","income_statement_quarterly","key_ratios","share_holdings")

    fun nextFundamentalTasks(limit:Int=40):List<FundamentalTask> {
        val out=mutableListOf<FundamentalTask>()
        val db=readableDatabase
        for(dataset in fundamentalDatasets) {
            db.rawQuery("SELECT i.isin,i.symbol FROM instruments i LEFT JOIN fundamental_snapshots f ON f.isin=i.isin AND f.dataset_key=? LEFT JOIN sync_state e ON e.state_key='fundamental_error_'||?||'_'||i.isin WHERE f.isin IS NULL AND e.state_key IS NULL ORDER BY i.symbol LIMIT ?",arrayOf(dataset,dataset,limit.toString())).use { c ->
                while(c.moveToNext()) out+=FundamentalTask(c.getString(0),c.getString(1),dataset)
            }
        }
        return out.take(limit)
    }

    fun saveFundamental(task:FundamentalTask,raw:String) {
        val v=ContentValues().apply { put("dataset_key",task.dataset);put("isin",task.isin);put("symbol",task.symbol);put("raw_json",raw);put("fetched_at",java.time.Instant.now().toString()) }
        writableDatabase.insertWithOnConflict("fundamental_snapshots",null,v,SQLiteDatabase.CONFLICT_REPLACE)
        writableDatabase.delete("sync_state","state_key=?",arrayOf("fundamental_error_"+task.dataset+"_"+task.isin))
    }

    fun markFundamentalFailed(task:FundamentalTask,message:String) = setState("fundamental_error_"+task.dataset+"_"+task.isin,message.take(160))

    fun fundamentalCounts():Pair<Long,Long> {
        val db=readableDatabase
        val saved=db.rawQuery("SELECT COUNT(*) FROM fundamental_snapshots",null).use{if(it.moveToFirst())it.getLong(0)else 0L}
        val failed=db.rawQuery("SELECT COUNT(*) FROM sync_state WHERE state_key LIKE 'fundamental_error_%'",null).use{if(it.moveToFirst())it.getLong(0)else 0L}
        return saved to failed
    }

    fun retryFailedFundamentals() = writableDatabase.delete("sync_state","state_key LIKE 'fundamental_error_%'",null)

    fun counts():LocalCounts {
        val db=readableDatabase
        fun count(q:String)=db.rawQuery(q,null).use { if(it.moveToFirst())it.getLong(0) else 0L }
        return LocalCounts(
            count("SELECT COUNT(*) FROM instruments"),count("SELECT COUNT(*) FROM candles"),
            count("SELECT COUNT(*) FROM corporate_actions"),
            count("SELECT COUNT(*) FROM instruments WHERE history_status='complete' AND history_rows>0"),
            getState("last_sync")
        )
    }

    fun progress():Pair<Long,Long> = readableDatabase.rawQuery(
        "SELECT SUM(CASE WHEN history_status='complete' THEN 1 ELSE 0 END),COUNT(*) FROM instruments",null
    ).use { c->if(c.moveToFirst())c.getLong(0) to c.getLong(1) else 0L to 0L }

    fun historyAudit():HistoryAudit {
        val db=readableDatabase
        fun count(q:String)=db.rawQuery(q,null).use { if(it.moveToFirst())it.getLong(0) else 0L }
        val values=mutableListOf<Long>()
        db.rawQuery("SELECT history_rows FROM instruments WHERE history_status='complete' AND history_rows>0 ORDER BY history_rows",null).use { c ->
            while(c.moveToNext()) values += c.getLong(0)
        }
        val median=if(values.isEmpty())0L else if(values.size%2==1)values[values.size/2] else (values[values.size/2-1]+values[values.size/2])/2
        return HistoryAudit(
            count("SELECT COUNT(*) FROM instruments WHERE history_status='complete'"),
            count("SELECT COUNT(*) FROM instruments WHERE history_status='error'"),
            count("SELECT COUNT(*) FROM instruments WHERE history_status='pending'"),
            count("SELECT COUNT(*) FROM instruments WHERE history_status='complete' AND history_rows>0"),
            count("SELECT COUNT(*) FROM instruments WHERE history_status='complete' AND history_rows=0"),
            values.count{it<250}.toLong(),values.count{it in 250..399}.toLong(),
            values.count{it in 400..499}.toLong(),values.count{it>=500}.toLong(),
            median,
            scalarString("SELECT MIN(session_date) FROM candles"),
            scalarString("SELECT MAX(session_date) FROM candles")
        )
    }

    fun corporateActionAudit():CorporateActionAudit {
        val total=readableDatabase.rawQuery("SELECT COUNT(*) FROM instruments",null).use { if(it.moveToFirst())it.getLong(0) else 0L }
        val checked=readableDatabase.rawQuery("SELECT COUNT(*) FROM sync_state WHERE state_key LIKE 'actions_checked_%'",null).use { if(it.moveToFirst())it.getLong(0) else 0L }
        val failed=readableDatabase.rawQuery("SELECT COUNT(*) FROM sync_state WHERE state_key LIKE 'actions_error_%'",null).use { if(it.moveToFirst())it.getLong(0) else 0L }
        val withEvents=readableDatabase.rawQuery("SELECT COUNT(DISTINCT isin) FROM corporate_actions",null).use { if(it.moveToFirst())it.getLong(0) else 0L }
        val events=readableDatabase.rawQuery("SELECT COUNT(*) FROM corporate_actions",null).use { if(it.moveToFirst())it.getLong(0) else 0L }
        return CorporateActionAudit(
            checked,failed,(total-checked-failed).coerceAtLeast(0),withEvents,events,
            scalarString("SELECT MIN(effective_date) FROM corporate_actions WHERE effective_date IS NOT NULL"),
            scalarString("SELECT MAX(effective_date) FROM corporate_actions WHERE effective_date IS NOT NULL")
        )
    }

    private fun scalarString(sql:String):String?=readableDatabase.rawQuery(sql,null).use { if(it.moveToFirst()&&!it.isNull(0))it.getString(0) else null }

    fun nextActionsBatch(limit:Int):List<LocalInstrument> {
        val out=mutableListOf<LocalInstrument>()
        readableDatabase.rawQuery("SELECT i.instrument_key,i.isin,i.symbol,i.name FROM instruments i LEFT JOIN sync_state s ON s.state_key='actions_checked_'||i.isin LEFT JOIN sync_state e ON e.state_key='actions_error_'||i.isin WHERE s.state_key IS NULL AND e.state_key IS NULL ORDER BY i.symbol LIMIT ?",arrayOf(limit.toString())).use { c->while(c.moveToNext())out+=LocalInstrument(c.getString(0),c.getString(1),c.getString(2),c.getString(3)) }; return out
    }


    fun offlineMovers(limit:Int=20):List<OfflineMover> {
        val out=mutableListOf<OfflineMover>()
        val sql = "SELECT i.symbol,i.name,latest.session_date,latest.close,previous.close,latest.volume " +
            "FROM instruments i JOIN candles latest ON latest.instrument_key=i.instrument_key " +
            "JOIN candles previous ON previous.instrument_key=i.instrument_key AND previous.session_date=(" +
            "SELECT MAX(p.session_date) FROM candles p WHERE p.instrument_key=i.instrument_key AND p.session_date<latest.session_date) " +
            "WHERE latest.session_date=(SELECT MAX(n.session_date) FROM candles n WHERE n.instrument_key=i.instrument_key) " +
            "AND previous.close>0 ORDER BY ((latest.close-previous.close)/previous.close) DESC LIMIT ?"
        readableDatabase.rawQuery(sql,arrayOf(limit.toString())).use { c ->
            while(c.moveToNext()) {
                val latest=c.getDouble(3); val previous=c.getDouble(4)
                out+=OfflineMover(c.getString(0),c.getString(1),c.getString(2),latest,previous,
                    (latest-previous)/previous*100.0,c.getLong(5))
            }
        }
        return out
    }



    fun localWalkForwardAudit():LocalBacktestSummary {
        val db=readableDatabase
        val keys=mutableListOf<String>()
        db.rawQuery("SELECT i.instrument_key FROM instruments i JOIN sync_state cap ON cap.state_key='cap_class_'||i.isin AND cap.state_value IN ('Small Cap','Mid Cap') WHERE (SELECT COUNT(*) FROM candles c WHERE c.instrument_key=i.instrument_key)>=27",null).use { c ->
            while(c.moveToNext())keys+=c.getString(0)
        }
        val outcomes=mutableListOf<Double>()
        var first:String?=null;var last:String?=null
        for(key in keys) {
            val closes=mutableListOf<Double>();val volumes=mutableListOf<Double>();val dates=mutableListOf<String>()
            db.rawQuery("SELECT session_date,close,volume FROM candles WHERE instrument_key=? ORDER BY session_date",arrayOf(key)).use { c ->
                while(c.moveToNext()){dates+=c.getString(0);closes+=c.getDouble(1);volumes+=c.getDouble(2)}
            }
            for(i in 20 until closes.size-5) {
                val now=closes[i];val p5=closes[i-5];val p20=closes[i-20]
                if(now<=0||p5<=0||p20<=0)continue
                val avgVol=(i-20 until i).map{volumes[it]}.average().coerceAtLeast(1.0)
                val volumeRatio=volumes[i]/avgVol
                val mom5=(now/p5-1.0)*100.0;val mom20=(now/p20-1.0)*100.0
                // Frozen, explicit screening rule; all features use data available on signal day.
                if(mom5>0.0&&mom20>0.0&&volumeRatio>=1.2) {
                    val future=closes[i+5]
                    if(future>0) {
                        outcomes+=(future/now-1.0)*100.0
                        if(first==null)first=dates[i];last=dates[i]
                    }
                }
            }
        }
        val sorted=outcomes.sorted()
        val wins=outcomes.count{it>0.0}.toLong()
        val median=if(sorted.isEmpty())0.0 else if(sorted.size%2==1)sorted[sorted.size/2] else (sorted[sorted.size/2-1]+sorted[sorted.size/2])/2.0
        return LocalBacktestSummary(outcomes.size.toLong(),wins,if(outcomes.isEmpty())0.0 else wins*100.0/outcomes.size,
            outcomes.average().takeIf{it.isFinite()}?:0.0,median,first,last)
    }


    fun importCapClassificationCsv(csv:String):Int {
        val lines=csv.lineSequence().filter{it.isNotBlank()}.toList()
        require(lines.size>=2){"CSV must contain a header and at least one security row."}
        val header=lines.first().split(',').map{it.trim().trim('"').uppercase()}
        val isinIndex=header.indexOfFirst{it=="ISIN"}
        val capIndex=header.indexOfFirst{it in setOf("MARKET_CAP_CLASS","MARKET CAP CLASS","CAP_CLASS","CLASSIFICATION")}
        require(isinIndex>=0&&capIndex>=0){"CSV needs ISIN and MARKET_CAP_CLASS columns."}
        var imported=0
        val db=writableDatabase;db.beginTransaction()
        try {
            lines.drop(1).forEach { line ->
                val cols=line.split(',').map{it.trim().trim('"')}
                if(cols.size<=maxOf(isinIndex,capIndex))return@forEach
                val isin=cols[isinIndex].uppercase()
                val bucket=when(cols[capIndex].trim().lowercase()) {
                    "small","small cap","small-cap"->"Small Cap"
                    "mid","mid cap","mid-cap"->"Mid Cap"
                    else->"Other"
                }
                if(isin.matches(Regex("^INE[A-Z0-9]{9}$"))) {
                    val known=db.rawQuery("SELECT 1 FROM instruments WHERE isin=?",arrayOf(isin)).use{it.moveToFirst()}
                    if(known) {
                        val v=ContentValues().apply{put("state_key","cap_class_"+isin);put("state_value",bucket);put("updated_at",java.time.Instant.now().toString())}
                        db.insertWithOnConflict("sync_state",null,v,SQLiteDatabase.CONFLICT_REPLACE);imported++
                    }
                }
            }
            db.setTransactionSuccessful()
        } finally {db.endTransaction()}
        setState("cap_classification_imported_at",java.time.Instant.now().toString())
        setState("cap_classification_rows",imported.toString())
        return imported
    }

    fun capClassificationCount():Long=readableDatabase.rawQuery("SELECT COUNT(*) FROM sync_state WHERE state_key LIKE 'cap_class_%' AND state_value IN ('Small Cap','Mid Cap')",null).use{if(it.moveToFirst())it.getLong(0)else 0L}

    fun offlineResearchCandidates(limit:Int=5):List<LocalResearchCandidate> {
        val db=readableDatabase
        val keys=mutableListOf<Triple<String,String,String>>()
        db.rawQuery("SELECT i.instrument_key,i.symbol,i.name FROM instruments i JOIN sync_state cap ON cap.state_key='cap_class_'||i.isin AND cap.state_value IN ('Small Cap','Mid Cap') WHERE (SELECT COUNT(*) FROM candles c WHERE c.instrument_key=i.instrument_key)>=21 ORDER BY i.symbol",null).use { c ->
            while(c.moveToNext()) keys+=Triple(c.getString(0),c.getString(1),c.getString(2))
        }
        val candidates=mutableListOf<LocalResearchCandidate>()
        for((key,symbol,name) in keys) {
            val closes=mutableListOf<Double>(); val volumes=mutableListOf<Double>(); var session=""
            db.rawQuery("SELECT session_date,close,volume FROM candles WHERE instrument_key=? ORDER BY session_date DESC LIMIT 21",arrayOf(key)).use { c ->
                while(c.moveToNext()) { if(session.isEmpty())session=c.getString(0); closes+=c.getDouble(1); volumes+=c.getDouble(2) }
            }
            if(closes.size<21)continue
            val latest=closes[0]; val prev=closes[1]
            if(latest<=0||prev<=0)continue
            val mom5=(latest/closes[5]-1.0)*100.0
            val mom20=(latest/closes[20]-1.0)*100.0
            val returns=(0 until 20).map { closes[it]/closes[it+1]-1.0 }
            val mean=returns.average()
            val vol=kotlin.math.sqrt(returns.map{(it-mean)*(it-mean)}.average())*100.0
            val avgVol=volumes.drop(1).average().coerceAtLeast(1.0)
            val volRatio=volumes[0]/avgVol
            val daily=(latest/prev-1.0)*100.0
            val score=(mom5.coerceIn(-15.0,15.0)*1.2 + mom20.coerceIn(-30.0,30.0)*0.45 +
                ((volRatio-1.0).coerceIn(-1.0,3.0)*2.0) - (vol.coerceAtMost(8.0)*0.7) + daily.coerceIn(-5.0,5.0)*0.4)
            val rationale="5-session "+String.format(java.util.Locale.US,"%+.1f%%",mom5)+
                " • 20-session "+String.format(java.util.Locale.US,"%+.1f%%",mom20)+
                " • volume "+String.format(java.util.Locale.US,"%.2fx",volRatio)+
                " • 20-session daily volatility "+String.format(java.util.Locale.US,"%.2f%%",vol)
            candidates+=LocalResearchCandidate(symbol,name,session,latest,score,mom5,mom20,volRatio,vol,rationale)
        }
        return candidates.sortedByDescending{it.score}.take(limit)
    }

    fun latestLocalSession():String?=scalarString("SELECT MAX(session_date) FROM candles")

    fun retryFailedHistory() {
        writableDatabase.execSQL("UPDATE instruments SET history_status='pending' WHERE history_status='error'")
        writableDatabase.delete("sync_state","state_key LIKE 'incremental_error_%'",null)
    }
    fun retryFailedActions() { writableDatabase.delete("sync_state","state_key LIKE 'actions_error_%'",null) }
    fun setState(k:String,v:String) { val x=ContentValues().apply { put("state_key",k);put("state_value",v);put("updated_at",java.time.Instant.now().toString()) }; writableDatabase.insertWithOnConflict("sync_state",null,x,SQLiteDatabase.CONFLICT_REPLACE) }
    fun getState(k:String):String?=readableDatabase.rawQuery("SELECT state_value FROM sync_state WHERE state_key=?",arrayOf(k)).use { if(it.moveToFirst())it.getString(0) else null }
}
