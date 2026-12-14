# XLLY Agent 项目规则

本文件是 XLLY 项目对 AI 的唯一入口，由 `xlly_harness/agent/project_rules.py` 在每次请求中自动加载。它只陈述代码可验证的事实；详细资料在 `docs/ai/`，旧 `HANDOFF`/历史文档不作为事实源。

## 1. 项目是什么

XLLY 是一个可移动的**分布式多系统 Agent**：
- **三个操控界面**：CLI、TUI、WebUI。
- **四个系统**：Windows、Linux、macOS、Android Termux。
- 一个本机 Agent 可以通过 `agents_lang` 与其他设备上的 Agent 通信、委托任务、编队协作和交接会话。

开发任何功能都必须先问三个问题：这个改动对三个界面是否一致？对四个平台是否可运行？对分布式场景是否保持可解释、可降级？

## 2. 硬约束

- **零第三方运行时依赖**：`pyproject.toml` 的 dependencies 为空；不要为核心路径引入新依赖。`runtime/` 只是可选便携运行时，不是源码依赖。
- **可选依赖纪律（唯一口子）**：加密 / 终端行编辑 / HTTP / 服务端传输 / 渲染这类「不该自己造的轮子」允许用第三方库，但必须满足：① 第三方 `import` **只写在函数体内**，模块顶层一个都不许有；② 一律经 `xlly_harness/optional_deps.py` 的 `available()/require()/explain()`，不要散写 `try: import`；③ 缺库必须**显式降级**到标准库实现并说明少了什么，不许崩、不许静默。`XLLY_NO_OPTIONAL=1` 强制模拟缺库，是验证降级路径的唯一开关，新增代码两条路径都要有测试。
- **平台适配集中**：业务代码不直接判断 `platform.system()`；使用 `xlly_harness.platforms` 的适配器。无法识别平台时必须明确报错，不准回退到 POSIX 硬跑。
- **三界面共享核心**：CLI/TUI/WebUI 通过服务端 `/v1/*` 进入 `server/routes_*`，不要在三套界面各自复制业务逻辑。
- **分布式默认关闭**：`discovery=off`、`ARCH_FLEET_PEERS` 为空时 fleet 不可用、远端目标步数默认 0。文档不能把未开启的能力写成默认可用。
- **数据根隔离**：数据根由 `config.py` 的 `XLLY_DATA`/`XLLY_ROOT`/便携 `data/`/测试根规则决定；不要写死 `~/.xlly_harness`。
- **禁止把 secrets 写进文档、日志或提交**：`data/secrets.toml` 与 `*.db` 当前**未被 Git 跟踪**（由 `.gitignore` 排除，2026-11-08 复核）；它们仍在盘上，属本地敏感文件，不要读取、复制或提交其内容。【已更正：旧表述称"仍有被跟踪的 `data/secrets.toml` 和数据库文件"，与 `git ls-files` 结果不符】
- **文档生成优先**：数量、路由、工具、平台、协议等易漂移事实由 `scripts/gen_ai_docs.py` 生成；手写文档引用事实，不另抄一份。

## 3. 源码地图

```text
xlly_harness/
  boot/        bootstrap、daemon、health、resume
  server/      app.py + routes_*（182 条去重路由；旧记 150 条入口 / 149 条去重）
  client/      HTTP/SSE 客户端
  agent/       loop、text_signals、prompt、context、compact、turn snapshot
  modes/       plan/team/goal 等模式（能不能写、是否审批）
  arch/        react/plan_execute/.../fleet 等推理架构
  tools/       registry + 200+ 工具实现（唯一 604 个 @tool 名）
  storage/     sessions/history/jobs/tasks/checkpoints/token stats
  safety/      permission、sentinel、sandbox、preflight
  agents/      team、autopilot、engine lock
  agents_lang/ 设备间协议、名册、TLS、发现、编队、handoff
  goal_mode/   目标状态机、证据、账本、沙箱
  platforms/   win/linux/macos/termux 适配器
  cli/         CLI/TUI/fcli/wui 与渲染
  web/static   WebUI 静态资源（历史实现，需以实际入口为准）
  webapp/      可选 FastAPI Web 后端
  web/         旧 stdlib Web 服务（已弃用）
```

## 4. 三个界面的事实

- **CLI**：`xlly`、`xlly run`、`xlly sessions`、`xlly switch`、`xlly-fcli`；`XLLY_UI=repl|fcli|wui` 可显式选界面。默认入口 `xlly_harness.cli.repl:main`。
- **TUI**：实际入口是 `xlly.bat tui` / `xlly.sh tui` 或 `python -m xlly_harness.cli.tui_app`；`cli/entry.py` 和 `boot/bootstrap.py` 都支持 `tui`，`xlly tui` 会启动全屏 TUI v2。v2 不可用时回退 `tui_native2`；`tui_advanced`、`tui_textual` 属于遗留实验。
- **WebUI**：`xlly_web.bat` 当前拉起仓库外的 `xlly-saas`（Vue + Go 网关，默认 8780）。仓库内 `web/static`、可选 FastAPI `webapp`、旧 `web/server.py` 是三套历史/回退实现；改 WebUI 前先确认实际入口，不要把内部静态页误称为唯一官方 WebUI。

## 5. 四个平台的事实

`platforms/__init__.py` 的注册表恰好四项：

| key | 适配器要点 |
|---|---|
| `win` | `cmd.exe /c`；`DETACHED_PROCESS`/`CREATE_NEW_PROCESS_GROUP`；`OpenProcess` 探活；`taskkill /T /F`；优先 winpython |
| `linux` | bash；`setsid`/`start_new_session`；`xdg-open`/`gio` |
| `macos` | bash；无 `setsid`，用 `nohup &`；`open`；TCC 权限自检 |
| `termux` | bash；`termux-wake-lock`；`setsid`；`termux-open`/`am start` |

平台无法识别时 `UnsupportedPlatformError`；业务层必须优雅报错，不写平台命令字面量。

## 6. 分布式 Agent 事实

- 协议：`agents_lang/protocol.py`，`PROTO="xlly.agents.lang/1"`。
- 消息 kind：`hello`、`ping`、`status`、`notify`、`task`、`reply`、`progress`、`cancel`、`handoff`。
- 正文上限 64 KB；信封上限 256 KB；HMAC-SHA256 签名；群口令和 per-peer 子口令；TLS 证书指纹校验。
- 入口：`/v1/agents/lang/*`；远程默认只允许这些口，其他 API 要 token/回环。
- 默认关闭：`discovery=off`、`ARCH_FLEET_PEERS=""`、`GOAL_REMOTE_STEPS=0`；fleet 有效回应不足会如实降级为本机单跑。
- 相关工具：`peer_*`、`devices_*`、`pc_*`、`parallel_subagents`；相关测试：`agents_lang_*`、`fleet_view`、`arch_fleet`、`dual_health`、`health_cross_device`。

## 7. 常用命令

```bash
# CLI
xlly
xlly run -p "解释这个仓库的构建流程"
xlly sessions --json

# TUI
python -m xlly_harness.cli.tui_app
python tests/tui_app_test.py
python tests/tui_render_test.py
python scripts/tui_pty_smoke.py

# 服务端
python run_server.py                 # 默认 127.0.0.1:8765

# 回归
python tests/run_quick.py            # 快组
python tests/run_quick.py --full     # 追加真实模型（慢、花钱）
python tests/run_quick.py --strict   # 清单漂移即失败
```

测试使用隔离数据根；不要直接往真实 `data/` 写测试数据。

## 8. 改代码前的检查顺序

1. 读代码和相关测试，不凭旧文档/旧 HANDOFF 推断。
2. 判断是否同时影响 CLI/TUI/WebUI、四个平台或分布式链路。
3. 先改核心层，界面层只做展示/交互；不要复制业务逻辑。
4. 平台差异放进 `platforms/`；分布式差异遵循 `agents_lang` 协议与默认关闭约定。
5. 加最小回归测试；Windows 路径、编码、引号、进程组是历史高发区。
6. 改了路由/工具/配置/协议/套件后运行 `python scripts/gen_ai_docs.py --write`。

## 9. AI 文档规则

- 本文件 ≤12,000 字符；详细内容按主题放 `docs/ai/`、`docs/contracts/`、`docs/guides/`、`docs/design/`、`docs/releases/`，索引见 `docs/README.md`，不要无限扩张。
- `docs/ai/FACTS.md`、`docs/ai/API.md`、`docs/reference/TOOLS-INVENTORY.md` 是生成文件，禁止手改。
- 旧 `HANDOFF.md`、`HANDOFF-*`、`.bak-*` 已归档到 `docs/archive/`；不要让它们重新成为事实源。
- 文档必须同时覆盖三界面、四平台、分布式；缺任何一项都视为不完整。
- 安全现状（2026-10-23 D4 后）：262 条敏感项已移出 Git 索引、`secret_scan` 0 命中；历史提交仍含旧数据、密钥轮换未执行——这两项才是当前安全待办，不是"仍跟踪 secrets"。