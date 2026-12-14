"""上下文压缩：保留最近对话 + 摘要早期历史（工具记录单独摘要）。

[0.28 增强]
-----------
1. **触发口径**：原来只看消息条数（COMPACT_THRESHOLD）。现在以「字符占用
   是否超过 `context.budget_chars()` × 0.85」为主判据——需求要的
   是「按量自动摘要，而不是把历史直接丢掉」，条数只作为兜底。
   [2026-10-31] 分母统一走 `budget_chars()`（不再读写死的 `MAX_CONTEXT_CHARS`），
   预算按模型窗口推导后这里自动跟着变。
2. **噪声过滤**：摘要前先经 agent/noise_filter 洗掉进度条/分隔线/连续重复行。
   既省 token，也让摘要聚焦结论而不是复述进度。
3. **关键结论钉住（pins）**：摘要 prompt 里写「请保留结论」只是**期望**；
   pin 是**机制**——把命中结论特征的句子抽出来单独存，每次压缩都重新注入
   一条 [任务关键结论] 系统消息，任何一轮压缩都不会把它丢掉。
"""
from .. import config

from . import noise_filter as _noise


# ── [0.28] 任务关键结论（跨压缩保留）──────────────────────────────
_PINS = []          # list[str]，按加入顺序

#: 命中这些词的句子视为「结论」，值得钉住（纯规则，不调模型）
_PIN_HINTS = ("结论", "因此", "所以", "根因", "原因是", "已修复", "已解决",
              "决定", "方案是", "关键", "注意", "务必", "不要", "必须",
              "禁止", "以后", "约定")


def add_pin(text):
    """手动钉住一条结论。返回 True 表示新增（重复的不再存）。"""
    t = str(text or "").strip()
    if not t or t in _PINS:
        return False
    _PINS.append(t)
    _trim_pins()
    return True


def pins():
    """当前钉住的关键结论（副本）。"""
    return list(_PINS)


def clear_pins():
    """清空（换任务/新会话时用）。"""
    _PINS.clear()


# ── [2026-11-03 压缩可观测] 运行态统计（进程级；状态路由/TUI/WebUI 共用）──
_STATS = {"compactions": 0, "fact_compensated": 0,
          "last_saved_chars": 0, "last_ts": 0.0}


def stats():
    """压缩统计：次数 / 补回事实条数 / 最近一次节省字符 / 时间 / 钉住数。"""
    out = dict(_STATS)
    out["pins"] = len(_PINS)
    return out


def reset_stats():
    """测试/换会话用：清统计（pins 另由 clear_pins 管理）。"""
    for k in ("compactions", "fact_compensated", "last_saved_chars"):
        _STATS[k] = 0
    _STATS["last_ts"] = 0.0


#: 上一次跑回合时的会话名 —— 用来识别"换了会话"。
_PIN_SESSION = {"name": None}


def pins_session_guard(session) -> bool:
    """会话变了就把钉子清掉；返回是否真的清过。

    [2026-10-16 修·真缺陷] 由来：`clear_pins()` 的注释写着"换任务/新会话时用"，
    但**全仓没有任何调用者** —— 而 `_PINS` 是**进程级全局**，于是：

      · CLI 里换会话/换任务后，上一个任务钉住的结论仍然在；
      · 下一次压缩时，它们会以 **`[任务关键结论 · 禁止丢弃]`** 的身份
        注入到**新任务**的历史里（见 `compact_history` 的注入点）——
        既是给模型的错误指令，又每次白花 token。

    为什么不直接在"切会话"的各个入口调 `clear_pins()`：入口太多
    （CLI `/new` `/switch` `/ws`、Web 的 `/v1/switch`、队列、批处理、子 agent），
    漏一个就复发。这里盯住**唯一事实源**（会话名），由 `run_agent` 在回合开头调一次，
    一处覆盖全部入口（与同文件 `reap_orphans` 那个守卫同思路）。
    """
    name = str(session or "")
    changed = _PIN_SESSION["name"] not in (None, name)
    if changed:
        clear_pins()
        # [2026-11-03 压缩可观测] 换会话时统计也清零：状态里的「已压缩 N 次」
        # 是**当前会话**的口径，不把上个会话的累计带过去（与 pins 同理）。
        reset_stats()
    _PIN_SESSION["name"] = name
    return changed


def _pin_max():
    try:
        return max(1, int(getattr(config, "CONTEXT_PIN_MAX", 20) or 20))
    except Exception:                                   # noqa: BLE001
        return 20


def _trim_pins():
    """超出上限时丢最旧的——新的结论通常更贴近当前任务。"""
    mx = _pin_max()
    while len(_PINS) > mx:
        _PINS.pop(0)


def _extract_conclusions(msgs):
    """从早期历史里抽出「值得钉住」的句子（纯规则）。"""
    found = []
    for m in msgs or []:
        if not isinstance(m, dict):
            continue
        if m.get("role") not in ("assistant", "user"):
            continue
        text = str(m.get("content") or "")
        if not text:
            continue
        for raw in text.splitlines():
            line = raw.strip(" \t-*#>")
            # 太短的是碎片，太长的是正文；结论通常是一句话。
            if not (6 <= len(line) <= 160):
                continue
            if any(h in line for h in _PIN_HINTS):
                if line not in found:
                    found.append(line)
        if len(found) >= _pin_max():
            break
    return found


#: 触发摘要的占用比例。
#: [2026-10-16 用户决定·砍掉治理] 原来读 `config.CONTEXT_SUMMARY_RATIO` —— 那个旋钮
#: 随治理层一起删掉了（压缩不需要"允许/比例"这类开关）。这里留成本地常量，
#: 行为不变，但不再是一个"看起来能配、其实没人用"的假旋钮。
TRIGGER_RATIO = 0.85


def _over_trigger(history):
    """占用是否到了「该摘要」的量（字符口径，稳妥且不依赖私有函数）。

    [2026-10-31 修·分母漂移] 原来直接读 `config.MAX_CONTEXT_CHARS`（写死的默认值）。
    预算改成「按模型窗口推导」后（见 `context.budget_chars()`），这里若继续读
    常量，摘要会在真实预算的 30% 处就触发 —— 又是「两个分母」的老毛病。
    统一走 `budget_chars()`，与治理日志、状态栏、`/params` 同源。
    """
    try:
        from . import context as _ctx
        budget = int(_ctx.budget_chars() or 0)
        return _ctx.total_chars(history) >= budget * TRIGGER_RATIO
    except Exception:                                   # noqa: BLE001
        return False


def _call_llm(messages, tools=None):
    try:
        from ..llm.client import simple_chat
        return simple_chat(messages, max_tokens=1200, tools=tools) or ""
    except Exception as e:
        return f"(摘要失败：{e})"


def _replay_tools():
    """压缩回放要带的工具 schema（与会话请求同一份，否则前缀不命中）。

    真实请求的 tools 由 llm/client 自动取自 `registry.get_tools()`，而 lean 的
    「首次算定即冻结」保证同一进程内这份 schema 逐字节不变 —— 所以这里再取一次，
    拿到的是同一份。取不到就返回 None，走无工具的回放（可能不命中，但不会坏）。
    """
    try:
        from ..tools.registry import get_tools
        return get_tools(None) or None
    except Exception:                                   # noqa: BLE001
        return None


def _summarize_dialog(msgs):
    text = []
    for m in msgs:
        role = m.get("role")
        if role == "user":
            # [0.28] 先洗噪音再截断：进度条/分隔线/重复行对摘要毫无价值
            c = _noise.filter_text(str(m.get("content", "")))[0][:300]
            text.append(f"用户: {c}")
        elif role == "assistant":
            c = _noise.filter_text((m.get("content") or "").strip())[0].strip()
            if c:
                text.append(f"助手: {c[:300]}")
    if not text:
        return ""
    return _call_llm([
        {"role": "system", "content":
         "把下面的对话压缩成要点摘要，中文，200 字内。"
         "保留用户要求、agent 的结论、关键事实。"},
        {"role": "user", "content": "\n".join(text)},
    ])


def _summarize_tools(msgs):
    """工具调用历史：少量直接列，多了才调模型摘要。"""
    lines = []
    for m in msgs:
        if m.get("role") == "assistant" and m.get("tool_calls"):
            for tc in m["tool_calls"]:
                fn = tc.get("function", {})
                name = fn.get("name", "?")
                args = (fn.get("arguments") or "")[:100]
                lines.append(f"- 调用 {name}({args})")
        elif m.get("role") == "tool":
            # [0.28] 工具结果是最脏的一块（进度条、重复刷屏都在这里）。
            # 先过滤噪音，再压成一行，避免摘要模型去复述进度。
            c = _noise.filter_text(str(m.get("content", "")))[0]
            c = c[:150].replace("\n", " ")
            lines.append(f"  结果: {c}")
    if not lines:
        return ""
    if len(lines) <= 10:
        return "\n".join(lines)
    return _call_llm([
        {"role": "system", "content":
         "把下面的工具调用历史压缩成要点清单，中文，"
         "保留：调用了哪些工具、关键结论、是否成功。300 字内。"},
        {"role": "user", "content": "\n".join(lines)},
    ])


# ── [2026-10-30 省 token] 热前缀回放摘要 ─────────────────────────────
# 由来（对照 DeepSeek Harness 的 compaction-basic）：
# 原来压缩是**另起一次干净请求** —— 把旧段拼成「用户: … / 助手: …」文本，
# 再配一条自己的 system 指令。那条请求的**前缀与会话请求完全不同**，所以
# 提供方的上下文缓存一条都用不上，整段旧历史按全价重读；而且 dialog 与
# tools 各发一次，同一段历史被付费读了两遍。
# DSH 的做法是：把会话自己的 system 提示与旧段消息**原样回放**当第一条，
# 指令追加在最后 —— 前缀与会话上一次请求逐字节一致，缓存直接命中，
# 只有「指令 + 摘要输出」是增量。这里照做，并把两次调用合并成一次。
# 代价与边界：回放比原来「拼文本」的请求体更大，**只有前缀命中时才划算**；
# 不支持缓存的 provider（如 ollama 本地）收益为零、成本略增。要退回旧行为：
# config.toml 写 [agent] context_summary_replay_prefix = false。
_COMPACT_INSTRUCTION = (
    "以上是本会话的早期历史（不要继续对话，也不要回答其中的任何问题）。"
    "请把这段历史压缩成两部分，严格按下面两个标记输出：\n"
    "[对话摘要]\n"
    "（200 字内：用户的要求、已经达成的结论、关键事实。没有就留空）\n"
    "[工具清单]\n"
    "（300 字内：调用了哪些工具、关键结论、是否成功。没有就留空）"
)


def _replay_enabled():
    try:
        return bool(getattr(config, "CONTEXT_SUMMARY_REPLAY_PREFIX", True))
    except Exception:                                   # noqa: BLE001
        return True


def _replayable(sys_msg, old_msgs):
    """把「原 system + 旧段消息」整理成可原样发送的消息数组。

    返回 (messages, "") 或 (None, 不可回放的原因)。

    必须做的一件事：**工具调用配对**。assistant 带 tool_calls 时，后面必须紧跟
    对应的 tool 结果；边界切在中间的半截发送出去会被服务端判 400。这里只保留
    到最后一个完整配对为止，宁可比 old 段少几条，也不能发一个坏请求。
    """
    if not isinstance(sys_msg, dict) or sys_msg.get("role") != "system":
        return None, "缺少 system 消息"
    out = [dict(sys_msg)]
    pending = set()
    for m in old_msgs or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "tool":
            tcid = m.get("tool_call_id")
            if pending and tcid not in pending:
                # 这条工具结果对不上任何未闭合调用：边界已坏，到此为止
                break
            pending.discard(tcid)
            out.append({k: v for k, v in m.items() if not str(k).startswith("_")})
            continue
        if role == "assistant":
            calls = m.get("tool_calls") or []
            if pending:
                # 上一个 assistant 的调用还没回结果就来了新消息：截断到它之前
                break
            keep = {k: v for k, v in m.items() if not str(k).startswith("_")}
            # [2026-10-30] 与真实请求对齐：llm/client._sanitize_messages 会把
            # 「既不是最后一条、也不带 tool_calls」的 assistant 的 reasoning 剥掉。
            # old 段在真实请求里都属于历史，所以这里也剥 —— 否则回放出来的
            # token 序列与真实前缀差一个 reasoning 块，缓存仍然不命中。
            if not calls:
                keep.pop("reasoning_content", None)
            out.append(keep)
            for tc in calls:
                if isinstance(tc, dict) and tc.get("id"):
                    pending.add(tc["id"])
            continue
        if pending:
            break
        if role in ("user", "system"):
            out.append({k: v for k, v in m.items() if not str(k).startswith("_")})
    if pending:
        return None, "尾部工具调用没有结果"
    if len(out) < 3:
        return None, "可回放的消息太少"
    return out, ""


def _split_summary(text):
    """拆出「对话摘要 / 工具清单」两段；没有标记就把整体当对话摘要。"""
    t = str(text or "").strip()
    if not t:
        return "", ""
    if "[工具清单]" in t:
        a, b = t.split("[工具清单]", 1)
        a = a.replace("[对话摘要]", "").strip()
        return a, b.strip()
    return t.replace("[对话摘要]", "").strip(), ""


def _summarize_old(old_msgs, sys_msg):
    """压缩旧段：优先走热前缀回放（一次调用），不可行/失败时退回旧的两步。

    返回 (对话摘要, 工具清单)。两步回退路径与 0.28 的行为逐字一致。
    """
    if _replay_enabled():
        msgs, _why = _replayable(sys_msg, old_msgs)
        if msgs is not None:
            payload = msgs + [{"role": "user", "content": _COMPACT_INSTRUCTION}]
            try:
                out = _call_llm(payload, tools=_replay_tools())
            except TypeError:
                # 兼容只吃 messages 的签名（测试 monkeypatch / 老实现）
                out = _call_llm(payload)
            if out and not str(out).startswith("(摘要失败"):
                d, t = _split_summary(out)
                if d or t:
                    return d, t
    # 回退：原来是「先把旧段拼成干净文本、再各调一次」——保留原样，别让摘要
    # 在缓存不可用 / 回放失败时整个失效。
    return _summarize_dialog(old_msgs), _summarize_tools(old_msgs)


def _extract_directives(msgs):
    """提取用户明确说过的长期指令，不用 API，纯关键词。"""
    keywords = ["记住", "不要", "永远", "总是", "以后", "重要",
                "必须", "禁止", "别再"]
    out = []
    for m in msgs:
        if m.get("role") != "user":
            continue
        c = str(m.get("content", ""))
        if any(k in c for k in keywords):
            out.append(f"- {c[:200]}")
    return "\n".join(out)


def _find_recent_start(history):
    """从尾部往前找最近一条 user 消息作为保留起点，避免 tool 结果孤立。"""
    for i in range(len(history) - 1, 0, -1):
        if history[i].get("role") == "user":
            return i
    return -1


def _cache_old(old_msgs) -> str:
    """把被摘要替换掉的旧区段原文存进内容寻址缓存，返回 `cc:<hash>`。

    [2026-11-03 P0-4] 模型摘要是**整段替换**：旧消息被摘要取代后原文就没了。
    落缓存后上下文里留一条引用，模型可用 `context_cache get` 原样取回。
    失败只留痕，绝不让摘要本身失败。
    """
    try:
        import json
        from . import ctxcache
        blob = json.dumps(old_msgs, ensure_ascii=False, separators=(",", ":"))
        return ctxcache.put(blob)["ref"]
    except Exception as e:                                   # noqa: BLE001
        try:
            from ..quiet import note as _qnote
            _qnote(e, "compact._cache_old")
        except Exception:                                    # noqa: BLE001
            pass
        return ""


def compact_history(history, force=False):
    # [0.28] 双条件：占用超阈值（主）或条数超阈值（辅）。
    # 原来只判条数，于是「历史很少但每条都很长」时不会摘要，只能丢内容。
    if not force:
        if not _over_trigger(history) \
                and len(history) <= config.COMPACT_THRESHOLD:
            return False
    if len(history) <= 2:
        return False

    sys_msg = history[0]
    recent_start = _find_recent_start(history)
    if recent_start <= 1:
        return False
    # [0.28] 原来这里还有一道 `len(history) <= KEEP_RECENT + 2` 的闸门，
    # 它按**总条数**判断，导致「条数少但每条极长」的历史永远进不到摘要 ——
    # 而那正是最该摘要的情形（条数少不代表占用低）。改为按**待摘要的旧区段**
    # 判断：旧区段本身不足 2 条才跳过（没有旧内容可摘要）。
    if not force and len(history[1:recent_start]) < 2:
        return False

    recent = history[recent_start:]
    old = history[1:recent_start]
    if not old:
        return False

    # [2026-11-03 P0-4] 摘要前先把旧区段原文落内容寻址缓存（留 cc: 引用）。
    _old_ref = _cache_old(old)
    # [2026-11-03 压缩可观测] 记压缩前后字符数（用于「最近节省」统计）
    try:
        from . import context as _ctx_m
        _before_chars = int(_ctx_m.total_chars(old) or 0)
    except Exception:                                        # noqa: BLE001
        _before_chars = 0

    # [2026-10-30 省 token] 一次调用 + 热前缀回放（见 _summarize_old）；
    # 回放不可用时自动退回「拼文本 + 两次调用」的旧路径。
    dialog_sum, tool_sum = _summarize_old(old, sys_msg)
    directives = _extract_directives(old)

    # [2026-11-03 压缩事实守卫] 摘要可能漏掉可校验事实（文件路径/异常类名）；
    # 不静默丢：检测到丢失就补进摘要，并留一条 note 便于诊断。
    _fact_n = 0
    try:
        from . import compact_guard as _cg
        _facts = _cg.extract_facts(old)
        if _facts:
            _v = _cg.verify("%s\n%s" % (dialog_sum or "", tool_sum or ""), _facts)
            if _v["lost"]:
                dialog_sum, _fact_n = _cg.compensate(dialog_sum, _v["lost"])
                try:
                    from ..quiet import note as _qnote
                    _qnote(RuntimeError("压缩遗漏 %d 条事实，已补回" % _fact_n),
                           "compact.fact_guard")
                except Exception:                            # noqa: BLE001
                    pass
    except Exception as _e:                                   # noqa: BLE001
        try:
            from ..quiet import note as _qnote
            _qnote(_e, "compact.fact_guard")
        except Exception:                                    # noqa: BLE001
            pass

    # [0.28] 关键结论钉住：把历史里命中结论特征的句子收进 _PINS，
    # 之后每轮压缩都会重新注入。这是"机制"而不是"期望"。
    for _c in _extract_conclusions(old):
        add_pin(_c)

    new_sys = [sys_msg]
    if dialog_sum:
        new_sys.append({"role": "system",
                        "content": f"[历史对话摘要]\n{dialog_sum}"})
    if tool_sum:
        new_sys.append({"role": "system",
                        "content": f"[已执行的工具及结果]\n{tool_sum}"})
    if directives:
        new_sys.append({"role": "system",
                        "content": f"[用户明确指令 · 必须遵守]\n{directives}"})
    if _PINS:
        # [0.28] 钉住的结论单独一条，且放在最近对话之前：
        # 它不参与后续压缩，是「永不丢弃」的那部分。
        new_sys.append({"role": "system",
                        "content": "[任务关键结论 · 禁止丢弃]\n"
                                   + "\n".join(f"- {p}" for p in _PINS)})
    if _old_ref:
        # [2026-11-03 P0-4] 摘要替换掉的旧区段已落内容寻址缓存，这里只留引用。
        new_sys.append({"role": "system",
                        "content": "[被摘要的旧对话原文] %s（context_cache get 可取回）"
                                   % _old_ref})

    history[:] = new_sys + list(recent)
    # [2026-11-03 压缩可观测] 记一次成功压缩 + 补回事实数 + 最近节省字符
    try:
        import time as _time
        from . import context as _ctx_m2
        _after_chars = int(_ctx_m2.total_chars(new_sys) or 0)
        _STATS["compactions"] = int(_STATS.get("compactions") or 0) + 1
        _STATS["fact_compensated"] = (int(_STATS.get("fact_compensated") or 0)
                                      + int(_fact_n or 0))
        _STATS["last_saved_chars"] = max(0, _before_chars - _after_chars)
        _STATS["last_ts"] = round(_time.time(), 3)
    except Exception:                                        # noqa: BLE001
        pass
    return True
