# UIS：CLI / TUI / WebUI 三个操控界面

本文只依据代码（含启动器脚本）写成，不引用任何历史文档。路径相对仓库根 `xlly-harness/`；
`xlly-saas/` 是仓库外的同级目录（U 盘根），仅在与本仓库交互处引用。

## 1. 总览：一个后端，三种前端

| 界面 | 真实入口 | 进程形态 | 与后端关系 |
|---|---|---|---|
| CLI（行式） | `xlly`（console script → `cli/repl.py:main`）；`xlly.bat cli` / `xlly.sh cli`；无参数默认 | 前台终端进程 | 通过 `client/api.py` 走本机 HTTP `/v1/*`（默认 127.0.0.1:8765） |
| CLI（固定底栏 fcli） | `xlly-fcli`（console script）；`XLLY_UI=fcli` 经 bootstrap | 前台备用屏进程 | 同上，`cli/session.connect(spawn=True)` |
| TUI v2 | `xlly.bat tui` / `xlly.sh tui` / `python -m xlly_harness.cli.tui_app` | 前台全屏（TTY 必需） | 同上（`client.api` + `/v1/chat`、`/v1/chat/poll`） |
| TUI legacy | `XLLY_TUI=legacy`；或 v2 启动失败时自动回退 `tui_native2` | 前台全屏 | 自带 urllib HTTP 线程 |
| WebUI（外部） | `xlly_web.bat` / `xlly_web.sh` / `xlly web` | 独立 Go 网关 8780 + 本机 agent 8765 | 网关 `/api/*` 反代到 agent `/v1/*` |
| WebUI（仓库内静态页） | 直接访问 `http://127.0.0.1:8765/`（页存在时由 `server/app.py` 服务） | 同 agent 进程 | 前端直接调 `/v1/*` |
| WebUI（FastAPI） | `python -m xlly_harness.webapp.app`（未接任何启动器） | 可选依赖，8766 | 复用 `server/routes_*` 纯函数 |
| Web 旧服务 | `xlly_harness/web/server.py`（已弃用，无活引用） | 旧 stdlib HTTP | 自带 `/api/*` 实现 |

关键事实：三套界面**没有各自复制业务逻辑**，CLI/TUI 都经 `client/api.py` 的 HTTP 客户端，
WebUI 经浏览器/网关走到同一份 `server/routes_*`。唯一例外是已弃用的 `web/server.py`。

## 2. CLI 入口

### 2.1 命令面

- `pyproject.toml:11-28` 声明 console scripts：`xlly` → `cli/repl.py:main`、`xlly-fcli` →
  `cli/fcli.py:main`、`xlly-server` / `xlly-web` → `server/app.py:main`。
- `xlly` 的子命令门面在 `cli/entry.py`：`COMMANDS` 列出 `run/sessions/switch/version/tui/help`
  （`entry.py:28-35`），`dispatch()` 实际接住的是 `-V/--version/version`、`help`、`run`、
  `-p/--prompt`、`sessions`、`switch`（`entry.py:88-115`）。
  - **注意**：`tui` 已由 `cli/entry.py` 的 `dispatch()` 映射到 `tui_app`；`xlly tui` 会启动 TUI v2，
    会继续走交互界面。TUI 的实际入口是启动器的 `tui` 分支或 `python -m xlly_harness.cli.tui_app`。
- `run/sessions/switch` 的实现转交 `cli/run_cmd.py`（`entry.py:103-114`）；`repl.main` 在
  进入交互前先尝试 `entry.dispatch(argv)`，返回 `None` 才继续原交互路径（`cli/repl.py:687-705`），
  保证「无参数行为不变」。

### 2.2 启动器

- `xlly.bat`：无参数 → 菜单；`base` → `boot.bootstrap`；`cli` → `-m xlly_harness.cli.repl`；
  `tui` / `web` / `deps` / `restart` / `test` / `list` 各有分支；`run|sessions|switch|version|help|-p`
  透传 `-m xlly_harness.cli.repl %*`（`:cmd` 标签）。它也负责探解释器与 `XLLY_DATA`
  （便携根 `..\data`）。
- `launchers/xlly.cmd`：无参数时**显式**走 `cli`（不交给 bootstrap 猜界面），`xlly tui|web` 转发。
- `xlly.sh`（仓库内）：`cli` → `do_cli()` 直接 `-m xlly_harness.cli.repl`；
  `run|sessions|switch|version|help|-p` 同样透传到 repl；`base` 才交给 bootstrap。
- `entry/run_windows.bat`、`run_linux.sh`、`run_macos.command`、`run_termux.sh` 统一
  `boot/bootstrap.py`（会按规则挑 `repl/fcli/wui`）。

### 2.3 `XLLY_UI` 选择规则

只有经 `boot/bootstrap.py` 的启动路径才读 `XLLY_UI`（`bootstrap.pick_program`，`:185-210`）：

1. `XLLY_UI` 或 `--ui` 为 `repl|fcli|wui` → 直接用；
2. Termux → `repl`；
3. Windows（`os.name == "nt"`）→ `repl`（注释说明 CMD 下 wui 能力探测不可靠）；
4. 桌面且 `stdout.isatty()` 且有 `cli/wui` → `wui`（全屏浏览器式工作台，旧实现）；
5. 其余 → `repl`。

`run()` 里 `wui`/`fcli` 启动异常都会回落 `repl` 并输出原因（`bootstrap.py:219-240`）——
界面挂了不能导致整个程序起不来。直接运行 `xlly`（repl 入口）**不读** `XLLY_UI`。

### 2.4 fcli（固定底栏 CLI）

- 独立入口，不依赖 repl/wui/tui_native2（`cli/fcli.py:1-31`）；备用屏 + 底部四行固定布局、
  自绘输入、滚轮回看、Tab 补全；`--no-alt` 退回滚动区；`XLLY_FOOTER_FORCE=1` 强制底栏。
- 连接后端走 `cli/session.connect(spawn=True, wait=12)`（`fcli.py:330-349`），后端没起会自己拉。

## 3. TUI

### 3.1 TUI v2（当前默认）

- 分层：`cli/tui_app.py` 是**渲染门面**（159 行，2026-10-27 第二十六刀；实现按域拆到
  `tui_state`/`tui_text`/`tui_toolcard`/`tui_msgview`/`tui_dlgview`/`tui_hit`/
  `tui_frame` 等 15 个叶子模块），`cli/tui_loop.py` 交互层（备用屏/差分帧/键盘 +
  后端线程 + 主循环，`:1-12`）。
- 启动入口：`cli/tui_entry.main()`（`xlly tui` 与 `boot.bootstrap` 都指向它）；
  无 `--mock` 时调 `tui_loop.run_app`，`--mock` 时用 `tui_mock` + `tui_frame.render_frame`
  离线出帧。**`tui_app` 不再 import `tui_loop`**（A4：消除导入环）。
- `run_app()` 非 TTY 直接返回 2 并提示（`tui_loop.py:5686-5696`），不画花屏。
- 后端连接：`App.connect()` 用 `cli/session.connect`，`XLLY_SERVER` 显式指定时不本地 spawn
  （`tui_loop.py:927-949`）。
- 离线/测试开关：`XLLY_TUI_OFFLINE`、`XLLY_TUI_DEMO`、`XLLY_TUI_DUMP`（`tui_loop.py:571,932,5404,5639`）。
- 测试：`tests/tui_app_test.py`、`tests/tui_render_test.py`、`scripts/tui_pty_smoke.py`。

### 3.2 回退链（v2 → tui_native2 → 基础 CLI）

- `xlly.bat :tui`：`XLLY_TUI=legacy` → 直接 `tui_native2`；否则先 `import xlly_harness.cli.tui_app`
  试探，失败或 v2 非零退出 → 打印提示并回退 `cli.tui_native2`；再失败 → `boot.bootstrap`。
- `xlly.sh do_tui`：无预检，跑 `tui_app`，退出码非 0 → `exec tui_native2`。
- `cli/tui_native2.py` 是上一代自研全屏 TUI（备用屏 + 差分帧 + msvcrt 输入线程 + HTTP 对话线程，
  `:1-24`），零外部依赖，保留为兜底。

### 3.3 遗留/易混入口

- `cli/tui_advanced.py`、`cli/tui_textual/app.py`：遗留实验文件，未接入任何启动器。
- `xlly_tui.bat` / `xlly_tui.sh` **不是**全屏 TUI：它们固定 `XLLY_STYLE=claude`（sh 侧还固定
  `XLLY_UI=repl`）后跑 repl 的 Claude 风格行式界面，属于渲染风格开关，不是新界面。

## 4. WebUI：四套实现的真实状态

### 4.1 外部 xlly-saas（当前唯一由启动器拉起的 Web）

- `xlly_web.bat`（GBK 保存）只做一件事：校验同级 `..\xlly-saas\gateway\start-windows.bat`
  存在并 `call` 它；找不到就提示目录不完整并退出（失败码 1）。
- `xlly_web.sh` 同理 `exec bash ../xlly-saas/gateway/start.sh`；`--no-browser` 转成
  `XLLY_NO_BROWSER=1`。`xlly.sh web` → `xlly_web.sh`。
- 网关配置（`xlly-saas/gateway/gateway.json`）：`listen 127.0.0.1:8780`、
  `upstream http://127.0.0.1:8765`、`static_dir public`、`admin_token`、`allow_anonymous=false`。
- 路由（`xlly-saas/gateway/internal/server/server.go:78-87`）：`/healthz`、`/admin/`、`/api/`、
  `/ws/terminal` 与静态资源；`/api/xxx` 一律改写为 `/v1/xxx` 后反代（`:231-279`），
  SSE 关闭缓冲（`FlushInterval=-1`），上游不可达回 502 JSON。
- 结论：这是**仓库外**的 Vue 3 + Go 实现，本仓库只负责拉起和提供 `/v1` 后端。

### 4.2 仓库内 `web/static`（历史实现，但磁盘上仍在且会被服务）

- 磁盘实际存在：`web/static/{index,manage,events,workflows,schedule,logs,traces}.html`、
  `app.js`、`common.js`、`style.css`、`notify.js`、`markdown.js`、`manifest.json`，以及
  `web/sw.js`；`index.html` 的修改时间是 2026-10-19。
- `server/app.py` 的服务逻辑是「目录里有就服务」：`GET /` 在
  `_resolve_static("index.html") is None` 时返回迁移说明页，否则返回真实页面
  （`app.py:386-401`、`:1087-1115`）；其它 `.html` 按目录自动发现（`_is_static_page`，`:140-155`）。
- 但注释与打包声明仍停留在「已删除」：`web/__init__.py:1-23`、`server/__init__.py:8-11` 与
  `server/app.py:147-148,393-397` 都写「web/static 已随只保留 saas 删除」；
  `pyproject.toml:36-42` 也移除了 `xlly_harness.web` 的 static 包数据。
  实际状态与注释冲突，**以磁盘和服务逻辑为准**：源码树里能服务，pip 安装后可能没有。
- 该前端直接调 `/v1/*`（如 `web/static/app.js` 的 `/v1/chat/answer`、`/v1/sessions`、
  `/v1/turns/active`），与 CLI/TUI 共用同一 API。
- 打开它的旧入口在 `cli/web_entry.py`：先探 `XLLY_SAAS_URL`（默认 8780）`/healthz`，通则优先
  打开 SaaS；否则确保本机 8765 后端在跑并打开内置页（`web_entry.py:57-90`）。

### 4.3 可选 FastAPI `webapp`

- `xlly_harness/webapp/app.py`：FastAPI 壳，直接 import 并调用 `server/routes_*` 纯函数；
  WebSocket `/ws/chat/{turn_id}` 把 `routes_chat.stream_sse()` 的 SSE 桥成 WS 帧。
- 默认 `127.0.0.1:8766`（`app.py:196-206`，`XLLY_WEB_HOST/PORT` 可覆盖）。
- 依赖是**可选**的：导入失败就 `SystemExit(2)` 并提示装依赖或退回 stdlib 后端
  （`app.py:28-38`）。`requirements.txt` 已移除 fastapi/uvicorn，便携 `runtime/py-libs`
  里也没有 fastapi（`requirements.txt` 的注释与目录实测一致）。
- 没有任何启动器指向它；`pyproject.toml` 也没有对应 console script。

### 4.4 旧 `web/server.py`（legacy）

- 文件头自述「[已弃用 2026-10-01]」，实现 43 个 `/api/*`，在 `server/app.py` 均有对应；
  两套都监听 8765 会端口冲突（`web/server.py:1-14`）。
- 活代码不 import 它（`tests/static_scan_guard_test.py:173-193` 就是钉这条的守卫测试）。
- 现在它的价值仅是历史对照；新 Web 路由一律加在 `server/app.py` + `server/routes_*.py`。

## 5. 共享 `/v1` API 数据流

```
CLI/TUI/fcli ──client/api.py──┐
浏览器（静态页）── /v1/* ─────┼─> server/app.py Handler ─> routes_*.py ─> agent/工具/存储
浏览器（saas）─ /api/* → Go 网关 8780 → /v1/* ─┘
```

- 客户端基址：`client/api.py:93` 默认 `http://127.0.0.1:8765`；`cli/session.py:44-95`
  优先 `XLLY_SERVER`，否则 `XLLY_PORT`，再按 ttyname 派生 8801..9000，取不到回落 8765。
- 一轮对话：`POST /v1/chat`（`routes_chat.start`）拿 turn_id → 轮询
  `GET /v1/chat/poll/{turn_id}?since=N`；SSE 版为 `GET /v1/chat/stream/{turn_id}`
  （`server/app.py:670-680`）。插话/中断/回答：`/v1/chat/steer`、`/v1/chat/interrupt`、
  `/v1/chat/answer`、`/v1/chat/ask`；未完成回合：`/v1/turns/active`、`/v1/turns/pending`、
  `/v1/turns/resume`。
- 其余共用面：`/v1/status`、`/v1/tools`、`/v1/sessions*`、`/v1/workspaces*`、`/v1/events/*`
  （含 `/v1/events/stream`）、`/v1/logs`、`/v1/queue`、`/v1/mode/*`、`/v1/agents/lang/*`。
- 兼容层：直连 8765 的旧客户端可用 `/api/*`，`server/app.py:386-390` 做通用改写
  `/api/X → /v1/X`，只对目标不同的路径保留特例（如 `/api/events → /v1/events/stream`、
  `/api/send → /v1/chat`）。SaaS 网关自己也会做同一映射。
- 鉴权与边界（`server/app.py:65-76,241-340,1731-1744`）：
  - `[server].token` 可选；配置后 API 需 `X-XLLY-Token` / `Authorization: Bearer`（`?token=` 查询参数通道已于 2026-10-23 D4.4 删除）；
    页面、`/health`、`/sw.js` 豁免；
  - 设备互联口 `/v1/agents/lang/{message,queue,hello,peers}` 豁免服务端 token，改由群口令
    HMAC 把关（详见 `DISTRIBUTED.md`）；
  - 非回环请求默认**只允许** `/v1/agents/lang/*`，其余要 `XLLY_REMOTE_API=1`；
  - 绑定非回环地址必须先配置 token，否则拒绝启动；CORS 默认不发任何头；
  - 请求体上限 32 MB（`MAX_BODY_BYTES`）。
- 三个界面因此天然共享会话/工具/权限/审批：界面层只提交输入与渲染事件。

## 6. 一致性与已知分叉

1. 业务逻辑集中在 `server/routes_*` 与 `agent/`；界面层没有第二份实现（`web/server.py` 除外，
   已死）。
2. 默认入口不一致：`xlly` 启动器默认 `cli`（`launchers/xlly.cmd` 明确这么做），而
   `entry/run_*.bat|sh` 交给 bootstrap，桌面 TTY 上会选 `wui` 而不是 TUI v2 / repl。
3. `xlly tui` 已实现并映射到 `tui_app`；`XLLY_UI` 对启动器路径也生效。
4. `xlly_web.*` 指向仓库外 SaaS，但仓库内静态页仍在且会被 8765 服务；两者口径需要人工明确，
   不能把内部静态页说成「唯一官方 WebUI」。
5. `webapp` 是可选回退，便携运行时缺 fastapi 时必然 `SystemExit(2)`；不要承诺它开箱可用。
6. TUI v2 与 `tui_native2` 是两套独立渲染/输入实现；v2 是 2026-10-20 新增，legacy 仍是兜底。