"""Comprehensive unit and integration tests for BackTrace v1.0.0."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from PIL import Image

from backtrace import media
from backtrace.cli import _safe_print, main as cli_main
from backtrace.demo import build_pure_docx, build_pure_pptx, load_demo_library
from backtrace.indexer import LibraryIndexer, parse_docx_file, parse_pptx_file
from backtrace.report import compute_style_csp_hash, export_offline_index, render_report
from backtrace.search import find_sources
from backtrace.security import (
    PairingRateLimiter,
    SecurityError,
    inspect_zip_safety,
    is_loopback_address,
    resolve_authorized_file,
    sanitize_csv_cell,
    validate_xml_bytes,
)
from backtrace.store import BackTraceStore
from backtrace.web import create_app


class BackTraceCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="bt_test_")
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.store = BackTraceStore(data_dir=self.data_dir)
        self.indexer = LibraryIndexer(self.store)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_demo_library_and_screenshot_matches_pdf_page_14_and_lecture_frame(self) -> None:
        result = load_demo_library(self.store, self.indexer)
        totals = self.store.dashboard_totals()
        self.assertGreaterEqual(totals["file_count"], 6)
        self.assertGreaterEqual(totals["entry_count"], 20)
        self.assertGreaterEqual(totals["visual_count"], 3)

        shot_matches = result["demo_screenshot_matches"]
        self.assertGreaterEqual(len(shot_matches), 2)
        labels = [f"{m['file_name']} -> {m['locator']}" for m in shot_matches]
        self.assertTrue(
            any("Computer_Networks_Handbook.pdf -> Page 14" == lbl for lbl in labels),
            f"Expected PDF Page 14 in matches, got: {labels}",
        )
        self.assertTrue(
            any("Lecture_07_frame_32m16s.png -> 32:16" == lbl for lbl in labels),
            f"Expected Lecture frame 32:16 in matches, got: {labels}",
        )
        self.assertGreaterEqual(shot_matches[0]["confidence"], 65.0)

    def test_bm25_text_ranking_and_highlight_spans(self) -> None:
        load_demo_library(self.store, self.indexer)
        tcp_res = find_sources(self.store, query_text="TCP three-way handshake diagram", record_history=False)
        self.assertGreaterEqual(tcp_res["match_count"], 3)
        top = tcp_res["matches"][0]
        self.assertIn("handshake", top["snippet"].lower())
        self.assertTrue(any(part["match"] for part in top["snippet_parts"]))

        win_res = find_sources(self.store, query_text="Sliding window congestion control AIMD", record_history=False)
        self.assertGreaterEqual(win_res["match_count"], 2)
        files = {m["file_name"] for m in win_res["matches"]}
        self.assertTrue("Semester_Notes.docx" in files or "Study_Cheat_Sheet.md" in files)

    def test_multiformat_and_incremental_indexing(self) -> None:
        lib = self.root / "library"
        lib.mkdir()
        (lib / "notes.md").write_text("# Alpha Topic\n\nQuantum packet buffer notes.\n\n## Beta\n\nFallback queue.\n", encoding="utf-8")
        (lib / "plain.txt").write_text("Reliable transport window calibration guide.\n", encoding="utf-8")
        (lib / "guide.html").write_text("<html><body><script>evil()</script><h1>Header One</h1><p>Useful HTML text body.</p></body></html>", encoding="utf-8")
        (lib / "deck.pptx").write_bytes(build_pure_pptx([("Intro Slide", ["Packet latency chart"]), ("Summary", ["End notes"])]))
        (lib / "doc.docx").write_bytes(build_pure_docx([("Heading1", "Overview", ["Subnet calculations"]), ("Heading2", "Details", ["CIDR table"])]))
        img = Image.new("RGB", (320, 180), (20, 60, 120))
        img.save(lib / "diagram.png", format="PNG")

        folder = self.store.add_folder("Test Lib", str(lib))
        first = self.indexer.index_folder(folder["id"])
        self.assertEqual(first["indexed"], 6)
        self.assertEqual(first["unchanged"], 0)
        self.assertEqual(first["errors"], 0)

        # HTML parser must skip <script> contents.
        html_res = find_sources(self.store, query_text="evil", record_history=False)
        self.assertEqual(html_res["match_count"], 0)

        # Second scan skips unchanged files via size + mtime_ns.
        second = self.indexer.index_folder(folder["id"])
        self.assertEqual(second["indexed"], 0)
        self.assertEqual(second["unchanged"], 6)

        # Removing a file prunes it cleanly.
        (lib / "plain.txt").unlink()
        third = self.indexer.index_folder(folder["id"])
        self.assertEqual(third["removed"], 1)

    def test_xxe_dtd_and_zip_bomb_and_traversal_refusal(self) -> None:
        # DTD / XXE payloads (UTF-8 and UTF-16).
        with self.assertRaises(SecurityError):
            validate_xml_bytes(b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><doc>&xxe;</doc>')
        utf16_xxe = '<!DOCTYPE foo [<!ENTITY a "lol">]><root/>'.encode("utf-16")
        with self.assertRaises(SecurityError):
            validate_xml_bytes(utf16_xxe)

        # DOCX carrying XXE is rejected by parser.
        bad_docx = self.root / "bad_xxe.docx"
        with zipfile.ZipFile(bad_docx, "w") as zf:
            zf.writestr("word/document.xml", '<!DOCTYPE w [<!ENTITY x "boom">]><w:document/>')
        with self.assertRaises(SecurityError):
            parse_docx_file(bad_docx)

        # Zip bomb > 100x compression ratio rejected.
        bomb_path = self.root / "bomb.pptx"
        with zipfile.ZipFile(bomb_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("ppt/slides/slide1.xml", "A" * (512 * 1024))
        with self.assertRaises(SecurityError):
            parse_pptx_file(bomb_path)

        # Zip member path traversal rejected.
        trav_path = self.root / "trav.zip"
        with zipfile.ZipFile(trav_path, "w") as zf:
            zf.writestr("../escape.xml", "<root/>")
        with zipfile.ZipFile(trav_path, "r") as zf:
            with self.assertRaises(SecurityError):
                inspect_zip_safety(zf)

    def test_path_containment_and_graceful_missing_optional_deps(self) -> None:
        folder = self.root / "safe_root"
        folder.mkdir()
        # Production authorization receives the persisted canonical watch root.
        # A Windows TemporaryDirectory may be spelled using an 8.3 alias.
        folder = Path(self.store.add_folder("Safe Root", str(folder))["root_path"])
        inside = folder / "ok.txt"
        inside.write_text("ok", encoding="utf-8")
        outside = self.root / "secret.txt"
        outside.write_text("secret", encoding="utf-8")

        resolved = resolve_authorized_file(folder, inside)
        self.assertEqual(resolved.name, "ok.txt")
        with self.assertRaises(SecurityError):
            resolve_authorized_file(folder, outside)
        with self.assertRaises(SecurityError):
            resolve_authorized_file(folder, folder / ".." / "secret.txt")

        # Graceful fallback when cv2, ffmpeg, and tesseract are absent.
        dummy_video = folder / "lecture.mp4"
        dummy_video.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        with mock.patch.object(media, "cv2", None), mock.patch.object(media, "pytesseract", None), mock.patch("shutil.which", return_value=None):
            caps = media.detect_capabilities()
            self.assertFalse(caps["video_available"])
            self.assertFalse(caps["ocr_available"])
            frames, backend = media.sample_video_frames(dummy_video, interval_seconds=5)
            self.assertEqual(frames, [])
            self.assertEqual(backend, "unavailable")
            text, used = media.extract_ocr_text(Image.new("RGB", (64, 64), (0, 0, 0)))
            self.assertEqual(text, "")
            self.assertFalse(used)

            fo = self.store.add_folder("Video Root", str(folder))
            res = self.indexer.index_folder(fo["id"])
            self.assertEqual(res["errors"], 0)
            self.assertGreaterEqual(res["entries_added"], 1)

    def test_dhash_survives_resize_and_jpeg_recompression(self) -> None:
        src = Image.new("RGB", (800, 450), (15, 22, 34))
        for x in range(40, 760, 120):
            for y in range(40, 410):
                src.putpixel((x, y), (124, 111, 247))
        for y in range(90, 420, 90):
            for x in range(40, 760):
                src.putpixel((x, y), (52, 211, 153))

        fp_orig = media.extract_visual_fingerprint(src)
        resized = src.resize((520, 293), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        resized.save(buf, format="JPEG", quality=60)
        fp_probe = media.extract_visual_fingerprint(buf.getvalue())

        sim, reason = media.compute_visual_similarity(fp_probe, fp_orig)
        self.assertGreaterEqual(sim, 0.80, f"Low visual similarity after resize+JPEG: {sim} ({reason})")

    def test_offline_index_and_reports_and_csp_hash(self) -> None:
        load_demo_library(self.store, self.indexer)
        raw_off, mime_off, name_off = export_offline_index(self.store)
        self.assertIn("application/json", mime_off)
        self.assertTrue(name_off.endswith(".json"))
        off_obj = json.loads(raw_off)
        self.assertEqual(off_obj["schema"], "backtrace-offline-index-v1")
        self.assertFalse(off_obj["contains_raw_files"])
        self.assertNotIn("abs_path", raw_off)
        self.assertNotIn("pin", json.dumps(off_obj["entries"][0]).lower())

        # Formula injection neutralization in CSV.
        self.assertTrue(sanitize_csv_cell("=CMD|'/C calc'!A0").startswith("'="))
        self.assertTrue(sanitize_csv_cell(" +1+2").startswith("' "))
        csv_txt, _, _ = render_report(self.store, "csv")
        self.assertIn("Timestamp,Query Type", csv_txt)

        # Standalone HTML report CSP SHA-256 hash matches embedded <style>.
        html_txt, _, _ = render_report(self.store, "html")
        style_match = re.search(r"<style>(.*?)</style>", html_txt, re.DOTALL)
        self.assertIsNotNone(style_match)
        expected_hash = compute_style_csp_hash(style_match.group(1))
        self.assertIn(expected_hash, html_txt)
        self.assertNotIn("<script", html_txt.lower())

        md_txt, _, _ = render_report(self.store, "md")
        self.assertIn("# BackTrace Report", md_txt)

    def test_cli_cp1252_safe_and_subcommands(self) -> None:
        buf = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        with mock.patch.object(sys, "stdout", buf):
            _safe_print("Match \u2192 Page 14 \u2022 96% \u2713")
            buf.flush()
        self.assertIn("Page 14", buf.buffer.getvalue().decode("cp1252"))

        out_idx = self.root / "offline.json"
        rc_demo = cli_main(["--data-dir", str(self.data_dir), "demo"])
        self.assertEqual(rc_demo, 0)
        rc_txt = cli_main(["--data-dir", str(self.data_dir), "find-text", "TCP handshake", "--json"])
        self.assertEqual(rc_txt, 0)
        rc_exp = cli_main(["--data-dir", str(self.data_dir), "export-index", "-o", str(out_idx)])
        self.assertEqual(rc_exp, 0)
        self.assertTrue(out_idx.is_file())


class BackTraceWebSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="bt_web_")
        self.root = Path(self._tmp.name)
        self.store = BackTraceStore(data_dir=self.root / "data")
        self.now = [100.0]
        self.limiter = PairingRateLimiter(
            max_attempts=3,
            window_seconds=300,
            base_lockout_seconds=30,
            max_lockout_seconds=120,
            time_fn=lambda: self.now[0],
        )
        self.app = create_app(
            store=self.store,
            host="0.0.0.0",
            port=5076,
            pin="246810",
            require_pin_local=True,
            rate_limiter=self.limiter,
            allow_hosts=["198.51.100.10"],
            auto_load_demo=True,
        )
        self.app.config["TESTING"] = True

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _get_csrf(self, client) -> str:
        resp = client.get("/pair", environ_overrides={"REMOTE_ADDR": "198.51.100.25"})
        self.assertEqual(resp.status_code, 200)
        m = re.search(rb'name="csrf_token"\s+value="([^"]+)"', resp.data)
        self.assertIsNotNone(m)
        return m.group(1).decode("ascii")

    def test_host_allowlist_and_loopback_xff_protection(self) -> None:
        client = self.app.test_client()
        bad_host = client.get("/", headers={"Host": "attacker.example:5076"})
        self.assertEqual(bad_host.status_code, 400)
        self.assertFalse(is_loopback_address("198.51.100.5"))
        self.assertTrue(is_loopback_address("127.0.0.1"))
        # Spoofing X-Forwarded-For never grants loopback bypass.
        unauth = client.get(
            "/api/bootstrap",
            headers={"X-Forwarded-For": "127.0.0.1"},
            environ_overrides={"REMOTE_ADDR": "198.51.100.25"},
        )
        self.assertEqual(unauth.status_code, 401)

    def test_pairing_lockout_cookie_csrf_origin_and_pin_rotation(self) -> None:
        client = self.app.test_client()
        env = {"REMOTE_ADDR": "198.51.100.25"}
        csrf = self._get_csrf(client)

        # Wrong PIN x3 triggers 429 Retry-After lockout.
        for attempt in range(3):
            r = client.post(
                "/pair",
                json={"pin": "000000", "device_name": "Phone"},
                headers={"X-CSRF-Token": csrf},
                environ_overrides=env,
            )
            if attempt < 2:
                self.assertEqual(r.status_code, 401)
            else:
                self.assertEqual(r.status_code, 429)
                self.assertIn("Retry-After", r.headers)

        # Advance time past lockout window and pair validly.
        self.now[0] += 35.0
        ok_resp = client.post(
            "/pair",
            json={"pin": "246810", "device_name": "Study Phone"},
            headers={"X-CSRF-Token": csrf},
            environ_overrides=env,
        )
        self.assertEqual(ok_resp.status_code, 200)
        set_cookie = ok_resp.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)

        boot = client.get("/api/bootstrap", environ_overrides=env)
        self.assertEqual(boot.status_code, 200)
        csp = boot.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        new_csrf = boot.get_json()["csrf_token"]

        # Missing CSRF rejected.
        no_csrf = client.post("/api/find", json={"query": "TCP"}, environ_overrides=env)
        self.assertEqual(no_csrf.status_code, 403)

        # Cross-origin rejected even with valid CSRF.
        bad_origin = client.post(
            "/api/find",
            json={"query": "TCP"},
            headers={"X-CSRF-Token": new_csrf, "Origin": "https://evil.example"},
            environ_overrides=env,
        )
        self.assertEqual(bad_origin.status_code, 403)

        # Thumbnail traversal rejected.
        bad_thumb = client.get("/api/thumbs/../../secret.jpg", environ_overrides=env)
        self.assertIn(bad_thumb.status_code, (400, 404))

        # Rotating PIN from local host invalidates paired session.
        host_client = self.app.test_client()
        host_csrf = self._get_csrf(host_client)
        host_pair = host_client.post(
            "/pair",
            json={"pin": "246810", "device_name": "PC"},
            headers={"X-CSRF-Token": host_csrf},
            environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        )
        self.assertEqual(host_pair.status_code, 200)
        h_csrf = host_pair.get_json()["csrf_token"]
        rot = host_client.post(
            "/api/devices/rotate-pin",
            headers={"X-CSRF-Token": h_csrf},
            environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        )
        self.assertEqual(rot.status_code, 200)
        after_rot = client.get("/api/bootstrap", environ_overrides=env)
        self.assertEqual(after_rot.status_code, 401)

    def test_static_hygiene_and_security_rules(self) -> None:
        proj_root = Path(__file__).resolve().parent.parent
        forbidden_color = "#0f172a"
        for folder in (proj_root / "backtrace", proj_root / "docs"):
            if not folder.exists():
                continue
            for fp in folder.rglob("*"):
                if not fp.is_file() or fp.suffix.lower() not in (".py", ".js", ".css", ".html", ".svg", ".md"):
                    continue
                content = fp.read_text(encoding="utf-8", errors="ignore")
                low = content.lower()
                self.assertNotIn(forbidden_color, low, f"Forbidden hex in {fp}")
                self.assertNotIn("reportlab", low, f"Forbidden dependency in {fp}")
                self.assertNotIn("cdn.", low, f"External CDN reference in {fp}")
                if fp.suffix.lower() == ".js":
                    self.assertNotIn("innerhtml", low, f"innerHTML forbidden in {fp}")
                    self.assertNotIn(".style.", content, f"Inline .style. forbidden in {fp}")
                if fp.suffix.lower() == ".html":
                    self.assertNotIn("style=", low, f"Inline style attr forbidden in {fp}")
        for doc_name in ("README.md", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md"):
            doc_txt = (proj_root / doc_name).read_text(encoding="utf-8").lower()
            self.assertNotIn("signed", doc_txt, f"Forbidden wording in {doc_name}")


if __name__ == "__main__":
    unittest.main()
