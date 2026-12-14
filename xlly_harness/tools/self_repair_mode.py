"""自我升级模式：扫描并自动修复项目缺陷。

能处理的问题类型：
  1. 语法错误     —— 全量 py_compile，定位无法编译的文件
  2. 导入错误     —— 逐模块隔离 import，定位 ImportError/AttributeError
  3. 工具一致性   —— CORE_TOOLS 声明但未注册 / 声明与实现不一致
                    / schema 参数名与函数签名不匹配（如 q vs query）
  4. 入口点失效   —— pyproject [project.scripts] 指向不存在的 module:func
  5. 包结构缺失   —— 子目录有 .py 却缺 __init__.py
  6. 工具重名     —— 同名工具覆盖注册

自动修复范围（机械可修，不改业务逻辑）：
  - 缺失 __init__.py -> 创建带 docstring 的空文件
  - 工具重名         -> 后注册者加 _2/_3 后缀
  - 入口点失效       -> 在 pyproject 中注释掉该行

无法自动修（列清单交给人/agent）：语法错误、ImportError 根因。

对外工具：
  upgrade_scan()        只扫描，返回缺陷报告
  upgrade_fix()         扫描 + 自动修复可修项 + 复检
  self_upgrade_mode()   完整模式：备份 -> 扫描 -> 修复 -> 自检 -> 汇总
所有改动前自动备份，改后自检失败自动回滚。
"""

import ast
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime

from .registry import tool
from .. import config

def _project_dir() -> str:
    """[W3] 代码目录走适配层（便携盘 / XLLY_ROOT 场景不再写死 HOME）。"""
    try:
        from ..platforms import get_platform_adapter
        return get_platform_adapter().get_agent_dir()
    except Exception:
        return os.path.expanduser("~/xlly-harness")


PROJECT_DIR = _project_dir()
PKG_DIR = os.path.join(PROJECT_DIR, "xlly_harness")
BACKUP_DIR = os.path.join(config.ROOT_DIR, "backups")


def _ts():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _py_files():
    out = []
    for dp, dn, fn in os.walk(PKG_DIR):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            if f.endswith(".py"):
                out.append(os.path.join(dp, f))
    return sorted(out)


def _rel(p):
    return os.path.relpath(p, PROJECT_DIR)


# ── 1. 语法检查（同进程编译，快）────────────
def _scan_syntax():
    bad = []
    for p in _py_files():
        try:
            with open(p, "rb") as f:
                src = f.read()
        except Exception as e:
            bad.append({"file": _rel(p), "error": f"读取失败：{e}"})
            continue
        try:
            compile(src, p, "exec")
        except SyntaxError as e:
            bad.append({"file": _rel(p),
                        "error": f"SyntaxError line {e.lineno}: {e.msg}"})
        except Exception as e:
            bad.append({"file": _rel(p), "error": f"{type(e).__name__}: {e}"})
    return bad


# ── 2. 导入检查（单次子进程批量探测）─────────
_CORE_IMPORTS = [
    "xlly_harness",
    "xlly_harness.config",
    "xlly_harness.config_loader",
    "xlly_harness.state",
    "xlly_harness.ui",
    "xlly_harness.agent.loop",
    "xlly_harness.agent.prompt",
    "xlly_harness.agent.context",
    "xlly_harness.llm.client",
    "xlly_harness.tools.registry",
    "xlly_harness.cli.repl",
    "xlly_harness.cli.rich",
    "xlly_harness.server.app",
]

_IMPORT_PROBE = (
    "import importlib, json, sys\n"
    "mods = json.loads(sys.stdin.read())\n"
    "res = {}\n"
    "for m in mods:\n"
    "    try:\n"
    "        importlib.import_module(m)\n"
    "        res[m] = None\n"
    "    except Exception as e:\n"
    "        res[m] = '%s: %s' % (type(e).__name__, e)\n"
    "print(json.dumps(res))\n"
)


def _scan_imports():
    import json
    try:
        r = subprocess.run(
            [sys.executable, "-c", _IMPORT_PROBE],
            cwd=PROJECT_DIR, input=json.dumps(_CORE_IMPORTS),
            capture_output=True, text=True, timeout=90)
    except Exception as e:
        return [{"module": "(批量探测)", "error": f"超时/异常：{e}"}]
    if r.returncode != 0:
        return [{"module": "(批量探测)",
                 "error": (r.stderr or "").strip()[-200:]}]
    try:
        res = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:
        return [{"module": "(批量探测)", "error": "解析结果失败"}]
    return [{"module": m, "error": err[:200]}
            for m, err in res.items() if err]


# ── 3. 工具注册一致性 ───────────────────────
def _scan_tools():
    try:
        from ..tools import load_builtin
        from ..tools.registry import CORE_TOOLS, TOOL_MAP
        load_builtin()
    except Exception as e:
        return {"error": str(e)[:200], "missing_core": [], "dups": [],
                "param_mismatch": []}

    missing_core = sorted(t for t in CORE_TOOLS if t not in TOOL_MAP)

    # 参数名一致性：schema 声明的参数名必须与函数签名一致，
    # 否则注册器按名传参会直接 TypeError（曾发生 recall 的 q/query）。
    param_mismatch = []
    try:
        import inspect
        from ..tools.registry import TOOLS as _TOOLS
        for entry in _TOOLS:
            f = entry.get("function") or {}
            name = f.get("name")
            props = (f.get("parameters") or {}).get("properties") or {}
            fn = TOOL_MAP.get(name)
            if not fn or not callable(fn):
                continue
            try:
                sig = set(inspect.signature(fn).parameters.keys())
            except (TypeError, ValueError):
                continue
            # **kwargs 表示函数可吞任意关键字参数，跳过
            has_kwargs = any(
                p.kind == inspect.Parameter.VAR_KEYWORD
                for p in inspect.signature(fn).parameters.values())
            if has_kwargs:
                continue
            missing = [p for p in props if p not in sig]
            if missing:
                param_mismatch.append(
                    {"tool": name, "missing": sorted(missing),
                     "sig": sorted(sig)})
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "tools/self_repair_mode:169")
    param_mismatch.sort(key=lambda x: x["tool"])
    # 重名检测：扫描所有 @tool 装饰器名
    # [2026-10-14 修] 原实现用正则扫整份源码，会把注释/文档字符串里的示例
    # @tool("xxx", ...) 也算成一次声明（实测 registry.py 的注释让 write_file
    # 每轮都被报重名）。改用 AST 只看真正的装饰器节点，注释不再参与统计。
    names = []
    for p in _py_files():
        try:
            with open(p, "r", encoding="utf-8") as f:
                src = f.read()
        except Exception:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call):
                    continue
                _fn = dec.func
                _fname = (_fn.id if isinstance(_fn, ast.Name)
                          else (_fn.attr if isinstance(_fn, ast.Attribute) else ""))
                if _fname != "tool":
                    continue
                val = None
                if (dec.args and isinstance(dec.args[0], ast.Constant)
                        and isinstance(dec.args[0].value, str)):
                    val = dec.args[0].value
                else:
                    for kw in dec.keywords:
                        if kw.arg in ("name", None) and isinstance(kw.value, ast.Constant) \
                                and isinstance(kw.value.value, str):
                            val = kw.value.value
                            break
                if val:
                    names.append(val)
    seen, dups = {}, []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
    for n, c in seen.items():
        if c > 1:
            dups.append(n)
    return {"error": None, "missing_core": missing_core,
            "dups": sorted(dups), "total": len(TOOL_MAP),
            "param_mismatch": param_mismatch}


# ── 4. 入口点校验（单次子进程批量）──────────
_ENTRY_PROBE = (
    "import importlib, json, sys\n"
    "items = json.loads(sys.stdin.read())\n"
    "bad = []\n"
    "for name, target in items:\n"
    "    if ':' not in target:\n"
    "        bad.append({'entry': name, 'target': target}); continue\n"
    "    mod, _, func = target.partition(':')\n"
    "    try:\n"
    "        m = importlib.import_module(mod)\n"
    "        if not callable(getattr(m, func, None)):\n"
    "            bad.append({'entry': name, 'target': target})\n"
    "    except Exception:\n"
    "        bad.append({'entry': name, 'target': target})\n"
    "print(json.dumps(bad))\n"
)


def _scan_entrypoints():
    import json
    pp = os.path.join(PROJECT_DIR, "pyproject.toml")
    if not os.path.exists(pp):
        return []
    scripts = {}
    try:
        try:
            import tomllib as _t
        except Exception:
            import tomli as _t
        with open(pp, "rb") as f:
            data = _t.load(f)
        scripts = (data.get("project", {}) or {}).get("scripts", {}) or {}
    except Exception:
        with open(pp, "r", encoding="utf-8") as f:
            txt = f.read()
        for m in re.finditer(r'^([\w\-]+)\s*=\s*"([\w\.]+):(\w+)"', txt, re.M):
            scripts[m.group(1)] = f"{m.group(2)}:{m.group(3)}"
    if not scripts:
        return []
    items = list(scripts.items())
    try:
        r = subprocess.run(
            [sys.executable, "-c", _ENTRY_PROBE],
            cwd=PROJECT_DIR, input=json.dumps(items),
            capture_output=True, text=True, timeout=90)
    except Exception as e:
        return [{"entry": "(批量探测)", "target": f"超时/异常：{e}"}]
    if r.returncode != 0:
        return [{"entry": "(批量探测)",
                 "target": (r.stderr or "").strip()[-200:]}]
    try:
        return json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:
        return [{"entry": "(批量探测)", "target": "解析结果失败"}]


# ── 5. 包结构（__init__.py 缺失）────────────
def _scan_packages():
    missing = []
    for dp, dn, fn in os.walk(PKG_DIR):
        dn[:] = [d for d in dn if d != "__pycache__"]
        if dp == PKG_DIR:
            continue
        has_py = any(f.endswith(".py") for f in fn)
        if has_py and "__init__.py" not in fn:
            missing.append(_rel(dp))
    return sorted(missing)


# ── 6. 静态 lint（pyflakes）──────────────────
_LINT_PROBE = (
    "import json, sys\n"
    "try:\n"
    "    from pyflakes.api import checkRecursive\n"
    "    from pyflakes.reporter import Reporter\n"
    "    import io\n"
    "    out = io.StringIO()\n"
    "    n = checkRecursive(sys.argv[1:], Reporter(out, out))\n"
    "    print(out.getvalue())\n"
    "except Exception as e:\n"
    "    print('PROBE_ERROR', e)\n"
)


def _scan_lint(paths=None):
    """跑 pyflakes，返回真问题（排除 __init__ 自动注册的 unused import）。"""
    targets = paths or [PKG_DIR]
    try:
        r = subprocess.run([sys.executable, "-c", _LINT_PROBE] + targets,
                           cwd=PROJECT_DIR, capture_output=True,
                           text=True, timeout=120)
    except Exception as e:
        return [{"file": "(lint)", "line": 0, "kind": "probe",
                 "msg": f"pyflakes 超时/异常：{e}"}]
    text = (r.stdout or "") + (r.stderr or "")
    issues = []
    for ln in text.splitlines():
        m = re.match(r"^(.*?):(\d+):\d*:?\s*(.*)$", ln.strip())
        if not m:
            continue
        f, line, msg = m.group(1), m.group(2), m.group(3)
        if "imported but unused" in msg:
            continue
        if "__init__.py" in f:
            continue
        kind = "other"
        if "f-string is missing placeholders" in msg:
            kind = "fstring"
        elif "assigned to but never used" in msg:
            kind = "unused"
        elif "undefined name" in msg:
            kind = "undefined"
        elif "redefinition" in msg:
            kind = "redef"
        issues.append({"file": _rel(os.path.join(PROJECT_DIR, f))
                       if not os.path.isabs(f) else f,
                       "line": int(line), "kind": kind, "msg": msg})
    return issues


# ── 汇总扫描 ────────────────────────────────
# 静默异常审计（策略检查，不计入缺陷数）
def _scan_swallow():
    """统计无注释的裸 except-pass，以及真正的裸 `except:`。

    [2026-09-30] 这里原来只匹配 `except Exception:` / `except BaseException:`，
    **裸 `except:` 完全在盲区里**——实测有 22 处（capabilities/ 与 cot/），
    上一轮"62 -> 0"的清理因此没碰到它们。

    裸 `except:` 不只是可观测性问题：它连 KeyboardInterrupt 和 SystemExit
    一起吞，意味着 Ctrl+C 和优雅退出在这些位置会失效。所以既要在扫描里
    暴露它，也应该收窄成 except Exception。

    这类写法会把编程错误吞成功能静默缺失。数量大、多为有意为之，
    故不计入缺陷数，仅作审计信息，便于逐步收敛。
    """
    hits = []
    # 显式类型的裸 except（无绑定、无注释）
    pat = re.compile(r"except\s+(?:Exception|BaseException)\s*[^:]*:")
    # 真正的裸 except: —— 不吞掉 KeyboardInterrupt 才算合格
    bare_pat = re.compile(r"except\s*:")
    for pth in _py_files():
        try:
            with open(pth, "r", encoding="utf-8") as f:
                src = f.readlines()
        except Exception:
            continue
        for i, ln in enumerate(src):
            if bare_pat.match(ln.strip()):
                prev = src[i - 1] if i > 0 else ""
                if "#" in prev or "#" in ln:
                    continue
                hits.append({"file": _rel(pth), "line": i + 1,
                             "kind": "bare-except"})
                continue
        for i, ln in enumerate(src):
            if not pat.search(ln):
                continue
            j = i + 1
            while j < len(src) and not src[j].strip():
                j += 1
            if j >= len(src) or src[j].strip() != "pass":
                continue
            prev = src[i - 1] if i > 0 else ""
            if "#" in prev or "#" in ln:
                continue
            hits.append({"file": _rel(pth), "line": i + 1})
    return hits

def scan_all(deep=True):
    d = {
        "syntax": _scan_syntax(),
        "imports": _scan_imports(),
        "tools": _scan_tools(),
        "entrypoints": _scan_entrypoints(),
        "packages": _scan_packages(),
    }
    if deep:
        d["lint"] = _scan_lint()
        d["swallow"] = _scan_swallow()
    return d


def _defect_count(d):
    t = d.get("tools") or {}
    return (len(d["syntax"]) + len(d["imports"])
            + len(t.get("missing_core", [])) + len(t.get("dups", []))
            + len(t.get("param_mismatch", []))
            + len(d["entrypoints"]) + len(d["packages"])
            + len(d.get("lint", [])))


_FSTRING_RE = re.compile(r'\b([fF])((["\'])(?:(?!\3).)*?\3)')


def _fix_fstring_line(line):
    """把无占位符的 f-string 去掉 f 前缀。返回 (新行, 改了几处)。"""
    n = 0

    def repl(m):
        nonlocal n
        content = m.group(2)
        body = content[1:-1]
        if "{" in body or "}" in body:
            return m.group(0)
        n += 1
        return content                     # 去掉前缀 f

    new = _FSTRING_RE.sub(repl, line)
    return new, n


_UNUSED_RE = re.compile(
    r"(?:local variable|variable) '([A-Za-z_][A-Za-z0-9_]*)' "
    r"(?:is assigned to but never used|is assigned to but never used)")


def _fix_unused_line(line, varname):
    """把 `name = expr` 改成 `_ = expr`（保留右侧表达式的副作用）。"""
    if varname == "_":
        return line, 0
    pat = re.compile(r"^(\s*)" + re.escape(varname) + r"(\s*=[^=])")
    m = pat.match(line)
    if not m:
        return line, 0
    return m.group(1) + "_" + m.group(2) + line[m.end():], 1


def _fix_lint(issues):
    """自动修 f-string 与未用变量两类 lint。返回 (修复数, 改动文件集)。"""
    if not issues:
        return 0, set()
    # 按文件聚合，行号从大到小处理避免位移
    by_file = {}
    for x in issues:
        if x["kind"] not in ("fstring", "unused"):
            continue
        by_file.setdefault(x["file"], []).append(x)
    fixed = 0
    touched = set()
    for rel, items in by_file.items():
        p = os.path.join(PROJECT_DIR, rel)
        if not os.path.exists(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                lines = f.readlines()
        except Exception:
            continue
        changed = False
        for x in sorted(items, key=lambda v: v["line"], reverse=True):
            i = x["line"] - 1
            if not (0 <= i < len(lines)):
                continue
            if x["kind"] == "fstring":
                new, n = _fix_fstring_line(lines[i])
                if n:
                    lines[i] = new
                    fixed += n
                    changed = True
            elif x["kind"] == "unused":
                m = _UNUSED_RE.search(x["msg"])
                if not m:
                    continue
                new, n = _fix_unused_line(lines[i], m.group(1))
                if n:
                    lines[i] = new
                    fixed += n
                    changed = True
        if changed:
            try:
                with open(p, "w", encoding="utf-8") as f:
                    f.writelines(lines)
                touched.add(rel)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "tools/self_repair_mode:448")
    return fixed, touched


# ── 汇总扫描 ────────────────────────────────


def _format_report(d):
    lines = []
    t = d.get("tools") or {}

    lines.append("【语法错误】" + (f"{len(d['syntax'])} 处" if d["syntax"] else "无"))
    for x in d["syntax"]:
        lines.append(f"  - {x['file']}: {x['error']}")

    lines.append("【导入错误】" + (f"{len(d['imports'])} 处" if d["imports"] else "无"))
    for x in d["imports"]:
        lines.append(f"  - {x['module']}: {x['error']}")

    mc = t.get("missing_core", [])
    dp = t.get("dups", [])
    pm = t.get("param_mismatch", [])
    lines.append(f"【工具一致性】声明缺失 {len(mc)} 个 / 重名 {len(dp)} 个"
                 + f" / 参数名不匹配 {len(pm)} 个"
                 + (f" / 共 {t.get('total')} 个工具" if t.get("total") else ""))
    for n in mc:
        lines.append(f"  - 缺失核心工具：{n}")
    for n in dp:
        lines.append(f"  - 重名工具：{n}")
    for x in pm:
        lines.append(f"  - 参数名不匹配：{x['tool']} "
                     f"schema 有 {','.join(x['missing'])}，"
                     f"函数签名 {','.join(x['sig'])}")
    if t.get("error"):
        lines.append(f"  - 加载异常：{t['error']}")

    lines.append("【入口点失效】" + (f"{len(d['entrypoints'])} 处" if d["entrypoints"] else "无"))
    for x in d["entrypoints"]:
        lines.append(f"  - {x['entry']} -> {x['target']}")

    lines.append("【包结构缺 __init__.py】" + (f"{len(d['packages'])} 个" if d["packages"] else "无"))
    for n in d["packages"]:
        lines.append(f"  - {n}")

    sw = d.get("swallow") or []
    if sw:
        from collections import Counter as _C2
        _dirs = _C2((x["file"].split(os.sep)[1] if os.sep in x["file"]
                     else ".") for x in sw)
        _d = " / ".join(f"{k} {v}" for k, v in _dirs.most_common(6))
        _bare = [x for x in sw if x.get("kind") == "bare-except"]
        lines.append("【静默异常审计】无注释的裸 except-pass "
                     f"{len(sw) - len(_bare)} 处（{_d}）")
        if _bare:
            # 裸 except: 会连 KeyboardInterrupt/SystemExit 一起吞，
            # 不只是可观测性问题，优先修。
            _bl = "、".join(f"{x['file']}:{x['line']}" for x in _bare[:5])
            lines.append(f"  [!!] 真正的裸 except:（连 Ctrl+C 一起吞）"
                         f"{len(_bare)} 处 —— {_bl}"
                         f"{' …' if len(_bare) > 5 else ''}")
        lines.append("  （策略项，不计入缺陷；XLLY_DEBUG=1 时 quiet.note 可记录）")

    lint = d.get("lint") or []
    if lint:
        from collections import Counter
        c = Counter(x["kind"] for x in lint)
        desc = " / ".join(f"{k} {v}" for k, v in sorted(c.items()))
        lines.append(f"【静态 lint】{len(lint)} 处（{desc}）")
        for x in lint[:20]:
            lines.append(f"  - {x['file']}:{x['line']} {x['msg']}")
        if len(lint) > 20:
            lines.append(f"  ... 其余 {len(lint) - 20} 处")
    else:
        lines.append("【静态 lint】无")

    return "\n".join(lines)


# ── 自动修复 ────────────────────────────────
def _backup():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    name = _ts() + "-auto-upgrade"
    dest = os.path.join(BACKUP_DIR, name)
    try:
        shutil.copytree(
            PROJECT_DIR, dest,
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", "*.egg-info", ".git",
                "build", "dist", "backup_*", ".bak-*"))
        return name, dest
    except Exception as e:
        return None, str(e)


def _sanity():
    cmds = [
        [sys.executable, "-c", "import xlly_harness; print(xlly_harness.__version__)"],
        [sys.executable, "-c",
         "from xlly_harness.tools import load_builtin; load_builtin(); print('tools ok')"],
    ]
    for c in cmds:
        try:
            r = subprocess.run(c, cwd=PROJECT_DIR, capture_output=True,
                               text=True, timeout=40)
        except Exception as e:
            return False, str(e)[:300]
        if r.returncode != 0:
            return False, (r.stderr or r.stdout or "").strip()[:400]
    return True, "自检通过"


def _rollback(name):
    src = os.path.join(BACKUP_DIR, name)
    if not os.path.isdir(src):
        return False
    try:
        for item in os.listdir(PROJECT_DIR):
            if item in (".git",) or item.startswith(".bak-"):
                continue
            p = os.path.join(PROJECT_DIR, item)
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.isfile(p):
                os.remove(p)
        for item in os.listdir(src):
            s = os.path.join(src, item)
            d = os.path.join(PROJECT_DIR, item)
            if os.path.isdir(s):
                shutil.copytree(s, d)
            else:
                shutil.copy2(s, d)
        return True
    except Exception:
        return False


def _fix_packages(missing):
    """为缺失 __init__.py 的目录创建占位文件。"""
    done = []
    for rel in missing:
        p = os.path.join(PROJECT_DIR, rel, "__init__.py")
        if os.path.exists(p):
            continue
        name = rel.split(os.sep)[-1]
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(f'"""包初始化：{name}。"""\n')
            done.append(rel)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/self_repair_mode:589")
    return done


def _fix_entrypoints(bad):
    """把失效入口在 pyproject.toml 中注释掉。"""
    pp = os.path.join(PROJECT_DIR, "pyproject.toml")
    if not os.path.exists(pp):
        return []
    with open(pp, "r", encoding="utf-8") as f:
        lines = f.readlines()
    done = []
    for x in bad:
        name = x["entry"]
        for i, line in enumerate(lines):
            if re.match(rf'^\s*{re.escape(name)}\s*=', line) and \
                    not line.lstrip().startswith("#"):
                lines[i] = ("# [auto-upgrade] 入口失效已注释: " + line.lstrip())
                done.append(name)
                break
    if done:
        with open(pp, "w", encoding="utf-8") as f:
            f.writelines(lines)
    return done


# ── 对外工具 ────────────────────────────────
@tool("upgrade_scan",
      "自我升级扫描：检查语法错误、导入错误、工具一致性、入口点失效、"
      "包结构缺失、静态 lint（f-string/未用变量/undefined name）。"
      "只读不改，返回缺陷清单。",
      {}, [])
def _upgrade_scan():
    d = scan_all()
    n = _defect_count(d)
    head = f"[{'OK' if n == 0 else '!!'}] 扫描完成，发现 {n} 处缺陷"
    return head + "\n" + _format_report(d)


@tool("upgrade_fix",
      "自我升级修复：先扫描，再自动修复可机械处理的问题"
      "（补 __init__.py、注释失效入口、修 lint：f-string 与未用变量），"
      "改前自动备份、改后自检失败自动回滚。语法错误和导入错误只报告。",
      {}, [])
def _upgrade_fix():
    before = scan_all()
    fixable_pkgs = before["packages"]
    fixable_eps = before["entrypoints"]
    fixable_lint = [x for x in (before.get("lint") or [])
                    if x["kind"] in ("fstring", "unused")]
    if not fixable_pkgs and not fixable_eps and not fixable_lint:
        return ("[ok] 没有可自动修复的项。\n"
                + _format_report(before)
                + "\n\n说明：语法/导入类问题需人工或 agent 处理。")
    bname, bpath = _backup()
    if bname is None:
        return f"[备份失败，放弃修复] {bpath}"
    done_pkg = _fix_packages(fixable_pkgs)
    done_ep = _fix_entrypoints(fixable_eps)
    n_lint, files_lint = _fix_lint(fixable_lint)
    ok, msg = _sanity()
    if not ok:
        _rollback(bname)
        return f"[自检失败已回滚]\n{msg}"
    after = scan_all()
    lines = [
        f"[ok] 修复完成（备份 {bname}）",
        f"- 补 __init__.py：{len(done_pkg)} 个" + (f" {done_pkg}" if done_pkg else ""),
        f"- 注释失效入口：{len(done_ep)} 个" + (f" {done_ep}" if done_ep else ""),
        f"- 修 lint：{n_lint} 处，涉及 {len(files_lint)} 个文件",
        f"- 自检：{msg}",
        f"- 修复前缺陷 {_defect_count(before)} -> 修复后 {_defect_count(after)}",
        "",
        "剩余缺陷：",
        _format_report(after),
    ]
    return "\n".join(lines)


@tool("self_upgrade_mode",
      "自我升级模式（完整）：备份 -> 全面扫描 -> 自动修复 -> 自检 -> 汇总报告。"
      "自动补齐缺失模块结构、修 lint、修复可机械处理的 bug，失败自动回滚。"
      "残留的语法/导入/全局声明类问题会列清单，便于进一步修复。",
      {}, [])
def _self_upgrade_mode():
    bname, bpath = _backup()
    if bname is None:
        return f"[备份失败，放弃升级] {bpath}"

    before = scan_all()
    fixes = []

    # 自动修复：包结构
    if before["packages"]:
        d = _fix_packages(before["packages"])
        if d:
            fixes.append(f"补建 __init__.py {len(d)} 个")
    # 自动修复：失效入口
    if before["entrypoints"]:
        d = _fix_entrypoints(before["entrypoints"])
        if d:
            fixes.append(f"注释失效入口 {len(d)} 个")
    # 自动修复：lint（f-string / 未用变量）
    lint_fixable = [x for x in (before.get("lint") or [])
                    if x["kind"] in ("fstring", "unused")]
    if lint_fixable:
        n_lint, files_lint = _fix_lint(lint_fixable)
        if n_lint:
            fixes.append(f"修 lint {n_lint} 处（{len(files_lint)} 文件）")

    ok, msg = _sanity()
    if not ok:
        _rollback(bname)
        return (f"[自检失败，已回滚到 {bname}]\n原因：{msg}\n\n"
                "原扫描结果：\n" + _format_report(before))

    after = scan_all()
    remaining = _defect_count(after)

    lines = [
        "自我升级模式执行完毕",
        f"备份：{bname}",
        f"自动修复：{'；'.join(fixes) if fixes else '无可自动修复项'}",
        f"自检：{msg}",
        f"缺陷数：{_defect_count(before)} -> {remaining}",
        "",
        "当前状态：",
        _format_report(after),
    ]
    if remaining:
        lines.append("")
        lines.append("剩余缺陷无法机械修复，建议逐项排查或改后重跑 upgrade_scan。")
    else:
        lines.append("")
        lines.append("项目状态健康，无遗留缺陷。")
    return "\n".join(lines)
