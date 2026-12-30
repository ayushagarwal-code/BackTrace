/* BackTrace client application (pure DOM APIs, zero HTML injection, zero inline styles). */
(function () {
  "use strict";

  var VIEW_META = {
    dashboard: {
      title: "Dashboard",
      subtitle: "See your PC index status, searchable pages & frames, and latest source matches."
    },
    find: {
      title: "Find Source",
      subtitle: "Drop any screenshot or paste a text snippet to trace the exact original file and location."
    },
    search: {
      title: "Universal Search",
      subtitle: "Filter pages, slides, notes, images, video frames, and watched folders together."
    },
    library: {
      title: "Indexed Library",
      subtitle: "Browse every cataloged document, deck, image, and frame ready for instant matching."
    },
    folders: {
      title: "Watch Folders",
      subtitle: "Manage authorized PC folders, incremental re-indexing, and format capabilities."
    },
    devices: {
      title: "My Devices",
      subtitle: "Pair phones or laptops over Tailscale/LAN using a 6-digit PIN or export an offline index."
    },
    activity: {
      title: "Activity",
      subtitle: "Review recent reverse-search matches, indexing logs, and exportable reports."
    },
    settings: {
      title: "Settings",
      subtitle: "Tune visual vs. text match weights, video sampling, theme, and demo library."
    }
  };

  var state = {
    view: "dashboard",
    data: null,
    activeResults: null,
    selectedFile: null,
    selectedPreviewUrl: "",
    libraryFilter: "",
    libraryQuery: "",
    libraryOffset: 0,
    finderQuery: "",
    universalQuery: "",
    universalResults: null,
    cmdIndex: 0
  };

  function getCsrf() {
    if (state.data && state.data.csrf_token) return state.data.csrf_token;
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svgIcon(name) {
    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.6");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");

    function addPath(d) {
      var p = document.createElementNS(ns, "path");
      p.setAttribute("d", d);
      svg.appendChild(p);
    }
    function addRect(x, y, w, h, rx) {
      var r = document.createElementNS(ns, "rect");
      r.setAttribute("x", String(x));
      r.setAttribute("y", String(y));
      r.setAttribute("width", String(w));
      r.setAttribute("height", String(h));
      r.setAttribute("rx", String(rx || 2));
      svg.appendChild(r);
    }
    function addCircle(cx, cy, r) {
      var c = document.createElementNS(ns, "circle");
      c.setAttribute("cx", String(cx));
      c.setAttribute("cy", String(cy));
      c.setAttribute("r", String(r));
      svg.appendChild(c);
    }

    if (name === "upload") {
      addPath("M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4");
      addPath("M17 8l-5-5-5 5");
      addPath("M12 3v12");
    } else if (name === "pdf" || name === "docx" || name === "text" || name === "html") {
      addPath("M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z");
      addPath("M14 2v6h6");
      addPath("M8 13h8M8 17h5");
    } else if (name === "pptx") {
      addRect(3, 4, 18, 12, 2);
      addPath("M8 20h8M12 16v4");
    } else if (name === "image") {
      addRect(3, 4, 18, 16, 2);
      addCircle(8.5, 9.5, 1.5);
      addPath("M21 16l-5-5L5 20");
    } else if (name === "video") {
      addRect(2, 6, 15, 12, 2);
      addPath("M17 10l5-3v10l-5-3z");
    } else if (name === "download") {
      addPath("M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4");
      addPath("M7 10l5 5 5-5");
      addPath("M12 15V3");
    } else if (name === "refresh") {
      addPath("M23 4v6h-6");
      addPath("M20.49 15a9 9 0 1 1-2.12-9.36L23 10");
    } else if (name === "sun") {
      addCircle(12, 12, 4);
      addPath("M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41");
    } else if (name === "moon") {
      addPath("M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z");
    } else {
      addCircle(11, 11, 7);
      addPath("M20 20l-4-4");
    }
    return svg;
  }

  function showToast(msg, kind) {
    var region = document.getElementById("toastRegion");
    if (!region) return;
    var node = el("div", "toast" + (kind === "ok" ? " toast-ok" : kind === "err" ? " toast-err" : ""), msg);
    region.appendChild(node);
    window.setTimeout(function () {
      if (node.parentNode) node.parentNode.removeChild(node);
    }, 3400);
  }

  function clearEl(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function formatBytes(n) {
    var bytes = Number(n || 0);
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1048576) return (bytes / 1024).toFixed(1) + " KB";
    if (bytes < 1073741824) return (bytes / 1048576).toFixed(1) + " MB";
    return (bytes / 1073741824).toFixed(2) + " GB";
  }

  function formatDateShort(iso) {
    if (!iso) return "Never";
    try {
      var d = new Date(iso);
      return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    } catch (_err) {
      return String(iso);
    }
  }

  async function apiFetch(url, options) {
    var opts = options ? Object.assign({}, options) : {};
    var headers = Object.assign({}, opts.headers || {});
    var method = (opts.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD") {
      headers["X-CSRF-Token"] = getCsrf();
    }
    opts.headers = headers;
    opts.credentials = "same-origin";
    var resp = await fetch(url, opts);
    if (resp.status === 401) {
      window.location.href = "/pair";
      throw new Error("Pairing required");
    }
    var data = null;
    try {
      data = await resp.json();
    } catch (_err) {
      data = null;
    }
    if (!resp.ok) {
      throw new Error((data && data.error) || ("Request failed (" + resp.status + ")"));
    }
    return data;
  }

  function updateThemeButtonIcon() {
    var btn = document.getElementById("themeToggleBtn");
    if (!btn || !window.BackTraceTheme) return;
    var current = window.BackTraceTheme.get();
    clearEl(btn);
    btn.appendChild(svgIcon(current === "dark" ? "sun" : "moon"));
    btn.setAttribute("aria-label", current === "dark" ? "Switch to light theme" : "Switch to dark theme");
  }

  function updateSidebarStatus() {
    if (!state.data) return;
    var totals = state.data.totals || {};
    var conn = state.data.connection || {};
    var dot = document.getElementById("sidebarStatusDot");
    var txt = document.getElementById("sidebarStatusText");
    if (!dot || !txt) return;
    var indexed = Number(totals.entry_count || 0) > 0;
    dot.className = "status-dot " + (indexed ? "dot-ok" : "dot-warn");
    if (conn.bind_mode === "network") {
      txt.textContent = indexed ? "LAN / Tailscale Ready" : "Network Ready (Empty)";
    } else {
      txt.textContent = indexed ? "PC Local & Indexed" : "PC Local (Add Folder)";
    }
  }

  async function refreshBootstrap(keepActiveResults) {
    var data = await apiFetch("/api/bootstrap");
    state.data = data;
    if (!keepActiveResults) {
      state.activeResults = data.latest_search && data.latest_search.matches && data.latest_search.matches.length
        ? data.latest_search
        : null;
      state.finderQuery = (data.latest_search && data.latest_search.query_text) || "";
    }
    updateSidebarStatus();
    renderView();
  }

  function navigate(viewName) {
    if (!VIEW_META[viewName]) return;
    state.view = viewName;
    document.querySelectorAll(".nav-item, .mob-item").forEach(function (btn) {
      var active = btn.getAttribute("data-view") === viewName;
      btn.classList.toggle("active", active);
      if (active) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    var meta = VIEW_META[viewName];
    document.getElementById("pageTitle").textContent = meta.title;
    document.getElementById("pageSubtitle").textContent = meta.subtitle;

    var shell = document.getElementById("appShell");
    shell.classList.remove("mobile-open");
    document.getElementById("sidebarScrim").classList.add("hidden");
    renderView();
  }

  async function runDemoQuery(queryId) {
    try {
      var res = await apiFetch("/api/demo/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: queryId })
      });
      state.activeResults = res;
      state.finderQuery = res.query_text || "";
      if (queryId === "demo-screenshot") {
        state.selectedFile = null;
        state.selectedPreviewUrl = "/api/demo/probe-image?ts=" + Date.now();
      } else {
        state.selectedFile = null;
        state.selectedPreviewUrl = "";
      }
      await refreshBootstrap(true);
      showToast("Matched " + res.match_count + " source(s) in " + res.total_scanned + " items.", "ok");
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  async function runSourceSearch(queryText, fileObj) {
    if (!fileObj && !String(queryText || "").trim()) {
      showToast("Drop a screenshot or enter a text clue first.", "err");
      return;
    }
    state.finderQuery = String(queryText || "");
    try {
      var res;
      if (fileObj) {
        var fd = new FormData();
        fd.append("image", fileObj);
        if (String(queryText || "").trim()) {
          fd.append("query", String(queryText).trim());
        }
        res = await apiFetch("/api/find", { method: "POST", body: fd });
      } else {
        res = await apiFetch("/api/find", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ query: String(queryText).trim() })
        });
      }
      state.activeResults = res;
      await refreshBootstrap(true);
      showToast("Found " + res.match_count + " source match(es).", "ok");
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  function buildMatchCard(m) {
    var hasThumb = Boolean(m.thumb_url);
    var card = el("article", "match-card" + (hasThumb ? "" : " no-thumb"));

    var vis = el("div", "match-visual");
    if (hasThumb) {
      var img = document.createElement("img");
      img.className = "match-thumb";
      img.src = m.thumb_url;
      img.alt = (m.file_name || "Source") + " preview";
      img.loading = "lazy";
      vis.appendChild(img);
    } else {
      vis.appendChild(svgIcon(m.file_type || "text"));
    }
    card.appendChild(vis);

    var body = el("div", "match-body");
    var top = el("div", "match-top");
    var titleWrap = el("div");
    titleWrap.appendChild(el("div", "match-source", m.file_name || "Source file"));
    titleWrap.appendChild(el("div", "match-locator", "\u2192 " + (m.locator || "Match")));
    top.appendChild(titleWrap);

    var confVal = Number(m.confidence || 0);
    var tier = m.tier || (confVal >= 88 ? "exact" : confVal >= 62 ? "visual" : "partial");
    var badgeCls = tier === "exact" ? "badge-exact" : tier === "visual" ? "badge-visual" : tier === "text" ? "badge-text" : "badge-partial";
    top.appendChild(el("span", "badge " + badgeCls, m.badge || (Math.round(m.confidence || 0) + "% Match")));
    body.appendChild(top);

    if (m.match_reason) {
      body.appendChild(el("div", "match-reason", m.match_reason));
    }

    var snip = el("p", "match-snippet");
    if (Array.isArray(m.snippet_parts) && m.snippet_parts.length) {
      m.snippet_parts.forEach(function (part) {
        if (part.match) {
          snip.appendChild(el("mark", "hl", part.text));
        } else {
          snip.appendChild(document.createTextNode(part.text));
        }
      });
    } else {
      snip.textContent = m.snippet || "";
    }
    body.appendChild(snip);

    var foot = el("div", "match-foot");
    var meterWrap = el("div", "meter-wrap");
    var prog = document.createElement("progress");
    prog.className = "meter" + (tier === "exact" ? " meter-exact" : tier === "partial" ? " meter-partial" : "");
    prog.max = 100;
    prog.value = Math.max(0, Math.min(100, Math.round(Number(m.confidence || 0))));
    prog.setAttribute("aria-label", "Match confidence " + prog.value + " percent");
    meterWrap.appendChild(prog);
    meterWrap.appendChild(el("span", "mono muted", prog.value + "%"));
    foot.appendChild(meterWrap);

    var actions = el("div", "row-wrap");
    if (m.file_type) {
      actions.appendChild(el("span", "badge badge-accent", String(m.file_type).toUpperCase()));
    }
    if (m.download_url) {
      var dl = el("a", "btn btn-sm", "Download File");
      dl.href = m.download_url;
      dl.setAttribute("download", m.file_name || "source");
      dl.insertBefore(svgIcon("download"), dl.firstChild);
      actions.appendChild(dl);
    }
    foot.appendChild(actions);

    body.appendChild(foot);
    card.appendChild(body);
    return card;
  }

  function buildFinderBox(opts) {
    var box = el("section", "card");
    var head = el("div", "card-header");
    var hLeft = el("div");
    hLeft.appendChild(el("h2", "card-title", opts.title || "Reverse-Screenshot Finder"));
    hLeft.appendChild(el("p", "card-desc", opts.desc || "Drop a screenshot/photo or paste any phrase from it. Nothing leaves your PC."));
    head.appendChild(hLeft);
    box.appendChild(head);

    var fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = "image/png,image/jpeg,image/webp,image/bmp";
    fileInput.className = "file-input-hidden";
    fileInput.id = opts.compact ? "dashFileInput" : "findFileInput";

    var drop = el("div", "drop-zone");
    drop.setAttribute("role", "button");
    drop.setAttribute("tabindex", "0");
    drop.setAttribute("aria-label", "Drop screenshot image or click to choose file");
    var dIcon = el("div", "drop-icon");
    dIcon.appendChild(svgIcon("upload"));
    drop.appendChild(dIcon);
    drop.appendChild(el("p", "drop-title", "Drop screenshot or photo here"));
    drop.appendChild(el("p", "drop-hint", "PNG, JPG, WEBP up to 10 MB \u2022 Matches resized & cropped images"));

    function setChosenFile(file) {
      if (!file) return;
      state.selectedFile = file;
      try {
        if (state.selectedPreviewUrl && state.selectedPreviewUrl.indexOf("blob:") === 0) {
          URL.revokeObjectURL(state.selectedPreviewUrl);
        }
        state.selectedPreviewUrl = URL.createObjectURL(file);
      } catch (_err) {
        state.selectedPreviewUrl = "";
      }
      renderView();
    }

    drop.addEventListener("click", function () { fileInput.click(); });
    drop.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        fileInput.click();
      }
    });
    drop.addEventListener("dragover", function (ev) {
      ev.preventDefault();
      drop.classList.add("drag-over");
    });
    drop.addEventListener("dragleave", function () {
      drop.classList.remove("drag-over");
    });
    drop.addEventListener("drop", function (ev) {
      ev.preventDefault();
      drop.classList.remove("drag-over");
      if (ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0]) {
        setChosenFile(ev.dataTransfer.files[0]);
      }
    });
    fileInput.addEventListener("change", function () {
      if (fileInput.files && fileInput.files[0]) {
        setChosenFile(fileInput.files[0]);
      }
    });

    box.appendChild(fileInput);
    box.appendChild(drop);

    if (state.selectedFile || state.selectedPreviewUrl) {
      var prev = el("div", "preview-strip");
      prev.classList.add("mt-12");
      if (state.selectedPreviewUrl) {
        var pImg = document.createElement("img");
        pImg.className = "preview-thumb";
        pImg.src = state.selectedPreviewUrl;
        pImg.alt = "Selected screenshot preview";
        prev.appendChild(pImg);
      }
      var pMeta = el("div", "list-item-main");
      pMeta.appendChild(el("div", "list-item-title", state.selectedFile ? state.selectedFile.name : "Demo Cropped Handshake Screenshot.jpg"));
      pMeta.appendChild(el("div", "list-item-sub", state.selectedFile ? formatBytes(state.selectedFile.size) + " ready to match" : "Realistic cropped & compressed probe image"));
      prev.appendChild(pMeta);
      var clrBtn = el("button", "btn btn-sm", "Clear");
      clrBtn.type = "button";
      clrBtn.addEventListener("click", function () {
        state.selectedFile = null;
        if (state.selectedPreviewUrl.indexOf("blob:") === 0) URL.revokeObjectURL(state.selectedPreviewUrl);
        state.selectedPreviewUrl = "";
        renderView();
      });
      prev.appendChild(clrBtn);
      box.appendChild(prev);
    }

    var bar = el("div", "search-bar-row");
    var txtInput = document.createElement("input");
    txtInput.type = "text";
    txtInput.className = "text-input";
    txtInput.placeholder = "Paste text from screenshot...";
    txtInput.setAttribute("aria-label", "Text snippet from screenshot");
    txtInput.value = state.finderQuery;
    txtInput.addEventListener("input", function () { state.finderQuery = txtInput.value; });

    var goBtn = el("button", "btn btn-primary", "Find Source");
    goBtn.type = "button";
    goBtn.addEventListener("click", function () {
      runSourceSearch(txtInput.value, state.selectedFile);
    });
    txtInput.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") {
        runSourceSearch(txtInput.value, state.selectedFile);
      }
    });
    bar.appendChild(txtInput);
    bar.appendChild(goBtn);
    box.appendChild(bar);
    if (state.data && state.data.capabilities && !state.data.capabilities.ocr_available) {
      box.appendChild(el("p", "muted", "OCR unavailable: screenshots can be matched visually, but text inside them is not read. Install Tesseract OCR, add its executable to PATH, and restart BackTrace; or paste visible words above."));
    }

    var demos = (state.data && state.data.demo_queries) || [];
    if (demos.length) {
      var chipRow = el("div", "chip-row");
      chipRow.appendChild(el("span", "muted mono", "Try:"));
      demos.forEach(function (dq) {
        var cBtn = el("button", "chip-btn", dq.label);
        cBtn.type = "button";
        cBtn.addEventListener("click", function () { runDemoQuery(dq.id); });
        chipRow.appendChild(cBtn);
      });
      box.appendChild(chipRow);
    }

    return box;
  }

  function buildResultsPanel(titleText) {
    var panel = el("section", "card");
    var res = state.activeResults;
    var head = el("div", "card-header");
    var hLeft = el("div");
    hLeft.appendChild(el("h2", "card-title", titleText || "Ranked Source Matches"));
    if (res && res.query_label) {
      hLeft.appendChild(el("p", "card-desc", "Query: " + res.query_label + (res.query_kind ? " \u2022 " + res.query_kind.toUpperCase() : "")));
    } else {
      hLeft.appendChild(el("p", "card-desc", "Exact page, slide, section, or timestamp matches appear here."));
    }
    head.appendChild(hLeft);
    if (res && res.matches && res.matches.length) {
      head.appendChild(el("span", "badge badge-ok", res.matches.length + " ranked"));
    }
    panel.appendChild(head);
    panel.appendChild(el("p", "muted", "Similarity scores are ranking evidence, not probabilities or proof of an exact source."));
    if (res && Array.isArray(res.notices)) {
      res.notices.forEach(function (notice) { panel.appendChild(el("p", "muted", notice)); });
    }

    if (res && res.matches && res.matches.length) {
      var list = el("div", "match-list");
      res.matches.forEach(function (m) {
        list.appendChild(buildMatchCard(m));
      });
      panel.appendChild(list);
    } else if (res) {
      var noMatch = el("div", "empty-state");
      noMatch.appendChild(el("h3", "", "No source matched the evidence floor"));
      noMatch.appendChild(el("p", "", "Try a sharper or wider crop, paste visible words, or index additional folders."));
      panel.appendChild(noMatch);
    } else {
      var empty = el("div", "empty-state");
      empty.appendChild(el("h3", "", "Ready to trace your screenshots"));
      empty.appendChild(el("p", "", "Load the fictional Demo Study Library or index a PC folder to see ranked matches."));
      var loadBtn = el("button", "btn btn-primary btn-sm", "Load Demo Library");
      loadBtn.type = "button";
      loadBtn.addEventListener("click", handleLoadDemo);
      empty.appendChild(loadBtn);
      panel.appendChild(empty);
    }
    return panel;
  }

  async function handleLoadDemo() {
    try {
      var res = await apiFetch("/api/demo/load", { method: "POST" });
      await refreshBootstrap(false);
      showToast(res.summary || "Demo library loaded.", "ok");
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  function renderDashboard(mount) {
    var totals = state.data.totals || {};
    var conn = state.data.connection || {};
    var byType = totals.by_type || {};

    if (conn.is_host && !(state.data.folders || []).some(function (folder) { return !folder.is_demo; })) {
      var welcome = el("section", "card stack");
      welcome.appendChild(el("h2", "card-title", "Start with your own library"));
      welcome.appendChild(el("p", "card-desc", "BackTrace can search only folders you've added. Try the fictional demo, or choose your study and work folders to find your own screenshots. Your files remain on your PC."));
      var indexBtn = el("button", "btn btn-primary", "Add my folders");
      indexBtn.type = "button";
      indexBtn.addEventListener("click", function () { navigate("folders"); });
      welcome.appendChild(indexBtn);
      mount.appendChild(welcome);
    }

    var kpis = el("div", "kpi-grid");
    var k1 = el("div", "card kpi-card");
    var k1h = el("div", "kpi-head");
    k1h.appendChild(el("span", "kpi-label", "PC Connection"));
    k1h.appendChild(el("span", "badge " + (totals.folder_count ? "badge-ok" : "badge-warn"), totals.folder_count ? "Indexed" : "Standby"));
    k1.appendChild(k1h);
    k1.appendChild(el("div", "kpi-value", conn.bind_mode === "network" ? "LAN / Mesh" : "Local Ready"));
    k1.appendChild(el("div", "kpi-sub", (totals.folder_count || 0) + " watch folder(s) active"));
    kpis.appendChild(k1);

    var k2 = el("div", "card kpi-card");
    k2.appendChild(el("span", "kpi-label", "Searchable Items"));
    k2.appendChild(el("div", "kpi-value", String(totals.entry_count || 0)));
    var pdfCnt = (byType.pdf && byType.pdf.entries) || 0;
    var pptCnt = (byType.pptx && byType.pptx.entries) || 0;
    k2.appendChild(el("div", "kpi-sub", pdfCnt + " PDF pages \u2022 " + pptCnt + " slides \u2022 " + (totals.file_count || 0) + " files"));
    kpis.appendChild(k2);

    var k3 = el("div", "card kpi-card");
    k3.appendChild(el("span", "kpi-label", "Visual Fingerprints"));
    k3.appendChild(el("div", "kpi-value", String(totals.visual_count || 0)));
    k3.appendChild(el("div", "kpi-sub", "64-bit dHash + 4\u00d74 tile signatures"));
    kpis.appendChild(k3);

    var k4 = el("div", "card kpi-card");
    k4.appendChild(el("span", "kpi-label", "Recent Matches"));
    k4.appendChild(el("div", "kpi-value", String(totals.search_count || 0)));
    k4.appendChild(el("div", "kpi-sub", "Last scan: " + formatDateShort(totals.last_indexed_at)));
    kpis.appendChild(k4);
    mount.appendChild(kpis);

    var split = el("div", "dash-split");
    split.appendChild(buildResultsPanel("Latest Ranked Matches"));

    var right = el("div", "stack");
    right.appendChild(buildFinderBox({
      compact: true,
      title: "Quick Reverse Search",
      desc: "Drop a screenshot or click a Demo probe to trace the source."
    }));

    var histCard = el("section", "card");
    var hh = el("div", "card-header");
    hh.appendChild(el("h2", "card-title", "Recent Match History"));
    var seeAll = el("button", "btn btn-sm", "Activity");
    seeAll.type = "button";
    seeAll.addEventListener("click", function () { navigate("activity"); });
    hh.appendChild(seeAll);
    histCard.appendChild(hh);

    var hist = (state.data.history || []).slice(0, 4);
    if (hist.length) {
      var hStack = el("div", "stack");
      hist.forEach(function (h) {
        var row = el("div", "list-item");
        var main = el("div", "list-item-main");
        main.appendChild(el("div", "list-item-title", h.query_label));
        main.appendChild(el("div", "list-item-sub", (h.top_match_title || "No match") + (h.top_match_locator ? " \u2192 " + h.top_match_locator : "")));
        row.appendChild(main);
        row.appendChild(el("span", "badge badge-ok", Math.round(Number(h.top_confidence || 0)) + "%"));
        hStack.appendChild(row);
      });
      histCard.appendChild(hStack);
    } else {
      histCard.appendChild(el("p", "muted", "No searches yet."));
    }
    right.appendChild(histCard);
    split.appendChild(right);
    mount.appendChild(split);
  }

  function renderFindView(mount) {
    mount.appendChild(buildFinderBox({
      compact: false,
      title: "Drop a Screenshot or Paste Text",
      desc: "Combines perceptual visual matching (dHash, aHash, 4\u00d74 tiles) with BM25 text ranking locally."
    }));
    mount.appendChild(buildResultsPanel("Source Matches"));
  }

  function renderSearchView(mount) {
    var card = el("section", "card");
    var head = el("div", "card-header");
    head.appendChild(el("h2", "card-title", "Search Everything Indexed"));
    card.appendChild(head);

    var row = el("div", "search-bar-row");
    var input = document.createElement("input");
    input.type = "search";
    input.className = "text-input";
    input.value = state.universalQuery;
    input.placeholder = "Search PDF pages, slides, notes, filenames, or folders...";
    var btn = el("button", "btn btn-primary", "Search");
    btn.type = "button";

    async function doSearch() {
      state.universalQuery = input.value.trim();
      try {
        state.universalResults = await apiFetch("/api/search?q=" + encodeURIComponent(state.universalQuery));
        renderView();
      } catch (err) {
        showToast(err.message, "err");
      }
    }
    btn.addEventListener("click", doSearch);
    input.addEventListener("keydown", function (ev) { if (ev.key === "Enter") doSearch(); });
    row.appendChild(input);
    row.appendChild(btn);
    card.appendChild(row);
    mount.appendChild(card);

    var ur = state.universalResults;
    if (ur && ur.matches && ur.matches.length) {
      var resCard = el("section", "card");
      resCard.appendChild(el("h3", "card-title", "Content Matches (" + ur.matches.length + ")"));
      var mList = el("div", "match-list");
      ur.matches.forEach(function (m) { mList.appendChild(buildMatchCard(m)); });
      resCard.appendChild(mList);
      mount.appendChild(resCard);
    }
    if (ur && ur.files && ur.files.length) {
      var filesCard = el("section", "card");
      filesCard.appendChild(el("h3", "card-title", "Matching Files (" + ur.files.length + ")"));
      var filesGrid = el("div", "lib-grid");
      ur.files.forEach(function (file) { filesGrid.appendChild(buildLibraryCard(file)); });
      filesCard.appendChild(filesGrid);
      mount.appendChild(filesCard);
    }
    if (ur && ur.folders && ur.folders.length) {
      var foldersCard = el("section", "card");
      foldersCard.appendChild(el("h3", "card-title", "Matching Watch Folders (" + ur.folders.length + ")"));
      ur.folders.forEach(function (folder) {
        var note = el("div", "list-item");
        note.appendChild(el("p", "list-item-title", folder.label));
        var open = el("button", "btn btn-sm", "Manage Watch Folders");
        open.type = "button";
        open.addEventListener("click", function () { navigate("folders"); });
        note.appendChild(open);
        foldersCard.appendChild(note);
      });
      mount.appendChild(foldersCard);
    }
    if (ur && !(ur.matches || []).length && !(ur.files || []).length && !(ur.folders || []).length) {
      var empty = el("div", "empty-state");
      empty.appendChild(el("h3", "", "No matching entries"));
      empty.appendChild(el("p", "", "Try shorter keywords such as handshake, sliding window, or OSPF."));
      mount.appendChild(empty);
    }
  }

  function buildLibraryCard(fi) {
    var fc = el("article", "lib-card");
    var tbox = el("div", "lib-thumb-box");
    if (fi.preview_thumb) {
      var im = document.createElement("img");
      im.src = "/api/thumbs/" + fi.preview_thumb;
      im.alt = fi.file_name + " thumbnail";
      im.loading = "lazy";
      tbox.appendChild(im);
    } else {
      tbox.appendChild(svgIcon(fi.file_type || "text"));
    }
    fc.appendChild(tbox);
    fc.appendChild(el("div", "list-item-title", fi.file_name));
    fc.appendChild(el("div", "list-item-sub", fi.entry_count + " item(s) \u2022 " + formatBytes(fi.size_bytes)));
    var foot = el("div", "row-wrap");
    foot.appendChild(el("span", "badge badge-accent", String(fi.file_type || "").toUpperCase()));
    if (fi.has_visual) foot.appendChild(el("span", "badge badge-ok", "Visual Hash"));
    var dl = el("a", "btn btn-sm", "Download");
    dl.href = "/api/files/" + fi.id + "/download";
    dl.setAttribute("download", fi.file_name);
    foot.appendChild(dl);
    fc.appendChild(foot);
    return fc;
  }

  function renderLibraryView(mount) {
    var pageSize = 60;
    var card = el("section", "card");
    var head = el("div", "card-header");
    var hLeft = el("div");
    hLeft.appendChild(el("h2", "card-title", "Indexed Library (" + Number((state.data.totals || {}).file_count || 0) + " files)"));
    hLeft.appendChild(el("p", "card-desc", "Filter or search the full library. Browse files 60 at a time and download authorized originals."));
    head.appendChild(hLeft);
    var filters = [
      { key: "", label: "All" },
      { key: "pdf", label: "PDF" },
      { key: "docx", label: "DOCX" },
      { key: "pptx", label: "PPTX" },
      { key: "text", label: "MD/TXT" },
      { key: "html", label: "HTML" },
      { key: "image", label: "Images" },
      { key: "video", label: "Videos" }
    ];
    var chips = el("div", "row-wrap");
    filters.forEach(function (f) {
      var b = el("button", "chip-btn" + (state.libraryFilter === f.key ? " active" : ""), f.label);
      b.type = "button";
      b.addEventListener("click", function () {
        state.libraryFilter = f.key;
        state.libraryQuery = search.value.trim();
        state.libraryOffset = 0;
        renderView();
      });
      chips.appendChild(b);
    });
    head.appendChild(chips);
    card.appendChild(head);
    var bar = el("div", "search-bar-row");
    var search = document.createElement("input");
    search.type = "search";
    search.className = "text-input";
    search.placeholder = "Search file names and paths...";
    search.setAttribute("aria-label", "Search indexed files");
    search.value = state.libraryQuery;
    function submitSearch() {
      state.libraryQuery = search.value.trim();
      state.libraryOffset = 0;
      renderView();
    }
    var searchButton = el("button", "btn btn-primary", "Search files");
    searchButton.type = "button";
    searchButton.addEventListener("click", submitSearch);
    search.addEventListener("keydown", function (event) { if (event.key === "Enter") submitSearch(); });
    bar.appendChild(search);
    bar.appendChild(searchButton);
    card.appendChild(bar);
    var results = el("div", "stack");
    results.setAttribute("aria-live", "polite");
    results.appendChild(el("p", "muted", "Loading indexed files..."));
    card.appendChild(results);
    mount.appendChild(card);
    var offset = state.libraryOffset;
    var path = "/api/files?limit=" + pageSize + "&offset=" + offset +
      "&file_type=" + encodeURIComponent(state.libraryFilter) + "&q=" + encodeURIComponent(state.libraryQuery);
    apiFetch(path).then(function (data) {
      if (!mount.contains(card)) return;
      clearEl(results);
      var files = data.files || [];
      if (!files.length) {
        var empty = el("div", "empty-state");
        empty.appendChild(el("h3", "", "No files in this view"));
        empty.appendChild(el("p", "", "Try another filter or add a watched folder."));
        results.appendChild(empty);
      } else {
        var grid = el("div", "lib-grid");
        files.forEach(function (file) { grid.appendChild(buildLibraryCard(file)); });
        results.appendChild(grid);
      }
      var nav = el("div", "row-wrap");
      nav.appendChild(el("span", "muted", files.length ? "Showing " + (offset + 1) + "–" + (offset + files.length) : "No results"));
      var prev = el("button", "btn btn-sm", "Previous");
      prev.type = "button";
      prev.disabled = offset === 0;
      prev.addEventListener("click", function () { state.libraryOffset = Math.max(0, offset - pageSize); renderView(); });
      var next = el("button", "btn btn-sm", "Next");
      next.type = "button";
      next.disabled = !data.has_more;
      next.addEventListener("click", function () { state.libraryOffset = offset + pageSize; renderView(); });
      nav.appendChild(prev);
      nav.appendChild(next);
      results.appendChild(nav);
    }).catch(function (err) {
      if (!mount.contains(card)) return;
      clearEl(results);
      results.appendChild(el("p", "muted", "Could not load library: " + err.message));
      var retry = el("button", "btn btn-sm", "Retry");
      retry.type = "button";
      retry.addEventListener("click", renderView);
      results.appendChild(retry);
    });
  }

  function renderFoldersView(mount) {
    var caps = state.data.capabilities || {};
    var folders = state.data.folders || [];

    var capCard = el("section", "card");
    capCard.appendChild(el("h2", "card-title", "Indexer Capabilities"));
    capCard.appendChild(el("p", "card-desc", "Optional tools degrade gracefully without interrupting document or screenshot indexing."));
    var capGrid = el("div", "cap-grid");
    var capItems = [
      ["PDF text (" + (caps.pdf_backend || "none") + ")", caps.pdf_available],
      ["PDF page rendering", caps.pdf_render_available],
      ["DOCX text / PPTX text & embedded pictures", true],
      ["Images (dHash/aHash/4\u00d74)", true],
      ["OpenCV Accelerators", caps.opencv_available],
      ["Video Frames (" + (caps.video_backend || "stub") + ")", caps.video_available],
      ["OCR (tesseract)", caps.ocr_available]
    ];
    capItems.forEach(function (pair) {
      capGrid.appendChild(el("span", "badge " + (pair[1] ? "badge-ok" : "badge-warn"), pair[0] + (pair[1] ? " Ready" : " Optional")));
    });
    capCard.appendChild(capGrid);
    mount.appendChild(capCard);

    if (state.data.connection && state.data.connection.is_host) {
      var addCard = el("section", "card");
      addCard.appendChild(el("h2", "card-title", "Add Authorized PC Folder"));
      addCard.appendChild(el("p", "card-desc", "Only explicit folders you add are scanned. Symlinks and path traversal are skipped automatically."));
      var row = el("div", "grid-2");
      var pGroup = el("div", "field-group");
      pGroup.appendChild(el("label", "field-label", "Folder path"));
      var pathIn = document.createElement("input");
      pathIn.type = "text";
      pathIn.className = "text-input";
      pathIn.placeholder = "e.g. C:\\Users\\You\\Documents\\Notes";
      pGroup.appendChild(pathIn);

      var lGroup = el("div", "field-group");
      lGroup.appendChild(el("label", "field-label", "Friendly label"));
      var labelIn = document.createElement("input");
      labelIn.type = "text";
      labelIn.className = "text-input";
      labelIn.placeholder = "e.g. Semester Notes";
      lGroup.appendChild(labelIn);

      row.appendChild(pGroup);
      row.appendChild(lGroup);
      addCard.appendChild(row);

      var actRow = el("div", "row-wrap");
      var addBtn = el("button", "btn btn-primary", "Add & Index Folder");
      addBtn.type = "button";
      addBtn.addEventListener("click", async function () {
        if (!pathIn.value.trim()) {
          showToast("Enter a folder path on this PC.", "err");
          return;
        }
        try {
          var res = await apiFetch("/api/folders", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ root_path: pathIn.value.trim(), label: labelIn.value.trim() })
          });
          await refreshBootstrap(true);
          showToast(res.index.summary || "Folder indexed.", "ok");
        } catch (err) {
          showToast(err.message, "err");
        }
      });
      var reAll = el("button", "btn", "Re-index All");
      reAll.type = "button";
      reAll.addEventListener("click", async function () {
        try {
          await apiFetch("/api/folders/reindex-all", { method: "POST" });
          await refreshBootstrap(true);
          showToast("Incremental re-index complete.", "ok");
        } catch (err) {
          showToast(err.message, "err");
        }
      });
      actRow.appendChild(addBtn);
      actRow.appendChild(reAll);
      addCard.appendChild(actRow);
      mount.appendChild(addCard);
    }

    var listCard = el("section", "card");
    listCard.appendChild(el("h2", "card-title", "Watched Folders (" + folders.length + ")"));
    if (!folders.length) {
      listCard.appendChild(el("p", "muted", "No watch folders yet. Load the Demo Library or add a folder above."));
    } else {
      var stack = el("div", "stack");
      folders.forEach(function (fo) {
        var item = el("div", "list-item");
        var main = el("div", "list-item-main");
        main.appendChild(el("div", "list-item-title", fo.label + (fo.is_demo ? " (Demo)" : "")));
        main.appendChild(el("div", "list-item-sub mono", fo.root_path));
        main.appendChild(el("div", "list-item-sub", fo.file_count + " file(s) \u2022 " + fo.entry_count + " item(s) \u2022 Updated " + formatDateShort(fo.last_indexed_at)));
        item.appendChild(main);

        var actions = el("div", "row-wrap");
        if (fo.status === "indexing" && fo.scan_state !== "active_here") {
          actions.appendChild(el("span", "badge badge-warn", "Scan status unconfirmed"));
          main.appendChild(el("p", "muted", "A scan may have been interrupted or may be running in another instance. Previous committed results remain available. If no other scan is active, re-index this folder."));
        } else if (fo.status === "indexing") {
          actions.appendChild(el("span", "badge badge-accent", "Indexing in this instance"));
        } else {
          actions.appendChild(el("span", "badge " + (fo.status === "ready" ? "badge-ok" : "badge-warn"), fo.status));
        }
        var rBtn = el("button", "btn btn-sm", "Re-index");
        rBtn.type = "button";
        rBtn.addEventListener("click", async function () {
          try {
            var r = await apiFetch("/api/folders/" + fo.id + "/reindex", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ force: false })
            });
            await refreshBootstrap(true);
            showToast(r.index.summary, "ok");
          } catch (err) {
            showToast(err.message, "err");
          }
        });
        var dBtn = el("button", "btn btn-sm btn-danger", "Remove");
        dBtn.type = "button";
        dBtn.addEventListener("click", async function () {
          try {
            await apiFetch("/api/folders/" + fo.id, { method: "DELETE" });
            await refreshBootstrap(false);
            showToast("Removed watch folder.", "ok");
          } catch (err) {
            showToast(err.message, "err");
          }
        });
        actions.appendChild(rBtn);
        actions.appendChild(dBtn);
        item.appendChild(actions);
        stack.appendChild(item);
      });
      listCard.appendChild(stack);
    }
    mount.appendChild(listCard);
  }

  function renderDevicesView(mount) {
    var conn = state.data.connection || {};
    var devices = state.data.devices || [];

    var pairCard = el("section", "card");
    var head = el("div", "card-header");
    var hLeft = el("div");
    hLeft.appendChild(el("h2", "card-title", "PC Host & Tailscale / LAN Pairing"));
    hLeft.appendChild(el("p", "card-desc", "Loopback 127.0.0.1 is default. Launch with --host 0.0.0.0 to enable PIN-gated phone pairing."));
    head.appendChild(hLeft);
    head.appendChild(el("span", "badge " + (conn.bind_mode === "network" ? "badge-ok" : "badge-info"), conn.bind_mode === "network" ? "Pairing Active" : "Loopback Only"));
    pairCard.appendChild(head);

    if (conn.is_host && conn.pairing_pin) {
      var pinRow = el("div", "row-wrap");
      pinRow.appendChild(el("span", "pin-display", conn.pairing_pin));
      var rotBtn = el("button", "btn btn-sm", "Rotate PIN");
      rotBtn.type = "button";
      rotBtn.addEventListener("click", async function () {
        try {
          await apiFetch("/api/devices/rotate-pin", { method: "POST" });
          await refreshBootstrap(true);
          showToast("Issued a fresh 6-digit PIN.", "ok");
        } catch (err) {
          showToast(err.message, "err");
        }
      });
      pinRow.appendChild(rotBtn);
      pairCard.appendChild(pinRow);
    }

    if (conn.access_urls && conn.access_urls.length) {
      var urlList = el("div", "stack");
      conn.access_urls.forEach(function (u) {
        var row = el("div", "list-item");
        row.appendChild(el("div", "list-item-title", u.label));
        row.appendChild(el("span", "mono", u.url));
        urlList.appendChild(row);
      });
      pairCard.appendChild(urlList);
    } else {
      pairCard.appendChild(el("p", "muted", "To pair your phone safely over Tailscale or home Wi-Fi, run: python -m backtrace web --host 0.0.0.0"));
    }

    var offRow = el("div", "row-wrap");
    var expBtn = el("a", "btn btn-primary btn-sm", "Export Offline Compact Index (JSON)");
    expBtn.href = "/api/export/offline-index";
    expBtn.setAttribute("download", "backtrace-offline-index.json");
    offRow.appendChild(expBtn);
    offRow.appendChild(el("span", "muted", "Excerpt export searches only titles and snippets, not complete document text. Both exports include visual fingerprints and private metadata, but no original file bodies."));
    var fullBtn = el("button", "btn btn-sm", "Export full indexed text (JSON)");
    fullBtn.type = "button";
    fullBtn.addEventListener("click", function () {
      if (window.confirm("Export extracted document text as readable JSON? It may contain private or sensitive content. Keep the file private.")) {
        var link = document.createElement("a");
        link.href = "/api/export/offline-index?include_text=1";
        link.download = "backtrace-offline-full-text.json";
        link.click();
      }
    });
    offRow.appendChild(fullBtn);
    pairCard.appendChild(offRow);
    mount.appendChild(pairCard);

    var devCard = el("section", "card");
    devCard.appendChild(el("h2", "card-title", "Paired Devices (" + devices.length + ")"));
    if (!devices.length) {
      devCard.appendChild(el("p", "muted", "No remote devices paired yet."));
    } else {
      var dStack = el("div", "stack");
      devices.forEach(function (d) {
        var row = el("div", "list-item");
        var main = el("div", "list-item-main");
        main.appendChild(el("div", "list-item-title", d.name));
        main.appendChild(el("div", "list-item-sub", d.connection_mode.toUpperCase() + " \u2022 Last seen " + formatDateShort(d.last_seen_at)));
        row.appendChild(main);
        if (d.revoked) {
          row.appendChild(el("span", "badge badge-err", "Revoked"));
        } else {
          row.appendChild(el("span", "badge badge-ok", "Connected"));
          var rev = el("button", "btn btn-sm btn-danger", "Revoke");
          rev.type = "button";
          rev.addEventListener("click", async function () {
            try {
              await apiFetch("/api/devices/" + d.id + "/revoke", { method: "POST" });
              await refreshBootstrap(true);
              showToast("Device revoked.", "ok");
            } catch (err) {
              showToast(err.message, "err");
            }
          });
          row.appendChild(rev);
        }
        dStack.appendChild(row);
      });
      devCard.appendChild(dStack);
    }
    mount.appendChild(devCard);
  }

  function renderActivityView(mount) {
    var history = state.data.history || [];
    var activity = state.data.activity || [];

    var expCard = el("section", "card");
    var head = el("div", "card-header");
    head.appendChild(el("h2", "card-title", "Match History & Exports"));
    var act = el("div", "row-wrap");
    ["json", "csv", "md", "html"].forEach(function (fmt) {
      var a = el("a", "btn btn-sm", "Export " + fmt.toUpperCase());
      a.href = "/api/export/report?format=" + fmt;
      a.setAttribute("download", "backtrace-report." + fmt);
      act.appendChild(a);
    });
    var clr = el("button", "btn btn-sm btn-danger", "Clear History");
    clr.type = "button";
    clr.addEventListener("click", async function () {
      try {
        await apiFetch("/api/history/clear", { method: "POST" });
        await refreshBootstrap(false);
        showToast("Search history cleared.", "ok");
      } catch (err) {
        showToast(err.message, "err");
      }
    });
    act.appendChild(clr);
    head.appendChild(act);
    expCard.appendChild(head);

    if (!history.length) {
      expCard.appendChild(el("p", "muted", "No search history recorded yet."));
    } else {
      var wrap = el("div", "table-wrap");
      var tbl = el("table", "data-table");
      var thead = document.createElement("thead");
      var htr = document.createElement("tr");
      ["Time", "Type", "Query", "Top Match", "Confidence"].forEach(function (lbl) {
        htr.appendChild(el("th", "", lbl));
      });
      thead.appendChild(htr);
      tbl.appendChild(thead);
      var tbody = document.createElement("tbody");
      history.forEach(function (h) {
        var tr = document.createElement("tr");
        tr.appendChild(el("td", "muted", formatDateShort(h.created_at)));
        tr.appendChild(el("td", "", h.query_kind.toUpperCase()));
        tr.appendChild(el("td", "", h.query_label));
        tr.appendChild(el("td", "", (h.top_match_title || "\u2014") + (h.top_match_locator ? " \u2192 " + h.top_match_locator : "")));
        var ctd = document.createElement("td");
        ctd.appendChild(el("span", "badge badge-ok", Math.round(Number(h.top_confidence || 0)) + "%"));
        tr.appendChild(ctd);
        tbody.appendChild(tr);
      });
      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      expCard.appendChild(wrap);
    }
    mount.appendChild(expCard);

    var logCard = el("section", "card");
    logCard.appendChild(el("h2", "card-title", "System Activity Log"));
    var lStack = el("div", "stack");
    activity.slice(0, 20).forEach(function (a) {
      var row = el("div", "list-item");
      var main = el("div", "list-item-main");
      main.appendChild(el("div", "list-item-title", a.title));
      main.appendChild(el("div", "list-item-sub", a.detail));
      row.appendChild(main);
      row.appendChild(el("span", "muted mono", formatDateShort(a.created_at)));
      lStack.appendChild(row);
    });
    logCard.appendChild(lStack);
    mount.appendChild(logCard);
  }

  function renderSettingsView(mount) {
    var settings = state.data.settings || {};
    var card = el("section", "card");
    card.appendChild(el("h2", "card-title", "Matching & Indexing Preferences"));
    var grid = el("div", "grid-2");

    var vwGrp = el("div", "field-group");
    vwGrp.appendChild(el("label", "field-label", "Visual match weight (0.0 – 1.0)"));
    var vwIn = document.createElement("input");
    vwIn.type = "number";
    vwIn.step = "0.05";
    vwIn.min = "0";
    vwIn.max = "1";
    vwIn.className = "text-input";
    vwIn.value = String(settings.visual_weight ?? 0.65);
    vwGrp.appendChild(vwIn);

    var vidGrp = el("div", "field-group");
    vidGrp.appendChild(el("label", "field-label", "Video sample interval (seconds)"));
    var vidIn = document.createElement("input");
    vidIn.type = "number";
    vidIn.min = "2";
    vidIn.max = "120";
    vidIn.className = "text-input";
    vidIn.value = String(settings.video_interval_seconds ?? 10);
    vidGrp.appendChild(vidIn);

    grid.appendChild(vwGrp);
    grid.appendChild(vidGrp);
    card.appendChild(grid);

    var row = el("div", "row-wrap");
    var saveBtn = el("button", "btn btn-primary", "Save Settings");
    saveBtn.type = "button";
    saveBtn.addEventListener("click", async function () {
      try {
        await apiFetch("/api/settings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            visual_weight: Number(vwIn.value),
            video_interval_seconds: Number(vidIn.value)
          })
        });
        await refreshBootstrap(true);
        showToast("Settings saved.", "ok");
      } catch (err) {
        showToast(err.message, "err");
      }
    });
    var themeBtn = el("button", "btn", "Toggle Light / Dark Theme");
    themeBtn.type = "button";
    themeBtn.addEventListener("click", function () {
      if (window.BackTraceTheme) window.BackTraceTheme.toggle();
      updateThemeButtonIcon();
    });
    row.appendChild(saveBtn);
    row.appendChild(themeBtn);
    card.appendChild(row);
    mount.appendChild(card);

    var demoCard = el("section", "card");
    demoCard.appendChild(el("h2", "card-title", "Demo Study Library"));
    demoCard.appendChild(el("p", "card-desc", "Generates fictional networking PDF, DOCX, PPTX, Markdown, lecture frame, and cropped screenshot."));
    var dRow = el("div", "row-wrap");
    var loadBtn = el("button", "btn btn-primary btn-sm", "Reload Demo Library");
    loadBtn.type = "button";
    loadBtn.addEventListener("click", handleLoadDemo);
    var clrBtn = el("button", "btn btn-danger btn-sm", "Remove Demo Data");
    clrBtn.type = "button";
    clrBtn.addEventListener("click", async function () {
      try {
        await apiFetch("/api/demo/clear", { method: "POST" });
        await refreshBootstrap(false);
        showToast("Removed demo library.", "ok");
      } catch (err) {
        showToast(err.message, "err");
      }
    });
    dRow.appendChild(loadBtn);
    dRow.appendChild(clrBtn);
    demoCard.appendChild(dRow);
    mount.appendChild(demoCard);
  }

  function renderView() {
    var mount = document.getElementById("viewMount");
    if (!mount || !state.data) return;
    clearEl(mount);
    if (state.view === "dashboard") renderDashboard(mount);
    else if (state.view === "find") renderFindView(mount);
    else if (state.view === "search") renderSearchView(mount);
    else if (state.view === "library") renderLibraryView(mount);
    else if (state.view === "folders") renderFoldersView(mount);
    else if (state.view === "devices") renderDevicesView(mount);
    else if (state.view === "activity") renderActivityView(mount);
    else if (state.view === "settings") renderSettingsView(mount);
  }

  // --- Command Palette ---

  function getCommands() {
    return [
      { label: "Go to Dashboard", group: "View", run: function () { navigate("dashboard"); } },
      { label: "Go to Find Source", group: "View", run: function () { navigate("find"); } },
      { label: "Go to Universal Search", group: "View", run: function () { navigate("search"); } },
      { label: "Go to Indexed Library", group: "View", run: function () { navigate("library"); } },
      { label: "Go to Watch Folders", group: "View", run: function () { navigate("folders"); } },
      { label: "Go to My Devices", group: "View", run: function () { navigate("devices"); } },
      { label: "Go to Activity", group: "View", run: function () { navigate("activity"); } },
      { label: "Go to Settings", group: "View", run: function () { navigate("settings"); } },
      { label: "Run Demo: Cropped Handshake Screenshot", group: "Demo", run: function () { navigate("find"); runDemoQuery("demo-screenshot"); } },
      { label: "Run Demo: TCP three-way handshake diagram", group: "Demo", run: function () { navigate("find"); runDemoQuery("demo-tcp"); } },
      { label: "Run Demo: Sliding window congestion control", group: "Demo", run: function () { navigate("find"); runDemoQuery("demo-window"); } },
      { label: "Toggle Light / Dark Theme", group: "Action", run: function () { if (window.BackTraceTheme) window.BackTraceTheme.toggle(); updateThemeButtonIcon(); } },
      { label: "Open How to Use Guide", group: "Help", run: function () { var g = document.getElementById("ag-guide-trigger"); if (g) g.click(); } }
    ];
  }

  function renderCmdList() {
    var input = document.getElementById("cmdInput");
    var list = document.getElementById("cmdList");
    var q = (input.value || "").trim().toLowerCase();
    var filtered = getCommands().filter(function (c) {
      return !q || c.label.toLowerCase().indexOf(q) !== -1 || c.group.toLowerCase().indexOf(q) !== -1;
    });
    if (state.cmdIndex >= filtered.length) state.cmdIndex = 0;
    clearEl(list);
    filtered.forEach(function (cmd, idx) {
      var li = el("li", "cmd-item" + (idx === state.cmdIndex ? " selected" : ""));
      li.setAttribute("role", "option");
      li.appendChild(el("span", "", cmd.label));
      li.appendChild(el("span", "cmd-item-group", cmd.group));
      li.addEventListener("click", function () {
        document.getElementById("cmdDialog").close();
        cmd.run();
      });
      list.appendChild(li);
    });
    return filtered;
  }

  function openCmdPalette() {
    var dlg = document.getElementById("cmdDialog");
    var input = document.getElementById("cmdInput");
    input.value = "";
    state.cmdIndex = 0;
    renderCmdList();
    if (!dlg.open) dlg.showModal();
    input.focus();
  }

  function wireShell() {
    document.querySelectorAll(".nav-item, .mob-item").forEach(function (btn) {
      btn.addEventListener("click", function () {
        navigate(btn.getAttribute("data-view"));
      });
    });

    document.getElementById("sidebarToggleBtn").addEventListener("click", function () {
      document.getElementById("appShell").classList.toggle("sidebar-collapsed");
    });

    document.getElementById("mobileMenuBtn").addEventListener("click", function () {
      document.getElementById("appShell").classList.add("mobile-open");
      document.getElementById("sidebarScrim").classList.remove("hidden");
    });

    document.getElementById("sidebarScrim").addEventListener("click", function () {
      document.getElementById("appShell").classList.remove("mobile-open");
      document.getElementById("sidebarScrim").classList.add("hidden");
    });

    document.getElementById("themeToggleBtn").addEventListener("click", function () {
      if (window.BackTraceTheme) window.BackTraceTheme.toggle();
      updateThemeButtonIcon();
    });

    document.getElementById("topFindBtn").addEventListener("click", function () { navigate("find"); });
    document.getElementById("cmdPaletteBtn").addEventListener("click", openCmdPalette);

    var cmdDlg = document.getElementById("cmdDialog");
    var cmdInput = document.getElementById("cmdInput");
    cmdDlg.addEventListener("click", function (ev) { if (ev.target === cmdDlg) cmdDlg.close(); });
    cmdInput.addEventListener("input", function () { state.cmdIndex = 0; renderCmdList(); });
    cmdInput.addEventListener("keydown", function (ev) {
      var list = renderCmdList();
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        state.cmdIndex = (state.cmdIndex + 1) % Math.max(1, list.length);
        renderCmdList();
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        state.cmdIndex = (state.cmdIndex - 1 + Math.max(1, list.length)) % Math.max(1, list.length);
        renderCmdList();
      } else if (ev.key === "Enter" && list[state.cmdIndex]) {
        ev.preventDefault();
        cmdDlg.close();
        list[state.cmdIndex].run();
      }
    });

    document.addEventListener("keydown", function (ev) {
      var tag = (document.activeElement && document.activeElement.tagName) || "";
      var typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") {
        ev.preventDefault();
        openCmdPalette();
      } else if (ev.key === "/" && !typing && !cmdDlg.open) {
        ev.preventDefault();
        openCmdPalette();
      }
    });

    updateThemeButtonIcon();
  }

  document.addEventListener("DOMContentLoaded", function () {
    wireShell();
    refreshBootstrap(false).catch(function (err) {
      showToast("Failed to load BackTrace: " + err.message, "err");
    });
  });
})();
