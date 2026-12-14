# XLLY 0.34.1 —— 命令面补漏、密钥权限真落库、TUI 显示修复

> 补丁版。**没有新增能力**，只做三件事：把「文档里说做了、代码没进库」的东西真正落库；  
> 修掉几处「有入口、无实现」的假命令；修 TUI 显示。
>
> 口径：本文数字来自 `C:\xlly\xlly-portable\xlly-harness` 的实际命令输出，不引用旧文档说法。  
> 基线：分支 `feature/uia-recording`，上一版 HEAD `41aa86184`（0.34.0），本版前一个提交 `4706fcf5f`。

---

## 零、为什么是 0.34.1 而不是 0.35

`docs/ai/NEXT-PHASE.md` §2.4 的 0.35 验收，实测对照：

| 验收项        | 要求                              | 实测（本版前）                           | 结论      |
| ---------- | ------------------------------- | --------------------------------- | ------- |
| TUI 拆模块    | `tui_loop.py` ≤ 800 行           | **6080 行**                        | 差 7.6 倍 |
| `/v1` 契约收口 | UI 代码 0 处硬编码 `/v1`              | `tui_loop.py` 里 `_req("` **27 处** | 未做      |
| 入口矩阵       | `cli/tui/web` 在 Win + Linux 各实跑 | 未做                                | 未做      |
| 契约测试       | 149 条路由覆盖表                      | 未做                                | 未做      |
| WebUI 收敛   | 只留 `xlly-saas`，其余归档             | 未做                                | 未做      |
| 版本位        | 四处一致 `0.35.0`                   | `0.34.0`                          | 未做      |

本版只推进了第 6 条「共享视觉/行为」的一部分（TUI 框线全部收口到 `ui_spec.GLYPHS`）。  
**0.35 未启动。**另外 `HANDOFF.md:52` 写明「0.34 全部达标前 0.35/0.36/0.37 不启动」，  
而 0.34 的 A.3（密钥历史清理）本版仍未做，见 §七。

---

## 一、命令面：`/tasks` 从「有入口无实现」到真能跑

`/tasks` 一直出现在 HELP 里，但行式 CLI（`xlly` 交互面）**从来没有实现**，  
敲下去落到「未知命令」分支；同一个接口 TUI 侧栏一直在读。

| 位置                      | 改动                                                           |
| ----------------------- | ------------------------------------------------------------ |
| `client/api.py`         | 新增 `XllyClient.tasks()`（`GET /v1/tasks`）。以前只有 wui 自己拼 `_req` |
| `cli/slash_commands.py` | 新增 `/tasks` 分支：`✓/·` 标记 done、`id` 左对齐、空清单给「当前会话没有待办」         |

这是和 TUI「菜单里的命令是假的」同一个病：**命令面登记了入口，但没有实现**。  
本版把 CLI 这一处一起补掉。

---

## 二、密钥权限收口（0.34 A.4）：0.34.0 说做了，但没进库

`RELEASE-0.34.0.md` §6.1 写「A.4 Windows ACL 本版已补」，并附了完整改动表和 FAT32 说明。  
**实测上一版 HEAD `41aa86184` 上 `config_loader.py` 仍是裸 `os.chmod(SECRETS_PATH, 0o600)`** ——  
那批改动（含 `tests/secret_perm_test.py`）一直留在工作区，从未提交。  
发布说明描述了没落库的代码，这是本版要补的第一类窟窿。

本版真正落库：

| 位置                          | 改动                                                                                   |
| --------------------------- | ------------------------------------------------------------------------------------ |
| `platforms/base.py`         | 新增 `secure_file(path) -> (ok, detail)`：POSIX 走 `chmod 600`                           |
| `platforms/win/adapter.py`  | 覆盖为 `icacls /inheritance:r /grant:r <用户>:F SYSTEM:F Administrators:F`，并**回读 ACL 复核** |
| `config_loader.py`          | 新增 `_apply_mode()`；`_write_file(..., chmod=0o600)` 与 `_ensure_secrets_file()` 改走它    |
| `tests/secret_perm_test.py` | 新增，已登记进快组                                                                            |

为什么必须回读：`icacls` 在**不支持 ACL 的卷上照样返回 0**。实测仓库所在 `E:` 是 FAT32，  
设完仍是「未设置任何权限。所有用户都具有完全控制权限。」即**无 DACL，任何本地账户可读**。  
只看返回码会把这种情况报成「已收口」。`secure_file()` 现在把这种卷**如实报失败**，  
测试也钉住了「结论必须与卷的真实能力一致」。

---

## 三、TUI 显示修复（提交 `4706fcf5f`）

| 问题         | 根因                                                                 | 修法                                                                 |
| ---------- | ------------------------------------------------------------------ | ------------------------------------------------------------------ |
| 展开内容块花屏    | 外部输出带 CRLF/Tab，`\r` 在真终端把光标拉回行首覆盖内容                                | `clean_text()` 入口清洗 + 帧级兜底；清洗正则**必须跳过 ESC(0x1b)**，否则配色被吃掉          |
| 菜单里的命令是假的  | 斜杠面板把 Enter 无条件当成「选中设置项」，`/exit` 之类永不执行                            | 命令面板/斜杠菜单现在真的执行命令                                                  |
| 工具都显示同一个字符 | 图标表只有 15 条硬编码，112 个工具仅 7 个命中，其余全退化成 `◇` + 灰色                       | 按 `ui_spec.tool_role()` 的 9 类别取图标与上色，新工具自动归类；未知工具按名字哈希稳定分派，永不为 `◇` |
| 边框风格撕裂     | 框线全硬写 Unicode，ASCII 终端下轨道降级成 `\|`、框还是 `╭╮╰╯`                       | 定边框规则：浮层圆角 `╭╮╰╯`、表格方角 `┌┐└┘`、正文轨道 `▌`；**一律经 `U.glyph()` 取**       |
| 确认框盖住全部上下文 | `is_box` 恒为 `False`，`overlay_dialog`/`dialog_box_lines` 是从未被调用的死代码 | 5 种确认框改走居中圆角浮层；提示单独一行不塞边框；渲染与鼠标命中共用 `_overlay_geometry`；最多占 n−1 行  |

新增 `tests/tui_display_audit.py`（24 状态 × 6 尺寸，查越界/控制字符残留/ANSI 断裂/侧栏错位），已登记进快组。

---

## 四、门禁修复：快组不再卡死

`tests/run_quick.py` 用 `subprocess.run(cmd)` 不重定向 stdin，子进程继承父进程的终端 stdin。  
`cli_run_test.py` 的 T8「空提示词」会走到「非 TTY 从 stdin 读提示词」分支 ——  
**在本机终端里跑就永远等一行输入**。实测快组卡死 37 分钟无输出，  
`cli_run_test` 之后的几十个套件一个都没跑。CI 里 stdin 恰好是 `/dev/null` 才没暴露。

修复：`subprocess.run(..., stdin=subprocess.DEVNULL)`。  
验证：同一测试在 `stdin=/dev/null` 下 `< 1s` 通过（rc=0），继承终端 stdin 则无限等待。

---

## 五、版本位（四处，本版全部同步）

| 文件                            | 行  | 值                     |
| ----------------------------- | -- | --------------------- |
| `pyproject.toml`              | 7  | `0.34.1`              |
| `xlly_harness/__init__.py`    | 1  | `0.34.1`              |
| `xlly_harness/cli/tui_app.py` | 48 | `VERSION = "0.34.1"`  |
| `xlly_harness/tools/files.py` | 40 | `_BAK_TAG = "0.34.1"` |

> 0.34.0 发布时第四处 `_BAK_TAG` 漏改（`RELEASE-0.34.0.md` §五 自己记了这条），  
> 本版连同升版一起补上。备份文件名后缀会跟着变成 `<name>.bak-0.34.1-1`，  
> **旧备份不会被自动清理**，只是新备份用新后缀。

---

## 六、验证

| 项          | 命令                                          | 结果                                 |
| ---------- | ------------------------------------------- | ---------------------------------- |
| 版本位四处一致    | grep 四个文件                                   | [ok] 均 `0.34.1`                    |
| 敏感文件权限     | `python tests/secret_perm_test.py`          | [ok] 通过；如实报「卷不支持 ACL（FAT32/exFAT）」 |
| 命令注册一致     | `python tests/cli_command_registry_test.py` | [ok] HELP / 原生视图 / leader 开关一致     |
| 命令面契约      | `python tests/cli_run_test.py`              | [ok] 通过（stdin 掐断后 `< 1s`）          |
| 会话命令面      | `python tests/cli_slash_sessions_test.py`   | [ok] 通过                            |
| /help 子命令段 | `python tests/cli_help_surface_test.py`     | [ok] 通过                            |
| TUI 交互层    | `python tests/tui_app_test.py`              | [ok] 125 例                         |
| TUI 显示审计   | `python tests/tui_display_audit.py`         | [ok] 24 状态 × 6 尺寸                  |
| TUI 渲染核心   | `python tests/tui_render_test.py`           | [ok] 通过                            |
| 命令审计       | `python scripts/tui_cmd_audit.py`           | [ok] 89/89 有效                      |
| 探索式        | `python scripts/tui_explore.py`             | [ok] 1500 步                        |
| 真 PTY      | `python scripts/tui_pty_smoke.py`           | [ok] 10 项                          |

---

### 6.1 快组在本机**未全绿**（对照实验，非本版引入）

`python tests/run_quick.py` 在本仓库（位于 **E: 便携盘，FAT32**）实测 **22 / 188 套件红**。  
为判断是不是本版引入，做了同代码换盘的对照：

| 组合    | 代码          | 盘/文件系统       | 那 20 个"本版多出的红项"     |
| ----- | ----------- | ------------ | ------------------- |
| 本版快组  | `f63279943` | **E: FAT32** | **20 红**            |
| 基线快组  | `41aa86184` | C: NTFS      | 0 红（全套仅 6 红，与本版无关项） |
| 基线逐个跑 | `41aa86184` | **E: FAT32** | **12 红**            |

> 同一份基线代码，放 NTFS 全绿、放 FAT32 红 12 个 ——  
> 这 12 个（`file_diff_guard` / `jobs_persistence` / `learning_sink` / `log_redact` /  
> `plugin_state` / `shell_dialect` / `shell_quote` / `task_checkpoint` /  
> `test_mode_orchestrator` / `test_plan_mode` / `turn_snapshot` / `upgrade_v0281`）  
> **是 FAT32 造成的，不是本版代码**。
>
> 余下 8 个（`batch_task` / `ckg_offline` / `failure_loop_e2e` / `goal_web_e2e` /  
> `model_routing` / `no_work_gate` / `open_encoding_guard` / `subprocess_timeout_guard`）  
> 在 E 盘基线上**单独跑是绿的**，只在快组顺序跑时红 —— 高度怀疑是  
> `behavior_test` 失败后的状态污染 + 本机沙箱的 `safe-delete` 批量删拦截  
> （快组输出里可见 `[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED]`），  
> **本版未 100% 证实**，列为待查。

已知与代码无关的环境噪声：`behavior_test` 红在  
`AssertionError: 就绪能力过少（tasks=ok, pdf=no, vision=no）`（本机缺 pdf/vision 依赖，  
基线同样红）；另有 `Tunnel connection failed: 502` 网络重试。

**结论：回归应跑在 NTFS 上。**FAT32 上"红"不等于代码有问题，但也不是绿灯。

---

## 七、本版**没有**做完的部分（如实记）

| 遗留                 | 实测证据                                                                                         | 后果                                                                            |
| ------------------ | -------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| **密钥仍在 git 历史里**   | `git log --all -- data/secrets.toml` 仍返回 2 条：`81f5ada2a`（0.30.0 首次写入）、`8bdec9bde`（0.34.0 删除） | 任何人 clone 后 `git show 81f5ada2a:data/secrets.toml` 可取回原文。**索引干净 ≠ 泄露已止**      |
| 历史清理未执行            | 工具 `scripts/history_scrub.py` 已写好（默认预演、`--go` 才动手、自带 bundle 备份），**本版未运行**                    | 0.34 的 A.3「二选一」仍未执行                                                           |
| 密钥轮换未验证            | 轮换是仓库外动作                                                                                     | 按「曾入库即视为泄露」的口径仍应轮换                                                            |
| **U 盘上密钥权限物理做不到**  | `secret_perm_test` 实测 `E:` 为 FAT32，`icacls` 设完仍是「未设置任何权限」                                    | 「密钥只有本人可读」在 FAT32/exFAT 上**做不到**。三条路：① 数据根放 NTFS；② 密钥加密存盘；③ 明确接受并写进文档。**需拍板** |
| 0.34 的 B.2/B.3/C/D | per-peer secret 轮换吊销、TLS SPKI 指纹、发现/编队加固、四系统 real 矩阵                                         | 均未做，0.35 不启动                                                                  |

---

## 八、FAT32 便携盘怎么办（需拍板）

`E:` 这块便携盘是 FAT32（0.34.0 实测，卷序列号 `1EED-2B43`）。它不是"配置没调好"，  
是**文件系统本身没有这些能力**，所以问题分两类，解法不同。

### 8.1 硬限制清单（会持续制造"假故障"）

| 限制                | 后果                                                                    |
| ----------------- | --------------------------------------------------------------------- |
| **无文件级权限（无 ACL）** | 密钥文件做不到"只有本人可读"（§七）                                                   |
| **mtime 精度 2 秒**  | 靠"文件新鲜度"判断的逻辑会不稳 —— `file_diff_guard` 的写前新鲜度校验正属此类，这是 §6.1 那批红项的高疑似根因 |
| 单文件 ≤ 4 GB        | 大日志 / 大 SQLite 库 / 模型文件会撞墙                                            |
| 无符号链接、无硬链接        | 依赖 link 的工具静默失败                                                       |
| 无稀疏文件             | —                                                                     |

### 8.2 三条路（互斥，选一条）

| 方案               | 做法                                                         | 代价                                                    | 适用                 |
| ---------------- | ---------------------------------------------------------- | ----------------------------------------------------- | ------------------ |
| **① 数据根迁 NTFS**  | `XLLY_DATA` 指向本机 NTFS 盘                                    | **失去便携性**（换机要重配）；macOS 对 NTFS 默认只读；Termux 需 `ntfs-3g` | 只在 Windows 桌面用     |
| **② 密钥加密存盘**（推荐） | `secrets.toml` 内容加密（口令或 `device_id` 派生密钥），读时解密；权限位不再承担保密职责 | 要改 `config_loader` 读写路径 + 定密钥派生方案；口令忘了就解不开            | **跨平台普适，便携场景唯一真解** |
| **③ 明确接受并写进文档**  | U 盘场景接受"同机其他本地账户可读"，在 `/doctor` 与说明里明示                     | 安全性不提升，只是不再假绿                                         | 临时过渡               |

> 建议 **②**：便携盘的定位是"插到任意电脑/手机就能用"，而 NTFS 在 macOS 只读、  
> Termux 要额外驱动 —— ① 与便携性直接冲突。② 是目前唯一在四个系统上都成立的解。

### 8.3 回归该跑在哪

**跑在 NTFS 上。**在 FAT32 上跑快组会有一批红（§6.1 实测 12 个），  
这些红不代表代码有问题，但也**不能当绿灯**。 portable 场景下建议：  
代码回归放本地 NTFS 工作副本，U 盘只做运行载体。

---

## 九、复核命令

```bash
grep -rn "0\.34\.1" pyproject.toml xlly_harness/__init__.py xlly_harness/cli/tui_app.py xlly_harness/tools/files.py
git log --all --oneline -- data/secrets.toml      # 仍应有 2 条（见 §七）
python tests/secret_perm_test.py
python tests/cli_command_registry_test.py
python tests/tui_app_test.py
python tests/tui_display_audit.py
```
