# XLLY 下一阶段开发计划（0.35.5 → 0.37）

> 事实来源：对 `xlly-harness`（本仓库根）的当场实测。**不引用 HANDOFF / README / 旧文档**。
> 基线时间：2026-10-22 晚。所有数字可用文末命令重算。
> 上一版路线图：`docs/ai/NEXT-PHASE.md`（0.34 基线，目标 0.37）。本文只写「上一版哪些没做到、这一阶段补什么」。

---

## 0. 实测基线

| 事实 | 实测值 | 上一版路线图记的 | 偏差 |
|---|---|---|---|
| 版本 | `0.35.5`（pyproject 与 tui_app.VERSION 一致） | 0.33.0 | 已推进 |
| `/v1` 路由 | **154** 条唯一路径 | 149 | +5 |
| `@tool` 唯一函数名 | **525** | 546 | -21（有工具被合并/删除） |
| `tests/*_test.py` | **202** 个 | 193（188 快组 + 5 全量） | +9 |
| TUI 模块数 | **14** 个 tui_*.py | 3 个 | 拆了一半 |
| `tui_loop.py` | **5421 行**（卡在棘轮上限） | 5593 行 | -172 |
| `tui_app.py` | **3746 行** | 1869 行 | **反而变大 1 倍** |
| 已拆出的新模块 | tui_events 376 / tui_mouse 392 / tui_server 371 / tui_goal 350 / tui_view 225 / tui_status 163 / tui_settings 181 / tui_models 171 | 无 | 新增 |
| `.bak-*` 备份文件 | **538** 个 | 1 个（被 git 跟踪） | 严重膨胀 |
| `__pycache__` 目录 | **356** 个 | 1524 个 pyc 被跟踪 | 已不该跟踪 |

### 0.1 一句话结论

TUI 拆分**做完了一半**：拆出了 8 个职责清晰的小模块（合计约 2230 行），但 `tui_loop.py` 5421 行和 `tui_app.py` 3746 行这两个真正的巨石没动，`tui_app.py` 还比上一版大了 1 倍。上一版路线图写的 `tui_loop.py ≤ 800 行` 目标，目前差距 4621 行。

---

## 1. 上一版路线图的完成度对照

### 已完成

- 版本号推进到 0.35.5，`pyproject.toml` 与 `cli/tui_app.py` 的 VERSION 同步
- TUI 拆出 8 个新模块，终端适配层拆成 `cli/tui/terminal/` 子包（26 个文件）
- `secrets.toml` 已在 `.gitignore`（第 70、93 行），未被跟踪
- `gateway.json` 已不被跟踪（实测 `git ls-files` 为空）

### 未完成（本阶段必须收口）

| 编号 | 事项 | 实测证据 | 卡在哪 |
|---|---|---|---|
| A1 | 文件工具无工作区边界 | `tools/files.py:74 _in_workspace()` 只决定**要不要留备份**，不阻止读写；实测能直接读 `C:\Windows\win.ini` | 上一版列为 P0-2，至今未动 |
| A2 | `.xlly-key` 被 git 跟踪 | 32 字节密钥文件，`git ls-files` 能查到，不在 `.gitignore` | 上一版漏了这条 |
| A3 | `data/` 261 个文件被跟踪 | `git ls-files data` | 上一版 A1 工作项未执行 |
| B1 | `tui_loop.py` ≤ 800 行 | 实际 5421 行，且已卡满棘轮（再增一行测试就红） | 拆分只做了一半 |
| B2 | `tui_app.py` 未拆 | 3746 行，比上一版 1869 行翻倍 | 从未列入拆分计划 |
| C1 | 16 对双向循环依赖 | 13 对指向 `tools`（AST 扫描，可复算） | 从未列入计划 |

---

## 2. 本阶段（0.36）工作项

### 批次一：安全收口（最高优先，先做）

**1.1 文件工具加工作区边界（A1）**

- 在 `tools/files.py` 的 read/write/edit/append 入口加统一闸门
- 判定：路径规范化后必须在 `cwd` 或显式授权的 `files.allowed_roots` 之内
- 越界行为：默认**拒绝**并返回明确错误；`permission=full` 下可配置为「放行但记 audit」
- 验收：读 `C:\Windows\win.ini` 被拒绝且错误信息说明原因；读工作区内文件不受影响；写测试 `files_boundary_test.py` 全绿

**1.2 密钥与数据移出版本库（A2/A3）**

- `.gitignore` 补 `.xlly-key`、`data/`、`*.db-wal`、`*.db-shm`
- `git rm --cached .xlly-key` 与 `git rm --cached -r data/`
- 轮换 `.xlly-key`（32 字节，生成新的即可）
- 验收：`git ls-files | grep -E "xlly-key|^data/"` 为空；`git check-ignore .xlly-key` 命中

**1.3 清理备份与字节码膨胀**

- 538 个 `.bak-*`、356 个 `__pycache__`、5798 个 `.pyc`
- 保留策略：带语义标签的备份每类留最近 3 份，超出归档到 `archive/`；`__pycache__` 全清
- 验收：`find . -name "*.bak-*" | wc -l` < 50；`__pycache__` 为 0；释放约 120 MB

### 批次二：TUI 巨石拆分（B1/B2）

现状：14 个模块，其中 2 个占 9167 行（5421 + 3746），其余 12 个合计约 3200 行。拆分策略按「先搬后改、每步跑测试」执行。

**2.1 `tui_loop.py` 5421 → 3000（分 3 步）**

| 步 | 搬什么 | 目标模块 | 预估搬出 |
|---|---|---|---|
| 1 | 斜杠命令触发与结果渲染（`/goal`、`/team`、`/plan` 等大分支） | `tui_commands.py`（新） | 约 1200 行 |
| 2 | 传输层与重连（`_connect_worker`、SSE 消费、断线重试） | `tui_transport.py`（新） | 约 800 行 |
| 3 | 会话与历史操作（切会话、恢复、快照） | `tui_session_ops.py`（新） | 约 500 行 |

- 每步都必须：搬完立即 `python tests/tui_*_test.py` 全绿 + `tui_module_split_test.py` 的棘轮上限同步下调
- 棘轮是硬约束：**只许降**，搬出多少就把 `LOOP_MAX_LINES` 降多少

**2.2 `tui_app.py` 3746 → 2000（分 2 步）**

| 步 | 搬什么 | 目标模块 | 预估搬出 |
|---|---|---|---|
| 1 | 命中图与坐标换算（`HitMap`/`composer_hit_map`/`dialog_hit_map`/`sidebar_hit_map`） | `tui_hitmap.py`（新） | 约 700 行 |
| 2 | 布局计算与几何（`_home_geometry`、`body_cols`、`_sidebar_width`、`content_width`） | `tui_layout.py`（新） | 约 600 行 |

**2.3 补 `tui_app.py` 的棘轮**

目前只有 `tui_loop.py` 有行数棘轮，`tui_app.py` 从 1869 涨到 3746 没人拦。给 `tui_module_split_test.py` 加 `APP_MAX_LINES`，初始值设当前 3746，之后只许降。

### 批次三：解耦与测试卫生（C1 + 已知红）

**3.1 削减 `tools` 的循环依赖（C1）**

16 对循环里 13 对指向 `tools`。做法不是大重构，而是逐个断链：

1. 先做**静态守卫**：加测试 `no_new_cycles_test.py`，把当前 16 对写成白名单，出现第 17 对就红
2. 逐条拔：优先处理 `tools <-> cli`（工具层不该依赖界面层）、`tools <-> boot`（工具层不该依赖启动层）
3. 每拔掉一条，白名单同步缩减

验收：白名单从 16 对降到 ≤8 对；`no_new_cycles_test.py` 全绿。

**3.2 修测试隔离污染**

实测：`behavior_test.py` 的 `t_config_applied` 调 `cfgmod.apply(cfg)` 把真实配置灌进全局，其中：

| 配置项 | 测试默认 | 真实值 | 后果 |
|---|---|---|---|
| `KEEP_RECENT` | 12 | **60** | 60 条历史全在保护区，折叠必然为 0 |
| `CONTEXT_TOOL_CHARS` | 2000 | 8000 | 单条折叠门槛抬高 |
| `MAX_CONTEXT_CHARS` | 200000 | 1000000 | 占用率 142% → 22.5% |
| `COMPACT_THRESHOLD` | 30 | 200 | 条数触发失效 |

正确做法不是让每条用例自己还原，而是**加一个 `apply` 作用域夹具**：所有改全局配置的用例必须在 fixture 里进出，退出时快照比对并自动还原；`behavior_test` 末尾加一条「全局配置已还原」断言。

验收：`behavior_test.py` 32/32；新增 `config_isolation_test.py` 验证夹具本身。

**3.3 已知红项收口**

- `t_tools_sent`：全开模式下 69 个工具没发出（android_*、audio_info 等），需确认是工具解锁状态影响还是真缺陷
- 快组 `health_cross_device_test.py`：Windows 下 adb 探测 PTY 报 `WinError 6`，应改成「Windows 无 PTY 时如实 SKIP」而非判失败

### 批次四：行为闸补全（本轮已开头的继续）

**4.1 目标入口语义闸（已做，需补测试）**

已加 `looks_like_chitchat()`，在 `run_selfdrive()` 和 `/goal` 入口各拦一道。缺**回归测试**：新增 `goal_chitchat_gate_test.py`，覆盖寒暄 9 例、任务 7 例、边界（`跑测试`、`清缓存` 这类短指令不能误杀）。

**4.2 未竟事项闸（已做，需补测试）**

`agent/loop.py` 收尾前检查任务清单里是否有 pending/in_progress。缺测试：构造「任务未完成直接收尾」场景，断言被拦一次且提示列出未完成项。

**4.3 自续成本护栏**

`goal_selfdrive = true` + `max_rounds = 20`，一个跑偏的目标能连烧 20 轮。补：

- 每轮开始前检查 token 预算，超阈值自动 PAUSED
- 连续 2 轮没有 `goal_done` 也没有产出（reply 长度 < 阈值）→ 自动 PAUSED
- 验收：`goal_selfdrive_faults_test.py` 增加「跑偏自动停」用例

---

## 3. 验收标准（0.36 发布门槛）

| 项 | 门槛 | 验证命令 |
|---|---|---|
| 版本 | `pyproject.toml` 与 `tui_app.VERSION` 同为 0.36.0 | `grep version pyproject.toml` |
| 文件边界 | 工作区外读写被拒，有测试 | `python tests/files_boundary_test.py` |
| 密钥 | `git ls-files` 无 `.xlly-key` / `data/` | `git ls-files \| grep -E "xlly-key\|^data/"` |
| TUI 体量 | `tui_loop.py` ≤ 3000；`tui_app.py` ≤ 2000 | `wc -l xlly_harness/cli/tui_*.py` |
| 棘轮 | 两条上限都在测试里，且只降不升 | `python tests/tui_module_split_test.py` |
| 循环依赖 | 白名单 ≤ 8 对 | `python tests/no_new_cycles_test.py` |
| 测试卫生 | `behavior_test` 32/32 + 配置自动还原 | `python tests/behavior_test.py` |
| TUI 回归 | 全绿 | `python tests/tui_*_test.py` |
| 垃圾文件 | `.bak` < 50，`__pycache__` = 0 | `find . -name "*.bak-*" \| wc -l` |

---

## 4. 风险与依赖

1. **拆 `tui_loop.py` 是高风险重构**：它承载事件主循环和按键分派。必须「先搬后改」——搬代码不改逻辑，搬完立刻跑测试，任何一步红了就回滚重来。
2. **棘轮卡死**：`tui_loop.py` 现在正好 5421 行，等于上限。本阶段任何往它里面加代码的动作都会让测试变红，**必须先搬出再改**。这条要在动手前反复确认。
3. **拆 `tui_app.py` 影响渲染**：命中图、布局、渲染三处互相依赖，搬的时候要保证 `render_frame` 行为字节级不变，用黄金样例对比。
4. **循环依赖不能大改**：`tools` 是 525 个工具的实现层，大规模改 import 风险极高。只做静态守卫 + 逐条拔，不做一次性重构。
5. **`data/` 移出版本库需要历史清理决策**：`git rm --cached` 只影响未来提交，历史里仍有。要彻底清需 `git filter-repo` 重写，涉及所有克隆方，需单独决策。

---

## 5. 可复核命令

```bash
cd xlly-harness   # 从便携仓根进入本仓库，以下命令均在本仓库根执行

# 版本
grep '^version' pyproject.toml
python -c "from xlly_harness.cli import tui_app as T; print(T.VERSION)"

# 路由与工具
grep -oE '"/v1/[a-z0-9/_{}-]+"' xlly_harness/server/app.py | sort -u | wc -l
python -m py_compile xlly_harness/**/*.py

# TUI 体量
wc -l xlly_harness/cli/tui_*.py | sort -n

# 测试数
ls tests/*_test.py | wc -l

# 垃圾文件
find . -name "*.bak-*" -not -path "*/.git/*" | wc -l
find . -name "__pycache__" -type d -not -path "*/.git/*" | wc -l

# 安全面
git ls-files | grep -E "xlly-key|^data/"
grep -nE "xlly-key|^data/" .gitignore
```

---

## 6. 本文没覆盖的

- `xlly-saas/`（Go + Vue，外部 WebUI）一行未查，跨仓契约不在本文范围
- 分布式链路（`agents_lang` 的 9 种 kind、TLS 指纹、发现/编队）未做运行时验证，只看了协议定义
- Windows 侧 PTY 相关测试（`goal_cli_errorpaths_test`、`scripts/tui_pty_smoke.py`）全部因 `WinError 6` 跑不了，属环境限制，本文未给绕法
