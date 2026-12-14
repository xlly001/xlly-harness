# -*- coding: utf-8 -*-
"""跨设备一键（scripts/xlly_quickstart.py）：薄编排、厚复用、预演优先。

[2026-10-11 新增] 用户口径：**XLLY 是跨设备快速使用 agent** —— 换设备要快，
就不该让人记五条命令。钉死的东西：
  1. 步骤顺序固定：本地体检 -> 设备 -> 代码+规则 -> 数据 ->（可选）并库 -> 汇总；
  2. **默认预演**，不设 --go 绝不执行任何子进程；
  3. 并库默认不做（会要求手机侧 agent 停一下），但必须**明说**怎么开 —— 不静默跳过；
  4. 设备没插 -> 预演正常结束（rc 0）；--go 则明确失败（rc 1），不假装同步过；
  5. 本地体检失败 -> 立刻停，并给出可照做的修法；
  6. 某步失败默认停（--keep-going 才继续），最后汇总 + 给"下一步"；
  7. 只编排**已存在**的脚本，不重写同步/并库逻辑。

运行：python tests/quickstart_plan_test.py
"""
import contextlib
import importlib.util
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

SCRIPT = os.path.join(ROOT, "scripts", "xlly_quickstart.py")
assert os.path.isfile(SCRIPT), "找不到 scripts/xlly_quickstart.py"
spec = importlib.util.spec_from_file_location("xlly_quickstart_mod", SCRIPT)
Q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(Q)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def run_main(argv, preflight=None, device=None, step=None):
    """跑 main()，可替换三块可注入依赖；返回 (rc, 输出)。"""
    olds = {}
    for k, v in (("preflight", preflight), ("probe_device", device), ("run_step", step)):
        if v is not None:
            olds[k] = getattr(Q, k)
            setattr(Q, k, v)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = Q.main(argv)
    finally:
        for k, v in olds.items():
            setattr(Q, k, v)
    return rc, buf.getvalue()


def t1_build_steps():
    print("\n[T1] 计划：顺序、参数、只编排已存在的脚本")
    st = Q.build_steps()
    check("默认两步：code + data", [s["key"] for s in st] == ["code", "data"],
          [s["key"] for s in st])
    code = st[0]["argv"]
    check("代码步：--both --go --verify",
          "--both" in code and "--go" in code and "--verify" in code, code)
    data = st[1]["argv"]
    check("数据步：--go --skip-db（sqlite 交给并库）",
          "--go" in data and "--skip-db" in data, data)
    check("引用的脚本都真实存在",
          all(os.path.isfile(a) for a in code + data if a.endswith(".py")),
          [a for a in code + data if a.endswith(".py")])
    st2 = Q.build_steps(verify=False)
    check("--no-verify 去掉手机侧套件", "--verify" not in st2[0]["argv"], st2[0]["argv"])
    st3 = Q.build_steps(with_db=True, no_phone_db=True)
    check("--with-db 才有并库步", [s["key"] for s in st3] == ["code", "data", "db"],
          [s["key"] for s in st3])
    db = st3[-1]["argv"]
    check("并库步：--from-current --go --no-phone",
          "--from-current" in db and "--go" in db and "--no-phone" in db, db)
    check("只选一步", [s["key"] for s in Q.build_steps(only=["data"])] == ["data"])
    st4 = Q.build_steps(to="/data/data/com.termux/files/home/xlly-agent", adb="C:/adb.exe")
    check("--to/--adb 透传", "--to" in st4[0]["argv"] and "C:/adb.exe" in st4[0]["argv"],
          st4[0]["argv"])


def t2_dry_run_touches_nothing():
    print("\n[T2] 默认预演：不执行任何子进程，计划照打")
    def boom(*a, **kw):
        raise AssertionError("预演不该执行子进程！")
    # [2026-10-25] 注入体检桩：干净 clone（无 adb/无工作区根规则）里真实体检
    # 必失败，而本用例测的是"预演不执行子进程"语义 —— 体检结论与它无关。
    rc, out = run_main([], preflight=lambda: (True, "本机体检通过", ""),
                       device=lambda adb="": (False, "没有可用的 adb 设备—— 设备没插？"),
                       step=boom)
    check("rc=0（预演不是失败）", rc == 0, rc)
    check("打印了计划", "计划" in out and "xlly_adb_sync.py" in out, out[:160])
    check("说明设备没插", "设备没插" in out, out[-200:])
    check("点明怎么执行", "--go" in out, out[-160:])
    check("并库默认不做且说明怎么开", "并库默认不做" in out and "--with-db" in out, out[:400])


def t3_go_without_device():
    print("\n[T3] --go 但设备没插：明确失败、不执行")
    def boom(*a, **kw):
        raise AssertionError("没设备不该执行子进程！")
    rc, out = run_main(["--go"], preflight=lambda: (True, "本机体检通过", ""),
                       device=lambda adb="": (False, "没有可用的 adb 设备—— 设备没插？"),
                       step=boom)
    check("rc=1", rc == 1, rc)
    check("说清原因", "设备没插" in out or "没有可用的 adb 设备" in out, out[-200:])
    check("提示先插设备", "插上" in out, out[-200:])


def t4_preflight_fails():
    print("\n[T4] 本地体检失败：立刻停 + 给修法")
    def boom(*a, **kw):
        raise AssertionError("体检都没过，不该往下走！")
    rc, out = run_main(["--go"], preflight=lambda: (False, "本机没读到项目规则", "把 xlly.md 放到工作区根"),
                       device=lambda adb="": (True, "SERIAL"), step=boom)
    check("rc=1", rc == 1, rc)
    check("原样带出体检结论", "没读到项目规则" in out, out[:200])
    check("给出修法", "把 xlly.md 放到工作区根" in out, out[:260])


def t5_failure_policy():
    print("\n[T5] 失败策略：默认停 / --keep-going 继续")
    calls = []

    def fail_first(step, dry=False, adb="", timeout=None):
        calls.append(step["key"])
        return (1 if step["key"] == "code" else 0), 0.1, "boom"

    rc, out = run_main(["--go"], preflight=lambda: (True, "ok", ""),
                       device=lambda adb="": (True, "SERIAL"), step=fail_first)
    check("默认：第一步失败后不再跑后面的", calls == ["code"], calls)
    check("rc=1 且汇总点出失败步", rc == 1 and "失败" in out, (rc, out[-200:]))

    calls.clear()
    rc2, out2 = run_main(["--go", "--keep-going"], preflight=lambda: (True, "ok", ""),
                         device=lambda adb="": (True, "SERIAL"),
                         step=fail_first)
    check("--keep-going：后面的照跑", calls == ["code", "data"], calls)
    check("仍然如实报失败", rc2 == 1 and "失败" in out2, (rc2, out2[-160:]))


def t6_success_summary():
    print("\n[T6] 成功：逐步状态 + 下一步提示")
    calls = []

    def ok(step, dry=False, adb="", timeout=None):
        calls.append(step["key"])
        return 0, 0.5, "  [ok] 假输出"

    rc, out = run_main(["--go", "--with-db"], preflight=lambda: (True, "ok", ""),
                       device=lambda adb="": (True, "SERIAL123"),
                       step=ok)
    check("三步都跑了", calls == ["code", "data", "db"], calls)
    check("rc=0", rc == 0, rc)
    check("报出设备号", "SERIAL123" in out, out[:300])
    check("汇总全部完成", "全部完成" in out, out[-300:])
    check("给出下一步（手机侧重启服务）", "pkill" in out or "重启" in out, out[-300:])
    check("每步都打印了命令与耗时", out.count("$ ") >= 3 and "rc=0" in out, out[-500:])


def t6b_check_mode():
    """--check：只读预检，不执行任何同步步骤，退出码只反映真问题。"""
    print("\n[T6b] --check 只读预检")
    calls = []

    def boom(step, dry=False, adb="", timeout=None):
        calls.append(step["key"])
        raise AssertionError("--check 不该执行同步步骤！")

    def fake_local(fast=False):
        return {"platform": "win", "python": "3.14.7", "passed": 1, "failed": 0,
                "checks": [{"name": "记忆库", "ok": True, "detail": "ok"}],
                "fast": fast}

    def fake_remote(adb="", repo="", timeout=300, fast=False):
        return {"ok": True, "platform": "termux", "python": "3.14.6", "passed": 1,
                "failed": 0, "checks": [{"name": "记忆库", "ok": True, "detail": "ok"}],
                "repo": repo}

    class FakeDH:
        DEFAULT_REPO = "/home/x/xlly-agent"
        local_report = staticmethod(fake_local)
        remote_report = staticmethod(fake_remote)
        compare = staticmethod(lambda l, r: {"counts": {"一致通过": 1}, "rows": [
            {"name": "记忆库", "status": "一致通过", "local": "ok", "remote": "ok"}],
            "remote_available": True, "remote_reason": ""})
        needs_attention = staticmethod(lambda counts, checks, remote_ok: False)

    old_load = Q._load_dual_health
    Q._load_dual_health = lambda: FakeDH
    try:
        rc, out = run_main(["--check"], preflight=lambda: (True, "ok", ""),
                           device=lambda adb="": (True, "SERIAL9"), step=boom)
        check("不执行同步步骤", calls == [], calls)
        check("rc=0（一致通过）", rc == 0, rc)
        check("输出含只读预检与设备", "只读预检" in out and "SERIAL9" in out, out[:160])
        check("输出给下一步（--go）", "--go" in out, out[-160:])
        check("说明」结论不同「不是故障", "平台滤镜" in out, out[-260:])
    finally:
        Q._load_dual_health = old_load

    # 手机侧未取到 -> 需要关注
    class FakeDH2(FakeDH):
        remote_report = staticmethod(lambda adb="", repo="", timeout=300, fast=False:
                                     {"ok": False, "reason": "没插设备", "checks": []})
        compare = staticmethod(lambda l, r: {"counts": {"仅本机": 1}, "rows": [
            {"name": "记忆库", "status": "仅本机", "local": "ok", "remote": ""}],
            "remote_available": False, "remote_reason": "没插设备"})
        needs_attention = staticmethod(lambda counts, checks, remote_ok: True)

    Q._load_dual_health = lambda: FakeDH2
    try:
        rc2, out2 = run_main(["--check"], preflight=lambda: (True, "ok", ""),
                             device=lambda adb="": (True, "SERIAL9"), step=boom)
        check("手机未取到 -> rc=1", rc2 == 1, rc2)
        check("如实写明未取到", "未取到" in out2, out2[:200])
    finally:
        Q._load_dual_health = old_load


def t7_bad_only():
    print("\n[T7] --only 写错：明确拒绝")
    rc, out = run_main(["--only", "code,bogus"], preflight=lambda: (True, "ok", ""))
    check("rc=2", rc == 2, rc)
    check("点出可用值", "code,data,db" in out, out[:160])


if __name__ == "__main__":
    t1_build_steps()
    t2_dry_run_touches_nothing()
    t3_go_without_device()
    t4_preflight_fails()
    t5_failure_policy()
    t6_success_summary()
    t6b_check_mode()
    t7_bad_only()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("跨设备一键编排测试全部通过")
    sys.exit(0)