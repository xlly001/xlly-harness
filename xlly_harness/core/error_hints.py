# -*- coding: utf-8 -*-
"""错误码 -> 可执行建议的规则引擎（纯函数，无 IO、不读时钟、不联网、不打印）。

定位
----
``suggest(code, context)`` 只回答一件事：**拿到这个错误码，下一步能做哪些具体动作**。
它不渲染文案、不写日志、不碰磁盘；把「建议」与「渲染」分开，是为了让调用方
（TUI / CLI / WebUI / 服务端）各自决定怎么展示，也便于单测把每条规则钉死。

三条不可退让的语义
------------------
1. **空话比空列表更糟**。``"请联系管理员"`` / ``"请重试"`` 会让调用方误以为拿到了
   可用建议，实际什么都没解决，还掩盖了「规则表缺这一条」的事实。因此本模块
   **不产出**这类无信息量的句子：命中必须有具体动作（改哪个配置、看哪份日志、
   换哪条命令、避哪个坑）。无匹配就是 ``[]``。
2. **未知码必须与已知码结构可分**。未知码走通用降级项，但该项
   ``unknown_code=True``；已知码一律 ``False``。调用方据此可以把「兜底」与
   「真有规则」分开计数，不会被兜底项掩盖覆盖率缺口。
3. **原文必须留着**。返回的每一项都带 ``raw_message``（来自 ``context``），
   即使没命中任何规则、即使建议只有一条。只回建议而吞掉原文，会让用户在
   求助时无法复述到底发生了什么。

``confidence`` 为什么是枚举
--------------------------
用 ``high`` / ``medium`` / ``low`` 而不是 0~1 浮点：浮点会造出「0.73 命中率」
这类看起来精确、实际上凭感觉的假读数。三档的含义是可以写进文档并向用户解释的：

    high    规则直接对应该错误码的唯一成因，照做即可；
    medium  该码有多个常见成因，此题按最常见处置，可能需要再排查；
    low     只是相关线索或通用降级，信息量有限。

排序与去重
----------
结果先按 ``hint`` 合并 ``evidence``（后者是 ``code`` 列表，升序、去重），再稳定排序：
``confidence`` 降序（high > medium > low），同档按 ``code`` 字典序。因此「两个码给出
同一条建议」只出现一次，且合并后的项不会因为输入顺序不同而漂移。

已知码表
--------
``KNOWN_CODES`` 是模块级常量：错误码 -> 规则列表。加新码只改这张表，不改判定逻辑；
``GROUPS`` 把码归到 ``tools`` / ``session`` / ``budget`` / ``network`` / ``goal`` /
``approval`` 六组，用于 ``codes()`` 与文档索引。表里每个码都有测试覆盖。

同类模块的边界
--------------
本模块与 ``core/retry_policy.py`` 是邻居而非替代：后者回答「还该不该重试、隔多久」，
本模块回答「用户/调用方现在能做什么」。二者都不渲染文案，都只交 ``message_key``。

国际化
------
``I18N_ENTRIES`` 是本模块用到的全部词条（``key -> 十语种``），本批**不修改**任何
i18n 文件；合并后 ``Hint.message_key`` 可直接用 ``t()`` 取文案。占位符跨语种一致，
由测试按 ``string.Formatter`` 解析校验。``hint`` 字段本身是**稳定机器码**
（``tools.permission_denied`` 等），不是待翻译的中文句子——文案一律走词条。

零第三方依赖，纯标准库，四端可跑（本批仅在 Windows 实跑）。
"""
from __future__ import annotations

from collections.abc import Mapping as _MappingABC
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "CONFIDENCE_HIGH", "CONFIDENCE_MEDIUM", "CONFIDENCE_LOW",
    "CONFIDENCE_ORDER", "CONFIDENCE_LEVELS",
    "GROUP_TOOLS", "GROUP_SESSION", "GROUP_BUDGET", "GROUP_NETWORK",
    "GROUP_GOAL", "GROUP_APPROVAL", "GROUP_OTHER",
    "KNOWN_CODES", "GROUPS", "I18N_ENTRIES",
    "Hint", "suggest", "codes", "groups",
]

# ── confidence：枚举值 + 可排序权重（权重不进返回结构）────────────
CONFIDENCE_HIGH = "high"
CONFIDENCE_MEDIUM = "medium"
CONFIDENCE_LOW = "low"
CONFIDENCE_LEVELS = (CONFIDENCE_HIGH, CONFIDENCE_MEDIUM, CONFIDENCE_LOW)
#: 数值只用于排序；对外一律是枚举字符串，避免「0.8 分」这种假精度。
CONFIDENCE_ORDER = {
    CONFIDENCE_HIGH: 3,
    CONFIDENCE_MEDIUM: 2,
    CONFIDENCE_LOW: 1,
}

# ── 分组：只用于索引，不参与判定 ──────────────────────────────
GROUP_TOOLS = "tools"
GROUP_SESSION = "session"
GROUP_BUDGET = "budget"
GROUP_NETWORK = "network"
GROUP_GOAL = "goal"
GROUP_APPROVAL = "approval"
GROUP_OTHER = "other"


@dataclass(frozen=True)
class Hint:
    """一条建议。

    ``hint``        稳定机器码（不是中文句子），与 ``I18N_ENTRIES`` 的 key 一一对应；
    ``confidence``  枚举 ``high`` / ``medium`` / ``low``；
    ``evidence``    触发这条建议的错误码列表（升序、去重，``code`` 字段是其副本）；
    ``code``        本条规则的**主码**（输入码或其规范化形式），单码断言用它；
    ``raw_message`` 调用方传入的原始错误信息（未命中时也保留，绝不被吞掉）；
    ``unknown_code`` 是否由「未知码」通用降级项产出。
    """

    hint: str
    confidence: str
    evidence: Tuple[str, ...] = ()
    code: str = ""
    raw_message: str = ""
    unknown_code: bool = False

    @property
    def message_key(self) -> str:
        """i18n 词条 key（本模块不负责翻译）。"""
        return self.hint

    @property
    def message_params(self) -> Dict[str, str]:
        """词条占位符取值；目前只有 ``{code}``，跨语种同名同义。"""
        return {"code": self.code}

    def to_dict(self) -> Dict[str, Any]:
        """扁平化，便于日志/事件序列化（新对象，不含引用）。"""
        return {
            "hint": self.hint,
            "confidence": self.confidence,
            "evidence": list(self.evidence),
            "code": self.code,
            "raw_message": self.raw_message,
            "unknown_code": self.unknown_code,
        }


def _as_str(value: Any, default: str = "") -> str:
    """边界归一：极端对象的 ``__str__`` 也可能抛错，不能让建议引擎带崩调用方。"""
    if isinstance(value, str):
        return value
    if value is None:
        return default
    try:
        return str(value)
    except Exception:  # noqa: BLE001 - 建议引擎不允许因入参对象而炸
        return default


def normalize_code(value: Any) -> str:
    """错误码归一：小写、去空白、连字符/空格转下划线。

    ``"APPROVAL-Timeout"`` 与 ``" approval timeout "`` 都归一为
    ``approval_timeout``；非字符串/非整数（``None``、列表、映射等）一律返回空串，
    由 ``suggest`` 判为未命中（返回 ``[]``），而不是伪装成「未知码」。
    """
    if isinstance(value, str):
        text = value.strip().lower()
    elif isinstance(value, int) and not isinstance(value, bool):
        text = str(value)
    else:
        return ""
    if not text:
        return ""
    text = text.replace("-", "_").replace(" ", "_")
    while "__" in text:
        text = text.replace("__", "_")
    return text.strip("_")


# ── 已知码表：code -> ((hint_key, confidence), ...) ────────────────
# 只放「拿到码就能立刻做的动作」；每条都必须是可执行命令/可改的配置键/
# 可查的具体文件，禁止「请联系管理员」「请重试」这类无动作句。
# 新码只加这里，判定逻辑不动；同一码可以给多条（按 confidence 排序）。
_RULES: Dict[str, Tuple[Tuple[str, str], ...]] = {
    # tools
    "tool_not_found": (
        ("tools.not_found.list_registry", CONFIDENCE_HIGH),
        ("tools.not_found.alias_lookup", CONFIDENCE_MEDIUM),
    ),
    "tool_timeout": (
        ("tools.timeout.narrow_scope", CONFIDENCE_HIGH),
        ("tools.timeout.check_child_process", CONFIDENCE_MEDIUM),
    ),
    "tool_permission_denied": (
        ("tools.permission.request_approval", CONFIDENCE_HIGH),
        ("tools.permission.check_mode_switch", CONFIDENCE_MEDIUM),
    ),
    "tool_invalid_args": (
        ("tools.args.check_schema", CONFIDENCE_HIGH),
    ),
    "tool_output_too_large": (
        ("tools.output.write_file_instead", CONFIDENCE_HIGH),
        ("tools.output.raise_cap_config", CONFIDENCE_LOW),
    ),
    "tool_unavailable_in_mode": (
        ("tools.mode.switch_or_request", CONFIDENCE_HIGH),
    ),
    # session / snapshot
    "session_not_found": (
        ("session.not_found.list_sessions", CONFIDENCE_HIGH),
    ),
    "session_busy": (
        ("session.busy.wait_or_spawn_new", CONFIDENCE_MEDIUM),
    ),
    "session_epoch_fenced": (
        ("session.epoch.reload_snapshot", CONFIDENCE_HIGH),
        ("session.epoch.check_device_binding", CONFIDENCE_MEDIUM),
    ),
    "session_cancelled": (
        ("session.cancelled.spawn_new_session", CONFIDENCE_HIGH),
    ),
    "snapshot_corrupt": (
        ("snapshot.corrupt.inspect_quarantine", CONFIDENCE_HIGH),
        ("snapshot.corrupt.restore_backup", CONFIDENCE_MEDIUM),
    ),
    "snapshot_write_failed": (
        ("snapshot.write.check_disk_quota", CONFIDENCE_HIGH),
        ("snapshot.write.check_removable_media", CONFIDENCE_MEDIUM),
    ),
    # budget / quota
    "budget_exceeded": (
        ("budget.exceeded.raise_task_budget", CONFIDENCE_HIGH),
        ("budget.exceeded.split_task", CONFIDENCE_MEDIUM),
    ),
    "budget_price_missing": (
        ("budget.price.set_model_price", CONFIDENCE_HIGH),
    ),
    "resource_quota_exceeded": (
        ("budget.quota.free_slots", CONFIDENCE_HIGH),
    ),
    # network / agents_lang
    "peer_unreachable": (
        ("network.peer.check_listener", CONFIDENCE_HIGH),
        ("network.peer.check_firewall", CONFIDENCE_MEDIUM),
    ),
    "tls_fingerprint_mismatch": (
        ("network.tls.resync_fingerprint", CONFIDENCE_HIGH),
    ),
    "hmac_invalid": (
        ("network.hmac.check_shared_secret", CONFIDENCE_HIGH),
    ),
    "rate_limited": (
        ("network.rate.honor_retry_after", CONFIDENCE_MEDIUM),
    ),
    # goal_mode
    "goal_evidence_missing": (
        ("goal.evidence.attach_artifact", CONFIDENCE_HIGH),
    ),
    "goal_step_unverified": (
        ("goal.step.record_command_exit", CONFIDENCE_HIGH),
    ),
    "goal_state_illegal": (
        ("goal.state.read_legal_transitions", CONFIDENCE_HIGH),
    ),
    # approval
    "approval_timeout": (
        ("approval.timeout.raise_wait", CONFIDENCE_MEDIUM),
        ("approval.timeout.set_auto_policy", CONFIDENCE_LOW),
        # 与 approval_denied 共用：两条码同时出现时合并成一条（见 suggest 去重）。
        ("approval.denied.review_policy_rules", CONFIDENCE_LOW),
    ),
    "approval_denied": (
        ("approval.denied.review_policy_rules", CONFIDENCE_HIGH),
    ),
    # config / deps
    "config_invalid": (
        ("config.invalid.run_validator", CONFIDENCE_HIGH),
    ),
    "optional_dependency_missing": (
        ("dependency.missing.enable_optional", CONFIDENCE_HIGH),
    ),
}

#: 未知码的通用降级项：结构上必须与已知项可分（``unknown_code=True``）。
_UNKNOWN_HINT = "error.unknown.collect_and_register"
_UNKNOWN_CONFIDENCE = CONFIDENCE_LOW

#: 别名：历史/外部系统叫法 -> 本模块规范码。只做归一，不复制规则。
_ALIASES: Dict[str, str] = {
    "tool_not_found_error": "tool_not_found",
    "permission_denied": "tool_permission_denied",
    "snapshot_corrupt_error": "snapshot_corrupt",
    "epoch_fenced": "session_epoch_fenced",
    "quota_exceeded": "resource_quota_exceeded",
    "budget_price_not_set": "budget_price_missing",
    "peer_down": "peer_unreachable",
    "tls_pin_mismatch": "tls_fingerprint_mismatch",
    "signature_invalid": "hmac_invalid",
    "config_invalid_value": "config_invalid",
}

#: 码 -> 分组（``groups()`` 与文档索引用；判定不依赖分组）。
GROUPS: Dict[str, str] = {
    "tool_not_found": GROUP_TOOLS,
    "tool_timeout": GROUP_TOOLS,
    "tool_permission_denied": GROUP_TOOLS,
    "tool_invalid_args": GROUP_TOOLS,
    "tool_output_too_large": GROUP_TOOLS,
    "tool_unavailable_in_mode": GROUP_TOOLS,
    "session_not_found": GROUP_SESSION,
    "session_busy": GROUP_SESSION,
    "session_epoch_fenced": GROUP_SESSION,
    "session_cancelled": GROUP_SESSION,
    "snapshot_corrupt": GROUP_SESSION,
    "snapshot_write_failed": GROUP_SESSION,
    "budget_exceeded": GROUP_BUDGET,
    "budget_price_missing": GROUP_BUDGET,
    "resource_quota_exceeded": GROUP_BUDGET,
    "peer_unreachable": GROUP_NETWORK,
    "tls_fingerprint_mismatch": GROUP_NETWORK,
    "hmac_invalid": GROUP_NETWORK,
    "rate_limited": GROUP_NETWORK,
    "goal_evidence_missing": GROUP_GOAL,
    "goal_step_unverified": GROUP_GOAL,
    "goal_state_illegal": GROUP_GOAL,
    "approval_timeout": GROUP_APPROVAL,
    "approval_denied": GROUP_APPROVAL,
    "config_invalid": GROUP_OTHER,
    "optional_dependency_missing": GROUP_OTHER,
}

#: 对外只读视图：码 -> 规则元组（值不可变，调用方改不动模块内部状态）。
KNOWN_CODES: Dict[str, Tuple[Tuple[str, str], ...]] = dict(_RULES)


# ── 入参读取：只在边界做，内部不再防御 ────────────────────────
def _raw_message(context: Any) -> str:
    """从 context 里取出原始错误信息；取不到就是空串，绝不丢弃已有文本。"""
    if isinstance(context, str):
        return context
    if not isinstance(context, _MappingABC):
        return ""
    for key in ("message", "raw_message", "error", "detail"):
        value = context.get(key)
        if isinstance(value, str):
            if value.strip():
                return value
        elif value is not None:
            text = _as_str(value, "")
            if text:
                return text
    return ""


def _collect_codes(code: Any, context: Any) -> List[str]:
    """归一主码与 ``context["codes"]``（关联码，如一次链式失败的多个环节）。"""
    out: List[str] = []
    seen = set()

    def push(value: Any) -> None:
        norm = normalize_code(value)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)

    push(code)
    if isinstance(context, _MappingABC):
        extra = context.get("codes")
        if isinstance(extra, (list, tuple, set, frozenset)):
            for value in extra:
                push(value)
    return out


def _unknown_hint(raw_codes: List[str], raw_message: str) -> Hint:
    """未知码的通用降级项：带``unknown_code=True``，与已知项在结构上可分。"""
    return Hint(
        hint=_UNKNOWN_HINT,
        confidence=_UNKNOWN_CONFIDENCE,
        evidence=tuple(sorted(set(raw_codes))),
        code=raw_codes[0],
        raw_message=raw_message,
        unknown_code=True,
    )


def suggest(code: Any, context: Any = None) -> List[Hint]:
    """按错误码给出可执行建议；无匹配返回 ``[]``（不返回空话）。

    参数
    ----
    code    : 错误码，任意类型；内部归一（大小写/连字符/空格）后查表。
    context : 可选。字符串视为原始错误信息；映射支持三个键：
              ``message`` / ``raw_message`` / ``error``（取其一作为原文）、
              ``codes``（关联码列表，与主码一起合并去重）。

    返回
    ----
    ``Hint`` 列表。规则：
      · 每个 ``hint`` 只出现一次，多个码命中同一条建议时合并进 ``evidence``；
      · ``confidence`` 降序（high > medium > low），同档按 ``code`` 字典序，
        再同则按 ``hint`` 字典序，保证同一输入永远同一顺序；
      · 只有**所有**码都查不到时，才返回一条 ``unknown_code=True`` 的降级项；
        已知码与未知码混合时只返回已知码的建议（降级项不混进已知结果）；
      · 每一项都带 ``raw_message``，原文永不丢失。

    本函数无 IO、不读时钟、不联网、不打印；不修改传入的 ``context``。
    """
    raw = _raw_message(context)
    input_codes = _collect_codes(code, context)
    if not input_codes:
        return []

    merged: Dict[str, Dict[str, Any]] = {}
    matched = 0
    for item in input_codes:
        canonical = _ALIASES.get(item, item)
        rules = _RULES.get(canonical)
        if not rules:
            continue
        matched += 1
        for hint_key, confidence in rules:
            slot = merged.get(hint_key)
            if slot is None:
                merged[hint_key] = {"confidence": confidence,
                                    "codes": {canonical}}
                continue
            if CONFIDENCE_ORDER[confidence] > CONFIDENCE_ORDER[slot["confidence"]]:
                slot["confidence"] = confidence
            slot["codes"].add(canonical)

    if not matched:
        return [_unknown_hint(input_codes, raw)]

    out: List[Hint] = []
    for hint_key, slot in merged.items():
        codes = tuple(sorted(slot["codes"]))
        out.append(Hint(
            hint=hint_key,
            confidence=slot["confidence"],
            evidence=codes,
            code=codes[0],
            raw_message=raw,
            unknown_code=False,
        ))
    out.sort(key=lambda h: (-CONFIDENCE_ORDER[h.confidence], h.code, h.hint))
    return out


def codes(group: Optional[str] = None) -> List[str]:
    """已知码清单（字典序）；给 ``group`` 时只返回该组的码。"""
    if group is None:
        return sorted(_RULES)
    return sorted(code for code in _RULES if GROUPS.get(code) == group)


def groups() -> Dict[str, str]:
    """码 -> 分组 的副本（调用方改副本不影响模块）。"""
    return dict(GROUPS)


# ── 词条块（待并入 i18n_data/*.py；本批不改任何 i18n 文件）────────
#: ``hint`` 字段直接等于下表 key；十语种齐全，占位符跨语种一致。
#: 文案纪律：每条都必须给出**具体动作**（命令 / 配置键 / 文件 / 判定点），
#: 不允许出现「联系管理员」「请重试」这类无信息量的话术。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "tools.not_found.list_registry": {
        "zh": "调用前先用工具清单核对名称：`python -m xlly_harness.tools.manifest` 列出全部已注册工具名",
        "en": "Check the tool name against the registry first: run `python -m xlly_harness.tools.manifest` to list every registered tool",
        "ja": "呼び出し前に登録済みツール名を確認してください：`python -m xlly_harness.tools.manifest` で全ツール名を一覧できます",
        "ko": "호출 전에 등록된 도구 이름을 확인하십시오: `python -m xlly_harness.tools.manifest` 로 전체 도구 목록을 볼 수 있습니다",
        "es": "Verifique el nombre contra el registro antes de llamar: `python -m xlly_harness.tools.manifest` lista todas las herramientas registradas",
        "fr": "Vérifiez le nom dans le registre avant l'appel : `python -m xlly_harness.tools.manifest` liste tous les outils enregistrés",
        "de": "Prüfen Sie den Namen vor dem Aufruf im Register: `python -m xlly_harness.tools.manifest` listet alle registrierten Werkzeuge",
        "ru": "Сверьте имя с реестром перед вызовом: `python -m xlly_harness.tools.manifest` выводит все зарегистрированные инструменты",
        "pt": "Confira o nome no registro antes da chamada: `python -m xlly_harness.tools.manifest` lista todas as ferramentas registradas",
        "zh-TW": "呼叫前先用工具清單核對名稱：`python -m xlly_harness.tools.manifest` 列出全部已註冊工具名",
    },
    "tools.not_found.alias_lookup": {
        "zh": "名称可能来自别名：在 `tools/manifest.json` 里按 `aliases` 字段搜索，找到后改用规范名",
        "en": "The name may be an alias: search the `aliases` field in `tools/manifest.json`, then call the canonical name",
        "ja": "別名の可能性があります：`tools/manifest.json` の `aliases` を検索し、正規名で呼び直してください",
        "ko": "별칭일 수 있습니다: `tools/manifest.json` 의 `aliases` 필드에서 검색한 뒤 정식 이름으로 호출하십시오",
        "es": "Puede ser un alias: busque en el campo `aliases` de `tools/manifest.json` y use el nombre canónico",
        "fr": "Il s'agit peut-être d'un alias : cherchez dans le champ `aliases` de `tools/manifest.json`, puis utilisez le nom canonique",
        "de": "Möglicherweise ein Alias: Suchen Sie im Feld `aliases` in `tools/manifest.json` und rufen Sie den kanonischen Namen auf",
        "ru": "Возможно, это псевдоним: найдите его в поле `aliases` файла `tools/manifest.json` и вызовите каноническое имя",
        "pt": "Pode ser um alias: procure no campo `aliases` de `tools/manifest.json` e use o nome canônico",
        "zh-TW": "名稱可能來自別名：在 `tools/manifest.json` 的 `aliases` 欄位搜尋，找到後改用正式名稱",
    },
    "tools.timeout.narrow_scope": {
        "zh": "缩小单次调用范围（限定目录或文件数）后重发；超时多由全盘扫描触发，可先在 `run_shell` 里加路径过滤",
        "en": "Narrow the call scope (restrict directories or file count) and resend; full-disk scans are the usual cause, so add a path filter to `run_shell`",
        "ja": "1 回の範囲を狭めて（ディレクトリやファイル数を限定）再実行してください。全体走査が主因なので `run_shell` にパス絞り込みを追加します",
        "ko": "한 번의 범위를 좁혀(디렉터리·파일 수 제한) 다시 실행하십시오. 전체 검색이 주원인이므로 `run_shell` 에 경로 필터를 추가하십시오",
        "es": "Reduzca el alcance de la llamada (limite directorios o número de archivos) y reintente; el escaneo completo suele ser la causa, añada un filtro de rutas a `run_shell`",
        "fr": "Réduisez la portée de l'appel (dossiers ou nombre de fichiers) puis relancez ; un balayage complet est la cause habituelle, ajoutez un filtre de chemin à `run_shell`",
        "de": "Verkleinern Sie den Aufrufbereich (Verzeichnisse oder Dateizahl begrenzen) und starten Sie erneut; ein Vollscan ist die übliche Ursache, ergänzen Sie einen Pfadfilter in `run_shell`",
        "ru": "Сузьте область вызова (ограничьте каталоги или число файлов) и повторите; обычно виновато сканирование всего диска — добавьте фильтр путей в `run_shell`",
        "pt": "Reduza o escopo da chamada (limite diretórios ou número de arquivos) e repita; varreduras completas são a causa comum, adicione filtro de caminho em `run_shell`",
        "zh-TW": "縮小單次呼叫範圍（限定目錄或檔案數）後重送；逾時多由全盤掃描觸發，可先在 `run_shell` 加路徑過濾",
    },
    "tools.timeout.check_child_process": {
        "zh": "确认子进程是否还活着：`tasklist /FI \"IMAGENAME eq python.exe\"`（Linux/macOS 用 `ps -ef | grep`），僵尸进程要先 `taskkill /T /F` 再重发",
        "en": "Check whether the child process is still alive: `tasklist /FI \"IMAGENAME eq python.exe\"` (`ps -ef | grep` on Linux/macOS); kill zombies with `taskkill /T /F` before resending",
        "ja": "子プロセスの生存を確認してください：`tasklist /FI \"IMAGENAME eq python.exe\"`（Linux/macOS は `ps -ef | grep`）。ゾンビは `taskkill /T /F` で終了させてから再実行します",
        "ko": "자식 프로세스 생존 여부를 확인하십시오: `tasklist /FI \"IMAGENAME eq python.exe\"` (Linux/macOS는 `ps -ef | grep`). 좀비 프로세스는 `taskkill /T /F` 로 정리한 뒤 다시 실행하십시오",
        "es": "Compruebe si el proceso hijo sigue activo: `tasklist /FI \"IMAGENAME eq python.exe\"` (`ps -ef | grep` en Linux/macOS); mate los zombis con `taskkill /T /F` antes de reintentar",
        "fr": "Vérifiez si le processus enfant est encore actif : `tasklist /FI \"IMAGENAME eq python.exe\"` (`ps -ef | grep` sous Linux/macOS) ; tuez les zombies avec `taskkill /T /F` avant de relancer",
        "de": "Prüfen Sie, ob der Kindprozess noch läuft: `tasklist /FI \"IMAGENAME eq python.exe\"` (Linux/macOS: `ps -ef | grep`); Zombies vor dem erneuten Senden mit `taskkill /T /F` beenden",
        "ru": "Проверьте, жив ли дочерний процесс: `tasklist /FI \"IMAGENAME eq python.exe\"` (`ps -ef | grep` в Linux/macOS); зомби завершите через `taskkill /T /F`, затем повторите",
        "pt": "Verifique se o processo filho ainda está ativo: `tasklist /FI \"IMAGENAME eq python.exe\"` (`ps -ef | grep` no Linux/macOS); encerre zumbis com `taskkill /T /F` antes de repetir",
        "zh-TW": "確認子行程是否還活著：`tasklist /FI \"IMAGENAME eq python.exe\"`（Linux/macOS 用 `ps -ef | grep`），殭屍行程要先 `taskkill /T /F` 再重送",
    },
    "tools.permission.request_approval": {
        "zh": "本次调用被审批链拒绝：走正常审批入口重新提交，`safety/permission.py` 会记录审批者与理由",
        "en": "The approval chain rejected this call: resubmit through the normal approval entry; `safety/permission.py` records the approver and reason",
        "ja": "承認チェーンで拒否されました：通常の承認入口から再申請してください。`safety/permission.py` に承認者と理由が記録されます",
        "ko": "승인 체인에서 거부되었습니다: 정상 승인 경로로 다시 제출하십시오. `safety/permission.py` 에 승인자와 사유가 기록됩니다",
        "es": "La cadena de aprobación rechazó la llamada: vuelva a enviarla por el canal de aprobación; `safety/permission.py` registra aprobador y motivo",
        "fr": "La chaîne d'approbation a refusé l'appel : soumettez-le à nouveau via l'entrée d'approbation ; `safety/permission.py` enregistre l'approbateur et le motif",
        "de": "Die Freigabekette hat den Aufruf abgelehnt: reichen Sie ihn über den regulären Freigabeweg erneut ein; `safety/permission.py` protokolliert Freigeber und Grund",
        "ru": "Цепочка согласования отклонила вызов: отправьте его повторно через штатный вход согласования; `safety/permission.py` фиксирует согласующего и причину",
        "pt": "A cadeia de aprovação rejeitou a chamada: reenvie pela entrada normal de aprovação; `safety/permission.py` registra aprovador e motivo",
        "zh-TW": "本次呼叫被審批鏈拒絕：走正常審批入口重新提交，`safety/permission.py` 會記錄審批者與理由",
    },
    "tools.permission.check_mode_switch": {
        "zh": "当前模式可能不允许写操作：用 `/mode` 查看模式，需要写入时切到 plan 之外的执行模式再试",
        "en": "The current mode may forbid writes: run `/mode` to inspect it and switch out of plan mode before retrying a write",
        "ja": "現在のモードが書き込みを禁止している可能性があります：`/mode` で確認し、plan 以外の実行モードに切り替えてから再試行してください",
        "ko": "현재 모드가 쓰기를 금지할 수 있습니다: `/mode` 로 확인하고 plan 이외의 실행 모드로 전환한 뒤 다시 시도하십시오",
        "es": "El modo actual puede prohibir escrituras: ejecute `/mode`, salga del modo plan y vuelva a intentar la escritura",
        "fr": "Le mode actuel interdit peut-être l'écriture : lancez `/mode`, quittez le mode plan, puis réessayez l'écriture",
        "de": "Der aktuelle Modus erlaubt möglicherweise keine Schreibzugriffe: `/mode` prüfen und vor dem erneuten Schreiben aus dem Plan-Modus wechseln",
        "ru": "Текущий режим может запрещать запись: выполните `/mode`, выйдите из режима plan и повторите запись",
        "pt": "O modo atual pode proibir escrita: execute `/mode`, saia do modo plan e repita a escrita",
        "zh-TW": "目前模式可能不允許寫入：用 `/mode` 查看模式，需要寫入時切到 plan 以外的執行模式再試",
    },
    "tools.args.check_schema": {
        "zh": "按工具 schema 逐字段核对参数名与类型：`tools/manifest.json` 的 `parameters` 是唯一权威定义",
        "en": "Validate each argument name and type against the tool schema: `parameters` in `tools/manifest.json` is the only authoritative definition",
        "ja": "ツール schema に沿って引数名と型を確認してください：`tools/manifest.json` の `parameters` が唯一の定義です",
        "ko": "도구 schema 에 맞춰 인자 이름과 형식을 확인하십시오: `tools/manifest.json` 의 `parameters` 가 유일한 정의입니다",
        "es": "Valide nombre y tipo de cada argumento con el schema: `parameters` en `tools/manifest.json` es la única definición autorizada",
        "fr": "Validez le nom et le type de chaque argument selon le schema : `parameters` dans `tools/manifest.json` est la seule définition de référence",
        "de": "Prüfen Sie Argumentnamen und -typen am Tool-Schema: `parameters` in `tools/manifest.json` ist die einzige verbindliche Definition",
        "ru": "Сверьте имена и типы аргументов со схемой инструмента: `parameters` в `tools/manifest.json` — единственное авторитетное определение",
        "pt": "Valide nome e tipo de cada argumento pelo schema: `parameters` em `tools/manifest.json` é a única definição autoritativa",
        "zh-TW": "依工具 schema 逐欄位核對參數名與型別：`tools/manifest.json` 的 `parameters` 是唯一權威定義",
    },
    "tools.output.write_file_instead": {
        "zh": "结果超限：把输出重定向到文件（`run_shell` 用 `> 路径`），再用 `read_file` 分段读，不会截断",
        "en": "Output exceeds the cap: redirect it to a file (`> path` in `run_shell`) and read it back in chunks with `read_file` to avoid truncation",
        "ja": "出力が上限超過です：ファイルへリダイレクトし（`run_shell` なら `> パス`）、`read_file` で分割して読むと切り捨てられません",
        "ko": "출력이 한도를 초과했습니다: 파일로 리다이렉트하고(`run_shell` 은 `> 경로`) `read_file` 로 나눠 읽으면 잘리지 않습니다",
        "es": "La salida supera el límite: rediríjala a un archivo (`> ruta` en `run_shell`) y léala por partes con `read_file`",
        "fr": "La sortie dépasse la limite : redirigez-la vers un fichier (`> chemin` dans `run_shell`) et lisez-la par blocs avec `read_file`",
        "de": "Ausgabe über dem Limit: in eine Datei umleiten (`> Pfad` in `run_shell`) und mit `read_file` abschnittsweise lesen",
        "ru": "Вывод превышает лимит: перенаправьте его в файл (`> путь` в `run_shell`) и читайте частями через `read_file`",
        "pt": "A saída excede o limite: redirecione para um arquivo (`> caminho` em `run_shell`) e leia em partes com `read_file`",
        "zh-TW": "結果超限：把輸出重導到檔案（`run_shell` 用 `> 路徑`），再用 `read_file` 分段讀，不會被截斷",
    },
    "tools.output.raise_cap_config": {
        "zh": "确需更大输出时改配置项 `TOOL_OUTPUT_MAX_BYTES`（`config.py` 读取），改大前先确认内存与终端承受度",
        "en": "If a larger cap is truly required, raise `TOOL_OUTPUT_MAX_BYTES` (read by `config.py`), after confirming memory and terminal limits",
        "ja": "本当に大きな出力が必要な場合のみ `TOOL_OUTPUT_MAX_BYTES`（`config.py` が読む）を引き上げてください。メモリと端末の上限を確認してからにします",
        "ko": "정말 더 큰 출력이 필요할 때만 `TOOL_OUTPUT_MAX_BYTES`(`config.py` 가 읽음)를 올리십시오. 메모리와 터미널 한도를 먼저 확인하십시오",
        "es": "Si de verdad necesita más salida, suba `TOOL_OUTPUT_MAX_BYTES` (lo lee `config.py`), tras confirmar los límites de memoria y terminal",
        "fr": "Si un plafond plus élevé est réellement nécessaire, augmentez `TOOL_OUTPUT_MAX_BYTES` (lu par `config.py`) après avoir vérifié mémoire et terminal",
        "de": "Nur wenn wirklich mehr Ausgabe nötig ist, erhöhen Sie `TOOL_OUTPUT_MAX_BYTES` (gelesen von `config.py`) — vorher Speicher- und Terminalgrenzen prüfen",
        "ru": "Если действительно нужен больший объём, увеличьте `TOOL_OUTPUT_MAX_BYTES` (читается в `config.py`), предварительно проверив память и терминал",
        "pt": "Se realmente precisar de mais saída, aumente `TOOL_OUTPUT_MAX_BYTES` (lido por `config.py`), após confirmar limites de memória e terminal",
        "zh-TW": "確需更大輸出時改設定項 `TOOL_OUTPUT_MAX_BYTES`（`config.py` 讀取），改大前先確認記憶體與終端承受度",
    },
    "tools.mode.switch_or_request": {
        "zh": "该工具在当前模式不可用：用 `/mode` 切到允许它的模式，或把任务拆成当前模式可完成的步骤",
        "en": "This tool is unavailable in the current mode: use `/mode` to switch to one that allows it, or split the task into steps the current mode supports",
        "ja": "このツールは現在のモードでは使えません：`/mode` で許可されるモードに切り替えるか、現在のモードで可能な手順に分割してください",
        "ko": "이 도구는 현재 모드에서 사용할 수 없습니다: `/mode` 로 허용되는 모드로 바꾸거나 현재 모드에서 가능한 단계로 나누십시오",
        "es": "La herramienta no está disponible en el modo actual: use `/mode` para cambiar a uno que la permita o divida la tarea en pasos válidos",
        "fr": "Cet outil est indisponible dans le mode courant : utilisez `/mode` pour passer à un mode qui l'autorise, ou découpez la tâche en étapes compatibles",
        "de": "Dieses Werkzeug ist im aktuellen Modus nicht verfügbar: mit `/mode` in einen erlaubenden Modus wechseln oder die Aufgabe in passende Schritte teilen",
        "ru": "Инструмент недоступен в текущем режиме: переключитесь через `/mode` на разрешающий режим или разбейте задачу на допустимые шаги",
        "pt": "A ferramenta não está disponível no modo atual: use `/mode` para alternar para um modo que a permita ou divida a tarefa em etapas válidas",
        "zh-TW": "該工具在目前模式不可用：用 `/mode` 切到允許它的模式，或把任務拆成目前模式可完成的步驟",
    },
    "session.not_found.list_sessions": {
        "zh": "会话 id 不存在：先 `xlly sessions --json` 列出真实 id，恢复时用其中的 `session_id`，不要手工拼写",
        "en": "Unknown session id: run `xlly sessions --json` to list real ids and reuse its `session_id` verbatim instead of typing one",
        "ja": "セッション id が存在しません：`xlly sessions --json` で実際の id を一覧し、その `session_id` をそのまま使ってください",
        "ko": "세션 id 가 없습니다: `xlly sessions --json` 으로 실제 id 를 확인하고 그 `session_id` 를 그대로 사용하십시오",
        "es": "El id de sesión no existe: ejecute `xlly sessions --json`, use el `session_id` listado en lugar de escribirlo a mano",
        "fr": "Id de session inconnu : lancez `xlly sessions --json` et réutilisez le `session_id` listé, sans le retaper",
        "de": "Unbekannte Sitzungs-ID: `xlly sessions --json` listet echte IDs; übernehmen Sie die `session_id` unverändert",
        "ru": "Идентификатор сессии не найден: выполните `xlly sessions --json` и используйте `session_id` из списка, не набирая вручную",
        "pt": "Id de sessão inexistente: execute `xlly sessions --json` e reutilize o `session_id` listado, sem digitar à mão",
        "zh-TW": "會話 id 不存在：先 `xlly sessions --json` 列出真實 id，恢復時用其中的 `session_id`，不要手動拼寫",
    },
    "session.busy.wait_or_spawn_new": {
        "zh": "同一会话已有任务在跑：等当前回合结束，或 `xlly run --new` 起独立会话，别并行写同一份快照",
        "en": "This session already has a running task: wait for the current turn, or start an isolated session with `xlly run --new` instead of sharing one snapshot",
        "ja": "同じセッションでタスクが実行中です：現在のターン終了を待つか、`xlly run --new` で独立セッションを起動してください（同一スナップショットの並行書き込みは不可）",
        "ko": "같은 세션에 실행 중인 작업이 있습니다: 현재 턴이 끝나기를 기다리거나 `xlly run --new` 로 별도 세션을 시작하십시오(같은 스냅샷 병렬 쓰기 금지)",
        "es": "La sesión ya tiene una tarea en curso: espere el turno actual o inicie una sesión aislada con `xlly run --new` en vez de compartir el snapshot",
        "fr": "Une tâche tourne déjà dans cette session : attendez la fin du tour ou lancez une session isolée avec `xlly run --new`, sans partager le snapshot",
        "de": "In dieser Sitzung läuft bereits eine Aufgabe: warten Sie den laufenden Turn ab oder starten Sie mit `xlly run --new` eine eigene Sitzung statt denselben Snapshot zu teilen",
        "ru": "В сессии уже выполняется задача: дождитесь текущего хода или запустите отдельную сессию через `xlly run --new`, не деля один снимок",
        "pt": "A sessão já tem uma tarefa em execução: aguarde o turno atual ou inicie uma sessão isolada com `xlly run --new` em vez de compartilhar o snapshot",
        "zh-TW": "同一會話已有任務在跑：等目前回合結束，或 `xlly run --new` 起獨立會話，別並行寫同一份快照",
    },
    "session.epoch.reload_snapshot": {
        "zh": "本机代数已落后于盘上快照：先重新加载盘上快照（`xlly sessions restore`），再基于新代数重做这一步",
        "en": "Your epoch is behind the snapshot on disk: reload it first (`xlly sessions restore`), then redo this step on the new epoch",
        "ja": "ローカルの世代がディスク上のスナップショットより古いです：まず再読み込み（`xlly sessions restore`）し、新しい世代でこの手順をやり直してください",
        "ko": "로컬 세대가 디스크 스냅샷보다 뒤처졌습니다: 먼저 다시 로드(`xlly sessions restore`)한 뒤 새 세대로 이 단계를 재수행하십시오",
        "es": "Su época está por detrás del snapshot en disco: recárguelo (`xlly sessions restore`) y rehaga este paso con la nueva época",
        "fr": "Votre époque est en retard sur le snapshot disque : rechargez-le (`xlly sessions restore`) puis refaites cette étape sur la nouvelle époque",
        "de": "Ihre Epoche ist älter als der Snapshot auf der Platte: laden Sie ihn neu (`xlly sessions restore`) und wiederholen Sie den Schritt mit der neuen Epoche",
        "ru": "Ваша эпоха отстаёт от снимка на диске: перезагрузите его (`xlly sessions restore`) и повторите шаг на новой эпохе",
        "pt": "Sua época está atrás do snapshot em disco: recarregue-o (`xlly sessions restore`) e refaça esta etapa na nova época",
        "zh-TW": "本機世代已落後於盤上快照：先重新載入盤上快照（`xlly sessions restore`），再基於新世代重做這一步",
    },
    "session.epoch.check_device_binding": {
        "zh": "快照可能被另一台设备占用：查 `session.json` 的 `device` 字段，确认绑定设备后再决定接管还是另起会话",
        "en": "Another device may hold the snapshot: inspect the `device` field in `session.json` and decide whether to take over or start a new session",
        "ja": "スナップショットが別端末に占有されている可能性があります：`session.json` の `device` を確認し、引き継ぐか新規セッションにするか決めてください",
        "ko": "스냅샷을 다른 기기가 점유 중일 수 있습니다: `session.json` 의 `device` 필드를 확인한 뒤 인수할지 새 세션을 만들지 결정하십시오",
        "es": "Puede que otro dispositivo tenga el snapshot: revise el campo `device` de `session.json` y decida si asumirlo o abrir otra sesión",
        "fr": "Un autre appareil détient peut-être le snapshot : vérifiez le champ `device` de `session.json` avant de reprendre ou d'ouvrir une session",
        "de": "Möglicherweise hält ein anderes Gerät den Snapshot: Prüfen Sie `device` in `session.json` und entscheiden Sie über Übernahme oder neue Sitzung",
        "ru": "Возможно, снимок занят другим устройством: проверьте поле `device` в `session.json` и решите — перехватывать или создавать новую сессию",
        "pt": "Outro dispositivo pode deter o snapshot: verifique o campo `device` em `session.json` e decida assumir ou abrir nova sessão",
        "zh-TW": "快照可能被另一台裝置佔用：查 `session.json` 的 `device` 欄位，確認綁定裝置後再決定接管還是另起會話",
    },
    "session.cancelled.spawn_new_session": {
        "zh": "已取消的会话不能被恢复：用 `xlly run --new` 新建会话重做，取消状态不可逆",
        "en": "A cancelled session cannot be resumed: start a new one with `xlly run --new`; cancellation is irreversible",
        "ja": "キャンセル済みのセッションは再開できません：`xlly run --new` で新規作成してやり直してください。キャンセルは取り消せません",
        "ko": "취소된 세션은 재개할 수 없습니다: `xlly run --new` 로 새 세션을 만들어 다시 하십시오. 취소는 되돌릴 수 없습니다",
        "es": "Una sesión cancelada no se puede reanudar: cree otra con `xlly run --new`; la cancelación es irreversible",
        "fr": "Une session annulée ne peut pas être reprise : créez-en une avec `xlly run --new` ; l'annulation est irréversible",
        "de": "Eine abgebrochene Sitzung lässt sich nicht fortsetzen: neue Sitzung mit `xlly run --new` starten; der Abbruch ist endgültig",
        "ru": "Отменённую сессию нельзя возобновить: создайте новую через `xlly run --new`; отмена необратима",
        "pt": "Uma sessão cancelada não pode ser retomada: crie outra com `xlly run --new`; o cancelamento é irreversível",
        "zh-TW": "已取消的會話不能被恢復：用 `xlly run --new` 新建會話重做，取消狀態不可逆",
    },
    "snapshot.corrupt.inspect_quarantine": {
        "zh": "损坏快照已被隔离为 `.corrupt-<时间戳>`：先打开这份副本核对损坏位置，别直接覆盖原文件",
        "en": "The corrupt snapshot was quarantined as `.corrupt-<timestamp>`: inspect that copy to locate the damage before overwriting anything",
        "ja": "破損スナップショットは `.corrupt-<タイムスタンプ>` に隔離済みです：まずその副本で破損箇所を確認し、元ファイルを上書きしないでください",
        "ko": "손상된 스냅샷은 `.corrupt-<타임스탬프>` 로 격리되었습니다: 사본을 열어 손상 지점을 확인하고 원본을 덮어쓰지 마십시오",
        "es": "El snapshot corrupto quedó aislado como `.corrupt-<marca de tiempo>`: abra esa copia para localizar el daño antes de sobrescribir nada",
        "fr": "Le snapshot corrompu a été isolé en `.corrupt-<horodatage>` : ouvrez cette copie pour localiser les dégâts avant d'écraser quoi que ce soit",
        "de": "Der beschädigte Snapshot wurde als `.corrupt-<Zeitstempel>` isoliert: Prüfen Sie diese Kopie auf die Schadstelle, bevor Sie etwas überschreiben",
        "ru": "Повреждённый снимок изолирован как `.corrupt-<время>`: откройте копию и найдите место повреждения, прежде чем что-либо перезаписывать",
        "pt": "O snapshot corrompido foi isolado como `.corrupt-<timestamp>`: abra essa cópia para localizar o dano antes de sobrescrever qualquer coisa",
        "zh-TW": "損壞快照已被隔離為 `.corrupt-<時間戳>`：先打開這份副本核對損壞位置，別直接覆蓋原檔",
    },
    "snapshot.corrupt.restore_backup": {
        "zh": "从上一份完好快照恢复：按修改时间倒序挑 `sessions/` 下的备份，恢复前先复制一份留底",
        "en": "Restore from the last intact snapshot: pick the newest usable backup under `sessions/` by mtime, and copy it aside before restoring",
        "ja": "直前の正常なスナップショットから復元します：`sessions/` 内のバックアップを更新時刻の新しい順に選び、復元前に複製を残してください",
        "ko": "마지막 정상 스냅샷에서 복원하십시오: `sessions/` 아래 백업을 수정 시각 역순으로 고르고 복원 전에 사본을 남기십시오",
        "es": "Restaure desde el último snapshot íntegro: elija el respaldo más reciente de `sessions/` por fecha de modificación y cópielo antes de restaurar",
        "fr": "Restaurez depuis le dernier snapshot intact : choisissez la sauvegarde la plus récente de `sessions/` par date de modification et copiez-la avant restauration",
        "de": "Aus dem letzten intakten Snapshot wiederherstellen: neuestes Backup unter `sessions/` nach Änderungszeit wählen und vorher kopieren",
        "ru": "Восстановите из последнего целого снимка: выберите свежую резервную копию в `sessions/` по времени изменения и сделайте копию перед восстановлением",
        "pt": "Restaure do último snapshot íntegro: escolha o backup mais recente em `sessions/` por data de modificação e copie-o antes de restaurar",
        "zh-TW": "從上一份完好快照恢復：依修改時間倒序挑 `sessions/` 下的備份，恢復前先複製一份留底",
    },
    "snapshot.write.check_disk_quota": {
        "zh": "落盘失败优先查空间：`Get-PSDrive`（Windows）或 `df -h`（Linux/macOS）看剩余，清出空间后重试保存",
        "en": "Check free space first: `Get-PSDrive` on Windows or `df -h` on Linux/macOS; free space, then save again",
        "ja": "まず空き容量を確認してください：Windows は `Get-PSDrive`、Linux/macOS は `df -h`。空けてから再保存します",
        "ko": "먼저 여유 공간을 확인하십시오: Windows 는 `Get-PSDrive`, Linux/macOS 는 `df -h`. 공간을 확보한 뒤 다시 저장하십시오",
        "es": "Compruebe el espacio libre: `Get-PSDrive` en Windows o `df -h` en Linux/macOS; libere espacio y guarde de nuevo",
        "fr": "Vérifiez l'espace libre : `Get-PSDrive` sous Windows ou `df -h` sous Linux/macOS ; libérez de l'espace puis réenregistrez",
        "de": "Prüfen Sie zuerst den freien Speicher: `Get-PSDrive` unter Windows bzw. `df -h` unter Linux/macOS; danach erneut speichern",
        "ru": "Сначала проверьте свободное место: `Get-PSDrive` в Windows или `df -h` в Linux/macOS; освободите место и сохраните снова",
        "pt": "Verifique o espaço livre: `Get-PSDrive` no Windows ou `df -h` no Linux/macOS; libere espaço e salve novamente",
        "zh-TW": "落盤失敗優先查空間：`Get-PSDrive`（Windows）或 `df -h`（Linux/macOS）看剩餘，清出空間後重試儲存",
    },
    "snapshot.write.check_removable_media": {
        "zh": "便携盘可能已拔出或只读：确认盘符仍存在且可写（新建一个临时文件试写），再重新保存",
        "en": "The portable drive may be unplugged or read-only: confirm the drive letter still exists and is writable (write a temp file), then save again",
        "ja": "ポータブルドライブが抜けたか読み取り専用の可能性があります：ドライブが存在し書き込み可能か（一時ファイルで確認）を確かめてから再保存してください",
        "ko": "휴대용 드라이브가 분리되었거나 읽기 전용일 수 있습니다: 드라이브가 존재하고 쓰기 가능한지(임시 파일로 확인) 확인한 뒤 다시 저장하십시오",
        "es": "La unidad portátil puede estar desconectada o ser de solo lectura: confirme que existe y admite escritura (cree un archivo temporal) y guarde de nuevo",
        "fr": "Le disque portable est peut-être débranché ou en lecture seule : vérifiez qu'il existe et est inscriptible (fichier temporaire), puis réenregistrez",
        "de": "Das Portable-Laufwerk ist evtl. entfernt oder schreibgeschützt: prüfen Sie Existenz und Schreibbarkeit (Testdatei) und speichern Sie erneut",
        "ru": "Возможно, съёмный диск отключён или только для чтения: проверьте, что он есть и доступен для записи (временный файл), затем сохраните снова",
        "pt": "A unidade portátil pode estar desconectada ou somente leitura: confirme que existe e aceita escrita (arquivo temporário) e salve novamente",
        "zh-TW": "可攜碟可能已拔出或唯讀：確認磁碟機仍存在且可寫（新建暫存檔試寫），再重新儲存",
    },
    "budget.exceeded.raise_task_budget": {
        "zh": "任务预算已用尽：在 `budget_config.py` 对应任务类型上调 `max_tokens` / `max_cost`，或改用更便宜的模型",
        "en": "Task budget exhausted: raise `max_tokens` / `max_cost` for this task kind in `budget_config.py`, or switch to a cheaper model",
        "ja": "タスク予算を使い切りました：`budget_config.py` の該当タスク種別で `max_tokens` / `max_cost` を上げるか、安価なモデルに切り替えてください",
        "ko": "작업 예산이 소진되었습니다: `budget_config.py` 의 해당 작업 유형에서 `max_tokens` / `max_cost` 를 올리거나 더 저렴한 모델로 바꾸십시오",
        "es": "Presupuesto de la tarea agotado: suba `max_tokens` / `max_cost` para este tipo de tarea en `budget_config.py` o use un modelo más barato",
        "fr": "Budget de la tâche épuisé : augmentez `max_tokens` / `max_cost` pour ce type de tâche dans `budget_config.py`, ou passez à un modèle moins cher",
        "de": "Aufgabenbudget erschöpft: Erhöhen Sie `max_tokens` / `max_cost` für diese Aufgabengattung in `budget_config.py` oder nutzen Sie ein günstigeres Modell",
        "ru": "Бюджет задачи исчерпан: увеличьте `max_tokens` / `max_cost` для этого типа задач в `budget_config.py` или перейдите на более дешёвую модель",
        "pt": "Orçamento da tarefa esgotado: aumente `max_tokens` / `max_cost` para esse tipo de tarefa em `budget_config.py` ou use um modelo mais barato",
        "zh-TW": "任務預算已用盡：在 `budget_config.py` 對應任務類型上調 `max_tokens` / `max_cost`，或改用更便宜的模型",
    },
    "budget.exceeded.split_task": {
        "zh": "不要一次跑完全部：把任务按步骤拆成多次 `run_agent` 调用，每步单独结算，避免单次超预算",
        "en": "Do not run it all at once: split the work into several `run_agent` calls so each step bills separately instead of blowing one budget",
        "ja": "一度に全部実行しないでください：作業を複数の `run_agent` 呼び出しに分割し、各手順で個別に精算します",
        "ko": "한 번에 전부 실행하지 마십시오: 작업을 여러 `run_agent` 호출로 나누어 단계마다 따로 정산하십시오",
        "es": "No lo ejecute todo de una vez: divida el trabajo en varias llamadas a `run_agent` para que cada paso se facture por separado",
        "fr": "N'exécutez pas tout d'un coup : découpez le travail en plusieurs appels `run_agent` pour que chaque étape soit facturée séparément",
        "de": "Nicht alles auf einmal ausführen: Teilen Sie die Arbeit in mehrere `run_agent`-Aufrufe, damit jeder Schritt getrennt abgerechnet wird",
        "ru": "Не запускайте всё сразу: разбейте работу на несколько вызовов `run_agent`, чтобы каждый шаг оплачивался отдельно",
        "pt": "Não execute tudo de uma vez: divida o trabalho em várias chamadas `run_agent` para que cada etapa seja cobrada separadamente",
        "zh-TW": "不要一次跑完全部：把任務依步驟拆成多次 `run_agent` 呼叫，每步單獨結算，避免單次超預算",
    },
    "budget.price.set_model_price": {
        "zh": "缺单价无法估算成本：在 `cost_model.py` 的价目表补上该模型的输入/输出单价（每百万 token）",
        "en": "No unit price, cannot estimate cost: add the model's input/output price per million tokens to the price table in `cost_model.py`",
        "ja": "単価がなくコストを見積もれません：`cost_model.py` の価格表に該当モデルの入出力単価（100 万トークンあたり）を追加してください",
        "ko": "단가가 없어 비용을 추정할 수 없습니다: `cost_model.py` 가격표에 해당 모델의 입출력 단가(백만 토큰당)를 추가하십시오",
        "es": "Falta el precio unitario y no se puede estimar: añada el precio de entrada/salida por millón de tokens del modelo en `cost_model.py`",
        "fr": "Prix unitaire absent, coût non estimable : ajoutez le prix entrée/sortie par million de tokens du modèle dans `cost_model.py`",
        "de": "Kein Einzelpreis, Kosten nicht schätzbar: Ergänzen Sie Ein-/Ausgabepreis pro Million Tokens in der Preistabelle von `cost_model.py`",
        "ru": "Нет цены за единицу — стоимость не оценить: добавьте цену входа/выхода за миллион токенов в таблицу `cost_model.py`",
        "pt": "Sem preço unitário não há estimativa: adicione o preço de entrada/saída por milhão de tokens do modelo em `cost_model.py`",
        "zh-TW": "缺單價無法估算成本：在 `cost_model.py` 的價目表補上該模型的輸入/輸出單價（每百萬 token）",
    },
    "budget.quota.free_slots": {
        "zh": "并发配额已满：先结束或取消空闲任务释放槽位，再提交新任务；`resource_quota.py` 里可见当前占用数",
        "en": "Concurrency quota is full: finish or cancel idle tasks to free slots, then submit; `resource_quota.py` shows current usage",
        "ja": "同時実行の枠が満杯です：アイドル状態のタスクを終了・取消して枠を空けてから投入してください。`resource_quota.py` で現在の使用量を確認できます",
        "ko": "동시 실행 할당량이 가득 찼습니다: 유휴 작업을 끝내거나 취소해 자리를 확보한 뒤 제출하십시오. `resource_quota.py` 에서 현재 사용량을 볼 수 있습니다",
        "es": "La cuota de concurrencia está llena: termine o cancele tareas inactivas para liberar cupos y luego envíe; `resource_quota.py` muestra el uso actual",
        "fr": "Le quota de concurrence est plein : terminez ou annulez les tâches inactives pour libérer des créneaux, puis soumettez ; `resource_quota.py` affiche l'usage courant",
        "de": "Das Parallelitätskontingent ist voll: Beenden oder stornieren Sie untätige Aufgaben, um Plätze freizugeben; `resource_quota.py` zeigt die aktuelle Belegung",
        "ru": "Квота параллелизма исчерпана: завершите или отмените простаивающие задачи, чтобы освободить слоты; текущая занятость видна в `resource_quota.py`",
        "pt": "A cota de concorrência está cheia: conclua ou cancele tarefas ociosas para liberar vagas e envie; `resource_quota.py` mostra o uso atual",
        "zh-TW": "並發配額已滿：先結束或取消閒置任務釋放槽位，再提交新任務；`resource_quota.py` 裡可見目前佔用數",
    },
    "network.peer.check_listener": {
        "zh": "对端可能没在监听：在目标机确认 `run_server.py` 已启动并监听约定端口（`netstat -ano | findstr` / `ss -lntp`）",
        "en": "The peer may not be listening: confirm `run_server.py` is running on the expected port (check with `netstat -ano | findstr` or `ss -lntp`)",
        "ja": "相手側が待ち受けていない可能性があります：対象機で `run_server.py` が所定ポートで起動しているか確認してください（`netstat -ano | findstr` / `ss -lntp`）",
        "ko": "상대가 수신 대기 중이 아닐 수 있습니다: 대상 기기에서 `run_server.py` 가 정해진 포트로 실행 중인지 확인하십시오(`netstat -ano | findstr` / `ss -lntp`)",
        "es": "Puede que el par no esté escuchando: confirme que `run_server.py` corre en el puerto acordado (`netstat -ano | findstr` o `ss -lntp`)",
        "fr": "Le pair n'écoute peut-être pas : vérifiez que `run_server.py` tourne sur le port prévu (`netstat -ano | findstr` ou `ss -lntp`)",
        "de": "Der Peer lauscht möglicherweise nicht: Prüfen Sie auf dem Zielgerät, ob `run_server.py` auf dem vereinbarten Port läuft (`netstat -ano | findstr` / `ss -lntp`)",
        "ru": "Возможно, узел не слушает порт: проверьте на целевом устройстве, запущен ли `run_server.py` на нужном порту (`netstat -ano | findstr` / `ss -lntp`)",
        "pt": "O par pode não estar escutando: confirme no dispositivo de destino se `run_server.py` roda na porta combinada (`netstat -ano | findstr` ou `ss -lntp`)",
        "zh-TW": "對端可能沒在監聽：在目標機確認 `run_server.py` 已啟動並監聽約定埠（`netstat -ano | findstr` / `ss -lntp`）",
    },
    "network.peer.check_firewall": {
        "zh": "监听正常仍连不上就查防火墙：放行 agents_lang 端口（Windows `netsh advfirewall`，Linux `ufw allow`）后重连",
        "en": "If the listener is up but unreachable, check the firewall: allow the agents_lang port (`netsh advfirewall` on Windows, `ufw allow` on Linux) and reconnect",
        "ja": "待ち受けが正常でも繋がらない場合はファイアウォールを確認し、agents_lang のポートを許可（Windows は `netsh advfirewall`、Linux は `ufw allow`）してから再接続してください",
        "ko": "수신은 정상인데 연결되지 않으면 방화벽을 확인하십시오: agents_lang 포트를 허용(Windows `netsh advfirewall`, Linux `ufw allow`)한 뒤 다시 연결하십시오",
        "es": "Si escucha pero no conecta, revise el cortafuegos: permita el puerto de agents_lang (`netsh advfirewall` en Windows, `ufw allow` en Linux) y reconecte",
        "fr": "Si l'écoute est bonne mais la connexion échoue, vérifiez le pare-feu : autorisez le port agents_lang (`netsh advfirewall` sous Windows, `ufw allow` sous Linux) puis reconnectez",
        "de": "Wenn der Listener läuft, aber keine Verbindung besteht, prüfen Sie die Firewall: agents_lang-Port freigeben (`netsh advfirewall` unter Windows, `ufw allow` unter Linux) und neu verbinden",
        "ru": "Если порт слушается, но связи нет, проверьте фаервол: разрешите порт agents_lang (`netsh advfirewall` в Windows, `ufw allow` в Linux) и переподключитесь",
        "pt": "Se escuta mas não conecta, verifique o firewall: libere a porta agents_lang (`netsh advfirewall` no Windows, `ufw allow` no Linux) e reconecte",
        "zh-TW": "監聽正常仍連不上就查防火牆：放行 agents_lang 埠（Windows `netsh advfirewall`，Linux `ufw allow`）後重連",
    },
    "network.tls.resync_fingerprint": {
        "zh": "证书指纹不匹配：拿对端实际指纹核对本地名册，确认是换证而非中间人后再更新 `agents_lang` 名册条目",
        "en": "Certificate fingerprint mismatch: compare the peer's actual fingerprint with the local roster, confirm it is a rotation rather than a MITM, then update the `agents_lang` roster entry",
        "ja": "証明書フィンガープリント不一致：相手の実フィンガープリントを名簿と照合し、更新か中間者攻撃かを見極めてから `agents_lang` の名簿を更新してください",
        "ko": "인증서 지문 불일치: 상대의 실제 지문을 명부와 대조해 교체인지 중간자 공격인지 확인한 뒤 `agents_lang` 명부 항목을 갱신하십시오",
        "es": "Huella del certificado distinta: compare la huella real del par con el registro, confirme si es rotación o un MITM y luego actualice la entrada del registro `agents_lang`",
        "fr": "Empreinte de certificat différente : comparez l'empreinte réelle du pair au registre, vérifiez s'il s'agit d'un renouvellement ou d'un MITM, puis mettez à jour l'entrée du registre `agents_lang`",
        "de": "Zertifikat-Fingerabdruck weicht ab: Vergleichen Sie den echten Fingerabdruck des Peers mit dem Verzeichnis, klären Sie Rotation vs. MITM und aktualisieren Sie dann den `agents_lang`-Eintrag",
        "ru": "Отпечаток сертификата не совпадает: сравните реальный отпечаток узла с реестром, убедитесь, что это ротация, а не MITM, затем обновите запись в реестре `agents_lang`",
        "pt": "Impressão do certificado diferente: compare a impressão real do par com o registro, confirme se é rotação ou MITM e então atualize a entrada do registro `agents_lang`",
        "zh-TW": "憑證指紋不符：拿對端實際指紋核對本地名冊，確認是換證而非中間人後再更新 `agents_lang` 名冊條目",
    },
    "network.hmac.check_shared_secret": {
        "zh": "签名校验失败：确认双方 `data/secrets.toml` 里的群口令与 per-peer 子口令一致，改口令后需同步刷新对端配置",
        "en": "Signature check failed: ensure the group secret and per-peer sub-secret in `data/secrets.toml` match on both sides; after changing a secret, refresh the peer config too",
        "ja": "署名検証に失敗しました：双方の `data/secrets.toml` にあるグループ合言葉と per-peer 子合言葉が一致するか確認してください。変更時は相手側も更新が必要です",
        "ko": "서명 검증 실패: 양쪽 `data/secrets.toml` 의 그룹 암호와 per-peer 하위 암호가 같은지 확인하십시오. 변경 시 상대 설정도 함께 갱신해야 합니다",
        "es": "Falló la firma: confirme que el secreto de grupo y el subsecreto por par en `data/secrets.toml` coinciden en ambos lados; al cambiarlos, actualice también al par",
        "fr": "Échec de la signature : vérifiez que le secret de groupe et le sous-secret par pair de `data/secrets.toml` concordent des deux côtés ; après modification, mettez aussi à jour le pair",
        "de": "Signaturprüfung fehlgeschlagen: Gruppen-Geheimnis und Per-Peer-Teilgeheimnis in `data/secrets.toml` müssen auf beiden Seiten übereinstimmen; nach Änderung den Peer mit aktualisieren",
        "ru": "Проверка подписи не прошла: убедитесь, что групповой секрет и подсекрет узла в `data/secrets.toml` совпадают с обеих сторон; после смены обновите конфиг узла",
        "pt": "Falha na assinatura: confirme que o segredo de grupo e o subsegredo por par em `data/secrets.toml` coincidem nos dois lados; após alterar, atualize o par também",
        "zh-TW": "簽章校驗失敗：確認雙方 `data/secrets.toml` 裡的群口令與 per-peer 子口令一致，改口令後需同步更新對端設定",
    },
    "network.rate.honor_retry_after": {
        "zh": "被限流：按响应头 `Retry-After` 的秒数等待后再发，不要立即重发；并发任务可错峰启动",
        "en": "Rate limited: wait the number of seconds in the `Retry-After` header before resending, and stagger concurrent tasks",
        "ja": "レート制限中です：応答ヘッダ `Retry-After` の秒数だけ待ってから送信してください。同時タスクは時間をずらして起動します",
        "ko": "속도 제한에 걸렸습니다: 응답 헤더 `Retry-After` 초만큼 기다린 뒤 보내십시오. 동시 작업은 시각을 분산해 시작하십시오",
        "es": "Limitado por tasa: espere los segundos del encabezado `Retry-After` antes de reenviar y escalone las tareas concurrentes",
        "fr": "Débit limité : attendez le nombre de secondes de l'en-tête `Retry-After` avant de renvoyer, et étalez les tâches concurrentes",
        "de": "Ratenbegrenzung: warten Sie die Sekunden aus dem `Retry-After`-Header, bevor Sie erneut senden; parallele Aufgaben zeitlich staffeln",
        "ru": "Сработал лимит частоты: подождите число секунд из заголовка `Retry-After`, затем отправляйте снова; параллельные задачи разнесите по времени",
        "pt": "Limite de taxa atingido: aguarde os segundos do cabeçalho `Retry-After` antes de reenviar; escalone tarefas concorrentes",
        "zh-TW": "被限流：依回應標頭 `Retry-After` 的秒數等待後再送，不要立即重送；並行任務可錯峰啟動",
    },
    "goal.evidence.attach_artifact": {
        "zh": "目标步缺证据：把该步的真实产物（命令输出、文件路径、退出码）挂到 `goal_mode` 证据里再推进，不要口头宣称完成",
        "en": "A goal step lacks evidence: attach its real artifacts (command output, file path, exit code) to `goal_mode` evidence before advancing; never claim completion verbally",
        "ja": "目標ステップに証拠がありません：実際の成果物（コマンド出力・ファイルパス・終了コード）を `goal_mode` の証拠に添付してから進めてください。口頭での完了宣言は不可です",
        "ko": "목표 단계에 증거가 없습니다: 실제 산출물(명령 출력, 파일 경로, 종료 코드)을 `goal_mode` 증거에 첨부한 뒤 진행하십시오. 구두 완료 선언은 금지입니다",
        "es": "Un paso del objetivo carece de evidencia: adjunte los artefactos reales (salida de comando, ruta de archivo, código de salida) a la evidencia de `goal_mode` antes de avanzar; no declare el fin de palabra",
        "fr": "Une étape d'objectif manque de preuve : joignez les artefacts réels (sortie de commande, chemin de fichier, code de sortie) aux preuves `goal_mode` avant d'avancer ; pas de déclaration verbale",
        "de": "Ein Zielschritt hat keinen Beleg: Hängen Sie echte Artefakte (Kommandoausgabe, Dateipfad, Exit-Code) an die `goal_mode`-Belege, bevor Sie weitergehen; kein mündliches Fertig",
        "ru": "У шага цели нет доказательства: приложите реальные артефакты (вывод команды, путь к файлу, код возврата) к доказательствам `goal_mode`, прежде чем двигаться дальше; устные заявления не считаются",
        "pt": "Uma etapa da meta não tem evidência: anexe artefatos reais (saída de comando, caminho de arquivo, código de saída) às evidências do `goal_mode` antes de avançar; não declare conclusão verbalmente",
        "zh-TW": "目標步缺證據：把該步的真實產物（命令輸出、檔案路徑、退出碼）掛到 `goal_mode` 證據裡再推進，不要口頭宣稱完成",
    },
    "goal.step.record_command_exit": {
        "zh": "步骤未验证：把实际执行的命令与退出码写进该步记录（`exit=0` 才算过），再标记完成",
        "en": "The step is unverified: record the command actually run and its exit code in the step log (`exit=0` only), then mark it done",
        "ja": "ステップが未検証です：実際に実行したコマンドと終了コードを記録し（`exit=0` のみ合格）、それから完了にしてください",
        "ko": "단계가 검증되지 않았습니다: 실제 실행한 명령과 종료 코드를 기록하고(`exit=0` 만 통과) 완료로 표시하십시오",
        "es": "El paso no está verificado: registre el comando ejecutado y su código de salida (`exit=0` únicamente) antes de marcarlo hecho",
        "fr": "L'étape n'est pas vérifiée : consignez la commande exécutée et son code de sortie (`exit=0` seulement) avant de la marquer terminée",
        "de": "Der Schritt ist ungeprüft: Protokollieren Sie das ausgeführte Kommando samt Exit-Code (`exit=0` allein zählt) und markieren Sie ihn dann als erledigt",
        "ru": "Шаг не проверен: зафиксируйте фактически выполненную команду и код возврата (`exit=0` — единственный зачёт), затем отмечайте завершение",
        "pt": "A etapa não foi verificada: registre o comando executado e o código de saída (`exit=0` apenas) antes de marcá-la como concluída",
        "zh-TW": "步驟未驗證：把實際執行的命令與退出碼寫進該步記錄（`exit=0` 才算過），再標記完成",
    },
    "goal.state.read_legal_transitions": {
        "zh": "目标状态迁移非法：打开 `goal_mode` 的合法迁移表核对当前状态允许的下一步，不要手工改状态字段",
        "en": "Illegal goal state transition: check the legal transition table in `goal_mode` for the allowed next states, and never hand-edit the state field",
        "ja": "目標状態の遷移が不正です：`goal_mode` の合法遷移表で現在の状態から許される次手を確認し、状態フィールドを手で書き換えないでください",
        "ko": "목표 상태 전이가 불법입니다: `goal_mode` 의 합법 전이표에서 현재 상태가 허용하는 다음 단계를 확인하고 상태 필드를 직접 고치지 마십시오",
        "es": "Transición de estado ilegal: consulte la tabla de transiciones legales de `goal_mode` para ver el siguiente estado permitido y no edite el campo a mano",
        "fr": "Transition d'état illégale : consultez la table des transitions légales de `goal_mode` pour l'état suivant autorisé et ne modifiez pas le champ à la main",
        "de": "Unzulässiger Zielzustandswechsel: Prüfen Sie die erlaubten Übergänge in `goal_mode` für den nächsten zulässigen Zustand; das Zustandsfeld nicht von Hand ändern",
        "ru": "Недопустимый переход состояния цели: сверьтесь с таблицей допустимых переходов в `goal_mode` и не правьте поле состояния вручную",
        "pt": "Transição de estado ilegal: consulte a tabela de transições legais do `goal_mode` para o próximo estado permitido e não edite o campo manualmente",
        "zh-TW": "目標狀態遷移非法：打開 `goal_mode` 的合法遷移表核對目前狀態允許的下一步，不要手動改狀態欄位",
    },
    "approval.timeout.raise_wait": {
        "zh": "等待审批超时：确认审批端在线后调大 `approval.py` 的等待秒数再提交，避免大任务在人工审核前就被判超时",
        "en": "Approval wait timed out: confirm the approver is online and raise the wait seconds in `approval.py` before resubmitting, so long reviews are not cut off",
        "ja": "承認待ちがタイムアウトしました：承認者がオンラインか確認し、`approval.py` の待機秒数を延ばしてから再提出してください",
        "ko": "승인 대기 시간 초과: 승인자가 온라인인지 확인하고 `approval.py` 의 대기 초를 늘린 뒤 다시 제출하십시오",
        "es": "La espera de aprobación expiró: confirme que el aprobador está en línea y aumente los segundos de espera en `approval.py` antes de reenviar",
        "fr": "L'attente d'approbation a expiré : vérifiez que l'approbateur est en ligne et augmentez le délai dans `approval.py` avant de soumettre à nouveau",
        "de": "Freigabe-Wartezeit abgelaufen: Prüfen Sie, ob der Freigeber online ist, und erhöhen Sie die Wartezeit in `approval.py`, bevor Sie erneut einreichen",
        "ru": "Ожидание согласования истекло: убедитесь, что согласующий на связи, увеличьте время ожидания в `approval.py` и отправьте снова",
        "pt": "A espera de aprovação expirou: confirme que o aprovador está online e aumente os segundos de espera em `approval.py` antes de reenviar",
        "zh-TW": "等待審批逾時：確認審批端在線後調大 `approval.py` 的等待秒數再提交，避免大任務在人工審核前就被判逾時",
    },
    "approval.timeout.set_auto_policy": {
        "zh": "确实无人值守时：在 `approval.py` 配置超时自动策略（deny 或 defer），并写清该策略只作用于哪些工具",
        "en": "For truly unattended runs: configure the timeout policy (deny or defer) in `approval.py` and document exactly which tools it covers",
        "ja": "本当に無人運用の場合：`approval.py` にタイムアウト時の方針（deny か defer）を設定し、対象ツールを明記してください",
        "ko": "정말 무인 운영이라면: `approval.py` 에 타임아웃 정책(deny 또는 defer)을 설정하고 적용 대상 도구를 명시하십시오",
        "es": "Si de verdad no hay nadie: configure la política de tiempo de espera (deny o defer) en `approval.py` y documente qué herramientas cubre",
        "fr": "En cas d'exécution réellement sans surveillance : configurez la politique d'expiration (deny ou defer) dans `approval.py` et précisez les outils concernés",
        "de": "Bei wirklich unbeaufsichtigten Läufen: Timeout-Richtlinie (deny oder defer) in `approval.py` konfigurieren und die betroffenen Werkzeuge dokumentieren",
        "ru": "Если работа действительно без оператора: настройте политику таймаута (deny или defer) в `approval.py` и укажите, какие инструменты она покрывает",
        "pt": "Se realmente não houver operador: configure a política de timeout (deny ou defer) em `approval.py` e documente quais ferramentas ela cobre",
        "zh-TW": "確實無人值守時：在 `approval.py` 設定逾時自動策略（deny 或 defer），並寫清該策略只作用於哪些工具",
    },
    "approval.denied.review_policy_rules": {
        "zh": "策略层直接拒绝：打开 `safety/permission.py` 对应规则，核对该工具/路径是否在禁止名单；要放行只能改规则，不能绕过审批",
        "en": "Denied by policy: open the matching rule in `safety/permission.py` and check the tool/path blocklist; allowing it requires a rule change, never a bypass",
        "ja": "ポリシーで拒否されました：`safety/permission.py` の該当ルールでツール／パスが禁止対象か確認してください。許可するにはルール変更が必要で、承認の迂回は不可です",
        "ko": "정책에서 거부되었습니다: `safety/permission.py` 의 해당 규칙에서 도구/경로가 금지 목록에 있는지 확인하십시오. 허용하려면 규칙을 바꿔야 하며 승인 우회는 금지입니다",
        "es": "Rechazado por política: abra la regla correspondiente en `safety/permission.py` y revise la lista de bloqueo de herramienta/ruta; permitirlo exige cambiar la regla, nunca saltarse la aprobación",
        "fr": "Refusé par la politique : ouvrez la règle correspondante dans `safety/permission.py` et vérifiez la liste d'interdiction outil/chemin ; l'autoriser exige un changement de règle, jamais un contournement",
        "de": "Von der Richtlinie abgelehnt: Prüfen Sie die passende Regel in `safety/permission.py` auf Werkzeug-/Pfadsperren; eine Freigabe erfordert eine Regeländerung, niemals eine Umgehung",
        "ru": "Отклонено политикой: откройте соответствующее правило в `safety/permission.py` и проверьте запрет для инструмента/пути; разрешить можно только изменением правила, не обходом",
        "pt": "Rejeitado pela política: abra a regra correspondente em `safety/permission.py` e verifique o bloqueio de ferramenta/caminho; liberar exige alterar a regra, nunca contornar a aprovação",
        "zh-TW": "策略層直接拒絕：打開 `safety/permission.py` 對應規則，核對該工具/路徑是否在禁止名單；要放行只能改規則，不能繞過審批",
    },
    "config.invalid.run_validator": {
        "zh": "配置校验未过：运行 `python -m xlly_harness.config --check` 看具体键与期望类型，按提示改 `config.toml` 后重跑",
        "en": "Config validation failed: run `python -m xlly_harness.config --check` to see the exact key and expected type, fix `config.toml`, and rerun",
        "ja": "設定検証に失敗しました：`python -m xlly_harness.config --check` で該当キーと期待型を確認し、`config.toml` を直して再実行してください",
        "ko": "설정 검증 실패: `python -m xlly_harness.config --check` 로 해당 키와 기대 형식을 확인하고 `config.toml` 을 고친 뒤 다시 실행하십시오",
        "es": "Falló la validación de configuración: ejecute `python -m xlly_harness.config --check` para ver la clave y el tipo esperado, corrija `config.toml` y repita",
        "fr": "Échec de validation de configuration : lancez `python -m xlly_harness.config --check` pour voir la clé et le type attendu, corrigez `config.toml` puis relancez",
        "de": "Konfigurationsprüfung fehlgeschlagen: `python -m xlly_harness.config --check` zeigt Schlüssel und erwarteten Typ; korrigieren Sie `config.toml` und starten Sie erneut",
        "ru": "Проверка конфигурации не прошла: `python -m xlly_harness.config --check` покажет ключ и ожидаемый тип; исправьте `config.toml` и повторите",
        "pt": "Falha na validação de configuração: execute `python -m xlly_harness.config --check` para ver a chave e o tipo esperado, corrija `config.toml` e repita",
        "zh-TW": "設定校驗未過：執行 `python -m xlly_harness.config --check` 看具體鍵與期望型別，依提示改 `config.toml` 後重跑",
    },
    "dependency.missing.enable_optional": {
        "zh": "可选依赖缺失：确认 `XLLY_NO_OPTIONAL` 未被置 1，并按 `optional_deps.explain()` 的提示安装，或接受标准库降级方案",
        "en": "Optional dependency missing: make sure `XLLY_NO_OPTIONAL` is not set to 1, then install per `optional_deps.explain()` or accept the stdlib fallback",
        "ja": "任意依存関係がありません：`XLLY_NO_OPTIONAL` が 1 でないことを確認し、`optional_deps.explain()` の案内に従って導入するか標準ライブラリの代替を受け入れてください",
        "ko": "선택 의존성이 없습니다: `XLLY_NO_OPTIONAL` 이 1이 아닌지 확인하고 `optional_deps.explain()` 안내대로 설치하거나 표준 라이브러리 대체를 수용하십시오",
        "es": "Falta una dependencia opcional: compruebe que `XLLY_NO_OPTIONAL` no sea 1, instale según `optional_deps.explain()` o acepte el reemplazo de la biblioteca estándar",
        "fr": "Dépendance optionnelle absente : vérifiez que `XLLY_NO_OPTIONAL` n'est pas à 1, installez selon `optional_deps.explain()` ou acceptez le repli stdlib",
        "de": "Optionale Abhängigkeit fehlt: Prüfen Sie, dass `XLLY_NO_OPTIONAL` nicht 1 ist, installieren Sie gemäß `optional_deps.explain()` oder akzeptieren Sie den Stdlib-Fallback",
        "ru": "Нет необязательной зависимости: убедитесь, что `XLLY_NO_OPTIONAL` не равен 1, установите по подсказке `optional_deps.explain()` или примите замену из стандартной библиотеки",
        "pt": "Dependência opcional ausente: verifique que `XLLY_NO_OPTIONAL` não é 1, instale conforme `optional_deps.explain()` ou aceite a alternativa da biblioteca padrão",
        "zh-TW": "可選依賴缺失：確認 `XLLY_NO_OPTIONAL` 未被設為 1，並依 `optional_deps.explain()` 的提示安裝，或接受標準函式庫降級方案",
    },
    "error.unknown.collect_and_register": {
        "zh": "错误码 {code} 未收录：保留原始报错与触发步骤，按 `KNOWN_CODES` 的键格式补规则，不要用兜底文案掩盖覆盖缺口",
        "en": "Unknown error code {code}: keep the raw error and repro steps, then add a rule following the `KNOWN_CODES` key format instead of hiding the gap behind generic text",
        "ja": "エラーコード {code} は未登録です：元のエラーと再現手順を保存し、`KNOWN_CODES` のキー形式でルールを追加してください。汎用文で不足を隠さないこと",
        "ko": "오류 코드 {code} 는 미등록입니다: 원본 오류와 재현 단계를 보관하고 `KNOWN_CODES` 키 형식으로 규칙을 추가하십시오. 일반 문구로 공백을 가리지 마십시오",
        "es": "Código de error {code} desconocido: guarde el error original y los pasos de reproducción y añada una regla con el formato de clave de `KNOWN_CODES`, sin tapar el hueco con texto genérico",
        "fr": "Code d'erreur {code} inconnu : conservez l'erreur brute et les étapes de reproduction, puis ajoutez une règle au format de clé de `KNOWN_CODES` au lieu de masquer le manque",
        "de": "Unbekannter Fehlercode {code}: Rohfehler und Reproduktionsschritte sichern und eine Regel im `KNOWN_CODES`-Schlüsselformat ergänzen, statt die Lücke mit Allgemeintext zu verdecken",
        "ru": "Неизвестный код ошибки {code}: сохраните исходную ошибку и шаги воспроизведения и добавьте правило в формате ключей `KNOWN_CODES`, не скрывая пробел общими словами",
        "pt": "Código de erro {code} desconhecido: guarde o erro original e os passos de reprodução e adicione uma regra no formato de chave de `KNOWN_CODES`, sem esconder a lacuna com texto genérico",
        "zh-TW": "錯誤碼 {code} 未收錄：保留原始報錯與觸發步驟，依 `KNOWN_CODES` 的鍵格式補規則，不要用兜底文案掩蓋覆蓋缺口",
    },
}

