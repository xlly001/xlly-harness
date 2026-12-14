"""任务断点持久化：把「正在进行的任务」显式存成可命名、可恢复的存档点。

为什么还要一个断点（与 boot/journal.py 的分工）
----------------------------------------------
journal 是**崩溃保险**：进程被硬杀时残留标记，重启后自动续接。它只有一份、
用户看不见、不能挑，也不带上下文。
断点是**用户可见的存档**：用户自己命名、可以有多个、带完整上下文
（会话 / 工作目录 / 模型 / 预设 / 子任务 / 钉住的结论 / 历史尾巴），
用来「今天先到这儿，明天接着干」。两者互补而不重复：journal 管「意外断掉」，
断点管「主动收工」。

子任务清单不在这里另存一份，而是读 storage/tasks.py 的清单（`tasks.listing()`）——
同一份待办存两处必然对不上（用户改了一边另一边没改），所以这里只做「拍照」，
真相仍然归 tasks.json。

历史为什么不整份存
------------------
整份对话在 sessions/<ws>/<sn>.json 与 history.db 里已经有权威副本，断点再存一份
就是三重冗余；而断点要频繁写（autosave 每 N 步一次），文件越大越慢。
所以只留**最近 MAX_TAIL 条**当「聊到哪了」的引子，每条截断到 MAX_MSG_CHARS，
另记一个 history_ref 指向真正的历史库。U 盘（FAT32）上的写入量因此可控。

数据结构（schema=1，一个任务一个文件：<ROOT_DIR>/tasks/<task_id>.json）
-----------------------------------------------------------------------
{
  "schema": 1,
  "task_id": "t-20261008-215012-3f9a",
  "title": "给导出功能加进度条",
  "status": "running",              # running|paused|done|failed
  "created": "2026-10-08 21:50:12",
  "updated": "2026-10-08 21:55:03",
  "session": "main",                # STATE["session"]
  "workspace": "default",           # STATE["workspace"]
  "cwd": "L:\\proj",                # STATE["cwd"]
  "model": "DeepSeek-V4.1-Flash",   # config.model_label(config.MODEL)
  "preset": "均衡",                  # config.preset_label(current_preset)
  "step": 12,
  "subtasks": [{"id": "t1", "title": "...", "status": "done", "note": ""}],
  "pins": ["结论：先改 schema 再改接口"],
  "history_tail": [{"role": "user", "content": "..."}],   # ≤20 条，每条 ≤2000 字符
  "history_ref": {"db": "<ROOT_DIR>/history.db", "ws": "default",
                  "sn": "main", "count": 137},
  "last_tool": "edit_file",
  "last_content": "…",              # ≤500 字符（与 boot/journal.py 同口径）
  "origin": "manual",               # manual|autosave|interrupt|batch
  "journal_ref": {"turn_id": "...", "step": 3},
  "progress": {"task": "...", "total": 5, "done": 2, "results": [...]}
                                    # 只有批处理（batch/runner.py，origin=batch）会写；
                                    # 它按 save_progress/load_progress 探测本模块
}

与 journal 字段对齐：session / workspace / step / last_tool / last_content /
turn_id 用的都是同一套名字与口径，读的人不用记两套。

落盘
----
原子写：同目录 mkstemp + os.replace（与 storage/tasks.py 同款），UTF-8、不建符号
链接 —— FAT32 上同卷 rename 是原子的，而硬链接根本不支持。
所有对外函数**绝不向调用方抛异常**：断点是尽力而为的存档，写失败不能把 agent
主流程带崩。
"""
import hashlib
import json
import os
import tempfile
from datetime import datetime

from .. import config
from ..quiet import note as _qnote

#: 数据结构版本；字段有破坏性变化时才 +1（load 到更高版本也能读，只是看不懂新字段）
SCHEMA = 1
#: id 前缀。同目录 <ROOT_DIR>/tasks/ 还被 capabilities/tasks/queue.py 用着，
#: 那边是 12 位 hex 文件名，这里统一 t- 开头，两类文件永不互相误读
PREFIX = "t-"
STATUSES = ("running", "paused", "done", "failed")
MAX_TAIL = 20                 # 历史尾巴最多几条
MAX_MSG_CHARS = 2000          # 尾巴里每条最多多少字符
MAX_CONTENT_CHARS = 500       # last_content 上限（与 boot/journal 一致）
MAX_PINS = 50
MAX_PROGRESS_ROWS = 40        # 批处理 progress.results 最多留几条

#: 会话 -> 当前断点 id。autosave 靠它把同一个会话的多次自动落盘写进**同一个文件**，
#: 否则跑一百步就在磁盘上堆一百个断点，用户列表里没法看。
_SESSION_TASK = {}


# ── 路径与工具 ────────────────────────────────
def _root():
    """数据根目录。每次调用现读 config.ROOT_DIR —— 测试里把它指到临时目录即可隔离。"""
    try:
        return config.ROOT_DIR
    except Exception:
        return os.path.join(os.path.expanduser("~"), ".xlly_harness")


def _dir():
    return os.path.join(_root(), "tasks")


def _safe_id(task_id):
    """id -> 文件名用的安全 id；不合法返回空串。

    为什么必须过滤：这个 id 会拼进路径，而它可能来自模型或用户输入。
    `../` 这种必须当场拒掉，否则「删一个断点」就能删到别的地方去。
    """
    s = str(task_id or "").strip()
    if not s or len(s) > 80 or not s[0].isalnum():
        return ""
    for ch in s:
        if not (ch.isalnum() or ch in "._-"):
            return ""
    return s


def path(task_id):
    """断点文件路径；id 不合法时返回空串。"""
    sid = _safe_id(task_id)
    return os.path.join(_dir(), sid + ".json") if sid else ""


def new_task_id():
    """生成一个不会重复的 id：t-YYYYMMDD-HHMMSS-<4 hex>。

    同一秒内连续保存两次也要拿到不同的 id，所以后缀用随机数而不是序号。
    """
    return "%s%s-%s" % (PREFIX, datetime.now().strftime("%Y%m%d-%H%M%S"),
                        os.urandom(2).hex())


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _as_int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return int(default)


def _cfg_int(name, default):
    """读 config 里的整数配置。注意 0 是合法值，不能写成 `x or default`。"""
    try:
        v = getattr(config, name, default)
        return int(default if v is None else v)
    except Exception:
        return int(default)


def _write_json(p, data):
    """原子写 JSON：同目录 mkstemp + flush + **fsync** + os.replace。失败返回 False，不抛。

    [2026-10-13 修·审计发现] 这里原来缺 fsync（只有 tmp + replace）。断点文件正是
    "任务被打断之后还能不能接着跑"的唯一依据，掉电时 rename 可能先于数据落盘，
    留下"文件在那儿、内容是空"—— 续跑时会当成"没有断点"。与 goal_mode/state.py、
    agents/autopilot.save、storage/tasks.py 那三处 P0 同一处置，全仓原子写助手统一口径。
    """
    d = os.path.dirname(p)
    tmp = ""
    try:
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                # 顶部已有 `from ..quiet import note as _qnote`，这里**不要**再 import
                # （函数内局部 import 会让整个函数体把它当局部名，别的分支会
                # UnboundLocalError —— 2026-10-13 踩过两次的坑）。
                _qnote(_e_fsync, "storage/task_checkpoint:_write_json:fsync")
        os.replace(tmp, p)
        return True
    except Exception:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return False


# ── 上下文采集 ────────────────────────────────
def _quarantine(p, exc):
    """内容坏了就**改名留档**（`.corrupt-<时间戳>`）+ 留痕，别让"坏了"看起来像"没有"。

    [2026-10-16 修·失败路径复检] 全项目早就统一了这个处方（`storage/token_stats._load`
    与 `storage/tasks` 都会把坏文件改名留档）—— 因为"坏掉的库看起来只是空的"会让人
    以为"本来就没有数据"。而断点是**续跑的唯一依据**：`load()` 一律返回 None，
    续跑时表现为"没有断点"，文件其实还在那儿，且**没有留档也没有留痕**。
    这里只对**内容类**错误（JSON 解不开、编码不对）留档：权限/瞬时 IO 错误改名反而危险。
    返回 True 表示已改名留档。
    """
    if not isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError, ValueError)):
        _qnote(exc, "storage/task_checkpoint:_quarantine(非内容错误，只留痕)")
        return False
    try:
        os.replace(p, p + ".corrupt-" + datetime.now().strftime("%Y%m%d%H%M%S"))
    except Exception as _e2:                                    # noqa: BLE001
        _qnote(_e2, "storage/task_checkpoint:_quarantine")
        return False
    _qnote(exc, "storage/task_checkpoint:_quarantine")
    return True


def _note_write_failed(tag):
    """原子写**返回 False**（盘满/只读/权限）也要留痕 —— 两种失败形态都得说出口。

    [2026-10-16 修·用例当场抓到我的半修] 我先只给 except 分支补了留痕，
    而 `_write_json` 失败走的是**提前 return**（`if not _write_json(...): return ""`），
    根本没经过 except —— 于是最常见的失败形态（盘满）依然是静默的。
    这与"同一件事不许两套口径"是同一个错，记在这里。
    """
    _qnote(RuntimeError("原子写返回 False（盘满/只读/权限？）"), tag)


def _facts():
    """这次断点是在什么环境下打的：会话 / 工作区 / 目录 / 模型 / 预设。"""
    st = {}
    try:
        from ..state import STATE
        st = STATE or {}
    except Exception:
        st = {}
    cwd = str(st.get("cwd") or "")
    if not cwd:
        try:
            cwd = os.getcwd()
        except Exception:
            cwd = ""
    model, preset = "", ""
    try:
        raw = st.get("model") or config.MODEL
        model = config.model_label(raw)
    except Exception:
        model = str(st.get("model") or "")
    try:
        cfg = getattr(config, "CFG", None)
        key = (cfg or {}).get("current_preset") if isinstance(cfg, dict) else ""
        preset = config.preset_label(key)
    except Exception:
        preset = ""
    return {
        "session": str(st.get("session") or "main"),
        "workspace": str(st.get("workspace") or "default"),
        "cwd": cwd,
        "model": model,
        "preset": preset,
    }


def _journal_ref():
    """带上 journal 的回合号，方便把「崩溃残留」和「主动存档」对上号。"""
    try:
        from ..boot import journal
        d = journal.read()
        if isinstance(d, dict) and d.get("turn_id"):
            return {"turn_id": str(d["turn_id"]),
                    "step": _as_int(d.get("step"), 0)}
    except Exception as _e:
        _qnote(_e, "storage/task_checkpoint.py:214")
    return {}


def _tail(history, limit=None):
    """把历史裁成「尾巴」：最后 N 条，每条 ≤MAX_MSG_CHARS。

    跳过 system（每轮运行时会重建，几十 KB 的系统提示存进存档纯属浪费）、
    跳过 reasoning_content（思考过程又长又没用，恢复时只会撑大文件）；
    工具调用只记名字，让恢复的人知道「上一步在调什么工具」，不记参数与结果。
    """
    out = []
    n = _as_int(limit, MAX_TAIL) or MAX_TAIL
    if not isinstance(history, (list, tuple)):
        return out
    picked = []
    for m in reversed(list(history)):
        if not isinstance(m, dict):
            continue
        if str(m.get("role") or "") == "system":
            continue
        picked.append(m)
        if len(picked) >= n:
            break
    picked.reverse()
    for m in picked:
        if not isinstance(m, dict):
            continue
        c = m.get("content")
        if not isinstance(c, str):
            c = json.dumps(c, ensure_ascii=False) if c is not None else ""
        rec = {"role": str(m.get("role") or ""), "content": c[:MAX_MSG_CHARS]}
        names = []
        for tc in (m.get("tool_calls") or [])[:20]:
            try:
                fn = (tc.get("function") or {}).get("name") if isinstance(tc, dict) else ""
                if fn:
                    names.append(str(fn))
            except Exception:
                continue
        if names:
            rec["tools"] = names
        out.append(rec)
    return out


def _history_ref(history, ws, sn):
    """指向真正的历史库（sessions/<ws>/<sn>.json + history.db），而不是复制它。

    db 路径按约定推出来（history_db._db_path() == sessions 根目录的上一层 ==
    ROOT_DIR），这样不 import 会话层、不碰磁盘就能填好这个引用。
    """
    n = 0
    if isinstance(history, (list, tuple)):
        for m in history:
            if isinstance(m, dict) and m.get("role") != "system":
                n += 1
    return {"db": os.path.join(_root(), "history.db"),
            "ws": ws, "sn": sn, "count": n}


def _subtasks_of(session):
    """子任务清单的真相在 storage/tasks.py，这里只取一份当前快照。"""
    try:
        from . import tasks as store
        return store.listing(session)
    except Exception:
        return []


def _norm_subtasks(items):
    out = []
    if not isinstance(items, (list, tuple)):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        out.append({"id": str(it.get("id") or ""),
                    "title": str(it.get("title") or ""),
                    "status": str(it.get("status") or "pending"),
                    "note": str(it.get("note") or "")})
    return out


def _norm_pins(pins):
    out = []
    if isinstance(pins, str):
        pins = [pins]
    if not isinstance(pins, (list, tuple)):
        return out
    for p in pins:
        if p is None:
            continue
        s = str(p).strip()
        if s:
            out.append(s[:MAX_MSG_CHARS])
    return out[:MAX_PINS]


def _default_title(history):
    """没给标题时，用第一条用户消息起名（截 40 字），比「未命名」有用得多。"""
    if isinstance(history, (list, tuple)):
        for m in history:
            if isinstance(m, dict) and m.get("role") == "user":
                c = m.get("content")
                if isinstance(c, str) and c.strip():
                    return c.strip().splitlines()[0][:40]
    return "未命名任务"


def live_history():
    """取「当前这轮对话的历史」，返回 (history, 来源说明)。

    优先 STATE["_history"]：agent/loop.py 每轮开头把真正的 history 列表挂在那里
    （**同一份 list 对象**，刚追加的消息都在里面）——这是进程内唯一可靠的活句柄。
    没有它（工具在回合之外被调用、或进程刚重启）就退回磁盘上最后一次落盘的历史，
    这时可能少最后几条，所以来源说明要跟着一起返回，由调用方如实告诉用户。
    """
    try:
        from ..state import STATE
        h = (STATE or {}).get("_history")
        if isinstance(h, list) and h:
            return h, "进程内当前历史"
    except Exception as _e:
        _qnote(_e, "storage/task_checkpoint.py:338")
    try:
        from . import sessions as _ss
        h = _ss.load_fast()
        if isinstance(h, list) and h:
            return h, "磁盘上最后落盘的历史（可能少最后几条）"
    except Exception as _e:
        _qnote(_e, "storage/task_checkpoint.py:345")
    return [], "空历史"


# ── 对外 API ─────────────────────────────────
def save(history, *, title="", task_id=None, step=0, last_tool="",
         last_content="", subtasks=None, pins=None, origin="manual"):
    """把当前任务写成一个断点，成功返回 task_id，失败返回空串（绝不抛）。

    - task_id 留空：优先「接管」本会话那份还没升级的 autosave 草稿（升级成正式
      断点并保留 created），否则新建一个 —— 手动存两次就是两个存档点；
      显式给了非法 id 则直接拒绝（返回空串），不会改写别的断点；
    - title 留空：沿用旧标题，再没有就用第一条用户消息自动起名；
    - subtasks=None：从 tasks.json 现读一份快照（不给就用调用方给的）；
    - pins=None：沿用旧断点的结论，避免 autosave 把用户钉的结论冲掉。
    """
    try:
        facts = _facts()
        sid = ""
        if task_id:
            sid = _safe_id(task_id)
            if not sid:
                # 显式给了非法 id：直接拒绝。绝不能悄悄改成本会话的另一个断点，
                # 那等于「写错路径反而覆盖了别的存档」。
                return ""
        if not sid:
            sid = _manual_target(facts["session"])
        old = load(sid) if sid else None
        if not sid:
            sid = new_task_id()
        t = str(title or "").strip()
        rec = {
            "schema": SCHEMA,
            "task_id": sid,
            "title": t or str((old or {}).get("title") or "") or
                     _default_title(history),
            "status": str((old or {}).get("status") or "running"),
            "created": str((old or {}).get("created") or "") or _now(),
            "updated": _now(),
            "session": facts["session"],
            "workspace": facts["workspace"],
            "cwd": facts["cwd"],
            "model": facts["model"],
            "preset": facts["preset"],
            "step": _as_int(step, 0),
            "subtasks": _norm_subtasks(
                subtasks if subtasks is not None else _subtasks_of(facts["session"])),
            "pins": _norm_pins(pins if pins is not None
                               else (old or {}).get("pins")),
            "history_tail": _tail(history),
            "history_ref": _history_ref(history, facts["workspace"],
                                        facts["session"]),
            "last_tool": str(last_tool or (old or {}).get("last_tool") or "")[:200],
            "last_content": str(last_content or "")[:MAX_CONTENT_CHARS],
            "origin": str(origin or "manual"),
            "journal_ref": _journal_ref(),
        }
        p = path(sid)
        if not p or not _write_json(p, rec):
            if p:
                _note_write_failed("storage/task_checkpoint:save:write_failed")
            return ""
        return sid
    except Exception as e:
        # [2026-10-16 修·失败路径复检] 返回 "" 的契约不变（"" = 没存上），
        # 但**必须留痕**：断点是续跑的唯一依据，安静失败 = 用户以为能续跑、其实不能。
        _qnote(e, "storage/task_checkpoint:save")
        return ""


def load(task_id):
    """读一个断点；不存在、坏了、id 不合法都返回 None（不抛）。"""
    p = path(task_id)
    if not p or not os.path.exists(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            return None
        d.setdefault("schema", SCHEMA)
        d.setdefault("task_id", _safe_id(task_id))
        return d
    except Exception as e:
        # [2026-10-16 修] 返回 None 的契约不变（调用方不用改），但"坏了"要留档 + 留痕：
        # 否则续跑时只会看到"没有断点"，而真正原因（文件在那儿、内容是坏的）无人知晓。
        _quarantine(p, e)
        return None


def get(task_id):
    """load 的别名：从会话角度读更顺（get 一个断点）。"""
    return load(task_id)


def listing(limit=50):
    """断点摘要列表，按更新时间倒序（最新在前）。

    只读 tasks/ 下 t-*.json：别人的文件（队列任务的 uuid json）、*.tmp、坏 JSON
    一律跳过 —— 列表页不能因为一个脏文件整页打不开。
    limit<=0 表示不限（prune 要用全量）。
    """
    out = []
    try:
        d = _dir()
        names = os.listdir(d)
    except Exception:
        return out
    for fn in names:
        if not fn.startswith(PREFIX) or not fn.endswith(".json"):
            continue
        p = os.path.join(d, fn)
        try:
            with open(p, "r", encoding="utf-8") as f:
                j = json.load(f)
            if not isinstance(j, dict):
                continue
            try:
                mtime = os.path.getmtime(p)
            except OSError:
                mtime = 0.0
            out.append({
                "task_id": str(j.get("task_id") or fn[:-5]),
                "title": str(j.get("title") or ""),
                "status": str(j.get("status") or "running"),
                "step": _as_int(j.get("step"), 0),
                "updated": str(j.get("updated") or ""),
                "session": str(j.get("session") or ""),
                "origin": str(j.get("origin") or ""),
                "path": p,
                "_mtime": mtime,
            })
        except Exception as e:
            # 列表页照旧跳过它（不能因为一个脏文件整页打不开），但要留痕 + 留档：
            # 断点从列表里"消失"而不留任何痕迹，是排查时最费时间的形态。
            _qnote(e, "storage/task_checkpoint:listing")
            _quarantine(p, e)
            continue
    # updated 只到秒，同一秒内连写多条会并列；用文件 mtime 兜底保证顺序稳定
    out.sort(key=lambda x: (x.get("updated") or "", x.get("_mtime") or 0.0),
             reverse=True)
    n = _as_int(limit, 50)
    if n > 0:
        out = out[:n]
    for x in out:
        x.pop("_mtime", None)
    return out


def delete(task_id):
    """删掉一个断点文件。删到了返回 True，本来就没有/路径不合法返回 False。"""
    p = path(task_id)
    if not p or not os.path.exists(p):
        return False
    try:
        os.unlink(p)
    except Exception as e:
        # 删不掉要留痕（原来是静默 False）：调用方会以为"断点已清理"，而它还在
        _qnote(e, "storage/task_checkpoint:delete")
        return False
    sid = _safe_id(task_id)
    for k, v in list(_SESSION_TASK.items()):
        if v == sid:
            _SESSION_TASK.pop(k, None)
    return True


def prune(keep=None):
    """只保留最新的 keep 个断点，返回删掉的个数。keep<=0 视为不裁剪。

    为什么 keep<=0 不当作「全删」：这个值来自配置（TASK_KEEP），配置读歪了
    就把用户所有存档清空，代价太大；宁可什么都不做。
    """
    k = _cfg_int("TASK_KEEP", 50) if keep is None else _as_int(keep, 0)
    if k <= 0:
        return 0
    removed = 0
    for it in listing(limit=0)[k:]:
        if delete(it.get("task_id")):
            removed += 1
    return removed


def mark_status(task_id, status):
    """改断点状态（running|paused|done|failed）并立即落盘。成功 True。"""
    s = str(status or "").strip().lower()
    if s not in STATUSES:
        return False
    rec = load(task_id)
    if not rec:
        return False
    rec["status"] = s
    rec["updated"] = _now()
    p = path(task_id)
    return bool(p) and _write_json(p, rec)


def finish_current(session, status="done"):
    """把本会话当前在自动续写的断点标成终态，返回被标记的 id（没有则空串）。

    [2026-10-22 修] `mark_status()` 之前**全仓零调用者**，而 `save()` 里
    `"status": str((old or {}).get("status") or "running")` 只会沿用旧值 ——
    于是**正常跑完的回合也永远停在 running**。实测 data/tasks 下 22 条断点里
    19 条是 running，包括 last_tool 已经是 goal_done 的；后果是 `/resume`
    把它们当"断在半路"，重启时可能自动重跑一个早已完成的任务。

    只处理 origin=autosave 的记录：用户手动存的断点（_manual_target）是冻结
    快照，不归自动续写管，不能替他做决定。

    异常一律吞掉 —— 断点写失败绝不能影响回合收尾本身。
    """
    try:
        sid = _SESSION_TASK.get(session) or ""
        if not sid:
            return ""
        rec = load(sid)
        if not rec:
            return ""
        if str(rec.get("origin") or "") != "autosave":
            return ""
        if str(rec.get("status") or "") != "running":
            return ""
        if not mark_status(sid, status):
            return ""
        _SESSION_TASK.pop(session, None)
        return sid
    except Exception as e:                                  # noqa: BLE001
        _qnote(e, "storage/task_checkpoint:finish_current")
        return ""


def _manual_target(session):
    """手动保存时的「接管」判断，返回可以改写的已有 id（没有就返回空串）。

    如果本会话当前只有一份 autosave 草稿（用户还没存过正式断点），就把它升级成
    正式断点（保留 created），而不是再堆一份几乎一样的文件；
    否则一律新建 —— 用户手动存两次就是想留两个存档点，绝不能互相覆盖。
    升级后把它从自动续写目标里摘掉：手动存档是「冻结的快照」，不该被后面的
    每 N 步自动落盘继续改。
    """
    sid = _SESSION_TASK.get(session) or ""
    if not sid:
        return ""
    rec = load(sid)
    if rec and str(rec.get("origin")) == "autosave" \
            and rec.get("status") == "running":
        _SESSION_TASK.pop(session, None)
        return sid
    return ""


def _autosave_target(session):
    """autosave 可以续写的断点 id：本会话最新的、没结束的 autosave 断点。

    模块级映射优先；映射空（进程刚重启）就回磁盘找一份接手 —— 否则重启后
    每 N 步又会新建一个文件，一趟长任务下来磁盘上几十个断点。
    """
    sid = _SESSION_TASK.get(session) or ""
    if sid:
        rec = load(sid)
        if rec and str(rec.get("origin")) == "autosave" \
                and rec.get("status") == "running":
            return sid
        _SESSION_TASK.pop(session, None)
    for it in listing(limit=20):
        if it.get("session") != session or it.get("origin") != "autosave":
            continue
        rec = load(it.get("task_id"))
        if rec and str(rec.get("origin")) == "autosave" \
                and rec.get("status") == "running":
            _SESSION_TASK[session] = str(it.get("task_id"))
            return str(it.get("task_id"))
    return ""


def autosave(history, step, last_tool="", last_content=""):
    """自动落断点：受 TASK_ENABLED / TASK_AUTOSAVE_STEPS 控制，绝不抛异常。

    - TASK_ENABLED=False，或 TASK_AUTOSAVE_STEPS<=0 → 什么都不做，返回 None
      （0 = 只在手动/中断时落，这句话写在 config.py 的注释里，这里照办）；
    - step>0 且不是 N 的整数倍 → 跳过（每 N 步才落一次，不能每步都写盘）；
      step<=0 视为「回合开头/不限步」，按需落一次；
    - 同一会话反复调用复用同一个 task_id：先查模块级映射，映射空（进程刚重启）
      就找本会话最新的 running 断点接手，避免跑一百步堆一百个文件。
    返回 task_id，或 None（没落盘 / 失败）。
    """
    try:
        if not bool(getattr(config, "TASK_ENABLED", True)):
            return None
        n = _cfg_int("TASK_AUTOSAVE_STEPS", 5)
        if n <= 0:
            return None
        st = _as_int(step, 0)
        if st > 0 and st % n:
            return None
        facts = _facts()
        sid = _autosave_target(facts["session"])
        sid = save(history, task_id=sid, step=st, last_tool=last_tool,
                   last_content=last_content, origin="autosave")
        if not sid:
            return None
        _SESSION_TASK[facts["session"]] = sid
        prune()
        return sid
    except Exception as e:
        # [2026-10-16 修·失败路径复检] 自动断点是"进程被杀后还能不能接着跑"的兜底，
        # 失败却静默返回 None → 主循环那边当"这步不用存"，用户直到崩了才知道。
        _qnote(e, "storage/task_checkpoint:autosave")
        return None


def reset():
    """清掉进程内缓存（只清内存，不碰磁盘）。

    测试用它模拟「进程被杀后重启」；调用方切换工作区时也可以调，防止把
    A 会话的自动断点续写到 B 会话头上。
    """
    _SESSION_TASK.clear()


# ── 批处理进度适配（batch/runner.py 的探测契约）─────────────────
# batch/runner.py 按 save_progress/load_progress 探测本模块（见 runner.py:109/
# 143），它只从进度里读一个 prev["done"] 决定「从第几步续跑」。这一对适配函数
# 把它的进度字典收进断点的 "progress" 字段，其余字段照常采集 —— 于是批处理的
# 断点在 /task list 里和交互式断点是同一种东西，用同一个 id 就能看/恢复。
def _progress_id(task_id):
    """把调用方的进度 id 稳定映射成断点 id。

    批处理传过来的可能是脚本路径（含 `:` `\\` `/`），直接拼进文件名既不安全
    （越权写别处）也不统一。所以：
      - 已经是本模块合法 id（t- 开头）的原样沿用；
      - 其余一律换成 t-b<sha1 前 12 位>：同一个路径每次都落到同一个文件，
        不会每步新建一个，也不会跑到 tasks/ 外面去。
    """
    s = str(task_id or "")
    sid = _safe_id(s)
    if sid and sid.startswith(PREFIX) and len(sid) <= 40:
        return sid
    return PREFIX + "b" + hashlib.sha1(s.encode("utf-8")).hexdigest()[:12]


def _norm_progress(payload, keep=MAX_PROGRESS_ROWS):
    """归一化调用方给的进度数据。

    批处理几百步时每步都要写一次盘，不能让 results 无限涨（U 盘上写一次很贵）：
    字符串截断、results 只留最后 keep 条。非 dict 一律当空进度。
    """
    if not isinstance(payload, dict):
        return {}
    out = {}
    for key, val in payload.items():
        k = str(key)
        if isinstance(val, str):
            out[k] = val[:MAX_MSG_CHARS]
        elif isinstance(val, (list, tuple)):
            rows = []
            for item in list(val)[-keep:]:
                if isinstance(item, dict):
                    row = {}
                    for kk, vv in item.items():
                        row[str(kk)] = (vv[:MAX_CONTENT_CHARS]
                                        if isinstance(vv, str) else vv)
                    rows.append(row)
                elif isinstance(item, str):
                    rows.append(item[:MAX_CONTENT_CHARS])
                elif isinstance(item, (int, float, bool)) or item is None:
                    rows.append(item)
            out[k] = rows
        elif isinstance(val, (int, float, bool)) or val is None:
            out[k] = val
    return out


def save_progress(task_id, payload):
    """批处理的进度存档入口。返回断点 id，失败返回空串（绝不抛）。

    第一次叫到时按正常断点开一份（带上 STATE/config 的上下文），之后每次只
    刷新 progress 与 updated —— 所以同一个批处理任务在磁盘上只有一个文件。
    """
    try:
        tid = _progress_id(task_id)
        rec = load(tid)
        if not isinstance(rec, dict):
            new_id = save([], task_id=tid,
                          title=str((payload or {}).get("task") or ""),
                          origin="batch")
            if not new_id:
                return ""
            rec, tid = load(new_id) or {}, new_id
        rec["progress"] = _norm_progress(payload)
        rec["origin"] = "batch"
        rec["updated"] = _now()
        p = path(tid)
        if not p or not _write_json(p, rec):
            if p:
                _note_write_failed("storage/task_checkpoint:save_progress:write_failed")
            return ""
        return tid
    except Exception as e:
        # 同上：批处理进度没落上要留痕（否则重启后从"已完成"回退到"没开始"也没线索）
        _qnote(e, "storage/task_checkpoint:save_progress")
        return ""


def load_progress(task_id):
    """读回批处理进度（调用方只关心 prev["done"]）。

    返回 progress 字典本身，而不是整份断点：调用方按自己的 schema 用它，
    不该看见断点的其他字段。没存过 / 不是批处理断点 / 文件坏了都返回 None。
    """
    try:
        rec = load(_progress_id(task_id))
        pr = rec.get("progress") if isinstance(rec, dict) else None
        return pr if isinstance(pr, dict) else None
    except Exception:
        return None
