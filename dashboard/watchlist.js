(function () {
  "use strict";
  var KEY = "athena-watchlist-v1";
  var SECTION_ID = "watchlist";
  var SERIES = new Set(["EQ", "BE", "BZ", "SM", "ST", "SZ"]);
  var state = { items: [], selectedKey: "", searchRequest: 0, chartRequest: 0, performanceRequest: 0, performanceRows: [], timeframeManuallySelected: false };
  var section, listRoot, searchInput, searchResults, chartRoot, chartNote, chartTitle, timeframe, countNode;
  var searchForm, searchToggle, minuteModeButton;


  function ensureStyles() {
    if (document.getElementById("watchlist-style")) return;
    var style = document.createElement("style");
    style.id = "watchlist-style";
    style.textContent = `
      .watchlist-search-form{display:flex;align-items:flex-end;gap:10px;flex-wrap:wrap}
      .watchlist-search-form>div{display:flex;flex:1 1 280px;flex-direction:column;gap:6px;min-width:0}
      .watchlist-search-form label{font-size:10px;color:var(--m)}
      .watchlist-search-form input,.watchlist-chart-controls select{width:100%;background:var(--control-bg);color:var(--t);border:1px solid var(--line);border-radius:8px;padding:9px 11px;font:inherit;font-size:12px;min-height:36px}
      .watchlist-search-form button,.watchlist-chart-controls button,.watchlist-search-add{background:var(--control-bg);color:var(--t);border:1px solid var(--line);border-radius:8px;padding:9px 12px;font:inherit;font-size:11px;cursor:pointer;min-height:36px}
      .watchlist-alert{margin:0 0 13px;padding:10px 13px;border:1px solid var(--r);border-radius:9px;background:rgba(236,128,132,.10);color:var(--r);font-size:11px;line-height:1.55}
      .watchlist-alert[hidden]{display:none!important}
      .watchlist-search-toggle{display:flex;align-items:center;justify-content:center;width:100%;background:var(--control-bg);color:var(--t);border:1px solid var(--line);border-radius:8px;padding:9px 12px;font:inherit;font-size:11px;font-weight:650;cursor:pointer;min-height:36px;margin-bottom:8px}
      .watchlist-search-toggle:hover,.watchlist-intraday-shortcut:hover{border-color:var(--c);color:var(--c)}
      .watchlist-search-form[hidden],.watchlist-search-results[hidden]{display:none!important}
      .watchlist-intraday-shortcut[aria-pressed="true"]{background:#1b4337!important;color:#c9f2df!important;border-color:#61c99d!important}
      .watchlist-search-results{display:grid;gap:6px;margin-top:10px}
      .watchlist-search-result{display:flex;justify-content:space-between;align-items:center;gap:10px;border:1px solid var(--line);border-radius:9px;padding:9px 11px;background:var(--panel-gradient);min-width:0}
      .watchlist-search-result>div{display:flex;flex-direction:column;min-width:0}
      .watchlist-search-result strong{font-size:11px}
      .watchlist-search-result span{font-size:9px;color:var(--m);overflow-wrap:anywhere}
      .watchlist-layout{display:grid;grid-template-columns:minmax(235px,.7fr) minmax(0,1.45fr);gap:13px;align-items:start}
      .watchlist-list-panel,.watchlist-chart-panel{min-width:0}
      .watchlist-items{display:grid;gap:7px;max-height:640px;overflow:auto}
      .watchlist-stock{display:flex;align-items:stretch;gap:5px;border:1px solid var(--line);border-radius:9px;background:var(--panel-gradient);padding:5px;min-width:0}
      .watchlist-stock.active{border-color:var(--c);box-shadow:inset 0 0 0 1px var(--c)}
      .watchlist-stock-select{display:flex;flex:1;min-width:0;flex-direction:column;align-items:flex-start;text-align:left;gap:3px;padding:7px 8px;border:0;background:transparent;color:var(--t);cursor:pointer}
      .watchlist-stock-select strong{font-size:12px}
      .watchlist-stock-select span{font-size:9px;color:var(--m);overflow:hidden;text-overflow:ellipsis;max-width:100%;white-space:nowrap}
      .watchlist-remove{border:0;border-radius:7px;background:transparent;color:var(--m);font-size:18px;padding:0 9px;cursor:pointer}
      .watchlist-remove:hover{color:var(--r);background:rgba(200,80,80,.08)}
      .watchlist-empty{padding:18px 12px;text-align:center;color:var(--m);font-size:10px;border:1px dashed var(--line);border-radius:9px}
      .watchlist-empty.error{color:var(--r)}
      .watchlist-chart-controls{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
      .watchlist-chart-controls select{width:auto;min-width:104px}
      #watchlist-chart{width:100%;height:560px;min-height:420px;min-width:0}
      #watchlist-chart .lp-chart-module{height:100%;min-height:0}
      #watchlist-chart-note{margin-top:9px}
      #watchlist-message{margin-top:8px}
      #watchlist-message.error{color:var(--r)}
      .watchlist-bookmark{display:inline-flex;align-items:center;justify-content:center;flex:0 0 28px;width:28px;height:28px;margin-left:6px;padding:0;border:1px solid var(--line);border-radius:7px;background:var(--control-bg);color:var(--m);font-size:17px;line-height:1;cursor:pointer;vertical-align:middle}
      .watchlist-bookmark:hover,.watchlist-bookmark.saved{color:var(--a);border-color:var(--a);background:rgba(180,140,40,.08)}
      .watchlist-bookmark-card{margin-left:auto;align-self:flex-start}
      html[data-theme="light"] .watchlist-search-form input,
      html[data-theme="light"] .watchlist-chart-controls select{background:#fff;border-color:var(--line);color:var(--t)}
      @media(max-width:980px){.watchlist-layout{grid-template-columns:1fr}#watchlist-chart{height:520px;min-height:380px}}
      @media(max-width:520px){.watchlist-search-form{align-items:stretch}.watchlist-search-form button{width:100%}#watchlist-chart{height:440px;min-height:340px}.watchlist-chart-controls{width:100%}.watchlist-chart-controls select{flex:1}}\n      .watchlist-performance-detail{margin-top:12px;padding:11px;border:1px solid var(--line);border-radius:9px;background:var(--panel-gradient)}\n      .watchlist-performance-detail h4{margin:0 0 6px;font-size:12px}.watchlist-performance-detail p{font-size:10px;color:var(--m);line-height:1.6;margin:5px 0}.watchlist-performance-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px;margin:9px 0}.watchlist-performance-grid>div{border:1px solid var(--line);border-radius:7px;padding:8px;min-width:0}.watchlist-performance-grid span{display:block;font-size:9px;color:var(--m)}.watchlist-performance-grid strong{display:block;font-size:11px;overflow-wrap:anywhere}.watchlist-performance-list{margin:5px 0 0;padding-left:18px;font-size:10px;color:var(--m);line-height:1.6}.watchlist-news-link{display:block;font-size:10px;margin:5px 0;overflow-wrap:anywhere}.watchlist-eod-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.watchlist-eod-card{border:1px solid var(--line);border-radius:8px;padding:10px;margin:7px 0}.watchlist-eod-card strong{font-size:11px}.watchlist-eod-card ul{margin:6px 0 0;padding-left:17px;font-size:10px;color:var(--m);line-height:1.6}.watchlist-number-positive{color:var(--g)}.watchlist-number-negative{color:var(--r)}.watchlist-performance-detail a,.watchlist-eod-card a{color:var(--c)}\n      @media(max-width:760px){.watchlist-performance-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.watchlist-eod-grid{grid-template-columns:1fr}}
    `;
    document.head.appendChild(style);
  }

  function validSymbol(value) {
    var symbol = String(value || "").trim().toUpperCase();
    return /^[A-Z0-9&.-]{1,30}$/.test(symbol) ? symbol : "";
  }
  function validSeries(value) {
    var series = String(value || "EQ").trim().toUpperCase();
    return SERIES.has(series) ? series : "EQ";
  }
  function keyOf(item) { return item.symbol + "|" + item.series; }
  function readSaved() {
    try {
      var parsed = JSON.parse(window.localStorage.getItem(KEY) || "[]");
      if (!Array.isArray(parsed)) return [];
      var unique = new Map();
      parsed.forEach(function (item) {
        var symbol = validSymbol(item && item.symbol);
        var series = validSeries(item && item.series);
        if (!symbol) return;
        var clean = {
          symbol: symbol,
          series: series,
          name: String(item.name || symbol).slice(0, 120),
          addedAt: String(item.addedAt || "")
        };
        unique.set(keyOf(clean), clean);
      });
      return Array.from(unique.values()).slice(0, 100);
    } catch (_) {
      return [];
    }
  }
  function persist() {
    try { window.localStorage.setItem(KEY, JSON.stringify(state.items)); }
    catch (_) { showMessage("Watchlist could not be saved in this browser. Check browser storage permissions."); }
    renderList();
    updateBookmarks();
  }
  function showMessage(message, isError) {
    var node = document.getElementById("watchlist-alert");
    if (!node) return;
    if (!isError) {
      node.hidden = true;
      node.textContent = "";
      return;
    }
    node.textContent = String(message || "Watchlist encountered an issue.");
    node.hidden = false;
  }
  function isSaved(symbol, series) {
    var key = String(symbol || "").toUpperCase() + "|" + validSeries(series);
    return state.items.some(function (item) { return keyOf(item) === key; });
  }
  function addItem(symbolValue, seriesValue, nameValue) {
    var symbol = validSymbol(symbolValue);
    var series = validSeries(seriesValue);
    if (!symbol) return false;
    var key = symbol + "|" + series;
    var existing = state.items.find(function (item) { return keyOf(item) === key; });
    if (existing) {
      showMessage(symbol + " is already in your watchlist.");
      return false;
    }
    if (state.items.length >= 100) {
      showMessage("Watchlist limit reached (100 stocks). Remove a stock before adding another.", true);
      return false;
    }
    state.items.unshift({
      symbol: symbol,
      series: series,
      name: String(nameValue || symbol).slice(0, 120),
      addedAt: new Date().toISOString()
    });
    persist();
    showMessage(symbol + " · " + series + " added to your watchlist.");
    if (section && section.classList.contains("active")) refreshPerformance({manual:false,refreshDaily:afterNseClose(),includeNews:afterNseClose()});
    return true;
  }
  function removeItem(itemKey) {
    state.items = state.items.filter(function (item) { return keyOf(item) !== itemKey; });
    if (state.selectedKey === itemKey) {
      state.selectedKey = "";
      state.chartRequest += 1;
      chartTitle.textContent = "Select a stock";
      chartRoot.textContent = "Choose a saved stock to open its chart.";
      chartNote.textContent = "Watchlist charts use the Upstox Analytics Token on the server.";
    }
    persist();
    showMessage("Stock removed from your watchlist.");
    if (section && section.classList.contains("active") && state.items.length) refreshPerformance({manual:false,refreshDaily:afterNseClose(),includeNews:afterNseClose()});
  }
  function makeButton(text, className, title) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = className || "";
    button.textContent = text;
    button.title = title || text;
    button.setAttribute("aria-label", title || text);
    return button;
  }
  function renderList() {
    if (!listRoot) return;
    countNode.textContent = String(state.items.length);
    if (!state.items.length) {
      listRoot.innerHTML = '<div class="watchlist-empty">Your watchlist is empty. Bookmark a stock from Athena’s tables or search for an NSE stock above.</div>';
      return;
    }
    listRoot.innerHTML = "";
    state.items.forEach(function (item) {
      var itemKey = keyOf(item);
      var row = document.createElement("div");
      row.className = "watchlist-stock" + (itemKey === state.selectedKey ? " active" : "");
      var select = makeButton("", "watchlist-stock-select", "View " + item.symbol + " chart");
      var symbol = document.createElement("strong");
      symbol.textContent = item.symbol;
      var details = document.createElement("span");
      details.textContent = item.name + " · NSE " + item.series;
      select.appendChild(symbol);
      select.appendChild(details);
      select.addEventListener("click", function () { selectItem(item); });
      var remove = makeButton("×", "watchlist-remove", "Remove " + item.symbol + " from watchlist");
      remove.addEventListener("click", function () { removeItem(itemKey); });
      row.appendChild(select);
      row.appendChild(remove);
      listRoot.appendChild(row);
    });
  }
  function updateBookmarks() {
    document.querySelectorAll("[data-watchlist-add]").forEach(function (button) {
      var symbol = button.getAttribute("data-symbol");
      var series = button.getAttribute("data-series") || "EQ";
      var saved = isSaved(symbol, series);
      var label = saved ? "★" : "☆";
      if (button.textContent !== label) button.textContent = label;
      button.setAttribute("aria-pressed", saved ? "true" : "false");
      var title = saved ? "Remove from watchlist" : "Add to watchlist";
      if (button.title !== title) button.title = title;
      var ariaLabel = (saved ? "Remove " : "Add ") + symbol + (saved ? " from" : " to") + " watchlist";
      if (button.getAttribute("aria-label") !== ariaLabel) button.setAttribute("aria-label", ariaLabel);
      button.classList.toggle("saved", saved);
    });
  }
  function textBeforeSeries(node) {
    if (!node) return "";
    for (var i = 0; i < node.childNodes.length; i += 1) {
      var child = node.childNodes[i];
      if (child.nodeType === 3 && child.textContent.trim()) return child.textContent.trim().split(/\s+/)[0];
    }
    var strong = node.querySelector("strong");
    return strong ? strong.textContent.trim().split(/\s+/)[0] : node.textContent.trim().split(/\s+/)[0];
  }
  function addBookmark(row, symbol, series) {
    if (!row || !validSymbol(symbol) || row.querySelector("[data-watchlist-add]")) return;
    var button = makeButton("☆", "watchlist-bookmark", "Add " + symbol + " to watchlist");
    button.setAttribute("data-watchlist-add", "");
    button.setAttribute("data-symbol", validSymbol(symbol));
    button.setAttribute("data-series", validSeries(series));
    var cell = document.createElement("td");
    cell.className = "watchlist-action-cell";
    cell.appendChild(button);
    row.appendChild(cell);
  }
  function decorateTables() {
    document.querySelectorAll(".section:not(#watchlist) table tbody tr, .si-pane table tbody tr").forEach(function (row) {
      if (row.closest("#watchlist")) return;
      var cells = Array.from(row.querySelectorAll("td"));
      if (!cells.length) return;
      var seriesNode = row.querySelector(".series");
      var cell = seriesNode ? seriesNode.parentElement : cells[0];
      var symbol = validSymbol(row.getAttribute("data-symbol")) ||
        validSymbol((cell.querySelector(".symbol") || {}).textContent) ||
        validSymbol(textBeforeSeries(cell));
      if (!symbol) return;
      var series = seriesNode ? seriesNode.textContent.trim().split(/\s+/)[0] : (row.getAttribute("data-series") || "EQ");
      var table = row.closest("table");
      var heading = table && table.querySelector("thead tr");
      if (heading && !heading.querySelector("[data-watchlist-heading]")) {
        var th = document.createElement("th");
        th.textContent = "Save";
        th.setAttribute("data-watchlist-heading", "");
        heading.appendChild(th);
      }
      addBookmark(row, symbol, series);
    });
    document.querySelectorAll(".suggestion-card").forEach(function (card) {
      var top = card.querySelector(".suggestion-top");
      var heading = card.querySelector(".suggestion-top h3");
      if (!top || !heading || top.querySelector("[data-watchlist-add]")) return;
      var seriesNode = heading.querySelector(".series");
      var symbol = validSymbol(textBeforeSeries(heading));
      if (!symbol) return;
      var series = seriesNode ? seriesNode.textContent.trim().split(/\s+/)[0] : "EQ";
      var button = makeButton("☆", "watchlist-bookmark watchlist-bookmark-card", "Add " + symbol + " to watchlist");
      button.setAttribute("data-watchlist-add", "");
      button.setAttribute("data-symbol", symbol);
      button.setAttribute("data-series", validSeries(series));
      top.appendChild(button);
    });
    updateBookmarks();
  }
  function showSearchResults(instruments) {
    searchResults.innerHTML = "";
    if (!instruments.length) {
      var empty = document.createElement("div");
      empty.className = "watchlist-empty";
      empty.textContent = "No matching NSE equity instrument was found in the latest Upstox instrument master.";
      searchResults.appendChild(empty);
      return;
    }
    instruments.forEach(function (item) {
      var row = document.createElement("div");
      row.className = "watchlist-search-result";
      var details = document.createElement("div");
      var ticker = document.createElement("strong");
      ticker.textContent = item.symbol + " · " + item.series;
      var name = document.createElement("span");
      name.textContent = item.name || item.symbol;
      details.appendChild(ticker);
      details.appendChild(name);
      var add = makeButton("Add", "watchlist-search-add", "Add " + item.symbol + " to watchlist");
      add.setAttribute("data-watchlist-search-add", "");
      add.setAttribute("data-symbol", item.symbol);
      add.setAttribute("data-series", item.series);
      add.setAttribute("data-name", item.name || item.symbol);
      row.appendChild(details);
      row.appendChild(add);
      searchResults.appendChild(row);
    });
  }
  async function searchInstruments(query) {
    var request = ++state.searchRequest;
    showMessage("Searching the Upstox NSE instrument master…");
    searchResults.innerHTML = '<div class="watchlist-empty">Searching…</div>';
    try {
      var response = await fetch("/api/upstox/instruments?query=" + encodeURIComponent(query), {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" }
      });
      var payload = await response.json();
      if (request !== state.searchRequest) return;
      if (!response.ok) throw new Error(payload.error || "Instrument search failed.");
      showSearchResults(Array.isArray(payload.instruments) ? payload.instruments : []);
      showMessage((payload.count || 0) + " NSE equity match(es). Select the correct series before adding.");
    } catch (error) {
      if (request !== state.searchRequest) return;
      searchResults.innerHTML = "";
      showMessage(error.message || "Search unavailable.", true);
    }
  }
  function isNseCashSessionWindow() {
    var parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Kolkata",
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false
    }).formatToParts(new Date());
    var values = {};
    parts.forEach(function (part) { values[part.type] = part.value; });
    if (values.weekday === "Sat" || values.weekday === "Sun") return false;
    var minutes = Number(values.hour) * 60 + Number(values.minute);
    return minutes >= 555 && minutes <= 930;
  }

  function selectItem(item) {
    state.selectedKey = keyOf(item);
    renderList();
    loadChart(item, false);
  }
  function draw(item, payload, tf) {
    if (typeof window.AthenaCandlestickChart !== "function") {
      chartNote.textContent = "Candlestick chart module is still loading. It will appear when the chart workspace is ready.";
      return;
    }
    window.AthenaCandlestickChart(chartRoot, item.symbol, payload.candles, {
      timeframe: tf,
      series: item.series,
      disableAI: tf !== "1D",
      analysisEndpoint: "/api/upstox/analysis/candlestick"
    });
    var timeframeLabel = tf === "1D" ? "Daily candles" : tf === "1m" ? "1-minute candles" : tf + " intraday candles";
    chartTitle.textContent = item.symbol + " · " + timeframeLabel;
    chartNote.textContent = "Source: " + payload.source + " · Latest candle: " + payload.sourceTimestamp +
      " · Received: " + (payload.capturedAt || "timestamp unavailable") +
      (payload.cached ? " · Cache age " + (payload.cacheAgeSeconds ?? "—") + " seconds." : ". ") +
      (payload.limitations || []).join(" ") +
      (tf === "1D" ? "" : " Each candle represents a " + tf + " OHLCV interval. Athena refreshes the selected intraday chart once per minute while the Watchlist is visible; this is not a tick-by-tick stream. AI technical analysis remains available on daily candles only.");
  }
  async function loadChart(item, force) {
    if (!item || !section.classList.contains("active")) return;
    var tf = timeframe.value;
    var request = ++state.chartRequest;
    chartTitle.textContent = item.symbol + " · " + (tf === "1D" ? "Daily" : tf + " intraday") + " candles";
    chartRoot.innerHTML = '<div class="watchlist-empty">Requesting verified Upstox ' + tf + ' candles…</div>';
    chartNote.textContent = "The Upstox Analytics Token stays on the server; the browser receives only normalized candle data.";
    try {
      var url = "/api/upstox/candles?symbol=" + encodeURIComponent(item.symbol) +
        "&series=" + encodeURIComponent(item.series) + "&timeframe=" + encodeURIComponent(tf) +
        (force ? "&refresh=1" : "") + "&_=" + Date.now();
      var response = await fetch(url, {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" }
      });
      var payload = await response.json();
      if (request !== state.chartRequest) return;
      if (!response.ok || !Array.isArray(payload.candles) || !payload.candles.length) {
        throw new Error(payload.error || "No valid candles are currently available from Upstox.");
      }
      draw(item, payload, tf);
      showMessage(item.symbol + " · " + tf + " chart loaded from " + payload.source + ".");
    } catch (error) {
      if (request !== state.chartRequest) return;
      chartRoot.innerHTML = "";
      var problem = document.createElement("div");
      problem.className = "watchlist-empty error";
      problem.textContent = error.message || "Candle request failed.";
      chartRoot.appendChild(problem);
      chartNote.textContent = "No fallback candles are used. Check the selected NSE series and Upstox data availability.";
    }
  }
  function formatPercent(value) {
    var number = Number(value);
    if (value === null || value === undefined || value === "" || !Number.isFinite(number)) return "—";
    return (number > 0 ? "+" : "") + number.toFixed(2) + "%";
  }
  function formatQuantity(value) {
    var number = Number(value);
    return value === null || value === undefined || value === "" || !Number.isFinite(number)
      ? "—" : Math.round(number).toLocaleString("en-IN");
  }
  function indiaClock() {
    var parts = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kolkata", weekday: "short", year: "numeric",
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false
    }).formatToParts(new Date());
    return Object.fromEntries(parts.map(function (part) { return [part.type, part.value]; }));
  }
  function afterNseClose() {
    var p = indiaClock();
    if (p.weekday === "Sat" || p.weekday === "Sun") return true;
    return Number(p.hour) * 60 + Number(p.minute) >= 945;
  }
  function addNode(parent, tagName, className, content) {
    var node = document.createElement(tagName);
    if (className) node.className = className;
    if (content !== undefined && content !== null) node.textContent = String(content);
    parent.appendChild(node);
    return node;
  }
  function performanceCell(row, content, className) {
    var cell = document.createElement("td");
    if (className) cell.className = className;
    cell.textContent = content === null || content === undefined ? "—" : String(content);
    row.appendChild(cell);
    return cell;
  }
  function renderPerformanceDetails(item) {
    var root = document.getElementById("watchlist-performance-detail");
    if (!root) return;
    root.innerHTML = "";
    if (!item) {
      root.textContent = "Select Analyse on a stock to inspect its technical evidence, levels, indicators and available news context.";
      return;
    }
    addNode(root, "h4", "", item.symbol + " · " + (item.sessionDate || "session unavailable") + " · " + (item.technical?.bias || "Technical read unavailable"));
    addNode(root, "p", "", item.technical?.summary || item.error || "No technical summary is available.");
    var grid = document.createElement("div");
    grid.className = "watchlist-performance-grid";
    [
      ["Last price / basis", item.price == null ? "—" : "₹" + Number(item.price).toLocaleString("en-IN",{maximumFractionDigits:2}) + " · " + (item.priceSource || "—")],
      ["Support", item.support == null ? "—" : "₹" + Number(item.support).toFixed(2) + " · " + formatPercent(item.supportDistancePct) + " away"],
      ["Resistance", item.resistance == null ? "—" : "₹" + Number(item.resistance).toFixed(2) + " · " + formatPercent(item.resistanceDistancePct) + " away"],
      ["Volume / 20D average", item.volumeRatio20 == null ? "—" : Number(item.volumeRatio20).toFixed(2) + "×"],
      ["EMA20 / EMA50", item.technical?.indicators ? String(item.technical.indicators.ema20 ?? "—") + " / " + String(item.technical.indicators.ema50 ?? "—") : "—"],
      ["RSI(14)", item.technical?.indicators?.rsi14 == null ? "—" : Number(item.technical.indicators.rsi14).toFixed(1)],
      ["MACD histogram", item.technical?.indicators?.macdHistogram == null ? "—" : String(item.technical.indicators.macdHistogram)],
      ["ATR(14)", item.technical?.indicators?.atr14 == null ? "—" : String(item.technical.indicators.atr14)]
    ].forEach(function (entry) {
      var cell = document.createElement("div");
      addNode(cell, "span", "", entry[0]);
      addNode(cell, "strong", "", entry[1]);
      grid.appendChild(cell);
    });
    root.appendChild(grid);
    addNode(root, "strong", "", "Possible technical contributors");
    var driverList = document.createElement("ul");
    driverList.className = "watchlist-performance-list";
    (item.possibleTechnicalDrivers || []).forEach(function (driver) { addNode(driverList, "li", "", driver.text || driver); });
    root.appendChild(driverList);
    if (item.technical?.evidence?.length) {
      addNode(root, "strong", "", "Technical rule evidence");
      var evidence = document.createElement("ul");
      evidence.className = "watchlist-performance-list";
      item.technical.evidence.forEach(function (line) { addNode(evidence, "li", "", line); });
      root.appendChild(evidence);
    }
    if (item.technical?.latestPatterns?.length) {
      addNode(root, "strong", "", "Latest candle patterns");
      var patterns = document.createElement("ul");
      patterns.className = "watchlist-performance-list";
      item.technical.latestPatterns.forEach(function (pattern) {
        addNode(patterns, "li", "", pattern.name + " · " + pattern.bias + " — " + pattern.reason);
      });
      root.appendChild(patterns);
    }
    if (item.news) {
      addNode(root, "strong", "", "Relevant headlines to verify · " + (item.news.provider || "News search"));
      if (item.news.items?.length) {
        item.news.items.forEach(function (story) {
          if (!/^https:\/\//i.test(String(story.url || ""))) return;
          var link = document.createElement("a");
          link.className = "watchlist-news-link";
          link.href = story.url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = (story.title || "News story") + " · " + (story.source || "Source not labelled") + " · " + (story.publishedAt || "Time unavailable");
          root.appendChild(link);
        });
      } else {
        addNode(root, "p", "", item.news.error || "No matching headline was returned for this session window.");
      }
      addNode(root, "p", "", item.news.note || "Search results are leads, not proof of causation.");
    }
    addNode(root, "p", "", item.attributionWarning || "Technical evidence is not proof of causation.");
    (item.technical?.warnings || []).forEach(function (warning) { addNode(root, "p", "", warning); });
  }
  function renderEodReview(payload) {
    var root = document.getElementById("watchlist-eod-content");
    var label = document.getElementById("watchlist-eod-session");
    if (!root || !label) return;
    root.innerHTML = "";
    if (!payload.afterClose) {
      label.textContent = "After NSE cash close";
      root.textContent = "The retrospective review runs after 15:45 IST, once the current session has completed.";
      return;
    }
    label.textContent = payload.sessionDate ? "Latest session · " + payload.sessionDate : "Session date unavailable";
    var rows = (payload.rows || []).filter(function (row) { return row.status === "available"; });
    if (!rows.length) {
      root.textContent = "No completed-session performance rows were available. Check Upstox candle availability and try Refresh performance.";
      return;
    }
    var positives = rows.filter(function (row) { return Number(row.dailyChangePct) > 0; })
      .sort(function (a,b) { return b.dailyChangePct - a.dailyChangePct; }).slice(0,5);
    var negatives = rows.filter(function (row) { return Number(row.dailyChangePct) < 0; })
      .sort(function (a,b) { return a.dailyChangePct - b.dailyChangePct; }).slice(0,3);
    if (!positives.length) addNode(root, "p", "", "None of the saved stocks finished the latest completed session higher.");
    var grid = document.createElement("div");
    grid.className = "watchlist-eod-grid";
    function addGroup(title, data, positive) {
      var column = document.createElement("div");
      addNode(column, "strong", "", title);
      if (!data.length) addNode(column, "p", "", "No stocks in this group.");
      data.forEach(function (item) {
        var card = document.createElement("div");
        card.className = "watchlist-eod-card";
        addNode(card, "strong", positive ? "watchlist-number-positive" : "watchlist-number-negative",
          item.symbol + " · " + formatPercent(item.dailyChangePct));
        var list = document.createElement("ul");
        (item.possibleTechnicalDrivers || []).slice(0,3).forEach(function (driver) { addNode(list, "li", "", driver.text || driver); });
        if (item.news?.items?.length) {
          item.news.items.slice(0,2).forEach(function (story) {
            var li = document.createElement("li");
            if (/^https:\/\//i.test(String(story.url || ""))) {
              var a = document.createElement("a");
              a.href = story.url; a.target = "_blank"; a.rel = "noopener noreferrer";
              a.textContent = (story.title || "Related headline") + " · " + (story.source || "Source");
              li.appendChild(a);
            } else li.textContent = story.title || "Related headline";
            list.appendChild(li);
          });
        } else if (positive) {
          addNode(list, "li", "", item.news?.error || "No matching headline returned; technical observations only.");
        }
        card.appendChild(list);
        column.appendChild(card);
      });
      grid.appendChild(column);
    }
    addGroup("Top positive performers", positives, true);
    addGroup("Largest declines", negatives, false);
    root.appendChild(grid);
    addNode(root, "p", "", "Review method: compare previous close, open-to-close return, opening gap, volume versus the prior 20-session average, 20-session breakout/breakdown, EMA trend, RSI, candle patterns and time-stamped news headlines. Technical/news observations are not proof of causation.");
  }
  window.AthenaRenderPersistedEod = function (review) {
    if (review && review.payload) renderEodReview(review.payload);
  };
  function renderPerformance(payload) {
    state.performanceRows = Array.isArray(payload.rows) ? payload.rows : [];
    var stamp = document.getElementById("watchlist-performance-asof");
    if (stamp) stamp.textContent = "Updated " + (payload.capturedAt ? new Date(payload.capturedAt).toLocaleTimeString("en-IN",{timeZone:"Asia/Kolkata"}) : "—");
    var rows = state.performanceRows.filter(function (item) { return item.status === "available"; });
    var best = rows.slice().sort(function (a,b) { return (b.dailyChangePct ?? -Infinity) - (a.dailyChangePct ?? -Infinity); })[0];
    var quotes = rows.filter(function (item) { return item.quoteStatus === "fresh"; }).length;
    var kpis = document.getElementById("watchlist-performance-kpis");
    if (kpis) {
      kpis.innerHTML = "";
      [
        ["Stocks tracked", String(rows.length) + " / " + String(payload.requestedCount || state.items.length), "Verified daily histories"],
        ["Best session move", best ? best.symbol + " · " + formatPercent(best.dailyChangePct) : "—", best?.sessionDate || "No completed session"],
        ["Strong movers", String(rows.filter(function (x) { return x.strongMover; }).length), "Daily gain ≥ 2%"],
        ["Live quote coverage", String(quotes) + " / " + String(rows.length), "Fresh Upstox quote and last trade"]
      ].forEach(function (entry) {
        var card = document.createElement("div"); card.className = "card";
        addNode(card, "div", "label", entry[0]); addNode(card, "div", "value", entry[1]); addNode(card, "div", "hint", entry[2]);
        kpis.appendChild(card);
      });
    }
    var body = document.getElementById("watchlist-performance-rows");
    if (body) {
      body.innerHTML = "";
      if (!state.items.length) body.innerHTML = '<tr><td colspan="9" class="watchlist-empty">Add stocks to begin monitoring.</td></tr>';
      else if (!rows.length) body.innerHTML = '<tr><td colspan="9" class="watchlist-empty">Performance data unavailable: ' + String((payload.error || (payload.rows || []).find(function (x) { return x.error; })?.error || "check Upstox data")) .replace(/[&<>]/g,"") + '</td></tr>';
      rows.forEach(function (item) {
        var row = document.createElement("tr");
        performanceCell(row, item.symbol);
        performanceCell(row, formatPercent(item.dailyChangePct), Number(item.dailyChangePct) >= 0 ? "watchlist-number-positive" : "watchlist-number-negative");
        performanceCell(row, formatPercent(item.intradayChangePct), Number(item.intradayChangePct) >= 0 ? "watchlist-number-positive" : "watchlist-number-negative");
        var volume = performanceCell(row, formatQuantity(item.volume));
        volume.title = item.volumeSource || "";
        var multiple = item.volumeRatio20 == null ? "—" : Number(item.volumeRatio20).toFixed(2) + "×";
        var ratioCell = performanceCell(row, multiple);
        ratioCell.title = item.volumeRatioBasis || "Volume ratio relative to the prior 20-session average";
        performanceCell(row, item.supportDistancePct == null ? "—" : formatPercent(item.supportDistancePct));
        performanceCell(row, item.resistanceDistancePct == null ? "—" : formatPercent(item.resistanceDistancePct));
        performanceCell(row, item.technical?.bias || "—");
        var action = document.createElement("td");
        var btn = makeButton("Analyse", "watchlist-search-add", "Analyse " + item.symbol);
        btn.setAttribute("data-performance-symbol", item.symbol);
        action.appendChild(btn); row.appendChild(action);
        body.appendChild(row);
      });
      (payload.rows || []).filter(function (item) { return item.status !== "available"; }).forEach(function (item) {
        var row = document.createElement("tr");
        performanceCell(row, item.symbol || "—");
        var cell = performanceCell(row, "Data unavailable");
        cell.colSpan = 8;
        body.appendChild(row);
      });
    }
    renderEodReview(payload);
    var message = document.getElementById("watchlist-message");
    if (message) message.textContent = "Performance is based on Upstox data. Live quote fields are shown only when source and last-trade timestamps are fresh.";
  }
  async function refreshPerformance(options) {
    options = options || {};
    if (!state.items.length) {
      renderPerformance({rows:[],requestedCount:0,capturedAt:new Date().toISOString(),afterClose:afterNseClose()});
      return;
    }
    var request = ++state.performanceRequest;
    var includeNews = options.includeNews === true || (!options.manual && afterNseClose());
    var refreshDaily = options.refreshDaily === true;
    var body = document.getElementById("watchlist-performance-rows");
    if (body && !state.performanceRows.length) body.innerHTML = '<tr><td colspan="9" class="watchlist-empty">Loading Upstox performance data…</td></tr>';
    try {
      var response = await fetch("/api/upstox/watchlist-performance", {
        method: "POST", credentials: "same-origin", cache: "no-store",
        headers: {"Content-Type":"application/json","Accept":"application/json"},
        body: JSON.stringify({items:state.items.map(function (item) { return {symbol:item.symbol,series:item.series,name:item.name}; }),refreshDaily:refreshDaily,includeNews:includeNews})
      });
      var payload = await response.json();
      if (request !== state.performanceRequest) return;
      if (!response.ok && !payload.rows) throw new Error(payload.error || "Watchlist performance request failed.");
      renderPerformance(payload);
      if (payload.afterClose) {
        try { localStorage.setItem("athena-watchlist-eod-review-date", indiaClock().year + "-" + indiaClock().month + "-" + indiaClock().day); } catch (_) {}
      }
    } catch (error) {
      if (request !== state.performanceRequest) return;
      var target = document.getElementById("watchlist-performance-rows");
      if (target) {
        target.innerHTML = "";
        var row = document.createElement("tr"); var cell = document.createElement("td"); cell.colSpan = 9;
        cell.className = "watchlist-empty error"; cell.textContent = "Performance request failed: " + (error.message || "unknown error");
        row.appendChild(cell); target.appendChild(row);
      }
      var message = document.getElementById("watchlist-message");
      if (message) message.textContent = "Watchlist performance unavailable: " + (error.message || "unknown error");
    }
  }

  function setSearchCollapsed(collapsed) {
    if (!searchForm || !searchResults || !searchToggle) return;
    searchForm.hidden = Boolean(collapsed);
    searchResults.hidden = Boolean(collapsed);
    searchToggle.textContent = collapsed ? "＋ Add stock" : "− Close search";
    searchToggle.setAttribute("aria-expanded", collapsed ? "false" : "true");
    searchToggle.title = collapsed ? "Open NSE stock search" : "Collapse NSE stock search";
  }

  function setupSearchControls() {
    searchForm = document.getElementById("watchlist-search-form");
    searchResults = document.getElementById("watchlist-search-results");
    if (!searchForm || !searchResults) return;
    var panel = searchForm.closest(".panel");
    if (!panel) return;

    searchToggle = document.getElementById("watchlist-search-toggle");
    if (!searchToggle) {
      searchToggle = makeButton("＋ Add stock", "watchlist-search-toggle", "Open NSE stock search");
      searchToggle.id = "watchlist-search-toggle";
      panel.insertBefore(searchToggle, searchForm);
    }
    searchToggle.addEventListener("click", function () {
      var collapsed = searchForm.hidden;
      setSearchCollapsed(!collapsed);
      if (!collapsed) searchResults.innerHTML = "";
      if (collapsed && searchInput) searchInput.focus();
    });
    setSearchCollapsed(state.items.length > 0);
  }

  function updateMinuteModeControl() {
    if (!minuteModeButton || !timeframe) return;
    var active = timeframe.value === "1m";
    minuteModeButton.textContent = active ? "1m · Active" : "1m Intraday";
    minuteModeButton.setAttribute("aria-pressed", active ? "true" : "false");
    minuteModeButton.title = active
      ? "Showing one-minute Upstox OHLCV candles"
      : "Switch this stock chart to one-minute Upstox intraday candles";
  }

  function setupMinuteModeControl() {
    if (!timeframe) return;
    minuteModeButton = document.getElementById("watchlist-minute-mode");
    if (!minuteModeButton) {
      minuteModeButton = makeButton("1m Intraday", "watchlist-intraday-shortcut", "Switch this stock chart to one-minute Upstox intraday candles");
      minuteModeButton.id = "watchlist-minute-mode";
      timeframe.insertAdjacentElement("afterend", minuteModeButton);
    }
    minuteModeButton.classList.add("watchlist-intraday-shortcut");
    minuteModeButton.addEventListener("click", function () {
      state.timeframeManuallySelected = true;
      timeframe.value = "1m";
      updateMinuteModeControl();
      var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
      if (item) loadChart(item, true);
    });

    if (isNseCashSessionWindow() && !state.timeframeManuallySelected) {
      timeframe.value = "1m";
    }
    updateMinuteModeControl();
  }

  function ensurePerformanceMarkup() {
    if (document.getElementById("watchlist-performance-rows")) return;
    var searchForm = document.getElementById("watchlist-search-form");
    var searchPanel = searchForm && searchForm.closest(".panel");
    if (!searchPanel) return;
    var wrapper = document.createElement("div");
    wrapper.innerHTML = '<div class="panel" style="margin-bottom:13px">' +
      '<div class="panel-head"><div><h3>Watchlist performance</h3><div class="desc">Live session changes, volume and distance to verified daily support/resistance.</div></div>' +
      '<div class="watchlist-chart-controls"><span class="pill" id="watchlist-performance-asof">Not refreshed</span><button type="button" id="watchlist-performance-refresh">Refresh performance ↻</button></div></div>' +
      '<div class="notice">During market hours, daily change uses the fresh Upstox last price versus the previous close, and “From open” uses the current price versus today&#39;s open. Session volume and its multiple versus the prior 20-session full-day average are provisional until close. If the quote or last-trade timestamp is stale, Athena falls back only to the latest completed daily candle and labels that basis. Support/resistance are historical technical references, not guaranteed floors or ceilings.</div>' +
      '<div class="cards" id="watchlist-performance-kpis"></div>' +
      '<div class="tablewrap" style="margin-top:10px"><table class="lp-table"><thead><tr><th>Stock</th><th>Daily change</th><th>From open</th><th>Volume</th><th>Vol / 20D avg</th><th>To support</th><th>To resistance</th><th>Bias</th><th>Analysis</th></tr></thead>' +
      '<tbody id="watchlist-performance-rows"><tr><td colspan="9" class="watchlist-empty">Save a stock to begin monitoring its performance.</td></tr></tbody></table></div>' +
      '<div id="watchlist-performance-detail" class="watchlist-performance-detail fine" aria-live="polite">Select Analyse on a stock to inspect its technical evidence, levels, indicators and available news context.</div></div>' +
      '<div class="panel" id="watchlist-eod-review" style="margin-bottom:13px"><div class="panel-head"><div><h3>End-of-day review</h3><div class="desc">Why did a saved stock move during the latest completed NSE session?</div></div><span class="pill" id="watchlist-eod-session">Waiting for session close</span></div>' +
      '<div class="notice">Athena compares the completed session&#39;s return, opening gap, intraday close, volume, breakout/trend evidence and relevant headlines. These are possible contributors—not proof of causation.</div>' +
      '<div id="watchlist-eod-content" class="fine">The retrospective review appears after the cash session closes, or when you next open this workspace.</div></div>';
    var anchor = searchPanel;
    var first = wrapper.firstElementChild;
    while (wrapper.firstElementChild) {
      section.insertBefore(wrapper.firstElementChild, anchor);
    }
  }

  function init() {
    section = document.getElementById(SECTION_ID);
    if (!section) return;
    ensureStyles();
    ensurePerformanceMarkup();
    listRoot = document.getElementById("watchlist-items");
    searchInput = document.getElementById("watchlist-search-input");
    searchForm = document.getElementById("watchlist-search-form");
    searchResults = document.getElementById("watchlist-search-results");
    chartRoot = document.getElementById("watchlist-chart");
    chartNote = document.getElementById("watchlist-chart-note");
    chartTitle = document.getElementById("watchlist-chart-title");
    timeframe = document.getElementById("watchlist-timeframe");
    countNode = document.getElementById("watchlist-count");
    state.items = readSaved();
    setupSearchControls();
    setupMinuteModeControl();
    renderList();
    decorateTables();
    var main = document.querySelector("main") || document.body;
    var observer = new MutationObserver(function () { decorateTables(); });
    observer.observe(main, { childList: true, subtree: true });
    var nav = document.querySelector('.nav button[data-tab="watchlist"]');
    if (nav) nav.addEventListener("click", function () {
      if (isNseCashSessionWindow() && !state.timeframeManuallySelected && timeframe.value === "1D") {
        timeframe.value = "1m";
        updateMinuteModeControl();
      }
      renderList();
      if (state.selectedKey) {
        var selected = state.items.find(function (item) { return keyOf(item) === state.selectedKey; });
        if (selected) loadChart(selected, false);
      }
      refreshPerformance({manual:false,refreshDaily:afterNseClose(),includeNews:afterNseClose()});
    });
    // Capture phase prevents a bookmark click inside a stock row from triggering the row's chart-selection handler.
    document.addEventListener("click", function (event) {
      var bookmark = event.target.closest("[data-watchlist-add]");
      if (bookmark) {
        event.preventDefault();
        event.stopPropagation();
        addItem(bookmark.getAttribute("data-symbol"), bookmark.getAttribute("data-series"), bookmark.getAttribute("data-name"));
        updateBookmarks();
        return;
      }
      var searchAdd = event.target.closest("[data-watchlist-search-add]");
      if (searchAdd) {
        var addedFromSearch = addItem(searchAdd.getAttribute("data-symbol"), searchAdd.getAttribute("data-series"), searchAdd.getAttribute("data-name"));
        if (addedFromSearch) setSearchCollapsed(true);
        updateBookmarks();
        return;
      }
    }, true);
    document.getElementById("watchlist-search-form").addEventListener("submit", function (event) {
      event.preventDefault();
      var query = String(searchInput.value || "").trim();
      if (query.length < 2) {
        showMessage("Enter at least two characters of an NSE symbol or company name.", true);
        return;
      }
      searchInstruments(query);
    });
    timeframe.addEventListener("change", function () {
      state.timeframeManuallySelected = true;
      updateMinuteModeControl();
      var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
      if (item) loadChart(item, true);
    });
    document.getElementById("watchlist-chart-refresh").addEventListener("click", function () {
      var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
      if (item) loadChart(item, true);
    });
    var perfRefresh = document.getElementById("watchlist-performance-refresh");
    if (perfRefresh) perfRefresh.addEventListener("click", function () { refreshPerformance({manual:true,refreshDaily:afterNseClose(),includeNews:afterNseClose()}); });
    var perfRows = document.getElementById("watchlist-performance-rows");
    if (perfRows) perfRows.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-performance-symbol]");
      if (!btn) return;
      var item = state.performanceRows.find(function (row) { return row.symbol === btn.getAttribute("data-performance-symbol"); });
      renderPerformanceDetails(item);
    });
    document.addEventListener("athena-chart-ready", function () {
      var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
      if (section.classList.contains("active") && item) loadChart(item, true);
    });
    window.setInterval(function () {
      if (document.visibilityState !== "visible" || !section.classList.contains("active")) return;
      if (isNseCashSessionWindow()) {
        if (!state.timeframeManuallySelected && timeframe.value === "1D") {
          timeframe.value = "1m";
          updateMinuteModeControl();
        }
        if (timeframe.value !== "1D") {
          var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
          if (item) loadChart(item, true);
        }
        refreshPerformance({manual:false});
        return;
      }
      var clock = indiaClock();
      var localDate = clock.year + "-" + clock.month + "-" + clock.day;
      var lastReviewed = "";
      try { lastReviewed = localStorage.getItem("athena-watchlist-eod-review-date") || ""; } catch (_) {}
      if (state.items.length && lastReviewed !== localDate) refreshPerformance({manual:false,refreshDaily:true,includeNews:true});
    }, 60_000);
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible" && section.classList.contains("active")) {
        var clock = indiaClock();
        var localDate = clock.year + "-" + clock.month + "-" + clock.day;
        var lastReviewed = ""; try { lastReviewed = localStorage.getItem("athena-watchlist-eod-review-date") || ""; } catch (_) {}
        if (isNseCashSessionWindow()) {
          if (!state.timeframeManuallySelected && timeframe.value === "1D") {
            timeframe.value = "1m";
            updateMinuteModeControl();
          }
          var selected = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
          if (selected && timeframe.value !== "1D") loadChart(selected, true);
          refreshPerformance({manual:false});
        } else if (state.items.length && lastReviewed !== localDate) refreshPerformance({manual:false,refreshDaily:true,includeNews:true});
      }
    });
    updateBookmarks();
    if (state.items.length) {
      selectItem(state.items[0]);
      if (section.classList.contains("active")) refreshPerformance({manual:false,refreshDaily:afterNseClose(),includeNews:afterNseClose()});
    } else {
      renderPerformance({rows:[],requestedCount:0,capturedAt:new Date().toISOString(),afterClose:afterNseClose()});
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
})();
