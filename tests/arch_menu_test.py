# -*- coding: utf-8 -*-
"""架构菜单（带价格）：十一架构的"调用次数/规模/花费"菜单。

[2026-10-11 新增] 钉死的东西：
  1. 调用次数与任务字符是**桩件实测**（不是硬编码的经验值）：跑真实流水线 + 假产出；
  2. 金额是**估算**且必须落在两个区间里：上限（全价）> 现实（固定开销部分按缓存价）；
  3. 全程**不调模型**（把底层 HTTP 换成"一调就抛"的桩）；
  4. 每种架构都要能跑通（ok=True）—— 这条顺带抓出了 reflexion 桩件不合契约的问题：
     假产出回 `VERDICT: PASS` 而契约是"首行 PASS / NOT OK"，于是测试一直在跑失败路径。

运行：python tests/arch_menu_test.py
"""
import importlib.util
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

SCRIPT = os.path.join(ROOT, "scripts", "xlly_arch_menu.py")
assert os.path.isfile(SCRIPT), "找不到 scripts/xlly_arch_menu.py"
spec = importlib.util.spec_from_file_location("xlly_arch_menu_mod", SCRIPT)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def t1_call_counts():
    print("\n[T1] 调用次数（桩件实测，不是经验值）")
    got = {}
    for a in M.ARCHS:
        r = M.measure_arch(a, "给仓库加一个导出配置的小功能")
        got[a] = r
    check("十一种架构都跑通（ok=True）",
          all(r.get("ok") for r in got.values()),
          {k: (v.get("ok"), str(v.get("error"))[:40]) for k, v in got.items() if not v.get("ok")})
    check("react 最省：1 次调用、0 子 agent",
          got["react"]["n_calls"] == 1 and got["react"]["n_subagent"] == 0, got["react"])
    check("cascade 未配校验器时与 react 同规模（1 次）",
          got["cascade"]["n_calls"] == 1, got["cascade"]["n_calls"])
    check("union = SPLIT + 2 lane + MERGE = 4 次",
          got["union"]["n_calls"] == 4, got["union"]["n_calls"])
    check("debate 调子 agent 最多（4 个）", got["debate"]["n_subagent"] == 4,
          got["debate"]["n_subagent"])
    check("多调用型架构都比 react 贵（调用数更多）",
          all(got[a]["n_calls"] > got["react"]["n_calls"]
              for a in ("plan_execute", "reflexion", "debate", "union", "probe", "port")),
          {a: got[a]["n_calls"] for a in ("plan_execute", "debate", "union", "port")})
    check("每次调用都记了要送的字符（>0）",
          all(c["chars"] > 0 for a in got for c in got[a]["calls"]),
          [(a, c["chars"]) for a in got for c in got[a]["calls"] if c["chars"] <= 0][:3])


def t2_estimate_math():
    print("\n[T2] 估算：token / 上限 / 现实（且都在 estimated_* 字段）")
    rows = [{"arch": "x", "ok": True, "n_calls": 2, "n_subagent": 1, "task_chars": 1000}]
    pricing = {"hit": 1.0, "miss": 10.0, "out": 20.0}
    out = M.estimate(rows, fixed_chars=1000, pricing=pricing, chars_per_token=2.0,
                     hit_ratio=0.0)
    r = out[0]
    check("token = (固定 + 任务)/2", r["estimated_tokens"] == int((1000 * 2 + 1000) / 2.0),
          r["estimated_tokens"])
    upper = r["estimated_tokens"] / 1_000_000.0 * 10.0
    check("上限 = 全价 miss", abs(r["estimated_usd_upper"] - upper) < 1e-9, r["estimated_usd_upper"])
    check("现实 <= 上限（缓存折扣）", r["estimated_usd_real"] <= r["estimated_usd_upper"],
          (r["estimated_usd_real"], r["estimated_usd_upper"]))
    out2 = M.estimate(rows, 1000, pricing, 2.0, hit_ratio=1.0)
    check("命中率 100% 时现实估算更低",
          out2[0]["estimated_usd_real"] < r["estimated_usd_real"],
          (out2[0]["estimated_usd_real"], r["estimated_usd_real"]))
    check("字段名带 estimated_ 前缀（不与实测混）",
          all(k.startswith("estimated_") for k in r if k not in
              ("arch", "ok", "n_calls", "n_subagent", "task_chars", "calls", "parallel",
               "concurrency")), sorted(r))


def t3_render_and_json():
    print("\n[T3] 渲染与 JSON：九行都在、口径写清楚")
    buf, old = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        rc = M.main([])
    finally:
        sys.stdout = old
    txt = buf.getvalue()
    check("rc=0", rc == 0, rc)
    for a in M.ARCHS:
        check("菜单里有 %s" % a, a in txt)
    for must in ("架构菜单", "实测固定开销", "真实单价", "上限$", "现实估$", "口径提醒",
                 "不调模型" if "不调模型" in txt else "桩件实测"):
        check("菜单含：%s" % must, must in txt)
    check("没有 [!!] 标（十一种都跑通）", "[!!]" not in txt, txt[txt.find("[!!]") - 60:][:80]
          if "[!!]" in txt else "")
    buf2 = io.StringIO()
    sys.stdout = buf2
    try:
        M.main(["--json"])
    finally:
        sys.stdout = old
    data = json.loads(buf2.getvalue())
    check("--json 结构齐全",
          set(data) >= {"goal", "fixed_chars", "pricing", "rows"}
          and len(data["rows"]) == len(M.ARCHS),
          sorted(data))


def t5_history_tasks():
    """历史任务抽取：只取 user、上下文按**发送上限**截断（口径别算错一倍）。"""
    import json as _json
    import tempfile
    import shutil
    print("\n[T5] 历史任务抽取：只取 user + 上下文按发送上限截断")
    d = tempfile.mkdtemp(prefix="menu-hist-")
    try:
        os.makedirs(os.path.join(d, "sessions"), exist_ok=True)
        msgs = [{"role": "system", "content": "系统" * 50},
                {"role": "user", "content": "第一问" * 10},
                {"role": "assistant", "content": "答" * 100},
                {"role": "tool", "content": "工具输出" * 200},
                {"role": "user", "content": "第二问" * 10}]
        with open(os.path.join(d, "sessions", "chat-a.json"), "w", encoding="utf-8") as f:
            _json.dump(msgs, f, ensure_ascii=False)
        from xlly_harness import config
        old_budget = getattr(config, "MAX_CONTEXT_CHARS", 200000)
        try:
            config.MAX_CONTEXT_CHARS = 500          # 故意设小，验证截断
            tasks = M.history_tasks(d, 0, 5, 10)
        finally:
            config.MAX_CONTEXT_CHARS = old_budget
        check("只取 user 消息（2 条）", len(tasks) == 2, len(tasks))
        check("第一条上下文只有 system", tasks[0]["ctx_chars"] == len("系统" * 50),
              tasks[0]["ctx_chars"])
        check("第二条上下文 = 前面所有消息之和",
              tasks[1]["ctx_chars"] == len("系统" * 50) + len("第一问" * 10)
              + len("答" * 100) + len("工具输出" * 200), tasks[1]["ctx_chars"])
        check("发送量被 MAX_CONTEXT_CHARS 截断", tasks[1]["ctx_chars_sent"] == 500,
              tasks[1]["ctx_chars_sent"])
        check("任务文本长度记下了", tasks[0]["chars"] == len("第一问" * 10),
              tasks[0]["chars"])
        empty = tempfile.mkdtemp(prefix="menu-empty-")
        check("没有会话目录时不炸", M.history_tasks(empty, 0, 5, 10) == [])
        shutil.rmtree(empty, ignore_errors=True)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def t6_history_estimate():
    """历史估算：多 agent 的代价主要是"同一份前缀被读 N 遍"。"""
    print("\n[T6] 历史估算：前缀被读 N 遍 -> 倍数由调用数决定")
    tasks = [{"chars": 200, "ctx_chars": 100000, "ctx_chars_sent": 100000},
             {"chars": 200, "ctx_chars": 60000, "ctx_chars_sent": 60000}]
    rows = [{"arch": "react", "ok": True, "n_calls": 1, "n_subagent": 0, "task_chars": 100},
            {"arch": "union", "ok": True, "n_calls": 4, "n_subagent": 4, "task_chars": 400}]
    pricing = {"hit": 0.00282, "miss": 0.1408, "out": 0.5634}
    out = M.estimate_history(tasks, rows, fixed_chars=1000, pricing=pricing,
                             chars_per_token=2.0)
    by = {r["arch"]: r for r in out}
    check("react 的倍数 = 1", by["react"]["ratio_vs_react"] == 1.0, by["react"])
    check("union 倍数 > 3（4 次调用）", by["union"]["ratio_vs_react"] >= 3,
          by["union"]["ratio_vs_react"])
    check("前缀部分占大头（>70%）",
          by["union"]["estimated_usd_prefix_part"] / by["union"]["estimated_usd_total"] > 0.7,
          (by["union"]["estimated_usd_prefix_part"], by["union"]["estimated_usd_total"]))
    check("前缀成本随调用数近似线性（union ≈ 4x react）",
          abs(by["union"]["estimated_usd_prefix_part"]
              / by["react"]["estimated_usd_prefix_part"] - 4.0) < 0.05,
          (by["union"]["estimated_usd_prefix_part"], by["react"]["estimated_usd_prefix_part"]))
    check("合计 = 每任务 × 任务数（同一口径）",
          abs(by["react"]["estimated_usd_total"]
              - by["react"]["estimated_usd_per_task"] * len(tasks)) < 1e-3,
          (by["react"]["estimated_usd_total"], by["react"]["estimated_usd_per_task"]))
    txt = M.render_history(out, tasks, 1000, pricing, 2.0, "X:/data")
    for must in ("接真实历史", "样本", "原始历史", "真正会发出的", "前缀部分", "口径与假设"):
        check("渲染含：%s" % must, must in txt)
    check("渲染含 9→2 行架构（这里 2 行）", "react" in txt and "union" in txt)


def t7_buckets():
    """按任务规模分档：分档归属、每档倍数≈调用数、成本构成随规模变。"""
    print("\n[T7] 分档视图：分档正确 + 倍数≈调用数 + 构成随规模变")
    check("小档归属", M.bucket_of(1000) == "小", M.bucket_of(1000))
    check("分档线边界（等于分档线归下一档）",
          M.bucket_of(20000) == "中" and M.bucket_of(100000) == "大",
          (M.bucket_of(20000), M.bucket_of(100000)))
    # 三个任务的**任务文本都正常**（200 字符），只有上下文规模不同
    tasks = [{"chars": 200, "ctx_chars": 5000, "ctx_chars_sent": 5000},
             {"chars": 200, "ctx_chars": 50000, "ctx_chars_sent": 50000},
             {"chars": 200, "ctx_chars": 200000, "ctx_chars_sent": 200000}]
    rows = [{"arch": "react", "ok": True, "n_calls": 1, "task_chars": 100},
            {"arch": "union", "ok": True, "n_calls": 4, "task_chars": 400}]
    pricing = {"hit": 0.00282, "miss": 0.1408, "out": 0.5634}
    buckets = M.estimate_by_bucket(tasks, rows, fixed_chars=58000, pricing=pricing)
    names = [b["bucket"] for b in buckets]
    check("三档都出现", names == ["小", "中", "大"], names)
    for b in buckets:
        u = b["rows"]["union"]["ratio"]
        check("%s 档 union 倍数≈4" % b["bucket"], 3.5 <= u <= 4.5, u)
    small, _, large = buckets
    check("小档固定开销占前缀更高",
          small["fixed_share"] > large["fixed_share"],
          (small["fixed_share"], large["fixed_share"]))
    check("大档每任务更贵", large["rows"]["react"]["usd_per_task"]
          > small["rows"]["react"]["usd_per_task"] * 2,
          (large["rows"]["react"]["usd_per_task"], small["rows"]["react"]["usd_per_task"]))
    # 真规律（真数据里出现过 14 万字符 user 输入）：任务文本本身极大时，
    # 全价 miss 的任务文本压过缓存前缀的差异 -> 架构倍数塌向 1
    huge = [{"chars": 200000, "ctx_chars": 200000, "ctx_chars_sent": 200000}]
    hb = M.estimate_by_bucket(huge, rows, fixed_chars=58000, pricing=pricing)
    check("超大任务文本时倍数塌向 1（<2）", hb[0]["rows"]["union"]["ratio"] < 2,
          hb[0]["rows"]["union"]["ratio"])
    txt = M.render_buckets(buckets, 58000, pricing, 2.0)
    for must in ("按任务规模分档", "固定开销占前缀", "成本构成", "倍数 ≈ 调用数",
                 "该优化什么", "不含质量"):
        check("渲染含：%s" % must, must in txt)
    check("没有残留错误结论（各档都差不多）", "各档都差不多" not in txt)


def t8_data_dir_autodetect():
    """数据目录自动找：$XLLY_DATA 优先；手机侧 ~/.xlly_harness 也认（跨设备）。"""
    import tempfile
    import shutil
    print("\n[T8] 数据目录自动找（PC 与手机布局都认）")
    tmp = tempfile.mkdtemp(prefix="menu-data-")
    try:
        os.makedirs(os.path.join(tmp, "sessions"), exist_ok=True)
        old = os.environ.get("XLLY_DATA")
        os.environ["XLLY_DATA"] = tmp
        try:
            check("XLLY_DATA 优先", M.default_data_dir() == tmp, M.default_data_dir())
        finally:
            if old is None:
                os.environ.pop("XLLY_DATA", None)
            else:
                os.environ["XLLY_DATA"] = old
        found = M.default_data_dir()
        check("没有环境变量时也能找到一个存在的数据目录（或给出候选）",
              isinstance(found, str) and bool(found), found)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t4_offline():
    print("\n[T4] 全程不调模型（底层 HTTP 一调就抛）")
    from xlly_harness.llm import client
    orig = client._post_json

    def boom(*a, **kw):
        raise AssertionError("菜单不该调模型！")

    client._post_json = boom
    try:
        r = M.measure_arch("union", "目标")
        check("measure_arch 不碰 HTTP", r.get("n_calls") == 4, r.get("n_calls"))
        buf, old = io.StringIO(), sys.stdout
        sys.stdout = buf
        try:
            rc = M.main(["--arch", "debate"])
        finally:
            sys.stdout = old
        check("main 也不碰 HTTP", rc == 0, rc)
    finally:
        client._post_json = orig


if __name__ == "__main__":
    t1_call_counts()
    t2_estimate_math()
    t3_render_and_json()
    t5_history_tasks()
    t6_history_estimate()
    t7_buckets()
    t8_data_dir_autodetect()
    t4_offline()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("架构菜单测试全部通过")
    sys.exit(0)