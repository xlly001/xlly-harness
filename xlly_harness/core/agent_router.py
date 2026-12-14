# -*- coding: utf-8 -*-
"""工具选择打分器（R136.79）：零依赖、可解释、纯函数。

定位
----
输入「一条用户请求 + 候选工具清单」，输出 top-k 工具**以及每个维度的完整打分明细**。
它不执行工具、不做权限裁决、不碰网络，因此四端（含 Termux）都能离线单测。
真正的执行与审批仍在 ``superagent_runtime`` / ``approval`` 既有链路上。

为什么要「可解释」而不是「更准」
--------------------------------
工具选错的代价不是分数低，而是**人不知道为什么错**。带 embedding 的方案通常
只能给出一个相似度数字，出了问题无法复盘：是名称没命中？描述命中但被否定词
压掉？还是参数名撞上了？本模块把每一次加分/扣分都写进 ``Score.evidence``，
让排错变成读表，而不是猜模型。

四个打分维度（权重可注入，默认值见 ``DEFAULT_WEIGHTS``）
--------------------------------------------------------
``name``        名称命中：工具名是手写、稳定、直接编码能力的字段，单次命中权重最高。
``description`` 描述命中：自由文本最长、噪声最多，单次权重最低；靠频次累积。
``parameter``   参数名命中：参数名是开发者词汇，用户主动说出 ``offset`` / ``path``
                这类词说明请求极具体；但 ``task`` / ``path`` / ``name`` 太通用，
                真实工具里到处都有，实测会把「建定时任务」误顶给 ``route_execute``，
                故单次权重只与描述持平（1.0），靠精确命中而非高频取胜。
``negation``    否定惩罚：用户明确说「不要/别/禁止」时，被否定的工具必须被压下去。
                否定分句**不计正分**，所以不存在「同一概念一边加分一边扣分」的抵消；
                点名禁止为 2.0 单元（-12），只命中目标词则按部件重合比例给
                0.5~1.5 单元（-3~-9），再以 3 单元封顶。

分数上限（以「命中单元」计，再乘权重）
--------------------------------------
名称 4 单元、描述 8 单元、参数 2 单元、否定 3 单元。上限只限制单维度，避免
「描述特别长、蹭到十几个词」的工具靠堆量压过名称精确命中。

中文切词（最朴素方案，局限必须说清）
------------------------------------
1. 拉丁词按 ``[a-z][a-z0-9]*`` 切；中文按**连续汉字串的双字滑窗**切（``文件`` /
   ``件里`` / ...），长度为 1 的串保留单字，长度 ≤4 的串额外保留整串。
2. 双字切分必然跨越词边界，产生 ``下文``（来自「一下文件」）这类噪声；
   遮羞布是一张 ``KEYWORD_HINTS`` 关键词表，把「删除/读取/截图」等用户口语
   映射成工具名里真实出现的英文概念词（``delete`` / ``read`` / ``screenshot``）。
3. 没有词性、没有依存句法、没有同义词向量。**不知道「那个东西」指什么**；
   否定词的宾语靠「否定词后第一个内容词 + 最早出现的关键词」近似，属于启发式。
4. 不做繁简转换、不做拼音、不做错别字纠正。英文只做小写与下划线归一。

否定规则（范围最小化）
----------------------
按标点切句；含否定标记（不要/不用/别/禁止/不许/不准/切勿/勿/避免/don't/never/...）
的分句**不计正分**，只把「否定词后第一个内容词 + 最早命中的关键词」当作被否定目标。
这样「不要删除文件，帮我读取配置」只压 ``delete_file``，不会误伤 ``read_file``。
``不要忘记/别忘了/不要停`` 等属于「提醒继续」而非「禁止」，显式豁免。

前向兼容与容错
--------------
``ToolDoc.from_schema`` 同时接受 registry 的 ``{"type":"function","function":{...}}``
包装与扁平 ``{"name","description","parameters"}``；字段缺失按空处理，不抛异常。
``tools_from_registry`` 延迟导入工具注册表，加载失败返回空清单（路由降级为「无候选」，
不把导入错误变成用户请求的崩溃）。

零第三方依赖；不 import embedding / 向量库 / jieba。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

__all__ = [
    "DEFAULT_WEIGHTS", "NAME_CAP", "DESCRIPTION_CAP", "PARAMETER_CAP", "NEGATION_CAP",
    "KEYWORD_HINTS", "ToolDoc", "Score", "RankedTool", "ToolRouter",
    "tokenize", "score_tool", "rank_tools", "explain_ranking", "tools_from_registry",
]

#: 默认权重。依据写在模块 docstring 的「四个打分维度」一节，改这里必须同步改注释。
#:  · name=3.0        手写字段，一次精确命中足以拉开量级；
#:  · description=1.0 自由文本噪声大，只作辅助证据；
#:  · parameter=1.0   参数名常是 path/task/name 这类泛词，实测过权会压过名称，
#:                    故与描述持平；命中依然计入证据，只是不额外放大；
#:  · negation=6.0    否定分句不计正分，故不存在正负抵消；点名禁止 -12，
#:                    目标词按部件比例 -3~-9，3 单元封顶，足以压掉描述堆分。
DEFAULT_WEIGHTS = {
    "name": 3.0,
    "description": 1.0,
    "parameter": 1.0,
    "negation": 6.0,
}

#: 单维度命中单元上限（乘权重前）。理由：防止长描述靠词频堆分。
NAME_CAP = 4.0
DESCRIPTION_CAP = 8.0
PARAMETER_CAP = 2.0
NEGATION_CAP = 3.0

#: 否定词后紧跟这些动作词时，它们只是「怎么说」，不是被禁止的对象，先剥掉。
_LEADING_FILLERS = (
    "使用", "调用", "执行", "运行", "再", "去", "把", "拿", "碰", "动", "做", "搞",
    "弄", "走", "用",
)

#: 否定标记（长词在前，避免「不要忘记」被「不要」截断）。刻意不含「停止/取消」：
#: 「停止定时任务」是对工具的指令，不是禁止该工具。也刻意不含单字「别」——
#: 「识别 / 特别 / 区别 / 类别 / 别人」都含「别」，必须用 ``_bie_hit`` 做边界判定。
_NEGATION_RE = re.compile(
    r"(?:不要忘记|不要忘|别忘了|不要遗漏|不要漏|不要停|别停"
    r"|不要|不用|不需要|禁止|不许|不准|切勿|勿|避免"
    r"|don't|do\s+not|never|without|avoid)"
)

#: 单字「别」出现在这些词里时不是否定。左邻右舍各一张表，宁可漏判也不误杀。
_BIE_PREV_BLOCK = frozenset("识特区别类性级个分告差派辨鉴离")
_BIE_NEXT_BLOCK = frozenset("人的处墅致")
#: 「别忘 / 别停」是提醒继续，整句按正向处理（与 ``_NEGATION_EXEMPT`` 同义）。
_BIE_EXEMPT_NEXT = frozenset("忘停")

#: 这些否定片段表达「提醒继续」，不是禁止；整句按正向处理。
_NEGATION_EXEMPT = frozenset((
    "不要忘记", "不要忘", "别忘了", "不要遗漏", "不要漏", "不要停", "别停",
))

#: 停用词。中文双字为主，英文按整词；只做最低限度的噪声过滤，不追求完备。
_STOPWORDS = frozenset("""
的 了 一 下 请 帮 我 你 他 她 它 我们 你们 他们 把 给 和 与 在 是 要 想 能 会
可以 一下 这个 那个 一个 现在 然后 以及 并且 帮我 麻烦 稍后 先 再 也 都 就 还
又 很 太 更 最 里 中 上 后 前 下文 个文 这件 那件 这样 那样 什么 怎么 如何
use using call calling the a an to of for and or please me my this that with
it its is are be do does did
""".split())

#: 允许保留的两字母拉丁词（工具名里真实存在，且不能被长度过滤误杀）。
_SHORT_LATIN = frozenset(("rm", "cp", "mv", "db", "ps", "os", "io", "ui", "id", "kv"))

#: 中文口语 -> 工具名里出现的英文概念词。这是「最朴素关键词表」，不是同义词库。
KEYWORD_HINTS = {
    "文件": ("file", "path"),
    "目录": ("dir", "directory", "folder", "list"),
    "文件夹": ("dir", "folder", "directory"),
    "读取": ("read", "open", "cat"),
    "读": ("read",),
    "写": ("write", "save"),
    "保存": ("write", "save"),
    "编辑": ("edit", "patch", "replace"),
    "修改": ("edit", "patch", "replace"),
    "替换": ("replace", "edit"),
    "补丁": ("patch", "apply", "diff"),
    "提取": ("extract", "parse", "get"),
    "解析": ("parse", "extract", "read"),
    "删除": ("delete", "remove", "rm"),
    "移除": ("remove", "delete"),
    "移动": ("move", "mv"),
    "复制": ("copy", "cp"),
    "重命名": ("rename", "mv"),
    "搜": ("search", "find", "grep"),
    "搜索": ("search", "grep", "find", "query"),
    "查找": ("find", "search", "lookup"),
    "查找文件": ("find", "search", "file"),
    "查一下": ("query", "lookup", "get"),
    "接口": ("api", "http", "request", "endpoint", "fetch"),
    "返回": ("response", "result", "return"),
    "列出": ("list", "ls", "enumerate"),
    "连接": ("connect", "adb", "pair"),
    "命令": ("shell", "command", "cmd", "run"),
    "终端": ("shell", "terminal", "bash"),
    "执行": ("run", "exec", "execute"),
    "运行": ("run", "exec", "start"),
    "网络": ("http", "web", "url", "fetch"),
    "网页": ("web", "browser", "url", "http"),
    "浏览器": ("browser", "cdp", "chrome"),
    "下载": ("download", "fetch", "http"),
    "上传": ("upload", "http", "post"),
    "截图": ("screenshot", "screen", "capture"),
    "屏幕": ("screen", "screenshot", "display"),
    "图片": ("image", "photo", "png"),
    "图像": ("image", "vision", "png"),
    "语音": ("audio", "speech", "tts", "asr"),
    "识别": ("ocr", "recognize", "vision", "asr"),
    "邮件": ("mail", "email", "smtp"),
    "数据库": ("db", "database", "sql"),
    "表格": ("table", "sheet", "csv", "xlsx"),
    "数据": ("data", "dataset", "json"),
    "统计": ("count", "stats", "statistics", "summary"),
    "性能": ("perf", "performance", "profile"),
    "电池": ("battery", "level"),
    "电量": ("battery", "level", "percent"),
    "提交": ("commit", "log", "history"),
    "历史": ("history", "log"),
    "记忆": ("memory", "remember", "recall"),
    "记住": ("memory", "remember"),
    "记一下": ("memory", "remember", "note"),
    "计划": ("plan", "todo", "task"),
    "任务": ("task", "job"),
    "定时": ("schedule", "cron", "timer"),
    "提醒": ("remind", "schedule", "timer"),
    "进程": ("process", "pid", "ps"),
    "端口": ("port",),
    "日志": ("log",),
    "测试": ("test", "pytest", "unittest"),
    "代码": ("code", "source", "symbol"),
    "函数": ("function", "symbol", "def"),
    "符号": ("symbol", "definition"),
    "依赖": ("dependency", "deps", "import"),
    "安装": ("install", "pip", "npm"),
    "压缩": ("zip", "tar", "archive", "compress"),
    "解压": ("unzip", "extract", "tar"),
    "窗口": ("window", "win", "gui"),
    "应用": ("app", "application", "launch"),
    "打开": ("open", "launch", "start"),
    "关闭": ("close", "kill", "stop"),
    "键盘": ("key", "keys", "keyboard"),
    "鼠标": ("mouse", "click"),
    "点击": ("click", "mouse"),
    "翻译": ("translate",),
    "总结": ("summary", "summarize"),
    "文档": ("doc", "document", "md"),
    "预算": ("budget", "cost", "token"),
    "成本": ("cost", "price", "token"),
    "模型": ("model", "llm"),
    "配置": ("config", "setting"),
    "设置": ("config", "setting", "option"),
    "权限": ("permission", "approval", "allow"),
    "审批": ("approval", "approve", "confirm"),
    "设备": ("device", "peer", "node"),
    "手机": ("android", "phone", "adb"),
    "安卓": ("android", "adb"),
    "天气": ("weather",),
    "时间": ("time", "date", "clock"),
}

#: 关键词按长度倒序匹配：先认「文件夹」再认「文件」，重叠时两个都会展开（明知会放大，
#: 由上限兜底；宁可多给一点证据，也不漏掉长词）。
_KEYWORDS_ORDERED = tuple(sorted(KEYWORD_HINTS, key=lambda k: (-len(k), k)))

_LATIN_RE = re.compile(r"[a-z][a-z0-9]*")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
_CLAUSE_RE = re.compile(r"[，。；！？、,.;!?\n\r]+")

#: i18n 缺 key 时的最小回退（zh/en）。正式 10 语种词条见交付说明的 I18N 词条块；
#: i18n 合并后本表自然让位。``explain`` 是辅助输出，缺翻译不得拖垮打分。
_FALLBACK = {
    "core.agent_router.explain.header": {
        "zh": "工具选择打分（top {k}）",
        "en": "Tool selection scores (top {k})",
    },
    "core.agent_router.line.score": {
        "zh": "#{rank} {tool} 总分 {total:.2f} = 名称 {name:.2f} + 描述 {description:.2f}"
              " + 参数 {parameter:.2f} + 否定 {negation:.2f}",
        "en": "#{rank} {tool} total {total:.2f} = name {name:.2f} + description {description:.2f}"
              " + parameter {parameter:.2f} + negation {negation:.2f}",
    },
    "core.agent_router.line.evidence": {
        "zh": "证据：{items}",
        "en": "Evidence: {items}",
    },
    "core.agent_router.dim.name": {
        "zh": "名称命中",
        "en": "name hits",
    },
    "core.agent_router.dim.description": {
        "zh": "描述命中",
        "en": "description hits",
    },
    "core.agent_router.dim.parameter": {
        "zh": "参数命中",
        "en": "parameter hits",
    },
    "core.agent_router.dim.negation": {
        "zh": "否定惩罚",
        "en": "negation penalty",
    },
    "core.agent_router.evidence.none": {
        "zh": "无",
        "en": "none",
    },
    "core.agent_router.note.capped": {
        "zh": "（已达上限截断：{dims}）",
        "en": " (capped: {dims})",
    },
}


# ── 小工具 ────────────────────────────────────────────────────

def _msg(key: str, **kw) -> str:
    """取 i18n 文案；未合并该 key 时退回本模块 zh/en 最小表。"""
    text = None
    try:
        from ..i18n import t          # 延迟导入：避免与 config 形成导入环
        got = t(key, **kw)
        if got and got != key:
            text = got
    except Exception:                  # noqa: BLE001 - i18n 故障不能拖垮打分
        text = None
    if text is None:
        item = _FALLBACK.get(key) or {}
        text = item.get("zh") or item.get("en") or key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def _norm_text(text: Any) -> str:
    """NFKC + 小写。NFKC 负责把全角字母/数字压成半角，减少无谓的匹配失败。"""
    raw = str(text or "")
    return unicodedata.normalize("NFKC", raw).lower()


def _compact(text: Any) -> str:
    """去掉空白、下划线、连字符与标点，只留字母/数字/汉字，用于整名精确命中。"""
    norm = _norm_text(text)
    return re.sub(r"[^0-9a-z\u3400-\u4dbf\u4e00-\u9fff]+", "", norm)


def _dedupe(items: Iterable[str]) -> List[str]:
    """保序去重：证据展示需要稳定，集合的迭代顺序不可依赖。"""
    seen = set()
    out = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _stem(word: str) -> str:
    """极简英文复数归一：``files -> file``、``apps -> app``。

    只去一个尾 ``s``，且不碰 ``ss`` 结尾；两边（请求词与工具字段）用同一把尺子，
    所以即使把 ``status`` 变成 ``statu`` 也不会破坏匹配。不是词干提取器。
    """
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _mentions_name(name_norm: str, compact_text: str) -> bool:
    """工具名是否作为**独立标识符**出现在请求里。

    必须查边界：``peer_router_test`` 包含 ``peer_route``，但前者是测试模块名，
    不是「用户点名要用 peer_route」。否则整名奖励会被长标识符白送。
    """
    if not name_norm:
        return False
    pattern = r"(?<![0-9a-z])" + re.escape(name_norm) + r"(?![0-9a-z])"
    return re.search(pattern, compact_text) is not None


def tokenize(text: Any) -> List[str]:
    """最朴素切词：拉丁整词 + 中文双字滑窗 + 停用词过滤。

    这是公开 API，便于测试与别的模块复用。**不要**把它当成分词器：
    它不做词性、不做歧义消解，跨词边界的双字噪声是设计上接受的代价。
    """
    norm = _norm_text(text)
    out: List[str] = []
    for word in _LATIN_RE.findall(norm):
        if word in _STOPWORDS:
            continue
        word = _stem(word)
        if len(word) >= 2 or word in _SHORT_LATIN:
            out.append(word)
    for run in _CJK_RE.findall(norm):
        if len(run) <= 1:
            if run not in _STOPWORDS:
                out.append(run)
            continue
        out.extend(run[i:i + 2] for i in range(len(run) - 1))
        if len(run) <= 4:
            out.append(run)
    return _dedupe(tok for tok in out if tok not in _STOPWORDS and tok)


def _keyword_expand(text: Any) -> Tuple[List[str], List[str]]:
    """返回 ``(概念词, 命中的中文关键词)``。概念词只用于匹配，不直接展示成请求词。"""
    norm = _norm_text(text)
    words: List[str] = []
    hits: List[str] = []
    for key in _KEYWORDS_ORDERED:
        if key in norm:
            hits.append(key)
            words.extend(_stem(concept) for concept in KEYWORD_HINTS[key])
    return _dedupe(words), hits


def _query_terms(text: Any) -> Tuple[List[str], List[str]]:
    """请求 -> 匹配词表：原词 + 关键词展开的概念词。"""
    words, hits = _keyword_expand(text)
    return _dedupe(list(tokenize(text)) + words), hits


# ── 工具描述 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class ToolDoc:
    """一个候选工具的最小描述（值对象）。

    ``parameters`` 只保留参数名，不保留参数描述：本模块只用参数名做精确信号，
    参数描述的可噪声太大，且会把打分变成「谁写得多谁赢」。
    """

    name: str = ""
    description: str = ""
    parameters: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", str(self.name or "").strip())
        object.__setattr__(self, "description", str(self.description or "").strip())
        params = self.parameters
        if isinstance(params, Mapping):
            params = tuple(params.keys())
        elif isinstance(params, str):
            params = (params,)
        elif not isinstance(params, (list, tuple, set, frozenset)):
            params = ()
        cleaned = []
        for item in params or ():
            text = str(item or "").strip()
            if text and text not in cleaned:
                cleaned.append(text)
        object.__setattr__(self, "parameters", tuple(cleaned))

    @classmethod
    def from_schema(cls, schema: Any) -> "ToolDoc":
        """容忍式解析 registry schema；字段缺失/类型不对一律按空处理。"""
        data = schema
        if isinstance(data, Mapping) and isinstance(data.get("function"), Mapping):
            data = data["function"]
        if not isinstance(data, Mapping):
            return cls(name="")
        params = data.get("parameters")
        names: Sequence[Any] = ()
        if isinstance(params, Mapping):
            props = params.get("properties")
            if isinstance(props, Mapping):
                names = tuple(props.keys())
            elif isinstance(props, (list, tuple)):
                names = tuple(props)
        elif isinstance(params, (list, tuple)):
            names = tuple(params)
        return cls(
            name=str(data.get("name") or ""),
            description=str(data.get("description") or ""),
            parameters=tuple(str(x) for x in names),
        )


def tools_from_registry() -> List[ToolDoc]:
    """从工具注册表读全部 schema；任何导入/加载失败都返回空清单（不抛）。

    延迟 import：导入 ``tools`` 会拉起 config 与一批能力模块，不能在模块级做。
    """
    try:
        from ..tools import ensure_loaded
        ensure_loaded()
        from ..tools import registry
    except Exception:                  # noqa: BLE001 - 降级为「无候选」
        return []
    seen = set()
    out: List[ToolDoc] = []
    for schema in getattr(registry, "TOOLS", ()) or ():
        doc = ToolDoc.from_schema(schema)
        if doc.name and doc.name not in seen:
            seen.add(doc.name)
            out.append(doc)
    return out


@dataclass(frozen=True)
class _ToolIndex:
    """预归一化的匹配面（每次 add 算一次，rank 时反复用）。"""

    doc: ToolDoc
    name_norm: str
    name_parts: frozenset
    desc_norm: str
    desc_words: frozenset
    param_norm: str
    param_parts: frozenset


def _build_index(doc: ToolDoc) -> _ToolIndex:
    name_norm = _compact(doc.name)
    parts = set()
    for piece in re.split(r"[_\-\s]+", _norm_text(doc.name)):
        piece = _compact(piece)
        if piece:
            parts.add(_stem(piece))
    desc_norm = _norm_text(doc.description)
    params = []
    for param in doc.parameters:
        norm = _compact(param)
        if norm:
            params.append(_stem(norm))
    param_norm = "".join(params)
    return _ToolIndex(
        doc=doc,
        name_norm=name_norm,
        name_parts=frozenset(parts or ({name_norm} if name_norm else set())),
        desc_norm=desc_norm,
        desc_words=frozenset(_stem(word) for word in _LATIN_RE.findall(desc_norm)),
        param_norm=param_norm,
        param_parts=frozenset(params),
    )


# ── 分数模型 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class Score:
    """一个工具的完整打分明细。``total`` 是四项代数和（否定为负）。"""

    name: float = 0.0
    description: float = 0.0
    parameter: float = 0.0
    negation: float = 0.0
    evidence: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    capped: Tuple[str, ...] = ()

    @property
    def total(self) -> float:
        return round(self.name + self.description + self.parameter + self.negation, 6)

    def breakdown(self) -> Dict[str, float]:
        """给调用方/测试用的四维读数；顺序固定，便于日志逐行比对。"""
        return {
            "name": round(self.name, 4),
            "description": round(self.description, 4),
            "parameter": round(self.parameter, 4),
            "negation": round(self.negation, 4),
            "total": round(self.total, 4),
        }


@dataclass(frozen=True)
class RankedTool:
    """排序结果的一行：名次、工具、分数。``rank`` 从 1 开始。"""

    rank: int
    tool: ToolDoc
    score: Score

    @property
    def name(self) -> str:
        return self.tool.name


# ── 匹配强度 ──────────────────────────────────────────────────

def _name_strength(token: str, parts: frozenset, norm: str) -> float:
    """名称匹配：整段精确 1.0，子串 0.6。两字母以内不允许子串匹配，避免 ``a`` 乱撞。"""
    if token in parts:
        return 1.0
    if len(token) >= 2 and token in norm:
        return 0.6
    return 0.0


def _param_strength(token: str, parts: frozenset, norm: str) -> float:
    if token in parts:
        return 1.0
    if len(token) >= 2 and token in norm:
        return 0.6
    return 0.0


def _desc_strength(token: str, desc_norm: str, desc_words: frozenset) -> float:
    """描述匹配：拉丁整词 1.0；子串/中文双字 0.5（中文描述没有空格，只能靠子串）。"""
    if token in desc_words:
        return 1.0
    if len(token) >= 2 and token in desc_norm:
        return 0.5
    return 0.0


# ── 否定解析 ──────────────────────────────────────────────────

def _bie_hits(norm: str) -> List[Tuple[int, int, bool]]:
    """找出真正表示否定的单字「别」，返回 ``(start, end, 是否豁免)``。

    「识别/特别/区别/类别/别人」里的「别」只是构词字符；靠左右邻表排除。
    这是启发式，不是分词：边缘词（如「别开生面」）仍可能误判，局限写进模块说明。
    """
    out: List[Tuple[int, int, bool]] = []
    for match in re.finditer("别", norm):
        pos = match.start()
        prev = norm[pos - 1] if pos > 0 else ""
        nxt = norm[pos + 1] if pos + 1 < len(norm) else ""
        if prev in _BIE_PREV_BLOCK or nxt in _BIE_NEXT_BLOCK:
            continue
        out.append((pos, pos + 1, nxt in _BIE_EXEMPT_NEXT))
    return out


def _negation_hit(norm: str) -> Optional[Tuple[int, int, str, bool]]:
    """返回第一个否定标记：``(start, end, 标记, 是否豁免)``；没有则 ``None``。

    多字标记与单字「别」一起按位置排序；同位置取更长的（「别忘了」优先于「别」）。
    """
    candidates: List[Tuple[int, int, str, bool]] = []
    match = _NEGATION_RE.search(norm)
    if match:
        candidates.append((
            match.start(), match.end(), match.group(0),
            match.group(0) in _NEGATION_EXEMPT,
        ))
    for start, end, exempt in _bie_hits(norm):
        candidates.append((start, end, "别", exempt))
    if not candidates:
        return None
    return min(candidates, key=lambda item: (item[0], -(item[1] - item[0])))


def _split_positive_negative(text: Any) -> Tuple[str, List[str]]:
    """把请求切成「正向文本」与「否定片段」两部分。

    按标点切句，每个分句只认**第一处**否定标记：标记之前的部分仍算正向
    （「帮我读配置，不要删除文件」里的「帮我读配置」不能被丢掉），标记之后
    的尾巴进入否定片段。含豁免前缀的分句整体按正向处理。
    """
    positives: List[str] = []
    negatives: List[str] = []
    for raw in _CLAUSE_RE.split(str(text or "")):
        clause = _norm_text(raw).strip()
        if not clause:
            continue
        hit = _negation_hit(clause)
        if hit is None:
            positives.append(clause)
            continue
        start, end, _word, exempt = hit
        if exempt:
            positives.append(clause)
            continue
        head = clause[:start].strip()
        tail = clause[end:].strip()
        if head:
            positives.append(head)
        if tail:
            negatives.append(tail)
    return " ".join(positives), negatives


def _negated_targets(tail: str) -> Tuple[List[str], List[str]]:
    """从否定片段里抽「被禁止的对象」：第一个内容词 + 最早出现的关键词概念。

    只取头部是刻意的：``不要删除文件`` 的宾语是「文件」，禁止的动作是「删除」；
    若把「文件」也当禁止对象，`read_file` 会被一起误伤。范围最小化后，
    ``delete_file`` 被压、``read_file`` 不受影响。
    """
    norm = _norm_text(tail).strip()
    for filler in _LEADING_FILLERS:
        if norm.startswith(filler):
            norm = norm[len(filler):].strip()
            break
    terms: List[str] = []
    raw = tokenize(norm)
    if raw:
        terms.append(raw[0])
    early: List[Tuple[int, str]] = []
    for key in _KEYWORDS_ORDERED:
        pos = norm.find(key)
        if pos >= 0:
            early.append((pos, key))
    if early:
        pos, key = min(early, key=lambda item: (item[0], -len(item[1])))
        # 关键词必须出现在前 6 个字符内，才算「否定词后跟的对象」；
        # 否则「不要改坏现有功能，记得保存文件」会把「文件」也当成禁止对象。
        if pos <= 6:
            terms.extend(KEYWORD_HINTS[key])
    return _dedupe(terms), raw


def _negation_penalty(
    idx: _ToolIndex,
    negatives: Sequence[str],
    weight: float,
) -> Tuple[float, List[str]]:
    """否定扣分（返回正数，调用方取负号）。

    两级：
      · 否定片段里出现工具**完整名**（忽略下划线/空格）→ 2.0 单元，最重；
      · 否则只按头部目标词与工具名部件的重合比例给 0.5~1.5 单元；
      · 描述与参数不参与否定匹配，避免「不要删除文件」连读写工具一起罚。
    """
    units = 0.0
    evidence: List[str] = []
    for tail in negatives:
        compact = _compact(tail)
        if idx.name_norm and idx.name_norm in compact:
            units += 2.0
            evidence.append("!" + idx.doc.name)
            continue
        terms, _raw = _negated_targets(tail)
        hits = set()
        for term in terms:
            if _name_strength(term, idx.name_parts, idx.name_norm) > 0:
                hits.add(term)
        if not hits:
            continue
        ratio = len(hits) / max(1, len(idx.name_parts))
        units += min(1.5, 0.5 + ratio)
        evidence.extend("!" + token for token in sorted(hits))
    capped = min(units, NEGATION_CAP)
    if capped < units:
        evidence.append("!=cap")
    return capped * weight, evidence


# ── 单工具打分 ────────────────────────────────────────────────

@dataclass(frozen=True)
class _Weights:
    name: float
    description: float
    parameter: float
    negation: float


def _resolve_weights(weights: Optional[Mapping[str, Any]]) -> _Weights:
    """合并默认权重；未知键直接报错（配置写错要响，不要静默吞掉）。"""
    merged = dict(DEFAULT_WEIGHTS)
    for key, value in dict(weights or {}).items():
        if key not in merged:
            raise ValueError(
                "未知权重维度 %r；可用：%s" % (key, ", ".join(sorted(merged)))
            )
        try:
            merged[key] = float(value)
        except (TypeError, ValueError):
            raise ValueError("权重 %r 必须是数字，收到 %r" % (key, value))
        if merged[key] < 0:
            raise ValueError("权重 %r 不能为负：%r" % (key, merged[key]))
    return _Weights(
        name=merged["name"],
        description=merged["description"],
        parameter=merged["parameter"],
        negation=merged["negation"],
    )


def _score_index(
    idx: _ToolIndex,
    terms: Sequence[str],
    negatives: Sequence[str],
    weights: _Weights,
    positive_compact: str,
) -> Score:
    """单个工具的完整打分（纯函数，无副作用）。"""
    name_units = 0.0
    desc_units = 0.0
    param_units = 0.0
    name_ev: List[str] = []
    desc_ev: List[str] = []
    param_ev: List[str] = []
    capped: List[str] = []

    for token in terms:
        strength = _name_strength(token, idx.name_parts, idx.name_norm)
        if strength:
            name_units += strength
            name_ev.append("%s+%.2f" % (token, strength))
        strength = _desc_strength(token, idx.desc_norm, idx.desc_words)
        if strength:
            desc_units += strength
            desc_ev.append("%s+%.2f" % (token, strength))
        strength = _param_strength(token, idx.param_parts, idx.param_norm)
        if strength:
            param_units += strength
            param_ev.append("%s+%.2f" % (token, strength))

    # 用户把工具名原样打出来（忽略下划线/空格）时给一次重奖，避免被长描述淹没。
    if _mentions_name(idx.name_norm, positive_compact):
        name_units += 2.0
        name_ev.append("=%s+2.00" % idx.doc.name)

    if name_units > NAME_CAP:
        name_units = NAME_CAP
        capped.append("name")
    if desc_units > DESCRIPTION_CAP:
        desc_units = DESCRIPTION_CAP
        capped.append("description")
    if param_units > PARAMETER_CAP:
        param_units = PARAMETER_CAP
        capped.append("parameter")

    neg_score, neg_ev = _negation_penalty(idx, negatives, weights.negation)
    if neg_score >= weights.negation * NEGATION_CAP and "negation" not in capped:
        capped.append("negation")

    evidence = {
        "name": tuple(name_ev[:8]),
        "description": tuple(desc_ev[:8]),
        "parameter": tuple(param_ev[:8]),
        "negation": tuple(neg_ev[:8]),
    }
    return Score(
        name=round(name_units * weights.name, 6),
        description=round(desc_units * weights.description, 6),
        parameter=round(param_units * weights.parameter, 6),
        negation=round(-neg_score, 6),
        evidence=evidence,
        capped=tuple(capped),
    )


def score_tool(
    request: Any,
    tool: Any,
    weights: Optional[Mapping[str, Any]] = None,
) -> Score:
    """对单个工具打分；``tool`` 可以是 ``ToolDoc`` 或 registry schema。"""
    doc = tool if isinstance(tool, ToolDoc) else ToolDoc.from_schema(tool)
    positive, negatives = _split_positive_negative(request)
    terms, _hits = _query_terms(positive)
    return _score_index(
        _build_index(doc), terms, negatives,
        _resolve_weights(weights), _compact(positive))


# ── 路由门面 ──────────────────────────────────────────────────

class ToolRouter:
    """候选工具集合 + 权重；``rank`` 输出 top-k 与明细。"""

    def __init__(
        self,
        tools: Iterable[Any] = (),
        weights: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self._weights = _resolve_weights(weights)
        self._indexes: List[_ToolIndex] = []
        self._names = set()
        for tool in tools or ():
            self.add(tool)

    @property
    def weights(self) -> Dict[str, float]:
        return {
            "name": self._weights.name,
            "description": self._weights.description,
            "parameter": self._weights.parameter,
            "negation": self._weights.negation,
        }

    def add(self, tool: Any) -> "ToolRouter":
        """追加候选；同名只保留第一次（registry 热加载可能留下重复 schema）。"""
        doc = tool if isinstance(tool, ToolDoc) else ToolDoc.from_schema(tool)
        if not doc.name or doc.name in self._names:
            return self
        self._names.add(doc.name)
        self._indexes.append(_build_index(doc))
        return self

    def extend(self, tools: Iterable[Any]) -> "ToolRouter":
        for tool in tools or ():
            self.add(tool)
        return self

    def __len__(self) -> int:
        return len(self._indexes)

    def rank(self, request: Any, k: int = 5) -> List[RankedTool]:
        """返回 top-k。排序键：总分降序 → 名称分降序 → 工具名升序（保证可复现）。"""
        try:
            limit = int(k)
        except (TypeError, ValueError):
            limit = 5
        limit = max(0, limit)
        if not self._indexes or limit == 0:
            return []
        positive, negatives = _split_positive_negative(request)
        terms, _hits = _query_terms(positive)
        compact = _compact(positive)
        scored = [
            (idx.doc.name, _score_index(idx, terms, negatives, self._weights, compact), idx)
            for idx in self._indexes
        ]
        scored.sort(key=lambda item: (-item[1].total, -item[1].name, item[0]))
        return [
            RankedTool(rank=pos, tool=idx.doc, score=score)
            for pos, (_name, score, idx) in enumerate(scored[:limit], start=1)
        ]


def rank_tools(
    request: Any,
    tools: Iterable[Any],
    k: int = 5,
    weights: Optional[Mapping[str, Any]] = None,
) -> List[RankedTool]:
    """一次性打分的便捷入口（等价于 ``ToolRouter(tools, weights).rank(...)``）。"""
    return ToolRouter(tools, weights).rank(request, k)


def explain_ranking(request: Any, ranked: Sequence[RankedTool]) -> str:
    """把排序结果渲染成人类可读的多行文本（走 i18n key，不硬编码正文）。"""
    lines = [_msg("core.agent_router.explain.header", k=len(ranked))]
    for item in ranked:
        score = item.score
        lines.append(_msg(
            "core.agent_router.line.score",
            rank=item.rank, tool=item.name, total=score.total,
            name=score.name, description=score.description,
            parameter=score.parameter, negation=score.negation,
        ))
        for dim in ("name", "description", "parameter", "negation"):
            items = score.evidence.get(dim) or ()
            body = ", ".join(items) if items else _msg("core.agent_router.evidence.none")
            lines.append("  - %s %s" % (_msg("core.agent_router.dim." + dim), _msg(
                "core.agent_router.line.evidence", items=body)))
        if score.capped:
            lines.append("  " + _msg(
                "core.agent_router.note.capped", dims=", ".join(score.capped)))
    return "\n".join(lines)
