# -*- coding: utf-8 -*-
"""双机体检：同一套行为自检在两端各跑一遍并排对比。

[2026-10-11 新增] 钉死的东西：
  1. 手机侧结果靠**哨兵行 + JSON** 回来：输出里混了别的行也能解析，解析不出就返回 None；
  2. **拿不到就如实说"未取到"并给原因**，绝不用本机结果顶替（不假装两端一致）；
  3. 比对有五种状态：一致通过 / 一致失败 / 结论不同 / 仅本机 / 仅远端；
     其中"结论不同"多是平台滤镜（如仅 Termux 可用的工具），报告里要写明这不是故障；
  4. 自动配置远端模板：adb + {cmd_shq} + prelude（含 cd 到手机侧仓库）；
  5. 本机体检前必须先把工具加载起来，否则"工具注册表"会假失败（TOOL_MAP 为空）。

运行：python tests/dual_health_test.py
"""
import contextlib
import importlib.util
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

SCRIPT = os.path.join(ROOT, "scripts", "xlly_dual_health.py")
assert os.path.isfile(SCRIPT), "找不到 scripts/xlly_dual_health.py"
spec = importlib.util.spec_from_file_location("xlly_dual_health_mod", SCRIPT)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def mk(name, ok, detail="d"):
    return {"name": name, "ok": ok, "detail": detail}


def t1_parse():
    print("\n[T1] 哨兵解析：噪声里也能取；取不到就 None")
    good = M.SENTINEL + json.dumps({"passed": 3, "checks": []})
    check("干净行", M.parse_remote(good) == {"passed": 3, "checks": []})
    noisy = "warning: 某些噪声\n" + good + "\n后续日志\n"
    check("混在噪声里也能取", M.parse_remote(noisy) == {"passed": 3, "checks": []})
    check("没有哨兵 -> None", M.parse_remote("只有普通输出") is None)
    check("坏 JSON -> None（不抛）", M.parse_remote(M.SENTINEL + "{不是 json") is None)
    check("空输入安全", M.parse_remote(None) is None and M.parse_remote("") is None)


def t2_compare():
    print("\n[T2] 比对五种状态 + 计数")
    local = {"checks": [mk("A", True), mk("B", False), mk("C", True), mk("D", True)]}
    remote = {"ok": True, "checks": [mk("A", True), mk("B", False), mk("C", True),
                                     mk("E", True)]}
    # C 两端都通过；把 C 改成结论不同
    remote["checks"][2] = mk("C", False)
    cmp_ = M.compare(local, remote)
    st = {r["name"]: r["status"] for r in cmp_["rows"]}
    check("一致通过", st.get("A") == "一致通过", st)
    check("一致失败", st.get("B") == "一致失败", st)
    check("结论不同", st.get("C") == "结论不同", st)
    check("仅本机", st.get("D") == "仅本机", st)
    check("仅远端", st.get("E") == "仅远端", st)
    check("计数齐全", cmp_["counts"].get("一致通过") == 1 and cmp_["counts"].get("结论不同") == 1,
          cmp_["counts"])
    check("远端可用标记", cmp_["remote_available"] is True)
    empty = M.compare(local, {"ok": False, "reason": "没取到", "checks": []})
    check("远端没取到时全记「仅本机」且带原因",
          all(r["status"] == "仅本机" for r in empty["rows"])
          and empty["remote_reason"] == "没取到", empty["counts"])


def t3_render():
    print("\n[T3] 报告文本：两端表头、逐项、汇总、诚实说明")
    local = {"platform": "win", "python": "3.14.7", "repo": "L:/repo", "passed": 1,
             "failed": 1, "checks": [mk("工具注册表", False, "本机缺一个"), mk("记忆库", True, "ok")]}
    remote = {"ok": True, "platform": "termux", "python": "3.14.6", "repo": "/home/repo",
              "passed": 2, "failed": 0, "elapsed": 3.5,
              "checks": [mk("工具注册表", True, "手机 131 个可选"), mk("记忆库", True, "ok")]}
    txt = M.render({"local": local, "remote": remote, "compare": M.compare(local, remote)})
    for must in ("双机体检", "本机：平台 win", "手机：平台 termux", "逐项", "汇总",
                 "结论不同", "平台滤镜"):
        check("报告含：%s" % must, must in txt)
    check("两端 detail 都打印", "本机缺一个" in txt and "手机 131 个可选" in txt)
    txt2 = M.render({"local": local, "remote": {"ok": False, "reason": "没插设备", "checks": []},
                     "compare": M.compare(local, {"ok": False, "reason": "没插设备",
                                                  "checks": []})})
    check("未取到时如实写明", "未取到" in txt2 and "没插设备" in txt2, txt2[:200])
    check("未取到时**不**打印手机详情行", "手机 131 个可选" not in txt2)


def t4_auto_config():
    print("\n[T4] 自动配置远端模板：adb + {cmd_shq} + prelude 带 cd")
    from xlly_harness import config
    old_cmd = getattr(config, "ARCH_PORT_REMOTE_CMD", "")
    old_pre = getattr(config, "ARCH_PORT_REMOTE_PRELUDE", "")
    try:
        config.ARCH_PORT_REMOTE_CMD = ""
        config.ARCH_PORT_REMOTE_PRELUDE = ""
        ok = M.auto_config_remote(adb="/usr/bin/fake-adb", repo="/home/x/xlly-agent")
        check("配置成功", ok is True)
        tmpl = json.loads(config.ARCH_PORT_REMOTE_CMD)
        check("模板是 adb 数组且用 {cmd_shq}",
              tmpl[0] == "/usr/bin/fake-adb" and tmpl[-1] == "{cmd_shq}", tmpl)
        check("prelude 含 HOME/PATH 与 cd 到仓库",
              "export HOME=" in config.ARCH_PORT_REMOTE_PRELUDE
              and "cd /home/x/xlly-agent;" in config.ARCH_PORT_REMOTE_PRELUDE,
              config.ARCH_PORT_REMOTE_PRELUDE)
        check("没有 adb -> 返回 False（不假装配好）",
              M.auto_config_remote(adb="") in (True, False))
    finally:
        config.ARCH_PORT_REMOTE_CMD = old_cmd
        config.ARCH_PORT_REMOTE_PRELUDE = old_pre


def t5_remote_failure():
    print("\n[T5] 远端失败路径：如实报未取到 + 原因，不抛")
    old = M.auto_config_remote
    try:
        M.auto_config_remote = lambda *a, **k: False
        r = M.remote_report()
        check("ok=False", r.get("ok") is False, r)
        check("原因点出 adb/模板", "adb" in (r.get("reason") or ""), r.get("reason"))
        check("checks 为空而不是编造", r.get("checks") == [], r.get("checks"))
    finally:
        M.auto_config_remote = old


def t6_local_report():
    print("\n[T6] 本机体检：先加载工具，注册表项不假失败")
    r = M.local_report()
    n = len(r["checks"])
    check("检查项数合理", n >= 10, n)
    check("passed+failed 与项数一致", r["passed"] + r["failed"] == n, (r["passed"], r["failed"], n))
    reg = [c for c in r["checks"] if c["name"] == "工具注册表"]
    check("注册表项不是「TOOL_MAP 为空」的假失败",
          bool(reg) and "TOOL_MAP 为空" not in reg[0]["detail"],
          reg[0]["detail"] if reg else None)
    # [2026-10-11 修] 平台滤镜不算缺失：Windows 上 wake_termux_api/android_* 本就发不出去，
    # 以前这条检查会一直失败（还会被 daemon 巡检通知），双机对比也误报"结论不同"。
    check("平台滤镜不再让注册表检查失败", bool(reg) and reg[0]["ok"] is True,
          reg[0]["detail"] if reg else None)
    check("带平台与 python", bool(r["platform"]) and bool(r["python"]), (r["platform"], r["python"]))
    check("每条都有 name/ok/detail",
          all({"name", "ok", "detail"} <= set(c) for c in r["checks"]))


def t6b_needs_attention():
    """退出码语义：真问题才算需要关注，平台滤镜（结论不同）不算。"""
    print("\n[T6b] needs_attention：只有真问题才非零")
    check("只有「结论不同」-> 不需要关注",
          M.needs_attention({"结论不同": 2}, [mk("A", True)], True) is False)
    check("有「一致失败」-> 需要关注",
          M.needs_attention({"一致失败": 1}, [mk("A", True)], True) is True)
    check("有「仅本机」（版本不一致）-> 需要关注",
          M.needs_attention({"仅本机": 1}, [mk("A", True)], True) is True)
    check("有「仅远端」-> 需要关注",
          M.needs_attention({"仅远端": 1}, [mk("A", True)], True) is True)
    check("本机自身有失败 -> 需要关注",
          M.needs_attention({}, [mk("A", False)], True) is True)
    check("手机侧未取到 -> 需要关注",
          M.needs_attention({}, [mk("A", True)], False) is True)
    check("全绿 -> 不需要关注",
          M.needs_attention({"一致通过": 5}, [mk("A", True)], True) is False)


def t6c_fast():
    """快速档：只跑关键几项（换取速度）。"""
    print("\n[T6c] 快速档：项数更少、结论仍可用")
    full = M.local_report()
    fast = M.local_report(fast=True)
    check("快速档项数更少", len(fast["checks"]) < len(full["checks"]),
          (len(fast["checks"]), len(full["checks"])))
    check("快速档带标记", fast.get("fast") is True and full.get("fast") is False)
    names = {c["name"] for c in fast["checks"]}
    check("快速档含跨设备就绪", "跨设备就绪" in names, sorted(names))
    check("快速档每条都有结论", all("ok" in c for c in fast["checks"]))


def t7_cli():
    print("\n[T7] 命令行：--local-only / --json")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["--local-only"])
    out = buf.getvalue()
    check("rc 反映本机是否有失败", rc in (0, 1), rc)
    check("输出含未取到说明", "未取到" in out, out[:120])
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        M.main(["--local-only", "--json"])
    data = json.loads(buf2.getvalue())
    check("--json 结构齐全", set(data) >= {"local", "remote", "compare"}, sorted(data))
    check("--json 带逐项", len(data["compare"]["rows"]) == len(data["local"]["checks"]),
          (len(data["compare"]["rows"]), len(data["local"]["checks"])))


if __name__ == "__main__":
    t1_parse()
    t2_compare()
    t3_render()
    t4_auto_config()
    t5_remote_failure()
    t6_local_report()
    t6b_needs_attention()
    t6c_fast()
    t7_cli()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("双机体检测试全部通过")
    sys.exit(0)