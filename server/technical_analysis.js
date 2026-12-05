const MIN_CANDLES = 30;
const MAX_CANDLES = 1200;

function round(value, digits = 2) {
  if (!Number.isFinite(value)) return null;
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

function emaSeries(values, period) {
  const result = new Array(values.length).fill(null);
  if (values.length < period) return result;
  let seed = 0;
  for (let i = 0; i < period; i += 1) seed += values[i];
  let current = seed / period;
  result[period - 1] = current;
  const alpha = 2 / (period + 1);
  for (let i = period; i < values.length; i += 1) {
    current = values[i] * alpha + current * (1 - alpha);
    result[i] = current;
  }
  return result;
}

function rsi(values, period = 14) {
  if (values.length <= period) return null;
  let gains = 0;
  let losses = 0;
  for (let i = 1; i <= period; i += 1) {
    const change = values[i] - values[i - 1];
    gains += Math.max(0, change);
    losses += Math.max(0, -change);
  }
  let averageGain = gains / period;
  let averageLoss = losses / period;
  for (let i = period + 1; i < values.length; i += 1) {
    const change = values[i] - values[i - 1];
    averageGain = (averageGain * (period - 1) + Math.max(0, change)) / period;
    averageLoss = (averageLoss * (period - 1) + Math.max(0, -change)) / period;
  }
  if (averageLoss === 0) return averageGain === 0 ? 50 : 100;
  const relativeStrength = averageGain / averageLoss;
  return 100 - (100 / (1 + relativeStrength));
}

function average(values) {
  if (!values.length) return null;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

function detectLatestPatterns(candles) {
  const index = candles.length - 1;
  const current = candles[index];
  const previous = candles[index - 1];
  const twoBack = candles[index - 2];
  const range = Math.max(0.000001, current.high - current.low);
  const body = Math.max(0.000001, Math.abs(current.close - current.open));
  const upper = current.high - Math.max(current.open, current.close);
  const lower = Math.min(current.open, current.close) - current.low;
  const ratio = body / range;
  const patterns = [];
  const add = (name, bias, reason) => patterns.push({ name, bias, date: current.date, reason });

  if (ratio <= 0.10) {
    add("Doji", "Neutral", "Open and close are very close relative to the full session range; this shows indecision, not direction.");
  }
  if (previous && previous.close < previous.open && current.close > current.open &&
      current.open <= previous.close && current.close >= previous.open &&
      body > Math.abs(previous.close - previous.open) * 0.9) {
    add("Bullish Engulfing", "Bullish", "The latest bullish real body engulfs the prior bearish real body.");
  }
  if (previous && previous.close > previous.open && current.close < current.open &&
      current.open >= previous.close && current.close <= previous.open &&
      body > Math.abs(previous.close - previous.open) * 0.9) {
    add("Bearish Engulfing", "Bearish", "The latest bearish real body engulfs the prior bullish real body.");
  }
  const priorDown = previous && twoBack && previous.close < twoBack.close;
  const priorUp = previous && twoBack && previous.close > twoBack.close;
  if (priorDown && ratio <= 0.36 && lower >= body * 2 &&
      upper <= body * 0.65 && current.close >= current.low + range * 0.62) {
    add("Hammer", "Bullish", "A long lower shadow after a short-term decline suggests rejection of lower prices; confirmation is required.");
  }
  if (priorUp && ratio <= 0.36 && upper >= body * 2 &&
      lower <= body * 0.65 && current.close <= current.low + range * 0.38) {
    add("Shooting Star", "Bearish", "A long upper shadow after a short-term rise suggests rejection of higher prices; confirmation is required.");
  }
  if (previous && current.high < previous.high && current.low > previous.low) {
    add("Inside Bar", "Neutral", "The latest session stayed within the prior session range; wait for a confirmed range break.");
  }
  return patterns;
}

function findLevels(candles, currentClose) {
  const start = Math.max(2, candles.length - 62);
  const supports = [];
  const resistances = [];
  for (let i = start; i < candles.length - 2; i += 1) {
    const bar = candles[i];
    const left = candles[i - 1];
    const right = candles[i + 1];
    if (bar.low <= left.low && bar.low <= right.low) supports.push(bar.low);
    if (bar.high >= left.high && bar.high >= right.high) resistances.push(bar.high);
  }
  const below = supports.filter((level) => level < currentClose).sort((a, b) => b - a);
  const above = resistances.filter((level) => level > currentClose).sort((a, b) => a - b);
  const recent = candles.slice(-21, -1);
  return {
    support: below[0] ?? (recent.length ? Math.min(...recent.map((item) => item.low)) : null),
    resistance: above[0] ?? (recent.length ? Math.max(...recent.map((item) => item.high)) : null),
    supportMethod: below.length ? "nearest recent local swing low" : "prior 20-session low fallback",
    resistanceMethod: above.length ? "nearest recent local swing high" : "prior 20-session high fallback",
  };
}

function validateCandles(input) {
  if (!Array.isArray(input)) throw new TypeError("Daily candles must be supplied as an array.");
  if (input.length < MIN_CANDLES) {
    throw new RangeError("At least " + MIN_CANDLES + " valid daily candles are required; received " + input.length + ".");
  }
  if (input.length > MAX_CANDLES) throw new RangeError("The analysis request exceeds the " + MAX_CANDLES + "-candle limit.");
  const rows = input.map((item, index) => {
    const date = String(item?.date || "").slice(0, 10);
    const values = ["open", "high", "low", "close", "volume"].map((key) => Number(item?.[key]));
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || values.some((value) => !Number.isFinite(value))) {
      throw new TypeError("Candle " + index + " has a missing date or non-numeric OHLCV value.");
    }
    const [open, high, low, close, volume] = values;
    if ([open, high, low, close].some((value) => value <= 0) || volume < 0 ||
        high < Math.max(open, close, low) || low > Math.min(open, close, high)) {
      throw new TypeError("Candle " + date + " has an invalid OHLCV range.");
    }
    if (index > 0 && date <= String(input[index - 1]?.date || "").slice(0, 10)) {
      throw new TypeError("Daily candles must be unique and in ascending date order.");
    }
    return { date, open, high, low, close, volume };
  });
  return rows;
}

export function candlesThroughDate(inputCandles, asOf) {
  const cutoff = String(asOf || "");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(cutoff)) {
    throw new TypeError("A valid YYYY-MM-DD analysis session is required.");
  }
  if (!Array.isArray(inputCandles) || !inputCandles.some((item) => item?.date === cutoff)) {
    throw new RangeError("The selected analysis session is not present in the verified candle history.");
  }
  return inputCandles.filter((item) => String(item?.date || "") <= cutoff);
}

/**
 * Explainable technical-analysis rules applied to verified NSE daily OHLCV bars.
 * Scores are evidence points, not probabilities. This module does not place orders.
 */
export function analyzeCandlesticks(symbol, inputCandles) {
  const ticker = String(symbol || "").trim().toUpperCase();
  if (!/^[A-Z0-9&.-]{1,30}$/.test(ticker)) throw new TypeError("A valid NSE symbol is required.");
  const candles = validateCandles(inputCandles);
  const closes = candles.map((item) => item.close);
  const last = candles[candles.length - 1];
  const prior = candles[candles.length - 2];
  const ema20 = emaSeries(closes, 20);
  const ema50 = emaSeries(closes, 50);
  const ema12 = emaSeries(closes, 12);
  const ema26 = emaSeries(closes, 26);
  const ema20Now = ema20.at(-1);
  const ema20Prior = ema20.length > 5 ? ema20.at(-6) : null;
  const ema50Now = ema50.at(-1);
  const macdLine = ema12.at(-1) !== null && ema26.at(-1) !== null
    ? ema12.at(-1) - ema26.at(-1) : null;
  const macdHistory = closes.map((_, index) =>
    ema12[index] !== null && ema26[index] !== null ? ema12[index] - ema26[index] : null
  ).filter((value) => value !== null);
  const macdSignalSeries = emaSeries(macdHistory, 9);
  const macdSignal = macdSignalSeries.at(-1);
  const macdHistogram = macdLine !== null && macdSignal !== null ? macdLine - macdSignal : null;
  const rsi14 = rsi(closes, 14);
  const trueRanges = candles.map((item, index) => {
    if (index === 0) return item.high - item.low;
    const previousClose = candles[index - 1].close;
    return Math.max(item.high - item.low, Math.abs(item.high - previousClose), Math.abs(item.low - previousClose));
  });
  const atr14 = average(trueRanges.slice(-14));
  const averagePriorVolume = average(candles.slice(-21, -1).map((item) => item.volume));
  const volumeRatio = averagePriorVolume > 0 ? last.volume / averagePriorVolume : null;
  const prior20 = candles.slice(-21, -1);
  const prior20High = Math.max(...prior20.map((item) => item.high));
  const prior20Low = Math.min(...prior20.map((item) => item.low));
  const breakout = last.close > prior20High && volumeRatio !== null && volumeRatio >= 1.2;
  const breakdown = last.close < prior20Low && volumeRatio !== null && volumeRatio >= 1.2;
  const levels = findLevels(candles, last.close);
  const patterns = detectLatestPatterns(candles);
  let score = 0;
  const evidence = [];

  if (ema50Now !== null && ema20Now !== null && ema20Prior !== null &&
      last.close > ema20Now && ema20Now > ema50Now && ema20Now > ema20Prior) {
    score += 2;
    evidence.push("Bullish trend alignment: close is above a rising EMA20, and EMA20 is above EMA50.");
  } else if (ema50Now !== null && ema20Now !== null && ema20Prior !== null &&
      last.close < ema20Now && ema20Now < ema50Now && ema20Now < ema20Prior) {
    score -= 2;
    evidence.push("Bearish trend alignment: close is below a falling EMA20, and EMA20 is below EMA50.");
  } else if (ema20Now !== null && last.close > ema20Now) {
    score += 1;
    evidence.push("Close is above EMA20, but the full EMA20/EMA50 bullish alignment is not present.");
  } else if (ema20Now !== null && last.close < ema20Now) {
    score -= 1;
    evidence.push("Close is below EMA20, but the full EMA20/EMA50 bearish alignment is not present.");
  }

  if (macdHistogram !== null && macdHistogram > 0 && macdLine > 0) {
    score += 1;
    evidence.push("MACD line is positive and above its signal line.");
  } else if (macdHistogram !== null && macdHistogram < 0 && macdLine < 0) {
    score -= 1;
    evidence.push("MACD line is negative and below its signal line.");
  }

  if (rsi14 !== null && rsi14 >= 52 && rsi14 <= 68) {
    score += 1;
    evidence.push("RSI(14) is in a positive momentum zone without being conventionally overbought.");
  } else if (rsi14 !== null && rsi14 >= 32 && rsi14 <= 48) {
    score -= 1;
    evidence.push("RSI(14) is in a negative momentum zone without being conventionally oversold.");
  } else if (rsi14 !== null && rsi14 > 70) {
    evidence.push("RSI(14) is above 70; momentum is strong but extended, so chasing is higher risk.");
  } else if (rsi14 !== null && rsi14 < 30) {
    evidence.push("RSI(14) is below 30; the instrument is oversold, which is not by itself a reversal signal.");
  }

  if (breakout) {
    score += 2;
    evidence.push("Close broke above the prior 20-session high with volume at least 1.2 times the prior 20-session average.");
  } else if (breakdown) {
    score -= 2;
    evidence.push("Close broke below the prior 20-session low with volume at least 1.2 times the prior 20-session average.");
  } else if (volumeRatio !== null && volumeRatio >= 1.5 && last.close > last.open) {
    score += 1;
    evidence.push("Bullish candle formed on elevated volume (" + round(volumeRatio, 2) + "x the prior 20-session average), without a confirmed 20-session breakout.");
  } else if (volumeRatio !== null && volumeRatio >= 1.5 && last.close < last.open) {
    score -= 1;
    evidence.push("Bearish candle formed on elevated volume (" + round(volumeRatio, 2) + "x the prior 20-session average), without a confirmed 20-session breakdown.");
  } else {
    evidence.push("No volume-confirmed 20-session breakout or breakdown was detected.");
  }

  const latestDirectionalPattern = patterns.find((item) => item.bias === "Bullish" || item.bias === "Bearish");
  if (latestDirectionalPattern?.bias === "Bullish" && ema20Now !== null && last.close > ema20Now) {
    score += 1;
    evidence.push("Latest candle pattern is bullish and the close is above EMA20: " + latestDirectionalPattern.name + ".");
  } else if (latestDirectionalPattern?.bias === "Bearish" && ema20Now !== null && last.close < ema20Now) {
    score -= 1;
    evidence.push("Latest candle pattern is bearish and the close is below EMA20: " + latestDirectionalPattern.name + ".");
  }
  if (!patterns.length) evidence.push("No supported named candlestick pattern was detected on the latest session.");

  if (levels.support !== null && atr14 > 0 && last.close > levels.support &&
      last.close - levels.support <= atr14 * 0.6 && last.close > last.open) {
    score += 1;
    evidence.push("Latest bullish session closed close to a recent support reference (" + round(levels.support) + ").");
  }

  const bias = score >= 3 ? "Bullish" : score <= -3 ? "Bearish" : "Neutral";
  const longTrigger = round(last.high + Math.max(0.01, atr14 * 0.1));
  const longStop = round(Math.min(last.low, last.close - atr14 * 1.25));
  const longRisk = longTrigger !== null && longStop !== null ? longTrigger - longStop : null;
  const longTarget = longRisk > 0 ? round(longTrigger + 2 * longRisk) : null;
  let recommendation;
  if (bias === "Bullish" && longRisk > 0) {
    recommendation = {
      action: "CONDITIONAL_LONG_WATCH",
      headline: breakout ? "Bullish breakout watch — require follow-through" : "Bullish bias — wait for price confirmation",
      detail: "The evidence leans bullish, but this is a watch condition rather than an instruction to buy. Consider the setup only after a daily close above the trigger with acceptable liquidity and no adverse corporate-action or news event.",
      entryTrigger: longTrigger,
      invalidation: longStop,
      illustrativeTarget: longTarget,
      riskRewardReference: "2R illustrative target; not a forecast",
    };
  } else if (bias === "Bearish") {
    recommendation = {
      action: "AVOID_FRESH_LONGS",
      headline: "Bearish bias — avoid chasing new long entries",
      detail: "Trend/momentum evidence is weak. Existing positions need an independently defined risk plan. A short setup is not proposed by this engine.",
      entryTrigger: null,
      invalidation: levels.resistance === null ? null : round(levels.resistance),
      illustrativeTarget: null,
      riskRewardReference: null,
    };
  } else {
    recommendation = {
      action: "NO_TRADE",
      headline: "No clear directional edge — wait",
      detail: "The current evidence is mixed or insufficient. Wait for a confirmed range break, better trend alignment, or volume-supported follow-through instead of forcing a trade.",
      entryTrigger: null,
      invalidation: null,
      illustrativeTarget: null,
      riskRewardReference: null,
    };
  }

  const warnings = [
    "This engine uses deterministic technical-analysis rules. It is not a generative LLM and does not produce calibrated win probabilities.",
    "Input is NSE end-of-day daily OHLCV; the engine does not see intraday order flow, a live order book, news, fundamentals or your execution costs.",
    "NSE prices are raw as published. Corporate actions can distort moving averages, support/resistance and ATR around ex-dates.",
    "All entry, invalidation and target values are illustrative price levels, not executable orders or guaranteed outcomes.",
  ];
  return {
    schemaVersion: 1,
    engine: "Athena Technical Analysis Engine v1",
    engineMode: "deterministic_technical_rules",
    symbol: ticker,
    timeframe: "1D",
    asOf: last.date,
    candlesAnalyzed: candles.length,
    bias,
    evidenceScore: score,
    evidenceScoreMeaning: "Rule evidence points only; not a probability or confidence percentage.",
    summary: bias === "Bullish"
      ? "Technical evidence currently leans bullish, subject to confirmation and risk controls."
      : bias === "Bearish"
        ? "Technical evidence currently leans bearish; fresh long exposure is not supported by this reading."
        : "Technical evidence is mixed; the engine does not identify a strong directional setup.",
    recommendation,
    indicators: {
      close: round(last.close),
      ema20: round(ema20Now),
      ema50: round(ema50Now),
      rsi14: round(rsi14),
      macdLine: round(macdLine, 4),
      macdSignal: round(macdSignal, 4),
      macdHistogram: round(macdHistogram, 4),
      atr14: round(atr14),
      averageVolume20: round(averagePriorVolume, 0),
      latestVolume: round(last.volume, 0),
      volumeRatio20: round(volumeRatio),
      prior20High: round(prior20High),
      prior20Low: round(prior20Low),
    },
    levels: {
      support: round(levels.support),
      resistance: round(levels.resistance),
      supportMethod: levels.supportMethod,
      resistanceMethod: levels.resistanceMethod,
    },
    latestPatterns: patterns,
    evidence,
    conditionsToReassess: [
      "A daily close back through EMA20 or a failed breakout invalidates part of the current directional evidence.",
      "A material corporate action, exchange notice, earnings event or company announcement can make historical technical levels unreliable.",
      "A large opening gap, poor bid/ask depth, abnormal spread or illiquidity can make an otherwise valid chart setup unsuitable.",
    ],
    warnings,
  };
}
