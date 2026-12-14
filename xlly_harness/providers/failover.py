"""链缓存。config 变了就重建。

> ## ⚠️ 已退役（2026-10-13 审计）：这是**第二份**链缓存实现，全仓零导入
>
> 活的实现在 `llm/client.py` 的 `_chain()` / `reload_chain()`（`config.apply()`
> 调的就是它）。本文件不留任何调用者，而且比活的那份**少一道过滤**：
> `llm/client.py` 会 `[s for s in build_chain(cfg) if s.get("base_url")]`，
> 这里直接 `FailoverChain(build_chain(config.CFG))` —— 配置没加载好时
> （`config.CFG == {}`）会构造出一条 **base_url 为空**的链。
>
> 之所以保留文件不删：本机磁盘不支持硬链接、`write` 建不了新文件，删除要由主人
> 在能跑命令的机器上做。**不要再往这里加功能、更不要把它接回调用链** ——
> 要改链缓存，改 `llm/client.py`。
"""
from .chain import FailoverChain, build_chain
from .. import config

_chain = None
_sig = None


def get_chain():
    global _chain, _sig
    sig = (config.CFG.get("provider"),
           config.CFG.get("providers", {}).get("chain"),
           config.BASE_URL,
           config.API_KEY)
    if _chain is None or _sig != sig:
        _chain = FailoverChain(build_chain(config.CFG))
        _sig = sig
    return _chain


def reset():
    global _chain, _sig
    _chain = None
    _sig = None
