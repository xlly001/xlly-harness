"""Goal Mode 客观验证器（Evidence Evaluator）。

[2026-10-13 新增] 补上"完成只认证据"这条底线。

为什么需要它
------------
engine._settle 现在靠 autopilot 返回的 ok/failed 计数判"达成"。但模型最危险的
失败模式不是算错，是**理直气壮地宣布成功** —— 步骤写"已创建文件"，实际没落盘；
写"测试通过"，实际没跑。没有证据，_settle 只能信它。

所以这里立一条铁律：要判 GOAL_COMPLETED，必须有可核对的证据。

接入方式（**opt-in，默认关**）
------------------------------
config.GOAL_EVIDENCE_STRICT = True 时才在 _settle 里启用强制核查；
默认 False = 行为与改动前逐字节一致。查不到 config 时一律按 False。

证据五类
--------
    FILE    文件当前内容 + sha256 前 12 位指纹
    DIFF    改动前后 unified diff（非空才算真改过）
    COMMAND 命令 argv / 返回码 / 输出
    TEST    测试命令的通过数与失败数
    TEXT    兜底自由文本
"""
from __future__ import annotations

import difflib
import hashlib
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

#: 从验收标准里切 token（空白 + 常见中英标点）
_TOKEN_SPLIT = re.compile(r"[\s,，。;；:：、|]+")
#: "像文件名"的样子：带 1~6 位字母数字后缀，且后缀不是纯数字（避免把 "3.14" 当文件）
_LOOKS_LIKE_FILE = re.compile(r"^[^\s]{1,120}\.[A-Za-z][A-Za-z0-9]{0,5}$")

# ── 证据类型 ──────────────────────────────────────────────
KIND_FILE = "file"
KIND_DIFF = "diff"
KIND_COMMAND = "command"
KIND_TEST = "test"
KIND_TEXT = "text"


def fingerprint(content: str) -> str:
    """内容指纹（sha256 前 12 位），用来证明"文件确实变了"。"""
    return hashlib.sha256(str(content).encode("utf-8")).hexdigest()[:12]


def _paths_in(criterion: str) -> List[str]:
    """从验收标准里抠出"它要求存在的那个对象"（路径样式的 token）。

    只认**像路径**的东西：带目录分隔符，或带常见文件名后缀。普通词（"日志"、
    "报告"）不算 —— 那类标准没有可核对的实体，仍走原来的类型匹配。
    """
    s = str(criterion or "")
    out: List[str] = []
    for tok in _TOKEN_SPLIT.split(s):
        t = tok.strip().strip("`'\"“”（）()[]【】,，。;；:：")
        if not t:
            continue
        if ("/" in t or "\\" in t) or _LOOKS_LIKE_FILE.search(t):
            if t not in out:
                out.append(t)
    return out


def _target_matches(want: str, target: str) -> bool:
    """标准里的路径与证据 target 是不是"同一个东西"。

    口径与 tools/sandbox 的票据匹配同源（那处审计也修过同类误命中）：
      · 两侧归一（小写、`\\` → `/`）后完全相同即算；
      · 证据 target 是标准路径的子路径（`w/...`）即算；
      · 否则按 `[\\/]` 切 token 比：末段必须相同，且**较短的一侧必须是较长一侧的
        路径后缀**（整条父级链对齐，防 `D:\\backup\\logs` 顶掉 `C:\\Windows\\logs`）；
      · 任一侧只有末段（裸文件名）时允许"末段相同"这种宽松匹配 —— 标准常写裸名。
    """
    w = str(want or "").strip().lower().replace("\\", "/").rstrip("/")
    t = str(target or "").strip().lower().replace("\\", "/").rstrip("/")
    if not w or not t:
        return False
    if w == t:
        return True
    # [2026-10-13 自查] 这里**不能**用 `w in t` 做子串判断：`"b.txt" in "a_b.txt"`
    # 为真 —— 那正是这条修复要防的误命中（甲文件存在顶过乙文件的标准）。
    # 只允许"路径边界"上的包含：完全相同、或 t 是 w 的子路径（w/... 或 w 后紧跟分隔符）。
    if t.startswith(w + "/"):
        return True
    wt = [x for x in w.split("/") if x]
    tt = [x for x in t.split("/") if x]
    if not wt or not tt:
        return False
    if wt[-1] != tt[-1]:
        return False
    if len(wt) == 1 or len(tt) == 1:
        # 标准常写裸文件名（`b.txt`），此时末段相同即算；盘上取的证据也可能只是裸名。
        return True
    # [2026-10-15 修·实跑发现] 原来只比「最后两级」：`C:\Windows\logs\a.log` 与
    # `D:\backup\logs\a.log` 的末两级都是 `logs/a.log` —— 于是**不同盘的日志互相顶**
    # （正是这段注释声称要防的那件事，靠两级比较根本防不住）。
    # 现在要求**较短的一侧是较长一侧的路径后缀**（整条 token 链对齐）：
    #   logs/a.log          vs  D:/backup/logs/a.log   -> 后缀，算命中；
    #   C:/Windows/logs/x   vs  D:/backup/logs/x       -> 不是后缀，不算命中。
    n = min(len(wt), len(tt))
    return wt[-n:] == tt[-n:]


@dataclass
class Evidence:
    """一份客观证据记录。"""

    kind: str
    target: str
    payload: str = ""
    ok: bool = True
    meta: Dict[str, Any] = field(default_factory=dict)
    captured_at: float = field(default_factory=time.time)

    def describe(self) -> str:
        head = "{0}:{1}".format(self.kind, self.target)
        if self.kind == KIND_COMMAND:
            return "{0} (rc={1})".format(head, self.meta.get("returncode", "?"))
        if self.kind == KIND_TEST:
            return "{0} (通过 {1} / 失败 {2})".format(
                head, self.meta.get("passed", 0), self.meta.get("failed", 0))
        if self.kind == KIND_FILE:
            return "{0} (sha={1})".format(head, self.meta.get("fingerprint", ""))
        return head

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "target": self.target, "payload": self.payload,
                "ok": bool(self.ok), "meta": dict(self.meta),
                "captured_at": self.captured_at}


def file_evidence(path: str, content: str) -> Evidence:
    return Evidence(kind=KIND_FILE, target=str(path), payload=str(content), ok=True,
                    meta={"fingerprint": fingerprint(content),
                          "bytes": len(str(content).encode("utf-8"))})


def diff_evidence(path: str, before: str, after: str) -> Evidence:
    diff = make_diff(before, after, path)
    return Evidence(kind=KIND_DIFF, target=str(path), payload=diff, ok=bool(diff.strip()),
                    meta={"before": fingerprint(before), "after": fingerprint(after)})


def command_evidence(command: Any, returncode: int, stdout: str = "", stderr: str = "") -> Evidence:
    argv = [command] if isinstance(command, str) else list(command)
    return Evidence(kind=KIND_COMMAND, target=" ".join(map(str, argv)),
                    payload=str(stdout or stderr), ok=(int(returncode) == 0),
                    meta={"returncode": int(returncode), "stderr": stderr})


def test_evidence(command: Any, passed: int, failed: int = 0, stdout: str = "") -> Evidence:
    argv = [command] if isinstance(command, str) else list(command)
    return Evidence(kind=KIND_TEST, target=" ".join(map(str, argv)), payload=str(stdout),
                    ok=(int(failed) == 0 and int(passed) > 0),
                    meta={"passed": int(passed), "failed": int(failed)})


def text_evidence(text: str, target: str = "note") -> Evidence:
    return Evidence(kind=KIND_TEXT, target=str(target), payload=str(text),
                    ok=bool(str(text).strip()))


def make_diff(before: str, after: str, path: str = "file") -> str:
    """生成 unified diff（标准库 difflib，不引第三方）。"""
    lines = difflib.unified_diff(
        str(before).splitlines(keepends=True),
        str(after).splitlines(keepends=True),
        fromfile="{0} (before)".format(path), tofile="{0} (after)".format(path),
        lineterm="")
    return "".join(lines)


# ── 验收标准 -> 证据类型的匹配规则 ────────────────────────
@dataclass(frozen=True)
class EvidenceRule:
    name: str
    keywords: Tuple[str, ...]
    kinds: Tuple[str, ...]
    require_ok: bool = True
    require_payload: bool = False

    def matches(self, criterion: str) -> bool:
        low = str(criterion).lower()
        return any(kw.lower() in low for kw in self.keywords)


#: 顺序敏感：越具体的排前面（"修改了文件"要命中 diff 而不是 file）。
DEFAULT_RULES: Tuple[EvidenceRule, ...] = (
    EvidenceRule("diff", ("diff", "变更", "改动", "修改", "patch"),
                 (KIND_DIFF,), require_payload=True),
    EvidenceRule("test", ("测试", "test", "用例", "pytest", "通过"),
                 (KIND_TEST, KIND_COMMAND)),
    EvidenceRule("file", ("文件", "file", "创建", "写入", "存在", "目录", "生成"),
                 (KIND_FILE, KIND_DIFF)),
    EvidenceRule("command", ("命令", "command", "运行", "执行", "输出", "返回"),
                 (KIND_COMMAND, KIND_TEST)),
)


@dataclass
class Verdict:
    """一次核查的结论。"""

    passed: bool
    missing: List[str] = field(default_factory=list)
    matched: List[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"passed": self.passed, "missing": list(self.missing),
                "matched": list(self.matched), "reason": self.reason}


def strict_enabled() -> bool:
    """强制取证是否开启（opt-in，默认关）。"""
    try:
        from .. import config
        return bool(getattr(config, "GOAL_EVIDENCE_STRICT", False))
    except Exception:
        return False


def build_retry_hint(criteria: Sequence[str], verdict: Verdict) -> str:
    """把"缺什么证据"翻成下一轮该补什么的指令。"""
    lines = ["上一次自报完成未通过证据核查，需要补齐："]
    for item in (verdict.missing or list(criteria)):
        lines.append("- " + str(item))
    lines.append("完成时必须留下可核对证据（文件内容 / diff / 命令返回码 / 测试通过数）。")
    return "\n".join(lines)


class EvidenceEvaluator:
    """对"这一步到底做没做成"做强制核查。

    参数
    ----
    rules: 自定义规则表。
    require_evidence: 是否强制"至少一条证据"。默认 True。
    strict_unknown: True 时未识别的验收标准一律判失败；默认 False（走兜底）。
    """

    def __init__(self, rules: Optional[Iterable[EvidenceRule]] = None,
                 require_evidence: bool = True, strict_unknown: bool = False) -> None:
        self.rules: Tuple[EvidenceRule, ...] = tuple(rules or DEFAULT_RULES)
        self.require_evidence = bool(require_evidence)
        self.strict_unknown = bool(strict_unknown)

    def _rule_for(self, criterion: str) -> Optional[EvidenceRule]:
        for rule in self.rules:
            if rule.matches(criterion):
                return rule
        return None

    @staticmethod
    def _satisfies(rule: EvidenceRule, ev: Evidence, criterion: str = "") -> bool:
        if ev.kind not in rule.kinds:
            return False
        if rule.require_ok and not ev.ok:
            return False
        if rule.require_payload and not str(ev.payload).strip():
            return False
        # [2026-10-13 修·审计发现] **证据目标必须对得上标准里提到的那个对象**。
        # 原来只判"证据类型满足规则"：标准写「文件 b.txt 已创建」，而手上有一条
        # 完全不相干的 `a.txt` 的 FILE 证据 —— 这条标准照样判 **通过**。
        # 于是"完成只认证据"可以被一句话顶过：随便哪个文件存在都能证明别的文件
        # 也建好了（多步目标里尤其致命：A 步的产出物能顶过 B 步缺失的产出物）。
        # 现在：标准里若出现路径样式的 token，就要求至少一条证据的 target
        # 与它**同路径**（末段相同 + 父级 token 重合，避免 D:\a\log 顶 C:\b\log）。
        want = _paths_in(criterion)
        if want:
            tgt = str(getattr(ev, "target", "") or "")
            return any(_target_matches(w, tgt) for w in want)
        return True

    def evaluate(self, criteria: Sequence[str], evidences: Sequence[Evidence]) -> Verdict:
        """纯核查，不改任何状态。criteria 空 = 没标准，退回"有证据即过"。"""
        crit = [str(c).strip() for c in (criteria or []) if str(c).strip()]
        evs = list(evidences or [])

        if self.require_evidence and not evs:
            return Verdict(passed=False, missing=crit or ["<任意可核对证据>"],
                           reason="自报完成，但未提供任何证据")

        if not crit:
            passed = bool(evs) if self.require_evidence else True
            return Verdict(passed=passed, reason=(
                "未定义验收标准，按「有证据即通过」处理" if passed else "无验收标准且无证据"))

        matched, missing = [], []
        for criterion in crit:
            rule = self._rule_for(criterion)
            want = _paths_in(criterion)
            if rule is None:
                # [2026-10-15 修·实跑发现] 标准里**点名了具体路径**时，"未识别标准"
                # 不能一律放行：`产出 eval_report.md 且非空` 不含任何规则关键词
                # （没写「文件/生成」），于是随便一条 `evidence.json` 的文件证据都能
                # 把它判成通过 —— 正是这段闸门要拦的误命中。有路径就按路径核；
                # 标准里没有可核对实体时，才退回原来的"有证据即过"（不误伤）。
                if want:
                    if any(_target_matches(w, str(getattr(ev, "target", "") or ""))
                           for w in want for ev in evs):
                        matched.append(criterion)
                    else:
                        missing.append(criterion)
                elif (not self.strict_unknown) and evs:
                    matched.append(criterion)
                else:
                    missing.append(criterion)
                continue
            if any(self._satisfies(rule, ev, criterion) for ev in evs):
                matched.append(criterion)
            else:
                missing.append(criterion)

        passed = not missing
        return Verdict(passed=passed, matched=matched, missing=missing,
                       reason=("全部验收标准均有证据支撑" if passed
                               else "缺少 {0} 条标准的证据".format(len(missing))))


def verify_steps(steps: Sequence[Any], evidences: Sequence[Evidence],
                 evaluator: Optional[EvidenceEvaluator] = None) -> Verdict:
    """对一组步骤做整体核查（engine._settle 的接入点）。

    steps 可以是 dict（取 acceptance_criteria / expected_evidence / description）
    或带同名属性的对象。三条都取不到时，退化成"有证据即过"。
    """
    ev = evaluator or EvidenceEvaluator()
    criteria: List[str] = []
    for step in (steps or []):
        got: List[str] = []
        if isinstance(step, dict):
            got = list(step.get("acceptance_criteria")
                       or step.get("expected_evidence") or [])
            if not got and step.get("description"):
                got = [str(step["description"])]
        else:
            got = list(getattr(step, "acceptance_criteria", None)
                       or getattr(step, "expected_evidence", None) or [])
            if not got and getattr(step, "description", ""):
                got = [str(step.description)]
        criteria.extend(str(x) for x in got)
    return ev.evaluate(criteria, evidences)
