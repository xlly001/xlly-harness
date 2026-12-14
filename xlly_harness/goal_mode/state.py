"""Goal Mode 状态机与持久化。

[2026-10-02 新增] Goal Mode 的运行时状态层。

与 agents/autopilot.py 的分工：
  autopilot 的 goals/<id>.json   计划与步骤（静态结构）
  goal_mode 的 goal_state.json   运行计数与熔断（动态状态）

持久化文件：$XLLY_DATA/goal_state.json
  {
    "goal_id":..., "goal":..., "state":"GOAL_IN_PROGRESS",
    "steps_executed":0, "consec_fails":0, "tokens":0,
    "started_at":<epoch>, "started":"...", "updated":"...",
    "history":[{"t":"..","action":"..","detail":".."}],
    "reason":""
  }
进程意外中断后，load_state() 能把进度捞回来接着跑。
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from .guard import InvalidTransitionError
from ..quiet import note as _qnote

# ── 状态常量 ─────────────────────────────────────────────
GOAL_IN_PROGRESS = "GOAL_IN_PROGRESS"
GOAL_VERIFYING = "GOAL_VERIFYING"
GOAL_COMPLETED = "GOAL_COMPLETED"
GOAL_FAILED = "GOAL_FAILED"
GOAL_PAUSED = "GOAL_PAUSED"

ALL_STATES = (
    GOAL_IN_PROGRESS,
    GOAL_VERIFYING,
    GOAL_COMPLETED,
    GOAL_FAILED,
    GOAL_PAUSED,
)

# 终态：不再自动推进
TERMINAL_STATES = (GOAL_COMPLETED, GOAL_FAILED)

# ── 状态转移表（[2026-10-13 融合] 原 agent_goal_mode/models.py TRANSITIONS）──
# 为什么要有它：原来 set_state() 是**直接赋值** —— 任何字符串都能写进 state，
# "PAUSED 直接跳到 COMPLETED"这种错位既不报错也不留痕，只会让熔断计数、断点
# 续跑与界面显示全部错位（历史上真发生过：partial 被判成"目标达成"）。
# 下面这张表按**产品实际路径**列全合法转移，不是理想模型：
#   运行中/验证中 -> 完成 / 失败 / 暂停   （_settle 的三种收尾）
#   运行中 <-> 验证中                     （每个步骤事件来回切）
#   暂停 -> 运行中                        （/goal resume 续跑）
#   失败 -> 运行中                        （"可 /goal resume 再试"）
#   完成/暂停/任意 -> 暂停                （用户中断 / 熔断 / stop）
# 同状态重复写视为幂等，不需要列进来。
TRANSITIONS = {
    GOAL_IN_PROGRESS: (GOAL_VERIFYING, GOAL_COMPLETED, GOAL_FAILED, GOAL_PAUSED),
    GOAL_VERIFYING: (GOAL_IN_PROGRESS, GOAL_COMPLETED, GOAL_FAILED, GOAL_PAUSED),
    GOAL_PAUSED: (GOAL_IN_PROGRESS, GOAL_FAILED),
    GOAL_FAILED: (GOAL_IN_PROGRESS, GOAL_PAUSED),
    GOAL_COMPLETED: (GOAL_IN_PROGRESS, GOAL_PAUSED),
}

_HISTORY_CAP = 200   # 历史操作最多留这么多条，防无限膨胀


def can_transition(current: str, target: str) -> bool:
    """current 能不能转到 target（同状态视为幂等放行；未知状态一律 False）。"""
    cur, tgt = str(current or ""), str(target or "")
    if not tgt:
        return False
    if not cur:
        # 还没落过盘（load_state 给空 dict）＝初始化，任何合法状态都允许
        return tgt in ALL_STATES
    if cur == tgt:
        return bool(tgt in ALL_STATES)
    return tgt in TRANSITIONS.get(cur, ())


def allowed_from(current: str) -> list:
    """current 允许转到的状态列表（给报错文案用）。"""
    return list(TRANSITIONS.get(str(current or ""), ()))


def validate_transition(current: str, target: str) -> None:
    """非法转移抛 InvalidTransitionError（编程错误，要尽早暴露）。"""
    if not can_transition(current, target):
        raise InvalidTransitionError(current, target, allowed_from(current))


# ── 原子落盘（[2026-10-13 融合] 原 agent_goal_mode/atomic.py）────────────
# 为什么要有它：`open(path,"w")` 是**先截断再写**，写到一半断电就成了半截 JSON；
# 旧实现只有 tmp + os.replace，**缺 fsync** —— 掉电时 rename 可能先于数据落盘，
# 得到"文件在那儿、内容是空的"。goal_state 是熔断计数与续跑的唯一依据，这里
# 必须原子 + 同步。整个 goal_mode 的 JSON 落盘（本模块 + ledger）共用这一份。
def atomic_write_text(path, text) -> str:
    """原子写文本（同目录 tmp -> flush -> fsync -> os.replace）。返回最终路径。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent),
                               prefix="." + p.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            # [2026-10-13 修·审计发现] fsync 要**兜住**，但不能因此假装"已同步"。
            # 背景：本仓三份同功能的原子写助手（这里 / utils/io.save_text /
            # plugin_state._atomic_write_json）里，只有 plugin_state 那份把 fsync
            # 包在 try 里。这是 U 盘便携项目 —— 目标盘可能是 exFAT/FAT32，或经过
            # 杀软的文件系统过滤器，此时 `os.fsync` 可能抛 **非 OSError**
            # （如 NotImplementedError/ValueError）。不兜的话，一次"flush 成功、
            # rename 也会成功"的写入会因为**同步语义不可用**而整体失败，调用方
            # 还会把它当成"数据没写进去" —— 目标状态、熔断计数、run 账本都会因此
            # 停止落盘。兜住后：尽力 fsync，拿不到就继续（这与 utils/io 同一口径）。
            try:
                os.fsync(fh.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                # 注意：这里**不要**再写 `from ..quiet import note as _qnote` ——
                # 那会让整个函数体把 _qnote 当局部名，函数内任何一处早于本行的引用
                # 都会 UnboundLocalError（2026-10-13 在别处踩过两次的坑）。
                # 模块顶部已有 from ..quiet import note as _qnote，直接用。
                _qnote(_e_fsync, "goal_mode/state:atomic_write_text:fsync")
        os.replace(tmp, str(p))
    except BaseException:
        # 失败时清掉临时文件，别在目录里留垃圾（原来的 tmp 残留就是这么来的）
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return str(p)


def atomic_write_json(path, payload, indent: int = 1) -> str:
    """原子写 JSON（中文不转义）。indent 默认 1 = 与既有落盘形态保持一致。"""
    return atomic_write_text(
        path, json.dumps(payload, ensure_ascii=False, indent=int(indent or 1)))


def read_json(path):
    """读 JSON。文件不存在或为空返回 None，内容损坏抛 ValueError（不"尽力修复"）。"""
    p = Path(path)
    if not p.exists():
        return None
    raw = p.read_text(encoding="utf-8")
    if not raw.strip():
        return None
    return json.loads(raw)


def _root() -> str:
    """数据根目录。优先用 config.ROOT_DIR，取不到退化到 ~/.xlly_harness。"""
    try:
        from .. import config
        root = getattr(config, "ROOT_DIR", "")
        if root:
            return root
    except Exception as _e:
        _qnote(_e, "goal_mode/state.py:53")
    return os.path.expanduser("~/.xlly_harness")


def state_path() -> str:
    return os.path.join(_root(), "goal_state.json")


def _states_dir() -> str:
    return os.path.join(_root(), "goal_states")


def _per_goal_path(goal_id: str) -> str:
    safe = "".join(ch for ch in str(goal_id or "") if ch.isalnum() or ch in "-_")
    return os.path.join(_states_dir(), safe + ".json")


def load_state(goal_id: str = "") -> dict:
    """读运行态。

    无参数：读"当前槽"（goal_state.json）—— 所有既有调用方的语义不变。
    给了 goal_id：优先读该目标的**独立记录**（data/goal_states/<gid>.json）。

    [2026-10-09 新增·架构评审 P0-3] 原来只有一个全局单槽：跑第二个目标就
    直接覆盖第一个的 steps_executed/consec_fails/tokens（熔断计数被清零），
    `/goal status <旧目标>` 也就看不到它当初跑到哪。现在每个目标另存一份记录，
    "当前槽"仍保留作兼容 + 作为"最近一次运行"的镜像。
    """
    if goal_id:
        p = _per_goal_path(goal_id)
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    return d
            except Exception as _e:
                _qnote(_e, "goal_mode/state.py:90")
        # 没有独立记录：若当前槽正好是这个目标，就用它（旧数据平滑迁移）
        cur = load_state()
        if str(cur.get("goal_id") or "") == str(goal_id):
            return cur
        return {}
    p = state_path()
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(st: dict, mirror: bool = True) -> dict:
    """保存运行态。

    mirror=True（默认）：同时写"当前槽" goal_state.json —— 正常运行时就是这个语义
    （当前槽 = 最近一次运行，兼容所有既有调用方）。
    mirror=False：**只更新该目标自己的记录**。用于"操作的不是当前那个目标"的场景
    （例如 /goal stop <别的目标>），否则当前槽会被悄悄改成它。

    ── 失败语义（[2026-10-13 收口] 写明，因为全模块有 19 处调用它）──
    当前槽这一写是**故意 fail-fast 的**：写不进去就**抛异常**（掉电/盘满/只读时
    宁可让调用方炸出来，也不假装"状态已保存"）。绝大多数调用点是 fire-and-forget
    （`save_state(st)` 不看返回值），所以异常会一路冒到 CLI/服务端 —— 这是**有意**
    的行为，因为目标状态是熔断计数与续跑的唯一依据，静默丢状态比中断更危险。

    但"只抛一句异常"对调用方/用户帮助有限，所以额外做两件事（**向后兼容**，
    不改任何调用点行为）：
      · 失败时在返回的 st 里留 `_save_failed`（原因）与 `_save_failed_at`（时刻），
        `_per_goal` 镜像与 quiet 审计里也能看到；异常仍然照抛（traceback 完整）。
      · **任一次成功写入会清掉这两个键**，所以"上次失败过"不会永久挂在状态上。
    需要"失败也要继续"的路径请自己 try/except（例如 `mark_interrupted` 与
    `tools/autopilot_tools.goal_done` 已经这么做了）。
    """
    if not isinstance(st, dict):
        return {}
    st["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    gid = str(st.get("goal_id") or "")
    if mirror:
        # [2026-10-13 修] 统一走原子写：同目录 tmp -> fsync -> os.replace。
        # 原来只做 tmp + replace，缺 fsync，掉电时可能留下"文件在、内容是空"。
        try:
            atomic_write_json(state_path(), st)
        except BaseException as _e_save:                          # noqa: BLE001
            # 留痕后再抛：让"状态没写进去"这件事在状态对象/审计里看得见。
            st["_save_failed"] = "%s: %s" % (type(_e_save).__name__, _e_save)
            st["_save_failed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            try:
                _qnote(_e_save, "goal_mode/state.py:save_state:current-slot")
            except Exception:                                    # noqa: BLE001
                pass
            raise
        st.pop("_save_failed", None)
        st.pop("_save_failed_at", None)
    # 同步一份到该目标自己的记录（失败不影响主流程）
    if gid:
        try:
            atomic_write_json(_per_goal_path(gid), st)
        except Exception as _e:
            _qnote(_e, "goal_mode/state.py:save_state")
    return st


def list_goal_states(limit: int = 20) -> list:
    """所有有记录的运行态（按 updated 倒序）。供 /goal list 与接口端查询。"""
    out = []
    try:
        d = _states_dir()
        if not os.path.isdir(d):
            return out
        for fn in os.listdir(d):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    rec = json.load(f)
                if isinstance(rec, dict):
                    out.append(rec)
            except Exception:
                continue
    except Exception:
        return out
    out.sort(key=lambda r: (str(r.get("updated") or ""),
                            float(r.get("started_at") or 0)), reverse=True)
    return out[:max(1, int(limit or 20))]


def new_state(goal_text: str, goal_id: str = "") -> dict:
    return {
        "goal_id": goal_id,
        "goal": goal_text,
        "state": GOAL_IN_PROGRESS,
        "steps_executed": 0,
        "consec_fails": 0,
        "tokens": 0,
        # [2026-11-09 新增] 单会话累计工具调用次数（各轮 meta["tools"] 之和）。
        # 熔断守卫用它做工具次数硬闸；老状态没有该键时按 0 处理。
        "tool_calls": 0,
        # 因哪条上限停止（gate 名；空串 = 不是上限停的），供停止记录与界面追溯。
        "stop_gate": "",
        # [2026-10-11 新增·计量] 本次运行的账本 id（run_end 要靠它收口）
        "run_id": "",
        # 当前步骤的累计消耗（含所有模型调用/工具轮次/重试）与用量来源
        "step_tokens": {},
        # 每步"已计入全局 tokens 的高水位"，避免同一累计值被重复累加
        "_step_seen": {},
        # 暂停原因（换路被拒/单步闸触发等，_settle 会据此落 PAUSED）
        "pause_reason": "",
        "started_at": time.time(),
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "updated": "",
        "history": [],
        "reason": "",
    }


def note_step_tokens(st: dict, step=None, total_tokens=None, source: str = "",
                     attempt: int = 0) -> dict:
    """记录"当前这一步的累计消耗"（高水位），返回 {"delta","total"}。

    [2026-10-11 新增·计量] 两条规矩：
      1. 只有拿到用量（真实/mock）才动 tokens；拿不到就只标 unknown，
         绝不按"结果文本长度"补一个假数进熔断口径；
      2. 全局 tokens 只加**增量**（高水位差），否则 step_start/step_retry/
         step_done 三次上报同一个累计值会把全局计数翻倍，闸门提前误触发。
    """
    if not isinstance(st, dict):
        return {"delta": 0, "total": 0}
    try:
        idx = (step or {}).get("idx")
    except Exception:
        idx = None
    key = str(idx)
    try:
        total = int(total_tokens)
    except (TypeError, ValueError):
        total = 0
    seen = st.setdefault("_step_seen", {})
    prev = int(seen.get(key) or 0)
    delta = total - prev
    if delta < 0:
        delta = 0
    seen[key] = max(prev, total)
    if source:
        st["step_tokens"] = {"idx": idx, "tokens": total,
                             "usage_source": str(source), "attempt": int(attempt or 0)}
    st["tokens"] = int(st.get("tokens") or 0) + delta
    return {"delta": delta, "total": total}


def record(st: dict, action: str, detail: str = "", tokens: int = 0) -> dict:
    """记一步操作。action 如 plan / step / verify / retry / pause。"""
    if not isinstance(st, dict):
        return st
    st["steps_executed"] = int(st.get("steps_executed") or 0) + 1
    if tokens:
        st["tokens"] = int(st.get("tokens") or 0) + int(tokens)
    hist = st.setdefault("history", [])
    hist.append({
        "t": time.strftime("%H:%M:%S"),
        "action": str(action),
        "detail": str(detail)[:300],
    })
    if len(hist) > _HISTORY_CAP:
        st["history"] = hist[-_HISTORY_CAP:]
    return st


def note(st: dict, action: str, detail: str = "") -> dict:
    """只往 history 记一笔，**不动 steps_executed**。

    [2026-10-13 新增] record() 把"记一笔操作"和"步数 +1"绑在一起，于是所有
    非步骤事件（坏转移、闸门提示、外部备注）都会虚增步数、逼近 max_steps 闸。
    这里给一条纯净的记账通道。
    """
    if not isinstance(st, dict):
        return st
    hist = st.setdefault("history", [])
    hist.append({"t": time.strftime("%H:%M:%S"), "action": str(action),
                 "detail": str(detail)[:300]})
    if len(hist) > _HISTORY_CAP:
        st["history"] = hist[-_HISTORY_CAP:]
    return st


def set_state(st: dict, state: str, reason: str = "", force: bool = False) -> dict:
    """设置运行态。

    [2026-10-13 融合] 不再是"直接赋值"：按 TRANSITIONS 校验，非法转移抛
    InvalidTransitionError（编程错误，要尽早暴露）；同状态重复写视为幂等；
    空状态（还没落过盘）视为初始化。force=True 是恢复工具/测试的逃生口，
    业务路径不该用 —— 用了就等于绕过状态机。
    """
    if not isinstance(st, dict):
        return st
    if not force:
        validate_transition(str(st.get("state") or ""), state)
    st["state"] = state
    if reason:
        st["reason"] = reason
    return st


def elapsed(st: dict) -> float:
    return time.time() - float(st.get("started_at") or time.time())


# ── [2026-10-20 收敛] selfdrive 段的**唯一读取口径** ───────────────────────
# 背景：`st.get("selfdrive")` 原来散在 5 个模块里，写法各不同（有的判 isinstance、
# 有的 `or {}`、有的直接下标），读出来的东西也不一致：损坏的值、旧的字符串形态、
# 缺字段时的默认值，各处的处理都不一样 —— 这正是"两链语义漂移"的温床。
# 现在一律走这里，坏值统一当空 dict / 0 / False，不抛异常。

def selfdrive_of(st) -> dict:
    """取 selfdrive 段；**永远返回 dict**（不是 dict 就当空，不抛）。"""
    try:
        sd = (st or {}).get("selfdrive") if isinstance(st, dict) else None
    except Exception:                                            # noqa: BLE001
        return {}
    return sd if isinstance(sd, dict) else {}


def selfdrive_armed(st) -> bool:
    """自续是否还"armed"（达成后会被置 False；老拆步链没有这个键 → False）。"""
    try:
        return bool(selfdrive_of(st).get("armed"))
    except Exception:                                            # noqa: BLE001
        return False


def selfdrive_round(st) -> int:
    """已跑轮次（坏值当 0，负数当 0）。"""
    try:
        n = int(selfdrive_of(st).get("round") or 0)
    except Exception:                                            # noqa: BLE001
        return 0
    return n if n > 0 else 0


def selfdrive_max_rounds(st, default: int = 0) -> int:
    """本次运行的轮数上限（状态里存的）；没有就返回 default（调用方再退回 config）。"""
    try:
        n = int(selfdrive_of(st).get("max_rounds") or 0)
    except Exception:                                            # noqa: BLE001
        return int(default or 0)
    return n if n > 0 else int(default or 0)


def selfdrive_next_step(st, limit: int = 200) -> str:
    """上一轮结尾写的「下一步」（空串表示没写）。"""
    try:
        return str(selfdrive_of(st).get("next_step") or "").strip()[:max(1, int(limit))]
    except Exception:                                            # noqa: BLE001
        return ""


def selfdrive_verify_gap(st) -> str:
    """上一次完成声明被驳回时记下的缺口（空串表示没有待补证据）。"""
    try:
        return str(selfdrive_of(st).get("verify_gap") or "").strip()
    except Exception:                                            # noqa: BLE001
        return ""


def selfdrive_resumable(st) -> bool:
    """这个状态是否**可续跑**：armed 为真即可（armed 本身就是"还没达成、还能接着跑"）。"""
    return selfdrive_armed(st)
