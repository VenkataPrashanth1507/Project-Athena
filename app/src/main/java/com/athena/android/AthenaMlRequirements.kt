package com.athena.android

/**
 * Tablet-side ML admission contract.
 *
 * This is intentionally a gate/contract, not a pretend fitted model. A candidate
 * cannot be promoted until source provenance, point-in-time universe, action
 * adjustments, label integrity, feature coverage and chronological validation
 * are all independently evidenced.
 */
object AthenaMlRequirements {
    const val TARGET = "FWD1_OPEN_TO_CLOSE"
    const val MIN_TRAIN_SESSIONS = 120
    const val EMBARGO_SESSIONS = 5
    const val MIN_TEST_SESSIONS = 20
    const val MIN_OOS_SESSIONS_FOR_PROMOTION = 60
    const val MAX_TRAIN_SESSIONS = 500
    const val MAX_FOLDS = 6
    const val TOP_K = 5
    const val MIN_FEATURE_COVERAGE = 0.75

    val features = listOf(
        "RET1", "RET3", "RET5", "RET10", "RET20", "RET60",
        "REL_VOL20", "REL_TURN20", "BREAK20", "CLOSE_LOCATION",
        "RSI14", "MACD_HIST", "ATR_PCT", "BB_ZSCORE", "STOCH_K",
        "OBV_TREND20", "BROAD_MARKET_RET5", "CAP_BUCKET_RET5", "MARKET_VOL20"
    )

    val ensembleModels = listOf(
        "ridge",
        "extra_trees",
        "random_forest",
        "hist_gradient_boosting"
    )

    enum class SourceRole {
        HISTORICAL_TRAINING,
        LIVE_CONTEXT_ONLY,
        DISPLAY_ONLY
    }

    data class Evidence(
        val sourceName: String,
        val sourceRole: SourceRole,
        val dataRightsVerified: Boolean,
        val rightsEvidenceReference: String?,
        val sourceIntegrityVerified: Boolean,
        val historicalCoverageVerified: Boolean,
        val pointInTimeUniverseVerified: Boolean,
        val securityIdentityCrosswalkVerified: Boolean,
        val corporateActionsComplete: Boolean,
        val targetIntegrityVerified: Boolean,
        val featureCoverageVerified: Boolean,
        val chronologicalWalkForwardPassed: Boolean,
        val lockedHoldoutPassed: Boolean,
        val netOfCostsPassed: Boolean,
        val outOfSampleSessions: Int
    )

    data class GateResult(
        val ready: Boolean,
        val blockers: List<String>
    )

    fun evaluate(e: Evidence): GateResult {
        val blockers = mutableListOf<String>()
        if (e.sourceRole != SourceRole.HISTORICAL_TRAINING)
            blockers += "Source is not approved as a historical training source"
        if (!e.dataRightsVerified || e.rightsEvidenceReference.isNullOrBlank())
            blockers += "Written data-use rights evidence is missing"
        if (!e.sourceIntegrityVerified) blockers += "Source integrity/provenance audit has not passed"
        if (!e.historicalCoverageVerified) blockers += "Historical session coverage audit has not passed"
        if (!e.pointInTimeUniverseVerified) blockers += "Point-in-time AMFI Small/Mid membership is not verified"
        if (!e.securityIdentityCrosswalkVerified) blockers += "Historical ISIN/symbol identity crosswalk is not certified"
        if (!e.corporateActionsComplete) blockers += "Corporate-action coverage/adjustments are incomplete"
        if (!e.targetIntegrityVerified) blockers += "Next-session open-to-close target integrity is not verified"
        if (!e.featureCoverageVerified) blockers += "Required 19-feature coverage is not verified"
        if (!e.chronologicalWalkForwardPassed) blockers += "Chronological walk-forward validation has not passed"
        if (!e.lockedHoldoutPassed) blockers += "Locked chronological holdout has not passed"
        if (!e.netOfCostsPassed) blockers += "Net-of-costs validation has not passed"
        if (e.outOfSampleSessions < MIN_OOS_SESSIONS_FOR_PROMOTION)
            blockers += "At least $MIN_OOS_SESSIONS_FOR_PROMOTION chronological OOS sessions are required"
        return GateResult(blockers.isEmpty(), blockers)
    }

    fun featureCoverage(presentFeatureCount: Int): Double =
        (presentFeatureCount.coerceIn(0, features.size).toDouble() / features.size)

    fun featureCoveragePassed(presentFeatureCount: Int): Boolean =
        featureCoverage(presentFeatureCount) >= MIN_FEATURE_COVERAGE

    /**
     * Convert each model's cross-sectional score to a percentile within the
     * same session, then average model percentiles with equal weight.
     * Missing model scores are ignored, but a row with no model score is null.
     */
    fun equalWeightPercentileEnsemble(modelScores: Map<String, Map<String, Double>>): Map<String, Double> {
        val available = ensembleModels.filter { modelScores[it] != null }
        if (available.isEmpty()) return emptyMap()
        val symbols = available.flatMap { modelScores[it]!!.keys }.distinct()
        val ranked = available.associateWith { model ->
            val scores = modelScores[model]!!.filterValues { it.isFinite() }
            val sorted = scores.entries.sortedBy { it.value }
            val ranks = mutableMapOf<String, Double>()
            if (sorted.size == 1) ranks[sorted.first().key] = 1.0
            else sorted.forEachIndexed { index, entry ->
                ranks[entry.key] = index.toDouble() / (sorted.size - 1).toDouble()
            }
            ranks
        }
        return symbols.mapNotNull { symbol ->
            val values = ranked.values.mapNotNull { it[symbol] }
            if (values.isEmpty()) null else symbol to values.average()
        }.toMap()
    }
}
