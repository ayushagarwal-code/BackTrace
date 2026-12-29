"""Perceptual visual fingerprinting, optional OpenCV/video sampling, and optional OCR."""

from __future__ import annotations

import hashlib
import io
import math
import shutil
import subprocess
import tempfile
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageOps

from .security import MAX_IMAGE_PIXELS, MAX_IMAGE_UPLOAD_BYTES, SecurityError

# Optional heavy/system dependencies detected safely at runtime.
try:
    import cv2  # type: ignore
except Exception:
    cv2 = None

try:
    import numpy as np  # type: ignore
except Exception:
    np = None

try:
    import pytesseract  # type: ignore
except Exception:
    pytesseract = None

try:
    import pypdf as _pypdf_mod  # type: ignore
    _PDF_BACKEND = "pypdf"
except Exception:
    try:
        import PyPDF2 as _pypdf_mod  # type: ignore
        _PDF_BACKEND = "PyPDF2"
    except Exception:
        _pypdf_mod = None
        _PDF_BACKEND = "none"

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
_ALLOWED_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "WEBP", "BMP", "TIFF"})
_THUMB_MAX_SIZE = (360, 220)


def detect_capabilities() -> Dict[str, Any]:
    """Return runtime support flags for optional parsers and accelerators."""
    ffmpeg_path = shutil.which("ffmpeg")
    tesseract_bin = shutil.which("tesseract")
    ocr_available = bool(pytesseract is not None and tesseract_bin)
    video_backend = "opencv" if cv2 is not None else ("ffmpeg" if ffmpeg_path else "none")
    return {
        "pdf_backend": _PDF_BACKEND,
        "pdf_available": _pypdf_mod is not None,
        "docx_available": True,
        "pptx_available": True,
        "image_available": True,
        "opencv_available": cv2 is not None,
        "ffmpeg_available": bool(ffmpeg_path),
        "video_available": video_backend != "none",
        "video_backend": video_backend,
        "ocr_available": ocr_available,
    }


def _open_image_safe(source: bytes | Path) -> Image.Image:
    """Open and normalize an image safely, enforcing format and pixel caps."""
    if isinstance(source, bytes):
        if not source:
            raise SecurityError("Image payload is empty.")
        if len(source) > MAX_IMAGE_UPLOAD_BYTES:
            raise SecurityError("Image exceeds the 10 MB upload limit.")
        stream = io.BytesIO(source)
    else:
        path = Path(source)
        if not path.is_file():
            raise SecurityError("Image file does not exist.")
        if path.stat().st_size > MAX_IMAGE_UPLOAD_BYTES * 5:
            raise SecurityError("Image file exceeds safety limit for indexing.")
        stream = path  # type: ignore[assignment]

    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            with Image.open(stream) as raw:
                fmt = (raw.format or "").upper()
                if fmt and fmt not in _ALLOWED_IMAGE_FORMATS:
                    raise SecurityError(f"Unsupported image format: {fmt}")
                w, h = raw.size
                if w <= 0 or h <= 0 or (w * h) > MAX_IMAGE_PIXELS:
                    raise SecurityError("Image dimensions exceed safety limit.")
                img = ImageOps.exif_transpose(raw)
                img = img.convert("RGB")
                img.load()
                return img
        except Image.DecompressionBombError as exc:
            raise SecurityError("Image dimensions exceed decompression safety limit.") from exc
        except Image.DecompressionBombWarning as exc:
            raise SecurityError("Image triggered decompression bomb protection.") from exc
        except SecurityError:
            raise
        except Exception as exc:
            raise SecurityError(f"Could not decode image: {exc}") from exc


def compute_dhash(img: Image.Image) -> str:
    """Compute a 64-bit difference hash (16-char lowercase hex)."""
    gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(gray.getdata())
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            left = pixels[offset + col]
            right = pixels[offset + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return f"{bits:016x}"


def compute_ahash(img: Image.Image) -> str:
    """Compute a 64-bit average luminance hash (16-char lowercase hex)."""
    gray = img.convert("L").resize((8, 8), Image.Resampling.LANCZOS)
    pixels = list(gray.getdata())
    avg = sum(pixels) / 64.0
    bits = 0
    for val in pixels:
        bits = (bits << 1) | (1 if val >= avg else 0)
    return f"{bits:016x}"


def compute_tile_signature(img: Image.Image, grid: int = 4) -> List[float]:
    """Compute a normalized RGB + luminance 4x4 grid signature (48 floats)."""
    small = img.convert("RGB").resize((grid, grid), Image.Resampling.LANCZOS)
    raw: List[float] = []
    for r, g, b in small.getdata():
        raw.append(round(r / 255.0, 4))
        raw.append(round(g / 255.0, 4))
        raw.append(round(b / 255.0, 4))
    return raw


def compute_tile_crops(img: Image.Image) -> Dict[str, Any]:
    """Compute a secondary center-crop dHash/aHash to improve cropped screenshot recall."""
    w, h = img.size
    if w < 32 or h < 32:
        return {"center_dhash": "", "center_ahash": ""}
    mx = int(w * 0.12)
    my = int(h * 0.12)
    crop = img.crop((mx, my, max(mx + 8, w - mx), max(my + 8, h - my)))
    return {
        "center_dhash": compute_dhash(crop),
        "center_ahash": compute_ahash(crop),
    }


def compute_orb_features(img: Image.Image, max_features: int = 128) -> Tuple[int, Optional[str]]:
    """Compute optional OpenCV ORB keypoint count and compact digest (safe fallback if absent)."""
    if cv2 is None or np is None:
        return 0, None
    try:
        arr = np.asarray(img.convert("L"))
        h, w = arr.shape[:2]
        if h < 20 or w < 20:
            return 0, None
        max_dim = 640
        if max(h, w) > max_dim:
            scale = max_dim / float(max(h, w))
            arr = cv2.resize(arr, (max(16, int(w * scale)), max(16, int(h * scale))))
        orb = cv2.ORB_create(nfeatures=max_features)
        keypoints, descriptors = orb.detectAndCompute(arr, None)
        if descriptors is None or not keypoints:
            return 0, None
        digest = hashlib.sha256(descriptors[:16].tobytes()).hexdigest()[:16]
        return len(keypoints), digest
    except Exception:
        return 0, None


def compute_color_histogram(img: Image.Image) -> Optional[List[float]]:
    """Compute a compact 24-bin RGB histogram (8 bins/channel) using Pillow or OpenCV."""
    try:
        rgb = img.convert("RGB").resize((160, 160), Image.Resampling.BILINEAR)
        if cv2 is not None and np is not None:
            arr = np.asarray(rgb)
            bins: List[float] = []
            for ch in range(3):
                hist = cv2.calcHist([arr], [ch], None, [8], [0, 256]).flatten()
                total = float(hist.sum()) or 1.0
                bins.extend(round(float(v) / total, 5) for v in hist)
            return bins
        raw_hist = rgb.histogram()
        bins = []
        for ch in range(3):
            slice_ch = raw_hist[ch * 256 : (ch + 1) * 256]
            total = float(sum(slice_ch)) or 1.0
            for b in range(8):
                val = sum(slice_ch[b * 32 : (b + 1) * 32])
                bins.append(round(val / total, 5))
        return bins
    except Exception:
        return None


def extract_visual_fingerprint(source: bytes | Path | Image.Image) -> Dict[str, Any]:
    """Compute full visual fingerprint dictionary from bytes, Path, or PIL Image."""
    if isinstance(source, Image.Image):
        img = source.convert("RGB")
    else:
        img = _open_image_safe(source)

    dhash = compute_dhash(img)
    ahash = compute_ahash(img)
    tile_sig = compute_tile_signature(img, grid=4)
    crops = compute_tile_crops(img)
    orb_count, orb_digest = compute_orb_features(img)
    hist = compute_color_histogram(img)
    return {
        "width": img.size[0],
        "height": img.size[1],
        "dhash": dhash,
        "ahash": ahash,
        "center_dhash": crops["center_dhash"],
        "center_ahash": crops["center_ahash"],
        "tile_sig": tile_sig,
        "color_hist": hist or [],
        "orb_count": orb_count,
        "orb_digest": orb_digest or "",
    }


def extract_ocr_text(source: bytes | Path | Image.Image) -> Tuple[str, bool]:
    """Attempt optional OCR via pytesseract + local binary. Returns (text, used_ocr)."""
    if pytesseract is None or shutil.which("tesseract") is None:
        return "", False
    try:
        img = source.convert("RGB") if isinstance(source, Image.Image) else _open_image_safe(source)
        text = pytesseract.image_to_string(img, timeout=8)
        return (text or "").strip()[:8000], True
    except Exception:
        return "", False


def save_thumbnail(img: Image.Image, dest_path: Path) -> bool:
    """Save a compact JPEG thumbnail safely to the app data directory."""
    try:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        thumb = img.convert("RGB").copy()
        thumb.thumbnail(_THUMB_MAX_SIZE, Image.Resampling.LANCZOS)
        thumb.save(dest_path, format="JPEG", quality=78, optimize=True)
        return True
    except Exception:
        return False


def format_timestamp(seconds: float) -> str:
    """Format seconds as MM:SS or H:MM:SS for video frame locators."""
    total = max(0, int(round(seconds)))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def hamming_distance_hex(hex_a: str, hex_b: str) -> int:
    """Compute bit Hamming distance between two equal-length hex hash strings."""
    if not hex_a or not hex_b or len(hex_a) != len(hex_b):
        return 64
    try:
        return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()
    except ValueError:
        return 64


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """Compute cosine similarity between two numeric vectors in [0.0, 1.0]."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b):
        dot += a * b
        norm_a += a * a
        norm_b += b * b
    if norm_a <= 1e-12 or norm_b <= 1e-12:
        return 0.0
    score = dot / math.sqrt(norm_a * norm_b)
    return max(0.0, min(1.0, score))


def histogram_similarity(hist_a: List[float], hist_b: List[float]) -> float:
    """Compute histogram intersection similarity in [0.0, 1.0]."""
    if not hist_a or not hist_b or len(hist_a) != len(hist_b):
        return 0.0
    inter = sum(min(max(0.0, a), max(0.0, b)) for a, b in zip(hist_a, hist_b))
    # Each RGB channel sums to ~1.0, so 3 channels sum to ~3.0.
    return max(0.0, min(1.0, inter / 3.0))


def compute_visual_similarity(query_fp: Dict[str, Any], candidate_fp: Dict[str, Any]) -> Tuple[float, str]:
    """Combine dHash, aHash, crop-hash, 4x4 tile cosine, and color histogram into [0, 1]."""
    c_dhash = str(candidate_fp.get("dhash") or "")
    c_ahash = str(candidate_fp.get("ahash") or "")
    q_dhash = str(query_fp.get("dhash") or "")
    q_ahash = str(query_fp.get("ahash") or "")
    if not (c_dhash and q_dhash):
        return 0.0, ""

    d_dist = hamming_distance_hex(q_dhash, c_dhash)
    a_dist = hamming_distance_hex(q_ahash, c_ahash) if (q_ahash and c_ahash) else 64

    # Check center-crop hash to catch cropped screenshots of slides or frames.
    crop_d_candidates = [d_dist]
    q_cd = str(query_fp.get("center_dhash") or "")
    c_cd = str(candidate_fp.get("center_dhash") or "")
    if c_cd and q_dhash:
        crop_d_candidates.append(hamming_distance_hex(q_dhash, c_cd))
    if q_cd and c_dhash:
        crop_d_candidates.append(hamming_distance_hex(q_cd, c_dhash))
    if q_cd and c_cd:
        crop_d_candidates.append(hamming_distance_hex(q_cd, c_cd))
    best_d_dist = min(crop_d_candidates)

    d_sim = max(0.0, 1.0 - (best_d_dist / 64.0))
    a_sim = max(0.0, 1.0 - (a_dist / 64.0))

    q_tiles = query_fp.get("tile_sig") or []
    c_tiles = candidate_fp.get("tile_sig") or []
    tile_sim = cosine_similarity(q_tiles, c_tiles) if (q_tiles and c_tiles) else d_sim

    q_hist = query_fp.get("color_hist") or []
    c_hist = candidate_fp.get("color_hist") or []
    hist_sim = histogram_similarity(q_hist, c_hist) if (q_hist and c_hist) else tile_sim

    # Weighted blend tuned for resized, JPEG-recompressed, and lightly cropped screenshots.
    score = (0.45 * d_sim) + (0.20 * a_sim) + (0.20 * tile_sim) + (0.15 * hist_sim)

    # Slight boost when ORB keypoint counts indicate structured diagram/slide content and hashes align.
    q_orb = int(query_fp.get("orb_count") or 0)
    c_orb = int(candidate_fp.get("orb_count") or 0)
    orb_bonus = 0.0
    if q_orb >= 12 and c_orb >= 12 and best_d_dist <= 14:
        orb_ratio = min(q_orb, c_orb) / float(max(q_orb, c_orb))
        orb_bonus = 0.04 * orb_ratio
    final_score = max(0.0, min(1.0, score + orb_bonus))

    # Build human-readable match reason.
    bits_diff = best_d_dist
    if bits_diff <= 4 and hist_sim >= 0.85:
        reason = f"Near-identical perceptual hash ({bits_diff}/64 bits diff) and color layout"
    elif bits_diff <= 10:
        reason = f"Strong visual match (dHash {bits_diff}/64 bits diff, {int(round(tile_sim * 100))}% tile match)"
    elif bits_diff <= 18:
        reason = f"Similar layout/crop (dHash {bits_diff}/64 bits diff, {int(round(hist_sim * 100))}% palette match)"
    elif final_score >= 0.55:
        reason = f"Partial palette & framing similarity ({int(round(hist_sim * 100))}% color, {int(round(tile_sim * 100))}% tile)"
    else:
        reason = f"Low visual overlap (dHash {bits_diff}/64 bits diff)"
    return round(final_score, 4), reason


def sample_video_frames(
    video_path: Path,
    *,
    interval_seconds: int = 10,
    max_frames: int = 120,
    thumb_dir: Optional[Path] = None,
    thumb_prefix: str = "vid",
) -> Tuple[List[Dict[str, Any]], str]:
    """Sample frames every N seconds using OpenCV or ffmpeg; returns (frames, backend_note)."""
    interval = max(1, int(interval_seconds))
    limit = max(1, min(int(max_frames), 600))

    if cv2 is not None:
        frames = _sample_video_opencv(video_path, interval, limit, thumb_dir, thumb_prefix)
        if frames is not None:
            return frames, "opencv"

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        frames = _sample_video_ffmpeg(ffmpeg_bin, video_path, interval, limit, thumb_dir, thumb_prefix)
        if frames is not None:
            return frames, "ffmpeg"

    return [], "unavailable"


def _sample_video_opencv(
    video_path: Path,
    interval: int,
    max_frames: int,
    thumb_dir: Optional[Path],
    thumb_prefix: str,
) -> Optional[List[Dict[str, Any]]]:
    cap = None
    results: List[Dict[str, Any]] = []
    try:
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return None
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fps <= 0.1 or fps > 240.0:
            fps = 25.0
        duration = (frame_count / fps) if frame_count > 0 else 0.0
        step_frames = max(1, int(round(fps * interval)))
        idx = 0
        captured = 0
        while captured < max_frames:
            if frame_count > 0 and idx >= frame_count:
                break
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, bgr = cap.read()
            if not ok or bgr is None:
                break
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            img = Image.fromarray(rgb)
            sec = idx / fps
            fp = extract_visual_fingerprint(img)
            thumb_rel = ""
            if thumb_dir is not None:
                t_name = f"{thumb_prefix}_{captured:04d}.jpg"
                if save_thumbnail(img, thumb_dir / t_name):
                    thumb_rel = t_name
            results.append(
                {
                    "timestamp_sec": round(sec, 2),
                    "timestamp_label": format_timestamp(sec),
                    "duration_sec": round(duration, 2),
                    "fingerprint": fp,
                    "thumb_name": thumb_rel,
                }
            )
            captured += 1
            idx += step_frames
        return results
    except Exception:
        return None
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass


def _sample_video_ffmpeg(
    ffmpeg_bin: str,
    video_path: Path,
    interval: int,
    max_frames: int,
    thumb_dir: Optional[Path],
    thumb_prefix: str,
) -> Optional[List[Dict[str, Any]]]:
    results: List[Dict[str, Any]] = []
    try:
        with tempfile.TemporaryDirectory(prefix="bt_vid_") as tmp:
            pattern = str(Path(tmp) / "frame_%04d.jpg")
            cmd = [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel", "error",
                "-nostdin",
                "-i", str(video_path),
                "-vf", f"fps=1/{interval},scale=640:-2",
                "-frames:v", str(max_frames),
                "-q:v", "5",
                pattern,
            ]
            proc = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
                shell=False,
            )
            if proc.returncode != 0:
                return None
            frame_files = sorted(Path(tmp).glob("frame_*.jpg"))
            for i, fpath in enumerate(frame_files):
                try:
                    img = _open_image_safe(fpath)
                except SecurityError:
                    continue
                sec = float(i * interval)
                fp = extract_visual_fingerprint(img)
                thumb_rel = ""
                if thumb_dir is not None:
                    t_name = f"{thumb_prefix}_{i:04d}.jpg"
                    if save_thumbnail(img, thumb_dir / t_name):
                        thumb_rel = t_name
                results.append(
                    {
                        "timestamp_sec": round(sec, 2),
                        "timestamp_label": format_timestamp(sec),
                        "duration_sec": round(len(frame_files) * interval, 2),
                        "fingerprint": fp,
                        "thumb_name": thumb_rel,
                    }
                )
            return results
    except Exception:
        return None
