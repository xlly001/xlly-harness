# RELEASE 0.44.6（2026-11-01）

> 当前版本：0.44.6 ｜ 类型：补丁（PATCH）｜ 主题：**P0「cannot access local variable '_qnote'」修复
> + 上下文窗口/预算口径统一 + TUI 交互反馈**
> 范围：修用户实跑故障并补两道门禁；上下文窗口/预算默认值统一为二进制 1M，参数从预设剥离；
> TUI 对话区悬停/点击反馈、预设切换不再卡住、状态条 cwd 与实际工作区对齐。无破坏性接口变更。
> 收口基线：`release/0.44.5 @ 46569d6`。

## 变更摘要

### Fixed（P0：`_qnote` 局部 import 遮蔽 → UnboundLocalError）

- 用户 2026-11-01 实跑故障：TUI 里只看到 `[API 错误] cannot access local variable '_qnote' ...`
  （86 字符，与 `xlly.log` 的 `result_len` 对上），真因（LLM 瞬态失败要重试 / trace 目录写不了 /
  守卫失败 / 旧连接 close 失败）被完全盖住。
- 根因：函数体内重复 `from ..quiet import note as _qnote` —— 按 Python 语义，函数内任何绑定都会让该名
  在整个作用域变成**局部名**，早于 import 行的使用点直接抛 `UnboundLocalError`。
- 修复：**15 个文件 30 余处**改回模块级绑定、删掉函数内重复 import（`agent/loop.py`、
  `agent/turn_io.py`、`agents/autopilot.py`、`cli/slash_commands.py`、`cli/statusbar.py`、
  `cli/turn_render.py`、`events/db.py`、`growth/reflector.py`、`health.py`、`llm/client.py`、
  `safety/permission.py`、`share.py`、`tools/registry.py`、`trace/recorder.py`、`ui.py`）。
- `trace/recorder.py`：`_today_dir()` 移进 `try`。trace 是旁路观测，磁盘只读/目录被占用时异常不许冲出
  trace 层、打掉整个回合。
- 门禁：`tests/code_budget_test.py` 新增 quiet 别名静态扫描（① 函数内 import 遮蔽模块级绑定；
  ② 使用点早于同作用域首个局部 import），并带**检测器自检**（合成坏代码必须被抓到，防空转）。
- 回归：`tests/p0_regression_test.py` 新增 t13，4 条断言都对着**修前 HEAD 上真会抛**的路径
  （流式补全重试分支 / recorder 建不出 traces 目录 / `loop._prepare_turn` 守卫失败 /
  `events.db` 关旧连接失败）。

### Changed（上下文窗口/预算口径统一为二进制 1M）

- `config.MAX_CONTEXT_CHARS_DEFAULT` 200000 → **1048576**（与 1M 窗口按 `CHARS_PER_TOKEN=1.0` 的推导值
  对齐；状态栏不再出现「窗口 1M 但预算 20 万」的割裂）。
- 新增 `config.MAX_CONTEXT_CHARS_FALLBACK = 200000`：窗口读不到时回退保守值（不能拿已升到 1M 的
  默认值兜底，否则未知窗口会被顶爆）。
- `config.CONTEXT_WINDOW` 1000000 → **1048576**；`config_data.DEFAULTS.model_params.context_window` 同步。
- 上下文参数**从预设剥离**：`smart` 预设不再写 `max_context_chars`（跟模型绑定，切预设不该顺手改预算）。
- `_budget_explicit()` 语义不变：仍以「值是否等于默认」判断用户是否显式设过预算。

### Added（TUI 上下文参数入口与交互反馈）

- 上下文面板新增「模型窗口（token）…」「上下文预算（字符）…」「自定义数值」三项；点开为档位列表
  （窗口 32k/64k/128k/200k/256k/512k/1M；预算 2万/5万/10万/20万/40万/80万/1M），Enter 即写
  `model_params`（下一轮请求生效）。
- 新增带参写法：`/context 128k`（模型窗口）、`/context chars 200k`（字符预算）；支持 `128k`/`1m`/
  `200000`/`5万`；窗口与预算都按 1024 进制，与 `budget_chars()` 的推导口径一致。
- 对话区悬停/点击反馈：可点击的 user/thinking/tool 块悬停加底色、点击闪一下再褪；新增
  `block.hover` / `block.flash` 语义色（亮暗两套主题）；用户消息块底色与其余正文分开。
- 预设切换改为**本地先落状态 + 后台线程提交**：回合进行中点预设不再「点了没反应/像被禁用」，
  界面立刻回话，下轮请求生效；失败时状态条显示「预设失败:…」并留 notice。
- 状态条 cwd 显示保留 basename；cwd 落在代码目录（`xlly-harness` 等 submodule）内时回退一层显示实际
  工作区根，与左侧工作区列表对齐。

### Security

- `chat` 模式纳入只读闸门（与 `plan` 一致）：此前 chat 模式不设闸门、实际能写文件/跑 shell，
  与「聊天只做只读信息」的预期不符；现在切 chat 会同步只读，同步失败会明确提示（不静默）。
- **发行包不再携带明文密钥**（本轮打包实测发现并修复）：`build_installer.py` 在暂存 `seed/` 后擦除
  `api_key` / `token` / `password` 等值（实测抹掉 8 处）；此前明文 POSIX 发行包会把 `data/secrets.toml`
  的 key 与 `[agents].token` 原样带出（该行为原本只对加密 `.xllypkg` 合理）。
- `build_win_package.py` 剔除测试临时目录（`_tmp_*`/`cascade-*`/`digest-*`/`rule-*`/`port-multi-*` 等）
  并明确不放 `secrets.toml`——本轮曾在 zip 里发现 `tests/_tmp_hit_geo/secrets.toml` 混入，已修。
- 建议：0.44.0 及更早的明文 POSIX 包（若外发过）应视为密钥已泄露，轮换相应 key；本版包已自检
  `seed/` 无 `sk-` 明文。

## 门禁结果（如实）

| 判据 | 命令 | 结果 |
|---|---|---|
| 语法 | `python -m compileall -q xlly_harness` | **PASS（rc=0）** |
| 版本门禁（harness） | `python scripts/check_version.py` | **PASS（rc=0）**：7 代码位 + RELEASE 引用 + evidence 文档 |
| 版本门禁（根仓） | `python scripts/check_version.py`（根） | **PASS（rc=0）**：4 文档 + QUALITY.json + 5 代码位 |
| 版本位一致 | `python tests/version_consistency_test.py` | **PASS**（5 位 = 0.44.6） |
| 代码预算棘轮 | `python tests/code_budget_test.py` | **PASS（rc=0）**；新增 quiet 遮蔽 2 项检查 + 检测器自检；覆盖率探针 env-skip |
| P0 回归 | `python tests/p0_regression_test.py` | **PASS（T1–T13 全通过，含新增 T13 的 4 条）** |
| 权限闸门 | `python tests/permission_gate_test.py` | **PASS（76/76）** |
| 分层 | `python tests/layering_test.py` | **PASS（584 文件 / 0 反向依赖）** |
| 循环依赖 | `python tests/no_new_cycles_test.py` | **PASS（0 新环，白名单 8/8 剩）** |
| 生成事实文档 | `python scripts/gen_ai_docs.py --check` | **PASS**（本版改了工具/测试事实，已 `--write` 重新生成） |
| 全量快组（离线） | `python tests/run_quick.py --strict --offline` | **251/270 通过，19 失败**：18 项在 v0.44.5 基线（`46569d6` 干净 worktree）复跑**同样失败**（既有/环境）；1 项 `tui_app_test` 为本版回归（预设提示文案），**已修并复测通过**；`permission_gate_test` 为共享数据根污染（干净根 76/76）。逐项见 `docs/evidence/0.44.6/README.md` |
| 发布包校验 | `python scripts/build.py --verify dist\<最新包>` | 见下方「打包与校验」 |

> **禁止把"环境限制"改写成"通过"。** 本版在 Windows 本机、WinPython 3.12.8、`XLLY_DATA` 指向临时目录下实跑。

## 打包与校验（本版实产）

- 源码包：`dist/xlly-src-0.44.6-<日期>.tar.gz` + `dist/SHA256SUMS.txt` + `dist/manifest.txt`
  （`python scripts/build.py`，含干净环境冒烟：解包 import + 权限闸门）。
- 四平台发行版：`dist/releases-0.44.6/`
  （`python xlly-harness/scripts/build_releases.py`）
  - `xlly-0.44.6-linux-install.sh` / `-macos-install.sh` / `-termux-install.sh` / `-posix-install.sh`
  - `xlly-0.44.6-posix.tar.gz`
  - `xlly-0.44.6-win64.zip`（便携版，自带嵌入式 Python 3.12 + py-libs）
  - `xlly-0.44.6-win64-setup.cmd`（安装版）
  - `SHA256SUMS` + `README.txt`
- 平台真实性：Windows/POSIX 产物在 Windows 本机交叉构建；**macOS / Termux 未做真机验证**（不冒充）。

## 已知缺口

- macOS / Termux 未真机验证；POSIX 载荷为 Windows 侧交叉打包，未在 Linux/macOS 实机安装复核。
- 真实模型 FULL 套件、remote CI（用户禁止远程 Git）、本地 clean-room 连续 14 天复核：本环境不具备。
- 0.44.4 记录过的 3 个沙箱环境限制项（`goal_config_binding` 挂起 / `mcp_orchestrate` sqlite /
  `shell_auto` C:\ 权限）与 `tui_app_test` 超时，本版未逐一复跑；结论沿用，不冒充通过。
- `docs/status/QUALITY.json` 的维度分值仍是 2026-10-27 的 0.44.2 复核快照，本版只更新版本位与门禁事实。

<!-- allow-drive: 历史记录/证据需引用真实盘符路径，显式豁免 check_docs 的盘符扫描 -->
