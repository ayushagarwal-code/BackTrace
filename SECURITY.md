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
- **Filesystem containment:** All watch roots and downloads resolve via `os.path.realpath()` + `os.path.commonpath()`, skip symlinks and Windows reserved device names, and only serve files registered in the authorized SQLite index.
- **Archive & XML hardening:** OOXML (DOCX/PPTX) inspection enforces entry counts, uncompressed byte caps, traversal/symlink rejection, zip-bomb ratio limits (`<= 100x`), and XML DTD/ENTITY rejection before parsing.
- **Media & upload limits:** Uploads are capped (10 MB raw image, 16 MB request), verified by format and pixel limits (`40 MP`), and processed with safe error handling.
- **Safe exports:** CSV exports neutralize leading spreadsheet formula characters; standalone HTML reports include a SHA-256 CSP style hash with zero JavaScript; offline index exports omit raw binary files and secrets.

## Reporting a Vulnerability

Please avoid opening public issues for security vulnerabilities. Report them privately via GitHub Security Advisories on `ayushagarwal-code/BackTrace` with reproduction details, affected version, and suggested impact. We aim to acknowledge reports promptly and release fixes with regression tests.
