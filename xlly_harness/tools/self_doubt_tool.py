"""自我怀疑工具：防止 Agent 陷入过度思考。"""
from .registry import tool

_THINK_LIMIT_CHARS = 800
_STEP_LIMIT = 5


def _limits():
    """读预设的 self_doubt 阈值（0=不限）。"""
    try:
        from .. import config as _c
        return (int(getattr(_c, "SELF_DOUBT_THINK_CHARS", _THINK_LIMIT_CHARS) or 0),
                int(getattr(_c, "SELF_DOUBT_STEP_LIMIT", _STEP_LIMIT) or 0))
    except Exception:
        return _THINK_LIMIT_CHARS, _STEP_LIMIT


@tool("self_doubt",
      "当你发现自己反复推演、来回纠结、在同一个细节上绕圈时，"
      "调用它来强制自己停下思考，直接给出答案或询问用户。"
      "参数 thinking_text 传你当前的思考摘要，step 传当前步骤数。",
      # [2026-11-10 修·schema 空表] 描述里点名了 thinking_text / step，
      # 实现签名也真有这两个参数，但 @tool 没给 params → 发给模型的表里
      # 一个属性都没有（schema 与实现漂移，审计 C 类项超基线）。
      {"thinking_text": {"type": "string",
                         "description": "当前的思考摘要（用来判定反复推演信号）"},
       "step": {"type": "integer",
                "description": "当前已进行的步骤数（用来比对步数上限）"}},
      [])
def self_doubt(thinking_text: str = "", step: int = 0) -> str:
    import re
    txt = thinking_text or ""
    # 检测过度思考信号
    loop_signals = [
        r"(等等|wait|hmm|actually|但|不过|然而).{0,40}(等等|wait|hmm|actually)",
        r"(重新想|再想|let me reconsider|on second thought)",
        r"(纠结|犹豫|不确定该|不确定是)",
    ]
    hits = sum(1 for p in loop_signals if re.search(p, txt, re.IGNORECASE))
    char_count = len(txt)

    _tl, _sl = _limits()
    reasons = []
    if _tl and char_count > _tl:
        reasons.append(f"思考 {char_count} 字，超过 {_tl} 字阈值")
    if _sl and step > _sl:
        reasons.append(f"已进行 {step} 步，超过 {_sl} 步阈值")
    if hits >= 2:
        reasons.append("检测到反复自我推翻信号")

    if reasons:
        return (
            "[!!] 过度思考警告：" + "；".join(reasons) + "。\n"
            "立即停止推演，直接输出最终答案或向用户澄清。不要继续思考。"
        )
    return "[ok] 思考正常，可以继续，但请尽快给出最终结论。"


@tool("self_doubt_status",
      "查看当前的过度思考阈值配置。")
def self_doubt_status() -> str:
    return (f"思考字数上限: {_limits()[0] or '不限'} 字\n"
            f"单轮步数上限: {_limits()[1] or '不限'} 步\n"
            f"超过任一上限时，自动触发 self_doubt 强制收敛。")
