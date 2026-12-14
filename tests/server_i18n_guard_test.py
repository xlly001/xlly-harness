# -*- coding: utf-8 -*-
"""国际化防回归闸（i18n guard）。

两道闸
------
A) **服务端不得写死用户可见中文**：AST 扫描 ``xlly_harness/server/*.py``，
   只在"会进入 HTTP/SSE 响应体"的位置检查环境里的中文字面量：
   - 面向用户的 dict 键下的值（error / hint / note / reason / text / detail /
     message / msg / title / label / notice / why / question ...）
   - 直接 ``return`` 的字符串（含 return 元组元素）
   - ``_ev/_err/_ok/_fail`` 等响应构造助手的参数
   - 上述位置的 ``BinOp``/``JoinedStr``/``BoolOp``/``IfExp`` 分支里的常量

   刻意**不检查**：docstring、注释、``logger``/``_qnote`` 调用、``raise``
   异常消息、审计日志（``*.audit(...)`` 的 dict 值）、dict 键名、输出哨兵。
   这些属于内部日志/控制流，强行翻译会打断 ``in message`` 之类的判定。

B) **所有 key 在所有预设语种里都存在**：直接检查 ``i18n._MESSAGES``，
   **不经过** ``t()`` —— 因为 ``t()`` 在缺该语种文案时会**静默回落到
   ``DEFAULT_LANG``（zh）**，用 ``t()`` 断言会把缺翻译掩盖成通过。
   本文件另有一条用例把这个"静默回落"显式演示出来，证明必须直查 ``_MESSAGES``。
"""
import ast
import os
import re
import string
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

PKG = os.path.join(ROOT, "xlly_harness")
SERVER = os.path.join(PKG, "server")
CJK = re.compile("[\u4e00-\u9fff]")

#: 会被当作"给人看的文案"的 dict 键名
FACING_KEYS = {
    "error", "detail", "message", "msg", "text", "note", "reason", "hint",
    "title", "label", "notice", "why", "question", "prompt", "summary",
    "description", "answer", "reply", "content", "warning", "err",
}

#: 响应构造助手（第一个参数通常是给人看的文案 / 含文案的 dict）
RESPONSE_HELPERS = {
    "_ev", "ev", "_err", "err", "auth_err", "_auth_err", "_ok", "_fail",
    "_body", "_json", "respond", "_reply", "note",
}

fails = []


def check(name, ok, detail=""):
    print(("[ok] " if ok else "[!!] ") + name + (("  " + detail) if not ok else ""))
    if not ok:
        fails.append(name)


# ── A) AST 扫描 ──────────────────────────────────────────────
def _doc_ids(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            body = getattr(node, "body", None)
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                ids.add(id(body[0].value))
    return ids


def _parent_map(tree):
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    return parents


def _in_audit(node, parents):
    p = parents.get(id(node))
    while p is not None:
        if isinstance(p, ast.Call):
            f = p.func
            if (isinstance(f, ast.Attribute) and f.attr == "audit") or \
                    (isinstance(f, ast.Name) and f.id == "audit"):
                return True
        p = parents.get(id(p))
    return False


def _is_visible(parent, node, grand, parents):
    if isinstance(parent, ast.keyword):
        return parent.arg in FACING_KEYS
    if isinstance(parent, ast.Dict):
        for k, v in zip(parent.keys, parent.values):
            if v is node and isinstance(k, ast.Constant) \
                    and isinstance(k.value, str):
                return k.value in FACING_KEYS
        return False
    if isinstance(parent, ast.Return):
        return True
    if isinstance(parent, ast.Tuple):
        return _is_visible(grand, parent, parents.get(id(grand)), parents)
    if isinstance(parent, ast.Call):
        f = parent.func
        name = ""
        if isinstance(f, ast.Name):
            name = f.id
        elif isinstance(f, ast.Attribute):
            name = f.attr
        return name in RESPONSE_HELPERS
    # 拼接/分支：只要外层是可见位置就算可见
    if isinstance(parent, (ast.BinOp, ast.JoinedStr, ast.IfExp, ast.BoolOp)):
        if grand is None:
            return False
        return _is_visible(grand, parent, parents.get(id(grand)), parents)
    return False


def scan_file(path):
    with open(path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    docs = _doc_ids(tree)
    parents = _parent_map(tree)
    hits = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant)
                and isinstance(node.value, str)):
            continue
        if id(node) in docs or not CJK.search(node.value):
            continue
        if _in_audit(node, parents):
            continue
        par = parents.get(id(node))
        gp = parents.get(id(par)) if par is not None else None
        if _is_visible(par, node, gp, parents):
            hits.append((node.lineno, node.value.replace("\n", "\\n")[:100]))
    return sorted(hits)


def scan_dir(path=SERVER):
    out = {}
    for fn in sorted(os.listdir(path)):
        if not fn.endswith(".py"):
            continue
        hits = scan_file(os.path.join(path, fn))
        if hits:
            out[fn] = hits
    return out


# ── B) key / 语种完整性 ──────────────────────────────────────
def _fields(text):
    out = []
    for _lit, fname, spec, conv in string.Formatter().parse(text):
        if fname:
            # 名称 + 转换 + 格式说明都要一致：`{secs:.0f}` 与 `{secs}` 在
            # 切语种后会给用户看到两种不同渲染（甚至 ValueError），不能放过。
            out.append((fname, conv or "", spec or ""))
    return sorted(out)


def _catalog_gaps(M, langs):
    """直查 `_MESSAGES` 的缺文案清单（不经 `t()`，避免静默回落掩盖缺口）。"""
    gaps = []
    for key, item in M._MESSAGES.items():
        for lang in langs:
            if not item.get(lang):
                gaps.append("%s:%s" % (key, lang))
    return gaps


def _catalog_placeholder_mismatch(M, langs):
    """同一 key 各语种占位符集合必须完全一致。"""
    mismatch = []
    for key, item in M._MESSAGES.items():
        base = None
        for lang in langs:
            txt = item.get(lang)
            if not txt:
                continue
            cur = _fields(txt)
            if base is None:
                base = cur
            elif cur != base:
                mismatch.append(key)
                break
    return mismatch


def _guard_catalog():
    from xlly_harness import i18n as M
    langs = tuple(getattr(M, "LANGS", ("zh", "en")))
    # [R136.66] 必须先加载全部语种：懒加载语种不在 _MESSAGES 里时，
    # 覆盖断言会把「没加载」误判成「没缺」。
    M.load_all_languages()

    # B1：直查 _MESSAGES，不用 t()（t() 会静默回落，掩盖缺口）
    gaps = _catalog_gaps(M, langs)
    check("所有 key 在所有语种都有文案（直查 _MESSAGES）",
          not gaps, "缺 %d 项：%s" % (len(gaps), gaps[:8]))

    # B2：既有 missing_keys() 必须与直查一致（防止有人改坏这个探针）
    check("missing_keys() 与直查结果一致",
          sorted(M.missing_keys()) == sorted(gaps),
          "missing_keys=%r" % (M.missing_keys()[:8],))

    # B3：各语种占位符集合必须一致，否则切换语言会 KeyError/漏参
    mismatch = _catalog_placeholder_mismatch(M, langs)
    check("各语种占位符一致", not mismatch,
          "不一致 %d 条：%s" % (len(mismatch), mismatch[:8]))


def _guard_negative():
    """负向自测：注入「缺语种 / 占位符不一致」，上面两条判据必须抓得住。

    没有这一步，「判据通过」也可能只是判据本身瞎了。注入后立刻清理，
    用真实 `_MESSAGES` 上的同一套函数验证，不另写一份易漂移的判据。
    """
    from xlly_harness import i18n as M
    langs = tuple(getattr(M, "LANGS", ("zh", "en")))
    probe = "__i18n_guard_negative_probe__"

    # 1) 缺文案：只给 zh/en，其余语种全缺
    M._MESSAGES[probe] = {"zh": "探针 {x}", "en": "probe {x}"}
    try:
        gaps = _catalog_gaps(M, langs)
        got = [g for g in gaps if g.startswith(probe + ":")]
        want = len(langs) - 2
        check("负向注入：缺语种被直查判据抓出",
              len(got) == want, "抓到 %d 项（期望 %d）：%s"
              % (len(got), want, got[:4]))
    finally:
        M._MESSAGES.pop(probe, None)

    # 2) 占位符不一致：en 用了不同的占位符名
    M._MESSAGES[probe] = {lang: "探针 {x}" for lang in langs}
    M._MESSAGES[probe]["en"] = "probe {y}"
    try:
        bad = _catalog_placeholder_mismatch(M, langs)
        check("负向注入：占位符不一致被判据抓出",
              probe in bad, "mismatch=%r" % (bad[:8],))
    finally:
        M._MESSAGES.pop(probe, None)


def _guard_silent_fallback():
    """显式演示：缺某语种时 t() 静默回落到 zh —— 所以测试必须直查 _MESSAGES。"""
    from xlly_harness import i18n as M
    probe_key = "__i18n_guard_probe__"
    old_override = getattr(M, "_OVERRIDE", None)
    M._MESSAGES[probe_key] = {"zh": "只有中文"}
    try:
        M._OVERRIDE = "en"
        got = M.t(probe_key)
    finally:
        M._OVERRIDE = old_override
        M._MESSAGES.pop(probe_key, None)
    check("缺语种时 t() 确实静默回落（故不能拿 t() 做覆盖断言）",
          got == "只有中文", "got=%r" % (got,))


def main():
    print("=== A) 服务端用户可见文案不得写死中文 ===")
    found = scan_dir()
    if found:
        for fn, hits in found.items():
            for ln, txt in hits:
                print("  [!!] server/%s:%d  %s" % (fn, ln, txt))
    check("server/*.py 无用户可见硬编码中文", not found,
          "%d 个文件命中" % len(found))

    print("\n=== B) i18n key / 语种完整性 ===")
    _guard_catalog()
    _guard_negative()
    _guard_silent_fallback()

    if fails:
        print("\n失败 %d 项：%s" % (len(fails), fails))
        sys.exit(1)
    print("\n国际化防回归闸通过")


if __name__ == "__main__":
    main()
