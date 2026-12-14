# -*- coding: utf-8 -*-
"""跨设备就绪体检：换设备能不能用、和另一台差什么，一条命令看得见。

[2026-10-11 新增] 用户口径：**XLLY 是跨设备快速使用 agent**。
钉死的东西：
  1. 规则（xlly.md）不在 -> 失败并给出可照做的修法；
  2. 同步脚本不在/太旧（无 rule_plan）-> 失败 + 修法；
  3. 找不到 adb -> 失败 + 修法；**adb 在但没插设备 -> 通过（只是没插，不是坏了）**；
  4. 手机端（android/termux）不要求 adb —— 它本身是被同步的目标；
  5. 细节里带上平台/python/仓库/规则/远端根，方便两台设备并排比；
  6. 进了 CHECKS 与 report()，`/doctor` 与 daemon 巡检都能看到。

运行：python tests/health_cross_device_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

os.environ["XLLY_RULES_CWD"] = os.path.dirname(ROOT)
from xlly_harness import health as H  # noqa: E402
from xlly_harness import platforms as P  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def with_patches(**kw):
    """临时替换 health 模块上的钩子，退出时还原。"""
    class _C:
        def __enter__(self):
            self.old = {k: getattr(H, k) for k in kw}
            for k, v in kw.items():
                setattr(H, k, v)
            return self

        def __exit__(self, *a):
            for k, v in self.old.items():
                setattr(H, k, v)
            return False
    return _C()


def t1_real_machine():
    print("\n[T1] 本机：规则在、同步脚本在、能给结论")
    r = H._check_cross_device()
    check("结构正确", isinstance(r, dict) and set(r) >= {"name", "ok", "detail", "fix"},
          sorted(r) if isinstance(r, dict) else type(r))
    check("名字是跨设备就绪", r["name"] == "跨设备就绪", r["name"])
    # [2026-10-25 改] "必须 ok=True" 依赖本机齐备（adb/规则/脚本）——
    # 干净 clone 无 adb 时体检**如实报未就绪**是合法语义，不是失败。
    # 钉住的是"如实给结论 + 细节完整"，不是"环境必须齐备"。
    check("ok 是 bool（如实，不编）", isinstance(r["ok"], bool), r["ok"])
    check("细节带平台", "平台" in r["detail"], r["detail"])
    check("细节带仓库路径", "xlly-harness" in r["detail"], r["detail"][:120])
    check("细节带规则名（AGENTS 家族）",
          ("xlly.md" in r["detail"]) or ("AGENTS.md" in r["detail"]),
          r["detail"][:160])
    check("细节带 python 版本", "python 3." in r["detail"], r["detail"][:80])
    check("fix 字段在（内容随结论：通过=空/未就绪=修法）", "fix" in r,
          sorted(r))


def t1b_no_env_var():
    """不设 XLLY_RULES_CWD 也必须能自动找到规则（规则就在仓库父目录）。

    [2026-10-11 修·真 bug] 体检原来只认 `XLLY_RULES_CWD`，没设就报"没读到项目规则"，
    于是"跨设备一键"在预演第一步就挂了 —— 规则按设计就在工作区根，本该自动找到。

    [2026-10-25 适配] 规则体系已从"xlly.md 专有"演进为 AGENTS.md 家族通用
    （project_rules 支持 AGENTS.md / CLAUDE.md / GEMINI.md / .cursorrules / xlly.md，
    最近一层命中即停）：从仓库目录跑时命中仓库自己的 AGENTS.md 同样是"找到了规则"。
    断言从"必须叫 xlly.md"放宽为"找到**非空**规则文件"。
    """
    print("\n[T1b] 不设环境变量：自动找到规则并报出取自哪个目录")
    old_env = os.environ.pop("XLLY_RULES_CWD", None)
    try:
        chars, names, used = H._rules_summary()
        check("找到了非空规则", chars > 0 and bool(names), (chars, names))
        check("报出使用的目录", bool(used) and os.path.isdir(used), used)
        r = H._check_cross_device()
        check("体检给如实结论", isinstance(r["ok"], bool), r["ok"])
        check("细节里带取自哪个目录", "取自" in r["detail"], r["detail"][:170])
    finally:
        if old_env is not None:
            os.environ["XLLY_RULES_CWD"] = old_env


def t2_registered():
    print("\n[T2] 已进 CHECKS 与 report（/doctor、daemon 巡检都能看到）")
    names = [getattr(f, "__name__", "") for f in H.CHECKS]
    check("CHECKS 里有 _check_cross_device", "_check_cross_device" in names, names)
    txt = H.report()[0]
    check("report 文本里有跨设备就绪", "跨设备就绪" in txt, txt[:120])
    check("FIXES 里给了可照做的修法",
          "跨设备就绪" in H.FIXES and "xlly_adb_sync" in H.FIXES["跨设备就绪"],
          H.FIXES.get("跨设备就绪", ""))


def t3_no_rules():
    print("\n[T3] 规则丢了 -> 失败 + 修法（换设备最容易丢的就是规矩）")
    with with_patches(_rules_summary=lambda cwd="": (0, [], "")):
        r = H._check_cross_device()
    check("失败", r["ok"] is False, r["detail"])
    check("说明里点出 xlly.md", "xlly.md" in r["detail"], r["detail"])
    check("修法给出同步命令", "xlly_adb_sync" in r["fix"], r["fix"])


def t4_no_sync_script():
    print("\n[T4] 同步脚本丢了/太旧 -> 失败 + 修法")
    with with_patches(_sync_script=lambda: (os.path.join(ROOT, "scripts", "xlly_adb_sync.py"),
                                            None)):
        r = H._check_cross_device()
    check("失败", r["ok"] is False, r["detail"])
    check("修法点出脚本名", "xlly_adb_sync" in r["fix"], r["fix"])


def t5_no_adb():
    print("\n[T5] 找不到 adb -> 失败 + 修法")
    with with_patches(_find_adb=lambda: ""):
        r = H._check_cross_device()
    check("失败", r["ok"] is False, r["detail"])
    check("修法提到 platform-tools 或 PATH",
          ("platform-tools" in r["fix"]) or ("PATH" in r["fix"]), r["fix"])


def t6_adb_attached_or_not():
    print("\n[T6] adb 在：插着设备 -> 报设备号；没插 -> 通过（不是坏了）")
    with with_patches(_find_adb=lambda: "adb",
                      _adb_devices=lambda a: (["SERIAL123"], ["SERIAL123 device"], "")):
        r = H._check_cross_device()
    check("插着设备 -> 通过", r["ok"] is True, r["detail"])
    check("报出设备号", "SERIAL123" in r["detail"], r["detail"])
    with with_patches(_find_adb=lambda: "adb",
                      _adb_devices=lambda a: ([], [], "")):
        r2 = H._check_cross_device()
    check("没插设备 -> 仍然通过", r2["ok"] is True, r2["detail"])
    check("并且说清是没插", "没插设备" in r2["detail"], r2["detail"])
    # 探测失败必须**如实报失败**，不能假装"没插设备"
    with with_patches(_find_adb=lambda: "adb",
                      _adb_devices=lambda a: ([], [], "FileNotFoundError: 找不到 adb")):
        r3 = H._check_cross_device()
    check("adb 探测失败 -> 失败", r3["ok"] is False, r3["detail"])
    check("失败原因写清楚（不假装没插设备）",
          "探测失败" in r3["detail"] and "没插设备" not in r3["detail"], r3["detail"])
    check("给出可照做的修法", "adb devices" in r3["fix"], r3["fix"])


def t7_phone_side():
    print("\n[T7] 手机端：不要求 adb（它本身是被同步的目标）")
    old = P.current_platform_name

    def fake_name():
        return "android"
    try:
        P.current_platform_name = fake_name
        with with_patches(_find_adb=lambda: ""):
            r = H._check_cross_device()
        check("手机端没有 adb 也算通过", r["ok"] is True, r["detail"])
        check("说明里点出手机端", "手机端" in r["detail"], r["detail"])
    finally:
        P.current_platform_name = old


def t8_robust():
    print("\n[T8] 单项炸了：体检整体不挂（run_all 兜住并如实标失败）")

    def boom(*a, **kw):
        raise RuntimeError("炸了")

    with with_patches(_rules_summary=boom):
        try:
            passed, failed, results = H.run_all()
        except Exception as e:                                   # noqa: BLE001
            check("run_all 不抛", False, "%s: %s" % (type(e).__name__, e))
            return
    check("run_all 不抛且给出结果", isinstance(results, list) and len(results) >= 1,
          len(results) if isinstance(results, list) else type(results))
    # 注意：run_all 在**异常**分支里用的是函数名（既有风格），不是显示名
    entry = [r for r in results
             if r.get("name") in ("跨设备就绪", "_check_cross_device")]
    check("跨设备这项进了结果", bool(entry), [r.get("name") for r in results][-3:])
    check("如实标成失败且带异常信息",
          bool(entry) and entry[0]["ok"] is False and "炸了" in entry[0]["detail"],
          (entry[0] if entry else None))
    check("其他项照常跑（没有被带崩）",
          isinstance(failed, list) and len(results) == len(H.CHECKS),
          (len(failed), len(results), len(H.CHECKS)))


if __name__ == "__main__":
    t1_real_machine()
    t1b_no_env_var()
    t2_registered()
    t3_no_rules()
    t4_no_sync_script()
    t5_no_adb()
    t6_adb_attached_or_not()
    t7_phone_side()
    t8_robust()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("跨设备就绪体检测试全部通过")
    sys.exit(0)