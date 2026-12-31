"""Thread-safe SQLite store for BackTrace indexed library, devices, history, and settings."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .security import safe_strip_control, validate_root_folder


def index_version_for(ext: str) -> int:
    """Only Markdown needs the new heading-aware index format."""
    return 3 if ext.lower() in (".md", ".markdown") else 2


class StoreError(RuntimeError):
    """Raised when persistent storage operations fail."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def default_data_dir() -> Path:
    """Resolve user-local persistent application directory."""
    env_override = os.environ.get("BACKTRACE_DATA_DIR", "").strip()
    if env_override:
        return Path(env_override).expanduser().resolve()
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "BackTrace"
    return Path.home() / ".backtrace"


_DEFAULT_SETTINGS: Dict[str, Any] = {
    "video_interval_seconds": 10,
    "video_max_frames": 90,
    "visual_weight": 0.65,
    "text_weight": 0.35,
    "max_results": 12,
    "min_confidence_pct": 18,
    "include_ocr": True,
}


class BackTraceStore:
    """SQLite WAL database backing BackTrace folders, files, entries, history, and pairing."""

    def __init__(self, data_dir: Optional[str | Path] = None) -> None:
        self.data_dir = Path(data_dir).resolve() if data_dir is not None else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.thumb_dir = self.data_dir / "thumbs"
        self.thumb_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "backtrace.sqlite3"
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=20.0)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA trusted_schema=OFF")
            self._init_schema()
            self._seed_defaults()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS folders (
                id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                root_path TEXT NOT NULL UNIQUE,
                enabled INTEGER NOT NULL DEFAULT 1,
                watch_active INTEGER NOT NULL DEFAULT 1,
                is_demo INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ready',
                last_indexed_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS files (
                id TEXT PRIMARY KEY,
                folder_id TEXT NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
                rel_path TEXT NOT NULL,
                abs_path TEXT NOT NULL,
                file_name TEXT NOT NULL,
                file_type TEXT NOT NULL,
                ext TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                sha256 TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                indexed_at TEXT NOT NULL,
                index_version INTEGER NOT NULL DEFAULT 2,
                UNIQUE(folder_id, rel_path)
            );

            CREATE TABLE IF NOT EXISTS entries (
                id TEXT PRIMARY KEY,
                file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                entry_type TEXT NOT NULL,
                locator TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                heading TEXT NOT NULL DEFAULT '',
                text_content TEXT NOT NULL DEFAULT '',
                snippet TEXT NOT NULL DEFAULT '',
                dhash TEXT NOT NULL DEFAULT '',
                ahash TEXT NOT NULL DEFAULT '',
                center_dhash TEXT NOT NULL DEFAULT '',
                center_ahash TEXT NOT NULL DEFAULT '',
                tile_sig_json TEXT NOT NULL DEFAULT '[]',
                color_hist_json TEXT NOT NULL DEFAULT '[]',
                orb_count INTEGER NOT NULL DEFAULT 0,
                timestamp_sec REAL,
                thumb_name TEXT NOT NULL DEFAULT '',
                meta_json TEXT NOT NULL DEFAULT '{}',
                is_demo INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_entries_file ON entries(file_id);
            CREATE INDEX IF NOT EXISTS idx_entries_dhash ON entries(dhash);
            CREATE INDEX IF NOT EXISTS idx_entries_thumb ON entries(thumb_name);

            CREATE TABLE IF NOT EXISTS search_history (
                id TEXT PRIMARY KEY,
                query_kind TEXT NOT NULL,
                query_label TEXT NOT NULL,
                query_text TEXT NOT NULL DEFAULT '',
                top_match_title TEXT NOT NULL DEFAULT '',
                top_match_locator TEXT NOT NULL DEFAULT '',
                top_confidence REAL NOT NULL DEFAULT 0.0,
                result_count INTEGER NOT NULL DEFAULT 0,
                results_json TEXT NOT NULL DEFAULT '[]',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                connection_mode TEXT NOT NULL,
                token_hash TEXT NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS activity_log (
                id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                title TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                severity TEXT NOT NULL DEFAULT 'info',
                actor TEXT NOT NULL DEFAULT 'PC Host',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            );
            """
        )
        if "index_version" not in {r[1] for r in self._conn.execute("PRAGMA table_info(files)")}:
            self._conn.execute("ALTER TABLE files ADD COLUMN index_version INTEGER NOT NULL DEFAULT 1")
        self._conn.commit()

    def _seed_defaults(self) -> None:
        for key, val in _DEFAULT_SETTINGS.items():
            self._conn.execute(
                "INSERT OR IGNORE INTO settings (key, value_json) VALUES (?, ?)",
                (key, json.dumps(val)),
            )
        self._conn.commit()

    # --- Settings ---

    def get_settings(self) -> Dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value_json FROM settings").fetchall()
        data = dict(_DEFAULT_SETTINGS)
        for row in rows:
            try:
                data[row["key"]] = json.loads(row["value_json"])
            except json.JSONDecodeError:
                pass
        return data

    def update_settings(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock, self._conn:
            current = self.get_settings()
            for key in ("visual_weight", "text_weight", "video_interval_seconds", "video_max_frames", "max_results", "min_confidence_pct"):
                if key in updates and not math.isfinite(float(updates[key])):
                    raise ValueError(f"{key} must be finite")
            if "video_interval_seconds" in updates:
                val = max(2, min(120, int(updates["video_interval_seconds"])))
                current["video_interval_seconds"] = val
            if "video_max_frames" in updates:
                val = max(5, min(300, int(updates["video_max_frames"])))
                current["video_max_frames"] = val
            if "visual_weight" in updates:
                vw = max(0.0, min(1.0, float(updates["visual_weight"])))
                current["visual_weight"] = round(vw, 2)
                current["text_weight"] = round(1.0 - vw, 2)
            elif "text_weight" in updates:
                tw = max(0.0, min(1.0, float(updates["text_weight"])))
                current["text_weight"] = round(tw, 2)
                current["visual_weight"] = round(1.0 - tw, 2)
            if "max_results" in updates:
                current["max_results"] = max(3, min(50, int(updates["max_results"])))
            if "min_confidence_pct" in updates:
                current["min_confidence_pct"] = max(0, min(90, int(updates["min_confidence_pct"])))
            if "include_ocr" in updates:
                current["include_ocr"] = bool(updates["include_ocr"])

            for key, val in current.items():
                self._conn.execute(
                    "INSERT INTO settings (key, value_json) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                    (key, json.dumps(val)),
                )
        return current

    # --- Folders ---

    def add_folder(
        self,
        label: str,
        root_path: str,
        *,
        watch_active: bool = True,
        is_demo: bool = False,
    ) -> Dict[str, Any]:
        # Store the resolved name once, at explicit registration. Windows may
        # expand an 8.3 temporary-directory alias or normalize a drive path;
        # comparing the original spelling against realpath later would reject
        # legitimate roots. Never re-resolve and overwrite existing roots
        # during a scan, since that would bless a redirected ancestor.
        root_path = str(validate_root_folder(root_path))
        folder_id = str(uuid.uuid4())
        now = _utc_now()
        clean_label = safe_strip_control(label, 80) or Path(root_path).name or "Library Folder"
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM folders WHERE root_path = ?",
                (root_path,),
            ).fetchone()
            if existing is not None:
                self._conn.execute(
                    "UPDATE folders SET label = ?, watch_active = ?, enabled = 1, is_demo = ? WHERE id = ?",
                    (clean_label, 1 if watch_active else 0, 1 if is_demo else 0, existing["id"]),
                )
                self._conn.commit()
                return self.get_folder(existing["id"]) or {}
            self._conn.execute(
                """
                INSERT INTO folders (id, label, root_path, enabled, watch_active, is_demo, status, created_at)
                VALUES (?, ?, ?, 1, ?, ?, 'ready', ?)
                """,
                (folder_id, clean_label, root_path, 1 if watch_active else 0, 1 if is_demo else 0, now),
            )
            self._conn.commit()
        return self.get_folder(folder_id) or {}

    def get_folder(self, folder_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT f.*,
                       COUNT(DISTINCT fi.id) AS file_count,
                       COUNT(DISTINCT e.id) AS entry_count,
                       COALESCE(SUM(DISTINCT fi.size_bytes), 0) AS total_bytes_approx
                FROM folders f
                LEFT JOIN files fi ON fi.folder_id = f.id
                LEFT JOIN entries e ON e.file_id = fi.id
                WHERE f.id = ?
                GROUP BY f.id
                """,
                (folder_id,),
            ).fetchone()
            if row is None:
                return None
            total_bytes = self._conn.execute(
                "SELECT COALESCE(SUM(size_bytes), 0) AS total FROM files WHERE folder_id = ?",
                (folder_id,),
            ).fetchone()["total"]
        data = dict(row)
        data["enabled"] = bool(data["enabled"])
        data["watch_active"] = bool(data["watch_active"])
        data["is_demo"] = bool(data["is_demo"])
        data["total_bytes"] = int(total_bytes)
        data.pop("total_bytes_approx", None)
        return data

    def list_folders(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM folders ORDER BY is_demo ASC, created_at DESC"
            ).fetchall()
        out = []
        for row in rows:
            item = self.get_folder(row["id"])
            if item is not None:
                out.append(item)
        return out

    def update_folder_status(self, folder_id: str, status: str, *, last_indexed_at: Optional[str] = None) -> None:
        with self._lock:
            if last_indexed_at:
                self._conn.execute(
                    "UPDATE folders SET status = ?, last_indexed_at = ? WHERE id = ?",
                    (safe_strip_control(status, 40), last_indexed_at, folder_id),
                )
            else:
                self._conn.execute(
                    "UPDATE folders SET status = ? WHERE id = ?",
                    (safe_strip_control(status, 40), folder_id),
                )
            self._conn.commit()

    def remove_folder(self, folder_id: str) -> bool:
        with self._lock:
            thumbs = self._conn.execute(
                """
                SELECT e.thumb_name FROM entries e
                JOIN files fi ON fi.id = e.file_id
                WHERE fi.folder_id = ? AND e.thumb_name != ''
                """,
                (folder_id,),
            ).fetchall()
            cur = self._conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
            self._conn.commit()
        for row in thumbs:
            self._safe_delete_thumb(row["thumb_name"])
        return cur.rowcount > 0

    def has_thumbnail(self, thumb_name: str) -> bool:
        """Only committed index thumbnails may be served; crash-orphaned images are private."""
        with self._lock:
            return self._conn.execute(
                "SELECT 1 FROM entries WHERE thumb_name = ? LIMIT 1", (thumb_name,)
            ).fetchone() is not None

    def _safe_delete_thumb(self, thumb_name: str) -> None:
        if not thumb_name:
            return
        safe_name = Path(thumb_name).name
        target = self.thumb_dir / safe_name
        try:
            if target.is_file() and target.resolve().parent == self.thumb_dir.resolve():
                target.unlink()
        except OSError:
            pass

    # --- Files & Entries ---

    def get_file_by_rel(self, folder_id: str, rel_path: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM files WHERE folder_id = ? AND rel_path = ?",
                (folder_id, rel_path),
            ).fetchone()
        return dict(row) if row is not None else None

    def get_file(self, file_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT fi.*, fo.root_path AS folder_root, fo.label AS folder_label,
                       COUNT(e.id) AS entry_count
                FROM files fi
                JOIN folders fo ON fo.id = fi.folder_id
                LEFT JOIN entries e ON e.file_id = fi.id
                WHERE fi.id = ?
                GROUP BY fi.id
                """,
                (file_id,),
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["is_demo"] = bool(data["is_demo"])
        return data

    def upsert_file_with_entries(
        self,
        *,
        folder_id: str,
        rel_path: str,
        abs_path: str,
        file_name: str,
        file_type: str,
        ext: str,
        size_bytes: int,
        mtime_ns: int,
        sha256: str,
        title: str,
        entries: List[Dict[str, Any]],
        is_demo: bool = False,
    ) -> str:
        now = _utc_now()
        old_thumbs: List[str] = []
        with self._lock, self._conn:
            existing = self._conn.execute(
                "SELECT id FROM files WHERE folder_id = ? AND rel_path = ?",
                (folder_id, rel_path),
            ).fetchone()
            if existing is not None:
                file_id = str(existing["id"])
                rows = self._conn.execute(
                    "SELECT thumb_name FROM entries WHERE file_id = ? AND thumb_name != ''",
                    (file_id,),
                ).fetchall()
                old_thumbs = [r["thumb_name"] for r in rows]
                self._conn.execute("DELETE FROM entries WHERE file_id = ?", (file_id,))
                self._conn.execute(
                    """
                    UPDATE files SET abs_path=?, file_name=?, file_type=?, ext=?,
                        size_bytes=?, mtime_ns=?, sha256=?, title=?, is_demo=?, indexed_at=?, index_version=?
                    WHERE id=?
                    """,
                    (
                        abs_path, file_name, file_type, ext,
                        int(size_bytes), int(mtime_ns), sha256,
                        safe_strip_control(title, 180) or file_name,
                        1 if is_demo else 0, now, index_version_for(ext), file_id,
                    ),
                )
            else:
                file_id = str(uuid.uuid4())
                self._conn.execute(
                    """
                    INSERT INTO files (
                        id, folder_id, rel_path, abs_path, file_name, file_type, ext,
                        size_bytes, mtime_ns, sha256, title, is_demo, indexed_at, index_version
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        file_id, folder_id, rel_path, abs_path, file_name, file_type, ext,
                        int(size_bytes), int(mtime_ns), sha256,
                        safe_strip_control(title, 180) or file_name,
                        1 if is_demo else 0, now, index_version_for(ext),
                    ),
                )

            new_thumbs = set()
            for idx, ent in enumerate(entries):
                ent_id = str(uuid.uuid4())
                thumb_name = str(ent.get("thumb_name") or "")
                if thumb_name:
                    new_thumbs.add(thumb_name)
                self._conn.execute(
                    """
                    INSERT INTO entries (
                        id, file_id, entry_type, locator, sort_order, heading,
                        text_content, snippet, dhash, ahash, center_dhash, center_ahash,
                        tile_sig_json, color_hist_json, orb_count, timestamp_sec,
                        thumb_name, meta_json, is_demo
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ent_id,
                        file_id,
                        str(ent.get("entry_type") or "section"),
                        safe_strip_control(ent.get("locator") or "", 120),
                        int(ent.get("sort_order", idx)),
                        safe_strip_control(ent.get("heading") or "", 180),
                        str(ent.get("text_content") or "")[:32000],
                        safe_strip_control(ent.get("snippet") or "", 320),
                        str(ent.get("dhash") or ""),
                        str(ent.get("ahash") or ""),
                        str(ent.get("center_dhash") or ""),
                        str(ent.get("center_ahash") or ""),
                        json.dumps(ent.get("tile_sig") or []),
                        json.dumps(ent.get("color_hist") or []),
                        int(ent.get("orb_count") or 0),
                        ent.get("timestamp_sec"),
                        thumb_name,
                        json.dumps(ent.get("meta") or {}),
                        1 if is_demo else 0,
                    ),
                )
        for old_t in old_thumbs:
            if old_t not in new_thumbs:
                self._safe_delete_thumb(old_t)
        return file_id

    def prune_missing_files(self, folder_id: str, valid_rel_paths: set[str]) -> int:
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT id, rel_path FROM files WHERE folder_id = ?",
                (folder_id,),
            ).fetchall()
            removed = 0
            old_thumbs: List[str] = []
            for row in rows:
                if row["rel_path"] not in valid_rel_paths:
                    trows = self._conn.execute(
                        "SELECT thumb_name FROM entries WHERE file_id = ? AND thumb_name != ''",
                        (row["id"],),
                    ).fetchall()
                    old_thumbs.extend(r["thumb_name"] for r in trows)
                    self._conn.execute("DELETE FROM files WHERE id = ?", (row["id"],))
                    removed += 1
        for t in old_thumbs:
            self._safe_delete_thumb(t)
        return removed

    def list_files(
        self,
        *,
        file_type: str = "",
        folder_id: str = "",
        query: str = "",
        limit: int = 200,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        sql = [
            """
            SELECT fi.*, fo.label AS folder_label, fo.root_path AS folder_root,
                   COUNT(e.id) AS entry_count,
                   MAX(CASE WHEN e.dhash != '' THEN 1 ELSE 0 END) AS has_visual,
                   MAX(CASE WHEN e.thumb_name != '' THEN e.thumb_name ELSE '' END) AS preview_thumb
            FROM files fi
            JOIN folders fo ON fo.id = fi.folder_id
            LEFT JOIN entries e ON e.file_id = fi.id
            WHERE 1=1
            """
        ]
        params: List[Any] = []
        if file_type:
            sql.append("AND fi.file_type = ?")
            params.append(file_type.lower())
        if folder_id:
            sql.append("AND fi.folder_id = ?")
            params.append(folder_id)
        if query:
            like = f"%{query.strip().lower()}%"
            sql.append("AND (LOWER(fi.file_name) LIKE ? OR LOWER(fi.title) LIKE ? OR LOWER(fi.rel_path) LIKE ?)")
            params.extend([like, like, like])
        sql.append("GROUP BY fi.id ORDER BY fi.indexed_at DESC, fi.id LIMIT ? OFFSET ?")
        params.extend([max(1, min(500, int(limit))), max(0, min(1_000_000, int(offset)))])
        with self._lock:
            rows = self._conn.execute(" ".join(sql), params).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["is_demo"] = bool(item["is_demo"])
            item["has_visual"] = bool(item["has_visual"])
            out.append(item)
        return out

    def list_all_entries_for_search(self, *, file_type: str = "") -> List[Dict[str, Any]]:
        sql = """
            SELECT e.*, fi.file_name, fi.title AS file_title, fi.file_type,
                   fi.rel_path, fi.size_bytes, fi.ext, fi.sha256, fi.folder_id,
                   fo.label AS folder_label, fo.root_path AS folder_root
            FROM entries e
            JOIN files fi ON fi.id = e.file_id
            JOIN folders fo ON fo.id = fi.folder_id
        """
        params: List[Any] = []
        if file_type:
            sql += " WHERE fi.file_type = ?"
            params.append(file_type.lower())
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            try:
                item["tile_sig"] = json.loads(item.pop("tile_sig_json") or "[]")
            except json.JSONDecodeError:
                item["tile_sig"] = []
            try:
                item["color_hist"] = json.loads(item.pop("color_hist_json") or "[]")
            except json.JSONDecodeError:
                item["color_hist"] = []
            try:
                item["meta"] = json.loads(item.pop("meta_json") or "{}")
            except json.JSONDecodeError:
                item["meta"] = {}
            item["is_demo"] = bool(item["is_demo"])
            out.append(item)
        return out

    def get_entry(self, entry_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT e.*, fi.file_name, fi.title AS file_title, fi.file_type,
                       fi.rel_path, fi.abs_path, fi.size_bytes, fi.ext,
                       fo.label AS folder_label, fo.root_path AS folder_root
                FROM entries e
                JOIN files fi ON fi.id = e.file_id
                JOIN folders fo ON fo.id = fi.folder_id
                WHERE e.id = ?
                """,
                (entry_id,),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["is_demo"] = bool(item["is_demo"])
        try:
            item["meta"] = json.loads(item.pop("meta_json") or "{}")
        except json.JSONDecodeError:
            item["meta"] = {}
        item.pop("tile_sig_json", None)
        item.pop("color_hist_json", None)
        return item

    # --- Search History ---

    def record_search(
        self,
        *,
        query_kind: str,
        query_label: str,
        query_text: str,
        matches: List[Dict[str, Any]],
        is_demo: bool = False,
    ) -> Dict[str, Any]:
        sid = str(uuid.uuid4())
        now = _utc_now()
        top = matches[0] if matches else {}
        compact = [
            {
                "entry_id": m.get("entry_id", ""),
                "file_id": m.get("file_id", ""),
                "file_name": m.get("file_name", ""),
                "file_type": m.get("file_type", ""),
                "locator": m.get("locator", ""),
                "confidence": m.get("confidence", 0),
                "badge": m.get("badge", ""),
                "tier": m.get("tier", ""),
                "match_reason": m.get("match_reason", ""),
                "snippet": m.get("snippet", ""),
                "thumb_name": m.get("thumb_name", ""),
            }
            for m in matches[:12]
        ]
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO search_history (
                    id, query_kind, query_label, query_text,
                    top_match_title, top_match_locator, top_confidence,
                    result_count, results_json, is_demo, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    safe_strip_control(query_kind, 24),
                    safe_strip_control(query_label, 140),
                    safe_strip_control(query_text, 400),
                    safe_strip_control(str(top.get("file_name") or ""), 140),
                    safe_strip_control(str(top.get("locator") or ""), 100),
                    float(top.get("confidence") or 0.0),
                    len(matches),
                    json.dumps(compact),
                    1 if is_demo else 0,
                    now,
                ),
            )
            self._conn.commit()
        return self.get_search_history_item(sid) or {}

    def get_search_history_item(self, search_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM search_history WHERE id = ?", (search_id,)).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["is_demo"] = bool(data["is_demo"])
        try:
            data["results"] = json.loads(data.pop("results_json") or "[]")
        except json.JSONDecodeError:
            data["results"] = []
        return data

    def list_search_history(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM search_history ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (max(1, min(200, int(limit))),),
            ).fetchall()
        out = []
        for row in rows:
            data = dict(row)
            data["is_demo"] = bool(data["is_demo"])
            try:
                data["results"] = json.loads(data.pop("results_json") or "[]")
            except json.JSONDecodeError:
                data["results"] = []
            out.append(data)
        return out

    def clear_search_history(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM search_history")
            self._conn.commit()
            return cur.rowcount

    # --- Devices ---

    def add_device(
        self,
        *,
        name: str,
        connection_mode: str,
        token_hash: str,
        is_demo: bool = False,
    ) -> Dict[str, Any]:
        did = str(uuid.uuid4())
        now = _utc_now()
        clean_name = safe_strip_control(name, 80) or "Paired Device"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO devices (id, name, connection_mode, token_hash, revoked, is_demo, created_at, last_seen_at)
                VALUES (?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (did, clean_name, safe_strip_control(connection_mode, 24), token_hash, 1 if is_demo else 0, now, now),
            )
            self._conn.commit()
        return self.get_device(did) or {}

    def get_device(self, device_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, name, connection_mode, revoked, is_demo, created_at, last_seen_at FROM devices WHERE id = ?",
                (device_id,),
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["revoked"] = bool(data["revoked"])
        data["is_demo"] = bool(data["is_demo"])
        return data

    def is_device_active(self, device_id: str) -> bool:
        if not device_id:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT revoked FROM devices WHERE id = ?",
                (device_id,),
            ).fetchone()
        return row is not None and not bool(row["revoked"])

    def touch_device(self, device_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE devices SET last_seen_at = ? WHERE id = ?",
                (_utc_now(), device_id),
            )
            self._conn.commit()

    def revoke_device(self, device_id: str, actor: str = "PC Host") -> bool:
        with self._lock:
            cur = self._conn.execute("UPDATE devices SET revoked = 1 WHERE id = ?", (device_id,))
            self._conn.commit()
        if cur.rowcount > 0:
            self.log_activity("device_revoked", "Device disconnected", f"Revoked session {device_id[:8]}.", severity="warning", actor=actor)
            return True
        return False

    def list_devices(self, include_revoked: bool = True) -> List[Dict[str, Any]]:
        sql = "SELECT id, name, connection_mode, revoked, is_demo, created_at, last_seen_at FROM devices"
        if not include_revoked:
            sql += " WHERE revoked = 0"
        sql += " ORDER BY revoked ASC, last_seen_at DESC"
        with self._lock:
            rows = self._conn.execute(sql).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["revoked"] = bool(item["revoked"])
            item["is_demo"] = bool(item["is_demo"])
            out.append(item)
        return out

    # --- Activity Log ---

    def log_activity(
        self,
        event_type: str,
        title: str,
        detail: str = "",
        *,
        severity: str = "info",
        actor: str = "PC Host",
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO activity_log (id, event_type, title, detail, severity, actor, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    safe_strip_control(event_type, 40),
                    safe_strip_control(title, 120),
                    safe_strip_control(detail, 320),
                    safe_strip_control(severity, 20),
                    safe_strip_control(actor, 60),
                    _utc_now(),
                ),
            )
            self._conn.commit()

    def list_activity(self, limit: int = 80) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM activity_log ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (max(1, min(300, int(limit))),),
            ).fetchall()
        return [dict(row) for row in rows]

    # --- Totals & Demo Helpers ---

    def dashboard_totals(self) -> Dict[str, Any]:
        with self._lock:
            folder_count = int(self._conn.execute("SELECT COUNT(*) FROM folders WHERE enabled = 1").fetchone()[0])
            file_count = int(self._conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])
            entry_count = int(self._conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
            visual_count = int(self._conn.execute("SELECT COUNT(*) FROM entries WHERE dhash != ''").fetchone()[0])
            total_bytes = int(self._conn.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM files").fetchone()[0])
            search_count = int(self._conn.execute("SELECT COUNT(*) FROM search_history").fetchone()[0])
            active_devices = int(self._conn.execute("SELECT COUNT(*) FROM devices WHERE revoked = 0").fetchone()[0])
            last_indexed_row = self._conn.execute("SELECT MAX(indexed_at) FROM files").fetchone()
            type_rows = self._conn.execute(
                """
                SELECT fi.file_type, COUNT(DISTINCT fi.id) AS files, COUNT(e.id) AS entries
                FROM files fi
                LEFT JOIN entries e ON e.file_id = fi.id
                GROUP BY fi.file_type
                """
            ).fetchall()
        by_type = {r["file_type"]: {"files": int(r["files"]), "entries": int(r["entries"])} for r in type_rows}
        return {
            "folder_count": folder_count,
            "file_count": file_count,
            "entry_count": entry_count,
            "visual_count": visual_count,
            "total_bytes": total_bytes,
            "search_count": search_count,
            "active_devices": active_devices,
            "last_indexed_at": last_indexed_row[0] if last_indexed_row else None,
            "by_type": by_type,
        }

    def has_demo_data(self) -> bool:
        with self._lock:
            cnt = int(self._conn.execute("SELECT COUNT(*) FROM folders WHERE is_demo = 1").fetchone()[0])
        return cnt > 0

    def clear_demo_data(self) -> int:
        with self._lock:
            thumbs = self._conn.execute(
                "SELECT thumb_name FROM entries WHERE is_demo = 1 AND thumb_name != ''"
            ).fetchall()
            cur = self._conn.execute("DELETE FROM folders WHERE is_demo = 1")
            self._conn.execute("DELETE FROM search_history WHERE is_demo = 1")
            self._conn.execute("DELETE FROM devices WHERE is_demo = 1")
            self._conn.commit()
        for row in thumbs:
            self._safe_delete_thumb(row["thumb_name"])
        return cur.rowcount

    # --- Compact Offline Index Export ---

    def build_offline_index_payload(self, *, include_text: bool = False) -> Dict[str, Any]:
        """Export safe display fields and complete visual features; full text is opt-in."""
        entries = self.list_all_entries_for_search()
        records = []
        for e in sorted(entries, key=lambda item: (item["file_name"], item["sort_order"])):
            meta = e.get("meta") or {}
            record = {
                "source_id": e["file_id"],
                "file_name": e["file_name"],
                "title": e["file_title"],
                "file_type": e["file_type"],
                "ext": e["ext"],
                "size_bytes": int(e["size_bytes"]),
                "entry_type": e["entry_type"],
                "locator": e["locator"],
                "heading": e["heading"],
                "snippet": e["snippet"][:220],
                "dhash": e["dhash"],
                "ahash": e["ahash"],
                "center_dhash": e["center_dhash"],
                "center_ahash": e["center_ahash"],
                "tile_sig": e["tile_sig"],
                "color_hist": e["color_hist"],
                "has_detail": meta.get("has_detail"),
                "visual_regions": meta.get("visual_regions", []),
                "orb_count": int(e["orb_count"]),
                "timestamp_sec": e["timestamp_sec"],
                "sample_interval_sec": meta.get("sample_interval_sec"),
            }
            if include_text:
                record["text_content"] = e["text_content"]
            records.append(record)
        return {
            "schema": "backtrace-offline-index-v1",
            "generated_at": _utc_now(),
            "entry_count": len(records),
            "text_coverage": "indexed_text" if include_text else "excerpts",
            "contains_raw_files": False,
            "entries": records,
        }
