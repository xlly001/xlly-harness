# -*- coding: utf-8 -*-
"""定向单测重跑（2026-11-03 能力开发）：验证失败后只重跑相关用例。

与 `verify_change`（全量）互补：给了 file/name 就只跑这一个用例/文件，
迭代更快。命令按项目框架构造（列表参数，无 shell 拼接）：

  · pytest（项目声明了 pytest）：`python -m pytest <file>[::<name>] -q`
  · 未声明 pytest 但有具体文件：回退 `python -m unittest <module>[.<name>]`
  · npm / make / 自定义 run_quick：**无法可靠过滤**，如实说明「请用
    verify_change 全量」，不编一个跑不起来的命令。

安全：file 必须在该项目目录内（拒绝 .. 越界）；name 只允许
字母/数字/下划线/点/冒号/短横线（拒绝注入字符）。超时/失败如实标注。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

from .registry import tool
from . import verify_change as VC

MAX_OUTPUT = 3000
DEFAULT_TIMEOUT = 60
_NAME_RE = re.compile(r"^[A-Za-z0-9_.:\-]+$")


def _project_root(project=""):
    return os.path.abspath(str(project or os.getcwd()))


def _resolve_file(root, file):
    f = str(file or "").strip()
    if not f:
        return None, "需要 file（测试文件路径，相对项目根）"
    if os.path.isabs(f) or (len(f) > 1 and f[1] == ":"):
        full = os.path.abspath(f)
    else:
        full = os.path.abspath(os.path.join(root, f))
    try:
        if os.path.commonpath([root, full]) != root:
            return None, "拒绝越界路径：%s（必须在项目目录内）" % f
    except ValueError:
        return None, "拒绝越界路径：%s" % f
    if not os.path.isfile(full):
        return None, "测试文件不存在：%s" % f
    return full, ""


def build_cmd(project="", file="", name=""):
    """构造 (cmd, cwd, kind) 或 (None, cwd, why) —— 纯函数，便于测试。"""
    root = _project_root(project)
    if not os.path.isdir(root):
        return None, root, "项目目录不存在：%s" % root
    nm = str(name or "").strip()
    if nm and not _NAME_RE.match(nm):
        return None, root, ("拒绝 name：%r（只允许字母/数字/下划线/点/冒号/"
                            "短横线）" % nm)
    full, why = _resolve_file(root, file)
    if full is None:
        return None, root, why
    rel = os.path.relpath(full, root).replace("\\", "/")
    cands = VC.detect(root)
    kinds = [c["kind"] for c in cands]
    if "pytest" in kinds:
        target = rel + (("::" + nm) if nm else "")
        return [sys.executable, "-m", "pytest", target, "-q"], root, "pytest"
    mod = rel[:-3].replace("/", ".") if rel.endswith(".py") else rel
    if "npm" in kinds or "make" in kinds or "run_quick" in kinds:
        return None, root, (
            "该项目入口是 %s，不支持只跑单个用例；请用 verify_change 全量验证"
            % ("/".join(kinds)))
    if not rel.endswith(".py"):
        return None, root, "文件不是 .py，无法用 unittest 模块方式定位"
    target = mod + (("." + nm) if nm else "")
    return [sys.executable, "-m", "unittest", target, "-v"], root, "unittest"


def run(project="", file="", name="", timeout=DEFAULT_TIMEOUT):
    """跑单个测试并返回摘要文本。"""
    try:
        timeout = max(5, min(int(timeout or DEFAULT_TIMEOUT), 600))
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    cmd, cwd, kind = build_cmd(project, file, name)
    if cmd is None:
        return "[单测] 无法执行：%s" % kind
    head = "[单测] 命令：%s（cwd=%s；%s）" % (" ".join(cmd), cwd, kind)
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8",
                           errors="replace")
    except FileNotFoundError:
        return head + "\n结果：**无法执行**（找不到 %s）" % cmd[0]
    except subprocess.TimeoutExpired as e:
        part = ((e.stdout or "") if isinstance(e.stdout, str)
                else (e.stdout or b"").decode("utf-8", "replace"))[:1000]
        return (head + "\n结果：**超时**（>%ss，未完成；这不是通过）" % timeout
                + (("\n已产生的输出：\n" + part) if part else ""))
    except Exception as e:                                   # noqa: BLE001
        return head + "\n结果：**执行异常** %s: %s" % (type(e).__name__, e)
    out = (r.stdout or "") + (("\n" + r.stderr) if (r.stderr or "").strip()
                              else "")
    s = VC._summarize(kind, out)
    ok = r.returncode == 0
    if not ok and int(s["failed"]) == 0:
        s["failed"] = 1
    body = [head, "结果：%s（退出码 %s）"
            % ("**通过**" if ok else "**失败**", r.returncode)]
    if s["passed"] or s["failed"]:
        body.append("摘要：通过 %d ／ 失败 %d" % (s["passed"], s["failed"]))
    if not ok and s["fails"]:
        body.append("关键失败：")
        body.extend("  " + x[:200] for x in s["fails"])
    elif s["tail"]:
        body.append("尾部输出：")
        body.extend("  " + x[:200] for x in s["tail"][-6:])
    text = "\n".join(body)
    if len(text) > MAX_OUTPUT:
        text = text[:MAX_OUTPUT - 20] + "\n…（输出已截断）"
    return text


@tool("run_single_test",
      "只跑一个测试用例/测试文件（验证失败后快速迭代）：pytest 项目用 "
      "python -m pytest <file>[::<name>] -q；未声明 pytest 时回退 unittest。"
      "npm/make/自定义 run_quick 项目无法可靠过滤，会如实说明改用 verify_change。"
      "file 必须在项目目录内；name 只允许安全字符；超时/失败如实标注。",
      {"project": {"type": "string"},
       "file": {"type": "string"},
       "name": {"type": "string"},
       "timeout": {"type": "integer"}},
      ["file"])
def _run_single_test_tool(project="", file="", name="", timeout=DEFAULT_TIMEOUT):
    try:
        return run(project, file=file, name=name, timeout=timeout)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 单测执行失败：%s: %s" % (type(e).__name__, e)
