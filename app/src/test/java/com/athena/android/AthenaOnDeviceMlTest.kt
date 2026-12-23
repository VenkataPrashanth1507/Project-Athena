package com.athena.android

import org.junit.Assert.*
import org.junit.Test
import java.time.LocalDate
import kotlin.random.Random
import kotlin.math.sin

class AthenaOnDeviceMlTest {
    private fun marketFixture(days:Int=80):List<MlBar> {
        val start=LocalDate.of(2024,1,1)
        val rows=mutableListOf<MlBar>()
        for(i in 0 until days) {
            for((symbol,bucket,offset) in listOf(Triple("SMALL","Small Cap",0.0),Triple("MID","Mid Cap",5.0))) {
                if(symbol=="SMALL"&&i==30)continue
                val close=100.0+offset+i*0.35+sin(i/4.0)
                val open=close*0.997
                rows+=MlBar(
                    session=start.plusDays(i.toLong()).toString(),symbol=symbol,
                    isin=if(symbol=="SMALL")"INE000000001" else "INE000000002",
                    open=open,high=close*1.015,low=close*0.985,close=close,
                    volume=10000.0+i*37.0,turnover=close*(10000.0+i*37.0),
                    marketCapClass=bucket,pitSmallMid=true,corporateActionAdjusted=true,
                    dataRightsVerified=true,dataRightsEvidenceReference="SYNTHETIC-TEST-AUTHORIZATION",
                    dataProvider="UPSTOX_HISTORICAL_CANDLE_V3"
                )
            }
        }
        return rows
    }

    @Test fun featuresUseSharedSessionsAndNextSessionOpenToCloseTarget() {
        val bars=marketFixture()
        val observations=AthenaOnDeviceMl.build(bars)
        val start=LocalDate.of(2024,1,1)
        val missingSecurityDay=start.plusDays(31).toString()
        val afterGap=observations.first{it.isin=="INE000000001"&&it.session==missingSecurityDay}
        assertTrue("Missing prior exchange session must remain missing",afterGap.x[0].isNaN())
        assertTrue("Longer lag must use shared exchange calendar",afterGap.x[1].isFinite())
        assertTrue("Bollinger requires all 20 exchange sessions",afterGap.x[13].isNaN())

        val day19=observations.first{it.isin=="INE000000001"&&it.session==start.plusDays(19).toString()}
        val day20=observations.first{it.isin=="INE000000001"&&it.session==start.plusDays(20).toString()}
        assertTrue("OBV trend must wait for 20 full sessions",day19.x[15].isNaN())
        assertTrue("OBV trend becomes available after 20 sessions",day20.x[15].isFinite())

        val targetDate=start.plusDays(65).toString()
        val targetRow=observations.first{it.isin=="INE000000001"&&it.session==targetDate}
        val nextBar=bars.first{it.isin==targetRow.isin&&it.session==start.plusDays(66).toString()}
        assertEquals(nextBar.close/nextBar.open-1.0,targetRow.target!!,1e-10)
        assertEquals(
            ((nextBar.close-nextBar.low)-(nextBar.high-nextBar.close))/(nextBar.high-nextBar.low),
            targetRow.x[9],1e-10
        )

        val latest=observations.first{it.isin=="INE000000001"&&it.session==start.plusDays(79).toString()}
        assertNull("Latest session has no future label",latest.target)
        assertTrue(latest.x[8]==0.0||latest.x[8]==1.0)
        assertTrue(latest.x[14].isFinite()&&latest.x[14] in 0.0..100.0)
        assertTrue(latest.x[16].isFinite())
        assertTrue(latest.x[17].isFinite())
        assertTrue(latest.x[18].isFinite())
    }

    @Test fun unadjustedRowsCannotContaminateMarketContextFeatures() {
        val base=marketFixture()
        val rawSplitRows=base.filter{it.symbol=="MID"}.map{row->
            val factor=if(row.session>=LocalDate.of(2024,1,1).plusDays(31).toString())2.0 else 1.0
            row.copy(
                symbol="UNADJUSTED",isin="INE000000003",
                open=row.open*factor,high=row.high*factor,low=row.low*factor,close=row.close*factor,
                turnover=row.turnover*factor,pitSmallMid=true,corporateActionAdjusted=false,
                dataRightsVerified=false,dataRightsEvidenceReference=null
            )
        }
        val session=LocalDate.of(2024,1,1).plusDays(31).toString()
        val expected=AthenaOnDeviceMl.build(base).first{it.isin=="INE000000002"&&it.session==session}
        val actual=AthenaOnDeviceMl.build(base+rawSplitRows).first{it.isin=="INE000000002"&&it.session==session}
        for(feature in 16..18)assertEquals(expected.x[feature],actual.x[feature],1e-12)
    }

    @Test fun unverifiedRowsCannotContaminateMarketContextFeatures() {
        val base=marketFixture()
        val unverifiedContextRows=(3..5).flatMap { id ->
            base.filter{it.symbol=="MID"}.map{row->
                val day=LocalDate.parse(row.session).dayOfYear
                val factor=if(day>=40)1.8 else 1.0
                row.copy(
                    symbol="UNVERIFIED$id",
                    isin="INE"+id.toString().padStart(9,'0'),
                    open=row.open*factor,high=row.high*factor,low=row.low*factor,close=row.close*factor,
                    turnover=row.turnover*factor,
                    pitSmallMid=false,marketCapClass=null,
                    corporateActionAdjusted=true,
                    dataRightsVerified=false,dataRightsEvidenceReference=null
                )
            }
        }
        val expected=AthenaOnDeviceMl.build(base).associateBy{it.isin to it.session}
        val actual=AthenaOnDeviceMl.build(base+unverifiedContextRows).associateBy{it.isin to it.session}
        for((key,row) in expected) {
            val changed=actual.getValue(key)
            for(feature in 16..18)assertEquals("Context feature $feature changed for $key",row.x[feature],changed.x[feature],1e-12)
        }
    }

    @Test fun rejectsMalformedOhlcvBeforeFeatureCalculation() {
        val invalid=marketFixture().mapIndexed{index,row->
            if(index==0)row.copy(high=row.low-1.0) else row
        }
        try {
            AthenaOnDeviceMl.build(invalid)
            fail("Malformed OHLCV rows must not enter feature calculation")
        } catch (expected:IllegalArgumentException) {
            assertTrue(expected.message!!.contains("Invalid OHLCV"))
        }
    }

    @Test fun rejectsNseMcpRowsFromMlTrainingInput() {
        val nseMcpRows=marketFixture().map { it.copy(dataProvider="NSE_MCP") }
        try {
            AthenaOnDeviceMl.build(nseMcpRows)
            fail("NSE MCP is informational-only and must not enter the ML training corpus")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message!!.contains("NSE MCP data is informational/display-only"))
        }
    }

    @Test fun walkForwardFitsFourModelsAndRanksNewestUnlabelledSession() {
        val random=Random(17)
        val rows=mutableListOf<MlObservation>()
        val start=LocalDate.of(2025,1,1)
        for(day in 0 until 150) {
            for(stock in 0 until 3) {
                val x=DoubleArray(19){random.nextDouble(-1.0,1.0)}
                val target=if(day==149)null else 0.004*x[0]+0.002*x[2]+random.nextDouble(-0.01,0.01)
                rows+=MlObservation(start.plusDays(day.toLong()).toString(),"S$stock",
                    "INE"+stock.toString().padStart(9,'0'),x,target,
                    dataRightsVerified=true,dataRightsEvidenceReference="SYNTHETIC-TEST-AUTHORIZATION",
                    pitSmallMid=true,corporateActionAdjusted=true,marketCapClass="Small Cap",
                    dataProvider="UPSTOX_HISTORICAL_CANDLE_V3")
            }
        }
        val report=AthenaOnDeviceMl.trainAndRank(rows,seed=7)
        assertTrue(report.trained)
        assertEquals(listOf("ridge","extra_trees","random_forest","hist_gradient_boosting"),report.modelNames)
        assertTrue(report.folds.isNotEmpty())
        assertTrue(report.latestCandidates.isNotEmpty())
        assertTrue(report.latestCandidates.all{it.session==start.plusDays(149).toString()})
        assertFalse("Research training does not itself pass the promotion gate",report.promotionReady)
    }
}
