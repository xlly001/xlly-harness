"""团队任务板工具：Lead 与所有子 Agent 共享「谁干什么、到哪一步、凭什么算完成」。

契约见 `docs/ai/TEAM.md` §4（工具名固定，UI / Lead 依赖）。存储层是
`storage/team_board.py`（§2），本模块**只做参数收敛 + 人可读渲染**，
不在这里复制任何状态机 / CAS / 依赖计算逻辑。

设计约束（都是实测踩过的坑）
---------------------------
1. **存储层延迟导入**：本模块在 `tools/__init__.py::load_builtin()` 里被自动
   import。如果模块顶部硬 import `storage.team_board`，存储层稍有闪失（还没写完、
   循环 import、打补丁）就会让**整个 tools 包加载失败**，508 个工具一起消失。
   所以这里只在真正执行时才 import，失败降级成一条清晰的错误文本 ——
   与 `@tool` 的约定一致：工具永远返回字符串，**不向 agent 循环抛异常**。
2. **出错不抛**：存储层返回 `{"error": ...}`，个别异常路径也在这里兜住，
   统一渲染成 `[错误] ...` 前缀（`registry.result_ok()` 据此判失败）。
3. **CAS 失败要能重试**：`claim` 的 revision 冲突要明确回报「当前 revision 是几」，
   并按 §4 要求**自动重读一次**，让模型不用猜就能带新值重试。
4. `owner` 缺省取当前会话名（`STATE["session"]`），与 `task_tools.py` 同口径。

工具清单（§4）
--------------
`team_task_create` / `team_task_list` / `team_task_get` /
`team_task_claim` / `team_task_complete` / `team_task_update`
"""
from .registry import tool
from ..state import STATE


# ── 存储层延迟接入 ────────────────────────────────────────────────

def _board():
    """取存储模块。失败返回 (None, 错误文本)。

    刻意不用模块级 `import`（原因见文件头第 1 条）。这里把三类失败分开说，
    因为修复动作完全不同：模块缺失 / 模块加载时炸 / 本模块被单独拷走跑。
    """
    try:
        from ..storage import team_board as board
        return board, ""
    except ImportError as e:
        return None, ("任务板存储层 storage/team_board.py 不可用（%s: %s）。"
                      "检查该文件是否存在、是否与 docs/ai/TEAM.md §2 同契约。"
                      % (type(e).__name__, e))
    except Exception as e:                                       # noqa: BLE001
        return None, ("任务板存储层 storage/team_board.py 加载异常（%s: %s）。"
                      % (type(e).__name__, e))


def _call(fn_name, **kw):
    """调存储层函数。返回 (结果 dict, 错误文本)。永不抛。"""
    board, err = _board()
    if board is None:
        return None, err
    fn = getattr(board, fn_name, None)
    if not callable(fn):
        return None, ("任务板存储层缺少 %s()：storage/team_board.py 与 "
                      "docs/ai/TEAM.md §2 契约不一致。" % fn_name)
    try:
        res = fn(**kw)
    except Exception as e:                                       # noqa: BLE001
        return None, "任务板 %s() 执行异常（%s: %s）" % (
            fn_name, type(e).__name__, e)
    if not isinstance(res, dict):
        return None, "任务板 %s() 返回了非 dict：%r" % (fn_name, res)
    return res, ""


def _err(res, fallback="操作失败"):
    """从存储层结果里取错误文本（没有就回 fallback）。"""
    if isinstance(res, dict) and res.get("error"):
        return str(res["error"])
    return fallback


def _owner(who=""):
    """认领 / 完成的执行者名：显式传入优先，否则用当前会话名。"""
    w = str(who or "").strip()
    if w:
        return w
    try:
        return str(STATE.get("session") or "main")
    except Exception:                                            # noqa: BLE001
        return "main"


def _owner_for(task_id, who=""):
    """解析「这次操作是谁」：显式 owner > 任务当前 owner > 当前会话名。

    为什么不是只用会话名：认领时常显式写成员名（`owner="restart-core"`），
    完成时若缺省回会话名（`main`），存储层判 owner 不匹配直接拒 ——
    实测「刚认领、立刻完成」会失败。完成/改/重认领都该沿用**板子上已有的
    owner**，只有板子上没有（未认领）时才回落到会话名。
    """
    w = str(who or "").strip()
    if w:
        return w
    try:
        cur = (_call("get", task_id=task_id)[0] or {}).get("task") or {}
        existing = str(cur.get("owner") or "").strip()
        if existing:
            return existing
    except Exception:                                            # noqa: BLE001
        pass
    return _owner()


def _as_list(v):
    """把 JSON 参数收敛成字符串列表：接受 list，也接受逗号/换行分隔的字符串，
    还接受**JSON 数组字符串**（模型常把 `["a","b"]` 塞进 string 参数）。

    不收敛的话，存储层会把整串 `'["a","b"]'` 当成一个 id / 一个路径前缀。
    """
    if v is None:
        return []
    if isinstance(v, str):
        raw = v.strip()
        if raw.startswith("["):
            try:
                import json
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    raw = [str(x) for x in parsed]
            except Exception:                                    # noqa: BLE001
                raw = v.replace("，", ",").replace("\n", ",").split(",")
        else:
            raw = v.replace("，", ",").replace("\n", ",").split(",")
    elif isinstance(v, (list, tuple, set)):
        raw = [str(x) for x in v]
    else:
        raw = [str(v)]
    out = []
    for x in raw:
        s = str(x or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _rev(v):
    """expected_revision 收敛成 int；不合法返回 None（交给存储层拒绝）。"""
    if v is None or str(v).strip() == "":
        return None
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


# ── 渲染 ──────────────────────────────────────────────────────────

_MARK = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}


def _mark(t):
    return _MARK.get(str(t.get("status") or ""), "[?]")


def _ready_tag(t):
    return "ready" if t.get("ready") else "blocked"


def _line(t):
    """§4 规定的一行格式：`[>] task-1 (restart-core, r2) subject ...` + ready 标记。"""
    owner = t.get("owner") or "-"
    return "%s %s (%s, r%s) %s [%s]" % (
        _mark(t), t.get("id", ""), owner, t.get("revision", 0),
        t.get("subject", ""), _ready_tag(t))


def _detail(t):
    """team_task_get 的完整字段（含 revision / blocked_by / 证据）。"""
    lines = [
        "任务 %s  %s" % (t.get("id", ""), t.get("subject", "")),
        "  状态：%s    负责人：%s    创建者：%s" % (
            t.get("status", ""), t.get("owner") or "（未认领）",
            t.get("created_by") or "-"),
        "  revision：%s（认领/完成/修改要带 expected_revision=%s）" % (
            t.get("revision", 0), t.get("revision", 0)),
        "  依赖：%s    可开工：%s" % (
            ", ".join(t.get("blocked_by") or []) or "无",
            "是" if t.get("ready") else "否"),
        "  写作用域：%s" % (", ".join(t.get("write_scopes") or []) or "未声明"),
        "  创建：%s    更新：%s" % (t.get("created_ts") or "-",
                                 t.get("updated_ts") or "-"),
    ]
    if t.get("description"):
        lines.append("  描述：")
        for ln in str(t["description"]).splitlines() or [""]:
            lines.append("    " + ln)
    lines.append("  证据：%s" % (t.get("evidence") or "（尚无）"))
    if t.get("result"):
        lines.append("  结论：%s" % t.get("result"))
    return "\n".join(lines)


def _ok_new(t, action="已建"):
    return "%s %s（%s，r%s）%s" % (
        action, t.get("id", ""), _ready_tag(t), t.get("revision", 0),
        ("：" + t.get("subject", "")) if t.get("subject") else "")


def _advice(res):
    """CAS 失败时整理出「当前 revision」并给出可直接照做的下一步。"""
    cur = (res or {}).get("task") or {}
    if not cur.get("id"):
        return ""
    tips = ["当前值：%s (owner=%s, status=%s)" % (
        cur.get("id"), cur.get("owner") or "-", cur.get("status")),
        "重试时带 expected_revision=%s（已自动重读一次，下面是该任务现在的完整字段）" 
        % cur.get("revision")]
    return "\n".join(tips)


# ── 工具 ──────────────────────────────────────────────────────────

@tool("team_task_create",
      "在团队任务板上新建任务（全团队共享，带 owner/依赖/写作用域/证据闸门）。"
      "blocked_by 填依赖的任务 id（可逗号分隔）；写作用域 write_scopes 是相对数据根的路径前缀。",
      {"subject": {"type": "string", "description": "任务标题（非空）"},
       "description": {"type": "string", "description": "完整要求 + 验收标准"},
       "blocked_by": {"type": "string",
                      "description": "依赖的任务 id，逗号分隔，如 task-1,task-2"},
       "write_scopes": {"type": "string",
                        "description": "写作用域路径前缀，逗号分隔"}},
      ["subject"])
def _team_task_create(subject, description="", blocked_by="", write_scopes=""):
    if not str(subject or "").strip():
        return "[错误] subject 不能为空"
    res, err = _call("create", subject=str(subject).strip(),
                     description=str(description or ""),
                     created_by=_owner(), blocked_by=_as_list(blocked_by),
                     write_scopes=_as_list(write_scopes))
    if res is None:
        return "[错误] " + err
    t = res.get("task") or {}
    if not t.get("id"):
        return "[错误] 建任务失败：%s" % _err(res)
    return _ok_new(t)


@tool("team_task_list",
      "列出团队任务板。status 可选 pending/in_progress/completed；owner 填成员名"
      "（填空串取未认领）；ready=true 只看依赖已满足的。",
      {"status": {"type": "string"},
       "owner": {"type": "string"},
       "ready": {"type": "boolean"}},
      [])
def _team_task_list(status="", owner=None, ready=None):
    st = str(status or "").strip() or None
    ow = None if owner is None else str(owner)
    rd = None if ready is None else bool(ready)
    res, err = _call("list_tasks", status=st, owner=ow, ready=rd)
    if res is None:
        return "[错误] " + err
    items = res.get("tasks") or []
    if res.get("error") and not items:
        return "[错误] " + _err(res)
    if not items:
        cond = []
        if st:
            cond.append("status=%s" % st)
        if ow is not None:
            cond.append("owner=%s" % (ow or "（未认领）"))
        if rd is not None:
            cond.append("ready=%s" % rd)
        return "任务板为空（共 0 项）" if not cond else \
            "没有符合条件的任务（%s）" % "，".join(cond)
    lines = ["团队任务板（共 %d 项）" % len(items)]
    for t in items:
        lines.append("  " + _line(t))
    lines.append("查看完整字段：team_task_get task_id=<id>；"
                 "开工前先 team_task_claim 并带 expected_revision。")
    return "\n".join(lines)


@tool("team_task_get",
      "读取一个团队任务的完整字段（revision、依赖、写作用域、证据、结论）。",
      {"task_id": {"type": "string"}}, ["task_id"])
def _team_task_get(task_id):
    tid = str(task_id or "").strip()
    if not tid:
        return "[错误] task_id 不能为空"
    res, err = _call("get", task_id=tid)
    if res is None:
        return "[错误] " + err
    t = res.get("task") or {}
    if not t.get("id"):
        return "[错误] %s" % _err(res, "任务不存在：%s" % tid)
    return _detail(t)


@tool("team_task_claim",
      "认领团队任务（pending -> in_progress）。必须带 expected_revision；"
      "revision 冲突会回报当前 revision 并自动重读一次。owner 缺省=当前会话。",
      {"task_id": {"type": "string"},
       "owner": {"type": "string", "description": "成员名，缺省用当前会话名"},
       "expected_revision": {"type": "integer",
                             "description": "team_task_get 拿到的 revision"}},
      ["task_id"])

def _team_task_claim(task_id, owner="", expected_revision=None):
    tid = str(task_id or "").strip()
    if not tid:
        return "[错误] task_id 不能为空"
    res, err = _call("claim", task_id=tid, owner=_owner(owner),
                     expected_revision=_rev(expected_revision))
    if res is None:
        return "[错误] " + err
    t = res.get("task") or {}
    if res.get("error"):
        # 契约：CAS 失败附当前值。按要求「明确提示当前 revision」并自动重读一次。
        if t.get("id"):
            fresh = _call("get", task_id=tid)[0] or {}
            cur = fresh.get("task") or t
            return "[错误] 认领 %s 失败：%s\n%s\n%s" % (
                tid, _err(res), _advice({"task": cur}), _detail(cur))
        return "[错误] 认领 %s 失败：%s" % (tid, _err(res))
    if not t.get("id"):
        return "[错误] 认领 %s 返回空任务" % tid
    return "已认领 %s（owner=%s，r%s，%s）%s" % (
        t.get("id"), t.get("owner"), t.get("revision", 0), _ready_tag(t),
        ("：" + t.get("subject", "")) if t.get("subject") else "")


@tool("team_task_complete",
      "完成团队任务（in_progress -> completed）。evidence 必填且要有命令+输出摘要，"
      "空证据会被拒绝。必须带 expected_revision（通常取 claim 返回的新 revision）。",
      {"task_id": {"type": "string"},
       "expected_revision": {"type": "integer"},
       "evidence": {"type": "string",
                    "description": "完成证据：命令 + 输出摘要（不能空）"},
       "result": {"type": "string", "description": "结论摘要"},
       "owner": {"type": "string", "description": "缺省用当前会话名"}},
      ["task_id", "evidence"])
def _team_task_complete(task_id, expected_revision=None, evidence="",
                        result="", owner=""):
    tid = str(task_id or "").strip()
    if not tid:
        return "[错误] task_id 不能为空"
    ev = str(evidence or "").strip()
    if not ev:
        return ("[错误] 完成 %s 被拒绝：必须带 evidence（命令 + 输出摘要）。"
                "没有证据的完成不算完成。" % tid)
    res, err = _call("complete", task_id=tid, owner=_owner_for(tid, owner),
                     expected_revision=_rev(expected_revision),
                     evidence=ev, result=str(result or ""))
    if res is None:
        return "[错误] " + err
    t = res.get("task") or {}
    if res.get("error"):
        if t.get("id"):
            fresh = _call("get", task_id=tid)[0] or {}
            cur = fresh.get("task") or t
            return "[错误] 完成 %s 失败：%s\n%s\n%s" % (
                tid, _err(res), _advice({"task": cur}), _detail(cur))
        return "[错误] 完成 %s 失败：%s" % (tid, _err(res))
    return "已完成 %s（r%s）%s" % (
        t.get("id"), t.get("revision", 0),
        ("：" + t.get("subject", "")) if t.get("subject") else "")


@tool("team_task_update",
      "修改团队任务的 subject/description/blocked_by/write_scopes（成功 revision +1）。"
      "必须带 expected_revision。",
      {"task_id": {"type": "string"},
       "expected_revision": {"type": "integer"},
       "subject": {"type": "string"},
       "description": {"type": "string"},
       "blocked_by": {"type": "string", "description": "依赖 id，逗号分隔"},
       "write_scopes": {"type": "string", "description": "写作用域，逗号分隔"}},
      ["task_id"])
def _team_task_update(task_id, expected_revision=None, subject=None,
                      description=None, blocked_by=None, write_scopes=None):
    tid = str(task_id or "").strip()
    if not tid:
        return "[错误] task_id 不能为空"
    fields = {}
    if subject is not None:
        fields["subject"] = str(subject)
    if description is not None:
        fields["description"] = str(description)
    if blocked_by is not None:
        fields["blocked_by"] = _as_list(blocked_by)
    if write_scopes is not None:
        fields["write_scopes"] = _as_list(write_scopes)
    if not fields:
        return ("[错误] 没有要更新的字段（可选：subject/description/"
                "blocked_by/write_scopes）")
    res, err = _call("update", task_id=tid, expected_revision=_rev(expected_revision),
                     **fields)
    if res is None:
        return "[错误] " + err
    t = res.get("task") or {}
    if res.get("error"):
        if t.get("id"):
            fresh = _call("get", task_id=tid)[0] or {}
            cur = fresh.get("task") or t
            return "[错误] 修改 %s 失败：%s\n%s\n%s" % (
                tid, _err(res), _advice({"task": cur}), _detail(cur))
        return "[错误] 修改 %s 失败：%s" % (tid, _err(res))
    return "已更新 %s（r%s，%s）%s" % (
        t.get("id"), t.get("revision", 0), _ready_tag(t),
        ("：" + t.get("subject", "")) if t.get("subject") else "")
