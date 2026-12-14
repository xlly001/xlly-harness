"""反思器：从 trace 提炼经验教训。"""

import os
import json
import uuid
import threading
from datetime import datetime, timedelta
from .. import config
# [2026-10-15 修·实跑暴露] **模块级**统一引一个 `_qnote`：原来只有 `_load`/`_save`
# 各自的局部 import（`_qnote` / `_qnote2`），而 `_save` 第 76 行的 except 用的是
# 模块里根本不存在的 `_qnote` —— 那条兜底路径一旦被触发就抛 NameError（见下方注释）。
from ..quiet import note as _qnote

LESSONS_FILE = os.path.join(config.ROOT_DIR, "lessons.json")
MAX_LESSONS = 500

# [2026-11-09 增] 自动沉淀经验（带 sig 的失败教训）默认 90 天失效：
# 错误教训不能永久污染后续决策；同坑再现时会重新沉淀一条新的。
# `XLLY_LESSON_TTL_DAYS<=0` 表示不设过期；模型主动 add_lesson（无 sig）不自动过期。
DEFAULT_AUTO_TTL_DAYS = 90.0


def _expiry_iso(days=None, now=None):
    """返回 `now + days` 的本地时间 ISO 串；days<=0 返回空串（不设过期）。"""
    try:
        d = float(days if days is not None else DEFAULT_AUTO_TTL_DAYS)
    except Exception:
        d = DEFAULT_AUTO_TTL_DAYS
    if d <= 0:
        return ""
    base = now if now is not None else datetime.now()
    return (base + timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%S")


def _auto_ttl_days():
    v = os.environ.get("XLLY_LESSON_TTL_DAYS")
    if v is None or str(v).strip() == "":
        return DEFAULT_AUTO_TTL_DAYS
    try:
        return float(v)
    except Exception:
        return DEFAULT_AUTO_TTL_DAYS


def is_active(lesson, now=None):
    """一条经验当前是否还能被召回。

    失效条件（任一）：`status` 不是 active / `expires` 已到 / 结构不合法。
    过期字段解析失败时**不**判失效（坏字段不该误删可用经验）。
    """
    if not isinstance(lesson, dict):
        return False
    st = str(lesson.get("status") or "active").strip().lower()
    if st and st != "active":
        return False
    exp = str(lesson.get("expires") or "").strip()
    if exp:
        try:
            cur = now if now is not None else datetime.now()
            if cur >= datetime.strptime(exp[:19], "%Y-%m-%dT%H:%M:%S"):
                return False
        except Exception:
            return True
    return True


# 进程内串行化读-改-写（bump_hits/bump_outcome/add_lesson 都是"读全量-改-写全量"）。
# 跨进程仍需外部约定（同一 ROOT_DIR 单写者），但至少同进程多线程不再互相覆盖。
_LOCK = threading.RLock()
_CORRUPT_MARK = None       # 记下最近一次读坏时的备份路径（供上层提示）


def _load():
    """读经验库。

    [2026-10-09 修·P0] 原来任何异常都 `return {"lessons": []}` —— 文件被写到一半/
    被截断/被锁时，**读不到和"空库"完全无法区分**，而紧跟着的一次 add_lesson 会把
    整个文件覆盖成 1 条：167 条经验无提示蒸发（已按 senior-developer 给的 V4 复现：
    截断后 add_lesson → 旧条目消失）。
    现在：解析失败先把坏文件**改名留档**（lessons.json.corrupt-<时间戳>），再返回空库，
    这样"覆盖"只影响新文件，原始数据仍在盘上可恢复，并且会记一条 quiet 审计。
    """
    global _CORRUPT_MARK
    if not os.path.exists(LESSONS_FILE):
        return {"lessons": []}
    try:
        with open(LESSONS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        # [2026-09-28 fix] 容忍文件被写成裸列表 [] 的旧格式，
        # 否则 d["lessons"] 会抛 TypeError: list indices must be integers。
        if isinstance(d, list):
            return {"lessons": d}
        if not isinstance(d, dict) or "lessons" not in d:
            return {"lessons": []}
        return d
    except Exception as _e:
        try:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            bad = "%s.corrupt-%s" % (LESSONS_FILE, stamp)
            os.replace(LESSONS_FILE, bad)
            _CORRUPT_MARK = bad
            _qnote(RuntimeError("经验库解析失败，已留档到 %s：%s" % (bad, _e)),
                   "growth/reflector:load-corrupt")
        except Exception as _e:
            _qnote(_e, "growth/reflector.py:50")
        return {"lessons": []}


def _save(d):
    """原子写：临时文件 + fsync + os.replace（**收口到 utils.io.save_text**）。

    [2026-10-09 修·P0] 原来是 `open(path,"w")` 直接截断原文件再 dump —— 写一半被
    中断（便携盘/OTG 场景尤其可能）就留下半个 JSON，配合 _load 的静默空库，
    下一次 add_lesson 就把整库抹掉。学习闭环把这文件放到了每回合 2 次写盘的热路径上，
    所以这条必须补。

    [2026-10-13 修·审计发现] 两处加强：
      · 走 `utils.io.save_text`（补 fsync；原来只有 tmp+replace，缺 fsync 时
        掉电可能得到"文件在、内容是空的"）；
      · **返回 (ok, why)**，不再吞掉异常 —— 调用方原来无论写没写成都会回一个
        "已沉淀"的 id，磁盘满/只读时用户以为经验记下了，盘上其实什么都没变。
    """
    try:
        from ..utils import io as _uio
        if hasattr(_uio, "save_text"):
            return _uio.save_text(LESSONS_FILE, json.dumps(d, ensure_ascii=False,
                                                           indent=2))
    except Exception as _e:
        _qnote(_e, "growth/reflector:save-via-utils")
    # 兜底：utils 不可用时仍走本地原子写（有 fsync 的完整版）
    try:
        import tempfile as _tf
        _d = os.path.dirname(LESSONS_FILE) or "."
        os.makedirs(_d, exist_ok=True)
        fd, tmp = _tf.mkstemp(prefix=".tmp-lessons-", dir=_d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, LESSONS_FILE)
            tmp = None
            return True, ""
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except Exception as _e:
                    _qnote(_e, "growth/reflector:save-cleanup")
    except Exception as _e:
        # [2026-10-15 修·实跑暴露] 这里原来是局部 import 成 `_qnote2`，而上面
        # `except ... from ..utils import io` 那条用的是 `_qnote` —— 全模块没有这个
        # 名字。于是"utils 那条路抛异常"（正是它该兜住的情况）时先炸 `NameError`，
        # 把"写失败如实返回 (False, why)"变成**把异常甩给学习闭环**（p0 注入一次
        # 写失败即崩）。统一用模块顶部那一个（§15.4 记过的同一类坑）。
        _qnote(_e, "growth/reflector:save")
        return False, "%s: %s" % (type(_e).__name__, _e)


def _locked(fn):
    """读-改-写串行化（进程内）。所有写函数都过它。"""
    def _w(*a, **kw):
        with _LOCK:
            return fn(*a, **kw)
    _w.__name__ = getattr(fn, "__name__", "_w")
    _w.__doc__ = fn.__doc__
    return _w


@_locked
def add_lesson(kind, summary, tags=None, weight=1.0, sig="", expires=None):
    """kind: success / failure / pattern / insight

    [2026-10-09 补] sig：去重签名。自动沉淀的经验（growth/learning_loop）靠它
    避免同一个坑反复记 —— 原来只有模型主动调 add_lesson，重复与否没人管。

    [2026-11-09 增] expires：过期时间（ISO 串）。显式传入优先；未传且带 sig 的
    自动沉淀条目按 `DEFAULT_AUTO_TTL_DAYS` 自动过期（可用 XLLY_LESSON_TTL_DAYS 覆盖）；
    模型主动记录的条目（sig 为空）不自动过期。
    """
    d = _load()
    row = {
        "id": uuid.uuid4().hex[:8],
        "kind": kind,
        "summary": summary,
        "tags": tags or [],
        "weight": weight,
        "hits": 0,
        "sig": sig,
        "status": "active",
        "created": datetime.now().isoformat(),
    }
    exp = str(expires or "").strip()
    if not exp and sig:
        exp = _expiry_iso(_auto_ttl_days())
    if exp:
        row["expires"] = exp
    d["lessons"].append(row)
    if len(d["lessons"]) > MAX_LESSONS:
        d["lessons"] = _trim(d["lessons"])
    ok, why = _save(d)
    if not ok:
        # [2026-10-13 修·审计发现] 写盘失败**如实告知**：原来照样返回新 id，
        # 调用方（growth/learning_loop）据此判 learned=True，用户以为经验已沉淀，
        # 盘上其实什么都没变。现在返回 None，调用方会记 reason=add-error。
        _qnote(RuntimeError("经验库写入失败：%s" % why), "growth/reflector:add-fail")
        return None
    return d["lessons"][-1]["id"]


def list_lessons(kind=None, limit=30):
    d = _load()
    items = d["lessons"]
    if kind:
        items = [l for l in items if l["kind"] == kind]
    return items[-limit:]


@_locked
def bump_hit(lesson_id):
    d = _load()
    for l in d["lessons"]:
        if l["id"] == lesson_id:
            l["hits"] = l.get("hits", 0) + 1
            _save(d)
            return True
    return False


@_locked
def bump_hits(lesson_ids) -> int:
    """批量 hits+1，只写一次盘。

    [2026-10-09 新增] 学习闭环每轮可能同时召回 2~3 条经验，逐条 bump_hit 会
    把整个 100+KB 的 lessons.json 连读带写 3 遍（实测每次约 3ms，还全在热路径上）。
    """
    ids = {str(i) for i in (lesson_ids or []) if i}
    if not ids:
        return 0
    d = _load()
    n = 0
    for l in d["lessons"]:
        if l.get("id") in ids:
            l["hits"] = l.get("hits", 0) + 1
            n += 1
    if n:
        _save(d)
    return n


@_locked
def bump_outcome(lesson_ids, ok: bool) -> int:
    """按本轮结果调命中经验的权重（学习闭环的反馈回路）。

    [2026-10-09 新增] hits 只说明"被带进过上下文"，不说明"有没有用"。
      干净回合（0 处真实工具失败）-> weight +0.05（上限 3.0），helped+1
      失败回合（>=2 处）          -> weight -0.15（下限 0.3），hurt+1
    单轮证据很弱，所以幅度小、靠累积；召回按 weight 排序，顺手的经验自然
    往前提，帮倒忙的沉下去。
    """
    ids = {str(i) for i in (lesson_ids or []) if i}
    if not ids:
        return 0
    d = _load()
    n = 0
    for l in d["lessons"]:
        if l.get("id") not in ids:
            continue
        w = float(l.get("weight") or 1.0)
        if ok:
            l["weight"] = round(min(3.0, w + 0.05), 3)
            l["helped"] = int(l.get("helped") or 0) + 1
        else:
            l["weight"] = round(max(0.3, w - 0.15), 3)
            l["hurt"] = int(l.get("hurt") or 0) + 1
        n += 1
    if n:
        _save(d)
    return n


def _trim(items):
    """超上限时的淘汰：先丢"从没被用到过"的最老条目，再按时间丢。

    [2026-10-09 改] 原来只按时间裁尾巴，等于把"老但一直被召回"的经验也裁掉。
    实测 167 条里 hits 全 0 —— 那些才是该先腾位置的。
    """
    keep = list(items)
    over = len(keep) - MAX_LESSONS
    if over > 0:
        # [2026-11-09 改] 失效/过期条目优先淘汰，其次才是"从没被用到"的老条目。
        dead = [i for i, l in enumerate(keep) if not is_active(l)]
        dead += [i for i, l in enumerate(keep)
                 if is_active(l) and not l.get("hits")]
        seen = set()
        uniq = []
        for i in dead:
            if i not in seen:
                seen.add(i)
                uniq.append(i)
        for i in sorted(uniq[:over], reverse=True):
            keep.pop(i)
        if len(keep) > MAX_LESSONS:            # 都是"用过"的，那就还按老的丢
            for i in sorted(range(len(keep))[:len(keep) - MAX_LESSONS],
                            reverse=True):
                keep.pop(i)
    return keep[-MAX_LESSONS:]


@_locked
def remove_lesson(lesson_id):
    d = _load()
    before = len(d["lessons"])
    d["lessons"] = [l for l in d["lessons"] if l["id"] != lesson_id]
    if len(d["lessons"]) < before:
        _save(d)
        return True
    return False


@_locked
def invalidate_lesson(lesson_id, reason=""):
    """让一条经验失效（不物理删除，保留可审计痕迹）。

    [2026-11-09 增] 用户纠正优先于历史教训：纠正命中一条旧教训时调这里把
    `status` 置为 invalid，召回侧据此跳过。保留原文而不是 remove_lesson，
    是为了让"为什么失效"可追溯（`invalid_reason` / `invalidated`）。
    """
    d = _load()
    for l in d["lessons"]:
        if l.get("id") != lesson_id:
            continue
        l["status"] = "invalid"
        l["invalid_reason"] = str(reason or "")[:200]
        l["invalidated"] = datetime.now().isoformat()
        ok, why = _save(d)
        if not ok:
            _qnote(RuntimeError("经验失效标记写入失败：%s" % why),
                   "growth/reflector:invalidate-fail")
            return False
        return True
    return False


def summarize_trace(trace_id):
    """读一条 trace，提炼成经验。"""
    from ..trace.recorder import load_trace
    records = load_trace(trace_id)
    if not records:
        return None

    tool_calls = []
    errors = []
    start = None
    end = None
    for r in records:
        if r["type"] == "trace_start":
            start = r
        elif r["type"] == "trace_end":
            end = r
        elif r["type"] == "event":
            if r.get("name") == "tool_call":
                tool_calls.append(r["data"].get("name", "?"))
            elif r.get("name") == "tool_result":
                preview = r["data"].get("preview", "")
                if "错误" in preview or "失败" in preview or "[错误]" in preview:
                    errors.append(preview[:80])
        elif r["type"] == "span_end" and r.get("error"):
            errors.append(r["error"][:80])

    if not start:
        return None

    dur = end.get("duration_ms", 0) if end else 0
    user_text = ""
    for r in records:
        if r["type"] == "event" and r.get("name") == "user_message":
            user_text = r["data"].get("text", "")[:80]
            break

    if errors:
        summary = f"任务 [{user_text}] 中 {len(errors)} 处失败：{errors[0]}"
        kind = "failure"
    elif tool_calls:
        summary = f"任务 [{user_text}] 成功，用了 {len(tool_calls)} 个工具（{dur}ms）"
        kind = "success"
    else:
        return None

    return {
        "kind": kind,
        "summary": summary,
        "tags": list(set(tool_calls))[:5],
        "weight": 1.0 if kind == "success" else 1.5,
    }
