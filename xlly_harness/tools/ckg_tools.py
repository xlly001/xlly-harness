# -*- coding: utf-8 -*-
"""CKG 工具（ckg_build / ckg_query / ckg_clear）—— 项目代码本地向量检索。

为什么工具描述要写这么细
------------------------
模型只看得到工具名 + 描述 + 参数说明。CKG 有三个容易用错的点，必须写在描述里：
  1. 检索是**语义**的（按意思找），不是 grep；要精确找字符串请用 search_file 之类；
  2. 源码**不会**上传（本地哈希嵌入），所以用户可以放心索引私有代码；
  3. build 是增量的，重复跑几乎零成本，改完代码随时可以再跑一次。

约定：成功结果以 `[ok] ` 开头，失败结果以 `[错误] ` 开头 ——
tools/registry.py 的 result_ok() 正是按前缀判定成败的（"[错误]" 在名单里）。
"""
from .. import config
from .registry import tool

# 惰性导入（[2026-11-09] 冷启动优化）：ckg 包会连带拉起向量/清洗模块，
# 实测给工具注册表冷启动加 ~14ms；三个工具没被调用前用不到。
# 局部名保持 _build/_clear/format_hits/_query 不变，调用点无需改动。
def _ckg():
    from ..ckg import build as _b
    from ..ckg import clear as _c
    from ..ckg import format_hits as _f
    from ..ckg import query as _q
    return _b, _c, _f, _q

# 索引名默认值：单项目场景下用户不该被迫先想一个名字
DEFAULT_NAME = "default"


def _enabled_note():
    """未开启时的提示尾巴。关了也能用（本地只读操作没有风险），只是不自动注入。"""
    if getattr(config, "CKG_ENABLED", False):
        return ""
    return ("\n（提示：CKG 当前是关闭状态，检索结果不会自动进上下文。"
            "要开启请在 config.toml 的 [ckg] 段写 enabled = true）")


@tool("ckg_build",
      "给项目源码建/更新本地向量索引（CKG），之后可用 ckg_query 按语义检索代码。"
      "增量执行：内容没变的文件会跳过，所以改完代码随时可以再跑一次。"
      "源码全程在本机做哈希嵌入，不会上传到任何云端。"
      "参数 path 默认当前工作目录；name 是索引名（多项目可各用一个）。",
      {"path": {"type": "string", "description": "要索引的目录，默认 .（当前工作目录）"},
       "name": {"type": "string", "description": "索引名，默认 default"},
       "force": {"type": "boolean", "description": "true 表示忽略缓存全量重建"}},
      [])
def ckg_build(path="", name=DEFAULT_NAME, force=False):
    """建库/增量更新。返回可读中文串；失败以 [错误] 开头。"""
    _build, _clear, format_hits, _query = _ckg()
    try:
        root = (path or "").strip() or getattr(config, "CKG_DIR", ".") or "."
        res = _build(root=root, name=name or DEFAULT_NAME, force=bool(force))
        if not res.get("ok"):
            return "[错误] CKG 建库失败：%s" % res.get("error", "未知原因")
        lines = [
            "[ok] CKG 索引 %s 建库完成" % res.get("name"),
            "  目录：%s" % res.get("root"),
            "  扫描 %d 个文件；本次索引 %d 个（写入 %d 块）；"
            "跳过未变 %d 个；清理已删 %d 个"
            % (res.get("files_scanned", 0), res.get("files_indexed", 0),
               res.get("chunks_indexed", 0), res.get("skipped", 0),
               res.get("deleted", 0)),
            "  索引总块数 %d，耗时 %dms" % (res.get("chunks", 0),
                                            res.get("elapsed_ms", 0)),
        ]
        if res.get("failed"):
            lines.append("  失败 %d 个：%s" % (res["failed"],
                                             "；".join(res.get("errors") or [])))
        return "\n".join(lines) + _enabled_note()
    except Exception as e:                          # noqa: BLE001
        return "[错误] CKG 建库异常：%s: %s" % (type(e).__name__, e)


@tool("ckg_query",
      "在本地代码索引（CKG）里按语义检索源码片段，返回相关函数/类/代码块及其文件与行号。"
      "适合「这个功能在哪儿实现的」「某函数怎么写的」这类问题；"
      "要精确匹配字符串请改用 grep 类工具。需先用 ckg_build 建库。"
      "检索同样是本地嵌入，查询文本不上传。",
      {"text": {"type": "string", "description": "查询文本，可以是自然语言或代码片段"},
       "name": {"type": "string", "description": "索引名，默认 default"},
       "top_k": {"type": "integer", "description": "召回条数，默认取配置 CKG_TOP_K"},
       "max_chars": {"type": "integer", "description": "返回文本的字符预算，默认取配置 CKG_MAX_CHARS"}},
      ["text"])
def ckg_query(text, name=DEFAULT_NAME, top_k=0, max_chars=0):
    """语义检索代码块。返回可读中文串；失败以 [错误] 开头。"""
    _build, _clear, format_hits, _query = _ckg()
    try:
        if not (text or "").strip():
            return "[错误] ckg_query 需要 text 参数（查询文本不能为空）"
        budget = int(max_chars or 0) or int(getattr(config, "CKG_MAX_CHARS", 800) or 800)
        res = _query(text, name=name or DEFAULT_NAME,
                     top_k=int(top_k or 0) or None, max_chars=budget)
        if res.get("error"):
            return "[错误] CKG 检索失败：%s" % res["error"]
        if res.get("note"):
            return "[ok] %s" % res["note"]
        hits = res.get("hits") or []
        if not hits:
            return ("[ok] CKG 没有命中（索引 %s）。换个说法，"
                    "或先用 ckg_build 建库。" % res.get("name"))
        head = "[ok] CKG 命中 %d 段（索引 %s，共 %d 字符）：" % (
            len(hits), res.get("name"), res.get("chars", 0))
        body = format_hits(res, indent="  ")
        detail = []
        for h in hits:
            detail.append("--- %s  [%s] %s  score=%.3f ---\n%s"
                          % (h.get("key", ""), h.get("kind", ""),
                             h.get("name", ""), h.get("score", 0.0),
                             (h.get("text") or "").strip()))
        return "\n".join([head, body, ""] + detail) + _enabled_note()
    except Exception as e:                          # noqa: BLE001
        return "[错误] CKG 检索异常：%s: %s" % (type(e).__name__, e)


@tool("ckg_clear",
      "删除一个 CKG 本地索引（向量的清单文件与向量数据）。只删可再生的索引数据，"
      "不动任何源码文件，所以不需要确认。",
      {"name": {"type": "string", "description": "索引名，默认 default"}},
      [])
def ckg_clear(name=DEFAULT_NAME):
    """清索引。返回可读中文串；失败以 [错误] 开头。"""
    _build, _clear, format_hits, _query = _ckg()
    try:
        res = _clear(name or DEFAULT_NAME)
        return ("[ok] 已清除 CKG 索引 %s：向量 %d 条，清单文件%s"
                % (res.get("name"), res.get("vectors_removed", 0),
                   "已删除" if res.get("manifest_removed") else "本就不存在"))
    except Exception as e:                          # noqa: BLE001
        return "[错误] CKG 清除失败：%s: %s" % (type(e).__name__, e)
