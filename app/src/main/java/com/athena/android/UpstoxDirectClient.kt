package com.athena.android

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.JsonReader
import android.util.JsonToken
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.zip.GZIPInputStream
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

class SecureUpstoxToken(context:Context) {
    private val prefs=context.getSharedPreferences("athena_secure",Context.MODE_PRIVATE)
    private val alias="athena_upstox_token_key"
    private fun key():SecretKey {
        val ks=java.security.KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(alias,null) as? SecretKey)?.let{return it}
        val gen=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore")
        gen.init(KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setRandomizedEncryptionRequired(true).build())
        return gen.generateKey()
    }
    fun save(value:String) {
        require(value.length in 20..4096){"Invalid Upstox token length."}
        val c=Cipher.getInstance("AES/GCM/NoPadding").apply{init(Cipher.ENCRYPT_MODE,key())}
        val bytes=c.doFinal(value.toByteArray())
        prefs.edit().putString("cipher",Base64.encodeToString(bytes,Base64.NO_WRAP)).putString("iv",Base64.encodeToString(c.iv,Base64.NO_WRAP)).apply()
    }
    fun read():String? {
        val data=prefs.getString("cipher",null)?:return null; val iv=prefs.getString("iv",null)?:return null
        return try { val c=Cipher.getInstance("AES/GCM/NoPadding"); c.init(Cipher.DECRYPT_MODE,key(),GCMParameterSpec(128,Base64.decode(iv,Base64.NO_WRAP))); String(c.doFinal(Base64.decode(data,Base64.NO_WRAP))) } catch(_:Exception){null}
    }
    fun clear(){prefs.edit().remove("cipher").remove("iv").apply()}
}

class UpstoxDirectClient(private val store:AthenaLocalStore,private val token:SecureUpstoxToken) {
    private suspend fun get(url:String,auth:Boolean=true):ByteArray=withContext(Dispatchers.IO) {
        val conn=(URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod="GET"; connectTimeout=30000; readTimeout=60000; setRequestProperty("Accept","application/json")
            if(auth)setRequestProperty("Authorization","Bearer "+(token.read()?:error("Add your Upstox access token on this tablet.")))
        }
        try {
            val code=conn.responseCode; val stream=if(code in 200..299)conn.inputStream else conn.errorStream
            val bytes=stream?.use{it.readBytes()}?:byteArrayOf()
            if(code==401)throw IllegalStateException("Upstox token is invalid or expired.")
            if(code==429)throw IllegalStateException("Upstox rate limit reached. Resume sync later.")
            if(code !in 200..299){val msg=try{JSONObject(bytes.toString(Charsets.UTF_8)).optString("message")}catch(_:Exception){""};throw IllegalStateException("Upstox HTTP $code: "+msg.take(160))}
            bytes
        } finally {conn.disconnect()}
    }
    suspend fun validateToken(){val j=JSONObject(get("https://api.upstox.com/v2/fundamentals/INE002A01018/corporate-actions").toString(Charsets.UTF_8));require(j.optString("status")=="success"){"Upstox token validation failed."}}
    suspend fun syncMaster(onProgress:suspend (Int)->Unit) {
        val bytes=get("https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz",false)
        val rows=withContext(Dispatchers.IO) {
            val parsed=mutableListOf<LocalInstrument>()
            GZIPInputStream(bytes.inputStream()).use { gz->JsonReader(BufferedReader(InputStreamReader(gz,Charsets.UTF_8))).use { r->
                r.beginArray()
                while(r.hasNext()){
                    var segment="";var exchange="";var type="";var isin="";var key="";var symbol="";var name=""
                    r.beginObject()
                    while(r.hasNext())when(r.nextName()){
                        "segment"->segment=r.stringOrSkip(); "exchange"->exchange=r.stringOrSkip(); "instrument_type"->type=r.stringOrSkip()
                        "isin"->isin=r.stringOrSkip(); "instrument_key"->key=r.stringOrSkip(); "trading_symbol"->symbol=r.stringOrSkip(); "name"->name=r.stringOrSkip(); else->r.skipValue()
                    }
                    r.endObject()
                    if(segment=="NSE_EQ"&&exchange=="NSE"&&type=="EQ"&&isin.matches(Regex("^INE[A-Z0-9]{9}$"))&&key=="NSE_EQ|"+isin&&symbol.matches(Regex("^[A-Z0-9&.\\-]{1,40}$")))parsed+=LocalInstrument(key,isin,symbol,name.ifBlank{symbol})
                };r.endArray()
            }}
            parsed
        }
        require(rows.isNotEmpty()){"Upstox NSE master returned no cash-equity instruments."}
        withContext(Dispatchers.IO){store.upsertInstruments(rows.distinctBy{it.isin},java.time.LocalDate.now().toString());store.setState("last_sync",java.time.Instant.now().toString())}
        onProgress(rows.size)
    }
    suspend fun syncHistory(limit:Int=40,onProgress:suspend (Int,Int,String)->Unit) {
        val batch=withContext(Dispatchers.IO){store.nextHistoryBatch(limit)}
        var done=0
        val earliest=java.time.LocalDate.of(2000,1,1)
        val latest=java.time.LocalDate.now(java.time.ZoneId.of("Asia/Kolkata")).minusDays(1)
        for(i in batch) {
            try {
                var to=withContext(Dispatchers.IO){java.time.LocalDate.parse(store.historyCursor(i.key,latest.toString()))}
                var slices=0
                while(!to.isBefore(earliest)) {
                    // Upstox daily V3 permits at most one decade per request.
                    val from=to.minusYears(10).plusDays(1).coerceAtLeast(earliest)
                    val key=URLEncoder.encode(i.key,"UTF-8")
                    val j=JSONObject(get("https://api.upstox.com/v3/historical-candle/"+key+"/days/1/"+to+"/"+from).toString(Charsets.UTF_8))
                    require(j.optString("status")=="success"){"Historical candles response was not successful."}
                    val a=j.optJSONObject("data")?.optJSONArray("candles")?:JSONArray()
                    val rows=(0 until a.length()).map{n->
                        val candle=a.getJSONArray(n)
                        CandleRow(candle.getString(0),candle.getDouble(1),candle.getDouble(2),candle.getDouble(3),candle.getDouble(4),candle.getLong(5),
                            if(candle.length()>6&&!candle.isNull(6))candle.getDouble(6)else null)
                    }.filter { val d=it.timestamp.take(10); d>=from.toString() && d<=to.toString() }
                    val nextTo=if(from.isAfter(earliest))from.minusDays(1)else null
                    withContext(Dispatchers.IO){store.checkpointHistorySlice(i,rows,nextTo?.toString(),complete=nextTo==null)}
                    slices++
                    onProgress(done+1,batch.size,i.symbol+" • "+slices+" decade-slices • "+rows.size+" rows")
                    if(nextTo==null)break
                    to=nextTo
                    delay(1100)
                }
            } catch(e:Exception) {
                val message=e.message?:"API error"
                if(message.contains("rate limit",true)||message.contains("429",true)||message.contains("token is invalid",true)) throw e
                withContext(Dispatchers.IO){store.markHistoryError(i,message)}
            }
            done++
            onProgress(done,batch.size,i.symbol)
            delay(1100)
        }
        withContext(Dispatchers.IO){store.setState("last_full_history_sync",java.time.Instant.now().toString())}
    }

    suspend fun syncIntraday30m(onProgress:suspend (Int,Int,String,String)->Unit) {
        val earliest=java.time.LocalDate.of(2022,1,1)
        val latest=java.time.LocalDate.now(java.time.ZoneId.of("Asia/Kolkata")).minusDays(1)
        var done=0
        var rowsSaved=0
        while(true) {
            val batch=withContext(Dispatchers.IO){store.nextIntradayBatch(20)}
            if(batch.isEmpty())break
            for(i in batch) {
                try {
                    var to=withContext(Dispatchers.IO){java.time.LocalDate.parse(store.intradayCursor(i.key,latest.toString()))}
                    while(!to.isBefore(earliest)) {
                        val quarterMonth=((to.monthValue-1)/3)*3+1
                        val from=java.time.LocalDate.of(to.year,quarterMonth,1).coerceAtLeast(earliest)
                        val key=URLEncoder.encode(i.key,"UTF-8")
                        val j=JSONObject(get("https://api.upstox.com/v3/historical-candle/"+key+"/minutes/30/"+to+"/"+from).toString(Charsets.UTF_8))
                        require(j.optString("status")=="success"){"Upstox intraday candles response was not successful."}
                        val a=j.optJSONObject("data")?.optJSONArray("candles")?:JSONArray()
                        val parsed=(0 until a.length()).map{n->
                            val candle=a.getJSONArray(n)
                            IntradayCandleRow(candle.getString(0),candle.getDouble(1),candle.getDouble(2),candle.getDouble(3),candle.getDouble(4),candle.getLong(5),
                                if(candle.length()>6&&!candle.isNull(6))candle.getDouble(6)else null)
                        }.filter { val d=it.timestamp.take(10);d>=from.toString()&&d<=to.toString() }
                        val nextTo=if(from.isAfter(earliest))from.minusDays(1)else null
                        withContext(Dispatchers.IO){store.saveIntradaySlice(i,parsed,nextTo?.toString())}
                        rowsSaved+=parsed.size
                        onProgress(++done,rowsSaved,i.symbol,"30-minute "+from+" to "+to+" • "+parsed.size+" bars")
                        if(nextTo==null)break
                        to=nextTo
                        delay(1100)
                    }
                } catch(e:Exception) {
                    val message=e.message?:"Intraday history failed"
                    if(message.contains("rate limit",true)||message.contains("429",true)||message.contains("token is invalid",true))throw e
                    withContext(Dispatchers.IO){store.markIntradayFailed(i.key,message)}
                    onProgress(++done,rowsSaved,i.symbol,"Failed; saved quarters retained: "+message.take(90))
                }
                delay(1100)
            }
        }
        withContext(Dispatchers.IO){store.setState("last_intraday_30m_sync",java.time.Instant.now().toString())}
    }

    suspend fun refreshIncremental(onProgress:suspend (Int,Int,String,String)->Unit) {
        val today=java.time.LocalDate.now(java.time.ZoneId.of("Asia/Kolkata"))
        val through=today.minusDays(1).toString()
        val throughDate=java.time.LocalDate.parse(through)
        var totalDone=0
        var totalRows=0
        while(true) {
            val batch=withContext(Dispatchers.IO){store.nextIncrementalHistoryBatch(40,through)}
            if(batch.isEmpty())break
            for(i in batch) {
                val last=withContext(Dispatchers.IO){store.latestCandleDate(i.key)}
                    ?: continue
                val from=java.time.LocalDate.parse(last).plusDays(1)
                if(from.isAfter(throughDate))continue
                try {
                    val key=URLEncoder.encode(i.key,"UTF-8")
                    val j=JSONObject(get("https://api.upstox.com/v3/historical-candle/"+key+"/days/1/"+through+"/"+from).toString(Charsets.UTF_8))
                    require(j.optString("status")=="success"){"Historical incremental response was not successful."}
                    val a=j.optJSONObject("data")?.optJSONArray("candles")?:JSONArray()
                    val rows=(0 until a.length()).map{n->
                        val c=a.getJSONArray(n)
                        CandleRow(c.getString(0),c.getDouble(1),c.getDouble(2),c.getDouble(3),c.getDouble(4),c.getLong(5),
                            if(c.length()>6&&!c.isNull(6))c.getDouble(6)else null)
                    }.filter { it.timestamp.take(10)>last && it.timestamp.take(10)<=through }
                    withContext(Dispatchers.IO){store.saveCandles(i,rows);store.markIncrementalChecked(i.key,through)}
                    totalRows+=rows.size
                    totalDone++
                    onProgress(totalDone,totalRows,i.symbol,"Added "+rows.size+" new sessions; stored total "+withContext(Dispatchers.IO){store.candleCount(i.key)}+".")
                } catch(e:Exception) {
                    val msg=e.message?:"Incremental history error"
                    if(msg.contains("rate limit",true)||msg.contains("token is invalid",true))throw e
                    withContext(Dispatchers.IO){store.markIncrementalFailed(i.key,through,msg)}
                    totalDone++
                    onProgress(totalDone,totalRows,i.symbol,"Failed; existing candles retained: "+msg.take(100))
                }
                delay(1100)
            }
        }
        withContext(Dispatchers.IO){store.setState("last_incremental_refresh",java.time.Instant.now().toString())}
    }

    suspend fun syncAllHistory(onProgress:suspend (Long,Long,String)->Unit) {
        val total=withContext(Dispatchers.IO){store.counts().instruments}
        while(true) {
            val batch=withContext(Dispatchers.IO){store.nextHistoryBatch(40)}
            if(batch.isEmpty()) break
            syncHistory(batch.size) { _,_,symbol ->
                val completed=withContext(Dispatchers.IO){store.progress().first};onProgress(completed,total,symbol)
            }
        }
    }
    suspend fun syncFundamentals(onProgress:suspend (Int,Int,String,String)->Unit) {
        var done=0
        var saved=0
        while(true) {
            val tasks=withContext(Dispatchers.IO){store.nextFundamentalTasks(40)}
            if(tasks.isEmpty())break
            for(task in tasks) {
                val suffix=when(task.dataset) {
                    "profile" -> "/profile"
                    "balance_sheet" -> "/balance-sheet?type=consolidated&fs=true"
                    "cash_flow" -> "/cash-flow?type=consolidated&fs=true"
                    "income_statement_yearly" -> "/income-statement?type=consolidated&time_period=yearly&fs=true"
                    "income_statement_quarterly" -> "/income-statement?type=consolidated&time_period=quarterly&fs=true"
                    "key_ratios" -> "/key-ratios"
                    "share_holdings" -> "/share-holdings"
                    else -> error("Unknown fundamentals dataset: "+task.dataset)
                }
                try {
                    val body=get("https://api.upstox.com/v2/fundamentals/"+task.isin+suffix).toString(Charsets.UTF_8)
                    val json=JSONObject(body)
                    require(json.optString("status")=="success"){"Upstox fundamentals response was not successful."}
                    withContext(Dispatchers.IO){store.saveFundamental(task,json.toString())}
                    saved++
                    onProgress(++done,saved,task.symbol,task.dataset+" saved")
                } catch(e:Exception) {
                    val message=e.message?:"Fundamentals request failed"
                    if(message.contains("rate limit",true)||message.contains("429",true)||message.contains("token is invalid",true))throw e
                    withContext(Dispatchers.IO){store.markFundamentalFailed(task,message)}
                    onProgress(++done,saved,task.symbol,task.dataset+" failed: "+message.take(90))
                }
                delay(1100)
            }
        }
        withContext(Dispatchers.IO){store.setState("last_fundamentals_sync",java.time.Instant.now().toString())}
    }

    suspend fun syncActions(limit:Int=40,onProgress:suspend (Int,Int,String)->Unit) {
        val batch=withContext(Dispatchers.IO){store.nextActionsBatch(limit)};var done=0
        for(i in batch){
            try{
                val j=JSONObject(get("https://api.upstox.com/v2/fundamentals/"+i.isin+"/corporate-actions").toString(Charsets.UTF_8));require(j.optString("status")=="success");val a=j.optJSONArray("data")?:JSONArray()
                withContext(Dispatchers.IO){store.saveActions(i.isin,(0 until a.length()).map{a.getJSONObject(it)});store.markActionsChecked(i.isin)}
            }catch(e:Exception){
                val message=e.message?:"API error"
                if(message.contains("rate limit",true)||message.contains("token is invalid",true)) throw e
                withContext(Dispatchers.IO){store.setState("actions_error_"+i.isin,message)}
            }
            done++;onProgress(done,batch.size,i.symbol);delay(1100)
        };withContext(Dispatchers.IO){store.setState("last_sync",java.time.Instant.now().toString())}
    }
    suspend fun syncAllActions(onProgress:suspend (Long,Long,String)->Unit) {
        val total=withContext(Dispatchers.IO){store.counts().instruments}
        var processed=0L
        while(true) {
            val batch=withContext(Dispatchers.IO){store.nextActionsBatch(40)}
            if(batch.isEmpty()) break
            syncActions(batch.size) { _,_,symbol ->
                processed++
                onProgress(processed,total,symbol)
            }
        }
    }
    private fun JsonReader.stringOrSkip():String=when(peek()){JsonToken.NULL->{nextNull();""};JsonToken.STRING,JsonToken.NUMBER->nextString();else->{skipValue();""}}
}
