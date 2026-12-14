"""Office 文档生成：Word / Excel / PPT / CSV / Markdown。"""

import os
import sys
import csv as _csv
from .registry import tool


# ── 依赖检查 ──────────────────────────────────
def _check_libs():
    out = {}
    for label, mod in [("python-docx", "docx"),
                       ("openpyxl", "openpyxl"),
                       ("python-pptx", "pptx")]:
        try:
            __import__(mod)
            out[label] = True
        except ImportError:
            out[label] = False
    return out


def _expand(path):
    p = os.path.expanduser(path)
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


# ═══════════════════════════════════════════
# Word
# ═══════════════════════════════════════════
@tool("create_docx",
      "生成 Word 文档 (.docx)。blocks 支持："
      "heading/paragraph/bullet/numbered/table/image/page_break。"
      "用户说'写个 Word''生成报告'时用。需要 python-docx。",
      {"path": {"type": "string", "description": "保存路径，如 ~/storage/shared/Documents/report.docx"},
       "title": {"type": "string", "description": "文档标题（可选）"},
       "blocks": {"type": "array", "description": "内容块列表", "items": {"type": "object"}}},
      ["path", "blocks"])
def _create_docx(path, blocks, title=""):
    try:
        from docx import Document
        from docx.shared import Inches
    except ImportError:
        return ("[错误] 未装 python-docx。跑：pip install python-docx\n"
                "如果编译 lxml 失败：pkg install -y libxml2 libxslt")
    doc = Document()
    if title:
        doc.add_heading(title, level=0)
    for b in (blocks or []):
        t = b.get("type", "paragraph")
        try:
            if t == "heading":
                doc.add_heading(b.get("text", ""), level=b.get("level", 1))
            elif t == "paragraph":
                doc.add_paragraph(b.get("text", ""))
            elif t == "bullet":
                for item in b.get("items", []):
                    doc.add_paragraph(str(item), style="List Bullet")
            elif t == "numbered":
                for item in b.get("items", []):
                    doc.add_paragraph(str(item), style="List Number")
            elif t == "table":
                headers = b.get("headers") or []
                rows = b.get("rows") or []
                if headers:
                    tbl = doc.add_table(rows=1, cols=len(headers))
                    try:
                        tbl.style = "Light Grid Accent 1"
                    except Exception as _e:
                        from ..quiet import note as _qnote
                        _qnote(_e, "tools/office:68")
                    hdr = tbl.rows[0].cells
                    for i, h in enumerate(headers):
                        hdr[i].text = str(h)
                    for row in rows:
                        cells = tbl.add_row().cells
                        for i, v in enumerate(row):
                            if i < len(cells):
                                cells[i].text = str(v)
            elif t == "image":
                p = b.get("path", "")
                if p and os.path.exists(os.path.expanduser(p)):
                    doc.add_picture(os.path.expanduser(p),
                                    width=Inches(b.get("width", 5)))
            elif t == "page_break":
                doc.add_page_break()
        except Exception as e:
            doc.add_paragraph(f"[块渲染失败: {e}]")
    p = _expand(path)
    doc.save(p)
    return f"[ok] Word 已保存：{p}"


@tool("read_docx",
      "读取 Word 文档的文本内容（含表格）。",
      {"path": {"type": "string"}}, ["path"])
def _read_docx(path):
    try:
        from docx import Document
    except ImportError:
        return "[错误] 未装 python-docx"
    p = os.path.expanduser(path)
    if not os.path.exists(p):
        return f"[错误] 文件不存在：{p}"
    doc = Document(p)
    out = []
    for para in doc.paragraphs:
        if para.text.strip():
            out.append(para.text)
    for tbl in doc.tables:
        for row in tbl.rows:
            out.append(" | ".join(c.text for c in row.cells))
    return "\n".join(out)[:8000] or "(空文档)"


# ═══════════════════════════════════════════
# Excel
# ═══════════════════════════════════════════
@tool("create_xlsx",
      "生成 Excel 表格 (.xlsx)。sheets 是工作表列表，每个 "
      "{name, headers, rows}。用户说'做个表格''生成 Excel'时用。需要 openpyxl。",
      {"path": {"type": "string"},
       "sheets": {"type": "array", "description": "工作表列表", "items": {"type": "object"}}},
      ["path", "sheets"])
def _create_xlsx(path, sheets):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        return "[错误] 未装 openpyxl。跑：pip install openpyxl"
    wb = Workbook()
    wb.remove(wb.active)
    for sh in (sheets or []):
        name = (sh.get("name") or "Sheet")[:31]
        ws = wb.create_sheet(title=name)
        headers = sh.get("headers") or []
        rows = sh.get("rows") or []
        start_row = 1
        if headers:
            for i, h in enumerate(headers, 1):
                c = ws.cell(row=1, column=i, value=h)
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="4472C4")
                c.alignment = Alignment(horizontal="center")
            start_row = 2
        for ri, row in enumerate(rows):
            for ci, v in enumerate(row, 1):
                ws.cell(row=start_row + ri, column=ci, value=v)
        # 自动列宽
        try:
            ncol = max(len(headers),
                       max((len(r) for r in rows), default=0))
            for ci in range(1, ncol + 1):
                maxlen = 8
                for r in range(1, start_row + len(rows)):
                    cell = ws.cell(row=r, column=ci)
                    if cell.value is not None:
                        maxlen = max(maxlen, len(str(cell.value)) + 2)
                col_letter = ws.cell(row=1, column=ci).column_letter
                ws.column_dimensions[col_letter].width = min(maxlen, 40)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/office:159")
    p = _expand(path)
    wb.save(p)
    return f"[ok] Excel 已保存：{p}"


@tool("read_xlsx",
      "读取 Excel 内容，返回各工作表的文本。",
      {"path": {"type": "string"},
       "max_rows": {"type": "integer"}}, ["path"])
def _read_xlsx(path, max_rows=100):
    try:
        from openpyxl import load_workbook
    except ImportError:
        return "[错误] 未装 openpyxl"
    p = os.path.expanduser(path)
    if not os.path.exists(p):
        return f"[错误] 文件不存在：{p}"
    wb = load_workbook(p, data_only=True)
    out = []
    for ws in wb.worksheets:
        out.append(f"=== {ws.title} ===")
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= max_rows:
                out.append(f"...(截断，共 {ws.max_row} 行)")
                break
            out.append(" | ".join("" if c is None else str(c) for c in row))
    return "\n".join(out)[:8000]


# ═══════════════════════════════════════════
# PPT
# ═══════════════════════════════════════════
@tool("create_pptx",
      "生成 PPT 演示文稿 (.pptx)。slides 每项 {layout, title, subtitle/bullets}。"
      "layout: title（标题页）/ section（章节）/ content（内容页）。需要 python-pptx。",
      {"path": {"type": "string"},
       "slides": {"type": "array", "items": {"type": "object"}},
       "title": {"type": "string"}},
      ["path", "slides"])
def _create_pptx(path, slides, title=""):
    try:
        from pptx import Presentation
        from pptx.util import Inches
    except ImportError:
        return "[错误] 未装 python-pptx。跑：pip install python-pptx"
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    for s in (slides or []):
        layout_name = s.get("layout", "content")
        try:
            if layout_name == "title":
                slide = prs.slides.add_slide(prs.slide_layouts[0])
                slide.shapes.title.text = s.get("title", title or "")
                try:
                    slide.placeholders[1].text = s.get("subtitle", "")
                except Exception as _e:
                    from ..quiet import note as _qnote
                    _qnote(_e, "tools/office:217")
            elif layout_name == "section":
                slide = prs.slides.add_slide(prs.slide_layouts[2])
                slide.shapes.title.text = s.get("title", "")
            else:
                slide = prs.slides.add_slide(prs.slide_layouts[1])
                slide.shapes.title.text = s.get("title", "")
                bullets = s.get("bullets") or []
                if bullets:
                    tf = slide.placeholders[1].text_frame
                    tf.text = str(bullets[0])
                    for b in bullets[1:]:
                        p = tf.add_paragraph()
                        p.text = str(b)
        except Exception as e:
            sys.stderr.write(f"幻灯片渲染失败：{e}\n")
    p = _expand(path)
    prs.save(p)
    return f"[ok] PPT 已保存：{p}"


# ═══════════════════════════════════════════
# CSV / Markdown（无依赖兜底）
# ═══════════════════════════════════════════
@tool("create_csv",
      "生成 CSV 表格。无依赖，任何情况都能用。"
      "headers 是表头，rows 是数据行。",
      {"path": {"type": "string"},
       "headers": {"type": "array", "items": {"type": "string"}},
       "rows": {"type": "array", "items": {"type": "array"}}},
      ["path", "rows"])
def _create_csv(path, rows, headers=None):
    p = _expand(path)
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = _csv.writer(f)
        if headers:
            w.writerow(headers)
        for r in (rows or []):
            w.writerow(r)
    return f"[ok] CSV 已保存：{p}"


@tool("create_markdown",
      "生成 Markdown 文件。把 structured 内容转成 .md。",
      {"path": {"type": "string"},
       "content": {"type": "string"}},
      ["path", "content"])
def _create_md(path, content):
    p = _expand(path)
    with open(p, "w", encoding="utf-8") as f:
        f.write(content or "")
    return f"[ok] Markdown 已保存：{p}"


# ═══════════════════════════════════════════
# 依赖检查
# ═══════════════════════════════════════════
@tool("office_deps",
      "检查 Office 生成依赖（python-docx/openpyxl/python-pptx）"
      "装没装。生成失败时先调它。",
      {}, [])
def _office_deps():
    libs = _check_libs()
    out = ["Office 生成依赖："]
    missing = []
    for k, ok in libs.items():
        out.append(f"  [{'ok' if ok else '!!'}] {k}")
        if not ok:
            missing.append(k)
    if missing:
        out.append("")
        out.append("装缺失：")
        out.append("  pip install " + " ".join(missing))
        if any("docx" in m or "pptx" in m for m in missing):
            out.append("如果 lxml 编译失败，先跑：")
            out.append("  pkg install -y libxml2 libxslt")
    else:
        out.append("")
        out.append("全部就绪")
    return "\n".join(out)
