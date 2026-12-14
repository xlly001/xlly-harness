# -*- coding: utf-8 -*-
"""编码与换行探测（2026-11-07 工具扩展）。

与既有工具的边界
----------------
`encoding_tool` 的 detect 只回答「像是什么编码」。本工具补的是同一现场里的另外三件事：
BOM、CRLF / LF / CR 及混合情况、控制字符与二进制嫌疑，并给出「判定依据」。
只探测、不转换；转换仍用 `encoding_tool`。纯标准库、只读。
"""
from __future__ import annotations

import os

from .registry import tool

DEFAULT_SAMPLE_KB = 256
MAX_SAMPLE_KB = 4096

_BOMS = (
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)
_CANDIDATES = ("utf-8", "gb18030", "big5")


def _as_int(value, default, lo, hi):
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(num, hi))


def _bom(raw):
    for prefix, name in _BOMS:
        if raw.startswith(prefix):
            return name
    return ""


def _valid(raw, encoding):
    try:
        raw.decode(encoding)
        return True, ""
    except (UnicodeDecodeError, LookupError) as exc:
        return False, str(exc)


def _utf16_guess(raw):
    """无 BOM 时按 NUL 的分布猜 UTF-16；返回 '' 表示不像。"""
    if len(raw) < 8:
        return ""
    pairs = len(raw) // 2
    even_nul = raw[0:2 * pairs:2].count(b"\x00")
    odd_nul = raw[1:2 * pairs:2].count(b"\x00")
    if odd_nul > pairs * 0.8 and even_nul < pairs * 0.2:
        return "utf-16-le"
    if even_nul > pairs * 0.8 and odd_nul < pairs * 0.2:
        return "utf-16-be"
    return ""


def _newlines(raw, encoding=""):
    """统计 CRLF / LF / CR。UTF-16/32 必须先解码，否则字节之间夹着 NUL。"""
    if encoding.startswith(("utf-16", "utf-32")):
        try:
            raw = raw.decode(encoding, errors="ignore").encode("utf-8")
        except LookupError:
            pass
    crlf = raw.count(b"\r\n")
    lf = raw.count(b"\n") - crlf
    cr = raw.count(b"\r") - crlf
    active = [name for name, num in (("CRLF", crlf), ("LF", lf), ("CR", cr))
              if num]
    if not active:
        style = "无换行（单行或空文件）"
    elif len(active) == 1:
        style = active[0]
    else:
        style = "混合"
    return style, crlf, lf, cr


def _tail_state(path, encoding=""):
    """返回文件末尾是否有换行：'CRLF' / 'LF' / 'CR' / '无'。"""
    try:
        size = os.path.getsize(path)
        if size <= 0:
            return "无（空文件）"
        with open(path, "rb") as handle:
            handle.seek(max(0, size - 8))
            tail = handle.read()
    except OSError:
        return "读取失败"
    if encoding.startswith(("utf-16", "utf-32")):
        try:
            text = tail.decode(encoding, errors="ignore")
        except LookupError:
            text = ""
        if not text:
            return "无（空文件）"
        if text.endswith("\r\n"):
            return "CRLF"
        if text.endswith("\n"):
            return "LF"
        if text.endswith("\r"):
            return "CR"
        return "无（最后一行没有换行符）"
    if tail.endswith(b"\r\n"):
        return "CRLF"
    if tail.endswith(b"\n"):
        return "LF"
    if tail.endswith(b"\r"):
        return "CR"
    return "无（最后一行没有换行符）"


def _verdict(raw, bom, utf16_hint, valid_map):
    if bom:
        return bom, "BOM 字节前缀是硬证据"
    if valid_map.get("utf-8"):
        return "utf-8", "整段样本可按 UTF-8 严格解码"
    if utf16_hint:
        return utf16_hint, "无 BOM，但 NUL 分布在固定字节位（疑似 UTF-16）"
    if valid_map.get("gb18030"):
        return "gb18030（兼容 GBK/GB2312）", "UTF-8 解不开，GB18030 可严格解码"
    if valid_map.get("big5"):
        return "big5", "UTF-8 / GB18030 都解不开，Big5 可严格解码"
    return "未知", "常见候选编码都无法严格解码"


@tool("text_probe",
      "文本文件编码与换行探测：报告 BOM、UTF-8/GB18030/Big5 可解码性、"
      "CRLF/LF/CR 数量与混合情况、末尾是否有换行、控制字符与二进制嫌疑。"
      "只探测不转换，并给出判定依据；结果基于 sample_kb 指定的样本。",
      {"path": {"type": "string"},
       "sample_kb": {"type": "integer"}},
      ["path"])
def _text_probe(path="", sample_kb=DEFAULT_SAMPLE_KB):
    try:
        full = os.path.abspath(os.path.expanduser(str(path or "").strip()))
        if not os.path.isfile(full):
            return "[错误] 文件不存在：%s\n  先确认路径" % full
        size = os.path.getsize(full)
        want = _as_int(sample_kb, DEFAULT_SAMPLE_KB, 4, MAX_SAMPLE_KB) * 1024
        with open(full, "rb") as handle:
            raw = handle.read(want)
        if not raw:
            return "[编码探测] %s\n  空文件（0 字节），没有可判断的内容" % full
        bom = _bom(raw)
        utf16_hint = "" if bom else _utf16_guess(raw)
        valid_map = {name: _valid(raw, name)[0] for name in _CANDIDATES}
        encoding, reason = _verdict(raw, bom, utf16_hint, valid_map)
        style, crlf, lf, cr = _newlines(raw, encoding)
        tail = _tail_state(full, encoding)
        nul = raw.count(b"\x00")
        control = 0
        if not (bom or utf16_hint):
            control = sum(1 for byte in raw
                          if byte < 0x20 and byte not in (0x09, 0x0A, 0x0D))
        lines = ["[编码探测] %s" % full,
                 "大小：%d 字节；取样：%d 字节%s"
                 % (size, len(raw),
                    "（小于全文件，结论仅覆盖样本）" if len(raw) < size else "（覆盖全文件）"),
                 "编码判定：%s" % encoding,
                 "判定依据：%s" % reason,
                 "BOM：%s" % (bom if bom else "无"),
                 "换行：%s（CRLF=%d, LF=%d, CR=%d）" % (style, crlf, lf, cr),
                 "文件末尾：%s" % tail,
                 "可解码性：UTF-8=%s，GB18030=%s，Big5=%s"
                 % tuple("是" if valid_map[name] else "否"
                         for name in _CANDIDATES)]
        if control:
            lines.append("控制字符：%d 个（不含 TAB/CR/LF，可能是颜色码或二进制片段）" % control)
        warnings = []
        if "混合" in style:
            warnings.append("换行是混合的：统一前先确认目标风格；"
                            "用正则匹配行尾时可写 \\r?$ 兼顾 CRLF。")
        if bom == "utf-8-sig":
            warnings.append("带 UTF-8 BOM：按普通 utf-8 读取时首行可能多出 \\ufeff，"
                            "需要时用 utf-8-sig。")
        elif bom:
            warnings.append("带 %s BOM：必须显式用 %s 读取，否则会得到乱码。"
                            % (bom, bom))
        if nul and not (bom or utf16_hint):
            warnings.append("样本里有 NUL 字节：更像二进制文件，不要按文本批量改。")
        if utf16_hint:
            warnings.append("疑似无 BOM 的 UTF-16：按 UTF-8 读取会得到乱码，"
                            "请显式指定编码。")
        if tail.startswith("无"):
            warnings.append("最后一行没有换行符：某些 diff / 工具会把它和下一行粘在一起。")
        if warnings:
            lines.append("")
            lines.append("提示：")
            for warning in warnings:
                lines.append("  - " + warning)
        return "\n".join(lines)
    except OSError as exc:
        return "[错误] 读取失败：%s" % exc
    except Exception as exc:                                   # noqa: BLE001
        return "[错误] 编码探测失败：%s: %s" % (type(exc).__name__, exc)
