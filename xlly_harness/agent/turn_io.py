# -*- coding: utf-8 -*-
"""[2026-10-27 第二十八刀] Agent 回合的事件发射与工具输出处理（A2）。

从 `agent/loop.py` 整段下沉，**逐字未改**：
  · `_emit`（trace + hook 双写，异常绝不阻断回合）；
  · 长输出落盘 `_long_output_path` / 预览 `_smart_preview` / 进 history 的
    折叠 `_for_history`；
  · 危险命令识别与确认 `_strip_redirect_noise` / `_danger_reason` /
    `_confirm_dangerous`；
  · 文件命中提取 `_extract_files`、CKG 注入 `_maybe_inject_ckg`；
  · 快照退休 `_retire_snapshots` / 同类提示退休 `_append_note`；
  · 终端默认 hook `_console_hook`、插话队列 `_collect_inbox` /
    `_append_steer` / `_drain_inbox`、重连闸 `_reconnect_gate`。

依赖只有标准库 + `..config` / `..quiet` / `..ui.C`；所有功能模块
（trace / ckg / ask_tools / boot.resume / storage）仍是**函数体内延迟导入**，
与原来一致。`agent/loop.py` 反向导入并保留同名重导出，所以
`loop._emit` / `loop._for_history` / `loop._maybe_inject_ckg` 等既有调用
（含 `inspect.getsource(LOOP._emit)` 的测试）全部不变。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys

from .. import config
from ..ui import C
from ..quiet import note as _qnote


def _emit(hook, event_type, data):
    # [S2 2026-11-15] 每步都从这里出 hook：顺手镜像进监控大屏的总线。
    # 放在钩子层而不是主循环里，是因为主循环函数已贴线 120 行；`turn_events`
    # 是 fail-soft 的（未绑定 = 空操作，发布异常只记账），不影响 hook 语义。
    if event_type == "step":
        try:
            from .. import turn_events as _te
            _te.turn_step((data or {}).get("n", 0) if isinstance(data, dict) else 0)
        except Exception:                                    # noqa: BLE001
            pass

    # ── trace 记录（供 auto_learn 自动学习提炼技能）──
    # 只记关键事件；全程 try 包裹，失败绝不阻断主流程。
    try:
        from ..trace import recorder as _rec
        if event_type == "tool_call":
            _rec.event("tool_call", {"name": data.get("name", "?")})
        elif event_type == "tool_result":
            # [2026-10-10] 把**真实成败**记进 trace。
            # 由来：学习闭环判"这轮有没有失败"原先只能拿 preview 去套
            # registry.result_ok() 的前缀名单，而全库有 160+ 个**成功**结果
            # 也以 `[!!]` 开头（health/diagnostics/styled 等），于是判据会
            # 把成功当失败 -> 往经验库写编造教训。结果就是 SINK 长期默认关，
            # 「失败自动沉淀」这条能力等于没做。
            # 真值在这一层是现成的（results 里每个结果都算过 ok），记下来即可，
            # 下游就不必再猜。缺这个字段的老记录仍走前缀兜底（见 learning_loop）。
            _ev = {
                "name": data.get("name", "?"),
                "preview": str(data.get("preview", ""))[:300],
            }
            if "ok" in data:
                try:
                    _ev["ok"] = bool(data.get("ok"))
                except Exception as _e:
                    _qnote(_e, "agent/loop.py:47")
            _rec.event("tool_result", _ev)
        elif event_type == "error":
            _rec.event("error", {"error": str(data.get("error", ""))[:300]})
        elif event_type == "end":
            _rec.end_trace(status=data.get("status", "ok"))
    except Exception as _e:
        _qnote(_e, "agent/loop:35")

    if hook:
        try:
            hook(event_type, data)
        except Exception as _e:
            _qnote(_e, "agent/loop:41")


def _long_output_path(tool_name, payload=""):
    """长输出落盘路径。

    [2026-10-15 修·实跑发现] 原来只按**工具名**取 md5：同一个工具的第二次长输出会
    覆盖上一次的文件，而 history 里旧指针「完整输出：<path>」还在，模型照它
    read_file 取回的是**另一次调用的内容**（静默错数据，比报错更难查）。
    现在把内容指纹拼进文件名 —— 同一调用内写盘与指针用的是同一份内容，
    所以两者算出的路径必然一致；不同内容则必然不同名。
    """
    d = os.path.join(config.ROOT_DIR, "tool_out")
    os.makedirs(d, exist_ok=True)
    h = hashlib.md5(tool_name.encode()).hexdigest()[:8]
    if payload:
        h += "-" + hashlib.md5(
            str(payload).encode("utf-8", "replace")).hexdigest()[:8]
    return os.path.join(d, f"{tool_name}_{h}.txt")


_FILE_EXT = {
    "py", "md", "txt", "json", "js", "ts", "tsx", "jsx", "html", "css", "sh",
    "toml", "yaml", "yml", "csv", "log", "xml", "ini", "cfg", "conf", "java",
    "kt", "go", "rs", "c", "cpp", "h", "hpp", "sql", "db", "apk", "pdf",
    "jpg", "jpeg", "png", "gif", "mp3", "mp4", "zip", "tar", "gz", "patch",
}


# 危险命令特征：命中就先用 ask_user 问一声，避免 agent 自己闷头删库
# [2026-10-15 修·实跑发现] 原来只有 POSIX 特征（rm -rf / mkfs / dd if= / > /dev/ …），
# 而本项目的**主力平台是 Windows**：`del /s /q`、`format`、`rd /s /q`、
# `Remove-Item -Recurse -Force`、`diskpart`、`reg delete` 一个都不命中 ——
# 等于在 Windows 上这道"危险命令确认闸"是死的。现在补上。
# [2026-10-18 修·手机实测误报] `>\s*/dev/` 会把 **`2>/dev/null`** 也命中 ——
# 而"丢弃 stderr/输出"是最常见的无害写法（`cat x 2>/dev/null || echo ...`）。
# 实测手机上一条纯读取命令因此被要求"确认执行"，用户直接质问"这种命令为什么要确认"。
# 现在先剔除重定向噪音（`N>/dev/null`、`N>nul`、`N>&M`、`< /dev/null`）再匹配；
# 真正写设备的 `> /dev/sda`、`dd of=/dev/...` 仍然命中。
_REDIRECT_NOISE_RE = re.compile(
    r"(?:\d|&)?>\s*(?:/dev/null|nul)\b"      # 2>/dev/null、>/dev/null、&>/dev/null、>nul
    r"|\d?>&\d"                              # 2>&1、1>&2
    r"|< */dev/null\b",                      # < /dev/null
    re.I)


def _strip_redirect_noise(cmd: str) -> str:
    """去掉"丢弃输出"这类**无害**重定向，避免危险特征误报。"""
    try:
        return _REDIRECT_NOISE_RE.sub(" ", str(cmd or ""))
    except Exception:                                            # noqa: BLE001
        return str(cmd or "")


_DANGER_PAT = re.compile(
    r"rm\s+-[a-z]*[rf]|rm\s+/(?!\s*$)|mkfs|dd\s+if=|>\s*/dev/|shutdown|"
    r"reboot|chmod\s+-R\s+777\s+/|git\s+push\s+--force|git\s+reset\s+--hard|"
    r":\(\)\s*\{|pkill\s+-9"
    # ── Windows ──
    r"|del\s+.*/[sqf]\b|del\s+/[sqf]\b|rd\s+/s\b|rmdir\s+/s\b|format\s+[a-z]:"
    r"|\bformat\.com\b|diskpart|reg\s+delete\b|remove-item\b.*-(recurse|force)"
    r"|takeown\b|icacls\b.*/grant|vssadmin\s+delete|bcdedit\b|net\s+user\b.*/add"
    r"|shutdown\s+/[rsp]|cipher\s+/w",
    # [2026-10-18 修] 原来没开 IGNORECASE：`Remove-Item -Recurse` / `del /S /Q`（Windows
    # 上常见的大小写）**漏报** —— 闸门对 Windows 主力写法其实是半瞎的。
    re.I)
_SHELL_TOOLS = {"run_shell", "safe_run", "run_shell_bg"}


def _danger_reason(name, args):
    """返回命中的危险特征串；没有就返回空串。"""
    if name not in _SHELL_TOOLS:
        return ""
    cmd = str((args or {}).get("command") or (args or {}).get("cmd") or "")
    if not cmd:
        return ""
    # 先剔无害重定向噪音，再做危险特征匹配（见 _REDIRECT_NOISE_RE 的注释）
    m = _DANGER_PAT.search(_strip_redirect_noise(cmd))
    return m.group(0) if m else ""


# [2026-11-08 修·静默放行] 危险命令闸门的三态结果（**不再是 bool**）：
#   DANGER_ALLOW      用户明确批准（或显式 full 档）→ 执行
#   DANGER_DENY       用户明确取消 → 不执行，按"拒绝"记
#   DANGER_UNANSWERED 超时 / 无通道 / 空答案 → **不执行**，挂起等用户决定
# 旧实现把后两者都返回 False，调用方把 False 当"放行"，于是没人回答的危险
# 命令照样执行 —— 静默放行比静默拒绝更危险。
DANGER_ALLOW = "allow"
DANGER_DENY = "deny"
DANGER_UNANSWERED = "unanswered"


def _confirm_dangerous(cmd, why, timeout=120):
    """危险命令确认 → DANGER_ALLOW / DANGER_DENY / DANGER_UNANSWERED。

    只有**明确批准**才是 ALLOW；超时/无通道/空答案一律 UNANSWERED，
    调用方必须"不执行 + 挂起"，不得当成拒绝写条结果就算完。
    """
    # full 权限：用户显式全权，不再逐条确认
    try:
        from ..safety.permission import get_level
        if get_level() == "full":
            return DANGER_ALLOW
    except Exception:
        _qnote(sys.exc_info()[1], "agent/loop:90")
    try:
        from ..tools.ask_tools import ask_inline
        from ..i18n import t as _t
        ans = ask_inline(
            _t("danger.gate.question", why=why, cmd=cmd[:140]),
            options=_t("danger.gate.options"), allow_input=True,
            timeout=timeout)
    except Exception:
        # 没有提问通道 = 没人回答，**不能放行**
        _qnote(sys.exc_info()[1], "agent/turn_io:danger-ask")
        return DANGER_UNANSWERED
    # 防御：ask_inline 可能返回 (answer, reason) 元组
    if isinstance(ans, (tuple, list)):
        ans = ans[0] if ans else ""
    ans = str(ans or "").strip()
    low = ans.lower()
    if (not ans or ans.startswith("（") or ans.startswith("(")
            or "用户未回应" in ans or "没有给出选择" in ans
            or "no response" in low or "did not answer" in low):
        return DANGER_UNANSWERED
    if "取消" in ans or "cancel" in low:
        return DANGER_DENY
    return DANGER_ALLOW


def _danger_block_text(outcome, why, tool_name="", cmd=""):
    """危险命令被拦时的 (改写后的无害命令, 给 UI 的提示)。

    `unanswered` 会登记暂停标记：那条无害回声执行完后，
    `_finish_decision_required` 以 needs-decision 收束本轮，
    用户明确批准后才能再跑。返回的命令只做 echo，**不碰原命令**。
    """
    from ..i18n import t as _t
    if outcome == DANGER_UNANSWERED:
        try:
            from ..safety.human_judgment import danger_record, mark_pending
            mark_pending(danger_record(tool_name, why))
        except Exception:
            _qnote(sys.exc_info()[1], "agent/turn_io:danger-pending")
        text = _t("danger.gate.unanswered.result", why=why)
        note = _t("danger.gate.unanswered.note", why=why)
    else:
        text = _t("danger.gate.denied.result")
        note = _t("danger.gate.denied.note", why=why)
    text = text.replace('"', "'").replace("\n", " ")
    return ('echo "' + text + '"', note)


def _finish_decision_required(hook):
    """命中人工判据 / 危险命令无人应答：立刻收束本轮，交回选择权。

    [2026-11-08 产品策略] 这里必须"结束回合"，不能把拒绝写进工具结果继续跑；
    否则 goal 会把这一步当成普通失败、绕路继续，用户会以为目标跑完了。
    非 goal 回合的危险命令闸门同样走这里（source=danger_gate），
    文案换成"这条命令没执行"而不是"目标已暂停"。
    返回 None 表示本轮没有暂停标记（正常路径，行为不变）。
    """
    try:
        from ..safety.human_judgment import peek_pending, pause_notice
    except Exception:
        _qnote(sys.exc_info()[1], "agent/turn_io:decision-gate")
        return None
    try:
        rec = peek_pending()
    except Exception:
        _qnote(sys.exc_info()[1], "agent/turn_io:decision-gate")
        return None
    if not rec:
        return None
    try:
        _emit(hook, "end", {"status": "needs-decision", "decision": rec})
    except Exception:
        _qnote(sys.exc_info()[1], "agent/turn_io:decision-gate")
    if str(rec.get("source") or "") == "danger_gate":
        try:
            from ..i18n import t as _t
            return _t("danger.gate.pause_notice",
                      tool=rec.get("tool") or "", why=rec.get("why") or "")
        except Exception:
            return "[danger gate] command not executed; waiting for approval"
    try:
        return pause_notice(rec)
    except Exception:
        return "[goal paused] waiting for user decision"


def _extract_files(result, limit=12):
    """从工具输出里挑出文件清单，供前端做「命中 N 个文件」的结构化展示。

    只做保守识别：取每行最后一个空白分隔的 token，必须以已知扩展名结尾。
    这样 ls / find / grep -l / tree 的输出都能吃到，正文段落基本不会误判。
    """
    out, seen = [], set()
    for raw in str(result).split("\n"):
        line = raw.strip()
        if not line or len(line) > 200:
            continue
        toks = line.replace("|", " ").split()
        if not toks:
            continue
        cands = []
        # grep -n / 日志风格：path/file.py:123: 内容
        m = re.match(r"^(.+?\.\w{1,8}):\d+:", line)
        if m:
            cands.append(m.group(1))
        cands.append(toks[-1].strip("\"'()[]{}.,;"))
        for cand in cands:
            if not cand or len(cand) > 120:
                continue
            base = cand.rsplit("/", 1)[-1]
            if "." not in base:
                continue
            ext = base.rsplit(".", 1)[-1].lower()
            if ext not in _FILE_EXT:
                continue
            if cand in seen:
                continue
            seen.add(cand)
            out.append(cand)
            if len(out) >= limit:
                return out
    return out


def _smart_preview(name, result, limit=600):
    """屏幕展示用的工具结果预览：超长就头尾保留切，**不落盘**。

    [2026-11-15 S1] 原来这里把全文写进 ``tool_out/``，再在正文末尾附
    ``完整输出：<path>``。用户裁定「默认不落盘」（刚清完临时目录泄漏，
    不再开新的写盘面），于是写盘改成纯内存：全文副本由 `_for_history`
    存进 `agent/full_output_store.py` 的有界环形表，这里只负责切出展示
    用的头尾。切法统一走 `core.output_truncator`（唯一处理 ANSI / 宽字符
    安全的实现），与进 history 的那一份同源，不再各写一套。
    """
    result = str(result)
    # [2026-09-29] 用户要求「输出不许省略」：FULL_TOOL_OUTPUT=True 时
    # 一律返回完整结果，不做 head/tail 截断（屏幕层与 history 层分开看）。
    if getattr(config, "FULL_TOOL_OUTPUT", False):
        return result
    if len(result) <= limit:
        return result
    try:
        from ..core.output_truncator import truncate_chars
        # 沿用旧展示比例（600 预算里 400 头 + 150 尾），只是切法换成 T4
        return str(truncate_chars(result, limit,
                                  head_ratio=400.0 / limit,
                                  tail_ratio=150.0 / limit))
    except Exception:
        _qnote(sys.exc_info()[1], "agent/turn_io:smart_preview")
        return result[:limit] + f"…（共 {len(result)} 字符）"


#: history 截断的头尾比例：沿用 T2 的 1400:400（即 0.7 : 0.2）。
#: 标记自身计入 2000 的预算，所以头尾实际比 1400/400 各少十来个字符。
_HISTORY_HEAD_RATIO = 0.7
_HISTORY_TAIL_RATIO = 0.2


def _for_history(name, result):
    """写进 history 的工具结果 —— 与展示层解耦，永远收紧。

    [2026-10-05] FULL_TOOL_OUTPUT=True 是用户对**屏幕**的要求（「输出
    不许省略」），它让 _smart_preview 返回全文。但同一份全文若进了
    history，模型每一步都要重发一遍几 KB 的工具输出，上下文因此爆炸。
    分工要清楚：
      _smart_preview  -> 屏幕展示，尊重 FULL_TOOL_OUTPUT
      _for_history    -> 模型上下文，一律折叠

    【口径（2026-11-15 L3 补，S1 收紧，防止多套实现再打架）】
      · 计量单位：**字符**，不是字节；中文按 1 字 = 1 计。
      · 阈值：`config.HISTORY_TOOL_CHARS`，默认 2000；0 = 不限制。
      · 切法：`core.output_truncator.truncate_chars`（T4），头尾比例
        0.7 : 0.2（沿用旧 1400:400 的形状），省略标记计入 2000 预算，
        所以结果总长恒 `<= limit`。
      · 落盘：**不落盘**（用户裁定）。超长时把全文副本存进
        `agent/full_output_store.py` 的有界内存表（20 条 × 20000 字符），
        供同进程的界面展开；不再写 `tool_out/`，也不再给模型一个可能失效
        的文件指针。
      · 回滚：`config.HISTORY_TRUNC_LEGACY=True` 时走
        `_for_history_legacy`（旧实现原样保留，含落盘与路径指针）。
      · 地位：这是**主链唯一**的历史截断入口（盘点里的 T2）。
        `agent/turn_budget.py::enforce_bytes` 管的是「整轮字节总量」，
        与这里互不覆盖（T1 管总量、T2 管进历史的那一份）；
        `agent/context_budget.py` / `tools/output_trim.py` 仍**未接线**
        （登记在 tests/orphan_modules_test.py 的 ORPHANS 里）。
      · 动这里之前先跑 tests/truncation_single_source_test.py。
    """
    text = str(result)
    try:
        limit = int(getattr(config, "HISTORY_TOOL_CHARS", 0) or 2000)
    except (TypeError, ValueError):
        limit = 2000
    if getattr(config, "HISTORY_TRUNC_LEGACY", False):
        return _for_history_legacy(name, text, limit)
    if limit <= 0 or len(text) <= limit:
        return text
    # 先留内存副本再切：切完就再也拼不回原文了
    try:
        from .full_output_store import put as _put_full
        _put_full(text, name)
    except Exception:
        _qnote(sys.exc_info()[1], "agent/turn_io:full_output_store")
    try:
        from ..core.output_truncator import truncate_chars
        return str(truncate_chars(text, limit,
                                  head_ratio=_HISTORY_HEAD_RATIO,
                                  tail_ratio=_HISTORY_TAIL_RATIO))
    except Exception:
        _qnote(sys.exc_info()[1], "agent/turn_io:truncate_chars")
        # 兜底不再硬写中文：走同一套 i18n key，缺语言表时退回裸切
        try:
            from ..i18n import t as _t
            return text[:limit] + _t("core.output_truncator.chars",
                                     n=len(text) - limit)
        except Exception:
            return text[:limit]


def _for_history_legacy(name, text, limit):
    """S1 之前的实现，原样保留供 `config.HISTORY_TRUNC_LEGACY` 回滚。

    行为：头 `max(limit-600, 200)` + 尾 400，全文写 `tool_out/`，
    并在省略标记里给模型一个 `完整输出：<path>` 指针。只在回滚开关
    打开时被调用，正常路径不经过这里。
    """
    if limit <= 0 or len(text) <= limit:
        return text
    head_len = max(limit - 600, 200)
    tail_len = 400
    path = _long_output_path(name, text)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return (f"{text[:head_len]}\n"
                f"...（中间省略 {len(text) - head_len - tail_len} 字符，"
                f"完整输出：{path}）...\n"
                f"{text[-tail_len:]}")
    except Exception:
        return text[:limit] + f"…（共 {len(text)} 字符，未能落盘）"


def _maybe_inject_ckg(history, payload):
    """按需把 CKG 本地检索结果注入 history。返回注入的条数（0 或 1）。

    为什么抽成独立函数：要验证它原本得跑一次真模型回合（慢、要联网、要花钱）。
    抽出来后测试只要 monkeypatch `xlly_harness.ckg.query` 就能覆盖
    开/关、有命中/无命中、查询抛异常四种情形。

    生效条件（两个开关都为真，默认都是 False）：
        config.CKG_ENABLED       —— CKG 总开关
        config.CKG_AUTO_INJECT   —— 是否自动注入
    字符预算由 ckg.query(max_chars=config.CKG_MAX_CHARS) 与这里的单条上限共同保证。
    """
    try:
        if not (bool(getattr(config, "CKG_ENABLED", False))
                and bool(getattr(config, "CKG_AUTO_INJECT", False))):
            return 0
        text = str(payload or "").strip()
        if not text:
            return 0
        from ..ckg import query as _ckq
        # 注意：_ckq 就是 query 函数本身，别再 .query 一层
        res = _ckq(text,
                   top_k=int(getattr(config, "CKG_TOP_K", 5) or 5),
                   max_chars=int(getattr(config, "CKG_MAX_CHARS", 800) or 800))
        hits = (res or {}).get("hits") or []
        if not hits:
            return 0
        lines = ["[项目代码检索 · 本地 CKG，仅供参考，不一定与当前问题相关]"]
        for h in hits[: int(getattr(config, "CKG_TOP_K", 5) or 5)]:
            sc = h.get("score")
            sc = f"{sc:.3f}" if isinstance(sc, (int, float)) else "?"
            loc = f"{h.get('path', '?')}:{h.get('range', '?')}"
            lines.append(f"- {loc} {h.get('name') or ''}（相似度 {sc}）")
            body = str(h.get("text") or "")[:400]
            lines.append("  " + body.replace("\n", "\n  "))
        history.append({"role": "system", "content": "\n".join(lines)})
        return 1
    except Exception as _e:                                # noqa: BLE001
        # 检索失败绝不能影响主流程（没建库、库损坏、模块缺失都走这里）
        try:
            _qnote(_e, "agent/loop:ckg_inject")
        except Exception as _e:
            _qnote(_e, "agent/loop.py:265")
        return 0


def _retire_snapshots(history, head):
    """让历史里已有的运行态快照退休，避免每轮累积。

    [2026-10-05] 快照（当前会话 / 工作目录 / 电量 / 后台任务 / 长期记忆）
    只描述「此刻」，旧的没有任何保留价值；而它此前是拼进 user 消息追加的，
    从不清理，于是历史里堆了 N 份几乎相同的副本，上下文随轮数线性膨胀。
    这里把独立成条的快照整条移除，只保留最新一份（由调用方随后追加）。
    返回退休的条数。
    """
    if not history:
        return 0
    n = 0
    keep = []
    for m in history:
        c = m.get("content")
        if (m.get("role") == "system" and isinstance(c, str)
                and c.startswith(head)):
            n += 1
            continue
        keep.append(m)
    if n:
        history[:] = keep
    return n


def _append_note(history, text, prefix):
    """追加一条系统提示，并让同类旧提示退休。

    [2026-10-05] 思考闸门 / 步数闸 / 续写 / 空输出这四类提示此前都是纯
    append：触发一次加一条，从不回收。实测一个会话里思考闸门堆了 7 条、
    合计 7000+ 字符。这类提示只对「当前这一步」有意义，旧的纯属负担 ——
    模型看到 7 条一模一样的「停止推演」不会更听话，只会更占地方。
    """
    keep = []
    for m in history:
        if (isinstance(m, dict) and m.get("role") == "user"
                and isinstance(m.get("content"), str)
                and m["content"].startswith(prefix)):
            continue
        keep.append(m)
    keep.append({"role": "user", "content": text})
    history[:] = keep


def _console_hook(event_type, data):
    """默认 hook：打印到终端。"""
    if event_type == "thinking":
        print(f"[..] {data.get('text', '')}", flush=True)
    elif event_type == "reasoning":
        print(f"{C.DIM}{data.get('text', '')}{C.RESET}", end="", flush=True)
    elif event_type == "content":
        print(f"{data.get('text', '')}", end="", flush=True)
    elif event_type == "tool_call":
        args_str = json.dumps(data.get("args", {}), ensure_ascii=False)[:100]
        print(f"\n{C.CYAN}  {data.get('name')}({args_str}){C.RESET}")
    elif event_type == "tool_result":
        # [2026-09-29] FULL_TOOL_OUTPUT=True：终端内联打印也完整输出
        _full = bool(getattr(config, "FULL_TOOL_OUTPUT", False))
        _lines = str(data.get("preview", "")).split("\n")
        _max = len(_lines) if _full else 8
        for line in _lines[:_max]:
            print(f"{C.DIM}    | {line}{C.RESET}")
    elif event_type == "error":
        print(f"\n{C.RED}  {data.get('error')}{C.RESET}")
    elif event_type == "step":
        print(f"\n{C.DIM}── 第 {data.get('n')} 步 ──{C.RESET}")


def _collect_inbox(check_inbox):
    """只取出插话文本，不改 history（便于控制消息顺序）。"""
    if not check_inbox:
        return []
    out = []
    try:
        msgs = check_inbox()
        for m in msgs or []:
            m = (m or "").strip()
            if m:
                out.append(m)
    except Exception as _e:
        _qnote(_e, "agent/loop:98")
    return out


def _append_steer(msgs, history, hook):
    """把插话追加进 history 并通知前端。返回条数。"""
    n = 0
    for m in msgs or []:
        history.append({"role": "user", "content": m})
        _emit(hook, "steer", {"text": m})
        n += 1
    return n


def _drain_inbox(check_inbox, history, hook):
    """取出并写入插话，返回有效条数。多处复用，保证不漏。"""
    return _append_steer(_collect_inbox(check_inbox), history, hook)


def _reconnect_gate(hook, ST):
    """有未完成工作时，停下来等新服务重连。

    [2026-09-30] 需求：杀死自己/重启自己之前，如果还有没干完的活，不能直接
    结束回合——要等新服务重连，接上了再继续。
    调用点有两处：每一步的工具边界、以及模型想给最终答复的时候。
    返回 None 表示「可以继续」；返回字符串表示「本回合到此为止」（直接 return）。
    """
    if ST is None or not ST.get("_pending_resume"):
        return None
    # [2026-10-13 修·审计发现] 进这道闸门时先把上一轮遗留的交棒标记清掉。
    # 它原来只被置位（下面两处）而从无复位点，副作用是**此后每一轮正常收尾都
    # 跳过 journal.finish("ok")**，残留被 boot/resume 当成"断在半路"，
    # 每次重启都会自动重跑一个早已完成的任务。标记的语义是"**这一轮**交棒了"，
    # 所以每轮开始时必须是干净的。_pending_resume 早已有同样的复位（见下），
    # 这个漏了。routes_chat 收尾处也做了同样的读取即复位，两处互补。
    ST["_handed_over"] = False
    _emit(hook, "note", {"text": "本轮任务还没做完，先等新服务重连再继续…"})
    try:
        from ..boot import resume as _rs
        _rs.spawn_retry_watchdog()
        _r = _rs.wait_for_service(timeout=120)
        if _rs.sync_progress() == "stop":
            ST["_pending_resume"] = False
            # [2026-10-01 fix] 交棒时**必须保留 journal**。
            # 之前的问题：回合收尾处无条件 journal.finish("ok")，把残留标记
            # 一起清了，新服务起来就找不到「有活没干完」，接续因此永远失败。
            # 这里挂个标记，让 routes_chat 的收尾跳过清理。
            ST["_handed_over"] = True
            _emit(hook, "note", {"text": "任务已被新服务接续，本回合到此交棒"})
            _emit(hook, "end", {"status": "handed_over"})
            return "[已交棒] 任务由新服务继续执行。"
        if not _r.get("ok"):
            # 同理：等不到重连也保留 journal，让新服务启动时能接上
            ST["_handed_over"] = True
            # [2026-10-02 fix] 必须复位 _pending_resume！
            # 原来这里漏了这一句，导致：等不到重连 -> 标记仍在 -> 下个回合
            # 边界又 wait_for_service(120s) -> 每回合卡两分钟。
            # 在 Windows 上（重启脚本根本投递不出去）这个坑 100% 触发，
            # 用户表现为「agent 一做完活我就发不了对话」。
            ST["_pending_resume"] = False
            _emit(hook, "note",
                  {"text": f"等待重连超时（{_r.get('reason')}）；"
                           "控制权交回，新服务起来后会自动续接"})
            _emit(hook, "end", {"status": "awaiting_reconnect"})
            return "[等待重连超时] 任务已落盘，新服务启动后自动续接。"
    except Exception as _e:
        _qnote(_e, "agent/loop:reconnect_gate")
    return None
