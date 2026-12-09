# Athena Stock Sentiment Engine

**Status:** Research-only, forward-capture baseline  
**Feature version:** `sentiment_v1`  
**Scope:** Current NSE Small Cap and Mid Cap ticker universe  
**Source:** Official NSE-hosted RSS disclosure feeds collected by `scripts/catalyst_intelligence.py`

## What is built

The engine runs a reproducible VADER sentiment pass over the text currently available in NSE RSS events and creates one feature row for every ticker classified as Small Cap or Mid Cap in `dashboard/market_cap_universe.json`.

It is intentionally a shadow feature set. It does not alter V2/V3/Precision-first rankings, candidate shortlists, forecast probabilities, predicted returns, paper-trade eligibility or release gates.

## Daily pipeline

1. `scripts/catalyst_intelligence.py` collects the official NSE issuer-disclosure RSS feeds and appends unseen event IDs to `data/catalysts/events.jsonl`.
2. The collector resolves issuer names/symbols against the NSE security master and now restricts the symbol master to EQ series.
3. `scripts/stock_sentiment_engine.py` scores available title and description text with VADER.
4. The engine only attributes a company score when there is exactly one issuer and the match status is one of `exact_company_name`, `company_name_in_title`, or `single_symbol_token`.
5. It deduplicates syndicated entries by canonical source URL (or normalized text and source host when no URL exists).
6. It builds 24-hour and 5-calendar-day signals, sentiment change, sentiment dispersion, positive/negative/neutral shares, source count and a 20-day prior-news-intensity baseline.
7. It writes `data/sentiment/current.json`, `data/sentiment/daily/YYYY-MM-DD.json`, and the derived `data/sentiment/scored_events.jsonl`.

The daily file is frozen only when the NSE collector manifest was refreshed for the same Asia/Kolkata forecast date and at least one feed succeeded. Once written, it is immutable for that date. A stale or failed collector can refresh `current.json` with an explicit ineligible-archive status but cannot freeze a daily snapshot. Re-runs refresh `current.json`, not the frozen daily snapshot.

## Point-in-time contract

- Both `publishedAt` and `collectedAt` must be parseable timezone-aware timestamps.
- `availableAt = max(publishedAt, collectedAt)`. A news item discovered by today's collector cannot be backdated into a historical forecast merely because its publication date is old.
- Features for a forecast cutoff only include events with `availableAt <= forecastCutoff`.
- Company features only use issuer matches that pass the single-issuer policy.
- Missing or ambiguous news remains explicitly unavailable. A stock with no eligible company news gets `null` sentiment values and `coverageStatus = no_confident_company_news`, never a fabricated neutral score.
- Every row includes the issuer-match confidence, latest evidence timestamps and up to three evidence links.

## Current feature fields

| Field | Meaning |
|---|---|
| `articleCount24h`, `articleCount5d` | Deduplicated company-linked disclosure count |
| `distinctSources5d` | Number of source hosts in the five-day window |
| `sentimentMean24h`, `sentimentMean5d` | Mean VADER compound score, in [-1, 1] |
| `sentimentDelta24hVsPrior5d` | 24-hour mean minus the prior five-day mean, when both exist |
| `sentimentDispersion5d` | Population standard deviation of five-day compound scores |
| `positiveShare5d`, `negativeShare5d`, `neutralShare5d` | Share of labelled articles in the five-day window |
| `newsIntensityRatio24hVsPrior20dDailyAvg` | 24-hour article count divided by the previous 20-day average daily count, where baseline exists |

Standard VADER thresholds are used: compound >= 0.05 positive; <= -0.05 negative; otherwise neutral.

## Important limitations

1. The current NSE RSS collector captures RSS titles and descriptions, not the complete article body or full filing attachment. The feature payload labels this as `rss_title_and_description`.
2. NSE RSS is an issuer-disclosure source, not a complete archive of financial journalism, social media or all market commentary.
3. Ambiguous multi-company items are deliberately not assigned to every ticker mentioned.
4. The current small-/mid-cap universe is sourced from the dashboard's current market-cap classification. These snapshots are not a substitute for the historical point-in-time universe used by the prediction engine's audited backtest.
5. Company-level scores are being collected prospectively. Historical sentiment must not be reconstructed from today's web pages or RSS items without an independently verified historical availability timestamp.
6. Market-wide and sector sentiment are not yet implemented. They require separately sourced, timestamped data and a validated historical sector mapping.
7. VADER measures lexical polarity; it does not determine whether a disclosure is economically good or bad. For example, a negative word in a risk disclosure may be material, while a positive-sounding order announcement may have weak economic impact.

## Additional media-tone layer: GDELT GKG

A second, separately measured company-media layer is collected by `scripts/gdelt_gkg_sentiment.py`.

- Source: the GDELT Project's open Global Knowledge Graph (GKG) 2.1 English 15-minute export. The separate translingual stream is supported but opt-in because it materially increases scheduled download volume.
- The GKG carries publisher document URLs, publication timestamps, extracted organization names and `V1.5TONE`, GDELT's document-level tone measure calculated from the article text. Tone ranges from -100 to +100; typical values are much closer to zero.
- `GKGRECORDID` contains the GDELT batch timestamp. Athena uses that as the first-observed/available time and sets `availableAt = max(publishedAt, seenAt)`.
- The collector maps extracted organizations to a single exact normalized current NSE EQ issuer name. If more than one unique Small/Mid Cap issuer is detected in one article, the article is excluded rather than assigning the same whole-document tone to multiple stocks.
- The collector stores only GDELT record ID, source name/domain, publisher URL, timestamps, issuer match, GDELT tone and numeric document measures. It does not store publisher article text or headlines.
- The scheduled collector allows up to 320 15-minute batches per stream (about 80 hours) to catch up over the normal Friday-to-Monday gap. Larger backlogs fail closed rather than silently skipping data.
- The first run bootstraps only the most recent eight hours. The collector tracks its earliest provable contiguous batch in `coverageStartBatch`; GDELT features and sentiment discovery cannot be frozen as eligible until that coverage begins at least six calendar days before the forecast cutoff. The six-day warm-up is needed because the feature set compares the last five days with the preceding five-day window. During warm-up, current coverage diagnostics can be written, but daily sentiment snapshots and candidate arrays remain ineligible/empty.
- GDELT eligibility also requires the newest advertised English batch to be no more than 60 minutes old at the forecast cutoff, not later than that cutoff, and no later than the collector-manifest update time. A fresh manifest alone is not enough to certify current source data.
- When the optional translingual stream is enabled, GKG records are deduplicated by canonical URL, preferring the English record when both streams identify the same article.
- It writes `data/sentiment/gdelt_events.jsonl`, `data/sentiment/gdelt_current.json`, and immutable `data/sentiment/gdelt_daily/YYYY-MM-DD.json` snapshots. The daily GDELT snapshot is frozen only when the English stream is fully refreshed without missing batches, the manifest is fresh for the same India-local date and the collection precedes the forecast cutoff.
- GDELT tone remains a separate signal from VADER compound sentiment. Do not concatenate their raw values or assume their numeric scales are interchangeable.

GDELT source coverage and entity extraction are automated and imperfect. The GDELT documentation notes that organization extraction may miss smaller companies or misclassify names; Athena therefore uses an exact issuer match and excludes ambiguous multi-issuer documents. Coverage is measured per stock and no-news values remain null. Attribution is preserved as: **Data from the GDELT Project (https://www.gdeltproject.org/).**

### Publisher-source rights policy

The v1 engine does not scrape commercial publisher article bodies. Economic Times RSS terms limit use to personal use and prohibit transformation, redistribution or commercial use without express consent. Livemint's RSS terms limit feed use to personal, noncommercial newsreader use, and its current website terms prohibit automated crawling and use of its content or metadata to train, evaluate or improve AI/ML systems without written licence. Those feeds are therefore not integrated into the automated model pipeline without a suitable licence. Official NSE disclosures and GDELT's open structured data are used instead. RBI/SEBI/PIB releases may be evaluated as separate macro/regulatory event sources, with source-specific policies respected.

## Sentiment-only discovery screen

`scripts/sentiment_discovery.py` combines the NSE VADER disclosure features and GDELT GKG document-tone features into an immutable, research-only cross-sectional screen.

- Both source payloads must have the same forecast date and the exact same ticker universe.
- Both source manifests must mark the daily snapshots eligible. GDELT must have completed its six-day warm-up and passed its latest-batch freshness gate. The discovery builder independently requires both source payloads to have a timezone-aware `generatedAt` timestamp no more than six hours old, no later than the build time, and on the declared forecast date. It independently rechecks the underlying GDELT latest-batch timestamp (maximum age 60 minutes) and the NSE collector-manifest timestamp (maximum age six hours). A stale or failed collector cannot make an old same-day `current.json` look fresh merely because its stored eligibility flag is still true. If either source is stale/partial, warming up, future-dated, missing a timestamp, or the universe is mismatched/truncated, the candidate arrays are empty.
- Each feature is transformed to an ascending cross-sectional percentile rank within the same forecast-date universe. Ties receive average ranks.
- A feature is not ranked at all when fewer than 25 tickers have that feature available. This avoids treating one or two news-covered stocks as automatic percentile leaders.
- Level percentile is the mean of VADER 5-day compound level, VADER positive share, GDELT 5-day document tone and GDELT positive-tone share, using whichever components passed the coverage gate.
- Momentum percentile is the mean of VADER 24-hour-versus-prior-5-day change and the equivalent GDELT document-tone change.
- The discovery score combines level percentile (60%) and momentum percentile (40%). It is a heuristic research rank, not a trained probability or expected-return estimate.
- Sentiment direction is bullish only when every available source-level mean is positive, bearish only when every available source-level mean is negative, mixed when available source means disagree, neutral when a mean is zero, and unavailable when no source has a valid feature.
- A provisional bullish candidate must have bullish direction and a discovery score of at least 0.60. The separate confluence list requires both NSE-disclosure and GDELT features to have contributed rankable components, not merely to have one article from each source.
- The output retains all 2,001 Small/Mid Cap tickers, source coverage, component percentiles, article counts and evidence records. No-news tickers remain unranked rather than neutral. Source coverage and ranked-source participation are reported separately so one sparse channel cannot create a false confluence label.

Outputs:
- `data/sentiment/sentiment_discovery_current.json`
- `data/sentiment/sentiment_discovery_daily/YYYY-MM-DD.json` (only when both source snapshots are eligible)

The candidate list is for research inspection only. It does not alter Athena's production rankings, predictions, paper-trade eligibility or release gates, and must not be described as a proven winner prediction.

## How to judge whether it works

Do not treat a positive sentiment score as a winner prediction. After enough forward data accumulates:

- Join immutable sentiment snapshots to the exact forecast-date stock universe and subsequent realised outcomes.
- Compare OHLCV-only, sentiment-only and OHLCV-plus-sentiment models on identical dates and eligible securities.
- Evaluate top-5% winner recall and precision, NDCG, net-of-cost selected returns, drawdown and coverage by market-cap/sector/news-volume cohorts.
- Use a locked chronological holdout and paired date-block uncertainty analysis.
- Keep the sentiment layer out of the production ensemble unless it demonstrates repeatable incremental value over the existing model and simple baselines.

## Operator command

```bash
python scripts/catalyst_intelligence.py
python scripts/gdelt_gkg_sentiment.py --universe dashboard/market_cap_universe.json --output-dir data/sentiment --bootstrap-hours 8 --max-slots-per-stream 320
# Optional additional non-English coverage (higher download volume): add --include-translation
python scripts/stock_sentiment_engine.py --universe dashboard/market_cap_universe.json --output-dir data/sentiment
python scripts/sentiment_discovery.py --vader data/sentiment/current.json --gdelt data/sentiment/gdelt_current.json --output-dir data/sentiment
python -m unittest discover -s tests -p "test_stock_sentiment_engine.py" -v
python -m unittest discover -s tests -p "test_gdelt_gkg_sentiment.py" -v
python -m unittest discover -s tests -p "test_sentiment_discovery.py" -v
```
