"""视觉工具注册。"""
from ...tools.registry import tool
from . import describe, ocr
import sys
from ...quiet import note as _qnote

@tool("vision_info", "查看图片信息（尺寸/格式/大小）。",
      {"path": {"type": "string"}}, ["path"])
def vision_info(path):
    if not describe.is_image(path):
        return f"[!!] 不是图片: {path}"
    i = describe.info(path)
    return f"[ok] {i.get('w')}x{i.get('h')} {i.get('format')} {i.get('size', 0)//1024}KB"

@tool("vision_describe", "视觉模型描述图片。prompt 可自定义。",
      {"path": {"type": "string"}, "prompt": {"type": "string"}}, ["path"])
def vision_describe(path, prompt="请详细描述这张图片的内容"):
    if not describe.is_image(path):
        return f"[!!] 不是图片: {path}"
    r = describe.describe(path, prompt=prompt)
    if "error" in r:
        return f"[!!] {r['error']}"
    return f"[ok] {r['text'][:3000]}"

@tool("vision_ocr", "提取图片里的文字（tesseract 或视觉模型）。",
      {"path": {"type": "string"}, "lang": {"type": "string"}}, ["path"])
def vision_ocr(path, lang="chi_sim+eng"):
    if not describe.is_image(path):
        return f"[!!] 不是图片: {path}"
    r = ocr.ocr(path, lang)
    if "error" in r:
        return f"[!!] {r['error']}"
    return f"[ok] ({r['engine']}) {r['text'][:3000]}"

@tool("vision_screenshot_analyze", "分析最近一张截图。",
      {"prompt": {"type": "string"}}, [])
def vision_screenshot_analyze(prompt="请描述这张截图"):
    import glob, os
    paths = []
    for base in ("/storage/emulated/0/DCIM/Screenshots",
                 "/sdcard/Pictures/Screenshots",
                 "/storage/emulated/0/Pictures/Screenshots"):
        paths += glob.glob(os.path.join(base, "*.png"))
        paths += glob.glob(os.path.join(base, "*.jpg"))
    if not paths:
        return "[!!] 未找到截图"
    latest = max(paths, key=os.path.getmtime)
    return vision_describe(latest, prompt)

@tool("vision_deps", "检查视觉依赖（PIL/tesseract）。", {}, [])
def vision_deps():
    pil = True
    try: __import__("PIL")
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/vision/tools:52")
        pil = False
    return f"PIL: {pil} | {ocr.available()}"
