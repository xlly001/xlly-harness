"""向用户提问：给选项让用户点选，或者让用户自由输入。

对标「会问人的 agent」：任务走到关键分叉点时先把方向问清楚，
而不是自己替用户拍板。

工作方式：
  - 工具在 agent 线程里阻塞等待；
  - 通过 hook 发 "ask_user" 事件，前端（TUI / 网页）渲染成选项框；
  - 用户提交后走 server 的 /v1/chat/answer -> submit_answer() 唤醒；
  - 没有交互通道（后台队列 / MCP / 定时任务）时直接返回提示，
    agent 按最合理默认继续，不会把任务卡死。

[2026-11-07 修·P2-01] 原来是**进程级单槽**（一份 `_BOX` + 一个 Event）：
两条提问同时到达时后到的整包覆盖先到的，`pending_info()` 只能报最后一条，
提交后两个等待者抢同一份答案（实测 30/30 错配，另一个拿到 `("empty","")`），
`cancel_wait()` 还是全局的。现在改成**每个提问一槽**：
  · `_PENDING` 按插入顺序保存未决提问（ask_id -> slot），各自一个 Event；
  · `pending_info()` 报队头 + `pending_count` + `pending` 列表；
  · `submit_answer(text, ask_id=...)` / `cancel_wait(ask_id=...)` 按提问标识路由；
  · 不传标识时只作用于队头（保住老的单提问调用路径，绝不一次清全部）；
  · 通道在等待期间关闭 -> 该槽记 `unanswered`，与用户主动交空（`empty`）分开。
"""
import re
import threading
import time
import uuid

from .registry import tool
import sys
from ..quiet import note as _qnote

_LOCK = threading.Lock()

# ask_id -> {
#   event, question, options, allow_input, answer, state, turn_id, t0
# }
# state: pending（还在等）/ answered（收到回答）/ cancelled（外部中断）/
#        unanswered（通道关闭，没人能再回答这条）
# dict 保持插入顺序，队头 = 最早的那条未决提问。
_PENDING = {}

HOOK = {"fn": None, "turn_id": None, "owner": None}

DEFAULT_TIMEOUT = 180


def set_hook(hook, turn_id=None, owner=None):
    """每轮由 loop 注入当前回合的事件回调。

    owner：[2026-10-16 新增] 这条通道是**谁**装的。
      · `"run_agent"` = 主循环自己装的（它也会自己撤）；
      · `None` = 外部**有意**装的（架构 ctx 的 channel()、CLI、测试）。
    区别只体现在 `clear_hook(require_owner=...)`：主循环只撤自己那条。
    """
    HOOK["fn"] = hook
    HOOK["turn_id"] = turn_id
    HOOK["owner"] = owner


def clear_hook(require_owner=None):
    """回合收尾：撤掉回调，顺手把没答完的问题标记失效。

    require_owner：[2026-10-16 新增] 只在"当前 hook 正是这个 owner 装的"时才清。

    为什么需要它：`agent/loop.py` 的 `run_agent(interactive=False)` 一进来就
    `clear_hook()`（后台/无人值守场景不该弹窗），而 `ask_tools.HOOK` 是**进程级
    单一全局** —— 于是**一次嵌套的、非交互的 run_agent 会把外层有意装好的
    "用户拍板通道"一起抹掉**。后果不是崩溃而是**静默降级**：本该弹给用户的审批
    变成「无交互通道 → 保守拒绝」，用户看到满屏被拒（`arch/base.py` 里记过两次
    同类故障）。它依赖时序（嵌套调用/后台线程），所以表现为**偶发红**。
    现在主循环只说"撤我自己那条"，外层通道不受影响。
    """
    if require_owner is not None and HOOK.get("owner") != require_owner:
        try:
            _qnote(RuntimeError("保留外层提问通道（当前 owner=%r，不是 %r）：不清 hook"
                               % (HOOK.get("owner"), require_owner)),
                   "tools/ask_tools:keep-outer-hook")
        except Exception:                                       # noqa: BLE001
            pass
        return
    HOOK["fn"] = None
    HOOK["turn_id"] = None
    HOOK["owner"] = None
    # 通道没了，未决提问就不会再有人回答：标记 unanswered 并唤醒等待者，
    # 让它们立刻返回"这条没被回答"，而不是继续睡到超时（也绝不能落成 empty）。
    with _LOCK:
        for slot in _PENDING.values():
            if slot["state"] == "pending":
                slot["state"] = "unanswered"
                slot["event"].set()
        _PENDING.clear()


def _new_ask_id():
    return "ask-" + uuid.uuid4().hex[:12]


def _slot_public(slot):
    return {
        "ask_id": slot["ask_id"],
        "question": slot["question"],
        "options": list(slot["options"]),
        "allow_input": bool(slot["allow_input"]),
        "turn_id": slot.get("turn_id"),
        "waiting_s": round(max(0.0, time.monotonic() - slot["t0"]), 1),
    }


def _pick_locked(ask_id=None, turn_id=None):
    """按标识挑一条未决提问；都不给时取队头（老的单槽语义）。

    返回 (ask_id, slot) 或 (None, None)。
    ask_id 给了但对不上时**不退回队头** —— 宁可报"已结束"，
    也不能把答案投给另一条提问。
    """
    if ask_id:
        return (ask_id, _PENDING[ask_id]) if ask_id in _PENDING else (None, None)
    if turn_id:
        tid = str(turn_id)
        for sid, slot in _PENDING.items():
            if str(slot.get("turn_id") or "") == tid:
                return sid, slot
        return None, None
    for sid, slot in _PENDING.items():
        return sid, slot
    return None, None


def is_waiting():
    """前端/插话逻辑用：现在是否有问题在等回答（可能不止一条）。"""
    return bool(_PENDING)


def pending_info():
    """当前待答提问。返回队头字段 + 全量列表，没有则 None。

    兼容旧调用方：`info["question"] / ["options"] / ["allow_input"] / ["turn_id"]`
    仍然是「队头那条」的含义；新增 `ask_id`、`pending_count`、`pending`
    （每条各自的 ask_id/question/options/turn_id/waiting_s）。
    """
    with _LOCK:
        if not _PENDING:
            return None
        rows = [_slot_public(s) for s in _PENDING.values()]
        head = dict(rows[0])
        head["pending_count"] = len(rows)
        head["pending"] = rows
        return head


def submit_answer(text, ask_id=None, turn_id=None):
    """把一次用户回答送进来，只唤醒对应那一槽。

    ask_id 精确路由；给了 turn_id 就投给该回合最早的待答提问；
    两者都不给时投给队头（老调用路径兼容，单提问时行为完全不变）。
    """
    val = str(text or "").strip()
    with _LOCK:
        sid, slot = _pick_locked(ask_id, turn_id)
        if slot is None:
            return False
        slot["answer"] = val
        slot["state"] = "answered"
        _PENDING.pop(sid, None)
        event = slot["event"]
    event.set()
    return True


def cancel_wait(ask_id=None, turn_id=None):
    """外部中断（用户点停止 / Ctrl-C）时让工具**尽快返回**。

    [2026-10-16 修·真缺陷] 这个函数一直存在，文档也写着"用户点停止时让工具尽快返回"，
    但全仓**只有 demo 和测试在调它** —— 产品代码从没接线。后果：

      · 用户按 Ctrl-C（或 Web 点停止）时，回合线程还卡在 `ask_raw` 的等待里，
        要一直等到超时（`ask_user` 默认 180s，权限确认是 `get_confirm_timeout()`）；
      · 而 CLI 已经打印「已中断」、Web 已经显示「已停止」—— 界面替后端宣布了结果；
      · 更糟的是原来的状态码是 `"empty"`，`ask_user` 会把它翻成
        「用户没有给出选择（空回复）。请按最合理的默认方案继续…」：
        **用户说的是"停"，模型听到的是"你看着办"**。

    现在：① `routes_chat.interrupt()` 会调它（停止 → 立刻不再等）；
    ② 返回状态改为独立的 `"cancelled"`，`ask_user` / `request_approval` 各自如实翻译。

    [2026-11-07 修·P2-01] 不再是全局取消：
      · 给 ask_id -> 只取消这一条；
      · 给 turn_id -> 只取消该回合名下的待答提问（可能多条）；
      · 都不给 -> 只取消队头一条（老的单提问调用路径；绝不会一次清空全部）。
    返回实际取消的条数。
    """
    with _LOCK:
        if ask_id:
            targets = [ask_id] if ask_id in _PENDING else []
        elif turn_id:
            tid = str(turn_id)
            targets = [sid for sid, s in _PENDING.items()
                       if str(s.get("turn_id") or "") == tid]
        else:
            targets = [next(iter(_PENDING))] if _PENDING else []
        events = []
        for sid in targets:
            slot = _PENDING.pop(sid)
            slot["answer"] = None
            slot["state"] = "cancelled"
            events.append(slot["event"])
    for ev in events:
        ev.set()
    return len(events)


def _norm_options(options):
    if not options:
        return []
    if isinstance(options, (list, tuple)):
        items = [str(o).strip() for o in options]
    else:
        raw = str(options).replace("｜", "|").replace("\n", "|")
        # 分隔符分三档：竖线/换行 > 分号/顿号 > 逗号
        if "|" in raw:
            items = raw.split("|")
        elif ";" in raw or "；" in raw or "、" in raw:
            items = re.split(r"[;；、]", raw)
        else:
            items = raw.split(",")
        items = [str(o).strip() for o in items]
    out = []
    for o in items:
        # 容忍 "1. xxx" / "2) xxx" / "3 xxx" 这种自带序号的写法
        o = re.sub(r"^\s*\d{1,2}\s*(?:[.、)）．]\s*|\s+)", "", o).strip()
        if o:
            out.append(o)
    return out[:9]


def _truthy(v):
    if isinstance(v, bool):
        return v
    if v is None:
        return True
    return str(v).strip().lower() not in ("false", "0", "no", "none", "null")


# 全角数字 -> 半角，手机输入法很容易打成全角
_FW_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")


def resolve_choice(text, options):
    """把用户的一次输入解析成三选一，前后端共用同一套规则。

    返回 (kind, value)：
      ("choice", 选项原文)  命中某个选项（回「2」/「２」/「2.」/「第2项」，
                            或干脆把选项文字原样打回来，都算选中）
      ("invalid", None)     回了数字但越界（如只给 2 个选项却回 5）
      ("input", 原文)       自由输入（用户没选，自己说了想法）

    注意：allow_input 的拦截不在这里做，因为解析层不知道调用方的策略，
    由前端 / ask_user 各自决定要不要放行自由输入。
    """
    s = str(text or "").strip()
    opts = list(options or [])
    if not s:
        return ("invalid", None)
    if not opts:
        return ("input", s)
    m = re.fullmatch(r"第?\s*(\d{1,3})\s*(?:[个项条])?\s*[.、)）．]?", s.translate(_FW_DIGITS))
    if m:
        i = int(m.group(1))
        if 1 <= i <= len(opts):
            return ("choice", opts[i - 1])
        return ("invalid", None)
    for o in opts:
        if s == str(o).strip():
            return ("choice", o)
    return ("input", s)


@tool("ask_user",
      "向用户提问并等待回答。给 options 时用户点选/回数字，不给则让用户自由输入。\n"
      "什么时候用：需求有多个合理方向、缺了关键信息、要用户拍板选方案、"
      "准备做不可逆操作前要确认。\n"
      "什么时候别用：能从上下文推断的别问，能自己查的别问，琐碎小事别问。\n"
      "一次只问一个问题；options 最多 9 个，每个不超过 20 字。\n"
      "返回形如「用户回答：xxx」。若返回「用户未回应」，按最合理默认继续做，"
      "并在结尾说明你的假设。",
      {
          "question": {"type": "string", "description": "要问用户的问题，一句话"},
          "options": {"type": "string",
                      "description": "可选项，用 | 分隔，例如「继续|暂停|换个方案」。留空则只让用户输入"},
          "allow_input": {"type": "boolean",
                          "description": "除了选选项，是否允许用户自己打字（默认 true）"},
          "timeout": {"type": "integer",
                      "description": "最多等多少秒，默认 180，上限 1800"},
      },
      ["question"])
def ask_raw(question, options=None, allow_input=True, timeout=None,
            reason_code="", reason=""):
    """底层提问：把问题推到前端并阻塞等回答。

    返回 (state, raw_answer)：
      ("no_channel", None)   没有交互通道（后台/无人值守）
      ("timeout", None)      超时没回
      ("cancelled", None)    用户中断了本轮
      ("unanswered", None)   等待期间通道关闭/提问作废 —— **没有人回答过**
      ("empty", "")          用户明确交了空
      ("ok", "用户原话")     正常回答

    [2026-11-07 修·P2-01] 每条提问独占一槽（自己的 Event 和答案格），
    不再整包覆盖 `_BOX`；`unanswered` 与 `empty` 必须分开，
    否则模型会把"这条没人答"当成"用户回答了空"。

    权限确认（safety.permission.request_approval）也走这个函数，
    这样它绕得开 ask_user 本身的权限拦截。

    审批原因（``reason_code`` / ``reason``）：默认都是空串，**本函数不自造
    任何默认原因码**。只有审批链路的调用方显式传值时才透传到前端；普通
    提问保持空串，展示层据此不拼「审批原因」那一行（见
    ``core.approval.approval_reason_line``）。这两个参数**不进工具 schema**：
    ``reason_code`` 是内核契约（跨设备稳定），不能让模型自由编造。
    """
    q = str(question or "").strip()
    opts = _norm_options(options)
    allow = _truthy(allow_input)

    hook = HOOK.get("fn")
    if not hook:
        return "no_channel", None

    try:
        limit = float(timeout) if timeout is not None else DEFAULT_TIMEOUT
    except (TypeError, ValueError):
        limit = DEFAULT_TIMEOUT
    limit = max(1.0, min(limit, 1800.0))

    # 归属回合：hook 显式给了就用；server 的并发回合走 turn_context（STATE 里没有
    # turn_id），补读一次才能让 interrupt 按回合精确取消，而不是退回一刀切。
    turn_id = HOOK.get("turn_id")
    if not turn_id:
        try:
            from ..turn_context import get as _tc_get
            turn_id = _tc_get("turn_id") or None
        except Exception:
            turn_id = None

    ask_id = _new_ask_id()
    slot = {
        "ask_id": ask_id,
        "event": threading.Event(),
        "question": q,
        "options": opts,
        "allow_input": allow,
        "answer": None,
        "state": "pending",
        "turn_id": turn_id,
        "t0": time.monotonic(),
    }
    # 先登记再发事件：hook 里同步 submit_answer（CLI/测试的常见写法）
    # 必须能找到这一槽，否则会落成"提问刚发出就说已经结束"。
    with _LOCK:
        _PENDING[ask_id] = slot

    payload = {"question": q, "options": opts, "allow_input": allow,
               "timeout": int(limit), "ask_id": ask_id,
               # [2026-11-10 L14 五审] 审批原因透传：缺省空串，不造默认码。
               "reason_code": str(reason_code or ""),
               "reason": str(reason or "")}
    try:
        hook("ask_user", payload)
    except Exception as e:
        _qnote(e, "tools/ask_tools:hook")
        with _LOCK:
            _PENDING.pop(ask_id, None)
        return "no_channel", None

    # [2026-10-14 修·审计发现] 原来是 `event.wait(limit)` 一口气睡到超时：界面停住时，
    # 日志里**没有任何痕迹**说明它其实在等用户回答（"卡住"最难定位的一类）。
    # 改成短片等待 + 每片写一条等待日志（问题前 60 字 / 已等秒 / 上限）；
    # **总时长与返回契约完全不变**（到 limit 仍未回答照旧返回 "timeout"）。
    # 注意：_qnote 已在模块顶部导入，这里**不要**再在函数内 import（那会让整个函数
    # 把它当局部名，本函数后面在 except 之外引用就会 UnboundLocalError —— 文档记过两次）。
    got = False
    waited = 0.0
    _slice = 15.0
    _qnote(RuntimeError("等待用户回答：%s（上限 %.0fs）" % (q[:60], limit)),
           "tools/ask_tools:ask_raw")
    while waited < limit:
        piece = min(_slice, limit - waited)
        if slot["event"].wait(piece):
            got = True
            break
        waited += piece
        if waited < limit:
            _qnote(RuntimeError("仍在等待用户回答：%s（已等 %.0fs / 上限 %.0fs）"
                                % (q[:60], waited, limit)),
                   "tools/ask_tools:ask_raw")
    with _LOCK:
        _PENDING.pop(ask_id, None)
        state = slot["state"]
        ans = slot["answer"]

    # 被外部中断打断：必须与"超时/空回复"区分开（说反了就是让模型继续硬干）
    if state == "cancelled":
        return "cancelled", None
    # 通道在等待期间关闭 / 提问被作废：有人回答过和没人回答是两件事
    if state == "unanswered":
        return "unanswered", None
    # 边界竞争：答案可能恰好在超时那一刻落进本槽（state 已是 answered，
    # 但 wait() 先一步返回 False）。以槽内状态为准，别把真答案丢成 timeout。
    if state != "answered" and not got:
        return "timeout", None
    ans = (ans or "").strip()
    if not ans:
        return "empty", ""
    return "ok", ans


def ask_user(question, options=None, allow_input=True, timeout=None):
    q = str(question or "").strip()
    if not q:
        return "[!!] question 不能为空"

    # 权限级别：全部权限模式下不打扰用户，让 agent 自己拍板。
    # 只拦 agent 主动的提问，权限确认走 ask_raw，不受影响。
    try:
        from ..safety.permission import get_level
        if get_level() == "full":
            return ("（当前是「全部权限」模式，不打扰用户）请自己判断最合理的"
                    "方案直接继续执行，并在最终回复里说明你做的选择和假设。")
    except Exception:
        _qnote(sys.exc_info()[1], "tools/ask_tools:239")
        pass

    opts = _norm_options(options)
    allow = _truthy(allow_input)
    try:
        limit = float(timeout) if timeout is not None else DEFAULT_TIMEOUT
    except (TypeError, ValueError):
        limit = DEFAULT_TIMEOUT
    limit = max(1.0, min(limit, 1800.0))

    state, ans = ask_raw(q, opts, allow, limit)
    if state == "cancelled":
        # [2026-10-16 新增] 用户中断了这一轮：**不能**再说"请按最合理的默认方案继续"
        # （那是"用户没回答"的说法，与"用户喊停"正好相反）。
        return ("（用户中断了本轮，提问已作废）不要再继续执行，"
                "直接停下并简要说明当前进度。")
    if state == "unanswered":
        # [2026-11-07 新增] "没人回答"不是"用户回答了空"：后者是用户明确交白，
        # 前者是这条提问在等待期间被作废（通道关闭），模型必须知道区别。
        return ("（这条提问没有被回答：等待期间提问通道关闭/提问作废，"
                "不是用户回答了空）请按最保守的默认方案继续"
                "（涉及不可逆操作时按不做处理），并在最终回复开头说明你的假设。")
    if state == "no_channel":
        return ("（当前没有交互通道：后台任务/无人值守运行中）"
                "请按最合理的默认方案继续执行，并在最终回复里说明你的假设。")
    if state == "timeout":
        return (f"用户未回应（等待 {int(limit)} 秒）。"
                "请按最合理的默认方案继续，并在最终回复开头说明你的假设。")
    if state == "empty":
        return ("用户没有给出选择（空回复）。"
                "请按最合理的默认方案继续，并说明你的假设。")

    kind, val = resolve_choice(ans, opts)
    if kind == "choice":
        return f"用户选择第 {opts.index(val) + 1} 项：{val}"
    if kind == "invalid":
        return (f"用户回的是「{ans}」，但选项只有 {len(opts)} 个，没对上。"
                "请重新判断用户意图：能对上某个选项就按那个走，"
                "实在拿不准就按最合理默认继续，并在结尾说明假设。")
    # 走到这里说明用户没选选项，是自己打字的
    if opts and not allow:
        return (f"用户输入「{ans}」（这题原本只让从选项里选）。"
                "把这段输入当成用户的新要求来理解并执行，结尾说明你怎么处理的。")
    if opts:
        return f"用户自定义回答（没选选项）：{ans}"
    return f"用户回答：{ans}"


def ask_inline(question, options=None, allow_input=True, timeout=None):
    """给内部代码调用（不是给模型的工具）：直接问一句，返回给模型看的那段文本。

    返回 None 表示当前没有交互通道（后台/无人值守），调用方按默认继续。
    """
    from .registry import TOOL_MAP
    fn = TOOL_MAP.get("ask_user")
    if fn is None:
        return None
    return fn(question=question, options=options,
              allow_input=allow_input, timeout=timeout)
