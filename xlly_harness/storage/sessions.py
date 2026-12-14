"""两级会话：工作区/会话。历史存 ~/.xlly_harness/sessions/<ws>/<sn>.json"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import os
import re
import threading
import json
import shutil
from .. import config
from ..state import STATE


def _root():
    return config.SESSION_DIR


def _safe(name, default="main"):
    s = "".join(c for c in str(name) if c.isalnum() or c in "-_")
    return s or default


def _ws_dir(ws):
    return os.path.join(_root(), _safe(ws, "default"))


def _path(ws, sn):
    return os.path.join(_ws_dir(ws), f"{_safe(sn, 'main')}.json")


def _current_path(ws):
    return os.path.join(_ws_dir(ws), "_current")


# ── 会话标题（自动命名，不改会话文件名）────────────────────
# 名字是稳定的文件标识；title 是给界面看的可读标题。放在 workspace 的
# `_titles.json` 里，旧会话首次读列表时按“第一次用户消息”惰性补齐。
_TITLE_LOCK = threading.Lock()


def _titles_path(ws):
    return os.path.join(_ws_dir(ws), "_titles.json")


def _load_titles(ws):
    p = _titles_path(ws)
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception as e:
        from ..quiet import note as _qnote
        _qnote(e, "storage/sessions.py:_load_titles")
        return {}


def _save_titles(ws, titles):
    from ..utils.io import save_json
    _ensure_ws(ws)
    ok, why = save_json(_titles_path(ws), titles, backup=False)
    return bool(ok)


def _clean_piece(text):
    s = " ".join(str(text or "").split())
    s = re.sub(r"^[/!@]+", "", s).strip()
    s = s.strip("`*_#>- \t\r\n")
    return s


def title_from_text(text, limit=28):
    """从第一条用户消息提取短标题（不调用模型；模型不可用时也稳定）。"""
    if isinstance(text, list):
        parts = []
        for b in text:
            if isinstance(b, dict):
                parts.append(str(b.get("text") or ""))
        text = " ".join(parts)
    s = _clean_piece(text)
    if not s:
        return "新对话"
    # 取第一句；太短则拼下一句，避免标题只有一个“好”。
    pieces = re.split(r"(?<=[。！？.!?])\s*|\n+", s)
    out = ""
    for p in pieces:
        p = _clean_piece(p)
        if not p:
            continue
        if not out:
            out = p
        elif len(out) < 8:
            out += " " + p
        if len(out) >= 8:
            break
    out = out.strip("，,。.;；:：\"'“”‘’()（）[]【】")
    if len(out) > limit:
        out = out[:limit].rstrip() + "…"
    return out or "新对话"


def get_session_title(ws=None, sn=None):
    ws = ws or STATE.get("workspace", "default")
    sn = sn or STATE.get("session", "main")
    with _TITLE_LOCK:
        titles = _load_titles(ws)
        hit = str(titles.get(sn) or "").strip()
        if hit:
            return hit
    h = load(workspace=ws, session=sn) or []
    first = ""
    for m in h:
        if isinstance(m, dict) and m.get("role") == "user":
            first = m.get("content") or m.get("text") or ""
            break
    title = title_from_text(first)
    # 空会话不落“新对话”，等第一条消息后再命名；但界面仍要有可读占位。
    if first:
        set_session_title(ws, sn, title, only_if_empty=True)
    return title


def set_session_title(ws, sn, title, only_if_empty=False):
    ws = ws or STATE.get("workspace", "default")
    sn = sn or STATE.get("session", "main")
    title = title_from_text(title) if title is not None else "新对话"
    with _TITLE_LOCK:
        titles = _load_titles(ws)
        old = str(titles.get(sn) or "").strip()
        if only_if_empty and old:
            return old
        titles[sn] = title
        _save_titles(ws, titles)
    return title


def _drop_title(ws, sn):
    with _TITLE_LOCK:
        titles = _load_titles(ws)
        if sn in titles:
            titles.pop(sn, None)
            _save_titles(ws, titles)


def _rename_title(ws, old, new):
    with _TITLE_LOCK:
        titles = _load_titles(ws)
        if old in titles:
            titles[new] = titles.pop(old)
            _save_titles(ws, titles)


def _list_session_titles(ws=None):
    ws = ws or STATE.get("workspace", "default")
    return {sn: get_session_title(ws, sn) for sn in list_sessions(ws)}


def _ensure_ws(ws):
    d = _ws_dir(ws)
    os.makedirs(d, exist_ok=True)
    return d


# ── 迁移旧数据 ────────────────────────────────
def migrate_old():
    """旧版 sessions/<name>.json 迁到 sessions/default/<name>.json"""
    root = _root()
    if not os.path.isdir(root):
        return
    default_dir = os.path.join(root, "default")
    # 找 root 下的 .json 文件（不递归）
    moved = 0
    for f in os.listdir(root):
        p = os.path.join(root, f)
        if not os.path.isfile(p) or not f.endswith(".json"):
            continue
        os.makedirs(default_dir, exist_ok=True)
        dst = os.path.join(default_dir, f)
        if os.path.exists(dst):
            continue
        try:
            shutil.move(p, dst)
            moved += 1
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "storage/sessions:56")
    # 迁移 current_session
    old_cur = config.CURRENT_FILE
    if os.path.exists(old_cur):
        try:
            with open(old_cur, encoding="utf-8") as f:
                old_name = f.read().strip()
            if old_name:
                os.makedirs(default_dir, exist_ok=True)
                with open(os.path.join(default_dir, "_current"), "w", encoding="utf-8") as f:
                    f.write(old_name)
            os.remove(old_cur)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "storage/sessions:69")
    return moved


# ── 工作区 ────────────────────────────────────
def list_workspaces():
    root = _root()
    os.makedirs(root, exist_ok=True)
    out = []
    for name in sorted(os.listdir(root)):
        if os.path.isdir(os.path.join(root, name)):
            out.append(name)
    if "default" not in out:
        _ensure_ws("default")
        out.insert(0, "default")
    return out


def delete_workspace(ws):
    if ws == "default":
        return False
    d = _ws_dir(ws)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
        return True
    return False


# ── 会话 ──────────────────────────────────────
def _is_session_file(f):
    """`*.json` 且**不是内部簿记文件**才算会话。

    [2026-10-16 修·实跑卡死] 原来只判 `endswith(".json")` —— 于是同目录下的
    内部文件 `_last_state.json`（`restore_last_state` 用）与 `_session_index.json`
    也被列成了**会话**。后果很凶：一旦别处拷进来一个 `_last_state.json`，
    它就成了一个"会话"，而客户端/服务端会把**回合绑到它上面**
    （实测 `running_turn.json` 里 `session="_last_state"`）→ 加载它当历史时
    拿到的是状态字典、不是消息列表 → **提问后 agent 毫无反应、连轨迹都不写**。
    本仓库的约定很清楚：**以 `_`（或 `.`）开头 = 内部文件，不是用户会话**。
    """
    return f.endswith(".json") and not f.startswith(("_", "."))


def list_sessions(ws=None):
    ws = ws or STATE.get("workspace", "default")
    d = _ensure_ws(ws)
    return [f[:-5] for f in sorted(os.listdir(d))
            if _is_session_file(f)]


#: 消息条数缓存：路径 -> ((mtime, size), 条数)。见 count_messages 的注释。
_MSG_COUNT_CACHE = {}
_MSG_COUNT_LOCK = threading.Lock()


def history_stats(workspace=None, session=None):
    """数"非 system 消息条数"与 assistant 的 token 合计，供会话/工作区列表使用。

    [2026-10-05 性能修复（第二步）] 第一步把"会话列表"的计数改成缓存；工作区列表
    (`routes_workspaces.list_all`) 里还留着同样的整份读历史 —— 每个工作区都要读它
    **当前会话**的全部消息来统计条数与 token。这里用同一个 (mtime, size) 缓存一并解决，
    返回 {"msgs": n, "tokens": t}。
    """
    ws = workspace or STATE.get("workspace", "default")
    sn = session or STATE.get("session", "main")
    fp = _path(ws, sn)
    try:
        st = os.stat(fp)
        key = (st.st_mtime, st.st_size)
    except OSError:
        with _MSG_COUNT_LOCK:
            _MSG_COUNT_CACHE.pop(fp, None)
        return {"msgs": 0, "tokens": 0}
    with _MSG_COUNT_LOCK:
        hit = _MSG_COUNT_CACHE.get(fp)
    if hit and hit[0] == key:
        return dict(hit[1])
    h = load(workspace=ws, session=sn) or []
    msgs = 0
    tokens = 0
    for m in h:
        if not isinstance(m, dict) or m.get("role") == "system":
            continue
        msgs += 1
        if m.get("role") == "assistant":
            u = m.get("_usage") or {}
            try:
                tokens += int(u.get("total", 0) or 0)
            except Exception as _e:
                _qnote(_e, "storage/sessions.py:147")
    val = {"msgs": msgs, "tokens": tokens}
    with _MSG_COUNT_LOCK:
        _MSG_COUNT_CACHE[fp] = (key, val)
    return dict(val)


def count_messages(workspace=None, session=None):
    """只数"非 system 消息"的条数，供会话列表使用。

    [2026-10-05 性能修复] 会话列表页原来对**每个会话**都调用 load() 把整份历史读进来，
    只为数一个数字 —— 实测真实数据下该接口 P50 180ms（响应体才 1.1KB），而控制台侧栏
    会频繁刷新。这里按 (mtime, size) 失效做进程内缓存：文件没变就直接返回。

    为什么 (mtime, size) 够用：`save()` 是唯一写入路径，它先写 JSON 再写 SQLite，
    每次写入 JSON 的 mtime（以及长度）都会变，所以不会读到过期计数。
    与 `list_sessions_meta` 用的是同一套"文件时间戳"思路。
    """
    ws = workspace or STATE.get("workspace", "default")
    sn = session or STATE.get("session", "main")
    fp = _path(ws, sn)
    try:
        st = os.stat(fp)
        key = (st.st_mtime, st.st_size)
    except OSError:
        with _MSG_COUNT_LOCK:
            _MSG_COUNT_CACHE.pop(fp, None)
        return 0
    return history_stats(ws, sn)["msgs"]


#: 会话"最近一句用户话"缓存：路径 -> ((mtime, size), 文本)。
_PREVIEW_CACHE = {}
_PREVIEW_LOCK = threading.Lock()


def _msg_text(m):
    """从一条消息里取可读文本（兼容 content 字符串/分段列表）。"""
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        parts = []
        for p in c:
            if isinstance(p, str):
                parts.append(p)
            elif isinstance(p, dict) and p.get("type") in ("text", "input_text"):
                parts.append(str(p.get("text") or ""))
        return " ".join(parts)
    return str(c or "")


def session_preview(workspace=None, session=None, limit=90):
    """[2026-11-03 会话搜索] 会话里**最近一条用户消息**的短预览。

    会话列表原来只能按标题/名字搜 —— 标题是自动取的（往往就是第一句），
    用户记得的是"那个说 sqlite 迁移的会话"却搜不到。这里给列表补一个可搜的
    内容预览；按 (mtime, size) 缓存，历史没变就不重复读盘（与 count_messages
    同一套失效思路）。
    """
    ws = workspace or STATE.get("workspace", "default")
    sn = session or STATE.get("session", "main")
    fp = _path(ws, sn)
    try:
        st = os.stat(fp)
        key = (st.st_mtime, st.st_size)
    except OSError:
        with _PREVIEW_LOCK:
            _PREVIEW_CACHE.pop(fp, None)
        return ""
    with _PREVIEW_LOCK:
        hit = _PREVIEW_CACHE.get(fp)
    if hit and hit[0] == key:
        return hit[1]
    text = ""
    try:
        h = load(workspace=ws, session=sn) or []
        for m in reversed(h):
            if not isinstance(m, dict) or m.get("role") != "user":
                continue
            t = _msg_text(m)
            t = " ".join(str(t or "").split())
            if t:
                text = t[:max(10, int(limit or 90))]
                break
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "storage/sessions:preview")
        text = ""
    with _PREVIEW_LOCK:
        _PREVIEW_CACHE[fp] = (key, text)
    return text


def list_sessions_meta(ws=None):
    """会话列表 + 最后更新时间与大小（给侧栏显示「5 分钟前」用）。

    [2026-10-04 新增] 原来只有 list_sessions() 给一串名字，前端无从知道某个
    会话是"刚刚"还是"14 天前" —— 而"上次干到哪"恰恰是会话列表里最有用的信息
    （DSH 的侧栏会话行就带相对时间）。这里用会话文件的 mtime 当更新时间：
    不新增元数据字段、不需要迁移，已有会话立刻就有时间。
    """
    ws = ws or STATE.get("workspace", "default")
    d = _ensure_ws(ws)
    out = []
    for f in sorted(os.listdir(d)):
        if not _is_session_file(f):
            continue
        p = os.path.join(d, f)
        try:
            st = os.stat(p)
            out.append({"name": f[:-5], "updated": st.st_mtime, "size": st.st_size,
                        "title": get_session_title(ws, f[:-5])})
        except OSError:
            out.append({"name": f[:-5], "updated": 0, "size": 0,
                        "title": get_session_title(ws, f[:-5])})
    return out


def get_current_session(ws=None):
    ws = ws or STATE.get("workspace", "default")
    try:
        with open(_current_path(ws), encoding="utf-8") as f:
            s = f.read().strip()
            return s or "main"
    except Exception:
        return "main"


def set_current_session(ws, sn):
    _ensure_ws(ws)
    # [2026-10-14 修·审计发现] 直写无 fsync：掉电丢指针 -> 重启挂错会话。
    from ..utils.io import save_text
    _ok, _why = save_text(_current_path(ws), sn)
    if not _ok:
        from ..quiet import note as _qnote
        _qnote(RuntimeError("当前会话指针落盘失败：%s" % _why),
               "storage/sessions:set_current")
    # [2026-10-01 C方案·统一会话真相] 这里是「当前会话」唯一的落盘点，
    # 顺手把运行时 STATE 一起对齐。此前各调用方各自写 STATE["session"]，
    # 漏一处就变成「文件说 A、内存说 B」：前端读文件、回合读内存，
    # 刷新后界面切到老会话 —— 表现为串会话。收口到这一处，不再靠自觉。
    if ws == STATE.get("workspace", "default"):
        STATE["session"] = sn
        # [2026-10-31 用户「上下文是一个会话内的计算」] 上下文占用是**按会话**
        # 算的：切走以后上一会话发布的 ctx_* 立刻作废，否则 footer 进度条会
        # 带着旧会话的数字（服务端 `_ctx_breakdown()` 会按当前会话历史重量）。
        for _k in ("ctx_chars", "ctx_ratio", "ctx_budget",
                   "ctx_session", "ctx_workspace"):
            STATE.pop(_k, None)
    # [2026-09-28 fix] 记录最后活跃的 工作区+会话，供后端重启后自动挂载。
    # 单靠 _current 只能存会话名（每个工作区一份），重启后无法得知
    # "上次用的是哪个工作区"，会回退到 default 导致挂载错会话。
    save_last_state(ws, sn)


def create_session(ws, sn):
    _ensure_ws(ws)
    save([], workspace=ws, session=sn)
    set_current_session(ws, sn)
    return True


# ── 会话分叉 / 血统（2026-11-03）──────────────────────
def _lineage_path(ws):
    return os.path.join(_ws_dir(ws), "_lineage.json")


def _load_lineage(ws):
    p = _lineage_path(ws)
    if not os.path.exists(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception as _e:                                  # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "storage/sessions:_load_lineage")
        return {}


def _save_lineage(ws, data):
    _ensure_ws(ws)
    try:
        from ..utils.io import save_json
        ok, _why = save_json(_lineage_path(ws), data, backup=False)
        return bool(ok)
    except Exception as _e:                                  # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "storage/sessions:_save_lineage")
        return False


def fork_session(ws, source, new_name, switch=False, at_index=None):
    """把 source 会话历史复制为 new_name（可切换过去 / 可在第 N 条处截断）。

    返回 (ok, why)。边界：源不存在/新名已存在/同名 -> False + 原因；
    at_index 给定时取前 N 条（1..len-1；至少留 1 条、且必须真截断），
    lineage 记录 `cut`（原长-新长）。标题加「·分叉」后缀；`_lineage.json`
    记录父关系（失败只留 quiet，不回滚已成功的会话复制——复制本身有原子写保证）。
    """
    if not str(source or "").strip() or not str(new_name or "").strip():
        return False, "源会话/新会话名不能为空"
    src = _safe(source)
    dst = _safe(new_name)
    if src == dst:
        return False, "新会话名不能与源相同"
    _ensure_ws(ws)
    if os.path.exists(_path(ws, dst)):
        return False, "会话已存在：%s" % dst
    hist = load(workspace=ws, session=src)
    if hist is None:
        return False, "源会话不存在：%s" % src
    cut = 0
    if at_index is not None and str(at_index) != "":
        try:
            n = int(at_index)
        except (TypeError, ValueError):
            return False, "at_index 必须是整数"
        total = len(hist)
        if n < 1 or n >= total:
            return False, ("at_index 越界：需 1..%d（当前共 %d 条）"
                           % (max(1, total - 1), total))
        cut = total - n
        hist = hist[:n]
    ok, why = save(hist, workspace=ws, session=dst)
    if not ok:
        return False, "写入失败：%s" % why
    try:
        title = get_session_title(ws, src)
        if title:
            # title_from_text 会剥掉尾部括号，用「·分叉」后缀保得住
            set_session_title(ws, dst, title + "·分叉")
    except Exception as _e:                                  # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "storage/sessions:fork/title")
    lin = _load_lineage(ws)
    lin[dst] = {"parent": src, "at": _now_iso(), "cut": cut}
    if not _save_lineage(ws, lin):
        from ..quiet import note as _qnote
        _qnote(RuntimeError("lineage 落盘失败"), "storage/sessions:fork/lineage")
    if switch:
        set_current_session(ws, dst)
    return True, ""


def lineage(ws, session):
    """父/子关系；未知会话返回空 parent/children（不编数据）。"""
    sn = _safe(session)
    lin = _load_lineage(ws)
    node = lin.get(sn) or {}
    parent = str(node.get("parent") or "")
    children = sorted(k for k, v in lin.items()
                      if isinstance(v, dict) and v.get("parent") == sn)
    return {"session": sn, "parent": parent, "children": children,
            "at": str(node.get("at") or ""),
            "cut": int(node.get("cut") or 0)}


def fork_tree(ws):
    """整个工作区的分叉树（roots + children，递归）。

    [2026-11-03] 只读 `_lineage.json`；`seen` 防环（手改坏文件也不会死循环）；
    未知父节点（父已被删）也保留为节点，不丢子会话。
    """
    lin = _load_lineage(ws)
    parent = {}
    for child, node in lin.items():
        if isinstance(node, dict):
            parent[child] = str(node.get("parent") or "")
    nodes = set(lin.keys()) | {p for p in parent.values() if p}

    def _build(sn, seen):
        kids = sorted(k for k, v in parent.items()
                      if v == sn and k not in seen)
        return {"session": sn,
                "children": [_build(k, seen | {sn}) for k in kids]}

    roots = sorted(n for n in nodes if not parent.get(n))
    return {"roots": [_build(r, set()) for r in roots],
            "count": len(parent), "nodes": len(nodes)}


def delete_session(ws, sn):
    p = _path(ws, sn)
    if os.path.exists(p):
        try:
            os.remove(p)
            _drop_title(ws, sn)
            return True
        except Exception:
            return False
    return False


def rename_session(ws, old, new):
    src = _path(ws, old)
    dst = _path(ws, new)
    if not os.path.exists(src) or os.path.exists(dst):
        return False
    try:
        os.rename(src, dst)
        if get_current_session(ws) == old:
            set_current_session(ws, new)
        # 手动重命名是明确的命名意图：标题跟新名字走，不再按第一句回填。
        _rename_title(ws, old, new)
        set_session_title(ws, new, new)
        return True
    except Exception:
        return False


# ── 读写 ──────────────────────────────────────
def load_fast(workspace=None, session=None):
    """读会话历史：DB 优先（有索引，快），失败回落 JSON（保底）。

    [2026-10-02 按用户要求] 恢复历史时优先走 SQLite：
    取整个大会话快 5 倍左右；只要最近 N 条时快百倍以上（不用读全量再截尾）。
    DB 空/坏了就回落 JSON——两条路都通，对话丢不了。
    """
    ws = workspace or STATE.get("workspace", "default")
    sn = session or STATE.get("session", "main")
    try:
        from . import history_db as _hdb
        h = _hdb.load_messages(ws, sn)
        if h:
            return h
        # DB 里还没有这个会话（新会话，或还没迁移过）：
        # 从 JSON 按需补一次。放在这里而不是启动时全量迁移，
        # 是为了「打开哪个才导哪个」——不让启动平白多等一秒。
        p = _path(ws, sn)
        if os.path.exists(p):
            _hdb.import_from_json(ws, sn, p)
            h = _hdb.load_messages(ws, sn)
            if h:
                return h
    except Exception as _e:
        _qnote(_e, "storage/sessions.py:288")
    return load(ws, sn) or []


def save(history, workspace=None, session=None):
    """把这一轮的会话历史落盘。**返回 (ok, why)**。

    [2026-10-15 修·实跑发现] 这个函数原来**没有返回值**，写失败只记一条
    `quiet.note`（默认静默，只有 XLLY_DEBUG=1 才落盘）。于是主对话链路
    （server/routes_chat.py）存完照样 `journal.finish("ok")` 并正常回复用户：
    U 盘满 / 被拔出时，历史没写进盘、崩溃断点反被清掉，用户看到的是"成功"。
    这与项目自己立的 P0 口径（"写盘失败被当成功"）直接冲突。

    现在两个副本（JSON + SQLite）**任一失败都如实带回**：
      · ok=True  两侧都写了（或 SQLite 明确表示"没有可写的行"）；
      · ok=False why 说明是哪一侧、什么原因 —— 调用方必须消费它。
    """
    ws = workspace or STATE.get("workspace", "default")
    sn = session or STATE.get("session", "main")
    _ensure_ws(ws)
    # [2026-10-14 修·审计发现] 原来是 `open(...,"w")` 直接截断重写、异常只 print：
    # 本文件是「每轮对话唯一 JSON 落盘路径」（14 处调用），U 盘掉电会得到半截/空
    # 文件 -> 历史整份丢。改走 utils.io.save_json（tmp+flush+fsync+replace），
    # 失败留审计而不是吞掉。
    from ..utils.io import save_json
    ok, why = save_json(_path(ws, sn), history)
    if not ok:
        from ..quiet import note as _qnote
        _qnote(RuntimeError("会话保存失败：%s" % why), "storage/sessions.py:save")
    # [2026-10-02 按用户要求加 DB] 同时写 SQLite：JSON 是保底副本（老版本、
    # 外部工具还认它），DB 提供索引、增量读取与崩溃恢复能力。
    # 两边都写是刻意的冗余——任一边坏了，对话都还能捞回来。
    try:
        from . import history_db as _hdb
        _db_n = _hdb.save_messages(ws, sn, history)
        if _db_n == -1:
            # [2026-10-15] -1 = 写库失败（0 只是"没有可写的行"，别混淆）
            from ..quiet import note as _qnote
            _qnote(RuntimeError("会话写 SQLite 失败（JSON 侧 ok=%s）" % ok),
                   "storage/sessions.py:save-db")
            if ok:
                ok, why = False, "SQLite 侧写入失败（JSON 已写）"
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "storage/sessions.py:308")
        if ok:
            ok, why = False, "SQLite 侧异常：%s" % _e
    return ok, why


def load(workspace=None, session=None):
    ws = workspace or STATE.get("workspace", "default")
    sn = session or STATE.get("session", "main")
    p = _path(ws, sn)
    if not os.path.exists(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as _e:
        # [2026-10-14 修·审计发现] 原实现损坏时静默 return None，上层当"空会话"，
        # 随后 save 用空覆盖残骸 —— 历史永久丢。改为先改名留档再回退。
        try:
            import time as _t
            os.replace(p, p + ".corrupt-" + _t.strftime("%Y%m%d%H%M%S"))
        except Exception:
            pass
        from ..quiet import note as _qnote
        _qnote(_e, "storage/sessions.py:load")
        return None


def delete(name):
    """兼容旧接口：删除当前工作区下的某个会话。"""
    ws = STATE.get("workspace", "default")
    return delete_session(ws, name)


def set_current(name):
    """兼容旧接口：设置当前会话。"""
    ws = STATE.get("workspace", "default")
    set_current_session(ws, name)
    STATE["session"] = name


def get_saved_current():
    """兼容旧接口。"""
    ws = STATE.get("workspace", "default")
    return get_current_session(ws)


# ── 重启自动挂载（last_state）──────────────────
def _last_path():
    return os.path.join(_root(), "_last_state.json")


def save_last_state(ws, sn):
    """记录最后活跃的工作区与会话（原子写，失败不抛）。

    [2026-10-13 修·审计发现] 补 flush + fsync：原来只有 tmp + replace，掉电会留下
    "文件在、内容空"，于是"重启自动挂载回上次的工作区/会话"这条能力会**静默失效**
    （用户看到的是每次重启都回到默认会话，而没有任何提示）。
    """
    try:
        os.makedirs(_root(), exist_ok=True)
        tmp = _last_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"workspace": ws, "session": sn,
                       "updated": _now_iso()}, f, ensure_ascii=False)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                from ..quiet import note as _qnote
                _qnote(_e_fsync, "storage/sessions:save_last_state:fsync")
        os.replace(tmp, _last_path())
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "storage/sessions:219")


def load_last_state():
    """读取最后活跃状态。返回 {"workspace","session","updated"} 或 None。"""
    p = _last_path()
    if not os.path.exists(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and d.get("workspace"):
            return d
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "storage/sessions:233")
    return None


def restore_last_state():
    """启动时调用：把 STATE 恢复到最后一次活跃的工作区与会话。

    优先级：_last_state.json > 各工作区的 _current > default/main。
    返回 (workspace, session)。
    """
    last = load_last_state()
    if last:
        ws = _safe(last.get("workspace"), "default")
        sn = _safe(last.get("session"), "main")
        # 校验目录确实存在，避免指向已被删除的工作区
        if os.path.isdir(_ws_dir(ws)):
            STATE["workspace"] = ws
            STATE["session"] = sn
            if not os.path.exists(_path(ws, sn)):
                # 会话文件不在就退回该工作区当前的会话
                sn = get_current_session(ws)
                STATE["session"] = sn
            return ws, sn

    # 无 last_state：退回当前工作区的 _current
    ws = STATE.get("workspace", "default")
    _ensure_ws(ws)
    sn = get_current_session(ws)
    STATE["session"] = sn
    return ws, sn


def _now_iso():
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")
