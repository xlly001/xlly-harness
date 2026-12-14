"""CoT 提取器（步骤 / 摘要 / 关键词 / 是否含绝对化措辞 / 复杂度）。

> ## ⚠️ 独立状态（2026-10-13 审计）：**全仓零调用者**
>
> 审计对 `xlly_harness` 全树 grep 过 `from ..cot` / `from .cot` / `import cot` /
> `cot.extractor` —— **零命中**（`__init__.py` 是空文件）。也就是说这套"从回复里
> 抽步骤/复杂度"的能力写了但从没接进任何链路。
>
> 特别值得注意：`complexity()` 看起来正是 `arch/xlly.py` 的 `signals()` /
> `profile`（决定"要不要上 plan/reflexion"）想要的现成判据，但那边**没有用它**，
> 而是自己算了一套信号。所以现在有两套"任务复杂度"口径，只有一套在生效。
>
> 两条出路（都不该由我拍）：① 把 `complexity()` 真正接进 `arch/xlly.py` 的路由；
> ② 连同 `cot/` 一起归档，并在文档里注明。**在定下来之前不要假设它在参与决策。**
"""
import re
NAMES = ["拆解","分解","检索","查找","执行","实现","验证","检查",
         "收敛","总结","分析","计划","方案","反思","修正"]
_RE = re.compile(r"(?:^|\n)\s*(?:[（(]?\d+[）)\.、]|[-*•])\s*(" + "|".join(NAMES) + r")\s*[：:]\s*", re.M)
def steps(text, limit=10):
    if not text: return []
    out = []
    ms = list(_RE.finditer(text))
    for i, m in enumerate(ms):
        end = ms[i+1].start() if i+1 < len(ms) else len(text)
        body = text[m.end():end].strip()
        if body:
            out.append({"name": m.group(1), "body": body[:600]})
        if len(out) >= limit: break
    return out
def summary(text, n=140):
    return re.sub(r"\s+", " ", (text or "")).strip()[:n]
_STOP = set("的了在是我你他她它和与或对为以这那有个不也就都还那么啊吧呢么".split())
def keywords(text, top=8):
    if not text: return []
    ws = re.findall(r"[\w\u4e00-\u9fff]{2,}", text.lower())
    f = {}
    for w in ws:
        if w in _STOP or len(w) < 2: continue
        f[w] = f.get(w, 0) + 1
    return [w for w, _ in sorted(f.items(), key=lambda x: -x[1])[:top]]
_ABS = re.compile(r"(肯定|一定|必然|绝对|总是|从不|永远)")
def has_absolutes(t): return bool(_ABS.search(t or ""))
def complexity(reasoning, steps_list):
    s = 0; n = len(reasoning or "")
    if n > 500: s += 2
    if n > 2000: s += 2
    if n > 5000: s += 2
    s += min(3, len(steps_list or []))
    if has_absolutes(reasoning): s += 1
    return min(10, s)
