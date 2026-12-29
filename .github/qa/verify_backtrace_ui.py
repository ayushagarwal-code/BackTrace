"""Check actual rendered BackTrace content without enabling release WebView debugging."""
from __future__ import annotations

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image, ImageOps, ImageStat


def norm(text: str) -> str:
    return "".join(c.lower() for c in text if c.isalnum())


def has_app_content(text: str) -> bool:
    normalized = norm(text)
    if "backtrace" not in normalized:
        return False
    errors = ("webpagenotavailable", "errconnectionrefused", "errfilenotfound",
              "errnamenotresolved", "errinternetdisconnected", "failedtoload",
              "errortoload", "applicationerror", "thissitecantbereached")
    if any(error in normalized for error in errors):
        return False
    # Home and search are actual UI controls/content. OCR of the app title or
    # splash screen alone is insufficient, even when the activity is resumed.
    signals = ("scanscreenshot", "searchtext", "usemyownfiles", "startwithyourownlibrary",
               "searchableitems", "rankedmatchcards", "visualfingerprints",
               "watchfolders", "instantsourcesearch")
    return any(signal in normalized for signal in signals)


def verify(tree_path: Path, screen_path: Path, package: str) -> None:
    root = ET.parse(tree_path).getroot()
    nodes = [node for node in root.iter("node") if node.get("package") == package]
    webviews = [node for node in nodes if node.get("class") == "android.webkit.WebView"]
    if not webviews:
        raise AssertionError("No visible app WebView")
    text = " ".join(" ".join((node.get("text") or "", node.get("content-desc") or ""))
                    for webview in webviews for node in webview.iter("node"))
    if has_app_content(text):
        print("Visible BackTrace title and controls verified in native accessibility tree.")
        return
    # Bound OCR to the foreground WebView rather than status/navigation bars.
    with Image.open(screen_path) as img:
        bounds = []
        for view in webviews:
            vals = [int(x) for x in re.findall(r"\d+", view.get("bounds", ""))]
            if len(vals) == 4:
                left, top, right, bottom = vals
                box = (max(0, left), max(0, top), min(img.width, right), min(img.height, bottom))
                if box[2] > box[0] and box[3] > box[1]:
                    bounds.append(box)
        if not bounds:
            raise AssertionError("No valid visible WebView bounds")
        box = max(bounds, key=lambda b: (b[2]-b[0])*(b[3]-b[1]))
        crop = ImageOps.autocontrast(img.crop(box).convert("L"))
        if ImageStat.Stat(crop).stddev[0] < 5:
            raise AssertionError("WebView pixels are nearly uniform (blank UI)")
        # Increase contrast/resolution and invert dark themes for OCR.
        if ImageStat.Stat(crop).mean[0] < 115:
            crop = ImageOps.invert(crop)
        crop = crop.resize((crop.width*2, crop.height*2), Image.Resampling.LANCZOS)
        with TemporaryDirectory(prefix="bt-ui-") as tmp:
            path = Path(tmp) / "webview.png"
            crop.save(path)
            result = subprocess.run(["tesseract", str(path), "stdout", "--psm", "11"],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=12)
        if result.returncode == 0 and has_app_content(result.stdout):
            print("Visible BackTrace title and actual UI controls verified using WebView screenshot OCR.")
            return
        # Print recognized synthetic labels for diagnosis, not credentials.
        raise AssertionError("BackTrace screen content not verified; OCR: " + result.stdout[:500])


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
