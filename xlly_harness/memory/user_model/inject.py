"""组装注入文本 + 插入 history。"""
from . import profile, context, infer, store
import sys
from ...quiet import note as _qnote

def build(session="default", min_conf=0.4, max_chars=1200):
    parts = []
    pf = profile.summary(min_conf=min_conf)
    if pf["stack"] or pf["env"] or pf["style"] or pf["lang"]:
        line = ["【用户画像】"]
        if pf["lang"]:
            line.append(f"语言：{'中文' if pf['lang']=='zh' else '英文'}")
        if pf["stack"]:
            line.append("技术栈：" + "、".join(f"{x['name']}({x['conf']})" for x in pf["stack"]))
        if pf["env"]:
            line.append("环境：" + "、".join(f"{k}={v}" for k, v in pf["env"].items()))
        if pf["style"]:
            line.append("风格：" + "、".join(f"{x['name']}({x['conf']})" for x in pf["style"]))
        parts.append("\n".join(line))

    prefs = infer.preference_view()
    if prefs:
        line = ["【用户偏好】"]
        for d, k, v, w in prefs[:10]:
            line.append(f"- [{d}] {k} = {v}（权重 {w:.1f}）")
        parts.append("\n".join(line))

    corrs = store.corr_list(limit=6)
    if corrs:
        line = ["【历史纠正（请避免重复）】"]
        for wrong, right, _ in corrs:
            line.append(f"- 错误：{wrong[:60]} → 正确：{right[:60]}")
        parts.append("\n".join(line))

    focus = context.current_focus(session)
    mood = context.mood_trend(session)
    recent = context.recent(session, limit=2)
    if focus or mood or recent:
        line = ["【当前语境】"]
        if focus:
            line.append(f"任务焦点：{focus}")
        if mood:
            line.append(f"用户情绪：{mood}")
        tools = []
        for r in recent:
            try:
                tools += (r.get("tools") or [])
            except Exception:
                _qnote(sys.exc_info()[1], "memory/user_model/inject:46")
                pass
        if tools:
            line.append("近期工具：" + ", ".join(dict.fromkeys(tools))[:120])
        parts.append("\n".join(line))

    if not parts:
        return ""
    text = "\n\n".join(parts)
    text += "\n\n（以上为长期记忆，与事实冲突时以用户当下指令为准）"
    return text[:max_chars]

def inject_into(history, text):
    """把长期记忆块插到 history 的**末尾**。

    [2026-10-04 修] 原实现是「插到最后一条 user 消息之后」。但调用方
    （user_model 的 run_agent 补丁）是在 run_agent **之前**执行，而本轮的
    用户消息是 run_agent 自己 append 的（agent/loop.py:595）—— 也就是说
    history 里最后那条 user 其实是**上一轮**的。于是记忆块被插进对话中段：

        [... user(N-1), system(长期记忆), assistant(N-1), user(N)]

    两个后果：
      1) 与本项目刻意维护的前缀缓存冲突（loop.py:585-595 专门为此把易变
         快照塞进 user 角色而不是系统提示）；
      2) 每轮多一段，且读起来像是上一轮的内容。
    改为插到末尾：前面整段前缀不动，记忆块紧挨着本轮用户消息。

    幂等：若 history 里已有**完全相同**的块就不再插，避免历史无限膨胀
    （记忆内容本身变化很慢，这样既去重又不折腾前缀）。
    """
    if not text or not isinstance(history, list):
        return False
    # [2026-10-05 修复] 原实现只在「与已有块**完全相同**」时才跳过，
    # 但记忆内容每轮都在变（近期工具 / 任务焦点 / 情绪 / 画像置信度），
    # `m.get("content") == text` 几乎永不成立 —— 幂等形同虚设，于是每轮
    # 都追加一条，历史里堆了 N 份几乎相同的画像块（实测一个会话里 8 条，
    # 每条 430~630 字符）。改为「旧块退休，只留最新一份」：块本身只描述
    # 此刻，旧的对模型没有价值，最新的已经带了全部信息。
    _HEADS = ("【用户画像】", "【用户偏好】", "【历史纠正", "【当前语境】")
    keep = []
    retired = 0
    for m in history:
        if isinstance(m, dict) and m.get("role") == "system":
            c = m.get("content")
            if isinstance(c, str) and c.startswith(_HEADS):
                retired += 1
                continue
        keep.append(m)
    if retired:
        history[:] = keep
    history.append({"role": "system", "content": text})
    return True
