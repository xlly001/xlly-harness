# -*- coding: utf-8 -*-
"""CKG 代码切块：把源码文件切成「可检索的最小语义单元」。

为什么要按语义切，而不是按固定行数切
--------------------------------------
检索单元太大（整个文件）时，一次命中就把上千行塞进上下文，等于没检索；
太小（单行）时，函数体与签名被拆散，模型拿到的是看不懂的碎片。
所以 Python 走 `ast`：一个函数 / 一个类 / 一个方法 = 一个块，天然带签名与
docstring，命中后直接可用。非 Python 或语法坏掉的文件没有 AST 可用，退化成
「60 行一块、重叠 10 行」的行块 —— 重叠是为了不把跨界函数从中间切断。

本模块**不做任何 IO 之外的事**，也不碰向量库：切块逻辑要能单独测试。
"""
import ast
import os

# ── 目录黑名单 ──────────────────────────────────────────────────
# 这些目录里没有「项目代码」：要么是版本库元数据、要么是依赖、要么是构建产物、
# 要么是运行期数据（data/runtime 是用户真实数据，索引它既没意义又碰隐私）。
# 调用方还可以额外传 skip（例如只索引某个子目录）。
SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "runtime",
    "archive", "data", "dist", "build", ".selftest", "_bak",
}

# ── 文本类扩展名白名单 ──────────────────────────────────────────
# 白名单而不是黑名单：黑名单永远漏（.so/.dll/.png/.zip/...），
# 一旦把二进制当文本读进来，切出来的块是乱码，还会污染向量库。
TEXT_EXTS = {
    ".py", ".js", ".mjs", ".ts", ".tsx", ".vue", ".go", ".c", ".h", ".cpp",
    ".java", ".rs", ".sh", ".bat", ".ps1", ".sql", ".json", ".toml",
    ".yaml", ".yml", ".md", ".html", ".css",
}

MAX_FILE_BYTES = 512 * 1024      # 单文件上限：超过它基本是产物/数据，不是源码
MAX_CHUNK_CHARS = 4000           # 单块上限：防止一个巨型类吃掉整次检索预算
BLOCK_LINES = 60                 # 兜底行块大小
BLOCK_OVERLAP = 10               # 兜底行块重叠行数
DOC_IN_HEADER_CHARS = 400        # 头部里塞的 docstring 上限


def _skip_dir(name):
    """这个目录名要不要整棵剪掉。隐藏目录（. 开头）一律跳过。"""
    return name in SKIP_DIRS or name.startswith(".")


def rel_posix(root, path):
    """仓库内相对路径，统一用 / 分隔。

    为什么必须归一化：key 要跨平台可比（Windows 反斜杠 / 手机正斜杠），
    而且 key 前缀用在 SQL LIKE 里，反斜杠在 LIKE 里是转义字符，会算错。
    """
    return os.path.relpath(os.path.abspath(path),
                           os.path.abspath(root)).replace("\\", "/")


def read_text(path):
    """读文本文件；失败返回 None（不抛）。

    用 errors="replace"：源码里偶尔混进 GBK 注释，整块丢掉太浪费，
    替换成 U+FFFD 后 AST 通常仍能解析（解析不了会走行块兜底）。
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def iter_files(root, skip=None):
    """遍历 root，产出可索引的文件绝对路径。

    skip: 额外的目录名集合（与 SKIP_DIRS 合并），便于「只索引某几个子目录」。
    """
    root = os.path.abspath(root)
    extra = set(skip or ())
    for dirpath, dirnames, filenames in os.walk(root):
        # 原地修改 dirnames 才能让 os.walk 剪枝（返回新 list 是无效的）
        dirnames[:] = sorted(d for d in dirnames
                             if not _skip_dir(d) and d not in extra)
        for fn in sorted(filenames):
            if os.path.splitext(fn)[1].lower() not in TEXT_EXTS:
                continue
            p = os.path.join(dirpath, fn)
            try:
                if os.path.getsize(p) > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue          # 断链/权限不足：跳过，不拖垮整次建库
            yield p


def _cap(text):
    """截断超长块，并留下明确标记（免得模型以为是文件本身就这么短）。"""
    if len(text) <= MAX_CHUNK_CHARS:
        return text
    return text[:MAX_CHUNK_CHARS] + "\n# …（本块已截断）"


def _node_start(node):
    """节点真正开始的物理行：装饰器也算在内。

    为什么不用 node.lineno：带 @decorator 的函数，lineno 指向 def 那行，
    按它截出来的文本会把装饰器丢掉（@app.route 之类的信息很关键）。
    """
    lns = [getattr(node, "lineno", 1)]
    for d in getattr(node, "decorator_list", None) or []:
        lns.append(getattr(d, "lineno", node.lineno))
    return min(lns)


def _node_end(node):
    """结束行；老/奇怪的节点没有 end_lineno 时退回 lineno。"""
    return getattr(node, "end_lineno", None) or getattr(node, "lineno", 1)


def _def_signature(node, lines):
    """取 def/class 语句本身的行（多行签名取到冒号那行为止）。

    一对一行的 `def f(): return 1`，body[0].lineno 与 node.lineno 相等，
    这时切片为空，回退成 node.lineno 那一行。
    """
    body = getattr(node, "body", None) or []
    first_body = getattr(body[0], "lineno", node.lineno + 1) if body \
        else node.lineno + 1
    if first_body <= node.lineno:
        first_body = node.lineno + 1
    seg = lines[node.lineno - 1:first_body - 1]
    if not seg:
        seg = lines[node.lineno - 1:node.lineno]
    return "\n".join(seg).strip()


def _make_chunk(rel, lines, start, end, name, kind, node=None):
    """组装一个块。

    text 的布局（意图）：第一行是「人能读的定位标签」，第二行是签名，
    其后是 docstring 摘要 + 原始代码。这样即使用哈希（词袋）嵌入，
    函数名/参数/自然语言说明也都能被检索到，而不是只有正文标识符。
    """
    start = max(1, start)
    end = max(start, end)
    src = "\n".join(lines[start - 1:end])
    header = "[%s] %s" % (kind, name)
    if node is not None:
        sig = _def_signature(node, lines)
        if sig:
            header += "\n" + sig
        doc = None
        try:
            doc = ast.get_docstring(node, clean=True)
        except TypeError:                      # clean 参数在极老版本才缺失
            doc = None
        if doc:
            header += '\n"""%s"""' % doc[:DOC_IN_HEADER_CHARS].strip()
    text = _cap(header + "\n" + src)
    return {
        "key": "%s:%d-%d" % (rel, start, end),
        "text": text,
        "path": rel,
        "name": name,
        "kind": kind,
        "start_line": start,
        "end_line": end,
    }


def _walk_python(node, rel, lines, prefix, out):
    """递归提取 def / async def / class / method。

    prefix 是类名前缀：方法名带类名（`Greeter.greet`）才不至于在几十个
    `run` / `__init__` 之间撞名，检索结果也更容易判断归属。
    """
    for child in getattr(node, "body", None) or []:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = prefix + child.name
            # 类体内的函数叫 method，模块级的叫 function
            kind = "method" if prefix else "function"
            if isinstance(child, ast.AsyncFunctionDef) and not prefix:
                kind = "async_function"
            out.append(_make_chunk(rel, lines, _node_start(child),
                                   _node_end(child), name, kind, child))
        elif isinstance(child, ast.ClassDef):
            cname = prefix + child.name
            out.append(_make_chunk(rel, lines, _node_start(child),
                                   _node_end(child), cname, "class", child))
            # 类自身是一个块，它的方法各自再成块（两者重叠是有意的：
            # 「这个类整体长什么样」和「这个方法怎么写」是两个问题）
            _walk_python(child, rel, lines, cname + ".", out)


def _python_chunks(rel, text, lines):
    """AST 切块；语法坏掉返回 []（由调用方走行块兜底）。"""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    out = []
    try:
        _walk_python(tree, rel, lines, "", out)
    except Exception:                              # noqa: BLE001
        # 切块逻辑再稳也不该让建库整体失败：能切多少算多少
        return out
    out.sort(key=lambda c: (c["start_line"], c["end_line"]))
    return out


def _block_chunks(rel, lines):
    """行块兜底：约 60 行一块，块间重叠 10 行。"""
    out = []
    n = len(lines)
    if n == 0:
        return out
    step = max(1, BLOCK_LINES - BLOCK_OVERLAP)
    starts = []
    s = 0
    while s < n:
        starts.append(s)
        if s + BLOCK_LINES >= n:
            break
        s += step
    # 尾巴不足重叠行数时并进上一块，避免切出 2 行的碎片块
    if len(starts) >= 2 and (n - starts[-1]) < BLOCK_OVERLAP:
        starts.pop()
    base = os.path.basename(rel)
    for st in starts:
        end = min(st + BLOCK_LINES, n)
        out.append(_make_chunk(rel, lines, st + 1, end,
                               "%s:%d" % (base, st + 1), "block"))
    return out


def chunks_for_file(root, path):
    """把一个文件切成块列表（按文件中出现顺序）。

    返回的每块含 key / text / path / name / kind / start_line / end_line。
    key 形如 `<相对路径>:<起始行>-<结束行>`，它同时是向量库里的主键，
    所以「按文件前缀删旧块」才能只删这个文件、不动别人。
    """
    rel = rel_posix(root, path)
    text = read_text(path)
    if text is None:
        return []
    lines = text.splitlines()
    if not lines:
        return []
    if rel.lower().endswith(".py"):
        chunks = _python_chunks(rel, text, lines)
        if chunks:
            return chunks
    return _block_chunks(rel, lines)
