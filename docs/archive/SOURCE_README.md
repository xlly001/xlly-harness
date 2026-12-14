# XLLY (0.28.0) 源码包

## 这是什么
一个跨平台本地 Agent，纯 Python 实现，包名 **`xlly_harness`**。
它把大模型接到本机：能执行 shell、读写文件、联网、调用系统能力
（电量/WiFi/GPS/相机/短信/通知）、生成 Office 文档、做数据可视化，并带有
记忆、技能、专家团、事件、工作流、定时任务等能力。

平台：Android/Termux（原生起点）、Windows、Linux、macOS。
代码目录与数据目录分离：数据由 `XLLY_DATA` 决定（U 盘场景指向盘内 `data/`）。

> [2026-10-04 更正] 本文原先写「包名 xlly」「运行在 Android/Termux 上的手机 Agent」，
> 那是 2026-09 的状态。2026-10-02 包名已由 `xlly_agent` 更名为 `xlly_harness`，
> 并补齐了 Windows/Linux/macOS 适配层。

## 关键事实
- 语言：Python 3.9+（实测 3.14；U 盘便携运行时为 3.12）
- 无第三方硬依赖（可选依赖用于 Office/OCR/PDF/高级 TUI/Web）
- 版本：0.28.0

## 目录结构
xlly_harness/
  agent/       主循环、上下文治理、提示词、压缩
  agents/      子角色、编排、专家团
  llm/         模型客户端、provider、embeddings
  providers/   多 provider 链与故障转移
  tools/       全部工具实现（shell/文件/web/手机/Office/可视化/MCP...）
  storage/     记忆、会话、任务、向量、token 统计
  memory/      情节记忆、RAG
  skills/      技能库
  persona/     人格
  perception/  通知监听、文本分类
  events/      事件总线、触发器、动作
  scheduler/   定时任务
  workflow/    工作流引擎
  mcp/         MCP 协议客户端/服务端
  server/      HTTP 后端与路由
  web/         **[2026-10-04 已退役]** 原为 Web 界面 + static 资源；
               现在 static/、sw.js、server.py 均已删除，仅留 __init__.py
               作路径锚点。Web 界面统一到 ../xlly-saas（Vue 3 + Go 网关）
  cli/         命令行（repl、富文本渲染 rich/rich_advanced/color、菜单）
  boot/        守护进程、健康检查
  growth/      反思、技能孵化、任务队列
  safety/      安全分级与守卫
  trace/       轨迹记录、回放、diff
  config.py / config_loader.py  配置
  state.py    全局状态
  ui.py       终端配色与分页
  logger.py / cost.py / keys.py / history.py / vault.py

## 入口命令（pyproject.toml）
  xlly         交互式 CLI
  xlly-server  HTTP 后端（默认端口 8765）
  xlly-web     **别名到 server.app:main**（原指向已弃用的 web.server:start）；
               它起的仍是 HTTP 后端，**不是**网页。要开网页用 ../xlly-saas
  xlly-share   处理系统分享（已补回：share.py 按 client SDK 重新实现）
  xlly-sched   调度器前台
  xlly-daemon  守护进程
  xlly-send    向 agent 发消息（已补回：daemon.py cli_send 基于 client SDK 实现）
  xlly-mcp     MCP 服务

## 配置
运行时配置在 ~/.xlly_harness/config.toml（不在此包内，含 API key）。
本包只含代码，不含任何密钥。

## 给升级者的提示
1. 入口：xlly_harness/agent/loop.py 是主对话循环。
2. 工具注册：xlly_harness/tools/registry.py，核心常驻 + 按需解锁。
3. 提示词：xlly_harness/agent/prompt.py。
4. 富文本输出：xlly_harness/tools/styled.py + xlly_harness/cli/rich*.py。
5. **[2026-10-04 更正] 本文原先写「目前没有测试文件，改动后请自行验证」—— 不实。**
   仓库现有 `tests/` 下 **42 个 .py**，其中快组 16 个套件由 `run_tests.sh`
   （POSIX）或 `run_tests.bat`（Windows，二者共用同一份清单 `tests/run_quick.py`）驱动。
   改动后请至少跑一次快组：

   ```sh
   bash run_tests.sh          # Termux / Linux / macOS
   ```
   ```bat
   run_tests.bat              REM Windows
   ```

   基线（2026-10-04 实测，U 盘便携 3.12）：smoke 17/17、behavior 31/31、
   resume_journal 15/15，其余全绿；`api_robustness` / `ask_user*` / `live_tty`
   在条件不满足时按设计自跳过（不是失败）。

   顺带提醒：`tests/run_quick.py` 会解析 `run_tests.sh` 做清单漂移比对，
   两边不一致会告警 —— 加测试时记得两处都更新（或直接改 `run_quick.py`）。
6. [2026-09-28 修复记录] 本包分发时缺失 tools/__init__.py，导致
   `from ..tools import load_builtin`（server/app.py 等 10 处）ImportError、
   服务端启动即崩溃。已重建 tools/__init__.py：幂等 load_builtin()，
   逐模块 try-import，单模块失败不影响其余工具。已验证：39 模块全载、
   155 工具注册无重名、bootstrap 全流程跑通。
7. [2026-09-28 修复记录] pyproject.toml 中 xlly-share / xlly-send 两个入口
   指向的模块（xlly_harness/share.py、xlly_harness/daemon.py）未随本包分发，
   已注释并标记【废弃·待补】；补回模块后取消注释即可恢复 8 入口。
8. [2026-09-28 修复记录] 排查核心工具缺失：CORE_TOOLS 名单（25 个）中
   context_clean / context_compress 只有名字、无任何 @tool 注册点（原实现
   随打包缺失）。已在 tools/context_tools.py 按本模块风格补回，薄封装
   agent/context.py 的 clean() / compress()。已验证：25/25 核心工具注册、
   超长折叠 / 旧结果压缩 / 二次清理幂等 全部通过实测。
9. [2026-09-28 升级记录] P0-P2 十项升级，全部实测通过：
   - pyproject packages.find 开启 namespaces = true（此前 find_packages
     发现 0 个包，pip install 完全装不上）；
   - agent/loop.py 复用 llm/client.py 唯一 SSE 实现，删约 130 行重复，
     max_tokens 硬编码 8192 无视 MODEL_MAX_TOKENS 的 bug 一并消除；
   - 删除 smart_effort 死代码 4 处（config/config_loader/client/loop）与
     loop.py 尾部残留函数 sanitize_and_repair_output / detect_truncation；
   - server 可选 token 鉴权：config.toml 增加 [server] token = "xxx" 即启用，
     静态页与 /health 豁免，API 走 X-XLLY-Token 头 / Bearer / ?token=
     （SSE 回退）；当时的前端 common.js / app.js / events.html 已适配
     **[2026-11-15 更正：`?token=` 查询参数通道已于 2026-10-23 D4.4 删除
     （见 `server/app.py` 的 `_authorized`，:834-836；token 进 URL 会留在浏览器
     历史、Referer 与访问日志）；现只认 `X-XLLY-Token` 与 `Authorization: Bearer`
     两条头通道。上面「?token=（SSE 回退）」是 2026-09-28 的当时状态，留档不改写。]**
     **[2026-10-04]：那些页面已随「Web 只保留 saas 一套」删除，
     留档在 `<U盘根>/archive/retired-web/`；现在的 Web 是 xlly-saas。
     鉴权本身未变，只是消费方换成了 saas。**
   - 工具超时僵尸线程可观测：parallel_tools.zombie_threads()；
   - context_status 的 token 估算统一到 agent/context.est_tokens；
   - registry.py 尾部 4 个冗余 import 删除（统一由 load_builtin 加载）。
   补回缺失文件：xlly_harness/__init__.py（__version__，6 处引用）、
   xlly_harness/server/__init__.py（static_dir，静态页面必需）。
   实测：25/25 核心工具、鉴权 8 场景（401/200）、打包发现 25 包、
   bootstrap 自检 157 工具唯一性，全部通过。
10. [2026-09-28 修复记录] Windows 终端 REPL（xlly / python -m
   xlly_harness.cli.repl）输入失灵修复：select.select 不支持 Windows
   的 stdin（抛 OSError 被吞掉，表现为界面正常但打字无反应）。
   repl.py 两处非阻塞读入增加 nt 分支：后台线程阻塞读行 + 队列，
   语义与 Unix select 版等价。管道冒烟实测：输入被正确读取并处理。
   已知遗留：cli/tui_input.py 为零引用死模块（其 termios 依赖因此
   不影响运行）；网页版 TUI（app.html）文件未随本包分发，访问 404，
   服务横幅的 TUI 链接暂不可用。
   **[2026-10-04 更正]** 上面这条已经不再是「遗留」而是「既定状态」：
   整个 `web/static/`（含 app.html 及全部页面）已随「只保留 saas 一套 Web」
   删除，所以不是「文件未分发」，而是**这套前端不存在了**。同理，任何指向
   `*.html` 的链接都应视为失效；Web 入口只有 `../xlly-saas`。
