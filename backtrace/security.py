"""Security controls for BackTrace: path containment, safe archives, XML guards, and auth helpers."""

from __future__ import annotations

import ipaddress
import os
import re
import secrets
import stat
import threading
import time
import zipfile
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, Optional, Tuple
from urllib.parse import quote, urlsplit

MAX_ZIP_ENTRIES = 4000
MAX_ZIP_ENTRY_BYTES = 25 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 120 * 1024 * 1024
MAX_ZIP_RATIO = 100.0
MAX_XML_BYTES = 12 * 1024 * 1024
MAX_IMAGE_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000

_RESERVED_WIN_NAMES = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_XML_DANGEROUS_RE = re.compile(
    rb"<!\s*(DOCTYPE|ENTITY)\b|\b(SYSTEM|PUBLIC)\s+[\"']",
    re.IGNORECASE,
)
_CSV_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


class SecurityError(ValueError):
    """Raised when an input fails a security containment or parsing check."""


def safe_strip_control(value: Any, max_len: int = 200) -> str:
    """Normalize arbitrary text by removing control characters and clamping length."""
    if value is None:
        return ""
    cleaned = _CONTROL_CHARS_RE.sub(" ", str(value)).strip()
    return cleaned[:max_len]


def is_reserved_windows_name(name: str) -> bool:
    """Return True if the filename stem matches a reserved Windows device name."""
    stem = Path(name).stem.upper()
    return stem in _RESERVED_WIN_NAMES


def has_symlink_in_path(path: Path, stop_at: Optional[Path] = None) -> bool:
    """Check whether path itself or any ancestor up to stop_at is a symlink."""
    try:
        if os.path.islink(path):
            return True
        current = path
        stop_resolved = os.path.normcase(str(stop_at)) if stop_at is not None else None
        visited = set()
        while True:
            key = os.path.normcase(str(current))
            if key in visited:
                break
            visited.add(key)
            if stop_resolved is not None and key == stop_resolved:
                break
            if os.path.islink(current):
                return True
            parent = current.parent
            if parent == current:
                break
            current = parent
    except OSError:
        return True
    return False


def validate_root_folder(raw_path: str | Path) -> Path:
    """Validate and resolve an authorized PC folder root, rejecting symlinks and missing dirs."""
    text = str(raw_path or "").strip()
    if not text or "\x00" in text:
        raise SecurityError("Folder path cannot be empty or contain null bytes.")
    candidate = Path(text).expanduser()
    try:
        if os.path.islink(candidate):
            raise SecurityError("Symbolic link folders are not allowed as watch roots.")
        real_str = os.path.realpath(str(candidate))
        real_path = Path(real_str)
    except OSError as exc:
        raise SecurityError(f"Could not resolve folder path: {exc}") from exc
    if not real_path.exists() or not real_path.is_dir():
        raise SecurityError("Folder does not exist or is not a directory.")
    return real_path


def validate_registered_root(root_path: str | Path) -> Path:
    """Reject a previously canonical watch root redirected through an ancestor symlink."""
    real = validate_root_folder(root_path)
    original = os.path.normcase(os.path.abspath(os.fspath(root_path)))
    if original != os.path.normcase(str(real)):
        raise SecurityError("Registered folder path changed; add the intended folder again.")
    return real


def is_within_root(target_real: str | Path, root_real: str | Path) -> bool:
    """Verify target_real resides inside root_real using os.path.commonpath."""
    try:
        root_norm = os.path.normcase(os.path.realpath(str(root_real)))
        target_norm = os.path.normcase(os.path.realpath(str(target_real)))
        common = os.path.commonpath([root_norm, target_norm])
        return common == root_norm
    except ValueError:
        return False


def resolve_authorized_file(root_path: str | Path, target_path: str | Path) -> Path:
    """Resolve target_path strictly beneath root_path, rejecting symlinks and traversal."""
    root_real = validate_registered_root(root_path)
    raw_target = str(target_path or "").strip()
    if not raw_target or "\x00" in raw_target:
        raise SecurityError("File path is empty or invalid.")
    candidate = Path(raw_target)
    if not candidate.is_absolute():
        candidate = root_real / candidate
    if has_symlink_in_path(candidate, stop_at=root_real):
        raise SecurityError("Symbolic links are skipped for security.")
    try:
        target_real = Path(os.path.realpath(str(candidate)))
    except OSError as exc:
        raise SecurityError(f"Unable to resolve file path: {exc}") from exc
    if not is_within_root(target_real, root_real):
        raise SecurityError("Path escapes the authorized folder.")
    if not target_real.exists() or not target_real.is_file():
        raise SecurityError("File no longer exists on disk.")
    return target_real


def safe_relative_display_path(root_real: Path, file_real: Path) -> str:
    """Build a POSIX-style relative path strictly inside root_real."""
    try:
        rel = os.path.relpath(str(file_real), str(root_real))
    except ValueError as exc:
        raise SecurityError("File is on a different drive than its root folder.") from exc
    rel_posix = rel.replace("\\", "/")
    if rel_posix == ".." or rel_posix.startswith("../") or "/../" in rel_posix:
        raise SecurityError("Relative path escapes the authorized folder.")
    return rel_posix


def inspect_zip_safety(
    zf: zipfile.ZipFile,
    *,
    max_entries: int = MAX_ZIP_ENTRIES,
    max_entry_bytes: int = MAX_ZIP_ENTRY_BYTES,
    max_total_bytes: int = MAX_ZIP_TOTAL_BYTES,
    max_ratio: float = MAX_ZIP_RATIO,
) -> None:
    """Reject ZIP bombs, traversal member names, and symlink members before extraction."""
    infos = zf.infolist()
    if len(infos) > max_entries:
        raise SecurityError(f"Archive contains too many entries ({len(infos)} > {max_entries}).")
    total_uncompressed = 0
    seen_names: set[str] = set()
    for info in infos:
        name = info.filename
        if "\x00" in name:
            raise SecurityError("Archive entry contains a null byte.")
        norm_name = name.replace("\\", "/")
        if norm_name in seen_names:
            raise SecurityError("Archive contains duplicate member paths.")
        seen_names.add(norm_name)
        if norm_name.startswith("/") or re.match(r"^[A-Za-z]:", norm_name):
            raise SecurityError(f"Archive entry uses an absolute path: {name!r}")
        parts = [p for p in norm_name.split("/") if p]
        if any(p == ".." for p in parts):
            raise SecurityError(f"Archive entry attempts path traversal: {name!r}")
        # Reject Unix symlinks stored inside ZIP archives.
        mode = (info.external_attr >> 16) & 0o170000
        if mode == stat.S_IFLNK:
            raise SecurityError(f"Archive entry is a symbolic link: {name!r}")
        if info.file_size > max_entry_bytes:
            raise SecurityError(f"Archive entry exceeds size limit: {name!r}")
        total_uncompressed += info.file_size
        if total_uncompressed > max_total_bytes:
            raise SecurityError("Archive exceeds total uncompressed size limit.")
        # Detect extreme compression ratio zip bombs.
        if info.file_size > 1024:
            if info.compress_size <= 0:
                raise SecurityError(f"Archive entry has invalid compressed size: {name!r}")
            ratio = info.file_size / float(info.compress_size)
            if ratio > max_ratio:
                raise SecurityError(
                    f"Archive compression ratio too high ({ratio:.1f}x > {max_ratio:.0f}x) for {name!r}."
                )


def read_safe_zip_member(
    zf: zipfile.ZipFile,
    member_name: str,
    *,
    max_bytes: int = MAX_XML_BYTES,
) -> bytes:
    """Safely read a single archive member with strict byte accounting."""
    info = zf.getinfo(member_name)
    if info.file_size > max_bytes:
        raise SecurityError(f"Archive member exceeds limit: {member_name!r}")
    chunks = []
    total = 0
    with zf.open(info, "r") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise SecurityError(f"Expanded archive member exceeded limit: {member_name!r}")
            chunks.append(chunk)
    return b"".join(chunks)


def validate_xml_bytes(raw: bytes) -> bytes:
    """Reject DTD, ENTITY, SYSTEM, and PUBLIC declarations to prevent XXE and entity expansion."""
    if len(raw) > MAX_XML_BYTES:
        raise SecurityError("XML payload exceeds safety limit.")
    # Normalize UTF-16/UTF-32 payloads for pattern inspection without losing original bytes.
    probe = raw
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            probe = raw.decode("utf-16").encode("utf-8", errors="ignore")
        except UnicodeDecodeError as exc:
            raise SecurityError("Invalid UTF-16 XML payload.") from exc
    elif raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        try:
            probe = raw.decode("utf-32").encode("utf-8", errors="ignore")
        except UnicodeDecodeError as exc:
            raise SecurityError("Invalid UTF-32 XML payload.") from exc
    elif b"\x00" in raw[:128]:
        probe = raw.replace(b"\x00", b"")
    if _XML_DANGEROUS_RE.search(probe):
        raise SecurityError("XML contains forbidden DTD or entity declarations.")
    return raw


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection by prefixing risky leading characters."""
    text = "" if value is None else str(value)
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    stripped = text.lstrip(" ")
    if stripped and stripped[0] in _CSV_DANGEROUS_PREFIXES:
        return "'" + text
    if text and text[0] in _CSV_DANGEROUS_PREFIXES:
        return "'" + text
    return text


def format_attachment_header(filename: str) -> str:
    """Build a header-injection-safe RFC 5987 Content-Disposition attachment value."""
    safe_base = Path(filename or "download.bin").name
    safe_base = "".join(ch if ch.isalnum() or ch in "._- ()" else "_" for ch in safe_base).strip(" .")
    if not safe_base:
        safe_base = "download.bin"
    ascii_fallback = safe_base.encode("ascii", "replace").decode("ascii").replace('"', "_")
    utf8_part = quote(safe_base, safe="!#$&+-.^_`|~")
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_part}'


def generate_pairing_pin() -> str:
    """Generate a cryptographically random 6-digit numeric pairing PIN."""
    return f"{secrets.randbelow(1_000_000):06d}"


def verify_pin(candidate: str, expected: str) -> bool:
    """Constant-time verification of a pairing PIN."""
    if not isinstance(candidate, str) or not isinstance(expected, str):
        return False
    cand = candidate.strip().replace(" ", "").replace("-", "")
    exp = expected.strip().replace(" ", "").replace("-", "")
    if not cand or not exp:
        return False
    return secrets.compare_digest(cand.encode("utf-8"), exp.encode("utf-8"))


def verify_csrf_token(candidate: Optional[str], expected: Optional[str]) -> bool:
    """Constant-time verification of CSRF token."""
    if not isinstance(candidate, str) or not isinstance(expected, str):
        return False
    if not candidate or not expected:
        return False
    return secrets.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def is_loopback_address(remote_addr: Optional[str]) -> bool:
    """Return True strictly when remote_addr is a loopback IP (never trusts X-Forwarded-For)."""
    if not remote_addr or not isinstance(remote_addr, str):
        return False
    cleaned = remote_addr.strip()
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_loopback)


def extract_hostname(host_header: str) -> Optional[str]:
    """Parse and validate a Host header, returning lowercase hostname or None."""
    if not host_header or any(ch.isspace() for ch in host_header):
        return None
    try:
        parsed = urlsplit(f"http://{host_header}")
        _ = parsed.port
        hostname = parsed.hostname
    except ValueError:
        return None
    if not hostname:
        return None
    return hostname.lower().strip("[]")


class PairingRateLimiter:
    """Thread-safe per-IP sliding-window lockout for pairing PIN attempts."""

    def __init__(
        self,
        *,
        max_attempts: int = 5,
        window_seconds: int = 300,
        base_lockout_seconds: int = 60,
        max_lockout_seconds: int = 300,
        time_fn: Any = time.monotonic,
    ) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.window_seconds = max(10, int(window_seconds))
        self.base_lockout_seconds = max(5, int(base_lockout_seconds))
        self.max_lockout_seconds = max(self.base_lockout_seconds, int(max_lockout_seconds))
        self._time = time_fn
        self._lock = threading.Lock()
        self._failures: Dict[str, Deque[float]] = {}
        self._locked_until: Dict[str, float] = {}
        self._lockout_count: Dict[str, int] = {}

    def _prune_unlocked(self, key: str, now: float) -> None:
        bucket = self._failures.get(key)
        if bucket is not None:
            cutoff = now - self.window_seconds
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if not bucket:
                self._failures.pop(key, None)
        if len(self._failures) > 1024:
            stale = [k for k, v in self._failures.items() if not v or v[-1] < now - self.window_seconds]
            for k in stale:
                self._failures.pop(k, None)
        expired_locks = [k for k, until in self._locked_until.items() if until <= now]
        for k in expired_locks:
            self._locked_until.pop(k, None)

    def check(self, client_ip: str) -> Tuple[bool, int]:
        key = (client_ip or "unknown").strip()[:64]
        now = self._time()
        with self._lock:
            self._prune_unlocked(key, now)
            until = self._locked_until.get(key, 0.0)
            if until > now:
                return False, max(1, int(round(until - now)))
            return True, 0

    def record_failure(self, client_ip: str) -> Tuple[bool, int]:
        """Record a failed PIN attempt; returns (is_now_locked, retry_after_seconds)."""
        key = (client_ip or "unknown").strip()[:64]
        now = self._time()
        with self._lock:
            self._prune_unlocked(key, now)
            bucket = self._failures.setdefault(key, deque())
            bucket.append(now)
            if len(bucket) >= self.max_attempts:
                hits = self._lockout_count.get(key, 0) + 1
                self._lockout_count[key] = hits
                cooldown = min(self.base_lockout_seconds * (2 ** (hits - 1)), self.max_lockout_seconds)
                self._locked_until[key] = now + cooldown
                bucket.clear()
                return True, int(cooldown)
            return False, 0

    def record_success(self, client_ip: str) -> None:
        key = (client_ip or "unknown").strip()[:64]
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)
            self._lockout_count.pop(key, None)
