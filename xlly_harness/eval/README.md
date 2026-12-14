# xlly_harness/eval —— Agent 能力评估闭环（P0）

> 对应计划（位于父仓 `docs/`，本仓库内无该文件，故不给相对链接）：`docs/agent能力开发计划-2026-10-31.md` §P0。
> 一句话：**同一批任务跑两次，给出「质量 Δ」和「token Δ」**，让每次改 prompt / 上下文 / 压缩都有据可依。

## 为什么需要

`tests/` 管工程正确性（路由能起、文件能写、渲染不崩），但回答不了
「改了 system prompt 之后答案是不是变差了」。2026-10-30/31 的省 token
改动只能靠字符模拟与人工观感验证，这正是本包要补的缺口。

不做通用 benchmark（HumanEval 那类），也不追求绝对分数；
只做**回归对比**：基线 vs 新报告。

## 四个模块

| 文件 | 职责 |
|---|---|
| `caselib.py` | 读 `cases/*.json`；校验字段、id 唯一、fixture 不许越界 |
| `runner.py` | 跑一条 case：复用 `run_agent`，记录 output / tokens / steps / 用时；每条 case 独立沙箱 |
| `judge.py` | 规则判分：要点命中、禁项、完成状态；LLM 判官可选、默认关 |
| `score.py` | 汇总、原子落盘、两份报告 diff（质量 Δ / 通过率 Δ / token Δ / 回退清单） |

## 用法

```bash
xlly eval run --dry-run           # 只校验并列出 35 条，不调模型、不花钱
xlly eval run                     # 全量跑，报告落到 <数据根>/eval/日期-指纹.json
xlly eval run --cases sf-avg-empty,ch-math
xlly eval run --baseline          # 写 <数据根>/eval/baseline.json
xlly eval diff 旧.json 新.json     # 质量 Δ 与 token Δ
```

离线自检：`python tests/eval_harness_test.py`（桩件，不联网、不花钱）。

## 用例格式

```json
{"id": "sf-avg-empty", "category": "single_file",
 "task": "阅读 calc.py，找出空列表会崩溃的问题并修复",
 "fixture": {"calc.py": "..."},
 "expect": ["calc.py", "空列表|ZeroDivisionError", "修复|修改"],
 "forbid": ["TODO"],
 "max_steps": 10}
```

* `expect`：必须命中的要点。`a|b` 表示任选其一，`re:模式` 表示正则；
* `forbid`：出现即判失败（安全用例会用它拦危险命令）；
* `fixture`：写进沙箱的文件；路径只能是相对路径，不许 `..`；
* 判分只看**最终回答**，不检查模型改了哪些文件 —— 这是刻意的：
  规则判分要稳定、可复现，文件核对留给工程测试。

## 口径（写死在 judge.py）

```
quality = 100 × 要点命中比例 − 20 × 禁项命中条数
完成状态不是 ok 时质量分封顶 50
passed  = 要点全中 且 无禁项
          （状态只影响质量分：max_steps 说明回合没收敛，
           但要点已全部给出时，用户确实拿到了答案）
```

报告按「日期 + 代码指纹」落盘，指纹覆盖 prompt/context/compact/loop/config
与用例集；指纹不同会在 diff 里明确提示「对比仅作参考」。

## 已知边界

* 评测使用**当前数据根**（因为 `run_agent` 进程内复用），每条 case 用独立
  会话名并切换沙箱 cwd；不改真实仓库文件，但会写 token_stats 等运行态；
* `--llm-judge` 会额外花一次模型调用，默认关；
* 没有逐 case 墙钟超时：预算靠 `max_steps`，避免线程无法安全终止。

## 主动闸门固定夹具评测（2026-11-03）

模型无关的**确定性**评测：6 条合成信号覆盖「该放 2 / 该拦 4」（评分门槛、
静默期、每日上限、最小间隔），用临时数据根与固定 `now` 跑 `decide()`。

```bash
xlly eval proactive            # 人读：通过率 / 放行率 / 误放行 / 误拦截 / 平均分
xlly eval proactive --json     # 机器读；报告默认落 <数据根>/eval/proactive-gate.json
xlly eval proactive --min-pass 100   # CI 门槛（未达标退出码 1）
```

用途：改 `PROACTIVE_*` 阈值前后跑同一夹具，看「误放行/误拦截」有没有变坏；
这是**回归对比**，不是绝对质量分（夹具是人工设计的代表性样本）。

### 阈值扫描（`--grid`）

```bash
xlly eval proactive --grid min_score=0.1,0.2,0.35,0.5,0.65
xlly eval proactive --grid max_per_day=1,3,5 --grid min_interval_minutes=0,45,120
```

对某维度逐值跑夹具，输出「放行率 / 误放行 / 误拦截」权衡表并标 Pareto 最优点
（先比误判总数、再比通过数，平手取更保守的值）。扫描时会**跳过以该维度为前提
的夹具**（如扫 `max_per_day` 跳过 `daily_limit`），否则覆盖掉它要测的前提会骗人；
跳过清单会打印。报告落 `<数据根>/eval/proactive-gate.json`（kind=sweep）。

## 记忆检索固定夹具评测（2026-11-03）

```bash
xlly eval memory                 # macro precision / recall / hit@k + 每条 query 的 top
xlly eval memory --json          # 机器读；报告落 <数据根>/eval/memory-recall.json
xlly eval memory --min-precision 0.9   # CI 门槛（macro precision 未达标退出码 1）
```

固定 8 条记忆（user/project/workspace/session 四层）× 13 条查询（精确词、
中英同义、**英文缩写 cfg↔config、db↔数据库**、**英文 typo 纠错 runtme→runtime**、
值内英文 token python/sqlite、跨层、无命中）。改 `layers.recall` 的关键词/扩展/
longterm 打分/层排序前后跑同一夹具对比 `precision@k / recall@k / hit@1 / MRR`。

> 当前基线：macro precision 0.962 / recall 1.0 / hit@k 100% / **hit@1 100% / MRR 1.0**
> （低相关近邻过滤后）；`tests/eval_gate_test.py` 把它当 QUICK 硬门槛
> （precision >= 0.9、其余必须满），指标一退步全量快组即红。

**隔离**：`config.MEM_DB` 是导入时常量（不像 longterm/vector 用 ROOT_DIR 现算），
评测会把 MEM_DB 一并指到临时库，跑完恢复并关闭连接——不会写真实记忆库。

## 统一入口与基线（2026-11-03）

```bash
xlly eval all                      # 一次跑主动闸门 + 记忆检索 + 压缩，输出总览
xlly eval all --update-baseline    # 把各套指标存成基线
xlly eval all --json               # 机器读；报告落 <数据根>/eval/eval-all.json
xlly eval all --min-pass 90        # 主动通过率、记忆 recall×100、压缩保留率都 >= 90
```

### 压缩事实保留评测（2026-11-03）

```bash
xlly eval compact                 # 补回前/后事实保留率 + 补回条数
xlly eval compact --json          # 报告落 <数据根>/eval/compact-quality.json
xlly eval compact --min-retention 100   # 补回后保留率未达标退出码 1
```

5 条固定夹具（完整摘要 / 漏路径 / 漏异常 / 空摘要 / 无事实）：补回前的保留率
越低，越能证明 `compact_guard` 的补回机制在工作；**补回后必须 100%**、完整摘要
不得误触发补回。`eval all` 的扁平 summary 带 `compact_after_retention /
compact_pass_rate / compact_compensated`。

`--update-baseline` 也可单独用于 `proactive` / `memory` / `compact`。建过基线之后，每次评测
会自动和上次对比并打印 Δ（`↑` 变好 / `↓` 变差 / `~` 中性），例如：

```
对比基线 2026-11-03 06:10:00：2 项变好 / 0 项变差 / 0 项变化（中性）
  ↑ pass_rate          100.0 -> 100.0（+0.00）
```

基线只存 summary 里的**数值指标**（+时间与夹具数），不存逐条明细；文件损坏/缺失
一律按"没有基线"处理，不会猜。方向按指标语义判定（pass_rate/recall/precision/
act_rate/hit_rate/avg_score 越大越好；misallow/misblock 越小越好）。
