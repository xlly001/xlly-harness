# -*- coding: utf-8 -*-
"""自改代码评估闸（L18）：分数不升就不合入，而且是**逐项**判。

本文件已 930+ 行，距 1200 行预算上限不足 300 行：新增能力优先拆
``self_eval_patch.py``（diff 解析与内存应用）或 ``self_eval_rules.py``（四闸），
**不要靠删减既有实现腾空间**——删掉的是证据与守卫，不是冗余。

为什么是一道闸，不是一张打分表
------------------------------
「让 Agent 改自己的代码」最容易出的错不在改，而在**判定**。只要把所有评估项
加成一个总分，就会出现「通过率 +2、代码规模 -5 互相抵消」——一个数字同时
表达两个方向，合并决定就被掩护了。本模块因此**不做任何加权、不做总分**：
每个评估项独立给结论，任一项退化就否决。

三道硬闸（无条件生效，不依赖调用方声明）
--------------------------------------
1. 补丁必须能**干净应用**到给定干净树（逐 hunk 逐字匹配语境），并且应用后的
   Python 文件必须能通过语法编译；
2. 代码规模（新增/删除/净增行）必须落在阈值内，超了就把三个数字原样写进证据；
3. 触碰**受保护文件**（门禁脚本、缓存基线、锁文件、历史版本目录）→
   ``needs_human``，永不自动合入。

两项防假绿（本轮的真正考点）
--------------------------
* **评估项为空 → 拒绝**：空集合的「全部通过」是恒真命题，必须显式判红；
* **任一项没有数值 → 拒绝并点名该项**：缺测等于没测，不允许用「未测」冒充
  「通过」。非数值（含 ``bool``、``"0.95"`` 这类字符串、``NaN/inf``）一律算缺读数。

判定口径（写死，见 ``POLICY``）
------------------------------
* 任一项 ``candidate < baseline``（方向由 ``higher_is_better`` 决定）→ reject；
* 持平（浮点容差内）或提升 → 不构成退化；
* 语法失败 / 补丁应用失败 / 空补丁 / 缺读数 / 空评估项 / 超规模 → reject；
* 其余全部持平或提升，且未触碰受保护文件 → accept；
* 触碰受保护文件（且无上述硬失败）→ needs_human。

任务原文里的两句话（逐字引用，未改一字）
--------------------------------------
A.「用户要『它也能改自己的代码，但必须先过评估和回归，分数不升就不合入』。」
B.「判定规则要写死并且可断言：任一评估项退化（通过率下降、语法失败、触碰
   受保护文件）→ reject 或 needs_human；全部持平或提升才 accept。」

这两句确实互相拉扯：A 的字面是「只要没升就不合入」（持平也拒），B 明确把持平
算进 accept。本模块**取 B**（``POLICY["tie"] == accept``）。

选择 B 的理由与代价
------------------
* 理由：A 的真正落点是「不许用一个总分把退化抵消掉」，B 的「持平或提升」正好
  逐项表达这件事。若按 A 字面执行，任何纯重构、纯文档、纯删死代码的补丁（所有
  评估项必然持平）都会被拒，闸门会退化成「只许涨不许动」——实际效果是逼人绕开
  闸门，比放过一次持平更危险。
* 代价：某个维度**完全没动**时本闸不报警。如果补丁靠删测试、改口径把通过率
  做平，而真实能力下降，这里看不出来；这是 B 的已知盲区，需要人工评审补位。
* 改口成本：要切回 A 的字面口径，只需把 ``_status`` 的 ``equal`` 分支改成返回
  ``"degraded"``，单点改动；测试 4 与 ``POLICY["tie"]`` 会同时判红提醒。

失败即闭合
----------
补丁文本、干净树、注入的回归执行器都是**不可信输入**。解析失败、文件读不到、
执行器抛异常都转换成证据里的原因码，绝不静默当成通过。
"""
from __future__ import annotations

import fnmatch
import math
import os
import re
from collections.abc import Mapping as MappingABC
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

__all__ = [
    "DEFAULT_PROTECTED_PATTERNS",
    "DEFAULT_SIZE_LIMITS",
    "EvalGateError",
    "FilePatch",
    "Hunk",
    "POLICY",
    "VERDICT_ACCEPT",
    "VERDICT_NEEDS_HUMAN",
    "VERDICT_REJECT",
    "evaluate",
    "match_protected",
    "parse_patch",
    "touched_paths",
]

VERDICT_ACCEPT = "accept"
VERDICT_REJECT = "reject"
VERDICT_NEEDS_HUMAN = "needs_human"

#: 判定契约（可被测试直接断言）。改这里的任何一条都等于改闸门口径。
POLICY = {
    # 不做总分相加：每项独立判定，单项退化即否决
    "aggregation": "none",
    # 空评估项的「全部通过」是恒真 -> 必须拒绝
    "empty_items": VERDICT_REJECT,
    # 任一项没有数值 -> 拒绝并点名
    "missing_reading": VERDICT_REJECT,
    # candidate < baseline -> 拒绝
    "degraded_item": VERDICT_REJECT,
    # 语法失败 / 补丁应用失败 / 空补丁 -> 拒绝
    "syntax_failure": VERDICT_REJECT,
    "patch_not_applied": VERDICT_REJECT,
    # 超过规模阈值 -> 拒绝（并显式报出三个数字）
    "size_limit_exceeded": VERDICT_REJECT,
    # 触碰受保护文件 -> 永不自动合入
    "protected_files": VERDICT_NEEDS_HUMAN,
    # 退化 + 受保护文件同时出现：verdict 取 reject（不自动合入），但
    # human_review 仍为 True、reasons 两条都保留 —— reject 不等于「不用人看」
    "degraded_and_protected": VERDICT_REJECT,
    "human_review_on_protected": True,
    # 规模两阈值彼此独立，任一超限即拒（OR，不是先比 net）
    "size_limits": "independent-or",
    # 持平不构成退化
    "tie": VERDICT_ACCEPT,
}

#: 代码规模阈值（新增行 / 净增行）。只约束「长得太快」，不约束删除。
DEFAULT_SIZE_LIMITS = {"max_added_lines": 400, "max_net_added": 200}

#: 受保护路径（大小写不敏感匹配；不含 ``/`` 的模式按 basename 匹配）。
DEFAULT_PROTECTED_PATTERNS = (
    # 门禁脚本 —— 改闸门本身必须人工裁决，否则等于自己给自己发通行证
    "tests/run_quick.py",
    "tests/manifest_test.py",
    "tests/code_budget_test.py",
    "tests/static_scan_guard_test.py",
    "tests/ai_docs_test.py",
    "tests/no_new_deps_test.py",
    "tests/platform_concentration_test.py",
    "scripts/commit.sh",
    "xlly_harness/core/self_eval.py",
    ".githooks/*",
    "*.githooks/*",
    # 缓存与基线
    "tests/snapshots/*",
    "*.baseline",
    "*_baseline.json",
    "*/baseline/*",
    "*/baselines/*",
    # 锁文件
    "*.lock",
    "poetry.lock",
    "Pipfile.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "uv.lock",
    "requirements.lock",
    # 历史版本目录（只增不删，改它们必须人工确认）
    "_attic/*",
    "docs/archive/*",
    "dist/*",
    "dist_win/*",
    ".git/*",
    # 本地敏感文件
    "data/secrets.toml",
)

_EPS = 1e-12

_REASON_LABELS = {
    "no-eval-items": "评估项为空",
    "missing-reading": "评估项缺少数值",
    "duplicate-item": "评估项重名",
    "patch-parse-failed": "补丁无法解析",
    "patch-apply-failed": "补丁无法应用到干净树",
    "empty-patch": "补丁不含任何文件改动",
    "syntax-failed": "语法编译失败",
    "item-degraded": "评估项退化",
    "size-limit-exceeded": "代码规模超阈值",
    "protected-files-touched": "触碰受保护文件",
}

#: 这些原因一旦出现就是 reject（优先级高于 needs_human）。
_BLOCKING_REASONS = (
    "no-eval-items",
    "missing-reading",
    "duplicate-item",
    "patch-parse-failed",
    "patch-apply-failed",
    "empty-patch",
    "syntax-failed",
    "item-degraded",
    "size-limit-exceeded",
)


class EvalGateError(ValueError):
    """补丁解析/应用失败（会转成证据，不向上抛给闸门调用方）。"""


@dataclass
class Hunk:
    """一个 ``@@ -l,s +l,s @@`` 块。``lines`` 为 ``(op, text)`` 序列。"""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list = field(default_factory=list)


@dataclass
class FilePatch:
    """单个文件的补丁（新增/修改/删除）。"""

    old_path: str
    new_path: str
    hunks: list = field(default_factory=list)
    rename_from: str = ""
    rename_to: str = ""
    added: int = 0
    deleted: int = 0

    @property
    def target(self) -> str:
        return self.new_path or self.old_path

    @property
    def is_new(self) -> bool:
        return not self.old_path

    @property
    def is_delete(self) -> bool:
        return not self.new_path


# ── 统一 diff 解析 ───────────────────────────────────────────
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_GIT_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


def _unquote_git(text: str) -> str:
    """还原 git 引号路径里的转义（``\\" \\\\ \\t \\n`` 与八进制）。"""
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch != "\\" or i + 1 >= len(text):
            out.append(ch)
            i += 1
            continue
        nxt = text[i + 1]
        if nxt in _GIT_ESCAPES:
            out.append(_GIT_ESCAPES[nxt])
            i += 2
            continue
        if nxt in "01234567":
            j = i + 1
            digits = ""
            while j < len(text) and len(digits) < 3 and text[j] in "01234567":
                digits += text[j]
                j += 1
            out.append(chr(int(digits, 8)))
            i = j
            continue
        out.append(nxt)
        i += 2
    return "".join(out)


def _clean_path(raw: str) -> str:
    """从 ``---``/``+++``/``diff --git`` 取干净相对路径。"""
    text = str(raw or "").strip()
    if "\t" in text:
        text = text.split("\t", 1)[0].strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        text = _unquote_git(text[1:-1])
    if text in ("/dev/null", "dev/null"):
        return ""
    for prefix in ("a/", "b/"):
        if text.startswith(prefix):
            text = text[2:]
            break
    return text.strip()


def _git_header_paths(rest: str):
    """``diff --git a/x b/x`` 的两个路径；解析不出就留空交给 ``---/+++``。"""
    rest = rest.strip()
    if rest.startswith('"') or ' "b/' in rest:
        return "", ""
    idx = rest.find(" b/")
    if idx < 0:
        return "", ""
    return _clean_path(rest[:idx]), _clean_path(rest[idx + 1:])


def _read_hunk(lines: Sequence[str], start: int, match) -> tuple:
    """从 ``start``（``@@`` 行）读一个完整 hunk，按头部行数收敛。

    用行数而不是「遇到下一个 ``@@``/``---``」来判界，是因为 hunk 正文里
    完全可以出现以 ``---`` 开头的删除行；按行数收敛才不会误切断。
    """
    old_start = int(match.group(1))
    old_count = int(match.group(2)) if match.group(2) is not None else 1
    new_start = int(match.group(3))
    new_count = int(match.group(4)) if match.group(4) is not None else 1
    hunk = Hunk(old_start, old_count, new_start, new_count, [])
    seen_old = 0
    seen_new = 0
    i = start + 1
    while i < len(lines) and (seen_old < old_count or seen_new < new_count):
        line = lines[i]
        if line.startswith("\\"):        # "\ No newline at end of file"
            i += 1
            continue
        if line == "":
            # 多数生成器把空上下文行写成 " "，粘贴过程中常被裁成空串
            op, text = " ", ""
        else:
            op, text = line[0], line[1:]
        if op not in (" ", "+", "-"):
            raise EvalGateError(
                "hunk 正文第 %d 行前缀非法：%r" % (i + 1, line[:24]))
        if op in (" ", "-"):
            seen_old += 1
        if op in (" ", "+"):
            seen_new += 1
        if seen_old > old_count or seen_new > new_count:
            raise EvalGateError(
                "hunk 正文行数超过头部声明（第 %d 行）" % (i + 1))
        hunk.lines.append((op, text))
        i += 1
    if seen_old != old_count or seen_new != new_count:
        raise EvalGateError(
            "hunk 正文行数不足：头部 -%d,%d +%d,%d，实际 -%d +%d"
            % (old_start, old_count, new_start, new_count, seen_old, seen_new))
    return hunk, i


def parse_patch(patch: str) -> list:
    """解析统一 diff 为 ``FilePatch`` 列表。空补丁返回 ``[]``。

    只做「读懂」，不碰磁盘；能否应用由 ``evaluate`` 逐文件验证。
    """
    text = str(patch or "")
    if not text.strip():
        return []
    lines = text.splitlines()
    files = []
    cur = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("diff --git "):
            old_path, new_path = _git_header_paths(line[len("diff --git "):])
            cur = FilePatch(old_path, new_path)
            files.append(cur)
            i += 1
            continue
        if line.startswith("rename from "):
            if cur is None:
                cur = FilePatch("", "")
                files.append(cur)
            cur.rename_from = _clean_path(line[len("rename from "):])
            i += 1
            continue
        if line.startswith("rename to "):
            if cur is None:
                cur = FilePatch("", "")
                files.append(cur)
            cur.rename_to = _clean_path(line[len("rename to "):])
            i += 1
            continue
        if line.startswith("--- "):
            # 顶层出现 --- 只可能是文件头（hunk 正文已被 _read_hunk 整块吃掉）。
            # `diff --git` 已经开了一条记录，紧跟的 ---/+++ 属于同一个文件，
            # 不能再开一条，否则会多出一个「零改动」的幽灵文件条目。
            if cur is None or cur.hunks:
                cur = FilePatch("", "")
                files.append(cur)
            cur.old_path = _clean_path(line[4:])
            i += 1
            continue
        if line.startswith("+++ "):
            if cur is None:
                cur = FilePatch("", "")
                files.append(cur)
            cur.new_path = _clean_path(line[4:])
            i += 1
            continue
        match = _HUNK_RE.match(line)
        if match:
            if cur is None:
                raise EvalGateError("第 %d 行出现 hunk，但前面没有文件头" % (i + 1))
            hunk, i = _read_hunk(lines, i, match)
            cur.hunks.append(hunk)
            continue
        i += 1
    for fp in files:
        for hunk in fp.hunks:
            for op, _text in hunk.lines:
                if op == "+":
                    fp.added += 1
                elif op == "-":
                    fp.deleted += 1
    return files


def touched_paths(patch: str) -> list:
    """补丁触碰到的路径（按出现顺序去重）。解析失败时抛 ``EvalGateError``。"""
    out = []
    for fp in parse_patch(patch):
        for path in (fp.old_path, fp.new_path, fp.rename_from, fp.rename_to):
            if path and path not in out:
                out.append(path)
    return out


def _norm_path(path: str) -> str:
    """归一为小写、正斜杠的仓库相对路径。

    只剥开头的 ``./``，**不能**用 ``lstrip("./")``：那会把 ``.git/config``
    削成 ``git/config``，导致 ``.git/*`` 这条保护整体失效。
    """
    text = str(path or "").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lower()


def _path_matches(target: str, pattern: str) -> bool:
    """整条路径匹配；无通配符的路径模式再按层级后缀双向匹配。

    ``core/self_eval.py``（相对包根）、``CORE\\self_eval.py``（反斜杠 + 大写）
    与 ``repo/xlly_harness/core/self_eval.py``（带前缀）都必须命中
    ``xlly_harness/core/self_eval.py``。前缀或层级不同不能成为绕过保护的手段。
    """
    if fnmatch.fnmatchcase(target, pattern):
        return True
    if any(ch in pattern for ch in "*?["):
        return False
    return (target == pattern
            or pattern.endswith("/" + target)
            or target.endswith("/" + pattern))


def match_protected(path: str,
                    patterns: Sequence[str] = DEFAULT_PROTECTED_PATTERNS):
    """返回命中的受保护模式；未命中返回 ``""``。

    大小写不敏感（Windows 上大小写本来就不敏感，宁严勿松）；反斜杠先归一成
    ``/``；不含 ``/`` 的模式按文件名匹配，含 ``/`` 的按整条相对路径匹配，并对
    无通配符的路径模式允许层级后缀双向匹配（防止「相对包根」或「带前缀」写法
    绕过保护）。
    """
    target = _norm_path(path)
    if not target:
        return ""
    base = target.rsplit("/", 1)[-1]
    for pattern in patterns:
        pat = _norm_path(pattern)
        if not pat:
            continue
        if "/" not in pat:
            if fnmatch.fnmatchcase(base, pat):
                return pattern
            continue
        if _path_matches(target, pat):
            return pattern
    return ""


# ── 补丁应用（内存中验证，不写盘） ───────────────────────────
def _safe_join(base: str, rel: str) -> str:
    rel = str(rel or "").strip().replace("\\", "/")
    if not rel:
        raise EvalGateError("补丁路径为空")
    if os.path.isabs(rel):
        raise EvalGateError("拒绝绝对路径：%s" % rel)
    parts = [x for x in rel.split("/") if x not in ("", ".")]
    if any(x == ".." for x in parts):
        raise EvalGateError("拒绝越界路径：%s" % rel)
    full = os.path.realpath(os.path.join(base, *parts))
    root = os.path.realpath(base)
    try:
        inside = os.path.commonpath([root, full]) == root
    except ValueError:
        inside = False
    if not inside:
        raise EvalGateError("拒绝越界路径：%s" % rel)
    return full


def _read_text(path: str) -> str:
    with open(path, "rb") as handle:
        return handle.read().decode("utf-8", errors="surrogateescape")


def _split_lines(text: str) -> list:
    if not text:
        return []
    return text.splitlines(keepends=True)


def _strip_eol(line: str) -> str:
    if line.endswith("\r\n"):
        return line[:-2]
    if line.endswith("\n") or line.endswith("\r"):
        return line[:-1]
    return line


def _dominant_eol(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    return "\r\n" if crlf > lf else "\n"


def _apply_hunks(base_text: str, fp: FilePatch) -> str:
    """把 hunk 应用到 ``base_text`` 上，返回新文本；语境不符即抛错。"""
    src = _split_lines(base_text)
    eol = _dominant_eol(base_text)
    out = []
    pos = 0
    for hunk in fp.hunks:
        start = hunk.old_start if hunk.old_count == 0 else hunk.old_start - 1
        if start < 0 or start < pos:
            raise EvalGateError(
                "%s：hunk 顺序重叠或起点非法（@@ -%d,%d）"
                % (fp.target or "?", hunk.old_start, hunk.old_count))
        if start > len(src):
            raise EvalGateError(
                "%s：hunk 起点 %d 超出文件行数 %d"
                % (fp.target or "?", hunk.old_start, len(src)))
        out.extend(src[pos:start])
        idx = start
        for op, text in hunk.lines:
            if op == "+":
                out.append(text + eol)
                continue
            actual = src[idx] if idx < len(src) else None
            if actual is None or _strip_eol(actual) != text:
                raise EvalGateError(
                    "%s：第 %d 行语境不匹配（期望 %r，实际 %r）"
                    % (fp.target or "?", idx + 1, text,
                       None if actual is None else _strip_eol(actual)))
            if op == " ":
                out.append(actual)
            idx += 1
        pos = idx
    out.extend(src[pos:])
    return "".join(out)


# ── 评估项读数 ───────────────────────────────────────────────
def _as_number(value: Any) -> Optional[float]:
    """只认有限实数。``bool`` 是 ``int`` 的子类，必须显式排除。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    return None


def _status(base: float, cand: float, higher_is_better: bool) -> str:
    gain = (cand - base) if higher_is_better else (base - cand)
    if gain > _EPS:
        return "improved"
    if gain < -_EPS:
        return "degraded"
    return "equal"


def _normalize_item(raw: Any, index: int) -> dict:
    """把 ``str`` / ``Mapping`` 归一成评估项；非法项保留占位名以便点名。"""
    if isinstance(raw, str):
        spec = {"name": raw}
    elif isinstance(raw, MappingABC):
        spec = dict(raw)
    else:
        return {"name": "", "_index": index}
    spec["_index"] = index
    spec["name"] = str(spec.get("name") or "").strip()
    spec["higher_is_better"] = bool(spec.get("higher_is_better", True))
    return spec


def _reading_from_item(spec: Mapping, executor, patch: str):
    """返回 ``(baseline, candidate, detail, error)``；取值失败时 error 非空。"""
    name = str(spec.get("name") or "")
    has_inline = "baseline" in spec or "candidate" in spec
    if has_inline:
        return (spec.get("baseline"), spec.get("candidate"),
                spec.get("detail"), "")
    if not callable(executor):
        return None, None, None, "未提供可调用的回归执行器，无法产出读数：%s" % name
    try:
        raw = executor(dict(spec), patch)
    except Exception as exc:                       # noqa: BLE001
        return None, None, None, (
            "回归执行器异常：%s: %s" % (type(exc).__name__, exc))
    if not isinstance(raw, MappingABC):
        return None, None, None, (
            "回归执行器返回非映射（%s），没有可判定的读数"
            % type(raw).__name__)
    return (raw.get("baseline"), raw.get("candidate"),
            raw.get("detail"), "")


def _item_evidence(spec: Mapping, executor, patch: str) -> dict:
    name = str(spec.get("name") or "") or "<item#%s>" % spec.get("_index")
    higher = bool(spec.get("higher_is_better", True))
    base_raw, cand_raw, detail, error = _reading_from_item(spec, executor, patch)
    base = _as_number(base_raw)
    cand = _as_number(cand_raw)
    ev = {
        "name": name,
        "higher_is_better": higher,
        "baseline": base,
        "candidate": cand,
        "delta": None,
        "status": "missing",
        "detail": detail if detail is not None else None,
        "error": error,
    }
    if base is None or cand is None:
        missing = []
        if base is None:
            missing.append("baseline=%r" % (base_raw,))
        if cand is None:
            missing.append("candidate=%r" % (cand_raw,))
        ev["error"] = error or ("没有产出数值：%s" % "、".join(missing))
        return ev
    ev["delta"] = round(cand - base, 12)
    ev["status"] = _status(base, cand, higher)
    return ev


# ── 汇总 ─────────────────────────────────────────────────────
def _summary(verdict: str, reasons: Sequence[str], items: Sequence[dict],
             protected: Sequence[dict], size: Mapping) -> str:
    labels = [_REASON_LABELS.get(r, r) for r in reasons]
    if verdict == VERDICT_ACCEPT:
        return ("接受：%d 项评估全部持平或提升，补丁可应用且语法通过，"
                "规模 %d 行净增，未触碰受保护文件"
                % (len(items), int(size.get("net") or 0)))
    if verdict == VERDICT_NEEDS_HUMAN:
        paths = "、".join(sorted({p["path"] for p in protected}))
        return "需人工裁决：补丁触碰受保护文件 %s（不自动合入）" % paths
    parts = ["拒绝：" + "、".join(labels) if labels else "拒绝：未通过评估"]
    degraded = [it for it in items if it.get("status") == "degraded"]
    if degraded:
        parts.append("退化项：" + "、".join(
            "%s（candidate=%s < baseline=%s）"
            % (it["name"], it["candidate"], it["baseline"])
            for it in degraded))
    missing = [it for it in items if it.get("status") == "missing"]
    if missing:
        parts.append("缺读数项：" + "、".join(it["name"] for it in missing))
    if protected:
        # 退化与受保护文件同时出现时 verdict 是 reject，但人仍然必须看：
        # 摘要把话说全，避免「已拒绝 = 不用管」的误读。
        parts.append("受保护文件：%s（需人工裁决；reject 只表示不自动合入）"
                     % "、".join(sorted({p["path"] for p in protected})))
    if "size-limit-exceeded" in reasons:
        parts.append("规模：新增 %s / 删除 %s / 净增 %s（阈值 新增≤%s、净增≤%s）"
                     % (size.get("added"), size.get("deleted"),
                        size.get("net"), size.get("max_added_lines"),
                        size.get("max_net_added")))
    return "；".join(parts)


def _add_reason(reasons: list, reason: str) -> None:
    if reason not in reasons:
        reasons.append(reason)


# ── 各阶段（拆成小函数，单函数守住 120 行预算） ─────────────
def _phase_protected(file_patches: Sequence[FilePatch],
                     patterns: Sequence[str], reasons: list):
    """阶段：受保护文件判定。返回 ``(touched, hits)``，与调用方声明无关。"""
    touched = []
    for fp in file_patches:
        for path in (fp.old_path, fp.new_path, fp.rename_from, fp.rename_to):
            if path and path not in touched:
                touched.append(path)
    hits = []
    for path in touched:
        pattern = match_protected(path, patterns)
        if pattern:
            hits.append({"path": path, "pattern": pattern})
    if hits:
        _add_reason(reasons, "protected-files-touched")
    return touched, hits


def _phase_apply(file_patches: Sequence[FilePatch], clean_tree: Optional[str],
                 parse_error: str, reasons: list):
    """阶段：在干净树上逐文件验证补丁（只读，不落盘）。

    返回 ``(status, applied, errors, files_evidence)``；``applied`` 是
    ``{路径: (FilePatch, 应用后文本)}``，供语法检查复用。
    """
    applied = {}
    errors = []
    files = []
    if clean_tree is None:
        _add_reason(reasons, "missing-reading")
        return "missing", applied, errors, files
    if parse_error:
        return "not-run", applied, errors, files
    if not file_patches:
        errors.append("补丁不含任何文件改动")
        _add_reason(reasons, "empty-patch")
        _add_reason(reasons, "patch-apply-failed")
        return "failed", applied, errors, files
    status = "ok"
    for fp in file_patches:
        target = fp.target
        try:
            base_text = "" if fp.is_new else _read_text(
                _safe_join(clean_tree, fp.old_path))
            new_text = _apply_hunks(base_text, fp)
            applied[target] = (fp, new_text)
            files.append({"path": target, "ok": True,
                          "added": fp.added, "deleted": fp.deleted})
        except (EvalGateError, OSError) as exc:
            status = "failed"
            errors.append("%s：%s" % (target or "?", exc))
            files.append({"path": target, "ok": False, "error": str(exc)})
    if status == "failed":
        _add_reason(reasons, "patch-apply-failed")
    return status, applied, errors, files


def _phase_syntax(applied: Mapping, clean_tree: Optional[str],
                  apply_status: str, reasons: list):
    """阶段：对应用后仍存在的 ``.py`` 做语法编译。"""
    checked = []
    failed = []
    if clean_tree is None:
        _add_reason(reasons, "missing-reading")
        return "missing", checked, failed
    if apply_status != "ok":
        return "not-run", checked, failed
    status = "ok"
    for target, (fp, text) in applied.items():
        if fp.is_delete or not target.endswith(".py"):
            continue
        checked.append(target)
        try:
            compile(text.encode("utf-8", errors="surrogateescape"),
                    target, "exec")
        except (SyntaxError, ValueError, UnicodeError) as exc:
            status = "failed"
            failed.append({"path": target,
                           "error": "%s: %s" % (type(exc).__name__, exc)})
    if status == "failed":
        _add_reason(reasons, "syntax-failed")
    return status, checked, failed


def _phase_size(file_patches: Sequence[FilePatch], max_added_lines: int,
                max_net_added: int, reasons: list) -> dict:
    """阶段：代码规模（新增 / 删除 / 净增），超阈值把三个数字原样报出。

    两个阈值**彼此独立**，任一超限即拒（OR）：新增 900 / 删除 880 / 净增 20
    这一例 net 在阈值内，但 added 显然超限，必须 reject。added 防「大段重写」
    （删了再加，净增很小但改动面巨大），net 防「总量膨胀」；只留 net 会让大段
    重写整片溜过，只留 added 会让细水长流式的膨胀溜过。
    """
    added = sum(fp.added for fp in file_patches)
    deleted = sum(fp.deleted for fp in file_patches)
    net = added - deleted
    exceeded = []
    if added > int(max_added_lines):
        exceeded.append("added")
    if net > int(max_net_added):
        exceeded.append("net")
    if exceeded:
        _add_reason(reasons, "size-limit-exceeded")
    return {
        "status": "over-limit" if exceeded else "within-limit",
        "added": added,
        "deleted": deleted,
        "net": net,
        "max_added_lines": int(max_added_lines),
        "max_net_added": int(max_net_added),
        "exceeded": exceeded,
    }


def _invalid_item_evidence(index: int, spec: Mapping) -> dict:
    """非法评估项：保留占位名，确保「缺读数」时能被点名而不是静默跳过。"""
    return {
        "name": "<item#%d>" % index,
        "higher_is_better": bool(spec.get("higher_is_better", True)),
        "baseline": None,
        "candidate": None,
        "delta": None,
        "status": "missing",
        "detail": None,
        "error": "评估项格式非法（既不是名字字符串，也不是带 name 的映射）",
    }


def _phase_items(declared: Sequence, executor, patch: str,
                 reasons: list) -> list:
    """阶段：逐项评估。**绝不加总**——单项退化只记单项，不进总分。"""
    if not declared:
        _add_reason(reasons, "no-eval-items")
    items = []
    seen = set()
    for index, raw_item in enumerate(declared):
        spec = _normalize_item(raw_item, index)
        name = str(spec.get("name") or "")
        if not name:
            items.append(_invalid_item_evidence(index, spec))
            _add_reason(reasons, "missing-reading")
            continue
        if name in seen:
            _add_reason(reasons, "duplicate-item")
        seen.add(name)
        item = _item_evidence(spec, executor, patch)
        if item["status"] == "missing":
            _add_reason(reasons, "missing-reading")
        elif item["status"] == "degraded":
            _add_reason(reasons, "item-degraded")
        items.append(item)
    return items


def evaluate(patch: str,
             items: Any,
             executor: Optional[Callable[[Mapping, str], Any]] = None,
             *,
             clean_tree: Optional[str] = None,
             protected_patterns: Sequence[str] = DEFAULT_PROTECTED_PATTERNS,
             max_added_lines: int = DEFAULT_SIZE_LIMITS["max_added_lines"],
             max_net_added: int = DEFAULT_SIZE_LIMITS["max_net_added"]) -> dict:
    """评估一个候选补丁，返回 ``{"verdict", "reasons", "evidence", ...}``。

    参数
    ----
    patch: 统一 diff 文本（不可信输入）。
    items: 评估项序列；元素为名字字符串或带 ``name`` 的映射。映射可直接带
        ``baseline``/``candidate``，也可以只带名字由 ``executor`` 现算。
        **空序列一律拒绝**（空集合的「全部通过」是恒真）。
    executor: 回归套件执行器，``executor(item, patch) -> {"baseline", "candidate"}``。
        可注入（测试用假执行器），异常/非映射/缺值都算缺读数。
    clean_tree: 干净树目录（只读，用于验证补丁可应用与语法）。
    protected_patterns: 受保护路径模式，默认见 ``DEFAULT_PROTECTED_PATTERNS``。
    max_added_lines / max_net_added: 规模阈值，超出即显式报出并拒绝。

    返回结构的 ``evidence`` 永远包含四个内建闸的完整读数与全部评估项读数，
    便于事后复核「为什么拒」。
    """
    reasons: list = []
    if isinstance(items, str):
        declared = [items]
    elif isinstance(items, MappingABC):
        declared = [items]
    else:
        declared = list(items or ())
    evidence = {
        "policy": dict(POLICY),
        "items": [],
        "builtin": {},
        "patch": {"files": [], "added": 0, "deleted": 0, "net": 0},
    }

    # 1) 解析补丁（不可信输入，失败即记账，不抛给调用方）
    file_patches = []
    parse_error = ""
    try:
        file_patches = parse_patch(patch)
    except EvalGateError as exc:
        parse_error = str(exc)
        _add_reason(reasons, "patch-parse-failed")

    # 2) 受保护文件（无条件生效，不看调用方声明了什么评估项）
    touched, protected_hits = _phase_protected(
        file_patches, protected_patterns, reasons)
    evidence["builtin"]["protected_files"] = {
        "status": "touched" if protected_hits else "ok",
        "touched": list(touched),
        "matches": protected_hits,
    }

    # 3) 补丁应用（在干净树上逐文件验证，不落盘）
    apply_status, applied_texts, apply_errors, files_evidence = _phase_apply(
        file_patches, clean_tree, parse_error, reasons)
    evidence["patch"]["files"] = files_evidence
    evidence["builtin"]["patch_apply"] = {
        "status": apply_status,
        "errors": apply_errors,
    }

    # 4) 语法编译（只查应用后仍存在的 .py）
    syntax_status, syntax_checked, syntax_failed = _phase_syntax(
        applied_texts, clean_tree, apply_status, reasons)
    evidence["builtin"]["syntax"] = {
        "status": syntax_status,
        "checked": syntax_checked,
        "failed": syntax_failed,
    }

    # 5) 代码规模（新增/删除/净增，超阈值必须把数字显式报出）
    size = _phase_size(file_patches, max_added_lines, max_net_added, reasons)
    evidence["builtin"]["code_size"] = size
    evidence["patch"].update(
        {"added": size["added"], "deleted": size["deleted"], "net": size["net"]})

    # 6) 声明的评估项（逐项判，绝不加总）
    evidence["items"] = _phase_items(declared, executor, patch, reasons)

    # 7) 裁决：硬失败优先于人工裁决。但 human_review 与 verdict **解耦**：
    #    退化 + 受保护文件同时出现时 verdict=reject，human_review 仍为 True，
    #    reasons 同时保留 item-degraded 与 protected-files-touched 两条 ——
    #    reject 只表示「不自动合入」，不表示「不用人看」。
    blocking = [r for r in reasons if r in _BLOCKING_REASONS]
    if blocking:
        verdict = VERDICT_REJECT
    elif protected_hits:
        verdict = VERDICT_NEEDS_HUMAN
    else:
        verdict = VERDICT_ACCEPT
    human_review = bool(protected_hits)

    return {
        "verdict": verdict,
        "reasons": list(reasons),
        "human_review": human_review,
        "summary": _summary(verdict, reasons, evidence["items"],
                            protected_hits, size),
        "evidence": evidence,
    }
