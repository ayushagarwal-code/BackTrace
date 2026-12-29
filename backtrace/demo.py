"""Pure in-memory fictional study/work demo library generator (stdlib + Pillow)."""

from __future__ import annotations

import io
import zipfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

from .indexer import LibraryIndexer
from .search import find_sources
from .store import BackTraceStore


def _load_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _render_handshake_diagram(size: Tuple[int, int] = (960, 540), *, lecture_overlay: bool = False) -> Image.Image:
    """Create a crisp fictional TCP three-way handshake diagram using Pillow."""
    w, h = size
    img = Image.new("RGB", (w, h), (18, 23, 32))
    draw = ImageDraw.Draw(img)

    # Subtle grid lines so visual features stay distinct even after resize/crop.
    for x in range(0, w, 48):
        draw.line([(x, 0), (x, h)], fill=(28, 35, 48), width=1)
    for y in range(0, h, 48):
        draw.line([(0, y), (w, y)], fill=(28, 35, 48), width=1)

    # Outer accent panel.
    draw.rounded_rectangle([36, 30, w - 36, h - 30], radius=20, fill=(24, 30, 42), outline=(124, 111, 247), width=3)

    f_title = _load_font(30, bold=True)
    f_sub = _load_font(18)
    f_box = _load_font(22, bold=True)
    f_lbl = _load_font(20, bold=True)

    draw.text((68, 56), "TCP Three-Way Handshake Diagram", fill=(241, 245, 249), font=f_title)
    draw.text((68, 98), "Connection setup sequence: SYN, SYN-ACK, ACK", fill=(148, 163, 184), font=f_sub)

    # Client and Server lifelines.
    left_x, right_x = 240, w - 240
    draw.rounded_rectangle([left_x - 90, 146, left_x + 90, 198], radius=12, fill=(99, 85, 230))
    draw.text((left_x - 36, 159), "Client", fill=(255, 255, 255), font=f_box)

    draw.rounded_rectangle([right_x - 90, 146, right_x + 90, 198], radius=12, fill=(19, 130, 96))
    draw.text((right_x - 38, 159), "Server", fill=(255, 255, 255), font=f_box)

    draw.line([(left_x, 200), (left_x, h - 88)], fill=(124, 111, 247), width=5)
    draw.line([(right_x, 200), (right_x, h - 88)], fill=(52, 211, 153), width=5)

    # Three diagonal handshake arrows.
    arrows = [
        (left_x + 8, 240, right_x - 8, 286, (124, 111, 247), "1. SYN  seq=100"),
        (right_x - 8, 326, left_x + 8, 372, (52, 211, 153), "2. SYN-ACK  seq=300, ack=101"),
        (left_x + 8, 412, right_x - 8, 458, (251, 191, 36), "3. ACK  seq=101, ack=301"),
    ]
    for x1, y1, x2, y2, color, text in arrows:
        draw.line([(x1, y1), (x2, y2)], fill=color, width=6)
        direction = 1 if x2 > x1 else -1
        draw.polygon([(x2, y2), (x2 - direction * 18, y2 - 11), (x2 - direction * 14, y2 + 12)], fill=color)
        mid_x = (x1 + x2) // 2 - 120
        mid_y = (y1 + y2) // 2 - 28
        draw.rounded_rectangle([mid_x - 10, mid_y - 4, mid_x + 286, mid_y + 28], radius=8, fill=(13, 17, 23))
        draw.text((mid_x, mid_y), text, fill=color, font=f_lbl)

    if lecture_overlay:
        draw.rounded_rectangle([w - 230, 52, w - 64, 92], radius=10, fill=(13, 17, 23), outline=(52, 211, 153), width=2)
        draw.text((w - 210, 61), "Lecture 07  32:16", fill=(52, 211, 153), font=f_sub)
    return img


def _render_sliding_window_diagram(size: Tuple[int, int] = (960, 540)) -> Image.Image:
    """Create a distinct fictional sliding-window congestion diagram."""
    w, h = size
    img = Image.new("RGB", (w, h), (16, 26, 24))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([36, 30, w - 36, h - 30], radius=20, fill=(22, 34, 32), outline=(52, 211, 153), width=3)

    f_title = _load_font(28, bold=True)
    f_lbl = _load_font(18)
    draw.text((68, 56), "Sliding Window Congestion Control (AIMD)", fill=(241, 245, 249), font=f_title)
    draw.text((68, 96), "Slow start exponential climb followed by additive increase", fill=(167, 243, 208), font=f_lbl)

    # Axes and sawtooth curve.
    ox, oy = 110, h - 90
    draw.line([(ox, 150), (ox, oy), (w - 80, oy)], fill=(148, 163, 184), width=3)
    pts = [
        (ox, oy - 12), (ox + 70, oy - 30), (ox + 140, oy - 74), (ox + 210, oy - 160),
        (ox + 280, oy - 245), (ox + 282, oy - 120), (ox + 420, oy - 205), (ox + 560, oy - 285),
        (ox + 562, oy - 140), (ox + 720, oy - 235),
    ]
    draw.line(pts, fill=(52, 211, 153), width=6)
    for px, py in pts:
        draw.ellipse([px - 6, py - 6, px + 6, py + 6], fill=(251, 191, 36))
    return img


def _render_cropped_screenshot(source_img: Image.Image) -> bytes:
    """Produce a realistic cropped, resized, and JPEG-recompressed screenshot of the diagram."""
    w, h = source_img.size
    crop = source_img.crop((int(w * 0.04), int(h * 0.05), int(w * 0.96), int(h * 0.95)))
    resized = crop.resize((720, 405), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    resized.save(buf, format="JPEG", quality=72, optimize=True)
    return buf.getvalue()


def _pdf_escape(text: str) -> bytes:
    cleaned = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return cleaned.encode("latin-1", errors="replace")


def build_pure_pdf(pages: List[Dict[str, Any]]) -> bytes:
    """Build a valid multi-page PDF 1.4 purely in Python with real text and optional FlateDecode images."""
    objects: List[bytes] = []

    def add_obj(data: bytes) -> int:
        objects.append(data)
        return len(objects)

    catalog_id = add_obj(b"")  # placeholder 1
    pages_id = add_obj(b"")    # placeholder 2
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    bold_font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    page_ids: List[int] = []
    for spec in pages:
        title = str(spec.get("title") or "")
        lines = list(spec.get("lines") or [])
        img: Image.Image | None = spec.get("image")

        stream_cmds: List[bytes] = [
            b"BT",
            b"/F2 18 Tf",
            b"54 748 Td",
            b"(" + _pdf_escape(title) + b") Tj",
            b"/F1 11 Tf",
            b"0 -26 Td",
        ]
        for line in lines:
            stream_cmds.append(b"(" + _pdf_escape(str(line)) + b") Tj")
            stream_cmds.append(b"0 -17 Td")
        stream_cmds.append(b"ET")

        xobj_dict = b""
        if img is not None:
            rgb = img.convert("RGB").resize((480, 270), Image.Resampling.LANCZOS)
            compressed = zlib.compress(rgb.tobytes(), level=6)
            img_obj = (
                f"<< /Type /XObject /Subtype /Image /Width 480 /Height 270 "
                f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
                f"/Length {len(compressed)} >>\nstream\n"
            ).encode("ascii") + compressed + b"\nendstream"
            img_id = add_obj(img_obj)
            xobj_dict = f"/XObject << /Im1 {img_id} 0 R >>".encode("ascii")
            stream_cmds.extend([b"q", b"480 0 0 270 66 250 cm", b"/Im1 Do", b"Q"])

        content = b"\n".join(stream_cmds)
        content_id = add_obj(
            f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"\nendstream"
        )
        res = f"<< /Font << /F1 {font_id} 0 R /F2 {bold_font_id} 0 R >> ".encode("ascii") + xobj_dict + b" >>"
        page_obj = (
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources "
        ).encode("ascii") + res + f" /Contents {content_id} 0 R >>".encode("ascii")
        page_ids.append(add_obj(page_obj))

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def build_pure_docx(sections: List[Tuple[str, str, List[str]]]) -> bytes:
    """Create a valid minimal OOXML DOCX purely with stdlib zipfile."""
    paras: List[str] = []
    for style_id, heading, body_lines in sections:
        paras.append(
            f'<w:p><w:pPr><w:pStyle w:val="{_xml_escape(style_id)}"/></w:pPr>'
            f'<w:r><w:t>{_xml_escape(heading)}</w:t></w:r></w:p>'
        )
        for line in body_lines:
            paras.append(f'<w:p><w:r><w:t>{_xml_escape(line)}</w:t></w:r></w:p>')

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>" + "".join(paras) + "</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def build_pure_pptx(slides: List[Tuple[str, List[str]]]) -> bytes:
    """Create a valid minimal OOXML PPTX purely with stdlib zipfile."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        overrides = []
        for idx, (title, bullets) in enumerate(slides, start=1):
            shapes = [
                f"<p:sp><p:txBody><a:p><a:r><a:t>{_xml_escape(title)}</a:t></a:r></a:p></p:txBody></p:sp>"
            ]
            for bullet in bullets:
                shapes.append(
                    f"<p:sp><p:txBody><a:p><a:r><a:t>{_xml_escape(bullet)}</a:t></a:r></a:p></p:txBody></p:sp>"
                )
            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                "<p:cSld><p:spTree>" + "".join(shapes) + "</p:spTree></p:cSld></p:sld>"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml)
            overrides.append(
                f'<Override PartName="/ppt/slides/slide{idx}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
            )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            + "".join(overrides)
            + "</Types>",
        )
    return buf.getvalue()


def ensure_demo_assets(data_dir: Path) -> Dict[str, Any]:
    """Write the fictional demo library files inside data_dir/demo_library and return paths."""
    demo_root = data_dir / "demo_library"
    demo_root.mkdir(parents=True, exist_ok=True)
    probe_dir = data_dir / "demo_probes"
    probe_dir.mkdir(parents=True, exist_ok=True)

    handshake_img = _render_handshake_diagram((960, 540), lecture_overlay=False)
    lecture_frame = _render_handshake_diagram((960, 540), lecture_overlay=True)
    window_img = _render_sliding_window_diagram((960, 540))

    # Build a 14-page fictional Computer Networks Handbook PDF so Page 14 is genuinely Page 14!
    pdf_pages: List[Dict[str, Any]] = []
    chapter_topics = [
        ("Chapter 1: Physical Signals and Bandwidth", ["Attenuation, Nyquist limits, and baseband encoding fundamentals.", "Signal-to-noise ratio governs maximum channel capacity."]),
        ("Chapter 1: Twisted Pair and Fiber Media", ["Category 6A cabling reduces crosstalk at 10 Gbps runs.", "Single-mode optical fiber carries long-haul DWDM channels."]),
        ("Chapter 2: Data Link Framing", ["Byte stuffing and bit stuffing delimit variable-length frames.", "CRC-32 checksums detect burst transmission errors reliably."]),
        ("Chapter 2: Multiple Access Protocols", ["CSMA/CD handles collision detection on legacy shared Ethernet.", "CSMA/CA coordinates wireless airtime using RTS/CTS."]),
        ("Chapter 3: Switching and VLANs", ["Spanning Tree Protocol prevents Layer 2 forwarding loops.", "IEEE 802.1Q tags isolate campus broadcast domains."]),
        ("Chapter 3: IPv4 Addressing and Subnetting", ["CIDR prefix aggregation shrinks global backbone routing tables.", "NAT translates private RFC 1918 blocks at edge gateways."]),
        ("Chapter 4: IPv6 Header Design", ["Fixed 40-byte headers streamline router hardware forwarding.", "SLAAC pairs Neighbor Discovery with prefix advertisements."]),
        ("Chapter 4: Distance-Vector Routing", ["Bellman-Ford convergence can trigger count-to-infinity loops.", "Split horizon and poisoned reverse stabilize small topologies."]),
        ("Chapter 5: Link-State Routing (OSPF)", ["Flooded link-state advertisements build identical topology graphs.", "Dijkstra shortest-path trees update quickly after failures."]),
        ("Chapter 5: Inter-Domain BGP", ["Path-vector announcements advertise autonomous system paths.", "Local preference and MED express peering policy rules."]),
        ("Chapter 6: Transport Ports and UDP", ["Stateless UDP datagrams minimize latency for telemetry streams.", "Demultiplexing uses source port and destination port tuples."]),
        ("Chapter 6: Reliable Byte Streams", ["Sequence numbers order segments arriving across diverse paths.", "Cumulative acknowledgments confirm contiguous byte delivery."]),
        ("Chapter 7: Flow Control and Receive Window", ["Advertised window sizes prevent fast senders from overflowing buffers.", "Zero-window probes re-open stalled connections safely."]),
        (
            "Chapter 7: TCP Three-Way Handshake Diagram",
            [
                "Client opens a reliable stream with SYN seq=100 before sending data.",
                "Server responds with SYN-ACK seq=300, ack=101 to synchronize state.",
                "Client finishes the TCP three-way handshake diagram with ACK ack=301.",
                "Both endpoints transition cleanly into ESTABLISHED mode.",
            ],
        ),
    ]
    for idx, (title, lines) in enumerate(chapter_topics, start=1):
        spec: Dict[str, Any] = {"title": title, "lines": lines}
        if idx == 14:
            spec["image"] = handshake_img
        pdf_pages.append(spec)

    pdf_path = demo_root / "Computer_Networks_Handbook.pdf"
    pdf_path.write_bytes(build_pure_pdf(pdf_pages))

    docx_path = demo_root / "Semester_Notes.docx"
    docx_path.write_bytes(
        build_pure_docx(
            [
                ("Heading1", "Module 1 Packet Switching Basics", ["Routers forward datagrams independently using longest-prefix matching."]),
                ("Heading1", "Module 2 Transport Reliability", ["TCP guarantees ordered delivery through acknowledgments and timers."]),
                ("Heading2", "TCP Three-Way Handshake Review", ["SYN, SYN-ACK, and ACK synchronize initial sequence numbers before payload transfer."]),
                ("Heading1", "Module 3 Error Recovery", ["Fast retransmit triggers immediately after three duplicate acknowledgments."]),
                ("Heading1", "Module 4 Performance Tuning", ["Bufferbloat increases round-trip latency when router queues grow oversized."]),
                ("Heading2", "Sliding Window Congestion Control", ["AIMD pairs slow start exponential ramp-up with additive increase and multiplicative decrease after packet loss."]),
            ]
        )
    )

    pptx_path = demo_root / "Networking_Slides.pptx"
    pptx_path.write_bytes(
        build_pure_pptx(
            [
                ("Course Overview: Computer Networks", ["Layered protocols from physical media to web sockets."]),
                ("Framing and Error Detection", ["CRC polynomials catch burst noise on wireless links."]),
                ("IP Subnetting Walkthrough", ["CIDR /24 vs /26 allocation examples."]),
                ("Shortest Path Routing", ["OSPF areas keep LSA databases compact."]),
                ("UDP vs TCP Trade-Offs", ["Latency-sensitive audio compared with reliable streams."]),
                ("TCP Three-Way Handshake Diagram", ["Step 1: SYN seq=100", "Step 2: SYN-ACK seq=300 ack=101", "Step 3: ACK ack=301"]),
                ("Sliding Window Flow Control", ["Sender caps in-flight bytes at min(cwnd, rwnd)."]),
                ("Congestion Control (AIMD)", ["Slow start threshold halves after timeout loss events."]),
            ]
        )
    )

    md_path = demo_root / "Study_Cheat_Sheet.md"
    md_path.write_text(
        "# Quick Networking Summary\n\n"
        "Core reminders for transport and routing exams.\n\n"
        "## TCP Three-Way Handshake\n\n"
        "The TCP three-way handshake diagram confirms bidirectional reachability: "
        "Client sends SYN, Server replies SYN-ACK, Client returns ACK.\n\n"
        "## Sliding Window Congestion Control\n\n"
        "Slow start doubles congestion window each RTT until hitting ssthresh, "
        "then AIMD increases linearly and halves on triple duplicate ACK.\n",
        encoding="utf-8",
    )

    frame_path = demo_root / "Lecture_07_frame_32m16s.png"
    lecture_frame.save(frame_path, format="PNG")

    window_path = demo_root / "Congestion_Control_Chart.png"
    window_img.save(window_path, format="PNG")

    screenshot_bytes = _render_cropped_screenshot(handshake_img)
    probe_path = probe_dir / "sample_handshake_screenshot.jpg"
    probe_path.write_bytes(screenshot_bytes)

    return {
        "demo_root": demo_root,
        "probe_path": probe_path,
        "screenshot_bytes": screenshot_bytes,
    }


def load_demo_library(store: BackTraceStore, indexer: LibraryIndexer) -> Dict[str, Any]:
    """Generate, index, and seed initial demo searches so the dashboard shines immediately."""
    assets = ensure_demo_assets(store.data_dir)
    demo_root: Path = assets["demo_root"]
    screenshot_bytes: bytes = assets["screenshot_bytes"]

    folder = store.add_folder("Demo Study Library", str(demo_root), watch_active=True, is_demo=True)
    idx_result = indexer.index_folder(folder["id"], force=True, actor="Demo Loader")

    # Seed realistic initial history and top match results (screenshot + text query).
    store.clear_search_history() if not any(not h.get("is_demo") for h in store.list_search_history(50)) else None
    text_res = find_sources(
        store,
        query_text="Sliding window congestion control AIMD",
        query_label="Sliding window congestion control",
        record_history=True,
        is_demo=True,
    )
    img_res = find_sources(
        store,
        image_bytes=screenshot_bytes,
        query_label="Cropped Handshake Screenshot.jpg",
        record_history=True,
        is_demo=True,
    )

    store.log_activity(
        "demo_loaded",
        "Demo Study Library ready",
        "Created fictional PDF, DOCX, PPTX, Markdown, lecture frame, and cropped screenshot.",
        severity="success",
        actor="Demo Loader",
    )
    return {
        "folder": store.get_folder(folder["id"]),
        "index_summary": idx_result,
        "demo_screenshot_matches": img_res["matches"],
        "demo_text_matches": text_res["matches"],
        "probe_path": str(assets["probe_path"]),
    }
