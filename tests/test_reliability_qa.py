"""Show unconfirmed persisted scan state without mutating shared index state."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from backtrace.indexer import LibraryIndexer
from backtrace.store import BackTraceStore
from backtrace.web import create_app


class ScanStatusReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.lib = self.root / "source"
        self.lib.mkdir()
        self.source = self.lib / "note.txt"
        self.source.write_text("original committed sentinel", encoding="utf-8")
        self.store = BackTraceStore(self.root / "state")
        self.addCleanup(self.store.close)
        self.folder = self.store.add_folder("Same label", str(self.lib))["id"]
        LibraryIndexer(self.store).index_folder(self.folder)
        self.app = create_app(store=self.store)
        self.client = self.app.test_client()
        self.csrf = {"X-CSRF-Token": self.client.get("/api/bootstrap").get_json()["csrf_token"]}

    def state(self, folder_id):
        response = self.client.get("/api/bootstrap")
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        folder = next(row for row in result["folders"] if row["id"] == folder_id)
        return folder, result["progress"]

    def test_interrupted_prior_state_reported_without_mutating_db(self):
        original = self.store.get_file_by_rel(self.folder, "note.txt")
        self.store.update_folder_status(self.folder, "indexing")
        # Fresh app instance has no local scan but persisted state is indexing.
        restarted = create_app(store=self.store)
        client = restarted.test_client()
        data = client.get("/api/bootstrap").get_json()
        self.assertFalse(data["progress"]["running"])
        self.assertEqual(data["folders"][0]["status"], "indexing")
        self.assertEqual(data["folders"][0]["scan_state"], "unconfirmed")
        self.assertEqual(client.get("/api/folders").get_json()["folders"][0]["scan_state"], "unconfirmed")
        self.assertEqual(self.store.get_folder(self.folder)["status"], "indexing")
        self.assertEqual(self.store.get_file_by_rel(self.folder, "note.txt")["sha256"], original["sha256"])
        csrf = {"X-CSRF-Token": data["csrf_token"]}
        retry = client.post(f"/api/folders/{self.folder}/reindex", json={"force": False}, headers=csrf)
        self.assertEqual(retry.status_code, 200)
        folder = client.get("/api/bootstrap").get_json()["folders"][0]
        self.assertEqual(folder["status"], "ready")
        self.assertEqual(folder["scan_state"], "idle")

    def test_active_local_scan_identified_by_id_not_duplicate_label(self):
        other = self.root / "other"
        other.mkdir()
        different = self.store.add_folder("Same label", str(other))["id"]
        self.store.update_folder_status(different, "indexing")
        self.source.write_text("new version for local scan", encoding="utf-8")
        indexer = self.app.extensions["backtrace"]["indexer"]
        real_extract = indexer._extract_file_entries
        entered = threading.Event()
        resume = threading.Event()
        errors = []
        def pause(*args, **kwargs):
            entered.set()
            if not resume.wait(timeout=10):
                raise RuntimeError("Test timed out")
            return real_extract(*args, **kwargs)
        def scan():
            try:
                indexer.index_folder(self.folder)
            except Exception as exc:
                errors.append(exc)
        with mock.patch.object(indexer, "_extract_file_entries", side_effect=pause):
            worker = threading.Thread(target=scan)
            worker.start()
            try:
                self.assertTrue(entered.wait(timeout=5))
                active, progress = self.state(self.folder)
                self.assertTrue(progress["running"])
                self.assertEqual(progress["folder_id"], self.folder)
                self.assertEqual(active["status"], "indexing")
                self.assertEqual(active["scan_state"], "active_here")
                other_state, _ = self.state(different)
                self.assertEqual(other_state["status"], "indexing")
                self.assertEqual(other_state["scan_state"], "unconfirmed")
            finally:
                resume.set()
                worker.join(timeout=10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        ended, progress = self.state(self.folder)
        self.assertFalse(progress["running"])
        self.assertEqual(ended["scan_state"], "idle")
        self.assertEqual(self.store.get_folder(different)["status"], "indexing")

    def test_unknown_scan_status_is_cautious_in_desktop_ui(self):
        # The actual browser exercise is independent of this static regression.
        source = Path("backtrace/static/app.js").read_text(encoding="utf-8")
        self.assertIn("Scan status unconfirmed", source)
        self.assertIn("another instance", source)
        self.assertIn("If no other scan is active", source)
