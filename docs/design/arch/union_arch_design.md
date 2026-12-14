# union 架构设计稿：多工位联合

自研架构层 `xlly_harness/arch/` 的第五个成员。文件：`arch/union.py`。

---

## 1 先说现有四个架构的真实定位

铁律要求"四个架构必须有真实差异，不许换皮"。按**分歧轴**给它们排个座：

| 架构 | 分歧轴 | 失败模式 | 收敛方式 |
|---|---|---|---|
| react | 无（单线程） | 跑偏、空转 | 模型自己收尾 |
| plan_execute | 时间：先想全再做 | 计划一旦错就一路错 | 不收敛，照单执行 |
| reflexion | 自我：做一遍再自评 | 自评放水（自己审自己） | 带批评重来 |
| debate | 视角：同题多角色独立答 | **共识假象**（都说一样但都错了） | critic 裁决 |

debate 已经占了"多角色"这个位置，但它的**冗余结构**有个天生盲区：

它给每个角色的问题是**同一个问题**。所以它擅长处理"判断类"任务（这事对不对、这方案有没有坑），
但对"构建类"任务（把这件事做成）是低效的 —— 三个人回答同一个问题，答案互相覆盖，
最后只能收敛成一个，等于三个人干了一个人的活。

**union 补的就是这个位：不是冗余投票，是分解拼接。**

---

## 2 union 的机制

### 2.1 与 debate 的根本差异

| | debate | union |
|---|---|---|
| 输入 | **同一个问题**发给多人 | **一个目标切成多条 lane** |
| 成员产出 | 平行的意见（互相覆盖） | 互补的部件（互不覆盖） |
| 收敛 | 裁决出一个结论 | 按接口对齐后拼接 |
| 关键失败 | 共识假象 | **接缝断裂** |
| 擅长的活 | 判断类（该不该、对不对） | 构建类（把它做出来） |

### 2.2 四阶段

```
SPLIT    planner 把目标切成 2~4 条 lane，每条声明边界
          |
BUILD    各 lane 独立推进（彼此不看对方），每条产出三段契约
          |
SEAM     接缝审查：requires 与 provides 对不上的，即缺口
          |
MERGE    合成者按契约拼接，缺口回填（至多一轮）
```

### 2.3 lane 契约（这是关键）

每条 lane 的产出必须是结构化的三段，缺一不可：

```json
{
  "laneId": "A",
  "title": "数据层改造",
  "deliverable": "具体产出，能直接用的那种",
  "requires": ["我需要别人提供什么"],
  "provides": ["我能给别人提供什么"],
  "confidence": 0.8
}
```

`requires` / `provides` 是接口声明。有了它，接缝检查可以**用代码做**，
不必再求模型"你要注意一致性"。

### 2.4 接缝检查是硬逻辑，不是提示词

这是 union 区别于其余四个架构的地方：**它有一处不依赖模型判断的校验**。

```python
def seamCheck(lanes: list) -> list:
    """把每条 lane 的 requires 与所有 lane 的 provides 做匹配，
    对不上的就是缺口。纯字符串匹配，不调模型。"""
```

理由：四个现有架构全部把"一致性"交给模型自觉。
union 在接缝处插一道代码闸 —— 缺口是能算出来的，不必问模型。

---

## 3 完整实现（可直接落为 arch/union.py）

```python
"""union 架构：多工位联合 —— 切 lane 分工并行推进，按接口对齐，再合成。

与 debate 的差异（不是换皮，机制不同）：
  · debate 把**同一个问题**发给多个角色，产出互相覆盖，靠裁决收敛 —— 冗余结构；
  · union 把**一个目标**切成互补 lane，产出互不覆盖，靠接口对齐拼接 —— 分解结构。

关键实现点：lane 契约里的 requires/provides 让"接缝一致性"可以用代码校验
（seamCheck），不必求模型自觉 —— 这是本架构唯一不依赖模型判断的硬闸。
"""

import json
import re

from .base import ArchBase, ArchContext, make_result

MIN_LANES = 2
MAX_LANES = 4

SPLIT_PROMPT = """把下面这个目标切成 {minLanes}~{maxLanes} 条**互补的 lane**。

目标：{goal}

切分要求：
- 每条 lane 解决目标的一个**不同部分**，边界不重叠 —— 不要两条 lane 干同一件事；
- 每条 lane 应能独立推进，不依赖别人先做完；
- 宁可切 2 条分明的，不要切 4 条互相踩的。

只输出 JSON，不要解释：
{{"lanes":[{{"laneId":"A","title":"短标题","scope":"这条 lane 负责什么、不管什么"}}]}}
"""

LANE_PROMPT = """你在执行一条 lane。

总目标：{goal}
你的 lane：{laneId} {title}
边界：{scope}
其他 lane 在同时推进（不交错边界）：{others}

给出你的产出。只输出 JSON，不要解释：
{{"laneId":"{laneId}","title":"{title}","deliverable":"你的具体产出，要能直接被人用",
"requires":["你需要别人提供的东西，没有就空数组"],
"provides":["你能提供给别人用的东西"],
"confidence":0.0}}

confidence 按真实把握填，证据薄就填 0.4，不要一律填 0.9。
"""

MERGE_PROMPT = """把下面几条 lane 的产出合成为一个结果。

目标：{goal}

各 lane 产出：
{laneText}

接缝缺口（下游需要但上游没提供的）：
{gaps}

要求：
- 把各 lane 的产出拼成一个能直接交付的结果，按逻辑顺序组织，不要逐条罗列；
- 明确写出哪些部分来自哪条 lane；
- 缺口处说明"此处缺少 X"，不要编造填补；
- 若两条 lane 的产出互相矛盾，指出来并说明你倾向哪边、为什么。
"""


def _stripFence(text: str) -> str:
    """剥掉模型习惯套的 ```json 围栏。"""
    s = str(text or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    return (m.group(1) if m else s).strip()


def parseJson(text: str):
    """尽力解析模型输出里的 JSON。失败返回 None，调用方降级，不抛。"""
    s = _stripFence(text)
    try:
        return json.loads(s)
    except Exception:
        return None


def parseLanes(text: str) -> list:
    """取出 lane 列表，并规范化字段。解析不出来返回空列表。"""
    data = parseJson(text) or {}
    lanes = data.get("lanes") if isinstance(data, dict) else None
    if not isinstance(lanes, list):
        return []
    out = []
    for i, item in enumerate(lanes[:MAX_LANES]):
        if not isinstance(item, dict):
            continue
        lid = str(item.get("laneId") or chr(ord("A") + i)).strip() or chr(ord("A") + i)
        title = str(item.get("title") or "").strip() or ("lane " + lid)
        scope = str(item.get("scope") or "").strip()
        out.append({"laneId": lid, "title": title, "scope": scope})
    return out if len(out) >= MIN_LANES else []


def seamCheck(lanes: list) -> list:
    """接缝检查（纯代码，不调模型）。

    对每条 lane 的每个 requires，去找是否有**别的 lane** 的 provides 能覆盖它。
    覆盖判定用关键词包含（双向），不追求语义精确 —— 这块只负责**指出可能的缺口**，
    真伪由合成者复核。返回缺口描述列表。
    """
    providesBy = {}
    for lane in lanes or []:
        for p in lane.get("provides") or []:
            providesBy.setdefault(lane.get("laneId", "?"), []).append(str(p))

    gaps = []
    for lane in lanes or []:
        lid = lane.get("laneId", "?")
        for need in lane.get("requires") or []:
            needText = str(need)
            hit = False
            for otherId, items in providesBy.items():
                if otherId == lid:
                    continue
                for p in items:
                    if needText and (needText in p or p in needText):
                        hit = True
                        break
                if hit:
                    break
            if not hit:
                gaps.append("lane %s 需要「%s」，但没有任何 lane 声明提供它"
                            % (lid, needText))
    return gaps


class UnionArch(ArchBase):
    name = "union"
    desc = ("多工位联合：切 lane 分工并行 -> 接缝检查 -> 合成"
            "（分解拼接，与 debate 的冗余投票不同）")
    priority = 40
    needs = ("ask", "budget")

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        from ..agents.team_engine import Budget

        budget = Budget(max_rounds=1 + 1)   # 一轮正常 + 一轮回填
        steps = []

        ctx.emit("arch_start", {"text": "架构 union：切 lane 分工，接缝检查后合成"})

        # ── 阶段 1 SPLIT ─────────────────────────────
        splitText = ctx.ask("planner", SPLIT_PROMPT.format(
            goal=goal, minLanes=MIN_LANES, maxLanes=MAX_LANES))
        budget.add(splitText)
        lanes = parseLanes(splitText)

        if not lanes:
            # 退化：切不出 lane 就当单 lane 处理，不当失败。
            lanes = [{"laneId": "A", "title": goal[:40],
                      "scope": "整体目标（切分失败，退化为单 lane）"}]
            ctx.note("split", "切分失败，退化为单 lane")

        steps.append({"title": "SPLIT 切 lane",
                      "result": " / ".join("%s:%s" % (l["laneId"], l["title"])
                                           for l in lanes)})
        ctx.note("split", json.dumps(lanes, ensure_ascii=False))

        # ── 阶段 2 BUILD（逐条推进，见下方"为什么没并行"）──
        built = []
        for lane in lanes:
            others = "；".join("%s=%s" % (o["laneId"], o["title"])
                              for o in lanes if o["laneId"] != lane["laneId"]) or "无"
            raw = ctx.ask("general", LANE_PROMPT.format(
                goal=goal, laneId=lane["laneId"], title=lane["title"],
                scope=lane.get("scope") or "未声明", others=others))
            budget.add(raw)
            item = parseJson(raw) or {}
            if not isinstance(item, dict) or not item.get("deliverable"):
                item = {"laneId": lane["laneId"], "title": lane["title"],
                        "deliverable": str(raw).strip()[:2000],
                        "requires": [], "provides": [],
                        "confidence": 0.3,
                        "_unstructured": True}
            item.setdefault("laneId", lane["laneId"])
            item.setdefault("title", lane["title"])
            built.append(item)
            ctx.note("lane/" + lane["laneId"], str(item.get("deliverable"))[:200])

        steps.append({"title": "BUILD 各 lane 推进",
                      "result": "完成 %d 条" % len(built)})

        # ── 阶段 3 SEAM（硬逻辑）──────────────────────
        gaps = seamCheck(built)
        if budget.tripped() == "" and gaps:
            ctx.emit("arch_note", {"text": "接缝发现 %d 处缺口" % len(gaps)})
        steps.append({"title": "SEAM 接缝检查",
                      "result": "缺口 %d 处" % len(gaps)})

        # ── 阶段 4 MERGE ─────────────────────────────
        laneText = "\n\n".join(
            "[%s] %s\n产出：%s\n提供：%s" % (
                b.get("laneId"), b.get("title"),
                str(b.get("deliverable") or "")[:1500],
                "、".join(str(x) for x in (b.get("provides") or [])) or "无")
            for b in built)
        gapText = "\n".join("- " + g for g in gaps) or "无"

        final = ctx.ask("summarizer", MERGE_PROMPT.format(
            goal=goal, laneText=laneText, gaps=gapText))
        budget.add(final)

        steps.append({"title": "MERGE 合成", "result": final[:400]})

        return make_result(
            self.name, True, final,
            steps=steps,
            rounds=1,
            tokens=ctx.tokens(),
            usage_source=ctx.usage_source(),
            reason=("；".join(gaps) if gaps else ""),
            elapsed=ctx.elapsed(),
            evidence={
                "lanes": len(lanes),
                "built": len(built),
                "gaps": len(gaps),
                "unstructured": len([b for b in built if b.get("_unstructured")]),
                "budget_tripped": budget.tripped(),
            },
        )
```

---

## 4 接线（三处小改）

**1. base.py 的 register_defaults()** —— 加一行：

```python
    for mod_name, cls_name in (("react", "ReactArch"),
                               ("plan_execute", "PlanExecuteArch"),
                               ("reflexion", "ReflexionArch"),
                               ("debate", "DebateArch"),
                               ("union", "UnionArch")):      # ← 新增
```

**2. config.py** —— 注释里的可选值补上：

```python
ARCHITECTURE = "react"     # react | plan_execute | reflexion | debate | union
```

**3. cli/help_text.py** —— `/arch` 说明补上 union。

零新依赖，不动本层以外任何代码。

---

## 5 为什么 BUILD 阶段没做并行

本可以做（`ThreadPoolExecutor` 并发调 `ctx.ask`），但**没做**，原因写在这免得日后被当疏漏：

`ctx.ask` 内部会往 `ctx.records` 追加、往 `_usage_sink` 写、调 `ctx.emit` 推事件。
这三处在并发下的安全性本鲸**没有验证过** —— `list.append` 在 CPython 下是原子的，
但 `emit` 到 TUI 的事件顺序、usage_sink 的累加是否会被并发打乱，属于未知。

先上串行、行为确定；要并行就改走 `agents/orchestrator.run_parallel`（它有自己的
进度与用量处理），并把 lane 结果收集改成线程安全的形式。列为待办，不假装已经支持。

---

## 6 验收标准

- `/arch union "目标"` 能跑通，产出含各 lane 归属
- 切分失败时退化为单 lane，**不报错**（有兜底）
- lane 产出 JSON 解析失败时降级为纯文本，`confidence=0.3`，evidence 里记 `unstructured` 计数
- `seamCheck` 有单测：构造 requires 无对应 provides 的场景，必须报缺口
- 与其他架构并列时 `list_archs()` 返回 5 项
- 默认架构仍是 react，未显式选择时行为不变

---

## 7 不确定处

- `Budget(max_rounds=2)` 的取值是照 debate 的思路定的，没有实测过成本，
  接真实任务后可能要调。
- `seamCheck` 用字符串包含做匹配，**会有误报**（表述不同但语义相同的 requires/provides 会被判缺口）。
  这是有意选择：宁可误报给合成者复核，不要漏报。若误报过多，下一步该接词向量而不是改关键词。
- union 与 debate 该由谁选，本鲸没有做自动路由 —— 目前是用户手选。
  自动判定"这活是判断类还是构建类"本身是个难题，不在这版范围内。
