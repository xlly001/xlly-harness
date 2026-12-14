"""目标级自编排：拆解 -> 执行 -> 验证 -> 重试 -> 落盘续跑。

[2026-10-02 新增] 这是「自编排 agent」缺的那一层。

已有的原语（都在，但没人串起来）：
  agents/orchestrator.run_one   跑一个子 agent（带角色、带工具、带步数上限）
  agents/roles.py               角色定义（planner / coder / critic …）
  capabilities/tasks/queue      持久化任务队列
  scheduler                     定时触发
  growth/skills                 可复用流程

缺的是「一个大目标怎么自己走到完成」：
  1. 拆解  目标 -> 带依赖关系的步骤图
  2. 执行  按依赖拓扑序逐个跑，每步交给对应角色的子 agent
  3. 验证  认出结果里的失败标记；失败则重试（有上限），仍失败就跳过并记录
  4. 落盘  每一步的状态写 $XLLY_DATA/goals/<id>.json —— 进程死了能续

设计约束：
  · planner 与 runner 都可注入。真实环境用 LLM 子 agent，测试时传桩函数，
    这样这条链路在没网没模型的情况下也能验证。
  · 单步失败不拖垮整个目标：记下来、继续下一个能跑的步骤。
  · 不做「假成功」：跑不动的步骤标 failed，绝不悄悄当成 done。
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from ..quiet import note as _qnote

# 结果里出现这些标记就算这一步没成
FAIL_MARKS = ("[失败]", "[!!]", "[工具异常]", "[错误]", "[达到最大步数]",
              "[子 Agent 无权调用]")

# 依赖图宽度的**兜底护栏**（config 的 autopilot_max_steps 缺失时才用；0 = 不限）。
# 步数本身由规划者自己决定，这里只防"一次规划出天文数字步骤"把预算跑飞；
# 真正的执行上限是 goal_mode.guard 的四道熔断。
MAX_STEPS_HARDCAP = 40
DEFAULT_ATTEMPTS = 2
# [2026-10-09 新增] 重规划轮数：一步彻底失败 / 计划卡住后，重新安排计划的次数。
# goal 模式的语义是「不达目标不停」——原来只给一次机会（_replanned 单次标记），
# 一推不动就整条报废，那其实是 plan 模式。现在推不动就继续换路，直到达成或
# 撞上熔断。这里只是软上限（防无限烧 token），真正的硬闸在 goal_mode.guard
# 的四道熔断（token / 时间 / 连续失败 / 步数）。
DEFAULT_REPLAN_ROUNDS = 3


def _cfg_int(name, default):
    """读预设值，读不到回退常量。"""
    try:
        from .. import config as _c
        return int(getattr(_c, name, default) or default)
    except Exception:
        return default


def _step_cap() -> int:
    """单目标步数护栏。返回 0 表示**不限**（步数由规划者自己定）。

    [2026-10-09 新增] 不能直接用 _cfg_int：它把 0 当作"没配"兜回默认值，
    于是 config 注释里写的 `autopilot_max_steps = 0`（不限）根本不生效。
    这里按配置原意读：缺配置 -> 兜底常量；配了 0 -> 真的不限。
    """
    try:
        from .. import config as _c
    except Exception:
        return MAX_STEPS_HARDCAP
    if not hasattr(_c, "AUTOPILOT_MAX_STEPS"):
        return MAX_STEPS_HARDCAP
    try:
        v = int(getattr(_c, "AUTOPILOT_MAX_STEPS") or 0)
    except (TypeError, ValueError):
        return MAX_STEPS_HARDCAP
    return v if v > 0 else 0


# ── 存储 ─────────────────────────────────────────────────
def _dir() -> str:
    from .. import config
    d = os.path.join(config.ROOT_DIR, "goals")
    os.makedirs(d, exist_ok=True)
    return d


def _path(gid: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", gid)[:64]
    return os.path.join(_dir(), "%s.json" % safe)


def save(goal: dict) -> dict:
    """存目标（步骤级状态的唯一真相）。

    [2026-10-13 修·评审发现 C5] 原来只有 tmp + `os.replace`，**缺 fsync** —— 正是
    同一天刚给 `goal_mode/state.save_state` 修掉的那个 P0，只修了一半。而
    `goals/<gid>.json` 装着步骤 status/result/**outputs**，掉电变半截会让证据闸按
    空 steps 判定。现在走 goal_mode 的统一原子写（tmp → flush → **fsync** → replace，
    失败清 tmp）；异常时兜底回老路径，保证"存不下"不会变成"丢目标"。
    """
    goal["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        from ..goal_mode.state import atomic_write_json
        atomic_write_json(_path(goal["id"]), goal, indent=1)
    except Exception as _e1:                                    # noqa: BLE001
        # [2026-10-13 修·审计发现] 这条兜底路径原来**没有 fsync**（tmp + replace），
        # 于是"原子写不可用时"退回的是一份比原子写更弱、并且会静默吞掉错误的实现 ——
        # 而 goals/<gid>.json 装着步骤 status/result/outputs，正是证据闸的唯一依据。
        # 现在兜底也补 fsync，失败**如实抛出**（由调用方决定怎么办，不再假装存下了）。
        _qnote(_e1, "agents/autopilot:save-fallback")
        tmp = _path(goal["id"]) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(goal, f, ensure_ascii=False, indent=1)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e2:                            # noqa: BLE001
                _qnote(_e2, "agents/autopilot:save-fallback-fsync")
        os.replace(tmp, _path(goal["id"]))
    return goal


def load(gid: str) -> dict:
    p = _path(gid)
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def list_goals(limit: int = 20) -> list:
    out = []
    try:
        for n in sorted(os.listdir(_dir()), reverse=True):
            if not n.endswith(".json"):
                continue
            g = load(n[:-5])
            if g:
                out.append(g)
            if len(out) >= limit:
                break
    except Exception as _e:
        _qnote(_e, "agents/autopilot.py:122")
    return out


def new_goal(raw: str, title: str = "") -> dict:
    return {
        "id": time.strftime("%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4],
        "raw": raw,
        "title": title or raw[:40],
        "status": "planned",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "updated": "",
        "steps": [],
        "log": [],
    }


# ── 验证 ─────────────────────────────────────────────────
def looks_failed(result) -> str:
    """结果是不是失败。返回失败原因，空串表示看起来成功。"""
    if result is None:
        return "无返回"
    s = str(result).strip()
    if not s:
        return "空结果"
    for m in FAIL_MARKS:
        if m in s:
            # 把标记后面那句也带上，便于定位
            i = s.find(m)
            return s[i:i + 80]
    return ""


# ── 拆解 ─────────────────────────────────────────────────
PLAN_PROMPT = """把下面这个目标拆成可执行的步骤。

目标：{goal}

要求：
- 只输出 JSON 数组，不要任何解释文字、不要 markdown 代码围栏。
- 每项格式：{{"title": "短标题", "task": "交给执行者的完整指令", "role": "角色",
  "depends_on": [前置步骤的序号], "acceptance_criteria": ["可判定真假的验收标准"],
  "outputs": ["这一步会产出的文件路径"]}}
- role 从这些里选：general / researcher / coder / critic / summarizer
- depends_on 用序号（从 0 开始），没有依赖就写 []
- acceptance_criteria 每条都要是**可判定真假**的陈述句（例如「文件 x.txt 已创建」
  「命令返回码为 0」），不要写「做得更好」这种没法判的 —— 做没做成靠它核对。
- outputs 只写这一步真的会落盘的文件（相对路径）。写了的会被**逐个到盘上核对**：
  声称建好了但文件不在，严格取证下这一步不算完成。不落盘就不写这个字段。
- **步骤数由你自己定**：这个目标需要多少步就多少步 —— 一步能做完就一步，需要
  拆细就拆细；每步都要能独立验证完成。别为了凑数硬拆，也别把几件事糊进一步。
- 起步不必求全：推进中遇到阻碍会自动重新安排，不必一次规划到完美
- 不要把"检查一下"这种空泛步骤写进去
"""


def _extract_json_array(text: str):
    """从模型输出里抠出第一个 JSON 数组。抠不到返回 None。"""
    if not text:
        return None
    s = str(text)
    # 先剥常见的代码围栏
    s = re.sub(r"```(?:json)?\s*", "", s)
    s = s.replace("```", "")
    start = s.find("[")
    while start != -1:
        depth = 0
        for i in range(start, len(s)):
            if s[i] == "[":
                depth += 1
            elif s[i] == "]":
                depth -= 1
                if depth == 0:
                    chunk = s[start:i + 1]
                    try:
                        arr = json.loads(chunk)
                        if isinstance(arr, list) and arr:
                            return arr
                    except Exception:
                        break
        start = s.find("[", start + 1)
    return None


def _str_list(value, cap: int) -> list:
    """把模型的字段归一成字符串列表（吃字符串 / 列表 / None，超长截断）。

    [2026-10-13 融合] 步骤级 acceptance_criteria / outputs 都过这里：模型经常把
    "一条标准"写成裸字符串，直接 `for x in value` 会按**字符**拆开 —— 那种 bug
    在真机上表现为"验收标准变成几十条单字"，且不报错。
    """
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for x in value:
        t = str(x or "").strip()
        if not t:
            continue
        out.append(t[:300])
        if len(out) >= int(cap or 1):
            break
    return out


def _default_planner(goal_text: str, context: str = ""):
    """真实拆解：交给 planner 角色的子 agent。"""
    from .orchestrator import run_one
    task = PLAN_PROMPT.format(goal=goal_text)
    if context:
        task += "\n\n补充背景：\n" + context[:2000]
    _tid, out = run_one({"id": "plan", "role": "planner", "task": task})
    return out


VERIFY_PROMPT = """有人在执行一个步骤，请判断这一步是否真的完成了。

步骤目标：{task}

执行者的产出：
{result}

只回答一行，二选一：
OK                —— 确实按目标完成了
NOT OK: <缺什么>  —— 没完成，一句话说明缺什么
"""


def _default_verifier(step: dict, goal: dict, usage_sink: dict = None) -> str:
    """独立验证：换一个 critic 角色判断这步是否真完成。

    [2026-10-02 升级] 原来只看结果里有没有失败标记——那是"执行者说不失败
    就算成功"，执行者自己撒谎或自认为完成了都拦不住。这里换成独立的
    critic 角色来判，是自编排能否信赖的关键一环。

    [2026-10-11 补·计量] usage_sink：验证调用**也是这一步的成本**，
    单步 12.5 万闸必须把它算进去，否则"验证"就成了绕闸的后门。
    """
    from .orchestrator import run_one
    result = re.sub(r"\s+", " ", str(step.get("result") or ""))[:3000]
    spec = {"id": "v%d" % step["idx"], "role": "critic",
            "task": VERIFY_PROMPT.format(task=step.get("task", ""), result=result)}
    if usage_sink is not None:
        spec["_usage_sink"] = usage_sink
    _tid, out = run_one(spec)
    return str(out or "")


def _call_verifier(fn, step: dict, goal: dict, usage_sink: dict) -> str:
    """调验证者：优先 3 参（带用量回流），旧 2 参签名自动兼容。"""
    try:
        return fn(step, goal, usage_sink)
    except TypeError:
        return fn(step, goal)


def _verify_verdict(out: str) -> str:
    """把验证者的回答归一成失败原因，空串表示通过。"""
    t = str(out or "").strip()
    if not t:
        return "验证者无返回"
    up = t.upper()
    if up.startswith("OK") and "NOT OK" not in up[:20]:
        return ""
    m = re.search(r"NOT\s*OK\s*[:：]?\s*(.*)", t, re.I)
    return (m.group(1).strip() if m else t)[:160] or "验证未通过"


def plan(goal_text: str, context: str = "", planner=None) -> dict:
    """拆解目标并存盘。planner 可注入（测试用）。"""
    goal = new_goal(goal_text)
    raw = ""
    try:
        raw = (planner or _default_planner)(goal_text, context) or ""
    except Exception as e:
        goal["log"].append("规划异常：%s: %s" % (type(e).__name__, e))
        raw = ""

    steps = _extract_json_array(raw)
    if not steps:
        # 规划失败不阻塞：退化成单步目标，至少能跑
        goal["log"].append("拆解失败或返回不可解析，退化为单步")
        steps = [{"title": goal["title"], "task": goal_text,
                  "role": "general", "depends_on": []}]

    norm = []
    # [2026-10-09] 步数由规划者自己定，这里只是护栏；配置为 0 时真的不限。
    _cap = _step_cap()
    if _cap > 0:
        steps = steps[:_cap]
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            continue
        dep = s.get("depends_on") or []
        if not isinstance(dep, list):
            dep = []
        dep = [int(d) for d in dep if isinstance(d, (int, float)) and 0 <= int(d) < i]
        _row = {
            "idx": len(norm),
            "title": str(s.get("title") or ("步骤%d" % (i + 1)))[:60],
            "task": str(s.get("task") or s.get("title") or ""),
            "role": str(s.get("role") or "general"),
            "depends_on": dep,
            # [2026-10-13 融合] 步骤级验收标准 + 产出物：前者给证据闸判"这一步到底
            # 做没做成"，后者让 goal_mode 能**到盘上取证**。两者缺省为空 —— 没声明
            # 的目标退回旧行为（证据闸不误伤，见 goal_mode/engine._collect_evidences）。
            "acceptance_criteria": _str_list(
                s.get("acceptance_criteria") or s.get("acceptance"), 6),
            "outputs": _str_list(s.get("outputs") or s.get("output_files"), 12),
            "status": "pending",
            "result": "",
            "error": "",
            "attempts": 0,
        }
        # [2026-10-17 新增·v2 M5] 远程步骤（§5.5.3）：**加法式**保留可选字段
        # `device`（显式指定派哪台）与 `tags`（缺的能力标签，交给路由找对端）。
        # 缺省不写键 —— 不声明这些字段的目标逐字节同 M4；读取方（engine 的包装
        # runner）只在 GOAL_REMOTE_STEPS>0 时才看它们。
        _dev = str(s.get("device") or "").strip()
        if _dev:
            _row["device"] = _dev
        _tags = _str_list(s.get("tags"), 8)
        if _tags:
            _row["tags"] = _tags
        norm.append(_row)
    goal["steps"] = norm
    goal["status"] = "ready" if norm else "empty"
    return save(goal)


# ── 执行 ─────────────────────────────────────────────────
REPLAN_PROMPT = """一个目标的某一步失败了，请重新安排剩下的步骤。

目标：{goal}

已完成的步骤：
{done}

失败的步骤：{failed_title}
该步骤原本要做的事：{failed_task}
失败原因：{failed_error}

要求：
- 只输出 JSON 数组，格式同前：
  {{"title","task","role","depends_on","acceptance_criteria":["可判定真假的标准"],
   "outputs":["这一步会产出的文件路径"]}}
- 只列【还没做的】步骤，已完成的不要重复
- 新步骤同样要带 acceptance_criteria / outputs：换路之后的步骤也会被
  **逐个到盘上核对**，不带就掉出证据核查范围（严格取证时等于没验收标准）
- depends_on 用新列表里的序号（从 0 开始）
- **必须**至少安排一个步骤重新攻克上面那个失败的目标（换个做法、拆小、
  先补前置都可以），不许把它从计划里悄悄删掉 —— 目标没达成就不算结束
- 剩下的步骤数由你自己定：够推进就行，不必凑数
"""


def replan(goal_id: str, replanner=None, context: str = "",
           failed_idx=None) -> dict:
    """某步失败后，重新安排剩余步骤。返回更新后的 goal。

    [2026-10-02 升级] 原来一步失败就只标 failed，后面的按 skipped 了结，
    整个目标卡死。现在给规划者机会：带着失败原因重新排。
    [2026-10-09 补] failed_idx：指定要重排哪一步（goal 模式会连着推好几轮，
    每轮针对"刚刚失败的那一步"，不再永远盯着第一个 failed）。
    """
    # [2026-10-09 修] replan 没有 max_attempts 形参，原来直接引用它会
    # UnboundLocalError。这里直接取配置默认值。
    max_attempts = _cfg_int("AUTOPILOT_ATTEMPTS", DEFAULT_ATTEMPTS)
    goal = load(goal_id)
    if not goal:
        return {}
    failed = [s for s in goal["steps"] if s["status"] == "failed"]
    done = [s for s in goal["steps"] if s["status"] == "done"]
    if not failed:
        return goal

    f = failed[0]
    if failed_idx is not None:
        for s in failed:
            if s.get("idx") == failed_idx:
                f = s
                break
    done_txt = "\n".join("- %s" % s["title"] for s in done) or "（无）"
    task = REPLAN_PROMPT.format(goal=goal.get("raw", ""), done=done_txt,
                                failed_title=f["title"],
                                failed_task=str(f.get("task") or "")[:400],
                                failed_error=str(f.get("error") or "")[:300])
    if context:
        task += "\n补充背景：\n" + context[:1500]

    raw = ""
    try:
        if replanner:
            raw = replanner(task) or ""
        else:
            from .orchestrator import run_one
            _tid, out = run_one({"id": "replan", "role": "planner", "task": task})
            raw = out or ""
    except Exception as e:
        goal["log"].append("重规划异常：%s" % e)
        return save(goal)

    steps = _extract_json_array(raw)
    if not steps:
        goal["log"].append("重规划无有效输出，保持原计划")
        return save(goal)

    # [2026-10-09 修] 先把新步骤按**局部序号**排好（0..n-1），等确定保留哪几步
    # 之后再整体平移。原来直接拿 base = len(goal["steps"]) 偏移，而失败步会被
    # 丢掉、只留 done 的，于是新步骤写成 idx=可见数+6，重编号成 0..N 之后
    # depends_on 里还留着 6+d —— 指向根本不存在的步骤。_runnable() 要求依赖
    # 全部 done，谁都满足不了，整个目标就此卡死：实测 /goal 停在「完成 0/6」，
    # 剩下 5 步永远 pending，看起来就是「目标模式完全用不了」。
    new = []
    # 与 plan() 同一套护栏：0 = 不限（步数由规划者自己定）
    _cap = _step_cap()
    if _cap > 0:
        steps = steps[:_cap]
    for i, sp in enumerate(steps):
        if not isinstance(sp, dict):
            continue
        dep = sp.get("depends_on") or []
        if not isinstance(dep, list):
            dep = []
        dep = [int(d) for d in dep if isinstance(d, (int, float)) and 0 <= int(d) < i]
        new.append({"idx": len(new), "title": str(sp.get("title") or "续%d" % i)[:60],
                    "task": str(sp.get("task") or sp.get("title") or ""),
                    "role": str(sp.get("role") or "general"),
                    "depends_on": list(dep),
                    # [2026-10-13 融合] 与 plan() 同一套字段：重排出来的步骤同样要
                    # 带验收标准与产出物，否则"换路"之后的步骤会掉出证据核查范围。
                    "acceptance_criteria": _str_list(
                        sp.get("acceptance_criteria") or sp.get("acceptance"), 6),
                    "outputs": _str_list(sp.get("outputs") or sp.get("output_files"), 12),
                    "status": "pending", "result": "", "error": "", "attempts": 0})
    if not new:
        goal["log"].append("重规划产出为空，保持原计划")
        return save(goal)

    # 把没跑成的旧步骤清掉，只留 done 的和新的；done 步的依赖要跟着新序号走
    keep = [s for s in goal["steps"] if s["status"] == "done"]
    remap = {}                                  # 旧 idx -> 保留后的新 idx
    for i, s in enumerate(keep):
        remap[int(s.get("idx", i))] = i
    for s in keep:
        s["depends_on"] = [remap[d] for d in s.get("depends_on", []) if d in remap]
    base = len(keep)
    for sp in new:                              # 局部序号平移到保留步骤之后
        sp["idx"] += base
        sp["depends_on"] = [d + base for d in sp["depends_on"]]
    goal["steps"] = keep + new
    # 重新编号 + 最后一道体检：清掉越界/自指的依赖，保证依赖图自洽
    _n = len(goal["steps"])
    for i, sp in enumerate(goal["steps"]):
        sp["idx"] = i
        sp["depends_on"] = [d for d in sp.get("depends_on", [])
                            if isinstance(d, int) and 0 <= d < _n and d != i]
    goal["status"] = "ready"
    goal["log"].append("第 %d 步失败后重规划，新增 %d 步" % (f["idx"], len(new)))
    return save(goal)


def _runnable(goal: dict):
    """挑出当前可跑的步骤：pending 且所有前置都 done。"""
    done = {s["idx"] for s in goal["steps"] if s["status"] == "done"}
    out = []
    for s in goal["steps"]:
        if s["status"] != "pending":
            continue
        if all(d in done for d in s.get("depends_on", [])):
            out.append(s)
    return out


def _blocked(goal: dict):
    """前置里有 failed/skipped，自己也永远跑不了的步骤。"""
    bad = {s["idx"] for s in goal["steps"]
           if s["status"] in ("failed", "skipped")}
    out = []
    for s in goal["steps"]:
        if s["status"] == "pending" and any(d in bad for d in s.get("depends_on", [])):
            out.append(s)
    return out


def _replan_rounds_done(goal: dict) -> int:
    """已经用掉几轮重规划。

    [2026-10-09 新增] 兼容旧字段：早期用的是 `_replanned` 单次布尔标记。
    """
    n = int(goal.get("_replan_rounds") or 0)
    if not n and goal.get("_replanned"):
        n = 1
    return n


def _first_failed_idx(goal: dict):
    """最靠前的失败步骤序号（没有则 None）。重规划优先救它。"""
    for s in goal.get("steps", []):
        if s.get("status") == "failed":
            return s.get("idx")
    return None


def _act(kind: str, text: str, goal: dict = None, notify: bool = True):
    """把目标进度推进活动流（失败静默）。

    [2026-10-02 升级] 自编排跑起来是"无人值守"的——用户不会盯着终端。
    所以每个关键节点都要进活动流：通知栏能看到「第 2/7 步 改代码 运行中」
    这类进度，而不是等全部跑完才知道结果。
    """
    try:
        from .. import activity as _a
        meta = {}
        if goal:
            meta = {"id": goal.get("id", ""), "name": goal.get("title", "")}
        _a.push(kind, text, meta, notify=notify)
    except Exception as _e:
        _qnote(_e, "agents/autopilot.py:487")


def _dep_context(goal: dict, step: dict, limit: int = 1200) -> str:
    """把前置步骤的结果摘要拼成上下文，喂给当前步骤。

    [2026-10-02 升级] 原来每步只拿到自己的 task 文本，前置步骤干了什么
    完全不知道——"改代码"那步看不到"查清现状"查出了什么。结果就是子
    agent 各自为战。现在按依赖把结果摘要带上。
    """
    deps = step.get("depends_on") or []
    if not deps:
        return ""
    parts = []
    for d in deps:
        for s2 in goal.get("steps", []):
            if s2.get("idx") != d:
                continue
            res = re.sub(r"\s+", " ", str(s2.get("result") or "")).strip()
            if not res:
                continue
            if len(res) > limit:
                res = res[:limit] + "…"
            parts.append("【前置步骤 %s：%s】\n%s" % (d, s2.get("title", ""), res))
    if not parts:
        return ""
    return "\n\n可参考的前置结果：\n" + "\n".join(parts)


def run(goal_id: str, runner=None, max_attempts: int = None,
        max_steps: int = 0, on_event=None, verify: bool = False,
        verifier=None, auto_replan: bool = False, replanner=None,
        step_token_budget: int = 0, retry_token_budget: int = 0,
        on_attempt=None, reroute=None) -> dict:
    """执行目标。runner 可注入（默认走 orchestrator.run_one）。

    返回统计摘要。整个过程每步都落盘，中断后 load 回来接着跑。

    [2026-10-11 新增·兜底路径与预算闸]（全为空时行为与旧版一致）
      step_token_budget   单步累计闸：**该步骤内所有模型调用、工具轮次、
                          重试**的累计上限。调用前按估算拦一道，调用后按
                          真实 usage 核一道；触顶即硬停这一步（由上层落
                          PAUSED + run_end），绝不进下一步。
      retry_token_budget  单次低成本重试的上限（默认 10000）。第 2 次起换
                          更硬的格式约束、砍上下文、降输出 —— 失败先走这条
                          便宜的路，禁止直接退化成单步烧大钱。
      on_attempt(rec)     每次尝试结束的回调（账本：attempt/用量/来源/状态/起止）。
      reroute(failed_step, old_steps, new_steps) -> {"ok":bool,"reason":str}
                          换路策略钩子。ok=False 时不采用新计划并暂停目标
                          （预算不足 / 范围扩大都在这里拦下）。
    """
    ctx = {
        "goal_id": goal_id, "on_event": on_event, "verify": verify,
        "verifier": verifier, "auto_replan": auto_replan,
        "replanner": replanner, "step_token_budget": step_token_budget,
        "retry_token_budget": retry_token_budget,
        "on_attempt": on_attempt, "reroute": reroute,
    }
    goal = _run_prepare(goal_id, max_attempts, max_steps, runner, ctx)
    if goal is None:
        return {"ok": False, "error": "找不到目标 %s" % goal_id}
    st = {"budget": ctx["budget"], "executed": 0, "t0": time.time()}
    goal = _run_loop(goal, ctx, st)
    return _run_finalize(goal, ctx, st)


def _run_prepare(goal_id, max_attempts, max_steps, runner, ctx):
    """装目标、补默认尝试次数、清陈旧步骤、算预算与换路上限。返回 goal 或 None。"""
    goal = load(goal_id)
    if not goal:
        return None
    # [2026-10-09 修] 与 replan() 对齐：调用方省略 max_attempts 时补配置默认值。
    # 否则下面 budget 计算里会做 None + 1，run() 直接崩在入口。
    if not max_attempts:
        max_attempts = _cfg_int("AUTOPILOT_ATTEMPTS", DEFAULT_ATTEMPTS)
    ctx["max_attempts"] = int(max_attempts)
    _reset_stale_steps(goal)
    ctx["run_one"] = runner or _default_runner()
    ctx["budget"] = int(max_steps or len(goal["steps"]) * (ctx["max_attempts"] + 1) + 5)
    # [2026-10-09] 「不达目标不停」的软上限：允许几轮重新规划（真正的硬闸在 guard）。
    ctx["replan_max"] = max(0, _cfg_int("AUTOPILOT_REPLAN_ROUNDS",
                                        DEFAULT_REPLAN_ROUNDS))
    return goal


def _run_loop(goal, ctx, st):
    """主循环：取就绪步 → 跑一步 → 按结果信号继续/换路/结束。"""
    while st["budget"] > 0:
        todo = _runnable(goal)
        if not todo:
            goal, st["budget"], _action = _handle_no_runnable(
                goal, ctx["goal_id"], ctx["replanner"], ctx["reroute"],
                ctx["auto_replan"], ctx["replan_max"], ctx["max_attempts"],
                st["budget"])
            if _action == "continue":
                continue
            break
        goal, _sig = _run_iteration(goal, todo[0], ctx, st)
        if _sig == "break":
            break
        if _sig == "continue":
            continue
        save(goal)
    return goal


def _run_iteration(goal, step, ctx, st):
    """跑一步：事前闸 → 执行 → 事后闸/核对 → 结果落盘。返回 (goal, 信号)。"""
    _attempt, _done_n = _begin_step(goal, step, ctx["on_event"])
    _act("subagent", "目标「%s」第 %d/%d 步：%s"
         % (goal.get("title", "")[:20], _done_n + 1, len(goal["steps"]),
            step["title"]), goal)
    _task, _retry_mode = _prepare_step_task(goal, step, _attempt)

    _step_spent = int(step.get("tokens") or 0)
    _attempt_t0 = time.time()
    # 调用前预估与预算闸（静态估算与上一次实测取较大者，见 _step_precheck）
    _pre = _step_precheck(step, _task, _retry_mode, _step_spent,
                          ctx["step_token_budget"], ctx["retry_token_budget"])
    _est = _pre["est"]
    _pre_gate = _pre["gate"]
    _gwhy = _pre["why"]
    if not _pre["ok"] and not _pre_gate:
        # 单步累计闸（事前）：直接硬停这一步 —— 上层收到 step_gate 就落 PAUSED
        _gate_stop_step(goal, step, _gwhy, _est, _attempt, ctx["on_attempt"],
                        ctx["on_event"], _attempt_t0, "调用前")
        return goal, "break"          # 上层不抛时也必须真的停下这一步

    ex = _run_one_step(step, _attempt, _task, _retry_mode, _pre_gate,
                       _gwhy, _est, ctx["run_one"])
    st["budget"] -= 1
    st["executed"] += 1

    ex = _verify_and_postcheck(goal, step, ex, ctx["verify"], ctx["verifier"],
                               ctx["step_token_budget"],
                               ctx["retry_token_budget"])
    _emit_attempt(ctx["on_attempt"], step, _attempt, ex, _est, _attempt_t0)

    if ex["gate_reason"]:
        step["status"] = "failed"
        step["error"] = ex["gate_reason"]
        _act("task_error", "单步预算闸硬停：%s" % ex["gate_reason"], goal)
        save(goal)
        if ctx["on_event"]:
            ctx["on_event"]("step_gate", step)     # 上层抛熔断 -> PAUSED，并写 run_end
        return goal, "break"

    goal, st["budget"], _sig = _apply_step_outcome(
        goal, ctx["goal_id"], step, ex, ctx["max_attempts"], ctx["on_event"],
        ctx["auto_replan"], ctx["replanner"], ctx["reroute"],
        ctx["replan_max"], st["budget"], ctx["retry_token_budget"], _pre_gate)
    return goal, _sig


def _run_finalize(goal, ctx, st):
    """收尾：悬空 pending 标 skipped、汇总计数与状态、写事件并回传步骤。"""
    # [2026-10-09 修] 收尾体检：依赖悬空 / 前置已废的 pending 步骤永远排不上队。
    # 原来它们就这么留在 pending，run() 只能返回 status="running"，上层看到
    # 「完成 0/6」却不知道还有 5 步卡着，既不像失败也不像没跑完。这里如实标 skipped。
    _can_run = {s["idx"] for s in _runnable(goal)}
    for s in goal["steps"]:
        if s["status"] == "pending" and s["idx"] not in _can_run:
            s["status"] = "skipped"
            s["error"] = "前置步骤未完成或不存在，无法调度"
    save(goal)

    done = sum(1 for s in goal["steps"] if s["status"] == "done")
    failed = sum(1 for s in goal["steps"] if s["status"] == "failed")
    skipped = sum(1 for s in goal["steps"] if s["status"] == "skipped")
    pending = sum(1 for s in goal["steps"] if s["status"] == "pending")
    total = len(goal["steps"])

    if done == total and total:
        goal["status"] = "done"
    elif failed:
        goal["status"] = "partial" if done else "failed"
    else:
        goal["status"] = "running" if pending else "done"
    save(goal)

    _act("task_done" if goal["status"] == "done" else "task_error",
         "目标「%s」%s：完成 %d/%d，失败 %d，跳过 %d，耗时 %ss"
         % (goal.get("title", "")[:24], goal["status"], done, total,
            failed, skipped, round(time.time() - st["t0"], 1)), goal)

    # [2026-10-13 融合] 把步骤原样带回给上层：goal_mode 的证据闸要按步骤声明的
    # acceptance_criteria / outputs 核对"到底做没做成"，而这里原来什么都不带 ——
    # 于是"完成只认证据"在生产链路上永远拿不到依据（实测：全仓只有测试构造过它）。
    return {"ok": goal["status"] in ("done", "partial"),
            "id": ctx["goal_id"], "status": goal["status"],
            "total": total, "done": done, "failed": failed, "skipped": skipped,
            "pending": pending,
            "executed": st["executed"],
            "steps": goal.get("steps") or [],
            "replan_rounds": _replan_rounds_done(goal),
            # [2026-10-11] 换路被拒 / 单步闸硬停时，交由上层落 PAUSED 并写 run_end
            "pause_reason": goal.get("pause_reason", ""),
            "step_gate_hit": bool(goal.get("step_gate_hit")),
            "elapsed": round(time.time() - st["t0"], 1)}


def _default_runner():
    """默认执行器：走 orchestrator.run_one（可被调用方注入替换）。"""
    from .orchestrator import run_one as _r

    def run_one(spec):
        return _r(spec)
    return run_one


def _reset_stale_steps(goal) -> None:
    """把上次中断留在 running 的步骤退回 pending 重新排队。

    [2026-10-09 修] 中断（Ctrl+C / 进程被杀）时那一步已经 save 成 running 了，
    之后没人回写：而 _runnable() 只在 pending 里挑，于是这一步会被**永远跳过**，
    后继步骤再因为"前置未完成"集体 skipped —— 断点续跑等于白写（用户实测
    中断后 /goal resume 也救不回来）。开跑前先体检一次，成本可忽略。
    """
    _stale = [s for s in goal.get("steps", []) if s.get("status") == "running"]
    for s in _stale:
        s["status"] = "pending"
        s["error"] = s.get("error") or "上次运行被中断，已重新排队"
    if _stale:
        goal.setdefault("log", []).append(
            "启动体检：%d 个中断步骤退回 pending" % len(_stale))
        save(goal)


def _replan_with_policy(goal, goal_id, replanner, reroute, failed_step, rounds,
                        cause):
    """带换路策略的重新规划。返回 (goal, True=已换路 / False=被拒应暂停)。

    [2026-10-11 新增] 验证失败后的重排**只许收窄**：策略（goal_mode 注入）
    会检查候选计划是不是更低成本、更小范围，以及剩余预算够不够。
    被拒时恢复旧计划、写 pause_reason，由上层落 PAUSED 并写 run_end ——
    绝不允许"失败后自动扩大到『补齐可观测性埋点』这类大任务"继续烧。
    """
    _old_steps = [dict(s) for s in goal.get("steps", [])]
    _cand = replan(goal_id, replanner=replanner,
                   failed_idx=failed_step.get("idx")) or goal
    _new_steps = [s for s in _cand.get("steps", []) if s.get("status") == "pending"]
    _okr, _why = True, ""
    if reroute is not None:
        try:
            _rr = reroute(failed_step, _old_steps, _new_steps) or {}
            _okr = bool(_rr.get("ok", True))
            _why = str(_rr.get("reason") or "")
        except Exception as _re:                 # 策略自身出错不阻塞，但要留痕
            _okr, _why = True, "换路策略异常：%s" % _re
    goal = _cand
    if not _okr:
        goal["steps"] = _old_steps
        goal["pause_reason"] = "换路被拒（%s）：%s" % (cause, _why)
        goal.setdefault("log", []).append(goal["pause_reason"])
        save(goal)
        _act("task_error", goal["pause_reason"], goal)
        return goal, False
    goal["_replan_rounds"] = rounds + 1
    save(goal)
    return goal, True


def _handle_no_runnable(goal, goal_id, replanner, reroute, auto_replan,
                        replan_max, max_attempts, budget):
    """没有可跑步骤时的处置：卡住不等于结束，允许换路续跑。

    [2026-10-09 修] 「不达目标不停」：只要还有失败步、重规划轮次没用完，
    就再换一条路继续，而不是直接收工报失败 —— 那正是用户说的"更像 plan 模式"。
    返回 (goal, budget, "continue" | "break")。
    """
    for s in _blocked(goal):
        s["status"] = "skipped"
        s["error"] = "前置步骤未完成"
    save(goal)
    _rounds = _replan_rounds_done(goal)
    _still_failed = any(s["status"] == "failed" for s in goal["steps"])
    if (auto_replan or replanner) and _rounds < replan_max and _still_failed:
        _act("subagent", "  计划卡住了，换条路重排（第 %d/%d 轮，只许收窄）…"
             % (_rounds + 1, replan_max), goal, notify=False)
        _fidx = _first_failed_idx(goal)
        _fstep = next((s for s in goal.get("steps", [])
                       if s.get("idx") == _fidx), {})
        goal, _okr = _replan_with_policy(goal, goal_id, replanner, reroute,
                                         _fstep, _rounds, "计划卡住")
        if not _okr:
            return goal, budget, "break"
        # 计划变长了，预算跟着续，否则第一轮就把预算吃光。
        budget = max(budget, len(goal["steps"]) * (max_attempts + 1) + 5)
        return goal, budget, "continue"
    return goal, budget, "break"


def _begin_step(goal, step, on_event):
    """把步骤置 running、自增 attempts、发 step_start 并落盘；返回 (attempt, done_n)。"""
    step["status"] = "running"
    step["attempts"] = int(step.get("attempts") or 0) + 1
    _attempt = int(step["attempts"])
    if on_event:
        on_event("step_start", step)
    save(goal)
    _done_n = sum(1 for s in goal["steps"] if s["status"] == "done")
    return _attempt, _done_n


def _prepare_step_task(goal, step, attempt):
    """组装这一步的任务文本；第 2 次起换更硬的格式约束并砍上下文。

    [2026-10-02] 带上前置步骤的结果摘要，别让子 agent 各自为战。
    [2026-10-11] 低成本重试要更便宜：第 2 次起上下文砍到
    policy.RETRY_CONTEXT_CHARS，并换上更硬的格式约束（限字数、说结论、
    不许重跑已跑过的步骤）。这就是"失败先走便宜的路"的具体动作。
    """
    from ..goal_mode import policy as _P
    _retry_mode = attempt > 1
    _task = step["task"]
    if _retry_mode:
        _task = _P.retry_task(_task, attempt)
    _ctx = _dep_context(goal, step,
                        limit=(_P.RETRY_CONTEXT_CHARS if _retry_mode else 1200))
    if _ctx:
        _task = _task + _ctx
    return _task, _retry_mode


def _step_precheck(step, task, retry_mode, step_spent, step_token_budget,
                   retry_token_budget) -> dict:
    """调用前预估与两道闸（单步累计 / 低成本重试单次）。"""
    from ..goal_mode import policy as _P
    # 调用前预估：只用于事前拦截，绝不当成真实用量记账（账本里单独一列）。
    # [2026-10-11] 预估取"静态估算"与"这一步上一次实测消耗"的**较大者** ——
    # 只按提示词长度估算会漏掉"输出很长"的情况，重试就会又烧一整轮；
    # 用上一次的实测值兜底才是稳妥的事前预估（保守但便宜）。
    _est_static = _P.estimate_text_tokens(task) + (
        _P.RETRY_OUTPUT_RESERVE if retry_mode else _P.OUTPUT_RESERVE)
    _est_prev = int(step.get("last_attempt_tokens") or 0)
    _est = max(_est_static, _est_prev)
    _ok, _why = _P.step_precheck(step_spent, _est, step_token_budget)
    _gate = ""
    if _ok and retry_mode:
        _ok, _why = _P.retry_precheck(0, _est, retry_token_budget)
        if not _ok:
            _gate = "retry"
    return {"est": _est, "ok": _ok, "why": _why, "gate": _gate}


def _run_one_step(step, attempt, task, retry_mode, pre_gate, gwhy, est,
                  run_one) -> dict:
    """发一次执行调用并记账；返回本次 attempt 的合计（供验证/账本使用）。"""
    _usage = {}
    _src = "unknown"
    _attempt_tokens = 0
    _attempt_prompt = None
    _attempt_completion = None

    def _acc_usage(u):
        """把一次调用的用量并进"本 attempt"的合计（prompt/completion/total 同增）。"""
        nonlocal _attempt_tokens, _attempt_prompt, _attempt_completion
        if not u:
            return 0
        try:
            t = int(u.get("total") or 0)
        except (TypeError, ValueError):
            t = 0
        if not t:
            return 0
        _attempt_tokens += t
        for _k in ("prompt", "completion"):
            try:
                _v = int(u.get(_k)) if u.get(_k) is not None else None
            except (TypeError, ValueError):
                _v = None
            if _v is None:
                continue
            if _k == "prompt":
                _attempt_prompt = _v if _attempt_prompt is None else _attempt_prompt + _v
            else:
                _attempt_completion = (_v if _attempt_completion is None
                                       else _attempt_completion + _v)
        return t

    if pre_gate:
        # 低成本重试的**单次**上限（默认 10000）：这一次重试按预估就降不下来，
        # 那它就不叫"低成本重试" —— 干脆不发这次调用（一分钱不烧），按失败
        # 收尾，交给换路策略判断（策略本身就要求更小范围/更低成本）。
        res = "[失败] %s" % gwhy
        why = gwhy
        step["estimated_tokens"] = int(step.get("estimated_tokens") or 0) + est
        step["usage_source"] = "unknown"
    else:
        try:
            # [2026-10-17·v2 M5] 步骤上的可选 device/tags 一并传给执行器
            # （缺省不写键 —— 没标的目标与改动前逐字节一致；见 plan 归一化）。
            _spec = {"id": "s%d" % step["idx"],
                     "role": step["role"],
                     "task": task,
                     "_attempt": attempt,
                     "_usage_sink": _usage}
            if step.get("device"):
                _spec["device"] = step["device"]
            if step.get("tags"):
                _spec["tags"] = step["tags"]
            _tid, res = run_one(_spec)
        except Exception as e:
            res = "[失败] %s: %s" % (type(e).__name__, e)

        why = looks_failed(res)
        # [2026-10-09 新增·计量] 真实 token 进步骤。
        # [2026-10-11 修] 取不到真实 usage 就标 unknown + 只记 estimated_tokens，
        # 绝不用"结果文本长度/1.5"的估算冒充真实用量去喂闸门。
        _src = str(_usage.get("source") or "").strip()
        if not _src:
            _src = "provider" if _usage.get("total") else "unknown"
        if _acc_usage(_usage):
            step["tokens"] = int(step.get("tokens") or 0) + int(_usage.get("total") or 0)
            step["llm_calls"] = int(step.get("llm_calls") or 0) + int(_usage.get("calls") or 0)
            # 供下一次（重试）的事前预估兜底用
            step["last_attempt_tokens"] = int(_usage.get("total") or 0)
        else:
            step["estimated_tokens"] = int(step.get("estimated_tokens") or 0) + est
        step["usage_source"] = _src
    step["result"] = str(res)[:4000]
    return {"res": res, "why": why, "src": _src, "pre_gate": pre_gate,
            "attempt_tokens": _attempt_tokens,
            "attempt_prompt": _attempt_prompt,
            "attempt_completion": _attempt_completion,
            "gate_reason": "", "retry_mode": retry_mode, "_acc_usage": _acc_usage}


def _verify_and_postcheck(goal, step, ex, verify, verifier, step_token_budget,
                          retry_token_budget) -> dict:
    """独立验证 + 调用后两道闸；结果写回 ex（why / gate_reason）。"""
    from ..goal_mode import policy as _P
    why = ex["why"]
    # [2026-10-02 升级] 独立验证：字符串检查过了不代表真完成了。
    # 换 critic 角色再判一次——执行者自认为成功、或结果里没写失败
    # 标记但实际啥也没干，只有独立验证拦得住。
    # [2026-10-11] 验证调用也计入这一步的成本（否则验证是绕闸后门）。
    if not why and (verify or verifier):
        _vusage = {}
        try:
            _vo = _call_verifier(verifier or _default_verifier, step, goal, _vusage)
        except Exception as _e:
            _vo = "验证者异常：%s" % _e
        _vtot = int(_vusage.get("total") or 0)
        if _vtot:
            ex["_acc_usage"](_vusage)
            step["tokens"] = int(step.get("tokens") or 0) + _vtot
            step["llm_calls"] = int(step.get("llm_calls") or 0) + int(_vusage.get("calls") or 0)
            if str(_vusage.get("source") or "").strip():
                step["usage_source"] = str(_vusage.get("source"))
            # [2026-10-28 修·真缺陷：账本少算一半 token]
            # 验证调用同样是一次模型调用，上面只把它加进了 `step["tokens"]`，
            # 却**没有**并进 attempt 级累加器；而 `_emit_attempt`（在本函数之后
            # 才调）读的正是 attempt_*。结果：步级=6000、账本 attempt=3000，
            # 预算闸与费用账本对不上（goal_provider_usage_test 抓到）。
            # 这里把验证用量并进 attempt 级，账本与步级保持同一口径。
            try:
                ex["attempt_prompt"] = int(ex.get("attempt_prompt") or 0) + int(
                    _vusage.get("prompt") or 0)
                ex["attempt_completion"] = int(
                    ex.get("attempt_completion") or 0) + int(
                        _vusage.get("completion") or 0)
                ex["attempt_tokens"] = int(ex.get("attempt_tokens") or 0) + _vtot
                if str(ex.get("src") or "") in ("", "unknown"):
                    ex["src"] = str(_vusage.get("source") or ex.get("src") or "unknown")
            except (TypeError, ValueError, KeyError):
                pass
        _vv = _verify_verdict(_vo)
        if _vv:
            why = "验证未通过：" + _vv
            step["verified"] = False
        else:
            step["verified"] = True
        save(goal)

    # 调用后核对真实 usage：**先**单步累计闸，**再**这一次重试自己的上限。
    _step_total = int(step.get("tokens") or 0)
    _gate_reason = ""
    _post_ok, _pwhy = _P.step_postcheck(_step_total, step_token_budget)
    if not _post_ok:
        _gate_reason = _pwhy
    elif ex["retry_mode"] and not ex["pre_gate"]:
        _r_ok, _rwhy = _P.retry_postcheck(ex["attempt_tokens"], retry_token_budget)
        if not _r_ok:
            why = _rwhy
            step["error"] = why
    ex["why"] = why
    ex["gate_reason"] = _gate_reason
    return ex


def _emit_attempt(on_attempt, step, attempt, ex, est, t0) -> None:
    """把本次尝试写进账本（attempt/用量/来源/状态/起止）。"""
    if not on_attempt:
        return
    try:
        on_attempt({"step_id": step.get("idx"),
                    "step_title": step.get("title"),
                    "attempt": attempt,
                    "prompt_tokens": ex["attempt_prompt"],
                    "completion_tokens": ex["attempt_completion"],
                    "total_tokens": (ex["attempt_tokens"]
                                     if ex["src"] != "unknown" else None),
                    "usage_source": ex["src"],
                    "status": ("gate" if (ex["gate_reason"] or ex["pre_gate"])
                               else ("done" if not ex["why"] else "failed")),
                    "estimated_tokens": est,
                    "started_at": t0, "ended_at": time.time(),
                    "note": ex["gate_reason"] or ex["why"] or ""})
    except Exception as _e:
        _qnote(_e, "agents/autopilot.py:825")


def _gate_stop_step(goal, step, why, est, attempt, on_attempt, on_event, t0,
                    phase, emit: bool = True) -> None:
    """预算闸硬停这一步：标 failed、落盘、发 step_gate（上层据此落 PAUSED）。"""
    step["status"] = "failed"
    step["error"] = why
    if phase == "调用前":
        step["usage_source"] = step.get("usage_source") or "unknown"
        _act("task_error", "单步预算闸（调用前）拦下：%s" % why, goal)
    if emit and on_attempt:
        try:
            on_attempt({"step_id": step.get("idx"),
                        "step_title": step.get("title"),
                        "attempt": attempt, "status": "gate",
                        "estimated_tokens": est,
                        "started_at": t0, "ended_at": time.time(),
                        "note": why})
        except Exception as _e:
            _qnote(_e, "agents/autopilot.py:692")
    save(goal)
    if on_event:
        on_event("step_gate", step)     # 上层在这里抛熔断 -> PAUSED + run_end


def _apply_step_outcome(goal, goal_id, step, ex, max_attempts, on_event,
                        auto_replan, replanner, reroute, replan_max, budget,
                        retry_token_budget, pre_gate):
    """按本次结果落步骤状态；失败且允许时换路。返回 (goal, budget, 信号)。"""
    why = ex["why"]
    if not why:
        step["status"] = "done"
        step["error"] = ""
        # [2026-10-11 修·进度不丢] 先落盘再发事件：on_event 里可能抛熔断
        # （全局 token 触顶就抛在 step_done 这一刻）。原来事件在前、save 在后，
        # 于是这一步的 done 永远没写进 goals/<id>.json —— 盘上仍是 running，
        # 续跑时会把它退回 pending **重跑一遍**（实测：熔断后续跑重复执行第 1 步）。
        save(goal)
        if on_event:
            on_event("step_done", step)
        _act("subagent", "  完成：%s" % step["title"], goal, notify=False)
        return goal, budget, None
    if step["attempts"] < max_attempts and not pre_gate:
        step["status"] = "pending"        # 还有机会，回队列（低成本重试）
        step["error"] = why
        save(goal)                        # 同上：先落盘再发事件
        if on_event:
            on_event("step_retry", step)
        _act("subagent", "  低成本重试(第%d次，单次上限 %d token)：%s —— %s"
             % (step["attempts"] + 1, int(retry_token_budget or 0),
                step["title"], why[:80]), goal, notify=False)
        return goal, budget, None

    step["status"] = "failed"
    step["error"] = why
    save(goal)                            # 同上：先落盘再发事件
    if on_event:
        on_event("step_failed", step)
    _act("task_error", "步骤失败：%s —— %s" % (step["title"], why[:120]), goal)
    # [2026-10-02 升级] 自动重规划：一步卡死不再让整个目标报废。
    # [2026-10-09 改成多轮] goal 模式的语义是「不达目标不停」。
    # [2026-10-11 加策略] 换路**只许收窄**：候选计划过大/预算不足时
    # 策略直接拒绝 -> 恢复旧计划并暂停，不再继续烧。
    _rounds = _replan_rounds_done(goal)
    if (auto_replan or replanner) and _rounds < replan_max:
        _act("subagent", "  第 %d 步失败，换条路重排（第 %d/%d 轮，只许收窄）…"
             % (step["idx"] + 1, _rounds + 1, replan_max), goal, notify=False)
        goal, _okr = _replan_with_policy(
            goal, goal_id, replanner, reroute, step, _rounds,
            "第 %d 步失败" % (step["idx"] + 1))
        if not _okr:
            return goal, budget, "break"
        # 计划变长/多轮之后预算要跟着续，否则「不停」会退化成「跑两步就停」。
        budget = max(budget, len(goal["steps"]) * (max_attempts + 1) + 5)
        return goal, budget, "continue"
    return goal, budget, None


# ── 展示 ─────────────────────────────────────────────────
ICON = {"pending": "..", "running": "->", "done": "ok",
        "failed": "!!", "skipped": "--"}


def render(goal: dict, full: bool = False) -> str:
    if not goal:
        return "(无)"
    lines = ["目标 %s  [%s]  %s" % (goal["id"], goal.get("status", "?"),
                                 goal.get("title", ""))]
    # [2026-10-13 补·真机实测发现] 目标理解的产出（验收标准 / 不确定项）以前只活在
    # 发起那一屏，`/goal status` 里完全没有 —— 用户回头核对"当初说好按什么标准算
    # 达成"时无从下手，模型自己写的标准也就没人拿它核对。现在常驻显示。
    _und = goal.get("understanding") or {}
    if isinstance(_und, dict) and _und:
        if str(_und.get("goal") or "").strip():
            lines.append("  复述：%s" % str(_und["goal"])[:160])
        for _lab, _key in (("验收标准", "acceptance"), ("待确认", "unknowns"),
                           ("假设", "assumptions")):
            _v = _und.get(_key)
            if isinstance(_v, list) and _v:
                lines.append("  %s（%d）：" % (_lab, len(_v)))
                for _i, _x in enumerate(_v[:5], 1):
                    lines.append("    %d. %s" % (_i, str(_x)[:120]))
    for s in goal.get("steps", []):
        mark = ICON.get(s["status"], "?")
        dep = ""
        if s.get("depends_on"):
            dep = " (依赖 %s)" % ",".join(str(d) for d in s["depends_on"])
        lines.append("  [%s] %-3s %s%s" % (mark, s["idx"], s["title"], dep))
        if s.get("error"):
            lines.append("        错误：%s" % s["error"][:100])
        if full and s.get("result"):
            r = re.sub(r"\s+", " ", s["result"])[:200]
            lines.append("        结果：%s" % r)
    for x in goal.get("log", [])[-3:]:
        lines.append("  note: %s" % x)
    return "\n".join(lines)
