"""媒体处理：图片 OCR、PDF 读取、音频转写。"""

import subprocess
import shutil
import os
from .registry import tool


def _have(cmd):
    return shutil.which(cmd) is not None


def _run(cmd, timeout=30):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"[错误] {e}"


@tool("image_ocr",
      "本地 OCR 识别图片文字。需要 pkg install tesseract。"
      "比视觉模型更快、更省，但只认文字不认图像内容。",
      {"path": {"type": "string"},
       "lang": {"type": "string", "description": "语言，默认 chi_sim+eng"}},
      ["path"])
def _image_ocr(path, lang="chi_sim+eng"):
    if not _have("tesseract"):
        return ("[错误] 未安装 tesseract。\n"
                "跑：pkg install -y tesseract\n"
                "中文包：pkg install -y tesseract-langs 或 apt install tesseract-ocr-chi-sim")
    p = os.path.expanduser(path)
    if not os.path.exists(p):
        return f"[错误] 文件不存在：{p}"
    out = _run(["tesseract", p, "stdout", "-l", lang], timeout=60)
    return out.strip()[:4000] or "(未识别到文字)"


@tool("pdf_read",
      "读 PDF 文本。需要 pdftotext（pkg install poppler）"
      "或 Python 的 pypdf。",
      {"path": {"type": "string"},
       "pages": {"type": "string", "description": "页码范围，如 '1-5'，默认全部"}},
      ["path"])
def _pdf_read(path, pages=""):
    p = os.path.expanduser(path)
    if not os.path.exists(p):
        return f"[错误] 文件不存在：{p}"

    if _have("pdftotext"):
        cmd = ["pdftotext", "-layout"]
        if pages and "-" in pages:
            try:
                a, b = pages.split("-")
                cmd += ["-f", a.strip(), "-l", b.strip()]
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "tools/media:56")
        cmd += [p, "-"]
        out = _run(cmd, timeout=60)
        if len(out) > 8000:
            return out[:8000] + f"\n...（共 {len(out)} 字符）"
        return out.strip() or "(无文本)"

    # 退化：pypdf
    try:
        from pypdf import PdfReader
        r = PdfReader(p)
        parts = []
        for i, page in enumerate(r.pages):
            parts.append(f"--- 第 {i+1} 页 ---")
            parts.append(page.extract_text() or "")
            if len("\n".join(parts)) > 8000:
                break
        return "\n".join(parts)[:8000]
    except ImportError:
        return ("[错误] 需要 pdftotext（pkg install poppler）"
                "或 pip install pypdf")


@tool("audio_transcribe",
      "把音频文件转成文字。需要 whisper.cpp 或本地 whisper 命令。",
      {"path": {"type": "string"}}, ["path"])
def _audio_transcribe(path):
    p = os.path.expanduser(path)
    if not os.path.exists(p):
        return f"[错误] 文件不存在：{p}"
    # 常见：whisper CLI
    if _have("whisper"):
        out = _run(["whisper", p, "--language", "zh",
                    "--output_format", "txt"], timeout=300)
        return out[:4000] or "(无输出)"
    if _have("whisper-cli"):
        out = _run(["whisper-cli", "-m",
                    os.path.expanduser("~/whisper-models/ggml-base.bin"),
                    "-f", p, "-l", "zh"], timeout=300)
        return out[:4000] or "(无输出)"
    return ("[错误] 未安装 whisper。需要：\n"
            "1. pip install openai-whisper\n"
            "2. 或编译 whisper.cpp 并把 whisper-cli 放进 PATH\n"
            "首次会下载模型（~150MB）")
