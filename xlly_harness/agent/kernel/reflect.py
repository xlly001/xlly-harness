"""自我反思：一轮结束若产出「值得记住」的结论，就记一条情节记忆。

[2026-10-04 修] 原实现除了「补丁打不上」（见 kernel/__init__.py 的说明），
还有一处参数错误：它调用

    execute("episode_remember", {"content": ..., "importance": 5}, _trusted=True)

但 tools/memory_tools.py:97 的 episode_remember 必填参数是 **summary**（没有
content），importance 的取值范围是 **0.0~1.0**。而 _trusted=True 会跳过
registry.execute 里的必填参数检查（registry.py:375 起，参数校验在
`if not _trusted` 分支内），于是直接落到函数上 -> TypeError ->
被 execute 的 try/except 收成 "[工具异常]"，而本文件又不检查返回值，
所以是**彻底静默**的：钩子跑了、钱花了、什么都没记下。

修法：参数名改 summary、importance 落到区间内，并把返回值看一眼（失败时
用 quiet.note 留痕，不再静默）。
"""
import re
import sys

from ...quiet import note as _qnote

_patched = False
_ABS = re.compile(r"(肯定|一定|必然|绝对)")
_SUCCESS = re.compile(r"(完成|修复|实现|生成|重构)")
# [2026-11-07 修] 否定框架：旧实现只搜“完成/修复”这些词本身，
# “未完成/没有完成/还没修复/修复失败”都会被当成成功写进情节记忆，污染沉淀。
# 这里要求成功词既不能落在否定词 6 字窗口内，也不能后接失败补语。
_NEG = re.compile(
    r"(?:未|没|没有|没能|未能|尚未|并未|无法|不能|不会|不曾"
    r"|不肯定|不一定|不绝对|不必然)")
_FAIL_AFTER = re.compile(r"^(?:失败|不了|不成|未果|没有成功|没成功|错了)")

# importance 的合法区间是 0.0~1.0（见 episode_remember 的 schema）
_REFLECT_IMPORTANCE = 0.7
_SUMMARY_LIMIT = 200


def _affirmed(pattern, text):
    """pattern 的命中里至少有一处不在否定框架内，才算“做成过”。"""
    for m in pattern.finditer(text):
        if _NEG.search(text[max(0, m.start() - 6):m.start()]):
            continue
        if _FAIL_AFTER.match(text[m.end():]):
            continue
        return True
    return False


def worth_reflect(result):
    if not isinstance(result, str):
        return False
    if len(result) < 200:
        return False
    return _affirmed(_ABS, result) or _affirmed(_SUCCESS, result)


def remember(summary, importance=None) -> bool:
    """把一条结论写进情节记忆。返回是否真的写成。

    [2026-10-11 新增·多架构] 架构层（arch/reflexion）要"复用 kernel/reflect"
    的沉淀语义：同一套 episode_remember 契约（summary + importance ∈ 0.0~1.0）
    与同一套"看一眼返回值"的规矩。原来这段逻辑只长在 patch() 的闭包里，
    外面要用只能照抄一份 —— 现在抽成公开函数，patch() 也改调它（行为不变）。
    """
    text = str(summary or "").strip()
    if not text:
        return False
    imp = _REFLECT_IMPORTANCE if importance is None else float(importance)
    imp = max(0.0, min(1.0, imp))
    try:
        from ...tools.registry import execute, result_ok
        # 内核自己的记账，不是外部指令，_trusted 跳过权限闸门
        out = execute("episode_remember",
                      {"summary": text[:_SUMMARY_LIMIT], "importance": imp},
                      _trusted=True)
        if not result_ok(out):
            _qnote(RuntimeError("反思记忆写入失败：%s" % out),
                   "agent/kernel/reflect:remember")
            return False
        return True
    except Exception:
        _qnote(sys.exc_info()[1], "agent/kernel/reflect:remember")
        return False


def patch():
    global _patched
    if _patched:
        return
    try:
        from .. import loop
        orig = getattr(loop, "run_agent", None)
        if not orig:
            return

        def wrapped(*a, **kw):
            r = orig(*a, **kw)
            if worth_reflect(r):
                # [2026-10-11] 改走公开函数 remember()：与架构层共用同一份实现，
                # 不在这里再抄一份 episode_remember 调用（行为不变）。
                remember(r)
            return r

        loop.run_agent = wrapped
        _patched = True
    except Exception:
        _qnote(sys.exc_info()[1], "agent/kernel/reflect:patch")
