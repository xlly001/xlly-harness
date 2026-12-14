"""PDF 摘要：首尾截取 + 关键词 + 相关段落检索。"""
import re

def head_tail(t, head=2000, tail=800):
    if not t: return ""
    t = re.sub(r"\n{3,}", "\n\n", t)
    if len(t) <= head + tail: return t
    return t[:head] + "\n...\n" + t[-tail:]

_STOP = set("的了在是我你他她它和与或对为以这那有个不也就都还那么啊吧呢么".split())

def keywords(t, top=10):
    if not t: return []
    ws = re.findall(r"[\w\u4e00-\u9fff]{2,}", t.lower())
    f = {}
    for w in ws:
        if w in _STOP: continue
        f[w] = f.get(w, 0) + 1
    return [w for w, _ in sorted(f.items(), key=lambda x: -x[1])[:top]]

def brief(t, max_chars=1500):
    x = head_tail(t)
    return x[:max_chars] + "..." if len(x) > max_chars else x

def split_chunks(t, size=500, overlap=50):
    out = []; i = 0
    while i < len(t):
        out.append(t[i:i+size]); i += size - overlap
    return out

def _score(q, c):
    qs = set(re.findall(r"[\w\u4e00-\u9fff]{2,}", q.lower()))
    cs = set(re.findall(r"[\w\u4e00-\u9fff]{2,}", c.lower()))
    if not qs or not cs: return 0.0
    return len(qs & cs) / len(qs | cs)

def search(t, query, top=3):
    cs = split_chunks(t)
    sc = [(_score(query, c), c) for c in cs]
    sc.sort(key=lambda x: -x[0])
    return [c for s, c in sc[:top] if s > 0.05]
