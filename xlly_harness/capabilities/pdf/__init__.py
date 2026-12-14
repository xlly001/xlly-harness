"""pdf 能力：读取 + 摘要 + 检索。"""
from . import reader, summarizer, tools  # noqa

__version__ = "1.0.0"

def health():
    return {
        "name": "pdf",
        "ready": reader.best_engine() is not None,
        "engine": reader.best_engine(),
    }
