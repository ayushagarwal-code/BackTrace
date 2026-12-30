# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| `1.0.x` | Yes |

## Security Model

BackTrace is built around strict local-first containment:

- **Default loopback bind:** Listens on `127.0.0.1:5076` unless `--host` is explicitly supplied.
- **PIN-gated network mode:** Non-loopback pairing generates a fresh 6-digit PIN (`secrets.randbelow`), enforces sliding-window per-IP lockouts, and grants `HttpOnly`, `SameSite=Lax`, HMAC-verified session cookies tied to the active PIN epoch and device record.
- **Request protections:** Host header allowlist (DNS-rebinding defense), `Origin` verification, constant-time `X-CSRF-Token` validation, strict `Content-Security-Policy` (`default-src 'self'`, zero `'unsafe-inline'`, `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`.
- **Filesystem containment:** All watch roots and downloads resolve via `os.path.realpath()` + `os.path.commonpath()`, skip symlinks and Windows reserved device names, and only serve files registered in the authorized SQLite index. A download must match the stored SHA-256 fingerprint; rescan changed files. Orphaned thumbnail files cannot be served. Filesystem checks cannot stop concurrent modifications by a malicious local process.
- **Archive & XML hardening:** OOXML (DOCX/PPTX) inspection enforces entry counts, uncompressed byte caps, traversal/symlink rejection, zip-bomb ratio limits (`<= 100x`), and XML DTD/ENTITY rejection before parsing.
- **Media & upload limits:** Uploads are capped (10 MB raw image, 16 MB request), verified by format and pixel limits (`40 MP`), and processed with safe error handling. PDF sources above 128 MiB are rejected; simultaneous expensive searches are bounded. Parsers still run locally in the process, so malicious files and native decoder bugs are residual risks.
- **Safe exports:** CSV exports neutralize leading spreadsheet formula characters; standalone HTML reports include a SHA-256 CSP style hash with zero JavaScript; offline index exports omit raw binary files and secrets.

## Dependency audit notes (v1.0.3)

The PDF dependency requires a patched pypdf 7.2+ version (CVE-2026-150312). A current Pillow advisory, CVE-2026-137940, had no published fixed version in the tested advisory database. It affects ImageMath division/modulo on integer values that may be negative; BackTrace does not call ImageMath and normalizes decoded images to RGB, which limits this specific exposure. This is not a blanket guarantee for native image parsing or other advisories. Keep dependencies current and only index files you trust.

## Reporting a Vulnerability

Please avoid opening public issues for security vulnerabilities. Report them privately via GitHub Security Advisories on `ayushagarwal-code/BackTrace` with reproduction details, affected version, and suggested impact. We aim to acknowledge reports promptly and release fixes with regression tests.
