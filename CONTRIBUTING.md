# Contributing to BackTrace

Thank you for helping improve BackTrace.

## Development Setup

```bash
pip install -e ".[vision,ocr]"
python -B -W error::ResourceWarning -m unittest discover -s tests -v
```

## Guidelines

1. Keep core dependencies minimal (`flask`, `pypdf`, `pillow`). Any heavier computer-vision or OCR library should remain optional with a graceful fallback.
2. Preserve strict CSP compatibility: avoid inline `<script>`, inline `<style>`, raw HTML string injection, direct DOM style mutations, inline style attributes, and external CDNs.
3. Preserve path, archive, and XML security guards when touching file ingestion or downloads.
4. Add unit tests covering normal behavior, boundary cases, and failure handling for every change.
5. Run `python -m compileall backtrace tests` and the full unittest suite before submitting a pull request.
