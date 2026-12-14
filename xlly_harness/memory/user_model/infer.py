"""偏好提取 + 纠正检测。"""
import re
from . import store
import sys
from ...quiet import note as _qnote

PREF_PATTERNS = [
    ("output", r"(不要|别|禁止)\s*(emoji|表情)", "emoji", "off"),
    ("output", r"(用|加|显示)\s*(emoji|表情)", "emoji", "on"),
    ("style", r"(简短|简洁|别啰嗦|直接说)", "length", "terse"),
    ("style", r"(详细|完整|展开|说清)", "length", "verbose"),
    ("lang", r"(用|说)\s*中文", "lang", "zh"),
    ("lang", r"(用|说)\s*英文", "lang", "en"),
    ("code", r"(代码|code)\s*(优先|先)", "priority", "code_first"),
    ("code", r"(解释|说明)\s*(优先|先)", "priority", "explain_first"),
    ("naming", r"(变量|函数|命名)\s*(用|要)\s*下划线", "style", "snake_case"),
    ("naming", r"(变量|函数|命名)\s*(用|要)\s*驼峰", "style", "camelCase"),
    ("comment", r"(注释|comment)\s*(要|用)\s*中文", "lang", "zh"),
]
CORR_PATTERNS = [
    # (正则, 错误捕获组, 正确捕获组)；0 表示该模式不提"错在哪"
    (r"(?:不是|别再|不要)\s*(.+?)\s*[，,。]\s*(?:应该|要|请)\s*(.+)", 1, 2),
    # 负向后顾：`不要用 X` 里的 `要用` 不是"建议做 X"，别把它抽成纠正
    (r"(?<![不别没])(?:应该|应该是|要用|请用)\s*(.+)", 0, 1),
    (r"(?:错了|不对).*?[，,。]\s*(?:应该|要)\s*(.+)", 0, 1),
]

def _find_prefs(text):
    if not text:
        return []
    out = []
    for domain, pat, key, val in PREF_PATTERNS:
        m = re.search(pat, text, re.I)
        if m:
            out.append((domain, key, val, m.group(0)))
    return out

def _find_corrections(text):
    """抽取 (错误, 正确)。

    [2026-11-09 修·P0] 原实现用 `m.lastindex` 取最后一组，导致
    「不是 X，应该 Y」里的 X 永远丢失（wrong 恒为 ""）—— 纠正记下来了，
    却无法据此判断哪条旧教训是错的，也就谈不上"纠正压过教训"。
    现在按每个模式显式声明错误组；同一句里被后续模式重复抽到的
    空 wrong 条目会去重，不重复入库。
    """
    if not text:
        return []
    out, seen_right = [], set()
    for pat, wg, rg in CORR_PATTERNS:
        for m in re.finditer(pat, text):
            try:
                right = (m.group(rg) or "").strip()
                wrong = (m.group(wg) or "").strip() if wg else ""
            except Exception:
                _qnote(sys.exc_info()[1], "memory/user_model/infer:corr-group")
                continue
            if not right:
                continue
            # "错在哪"去掉动词前缀：`不要用 python2` -> wrong="python2"
            wrong = re.sub(r"^(?:用|使用|走|选)\s*", "", wrong).strip()
            if not wrong and right in seen_right:
                continue
            key = (wrong[:200], right[:200])
            if key not in [(w, r) for w, r in out]:
                out.append(key)
            seen_right.add(right)
    return out


def _invalidate_for_correction(wrong, right):
    """纠正 -> 失效冲突旧教训（懒引用 growth，避免 memory 与 growth 循环导入）。"""
    try:
        from ...growth import learning_loop as _ll
        return _ll.invalidate_for_correction(wrong, right)
    except Exception:
        _qnote(sys.exc_info()[1], "memory/user_model/infer:invalidate")
        return {"invalidated": 0, "ids": [], "reason": "error"}

def learn_from_user(text, session="default"):
    prefs = _find_prefs(text)
    for d, k, v, ev in prefs:
        store.pref_add(d, k, v, evidence=ev, weight=1.0)
    corrs = _find_corrections(text)
    invalidated = []
    for wrong, right in corrs:
        store.corr_add(wrong, right)
        res = _invalidate_for_correction(wrong, right)
        if res.get("invalidated"):
            invalidated.extend(res.get("ids") or [])
    return {"prefs": len(prefs), "corrections": len(corrs),
            "invalidated": invalidated}

def learn_from_followup(prev_assistant, user_text, session="default"):
    if not user_text or not prev_assistant:
        return False
    if not re.search(r"(不是|不对|错了|我说|我是说|没让你)", user_text):
        return False
    wrong, right = prev_assistant[:150], user_text[:150]
    store.corr_add(wrong, right)
    # 上一轮助手原文就是"错误做法"：它若已被沉淀成教训，这条教训必须失效。
    _invalidate_for_correction(wrong, right)
    return True

def preference_view(domain=None):
    return store.pref_list(domain=domain, min_weight=1.0)
