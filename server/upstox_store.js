import pg from "pg";
import { createHash } from "node:crypto";

const { Pool } = pg;
let pool = null;
let schemaPromise = null;

function getPool() {
  const connectionString = process.env.DATABASE_URL || process.env.DATABASE_URL_UNPOOLED;
  if (!connectionString) {
    throw new Error("DATABASE_URL is not configured for the private Upstox corpus.");
  }
  if (!pool) {
    pool = new Pool({
      connectionString,
      max: 5,
      idleTimeoutMillis: 30_000,
      connectionTimeoutMillis: 12_000,
      allowExitOnIdle: true,
      application_name: "project-athena-upstox-private-corpus",
    });
  }
  return pool;
}

export async function ensureUpstoxSchema() {
  if (!schemaPromise) {
    schemaPromise = (async () => {
      await getPool().query(`
        CREATE TABLE IF NOT EXISTS athena_upstox_instruments (
          instrument_key TEXT PRIMARY KEY,
          isin TEXT NOT NULL,
          trading_symbol TEXT NOT NULL,
          instrument_name TEXT NOT NULL DEFAULT '',
          segment TEXT NOT NULL DEFAULT 'NSE_EQ',
          instrument_type TEXT NOT NULL DEFAULT 'EQ',
          exchange TEXT NOT NULL DEFAULT 'NSE',
          pit_membership JSONB NOT NULL DEFAULT '[]'::jsonb,
          source_master_asof DATE,
          history_coverage_from DATE,
          corporate_actions_checked_at TIMESTAMPTZ,
          first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          CHECK (isin ~ '^INE[A-Z0-9]{9}$')
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_instruments_isin_idx
          ON athena_upstox_instruments (isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_daily_candles (
          instrument_key TEXT NOT NULL REFERENCES athena_upstox_instruments(instrument_key) ON DELETE CASCADE,
          isin TEXT NOT NULL,
          session_date DATE NOT NULL,
          candle_timestamp TIMESTAMPTZ NOT NULL,
          open NUMERIC(18,6) NOT NULL,
          high NUMERIC(18,6) NOT NULL,
          low NUMERIC(18,6) NOT NULL,
          close NUMERIC(18,6) NOT NULL,
          volume BIGINT NOT NULL,
          open_interest NUMERIC(24,6),
          retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY (instrument_key, session_date),
          CHECK (open > 0 AND high > 0 AND low > 0 AND close > 0),
          CHECK (high >= GREATEST(open, close, low)),
          CHECK (low <= LEAST(open, close, high)),
          CHECK (volume >= 0)
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_daily_candles_date_idx
          ON athena_upstox_daily_candles (session_date, isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_corporate_actions (
          isin TEXT NOT NULL,
          event_hash TEXT NOT NULL,
          event_name TEXT NOT NULL,
          effective_date DATE,
          amount NUMERIC(24,8),
          ratio TEXT,
          event_details JSONB NOT NULL DEFAULT '[]'::jsonb,
          raw_event JSONB NOT NULL,
          retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY (isin, event_hash),
          CHECK (isin ~ '^INE[A-Z0-9]{9}$')
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_corporate_actions_date_idx
          ON athena_upstox_corporate_actions (effective_date, isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_ingestion_runs (
          run_id TEXT PRIMARY KEY,
          status TEXT NOT NULL,
          from_date DATE NOT NULL,
          to_date DATE NOT NULL,
          universe_isins INTEGER NOT NULL DEFAULT 0,
          matched_instruments INTEGER NOT NULL DEFAULT 0,
          processed_instruments INTEGER NOT NULL DEFAULT 0,
          missing_instruments INTEGER NOT NULL DEFAULT 0,
          candle_rows INTEGER NOT NULL DEFAULT 0,
          corporate_action_rows INTEGER NOT NULL DEFAULT 0,
          api_errors INTEGER NOT NULL DEFAULT 0,
          manifest JSONB NOT NULL DEFAULT '{}'::jsonb,
          started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          completed_at TIMESTAMPTZ
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_ingestion_runs_started_idx
          ON athena_upstox_ingestion_runs (started_at DESC);

        CREATE TABLE IF NOT EXISTS athena_upstox_corpus_status (
          corpus_key TEXT PRIMARY KEY DEFAULT 'main',
          latest_run_id TEXT,
          status TEXT NOT NULL,
          from_date DATE,
          to_date DATE,
          matched_instruments INTEGER NOT NULL DEFAULT 0,
          processed_instruments INTEGER NOT NULL DEFAULT 0,
          missing_instruments INTEGER NOT NULL DEFAULT 0,
          candle_rows BIGINT NOT NULL DEFAULT 0,
          corporate_action_rows BIGINT NOT NULL DEFAULT 0,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          manifest JSONB NOT NULL DEFAULT '{}'::jsonb
        );
        CREATE TABLE IF NOT EXISTS athena_upstox_research_report (
          report_key TEXT PRIMARY KEY DEFAULT 'latest',
          report JSONB NOT NULL,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS athena_fundamental_research_report (
          report_key TEXT PRIMARY KEY DEFAULT 'latest',
          report JSONB NOT NULL,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
      `);
      // CREATE TABLE IF NOT EXISTS does not evolve existing Neon installations.
      await getPool().query(
        "ALTER TABLE athena_upstox_instruments ADD COLUMN IF NOT EXISTS history_coverage_from DATE"
      );
      // Expand the original NSE-only key constraint to support a verified BSE
      // fallback for the same point-in-time issuer ISIN.
      await getPool().query(`
        ALTER TABLE athena_upstox_instruments
          DROP CONSTRAINT IF EXISTS athena_upstox_instruments_check,
          DROP CONSTRAINT IF EXISTS athena_upstox_instruments_exchange_key_check
      `);
      await getPool().query(`
        ALTER TABLE athena_upstox_instruments
          ADD CONSTRAINT athena_upstox_instruments_exchange_key_check
          CHECK (
            (segment = 'NSE_EQ' AND exchange = 'NSE' AND instrument_key = 'NSE_EQ|' || isin)
            OR
            (segment = 'BSE_EQ' AND exchange = 'BSE' AND instrument_key = 'BSE_EQ|' || isin)
          )
      `);
      return true;
    })().catch((error) => {
      schemaPromise = null;
      throw error;
    });
  }
  return schemaPromise;
}

function cleanInstrument(value) {
  const isin = String(value?.isin || "").trim().toUpperCase();
  const instrumentKey = String(value?.instrument_key || "").trim();
  const symbol = String(value?.trading_symbol || "").trim().toUpperCase();
  const segment = String(value?.segment || "");
  const exchange = String(value?.exchange || "");
  if (!/^INE[A-Z0-9]{9}$/.test(isin)) throw new TypeError("Invalid ISIN in Upstox instrument.");
  const validListing = (
    (segment === "NSE_EQ" && exchange === "NSE")
    || (segment === "BSE_EQ" && exchange === "BSE")
  );
  if (!validListing || instrumentKey !== segment + "|" + isin) {
    throw new TypeError("Upstox instrument key does not match a supported EQ listing and its ISIN.");
  }
  if (!/^[A-Z0-9&.\-]{1,40}$/.test(symbol)) throw new TypeError("Invalid Upstox trading symbol.");
  if (value?.instrument_type !== "EQ") {
    throw new TypeError("Only NSE/BSE main-board EQ instruments are admitted.");
  }
  const memberships = Array.isArray(value.pit_membership) ? value.pit_membership.slice(0, 10) : [];
  const historyCoverageFrom = value.history_coverage_from
    ? String(value.history_coverage_from).trim() : null;
  if (historyCoverageFrom && !/^\d{4}-\d{2}-\d{2}$/.test(historyCoverageFrom)) {
    throw new TypeError("Invalid historical coverage marker.");
  }
  return {
    isin,
    instrumentKey,
    symbol,
    name: String(value.instrument_name || symbol).slice(0, 160),
    segment,
    type: "EQ",
    exchange,
    memberships,
    masterAsOf: value.source_master_asof || null,
    historyCoverageFrom,
  };
}

function cleanCandles(rows, isin, instrumentKey) {
  if (!Array.isArray(rows) || rows.length > 650) throw new TypeError("Invalid Upstox daily-candle collection.");
  const result = [];
  const seen = new Set();
  for (const row of rows) {
    if (!Array.isArray(row) || row.length < 6) throw new TypeError("Invalid Upstox candle row.");
    const stamp = String(row[0] || "");
    const day = stamp.slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || seen.has(day)) throw new TypeError("Invalid or duplicate Upstox candle date.");
    seen.add(day);
    const nums = row.slice(1, 6).map(Number);
    if (!nums.every(Number.isFinite)) throw new TypeError("Non-numeric Upstox OHLCV candle.");
    const [open, high, low, close, volume] = nums;
    if (Math.min(open, high, low, close) <= 0 || volume < 0
        || high < Math.max(open, close, low) || low > Math.min(open, close, high)) {
      throw new TypeError("Upstox candle failed OHLCV consistency checks.");
    }
    const oi = row.length > 6 && row[6] !== null ? Number(row[6]) : null;
    if (oi !== null && !Number.isFinite(oi)) throw new TypeError("Invalid Upstox open interest.");
    result.push({ instrumentKey, isin, day, stamp, open, high, low, close, volume: Math.trunc(volume), oi });
  }
  return result;
}

function cleanActions(rows, isin) {
  if (!Array.isArray(rows) || rows.length > 250) throw new TypeError("Invalid Upstox corporate-action collection.");
  return rows.map((event) => {
    if (!event || typeof event !== "object" || Array.isArray(event)) {
      throw new TypeError("Invalid Upstox corporate-action event.");
    }
    const raw = JSON.stringify(event);
    const eventHash = createHash("sha256").update(raw).digest("hex");
    const details = Array.isArray(event.event_details) ? event.event_details : [];
    const effectiveRaw = String(event.expiry_date || "").trim();
    let effectiveDate = null;
    if (/^\d{1,2} [A-Za-z]{3} \d{4}$/.test(effectiveRaw)) {
      const parsed = new Date(effectiveRaw + " 00:00:00 GMT");
      if (!Number.isNaN(parsed.getTime())) effectiveDate = parsed.toISOString().slice(0, 10);
    }
    const amount = event.amount === null || event.amount === undefined || event.amount === ""
      ? null : Number(event.amount);
    if (amount !== null && !Number.isFinite(amount)) throw new TypeError("Invalid corporate-action amount.");
    return {
      isin,
      eventHash,
      name: String(event.name || "Unknown").slice(0, 80),
      effectiveDate,
      amount,
      ratio: event.ratio === null || event.ratio === undefined ? null : String(event.ratio).slice(0, 80),
      details,
      raw: event,
    };
  });
}

export async function getUpstoxSyncState() {
  await ensureUpstoxSchema();
  const result = await getPool().query(`
    SELECT i.isin,
           COALESCE(MIN(c.session_date)::text, '') AS first_session,
           COALESCE(MAX(c.session_date)::text, '') AS latest_session,
           COUNT(c.session_date)::int AS candle_count,
           i.history_coverage_from::text AS history_coverage_from,
           i.corporate_actions_checked_at
      FROM athena_upstox_instruments i
      LEFT JOIN athena_upstox_daily_candles c ON c.instrument_key = i.instrument_key
     GROUP BY i.isin, i.history_coverage_from, i.corporate_actions_checked_at
  `);
  return Object.fromEntries(result.rows.map((row) => [row.isin, {
    first_session: row.first_session || null,
    latest_session: row.latest_session || null,
    candle_count: Number(row.candle_count || 0),
    history_coverage_from: row.history_coverage_from || null,
    corporate_actions_checked_at: row.corporate_actions_checked_at
      ? new Date(row.corporate_actions_checked_at).toISOString() : null,
  }]));
}

export async function ingestUpstoxBatch(payload) {
  await ensureUpstoxSchema();
  if (!payload || payload.schemaVersion !== 1 || !Array.isArray(payload.instruments)
      || payload.instruments.length < 1 || payload.instruments.length > 12) {
    throw new TypeError("Upstox ingestion batch schema or size is invalid.");
  }
  const runId = String(payload.runId || "");
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new TypeError("Invalid Upstox ingestion run id.");

  const client = await getPool().connect();
  let instruments = 0, candles = 0, actions = 0;
  try {
    await client.query("BEGIN");
    for (const item of payload.instruments) {
      const meta = cleanInstrument(item);
      const clean = cleanCandles(item.candles || [], meta.isin, meta.instrumentKey);
      const corporate = cleanActions(item.corporate_actions || [], meta.isin);
      if (meta.segment === "BSE_EQ") {
        // Replace an empty legacy NSE placeholder only. Never delete verified
        // NSE candle history when a BSE fallback is ingested.
        await client.query(`
          DELETE FROM athena_upstox_instruments i
           WHERE i.isin = $1 AND i.segment = 'NSE_EQ'
             AND NOT EXISTS (
               SELECT 1 FROM athena_upstox_daily_candles c
                WHERE c.instrument_key = i.instrument_key
             )
        `, [meta.isin]);
      }
      await client.query(`
        INSERT INTO athena_upstox_instruments
          (instrument_key, isin, trading_symbol, instrument_name, segment, instrument_type, exchange,
           pit_membership, source_master_asof, corporate_actions_checked_at,
           history_coverage_from, last_seen_at)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::date,
                CASE WHEN $10::boolean THEN NOW() ELSE NULL END, $11::date, NOW())
        ON CONFLICT (instrument_key) DO UPDATE SET
          isin = EXCLUDED.isin,
          trading_symbol = EXCLUDED.trading_symbol,
          instrument_name = EXCLUDED.instrument_name,
          segment = EXCLUDED.segment,
          instrument_type = EXCLUDED.instrument_type,
          exchange = EXCLUDED.exchange,
          pit_membership = EXCLUDED.pit_membership,
          source_master_asof = EXCLUDED.source_master_asof,
          corporate_actions_checked_at = CASE WHEN $10::boolean
            THEN NOW() ELSE athena_upstox_instruments.corporate_actions_checked_at END,
          history_coverage_from = CASE WHEN $11::date IS NOT NULL
            THEN LEAST(
              COALESCE(athena_upstox_instruments.history_coverage_from, $11::date),
              $11::date
            )
            ELSE athena_upstox_instruments.history_coverage_from END,
          last_seen_at = NOW()
      `, [
        meta.instrumentKey, meta.isin, meta.symbol, meta.name, meta.segment, meta.type,
        meta.exchange, JSON.stringify(meta.memberships), meta.masterAsOf,
        item.corporate_actions_checked === true, meta.historyCoverageFrom,
      ]);

      if (clean.length) {
        const columns = Array.from({ length: 10 }, () => []);
        for (const row of clean) {
          const values = [row.instrumentKey, row.isin, row.day, row.stamp, row.open,
            row.high, row.low, row.close, row.volume, row.oi];
          values.forEach((value, index) => columns[index].push(value));
        }
        await client.query(`
          INSERT INTO athena_upstox_daily_candles
            (instrument_key, isin, session_date, candle_timestamp, open, high, low, close, volume, open_interest)
          SELECT * FROM UNNEST(
            $1::text[], $2::text[], $3::date[], $4::timestamptz[],
            $5::numeric[], $6::numeric[], $7::numeric[], $8::numeric[], $9::bigint[], $10::numeric[]
          )
          ON CONFLICT (instrument_key, session_date) DO UPDATE SET
            candle_timestamp = EXCLUDED.candle_timestamp,
            open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,
            close = EXCLUDED.close, volume = EXCLUDED.volume,
            open_interest = EXCLUDED.open_interest, retrieved_at = NOW()
        `, columns);
        candles += clean.length;
      }

      for (const event of corporate) {
        await client.query(`
          INSERT INTO athena_upstox_corporate_actions
            (isin, event_hash, event_name, effective_date, amount, ratio, event_details, raw_event)
          VALUES ($1,$2,$3,$4::date,$5,$6,$7::jsonb,$8::jsonb)
          ON CONFLICT (isin, event_hash) DO UPDATE SET
            event_name = EXCLUDED.event_name,
            effective_date = EXCLUDED.effective_date,
            amount = EXCLUDED.amount,
            ratio = EXCLUDED.ratio,
            event_details = EXCLUDED.event_details,
            raw_event = EXCLUDED.raw_event,
            retrieved_at = NOW()
        `, [
          event.isin, event.eventHash, event.name, event.effectiveDate, event.amount,
          event.ratio, JSON.stringify(event.details), JSON.stringify(event.raw),
        ]);
        actions += 1;
      }
      instruments += 1;
    }
    await client.query(`
      INSERT INTO athena_upstox_ingestion_runs
        (run_id, status, from_date, to_date, universe_isins, matched_instruments,
         processed_instruments, candle_rows, corporate_action_rows, manifest)
      VALUES ($1, 'running', $2::date, $3::date, $4, $5, $6, $7, $8, $9::jsonb)
      ON CONFLICT (run_id) DO UPDATE SET
        status = 'running',
        processed_instruments = athena_upstox_ingestion_runs.processed_instruments + EXCLUDED.processed_instruments,
        candle_rows = athena_upstox_ingestion_runs.candle_rows + EXCLUDED.candle_rows,
        corporate_action_rows = athena_upstox_ingestion_runs.corporate_action_rows + EXCLUDED.corporate_action_rows,
        manifest = athena_upstox_ingestion_runs.manifest || EXCLUDED.manifest
    `, [
      runId, payload.fromDate, payload.toDate, Number(payload.universeIsins || 0),
      Number(payload.matchedInstruments || 0), instruments, candles, actions,
      JSON.stringify({ lastBatchAt: new Date().toISOString() }),
    ]);
    await client.query("COMMIT");
    return { instruments, candles, corporateActions: actions };
  } catch (error) {
    try { await client.query("ROLLBACK"); } catch (_) {}
    throw error;
  } finally {
    client.release();
  }
}

export async function completeUpstoxIngestion(payload) {
  await ensureUpstoxSchema();
  const runId = String(payload?.runId || "");
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new TypeError("Invalid Upstox ingestion run id.");
  const status = ["complete", "partial", "failed"].includes(payload.status) ? payload.status : "failed";
  const fromDate = String(payload.fromDate || "");
  const toDate = String(payload.toDate || "");
  const datePattern = /^\d{4}-\d{2}-\d{2}$/;
  if (!datePattern.test(fromDate) || !datePattern.test(toDate) || fromDate > toDate) {
    throw new TypeError("Invalid Upstox ingestion date window.");
  }
  const manifest = payload.manifest && typeof payload.manifest === "object" ? payload.manifest : {};
  const values = [
    runId, status, fromDate, toDate,
    Number(payload.universeIsins || 0), Number(payload.matchedInstruments || 0),
    Number(payload.processedInstruments || 0), Number(payload.missingInstruments || 0),
    Number(payload.candleRows || 0), Number(payload.corporateActionRows || 0),
    Number(payload.apiErrors || 0), JSON.stringify(manifest),
  ];
  await getPool().query(`
    INSERT INTO athena_upstox_ingestion_runs
      (run_id,status,from_date,to_date,universe_isins,matched_instruments,processed_instruments,
       missing_instruments,candle_rows,corporate_action_rows,api_errors,manifest,completed_at)
    VALUES ($1,$2,$3::date,$4::date,$5,$6,$7,$8,$9,$10,$11,$12::jsonb,NOW())
    ON CONFLICT (run_id) DO UPDATE SET
      status = EXCLUDED.status, universe_isins = EXCLUDED.universe_isins,
      matched_instruments = EXCLUDED.matched_instruments,
      processed_instruments = EXCLUDED.processed_instruments,
      missing_instruments = EXCLUDED.missing_instruments,
      candle_rows = EXCLUDED.candle_rows,
      corporate_action_rows = EXCLUDED.corporate_action_rows,
      api_errors = EXCLUDED.api_errors,
      manifest = EXCLUDED.manifest, completed_at = NOW()
  `, values);
  await getPool().query(`
    INSERT INTO athena_upstox_corpus_status
      (corpus_key,latest_run_id,status,from_date,to_date,matched_instruments,processed_instruments,
       missing_instruments,candle_rows,corporate_action_rows,updated_at,manifest)
    VALUES ('main',$1,$2,$3::date,$4::date,$5,$6,$7,$8,$9,NOW(),$10::jsonb)
    ON CONFLICT (corpus_key) DO UPDATE SET
      latest_run_id = EXCLUDED.latest_run_id, status = EXCLUDED.status,
      from_date = EXCLUDED.from_date, to_date = EXCLUDED.to_date,
      matched_instruments = EXCLUDED.matched_instruments,
      processed_instruments = EXCLUDED.processed_instruments,
      missing_instruments = EXCLUDED.missing_instruments,
      candle_rows = EXCLUDED.candle_rows,
      corporate_action_rows = EXCLUDED.corporate_action_rows,
      updated_at = NOW(), manifest = EXCLUDED.manifest
  `, [
    runId, status, fromDate, toDate,
    values[5], values[6], values[7], values[8], values[9], JSON.stringify(manifest),
  ]);
  return { runId, status };
}

export async function getUpstoxCorpusStatus() {
  await ensureUpstoxSchema();
  const [result, totalsResult] = await Promise.all([
    getPool().query(`
      SELECT corpus_key, latest_run_id, status, from_date, to_date,
             matched_instruments, processed_instruments, missing_instruments,
             candle_rows, corporate_action_rows, updated_at, manifest
        FROM athena_upstox_corpus_status WHERE corpus_key = 'main'
    `),
    // Health figures must describe the full private corpus, not just rows
    // inserted by the most recent incremental ingestion run.
    getPool().query(`
      SELECT
        (SELECT COUNT(*)::bigint FROM athena_upstox_instruments) AS stored_instruments,
        (SELECT COUNT(DISTINCT instrument_key)::bigint FROM athena_upstox_daily_candles) AS instruments_with_history,
        (SELECT COUNT(*)::bigint FROM athena_upstox_daily_candles) AS stored_candle_rows,
        (SELECT MIN(session_date)::text FROM athena_upstox_daily_candles) AS first_session,
        (SELECT MAX(session_date)::text FROM athena_upstox_daily_candles) AS latest_session,
        (SELECT COUNT(*)::bigint FROM athena_upstox_corporate_actions) AS stored_corporate_action_rows,
        (SELECT COUNT(DISTINCT isin)::bigint FROM athena_upstox_corporate_actions) AS instruments_with_corporate_actions,
        (SELECT MIN(effective_date)::text FROM athena_upstox_corporate_actions) AS first_corporate_action_date,
        (SELECT MAX(effective_date)::text FROM athena_upstox_corporate_actions) AS latest_corporate_action_date
    `)
  ]);
  if (!result.rowCount) return { status: "not_started" };
  const row = result.rows[0];
  const totals = totalsResult.rows[0] || {};
  const manifest = row.manifest && typeof row.manifest === "object" ? row.manifest : {};
  const matchedInstruments = Number(row.matched_instruments || 0);
  const processedInstruments = Number(row.processed_instruments || 0);
  const missingInstruments = Number(row.missing_instruments || 0);
  const universeInstruments = Number(manifest.nse_pit_isins || matchedInstruments);
  const historyCoveragePct = universeInstruments > 0
    ? Number((processedInstruments / universeInstruments * 100).toFixed(2))
    : null;
  const storedInstruments = Number(totals.stored_instruments || 0);
  const instrumentsWithHistory = Number(totals.instruments_with_history || 0);
  return {
    status: row.status,
    latestRunId: row.latest_run_id,
    fromDate: totals.first_session || row.from_date,
    toDate: totals.latest_session || row.to_date,
    matchedInstruments,
    processedInstruments,
    missingInstruments,
    universeInstruments,
    historyCoveragePct,
    storedInstruments,
    instrumentsWithHistory,
    instrumentsWithoutHistory: Math.max(0, storedInstruments - instrumentsWithHistory),
    // Backward-compatible names now correctly mean cumulative stored totals.
    candleRows: Number(totals.stored_candle_rows || 0),
    corporateActionRows: Number(totals.stored_corporate_action_rows || 0),
    corporateActionInstrumentCount: Number(totals.instruments_with_corporate_actions || 0),
    firstCorporateActionDate: totals.first_corporate_action_date || null,
    latestCorporateActionDate: totals.latest_corporate_action_date || null,
    latestSession: totals.latest_session || null,
    latestRun: {
      candleRows: Number(row.candle_rows || 0),
      corporateActionRows: Number(row.corporate_action_rows || 0),
      matchedInstruments,
      processedInstruments,
      missingInstruments,
      status: row.status,
      completedAt: row.updated_at ? new Date(row.updated_at).toISOString() : null,
    },
    updatedAt: new Date(row.updated_at).toISOString(),
    manifest,
  };
}

export async function getUpstoxInstrumentKeysByIsins(isins) {
  await ensureUpstoxSchema();
  const clean = [...new Set((Array.isArray(isins) ? isins : [])
    .map((value) => String(value || "").trim().toUpperCase())
    .filter((value) => /^INE[A-Z0-9]{9}$/.test(value)))];
  if (!clean.length) return [];
  const result = await getPool().query(`
    SELECT DISTINCT ON (isin) isin, instrument_key, trading_symbol,
           source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE isin = ANY($1::text[])
       AND instrument_key = 'NSE_EQ|' || isin
     ORDER BY isin, source_master_asof DESC NULLS LAST, last_seen_at DESC
  `, [clean]);
  return result.rows.map((row) => ({
    isin: row.isin,
    instrumentKey: row.instrument_key,
    symbol: row.trading_symbol,
    sourceMasterAsOf: row.source_master_asof,
  }));
}


export function currentPitMembership(records, asOfDate) {
  const date = String(asOfDate || new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
  }).format(new Date())).slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new TypeError("A valid AMFI as-of date is required.");
  const matches = (Array.isArray(records) ? records : [])
    .filter((item) => {
      const from = String(item?.valid_from || "").slice(0, 10);
      const to = String(item?.valid_to || "").slice(0, 10);
      return /^\d{4}-\d{2}-\d{2}$/.test(from) &&
        from <= date && (!to || to >= date);
    })
    .sort((a, b) => String(b.valid_from).localeCompare(String(a.valid_from)));
  if (matches.length > 1 && String(matches[0].valid_from) === String(matches[1].valid_from)) {
    throw new Error("Overlapping point-in-time AMFI membership records are ambiguous.");
  }
  return matches[0] || null;
}

export async function findUpstoxInstrumentBySymbol(symbolValue) {
  await ensureUpstoxSchema();
  const symbol = String(symbolValue || "").trim().toUpperCase();
  if (!/^[A-Z0-9&.-]{1,40}$/.test(symbol)) throw new TypeError("A valid Upstox trading symbol is required.");
  const result = await getPool().query(`
    SELECT isin, instrument_key, trading_symbol, instrument_name,
           pit_membership, source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE trading_symbol = $1 AND segment = 'NSE_EQ' AND instrument_type = 'EQ'
     ORDER BY source_master_asof DESC NULLS LAST, last_seen_at DESC
     LIMIT 2
  `, [symbol]);
  if (result.rowCount !== 1) {
    throw new Error(result.rowCount ? "Upstox instrument symbol is ambiguous." : "Symbol is not present in the synced Upstox small/mid-cap universe.");
  }
  const row = result.rows[0];
  const memberships = Array.isArray(row.pit_membership) ? row.pit_membership : [];
  const currentMembership = currentPitMembership(memberships);
  return {
    isin: row.isin, instrumentKey: row.instrument_key, symbol: row.trading_symbol,
    name: row.instrument_name || row.trading_symbol,
    memberships, currentMembership,
    marketCapClass: currentMembership?.category || null,
    masterAsOf: row.source_master_asof || null,
  };
}

export async function searchUpstoxInstruments(queryValue, limit = 20) {
  await ensureUpstoxSchema();
  const query = String(queryValue || "").trim().toUpperCase();
  const count = Number(limit);
  if (query.length < 1 || query.length > 40) throw new TypeError("Provide a short stock symbol or company-name search.");
  if (!Number.isSafeInteger(count) || count < 1 || count > 30) throw new TypeError("Instrument search limit must be between 1 and 30.");
  const result = await getPool().query(`
    SELECT isin, trading_symbol, instrument_name, pit_membership,
           source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE segment = 'NSE_EQ' AND instrument_type = 'EQ'
       AND (trading_symbol ILIKE $1 OR instrument_name ILIKE $1)
     ORDER BY trading_symbol
     LIMIT $2
  `, ["%" + query + "%", Math.min(1000, count * 20)]);
  const asOfDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  return result.rows.map(row => {
    const pitMembership = Array.isArray(row.pit_membership) ? row.pit_membership : [];
    const currentMembership = currentPitMembership(pitMembership, asOfDate);
    return {
      symbol: row.trading_symbol, series: "EQ", name: row.instrument_name || row.trading_symbol,
      isin: row.isin, marketCapClass: currentMembership?.category || null,
      pitMembership, currentMembership,
      masterAsOf: row.source_master_asof || null,
    };
  }).filter(row => ["Small Cap", "Mid Cap"].includes(row.marketCapClass)).slice(0, count);
}

export async function getUpstoxDailyCandlesByIsin(isin, limit = 600) {
  await ensureUpstoxSchema();
  const clean = String(isin || "").trim().toUpperCase();
  const count = Number(limit);
  if (!/^INE[A-Z0-9]{9}$/.test(clean)) throw new TypeError("A valid ISIN is required.");
  if (!Number.isSafeInteger(count) || count < 1 || count > 1000) {
    throw new TypeError("Candle history limit must be between 1 and 1000.");
  }
  const result = await getPool().query(`
    SELECT session_date::text AS date,
           open::float8 AS open, high::float8 AS high,
           low::float8 AS low, close::float8 AS close,
           volume::float8 AS volume,
           candle_timestamp::text AS timestamp
      FROM athena_upstox_daily_candles
     WHERE isin = $1
     ORDER BY session_date DESC
     LIMIT $2
  `, [clean, count]);
  return result.rows.reverse();
}

export async function getUpstoxCorporateActionsByIsin(isin) {
  await ensureUpstoxSchema();
  const clean = String(isin || "").trim().toUpperCase();
  if (!/^INE[A-Z0-9]{9}$/.test(clean)) throw new TypeError("A valid ISIN is required.");
  const result = await getPool().query(`
    SELECT event_name, effective_date::text AS effective_date,
           amount::float8 AS amount, ratio, event_details
      FROM athena_upstox_corporate_actions
     WHERE isin = $1
     ORDER BY effective_date NULLS FIRST, event_hash
  `, [clean]);
  return result.rows;
}


/**
 * Read-only, token-gated export for private model research jobs.
 * The caller must authenticate at the HTTP bridge; no market data is exposed
 * through the public dashboard routes.
 */
export async function exportUpstoxDataset({
  kind, fromDate, toDate, offset = 0, limit = 5000,
  cursorDate = null, cursorIsin = null, includeTotal = true,
}) {
  await ensureUpstoxSchema();
  const pageOffset = Number(offset);
  const pageLimit = Number(limit);
  if (!Number.isSafeInteger(pageOffset) || pageOffset < 0) {
    throw new TypeError("Export offset must be a non-negative integer.");
  }
  if (!Number.isSafeInteger(pageLimit) || pageLimit < 1 || pageLimit > 10000) {
    throw new TypeError("Export limit must be between 1 and 10000.");
  }

  let countSql;
  let rowsSql;
  let params = [];
  let countParams = [];
  if (kind === "instruments") {
    countSql = "SELECT COUNT(*)::int AS total FROM athena_upstox_instruments";
    rowsSql = `
      SELECT isin, trading_symbol, instrument_name, pit_membership,
             source_master_asof::text AS source_master_asof,
             corporate_actions_checked_at
        FROM athena_upstox_instruments
       ORDER BY isin
       LIMIT $1 OFFSET $2
    `;
    params = [pageLimit, pageOffset];
  } else if (kind === "candles") {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(String(fromDate || ""))
        || !/^\d{4}-\d{2}-\d{2}$/.test(String(toDate || ""))
        || String(fromDate) > String(toDate)) {
      throw new TypeError("Candle export requires a valid inclusive date window.");
    }
    countSql = `
      SELECT COUNT(*)::bigint AS total
        FROM athena_upstox_daily_candles
       WHERE session_date BETWEEN $1::date AND $2::date
    `;
    if (cursorDate !== null || cursorIsin !== null) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(String(cursorDate || ""))
          || !/^INE[A-Z0-9]{9}$/.test(String(cursorIsin || ""))) {
        throw new TypeError("Candle export cursor is invalid.");
      }
      rowsSql = `
        SELECT c.isin,
               c.session_date::text AS session_date,
               c.open::text AS open, c.high::text AS high,
               c.low::text AS low, c.close::text AS close,
               c.volume::text AS volume,
               c.candle_timestamp::text AS candle_timestamp
          FROM athena_upstox_daily_candles c
         WHERE c.session_date BETWEEN $1::date AND $2::date
           AND (c.session_date, c.isin) > ($3::date, $4::text)
         ORDER BY c.session_date, c.isin
         LIMIT $5
      `;
      params = [String(fromDate), String(toDate), String(cursorDate), String(cursorIsin), pageLimit];
    } else {
      rowsSql = `
        SELECT c.isin,
               c.session_date::text AS session_date,
               c.open::text AS open, c.high::text AS high,
               c.low::text AS low, c.close::text AS close,
               c.volume::text AS volume,
               c.candle_timestamp::text AS candle_timestamp
          FROM athena_upstox_daily_candles c
         WHERE c.session_date BETWEEN $1::date AND $2::date
         ORDER BY c.session_date, c.isin
         LIMIT $3 OFFSET $4
      `;
      params = [String(fromDate), String(toDate), pageLimit, pageOffset];
    }
    countParams = [String(fromDate), String(toDate)];
  } else if (kind === "actions") {
    countSql = "SELECT COUNT(*)::int AS total FROM athena_upstox_corporate_actions";
    rowsSql = `
      SELECT isin, event_name, effective_date::text AS effective_date,
             amount::text AS amount, ratio, event_details, raw_event
        FROM athena_upstox_corporate_actions
       ORDER BY isin, effective_date NULLS FIRST, event_hash
       LIMIT $1 OFFSET $2
    `;
    params = [pageLimit, pageOffset];
  } else {
    throw new TypeError("Export kind must be instruments, candles, or actions.");
  }

  const [count, page] = await Promise.all([
    includeTotal ? getPool().query(countSql, countParams) : Promise.resolve(null),
    getPool().query(rowsSql, params),
  ]);
  const rows = page.rows;
  const last = rows.at(-1);
  const nextCursor = kind === "candles" && rows.length
    ? { sessionDate: last.session_date, isin: last.isin }
    : null;
  return {
    kind,
    total: count ? Number(count.rows[0]?.total || 0) : null,
    offset: pageOffset,
    limit: pageLimit,
    rows,
    nextCursor,
  };
}


export async function saveUpstoxResearchReport(payload) {
  await ensureUpstoxSchema();
  if (!payload || payload.schemaVersion !== 1
      || payload.status !== "research_rank_only"
      || payload.provider !== "UPSTOX_HISTORICAL_CANDLE_V3"
      || !/^\d{4}-\d{2}-\d{2}$/.test(String(payload.forecastDate || ""))
      || payload.trainingStarted !== true
      || payload.probabilitiesAllowed !== false
      || payload.predictedReturnsAllowed !== false
      || payload.expectedReturnsAllowed !== false
      || payload.paperTradeAdmissions !== 0
      || !Array.isArray(payload.topCandidates)
      || payload.topCandidates.length !== 5) {
    throw new TypeError("The private Upstox research report failed its schema or safety contract.");
  }
  const candidates = payload.topCandidates.map((item, index) => {
    const rank = Number(item?.rank);
    const symbol = String(item?.symbol || "").trim().toUpperCase();
    const marketCapClass = String(item?.marketCapClass || "");
    const rankScore = Number(item?.rankScore);
    if (rank !== index + 1 || !/^[A-Z0-9&.-]{1,30}$/.test(symbol)
        || !["Small Cap", "Mid Cap"].includes(marketCapClass)
        || !Number.isFinite(rankScore) || rankScore < 0 || rankScore > 100) {
      throw new TypeError("A private Upstox research candidate failed validation.");
    }
    return { rank, symbol, marketCapClass, rankScore };
  });
  const report = {
    schemaVersion: 1,
    status: "research_rank_only",
    model: String(payload.model || "Athena Upstox Intraday Ensemble v1"),
    provider: "UPSTOX_HISTORICAL_CANDLE_V3",
    updatedAt: String(payload.updatedAt || new Date().toISOString()),
    forecastDate: String(payload.forecastDate),
    trainingStarted: true,
    trainingRows: Number(payload.trainingRows) || 0,
    trainingSessions: Number(payload.trainingSessions) || 0,
    walkForward: payload.walkForward && typeof payload.walkForward === "object" ? payload.walkForward : {},
    topCandidates: candidates,
    universeCoverage: payload.universeCoverage && typeof payload.universeCoverage === "object" ? payload.universeCoverage : {},
    target: String(payload.target || ""),
    featureBasis: String(payload.featureBasis || ""),
    corporateActionAdjustmentRequired: false,
    corporateActionRationale: String(payload.corporateActionRationale || ""),
    grossPerformanceOnly: true,
    probabilitiesAllowed: false,
    predictedReturnsAllowed: false,
    expectedReturnsAllowed: false,
    paperTradeAdmissions: 0,
    releaseReady: false,
    notes: Array.isArray(payload.notes) ? payload.notes.slice(0, 10).map(x => String(x).slice(0, 300)) : [],
  };
  await getPool().query(
    `INSERT INTO athena_upstox_research_report (report_key, report, updated_at)
     VALUES ('latest', $1::jsonb, NOW())
     ON CONFLICT (report_key) DO UPDATE
       SET report = EXCLUDED.report, updated_at = NOW()`,
    [JSON.stringify(report)],
  );
  return { status: "stored", forecastDate: report.forecastDate, candidateCount: candidates.length };
}

export async function getFundamentalResearchReport() {
  await ensureUpstoxSchema();
  const result = await getPool().query(
    "SELECT report, updated_at::text AS updated_at FROM athena_fundamental_research_report WHERE report_key = 'latest'"
  );
  if (!result.rowCount) return null;
  return { ...result.rows[0].report, storedAt: result.rows[0].updated_at };
}

export async function getUpstoxResearchReport() {
  await ensureUpstoxSchema();
  const result = await getPool().query(
    "SELECT report, updated_at::text AS updated_at FROM athena_upstox_research_report WHERE report_key = 'latest'"
  );
  if (!result.rowCount) return null;
  const report = result.rows[0].report;
  return { ...report, storedAt: result.rows[0].updated_at };
}
)
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_instruments_isin_idx
          ON athena_upstox_instruments (isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_daily_candles (
          instrument_key TEXT NOT NULL REFERENCES athena_upstox_instruments(instrument_key) ON DELETE CASCADE,
          isin TEXT NOT NULL,
          session_date DATE NOT NULL,
          candle_timestamp TIMESTAMPTZ NOT NULL,
          open NUMERIC(18,6) NOT NULL,
          high NUMERIC(18,6) NOT NULL,
          low NUMERIC(18,6) NOT NULL,
          close NUMERIC(18,6) NOT NULL,
          volume BIGINT NOT NULL,
          open_interest NUMERIC(24,6),
          retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY (instrument_key, session_date),
          CHECK (open > 0 AND high > 0 AND low > 0 AND close > 0),
          CHECK (high >= GREATEST(open, close, low)),
          CHECK (low <= LEAST(open, close, high)),
          CHECK (volume >= 0)
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_daily_candles_date_idx
          ON athena_upstox_daily_candles (session_date, isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_corporate_actions (
          isin TEXT NOT NULL,
          event_hash TEXT NOT NULL,
          event_name TEXT NOT NULL,
          effective_date DATE,
          amount NUMERIC(24,8),
          ratio TEXT,
          event_details JSONB NOT NULL DEFAULT '[]'::jsonb,
          raw_event JSONB NOT NULL,
          retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY (isin, event_hash),
          CHECK (isin ~ '^INE[A-Z0-9]{9}$')
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_corporate_actions_date_idx
          ON athena_upstox_corporate_actions (effective_date, isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_ingestion_runs (
          run_id TEXT PRIMARY KEY,
          status TEXT NOT NULL,
          from_date DATE NOT NULL,
          to_date DATE NOT NULL,
          universe_isins INTEGER NOT NULL DEFAULT 0,
          matched_instruments INTEGER NOT NULL DEFAULT 0,
          processed_instruments INTEGER NOT NULL DEFAULT 0,
          missing_instruments INTEGER NOT NULL DEFAULT 0,
          candle_rows INTEGER NOT NULL DEFAULT 0,
          corporate_action_rows INTEGER NOT NULL DEFAULT 0,
          api_errors INTEGER NOT NULL DEFAULT 0,
          manifest JSONB NOT NULL DEFAULT '{}'::jsonb,
          started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          completed_at TIMESTAMPTZ
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_ingestion_runs_started_idx
          ON athena_upstox_ingestion_runs (started_at DESC);

        CREATE TABLE IF NOT EXISTS athena_upstox_corpus_status (
          corpus_key TEXT PRIMARY KEY DEFAULT 'main',
          latest_run_id TEXT,
          status TEXT NOT NULL,
          from_date DATE,
          to_date DATE,
          matched_instruments INTEGER NOT NULL DEFAULT 0,
          processed_instruments INTEGER NOT NULL DEFAULT 0,
          missing_instruments INTEGER NOT NULL DEFAULT 0,
          candle_rows BIGINT NOT NULL DEFAULT 0,
          corporate_action_rows BIGINT NOT NULL DEFAULT 0,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          manifest JSONB NOT NULL DEFAULT '{}'::jsonb
        );
        CREATE TABLE IF NOT EXISTS athena_upstox_research_report (
          report_key TEXT PRIMARY KEY DEFAULT 'latest',
          report JSONB NOT NULL,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS athena_fundamental_research_report (
          report_key TEXT PRIMARY KEY DEFAULT 'latest',
          report JSONB NOT NULL,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
      `);
      // CREATE TABLE IF NOT EXISTS does not evolve existing Neon installations.
      await getPool().query(
        "ALTER TABLE athena_upstox_instruments ADD COLUMN IF NOT EXISTS history_coverage_from DATE"
      );
      // Expand the original NSE-only key constraint to support a verified BSE
      // fallback for the same point-in-time issuer ISIN.
      await getPool().query(`
        ALTER TABLE athena_upstox_instruments
          DROP CONSTRAINT IF EXISTS athena_upstox_instruments_check
      `);
      await getPool().query(`
        ALTER TABLE athena_upstox_instruments
          ADD CONSTRAINT athena_upstox_instruments_exchange_key_check
          CHECK (
            (segment = 'NSE_EQ' AND exchange = 'NSE' AND instrument_key = 'NSE_EQ|' || isin)
            OR
            (segment = 'BSE_EQ' AND exchange = 'BSE' AND instrument_key = 'BSE_EQ|' || isin)
          )
      `);
      return true;
    })().catch((error) => {
      schemaPromise = null;
      throw error;
    });
  }
  return schemaPromise;
}

function cleanInstrument(value) {
  const isin = String(value?.isin || "").trim().toUpperCase();
  const instrumentKey = String(value?.instrument_key || "").trim();
  const symbol = String(value?.trading_symbol || "").trim().toUpperCase();
  const segment = String(value?.segment || "");
  const exchange = String(value?.exchange || "");
  if (!/^INE[A-Z0-9]{9}$/.test(isin)) throw new TypeError("Invalid ISIN in Upstox instrument.");
  const validListing = (
    (segment === "NSE_EQ" && exchange === "NSE")
    || (segment === "BSE_EQ" && exchange === "BSE")
  );
  if (!validListing || instrumentKey !== segment + "|" + isin) {
    throw new TypeError("Upstox instrument key does not match a supported EQ listing and its ISIN.");
  }
  if (!/^[A-Z0-9&.\\-]{1,40}$/.test(symbol)) throw new TypeError("Invalid Upstox trading symbol.");
  if (value?.instrument_type !== "EQ") {
    throw new TypeError("Only NSE/BSE main-board EQ instruments are admitted.");
  }
  const memberships = Array.isArray(value.pit_membership) ? value.pit_membership.slice(0, 10) : [];
  const historyCoverageFrom = value.history_coverage_from
    ? String(value.history_coverage_from).trim() : null;
  if (historyCoverageFrom && !/^\\d{4}-\\d{2}-\\d{2}$/.test(historyCoverageFrom)) {
    throw new TypeError("Invalid historical coverage marker.");
  }
  return {
    isin,
    instrumentKey,
    symbol,
    name: String(value.instrument_name || symbol).slice(0, 160),
    segment,
    type: "EQ",
    exchange,
    memberships,
    masterAsOf: value.source_master_asof || null,
    historyCoverageFrom,
  };
}

function cleanCandles(rows, isin, instrumentKey) {
  if (!Array.isArray(rows) || rows.length > 650) throw new TypeError("Invalid Upstox daily-candle collection.");
  const result = [];
  const seen = new Set();
  for (const row of rows) {
    if (!Array.isArray(row) || row.length < 6) throw new TypeError("Invalid Upstox candle row.");
    const stamp = String(row[0] || "");
    const day = stamp.slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || seen.has(day)) throw new TypeError("Invalid or duplicate Upstox candle date.");
    seen.add(day);
    const nums = row.slice(1, 6).map(Number);
    if (!nums.every(Number.isFinite)) throw new TypeError("Non-numeric Upstox OHLCV candle.");
    const [open, high, low, close, volume] = nums;
    if (Math.min(open, high, low, close) <= 0 || volume < 0
        || high < Math.max(open, close, low) || low > Math.min(open, close, high)) {
      throw new TypeError("Upstox candle failed OHLCV consistency checks.");
    }
    const oi = row.length > 6 && row[6] !== null ? Number(row[6]) : null;
    if (oi !== null && !Number.isFinite(oi)) throw new TypeError("Invalid Upstox open interest.");
    result.push({ instrumentKey, isin, day, stamp, open, high, low, close, volume: Math.trunc(volume), oi });
  }
  return result;
}

function cleanActions(rows, isin) {
  if (!Array.isArray(rows) || rows.length > 250) throw new TypeError("Invalid Upstox corporate-action collection.");
  return rows.map((event) => {
    if (!event || typeof event !== "object" || Array.isArray(event)) {
      throw new TypeError("Invalid Upstox corporate-action event.");
    }
    const raw = JSON.stringify(event);
    const eventHash = createHash("sha256").update(raw).digest("hex");
    const details = Array.isArray(event.event_details) ? event.event_details : [];
    const effectiveRaw = String(event.expiry_date || "").trim();
    let effectiveDate = null;
    if (/^\d{1,2} [A-Za-z]{3} \d{4}$/.test(effectiveRaw)) {
      const parsed = new Date(effectiveRaw + " 00:00:00 GMT");
      if (!Number.isNaN(parsed.getTime())) effectiveDate = parsed.toISOString().slice(0, 10);
    }
    const amount = event.amount === null || event.amount === undefined || event.amount === ""
      ? null : Number(event.amount);
    if (amount !== null && !Number.isFinite(amount)) throw new TypeError("Invalid corporate-action amount.");
    return {
      isin,
      eventHash,
      name: String(event.name || "Unknown").slice(0, 80),
      effectiveDate,
      amount,
      ratio: event.ratio === null || event.ratio === undefined ? null : String(event.ratio).slice(0, 80),
      details,
      raw: event,
    };
  });
}

export async function getUpstoxSyncState() {
  await ensureUpstoxSchema();
  const result = await getPool().query(`
    SELECT i.isin,
           COALESCE(MIN(c.session_date)::text, '') AS first_session,
           COALESCE(MAX(c.session_date)::text, '') AS latest_session,
           COUNT(c.session_date)::int AS candle_count,
           i.history_coverage_from::text AS history_coverage_from,
           i.corporate_actions_checked_at
      FROM athena_upstox_instruments i
      LEFT JOIN athena_upstox_daily_candles c ON c.instrument_key = i.instrument_key
     GROUP BY i.isin, i.history_coverage_from, i.corporate_actions_checked_at
  `);
  return Object.fromEntries(result.rows.map((row) => [row.isin, {
    first_session: row.first_session || null,
    latest_session: row.latest_session || null,
    candle_count: Number(row.candle_count || 0),
    history_coverage_from: row.history_coverage_from || null,
    corporate_actions_checked_at: row.corporate_actions_checked_at
      ? new Date(row.corporate_actions_checked_at).toISOString() : null,
  }]));
}

export async function ingestUpstoxBatch(payload) {
  await ensureUpstoxSchema();
  if (!payload || payload.schemaVersion !== 1 || !Array.isArray(payload.instruments)
      || payload.instruments.length < 1 || payload.instruments.length > 12) {
    throw new TypeError("Upstox ingestion batch schema or size is invalid.");
  }
  const runId = String(payload.runId || "");
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new TypeError("Invalid Upstox ingestion run id.");

  const client = await getPool().connect();
  let instruments = 0, candles = 0, actions = 0;
  try {
    await client.query("BEGIN");
    for (const item of payload.instruments) {
      const meta = cleanInstrument(item);
      const clean = cleanCandles(item.candles || [], meta.isin, meta.instrumentKey);
      const corporate = cleanActions(item.corporate_actions || [], meta.isin);
      await client.query(`
        INSERT INTO athena_upstox_instruments
          (instrument_key, isin, trading_symbol, instrument_name, segment, instrument_type, exchange,
           pit_membership, source_master_asof, corporate_actions_checked_at,
           history_coverage_from, last_seen_at)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::date,
                CASE WHEN $10::boolean THEN NOW() ELSE NULL END, $11::date, NOW())
        ON CONFLICT (instrument_key) DO UPDATE SET
          isin = EXCLUDED.isin,
          trading_symbol = EXCLUDED.trading_symbol,
          instrument_name = EXCLUDED.instrument_name,
          segment = EXCLUDED.segment,
          instrument_type = EXCLUDED.instrument_type,
          exchange = EXCLUDED.exchange,
          pit_membership = EXCLUDED.pit_membership,
          source_master_asof = EXCLUDED.source_master_asof,
          corporate_actions_checked_at = CASE WHEN $10::boolean
            THEN NOW() ELSE athena_upstox_instruments.corporate_actions_checked_at END,
          history_coverage_from = CASE WHEN $11::date IS NOT NULL
            THEN LEAST(
              COALESCE(athena_upstox_instruments.history_coverage_from, $11::date),
              $11::date
            )
            ELSE athena_upstox_instruments.history_coverage_from END,
          last_seen_at = NOW()
      `, [
        meta.instrumentKey, meta.isin, meta.symbol, meta.name, meta.segment, meta.type,
        meta.exchange, JSON.stringify(meta.memberships), meta.masterAsOf,
        item.corporate_actions_checked === true, meta.historyCoverageFrom,
      ]);

      if (clean.length) {
        const columns = Array.from({ length: 10 }, () => []);
        for (const row of clean) {
          const values = [row.instrumentKey, row.isin, row.day, row.stamp, row.open,
            row.high, row.low, row.close, row.volume, row.oi];
          values.forEach((value, index) => columns[index].push(value));
        }
        await client.query(`
          INSERT INTO athena_upstox_daily_candles
            (instrument_key, isin, session_date, candle_timestamp, open, high, low, close, volume, open_interest)
          SELECT * FROM UNNEST(
            $1::text[], $2::text[], $3::date[], $4::timestamptz[],
            $5::numeric[], $6::numeric[], $7::numeric[], $8::numeric[], $9::bigint[], $10::numeric[]
          )
          ON CONFLICT (instrument_key, session_date) DO UPDATE SET
            candle_timestamp = EXCLUDED.candle_timestamp,
            open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,
            close = EXCLUDED.close, volume = EXCLUDED.volume,
            open_interest = EXCLUDED.open_interest, retrieved_at = NOW()
        `, columns);
        candles += clean.length;
      }

      for (const event of corporate) {
        await client.query(`
          INSERT INTO athena_upstox_corporate_actions
            (isin, event_hash, event_name, effective_date, amount, ratio, event_details, raw_event)
          VALUES ($1,$2,$3,$4::date,$5,$6,$7::jsonb,$8::jsonb)
          ON CONFLICT (isin, event_hash) DO UPDATE SET
            event_name = EXCLUDED.event_name,
            effective_date = EXCLUDED.effective_date,
            amount = EXCLUDED.amount,
            ratio = EXCLUDED.ratio,
            event_details = EXCLUDED.event_details,
            raw_event = EXCLUDED.raw_event,
            retrieved_at = NOW()
        `, [
          event.isin, event.eventHash, event.name, event.effectiveDate, event.amount,
          event.ratio, JSON.stringify(event.details), JSON.stringify(event.raw),
        ]);
        actions += 1;
      }
      instruments += 1;
    }
    await client.query(`
      INSERT INTO athena_upstox_ingestion_runs
        (run_id, status, from_date, to_date, universe_isins, matched_instruments,
         processed_instruments, candle_rows, corporate_action_rows, manifest)
      VALUES ($1, 'running', $2::date, $3::date, $4, $5, $6, $7, $8, $9::jsonb)
      ON CONFLICT (run_id) DO UPDATE SET
        status = 'running',
        processed_instruments = athena_upstox_ingestion_runs.processed_instruments + EXCLUDED.processed_instruments,
        candle_rows = athena_upstox_ingestion_runs.candle_rows + EXCLUDED.candle_rows,
        corporate_action_rows = athena_upstox_ingestion_runs.corporate_action_rows + EXCLUDED.corporate_action_rows,
        manifest = athena_upstox_ingestion_runs.manifest || EXCLUDED.manifest
    `, [
      runId, payload.fromDate, payload.toDate, Number(payload.universeIsins || 0),
      Number(payload.matchedInstruments || 0), instruments, candles, actions,
      JSON.stringify({ lastBatchAt: new Date().toISOString() }),
    ]);
    await client.query("COMMIT");
    return { instruments, candles, corporateActions: actions };
  } catch (error) {
    try { await client.query("ROLLBACK"); } catch (_) {}
    throw error;
  } finally {
    client.release();
  }
}

export async function completeUpstoxIngestion(payload) {
  await ensureUpstoxSchema();
  const runId = String(payload?.runId || "");
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new TypeError("Invalid Upstox ingestion run id.");
  const status = ["complete", "partial", "failed"].includes(payload.status) ? payload.status : "failed";
  const fromDate = String(payload.fromDate || "");
  const toDate = String(payload.toDate || "");
  const datePattern = /^\d{4}-\d{2}-\d{2}$/;
  if (!datePattern.test(fromDate) || !datePattern.test(toDate) || fromDate > toDate) {
    throw new TypeError("Invalid Upstox ingestion date window.");
  }
  const manifest = payload.manifest && typeof payload.manifest === "object" ? payload.manifest : {};
  const values = [
    runId, status, fromDate, toDate,
    Number(payload.universeIsins || 0), Number(payload.matchedInstruments || 0),
    Number(payload.processedInstruments || 0), Number(payload.missingInstruments || 0),
    Number(payload.candleRows || 0), Number(payload.corporateActionRows || 0),
    Number(payload.apiErrors || 0), JSON.stringify(manifest),
  ];
  await getPool().query(`
    INSERT INTO athena_upstox_ingestion_runs
      (run_id,status,from_date,to_date,universe_isins,matched_instruments,processed_instruments,
       missing_instruments,candle_rows,corporate_action_rows,api_errors,manifest,completed_at)
    VALUES ($1,$2,$3::date,$4::date,$5,$6,$7,$8,$9,$10,$11,$12::jsonb,NOW())
    ON CONFLICT (run_id) DO UPDATE SET
      status = EXCLUDED.status, universe_isins = EXCLUDED.universe_isins,
      matched_instruments = EXCLUDED.matched_instruments,
      processed_instruments = EXCLUDED.processed_instruments,
      missing_instruments = EXCLUDED.missing_instruments,
      candle_rows = EXCLUDED.candle_rows,
      corporate_action_rows = EXCLUDED.corporate_action_rows,
      api_errors = EXCLUDED.api_errors,
      manifest = EXCLUDED.manifest, completed_at = NOW()
  `, values);
  await getPool().query(`
    INSERT INTO athena_upstox_corpus_status
      (corpus_key,latest_run_id,status,from_date,to_date,matched_instruments,processed_instruments,
       missing_instruments,candle_rows,corporate_action_rows,updated_at,manifest)
    VALUES ('main',$1,$2,$3::date,$4::date,$5,$6,$7,$8,$9,NOW(),$10::jsonb)
    ON CONFLICT (corpus_key) DO UPDATE SET
      latest_run_id = EXCLUDED.latest_run_id, status = EXCLUDED.status,
      from_date = EXCLUDED.from_date, to_date = EXCLUDED.to_date,
      matched_instruments = EXCLUDED.matched_instruments,
      processed_instruments = EXCLUDED.processed_instruments,
      missing_instruments = EXCLUDED.missing_instruments,
      candle_rows = EXCLUDED.candle_rows,
      corporate_action_rows = EXCLUDED.corporate_action_rows,
      updated_at = NOW(), manifest = EXCLUDED.manifest
  `, [
    runId, status, fromDate, toDate,
    values[5], values[6], values[7], values[8], values[9], JSON.stringify(manifest),
  ]);
  return { runId, status };
}

export async function getUpstoxCorpusStatus() {
  await ensureUpstoxSchema();
  const [result, totalsResult] = await Promise.all([
    getPool().query(`
      SELECT corpus_key, latest_run_id, status, from_date, to_date,
             matched_instruments, processed_instruments, missing_instruments,
             candle_rows, corporate_action_rows, updated_at, manifest
        FROM athena_upstox_corpus_status WHERE corpus_key = 'main'
    `),
    // Health figures must describe the full private corpus, not just rows
    // inserted by the most recent incremental ingestion run.
    getPool().query(`
      SELECT
        (SELECT COUNT(*)::bigint FROM athena_upstox_instruments) AS stored_instruments,
        (SELECT COUNT(DISTINCT instrument_key)::bigint FROM athena_upstox_daily_candles) AS instruments_with_history,
        (SELECT COUNT(*)::bigint FROM athena_upstox_daily_candles) AS stored_candle_rows,
        (SELECT MIN(session_date)::text FROM athena_upstox_daily_candles) AS first_session,
        (SELECT MAX(session_date)::text FROM athena_upstox_daily_candles) AS latest_session,
        (SELECT COUNT(*)::bigint FROM athena_upstox_corporate_actions) AS stored_corporate_action_rows,
        (SELECT COUNT(DISTINCT isin)::bigint FROM athena_upstox_corporate_actions) AS instruments_with_corporate_actions,
        (SELECT MIN(effective_date)::text FROM athena_upstox_corporate_actions) AS first_corporate_action_date,
        (SELECT MAX(effective_date)::text FROM athena_upstox_corporate_actions) AS latest_corporate_action_date
    `)
  ]);
  if (!result.rowCount) return { status: "not_started" };
  const row = result.rows[0];
  const totals = totalsResult.rows[0] || {};
  const manifest = row.manifest && typeof row.manifest === "object" ? row.manifest : {};
  const matchedInstruments = Number(row.matched_instruments || 0);
  const processedInstruments = Number(row.processed_instruments || 0);
  const missingInstruments = Number(row.missing_instruments || 0);
  const universeInstruments = Number(manifest.nse_pit_isins || matchedInstruments);
  const historyCoveragePct = universeInstruments > 0
    ? Number((processedInstruments / universeInstruments * 100).toFixed(2))
    : null;
  const storedInstruments = Number(totals.stored_instruments || 0);
  const instrumentsWithHistory = Number(totals.instruments_with_history || 0);
  return {
    status: row.status,
    latestRunId: row.latest_run_id,
    fromDate: totals.first_session || row.from_date,
    toDate: totals.latest_session || row.to_date,
    matchedInstruments,
    processedInstruments,
    missingInstruments,
    universeInstruments,
    historyCoveragePct,
    storedInstruments,
    instrumentsWithHistory,
    instrumentsWithoutHistory: Math.max(0, storedInstruments - instrumentsWithHistory),
    // Backward-compatible names now correctly mean cumulative stored totals.
    candleRows: Number(totals.stored_candle_rows || 0),
    corporateActionRows: Number(totals.stored_corporate_action_rows || 0),
    corporateActionInstrumentCount: Number(totals.instruments_with_corporate_actions || 0),
    firstCorporateActionDate: totals.first_corporate_action_date || null,
    latestCorporateActionDate: totals.latest_corporate_action_date || null,
    latestSession: totals.latest_session || null,
    latestRun: {
      candleRows: Number(row.candle_rows || 0),
      corporateActionRows: Number(row.corporate_action_rows || 0),
      matchedInstruments,
      processedInstruments,
      missingInstruments,
      status: row.status,
      completedAt: row.updated_at ? new Date(row.updated_at).toISOString() : null,
    },
    updatedAt: new Date(row.updated_at).toISOString(),
    manifest,
  };
}

export async function getUpstoxInstrumentKeysByIsins(isins) {
  await ensureUpstoxSchema();
  const clean = [...new Set((Array.isArray(isins) ? isins : [])
    .map((value) => String(value || "").trim().toUpperCase())
    .filter((value) => /^INE[A-Z0-9]{9}$/.test(value)))];
  if (!clean.length) return [];
  const result = await getPool().query(`
    SELECT DISTINCT ON (isin) isin, instrument_key, trading_symbol,
           source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE isin = ANY($1::text[])
       AND instrument_key = 'NSE_EQ|' || isin
     ORDER BY isin, source_master_asof DESC NULLS LAST, last_seen_at DESC
  `, [clean]);
  return result.rows.map((row) => ({
    isin: row.isin,
    instrumentKey: row.instrument_key,
    symbol: row.trading_symbol,
    sourceMasterAsOf: row.source_master_asof,
  }));
}


export function currentPitMembership(records, asOfDate) {
  const date = String(asOfDate || new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
  }).format(new Date())).slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new TypeError("A valid AMFI as-of date is required.");
  const matches = (Array.isArray(records) ? records : [])
    .filter((item) => {
      const from = String(item?.valid_from || "").slice(0, 10);
      const to = String(item?.valid_to || "").slice(0, 10);
      return /^\d{4}-\d{2}-\d{2}$/.test(from) &&
        from <= date && (!to || to >= date);
    })
    .sort((a, b) => String(b.valid_from).localeCompare(String(a.valid_from)));
  if (matches.length > 1 && String(matches[0].valid_from) === String(matches[1].valid_from)) {
    throw new Error("Overlapping point-in-time AMFI membership records are ambiguous.");
  }
  return matches[0] || null;
}

export async function findUpstoxInstrumentBySymbol(symbolValue) {
  await ensureUpstoxSchema();
  const symbol = String(symbolValue || "").trim().toUpperCase();
  if (!/^[A-Z0-9&.-]{1,40}$/.test(symbol)) throw new TypeError("A valid Upstox trading symbol is required.");
  const result = await getPool().query(`
    SELECT isin, instrument_key, trading_symbol, instrument_name,
           pit_membership, source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE trading_symbol = $1 AND segment = 'NSE_EQ' AND instrument_type = 'EQ'
     ORDER BY source_master_asof DESC NULLS LAST, last_seen_at DESC
     LIMIT 2
  `, [symbol]);
  if (result.rowCount !== 1) {
    throw new Error(result.rowCount ? "Upstox instrument symbol is ambiguous." : "Symbol is not present in the synced Upstox small/mid-cap universe.");
  }
  const row = result.rows[0];
  const memberships = Array.isArray(row.pit_membership) ? row.pit_membership : [];
  const currentMembership = currentPitMembership(memberships);
  return {
    isin: row.isin, instrumentKey: row.instrument_key, symbol: row.trading_symbol,
    name: row.instrument_name || row.trading_symbol,
    memberships, currentMembership,
    marketCapClass: currentMembership?.category || null,
    masterAsOf: row.source_master_asof || null,
  };
}

export async function searchUpstoxInstruments(queryValue, limit = 20) {
  await ensureUpstoxSchema();
  const query = String(queryValue || "").trim().toUpperCase();
  const count = Number(limit);
  if (query.length < 1 || query.length > 40) throw new TypeError("Provide a short stock symbol or company-name search.");
  if (!Number.isSafeInteger(count) || count < 1 || count > 30) throw new TypeError("Instrument search limit must be between 1 and 30.");
  const result = await getPool().query(`
    SELECT isin, trading_symbol, instrument_name, pit_membership,
           source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE segment = 'NSE_EQ' AND instrument_type = 'EQ'
       AND (trading_symbol ILIKE $1 OR instrument_name ILIKE $1)
     ORDER BY trading_symbol
     LIMIT $2
  `, ["%" + query + "%", Math.min(1000, count * 20)]);
  const asOfDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  return result.rows.map(row => {
    const pitMembership = Array.isArray(row.pit_membership) ? row.pit_membership : [];
    const currentMembership = currentPitMembership(pitMembership, asOfDate);
    return {
      symbol: row.trading_symbol, series: "EQ", name: row.instrument_name || row.trading_symbol,
      isin: row.isin, marketCapClass: currentMembership?.category || null,
      pitMembership, currentMembership,
      masterAsOf: row.source_master_asof || null,
    };
  }).filter(row => ["Small Cap", "Mid Cap"].includes(row.marketCapClass)).slice(0, count);
}

export async function getUpstoxDailyCandlesByIsin(isin, limit = 600) {
  await ensureUpstoxSchema();
  const clean = String(isin || "").trim().toUpperCase();
  const count = Number(limit);
  if (!/^INE[A-Z0-9]{9}$/.test(clean)) throw new TypeError("A valid ISIN is required.");
  if (!Number.isSafeInteger(count) || count < 1 || count > 1000) {
    throw new TypeError("Candle history limit must be between 1 and 1000.");
  }
  const result = await getPool().query(`
    SELECT session_date::text AS date,
           open::float8 AS open, high::float8 AS high,
           low::float8 AS low, close::float8 AS close,
           volume::float8 AS volume,
           candle_timestamp::text AS timestamp
      FROM athena_upstox_daily_candles
     WHERE isin = $1
     ORDER BY session_date DESC
     LIMIT $2
  `, [clean, count]);
  return result.rows.reverse();
}

export async function getUpstoxCorporateActionsByIsin(isin) {
  await ensureUpstoxSchema();
  const clean = String(isin || "").trim().toUpperCase();
  if (!/^INE[A-Z0-9]{9}$/.test(clean)) throw new TypeError("A valid ISIN is required.");
  const result = await getPool().query(`
    SELECT event_name, effective_date::text AS effective_date,
           amount::float8 AS amount, ratio, event_details
      FROM athena_upstox_corporate_actions
     WHERE isin = $1
     ORDER BY effective_date NULLS FIRST, event_hash
  `, [clean]);
  return result.rows;
}


/**
 * Read-only, token-gated export for private model research jobs.
 * The caller must authenticate at the HTTP bridge; no market data is exposed
 * through the public dashboard routes.
 */
export async function exportUpstoxDataset({
  kind, fromDate, toDate, offset = 0, limit = 5000,
  cursorDate = null, cursorIsin = null, includeTotal = true,
}) {
  await ensureUpstoxSchema();
  const pageOffset = Number(offset);
  const pageLimit = Number(limit);
  if (!Number.isSafeInteger(pageOffset) || pageOffset < 0) {
    throw new TypeError("Export offset must be a non-negative integer.");
  }
  if (!Number.isSafeInteger(pageLimit) || pageLimit < 1 || pageLimit > 10000) {
    throw new TypeError("Export limit must be between 1 and 10000.");
  }

  let countSql;
  let rowsSql;
  let params = [];
  let countParams = [];
  if (kind === "instruments") {
    countSql = "SELECT COUNT(*)::int AS total FROM athena_upstox_instruments";
    rowsSql = `
      SELECT isin, trading_symbol, instrument_name, pit_membership,
             source_master_asof::text AS source_master_asof,
             corporate_actions_checked_at
        FROM athena_upstox_instruments
       ORDER BY isin
       LIMIT $1 OFFSET $2
    `;
    params = [pageLimit, pageOffset];
  } else if (kind === "candles") {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(String(fromDate || ""))
        || !/^\d{4}-\d{2}-\d{2}$/.test(String(toDate || ""))
        || String(fromDate) > String(toDate)) {
      throw new TypeError("Candle export requires a valid inclusive date window.");
    }
    countSql = `
      SELECT COUNT(*)::bigint AS total
        FROM athena_upstox_daily_candles
       WHERE session_date BETWEEN $1::date AND $2::date
    `;
    if (cursorDate !== null || cursorIsin !== null) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(String(cursorDate || ""))
          || !/^INE[A-Z0-9]{9}$/.test(String(cursorIsin || ""))) {
        throw new TypeError("Candle export cursor is invalid.");
      }
      rowsSql = `
        SELECT c.isin,
               c.session_date::text AS session_date,
               c.open::text AS open, c.high::text AS high,
               c.low::text AS low, c.close::text AS close,
               c.volume::text AS volume,
               c.candle_timestamp::text AS candle_timestamp
          FROM athena_upstox_daily_candles c
         WHERE c.session_date BETWEEN $1::date AND $2::date
           AND (c.session_date, c.isin) > ($3::date, $4::text)
         ORDER BY c.session_date, c.isin
         LIMIT $5
      `;
      params = [String(fromDate), String(toDate), String(cursorDate), String(cursorIsin), pageLimit];
    } else {
      rowsSql = `
        SELECT c.isin,
               c.session_date::text AS session_date,
               c.open::text AS open, c.high::text AS high,
               c.low::text AS low, c.close::text AS close,
               c.volume::text AS volume,
               c.candle_timestamp::text AS candle_timestamp
          FROM athena_upstox_daily_candles c
         WHERE c.session_date BETWEEN $1::date AND $2::date
         ORDER BY c.session_date, c.isin
         LIMIT $3 OFFSET $4
      `;
      params = [String(fromDate), String(toDate), pageLimit, pageOffset];
    }
    countParams = [String(fromDate), String(toDate)];
  } else if (kind === "actions") {
    countSql = "SELECT COUNT(*)::int AS total FROM athena_upstox_corporate_actions";
    rowsSql = `
      SELECT isin, event_name, effective_date::text AS effective_date,
             amount::text AS amount, ratio, event_details, raw_event
        FROM athena_upstox_corporate_actions
       ORDER BY isin, effective_date NULLS FIRST, event_hash
       LIMIT $1 OFFSET $2
    `;
    params = [pageLimit, pageOffset];
  } else {
    throw new TypeError("Export kind must be instruments, candles, or actions.");
  }

  const [count, page] = await Promise.all([
    includeTotal ? getPool().query(countSql, countParams) : Promise.resolve(null),
    getPool().query(rowsSql, params),
  ]);
  const rows = page.rows;
  const last = rows.at(-1);
  const nextCursor = kind === "candles" && rows.length
    ? { sessionDate: last.session_date, isin: last.isin }
    : null;
  return {
    kind,
    total: count ? Number(count.rows[0]?.total || 0) : null,
    offset: pageOffset,
    limit: pageLimit,
    rows,
    nextCursor,
  };
}


export async function saveUpstoxResearchReport(payload) {
  await ensureUpstoxSchema();
  if (!payload || payload.schemaVersion !== 1
      || payload.status !== "research_rank_only"
      || payload.provider !== "UPSTOX_HISTORICAL_CANDLE_V3"
      || !/^\d{4}-\d{2}-\d{2}$/.test(String(payload.forecastDate || ""))
      || payload.trainingStarted !== true
      || payload.probabilitiesAllowed !== false
      || payload.predictedReturnsAllowed !== false
      || payload.expectedReturnsAllowed !== false
      || payload.paperTradeAdmissions !== 0
      || !Array.isArray(payload.topCandidates)
      || payload.topCandidates.length !== 5) {
    throw new TypeError("The private Upstox research report failed its schema or safety contract.");
  }
  const candidates = payload.topCandidates.map((item, index) => {
    const rank = Number(item?.rank);
    const symbol = String(item?.symbol || "").trim().toUpperCase();
    const marketCapClass = String(item?.marketCapClass || "");
    const rankScore = Number(item?.rankScore);
    if (rank !== index + 1 || !/^[A-Z0-9&.-]{1,30}$/.test(symbol)
        || !["Small Cap", "Mid Cap"].includes(marketCapClass)
        || !Number.isFinite(rankScore) || rankScore < 0 || rankScore > 100) {
      throw new TypeError("A private Upstox research candidate failed validation.");
    }
    return { rank, symbol, marketCapClass, rankScore };
  });
  const report = {
    schemaVersion: 1,
    status: "research_rank_only",
    model: String(payload.model || "Athena Upstox Intraday Ensemble v1"),
    provider: "UPSTOX_HISTORICAL_CANDLE_V3",
    updatedAt: String(payload.updatedAt || new Date().toISOString()),
    forecastDate: String(payload.forecastDate),
    trainingStarted: true,
    trainingRows: Number(payload.trainingRows) || 0,
    trainingSessions: Number(payload.trainingSessions) || 0,
    walkForward: payload.walkForward && typeof payload.walkForward === "object" ? payload.walkForward : {},
    topCandidates: candidates,
    universeCoverage: payload.universeCoverage && typeof payload.universeCoverage === "object" ? payload.universeCoverage : {},
    target: String(payload.target || ""),
    featureBasis: String(payload.featureBasis || ""),
    corporateActionAdjustmentRequired: false,
    corporateActionRationale: String(payload.corporateActionRationale || ""),
    grossPerformanceOnly: true,
    probabilitiesAllowed: false,
    predictedReturnsAllowed: false,
    expectedReturnsAllowed: false,
    paperTradeAdmissions: 0,
    releaseReady: false,
    notes: Array.isArray(payload.notes) ? payload.notes.slice(0, 10).map(x => String(x).slice(0, 300)) : [],
  };
  await getPool().query(
    `INSERT INTO athena_upstox_research_report (report_key, report, updated_at)
     VALUES ('latest', $1::jsonb, NOW())
     ON CONFLICT (report_key) DO UPDATE
       SET report = EXCLUDED.report, updated_at = NOW()`,
    [JSON.stringify(report)],
  );
  return { status: "stored", forecastDate: report.forecastDate, candidateCount: candidates.length };
}

export async function getFundamentalResearchReport() {
  await ensureUpstoxSchema();
  const result = await getPool().query(
    "SELECT report, updated_at::text AS updated_at FROM athena_fundamental_research_report WHERE report_key = 'latest'"
  );
  if (!result.rowCount) return null;
  return { ...result.rows[0].report, storedAt: result.rows[0].updated_at };
}

export async function getUpstoxResearchReport() {
  await ensureUpstoxSchema();
  const result = await getPool().query(
    "SELECT report, updated_at::text AS updated_at FROM athena_upstox_research_report WHERE report_key = 'latest'"
  );
  if (!result.rowCount) return null;
  const report = result.rows[0].report;
  return { ...report, storedAt: result.rows[0].updated_at };
}
)
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_instruments_isin_idx
          ON athena_upstox_instruments (isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_daily_candles (
          instrument_key TEXT NOT NULL REFERENCES athena_upstox_instruments(instrument_key) ON DELETE CASCADE,
          isin TEXT NOT NULL,
          session_date DATE NOT NULL,
          candle_timestamp TIMESTAMPTZ NOT NULL,
          open NUMERIC(18,6) NOT NULL,
          high NUMERIC(18,6) NOT NULL,
          low NUMERIC(18,6) NOT NULL,
          close NUMERIC(18,6) NOT NULL,
          volume BIGINT NOT NULL,
          open_interest NUMERIC(24,6),
          retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY (instrument_key, session_date),
          CHECK (open > 0 AND high > 0 AND low > 0 AND close > 0),
          CHECK (high >= GREATEST(open, close, low)),
          CHECK (low <= LEAST(open, close, high)),
          CHECK (volume >= 0)
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_daily_candles_date_idx
          ON athena_upstox_daily_candles (session_date, isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_corporate_actions (
          isin TEXT NOT NULL,
          event_hash TEXT NOT NULL,
          event_name TEXT NOT NULL,
          effective_date DATE,
          amount NUMERIC(24,8),
          ratio TEXT,
          event_details JSONB NOT NULL DEFAULT '[]'::jsonb,
          raw_event JSONB NOT NULL,
          retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY (isin, event_hash),
          CHECK (isin ~ '^INE[A-Z0-9]{9}$')
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_corporate_actions_date_idx
          ON athena_upstox_corporate_actions (effective_date, isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_ingestion_runs (
          run_id TEXT PRIMARY KEY,
          status TEXT NOT NULL,
          from_date DATE NOT NULL,
          to_date DATE NOT NULL,
          universe_isins INTEGER NOT NULL DEFAULT 0,
          matched_instruments INTEGER NOT NULL DEFAULT 0,
          processed_instruments INTEGER NOT NULL DEFAULT 0,
          missing_instruments INTEGER NOT NULL DEFAULT 0,
          candle_rows INTEGER NOT NULL DEFAULT 0,
          corporate_action_rows INTEGER NOT NULL DEFAULT 0,
          api_errors INTEGER NOT NULL DEFAULT 0,
          manifest JSONB NOT NULL DEFAULT '{}'::jsonb,
          started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          completed_at TIMESTAMPTZ
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_ingestion_runs_started_idx
          ON athena_upstox_ingestion_runs (started_at DESC);

        CREATE TABLE IF NOT EXISTS athena_upstox_corpus_status (
          corpus_key TEXT PRIMARY KEY DEFAULT 'main',
          latest_run_id TEXT,
          status TEXT NOT NULL,
          from_date DATE,
          to_date DATE,
          matched_instruments INTEGER NOT NULL DEFAULT 0,
          processed_instruments INTEGER NOT NULL DEFAULT 0,
          missing_instruments INTEGER NOT NULL DEFAULT 0,
          candle_rows BIGINT NOT NULL DEFAULT 0,
          corporate_action_rows BIGINT NOT NULL DEFAULT 0,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          manifest JSONB NOT NULL DEFAULT '{}'::jsonb
        );
        CREATE TABLE IF NOT EXISTS athena_upstox_research_report (
          report_key TEXT PRIMARY KEY DEFAULT 'latest',
          report JSONB NOT NULL,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS athena_fundamental_research_report (
          report_key TEXT PRIMARY KEY DEFAULT 'latest',
          report JSONB NOT NULL,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
      `);
      // CREATE TABLE IF NOT EXISTS does not evolve existing Neon installations.
      await getPool().query(
        "ALTER TABLE athena_upstox_instruments ADD COLUMN IF NOT EXISTS history_coverage_from DATE"
      );
      // Expand the original NSE-only key constraint to support a verified BSE
      // fallback for the same point-in-time issuer ISIN.
      await getPool().query(`
        ALTER TABLE athena_upstox_instruments
          DROP CONSTRAINT IF EXISTS athena_upstox_instruments_check,
          DROP CONSTRAINT IF EXISTS athena_upstox_instruments_exchange_key_check
      `);
      await getPool().query(`
        ALTER TABLE athena_upstox_instruments
          ADD CONSTRAINT athena_upstox_instruments_exchange_key_check
          CHECK (
            (segment = 'NSE_EQ' AND exchange = 'NSE' AND instrument_key = 'NSE_EQ|' || isin)
            OR
            (segment = 'BSE_EQ' AND exchange = 'BSE' AND instrument_key = 'BSE_EQ|' || isin)
          )
      `);
      return true;
    })().catch((error) => {
      schemaPromise = null;
      throw error;
    });
  }
  return schemaPromise;
}

function cleanInstrument(value) {
  const isin = String(value?.isin || "").trim().toUpperCase();
  const instrumentKey = String(value?.instrument_key || "").trim();
  const symbol = String(value?.trading_symbol || "").trim().toUpperCase();
  const segment = String(value?.segment || "");
  const exchange = String(value?.exchange || "");
  if (!/^INE[A-Z0-9]{9}$/.test(isin)) throw new TypeError("Invalid ISIN in Upstox instrument.");
  const validListing = (
    (segment === "NSE_EQ" && exchange === "NSE")
    || (segment === "BSE_EQ" && exchange === "BSE")
  );
  if (!validListing || instrumentKey !== segment + "|" + isin) {
    throw new TypeError("Upstox instrument key does not match a supported EQ listing and its ISIN.");
  }
  if (!/^[A-Z0-9&.\\-]{1,40}$/.test(symbol)) throw new TypeError("Invalid Upstox trading symbol.");
  if (value?.instrument_type !== "EQ") {
    throw new TypeError("Only NSE/BSE main-board EQ instruments are admitted.");
  }
  const memberships = Array.isArray(value.pit_membership) ? value.pit_membership.slice(0, 10) : [];
  const historyCoverageFrom = value.history_coverage_from
    ? String(value.history_coverage_from).trim() : null;
  if (historyCoverageFrom && !/^\\d{4}-\\d{2}-\\d{2}$/.test(historyCoverageFrom)) {
    throw new TypeError("Invalid historical coverage marker.");
  }
  return {
    isin,
    instrumentKey,
    symbol,
    name: String(value.instrument_name || symbol).slice(0, 160),
    segment,
    type: "EQ",
    exchange,
    memberships,
    masterAsOf: value.source_master_asof || null,
    historyCoverageFrom,
  };
}

function cleanCandles(rows, isin, instrumentKey) {
  if (!Array.isArray(rows) || rows.length > 650) throw new TypeError("Invalid Upstox daily-candle collection.");
  const result = [];
  const seen = new Set();
  for (const row of rows) {
    if (!Array.isArray(row) || row.length < 6) throw new TypeError("Invalid Upstox candle row.");
    const stamp = String(row[0] || "");
    const day = stamp.slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || seen.has(day)) throw new TypeError("Invalid or duplicate Upstox candle date.");
    seen.add(day);
    const nums = row.slice(1, 6).map(Number);
    if (!nums.every(Number.isFinite)) throw new TypeError("Non-numeric Upstox OHLCV candle.");
    const [open, high, low, close, volume] = nums;
    if (Math.min(open, high, low, close) <= 0 || volume < 0
        || high < Math.max(open, close, low) || low > Math.min(open, close, high)) {
      throw new TypeError("Upstox candle failed OHLCV consistency checks.");
    }
    const oi = row.length > 6 && row[6] !== null ? Number(row[6]) : null;
    if (oi !== null && !Number.isFinite(oi)) throw new TypeError("Invalid Upstox open interest.");
    result.push({ instrumentKey, isin, day, stamp, open, high, low, close, volume: Math.trunc(volume), oi });
  }
  return result;
}

function cleanActions(rows, isin) {
  if (!Array.isArray(rows) || rows.length > 250) throw new TypeError("Invalid Upstox corporate-action collection.");
  return rows.map((event) => {
    if (!event || typeof event !== "object" || Array.isArray(event)) {
      throw new TypeError("Invalid Upstox corporate-action event.");
    }
    const raw = JSON.stringify(event);
    const eventHash = createHash("sha256").update(raw).digest("hex");
    const details = Array.isArray(event.event_details) ? event.event_details : [];
    const effectiveRaw = String(event.expiry_date || "").trim();
    let effectiveDate = null;
    if (/^\d{1,2} [A-Za-z]{3} \d{4}$/.test(effectiveRaw)) {
      const parsed = new Date(effectiveRaw + " 00:00:00 GMT");
      if (!Number.isNaN(parsed.getTime())) effectiveDate = parsed.toISOString().slice(0, 10);
    }
    const amount = event.amount === null || event.amount === undefined || event.amount === ""
      ? null : Number(event.amount);
    if (amount !== null && !Number.isFinite(amount)) throw new TypeError("Invalid corporate-action amount.");
    return {
      isin,
      eventHash,
      name: String(event.name || "Unknown").slice(0, 80),
      effectiveDate,
      amount,
      ratio: event.ratio === null || event.ratio === undefined ? null : String(event.ratio).slice(0, 80),
      details,
      raw: event,
    };
  });
}

export async function getUpstoxSyncState() {
  await ensureUpstoxSchema();
  const result = await getPool().query(`
    SELECT i.isin,
           COALESCE(MIN(c.session_date)::text, '') AS first_session,
           COALESCE(MAX(c.session_date)::text, '') AS latest_session,
           COUNT(c.session_date)::int AS candle_count,
           i.history_coverage_from::text AS history_coverage_from,
           i.corporate_actions_checked_at
      FROM athena_upstox_instruments i
      LEFT JOIN athena_upstox_daily_candles c ON c.instrument_key = i.instrument_key
     GROUP BY i.isin, i.history_coverage_from, i.corporate_actions_checked_at
  `);
  return Object.fromEntries(result.rows.map((row) => [row.isin, {
    first_session: row.first_session || null,
    latest_session: row.latest_session || null,
    candle_count: Number(row.candle_count || 0),
    history_coverage_from: row.history_coverage_from || null,
    corporate_actions_checked_at: row.corporate_actions_checked_at
      ? new Date(row.corporate_actions_checked_at).toISOString() : null,
  }]));
}

export async function ingestUpstoxBatch(payload) {
  await ensureUpstoxSchema();
  if (!payload || payload.schemaVersion !== 1 || !Array.isArray(payload.instruments)
      || payload.instruments.length < 1 || payload.instruments.length > 12) {
    throw new TypeError("Upstox ingestion batch schema or size is invalid.");
  }
  const runId = String(payload.runId || "");
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new TypeError("Invalid Upstox ingestion run id.");

  const client = await getPool().connect();
  let instruments = 0, candles = 0, actions = 0;
  try {
    await client.query("BEGIN");
    for (const item of payload.instruments) {
      const meta = cleanInstrument(item);
      const clean = cleanCandles(item.candles || [], meta.isin, meta.instrumentKey);
      const corporate = cleanActions(item.corporate_actions || [], meta.isin);
      if (meta.segment === "BSE_EQ") {
        // Replace an empty legacy NSE placeholder only. Never delete verified
        // NSE candle history when a BSE fallback is ingested.
        await client.query(`
          DELETE FROM athena_upstox_instruments i
           WHERE i.isin = $1 AND i.segment = 'NSE_EQ'
             AND NOT EXISTS (
               SELECT 1 FROM athena_upstox_daily_candles c
                WHERE c.instrument_key = i.instrument_key
             )
        `, [meta.isin]);
      }
      await client.query(`
        INSERT INTO athena_upstox_instruments
          (instrument_key, isin, trading_symbol, instrument_name, segment, instrument_type, exchange,
           pit_membership, source_master_asof, corporate_actions_checked_at,
           history_coverage_from, last_seen_at)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::date,
                CASE WHEN $10::boolean THEN NOW() ELSE NULL END, $11::date, NOW())
        ON CONFLICT (instrument_key) DO UPDATE SET
          isin = EXCLUDED.isin,
          trading_symbol = EXCLUDED.trading_symbol,
          instrument_name = EXCLUDED.instrument_name,
          segment = EXCLUDED.segment,
          instrument_type = EXCLUDED.instrument_type,
          exchange = EXCLUDED.exchange,
          pit_membership = EXCLUDED.pit_membership,
          source_master_asof = EXCLUDED.source_master_asof,
          corporate_actions_checked_at = CASE WHEN $10::boolean
            THEN NOW() ELSE athena_upstox_instruments.corporate_actions_checked_at END,
          history_coverage_from = CASE WHEN $11::date IS NOT NULL
            THEN LEAST(
              COALESCE(athena_upstox_instruments.history_coverage_from, $11::date),
              $11::date
            )
            ELSE athena_upstox_instruments.history_coverage_from END,
          last_seen_at = NOW()
      `, [
        meta.instrumentKey, meta.isin, meta.symbol, meta.name, meta.segment, meta.type,
        meta.exchange, JSON.stringify(meta.memberships), meta.masterAsOf,
        item.corporate_actions_checked === true, meta.historyCoverageFrom,
      ]);

      if (clean.length) {
        const columns = Array.from({ length: 10 }, () => []);
        for (const row of clean) {
          const values = [row.instrumentKey, row.isin, row.day, row.stamp, row.open,
            row.high, row.low, row.close, row.volume, row.oi];
          values.forEach((value, index) => columns[index].push(value));
        }
        await client.query(`
          INSERT INTO athena_upstox_daily_candles
            (instrument_key, isin, session_date, candle_timestamp, open, high, low, close, volume, open_interest)
          SELECT * FROM UNNEST(
            $1::text[], $2::text[], $3::date[], $4::timestamptz[],
            $5::numeric[], $6::numeric[], $7::numeric[], $8::numeric[], $9::bigint[], $10::numeric[]
          )
          ON CONFLICT (instrument_key, session_date) DO UPDATE SET
            candle_timestamp = EXCLUDED.candle_timestamp,
            open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,
            close = EXCLUDED.close, volume = EXCLUDED.volume,
            open_interest = EXCLUDED.open_interest, retrieved_at = NOW()
        `, columns);
        candles += clean.length;
      }

      for (const event of corporate) {
        await client.query(`
          INSERT INTO athena_upstox_corporate_actions
            (isin, event_hash, event_name, effective_date, amount, ratio, event_details, raw_event)
          VALUES ($1,$2,$3,$4::date,$5,$6,$7::jsonb,$8::jsonb)
          ON CONFLICT (isin, event_hash) DO UPDATE SET
            event_name = EXCLUDED.event_name,
            effective_date = EXCLUDED.effective_date,
            amount = EXCLUDED.amount,
            ratio = EXCLUDED.ratio,
            event_details = EXCLUDED.event_details,
            raw_event = EXCLUDED.raw_event,
            retrieved_at = NOW()
        `, [
          event.isin, event.eventHash, event.name, event.effectiveDate, event.amount,
          event.ratio, JSON.stringify(event.details), JSON.stringify(event.raw),
        ]);
        actions += 1;
      }
      instruments += 1;
    }
    await client.query(`
      INSERT INTO athena_upstox_ingestion_runs
        (run_id, status, from_date, to_date, universe_isins, matched_instruments,
         processed_instruments, candle_rows, corporate_action_rows, manifest)
      VALUES ($1, 'running', $2::date, $3::date, $4, $5, $6, $7, $8, $9::jsonb)
      ON CONFLICT (run_id) DO UPDATE SET
        status = 'running',
        processed_instruments = athena_upstox_ingestion_runs.processed_instruments + EXCLUDED.processed_instruments,
        candle_rows = athena_upstox_ingestion_runs.candle_rows + EXCLUDED.candle_rows,
        corporate_action_rows = athena_upstox_ingestion_runs.corporate_action_rows + EXCLUDED.corporate_action_rows,
        manifest = athena_upstox_ingestion_runs.manifest || EXCLUDED.manifest
    `, [
      runId, payload.fromDate, payload.toDate, Number(payload.universeIsins || 0),
      Number(payload.matchedInstruments || 0), instruments, candles, actions,
      JSON.stringify({ lastBatchAt: new Date().toISOString() }),
    ]);
    await client.query("COMMIT");
    return { instruments, candles, corporateActions: actions };
  } catch (error) {
    try { await client.query("ROLLBACK"); } catch (_) {}
    throw error;
  } finally {
    client.release();
  }
}

export async function completeUpstoxIngestion(payload) {
  await ensureUpstoxSchema();
  const runId = String(payload?.runId || "");
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new TypeError("Invalid Upstox ingestion run id.");
  const status = ["complete", "partial", "failed"].includes(payload.status) ? payload.status : "failed";
  const fromDate = String(payload.fromDate || "");
  const toDate = String(payload.toDate || "");
  const datePattern = /^\d{4}-\d{2}-\d{2}$/;
  if (!datePattern.test(fromDate) || !datePattern.test(toDate) || fromDate > toDate) {
    throw new TypeError("Invalid Upstox ingestion date window.");
  }
  const manifest = payload.manifest && typeof payload.manifest === "object" ? payload.manifest : {};
  const values = [
    runId, status, fromDate, toDate,
    Number(payload.universeIsins || 0), Number(payload.matchedInstruments || 0),
    Number(payload.processedInstruments || 0), Number(payload.missingInstruments || 0),
    Number(payload.candleRows || 0), Number(payload.corporateActionRows || 0),
    Number(payload.apiErrors || 0), JSON.stringify(manifest),
  ];
  await getPool().query(`
    INSERT INTO athena_upstox_ingestion_runs
      (run_id,status,from_date,to_date,universe_isins,matched_instruments,processed_instruments,
       missing_instruments,candle_rows,corporate_action_rows,api_errors,manifest,completed_at)
    VALUES ($1,$2,$3::date,$4::date,$5,$6,$7,$8,$9,$10,$11,$12::jsonb,NOW())
    ON CONFLICT (run_id) DO UPDATE SET
      status = EXCLUDED.status, universe_isins = EXCLUDED.universe_isins,
      matched_instruments = EXCLUDED.matched_instruments,
      processed_instruments = EXCLUDED.processed_instruments,
      missing_instruments = EXCLUDED.missing_instruments,
      candle_rows = EXCLUDED.candle_rows,
      corporate_action_rows = EXCLUDED.corporate_action_rows,
      api_errors = EXCLUDED.api_errors,
      manifest = EXCLUDED.manifest, completed_at = NOW()
  `, values);
  await getPool().query(`
    INSERT INTO athena_upstox_corpus_status
      (corpus_key,latest_run_id,status,from_date,to_date,matched_instruments,processed_instruments,
       missing_instruments,candle_rows,corporate_action_rows,updated_at,manifest)
    VALUES ('main',$1,$2,$3::date,$4::date,$5,$6,$7,$8,$9,NOW(),$10::jsonb)
    ON CONFLICT (corpus_key) DO UPDATE SET
      latest_run_id = EXCLUDED.latest_run_id, status = EXCLUDED.status,
      from_date = EXCLUDED.from_date, to_date = EXCLUDED.to_date,
      matched_instruments = EXCLUDED.matched_instruments,
      processed_instruments = EXCLUDED.processed_instruments,
      missing_instruments = EXCLUDED.missing_instruments,
      candle_rows = EXCLUDED.candle_rows,
      corporate_action_rows = EXCLUDED.corporate_action_rows,
      updated_at = NOW(), manifest = EXCLUDED.manifest
  `, [
    runId, status, fromDate, toDate,
    values[5], values[6], values[7], values[8], values[9], JSON.stringify(manifest),
  ]);
  return { runId, status };
}

export async function getUpstoxCorpusStatus() {
  await ensureUpstoxSchema();
  const [result, totalsResult] = await Promise.all([
    getPool().query(`
      SELECT corpus_key, latest_run_id, status, from_date, to_date,
             matched_instruments, processed_instruments, missing_instruments,
             candle_rows, corporate_action_rows, updated_at, manifest
        FROM athena_upstox_corpus_status WHERE corpus_key = 'main'
    `),
    // Health figures must describe the full private corpus, not just rows
    // inserted by the most recent incremental ingestion run.
    getPool().query(`
      SELECT
        (SELECT COUNT(*)::bigint FROM athena_upstox_instruments) AS stored_instruments,
        (SELECT COUNT(DISTINCT instrument_key)::bigint FROM athena_upstox_daily_candles) AS instruments_with_history,
        (SELECT COUNT(*)::bigint FROM athena_upstox_daily_candles) AS stored_candle_rows,
        (SELECT MIN(session_date)::text FROM athena_upstox_daily_candles) AS first_session,
        (SELECT MAX(session_date)::text FROM athena_upstox_daily_candles) AS latest_session,
        (SELECT COUNT(*)::bigint FROM athena_upstox_corporate_actions) AS stored_corporate_action_rows,
        (SELECT COUNT(DISTINCT isin)::bigint FROM athena_upstox_corporate_actions) AS instruments_with_corporate_actions,
        (SELECT MIN(effective_date)::text FROM athena_upstox_corporate_actions) AS first_corporate_action_date,
        (SELECT MAX(effective_date)::text FROM athena_upstox_corporate_actions) AS latest_corporate_action_date
    `)
  ]);
  if (!result.rowCount) return { status: "not_started" };
  const row = result.rows[0];
  const totals = totalsResult.rows[0] || {};
  const manifest = row.manifest && typeof row.manifest === "object" ? row.manifest : {};
  const matchedInstruments = Number(row.matched_instruments || 0);
  const processedInstruments = Number(row.processed_instruments || 0);
  const missingInstruments = Number(row.missing_instruments || 0);
  const universeInstruments = Number(manifest.nse_pit_isins || matchedInstruments);
  const historyCoveragePct = universeInstruments > 0
    ? Number((processedInstruments / universeInstruments * 100).toFixed(2))
    : null;
  const storedInstruments = Number(totals.stored_instruments || 0);
  const instrumentsWithHistory = Number(totals.instruments_with_history || 0);
  return {
    status: row.status,
    latestRunId: row.latest_run_id,
    fromDate: totals.first_session || row.from_date,
    toDate: totals.latest_session || row.to_date,
    matchedInstruments,
    processedInstruments,
    missingInstruments,
    universeInstruments,
    historyCoveragePct,
    storedInstruments,
    instrumentsWithHistory,
    instrumentsWithoutHistory: Math.max(0, storedInstruments - instrumentsWithHistory),
    // Backward-compatible names now correctly mean cumulative stored totals.
    candleRows: Number(totals.stored_candle_rows || 0),
    corporateActionRows: Number(totals.stored_corporate_action_rows || 0),
    corporateActionInstrumentCount: Number(totals.instruments_with_corporate_actions || 0),
    firstCorporateActionDate: totals.first_corporate_action_date || null,
    latestCorporateActionDate: totals.latest_corporate_action_date || null,
    latestSession: totals.latest_session || null,
    latestRun: {
      candleRows: Number(row.candle_rows || 0),
      corporateActionRows: Number(row.corporate_action_rows || 0),
      matchedInstruments,
      processedInstruments,
      missingInstruments,
      status: row.status,
      completedAt: row.updated_at ? new Date(row.updated_at).toISOString() : null,
    },
    updatedAt: new Date(row.updated_at).toISOString(),
    manifest,
  };
}

export async function getUpstoxInstrumentKeysByIsins(isins) {
  await ensureUpstoxSchema();
  const clean = [...new Set((Array.isArray(isins) ? isins : [])
    .map((value) => String(value || "").trim().toUpperCase())
    .filter((value) => /^INE[A-Z0-9]{9}$/.test(value)))];
  if (!clean.length) return [];
  const result = await getPool().query(`
    SELECT DISTINCT ON (isin) isin, instrument_key, trading_symbol,
           source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE isin = ANY($1::text[])
       AND instrument_key = 'NSE_EQ|' || isin
     ORDER BY isin, source_master_asof DESC NULLS LAST, last_seen_at DESC
  `, [clean]);
  return result.rows.map((row) => ({
    isin: row.isin,
    instrumentKey: row.instrument_key,
    symbol: row.trading_symbol,
    sourceMasterAsOf: row.source_master_asof,
  }));
}


export function currentPitMembership(records, asOfDate) {
  const date = String(asOfDate || new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
  }).format(new Date())).slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new TypeError("A valid AMFI as-of date is required.");
  const matches = (Array.isArray(records) ? records : [])
    .filter((item) => {
      const from = String(item?.valid_from || "").slice(0, 10);
      const to = String(item?.valid_to || "").slice(0, 10);
      return /^\d{4}-\d{2}-\d{2}$/.test(from) &&
        from <= date && (!to || to >= date);
    })
    .sort((a, b) => String(b.valid_from).localeCompare(String(a.valid_from)));
  if (matches.length > 1 && String(matches[0].valid_from) === String(matches[1].valid_from)) {
    throw new Error("Overlapping point-in-time AMFI membership records are ambiguous.");
  }
  return matches[0] || null;
}

export async function findUpstoxInstrumentBySymbol(symbolValue) {
  await ensureUpstoxSchema();
  const symbol = String(symbolValue || "").trim().toUpperCase();
  if (!/^[A-Z0-9&.-]{1,40}$/.test(symbol)) throw new TypeError("A valid Upstox trading symbol is required.");
  const result = await getPool().query(`
    SELECT isin, instrument_key, trading_symbol, instrument_name,
           pit_membership, source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE trading_symbol = $1 AND segment = 'NSE_EQ' AND instrument_type = 'EQ'
     ORDER BY source_master_asof DESC NULLS LAST, last_seen_at DESC
     LIMIT 2
  `, [symbol]);
  if (result.rowCount !== 1) {
    throw new Error(result.rowCount ? "Upstox instrument symbol is ambiguous." : "Symbol is not present in the synced Upstox small/mid-cap universe.");
  }
  const row = result.rows[0];
  const memberships = Array.isArray(row.pit_membership) ? row.pit_membership : [];
  const currentMembership = currentPitMembership(memberships);
  return {
    isin: row.isin, instrumentKey: row.instrument_key, symbol: row.trading_symbol,
    name: row.instrument_name || row.trading_symbol,
    memberships, currentMembership,
    marketCapClass: currentMembership?.category || null,
    masterAsOf: row.source_master_asof || null,
  };
}

export async function searchUpstoxInstruments(queryValue, limit = 20) {
  await ensureUpstoxSchema();
  const query = String(queryValue || "").trim().toUpperCase();
  const count = Number(limit);
  if (query.length < 1 || query.length > 40) throw new TypeError("Provide a short stock symbol or company-name search.");
  if (!Number.isSafeInteger(count) || count < 1 || count > 30) throw new TypeError("Instrument search limit must be between 1 and 30.");
  const result = await getPool().query(`
    SELECT isin, trading_symbol, instrument_name, pit_membership,
           source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE segment = 'NSE_EQ' AND instrument_type = 'EQ'
       AND (trading_symbol ILIKE $1 OR instrument_name ILIKE $1)
     ORDER BY trading_symbol
     LIMIT $2
  `, ["%" + query + "%", Math.min(1000, count * 20)]);
  const asOfDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  return result.rows.map(row => {
    const pitMembership = Array.isArray(row.pit_membership) ? row.pit_membership : [];
    const currentMembership = currentPitMembership(pitMembership, asOfDate);
    return {
      symbol: row.trading_symbol, series: "EQ", name: row.instrument_name || row.trading_symbol,
      isin: row.isin, marketCapClass: currentMembership?.category || null,
      pitMembership, currentMembership,
      masterAsOf: row.source_master_asof || null,
    };
  }).filter(row => ["Small Cap", "Mid Cap"].includes(row.marketCapClass)).slice(0, count);
}

export async function getUpstoxDailyCandlesByIsin(isin, limit = 600) {
  await ensureUpstoxSchema();
  const clean = String(isin || "").trim().toUpperCase();
  const count = Number(limit);
  if (!/^INE[A-Z0-9]{9}$/.test(clean)) throw new TypeError("A valid ISIN is required.");
  if (!Number.isSafeInteger(count) || count < 1 || count > 1000) {
    throw new TypeError("Candle history limit must be between 1 and 1000.");
  }
  const result = await getPool().query(`
    SELECT session_date::text AS date,
           open::float8 AS open, high::float8 AS high,
           low::float8 AS low, close::float8 AS close,
           volume::float8 AS volume,
           candle_timestamp::text AS timestamp
      FROM athena_upstox_daily_candles
     WHERE isin = $1
     ORDER BY session_date DESC
     LIMIT $2
  `, [clean, count]);
  return result.rows.reverse();
}

export async function getUpstoxCorporateActionsByIsin(isin) {
  await ensureUpstoxSchema();
  const clean = String(isin || "").trim().toUpperCase();
  if (!/^INE[A-Z0-9]{9}$/.test(clean)) throw new TypeError("A valid ISIN is required.");
  const result = await getPool().query(`
    SELECT event_name, effective_date::text AS effective_date,
           amount::float8 AS amount, ratio, event_details
      FROM athena_upstox_corporate_actions
     WHERE isin = $1
     ORDER BY effective_date NULLS FIRST, event_hash
  `, [clean]);
  return result.rows;
}


/**
 * Read-only, token-gated export for private model research jobs.
 * The caller must authenticate at the HTTP bridge; no market data is exposed
 * through the public dashboard routes.
 */
export async function exportUpstoxDataset({
  kind, fromDate, toDate, offset = 0, limit = 5000,
  cursorDate = null, cursorIsin = null, includeTotal = true,
}) {
  await ensureUpstoxSchema();
  const pageOffset = Number(offset);
  const pageLimit = Number(limit);
  if (!Number.isSafeInteger(pageOffset) || pageOffset < 0) {
    throw new TypeError("Export offset must be a non-negative integer.");
  }
  if (!Number.isSafeInteger(pageLimit) || pageLimit < 1 || pageLimit > 10000) {
    throw new TypeError("Export limit must be between 1 and 10000.");
  }

  let countSql;
  let rowsSql;
  let params = [];
  let countParams = [];
  if (kind === "instruments") {
    countSql = "SELECT COUNT(*)::int AS total FROM athena_upstox_instruments";
    rowsSql = `
      SELECT isin, trading_symbol, instrument_name, pit_membership,
             source_master_asof::text AS source_master_asof,
             corporate_actions_checked_at
        FROM athena_upstox_instruments
       ORDER BY isin
       LIMIT $1 OFFSET $2
    `;
    params = [pageLimit, pageOffset];
  } else if (kind === "candles") {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(String(fromDate || ""))
        || !/^\d{4}-\d{2}-\d{2}$/.test(String(toDate || ""))
        || String(fromDate) > String(toDate)) {
      throw new TypeError("Candle export requires a valid inclusive date window.");
    }
    countSql = `
      SELECT COUNT(*)::bigint AS total
        FROM athena_upstox_daily_candles
       WHERE session_date BETWEEN $1::date AND $2::date
    `;
    if (cursorDate !== null || cursorIsin !== null) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(String(cursorDate || ""))
          || !/^INE[A-Z0-9]{9}$/.test(String(cursorIsin || ""))) {
        throw new TypeError("Candle export cursor is invalid.");
      }
      rowsSql = `
        SELECT c.isin,
               c.session_date::text AS session_date,
               c.open::text AS open, c.high::text AS high,
               c.low::text AS low, c.close::text AS close,
               c.volume::text AS volume,
               c.candle_timestamp::text AS candle_timestamp
          FROM athena_upstox_daily_candles c
         WHERE c.session_date BETWEEN $1::date AND $2::date
           AND (c.session_date, c.isin) > ($3::date, $4::text)
         ORDER BY c.session_date, c.isin
         LIMIT $5
      `;
      params = [String(fromDate), String(toDate), String(cursorDate), String(cursorIsin), pageLimit];
    } else {
      rowsSql = `
        SELECT c.isin,
               c.session_date::text AS session_date,
               c.open::text AS open, c.high::text AS high,
               c.low::text AS low, c.close::text AS close,
               c.volume::text AS volume,
               c.candle_timestamp::text AS candle_timestamp
          FROM athena_upstox_daily_candles c
         WHERE c.session_date BETWEEN $1::date AND $2::date
         ORDER BY c.session_date, c.isin
         LIMIT $3 OFFSET $4
      `;
      params = [String(fromDate), String(toDate), pageLimit, pageOffset];
    }
    countParams = [String(fromDate), String(toDate)];
  } else if (kind === "actions") {
    countSql = "SELECT COUNT(*)::int AS total FROM athena_upstox_corporate_actions";
    rowsSql = `
      SELECT isin, event_name, effective_date::text AS effective_date,
             amount::text AS amount, ratio, event_details, raw_event
        FROM athena_upstox_corporate_actions
       ORDER BY isin, effective_date NULLS FIRST, event_hash
       LIMIT $1 OFFSET $2
    `;
    params = [pageLimit, pageOffset];
  } else {
    throw new TypeError("Export kind must be instruments, candles, or actions.");
  }

  const [count, page] = await Promise.all([
    includeTotal ? getPool().query(countSql, countParams) : Promise.resolve(null),
    getPool().query(rowsSql, params),
  ]);
  const rows = page.rows;
  const last = rows.at(-1);
  const nextCursor = kind === "candles" && rows.length
    ? { sessionDate: last.session_date, isin: last.isin }
    : null;
  return {
    kind,
    total: count ? Number(count.rows[0]?.total || 0) : null,
    offset: pageOffset,
    limit: pageLimit,
    rows,
    nextCursor,
  };
}


export async function saveUpstoxResearchReport(payload) {
  await ensureUpstoxSchema();
  if (!payload || payload.schemaVersion !== 1
      || payload.status !== "research_rank_only"
      || payload.provider !== "UPSTOX_HISTORICAL_CANDLE_V3"
      || !/^\d{4}-\d{2}-\d{2}$/.test(String(payload.forecastDate || ""))
      || payload.trainingStarted !== true
      || payload.probabilitiesAllowed !== false
      || payload.predictedReturnsAllowed !== false
      || payload.expectedReturnsAllowed !== false
      || payload.paperTradeAdmissions !== 0
      || !Array.isArray(payload.topCandidates)
      || payload.topCandidates.length !== 5) {
    throw new TypeError("The private Upstox research report failed its schema or safety contract.");
  }
  const candidates = payload.topCandidates.map((item, index) => {
    const rank = Number(item?.rank);
    const symbol = String(item?.symbol || "").trim().toUpperCase();
    const marketCapClass = String(item?.marketCapClass || "");
    const rankScore = Number(item?.rankScore);
    if (rank !== index + 1 || !/^[A-Z0-9&.-]{1,30}$/.test(symbol)
        || !["Small Cap", "Mid Cap"].includes(marketCapClass)
        || !Number.isFinite(rankScore) || rankScore < 0 || rankScore > 100) {
      throw new TypeError("A private Upstox research candidate failed validation.");
    }
    return { rank, symbol, marketCapClass, rankScore };
  });
  const report = {
    schemaVersion: 1,
    status: "research_rank_only",
    model: String(payload.model || "Athena Upstox Intraday Ensemble v1"),
    provider: "UPSTOX_HISTORICAL_CANDLE_V3",
    updatedAt: String(payload.updatedAt || new Date().toISOString()),
    forecastDate: String(payload.forecastDate),
    trainingStarted: true,
    trainingRows: Number(payload.trainingRows) || 0,
    trainingSessions: Number(payload.trainingSessions) || 0,
    walkForward: payload.walkForward && typeof payload.walkForward === "object" ? payload.walkForward : {},
    topCandidates: candidates,
    universeCoverage: payload.universeCoverage && typeof payload.universeCoverage === "object" ? payload.universeCoverage : {},
    target: String(payload.target || ""),
    featureBasis: String(payload.featureBasis || ""),
    corporateActionAdjustmentRequired: false,
    corporateActionRationale: String(payload.corporateActionRationale || ""),
    grossPerformanceOnly: true,
    probabilitiesAllowed: false,
    predictedReturnsAllowed: false,
    expectedReturnsAllowed: false,
    paperTradeAdmissions: 0,
    releaseReady: false,
    notes: Array.isArray(payload.notes) ? payload.notes.slice(0, 10).map(x => String(x).slice(0, 300)) : [],
  };
  await getPool().query(
    `INSERT INTO athena_upstox_research_report (report_key, report, updated_at)
     VALUES ('latest', $1::jsonb, NOW())
     ON CONFLICT (report_key) DO UPDATE
       SET report = EXCLUDED.report, updated_at = NOW()`,
    [JSON.stringify(report)],
  );
  return { status: "stored", forecastDate: report.forecastDate, candidateCount: candidates.length };
}

export async function getFundamentalResearchReport() {
  await ensureUpstoxSchema();
  const result = await getPool().query(
    "SELECT report, updated_at::text AS updated_at FROM athena_fundamental_research_report WHERE report_key = 'latest'"
  );
  if (!result.rowCount) return null;
  return { ...result.rows[0].report, storedAt: result.rows[0].updated_at };
}

export async function getUpstoxResearchReport() {
  await ensureUpstoxSchema();
  const result = await getPool().query(
    "SELECT report, updated_at::text AS updated_at FROM athena_upstox_research_report WHERE report_key = 'latest'"
  );
  if (!result.rowCount) return null;
  const report = result.rows[0].report;
  return { ...report, storedAt: result.rows[0].updated_at };
}
)
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_instruments_isin_idx
          ON athena_upstox_instruments (isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_daily_candles (
          instrument_key TEXT NOT NULL REFERENCES athena_upstox_instruments(instrument_key) ON DELETE CASCADE,
          isin TEXT NOT NULL,
          session_date DATE NOT NULL,
          candle_timestamp TIMESTAMPTZ NOT NULL,
          open NUMERIC(18,6) NOT NULL,
          high NUMERIC(18,6) NOT NULL,
          low NUMERIC(18,6) NOT NULL,
          close NUMERIC(18,6) NOT NULL,
          volume BIGINT NOT NULL,
          open_interest NUMERIC(24,6),
          retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY (instrument_key, session_date),
          CHECK (open > 0 AND high > 0 AND low > 0 AND close > 0),
          CHECK (high >= GREATEST(open, close, low)),
          CHECK (low <= LEAST(open, close, high)),
          CHECK (volume >= 0)
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_daily_candles_date_idx
          ON athena_upstox_daily_candles (session_date, isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_corporate_actions (
          isin TEXT NOT NULL,
          event_hash TEXT NOT NULL,
          event_name TEXT NOT NULL,
          effective_date DATE,
          amount NUMERIC(24,8),
          ratio TEXT,
          event_details JSONB NOT NULL DEFAULT '[]'::jsonb,
          raw_event JSONB NOT NULL,
          retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY (isin, event_hash),
          CHECK (isin ~ '^INE[A-Z0-9]{9}$')
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_corporate_actions_date_idx
          ON athena_upstox_corporate_actions (effective_date, isin);

        CREATE TABLE IF NOT EXISTS athena_upstox_ingestion_runs (
          run_id TEXT PRIMARY KEY,
          status TEXT NOT NULL,
          from_date DATE NOT NULL,
          to_date DATE NOT NULL,
          universe_isins INTEGER NOT NULL DEFAULT 0,
          matched_instruments INTEGER NOT NULL DEFAULT 0,
          processed_instruments INTEGER NOT NULL DEFAULT 0,
          missing_instruments INTEGER NOT NULL DEFAULT 0,
          candle_rows INTEGER NOT NULL DEFAULT 0,
          corporate_action_rows INTEGER NOT NULL DEFAULT 0,
          api_errors INTEGER NOT NULL DEFAULT 0,
          manifest JSONB NOT NULL DEFAULT '{}'::jsonb,
          started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          completed_at TIMESTAMPTZ
        );

        CREATE INDEX IF NOT EXISTS athena_upstox_ingestion_runs_started_idx
          ON athena_upstox_ingestion_runs (started_at DESC);

        CREATE TABLE IF NOT EXISTS athena_upstox_corpus_status (
          corpus_key TEXT PRIMARY KEY DEFAULT 'main',
          latest_run_id TEXT,
          status TEXT NOT NULL,
          from_date DATE,
          to_date DATE,
          matched_instruments INTEGER NOT NULL DEFAULT 0,
          processed_instruments INTEGER NOT NULL DEFAULT 0,
          missing_instruments INTEGER NOT NULL DEFAULT 0,
          candle_rows BIGINT NOT NULL DEFAULT 0,
          corporate_action_rows BIGINT NOT NULL DEFAULT 0,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          manifest JSONB NOT NULL DEFAULT '{}'::jsonb
        );
        CREATE TABLE IF NOT EXISTS athena_upstox_research_report (
          report_key TEXT PRIMARY KEY DEFAULT 'latest',
          report JSONB NOT NULL,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS athena_fundamental_research_report (
          report_key TEXT PRIMARY KEY DEFAULT 'latest',
          report JSONB NOT NULL,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
      `);
      // CREATE TABLE IF NOT EXISTS does not evolve existing Neon installations.
      await getPool().query(
        "ALTER TABLE athena_upstox_instruments ADD COLUMN IF NOT EXISTS history_coverage_from DATE"
      );
      // Expand the original NSE-only key constraint to support a verified BSE
      // fallback for the same point-in-time issuer ISIN.
      await getPool().query(`
        ALTER TABLE athena_upstox_instruments
          DROP CONSTRAINT IF EXISTS athena_upstox_instruments_check
      `);
      await getPool().query(`
        ALTER TABLE athena_upstox_instruments
          ADD CONSTRAINT athena_upstox_instruments_exchange_key_check
          CHECK (
            (segment = 'NSE_EQ' AND exchange = 'NSE' AND instrument_key = 'NSE_EQ|' || isin)
            OR
            (segment = 'BSE_EQ' AND exchange = 'BSE' AND instrument_key = 'BSE_EQ|' || isin)
          )
      `);
      return true;
    })().catch((error) => {
      schemaPromise = null;
      throw error;
    });
  }
  return schemaPromise;
}

function cleanInstrument(value) {
  const isin = String(value?.isin || "").trim().toUpperCase();
  const instrumentKey = String(value?.instrument_key || "").trim();
  const symbol = String(value?.trading_symbol || "").trim().toUpperCase();
  const segment = String(value?.segment || "");
  const exchange = String(value?.exchange || "");
  if (!/^INE[A-Z0-9]{9}$/.test(isin)) throw new TypeError("Invalid ISIN in Upstox instrument.");
  const validListing = (
    (segment === "NSE_EQ" && exchange === "NSE")
    || (segment === "BSE_EQ" && exchange === "BSE")
  );
  if (!validListing || instrumentKey !== segment + "|" + isin) {
    throw new TypeError("Upstox instrument key does not match a supported EQ listing and its ISIN.");
  }
  if (!/^[A-Z0-9&.\\-]{1,40}$/.test(symbol)) throw new TypeError("Invalid Upstox trading symbol.");
  if (value?.instrument_type !== "EQ") {
    throw new TypeError("Only NSE/BSE main-board EQ instruments are admitted.");
  }
  const memberships = Array.isArray(value.pit_membership) ? value.pit_membership.slice(0, 10) : [];
  const historyCoverageFrom = value.history_coverage_from
    ? String(value.history_coverage_from).trim() : null;
  if (historyCoverageFrom && !/^\\d{4}-\\d{2}-\\d{2}$/.test(historyCoverageFrom)) {
    throw new TypeError("Invalid historical coverage marker.");
  }
  return {
    isin,
    instrumentKey,
    symbol,
    name: String(value.instrument_name || symbol).slice(0, 160),
    segment,
    type: "EQ",
    exchange,
    memberships,
    masterAsOf: value.source_master_asof || null,
    historyCoverageFrom,
  };
}

function cleanCandles(rows, isin, instrumentKey) {
  if (!Array.isArray(rows) || rows.length > 650) throw new TypeError("Invalid Upstox daily-candle collection.");
  const result = [];
  const seen = new Set();
  for (const row of rows) {
    if (!Array.isArray(row) || row.length < 6) throw new TypeError("Invalid Upstox candle row.");
    const stamp = String(row[0] || "");
    const day = stamp.slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || seen.has(day)) throw new TypeError("Invalid or duplicate Upstox candle date.");
    seen.add(day);
    const nums = row.slice(1, 6).map(Number);
    if (!nums.every(Number.isFinite)) throw new TypeError("Non-numeric Upstox OHLCV candle.");
    const [open, high, low, close, volume] = nums;
    if (Math.min(open, high, low, close) <= 0 || volume < 0
        || high < Math.max(open, close, low) || low > Math.min(open, close, high)) {
      throw new TypeError("Upstox candle failed OHLCV consistency checks.");
    }
    const oi = row.length > 6 && row[6] !== null ? Number(row[6]) : null;
    if (oi !== null && !Number.isFinite(oi)) throw new TypeError("Invalid Upstox open interest.");
    result.push({ instrumentKey, isin, day, stamp, open, high, low, close, volume: Math.trunc(volume), oi });
  }
  return result;
}

function cleanActions(rows, isin) {
  if (!Array.isArray(rows) || rows.length > 250) throw new TypeError("Invalid Upstox corporate-action collection.");
  return rows.map((event) => {
    if (!event || typeof event !== "object" || Array.isArray(event)) {
      throw new TypeError("Invalid Upstox corporate-action event.");
    }
    const raw = JSON.stringify(event);
    const eventHash = createHash("sha256").update(raw).digest("hex");
    const details = Array.isArray(event.event_details) ? event.event_details : [];
    const effectiveRaw = String(event.expiry_date || "").trim();
    let effectiveDate = null;
    if (/^\d{1,2} [A-Za-z]{3} \d{4}$/.test(effectiveRaw)) {
      const parsed = new Date(effectiveRaw + " 00:00:00 GMT");
      if (!Number.isNaN(parsed.getTime())) effectiveDate = parsed.toISOString().slice(0, 10);
    }
    const amount = event.amount === null || event.amount === undefined || event.amount === ""
      ? null : Number(event.amount);
    if (amount !== null && !Number.isFinite(amount)) throw new TypeError("Invalid corporate-action amount.");
    return {
      isin,
      eventHash,
      name: String(event.name || "Unknown").slice(0, 80),
      effectiveDate,
      amount,
      ratio: event.ratio === null || event.ratio === undefined ? null : String(event.ratio).slice(0, 80),
      details,
      raw: event,
    };
  });
}

export async function getUpstoxSyncState() {
  await ensureUpstoxSchema();
  const result = await getPool().query(`
    SELECT i.isin,
           COALESCE(MIN(c.session_date)::text, '') AS first_session,
           COALESCE(MAX(c.session_date)::text, '') AS latest_session,
           COUNT(c.session_date)::int AS candle_count,
           i.history_coverage_from::text AS history_coverage_from,
           i.corporate_actions_checked_at
      FROM athena_upstox_instruments i
      LEFT JOIN athena_upstox_daily_candles c ON c.instrument_key = i.instrument_key
     GROUP BY i.isin, i.history_coverage_from, i.corporate_actions_checked_at
  `);
  return Object.fromEntries(result.rows.map((row) => [row.isin, {
    first_session: row.first_session || null,
    latest_session: row.latest_session || null,
    candle_count: Number(row.candle_count || 0),
    history_coverage_from: row.history_coverage_from || null,
    corporate_actions_checked_at: row.corporate_actions_checked_at
      ? new Date(row.corporate_actions_checked_at).toISOString() : null,
  }]));
}

export async function ingestUpstoxBatch(payload) {
  await ensureUpstoxSchema();
  if (!payload || payload.schemaVersion !== 1 || !Array.isArray(payload.instruments)
      || payload.instruments.length < 1 || payload.instruments.length > 12) {
    throw new TypeError("Upstox ingestion batch schema or size is invalid.");
  }
  const runId = String(payload.runId || "");
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new TypeError("Invalid Upstox ingestion run id.");

  const client = await getPool().connect();
  let instruments = 0, candles = 0, actions = 0;
  try {
    await client.query("BEGIN");
    for (const item of payload.instruments) {
      const meta = cleanInstrument(item);
      const clean = cleanCandles(item.candles || [], meta.isin, meta.instrumentKey);
      const corporate = cleanActions(item.corporate_actions || [], meta.isin);
      await client.query(`
        INSERT INTO athena_upstox_instruments
          (instrument_key, isin, trading_symbol, instrument_name, segment, instrument_type, exchange,
           pit_membership, source_master_asof, corporate_actions_checked_at,
           history_coverage_from, last_seen_at)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::date,
                CASE WHEN $10::boolean THEN NOW() ELSE NULL END, $11::date, NOW())
        ON CONFLICT (instrument_key) DO UPDATE SET
          isin = EXCLUDED.isin,
          trading_symbol = EXCLUDED.trading_symbol,
          instrument_name = EXCLUDED.instrument_name,
          segment = EXCLUDED.segment,
          instrument_type = EXCLUDED.instrument_type,
          exchange = EXCLUDED.exchange,
          pit_membership = EXCLUDED.pit_membership,
          source_master_asof = EXCLUDED.source_master_asof,
          corporate_actions_checked_at = CASE WHEN $10::boolean
            THEN NOW() ELSE athena_upstox_instruments.corporate_actions_checked_at END,
          history_coverage_from = CASE WHEN $11::date IS NOT NULL
            THEN LEAST(
              COALESCE(athena_upstox_instruments.history_coverage_from, $11::date),
              $11::date
            )
            ELSE athena_upstox_instruments.history_coverage_from END,
          last_seen_at = NOW()
      `, [
        meta.instrumentKey, meta.isin, meta.symbol, meta.name, meta.segment, meta.type,
        meta.exchange, JSON.stringify(meta.memberships), meta.masterAsOf,
        item.corporate_actions_checked === true, meta.historyCoverageFrom,
      ]);

      if (clean.length) {
        const columns = Array.from({ length: 10 }, () => []);
        for (const row of clean) {
          const values = [row.instrumentKey, row.isin, row.day, row.stamp, row.open,
            row.high, row.low, row.close, row.volume, row.oi];
          values.forEach((value, index) => columns[index].push(value));
        }
        await client.query(`
          INSERT INTO athena_upstox_daily_candles
            (instrument_key, isin, session_date, candle_timestamp, open, high, low, close, volume, open_interest)
          SELECT * FROM UNNEST(
            $1::text[], $2::text[], $3::date[], $4::timestamptz[],
            $5::numeric[], $6::numeric[], $7::numeric[], $8::numeric[], $9::bigint[], $10::numeric[]
          )
          ON CONFLICT (instrument_key, session_date) DO UPDATE SET
            candle_timestamp = EXCLUDED.candle_timestamp,
            open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,
            close = EXCLUDED.close, volume = EXCLUDED.volume,
            open_interest = EXCLUDED.open_interest, retrieved_at = NOW()
        `, columns);
        candles += clean.length;
      }

      for (const event of corporate) {
        await client.query(`
          INSERT INTO athena_upstox_corporate_actions
            (isin, event_hash, event_name, effective_date, amount, ratio, event_details, raw_event)
          VALUES ($1,$2,$3,$4::date,$5,$6,$7::jsonb,$8::jsonb)
          ON CONFLICT (isin, event_hash) DO UPDATE SET
            event_name = EXCLUDED.event_name,
            effective_date = EXCLUDED.effective_date,
            amount = EXCLUDED.amount,
            ratio = EXCLUDED.ratio,
            event_details = EXCLUDED.event_details,
            raw_event = EXCLUDED.raw_event,
            retrieved_at = NOW()
        `, [
          event.isin, event.eventHash, event.name, event.effectiveDate, event.amount,
          event.ratio, JSON.stringify(event.details), JSON.stringify(event.raw),
        ]);
        actions += 1;
      }
      instruments += 1;
    }
    await client.query(`
      INSERT INTO athena_upstox_ingestion_runs
        (run_id, status, from_date, to_date, universe_isins, matched_instruments,
         processed_instruments, candle_rows, corporate_action_rows, manifest)
      VALUES ($1, 'running', $2::date, $3::date, $4, $5, $6, $7, $8, $9::jsonb)
      ON CONFLICT (run_id) DO UPDATE SET
        status = 'running',
        processed_instruments = athena_upstox_ingestion_runs.processed_instruments + EXCLUDED.processed_instruments,
        candle_rows = athena_upstox_ingestion_runs.candle_rows + EXCLUDED.candle_rows,
        corporate_action_rows = athena_upstox_ingestion_runs.corporate_action_rows + EXCLUDED.corporate_action_rows,
        manifest = athena_upstox_ingestion_runs.manifest || EXCLUDED.manifest
    `, [
      runId, payload.fromDate, payload.toDate, Number(payload.universeIsins || 0),
      Number(payload.matchedInstruments || 0), instruments, candles, actions,
      JSON.stringify({ lastBatchAt: new Date().toISOString() }),
    ]);
    await client.query("COMMIT");
    return { instruments, candles, corporateActions: actions };
  } catch (error) {
    try { await client.query("ROLLBACK"); } catch (_) {}
    throw error;
  } finally {
    client.release();
  }
}

export async function completeUpstoxIngestion(payload) {
  await ensureUpstoxSchema();
  const runId = String(payload?.runId || "");
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new TypeError("Invalid Upstox ingestion run id.");
  const status = ["complete", "partial", "failed"].includes(payload.status) ? payload.status : "failed";
  const fromDate = String(payload.fromDate || "");
  const toDate = String(payload.toDate || "");
  const datePattern = /^\d{4}-\d{2}-\d{2}$/;
  if (!datePattern.test(fromDate) || !datePattern.test(toDate) || fromDate > toDate) {
    throw new TypeError("Invalid Upstox ingestion date window.");
  }
  const manifest = payload.manifest && typeof payload.manifest === "object" ? payload.manifest : {};
  const values = [
    runId, status, fromDate, toDate,
    Number(payload.universeIsins || 0), Number(payload.matchedInstruments || 0),
    Number(payload.processedInstruments || 0), Number(payload.missingInstruments || 0),
    Number(payload.candleRows || 0), Number(payload.corporateActionRows || 0),
    Number(payload.apiErrors || 0), JSON.stringify(manifest),
  ];
  await getPool().query(`
    INSERT INTO athena_upstox_ingestion_runs
      (run_id,status,from_date,to_date,universe_isins,matched_instruments,processed_instruments,
       missing_instruments,candle_rows,corporate_action_rows,api_errors,manifest,completed_at)
    VALUES ($1,$2,$3::date,$4::date,$5,$6,$7,$8,$9,$10,$11,$12::jsonb,NOW())
    ON CONFLICT (run_id) DO UPDATE SET
      status = EXCLUDED.status, universe_isins = EXCLUDED.universe_isins,
      matched_instruments = EXCLUDED.matched_instruments,
      processed_instruments = EXCLUDED.processed_instruments,
      missing_instruments = EXCLUDED.missing_instruments,
      candle_rows = EXCLUDED.candle_rows,
      corporate_action_rows = EXCLUDED.corporate_action_rows,
      api_errors = EXCLUDED.api_errors,
      manifest = EXCLUDED.manifest, completed_at = NOW()
  `, values);
  await getPool().query(`
    INSERT INTO athena_upstox_corpus_status
      (corpus_key,latest_run_id,status,from_date,to_date,matched_instruments,processed_instruments,
       missing_instruments,candle_rows,corporate_action_rows,updated_at,manifest)
    VALUES ('main',$1,$2,$3::date,$4::date,$5,$6,$7,$8,$9,NOW(),$10::jsonb)
    ON CONFLICT (corpus_key) DO UPDATE SET
      latest_run_id = EXCLUDED.latest_run_id, status = EXCLUDED.status,
      from_date = EXCLUDED.from_date, to_date = EXCLUDED.to_date,
      matched_instruments = EXCLUDED.matched_instruments,
      processed_instruments = EXCLUDED.processed_instruments,
      missing_instruments = EXCLUDED.missing_instruments,
      candle_rows = EXCLUDED.candle_rows,
      corporate_action_rows = EXCLUDED.corporate_action_rows,
      updated_at = NOW(), manifest = EXCLUDED.manifest
  `, [
    runId, status, fromDate, toDate,
    values[5], values[6], values[7], values[8], values[9], JSON.stringify(manifest),
  ]);
  return { runId, status };
}

export async function getUpstoxCorpusStatus() {
  await ensureUpstoxSchema();
  const [result, totalsResult] = await Promise.all([
    getPool().query(`
      SELECT corpus_key, latest_run_id, status, from_date, to_date,
             matched_instruments, processed_instruments, missing_instruments,
             candle_rows, corporate_action_rows, updated_at, manifest
        FROM athena_upstox_corpus_status WHERE corpus_key = 'main'
    `),
    // Health figures must describe the full private corpus, not just rows
    // inserted by the most recent incremental ingestion run.
    getPool().query(`
      SELECT
        (SELECT COUNT(*)::bigint FROM athena_upstox_instruments) AS stored_instruments,
        (SELECT COUNT(DISTINCT instrument_key)::bigint FROM athena_upstox_daily_candles) AS instruments_with_history,
        (SELECT COUNT(*)::bigint FROM athena_upstox_daily_candles) AS stored_candle_rows,
        (SELECT MIN(session_date)::text FROM athena_upstox_daily_candles) AS first_session,
        (SELECT MAX(session_date)::text FROM athena_upstox_daily_candles) AS latest_session,
        (SELECT COUNT(*)::bigint FROM athena_upstox_corporate_actions) AS stored_corporate_action_rows,
        (SELECT COUNT(DISTINCT isin)::bigint FROM athena_upstox_corporate_actions) AS instruments_with_corporate_actions,
        (SELECT MIN(effective_date)::text FROM athena_upstox_corporate_actions) AS first_corporate_action_date,
        (SELECT MAX(effective_date)::text FROM athena_upstox_corporate_actions) AS latest_corporate_action_date
    `)
  ]);
  if (!result.rowCount) return { status: "not_started" };
  const row = result.rows[0];
  const totals = totalsResult.rows[0] || {};
  const manifest = row.manifest && typeof row.manifest === "object" ? row.manifest : {};
  const matchedInstruments = Number(row.matched_instruments || 0);
  const processedInstruments = Number(row.processed_instruments || 0);
  const missingInstruments = Number(row.missing_instruments || 0);
  const universeInstruments = Number(manifest.nse_pit_isins || matchedInstruments);
  const historyCoveragePct = universeInstruments > 0
    ? Number((processedInstruments / universeInstruments * 100).toFixed(2))
    : null;
  const storedInstruments = Number(totals.stored_instruments || 0);
  const instrumentsWithHistory = Number(totals.instruments_with_history || 0);
  return {
    status: row.status,
    latestRunId: row.latest_run_id,
    fromDate: totals.first_session || row.from_date,
    toDate: totals.latest_session || row.to_date,
    matchedInstruments,
    processedInstruments,
    missingInstruments,
    universeInstruments,
    historyCoveragePct,
    storedInstruments,
    instrumentsWithHistory,
    instrumentsWithoutHistory: Math.max(0, storedInstruments - instrumentsWithHistory),
    // Backward-compatible names now correctly mean cumulative stored totals.
    candleRows: Number(totals.stored_candle_rows || 0),
    corporateActionRows: Number(totals.stored_corporate_action_rows || 0),
    corporateActionInstrumentCount: Number(totals.instruments_with_corporate_actions || 0),
    firstCorporateActionDate: totals.first_corporate_action_date || null,
    latestCorporateActionDate: totals.latest_corporate_action_date || null,
    latestSession: totals.latest_session || null,
    latestRun: {
      candleRows: Number(row.candle_rows || 0),
      corporateActionRows: Number(row.corporate_action_rows || 0),
      matchedInstruments,
      processedInstruments,
      missingInstruments,
      status: row.status,
      completedAt: row.updated_at ? new Date(row.updated_at).toISOString() : null,
    },
    updatedAt: new Date(row.updated_at).toISOString(),
    manifest,
  };
}

export async function getUpstoxInstrumentKeysByIsins(isins) {
  await ensureUpstoxSchema();
  const clean = [...new Set((Array.isArray(isins) ? isins : [])
    .map((value) => String(value || "").trim().toUpperCase())
    .filter((value) => /^INE[A-Z0-9]{9}$/.test(value)))];
  if (!clean.length) return [];
  const result = await getPool().query(`
    SELECT DISTINCT ON (isin) isin, instrument_key, trading_symbol,
           source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE isin = ANY($1::text[])
       AND instrument_key = 'NSE_EQ|' || isin
     ORDER BY isin, source_master_asof DESC NULLS LAST, last_seen_at DESC
  `, [clean]);
  return result.rows.map((row) => ({
    isin: row.isin,
    instrumentKey: row.instrument_key,
    symbol: row.trading_symbol,
    sourceMasterAsOf: row.source_master_asof,
  }));
}


export function currentPitMembership(records, asOfDate) {
  const date = String(asOfDate || new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
  }).format(new Date())).slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new TypeError("A valid AMFI as-of date is required.");
  const matches = (Array.isArray(records) ? records : [])
    .filter((item) => {
      const from = String(item?.valid_from || "").slice(0, 10);
      const to = String(item?.valid_to || "").slice(0, 10);
      return /^\d{4}-\d{2}-\d{2}$/.test(from) &&
        from <= date && (!to || to >= date);
    })
    .sort((a, b) => String(b.valid_from).localeCompare(String(a.valid_from)));
  if (matches.length > 1 && String(matches[0].valid_from) === String(matches[1].valid_from)) {
    throw new Error("Overlapping point-in-time AMFI membership records are ambiguous.");
  }
  return matches[0] || null;
}

export async function findUpstoxInstrumentBySymbol(symbolValue) {
  await ensureUpstoxSchema();
  const symbol = String(symbolValue || "").trim().toUpperCase();
  if (!/^[A-Z0-9&.-]{1,40}$/.test(symbol)) throw new TypeError("A valid Upstox trading symbol is required.");
  const result = await getPool().query(`
    SELECT isin, instrument_key, trading_symbol, instrument_name,
           pit_membership, source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE trading_symbol = $1 AND segment = 'NSE_EQ' AND instrument_type = 'EQ'
     ORDER BY source_master_asof DESC NULLS LAST, last_seen_at DESC
     LIMIT 2
  `, [symbol]);
  if (result.rowCount !== 1) {
    throw new Error(result.rowCount ? "Upstox instrument symbol is ambiguous." : "Symbol is not present in the synced Upstox small/mid-cap universe.");
  }
  const row = result.rows[0];
  const memberships = Array.isArray(row.pit_membership) ? row.pit_membership : [];
  const currentMembership = currentPitMembership(memberships);
  return {
    isin: row.isin, instrumentKey: row.instrument_key, symbol: row.trading_symbol,
    name: row.instrument_name || row.trading_symbol,
    memberships, currentMembership,
    marketCapClass: currentMembership?.category || null,
    masterAsOf: row.source_master_asof || null,
  };
}

export async function searchUpstoxInstruments(queryValue, limit = 20) {
  await ensureUpstoxSchema();
  const query = String(queryValue || "").trim().toUpperCase();
  const count = Number(limit);
  if (query.length < 1 || query.length > 40) throw new TypeError("Provide a short stock symbol or company-name search.");
  if (!Number.isSafeInteger(count) || count < 1 || count > 30) throw new TypeError("Instrument search limit must be between 1 and 30.");
  const result = await getPool().query(`
    SELECT isin, trading_symbol, instrument_name, pit_membership,
           source_master_asof::text AS source_master_asof
      FROM athena_upstox_instruments
     WHERE segment = 'NSE_EQ' AND instrument_type = 'EQ'
       AND (trading_symbol ILIKE $1 OR instrument_name ILIKE $1)
     ORDER BY trading_symbol
     LIMIT $2
  `, ["%" + query + "%", Math.min(1000, count * 20)]);
  const asOfDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  return result.rows.map(row => {
    const pitMembership = Array.isArray(row.pit_membership) ? row.pit_membership : [];
    const currentMembership = currentPitMembership(pitMembership, asOfDate);
    return {
      symbol: row.trading_symbol, series: "EQ", name: row.instrument_name || row.trading_symbol,
      isin: row.isin, marketCapClass: currentMembership?.category || null,
      pitMembership, currentMembership,
      masterAsOf: row.source_master_asof || null,
    };
  }).filter(row => ["Small Cap", "Mid Cap"].includes(row.marketCapClass)).slice(0, count);
}

export async function getUpstoxDailyCandlesByIsin(isin, limit = 600) {
  await ensureUpstoxSchema();
  const clean = String(isin || "").trim().toUpperCase();
  const count = Number(limit);
  if (!/^INE[A-Z0-9]{9}$/.test(clean)) throw new TypeError("A valid ISIN is required.");
  if (!Number.isSafeInteger(count) || count < 1 || count > 1000) {
    throw new TypeError("Candle history limit must be between 1 and 1000.");
  }
  const result = await getPool().query(`
    SELECT session_date::text AS date,
           open::float8 AS open, high::float8 AS high,
           low::float8 AS low, close::float8 AS close,
           volume::float8 AS volume,
           candle_timestamp::text AS timestamp
      FROM athena_upstox_daily_candles
     WHERE isin = $1
     ORDER BY session_date DESC
     LIMIT $2
  `, [clean, count]);
  return result.rows.reverse();
}

export async function getUpstoxCorporateActionsByIsin(isin) {
  await ensureUpstoxSchema();
  const clean = String(isin || "").trim().toUpperCase();
  if (!/^INE[A-Z0-9]{9}$/.test(clean)) throw new TypeError("A valid ISIN is required.");
  const result = await getPool().query(`
    SELECT event_name, effective_date::text AS effective_date,
           amount::float8 AS amount, ratio, event_details
      FROM athena_upstox_corporate_actions
     WHERE isin = $1
     ORDER BY effective_date NULLS FIRST, event_hash
  `, [clean]);
  return result.rows;
}


/**
 * Read-only, token-gated export for private model research jobs.
 * The caller must authenticate at the HTTP bridge; no market data is exposed
 * through the public dashboard routes.
 */
export async function exportUpstoxDataset({
  kind, fromDate, toDate, offset = 0, limit = 5000,
  cursorDate = null, cursorIsin = null, includeTotal = true,
}) {
  await ensureUpstoxSchema();
  const pageOffset = Number(offset);
  const pageLimit = Number(limit);
  if (!Number.isSafeInteger(pageOffset) || pageOffset < 0) {
    throw new TypeError("Export offset must be a non-negative integer.");
  }
  if (!Number.isSafeInteger(pageLimit) || pageLimit < 1 || pageLimit > 10000) {
    throw new TypeError("Export limit must be between 1 and 10000.");
  }

  let countSql;
  let rowsSql;
  let params = [];
  let countParams = [];
  if (kind === "instruments") {
    countSql = "SELECT COUNT(*)::int AS total FROM athena_upstox_instruments";
    rowsSql = `
      SELECT isin, trading_symbol, instrument_name, pit_membership,
             source_master_asof::text AS source_master_asof,
             corporate_actions_checked_at
        FROM athena_upstox_instruments
       ORDER BY isin
       LIMIT $1 OFFSET $2
    `;
    params = [pageLimit, pageOffset];
  } else if (kind === "candles") {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(String(fromDate || ""))
        || !/^\d{4}-\d{2}-\d{2}$/.test(String(toDate || ""))
        || String(fromDate) > String(toDate)) {
      throw new TypeError("Candle export requires a valid inclusive date window.");
    }
    countSql = `
      SELECT COUNT(*)::bigint AS total
        FROM athena_upstox_daily_candles
       WHERE session_date BETWEEN $1::date AND $2::date
    `;
    if (cursorDate !== null || cursorIsin !== null) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(String(cursorDate || ""))
          || !/^INE[A-Z0-9]{9}$/.test(String(cursorIsin || ""))) {
        throw new TypeError("Candle export cursor is invalid.");
      }
      rowsSql = `
        SELECT c.isin,
               c.session_date::text AS session_date,
               c.open::text AS open, c.high::text AS high,
               c.low::text AS low, c.close::text AS close,
               c.volume::text AS volume,
               c.candle_timestamp::text AS candle_timestamp
          FROM athena_upstox_daily_candles c
         WHERE c.session_date BETWEEN $1::date AND $2::date
           AND (c.session_date, c.isin) > ($3::date, $4::text)
         ORDER BY c.session_date, c.isin
         LIMIT $5
      `;
      params = [String(fromDate), String(toDate), String(cursorDate), String(cursorIsin), pageLimit];
    } else {
      rowsSql = `
        SELECT c.isin,
               c.session_date::text AS session_date,
               c.open::text AS open, c.high::text AS high,
               c.low::text AS low, c.close::text AS close,
               c.volume::text AS volume,
               c.candle_timestamp::text AS candle_timestamp
          FROM athena_upstox_daily_candles c
         WHERE c.session_date BETWEEN $1::date AND $2::date
         ORDER BY c.session_date, c.isin
         LIMIT $3 OFFSET $4
      `;
      params = [String(fromDate), String(toDate), pageLimit, pageOffset];
    }
    countParams = [String(fromDate), String(toDate)];
  } else if (kind === "actions") {
    countSql = "SELECT COUNT(*)::int AS total FROM athena_upstox_corporate_actions";
    rowsSql = `
      SELECT isin, event_name, effective_date::text AS effective_date,
             amount::text AS amount, ratio, event_details, raw_event
        FROM athena_upstox_corporate_actions
       ORDER BY isin, effective_date NULLS FIRST, event_hash
       LIMIT $1 OFFSET $2
    `;
    params = [pageLimit, pageOffset];
  } else {
    throw new TypeError("Export kind must be instruments, candles, or actions.");
  }

  const [count, page] = await Promise.all([
    includeTotal ? getPool().query(countSql, countParams) : Promise.resolve(null),
    getPool().query(rowsSql, params),
  ]);
  const rows = page.rows;
  const last = rows.at(-1);
  const nextCursor = kind === "candles" && rows.length
    ? { sessionDate: last.session_date, isin: last.isin }
    : null;
  return {
    kind,
    total: count ? Number(count.rows[0]?.total || 0) : null,
    offset: pageOffset,
    limit: pageLimit,
    rows,
    nextCursor,
  };
}


export async function saveUpstoxResearchReport(payload) {
  await ensureUpstoxSchema();
  if (!payload || payload.schemaVersion !== 1
      || payload.status !== "research_rank_only"
      || payload.provider !== "UPSTOX_HISTORICAL_CANDLE_V3"
      || !/^\d{4}-\d{2}-\d{2}$/.test(String(payload.forecastDate || ""))
      || payload.trainingStarted !== true
      || payload.probabilitiesAllowed !== false
      || payload.predictedReturnsAllowed !== false
      || payload.expectedReturnsAllowed !== false
      || payload.paperTradeAdmissions !== 0
      || !Array.isArray(payload.topCandidates)
      || payload.topCandidates.length !== 5) {
    throw new TypeError("The private Upstox research report failed its schema or safety contract.");
  }
  const candidates = payload.topCandidates.map((item, index) => {
    const rank = Number(item?.rank);
    const symbol = String(item?.symbol || "").trim().toUpperCase();
    const marketCapClass = String(item?.marketCapClass || "");
    const rankScore = Number(item?.rankScore);
    if (rank !== index + 1 || !/^[A-Z0-9&.-]{1,30}$/.test(symbol)
        || !["Small Cap", "Mid Cap"].includes(marketCapClass)
        || !Number.isFinite(rankScore) || rankScore < 0 || rankScore > 100) {
      throw new TypeError("A private Upstox research candidate failed validation.");
    }
    return { rank, symbol, marketCapClass, rankScore };
  });
  const report = {
    schemaVersion: 1,
    status: "research_rank_only",
    model: String(payload.model || "Athena Upstox Intraday Ensemble v1"),
    provider: "UPSTOX_HISTORICAL_CANDLE_V3",
    updatedAt: String(payload.updatedAt || new Date().toISOString()),
    forecastDate: String(payload.forecastDate),
    trainingStarted: true,
    trainingRows: Number(payload.trainingRows) || 0,
    trainingSessions: Number(payload.trainingSessions) || 0,
    walkForward: payload.walkForward && typeof payload.walkForward === "object" ? payload.walkForward : {},
    topCandidates: candidates,
    universeCoverage: payload.universeCoverage && typeof payload.universeCoverage === "object" ? payload.universeCoverage : {},
    target: String(payload.target || ""),
    featureBasis: String(payload.featureBasis || ""),
    corporateActionAdjustmentRequired: false,
    corporateActionRationale: String(payload.corporateActionRationale || ""),
    grossPerformanceOnly: true,
    probabilitiesAllowed: false,
    predictedReturnsAllowed: false,
    expectedReturnsAllowed: false,
    paperTradeAdmissions: 0,
    releaseReady: false,
    notes: Array.isArray(payload.notes) ? payload.notes.slice(0, 10).map(x => String(x).slice(0, 300)) : [],
  };
  await getPool().query(
    `INSERT INTO athena_upstox_research_report (report_key, report, updated_at)
     VALUES ('latest', $1::jsonb, NOW())
     ON CONFLICT (report_key) DO UPDATE
       SET report = EXCLUDED.report, updated_at = NOW()`,
    [JSON.stringify(report)],
  );
  return { status: "stored", forecastDate: report.forecastDate, candidateCount: candidates.length };
}

export async function getFundamentalResearchReport() {
  await ensureUpstoxSchema();
  const result = await getPool().query(
    "SELECT report, updated_at::text AS updated_at FROM athena_fundamental_research_report WHERE report_key = 'latest'"
  );
  if (!result.rowCount) return null;
  return { ...result.rows[0].report, storedAt: result.rows[0].updated_at };
}

export async function getUpstoxResearchReport() {
  await ensureUpstoxSchema();
  const result = await getPool().query(
    "SELECT report, updated_at::text AS updated_at FROM athena_upstox_research_report WHERE report_key = 'latest'"
  );
  if (!result.rowCount) return null;
  const report = result.rows[0].report;
  return { ...report, storedAt: result.rows[0].updated_at };
}
