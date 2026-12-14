# XLLY Agent 升级报告 0.28.0 -> 0.28.1

> 生成时间：2026-10-10
> 依据：本轮对 agent 本体的实测审计（架构 / 代码质量 / 安全 / 记忆学习 / 自主编排四路独立复核）
> 原则：只修**实测复现过的**问题，每条都要有回归测试证明改完有效

## 0. 一句话

本轮修了 **6 个实测复现的真缺陷**，其中 2 个是能力级（子 agent 拿不到工具、
情节记忆只写不读），并新增 1 个回归测试套件（53 个套件全绿）。

---

## 1. 缺陷与修复

### 1.1 【P0·安全】"改自身代码"判据只认旧包名

- **实测**：`safety/permission.py:100-107` 的 `_DEV_CMD_RE` 只匹配 `xlly_agent`，
  而包在 2026-10-02 已改名 `xlly_harness`。于是 full 档下
  `echo x >> xlly_harness/config.py`、`rm -rf xlly_harness`、
  `python -c "open('xlly_harness/tools/shell.py','w')"` **全部返回 allow** ——
  这条"任何档位都要确认"的铁律对现役代码名完全失效。
- **修法**：包名收敛为命名组 `xlly[_-](?:agent|harness)`，覆盖写入/删除/移动/原地编辑
  四类动作；并补了"用解释器改源码"的形态（`open|write|writelines|replace|remove|rmtree`
  + 路径含包名）。刻意不单看包名，避免误伤 `python -c "import xlly_harness"` 这类只读用法。
- **验证**：12 个应拦用例全部拦下（含两代包名各 4 例），7 个应放行用例零误伤。

### 1.2 【P0·数据】`append_file` 是全项目唯一没有写保护的写入路径

- **实测**：`tools/files.py` 的 `_append` 只有 `open(p,"a")` —— 对比 `_write` 缺
  freshness 校验、缺 diff 确认、缺工作区外备份。`decide("append_file", {"path": r"C:\Windows\...\hosts"})`
  直接 `allow`。它能改任意可写文件，包括 `secrets.toml`。
- **修法**：三条保护与 `_write`/`_edit` 对齐，diff 预览按"追加后"的形态给。
- **验证**：未读过拒绝 → 读过放行 → 被外部改动后再次拒绝 → 开关能关 → 工作区外留 `.bak`。

### 1.3 【P0·安全】HTTP 面未配 token 时恒放行

- **实测**：`server/app.py:191-195` `if not tok: return True`。`/v1/tools/call` 直接进
  `registry.execute`，默认档下 `decide()` 返回 allow，**不弹审批** ——
  任何本机网页/进程可执行全部 540 个工具（含 `run_shell`）；绑定地址又能用
  `XLLY_HOST`/`--host` 改，而 `tools/pc_link.py:449` 的引导文案还在建议 `--host 0.0.0.0`。
- **修法**：① 未配 token 时**只信任回环来源**（IPv4/IPv6/IPv4-mapped 都识别，
  判不出来时 fail-closed）；② 对外绑定且无 token 时**拒绝启动**并打印可复制的修法。
  本机自用体验一丝不变（回环照旧放行）。
- **验证**：6 个地址判定用例 + 启动守卫存在性；非回环必须带 token。

### 1.4 【能力级】子 agent 拿不到工具 —— `/goal` 多步目标报废的根因

- **实测**：`tools/registry.py` 的自愈守卫只在 `get_tools()` 里，而子 agent
  （`agents/orchestrator.run_one`、`team_engine`、`autopilot`）直接
  `from ..tools.registry import execute`，**从不调用 `get_tools()`** —— 那处自愈对它们是空门。
  生产物证：`data/goals` 下 10-09 三条独立记录都是"缺 sandbox_run/shell 类工具"，
  汇总 **21 done / 23 failed**（done 多半是"拆解失败退化成单步"）。
- **修法**：`execute()` 是执行唯一出口，在这里也收一次口（幂等）；并且"未知工具"分支
  **先自愈再判错**，避免把"注册表还没装"误报成"能力不存在"。
- **验证**：冷启动探针（只 import registry、从不调 load_builtin）→
  `BEFORE=0 AFTER=540`，`read_file` 真的返回了文件内容。

### 1.5 【能力级】`find_tools` 对中文全部失效

- **实测**：原实现是"按空格切词 + 子串匹配英文名/描述"。
  `find_tools("查后台任务")`、`("跑测试")`、`("浏览器截图")`、`("改配置")`、`("断点续跑")`
  **5/5 全部返回「未找到」**。模型想查后台任务却摸不到那 13 个 `job_*` 工具，
  只能干等或重复起任务。这是"不知道自己不知道"最典型的一种故障。
- **修法**：加一张中文口语→英文词根的映射表（不引第三方分词库，守住零依赖铁律），
  整词优先、再退 2 字子串；一个词都没命中时**给类目分布**而不是只甩前 40 个名字。
- **验证**：13/14 中文查询命中（原先 0/5）；`"自己修bug"` 也在补了"自我/修复"映射后命中。

### 1.6 【能力级】情节记忆只写不读

- **实测**：`episodic.db` 93 条真实情节记忆，**全仓没有一个注入点**，
  `accesses` 全为 0 —— 即 `recall()` 从未成功返回过一条。用户说"我上次跟你讲过"，
  上下文里一个字都没有，只能指望模型自己想起来调 `episode_recall`（那是文字提示，不是机制）。
- **修法**：把 `recall()` 接进 `runtime_snapshot()`，按**本轮用户输入**召回 top-N
  注入快照。顺带修两个实测问题：
  - 整句 LIKE 永远召回不到（"端口那块我们最后怎么定的？"作为子串不存在）→
    改为关键词抽取（英文词 + 中文 2~4 字片段，长片段优先）多轮召回合并去重；
  - `recall()` 返回五元组 `(score, id, scope, summary, detail)`，摘要在下标 3，
    取错位置会得到空注入（实测踩过）。
- **验证**：正例 3 组命中、负例 2 组（无关输入 / 空输入）零误伤；
  `accesses` 被真实回写（衰减算法"越用越记得牢"这才跑起来）；开关可关；单次耗时 8ms。
- **开关**：`[memory] episodic_inject` / `episodic_inject_top`（默认开 / 2 条），
  已接进设置界面。

---

## 2. 测试与验收

| 项目 | 结果 |
|---|---|
| 新增回归套件 | `tests/upgrade_v0281_test.py`（A~F 六组，40+ 断言） |
| 全量快组实跑 | **53 / 53 通过** |
| 清单漂移（`--strict`） | 通过（`run_tests.sh` 与 `run_quick.py` 两份清单一致） |
| 整包语法 | `compileall` 退出码 0 |
| 版本 | `pyproject.toml` / `__init__.py` 均为 0.28.1（运行时 import 一致） |

**顺手修的两个测试自身缺陷**（都不是本轮改动引入，而是测试第 2 次跑必红）：

1. `file_diff_guard_test.py` 的"新建文件不拦"用例：`tmpdir()` 是**持久**目录，
   上一次运行留下的同名文件让"新建"这个前提不成立。现在用例自己保证前置条件。
2. 同一文件里备份名写死 `.bak-0.28-N`，版本一 bump 就红。改为从被测模块取
   `F._BAK_TAG`，测试跟随版本。

---

## 3. 本轮**没有**动的东西（如实说明）

- **真实模型链路未跑**：所有验证都是离线/注入式的，没有产生模型调用费用。
- **`learning_loop` 的 `SINK`/`FEEDBACK` 两个开关当时默认关** ——
  **⚠️ 本条已被 0.28.2 推翻，读的时候不要按它行事**：
  0.28.1 关着它们，是因为当时的判据是"工具结果 preview 是否以错误前缀开头"，
  而全库有 160 个**成功**结果也以 `[!!]` 开头，打开会写**编造**的失败教训。
  0.28.2 把判据换成"读 trace 里结构化的成败"之后，两个开关**已改为默认打开**
  （`xlly_harness/config.py` 的 `LEARNING_SINK` / `LEARNING_FEEDBACK` 均为 `True`，
  `config_loader.py` 的 DEFAULTS 同值）。
  也就是说：**现在每回合的真失败会自动沉淀成经验，并参与后续注入** ——
  与本文件当时的描述相反。要看当前口径请读 0.28.2 与 `growth/learning_loop.py`。
- **`tools/registry.py:474 execute()` 引用的行号已因本次改动下移**，
  文档里若引用过该行号需重新核对。
- 安全面的其余结论（`vault` 自造流密码、`auto_approve.log` 明文参数、
  `config_loader.redact` 覆盖面小于密文面、`append_file` 之外的 TOCTOU 窗口）
  本轮**未动**，已在审计报告里列明。

---

## 4. 下一轮候选（按 ROI）

1. **学习闭环换判据后打开 SINK**：用结构化 trace 的成败替代前缀猜，让失败真正沉淀。
2. **文件写入改原子替换**（`os.replace`）消除 TOCTOU 窗口。
3. **`grep` 层加"架构破损"回归**：用 `ast` 含函数体内 import 扫 `tools -> cli` 反向依赖。
4. **记忆注入预算可配置**（现在 `agent/prompt.py` 写死 1200 字符，
   而 workspace 层有 38 条记忆基本进不去）。
5. **`git rm -r --cached` 清理已入库的 `xlly_agent.bak-1002-1521` 与 `runtime/`**
   （317 + 2804 个文件，`.gitignore` 对已跟踪文件无效）。

---

*本报告所有结论均可按所标 `文件:行号` 回溯；回归测试可复现。*