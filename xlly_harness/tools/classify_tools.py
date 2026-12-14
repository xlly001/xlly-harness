import json

try:
    from xlly_harness.tools.registry import tool
except Exception:
    def tool(f):
        return f

DEFAULT_INTENTS = {
    "命令": ["打开", "关闭", "启动", "重启", "删除", "安装", "运行", "执行", "kill", "start", "stop"],
    "查询": ["多少", "什么", "为什么", "怎么样", "是否", "查", "看看", "在哪"],
    "任务": ["帮我", "给我", "写", "做", "生成", "整理", "总结", "翻译", "重构"],
    "设置": ["设置", "配置", "改成", "换成", "开启", "关闭", "调整"],
    "闲聊": ["你好", "在吗", "谢谢", "哈哈", "晚安", "早安"],
    "情绪": ["烦", "累", "气", "开心", "难过", "焦虑"],
}


def _score(text, words):
    n = 0
    for w in words:
        if w and w in text:
            n += 1
    return n


@tool
def classify_intent(text: str) -> str:
    """按内置类别对文本分类，返回最佳类别、置信度与命中词"""
    t = (text or "").strip()
    if not t:
        return json.dumps({"category": "空", "confidence": 0.0, "hits": []}, ensure_ascii=False)
    scores = {}
    hits = {}
    for cat, words in DEFAULT_INTENTS.items():
        h = [w for w in words if w in t]
        scores[cat] = len(h)
        hits[cat] = h
    best = max(scores, key=scores.get)
    total = sum(scores.values())
    conf = round(scores[best] / total, 2) if total else 0.0
    return json.dumps({
        "category": best,
        "confidence": conf,
        "hits": hits[best],
        "all_scores": scores,
    }, ensure_ascii=False, indent=2)


@tool
def classify_text(text: str, categories: str) -> str:
    """自定义分类。categories 用逗号分隔，例如 代码,生活,学习。每个类别可用 类别:关键词1|关键词2 指定"""
    t = (text or "").strip()
    if not t:
        return "文本为空"
    cat_def = {}
    for raw in (categories or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        if ":" in raw:
            name, kws = raw.split(":", 1)
            cat_def[name.strip()] = [k.strip() for k in kws.split("|") if k.strip()]
        else:
            cat_def[raw] = []
    if not cat_def:
        return "没有有效类别"
    scores = {}
    hits = {}
    for name, kws in cat_def.items():
        h = [w for w in kws if w in t]
        scores[name] = len(h)
        hits[name] = h
    if max(scores.values()) == 0:
        scores["未分类"] = 1
        hits["未分类"] = []
    best = max(scores, key=scores.get)
    total = sum(scores.values())
    return json.dumps({
        "category": best,
        "confidence": round(scores[best] / total, 2) if total else 0.0,
        "hits": hits[best],
        "all_scores": scores,
    }, ensure_ascii=False, indent=2)
