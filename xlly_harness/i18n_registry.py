# -*- coding: utf-8 -*-
"""i18n 键注册中心与校验器（2026-11-10）。

定位
----
把「新增文本必须走 i18n」从口头规则变成能变红的机器校验。本模块只读资源与源码，
不改任何运行时状态、不改任何既有模块，也不依赖 `t()`。

能力
----
1. `catalog()`                 从 `xlly_harness/i18n.py` 的内联 `zh/en` 与
                               `xlly_harness/i18n_data/<lang>.py` 的 `TEXTS`
                               反解出 `{key: {lang: text}}`；
2. `registered_keys()`         已注册 key 集合；
3. `coverage()`                每个预设语种缺哪些 key（`{lang: [key...]}`）；
4. `placeholder_mismatches()`  同一 key 各语种占位符是否一致；
5. `suspected_untranslated()`  跨语种逐字相同的 key（疑似漏译，排除已知不译词表）；
6. `unregistered_literals()`   页面代码里的中文硬编码字面量清单；
7. `key_references()`          全库 `t("...")` / `_t("...")` 的字面量 key 引用；
8. `undefined_keys()`          「代码用了、目录没有」的 key 全表（区分有无兜底）
                               与「首参非字面量」的盲区调用点；
9. `local_catalogs()` /        只读解析模块内本地多语种表（`_L10N` / `_FALLBACK` /
   `merged_catalog()`          `_MESSAGES`），供语义维度覆盖 `table.v2.*`；
10. `semantic_units()`         语义单位断言：每个 key 单独声明方向，逐语种做
                               「必须含本方向词、不得含反方向词」双向断言；
11. `literal_over_baseline()`  ① 的**基数棘轮**：按文件条数比对 `LITERAL_BASELINE`，
                               超出即红、基线外新文件即红；只允许下调。

第 7/8 项补的是**另一个方向**的缺口：第 2–5 项只查「目录里有的 key 各语种是否
齐」，查不出「代码里用了但目录里根本没有」——后者在 `_t` 无兜底时会让用户直接
看到 `lease.write_allowed` 这种点号串。`lease.*` 与 `widget.dialog.*` 都属于此类。

第 10 项补的是**语义方向**的缺口：「有译文」不等于「译对了」。真实事故：
`table.v2.folded_hint` 的 zh-TW 把「行」写成「列」，而 key 齐、占位符齐、覆盖齐，
既有维度一条都查不出。判据是可枚举的：行/列、条/项、页/屏、字符/字节。
单位词表按语种分列，缺语种声明即报错（跳过等于放行）。

能力边界（写清楚比声称全覆盖有用）：第 10 项能查方向性单位错、单位词缺失、
语种未声明；**查不了**「译得生硬」「语序错乱」「语义偏差」，也查不了数字口径
错（列宽/行数算错）——后者是业务逻辑测试的职责。

为什么不用 `t()`
----------------
`t()` 在缺某语种时**静默回落 zh**（见 `i18n.t` 与
`tests/server_i18n_guard_test.py` 的显式演示），用它做覆盖断言会把「没翻译」
掩盖成「通过」。本模块直接读资源文件，不触发懒加载副作用。

「未注册」的判定口径
--------------------
页面代码里出现的中文字符串常量，只要不是 docstring / 裸字符串注释（AST 里
`Expr(Constant(str))`）/ 日志与审计调用 / `raise` 异常文本 / `assert` 断言文本 /
比较哨兵，就视为「没有走多语言配置项」。即使该文本恰好等于某条翻译值也算违规 ——
否则把译文复制回代码即可绕过规则。

已知豁免路径见 `EXEMPT_PATHS` / `EXEMPT_PREFIXES`；已知不译词表见
`NOT_TRANSLATED`。两者都必须在 diff 里可见，禁止为了变绿静默扩充。

存量口径（第 11 项）是**棘轮**不是白名单：`LITERAL_BASELINE` 记录每个文件当前
允许的条数（2026-11-10 实测 2311 条 / 62 文件），当前量等于基数即绿；任何文件
多一条、或出现基线外的新文件，立即变红；清理后只能把数字下调。这样「存量清不完」
不再让门禁永远红，「新增一条」却能立刻拦住。

零第三方依赖；不调用 `print`（库代码 print 门禁）；纯 Python 文本逻辑，
无平台差异。
"""
from __future__ import annotations

import ast
import glob as _glob
import importlib
import io
import os
import re
import string
import sys

_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_PKG_DIR)

#: 含汉字的最小判定（全角标点单独出现不算用户文案）。
_CJK = re.compile("[\u4e00-\u9fff]")

#: 默认扫描面：页面代码 / 渲染入口。目录或通配符都可以传给 `unregistered_literals`。
DEFAULT_PAGE_GLOBS = (
    "xlly_harness/cli/tui_*.py",
    "xlly_harness/cli/ui_*.py",
    "xlly_harness/cli/footer*.py",
    "xlly_harness/cli/render.py",
    "xlly_harness/cli/body_render.py",
    "xlly_harness/cli/blocks_render.py",
    "xlly_harness/cli/tool_render.py",
    "xlly_harness/cli/live_render.py",
    "xlly_harness/cli/turn_render.py",
    "xlly_harness/cli/statusbar.py",
    "xlly_harness/cli/banner.py",
    "xlly_harness/cli/menu.py",
    "xlly_harness/cli/inputbox.py",
    "xlly_harness/cli/spinner.py",
)

#: 已知豁免路径（相对仓库根，正斜杠）。这些文件本身就是资源或转发层，
#: 不含「页面里写死文案」的问题。
EXEMPT_PATHS = frozenset({
    "xlly_harness/i18n.py",
    "xlly_harness/i18n_registry.py",
    "xlly_harness/cli/tui_i18n.py",
})

#: 已知豁免目录前缀（翻译资源本身）。
EXEMPT_PREFIXES = ("xlly_harness/i18n_data/",)

#: 文本取词函数的本地名（含仓库里已知的导入别名）。
TEXT_FUNCS = frozenset({"t", "_t", "_t0", "_ti18n", "_tt", "_ui_text"})

#: 模块式取词 `i18n.t(...)` / `_i18n.t(...)` 的模块别名。
TEXT_MODULE_ALIASES = frozenset({"i18n", "_i18n", "tui_i18n", "I"})

#: key 引用扫描的默认范围：整个包（任何位置都可能取词，不只页面文件）。
DEFAULT_KEY_ROOTS = ("xlly_harness",)

#: 已知不译词表：跨语种逐字相同但**不是漏译**的项（格式串/单字符标记）。
#: 新增条目必须给出理由，并保证它确实没有自然语言可翻译。
NOT_TRANSLATED = {
    "monitor.duration": "纯格式化串 {h:02d}:{m:02d}:{s:02d}，无自然语言",
    "monitor.event.line": "事件行模板 #{seq} {kind}，仅占位符",
    "monitor.event.generic": "仅一个占位符 {text}",
    "focus.marker": "单字符标记 ▸",
    "focus.marker.replace": "单字符标记 ▶",
}

# ── 语义单位断言（「有译文」≠「译对了」） ──────────────────────
#: 每个 key **单独**声明期望方向：`(维度, 方向)`，可多条（如分页提示同时含页与行）。
#: 禁止写「table.* 一律按行」的通配规则 —— 那会把 `scroll_hint`（列）判错。
SEMANTIC_KEYS = {
    "monitor.tasks.scroll": (("rowcol", "row"),),
    "table.column_n": (("rowcol", "column"),),
    # [2026-11-10 定性·按行] `cli/render/tables.py::_kv_table` 外层遍历数据行
    # （`for r in rows[1:]`）、内层遍历列，每个数据行产出一个连续输出块；同文件
    # `_TABLE_MIN_COL` 上方自述「整体降级成按行展开的卡片」。故方向为 row。
    # 旧声明 column 是「用词投票」误判，已改回；zh-TW 文案同步改「依行展開」。
    # 语言学注记：台湾 Excel UI 用「列=row、欄=column」，本项目按通用 CS 口径
    # 取「行=row」——有意取舍，不是译错，勿再反向修改。
    "table.overflow_fallback": (("rowcol", "row"),),
    "table.v2.scroll_hint": (("rowcol", "column"),),
    "table.v2.page_hint": (("rowcol", "row"), ("pagescreen", "page")),
    "table.v2.folded_hint": (("rowcol", "row"),),
    "turn_budget.bytes_truncated": (("size", "byte"),),
    "context_trim.long_line": (("size", "char"),),
    "status.note.configured": (("size", "char"),),
    "selfeval.reject.regression": (("item", "item"),),
    "leader.sidebar_focus": (("pagescreen", "page"),),
    "sidebar.focus.on": (("pagescreen", "page"),),
}

#: 语义单位词表：`{维度: {语种: {方向: (词...)}}}`。按语种分列，缺语种即报
#: 「该语种未声明单位词」，**不跳过**（跳过等于放行）。
#: 词形按实际文案收录（含复数/变格/派生），不做词干猜测。
UNIT_WORDS = {
    "rowcol": {
        "zh": {"row": ("行",), "column": ("列",)},
        "en": {"row": ("row", "rows", "line", "lines"),
               "column": ("column", "columns", "col", "cols")},
        "ja": {"row": ("行",), "column": ("列", "桁", "カラム")},
        "ko": {"row": ("행", "줄"), "column": ("열", "칸", "컬럼")},
        "es": {"row": ("fila", "filas", "línea", "líneas", "linea", "lineas"),
               "column": ("columna", "columnas", "col", "cols")},
        "fr": {"row": ("ligne", "lignes"),
               "column": ("colonne", "colonnes", "col", "cols")},
        "de": {"row": ("Zeile", "Zeilen", "zeilenweise"),
               "column": ("Spalte", "Spalten", "Sp")},
        "ru": {"row": ("строк", "строка", "строки", "строку", "построчно"),
               "column": ("столб", "столбец", "столбца", "стлб")},
        "pt": {"row": ("linha", "linhas"),
               "column": ("coluna", "colunas", "col", "cols")},
        "zh-TW": {"row": ("行",), "column": ("欄", "列")},
    },
    "item": {
        "zh": {"item": ("项", "項"), "record": ("条", "條")},
        "en": {"item": ("item", "items"), "record": ("record", "records")},
        "ja": {"item": ("項目", "件"), "record": ("件数",)},
        "ko": {"item": ("항목", "개"), "record": ("건",)},
        "es": {"item": ("elemento", "elementos", "caso", "casos"),
               "record": ("registro", "registros")},
        "fr": {"item": ("élément", "éléments", "element", "elements"),
               "record": ("enregistrement", "enregistrements")},
        "de": {"item": ("Eintrag", "Einträge", "Eintraegen"),
               "record": ("Datensatz", "Datensätze")},
        "ru": {"item": ("элемент", "элементов", "элементы"),
               "record": ("запис", "записей")},
        "pt": {"item": ("item", "itens"), "record": ("registro", "registros")},
        "zh-TW": {"item": ("項",), "record": ("筆", "條", "条")},
    },
    "pagescreen": {
        "zh": {"page": ("页",), "screen": ("屏",)},
        "en": {"page": ("page", "pages", "paging"),
               "screen": ("screen", "screens")},
        "ja": {"page": ("ページ",), "screen": ("画面", "スクリーン")},
        "ko": {"page": ("페이지",), "screen": ("화면", "스크린")},
        "es": {"page": ("página", "páginas", "pagina", "paginas", "paginar"),
               "screen": ("pantalla", "pantallas")},
        "fr": {"page": ("page", "pages", "paginer", "pagination"),
               "screen": ("écran", "écrans", "ecran", "ecrans")},
        "de": {"page": ("Seite", "Seiten", "blätter", "blättern"),
               "screen": ("Bildschirm", "Bildschirme")},
        "ru": {"page": ("страниц", "страница", "страницы", "страницу"),
               "screen": ("экран", "экрана", "экранов")},
        "pt": {"page": ("página", "páginas", "pagina", "paginas", "paginar"),
               "screen": ("tela", "telas")},
        "zh-TW": {"page": ("頁",), "screen": ("螢幕", "畫面")},
    },
    "size": {
        "zh": {"char": ("字符",), "byte": ("字节",)},
        "en": {"char": ("character", "characters", "char", "chars"),
               "byte": ("byte", "bytes")},
        "ja": {"char": ("文字",), "byte": ("バイト",)},
        "ko": {"char": ("자", "문자"), "byte": ("바이트",)},
        "es": {"char": ("carácter", "caracteres"), "byte": ("byte", "bytes")},
        "fr": {"char": ("caractère", "caractères", "caractere", "caracteres"),
               "byte": ("octet", "octets")},
        "de": {"char": ("Zeichen",), "byte": ("Byte", "Bytes")},
        "ru": {"char": ("символ", "символов", "симв."),
               "byte": ("байт", "байтов")},
        "pt": {"char": ("caractere", "caracteres", "carácter", "caracteres"),
               "byte": ("byte", "bytes")},
        "zh-TW": {"char": ("字元",), "byte": ("位元組",)},
    },
}

#: 单字 CJK 单位词的「非单位复合词」黑名单：命中这些词的 `行` / `列` 不算单位。
#: 多字 CJK 词（`字符` / `頁面` 等）不做此判定，直接按子串匹配。
_CJK_UNIT_NON_UNIT = {
    "行": ("进行", "進行", "执行", "執行", "运行", "運行", "发行", "發行",
           "银行", "銀行", "行为", "行為", "旅行", "行列", "行业", "行業",
           "行政", "行驶", "行駛"),
    "列": ("列表", "列印", "列舉", "列举", "列車", "列车", "隊列", "队列",
           "序列", "排列", "陳列", "陈列", "列島", "列岛"),
}

#: 模块内本地多语种表的只读登记：`(相对路径, 变量名)`。这些表不在全局
#: `i18n.py` / `i18n_data/*` 里，语义单位维度必须只读解析它们才能覆盖事故 key
#: （如 `table.v2.folded_hint`）。**只读，不改业务文件。**
LOCAL_CATALOGS = (
    ("xlly_harness/cli/tui_table_v2.py", "_L10N"),
    ("xlly_harness/cli/tui_focus.py", "_FALLBACK"),
    ("xlly_harness/safety/approval_memory.py", "_MESSAGES"),
    # [2026-11-10 增补] `routes_tools_v2.I18N_TERMS` 是完整 10 语种词条块，且模块导入时
    # 真实 `setdefault` 进 `i18n._MESSAGES`；不登记会让 ⑤ 把 18 个已译 key 误报成未定义。
    ("xlly_harness/server/routes_tools_v2.py", "I18N_TERMS"),
    # [2026-11-10 增补] 评分器复原后自带的 13 条 `core.self_eval_gate.*` 词条，
    # 同样在导入时真 `setdefault` 进 `i18n._MESSAGES`（与 routes_tools_v2 同路径）。
    ("xlly_harness/core/self_eval_gate_scorer.py", "I18N_TERMS"),
    # [2026-11-10 增补] `tool_registry_v2.TERMS` 现已补齐 10 语种并**真接线**：模块导入
    # 时 `setdefault` 进 `i18n._MESSAGES`。此前不登记的理由（「表里 key 不全，登记会把
    # 运行期点号串缺口藏起来」）已随 3 条 `toolreg.err.*` 齐备而消失，故现在登记。
    ("xlly_harness/core/tool_registry_v2.py", "TERMS"),
    # [2026-11-10 增补] `process_probe.I18N_TERMS`：`proc.probe.error.use_is_usable`
    # 落本地表并真 `setdefault` 进 i18n（其余 `proc.probe.*` 仍走动态 message_key，
    # 属 ⑤ 盲区，另行收口）。
    ("xlly_harness/core/process_probe.py", "I18N_TERMS"),
)

#: 日志/审计辅助函数名（普通函数调用，如 `_note(...)`）。
_LOG_FUNCS = frozenset({
    "_note", "_qnote", "note", "qnote", "_log", "log", "warn", "debug",
})

#: 日志/审计方法名（属性调用，如 `logger.error(...)` / `audit(...)`）。
_LOG_ATTRS = frozenset({
    "debug", "info", "warning", "warn", "error", "exception", "critical",
    "audit", "trace", "log", "note",
})

#: 遍历目录时跳过的名字（备份/临时/缓存）。
_SKIP_DIRS = frozenset({
    "__pycache__", "_attic", ".git", "backups", "runtime", "node_modules",
})


# ── 资源反解 ──────────────────────────────────────────────────
def catalog():
    """从资源文件反解 `{key: {lang: text}}`，不触发 `_ensure_lang` 副作用。

    `zh`/`en` 来自 `i18n._MESSAGES` 的内联部分；其余预设语种来自
    `i18n._LANG_MODULES` 指向的 `i18n_data/<mod>.py::TEXTS`。
    """
    from . import i18n

    out = {}
    for lang in i18n.LANGS:
        if lang in ("zh", "en"):
            for key, item in i18n._MESSAGES.items():
                text = item.get(lang)
                if text:
                    out.setdefault(key, {})[lang] = text
            continue
        mod = _lang_module(i18n, lang)
        if not mod:
            continue
        data = importlib.import_module(
            "." + mod, __package__ + ".i18n_data").TEXTS
        for key, text in data.items():
            if text:
                out.setdefault(key, {})[lang] = text
    return out


def _lang_module(i18n, lang):
    """语种 -> `i18n_data` 模块名；映射缺失时按命名规则兜底。"""
    mod = getattr(i18n, "_LANG_MODULES", {}).get(lang)
    if mod:
        return mod
    if lang in ("zh", "en"):
        return ""
    return lang.lower().replace("-", "_")


def local_catalogs(specs=None):
    """只读解析模块内的本地多语种表，返回 `{相对路径: {key: {lang: text}}}`。

    这些表（`tui_table_v2._L10N` / `tui_focus._FALLBACK` /
    `approval_memory._MESSAGES`）是历史遗留的「本地副本」，不在全局 i18n 底座里。
    本函数**只读**，用 `ast.literal_eval` 取字面量，不导入、不执行模块代码。
    目标变量缺失或不是纯字面量时**大声抛错**，不静默当成「没有本地表」。
    """
    out = {}
    for rel, var in (LOCAL_CATALOGS if specs is None else specs):
        path = os.path.join(_ROOT, rel)
        try:
            src = io.open(path, encoding="utf-8-sig").read()
        except OSError as exc:
            raise RuntimeError("读不到本地多语种表 %s：%s" % (rel, exc)) from exc
        try:
            tree = ast.parse(src, filename=path)
        except SyntaxError as exc:
            raise RuntimeError("本地多语种表所在文件语法错误 %s:%s：%s"
                               % (rel, exc.lineno, exc.msg)) from exc
        value = _module_dict_value(tree, var)
        if value is None:
            raise RuntimeError("在 %s 中找不到本地多语种表 %s" % (rel, var))
        try:
            data = ast.literal_eval(value)
        except (ValueError, TypeError, SyntaxError) as exc:
            raise RuntimeError("本地多语种表 %s:%s 不是纯字面量：%s"
                               % (rel, var, exc)) from exc
        out[rel] = {str(k): dict(v) for k, v in data.items()}
    return out


def _module_dict_value(tree, var):
    """模块顶层 `var = {...}` / `var: dict = {...}` 的右值节点。"""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if (any(isinstance(t, ast.Name) and t.id == var for t in targets)
                and node.value is not None):
            return node.value
    return None


def merged_catalog(cat=None):
    """全局目录 + 本地副本合并（本地优先），供语义单位断言使用。

    传 `cat` 时视为调用方已备好完整目录（测试注入用），不再二次合并本地表。
    """
    if cat is not None:
        return {k: dict(v) for k, v in cat.items()}
    out = {k: dict(v) for k, v in catalog().items()}
    for data in local_catalogs().values():
        for key, item in data.items():
            out.setdefault(key, {}).update(item)
    return out


def registered_keys(cat=None):
    """已注册 key 的排序清单。"""
    return sorted((catalog() if cat is None else cat).keys())


def coverage(cat=None):
    """每个预设语种缺哪些 key；值为空列表表示该语种齐全。"""
    from . import i18n

    cat = catalog() if cat is None else cat
    out = {}
    for lang in i18n.LANGS:
        out[lang] = sorted(k for k, item in cat.items() if not item.get(lang))
    return out


def _placeholder_sets(text):
    """取一段文案的占位符集合（名称+转换+格式说明都必须一致）。

    括号写坏时不抛异常，而是返回一个带错误信息的哨兵元组 —— 它必然与其它语种
    不一致，从而被 `placeholder_mismatches()` 报出来，而不是让整条门禁崩掉。
    """
    try:
        parts = list(string.Formatter().parse(text or ""))
    except ValueError as exc:
        return [("__malformed__", str(exc), "")]
    out = []
    for _lit, fname, spec, conv in parts:
        if fname:
            out.append((fname, conv or "", spec or ""))
    return sorted(out)


def placeholder_mismatches(cat=None):
    """同一 key 各语种占位符集合不一致的 key 清单（切语种会漏参/KeyError）。"""
    from . import i18n

    cat = catalog() if cat is None else cat
    bad = []
    for key in sorted(cat):
        base = None
        for lang in i18n.LANGS:
            text = cat[key].get(lang)
            if not text:
                continue
            cur = _placeholder_sets(text)
            if base is None:
                base = cur
            elif cur != base:
                bad.append(key)
                break
    return bad


def suspected_untranslated(cat=None):
    """疑似漏译：所有语种逐字相同（排除 `NOT_TRANSLATED`），或 en 仍含中文。"""
    from . import i18n

    cat = catalog() if cat is None else cat
    out = []
    for key in sorted(cat):
        if key in NOT_TRANSLATED:
            continue
        item = cat[key]
        vals = [item.get(lang) for lang in i18n.LANGS if item.get(lang)]
        if len(vals) >= 2 and len(set(vals)) == 1:
            out.append({"key": key, "reason": "所有语种逐字相同",
                        "sample": vals[0]})
            continue
        en = item.get("en")
        if en and _CJK.search(en):
            out.append({"key": key, "reason": "en 仍含中文", "sample": en})
    return out


# ── 源码字面量扫描 ────────────────────────────────────────────
def unregistered_literals(roots=None, exempt=None):
    """扫描页面代码，返回未注册的中文硬编码清单。

    `roots` 可以是文件、目录或通配符；`None` 表示 `DEFAULT_PAGE_GLOBS`。
    `exempt` 可在 `EXEMPT_PATHS` 之外追加相对路径（测试证伪用）。
    返回 `[{"path", "line", "text"}...]`，按路径/行号排序。
    """
    files = _iter_files(roots)
    skip = set(EXEMPT_PATHS) | set(exempt or ())
    hits = []
    for path in files:
        rel = _rel(path)
        if rel in skip or rel.startswith(EXEMPT_PREFIXES):
            continue
        hits.extend(_scan_file(path, rel))
    hits.sort(key=lambda h: (h["path"], h["line"], h["text"]))
    return hits


# ── ① 的基数棘轮（不是白名单） ────────────────────────────────
#: ① 的基数快照：`相对路径 -> 允许的未注册中文字面量条数`。
#: 2026-11-10 首次实测 2311 条 / 62 文件（HEAD 32587ba，扫描面
#: `DEFAULT_PAGE_GLOBS`）。这是**棘轮**：当前条数不得高于快照，新增一条即红；
#: 清理后把对应数字下调（只降不升）。按「文件 + 条数」登记而不按行号 ——
#: 行号会随无关改动漂移，本仓已有被行号名单坑过的前科。
LITERAL_BASELINE = {
    "xlly_harness/cli/banner.py": 22,
    "xlly_harness/cli/blocks_render.py": 3,
    "xlly_harness/cli/inputbox.py": 7,
    "xlly_harness/cli/live_render.py": 4,
    "xlly_harness/cli/menu.py": 43,
    "xlly_harness/cli/render.py": 25,
    "xlly_harness/cli/spinner.py": 4,
    "xlly_harness/cli/statusbar.py": 2,
    "xlly_harness/cli/tool_render.py": 12,
    "xlly_harness/cli/tui_advanced.py": 34,
    "xlly_harness/cli/tui_catalog.py": 99,
    "xlly_harness/cli/tui_cfg.py": 32,
    "xlly_harness/cli/tui_cmdrun.py": 8,
    "xlly_harness/cli/tui_commands.py": 12,
    "xlly_harness/cli/tui_common.py": 5,
    "xlly_harness/cli/tui_composer.py": 15,
    "xlly_harness/cli/tui_composer_view.py": 47,
    "xlly_harness/cli/tui_console.py": 16,
    "xlly_harness/cli/tui_copy.py": 27,
    "xlly_harness/cli/tui_dialogs.py": 25,
    "xlly_harness/cli/tui_diff.py": 42,
    "xlly_harness/cli/tui_dlgview.py": 3,
    "xlly_harness/cli/tui_entry.py": 1,
    "xlly_harness/cli/tui_events.py": 32,
    "xlly_harness/cli/tui_files.py": 51,
    "xlly_harness/cli/tui_focus.py": 36,
    "xlly_harness/cli/tui_footer_view.py": 7,
    "xlly_harness/cli/tui_frame_loop.py": 1,
    "xlly_harness/cli/tui_goal.py": 48,
    "xlly_harness/cli/tui_jobs.py": 35,
    "xlly_harness/cli/tui_keys.py": 7,
    "xlly_harness/cli/tui_layout.py": 5,
    "xlly_harness/cli/tui_loop.py": 54,
    "xlly_harness/cli/tui_mcp.py": 27,
    "xlly_harness/cli/tui_mock.py": 43,
    "xlly_harness/cli/tui_models.py": 33,
    "xlly_harness/cli/tui_msgview.py": 17,
    "xlly_harness/cli/tui_native2.py": 25,
    "xlly_harness/cli/tui_panels.py": 218,
    "xlly_harness/cli/tui_panelview.py": 29,
    "xlly_harness/cli/tui_perf.py": 6,
    "xlly_harness/cli/tui_popups.py": 24,
    "xlly_harness/cli/tui_prefs.py": 24,
    "xlly_harness/cli/tui_reconnect.py": 29,
    "xlly_harness/cli/tui_render.py": 4,
    "xlly_harness/cli/tui_render_bind.py": 2,
    "xlly_harness/cli/tui_rewind.py": 22,
    "xlly_harness/cli/tui_server.py": 8,
    "xlly_harness/cli/tui_session_ops.py": 63,
    "xlly_harness/cli/tui_sessions.py": 15,
    "xlly_harness/cli/tui_setting_pages.py": 265,
    "xlly_harness/cli/tui_settings.py": 374,
    "xlly_harness/cli/tui_sidebar_view.py": 19,
    "xlly_harness/cli/tui_status.py": 3,
    "xlly_harness/cli/tui_table_v2.py": 12,
    "xlly_harness/cli/tui_text.py": 4,
    "xlly_harness/cli/tui_toolcard.py": 34,
    "xlly_harness/cli/tui_turn.py": 8,
    "xlly_harness/cli/tui_view.py": 43,
    "xlly_harness/cli/tui_workspaces.py": 33,
    "xlly_harness/cli/turn_render.py": 80,
    "xlly_harness/cli/ui_spec.py": 83,
}

#: 与 `LITERAL_BASELINE` 各文件条数之和一致；单独留一个总数便于一眼核对漂移。
LITERAL_BASELINE_TOTAL = 2311


def literal_over_baseline(hits=None, baseline=None):
    """① 的基数断言（棘轮）：返回超基数的文件 / 可下调的文件。

    判据不是「有没有未注册字面量」（存量 2311 条不可能一天清完），而是
    「有没有**比快照更多**」：任一文件比基线多一条即红；新出现的文件基线为 0，
    出现即红。清理后基线只允许下调，不允许为了变绿上调。

    返回 `{"total", "files", "baseline_total", "over", "shrinkable"}`。
    """
    hits = unregistered_literals() if hits is None else hits
    base = LITERAL_BASELINE if baseline is None else baseline
    groups = {}
    for hit in hits:
        groups[hit["path"]] = groups.get(hit["path"], 0) + 1
    over = []
    for path in sorted(groups):
        allowed = base.get(path, 0)
        if groups[path] > allowed:
            over.append({"path": path, "count": groups[path],
                         "baseline": allowed})
    shrinkable = [{"path": path, "count": groups[path],
                   "baseline": base[path]}
                  for path in sorted(base)
                  if path in groups and groups[path] < base[path]]
    return {"total": len(hits), "files": len(groups),
            "baseline_total": sum(base.values()), "over": over,
            "shrinkable": shrinkable}


def _rel(path):
    try:
        return os.path.relpath(path, _ROOT).replace(os.sep, "/")
    except ValueError:                 # Windows 跨盘符：relpath 无解，退回绝对路径
        return os.path.abspath(path).replace(os.sep, "/")


def _iter_files(roots):
    """把文件/目录/通配符展开成去重排序的 `.py` 文件清单。"""
    if roots is None:
        roots = [os.path.join(_ROOT, g) for g in DEFAULT_PAGE_GLOBS]
    files = []
    for item in roots:
        target = os.path.abspath(str(item))
        if any(ch in target for ch in "*?["):
            files.extend(p for p in _glob.glob(target, recursive=True)
                         if p.endswith(".py"))
        elif os.path.isdir(target):
            for dirpath, dirnames, filenames in os.walk(target):
                dirnames[:] = sorted(
                    d for d in dirnames
                    if d not in _SKIP_DIRS and not d.startswith("xlly-"))
                files.extend(os.path.join(dirpath, f)
                             for f in sorted(filenames) if f.endswith(".py"))
        elif os.path.isfile(target):
            files.append(target)
    return sorted({os.path.abspath(p) for p in files})


def _scan_file(path, rel):
    """单文件扫描；解析失败大声抛出，不静默当成「没有命中」。"""
    try:
        src = io.open(path, encoding="utf-8-sig").read()
    except OSError as exc:
        raise RuntimeError("读不到待扫描文件 %s：%s" % (rel, exc)) from exc
    try:
        tree = ast.parse(src, filename=path)
    except SyntaxError as exc:
        raise RuntimeError("待扫描文件语法错误 %s:%s：%s"
                           % (rel, exc.lineno, exc.msg)) from exc
    bare = _bare_string_ids(tree)
    parents = _parent_map(tree)
    hits = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant)
                and isinstance(node.value, str)):
            continue
        if id(node) in bare or not _CJK.search(node.value):
            continue
        if _skip_context(node, parents):
            continue
        hits.append({"path": rel, "line": node.lineno, "text": node.value})
    return hits


def _bare_string_ids(tree):
    """所有裸字符串语句（docstring / 占位注释）的常量 id —— 它们不是界面文案。"""
    out = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            out.add(id(node.value))
    return out


def _parent_map(tree):
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    return parents


def _skip_context(node, parents):
    """向上找祖先，判断是否属于日志/异常/断言/比较哨兵等非界面位置。"""
    cur = parents.get(id(node))
    while cur is not None:
        cls = cur.__class__
        if cls is ast.Raise or cls is ast.Assert or cls is ast.Compare:
            return True
        if cls is ast.Call and _is_log_call(cur):
            return True
        cur = parents.get(id(cur))
    return False


def _is_log_call(call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in _LOG_FUNCS
    if isinstance(func, ast.Attribute):
        return func.attr in _LOG_ATTRS
    return False


# ── 源码 key 引用扫描（代码用了但目录没有） ────────────────────
def key_references(roots=None):
    """静态扫描全库 `t("...")` / `_t("...")` 等调用的 key 实参。

    返回 `[{"path","line","func","key","has_default","expr"}]`：
      * `key` 非空 = 字面量实参，可静态判定；
      * `key` 为 `None` = 首参是 f-string / 变量 / 拼接，**无法静态判定**，
        由 `undefined_keys()` 单独列进 `blind_spots`（让人知道这是盲区）。
      * `has_default` = 该调用点带兜底默认值：本地 `_t(key, default)`
        传了第二实参，或 `t("k") or "..."`。
    """
    targets = ([os.path.join(_ROOT, g) for g in DEFAULT_KEY_ROOTS]
               if roots is None else roots)
    refs = []
    for path in _iter_files(targets):
        rel = _rel(path)
        if rel.startswith(EXEMPT_PREFIXES):
            continue
        refs.extend(_scan_key_file(path, rel))
    refs.sort(key=lambda r: (r["path"], r["line"], r["func"]))
    return refs


def undefined_keys(roots=None, cat=None):
    """「代码里用了、目录里没有」的 key 全表。

    返回 `{"undefined", "without_default", "blind_spots", "literal_refs"}`：
      * `undefined[i] = {"key","has_default","refs":[...]}`；`has_default`
        为该 key **所有**引用点都带兜底（任一无兜底即视为用户可 visible）；
      * `without_default` 是无兜底子集 —— 用户会直接看到点号串的那一档；
      * `blind_spots` 是首参非字面量的调用点（`文件:行 + 表达式`）。
    """
    cat = catalog() if cat is None else cat
    known = set(cat)
    local = {rel: set(data) for rel, data in local_catalogs().items()}
    bucket = {}
    blind = []
    literal = 0
    for ref in key_references(roots):
        key = ref["key"]
        if not key:
            blind.append({"path": ref["path"], "line": ref["line"],
                          "expr": ref["expr"]})
            continue
        literal += 1
        if key in known or key in local.get(ref["path"], ()):
            continue
        item = bucket.get(key)
        if item is None:
            item = bucket[key] = {"key": key, "has_default": True, "refs": []}
        item["refs"].append({"path": ref["path"], "line": ref["line"],
                             "func": ref["func"],
                             "has_default": ref["has_default"]})
        item["has_default"] = item["has_default"] and ref["has_default"]
    undefined = sorted(bucket.values(), key=lambda d: d["key"])
    return {
        "undefined": undefined,
        "without_default": [d for d in undefined if not d["has_default"]],
        "blind_spots": blind,
        "literal_refs": literal,
    }


def _scan_key_file(path, rel):
    """单文件扫取词调用；解析失败大声抛出，不静默当成「没有引用」。"""
    try:
        src = io.open(path, encoding="utf-8-sig").read()
    except OSError as exc:
        raise RuntimeError("读不到待扫描文件 %s：%s" % (rel, exc)) from exc
    try:
        tree = ast.parse(src, filename=path)
    except SyntaxError as exc:
        raise RuntimeError("待扫描文件语法错误 %s:%s：%s"
                           % (rel, exc.lineno, exc.msg)) from exc
    parents = _parent_map(tree)
    local_defaults = _local_default_funcs(tree)
    refs = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _enclosing_func_name(node, parents) in TEXT_FUNCS:
            continue                      # 取词函数自身的转发体，不是调用点
        name = _text_func_name(node.func)
        if not name:
            continue
        refs.append({
            "path": rel,
            "line": node.lineno,
            "func": name,
            "key": _literal_key_arg(node),
            "has_default": ((name in local_defaults and len(node.args) >= 2)
                            or _has_or_fallback(node, parents)),
            "expr": _expr_text(node),
        })
    return refs


def _text_func_name(func):
    """`t(...)` 的本地名，或 `i18n.t(...)` 的 `模块.t`；其它返回空串。"""
    if isinstance(func, ast.Name):
        return func.id if func.id in TEXT_FUNCS else ""
    if isinstance(func, ast.Attribute) and func.attr == "t":
        base = func.value
        if isinstance(base, ast.Name) and base.id in TEXT_MODULE_ALIASES:
            return base.id + ".t"
    return ""


def _literal_key_arg(call):
    """取第一个实参（或 `key=` 关键字）的字符串字面量；非字面量返回 None。"""
    arg = call.args[0] if call.args else None
    if arg is None:
        for kw in call.keywords:
            if kw.arg == "key":
                arg = kw.value
                break
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    return None


def _has_or_fallback(node, parents):
    """`t("k") or "默认"`：调用本身处在 `or` 表达式左侧。"""
    parent = parents.get(id(node))
    return isinstance(parent, ast.BoolOp) and isinstance(parent.op, ast.Or)


def _local_default_funcs(tree):
    """本文件里带 `default` 第二形参的取词包装函数名（如 `_t(key, default)`）。"""
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        args = list(node.args.posonlyargs) + list(node.args.args)
        if (node.name in TEXT_FUNCS and len(args) >= 2
                and args[1].arg == "default"):
            out.add(node.name)
    return out


def _enclosing_func_name(node, parents):
    cur = parents.get(id(node))
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur.name
        cur = parents.get(id(cur))
    return ""


def _expr_text(node):
    """调用表达式的一行摘要（盲区清单用）。"""
    try:
        text = ast.unparse(node)
    except Exception:                                       # noqa: BLE001
        text = "<unparse-failed>"
    return " ".join(text.split())[:160]


# ── 语义单位断言（「有译文」≠「译对了」） ──────────────────────
_CJK_IDEO = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_HANGUL_KANA = re.compile("[\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\uac00-\ud7af]")
_LEFT_BOUND = (r"0-9A-Za-z\u00c0-\u024f\u0400-\u052f"
               r"\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\uac00-\ud7af")
_RIGHT_BOUND = r"0-9A-Za-z\u00c0-\u024f\u0400-\u052f"


def semantic_units(cat=None, units=None):
    """语义单位断言：「有译文」不等于「译对了」。

    对 `SEMANTIC_KEYS` 里每个 key 的**每个单独声明的方向**，在全部预设语种上
    做双向断言：

      · 必须含本方向单位词（missing-unit）；
      · 不得含反方向单位词（reverse-unit）；
      · 该语种必须在 `UNIT_WORDS` 里声明过单位词（undeclared-unit-words，
        缺声明不跳过 —— 跳过等于放行）。

    `cat` 为 `None` 时用 `merged_catalog()`（全局目录 + 三个本地副本）；
    传 `cat` 时视为调用方已备好的完整目录，不再合并（测试注入用）。

    返回 `{"checked_keys", "findings", "languages"}`；`findings` 每项给出
    `key / lang / dimension / direction / reason / hits / text`。

    能力边界：能查「列被写成行」这类**方向性单位错**、单位词缺失、语种未声明；
    查不了「译得生硬」「语序错乱」「语义偏差」，也查不了数字口径错（列宽算错、
    行数算错）—— 那属于业务逻辑测试，不是文案门禁。
    """
    from . import i18n

    data = merged_catalog(cat)
    table = UNIT_WORDS if units is None else units
    findings = []
    checked = 0
    for key in sorted(SEMANTIC_KEYS):
        item = data.get(key)
        if not item:
            continue
        checked += 1
        for dimension, direction in SEMANTIC_KEYS[key]:
            for lang in i18n.LANGS:
                text = item.get(lang)
                if not text:
                    continue
                poles = table.get(dimension, {}).get(lang)
                if not poles or direction not in poles:
                    findings.append(_semantic_finding(
                        key, lang, dimension, direction,
                        "undeclared-unit-words", (), text))
                    continue
                forward = tuple(poles[direction])
                reverse = tuple(w for d, ws in poles.items() if d != direction
                                for w in ws if w not in forward)
                missing = not _unit_hits(text, forward)
                hits = _unit_hits(text, reverse)
                if not missing and not hits:
                    continue
                if missing and hits:
                    reason = "missing-unit+reverse-unit"
                else:
                    reason = "missing-unit" if missing else "reverse-unit"
                findings.append(_semantic_finding(
                    key, lang, dimension, direction, reason, hits, text))
    return {"checked_keys": checked, "findings": findings,
            "languages": list(i18n.LANGS)}


def _semantic_finding(key, lang, dimension, direction, reason, hits, text):
    return {"key": key, "lang": lang, "dimension": dimension,
            "direction": direction, "reason": reason, "hits": list(hits),
            "text": text}


def _unit_hits(text, words):
    """文案里命中的单位词（去重保序）。"""
    out = []
    for word in words:
        if not word or word in out:
            continue
        if _CJK_IDEO.search(word) and len(word) == 1:
            hit = _cjk_single_unit(text, word)
        elif _HANGUL_KANA.search(word):
            # 韩语/日语单位词会被助词/送假名黏着（개만 / バイトで），只查左边界。
            hit = re.search("(?<![" + _LEFT_BOUND + "])" + re.escape(word),
                            text, re.IGNORECASE) is not None
        else:
            hit = re.search("(?<![" + _LEFT_BOUND + "])" + re.escape(word)
                            + "(?![" + _RIGHT_BOUND + "])",
                            text, re.IGNORECASE) is not None
        if hit:
            out.append(word)
    return out


def _cjk_single_unit(text, word):
    """单字 CJK 单位词：紧邻数字/占位符，或不属于已知非单位复合词。"""
    blocked = _CJK_UNIT_NON_UNIT.get(word, ())
    start = 0
    while True:
        idx = text.find(word, start)
        if idx < 0:
            return False
        if _near_number(text, idx, len(word)):
            return True
        if not _inside_compound(text, idx, blocked):
            return True
        start = idx + 1


def _near_number(text, idx, size):
    """单位词紧邻处是否是数字或占位符（`{n} 行` / `行{n}` / `{n}列`）。"""
    i = idx - 1
    while i >= 0 and text[i] in " \t\u3000":
        i -= 1
    if i >= 0 and (text[i].isdigit() or text[i] in "{}"):
        return True
    j = idx + size
    while j < len(text) and text[j] in " \t\u3000":
        j += 1
    return j < len(text) and (text[j].isdigit() or text[j] in "{}")


def _inside_compound(text, idx, compounds):
    for comp in compounds:
        pos = text.find(comp)
        while pos >= 0:
            if pos <= idx < pos + len(comp):
                return True
            pos = text.find(comp, pos + 1)
    return False


# ── 命令行报告（开发期工具，非界面文案） ──────────────────────
def main(argv=None):
    """打印注册中心报告；有缺口返回 1。

    `--json` 输出机器可读清单；`--keys-only` 只跑「代码用了但目录没有」
    维度，`--semantic-only` 只跑「语义单位」维度（各自独立门禁，互不影响）。
    """
    args = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in args
    keys_only = "--keys-only" in args
    semantic_only = "--semantic-only" in args
    roots = [a for a in args if not a.startswith("-")] or None
    cat = catalog()
    if keys_only:
        und = undefined_keys(roots, cat)
        _write_key_scan(und, as_json)
        return 1 if und["undefined"] else 0
    if semantic_only:
        sem = semantic_units()
        _write_semantic(sem, as_json)
        return 1 if sem["findings"] else 0
    cov = coverage(cat)
    sus = suspected_untranslated(cat)
    mis = placeholder_mismatches(cat)
    hits = unregistered_literals(roots)
    lit = literal_over_baseline(hits)
    und = undefined_keys(roots, cat)
    sem = semantic_units()
    if as_json:
        import json
        payload = {
            "keys": len(cat),
            "coverage": {k: v for k, v in cov.items() if v},
            "suspected_untranslated": sus,
            "placeholder_mismatch": mis,
            "unregistered_literals": hits,
            "literal_ratchet": lit,
            "literal_key_refs": und["literal_refs"],
            "undefined_keys": und["undefined"],
            "undefined_without_default": len(und["without_default"]),
            "blind_key_calls": und["blind_spots"],
            "semantic_units": sem["findings"],
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    else:
        _write_report(registered_keys(cat), cov, sus, mis, lit, und, sem)
    return 1 if (any(cov.values()) or sus or mis or lit["over"]
                 or und["undefined"] or sem["findings"]) else 0


def _write_report(keys, cov, sus, mis, lit, und, sem):
    out = sys.stdout.write
    out("i18n registry: %d keys, %d languages\n"
        % (len(keys), len(cov)))
    for lang, gaps in cov.items():
        out("  coverage %-6s missing %d\n" % (lang, len(gaps)))
    out("  suspected untranslated: %d\n" % len(sus))
    for item in sus:
        out("    %s  [%s] %s\n"
            % (item["key"], item["reason"], item["sample"][:60]))
    out("  placeholder mismatch: %d %s\n" % (len(mis), mis[:8]))
    out("  unregistered literals: %d (baseline %d / %d files), over %d\n"
        % (lit["total"], lit["baseline_total"], len(LITERAL_BASELINE),
           len(lit["over"])))
    for item in lit["over"]:
        out("    OVER  %-52s %d > %d\n"
            % (item["path"], item["count"], item["baseline"]))
    for item in lit["shrinkable"]:
        out("    can lower baseline  %-40s %d < %d\n"
            % (item["path"], item["count"], item["baseline"]))
    _write_key_scan(und, False)
    _write_semantic(sem, False)


def _write_semantic(sem, as_json):
    """语义单位维度的报告（可独立跑：`--semantic-only`）。"""
    if as_json:
        import json
        sys.stdout.write(json.dumps(
            {"checked_keys": sem["checked_keys"],
             "findings": sem["findings"]},
            ensure_ascii=False, indent=2) + "\n")
        return
    out = sys.stdout.write
    out("  semantic units: %d keys declared, %d findings\n"
        % (sem["checked_keys"], len(sem["findings"])))
    for f in sem["findings"]:
        text = f["text"].replace("\n", "\\n")
        out("    %-38s %-5s %-11s/%-6s %-26s hits=%s  %s\n"
            % (f["key"], f["lang"], f["dimension"], f["direction"],
               f["reason"], ",".join(f["hits"]) or "-", text[:60]))


def _write_key_scan(und, as_json):
    """「代码用了但目录没有」维度的报告（可独立跑：`--keys-only`）。"""
    if as_json:
        import json
        payload = {
            "literal_key_refs": und["literal_refs"],
            "undefined_keys": und["undefined"],
            "undefined_without_default": len(und["without_default"]),
            "blind_key_calls": und["blind_spots"],
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return
    out = sys.stdout.write
    out("  literal key refs: %d, undefined keys: %d (without default %d)\n"
        % (und["literal_refs"], len(und["undefined"]),
           len(und["without_default"])))
    for item in und["undefined"]:
        locs = ", ".join("%s:%s" % (r["path"], r["line"])
                         for r in item["refs"][:4])
        out("    %-40s %-10s %s\n"
            % (item["key"], "NO-DEFAULT" if not item["has_default"]
               else "fallback", locs))
    out("  blind key calls (non-literal first arg): %d\n"
        % len(und["blind_spots"]))
    for spot in und["blind_spots"]:
        out("    %s:%s  %s\n"
            % (spot["path"], spot["line"], spot["expr"][:120]))


if __name__ == "__main__":
    sys.exit(main())
