"""Hybrid perceptual-visual + BM25/IDF text reverse source matching engine."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from .media import compute_visual_similarity, extract_ocr_text, extract_visual_fingerprint, format_timestamp
from .store import BackTraceStore

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "had", "into", "about", "your", "when", "what", "which",
        "how", "can", "will", "not", "but", "page", "slide", "section", "pdf",
        "docx", "pptx", "png", "jpg", "jpeg", "webp", "mp4", "mkv", "file",
    }
)

DEMO_QUERIES: List[Dict[str, str]] = [
    {
        "id": "demo-screenshot",
        "kind": "image",
        "label": "Cropped Handshake Screenshot",
        "description": "Realistic cropped & JPEG-compressed screenshot matching Page 14 and Lecture 07 frame 32:16.",
    },
    {
        "id": "demo-tcp",
        "kind": "text",
        "label": "TCP three-way handshake diagram",
        "query": "TCP three-way handshake diagram SYN ACK sequence",
        "description": "Finds the exact handbook page, slide deck, and study notes.",
    },
    {
        "id": "demo-window",
        "kind": "text",
        "label": "Sliding window congestion control",
        "query": "Sliding window congestion control AIMD slow start threshold",
        "description": "Matches congestion control sections across PDF, DOCX, and Markdown.",
    },
]


def normalize_text(text: str) -> str:
    # NFKC normalizes composed accents and compatibility letters.
    return unicodedata.normalize("NFKC", text or "").lower()


def tokenize(text: str) -> List[str]:
    """Unicode letters, numbers and combining marks; retain single-script tokens."""
    tokens: List[str] = []
    word: List[str] = []
    for ch in normalize_text(text):
        if unicodedata.category(ch)[0] in ("L", "N", "M"):
            word.append(ch)
        elif word:
            tokens.append("".join(word))
            word = []
    if word:
        tokens.append("".join(word))
    return [tok for tok in tokens if tok not in _STOPWORDS and (len(tok) >= 2 or not tok.isascii())]


def _bm25_scores(query_tokens: List[str], docs: List[List[str]], k1: float = 1.4, b: float = 0.72) -> List[float]:
    n_docs = len(docs)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    doc_lens = [len(d) for d in docs]
    avgdl = (sum(doc_lens) / float(n_docs)) if n_docs else 1.0
    avgdl = max(1.0, avgdl)

    df: Dict[str, int] = {}
    unique_q = list(dict.fromkeys(query_tokens))
    for tok in unique_q:
        df[tok] = 0
    doc_counters: List[Counter[str]] = []
    for doc in docs:
        cnt = Counter(doc)
        doc_counters.append(cnt)
        for tok in unique_q:
            if tok in cnt:
                df[tok] += 1

    idf: Dict[str, float] = {}
    for tok in unique_q:
        freq = df[tok]
        idf[tok] = math.log(((n_docs - freq + 0.5) / (freq + 0.5)) + 1.0)

    raw_scores: List[float] = []
    q_counter = Counter(query_tokens)
    for cnt, dl in zip(doc_counters, doc_lens):
        if dl == 0:
            raw_scores.append(0.0)
            continue
        score = 0.0
        for tok, _qfreq in q_counter.items():
            tf = cnt.get(tok, 0)
            if tf <= 0:
                continue
            denom = tf + k1 * (1.0 - b + b * (dl / avgdl))
            score += idf[tok] * ((tf * (k1 + 1.0)) / denom)
        raw_scores.append(score)

    # Normalize BM25 score relative to theoretical max for this query (keeps small libraries meaningful).
    max_possible = sum(idf[tok] * (k1 + 1.0) for tok in unique_q) or 1.0
    max_observed = max(raw_scores) if raw_scores else 0.0
    norm_base = max(max_possible * 0.45, max_observed, 1e-9)
    return [min(1.0, s / norm_base) for s in raw_scores]


def build_snippet_parts(snippet: str, query_tokens: List[str]) -> List[Dict[str, Any]]:
    """Return structured highlight spans so the client renders safely via textContent."""
    if not snippet:
        return []
    if not query_tokens:
        return [{"text": snippet, "match": False}]
    unique_sorted = sorted(set(query_tokens), key=len, reverse=True)[:12]
    pattern = re.compile(r"(" + "|".join(re.escape(t) for t in unique_sorted) + r")", re.IGNORECASE)
    parts: List[Dict[str, Any]] = []
    pos = 0
    for m in pattern.finditer(snippet):
        if m.start() > pos:
            parts.append({"text": snippet[pos : m.start()], "match": False})
        parts.append({"text": m.group(0), "match": True})
        pos = m.end()
    if pos < len(snippet):
        parts.append({"text": snippet[pos:], "match": False})
    return parts or [{"text": snippet, "match": False}]


def _classify_match(confidence_pct: float, visual_score: float, text_score: float) -> Tuple[str, str]:
    if confidence_pct >= 88:
        if visual_score >= 0.80 and text_score >= 0.30:
            return "Strong visual + text evidence", "exact"
        if visual_score >= 0.80:
            return "Strong visual evidence", "exact"
        return "Strong text evidence", "exact"
    if confidence_pct >= 62:
        if visual_score >= text_score:
            return "Possible visual match", "visual"
        return "Possible text match", "text"
    if visual_score > text_score:
        return "Weak visual evidence", "partial"
    return "Weak text evidence", "partial"


def format_source_label(entry: Dict[str, Any]) -> str:
    return f"{entry.get('file_name', 'Unknown')} \u2192 {entry.get('locator', 'Match')}"


def find_sources(
    store: BackTraceStore,
    *,
    query_text: str = "",
    image_bytes: Optional[bytes] = None,
    query_label: str = "",
    file_type: str = "",
    record_history: bool = True,
    is_demo: bool = False,
    limit: Optional[int] = None,
    allow_ocr: Optional[bool] = None,
) -> Dict[str, Any]:
    """Run hybrid visual + BM25 text reverse-source matching across all indexed entries."""
    settings = store.get_settings()
    max_results = int(limit if limit is not None else settings.get("max_results", 12))
    min_conf = float(settings.get("min_confidence_pct", 18))
    vis_w = float(settings.get("visual_weight", 0.65))
    txt_w = float(settings.get("text_weight", 0.35))
    use_ocr = bool(settings.get("include_ocr", True) if allow_ocr is None else allow_ocr)

    query_fp: Optional[Dict[str, Any]] = None
    ocr_text = ""
    ocr_used = False
    notices = []
    if image_bytes is not None:
        query_fp = extract_visual_fingerprint(image_bytes)
        if not query_fp.get("has_detail", True):
            notices.append("Not enough visual detail. Try a sharper screenshot or enter a text clue.")
            query_fp = None
        if use_ocr and query_fp is not None:
            ocr_text, ocr_used = extract_ocr_text(image_bytes)
            if not ocr_used:
                notices.append("OCR unavailable or unsuccessful. Install local Tesseract and restart BackTrace, or paste a text clue.")
        elif not use_ocr:
            notices.append("OCR is disabled; only visual similarity and entered text are available.")

    # Match mobile's query cap; keep OCR bounded independently.
    query_text = query_text.strip()[:2000]
    combined_text = " ".join(part for part in (query_text, ocr_text.strip()[:2000]) if part).strip()
    query_tokens = tokenize(combined_text)

    entries = store.list_all_entries_for_search(file_type=file_type)
    docs_tokens = [
        tokenize(f"{e.get('file_title', '')} {e.get('file_name', '')} {e.get('heading', '')} {e.get('text_content', '')}")
        for e in entries
    ] if query_tokens else []
    text_scores = _bm25_scores(query_tokens, docs_tokens) if query_tokens else [0.0] * len(entries)

    ranked: List[Dict[str, Any]] = []
    for idx, (entry, t_score) in enumerate(zip(entries, text_scores)):
        v_score = 0.0
        v_reason = ""
        has_visual = bool(entry.get("dhash"))
        if query_fp is not None and has_visual:
            v_score, v_reason = compute_visual_similarity(query_fp, {**entry, "has_detail": entry.get("meta", {}).get("has_detail")})

        # Pick effective blend dynamically so pure text queries or pure screenshot queries both shine.
        if query_fp is not None and query_tokens:
            if has_visual and t_score > 0.05:
                combined = (vis_w * v_score) + (txt_w * t_score)
            elif has_visual:
                combined = max(v_score * 0.96, v_score)
            else:
                combined = t_score * 0.88
        elif query_fp is not None:
            combined = v_score
        elif query_tokens:
            combined = t_score
        else:
            combined = 0.0

        # Boost exact phrase matches modestly for short crisp snippets.
        if query_text.strip() and len(query_text.strip()) >= 5:
            q_low = normalize_text(query_text.strip())
            haystack = normalize_text(f"{entry.get('file_title', '')} {entry.get('heading', '')} {entry.get('text_content', '')}")
            if q_low in haystack:
                combined = min(1.0, combined + 0.14)

        conf_pct = round(max(0.0, min(99.0, combined * 100.0)), 1)
        if conf_pct < min_conf or (query_fp is not None and not query_tokens and v_score < 0.60):
            continue
        if combined <= 0.01:
            continue

        badge, tier = _classify_match(conf_pct, v_score, t_score)
        reasons: List[str] = []
        if v_reason and v_score >= 0.35:
            reasons.append(v_reason)
        if query_tokens and t_score >= 0.15:
            doc_terms = set(docs_tokens[idx])
            matched_terms = [t for t in dict.fromkeys(query_tokens) if t in doc_terms]
            if matched_terms:
                reasons.append("Matched terms: " + ", ".join(matched_terms[:6]))
        if not reasons:
            reasons.append("Content similarity")
        meta = entry.get("meta") or {}
        timestamp = entry.get("timestamp_sec")
        sample_interval = meta.get("sample_interval_sec")
        locator = entry["locator"]
        if sample_interval and timestamp is not None:
            locator = "Near " + format_timestamp(timestamp)
            reasons.append(f"Sampled every {sample_interval}s; exact moment is not established")


        snippet = str(entry.get("snippet") or "")
        ranked.append(
            {
                "entry_id": entry["id"],
                "file_id": entry["file_id"],
                "folder_id": entry["folder_id"],
                "folder_label": entry["folder_label"],
                "file_name": entry["file_name"],
                "file_title": entry["file_title"],
                "file_type": entry["file_type"],
                "ext": entry["ext"],
                "size_bytes": int(entry["size_bytes"]),
                "entry_type": entry["entry_type"],
                "locator": locator,
                "source_label": format_source_label({**entry, "locator": locator}),
                "heading": entry["heading"],
                "snippet": snippet,
                "snippet_parts": build_snippet_parts(snippet, query_tokens),
                "confidence": conf_pct,
                "confidence_int": int(round(conf_pct)),
                "visual_score": round(v_score * 100.0, 1),
                "text_score": round(t_score * 100.0, 1),
                "badge": f"{int(round(conf_pct))}% {badge}",
                "badge_label": badge,
                "tier": tier,
                "match_reason": " \u2022 ".join(reasons),
                "sample_interval_sec": sample_interval,
                "thumb_name": entry.get("thumb_name") or "",
                "thumb_url": f"/api/thumbs/{entry['thumb_name']}" if entry.get("thumb_name") else "",
                "download_url": f"/api/files/{entry['file_id']}/download",
                "timestamp_sec": entry.get("timestamp_sec"),
                "dhash": entry.get("dhash") or "",
            }
        )

    ranked.sort(key=lambda m: (m["confidence"], m["visual_score"], m["text_score"]), reverse=True)
    grouped: List[Dict[str, Any]] = []
    grouped_by_file: Dict[str, List[Dict[str, Any]]] = {}
    for match in ranked:
        previous = next((other for other in grouped_by_file.get(match["file_id"], []) if
            match.get("sample_interval_sec") and
            abs(other["confidence"] - match["confidence"]) <= 2.0 and
            other.get("timestamp_sec") is not None and match["timestamp_sec"] is not None and
            match["timestamp_sec"] >= other.get("sample_range_start", other["timestamp_sec"]) - match["sample_interval_sec"] * 1.1 and
            match["timestamp_sec"] <= other.get("sample_range_end", other["timestamp_sec"]) + match["sample_interval_sec"] * 1.1), None)
        if previous:
            start = min(previous.get("sample_range_start", previous["timestamp_sec"]), match["timestamp_sec"])
            end = max(previous.get("sample_range_end", previous["timestamp_sec"]), match["timestamp_sec"])
            previous["sample_range_start"], previous["sample_range_end"] = start, end
            previous["locator"] = f"Sampled range {format_timestamp(start)}–{format_timestamp(end)}"
            previous["source_label"] = format_source_label(previous)
        else:
            grouped.append(match)
            if match.get("timestamp_sec") is not None:
                grouped_by_file.setdefault(match["file_id"], []).append(match)
    top_matches = grouped[:max(1, max_results)]

    kind = "hybrid" if (image_bytes is not None and query_text.strip()) else ("image" if image_bytes is not None else "text")
    label = query_label.strip() or (
        query_text.strip()[:80] if query_text.strip() else "Uploaded screenshot"
    )

    history_item = None
    if record_history and (query_text.strip() or image_bytes is not None):
        history_item = store.record_search(
            query_kind=kind,
            query_label=label,
            query_text=combined_text[:300],
            matches=top_matches,
            is_demo=is_demo,
        )

    return {
        "query_kind": kind,
        "query_label": label,
        "query_text": query_text.strip(),
        "ocr_used": ocr_used,
        "notices": notices,
        "ocr_excerpt": ocr_text[:200] if ocr_used else "",
        "query_fingerprint": (
            {
                "dhash": query_fp["dhash"],
                "ahash": query_fp["ahash"],
                "width": query_fp["width"],
                "height": query_fp["height"],
                "orb_count": query_fp["orb_count"],
            }
            if query_fp is not None
            else None
        ),
        "total_scanned": len(entries),
        "match_count": len(top_matches),
        "matches": top_matches,
        "history_id": history_item["id"] if history_item else None,
    }
