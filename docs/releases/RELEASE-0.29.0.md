# XLLY 0.29.0 —— 可用版本说明

> 本次迭代（30 轮）以「CLI 与 agent 底层、能力/效率/质量」为目标，
> 逐条实测、逐条修，最后**以可运行状态收束**。本文是交付说明 + 验收清单。

---

## 一、怎么启动（各平台）

### 盘根规矩（本版已收紧）：**只放四个系统的启动脚本 + 配置**

```
盘根文件（全部 = 四个系统的启动脚本 + 4 个配置）
  启动-Windows.bat   启动-Linux.sh   启动-Termux.sh   启动-macOS.command
  xlly.md（项目规则）  .xlly-key（口令）  .gitignore  .gitattributes
```

**四个系统各一个入口，没有第五个。** 曾经加过 `1-启动.cmd/.sh/.command` 三个"壳"，
属**重复造一层**（转交不产生任何能力，只多一份要维护的东西）→ **已撤销**，
留档在 `_attic/revoked-launchers-20261016/`（附录清单，可还原；见 HANDOFF §58）。

| 平台 | 唯一入口 | 背后的实现 |
|---|---|---|
| Windows | `启动-Windows.bat` | `xlly.bat` → `xlly_web.bat` → `gateway/start-windows.bat`；`check` 只自检、`web` 起控制台 |
| Linux | `启动-Linux.sh` | `launchers/start-linux.sh`（智能启动器）→ `xlly-harness/xlly.sh` |
| Termux(安卓) | `启动-Termux.sh` | `xlly-harness/xlly.sh`（**故意不过** start-linux.sh：那里用 findmnt/apt） |
| macOS | `启动-macOS.command` | → `启动-Linux.sh`（Finder 双击用；`.sh` 双击只会开编辑器） |

盘根目录（各有明确归属，都不是杂物）：

| 目录 | 归属 | 说明 |
|---|---|---|
| `xlly-harness/` `xlly-saas/` `runtime/` `data/` `.git/` | **项目本体** | 相对关系（便携根推断：数据根是同级的 `data/`，依赖是同级的 `runtime/py-libs`）→ **不能单独搬** |
| `entry/` `launchers/` `boot/` | **启动层** | 各平台一键入口 / 智能启动器 / 引导与适配（`bootstrap.py` 等） |
| `dist/` `_attic/` `archive/` | **发布与留档** | 加密发布包 / 已归档件（含 `MANIFEST.tsv` 可还原）/ 退役件 |
| `docs/` | **文档** | 本说明现在也在这里 |
| `vibe-knowledge/` `.workbuddy/` | **别人的项目/工具** | 按你的说明**不动** |

本次为了满足这条规矩做的（都是**移动，不删**）：

1. `1-启动.cmd` / `1-启动.sh` / `1-启动.command` → `_attic/revoked-launchers-20261016/`（**撤销我加的那层重复**）；
2. `RELEASE-0.29.0.md`（我放在盘根的那份，冗余）→ `docs/RELEASE-0.29.0.md`；包目录那份保留；
3. `boot/` 里 3 个过期备份（`.bak-1003-1339` ×2、`.bak-1006-1715`）→
   `_attic/stale-boot-20261016/`（附 `MANIFEST.tsv`，记原路径与字节数）；
4. `commit-by-date.ps1` → `xlly-harness/scripts/commit-by-date.ps1`（`git mv`，历史保留）。

> 顺带修了这个脚本的 **3 个真问题**（都是搬动时实测发现的）：
> ① 它用"脚本自己所在目录"当仓库根 → 移进 `xlly-harness/scripts/` 后会把仓库根指错；
>    而 `git rev-parse` 又只找到**内层**仓库（本盘是**三层嵌套仓库**：盘根 / `xlly-harness` / `xlly-saas`）
>    → 改成"向上取**最外层** `.git`"；
> ② **原有 bug**：git 默认把中文路径输出成八进制转义 + PowerShell 5.1 按 ANSI 解码原生命令输出
>    → `Test-Path : Illegal characters in path`，中文名文件在分组时被跳过/报错 →
>    改为 `git -c core.quotepath=false` + 钉住 UTF-8 控制台编码（实测 1432 个未跟踪文件、19 个日期分组、零报错）；
> ③ 加了 `-DryRun`（只打印将要产生的提交，不落任何提交）—— 便于安全验证；
>    并在文件里写明**本 .ps1 必须保持纯 ASCII**（5.1 会把无 BOM 的 .ps1 按 ANSI 读，中文会乱码到解析失败 —— 正是踩过的坑）。

`check` 自检实测（本盘）：

```
[自检] 盘根     : C:\xlly\xlly-portable
[自检] 数据目录 : C:\xlly\xlly-portable\data
[自检] 临时目录 : C:\xlly\xlly-portable\runtime\tmp
[自检] 解释器   : C:\xlly\xlly-portable\runtime\winpython\python.exe
[自检] 网关     : C:\xlly\xlly-portable\xlly-saas\gateway\xlly-gateway.exe   ← 在
[自检] 前端产物 : 有（xlly-saas\gateway\public\index.html）
[自检] 端口     : agent 8765 / 网关 8780（未启动时健康检查为 000，正常）
```

**零依赖**：agent 本体只用 Python 标准库（`tests/no_new_deps_test.py` 守着）。

---

## 二、可用状态（本次验证结论）

| 项 | 结果 |
|---|---|
| 全量回归 | **102 套件：100 绿 / 2 红**（两个红都是「本机没装 adb」，环境问题、与本版无关；A/B 实测见 `HANDOFF.md` §72.10） |
| 内置自检 `/audit` | **16 项全部在基线内**（零红线） |
| CLI 可发现命令 | **88** 个（补全清单与帮助一致） |
| 版本 | `0.29.0`（横幅 `/status` `/upgrade` 都会显示） |
| 编译 | 全包 `compileall` 干净 |

---

## 三、本次修好的真缺陷（挑重点，都带实测证据）

1. **上下文治理**：条数触发 L2 压缩 → 重发字符 **−64.5%**（45 步回合 ≈ 省 87 万 token）。
2. **LLM 重试口径**：内层不再放大重试（原来最坏 9 次请求）、认服务端 `Retry-After`、退避上限 30s。
3. **每工具超时**：长跑工具（拷贝/杀毒/转录/传输…）不再被 30s 砍断；超时提示明确「不要原样重发」。
4. **CLI 命令发现性**：可发现命令 71 → **88**（多别名解析修复 + 帮助注释泄漏修复）。
5. **停止链**：`/goal stop` `/team stop` 真能停服务端在跑的那一轮；关停时**合作式**停回合 + 收后台 worker。
6. **插话不丢**：没赶上这一轮的插话会**如实报告**，不再静默消失。
7. **中断能打断提问**：等用户回答时收到中断会立即作废并停下（原来要等到超时）。
8. **配置链**：写盘后广播（设置改了立即生效）；3 个"幽灵旋钮"归位；
   `tool_schema_lean` 四件套登记 + 界面可开 —— **开了省约 50% 工具表字符（≈5K token/轮）**。
9. **启动一次性迁移**：旧布局会话（原来"看起来全没了"）+ 历史用量结转（原来少算）。
10. **保险库 `/vault`**：原来启动提示叫你敲一个**并不存在的命令** → 现在 `status/unlock/save` 全接上，
    密钥不外泄、解锁真生效、坏文件留档。
11. **`/team reset`**：丢弃上轮专家团进度（原来只能手动删文件）。
12. **`/trace`**：轨迹列表 / 树形渲染 / 按序回放（写端早就在记，CLI 一直没有入口）。
13. **失败路径**：`history_db` 读路径、`task_checkpoint` 读+写路径不再把失败伪装成"没有数据"；
    坏文件改名留档 `.corrupt-<时间戳>`（原来的写路径已修、读路径漏了）。
14. **便携正确性**：`restart.pending` 客户端找错目录（便携盘上永远看不到重启标记）、
    快照写到宿主机主目录、状态栏读错配置、医生建议的路径是错的 → 全部改为认**数据根**。

---

## 四、本次新增的能力与仪器

- **`/audit [名字]`**：16 项**只读**自检 —— 孤儿符号 / 工具 schema↔实现 / 配置双向核对 /
  失败路径 / 便携路径 / "审计自身静默跳过"。超线列名字，筛不到如实说没有。
- 审计仪器 6 件（`scripts/*_audit.py` + `audit_all.py`）：
  `基线单一事实源`（`scripts/audit_baselines.py`，CLI 与静态守卫共用）、
  `已核实良性清单`（`scripts/orphan_triaged.py`，每条带依据）。
- **新增 12 个测试套件**（轨迹 CLI / 审计 CLI / 保险库 / 插话生命周期 / 工具超时 /
重试 / 配置旋钮 / 模式停止 …）。
[2026-10-16 追加] 又把两个**一直没进回归**的套件收编进来：
`color_block_test.py`（色块闭合：渐变按段量化后开色=闭色）与
`shell_dialect_test.py`（命令方言路由的安全边界）-> **全量 102 套**。

---

- **命令方言路由（§72）**：Windows 上 `cmdlet`/`$env:` 自动走 PowerShell、
  POSIX 命令（ls/grep/sed/find…）自动走 Git Bash（**探到真能用**才用，探不到就给
  等价写法）；只在「命令根本没跑起来」且是**单条简单命令**时重跑，绝不重复副作用。
- **色块渐变按段量化（§71）**：`section`/`title` 的渐变条转义 103 -> 15，开色=闭色，
  `color_block_test` 收编进回归。

## 五、已知限制与**待你决定**的事（我没有擅自做）

1. **Web 控制台**：本盘前端产物**已有** ✓；若要重新构建：`cd xlly-saas\web && npm run build`（需 Node）。
2. **三个目标模式开关**目前只在 `config.toml` 里可调，界面没开放：
   `agent.goal_selfdrive` / `goal_evidence_strict` / `goal_sandbox_root`。
   —— 要开放请说一声，我登记 + 暴露 + 补用例。
3. **减法清单未执行**（删/移文件这类事我等你点头）：
   - `xlly_harness/providers/`（`failover.py` + `chain.py`，从未被 import）
   - `xlly_harness/llm/ollama_provider.py`（死类）
   - `xlly_harness/web/server.py`（退役 stdlib Web）
   - `xlly_harness/webapp/`（退役 FastAPI，7 文件）
   - 7 个无人用的辅助函数（`menu.show_help/show_logs`、`activity.clear_notification/render_line`、
     `media_picker.list_recent_files`、`turn_undo.status_line`、`spinner.run_with_spinner`）
   → 建议移入 `_attic/`，并留一份可还原清单。
4. **孤儿待办还剩 68 个**（已核实良性 10 个）：`/audit` 里直接显示"待办长度"，
   这个数字只该往下走。清单与依据在 `scripts/orphan_triaged.py`。

---

## 六、30 秒验收

```bat
启动-Windows.bat check            :: 只看环境自检（不启动任何东西）
xlly-harness\run_tests.bat        :: 全量回归：期望 102/102（本机没装 adb 时 health/quickstart 两条会红），最后打印 FAILED_LIST 为空
```

进 CLI 之后：

```
/audit            期望：16 项全部 ✓，「—— 全部在基线内」
/audit 孤儿        只看孤儿三项：死码 / 真逻辑 / 待核实
/help             88 条命令
```

Linux / macOS / Termux 用对应的 `启动-*` 脚本，语义一致。

---

## 七、留档

- 逐轮工程记录（每轮的"为什么/怎么修/怎么验"）：`xlly-harness/HANDOFF.md`（§1–§55）
- 本次迭代新增的守卫与基线的理由：`xlly-harness/tests/static_scan_guard_test.py` 与
  `xlly-harness/scripts/audit_baselines.py` 的注释里逐条写着
