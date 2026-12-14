"""Agent 内核 v0.26.0：结构化思考 + 失败重试 + 自我反思。

[2026-10-04 修] 这里原先在 import 时就调用 auto_patch()，而它唯一的导入点是
agent/loop.py 顶部（`from . import kernel`）—— 那一刻 loop 模块只初始化到一半：

  - planner.patch 找 loop._stream_with_hook（定义在第 1098 行）-> 取不到，
    直接 return，静默 no-op
  - reflect.patch 读 loop.run_agent（定义在第 495 行）-> AttributeError，
    被 except 静默吞掉
  - 只有 retry.patch 装上了（loop.py 第 14 行已导入 execute_tools）

于是这一层「结构化思考 + 重试 + 反思」实际只有重试那一半挂着，而重试又因为
note_fail 从未被调用而永不触发 —— 整层等于没接上，且没有任何报错。

现在改为：import 时不再自动打补丁，由 agent/loop.py **在文件末尾**（所有被
patch 的目标都已定义之后）显式调用 auto_patch()。
"""
from . import planner, retry, reflect


def auto_patch():
    """按依赖顺序打补丁，返回实际生效的模块名列表（便于自检与日志）。"""
    done = []
    for mod in (planner, retry, reflect):
        try:
            mod.patch()
        except Exception:
            continue
        if getattr(mod, "_patched", False):
            done.append(mod.__name__.rsplit(".", 1)[-1])
    return done

