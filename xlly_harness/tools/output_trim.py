# -*- coding: utf-8 -*-
"""工具输出的分级裁剪、可读摘要与按句柄回读（R136.77）。

定位
----
`agent/turn_budget.py` 是**防火墙**：单轮工具输出超过 4 MiB 就截断并落盘。
本模块是**省着用**：在防火墙之后，按工具类型与内容形态决定「保留什么」，
把中间大段折叠成可读摘要，并保证被折叠的原文能按句柄逐字节取回。

边界（刻意划清）
----------------
* 不改 `turn_budget.py` 的任何预算口径；接入点见
  `agent/context_budget.py` 的显式函数入口（`compress_tool_result`）。
* 不注册工具、不向 stdout 打印、不判断平台；纯标准库，四端可跑。
* 句柄失效（文件被删 / 被改写）必须显式抛错，**绝不返回空串冒充成功**。

分级策略（内容形态优先，工具名只做兜底）
----------------------------------------
| 形态 | 保留 | 折叠 |
|---|---|---|
| log | 错误行、Traceback、文件路径、行号、命令、退出码 | 重复行、进度噪音、普通行 |
| diff | `diff --git` / `index` / `---` / `+++` / `@@` 结构锚点 | 中间正文 |
| json | 单行可解析 → 结构化摘要（本身仍是**合法 JSON**） | 原文字节 |
| table | 表头 + 首尾行 + 含错误的行 | 中间数据行 |
| code | 首尾 + `def/class/import` 锚点 + 错误行 | 中间正文 |
| binary | 大小、类型估计、sha256、hex 头部 | 不做文本裁剪 |
| text | 首尾 + 关键行 | 中间正文 |

关键不变量
----------
1. **关键线索不丢**：错误行、文件路径、行号、命令、退出码只要出现过，
   裁剪后仍在正文里（测试用 5000 行日志埋 1 行 Traceback + 1 个路径钉住）。
2. **超长单行不切坏**：可解析 JSON 输出**合法 JSON 摘要**；非 JSON 长行
   按字符边界首尾截断并显式标注「未做结构解析」，不冒充完整原文。
3. **回读逐字节一致**：句柄文件存的就是输入文本的 UTF-8 字节；读取时
   用句柄里的 sha256 前缀校验，文件缺失抛 `HandleMissing`，内容被改写抛
   `HandleCorrupt`。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass
from collections import Counter

from .. import config
from ..quiet import note as _qnote
from ..utils.io import save_text

__all__ = [
    "DEFAULT_TRIM_BYTES", "ENV_TRIM_BYTES",
    "TrimError", "HandleMissing", "HandleCorrupt",
    "TrimPolicy", "TrimResult",
    "estimate_tokens", "classify", "trim", "resolve_threshold",
    "save_handle", "read_handle", "handle_path",
]

#: 单次工具输出超过这个字节数才裁剪（配置：环境变量 > config > 默认）。
DEFAULT_TRIM_BYTES = 8192
ENV_TRIM_BYTES = "XLLY_TRIM_BYTES"

#: 句柄文件名：trim-<sha256 前 16 位>。句柄即校验前缀。
_HANDLE_RE = re.compile(r"^trim-[0-9a-f]{16}$")


class TrimError(Exception):
    """裁剪 / 句柄层的基础异常（调用方可按需捕获）。"""


class HandleMissing(TrimError):
    """句柄文件不存在 —— 原文无法恢复，必须显式报错。"""


class HandleCorrupt(TrimError):
    """句柄文件内容与句柄校验前缀不匹配（被改写/损坏）。"""


# ── 内容识别 ──────────────────────────────────────────────────
_DIFF_ANCHOR_RE = re.compile(
    r"^(?:diff --git |index [0-9a-f]+\.\.|new file mode |deleted file mode |"
    r"rename from |rename to |--- |\+\+\+ |@@ |Binary files )")

_CODE_ANCHOR_RE = re.compile(
    r"^\s*(?:async\s+)?(?:def|class|function|fn|func|public|private|protected|"
    r"import|from\s+\S+\s+import)\b")

_JSON_ANCHOR_RE = re.compile(r'"(?:error|exception|message|msg|code|status|detail|reason)"\s*:', re.I)

_PROGRESS_RE = re.compile(
    r"^\s*(?:\d{1,3}\s*%\s*[|\-=#>\s.]*|\[\s*\d{1,3}\s*%\]|"
    r"(?:Downloading|Installing|Collecting|Building wheel|Looking in indexes)\b.*|"
    r"\d+[KMG]?B?\s*/\s*\d+[KMG]?B\s*\[\d+:\d+)\s*$", re.I)
_SEPARATOR_RE = re.compile(r"^\s*[=\-#*_.~]{12,}\s*$")

_LOG_TOOLS = {
    "run_shell", "run_shell_bg", "safe_run", "sec_run", "secops", "shell",
    "win_sys", "win_net", "win_proc", "win_service", "win_event",
    "jobs_tail", "tail_log", "read_log", "termux",
}
_DIFF_TOOLS = {"git_diff", "git_show", "file_diff", "review_change", "diff"}
_CODE_TOOLS = {
    "read_file", "read_lines", "read_symbol", "find_symbol", "code_symbols",
    "apply_patch", "file_read", "_file_reads",
}
_TABLE_TOOLS = {
    "data_query", "csv_read", "xlsx_read", "excel_read", "datax",
    "sql_query", "table_view",
}
_JSON_TOOLS = {"http_request", "web_fetch", "api_call", "json_query"}

#: 关键线索特征。命中即视为「agent 下一步判断的依据」，跨区保留。
_FACT_PATTERNS = (
    ("traceback", re.compile(
        r"Traceback \(most recent call last\)|^During handling of the above|"
        r"^Caused by:", re.I)),
    ("error", re.compile(
        r"\b(?:ERROR|FATAL|CRITICAL|PANIC|FAILED|FAILURE|Exception|"
        r"Segmentation fault)\b|\[!!\]|错误|失败|异常", re.I)),
    ("file", re.compile(
        r'File "[^"]+"|(?:[A-Za-z]:[\\/]|(?:^|[\s"\'(\[])(?:[^\s"\'<>|:]+[\\/])+)'
        r'[^\s"\'<>|:]+\.[A-Za-z0-9]{1,8}\b')),
    ("line", re.compile(
        r"\bline \d+|第\s*\d+\s*行|"
        r"(?:[\w./\\-]+\.\w{1,8}):\d+(?::\d+)?\b")),
    ("command", re.compile(
        r"^\s*(?:\$|>|PS>|C:\\[^>]*>|Command:|命令[:：]|运行[:：])")),
    ("exit", re.compile(
        r"(?i)\bexit\s*(?:code|status)\s*[:=]?\s*-?\d+|returned non-zero exit status|"
        r"退出码|exit=\d+")),
)


def _bytes(value):
    """输入文本 → UTF-8 字节（非法代理字符按 replace 归一，保证可落盘）。"""
    return str(value).encode("utf-8", "replace")


def estimate_tokens(value):
    """估算 token 数（不是分词器，是稳定的对照口径）。

    口径：CJK / 全角字符按 1 token/字，其余按 4 字符/token。
    说明写在 REPORT.md：这是**估算**，只用于前后对照，不宣称等于模型计费。
    """
    s = value if isinstance(value, str) else str(value)
    cjk = sum(1 for ch in s if "\u2e80" <= ch <= "\u9fff"
              or "\uf900" <= ch <= "\ufaff" or "\uff00" <= ch <= "\uffef")
    other = len(s) - cjk
    return int(math.ceil(cjk + other / 4.0))


def _looks_binary(s):
    """二进制误读识别：NUL、替换字符、控制字符占比。"""
    if not s:
        return False
    if "\x00" in s:
        return True
    bad = 0
    for ch in s:
        if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\t\n\r"):
            bad += 1
    return bad >= 8 and bad / float(len(s)) > 0.02


def _json_parses(s):
    if len(s) > 2 * 1024 * 1024:
        return False
    try:
        json.loads(s)
        return True
    except Exception:                                            # noqa: BLE001
        return False


def _is_single_line(s):
    return len([ln for ln in s.splitlines() if ln.strip()]) <= 1


def _looks_json(s):
    t = s.lstrip()
    if not t or t[0] not in "{[": 
        return False
    if t.rstrip()[-1:] not in "}]":
        return False
    return ('":' in t or t.startswith("[{") or t.startswith('{"')
            or t.startswith("[\n") or t.startswith("{\n"))


def _delim_count(line, delim):
    return line.count(delim)


def _looks_table(lines):
    cand = [ln for ln in lines[:200] if ln.strip()]
    if len(cand) < 3:
        return False
    need = max(3, int(len(cand) * 0.8))
    for delim in ("|", "\t"):
        if sum(1 for ln in cand if _delim_count(ln, delim) >= 2) >= need:
            return True
    return False


def classify(text, tool_name=""):
    """判定内容形态：binary / diff / json / table / code / log / text。"""
    s = text if isinstance(text, str) else str(text)
    if _looks_binary(s):
        return "binary"
    base = str(tool_name or "").strip().lower().rsplit(".", 1)[-1]
    if _is_single_line(s):
        st = s.strip()
        if st[:1] in "{[" and _json_parses(st):
            return "json"
    if sum(1 for ln in s.split("\n")[:40] if _DIFF_ANCHOR_RE.match(ln)) >= 2:
        return "diff"
    if _looks_json(s):
        return "json"
    if _looks_table(s.split("\n")):
        return "table"
    if base in _DIFF_TOOLS:
        return "diff"
    if base in _TABLE_TOOLS:
        return "table"
    if base in _CODE_TOOLS:
        return "code"
    if base in _JSON_TOOLS:
        return "json"
    if base in _LOG_TOOLS or "log" in base or "shell" in base:
        return "log"
    return "text"


def _fact_tags(line):
    tags = set()
    for tag, rx in _FACT_PATTERNS:
        try:
            if rx.search(line):
                tags.add(tag)
        except Exception:                                        # noqa: BLE001
            continue
    return tags


def _count_facts(lines):
    out = Counter()
    for ln in lines:
        for tag in _fact_tags(ln):
            out[tag] += 1
    return out


def _is_noise(line):
    if not line.strip():
        return False
    return bool(_PROGRESS_RE.match(line) or _SEPARATOR_RE.match(line))


def _anchor_indices(mid, kind):
    """中间区里必须保留的结构锚点（diff 头 / 表头 / 代码定义 / JSON 错误键）。"""
    out = set()
    if kind == "diff":
        for j, ln in enumerate(mid):
            if _DIFF_ANCHOR_RE.match(ln):
                out.add(j)
                if len(out) >= 400:
                    break
    elif kind == "table":
        for j, ln in enumerate(mid):
            if _delim_count(ln, "|") >= 2 or _delim_count(ln, "\t") >= 2:
                out.add(j)
                break
    elif kind == "code":
        for j, ln in enumerate(mid):
            if _CODE_ANCHOR_RE.match(ln):
                out.add(j)
                if len(out) >= 80:
                    break
    elif kind == "json":
        for j, ln in enumerate(mid):
            if _JSON_ANCHOR_RE.search(ln):
                out.add(j)
                if len(out) >= 80:
                    break
    return out


# ── 句柄 ──────────────────────────────────────────────────────
def _require_handle(handle):
    if not _HANDLE_RE.match(str(handle or "")):
        raise TrimError("非法句柄：%r（应形如 trim-0123456789abcdef）"
                        % (handle,))
    return str(handle)


def _handle_dir(base_dir=None):
    if base_dir:
        return str(base_dir)
    return os.path.join(config.ROOT_DIR, "tool_out", "trim")


def handle_path(handle, base_dir=None):
    """句柄 → 本地文件路径；句柄格式非法直接抛 TrimError。"""
    h = _require_handle(handle)
    return os.path.join(_handle_dir(base_dir), h + ".txt")


def _handle_name(text):
    return "trim-" + hashlib.sha256(_bytes(text)).hexdigest()[:16]


def _ensure_handle(text, handle, base_dir=None):
    path = handle_path(handle, base_dir)
    if os.path.isfile(path):
        return handle
    ok, why = save_text(path, text)
    if not ok:
        raise TrimError("无法落盘回读句柄 %s：%s" % (handle, why))
    return handle


def save_handle(text, base_dir=None):
    """把原文按内容指纹落盘，返回句柄（同内容复用同一句柄）。"""
    s = text if isinstance(text, str) else str(text)
    return _ensure_handle(s, _handle_name(s), base_dir)


def read_handle(handle, base_dir=None):
    """按句柄取回原文；文件缺失抛 HandleMissing，内容不符抛 HandleCorrupt。"""
    path = handle_path(handle, base_dir)
    if not os.path.isfile(path):
        raise HandleMissing(_t(
            "context_trim.handle_missing",
            "回读句柄失效：{handle}（文件不存在：{path}）。原文无法恢复，"
            "请重新执行产生该输出的命令。", handle=handle, path=path))
    with open(path, "rb") as f:
        raw = f.read()
    if hashlib.sha256(raw).hexdigest()[:16] != str(handle)[5:]:
        raise HandleCorrupt(_t(
            "context_trim.handle_corrupt",
            "回读句柄校验失败：{handle}（内容 sha256 前缀不匹配，文件可能被改写）。",
            handle=handle))
    return raw.decode("utf-8", "replace")


# ── 文案 ──────────────────────────────────────────────────────
def _t(key, default, **kw):
    """取译文；i18n 缺条目时退回内置中文（key 另见 I18N-KEYS.md）。"""
    try:
        from ..i18n import t as _tt
        got = _tt(key, **kw)
        if got and str(got) != key:
            return str(got)
    except Exception:                                            # noqa: BLE001
        pass
    try:
        return default.format(**kw)
    except Exception:                                            # noqa: BLE001
        return default


# ── 策略与结果 ────────────────────────────────────────────────
@dataclass
class TrimPolicy:
    """裁剪参数。阈值默认 8 KiB；其余为各形态的保留量。"""
    threshold_bytes: int = DEFAULT_TRIM_BYTES
    head_lines: int = 40
    tail_lines: int = 60
    max_facts: int = 200
    keep_repeats: int = 4
    max_line_chars: int = 4000
    long_line_head_chars: int = 4000
    long_line_tail_chars: int = 1500
    json_preview_chars: int = 1200


@dataclass
class TrimResult:
    """一次裁剪的完整结果（含前后量化与句柄）。"""
    text: str
    kind: str
    trimmed: bool
    original_bytes: int
    kept_bytes: int
    original_tokens: int
    kept_tokens: int
    handle: str
    omitted_lines: int
    omitted_chars: int
    facts: dict
    dropped: dict

    @property
    def saved_bytes(self):
        return max(0, self.original_bytes - self.kept_bytes)

    @property
    def saved_ratio(self):
        if self.original_bytes <= 0:
            return 0.0
        return self.saved_bytes / float(self.original_bytes)

    def to_dict(self):
        return {
            "kind": self.kind, "trimmed": self.trimmed,
            "original_bytes": self.original_bytes,
            "kept_bytes": self.kept_bytes,
            "original_tokens": self.original_tokens,
            "kept_tokens": self.kept_tokens,
            "saved_ratio": round(self.saved_ratio, 4),
            "handle": self.handle,
            "omitted_lines": self.omitted_lines,
            "omitted_chars": self.omitted_chars,
            "facts": self.facts, "dropped": self.dropped,
        }


def resolve_threshold():
    """阈值解析：环境变量 > config 属性 > 内置默认；非法值退回默认。

    【口径（2026-11-15 L3 补）】
      · 计量单位：**字节**（UTF-8 编码后长度），内置默认 8192。
      · 与 `agent/turn_io.py::_for_history` 的**字符**口径不可换算：
        中文 1 字 ≈ 3 字节，2000 字符 ≈ 6000 字节 ≠ 8192 字节，
        所以「取两者较小值」这种做法是错的。
      · 现状：**未接线**。运行期没有调用方，唯一的 import 方
        `agent/context_budget.py` 本身也是孤儿
        （见 tests/orphan_modules_test.py 的 ORPHANS）。
      · 因此改这里的默认值**不会**改变用户可见的截断行为；
        要改行为请改 `config.HISTORY_TOOL_CHARS`（字符口径）。
    """
    raw = os.environ.get(ENV_TRIM_BYTES)
    if raw not in (None, ""):
        try:
            v = int(float(str(raw).strip()))
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
    try:
        v = getattr(config, "CONTEXT_TRIM_BYTES", None)
        if v is not None and int(v) > 0:
            return int(v)
    except (TypeError, ValueError):
        pass
    return DEFAULT_TRIM_BYTES


def _default_policy():
    return TrimPolicy(threshold_bytes=resolve_threshold())


# ── 主入口 ────────────────────────────────────────────────────
def trim(text, tool_name="", kind=None, policy=None):
    """按形态裁剪一段工具输出，返回 TrimResult（原文不动，结果另存）。"""
    pol = policy or _default_policy()
    s = text if isinstance(text, str) else str(text)
    kind = str(kind or classify(s, tool_name)).lower()
    raw_n = len(_bytes(s))
    tok0 = estimate_tokens(s)
    threshold = max(0, int(pol.threshold_bytes))
    if raw_n <= threshold:
        return TrimResult(s, kind, False, raw_n, raw_n, tok0, tok0,
                          "", 0, 0, {"original": {}, "kept": {}}, {})

    handle = _handle_name(s)
    omitted = 0
    if kind == "binary":
        out, facts, dropped = _trim_binary(s, pol, handle)
    elif _is_single_line(s):
        summary = _json_summary(s, pol, handle) if kind == "json" else None
        if summary is not None:
            out = summary
            facts = {"original": {"json": 1}, "kept": {"json": 1}}
            dropped = {"json_bytes": raw_n}
        else:
            out = _char_trim(s, pol, handle)
            facts = {"original": {}, "kept": {}}
            dropped = {"long_line": 1}
    else:
        out, omitted, facts, dropped = _trim_lines(s, kind, pol, handle)

    kept_n = len(_bytes(out))
    tok1 = estimate_tokens(out)
    if kept_n >= raw_n:
        return TrimResult(s, kind, False, raw_n, raw_n, tok0, tok0,
                          "", 0, 0, facts, dropped)
    try:
        _ensure_handle(s, handle)
    except TrimError as e:
        _qnote(e, "output_trim:handle")
    return TrimResult(out, kind, True, raw_n, kept_n, tok0, tok1, handle,
                      omitted, max(0, raw_n - kept_n), facts, dropped)


# ── 行级裁剪 ──────────────────────────────────────────────────
def _select_middle(mid, offset, kind, pol, selected, dropped):
    """挑出中间区必须保留的行；其余按类别计数（供摘要说明）。"""
    anchors = _anchor_indices(mid, kind)
    counts = Counter(ln.strip() for ln in mid if ln.strip())
    seen_rep = set()
    fact_count = 0
    for j, line in enumerate(mid):
        i = offset + j
        if _fact_tags(line):
            if fact_count < pol.max_facts:
                selected[i] = "fact"
                fact_count += 1
            else:
                dropped["fact_overflow"] += 1
            continue
        if j in anchors:
            selected[i] = "anchor"
            continue
        if _is_noise(line):
            dropped["noise"] += 1
            continue
        key = line.strip()
        if key and counts[key] >= pol.keep_repeats:
            if key not in seen_rep:
                selected[i] = "repeat"
                seen_rep.add(key)
            else:
                dropped["repeated"] += 1
            continue
        if key:
            dropped["plain"] += 1
        else:
            dropped["blank"] += 1


def _marker(omitted, dropped, handle, kept):
    if omitted <= 0:
        return "--- 中间保留 %d 行（原文顺序）---" % kept
    extra = ""
    if dropped.get("fact_overflow"):
        extra = "，另有 %d 行关键线索超出展示上限" % dropped["fact_overflow"]
    return _t(
        "context_trim.omitted_lines",
        "…（此处省略 {n} 行：重复 {repeated} / 进度噪音 {noise} / 空白 {blank} / "
        "普通 {plain}{extra}；完整原文句柄 {handle}，可用 read_handle 回读）…",
        n=omitted, repeated=dropped.get("repeated", 0),
        noise=dropped.get("noise", 0), blank=dropped.get("blank", 0),
        plain=dropped.get("plain", 0), extra=extra, handle=handle)


def _facts_line(kept):
    labels = (("traceback", "堆栈"), ("error", "错误"), ("file", "文件路径"),
              ("line", "行号"), ("command", "命令"), ("exit", "退出码"))
    parts = ["%s %d" % (label, kept[tag]) for tag, label in labels if kept.get(tag)]
    if not parts:
        return ""
    return _t("context_trim.facts_summary", "[关键线索] {items}",
              items=" / ".join(parts))


def _cap_line(line, pol):
    """单行过长时按字符边界折叠中间，保留行首（错误/路径前缀）与行尾。"""
    limit = max(200, int(pol.max_line_chars))
    if len(line) <= limit:
        return line
    tail_n = max(0, int(pol.long_line_tail_chars))
    head_n = max(0, limit - tail_n)
    cut = len(line) - head_n - tail_n
    return _t("context_trim.long_line_inline",
              "{head}…（本行超长，已折叠中间 {n} 字符）…{tail}",
              head=line[:head_n], n=cut, tail=line[-tail_n:] if tail_n else "")


def _trim_lines(s, kind, pol, handle):
    lines = s.split("\n")
    n = len(lines)
    head_n = min(max(0, int(pol.head_lines)), n)
    tail_n = min(max(0, int(pol.tail_lines)), max(0, n - head_n))
    mid_start, mid_end = head_n, n - tail_n
    mid = lines[mid_start:mid_end]
    facts_orig = _count_facts(lines)
    selected, dropped = {}, Counter()
    if mid:
        _select_middle(mid, mid_start, kind, pol, selected, dropped)

    emitted = []
    if mid:
        omitted = len(mid) - len(selected)
        if omitted > 0 or selected:
            emitted.append(_marker(omitted, dropped, handle, len(selected)))
        for i in sorted(selected):
            emitted.append(_cap_line(lines[i], pol))
    else:
        omitted = 0
    emitted.extend(_cap_line(ln, pol) for ln in lines[mid_end:])

    body = list(lines[:head_n])
    body.extend(emitted)

    facts_kept = _count_facts(body)
    head_line = _facts_line(facts_kept)
    if head_line:
        body.insert(0, head_line)
    return ("\n".join(body), omitted,
            {"original": dict(facts_orig), "kept": dict(facts_kept)},
            dict(dropped))


# ── 单行 / 二进制 / JSON 摘要 ─────────────────────────────────
def _fact_snippets(text, start, end, limit=20, radius=80):
    """从单行的「将被省略的中间区」抽取关键线索片段（错误/路径/行号/命令/退出码）。

    超长单行没有「行」可保，但不能因此把埋在中间的唯一线索一起丢掉：
    截断前先按正则抓取命中点，带上下文摘成片段前置展示。
    """
    out, seen = [], set()
    for _tag, rx in _FACT_PATTERNS:
        for m in rx.finditer(text):
            if m.start() < start or m.start() >= end:
                continue
            key = (m.start() // (radius * 2), _tag)
            if key in seen:
                continue
            seen.add(key)
            a = max(start, m.start() - radius)
            b = min(end, m.end() + radius)
            snippet = "…%s⟦%s⟧%s…" % (
                text[a:m.start()], m.group(0)[:160], text[m.end():b])
            out.append((m.start(), snippet))
            if len(out) >= limit:
                break
        if len(out) >= limit:
            break
    out.sort(key=lambda item: item[0])
    return [item[1] for item in out]


def _char_trim(s, pol, handle):
    tail_n = max(0, int(pol.long_line_tail_chars))
    head_n = max(0, int(pol.long_line_head_chars))
    if len(s) <= head_n + tail_n:
        return s
    cut = len(s) - head_n - tail_n
    marker = _t(
        "context_trim.long_line",
        "…（此处省略 {n} 字符：超长单行按字符边界截断，未做结构解析；"
        "完整原文句柄 {handle}）…", n=cut, handle=handle)
    snippets = _fact_snippets(s, head_n, len(s) - tail_n)
    parts = []
    if snippets:
        parts.append(_t("context_trim.fact_snippets",
                        "[关键线索片段] 省略区内保留 {n} 处：", n=len(snippets)))
        parts.extend(snippets)
    parts.append(marker)
    tail = s[-tail_n:] if tail_n else ""
    return s[:head_n] + "\n" + "\n".join(parts) + "\n" + tail


def _binary_hint(raw):
    head = raw[:8]
    if head.startswith(b"%PDF"):
        return "PDF"
    if head.startswith(b"\x89PNG"):
        return "PNG"
    if head.startswith(b"\x1f\x8b"):
        return "gzip"
    if head.startswith(b"PK"):
        return "zip/office"
    if head.startswith(b"\x7fELF"):
        return "ELF"
    if head.startswith(b"MZ"):
        return "PE/EXE"
    return "未知（疑似二进制）"


def _trim_binary(s, pol, handle):
    raw = _bytes(s)
    text = _t(
        "context_trim.binary",
        "[非文本输出] 约 {n} 字节；类型估计：{kind}；sha256={sha}；"
        "前 64 字节 hex={hex}；完整原文句柄 {handle}（read_handle 可回读）",
        n=len(raw), kind=_binary_hint(raw),
        sha=hashlib.sha256(raw).hexdigest(), hex=raw[:64].hex(),
        handle=handle)
    return text, {"original": {"binary": 1}, "kept": {}}, {"binary_bytes": len(raw)}


_JSON_FACT_KEY = re.compile(
    r"(?i)(error|exception|message|msg|code|status|detail|reason|fail)")


def _json_facts(obj, limit=20):
    """从 JSON 里收错误/状态类标量，给出可定位的 key path。"""
    out = []

    def walk(node, path, depth):
        if len(out) >= limit or depth > 6:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                p = "%s.%s" % (path, k) if path else str(k)
                if _JSON_FACT_KEY.search(str(k)) and not isinstance(v, (dict, list)):
                    out.append({"path": p, "value": str(v)[:200]})
                walk(v, p, depth + 1)
        elif isinstance(node, list):
            for idx, v in enumerate(node[:20]):
                walk(v, "%s[%d]" % (path, idx), depth + 1)

    try:
        walk(obj, "", 0)
    except Exception as e:                                       # noqa: BLE001
        _qnote(e, "output_trim:json_facts")
    return out


def _json_summary(s, pol, handle):
    """单行 JSON → **合法 JSON** 摘要；解析失败返回 None（交给字符截断）。"""
    try:
        obj = json.loads(s)
    except Exception:                                            # noqa: BLE001
        return None
    info = {
        "_trimmed": True,
        "_kind": "json",
        "_original_bytes": len(_bytes(s)),
        "_handle": handle,
        "_note": _t("context_trim.json_summary",
                    "原文已压缩为结构化摘要，完整原文见句柄"),
    }
    if isinstance(obj, dict):
        info["_type"] = "object"
        info["_size"] = len(obj)
        info["_keys"] = [str(k) for k in list(obj.keys())[:40]]
    elif isinstance(obj, list):
        info["_type"] = "array"
        info["_size"] = len(obj)
        if obj and isinstance(obj[0], dict):
            info["_item_keys"] = [str(k) for k in list(obj[0].keys())[:40]]
    else:
        info["_type"] = type(obj).__name__
        info["_value"] = (obj if isinstance(obj, (int, float, bool))
                          or obj is None else str(obj)[:400])
    facts = _json_facts(obj)
    if facts:
        info["_facts"] = facts
    info["_preview"] = s[:max(0, int(pol.json_preview_chars))]
    try:
        return json.dumps(info, ensure_ascii=False, indent=2)
    except Exception as e:                                       # noqa: BLE001
        _qnote(e, "output_trim:json_dump")
        return None
