"""对话隔离工具：开启全新对话、查看隔离状态。

配合 isolation 模块，让 agent（或 Web/接口调用方）能够：
- conversation_new：开启一个全新的隔离对话（空上下文，不动目录）；
- conversation_status：查看当前对话的隔离状态（消息数/是否全新）。
"""
from .registry import tool
from .. import isolation


@tool("conversation_new",
      "开启一个全新的隔离对话（空上下文起步），并切换为当前对话。"
      "不会覆盖同名旧对话的历史（重名自动加后缀）；不改变工作目录。"
      "可选 name 指定对话名，留空自动命名 chat-月日-时分。",
      {"name": {"type": "string"}}, [])
def _conversation_new(name=""):
    r = isolation.new_context(name=(name or "").strip() or None)
    tail = "（重名已自动加后缀）" if r.get("renamed") else ""
    return (f"已开启全新对话 {r['session']} @ {r['workspace']}"
            f"{tail}\n该对话从空上下文起步，与其它对话相互隔离。")


@tool("conversation_status",
      "查看当前对话的上下文隔离状态：消息数、是否全新、存储位置。",
      {}, [])
def _conversation_status():
    s = isolation.status()
    state = "全新上下文（无历史消息）" if s["fresh"] else f"已有 {s['messages']} 条消息"
    exists = "存在" if s["exists"] else "未创建（将被首次使用时创建）"
    return (f"对话：{s['session']} @ {s['workspace']}\n"
            f"状态：{state}\n"
            f"文件：{exists} {s['path']}\n"
            f"隔离说明：消息历史按对话独立存放，互不串话。")


@tool("context_rotate",
      "上下文占用过高时开新对话，并带上交接摘要（把当前进展带过去）。"
      "默认只在超过阈值时才动作，不传 force 不会强制开。"
      "例如：检查上下文要不要换新对话、占用太高了换个新对话继续。",
      {"threshold": {"type": "number"}, "force": {"type": "boolean"},
       "name": {"type": "string"}}, [])
def context_rotate(threshold=0.0, force=False, name=""):
    try:
        from ..agent import context as _ctx
        from .. import config as _cfg
        from ..state import STATE as _ST
    except Exception as e:
        return "[!!] 加载失败：%s" % e

    hist = _ST.get("history") or []
    try:
        th = float(threshold) or float(getattr(_cfg, "ROTATE_THRESHOLD", 0.95) or 0.95)
    except Exception:
        th = 0.95
    st = _ctx.rotation_needed(hist, th)
    if not (st["needed"] or force):
        return ("[ok] 未到轮换线：当前 %s%%，阈值 %s%%，不需要换对话"
                % (st["ratio"], st["threshold"]))

    summary = _ctx.handoff_summary(hist)
    try:
        r = _conversation_new(name or ("rotate-%s" % _cfg.ROOT_DIR))
    except Exception as e:
        return "[!!] 开新对话失败：%s" % e
    return ("[ok] 已开新对话（原占用 %s%%）\n"
            "—— 交接摘要（请带到新对话里继续）——\n%s\n"
            "—— 新对话 ———\n%s" % (st["ratio"], summary, r))
