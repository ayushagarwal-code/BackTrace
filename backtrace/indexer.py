"""Multi-format incremental library indexer with strict path, archive, and XML hardening."""

from __future__ import annotations

import hashlib
import os
import re
import threading
import uuid
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .media import (
    _PDF_BACKEND,
    _open_image_safe,
    _pypdf_mod,
    detect_capabilities,
    extract_visual_fingerprint,
    sample_video_frames,
    pypdfium2,
    render_pdf_page,
    visual_regions,
    save_thumbnail,
)
from .security import (
    MAX_XML_BYTES,
    SecurityError,
    has_symlink_in_path,
    inspect_zip_safety,
    is_reserved_windows_name,
    is_within_root,
    read_safe_zip_member,
    safe_relative_display_path,
    validate_registered_root,
    validate_xml_bytes,
)
from .store import BackTraceStore, _utc_now, index_version_for

SUPPORTED_EXTENSIONS: Dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".pptx": "pptx",
    ".md": "text",
    ".markdown": "text",
    ".txt": "text",
    ".html": "html",
    ".htm": "html",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".bmp": "image",
    ".mp4": "video",
    ".mkv": "video",
    ".webm": "video",
    ".mov": "video",
}

_SKIP_DIR_NAMES = frozenset(
    {
        ".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv",
        "$RECYCLE.BIN", "System Volume Information", ".Trash",
    }
)
_MAX_TEXT_FILE_BYTES = 8 * 1024 * 1024
_MAX_PDF_IMAGE_BYTES = 8 * 1024 * 1024
_MAX_PDF_FILE_BYTES = 128 * 1024 * 1024
_MAX_INDEX_FILES_PER_ROOT = 5000
_WHITESPACE_RE = re.compile(r"\s+")
_HEADING_MD_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_SLIDE_NUM_RE = re.compile(r"ppt/slides/slide(\d+)\.xml$", re.IGNORECASE)
_TIMESTAMP_NAME_RE = re.compile(r"(?:(\d{1,2})h)?(\d{1,2})m(\d{2})s", re.IGNORECASE)


class IndexerError(RuntimeError):
    """Raised when indexing a folder or file fails."""


def _clean_text(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text or "").strip()


def _make_snippet(text: str, limit: int = 240) -> str:
    cleaned = _clean_text(text)
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "\u2026"


def _file_sha256_prefix(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return ""


def _nice_title(path: Path) -> str:
    stem = path.stem.replace("_", " ").replace("-", " ")
    return _clean_text(stem) or path.name


def _extract_filename_timestamp(name: str) -> Optional[Tuple[float, str]]:
    match = _TIMESTAMP_NAME_RE.search(name)
    if not match:
        return None
    hrs = int(match.group(1) or 0)
    mins = int(match.group(2) or 0)
    secs = int(match.group(3) or 0)
    total = float(hrs * 3600 + mins * 60 + secs)
    if hrs > 0:
        label = f"{hrs}:{mins:02d}:{secs:02d}"
    else:
        label = f"{mins:02d}:{secs:02d}"
    return total, label


# --- PDF Parser ---

_PDF_RENDER_LOCK = threading.RLock()


def parse_pdf_file(path: Path, thumb_dir: Optional[Path], thumb_prefix: str) -> List[Dict[str, Any]]:
    """PDFium is not thread-safe, so serialize native PDF parsing/rendering."""
    with _PDF_RENDER_LOCK:
        return _parse_pdf_file(path, thumb_dir, thumb_prefix)


def _parse_pdf_file(path: Path, thumb_dir: Optional[Path], thumb_prefix: str) -> List[Dict[str, Any]]:
    """Extract text, page renders and alternate embedded diagram fingerprints."""
    if path.stat().st_size > _MAX_PDF_FILE_BYTES:
        raise IndexerError("PDF exceeds the 128 MiB indexing limit.")
    if _pypdf_mod is None:
        raise IndexerError("PDF parser unavailable; previous index retained.")
    entries: List[Dict[str, Any]] = []
    renderer = None
    if pypdfium2 is not None:
        try:
            renderer = pypdfium2.PdfDocument(path)
        except Exception:
            renderer = None
    try:
        with path.open("rb") as handle:
            reader = _pypdf_mod.PdfReader(handle)
            if getattr(reader, "is_encrypted", False):
                if not reader.decrypt(""):
                    raise IndexerError("PDF is password protected; unlock it before indexing.")
            pages = getattr(reader, "pages", [])
            for idx, page in enumerate(pages[:1000], start=1):
                try:
                    raw_text = page.extract_text() or ""
                except Exception:
                    raw_text = ""
                cleaned = _clean_text(raw_text)
                first_line = ""
                for line in (raw_text or "").splitlines():
                    line_clean = _clean_text(line)
                    if len(line_clean) >= 3:
                        first_line = line_clean[:120]
                        break

                fp: Dict[str, Any] = {}
                thumb_name = ""
                variants = []
                rendered = render_pdf_page(renderer, idx-1) if renderer is not None else None
                if rendered is not None:
                    fp = extract_visual_fingerprint(rendered)
                    variants = visual_regions(rendered)
                    if thumb_dir is not None:
                        t_file = f"{thumb_prefix}_p{idx}.jpg"
                        if save_thumbnail(rendered, thumb_dir / t_file):
                            thumb_name = t_file
                embedded = _extract_pdf_image_bytes(page)
                for img_bytes in embedded:
                    try:
                        img = _open_image_safe(img_bytes)
                        embedded_fp = extract_visual_fingerprint(img)
                        if not fp:
                            fp = embedded_fp
                            if thumb_dir is not None:
                                t_file = f"{thumb_prefix}_p{idx}.jpg"
                                if save_thumbnail(img, thumb_dir / t_file):
                                    thumb_name = t_file
                        else:
                            variants.append(embedded_fp)
                    except SecurityError:
                        continue

                if cleaned or fp:
                    entries.append(
                        {
                            "entry_type": "page",
                            "locator": f"Page {idx}",
                            "sort_order": idx,
                            "heading": first_line or f"Page {idx}",
                            "text_content": cleaned,
                            "snippet": _make_snippet(cleaned or first_line or f"Visual on Page {idx}"),
                            "dhash": fp.get("dhash", ""),
                            "ahash": fp.get("ahash", ""),
                            "center_dhash": fp.get("center_dhash", ""),
                            "center_ahash": fp.get("center_ahash", ""),
                            "tile_sig": fp.get("tile_sig", []),
                            "color_hist": fp.get("color_hist", []),
                            "orb_count": fp.get("orb_count", 0),
                            "timestamp_sec": None,
                            "thumb_name": thumb_name,
                            "meta": {"page": idx, "pdf_backend": _PDF_BACKEND, "has_embedded_image": bool(embedded), "page_rendered": rendered is not None, "visual_regions": variants, "has_detail": fp.get("has_detail")},
                        }
                    )
    except IndexerError:
        raise
    except Exception as exc:
        raise IndexerError("Could not finish parsing PDF; previous index retained.") from exc
    finally:
        if renderer is not None:
            renderer.close()
    return entries


def _extract_pdf_image_bytes(page: Any) -> List[bytes]:
    """Safely inspect a bounded number of embedded raster images."""
    images_found: List[bytes] = []
    try:
        images = getattr(page, "images", None)
        if images is not None:
            for count, img_obj in enumerate(images):
                if count >= 4:
                    break
                data = getattr(img_obj, "data", None)
                if isinstance(data, (bytes, bytearray)) and 512 <= len(data) <= _MAX_PDF_IMAGE_BYTES:
                    images_found.append(bytes(data))
    except Exception:
        pass
    if images_found:
        return images_found

    # Direct XObject fallback for raw FlateDecode RGB PDF images generated cleanly in-memory.
    try:
        resources = page.get("/Resources")
        if resources is None:
            return images_found
        res_obj = resources.get_object()
        xobjects = res_obj.get("/XObject")
        if xobjects is None:
            return images_found
        xobj_dict = xobjects.get_object()
        from PIL import Image

        checked = 0
        for name in list(xobj_dict.keys()):
            if checked >= 4:
                break
            obj = xobj_dict[name].get_object()
            if obj.get("/Subtype") != "/Image":
                continue
            checked += 1
            width = int(obj.get("/Width") or 0)
            height = int(obj.get("/Height") or 0)
            if width < 32 or height < 32 or (width * height) > 12_000_000:
                continue
            cs = str(obj.get("/ColorSpace") or "")
            raw = obj.get_data()
            if len(raw) > _MAX_PDF_IMAGE_BYTES * 3:
                continue
            mode = "RGB" if "RGB" in cs else ("L" if "Gray" in cs else "")
            if not mode:
                continue
            expected = width * height * (3 if mode == "RGB" else 1)
            if len(raw) < expected:
                continue
            img = Image.frombytes(mode, (width, height), raw[:expected]).convert("RGB")
            import io

            buf = io.BytesIO()
            img.save(buf, format="PNG")
            images_found.append(buf.getvalue())
    except Exception:
        return images_found
    return images_found


# --- Hardened DOCX & PPTX XML Parsers ---


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _collect_text_elements(elem: ET.Element, target_tag: str = "t") -> str:
    parts: List[str] = []
    for node in elem.iter():
        if _local_tag(node.tag) == target_tag and node.text:
            parts.append(node.text)
    return _clean_text(" ".join(parts))


def parse_docx_file(path: Path) -> List[Dict[str, Any]]:
    """Parse DOCX word/document.xml into section-numbered entries, rejecting DTD/XXE/zip bombs."""
    entries: List[Dict[str, Any]] = []
    with zipfile.ZipFile(path, "r") as zf:
        inspect_zip_safety(zf)
        names = set(zf.namelist())
        if "word/document.xml" not in names:
            raise SecurityError("DOCX archive is missing word/document.xml.")
        raw_xml = read_safe_zip_member(zf, "word/document.xml", max_bytes=MAX_XML_BYTES)
        validate_xml_bytes(raw_xml)
        root = ET.fromstring(raw_xml)

    body = None
    for child in root:
        if _local_tag(child.tag) == "body":
            body = child
            break
    if body is None:
        return entries

    sections: List[Dict[str, Any]] = []
    cur_heading = _nice_title(path)
    cur_lines: List[str] = []
    major_idx = 0
    sub_idx = 0

    def _flush() -> None:
        if not cur_lines and major_idx == 0:
            return
        joined = _clean_text(" ".join(cur_lines))
        if not joined and not cur_heading:
            return
        locator = f"Section {major_idx}.{sub_idx}" if (major_idx > 0 and sub_idx > 0) else (
            f"Section {major_idx}" if major_idx > 0 else "Section 1"
        )
        sections.append(
            {
                "entry_type": "section",
                "locator": locator,
                "sort_order": len(sections) + 1,
                "heading": cur_heading[:160],
                "text_content": _clean_text(f"{cur_heading} {joined}"),
                "snippet": _make_snippet(joined or cur_heading),
                "meta": {"section": locator},
            }
        )

    for child in body:
        tag = _local_tag(child.tag)
        if tag == "p":
            style_val = ""
            for node in child.iter():
                if _local_tag(node.tag) == "pStyle":
                    for attr_k, attr_v in node.attrib.items():
                        if attr_k.endswith("val") or attr_k == "val":
                            style_val = str(attr_v)
                            break
                    break
            text = _collect_text_elements(child, "t")
            if not text:
                continue
            style_low = style_val.lower()
            is_h1 = style_low in ("heading1", "title", "heading 1")
            is_h2 = style_low in ("heading2", "heading3", "subtitle", "heading 2", "heading 3")
            if is_h1 or is_h2:
                if cur_lines:
                    _flush()
                    cur_lines = []
                if is_h1:
                    major_idx += 1
                    sub_idx = 0
                else:
                    if major_idx == 0:
                        major_idx = 1
                    sub_idx += 1
                cur_heading = text
            else:
                cur_lines.append(text)
        elif tag == "tbl":
            tbl_text = _collect_text_elements(child, "t")
            if tbl_text:
                cur_lines.append(tbl_text)

    if cur_lines or not sections:
        _flush()
    return sections


def parse_pptx_file(path: Path, thumb_dir: Optional[Path] = None, thumb_prefix: str = "ppt") -> List[Dict[str, Any]]:
    """Parse PPTX slide XML files into Slide N entries, rejecting DTD/XXE/zip bombs."""
    entries: List[Dict[str, Any]] = []
    with zipfile.ZipFile(path, "r") as zf:
        inspect_zip_safety(zf)
        slide_members: List[Tuple[int, str]] = []
        for info in zf.infolist():
            match = _SLIDE_NUM_RE.search(info.filename.replace("\\", "/"))
            if match:
                slide_members.append((int(match.group(1)), info.filename))
        slide_members.sort(key=lambda pair: pair[0])

        media_by_slide: Dict[int, str] = {}
        for slide_num, member in slide_members:
            raw_xml = read_safe_zip_member(zf, member, max_bytes=MAX_XML_BYTES)
            validate_xml_bytes(raw_xml)
            root = ET.fromstring(raw_xml)
            texts: List[str] = []
            for node in root.iter():
                if _local_tag(node.tag) == "t" and node.text:
                    cleaned = _clean_text(node.text)
                    if cleaned:
                        texts.append(cleaned)
            heading = texts[0][:160] if texts else f"Slide {slide_num}"
            body_text = _clean_text(" ".join(texts))

            # Optional embedded media check via slide rels when present.
            rels_member = member.replace("ppt/slides/", "ppt/slides/_rels/") + ".rels"
            fp: Dict[str, Any] = {}
            thumb_name = ""
            variants = []
            if rels_member in zf.namelist():
                try:
                    rels_xml = read_safe_zip_member(zf, rels_member, max_bytes=1024 * 1024)
                    validate_xml_bytes(rels_xml)
                    rels_root = ET.fromstring(rels_xml)
                    for rel in list(rels_root)[:64]:
                        target = str(rel.attrib.get("Target") or "")
                        if str(rel.attrib.get("TargetMode", "")).lower() == "external":
                            continue
                        if "/media/" in target or target.startswith("../media/"):
                            norm = target.replace("../", "ppt/").lstrip("/")
                            if norm in zf.namelist() and Path(norm).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                                img_raw = read_safe_zip_member(zf, norm, max_bytes=_MAX_PDF_IMAGE_BYTES)
                                img = _open_image_safe(img_raw)
                                embedded_fp = extract_visual_fingerprint(img)
                                if not fp:
                                    fp = embedded_fp
                                    if thumb_dir is not None:
                                        t_file = f"{thumb_prefix}_s{slide_num}.jpg"
                                        if save_thumbnail(img, thumb_dir / t_file):
                                            thumb_name = t_file
                                    media_by_slide[slide_num] = norm
                                else:
                                    variants.append(embedded_fp)
                                if len(variants) >= 4:
                                    break
                except Exception:
                    pass

            if body_text or fp:
                entries.append(
                    {
                        "entry_type": "slide",
                        "locator": f"Slide {slide_num}",
                        "sort_order": slide_num,
                        "heading": heading,
                        "text_content": body_text,
                        "snippet": _make_snippet(body_text or f"Visual slide {slide_num}"),
                        "dhash": fp.get("dhash", ""),
                        "ahash": fp.get("ahash", ""),
                        "center_dhash": fp.get("center_dhash", ""),
                        "center_ahash": fp.get("center_ahash", ""),
                        "tile_sig": fp.get("tile_sig", []),
                        "color_hist": fp.get("color_hist", []),
                        "orb_count": fp.get("orb_count", 0),
                        "timestamp_sec": None,
                        "thumb_name": thumb_name,
                        "meta": {"slide": slide_num, "media": media_by_slide.get(slide_num, ""), "visual_regions": variants, "has_detail": fp.get("has_detail")},
                    }
                )
    return entries


# --- Markdown / TXT / HTML Parsers ---


def parse_text_or_markdown(path: Path) -> List[Dict[str, Any]]:
    """Chunk Markdown or TXT documents by headings or logical blocks with line numbers."""
    if path.stat().st_size > _MAX_TEXT_FILE_BYTES:
        raise IndexerError("Text or HTML source exceeds the 8 MiB indexing limit.")
    raw = path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    if not lines:
        return []

    is_md = path.suffix.lower() in (".md", ".markdown")
    entries: List[Dict[str, Any]] = []
    headings: List[Tuple[int, str]] = []
    cur_heading = _nice_title(path)
    cur_start = 1
    cur_buf: List[str] = []
    cur_chars = 0
    sec_num = 0

    def _flush(end_line: int) -> None:
        nonlocal sec_num
        joined = _clean_text(" ".join(cur_buf))
        if not joined and not headings:
            return
        prefix = " ".join(title for _, title in headings) or cur_heading
        sec_num += 1
        locator = f"Section {sec_num} (L{cur_start}-{max(cur_start, end_line)})"
        entries.append(
            {
                "entry_type": "section",
                "locator": locator,
                "sort_order": sec_num,
                "heading": cur_heading[:160],
                "text_content": _clean_text(f"{prefix} {joined}"),
                "snippet": _make_snippet(joined or cur_heading),
                "meta": {"line_start": cur_start, "line_end": end_line},
            }
        )

    for line_no, line in enumerate(lines, start=1):
        if is_md:
            match = _HEADING_MD_RE.match(line)
            if match:
                _flush(line_no - 1)
                cur_buf = []
                cur_chars = 0
                level = len(match.group(1))
                while headings and headings[-1][0] >= level:
                    headings.pop()
                cur_heading = _clean_text(match.group(2))
                # Bound repeated context for deeply nested, long titles.
                headings.append((level, cur_heading[:256]))
                cur_start = line_no
                continue
        else:
            if not line.strip() and cur_chars >= 500:
                _flush(line_no - 1)
                cur_buf = []
                cur_chars = 0
                cur_start = line_no + 1
                continue
        if line.strip():
            cleaned = line.strip()
            cur_chars += len(cleaned) + bool(cur_buf)
            cur_buf.append(cleaned)

    _flush(len(lines))
    return entries


class _HTMLSectionExtractor(HTMLParser):
    """Stdlib HTML parser that ignores scripts/styles and splits text on headings."""

    _HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4"})
    _SKIP_TAGS = frozenset({"script", "style", "noscript", "svg"})

    def __init__(self, fallback_title: str) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_heading = False
        self._in_title = False
        self._title_buf: List[str] = []
        self._heading_buf: List[str] = []
        self._body_buf: List[str] = []
        self._cur_heading = fallback_title
        self.sections: List[Tuple[str, str]] = []

    def _flush(self) -> None:
        body = _clean_text(" ".join(self._body_buf))
        if body:
            self.sections.append((self._cur_heading, body))
        self._body_buf.clear()

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = True
        elif t in self._HEADING_TAGS:
            self._flush()
            self._in_heading = True
            self._heading_buf.clear()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = False
        elif t in self._HEADING_TAGS and self._in_heading:
            self._in_heading = False
            heading = _clean_text(" ".join(self._heading_buf))
            if heading:
                self._cur_heading = heading
            self._heading_buf.clear()

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self._title_buf.append(data)
        elif self._in_heading:
            self._heading_buf.append(data)
        else:
            self._body_buf.append(data)

    def finish(self) -> List[Tuple[str, str]]:
        self._flush()
        return self.sections


def parse_html_file(path: Path) -> List[Dict[str, Any]]:
    if path.stat().st_size > _MAX_TEXT_FILE_BYTES:
        raise IndexerError("Text or HTML source exceeds the 8 MiB indexing limit.")
    raw = path.read_text(encoding="utf-8", errors="replace")
    parser = _HTMLSectionExtractor(_nice_title(path))
    parser.feed(raw)
    parser.close()
    sections = parser.finish()
    entries: List[Dict[str, Any]] = []
    for idx, (heading, body) in enumerate(sections, start=1):
        entries.append(
            {
                "entry_type": "section",
                "locator": f"Section {idx}",
                "sort_order": idx,
                "heading": heading[:160],
                "text_content": _clean_text(f"{heading} {body}"),
                "snippet": _make_snippet(body),
                "meta": {"section": idx},
            }
        )
    return entries


# --- Image & Video Parsers ---


def parse_image_file(path: Path, thumb_dir: Optional[Path], thumb_prefix: str) -> List[Dict[str, Any]]:
    img = _open_image_safe(path)
    fp = extract_visual_fingerprint(img)
    thumb_name = ""
    if thumb_dir is not None:
        t_file = f"{thumb_prefix}_img.jpg"
        if save_thumbnail(img, thumb_dir / t_file):
            thumb_name = t_file

    ts_info = _extract_filename_timestamp(path.stem)
    if ts_info is not None:
        ts_sec, ts_label = ts_info
        entry_type = "frame"
        locator = ts_label
    else:
        ts_sec = None
        entry_type = "image"
        locator = f"{fp['width']}\u00d7{fp['height']} px"

    title_text = _nice_title(path)
    return [
        {
            "entry_type": entry_type,
            "locator": locator,
            "sort_order": 1,
            "heading": title_text,
            "text_content": title_text,
            "snippet": f"Indexed image ({fp['width']}\u00d7{fp['height']} px), dHash {fp['dhash'][:8]}\u2026",
            "dhash": fp["dhash"],
            "ahash": fp["ahash"],
            "center_dhash": fp["center_dhash"],
            "center_ahash": fp["center_ahash"],
            "tile_sig": fp["tile_sig"],
            "color_hist": fp["color_hist"],
            "orb_count": fp["orb_count"],
            "timestamp_sec": ts_sec,
            "thumb_name": thumb_name,
            "meta": {
                "width": fp["width"],
                "height": fp["height"],
                "orb_digest": fp["orb_digest"],
                "has_detail": fp["has_detail"],
                "visual_regions": visual_regions(img),
            },
        }
    ]


def parse_video_file(
    path: Path,
    *,
    interval_seconds: int,
    max_frames: int,
    thumb_dir: Optional[Path],
    thumb_prefix: str,
) -> Tuple[List[Dict[str, Any]], str]:
    frames, backend = sample_video_frames(
        path,
        interval_seconds=interval_seconds,
        max_frames=max_frames,
        thumb_dir=thumb_dir,
        thumb_prefix=thumb_prefix,
    )
    title_text = _nice_title(path)
    if not frames:
        # Store metadata stub so the video stays visible in library even when cv2/ffmpeg are absent.
        return (
            [
                {
                    "entry_type": "video_meta",
                    "locator": "00:00 (metadata)",
                    "sort_order": 1,
                    "heading": title_text,
                    "text_content": title_text,
                    "snippet": "Video cataloged. Install OpenCV or ffmpeg to extract frame timestamps.",
                    "meta": {"video_backend": backend, "frames_extracted": 0},
                }
            ],
            backend,
        )
    entries: List[Dict[str, Any]] = []
    for idx, fr in enumerate(frames, start=1):
        fp = fr["fingerprint"]
        entries.append(
            {
                "entry_type": "frame",
                "locator": fr["timestamp_label"],
                "sort_order": idx,
                "heading": f"{title_text} ({fr['timestamp_label']})",
                "text_content": f"{title_text} {fr['timestamp_label']}",
                "snippet": f"Sampled frame at {fr['timestamp_label']} via {backend}",
                "dhash": fp["dhash"],
                "ahash": fp["ahash"],
                "center_dhash": fp["center_dhash"],
                "center_ahash": fp["center_ahash"],
                "tile_sig": fp["tile_sig"],
                "color_hist": fp["color_hist"],
                "orb_count": fp["orb_count"],
                "timestamp_sec": fr["timestamp_sec"],
                "thumb_name": fr["thumb_name"],
                "meta": {"video_backend": backend, "duration_sec": fr["duration_sec"], "sample_interval_sec": interval_seconds, "has_detail": fp["has_detail"]},
            }
        )
    return entries, backend


# --- Orchestrator ---


class LibraryIndexer:
    """Thread-safe incremental multi-format folder indexer."""

    def __init__(self, store: BackTraceStore) -> None:
        self.store = store
        self._lock = threading.Lock()
        self._scan_lock = threading.Lock()
        self._progress: Dict[str, Any] = {
            "running": False,
            "folder_label": "",
            "folder_id": "",
            "files_done": 0,
            "files_total": 0,
            "skipped_unchanged": 0,
            "errors": 0,
            "last_summary": "",
        }

    def progress_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._progress)

    def _set_progress(self, **kwargs: Any) -> None:
        with self._lock:
            self._progress.update(kwargs)

    def index_folder(
        self,
        folder_id: str,
        *,
        force: bool = False,
        actor: str = "PC Host",
    ) -> Dict[str, Any]:
        if not self._scan_lock.acquire(blocking=False):
            raise IndexerError("Another library scan is already running. Try again when it finishes.")
        try:
            return self._index_folder(folder_id, force=force, actor=actor)
        finally:
            self._scan_lock.release()

    def _index_folder(self, folder_id: str, *, force: bool, actor: str) -> Dict[str, Any]:
        folder = self.store.get_folder(folder_id)
        if folder is None:
            raise IndexerError("Folder not found.")
        try:
            root_real = validate_registered_root(folder["root_path"])
        except SecurityError as exc:
            self.store.update_folder_status(folder_id, "offline")
            raise IndexerError(str(exc)) from exc

        settings = self.store.get_settings()
        is_demo = bool(folder.get("is_demo"))
        caps = detect_capabilities()
        self.store.update_folder_status(folder_id, "indexing")
        self._set_progress(
            running=True,
            folder_label=folder["label"],
            folder_id=folder_id,
            files_done=0,
            files_total=0,
            skipped_unchanged=0,
            errors=0,
            last_summary="",
        )

        candidates: List[Tuple[Path, str, str]] = []
        skipped_symlinks = 0
        walk_errors: List[OSError] = []
        capped = False
        try:
            for dirpath, dirnames, filenames in os.walk(
                str(root_real), followlinks=False, onerror=walk_errors.append
            ):
                # Prune symlinked or noisy directories in-place.
                kept_dirs = []
                for dname in dirnames:
                    if dname in _SKIP_DIR_NAMES:
                        continue
                    dp = Path(dirpath) / dname
                    if os.path.islink(dp):
                        skipped_symlinks += 1
                        continue
                    kept_dirs.append(dname)
                dirnames[:] = sorted(kept_dirs)

                for fname in sorted(filenames):
                    if len(candidates) >= _MAX_INDEX_FILES_PER_ROOT:
                        break
                    if is_reserved_windows_name(fname):
                        continue
                    ext = Path(fname).suffix.lower()
                    file_type = SUPPORTED_EXTENSIONS.get(ext)
                    if not file_type:
                        continue
                    fp = Path(dirpath) / fname
                    if os.path.islink(fp) or has_symlink_in_path(fp, stop_at=root_real):
                        skipped_symlinks += 1
                        continue
                    try:
                        file_real = Path(os.path.realpath(str(fp)))
                        if not is_within_root(file_real, root_real) or not file_real.is_file():
                            continue
                        rel_path = safe_relative_display_path(root_real, file_real)
                    except OSError as exc:
                        walk_errors.append(exc)
                        continue
                    except SecurityError:
                        continue
                    candidates.append((file_real, rel_path, file_type))
                if len(candidates) >= _MAX_INDEX_FILES_PER_ROOT:
                    capped = True
                    break

            self._set_progress(files_total=len(candidates))
            valid_rels = {rel for _, rel, _ in candidates}
            indexed_count = 0
            unchanged_count = 0
            error_count = 0
            entry_total = 0
            warnings: List[str] = []
            if capped:
                warnings.append("Scan reached the file limit; existing entries outside this partial scan are preserved.")
            if walk_errors:
                warnings.append("Some directories could not be read; missing-file pruning skipped for this scan.")

            for idx, (file_real, rel_path, file_type) in enumerate(candidates, start=1):
                thumb_prefix = ""
                try:
                    if has_symlink_in_path(file_real, stop_at=root_real) or not is_within_root(file_real.resolve(), root_real):
                        raise SecurityError("Source path changed during scan.")
                    stat_info = file_real.stat()
                    size_bytes = int(stat_info.st_size)
                    mtime_ns = int(stat_info.st_mtime_ns)
                    existing = self.store.get_file_by_rel(folder_id, rel_path)
                    if (
                        not force
                        and existing is not None
                        and int(existing.get("index_version", 1)) >= index_version_for(file_real.suffix)
                        and int(existing["size_bytes"]) == size_bytes
                        and int(existing["mtime_ns"]) == mtime_ns
                    ):
                        unchanged_count += 1
                        self._set_progress(files_done=idx, skipped_unchanged=unchanged_count)
                        continue

                    thumb_prefix = f"{hashlib.sha256(f'{folder_id}:{rel_path}'.encode('utf-8')).hexdigest()[:12]}_{uuid.uuid4().hex[:12]}"
                    entries, warn = self._extract_file_entries(
                        file_real,
                        file_type=file_type,
                        thumb_prefix=thumb_prefix,
                        settings=settings,
                    )
                    if warn:
                        warnings.append(f"{file_real.name}: {warn}")
                    sha = _file_sha256_prefix(file_real)
                    after = file_real.stat()
                    if (
                        not sha
                        or has_symlink_in_path(file_real, stop_at=root_real)
                        or (stat_info.st_dev, stat_info.st_ino, stat_info.st_size, stat_info.st_mtime_ns, stat_info.st_ctime_ns)
                        != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                    ):
                        raise IndexerError("Source changed or became unreadable during indexing; previous index retained. Retry the scan.")
                    self.store.upsert_file_with_entries(
                        folder_id=folder_id,
                        rel_path=rel_path,
                        abs_path=str(file_real),
                        file_name=file_real.name,
                        file_type=file_type,
                        ext=file_real.suffix.lower(),
                        size_bytes=size_bytes,
                        mtime_ns=mtime_ns,
                        sha256=sha,
                        title=_nice_title(file_real),
                        entries=entries,
                        is_demo=is_demo,
                    )
                    indexed_count += 1
                    entry_total += len(entries)
                except SecurityError as exc:
                    if thumb_prefix:
                        for thumb in self.store.thumb_dir.glob(f"{thumb_prefix}_*.jpg"):
                            self.store._safe_delete_thumb(thumb.name)
                    error_count += 1
                    warnings.append(f"{file_real.name}: blocked ({exc})")
                except Exception as exc:
                    if thumb_prefix:
                        for thumb in self.store.thumb_dir.glob(f"{thumb_prefix}_*.jpg"):
                            self.store._safe_delete_thumb(thumb.name)
                    error_count += 1
                    warnings.append(f"{file_real.name}: {exc}")
                self._set_progress(files_done=idx, skipped_unchanged=unchanged_count, errors=error_count)

            removed_count = 0 if (capped or walk_errors) else self.store.prune_missing_files(folder_id, valid_rels)
            now = _utc_now()
            self.store.update_folder_status(folder_id, "ready", last_indexed_at=now)
            summary = (
                f"Indexed {indexed_count} file(s) ({entry_total} searchable items), "
                f"{unchanged_count} unchanged, {removed_count} pruned, "
                f"{skipped_symlinks} symlink(s) skipped."
            )
            if capped or walk_errors:
                summary += " Partial scan: previous entries outside the scan were retained."
            self._set_progress(running=False, last_summary=summary)
            self.store.log_activity(
                "folder_indexed",
                f"Indexed {folder['label']}",
                summary,
                severity="warning" if error_count or capped or walk_errors else "success",
                actor=actor,
            )
            return {
                "folder_id": folder_id,
                "folder_label": folder["label"],
                "indexed": indexed_count,
                "entries_added": entry_total,
                "unchanged": unchanged_count,
                "removed": removed_count,
                "skipped_symlinks": skipped_symlinks,
                "errors": error_count,
                "warnings": warnings[:25],
                "capabilities": caps,
                "summary": summary,
            }
        except Exception:
            self.store.update_folder_status(folder_id, "error")
            self._set_progress(running=False)
            raise

    def _extract_file_entries(
        self,
        file_real: Path,
        *,
        file_type: str,
        thumb_prefix: str,
        settings: Dict[str, Any],
    ) -> Tuple[List[Dict[str, Any]], str]:
        if file_type == "pdf":
            entries = parse_pdf_file(file_real, self.store.thumb_dir, thumb_prefix)
            warn = "PDF backend unavailable" if _pypdf_mod is None else ("PDF renderer unavailable; text/embedded images only" if pypdfium2 is None else "")
            return entries, warn
        if file_type == "docx":
            return parse_docx_file(file_real), ""
        if file_type == "pptx":
            return parse_pptx_file(file_real, self.store.thumb_dir, thumb_prefix), "Slides use text and embedded images; vector slide rendering is not supported"
        if file_type == "text":
            return parse_text_or_markdown(file_real), ""
        if file_type == "html":
            return parse_html_file(file_real), ""
        if file_type == "image":
            return parse_image_file(file_real, self.store.thumb_dir, thumb_prefix), ""
        if file_type == "video":
            entries, backend = parse_video_file(
                file_real,
                interval_seconds=int(settings.get("video_interval_seconds", 10)),
                max_frames=int(settings.get("video_max_frames", 90)),
                thumb_dir=self.store.thumb_dir,
                thumb_prefix=thumb_prefix,
            )
            warn = "video frame tools absent; indexed metadata only" if backend == "unavailable" else ""
            return entries, warn
        return [], ""

    def index_all_folders(self, *, force: bool = False, actor: str = "PC Host") -> List[Dict[str, Any]]:
        results = []
        for folder in self.store.list_folders():
            if not folder.get("enabled"):
                continue
            try:
                results.append(self.index_folder(folder["id"], force=force, actor=actor))
            except IndexerError as exc:
                results.append({"folder_id": folder["id"], "error": str(exc)})
        return results
