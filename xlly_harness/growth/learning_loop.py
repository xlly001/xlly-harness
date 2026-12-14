# -*- coding: utf-8 -*-
"""学习闭环：让「记下来的经验」真的影响下一次行为。

[2026-10-09 新增] 实测到的现状（这就是"学习"没做完的地方）：
  · lessons.json 有 167 条经验（49 失败 / 71 洞见 / 37 模式 / 10 成功），hits 全是 0；
  · 全项目只有 list_lessons 工具、/self 和 web 会读它 —— agent 主循环**零注入**；
  · add_lesson 只有模型主动调 reflect_now / add_lesson 才会写；
  · reflector.bump_hit 零调用者。
  结论：经验「记」靠模型自觉、「用」完全没有 —— 记了不用，等于没记。

这里把两头接上（全本地、零额外模型调用、任何失败一律静默）：
  用：每轮开工前按用户输入召回相关经验 + 技能，作为一条 system 消息注入本轮上下文
      （旧的召回块先退休，不逐轮堆积），命中经验 hits+1 =「被带进过上下文」。
  记：回合结束后读这一轮的 trace，若确实有 >=2 处真实工具失败，自动写一条失败经验
      （按签名去重，同一个坑不重复记）。下次同类任务开工就会被召回。

以包装 run_agent 的方式接入（与 agent/kernel、memory/user_model 同一套机制），
不改主循环代码。
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from ..quiet import note as _qnote

# 召回预算：注入块不超过这么多字符（经验块 + 技能块合计）
MAX_CHARS = 700
# [2026-10-09 改·按证据收紧] 默认只召回 1 条。
# 统计学家用 167 条真实经验做 leave-one-out 复算：**P@3 = 0.333** ——
# 平均每注入 3 条只有 1 条与本次任务相关，另 2 条是无关内容（还占上下文、
# 还进 system 消息）。而 self-recall@1≈0.99 说明"最相关的那条"本来就排第一。
# 所以默认砍到 top-1，需要时可放宽：XLLY_LEARNING_TOP_K=3。
def _top_k(default: int = 1) -> int:
    try:
        v = int(os.environ.get("XLLY_LEARNING_TOP_K") or default)
        return max(1, min(5, v))
    except Exception:
        return default


RECALL_LESSONS = _top_k(1)
RECALL_SKILLS = 2
MIN_SCORE = 2               # 至少命中 2 个词才算相关，宁可不注入也不灌噪声
# [2026-10-09] 光看命中数不够：「步骤/依赖」这种词在经验库里到处都有，凑够两个
# 就能把无关经验带进来（实测「目标模式 依赖 悬空」召回了一条 TUI 双面板经验）。
# 所以要求至少命中**一个稀有词**（在库里出现率 ≤25%），并按稀有度加权排序。
RARE_DF_RATIO = 0.25
# 只命中 2 个词时门槛更高：实测「目标模式 步骤 依赖 悬空」会命中一条无关经验里的
# 「目标/模式」两个大众词（base 4.3），而同库真实相关项都在 7 以上。
MIN_BASE_TWO = 5.0
# 失败经验的近似去重阈值：同一类坑换个说法（Jaccard 相似度 >= 0.75）就不再记一条
DUP_SIMILARITY = 0.75
FAIL_SIGNALS_TO_LEARN = 2   # 一轮里至少这么多处真实工具失败才自动记经验

# ── 两个学习开关（[2026-10-10] 改：默认由配置决定，配置缺省为开）──────────
# 背景（必须读，否则会以为是"随手打开了"）：
# 2026-10-09 独立评审把这两个通道判为"证据不足或有系统偏差"而**默认关闭**，
# 当时的判据是"工具结果 preview 是否以错误前缀开头"。这个判据确实会误判 ——
# 全库有 160+ 个**成功**结果也以 `[!!]` 开头（health/diagnostics/styled 等），
# 会把成功当失败，往经验库写**编造**的失败教训，之后每轮注入。当时的"先止损"是对的。
#
# 本轮（0.28.1）修的是根因：成败真值在执行层就知道，已随 tool_result 事件落进
# trace（`agent/loop._emit` 写 `ok` 字段），learn_from_failures 现在**首选**它，
# 前缀只作为旧 trace 的兼容兜底。判据从"猜"变成"读"，两个开关才具备默认打开的前提。
#   XLLY_LEARNING_SINK=off     关闭失败自动沉淀（应急开关，仍保留）
#   XLLY_LEARNING_FEEDBACK=off 关闭按成败调权重 / 技能转正
_CFG_CACHE = {"loaded": False, "sink": True, "feedback": True}


def _truthy(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() not in ("0", "false", "no", "off", "")
    return bool(v)


def _cfg_flags():
    """从 config 读学习开关；读不到就保持默认（开，因为判据已从"猜"改成"读"）。"""
    if _CFG_CACHE["loaded"]:
        return _CFG_CACHE["sink"], _CFG_CACHE["feedback"]
    sink, feedback = True, True
    try:
        from .. import config as _cfg
        sec = ((_cfg.CFG or {}).get("learning") or {}) if isinstance(
            getattr(_cfg, "CFG", None), dict) else {}
        if sec.get("sink") is not None:
            sink = _truthy(sec.get("sink"))
        if sec.get("feedback") is not None:
            feedback = _truthy(sec.get("feedback"))
    except Exception as _e:
        _qnote(_e, "growth/learning_loop.py:91")
    _CFG_CACHE.update({"loaded": True, "sink": sink, "feedback": feedback})
    return sink, feedback


def _flag(name: str):
    """环境变量覆盖（优先级最高）；没设返回 None。显式 off 仍能一键关掉。"""
    try:
        v = str(os.environ.get(name, "")).strip().lower()
        if not v:
            return None
        return v in ("1", "on", "true", "yes", "y")
    except Exception:
        return None


_cfg_sink, _cfg_feedback = _cfg_flags()
_SINK_ENV = _flag("XLLY_LEARNING_SINK")
_FEEDBACK_ENV = _flag("XLLY_LEARNING_FEEDBACK")
FEEDBACK_ENABLED = _FEEDBACK_ENV if _FEEDBACK_ENV is not None else _cfg_feedback
SINK_ENABLED = _SINK_ENV if _SINK_ENV is not None else _cfg_sink
HEAD = "【开工提醒 · 经验库】"   # 注入块抬头；也用它识别并退休旧块

_TLS = threading.local()    # 本轮 trace id（跨 start_trace 包装传递）
_patched = False


def _tokens(text) -> set:
    """粗切词：英文/数字按词，中文按二元组。够用且零依赖。"""
    s = str(text or "").lower()
    out = set(re.findall(r"[a-z0-9_]{3,}", s))
    cjk = re.findall(r"[\u4e00-\u9fff]", s)
    out.update("".join(cjk[i:i + 2]) for i in range(len(cjk) - 1))
    return out


def _recency(created_iso, half_life_days: float = 45.0) -> float:
    """时间衰减：越新的经验越优先，但老经验不会归零（下限 0.35）。"""
    try:
        t = time.mktime(time.strptime(str(created_iso)[:19], "%Y-%m-%dT%H:%M:%S"))
    except Exception:
        return 1.0
    age = max(0.0, (time.time() - t) / 86400.0)
    return max(0.35, 0.5 ** (age / half_life_days))


def _score_lessons(qt) -> list:
    """按当前输入给经验库里每条经验打分、去重、排序，返回候选列表。

    返回 [(score, n_ov, lesson)...]，按 score 降序。任何取经验库失败 ->
    返回空列表。权重/衰减/稀有词加权逻辑与原 recall 内联实现完全一致。
    """
    picked = []
    try:
        from . import reflector
        rows = []
        for l in reflector.list_lessons(limit=200) or []:
            # [2026-11-09 增] 失效/过期经验不参与召回：错误教训不能永久污染决策。
            if not reflector.is_active(l):
                continue
            body = "%s %s" % (l.get("summary") or "", " ".join(l.get("tags") or []))
            toks = _tokens(body)
            rows.append((l, toks))
        # 词频（有多少条经验含这个词）：用来判断"这个词有没有区分度"
        df = {}
        for _l, toks in rows:
            for t in qt & toks:
                df[t] = df.get(t, 0) + 1
        n_docs = max(1, len(rows))
        rare_cut = max(1, int(n_docs * RARE_DF_RATIO))
        for l, toks in rows:
            ov = qt & toks
            n_ov = len(ov)
            if n_ov < MIN_SCORE:
                continue
            # 稀有词权重更高：1 + 2/df（孤儿/端口 比 步骤/依赖 值钱得多）
            base = sum(1.0 + 2.0 / max(1, df.get(t, 1)) for t in ov)
            if n_ov == 2 and base < MIN_BASE_TWO:      # 两个大众词凑数，不算相关
                continue
            # 至少要有一个稀有词，否则"步骤/依赖"这种大众词凑数也能混进来
            if len(rows) >= 10 and not any(df.get(t, n_docs) <= rare_cut for t in ov):
                continue
            score = base * float(l.get("weight") or 1.0) * _recency(l.get("created"))
            picked.append((score, n_ov, l))
    except Exception:
        picked = []
    picked.sort(key=lambda x: -x[0])
    return picked


_PRECOND_TAG = "前置条件："
_PRECOND_RE = re.compile(r"执行前先确认：(.+?)(?:｜|$)")


def _lesson_precondition(l) -> str:
    """从 blocked 类教训里提炼「执行前先确认什么」；没有则返回空串。

    [2026-11-07 新增·按用户口径] blocked 类教训光记一句“卡住了”没有用，下次照样卡，
    所以召回时必须变成**前置条件条目**：规划上下文里写“执行前先确认 X”，而不是
    “曾在此失败”——前者指向“先补条件”，后者指向“换个拆法”，方向相反。

    摘要优先（自编排写入时就是 `…｜执行前先确认：X｜…`），tags 里的
    `前置条件：X` 作为旧条目兼容。只认 failure：成功经验里出现同样字样不算。
    """
    if str(l.get("kind") or "") != "failure":
        return ""
    m = _PRECOND_RE.search(str(l.get("summary") or ""))
    if m:
        return m.group(1).strip()
    for t in l.get("tags") or []:
        t = str(t)
        if t.startswith(_PRECOND_TAG):
            return t[len(_PRECOND_TAG):].strip()
    return ""


def _format_lessons(picked, lessons: int = 0, preconditions: list = None):
    """把打分后的候选经验格式化成注入行；返回 (lines, ids)。

    [2026-11-07 改·按用户口径] blocked 类教训不再按“失败教训”平铺，而是提炼成
    **前置条件行**并排在最前：`执行前先确认：X`。命中条目同时追加进
    `preconditions`（自编排拿它做实际探测；回合级召回不传就不收集）。

    lines 首行是抬头 HEAD（若有命中），ids 是真正写进上下文的经验 id 列表。
    """
    kind_label = {"failure": "失败教训", "pattern": "有效模式",
                  "success": "成功做法", "insight": "洞见"}
    lines, ids, pre_lines = [], [], []
    for _score, hit, l in picked[:lessons or RECALL_LESSONS]:
        pre = _lesson_precondition(l)
        if pre:
            pre_lines.append("- [前置条件｜命中%d词] 执行前先确认：%s" % (hit, pre))
            if preconditions is not None and pre not in preconditions:
                preconditions.append(pre)
            if l.get("id"):
                ids.append(l["id"])
            continue
        body = re.sub(r"\s+", " ", str(l.get("summary") or ""))[:220]
        if not body:
            continue
        lines.append("- [%s｜命中%d词] %s"
                     % (kind_label.get(l.get("kind"), "经验"), hit, body))
        if l.get("id"):
            ids.append(l["id"])
    lines = pre_lines + lines
    if lines:
        tip = ("（下面是从经验库里自动召回的；**前置条件**不是“上次失败”，"
               "是这次动手前要先确认的条件，不满足就先补条件）"
               if pre_lines else
               "（下面是从经验库里自动召回的，动手前先看一眼，别重复踩坑）")
        lines.insert(0, HEAD + tip)
    return lines, ids


def _recall_skills(qt, skills: int = 0):
    """按当前输入召回相关技能；返回 [(技能名, 展示行)]，按相关度排序。

    任何取技能库失败 -> 空列表，并通过 _qnote 记录异常（与原 recall 一致）。
    """
    sk_raw = []                     # [(技能名, 展示行)]，按相关度排序
    try:
        from ..skills import store as _st
        rows = []
        for s in _st.list_skills() or []:
            hay = " ".join([str(s.get("name") or ""), str(s.get("description") or ""),
                            " ".join(s.get("tags") or [])])
            hit = len(qt & _tokens(hay))
            if hit < MIN_SCORE:
                continue
            rows.append((hit * (1.0 + 0.15 * int(s.get("uses") or 0)), hit, s))
        rows.sort(key=lambda x: -x[0])
        for _score, hit, s in rows[:skills or RECALL_SKILLS]:
            tag = "草稿" if str(s.get("status") or "") == "draft" else "可用"
            desc = re.sub(r"\s+", " ", str(s.get("description") or ""))[:120]
            sk_raw.append((str(s.get("name") or ""),
                           "- %s（%s，命中%d词）：%s"
                           % (s.get("name"), tag, hit, desc)))
    except Exception as _e:
        _qnote(_e, "growth/learning_loop.py:214")
    return sk_raw


def _cap_items(items, budget):
    """按预算逐行裁剪。items=[(key, line)] → (保留的行, 保留的 key)。

    key 用来精确记账"哪些真的进了上下文"（早先靠字符串前缀比对，
    截断后加了省略号就比不中，导致 skill_names 漏报）。
    """
    out, keys, used = [], [], 0
    for key, ln in items:
        need = len(ln) + 1
        if used + need > budget:
            room = budget - used - 1
            if room > 12:              # 还给得出半句话就留个省略号
                out.append(ln[:room].rstrip() + "…")
                keys.append(key)       # 名字在行首，模型仍看得见
                used += room + 1
            break
        out.append(ln)
        keys.append(key)
        used += need
    return out, keys


def recall(query, lessons: int = 0, skills: int = 0,
           max_chars: int = MAX_CHARS) -> dict:
    """按当前输入召回相关经验 + 技能。

    返回 {"text": 注入块, "lesson_ids": [...], "skill_names": [...]}。
    没有相关项时 text 为空串（不注入）。
    """
    qt = _tokens(query)
    if len(qt) < 2:
        return {"text": "", "lesson_ids": [], "skill_names": []}

    picked = _score_lessons(qt)
    lines, ids = _format_lessons(picked, lessons)
    sk_raw = _recall_skills(qt, skills)

    # ── 分段预算 ────────────────────────────────────────────────
    # [2026-10-09 修·P1] 原来是"经验块 + 技能块拼成一条再整体截到 700 字"，
    # 而 3 条经验（每条上限 220 字）+ 抬头就已 ≈744 字 → **技能段必然被切掉**
    # （实测：库里 106/167 条摘要 >206 字）。更糟的是 `skill_names` 与截断无关，
    # 照样返回并进 bump_skills → 模型没看到的技能也在记 uses、甚至被转正。
    # 现在两段各自成预算，且只把**真正写进上下文**的技能报出去。
    _les_budget = max(200, int(max_chars * 0.68))
    _sk_budget = max(100, int(max_chars * 0.30))

    les_head = [lines[0]] if (lines and lines[0].startswith(HEAD)) else []
    les_items = lines[1:] if les_head else list(lines)
    les_block, _u1 = _cap_items([(None, ln) for ln in (les_head + les_items)],
                                _les_budget)

    sk_block, sk_kept = [], []
    if sk_raw:
        _sk_head = ["【可能可用的技能】（skill_view 看全文、skill_run 直接跑；"
                    "跑成功会记进技能的 uses）"]
        _body, sk_kept = _cap_items(sk_raw, _sk_budget - len(_sk_head[0]) - 1)
        if _body:
            sk_block = _sk_head + _body
        else:
            sk_kept = []                   # 一条都没进去 → 不许记 uses

    text = "\n".join([ln for ln in (les_block + sk_block) if ln])
    if len(text) > max_chars:                      # 兜底：仍然超就硬截
        text = text[:max_chars] + "…"
    return {"text": text, "lesson_ids": ids, "skill_names": sk_kept}


def record_use(lesson_ids) -> int:
    """命中经验 hits+1（批量，只写一次盘）。"""
    if not lesson_ids:
        return 0
    try:
        from . import reflector
        return reflector.bump_hits(list(lesson_ids))
    except Exception:
        return 0


def record_outcome(lesson_ids, ok: bool) -> int:
    """把这轮结果反馈给命中的经验（调 weight）。

    [2026-10-09 新增] hits 只说明"被带进过上下文"，不说明"有没有用"。
    干净回合（0 处真实工具失败）给 +0.05、失败回合（>=2 处）给 -0.15，
    单轮证据很弱所以幅度小、靠累积；权重高的经验下次更容易被召回。
    """
    if not lesson_ids:
        return 0
    try:
        from . import reflector
        return reflector.bump_outcome(list(lesson_ids), ok)
    except Exception:
        return 0


def recall_failures(query, limit: int = 2) -> dict:
    """只召回 failure 类经验，供自编排**拆解前**参考。

    [2026-11-07 新增] 回合级召回（recall）包在 run_agent 外面，而自编排的拆解
    发生在任何 run_agent 之前，所以“上次这个目标怎么拆错的”进不了规划上下文。
    这里复用同一套打分/格式化（_score_lessons/_format_lessons），只取 failure，
    不把成功经验和洞见塞进规划；零新增存储、零额外模型调用。

    [2026-11-07 改·按用户口径] 额外返回 `preconditions`：blocked 类教训在
    text 里已经写成“执行前先确认 X”，这里再把 X 原样提出来，供自编排在拆解前
    做一次低成本实际探测（端口/路径）。没有这类条目时是空列表。

    返回 {"text": 注入块, "lesson_ids": [...], "preconditions": [...]}；
    无相关项时 text 为空串。
    """
    qt = _tokens(query)
    if len(qt) < 2:
        return {"text": "", "lesson_ids": [], "preconditions": []}
    try:
        picked = [p for p in _score_lessons(qt)
                  if str(p[2].get("kind") or "") == "failure"]
    except Exception:
        picked = []
    pres = []
    lines, ids = _format_lessons(picked, limit, pres)
    return {"text": "\n".join(lines), "lesson_ids": ids, "preconditions": pres}


def _norm_for_sim(text) -> str:
    """相似度比较前的归一化：数字（端口/行号/耗时）换成同一个符号。

    [2026-10-09] 不归一化就会漏判：同一条"端口被占用"的坑，两次端口号不同、
    句子差一个字，Jaccard 就掉到阈值以下，于是同一个坑被记两遍。
    """
    s = str(text or "").lower()
    s = re.sub(r"\d+", "#", s)
    s = re.sub(r"[^\w\u4e00-\u9fff#]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _similar(a: str, b: str) -> float:
    """两条经验正文的 Jaccard 相似度（归一化后的二元组级）。"""
    ta, tb = _tokens(_norm_for_sim(a)), _tokens(_norm_for_sim(b))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    return inter / float(len(ta | tb))


# 用户纠正里常见的"指令词"，不参与词面匹配，否则任何教训都能被它们命中
_CORR_STOP = {"不是", "不要", "别再", "应该", "应该用", "错了", "不对",
              "我说", "我是说", "没让你", "请用", "要用"}


def invalidate_for_correction(wrong, right="", limit=3) -> dict:
    """用户纠正 -> 让与之冲突的旧教训失效（纠正优先于历史经验）。

    [2026-11-09 增] 只认"错在哪"有内容的纠正（`wrong` 非空）：仅说"应该用 X"
    时无法判断哪些旧教训错了，宁可不失效，避免误伤。匹配按任务词/相似度：
      · 错误文本归一化后是教训正文的子串（最常见：用户点名某个做法）；
      · 或与教训摘要的 Jaccard 相似度 >= 0.5（错误文本本身被沉淀成过教训）；
      · 或**短语**纠正共享 >=2 个非指令词；**长段**纠正（如上一轮助手原文）
        要求词面包含率 >=0.35 且共享 >=3 词，避免长文本随手命中无关教训。
    最多失效 limit 条。返回 {"invalidated": n, "ids": [...], "reason": "..."}。
    """
    w = re.sub(r"\s+", " ", str(wrong or "")).strip()
    if not w:
        return {"invalidated": 0, "ids": [], "reason": "no-wrong-text"}
    try:
        from . import reflector
        rows = reflector.list_lessons(limit=200) or []
    except Exception as e:
        return {"invalidated": 0, "ids": [], "reason": "load-error:%s" % e}
    wn = _norm_for_sim(w)
    wt = _tokens(w) - _CORR_STOP
    matched = []
    for l in rows:
        try:
            if not reflector.is_active(l):
                continue
            summary = str(l.get("summary") or "")
            body = summary + " " + " ".join(str(t) for t in (l.get("tags") or []))
            bn = _norm_for_sim(body)
            st = _tokens(_norm_for_sim(body)) - _CORR_STOP
            inter = len(wt & st)
            if len(wn) >= 2 and wn in bn:
                matched.append(l)
            elif _similar(w, summary) >= 0.5:
                matched.append(l)
            elif inter >= 2 and len(wt) <= 12:
                matched.append(l)
            elif inter >= 3 and (inter / float(max(1, min(len(wt), len(st))))) >= 0.35:
                matched.append(l)
        except Exception:
            continue
    ids = []
    for l in matched[:max(1, int(limit))]:
        if reflector.invalidate_lesson(l.get("id"),
                                        reason="user-correction: %s" % str(right or "")[:120]):
            ids.append(l.get("id"))
    return {"invalidated": len(ids), "ids": ids,
            "reason": "" if ids else "no-match"}


def bump_skills(names, ok: bool = True, promote_after: int = 3) -> dict:
    """把结果反馈给被召回的技能：uses/fails +1，草稿攒够成功次数就转正。

    [2026-10-09 新增] auto_learn 会产出 status=draft 的技能草稿，但永远停在
    draft（没有任何东西把它们转正）；skill_run 的 bump_use 也只是记账，
    没有人据此升级状态。这里补上「被召回 + 回合干净」-> 记一次成功使用 ->
    满 promote_after 次自动转 stable。
    """
    out = {"bumped": 0, "promoted": []}
    for n in (names or []):
        try:
            from ..skills import store as _st
            _st.bump_use(str(n), ok=bool(ok))
            out["bumped"] += 1
        except Exception:
            continue
    if ok:
        try:
            from ..skills import store as _st
            for s in _st.list_skills() or []:
                if str(s.get("status") or "") != "draft":
                    continue
                if str(s.get("name")) not in set(names or []):
                    continue
                if int(s.get("uses") or 0) >= int(promote_after):
                    oks, _msg = _st.set_status(str(s["name"]), "stable")
                    if oks:
                        out["promoted"].append(str(s["name"]))
        except Exception as _e:
            _qnote(_e, "growth/learning_loop.py:344")
    return out


def _sig(kind: str, summary) -> str:
    norm = re.sub(r"\s+", " ", str(summary or "")).strip().lower()[:160]
    return hashlib.sha1(("%s|%s" % (kind, norm)).encode("utf-8")).hexdigest()[:12]


def learn_from_failures(trace_id: str = "", min_signals: int = FAIL_SIGNALS_TO_LEARN) -> dict:
    """回合结束后调用：这轮真有失败就自动记一条经验（去重）。

    判据用 tools.registry.result_ok()（项目统一的成败口径），而不是"正文里出现
    '失败'两个字" —— 后者会把正常日志里的「失败」也当失败（实测踩过这类假信号）。

    [2026-10-09 修·P0] 默认关闭（`XLLY_LEARNING_SINK=on` 才写），原因见 SINK_ENABLED
    处的说明：preview 前缀判据会把以 `[!!]` 开头的**成功**输出判成失败，写进去的是
    编造教训。关掉时本函数仍会读 trace 并返回 signals（供上层统计），只是不落盘。
    """
    try:
        from ..trace import recorder as _rec
        tid = trace_id or getattr(_TLS, "trace_id", None) or _rec.current_trace_id()
        if not tid:
            return {"learned": False, "reason": "no-trace"}
        records = _rec.load_trace(tid) or []
        if not records:
            # [2026-10-09 修·P0] 读不到记录 ≠ 干净回合。
            # `load_trace` 对不存在的 id / 跨午夜的 trace 只返回 []（不抛错），而
            # trace 按 date.today() 分目录存 —— 23:59 开始、00:0x 结束的回合
            # （/goal「不达目标不停」最容易跨零点）会被劈到两个目录，读回后半段可能为空。
            # 原来这里会走到下面返回 signals=0，`_feedback` 据此判"干净回合"给命中的
            # 经验 +0.05、技能 uses+1 —— 与 _feedback 自己的注释（"没拿到 trace 就等于
            # 没有可靠结论，不许当成干净回合奖励"）直接矛盾。缺证据就 abstain：
            # 返回里**不带 signals 键**。
            return {"learned": False, "reason": "no-records"}
    except Exception as e:
        return {"learned": False, "reason": "trace-error:%s: %s" % (type(e).__name__, e)}

    try:
        from ..tools.registry import result_ok as _ok
    except Exception:
        return {"learned": False, "reason": "no-result_ok"}

    tools, errs, user_text = [], [], ""
    _grounded = 0          # 有多少条结果带了 trace 记下的**真实** ok
    for r in records:
        if r.get("type") != "event":
            continue
        name = r.get("name")
        d = r.get("data") or {}
        if name == "user_message" and not user_text:
            user_text = str(d.get("text") or "")[:120]
        elif name == "tool_call":
            tools.append(str(d.get("name") or "?"))
        elif name == "tool_result":
            preview = str(d.get("preview") or "")
            if isinstance(d.get("ok"), bool):
                # [2026-10-10] 首选 trace 里记下的真值 —— 执行那一刻就知道成败，
                # 不必拿截断过的 preview 去猜。这正是 SINK 敢默认打开的前提。
                _grounded += 1
                _failed = not d["ok"]
            else:
                # 兜底：旧 trace 没有 ok 字段，仍按前缀判（会误判 [!!] 成功结果，
                # 所以只作为兼容路径，不作为默认依据）。
                _failed = bool(preview) and not _ok(preview)
            if _failed:
                errs.append("%s -> %s" % (d.get("name") or "?",
                                          re.sub(r"\s+", " ", preview)[:120]))
    # grounded 在任何返回路径上都要带出去：它是"这条结论有多少是真值支撑"的
    # 唯一可观测指标（0 = 全靠在猜）—— 只挂在早退分支上会让调用方拿不到。
    _base = {"signals": len(errs), "grounded": _grounded}
    if len(errs) < max(1, int(min_signals)):
        return dict(_base, learned=False, reason="signals=%d" % len(errs))

    summary = ("任务「%s」过程中 %d 处工具失败：%s"
               % (user_text[:40] or "（未记录）", len(errs), "；".join(errs[:2])))
    sig = _sig("failure", summary)
    if not SINK_ENABLED:
        # 只统计不落盘：signals 仍然带出去（上层可按需观测），但不写编造教训。
        return dict(_base, learned=False, reason="sink-disabled", sig=sig,
                    summary=summary)
    try:
        from . import reflector
        # 精确签名 + 近似去重：同一个坑换个说法不该再记一条
        for l in reflector.list_lessons(kind="failure", limit=100) or []:
            if l.get("sig") == sig or _sig("failure", l.get("summary")) == sig:
                return dict(_base, learned=False, reason="duplicate", sig=sig)
            if _similar(summary, l.get("summary") or "") >= DUP_SIMILARITY:
                return dict(_base, learned=False, reason="similar-to:%s" % l.get("id"),
                            sig=sig)
        lid = reflector.add_lesson("failure", summary,
                                   tags=sorted(set(tools))[:5], weight=1.5, sig=sig)
        return dict(_base, learned=True, id=lid, sig=sig, summary=summary)
    except Exception as e:
        return dict(_base, learned=False, reason="add-error:%s" % e)


def _inject(history, text: str) -> bool:
    """把召回块作为一条 system 消息追加；旧的同类块先退休（不逐轮堆积）。"""
    if not isinstance(history, list) or not text:
        return False
    try:
        history[:] = [m for m in history
                      if not (isinstance(m, dict)
                              and str(m.get("content") or "").startswith(HEAD))]
    except Exception as _e:
        _qnote(_e, "growth/learning_loop.py:450")
    history.append({"role": "system", "content": text})
    return True


def _wrap_start_trace() -> None:
    """记住本轮 trace id：end_trace 会把 thread-local 清掉，事后就查不到了。"""
    try:
        from ..trace import recorder as _rec
        if getattr(_rec, "_learning_wrapped", False):
            return
        _orig = _rec.start_trace

        def _start(name="turn"):
            tid = _orig(name=name)
            try:
                _TLS.trace_id = tid
            except Exception as _e:
                _qnote(_e, "growth/learning_loop.py:468")
            return tid

        _rec.start_trace = _start
        _rec._learning_wrapped = True
    except Exception as _e:
        _qnote(_e, "growth/learning_loop.py:474")


def _feedback(info: dict, outcome: dict) -> dict:
    """把本轮结果反馈给"被召回过的东西"（经验权重 / 技能 uses 与转正）。

    [2026-10-09 新增] 这才是闭环的另一半：召回只是"用"，用得好不好得回流，
    否则经验库永远不知道自己带出去的东西有用没用。
    判据用 signals（真实工具失败处数），单轮幅度都很小：
      signals == 0  -> 干净回合：经验 weight 微升、技能 uses+1（草稿可能因此转正）
      signals >= 2  -> 失败回合：经验 weight 下调
      中间（1 处）   -> 证据不足，不动

    [2026-10-09 修·P0] 默认 **关闭**（`XLLY_LEARNING_FEEDBACK=on` 才开）。
    独立评审用 1103 条真实 trace 复算过这条回路，四条硬伤：
      · 基率探测器：p0=0.742 / p2=0.099 → 期望漂移 E[Δw]=+0.0223/次召回，
        空假设（召回毫无作用）下权重也一路涨，约 90 次召回即顶到 3.0 上限 →
        排序退化为 base×recency，weight 失去区分度；
      · 无归因：一轮只产出一个 outcome，却同时加减最多 3 条经验；
      · 按结果选样：被召回集合本身由 weight 决定（内生性）；
      · 无功效：检出 δ=0.10 需 ≈300 次曝光/条，按实测曝光率≈2 万回合。
    所以先只保留"曝光记账"（hits）与召回，等有了标注集/对照再开。
    """
    if not FEEDBACK_ENABLED:
        return {"ok": None, "lessons": 0, "skills": {}, "reason": "feedback-disabled"}
    sig = int((outcome or {}).get("signals") or 0)
    if "signals" not in (outcome or {}):
        # 没拿到 trace（或读失败）就等于没有可靠结论 —— 不许当成"干净回合"去奖励
        return {"ok": None, "lessons": 0, "skills": {}}
    ids = list((info or {}).get("lesson_ids") or [])
    names = list((info or {}).get("skill_names") or [])
    out = {"ok": None, "lessons": 0, "skills": {}}
    if sig == 0:
        out["ok"] = True
        out["lessons"] = record_outcome(ids, ok=True)
        out["skills"] = bump_skills(names, ok=True)
    elif sig >= FAIL_SIGNALS_TO_LEARN:
        out["ok"] = False
        out["lessons"] = record_outcome(ids, ok=False)
        out["skills"] = bump_skills(names, ok=False)
    return out


def _emit_recall_event(query, info, trace_id) -> None:
    """把本轮召回结果写进 trace 事件流。

    [2026-11-09 增] 之前"教训有没有真的进上下文"只能靠读 history 或磁盘 hits
    判断；这里落一条 `lesson_recall` 事件（含注入与否、命中的经验 id），让
    反例验证与事后审计都能在事件流里直接看到。
    """
    if not trace_id:
        return
    try:
        from ..trace import recorder as _rec
        _rec.event("lesson_recall", {
            "query": str(query or "")[:120],
            "injected": bool((info or {}).get("text")),
            "lesson_ids": list((info or {}).get("lesson_ids") or []),
            "skill_names": list((info or {}).get("skill_names") or []),
            "chars": len(str((info or {}).get("text") or "")),
        }, trace_id=trace_id)
    except Exception as _e:
        _qnote(_e, "growth/learning_loop.py:emit-recall")


def patch() -> bool:
    """把「用」与「记」挂到 run_agent 上。返回是否装上（幂等）。"""
    global _patched
    if _patched:
        return False
    try:
        from ..agent import loop as _loop
    except Exception:
        return False
    orig = getattr(_loop, "run_agent", None)
    if not callable(orig):
        return False
    _wrap_start_trace()

    def wrapped(user_input, history, *a, **kw):
        info = {"text": "", "lesson_ids": [], "skill_names": []}
        attempted = False
        try:
            # [2026-10-25] 子 Agent（turn_context=False）不召回主回合的经验/技能：
            # 它的请求只该是「角色提示 -> 历史 -> 任务」（见 agent/loop.turn_context）。
            if _loop.turn_context_enabled():
                attempted = True
                info = recall(str(user_input or "")[:400])
                if info.get("text"):
                    if _inject(history, info["text"]):
                        record_use(info.get("lesson_ids"))
        except Exception as _e:
            _qnote(_e, "growth/learning_loop.py:539")
        before_tid = getattr(_TLS, "trace_id", None)
        result = orig(user_input, history, *a, **kw)
        # [2026-11-09 增] 回合结束后 trace 已结束，用显式 trace_id 把召回结果补记进
        # 事件流；只有本回合确实新开了 trace（id 变化）才写，避免污染上一轮。
        after_tid = getattr(_TLS, "trace_id", None)
        if attempted and after_tid and after_tid != before_tid:
            _emit_recall_event(str(user_input or "")[:400], info, after_tid)
        try:
            outcome = learn_from_failures()
        except Exception:
            # [2026-10-09 修·P0] 这里原来写 {"signals": 0} —— 把"读 trace 抛异常"
            # 伪造成"干净回合"，同样会触发假奖励。异常也是"没有结论"。
            outcome = {"learned": False, "reason": "error"}
        try:
            _feedback(info, outcome)
        except Exception as _e:
            _qnote(_e, "growth/learning_loop.py:550")
        return result

    wrapped.__name__ = getattr(orig, "__name__", "run_agent")
    wrapped.__doc__ = getattr(orig, "__doc__", None)
    _loop.run_agent = wrapped
    _patched = True
    return True