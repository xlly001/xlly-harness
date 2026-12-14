"""常识库工具：让 agent 自己查"基本不会变"的稳定事实。

用途（都来自实跑踩坑）：编码与行尾、路径与数据根、原子写与"失败必须说出口"、
子进程引号、git 嵌套仓库、便携 Python 环境、跨平台差异、工具选择。

为什么需要它：这些事实**每次换会话/换人都会重踩**，而它们又稳定到可以背下来；
放在知识库里查一次，比在几十份留档里翻要快得多。
"""
from .registry import tool


@tool("common_knowledge",
      "查 agent 常识库：编码/行尾、路径与数据根、原子写与失败可见、子进程引号、"
      "git 嵌套仓库、便携 Python、跨平台差异等**基本不会变**的事实。"
      "不确定某类硬规则时（比如批处理该用什么编码、能不能写死 ~ 路径）先查它。"
      "query 传关键词，例如「引号」「编码」「数据根」「原子写」。",
      {"query": {"type": "string"}}, ["query"])
def common_knowledge(query: str) -> str:
    from ..knowledge import common as K
    got = K.search(query, limit=6)
    if not got:
        topics = "、".join("%s(%d)" % (t, n) for t, n in K.topics().items())
        return ("[常识库] 没有匹配「%s」的条目。现有主题：%s。"
                "也可以直接说清你想知道什么，我按主题帮你找。" % (query, topics))
    out = ["[常识库] 匹配「%s」：%d 条" % (query, len(got))]
    for f in got:
        out.append("")
        out.append("· [%s] %s" % (f["topic"], f["id"]))
        out.append("  " + f["text"])
    return "\n".join(out)
