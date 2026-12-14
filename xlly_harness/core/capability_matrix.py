# -*- coding: utf-8 -*-
"""跨设备能力矩阵：同一任务在这台设备上能不能做，不能是差什么。

定位
----
个人分布式 Agent 里，同一件事在不同设备上的可做程度不同：云服务器常驻但没有
摄像头，手机有网络但磁盘小，笔记本能跑长任务却要在夜里关机。本模块只回答一句
话——**「这个任务在这台设备上能不能做，如果不能，是差什么」**。它不做探测、
不读环境变量、不写文件、不起线程：输入是调用方给的设备声明与需求集合，输出是
可比较、可复现的候选列表。

四态而不是布尔
--------------
判定有四种取值，其中三种是「已决」结论：

  ``MATCH_EXACT``       需求全部被精确满足；
  ``MATCH_DEGRADED``    能做，但有降级项（「能跑但慢」「能跑但要降精度」都在
                        这里，**不算** ``EXACT``）；
  ``MATCH_IMPOSSIBLE``  缺硬能力，做不了；
  ``MATCH_UNKNOWN``     存在无法判定的能力，等调用方按策略处理。

布尔只能表达「行/不行」，于是「能做但会降级」会被迫挤进「行」，而「不知道」
会被挤进「不行」或「行」其中一边——两种挤法都会在分布式场景里出事。三态 + 一
个未决态把这两种情况各自留了位置。``MATCH_UNKNOWN`` 不是第四种判定结论，而是
「还没有结论」，它由 ``unknown_policy`` 收口（见下）。

两种「没有」必须分开
--------------------
设备声明里每个能力集合都是 ``Optional[frozenset[str]]``：

  ``None``        这个维度**没有声明**（不知道）；
  ``frozenset()`` 显式声明「确定没有」。

二者语义相反，且会导出相反结论：声明了空集，需求落在上面就是
``MATCH_IMPOSSIBLE``；没声明，需求落在上面就是 ``MATCH_UNKNOWN``。把「不知道」
当成「可以」是分布式系统最典型的事故形态，所以 ``unknown_policy`` 是**必填
关键字参数、没有默认值**：不传就是 ``TypeError``，不会有一个「悄悄放行」的默认
分支。

``unknown_policy`` 三态
-----------------------
  ``deny``   未知即不可用 → 判 ``MATCH_IMPOSSIBLE``，未知项并入 ``missing``；
  ``ask``    未知即请示   → 判 ``MATCH_UNKNOWN``，未知项留在 ``unknown``；
  ``allow``  未知即放行   → 判 ``MATCH_DEGRADED``，未知项并入 ``degraded``，
             但**仍然**留在 ``unknown`` 里——**放行是调用方的决定，不是设备的保证**。

只有 ``ask`` 会把 ``MATCH_UNKNOWN`` 原样交回调用方；``deny`` / ``allow`` 是调用
方已经替「未知」做的决定，因此给出已决结论，同时保留未知清单供审计。

同一份声明、同一份 need，三种策略在**含未知项**的输入上落到三个不同状态（真值表
见 ``test_policy_truth_table_on_unknown_device``）；在**不含未知项**的输入上三者
同态——这是对的，因为策略只管辖「不知道怎么办」，已经知道的东西不因策略而改判。

评分只用于排序
--------------
判定只看四态，评分**不参与**任何判定：它只在 ``select`` 里决定候选顺序。评分是
整数（精确命中 ×3、降级命中 ×1、缺失 ×3 扣分），不使用 ``round()``、不做浮点
比较——浮点会把「同分」变成「差一点点」，再叠加集合迭代顺序就会产出不稳定的排序。

排序键是三元组 ``(-score, len(missing), device_id)``：先按评分降序，同分时缺失
少的优先，再同分则按 ``device_id`` 字典序。用 ``device_id`` 而不是入参下标兜底，
是为了让结果**与入参顺序无关**：拿两份仅顺序不同的等价输入对拍，输出必须逐字节
一致。前提是 ``device_id`` 在一个设备集合内唯一（设备名册本就以 id 为主键）；
真出现重名且评分、缺失数都相同，稳定排序最后只能退回入参顺序——这是唯一残留的
顺序依赖，调用方保证 id 唯一即可消除。所有对外清单都经 ``sorted()`` 落成元组，
没有任何一处按集合的迭代顺序输出，因此不同 ``PYTHONHASHSEED`` 的进程结果相同。

边界
----
纯标准库、零第三方依赖；不做 ``os.name`` / ``sys.platform`` 判断，因此没有平台
分支、也没有平台差异需要核对。本批仅在 Windows 上实跑，Linux/macOS/Android
未运行验证。用户可见文案集中在文件尾部 ``I18N_ENTRIES``（10 语种，占位符跨语种
一致），渲染入口 ``format_message`` 的第一个形参叫 ``msg_key`` 而不是 ``key``：
本项目已两次踩到 ``TypeError: got multiple values for argument 'key'``。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

__all__ = [
    "MATCH_EXACT", "MATCH_DEGRADED", "MATCH_IMPOSSIBLE", "MATCH_UNKNOWN",
    "MATCH_STATES", "DECIDED_MATCH_STATES", "FEASIBLE_MATCH_STATES",
    "POLICY_DENY", "POLICY_ASK", "POLICY_ALLOW", "UNKNOWN_POLICIES",
    "REASON_NO_REQUIREMENTS", "REASON_ALL_SATISFIED", "REASON_DEGRADED",
    "REASON_MISSING", "REASON_UNKNOWN", "REASON_UNKNOWN_DENIED",
    "REASON_UNKNOWN_ALLOWED",
    "SCORE_EXACT_HIT", "SCORE_DEGRADED_HIT", "SCORE_MISSING",
    "Device", "Candidate",
    "evaluate", "select", "feasible", "describe", "format_message",
    "I18N_ENTRIES",
]


# ── 四态 ──────────────────────────────────────────────────────
#: 需求全部被精确满足。
MATCH_EXACT = "exact"
#: 能做，但需降级；降级项逐条列在 ``Candidate.degraded``。
MATCH_DEGRADED = "degraded"
#: 缺硬能力，做不了；缺失项逐条列在 ``Candidate.missing``。
MATCH_IMPOSSIBLE = "impossible"
#: 存在无法判定的能力；由 ``unknown_policy`` 收口，只有 ``ask`` 会原样返回。
MATCH_UNKNOWN = "unknown"

#: 全部四态（含未决态），顺序固定，便于断言与展示。
MATCH_STATES: Tuple[str, ...] = (
    MATCH_EXACT, MATCH_DEGRADED, MATCH_IMPOSSIBLE, MATCH_UNKNOWN)
#: 三种「已决」结论；``MATCH_UNKNOWN`` 不在其中。
DECIDED_MATCH_STATES: Tuple[str, ...] = (
    MATCH_EXACT, MATCH_DEGRADED, MATCH_IMPOSSIBLE)
#: 可以派发的状态（降级也算能做）。
FEASIBLE_MATCH_STATES: Tuple[str, ...] = (MATCH_EXACT, MATCH_DEGRADED)


# ── 未知策略（必填，无默认值）──────────────────────────────────
#: 未知即不可用。
POLICY_DENY = "deny"
#: 未知即请示，原样交回 ``MATCH_UNKNOWN``。
POLICY_ASK = "ask"
#: 未知即放行，但降级并按「未核实」记录。
POLICY_ALLOW = "allow"
UNKNOWN_POLICIES: Tuple[str, ...] = (POLICY_DENY, POLICY_ASK, POLICY_ALLOW)


# ── 理由码（稳定机器码，不是待翻译句子）────────────────────────
REASON_NO_REQUIREMENTS = "no_requirements"
REASON_ALL_SATISFIED = "all_satisfied"
REASON_DEGRADED = "degraded_capabilities"
REASON_MISSING = "missing_capabilities"
REASON_UNKNOWN = "unknown_capabilities"
REASON_UNKNOWN_DENIED = "unknown_denied"
REASON_UNKNOWN_ALLOWED = "unknown_allowed"


# ── 评分权重（整数，仅用于排序）────────────────────────────────
#: 精确命中一个能力标签的得分。
SCORE_EXACT_HIT = 3
#: 降级命中一个能力标签的得分（能做，但不如精确）。
SCORE_DEGRADED_HIT = 1
#: 缺失一个能力标签的扣分幅度（大于精确命中的得分，缺失确实更致命）。
SCORE_MISSING = 3

#: 理由码 -> i18n key 前缀；``Candidate.message_key`` 由它拼出。
_MESSAGE_PREFIX = "core.capability_matrix.reason."
#: 列表连接符的 i18n key（中日用顿号，其余用逗号加空格）。
_KEY_SEPARATOR = "core.capability_matrix.list_separator"

#: 供 ``format_message`` 使用的默认语种。
DEFAULT_LANG = "zh"


# ── 输入归一 ──────────────────────────────────────────────────

def _normalize_tags(value: Any, field: str) -> Optional[frozenset]:
    """把能力声明归一成 ``Optional[frozenset[str]]``。

    规则（三条都写死，避免「差不多」）：

      · ``None`` 原样返回 ``None``——这是「没有声明」，不是空集；
      · 裸字符串按**单个标签**处理，绝不 ``frozenset("camera")`` 拆成字符集；
      · 可迭代对象里的元素必须是字符串，去首尾空白后丢弃空串；
        非字符串直接 ``TypeError``——把 ``None`` 悄悄转成 ``"None"`` 会造出一个
        名字叫 None 的能力，比当场报错更难查。
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return frozenset((text,)) if text else frozenset()
    if isinstance(value, Mapping):
        raise TypeError(
            "%s 必须是字符串集合，不能是映射：%r" % (field, type(value).__name__))
    try:
        items = list(value)
    except TypeError:
        raise TypeError(
            "%s 必须是字符串集合，收到 %r"
            % (field, type(value).__name__)) from None
    out = set()
    for item in items:
        if not isinstance(item, str):
            raise TypeError(
                "%s 的元素必须是字符串，收到 %r" % (field, type(item).__name__))
        text = item.strip()
        if text:
            out.add(text)
    return frozenset(out)


def _normalize_need(need: Any) -> frozenset:
    """把需求归一成 ``frozenset[str]``；``None`` 是编程错误，显式拒绝。

    ``need=None`` 若被当成空需求，任何设备都会判 ``MATCH_EXACT``——这正是本模块
    要防的「不知道被当成可以」。所以这里不猜，直接 ``TypeError``。
    """
    tags = _normalize_tags(need, "need")
    if tags is None:
        raise TypeError(
            "need 必须是能力标签集合，不能是 None；"
            "None 表示「需求未知」，把它当成空需求会让任何设备都被判为完全匹配")
    return tags


# ── 数据模型 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class Device:
    """一台设备的能力声明（不可变值对象）。

    ``capabilities``  能**精确**满足的能力标签集合；
    ``degraded``      只能**降级**满足的能力标签集合（如慢速、低精度版本）；
    ``label``         展示名，纯文本，不参与判定。

    两个集合都可为 ``None``，且 ``None`` 与 ``frozenset()`` 语义相反（见模块
    docstring）。判定的优先级是「精确 > 降级」：同一标签同时出现在两个集合里时
    按精确算，降级集合只补精确集合没覆盖的部分。
    """

    device_id: str
    capabilities: Optional[frozenset] = None
    degraded: Optional[frozenset] = None
    label: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "device_id", str(self.device_id or "").strip())
        object.__setattr__(self, "label", str(self.label or "").strip())
        object.__setattr__(
            self, "capabilities", _normalize_tags(self.capabilities, "capabilities"))
        object.__setattr__(
            self, "degraded", _normalize_tags(self.degraded, "degraded"))

    @property
    def declared(self) -> bool:
        """两个维度都显式声明了吗（``True`` 表示「没有就是真的没有」）。"""
        return self.capabilities is not None and self.degraded is not None

    def to_dict(self) -> Dict[str, Any]:
        """JSON 安全的扁平字典；``None`` 保持 ``None``，不替它编空集。"""
        return {
            "device_id": self.device_id,
            "capabilities": (None if self.capabilities is None
                             else sorted(self.capabilities)),
            "degraded": (None if self.degraded is None else sorted(self.degraded)),
            "label": self.label,
        }


@dataclass(frozen=True)
class Candidate:
    """一台设备对一个需求的判定结果。

    ``match``        四态之一；
    ``missing``      缺失的硬能力（升序元组，逐条列名）；
    ``degraded``     降级项（升序元组）；``allow`` 策略下未知项也并入这里；
    ``unknown``      未核实项（升序元组）；``deny`` / ``allow`` 下仍保留，供审计；
    ``reason_code``  稳定机器码（``REASON_*``），文案走 ``message_key``；
    ``score``        整数评分，**只用于排序**，不参与判定；
    ``unknown_policy`` 本次判定采用的未知策略，原样回显便于对账。
    """

    device: Device
    match: str
    missing: Tuple[str, ...] = ()
    degraded: Tuple[str, ...] = ()
    unknown: Tuple[str, ...] = ()
    reason_code: str = ""
    score: int = 0
    unknown_policy: str = POLICY_ASK

    @property
    def device_id(self) -> str:
        """设备标识的快捷访问（``Candidate.device.device_id``）。"""
        return self.device.device_id

    @property
    def feasible(self) -> bool:
        """能不能派发：``EXACT`` 与 ``DEGRADED`` 为真，其余为假。"""
        return self.match in FEASIBLE_MATCH_STATES

    @property
    def message_key(self) -> str:
        """理由码对应的 i18n 词条 key（本模块不负责翻译）。"""
        return _MESSAGE_PREFIX + self.reason_code

    def to_dict(self) -> Dict[str, Any]:
        """扁平化，便于日志、事件与跨进程比较（新对象，不含引用）。"""
        return {
            "device_id": self.device_id,
            "label": self.device.label,
            "match": self.match,
            "missing": list(self.missing),
            "degraded": list(self.degraded),
            "unknown": list(self.unknown),
            "reason_code": self.reason_code,
            "message_key": self.message_key,
            "score": self.score,
            "unknown_policy": self.unknown_policy,
        }


# ── 判定 ──────────────────────────────────────────────────────

def _score(exact: int, degraded: int, missing: int) -> int:
    """整数评分：命中加分、缺失扣分。**不做**除法和四舍五入。"""
    return (exact * SCORE_EXACT_HIT
            + degraded * SCORE_DEGRADED_HIT
            - missing * SCORE_MISSING)


def evaluate(device: Device, need: Any, *, unknown_policy: str) -> Candidate:
    """单台设备对一个需求的判定（``select`` 的逐台实现，也可单独调用）。

    ``unknown_policy`` 是**必填**关键字参数，没有默认值：不传直接 ``TypeError``。
    这是刻意的——「不知道怎么办」必须由调用方明确表态，模块不替它挑一个默认。

    判定顺序：精确命中 → 降级命中 → 剩下的要么确定缺失（两个维度都声明了），
    要么未知（任一维度没声明）。随后按策略收口：
    ``deny`` 把未知并入缺失判 ``IMPOSSIBLE``；``ask`` 判 ``MATCH_UNKNOWN``；
    ``allow`` 把未知并入降级判 ``DEGRADED``，未知项仍记录在 ``unknown``——
    放行是调用方的决定，不是设备的保证。
    """
    if not isinstance(device, Device):
        raise TypeError("device 必须是 Device，收到 %r" % (type(device).__name__,))
    tags = _normalize_need(need)
    if unknown_policy not in UNKNOWN_POLICIES:
        raise ValueError(
            "unknown_policy 必须是 %s 之一，收到 %r"
            % ("/".join(UNKNOWN_POLICIES), unknown_policy))

    have_exact = device.capabilities
    have_degraded = device.degraded

    exact_hits = (tags & have_exact) if have_exact is not None else frozenset()
    rest = tags - exact_hits
    degraded_hits = (rest & have_degraded) if have_degraded is not None else frozenset()
    rest = rest - degraded_hits

    # 剩下的标签：两个维度都声明了 → 确定没有；任一维度没声明 → 不知道。
    if rest and not device.declared:
        unknown = rest
        missing = frozenset()
    else:
        unknown = frozenset()
        missing = rest

    unknown_tags = unknown  # 原样留档：deny/allow 收口后仍要能回答「哪些是没核实的」

    if unknown:
        if unknown_policy == POLICY_DENY:
            missing = missing | unknown
            match, reason = MATCH_IMPOSSIBLE, REASON_UNKNOWN_DENIED
        elif unknown_policy == POLICY_ALLOW:
            degraded_hits = degraded_hits | unknown
            match, reason = MATCH_DEGRADED, REASON_UNKNOWN_ALLOWED
        else:                                   # POLICY_ASK
            match, reason = MATCH_UNKNOWN, REASON_UNKNOWN
    elif missing:
        match, reason = MATCH_IMPOSSIBLE, REASON_MISSING
    elif degraded_hits:
        match, reason = MATCH_DEGRADED, REASON_DEGRADED
    elif tags:
        match, reason = MATCH_EXACT, REASON_ALL_SATISFIED
    else:
        match, reason = MATCH_EXACT, REASON_NO_REQUIREMENTS

    return Candidate(
        device=device,
        match=match,
        missing=tuple(sorted(missing)),
        degraded=tuple(sorted(degraded_hits)),
        unknown=tuple(sorted(unknown_tags)),
        reason_code=reason,
        score=_score(len(exact_hits), len(degraded_hits), len(missing)),
        unknown_policy=unknown_policy,
    )


def select(devices: Sequence[Device], need: Any, *,
           unknown_policy: str) -> List[Candidate]:
    """按评分降序返回候选；``MATCH_IMPOSSIBLE`` 的候选**照样返回**。

    排序键 ``(-score, len(missing), device_id)``：评分降序 → 缺失少者优先 →
    ``device_id`` 字典序。第三键与入参顺序无关，因此「同一集合、不同传入顺序」
    会得到同一份输出；只有 ``device_id`` 重复且前两键也相同才会退回入参顺序。

    ``need=frozenset()`` 对任何设备（包括能力声明为 ``None`` 的设备）都判为
    ``MATCH_EXACT``：没有需求就没有缺口，这条是断言过的。

    为什么不可行的候选也返回：调用方常要问「哪台差得最少」「把活分给谁代价最低」，
    把 ``IMPOSSIBLE`` 提前过滤掉就答不了这个问题。要筛掉它们用 ``feasible()``，
    懒得筛就自己按 ``candidate.feasible`` 过滤。

    空设备列表返回空列表（不抛错）；``need=None`` 抛 ``TypeError``；策略非法抛
    ``ValueError``——即使 ``devices`` 为空也先校验参数，避免「空列表掩盖坏参数」。
    """
    if devices is None:
        raise TypeError("devices 必须是设备序列，不能是 None；空列表请传 []")
    if isinstance(devices, (str, bytes, Mapping)):
        raise TypeError("devices 必须是设备序列，收到 %r"
                        % (type(devices).__name__,))
    tags = _normalize_need(need)
    if unknown_policy not in UNKNOWN_POLICIES:
        raise ValueError(
            "unknown_policy 必须是 %s 之一，收到 %r"
            % ("/".join(UNKNOWN_POLICIES), unknown_policy))

    candidates = [evaluate(device, tags, unknown_policy=unknown_policy)
                  for device in devices]
    # 三元排序键：评分降序 → 缺失少者优先 → device_id 字典序。
    # 第三键不取入参下标，保证「同一集合、不同传入顺序」输出一致。
    return sorted(candidates,
                  key=lambda one: (-one.score, len(one.missing), one.device_id))


def feasible(candidates: Iterable[Candidate]) -> List[Candidate]:
    """只保留能派发的候选（``EXACT`` / ``DEGRADED``），顺序保持不变。"""
    out = []
    for one in candidates:
        if not isinstance(one, Candidate):
            raise TypeError("candidates 的元素必须是 Candidate，收到 %r"
                            % (type(one).__name__,))
        if one.feasible:
            out.append(one)
    return out


# ── 文案渲染（形参固定叫 msg_key）──────────────────────────────

def format_message(msg_key: str, *, lang: str = DEFAULT_LANG, **params: Any) -> str:
    """按 ``I18N_ENTRIES`` 渲染一条用户可见文案。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：本项目已两次踩到
    ``TypeError: got multiple values for argument 'key'``。改名之后，``key``
    可以安全地作为占位符参数出现在 ``**params`` 里，不会与形参撞名。

    ``msg_key`` 或 ``lang`` 不存在时抛 ``KeyError``（调用方编码错误）；
    占位符缺失同样抛 ``KeyError``，不静默留下 ``{xxx}``。
    """
    table = I18N_ENTRIES.get(msg_key)
    if table is None:
        raise KeyError("unknown message key: %r" % (msg_key,))
    template = table.get(lang)
    if template is None:
        raise KeyError("language %r missing for %r" % (lang, msg_key))
    return template.format(**params)


def describe(candidate: Candidate, *, lang: str = DEFAULT_LANG) -> str:
    """把一条候选结论翻成人话（列表项按语种连接符拼接）。

    精确匹配走无占位符词条；其余三态取「最能解释结论的那份清单」：
    先 ``missing``（缺什么），再 ``degraded``（降级什么），最后 ``unknown``
    （哪些还没核实）。``deny`` 策略下未知项已并入 ``missing``，因此同样命中。
    """
    if not isinstance(candidate, Candidate):
        raise TypeError("candidate 必须是 Candidate，收到 %r"
                        % (type(candidate).__name__,))
    key = candidate.message_key
    if candidate.match == MATCH_EXACT:
        return format_message(key, lang=lang)
    items = candidate.missing or candidate.degraded or candidate.unknown
    separator = format_message(_KEY_SEPARATOR, lang=lang)
    return format_message(key, lang=lang, items=separator.join(items))


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*）─────────
#: 本批不改任何语种文件；下表 key 与 ``Candidate.message_key`` 一一对应，
#: 10 预设语种齐全。占位符集合跨语种一致（测试按 ``string.Formatter`` 校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.capability_matrix.reason.no_requirements": {
        "zh": "任务没有声明任何能力需求，任何设备都算完全匹配",
        "en": "The task declares no capability requirement, so every device is an exact match",
        "ja": "タスクは能力要件を宣言していないため、どのデバイスも完全一致と見なされます",
        "ko": "작업이 능력 요구 사항을 선언하지 않았으므로 모든 장치가 완전 일치로 간주됩니다",
        "es": "La tarea no declara ningún requisito de capacidad, por lo que cualquier dispositivo coincide exactamente",
        "fr": "La tâche ne déclare aucune exigence de capacité ; tout appareil correspond exactement",
        "de": "Die Aufgabe deklariert keine Fähigkeitsanforderung, daher gilt jedes Gerät als exakte Übereinstimmung",
        "ru": "Задача не объявляет требований к возможностям, поэтому любое устройство считается полным совпадением",
        "pt": "A tarefa não declara nenhum requisito de capacidade, portanto qualquer dispositivo é uma correspondência exata",
        "zh-TW": "任務沒有宣告任何能力需求，任何裝置都算完全符合",
    },
    "core.capability_matrix.reason.all_satisfied": {
        "zh": "需求全部满足",
        "en": "All requirements are satisfied",
        "ja": "要件はすべて満たされています",
        "ko": "모든 요구 사항이 충족되었습니다",
        "es": "Se cumplen todos los requisitos",
        "fr": "Toutes les exigences sont satisfaites",
        "de": "Alle Anforderungen sind erfüllt",
        "ru": "Все требования выполнены",
        "pt": "Todos os requisitos estão atendidos",
        "zh-TW": "需求全部符合",
    },
    "core.capability_matrix.reason.degraded_capabilities": {
        "zh": "可以执行，但以下能力需降级：{items}",
        "en": "Can run, but these capabilities are degraded: {items}",
        "ja": "実行できますが、次の能力は縮退します：{items}",
        "ko": "실행할 수 있지만 다음 능력은 저하됩니다: {items}",
        "es": "Se puede ejecutar, pero estas capacidades quedan degradadas: {items}",
        "fr": "Exécution possible, mais ces capacités sont dégradées : {items}",
        "de": "Ausführbar, aber diese Fähigkeiten sind eingeschränkt: {items}",
        "ru": "Выполнить можно, но эти возможности будут ограничены: {items}",
        "pt": "Pode executar, mas estas capacidades ficam degradadas: {items}",
        "zh-TW": "可以執行，但以下能力需降級：{items}",
    },
    "core.capability_matrix.reason.missing_capabilities": {
        "zh": "缺少必需能力：{items}",
        "en": "Missing required capabilities: {items}",
        "ja": "必須能力が不足しています：{items}",
        "ko": "필수 능력이 부족합니다: {items}",
        "es": "Faltan capacidades obligatorias: {items}",
        "fr": "Capacités requises manquantes : {items}",
        "de": "Erforderliche Fähigkeiten fehlen: {items}",
        "ru": "Отсутствуют необходимые возможности: {items}",
        "pt": "Faltam capacidades obrigatórias: {items}",
        "zh-TW": "缺少必要能力：{items}",
    },
    "core.capability_matrix.reason.unknown_capabilities": {
        "zh": "以下能力的可用性未知，需人工确认：{items}",
        "en": "Availability is unknown and needs a human decision: {items}",
        "ja": "次の能力の可用性は不明で、人による確認が必要です：{items}",
        "ko": "다음 능력의 가용성을 알 수 없어 사람의 확인이 필요합니다: {items}",
        "es": "Se desconoce la disponibilidad y requiere decisión humana: {items}",
        "fr": "La disponibilité est inconnue et nécessite une décision humaine : {items}",
        "de": "Die Verfügbarkeit ist unbekannt und erfordert eine menschliche Entscheidung: {items}",
        "ru": "Доступность неизвестна и требует решения человека: {items}",
        "pt": "A disponibilidade é desconhecida e exige decisão humana: {items}",
        "zh-TW": "以下能力的可用性未知，需人工確認：{items}",
    },
    "core.capability_matrix.reason.unknown_denied": {
        "zh": "以下能力未知，按「未知即不可用」策略拒绝：{items}",
        "en": "Unknown, rejected under the unknown-means-unavailable policy: {items}",
        "ja": "不明なため「不明＝利用不可」方針で拒否します：{items}",
        "ko": "알 수 없어 '불명=사용 불가' 정책으로 거부합니다: {items}",
        "es": "Desconocidas; se rechazan con la política «desconocido significa no disponible»: {items}",
        "fr": "Inconnues ; rejetées selon la règle « inconnu = indisponible » : {items}",
        "de": "Unbekannt; abgelehnt nach der Regel „unbekannt bedeutet nicht verfügbar“: {items}",
        "ru": "Неизвестно; отклонено по правилу «неизвестно = недоступно»: {items}",
        "pt": "Desconhecidas; rejeitadas pela política «desconhecido significa indisponível»: {items}",
        "zh-TW": "以下能力未知，按「未知即不可用」策略拒絕：{items}",
    },
    "core.capability_matrix.reason.unknown_allowed": {
        "zh": "以下能力未知，按「未知即放行」策略降级执行：{items}",
        "en": "Unknown; proceeding in degraded mode under the unknown-means-allowed policy: {items}",
        "ja": "不明のため「不明＝許可」方針で縮退実行します：{items}",
        "ko": "알 수 없어 '불명=허용' 정책으로 저하 실행합니다: {items}",
        "es": "Desconocidas; se ejecuta en modo degradado con la política «desconocido significa permitido»: {items}",
        "fr": "Inconnues ; exécution dégradée selon la règle « inconnu = autorisé » : {items}",
        "de": "Unbekannt; Ausführung im eingeschränkten Modus nach der Regel „unbekannt bedeutet erlaubt“: {items}",
        "ru": "Неизвестно; выполнение в ограниченном режиме по правилу «неизвестно = разрешено»: {items}",
        "pt": "Desconhecidas; execução degradada pela política «desconhecido significa permitido»: {items}",
        "zh-TW": "以下能力未知，按「未知即放行」策略降級執行：{items}",
    },
    "core.capability_matrix.list_separator": {
        "zh": "、",
        "en": ", ",
        "ja": "、",
        "ko": ", ",
        "es": ", ",
        "fr": ", ",
        "de": ", ",
        "ru": ", ",
        "pt": ", ",
        "zh-TW": "、",
    },
}

# TODO(接入): 由派发侧在转派前调用
#   select(devices, need, unknown_policy=...)，再用 feasible() 过滤不可行项；
#   本模块不新增运行入口、不调用 run_agent、不自行探测设备。
