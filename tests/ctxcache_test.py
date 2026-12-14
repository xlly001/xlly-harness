# -*- coding: utf-8 -*-
"""内容寻址上下文缓存（`agent/ctxcache.py` + `context_cache` 工具）的离线回归。

背景（2026-11-02 · Super-agent 对齐 P0 第一步）
---------------------------------------------
上下文压缩把超长工具输出折成摘要 + `tool_out/<文件>`，原文只能凭文件名找；
同一段内容在多个会话里各存一份。本套件钉住新的「内容寻址」口径：

  1. 同内容 → 同一个 `cc:<sha256>` 引用，只落一次盘；
  2. 按引用原样取回；`limit` 截断时原文仍在盘上；
  3. 引用接受 `cc:<hash>` / 裸 hash / 缓存文件路径三种形态；
  4. 统计与按时间回收（gc）口径正确；
  5. 超过容量上限时按最近使用时间淘汰，且不淘汰刚写入的那条；
  6. 工具 `context_cache` 已注册且四个 action 可用（agent 能直接调）。

纯离线：不调模型、不写真实数据根（临时目录 + config.ROOT_DIR 替换）。
"""
import os
import re
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.agent import ctxcache as CC  # noqa: E402

FAILS = []
_ENV_KEYS = ("XLLY_CTX_CACHE_DIR", "XLLY_CTX_CACHE_MAX_MB")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _TempRoot:
    """把 config.ROOT_DIR 指到临时目录，退出时还原（含环境变量与目录）。"""

    def __enter__(self):
        self.old_root = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-ctxcache-")
        config.ROOT_DIR = self.dir
        self.old_env = {k: os.environ.get(k) for k in _ENV_KEYS}
        for k in _ENV_KEYS:
            os.environ.pop(k, None)
        return self.dir

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old_root
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


# ── 1. 存 / 取往返 ─────────────────────────────────────────
def t1_roundtrip():
    print("[1] 存/取往返（含中文与换行）")
    with _TempRoot() as root:
        text = "第一行\n第二行：结论 ✅\n" + "x" * 500
        r = CC.put(text)
        check("引用形如 cc:<64 hex>",
              r["ref"].startswith("cc:") and len(r["ref"]) == 3 + 64, r["ref"])
        check("字符/字节如实", r["chars"] == len(text) and r["bytes"] > 0,
              (r["chars"], r["bytes"]))
        check("落盘在 <数据根>/ctx-cache/<前两位>/<hash>.txt",
              os.path.isfile(r["path"]) and os.path.dirname(r["path"]).startswith(
                  os.path.join(root, "ctx-cache")), r["path"])
        got = CC.get(r["ref"])
        check("按引用原样取回", got["text"] == text and not got["truncated"])


# ── 2. 同内容去重 ─────────────────────────────────────────
def t2_dedupe():
    print("[2] 同内容只落一次盘")
    with _TempRoot():
        a = CC.put("一样的内容")
        b = CC.put("一样的内容")
        check("同一引用", a["ref"] == b["ref"], (a["ref"], b["ref"]))
        check("第二次标记 dedupe", b["dedupe"] is True and a["dedupe"] is False)
        check("只有一条", CC.stats()["entries"] == 1, CC.stats()["entries"])


# ── 3. limit 截断不伤原文 ─────────────────────────────────
def t3_limit():
    print("[3] limit 截断与原文可再取")
    with _TempRoot():
        text = "0123456789" * 100
        ref = CC.put(text)["ref"]
        got = CC.get(ref, limit=10)
        check("截断标记", got["truncated"] is True and got["chars"] == 10)
        check("截断内容正确", got["text"] == text[:10])
        check("原文仍完整", CC.get(ref)["text"] == text)


# ── 4. 引用形态兼容 ───────────────────────────────────────
def t4_ref_forms():
    print("[4] 引用解析（cc:/裸 hash/文件路径）")
    with _TempRoot():
        r = CC.put("ref-forms")
        h = CC.parse_ref(r["ref"])
        check("cc: 前缀可解析", CC.parse_ref("cc:" + h) == h)
        check("裸 hash 可解析", CC.parse_ref(h) == h)
        check("文件路径可解析", CC.parse_ref(r["path"]) == h)
        check("make_ref 与 put 一致", CC.make_ref("ref-forms") == r["ref"])
        try:
            CC.parse_ref("cc:zzz")
            check("非法引用必须报错", False)
        except ValueError:
            check("非法引用必须报错", True)


# ── 5. 取不存在的引用 ────────────────────────────────────
def t5_missing():
    print("[5] 不存在的引用")
    with _TempRoot():
        try:
            CC.get("cc:" + "0" * 64)
            check("必须 FileNotFoundError", False)
        except FileNotFoundError:
            check("必须 FileNotFoundError", True)


# ── 6. 统计 ──────────────────────────────────────────────
def t6_stats():
    print("[6] 统计口径")
    with _TempRoot():
        CC.put("a" * 100)
        CC.put("b" * 300)
        s = CC.stats()
        check("条数", s["entries"] == 2, s)
        check("字节数", s["bytes"] == 400, s["bytes"])
        check("上限默认 64MB", s["max_bytes"] == 64 * 1024 * 1024, s["max_bytes"])
        check("最旧/最新有序", 0 < s["oldest"] <= s["newest"], s)


# ── 7. 按时间回收 ────────────────────────────────────────
def t7_gc_age():
    print("[7] 按时间回收（gc）")
    with _TempRoot():
        old = CC.put("几天前的原文")
        fresh = CC.put("刚刚的原文")
        two_days_ago = time.time() - 2 * 86400
        os.utime(old["path"], (two_days_ago, two_days_ago))
        r = CC.gc(max_age_days=1)
        check("只删过期条目", r["removed"] == 1 and r["scanned"] == 2, r)
        check("新条目还在", os.path.isfile(fresh["path"]))
        check("旧条目已删", not os.path.isfile(old["path"]))


# ── 8. 容量淘汰 ──────────────────────────────────────────
def t8_capacity():
    print("[8] 容量上限按 LRU 淘汰")
    with _TempRoot():
        os.environ["XLLY_CTX_CACHE_MAX_MB"] = "0.001"   # 约 1 KB
        # 每条约 700 字节，三条必然超限
        for i in range(3):
            CC.put(("entry-%d-" % i) * 80)
        s = CC.stats()
        check("超限后被淘汰到上限以内", s["entries"] < 3, s)
        check("最新一条保留", os.path.isfile(CC.path_for(
            CC.digest(("entry-2-") * 80))))
        check("最旧一条被淘汰", not os.path.isfile(CC.path_for(
            CC.digest(("entry-0-") * 80))))


# ── 9. 工具入口 ──────────────────────────────────────────
def t9_tool():
    print("[9] 工具 context_cache 已注册且可用")
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as R
    load_builtin()
    check("已注册到 registry", "context_cache" in R.TOOL_MAP)
    check("在核心集（agent 常驻可调）", "context_cache" in R.CORE_TOOLS)
    fn = R.TOOL_MAP["context_cache"]
    with _TempRoot():
        out = fn("put", text="工具写入的原文")
        check("put 返回 [ok] 与引用", out.startswith("[ok]") and "cc:" in out, out)
        ref = out.split("ref=")[1].split()[0]
        got = fn("get", ref=ref)
        check("get 取回原文", "工具写入的原文" in got, got)
        st = fn("stats")
        check("stats 可读", st.startswith("[ok]") and "1 条" in st, st)
        ls = fn("list")
        check("list 可读", ls.startswith("[ok]") and ref.split(":")[-1][:8] in ls, ls)
        bad = fn("unknown")
        check("未知 action 报错", bad.startswith("[错误]"), bad)


# ── 10. 清理接缓存（P0-2 接线）───────────────────────────
def t10_clean_wires_cache():
    print("[10] context.clean 折叠后留 cc: 引用，原文可取回")
    from xlly_harness.agent import context as C
    with _TempRoot():
        body = ("头" * 60 + "\n" + "噪声行" * 900 + "\n根因：缓存接线\n" + "尾" * 40)
        hist = [
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "t1", "type": "function",
                 "function": {"name": "run_shell", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "t1", "content": body},
            {"role": "user", "content": "继续"},
        ]
        stats = C.clean(hist, protect_recent=1, big_limit=200)
        folded_text = str(hist[2].get("content") or "")
        m = re.search(r"cc:[0-9a-f]{64}", folded_text)
        check("折叠后带 cc: 引用", bool(m), folded_text[:120])
        check("stats.cached 计数", stats.get("cached") == 1, stats)
        if m:
            got = CC.get(m.group(0))
            check("缓存里是原文", got["text"] == body)
        # 重复 clean 不应重复追加引用
        C.clean(hist, protect_recent=1, big_limit=200)
        check("重复 clean 不重复追加",
              str(hist[2].get("content") or "").count("[原文缓存：") <= 1)


# ── 11. L2 压缩接缓存（P0-3 接线）────────────────────────
def t11_squeeze_wires_cache():
    print("[11] L2 _squeeze_old_tools 压缩后留 cc: 引用")
    from xlly_harness.agent import context as C
    with _TempRoot():
        body = "首行结论\n" + "噪声" * 2000 + "\n根因：L2 缓存\n"
        hist = [
            {"role": "system", "content": "sys"},
            {"role": "tool", "tool_call_id": "t1", "content": body},
            {"role": "user", "content": "继续"},
        ]
        st = C._squeeze_old_tools(hist, protect_recent=0)
        squeezed = str(hist[1].get("content") or "")
        m = re.search(r"cc:[0-9a-f]{64}", squeezed)
        check("压缩后带 cc: 引用", bool(m), squeezed[:120])
        check("stats.cached 计数", st.get("cached") == 1, st)
        if m:
            check("缓存里是原文", CC.get(m.group(0))["text"] == body)
        C._squeeze_old_tools(hist, protect_recent=0)
        check("重复压缩不重复追加",
              str(hist[1].get("content") or "").count("cc:") <= 1)


# ── 12. L3 模型摘要接缓存（P0-4 接线）────────────────────
def t12_compact_wires_cache():
    print("[12] compact_history 摘要前把旧区段原文落缓存（cc: 引用）")
    from xlly_harness.agent import compact as CP
    with _TempRoot():
        old_llm = CP._call_llm
        CP._call_llm = lambda msgs, tools=None: "对话摘要：旧内容已压缩"
        try:
            hist = [
                {"role": "system", "content": "S"},
                {"role": "user", "content": "第一问：根因是什么"},
                {"role": "assistant", "content": "结论：空指针"},
                {"role": "user", "content": "第二问"},
                {"role": "assistant", "content": "答复" * 50},
                {"role": "user", "content": "最近一问"},
            ]
            changed = CP.compact_history(hist, force=True)
            joined = "\n".join(str(m.get("content") or "") for m in hist)
            m = re.search(r"cc:[0-9a-f]{64}", joined)
            check("摘要确实发生", changed is True, changed)
            check("留了 cc: 引用", bool(m), joined[:200])
            if m:
                blob = CC.get(m.group(0))["text"]
                check("缓存里是被替换的旧区段",
                      "第一问" in blob and "空指针" in blob, blob[:140])
        finally:
            CP._call_llm = old_llm
            CP.clear_pins()


def main():
    print("[*] 内容寻址上下文缓存（离线）")
    t1_roundtrip()
    t2_dedupe()
    t3_limit()
    t4_ref_forms()
    t5_missing()
    t6_stats()
    t7_gc_age()
    t8_capacity()
    t9_tool()
    t10_clean_wires_cache()
    t11_squeeze_wires_cache()
    t12_compact_wires_cache()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("上下文缓存测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
