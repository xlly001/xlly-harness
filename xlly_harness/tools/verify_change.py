# -*- coding: utf-8 -*-
"""变更验证工具（2026-11-03 能力开发）：改完自动跑项目测试并摘要结果。

为什么需要
----------
agent 改完代码最常见的收尾是"跑一下测试"，但每个项目的入口不同（pytest /
npm test / make test / tests/run_quick.py），而且输出往往几百行。这里做：

  · **只认显式声明**的测试入口（pyproject/pytest 标记、package.json scripts.test、
    Makefile 的 test 目标、tests/run_quick.py）；不做任意命令猜测；
  · 命令用列表参数执行（无 shell 拼接，无注入）；
  · 摘要：通过/失败/超时/无法执行 + 关键失败行 + 首段错误，输出限长；
  · 超时如实标注「未完成」，绝不当成通过；检测不到就明说。

只读检测；执行只在显式调用本工具时发生。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from .registry import tool

MAX_OUTPUT = 3000
DEFAULT_TIMEOUT = 120
MAX_TIMEOUT = 600
#: [2026-11-07 修·评审实测] run_quick 这类长套件的**放宽后**上限。
#: 只在「已按套件数估算出耗时」且调用方显式要了足够长的时间时才生效，
#: 未估算的目标仍受 MAX_TIMEOUT 约束（不单方面把交互等待无限放大）。
LONG_TIMEOUT_MAX = 3600
#: 每个已声明套件的耗时下限估算（秒/套件）。来源：本仓库正式轮实测
#: 382 套件 / 1455 秒 ≈ 3.8 秒，向上取 4 秒。只用于「提前拒绝 / 放宽上限」，
#: 不作为实际耗时汇报。
_PER_SUITE_SECONDS = 4
#: run_quick 清单里的套件条目形状：("xxx_test.py", True/False)
_SUITE_ENTRY_RE = re.compile(r'\(\s*"[A-Za-z0-9_./-]+\.py"\s*,\s*(?:True|False)\s*\)')
_ERR_HINTS = ("FAILED", "FAIL:", "ERROR", "Error:", "Traceback",
              "AssertionError", "有测试失败", "失败")


def _read(path, limit=200_000):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def detect(project=""):
    """探测项目的测试入口；返回候选列表（按优先级）。"""
    base = os.path.abspath(str(project or os.getcwd()))
    if not os.path.isdir(base):
        return []
    out = []
    pyproject = _read(os.path.join(base, "pyproject.toml"))
    ini = (_read(os.path.join(base, "pytest.ini"))
           + _read(os.path.join(base, "tox.ini"))
           + _read(os.path.join(base, "setup.cfg")))
    # [2026-11-03] 只认**显式** pytest 配置：项目里"有 tests/ 目录"不代表用
    # pytest（本仓库就是自定义 run_quick 跑法，盲跑 pytest 只会得到 exit 5）。
    if ("pytest" in pyproject.lower() or "pytest" in ini.lower()):
        out.append({"kind": "pytest",
                    "cmd": [sys.executable, "-m", "pytest", "-q"],
                    "reason": "pyproject/pytest.ini/tox.ini 声明了 pytest"})
    pkg = _read(os.path.join(base, "package.json"))
    if pkg:
        try:
            scripts = (json.loads(pkg) or {}).get("scripts") or {}
        except ValueError:
            scripts = {}
        test_cmd = str(scripts.get("test") or "").strip()
        if test_cmd:
            out.append({"kind": "npm",
                        "cmd": ["npm", "test", "--silent"],
                        "reason": "package.json scripts.test = %s"
                                  % test_cmd[:80]})
    mk = _read(os.path.join(base, "Makefile"))
    if mk and "test:" in mk:
        out.append({"kind": "make", "cmd": ["make", "test"],
                    "reason": "Makefile 有 test 目标"})
    rq = os.path.join(base, "tests", "run_quick.py")
    if os.path.isfile(rq):
        # [2026-11-07 修·评审实测] run_quick 可能是长套件（本仓库正式轮实测
        # 382 套件 / 1455 秒），默认 120 秒、旧上限 600 秒，传多少都不可能
        # 成功。按 run_quick.py 里**声明的套件条目数**给出下限估算，用于
        # 「提前拒绝」或「放宽上限」；解析不到条目则为 0（维持旧行为）。
        n = len(_SUITE_ENTRY_RE.findall(_read(rq)))
        out.append({"kind": "run_quick",
                    "cmd": [sys.executable, os.path.join("tests",
                                                         "run_quick.py")],
                    "reason": "存在 tests/run_quick.py（可能较慢）",
                    "est_seconds": n * _PER_SUITE_SECONDS})
    return out


def _pick(cands, target="auto"):
    t = str(target or "auto").strip().lower()
    if t in ("", "auto"):
        return cands[0] if cands else None
    for c in cands:
        if c["kind"] == t:
            return c
    return None


def _summarize(kind, text):
    """按测试框架摘要（尽力而为；原文尾部兜底）。"""
    lines = [ln.rstrip() for ln in (text or "").splitlines() if ln.strip()]
    tail = lines[-12:]
    fails = [ln for ln in lines if any(h in ln for h in _ERR_HINTS)][:6]
    passed = failed = 0
    for ln in lines:
        low = ln.lower()
        for tok in low.replace(",", " ").split():
            if tok.isdigit():
                continue
        m_ok = re.search(r"(\d+)\s+passed", ln)
        m_bad = re.search(r"(\d+)\s+(failed|error|errors)", ln)
        if m_ok:
            passed = max(passed, int(m_ok.group(1)))
        if m_bad:
            failed = max(failed, int(m_bad.group(1)))
    return {"passed": passed, "failed": failed, "fails": fails, "tail": tail}


def run(project="", target="auto", timeout=DEFAULT_TIMEOUT):
    """跑探测到的测试命令并返回摘要文本。"""
    base = os.path.abspath(str(project or os.getcwd()))
    if not os.path.isdir(base):
        return "[错误] 项目目录不存在：%s" % base
    cands = detect(base)
    if not cands:
        return ("[验证] 没有检测到可运行的测试入口（找过 pyproject/pytest、"
                "package.json scripts.test、Makefile test、tests/run_quick.py）")
    pick = _pick(cands, target)
    if pick is None:
        kinds = "、".join(c["kind"] for c in cands)
        return ("[验证] 没有指定的目标：%s（检测到：%s）"
                % (str(target), kinds))
    try:
        est = max(0, int(pick.get("est_seconds") or 0))
    except (TypeError, ValueError):
        est = 0
    # [2026-11-07 修·评审实测] 能给估时就先算账，再决定要不要启动子进程：
    #   · 未估算的目标：上限仍是 MAX_TIMEOUT（默认交互窗口不放大）；
    #   · 已估算且本身超过 MAX_TIMEOUT：上限放宽到 LONG_TIMEOUT_MAX，但必须由
    #     调用方显式传够 timeout 才走到执行 —— 长跑是显式选择，不是默认行为。
    ceiling = MAX_TIMEOUT
    if est > MAX_TIMEOUT:
        ceiling = max(MAX_TIMEOUT, min(LONG_TIMEOUT_MAX, est * 2))
    try:
        timeout = int(timeout or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    timeout = max(5, min(timeout, ceiling))
    if est and timeout < est:
        # 提前拒绝：不让调用方反复撞一个注定超时的墙，也不假装跑过。
        return ("[验证] 未执行：%s 预计至少约 %s 秒（按 run_quick 声明的 %d 个"
                "套件 × %d 秒/套件下限估算），而本次只允许 %s 秒。\n"
                "这不是测试失败：工具没有启动它。可选：\n"
                "  ① 显式传 timeout>=%d（已估算的长套件上限 %d 秒）；\n"
                "  ② 改用 run_shell_bg 后台跑，避免阻塞当前回合。"
                % (pick["kind"], est, est // _PER_SUITE_SECONDS,
                   _PER_SUITE_SECONDS, timeout, est, ceiling))
    cmd = list(pick["cmd"])
    head = "[验证] 命令：%s（cwd=%s；%s）" % (
        " ".join(cmd), base, pick["reason"])
    if est:
        head += "\n[验证] 预计耗时下限约 %s 秒（按套件数估算）。" % est
    try:
        r = subprocess.run(cmd, cwd=base, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8",
                           errors="replace")
    except FileNotFoundError:
        return head + "\n结果：**无法执行**（找不到可执行文件：%s）" % cmd[0]
    except subprocess.TimeoutExpired as e:
        part = ((e.stdout or "") if isinstance(e.stdout, str)
                else (e.stdout or b"").decode("utf-8", "replace"))[:1200]
        return (head + "\n结果：**超时**（>%ss，未完成；这不是通过）"
                % timeout + (("\n已产生的输出：\n" + part) if part else ""))
    except Exception as e:                                   # noqa: BLE001
        return head + "\n结果：**执行异常** %s: %s" % (type(e).__name__, e)
    out = (r.stdout or "") + (("\n" + r.stderr) if (r.stderr or "").strip()
                              else "")
    s = _summarize(pick["kind"], out)
    ok = r.returncode == 0
    # 非零退出但输出里没有 "N failed" 可解析（自定义跑法很常见）：至少记 1 个失败，
    # 不允许出现「结果失败但摘要失败 0」这种自相矛盾。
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


@tool("verify_change",
      "改完代码后跑项目的测试/校验命令并给出摘要（通过/失败/超时/无法执行 + "
      "关键失败行）。只认项目里显式声明的入口（pytest、package.json scripts.test、"
      "Makefile test、tests/run_quick.py）；target 可指定 pytest/npm/make/"
      "run_quick，默认 auto 选优先级最高的。超时如实标注未完成，绝不当通过。"
      "run_quick 这类目标会先按声明的套件数估算耗时：timeout 明显不够时提前"
      "拒绝并说明怎么跑（不会白等到超时）。",
      {"project": {"type": "string"},
       "target": {"type": "string"},
       "timeout": {"type": "integer"}},
      [])
def _verify_change_tool(project="", target="auto", timeout=DEFAULT_TIMEOUT):
    try:
        return run(project, target=target, timeout=timeout)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 验证失败：%s: %s" % (type(e).__name__, e)
