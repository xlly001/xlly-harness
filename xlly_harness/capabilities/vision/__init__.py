"""vision 能力：描述 + OCR。"""
from . import describe, ocr, tools  # noqa
import sys
from ...quiet import note as _qnote

__version__ = "1.0.0"

def health():
    try:
        __import__("PIL"); has_pil = True
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/vision/__init__:9")
        has_pil = False
    return {
        "name": "vision",
        "ready": has_pil,
        "PIL": has_pil,
        "tesseract": ocr.available().get("tesseract", False),
    }
