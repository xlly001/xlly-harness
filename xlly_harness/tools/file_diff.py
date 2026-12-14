# -*- coding: utf-8 -*-
"""写前 diff 预览（只读，不改盘）。

为什么单独开一个工具，而不是把 diff 拼进 write_file 的结果里：
写保护的价值全在「写之前」——落盘之后再给 diff，木已成舟。
单独一个只读工具，模型可以在动手前先审一遍自己的补丁；用户点确认时看到的
也是同一份 diff（files.py 复用本模块的 unified()），两边口径一致。

[2026-11-07 工具增强] 编码：
  · 此前固定按 UTF-8 + errors="replace" 读盘 —— GBK 文件会被读成满屏 U+FFFD，
    BOM 会变成首行的一个隐形字符，两者都会让 diff 显示「整个文件都变了」；
  · 现在先探测编码再解码，并在预览头里注明（GB18030 / BOM）；
  · 二进制（含 NUL）直接拒绝，不再把字节噪声当文本 diff 出来。
"""
import os

from .read_lines import decode_text_bytes
from .registry import tool
from .shell import abs_path


def unified(path, old, new, context=3):
    """生成 unified diff 文本；两侧相同则返回 ""（空串 = 无差异）。

    `lineterm=""` 是必须的：difflib 默认 lineterm="\\n"，会在每个 hunk 行
    末尾再补一个换行，而调用方 join 时又加一个 —— 输出会凭空多出一倍空行。
    这是本项目里已经踩过的坑，别再改回去。

    fromfile/tofile 用 a/ 与 b/ 前缀（git 习惯），方便直接复制去 `git apply`
    或者 patch。

    [2026-11-07] 去掉了原来的 `except: return ""`：把异常吞成「无差异」等于
    告诉调用方「文件没变」，这是最危险的一种假成功。现在输入非法就带原因抛。
    """
    import difflib
    a = str(old if old is not None else "").splitlines()
    b = str(new if new is not None else "").splitlines()
    try:
        n = max(0, int(context))
    except (TypeError, ValueError):
        raise ValueError("context 必须是整数，收到 %r" % (context,))
    lines = difflib.unified_diff(a, b, fromfile="a/" + str(path),
                                 tofile="b/" + str(path), lineterm="", n=n)
    return "\n".join(lines)


def _read_old(p):
    """读盘上旧内容，返回 (text, notes) 或抛 ValueError（二进制/不可读）。"""
    with open(p, "rb") as f:
        data = f.read()
    text, meta = decode_text_bytes(data, p)
    if text is None:
        raise ValueError("二进制文件不支持文本 diff（%d 字节，含 NUL）"
                         % len(data))
    return text, list(meta["notes"])


@tool("preview_diff", "对比文件当前内容与拟写入内容，只读不改盘",
      {"path": {"type": "string", "description": "要对比的文件路径"},
       "new_text": {"type": "string", "description": "打算写进去的新内容"},
       "old_text": {"type": "string",
                    "description": "可选：自己给出旧内容，不传则读盘上当前内容"}},
      ["path"])
def preview_diff(path, new_text="", old_text=""):
    """给 write_file / edit_file 打个前站：先看 diff，再决定要不要落盘。

    old_text 为空就读盘上当前内容；文件不存在时按「新建」处理（全新增行）。
    返回 unified diff 文本；没有任何差异时返回「(无差异)」。
    """
    try:
        p = abs_path(path)
        label = str(path)
        notes = []
        if old_text:
            old = str(old_text)
            notes.append("旧内容由调用方给出")
        else:
            if os.path.isdir(p):
                return f"[错误] 这是目录，不是文件：{p}"
            if os.path.exists(p):
                old, enc_notes = _read_old(p)
                notes.extend(enc_notes)
            else:
                old = ""
                notes.append("文件尚不存在，按新建处理")
        d = unified(label, old, str(new_text))
        if not d:
            return "(无差异)"
        note = "".join("（%s）" % x for x in notes)
        return f"[diff] {p}{note}\n{d}"
    except ValueError as e:
        return "[错误] %s" % e
    except (OSError, UnicodeError) as e:
        return "[错误] %s: %s" % (type(e).__name__, e)
