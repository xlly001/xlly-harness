# -*- coding: utf-8 -*-
"""i18n 术语治理工具（glossary，2026-11-10）。

要解决的四件事
--------------
1. **术语一致性**：同一概念（会话 / 预算 / 审批 / 未测）在十个语种里
   必须有统一说法。本工具登记「首选写法」与「已知同义变体」，扫语种源文件，
   报出**同一语种里首选与变体并存**（或两个变体并存）的混用点，附 key 与
   文件行号。
2. **key 缺失**：给定一组 key（不传则以基准语种 `zh` 全集为准），逐语种
   报出 `key + 语种 + 位置`。位置给的是**基准语种里的定义处**，因为缺失
   的那一侧没有行号可指。
3. **语种缺失**：十个预设语种中某个源文件不存在/解析失败时，单独放进
   `missing_languages`，**不与 key 缺失混报**——前者整份没有，后者只缺条目。
4. **占位符一致性**：同一 key 各语种的 `{name}` / `{conv}` / `{spec}`
   集合必须完全一致；不一致时报出缺失/多余占位符，防止运行时格式化崩溃。

只读纪律
--------
- 只解析语种源文件的 AST，**不 import、不改写、不落盘**；
- `zh` / `en` 读 `xlly_harness/i18n.py::_MESSAGES`，其余八个语种读
  `xlly_harness/i18n_data/<模块>.py::TEXTS`；
- 零第三方依赖；不判断平台；不依赖当前工作目录（可用 `--root` 覆盖）。

用法::

    python -m xlly_harness.docs.i18n.glossary            # 四项全跑，可读报告
    python -m xlly_harness.docs.i18n.glossary --json     # 机器可读
    python -m xlly_harness.docs.i18n.glossary --keys a.b,c.d
    python -m xlly_harness.docs.i18n.glossary --only coverage,placeholder
    python -m xlly_harness.docs.i18n.glossary --selftest # 合成样本自证

退出码：0 = 无违规；1 = 有违规；2 = 参数错误。

说明：`variant_only`（只出现变体、没出现首选）只提示、不计违规——某个概念
可能本来就没在当前界面文案里出现，不能据此判红。

已知局限：同形异义会被报成混用。典型是英文 `authorization`：既可能是
「审批/授权」，也可能是 `Unauthorized` 里的「鉴权」。本工具按词形匹配，
不做词义消歧，命中的条目需要人工复核，不能直接当缺陷清单使用。
"""
from __future__ import annotations

import argparse
import ast
import collections
import datetime
import io
import json
import os
import re
import string
import sys

#: 十个预设语种（与 `xlly_harness.i18n.LANGS` 同一口径；测试会交叉核对）。
LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

#: 基准语种：key 全集、缺失位置、占位符基准都取它。
BASELINE_LANG = "zh"

#: 语种代号 -> `i18n_data` 下的模块名（模块名不能带 `-`）。
_LANG_MODULES = {
    "ja": "ja", "ko": "ko", "es": "es", "fr": "fr",
    "de": "de", "ru": "ru", "pt": "pt", "zh-TW": "zh_tw",
}

#: 术语表：concept -> 语种 -> {preferred: 首选写法, variants: 已知同义变体}。
#: `preferred` 允许多个屈折/地区写法（如 session/sessions、工作階段/會話）；
#: 同一语种里首选与变体并存 = 混用。
_GLOSSARY = {
    "session": {
        "zh": {"preferred": ("会话",), "variants": ("对话", "交谈")},
        "zh-TW": {"preferred": ("工作階段", "會話"), "variants": ("對話", "交談")},
        "en": {"preferred": ("session", "sessions"), "variants": ("conversation",)},
        "ja": {"preferred": ("セッション",), "variants": ("対話",)},
        "ko": {"preferred": ("세션",), "variants": ("대화",)},
        "es": {"preferred": ("sesión", "sesiones"), "variants": ("conversación",)},
        "fr": {"preferred": ("session", "sessions"), "variants": ("conversation",)},
        "de": {"preferred": ("Sitzung", "Sitzungen"), "variants": ("Konversation",)},
        "ru": {"preferred": ("сеанс", "сеансы"), "variants": ("сессия",)},
        "pt": {"preferred": ("sessão", "sessões"), "variants": ("conversa",)},
    },
    "budget": {
        "zh": {"preferred": ("预算",), "variants": ("额度", "经费")},
        "zh-TW": {"preferred": ("預算",), "variants": ("額度", "經費")},
        "en": {"preferred": ("budget",), "variants": ("quota",)},
        "ja": {"preferred": ("予算",), "variants": ("バジェット",)},
        "ko": {"preferred": ("예산",), "variants": ("버짓",)},
        "es": {"preferred": ("presupuesto",), "variants": ("cuota",)},
        "fr": {"preferred": ("budget",), "variants": ("quota",)},
        "de": {"preferred": ("Budget",), "variants": ("Kontingent",)},
        "ru": {"preferred": ("бюджет",), "variants": ("квота",)},
        "pt": {"preferred": ("orçamento",), "variants": ("cota",)},
    },
    "approval": {
        "zh": {"preferred": ("审批", "批准"), "variants": ("审核", "核准")},
        "zh-TW": {"preferred": ("審批", "批准"), "variants": ("審核", "核准")},
        "en": {"preferred": ("approval", "approve", "approved"),
               "variants": ("authorization", "authorisation")},
        "ja": {"preferred": ("承認", "承認済み"), "variants": ("認可",)},
        "ko": {"preferred": ("승인",), "variants": ("허가",)},
        "es": {"preferred": ("aprobación", "aprobar"),
               "variants": ("autorización",)},
        "fr": {"preferred": ("approbation", "approuver"),
               "variants": ("autorisation",)},
        "de": {"preferred": ("Genehmigung", "genehmigen"),
               "variants": ("Zulassung",)},
        "ru": {"preferred": ("одобрение", "одобрить"),
               "variants": ("разрешение", "авторизация")},
        "pt": {"preferred": ("aprovação", "aprovar"),
               "variants": ("autorização",)},
    },
    "untested": {
        "zh": {"preferred": ("未测", "未测试"), "variants": ("未验证", "未检验")},
        "zh-TW": {"preferred": ("未測", "未測試"), "variants": ("未驗證", "未檢驗")},
        "en": {"preferred": ("untested", "not tested"), "variants": ("unverified",)},
        "ja": {"preferred": ("未テスト", "未試験"), "variants": ("未検証",)},
        "ko": {"preferred": ("미검사", "테스트되지 않음"), "variants": ("미검증",)},
        "es": {"preferred": ("sin probar", "no probado"),
               "variants": ("sin verificar",)},
        "fr": {"preferred": ("non testé", "pas testé"),
               "variants": ("non vérifié",)},
        "de": {"preferred": ("ungetestet", "nicht getestet"),
               "variants": ("nicht verifiziert",)},
        "ru": {"preferred": ("не протестирован", "не тестировался"),
               "variants": ("не проверен",)},
        "pt": {"preferred": ("não testado", "sem teste"),
               "variants": ("não verificado",)},
    },
}

#: 中日韩文字：这些书写系统没有可靠词边界，退化为子串匹配。
_CJK_SCRIPT = re.compile(
    "[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")

#: 每条证据最多保留的样例数（计数仍是全量）。
_SAMPLE_LIMIT = 5
#: 报告里单条文案的截断长度。
_CLIP_CHARS = 120


# ── 路径与读取 ────────────────────────────────────────────────
def _package_dir():
    """定位 `xlly_harness` 包目录（本文件在其 `docs/i18n/` 下）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    cur = here
    while True:
        if os.path.basename(cur) == "xlly_harness":
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return os.path.dirname(os.path.dirname(here))
        cur = parent


_PKG_DIR = _package_dir()
_ROOT_DIR = os.path.dirname(_PKG_DIR)


def _rel(path, root):
    """绝对路径 -> 仓库相对路径（统一 `/`，跨平台可读）。"""
    try:
        return os.path.relpath(path, root).replace(os.sep, "/")
    except ValueError:                       # Windows 跨盘符
        return os.path.abspath(path).replace(os.sep, "/")


def _read_text(path):
    """按 UTF-8（容忍 BOM）只读源码。"""
    with io.open(path, encoding="utf-8-sig") as fh:
        return fh.read()


def _const_str(node):
    """AST 字符串常量 -> str；其他形态返回 None。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _assign_dict(tree, name):
    """取顶层 `name = {...}` 的字典字面量；多处赋值以最后一处为准。"""
    found = None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == name
                   for t in node.targets):
            continue
        if isinstance(node.value, ast.Dict):
            found = node.value
    return found


def _entry(node):
    """构造一条文本记录：值可能是非常量（拼接/变量），保留行号并标记。"""
    text = _const_str(node)
    return {"text": text if text is not None else "",
            "line": getattr(node, "lineno", 0),
            "dynamic": text is None}


def _parse_data_file(path, rel):
    """解析 `i18n_data/<mod>.py` 的 `TEXTS` 字典。"""
    tree = ast.parse(_read_text(path), filename=path)
    table = _assign_dict(tree, "TEXTS")
    if table is None:
        raise ValueError("未找到 TEXTS 字典")
    texts = {}
    for key_node, val_node in zip(table.keys, table.values):
        key = _const_str(key_node)
        if key is None:
            continue
        texts[key] = _entry(val_node)
    dynamic = sum(1 for item in texts.values() if item["dynamic"])
    return {"path": rel, "texts": texts, "error": "", "dynamic": dynamic}


def _parse_inline_pair(path, rel):
    """解析 `i18n.py::_MESSAGES`，拆出 zh / en 两套内联文本。"""
    tree = ast.parse(_read_text(path), filename=path)
    table = _assign_dict(tree, "_MESSAGES")
    if table is None:
        raise ValueError("未找到 _MESSAGES 字典")
    out = {lang: {"path": rel, "texts": {}, "error": "", "dynamic": 0}
           for lang in ("zh", "en")}
    for key_node, row_node in zip(table.keys, table.values):
        key = _const_str(key_node)
        if key is None or not isinstance(row_node, ast.Dict):
            continue
        for lang_node, val_node in zip(row_node.keys, row_node.values):
            lang = _const_str(lang_node)
            if lang not in out:
                continue
            out[lang]["texts"][key] = _entry(val_node)
    for lang in out:
        out[lang]["dynamic"] = sum(
            1 for item in out[lang]["texts"].values() if item["dynamic"])
    return out


def _empty_source(path=""):
    return {"path": path, "texts": {}, "error": "", "dynamic": 0}


def _load_sources(root=None):
    """读取十个语种源，返回 `{lang: source}`；失败写进 `error`，不抛异常。"""
    root = os.path.abspath(root or _ROOT_DIR)
    out = {lang: _empty_source() for lang in LANGS}
    inline_path = os.path.join(root, "xlly_harness", "i18n.py")
    inline_rel = _rel(inline_path, root)
    for lang in ("zh", "en"):
        out[lang]["path"] = inline_rel
    try:
        pair = _parse_inline_pair(inline_path, inline_rel)
        out["zh"], out["en"] = pair["zh"], pair["en"]
    except FileNotFoundError:
        for lang in ("zh", "en"):
            out[lang]["error"] = "文件不存在"
    except (OSError, SyntaxError, ValueError, UnicodeError) as exc:
        for lang in ("zh", "en"):
            out[lang]["error"] = "%s: %s" % (type(exc).__name__, exc)
    for lang, module in _LANG_MODULES.items():
        path = os.path.join(root, "xlly_harness", "i18n_data", module + ".py")
        out[lang]["path"] = _rel(path, root)
        try:
            out[lang] = _parse_data_file(path, out[lang]["path"])
        except FileNotFoundError:
            out[lang]["error"] = "文件不存在"
        except (OSError, SyntaxError, ValueError, UnicodeError) as exc:
            out[lang]["error"] = "%s: %s" % (type(exc).__name__, exc)
    return out


def _location(source, key):
    """某语种里一个 key 的 `文件:行号`；取不到返回空串。"""
    item = (source.get("texts") or {}).get(key)
    if not item:
        return ""
    return "%s:%d" % (source.get("path") or "", item.get("line") or 0)


def _present(sources, langs):
    """可读的语种源（整份缺失/解析失败的排除，由语种缺失单独报）。"""
    return {lang: sources[lang] for lang in langs
            if sources.get(lang) and not sources[lang].get("error")}


# ── ① 术语一致性 ──────────────────────────────────────────────
def _matcher(form):
    """构造单条术语的匹配器：CJK 子串；其余按词边界 + 忽略大小写。"""
    if _CJK_SCRIPT.search(form):
        return lambda text: form in text
    return re.compile(r"(?<!\w)" + re.escape(form) + r"(?!\w)",
                      re.IGNORECASE).search


def _clip(text, limit=_CLIP_CHARS):
    text = (text or "").replace("\n", "\\n")
    return text if len(text) <= limit else text[:limit] + "…"


def _form_stats(source, forms):
    """统计一条写法在某语种里命中多少 key，并保留前几条证据。"""
    stats = []
    for form in forms:
        match = _matcher(form)
        count = 0
        samples = []
        for key in sorted(source.get("texts") or {}):
            text = source["texts"][key]["text"]
            if not text or not match(text):
                continue
            count += 1
            if len(samples) < _SAMPLE_LIMIT:
                samples.append({"key": key,
                                "location": _location(source, key),
                                "text": _clip(text)})
        stats.append({"form": form, "count": count, "samples": samples})
    return stats


def _scan_glossary(sources, langs=LANGS, glossary=None):
    """逐语种×概念检测同义混用；`variant_only` 只提示不计违规。"""
    glossary = glossary or _GLOSSARY
    mixed, variant_only = [], []
    checked = 0
    for lang in langs:
        source = sources.get(lang)
        if not source or source.get("error"):
            continue
        for concept in sorted(glossary):
            entry = glossary[concept].get(lang)
            if not entry:
                continue
            checked += 1
            preferred = [item for item in
                         _form_stats(source, entry.get("preferred", ()))
                         if item["count"]]
            variants = [item for item in
                        _form_stats(source, entry.get("variants", ()))
                        if item["count"]]
            row = {"concept": concept, "language": lang,
                   "preferred": preferred, "variants": variants}
            if (preferred and variants) or len(variants) >= 2:
                row["severity"] = "mixed"
                mixed.append(row)
            elif variants:
                row["severity"] = "variant_only"
                variant_only.append(row)
    mixed.sort(key=lambda r: (r["concept"], r["language"]))
    variant_only.sort(key=lambda r: (r["concept"], r["language"]))
    return {"concepts": sorted(glossary), "checked": checked,
            "mixed": mixed, "variant_only": variant_only}


# ── ② key 缺失 / ③ 语种缺失 ───────────────────────────────────
def _requested_keys(sources, langs, keys, baseline):
    """返回 `(基准文本, 待查 key, 基准不存在的 key)`。"""
    base = sources[baseline]
    base_texts = base.get("texts") or {}
    wanted = sorted(set(keys)) if keys is not None else sorted(base_texts)
    unknown = [key for key in wanted if key not in base_texts]
    return base, wanted, unknown


def _audit_coverage(sources, langs=LANGS, keys=None, baseline=BASELINE_LANG):
    """逐语种缺 key；语种缺失单独列，不展开成成千上万条缺 key。"""
    langs = tuple(langs)
    missing_languages = []
    for lang in langs:
        source = sources.get(lang)
        if source and not source.get("error"):
            continue
        missing_languages.append({
            "language": lang,
            "path": (source or {}).get("path", ""),
            "reason": ((source or {}).get("error") or "未提供语种源")})
    out = {"baseline": baseline,
           "requested_keys": None if keys is None else len(set(keys)),
           "baseline_keys": 0, "missing_languages": missing_languages,
           "missing_keys": [], "unknown_keys": [], "baseline_error": ""}
    present = _present(sources, langs)
    if baseline not in present:
        out["baseline_error"] = "基准语种 %s 不可读，无法计算缺 key" % baseline
        return out
    base, wanted, unknown = _requested_keys(sources, langs, keys, baseline)
    out["baseline_keys"] = len(base.get("texts") or {})
    out["unknown_keys"] = unknown
    rows = []
    for lang in langs:
        if lang == baseline or lang not in present:
            continue
        have = present[lang].get("texts") or {}
        for key in wanted:
            if key in unknown or key in have:
                continue
            rows.append({"key": key, "language": lang,
                         "location": _location(base, key)})
    rows.sort(key=lambda row: (row["key"], row["language"]))
    out["missing_keys"] = rows
    return out


# ── ④ 占位符一致性 ────────────────────────────────────────────
def _signature(text):
    """占位符签名：`(字段, 转换, 格式说明)` 的排序元组，保留重复次数。"""
    try:
        parts = list(string.Formatter().parse(text or ""))
    except ValueError as exc:
        return (("__malformed__", str(exc), ""),)
    out = []
    for _literal, field, spec, conv in parts:
        if field is None:                    # `{{` / `}}` 转义
            continue
        out.append((field or "<auto>", conv or "", spec or ""))
    return tuple(sorted(out))


def _sig_part(part):
    """签名片段 -> `{n}` / `{}` / `{n:0.0f}` 这类可读写法。"""
    field, conv, spec = part
    if field == "__malformed__":
        return "MALFORMED"
    body = "" if field == "<auto>" else field
    if conv:
        body += "!" + conv
    if spec:
        body += ":" + spec
    return "{" + body + "}"


def _sig_list(signature):
    return [list(part) for part in signature]


def _sig_diff(base, current):
    """占位符多重集差异：缺失（基准有、当前没有）与多余。"""
    left = collections.Counter(base)
    right = collections.Counter(current)
    return {"missing": sorted(_sig_part(x) for x in (left - right).elements()),
            "extra": sorted(_sig_part(x) for x in (right - left).elements())}


def _audit_placeholders(sources, langs=LANGS, keys=None,
                        baseline=BASELINE_LANG):
    """同一 key 跨语种占位符集合必须一致；缺 key 交给覆盖审计，不重复报。"""
    langs = tuple(langs)
    out = {"baseline": baseline, "checked": 0, "mismatched": []}
    present = _present(sources, langs)
    if baseline not in present:
        out["error"] = "基准语种 %s 不可读，无法比对占位符" % baseline
        return out
    base = present[baseline]
    _, wanted, unknown = _requested_keys(sources, langs, keys, baseline)
    bad_keys = set(unknown)
    for key in wanted:
        if key in bad_keys:
            continue
        base_sig = _signature(base["texts"][key]["text"])
        bad_langs = []
        signatures = {baseline: _sig_list(base_sig)}
        locations = {baseline: _location(base, key)}
        diffs = {}
        for lang in langs:
            if lang == baseline or lang not in present:
                continue
            item = (present[lang].get("texts") or {}).get(key)
            if not item:
                continue
            current = _signature(item["text"])
            if current == base_sig:
                continue
            bad_langs.append(lang)
            signatures[lang] = _sig_list(current)
            locations[lang] = _location(present[lang], key)
            diffs[lang] = _sig_diff(base_sig, current)
        out["checked"] += 1
        if bad_langs:
            out["mismatched"].append({
                "key": key, "baseline": baseline,
                "baseline_signature": _sig_list(base_sig),
                "languages": bad_langs, "signatures": signatures,
                "diff": diffs, "locations": locations})
    out["mismatched"].sort(key=lambda row: row["key"])
    return out


# ── 汇总 ──────────────────────────────────────────────────────
def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _audit(sources=None, langs=LANGS, keys=None, glossary=None, root=None,
           only=None):
    """四项审计汇总。`sources` 可直接传入（自证/测试用，避免读盘）。"""
    langs = tuple(langs)
    glossary = glossary or _GLOSSARY
    only = set(only or ("glossary", "coverage", "placeholder"))
    sources = sources if sources is not None else _load_sources(root)
    report = {"generated_at": _now(),
              "root": os.path.abspath(root or _ROOT_DIR),
              "languages": [
                  {"language": lang,
                   "path": (sources.get(lang) or {}).get("path", ""),
                   "keys": len((sources.get(lang) or {}).get("texts") or {}),
                   "dynamic": (sources.get(lang) or {}).get("dynamic", 0),
                   "error": (sources.get(lang) or {}).get("error", "")}
                  for lang in langs],
              "only": sorted(only)}
    if "glossary" in only:
        report["glossary"] = _scan_glossary(sources, langs, glossary)
    if "coverage" in only:
        report["coverage"] = _audit_coverage(sources, langs, keys)
    if "placeholder" in only:
        report["placeholders"] = _audit_placeholders(sources, langs, keys)
    report["summary"] = _summarize(report)
    return report


def _summarize(report):
    """计数与结论；`variant_only` 只提示，不计违规。"""
    coverage = report.get("coverage") or {}
    glossary = report.get("glossary") or {}
    placeholders = report.get("placeholders") or {}
    sections = {
        "missing_languages": len(coverage.get("missing_languages") or []),
        "missing_keys": len(coverage.get("missing_keys") or []),
        "unknown_keys": len(coverage.get("unknown_keys") or []),
        "baseline_error": 1 if coverage.get("baseline_error") else 0,
        "placeholder_mismatch": len(placeholders.get("mismatched") or []),
        "glossary_mixed": len(glossary.get("mixed") or []),
        "glossary_variant_only": len(glossary.get("variant_only") or []),
        "placeholder_error": 1 if placeholders.get("error") else 0,
    }
    violations = sum(value for name, value in sections.items()
                     if name not in ("glossary_variant_only",))
    return dict(sections, violations=violations, ok=violations == 0)


# ── 报告渲染（纯函数：报告 -> 文本行）────────────────────────
def _limited(items, limit):
    total = len(items)
    if limit and limit > 0 and total > limit:
        return items[:limit], total - limit
    return items, 0


def _render_sources(report):
    lines = ["语种源（%d 个）：" % len(report["languages"])]
    for item in report["languages"]:
        if item["error"]:
            lines.append("   - %-6s 不可读：%s（%s）"
                         % (item["language"], item["error"],
                            item["path"] or "n/a"))
            continue
        extra = "；动态值 %d" % item["dynamic"] if item["dynamic"] else ""
        lines.append("   - %-6s %5d key  %s%s"
                     % (item["language"], item["keys"], item["path"], extra))
    return lines


def _render_glossary(report, limit):
    data = report.get("glossary")
    if data is None:
        return []
    lines = ["① 术语一致性（%d 个概念；检查 %d 个语种×概念）"
             % (len(data["concepts"]), data["checked"])]
    lines.append("   混用 %d 条；仅见变体 %d 条（后者只提示，不计违规）"
                 % (len(data["mixed"]), len(data["variant_only"])))
    shown, rest = _limited(data["mixed"], limit)
    for row in shown:
        forms = " / ".join("%s×%d" % (item["form"], item["count"])
                           for item in row["preferred"] + row["variants"])
        lines.append("   - [混用] %s @ %s：%s"
                     % (row["concept"], row["language"], forms))
        for item in row["preferred"] + row["variants"]:
            for sample in item["samples"][:2]:
                lines.append("       · %s  %s  %r"
                             % (item["form"], sample["location"],
                                _clip(sample["text"], 60)))
    if rest:
        lines.append("   …… 另有 %d 条混用（见 --json / --limit 0）" % rest)
    shown, rest = _limited(data["variant_only"], limit)
    for row in shown:
        forms = " / ".join("%s×%d" % (item["form"], item["count"])
                           for item in row["variants"])
        lines.append("   - [仅变体] %s @ %s：%s"
                     % (row["concept"], row["language"], forms))
    if rest:
        lines.append("   …… 另有 %d 条仅变体（见 --json / --limit 0）" % rest)
    return lines


def _render_coverage(report, limit):
    data = report.get("coverage")
    if data is None:
        return []
    lines = ["② key 缺失（基准 %s；基准 %d 个 key）"
             % (data["baseline"], data["baseline_keys"])]
    if data["baseline_error"]:
        lines.append("   [!!] %s" % data["baseline_error"])
    langs = data["missing_languages"]
    lines.append("   语种缺失 %d 个%s"
                 % (len(langs), "" if not langs else
                    "：" + "、".join("%s(%s)" % (x["language"], x["reason"])
                                    for x in langs[:6])
                    + (" 等" if len(langs) > 6 else "")))
    rows = data["missing_keys"]
    lines.append("   key 缺失 %d 条" % len(rows))
    shown, rest = _limited(rows, limit)
    for row in shown:
        lines.append("     - %s  缺 @ %s  定义位置 %s"
                     % (row["key"], row["language"], row["location"] or "n/a"))
    if rest:
        lines.append("     …… 另有 %d 条（见 --json / --limit 0）" % rest)
    if data["unknown_keys"]:
        unknown = data["unknown_keys"]
        lines.append("   请求的 key 在基准语种不存在 %d 条：%s"
                     % (len(unknown), "、".join(unknown[:6])))
    return lines


def _render_placeholders(report, limit):
    data = report.get("placeholders")
    if data is None:
        return []
    lines = ["③ 占位符一致性（检查 %d 个 key；不一致 %d 个）"
             % (data["checked"], len(data["mismatched"]))]
    if data.get("error"):
        lines.append("   [!!] %s" % data["error"])
    shown, rest = _limited(data["mismatched"], limit)
    for row in shown:
        lines.append("   - %s（基准 %s）"
                     % (row["key"], row["baseline"]))
        for lang in row["languages"]:
            diff = row["diff"].get(lang) or {}
            lines.append("     %-6s 缺 %s；多 %s；位置 %s"
                         % (lang, diff.get("missing") or "无",
                            diff.get("extra") or "无",
                            row["locations"].get(lang) or "n/a"))
    if rest:
        lines.append("   …… 另有 %d 个（见 --json / --limit 0）" % rest)
    return lines


def _render(report, limit=50):
    """把报告渲染成文本行（纯函数，单测可直接断言）。"""
    lines = ["=" * 68,
             "i18n 术语治理（glossary）  根目录：%s" % report["root"],
             "时点：%s；语种：%d 个" % (report["generated_at"],
                                       len(report["languages"])),
             "=" * 68]
    lines.extend(_render_sources(report))
    lines.append("")
    lines.extend(_render_glossary(report, limit))
    lines.append("")
    lines.extend(_render_coverage(report, limit))
    lines.append("")
    lines.extend(_render_placeholders(report, limit))
    summary = report["summary"]
    lines.append("")
    lines.append("违规合计：%d 项（语种缺失 %d / key 缺失 %d / 未知 key %d / "
                 "占位符 %d / 术语混用 %d）；仅变体提示 %d 条；结论：%s"
                 % (summary["violations"], summary["missing_languages"],
                    summary["missing_keys"], summary["unknown_keys"],
                    summary["placeholder_mismatch"], summary["glossary_mixed"],
                    summary["glossary_variant_only"],
                    "通过" if summary["ok"] else "不通过"))
    return lines


# ── 自证（合成样本，不读真实语种文件）────────────────────────
def _entry_at(text, line):
    return {"text": text, "line": line, "dynamic": False}


def _sample_sources(dirty):
    """合成三语种样本：干净态与注病态的对照。"""
    if not dirty:
        return {
            "zh": {"path": "mem/zh.py", "error": "", "dynamic": 0, "texts": {
                "demo.session": _entry_at("会话已开始 {n}", 1),
                "demo.budget": _entry_at("预算剩余 {left}", 2)}},
            "en": {"path": "mem/en.py", "error": "", "dynamic": 0, "texts": {
                "demo.session": _entry_at("Session started {n}", 1),
                "demo.budget": _entry_at("Budget left {left}", 2)}},
            "ja": {"path": "mem/ja.py", "error": "", "dynamic": 0, "texts": {
                "demo.session": _entry_at("セッション開始 {n}", 1),
                "demo.budget": _entry_at("予算残り {left}", 2)}},
        }
    return {
        "zh": {"path": "mem/zh.py", "error": "", "dynamic": 0, "texts": {
            "demo.session": _entry_at("会话已开始 {n}", 1),
            "demo.budget": _entry_at("预算剩余 {left}", 2),
            "demo.quota": _entry_at("额度已用尽", 3),
            "demo.only_zh": _entry_at("仅中文 {x}", 4),
            "demo.chat": _entry_at("对话已结束", 5)}},
        "en": {"path": "mem/en.py", "error": "", "dynamic": 0, "texts": {
            "demo.session": _entry_at("Session started", 1),
            "demo.budget": _entry_at("Budget left {left}", 2),
            "demo.quota": _entry_at("Quota exhausted", 3),
            "demo.chat": _entry_at("Conversation ended", 4)}},
        "ja": {"path": "mem/ja.py", "error": "文件不存在", "dynamic": 0,
               "texts": {}},
    }


def _selftest():
    """用合成样本证明四项审计都能抓到问题；返回 `(ok, detail)`。"""
    langs = ("zh", "en", "ja")
    clean = _audit(sources=_sample_sources(False), langs=langs)
    dirty = _audit(sources=_sample_sources(True), langs=langs)
    coverage = dirty["coverage"]
    placeholders = dirty["placeholders"]
    glossary = dirty["glossary"]

    missing_langs = [row["language"] for row in coverage["missing_languages"]]
    missing_keys = [(row["key"], row["language"], row["location"])
                    for row in coverage["missing_keys"]]
    ph_keys = [row["key"] for row in placeholders["mismatched"]]
    ph_diff = {row["key"]: row["diff"] for row in placeholders["mismatched"]}
    mixed = ["%s@%s" % (row["concept"], row["language"])
             for row in glossary["mixed"]]

    detail = {
        "clean_ok": clean["summary"]["ok"],
        "clean_violations": clean["summary"]["violations"],
        "dirty_ok": dirty["summary"]["ok"],
        "dirty_violations": dirty["summary"]["violations"],
        "missing_languages": missing_langs,
        "missing_keys": missing_keys,
        "placeholder_keys": ph_keys,
        "placeholder_diff": ph_diff,
        "glossary_mixed": mixed,
        "variant_only": ["%s@%s" % (row["concept"], row["language"])
                         for row in glossary["variant_only"]],
    }
    ok = (
        clean["summary"]["ok"] and clean["summary"]["violations"] == 0
        and not clean["coverage"]["missing_keys"]
        and not clean["placeholders"]["mismatched"]
        and not clean["glossary"]["mixed"]
        and not dirty["summary"]["ok"]
        and missing_langs == ["ja"]
        and ("demo.only_zh", "en", "mem/zh.py:4") in missing_keys
        and "demo.session" in ph_keys
        and "{n}" in (ph_diff.get("demo.session") or {}).get("en", {})
        .get("missing", [])
        and "session@zh" in mixed
        and "budget@zh" in mixed
        and "budget@en" in mixed
    )
    return ok, detail


def _selftest_lines(detail, ok):
    lines = ["[selftest] 合成样本四项审计"]
    lines.append("  干净样本：违规 %d，结论 %s"
                 % (detail["clean_violations"],
                    "通过" if detail["clean_ok"] else "误报"))
    lines.append("  注病样本：违规 %d，结论 %s"
                 % (detail["dirty_violations"],
                    "通过（漏报）" if detail["dirty_ok"] else "不通过（符合预期）"))
    lines.append("  语种缺失：%r（期望 ['ja']）" % detail["missing_languages"])
    lines.append("  key 缺失：%r" % (detail["missing_keys"],))
    lines.append("  占位符不一致：%r；差异 %r"
                 % (detail["placeholder_keys"], detail["placeholder_diff"]))
    lines.append("  术语混用：%r" % (detail["glossary_mixed"],))
    lines.append("  仅变体：%r" % (detail["variant_only"],))
    lines.append("  结论：%s" % ("通过" if ok else "失败 —— 审计抓到 0 条视为未验证"))
    return lines


# ── CLI ───────────────────────────────────────────────────────
def _emit(text):
    """写 stdout；非 UTF-8 终端用 backslashreplace 兜底，不因编码崩掉。"""
    if not text.endswith("\n"):
        text += "\n"
    try:
        sys.stdout.write(text)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        sys.stdout.write(text.encode(encoding, "backslashreplace")
                         .decode(encoding))
    try:
        sys.stdout.flush()
    except (OSError, ValueError):
        pass


def _main(argv=None):
    parser = argparse.ArgumentParser(
        description="i18n 术语治理：术语混用 / key 缺失 / 语种缺失 / "
                    "占位符一致性（只读）")
    parser.add_argument("--json", action="store_true",
                        help="输出机器可读 JSON（含全量清单）")
    parser.add_argument("--keys", default="",
                        help="只检查给定 key（逗号分隔）")
    parser.add_argument("--only", default="",
                        help="只跑指定项：glossary,coverage,placeholder")
    parser.add_argument("--limit", type=int, default=50,
                        help="明细打印上限；0 表示不截断（默认 50）")
    parser.add_argument("--root", default="",
                        help="仓库根目录（默认按本文件位置上溯）")
    parser.add_argument("--selftest", action="store_true",
                        help="只在合成样本上自证四项审计能抓到问题")
    args = parser.parse_args(argv)

    if args.selftest:
        ok, detail = _selftest()
        if args.json:
            _emit(json.dumps({"ok": ok, "detail": detail},
                             ensure_ascii=False, indent=2))
        else:
            _emit("\n".join(_selftest_lines(detail, ok)))
        return 0 if ok else 1

    only = [item.strip() for item in args.only.split(",") if item.strip()]
    valid = {"glossary", "coverage", "placeholder"}
    unknown = [item for item in only if item not in valid]
    if unknown:
        _emit("未知审计项：%r（可选 %s）" % (unknown, sorted(valid)))
        return 2
    keys = [item.strip() for item in args.keys.split(",") if item.strip()]
    report = _audit(root=args.root or None, keys=keys or None,
                    only=only or None)
    if args.json:
        _emit(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _emit("\n".join(_render(report, args.limit)))
    return 0 if report["summary"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(_main())
