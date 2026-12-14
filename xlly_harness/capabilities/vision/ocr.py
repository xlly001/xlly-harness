"""OCR：tesseract 优先，无则回退视觉模型。"""
import subprocess, shutil, os
import sys
from ...quiet import note as _qnote

def _have(c): return shutil.which(c) is not None

def _tesseract(path, lang="chi_sim+eng"):
    if not _have("tesseract"): return None
    out = path + ".ocr"
    try:
        r = subprocess.run(["tesseract", path, out, "-l", lang],
                           capture_output=True, timeout=60)
        if r.returncode != 0: return None
        with open(out + ".txt", encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/vision/ocr:15")
        return None
    finally:
        try: os.unlink(out + ".txt")
        except Exception:
            _qnote(sys.exc_info()[1], "capabilities/vision/ocr:19")
            pass

def ocr(path, lang="chi_sim+eng"):
    t = _tesseract(path, lang)
    if t is not None:
        return {"engine": "tesseract", "text": t}
    from . import describe
    r = describe.describe(path, prompt="请提取图片中所有可见文字，原样输出，不要解释。",
                          max_tokens=1200)
    if "error" in r:
        return {"engine": "vision", "error": r["error"]}
    return {"engine": "vision", "text": r["text"]}

def available():
    return {"tesseract": _have("tesseract")}
