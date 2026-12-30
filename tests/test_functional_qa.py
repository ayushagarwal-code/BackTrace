"""Regression coverage for full-library pagination and bounded CLI image input."""
from pathlib import Path
import io
import tempfile
import unittest
from contextlib import redirect_stdout, closing
from unittest.mock import patch
from PIL import Image

from backtrace.cli import main
from backtrace.indexer import LibraryIndexer
from backtrace.security import MAX_IMAGE_UPLOAD_BYTES
from backtrace.store import BackTraceStore
from backtrace.web import create_app


class FunctionalQATests(unittest.TestCase):
    def test_library_pages_filter_full_index_and_validate_bounds(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            library = root / "source"
            library.mkdir()
            Image.new("RGB", (100, 100), (123, 34, 45)).save(library / "z-image.png")
            for i in range(145):
                (library / f"note-{i:03d}.txt").write_text(f"checkpoint {i:03d}", encoding="utf-8")
            with closing(BackTraceStore(data_dir=root / "state")) as store:
                folder = store.add_folder("Synthetic test folder", str(library))
                LibraryIndexer(store).index_folder(folder["id"])
                app = create_app(store=store)
                client = app.test_client()
                self.assertEqual(client.get("/api/bootstrap").get_json()["totals"]["file_count"], 146)
                ids = []
                for offset, expected_more in [(0, True), (60, True), (120, False)]:
                    page = client.get("/api/files", query_string={"limit": 60, "offset": offset})
                    self.assertEqual(page.status_code, 200)
                    body = page.get_json()
                    ids.extend(file["id"] for file in body["files"])
                    self.assertEqual(body["has_more"], expected_more)
                self.assertEqual(len(ids), 146)
                self.assertEqual(len(set(ids)), 146)
                filtered = client.get("/api/files?file_type=image&limit=60").get_json()
                self.assertEqual([f["file_name"] for f in filtered["files"]], ["z-image.png"])
                found = client.get("/api/files?q=note-144.txt").get_json()
                self.assertEqual([f["file_name"] for f in found["files"]], ["note-144.txt"])
                folder_result = client.get("/api/search?q=Synthetic%20test%20folder").get_json()
                self.assertEqual(folder_result["folders"][0]["label"], "Synthetic test folder")
                for invalid in ["limit=0", "limit=201", "offset=-1", "offset=1000001", "limit=NaN"]:
                    self.assertEqual(client.get("/api/files?" + invalid).status_code, 400)

    def test_cli_rejects_oversize_image_before_matching(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / "too-large.png"
            with image.open("wb") as stream:
                stream.truncate(MAX_IMAGE_UPLOAD_BYTES + 1)
            output = io.StringIO()
            with patch("backtrace.cli.find_sources") as find, redirect_stdout(output):
                self.assertEqual(main(["--data-dir", str(root / "state"), "find-image", str(image)]), 2)
            find.assert_not_called()
            self.assertIn("10 MB", output.getvalue())
