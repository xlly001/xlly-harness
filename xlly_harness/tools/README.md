# `xlly_harness/tools` —— 工具实现 + 注册表 + 工具执行唯一出口

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：**全部内置能力（557 个工具 / 121 个模块）的实现与注册**，并提供唯一的工具执行出口 `registry.execute()`。
边界：不做 agent 控制流、不做 UI、不做持久化；权限/模式判定委托给 `safety/` 与 `modes/`，但**闸门挂在 execute 上**。

## 关键文件（121 个模块，本表列主要 12 个）

| 文件 | 行数 | 作用 |
|---|---|---|
| `registry.py` | 929 | 注册表本体：`TOOLS/TOOL_MAP`（`:8-9`）、`@tool`（`:242`）、`CORE_TOOLS`（`:63`）、权限闸门 `:609`、模式闸门 `:664`、**`execute()` `:783`**、热加载 `:859-928` |
| `record.py` | 842 | 录屏/录制类工具 |
| `pc_bootstrap.py` | 801 | PC 初始化引导 |
| `self_repair_mode.py` | 795 | 自修复模式 |
| `sandbox.py` | 764 | 工具级沙箱校验（opt-in） |
| `uia.py` | 758 | Windows UIA 自动化 |
| `shell.py` | 700 | shell 执行（`_exec_auto` `:426` 160 行） |
| `linux/desktop.py` | 670 | Linux 桌面工具（平台子包自动加载） |
| `browser_cdp.py` | 664 | CDP 浏览器控制 |
| `devkit.py` | 628 | 开发辅助（TODO 扫描等模板） |
| `__init__.py` | 184 | `load_builtin()` / `ensure_loaded()` / 目录扫描（`:39-83`） |
| `capabilities/` | 子包 | 按需工具模块（`*/tools.py`、`*_tools.py` 自动扫描） |

## 入口与数据流

- 注册：`@tool(name=...)` 装饰器 → `registry.TOOL_MAP`/`TOOLS`；`load_builtin()`（`__init__.py:86`）扫描 `tools/*.py` + `capabilities/**/*tools.py` + `tools/` 下任意子包（`:72-83`）。
- 加载方：`server/app.py:1244`、`mcp/server.py`、`boot/health.py`、`scheduler/runner.py`、`growth/queue.py` 等 10 处；`ensure_loaded()` 是"真要发工具请求那一轮"的唯一等待点（`__init__.py:156-184`）。
- 执行方（实测）：`agent/parallel_tools.py:123`、`agents/orchestrator.py:295`、`scheduler/runner.py:37`、`events/actions.py:14`、`mcp/server.py:92`、`server/routes_status.py:170` —— 6 条路径都汇到 `registry.execute()`。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`quiet` 68（延迟 36）、`config` 38（延迟 24）、`utils` 18、`state` 16、`memory` 14（全延迟）、`config_loader` 13（全延迟）。
- 入：`server` 31、`cli` 21、`agent` 12、`mcp` 5、`safety` 5、`capabilities` 5、`hotload` 4、`boot` 4。

## 相关测试（tests/）

`permission_gate_test.py`、`tool_schema_lean_test.py`、`tool_timeout_test.py`、`shell_quote_test.py`、`shell_dialect_test.py`、`no_new_deps_test.py`、`atomic_write_test.py`、`shell_auto_test.py`、`behavior_test.py`、`subagent_parity_test.py`、`failure_loop_e2e_test.py`、`import_all_modules_test.py`。

## 坑 / 注意事项（带 file:line）

- **registry.py 是 929 行 / 38 个顶层函数 / 12 类职责的上帝模块**，且是 6 条执行路径的公共承重墙：任何改动风险面覆盖 CLI/子 agent/专家团/定时任务/MCP/Web。
- **反向依赖 cli（6 处，全部函数体内延迟 import）**：`render_tool.py:19`、`dataviz.py:190`、`styled.py:65`、`media_picker.py:56/101/152` → `compileall`/`load_builtin`/健康检查全看不见，headless 复用 `tools` 会 ImportError。
- **加载失败仍会静默**：`__init__.py:124-127` 把失败模块写进 `failed` 字典 + stderr，但 `boot/health.py:137-161` 只查重名、不读 `failed` → 能力可能静默消失而体检全绿。
- 工具数量口径：以 `docs/ai/TOOLS.md` §3 为唯一推导处（`docs/reference/TOOLS-INVENTORY.md` 生成口径 604 = 593 装饰器 + 11 动态别名，与运行时 `TOOL_MAP` 一致；`manifest.json` 604 条，core 33 / extended 571）。本文件只引用，不平行维护同一批计数；旧记录「599 / 588」为 C3 批之前的快照。
- `CORE_TOOLS` 33 个手写白名单（`registry.py:63`）决定常驻 schema；改它会影响 token 成本与子 agent 可用性。
- 热加载/快照接口（`:859-928`）被 plugin/hotload 使用，改签名要全仓 grep。

## 维护提示

- 新工具 = `tools/`（或 `capabilities/`）下新建模块 + `@tool`（自动扫描，无需改注册表）；**不要在函数体内 import `cli`**。
- 改 `execute()`/闸门：跑 `permission_gate_test.py`、`behavior_test.py`、`failure_loop_e2e_test.py`。
- `load_builtin()` 必须保持幂等（多处调用、渐进加载并发保护在 `__init__.py:31-33/105-108`）。
