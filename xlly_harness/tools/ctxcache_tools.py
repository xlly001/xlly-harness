# -*- coding: utf-8 -*-
"""上下文缓存工具：让 agent 自己把原文移出上下文、按引用取回。

一个入口带全部动作（同 `agents_lang` 的口径）：schema 小、常驻核心集，
模型不用先 `find_tools` 解锁。底层是 `agent/ctxcache.py` 的内容寻址存储。
"""
from .registry import tool

_PARAM = {
    "action": {"type": "string",
               "enum": ["put", "get", "stats", "gc", "list"],
               "description": "put=存原文拿引用；get=按引用取回；stats=看容量；"
                              "gc=回收；list=看最近条目"},
    "text": {"type": "string", "description": "put 时的原文（其它动作忽略）"},
    "ref": {"type": "string",
            "description": "get 时的引用，形如 cc:<hash>（也接受裸 hash 或缓存文件路径）"},
    "limit": {"type": "integer",
              "description": "get 时最多返回多少字符（0=全部）；list 时最多几条"},
    "days": {"type": "integer",
             "description": "gc 时只删超过多少天没用的条目（0=只按容量回收）"},
}


@tool("context_cache",
      "内容寻址上下文缓存：把长原文存成 cc:<hash> 引用，需要时原样取回。"
      "用于把上下文里放不下的原文移出去（只留引用），或取回之前折叠的原文。"
      "action=put/get/stats/gc/list。",
      _PARAM, ["action"], timeout=30)
def _context_cache(action, text="", ref="", limit=0, days=0):
    from ..agent import ctxcache

    act = str(action or "").strip().lower()
    try:
        if act == "put":
            if not str(text or ""):
                return "[错误] put 需要非空 text"
            r = ctxcache.put(str(text))
            note = "已有同内容，复用" if r["dedupe"] else "已写入"
            extra = "；顺带淘汰 %d 条旧条目" % r["evicted"] if r.get("evicted") else ""
            return ("[ok] %s：ref=%s\n  字符 %d / 字节 %d%s"
                    % (note, r["ref"], r["chars"], r["bytes"], extra))
        if act == "get":
            if not str(ref or ""):
                return "[错误] get 需要 ref"
            r = ctxcache.get(str(ref), limit=int(limit or 0))
            head = "[ok] %s（共 %d 字符" % (r["ref"], r["chars"])
            if r["truncated"]:
                head += "，按 limit=%d 截断；完整原文仍在缓存，limit=0 可取回" % int(limit)
            head += "）"
            return head + "\n" + r["text"]
        if act == "stats":
            s = ctxcache.stats()
            return ("[ok] 上下文缓存：%d 条 / %d 字节（上限 %d，占用 %.1f%%）\n"
                    "  目录：%s\n  最旧：%s  最新：%s"
                    % (s["entries"], s["bytes"], s["max_bytes"], s["ratio"],
                       s["root"], _ts(s["oldest"]), _ts(s["newest"])))
        if act == "gc":
            r = ctxcache.gc(max_age_days=int(days or 0))
            return ("[ok] 回收完成：扫描 %d 条，删除 %d 条%s"
                    % (r["scanned"], r["removed"],
                       "，释放 %d 字节" % r["freed"] if r["freed"] else ""))
        if act == "list":
            rows = ctxcache.list_entries(limit=int(limit or 20))
            if not rows:
                return "(缓存为空)"
            lines = ["[ok] 最近 %d 条：" % len(rows)]
            for it in rows:
                lines.append("  %s  %d 字节  %s"
                             % (it["ref"], it["bytes"], _ts(it["mtime"])))
            return "\n".join(lines)
        return ("[错误] 未知 action：%s（可选 put/get/stats/gc/list）" % action)
    except FileNotFoundError as e:
        return "[错误] " + str(e)
    except ValueError as e:
        return "[错误] " + str(e)
    except Exception as e:                                   # noqa: BLE001
        return "[异常] context_cache: %s: %s" % (type(e).__name__, e)


def _ts(sec):
    if not sec:
        return "-"
    import time
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(sec))
