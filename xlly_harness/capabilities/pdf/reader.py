"""PDF 文本提取：pdftotext / pypdf / fitz 三级降级。"""
import os, subprocess, tempfile, shutil
import sys
from ...quiet import note as _qnote

def have(c): return shutil.which(c) is not None

def is_pdf(p):
    if not p or not os.path.exists(p): return False
    if p.lower().endswith(".pdf"): return True
    try:
        with open(p, "rb") as f: return f.read(4) == b"%PDF"
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/pdf/reader:11")
        return False

def _pdftotext(path, first=0, last=0):
    out = tempfile.mktemp(suffix=".txt")
    cmd = ["pdftotext", "-layout", "-enc", "UTF-8"]
    if first: cmd += ["-f", str(first)]
    if last:  cmd += ["-l", str(last)]
    cmd += [path, out]
    r = subprocess.run(cmd, capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:200])
    try:
        with open(out, encoding="utf-8", errors="replace") as f:
            return f.read()
    finally:
        try: os.unlink(out)
        except Exception:
            _qnote(sys.exc_info()[1], "capabilities/pdf/reader:27")
            pass

def _pypdf(path, first=0, last=0):
    from pypdf import PdfReader
    rd = PdfReader(path)
    a = (first - 1) if first else 0
    b = last if last else len(rd.pages)
    return "\n".join((rd.pages[i].extract_text() or "") for i in range(a, min(b, len(rd.pages))))

def _fitz(path, first=0, last=0):
    import fitz
    d = fitz.open(path)
    a = (first - 1) if first else 0
    b = last if last else len(d)
    return "\n".join(d[i].get_text() for i in range(a, min(b, len(d))))

def best_engine():
    if have("pdftotext"): return "pdftotext"
    try: __import__("pypdf"); return "pypdf"
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/pdf/reader:46")
        pass
    try: __import__("fitz"); return "fitz"
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/pdf/reader:48")
        pass
    return None

def extract(path, first=0, last=0):
    e = best_engine()
    if not e:
        raise RuntimeError("无 PDF 引擎（pkg install poppler）")
    return {"pdftotext": _pdftotext, "pypdf": _pypdf, "fitz": _fitz}[e](path, first, last)

def page_count(path):
    try:
        r = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=10)
        if r.returncode != 0: return 0
        for line in r.stdout.split("\n"):
            if line.startswith("Pages:"): return int(line.split(":",1)[1].strip())
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/pdf/reader:63")
        pass
    return 0
