"""Backend invariants: transactional index, partial scans, stable sources."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backtrace.indexer import IndexerError, LibraryIndexer
from backtrace.store import BackTraceStore
from backtrace.search import find_sources


class IndexHardening(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.lib = root / "library"
        self.lib.mkdir()
        self.store = BackTraceStore(root / "data")
        self.addCleanup(self.store.close)
        self.indexer = LibraryIndexer(self.store)
        self.folder = self.store.add_folder("QA", str(self.lib))["id"]

    def put(self, name, text="original trustworthy source"):
        path = self.lib / name
        path.write_text(text, encoding="utf-8")
        return path

    def scan(self, **kwargs):
        return self.indexer.index_folder(self.folder, **kwargs)

    def test_failed_entry_replacement_rolls_back_and_restart_preserves(self):
        path = self.put("one.txt")
        self.scan()
        original = self.store.get_file_by_rel(self.folder, "one.txt")
        with self.assertRaises(ValueError):
            self.store.upsert_file_with_entries(
                folder_id=self.folder, rel_path="one.txt", abs_path=str(path),
                file_name="one.txt", file_type="text", ext=".txt",
                size_bytes=1, mtime_ns=0, sha256="", title="bad",
                entries=[{"text_content": "partial"}, {"sort_order": "invalid"}],
            )
        # An unrelated commit must not commit the failed replacement.
        self.store.log_activity("test", "test", "test")
        self.assertEqual(self.store.get_file_by_rel(self.folder, "one.txt")["sha256"], original["sha256"])
        self.assertTrue(find_sources(self.store, query_text="trustworthy", record_history=False)["matches"])

    def test_scan_cap_never_prunes_previous_records(self):
        self.put("z.txt")
        self.scan()
        self.put("a.txt", "new content")
        with mock.patch("backtrace.indexer._MAX_INDEX_FILES_PER_ROOT", 1):
            result = self.scan()
        self.assertEqual(result["removed"], 0)
        self.assertIsNotNone(self.store.get_file_by_rel(self.folder, "z.txt"))
        self.assertTrue(result["warnings"])

    def test_changed_during_parse_is_not_published(self):
        path = self.put("one.txt")
        self.scan()
        original = self.store.get_file_by_rel(self.folder, "one.txt")
        real = self.indexer._extract_file_entries
        def mutate(*args, **kwargs):
            result = real(*args, **kwargs)
            path.write_text("replacement while indexing", encoding="utf-8")
            return result
        with mock.patch.object(self.indexer, "_extract_file_entries", side_effect=mutate):
            result = self.scan(force=True)
        self.assertEqual(result["errors"], 1)
        self.assertEqual(self.store.get_file_by_rel(self.folder, "one.txt")["sha256"], original["sha256"])

    def test_concurrent_scan_is_rejected_without_touching_progress(self):
        self.put("one.txt")
        real = self.indexer._extract_file_entries
        def nested(*args, **kwargs):
            with self.assertRaises(IndexerError):
                self.scan()
            return real(*args, **kwargs)
        with mock.patch.object(self.indexer, "_extract_file_entries", side_effect=nested):
            result = self.scan()
        self.assertEqual(result["errors"], 0)

    def test_complete_scan_prunes_deleted_source(self):
        path = self.put("one.txt")
        self.scan()
        path.unlink()
        self.assertEqual(self.scan()["removed"], 1)
        self.assertEqual(find_sources(self.store, query_text="trustworthy", record_history=False)["match_count"], 0)

    def test_walk_error_never_mistaken_for_deleted_directory(self):
        self.put("one.txt")
        self.scan()

        def inaccessible(path, *, followlinks, onerror):
            onerror(PermissionError("test inaccessible"))
            return iter(())

        with mock.patch("backtrace.indexer.os.walk", side_effect=inaccessible):
            result = self.scan()
        self.assertEqual(result["removed"], 0)
        self.assertTrue(result["warnings"])
        self.assertIsNotNone(self.store.get_file_by_rel(self.folder, "one.txt"))

    def test_oversized_text_preserves_prior_index(self):
        path = self.put("one.txt")
        self.scan()
        path.write_text("x" * 1024, encoding="utf-8")
        with mock.patch("backtrace.indexer._MAX_TEXT_FILE_BYTES", 128):
            result = self.scan()
        self.assertEqual(result["errors"], 1)
        self.assertTrue(find_sources(self.store, query_text="trustworthy", record_history=False)["matches"])

    def test_mobile_import_schema_and_invalid_numbers(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("Node not installed")
        script = """
global.window={};
require(process.argv[1]);
const parse=window.BackTraceEngine.parseOfflineIndexJson;
for (const bad of [{schema:'other',entries:[{}]},
                   {schema:'backtrace-offline-index-v1',contains_raw_files:true,entries:[{}]}]) {
  let rejected=false;
  try { parse(JSON.stringify(bad)); } catch (_) { rejected=true; }
  if (!rejected) throw new Error('bad schema accepted');
}
const x=parse(JSON.stringify({schema:'backtrace-offline-index-v1',entries:[{size_bytes:'Infinity',orb_count:-1,timestamp_sec:-4,snippet:'test'}]}));
if(x.entries[0].size_bytes!==0||x.entries[0].orb_count!==0||x.entries[0].timestamp_sec!==null) throw new Error('invalid numbers');
"""
        subprocess.run(["node", "-e", script, str(Path("mobile/engine.js").resolve())], check=True)
