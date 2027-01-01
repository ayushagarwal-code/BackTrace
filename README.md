# BackTrace

**Find likely sources of screenshots and remembered phrases, right on your PC, with zero cloud uploads.**

Drop a screenshot, photo, or short line of text and BackTrace ranks potential matching **PDF page**, **PPTX slide**, **DOCX section**, **Markdown/HTML note**, **image**, or **sampled video time** from your own indexed folders.

![BackTrace Demo](1798805388282.gif)

![BackTrace Dashboard](docs/screenshot.png)

## Quick Start (Windows `.exe` — Easiest)

1. Download **`BackTrace-windows.exe`** and **`BackTrace-windows.exe.sha256`** from the [Releases page](https://github.com/ayushagarwal-code/BackTrace/releases).
2. Double-click `BackTrace-windows.exe` (verify the SHA-256 checksum first with `Get-FileHash BackTrace-windows.exe -Algorithm SHA256` if you like). If Windows SmartScreen asks for confirmation because it is a new independent open-source binary, choose **More info** -> **Run anyway**.
3. Your browser opens **`http://127.0.0.1:5076`** automatically with a fictional Demo Study Library ready to try.

## 3 Easy Steps

1. **Add your folders** — Open **Watch Folders** and add any study or work directory on your PC. BackTrace scans incrementally so unchanged files are skipped on re-index. If the app closes during a scan, prior committed results remain available; “Scan status unconfirmed” means a scan may have been interrupted or may still run in another instance. Re-index when no other scan is active.
2. **Drop a screenshot or paste text** — Use the **Dashboard** or **Find Source** tab to upload a PNG/JPG/WEBP screenshot (even cropped or compressed) or type a remembered phrase.
3. **Jump straight to the source** — Review ranked matches with evidence labels (strong, possible, weak), candidate locators (`Computer_Networks_Handbook.pdf -> Page 14`), highlighted snippets, and authorized file downloads.

## Run from Python Source

```bash
pip install -e .
python -m backtrace web --demo --open
```

Optional extras for faster visual analysis, video frame sampling, and screenshot OCR:

```bash
pip install -e ".[vision,ocr]"
```

PDF pages are rendered locally (including vector graphics). PPTX uses text and embedded raster pictures; for vector-only slides, export the deck to PDF and index that PDF. For video frame extraction, install either `opencv-python-headless` (included in `[vision]`) or `ffmpeg` on your `PATH`. For text extraction inside screenshots, install the local `tesseract` binary, add it to PATH, and restart BackTrace. The packaged Windows app includes the Python OCR adapter, not Tesseract itself. The app warns when OCR is unavailable; paste visible words as an alternative. When optional tools are not present, BackTrace keeps indexing PDFs, DOCX, PPTX, Markdown, HTML, and images cleanly with clear status chips.

## Phone & Second-PC Pairing (Tailscale / Home LAN)

By default BackTrace listens strictly on `127.0.0.1:5076` (your PC only). To reach it from your phone or another laptop on Tailscale or home Wi-Fi:

```bash
python -m backtrace web --host 0.0.0.0 --port 5076
```

A fresh **6-digit pairing PIN** appears in the terminal and inside **My Devices** on the PC host. Remote devices unlock via `/pair` with rate-limited attempts, `HttpOnly` `SameSite=Lax` HMAC cookies, and CSRF checks.

You can also export an **Offline Compact Index JSON** from **My Devices** containing only hashes, titles, locators, and short snippets — zero raw private files.

## Mobile App (Android APK & Offline Web App)

BackTrace Mobile (`v1.0.5`) brings the same five-tab reverse source finder (**Home · Search · Scan · Activity · Settings**) to Android and mobile browsers:

- **Offline-first PWA:** Open the GitHub Pages web app directly (works offline after first load with the built-in 33-item Demo Study Library) or import an **Offline Compact Index JSON** exported from BackTrace desktop. Compact text search covers excerpts only; opt in to the full indexed-text export for broader offline search. Keep exports private. Re-index folders and export again after upgrading to obtain the new page and region fingerprints. Older compact indexes lack some visual features.
- **Android APK (`Share → BackTrace`):** Download `BackTrace-android.apk` and `BackTrace-android.apk.sha256` from the [Releases page](https://github.com/ayushagarwal-code/BackTrace/releases) and verify the SHA-256 checksum before installing. Share any screenshot or snippet straight from Android's share sheet to compute on-device **64-bit `dHash`/`aHash` + 4×4 RGB tile signatures** and trace the source immediately.
- **Optional Tailscale / LAN Pairing:** Enter your PC URL (`http://<tailscale-or-lan-ip>:5076`) and temporary 6-digit pairing PIN in **Settings** (the PIN is never saved on your phone) to search live and download original files.

## CLI Commands

```bash
python -m backtrace demo
python -m backtrace index "C:\Path\To\Notes" --label "Semester Notes"
python -m backtrace find-text "TCP three-way handshake diagram"
python -m backtrace find-image "C:\Path\To\screenshot.jpg"
python -m backtrace export-index -o offline-index.json
# Optional: contains readable extracted text, so keep private
python -m backtrace export-index --include-text -o offline-full-text.json
```

## Privacy & Safety

- **Zero cloud uploads:** All indexing, perceptual hashing, OCR, and matching happen locally on your PC.
- **Read-only library access:** BackTrace never edits or deletes your documents.
- **Hardened parsing:** Rejects symlinks, path traversal, XML DTD/XXE declarations, zip bombs above 100x compression ratio, and oversized image payloads.
- **Strict browser security:** Zero external CDNs, strict `Content-Security-Policy`, Host allowlist, Origin validation, and constant-time CSRF tokens.

## License

MIT License — Copyright (c) 2026 `ayushagarwal-code`. See [LICENSE](LICENSE).
