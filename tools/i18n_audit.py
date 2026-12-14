#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""i18n 缺翻译审计（L19，2026-11-10）。

为什么需要这个工具
------------------
项目硬规则要求「新增任何界面文本必须走多语言配置、补齐所有预设语种」。
但规则只有人记得，就会漏。本工具把它拆成三项**可证伪**的审计：

  ① 硬编码扫描：界面渲染模块里，含中日韩汉字的字符串字面量（含 f-string
     片段）如果没有被取词函数 `t()`（含 `_t` / `i18n.t` 等已知别名）包裹，
     就列成命中，给出 文件:行号:原文；
  ② key 覆盖：以基准语种 `zh` 为全集，逐语种列出缺失 key 与多余 key
     （多余 key = 只存在于该语种文件、基准语种没有，通常是删功能留下的垃圾）；
  ③ 占位符一致性：同一 key 在各语种里的格式化占位符集合必须一致。
     翻译时手误删掉一个 `{n}` 不会报错，只会在切到该语种时崩，最难查。

默认只读：**不修改任何语种文件**。唯一落盘路径是 `--write-baseline`
（写棘轮基线），修改译文必须人工确认后另走流程。

硬编码为什么用棘轮而不是「违规即红」
------------------------------------
存量 4078 处一次性挂成 rc=1，只会变成第五个「永远红、没人看」的门禁。
改成逐文件棘轮：基线只许降、不许升，新文件必须显式登记。判据从
「有没有违规」变成「比上次多了没有」——后者才有信息量。

三桶闭合（本工具唯一的自证式）
------------------------------
含汉字字符串常量必须恰好落进三个互斥桶：
`命中 + 排除 + 已取词 == 含汉字常量总数`。任一桶为空也要打印 0。
等式不闭合说明分类逻辑漏了分支，此时命中数不再有意义，工具直接判红。

防假绿（四条，缺一条都不算验证过）
----------------------------------
1. `--selftest` 用合成样本注入「已知硬编码」「缺占位符」「缺/多 key」
   「基线压低」「未登记新文件」，全部必须报出来，否则退出码非 0；
2. 排除项全部写成显式白名单（路径 / docstring / 注释 / 日志 / raise /
   assert / compare / 已取词），并**打印排除统计**，不许静默跳过；
3. 报告首行给分母：「扫描了 N 个文件、命中 M 处、排除 K 处、已取词 W 处」，
   并给出三桶闭合式；
4. 计数必须带时点证据：`generated_at` + `git rev-parse --short HEAD` +
   `git status --porcelain` 行数；同时打印两次报告之间的
   `new_files` / `removed_files` 进出明细。

用法
----
    python tools/i18n_audit.py                    # 三项全跑，打印可读报告
    python tools/i18n_audit.py --json             # 机器可读（含全量命中清单）
    python tools/i18n_audit.py --selftest         # 只在合成样本上自证
    python tools/i18n_audit.py --only coverage    # 只跑某一项（逗号分隔）
    python tools/i18n_audit.py --limit 0          # 命中清单不截断
    python tools/i18n_audit.py --write-baseline   # 记录/降档棘轮基线

退出码：0 = 选中项无违规（硬编码项按棘轮判定）；1 = 有违规；2 = 参数错误。

零第三方依赖；默认不写文件；不判断平台。
"""
import argparse
import ast
import datetime
import glob as _glob
import importlib
import io
import json
import os
import re
import string
import subprocess
import sys
import tempfile
import tokenize

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

#: 含汉字就算候选文案（扩展 A 区 + 基本区 + 兼容区）。
_CJK = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

#: 默认扫描面：CLI 渲染/界面层。服务端有独立闸
#: (`tests/server_i18n_guard_test.py`)，这里不重复。
DEFAULT_SCAN_GLOBS = (
    "xlly_harness/cli/*.py",
)

#: 路径白名单：资源本体、转发层、测试、日志/运行态目录。
PATH_EXCLUDE_PREFIXES = (
    "xlly_harness/i18n_data/",
    "tests/",
    "runtime/",
    "archive/",
    "_attic/",
    "docs/",
)
PATH_EXCLUDE_BASENAMES = frozenset({
    "i18n.py",            # 底座：zh/en 数据源
    "i18n_registry.py",   # 目录/占位符实现本身
    "tui_i18n.py",        # 兼容转发层
})
PATH_EXCLUDE_SUFFIXES = ("_test.py",)

#: 取词函数的本地名与模块别名（与 i18n_registry 保持同一套口径）。
TEXT_FUNCS = frozenset({"t", "_t", "_t0", "_ti18n", "_tt", "_ui_text"})
TEXT_MODULE_ALIASES = frozenset({"i18n", "_i18n", "tui_i18n", "I"})

#: 日志/审计函数名：这些位置的字面量是内部留痕，不是界面文案。
LOG_FUNCS = frozenset({"_note", "_qnote", "note", "qnote", "_log", "log",
                       "warn", "debug"})
LOG_ATTRS = frozenset({"debug", "info", "warning", "warn", "error",
                       "exception", "critical", "audit", "trace", "log",
                       "note"})

#: 基准语种：key 全集与占位符基准都取它。
BASELINE_LANG = "zh"

#: 硬编码棘轮基线（入库）：`{path: 数量}`，只许降不许升。
HARDCODED_BASELINE = os.path.join(_ROOT, "tools",
                                  "i18n_hardcoded_baseline.json")

#: 基线里没有的新文件，命中数超过该阈值即失败（要求显式登记）。
DEFAULT_NEW_FILE_THRESHOLD = 0

#: 优先迁移清单：设置向导是用户最常看的中文界面，单列，不混在降序表里。
PRIORITY_FILES = (
    "xlly_harness/cli/setup.py",
    "xlly_harness/cli/tui_settings.py",
    "xlly_harness/cli/tui_setting_pages.py",
)


# ── 通用 ──────────────────────────────────────────────────────
def _rel(path, root):
    try:
        return os.path.relpath(path, root).replace(os.sep, "/")
    except ValueError:                   # Windows 跨盘符
        return os.path.abspath(path).replace(os.sep, "/")


def _path_excluded(rel):
    """路径级白名单判定（显式规则，命中原因随报告打印）。"""
    base = rel.rsplit("/", 1)[-1]
    if base in PATH_EXCLUDE_BASENAMES:
        return "资源本体/转发层"
    if any(rel.startswith(p) for p in PATH_EXCLUDE_PREFIXES):
        return "资源/测试/运行态目录"
    if any(rel.endswith(s) for s in PATH_EXCLUDE_SUFFIXES):
        return "测试文件"
    return ""


# ── ① 硬编码扫描 ──────────────────────────────────────────────
def _bare_string_ids(tree):
    """docstring / 裸字符串语句的常量 id。"""
    out = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            out.add(id(node.value))
    return out


def _parent_map(tree):
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    return parents


def _is_text_call(call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in TEXT_FUNCS
    if isinstance(func, ast.Attribute) and func.attr == "t":
        base = func.value
        return isinstance(base, ast.Name) and base.id in TEXT_MODULE_ALIASES
    return False


def _wrapped_ids(tree):
    """被取词函数**首参**包裹的字符串常量 id。

    只认首参：`t(key, "中文兜底")` 的第二实参仍是硬编码文案，必须报。
    """
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_text_call(node):
            continue
        if not node.args:
            continue
        for child in ast.walk(node.args[0]):
            if (isinstance(child, ast.Constant)
                    and isinstance(child.value, str)):
                out.add(id(child))
    return out


def _is_log_call(call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in LOG_FUNCS
    if isinstance(func, ast.Attribute):
        return func.attr in LOG_ATTRS
    return False


def _skip_reason(node, parents):
    """非界面位置的显式排除原因；空串表示命中。"""
    cur = parents.get(id(node))
    while cur is not None:
        if isinstance(cur, ast.Raise):
            return "raise 异常消息"
        if isinstance(cur, ast.Assert):
            return "assert 断言"
        if isinstance(cur, ast.Compare):
            return "比较哨兵"
        if isinstance(cur, ast.Call) and _is_log_call(cur):
            return "日志/审计调用"
        cur = parents.get(id(cur))
    return ""


def _comment_cjk_count(src):
    """含汉字的注释行数（注释不进 AST，单独用 tokenize 统计）。"""
    count = 0
    readline = io.StringIO(src).readline
    for tok in tokenize.generate_tokens(readline):
        if tok.type == tokenize.COMMENT and _CJK.search(tok.string):
            count += 1
    return count


def scan_one_file(path, rel):
    """扫一个文件，返回 `{constants, cjk, excluded, wrapped, comments, hits}`。

    三个互斥桶：`hits`（未取词）/ `excluded`（非界面位置）/ `wrapped`
    （被取词函数首参包裹）。三者之和必须等于 `cjk`，这是本工具的自证式。
    """
    with io.open(path, encoding="utf-8-sig") as fh:
        src = fh.read()
    tree = ast.parse(src, filename=path)
    bare = _bare_string_ids(tree)
    parents = _parent_map(tree)
    wrapped = _wrapped_ids(tree)
    excluded = {}
    hits = []
    constants = 0
    cjk = 0
    wrapped_count = 0

    def bump(reason):
        excluded[reason] = excluded.get(reason, 0) + 1

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant)
                and isinstance(node.value, str)):
            continue
        constants += 1
        if not _CJK.search(node.value):
            continue
        cjk += 1
        if id(node) in wrapped:
            wrapped_count += 1
        elif id(node) in bare:
            bump("docstring/裸字符串语句")
        else:
            reason = _skip_reason(node, parents)
            if reason:
                bump(reason)
            else:
                hits.append({"path": rel, "line": node.lineno,
                             "text": node.value})

    return {"constants": constants, "cjk": cjk, "excluded": excluded,
            "wrapped": wrapped_count,
            "comments": _comment_cjk_count(src), "hits": hits}


def scan_hardcoded(root=None, globs=None, files=None):
    """扫描界面模块，返回完整统计（含分母与排除明细）。"""
    root = os.path.abspath(root or _ROOT)
    if files is None:
        paths = set()
        for pattern in (DEFAULT_SCAN_GLOBS if globs is None else globs):
            for item in _glob.glob(os.path.join(root, pattern)):
                if os.path.isfile(item) and item.endswith(".py"):
                    paths.add(os.path.abspath(item))
        paths = sorted(paths)
    else:
        paths = [os.path.abspath(p) for p in files]

    scanned, skipped = [], []
    for path in paths:
        rel = _rel(path, root)
        why = _path_excluded(rel)
        if why:
            skipped.append({"path": rel, "reason": why})
        else:
            scanned.append(path)

    result = {"root": root, "files_scanned": len(scanned),
              "files_excluded": skipped, "constants": 0, "cjk": 0,
              "excluded": {}, "wrapped": 0, "comments": 0, "hits": [],
              "counts": {}, "parse_errors": []}
    for path in scanned:
        rel = _rel(path, root)
        try:
            one = scan_one_file(path, rel)
        except (SyntaxError, UnicodeDecodeError, tokenize.TokenError) as exc:
            # 半写/坏文件：不崩、不静默。计数不完整必须显式上报，
            # 且这种状态下禁止写基线（否则会把漏算固化成基线）。
            result["parse_errors"].append({
                "path": rel,
                "error": "%s: %s" % (type(exc).__name__, exc)})
            continue
        result["constants"] += one["constants"]
        result["cjk"] += one["cjk"]
        result["comments"] += one["comments"]
        result["wrapped"] += one["wrapped"]
        result["counts"][rel] = len(one["hits"])
        for key, val in one["excluded"].items():
            result["excluded"][key] = result["excluded"].get(key, 0) + val
        result["hits"].extend(one["hits"])

    result["hits"].sort(key=lambda h: (h["path"], h["line"], h["text"]))
    result["excluded_total"] = sum(result["excluded"].values())
    result["hit_total"] = len(result["hits"])
    #: 唯一自证式：三桶必须恰好覆盖全部含汉字常量，多一个少一个都说明
    #: 分类逻辑漏了分支，此时 4078 这个数不再有意义。
    result["bucket_sum"] = (result["hit_total"] + result["excluded_total"]
                            + result["wrapped"])
    result["closure_ok"] = result["bucket_sum"] == result["cjk"]
    by_file = {}
    for hit in result["hits"]:
        by_file[hit["path"]] = by_file.get(hit["path"], 0) + 1
    result["hits_by_file"] = dict(sorted(by_file.items(),
                                         key=lambda kv: (-kv[1], kv[0])))
    return result


# ── 证据时点 / 棘轮基线 ───────────────────────────────────────
def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def git_evidence(root=None):
    """门禁计数必须带时点证据：`HEAD` 与脏文件数，缺一项视为未测。"""
    root = os.path.abspath(root or _ROOT)
    out = {"head": "", "dirty": None, "complete": False}
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                              cwd=root, capture_output=True, text=True,
                              timeout=15)
        if head.returncode == 0:
            out["head"] = head.stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"],
                               cwd=root, capture_output=True, text=True,
                               timeout=30)
        if dirty.returncode == 0:
            out["dirty"] = len([line for line in dirty.stdout.splitlines()
                                if line.strip()])
        out["complete"] = bool(out["head"]) and out["dirty"] is not None
    except (OSError, subprocess.SubprocessError):
        pass
    return out


def load_baseline(path=None):
    """读硬编码棘轮基线。返回 `(baseline, error)`，不吞格式错误。"""
    path = path or HARDCODED_BASELINE
    if not os.path.isfile(path):
        return None, "基线文件不存在：%s（用 --write-baseline 生成）" % _rel(
            path, _ROOT)
    try:
        with io.open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        return None, "基线读取失败：%s: %s" % (type(exc).__name__, exc)
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        return None, "基线格式错误：缺少 files 字典"
    clean = {}
    for key, val in files.items():
        if (not isinstance(key, str) or not isinstance(val, int)
                or isinstance(val, bool) or val < 0):
            return None, "基线格式错误：%r -> %r" % (key, val)
        clean[key] = val
    return {"files": clean, "meta": data.get("_meta", {})}, ""


def write_baseline(hc, path=None, git=None):
    """原子写入棘轮基线（唯一会落盘的路径，需显式 `--write-baseline`）。"""
    from xlly_harness.utils.io import save_json

    path = path or HARDCODED_BASELINE
    git = git or git_evidence()
    payload = {
        "_meta": {"generated_at": _now(), "git_head": git.get("head", ""),
                  "git_dirty": git.get("dirty"),
                  "total": hc["hit_total"],
                  "files_scanned": hc["files_scanned"]},
        "files": dict(sorted(hc["counts"].items())),
    }
    ok, why = save_json(path, payload, backup=False)
    return ok, why, payload


def compare_baseline(hc, baseline,
                     new_file_threshold=DEFAULT_NEW_FILE_THRESHOLD):
    """逐文件棘轮：不许增长、总量不许增长、新文件须显式登记。"""
    files = baseline["files"]
    base_total = sum(files.values())
    current_total = hc["hit_total"]
    violations = []
    rows = []
    for path in sorted(set(files) | set(hc["counts"])):
        current = hc["counts"].get(path)
        base = files.get(path)
        if current is None:
            rows.append({"path": path, "current": 0, "baseline": base,
                         "delta": -base})
            continue
        if base is None:
            rows.append({"path": path, "current": current, "baseline": 0,
                         "delta": current})
            if current > new_file_threshold:
                violations.append({"kind": "未登记新文件", "path": path,
                                   "current": current,
                                   "baseline": None})
            continue
        rows.append({"path": path, "current": current, "baseline": base,
                     "delta": current - base})
        if current > base:
            violations.append({"kind": "逐文件增长", "path": path,
                               "current": current, "baseline": base})
    if current_total > base_total:
        violations.append({"kind": "总量增长", "path": "*",
                           "current": current_total, "baseline": base_total})
    return {
        "ok": not violations,
        "violations": violations,
        "total": {"current": current_total, "baseline": base_total},
        "rows": rows,
        "new_files": sorted(set(hc["counts"]) - set(files)),
        "removed_files": sorted(set(files) - set(hc["counts"])),
        "new_file_threshold": new_file_threshold,
        "baseline_meta": baseline.get("meta", {}),
    }


# ── ② key 覆盖 / ③ 占位符一致性 ───────────────────────────────
def load_catalog():
    """反解 `{key: {lang: text}}`，不触发 `_ensure_lang` 副作用。

    返回 `(catalog, errors)`；某语种模块加载失败时记进 `errors`，
    **不静默跳过**（跳过会把「没加载」伪装成「没缺」）。
    """
    from xlly_harness import i18n

    out = {}
    errors = {}
    for lang in i18n.LANGS:
        try:
            if lang in ("zh", "en"):
                for key, item in i18n._MESSAGES.items():
                    text = item.get(lang)
                    if text:
                        out.setdefault(key, {})[lang] = text
                continue
            mod = getattr(i18n, "_LANG_MODULES", {}).get(lang)
            if not mod:
                errors[lang] = "未在 i18n._LANG_MODULES 登记"
                continue
            data = importlib.import_module(
                "." + mod, "xlly_harness.i18n_data").TEXTS
            for key, text in data.items():
                if text:
                    out.setdefault(key, {})[lang] = text
        except Exception as exc:                     # noqa: BLE001
            errors[lang] = "%s: %s" % (type(exc).__name__, exc)
    return out, errors


def audit_coverage(cat, langs, baseline=BASELINE_LANG):
    """逐语种缺 key / 多 key。多 key = 该语种有、基准语种没有。"""
    base_keys = {k for k, v in cat.items() if v.get(baseline)}
    out = {"baseline": baseline, "baseline_keys": len(base_keys),
           "languages": {}}
    for lang in langs:
        have = {k for k, v in cat.items() if v.get(lang)}
        out["languages"][lang] = {
            "present": len(have),
            "missing": sorted(base_keys - have),
            "extra": sorted(have - base_keys),
        }
    return out


def placeholder_signature(text):
    """占位符签名：`(字段名, 转换, 格式说明)` 的排序列表。

    自动编号 `{}` 记为 `<auto>`，并保留重复次数（`{} {}` ≠ `{}`）。
    括号写坏时返回带 `__malformed__` 的签名，必然与其他语种不等。
    """
    try:
        parts = list(string.Formatter().parse(text or ""))
    except ValueError as exc:
        return [("__malformed__", str(exc), "")]
    sig = []
    for _literal, field, spec, conv in parts:
        if field is None:                  # `{{` / `}}` 转义
            continue
        sig.append((field or "<auto>", conv or "", spec or ""))
    return sorted(sig)


def audit_placeholders(cat, langs, baseline=BASELINE_LANG):
    """同一 key 跨语种占位符不一致的清单（含各语种签名明细）。"""
    mismatched = []
    checked = 0
    for key in sorted(cat):
        item = cat[key]
        base_text = item.get(baseline)
        if not base_text:
            sample = next((item[x] for x in langs if item.get(x)), "")
            base_text = sample
        base_sig = placeholder_signature(base_text)
        checked += 1
        sigs = {}
        bad_langs = []
        for lang in langs:
            text = item.get(lang)
            if not text:
                continue
            cur = placeholder_signature(text)
            sigs[lang] = [list(x) for x in cur]
            if cur != base_sig:
                bad_langs.append(lang)
        if bad_langs:
            mismatched.append({"key": key, "languages": bad_langs,
                               "baseline": [list(x) for x in base_sig],
                               "signatures": sigs})
    return {"checked": checked, "mismatched": mismatched}


# ── 自证样本 ──────────────────────────────────────────────────
_SAMPLE_UI = '''# -*- coding: utf-8 -*-
"""中文模块 docstring（应排除）。"""
from xlly_harness.i18n import t

# 中文注释（应排除）


def render(n, flag):
    _qnote("日志中文（应排除）")
    if flag:
        raise ValueError("异常中文（应排除）")
    assert n >= 0, "断言中文（应排除）"
    if flag == "比较中文（应排除）":
        return t("demo.ph", n=n)
    wrapped = t("中文键（应取词）")
    bare = "裸中文（应命中）"
    joined = f"插值中文（应命中）{n}"
    return wrapped + bare + joined
'''

_SAMPLE_CATALOG = {
    "demo.base": {"zh": "基准文案", "en": "baseline text",
                  "ja": "基準の文言"},
    "demo.missing": {"zh": "只有基准语种有", "en": "baseline only"},
    "demo.extra": {"en": "extra key without baseline"},
    "demo.ph": {"zh": "共有 {n} 项", "en": "total items", "ja": "計 {n} 件"},
}


def selftest(verbose=True):
    """用合成样本证明三项审计都能抓到问题。返回 `(ok, detail)`。"""
    detail = {}
    tmp = tempfile.mkdtemp(prefix="xlly-i18n-audit-")
    try:
        sample = os.path.join(tmp, "sample_ui.py")
        with io.open(sample, "w", encoding="utf-8") as fh:
            fh.write(_SAMPLE_UI)

        hard = scan_hardcoded(root=tmp, files=[sample])
        texts = sorted(h["text"] for h in hard["hits"])
        want_hard = ["插值中文（应命中）", "裸中文（应命中）"]
        detail["hardcoded"] = {"hits": texts, "want": want_hard}

        langs = ("zh", "en", "ja")
        cov = audit_coverage(_SAMPLE_CATALOG, langs)
        got_missing = cov["languages"]["ja"]["missing"]
        got_extra = cov["languages"]["en"]["extra"]
        detail["coverage"] = {"missing_ja": got_missing,
                              "extra_en": got_extra}
        say_missing = "demo.missing" in got_missing
        say_extra = "demo.extra" in got_extra

        ph = audit_placeholders(_SAMPLE_CATALOG, langs)
        ph_keys = [m["key"] for m in ph["mismatched"]]
        detail["placeholders"] = {"mismatched": ph_keys}
        say_ph = "demo.ph" in ph_keys

        # 三桶必须闭合：hits + excluded + wrapped == 含汉字常量数。
        say_closure = hard["closure_ok"]
        say_wrapped = hard["wrapped"] == 1

        # 棘轮负向对照：基线压低必须判红；未登记新文件必须判红。
        sample_rel = "sample_ui.py"
        base_ok = compare_baseline(
            hard, {"files": {sample_rel: hard["hit_total"]}, "meta": {}})
        base_low = compare_baseline(
            hard, {"files": {sample_rel: 0}, "meta": {}})
        base_new = compare_baseline(hard, {"files": {}, "meta": {}})
        say_ratchet = (base_ok["ok"] and not base_low["ok"]
                       and not base_new["ok"])
        detail["ratchet"] = {"at_baseline_ok": base_ok["ok"],
                             "lowered_ok": base_low["ok"],
                             "newfile_ok": base_new["ok"]}

        say_excluded = hard["excluded_total"] >= 4
        ok = (texts == want_hard and say_missing and say_extra and say_ph
              and say_excluded and say_closure and say_wrapped
              and say_ratchet)
        detail["hardcoded"]["excluded"] = hard["excluded"]
        detail["hardcoded"]["wrapped"] = hard["wrapped"]
        detail["hardcoded"]["cjk"] = hard["cjk"]
        detail["hardcoded"]["closure"] = [hard["hit_total"],
                                          hard["excluded_total"],
                                          hard["wrapped"],
                                          hard["bucket_sum"], hard["cjk"]]
        detail["hardcoded"]["comments"] = hard["comments"]
    finally:
        _rmtree(tmp)

    if verbose:
        print("[selftest] 合成样本三项审计")
        print("  ① 硬编码命中：%r（期望 %r）"
              % (detail["hardcoded"]["hits"], detail["hardcoded"]["want"]))
        print("  ① 三桶：命中 %d + 排除 %d + 已取词 %d = %d（含汉字常量 %d）"
              % tuple(detail["hardcoded"]["closure"]))
        print("  ① 排除统计：%r；注释 %d 行"
              % (detail["hardcoded"]["excluded"],
                 detail["hardcoded"]["comments"]))
        print("  ② 缺 key：%r；多 key：%r"
              % (detail["coverage"]["missing_ja"],
                 detail["coverage"]["extra_en"]))
        print("  ③ 占位符不一致：%r" % (detail["placeholders"]["mismatched"],))
        print("  棘轮：基线持平 %s / 基线压低 %s / 新文件未登记 %s（后两项须 False）"
              % (detail["ratchet"]["at_baseline_ok"],
                 detail["ratchet"]["lowered_ok"],
                 detail["ratchet"]["newfile_ok"]))
        print("  结论：%s" % ("通过" if ok else "失败 —— 审计抓到 0 条，视为未验证"))
    return ok, detail


def _rmtree(path):
    import shutil
    try:
        shutil.rmtree(path)
    except OSError:
        pass


# ── 报告 ──────────────────────────────────────────────────────
def build_report(root=None, only=None, limit=200, baseline_path=None,
                 new_file_threshold=DEFAULT_NEW_FILE_THRESHOLD):
    from xlly_harness import i18n

    only = only or ["hardcoded", "coverage", "placeholder"]
    langs = list(i18n.LANGS)
    cat, errors = load_catalog()
    report = {"root": os.path.abspath(root or _ROOT),
              "generated_at": _now(), "git": git_evidence(root),
              "languages": langs, "baseline": BASELINE_LANG,
              "load_errors": errors, "enabled": only}

    violations = len(errors)
    if "hardcoded" in only:
        hc = scan_hardcoded(root=root)
        report["hardcoded"] = hc
        if not hc["closure_ok"]:
            violations += 1
        # 解析失败 = 计数不完整，按违规处理（不崩、不静默）。
        violations += len(hc["parse_errors"])
        base, base_err = load_baseline(baseline_path)
        if base_err:
            report["hardcoded_ratchet"] = {"ok": False, "error": base_err,
                                           "violations": []}
            violations += 1
        else:
            ratchet = compare_baseline(hc, base, new_file_threshold)
            ratchet["error"] = ""
            report["hardcoded_ratchet"] = ratchet
            violations += len(ratchet["violations"])
    if "coverage" in only:
        report["coverage"] = audit_coverage(cat, langs)
        for lang, item in report["coverage"]["languages"].items():
            violations += len(item["missing"]) + len(item["extra"])
    if "placeholder" in only:
        report["placeholder"] = audit_placeholders(cat, langs)
        violations += len(report["placeholder"]["mismatched"])

    report["violations"] = violations
    report["ok"] = violations == 0
    report["limit"] = limit
    return report


def _print_hardcoded(hc, ratchet, limit):
    print("① 硬编码扫描（界面渲染层）")
    print("   命中 = 未被取词函数包裹的含汉字字面量（静态候选，需人工判定"
          "是否界面文案；不含注释/docstring/日志/异常/断言）")
    print("   扫描面：%d 个文件；路径白名单排除 %d 个文件"
          % (hc["files_scanned"], len(hc["files_excluded"])))
    for item in hc["files_excluded"]:
        print("     - 排除 %s（%s）" % (item["path"], item["reason"]))
    ex = hc["excluded"]
    ex_text = "、".join("%s %d" % (k, v) for k, v in sorted(ex.items())) or "无"
    print("   字符串常量：%d 个；含汉字：%d 个"
          % (hc["constants"], hc["cjk"]))
    print("   三桶：命中 %d + 排除 %d（%s）+ 已取词 %d = %d "
          "[%s] 含汉字常量 %d"
          % (hc["hit_total"], hc["excluded_total"], ex_text, hc["wrapped"],
             hc["bucket_sum"], "闭合" if hc["closure_ok"] else "不闭合",
             hc["cjk"]))
    if not hc["closure_ok"]:
        print("   [!!] 三桶不闭合，本报告所有计数作废，先修分类逻辑")
    print("   另有含汉字注释 %d 行" % hc["comments"])
    if hc["parse_errors"]:
        print("   解析失败 %d 个文件（计数不完整，不可作为基线）[!!]"
              % len(hc["parse_errors"]))
        for item in hc["parse_errors"][:10]:
            print("     - %s：%s" % (item["path"], item["error"]))

    rows = (ratchet or {}).get("rows") or []
    base_map = {r["path"]: r for r in rows}
    if ratchet is None or ratchet.get("error"):
        print("   棘轮：[!!] %s" % ((ratchet or {}).get("error") or "基线缺失"))
    else:
        total = ratchet["total"]
        print("   棘轮：总量 %d / 基线 %d（%+d）；逐文件基线 %d 个"
              % (total["current"], total["baseline"],
                 total["current"] - total["baseline"], len(base_map)))
        print("   文件进出：新增 %d 个 %r；消失 %d 个 %r"
              % (len(ratchet["new_files"]), ratchet["new_files"][:10],
                 len(ratchet["removed_files"]),
                 ratchet["removed_files"][:10]))
        print("   棘轮违规：%d 条%s"
              % (len(ratchet["violations"]),
                 "" if ratchet["ok"] else "  [!!] 只许降不许升"))
        for item in ratchet["violations"]:
            print("     - %s %s：当前 %r / 基线 %r"
                  % (item["kind"], item["path"], item["current"],
                     item["baseline"]))

    print("   优先迁移清单（设置向导，用户最常看，单列不混入降序）：")
    for path in PRIORITY_FILES:
        row = base_map.get(path, {})
        print("     %5d / %5s  %s"
              % (hc["counts"].get(path, 0), row.get("baseline", "未登记"),
                 path))

    rest = [r for r in rows
            if r["path"] not in PRIORITY_FILES
            and (r["current"] or r["baseline"])]
    rest.sort(key=lambda r: (-r["current"], r["path"]))
    print("   逐文件 current / baseline（非零 %d 个文件）：" % len(rest))
    for row in rest:
        print("     %5d / %5d  %+5d  %s"
              % (row["current"], row["baseline"], row["delta"], row["path"]))

    if hc["hits"]:
        shown = hc["hits"] if limit <= 0 else hc["hits"][:limit]
        head = "全部" if len(shown) == len(hc["hits"]) else \
            "仅显示前 %d 条（共 %d 条，完整清单见 --json / --limit 0）" % (
                len(shown), len(hc["hits"]))
        print("   命中明细（%s）：" % head)
        for hit in shown:
            text = hit["text"].replace("\n", "\\n")
            if len(text) > 80:
                text = text[:80] + "…"
            print("     %s:%d: %r" % (hit["path"], hit["line"], text))
    print("")


def _print_coverage(cov, errors, limit):
    print("② key 覆盖（基准语种 %s，%d 个 key）"
          % (cov["baseline"], cov["baseline_keys"]))
    if errors:
        print("   语种模块加载失败 %d 个：" % len(errors))
        for lang, err in sorted(errors.items()):
            print("     - %s: %s" % (lang, err))
    for lang, item in cov["languages"].items():
        miss, extra = item["missing"], item["extra"]
        print("   %-6s 有 %d 个；缺 %d / 多 %d"
              % (lang, item["present"], len(miss), len(extra)))
        for key in (miss if limit <= 0 else miss[:limit]):
            print("     - 缺 %s" % key)
        if limit > 0 and len(miss) > limit:
            print("     - …… 另有 %d 个缺失 key（见 --json）"
                  % (len(miss) - limit))
        for key in (extra if limit <= 0 else extra[:limit]):
            print("     + 多 %s" % key)
        if limit > 0 and len(extra) > limit:
            print("     + …… 另有 %d 个多余 key（见 --json）"
                  % (len(extra) - limit))
    print("")


def _print_placeholder(ph, limit):
    bad = ph["mismatched"]
    print("③ 占位符一致性（检查 %d 个 key，异常 %d 个）"
          % (ph["checked"], len(bad)))
    shown = bad if limit <= 0 else bad[:limit]
    for item in shown:
        print("   - %s：不一致语种 %r" % (item["key"], item["languages"]))
        print("     基准 %r" % (item["baseline"],))
        for lang in item["languages"]:
            print("     %-6s %r" % (lang, item["signatures"][lang]))
    if limit > 0 and len(bad) > limit:
        print("   …… 另有 %d 个异常 key（见 --json）" % (len(bad) - limit))
    print("")


def print_report(report):
    hc = report.get("hardcoded")
    git = report.get("git", {})
    print("=" * 72)
    print("i18n 缺翻译审计（L19）  根目录：%s" % report["root"])
    print("时点：%s；HEAD：%s；脏文件：%s%s"
          % (report.get("generated_at"), git.get("head") or "n/a",
             "n/a" if git.get("dirty") is None else git.get("dirty"),
             "" if git.get("complete") else "  [!!] 证据不全，视为未测"))
    print("语种 %d 个：%s" % (len(report["languages"]),
                            " ".join(report["languages"])))
    print("=" * 72)
    limit = report.get("limit", 200)
    if hc is not None:
        print("分母：扫描了 %d 个文件，命中 %d 处，排除 %d 处，已取词 %d 处"
              "（含注释 %d 行）"
              % (hc["files_scanned"], hc["hit_total"], hc["excluded_total"],
                 hc["wrapped"], hc["comments"]))
        print("")
        _print_hardcoded(hc, report.get("hardcoded_ratchet"), limit)
    if "coverage" in report:
        _print_coverage(report["coverage"], report.get("load_errors", {}),
                        limit)
    if "placeholder" in report:
        _print_placeholder(report["placeholder"], limit)
    print("违规合计：%d 项；结论：%s"
          % (report["violations"], "通过" if report["ok"] else "不通过"))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="i18n 缺翻译审计：硬编码 / key 覆盖 / 占位符一致性")
    parser.add_argument("--json", action="store_true",
                        help="输出机器可读 JSON（含全量清单）")
    parser.add_argument("--selftest", action="store_true",
                        help="只在合成样本上自证三项审计能抓到问题")
    parser.add_argument("--only", default="",
                        help="只跑指定项：hardcoded,coverage,placeholder")
    parser.add_argument("--limit", type=int, default=200,
                        help="明细打印上限；0 表示不截断（默认 200）")
    parser.add_argument("--write-baseline", action="store_true",
                        help="把当前逐文件命中数写进棘轮基线（唯一落盘路径）")
    parser.add_argument("--new-file-threshold", type=int,
                        default=DEFAULT_NEW_FILE_THRESHOLD,
                        help="基线外新文件允许的命中数上限（默认 0）")
    args = parser.parse_args(argv)

    if args.selftest:
        ok, detail = selftest()
        if args.json:
            print(json.dumps({"ok": ok, "detail": detail},
                             ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.write_baseline:
        hc = scan_hardcoded()
        if hc["parse_errors"]:
            print("[!!] %d 个文件解析失败（计数不完整），拒绝写基线："
                  % len(hc["parse_errors"]))
            for item in hc["parse_errors"][:10]:
                print("     - %s：%s" % (item["path"], item["error"]))
            return 1
        if not hc["closure_ok"]:
            print("[!!] 三桶不闭合（命中 %d + 排除 %d + 已取词 %d = %d ≠ "
                  "含汉字 %d），拒绝把无效计数写进基线"
                  % (hc["hit_total"], hc["excluded_total"], hc["wrapped"],
                     hc["bucket_sum"], hc["cjk"]))
            return 1
        ok, why, payload = write_baseline(hc)
        print("棘轮基线：%s（%s）"
              % (_rel(HARDCODED_BASELINE, _ROOT),
                 "已写入" if ok else "写入失败：" + why))
        print("  时点 %s；HEAD %s；脏文件 %s"
              % (payload["_meta"]["generated_at"],
                 payload["_meta"]["git_head"] or "n/a",
                 payload["_meta"]["git_dirty"]))
        print("  总量 %d；文件 %d 个；三桶：命中 %d + 排除 %d + 已取词 %d = %d"
              % (hc["hit_total"], len(hc["counts"]), hc["hit_total"],
                 hc["excluded_total"], hc["wrapped"], hc["bucket_sum"]))
        return 0 if ok else 1

    only = [x.strip() for x in args.only.split(",") if x.strip()]
    valid = {"hardcoded", "coverage", "placeholder"}
    unknown = [x for x in only if x not in valid]
    if unknown:
        print("未知审计项：%r（可选 %s）" % (unknown, sorted(valid)))
        return 2

    report = build_report(only=only or None, limit=args.limit,
                          new_file_threshold=args.new_file_threshold)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
