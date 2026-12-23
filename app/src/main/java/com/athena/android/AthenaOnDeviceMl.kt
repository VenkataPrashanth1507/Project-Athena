package com.athena.android

import kotlin.math.*

data class MlBar(
    val session:String,val symbol:String,val isin:String,
    val open:Double,val high:Double,val low:Double,val close:Double,
    val volume:Double,val turnover:Double=close*volume,
    val series:String="EQ",val marketCapClass:String?=null,
    val pitSmallMid:Boolean=false,val corporateActionAdjusted:Boolean=false,
    val dataRightsVerified:Boolean=false,val dataRightsEvidenceReference:String?=null,
    val dataProvider:String=""
)
data class MlObservation(
    val session:String,val symbol:String,val isin:String,val x:DoubleArray,val target:Double?,
    val dataRightsVerified:Boolean=false,val dataRightsEvidenceReference:String?=null,
    val pitSmallMid:Boolean=false,val corporateActionAdjusted:Boolean=false,val marketCapClass:String?=null,
    val dataProvider:String=""
)
data class MlCandidate(val session:String,val symbol:String,val isin:String,val ensemblePercentile:Double,val modelPercentiles:Map<String,Double>)
data class MlFoldReport(val trainSessions:Int,val testSessions:Int,val selected:Int,val meanTopFiveReturnPct:Double,val hitRatePct:Double,val baselineReturnPct:Double)
data class MlTrainingReport(
    val trained:Boolean,val blockers:List<String>,val folds:List<MlFoldReport>,
    val latestCandidates:List<MlCandidate>,val modelNames:List<String>,
    val promotionReady:Boolean=false,val promotionBlockers:List<String> = emptyList()
)

/**
 * On-device feature and model runtime. It is deliberately research-only.
 * Training requires explicitly eligible PIT and corporate-action-adjusted rows.
 */
object AthenaOnDeviceMl {
    private const val EPS=1e-10
    private const val FEATURE_COUNT=19
    private const val MIN_FEATURES=15
    private const val MAX_TRAIN_ROWS=100_000
    private val names=listOf("ridge","extra_trees","random_forest","hist_gradient_boosting")
    val featureNames=listOf(
        "RET1","RET3","RET5","RET10","RET20","RET60","REL_VOL20","REL_TURN20",
        "BREAK20","CLOSE_LOCATION","RSI14","MACD_HIST","ATR_PCT","BB_ZSCORE",
        "STOCH_K","OBV_TREND20","BROAD_MARKET_RET5","CAP_BUCKET_RET5","MARKET_VOL20"
    )
    private fun finite(v:Double)=v.isFinite()
    private fun mean(v:List<Double>)=if(v.isEmpty())Double.NaN else v.average()
    private fun median(v:List<Double>):Double {
        val a=v.filter{it.isFinite()}.sorted()
        if(a.isEmpty())return Double.NaN
        val m=a.size/2
        return if(a.size%2==1)a[m] else (a[m-1]+a[m])/2.0
    }
    private fun std(v:List<Double>):Double {
        val a=v.filter{it.isFinite()}
        if(a.isEmpty())return Double.NaN
        val m=a.average()
        return sqrt(a.sumOf{(it-m).pow(2)}/a.size)
    }
    private fun ratio(a:Double,b:Double)=if(!a.isFinite()||!b.isFinite()||abs(b)<EPS)Double.NaN else a/b-1.0
    private fun windowMedian(values:List<Double>,endExclusive:Int,startCount:Int,minCount:Int):Double {
        val a=values.subList(max(0,endExclusive-startCount),endExclusive).filter{it.isFinite()}
        return if(a.size<minCount)Double.NaN else median(a)
    }
    private fun windowMax(values:List<Double>,endExclusive:Int,window:Int,minCount:Int):Double {
        val a=values.subList(max(0,endExclusive-window),endExclusive).filter{it.isFinite()}
        return if(a.size<minCount)Double.NaN else a.maxOrNull()!!
    }
    private fun rollingStd(values:List<Double>,window:Int,minCount:Int):List<Double> =
        values.indices.map{i->val a=values.subList(max(0,i-window+1),i+1).filter{it.isFinite()};if(a.size<minCount)Double.NaN else std(a)}
    private fun ema(values:List<Double>,alpha:Double,minPeriods:Int):List<Double> {
        var prior=Double.NaN;var count=0
        return values.map{v->
            if(v.isFinite()){prior=if(prior.isFinite())alpha*v+(1-alpha)*prior else v;count++}
            if(count>=minPeriods)prior else Double.NaN
        }
    }
    private data class RawRow(val bar:MlBar,val x:DoubleArray,val target:Double?,val ret1:Double,val ret5:Double)

    /**
     * Builds the 19 audited features on a shared exchange-session calendar.
     * Missing security sessions stay missing; they are never compressed away.
     * Context proxies are computed from the full EQ input, then PIT Small/Mid
     * rows are admitted to the model sample.
     */
    fun build(bars:List<MlBar>):List<MlObservation> {
        require(bars.isNotEmpty()){"No market bars supplied"}
        val eq=bars.filter{it.series.equals("EQ",true)}
        require(eq.isNotEmpty()){"No EQ series bars supplied"}
        require(eq.all{it.session.matches(Regex("\\d{4}-\\d{2}-\\d{2}"))}){"Invalid session date"}
        require(eq.all{it.isin.matches(Regex("INE[A-Z0-9]{9}"))}){"Invalid ISIN in source rows"}
        require(eq.all{bar->runCatching{java.time.LocalDate.parse(bar.session)}.isSuccess}){"Invalid session date"}
        require(eq.all{bar->
            listOf(bar.open,bar.high,bar.low,bar.close,bar.volume,bar.turnover).all{it.isFinite()} &&
                bar.open>0.0 && bar.high>0.0 && bar.low>0.0 && bar.close>0.0 &&
                bar.high>=max(bar.open,bar.close) && bar.low<=min(bar.open,bar.close) &&
                bar.high>=bar.low && bar.volume>=0.0 && bar.turnover>=0.0
        }){"Invalid OHLCV or turnover row in market source"}
        require(eq.all{it.dataProvider=="UPSTOX_HISTORICAL_CANDLE_V3"}) {
            "ML training accepts only Upstox Historical Candle V3 rows. NSE MCP data is informational/display-only and is not a permitted training source."
        }
        require(eq.groupBy{it.isin to it.session}.values.none{it.size>1}){"Duplicate ISIN/session rows must be reconciled"}
        val sessions=eq.map{it.session}.distinct().sorted()
        val rawRows=mutableListOf<RawRow>()
        eq.groupBy{it.isin}.values.forEach { group ->
            val byDate=group.associateBy{it.session}
            val close=sessions.map{byDate[it]?.close?:Double.NaN}
            val open=sessions.map{byDate[it]?.open?:Double.NaN}
            val high=sessions.map{byDate[it]?.high?:Double.NaN}
            val low=sessions.map{byDate[it]?.low?:Double.NaN}
            val volume=sessions.map{byDate[it]?.volume?:Double.NaN}
            val turnover=sessions.map{byDate[it]?.turnover?:Double.NaN}
            val ret1=sessions.indices.map{i->if(i==0)Double.NaN else ratio(close[i],close[i-1])}
            fun lagReturn(n:Int)=sessions.indices.map{i->if(i<n)Double.NaN else ratio(close[i],close[i-n])}
            val ret3=lagReturn(3);val ret5=lagReturn(5);val ret10=lagReturn(10);val ret20=lagReturn(20);val ret60=lagReturn(60)
            val volMedian=sessions.indices.map{i->windowMedian(volume,i,20,10)}
            val turnMedian=sessions.indices.map{i->windowMedian(turnover,i,20,10)}
            val relVol=volume.indices.map{i->if(volMedian[i]>0)volume[i]/volMedian[i] else Double.NaN}
            val relTurn=turnover.indices.map{i->if(turnMedian[i]>0)turnover[i]/turnMedian[i] else Double.NaN}
            val priorHigh=sessions.indices.map{i->windowMax(high,i,20,10)}
            val breakout=sessions.indices.map{i->if(close[i].isFinite()&&priorHigh[i].isFinite())if(close[i]>priorHigh[i])1.0 else 0.0 else Double.NaN}
            val closeLoc=sessions.indices.map{i->val range=high[i]-low[i];if(range.isFinite()&&abs(range)>EPS)((close[i]-low[i])-(high[i]-close[i]))/range else Double.NaN}

            val delta=sessions.indices.map{i->if(i==0||!close[i].isFinite()||!close[i-1].isFinite())Double.NaN else close[i]-close[i-1]}
            val gains=delta.map{if(it.isFinite())max(it,0.0)else Double.NaN}
            val losses=delta.map{if(it.isFinite())max(-it,0.0)else Double.NaN}
            val avgGain=ema(gains,1.0/14.0,14);val avgLoss=ema(losses,1.0/14.0,14)
            val rsi=sessions.indices.map{i->
                val g=avgGain[i];val l=avgLoss[i]
                when{!g.isFinite()||!l.isFinite()->Double.NaN;l<EPS&&g>EPS->100.0;l<EPS&&g<EPS->50.0;else->100.0-100.0/(1.0+g/l)}
            }
            val ema12=ema(close,2.0/13.0,12);val ema26=ema(close,2.0/27.0,26)
            val macd=sessions.indices.map{i->if(ema12[i].isFinite()&&ema26[i].isFinite())ema12[i]-ema26[i] else Double.NaN}
            val signal=ema(macd,2.0/10.0,9)
            val macdHist=sessions.indices.map{i->if(macd[i].isFinite()&&signal[i].isFinite())macd[i]-signal[i] else Double.NaN}
            val tr=sessions.indices.map{i->
                if(i==0||!high[i].isFinite()||!low[i].isFinite()||!close[i-1].isFinite())Double.NaN
                else max(high[i]-low[i],max(abs(high[i]-close[i-1]),abs(low[i]-close[i-1])))
            }
            val atr=ema(tr,1.0/14.0,14)
            val atrPct=sessions.indices.map{i->if(atr[i].isFinite()&&close[i]>0)atr[i]/close[i] else Double.NaN}
            val bb=sessions.indices.map{i->
                if(i<19)Double.NaN else {val w=close.subList(i-19,i+1);if(w.any{!it.isFinite()})Double.NaN else {val s=std(w);if(s.isFinite()&&s>EPS)(close[i]-mean(w))/s else Double.NaN}}
            }
            val stochastic=sessions.indices.map{i->
                if(i<13)Double.NaN else {val hh=high.subList(i-13,i+1).filter{it.isFinite()};val ll=low.subList(i-13,i+1).filter{it.isFinite()}
                    if(hh.size<14||ll.size<14)Double.NaN else {val h=hh.maxOrNull()!!;val l=ll.minOrNull()!!;if(h-l<EPS)Double.NaN else (close[i]-l)/(h-l)*100.0}}
            }
            var obv=0.0
            val obvSeries=mutableListOf<Double>()
            sessions.indices.forEach{i->
                if(i>0&&delta[i].isFinite()&&volume[i].isFinite())obv+=when{delta[i]>0->volume[i];delta[i]<0->-volume[i];else->0.0}
                obvSeries+=obv
            }
            val obvTrend=sessions.indices.map{i->
                if(i<20)Double.NaN else {
                    val v=volume.subList(i-19,i+1).filter{it.isFinite()}
                    val denominator=if(v.size>=15)v.sum() else Double.NaN
                    if(denominator>EPS)(obvSeries[i]-obvSeries[i-20])/denominator else Double.NaN
                }
            }
            sessions.forEachIndexed{i,date->
                val bar=byDate[date]?:return@forEachIndexed
                val next=if(i+1<sessions.size)byDate[sessions[i+1]] else null
                val target=if(next!=null&&next.open>0&&next.close>0)ratio(next.close,next.open) else Double.NaN
                val x=doubleArrayOf(ret1[i],ret3[i],ret5[i],ret10[i],ret20[i],ret60[i],relVol[i],relTurn[i],
                    breakout[i],closeLoc[i],rsi[i],macdHist[i],atrPct[i],bb[i],stochastic[i],obvTrend[i],
                    Double.NaN,Double.NaN,Double.NaN)
                rawRows+=RawRow(bar,x,target.takeIf{it.isFinite()},ret1[i],ret5[i])
            }
        }
        // Context features may use only rows with the same verified historical
        // source-use evidence required for training. An adjusted price series by
        // itself does not grant permission to influence model inputs.
        val adjustedContextRows=rawRows.filter{
            it.bar.corporateActionAdjusted &&
                it.bar.dataRightsVerified &&
                !it.bar.dataRightsEvidenceReference.isNullOrBlank()
        }
        val marketRet5=adjustedContextRows.groupBy{it.bar.session}.mapValues{(_,rows)->median(rows.map{it.ret5})}
        val marketRet1=adjustedContextRows.groupBy{it.bar.session}.mapValues{(_,rows)->median(rows.map{it.ret1})}
        val marketVolByDate=mutableMapOf<String,Double>()
        sessions.forEachIndexed{i,date->
            val w=sessions.subList(max(0,i-19),i+1).mapNotNull{marketRet1[it]?.takeIf{v->v.isFinite()}}
            marketVolByDate[date]=if(w.size>=15)std(w) else Double.NaN
        }
        val capRet=adjustedContextRows.filter{it.bar.pitSmallMid&&it.bar.marketCapClass in listOf("Small Cap","Mid Cap")}
            .groupBy{it.bar.session to it.bar.marketCapClass}
            .mapValues{(_,rows)->median(rows.map{it.ret5})}
        return rawRows.asSequence().filter{it.bar.pitSmallMid&&it.bar.corporateActionAdjusted&&it.bar.dataRightsVerified&&
                !it.bar.dataRightsEvidenceReference.isNullOrBlank()&&it.bar.marketCapClass in listOf("Small Cap","Mid Cap")}
            .map{row->
                val x=row.x.copyOf()
                x[16]=marketRet5[row.bar.session]?:Double.NaN
                x[17]=capRet[row.bar.session to row.bar.marketCapClass]?:Double.NaN
                x[18]=marketVolByDate[row.bar.session]?:Double.NaN
                MlObservation(row.bar.session,row.bar.symbol,row.bar.isin,x,row.target,
                    row.bar.dataRightsVerified,row.bar.dataRightsEvidenceReference,
                    row.bar.pitSmallMid,row.bar.corporateActionAdjusted,row.bar.marketCapClass,row.bar.dataProvider)
            }
            // Preserve eligible session rows in the feature panel, including rows
            // whose indicators are temporarily incomplete after a security-level gap.
            // The 75% feature-coverage gate is enforced at training admission below.
            .sortedWith(compareBy<MlObservation>{it.session}.thenBy{it.isin})
            .toList()
    }

    private data class Prepared(val train:Array<DoubleArray>,val test:Array<DoubleArray>)
    private fun prepare(train:List<MlObservation>,test:List<MlObservation>):Prepared {
        val medians=DoubleArray(FEATURE_COUNT){j->median(train.map{it.x[j]}) .takeIf{it.isFinite()}?:0.0}
        fun clean(rows:List<MlObservation>)=Array(rows.size){i->DoubleArray(FEATURE_COUNT){j->rows[i].x[j].takeIf{it.isFinite()}?:medians[j]}}
        return Prepared(clean(train),clean(test))
    }
    private interface Regressor { fun fit(x:Array<DoubleArray>,y:DoubleArray); fun predict(x:DoubleArray):Double }
    private fun solve(a:Array<DoubleArray>):DoubleArray {
        val n=a.size
        for(i in 0 until n){
            var pivot=i
            for(r in i+1 until n)if(abs(a[r][i])>abs(a[pivot][i]))pivot=r
            val tmp=a[i];a[i]=a[pivot];a[pivot]=tmp
            if(abs(a[i][i])<1e-12)continue
            val d=a[i][i];for(c in i until n+1)a[i][c]/=d
            for(r in 0 until n)if(r!=i){val q=a[r][i];for(c in i until n+1)a[r][c]-=q*a[i][c]}
        }
        return DoubleArray(n){a[it][n]}
    }
    private class Ridge:Regressor {
        private var means=DoubleArray(0);private var scales=DoubleArray(0);private var beta=DoubleArray(0)
        override fun fit(x:Array<DoubleArray>,y:DoubleArray) {
            val p=x[0].size
            means=DoubleArray(p){j->x.map{it[j]}.average()}
            scales=DoubleArray(p){j->max(1e-8,sqrt(x.map{(it[j]-means[j]).pow(2)}.average()))}
            val z=Array(x.size){i->DoubleArray(p+1){j->if(j==p)1.0 else (x[i][j]-means[j])/scales[j]}}
            val a=Array(p+1){i->DoubleArray(p+2){j->
                when{j==p+1->z.indices.sumOf{k->z[k][i]*y[k]}
                    else->z.indices.sumOf{k->z[k][i]*z[k][j]}+if(i==j&&i<p)10.0 else 0.0}
            }}
            beta=solve(a)
        }
        override fun predict(x:DoubleArray):Double=if(beta.isEmpty())Double.NaN else
            (0 until beta.size-1).sumOf{j->beta[j]*(x[j]-means[j])/scales[j]}+beta.last()
    }
    private data class TreeNode(val feature:Int=-1,val threshold:Double=0.0,val value:Double=0.0,val left:TreeNode?=null,val right:TreeNode?=null)
    private class RegressionTree(
        private val maxDepth:Int,private val maxLeaves:Int,private val minLeaf:Int,
        private val maxFeaturesFraction:Double,private val mode:Int,private val seed:Int,
        private val l2:Double=0.0
    ) {
        private lateinit var x:Array<DoubleArray>;private lateinit var y:DoubleArray
        private val random=java.util.Random(seed.toLong());private var leaves=1
        fun fit(features:Array<DoubleArray>,target:DoubleArray):TreeNode {
            x=features;y=target;leaves=1
            return build(IntArray(y.size){it},0)
        }
        private fun value(ids:IntArray):Double=ids.sumOf{y[it]}/(ids.size+l2)
        private fun build(ids:IntArray,depth:Int):TreeNode {
            val leafValue=value(ids)
            if(depth>=maxDepth||ids.size<2*minLeaf||leaves>=maxLeaves)return TreeNode(value=leafValue)
            val p=x[0].size
            val featureCount=max(1,ceil(p*maxFeaturesFraction).toInt())
            val features=(0 until p).toList().shuffled(random).take(featureCount)
            var bestFeature=-1
            var bestCut=0.0
            var bestLoss=Double.POSITIVE_INFINITY
            for(f in features) {
                val pairs=ids.map{x[it][f] to it}.filter{it.first.isFinite()}.sortedBy{it.first}
                if(pairs.size<2)continue
                val distinct=pairs.map{it.first}.distinct()
                if(distinct.size<2)continue
                val thresholds=if(mode==0) {
                    listOf(distinct.first()+random.nextDouble()*(distinct.last()-distinct.first()))
                } else {
                    val bins=if(mode==1)min(24,distinct.size-1) else min(32,distinct.size-1)
                    (1..bins).map{q->
                        val index=(q*(distinct.size-1)/(bins+1)).coerceIn(0,distinct.size-2)
                        (distinct[index]+distinct[index+1])/2.0
                    }.distinct()
                }
                val prefixSum=DoubleArray(pairs.size+1)
                val prefixSq=DoubleArray(pairs.size+1)
                for(i in pairs.indices) {
                    val target=y[pairs[i].second]
                    prefixSum[i+1]=prefixSum[i]+target
                    prefixSq[i+1]=prefixSq[i]+target*target
                }
                val totalSum=prefixSum.last()
                val totalSq=prefixSq.last()
                for(cut in thresholds) {
                    var lo=0
                    var hi=pairs.size
                    while(lo<hi) {
                        val mid=(lo+hi) ushr 1
                        if(pairs[mid].first<=cut)lo=mid+1 else hi=mid
                    }
                    val leftCount=lo
                    val rightCount=pairs.size-leftCount
                    if(leftCount<minLeaf||rightCount<minLeaf)continue
                    val leftSum=prefixSum[leftCount]
                    val rightSum=totalSum-leftSum
                    val loss=prefixSq[leftCount]-leftSum*leftSum/(leftCount+l2)+
                        (totalSq-prefixSq[leftCount])-rightSum*rightSum/(rightCount+l2)
                    if(loss<bestLoss){bestLoss=loss;bestFeature=f;bestCut=cut}
                }
            }
            if(bestFeature<0)return TreeNode(value=leafValue)
            val left=ids.filter{x[it][bestFeature]<=bestCut}.toIntArray()
            val right=ids.filter{x[it][bestFeature]>bestCut}.toIntArray()
            if(left.size<minLeaf||right.size<minLeaf)return TreeNode(value=leafValue)
            leaves++
            return TreeNode(bestFeature,bestCut,leafValue,build(left,depth+1),build(right,depth+1))
        }
        fun predict(root:TreeNode,row:DoubleArray):Double {
            var n=root
            while(n.feature>=0){n=if(row[n.feature]<=n.threshold)n.left!! else n.right!!}
            return n.value
        }
    }
    private class Forest(private val trees:Int,private val mode:Int,private val seed:Int):Regressor {
        private val roots=mutableListOf<Pair<RegressionTree,TreeNode>>()
        override fun fit(x:Array<DoubleArray>,y:DoubleArray) {
            roots.clear();val rnd=java.util.Random(seed.toLong())
            repeat(trees) { t->
                val sample=if(mode==1)IntArray(x.size){rnd.nextInt(x.size)} else IntArray(x.size){it}
                val tx=Array(sample.size){x[sample[it]]};val ty=DoubleArray(sample.size){y[sample[it]]}
                val tree=RegressionTree(12,31,5,0.8,mode,seed+t)
                roots+=tree to tree.fit(tx,ty)
            }
        }
        override fun predict(x:DoubleArray):Double=if(roots.isEmpty())Double.NaN else roots.map{it.first.predict(it.second,x)}.average()
    }
    private class HistogramBoost:Regressor {
        private var base=0.0
        private val trees=mutableListOf<Pair<RegressionTree,TreeNode>>()
        override fun fit(x:Array<DoubleArray>,y:DoubleArray) {
            trees.clear();base=y.average()
            var residual=DoubleArray(y.size){y[it]-base}
            repeat(80){t->
                val tree=RegressionTree(12,15,5,1.0,2,9137+t,2.0)
                val root=tree.fit(x,residual);trees+=tree to root
                residual=DoubleArray(residual.size){i->residual[i]-0.05*tree.predict(root,x[i])}
            }
        }
        override fun predict(x:DoubleArray)=base+trees.sumOf{0.05*it.first.predict(it.second,x)}
    }
    private fun models(seed:Int)=listOf<Regressor>(Ridge(),Forest(100,0,seed),Forest(100,1,seed+1),HistogramBoost())
    private fun percentile(scores:List<Double>):List<Double> {
        val valid=scores.indices.filter{scores[it].isFinite()}
        if(valid.isEmpty())return List(scores.size){Double.NaN}
        val sorted=valid.sortedBy{scores[it]}
        val result=MutableList(scores.size){Double.NaN}
        var start=0
        while(start<sorted.size){
            var end=start
            while(end+1<sorted.size&&scores[sorted[end+1]]==scores[sorted[start]])end++
            val rank=((start+1)+(end+1))/2.0/sorted.size
            for(k in start..end)result[sorted[k]]=rank
            start=end+1
        }
        return result
    }
    private data class Scores(val perModel:List<List<Double>>)
    private fun fitModels(train:List<MlObservation>,test:List<MlObservation>,seed:Int):Scores {
        val prepared=prepare(train,test)
        val y=DoubleArray(train.size){train[it].target!!}
        val predictions=models(seed).map{model->
            model.fit(prepared.train,y)
            test.indices.map{i->model.predict(prepared.test[i])}
        }
        return Scores(predictions)
    }
    private fun rankSubset(scores:Scores,indices:List<Int>):List<Double> {
        val perModelRanks=scores.perModel.map{raw->percentile(indices.map{raw[it]})}
        return indices.indices.map{i->
            val ranks=perModelRanks.map{it[i]}.filter{it.isFinite()}
            if(ranks.isEmpty())Double.NaN else ranks.average()
        }
    }
    private fun scoreDate(rows:List<MlObservation>,ensembleRanks:List<Double>,k:Int=5):MlFoldReport {
        val chosen=rows.indices.filter{ensembleRanks[it].isFinite()}
            .sortedByDescending{ensembleRanks[it]}.take(k)
        val selected=chosen.mapNotNull{rows[it].target}
        val baseline=rows.indices.sortedByDescending{
            rows[it].x[2].takeIf{v->v.isFinite()}?:Double.NEGATIVE_INFINITY
        }.take(k).mapNotNull{rows[it].target}
        return MlFoldReport(0,1,selected.size,
            if(selected.isEmpty())Double.NaN else selected.average()*100.0,
            if(selected.isEmpty())Double.NaN else selected.count{it>0}.toDouble()/selected.size*100.0,
            if(baseline.isEmpty())Double.NaN else baseline.average()*100.0)
    }

    private fun boundedTrainingRows(rows:List<MlObservation>,seed:Int):List<MlObservation> {
        if(rows.size<=MAX_TRAIN_ROWS)return rows
        // Deterministic, evenly spaced sample preserves coverage from every part
        // of the rolling window without allocating a second enormous training set.
        val stride=rows.size.toDouble()/MAX_TRAIN_ROWS
        return List(MAX_TRAIN_ROWS){i->rows[floor(i*stride).toInt().coerceAtMost(rows.lastIndex)]}
    }

    /** Chronological validation ranks independently inside every test session. */
    fun trainAndRank(observations:List<MlObservation>,seed:Int=42):MlTrainingReport {
        val eligible=observations.filter{it.x.size==FEATURE_COUNT&&it.x.count{v->v.isFinite()}>=MIN_FEATURES&&
                it.dataRightsVerified&&!it.dataRightsEvidenceReference.isNullOrBlank()&&it.pitSmallMid&&
                it.corporateActionAdjusted&&it.marketCapClass in listOf("Small Cap","Mid Cap")&&
                it.dataProvider=="UPSTOX_HISTORICAL_CANDLE_V3"&&
                it.isin.matches(Regex("INE[A-Z0-9]{9}"))}
            .sortedWith(compareBy<MlObservation>{it.session}.thenBy{it.isin})
        val dates=eligible.map{it.session}.distinct().sorted()
        val labelled=eligible.filter{it.target?.isFinite()==true}
        val blockers=mutableListOf<String>()
        if(dates.size<145)blockers+="Need 120 training + 5 embargo + 20 test sessions; feature sessions found ${dates.size}"
        if(labelled.isEmpty())blockers+="No eligible labelled observations"
        if(blockers.isNotEmpty())return MlTrainingReport(false,blockers,emptyList(),emptyList(),names,
            false,listOf("Research promotion is never automatic; locked holdout, costs and rights review remain separate gates"))
        val candidateStarts=(125 until dates.size step 20).toList()
        val starts=if(candidateStarts.size<=6)candidateStarts else
            (0 until 6).map{i->candidateStarts[i*(candidateStarts.size-1)/5]}.distinct()
        val foldReports=mutableListOf<MlFoldReport>()
        for(start in starts) {
            val trainEnd=start-5
            val trainDates=dates.subList(max(0,trainEnd-500),trainEnd).toSet()
            val testDateList=dates.subList(start,min(dates.size,start+20))
            if(trainDates.size<120||testDateList.size<20)continue
            val train=labelled.filter{it.session in trainDates}
            val test=labelled.filter{it.session in testDateList}
            val actualTrainSessions=train.map{it.session}.distinct().size
            val actualTestSessions=test.map{it.session}.distinct().size
            if(actualTrainSessions<120||actualTestSessions<20)continue
            val boundedTrain=boundedTrainingRows(train,seed+foldReports.size)
            val foldScores=fitModels(boundedTrain,test,seed+foldReports.size*31)
            val perDate=test.groupBy{it.session}.toSortedMap().map{(date,day)->
                val indices=test.indices.filter{test[it].session==date}
                val dayRanks=rankSubset(foldScores,indices)
                scoreDate(day,dayRanks)
            }
            val returns=perDate.map{it.meanTopFiveReturnPct}.filter{it.isFinite()}
            val hits=perDate.map{it.hitRatePct}.filter{it.isFinite()}
            val baseline=perDate.map{it.baselineReturnPct}.filter{it.isFinite()}
            foldReports+=MlFoldReport(actualTrainSessions,actualTestSessions,perDate.sumOf{it.selected},
                if(returns.isEmpty())Double.NaN else returns.average(),
                if(hits.isEmpty())Double.NaN else hits.average(),
                if(baseline.isEmpty())Double.NaN else baseline.average())
        }
        // The newest feature session may be unlabeled. Never derive the forecast
        // date from labelled rows, otherwise the model forecasts yesterday again.
        val latestDate=dates.last()
        val latest=eligible.filter{it.session==latestDate}
        val latestTrainDates=dates.filter{it<latestDate}.dropLast(5).takeLast(500).toSet()
        val latestTrain=boundedTrainingRows(labelled.filter{it.session in latestTrainDates},seed+999)
        val candidates=if(latestTrain.map{it.session}.distinct().size>=120&&latest.isNotEmpty()) {
            val scores=fitModels(latestTrain,latest,seed+9999)
            val ranked=scores.perModel.map{percentile(it)}
            val ensemble=latest.indices.map{i->
                val values=ranked.map{it[i]}.filter{it.isFinite()}
                if(values.isEmpty())Double.NaN else values.average()
            }
            latest.indices.filter{ensemble[it].isFinite()}
                .sortedByDescending{ensemble[it]}.take(5).map{i->
                    MlCandidate(latest[i].session,latest[i].symbol,latest[i].isin,ensemble[i],
                        names.mapIndexedNotNull{m,name->ranked[m][i].takeIf{it.isFinite()}?.let{name to it}}.toMap())
                }
        } else emptyList()
        val trainingSucceeded=foldReports.isNotEmpty()
        val promotionBlockers=mutableListOf<String>()
        if(foldReports.sumOf{it.testSessions}<60)promotionBlockers+="Fewer than 60 chronological out-of-sample sessions"
        promotionBlockers+="Audited point-in-time AMFI Small/Mid membership and historical security-identity crosswalk are not independently certified"
        promotionBlockers+="Complete corporate-action coverage and adjustment evidence are not independently certified"
        promotionBlockers+="Locked chronological holdout has not been independently passed"
        promotionBlockers+="Realistic Indian brokerage, taxes, spread, slippage and market-impact validation has not been passed"
        promotionBlockers+="Written source/data-use rights evidence must be verified before promotion"
        return MlTrainingReport(trainingSucceeded,
            if(trainingSucceeded)emptyList() else listOf("No valid chronological fold could be fitted"),
            foldReports,candidates,names,false,promotionBlockers)
    }
}
