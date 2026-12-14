# -*- coding: utf-8 -*-
"""成本决策页生成器：数字必须能复现、口径必须写在页面里。

[2026-10-11 新增] 钉死三件事：
  1. 页面有六节（三句话/价签/历史/分档/钱花在哪/复现/口径），且**不含手写数字**；
  2. **幂等**：同一份数据重跑，除"生成时间"那一行外逐字一致（不然就是随机数在冒充实测）；
  3. 全程**不调模型**（底层 HTTP 一调就抛）。
"""
import atexit
import importlib.util
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
from _tmpclean import rmtree_report  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

SCRIPT = os.path.join(ROOT, "scripts", "xlly_cost_digest.py")
assert os.path.isfile(SCRIPT), "找不到 scripts/xlly_cost_digest.py"
spec = importlib.util.spec_from_file_location("xlly_cost_digest_mod", SCRIPT)
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def strip_time(text):
    return re.sub(r"生成时间：[^｜]+", "生成时间：X", text)


def t1_page_shape():
    print("\n[T1] 页面结构：六节都在 + 三张表 + 口径")
    data = D.load_modules()[0].default_data_dir()
    text = D.build(data, "给这个仓库加一个导出配置的小功能", max_tasks=40, max_sessions=4)
    for must in ("# 成本决策页", "## 0 三句话", "## 2 接真实历史",
                 "## 3 按任务规模分档", "## 4 钱花在哪", "## 5 怎么复现", "## 6 口径与未验证"):
        check("含 %s" % must, must in text)
    check("含『## 1 N架构价签』（数量取自注册表，不写死）",
          bool(re.search(r"## 1 \S*架构价签", text)), text[:160])
    for must in ("| 架构 | 调用 |", "| 档 | 任务 |", "| 项 | token |"):
        check("含表头 %s" % must, must in text)
    for must in ("不调模型", "质量收益不在这张表里", "估算", "复现"):
        check("口径含：%s" % must, must in text)
    check("写了自动生成（别手改）", "自动生成，别手改" in text)
    check("十一个架构都出现在价签里",
          all(("| %s |" % a) in text for a in D.load_modules()[0].ARCHS),
          [a for a in D.load_modules()[0].ARCHS if ("| %s |" % a) not in text])


def t2_idempotent():
    print("\n[T2] 幂等：同数据重跑只差「生成时间」一行")
    data = D.load_modules()[0].default_data_dir()
    a = strip_time(D.build(data, "目标", max_tasks=20, max_sessions=3))
    b = strip_time(D.build(data, "目标", max_tasks=20, max_sessions=3))
    if a != b:
        # 找出第一处不同，方便定位随机性来源
        i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
        check("两次生成逐字一致", False, "首个差异 @%d: %r vs %r" % (i, a[i:i + 60], b[i:i + 60]))
    else:
        check("两次生成逐字一致（除时间戳）", True)


def t4_fingerprint():
    """代码指纹：页面嵌了、能取回、对得上；篡改能发现（防文档漂移）。"""
    print("\n[T4] 代码指纹：嵌入 / 取回 / 一致 / 篡改被发现")
    menu = D.load_modules()[0]
    rows = [menu.measure_arch(a, "指纹用例") for a in menu.ARCHS]
    pricing = {"hit": 0.00282, "miss": 0.1408, "out": 0.5634}
    # 固定开销取**真实值**（硬编码会与页面里的指纹对不上）
    try:
        from xlly_harness.tools import ensure_loaded
        ensure_loaded()
    except Exception:                                            # noqa: BLE001
        pass
    from xlly_harness.agent import context as _C
    fixed = int(_C.fixed_overhead_chars().get("chars") or 0)
    fp1 = D.fingerprint(rows, pricing)
    fp2 = D.fingerprint(rows, pricing)
    check("指纹可重复", fp1 == fp2, fp1[:40])
    check("指纹含架构与单价", "\"archs\"" in fp1 and "\"pricing\"" in fp1, fp1[:60])
    # 关键性质：指纹**与固定开销/工具集状态无关**（踩过坑：把它放进去会产生假过期）
    check("架构一变指纹就变（守卫真的有效）",
          D.fingerprint(rows[:-1], pricing) != fp1)
    check("取不回时返回 None", D.page_fingerprint("没有标记的文本") is None)
    page = D.load_modules()[0].default_data_dir()
    text = D.build(page, "指纹用例", max_tasks=10, max_sessions=2)
    got = D.page_fingerprint(text)
    check("页面里能取回指纹且等于当前代码指纹",
          got is not None and got == D.fingerprint(rows, pricing), str(got)[:60])
    import tempfile
    tmp = tempfile.mkdtemp(prefix="digest-fp-")
    atexit.register(rmtree_report, tmp)
    bad = os.path.join(tmp, "bad.md")
    with open(bad, "w", encoding="utf-8") as f:
        f.write(text.replace('"union": [4, 4]', '"union": [9, 4]'))
    rc = D.main(["--check", "--out", bad, "--tasks", "10", "--sessions", "2"])
    check("篡改后的页面被判过期（rc=1）", rc == 1, rc)
    good = os.path.join(tmp, "good.md")
    with open(good, "w", encoding="utf-8") as f:
        f.write(D.build(page, "指纹用例", max_tasks=10, max_sessions=2))
    rc2 = D.main(["--check", "--out", good, "--tasks", "10", "--sessions", "2"])
    check("刚生成的页面判为一致（rc=0）", rc2 == 0, rc2)
    disk = os.path.join(ROOT, "docs", "cost_decision.md")
    if os.path.isfile(disk):
        with open(disk, encoding="utf-8") as f:
            dtext = f.read()
        _disk = D.page_fingerprint(dtext)
        _why = ""
        if _disk != fp1:
            _k = next((k for k in range(min(len(_disk or ""), len(fp1)))
                       if _disk[k] != fp1[k]), -1)
            _why = ("首个差异 @%d ｜ 页面=%s ｜ 当前=%s ｜ fixed=%s"
                    % (_k, str(_disk)[max(0, _k - 30):_k + 30],
                       fp1[max(0, _k - 30):_k + 30], fixed))
        check("仓库里的决策页指纹与当前代码一致（否则要重生成）", _disk == fp1,
              _why or "一致")


def t3_offline_and_output():
    print("\n[T3] 不调模型 + 写文件")
    from xlly_harness.llm import client
    orig = client._post_json

    def boom(*a, **kw):
        raise AssertionError("生成决策页不该调模型！")

    client._post_json = boom
    try:
        import tempfile
        tmp = tempfile.mkdtemp(prefix="digest-")
        atexit.register(rmtree_report, tmp)
        out = os.path.join(tmp, "cost_decision.md")
        rc = D.main(["--out", out, "--tasks", "20", "--sessions", "3"])
        check("main rc=0", rc == 0, rc)
        with open(out, encoding="utf-8") as f:
            text = f.read()
        check("文件写出来了且是决策页", text.startswith("# 成本决策页"), text[:40])
        check("文件末尾有口径节", "口径与未验证" in text)
    finally:
        client._post_json = orig


def t5_balance_render_never_blocks():
    """T5 渲染路径取余额**永不联网**（实跑踩过：每轮收尾卡最多 5 秒）。

    由来（2026-10-16）：状态栏/横幅/状态行三处原来都 `query_balance(timeout=5)`
    同步联网，而缓存 TTL 只有 5 秒 —— 网络一慢，**每轮收尾都卡**。
    现在渲染路径用 `allow_network=False`：立即返回缓存或上次真值，后台刷新。
    """
    import time
    print("\n[T5] 渲染路径取余额不阻塞（网络慢 3 秒也不卡）")
    from xlly_harness import balance as B

    _orig = B._query_balance_impl

    def _slow(timeout=3):
        time.sleep(3.0)
        return {"provider": "deepseek", "available": True, "balance": 12.34,
                "currency": "CNY", "error": None}

    B._query_balance_impl = _slow
    B._BAL_CACHE.update({"ts": 0.0, "result": None, "key": None})
    B._LAST_GOOD.update({"result": None, "ts": 0.0})
    try:
        t0 = time.perf_counter()
        r = B.query_balance(timeout=5, allow_network=False)
        dt = time.perf_counter() - t0
        check("渲染路径 3 秒慢网络下也 <0.2s 返回", dt < 0.2, "%.3fs" % dt)
        check("没取到时如实说'后台查询中'（不编数字）",
              r.get("balance") is None and "后台" in str(r.get("error")), r)
        time.sleep(3.4)
        r2 = B.query_balance(timeout=5, allow_network=False)
        check("后台刷新之后能读到真值", r2.get("balance") == 12.34, r2)
    finally:
        B._query_balance_impl = _orig
        B._BAL_CACHE.update({"ts": 0.0, "result": None, "key": None})
        B._LAST_GOOD.update({"result": None, "ts": 0.0})


if __name__ == "__main__":
    t1_page_shape()
    t4_fingerprint()
    t2_idempotent()
    t3_offline_and_output()
    t5_balance_render_never_blocks()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("成本决策页测试全部通过")
    sys.exit(0)