"""日志 API。"""
from .. import logger
from ..i18n import t as _ti18n


def logs_recent(limit=100, level=None, tag=None):
    return {
        "logs": logger.query(level=level, tag=tag, limit=limit),
        "stats": logger.stats(),
    }


def logs_stats():
    return logger.stats()


def logs_files():
    return {"files": logger.list_files()}


def logs_set_level(payload):
    lvl = (payload.get("level") or "").upper()
    if logger.set_level(lvl):
        return {"ok": True, "level": lvl}
    return {"error": _ti18n("logs.err.invalid_level", level=lvl)}, 400


def logs_clear():
    logger.clear_buffer()
    return {"ok": True}
