"""Command-line interface for BackTrace with cp1252-safe output."""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path
from typing import Any, List, Optional

from . import APP_NAME, DEFAULT_HOST, DEFAULT_PORT, __version__
from .demo import load_demo_library
from .indexer import IndexerError, LibraryIndexer
from .report import export_offline_index
from .search import find_sources
from .security import MAX_IMAGE_UPLOAD_BYTES, SecurityError, is_loopback_address, validate_root_folder
from .store import BackTraceStore
from .web import create_app, detect_local_ips


def _safe_print(text: Any) -> None:
    """Print safely even on legacy Windows cp1252 consoles."""
    msg = str(text)
    stream = sys.stdout
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        stream.write(msg + "\n")
    except UnicodeEncodeError:
        safe = msg.encode(encoding, errors="replace").decode(encoding, errors="replace")
        stream.write(safe + "\n")
    stream.flush()


def _cmd_index(args: argparse.Namespace) -> int:
    store = BackTraceStore(data_dir=args.data_dir)
    indexer = LibraryIndexer(store)
    try:
        root_real = validate_root_folder(args.folder)
        folder = store.add_folder(args.label or root_real.name, str(root_real), watch_active=True)
        res = indexer.index_folder(folder["id"], force=bool(args.force), actor="CLI")
        _safe_print(res["summary"])
        if res["warnings"]:
            _safe_print(f"Warnings ({len(res['warnings'])}):")
            for w in res["warnings"][:10]:
                _safe_print(f"  - {w}")
        return 0
    except (SecurityError, IndexerError) as exc:
        _safe_print(f"Error: {exc}")
        return 2
    finally:
        store.close()


def _cmd_find_text(args: argparse.Namespace) -> int:
    store = BackTraceStore(data_dir=args.data_dir)
    try:
        res = find_sources(store, query_text=args.query, limit=args.limit, record_history=True)
        if args.json:
            _safe_print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        if not res["matches"]:
            _safe_print("No matching sources found. Try indexing a folder or running `backtrace demo`.")
            return 0
        _safe_print(f"Found {res['match_count']} match(es) across {res['total_scanned']} indexed items:")
        for i, m in enumerate(res["matches"], start=1):
            _safe_print(f"  {i}. [{m['badge']}] {m['file_name']} -> {m['locator']}")
            _safe_print(f"     {m['match_reason']}")
        return 0
    finally:
        store.close()


def _cmd_find_image(args: argparse.Namespace) -> int:
    store = BackTraceStore(data_dir=args.data_dir)
    try:
        img_path = Path(args.image).expanduser()
        if not img_path.is_file():
            _safe_print(f"Error: Image file not found: {img_path}")
            return 2
        with img_path.open("rb") as image:
            raw = image.read(MAX_IMAGE_UPLOAD_BYTES + 1)
        if len(raw) > MAX_IMAGE_UPLOAD_BYTES:
            raise SecurityError("Image exceeds the 10 MB upload limit.")
        res = find_sources(
            store,
            image_bytes=raw,
            query_text=args.hint or "",
            query_label=img_path.name,
            limit=args.limit,
            record_history=True,
        )
        if args.json:
            _safe_print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        if not res["matches"]:
            _safe_print("No visual matches found.")
            return 0
        _safe_print(f"Found {res['match_count']} visual match(es) for {img_path.name}:")
        for i, m in enumerate(res["matches"], start=1):
            _safe_print(f"  {i}. [{m['badge']}] {m['file_name']} -> {m['locator']}")
            _safe_print(f"     {m['match_reason']}")
        return 0
    except (SecurityError, OSError) as exc:
        _safe_print(f"Error: {exc}")
        return 2
    finally:
        store.close()


def _cmd_export_index(args: argparse.Namespace) -> int:
    store = BackTraceStore(data_dir=args.data_dir)
    try:
        content, _mime, default_name = export_offline_index(store, include_text=args.include_text)
        out_path = Path(args.output or default_name).expanduser()
        out_path.write_text(content, encoding="utf-8")
        _safe_print(f"Exported offline index to {out_path}")
        return 0
    except (SecurityError, OSError) as exc:
        _safe_print(f"Error: {exc}")
        return 2
    finally:
        store.close()


def _cmd_demo(args: argparse.Namespace) -> int:
    store = BackTraceStore(data_dir=args.data_dir)
    indexer = LibraryIndexer(store)
    try:
        res = load_demo_library(store, indexer)
        _safe_print(res["index_summary"]["summary"])
        top = res["demo_screenshot_matches"][:3]
        _safe_print("Top matches for fictional cropped screenshot:")
        for i, m in enumerate(top, start=1):
            _safe_print(f"  {i}. [{m['badge']}] {m['file_name']} -> {m['locator']}")
        return 0
    finally:
        store.close()


def _cmd_web(args: argparse.Namespace) -> int:
    host = args.host
    port = int(args.port)
    store = BackTraceStore(data_dir=args.data_dir)
    if args.demo and not store.has_demo_data():
        load_demo_library(store, LibraryIndexer(store))

    app = create_app(
        store=store,
        host=host,
        port=port,
        pin=args.pin,
        require_pin_local=bool(args.require_pin_local),
        allow_hosts=args.allow_host or None,
    )
    meta = app.extensions["backtrace"]
    pin_val, _is_gen, _epoch, _fp = meta["pin_snapshot"]()
    local_url = f"http://127.0.0.1:{port}"
    _safe_print(f"{APP_NAME} v{__version__} running at {local_url}")
    if not is_loopback_address(host):
        _safe_print(f"Pairing PIN (enter on phone/other PC): {pin_val}")
        for info in detect_local_ips():
            _safe_print(f"  {info['label']}: http://{info['ip']}:{port}")
    if args.open_browser:
        try:
            webbrowser.open(local_url)
        except Exception:
            pass
    try:
        app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)
    except KeyboardInterrupt:
        _safe_print("Shutting down BackTrace.")
    finally:
        store.close()
    return 0


def _cmd_check_updates(_args: argparse.Namespace) -> int:
    _safe_print(f"{APP_NAME} {__version__}")
    _safe_print("Official releases: https://github.com/ayushagarwal-code/BackTrace/releases/latest")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="backtrace", description=f"{APP_NAME} — Local reverse-screenshot source finder")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--data-dir", default=None, help="Override local SQLite/thumbnail data directory")

    sub = parser.add_subparsers(dest="command")

    p_updates = sub.add_parser("check-updates", help="Print installed version and official release URL without network access")
    p_updates.set_defaults(func=_cmd_check_updates)

    p_idx = sub.add_parser("index", help="Index an authorized PC folder")
    p_idx.add_argument("folder", help="Path to folder to index")
    p_idx.add_argument("--label", default="", help="Friendly folder label")
    p_idx.add_argument("--force", action="store_true", help="Re-index unchanged files")
    p_idx.set_defaults(func=_cmd_index)

    p_txt = sub.add_parser("find-text", help="Find source documents matching a text snippet")
    p_txt.add_argument("query", help="Text phrase from screenshot or memory")
    p_txt.add_argument("--limit", type=int, default=8)
    p_txt.add_argument("--json", action="store_true")
    p_txt.set_defaults(func=_cmd_find_text)

    p_img = sub.add_parser("find-image", help="Find source documents matching a screenshot image")
    p_img.add_argument("image", help="Path to screenshot PNG/JPG/WEBP")
    p_img.add_argument("--hint", default="", help="Optional text clue")
    p_img.add_argument("--limit", type=int, default=8)
    p_img.add_argument("--json", action="store_true")
    p_img.set_defaults(func=_cmd_find_image)

    p_exp = sub.add_parser("export-index", help="Export compact offline JSON index (no raw files)")
    p_exp.add_argument("-o", "--output", default="")
    p_exp.add_argument("--include-text", action="store_true", help="Include all extracted indexed text (private text is exposed in JSON)")
    p_exp.set_defaults(func=_cmd_export_index)

    p_demo = sub.add_parser("demo", help="Generate and index the fictional Demo Study Library")
    p_demo.set_defaults(func=_cmd_demo)

    p_web = sub.add_parser("web", help="Launch the local web dashboard (127.0.0.1:5076 by default)")
    p_web.add_argument("--host", default=DEFAULT_HOST, help="Bind address (use 0.0.0.0 for Tailscale/LAN pairing)")
    p_web.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_web.add_argument("--pin", default=None, help="Optional custom pairing PIN")
    p_web.add_argument("--require-pin-local", action="store_true")
    p_web.add_argument("--allow-host", action="append", default=[])
    p_web.add_argument("--demo", action="store_true", help="Auto-load fictional demo library if missing")
    p_web.add_argument("--open", dest="open_browser", action="store_true", help="Open browser automatically")
    p_web.set_defaults(func=_cmd_web)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        # Default to web dashboard on loopback when launched with no arguments.
        args = parser.parse_args(["web", "--open"])
    return int(args.func(args))
