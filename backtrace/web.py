"""Flask web application and REST API for BackTrace."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import stat
import re
import secrets
import socket
import sys
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple, Union
from urllib.parse import urlsplit

from flask import (
    Flask,
    g,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    stream_with_context,
    url_for,
)

from . import APP_NAME, DEFAULT_HOST, DEFAULT_PORT, __version__
from .demo import ensure_demo_assets, load_demo_library
from .indexer import IndexerError, LibraryIndexer
from .media import detect_capabilities
from .report import export_offline_index, render_report
from .search import DEMO_QUERIES, find_sources
from .security import (
    MAX_IMAGE_UPLOAD_BYTES,
    PairingRateLimiter,
    SecurityError,
    extract_hostname,
    format_attachment_header,
    generate_pairing_pin,
    is_loopback_address,
    resolve_authorized_file,
    safe_strip_control,
    validate_root_folder,
    verify_csrf_token,
    verify_pin,
)
from .store import BackTraceStore

_STRICT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "object-src 'none'"
)
_DOWNLOAD_CSP = "default-src 'none'; sandbox; frame-ancestors 'none'"
_MAX_UPLOAD_REQUEST_BYTES = 16 * 1024 * 1024
_STREAM_CHUNK_SIZE = 64 * 1024
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
_SAFE_THUMB_RE = re.compile(r"^[A-Za-z0-9_-]{4,80}\.jpg$")


def _resource_base_dir() -> Path:
    """Resolve templates and static directories in source and frozen builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidate = Path(sys._MEIPASS) / "backtrace"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent


def _looks_tailscale_ip(remote_addr: str) -> bool:
    try:
        ip = ipaddress.ip_address((remote_addr or "").split("%", 1)[0].strip())
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        return isinstance(ip, ipaddress.IPv4Address) and ip in _TAILSCALE_NET
    except ValueError:
        return False


def detect_local_ips() -> List[Dict[str, str]]:
    """Discover local LAN and mesh VPN IPv4 addresses using stdlib only."""
    found: List[Dict[str, str]] = []
    seen: Set[str] = set()

    def _add(ip_str: str) -> None:
        if not ip_str or ip_str in seen:
            return
        try:
            ip = ipaddress.IPv4Address(ip_str)
        except ValueError:
            return
        if ip.is_loopback or ip.is_unspecified or ip.is_link_local or ip.is_multicast:
            return
        seen.add(ip_str)
        label = "Tailscale / Mesh VPN" if ip in _TAILSCALE_NET else "Local Network"
        found.append({"ip": ip_str, "label": label})

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            _add(str(info[4][0]))
    except OSError:
        pass

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 1))
            _add(sock.getsockname()[0])
    except OSError:
        pass

    found.sort(key=lambda item: (0 if "Tailscale" in item["label"] else 1, item["ip"]))
    return found


def build_allowed_hosts(bind_host: str, extra_hosts: Optional[Sequence[str]] = None) -> Set[str]:
    """Build normalized Host header allowlist to block DNS rebinding."""
    allowed: Set[str] = set(_LOOPBACK_HOSTS)
    cleaned_bind = (bind_host or "").strip().lower().strip("[]")
    if cleaned_bind and cleaned_bind not in ("0.0.0.0", "::"):
        allowed.add(cleaned_bind)
    if cleaned_bind in ("0.0.0.0", "::"):
        try:
            hostname = socket.gethostname().strip().lower()
            if hostname:
                allowed.add(hostname)
                allowed.add(f"{hostname}.local")
        except OSError:
            pass
        for entry in detect_local_ips():
            allowed.add(entry["ip"].lower())
    if extra_hosts:
        for raw in extra_hosts:
            host_only = extract_hostname(str(raw))
            if host_only:
                allowed.add(host_only)
    return allowed


def _compute_session_mac(secret_key: bytes, device_id: str, pin_epoch: int, pin_fp: str) -> str:
    payload = f"bt-sess-v1:{device_id}:{pin_epoch}:{pin_fp}".encode("utf-8")
    return hmac.new(secret_key, payload, hashlib.sha256).hexdigest()


def _wants_json_response() -> bool:
    if request.is_json:
        return True
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return best == "application/json" and (
        request.accept_mimetypes["application/json"] > request.accept_mimetypes["text/html"]
    )


def create_app(
    store: Optional[BackTraceStore] = None,
    *,
    data_dir: Optional[Union[str, Path]] = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    pin: Optional[str] = None,
    require_pin_local: bool = False,
    allow_hosts: Optional[Sequence[str]] = None,
    secure_cookies: bool = False,
    rate_limiter: Optional[PairingRateLimiter] = None,
    secret_key: Optional[bytes] = None,
    auto_load_demo: bool = False,
) -> Flask:
    """Create and configure the BackTrace Flask application."""
    active_store = store if store is not None else BackTraceStore(data_dir=data_dir)
    indexer = LibraryIndexer(active_store)
    if auto_load_demo and not active_store.has_demo_data() and active_store.dashboard_totals()["folder_count"] == 0:
        load_demo_library(active_store, indexer)

    app_secret = secret_key if secret_key is not None else secrets.token_bytes(32)
    allowed_hosts = build_allowed_hosts(host, allow_hosts)
    pairing_enabled = (not is_loopback_address(host)) or bool(require_pin_local) or (pin is not None)

    if pin is not None:
        cleaned_pin = pin.strip()
        if len(cleaned_pin) < 4 or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned_pin):
            raise ValueError("Custom pairing PIN must be at least 4 printable characters.")
        active_pin = cleaned_pin
        pin_generated = False
    else:
        active_pin = generate_pairing_pin()
        pin_generated = True

    def _pin_fp(epoch: int, val: str) -> str:
        return hmac.new(app_secret, f"{epoch}:{val}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]

    pin_lock = threading.Lock()
    pin_state: Dict[str, Any] = {
        "pin": active_pin,
        "generated": pin_generated,
        "epoch": 0,
        "fp": _pin_fp(0, active_pin),
    }
    limiter = rate_limiter if rate_limiter is not None else PairingRateLimiter()

    base_dir = _resource_base_dir()
    app = Flask(
        __name__,
        template_folder=str(base_dir / "templates"),
        static_folder=str(base_dir / "static"),
        static_url_path="/static",
    )
    app.config.update(
        SECRET_KEY=app_secret,
        MAX_CONTENT_LENGTH=_MAX_UPLOAD_REQUEST_BYTES,
        SESSION_COOKIE_NAME="backtrace_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=bool(secure_cookies),
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
        JSON_SORT_KEYS=False,
    )

    def _pin_snapshot() -> Tuple[str, bool, int, str]:
        with pin_lock:
            return (
                str(pin_state["pin"]),
                bool(pin_state["generated"]),
                int(pin_state["epoch"]),
                str(pin_state["fp"]),
            )

    def _rotate_pin() -> str:
        new_pin = generate_pairing_pin()
        with pin_lock:
            next_epoch = int(pin_state["epoch"]) + 1
            pin_state["pin"] = new_pin
            pin_state["generated"] = True
            pin_state["epoch"] = next_epoch
            pin_state["fp"] = _pin_fp(next_epoch, new_pin)
        return new_pin

    app.extensions["backtrace"] = {
        "store": active_store,
        "indexer": indexer,
        "host": host,
        "port": int(port),
        "pairing_enabled": pairing_enabled,
        "require_pin_local": bool(require_pin_local),
        "allowed_hosts": allowed_hosts,
        "rate_limiter": limiter,
        "pin_snapshot": _pin_snapshot,
    }

    def _client_ip() -> str:
        return request.remote_addr or ""

    def _is_host_client() -> bool:
        return is_loopback_address(_client_ip())

    def _is_paired() -> bool:
        if not session.get("paired"):
            return False
        device_id = str(session.get("device_id") or "")
        sess_mac = str(session.get("session_mac") or "")
        sess_fp = str(session.get("pin_fp") or "")
        try:
            sess_epoch = int(session.get("pin_epoch", -1))
        except (TypeError, ValueError):
            return False
        _cur_pin, _cur_gen, cur_epoch, cur_fp = _pin_snapshot()
        if sess_epoch != cur_epoch or not hmac.compare_digest(sess_fp, cur_fp):
            return False
        expected_mac = _compute_session_mac(app_secret, device_id, cur_epoch, cur_fp)
        if not hmac.compare_digest(sess_mac, expected_mac):
            return False
        return active_store.is_device_active(device_id)

    def _is_authorized() -> bool:
        if _is_host_client() and not require_pin_local:
            return True
        return _is_paired()

    def _actor_name() -> str:
        if _is_host_client() and not session.get("device_name"):
            return "PC Host"
        return str(session.get("device_name") or "Paired Device")[:80]

    def _ensure_csrf() -> str:
        token = session.get("csrf_token")
        if not isinstance(token, str) or len(token) < 24:
            token = secrets.token_urlsafe(32)
            session["csrf_token"] = token
        return token

    def _origin_matches() -> bool:
        origin = request.headers.get("Origin")
        if not origin:
            return True
        if origin.strip().lower() == "null":
            return False
        try:
            parsed = urlsplit(origin)
        except ValueError:
            return False
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return False
        return parsed.netloc.lower() == (request.host or "").lower()

    def _check_csrf() -> bool:
        if not _origin_matches():
            return False
        expected = session.get("csrf_token")
        candidate = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
        return verify_csrf_token(candidate, expected)

    def _require_api_auth() -> Optional[Response]:
        if not _is_authorized():
            resp = jsonify({"error": "Pairing required. Unlock this device at /pair."})
            resp.status_code = 401
            return resp
        if _is_paired():
            dev_id = str(session.get("device_id") or "")
            if dev_id:
                active_store.touch_device(dev_id)
        return None

    def _require_api_csrf() -> Optional[Response]:
        if not _origin_matches():
            resp = jsonify({"error": "Cross-origin request rejected."})
            resp.status_code = 403
            return resp
        if not _check_csrf():
            resp = jsonify({"error": "Missing or invalid CSRF token. Refresh and retry."})
            resp.status_code = 403
            return resp
        return None

    def _connection_summary() -> Dict[str, Any]:
        pin_val, _is_gen, _epoch, _fp = _pin_snapshot()
        urls = []
        if not is_loopback_address(host):
            for info in detect_local_ips():
                urls.append({"label": info["label"], "url": f"http://{info['ip']}:{port}"})
        return {
            "bind_mode": "network" if not is_loopback_address(host) else "loopback",
            "host": host if _is_host_client() else "paired",
            "port": int(port),
            "pairing_enabled": pairing_enabled,
            "is_host": _is_host_client(),
            "is_paired": _is_paired(),
            "pairing_pin": pin_val if _is_host_client() else None,
            "access_urls": urls if _is_host_client() else [],
        }

    def _latest_match_snapshot() -> Dict[str, Any]:
        history = active_store.list_search_history(limit=1)
        if not history:
            return {"query_label": "", "query_kind": "", "matches": []}
        top_hist = history[0]
        enriched = []
        for item in top_hist.get("results", []):
            copy = dict(item)
            t_name = str(copy.get("thumb_name") or "")
            copy["thumb_url"] = f"/api/thumbs/{t_name}" if t_name else ""
            copy["download_url"] = f"/api/files/{copy.get('file_id', '')}/download"
            enriched.append(copy)
        return {
            "id": top_hist["id"],
            "query_kind": top_hist["query_kind"],
            "query_label": top_hist["query_label"],
            "query_text": top_hist["query_text"],
            "created_at": top_hist["created_at"],
            "matches": enriched,
        }

    @app.before_request
    def _enforce_host_allowlist() -> Optional[Response]:
        host_header = request.headers.get("Host", "")
        hostname = extract_hostname(host_header)
        if not hostname or hostname not in allowed_hosts:
            return Response("Invalid Host header.", status=400, mimetype="text/plain")
        return None

    @app.before_request
    def _validate_request_shape() -> Optional[Response]:
        if request.is_json and request.method in ("POST", "PUT", "PATCH"):
            # Preserve existing auth/CSRF-before-parse boundary for untrusted requests.
            if request.path == "/pair":
                if not _check_csrf():
                    return None
            elif not _is_authorized() or not _check_csrf():
                return None
            if not isinstance(request.get_json(silent=True), dict):
                return jsonify({"error": "Expected a JSON object."}), 400
        return None

    # Limit simultaneous resource-heavy search requests while leaving other API routes responsive.
    search_slots = threading.BoundedSemaphore(2)

    @app.before_request
    def _admit_search() -> Optional[Response]:
        if request.path in ("/api/find", "/api/search", "/api/demo/run"):
            if not search_slots.acquire(blocking=False):
                response = jsonify({"error": "BackTrace is busy. Please retry in a few seconds."})
                response.status_code = 429
                response.headers["Retry-After"] = "2"
                return response
            g.backtrace_search_slot = True
        return None

    @app.teardown_request
    def _release_search_slot(_error: Optional[BaseException]) -> None:
        if g.pop("backtrace_search_slot", False):
            search_slots.release()

    @app.after_request
    def _apply_security_headers(response: Response) -> Response:
        if "Content-Security-Policy" not in response.headers:
            response.headers["Content-Security-Policy"] = _STRICT_CSP
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        return response

    @app.errorhandler(413)
    def _err_413(_exc: Exception) -> Response:
        return jsonify({"error": "Upload exceeds 16 MB request limit."}), 413

    @app.errorhandler(404)
    def _err_404(_exc: Exception) -> Any:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Not found."}), 404
        return "Not found.", 404

    @app.errorhandler(405)
    def _err_405(_exc: Exception) -> Any:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Method not allowed."}), 405
        return "Method not allowed.", 405

    @app.errorhandler(500)
    def _err_500(_exc: Exception) -> Any:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Unexpected server error."}), 500
        return "Unexpected server error.", 500

    # --- HTML Pages ---

    @app.route("/", methods=["GET"])
    def index() -> Any:
        if not _is_authorized():
            return redirect(url_for("pair_page"))
        csrf_token = _ensure_csrf()
        return render_template(
            "index.html",
            app_name=APP_NAME,
            version=__version__,
            csrf_token=csrf_token,
            is_host=_is_host_client(),
            bind_mode="network" if not is_loopback_address(host) else "loopback",
        )

    @app.route("/pair", methods=["GET", "POST"])
    def pair_page() -> Any:
        if request.method == "GET":
            if _is_authorized():
                return redirect(url_for("index"))
            return render_template(
                "pair.html",
                app_name=APP_NAME,
                version=__version__,
                csrf_token=_ensure_csrf(),
                error=None,
                retry_after=0,
            )

        if not _check_csrf():
            if _wants_json_response():
                return jsonify({"error": "Missing or invalid CSRF token."}), 403
            return (
                render_template(
                    "pair.html",
                    app_name=APP_NAME,
                    version=__version__,
                    csrf_token=_ensure_csrf(),
                    error="Security token expired or invalid. Please reload and try again.",
                    retry_after=0,
                ),
                403,
            )

        client_ip = _client_ip()
        allowed, retry_after = limiter.check(client_ip)
        if not allowed:
            msg = f"Too many wrong attempts. Try again in {retry_after} seconds."
            if _wants_json_response():
                resp = jsonify({"error": msg, "retry_after": retry_after})
                resp.status_code = 429
                resp.headers["Retry-After"] = str(retry_after)
                return resp
            resp = Response(
                render_template(
                    "pair.html",
                    app_name=APP_NAME,
                    version=__version__,
                    csrf_token=_ensure_csrf(),
                    error=msg,
                    retry_after=retry_after,
                ),
                status=429,
                mimetype="text/html",
            )
            resp.headers["Retry-After"] = str(retry_after)
            return resp

        if request.is_json:
            body = request.get_json(silent=True) or {}
            submitted_pin = str(body.get("pin") or "")
            device_name = safe_strip_control(body.get("device_name") or "Paired Device", 80)
        else:
            submitted_pin = str(request.form.get("pin") or "")
            device_name = safe_strip_control(request.form.get("device_name") or "Paired Device", 80)

        current_pin, _is_gen, cur_epoch, cur_fp = _pin_snapshot()
        if not verify_pin(submitted_pin, current_pin):
            locked_now, wait_sec = limiter.record_failure(client_ip)
            active_store.log_activity(
                "pair_failed",
                "Failed pairing attempt",
                f"Incorrect PIN submitted for device label '{device_name or 'Unknown'}'.",
                severity="warning",
                actor="unpaired",
            )
            if locked_now:
                msg = f"Too many wrong attempts. Locked for {wait_sec} seconds."
                code = 429
            else:
                msg = "Incorrect pairing PIN. Check the 6-digit PIN shown on your PC."
                code = 401
            if _wants_json_response():
                resp = jsonify({"error": msg, "retry_after": wait_sec})
                resp.status_code = code
                if locked_now:
                    resp.headers["Retry-After"] = str(wait_sec)
                return resp
            resp = Response(
                render_template(
                    "pair.html",
                    app_name=APP_NAME,
                    version=__version__,
                    csrf_token=_ensure_csrf(),
                    error=msg,
                    retry_after=wait_sec,
                ),
                status=code,
                mimetype="text/html",
            )
            if locked_now:
                resp.headers["Retry-After"] = str(wait_sec)
            return resp

        limiter.record_success(client_ip)
        mode = "local" if _is_host_client() else ("tailscale" if _looks_tailscale_ip(client_ip) else "lan")
        token_hash = hmac.new(app_secret, secrets.token_bytes(32), hashlib.sha256).hexdigest()
        dev = active_store.add_device(
            name=device_name or "Paired Device",
            connection_mode=mode,
            token_hash=token_hash,
            is_demo=False,
        )
        session.clear()
        session.permanent = True
        session["paired"] = True
        session["device_id"] = dev["id"]
        session["device_name"] = dev["name"]
        session["pin_epoch"] = cur_epoch
        session["pin_fp"] = cur_fp
        session["session_mac"] = _compute_session_mac(app_secret, dev["id"], cur_epoch, cur_fp)
        session["csrf_token"] = secrets.token_urlsafe(32)

        active_store.log_activity(
            "device_paired",
            f"Paired {dev['name']}",
            f"New {mode.upper()} session authorized via 6-digit pairing PIN.",
            severity="success",
            actor=dev["name"],
        )
        if _wants_json_response():
            return jsonify({"paired": True, "device": dev, "csrf_token": session["csrf_token"]})
        return redirect(url_for("index"))

    @app.route("/logout", methods=["POST"])
    def logout() -> Response:
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        dev_id = session.get("device_id")
        if dev_id:
            active_store.revoke_device(str(dev_id), actor=_actor_name())
        session.clear()
        return jsonify({"ok": True})

    # --- Bootstrap ---

    def _folders_with_scan_state(progress: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Qualify persisted indexing state without changing shared database rows.

        A different CLI or server process may legitimately be scanning the
        same watched folder. A local process can confirm only its own scan.
        """
        folders = active_store.list_folders()
        for folder in folders:
            if folder["status"] == "indexing":
                folder["scan_state"] = (
                    "active_here"
                    if progress.get("running") and progress.get("folder_id") == folder["id"]
                    else "unconfirmed"
                )
            else:
                folder["scan_state"] = "idle"
        return folders

    @app.route("/api/bootstrap", methods=["GET"])
    def api_bootstrap() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        progress = indexer.progress_snapshot()
        return jsonify(
            {
                "app": {"name": APP_NAME, "version": __version__},
                "connection": _connection_summary(),
                "capabilities": detect_capabilities(),
                "totals": active_store.dashboard_totals(),
                "folders": _folders_with_scan_state(progress),
                "files": active_store.list_files(limit=120),
                "history": active_store.list_search_history(limit=25),
                "latest_search": _latest_match_snapshot(),
                "demo_queries": DEMO_QUERIES,
                "devices": active_store.list_devices(include_revoked=True),
                "activity": active_store.list_activity(limit=80),
                "settings": active_store.get_settings(),
                "progress": progress,
                "has_demo": active_store.has_demo_data(),
                "csrf_token": _ensure_csrf(),
            }
        )

    # --- Search & Reverse Screenshot Matching ---

    @app.route("/api/search", methods=["GET"])
    def api_universal_search() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        q = (request.args.get("q") or "").strip()[:2000]
        file_type = (request.args.get("file_type") or "").strip().lower()
        res = find_sources(
            active_store,
            query_text=q,
            file_type=file_type,
            record_history=False,
            limit=24,
        ) if q else {"matches": [], "total_scanned": active_store.dashboard_totals()["entry_count"], "match_count": 0}
        files = active_store.list_files(file_type=file_type, query=q, limit=60)
        q_low = q.lower()
        folders = [
            f for f in _folders_with_scan_state(indexer.progress_snapshot())
            if not q_low or q_low in f["label"].lower() or q_low in f["root_path"].lower()
        ]
        return jsonify(
            {
                "query": q,
                "matches": res["matches"],
                "files": files,
                "folders": folders,
                "total_scanned": res.get("total_scanned", 0),
            }
        )

    @app.route("/api/find", methods=["POST"])
    def api_find_source() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err

        image_bytes: Optional[bytes] = None
        query_text = ""
        query_label = ""
        file_type = ""
        allow_ocr: Optional[bool] = None

        if request.content_type and "multipart/form-data" in request.content_type.lower():
            query_text = str(request.form.get("query") or "").strip()
            file_type = str(request.form.get("file_type") or "").strip().lower()
            raw_ocr = request.form.get("allow_ocr")
            if raw_ocr is not None:
                allow_ocr = raw_ocr.lower() in ("1", "true", "yes", "on")
            uploaded = request.files.get("image")
            if uploaded is not None and uploaded.filename:
                query_label = safe_strip_control(Path(uploaded.filename).name, 100)
                image_bytes = uploaded.read(MAX_IMAGE_UPLOAD_BYTES + 1)
                if len(image_bytes) > MAX_IMAGE_UPLOAD_BYTES:
                    return jsonify({"error": "Screenshot exceeds the 10 MB upload limit."}), 413
        else:
            body = request.get_json(silent=True) or {}
            query_text = str(body.get("query") or "").strip()
            query_label = safe_strip_control(body.get("label") or "", 100)
            file_type = str(body.get("file_type") or "").strip().lower()
            if "allow_ocr" in body:
                allow_ocr = bool(body["allow_ocr"])

        if not query_text and not image_bytes:
            return jsonify({"error": "Provide a screenshot image or type a text snippet to search."}), 400

        try:
            result = find_sources(
                active_store,
                query_text=query_text,
                image_bytes=image_bytes,
                query_label=query_label,
                file_type=file_type,
                record_history=True,
                allow_ocr=allow_ocr,
            )
            return jsonify(result)
        except SecurityError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.route("/api/demo/load", methods=["POST"])
    def api_demo_load() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        res = load_demo_library(active_store, indexer)
        return jsonify(
            {
                "ok": True,
                "folder": res["folder"],
                "summary": res["index_summary"]["summary"],
                "match_count": len(res["demo_screenshot_matches"]),
            }
        )

    @app.route("/api/demo/clear", methods=["POST"])
    def api_demo_clear() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        removed = active_store.clear_demo_data()
        active_store.log_activity("demo_cleared", "Demo library cleared", f"Removed {removed} demo folder(s).", actor=_actor_name())
        return jsonify({"ok": True, "removed": removed})

    @app.route("/api/demo/run", methods=["POST"])
    def api_demo_run() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        body = request.get_json(silent=True) or {}
        query_id = str(body.get("id") or "demo-screenshot")
        if not active_store.has_demo_data():
            load_demo_library(active_store, indexer)

        if query_id == "demo-screenshot":
            assets = ensure_demo_assets(active_store.data_dir)
            res = find_sources(
                active_store,
                image_bytes=assets["screenshot_bytes"],
                query_label="Cropped Handshake Screenshot.jpg",
                record_history=True,
                is_demo=True,
            )
            return jsonify(res)

        chosen = next((q for q in DEMO_QUERIES if q["id"] == query_id), None)
        if chosen is None:
            return jsonify({"error": "Unknown demo query."}), 404
        res = find_sources(
            active_store,
            query_text=chosen["query"],
            query_label=chosen["label"],
            record_history=True,
            is_demo=True,
        )
        return jsonify(res)

    @app.route("/api/demo/probe-image", methods=["GET"])
    def api_demo_probe_image() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        assets = ensure_demo_assets(active_store.data_dir)
        probe_path = Path(assets["probe_path"])
        if not probe_path.is_file():
            return jsonify({"error": "Demo screenshot missing."}), 404
        return send_file(probe_path, mimetype="image/jpeg", max_age=0)

    # --- Watch Folders & Indexing ---

    @app.route("/api/folders", methods=["GET"])
    def api_list_folders() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        return jsonify({"folders": _folders_with_scan_state(indexer.progress_snapshot())})

    @app.route("/api/folders", methods=["POST"])
    def api_add_folder() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        if not _is_host_client():
            return jsonify({"error": "Only the PC host can register new folders."}), 403
        body = request.get_json(silent=True) or {}
        raw_path = str(body.get("root_path") or "").strip()
        label = safe_strip_control(body.get("label") or "", 80)
        try:
            root_real = validate_root_folder(raw_path)
        except SecurityError as exc:
            return jsonify({"error": str(exc)}), 400
        folder = active_store.add_folder(label or root_real.name, str(root_real), watch_active=True, is_demo=False)
        try:
            idx_res = indexer.index_folder(folder["id"], force=False, actor=_actor_name())
        except IndexerError as exc:
            return jsonify({"error": str(exc), "folder": folder}), 400
        return jsonify({"folder": active_store.get_folder(folder["id"]), "index": idx_res}), 201

    @app.route("/api/folders/<folder_id>/reindex", methods=["POST"])
    def api_reindex_folder(folder_id: str) -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        body = request.get_json(silent=True) or {}
        force = bool(body.get("force", False))
        try:
            res = indexer.index_folder(folder_id, force=force, actor=_actor_name())
            return jsonify({"ok": True, "index": res, "folder": active_store.get_folder(folder_id)})
        except IndexerError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.route("/api/folders/reindex-all", methods=["POST"])
    def api_reindex_all() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        results = indexer.index_all_folders(force=False, actor=_actor_name())
        return jsonify({"ok": True, "results": results, "totals": active_store.dashboard_totals()})

    @app.route("/api/folders/<folder_id>", methods=["DELETE"])
    def api_delete_folder(folder_id: str) -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        if not active_store.remove_folder(folder_id):
            return jsonify({"error": "Folder not found."}), 404
        active_store.log_activity("folder_removed", "Removed watch folder", f"Removed folder {folder_id[:8]} from index.", actor=_actor_name())
        return jsonify({"ok": True})

    # --- Library, Authorized File Download, Thumbnails ---

    @app.route("/api/files", methods=["GET"])
    def api_list_files() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        file_type = (request.args.get("file_type") or "").strip().lower()
        query = (request.args.get("q") or "").strip()[:2000]
        folder_id = (request.args.get("folder_id") or "").strip()
        try:
            limit = int(request.args.get("limit", 200))
            offset = int(request.args.get("offset", 0))
        except (TypeError, ValueError, OverflowError):
            return jsonify({"error": "Invalid library pagination."}), 400
        if not (1 <= limit <= 200 and 0 <= offset <= 1_000_000):
            return jsonify({"error": "Library pagination is outside supported bounds."}), 400
        rows = active_store.list_files(file_type=file_type, folder_id=folder_id, query=query,
                                       limit=limit + 1, offset=offset)
        return jsonify({"files": rows[:limit], "offset": offset, "has_more": len(rows) > limit})

    @app.route("/api/files/<file_id>/download", methods=["GET"])
    def api_download_file(file_id: str) -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        file_row = active_store.get_file(file_id)
        if file_row is None:
            return jsonify({"error": "File not found."}), 404
        try:
            real_path = resolve_authorized_file(file_row["folder_root"], file_row["abs_path"])
        except SecurityError as exc:
            return jsonify({"error": str(exc)}), 403

        try:
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            descriptor = os.open(real_path, flags)
            try:
                handle = os.fdopen(descriptor, "rb")
            except Exception:
                os.close(descriptor)
                raise
        except OSError:
            return jsonify({"error": "Indexed file is no longer readable."}), 409
        try:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise SecurityError("Source is not a regular file.")
            digest = hashlib.sha256()
            # A registered pathname can be reused for a different file. Verify exact indexed bytes.
            if before.st_size != file_row["size_bytes"] or before.st_mtime_ns != file_row["mtime_ns"]:
                raise SecurityError("Source changed since indexing; rescan before downloading.")
            for chunk in iter(lambda: handle.read(_STREAM_CHUNK_SIZE), b""):
                digest.update(chunk)
            after = os.fstat(handle.fileno())
            if (
                not file_row.get("sha256")
                or not hmac.compare_digest(digest.hexdigest(), file_row["sha256"])
                or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            ):
                raise SecurityError("Source changed since indexing; rescan before downloading.")
            handle.seek(0)
        except (OSError, SecurityError):
            handle.close()
            return jsonify({"error": "Source changed or became unreadable; force a reindex before downloading."}), 409

        def _stream() -> Iterator[bytes]:
            try:
                while True:
                    chunk = handle.read(_STREAM_CHUNK_SIZE)
                    if not chunk:
                        break
                    yield chunk
            finally:
                handle.close()

        resp = Response(stream_with_context(_stream()), mimetype="application/octet-stream")
        resp.call_on_close(handle.close)
        resp.headers["Content-Disposition"] = format_attachment_header(file_row["file_name"])
        resp.headers["Content-Security-Policy"] = _DOWNLOAD_CSP
        return resp

    @app.route("/api/thumbs/<thumb_name>", methods=["GET"])
    def api_serve_thumb(thumb_name: str) -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        safe_name = Path(thumb_name).name
        if not _SAFE_THUMB_RE.fullmatch(safe_name):
            return jsonify({"error": "Invalid thumbnail name."}), 400
        if not active_store.has_thumbnail(safe_name):
            return jsonify({"error": "Thumbnail not found."}), 404
        try:
            target = resolve_authorized_file(active_store.thumb_dir, active_store.thumb_dir / safe_name)
        except SecurityError:
            return jsonify({"error": "Thumbnail not found."}), 404
        return send_file(target, mimetype="image/jpeg", max_age=0)

    # --- Devices & PIN ---

    @app.route("/api/devices/rotate-pin", methods=["POST"])
    def api_rotate_pin() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        if not _is_host_client():
            return jsonify({"error": "Only the PC host can rotate the pairing PIN."}), 403
        new_pin = _rotate_pin()
        active_store.log_activity("pin_rotated", "Pairing PIN rotated", "Issued a new 6-digit PIN; prior paired sessions invalidated.", severity="warning", actor="PC Host")
        return jsonify({"ok": True, "pairing_pin": new_pin})

    @app.route("/api/devices/<device_id>/revoke", methods=["POST"])
    def api_revoke_device(device_id: str) -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        if not active_store.revoke_device(device_id, actor=_actor_name()):
            return jsonify({"error": "Device not found."}), 404
        return jsonify({"ok": True})

    # --- History, Settings, Reports & Offline Export ---

    @app.route("/api/history", methods=["GET"])
    def api_history() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        return jsonify({"history": active_store.list_search_history(limit=50)})

    @app.route("/api/history/clear", methods=["POST"])
    def api_history_clear() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        removed = active_store.clear_search_history()
        active_store.log_activity("history_cleared", "Match history cleared", f"Cleared {removed} search entries.", actor=_actor_name())
        return jsonify({"ok": True, "removed": removed})

    @app.route("/api/settings", methods=["POST"])
    def api_update_settings() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        csrf_err = _require_api_csrf()
        if csrf_err is not None:
            return csrf_err
        body = request.get_json(silent=True) or {}
        try:
            updated = active_store.update_settings(body)
        except (TypeError, ValueError, OverflowError) as exc:
            return jsonify({"error": f"Invalid setting value: {exc}"}), 400
        active_store.log_activity("settings_updated", "Preferences saved", "Updated search weighting or video sampling options.", actor=_actor_name())
        return jsonify({"settings": updated})

    @app.route("/api/export/report", methods=["GET"])
    def api_export_report() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        fmt = (request.args.get("format") or "json").strip().lower()
        content, mimetype, filename = render_report(active_store, fmt)
        resp = Response(content, mimetype=mimetype)
        resp.headers["Content-Disposition"] = format_attachment_header(filename)
        resp.headers["Content-Security-Policy"] = _DOWNLOAD_CSP
        return resp

    @app.route("/api/export/offline-index", methods=["GET"])
    def api_export_offline_index() -> Any:
        auth_err = _require_api_auth()
        if auth_err is not None:
            return auth_err
        try:
            content, mimetype, filename = export_offline_index(active_store, include_text=request.args.get("include_text") == "1")
        except SecurityError as exc:
            return jsonify({"error": str(exc)}), 413
        resp = Response(content, mimetype=mimetype)
        resp.headers["Content-Disposition"] = format_attachment_header(filename)
        resp.headers["Content-Security-Policy"] = _DOWNLOAD_CSP
        return resp

    return app
