"""Report and offline compact index exporters (JSON, CSV, Markdown, standalone HTML)."""

from __future__ import annotations

import base64
import csv
import hashlib
import html
import io
import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from . import APP_NAME, __version__
from .security import sanitize_csv_cell
from .store import BackTraceStore
from .security import SecurityError


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_report_payload(store: BackTraceStore) -> Dict[str, Any]:
    """Assemble full structured library & match-history report data."""
    totals = store.dashboard_totals()
    folders = [
        {
            "label": f["label"],
            "file_count": f["file_count"],
            "entry_count": f["entry_count"],
            "status": f["status"],
            "last_indexed_at": f["last_indexed_at"],
        }
        for f in store.list_folders()
    ]
    history = [
        {
            "created_at": h["created_at"],
            "query_kind": h["query_kind"],
            "query_label": h["query_label"],
            "top_match_title": h["top_match_title"],
            "top_match_locator": h["top_match_locator"],
            "top_confidence": h["top_confidence"],
            "result_count": h["result_count"],
        }
        for h in store.list_search_history(limit=100)
    ]
    return {
        "app": APP_NAME,
        "version": __version__,
        "generated_at": _utc_now(),
        "totals": totals,
        "folders": folders,
        "recent_matches": history,
    }


def render_json_report(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False)


def render_csv_report(payload: Dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Timestamp", "Query Type", "Query Label", "Top Source", "Locator", "Confidence %", "Matches"])
    for row in payload.get("recent_matches", []):
        writer.writerow(
            [
                sanitize_csv_cell(row.get("created_at", "")),
                sanitize_csv_cell(row.get("query_kind", "")),
                sanitize_csv_cell(row.get("query_label", "")),
                sanitize_csv_cell(row.get("top_match_title", "")),
                sanitize_csv_cell(row.get("top_match_locator", "")),
                sanitize_csv_cell(row.get("top_confidence", 0)),
                sanitize_csv_cell(row.get("result_count", 0)),
            ]
        )
    return buf.getvalue()


def render_markdown_report(payload: Dict[str, Any]) -> str:
    totals = payload.get("totals", {})
    lines = [
        f"# {APP_NAME} Report",
        "",
        f"- **Version:** {payload.get('version', __version__)}",
        f"- **Generated:** {payload.get('generated_at', '')}",
        f"- **Folders:** {totals.get('folder_count', 0)}",
        f"- **Indexed Files:** {totals.get('file_count', 0)}",
        f"- **Searchable Items:** {totals.get('entry_count', 0)}",
        f"- **Visual Fingerprints:** {totals.get('visual_count', 0)}",
        "",
        "## Recent Source Matches",
        "",
        "| Timestamp | Query | Top Source | Locator | Confidence |",
        "| --- | --- | --- | --- | ---: |",
    ]
    rows: List[Dict[str, Any]] = payload.get("recent_matches", [])
    if not rows:
        lines.append("| - | No searches recorded yet | - | - | 0% |")
    for row in rows:
        q = str(row.get("query_label", "")).replace("|", "\\|")
        src = str(row.get("top_match_title", "")).replace("|", "\\|")
        loc = str(row.get("top_match_locator", "")).replace("|", "\\|")
        conf = row.get("top_confidence", 0)
        lines.append(f"| {row.get('created_at', '')} | {q} | {src} | {loc} | {conf}% |")
    return "\n".join(lines) + "\n"


_REPORT_CSS = (
    "body{margin:0;padding:32px;background:#0D1117;color:#F1F5F9;"
    "font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.5;}"
    ".wrap{max-width:960px;margin:0 auto;}"
    "h1{margin:0 0 6px;font-size:24px;}"
    ".sub{color:#94A3B8;margin:0 0 24px;font-size:13px;}"
    ".kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:24px;}"
    ".card{background:#161B22;border:1px solid #30363D;border-radius:12px;padding:16px;}"
    ".label{font-size:12px;color:#94A3B8;margin-bottom:4px;}"
    ".val{font-size:22px;font-weight:700;color:#F1F5F9;}"
    "table{width:100%;border-collapse:collapse;background:#161B22;border:1px solid #30363D;border-radius:12px;overflow:hidden;}"
    "th,td{padding:10px 12px;text-align:left;border-bottom:1px solid #21262D;font-size:13px;}"
    "th{background:#21262D;color:#94A3B8;font-weight:600;}"
    ".badge{display:inline-block;padding:2px 8px;border-radius:999px;background:#132A24;color:#34D399;font-weight:600;font-size:12px;}"
    "@media print{body{background:#ffffff;color:#111827;}.card,table{background:#ffffff;border-color:#d0d7de;}}"
)


def compute_style_csp_hash(css_text: str) -> str:
    """Compute SHA-256 CSP source hash for a standalone HTML embedded <style> block."""
    digest = hashlib.sha256(css_text.encode("utf-8")).digest()
    return f"'sha256-{base64.b64encode(digest).decode('ascii')}'"


def render_html_report(payload: Dict[str, Any]) -> str:
    """Render a self-contained HTML report with strict CSP hash meta tag (zero inline JS)."""
    style_hash = compute_style_csp_hash(_REPORT_CSS)
    csp = f"default-src 'none'; style-src {style_hash}; img-src data:; base-uri 'none'; form-action 'none'"
    totals = payload.get("totals", {})

    row_html = []
    for row in payload.get("recent_matches", []):
        row_html.append(
            "<tr>"
            f"<td>{html.escape(str(row.get('created_at', '')))}</td>"
            f"<td>{html.escape(str(row.get('query_label', '')))}</td>"
            f"<td>{html.escape(str(row.get('top_match_title', '')))}</td>"
            f"<td>{html.escape(str(row.get('top_match_locator', '')))}</td>"
            f"<td><span class=\"badge\">{html.escape(str(row.get('top_confidence', 0)))}%</span></td>"
            "</tr>"
        )
    if not row_html:
        row_html.append('<tr><td colspan="5">No searches recorded yet.</td></tr>')

    csp_attr = csp.replace('"', "")
    return (
        "<!doctype html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta http-equiv="Content-Security-Policy" content="{csp_attr}">'
        f"<title>{html.escape(APP_NAME)} Report</title>"
        f"<style>{_REPORT_CSS}</style>"
        "</head><body><div class=\"wrap\">"
        f"<h1>{html.escape(APP_NAME)} Library &amp; Match Report</h1>"
        f"<p class=\"sub\">Version {html.escape(str(payload.get('version', __version__)))} &middot; "
        f"Generated {html.escape(str(payload.get('generated_at', '')))}</p>"
        '<div class="kpis">'
        f'<div class="card"><div class="label">Watch Folders</div><div class="val">{int(totals.get("folder_count", 0))}</div></div>'
        f'<div class="card"><div class="label">Indexed Files</div><div class="val">{int(totals.get("file_count", 0))}</div></div>'
        f'<div class="card"><div class="label">Searchable Items</div><div class="val">{int(totals.get("entry_count", 0))}</div></div>'
        f'<div class="card"><div class="label">Visual Hashes</div><div class="val">{int(totals.get("visual_count", 0))}</div></div>'
        "</div>"
        "<table><thead><tr><th>Timestamp</th><th>Query</th><th>Top Source</th><th>Locator</th><th>Confidence</th></tr></thead>"
        f"<tbody>{''.join(row_html)}</tbody></table>"
        "</div></body></html>"
    )


def render_report(store: BackTraceStore, fmt: str) -> tuple[str, str, str]:
    """Return (content, mimetype, filename) for requested export format."""
    payload = build_report_payload(store)
    key = (fmt or "json").strip().lower()
    if key == "csv":
        return render_csv_report(payload), "text/csv; charset=utf-8", "backtrace-report.csv"
    if key in ("md", "markdown"):
        return render_markdown_report(payload), "text/markdown; charset=utf-8", "backtrace-report.md"
    if key == "html":
        return render_html_report(payload), "text/html; charset=utf-8", "backtrace-report.html"
    return render_json_report(payload), "application/json; charset=utf-8", "backtrace-report.json"


def export_offline_index(store: BackTraceStore, *, include_text: bool = False) -> tuple[str, str, str]:
    """Return compact JSON index payload (hashes, titles, snippets — zero raw files)."""
    data = store.build_offline_index_payload(include_text=include_text)
    content = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    if len(content.encode("utf-8")) > 12 * 1024 * 1024 or data["entry_count"] > 15000:
        raise SecurityError("Offline index exceeds mobile import limits. Use a smaller library, excerpt export, or live paired search.")
    name = "backtrace-offline-full-text.json" if include_text else "backtrace-offline-index.json"
    return content, "application/json; charset=utf-8", name
