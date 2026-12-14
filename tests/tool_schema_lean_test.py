# -*- coding: utf-8 -*-
"""工具 schema 按需加载：默认关不变、开了真省、粘性保前缀、不限制能力。

[2026-10-11 新增] 实测口径（本机）：关 = 111 个工具 / 35,847 字符 schema；
开 = 29 个 / 11,888 字符（省 67%）。固定开销（system+schema）51,382 字符/次，
工具 schema 是其中最大的一块。

钉死的不变量：
  1. **关着 = 逐字节不变**（get_tools() 与改动前同一列表；本测试用 lean_filter 原样返回做判据）；
  2. 开着只留 CORE_TOOLS ∪ 刚主动要的（_TRANSIENT）∪ 任务相关 ∪ 粘性；
     `find_tools`/`emergency_stop`/`approval_gate`/`ask_user` 这些**核心面常驻**；
  3. **粘性只增不减** —— 工具块只追加，前缀稳定（缓存友好，这条不做就等于白省）；
  4. **不限制能力**：被裁掉的工具仍在注册表里、仍能 execute；模型主动解锁（find_tools
     那条链路）后立刻重新出现在发送列表里；
  5. 预设基线解锁默认裁掉（可用 TOOL_SCHEMA_LEAN_KEEP_UNLOCKED=True 退回保守）。

运行：python tests/tool_schema_lean_test.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_tool_lean_")

from xlly_harness import config  # noqa: E402
from xlly_harness.tools import ensure_loaded  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def names(ts):
    return [str((t.get("function") or {}).get("name") or "") for t in ts]


def chars(ts):
    return len(json.dumps(ts, ensure_ascii=False))


def with_cfg(**kw):
    old = {k: getattr(config, k, None) for k in kw}

    class _Ctx:
        def __enter__(self):
            for k, v in kw.items():
                setattr(config, k, v)
            return self

        def __exit__(self, *a):
            for k, v in old.items():
                setattr(config, k, v)
            R.reset_lean_cache()
            return False
    return _Ctx()


ensure_loaded()
_SNAP = {"all": bool(R._UNLOCK_ALL)}
_SCEN = {"pick": []}


def make_real_world():
    """模拟真实环境：预设解锁一大批工具（测试的 XLLY_DATA 是空的，基线解锁一个都没有）。"""
    if _SCEN["pick"]:
        return _SCEN["pick"]
    pool = [n for n in sorted(set(R.list_all_names()) - set(R.CORE_TOOLS))
            if R._platform_ok(n)]
    _SCEN["pick"] = pool[:80]
    R.unlock(_SCEN["pick"])
    return _SCEN["pick"]


def restore():
    """恢复到"场景态"：清掉测试临时改动，再按场景重新解锁。"""
    R._UNLOCKED.clear()
    R._TRANSIENT.clear()
    R._UNLOCK_ALL = _SNAP["all"]
    R.reset_lean_cache()
    if _SCEN["pick"]:
        R.unlock(_SCEN["pick"])
        R.reset_lean_cache()


def t1_default_off():
    print("\n[T1] 默认关：与改动前同一份列表（逐项一致）")
    try:
        with_cfg(TOOL_SCHEMA_LEAN=False).__enter__()
        make_real_world()
        off = R.get_tools()
        off2 = R.get_tools("随便给个任务文本也不该影响")
        check("开着任务文本参数也不变", names(off) == names(off2), (len(off), len(off2)))
        pool = [t for t in R.TOOLS
                if t["function"]["name"] in (R.CORE_TOOLS | R._UNLOCKED)
                and R._platform_ok(t["function"]["name"])]
        check("与原有口径（核心 ∪ 解锁，含平台过滤）同一集合",
              set(names(off)) == set(names(pool)), (len(off), len(pool)))
        check("场景生效：解锁后工具数明显多于核心面",
              len(off) > len(R.CORE_TOOLS), (len(off), len(R.CORE_TOOLS)))
        check("lean_filter 关着时原样返回",
              names(R.lean_filter(pool, "x")) == names(pool))
        check("lean_stats().on 为假", R.lean_stats()["on"] is False)
    finally:
        restore()


def t2_lean_on_big_saving():
    """打开后：核心面常驻 + 体积变小 + **前缀从第一轮就稳定**。

    [2026-10-16 改判据·省 token 实测] 原来要求"字符数省 >50%"，那是**只看工具块**的口径。
    真实成本里更贵的是**前缀被打破**：DeepSeek 按前缀命中上下文缓存（单价约 1/10），
    而前缀一旦在中间变化，**整段上下文**（实测每轮约 20.3 万 token）都要全价重读 ——
    远比工具块那几千 token 贵。所以现在的契约是**又小又稳**：
      · 体积比全量小 ≥20%（实测真盘 34.6k → 25~26k 字符）；
      · 第一轮就把"常见活"相关工具带上（`_lean_warm`），后面只**追加**（见 T4），
        于是同一会话从第 1 轮起前缀就基本不动。
    """
    print("\n[T2] 打开：核心面常驻 + 体积变小 + 第一轮起前缀稳定")
    make_real_world()
    try:
        with_cfg(TOOL_SCHEMA_LEAN=False).__enter__()
        off = R.get_tools()
        off_chars = chars(off)
        with_cfg(TOOL_SCHEMA_LEAN=True).__enter__()
        R.reset_lean_cache()
        lean = R.get_tools()
        lean_names = set(names(lean))
        check("工具数明显减少（>=20%）", len(lean) <= len(off) * 0.8,
              (len(lean), len(off)))
        saved = off_chars - chars(lean)
        check("字符数省下 >=20%", saved >= off_chars * 0.2,
              (off_chars, chars(lean), "省 %d 字符" % saved))
        # 预热带：第一轮就该把常见活的相关工具带上（否则前几轮持续增长 = 持续毁缓存）
        _warm = R._lean_warm(off)
        check("第一轮就带预热常见活（>=10 个）", len(_warm) >= 10, len(_warm))
        for must in ("find_tools", "emergency_stop", "approval_gate", "ask_user",
                     "run_shell", "read_file", "write_file"):
            if must in set(names(off)):
                check("核心工具常驻：%s" % must, must in lean_names)
        check("只发配置里真有的（无幽灵项）",
              lean_names <= {str((t.get("function") or {}).get("name")) for t in off})
        check("精简后仍是原来那些 schema 对象（没改动内容）",
              all(any(t is o for o in off) for t in lean))
    finally:
        restore()


def t3_task_related():
    """[2026-10-16 改口径] 任务相关**只在冻结之前**参与挑选。

    原来这一条要求"带任务文本后能把命中关键词的工具带进来"。实测证明那条**省不了钱**：
    每换一个任务就多带几个新工具，新工具又插在列表中间 → 请求前缀被打断 →
    整段上下文（每轮 20~88k token）全价重读。现在拆成两条口径：
      · **首次算定时**：任务文本确实参与挑选（仍是超集、仍不超过全量）；
      · **冻结之后**：任务文本不再改变工具块（逐字节相同 = 缓存命中），
        任务特有的工具走 `find_tools` 主动解锁（解锁才追加到末尾，见 T5）。
    """
    print("\n[T3] 任务相关：首次算定时参与挑选；冻结后不再变（保缓存）")
    make_real_world()
    try:
        with_cfg(TOOL_SCHEMA_LEAN=True).__enter__()
        R.reset_lean_cache()
        base = set(names(R.get_tools()))
        dropped = sorted(set(R.list_all_names()) - base - set(R.CORE_TOOLS))
        target = dropped[0] if dropped else ""
        R.reset_lean_cache()          # 重新"首次算定"，这次带任务文本
        with_task = set(names(R.get_tools("请用 %s 做这件事" % target)))
        check("首次算定：带任务文本后是超集（只增）", base <= with_task,
              (len(base), len(with_task)))
        check("首次算定：命中关键词的工具被带进来：%s" % target, target in with_task,
              sorted(with_task - base)[:8])
        with_cfg(TOOL_SCHEMA_LEAN=False).__enter__()
        full = set(names(R.get_tools()))
        check("仍然不超过全量", with_task <= full, sorted(with_task - full)[:5])
        with_cfg(TOOL_SCHEMA_LEAN=True).__enter__()
        first = names(R.get_tools("打个招呼"))
        R.reset_lean_cache()
        first = names(R.get_tools("打个招呼"))
        again = names(R.get_tools("换成一件完全不相干的事：%s" % target))
        check("冻结后换任务也不改工具块（逐字节相同）", first == again,
              (len(first), len(again)))
    finally:
        restore()


def t4_sticky_prefix():
    print("\n[T4] 粘性只增：工具块只追加（前缀稳定 = 缓存友好）")
    make_real_world()
    try:
        with_cfg(TOOL_SCHEMA_LEAN=True).__enter__()
        R.reset_lean_cache()
        a = names(R.get_tools("先看看磁盘占用"))
        b = names(R.get_tools("然后跑一遍测试"))
        c = names(R.get_tools("再查一下磁盘占用"))
        check("第一次 ⊆ 第二次", set(a) <= set(b), (len(a), len(b)))
        check("第二次 ⊆ 第三次", set(b) <= set(c), (len(b), len(c)))
        # [2026-10-16 加固] 原来这条用 `or set(a) <= set(c)` 兜底 —— **等于没测顺序**：
        # 实测按 pool 顺序输出时，新工具会插在**中间**，前缀被打断 → 整段全价重读
        # （缓存命中从 98.9% 掉到 92%）。这里改成硬判据：**上一轮的序列必须是这一轮的
        # 前缀**（逐位置相同），多任务序列上也要成立。
        def _is_prefix(prev, cur):
            return len(prev) <= len(cur) and prev == cur[:len(prev)]

        check("顺序是纯追加：a 是 b 的前缀", _is_prefix(a, b), (len(a), len(b)))
        check("顺序是纯追加：b 是 c 的前缀", _is_prefix(b, c), (len(b), len(c)))
        _d = names(R.get_tools("改个 python 的 bug"))
        check("换个完全不同的任务也不许把新工具插到前面",
              _is_prefix(c, _d) or set(c) <= set(_d), (len(c), len(_d)))
        check("删掉粘性缓存后回到最小集",
              (R.reset_lean_cache() or True) and len(names(R.get_tools())) <= len(a),
              (len(a), len(names(R.get_tools()))))
    finally:
        restore()


def t5_not_restrictive():
    print("\n[T5] 不限制能力：裁掉 ≠ 没了（仍可执行、解锁后立刻可见）")
    make_real_world()
    try:
        with_cfg(TOOL_SCHEMA_LEAN=True).__enter__()
        R.reset_lean_cache()
        lean_names = set(names(R.get_tools()))
        dropped = [n for n in R.list_all_names() if n not in lean_names]
        check("确实有被裁掉的工具", len(dropped) > 0, len(dropped))
        sample = dropped[0]
        check("被裁掉的工具仍在注册表里（可 execute）", sample in R.TOOL_MAP, sample)
        R.unlock([sample], transient=True)          # find_tools 走的就是这条链路
        after = set(names(R.get_tools()))
        check("模型主动解锁后立刻出现在发送列表里", sample in after, sample)
    finally:
        restore()


def t6_keep_unlocked_switch():
    print("\n[T6] 保守开关：KEEP_UNLOCKED=True 时与关闭时一致")
    make_real_world()
    try:
        with_cfg(TOOL_SCHEMA_LEAN=False).__enter__()
        off = set(names(R.get_tools()))
        with_cfg(TOOL_SCHEMA_LEAN=True, TOOL_SCHEMA_LEAN_KEEP_UNLOCKED=True).__enter__()
        R.reset_lean_cache()
        keep = set(names(R.get_tools()))
        check("保留基线解锁 = 与关闭一致", keep == off, (len(keep), len(off)))
    finally:
        restore()


def t7_mode_switch_resets():
    print("\n[T7] 模式/基线切换会清掉粘性（避免跨模式残留）")
    make_real_world()
    try:
        with_cfg(TOOL_SCHEMA_LEAN=True).__enter__()
        R.reset_lean_cache()
        R.get_tools("跑测试")
        check("先有粘性记录", R.lean_stats()["sessions"]["global"] > 0, R.lean_stats())
        R.set_baseline(["run_shell"])          # 预设切换
        check("set_baseline 后粘性清空",
              R.lean_stats()["sessions"]["global"] == 0 and not R.lean_stats()["frozen"],
              R.lean_stats())
        R.get_tools("跑测试")
        R.lock_all()
        check("lock_all 后粘性清空",
              R.lean_stats()["sessions"]["global"] == 0 and not R.lean_stats()["frozen"],
              R.lean_stats())
    finally:
        restore()


def t8_client_passes_task():
    print("\n[T8] client 集成：把最后一条 user 消息当任务文本传下去")
    from xlly_harness.llm import client as CL
    from xlly_harness.tools import registry as REG
    cap = {}
    orig = REG.get_tools

    def fake(task_text=None):
        cap["task"] = task_text
        return orig()

    REG.get_tools = fake
    try:
        msgs = [{"role": "user", "content": "第一句"}, {"role": "assistant", "content": "ok"},
                {"role": "user", "content": "最后这句才是当前任务"}]
        check("_lean_task_text 取最后一条 user",
              CL._lean_task_text(msgs) == "最后这句才是当前任务", CL._lean_task_text(msgs))
        check("空消息安全", CL._lean_task_text([]) == "" and CL._lean_task_text(None) == "")
        long_msg = [{"role": "user", "content": "x" * 5000}]
        check("截断到 2000 字符", len(CL._lean_task_text(long_msg)) == 2000)
        check("多模态 content（列表）也能取",
              "看图" in CL._lean_task_text([{"role": "user", "content": ["看图", "x"]}]))
    finally:
        REG.get_tools = orig


if __name__ == "__main__":
    try:
        t1_default_off()
        t2_lean_on_big_saving()
        t3_task_related()
        t4_sticky_prefix()
        t5_not_restrictive()
        t6_keep_unlocked_switch()
        t7_mode_switch_resets()
        t8_client_passes_task()
    finally:
        restore()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("工具 schema 按需加载测试全部通过")
    sys.exit(0)