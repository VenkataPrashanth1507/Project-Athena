package com.athena.android

import kotlin.math.*

/** Fully local, deterministic tabular research engine. No network or cloud dependencies. */
data class MlBar(val session:String,val symbol:String,val isin:String,val open:Double,val high:Double,val low:Double,val close:Double,val volume:Double,val turnover:Double=close*volume,val nextOpen:Double?=null,val nextClose:Double?=null,val pitSmallMid:Boolean=false,val corporateActionAdjusted:Boolean=false)
data class MlObservation(val session:String,val symbol:String,val isin:String,val x:DoubleArray,val target:Double?)
data class MlCandidate(val session:String,val symbol:String,val isin:String,val ensemblePercentile:Double,val modelPercentiles:Map<String,Double>)
data class MlFoldReport(val trainSessions:Int,val testSessions:Int,val selected:Int,val meanTopFiveReturnPct:Double,val hitRatePct:Double,val baselineReturnPct:Double)
data class MlTrainingReport(val trained:Boolean,val blockers:List<String>,val folds:List<MlFoldReport>,val latestCandidates:List<MlCandidate>,val modelNames:List<String>)

object AthenaOnDeviceMl {
    private const val EPS=1e-10
    private fun mean(v:List<Double>)=if(v.isEmpty()) Double.NaN else v.average()
    private fun sd(v:List<Double>):Double { if(v.size<2)return 0.0; val m=v.average();return sqrt(v.sumOf{(it-m).pow(2)}/v.size) }
    private fun pct(a:Double,b:Double)=if(abs(b)<EPS) Double.NaN else a/b-1.0
    private fun safe(v:Double)=if(v.isFinite())v else Double.NaN
    private fun rolling(values:List<Double>,n:Int,fn:(List<Double>)->Double):List<Double> =
        values.indices.map { i -> if(i+1<n) Double.NaN else safe(fn(values.subList(i-n+1,i+1))) }

    /** Session-aligned 19-feature builder. Labels use next session open-to-close. */
    fun build(bars:List<MlBar>):List<MlObservation> {
        val out=mutableListOf<MlObservation>()
        bars.groupBy{it.isin}.values.forEach { raw ->
            val b=raw.sortedBy{it.session}
            if(b.size<61)return@forEach
            val closes=b.map{it.close}; val highs=b.map{it.high}; val lows=b.map{it.low}; val vols=b.map{it.volume}; val turns=b.map{it.turnover}
            val returns=closes.indices.map{i->if(i==0)Double.NaN else pct(closes[i],closes[i-1])}
            val ret: (Int) -> List<Double> = { n -> rolling(closes,n){w->pct(w.last(),w.first())} }
            val r1=returns; val r3=ret(4); val r5=ret(6); val r10=ret(11); val r20=ret(21); val r60=ret(61)
            val relVol=vols.indices.map{i->if(i<20)Double.NaN else vols[i]/max(EPS,mean(vols.subList(i-20,i)))}
            val relTurn=turns.indices.map{i->if(i<20)Double.NaN else turns[i]/max(EPS,mean(turns.subList(i-20,i)))}
            val breakout=closes.indices.map{i->if(i<20)Double.NaN else pct(closes[i],highs.subList(i-20,i).maxOrNull()?:Double.NaN)}
            val closeLoc=b.indices.map{i->val range=highs[i]-lows[i];if(abs(range)<EPS)Double.NaN else (closes[i]-lows[i])/range}
            val rsi=rolling(closes,15){w->val d=w.zipWithNext{a,z->z-a};val gains=d.filter{it>0};val losses=d.filter{it<0}.map{abs(it)};val avgG=mean(gains);val avgL=mean(losses);if(avgL<EPS)100.0 else 100.0-100.0/(1.0+avgG/avgL)}
            val macd=b.indices.map{i->if(i<34)Double.NaN else ema(closes.subList(0,i+1),12).last()-ema(closes.subList(0,i+1),26).last()-ema(closes.subList(0,i+1).map{it},9).last()*0.0}
            val tr=b.indices.map{i->if(i==0)highs[i]-lows[i] else max(highs[i]-lows[i],max(abs(highs[i]-closes[i-1]),abs(lows[i]-closes[i-1])))}
            val atr=rolling(tr,14){it.average()}
            val atrPct=atr.indices.map{i->if(i>=b.size)Double.NaN else atr[i]/max(EPS,closes[i])}
            val bb=closes.indices.map{i->if(i<20)Double.NaN else {val w=closes.subList(i-19,i+1);(closes[i]-w.average())/max(EPS,sd(w))}}
            val stoch=closes.indices.map{i->if(i<14)Double.NaN else {val hh=highs.subList(i-13,i+1).maxOrNull()!!;val ll=lows.subList(i-13,i+1).minOrNull()!!;if(hh==ll)Double.NaN else (closes[i]-ll)/(hh-ll)}}
            val obv=mutableListOf<Double>();var running=0.0
            for(i in b.indices){if(i>0)running+=when{closes[i]>closes[i-1]->vols[i];closes[i]<closes[i-1]->-vols[i];else->0.0};obv+=running}
            val obvTrend=rolling(obv,20){w->pct(w.last(),max(EPS,abs(w.first())))}
            for(i in b.indices) {
                val f=doubleArrayOf(r1[i],r3[i],r5[i],r10[i],r20[i],r60[i],relVol[i],relTurn[i],breakout[i],closeLoc[i],rsi[i],macd[i],atrPct[i],bb[i],stoch[i],obvTrend[i],Double.NaN,Double.NaN,Double.NaN)
                val target=if(i+1<b.size&&b[i+1].open>0)pct(b[i+1].nextClose?:b[i+1].close,b[i+1].nextOpen?:b[i+1].open) else null
                if(b[i].pitSmallMid&&b[i].corporateActionAdjusted&&f.count{it.isFinite()}>=ceil(19*.75).toInt())
                    out+=MlObservation(b[i].session,b[i].symbol,b[i].isin,f,target)
            }
        }
        // Broad-market and cap-bucket proxies are computed cross-sectionally per date.
        val byDate=out.groupBy{it.session}
        val enriched=mutableListOf<MlObservation>()
        byDate.forEach { (date,rows) ->
            val all=rows.mapNotNull{it.x.getOrNull(4)?.takeIf{v->v.isFinite()}}
            val market=mean(all)
            rows.forEach { o-> val x=o.x.copyOf();x[16]=market;x[17]=market;x[18]=sd(all);enriched+=o.copy(x=x) }
        }
        return enriched.sortedWith(compareBy<MlObservation>{it.session}.thenBy{it.isin})
    }

    private fun ema(x:List<Double>,period:Int):List<Double>{if(x.isEmpty())return emptyList();val a=2.0/(period+1);val o=mutableListOf(x.first());for(i in 1 until x.size)o+=a*x[i]+(1-a)*o.last();return o}

    private interface Regressor { fun fit(x:Array<DoubleArray>,y:DoubleArray); fun predict(x:DoubleArray):Double }

    private class Ridge:Regressor {
        private var mu=DoubleArray(0);private var scale=DoubleArray(0);private var beta=DoubleArray(0)
        override fun fit(x:Array<DoubleArray>,y:DoubleArray){val p=x[0].size;mu=DoubleArray(p){j->mean(x.map{it[j].takeIf{v->v.isFinite()}?:0.0})};scale=DoubleArray(p){j->max(1e-6,sd(x.map{it[j].takeIf{v->v.isFinite()}?:mu[j]}))};val z=x.map{r->DoubleArray(p+1){j->if(j==p)1.0 else ((r[j].takeIf{it.isFinite()}?:mu[j])-mu[j])/scale[j]}};val a=Array(p+1){i->DoubleArray(p+2){j->if(j==p+1)z.indices.sumOf{k->z[k][i]*y[k]} else z.indices.sumOf{k->z[k][i]*z[k][j]}+(if(i==j)10.0 else 0.0)}};beta=solve(a)}
        override fun predict(x:DoubleArray)=if(beta.isEmpty())Double.NaN else (0 until beta.size-1).sumOf{j->beta[j]*((x[j].takeIf{it.isFinite()}?:mu[j])-mu[j])/scale[j]}+beta.last()
    }
    private fun solve(a:Array<DoubleArray>):DoubleArray{val n=a.size;for(i in 0 until n){var pivot=i;for(r in i+1 until n)if(abs(a[r][i])>abs(a[pivot][i]))pivot=r;val t=a[i];a[i]=a[pivot];a[pivot]=t;if(abs(a[i][i])<1e-12)continue;val d=a[i][i];for(c in i until n+1)a[i][c]/=d;for(r in 0 until n)if(r!=i){val q=a[r][i];for(c in i until n+1)a[r][c]-=q*a[i][c]}};return DoubleArray(n){a[it][n]}}

    private class Forest(private val trees:Int,private val extra:Boolean,private val seed:Int):Regressor {
        private data class Node(val feature:Int=-1,val threshold:Double=0.0,val value:Double=0.0,val left:Node?=null,val right:Node?=null)
        private val roots=mutableListOf<Node>()
        override fun fit(x:Array<DoubleArray>,y:DoubleArray){roots.clear();val rnd=java.util.Random(seed.toLong());repeat(trees){val ids=IntArray(x.size){rnd.nextInt(x.size)};roots+=build(x,y,ids,0,rnd)}}
        private fun build(x:Array<DoubleArray>,y:DoubleArray,ids:IntArray,depth:Int,r:java.util.Random):Node {val vals=ids.map{y[it]};val m=vals.average();if(depth>=10||ids.size<10||sd(vals)<1e-8)return Node(value=m);val features=(0 until x[0].size).sortedBy { r.nextInt() }.take(max(1,sqrt(x[0].size.toDouble()).toInt()));var best=-1;var cut=0.0;var loss=Double.POSITIVE_INFINITY
            for(f in features){val values=ids.map{x[it][f]}.filter{it.isFinite()}.distinct().sorted();if(values.size<2)continue;val threshold=if(extra){values.first()+r.nextDouble()*(values.last()-values.first())}else values[values.size/2];val l=ids.filter{x[it][f].isFinite()&&x[it][f]<=threshold};val rr=ids.filter{x[it][f].isFinite()&&x[it][f]>threshold};if(l.size<4||rr.size<4)continue;val lm=l.map{y[it]}.average();val rm=rr.map{y[it]}.average();val e=l.sumOf{(y[it]-lm).pow(2)}+rr.sumOf{(y[it]-rm).pow(2)};if(e<loss){loss=e;best=f;cut=threshold}}
            if(best<0)return Node(value=m);val l=ids.filter{x[it][best].isFinite()&&x[it][best]<=cut}.toIntArray();val rr=ids.filter{x[it][best].isFinite()&&x[it][best]>cut}.toIntArray();return Node(best,cut,m,build(x,y,l,depth+1,r),build(x,y,rr,depth+1,r))}
        override fun predict(x:DoubleArray):Double {fun go(n:Node):Double{if(n.feature<0)return n.value;return go(if(x[n.feature].isFinite()&&x[n.feature]<=n.threshold)n.left!! else n.right!!)};return if(roots.isEmpty())Double.NaN else roots.map{go(it)}.average()}
    }

    private class HistBoost:Regressor {
        private data class Stump(val f:Int,val cut:Double,val left:Double,val right:Double)
        private var base=0.0;private val stumps=mutableListOf<Stump>()
        override fun fit(x:Array<DoubleArray>,y:DoubleArray){stumps.clear();base=y.average();var residual=y.map{it-base}.toDoubleArray();repeat(80){var best:Stump?=null;var loss=Double.POSITIVE_INFINITY;for(f in x[0].indices){val vals=x.map{it[f]}.filter{it.isFinite()}.distinct().sorted();if(vals.size<2)continue;val cuts=(1..min(15,vals.size-1)).map{vals[it*(vals.size-1)/min(15,vals.size-1)]};for(c in cuts){val l=x.indices.filter{x[it][f].isFinite()&&x[it][f]<=c};val r=x.indices.filter{x[it][f].isFinite()&&x[it][f]>c};if(l.size<5||r.size<5)continue;val lm=l.map{residual[it]}.average();val rm=r.map{residual[it]}.average();val e=l.sumOf{(residual[it]-lm).pow(2)}+r.sumOf{(residual[it]-rm).pow(2)};if(e<loss){loss=e;best=Stump(f,c,lm,rm)}}};val s=best?:return;stumps+=s;x.indices.forEach{i->residual[i]-=.05*(if(x[i][s.f].isFinite()&&x[i][s.f]<=s.cut)s.left else s.right)}}}
        override fun predict(x:DoubleArray):Double=base+stumps.sumOf{.05*(if(x[it.f].isFinite()&&x[it.f]<=it.cut)it.left else it.right)}
    }

    private fun models(seed:Int)=linkedMapOf<String,Regressor>("ridge" to Ridge(),"extra_trees" to Forest(100,true,seed),"random_forest" to Forest(100,false,seed+1),"hist_gradient_boosting" to HistBoost())
    private fun percentile(values:Map<String,Double>):Map<String,Double>{val s=values.filterValues{it.isFinite()}.entries.sortedBy{it.value};if(s.size==1)return mapOf(s[0].key to 1.0);return s.mapIndexed{i,e->e.key to i.toDouble()/(s.size-1)}.toMap()}
    private fun fitAndScore(train:List<MlObservation>,test:List<MlObservation>,seed:Int):Map<String,Map<String,Double>> {val names=models(seed);val x=train.map{it.x}.toTypedArray();val y=train.map{it.target!!}.toDoubleArray();val result=linkedMapOf<String,Map<String,Double>>();names.forEach{(name,m)->m.fit(x,y);result[name]=percentile(test.associate{it.isin to m.predict(it.x)})};return result}

    /** Walk-forward folds are ordered by exchange date with a five-session embargo. */
    fun trainAndRank(observations:List<MlObservation>,seed:Int=42):MlTrainingReport {
        val eligible=observations.filter{it.target?.isFinite()==true&&it.x.count{v->v.isFinite()}>=15}.sortedBy{it.session}
        val dates=eligible.map{it.session}.distinct().sorted()
        val blockers=mutableListOf<String>()
        if(dates.size<145)blockers+="Need at least 120 train + 5 embargo + 20 test exchange sessions; found ${dates.size}"
        if(eligible.isEmpty())blockers+="No eligible labelled observations"
        if(blockers.isNotEmpty())return MlTrainingReport(false,blockers,emptyList(),emptyList(),AthenaMlRequirements.ensembleModels)
        val folds=mutableListOf<MlFoldReport>();val testSize=max(20,(dates.size-125)/6);var start=125
        while(start<dates.size&&folds.size<6){val trainEnd=start-5;val trainDates=dates.subList(max(0,trainEnd-500),trainEnd);val testDates=dates.subList(start,min(dates.size,start+testSize));if(trainDates.size<120||testDates.size<20)break;val tr=eligible.filter{it.session in trainDates&&it.target!=null};val te=eligible.filter{it.session in testDates&&it.target!=null};if(te.isEmpty())break
            val scores=fitAndScore(tr,te,seed+folds.size);val avg=te.associate{row->row.isin to scores.values.mapNotNull{it[row.isin]}.average()};val chosen=avg.entries.sortedByDescending{it.value}.take(5).map{it.key}.toSet();val returns=te.filter{it.isin in chosen}.mapNotNull{it.target};val baseline=te.groupBy{it.session}.values.flatMap{d->d.sortedByDescending{it.x[0].takeIf{v->v.isFinite()}?:Double.NEGATIVE_INFINITY}.take(5)}.mapNotNull{it.target};folds+=MlFoldReport(trainDates.size,testDates.size,returns.size,if(returns.isEmpty())Double.NaN else returns.average()*100,if(returns.isEmpty())Double.NaN else returns.count{it>0}.toDouble()/returns.size*100,if(baseline.isEmpty())Double.NaN else baseline.average()*100);start+=testSize
        }
        val latest=dates.takeLast(1).toSet();val trainDates=dates.dropLast(6).takeLast(500);val train=eligible.filter{it.session in trainDates&&it.target!=null};val live=observations.filter{it.session in latest}.sortedBy{it.isin};val candidates=if(train.size>=120&&live.isNotEmpty()){val raw=models(seed+99).mapValues{(_,m)->m.fit(train.map{it.x}.toTypedArray(),train.map{it.target!!}.toDoubleArray());percentile(live.associate{it.isin to m.predict(it.x)})};val combined=live.associate{row->row.isin to raw.values.mapNotNull{modelScores->modelScores[row.isin]}.average()};combined.entries.sortedByDescending{it.value}.take(5).map{(isin,score)->val row=live.first{candidate->candidate.isin==isin};MlCandidate(row.session,row.symbol,isin,score,raw.mapValues{entry->entry.value[isin]?:Double.NaN})}}else emptyList()
        return MlTrainingReport(folds.size>=1,if(folds.size>=1)emptyList() else listOf("No valid chronological fold could be fitted"),folds,candidates,AthenaMlRequirements.ensembleModels)
    }
}
