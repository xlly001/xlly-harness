"""tasks 能力：队列 + 执行器 + 通知。"""
from . import queue, worker, notifier, tools  # noqa
import sys
from ...quiet import note as _qnote

__version__ = "1.0.0"

def health():
    return {
        "name": "tasks",
        "ready": worker.is_running(),
        "worker": worker.stats(),
        "queue": queue.stats(),
    }

# 导入即启动 worker
try: worker.start()
except Exception:
    _qnote(sys.exc_info()[1], "capabilities/tasks/__init__:16")
    pass
