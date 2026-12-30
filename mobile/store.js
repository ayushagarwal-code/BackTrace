"use strict";

/* BackTrace Mobile v1.0.5 — safe localStorage state persistence (PIN is never stored). */

(function () {
  var KEYS = {
    settings: "backtrace-mobile-settings-v1",
    offlineIndex: "backtrace-mobile-index-v1",
    history: "backtrace-mobile-history-v1",
  };

  var DEFAULT_SETTINGS = {
    pcUrl: "",
    deviceName: "BackTrace Android",
    visualWeight: 0.65,
    maxResults: 12,
    minConfidence: 18,
    pairedLabel: "",
    pairedActive: false,
  };

  function safeRead(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      if (!raw) return fallback;
      var parsed = JSON.parse(raw);
      return parsed === null || parsed === undefined ? fallback : parsed;
    } catch (_err) {
      return fallback;
    }
  }

  function safeWrite(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (_err) {
      return false;
    }
  }

  function sanitizeSettings(raw) {
    var out = Object.assign({}, DEFAULT_SETTINGS);
    if (!raw || typeof raw !== "object") return out;
    if (typeof raw.pcUrl === "string") {
      out.pcUrl = raw.pcUrl.trim().slice(0, 240);
    }
    if (typeof raw.deviceName === "string" && raw.deviceName.trim()) {
      out.deviceName = raw.deviceName.trim().slice(0, 80);
    }
    if (typeof raw.visualWeight === "number" && Number.isFinite(raw.visualWeight)) {
      out.visualWeight = Math.max(0, Math.min(1, raw.visualWeight));
    }
    if (typeof raw.maxResults === "number" && Number.isFinite(raw.maxResults)) {
      out.maxResults = Math.max(3, Math.min(40, Math.round(raw.maxResults)));
    }
    if (typeof raw.minConfidence === "number" && Number.isFinite(raw.minConfidence)) {
      out.minConfidence = Math.max(0, Math.min(85, Math.round(raw.minConfidence)));
    }
    if (typeof raw.pairedLabel === "string") {
      out.pairedLabel = raw.pairedLabel.slice(0, 120);
    }
    out.pairedActive = Boolean(raw.pairedActive && out.pcUrl);
    /* Explicitly never persist any PIN field even if passed accidentally. */
    delete out.pin;
    delete out.pairingPin;
    return out;
  }

  function loadSettings() {
    return sanitizeSettings(safeRead(KEYS.settings, DEFAULT_SETTINGS));
  }

  function saveSettings(next) {
    var clean = sanitizeSettings(next);
    safeWrite(KEYS.settings, clean);
    return clean;
  }

  function loadOfflineIndex() {
    var parsed = safeRead(KEYS.offlineIndex, null);
    if (!parsed || typeof parsed !== "object" || !Array.isArray(parsed.entries)) {
      return null;
    }
    return parsed;
  }

  function saveOfflineIndex(indexObj) {
    if (!indexObj || !Array.isArray(indexObj.entries)) return false;
    return safeWrite(KEYS.offlineIndex, indexObj);
  }

  function clearOfflineIndex() {
    try {
      window.localStorage.removeItem(KEYS.offlineIndex);
      return true;
    } catch (_err) {
      return false;
    }
  }

  function loadHistory() {
    var list = safeRead(KEYS.history, null);
    return Array.isArray(list) ? list.slice(0, 80) : null;
  }

  function saveHistory(list) {
    if (!Array.isArray(list)) return false;
    return safeWrite(KEYS.history, list.slice(0, 80));
  }

  function resetAll() {
    try {
      window.localStorage.removeItem(KEYS.settings);
      window.localStorage.removeItem(KEYS.offlineIndex);
      window.localStorage.removeItem(KEYS.history);
      return true;
    } catch (_err) {
      return false;
    }
  }

  window.BackTraceStore = {
    DEFAULT_SETTINGS: DEFAULT_SETTINGS,
    loadSettings: loadSettings,
    saveSettings: saveSettings,
    loadOfflineIndex: loadOfflineIndex,
    saveOfflineIndex: saveOfflineIndex,
    clearOfflineIndex: clearOfflineIndex,
    loadHistory: loadHistory,
    saveHistory: saveHistory,
    resetAll: resetAll,
  };
})();
