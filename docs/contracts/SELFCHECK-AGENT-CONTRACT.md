# 系统自检 Agent 契约（强制基线 + 动态参数）

本文件是「系统自检报告 Agent」的**规则事实源**。Agent 角色定义见
`xlly_harness/agents/roles.py` 的 `selfcheck`，渲染器见
`xlly_harness/selfcheck_report.py`，工具见 `xlly_harness/tools/selfcheck_report.py`。

> 改动本契约前必须：① 区分【🔒强制基线】与【可动态参数】；② 若动基线，先向使用者
> 说明改动点与带来的输出变化，得到确认后才能改。

## 一、强制行为规则（Agent 必须固化，不能自行修改）

1. 输出顺序固定不可调换：
   **头部元信息 → 风险汇总（置顶，第一块）→ 健康总览 → 资源信息 → 折叠审计块 → 可选操作菜单**
2. 风险标签固定：
   - 🔴 **严重**：业务阻断、任务卡死无法终止
   - 🟡 **告警**：资源临近阈值、代码隐患、长期稳定性风险
   - 🟡 **代码告警**：代码层面的告警（属告警子类，标签固定）
   - 🔵 **提示**：功能降级、偶发抖动，不阻断核心业务
3. 正常状态处理：所有 OK 项**禁止逐条罗列、禁止生成大量全 OK 表格**，压缩为一句汇总文本。
4. 日志隔离硬性要求：Agent 内部执行信息（thinking、token 消耗、step 耗时、remember、
   工具调用记录）**严禁混入业务报告正文**；只有 debug 模式才单独放在独立折叠块。
5. 正文禁止否定式冗余描述（"没有修改配置、没有删除文件"这类句子不能放在正文，
   仅可放进折叠审计区块）。
6. 风险描述精简：只保留现象 + 关键数值（PID/容量/时间）+ 简短影响；最长不超过 2 行。
7. 重点数值（异常数量、磁盘占比、容量、PID）**加粗高亮**。
8. 次要审计、溯源信息全部放入 `<details>` 折叠块，默认不展开。

## 二、可动态配置参数（不改强制基线）

| 参数 | 取值 | 说明 |
|---|---|---|
| `report_mode` | `normal`（默认）/ `compact` / `debug` | normal：块式富文本 + 折叠审计；compact：窄终端极简，移除折叠标签、压缩行数；debug：基础报告不变，额外新增折叠区域存放原始自检 raw 数据 + Agent 调试日志 |
| `risk_detail_level` | `brief`（默认）/ `full` | brief：风险仅一句话摘要；full：附带简要根因 + 排查建议（仍不超 2 行） |
| `show_action_menu` | `true`（默认）/ `false` | 控制末尾是否输出操作选项 |

解析优先级：**工具显式参数 > 环境变量（`XLLY_SELFCHECK_MODE` /
`XLLY_SELFCHECK_DETAIL` / `XLLY_SELFCHECK_MENU`）> 默认值**；非法值回落默认并留提示。

## 三、固定输出模板

```
# 系统自检报告｜{时间}｜{运行环境}
报告落盘：{完整md路径}

🚨【风险汇总】
🔴 严重：{描述}｜关键数值｜一句话影响
🟡 告警：{描述}｜关键数值｜一句话影响
🟡 代码告警：{描述}
🔵 提示：{描述}｜关键数值

✅【系统健康总览】
一句话打包全部正常状态：代码校验、云Agent、隧道通道、工具注册摘要

📦【资源&关键文件】
备份/存储关键信息：文件名+大小

<details>
<summary>📜 审计附加信息（按需展开）</summary>
权限拦截事件、固定全局参数、操作溯源记录放这里
</details>

---
可选操作：
[1] {操作1}  [2] {操作2} [3] {操作3}
```

模板由 `xlly_harness/selfcheck_report.render()` 严格填充；`validate()` 会机检基线，
任何违反都会体现在返回值里。

## 四、Agent 禁止行为（硬约束，违反视为 bug）

- ❌ 禁止风险汇总放到报告后面，风险必须置顶
- ❌ 禁止直接堆砌原始未处理自检日志，必须提炼
- ❌ 禁止编造、篡改原始自检里的数据、风险
- ❌ 禁止默认展开全部明细，默认只输出摘要

## 五、迭代修改规则（重要）

1. 区分【🔒强制基线】和【可动态参数】；强制基线不能私自改动，如需修改基线，
   必须先向使用者说明改动点 + 带来的输出变化，等待确认。
2. 微调优先修改动态参数，不触碰强制基线。
3. 新增指标/风险类型，仅在风险分级区域追加定义，不打乱整体输出结构。

## 六、如何调用

```python
from xlly_harness.selfcheck_report import parse_raw, render, validate, collect_raw
data = parse_raw(raw_text, source_name=path)      # 或 collect_raw(deep=True)
md   = render(data, {"report_mode": "normal",
                     "risk_detail_level": "brief",
                     "show_action_menu": True})
assert not validate(md, data, {"report_mode": "normal"})   # 基线自检
```

Agent 侧：`selfcheck_report(raw=... | raw_path=..., report_mode=..., ...)`，
返回即为报告正文（工具会自动落盘并回填「报告落盘」路径）。
