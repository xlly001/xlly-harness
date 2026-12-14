"""PDF 工具注册。"""
from ...tools.registry import tool
from . import reader, summarizer

@tool("pdf_info", "查看 PDF 信息（页数/大小/是否合法）。",
      {"path": {"type": "string"}}, ["path"])
def pdf_info(path):
    if not reader.is_pdf(path):
        return f"[!!] 不是 PDF: {path}"
    import os
    size = os.path.getsize(path) // 1024
    pages = reader.page_count(path)
    return f"[ok] {os.path.basename(path)} {size}KB | 页数 {pages} | 引擎 {reader.best_engine()}"

@tool("pdf_extract", "提取 PDF 文本。first/last 指定页范围。",
      {"path": {"type": "string"}, "first": {"type": "integer"}, "last": {"type": "integer"}},
      ["path"])
def pdf_extract(path, first=0, last=0):
    if not reader.is_pdf(path):
        return f"[!!] 不是 PDF: {path}"
    try:
        t = reader.extract(path, first, last)
        return f"[ok] 提取 {len(t)} 字符\n\n{t[:3000]}" + ("\n...（截断）" if len(t) > 3000 else "")
    except Exception as e:
        return f"[!!] 失败: {e}"

@tool("pdf_summary", "PDF 摘要：页数 + 关键词 + 首尾内容。",
      {"path": {"type": "string"}}, ["path"])
def pdf_summary(path):
    if not reader.is_pdf(path):
        return f"[!!] 不是 PDF: {path}"
    try:
        t = reader.extract(path)
        pages = reader.page_count(path)
        kws = summarizer.keywords(t, 8)
        return (f"[ok] 页数 {pages} | {len(t)} 字符 | 关键词 {', '.join(kws)}\n\n"
                f"{summarizer.brief(t, 1200)}")
    except Exception as e:
        return f"[!!] 失败: {e}"

@tool("pdf_ask", "在 PDF 里检索与问题最相关的段落。",
      {"path": {"type": "string"}, "question": {"type": "string"}},
      ["path", "question"])
def pdf_ask(path, question):
    if not reader.is_pdf(path):
        return f"[!!] 不是 PDF: {path}"
    try:
        t = reader.extract(path)
        cs = summarizer.search(t, question, top=3)
        return "[ok]\n\n" + ("\n---\n".join(cs) if cs else "未找到相关内容")
    except Exception as e:
        return f"[!!] 失败: {e}"

@tool("pdf_deps", "检查 PDF 依赖（pdftotext/pypdf/fitz）。", {}, [])
def pdf_deps():
    import shutil
    return (f"pdftotext: {bool(shutil.which('pdftotext'))} | "
            f"pdfinfo: {bool(shutil.which('pdfinfo'))} | "
            f"引擎: {reader.best_engine()}")
