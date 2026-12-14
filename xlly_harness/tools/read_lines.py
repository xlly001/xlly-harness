# -*- coding: utf-8 -*-
"""按行范围读取（2026-11-03 能力开发）：大文件/日志只读需要的那几行。

`read_symbol` 按符号读；这里处理**没有符号的文件**（日志、数据、长文档）：

  · start/end 1-based 闭区间；只给 start 则读 max_lines 行；
  · tail=N 读末尾 N 行（日志场景，优先于 start/end）；
  · 二进制文件（含 NUL）拒绝并说明；长行截断（默认 500 字符/行）；
  · 总输出 8KB、行数 1000 上限，超限如实标注；坏参数/目录/不存在可读报错。

[2026-11-07 工具增强] 编码与规模：
  · 不再假定 UTF-8：BOM / GB18030(GBK) / UTF-16/32 先探测再解码，非 UTF-8
    时在输出里**明说**用了哪种编码（此前 silently 用 U+FFFD 替换，用户看不出乱码原因）；
  · 改为流式读取（1MB 分块 + 单行 500 字符封顶），500MB 文件/超长单行不再把
    整个文件读进内存；读法与输出行号语义保持不变。

本模块同时提供全项目复用的编码探测/解码/回编码函数（data_tools、file_diff、
apply_patch 共用），避免四个文件各写一套、口径漂移。
只读、纯标准库。
"""
from __future__ import annotations

import codecs
import collections
import os

from .registry import tool

MAX_OUTPUT = 8000
MAX_LINE_CHARS = 500
DEFAULT_MAX_LINES = 400
BINARY_SNIFF = 8192
SNIFF_BYTES = 262144
CHUNK = 1 << 20

_BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32-le", "UTF-32LE"),
    (codecs.BOM_UTF32_BE, "utf-32-be", "UTF-32BE"),
    (codecs.BOM_UTF8, "utf-8-sig", "UTF-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le", "UTF-16LE"),
    (codecs.BOM_UTF16_BE, "utf-16-be", "UTF-16BE"),
)


# ── 编码探测（跨工具复用） ────────────────────────────
def _strict_ok(codec, data):
    """增量解码器严格试解（final=False 容忍样本末尾被截断的多字节字符）。"""
    try:
        codecs.getincrementaldecoder(codec)("strict").decode(data, final=False)
        return True
    except UnicodeDecodeError:
        # 允许失败：编码探测就是"试错"，失败代表换下一个候选
        return False


def sniff_codec(sample):
    """判定字节流编码，返回 (codec, bom_len, label, note)。

    codec == "binary" 表示疑似二进制（含 NUL 且不带 UTF-16/32 BOM）。
    note 是必须向用户交代的编码事实；一切正常时为空串。
    """
    for bom, enc, label in _BOMS:
        if sample.startswith(bom):
            return enc, len(bom), label, "文件带 %s BOM，已去除" % label
    if b"\x00" in sample:
        return "binary", 0, "二进制", ""
    if _strict_ok("utf-8", sample):
        return "utf-8", 0, "UTF-8", ""
    if _strict_ok("gb18030", sample):
        return "gb18030", 0, "GB18030", "非 UTF-8，已按 GB18030 解码，兼容 GBK/GB2312"
    return ("utf-8", 0, "UTF-8",
            "含非法 UTF-8 字节，已用 U+FFFD 替换，原字节不可还原")


def decode_text_bytes(data, path=""):
    """把整块字节解成文本，返回 (text, meta)。二进制返回 (None, meta)。

    meta: {"codec","bom","label","lossy","bad","notes"}；lossy=True 表示有字节
    无法还原（调用方**不得**据此回写文件，否则会丢数据）。
    """
    sample = data[:SNIFF_BYTES]
    codec, bom_len, label, note = sniff_codec(sample)
    meta = {"codec": codec, "bom": bom_len, "label": label,
            "lossy": False, "bad": 0, "notes": [note] if note else []}
    if codec == "binary":
        meta["notes"] = ["疑似二进制（含 NUL 字节），不是可读文本"]
        return None, meta
    try:
        if codec == "utf-8-sig":
            text = data.decode("utf-8-sig")
        elif codec in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            text = data[bom_len:].decode(codec)
        else:
            text = data.decode(codec)
        return text, meta
    except UnicodeDecodeError as e:
        meta["notes"] = ["%s 处解码失败：%s" % (e.start, e.reason)]
    # 样本判定为 utf-8、但整份文件里有 GBK 字节时，先整份重试 GB18030
    if codec == "utf-8" and _strict_ok("gb18030", data):
        meta.update({"codec": "gb18030", "label": "GB18030",
                     "notes": ["非 UTF-8，已按 GB18030 解码，兼容 GBK/GB2312"]})
        return data.decode("gb18030"), meta
    text = data.decode("utf-8", errors="replace")
    meta.update({"codec": "utf-8", "lossy": True,
                 "bad": text.count("\ufffd")})
    meta["notes"] = ["含 %d 个非法 UTF-8 字节，已用 U+FFFD 替换，"
                     "原字节不可还原；疑似 GBK/混合编码或二进制"
                     % meta["bad"]]
    return text, meta


def encode_text_bytes(text, meta):
    """按原始编码回写字节；lossy 文件拒绝回写（抛 ValueError，带原因）。"""
    codec = meta.get("codec") or "utf-8"
    if meta.get("lossy"):
        raise ValueError("原文件含无法解码的字节（%d 处），回写会丢数据，已拒绝"
                         % int(meta.get("bad") or 0))
    if codec == "utf-8-sig":
        return codecs.BOM_UTF8 + text.encode("utf-8")
    if codec == "gb18030":
        return text.encode("gb18030")
    if codec == "utf-16-le":
        return codecs.BOM_UTF16_LE + text.encode("utf-16-le")
    if codec == "utf-16-be":
        return codecs.BOM_UTF16_BE + text.encode("utf-16-be")
    if codec == "utf-32-le":
        return codecs.BOM_UTF32_LE + text.encode("utf-32-le")
    if codec == "utf-32-be":
        return codecs.BOM_UTF32_BE + text.encode("utf-32-be")
    return text.encode("utf-8")


# ── 流式按行迭代 ─────────────────────────────────────
def _iter_stream_lines(fh, codec, bom_len, stats):
    """按行产出 (text, truncated)；内存与文件大小、单行长度都无关。

    stats["bad"] 累计解码替换数（仅 errors="replace" 时可能 >0）。
    """
    fh.seek(bom_len)
    dec = codecs.getincrementaldecoder(codec)("replace")
    buf = ""
    truncated = False
    held_cr = False
    while True:
        raw = fh.read(CHUNK)
        text = dec.decode(raw, final=not raw)
        stats["bad"] += text.count("\ufffd")
        if held_cr:
            text = "\r" + text
            held_cr = False
        if raw and text.endswith("\r"):
            text = text[:-1]
            held_cr = True
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        buf += text
        # 用 split 一次性切分（C 层），避免逐行 buf[idx+1:] 复制造成 O(n²)
        parts = buf.split("\n")
        buf = parts.pop()
        for line in parts:
            yield line, truncated
            truncated = False
        if len(buf) > MAX_LINE_CHARS:
            buf = buf[:MAX_LINE_CHARS]
            truncated = True
        if not raw:
            break
    if held_cr:
        buf += "\r"
    if buf:
        yield buf.replace("\r", ""), truncated


def _open_probe(full):
    """探测文件编码；返回 (codec, bom_len, note) 或 (None, 0, 错误串)。"""
    try:
        with open(full, "rb") as f:
            sample = f.read(SNIFF_BYTES)
    except OSError as e:
        return None, 0, "[错误] 读取失败：%s" % e
    codec, bom_len, _label, note = sniff_codec(sample)
    if codec == "binary":
        return None, 0, ("[错误] 二进制文件不支持按行读取：%s（%d 字节，含 NUL）"
                         % (full, os.path.getsize(full)))
    return codec, bom_len, note


def _iter_file_lines(full, codec, bom_len):
    """构造行迭代器；返回 (lines, stats, err)。

    句柄必须在迭代器内部用 ``with`` 管住：曾经把 fh 返回给调用方再 close，
    静态守卫（fd_leak_guard_test）会判定为「赋值型 open 未在同函数关闭」，
    而且调用方一旦提前 return 就真的泄漏。改成生成器内 with 后两条都消失。
    """
    stats = {"bad": 0}

    def _gen():
        with open(full, "rb") as fh:
            for item in _iter_stream_lines(fh, codec, bom_len, stats):
                yield item

    return _gen(), stats, ""


def _range_bounds(start, end, max_lines):
    if end <= 0:
        end = (start if start > 0 else 1) + max_lines - 1
    if start <= 0:
        start = 1
    if end < start:
        start, end = end, start
    return start, min(end, start + max_lines - 1)


def _collect(lines, start, end, tail, max_lines):
    """遍历流式行，返回 (total, shown)。

    tail>0 时只保留**最后 min(tail, max_lines) 行**：输出窗口受 max_lines
    约束，环缓冲也按同一上限分配（tail=10**9 不会把整份文件攒进内存）。
    """
    total = 0
    shown = []
    ring = collections.deque(maxlen=(min(tail, max_lines) if tail else 1))
    for text, cut in lines:
        total += 1
        if tail:
            ring.append((total, text, cut))
        elif start <= total <= end:
            shown.append((total, text, cut))
    if tail:
        shown = list(ring)
    return total, shown


def _encoding_note(codec, sniff_note, bad):
    """把编码事实拼成一句人话；一切正常返回空串（成功路径输出不变）。"""
    parts = []
    if sniff_note and "非法" in sniff_note:
        parts.append(sniff_note.replace(
            "原字节不可还原", "%d 处，原字节不可还原" % bad))
    else:
        if sniff_note:
            parts.append(sniff_note)
        elif codec != "utf-8":
            parts.append("非 UTF-8，已按 %s 解码" % codec.upper())
        if bad:
            parts.append("含 %d 个非法字节，已用 U+FFFD 替换"
                         "；疑似 GBK/混合编码或二进制" % bad)
    return "；".join(parts)


def _render(full, total, shown, start, end, tail_note, note):
    out = ["[行读取] %s（共 %d 行；显示 %d-%d%s）"
           % (os.path.basename(full), total, start, end, tail_note)]
    if note:
        out.append("编码：%s" % note)
    for i, text, cut in shown:
        t = text
        if cut or len(t) > MAX_LINE_CHARS:
            t = t[:MAX_LINE_CHARS] + "…（行已截断）"
        out.append("%5d| %s" % (i, t))
    text = "\n".join(out)
    if len(text) > MAX_OUTPUT:
        text = text[:MAX_OUTPUT - 20] + "\n…（输出已截断）"
    return text


def read_lines(path="", start=0, end=0, tail=0, max_lines=DEFAULT_MAX_LINES):
    """按行读取文件；返回人读文本。"""
    p = str(path or "").strip()
    if not p:
        return "[错误] 需要 path（文件路径）"
    full = os.path.abspath(p)
    if os.path.isdir(full):
        return "[错误] 这是目录：%s（用 list_dir/glob）" % full
    if not os.path.isfile(full):
        return "[错误] 文件不存在：%s" % full
    try:
        max_lines = max(1, min(int(max_lines or DEFAULT_MAX_LINES), 1000))
        start = max(0, int(start or 0))
        end = max(0, int(end or 0))
        tail = max(0, int(tail or 0))
    except (TypeError, ValueError):
        return "[错误] start/end/tail/max_lines 必须是整数"
    codec, bom_len, note = _open_probe(full)
    if codec is None:
        return note
    if not tail:
        start, end = _range_bounds(start, end, max_lines)
    lines, stats, err = _iter_file_lines(full, codec, bom_len)
    if err:
        return err
    try:
        total, shown = _collect(lines, start, end, tail, max_lines)
    except OSError as e:
        return "[错误] 读取失败：%s" % e
    if total == 0:
        return "[行读取] %s（文件为空）" % full
    tail_note = ""
    if tail:
        n = len(shown)
        start = max(1, total - n + 1)
        end = total
        if tail > n and n == max_lines:
            tail_note = ("，末尾 %d 行中的最后 %d 行（受 max_lines=%d 限制）"
                         % (tail, n, max_lines))
        else:
            tail_note = "，末尾 %d 行" % n
    if start > total:
        return "[错误] start=%d 超出范围：文件共 %d 行" % (start, total)
    end = min(end, total)
    note = _encoding_note(codec, note, stats["bad"])
    return _render(full, total, shown, start, end, tail_note, note)


@tool("read_lines",
      "按行范围读取文件（带行号）：start/end 1-based 闭区间；只给 start 读 max_lines 行；"
      "tail=N 读末尾 N 行（日志场景）。二进制文件拒绝、长行截断、总输出 8KB 上限并"
      "如实标注；非 UTF-8（GBK/BOM/UTF-16）会探测解码并注明编码。"
      "用 read_symbol/read_file 看代码更合适。",
      {"path": {"type": "string"},
       "start": {"type": "integer"},
       "end": {"type": "integer"},
       "tail": {"type": "integer"},
       "max_lines": {"type": "integer"}},
      ["path"])
def _read_lines_tool(path="", start=0, end=0, tail=0,
                     max_lines=DEFAULT_MAX_LINES):
    try:
        return read_lines(path, start=start, end=end, tail=tail,
                          max_lines=max_lines)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 按行读取失败：%s: %s" % (type(e).__name__, e)
