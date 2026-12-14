"""capabilities 门面：加载 tasks/pdf/vision 并聚合状态。"""
import sys
from ..quiet import note as _qnote
__version__ = "1.0.0"

def load_all():
    """导入三个子能力，触发工具注册。"""
    loaded = {}
    for name in ("tasks", "pdf", "vision"):
        try:
            __import__(f"xlly_harness.capabilities.{name}")
            loaded[name] = "ok"
        except Exception as e:
            loaded[name] = f"err: {type(e).__name__}: {e}"
    return loaded

def health_all():
    out = {}
    for name in ("tasks", "pdf", "vision"):
        try:
            mod = __import__(f"xlly_harness.capabilities.{name}", fromlist=["health"])
            out[name] = mod.health()
        except Exception as e:
            out[name] = {"ready": False, "error": str(e)}
    return out

def list_capabilities():
    return list(health_all().keys())

# 导入即加载
try:
    load_all()
except Exception:
    _qnote(sys.exc_info()[1], "capabilities/__init__:31")
    pass
