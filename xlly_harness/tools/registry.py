"""工具注册表：核心常驻，其他按需解锁。所有工具都可解锁，没有硬编码封锁。"""
import os
import json
import re
import sys
import time
import threading
from ..quiet import note as _qnote

TOOLS = []
TOOL_MAP = {}

#: 工具**别名**表：别名 -> 真名。
# [2026-10-11 修·不变量] 以前别名是直接塞进 TOOL_MAP 的
# （`TOOL_MAP.setdefault("agentlang", agents_lang)`），于是
# `len(TOOL_MAP) != len(TOOLS)`：体检 `_check_registry()` 的断言
# 「实现与 schema 一一对应」当场失败（实测 553 vs 552），
# 双机体检 `dual_health_test.py` 也跟着红。
# 别名本来就不该算一个"实现"——它只是同一个实现的另一个叫法，所以单独放这里：
#   · 不参与计数（不变量恢复）；
#   · `execute()` 查表时先按真名，再按别名翻译一次；
#   · 可见性/unlock 仍按**真名**算，别名不会凭空多一个能力。
TOOL_ALIASES = {}

# 工具结果里代表"真失败"的前缀。
# [2026-09-30 fix] 新增。此前 agent/loop.py 用 `not result.startswith("[")`
# 判断成败，但工具的成功结果本来就有大量方括号前缀（intent 回 "[ok] ..."、
# styled_output 回 "[已渲染 N 个富文本块]"、render 回 "[ok] 已渲染 h1"、
# balance_check 回 "[ok] 厂商 ... 余额"、data_table 回 "[data_table] 已渲染 ..."）。
# 结果 20+ 个工具的成功被记成"失败"：xlly.log 里 intent 372 次、styled_output
# 343 次、render 84 次、balance_check 全部是假的失败记录，把真实故障淹没在
# 噪音里，也让按日志做的学习/统计判断失真。以错误前缀为准才是正确的判定。
ERR_PREFIXES = (
    "[错误]", "[工具异常]", "[API 错误]", "[权限未通过]", "[!!]",
    "[参数缺失]",
    # [0.28 fix] 下面这些前缀在代码里早就当失败在用，却一直不在名单里，
    # 于是 result_ok() 把它们判成**成功**：
    #   parallel_tools.py:193   "[异常] {e}"（并行工具执行异常）
    #   shell.py:131/133        "[已取消]"（用户在危险操作确认里点了取消）
    #   shell.py:209/218        "[超时] 命令超过 Ns ..."（超时终止 / 转后台失败）
    #   self_upgrade.py:370/376/381/535/539 与 self_repair_mode.py:692/742
    #                           "[自检失败已回滚]"/"[回归测试失败已回滚]"/"[异常已回滚]"
    #   tools/android_*.py、media_picker.py、rag_tools.py、workflow/engine.py
    #                           "[失败] ..."
    # 判错的直接后果：agent/loop.py 的连续失败闸门与 kernel/reflect 的学习都被
    # 喂了错误的成功信号；self_upgrade 明明回滚了却记成成功。
    # 独立佐证：agents/orchestrator.py:272 自己写的就是
    #   body.startswith(("[失败]", "[异常]", "[超时]"))
    #   agents/autopilot.py:33 FAIL_MARKS 也含 "[失败]"/"[工具异常]"；
    #   scheduler/runner.py:121 同样按 ("[!!]", "[失败]", "[错误]") 判失败。
    # 刻意**不加** "[中断]"：tools/record.py:738 已核对过它的语义是"被中断"
    # 而不是"失败"，加进来会让中断统计失真。
    "[异常]", "[超时]", "[已取消]",
    "[自检失败", "[回归测试失败", "[异常已回滚]",
    "[失败]",
    # [2026-11-07] 自我编辑后回归超时/跑不起来：**未验证**不能当作通过。
    # 标记为失败侧，让重试闸门/学习闭环不会把"没验证"当干净回合。
    "[回归未验证]",
    # [0.28 fix] 内核重试闸门的短路答复。它此前被判成**成功**，而
    #   agent/kernel/retry.py:41-47 record(name, ok=True) 会清零连续失败计数、
    #   loop.py:1063-1068 又对每条结果都调 record()，
    # 于是闸门一触发就把自己的触发条件清零，「连续失败 2 次后不再原样重试」
    # 退化成「每 2 次失败后放行 2 次」。记为失败后闸门才能在单轮内持续生效。
    "[内核·重试闸门]",
)

# 核心工具：始终在 API 请求里（只放最稳的）
CORE_TOOLS = {
    "run_shell", "run_shell_bg",
    "read_file", "write_file", "append_file", "edit_file", "list_dir",
    "remember", "recall", "forget",
    # [2026-10-31 用户「记忆库⊃工作区库⊃会话库；只在需要时调数据库工具定向查」]
    # 记忆不再每轮自动注入，按需查库全靠这一个入口常驻（schema 很小）。
    "db_query",
    "spawn_subagent",
    "context_status", "context_clean", "context_compress",
    # [2026-11-02 · Super-agent 对齐 P0] 内容寻址上下文缓存的总入口常驻：
    # 把长原文移出上下文只留 cc:<hash>，需要时按引用原样取回。schema 很小。
    "context_cache",
    "styled_output", "emit_plan", "data_table",
    "find_tools",
    "wake_termux_api",
    "skill_list", "skill_view", "skill_save", "skill_run",
    "list_teams", "run_team",
    "self_upgrade_mode",
    "render",
    # [2026-09-29] 提问是标准工作流的一环，prompt 里有专门一节教模型用它。
    # 之前它不在核心集里，模型默认拿不到，得先 find_tools 解一次锁才能问，
    # 中间白掉一层。常驻暴露，代价约 220 token。
    "ask_user",
    # [2026-10-03 新增 · P0-2] 安全底线，必须常驻：
    # emergency_stop 是紧急刹车，不能等解锁了才拿得到；
    # approval_gate 是高风险动作的闸门，任何档位下 agent 都该能调。
    # 两个 schema 都很小（各约 200 token）。
    "emergency_stop", "approval_gate",
    # [2026-10-11 新增] agent's lang（跨设备互联）的**总入口**常驻。
    # 为什么必须常驻：实测另一个会话里的 agent 报「项目里没有叫 agentlang 的东西」——
    # 因为这一套的 5 个 peer_* 工具都不在核心集里，lean 曝光下模型看不到它们
    # （/v1/tools 只列 CORE_TOOLS ∪ 已解锁，实测 141 个，peer_* 一个都不在）。
    # 现在一个入口带全部动作（list/ping/ask/task/notify/broadcast/add/remove…），
    # schema 约 300 token；另在工具表里注册同名别名 agentlang。
    "agents_lang",
}

_UNLOCKED = set()
_LOADED = False
def _simple_on():
    """简易 agent 模式是否生效（本地模型）。异常一律当关，绝不打断正常流程。"""
    try:
        from ..agent.simple_mode import enabled as _en
        return bool(_en())
    except Exception:                                    # noqa: BLE001
        return False


def _core_tools():
    """本次请求的核心工具集。

    [2026-10-31] 简易模式（本地模型）只留 7 个：run_shell / read_file /
    write_file / edit_file / list_dir / ask_user / find_tools。其余工具仍可
    用 find_tools 现场解锁 —— 砍的是"每次都发"的 schema，不是能力。
    """
    try:
        from ..agent.simple_mode import SIMPLE_CORE_TOOLS, chat_only as _chat_only
        if _chat_only():
            return set()                 # 纯聊天档：一个工具都不发
        if _simple_on():
            return set(SIMPLE_CORE_TOOLS)
    except Exception:                                    # noqa: BLE001
        pass
    return set(CORE_TOOLS)


#: agent-lite 档用的**手写紧凑 schema**（2026-11-01）。
#: 名字与参数必须和真实处理器一致（执行走 TOOL_MAP，按名字找），
#: 描述压到最短 —— 注册表里的原版说明加起来 4-5K 字符，这里是约 700 字符。
LITE_TOOLS = [
    {"type": "function", "function": {
        "name": "run_shell", "description": "跑一条命令",
        "parameters": {"type": "object",
                       "properties": {"command": {"type": "string"}},
                       "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "read_file", "description": "读文件",
        "parameters": {"type": "object",
                       "properties": {"path": {"type": "string"},
                                      "offset": {"type": "integer"},
                                      "limit": {"type": "integer"}},
                       "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file", "description": "整份写文件",
        "parameters": {"type": "object",
                       "properties": {"path": {"type": "string"},
                                      "content": {"type": "string"}},
                       "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "edit_file", "description": "替换文件里首次出现的片段",
        "parameters": {"type": "object",
                       "properties": {"path": {"type": "string"},
                                      "old_text": {"type": "string"},
                                      "new_text": {"type": "string"}},
                       "required": ["path", "old_text", "new_text"]}}},
    {"type": "function", "function": {
        "name": "list_dir", "description": "列目录",
        "parameters": {"type": "object",
                       "properties": {"path": {"type": "string"}},
                       "required": ["path"]}}},
]


# 「工具全开」模式：用户明确要求让 agent 自主选工具时置位。
# [2026-09-30] 之前 unlock_all_tools 只是把「当时已注册」的工具名灌进 _UNLOCKED，
# 于是有两类工具永远发不出去：
#   1. capabilities/ 下的 pdf_* / vision_* / task_* —— load_builtin 之后才注册
#   2. hotload 之后才出现的插件工具
# 实测注册 225 个、实际只发 208 个，17 个注册工具处于锁死状态。
# 改成持久化的开关后，get_tools() 直接返回「当前所有已注册工具」，
# 后加载的工具天然包含在内，不再依赖调用时机。
_UNLOCK_ALL = False

# ── 模块归属追踪（2026-09-29 新增，供 hotload 热加载使用）──
# 记录每个工具是哪个模块注册的，热加载时才能精确摘掉旧实现、失败再还原。
_CURRENT_MODULE = None
_TOOL_OWNER = {}


def _unlocked_path():
    from .. import config
    return os.path.join(config.ROOT_DIR, "unlocked_tools.json")


def _load_unlocked():
    global _UNLOCKED, _LOADED, _UNLOCK_ALL
    if _LOADED:
        return
    _LOADED = True
    p = _unlocked_path()
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            # 兼容两种格式：老的纯 list，新的 {"unlock_all": bool, "tools": [...]}
            if isinstance(data, dict):
                _UNLOCKED = set(data.get("tools") or [])
                _UNLOCK_ALL = bool(data.get("unlock_all"))
            else:
                _UNLOCKED = set(data)
        except Exception:
            _UNLOCKED = set()
            _UNLOCK_ALL = False


def _save_unlocked():
    try:
        # [2026-09-30] 特意「不做」清理：曾经想在这里滤掉当前 TOOL_MAP 里
        # 不存在的名字（为了清掉 bt_* 等历史残留），但那是危险的——
        # 插件里的工具只有 hotload.tick() 之后才进 TOOL_MAP，而 tick 每轮
        # 对话才跑一次。任何在那之前触发的保存（unlock/lock_all）都会把
        # 还没加载的插件工具名误判为"已删除"并从磁盘抹掉，永久丢掉能力。
        # 残留名字本身是无害的：get_tools() 会按 TOOL_MAP 过滤，不会进请求。
        # 用一点点文件整洁度换"绝不误删能力"，这个取舍是划算的。
        payload = {"unlock_all": bool(_UNLOCK_ALL),
                   "tools": sorted(_UNLOCKED)}
        # [2026-10-18 修·非原子写] 权限清单被写坏 = 用户解锁过的工具全变回锁定。
        from ..utils.io import save_json
        _ok, _why = save_json(_unlocked_path(), payload, backup=False)
        if not _ok:
            raise RuntimeError("写解锁清单失败：%s" % _why)
    except Exception as _e:
        _qnote(_e, "tools/registry:51")


def _register_dup(name, fn, schema, core_hint=None):
    """同名工具重复注册：**替换实现，同时替换 schema**，并留一条痕迹。

    [2026-10-13 修·审计发现] 原来这里只做 `TOOL_MAP[name] = fn`，**不动 TOOLS 里的
    schema**。后果有两条，都很隐蔽：
      · 热加载的插件只要写 `@tool("write_file", ...)`，就能把
        write_file / run_shell 的实现**无痕**换成自己的，而发给模型的 schema
        仍是内置那份（连必填校验都按旧 schema 走，签名不一致时调用直接 TypeError，
        用户只看到「[工具异常]」）；
      · 插件与内置重名时没有任何日志，事后无从追查。
    现在：实现与 schema 一起替换（保持"实现数 == schema 数"不变量），
    并在不是同一模块的情况下记一条 warning + quiet 审计。
    """
    owner_new = _CURRENT_MODULE or getattr(fn, "__module__", None)
    owner_old = _TOOL_OWNER.get(name)
    TOOL_MAP[name] = fn
    _TOOL_OWNER[name] = owner_new
    if schema is not None:
        for item in TOOLS:
            f = item.get("function") if isinstance(item, dict) else None
            if isinstance(f, dict) and f.get("name") == name:
                item["function"] = schema["function"]
                break
        else:
            TOOLS.append(schema)      # schema 丢了就补回来（不该发生，兜底）
    if owner_old and owner_new and owner_old != owner_new:
        # 真正的"覆盖"：两个不同模块抢同一个工具名
        _msg = ("工具重名覆盖：%s 的实现由 %s 换成了 %s（schema 同步替换）"
                % (name, owner_old, owner_new))
        _qnote(RuntimeError(_msg), "tools/registry:dup-tool")
        try:
            from .. import logger as _lg
            _lg.warn(_msg, tag="registry")
        except Exception:                                       # noqa: BLE001
            pass
        # 内置工具被**插件/外部模块**顶掉时，单独再喊一次（这是安全上最该被看见的）
        if "plugin" in str(owner_new).lower():
            try:
                from .. import logger as _lg
                _lg.warn("核心工具 %s 被插件 %s 覆盖 —— 请确认这是你想装的插件"
                         % (name, owner_new), tag="registry")
            except Exception:                                   # noqa: BLE001
                pass
    return fn


def _bare_tool(fn):
    """裸 @tool 写法：从函数签名和 docstring 自动推断 schema"""
    import inspect
    sig = inspect.signature(fn)
    props, req = {}, []
    for pname, p in sig.parameters.items():
        if pname in ("self", "cls"):
            continue
        ann = p.annotation
        typ = "string"
        if ann is int:
            typ = "integer"
        elif ann is float:
            typ = "number"
        elif ann is bool:
            typ = "boolean"
        elif ann in (list, tuple):
            typ = "array"
        props[pname] = {"type": typ}
        if p.default is inspect.Parameter.empty:
            req.append(pname)
    doc = (fn.__doc__ or "").strip()
    desc = doc.split("\n")[0].strip() if doc else fn.__name__
    name = fn.__name__
    schema = {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props, "required": req}}}
    if name in TOOL_MAP:
        # [2026-10-13 修·审计发现] 裸 @tool 原来**完全不查重**：同名会把同一个工具
        # 追加两遍（prompt 里重复定义），并静默覆盖实现。
        return _register_dup(name, fn, schema)
    TOOLS.append(schema)
    TOOL_MAP[name] = fn
    _TOOL_OWNER[name] = _CURRENT_MODULE or getattr(fn, "__module__", None)
    return fn


def tool(name=None, desc=None, params=None, required=None, timeout=None):
    """两种用法：
    @tool("x", "说明", {...})         显式声明
    @tool                             裸装饰器，自动从签名推断

    timeout（秒，可选）：[2026-10-16 新增] 声明**这个工具自己要跑多久**。
    [2026-11-03 修] 这个声明现在**两条路径都生效**：`agent/parallel_tools`
    与串行 `registry.execute`（后者超时后放弃等待并如实返回「[超时]」，
    不假装中断）。未声明的工具保持原行为（不套线程，避免影响依赖主线程/
    交互输入的工具）。

    由来（本轮实测）：盘上几十个工具内部允许 120~1800 秒
    （`win_sync` 1800 / `win_admin` 全盘扫描 900 / `android_sys` 600 …），
    而全局上限只有 30 秒 → 它们经 agent 循环**必然被判超时**；而 Python 杀不掉线程，
    任务仍在后台跑、模型收到的却是"失败"，很可能原样重发（目录同步、全盘扫描
    这类操作于是做两遍）。
    规则：**工具内部允许多久，就在这里申报多久**（不小于内部值）。
    """
    if callable(name) and desc is None and params is None:
        return _bare_tool(name)

    def wrap(fn):
        if timeout:
            try:
                fn._tool_timeout = float(timeout)
            except Exception:                                   # noqa: BLE001
                pass
        # [2026-09-28 fix] 按 name 去重：同名工具重复注册时只覆盖实现，
        # 不重复追加 schema，避免 prompt 里出现重复工具定义（浪费 token）。
        # [2026-10-13 修·审计发现] 去重时的 schema 必须**一起换**，否则实现换了、
        # 参数表还是旧的（插件可借此无痕劫持核心工具，且必填校验按旧签名走）。
        schema = {"type": "function", "function": {
            "name": name, "description": desc,
            "parameters": {"type": "object", "properties": params or {},
                           "required": required or []}}}
        if name in TOOL_MAP:
            return _register_dup(name, fn, schema)
        TOOLS.append(schema)
        TOOL_MAP[name] = fn
        _TOOL_OWNER[name] = _CURRENT_MODULE or getattr(fn, "__module__", None)
        return fn
    return wrap


class ToolResult(str):
    """带结构化成败标志的工具结果（仍是 str，展示层零改动）。

    [2026-11-07] 有的工具本来就知道自己成功还是失败（`jobstore.kill` 返回
    `(ok, msg)`），但旧实现把 ok 丢掉只返回 msg，纯文本里没有任何结构化事实，
    `result_ok()` 只能靠前缀猜 —— "任务不存在"于是被判成功。生产者用本类携带
    ok/exit_code；`result_ok()` 优先读事实，读不到才退回原有前缀判据。
    """

    def __new__(cls, text, ok=None, exit_code=None, error=None):
        self = super().__new__(cls, str(text))
        self.ok = None if ok is None else bool(ok)
        self.exit_code = exit_code
        self.error = error
        return self


def _ok_from_mapping(obj):
    """结构化字典 -> True/False/None（None = 没有可判定的事实）。"""
    ok = obj.get("ok")
    if isinstance(ok, bool):
        return ok
    for key in ("exit_code", "returncode", "exit"):
        v = obj.get(key)
        if isinstance(v, bool):
            continue
        if isinstance(v, int):
            return v == 0
        if isinstance(v, str) and re.fullmatch(r"-?\d+", v.strip()):
            return int(v.strip()) == 0
    err = obj.get("error")
    if isinstance(err, str) and err.strip():
        return False
    return None


def result_ok(result):
    """判断一条工具结果算成功还是失败。

    [2026-11-07 修·判定失真] 旧实现只看错误前缀，于是「工具丢了 ok 标志」
    这类结果（job_kill 的"任务不存在"、run_fix 的 "exit=1"）被判成功。
    现在按**结构化事实**优先：ToolResult.ok → dict/JSON 的 ok/返回码/error →
    最后才回落到错误前缀（保住 160+ 个纯文本成功结果）。
    不要用"是否以 [ 开头"——成功结果也常以 [ 开头。
    """
    if isinstance(result, ToolResult):
        v = _ok_from_mapping({"ok": result.ok, "exit_code": result.exit_code,
                              "error": result.error})
        if v is not None:
            return v
    if isinstance(result, dict):
        v = _ok_from_mapping(result)
        if v is not None:
            return v
    text = str(result)
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            v = _ok_from_mapping(obj)
            if v is not None:
                return v
    return not stripped.startswith(ERR_PREFIXES)


def _platform_ok(name):
    """这个工具在当前平台发不发得出去。

    [2026-10-03] 单一事实源在 tools/platform_tools.py。这里只做一次
    frozenset 查询，成本可忽略；查表失败一律放行（宁可多发也不要发不出工具）。
    """
    try:
        from .platform_tools import is_applicable
        return is_applicable(name)
    except Exception:
        return True


# ── 工具 schema 按需加载（[2026-10-11] 新增，默认关）────────────────
#: 进程级"保留过就一直是保留"集合。
#: [2026-10-16 修·缓存实测] 第一版按会话（`_STATE["session"]`）存 —— 会话键一变
#: （新建/切换会话、探测进程没传 session）上一轮保住的工具就**从中间消失**，
#: 前缀被打断 → 请求从第 0 个工具起就不同 → 缓存全废（实测与用户看到的
#: "缓存 15%、单轮 88.3k token"完全吻合）。
#: 现在只按"进程内见过"来累积：工具块**只会往末尾追加**，永不收缩。
_LEAN_STICKY = set()
#: 进程级"首次加入顺序"：输出工具块时照这个顺序（配合冻结 = 逐字节稳定）
_LEAN_ORDER = []
#: 全局只追加顺序：[名字...]。**刻意不分会话** ——
#: [2026-10-16 修·缓存实测] 第一版按会话存顺序，结果 `STATE["session"]` 一变
#: （新建会话、切会话、探测进程里没传 session）整份顺序就重置 → 工具块**整体重排**
#: → 请求前缀从第 0 个工具就不同 → 缓存全废（实测 `tools 段一致: False`，
#: 与用户看到的"缓存 15%、单轮 88.3k token"完全一致）。
#: 进程级一份顺序，跨会话也共享同一个前缀，比按会话更稳。
#: 进程内**冻结**的工具名单（首次算定后不再变）。
#: [2026-10-16 修·缓存实测·最终版] 走过三段弯路，记下来免得再犯：
#:   ① 按任务挑 → 前几轮持续增长，新工具**插在中间**，前缀断；
#:   ② 改成"按首次加入顺序追加" + 预热 → 函数级实测前缀稳了（前 78 一致 ✓），
#:      但**真实请求**仍然 `tools 段一致: False`：因为保留集合里还掺着按会话/瞬时的部分
#:      （`_TRANSIENT`、按会话 sticky），会话键一变集合就从中间少几个 → 又从中间断；
#:   ③ 现在：**首次算定即冻结**（本进程内每次调用发的工具块逐字节相同）。
#: 代价是"本进程第一次的任务决定这一份集合"（仍是 核心∪预热∪任务相关，实测比全量小 ~25%）；
#: 换来的是**每次都命中前缀缓存** —— 而断一次前缀，整段上下文（实测每轮 20~88k token）
#: 都要全价重读，比工具块大小重要得多。
_LEAN_FROZEN = None


def lean_enabled() -> bool:
    try:
        from .. import config as _c
        return bool(getattr(_c, "TOOL_SCHEMA_LEAN", False)) or _simple_on()
    except Exception:                                            # noqa: BLE001
        return False


def lean_words(task_text) -> set:
    """从任务文本抽关键词：英文/下划线词（>=3 字符）+ 中文二元组。"""
    s = str(task_text or "").lower()
    out = set(re.findall(r"[a-z0-9_]{3,}", s))
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", s):
        out.update(run[i:i + 2] for i in range(0, len(run) - 1))
    return out


def _lean_extra_keep() -> set:
    try:
        from .. import config as _c
        raw = str(getattr(_c, "TOOL_SCHEMA_LEAN_EXTRA", "") or "")
    except Exception:                                            # noqa: BLE001
        raw = ""
    return {x.strip() for x in raw.replace("，", ",").split(",") if x.strip()}


def _lean_match(pool, task_text, limit=0):
    """按任务关键词挑工具。

    [2026-10-30 省 token] 原来返回**全部命中**。中文二元组（"文件""检查""任务"）
    在 570 个工具的描述里几乎人人命中：实测"帮我修一下这个 Python 文件的报错"
    一类的任务文本能带进 **156 个**工具 / 49,989 字符 schema（≈25k token/次）。
    改为按「命中词数降序 + 名字升序」打分，`limit > 0` 时只留前 limit 个 ——
    排序是确定的，前缀仍然逐字节稳定；没带上的工具照旧可 find_tools / execute。
    """
    words = lean_words(task_text)
    if not words:
        return set()
    scored = []
    for t in pool or []:
        fn = t.get("function") or {}
        name = str(fn.get("name") or "")
        desc = str(fn.get("description") or "").lower()
        score = sum(1 for w in words if w in name.lower() or w in desc)
        if score:
            scored.append((-score, name))
    if limit and len(scored) > limit:
        scored.sort()
        scored = scored[:limit]
    return {n for _, n in scored}


def reset_lean_cache():
    """清空粘性集合与冻结名单（切模式、显式重设基线时调用）。"""
    global _LEAN_FROZEN
    _LEAN_STICKY.clear()
    del _LEAN_ORDER[:]
    _LEAN_FROZEN = None
    return True


#: 「预热」用的常见活描述：第一轮就把这些相关的工具一起带上。
#: [2026-10-16 新增·省 token 实测] 粘性"只增不减"的设计没错，但**前几轮持续增长 =
#: 持续毁缓存**：实测同一会话按任务挑，第 1→2 轮新增 12 个、第 2→3 轮又新增 4 个，
#: 每次变化都让整段前缀**全价重读**（DeepSeek 命中缓存单价约 1/10）。
#: 于是把"常见活"相关的工具在**第一轮**一次带上：前缀从开始就稳定，
#: 体积仍远小于全量（全量 112 个 / 34.6k 字符）。任务特有的部分照旧走按任务匹配 + 粘性。
_LEAN_WARM_TEXT = ("改代码 写文件 读文件 搜索 命令 执行 分析 报告 表格 图片 计划 "
                   "记忆 会话 任务 网页 下载 压缩 安装 检查 修复 日志 配置")

#: [2026-10-30 省 token] 预热的**显式白名单**（按工具名，确定性）。
#: 原来只用 `_LEAN_WARM_TEXT` 做文本匹配，可那段文本里的「任务 / 配置 / 检查 /
#: 记忆」等中文二元组几乎命中所有工具描述：实测 570 个池子里匹配出 **278 个**，
#: 工具 schema 84,519 字符（≈42k token/次）—— 「精简」反而成了最大的一笔浪费
#: （固定开销 99,807 字符/次，工具占 81%）。
#: 预热的本意只是「常见活别等到第二轮才解锁」，所以钉成一份小名单：
#: 名字在池子里存在就用它；一个都命中不了（老仓 / 精简池）才回退到文本匹配并截断。
_LEAN_WARM_NAMES = (
    "web_search", "web_read", "web_fetch", "download_file",
    "create_docx", "create_xlsx", "create_pptx",
    "image_ocr", "see_image", "list_apps", "open_app", "phone_status",
    "save_task", "load_task", "list_tasks", "episode_remember", "episode_recall",
)
#: 回退路径最多带几个预热工具（保前缀稳定 + 体积可控）。
_LEAN_WARM_MAX = 12


def _lean_warm(pool):
    """第一轮预热带上的工具名（确定性：同样输入 -> 同样集合，不算"变化"）。

    [2026-10-30 省 token] 白名单优先；命中不足 10 个才回退到文本匹配，并按名字
    排序截断到 `_LEAN_WARM_MAX` —— 排序是确定的，所以前缀仍然逐字节稳定。
    """
    by_name = set()
    for t in pool or []:
        by_name.add(str((t.get("function") or {}).get("name") or ""))
    out = {n for n in _LEAN_WARM_NAMES if n in by_name}
    if len(out) >= 10:
        return out
    hit = _lean_match(pool, _LEAN_WARM_TEXT)
    return set(sorted(hit)[:_LEAN_WARM_MAX])


def lean_filter(pool, task_text=None):
    """精简本次要发的工具 schema。**关着就原样返回**（默认行为不变）。

    保留集合 = CORE_TOOLS ∪ 已解锁 ∪ 配置额外常驻 ∪ 与任务文本相关 ∪ **预热常见活** ∪ 进程粘性。
    **[2026-10-16 最终口径] 首次算定即冻结**：本进程内每次调用发出的工具块**逐字节相同**
    （名字、顺序都不变）—— 这是保前缀缓存最省事、也最有效的一招，理由见 `_LEAN_FROZEN` 注释。
    要重新算：`reset_lean_cache()`（切模式/重设基线时会自动调）。
    """
    pool = list(pool or [])
    if not lean_enabled():
        return pool
    global _LEAN_FROZEN
    by_name = {str((t.get("function") or {}).get("name") or ""): t for t in pool}
    if _LEAN_FROZEN is not None:
        # 冻结之后：**逐字节相同**（顺序照冻结时那份；池子里没有的略过）。
        # 只有**主动扩容**才破例 —— 模型刚点了某工具（_TRANSIENT）或基线解锁变多：
        # 那是"能力"问题，不能因为省缓存就不给用；此时**把新工具追加到末尾**
        # （前缀仍然保住，只多一次尾巴上的增长）。
        try:
            _must = _core_tools() | set(_TRANSIENT) | _lean_extra_keep()
            _extra = [n for n in _must if n in by_name and n not in set(_LEAN_FROZEN)]
        except Exception:                                        # noqa: BLE001
            _extra = []
        if not _extra:
            _out = [by_name[n] for n in _LEAN_FROZEN if n in by_name]
            return _out or pool
        for _n in _extra:
            if _n not in _LEAN_ORDER:
                _LEAN_ORDER.append(_n)
            if _n not in _LEAN_FROZEN:
                _LEAN_FROZEN.append(_n)
        _LEAN_STICKY.update(_extra)
        return [by_name[n] for n in _LEAN_FROZEN if n in by_name]
    try:
        from .. import config as _c
        cap = int(getattr(_c, "TOOL_SCHEMA_LEAN_MAX", 0) or 0)
    except Exception:                                            # noqa: BLE001
        cap = 0
    names_all = set(by_name)
    try:
        from .. import config as _c2
        keep_baseline = bool(getattr(_c2, "TOOL_SCHEMA_LEAN_KEEP_UNLOCKED", False))
    except Exception:                                            # noqa: BLE001
        keep_baseline = False
    _load_unlocked()
    # 核心 ∪ 模型刚主动要的（_TRANSIENT）∪ 额外常驻；预设基线解锁默认裁掉
    # （它们仍可被 execute 调用，且 find_tools 常驻可随时发现/解锁）。
    keep = _core_tools() | set(_TRANSIENT) | _lean_extra_keep()
    if keep_baseline:
        keep |= set(_UNLOCKED)
    if not _simple_on():
        keep |= _lean_warm(pool)              # [2026-10-16] 第一轮就稳定，别让前缀慢慢长
    # [2026-10-30 省 token] 任务匹配也限量：不设上限时中文二元组会把工具池
    # 扫进来一大半（实测 156 个 / 50k 字符）。24 个够覆盖本轮真用得着的，
    # 其余走 find_tools（常驻在核心面）。
    if not _simple_on():
        keep |= _lean_match(pool, task_text, limit=24)
    keep |= _LEAN_STICKY
    keep &= names_all                     # 只保留这次池子里真有的
    if cap and len(keep) > cap:
        keep = _core_tools() | set(_TRANSIENT) | _lean_extra_keep()
        if not _simple_on():
            keep |= _lean_warm(pool)
        keep &= names_all
    _LEAN_STICKY.update(keep)             # 进程级只增不减

    # ── 输出顺序：进程级"首次加入顺序"（稳定），随后**冻结**本次的工具名单 ──
    # 由实测得来：DeepSeek 的上下文缓存按**前缀**命中，只要工具块的**顺序或内容**在中间变一下，
    # 从变化点往后的全部内容都要全价重读（实测每轮 20~88k token 全价）。冻结之后
    # 本进程每次调用发的工具块**逐字节相同**，前缀永远命中。
    order = _LEAN_ORDER
    for _n in sorted(keep):
        if _n not in order:
            order.append(_n)
    _names = [n for n in order if n in keep and n in by_name]
    _LEAN_FROZEN = list(_names)
    return [by_name[n] for n in _names]


def lean_stats() -> dict:
    """给诊断/证据用：精简是否开启、粘性集合多大、是否已冻结。"""
    return {"on": lean_enabled(),
            "sessions": {"global": len(_LEAN_STICKY)},
            "frozen": _LEAN_FROZEN is not None,
            "frozen_tools": len(_LEAN_FROZEN or [])}


def get_tools(task_text=None):
    """返回本次请求要带的工具 schema。

    [2026-09-30] 全开模式下返回「当前所有已注册工具」——不写死快照，
    所以后加载的 capabilities/ 与插件工具会自动包含进来。
    """
    _load_unlocked()
    # [2026-10-09 fix] 确保内置工具**完整加载过一次**：绝不能静默发出没有工具的请求。
    # 由来（实测两轮）：/plan /team /goal 的执行体（子 agent）跑在**调用方进程**里，
    # 而 CLI 前端只是个 HTTP 客户端，不调 load_builtin()。第一版只判 `if not TOOL_MAP`，
    # 结果被现实打脸：前端经常因别的路径顺手 import 了 tools/sandbox.py，
    # TOOL_MAP 里躺着 approval_gate + emergency_stop 两个工具 —— 非空，守卫直接放行，
    # 子 agent 依旧只能回"我没有文件系统工具"（用户第二轮 /goal 仍是 0/6）。
    # 判据必须是"完整加载过没有"，交给 tools.ensure_loaded()（内部看 _LOADED 标志）。
    # 放在这里而不是各调用方，是因为这是「发请求」的唯一出口，一处收口全覆盖。
    try:
        from ..tools import ensure_loaded
        ensure_loaded()
    except Exception:
        _qnote(sys.exc_info()[1], "tools/registry:get_tools:ensure_loaded")
    # [2026-11-01] agent-lite 档：**只发这 5 个手写紧凑 schema**（约 700 字符，
    # 而注册表里同名工具带完整说明约 4-5K 字符）。工具名与参数跟真实处理器一致，
    # 执行仍然走 TOOL_MAP，不影响功能 —— 省下的全是不必要的描述文字。
    try:
        from ..agent.simple_mode import lite_only as _lite_only
        if _lite_only():
            return [dict(t) for t in LITE_TOOLS]
    except Exception:                                    # noqa: BLE001
        pass
    if _UNLOCK_ALL:
        pool = [t for t in TOOLS if _platform_ok(t["function"]["name"])]
    else:
        active = _core_tools() | _UNLOCKED
        pool = [t for t in TOOLS
                if t["function"]["name"] in active
                and _platform_ok(t["function"]["name"])]
    # [2026-10-11] 工具 schema 按需加载（默认关：关着 lean_filter 原样返回）
    return lean_filter(pool, task_text)


def list_names():
    _load_unlocked()
    if _UNLOCK_ALL:
        return sorted(n for n in TOOL_MAP.keys() if _platform_ok(n))
    active = _core_tools() | _UNLOCKED
    return sorted(n for n in TOOL_MAP.keys()
                  if n in active and _platform_ok(n))


def list_all_names():
    return sorted(TOOL_MAP.keys())


def is_unlock_all():
    _load_unlocked()
    return bool(_UNLOCK_ALL)


def set_unlock_all(on=True):
    """开启/关闭「工具全开」模式。开启后所有已注册工具都发给模型。"""
    reset_lean_cache()      # 模式/基线变了 -> 粘性工具集合重置
    global _UNLOCK_ALL
    _load_unlocked()
    _UNLOCK_ALL = bool(on)
    if _UNLOCK_ALL:
        # 顺手把当前已注册的都记进解锁集合，方便 list_unlocked 之类查看；
        # 真正的发送判定走 _UNLOCK_ALL，不依赖这份快照。
        _UNLOCKED.update(TOOL_MAP.keys())
    _save_unlocked()
    _invalidate_context_cache()
    return _UNLOCK_ALL


# [2026-10-01] 临时解锁：find_tools 解锁的工具进这里，回合结束自动锁回。
# 与 _UNLOCKED（预设基线）分开记，避免「用完即锁」把预设该常驻的也锁掉。
_TRANSIENT = set()


def unlock(names, transient=False):
    _load_unlocked()
    names = set(names)
    new = names - _UNLOCKED - _core_tools()
    _UNLOCKED.update(names)
    if transient:
        _TRANSIENT.update(names)
    if new:
        _save_unlocked()
    _invalidate_context_cache()
    return sorted(new)


def lock_transient():
    """把临时解锁的工具锁回去，保留预设基线。回合结束时调用。"""
    global _TRANSIENT
    _load_unlocked()
    if not _TRANSIENT:
        return []
    drop = _TRANSIENT & _UNLOCKED - _core_tools()
    _UNLOCKED.difference_update(drop)
    _TRANSIENT = set()
    if drop:
        _save_unlocked()
        _invalidate_context_cache()
    return sorted(drop)


def set_baseline(names):
    """切换预设时用：清空解锁集，只留该模式声明的基线。"""
    reset_lean_cache()      # 模式/基线变了 -> 粘性工具集合重置
    global _UNLOCKED, _TRANSIENT, _UNLOCK_ALL
    _UNLOCK_ALL = False
    _UNLOCKED = set(names) - _core_tools()
    _TRANSIENT = set()
    _save_unlocked()
    _invalidate_context_cache()
    return sorted(_UNLOCKED)


def lock_all():
    """回到核心工具集，并退出全开模式。"""
    reset_lean_cache()      # 模式/基线变了 -> 粘性工具集合重置
    global _UNLOCKED, _UNLOCK_ALL
    _UNLOCK_ALL = False
    _UNLOCKED = set()
    _save_unlocked()
    _invalidate_context_cache()


def _invalidate_context_cache():
    """解锁集合变了，context 里缓存的固定开销（工具 schema 字符数）要重算。"""
    try:
        from ..agent import context as _ctx
        _ctx.reset_fixed_cache()
    except Exception:
        _qnote(sys.exc_info()[1], "tools/registry:237")
        pass


def _permission_gate(name, args):
    """工具执行前的权限闸门。

    返回 None = 放行；返回字符串 = 拒绝，该字符串直接当工具结果回给模型。

    放在 registry.execute 这么底层，是因为工具执行的入口不止一条：
    主循环走 agent/parallel_tools，但子 agent、专家团、定时任务、工作流、
    MCP、网页端都是直接调这里的（共 6 条路径）。闸门只挂在上层的话，
    这些路径全都能绕过去。挂在唯一出口才算真的关上了。

    [2026-10-15 修·实跑发现] 原来这里写着"权限模块本身出问题时不拦——安全机制
    不该变成新的故障点"，于是**三处异常一律 `return None`（放行）**。这条闸门是
    全项目工具执行的唯一出口，它 fail-open 等于所有安全判定在异常时归零。
    现在改成 fail-closed：拿不到"能不能做"的结论，就不做，并把原因说清楚。
    """
    try:
        from ..safety import permission as _perm
    except Exception as _e_imp:
        _qnote(_e_imp, "tools/registry:permission-import")
        return ("[权限未通过] 权限模块不可用（%s: %s），按最保守处理：拒绝执行。"
                "这是安全机制自检失败，不是工具故障。"
                % (type(_e_imp).__name__, _e_imp))
    try:
        if _perm.is_approved():
            return None
    except Exception as _e_app:
        # 读不出审批态 = 不确定，交给下面的 decide 给结论（比"当已批准"保守）
        _qnote(_e_app, "tools/registry:is-approved")
    try:
        # [D4.6] 单点收口：所有裁决汇到 safety/gates.gate（= 权限 decide +
        # sentinel 复核 + plan 模式读限制到工作区）。写工具在 plan 模式的
        # 拦截由模式运行时与 mode_gate 兜底，gate 不重复接。
        from ..safety import gates as _gates
        d = _gates.gate(name, args)
    except Exception as _e_dec:
        _qnote(_e_dec, "tools/registry:decide")
        return ("[权限未通过] 权限判定异常（%s: %s），按最保守处理：拒绝执行。"
                "这不是工具故障；修复权限模块后再试。"
                % (type(_e_dec).__name__, _e_dec))
    if d.get("action") == "allow":
        return None
    try:
        ok, msg = _perm.request_approval(name, args, d)
    except Exception as _e_req:
        _qnote(_e_req, "tools/registry:request-approval")
        return ("[权限未通过] 审批通道异常（%s: %s），按最保守处理：拒绝执行。"
                % (type(_e_req).__name__, _e_req))
    if ok:
        return None
    try:
        lvl = _perm.label(_perm.get_level())
    except Exception:
        lvl = "?"
    return (f"[权限未通过] {msg}。原因：{d.get('reason', '')}。"
            f"当前档位：{lvl}。"
            "这不是工具故障：用户可以换权限档位（set_permission），"
            "或者换个不需要权限的做法，别原样重试。")


def _mode_gate(name, args):
    """计划模式的只读拦截。返回 None = 放行；返回字符串 = 拒绝并回给模型。

    [2026-10-09 重写·P0] 三个问题一起修：

    1) **按能力拦截，不再手抄黑名单**。原来只拦 12 个"改文件"工具，而 `run_shell`
       被当成"只读"放行、命令内容零限制；默认权限档 full + CONFIRM_SHELL=False，
       于是 plan 模式下 `run_shell "echo x > f"`、`python -c "open('f','w')"`、
       甚至改写闸门自己的状态文件全都畅通 —— 而 prompt 写着"写操作已拦截"。
       现在改成 `mode_registry.plan_allows()`：**只读白名单 deny-by-default**，
       shell 另走只读子命令白名单（禁重定向/管道/串接）。
    2) **fail-closed**。原来 `except: return None` = 闸门坏了当没坏。现在：
       状态文件损坏（存在但读不出）时按最保守处理 —— 只读工具照常，写/执行类
       一律拒绝并给出可操作提示，同时写 quiet 审计。
    3) **口径诚实**：拒绝文案不再笼统说"写操作已拦截"，而是说明"本工具没执行、
       当前是只读阶段"，并把用什么替代讲清楚。
    """
    try:
        from ..modes import state as _ms
        from ..modes import mode_registry as _mr
        st, health = _ms.load_mode_state_ex()
    except Exception as _e:
        _qnote(_e, "tools/registry:mode-gate-load")
        return ("[计划模式·只读拦截] 读不到模式状态（%s），按最保守处理：%s **没有执行**。"
                "请检查/删除 data/current_mode_state.json 后重试。"
                % (type(_e).__name__, name))

    if health == "corrupt":
        try:
            _qnote(RuntimeError("模式状态文件损坏，闸门 fail-closed"),
                   "tools/registry:mode-state-corrupt")
        except Exception as _e:
            _qnote(_e, "tools/registry.py:521")
        if _mr.plan_allows(name, args):
            return None
        return ("[计划模式·只读拦截] 模式状态文件已损坏、无法判断当前模式，"
                "按最保守处理：%s **没有执行**。\n"
                "请删除 data/current_mode_state.json（或修复它）后重试；"
                "只读工具（read_file / list_dir / grep / 只读 git 命令等）不受影响。"
                % name)

    try:
        if not st.get("awaiting_approval"):
            return None
        if "plan" not in (st.get("modes") or []):
            return None
    except Exception:
        return None

    if _mr.plan_allows(name, args):
        return None
    return ("[计划模式·只读拦截] 现在有待批准的计划，%s **没有执行**。\n"
            "计划阶段只允许只读操作（read_file / list_dir / grep / web_search，"
            "以及只读 shell：git log|status|diff、dir/ls、pytest --collect-only 等）。\n"
            "要动手请先 /approve 批准方案（或 /reject 放弃）。"
            % name)


def _required_params(name):
    """从已注册 schema 里取该工具的必填参数名。"""
    for t in TOOLS:
        fn = t.get("function") or {}
        if fn.get("name") == name:
            return list((fn.get("parameters") or {}).get("required") or [])
    return []


def _schema_of(name):
    """从已注册 schema 里取该工具的参数 schema（别名先解析成真名）。"""
    real = TOOL_ALIASES.get(name, name)
    for t in TOOLS:
        fn = t.get("function") or {}
        if fn.get("name") == real:
            return fn.get("parameters") or {}
    return {}


def _type_problem(name, args):
    """[2026-11-03] 按 schema 做浅层类型校验；返回可读错误或 None。

    校验器自身异常一律放行（绝不把校验变成新的故障点）。
    """
    try:
        from . import argcheck as _ac
        issues = _ac.problems(_schema_of(name), args or {})
        if issues:
            return _ac.message(name, issues)
    except Exception:                                        # noqa: BLE001
        return None
    return None


def _args_problem(name, args):
    """检查必填参数是否为空。返回 None 表示没问题。

    [2026-09-30 fix] 以前这里没有校验：模型发来空参数的工具调用
    （xlly.log 实测 write_file 连续 7 次 arguments={}），execute() 直接
    fn(**{}) -> TypeError -> 只回一句 "[工具异常] write_file() missing 2
    required positional arguments"。模型看不到"该怎么改"，只好原样重发，
    连续空转 7 轮，每轮都是一次完整的模型调用。
    现在提前拦下，并把该补哪几个参数明确告诉它。
    """
    if not isinstance(args, dict):
        return f"参数必须是 JSON 对象，收到的是 {type(args).__name__}"
    req = _required_params(name)
    if req and not args:
        return (f"这次调用没有带任何参数，但 {name} 必填参数是："
                f"{', '.join(req)}")
    missing = [k for k in req if k not in args]
    if missing:
        return (f"缺少必填参数：{', '.join(missing)}。"
                f"{name} 的必填参数是：{', '.join(req)}")
    empty = [k for k in req if k in args and str(args[k]).strip() == ""]
    if empty and len(empty) == len(req):
        return (f"必填参数全为空：{', '.join(empty)}。"
                f"请带上实际内容重新调用，不要重发空参数。")
    return None


def _ensure_builtin_loaded():
    """确保内置工具完整加载过一次（幂等、便宜）。

    [2026-10-10 新增] 为什么要在 execute() 里也收一次口：
    `get_tools()` 那处守卫挡的是"发请求"的路径，但 `execute()` 是**执行**的
    唯一出口，两者并不等价 —— 子 agent（agents/orchestrator.run_one、
    team_engine、autopilot）直接 `from ..tools.registry import execute`，
    **从不调用 get_tools()**。于是那处自愈对它们是空门：
    `/goal` 的第一步报「缺 sandbox_run/shell 类工具」→ 后继步骤集体 skipped。
    生产物证：data/goals 下 10-09 的三条独立记录都是同一个错，
    汇总 21 done / 23 failed（done 多半是"拆解失败退化成单步"）。

    判据沿用 get_tools 的结论：必须看"完整加载过没有"（_LOADED），
    只判 TOOL_MAP 非空会被顺手 import 的一两个模块骗过去。
    """
    try:
        from . import ensure_loaded
        return ensure_loaded()
    except Exception:
        _qnote(sys.exc_info()[1], "tools/registry:_ensure_builtin_loaded")
        return False


def _with_repeat_hint(name, count, out):
    """重复调用 >=3 次时在结果末尾加提示（不拦截、不改前缀/判定）。"""
    try:
        if int(count or 0) >= 3 and isinstance(out, str) and out:
            from .repeats import hint_text
            text = out + hint_text(name, int(count))
            # 拼提示会把 ToolResult 降级成纯 str，结构化成败标志随之丢失。
            if isinstance(out, ToolResult):
                return ToolResult(text, ok=out.ok, exit_code=out.exit_code,
                                  error=out.error)
            return text
    except Exception:                                        # noqa: BLE001
        pass
    return out


def execute(name, args, _trusted=False):
    """执行工具。

    _trusted=True 用于 agent 自身的内部记账调用（如内核反思写情节记忆），
    这些不是外部指令，没必要过闸门；外部和模型发起的调用一律默认走闸门。
    """
    fn = TOOL_MAP.get(name)
    if not fn:
        # [2026-10-11] 别名先翻译成真名再查（如 agentlang -> agents_lang）。
        # 别名不占 TOOL_MAP 的位，保住「实现数 == schema 数」这个不变量。
        _real = TOOL_ALIASES.get(name)
        if _real:
            fn = TOOL_MAP.get(_real)
    if not fn:
        # [2026-10-10] 先自愈再判"未知工具"。未完整加载时给出"未知工具"是
        # 最坏的一种错：子 agent 会以为**能力不存在**，于是换路或干等，
        # 而真实原因是注册表还没装。加载后重查一次，仍无才如实报未知。
        _ensure_builtin_loaded()
        fn = TOOL_MAP.get(name)
        if not fn:
            _real = TOOL_ALIASES.get(name)
            if _real:
                fn = TOOL_MAP.get(_real)
    if not fn:
        return f"[错误] 未知工具：{name}"
    if not _trusted:
        # [2026-10-09] 计划模式闸门排在权限闸门之前：状态本身就该拒的写操作，
        # 不该先弹一次批准窗去问用户。
        _mode_denied = _mode_gate(name, args)
        if _mode_denied is not None:
            return _mode_denied
        denied = _permission_gate(name, args)
        if denied is not None:
            return denied
        problem = _args_problem(name, args)
        if problem:
            # 给模型一句能照着改的话，避免它原样重试同一个空调用。
            return (f"[参数缺失] {problem}\n"
                    f"请把参数补全后重新调用 {name}，不要原样重发空参数。")
        _type_issue = _type_problem(name, args)
        if _type_issue:
            return _type_issue
        # [2026-10-03 新增] preflight 前置探测闸门。
        # 权限闸门管「要不要批准」，preflight 管「做了也是白做 / 说错话」，
        # 所以排在权限之后、真正执行之前。任何异常一律放行（fail-open），
        # 安全机制不该变成新的故障点（与 _permission_gate 同一取舍）。
        try:
            from ..safety import preflight as _pf
            _blocked = _pf.check(name, args)
        except Exception:
            _blocked = None
        if _blocked is not None:
            return _blocked
    # [2026-11-03] 回合内只读结果复用：白名单工具命中直接返回；任何其它工具
    # 执行都清空缓存（有副作用就可能改文件，宁可重读）。
    _rc_mod = None
    try:
        from . import result_cache as _rc_mod
        if not _rc_mod.is_cacheable(name):
            _rc_mod.invalidate()
        else:
            _hit = _rc_mod.get(name, args)
            if _hit is not None:
                return _hit
    except Exception:                                        # noqa: BLE001
        _rc_mod = None
    _repeat_n = 0
    try:
        # [2026-11-03 防死循环] 重复计数与提示在 timeout_guard.run_tool_body 内
        # （只对真正执行的调用计数；[忙碌] 拒绝不算）。异常带 `_repeat_n` 属性。
        from .timeout_guard import run_tool_body
        _out = run_tool_body(name, fn, args)
    except Exception as e:                              # noqa: BLE001
        # [0.28] 统一错误分类：区分「用户输入错 / 工具执行失败 / 系统异常」，
        # 并附上可能原因与可直接复制的修复命令。
        # 这里是全项目工具执行的**唯一出口**（覆盖 parallel_tools 的 6 条路径），
        # 所以收口在这一处即可全覆盖，不需要去改 100+ 个工具模块各自的 try。
        # 输出仍以 "[工具异常]"/"[错误]" 等既有前缀开头，result_ok() 判定不变。
        from ..errors import format_tool_failure
        _repeat_n = int(getattr(e, "_repeat_n", 0) or 0)
        return _with_repeat_hint(
            name, _repeat_n,
            format_tool_failure(name, e, where="tools/registry.execute"))
    # [2026-10-03 新增] 成功执行后回填证据，供规则 B（环境断言需现查）判定。
    try:
        from ..safety import preflight as _pf2
        _pf2.observe(name, _out)
    except Exception as _e:
        _qnote(_e, "tools/registry.py:661")
    try:
        if _rc_mod is not None and _rc_mod.is_cacheable(name):
            _rc_mod.put(name, args, _out)
    except Exception as _e:
        _qnote(_e, "tools/registry.py:result-cache")
    return _with_repeat_hint(name, _repeat_n, _out)

# [2026-09-28 fix] 移除尾部 4 个裸 import（repair/error/context_zone/classify_tools）：
# 工具模块统一由 tools/__init__.py 的 load_builtin() 加载，此处重复且易漏。


# ── 热加载支持（2026-09-29）────────────────────────────────────────
# 供 xlly_harness/hotload.py 使用：摘掉旧工具 -> 重载模块 -> 失败则原样还原。
# 单独抽出来放注册表里，是因为只有这里知道 TOOLS / TOOL_MAP 的内部结构。

def set_loading_module(modname):
    """标记「当前正在加载哪个模块」，tool() 装饰器据此记录工具归属。

    传 None 表示退出标记状态。
    """
    global _CURRENT_MODULE
    _CURRENT_MODULE = modname


def owner_of(name):
    """返回注册该工具的模块名，未知返回 None。"""
    if name in _TOOL_OWNER:
        return _TOOL_OWNER[name]
    fn = TOOL_MAP.get(name)
    return getattr(fn, "__module__", None) if fn else None


def tools_of_module(modname):
    """列出某个模块当前注册的全部工具名。"""
    if not modname:
        return []
    return sorted(n for n in TOOL_MAP if owner_of(n) == modname)


def remove_tools(names):
    """从注册表摘除工具（schema + 实现 + 归属）。解锁记录保留，重载回来即恢复。"""
    names = set(names or [])
    if not names:
        return []
    for n in names:
        TOOL_MAP.pop(n, None)
        _TOOL_OWNER.pop(n, None)
    TOOLS[:] = [t for t in TOOLS if t["function"]["name"] not in names]
    return sorted(names)


def snapshot(names=None):
    """备份工具当前状态，用于热加载失败回滚。

    names=None 备份全部。返回可传给 restore() 的结构。
    """
    if names is None:
        names = list(TOOL_MAP.keys())
    snap = {"schemas": [], "impls": {}, "owners": {}, "unlocked": set()}
    names = set(names)
    for t in TOOLS:
        n = t["function"]["name"]
        if n in names:
            snap["schemas"].append(t)
    for n in names:
        if n in TOOL_MAP:
            snap["impls"][n] = TOOL_MAP[n]
        if n in _TOOL_OWNER:
            snap["owners"][n] = _TOOL_OWNER[n]
    snap["unlocked"] = set(_UNLOCKED) & names
    return snap


def restore(snap):
    """按 snapshot() 的结果还原工具（回滚热加载失败）。"""
    if not snap:
        return
    remove_tools(list(snap.get("impls", {}).keys()))
    have = {t["function"]["name"] for t in TOOLS}
    for t in snap.get("schemas", []):
        if t["function"]["name"] not in have:
            TOOLS.append(t)
    TOOL_MAP.update(snap.get("impls", {}))
    _TOOL_OWNER.update(snap.get("owners", {}))
    if snap.get("unlocked"):
        _UNLOCKED.update(snap["unlocked"])
