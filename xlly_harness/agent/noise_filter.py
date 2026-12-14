"""冗余日志过滤（0.28 新增）。

为什么要单独一个模块
--------------------
上下文压缩（agent/compact.py）在把早期历史交给模型摘要之前，先经过这里清洗。
原始文本里大量内容是「过程噪音」而不是「信息」：

  * 进度条与百分比行（`45%|=====     |`、`[ 62%]`）
  * 纯分隔线（`----------`、`========`）
  * ANSI 转义序列（颜色/光标控制），对模型是纯字节垃圾
  * 连续重复行（同一个警告刷 200 遍；解压/下载日志尤其常见）

这些行既占 token，又会把摘要模型带偏（摘要容易去复述进度，而不是复述结论）。
洗掉它们，摘要才能聚焦「做了什么、结论是什么、失败在哪」。

安全边界（刻意保守）
--------------------
只丢弃**明确**是噪音的行，绝不删报错行、堆栈帧、文件路径或命令输出正文：
误删一条错误信息，代价远大于多留几行进度条。所以：
  * traceback 的 `File "...", line N` 帧**保留**（只做去重）
  * 空行不直接删，而是折叠连续空行
  * 单次出现的行一律保留
"""
from __future__ import annotations

import re

#: ANSI 转义（颜色、光标移动、清屏）
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

#: 明确属于"过程噪音"的行
_NOISE_RES = [
    re.compile(r"^\s*\d{1,3}\s*%\s*[|\-=#>\s.]*$"),          # 45% |====
    re.compile(r"^\s*\[\s*\d{1,3}\s*%\]\s*$"),               # [ 62%]
    re.compile(r"^\s*[=\-#*_.]{12,}\s*$"),                   # 分隔线
    re.compile(r"^\s*\.{3,}\s*$"),                           # ...
    re.compile(r"^\s*[\u2800-\u28ff\s]{6,}$"),               # 盲文点阵进度条
    re.compile(r"^\s*(?:\d+[KMG]?B?\s*/\s*\d+[KMG]?B?\s*"
               r"\[\d+:\d+[<>:]?\d*\])\s*$"),                # curl 进度
    re.compile(r"^\s*(?:Downloading|Installing|Collecting|Building wheel|"
               r"Requirement already satisfied|Looking in indexes)\b.*$",
               re.IGNORECASE),
    re.compile(r"^\s*npm\s+(?:WARN|warn)\s+using\b.*$"),
    re.compile(r"^\s*(?:DEBUG|TRACE)\b.*$"),
]

#: 同一行最多保留几次（超过就折叠成一行计数）
_MAX_REPEAT = 4


def strip_ansi(text: str) -> str:
    """去掉 ANSI 转义序列。"""
    try:
        return _ANSI_RE.sub("", str(text or ""))
    except Exception:                                       # noqa: BLE001
        return str(text or "")


def is_noise_line(line: str) -> bool:
    """判断单行是否是明确的过程噪音。"""
    s = line or ""
    if not s.strip():
        return False                                        # 空行交给折叠逻辑
    for rx in _NOISE_RES:
        try:
            if rx.match(s):
                return True
        except Exception:                                   # noqa: BLE001
            continue
    return False


def filter_text(text, max_lines=None):
    """清洗一段文本。返回 (清洗后的文本, 丢弃的行数)。

    - 去 ANSI
    - 丢明确噪音行
    - 连续完全相同的行折叠成 `... (x N)`
    - max_lines 非空时只保留前 max_lines 行（尾部截断并标注）
    """
    raw = strip_ansi(text)
    if not raw:
        return "", 0

    out = []
    dropped = 0
    prev = None
    repeat = 0

    for line in raw.splitlines():
        if is_noise_line(line):
            dropped += 1
            continue
        if line == prev:
            repeat += 1
            if repeat >= _MAX_REPEAT:
                # 折叠：把上一行替换成带计数的版本
                dropped += 1
                if out:
                    out[-1] = f"{line}   … (重复 {repeat + 1} 次)"
                continue
        else:
            repeat = 0
        out.append(line)
        prev = line

    if max_lines and len(out) > max_lines:
        dropped += len(out) - max_lines
        out = out[:max_lines] + [f"…（已省略 {dropped} 行）"]

    return "\n".join(out), dropped


def filter_lines(lines, max_lines=None):
    """列表版封装，方便 _summarize_tools 这种已经是行列表的调用方。

    ⚠️ [2026-10-13 审计] **全仓无调用者**（`filter_text` 才是被用的那个）。
    保留是因为它写对了行列表的往返（join → filter → splitlines），
    将来 `_summarize_tools` 若真按行过滤可直接用；**接上之前别以为它在生效**。
    """
    text, dropped = filter_text("\n".join(lines or []), max_lines=max_lines)
    return (text.splitlines() if text else []), dropped
