"use strict";

/* BackTrace Mobile v1.0.3 — Pure DOM UI controller (strict CSP, zero raw HTML injection). */

(function () {
  var SVG_NS = "http://www.w3.org/2000/svg";
  var engine = window.BackTraceEngine;
  var demo = window.BackTraceDemo;
  var store = window.BackTraceStore;

  var persistedHistory = store.loadHistory();
  var state = {
    activeTab: "home",
    settings: store.loadSettings(),
    offlineIndex: store.loadOfflineIndex(),
    history: persistedHistory || [],
    liveBootstrap: null,
    liveCsrf: "",
    searchQuery: "",
    searchFilter: "all",
    searchResults: null,
    searchBusy: false,
    activityFilter: "all",
    scanFileName: "",
    scanDataUrl: "",
    scanFingerprint: null,
    scanText: "",
    scanResult: null,
    scanBusy: false,
    scanShareBanner: "",
    scanShareTone: "",
    pairBusy: false,
    pairStatusMsg: "",
    pairStatusTone: "",
    handledShareIds: new Set(),
    detailMatch: null,
  };

  /* --- Safe DOM Helpers --- */

  function el(tag, attrs) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var val = attrs[key];
        if (val === null || val === undefined || val === false) return;
        if (key === "className") node.className = String(val);
        else if (key === "text") node.textContent = String(val);
        else if (key === "value") node.value = String(val);
        else if (key === "checked" || key === "disabled" || key === "hidden") node[key] = Boolean(val);
        else node.setAttribute(key, String(val));
      });
    }
    for (var i = 2; i < arguments.length; i++) {
      var child = arguments[i];
      if (child === null || child === undefined || child === false) continue;
      if (Array.isArray(child)) {
        child.forEach(function (c) {
          if (c !== null && c !== undefined && c !== false) {
            node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
          }
        });
      } else {
        node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
      }
    }
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function icon(name, size) {
    var s = size || 16;
    var svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", String(s));
    svg.setAttribute("height", String(s));
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.5");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");

    function add(tag, attrs) {
      var n = document.createElementNS(SVG_NS, tag);
      Object.keys(attrs).forEach(function (k) { n.setAttribute(k, String(attrs[k])); });
      svg.appendChild(n);
    }

    switch (name) {
      case "search":
        add("circle", { cx: "11", cy: "11", r: "7" });
        add("path", { d: "m20 20-3.5-3.5" });
        break;
      case "scan":
        add("path", { d: "M4 7V5a2 2 0 0 1 2-2h2" });
        add("path", { d: "M16 3h2a2 2 0 0 1 2 2v2" });
        add("path", { d: "M20 17v2a2 2 0 0 1-2 2h-2" });
        add("path", { d: "M8 21H6a2 2 0 0 1-2-2v-2" });
        add("path", { d: "M7 12h10" });
        break;
      case "upload":
        add("path", { d: "M12 16V4" });
        add("path", { d: "m7 9 5-5 5 5" });
        add("path", { d: "M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" });
        break;
      case "download":
        add("path", { d: "M12 3v12" });
        add("path", { d: "m7 10 5 5 5-5" });
        add("path", { d: "M4 19h16" });
        break;
      case "share":
        add("circle", { cx: "18", cy: "5", r: "3" });
        add("circle", { cx: "6", cy: "12", r: "3" });
        add("circle", { cx: "18", cy: "19", r: "3" });
        add("path", { d: "m8.6 13.5 6.8 4" });
        add("path", { d: "m15.4 6.5-6.8 4" });
        break;
      case "file":
        add("path", { d: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z" });
        add("path", { d: "M14 3v5h5" });
        break;
      case "image":
        add("rect", { x: "3", y: "4", width: "18", height: "16", rx: "2" });
        add("circle", { cx: "9", cy: "10", r: "1.8" });
        add("path", { d: "m21 16-5-5-6 6-2-2-5 5" });
        break;
      case "video":
        add("rect", { x: "2.5", y: "5", width: "14", height: "14", rx: "2" });
        add("path", { d: "m16.5 10 5-3v10l-5-3Z" });
        break;
      case "link":
        add("path", { d: "M10 13a5 5 0 0 0 7.07 0l2.83-2.83a5 5 0 0 0-7.07-7.07L11 4.93" });
        add("path", { d: "M14 11a5 5 0 0 0-7.07 0L4.1 13.83a5 5 0 0 0 7.07 7.07L13 19.07" });
        break;
      case "shield":
        add("path", { d: "M12 3 4 7v5c0 5 3.4 8.7 8 10 4.6-1.3 8-5 8-10V7l-8-4Z" });
        add("path", { d: "m9 12 2 2 4-4" });
        break;
      case "spark":
        add("path", { d: "m12 3 2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2Z" });
        break;
      case "trash":
        add("path", { d: "M4 7h16" });
        add("path", { d: "M9 7V4h6v3" });
        add("path", { d: "M6 7l1 13h10l1-13" });
        break;
      case "sun":
        add("circle", { cx: "12", cy: "12", r: "4" });
        add("path", { d: "M12 2v2" });
        add("path", { d: "M12 20v2" });
        add("path", { d: "M2 12h2" });
        add("path", { d: "M20 12h2" });
        break;
      case "moon":
        add("path", { d: "M21 12.79A9 9 0 1 1 11.21 3a7 7 0 0 0 9.79 9.79Z" });
        break;
      default:
        add("circle", { cx: "12", cy: "12", r: "8" });
        break;
    }
    return svg;
  }

  function showToast(msg, tone) {
    var region = document.getElementById("toast-region");
    if (!region) return;
    var node = el("div", {
      className: "toast" + (tone ? " toast-" + tone : ""),
      text: msg,
    });
    region.appendChild(node);
    window.setTimeout(function () {
      if (node.parentNode) node.parentNode.removeChild(node);
    }, 3200);
  }

  function formatRelativeTime(isoStr) {
    if (!isoStr) return "";
    var dt = Date.parse(isoStr);
    if (Number.isNaN(dt)) return String(isoStr).slice(0, 10);
    var mins = Math.max(0, Math.round((Date.now() - dt) / 60000));
    if (mins < 1) return "Just now";
    if (mins < 60) return mins + "m ago";
    var hrs = Math.round(mins / 60);
    if (hrs < 24) return hrs + "h ago";
    var days = Math.round(hrs / 24);
    if (days > 30) return String(isoStr).slice(0, 10);
    return days + "d ago";
  }

  function triggerDownload(filename, content, mimeType) {
    var blob = new Blob([content], { type: mimeType });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function normalizeBaseUrl(raw) {
    var val = String(raw || "").trim().replace(/\/+$/, "");
    if (!val) return "";
    if (!/^https?:\/\//i.test(val)) {
      val = "http://" + val;
    }
    try {
      var u = new URL(val);
      if (u.protocol !== "http:" && u.protocol !== "https:") return "";
      return u.origin + u.pathname.replace(/\/+$/, "");
    } catch (_err) {
      return "";
    }
  }

  function isNativeCapacitor() {
    return Boolean(
      window.Capacitor &&
      typeof window.Capacitor.isNativePlatform === "function" &&
      window.Capacitor.isNativePlatform()
    );
  }

  function getSharePlugin() {
    if (window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.BackTraceShare) {
      return window.Capacitor.Plugins.BackTraceShare;
    }
    return null;
  }

  /* --- Library Mode Helpers --- */

  function isLiveConnected() {
    return Boolean(state.liveBootstrap && state.settings.pcUrl && state.settings.pairedActive);
  }

  function getActiveModeInfo() {
    if (isLiveConnected()) {
      var t = state.liveBootstrap.totals || {};
      return {
        kind: "live",
        pill: "Live PC",
        title: "Paired PC Connected",
        sub: state.settings.pcUrl,
        entryCount: Number(t.entry_count || 0),
        visualCount: Number(t.visual_count || 0),
        fileCount: Number(t.file_count || 0),
        folderCount: Number(t.folder_count || 1),
        byType: t.by_type || {},
        modeLabel: "Paired PC (" + state.settings.pcUrl + ")",
      };
    }
    if (state.offlineIndex && Array.isArray(state.offlineIndex.entries)) {
      return {
        kind: "index",
        pill: "Index",
        title: "Offline Index JSON",
        sub: state.offlineIndex.entry_count + " items · " + (state.offlineIndex.text_coverage === "indexed_text" ? "indexed text" : "excerpts only") + " · exported " + String(state.offlineIndex.generated_at || "").slice(0, 10),
        entryCount: state.offlineIndex.entry_count,
        visualCount: state.offlineIndex.visual_count,
        fileCount: state.offlineIndex.file_count,
        folderCount: 1,
        byType: {},
        modeLabel: "Offline Index JSON",
      };
    }
    return {
      kind: "demo",
      pill: "Demo",
      title: "Offline Demo Library",
      sub: "Built-in study pack · ready without Wi-Fi",
      entryCount: demo.totals.entry_count,
      visualCount: demo.totals.visual_count,
      fileCount: demo.totals.file_count,
      folderCount: demo.totals.folder_count,
      byType: demo.totals.by_type || {},
      modeLabel: "Offline Demo Library",
    };
  }

  function getOfflineEntries() {
    if (state.offlineIndex && Array.isArray(state.offlineIndex.entries)) {
      return state.offlineIndex.entries;
    }
    return demo.entries;
  }

  function getFeaturedMatches() {
    if (isLiveConnected() && state.liveBootstrap.latest_search && Array.isArray(state.liveBootstrap.latest_search.matches) && state.liveBootstrap.latest_search.matches.length) {
      return state.liveBootstrap.latest_search.matches.map(function (m) {
        var copy = Object.assign({}, m);
        if (m.thumb_url && state.settings.pcUrl && m.thumb_url.charAt(0) === "/") {
          copy.thumb_data_url = state.settings.pcUrl + m.thumb_url;
        }
        if (m.download_url && state.settings.pcUrl && m.download_url.charAt(0) === "/") {
          copy.download_url = state.settings.pcUrl + m.download_url;
        }
        copy.confidence_int = Math.round(Number(m.confidence || 0));
        return copy;
      });
    }
    if (isLiveConnected()) return [];
    var modeKey = offlineModeKey();
    var recent = state.history.find(function (item) { return item.mode_key === modeKey; });
    if (recent && Array.isArray(recent.matches)) return recent.matches;
    if (state.offlineIndex) return [];
    return engine.findSources(demo.entries, { queryFp: demo.probe_screenshot }).matches;
  }

  function offlineModeKey() {
    return state.offlineIndex ? "index:" + String(state.offlineIndex.generated_at || "legacy") : "demo";
  }

  function syncHeaderAndBadges() {
    var info = getActiveModeInfo();
    var pill = document.getElementById("header-mode-pill");
    if (pill) {
      pill.textContent = info.pill;
      pill.className = "mode-pill" + (info.kind === "live" ? " is-live" : info.kind === "index" ? " is-index" : "");
    }
    var badge = document.getElementById("badge-activity");
    if (badge) {
      var count = state.history.length;
      badge.textContent = count > 99 ? "99+" : String(count);
      badge.hidden = count === 0;
    }
  }

  /* --- Shared Card Builders --- */

  function tierBadgeClass(tier) {
    if (tier === "exact") return "badge badge-exact";
    if (tier === "visual") return "badge badge-visual";
    return "badge badge-partial";
  }

  function fileTypeTag(fileType) {
    var ft = String(fileType || "text").toLowerCase();
    var label = ft === "pptx" ? "SLIDES" : ft.toUpperCase();
    return el("span", { className: "type-tag is-" + ft, text: label });
  }

  function renderHighlightedSnippet(snippet, parts) {
    var p = el("p", { className: "match-snippet" });
    if (Array.isArray(parts) && parts.length) {
      parts.forEach(function (part) {
        if (part.match) {
          p.appendChild(el("mark", { className: "hl", text: part.text }));
        } else {
          p.appendChild(document.createTextNode(part.text));
        }
      });
      return p;
    }
    p.textContent = String(snippet || "");
    return p;
  }

  function buildMatchCard(match) {
    var confInt = Math.round(Number(match.confidence_int !== undefined ? match.confidence_int : match.confidence || 0));
    var tier = match.tier || (confInt >= 88 ? "exact" : confInt >= 62 ? "visual" : "partial");
    var thumbWrap = el("div", { className: "match-thumb-wrap" });
    if (match.thumb_data_url) {
      thumbWrap.appendChild(el("img", {
        className: "match-thumb",
        src: match.thumb_data_url,
        alt: match.file_name + " preview",
        loading: "lazy",
      }));
    } else if (match.file_type === "image") {
      thumbWrap.appendChild(icon("image", 20));
    } else if (match.file_type === "video") {
      thumbWrap.appendChild(icon("video", 20));
    } else {
      thumbWrap.appendChild(icon("file", 20));
    }

    var progress = el("progress", {
      className: "match-meter tier-" + tier,
      max: "100",
      value: String(Math.max(0, Math.min(100, confInt))),
      "aria-label": confInt + "% similarity score",
    });

    var card = el("button", { type: "button", className: "match-card" },
      el("div", { className: "match-card-head" },
        el("p", { className: "match-file", text: match.file_name || "Unknown source" }),
        fileTypeTag(match.file_type)
      ),
      el("div", { className: "match-top" },
        thumbWrap,
        el("div", { className: "match-info" },
          el("div", { className: "match-locator-row" },
            el("span", { className: "match-locator", text: "\u2192 " + (match.locator || "Match") })
          ),
          el("span", { className: tierBadgeClass(tier), text: match.badge || (confInt + "% Match") }),
          match.match_reason ? el("p", { className: "match-reason", text: match.match_reason }) : null
        )
      ),
      match.snippet ? renderHighlightedSnippet(match.snippet, match.snippet_parts) : null,
      el("div", { className: "match-footer" },
        progress,
        el("span", { className: "match-pct", text: confInt + "%" })
      )
    );
    card.addEventListener("click", function () {
      openDetailModal(match);
    });
    return card;
  }

  /* --- Navigation --- */

  function switchTab(tabName) {
    var allowed = ["home", "search", "scan", "activity", "settings"];
    var next = allowed.indexOf(tabName) !== -1 ? tabName : "home";
    state.activeTab = next;

    allowed.forEach(function (name) {
      var panel = document.getElementById("panel-" + name);
      if (panel) panel.hidden = name !== next;
    });
    var buttons = document.querySelectorAll(".nav-tab");
    buttons.forEach(function (btn) {
      var active = btn.getAttribute("data-tab") === next;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    if (next === "home") renderHome();
    else if (next === "search") renderSearch();
    else if (next === "scan") renderScan();
    else if (next === "activity") renderActivity();
    else if (next === "settings") renderSettings();

    window.scrollTo({ top: 0, behavior: "auto" });
  }

  /* --- TAB 1: HOME --- */

  function renderHome() {
    var root = document.getElementById("home-root");
    if (!root) return;
    clearNode(root);
    syncHeaderAndBadges();

    var info = getActiveModeInfo();
    var pdfEntries = info.byType.pdf ? info.byType.pdf.entries : 14;
    var slideEntries = info.byType.pptx ? info.byType.pptx.entries : 8;
    var kpiFoot = info.kind === "demo"
      ? pdfEntries + " PDF \u2022 " + slideEntries + " slides \u2022 " + info.fileCount + " files"
      : info.fileCount + " indexed files \u2022 " + info.folderCount + " source";

    var connBadge = el("span", {
      className: info.kind === "live" ? "badge badge-exact" : info.kind === "index" ? "badge badge-partial" : "badge badge-accent",
      text: info.kind === "live" ? "Paired" : info.kind === "index" ? "Imported" : "Ready Offline",
    });

    var connCard = el("div", { className: "conn-card" },
      el("div", { className: "conn-top" },
        el("div", null,
          el("div", { className: "conn-title-row" },
            el("span", { className: "status-dot" + (info.kind === "live" ? " is-live" : info.kind === "index" ? " is-index" : "") }),
            el("h2", { className: "conn-name", text: info.title })
          ),
          el("p", { className: "conn-meta text-wrap", text: info.sub })
        ),
        connBadge
      ),
      el("div", { className: "btn-row" },
        el("button", { type: "button", className: "btn btn-primary btn-flex", id: "home-btn-scan" },
          icon("scan", 16),
          el("span", { text: "Scan Screenshot" })
        ),
        el("button", { type: "button", className: "btn btn-secondary btn-flex", id: "home-btn-search" },
          icon("search", 16),
          el("span", { text: "Search Text" })
        )
      )
    );

    var kpiGrid = el("div", { className: "kpi-grid" },
      el("div", { className: "kpi-card" },
        el("span", { className: "kpi-label", text: "Searchable Items" }),
        el("span", { className: "kpi-val", text: String(info.entryCount) }),
        el("span", { className: "kpi-foot", text: kpiFoot })
      ),
      el("div", { className: "kpi-card" },
        el("span", { className: "kpi-label", text: "Visual Fingerprints" }),
        el("span", { className: "kpi-val", text: String(info.visualCount) }),
        el("span", { className: "kpi-foot", text: "64-bit dHash + 4\u00d74 tiles" })
      )
    );

    var miniStrip = el("div", { className: "kpi-mini-strip" },
      el("div", { className: "kpi-mini" },
        el("span", { className: "kpi-mini-label", text: "Indexed Files" }),
        el("span", { className: "kpi-mini-val", text: String(info.fileCount) })
      ),
      el("div", { className: "kpi-mini" },
        el("span", { className: "kpi-mini-label", text: "Saved Scans" }),
        el("span", { className: "kpi-mini-val", text: String(state.history.length) })
      )
    );

    var featured = getFeaturedMatches();
    var matchesCard = el("div", { className: "card stack-md" },
      el("div", { className: "section-head" },
        el("div", null,
          el("h2", { className: "section-title", text: "Ranked Match Cards" }),
          el("p", { className: "card-sub", text: getActiveModeInfo().title + " · results for current library" })
        ),
        el("span", { className: "badge badge-exact", text: featured.length + " ranked" })
      )
    );

    if (featured.length) {
      featured.slice(0, 3).forEach(function (m) {
        matchesCard.appendChild(buildMatchCard(m));
      });
    } else {
      matchesCard.appendChild(el("div", { className: "empty-state" },
        el("p", { className: "empty-title", text: "No matches yet" }),
        el("p", { className: "body-muted", text: "Tap Scan Screenshot or try the demo probe." })
      ));
    }

    var tryCard = el("div", { className: "card stack-sm" },
      el("div", { className: "section-head" },
        el("h2", { className: "section-title", text: "Quick Demo Probes" }),
        el("span", { className: "section-meta", text: "1-tap test" })
      ),
      el("div", { className: "chip-row" },
        el("button", { type: "button", className: "chip is-active", id: "home-demo-shot" },
          icon("spark", 14),
          el("span", { text: "Cropped Handshake Screenshot" })
        ),
        el("button", { type: "button", className: "chip", id: "home-demo-tcp" },
          el("span", { text: "TCP three-way handshake" })
        ),
        el("button", { type: "button", className: "chip", id: "home-demo-win" },
          el("span", { text: "Sliding window congestion" })
        )
      )
    );

    root.appendChild(connCard);
    if (info.kind === "demo") {
      var setupBtn = el("button", { type: "button", className: "btn btn-primary btn-flex", text: "Use my own files" });
      setupBtn.addEventListener("click", function () { switchTab("settings"); });
      root.appendChild(el("div", { className: "card stack-sm" },
        el("h2", { className: "card-title", text: "Start with your own library" }),
        el("p", { className: "body-muted", text: "You're exploring fictional study files. To find your own screenshots, pair with BackTrace on your PC or import an offline index from its My Devices tab." }),
        setupBtn
      ));
    }
    root.appendChild(kpiGrid);
    root.appendChild(miniStrip);
    root.appendChild(matchesCard);
    root.appendChild(tryCard);

    document.getElementById("home-btn-scan").addEventListener("click", function () { switchTab("scan"); });
    document.getElementById("home-btn-search").addEventListener("click", function () { switchTab("search"); });
    document.getElementById("home-demo-shot").addEventListener("click", function () {
      runDemoProbe("demo-screenshot");
      switchTab("scan");
    });
    document.getElementById("home-demo-tcp").addEventListener("click", function () {
      runDemoProbe("demo-tcp");
      switchTab("scan");
    });
    document.getElementById("home-demo-win").addEventListener("click", function () {
      runDemoProbe("demo-window");
      switchTab("scan");
    });
  }

  /* --- TAB 2: SEARCH --- */

  var searchDebounce = null;

  function executeSearch() {
    var q = state.searchQuery.trim();
    var ft = state.searchFilter;
    if (isLiveConnected() && q) {
      state.searchBusy = true;
      renderSearchResults();
      var params = new URLSearchParams();
      params.set("q", q);
      if (ft && ft !== "all") params.set("file_type", ft);
      fetch(state.settings.pcUrl + "/api/search?" + params.toString(), {
        method: "GET",
        credentials: "include",
      })
        .then(function (resp) {
          if (!resp.ok) throw new Error("PC returned HTTP " + resp.status);
          return resp.json();
        })
        .then(function (data) {
          state.searchBusy = false;
          state.searchResults = {
            total_scanned: data.total_scanned || 0,
            matches: (data.matches || []).map(function (m) {
              var copy = Object.assign({}, m);
              if (m.thumb_url && m.thumb_url.charAt(0) === "/") {
                copy.thumb_data_url = state.settings.pcUrl + m.thumb_url;
              }
              if (m.download_url && m.download_url.charAt(0) === "/") {
                copy.download_url = state.settings.pcUrl + m.download_url;
              }
              copy.confidence_int = Math.round(Number(m.confidence || 0));
              return copy;
            }),
          };
          renderSearchResults();
        })
        .catch(function (err) {
          state.searchBusy = false;
          state.searchResults = engine.findSources(getOfflineEntries(), {
            queryText: q,
            fileType: ft,
            visualWeight: state.settings.visualWeight,
            maxResults: 20,
            minConfidence: 12,
          });
          showToast("Live search failed (" + err.message + "). Showing offline results.", "err");
          renderSearchResults();
        });
      return;
    }

    if (!q) {
      var pool = getOfflineEntries();
      var filtered = ft && ft !== "all"
        ? pool.filter(function (e) { return String(e.file_type || "").toLowerCase() === ft; })
        : pool;
      state.searchResults = {
        total_scanned: pool.length,
        isBrowse: true,
        entries: filtered.slice(0, 20),
      };
    } else {
      state.searchResults = engine.findSources(getOfflineEntries(), {
        queryText: q,
        fileType: ft,
        visualWeight: state.settings.visualWeight,
        maxResults: 20,
        minConfidence: 12,
      });
    }
    renderSearchResults();
  }

  function renderSearchResults() {
    var container = document.getElementById("search-results-area");
    if (!container) return;
    clearNode(container);

    if (state.searchBusy) {
      container.appendChild(el("div", { className: "card empty-state" },
        el("p", { className: "empty-title", text: "Searching paired PC\u2026" })
      ));
      return;
    }

    var res = state.searchResults;
    if (!res) return;

    if (res.isBrowse) {
      container.appendChild(el("div", { className: "section-head" },
        el("h2", { className: "section-title", text: "Indexed Library Preview" }),
        el("span", { className: "section-meta", text: res.entries.length + " of " + res.total_scanned + " items" })
      ));
      res.entries.forEach(function (entry) {
        var fakeMatch = {
          entry_id: entry.id,
          file_name: entry.file_name,
          file_type: entry.file_type,
          locator: entry.locator,
          heading: entry.heading,
          snippet: entry.snippet || entry.heading,
          confidence: entry.dhash ? 95 : 80,
          confidence_int: entry.dhash ? 95 : 80,
          badge: entry.dhash ? "Visual Hash" : "Text Item",
          tier: entry.dhash ? "exact" : "visual",
          match_reason: entry.dhash ? "dHash " + entry.dhash + " \u2022 ready for screenshot match" : (entry.heading || "Indexed searchable text"),
          dhash: entry.dhash || "",
          thumb_data_url: entry.thumb_data_url || "",
        };
        container.appendChild(buildMatchCard(fakeMatch));
      });
      return;
    }

    var matches = res.matches || [];
    container.appendChild(el("div", { className: "section-head" },
      el("h2", { className: "section-title", text: matches.length + " Ranked Result" + (matches.length === 1 ? "" : "s") }),
      el("span", { className: "section-meta", text: "Scanned " + (res.total_scanned || 0) + " items" })
    ));

    if (!matches.length) {
      container.appendChild(el("div", { className: "card empty-state" },
        el("p", { className: "empty-title", text: "No matching items found" }),
        el("p", { className: "body-muted", text: "Try shorter keywords such as \"handshake\", \"AIMD\", \"subnet\", or switch filter to All." })
      ));
      return;
    }
    matches.forEach(function (m) {
      container.appendChild(buildMatchCard(m));
    });
  }

  function renderSearch() {
    var root = document.getElementById("search-root");
    if (!root) return;
    clearNode(root);

    var inputEl = el("input", {
      type: "search",
      id: "search-query-input",
      className: "text-input search-input",
      placeholder: "Search PDF pages, slides, notes, or diagrams\u2026",
      value: state.searchQuery,
      "aria-label": "Search indexed sources",
      autocomplete: "off",
    });

    var filters = [
      { id: "all", label: "All" },
      { id: "pdf", label: "PDF" },
      { id: "pptx", label: "Slides" },
      { id: "docx", label: "DOCX" },
      { id: "text", label: "Notes" },
      { id: "image", label: "Image" },
      { id: "video", label: "Video" },
    ];
    var chipRow = el("div", { className: "chip-row" });
    filters.forEach(function (f) {
      var chip = el("button", {
        type: "button",
        className: "chip" + (state.searchFilter === f.id ? " is-active" : ""),
        text: f.label,
      });
      chip.addEventListener("click", function () {
        state.searchFilter = f.id;
        renderSearch();
      });
      chipRow.appendChild(chip);
    });

    var info = getActiveModeInfo();
    var searchCard = el("div", { className: "card stack-md" },
      el("div", { className: "card-head" },
        el("div", null,
          el("h2", { className: "card-title", text: "Instant Source Search" }),
          el("p", { className: "card-sub", text: info.kind === "live" ? "Searching your live PC index" : info.kind === "demo" ? "Searching fictional demo library" : "Offline " + (state.offlineIndex.text_coverage === "indexed_text" ? "indexed text" : "excerpt") + " search (" + info.entryCount + " items)" })
        ),
        el("span", { className: "badge badge-accent", text: info.pill })
      ),
      el("div", { className: "search-box" },
        el("span", { className: "search-box-icon" }, icon("search", 16)),
        inputEl
      ),
      chipRow
    );

    var quickChips = el("div", { className: "chip-row" });
    ["handshake", "congestion", "OSPF", "subnetting"].forEach(function (kw) {
      var b = el("button", { type: "button", className: "chip", text: kw });
      b.addEventListener("click", function () {
        state.searchQuery = kw;
        inputEl.value = kw;
        executeSearch();
      });
      quickChips.appendChild(b);
    });

    var resultsArea = el("div", { id: "search-results-area", className: "stack-sm" });

    root.appendChild(searchCard);
    root.appendChild(quickChips);
    root.appendChild(resultsArea);

    inputEl.addEventListener("input", function () {
      state.searchQuery = inputEl.value;
      if (searchDebounce) window.clearTimeout(searchDebounce);
      searchDebounce = window.setTimeout(executeSearch, 110);
    });

    executeSearch();
  }

  /* --- TAB 3: SCAN (Share -> BackTrace!) --- */

  function recordScanHistory(kind, label, text, matches, modeKey) {
    var top = matches && matches.length ? matches[0] : {};
    var item = {
      id: "scan-" + Date.now() + "-" + Math.random().toString(16).slice(2, 6),
      query_kind: kind,
      query_label: label || text.slice(0, 64) || "Screenshot scan",
      query_text: text.slice(0, 220),
      top_match_title: top.file_name || "",
      top_match_locator: top.locator || "",
      top_confidence: Math.round(Number(top.confidence_int !== undefined ? top.confidence_int : top.confidence || 0)),
      result_count: (matches || []).length,
      matches: (matches || []).slice(0, 8),
      created_at: new Date().toISOString(),
      mode_key: modeKey || offlineModeKey(),
      is_demo: (modeKey || offlineModeKey()) === "demo",
    };
    state.history.unshift(item);
    if (state.history.length > 60) state.history = state.history.slice(0, 60);
    store.saveHistory(state.history);
    syncHeaderAndBadges();
  }

  function runOfflineMatch(label, queryText, queryFp, explicitDemo) {
    var res = engine.findSources(explicitDemo ? demo.entries : getOfflineEntries(), {
      queryText: queryText,
      queryFp: queryFp,
      visualWeight: state.settings.visualWeight,
      maxResults: state.settings.maxResults,
      minConfidence: state.settings.minConfidence,
    });
    state.scanResult = res;
    recordScanHistory(res.query_kind, label, queryText, res.matches, explicitDemo ? "demo" : offlineModeKey());
    state.scanBusy = false;
    if (state.activeTab === "scan") renderScan();
  }

  function runScanMatch() {
    var queryText = state.scanText.trim();
    var queryFp = state.scanFingerprint;
    if (!queryText && !queryFp) {
      showToast("Pick a screenshot, paste text, or run a demo probe.", "err");
      return;
    }
    var label = state.scanFileName || queryText.slice(0, 70) || "Screenshot probe";
    state.scanBusy = true;
    if (state.activeTab === "scan") renderScan();

    if (isLiveConnected() && state.liveCsrf) {
      var form = new FormData();
      if (queryText) form.append("query", queryText);
      if (state.scanDataUrl) {
        try {
          var bin = dataUrlToBlob(state.scanDataUrl);
          form.append("image", bin, state.scanFileName || "screenshot.jpg");
        } catch (_err) {
          /* Fall through with text if conversion fails. */
        }
      }
      fetch(state.settings.pcUrl + "/api/find", {
        method: "POST",
        credentials: "include",
        headers: { "X-CSRF-Token": state.liveCsrf },
        body: form,
      })
        .then(function (resp) {
          if (!resp.ok) throw new Error("PC returned HTTP " + resp.status);
          return resp.json();
        })
        .then(function (data) {
          var mapped = (data.matches || []).map(function (m) {
            var copy = Object.assign({}, m);
            if (m.thumb_url && m.thumb_url.charAt(0) === "/") {
              copy.thumb_data_url = state.settings.pcUrl + m.thumb_url;
            }
            if (m.download_url && m.download_url.charAt(0) === "/") {
              copy.download_url = state.settings.pcUrl + m.download_url;
            }
            copy.confidence_int = Math.round(Number(m.confidence || 0));
            return copy;
          });
          state.scanResult = {
            query_kind: data.query_kind || (queryFp ? "image" : "text"),
            total_scanned: data.total_scanned || 0,
            notices: data.notices || [],
            matches: mapped,
          };
          recordScanHistory(state.scanResult.query_kind, label, queryText, mapped, "live:" + state.settings.pcUrl);
          state.scanBusy = false;
          if (state.activeTab === "scan") renderScan();
        })
        .catch(function (err) {
          showToast("Live PC unreachable (" + err.message + "). Matching offline.", "err");
          runOfflineMatch(label, queryText, queryFp);
        });
      return;
    }

    runOfflineMatch(label, queryText, queryFp);
  }

  function dataUrlToBlob(dataUrl) {
    var parts = dataUrl.split(",");
    var mimeMatch = parts[0].match(/:(.*?);/);
    var mime = mimeMatch ? mimeMatch[1] : "image/jpeg";
    var raw = window.atob(parts[1]);
    var bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) {
      bytes[i] = raw.charCodeAt(i);
    }
    return new Blob([bytes], { type: mime });
  }

  function processImageDataUrl(dataUrl, fileName, sourceLabel) {
    state.scanBusy = true;
    state.scanFileName = fileName || "screenshot.png";
    state.scanDataUrl = dataUrl;
    if (sourceLabel) {
      state.scanShareBanner = sourceLabel;
      state.scanShareTone = "is-ok";
    }
    if (state.activeTab === "scan") renderScan();

    engine.extractFingerprintFromDataUrl(dataUrl)
      .then(function (fp) {
        state.scanFingerprint = fp;
        state.scanDataUrl = fp.data_url || dataUrl;
        runScanMatch();
      })
      .catch(function (err) {
        state.scanBusy = false;
        showToast(err.message || "Could not analyze image.", "err");
        if (state.activeTab === "scan") renderScan();
      });
  }

  function handleSelectedImageFile(file) {
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) {
      showToast("Image exceeds the 10 MB limit.", "err");
      return;
    }
    var reader = new FileReader();
    reader.onload = function () {
      processImageDataUrl(String(reader.result || ""), file.name || "screenshot.png", "Image fingerprinted on-device (dHash + aHash + 4\u00d74 RGB tiles)");
    };
    reader.onerror = function () {
      showToast("Could not read selected image file.", "err");
    };
    reader.readAsDataURL(file);
  }

  function runDemoProbe(probeId) {
    if (probeId === "demo-screenshot") {
      var p = demo.probe_screenshot;
      state.scanFileName = p.label;
      state.scanDataUrl = p.data_url;
      state.scanText = "";
      state.scanFingerprint = {
        width: p.width,
        height: p.height,
        dhash: p.dhash,
        ahash: p.ahash,
        center_dhash: p.center_dhash,
        center_ahash: p.center_ahash,
        tile_sig: p.tile_sig,
        color_hist: p.color_hist,
        orb_count: p.orb_count,
      };
      state.scanShareBanner = "Fictional demo library: cropped JPEG screenshot probe";
      state.scanShareTone = "";
      runOfflineMatch(p.label, "", state.scanFingerprint, true);
      return;
    }
    var qObj = (demo.demo_queries || []).find(function (x) { return x.id === probeId; });
    if (!qObj) return;
    state.scanFileName = "";
    state.scanDataUrl = "";
    state.scanFingerprint = null;
    state.scanText = qObj.query || qObj.label;
    state.scanShareBanner = "Fictional demo library: " + qObj.label;
    state.scanShareTone = "";
    runOfflineMatch(qObj.label, state.scanText, null, true);
  }

  function renderScan() {
    var root = document.getElementById("scan-root");
    if (!root) return;
    clearNode(root);

    var info = getActiveModeInfo();
    if (state.scanShareBanner) {
      root.appendChild(el("div", { className: "banner " + (state.scanShareTone || "") },
        icon("share", 16),
        el("span", { className: "banner-text", text: state.scanShareBanner })
      ));
    }

    var hasImage = Boolean(state.scanFingerprint && state.scanDataUrl);
    var dropBtn = el("button", { type: "button", className: "drop-zone" + (hasImage ? " is-compact" : ""), id: "scan-drop-btn" },
      el("span", { className: "drop-icon" }, icon("upload", hasImage ? 18 : 22)),
      el("div", { className: "drop-copy" },
        el("p", { className: "drop-title", text: hasImage ? "Replace screenshot" : "Tap or drop screenshot to trace" }),
        el("p", { className: "drop-hint", text: hasImage ? "Pick another PNG, JPG, or WEBP" : "PNG, JPG, WEBP \u2022 Computes 64-bit dHash/aHash & 4\u00d74 RGB tiles on-device" })
      )
    );
    dropBtn.addEventListener("click", function () {
      var input = document.getElementById("scan-file-input");
      if (input) input.click();
    });
    dropBtn.addEventListener("dragover", function (ev) {
      ev.preventDefault();
      dropBtn.classList.add("is-dragover");
    });
    dropBtn.addEventListener("dragleave", function () {
      dropBtn.classList.remove("is-dragover");
    });
    dropBtn.addEventListener("drop", function (ev) {
      ev.preventDefault();
      dropBtn.classList.remove("is-dragover");
      if (ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0]) {
        handleSelectedImageFile(ev.dataTransfer.files[0]);
      }
    });

    var scanCard = el("div", { className: "card stack-md" },
      el("div", { className: "card-head" },
        el("div", null,
          el("h2", { className: "card-title", text: "Share \u2192 BackTrace Scanner" }),
          el("p", { className: "card-sub", text: info.kind === "live" ? "Matching your live PC library" : info.kind === "demo" ? "Searching fictional demo files, not your own library" : "Matching your imported index · " + info.entryCount + " items" })
        ),
        el("span", { className: "badge badge-accent", text: info.pill })
      ),
      dropBtn
    );

    if (state.scanFingerprint && state.scanDataUrl) {
      var fp = state.scanFingerprint;
      scanCard.appendChild(el("div", { className: "probe-preview" },
        el("img", { className: "probe-thumb", src: state.scanDataUrl, alt: state.scanFileName || "Selected screenshot" }),
        el("div", { className: "probe-meta" },
          el("p", { className: "probe-name", text: state.scanFileName || "Screenshot" }),
          el("span", { className: "probe-hash", text: "dHash " + fp.dhash }),
          el("span", { className: "field-hint", text: fp.width + "\u00d7" + fp.height + " px \u2022 4\u00d74 RGB tiles ready" })
        )
      ));
      scanCard.appendChild(el("div", { className: "fp-grid" },
        el("div", { className: "fp-cell" },
          el("div", { className: "fp-label", text: "dHash (64-bit)" }),
          el("div", { className: "fp-val", text: fp.dhash })
        ),
        el("div", { className: "fp-cell" },
          el("div", { className: "fp-label", text: "aHash (64-bit)" }),
          el("div", { className: "fp-val", text: fp.ahash || "\u2014" })
        ),
        el("div", { className: "fp-cell" },
          el("div", { className: "fp-label", text: "Crop Hash" }),
          el("div", { className: "fp-val", text: fp.center_dhash || "\u2014" })
        ),
        el("div", { className: "fp-cell" },
          el("div", { className: "fp-label", text: "RGB Tile Vector" }),
          el("div", { className: "fp-val", text: ((fp.tile_sig && fp.tile_sig.length) || 0) + " floats (4\u00d74)" })
        )
      ));
    }

    var textArea = el("textarea", {
      id: "scan-text-input",
      className: "text-area",
      placeholder: "Or paste text snippet from a screenshot, quote, or slide\u2026",
      "aria-label": "Paste text snippet from screenshot",
    });
    textArea.value = state.scanText;
    textArea.addEventListener("input", function () {
      state.scanText = textArea.value;
    });

    var findBtn = el("button", {
      type: "button",
      className: "btn btn-primary btn-flex",
      id: "scan-btn-run",
      disabled: state.scanBusy,
    },
      icon("search", 16),
      el("span", { text: state.scanBusy ? "Scanning\u2026" : "Find Source" })
    );
    findBtn.addEventListener("click", runScanMatch);

    var clearBtn = el("button", { type: "button", className: "btn btn-secondary", id: "scan-btn-clear", text: "Clear" });
    clearBtn.addEventListener("click", function () {
      state.scanFileName = "";
      state.scanDataUrl = "";
      state.scanFingerprint = null;
      state.scanText = "";
      state.scanResult = null;
      state.scanShareBanner = "";
      renderScan();
    });

    scanCard.appendChild(el("div", { className: "field" },
      el("label", { className: "field-label", for: "scan-text-input", text: "Text Snippet (Optional)" }),
      textArea
    ));
    scanCard.appendChild(el("div", { className: "btn-row" }, findBtn, clearBtn));

    var demoRow = el("div", { className: "card stack-sm" },
      el("div", { className: "section-head" },
        el("h2", { className: "section-title", text: "Run Demo Probe" }),
        el("span", { className: "section-meta", text: "No file needed" })
      ),
      el("div", { className: "chip-row" },
        el("button", { type: "button", className: "chip is-active", id: "scan-demo-shot" },
          icon("spark", 14),
          el("span", { text: "Cropped Handshake Screenshot" })
        ),
        el("button", { type: "button", className: "chip", id: "scan-demo-tcp", text: "TCP three-way handshake" }),
        el("button", { type: "button", className: "chip", id: "scan-demo-win", text: "Sliding window congestion" })
      )
    );

    root.appendChild(scanCard);
    root.appendChild(demoRow);

    document.getElementById("scan-demo-shot").addEventListener("click", function () { runDemoProbe("demo-screenshot"); });
    document.getElementById("scan-demo-tcp").addEventListener("click", function () { runDemoProbe("demo-tcp"); });
    document.getElementById("scan-demo-win").addEventListener("click", function () { runDemoProbe("demo-window"); });

    if (state.scanResult) {
      var resCard = el("div", { className: "card stack-md" },
        el("div", { className: "section-head" },
          el("h2", { className: "section-title", text: "Scan Results (" + (state.scanResult.matches || []).length + ")" }),
          el("span", { className: "badge badge-exact", text: (state.scanResult.query_kind || "image").toUpperCase() })
        )
      );
      resCard.appendChild(el("p", { className: "body-muted", text: "Similarity scores rank evidence; they are not probabilities or proof of an exact source." }));
      (state.scanResult.notices || []).forEach(function (notice) {
        resCard.appendChild(el("p", { className: "body-muted", text: notice }));
      });
      if (state.scanResult.matches && state.scanResult.matches.length) {
        state.scanResult.matches.forEach(function (m) {
          resCard.appendChild(buildMatchCard(m));
        });
      } else {
        resCard.appendChild(el("div", { className: "empty-state" },
          el("p", { className: "empty-title", text: "No source met the evidence floor" }),
          el("p", { className: "body-muted", text: "Try pasting a few words visible in the screenshot or pairing with your PC library." })
        ));
      }
      root.appendChild(resCard);
    }
  }

  /* --- TAB 4: ACTIVITY --- */

  function renderActivity() {
    var root = document.getElementById("activity-root");
    if (!root) return;
    clearNode(root);

    var info = getActiveModeInfo();
    var filterRow = el("div", { className: "chip-row" });
    [
      { id: "all", label: "All (" + state.history.length + ")" },
      { id: "image", label: "Image" },
      { id: "text", label: "Text" },
    ].forEach(function (f) {
      var b = el("button", {
        type: "button",
        className: "chip" + (state.activityFilter === f.id ? " is-active" : ""),
        text: f.label,
      });
      b.addEventListener("click", function () {
        state.activityFilter = f.id;
        renderActivity();
      });
      filterRow.appendChild(b);
    });

    var exportJsonBtn = el("button", { type: "button", className: "btn btn-secondary btn-flex", id: "act-export-json" },
      icon("download", 15),
      el("span", { text: "Export JSON" })
    );
    var exportMdBtn = el("button", { type: "button", className: "btn btn-secondary btn-flex", id: "act-export-md" },
      icon("download", 15),
      el("span", { text: "Export MD" })
    );

    var topCard = el("div", { className: "card stack-md" },
      el("div", { className: "card-head" },
        el("div", null,
          el("h2", { className: "card-title", text: "Match History" }),
          el("p", { className: "card-sub", text: "Saved scans on this device \u2022 tap any entry to reopen" })
        ),
        el("span", { className: "badge badge-accent", text: state.history.length + " logged" })
      ),
      filterRow,
      el("div", { className: "btn-row" }, exportJsonBtn, exportMdBtn)
    );

    root.appendChild(topCard);

    exportJsonBtn.addEventListener("click", function () {
      var out = engine.formatJsonExport(state.history, info);
      triggerDownload("backtrace-history.json", out, "application/json;charset=utf-8");
      showToast("Exported backtrace-history.json", "ok");
    });
    exportMdBtn.addEventListener("click", function () {
      var out = engine.formatMarkdownExport(state.history, info);
      triggerDownload("backtrace-history.md", out, "text/markdown;charset=utf-8");
      showToast("Exported backtrace-history.md", "ok");
    });

    var list = state.history.filter(function (h) {
      if (state.activityFilter === "all") return true;
      if (state.activityFilter === "image") return h.query_kind === "image" || h.query_kind === "hybrid";
      return h.query_kind === "text";
    });

    var listCard = el("div", { className: "card stack-sm" });
    if (!list.length) {
      listCard.appendChild(el("div", { className: "empty-state" },
        el("p", { className: "empty-title", text: "No history in this filter" }),
        el("p", { className: "body-muted", text: "Run a screenshot scan or text probe to log ranked matches here." })
      ));
    } else {
      list.forEach(function (h) {
        var conf = Math.round(Number(h.top_confidence || 0));
        var badgeCls = conf >= 88 ? "badge badge-exact" : conf >= 62 ? "badge badge-visual" : "badge badge-partial";
        var target = h.top_match_title
          ? h.top_match_title + (h.top_match_locator ? " \u2192 " + h.top_match_locator : "")
          : "No strong match";
        var row = el("button", { type: "button", className: "hist-row" },
          el("div", { className: "hist-main" },
            el("div", { className: "match-locator-row" },
              el("span", { className: "type-tag", text: String(h.query_kind || "scan").toUpperCase() }),
              el("span", { className: "field-hint", text: h.is_demo ? "Demo" : (String(h.mode_key || "").indexOf("index:") === 0 ? "Imported index" : String(h.mode_key || "").indexOf("live:") === 0 ? "Live PC" : "Previous mode unknown") })
            ),
            el("p", { className: "hist-query", text: h.query_label || "Scan" }),
            el("p", { className: "hist-target", text: target })
          ),
          el("div", { className: "hist-side" },
            el("span", { className: badgeCls, text: conf + "%" }),
            el("span", { className: "hist-time", text: formatRelativeTime(h.created_at) })
          )
        );
        row.addEventListener("click", function () {
          if (h.matches && h.matches.length) {
            state.scanResult = { query_kind: h.query_kind, matches: h.matches };
            state.scanShareBanner = "Viewing saved scan: " + h.query_label;
            state.scanShareTone = "";
            switchTab("scan");
          } else {
            showToast("No saved matches attached to this entry.", "err");
          }
        });
        listCard.appendChild(row);
      });
    }
    root.appendChild(listCard);
  }

  /* --- TAB 5: SETTINGS --- */

  function extractCsrfFromHtml(htmlText) {
    var m = String(htmlText || "").match(/name=["']csrf_token["']\s+value=["']([^"']+)["']/i);
    if (m && m[1]) return m[1];
    var m2 = String(htmlText || "").match(/value=["']([^"']+)["']\s+name=["']csrf_token["']/i);
    return m2 && m2[1] ? m2[1] : "";
  }

  function handlePairSubmit(rawUrl, rawName, rawPin, pinInputEl) {
    var baseUrl = normalizeBaseUrl(rawUrl);
    var deviceName = String(rawName || "BackTrace Android").trim().slice(0, 80) || "BackTrace Android";
    var pin = String(rawPin || "").trim();

    if (!baseUrl) {
      state.pairStatusMsg = "Enter a valid PC URL, for example http://100.64.0.10:5076 or http://192.168.1.25:5076.";
      state.pairStatusTone = "is-err";
      renderSettings();
      return;
    }
    if (pin.length < 4) {
      state.pairStatusMsg = "Enter the 6-digit pairing PIN displayed on your PC.";
      state.pairStatusTone = "is-err";
      renderSettings();
      return;
    }

    state.pairBusy = true;
    state.pairStatusMsg = "Connecting to " + baseUrl + "\u2026";
    state.pairStatusTone = "";
    renderSettings();

    fetch(baseUrl + "/pair", { method: "GET", credentials: "include" })
      .then(function (resp) {
        if (!resp.ok) throw new Error("Pair page returned HTTP " + resp.status);
        return resp.text();
      })
      .then(function (htmlText) {
        var csrf = extractCsrfFromHtml(htmlText);
        if (!csrf) {
          throw new Error("Could not read CSRF token from PC /pair page.");
        }
        return fetch(baseUrl + "/pair", {
          method: "POST",
          credentials: "include",
          headers: {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-CSRF-Token": csrf,
          },
          body: JSON.stringify({ pin: pin, device_name: deviceName }),
        });
      })
      .then(function (resp) {
        return resp.json().then(function (body) {
          if (!resp.ok || !body.paired) {
            throw new Error(body.error || "Pairing rejected (HTTP " + resp.status + ")");
          }
          state.liveCsrf = body.csrf_token || "";
          return fetch(baseUrl + "/api/bootstrap", { method: "GET", credentials: "include" });
        });
      })
      .then(function (resp) {
        if (!resp.ok) throw new Error("Bootstrap failed (HTTP " + resp.status + ")");
        return resp.json();
      })
      .then(function (boot) {
        state.liveBootstrap = boot;
        state.liveCsrf = boot.csrf_token || state.liveCsrf;
        state.settings = store.saveSettings(Object.assign({}, state.settings, {
          pcUrl: baseUrl,
          deviceName: deviceName,
          pairedActive: true,
          pairedLabel: (boot.app && boot.app.name) || "BackTrace PC",
        }));
        state.pairStatusMsg = "Paired with PC! Live search and file downloads are ready.";
        state.pairStatusTone = "is-ok";
        showToast("Connected to BackTrace PC", "ok");
      })
      .catch(function (err) {
        state.pairStatusMsg = isNativeCapacitor()
          ? "Could not pair: " + err.message + ". Verify the PC is running with --host 0.0.0.0 and check your Tailscale/LAN IP."
          : "Could not pair directly from browser (" + err.message + "). Open " + baseUrl + "/pair directly, use the Android APK, or import an Offline Index JSON.";
        state.pairStatusTone = "is-err";
      })
      .finally(function () {
        /* PIN is strictly ephemeral and never persisted. */
        if (pinInputEl) pinInputEl.value = "";
        state.pairBusy = false;
        syncHeaderAndBadges();
        if (state.activeTab === "settings") renderSettings();
      });
  }

  function renderSettings() {
    var root = document.getElementById("settings-root");
    if (!root) return;
    clearNode(root);

    /* 1. Plain-English How to Use (3 Easy Steps) */
    var stepsCard = el("div", { className: "card stack-md" },
      el("div", { className: "card-head" },
        el("h2", { className: "card-title", text: "How to Use (3 Easy Steps)" }),
        el("span", { className: "badge badge-accent", text: "Start Here" })
      ),
      el("div", { className: "steps-list" },
        el("div", { className: "step-item" },
          el("span", { className: "step-num", text: "1" }),
          el("div", { className: "step-copy" },
            el("p", { className: "step-title", text: "Explore Demo or Import Index" }),
            el("p", { className: "step-desc", text: "Try the built-in 33-item Demo Study Library immediately, or import backtrace-offline-index.json exported from desktop BackTrace." })
          )
        ),
        el("div", { className: "step-item" },
          el("span", { className: "step-num", text: "2" }),
          el("div", { className: "step-copy" },
            el("p", { className: "step-title", text: "Share or Drop Any Screenshot" }),
            el("p", { className: "step-desc", text: "Tap Share \u2192 BackTrace on Android or pick a photo in Scan. On-device 64-bit dHash/aHash + 4\u00d74 RGB tiles trace cropped copies without uploading them." })
          )
        ),
        el("div", { className: "step-item" },
          el("span", { className: "step-num", text: "3" }),
          el("div", { className: "step-copy" },
            el("p", { className: "step-title", text: "Optional: Pair Your PC on Tailscale / LAN" }),
            el("p", { className: "step-desc", text: "Run python -m backtrace web --host 0.0.0.0 on your PC and enter the URL + temporary 6-digit PIN below for live searches and original downloads." })
          )
        )
      )
    );

    /* 2. Tailscale/LAN PC Pairing */
    var urlInput = el("input", {
      type: "url",
      id: "set-pc-url",
      className: "text-input",
      placeholder: "http://100.x.y.z:5076",
      value: state.settings.pcUrl,
      autocomplete: "off",
    });
    var nameInput = el("input", {
      type: "text",
      id: "set-device-name",
      className: "text-input",
      placeholder: "BackTrace Android",
      value: state.settings.deviceName,
      maxlength: "80",
      autocomplete: "off",
    });
    var pinInput = el("input", {
      type: "text",
      id: "set-pin-input",
      className: "text-input pin-input",
      placeholder: "000000",
      inputmode: "numeric",
      maxlength: "12",
      autocomplete: "off",
    });

    var pairBtn = el("button", {
      type: "button",
      className: "btn btn-primary btn-flex",
      id: "set-btn-pair",
      disabled: state.pairBusy,
    },
      icon("link", 15),
      el("span", { text: state.pairBusy ? "Pairing\u2026" : "Connect & Pair" })
    );
    pairBtn.addEventListener("click", function () {
      handlePairSubmit(urlInput.value, nameInput.value, pinInput.value, pinInput);
    });

    var disconnectBtn = isLiveConnected()
      ? el("button", { type: "button", className: "btn btn-secondary", id: "set-btn-disconnect", text: "Disconnect" })
      : null;
    if (disconnectBtn) {
      disconnectBtn.addEventListener("click", function () {
        state.liveBootstrap = null;
        state.liveCsrf = "";
        state.settings = store.saveSettings(Object.assign({}, state.settings, { pairedActive: false, pairedLabel: "" }));
        state.pairStatusMsg = "Disconnected from PC. Switched back to offline mode.";
        state.pairStatusTone = "";
        syncHeaderAndBadges();
        renderSettings();
      });
    }

    var pairCard = el("div", { className: "card stack-md" },
      el("div", { className: "card-head" },
        el("div", null,
          el("h2", { className: "card-title", text: "PC Pairing (Tailscale / LAN)" }),
          el("p", { className: "card-sub", text: "Optional live link \u2022 6-digit PIN is never stored" })
        ),
        el("span", { className: isLiveConnected() ? "badge badge-exact" : "badge", text: isLiveConnected() ? "Connected" : "Offline" })
      ),
      state.pairStatusMsg
        ? el("div", { className: "banner " + (state.pairStatusTone || "") }, el("span", { className: "banner-text", text: state.pairStatusMsg }))
        : null,
      el("div", { className: "field" },
        el("label", { className: "field-label", for: "set-pc-url", text: "PC URL" }),
        urlInput
      ),
      el("div", { className: "field" },
        el("label", { className: "field-label", for: "set-device-name", text: "Device Name" }),
        nameInput
      ),
      el("div", { className: "field" },
        el("label", { className: "field-label", for: "set-pin-input", text: "6-Digit Pairing PIN (Temporary)" }),
        pinInput,
        el("span", { className: "field-hint", text: "Cleared immediately after pairing. Never saved to storage." })
      ),
      el("div", { className: "btn-row" }, pairBtn, disconnectBtn)
    );

    /* 3. Import Offline Index JSON */
    var importBtn = el("button", { type: "button", className: "btn btn-secondary btn-flex", id: "set-btn-import" },
      icon("upload", 15),
      el("span", { text: "Import Index JSON" })
    );
    importBtn.addEventListener("click", function () {
      var inp = document.getElementById("index-file-input");
      if (inp) inp.click();
    });

    var restoreDemoBtn = state.offlineIndex
      ? el("button", { type: "button", className: "btn btn-secondary", id: "set-btn-demo", text: "Use Demo" })
      : null;
    if (restoreDemoBtn) {
      restoreDemoBtn.addEventListener("click", function () {
        state.offlineIndex = null;
        store.clearOfflineIndex();
        syncHeaderAndBadges();
        showToast("Switched back to Demo Study Library", "ok");
        renderSettings();
      });
    }

    var indexCard = el("div", { className: "card stack-md" },
      el("div", { className: "card-head" },
        el("div", null,
          el("h2", { className: "card-title", text: "Offline Index JSON" }),
          el("p", { className: "card-sub", text: state.offlineIndex ? state.offlineIndex.entry_count + " items \u2022 " + state.offlineIndex.visual_count + " visual hashes loaded" : "No external index imported (using Demo Study Library)" })
        ),
        el("span", { className: state.offlineIndex ? "badge badge-partial" : "badge", text: state.offlineIndex ? "Loaded" : "Demo" })
      ),
      el("p", { className: "body-muted", text: "The compact export searches only excerpts. The optional full-text export contains readable extracted private text, not original files. Keep either export private." }),
      el("div", { className: "btn-row" }, importBtn, restoreDemoBtn)
    );

    /* 4. Appearance */
    var segDark = el("button", { type: "button", id: "btn-theme-dark", className: "seg-btn" },
      icon("moon", 15),
      el("span", { text: "Dark" })
    );
    var segLight = el("button", { type: "button", id: "btn-theme-light", className: "seg-btn" },
      icon("sun", 15),
      el("span", { text: "Light" })
    );
    segDark.addEventListener("click", function () { window.BackTraceTheme.set("dark"); });
    segLight.addEventListener("click", function () { window.BackTraceTheme.set("light"); });

    var themeCard = el("div", { className: "card stack-md" },
      el("h2", { className: "card-title", text: "Appearance" }),
      el("div", { className: "segmented" }, segDark, segLight)
    );

    /* 5. Honest INTERNET notice */
    var privacyCard = el("div", { className: "card stack-sm" },
      el("div", { className: "conn-title-row" },
        icon("shield", 18),
        el("h2", { className: "card-title", text: "Privacy & Android INTERNET Notice" })
      ),
      el("p", { className: "body-muted", text: "BackTrace requests Android's INTERNET permission solely so you can optionally connect to your own PC over Tailscale or home Wi-Fi. There are zero cloud servers, zero external analytics, zero trackers, and zero ads. Visual fingerprinting runs locally on your phone." })
    );

    /* 6. 2-Tap Reset */
    var resetBtn = el("button", { type: "button", className: "btn btn-danger btn-full", id: "set-btn-reset" },
      icon("trash", 15),
      el("span", { text: "Reset Local App Data" })
    );
    resetBtn.addEventListener("click", function () {
      var modal = document.getElementById("clear-modal");
      if (modal) modal.hidden = false;
    });

    var resetCard = el("div", { className: "card stack-sm" },
      el("h2", { className: "card-title", text: "Reset Device State" }),
      el("p", { className: "body-muted", text: "Requires a second confirmation tap. Removes saved PC URL, imported index JSON, and match history." }),
      resetBtn
    );

    var updateControl;
    if (isNativeCapacitor()) {
      updateControl = el("button", {type: "button", className: "btn btn-secondary btn-full", text: "Check for updates"});
      updateControl.addEventListener("click", function () {
        var plugin = getSharePlugin();
        if (!plugin || typeof plugin.openOfficialUpdates !== "function") {
          window.alert("Visit https://github.com/ayushagarwal-code/BackTrace/releases/latest in your browser.");
          return;
        }
        plugin.openOfficialUpdates().catch(function () {
          window.alert("Visit https://github.com/ayushagarwal-code/BackTrace/releases/latest in your browser.");
        });
      });
    } else {
      updateControl = el("a", {href: "https://github.com/ayushagarwal-code/BackTrace/releases/latest", target: "_blank", rel: "noopener noreferrer", className: "btn btn-secondary btn-full", text: "Check for updates"});
    }
    var updateCard = el("div", {className: "card stack-sm"},
      el("h2", {className: "card-title", text: "BackTrace v1.0.3"}),
      el("p", {className: "body-muted", text: "Optional: open the official release page in your browser. BackTrace continues working offline."}),
      updateControl
    );
    root.appendChild(updateCard);
    root.appendChild(stepsCard);
    root.appendChild(pairCard);
    root.appendChild(indexCard);
    root.appendChild(themeCard);
    root.appendChild(privacyCard);
    root.appendChild(resetCard);

    if (window.BackTraceTheme) window.BackTraceTheme.sync();
  }

  /* --- Match Detail Modal --- */

  function openDetailModal(match) {
    state.detailMatch = match;
    var modal = document.getElementById("detail-modal");
    var titleEl = document.getElementById("detail-modal-title");
    var subEl = document.getElementById("detail-modal-sub");
    var body = document.getElementById("detail-modal-body");
    if (!modal || !body || !titleEl || !subEl) return;

    var confInt = Math.round(Number(match.confidence_int !== undefined ? match.confidence_int : match.confidence || 0));
    var tier = match.tier || "visual";
    titleEl.textContent = match.file_name || "Source Match";
    subEl.textContent = "\u2192 " + (match.locator || "Match") + " \u2022 " + (match.badge || confInt + "% Match");
    clearNode(body);

    var wrap = el("div", { className: "stack-md" });
    if (match.thumb_data_url) {
      wrap.appendChild(el("img", { className: "detail-preview", src: match.thumb_data_url, alt: match.file_name || "Match preview" }));
    }

    wrap.appendChild(el("div", { className: "match-locator-row" },
      el("span", { className: tierBadgeClass(tier), text: match.badge || (confInt + "% Match") }),
      fileTypeTag(match.file_type)
    ));

    if (match.match_reason) {
      wrap.appendChild(el("p", { className: "body-muted", text: match.match_reason }));
    }

    wrap.appendChild(el("div", { className: "fp-grid" },
      el("div", { className: "fp-cell" },
        el("div", { className: "fp-label", text: "Visual Score" }),
        el("div", { className: "fp-val", text: Math.round(Number(match.visual_score || 0)) + "%" })
      ),
      el("div", { className: "fp-cell" },
        el("div", { className: "fp-label", text: "Text Score" }),
        el("div", { className: "fp-val", text: Math.round(Number(match.text_score || 0)) + "%" })
      ),
      el("div", { className: "fp-cell" },
        el("div", { className: "fp-label", text: "Locator" }),
        el("div", { className: "fp-val", text: match.locator || "\u2014" })
      ),
      el("div", { className: "fp-cell" },
        el("div", { className: "fp-label", text: "Source dHash" }),
        el("div", { className: "fp-val", text: match.dhash || "Text only" })
      )
    ));

    if (match.snippet) {
      wrap.appendChild(el("div", { className: "snippet-box" },
        el("div", { className: "fp-label", text: "Matched Snippet" }),
        el("p", { className: "body-muted", text: match.snippet })
      ));
    }

    var actionRow = el("div", { className: "btn-row" });
    var shareBtn = el("button", { type: "button", className: "btn btn-primary btn-flex" },
      icon("share", 15),
      el("span", { text: "Share Citation" })
    );
    shareBtn.addEventListener("click", function () {
      var citation = (match.file_name || "Source") + " \u2192 " + (match.locator || "Match") + " (" + (match.badge || confInt + "%") + ")";
      var plugin = getSharePlugin();
      if (plugin && typeof plugin.shareText === "function") {
        plugin.shareText({ text: citation, title: "Share BackTrace match" }).catch(function () {
          showToast("Could not open share sheet.", "err");
        });
      } else if (navigator.share) {
        navigator.share({ title: "BackTrace Match", text: citation }).catch(function () {});
      } else if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(citation).then(function () {
          showToast("Copied citation to clipboard", "ok");
        }).catch(function () {
          showToast(citation, "ok");
        });
      } else {
        showToast(citation, "ok");
      }
    });
    actionRow.appendChild(shareBtn);

    if (match.download_url && /^https?:\/\//i.test(match.download_url)) {
      var dlLink = el("a", {
        className: "btn btn-secondary btn-flex",
        href: match.download_url,
        target: "_blank",
        rel: "noopener noreferrer",
      },
        icon("download", 15),
        el("span", { text: "Open Source" })
      );
      actionRow.appendChild(dlLink);
    }

    wrap.appendChild(actionRow);
    body.appendChild(wrap);
    modal.hidden = false;
  }

  function closeDetailModal() {
    var modal = document.getElementById("detail-modal");
    if (modal) modal.hidden = true;
  }

  /* --- Android ACTION_SEND & PWA Web Share Target --- */

  function consumeSharePayload(payload) {
    if (!payload || typeof payload !== "object") return;
    var shareId = String(payload.id || (payload.fileName || "") + ":" + (payload.text || "").slice(0, 40));
    if (shareId && state.handledShareIds.has(shareId)) return;
    if (shareId) state.handledShareIds.add(shareId);

    var plugin = getSharePlugin();
    if (plugin && typeof plugin.clearPendingShare === "function") {
      plugin.clearPendingShare().catch(function () {});
    }

    if (payload.hasStream && payload.base64Data) {
      var mime = String(payload.mimeType || "image/jpeg");
      if (mime.indexOf("image/") === 0) {
        var dataUrl = "data:" + mime + ";base64," + payload.base64Data;
        state.scanText = String(payload.text || payload.subject || "").trim();
        switchTab("scan");
        processImageDataUrl(dataUrl, payload.fileName || "shared-screenshot.jpg", "Received screenshot from Share \u2192 BackTrace!");
        return;
      }
    }

    var sharedText = [payload.subject, payload.text].filter(Boolean).join(" ").trim();
    if (sharedText) {
      state.scanFileName = "";
      state.scanDataUrl = "";
      state.scanFingerprint = null;
      state.scanText = sharedText;
      state.scanShareBanner = "Received shared text from Share \u2192 BackTrace!";
      state.scanShareTone = "is-ok";
      switchTab("scan");
      runScanMatch();
    }
  }

  function bindShareHandlers() {
    window.addEventListener("backtrace-share", function (ev) {
      if (ev && ev.detail) consumeSharePayload(ev.detail);
    });

    if (window.__backtracePendingShare) {
      consumeSharePayload(window.__backtracePendingShare);
      window.__backtracePendingShare = null;
    }

    var plugin = getSharePlugin();
    if (plugin) {
      if (typeof plugin.addListener === "function") {
        plugin.addListener("shareReceived", function (payload) {
          if (payload && payload.hasShare) consumeSharePayload(payload);
        });
      }
      if (typeof plugin.getPendingShare === "function") {
        plugin.getPendingShare().then(function (payload) {
          if (payload && payload.hasShare) consumeSharePayload(payload);
        }).catch(function () {});
      }
    }

    /* Handle PWA manifest share_target GET query params */
    try {
      var params = new URLSearchParams(window.location.search);
      var qText = [params.get("title"), params.get("text"), params.get("url")].filter(Boolean).join(" ").trim();
      if (qText) {
        consumeSharePayload({ id: "pwa-share-" + qText.slice(0, 32), text: qText, hasStream: false });
        if (window.history && window.history.replaceState) {
          window.history.replaceState(null, "", window.location.pathname);
        }
      }
    } catch (_err) {
      /* Ignore URL parsing issues. */
    }
  }

  /* --- Service Worker Registration --- */

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator) || isNativeCapacitor()) return;
    function doRegister() {
      navigator.serviceWorker.register("./sw.js").then(function (registration) {
        var reloadChosen = false;
        var banner = document.getElementById("pwa-update-banner");
        var button = document.getElementById("pwa-update-button");
        function offer(worker) {
          if (!worker || !navigator.serviceWorker.controller || !banner || !button) return;
          banner.hidden = false;
          button.onclick = function () {
            if (!window.confirm("Reload BackTrace to update? Finish any unsaved scans or edits first.")) return;
            reloadChosen = true;
            button.disabled = true;
            worker.postMessage({type: "SKIP_WAITING"});
          };
        }
        navigator.serviceWorker.addEventListener("controllerchange", function () {
          if (reloadChosen) window.location.reload();
        });
        offer(registration.waiting);
        registration.addEventListener("updatefound", function () {
          var installing = registration.installing;
          if (installing) installing.addEventListener("statechange", function () {
            if (installing.state === "installed") offer(registration.waiting || installing);
          });
        });
      }).catch(function () {
        /* Safe fallback when running on non-HTTPS origins or restricted contexts. */
      });
    }
    if (document.readyState === "complete") {
      doRegister();
    } else {
      window.addEventListener("load", doRegister);
    }
  }

  /* --- Initialization --- */

  function bindGlobalEvents() {
    document.querySelectorAll(".nav-tab").forEach(function (btn) {
      btn.addEventListener("click", function () {
        switchTab(btn.getAttribute("data-tab") || "home");
      });
    });

    var headerScanBtn = document.getElementById("btn-header-scan");
    if (headerScanBtn) {
      headerScanBtn.addEventListener("click", function () { switchTab("scan"); });
    }

    var scanInput = document.getElementById("scan-file-input");
    if (scanInput) {
      scanInput.addEventListener("change", function () {
        var file = scanInput.files && scanInput.files[0];
        scanInput.value = "";
        if (file) {
          switchTab("scan");
          handleSelectedImageFile(file);
        }
      });
    }

    var idxInput = document.getElementById("index-file-input");
    if (idxInput) {
      idxInput.addEventListener("change", function () {
        var file = idxInput.files && idxInput.files[0];
        idxInput.value = "";
        if (!file) return;
        var reader = new FileReader();
        reader.onload = function () {
          try {
            var parsed = engine.parseOfflineIndexJson(String(reader.result || ""));
            if (!store.saveOfflineIndex(parsed)) {
              throw new Error("Not enough persistent phone storage for this index. Your previous index was kept. Export a smaller library or pair to your PC.");
            }
            state.offlineIndex = parsed;
            syncHeaderAndBadges();
            showToast("Imported " + parsed.entry_count + " searchable items!", "ok");
            if (state.activeTab === "settings") renderSettings();
            else if (state.activeTab === "home") renderHome();
          } catch (err) {
            showToast(err.message || "Invalid offline index JSON.", "err");
          }
        };
        reader.onerror = function () {
          showToast("Could not read JSON file.", "err");
        };
        reader.readAsText(file);
      });
    }

    var closeDetail = document.getElementById("btn-close-detail");
    if (closeDetail) closeDetail.addEventListener("click", closeDetailModal);
    var detailBackdrop = document.getElementById("detail-modal");
    if (detailBackdrop) {
      detailBackdrop.addEventListener("click", function (ev) {
        if (ev.target === detailBackdrop) closeDetailModal();
      });
    }

    var clearModal = document.getElementById("clear-modal");
    var closeClear = document.getElementById("btn-close-clear");
    var cancelClear = document.getElementById("btn-cancel-clear");
    var confirmClear = document.getElementById("btn-confirm-clear");
    function hideClear() { if (clearModal) clearModal.hidden = true; }
    if (closeClear) closeClear.addEventListener("click", hideClear);
    if (cancelClear) cancelClear.addEventListener("click", hideClear);
    if (clearModal) {
      clearModal.addEventListener("click", function (ev) {
        if (ev.target === clearModal) hideClear();
      });
    }
    if (confirmClear) {
      confirmClear.addEventListener("click", function () {
        store.resetAll();
        state.settings = store.loadSettings();
        state.offlineIndex = null;
        state.liveBootstrap = null;
        state.liveCsrf = "";
        state.history = [];
        state.scanResult = null;
        state.scanFingerprint = null;
        state.scanDataUrl = "";
        state.scanFileName = "";
        state.scanText = "";
        state.scanShareBanner = "";
        state.pairStatusMsg = "";
        hideClear();
        syncHeaderAndBadges();
        showToast("Local device data reset.", "ok");
        renderSettings();
      });
    }

    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") {
        closeDetailModal();
        hideClear();
      }
    });
  }

  function init() {
    bindGlobalEvents();
    syncHeaderAndBadges();
    renderHome();
    bindShareHandlers();
    registerServiceWorker();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
