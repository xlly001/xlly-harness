"""文档 RAG 工具：索引、搜索、管理。"""
from .registry import tool


@tool("rag_index_file",
      "索引一个文本类文件（.md/.txt/.py 等）到知识库，之后可以语义搜索。",
      {"path": {"type": "string"}, "force": {"type": "boolean"}}, ["path"])
def _index_file(path, force=False):
    from ..memory import rag
    rag.init()
    ok, msg = rag.index_file(path, force=force)
    return ("[OK] " if ok else "[失败] ") + msg


@tool("rag_index_dir",
      "批量索引一个目录下的文件。pattern 例如 '*.md' 或 '*.py'。",
      {"path": {"type": "string"}, "pattern": {"type": "string"},
       "recursive": {"type": "boolean"}, "limit": {"type": "integer"}},
      ["path"])
def _index_dir(path, pattern="*.md", recursive=True, limit=50):
    from ..memory import rag
    rag.init()
    ok, skip, msg = rag.index_dir(path, pattern, recursive, limit)
    return msg


@tool("rag_search",
      "在已索引的文档里语义搜索，返回最相关的片段。",
      {"query": {"type": "string"}, "top_k": {"type": "integer"}}, ["query"])
def _search(query, top_k=5):
    from ..memory import rag
    rag.init()
    results = rag.search(query, top_k=top_k)
    if not results:
        return "(无匹配，或还没索引任何文档)"
    lines = []
    for s, path, idx, text in results:
        snippet = text.strip().replace("\n", " ")[:200]
        lines.append(f"[{s:.2f}] {path} #{idx}\n  {snippet}")
    return "\n\n".join(lines)


@tool("rag_list", "列出所有已索引的文档。", {}, [])
def _list():
    from ..memory import rag
    rag.init()
    docs = rag.list_docs()
    if not docs:
        return "(知识库为空)"
    lines = [f"{d[0]}  ({d[2]} 块，索引于 {d[3][:19]})" for d in docs]
    return "\n".join(lines)


@tool("rag_remove", "从知识库移除一个文档。",
      {"path": {"type": "string"}}, ["path"])
def _remove(path):
    from ..memory import rag
    n = rag.remove_doc(path)
    return f"已移除（{n} 行受影响）"


@tool("rag_clear", "清空整个知识库。", {}, [])
def _clear():
    from ..memory import rag
    rag.clear_all()
    return "知识库已清空"
