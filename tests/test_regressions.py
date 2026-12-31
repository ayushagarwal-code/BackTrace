"""Independent synthetic regressions for the v1.0.1 QA findings."""
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from backtrace import media
from backtrace.indexer import LibraryIndexer
from backtrace.report import export_offline_index
from backtrace.search import find_sources
from backtrace.store import BackTraceStore


def encode(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.lib = self.root / "library"
        self.lib.mkdir()
        self.store = BackTraceStore(data_dir=self.root / "data")
        self.indexer = LibraryIndexer(self.store)
        self.folder = self.store.add_folder("QA", str(self.lib))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def index(self):
        result = self.indexer.index_folder(self.folder["id"])
        self.assertEqual(result["errors"], 0, result)

    def test_blank_gradient_and_valid_image(self):
        chart = Image.new("RGB", (720, 450), "white")
        draw = ImageDraw.Draw(chart)
        for i, height in enumerate([70, 120, 190, 90, 245, 140]):
            x = 40 + i*100
            draw.rectangle((x, 380-height, x+70, 380), fill=(40, 105+15*i, 170))
        chart.save(self.lib / "bars.png")
        self.index()
        for probe in [Image.new("RGB", (800, 500), "white"),
                      Image.new("RGB", (800, 500), "black"),
                      Image.linear_gradient("L").resize((800, 500)).convert("RGB"),
                      Image.new("RGB", (8, 8), "red")]:
            result = find_sources(self.store, image_bytes=encode(probe), allow_ocr=False, record_history=False)
            self.assertEqual(result["match_count"], 0)
            self.assertTrue(any("detail" in n for n in result["notices"]))
        jpeg = io.BytesIO()
        chart.resize((515, 325)).save(jpeg, "JPEG", quality=60)
        result = find_sources(self.store, image_bytes=jpeg.getvalue(), allow_ocr=False, record_history=False)
        self.assertEqual(result["matches"][0]["file_name"], "bars.png")

    def test_rendered_vector_pages_and_mobile_parity(self):
        pdf = self.lib / "charts.pdf"
        writer = PdfWriter()
        page_a = b"0.15 0.2 0.8 rg 100 100 260 40 re f 0.8 0.3 0.15 rg 180 160 100 170 re f"
        page_b = b"0.1 0.55 0.8 rg 65 100 50 60 re f 140 100 50 120 re f 215 100 50 200 re f 290 100 50 170 re f"
        for page_data in (page_a, page_b):
            page = writer.add_blank_page(width=420, height=400)
            stream = DecodedStreamObject()
            stream.set_data(page_data)
            page[NameObject("/Contents")] = writer._add_object(stream)
        with pdf.open("wb") as f:
            writer.write(f)
        self.index()
        doc = media.pypdfium2.PdfDocument(pdf)
        try:
            img = media.render_pdf_page(doc, 1)
            # Crop tightly around chart, excluding margins.
            scale = img.width / 420
            crop = img.crop(tuple(round(x*scale) for x in (50, 85, 360, 315)))
        finally:
            doc.close()
        result = find_sources(self.store, image_bytes=encode(crop), allow_ocr=False, record_history=False)
        self.assertTrue(result["matches"], result)
        self.assertEqual(result["matches"][0]["locator"], "Page 2", result["matches"])
        if shutil.which("node"):
            self.check_node_parity(crop, "Page 2")

    def check_node_parity(self, image, expected_locator):
        index, _, _ = export_offline_index(self.store)
        fixture = self.root / "vector.json"
        fixture.write_text(json.dumps({"index": json.loads(index), "fp": media.extract_visual_fingerprint(image)}), encoding="utf-8")
        script = """
const fs = require('fs');
global.window = {};
require(process.argv[1]);
const f = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const idx = window.BackTraceEngine.parseOfflineIndexJson(JSON.stringify(f.index));
const result = window.BackTraceEngine.findSources(idx.entries,{queryFp:f.fp});
process.stdout.write(JSON.stringify(result));
"""
        data = json.loads(subprocess.check_output(["node", "-e", script, str(Path("mobile/engine.js").resolve()), str(fixture)], text=True))
        self.assertEqual(data["matches"][0]["locator"], expected_locator)

    def test_unicode_text_and_full_index_export(self):
        text = "सौर ऊर्जा परीक्षण. L’énergie café résumé. " + "ordinary words "*150 + "zephyr luminescence override"
        (self.lib / "नोट्स.md").write_text("# परीक्षण\n\n" + text, encoding="utf8")
        self.index()
        for q in ("सौर ऊर्जा परीक्षण", "CAFÉ RÉSUMÉ", "cafe\u0301 re\u0301sume\u0301"):
            self.assertEqual(find_sources(self.store, query_text=q)["matches"][0]["file_name"], "नोट्स.md")
        compact, _, _ = export_offline_index(self.store)
        full, _, _ = export_offline_index(self.store, include_text=True)
        self.assertNotIn("zephyr luminescence override", compact)
        self.assertIn("zephyr luminescence override", full)
        self.assertNotIn(str(self.lib), full)
        if shutil.which("node"):
            fixture = self.root / "index.json"
            fixture.write_text(full, encoding="utf8")
            script = """
global.window={}; require(process.argv[1]);
const f=window.BackTraceEngine.parseOfflineIndexJson(require('fs').readFileSync(process.argv[2],'utf8'));
for(const q of ["सौर ऊर्जा परीक्षण", "CAFÉ RÉSUMÉ", "zephyr luminescence override"]){
 const res=window.BackTraceEngine.findSources(f.entries,{queryText:q});
 if(res.matches[0]?.file_name!=="नोट्स.md") throw new Error(q);
}
"""
            subprocess.run(["node", "-e", script, str(Path("mobile/engine.js").resolve()), str(fixture)], check=True)

    def test_ocr_missing_noticed(self):
        chart = Image.new("RGB", (200, 100), "white")
        ImageDraw.Draw(chart).rectangle((20, 20, 100, 70), fill="red")
        with mock.patch.object(media, "pytesseract", None):
            result = find_sources(self.store, image_bytes=encode(chart), allow_ocr=True, record_history=False)
        self.assertFalse(result["ocr_used"])
        self.assertIn("OCR unavailable", " ".join(result["notices"]))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_ffmpeg_actual_pts_and_interval(self):
        clip = self.lib / "clip.mp4"
        try:
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i",
                            "testsrc2=duration=5:size=160x120:rate=6","-c:v","mpeg4",str(clip)],
                           check=True, timeout=20)
        except (subprocess.SubprocessError, OSError) as exc:
            self.skipTest("ffmpeg fixture could not be created: " + str(exc))
        with mock.patch.object(media, "cv2", None):
            frames, backend = media.sample_video_frames(clip, interval_seconds=2)
        self.assertEqual(backend, "ffmpeg")
        self.assertEqual(len(frames), 3)
        self.assertEqual([round(f["timestamp_sec"], 2) for f in frames], [0.0, 2.0, 4.0])

    def test_nested_headings_and_empty_sections_refresh_once(self):
        from backtrace.indexer import parse_text_or_markdown
        note = self.lib / "meeting.md"
        note.write_text("# Penguin Migration\n\n## Field notes\nSeasonal distances\n# Glossary", encoding="utf-8")
        entries = parse_text_or_markdown(note)
        self.assertEqual([e["heading"] for e in entries], ["Penguin Migration", "Field notes", "Glossary"])
        self.assertIn("Penguin Migration", entries[1]["text_content"])
        self.assertNotIn("Penguin Migration", entries[2]["text_content"])
        self.index()
        self.store._conn.execute("UPDATE files SET index_version=2")
        self.store._conn.commit()
        self.assertEqual(self.indexer.index_folder(self.folder["id"])["indexed"], 1)
        self.assertEqual(self.indexer.index_folder(self.folder["id"])["unchanged"], 1)
        for q in ("Penguin Migration", "Field notes", "Seasonal distances", "Glossary"):
            self.assertGreater(find_sources(self.store, query_text=q)["match_count"], 0, q)

    def test_old_index_schema_reindexed_once(self):
        img = Image.new("RGB", (200, 100), "white")
        ImageDraw.Draw(img).rectangle((20, 10, 70, 80), fill="red")
        img.save(self.lib / "old.png")
        self.index()
        self.store._conn.execute("UPDATE files SET index_version=1")
        self.store._conn.commit()
        refreshed = self.indexer.index_folder(self.folder["id"])
        self.assertEqual(refreshed["indexed"], 1)
        unchanged = self.indexer.index_folder(self.folder["id"])
        self.assertEqual(unchanged["unchanged"], 1)


if __name__ == "__main__":
    unittest.main()
