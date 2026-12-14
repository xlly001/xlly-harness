# -*- coding: utf-8 -*-
"""[D7.3] 分层守护：允许 DAG，禁止低层反向 import 高层；tools 禁引 cli/boot。

判据（满分开发计划 D7.3）：
  允许 DAG：cli/boot → client → server → agent → core → modes/arch → tools
            → storage/safety/platforms；
  `tools` 禁止 import `cli`/`boot`；
  tests/layering_test.py（AST，含函数内与类方法内的延迟 import）。

实现：AST 扫描 xlly_harness/**/*.py 的**所有** import/import-from 节点（含类方法、
函数内延迟 import），按模块路径归层，验证：
  1. 相对 import 按「文件所在包 + 点数」解析。2026-11-07 G3 修：此前
     `from ..agent.loop` 被拼成 `xlly_harness.<源包>.agent.loop`，方向检查对相对
     导入实际失明（只对 `from xlly_harness.x import y` 这类绝对导入生效）。
  2. 方向：高层可 import 低层；低层 import 高层 = 反向依赖。
  3. 存量反向依赖冻结为 `_FROZEN_REVERSE`：逐条登记「文件 → 目标顶层包」及条数，
     新增未登记条目、或实测条数超过登记条数 = 红；实测少于登记条数也红，要求同步
     下调，避免白名单只加不减、变成盲区存档。
未在分层清单内的模块（config/llm/capabilities 等）不判方向。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parent.parent
PKG = HARNESS / "xlly_harness"

#: 层序（数字越大越靠上）。boot 视为入口层（同 cli），tools 对其同样禁引。
#: core 2026-11-07 G3 纳入：它被 agent/server/cli 依赖，同时延迟调用 agent 与 cli。
_LAYERS = {
    "cli": 7, "boot": 7,
    "client": 6,
    "server": 5,
    "agent": 4,
    "core": 3,
    "modes": 3, "arch": 3,
    "tools": 2,
    "storage": 1, "safety": 1, "platforms": 1,
}
_TOOLS_FORBIDDEN = ("cli", "boot")

#: 冻结基线（2026-11-07 G3 实测）：35 种边 / 59 条，全部为存量欠账，清理另排期。
#: 其中 core 4 条：task_graph.py→agent 1、superagent_runtime.py→agent 1、
#: superagent_runtime.py→cli 1、output_truncator.py→cli 1；tools→cli/boot 共 12 条。
#: [2026-11-10] tools/timeout_guard.py→agent 已消除（长跑表下沉 tools.timeout_policy，
#: 同层取用）；新增登记 core/output_truncator.py→cli 1 条：它只延迟导入
#: `cli.widths` 的 `dw`/`tokens`（全仓唯一的显示宽度与转义序列事实源），
#: 不复制算法。彻底消除需把 widths 下沉到 utils，属独立重构，届时撤销此条。
_FROZEN_REVERSE = {
    ("xlly_harness/agent/loop.py", "boot"): 2,
    ("xlly_harness/agent/turn_io.py", "boot"): 1,
    ("xlly_harness/arch/base.py", "agent"): 2,
    ("xlly_harness/arch/frugal.py", "agent"): 1,
    ("xlly_harness/arch/plan_execute.py", "agent"): 1,
    ("xlly_harness/arch/reflexion.py", "agent"): 1,
    ("xlly_harness/core/output_truncator.py", "cli"): 1,
    ("xlly_harness/core/superagent_runtime.py", "agent"): 1,
    ("xlly_harness/core/superagent_runtime.py", "cli"): 1,
    ("xlly_harness/core/task_graph.py", "agent"): 1,
    ("xlly_harness/safety/double_confirm.py", "tools"): 1,
    ("xlly_harness/safety/gates.py", "modes"): 1,
    ("xlly_harness/safety/permission.py", "tools"): 1,
    ("xlly_harness/safety/preflight.py", "tools"): 3,
    ("xlly_harness/safety/self_guard.py", "boot"): 1,
    ("xlly_harness/server/app.py", "boot"): 6,
    ("xlly_harness/server/routes_admin.py", "cli"): 1,
    ("xlly_harness/server/routes_chat.py", "boot"): 1,
    ("xlly_harness/server/routes_mode.py", "client"): 2,
    ("xlly_harness/server/routes_status.py", "boot"): 1,
    ("xlly_harness/storage/task_checkpoint.py", "boot"): 1,
    ("xlly_harness/tools/context_tools.py", "agent"): 5,
    ("xlly_harness/tools/ctxcache_tools.py", "agent"): 1,
    ("xlly_harness/tools/dataviz.py", "cli"): 1,
    ("xlly_harness/tools/isolation_tools.py", "agent"): 1,
    ("xlly_harness/tools/media_picker.py", "cli"): 3,
    ("xlly_harness/tools/registry.py", "agent"): 4,
    ("xlly_harness/tools/registry.py", "modes"): 2,
    ("xlly_harness/tools/render_tool.py", "cli"): 1,
    ("xlly_harness/tools/resume_tools.py", "boot"): 5,
    ("xlly_harness/tools/styled.py", "cli"): 1,
    ("xlly_harness/tools/subagent.py", "agent"): 1,
    ("xlly_harness/tools/subagent_runner.py", "agent"): 1,
    ("xlly_harness/tools/tool_context.py", "agent"): 1,
    ("xlly_harness/tools/watchdog_tools.py", "boot"): 1,
}
_FROZEN_TOTAL = 59

fails = []
ok = True


def check(name: str, cond: bool, detail: str = ""):
    global ok
    print("  [%s] %s%s" % ("ok" if cond else "!!", name,
                           ("：" + detail) if detail else ""))
    if not cond:
        ok = False
        fails.append(name)


def layer_of(module: str) -> int:
    """模块名（xlly_harness.xxx.yyy）→ 层序；未归类返回 0（不判方向）。"""
    parts = module.split(".")
    if len(parts) >= 2 and parts[1] in _LAYERS:
        return _LAYERS[parts[1]]
    return 0


def _pkg_of(rel: str) -> str:
    """文件相对路径 → 包模块名（如 cli/tui_app.py → xlly_harness.cli.tui_app）。"""
    parts = rel.split("/")
    return "xlly_harness." + ".".join(parts[1:]).rsplit(".", 1)[0]


def resolve(rel: str, mod: str, level: int) -> str:
    """相对 import → 绝对模块名；level=0（绝对导入）原样返回 mod。"""
    if not level:
        return mod
    pkg = _pkg_of(rel).rsplit(".", 1)[0]      # 文件所在包
    for _ in range(level - 1):
        if "." in pkg:
            pkg = pkg.rsplit(".", 1)[0]
    return (pkg + ("." + mod if mod else "")).strip(".")


def collect_imports(tree: ast.AST):
    """收集 (module, level, lineno, in_function)；覆盖类方法与函数内延迟 import。"""
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            spans.append((node.lineno, getattr(node, "end_lineno", node.lineno)))

    def in_func(lineno: int) -> bool:
        return any(a <= lineno <= b for a, b in spans)

    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append((alias.name, 0, node.lineno, in_func(node.lineno)))
        elif isinstance(node, ast.ImportFrom):
            out.append((node.module or "", node.level, node.lineno,
                        in_func(node.lineno)))
    return out


def _locs(hits) -> str:
    return ",".join("L%d%s" % (ln, "内" if fn else "") for ln, fn in hits[:6])


def main() -> int:
    n_checked = 0
    observed = {}
    for py in sorted(PKG.rglob("*.py")):
        rel = py.relative_to(HARNESS).as_posix().replace("\\", "/")
        try:
            tree = ast.parse(py.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        n_checked += 1
        src_layer = layer_of(_pkg_of(rel))
        if not src_layer:
            continue
        for mod, level, lineno, in_func in collect_imports(tree):
            full = resolve(rel, mod, level)
            if not full.startswith("xlly_harness"):
                continue
            dst_layer = layer_of(full)
            if not dst_layer or src_layer >= dst_layer:
                continue
            key = (rel, full.split(".")[1])
            observed.setdefault(key, []).append((lineno, in_func))

    check("AST 扫描文件数", n_checked > 100, "检查 %d 个 .py" % n_checked)

    unknown, over, under, missing = [], [], [], []
    for key, hits in sorted(observed.items()):
        allowed = _FROZEN_REVERSE.get(key)
        label = "%s → %s" % key
        if allowed is None:
            unknown.append("%s %d 条（%s）" % (label, len(hits), _locs(hits)))
        elif len(hits) > allowed:
            over.append("%s 登记 %d / 实测 %d（%s）" % (
                label, allowed, len(hits), _locs(hits)))
        elif len(hits) < allowed:
            under.append("%s 登记 %d / 实测 %d" % (label, allowed, len(hits)))
    for key, allowed in sorted(_FROZEN_REVERSE.items()):
        if key not in observed:
            missing.append("%s 登记 %d / 实测 0" % ("%s → %s" % key, allowed))

    check("反向依赖未新增（未登记即红）", not unknown,
          "；".join(unknown[:6]) if unknown else "0 条新增")
    check("反向依赖未越界（条数只减不增）", not over,
          "；".join(over[:6]) if over else "0 条越界")
    check("白名单与实测条数一致（可下调不可虚挂）", not under and not missing,
          "；".join((under + missing)[:6]) if (under or missing) else "35 种全部命中")
    check("冻结基线条数", len(_FROZEN_REVERSE) == 35
          and sum(_FROZEN_REVERSE.values()) == _FROZEN_TOTAL,
          "%d 种 / %d 条（登记 %d 条）" % (
              len(_FROZEN_REVERSE), sum(_FROZEN_REVERSE.values()), _FROZEN_TOTAL))

    tools_hits = sum(len(v) for k, v in observed.items()
                     if k[0].startswith("xlly_harness/tools/")
                     and k[1] in _TOOLS_FORBIDDEN)
    check("tools 禁引 cli/boot（存量冻结 12 条）", tools_hits == 12,
          "实测 %d 条；新增即红" % tools_hits)

    print("\n%s（检查 %d 文件，反向依赖 %d 种 / %d 条）" % (
        "通过" if ok else "失败", n_checked, len(observed),
        sum(len(v) for v in observed.values())))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
