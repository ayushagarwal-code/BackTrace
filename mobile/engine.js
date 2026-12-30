"use strict";

/* BackTrace Mobile v1.0.5 — on-device Canvas perceptual hashing (dHash/aHash + 4x4 RGB tiles) & BM25 text matcher. */

(function () {
  var STOPWORDS = new Set([
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "into", "about", "your", "when", "what", "which",
    "how", "can", "will", "not", "but", "page", "slide", "section", "pdf",
    "docx", "pptx", "png", "jpg", "jpeg", "webp", "mp4", "mkv", "file",
  ]);

  var MAX_INDEX_BYTES = 12 * 1024 * 1024;
  var ALLOWED_FILE_TYPES = new Set(["pdf", "pptx", "docx", "text", "html", "image", "video"]);

  function sanitizeText(val, maxLen) {
    if (val === null || val === undefined) return "";
    var s = String(val).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, " ").trim();
    return maxLen && s.length > maxLen ? s.slice(0, maxLen) : s;
  }

  function normalizeText(text) {
    return String(text || "").normalize("NFKC").toLowerCase();
  }

  function tokenize(text) {
    if (!text) return [];
    var matches = normalizeText(text).match(/[\p{L}\p{N}\p{M}]+/gu);
    if (!matches) return [];
    var out = [];
    for (var i = 0; i < matches.length; i++) {
      var tok = matches[i];
      if ((tok.length >= 2 || /[^\x00-\x7f]/.test(tok)) && !STOPWORDS.has(tok)) {
        out.push(tok);
      }
    }
    return out;
  }

  function popcount32(x) {
    var v = x >>> 0;
    v = v - ((v >>> 1) & 0x55555555);
    v = (v & 0x33333333) + ((v >>> 2) & 0x33333333);
    return (((v + (v >>> 4)) & 0x0f0f0f0f) * 0x01010101) >>> 24;
  }

  function hammingDistanceHex(hexA, hexB) {
    if (!hexA || !hexB || hexA.length !== hexB.length) return 64;
    var a = String(hexA).toLowerCase();
    var b = String(hexB).toLowerCase();
    if (!/^[0-9a-f]+$/.test(a) || !/^[0-9a-f]+$/.test(b)) return 64;
    var total = 0;
    for (var i = 0; i < a.length; i += 8) {
      var chunkA = parseInt(a.slice(i, i + 8), 16) >>> 0;
      var chunkB = parseInt(b.slice(i, i + 8), 16) >>> 0;
      total += popcount32((chunkA ^ chunkB) >>> 0);
    }
    return total;
  }

  function cosineSimilarity(vecA, vecB) {
    if (!Array.isArray(vecA) || !Array.isArray(vecB) || vecA.length === 0 || vecA.length !== vecB.length) {
      return 0;
    }
    var dot = 0;
    var normA = 0;
    var normB = 0;
    for (var i = 0; i < vecA.length; i++) {
      var a = Number(vecA[i]) || 0;
      var b = Number(vecB[i]) || 0;
      dot += a * b;
      normA += a * a;
      normB += b * b;
    }
    if (normA <= 1e-12 || normB <= 1e-12) return 0;
    return Math.max(0, Math.min(1, dot / Math.sqrt(normA * normB)));
  }

  function histogramSimilarity(histA, histB) {
    if (!Array.isArray(histA) || !Array.isArray(histB) || histA.length === 0 || histA.length !== histB.length) {
      return 0;
    }
    var inter = 0;
    for (var i = 0; i < histA.length; i++) {
      var a = Math.max(0, Number(histA[i]) || 0);
      var b = Math.max(0, Number(histB[i]) || 0);
      inter += Math.min(a, b);
    }
    return Math.max(0, Math.min(1, inter / 3));
  }

  function hexFromBits(bits) {
    var out = "";
    for (var i = 0; i < bits.length; i += 4) {
      var nibble = (bits[i] << 3) | (bits[i + 1] << 2) | (bits[i + 2] << 1) | bits[i + 3];
      out += nibble.toString(16);
    }
    return out;
  }

  function sampleCanvasPixels(source, sx, sy, sw, sh, dstW, dstH) {
    var canvas = document.createElement("canvas");
    canvas.width = dstW;
    canvas.height = dstH;
    var ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.fillStyle = "white";
    ctx.fillRect(0, 0, dstW, dstH);
    ctx.drawImage(source, sx, sy, sw, sh, 0, 0, dstW, dstH);
    return ctx.getImageData(0, 0, dstW, dstH).data;
  }

  function computeDHashFromSource(source, sx, sy, sw, sh) {
    var rgba = sampleCanvasPixels(source, sx, sy, sw, sh, 9, 8);
    var lum = new Float32Array(72);
    for (var i = 0; i < 72; i++) {
      var o = i * 4;
      lum[i] = 0.299 * rgba[o] + 0.587 * rgba[o + 1] + 0.114 * rgba[o + 2];
    }
    var bits = [];
    for (var row = 0; row < 8; row++) {
      var off = row * 9;
      for (var col = 0; col < 8; col++) {
        bits.push(lum[off + col] > lum[off + col + 1] ? 1 : 0);
      }
    }
    return hexFromBits(bits);
  }

  function computeAHashFromSource(source, sx, sy, sw, sh) {
    var rgba = sampleCanvasPixels(source, sx, sy, sw, sh, 8, 8);
    var lum = new Float32Array(64);
    var sum = 0;
    for (var i = 0; i < 64; i++) {
      var o = i * 4;
      var v = 0.299 * rgba[o] + 0.587 * rgba[o + 1] + 0.114 * rgba[o + 2];
      lum[i] = v;
      sum += v;
    }
    var avg = sum / 64;
    var bits = [];
    for (var j = 0; j < 64; j++) {
      bits.push(lum[j] >= avg ? 1 : 0);
    }
    return hexFromBits(bits);
  }

  function computeTileSignatureFromSource(source, w, h, grid) {
    var g = grid || 4;
    var rgba = sampleCanvasPixels(source, 0, 0, w, h, g, g);
    var sig = [];
    for (var i = 0; i < g * g; i++) {
      var o = i * 4;
      sig.push(Math.round((rgba[o] / 255) * 10000) / 10000);
      sig.push(Math.round((rgba[o + 1] / 255) * 10000) / 10000);
      sig.push(Math.round((rgba[o + 2] / 255) * 10000) / 10000);
    }
    return sig;
  }

  function computeColorHistogramFromSource(source, w, h) {
    var side = 96;
    var rgba = sampleCanvasPixels(source, 0, 0, w, h, side, side);
    var counts = new Array(24).fill(0);
    var totalPixels = side * side;
    for (var i = 0; i < totalPixels; i++) {
      var o = i * 4;
      var rBin = Math.min(7, rgba[o] >> 5);
      var gBin = Math.min(7, rgba[o + 1] >> 5);
      var bBin = Math.min(7, rgba[o + 2] >> 5);
      counts[rBin] += 1;
      counts[8 + gBin] += 1;
      counts[16 + bBin] += 1;
    }
    var norm = totalPixels || 1;
    for (var k = 0; k < 24; k++) {
      counts[k] = Math.round((counts[k] / norm) * 10000) / 10000;
    }
    return counts;
  }

  function imageHasDetail(source, w, h) {
    var pixels = sampleCanvasPixels(source, 0, 0, w, h, 32, 32);
    for (var axis = 0; axis < 2; axis++) {
      var count = 0;
      var step = axis === 0 ? 4 : 128;
      for (var y = axis === 0 ? 0 : 1; y < (axis === 0 ? 32 : 31); y++) {
        for (var x = axis === 0 ? 1 : 0; x < (axis === 0 ? 31 : 32); x++) {
          var i = (y * 32 + x) * 4;
          var curvature = 0;
          for (var c = 0; c < 3; c++) {
            curvature = Math.max(curvature, Math.abs(pixels[i-step+c]+pixels[i+step+c]-2*pixels[i+c]));
          }
          if (curvature >= 9 && ++count >= 4) return true;
        }
      }
    }
    return false;
  }

  function extractFingerprintFromImage(img) {
    var w = img.naturalWidth || img.width || 1;
    var h = img.naturalHeight || img.height || 1;
    if (w * h > 40000000) throw new Error("Screenshot exceeds the 40 MP safety limit.");
    var dhash = computeDHashFromSource(img, 0, 0, w, h);
    var ahash = computeAHashFromSource(img, 0, 0, w, h);

    var centerDhash = "";
    var centerAhash = "";
    if (w >= 32 && h >= 32) {
      var mx = Math.floor(w * 0.12);
      var my = Math.floor(h * 0.12);
      var cw = Math.max(8, w - mx * 2);
      var ch = Math.max(8, h - my * 2);
      centerDhash = computeDHashFromSource(img, mx, my, cw, ch);
      centerAhash = computeAHashFromSource(img, mx, my, cw, ch);
    }

    var tileSig = computeTileSignatureFromSource(img, w, h, 4);
    var colorHist = computeColorHistogramFromSource(img, w, h);

    /* Compact preview thumbnail for instant UI display */
    var maxW = 360;
    var maxH = 210;
    var scale = Math.min(1, maxW / w, maxH / h);
    var tw = Math.max(1, Math.round(w * scale));
    var th = Math.max(1, Math.round(h * scale));
    var previewCanvas = document.createElement("canvas");
    previewCanvas.width = tw;
    previewCanvas.height = th;
    var pCtx = previewCanvas.getContext("2d");
    pCtx.drawImage(img, 0, 0, tw, th);
    var previewDataUrl = "";
    try {
      previewDataUrl = previewCanvas.toDataURL("image/jpeg", 0.78);
    } catch (_err) {
      previewDataUrl = "";
    }

    return {
      width: w,
      height: h,
      has_detail: imageHasDetail(img, w, h),
      dhash: dhash,
      ahash: ahash,
      center_dhash: centerDhash,
      center_ahash: centerAhash,
      tile_sig: tileSig,
      color_hist: colorHist,
      orb_count: 0,
      data_url: previewDataUrl,
    };
  }

  function extractFingerprintFromDataUrl(dataUrl) {
    return new Promise(function (resolve, reject) {
      if (!dataUrl || typeof dataUrl !== "string") {
        reject(new Error("Image data is empty."));
        return;
      }
      var img = new Image();
      img.onload = function () {
        try {
          resolve(extractFingerprintFromImage(img));
        } catch (err) {
          reject(err);
        }
      };
      img.onerror = function () {
        reject(new Error("Could not decode image. Use PNG, JPG, or WEBP."));
      };
      img.src = dataUrl;
    });
  }

  function computeVisualSimilarity(queryFp, candidateFp) {
    if (!queryFp || !candidateFp || queryFp.has_detail === false || !queryFp.dhash || !candidateFp.dhash) {
      return { score: 0, reason: "" };
    }

    var dDist = hammingDistanceHex(queryFp.dhash, candidateFp.dhash);
    var aDist = queryFp.ahash && candidateFp.ahash ? hammingDistanceHex(queryFp.ahash, candidateFp.ahash) : 64;

    var bestD = dDist;
    if (candidateFp.center_dhash && queryFp.dhash) {
      bestD = Math.min(bestD, hammingDistanceHex(queryFp.dhash, candidateFp.center_dhash));
    }
    if (queryFp.center_dhash && candidateFp.dhash) {
      bestD = Math.min(bestD, hammingDistanceHex(queryFp.center_dhash, candidateFp.dhash));
    }
    if (queryFp.center_dhash && candidateFp.center_dhash) {
      bestD = Math.min(bestD, hammingDistanceHex(queryFp.center_dhash, candidateFp.center_dhash));
    }

    var dSim = Math.max(0, 1 - bestD / 64);
    var aSim = Math.max(0, 1 - aDist / 64);

    var hasTiles = Array.isArray(queryFp.tile_sig) && queryFp.tile_sig.length > 0 &&
      Array.isArray(candidateFp.tile_sig) && candidateFp.tile_sig.length === queryFp.tile_sig.length;
    var hasHist = Array.isArray(queryFp.color_hist) && queryFp.color_hist.length > 0 &&
      Array.isArray(candidateFp.color_hist) && candidateFp.color_hist.length === queryFp.color_hist.length;

    var tileSim = hasTiles ? cosineSimilarity(queryFp.tile_sig, candidateFp.tile_sig) : dSim;
    var histSim = hasHist ? histogramSimilarity(queryFp.color_hist, candidateFp.color_hist) : tileSim;

    // Match the desktop weighting. Missing legacy index features cannot be
    // treated as extra evidence; users should re-export their old indices.
    var score = 0.45 * dSim + 0.20 * aSim + 0.20 * tileSim + 0.15 * histSim;
    if (bestD > 23 || aDist > 35) score = Math.min(score, 0.54);
    else if (bestD > 16 || aDist > 26) score = Math.min(score, 0.72);
    if (!hasTiles || !hasHist) score = Math.min(score, 0.72);
    var finalScore = candidateFp.has_detail === false ? 0 : Math.max(0, Math.min(1, score));
    var reason;
    if (bestD <= 4 && (!hasHist || histSim >= 0.85)) {
      reason = "Near-identical perceptual hash (" + bestD + "/64 bits diff) and color layout";
    } else if (bestD <= 10) {
      reason = "Strong visual match (dHash " + bestD + "/64 bits diff, " + Math.round(tileSim * 100) + "% tile match)";
    } else if (bestD <= 18) {
      reason = "Similar layout/crop (dHash " + bestD + "/64 bits diff, " + Math.round(histSim * 100) + "% palette match)";
    } else if (finalScore >= 0.55) {
      reason = "Partial palette & framing similarity (" + Math.round(histSim * 100) + "% color, " + Math.round(tileSim * 100) + "% tile)";
    } else {
      reason = "Low visual overlap (dHash " + bestD + "/64 bits diff)";
    }

    var variants = Array.isArray(candidateFp.visual_regions) ? candidateFp.visual_regions : [];
    variants.forEach(function (variant) {
      var match = computeVisualSimilarity(queryFp, variant);
      if (match.score * .98 > finalScore) {
        finalScore = match.score * .98;
        reason = "Page/image crop: " + match.reason;
      }
    });
    return { score: Math.round(finalScore * 10000) / 10000, reason: reason };
  }

  function bm25Scores(queryTokens, docsTokens) {
    var n = docsTokens.length;
    if (!n || !queryTokens.length) return docsTokens.map(function () { return 0; });

    var totalLen = 0;
    var docLens = new Array(n);
    var docMaps = new Array(n);
    for (var i = 0; i < n; i++) {
      var d = docsTokens[i];
      docLens[i] = d.length;
      totalLen += d.length;
      var cnt = Object.create(null);
      for (var j = 0; j < d.length; j++) {
        cnt[d[j]] = (cnt[d[j]] || 0) + 1;
      }
      docMaps[i] = cnt;
    }
    var avgdl = Math.max(1, totalLen / n);
    var uniqueQ = Array.from(new Set(queryTokens));
    var idf = Object.create(null);
    for (var u = 0; u < uniqueQ.length; u++) {
      var term = uniqueQ[u];
      var df = 0;
      for (var di = 0; di < n; di++) {
        if (docMaps[di][term]) df += 1;
      }
      idf[term] = Math.log(((n - df + 0.5) / (df + 0.5)) + 1);
    }

    var k1 = 1.4;
    var b = 0.72;
    var raw = new Array(n);
    var maxObserved = 0;
    for (var idx = 0; idx < n; idx++) {
      var dl = docLens[idx];
      if (!dl) {
        raw[idx] = 0;
        continue;
      }
      var score = 0;
      var cmap = docMaps[idx];
      for (var q = 0; q < uniqueQ.length; q++) {
        var qt = uniqueQ[q];
        var tf = cmap[qt] || 0;
        if (!tf) continue;
        var denom = tf + k1 * (1 - b + b * (dl / avgdl));
        score += idf[qt] * ((tf * (k1 + 1)) / denom);
      }
      raw[idx] = score;
      if (score > maxObserved) maxObserved = score;
    }

    var maxPossible = 0;
    for (var m = 0; m < uniqueQ.length; m++) {
      maxPossible += idf[uniqueQ[m]] * (k1 + 1);
    }
    var normBase = Math.max(maxPossible * 0.45, maxObserved, 1e-9);
    return raw.map(function (s) { return Math.min(1, s / normBase); });
  }

  function buildSnippetParts(snippet, queryTokens) {
    var text = String(snippet || "");
    if (!text) return [];
    if (!queryTokens || !queryTokens.length) {
      return [{ text: text, match: false }];
    }
    var sorted = Array.from(new Set(queryTokens))
      .sort(function (a, b) { return b.length - a.length; })
      .slice(0, 12)
      .map(function (t) { return t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); });
    var rx = new RegExp("(" + sorted.join("|") + ")", "gi");
    var parts = [];
    var pos = 0;
    var m;
    while ((m = rx.exec(text)) !== null) {
      if (m.index > pos) {
        parts.push({ text: text.slice(pos, m.index), match: false });
      }
      parts.push({ text: m[0], match: true });
      pos = m.index + m[0].length;
      if (m[0].length === 0) break;
    }
    if (pos < text.length) {
      parts.push({ text: text.slice(pos), match: false });
    }
    return parts.length ? parts : [{ text: text, match: false }];
  }

  function classifyMatch(confPct, visualScore, textScore) {
    if (confPct >= 88) {
      if (visualScore >= 0.80 && textScore >= 0.30) return { label: "Strong visual + text evidence", tier: "exact" };
      if (visualScore >= 0.80) return { label: "Strong visual evidence", tier: "exact" };
      return { label: "Strong text evidence", tier: "exact" };
    }
    if (confPct >= 62) {
      if (visualScore >= textScore) return { label: "Possible visual match", tier: "visual" };
      return { label: "Possible text match", tier: "text" };
    }
    if (visualScore > textScore) return { label: "Weak visual evidence", tier: "partial" };
    return { label: "Weak text evidence", tier: "partial" };
  }

  function findSources(entries, opts) {
    var options = opts || {};
    var pool = Array.isArray(entries) ? entries : [];
    var queryText = sanitizeText(options.queryText || "", 2000);
    var queryFp = options.queryFp || null;
    var originalQueryFp = queryFp;
    var notices = [];
    if (queryFp && queryFp.has_detail === false) {
      notices.push("Not enough visual detail. Try a sharper screenshot or enter a text clue.");
      queryFp = null;
    } else if (queryFp) {
      notices.push("Offline image search does not perform OCR. Enter visible text to improve results.");
    }
    var fileType = sanitizeText(options.fileType || "", 20).toLowerCase();
    var visW = typeof options.visualWeight === "number" ? options.visualWeight : 0.65;
    var txtW = 1 - visW;
    var maxResults = Math.max(1, Math.min(40, options.maxResults || 12));
    var minConf = typeof options.minConfidence === "number" ? options.minConfidence : 18;

    var filtered = fileType && fileType !== "all"
      ? pool.filter(function (e) { return String(e.file_type || "").toLowerCase() === fileType; })
      : pool;

    var queryTokens = tokenize(queryText);
    var docsTokens = filtered.map(function (e) {
      return tokenize([e.file_title || e.title || "", e.file_name || "", e.heading || "", e.text_content || e.snippet || ""].join(" "));
    });
    var textScores = queryTokens.length ? bm25Scores(queryTokens, docsTokens) : filtered.map(function () { return 0; });
    var qLower = normalizeText(queryText);

    var ranked = [];
    for (var i = 0; i < filtered.length; i++) {
      var entry = filtered[i];
      var tScore = textScores[i] || 0;
      var vRes = { score: 0, reason: "" };
      var hasVisual = Boolean(entry.dhash);
      if (queryFp && hasVisual) {
        vRes = computeVisualSimilarity(queryFp, entry);
      }

      var combined = 0;
      if (queryFp && queryTokens.length) {
        if (hasVisual && tScore > 0.05) {
          combined = visW * vRes.score + txtW * tScore;
        } else if (hasVisual) {
          combined = Math.max(vRes.score * 0.96, vRes.score);
        } else {
          combined = tScore * 0.88;
        }
      } else if (queryFp) {
        combined = vRes.score;
      } else if (queryTokens.length) {
        combined = tScore;
      }

      if (queryText.length >= 5) {
        var haystack = normalizeText([entry.file_title || entry.title || "", entry.heading || "", entry.text_content || entry.snippet || ""].join(" "));
        if (haystack.indexOf(qLower) !== -1) {
          combined = Math.min(1, combined + 0.14);
        }
      }

      var confPct = Math.round(Math.max(0, Math.min(99, combined * 100)) * 10) / 10;
      if (confPct < minConf || (queryFp && !queryTokens.length && vRes.score < 0.60)) continue;
      if (combined <= 0.01) continue;

      var confInt = Math.round(confPct);
      var cls = classifyMatch(confPct, vRes.score, tScore);
      var reasons = [];
      if (vRes.reason && vRes.score >= 0.35) {
        reasons.push(vRes.reason);
      }
      if (queryTokens.length && tScore >= 0.15) {
        var docSet = new Set(docsTokens[i]);
        var matchedTerms = Array.from(new Set(queryTokens)).filter(function (t) { return docSet.has(t); }).slice(0, 6);
        if (matchedTerms.length) {
          reasons.push("Matched terms: " + matchedTerms.join(", "));
        }
      }
      if (!reasons.length) reasons.push("Content similarity");

      var snippet = sanitizeText(entry.snippet || entry.heading || "", 260);
      var timestamp = entry.timestamp_sec;
      var interval = Number(entry.sample_interval_sec) || 0;
      var locator = sanitizeText(entry.locator || "Match", 120);
      if (interval && Number.isFinite(timestamp)) {
        locator = "Near " + locator;
        reasons.push("Sampled every " + interval + "s; exact moment is not established");
      }
      ranked.push({
        entry_id: String(entry.id || entry.entry_id || i),
        file_name: sanitizeText(entry.file_name || "Unknown", 160),
        file_title: sanitizeText(entry.file_title || entry.title || entry.file_name || "", 180),
        file_type: sanitizeText(entry.file_type || "text", 24).toLowerCase(),
        ext: sanitizeText(entry.ext || "", 12),
        locator: locator,
        source_id: sanitizeText(entry.source_id || "", 80),
        timestamp_sec: timestamp,
        sample_interval_sec: interval,
        heading: sanitizeText(entry.heading || "", 180),
        snippet: snippet,
        snippet_parts: buildSnippetParts(snippet, queryTokens),
        confidence: confPct,
        confidence_int: confInt,
        visual_score: Math.round(vRes.score * 1000) / 10,
        text_score: Math.round(tScore * 1000) / 10,
        badge: confInt + "% " + cls.label,
        badge_label: cls.label,
        tier: cls.tier,
        match_reason: reasons.join(" \u2022 "),
        dhash: sanitizeText(entry.dhash || "", 32),
        thumb_data_url: typeof entry.thumb_data_url === "string" && entry.thumb_data_url.indexOf("data:image/") === 0 ? entry.thumb_data_url : "",
        download_url: entry.download_url || "",
      });
    }

    ranked.sort(function (a, b) {
      if (b.confidence !== a.confidence) return b.confidence - a.confidence;
      if (b.visual_score !== a.visual_score) return b.visual_score - a.visual_score;
      return b.text_score - a.text_score;
    });

    function timeLabel(s) {
      var sec = Math.max(0, Math.round(s));
      var hrs = Math.floor(sec / 3600);
      var mins = Math.floor(sec % 3600 / 60);
      return (hrs ? hrs + ":" : "") + String(mins).padStart(2, "0") + ":" + String(sec % 60).padStart(2, "0");
    }
    var grouped = [];
    ranked.forEach(function (match) {
      var prev = grouped.find(function (other) {
        return match.sample_interval_sec && match.source_id && other.source_id === match.source_id &&
          Math.abs(other.confidence - match.confidence) <= 2 &&
          Number.isFinite(other.timestamp_sec) && Number.isFinite(match.timestamp_sec) &&
          match.timestamp_sec >= (other.sample_range_start ?? other.timestamp_sec) - match.sample_interval_sec * 1.1 &&
          match.timestamp_sec <= (other.sample_range_end ?? other.timestamp_sec) + match.sample_interval_sec * 1.1;
      });
      if (prev) {
        prev.sample_range_start = Math.min(prev.sample_range_start ?? prev.timestamp_sec, match.timestamp_sec);
        prev.sample_range_end = Math.max(prev.sample_range_end ?? prev.timestamp_sec, match.timestamp_sec);
        prev.locator = "Sampled range " + timeLabel(prev.sample_range_start) + "–" + timeLabel(prev.sample_range_end);
      } else grouped.push(match);
    });
    ranked = grouped;
    return {
      query_kind: originalQueryFp && queryText ? "hybrid" : originalQueryFp ? "image" : "text",
      notices: notices,
      total_scanned: filtered.length,
      match_count: Math.min(ranked.length, maxResults),
      matches: ranked.slice(0, maxResults),
    };
  }

  function sanitizeFingerprint(r) {
    function vector(v, length) {
      return Array.isArray(v) && v.length === length && v.every(function (n) { return Number.isFinite(n) && n >= 0 && n <= 1; }) ? v : [];
    }
    function hash(v) {
      return /^[0-9a-fA-F]{16}$/.test(String(v || "")) ? String(v).toLowerCase() : "";
    }
    return {
      dhash: hash(r.dhash), ahash: hash(r.ahash), center_dhash: hash(r.center_dhash), center_ahash: hash(r.center_ahash),
      tile_sig: vector(r.tile_sig, 48), color_hist: vector(r.color_hist, 24),
      has_detail: typeof r.has_detail === "boolean" ? r.has_detail : null
    };
  }

  function parseOfflineIndexJson(rawText) {
    if (!rawText || typeof rawText !== "string") {
      throw new Error("The selected JSON file is empty.");
    }
    if (rawText.length > MAX_INDEX_BYTES) {
      throw new Error("Offline index exceeds the 12 MB safety cap.");
    }
    var parsed;
    try {
      parsed = JSON.parse(rawText);
    } catch (_err) {
      throw new Error("Invalid JSON file. Export a compact index from BackTrace desktop first.");
    }
    if (!parsed || typeof parsed !== "object" || !Array.isArray(parsed.entries)) {
      throw new Error("Missing entries array. Expected a backtrace-offline-index-v1 JSON file.");
    }
    if (parsed.schema !== "backtrace-offline-index-v1" || parsed.contains_raw_files === true) {
      throw new Error("Unsupported index schema or raw-file payload. Export a fresh BackTrace compact index.");
    }
    if (parsed.entries.length > 15000) throw new Error("Index exceeds the 15,000 item safety limit; use a smaller library or live PC search.");
    var includeText = parsed.text_coverage === "indexed_text";
    var cleanEntries = [];
    for (var i = 0; i < parsed.entries.length && i < 15000; i++) {
      var r = parsed.entries[i];
      if (!r || typeof r !== "object" || Array.isArray(r)) continue;
      var ftype = sanitizeText(r.file_type || "text", 20).toLowerCase();
      if (!ALLOWED_FILE_TYPES.has(ftype)) ftype = "text";
      cleanEntries.push(Object.assign({
        id: "imp-" + i,
        source_id: sanitizeText(r.source_id || "", 80),
        file_name: sanitizeText(r.file_name || "Unknown", 160),
        file_title: sanitizeText(r.title || r.file_title || r.file_name || "", 180),
        file_type: ftype,
        ext: sanitizeText(r.ext || "", 12),
        size_bytes: Number.isSafeInteger(r.size_bytes) && r.size_bytes >= 0 ? r.size_bytes : 0,
        entry_type: sanitizeText(r.entry_type || "section", 24),
        locator: sanitizeText(r.locator || "Match", 120),
        heading: sanitizeText(r.heading || "", 180),
        snippet: sanitizeText(r.snippet || "", 260),
        text_content: includeText && typeof r.text_content === "string" ? sanitizeText(r.text_content, 32000) : sanitizeText(String(r.snippet || ""), 260),
        visual_regions: Array.isArray(r.visual_regions) ? r.visual_regions.slice(0, 12).filter(function (v) { return v && typeof v === "object"; }).map(sanitizeFingerprint) : [],
        orb_count: Number.isSafeInteger(r.orb_count) && r.orb_count >= 0 ? r.orb_count : 0,
        timestamp_sec: Number.isFinite(r.timestamp_sec) && r.timestamp_sec >= 0 ? r.timestamp_sec : null,
        sample_interval_sec: Number.isFinite(r.sample_interval_sec) && r.sample_interval_sec > 0 ? r.sample_interval_sec : null,
        thumb_data_url: "",
      }, sanitizeFingerprint(r)));
    }
    if (!cleanEntries.length) {
      throw new Error("The offline index contains zero searchable items.");
    }
    var fileSet = new Set();
    var visualCount = 0;
    for (var j = 0; j < cleanEntries.length; j++) {
      fileSet.add(cleanEntries[j].source_id || cleanEntries[j].file_name);
      if (cleanEntries[j].dhash) visualCount += 1;
    }
    return {
      schema: sanitizeText(parsed.schema || "backtrace-offline-index-v1", 60),
      generated_at: sanitizeText(parsed.generated_at || new Date().toISOString(), 40),
      entry_count: cleanEntries.length,
      file_count: fileSet.size,
      visual_count: visualCount,
      contains_raw_files: false,
      text_coverage: includeText ? "indexed_text" : "excerpts",
      entries: cleanEntries,
    };
  }

  function formatJsonExport(history, meta) {
    return JSON.stringify(
      {
        app: "BackTrace Mobile",
        version: "1.0.5",
        exported_at: new Date().toISOString(),
        mode: (meta && meta.modeLabel) || "Offline Demo Library",
        searchable_items: (meta && meta.entryCount) || 0,
        visual_fingerprints: (meta && meta.visualCount) || 0,
        history: (history || []).map(function (h) {
          return {
            created_at: h.created_at,
            query_kind: h.query_kind,
            query_label: h.query_label,
            top_match_title: h.top_match_title,
            top_match_locator: h.top_match_locator,
            top_confidence: h.top_confidence,
            result_count: h.result_count,
          };
        }),
      },
      null,
      2
    );
  }

  function formatMarkdownExport(history, meta) {
    var lines = [
      "# BackTrace Mobile Match Report",
      "",
      "- **Version:** 1.0.5",
      "- **Exported:** " + new Date().toISOString(),
      "- **Library Mode:** " + ((meta && meta.modeLabel) || "Offline Demo Library"),
      "- **Searchable Items:** " + ((meta && meta.entryCount) || 0),
      "- **Visual Fingerprints:** " + ((meta && meta.visualCount) || 0),
      "",
      "## Match History",
      "",
      "| Time | Kind | Query | Top Source | Locator | Confidence |",
      "| --- | --- | --- | --- | --- | ---: |",
    ];
    if (!history || !history.length) {
      lines.push("| - | - | No searches recorded yet | - | - | 0% |");
    } else {
      history.forEach(function (h) {
        var q = String(h.query_label || "").replace(/\|/g, "\\|");
        var src = String(h.top_match_title || "-").replace(/\|/g, "\\|");
        var loc = String(h.top_match_locator || "-").replace(/\|/g, "\\|");
        lines.push("| " + (h.created_at || "") + " | " + (h.query_kind || "") + " | " + q + " | " + src + " | " + loc + " | " + (h.top_confidence || 0) + "% |");
      });
    }
    return lines.join("\n") + "\n";
  }

  window.BackTraceEngine = {
    tokenize: tokenize,
    hammingDistanceHex: hammingDistanceHex,
    cosineSimilarity: cosineSimilarity,
    histogramSimilarity: histogramSimilarity,
    extractFingerprintFromImage: extractFingerprintFromImage,
    extractFingerprintFromDataUrl: extractFingerprintFromDataUrl,
    computeVisualSimilarity: computeVisualSimilarity,
    buildSnippetParts: buildSnippetParts,
    findSources: findSources,
    parseOfflineIndexJson: parseOfflineIndexJson,
    formatJsonExport: formatJsonExport,
    formatMarkdownExport: formatMarkdownExport,
  };
})();
