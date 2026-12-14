"""基础 API：健康检查、状态、工具列表。"""
import json
import os
import time
from datetime import datetime

from ..i18n import t as _ti18n

#: 本模块被 server/app.py 在**服务启动时**导入，所以这个时间戳 ≈ 服务进程启动时刻。
#: 用途：判断"代码已经改了、但跑着的还是旧进程"—— 这件事在这个项目里反复咬人：
#: 新写的接口在 404、页面上看不到新逻辑，人会以为代码没生效（实测：jobs/backups 两批接口
#: 写好之后主进程没重启，`/api/*` 一直 404，重启才解开）。
BOOT_TS = time.time()

#: 代码目录最新改动时间的缓存（前端每 8 秒轮询 /status，不能每次都 walk 全包）
_CODE_CACHE = {"ts": 0.0, "mtime": 0.0, "newest": ""}
_CODE_TTL = 5.0


def _code_mtime(force: bool = False):
    """扫描包目录，返回 (最新 mtime, 那个文件)。带 5 秒缓存。

    只扫 `.py`；跳过 `__pycache__` 与备份目录 —— 它们不参与"服务该不该重启"的判断。
    """
    now = time.time()
    if not force and (now - _CODE_CACHE["ts"]) < _CODE_TTL:
        return _CODE_CACHE["mtime"], _CODE_CACHE["newest"]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # .../xlly_harness
    newest, newest_path = 0.0, ""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", ".git", "node_modules")]
        for fn in filenames:
            if not fn.endswith(".py"):
                continue
            p = os.path.join(dirpath, fn)
            try:
                mt = os.path.getmtime(p)
            except OSError:
                continue
            if mt > newest:
                newest, newest_path = mt, p
    _CODE_CACHE.update({"ts": now, "mtime": newest, "newest": newest_path})
    return newest, newest_path


def health():
    """健康检查。

    [2026-10-16 渐进加载] 带上 `tools_loading`：服务**先监听再加载工具**，
    所以 /health 会先真、工具稍后就绪。客户端据此显示"工具加载中"，
    不必靠猜（也解释了"刚启动那一下有点慢"是正常现象，不是卡死）。
    """
    try:
        from ..tools import is_loading as _tloading
        loading = bool(_tloading())
    except Exception as _e:                                     # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "routes_status:health:is_loading")
        loading = False
    # [2026-10-18 新增·静默失效] 配置文件解析失败时必须能被看见。
    # 实测：`[budget]` 段写重复 -> tomllib 报错 -> 整份配置静默回默认
    # （goal_selfdrive=False、轮数上限 20、daily_usd=0），白跑了 265 秒才发现走的是
    # 老链。这里把 config_loader 记下的告警带出来，客户端/界面可据此提示用户。
    _cw = []
    try:
        from .. import config_loader as _cl
        _cw = _cl.load_warnings()
    except Exception as _e2:                                    # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e2, "routes_status:health:config_warnings")
    out = {"ok": True, "ts": datetime.now().isoformat(),
           "tools_loading": loading}
    if _cw:
        out["config_warnings"] = list(_cw)[:5]
        out["config_ok"] = False
    return out


def _ctx_breakdown():
    """上下文占用明细：预算 / 固定开销（system prompt + 工具 schema）/ 模型窗口。

    [2026-10-31 用户反馈「TUI 不显示上下文窗口与进度条，要和 dsh 一样」]
    口径只此一处：占用率、预算、固定开销都来自 `agent/context.py` 的同一组
    函数（`fixed_overhead_chars()` 自带缓存，TUI 每 5 秒轮询也不会反复量）。
    失败一律返回空 dict —— 状态接口是 UI 的命脉，不能被一次测量拖垮。
    """
    out = {}
    try:
        from .. import config as _cfg
        out["window"] = int(getattr(_cfg, "CONTEXT_WINDOW", 0) or 0)
        out["max_tokens"] = int(getattr(_cfg, "MODEL_MAX_TOKENS", 0) or 0)
    except Exception as _e:                                     # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "routes_status:ctx_breakdown:config")
    try:
        from ..agent import context as _ctx
        fixed = _ctx.fixed_overhead_chars() or {}
        out["system"] = int(fixed.get("prompt") or 0)
        out["tools"] = int(fixed.get("tools") or 0)
        out["fixed"] = int(fixed.get("chars") or 0)
        out["budget"] = int(_ctx.budget_chars() or 0)
        out["budget_source"] = _ctx.budget_source()
    except Exception as _e:                                     # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "routes_status:ctx_breakdown:agent_context")
    # [2026-10-31 用户「上下文是一个会话内的计算」] 只统计**当前会话**的历史：
    # 回合进行中且这个回合就是当前会话时从内存拿最新历史；否则从磁盘读
    # 当前会话（切会话后内存里可能还是另一个会话的 history，不能拿来充数）。
    try:
        hist = []
        try:
            from ..agent.loop import current_history as _ch
            from .. import turn_context as _tc
            from ..state import STATE as _ST0
            _same_turn = (str(_tc.get("session") or "")
                          == str(_ST0.get("session") or ""))
            hist = list(_ch() or []) if _same_turn else []
        except Exception:                                       # noqa: BLE001
            hist = []
        if not hist:
            try:
                from ..storage import sessions as _sess
                from ..state import STATE as _ST
                loaded = _sess.load(_ST.get("workspace"),
                                    _ST.get("session"))
                if isinstance(loaded, list):
                    hist = loaded
                elif isinstance(loaded, dict):
                    hist = loaded.get("messages") or loaded.get("history") or []
            except Exception:                                   # noqa: BLE001
                hist = []
        by_role = {"user": 0, "assistant": 0, "tool": 0,
                   "reasoning": 0, "other": 0}
        for m in hist:
            if not isinstance(m, dict):
                continue
            role = str(m.get("role") or "other")
            n = 0
            c = m.get("content")
            if isinstance(c, str):
                n = len(c)
            elif isinstance(c, list):
                for part in c:
                    if isinstance(part, dict):
                        t = part.get("text") or part.get("content") or ""
                        if isinstance(t, str):
                            n += len(t)
            if role in by_role:
                by_role[role] += n
            else:
                by_role["other"] += n
            rc = m.get("reasoning_content")
            if isinstance(rc, str) and rc:
                by_role["reasoning"] += len(rc)
        out["hist_user"] = int(by_role["user"])
        out["hist_assistant"] = int(by_role["assistant"])
        out["hist_tool"] = int(by_role["tool"])
        out["hist_reasoning"] = int(by_role["reasoning"])
        # [2026-10-31 用户「上下文具体占用没同步到进度条」] 「已用」必须是
        # **实测历史字符数**（与 `agent/context.total_chars` 同口径：
        # content + tool_call 参数，不含 reasoning —— reasoning 不进请求）。
        # 明细面板的按角色拆分只统计正文，所以 sub-items 之和会小于这里，
        # 这是有意的：历史合计以本字段为准。
        try:
            from ..agent import context as _ctx_m
            out["history"] = int(_ctx_m.total_chars(hist))
        except Exception:                                   # noqa: BLE001
            out["history"] = int(sum(by_role[k] for k in
                                     ("user", "assistant", "tool", "other")))
    except Exception as _e:                                     # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "routes_status:ctx_breakdown:by_role")
    return out


def status():
    from .. import config, __version__
    from ..state import STATE
    _detail = _ctx_breakdown()    # [2026-10-31 用户「上下文是一个会话内的计算」] 治理层发布的是**某个会话**
    # 的占用；STATE 是进程级的，切会话后旧值还躺在里面。这里先比会话身份，
    # 不属于当前会话就丢掉，按当前会话历史重量（`_ctx_breakdown` 的 history）。
    _cur_ws = str(STATE.get("workspace") or "default")
    _cur_sn = str(STATE.get("session") or "main")
    _mark_ws = str(STATE.get("ctx_workspace") or "")
    _mark_sn = str(STATE.get("ctx_session") or "")
    _same_session = True
    if _mark_sn or _mark_ws:
        _same_session = ((not _mark_sn or _mark_sn == _cur_sn)
                         and (not _mark_ws or _mark_ws == _cur_ws))
    _chars_state = (int(STATE.get("ctx_chars", 0) or 0)
                    if _same_session else 0)
    _measured = int(_detail.get("history") or 0)
    # [2026-10-31 用户「上下文具体占用没同步到进度条」] 治理层没发布过
    # ctx_chars（刚起服务器 / TUI 接续旧会话、本进程还没跑回合）时，用
    # `_ctx_breakdown()` 实测到的历史字符数补上 —— 否则「已用」只剩固定
    # 开销（系统提示词 + 工具 schema），明细面板明明有历史，footer 却只
    # 显示 37K / 1.0M。
    _chars = _chars_state if _chars_state > 0 else _measured
    _ratio = STATE.get("ctx_ratio") if _same_session else None
    _budget = int(STATE.get("ctx_budget", 0) or _detail.get("budget") or 0)
    _fixed = int(_detail.get("fixed") or 0)
    if _budget > 0 and (_ratio is None or _chars_state <= 0):
        # 还没跑过回合、或发布值缺历史（旧逻辑会把 ctx_chars 写成 0）时，
        # 按「实测历史 + 固定开销 / 预算」现算，保证进度条与明细同源。
        _ratio = round(100.0 * (_chars + _fixed) / _budget, 1)
    return {
        "version": __version__,
        "model": config.MODEL,
        "provider": config.PROVIDER,
        "session": STATE.get("session", "default"),
        "workspace": STATE.get("workspace", "default"),
        "cwd": STATE.get("cwd", ""),
        "tokens": STATE.get("tokens", {}),
        "power_save": STATE.get("power_save", False),
        # [2026-10-01] 上下文占用：治理层每步发布到 STATE，这里原样带出去，
        # 供 Web 端顶栏直接显示，省得前端自己估算（口径只此一处）。
        # [2026-10-31] 追加明细（固定开销/预算/窗口），TUI 的「上下文」面板与
        # footer 进度条直接吃这几个数，不再前端各估一套。
        "ctx": {
            "ratio": _ratio,
            "chars": _chars,
            "history": _measured if _measured > 0 else _chars,
            "session": _cur_sn,
            "workspace": _cur_ws,
            "budget": _budget,
            "system": int(_detail.get("system") or 0),
            "tools": int(_detail.get("tools") or 0),
            "fixed": _fixed,
            "window": int(_detail.get("window") or 0),
            "max_tokens": int(_detail.get("max_tokens") or 0),
            "budget_source": _detail.get("budget_source") or "",
            "hist_user": int(_detail.get("hist_user") or 0),
            "hist_assistant": int(_detail.get("hist_assistant") or 0),
            "hist_tool": int(_detail.get("hist_tool") or 0),
            "hist_reasoning": int(_detail.get("hist_reasoning") or 0),
        },
        # ── [2026-10-05 新增] 「服务进程是不是旧的」────────────────────
        # 由来：本仓库同时有多个会话在改代码，改完不重启进程时，**新接口会 404、页面看不到新逻辑**，
        # 而现象与"代码没生效/缓存"极像（实测踩过：jobs/backups 两批接口写好但主进程未加载，
        # `/api/*` 一直 404）。这四个字段让前端能直接把这件事显示出来。
        # 口径：`stale` = 代码目录里最新的 .py 改动时间 > 本进程启动时间（留 2 秒余量，
        # 避免"启动瞬间刚好也在写盘"的抖动）。
        "boot_at": BOOT_TS,
        "uptime_s": int(max(0, time.time() - BOOT_TS)),
        "code_mtime": _code_mtime()[0],
        "code_newest": os.path.relpath(_code_mtime()[1], os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                        if _code_mtime()[1] else "",
        "stale": bool(_code_mtime()[0] > BOOT_TS + 2.0),
        # ── [2026-10-05 新增] 「服务进程用的是哪个数据目录」──────────────
        # 由来：便携版被"只起 agent 本体"的入口启动时，数据根会落到 ~/.xlly_harness，
        # 于是插件页 0 个（真实 data/plugins 里有 3 个）、记忆 0 条（真实 38 条）、
        # 技能/教训/会话历史全读空库 —— 而界面上**没有任何提示**（实测踩过，见 WEB-COVERAGE §34）。
        # 所以把"实际用的数据目录"和"按代码位置推断应有的数据目录"都报出来，让前端能直接告警。
        "data_root": config.ROOT_DIR,
        "plugin_dir": os.path.join(config.ROOT_DIR, "plugins"),
        "data_root_expected": _expected_data_root(),
        "data_root_ok": _data_root_ok(),
        # ── [2026-11-03 UI/项目对齐] 近期新增运行时的只读快照 ─────────────
        # 并发排队 / 工具只读缓存 / 主动闸门配额 / 看门狗状态：界面（TUI footer、
        # WebUI 顶栏）直接吃这里，不再各自估算。任何子系统缺件都不影响本接口。
        "runtime": _runtime_block(),
    }


def _runtime_block():
    """新增运行时的只读快照；全部 try 包裹（缺件/异常只是少一个字段）。"""
    out = {}
    try:
        from . import routes_chat as _rc
        out["turns"] = _rc._turn_stats()
    except Exception:                                        # noqa: BLE001
        pass
    try:
        from ..tools import result_cache as _tc
        out["tool_cache"] = _tc.stats()
    except Exception:                                        # noqa: BLE001
        pass
    try:
        from ..agents import proactive as _pa
        s = _pa.status()
        cfg = s.get("settings") or {}
        out["proactive"] = {"enabled": bool(cfg.get("enabled")),
                            "used_today": int(s.get("used_today") or 0),
                            "remaining": int(s.get("remaining") or 0),
                            "max_per_day": int(cfg.get("max_per_day") or 0)}
    except Exception:                                        # noqa: BLE001
        pass
    try:
        from ..boot import watchdog as _wd
        r = _wd.check()
        out["watchdog"] = {"state": str(r.get("state") or ""),
                           "reason": str(r.get("reason") or "")}
    except Exception:                                        # noqa: BLE001
        pass
    # [2026-11-03 压缩可观测] 本进程压缩次数 / 钉住结论数 / 补回事实数 / 最近节省
    try:
        from ..agent import compact as _cp
        out["compaction"] = _cp.stats()
    except Exception:                                        # noqa: BLE001
        pass
    # [2026-11-03 可靠性可观测] 调用成功/重试/故障转移/失败 + 最近错误
    try:
        from ..llm import client as _lc
        out["llm"] = _lc.llm_stats()
    except Exception:                                        # noqa: BLE001
        pass
    # [2026-11-03 fleet 可解释] 分布式协作是否可用 + 为什么不可用（默认关闭如实说）
    try:
        from ..agents_lang import readiness as _fr
        _fleet = _fr.readiness()
        # [2026-11-03 委派降级] 最近一次编队降级记录（为什么没走远端）
        try:
            from ..arch import fleet as _af
            _fleet["last_degrade"] = _af.last_degrade()
        except Exception:                                    # noqa: BLE001
            pass
        out["fleet"] = _fleet
    except Exception:                                        # noqa: BLE001
        pass
    # [2026-11-03 工具指标] 调用最多/最慢的工具（含失败数与最近错误）+ 在途 + 重复
    try:
        from ..tools import metrics as _tm
        out["tools"] = _tm.stats(top=10)
        try:
            from ..tools import inflight as _if
            out["tools"]["inflight"] = _if.snapshot()
        except Exception:                                    # noqa: BLE001
            pass
        try:
            from ..tools import repeats as _rp
            out["tools"]["repeats"] = _rp.top(5)
        except Exception:                                    # noqa: BLE001
            pass
        try:
            from ..agent import parallel_tools as _pt
            out["tools"]["batch"] = _pt.last_batch()
        except Exception:                                    # noqa: BLE001
            pass
    except Exception:                                        # noqa: BLE001
        pass
    # [2026-11-03 记忆主动召回] 上轮注入了哪几条（数量/相关度；不含全文）
    try:
        from ..memory import autorecall as _ar
        out["memory_recall"] = _ar.stats()
    except Exception:                                        # noqa: BLE001
        pass
    # [2026-11-03 MCP 可观测] 本进程已连接的外部 MCP server/工具数 + 放行清单
    try:
        from ..mcp.tools import mcp_status as _ms
        out["mcp"] = _ms()
    except Exception:                                        # noqa: BLE001
        pass
    # [2026-11-03 预算可观测] 今日/本月/今年花费 + 预算百分比（不联网查余额）
    try:
        from .. import cost as _cost
        out["budget"] = _cost.budget_status()
    except Exception:                                        # noqa: BLE001
        pass
    return out


def _expected_data_root():
    """按代码位置推断"本该用的数据目录"；不是便携布局则返回空串。"""
    try:
        from .. import config
        return config.infer_portable_root() or ""
    except Exception:
        return ""


def _data_root_ok():
    """实际数据目录是否与推断一致（推断不出来时视为一致 —— 不做无根据的告警）。"""
    expected = _expected_data_root()
    if not expected:
        return True
    try:
        from .. import config
        return os.path.normcase(os.path.abspath(config.ROOT_DIR)) == os.path.normcase(os.path.abspath(expected))
    except Exception:
        return True


def balance():
    """账户余额（只读，内部带 5 秒缓存）。

    [2026-10-01 新增] 供 Web 端顶栏显示。上游结构：
    { provider, available, balance, currency, error }
    拿不到时 available=false 并带 error 说明，调用方据此决定显不显示。
    """
    from .. import balance as _bal
    return _bal.query_balance()


def tools_list():
    from ..tools.registry import list_names, TOOLS
    names = list_names()
    schemas = {t["function"]["name"]: t["function"] for t in TOOLS}
    out = []
    for n in names:
        s = schemas.get(n, {})
        out.append({
            "name": n,
            "description": s.get("description", ""),
            "parameters": s.get("parameters", {}),
        })
    return {"tools": out, "count": len(out)}


def tools_call(payload):
    name = payload.get("name", "")
    args = payload.get("args") or {}
    from ..tools.registry import execute, TOOL_MAP
    if name not in TOOL_MAP:
        return {"error": _ti18n("status.err.unknown_tool", name=name)}, 400
    try:
        result = execute(name, args)
        return {"ok": True, "result": str(result)}
    except Exception as e:
        return {"error": str(e)}, 500


def unlock_all():
    from ..tools.registry import TOOL_MAP, CORE_TOOLS, unlock
    names = [n for n in TOOL_MAP.keys() if n not in CORE_TOOLS]
    new = unlock(names)
    return {"ok": True, "unlocked": new, "count": len(new)}


def lock_all_tools():
    from ..tools.registry import lock_all
    lock_all()
    return {"ok": True}


def list_active_tools():
    from ..tools.registry import list_names, list_all_names, _UNLOCKED, CORE_TOOLS
    return {
        "active": list_names(),
        "all": list_all_names(),
        "unlocked": sorted(_UNLOCKED),
        "core": sorted(CORE_TOOLS),
    }


def config_view():
    """当前进程实际生效的配置（脱敏）。

    [2026-10-22 新增] 和 status() 的区别：status 只报 model/provider 这几个，
    这里把 agent/goal/budget 这些影响行为的数值全吐出来，方便回答
    「跑着的到底是 125k 还是 2M」这类问题。

    密钥一律只说有没有配，不回显内容。
    """
    from .. import config
    from ..goal_mode import guard as _g, policy as _p

    def _mask(v):
        s = str(v or "")
        if not s:
            return ""
        return _ti18n("status.note.configured", chars=len(s))

    out = {
        "version": None,
        "agent": {},
        "goal": {},
        "budget": {},
        "budget_issues": [],
        "secrets": {},
    }
    try:
        from .. import __version__
        out["version"] = __version__
    except Exception:                                    # noqa: BLE001
        pass

    for k in ("MODEL", "PROVIDER", "BASE_URL", "MAX_STEPS", "STEP_GUARD",
              "SHELL_TIMEOUT", "COMPACT_THRESHOLD", "KEEP_RECENT",
              "AUTOPILOT_MAX_STEPS", "AUTOPILOT_ATTEMPTS", "PARALLEL_MAX_TASKS"):
        if hasattr(config, k):
            v = getattr(config, k)
            # BASE_URL 可能是内网地址，不算密钥，保留
            out["agent"][k.lower()] = str(v) if isinstance(v, str) else v

    try:
        out["goal"] = _g.limits()
    except Exception:                                    # noqa: BLE001
        pass
    try:
        out["budget"] = _p.limits()
        out["budget_issues"] = _p.validate_budget()
    except Exception:                                    # noqa: BLE001
        pass

    out["secrets"] = {
        "api_key": _mask(getattr(config, "API_KEY", "")),
        "vision_model": getattr(config, "VISION_MODEL", ""),
    }
    return out


# ── 团队任务板只读口（[2026-10-22] 编排底座 §5.4）────────────────────
# 只读：写操作（claim/complete/update）只允许 agent 通过 team_task_* 工具走，
# 界面只负责展示，避免 UI 绕过 CAS 与「必须带证据」两条闸门。
# 注意：/v1/tasks 是**会话待办**（storage/tasks.py），不是团队任务板，勿混用。
#   GET /v1/team/tasks?status=&owner=&ready= -> {"tasks": [...], "count": n}
def team_tasks(status=None, owner=None, ready=None):
    """团队任务板只读视图（状态/负责人/可认领过滤）。"""
    try:
        from ..storage import team_board
    except Exception as e:                               # noqa: BLE001
        return {"tasks": [], "count": 0,
                "error": _ti18n("status.err.team_board_unavailable", err=e)}
    def _flag(v):
        if v is None or v == "":
            return None
        s = str(v).strip().lower()
        return True if s in ("1", "true", "yes", "ready") else (
            False if s in ("0", "false", "no", "blocked") else None)
    try:
        r = team_board.list_tasks(status=status or None,
                                  owner=owner or None, ready=_flag(ready))
        if not isinstance(r, dict) or r.get("error"):
            return {"tasks": [], "count": 0,
                    "error": str((r or {}).get("error") or "读取失败")}
        tasks = r.get("tasks") or []
        # 界面只需要展示字段：完整 description/evidence 可能很长，这里原样带上，
        # 由界面自己截断（后端不做有损裁剪，避免「看到的不等于盘上的」）。
        return {"tasks": tasks, "count": len(tasks)}
    except Exception as e:                               # noqa: BLE001
        return {"tasks": [], "count": 0, "error": str(e)}


# ── 父进程看门狗接管（[2026-10-22] 重启链路）──────────────────────────
# 为什么要这个接口：重启后的后端没有 owner（launcher 显式清掉了旧的
# XLLY_PARENT_PID）。重连的 CLI/TUI 必须能重新把生命周期绑到自己身上，
# 否则关掉客户端会留下孤儿后端；也要能在手动 xlly-server 场景显式关闭。
# 契约（客户端 B 依赖，勿随意改）：
#   POST {"pid": 1234} -> {"ok": true, "watching": 1234}
#   POST {"pid": 0}    -> {"ok": true, "watching": 0}
#   GET                -> {"watching": <pid 或 0>}
#
# [2026-10-22 修·双模块副本] **不要**在这里写 `from .app import ...`：
# `python -m xlly_harness.server.app` 下被执行的是 `__main__`，再 import
# `xlly_harness.server.app` 会得到**第二份模块副本**，模块级
# _WATCH_PARENT_PID 各有一份 —— GET 读不到 env 初始化的目标、POST pid=0
# 关不掉真正的看门狗、POST 非 0 还会多起一个线程。
# 所以真正在跑的 Handler 直接把自己模块里的函数**注入**进来（app.py 的
# 分发处传参）；这里只留一层无状态的协议整形。
def _runtime_app_module():
    """当前进程里真正在跑的服务模块（`-m` 时是 __main__ 那份）。"""
    import sys
    m = sys.modules.get("__main__")
    if (m is not None and hasattr(m, "_watch_parent_pid")
            and hasattr(m, "_rearm_parent_watchdog")):
        return m
    from . import app as _app
    return _app


def parent_watchdog_set(payload, rearm=None):
    """接管父进程看门狗：盯住 pid，pid<=0/缺省表示关闭。

    rearm 由 app.py 的分发处注入当前运行模块的 _rearm_parent_watchdog；
    未注入时（直接调用/旧测试）回退到 __main__-aware 解析，绝不产生副本。
    """
    if rearm is None:
        rearm = _runtime_app_module()._rearm_parent_watchdog
    try:
        pid = int((payload or {}).get("pid") or 0)
    except (TypeError, ValueError):
        pid = 0
    watched = rearm(pid)
    return {"ok": True, "watching": int(watched or 0)}


def parent_watchdog_get(watch=None):
    """当前看门狗盯着的 pid（0 = 没在盯）。

    watch 由 app.py 的分发处注入当前运行模块的 _watch_parent_pid；
    未注入时回退到 __main__-aware 解析。
    """
    if watch is None:
        watch = _runtime_app_module()._watch_parent_pid
    try:
        watched = int(watch() or 0)
    except (TypeError, ValueError):
        watched = 0
    return {"watching": watched}
