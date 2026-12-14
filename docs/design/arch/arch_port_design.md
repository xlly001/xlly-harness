# port 架构设计稿：跨平台（第七个架构）

状态：**[2026-10-11] 已落地** ｜ 文件：`xlly_harness/arch/port.py`（533 行）｜ 测试：`tests/arch_port_test.py`（342 行）
定位：`priority = 55`，`needs = ("runner", "loop")`，默认架构仍是 react。

---

## 1 为什么要第七个

原来六个架构（react / plan_execute / reflexion / debate / union / probe）都在回答"怎么想"，
但它们心里都默认一件事：**「能在我这台机器上跑」＝「这事成立」**。

XLLY 是**真多平台**的：Android/Termux（手机）、Windows 便携（U盘）、Linux、macOS。
这条默认在本项目里已经被现实打过很多次脸 —— 下面这些全是**真踩过**的：

| 事故 | 根因（单平台假设） |
|---|---|
| exFAT 上 `write` 工具建新文件失败 | 以为所有文件系统都支持硬链接 |
| `run_tests.sh` 在 Windows 上跑不了 | 以为 `bash` 到处都有（WSL 里那个还是 stub，无发行版） |
| PowerShell 内联 Python/引号被吃掉十几次 | 以为引号规则相同 |
| Termux 里 heredoc 报 can't create temporary file | 以为临时目录规则相同 |
| `/data/local/tmp` 建不了子目录、`adb exec-out` 把 stderr 混进 stdout | 以为 Android 的 run-as 身份与 Linux 一样 |
| U盘 的 `runtime/` 被手机版覆盖 | 以为"运行时"是同一份东西 |

port 把**宿主能力面**当一等约束：先勘察（代码探测，不听模型自述），再要求做法带平台分支，
再在本机逐项验证，交付时**必须**声明"哪些平台验证过、哪些没验证、迁移还缺什么"。

* 治的失败模式：**单平台假设**（把"在我这儿能跑"当成"到处能跑"）
* 自身失败模式：**分支爆炸**（给每个平台都写一套、还都声称验证过）—— 压法：只在本机验证，
  其他平台一律标未验证，绝不假装全平台验证过
* 与 modes 层的分工：modes 管"允不允许动手"（审批/写权限），port 管"**这台机器上做不做得到 / 换个平台还成不成立**"

---

## 2 五阶段（SURVEY -> PLAN -> GATE -> ACT/VERIFY -> REPORT）

```
SURVEY  代码：build_profile() 组装宿主能力面（平台/家族/has_bash/解释器/权限/已知限制）
PLAN    ctx.ask(planner)：出分步骤做法，每步声明依赖哪个平台、给出分支与"本机怎么验"
GATE    代码：classify_step() 逐步判定 native / branch / host_only / impossible
        ├─ 有 impossible -> **先改写一轮**（把做不到的步骤 + 能力面喂回去）
        └─ 仍 impossible -> **ok=False**，不执行、不含糊交付（本层唯一会失败的架构）
ACT     ctx.run_loop：只跑本机做得到的步骤（受 ARCH_PORT_MAX_STEPS 限制）
VERIFY  ctx.run_loop：**用本机的手段**核实（本机没有 bash 就别写 bash）
REPORT  ctx.ask(summarizer)：交付 + 「平台矩阵」段；模型漏写就由代码补
```

---

## 3 三处硬逻辑（不调模型）

### 3.1 `build_profile()` —— 宿主能力面

复用现成的 `platforms/` 适配层（**不重造平台探测**）：`current_platform_name()` +
`safe_get_platform_adapter()` → 平台 key / 家族 / `has_bash()` / `get_python_exe()` /
`check_permissions()`，再叠加一张**代码内置的"踩坑表"** `KNOWN_LIMITS`（四平台各若干条）。
实测（本机 Windows）：`platform=win, family=win, has_bash=False, known_limits=4`。

### 3.2 `classify_step()` —— 可迁移性判定（能力标签模型）

判定依据是"**这一步需要哪些能力 vs 本机具备哪些能力**"，不是模型自述：

```
TAG_PATTERNS    做法里出现的能力标签：win / unix / termux / systemd / launchd / apt
HOST_ABILITIES  本机具备的标签：win={win,powershell} ｜ linux={unix,bash,systemd,apt}
                               ｜ macos={unix,bash,launchd,tcc} ｜ termux={unix,bash,termux,run-as}

need ⊆ able 且不含本机专有标签 -> native
need ⊆ able 但含本机专有标签   -> host_only（本机能做，迁移性未知）
本机缺一部分 + 写了本机分支    -> branch
本机缺 + 只给了别平台的做法    -> impossible（本机跑不了 -> 拦）
```

实测样例（WIN 宿主）：`读 config.toml`→native ｜ `用 bash 跑 run_tests.sh`→**impossible**
｜ `用 taskkill /T 收尾`→host_only ｜ `win: PowerShell ｜ termux: pkill`→branch。

> **设计复盘（测试一跑就露的错）**：最初按"平台族"判定，把 `bash` 这类 POSIX 通用词同时
> 算成 linux/macos/termux 三族 —— 结果"在 Windows 上用 bash"被判成 *branch（有分支）*，
> 判定形同虚设。改成**能力标签**后语义才正确：「用 bash」需要的是 unix 能力，
> 不是"linux 这个平台"。另外 `\bwindows?\b` 写成"window(s)"也匹配不到 `win:` 前缀，
> 一并修掉（`\bwin(dows)?\b`）。

### 3.3 `port_gate()` + `matrix_block()` —— 交付闸

* `impossible` 非空 -> 拦截：先改写一轮，仍不行就 `ok=False`（**不许含糊交付**）；
* `host_only` 非空 -> 交付物**必须**有「平台矩阵」段（本机验证了什么 / 其他平台未验证 /
  迁移还缺哪些分支）；模型漏写就由 `matrix_block()` 补上（判据是"有没有那段显式声明"，
  与 probe 的交付闸同一手法）。

---

## 4 三条退化路径（都不抛）

1. 计划解析不出 JSON -> 退化为"单步：目标本身"，照常执行与交付（`degraded_plan=True`）；
2. 模型/子 agent 全炸 -> `ctx.ask`/`ctx.run_loop` 各自兜住，报告用 `_fallback()` 拼（含平台矩阵）；
3. 计划里含 impossible -> 改写一轮；仍不行 -> `ok=False` + 「未执行」产出 + 平台矩阵（不是异常）。

---

## 5 evidence

`platform / family / has_bash / targets / steps / native / branch / host_only / impossible /
repair_rounds / asks / loop_calls / verified_on_host / matrix_appended / degraded_plan /
known_limits / code_gates`

`code_gates = ["build_profile", "classify_step", "port_gate"]`

---

## 6 复用与零依赖

* `platforms/`（`BasePlatform` 全家族）—— 平台探测、bash 判定、权限自检全靠它，**不重造**；
* `agents/team_engine.Budget` —— 成本闸；
* `ctx.ask`（PLAN/改写/REPORT 三个角色调用）+ `ctx.run_loop`（ACT/VERIFY 真机执行）；
* 只依赖 stdlib（`json`/`os`/`re`/`sys`），不写 print。

---

## 7 接线（4 处 + 1 个配置项）

| 位置 | 内容 |
|---|---|
| `arch/base.py` `register_defaults()` | `("port", "PortArch")` |
| `arch/__init__.py` | 七架构文档 + `__version__` 0.4.0 |
| `config.py` | `ARCHITECTURE` 注释加 `port`；新增 `ARCH_PORT_MAX_STEPS = 3`（本机实际执行的步骤上限） |
| `cli/help_text.py` | `/arch` 说明加 port |

---

## 8 验收（已跑）

```
python tests/arch_port_test.py    -> port 架构测试全部通过（8 组）
arch_base/plan_execute/reflexion/debate/union/probe/port/arch_cli -> 8/8 rc=0
python tests/run_quick.py --strict -> 全部测试通过
python bugscan/regen_scope.py && python bugscan/static_scan.py
    -> 697 文件 / 450 条；port.py、arch_port_test.py 上 0 条
```

---

## 8b 双机验证（[2026-10-11] 新增：同一组只读检查，两端各跑一遍）

第三阶段之后多了一段 **MULTI**：把同一组**只读检查**在本机与远端各跑一遍，比对结论由代码给出。

```
检查 = argv 列表（不是 shell 字符串）—— 两端各自执行，避免 shell 差异混进比对
远端 = ctx.data["remote_runner"]（注入，测试/调用方用）
       > config.ARCH_PORT_REMOTE_CMD 模板：
           ["adb","shell","run-as","com.termux","sh","-c","{cmd}"]   # 推荐：逐元素替换，
                                                                     #  {cmd} 落在单个 argv 元素
           "ssh phone {cmd}"                                          # 字符串：文本替换后整体拆词
比对 = 退出码 + 归一后的 stdout（CRLF/行尾空白/首尾空行）→ same / diff / error
```

**没配检查或没配远端 -> 阶段标 `skipped` 并写明原因**，产出里也写"未执行 + 原因"——
不假装比对过（与 `port` 既有的交付闸同一口径）；双机段由**代码**补进产出，模型不写也在。

**真实链路演练（本机直跑 vs 经 PowerShell 的同一 argv）**：

```
远端来源: 配置模板 ARCH_PORT_REMOTE_CMD
结论: 1 项一致 / 3 项有差异
  [一致]   python -V                              rc=0 输出一致
  [有差异] python -c import sys;print(sys.platform) 退出码 本机=0 远端=1（PowerShell 把 ';' 当语句分隔符）
  [有差异] python -c import os;print(os.name)        同上
  [有差异] python -c print('hello-adb-pattern')      同上
```

也就是说：机制不光能比，还**真抓到了一个平台差异**（同一 argv 换外壳后语义就变了）——
这正是 `port` 存在的理由。**真跨设备（手机）演练待设备接上**：`adb devices` 当前为空。

**真机演练结果（2026-10-11，PC ↔ vivo/Android12/Termux，python 3.14.6）**：

```
配置：
  ARCH_PORT_REMOTE_CMD     = ["<adb>","shell","run-as","com.termux","sh","-c","{cmd_shq}"]
  ARCH_PORT_REMOTE_PRELUDE = export HOME=/data/data/com.termux/files/home;
                             export PATH=/data/data/com.termux/files/usr/bin:/system/bin;
检查（两端同一 argv）：
  [有差异] python -c "import sys;print(sys.platform)"    本机 win32   ｜ 远端 android
  [有差异] python -c "import os;print(os.name)"          本机 nt      ｜ 远端 posix
  [一致]   python -c "import sys;print(sys.version_info[:2])"   (3, 14) ｜ (3, 14)
  [一致]   python -c "print('hello-dual-host')"          输出一致
结论：2 项一致 / 2 项有差异 / 0 项出错（耗时 2.0s）
整条 port 交付：7 阶段（… MULTI …）ok=True，**tokens=0**（假 runner/loop，零模型花费）
```

**真机专属的两个坑（离线测试都没暴露，因为假远端不经过真壳）**：

1. **argv 拼串要加引号**：`["python","-c","import sys;print(sys.platform)"]` 只用空格拼起来，
   交给 `sh -c` 会被重新切开（`;` 当语句分隔、括号当子 shell）→ 现在每个参数按 POSIX
   规则 `shlex.quote` ✓
2. **adb/ssh 会再解析一层**：它们把 argv 拼成一条命令交给对端壳 —— 只加参数引号不够，
   实测 `sh -c export ...` 被拆开、变成"打印所有环境变量"、命令 rc=127 →
   新增 `{cmd_shq}`（整段脚本再按外层壳转义一层）与 `ARCH_PORT_REMOTE_PRELUDE`
   （前置环境拼在同一段被引用的脚本里）。


`ARCH_PORT_CHECKS='[["uname","-s"],["python3","-V"],["getprop","ro.product.model"]]'`
`ARCH_PORT_REMOTE_CMD='["adb","shell","{cmd}"]'`

## 9 已知限制与不确定处

1. 能力标签靠**关键词**匹配做法文本，会有误判（"在 Windows 上讨论 Linux"也会被判成需要 unix 能力）——
   有意选择"宁严不宽"：误报会拦下让人复核，漏报会让单平台做法流出去。
2. 模型自报的 `platforms` 字段不一定准；判定主要看做法文本，`platforms` 只作为补充信号。
3. **真正的跨平台验证没做到**：目前只在当前宿主执行与核对，其他平台一律标"未验证"。
   XLLY 手里其实有**两台真机**（手机 + PC），下一步可以把 `port` 扩展到"双机验证"
   （同一目标在两台机器各跑一遍，比对结果）—— 那才是真的多平台验证。
4. 同一平台不同发行版/版本差异（不同 Linux 发行版、Android 版本）未细分。
5. 只做"能不能迁移"的判定与标注，**不做自动改写**成其他平台的实现（只要求给出分支）。

---

## 10 与其他六个的关系

`port` 不是替代任何一个，它管的是另外一维：**同一件事在不同宿主上的成立条件**。
用法：多平台项目默认挂 `port`（`/arch port "目标"` 或 `config.architecture = "port"`），
它内部仍然会用 `ctx.run_loop` 走现有 ReAct 循环做实际执行 —— 架构层只决定
"先勘察、要分支、本机验证、交付带矩阵"这套形态。

**下一步（若继续自研）**：`port` 的"双机验证"扩展（手机 + PC 各跑一遍对比）
比再堆一个新架构更有价值 —— 它是把"未验证"那一格真正填上。