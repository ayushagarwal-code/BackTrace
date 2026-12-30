"""Synthetic security/recovery regressions; no user files or network endpoints."""
import io
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from backtrace.indexer import LibraryIndexer, IndexerError
from backtrace.security import SecurityError, inspect_zip_safety
from backtrace.search import find_sources
from backtrace.store import BackTraceStore
from backtrace.web import create_app


class DeepSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.lib = self.root / "library"
        self.lib.mkdir()
        self.store = BackTraceStore(self.root / "db")
        self.indexer = LibraryIndexer(self.store)
        self.folder = self.store.add_folder("Synthetic", str(self.lib))["id"]
        self.app = create_app(store=self.store)
        self.app.testing = True
        self.client = self.app.test_client()
        self.csrf = {"X-CSRF-Token": self.client.get("/api/bootstrap").get_json()["csrf_token"]}

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def index(self):
        return self.indexer.index_folder(self.folder)

    def put(self, text="indexed harmless synthetic contents"):
        p = self.lib / "sample.txt"
        p.write_text(text, encoding="utf-8")
        self.index()
        return p, self.store.get_file_by_rel(self.folder, p.name)

    def test_non_object_json_rejected_without_crash_or_mutation(self):
        for route in ("/api/find", "/api/settings", "/api/folders"):
            with self.subTest(route=route):
                response = self.client.post(route, json=["invalid"], headers=self.csrf)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.store.dashboard_totals()["file_count"], 0)

    def test_stale_file_download_requires_reindex(self):
        p,row = self.put()
        url = "/api/files/" + row["id"] + "/download"
        self.assertEqual(self.client.get(url).data, p.read_bytes())
        p.write_text("different contents now at old path", encoding="utf-8")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn(b"different contents",response.data)
        self.index()
        self.assertEqual(self.client.get(url).data,p.read_bytes())

    def test_unreferenced_thumbnail_not_accessible(self):
        (self.store.thumb_dir / "orphan-test.jpg").write_bytes(b"synthetic stale thumbnail")
        self.assertEqual(self.client.get("/api/thumbs/orphan-test.jpg").status_code, 404)

    def test_registered_root_is_canonical_even_for_noncanonical_input(self):
        # TemporaryDirectory may use a Windows short pathname. Assert that
        # registration, rather than a later scan, expands that alias.
        self.assertEqual(self.store.get_folder(self.folder)["root_path"],
                         str(Path(os.path.realpath(self.lib))))
        alias = str(self.lib / ".." / self.lib.name)
        duplicate = self.store.add_folder("Same library", alias)
        self.assertEqual(duplicate["id"], self.folder)
        self.assertEqual(self.index()["errors"], 0)

    def test_registered_root_normalizes_realpath_at_persistence_boundary(self):
        # Emulate an OS that expands a short/aliased spelling. Even on POSIX
        # the store must persist the actual directory, not the supplied alias.
        canonical = str(Path(os.path.realpath(self.lib)))
        alias = str(self.root / "SHORT~1")
        with mock.patch("backtrace.security.os.path.realpath", return_value=canonical):
            duplicate = self.store.add_folder("Alias library", alias)
        self.assertEqual(duplicate["id"], self.folder)
        self.assertEqual(duplicate["root_path"], canonical)

    def test_redirected_registered_root_is_not_reindexed(self):
        ancestor = self.root / "original"
        ancestor.mkdir()
        registered = ancestor / "shared"
        registered.mkdir()
        other = self.root / "substitute"
        other.mkdir()
        (other / "shared").mkdir()
        (other / "shared" / "unrelated.txt").write_text("unrelated dummy source")
        fid = self.store.add_folder("Registered", str(registered))["id"]
        ancestor.rename(self.root / "original-moved")
        try:
            ancestor.symlink_to(other, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks not available")
        with self.assertRaises(IndexerError):
            self.indexer.index_folder(fid)
        self.assertIsNone(self.store.get_file_by_rel(fid, "unrelated.txt"))

    def test_duplicate_archive_paths_rejected(self):
        import warnings
        buf=io.BytesIO()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore",UserWarning)
            with zipfile.ZipFile(buf,"w") as zf:
                zf.writestr("word/document.xml","first")
                zf.writestr("word/document.xml","second")
        buf.seek(0)
        with zipfile.ZipFile(buf) as zf:
            with self.assertRaises(SecurityError):
                inspect_zip_safety(zf)

    def test_oversized_pdf_retains_index(self):
        from pypdf import PdfWriter
        p=self.lib/"small.pdf"
        writer=PdfWriter()
        writer.add_blank_page(width=100,height=100)
        with p.open("wb") as h: writer.write(h)
        self.index()
        old=self.store.get_file_by_rel(self.folder,p.name)
        p.write_bytes(p.read_bytes()+b"padding")
        with mock.patch("backtrace.indexer._MAX_PDF_FILE_BYTES", 16):
            outcome=self.index()
        self.assertEqual(outcome["errors"],1)
        self.assertEqual(self.store.get_file_by_rel(self.folder,p.name)["sha256"],old["sha256"])

    def test_recovery_after_injected_write_failure_and_restart(self):
        p,row=self.put()
        p.write_text("new synthetic contents after update",encoding="utf-8")
        with mock.patch.object(self.store,"upsert_file_with_entries",side_effect=sqlite3.OperationalError("disk full fixture")):
            self.assertEqual(self.index()["errors"],1)
        self.store.close()
        self.store=BackTraceStore(self.root/"db")
        self.indexer=LibraryIndexer(self.store)
        self.assertEqual(self.store.get_file_by_rel(self.folder,p.name)["sha256"],row["sha256"])
        self.assertEqual(self.index()["errors"],0)
        self.assertNotEqual(self.store.get_file_by_rel(self.folder,p.name)["sha256"],row["sha256"])

    def test_stress_250_sources_deterministic_and_incremental(self):
        for i in range(250):
            (self.lib / f"note-{i:03d}.txt").write_text(f"synthetic general terms unique-marker-{i:03d}")
        self.assertEqual(self.index()["indexed"],250)
        self.assertEqual(self.index()["unchanged"],250)
        result=find_sources(self.store,query_text="unique-marker-219",record_history=False)
        self.assertEqual(result["matches"][0]["file_name"],"note-219.txt")
        self.assertEqual(self.store.dashboard_totals()["file_count"],250)

    def test_same_size_mtime_changed_contents_still_rejected(self):
        p,row=self.put("unchanged bytes")
        before=p.stat()
        p.write_text("different bytes",encoding="utf-8")
        self.assertEqual(p.stat().st_size,before.st_size)
        os.utime(p,ns=(before.st_atime_ns,before.st_mtime_ns))
        self.assertEqual(self.client.get("/api/files/"+row["id"]+"/download").status_code,409)

    def test_nonfinite_settings_rejected(self):
        prev=self.store.get_settings()
        response=self.client.post("/api/settings",json={"visual_weight":"Infinity","max_results":10},headers=self.csrf)
        self.assertEqual(response.status_code,400)
        self.assertEqual(self.store.get_settings(),prev)

    def test_search_concurrency_limit_and_recovery(self):
        from threading import Event, Lock, Thread
        entered=Event()
        release=Event()
        lock=Lock()
        count=0
        actual=find_sources
        def held(*args,**kwargs):
            nonlocal count
            with lock:
                count+=1
                if count==2: entered.set()
            if not release.wait(5): raise RuntimeError("test gate timed out")
            return actual(*args,**kwargs)
        results=[]
        def search():
            with self.app.test_client() as client:
                results.append(client.get("/api/search?q=synthetic").status_code)
        self.put()
        with mock.patch("backtrace.web.find_sources",side_effect=held):
            threads=[Thread(target=search) for _ in range(2)]
            for thread in threads: thread.start()
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.client.get("/api/search?q=synthetic").status_code,429)
            finally:
                release.set()
                for thread in threads: thread.join(5)
            self.assertEqual(sorted(results),[200,200])
            self.assertEqual(self.client.get("/api/search?q=synthetic").status_code,200)

    def test_corrupt_pdf_and_image_safely_report_parse_failures(self):
        (self.lib/"broken.pdf").write_bytes(b"not a PDF")
        (self.lib/"broken.png").write_bytes(b"not an image")
        result=self.index()
        self.assertEqual(result["errors"],2)
        self.assertEqual(self.store.dashboard_totals()["file_count"],0)

    def test_version_and_updates_are_visible_and_offline_friendly(self):
        import subprocess
        import sys
        html = self.client.get("/").data.decode()
        self.assertIn("Check for updates",html)
        self.assertIn("https://github.com/ayushagarwal-code/BackTrace/releases/latest",html)
        result = subprocess.check_output([sys.executable,"-m","backtrace","check-updates"],text=True)
        self.assertIn("BackTrace 1.0.4",result)
        self.assertIn("https://github.com/ayushagarwal-code/BackTrace/releases/latest",result)
        mobile = Path("mobile/app.js").read_text(encoding="utf-8")
        self.assertIn("plugin.openOfficialUpdates()",mobile)
        self.assertIn("if (reloadChosen) window.location.reload()",mobile)
        patch = Path("mobile/android_patch/patch_android.py").read_text(encoding="utf-8")
        self.assertIn('Intent.ACTION_VIEW, Uri.parse("https://github.com/ayushagarwal-code/BackTrace/releases/latest")',patch)

    def test_service_worker_uses_own_cache_and_requires_explicit_update(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("Node not installed")
        script = r"""
const handlers={}, deleted=[], lookedUp=[];
let skipped=0, claims=0, result, wait;
global.self={location:{origin:'https://example.invalid'},registration:{scope:'https://example.invalid/BackTrace/'},
addEventListener:(name,fn)=>handlers[name]=fn,skipWaiting:async()=>{skipped++},clients:{claim:async()=>{claims++}}};
global.caches={open:async name=>({addAll:async()=>{}, match:async req=>{lookedUp.push(name);return {data:'own content'}}}),
keys:async()=>['backtrace-mobile-v1.0.2-r1','backtrace-mobile-v1.0.4-r1','PocketVault-v1'],
delete:async name=>{deleted.push(name);}};
global.fetch=()=>{throw new Error('unexpected network access')};
require(process.argv[1]);
async function run(){
handlers.install({waitUntil:p=>{wait=p}});await wait;
if(skipped!==0)throw new Error('skipped waiting without user choice');
handlers.message({data:{type:'SKIP_WAITING'},waitUntil:p=>{wait=p}});await wait;
if(skipped!==1)throw new Error('user choice ignored');
handlers.activate({waitUntil:p=>{wait=p}});await wait;
if(deleted.join(',')!=='backtrace-mobile-v1.0.2-r1'||claims!==1)throw new Error('other app cache deleted');
handlers.fetch({request:{url:'https://example.invalid/BackTrace/engine.js',method:'GET',mode:'same-origin'},respondWith:p=>{result=p}});
await result;
if(lookedUp.join(',')!=='backtrace-mobile-v1.0.4-r1')throw new Error('wrong cache lookup');
result=null;
handlers.fetch({request:{url:'https://example.invalid/PocketVault/engine.js',method:'GET',mode:'same-origin'},respondWith:p=>{result=p}});
if(result)throw new Error('other app intercepted');
}
run().catch(err=>{console.error(err);process.exitCode=1});
"""
        subprocess.run(["node","-e",script,str(Path("mobile/sw.js").resolve())],check=True)
