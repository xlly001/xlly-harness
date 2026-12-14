# -*- coding: utf-8 -*-
"""目标执行段：单步执行、回合文本/用量、自续（selfdrive）。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ...quiet import note as _qnote
from ...ui import C

from .common import (
    _RPL,
)

from .goal_progress import (
    _beat_stop,
    _goal_interrupted,
    _goal_progress,
    _goal_start_hint,
)


def _goal_exec(goal_text, steps=None, context="", tag="", understanding=None):
    """执行阶段（理解已完成）。返回结果体；被中断返回 None（状态已落 PAUSED）。

    [2026-10-13 补·真机实测发现] `understanding` 以前**只打印、然后直接丢掉**：
    模型刚写下的【验收标准 / 不确定项 / 假设】在后面的所有步骤里完全消失，`/goal
    status` 也看不到 —— 而"测评/评估"这类任务恰恰全靠它（验收标准就是测评维度）。
    现在原样带进引擎落盘（目标记录 + 目标日志），让理解阶段的产出有闭环可查。
    """
    from ...goal_mode import run as _rg
    print(f"{C.DIM}目标模式：逐步执行 + 每步独立验证 + 失败自动换路…{C.RESET}")
    print(_goal_start_hint())
    try:
        _res = _rg(goal_text, on_event=_goal_progress(), context=context,
                   steps=steps, understanding=understanding)
    except KeyboardInterrupt:
        print(_goal_interrupted(tag))
        return None
    except Exception as _e:                                  # noqa: BLE001
        print(f"{C.RED}[!!] 目标模式失败：{_e}{C.RESET}")
        return None
    finally:
        # [2026-10-18 修] 闸门是 raise CircuitBreak（不走 on_event），原来这条路径
        # 不会停心跳；统一在 finally 里收（_beat_stop 幂等）。
        _beat_stop()
    # [2026-10-09 新增] 预算闸的提示要让人看见：超限时不启动（reason 已说明），
    # 未设日预算时给一句提示（原来 daily_usd=0 等于无上限且无感知）。
    if isinstance(_res, dict):
        if _res.get("budget_blocked") or _res.get("notice"):
            print(f"{C.YELLOW}{_res.get('reason') or _res.get('notice')}{C.RESET}")
    return _res


def _turn_reply_text(rpl=None) -> str:
    """取**刚结束那一轮**的助手正文（自续用它抠「下一步：…」）。

    [2026-10-13 修·实测] 这个函数踩过两次同一个坑，都记在这里：
      ① 原来读 `_MD_BUF` —— `turn_render._flush(flush=True)` 在回合收尾时已经把它
         清空（`_RPL()._MD_BUF = ""`）；
      ② 改成读 `_RICH_STATE["_answer_text"]` 后**还是空** —— `final` 事件里也把它
         清空了（`turn_render.py` 的 `_RPL()._RICH_STATE["_answer_text"] = ""`）。
    真正跨回合留存的是 `_LAST_REPLY["text"]`（`final` 里写入、下一轮 `final` 才覆盖，
    `/last` 命令就是读它）。所以口径定为：`_LAST_REPLY` → `_answer_text` → `_MD_BUF`。
    rpl 可注入（测试用假模块）。
    """
    obj = rpl
    if obj is None:
        try:
            obj = _RPL()
        except Exception:                                       # noqa: BLE001
            return ""
    try:
        _lr = getattr(obj, "_LAST_REPLY", {}) or {}
        if isinstance(_lr, dict):
            _txt = str(_lr.get("text") or "")
            if _txt.strip():
                return _txt
    except Exception:                                           # noqa: BLE001
        pass
    try:
        _rs = getattr(obj, "_RICH_STATE", {}) or {}
        if isinstance(_rs, dict):
            _ans = str(_rs.get("_answer_text") or "")
            if _ans.strip():
                return _ans
    except Exception:                                           # noqa: BLE001
        pass
    try:
        return str(getattr(obj, "_MD_BUF", "") or "")
    except Exception:                                           # noqa: BLE001
        return ""


def _turn_usage_meta(rpl=None) -> dict:
    """取刚结束那一轮的用量与**终止原因**（拿不到就不填 —— 不编数）。

    与 `_turn_reply_text` 分开，是为了让两者都能被单测直接喂假对象。
    `stop` 用于自续循环判断"这一轮是不是被上下文长度截断的"：
    `end` 事件里后端会给 `reason`/`stop_reason`（拿不到就留空，引擎那边另有兜底判据）。
    """
    obj = rpl
    if obj is None:
        try:
            obj = _RPL()
        except Exception:                                       # noqa: BLE001
            return {}
    meta = {}
    try:
        u = getattr(obj, "_LAST_USAGE", {}) or {}
        if isinstance(u, dict):
            # [2026-10-15 修·实跑发现] 原来无论有没有用量都写 `tokens=0` +
            # `usage_source="provider"` —— 与本函数 docstring 的"拿不到就不填、
            # 不编数"直接矛盾：没有用量的回合会透出一个**看起来有来源**的 0 用量，
            # 上层（自续记账、/goal 状态、用量统计）都会当真实值用（T16 实测判失败）。
            # 现在只透出盘上/事件里真有的字段。
            if u.get("total") is not None:
                meta["tokens"] = int(u.get("total") or 0)
            if u.get("source"):
                meta["usage_source"] = str(u.get("source"))
    except Exception:                                           # noqa: BLE001
        pass
    try:
        _tm = getattr(obj, "_TURN_META", {}) or {}
        if isinstance(_tm, dict):
            _stop = str(_tm.get("stop") or "").strip()
            if _stop:
                meta["stop"] = _stop
            # [2026-11-08 产品策略] 把"为什么暂停"原样带给自续引擎：
            # `goal_mode/engine._sd_bad_stop` 用它写清停在哪一步、可选什么。
            _dec = _tm.get("decision")
            if isinstance(_dec, dict) and _dec:
                meta["decision"] = dict(_dec)
            # 这一轮到底有没有干活：正文没吐字但**调了工具**也算干活（不能因为
            # "没写"就判空转停下）。两个计数都是 _TURN_META 里现成的。
            # [2026-10-15 修·实跑发现] 键不在时**不许造 0**：引擎把 0 当"这一轮
            # 没有任何产出"的证据，于是"拿不到计数"被误判成"空转"，自续第一轮就
            # 停（T14 实测）。键在就照实传，不在就留给引擎按正文长度兜底。
            for _key in ("content_chars", "tools"):
                if _key not in _tm:
                    continue
                try:
                    meta[_key] = int(_tm.get(_key) or 0)
                except Exception:                               # noqa: BLE001
                    pass
    except Exception:                                           # noqa: BLE001
        pass
    return meta


def _goal_selfdrive(client, goal_text, understanding=None, status=None,
                    resume=False):
    """自续执行：每轮跑一个**正常回合**（同一条对话、同一套工具/权限/审批/记账），
    结束后由引擎自我发送下一条提示词，直到模型调 `goal_done` 收尾。

    [2026-10-13 新增·用户定稿语义] "goal 跟 agent 正常工作一样，只不过会自己在
    每一轮结束后进行新提示词自我发送，继续向着目标进发"。所以执行单元不再是
    "一个子 agent 步骤"，而是**一个正常回合**（`session_loop._run_turn` = 走
    `client.chat` 那条与普通对话完全相同的路）。账本/状态机/闸门继续复用
    `goal_mode.engine.run_selfdrive`。

    开关：`config.toml` 的 `[agent] goal_selfdrive = true`，或临时
    `XLLY_GOAL_SELFDRIVE=1`（引擎侧 `engine.selfdrive_enabled()` 统一判）。
    轮数上限同理走 `engine.selfdrive_max_rounds()`（`goal_selfdrive_max_rounds`）。
    resume=True 时接着上次那个自续目标跑（上限、已跑轮数都从盘上接着算）。
    """
    from ...goal_mode import engine as _ge

    def _one(prompt):
        _reply, _meta = "", {}
        try:
            from ..session_loop import _run_turn as _rt     # 懒导入：避免循环依赖
            # [2026-11-08] goal 回合：非人工判据自动继续、判据命中就暂停。
            _rt(client, prompt, goal_auto=True)
        except KeyboardInterrupt:
            raise
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "cli/slash_commands:_goal_selfdrive:turn")
            return ("", {})
        # 回合结束后才取正文与用量：正文走 _LAST_REPLY（_MD_BUF/_answer_text 都被清空）
        return (_turn_reply_text(), _turn_usage_meta())

    try:
        return _ge.run_selfdrive(goal_text, _one, understanding=understanding,
                                 on_event=_goal_progress(), resume=bool(resume))
    finally:
        # 自续路径的心跳同理：任何退出方式（含 CircuitBreak/中断）都不许留下心跳线程
        _beat_stop()
