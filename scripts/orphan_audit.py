# -*- coding: utf-8 -*-
"""孤儿公开符号审计：找出「产品代码零引用」的公开函数/类。

为什么要有这个脚本
------------------
本会话是**一个一个**撞见这类东西的：
  · `ask_tools.cancel_wait()`  —— 文档写着"用户点停止时让工具尽快返回"，产品零调用（§28）
  · `cli/commands.py:handle`    —— 自己写着"全项目无人调用"（§21.5）
  · `server/turns.interrupt_all()` / `web/server._stream_to_web`（§20、§23）
它们共同的特征：**有实现、有文档、有测试，就是没有产品调用者**。
靠手气捞太慢，所以这里一次列全，并用 `tests/static_scan_guard_test.py` 钉住**不许增长**。

判据（AST 取定义，标识符集合取引用，避免文本 grep 的注释/字符串误报）
------------------------------------------------------------------------
对 `xlly_harness/**` 里每个顶层公开 def/class（不以 `_` 开头）：

  D1 死码候选    ：除定义处外，**任何地方**都没有出现该名字
  D2 未接线候选  ：只有 tests/demos/scripts 出现，**自己模块内也没用**
  D3 仅内部使用  ：只在**自己模块**里被用（公开名却只内部用 → 可考虑私有化）
  PROD           ：产品代码里被引用（真正在用）

已知误差（脚本内 `KNOWN_FALSE_POSITIVE` 之外的，看 `HOW_TO_READ`）
  · 通过**默认参数**在模块内部构造的类（如 `EvidenceEvaluator` 由
    `evidence.py` 的函数用 `evaluator or EvidenceEvaluator()` 造）—— 名字不会再出现在别处，
    但代码是活的。**所以 D1/D2 是"待人工核对的清单"，不是"可直接删的清单"。**
  · 以字符串形式被引用（`importlib` / `-m 模块`）的入口。
  · [2026-11-10 B] 字符串常量只有**整串**是标识符（`configure`）或点分路径
    （`pkg.mod.func`）时才算引用；散文里的普通单词不算。i18n 数据与基线清单
    自身是**数据**，其字符串一律不参与"谁引用了谁"的统计。
  · [2026-10-16 已修] 原先把 `scripts/**` 一律当"非产品"→ 造假阳性：
    `transport.fetch_tasks/post_result` 被判"未接线"，其实随包脚本
    `scripts/xlly_lang_poll.py:65/76` 一直在用（文档也教用户跑它开 pull 模式）。
    现在 `scripts/**`（除 `scripts/tmp-*/` 草稿）**算产品**。
  · [2026-10-16 记录·**漏报**] 本审计按**名字**匹配，不做限定名分析：像
    `register` / `reset` / `update` / `run` 这种通用名会被**别的模块的同名函数**撞上
    → 真孤儿反而查不出来（例：`agents/expert_registry.register` 全仓可能无人调，
    但它与 `modes/orchestrator.register`、`arch/base.register` 同名，于是不算孤儿）。
    要抓这一类得做 `模块.属性` 限定名分析。**所以本清单是"下限"而非"全集"**：
    清单里的都能逐条核对，但"清单为空"不等于"没有孤儿"。

用法
----
    python scripts/orphan_audit.py            # 人看的分组报告
    python scripts/orphan_audit.py --json     # 机器读（守卫用例用这个）
"""
import ast
import io
import json
import os
import re
import sys

HOW_TO_READ = ("D1/D2 是候选清单：命中不等于该删 —— 有些是活代码（默认参数构造、"
               "字符串引用）。先读它的 docstring，再决定是接线、私有化、还是归档。")

DEFAULT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: 「整串就是标识符」与「整串就是点分路径」——字符串证据只认这两种形态。
#: [2026-11-10 B] 原来对每个字符串常量跑 `findall`，于是 i18n 英文句子里的
#: `configure` 这种普通单词也被当成"产品引用"，把真正没人接线的符号洗白了。
_STR_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_STR_DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+\Z")

#: 这些文件本身是**数据/清单**，它们的字符串不构成引用证据。
#: · i18n.py / i18n_data/**：翻译正文，普通单词密集；
#: · platform_concentration_test.py：平台探针的基线清单（`'system_name'` 就在这里，
#:   曾把 `system_name` 从 D1 洗成 D2）；
#: · static_scan_guard_test.py：守卫自己的基线/自检清单。
_NO_STRING_EVIDENCE_FILES = frozenset({
    "xlly_harness/i18n.py",
    "xlly_harness/core/error_hints.py",
    "tests/platform_concentration_test.py",
    "tests/static_scan_guard_test.py",
})
_NO_STRING_EVIDENCE_PREFIXES = ("xlly_harness/i18n_data/",)

#: 只有这些调用里的字符串才可能是「按名字引用」：getattr/setattr 一类，
#: 以及 importlib。字符串出现在别处（列表元素、dict 键、下标键、比较）一律不算。
_REF_CALLS = frozenset({"getattr", "setattr", "hasattr", "delattr",
                        "__import__", "import_module"})
#: 工具/注册表 schema 里，**值**位于这些键下才当作符号名（`{"name": "read_file"}`）。
_SCHEMA_NAME_KEYS = frozenset({"name", "func", "function", "handler", "tool",
                               "tool_name", "module", "callable", "target",
                               "entry", "impl", "implementation"})


def _string_is_reference(node, parent, grandparent):
    """这个字符串常量是不是「按名字引用一个符号」的语境？

    [2026-11-10 前置修·同名碰撞] `compare` / `score` 这类通用词会同时出现在
    无关位置：`cli/rich.py` 的组件名列表、`tools/secops.py` 的 schema 键、
    `self_eval_gate_scorer.py` 的 `__all__`。它们都不是对评分器函数的引用。
    所以字符串证据必须是**引用型语境**，不能只看"整串是标识符"：
      · `getattr(x, "name")` / `setattr` / `__import__` / `import_module` 的实参；
      · schema 字典里 `name` / `func` / `handler` … 这些键的**值**。
    其余（dict 键、下标键、列表元素、`__all__`、比较、赋值、散文）一律不算。
    """
    if parent is None:
        return False
    if isinstance(parent, ast.Dict):
        if any(k is node for k in parent.keys):
            return False
        try:
            idx = next(i for i, v in enumerate(parent.values) if v is node)
        except StopIteration:
            return False
        key = parent.keys[idx] if idx < len(parent.keys) else None
        return (isinstance(key, ast.Constant) and isinstance(key.value, str)
                and key.value in _SCHEMA_NAME_KEYS)
    if isinstance(parent, ast.Subscript):
        # `x["name"]` / `r["complexity"]` 是字段访问，不是符号引用
        if parent.slice is node:
            return False
    if isinstance(parent, (ast.Tuple, ast.List)) and isinstance(grandparent, ast.Subscript):
        if grandparent.slice is parent:          # `Literal["name"]` 一类
            return False
    if isinstance(parent, (ast.List, ast.Tuple, ast.Set)):
        if isinstance(grandparent, ast.Assign):
            for tgt in grandparent.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "__all__":
                    return False
        if isinstance(grandparent, ast.AugAssign):
            if isinstance(grandparent.target, ast.Name) \
                    and grandparent.target.id == "__all__":
                return False
    if isinstance(parent, ast.Call) and node in parent.args:
        f = parent.func
        if isinstance(f, ast.Name):
            fname = f.id
        elif isinstance(f, ast.Attribute):
            fname = f.attr
        else:
            fname = ""
        return fname in _REF_CALLS
    return False


def _string_evidence_ok(rel):
    """这个文件里的字符串常量能不能当"引用证据"？数据/清单文件一律不能。"""
    if rel in _NO_STRING_EVIDENCE_FILES:
        return False
    return not rel.startswith(_NO_STRING_EVIDENCE_PREFIXES)


def _iter_py(base, skip=("__pycache__", "_attic", ".git", "node_modules")):
    # [2026-10-17 fix] 必须排序：同名函数在多个模块里定义时，defs 只收第一个；
    # 不排序时"谁是第一个"由文件系统枚举顺序决定，同一份代码在源码盘/发行包里
    # 会报出不同孤儿数（实测差 3）。排序后两处结果一致（confirmed=81/待办=71）。
    for dp, dn, fn in os.walk(base):
        dn[:] = sorted(d for d in dn if d not in skip)
        for f in sorted(fn):
            if f.endswith(".py"):
                yield os.path.join(dp, f)


def _strip_comments(text):
    """去掉注释、保留代码与字符串（归属搜索用它，避免把注释里的名字当引用）。

    [2026-10-16 加] 起因：我在闸门测试的注释里举了个例子，审计就把那个函数
    从"死码"改判成"被引用" —— 注释不该算证据。用 tokenize 精确剔除 COMMENT。
    tokenize 失败（语法太旧/异常）就退回原文，宁可保守也不丢证据。
    """
    import tokenize
    try:
        out = []
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                continue
            if tok.type in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                            tokenize.DEDENT, tokenize.ENCODING):
                continue
            out.append(tok.string)
        return " ".join(out)
    except Exception:                                           # noqa: BLE001
        return text


def _ids2(text, tree=None, allow_strings=True):
    """文件里出现过的标识符集合（够用且快），外加直接名字与引用型字符串。

    [2026-10-16 修·保真度] 原来是**纯文本**正则取标识符 —— 于是**注释里的名字**也算引用。
    本轮就自食其果：我在闸门测试的注释里举了个例子（`remove_skill -> delete_skill`），
    结果审计把 `remove_skill` 从"死码"改判成"被测试引用"，D2 凭空多一个。
    现在改为**基于 AST**：`ast.Name` / `ast.Attribute` 才算"代码里用到"；
    字符串常量仍计入（工具 schema / 按名字派发都靠它）。
    注释天然不在 AST 里 —— 这正是我们要的。

    [2026-11-08 优化·M25] 增加可选 `tree`：调用方已经 `ast.parse` 过时直接复用。
    原来同一份源码会被 parse 两次（调用方一次、这里一次），1435 个文件 ×2 次
    `ast.parse` 实测 8.3s，是 18.6s 里最大的一块。语义不变。

    [2026-11-08 优化·M25 第二段] 遍历由 `ast.walk` 改为自建栈 + `__class__ is`：
    1436 个文件实测 1.30s → 1.01s。`ast.walk` 每层要过 deque 与生成器、
    每个节点都调 `iter_child_nodes`；这里只保留同样四类判定，顺序对集合无影响。

    [2026-11-10 B·保真度] 字符串常量不再"抓出里面所有词"，只认两种整串形态：
      · 标识符：`"configure"`、`"orphan_fn"`（工具 schema / `getattr(x, "n")`）；
      · 点分路径：`"pkg.mod.func"`（`importlib` / 按限定名派发）——只取**最后一段**，
        因为整串指向的是那个符号，前面的包名不该给同名普通函数作证。
    散文（`"please configure the file"`）不算证据。`allow_strings=False` 用于
    i18n 数据与基线清单：它们是**数据**，字符串天然会重名，不能参与引用统计。

    [2026-11-10 前置修·同名碰撞] 一次遍历同时产出三样东西，供下面的归属引擎共用：
      · `ids`      —— 旧口径的「名字出现过」（AST 名字 + 引用型字符串 + 别名原名）；
      · `direct`   —— **只含 `ast.Name`**。`from .x import y as y` 里的 `y` 是
        `ast.alias`、不是 `ast.Name`，所以「`y` 在 direct 里」恰好等价于
        「import 之后真的用了它」。纯再导出因此不会给原符号作 prod 证。
      · `strings`  —— 只含**引用型语境**里的字符串（`getattr` 实参 / schema 值 /
        点分路径），用于保留动态派发这类活引用。
    `_string_is_reference` 还要用到父/祖父节点，所以栈里带三层。
    """
    if tree is None:
        try:
            tree = ast.parse(text)
        except SyntaxError:
            if allow_strings:
                words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text))
                return words, set(words), set()
            # 数据/清单文件解析失败：宁可返回空集，也不让字符串混进引用证据。
            # 解析失败本身由调用方记账判红，不会静默。
            return set(), set(), set()
    out, direct, strings = set(), set(), set()
    add = out.add
    aliases = []
    stack = [(tree, None, None)]
    pop = stack.pop
    iter_child = ast.iter_child_nodes
    Name, Attribute, Constant, ImportFrom = (ast.Name, ast.Attribute,
                                             ast.Constant, ast.ImportFrom)
    while stack:
        node, parent, grandparent = pop()
        t = node.__class__
        if t is Name:
            add(node.id)
            direct.add(node.id)
        elif t is Attribute:
            add(node.attr)
        elif t is Constant:
            v = node.value
            if allow_strings and v.__class__ is str:
                # `ids` 保持 B 轮已验收的口径：整串是标识符/点分路径就算出现过。
                # 唯一名沿用它（不放大读数）；`strings` 才是**引用型语境**子集，
                # 只给「同名归属」与「纯再导出」用 —— 否则 `cli/rich.py` 的组件名
                # 列表、`tools/secops.py` 的 dict 键会把 `compare` 洗成产品在用。
                if _STR_IDENT.match(v):
                    add(v)
                    if _string_is_reference(node, parent, grandparent):
                        strings.add(v)
                elif _STR_DOTTED.match(v):
                    tail = v.rsplit(".", 1)[-1]
                    add(tail)
                    if _string_is_reference(node, parent, grandparent):
                        strings.add(tail)
        elif t is ImportFrom:
            # [2026-11-06 修·保真度] 别名导入（`from m import foo as _foo`）只在
            # 代码里出现 `_foo`，原名 `foo` 不会进 ast.Name —— 于是被正常调用的
            # 函数会被误判成「没人用」（`lite_only` 就这样落进 D2）。这里在**别名
            # 确实被用到**时把原名记成引用；import 了却没用仍不算引用。
            for a in node.names:
                if a.asname:
                    aliases.append((a.asname, a.name.split(".")[0]))
        for child in iter_child(node):
            stack.append((child, node, parent))
    out |= {orig for alias, orig in aliases if alias in out}
    return out, direct, strings


def _ids(text, tree=None, allow_strings=True):
    """兼容入口：只要「名字出现过」那一份集合（守卫与旧调用方都在用）。"""
    return _ids2(text, tree, allow_strings)[0]


#: [2026-10-16 修·自引用污染] 审计自己的**元数据文件**不能当"引用源"：
#: `scripts/orphan_triaged.py` 把已核实良性的孤儿名字当**字符串**列出来，
#: 而 `_ids()` 会把字符串常量也算成引用 → 那 10 个名字被"自己的清单"证明成
#: "有人在用"，D1 当场从 76 虚降到 65（第 15 轮在测试注释上踩过同一个坑）。
#: 判据本身没错，是**数据文件不该参与"谁引用了谁"的统计**。
_META_FILES = frozenset({"scripts/orphan_triaged.py", "scripts/audit_baselines.py"})


def _is_product_ref(rel):
    """这个文件里的引用算不算"产品在用"？

    `xlly_harness/**` 当然是。**`scripts/**` 也是** —— 它是**随包发布的入口**：
    文档 `docs/design/agents-lang/agents_lang_design.md` 就是教用户跑 `scripts/xlly_lang_poll.py`
    来开 pull 模式，CLI 也有对应命令。把脚本一律当"非产品"会造假阳性 ——
    本会话就踩过：`transport.fetch_tasks/post_result` 被判成"未接线"，
    其实轮询器一直在用它们（`scripts/xlly_lang_poll.py:65/76`）。
    例外：`scripts/tmp-*/` 是一次性草稿，不算。
    `tests/`、`demos/`、`ops/` 仍按非产品计（ops 是维护工具，不是交付入口）。
    """
    if rel.startswith("xlly_harness/"):
        return True
    if rel.startswith("scripts/") and "/tmp-" not in rel:
        return True
    return False


def _collect(root=DEFAULT_ROOT):
    """把「文本 / AST / 引用集合 / 公开定义」一次收齐。

    [2026-11-10 前置修] 两套桶（`scan` 的 D1/D2/D3/prod 与 `qualified_orphans`
    的 confirmed）从此共用同一份采集结果，避免"同一个符号在两套口径里读不同的树"。
    """
    pkg = os.path.join(root, "xlly_harness")
    scan_dirs = [pkg] + [os.path.join(root, d)
                         for d in ("tests", "demos", "scripts", "ops")]
    text = {}
    for base in scan_dirs:
        if not os.path.isdir(base):
            continue
        for p in _iter_py(base):
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if rel in _META_FILES:
                continue
            text[rel] = io.open(p, encoding="utf-8-sig", errors="replace").read()
    # [2026-11-08 优化·M25] 产品文件在这里**只 parse 一次**：同一棵树既用于
    # `_ids()`（引用集合），又用于下面收 top-level defs。原来两处各解析一遍。
    ids, direct, strings, trees, skipped = {}, {}, {}, {}, []
    for rel, t in text.items():
        allow = _string_evidence_ok(rel)
        tree = None
        try:
            tree = ast.parse(t)
        except SyntaxError as exc:
            # 解析不了就**记账**，不许静默跳过（非产品文件也要记：
            # 以前 `scan` 只解析产品文件，测试里的语法错会静默降级成文本正则）。
            skipped.append({"file": rel, "why": str(exc)[:80]})
        if tree is not None:
            trees[rel] = tree
        i, d, s = _ids2(t, tree, allow_strings=allow)
        ids[rel], direct[rel], strings[rel] = i, d, s

    defs, decos, nodes = {}, {}, {}
    #: [2026-11-10 前置修·同名判定的范围] 同名判定要**看全仓产品代码的定义**
    #: （`xlly_harness/**` + `scripts/**`），不能只看包内。反例：
    #: `compare` 在包内唯一，但 `scripts/gen_render_golden.py` 也定义了
    #: `def compare` 并在本文件里调用它 —— 只看包内会判成"唯一名"，于是那句
    #: 无关的本地调用被当成产品的弱证据，把评分器的 `compare` 洗成 prod。
    #: **不含 tests/demos**：测试里的同名替身（fake/stub）不构成产品代码的歧义，
    #: 把它们算进来会让"只被注册表字符串引用"的类（如 `DebateArch`）掉进 D1。
    def_names = {}
    for _rel, _tree in trees.items():
        if not _is_product_ref(_rel):
            continue
        for _node in _tree.body:
            if isinstance(_node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                def_names[_node.name] = def_names.get(_node.name, 0) + 1
    for rel, tree in trees.items():
        if not rel.startswith("xlly_harness/"):
            continue
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                     ast.ClassDef)):
                continue
            if node.name.startswith("_"):
                continue
            # [2026-11-10 前置修] 键从「名字」改成 `文件::符号`：同名函数不再被
            # `setdefault` 丢掉一个（`agents/proactive.score` 曾把
            # `core/self_eval_gate_scorer.score` 整个遮住，四个桶都看不见它）。
            key = rel + "::" + node.name
            if key in defs:
                continue
            defs[key] = (rel, node.lineno)
            nodes[key] = node
            dlist = []
            for d in getattr(node, "decorator_list", []) or []:
                f = d.func if isinstance(d, ast.Call) else d
                if isinstance(f, ast.Name):
                    dlist.append(f.id)
                elif isinstance(f, ast.Attribute):
                    dlist.append(f.attr)
            if dlist:
                decos[key] = dlist
    return {"text": text, "trees": trees, "ids": ids, "direct": direct,
            "strings": strings, "defs": defs, "nodes": nodes, "decos": decos,
            "def_names": def_names, "parse_failed": skipped}


def _attribution(ctx):
    """给每个 `文件::符号` 判「产品引用 / 测试引用 / 模块内自用」。

    [2026-11-10 前置修·结构性假阴性]
    旧实现以**名字**为键、用 `setdefault` 去重：仓库里有两个 `score` 时，先
    枚举到的那个占住键，另一个连"参评"的机会都没有。现在键是 `file::symbol`，
    每个定义独立判定。

    判定分两档，故意不合并：
      · `weak_*`：名字在文件里出现过（旧口径）。**唯一名**沿用它 —— 唯一名不存在
        "指的是哪一个"的歧义，换成限定名归属不会更准，只会把全仓读数一次性打翻。
      · `strong_*`：必须能**归属**到本模块（`from M import N` 后用了 N，或
        `import M as A` 后写了 `A.N`）。**同名（≥2 个模块定义同名公开符号）**
        与 `qualified_orphans` 都用这一档 —— 这正是 `compare` / `score` 归位的依据。

    纯再导出（`from .x import y as y` 之后本模块再没用到 `y`）为什么不算 prod：
    归属只认 `direct`（`ast.Name`）。import 语句里的 `y` 是 `ast.alias`，不进
    `direct`；`__all__` / docstring / dict 键 / 下标键里的 `y` 也不再是引用型
    字符串（见 `_string_is_reference`）。三者任一被算进来，`compare` 就会被
    `self_eval_gate.py:874` 那行再导出洗成"产品在用"。

    [2026-11-10 修·绑定层同名] strong 档原来还有第二个"以名字为键"的坑：候选文件的
    导入用 `_bindings()` 的 **dict** 归集，同一文件里同名被 import 两次时后写覆盖先写，
    前一次绑定连它的调用点一起消失（`server/routes_webui.py:93` 的 `compile_nlp`
    被 `:123` 遮掉，而它在 `:99` 明明被调用）。现在：
      · 归集一律走 `_bindings_all()` 的**有序列表**（见那里的 docstring）；
      · 每次绑定只对「本行 → 下一次同名绑定行之前」负责（`_bound_used`）；
      · dict 只留作查表（再导出边、`A.N` 别名解析）。
    另一类假阴性是**动态导入**：`X = __import__(f"pkg.{name}", fromlist=[…])`
    之后写 `X.N`。按静态 import 永远对不上，现在用 `_dyn_of()` 把「变量 → 模块前缀」
    取出来，再看这个前缀能不能覆盖定义点 `want`、且文件里真有 `X.名字`。
    残余误差（已知、未修）：纯按行号分段不区分函数作用域 —— 某函数内的同名重导入
    之后，另一个**本来用模块级导入**的同名调用会被算到它头上。方向是"多算有人用"，
    不会把活符号报成死码。
    """
    ids, direct, strings = ctx["ids"], ctx["direct"], ctx["strings"]
    defs = ctx["defs"]
    by_name = {}
    for rel in ids:
        for nm in ids[rel]:
            by_name.setdefault(nm, []).append(rel)
    # 「同名」= 这个**名字**在至少两个位置被定义过（含 scripts/**）。
    # 只有全局唯一的名字才允许沿用弱证据（裸出现即指它）；一旦别处也有同名定义，
    # 裸出现就无法归属，必须走 strong（见 `_attribution` docstring）。
    # 注意必须是 `> 1`：`name in def_names` 会把「自己这一处定义」也算成同名，
    # 等于把全部符号都改成强归属 —— 实测会让 prod 从 2385 塌到 1978。
    def_names = ctx["def_names"]
    #: 定义点：`模块.名字` —— 解析再导出链时的终点。
    def_map = {_dotted(_rel) + "." + _key.rsplit("::", 1)[1]
               for _key, (_rel, _ln) in defs.items()}
    #: 再导出边：`模块.名字 -> 真实来源`。来源取自该模块的 `from X import 名字`。
    #: [2026-11-10 前置修·包级门面] 产品代码普遍 `from ..arch import run_arch`，
    #: 而 `run_arch` 定义在 `arch/base.py`；只认定义模块会把这类引用全部漏掉，
    #: 同名判定收紧后它们就成批掉进 D1/D2 —— 那是扫描器的假阴性，不是死码。
    reexport = {}
    for _rel, _tree in ctx["trees"].items():
        if _tree is None:
            continue
        _alias, _imported = _bindings(_tree, _dotted(_rel),
                                      _rel.endswith("/__init__.py"))
        _mod = _dotted(_rel)
        for _bound, _target in _imported.items():
            reexport[_mod + "." + _bound] = _target

    def _resolve(dotted):
        """沿再导出链把 `模块.名字` 解析到**定义点**（最多跟 10 跳，防环）。"""
        cur = dotted
        seen = set()
        for _ in range(10):
            if cur in def_map or cur not in reexport or cur in seen:
                break
            seen.add(cur)
            cur = reexport[cur]
        return cur

    binds, imported_rev, dotted_cache, evidence_cache = {}, {}, {}, {}
    binds_all_cache, use_lines_cache, dyn_cache = {}, {}, {}

    def _evidence_of(rel):
        """这个文件能作为「名字出现过」的证据集合（扣掉纯再导出）。

        [2026-11-10 前置修·纯再导出] `from .x import y as y` 之后本模块再没用到
        `y`（`direct` 里没有、引用型字符串里也没有），这条 import 只是把 `y`
        原样再导出。旧口径下 `__all__ = ["y"]` 会让 `y` 出现在 `ids` 里，于是
        判定"有人用"——`core/self_eval_gate.py:874` 的 `compare as compare`
        就这样把评分器的 `compare` 洗成 prod。这里把"只再导出、没真用"的名字
        从证据里扣掉；真用到（`direct`）或动态用到（`strings`）的不扣。
        """
        if rel not in evidence_cache:
            tree = ctx["trees"].get(rel)
            if tree is None:
                evidence_cache[rel] = ids.get(rel, set())
            else:
                _alias, imported = _bindings(tree, _dotted(rel),
                                             rel.endswith("/__init__.py"))
                reexport_only = (set(imported)
                                 - direct.get(rel, set())
                                 - strings.get(rel, set()))
                evidence_cache[rel] = ids.get(rel, set()) - reexport_only
        return evidence_cache[rel]

    def _binds_of(rel):
        if rel not in binds:
            tree = ctx["trees"].get(rel)
            binds[rel] = (_bindings(tree, _dotted(rel),
                                    rel.endswith("/__init__.py"))
                          if tree is not None else ({}, {}))
        return binds[rel]

    def _imported_rev_of(rel):
        """`定义点 -> [(绑定名, 绑定行), …]`。

        [2026-11-10 修·绑定层同名] 原来这里是**dict 归集**（`rev[target].append(bound)`）
        且来源是 `_bindings()` 的 dict，同名两次绑定已经只剩最后一次。现在改成
        **列表归集**、来源 `_bindings_all()`：同一个定义点在同一个文件里可以有多次
        绑定，每次绑定各自带行号，由 `_bound_used` 按行窗口判它有没有被用到。
        """
        rev = imported_rev.get(rel)
        if rev is None:
            rev = {}
            for bound, target, line, kind in _binds_all_of(rel):
                if kind != "from":
                    continue
                rev.setdefault(_resolve(target), []).append((bound, line))
            imported_rev[rel] = rev
        return rev

    def _binds_all_of(rel):
        if rel not in binds_all_cache:
            tree = ctx["trees"].get(rel)
            binds_all_cache[rel] = (
                _bindings_all(tree, _dotted(rel), rel.endswith("/__init__.py"))
                if tree is not None else [])
        return binds_all_cache[rel]

    def _use_lines_of(rel):
        """这个文件里每个名字被**读取**的行号（`ast.Name` + `Load`）。

        只认 `Load`：`ast.Name` 带 `Store`/`Del` 的是重新赋值 / `del`，不是"用了它"。
        """
        if rel not in use_lines_cache:
            tree = ctx["trees"].get(rel)
            out = {}
            if tree is not None:
                for node in ast.walk(tree):
                    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                        out.setdefault(node.id, []).append(node.lineno)
            use_lines_cache[rel] = out
        return use_lines_cache[rel]

    def _bound_used(rel, bound, line):
        """这次绑定在「本行 → 下一次同名绑定行之前」的区间里被用过吗？

        [2026-11-10 修·绑定层同名] 判据是**区间**不是"名字在文件里出现过"：
        旧写法 `bound in direct[rel]` 只看"这个文件里有没有这个名字的 `ast.Name`"，
        于是 `:93` 的 `compile_nlp` 靠 `:123` 之后那次调用也能"证明"自己被用过 ——
        反过来，dict 归集又把 `:93` 这条绑定整个丢了。改成行窗口后，`:93 → :123`
        这一段归 `:93`，`:123` 之后归 `:123`，两次绑定各认各的调用点。
        """
        ends = [ln for b, _t, ln, _k in _binds_all_of(rel)
                if b == bound and ln > line]
        end = min(ends) if ends else None
        for ln in _use_lines_of(rel).get(bound, ()):
            if ln >= line and (end is None or ln < end):
                return True
        return False

    def _dyn_of(rel):
        """`X = __import__(…)` / `X = importlib.import_module(…)` 的「变量 → 模块前缀」。

        [2026-11-10 修·动态导入] `capabilities/__init__.py:21` 写
        `mod = __import__(f"xlly_harness.capabilities.{name}", fromlist=["health"])`，
        `:22` 再 `mod.health()`；那里的 `name` 由 `:12` 的元组决定是 tasks/pdf/vision。
        静态 import 表里没有 `health`，三个 `health` 因此判成零引用。这里按前缀归属：
        `want`（定义点 `模块.名字`）以该前缀开头，且本文件真有 `X.名字` 这种属性访问。
        """
        if rel not in dyn_cache:
            out = {}
            tree = ctx["trees"].get(rel)
            if tree is not None:
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Assign) \
                            or not isinstance(node.value, ast.Call):
                        continue
                    pfx = _dyn_prefix(node.value)
                    if not pfx:
                        continue
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            out[tgt.id] = pfx
            dyn_cache[rel] = out
        return dyn_cache[rel]

    def _dotted_of(rel):
        if rel not in dotted_cache:
            tree = ctx["trees"].get(rel)
            dotted_cache[rel] = (set(_dotted_re.findall(
                _strip_comments(ctx["text"][rel]))) if tree is not None else set())
        return dotted_cache[rel]

    flags = {}
    for key in sorted(defs):
        drel, _line = defs[key]
        name = key.rsplit("::", 1)[1]
        mod = _dotted(drel)
        want = mod + "." + name
        # 自用沿用旧口径（`ids`：名字/属性/整串字符串），本轮**不动**它的语义：
        # `__all__` 算不算自用是第三个问题，实测会把 D2 从 120 抬到 290，
        # 不在"同名遮蔽 + 纯再导出"两处缺陷范围内。已在报告里单独列出待裁定。
        self_used = name in ids.get(drel, ())
        same_name = def_names.get(name, 0) > 1
        weak_prod = weak_test = False
        strong_prod = strong_test = False
        for rel in by_name.get(name, ()):
            if rel == drel:
                continue
            if name in _evidence_of(rel):
                if _is_product_ref(rel):
                    weak_prod = True
                else:
                    weak_test = True
            # 限定名归属：每个候选文件都要看，不能因为 weak 命中就跳过 ——
            # 同名时 weak 正是那把分不清对象的尺。
            strong = False
            for bound, bline in _imported_rev_of(rel).get(want, ()):
                if _bound_used(rel, bound, bline):
                    strong = True
                    break
            if not strong:
                # 动态导入：`X = __import__(f"pkg.{name}")` 之后 `X.N`。
                for var, pfx in _dyn_of(rel).items():
                    if want.startswith(pfx) and (var, name) in _dotted_of(rel):
                        strong = True
                        break
            if not strong and any(a in ids[rel] for a in _binds_of(rel)[0]):
                pairs = _dotted_of(rel)
                for alias, amod in _binds_of(rel)[0].items():
                    if (alias, name) not in pairs:
                        continue
                    # `amod` 可能是包（`from . import arch`）也可能是定义模块
                    # （`import pkg.mod as m`）；统一解析到定义点再比。
                    if _resolve((amod + "." + name) if amod else name) == want:
                        strong = True
                        break
            if not strong and name in strings.get(rel, ()):
                # 动态派发（getattr / importlib / schema 值）。字符串分不清同名，
                # 这里按名字计：宁可多算"有人用"，也不把活符号报成死码。
                strong = True
            if strong:
                if _is_product_ref(rel):
                    strong_prod = True
                else:
                    strong_test = True
        flags[key] = {"same_name": same_name, "self": self_used,
                      "weak_prod": weak_prod, "weak_test": weak_test,
                      "strong_prod": strong_prod, "strong_test": strong_test}
    return flags


def _analyze(root=DEFAULT_ROOT):
    """一次收集 + 一次归属判定。两个入口（`scan` / `qualified_orphans`）
    本来就共用这两步，合并跑只是**不重复做同一件事**，不改变任何判据。"""
    ctx = _collect(root)
    flags = _attribution(ctx)
    return ctx, flags


def _scan_from(ctx, flags):
    D1, D2, D3, prod = [], [], [], []
    for key, (drel, dline) in sorted(ctx["defs"].items()):
        name = key.rsplit("::", 1)[1]
        f = flags[key]
        # 唯一名用旧口径（不放大读数），同名用限定名归属（否则分不清是哪一个）。
        refs_prod = f["strong_prod"] if f["same_name"] else f["weak_prod"]
        refs_test = f["strong_test"] if f["same_name"] else f["weak_test"]
        item = {"name": name, "file": drel, "line": dline, "key": key}
        if refs_prod:
            prod.append(item)                        # 产品（含随包脚本）里真在用
        elif refs_test and not f["self"]:
            D2.append(item)                          # 只有测试/草稿调 + 本模块也没用 → 未接线候选
        elif f["self"]:
            D3.append(item)                          # 只在本模块内用（公开名却只内部用）
        else:
            D1.append(item)                          # 谁都不引用 → 死码候选
    return {"D1": D1, "D2": D2, "D3": D3, "prod": prod,
            "parse_failed": ctx["parse_failed"],
            "total": len(ctx["defs"]), "how_to_read": HOW_TO_READ}


def scan(root=DEFAULT_ROOT):
    return _scan_from(*_analyze(root))


# ── 限定名分析：把"通用名撞车"造成的漏报补上 ─────────────────────
# 背景（§32.2 记录的那条局限）：上面按**名字**匹配，`register` / `reset` / `run`
# 这类通用名会被别的模块的同名函数"顶"成"有人用"，于是真孤儿查不出来。
# 这里做一层**归属判定**：只有满足下面任一条，才算"真的有人在用这个模块里的这个函数"：
#   ① 某文件把 N 从本模块 import 进来（`from M import N [as X]`）并使用了 X/N；
#   ② 某文件把一个别名（`import M as A` / `from pkg import M [as A]`）解析到本模块，
#      并写了 `A.N`；
#   ③ 本模块自己用了它（内部调用，不算孤儿，单列）。
# 其余一律算**确认孤儿**：名字在全仓出现过，但没有任何一处能归属到它。
def _dotted(rel):
    """文件相对路径 → 点号模块路径。

    [2026-10-16 修·保真度] `__init__.py` 必须映射到**包本身**：
    原来 `memory/user_model/__init__.py` 会变成 `...user_model.__init__`，
    而 `from ..memory import user_model as _um` 绑的是 `...user_model` ——
    两边对不上，于是**所有在 `__init__.py` 里定义的符号都被误判成孤儿**
    （实测 `user_model.note_tool` 明明被 `agent/loop.py:1462` 调着，却进了孤儿清单）。
    """
    if rel.endswith("/__init__.py"):
        return rel[:-len("/__init__.py")].replace("/", ".")
    return rel[:-3].replace("/", ".") if rel.endswith(".py") else rel


def _pkg_of(dotted):
    return dotted.rsplit(".", 1)[0] if "." in dotted else ""


def _stmt_nodes(tree):
    """只走「语句容器」，不碰表达式子树 —— import 语句只可能出现在语句体里。

    [2026-11-08 优化·M25] `_bindings` 原来用 `ast.walk` 扫 410 万节点，只为找
    Import/ImportFrom（实测 ~1.3s）；语句节点只有几十万。

    **遍历顺序必须与 `ast.walk` 一致（广度优先、同层按父序）**：同一文件里同名别名
    可能在深浅不同的位置各绑一次（实测 `server/routes_status.py` 的 `_tc` 在第 111 行
    与第 272 行各 import 一次），dict 后写覆盖先写 —— 改成源码序会改变归属判定，
    进而改变孤儿清单。表达式子树里不可能藏 import（语句不能出现在表达式中），
    只过滤掉它们不改变 import 的相对顺序与深度。
    """
    queue = [tree]
    i = 0
    while i < len(queue):                 # 列表 + 游标 = 广度优先，比 deque 少一层调用
        node = queue[i]
        i += 1
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
            continue
        queue.extend(c for c in ast.iter_child_nodes(node)
                     if isinstance(c, (ast.stmt, ast.ExceptHandler, ast.match_case)))


def _bindings_all(tree, self_dotted, is_pkg=False):
    """返回**有序列表** `[(bound, target, line, kind), …]`，按 import 语句出现顺序。

    [2026-11-10 修·绑定层同名]
    根因不是"漏了一个分支"，是**用 dict 做归集**：同一文件里同名被 import 两次时，
    后写覆盖先写，前面那个真实绑定连同它的调用点一起消失 ——
    `server/routes_webui.py:93` 的 `from ..events.nlp import compile_nlp` 被
    `:123` 的 `from ..workflow.nlp import compile_nlp` 遮掉，`compile_nlp` 明明在
    `:99` 被调用，却判成零引用。这与「以名字为键的度量遇重名必丢一个」是同一句话，
    只是发生在**绑定表**这一层。

    规矩（写死，别再退回去）：
      · **归集用列表**，并按行号分段：某次绑定只对
        「本行 → 下一次同名绑定行之前」这段区间内的使用负责（`_bound_used`）；
      · **dict 只能查、不能归集**：`_bindings()` 保留给"这个文件把名字绑到了谁"
        这类查表用途（再导出边），它按运行时语义保留最后一次绑定。
    """
    out = []
    for node in _stmt_nodes(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    out.append((a.asname, a.name, node.lineno, "import"))
                else:
                    root = a.name.split(".")[0]
                    out.append((root, root, node.lineno, "import"))
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:                       # 相对导入：按本文件所在包往上折算
                pkg = self_dotted if is_pkg else _pkg_of(self_dotted)
                for _ in range(max(0, node.level - 1)):
                    pkg = _pkg_of(pkg)
                base = (pkg + "." + base) if base else pkg
            for a in node.names:
                if a.name == "*":
                    continue
                target = (base + "." + a.name) if base else a.name
                out.append((a.asname or a.name, target, node.lineno, "from"))
    return out


def _bindings(tree, self_dotted, is_pkg=False):
    """返回 (alias2mod, imported_names)：这个文件里的模块别名与 from-import 名字。

    [2026-11-10 前置修·包级门面] `is_pkg` 是必需的：`__init__.py` 的相对导入
    `from .base import x` 里，层级 1 指的是**包自身**（`pkg.base.x`）；
    普通模块 `pkg/mod.py` 的层级 1 才指父包（`pkg.base.x`）。原来一律
    `_pkg_of(self_dotted)`，于是所有 `__init__.py` 的再导出都少算一级 ——
    再导出链断在包门面上（`from ..arch import run_arch` 解析不到 `arch/base.py`）。

    [2026-11-10 修·绑定层同名] **这张 dict 只能查、不能归集**。同名绑定在
    归集侧由 `_bindings_all()` 的有序列表承担；这里保留"最后一次绑定"，只是
    为了回答"本文件把这个名字最终指到谁"（再导出边、别名解析），不参与
    "是谁调用了它"的判定。
    """
    alias2mod, imported = {}, {}
    for bound, target, _line, kind in _bindings_all(tree, self_dotted, is_pkg):
        alias2mod[bound] = target
        if kind == "from":
            imported[bound] = target
    return alias2mod, imported


def _dyn_prefix(call):
    """`__import__(…)` / `importlib.import_module(…)` 的模块**前缀**；不是就返回 `""`。

    [2026-11-10 修·动态导入] 只认两种实参形态：
      · 常量整串 `__import__("pkg.mod.sub")` → 前缀 `pkg.mod.sub.`（要求名字在该模块里）；
      · f-string 且**第一段是常量** `f"pkg.cap.{name}"` → 前缀 `pkg.cap.`。
    第一段带变量（`f"{pkg}.x"`）或不是字符串的实参一律放弃 —— 那种前缀无法归属，
    宁可不算"有人用"，也不拿一个空前缀把全仓符号都洗成 prod。
    """
    f = call.func
    if isinstance(f, ast.Name):
        fname = f.id
    elif isinstance(f, ast.Attribute):
        fname = f.attr
    else:
        return ""
    if fname not in ("__import__", "import_module") or not call.args:
        return ""
    arg = call.args[0]
    if isinstance(arg, ast.Constant):
        return (arg.value + ".") if isinstance(arg.value, str) and arg.value else ""
    if isinstance(arg, ast.JoinedStr) and arg.values:
        head = arg.values[0]
        if isinstance(head, ast.Constant) and isinstance(head.value, str) \
                and head.value.endswith("."):
            return head.value
    return ""


def _delegates_to(node):
    """如果这个函数体只是**转调另一个函数**，返回那个被调者的名字（否则 None）。

    [2026-10-16 加] 用途：确认孤儿里绝大多数是"包装/访问器"（`bump_use`、`dep_status`
    这类活得好的函数它只是个没人用的壳），把它们和"**真有逻辑却没人调**"分开 ——
    后者才是真缺陷（或真该归档的死码）可能藏身的地方。
    """
    body = [s for s in getattr(node, "body", []) or []
            if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
                    and isinstance(s.value.value, str))]     # 去 docstring
    if len(body) != 1:
        return None
    st = body[0]
    call = None
    if isinstance(st, ast.Return) and isinstance(st.value, ast.Call):
        call = st.value.func
    elif isinstance(st, ast.Expr) and isinstance(st.value, ast.Call):
        call = st.value.func
    if call is None:
        return None
    if isinstance(call, ast.Name):
        return call.id
    if isinstance(call, ast.Attribute):
        return call.attr
    return None


# 装饰器注册（框架按名字/对象调用，静态引用看不见）与字符串引用（schema/文档/派发）
_DECO_HINT = re.compile(r"(tool|register|arch|mode|plugin|command|hook|skill|rule)",
                        re.I)

# [2026-11-08 优化·M25] 字符串引用改为一次性建「被引号包住的片段」集合：
# 原实现对 144 个候选名各跑一次 `["']name["']` 搜索，每次扫 ~12MB 产品文本，
# 实测 2.5s（profiler）。`(?<=["'])(…)(?=["'])` 与原正则同边界（不要求引号
# 成对、不跨行），名字 ∈ 集合 ⇔ 原正则命中。
_QUOTED = re.compile(r"(?<=[\"'])([^\"'\n]{1,120}?)(?=[\"'])")

# [2026-11-08 优化·M25] ②③ 原来对「每个 alias × 每个候选名」各跑一次
# `\balias\s*\.\s*name\b` 全文搜索（实测 2105 次 re.search 共 3.0s）。
# 改成每个文件只用一条正则抽一遍「点号对」集合，之后做 O(1) 成员判断；
# 边界与 `\balias\s*\.\s*name\b` 等价（`(?<!\w)`/`(?!\w)` + `\w` 含 Unicode）。
_dotted_re = re.compile(r"(?<!\w)([A-Za-z_]\w*)\s*\.\s*([A-Za-z_]\w*)(?!\w)")


def qualified_orphans(root=DEFAULT_ROOT):
    """确认孤儿（含被同名函数掩盖的那些）：没有任何一处引用能**归属**到它。"""
    ctx, flags = _analyze(root)
    return _qualified_from(ctx, flags)


def _qualified_from(ctx, flags):
    defs, nodes, decos = ctx["defs"], ctx["nodes"], ctx["decos"]
    _prod_blob = "\n".join(t for rel, t in ctx["text"].items()
                           if rel.startswith("xlly_harness/")
                           and _string_evidence_ok(rel))

    _quoted = []

    def _as_string(name):
        if not _quoted:
            _quoted.append({m.group(1) for m in _QUOTED.finditer(_prod_blob)})
        return name in _quoted[0]

    confirmed, selfok = [], []
    decorated, by_string = [], []
    wrappers = []
    for key in sorted(defs):
        drel, dline = defs[key]
        name = key.rsplit("::", 1)[1]
        f = flags[key]
        item = {"name": name, "file": drel, "line": dline, "key": key}
        # [2026-11-10 前置修] 这里的"引用"始终用限定名归属（`strong_*`），
        # 与 `scan` 的同名分支共用同一份判定；纯再导出的 import 不再给原符号作证。
        if f["strong_prod"] or f["strong_test"]:
            continue
        if f["self"]:
            selfok.append(item)
            continue
        # 豁免 ①：带注册型装饰器（@tool / @register_arch / @plugin …）——
        # 框架按名字或对象调用它，静态引用看不见，**不能算孤儿**。
        _d = decos.get(key) or []
        if any(_DECO_HINT.search(x) for x in _d):
            decorated.append(dict(item, decorators=_d))
            continue
        # 豁免 ②：这个名字在**字符串**里出现过（工具 schema / 派发表 / 文档式注册）
        if _as_string(name):
            by_string.append(item)
            continue
        # 再分两类：只是转调别人的"包装/访问器" vs **真有逻辑**（后者才最可能是真缺陷）
        _callee = _delegates_to(nodes.get(key))
        if _callee:
            wrappers.append(dict(item, delegates_to=_callee))
        else:
            confirmed.append(item)
    # [2026-10-16 新增] 用"已核实良性"清单分账：**待核实**才是真正要看的候选。
    # 清单在 `scripts/orphan_triaged.py`（每条带依据）；这里同时报"过时条目"——
    # 清单里写了、但它已经不在孤儿里的名字（本项目最常见的毛病就是清单与现实脱节）。
    try:
        import orphan_triaged as _OT
        _tri_map = dict(_OT.TRIAGED)
    except Exception:                                            # noqa: BLE001
        _tri_map = {}
    _cnames = {x["name"] for x in confirmed}
    triaged = [dict(x, why=_tri_map[x["name"]])
               for x in confirmed if x["name"] in _tri_map]
    untriaged = [x for x in confirmed if x["name"] not in _tri_map]
    stale_triaged = sorted(set(_tri_map) - _cnames)
    return {"confirmed": confirmed, "confirmed_wrappers": wrappers,
            "triaged": triaged, "untriaged": untriaged,
            "stale_triaged": stale_triaged,
            "parse_failed": ctx["parse_failed"],
            "decorated": decorated, "by_string": by_string, "self_ok": selfok,
            "note": ("confirmed = 无静态引用、无注册型装饰器、名字也未以字符串出现，"
                     "且**函数体不是单纯转调**（真逻辑）；untriaged = 还没有人逐个核实过，"
                     "**这才是待办**；triaged = 已核实为良性（清单里带依据）；"
                     "stale_triaged 必须为空，否则说明清单过时了")}


def scan_and_qualified(root=DEFAULT_ROOT):
    """一遍 `_collect` + `_attribution` 同时产出两套清单（门禁提速入口）。

    [2026-11-13 提速·等价合并] 门禁里原先 `scan()` 与 `qualified_orphans()`
    各扫一遍提交树（实测 27.1s + 20.2s），而两遍的 `_collect` / `_attribution`
    **完全相同**。合并后只扫一遍，产物与分别调用逐字段相同 —— 这一点由
    `tests/static_scan_guard_test.py::_orphan_pair_equiv` 双向钉住
    （合成树每次必跑；真提交树的深度对照用 `XLLY_ORPHAN_EQUIV=1` 打开）。
    判据一行未改：`scan` / `qualified_orphans` 保留原有签名与语义，仍是
    `_scan_from` / `_qualified_from` 的唯一输出。
    """
    ctx, flags = _analyze(root)
    return {"scan": _scan_from(ctx, flags),
            "qualified": _qualified_from(ctx, flags)}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    res = scan()
    if "--json" in argv:
        res["qualified"] = qualified_orphans()
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    print("公开 def/class 共 %d 个；产品内被引用 %d 个"
          % (res["total"], len(res["prod"])))
    for key, title in (("D2", "D2 未接线候选（只有测试/脚本调，自己模块内也没用）"),
                       ("D1", "D1 死码候选（谁都不引用）"),
                       ("D3", "D3 仅模块内使用（可考虑私有化）")):
        print("\n=== %s：%d 个 ===" % (title, len(res[key])))
        for x in res[key]:
            print("   %-32s %s:%d" % (x["name"], x["file"], x["line"]))
    q = qualified_orphans()
    print("\n=== 限定名分析（能抓出被同名函数掩盖的孤儿）：确认 %d 个 ==="
          % len(q["confirmed"]))
    for x in q["confirmed"]:
        print("   %-32s %s:%d" % (x["name"], x["file"], x["line"]))
    print("\n—— 其中只是**转调/访问器**的壳（风险低，多为冗余 API）：%d 个 ——"
          % len(q["confirmed_wrappers"]))
    for x in q["confirmed_wrappers"]:
        print("   %-32s -> %s" % (x["name"], x.get("delegates_to")))
    print("   （另有 %d 个带注册型装饰器、%d 个名字出现在字符串里，已豁免；"
          "仅内部使用 %d 个不计）"
          % (len(q["decorated"]), len(q["by_string"]), len(q["self_ok"])))
    print("\n%s" % HOW_TO_READ)
    return 0


if __name__ == "__main__":
    sys.exit(main())
