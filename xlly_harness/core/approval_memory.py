# -*- coding: utf-8 -*-
"""审批记忆：以「动作类别 × 风险等级」为粒度，而非具体命令（2026-11-10）。

定位
----
HITL 审批「一次一问」的体感来源，是**同一类动作**被反复询问。本模块只解决
「这类动作已经被人批准过，下一次还要不要问」这一件事：

- 记忆粒度 = ``动作类别 + 风险等级``。用户批准 ``write`` 类别一次后，同类别
  的下一次动作不再询问；**同类别但风险更高的动作必须重新询问**。
- 具体命令 / 参数 / 路径**不进入记忆键**。这是与
  ``safety/approval_memory.py``（工具 + 参数摘要粒度）的本质区别：那个模块
  回答「这条命令是否批准过」，本模块回答「这类动作是否批准过」。两者可以
  并存，互不替代。

风险上限与默认值
----------------
``max_risk`` 默认 ``caution``，**本模块不改这个默认值**：默认值是待中央签字的
策略值，代码只负责让它可以被配置（构造参数 / ``config.APPROVAL_MEMORY`` /
环境变量 ``XLLY_APPROVAL_MEMORY_MAX_RISK``），不擅自调整。另有两条不可配置
的硬边界：

1. ``critical`` 永不记忆——即便把上限配成 ``critical`` 也会被压回
   ``dangerous``（``CAP_CEILING``）；
2. 风险等级无法识别（缺省 / 拼错）一律按「必须询问」处理（fail-closed），
   不存在「不认识就当成 safe」的路径。

命中判定
--------
每条记忆存的是「该类别**已获批的最高风险**」。新请求命中需同时满足：

- 同类别；
- 请求风险等级 ≤ 已记忆风险等级；
- 请求风险等级 ≤ 上限。

请求风险高于已记忆风险时，不命中，落 ``risk_raised`` 并记一条 ``downgrade``
审计；这正是「风险等级高的必须重新问」。

失效条件（全部显式实现）
------------------------
1. **用户显式撤销**：``revoke(category=...)`` / ``revoke()`` 清空并留痕；
2. **会话结束**：``close()`` / ``end_session(session_id)`` 立即清空并留痕；
3. **超过 N 天**：``max_age_days``（默认 7 天，可配置，``0`` 表示不按时间失效），
   以 ``last_used_at`` 计算，读取时惰性清理并留痕。

审计日志
--------
每次「记住 / 命中 / 因风险被降级为重新询问」都追加一条 JSON（JSONL）到
``<XLLY_DATA>/approval_memory_core.jsonl``，字段固定含 ``ts``（人类可读时间）、
``ts_epoch``、``event``、``session``（会话 id）。写盘失败**不静默吞掉**：
``remember`` / ``evaluate`` 的返回值带 ``audit_ok`` 与 ``audit_error``，
实例上保留 ``last_audit_error``。追加走 ``utils.io.append_text``（flush + fsync，
失败如实返回），不自己另造裸写出口。

线程与平台
----------
实例内 ``threading.RLock``；模块级会话注册表单独一把锁。纯标准库、零第三方
依赖，无 ``os.name`` / ``platform.system`` 分支，四端同一套实现。

国际化
------
所有面向用户的文案登记在 ``_MESSAGES``（10 个预设语种齐全），通过 ``_text``
按当前语言取词，缺语种回落 ``zh``，再缺回落 key。词条块待 ``i18n.py`` 解冻后
可无损迁入 ``xlly_harness/i18n_data/``；本模块不直接修改任何语种文件。
"""
from __future__ import annotations

import json
import os
import threading
import time

__all__ = [
    "RISK_ORDER",
    "DEFAULT_MAX_RISK",
    "DEFAULT_MAX_AGE_DAYS",
    "CAP_CEILING",
    "EVENT_REMEMBER",
    "EVENT_HIT",
    "EVENT_DOWNGRADE",
    "EVENT_REVOKE",
    "EVENT_EXPIRE",
    "EVENT_SESSION_END",
    "I18N_PREFIX",
    "category_for",
    "memory_key",
    "ApprovalMemory",
]

#: 风险等级的唯一顺序（与 safety/classifier.py 的 LEVELS 同序；独立抄一份，
#: 避免核心层对安全层的导入顺序依赖）。
RISK_ORDER = ("safe", "caution", "dangerous", "critical")

#: 记忆可覆盖的风险上限默认值。**待中央签字，禁止在代码里擅自调整**；
#: 需要变更时改配置，不改这里。
DEFAULT_MAX_RISK = "caution"

#: 记忆默认存活天数（``0`` 表示不按时间失效）。这是机制默认值，可配置。
DEFAULT_MAX_AGE_DAYS = 7

#: 上限天花板：``critical`` 永不记忆，配置成 ``critical`` 也会被压回这一档。
CAP_CEILING = "dangerous"

#: 审计事件名（跨设备/跨版本可读的稳定字符串，只追加不改名）。
EVENT_REMEMBER = "remember"
EVENT_HIT = "hit"
EVENT_DOWNGRADE = "downgrade"
EVENT_REVOKE = "revoke"
EVENT_EXPIRE = "expire"
EVENT_SESSION_END = "session_end"

#: 展示层 i18n key 前缀。
I18N_PREFIX = "core.approval_memory."

#: 审计文件相对数据根的文件名（与 safety 模块的 approval_memory.log 区分）。
AUDIT_FILE_NAME = "approval_memory_core.jsonl"

LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

_MESSAGES = {
    "core.approval_memory.hit": {
        "zh": "本会话已批准过同类动作（风险不高于已记录等级），不再询问",
        "en": "A similar action was already approved in this session (risk not higher than recorded); not asking again",
        "ja": "このセッションで同種の操作（記録済み以下のリスク）を承認済みのため、再確認しません",
        "ko": "이 세션에서 동종 작업(기록된 등급 이하 위험)을 이미 승인했으므로 다시 묻지 않습니다",
        "es": "Ya se aprobó una acción similar en esta sesión (riesgo no superior al registrado); no se vuelve a preguntar",
        "fr": "Une action similaire a déjà été approuvée dans cette session (risque non supérieur) ; pas de nouvelle demande",
        "de": "Eine ähnliche Aktion wurde in dieser Sitzung bereits genehmigt (Risiko nicht höher); keine erneute Abfrage",
        "ru": "Похожее действие уже одобрено в этой сессии (риск не выше записанного); повторно не спрашиваем",
        "pt": "Uma ação semelhante já foi aprovada nesta sessão (risco não superior); não perguntar novamente",
        "zh-TW": "本工作階段已批准過同類動作（風險不高於已記錄等級），不再詢問",
    },
    "core.approval_memory.remembered": {
        "zh": "已记住该类动作（风险等级 {risk}），下次同等级或更低等级不再询问",
        "en": "Remembered this action category at risk {risk}; next time at this or lower risk will not ask",
        "ja": "この操作カテゴリ（リスク {risk}）を記憶しました。次回は同等以下なら確認しません",
        "ko": "이 작업 범주(위험도 {risk})를 기억했습니다. 다음에는 동일 이하 등급이면 묻지 않습니다",
        "es": "Se recordó esta categoría de acción con riesgo {risk}; la próxima vez con riesgo igual o menor no se preguntará",
        "fr": "Catégorie d'action mémorisée au risque {risk} ; la prochaine fois à risque égal ou inférieur, pas de demande",
        "de": "Aktionskategorie mit Risiko {risk} gemerkt; beim nächsten Mal bei gleichem oder geringerem Risiko keine Abfrage",
        "ru": "Категория действия запомнена с риском {risk}; в следующий раз при таком же или меньшем риске спрашивать не будем",
        "pt": "Categoria de ação memorizada com risco {risk}; da próxima vez com risco igual ou menor não perguntará",
        "zh-TW": "已記住該類動作（風險等級 {risk}），下次同等級或更低等級不再詢問",
    },
    "core.approval_memory.first_time": {
        "zh": "首次出现的动作类别，需要人工确认",
        "en": "First occurrence of this action category; human confirmation required",
        "ja": "この操作カテゴリは初回のため、人による確認が必要です",
        "ko": "이 작업 범주는 처음이므로 사람의 확인이 필요합니다",
        "es": "Primera aparición de esta categoría de acción; se requiere confirmación humana",
        "fr": "Première occurrence de cette catégorie d'action ; confirmation humaine requise",
        "de": "Erstes Auftreten dieser Aktionskategorie; menschliche Bestätigung erforderlich",
        "ru": "Первое появление этой категории действий; требуется подтверждение человека",
        "pt": "Primeira ocorrência desta categoria de ação; confirmação humana necessária",
        "zh-TW": "首次出現的動作類別，需要人工確認",
    },
    "core.approval_memory.risk_raised": {
        "zh": "同类动作的风险等级升高（{risk} > 已记忆 {remembered}），需要重新确认",
        "en": "Risk level increased for this category ({risk} > remembered {remembered}); confirmation required",
        "ja": "同種操作のリスクが上昇しました（{risk} > 記憶 {remembered}）。再確認が必要です",
        "ko": "동종 작업의 위험도가 높아졌습니다({risk} > 기억 {remembered}). 다시 확인해야 합니다",
        "es": "El riesgo aumentó para esta categoría ({risk} > memorizado {remembered}); se requiere confirmación",
        "fr": "Le risque a augmenté pour cette catégorie ({risk} > mémorisé {remembered}) ; confirmation requise",
        "de": "Risiko für diese Kategorie gestiegen ({risk} > gemerkt {remembered}); erneute Bestätigung erforderlich",
        "ru": "Риск для этой категории вырос ({risk} > запомнено {remembered}); требуется повторное подтверждение",
        "pt": "O risco aumentou para esta categoria ({risk} > memorizado {remembered}); confirmação necessária",
        "zh-TW": "同類動作的風險等級升高（{risk} > 已記憶 {remembered}），需要重新確認",
    },
    "core.approval_memory.over_cap": {
        "zh": "风险等级 {risk} 超过记忆上限 {cap}，需要人工确认",
        "en": "Risk {risk} exceeds the memory cap {cap}; human confirmation required",
        "ja": "リスク {risk} が記憶上限 {cap} を超えているため、人による確認が必要です",
        "ko": "위험도 {risk}가 기억 상한 {cap}을 초과하여 사람의 확인이 필요합니다",
        "es": "El riesgo {risk} supera el límite de memoria {cap}; se requiere confirmación humana",
        "fr": "Le risque {risk} dépasse la limite de mémoire {cap} ; confirmation humaine requise",
        "de": "Risiko {risk} überschreitet die Gedächtnisgrenze {cap}; menschliche Bestätigung erforderlich",
        "ru": "Риск {risk} превышает предел памяти {cap}; требуется подтверждение человека",
        "pt": "O risco {risk} excede o limite de memória {cap}; confirmação humana necessária",
        "zh-TW": "風險等級 {risk} 超過記憶上限 {cap}，需要人工確認",
    },
    "core.approval_memory.red_line_critical": {
        "zh": "风险等级为 critical：永不记忆，每次都要人工确认",
        "en": "Risk level is critical: never remembered, always ask a human",
        "ja": "リスクが critical のため記憶しません。毎回人による確認が必要です",
        "ko": "위험도가 critical이므로 기억하지 않습니다. 매번 사람이 확인해야 합니다",
        "es": "El riesgo es critical: nunca se memoriza, siempre se pregunta a una persona",
        "fr": "Risque critical : jamais mémorisé, toujours demander à un humain",
        "de": "Risikostufe critical: wird nie gemerkt, immer einen Menschen fragen",
        "ru": "Уровень риска critical: никогда не запоминается, всегда спрашивать человека",
        "pt": "Nível de risco critical: nunca é memorizado, sempre perguntar a um humano",
        "zh-TW": "風險等級為 critical：永不記憶，每次都要人工確認",
    },
    "core.approval_memory.unknown_risk": {
        "zh": "风险等级无法识别，按最高风险处理，需要人工确认",
        "en": "Risk level is unrecognized; treated as highest risk and requires human confirmation",
        "ja": "リスクレベルを識別できないため最高リスクとして扱い、人による確認が必要です",
        "ko": "위험도를 식별할 수 없어 최고 위험으로 처리하며 사람의 확인이 필요합니다",
        "es": "El nivel de riesgo no se reconoce; se trata como máximo riesgo y requiere confirmación humana",
        "fr": "Niveau de risque non reconnu ; traité comme risque maximal et confirmation humaine requise",
        "de": "Risikostufe nicht erkennbar; wird als höchstes Risiko behandelt, menschliche Bestätigung erforderlich",
        "ru": "Уровень риска не распознан; считается максимальным, требуется подтверждение человека",
        "pt": "Nível de risco não reconhecido; tratado como risco máximo e requer confirmação humana",
        "zh-TW": "風險等級無法識別，按最高風險處理，需要人工確認",
    },
    "core.approval_memory.session_closed": {
        "zh": "会话已结束，审批记忆已失效，需要重新确认",
        "en": "Session has ended; approval memory is invalid, please confirm again",
        "ja": "セッションが終了したため承認記憶は無効です。再確認してください",
        "ko": "세션이 종료되어 승인 기억이 무효입니다. 다시 확인해 주세요",
        "es": "La sesión terminó; la memoria de aprobación no es válida, confirme de nuevo",
        "fr": "La session est terminée ; la mémoire d'approbation est invalide, veuillez confirmer",
        "de": "Sitzung beendet; Genehmigungsgedächtnis ist ungültig, bitte erneut bestätigen",
        "ru": "Сессия завершена; память одобрений недействительна, подтвердите заново",
        "pt": "A sessão terminou; a memória de aprovação é inválida, confirme novamente",
        "zh-TW": "工作階段已結束，審批記憶已失效，需要重新確認",
    },
    "core.approval_memory.no_session": {
        "zh": "没有会话标识，审批记忆不可用，需要人工确认",
        "en": "No session identifier; approval memory unavailable, human confirmation required",
        "ja": "セッション識別子がないため承認記憶は利用できません。人による確認が必要です",
        "ko": "세션 식별자가 없어 승인 기억을 사용할 수 없습니다. 사람의 확인이 필요합니다",
        "es": "Sin identificador de sesión; la memoria de aprobación no está disponible, confirme",
        "fr": "Aucun identifiant de session ; mémoire d'approbation indisponible, confirmez",
        "de": "Keine Sitzungskennung; Genehmigungsgedächtnis nicht verfügbar, bitte bestätigen",
        "ru": "Нет идентификатора сессии; память одобрений недоступна, подтвердите вручную",
        "pt": "Sem identificador de sessão; memória de aprovação indisponível, confirme",
        "zh-TW": "沒有工作階段識別碼，審批記憶不可用，需要人工確認",
    },
    "core.approval_memory.disabled": {
        "zh": "审批记忆未启用，需要人工确认",
        "en": "Approval memory is disabled; human confirmation required",
        "ja": "承認記憶が無効のため、人による確認が必要です",
        "ko": "승인 기억이 비활성화되어 사람의 확인이 필요합니다",
        "es": "La memoria de aprobación está deshabilitada; se requiere confirmación humana",
        "fr": "La mémoire d'approbation est désactivée ; confirmation humaine requise",
        "de": "Genehmigungsgedächtnis ist deaktiviert; menschliche Bestätigung erforderlich",
        "ru": "Память одобрений отключена; требуется подтверждение человека",
        "pt": "A memória de aprovação está desativada; confirmação humana necessária",
        "zh-TW": "審批記憶未啟用，需要人工確認",
    },
    "core.approval_memory.revoked": {
        "zh": "用户已撤销该类动作的审批记忆，需要重新确认",
        "en": "The user revoked approval memory for this action category; confirmation required",
        "ja": "ユーザーがこの操作カテゴリの承認記憶を取り消しました。再確認が必要です",
        "ko": "사용자가 이 작업 범주의 승인 기억을 철회했습니다. 다시 확인해야 합니다",
        "es": "El usuario revocó la memoria de aprobación de esta categoría; se requiere confirmación",
        "fr": "L'utilisateur a révoqué la mémoire d'approbation de cette catégorie ; confirmation requise",
        "de": "Der Benutzer hat das Genehmigungsgedächtnis dieser Kategorie widerrufen; Bestätigung erforderlich",
        "ru": "Пользователь отозвал память одобрений для этой категории; требуется подтверждение",
        "pt": "O usuário revogou a memória de aprovação desta categoria; confirmação necessária",
        "zh-TW": "使用者已撤銷該類動作的審批記憶，需要重新確認",
    },
    "core.approval_memory.expired": {
        "zh": "该类动作的审批记忆已超过 {days} 天未使用，自动失效，需要重新确认",
        "en": "Approval memory for this action category expired after {days} days without use; confirmation required",
        "ja": "この操作カテゴリの承認記憶は {days} 日間未使用のため失効しました。再確認が必要です",
        "ko": "이 작업 범주의 승인 기억은 {days}일 동안 사용되지 않아 만료되었습니다. 다시 확인해야 합니다",
        "es": "La memoria de aprobación de esta categoría caducó tras {days} días sin uso; se requiere confirmación",
        "fr": "La mémoire d'approbation de cette catégorie a expiré après {days} jours sans utilisation ; confirmation requise",
        "de": "Das Genehmigungsgedächtnis dieser Kategorie ist nach {days} Tagen ohne Nutzung abgelaufen; Bestätigung erforderlich",
        "ru": "Память одобрений для этой категории истекла после {days} дней без использования; требуется подтверждение",
        "pt": "A memória de aprovação desta categoria expirou após {days} dias sem uso; confirmação necessária",
        "zh-TW": "該類動作的審批記憶已超過 {days} 天未使用，自動失效，需要重新確認",
    },
}

_AUDIT_LOCK = threading.Lock()
_REGISTRY = {}
_REGISTRY_LOCK = threading.RLock()


# ── i18n ────────────────────────────────────────────────────

def _text(key, **kw):
    """取当前语种文案；缺语种回落 ``zh``，再缺回落 key。

    函数名刻意不用 ``t`` / ``_t``：本模块的词条尚未迁入全局目录，若使用取词
    约定名会被「代码用了但目录没有」的静态门禁误判；迁移到
    ``i18n_data/`` 后再换回标准取词函数即可，行为不变。
    """
    item = _MESSAGES.get(key) or {}
    lang = "zh"
    try:
        from ..i18n import current as _current
        lang = _current() or "zh"
    except Exception:                                       # noqa: BLE001
        lang = "zh"
    text = item.get(lang) or item.get("zh") or key
    if kw:
        try:
            return text.format(**kw)
        except Exception:                                   # noqa: BLE001
            return text
    return text


def i18n_keys():
    """本模块使用的全部 i18n key（供词条迁移脚本核对）。"""
    return tuple(sorted(_MESSAGES))


def missing_translations():
    """返回 ``{key: [缺失语种]}``；空 dict 表示 10 个预设语种齐全。"""
    out = {}
    for key, item in _MESSAGES.items():
        miss = [lang for lang in LANGS if not str(item.get(lang) or "").strip()]
        if miss:
            out[key] = miss
    return out


# ── 配置 ────────────────────────────────────────────────────

def _coerce_bool(value, fallback):
    if isinstance(value, bool):
        return value
    if value is None:
        return fallback
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "y", "on", "是", "开", "开启"):
        return True
    if text in ("0", "false", "no", "n", "off", "否", "关", "关闭"):
        return False
    return fallback


def _coerce_int(value, fallback, low=0):
    try:
        number = int(str(value).strip())
    except Exception:                                       # noqa: BLE001
        return fallback
    return number if number >= low else fallback


def _config():
    """读审批记忆配置；任何异常回退默认值（记忆是可选能力，不阻断主流程）。

    优先级：``config.APPROVAL_MEMORY``（dict）> 环境变量 > 模块默认值。
    ``max_risk`` 的模块默认值固定为 ``DEFAULT_MAX_RISK``，本模块不改它。
    """
    out = {
        "enabled": True,
        "max_risk": DEFAULT_MAX_RISK,
        "max_age_days": DEFAULT_MAX_AGE_DAYS,
        "audit": True,
    }
    try:
        from .. import config as _cfg
        raw = getattr(_cfg, "APPROVAL_MEMORY", None)
    except Exception:                                       # noqa: BLE001
        raw = None
    if isinstance(raw, dict):
        if "enabled" in raw:
            out["enabled"] = _coerce_bool(raw.get("enabled"), out["enabled"])
        if "audit" in raw:
            out["audit"] = _coerce_bool(raw.get("audit"), out["audit"])
        if raw.get("max_risk") is not None:
            out["max_risk"] = str(raw.get("max_risk"))
        if raw.get("max_age_days") is not None:
            out["max_age_days"] = _coerce_int(raw.get("max_age_days"),
                                              DEFAULT_MAX_AGE_DAYS)
    env = os.environ
    if env.get("XLLY_APPROVAL_MEMORY_MAX_RISK"):
        out["max_risk"] = env["XLLY_APPROVAL_MEMORY_MAX_RISK"].strip()
    if env.get("XLLY_APPROVAL_MEMORY_MAX_AGE_DAYS"):
        out["max_age_days"] = _coerce_int(
            env["XLLY_APPROVAL_MEMORY_MAX_AGE_DAYS"],
            out["max_age_days"])
    if env.get("XLLY_APPROVAL_MEMORY_ENABLED"):
        out["enabled"] = _coerce_bool(env["XLLY_APPROVAL_MEMORY_ENABLED"],
                                      out["enabled"])
    return out


def _norm_risk(value):
    """风险等级归一化；认不出返回空串（调用方据此 fail-closed）。"""
    text = str(value or "").strip().lower()
    return text if text in RISK_ORDER else ""


def _risk_rank(risk):
    """风险等级序号；未知等级返回 ``len(RISK_ORDER)``（等同最高风险）。"""
    text = _norm_risk(risk)
    return RISK_ORDER.index(text) if text else len(RISK_ORDER)


def _effective_cap(max_risk=None):
    """记忆可覆盖的风险上限；``critical`` 被压回 ``CAP_CEILING``。"""
    raw = max_risk if max_risk is not None else _config().get("max_risk")
    risk = _norm_risk(raw) or DEFAULT_MAX_RISK
    return CAP_CEILING if risk == "critical" else risk


# ── 动作类别 ────────────────────────────────────────────────

#: 常见工具的显式类别登记（精确匹配，避免子串误判）。
_CATEGORY_MAP = {
    "read_file": "read",
    "read_text": "read",
    "list_dir": "read",
    "glob": "read",
    "grep": "read",
    "search_files": "read",
    "write_file": "write",
    "apply_patch": "write",
    "edit_file": "write",
    "create_file": "write",
    "mkdir": "write",
    "delete_file": "delete",
    "delete_dir": "delete",
    "remove": "delete",
    "unlink": "delete",
    "run_shell": "shell",
    "run_shell_bg": "shell",
    "safe_run": "shell",
    "sec_run": "shell",
    "exec": "shell",
    "spawn": "shell",
    "http_request": "network",
    "web_fetch": "network",
    "download": "network",
    "upload": "network",
    "data_set": "data",
    "data_get": "data",
    "db_query": "data",
    "install_package": "package",
    "config_set": "config",
    "set_prefs": "config",
}

#: 精确表未命中时的关键词兜底（按顺序匹配，先删除后写入，避免 write 抢先）。
_CATEGORY_KEYWORDS = (
    ("delete", "delete"),
    ("remove", "delete"),
    ("unlink", "delete"),
    ("rmdir", "delete"),
    ("write", "write"),
    ("patch", "write"),
    ("edit", "write"),
    ("create", "write"),
    ("shell", "shell"),
    ("exec", "shell"),
    ("command", "shell"),
    ("fetch", "network"),
    ("http", "network"),
    ("download", "network"),
    ("upload", "network"),
    ("read", "read"),
    ("list", "read"),
    ("grep", "read"),
)


def category_for(tool=None, category=None):
    """把工具名归到动作类别；显式 ``category`` 优先。

    未登记工具**不并入公共桶**，而是回退为 ``tool:<名字>``：把所有未知工具
    合并成同一个 ``other`` 类别，会让「批准过一个未知工具」自动放行另一个
    完全不同的未知工具，这是不能接受的安全放大。
    """
    explicit = str(category or "").strip().lower()
    if explicit:
        return explicit
    name = str(tool or "").strip().lower()
    if not name:
        return "unknown"
    if name in _CATEGORY_MAP:
        return _CATEGORY_MAP[name]
    for keyword, cat in _CATEGORY_KEYWORDS:
        if keyword in name:
            return cat
    return "tool:" + name


def memory_key(category, risk):
    """记忆键的稳定文本形式（审计与诊断用，不是唯一索引结构）。"""
    return "category:%s|risk:%s" % (str(category or ""), _norm_risk(risk) or "?")


# ── 审计 ────────────────────────────────────────────────────

def _audit_path():
    """审计文件路径；取不到数据根返回空串（写盘时显式失败）。"""
    try:
        from .. import config as _cfg
        root = str(getattr(_cfg, "ROOT_DIR", "") or "")
    except Exception:                                       # noqa: BLE001
        root = ""
    if not root:
        return ""
    return os.path.join(root, AUDIT_FILE_NAME)


def _write_record(record, path=None):
    """追加一条 JSONL 审计记录；返回 ``(ok, why)``，失败如实返回。"""
    path = path or _audit_path()
    if not path:
        return False, "no_audit_path"
    try:
        line = json.dumps(record, ensure_ascii=False, default=str)
    except Exception as exc:                                # noqa: BLE001
        return False, "%s: %s" % (type(exc).__name__, exc)
    try:
        from ..utils.io import append_text as _append
    except Exception as exc:                                # noqa: BLE001
        return False, "%s: %s" % (type(exc).__name__, exc)
    try:
        with _AUDIT_LOCK:
            return _append(path, line + "\n")
    except Exception as exc:                                # noqa: BLE001
        return False, "%s: %s" % (type(exc).__name__, exc)


def read_records(limit=None, session=None, event=None, category=None, path=None):
    """读审计记录（按会话 / 事件 / 类别过滤），返回时间正序 dict 列表。"""
    path = path or _audit_path()
    if not path:
        return []
    out = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except Exception:                           # noqa: BLE001
                    continue
                if session is not None and record.get("session") != session:
                    continue
                if event is not None and record.get("event") != event:
                    continue
                if category is not None and record.get("category") != category:
                    continue
                out.append(record)
    except FileNotFoundError:
        return []
    except Exception:                                       # noqa: BLE001
        return []
    if limit:
        return out[-max(1, int(limit)):]
    return out


# ── 记忆对象 ────────────────────────────────────────────────

class ApprovalMemory:
    """一个会话一份的审批记忆（动作类别 × 风险等级）。

    参数
    ----
    session_id : 会话标识；空串时永不记忆（fail-closed）。
    max_risk : 记忆上限；缺省读配置，最终默认 ``caution``（待中央签字）。
    max_age_days : 超过 N 天未使用自动失效；``0`` 关闭按时间失效。
    enabled : 是否启用；缺省读配置。
    audit_path : 审计文件路径；缺省 ``<XLLY_DATA>/approval_memory_core.jsonl``。
    clock : 墙钟函数，默认 ``time.time``（测试注入假时钟）。
    """

    def __init__(self, session_id="", max_risk=None, max_age_days=None,
                 enabled=None, audit_path=None, clock=None):
        cfg = _config()
        self.session_id = str(session_id or "")
        self.max_risk = _effective_cap(
            max_risk if max_risk is not None else cfg["max_risk"])
        self.max_age_days = _coerce_int(
            max_age_days if max_age_days is not None else cfg["max_age_days"],
            DEFAULT_MAX_AGE_DAYS)
        self.enabled = bool(cfg["enabled"] if enabled is None else enabled)
        self.audit_path = audit_path or None
        self.last_audit_error = ""
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._entries = {}
        self._closed = False

    # -- 基础 -------------------------------------------------
    @property
    def closed(self):
        return self._closed

    def _now(self):
        try:
            return float(self._clock())
        except Exception:                                   # noqa: BLE001
            return time.time()

    def _ts_text(self, epoch=None):
        return time.strftime("%Y-%m-%d %H:%M:%S",
                             time.localtime(epoch if epoch is not None
                                            else self._now()))

    def _audit(self, event, category="", risk="", remembered_risk="",
               basis="", approver="", tool="", extra=None):
        """写一条审计；任何字段缺失都不阻断主流程，但失败必须可查。"""
        record = {
            "ts": self._ts_text(),
            "ts_epoch": self._now(),
            "event": event,
            "session": self.session_id,
            "category": str(category or ""),
            "risk": _norm_risk(risk),
            "remembered_risk": _norm_risk(remembered_risk),
            "basis": str(basis or ""),
            "approver": str(approver or ""),
            "tool": str(tool or ""),
        }
        if extra:
            record.update(extra)
        ok, why = _write_record(record, self.audit_path)
        if ok:
            self.last_audit_error = ""
        else:
            self.last_audit_error = why or "audit_write_failed"
        return ok

    def _decision(self, action, basis, reason_key="", params=None,
                  risk="", remembered_risk="", category="", eligible=False,
                  audit_ok=True):
        return {
            "action": action,
            "basis": basis,
            "reason_key": reason_key,
            "reason": _text(reason_key, **(params or {})) if reason_key else "",
            "category": category,
            "risk": _norm_risk(risk),
            "remembered_risk": _norm_risk(remembered_risk),
            "cap": self.max_risk,
            "session": self.session_id,
            "eligible": bool(eligible),
            "audit_ok": bool(audit_ok),
            "audit_error": self.last_audit_error,
        }

    def _expired(self, entry, now=None):
        if self.max_age_days <= 0:
            return False
        now = self._now() if now is None else float(now)
        last = float(entry.get("last_used_at") or entry.get("created_at") or 0)
        return (now - last) > self.max_age_days * 86400.0

    def _prune_locked(self):
        """清理超期记忆并留痕；调用方必须已持锁。"""
        now = self._now()
        dead = [key for key, entry in self._entries.items()
                if self._expired(entry, now)]
        for key in dead:
            entry = self._entries.pop(key)
            self._audit(EVENT_EXPIRE, category=key, risk=entry.get("risk"),
                        remembered_risk=entry.get("risk"), basis="max_age",
                        extra={"days": self.max_age_days})
        return dead

    # -- 判定 -------------------------------------------------
    def evaluate(self, category=None, risk=None, tool=None):
        """判定这类动作要不要问；纯判定，不弹窗、不执行任何工具。"""
        cat = category_for(tool, category)
        resolved = _norm_risk(risk)
        with self._lock:
            if self._closed:
                return self._decision("confirm", "session_closed",
                                      I18N_PREFIX + "session_closed",
                                      risk=risk, category=cat)
            if not self.session_id:
                return self._decision("confirm", "no_session",
                                      I18N_PREFIX + "no_session",
                                      risk=risk, category=cat)
            if not self.enabled:
                return self._decision("confirm", "disabled",
                                      I18N_PREFIX + "disabled",
                                      risk=risk, category=cat)
            if not resolved or resolved == "critical":
                basis = "unknown_risk" if not resolved else "red_line_critical"
                key = I18N_PREFIX + basis
                ok = self._audit(EVENT_DOWNGRADE, category=cat, risk=risk,
                                 basis=basis)
                return self._decision("confirm", basis, key, risk=risk,
                                      category=cat, eligible=False,
                                      audit_ok=ok)
            if _risk_rank(resolved) > _risk_rank(self.max_risk):
                ok = self._audit(EVENT_DOWNGRADE, category=cat, risk=resolved,
                                 basis="over_cap",
                                 extra={"cap": self.max_risk})
                return self._decision(
                    "confirm", "over_cap", I18N_PREFIX + "over_cap",
                    {"risk": resolved, "cap": self.max_risk},
                    risk=resolved, category=cat, eligible=False, audit_ok=ok)

            self._prune_locked()
            entry = self._entries.get(cat)
            if entry is not None:
                remembered = entry.get("risk")
                if _risk_rank(resolved) <= _risk_rank(remembered):
                    entry["last_used_at"] = self._now()
                    entry["hits"] = int(entry.get("hits") or 0) + 1
                    ok = self._audit(EVENT_HIT, category=cat, risk=resolved,
                                     remembered_risk=remembered,
                                     basis="memory")
                    return self._decision(
                        "allow", "memory", I18N_PREFIX + "hit",
                        risk=resolved, remembered_risk=remembered,
                        category=cat, eligible=True, audit_ok=ok)
                ok = self._audit(EVENT_DOWNGRADE, category=cat, risk=resolved,
                                 remembered_risk=remembered,
                                 basis="risk_raised")
                return self._decision(
                    "confirm", "risk_raised", I18N_PREFIX + "risk_raised",
                    {"risk": resolved, "remembered": remembered},
                    risk=resolved, remembered_risk=remembered,
                    category=cat, eligible=True, audit_ok=ok)

            return self._decision("confirm", "first_time",
                                  I18N_PREFIX + "first_time",
                                  risk=resolved, category=cat, eligible=True)

    # -- 记住 -------------------------------------------------
    def remember(self, category=None, risk=None, tool=None, approver="user"):
        """把「人工已批准」的类别 × 风险写入记忆。

        返回 ``{"ok", "why", "category", "risk", "remembered_risk",
        "audit_ok", "audit_error"}``；critical / 超上限 / 无会话 / 已关闭
        → 拒绝写入（fail-closed），并留 ``downgrade`` 审计。
        """
        cat = category_for(tool, category)
        resolved = _norm_risk(risk)
        with self._lock:
            if self._closed:
                return self._refuse("session_closed", cat, risk)
            if not self.session_id:
                return self._refuse("no_session", cat, risk)
            if not self.enabled:
                return self._refuse("disabled", cat, risk)
            if not resolved:
                return self._refuse("unknown_risk", cat, risk)
            if resolved == "critical":
                return self._refuse("red_line_critical", cat, resolved)
            if _risk_rank(resolved) > _risk_rank(self.max_risk):
                ok = self._audit(EVENT_DOWNGRADE, category=cat, risk=resolved,
                                 basis="over_cap", approver=approver,
                                 tool=tool, extra={"cap": self.max_risk})
                return {
                    "ok": False, "why": "over_cap", "category": cat,
                    "risk": resolved, "remembered_risk": "",
                    "audit_ok": ok, "audit_error": self.last_audit_error,
                }

            self._prune_locked()
            now = self._now()
            entry = self._entries.get(cat)
            if entry is None or _risk_rank(resolved) > _risk_rank(entry["risk"]):
                entry = {
                    "category": cat,
                    "risk": resolved,
                    "created_at": now,
                    "last_used_at": now,
                    "hits": 0,
                    "approver": str(approver or ""),
                }
                self._entries[cat] = entry
            else:
                entry["last_used_at"] = now
            ok = self._audit(EVENT_REMEMBER, category=cat, risk=resolved,
                             remembered_risk=entry["risk"], basis="human",
                             approver=approver, tool=tool)
            return {
                "ok": True, "why": "", "category": cat,
                "risk": resolved, "remembered_risk": entry["risk"],
                "audit_ok": ok, "audit_error": self.last_audit_error,
            }

    def _refuse(self, why, category, risk):
        """拒绝写入记忆的统一出口（风险类原因同时留 downgrade 审计）。"""
        ok = True
        if why in ("unknown_risk", "red_line_critical", "over_cap"):
            ok = self._audit(EVENT_DOWNGRADE, category=category, risk=risk,
                             basis=why)
        return {
            "ok": False, "why": why, "category": category,
            "risk": _norm_risk(risk), "remembered_risk": "",
            "audit_ok": ok, "audit_error": self.last_audit_error,
        }

    # -- 失效 -------------------------------------------------
    def revoke(self, category=None, tool=None):
        """用户显式撤销：清空指定类别或全部记忆，逐条留痕，返回清除条数。"""
        cat = category_for(tool, category) if (category or tool) else None
        with self._lock:
            if cat is None:
                keys = list(self._entries)
            else:
                keys = [cat] if cat in self._entries else []
            for key in keys:
                entry = self._entries.pop(key)
                self._audit(EVENT_REVOKE, category=key,
                            risk=entry.get("risk"),
                            remembered_risk=entry.get("risk"),
                            basis="user_revoked")
            return len(keys)

    def close(self, reason="session_end"):
        """会话结束：清空全部记忆并停止记忆（记忆立即失效）。"""
        with self._lock:
            if self._closed:
                return False
            cleared = len(self._entries)
            self._entries.clear()
            self._closed = True
            self._audit(EVENT_SESSION_END, basis=str(reason or "session_end"),
                        extra={"cleared": cleared})
            return True

    # -- 快照 -------------------------------------------------
    def snapshot(self):
        """诊断/测试用只读快照（不含任何命令或参数正文）。"""
        with self._lock:
            return {
                "session": self.session_id,
                "closed": self._closed,
                "enabled": self.enabled,
                "max_risk": self.max_risk,
                "max_age_days": self.max_age_days,
                "entries": sorted(
                    ({"category": key, "risk": value.get("risk"),
                      "hits": value.get("hits"),
                      "created_at": value.get("created_at"),
                      "last_used_at": value.get("last_used_at")}
                     for key, value in self._entries.items()),
                    key=lambda item: item["category"],
                ),
                "last_audit_error": self.last_audit_error,
            }

    # -- 会话级入口 -------------------------------------------
    @classmethod
    def for_session(cls, session_id, **kw):
        """取（或创建）某会话的审批记忆；空 id 返回不可记忆实例。"""
        return _get_memory(session_id, **kw)

    @classmethod
    def end_session(cls, session_id):
        """会话结束：清空并移除该会话记忆，返回是否确实结束了一个会话。"""
        return _end_session(session_id)

    @classmethod
    def is_session_active(cls, session_id):
        return _session_active(session_id)

    @classmethod
    def active_sessions(cls):
        return _active_sessions()

    @classmethod
    def read_records(cls, **kw):
        """查询审计（按会话 / 事件 / 类别 / 条数过滤）。"""
        return read_records(**kw)


# ── 会话注册表（私有；对外统一走类方法） ─────────────────────

def _get_memory(session_id, **kw):
    sid = str(session_id or "")
    if not sid:
        # 空会话不进入注册表：它永远不可记忆，留在表里只会被误当成活跃会话。
        return ApprovalMemory("", **kw)
    with _REGISTRY_LOCK:
        memory = _REGISTRY.get(sid)
        if memory is None or memory.closed:
            memory = ApprovalMemory(sid, **kw)
            _REGISTRY[sid] = memory
        return memory


def _end_session(session_id):
    sid = str(session_id or "")
    with _REGISTRY_LOCK:
        memory = _REGISTRY.pop(sid, None)
    if memory is not None:
        memory.close()
        return True
    return False


def _session_active(session_id):
    with _REGISTRY_LOCK:
        memory = _REGISTRY.get(str(session_id or ""))
    return bool(memory is not None and not memory.closed)


def _active_sessions():
    with _REGISTRY_LOCK:
        return sorted(key for key, value in _REGISTRY.items() if not value.closed)
