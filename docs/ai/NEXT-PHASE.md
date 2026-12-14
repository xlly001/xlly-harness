# XLLY 下一阶段路线图（0.34 → 0.37）

> 文档状态：历史路线图快照（0.33 基线，2026-10-20）；现行计划见
> `docs/满分开发计划-1.0-2026-10-25.md`，当前版本见根 `README.md`。
<!-- snapshot -->

> 事实来源：对 `xlly-harness`（本仓库根）的代码审计。**不引用 HANDOFF / README / 旧 docs**。
> 审计基线：`pyproject.toml` 版本 `0.33.0`；分支 `feature/uia-recording`；HEAD `54d6c9efa`（2026-10-20）。
> 本文只回答「下一阶段做什么、怎么验收」。文末附可复核命令，数字均可当场重算。

---

## 0. 项目初衷与审计基线

XLLY 是**可移动的分布式多系统 Agent**。三个初衷贯穿所有里程碑，任何一项退化都算路线图失败：

1. **三个操控界面**：CLI（行式命令 + `xlly run`）、TUI（全屏交互）、WebUI（浏览器工作台）。
2. **四个系统**：Windows、Linux、macOS、Android Termux，同一套核心、四个适配器。
3. **分布式多系统 Agent**：本机 Agent 通过 `agents_lang` 与其他设备通信、委托任务、编队协作、交接会话。

### 0.1 代码实测基线

| 事实 | 实测值 | 代码出处 |
|---|---|---|
| 服务端唯一 `/v1` 路由 | **149** 条 | `scripts/gen_ai_docs.py` 的 `routes()`（`server/app.py` 的 `do_GET/do_POST`） |
| 工具装饰器 / 唯一工具名 | **546 / 546** | `@tool(...)` AST 扫描 |
| 回归套件登记 | **188 快组 + 5 全量 = 193** | `tests/run_quick.py` 的 `QUICK`/`FULL` |
| 平台适配器 | **4**（win/linux/macos/termux） | `platforms/__init__.py` 的 `_REGISTRY` |
| 分布式协议 | `xlly.agents.lang/1`，9 种 kind | `agents_lang/protocol.py` |
| Git 跟踪文件 | **4449**：`runtime/` 2804、`__pycache__` 1524、`data/` 18、`.bak` 1 | `git ls-files` |
| 被跟踪的密钥/数据 | `data/secrets.toml`（225 B）与 4 个 SQLite 库及 WAL | `git ls-files data`；首次提交 `81f5ada2a` |
| CI 实际覆盖 | 仅 ubuntu-latest + py3.11 的 eval 静态层 + smoke | `.github/workflows/ci.yml`（522 B） |
| TUI v2 体量 | `tui_app.py` 1869 行 + `tui_loop.py` 5593 行；旧版 `tui_native2.py` 817 行 | `xlly_harness/cli/` |
| WebUI 实现数量 | 4 套并存的代码路径（SaaS、server/app+static、webapp、web/server） | 见 §2.2 |

> 口径提醒：旧文档常写「182 套件」，当前代码实测是 **193**（188+5）。0.37 起必须由脚本生成计数，禁止手写数字。

### 0.2 分布式默认关闭项（现状，不能写成默认可用）

`discovery=off`、`AGENTS_LANG_PULL=False`、`AGENTS_LANG_RATE_LIMIT_PER_MIN=0`、
`AGENTS_LANG_AUDIT=False`、`ARCH_FLEET_PEERS=""`（空=fleet 不可用）、
`ARCH_UNION_DISTRIBUTE=0`、`GOAL_REMOTE_STEPS=0`。本路线图不改变这些默认值；要开启必须显式配置并在交付物里标注「默认关」。

### 0.3 总原则

- **先安全、后界面、再平台、最后发布**。0.34 不通过，0.35/0.36/0.37 不启动。
- 三界面只允许共享 `client/api.py` → `/v1/*` → `server/routes_*` 这一条数据通路，不复制业务逻辑。
- 平台差异只进 `platforms/<平台>/`，业务层不出现平台命令字面量。
- 每个工作项必须有「命令 + 退出码/产物」级验收，禁止「应该可以」。

---

## 1. 0.34 可信基线 + 分布式核心加固

### 1.1 目标

把仓库从「能跑」变成「可交给别人验证」：敏感文件出库并轮换、设备身份与加密链路可验证、分布式能力有跨系统证据。版本升到 `0.34.0`（`pyproject.toml` 与 `cli/tui_app.py` 的 `VERSION` 同步）。

### 1.2 工作项

**A. 安全仓库收口（P0）**

1. 对已跟踪的 `data/secrets.toml`、`data/*.db*`、`runtime/`、`__pycache__/` 执行 `git rm --cached`；`.gitignore` 补齐 `data/`、`backups/`、`*.db-wal`、`*.db-shm`（现有规则只忽略未跟踪文件，对已跟踪的 4449 项无效，且 `data/` 完全未忽略）。
2. **轮换**所有曾进入 `data/secrets.toml` 的模型 Key / 群口令；轮换在仓库外完成，证据只记录「已轮换 + 时间 + 用于哪些设备」，不落任何密钥片段。
3. 历史清理二选一并在交付物写明：`git filter-repo --path data --path runtime --invert-paths` 重写，或新基线仓库 + 保留旧库只读归档。重写后校验 `git log --all -- data/secrets.toml` 为空。
4. 密钥权限：POSIX 继续 `chmod 600`（`config_loader.py`），Windows 增加 ACL 收口（当前 `chmod` 在 Windows 是空操作）；`data/backups/` 默认不打包进便携包。

**B. 设备身份 / per-peer secret / TLS 指纹**

1. **设备身份**：新增持久化 `device_id`（数据根下的独立文件），不随主机名/IP 变化；`hello`、`status` 的 `extra` 与 `/fleet` 展示都带 `device_id`。
2. **per-peer secret**：现有 `registry.upsert(secret=...)`/`set_secret` 基础上补「生成、轮换、吊销」命令；握手失败提示明确区分「口令不匹配」与「不在名册」。
3. **TLS 固定指纹**：现有能力是 peer 配 `scheme=https` + `ca` 指向 PEM（`transport._tls_context`，`verify_mode=CERT_REQUIRED`、`check_hostname=False`）。0.34 补：
   - 证书 **SPKI SHA-256 指纹**计算与展示（`/fleet`、`/agents peers` 输出），配置可只写指纹；
   - 自签证书生成器（stdlib `ssl`/`cryptography` 不可用，用 openssl 或纯标准库封装脚本，随包可选）；
   - 指纹不一致时 fail-closed 且给出「期望/实际」两行；
   - 群口令仍只做 HMAC，不替代 per-peer 身份。
4. 审计开关默认保持关；打开后仍遵守「正文只存 SHA-1 前 8 位 + 长度」（`agents_lang/guard.py`）。

**C. 发现 / 编队 / caps 路由 / pull 队列 / handoff**

1. **发现**：保持 `off` 默认；`broadcast` 模式当前是明文无秘密信标（`discovery.py`，UDP 8766、间隔 15s、TTL 60s）。0.34 至少做到：发现条目永远不覆盖手填配置、TTL 过期只清 discovered、Windows 防火墙提示写进输出；是否给信标加签名由实测风险决定，不默认开。
2. **编队**：`ARCH_FLEET_PEERS` 空时明确报「编队不可用」，非空时按 `ARCH_FLEET_MIN_RESPONSES=2` 不足即如实降级本机单跑；`/fleet` 一屏增加 device_id、caps 新鲜度、队列计数。
3. **caps 路由**：`router.rank_peers` 仍是「建议不是命令」。0.34 把它接到任务派活建议（`peer_task` 调用前展示排名），但最终目标必须显式指定；`ARCH_UNION_DISTRIBUTE` 保持默认 0。
4. **pull 队列**：lease 600s、attempts 3、done keep 200 与 `/v1/agents/lang/queue` 已存在；0.34 补齐队列健康指标（过期、重投、failed）到 `/fleet` 与 CLI，并加「租约回收不会重复执行」回归。
5. **handoff**：包体上限（40 条消息 / 2000 字/条 / 10 个任务 / summary 2000 字 / 128KB）已硬校验；接收默认保存为独立分支，接入当前会话必须显式给包 ID。0.34 只做可发现性与回归，不改默认。

**D. 跨系统测试矩阵**

1. 建一张「能力 × 系统」矩阵：`{协议签名, TLS 指纹, 发现, caps, pull, handoff, fleet}` × `{win, linux, macos, termux}`。
2. 每个格子必须标注 **real**（真实设备/真实进程）或 **simulated**（本机回环/假适配器），并给出证据路径；沿用现有测试的「拿不到就如实说」口径。
3. 现有可复用资产：`agents_lang_test.py`、`_reliable`、`_caps`、`_tls`、`_discovery`、`_handoff`、`fleet_view_test.py`、`arch_fleet_test.py`、`dual_health_test.py`、`health_cross_device_test.py`、`adb_discovery_test.py`。0.34 把它们编入 CI 矩阵（至少 ubuntu + windows），Termux/macOS 用真机清单。

### 1.3 验收标准

- `git ls-files | grep -E '^(data/|runtime/)'` 输出为空；`git ls-files | grep -c __pycache__` 为 0；`data/backups/` 不在版本库。
- 历史检查：`git log --all -- data/secrets.toml` 无输出（或旧库已物理隔离并注明位置）。
- 身份：同一数据根重启两次，`/v1/agents/lang/hello` 返回的 `device_id` 一致；删数据根后重新生成且不与旧值重复。
- 加密：错误 per-peer secret → 401 且原因可读；正确 secret → 200。TLS 错误指纹 → 拒绝且不降级明文；正确指纹 → 200。两条都有自动化测试。
- 分布式：`discovery=off` 时无监听端口；`broadcast` 下手填 peer 不被覆盖；`ARCH_FLEET_PEERS=""` 时 `/arch fleet` 明确报不可用；`ARCH_FLEET_MIN_RESPONSES` 不足时报告写「本机单跑」。
- 默认行为不变：不配置任何新开关时，`run_quick.py` 全绿，且 `react` 架构、默认关闭项与 0.33 一致。
- 矩阵表每格有 real/simulated 标记与执行记录，无空格、无「推断通过」。

### 1.4 风险与依赖

- 历史重写会打断所有克隆；需冻结窗口 + 通知全部设备重新拉取；旧密钥必须假设已泄露并轮换（不能只删历史）。
- 轮换会同时使云端、手机、U 盘三处失效，必须先在本地生成新值、再逐设备分发，最后删旧值。
- macOS/Termux 真机不一定随时可用；矩阵允许 simulated 占位，但必须标明，不能拿 Linux 结果冒充。
- 依赖：无前置里程碑；阻塞 0.35/0.36/0.37。

---

## 2. 0.35 UI 收敛

### 2.1 目标

三个界面**入口唯一、契约唯一、实现可解释**：同一份 `/v1` 契约服务 CLI/TUI/WebUI；WebUI 只保留一个官方入口；TUI 从 5593 行单文件拆成可维护模块。版本 `0.35.0`。

### 2.2 现状（代码审计）

- **共享契约**：`client/api.py` 被 repl/fcli/tui_loop/wui 共用；`server/app.py` 149 条唯一路由；非回环默认只放行 `/v1/agents/lang/*`（`_remote_allowed`），其余需 `[server].token` 或 `XLLY_REMOTE_API=1`；跨源 CORS 默认一个头都不发。
- **WebUI 四套并存**：
  1. `xlly-saas`（仓库外的同级目录，Vue+Go 网关，默认 8780，`xlly_web.bat/sh` 当前指向它）；
  2. `server/app.py` + `web/static`（8765，仍是可服务页面：`index.html` 19 KB、`app.js` 35 KB 就在盘上）；
  3. `webapp/`（FastAPI，8766，便携运行时 `runtime/py-libs` **没有** fastapi/uvicorn，实际起不来）；
  4. `web/server.py`（自述已弃用，但仍保留 43 条 `/api/*` 旧实现）。
  代码注释与盘上文件互相矛盾（多处写「web/static 已删除」，实际存在），这是 0.35 要消除的第一类风险。
- **TUI**：`xlly.bat :tui` 优先 `tui_app`，失败回退 `tui_native2`；`xlly.sh do_tui` 同样；但 `xlly_tui.bat` 实际走 `bootstrap`（Windows 上 `pick_program()` 固定返回 repl），`xlly_tui.sh` 固定 `XLLY_UI=repl` 走行式界面——名字叫 TUI，行为不是 TUI。
- **入口选择**：`boot/bootstrap.py` 的 `pick_program()` 只认 `repl|fcli|wui`，不认识 `tui`，与 `xlly tui` 是两个体系。

### 2.3 工作项

1. **入口矩阵**：产出一张「界面 × 四系统 × 入口文件 × 回退行为」表并自动化测试（启动器文本守卫 + 实跑透传）。统一为：CLI=`xlly`/`xlly run`/`xlly-fcli`；TUI=`xlly tui`（v2）；Web=`xlly web`（官方 SaaS）；遗留 `XLLY_TUI=legacy` 仅在 0.35 保留一个版本，`tui_native2/wui/tui_advanced` 标记 legacy 并给移除日期。
2. **`/v1` 契约收口**：把 `tui_loop.py` 里直接调用的私有 `client._req("/v1/...")`（如 `/v1/status`、`/v1/plan/pending`、`/v1/tasks`、`/v1/queue`、`/v1/chat/ask`）提升为 `XllyClient` 公共方法；三界面禁止绕过 client 直连 HTTP。
3. **契约测试**：以 `scripts/gen_ai_docs.py` 的 149 条路由清单为准，生成「路由 → 至少一个客户端调用/测试」覆盖表；对 CLI、TUI、Web 三条路径做同一请求的响应字段一致性断言；错误体（401/403/413/500）形状统一。
4. **WebUI 收敛**：官方入口只留 `xlly-saas`；`server/app.py` 8765 降级为「API + /health + 设备互联」并去掉静态页服务（或明确标注回退阈值），`web/static`、`webapp/`、`web/server.py` 归档到 `_archive/` 并在文档/注释同步；`xlly web` 在 SaaS 缺失时给一条可操作错误，不静默开旧界面；SaaS 侧 `tests/api-contract.mjs`、`route-coverage.mjs` 纳入本仓库 CI 的跨仓契约检查。
5. **TUI 拆模块**：`tui_loop.py`（5593 行）拆为 `terminal/`（msvcrt/termios、尺寸、备用屏）、`input/`（lineedit、leader 键、补全）、`app/`（状态机、对话框）、`bridge/`（client.chat + SSE 事件队列）、`commands/`；`tui_app.py` 保留纯渲染；拆分以现有 `tui_render_test.py`、`tui_app_test.py` 零回归为前提。
6. **共享视觉/行为**：CLI 与 TUI 共用 `ui_spec.py`/`body_render.py`/`tool_render.py`；键位、颜色档位、真彩降级只在 `ui_spec` 定义一次。

### 2.4 验收标准

- 入口矩阵自动化：`xlly cli|tui|web` 在 Windows/Linux 至少各实跑一次；`xlly_tui.bat/sh` 不再指向行式 REPL 或改名为 `xlly_advanced_cli`。
- 契约：149 条路由有覆盖表；三界面同一 `/v1/status`、`/v1/sessions`、`/v1/chat` 请求返回字段一致；无 UI 代码含硬编码 `/v1` 字符串（除 client 层）。
- WebUI：仓库内只剩一个可启动的官方前端配置；8765 不再返回 `web/static/index.html`；删掉/归档的实现在代码与注释中零矛盾；`xlly web` 无 SaaS 时报错含确切安装路径。
- TUI：`tui_loop.py` 单文件 ≤800 行；`tui_app_test.py`/`tui_render_test.py` 全绿；`scripts/tui_pty_smoke.py` 在 Windows 真 PTY 下通过（无 Node 时如实 SKIP）；`XLLY_TUI=legacy` 回退有测试。
- 版本：`pyproject.toml`、`cli/tui_app.py` 版本号一致为 `0.35.0`。

### 2.5 风险与依赖

- 拆分 `tui_loop.py` 是高风险重构，必须「先搬后改」，每步跑渲染/交互测试。
- SaaS 在仓库外，跨仓契约检查需要固定 gateway 版本；不能把 SaaS 的缺失当成仓库内可修问题。
- 去掉 8765 静态页会影响仍在用旧书签的用户，需要迁移说明 + 明确的 `/` 跳转提示。
- 依赖：0.34 的 `/v1` 与鉴权口径稳定后再动契约。

---

## 3. 0.36 四系统平台对齐

### 3.1 目标

四个适配器从「有实现」到「有矩阵、有证据」：启动/重启、进程探活/结束、权限、后台脱离、打开路径五项能力在四系统上行为可解释、失败可读。版本 `0.36.0`。

### 3.2 现状（代码审计）

`platforms/base.py` 已收口：`get_root_path`/`get_agent_dir`/`get_libs_dir`/`get_port`、
`env_for_child`、`start_background_process`、`spawn_restart`、`ensure_launcher`、`process_alive`、`kill_process`、`open_path`，以及默认空的 `acquire_wake_lock`/`release_wake_lock`/`check_permissions`。

| 能力 | win | linux | macos | termux |
|---|---|---|---|---|
| shell | cmd.exe | bash | bash | bash |
| 后台脱离 | `DETACHED_PROCESS` + `CREATE_NEW_PROCESS_GROUP` | `start_new_session` + `setsid nohup` | `nohup &`（无 setsid） | `setsid` + `nohup` |
| 探活/结束 | `OpenProcess` + `taskkill /T /F` | 信号探活 + SIGTERM→SIGKILL | 同 posix | 同 posix |
| 打开路径 | `start` | `xdg-open`/`gio` | `open` | `termux-open`/`am start` |
| 防休眠 | 无 | 无 | 无 | `termux-wake-lock` |
| 权限自检 | 无 | 无 | TCC 辅助功能（屏幕录制只给指引） | 无 |
| 重启脚本 | 物化 `restart_launcher.bat` | `.sh` | `.sh` | `.sh` |

缺口：Windows 没有 ACL/密钥权限检查；macOS 屏幕录制无法自动探测；Termux 没有存储权限检查；四系统均无「真实机器」CI 证据。

### 3.3 工作项

1. **能力矩阵生成**：从适配器反射生成「平台 × 能力 × 支持/不支持/需授权」表，放进生成文档，禁止手写漂移。
2. **启动 / 重启**：统一走 `spawn_restart` → `ensure_launcher` → `restart_argv`；为四平台各加「起服务→重启→旧进程消失→新进程接管端口」的集成测试（无真机用注入 fake 适配器）。
3. **进程与端口**：`process_alive` 严禁 `os.kill(pid, 0)`（Windows 会变成击杀）；补「杀进程树无残留」「端口释放后 2s 内可重绑」回归。
4. **权限**：
   - Windows：`data/` 与 `secrets.toml` 的 ACL（仅当前用户）、管理员权限探测；
   - macOS：TCC 自检输出到 `/doctor`；屏幕录制仍只给指引，不假装已授权；
   - Termux：`termux-setup-storage`/`termux-wake-lock` 可用性探测与提示；
   - Linux：无额外授权，但检查 `XDG_RUNTIME_DIR` 等启动环境缺省。
5. **真实 / 模拟测试双轨**：
   - simulated：`scripts/verify_crossplat.py` 现有 9 个环境变量用例（TERM 空/dumb、NO_COLOR、XLLY_UI 等）扩展成适配器矩阵单测；所有「模拟」必须打印 `platform=<假装值> real=false`。
   - real：四台宿主各跑一遍 `python -m xlly_harness.boot.bootstrap --portable-info` + 一次安全重启；Termux/macOS 记录设备型号、系统版本、证据文件路径。
6. **启动器一致性**：`entry/run_{windows,linux,macos,termux}` 与 `xlly.bat`/`xlly.sh` 的解释器发现顺序、`XLLY_DATA` 指向、`PYTHONPATH` 组装必须一致；`scripts/check_portable.py`、`launcher_cli_test.py` 纳入必跑。
7. **不可识别平台**：保持 `UnsupportedPlatformError` 明确报错，绝不回落 POSIX 硬跑；补一条测试：伪造 `sys.platform` 未知时抛错且信息含「只覆盖四类」。

### 3.4 验收标准

- 能力矩阵表由脚本生成，与四份 `adapter.py` 实际方法一致；CI 中 `--check` 通过。
- 四平台（或真机证据）各有一份 `bootstrap --portable-info` + 重启记录；无真机的格子明确标 simulated 及原因。
- Windows：secrets/data ACL 生效（其他本地用户不可读）；Termux：wake lock 前后 `termux-wake-lock` 状态可查；macOS：TCC 探测不弹窗。
- 进程：重复 3 次「杀进程树 → 重启」，无孤儿进程、端口无占用残留。
- 未知平台：测试断言抛 `UnsupportedPlatformError`，且无任何 POSIX 命令被执行。
- 版本：`0.36.0`。

### 3.5 风险与依赖

- macOS runner 在 CI 可跑但 TCC 无法在无头环境验证；Termux 无托管 CI，只能真机清单。
- Windows ACL 与 U 盘 exFAT/FAT32 不兼容：便携场景下需检测文件系统并降级为「提示 + 不落盘敏感文件」。
- 依赖：0.34 的 secrets 收口必须先完成，否则 ACL 只是给已泄露文件上锁。

---

## 4. 0.37 质量发布

### 4.1 目标

把前三个里程碑变成可重复、可发布的流水线：CI 覆盖全量套件、TUI/PTY 有门禁、文档由代码生成、便携包可复现。版本 `0.37.0`。

### 4.2 工作项

1. **CI 全量回归**：
   - 当前 `.github/workflows/ci.yml` 只跑 `tests/eval/run_eval.py` 与 `tests/smoke_test.py`；
   - 改为 `python tests/run_quick.py`（**190 项登记**：185 快 + 5 全量；全量里的真实模型/长等待项沿用现有开关：`XLLY_REAL_E2E=1` 才跑真模型，reconnect/resume 这类慢项单独任务）；
   - 矩阵 `ubuntu-latest / windows-latest / macos-latest` + Python 3.11/3.13；`--strict` 检测清单漂移；失败只报具体套件名，不吞输出。
2. **TUI / PTY 门禁**：`tui_render_test.py`、`tui_app_test.py` 进 CI；`scripts/tui_pty_smoke.py`（Windows ConPTY + node-pty，无 Node 时 SKIP）在 Windows 任务中执行，SKIP 要进摘要；Linux 补 `pty` 冒烟。
3. **文档生成检查**：`python scripts/gen_ai_docs.py --check` 进 CI，覆盖 `docs/ai/FACTS.md`、`docs/ai/API.md`、`docs/reference/TOOLS-INVENTORY.md`；`docs/ai/` 必须同时含三界面、四平台、分布式三块（缺一判失败）；本路线图与 `docs/ai/UIS.md`/`PLATFORMS.md`/`DISTRIBUTED.md`/`TOOLS.md`/`CONFIG.md`/`TESTS.md` 互相引用，不复制数字。
4. **便携包**：`scripts/build_win_package.py`（完整/`--thin`）产出 `dist_win/` + `dist/*.zip`；`scripts/usb_manifest.py --zip --portable` 生成清单并校验抽样哈希；`scripts/xlly_pack.py` 的加密云端包必须排除 `data/`（仅 `seed/config.toml` + `seed/secrets.toml`）；包内不得含 `.git/`、`runtime/py-libs/__pycache__`、测试数据。
5. **测试数据根**：`run_tests.sh` 已用 `XLLY_SANDBOX` 隔离，但直接运行 `python tests/run_quick.py` 不设隔离。0.37 在 `run_quick.py` 入口强制 `XLLY_DATA=<temp>`（显式 `XLLY_TEST_REAL_DATA=1` 才用真实根），并加一条「回归不得写真实 data/」的守卫测试。
6. **发布清单**：版本号三处同步（`pyproject.toml`、`cli/tui_app.py`、包元数据）；产物哈希与体积记录；升级说明含默认关闭项清单；回滚方案（上一版 `xlly-win-portable.zip` 可回退）。

### 4.3 验收标准

- CI：三系统矩阵上 `run_quick.py --strict` 退出码 0；190 项全量计数由 `python tests/run_quick.py --list` 输出并由脚本核对，不手写「182/183」。
- TUI：`tui_render_test`、`tui_app_test` 全绿；PTY 冒烟在 Windows 通过（或 SKIP 原因可见），Linux pty 冒烟通过。
- 文档：`gen_ai_docs.py --check` 退出码 0；`docs/ai` 三界面/四平台/分布式齐备；生成文件无人手改（CI diff 检查）。
- 便携包：干净 Windows（无系统 Python）解压即跑 `xlly version`；`--thin` 包不含 `runtime/`；包内 `git ls-files` 敏感路径为 0；zip 哈希可复现（同 commit 两次构建一致）。
- 安全：发布的便携包与仓库都不含明文密钥/数据库/backups；`data/secrets.toml` 仍被 Git 跟踪即判发布失败。
- 质量：快组在目标机器 ≤5 分钟；全量真实模型项默认跳过且单独任务运行。

### 4.4 风险与依赖

- 190 项 × 3 系统的 CI 时长与成本；需拆分快/慢/需密钥三层，pull_request 只跑快组。
- PTY 测试依赖 Node/node-pty，CI 环境可能缺；必须 SKIP 可解释，不能伪装通过。
- 便携包体积（当前仓库根 `xlly-win-portable.zip` 约 11.9 MB，完整运行时包更大）与 U 盘 FAT32 时间戳/权限差异。
- 依赖：0.34（安全）、0.35（界面收敛）、0.36（平台证据）全部完成。

---

## 5. 优先级与依赖

| 优先级 | 里程碑 | 关键交付 | 阻塞关系 |
|---|---|---|---|
| P0 | 0.34 可信基线 + 分布式加固 | 敏感文件出库/轮换、device_id + TLS 指纹、跨系统矩阵 | 阻塞全部后续 |
| P1 | 0.35 UI 收敛 | 入口矩阵、149 路由契约、WebUI 单一官方、TUI 拆模块 | 依赖 0.34 的 `/v1` 与鉴权 |
| P2 | 0.36 四系统对齐 | 能力矩阵、启动/重启/权限真机证据 | 依赖 0.34 的 secrets/ACL |
| P3 | 0.37 质量发布 | 三系统 CI 全量、PTY 门禁、生成文档检查、便携包 | 依赖前三项 |

一句话：**先把密钥和身份收干净，再把三个界面收到一条契约上，再把四个平台测出证据，最后才发版。**

---

## 6. 复核命令（本文数字的出处）

```bash
# 版本与基线
python -c "import tomllib;print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
git log --oneline -1

# 149 条路由 / 546 个工具 / 193 套件
python -c "import importlib.util as u;s=u.spec_from_file_location('g','scripts/gen_ai_docs.py');m=u.module_from_spec(s);s.loader.exec_module(m);print(len(m.routes()), len(m.tools()[1]), [len(x) for x in m.tests()])"
python tests/run_quick.py --list | wc -l        # 188 快组；加 --full 为 193

# 敏感文件与体积
git ls-files data | cat; git ls-files runtime | wc -l; git ls-files | grep -c __pycache__
git log --all --oneline -- data/secrets.toml

# 默认关闭项
grep -nE 'AGENTS_LANG_(PULL|DISCOVERY|AUDIT)|ARCH_FLEET_PEERS|ARCH_UNION_DISTRIBUTE|GOAL_REMOTE_STEPS' xlly_harness/config.py

# 平台注册表 / UI 入口 / CI
grep -n '_REGISTRY' -A6 xlly_harness/platforms/__init__.py
cat .github/workflows/ci.yml
```
