(function () {
  "use strict";
  var KEY = "athena-watchlist-v1";
  var SECTION_ID = "watchlist";
  var SERIES = new Set(["EQ", "BE", "BZ", "SM", "ST", "SZ"]);
  var state = { items: [], selectedKey: "", searchRequest: 0, chartRequest: 0 };
  var section, listRoot, searchInput, searchResults, chartRoot, chartNote, chartTitle, timeframe, countNode;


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
      @media(max-width:520px){.watchlist-search-form{align-items:stretch}.watchlist-search-form button{width:100%}#watchlist-chart{height:440px;min-height:340px}.watchlist-chart-controls{width:100%}.watchlist-chart-controls select{flex:1}}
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
    var node = document.getElementById("watchlist-message");
    if (!node) return;
    node.textContent = String(message || "");
    node.classList.toggle("error", Boolean(isError));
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
    chartTitle.textContent = item.symbol + " · " + (tf === "1D" ? "Daily candles" : tf + " intraday candles");
    chartNote.textContent = "Source: " + payload.source + " · Latest candle: " + payload.sourceTimestamp +
      " · Received: " + (payload.capturedAt || "timestamp unavailable") +
      (payload.cached ? " · Cache age " + (payload.cacheAgeSeconds ?? "—") + " seconds." : ". ") +
      (payload.limitations || []).join(" ") +
      (tf === "1D" ? "" : " AI technical analysis is currently available on daily candles only; intraday signal rules require separate validation.");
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
  function init() {
    section = document.getElementById(SECTION_ID);
    if (!section) return;
    ensureStyles();
    listRoot = document.getElementById("watchlist-items");
    searchInput = document.getElementById("watchlist-search-input");
    searchResults = document.getElementById("watchlist-search-results");
    chartRoot = document.getElementById("watchlist-chart");
    chartNote = document.getElementById("watchlist-chart-note");
    chartTitle = document.getElementById("watchlist-chart-title");
    timeframe = document.getElementById("watchlist-timeframe");
    countNode = document.getElementById("watchlist-count");
    state.items = readSaved();
    renderList();
    decorateTables();
    var main = document.querySelector("main") || document.body;
    var observer = new MutationObserver(function () { decorateTables(); });
    observer.observe(main, { childList: true, subtree: true });
    var nav = document.querySelector('.nav button[data-tab="watchlist"]');
    if (nav) nav.addEventListener("click", function () {
      renderList();
      if (state.selectedKey) {
        var selected = state.items.find(function (item) { return keyOf(item) === state.selectedKey; });
        if (selected) loadChart(selected, false);
      }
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
        addItem(searchAdd.getAttribute("data-symbol"), searchAdd.getAttribute("data-series"), searchAdd.getAttribute("data-name"));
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
      var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
      if (item) loadChart(item, true);
    });
    document.getElementById("watchlist-chart-refresh").addEventListener("click", function () {
      var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
      if (item) loadChart(item, true);
    });
    document.addEventListener("athena-chart-ready", function () {
      var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
      if (section.classList.contains("active") && item) loadChart(item, true);
    });
    window.setInterval(function () {
      if (document.visibilityState !== "visible" || !section.classList.contains("active") ||
          timeframe.value === "1D" || !isNseCashSessionWindow()) return;
      var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
      if (item) loadChart(item, true);
    }, 60_000);
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible" && section.classList.contains("active") &&
          timeframe.value !== "1D" && isNseCashSessionWindow()) {
        var item = state.items.find(function (row) { return keyOf(row) === state.selectedKey; });
        if (item) loadChart(item, true);
      }
    });
    updateBookmarks();
    if (state.items.length) selectItem(state.items[0]);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
})();
