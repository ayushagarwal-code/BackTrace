# Changelog

## v1.0.6 - 2026-12-31

- Make standalone Markdown titles searchable, preserve context for nested headings and refresh older Markdown indexes on the next scan.

## v1.0.5 — 2026-12-30

- Report a previously interrupted or externally running scan as unconfirmed. Show an active scan only when this instance confirms it, and offer manual re-indexing when no other scan is running. Shared database status and previous committed entries are preserved.

## v1.0.4 — 2026-12-30

- Desktop Indexed Library now searches and filters all indexed files through bounded pages, rather than only the first 120.
- Universal Search displays matching files and watched folders as well as content.
- Preserve a typed text clue while choosing or clearing a screenshot; bound CLI image reads.

## v1.0.3 — 2026-12-30

- Reject redirected watch roots, duplicate archive entries, invalid JSON and oversized PDFs.
- Verify indexed bytes before downloads, deny orphaned thumbnail access, and bound concurrent searches.
- Keep settings writes atomic and reject non-finite values. Upgrade pypdf to the patched 7.2 series.
- Add offline-friendly version/update information and explicit, user-controlled PWA refresh; isolate service-worker caches to BackTrace.

## v1.0.2 — 2026-12-30

- Roll back a failed index replacement atomically; serialize scans and preserve existing records after capped or unreadable directory scans.
- Detect changed sources before committing; use generation-specific thumbnails so failed reindexing preserves the prior thumbnail.
- Surface incomplete PDF and oversized-text parsing errors instead of replacing searchable entries with empty data.
- Reduce repeated search work, bound query size, and validate offline index schema and numeric fields.

## v1.0.1 — 2026-12-29

- Reject low-detail screenshots, label uncertain similarity and sampled video timestamps, and align desktop/mobile visual scoring.
- Render PDF pages locally for vector graphics and add bounded region and embedded-image matching.
- Search Unicode text; preserve visual fingerprints in offline exports and offer explicitly opt-in extracted text.
- Show OCR capability limitations before search and keep the previous mobile index if storage/import fails.

## v1.0.0 — 2026-12-29

### Added
- Multi-format incremental library indexer covering PDF (per-page text and embedded diagram extraction via `pypdf` with `PyPDF2` fallback), DOCX/PPTX (hardened ZIP/XML parser rejecting DTD/XXE and zip bombs over 100x), Markdown/TXT/HTML (heading-chunked), images (`PNG`/`JPG`/`WEBP`/`BMP` with 64-bit `dHash`, `aHash`, center-crop hashes, 4x4 RGB tile signature, color histogram, and optional OpenCV ORB features), and videos (optional `cv2`/`ffmpeg` frame sampling with graceful metadata fallback).
- Hybrid reverse source finder blending perceptual visual similarity and BM25/IDF text matching, with optional `pytesseract` OCR fallback, confidence badges, safe highlighted snippets, and authorized downloads.
- Pure in-memory fictional Demo Study Library (Pillow diagrams, pure-Python PDF 1.4, stdlib DOCX/PPTX, Markdown notes, lecture frame, and cropped/JPEG-compressed screenshot probe).
- Linear x Raycast inspired Dark default UI (`#0D1117` / `#161B22` / `#21262D` / `#7C6FF7`) and crisp Light toggle (`#f6f8fa` / `#ffffff` / `#edf0f4`), zero-FOUC theme loader, collapsible sidebar, mobile bottom nav, `Ctrl+K` / `/` Command Palette, and built-in `? Guide` modal.
- Tailscale/LAN pairing mode (`--host 0.0.0.0`) with CSPRNG 6-digit PIN, per-IP rate limiting, `HttpOnly` `SameSite=Lax` HMAC cookies, CSRF protection, Host allowlist, Origin checks, strict CSP, and compact offline JSON index export.
- JSON, CSV (formula-safe), Markdown, and standalone HTML (CSP SHA-256 style hash) report exports, plus `cp1252`-safe CLI commands, `backtrace_launcher.py`, and `StartBackTrace.bat`.
