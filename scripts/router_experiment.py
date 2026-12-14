"""路由最小可验证版本：只跑两个算法（2-gram Jaccard / BM25）。

用法：
  cd ~/xlly-harness && python scripts/router_experiment.py --build   # 生成测试集
  cd ~/xlly-harness && python scripts/router_experiment.py           # 跑评测

约束：零依赖、不改生产代码。
"""
import argparse
import glob
import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_SET = os.path.join(ROOT, "scripts", "router_test_set.json")
SESS_DIR = os.path.expanduser("~/.xlly_harness/sessions")

# 补充用例（sessions 抽不出足够短输入时用）
SUPPLEMENT = [
    ("查电量", "battery_status"),
    ("看天气", ""),
    ("读 config.toml", "read_file"),
    ("搜 xxx", "web_search"),
    ("截图", "screenshot"),
    ("列目录", "list_dir"),
    ("发微信", "open_app"),
    ("定时提醒", "schedule_add"),
    ("看上次对话", "list_sessions"),
    ("今天花多少钱", "balance_check"),
    ("记一下这件事", "remember"),
    ("看没做完的任务", "task_list"),
    ("打开微信", "open_app"),
    ("现在在哪个应用", "current_app"),
    ("内存还剩多少", "storage_info"),
    ("读 PDF", "pdf_read"),
    ("翻译成英文", ""),
    ("检查网络", "wifi_info"),
    ("有没有新短信", "sms_list"),
    ("打开相机", "open_app"),
    ("查位置", "get_location"),
    ("总结文件", "pdf_summary"),
    ("看进程", "top_processes"),
    ("装 xxx 包", "run_shell"),
    ("备份配置", "self_backup"),
    ("切 xxx 模式", "apply_preset"),
    ("算一下", ""),
    ("清临时文件", "run_shell"),
    ("电池温度", "battery_status"),
    ("查日程", "schedule_list"),
]

HDR = re.compile(r"^当前会话：.*?未完成任务：\S*\s*")
SYS = re.compile(r"^[（(]系统提示|^\[系统·自动续接|^\[\.\.\] 等待")


def extract_sessions(max_len=24):
    """从真实 session 里抽「短、像人说话」的用户输入。

    实测这些 session 里绝大多数是带系统头的长任务书，不是路由场景的
    单句输入，所以这里只保留去头后 <= max_len 字、且不含任务书特征的。
    """
    out = []
    for f in sorted(glob.glob(os.path.join(SESS_DIR, "*", "*.json"))):
        if f.endswith("_last_state.json"):
            continue
        try:
            msgs = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(msgs, list):
            continue
        for m in msgs:
            if not isinstance(m, dict) or m.get("role") != "user":
                continue
            c = m.get("content")
            if isinstance(c, list):
                c = " ".join(str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in c)
            c = " ".join(str(c or "").split())
            if not c or SYS.search(c):
                continue
            c = HDR.sub("", c).strip()
            if "任务：" in c or len(c) > max_len or len(c) < 2:
                continue
            if c.startswith("{") or c.startswith("["):
                continue
            out.append(c)
    return out


def build():
    real = extract_sessions()
    items = []
    seen = set()
    for q in real:
        if q in seen:
            continue
        seen.add(q)
        items.append({"text": q, "expect": "", "src": "session"})
    for q, t in SUPPLEMENT:
        if q in seen:
            continue
        seen.add(q)
        items.append({"text": q, "expect": t, "src": "supplement"})
    data = {
        "note": "expect 为空的表示没有能对应的工具（负例，不计入召回指标）",
        "from_sessions": len(real),
        "from_supplement": len(SUPPLEMENT),
        "items": items,
    }
    json.dump(data, open(TEST_SET, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("写入 %s：session %d 条 + 补充 %d 条 = %d 条"
          % (TEST_SET, len(real), len(SUPPLEMENT), len(items)))
    return data


# ── 工具语料 ──────────────────────────────────────
def load_tools():
    sys.path.insert(0, ROOT)
    import xlly_harness.tools as T
    T.load_builtin()
    from xlly_harness.tools import registry as R
    desc = {}
    for s in R.TOOLS:
        f = s.get("function", {})
        desc[f.get("name")] = (f.get("description") or "").strip()
    return [{"name": n, "desc": desc.get(n, "")} for n in sorted(R.TOOL_MAP)]


def norm(s):
    s = "".join(chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <= 0xFF5E else c for c in str(s))
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", s.lower())


def bigrams(s):
    s = norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


# ── 算法 A：字符 2-gram 加权 Jaccard（name 权重 3，desc 权重 1）──
def build_A(tools):
    bags = []
    for t in tools:
        n = bigrams(t["name"])
        d = bigrams(t["desc"])
        bag = {}
        for g in n:
            bag[g] = bag.get(g, 0) + 3
        for g in d:
            bag[g] = bag.get(g, 0) + 1
        bags.append(bag)
    return bags


def algo_A(q, bags):
    qg = bigrams(q)
    out = []
    for bag in bags:
        inter = sum(min(1, bag.get(g, 0)) for g in qg)
        union = len(qg) + len(bag) - inter
        out.append(inter / union if union else 0.0)
    return out


# ── 算法 B：BM25（name 词频加权 3 倍）──────────────
def tok(s):
    s = norm(s)
    out = list(s)
    out += [s[i:i + 2] for i in range(len(s) - 1)]
    return out


def build_B(tools):
    docs = []
    for t in tools:
        nd = tok(t["name"])
        dd = tok(t["desc"])
        tf = {}
        for w in nd:
            tf[w] = tf.get(w, 0) + 3
        for w in dd:
            tf[w] = tf.get(w, 0) + 1
        docs.append(tf)
    df = {}
    for tf in docs:
        for w in tf:
            df[w] = df.get(w, 0) + 1
    n = len(docs)
    idf = {w: math.log((n - d + 0.5) / (d + 0.5) + 1.0) for w, d in df.items()}
    avg = sum(sum(tf.values()) for tf in docs) / max(1, n)
    return docs, idf, avg


def algo_B(q, docs, idf, avg, k1=1.2, b=0.75):
    qt = {}
    for w in tok(q):
        qt[w] = qt.get(w, 0) + 1
    out = []
    for tf in docs:
        dl = sum(tf.values()) or 1
        s = 0.0
        for w, qn in qt.items():
            f = tf.get(w, 0)
            if not f:
                continue
            i = idf.get(w, 0.0)
            if i <= 0:
                continue
            s += i * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / avg))
        out.append(s)
    return out


def evaluate(name, scores_fn, items, tools, ks=(1, 3, 5)):
    names = [t["name"] for t in tools]
    valid = set(names)
    hits = {k: 0 for k in ks}
    rr = 0.0
    n = 0
    fails = []
    skipped = []
    for it in items:
        gold = it.get("expect") or ""
        if not gold:
            skipped.append(it["text"])
            continue
        if gold not in valid:
            skipped.append(it["text"] + "(工具不存在:" + gold + ")")
            continue
        n += 1
        sc = scores_fn(it["text"])
        order = sorted(range(len(names)), key=lambda i: (-sc[i], names[i]))
        top = [names[i] for i in order[:5]]
        for k in ks:
            if gold in top[:k]:
                hits[k] += 1
        rr += 1.0 / (order.index(names.index(gold)) + 1)
        if gold not in top:
            fails.append((it["text"], gold, top[:3]))
    return {"n": n, "hits": hits, "mrr": rr / n if n else 0.0,
            "fails": fails, "skipped": skipped}


def main():
    if not os.path.exists(TEST_SET):
        build()
    data = json.load(open(TEST_SET, encoding="utf-8"))
    items = data["items"]
    tools = load_tools()
    print("=" * 62)
    print("路由最小版本 · 2-gram Jaccard vs BM25")
    print("=" * 62)
    print("工具池：%d 个（name 权重 3 / desc 权重 1）" % len(tools))
    print("测试集：%d 条（session %d + 补充 %d）"
          % (len(items), data["from_sessions"], data["from_supplement"]))

    bags = build_A(tools)
    docs, idf, avg = build_B(tools)
    res = {}
    for name, fn in (("A 2-gram Jaccard", lambda q: algo_A(q, bags)),
                     ("B BM25", lambda q: algo_B(q, docs, idf, avg))):
        r = evaluate(name, fn, items, tools)
        res[name] = r
        print()
        print("── %s" % name)
        print("   样本 %d 条" % r["n"])
        for k in (1, 3, 5):
            print("   top-%d  %.1f%%   (%d/%d)"
                  % (k, r["hits"][k] / r["n"] * 100, r["hits"][k], r["n"]))
        print("   MRR    %.3f" % r["mrr"])

    print()
    print("── 负例与跳过（expect 为空或工具不存在）")
    sk = res["B BM25"]["skipped"]
    print("   %d 条：%s" % (len(sk), " / ".join(sk) if sk else "无"))

    for name, r in res.items():
        print()
        print("── 失败 case（%s，top-5 未命中）%d 条" % (name, len(r["fails"])))
        for q, gold, top in r["fails"]:
            print("   %-14s 期望 %-16s 实得 %s" % (q, gold, " > ".join(top)))

    print()
    print("=" * 62)
    best = max(res.values(), key=lambda r: r["hits"][5])
    print("最强 top-5 = %.1f%%（门禁 90%%）-> %s"
          % (best["hits"][5] / best["n"] * 100,
             "达到" if best["hits"][5] / best["n"] >= 0.9 else "未达到"))
    print("=" * 62)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--build", action="store_true")
    a = p.parse_args()
    if a.build:
        build()
    else:
        main()
