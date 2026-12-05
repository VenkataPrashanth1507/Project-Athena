/* Neon-backed Watchlist bootstrap.
 * The database is authoritative after a successful load. localStorage is kept
 * only as a recoverable browser cache and as the one-time legacy import source.
 */
(function () {
  "use strict";

  var KEY = "athena-watchlist-v1";
  var BACKUP_KEY = "athena-watchlist-v1-pre-neon-backup";
  var nativeSetItem = Storage.prototype.setItem;
  var syncQueue = Promise.resolve();
  var state = { ready: false, error: null, syncedAt: null };

  function readLocalItems() {
    try {
      var parsed = JSON.parse(window.localStorage.getItem(KEY) || "[]");
      return Array.isArray(parsed) ? parsed.slice(0, 100) : [];
    } catch (_) {
      return [];
    }
  }

  function request(path, options) {
    return fetch(path, Object.assign({
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" }
    }, options || {})).then(async function (response) {
      var payload;
      try { payload = await response.json(); } catch (_) { payload = {}; }
      if (!response.ok) {
        throw new Error(payload.error || ("Watchlist database request failed (HTTP " + response.status + ")."));
      }
      return payload;
    });
  }

  function showDatabaseMessage(message, isError) {
    var node = document.getElementById("watchlist-alert");
    if (!node) return;
    if (!isError) {
      node.hidden = true;
      node.textContent = "";
      return;
    }
    node.textContent = String(message || "Watchlist database connection needs attention.");
    node.hidden = false;
  }

  function installWriteThrough() {
    Storage.prototype.setItem = function (key, value) {
      nativeSetItem.call(this, key, value);
      if (this !== window.localStorage || key !== KEY || !state.ready) return;
      var snapshot;
      try {
        snapshot = JSON.parse(String(value));
        if (!Array.isArray(snapshot)) return;
      } catch (_) {
        return;
      }

      syncQueue = syncQueue.catch(function () {}).then(function () {
        return request("/api/watchlist", {
          method: "PUT",
          keepalive: true,
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ items: snapshot })
        });
      }).then(function (payload) {
        state.syncedAt = new Date().toISOString();
        if (payload && Array.isArray(payload.items)) {
          nativeSetItem.call(window.localStorage, KEY, JSON.stringify(payload.items));
        }
      }).catch(function (error) {
        state.error = error.message || "Watchlist could not be synced to Neon.";
        showDatabaseMessage("Watchlist change is only in this browser for now: " + state.error, true);
      });
    };
  }

  async function initialize() {
    var legacy = readLocalItems();
    if (legacy.length) {
      try {
        nativeSetItem.call(window.localStorage, BACKUP_KEY, JSON.stringify(legacy));
      } catch (_) {
        // The server-side import below is still attempted.
      }
      var imported = await request("/api/watchlist/import", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ items: legacy })
      });
      var importedKeys = new Set((imported.items || []).map(function (item) {
        return String(item.symbol || "").toUpperCase() + "|" + String(item.series || "EQ").toUpperCase();
      }));
      var missingLegacy = legacy.filter(function (item) {
        return !importedKeys.has(String(item.symbol || "").toUpperCase() + "|" + String(item.series || "EQ").toUpperCase());
      });
      if (missingLegacy.length) {
        throw new Error("Some existing browser Watchlist items could not be migrated because the database Watchlist reached its 100-stock limit. The original browser copy has been preserved.");
      }
    }

    var current = await request("/api/watchlist", { method: "GET" });
    if (!Array.isArray(current.items)) {
      throw new Error("The Watchlist database returned an unexpected response.");
    }

    nativeSetItem.call(window.localStorage, KEY, JSON.stringify(current.items));
    state.ready = true;
    installWriteThrough();

    try {
      var review = await request("/api/watchlist/eod-review/latest", { method: "GET" });
      window.__ATHENA_WATCHLIST_EOD = review.review || null;
    } catch (_) {
      window.__ATHENA_WATCHLIST_EOD = null;
    }

    window.__ATHENA_WATCHLIST_DB = state;
    if (legacy.length) {
      showDatabaseMessage("Watchlist imported and verified in Neon. Future changes are saved to your account database.");
    } else {
      showDatabaseMessage("Watchlist connected to Neon PostgreSQL.");
    }
  }

  function loadDashboardScript() {
    var script = document.createElement("script");
    script.src = "/watchlist.js?v=neon-persistence-1";
    script.onload = function () {
      if (!state.ready) {
        showDatabaseMessage("Neon is not connected. Existing browser Watchlist data has been preserved; changes may not persist across devices.", true);
      }
      if (window.__ATHENA_WATCHLIST_EOD && typeof window.AthenaRenderPersistedEod === "function") {
        window.AthenaRenderPersistedEod(window.__ATHENA_WATCHLIST_EOD);
      }
    };
    script.onerror = function () {
      showDatabaseMessage("Watchlist interface failed to load. Refresh the page to retry.", true);
    };
    document.head.appendChild(script);
  }

  initialize().catch(function (error) {
    state.error = error.message || "Neon database is unavailable.";
    window.__ATHENA_WATCHLIST_DB = state;
  }).finally(loadDashboardScript);
})();
