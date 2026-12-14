# -*- coding: utf-8 -*-
"""工具注册表分片懒加载层（v2，只新增，不改现有 `tools/` 注册路径）。

为什么有这一层
--------------
现有 `tools/registry.py` 是**扁平**注册表：`tools/__init__.py::load_builtin()`
一次性 import `tools/` 与 `capabilities/` 下的全部工具模块，模块里的 `@tool`
装饰器在 import 那一刻把 schema + 实现塞进 `TOOL_MAP`。所以「冷启动到注册表
可用」的成本 = 这批 import 的总和，而「本次到底需要哪几个域」既没人量过、
也无从控制。

本模块只做三件事：

* :func:`list_domains` —— **只扫文件名**，不 import 任何工具模块；
* :func:`load_domain`  —— 只 import 指定域的模块（import 即注册，沿用现有
  `@tool` 语义，不复制、不改写注册逻辑）；
* :func:`stats`        —— 已加载域 / 模块数 / 注册表工具数 / 核心集覆盖。

与现有链路的关系：**待接线**（本轮不改）
----------------------------------------
本模块**没有**被 `load_builtin()` / `ensure_loaded()` / `get_tools()` 调用。
要让分片真正生效，需要把「一次性扫全部模块」换成「先 `load_domain("common")`，
其余按需」，改动点在：

1. `tools/__init__.py::load_builtin()` —— 遍历 `_tool_module_names()` 的地方；
2. `tools/__init__.py::ensure_loaded()` —— 判定「注册表可用」的判据；
3. 各消费方（`get_tools` / `find_tools` / `/v1/tools` / `execute`）—— 未加载域
   的工具对模型**不可见**，必须具备「按需补载 + 重查」的兜底，否则会复现项目
   历史上最忌讳的「能力在、链路不在」。

以上三处都在 `tools/` 下或依赖其加载语义，按本轮约束（不改 `tools/` 下任何
文件）一律不落地，只作为接线说明留在这里。

分域规则（确定性，只依赖文件名，不看内容、不 import）
----------------------------------------------------
域的划分是**文件系统事实**，不是人工维护的清单：

* `tools/<name>.py`          —— 按最长前缀表 :data:`_PREFIX_RULES` 归类，
  不命中任何前缀的进 `common`；
* `tools/<sub>/<name>.py`    —— 域名为 `tools-<sub>`（如 `tools-linux`）；
* `capabilities/<sub>/...`   —— 域名为 `cap-<sub>`（如 `cap-pdf`）。

`common` 是**兜底域**，也是当前最重的一个（65/157 个模块），分片收益的天花板由它决定。

实测结论（2026-11-10；同一批次、开启 tracemalloc、每场景 3 次取中位）
----------------------------------------------------------------------
* 分片前全量冷启动到「注册表可用」：**0.7846 s**，157 模块 / 604 工具 /
  24 668 个 GC 对象 / 峰值 12.10 MB（三次原始读数 0.7846 / 0.8718 / 0.7809）；
* 只加载 `common`：0.4720 s、峰值 8.22 MB，但只注册 206/604 个工具、
  核心集只有 **11/33** 就位 —— **`common` 不能当作「永远先加载」的地板**；
* 覆盖全部 33 个核心工具的最小域集合是 :data:`MIN_CORE_DOMAINS` 共 99 个模块，
  0.5036 s，省 35.8%，但仍有 263 个工具不可见；
* 现实合并（`common` + code/git/context/data/web/office/media/android，115 模块）
  0.6618 s，只省 **15.7%**，而且还没算本机必需的 `win`（28 模块，加上后约 5%）；
* 把全部域过一遍分片层 = 0.7948 s，比全量慢 1.3%，即本层自身开销 < 2%（可忽略）；
* 因此**现实负载下节省低于 20%**，结论是「不值得」为它改 `tools/` 的加载链路。
  本模块只作为「可量、可诊断」的注册表视图保留，不接线。

已知边界
--------
* `capabilities/__init__.py` 在 import 时执行 `load_all()`，所以 `cap-*` 四个域
  **不独立**：加载任意一个，四个都会进 `sys.modules`（实测只加载 `cap-host`
  之后 `stats()["domains_loaded"]` 就含四个 `cap-*`）。要真正分片得先拆掉这个
  包级副作用，属于本轮禁改范围。
* `newly_loaded` 只记「本次直接 import 的模块」；传递依赖会顺带进 `sys.modules`
  （例如 `git_blame` → `git_snapshot`），这类模块会落在 `already_loaded`。

零第三方依赖；不判断 `os.name` / `platform.system`；路径全部来自 `__file__`。
"""

from __future__ import annotations

import importlib
import os
import sys
import threading
import time

__all__ = [
    "DOMAIN_COMMON",
    "LANGS",
    "MIN_CORE_DOMAINS",
    "TERMS",
    "list_domains",
    "load_domain",
    "stats",
    "t",
]

#: 兜底域名：不命中任何前缀的模块都归这里。
DOMAIN_COMMON = "common"

#: 能覆盖全部 `CORE_TOOLS` 的最小域集合（2026-11-10 实测得出）。
#: 这是**当时快照**，不是永久契约：`CORE_TOOLS` 增删后请用
#: `stats()["core"]["missing"]` 复验，缺口非空就说明这张表要跟着改。
MIN_CORE_DOMAINS = ("common", "context", "media", "code", "devices", "agents")

#: 支持的语种（与 `xlly_harness.i18n.LANGS` 同序，避免两套口径）。
LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

#: 用户可见文案词条块。结构与 `xlly_harness.i18n._MESSAGES` 完全一致
#: （`{key: {lang: text}}`），**不直接改语种文件**：导入时按 key/语种
#: `setdefault` 进 `i18n._MESSAGES`（缺才补、不覆盖官方译文），与
#: `server/routes_tools_v2.py` 同一条安装路径；`i18n_registry.LOCAL_CATALOGS`
#: 已登记本表，⑤ 才不会把「已译但不在语种文件里」判成未定义。
TERMS = {
    "toolreg.err.unknown_domain": {
        "zh": "未知工具域：{name}（可用：{domains}）",
        "en": "Unknown tool domain: {name} (available: {domains})",
        "ja": "不明なツールドメイン：{name}（利用可能：{domains}）",
        "ko": "알 수 없는 도구 도메인: {name} (사용 가능: {domains})",
        "es": "Dominio de herramientas desconocido: {name} (disponibles: {domains})",
        "fr": "Domaine d'outils inconnu : {name} (disponibles : {domains})",
        "de": "Unbekannte Tool-Domäne: {name} (verfügbar: {domains})",
        "ru": "Неизвестный домен инструментов: {name} (доступны: {domains})",
        "pt": "Domínio de ferramentas desconhecido: {name} (disponíveis: {domains})",
        "zh-TW": "未知工具域：{name}（可用：{domains}）",
    },
    "toolreg.err.bad_name": {
        "zh": "域名必须是非空字符串，收到：{kind}",
        "en": "Domain name must be a non-empty string, got: {kind}",
        "ja": "ドメイン名は空でない文字列である必要があります（受信：{kind}）",
        "ko": "도메인 이름은 비어 있지 않은 문자열이어야 합니다(받은 값: {kind})",
        "es": "El nombre del dominio debe ser una cadena no vacía (recibido: {kind})",
        "fr": "Le nom de domaine doit être une chaîne non vide (reçu : {kind})",
        "de": "Der Domänenname muss eine nicht leere Zeichenkette sein (erhalten: {kind})",
        "ru": "Имя домена должно быть непустой строкой (получено: {kind})",
        "pt": "O nome do domínio deve ser uma string não vazia (recebido: {kind})",
        "zh-TW": "域名必須是非空字串，收到：{kind}",
    },
    "toolreg.err.empty_domain": {
        "zh": "域 {name} 下没有可导入的模块",
        "en": "Domain {name} has no importable modules",
        "ja": "ドメイン {name} にインポート可能なモジュールがありません",
        "ko": "도메인 {name} 에 가져올 수 있는 모듈이 없습니다",
        "es": "El dominio {name} no tiene módulos importables",
        "fr": "Le domaine {name} ne contient aucun module importable",
        "de": "Domäne {name} enthält keine importierbaren Module",
        "ru": "В домене {name} нет импортируемых модулей",
        "pt": "O domínio {name} não possui módulos importáveis",
        "zh-TW": "域 {name} 下沒有可匯入的模組",
    },
}


def _register_terms():
    """把 ``TERMS`` 补进 ``i18n._MESSAGES``（缺 key / 缺语种才补）。"""
    try:
        from .. import i18n as _i18n
        catalog = getattr(_i18n, "_MESSAGES", None)
        if not isinstance(catalog, dict):
            return
        for key, item in TERMS.items():
            slot = catalog.setdefault(key, {})
            if isinstance(slot, dict):
                for lang, text in item.items():
                    slot.setdefault(lang, text)
    except Exception:                                       # noqa: BLE001
        # i18n 尚未初始化不应阻断注册表导入；词条块已在源码里可查。
        return


_register_terms()

# ── 路径事实（全部来自 __file__，与安装方式无关）────────────────────────
_PKG = (__package__ or "xlly_harness").split(".")[0]
_PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TOOLS_DIR = os.path.join(_PKG_DIR, "tools")
_CAPS_DIR = os.path.join(_PKG_DIR, "capabilities")

#: 与 `tools/__init__.py::_SKIP` 保持一致：注册表本体与包初始化不算工具模块。
_SKIP_BASENAME = frozenset({"registry", "__init__"})

#: 最长前缀优先。只对 `tools/` **顶层**模块名生效（子包与 capabilities 走目录名）。
_PREFIX_RULES = tuple(sorted((
    ("win_", "win"),
    ("android", "android"),
    ("git_", "git"),
    ("browser_", "web"),
    ("web", "web"),
    ("media", "media"),
    ("vision", "media"),
    ("dataviz", "media"),
    ("data", "data"),
    ("ckg_", "data"),
    ("rag_", "data"),
    ("knowledge_", "data"),
    ("extra_dataset", "data"),
    ("extra_archive", "data"),
    ("context", "context"),
    ("ctxcache_", "context"),
    ("memory_", "context"),
    ("session_", "context"),
    ("pc_", "devices"),
    ("device_", "devices"),
    ("agents_lang", "devices"),
    ("team", "agents"),
    ("subagent", "agents"),
    ("skills_", "agents"),
    ("persona_", "agents"),
    ("growth_", "agents"),
    ("office", "office"),
    ("apply_patch", "code"),
    ("code_", "code"),
    ("find_symbol", "code"),
    ("read_", "code"),
    ("file_", "code"),
    ("files", "code"),
    ("repo_map", "code"),
    ("verify_change", "code"),
    ("review_change", "code"),
    ("run_single_test", "code"),
), key=lambda pair: -len(pair[0])))

_LOCK = threading.RLock()
_INDEX = None          # 域 -> [dotted 模块名]（惰性构建，只读快照）
_LAST_ERRORS = {}      # 模块名 -> "Type: msg"（供 stats 诊断，不抛不改）

# ── 文案 ────────────────────────────────────────────────────────────────
_DEFAULT_LANG = "zh"


def _lang(explicit=None):
    """当前语种：显式参数 > `xlly_harness.i18n.current()` > 默认 zh。"""
    if isinstance(explicit, str) and explicit in LANGS:
        return explicit
    try:
        from ..i18n import current as _current
        code = _current()
        if code in LANGS:
            return code
    except Exception:                                        # noqa: BLE001
        pass
    return _DEFAULT_LANG


def t(key, lang=None, **fmt):
    """取词条文案：`lang` 缺失时回落到 zh；插值失败返回原文而不是抛。"""
    item = TERMS.get(key) or {}
    text = item.get(_lang(lang)) or item.get(_DEFAULT_LANG) or key
    try:
        return text.format(**fmt)
    except (KeyError, IndexError, ValueError):
        return text


# ── 扫描与分域（纯文件系统，不 import 工具模块）─────────────────────────
def _scan_modules():
    """返回全部工具模块的 dotted 名，口径与 `tools/__init__.py::_tool_module_names` 一致。

    只读目录，**不 import** —— 这是「未加载的域不 import 对应模块」的落点。
    """
    mods = []
    try:
        entries = sorted(os.listdir(_TOOLS_DIR))
    except OSError:
        return mods
    for name in entries:
        full = os.path.join(_TOOLS_DIR, name)
        if os.path.isfile(full) and name.endswith(".py"):
            base = name[:-3]
            if base in _SKIP_BASENAME or base.startswith("_"):
                continue
            mods.append("%s.tools.%s" % (_PKG, base))
        elif os.path.isdir(full) and not name.startswith("_") and name != "__pycache__":
            try:
                sub_files = sorted(os.listdir(full))
            except OSError:
                continue
            for sub in sub_files:
                if not sub.endswith(".py") or sub == "__init__.py" or sub.startswith("_"):
                    continue
                mods.append("%s.tools.%s.%s" % (_PKG, name, sub[:-3]))
    if os.path.isdir(_CAPS_DIR):
        for root, dirs, files in os.walk(_CAPS_DIR):
            dirs[:] = sorted(d for d in dirs
                             if d != "__pycache__" and not d.startswith("_"))
            for fname in sorted(files):
                if fname != "tools.py" and not fname.endswith("_tools.py"):
                    continue
                rel = os.path.relpath(os.path.join(root, fname), _PKG_DIR)
                mods.append(_PKG + "." + rel[:-3].replace(os.sep, "."))
    return mods


def _domain_of(mod):
    """模块名 -> 域名（确定性规则，见模块 docstring）。"""
    tools_prefix = _PKG + ".tools."
    caps_prefix = _PKG + ".capabilities."
    if mod.startswith(caps_prefix):
        rest = mod[len(caps_prefix):]
        return "cap-" + rest.split(".", 1)[0]
    if mod.startswith(tools_prefix):
        rest = mod[len(tools_prefix):]
        if "." in rest:
            return "tools-" + rest.split(".", 1)[0]
        for prefix, domain in _PREFIX_RULES:
            if rest.startswith(prefix):
                return domain
        return DOMAIN_COMMON
    return "other"


def _inventory(refresh=False):
    """构建（或复用）域 -> 模块列表的只读快照。"""
    global _INDEX
    with _LOCK:
        if _INDEX is None or refresh:
            index = {}
            for mod in _scan_modules():
                index.setdefault(_domain_of(mod), []).append(mod)
            for mods in index.values():
                mods.sort()
            _INDEX = index
        return {dom: list(mods) for dom, mods in _INDEX.items()}


# ── 公开 API ────────────────────────────────────────────────────────────
def list_domains(refresh=False):
    """列出全部域及其模块清单。**不 import 任何工具模块**。

    返回 ``{域名: {"count": n, "loaded": n, "pending": n, "modules": [...]}}``。
    `loaded` 的口径是「该模块已在 `sys.modules` 里」，不读取注册表、不触发导入。
    """
    index = _inventory(refresh=refresh)
    out = {}
    for domain in sorted(index):
        mods = index[domain]
        loaded = sum(1 for mod in mods if mod in sys.modules)
        out[domain] = {
            "count": len(mods),
            "loaded": loaded,
            "pending": len(mods) - loaded,
            "modules": mods,
        }
    return out


def _registry():
    """惰性取注册表本体（`tools/__init__.py` 只定义函数，导入成本可忽略）。"""
    from ..tools import registry as _reg
    return _reg


def load_domain(name, refresh=False):
    """只 import 指定域的模块；import 即注册（沿用现有 `@tool` 语义）。

    返回结构化结果，不抛异常：

    * ``ok``             —— 该域存在且没有导入失败；
    * ``newly_loaded``   —— 本次真正 import 的模块；
    * ``already_loaded`` —— 之前已在 `sys.modules` 里的模块；
    * ``failed``         —— ``{模块名: "Type: msg"}``，失败模块不缓存，可重试；
    * ``tools_registered`` —— 当前登记表里的工具总数（不是本次新增数）；
    * ``elapsed_ms`` / ``error``。
    """
    started = time.perf_counter()
    if not isinstance(name, str) or not name:
        return {
            "ok": False, "domain": name, "newly_loaded": [], "already_loaded": [],
            "failed": {}, "tools_registered": _safe_tool_count(), "elapsed_ms": 0.0,
            "error": {"key": "toolreg.err.bad_name", "text": t(
                "toolreg.err.bad_name", kind=type(name).__name__)},
        }
    index = _inventory(refresh=refresh)
    if name not in index:
        domains = ", ".join(sorted(index))
        return {
            "ok": False, "domain": name, "newly_loaded": [], "already_loaded": [],
            "failed": {}, "tools_registered": _safe_tool_count(), "elapsed_ms": 0.0,
            "error": {"key": "toolreg.err.unknown_domain",
                      "text": t("toolreg.err.unknown_domain", name=name, domains=domains)},
        }
    mods = index[name]
    if not mods:
        return {
            "ok": False, "domain": name, "newly_loaded": [], "already_loaded": [],
            "failed": {}, "tools_registered": _safe_tool_count(),
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
            "error": {"key": "toolreg.err.empty_domain",
                      "text": t("toolreg.err.empty_domain", name=name)},
        }
    newly, already, failed = [], [], {}
    with _LOCK:
        for mod in mods:
            if mod in sys.modules:
                already.append(mod)
                continue
            try:
                importlib.import_module(mod)
                newly.append(mod)
                _LAST_ERRORS.pop(mod, None)
            except Exception as exc:                         # noqa: BLE001
                failed[mod] = "%s: %s" % (type(exc).__name__, exc)
                _LAST_ERRORS[mod] = failed[mod]
        elapsed = round((time.perf_counter() - started) * 1000, 3)
        return {
            "ok": not failed,
            "domain": name,
            "newly_loaded": newly,
            "already_loaded": already,
            "failed": failed,
            "tools_registered": _safe_tool_count(),
            "elapsed_ms": elapsed,
            "error": None,
        }


def _safe_tool_count():
    """注册表工具数；注册表自己不可用时返回 -1（不把诊断变成故障点）。"""
    try:
        return len(_registry().TOOL_MAP)
    except Exception:                                        # noqa: BLE001
        return -1


def stats():
    """诊断快照：域/模块/工具的加载进度 + 核心集覆盖。

    ``core.missing`` 是**当前未注册**的核心工具名 —— 只读 `CORE_TOOLS` 与
    `TOOL_MAP`，不 import 任何工具模块，因此可以在完全空载时安全调用。
    """
    index = _inventory()
    all_mods = [mod for mods in index.values() for mod in mods]
    loaded_mods = [mod for mod in all_mods if mod in sys.modules]
    domains_loaded = sorted(dom for dom, mods in index.items()
                            if mods and all(mod in sys.modules for mod in mods))
    try:
        reg = _registry()
        core_total = sorted(getattr(reg, "CORE_TOOLS", ()) or ())
        registered = [n for n in core_total if n in reg.TOOL_MAP]
    except Exception:                                        # noqa: BLE001
        core_total, registered = [], []
    return {
        "domains_total": len(index),
        "domains_loaded": domains_loaded,
        "modules_total": len(all_mods),
        "modules_loaded": len(loaded_mods),
        "tools_registered": _safe_tool_count(),
        "core": {
            "total": len(core_total),
            "registered": len(registered),
            "missing": [n for n in core_total if n not in registered],
        },
        "pending_import_errors": dict(_LAST_ERRORS),
        "wiring": "pending",   # 见模块 docstring「待接线」：本轮不改 tools/
        "i18n_keys": sorted(TERMS),
    }
