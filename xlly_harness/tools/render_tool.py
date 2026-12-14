"""渲染工具：让 agent 用统一的图形化输出。"""
from .registry import tool

#: render 工具支持的全部类型（单一事实源）。
#: 系统提示词的【输出渲染】段必须覆盖这些类型 —— 否则模型不知道能用，
#: 而 `tests/render_shape_robustness_test.py` 会锁住「提示词类型 ⊇ 这里」。
RENDER_TYPES = frozenset("""
h1 h2 h3 kv table bullet numbered progress bar spark tree panel big logo
step ok warn err info
""".split())


@tool("render",
      "输出图形化内容。type 可选: h1/h2/h3（标题）、kv（键值对）、table（表格）、"
      "bullet（无序列表）、numbered（有序列表）、progress（进度条）、"
      "bar（柱状图）、spark（迷你曲线）、tree（树状图）、panel（圆角面板）、"
      "big（大字）、logo（ASCII art）、step（步骤分隔）、"
      "ok/warn/err/info（状态行）。"
      "data 参数按类型传：h1/h2/h3/ok/warn/err/info 传字符串；"
      "kv/tree/bar 传字典；table 传 {headers:[...], rows:[[...]]}；"
      "bullet/numbered/panel 传列表；progress 传 {cur,total,label}；"
      "spark 传数字列表；big 传字符串；step 传 {n,total,elapsed}。",
      {"type": {"type": "string"}, "data": {"type": "object"}},
      ["type", "data"])
def render(type: str, data=None):
    try:
        from ..cli import render as R
    except Exception as e:
        return f"[错误] 无法加载 render 模块：{e}"

    t = (type or "").strip().lower()
    try:
        if t in ("h1", "h2", "h3"):
            getattr(R, t)(str(data))
        elif t == "kv":
            R.kv(data if isinstance(data, dict) else dict(data))
        elif t == "table":
            if isinstance(data, dict):
                R.table(data.get("headers", []), data.get("rows", []))
            else:
                R.table(data[0], data[1])
        elif t in ("bullet", "numbered"):
            getattr(R, t)(data if isinstance(data, list) else [str(data)])
        elif t == "progress":
            d = data if isinstance(data, dict) else {}
            R.progress(d.get("cur", 0), d.get("total", 100), label=d.get("label", ""))
        elif t == "bar":
            R.bar_chart(data if isinstance(data, dict) else dict(data))
        elif t == "spark":
            R.sparkline(data if isinstance(data, list) else [])
        elif t == "tree":
            R.tree(data if isinstance(data, dict) else {})
        elif t == "panel":
            if isinstance(data, dict):
                R.panel(data.get("title", ""), data.get("lines", []))
            else:
                R.panel("", data if isinstance(data, list) else [str(data)])
        elif t == "big":
            R.big_text(str(data))
        elif t == "logo":
            R.logo(str(data))
        elif t == "step":
            d = data if isinstance(data, dict) else {}
            R.step_bar(d.get("n", 0), d.get("total"), d.get("elapsed"))
        elif t == "ok":
            R.success(str(data))
        elif t == "warn":
            R.warn(str(data))
        elif t == "err":
            R.error(str(data))
        elif t == "info":
            R.info(str(data))
        else:
            return f"[错误] 未知类型：{t}"
        return f"[ok] 已渲染 {t}"
    except Exception as e:
        return f"[错误] 渲染失败：{e}"
