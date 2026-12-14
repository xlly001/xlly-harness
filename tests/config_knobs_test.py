# -*- coding: utf-8 -*-
"""config 旋钮守卫：**代码引用的旋钮必须真的存在**。

[2026-10-16 新增] 由来：agent 内核里有 `getattr(config, "X", 默认值)` 这种写法，
X 不存在时**静默用默认值** —— 表现为"这个参数永远改不动"，而代码与文档都看不出问题。
一次审计就抓到三个：

  · `HISTORY_TOOL_CHARS`（agent/turn_io._for_history，S1 起不再落盘）进 history 的工具结果上限
  · `ROTATE_THRESHOLD`    （agent/context.rotation_needed）该开新对话的阈值
  · `VISION_TEMPERATURE`  （llm/client）视觉专用温度

三个都已补齐（config.py 默认值 + config_loader.DEFAULTS + apply() 接线）。
本用例把这类缺陷**变成红灯**：以后任何 `getattr(config, "大写名", …)` 指向不存在的常量，
这里直接失败。

允许清单：确实"可选存在"的旋钮请写进 ALLOW 并注明原因，而不是把本用例放宽。
运行：python tests/config_knobs_test.py
"""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

os.environ["XLLY_DATA"] = os.path.join(ROOT, ".selftest", "tmp-cfgknobs")
from xlly_harness import config  # noqa: E402

FAILS = []

#: 允许"不存在"的旋钮（都要写明理由；默认必须为空）
ALLOW = set()


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def collect_refs():
    """扫全包，收集 `getattr(<?>config, "大写名", …)` 里的名字。

    [2026-10-16 修·盲区] 原来是 `getattr(_?config, ...)` —— 只认**字面量模块名**。
    而真代码里常见 `from .. import config as _c` 然后 `getattr(_c, "TOOL_SCHEMA_LEAN", False)`
    （`tools/registry.py:310` 就是），别名一律扫不到 → 这一类缺陷本可以溜过本用例。
    现在：模块名以 `config` 结尾（`config` / `_config` / `_c` 里的 `c` 不算，
    但 `xxx_config`、`config2` 算）或者是单字母别名都收进来，宁多扫不漏。
    """
    pkg = os.path.join(ROOT, "xlly_harness")
    pat = re.compile(r'getattr\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*,\s*'
                     r'"([A-Z][A-Z0-9_]{2,})"\s*,')
    # 哪些模块名算"这是 config 的别名"：含 config / cfg，或常见的单字母别名
    alias_pat = re.compile(r'(?i)(config|cfg)|^_[a-z]$')
    refs = {}
    for dp, dn, fn in os.walk(pkg):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            if not f.endswith(".py"):
                continue
            p = os.path.join(dp, f)
            txt = open(p, encoding="utf-8", errors="replace").read()
            for m in pat.finditer(txt):
                alias, name = m.group(1), m.group(2)
                if not alias_pat.search(alias):
                    continue
                refs.setdefault(name, set()).add(os.path.relpath(p, pkg))
    return refs


def main():
    print("[T1] 引用即必须存在：getattr(config, \"大写名\", …) 全量对账")
    refs = collect_refs()
    check("扫到了引用（否则正则失效，本用例会变成空转）", len(refs) >= 20, len(refs))
    missing = {k: v for k, v in refs.items()
               if not hasattr(config, k) and k not in ALLOW}
    for k in sorted(missing):
        print("      缺失：%s  引用 %d 处：%s"
              % (k, len(missing[k]), ", ".join(sorted(missing[k])[:3])))
    check("没有引用不存在的旋钮", not missing, sorted(missing))
    check("允许清单一律为空（要放宽请写明理由并改这里）", not ALLOW, sorted(ALLOW))

    print("\n[T2] 三个曾缺失的旋钮：默认值存在 + 走 load/apply 也能拿到真值")
    for k in ("HISTORY_TOOL_CHARS", "ROTATE_THRESHOLD", "VISION_TEMPERATURE"):
        check("config 有 %s" % k, hasattr(config, k), getattr(config, k, "<缺>"))

    # 用**子进程**走真实路径（config_loader.load -> config.apply），避免污染本进程
    code = (
        "import os,sys;"
        "os.environ['XLLY_DATA']=%r;"
        "sys.path.insert(0, %r);"
        "from xlly_harness import config, config_loader;"
        "config.apply(config_loader.load());"
        "print(config.HISTORY_TOOL_CHARS, config.ROTATE_THRESHOLD,"
        "      config.VISION_TEMPERATURE, config.CONTEXT_SUMMARY_COOLDOWN)"
        % (os.environ["XLLY_DATA"], ROOT)
    )
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    out = (p.stdout or "").strip()
    check("子进程里 load+apply 成功", p.returncode == 0 and len(out.split()) == 4,
          (p.returncode, out[-120:], (p.stderr or "")[-160:]))
    if len(out.split()) == 4:
        htc, rt, vt, cd = out.split()
        check("history_tool_chars 走配置能生效（2000）", htc == "2000", htc)
        check("rotate_threshold 走配置能生效（0.95）", rt == "0.95", rt)
        check("vision_temperature 默认 None（= 跟主温度走）", vt == "None", vt)
        # [2026-10-16 用户决定·砍掉治理] 原来第 4 个值取 CONTEXT_MAX_LEVEL（已删）→
        # 改取保留的压缩旋钮 CONTEXT_SUMMARY_COOLDOWN（60 秒防抖）。
        check("context_summary_cooldown 走配置能生效（60）", cd == "60.0", cd)

    print("\n[T3] TOML 序列化：None 不许被写成字符串 \"None\"（类型篡改）")
    from xlly_harness import config_loader as CL
    s = CL._toml_dumps({"a": {"b": None, "c": "", "d": 0.2, "e": True}})
    flat = s.replace("\n", " | ")
    check("None 键被跳过（不写）", "b = " not in s, flat)
    check("不许出现字符串 \"None\"", '"None"' not in s, flat)
    check("空串仍照写（'未设置'的合法表达）", 'c = ""' in s, flat)
    check("数值/布尔照写", "d = 0.2" in s and "e = true" in s, flat)

    print("\n[T4] 写盘后要广播（缓存失效）—— 别让设置改了不生效")
    # 由来：cli/highlight.reset_config_cache() 注释写着"配置改了以后调用"，
    # 但全仓无人调用 → /setup 里改 ui.paint 在当前进程永远不生效（要重启）。
    import tempfile as _tf
    hit = {"n": 0}

    def _cb():
        hit["n"] += 1

    check("能注册回调", CL.on_config_saved(_cb) is True, CL._SAVED_HOOKS)
    check("同一回调重复注册不叠加", CL.on_config_saved(_cb) is False, CL._SAVED_HOOKS)
    _p = os.path.join(_tf.mkdtemp(prefix="xlly-cfgknobs-"), "overlay.toml")
    ok, why = CL.save_overlay(_p, "ui", "paint", False)
    check("save_overlay 写入成功", ok is True, why)
    check("写盘后回调被调用了一次", hit["n"] == 1, hit)

    def _boom():
        raise RuntimeError("缓存坏了也不该拖累保存")

    CL.on_config_saved(_boom)
    ok2, why2 = CL.save_overlay(_p, "ui", "paint", True)
    check("回调抛错不影响保存结果", ok2 is True, why2)
    check("抛错的回调也被调用过（不静默跳过）", hit["n"] == 2, hit)

    from xlly_harness.cli import highlight as HL
    check("highlight 的失效回调真的注册了（接线守卫）",
          HL.reset_config_cache in CL._SAVED_HOOKS, CL._SAVED_HOOKS[-3:])
    HL._PAINT_ON = True
    HL.reset_config_cache()
    check("reset_config_cache 真的清了缓存", HL._PAINT_ON is None, HL._PAINT_ON)

    print("\n[T5] 权限级别的两条路径必须同优先级（含旧别名）")
    # 由来：apply() 主路径是「permission.level → agent.permission_level → 现值」，
    # 但 normalize 导入失败时的 except 兜底只读 permission.level ——
    # 只写了旧别名的用户会被**悄悄降级成 auto**。这里把兜底路径也钉住。
    import json as _json
    import sys as _sys
    code = (
        "import sys, json; sys.path.insert(0, %r)\n"
        "class _Boom:\n"
        "    def __getattr__(self, k):\n"
        "        raise ImportError('炸')\n"
        "sys.modules['xlly_harness.safety.permission'] = _Boom()\n"
        "from xlly_harness import config as C\n"
        "cfg = {'openai': {}, 'agent': {'permission_level': 'readonly'}}\n"
        "C.apply(cfg)\n"
        "print(C.PERMISSION_LEVEL)\n" % ROOT
    )
    p5 = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=300)
    got5 = (p5.stdout or "").strip().splitlines()[-1:] or [""]
    check("兜底路径也认旧别名 agent.permission_level（readonly）",
          got5[0] == "readonly", (p5.returncode, got5, (p5.stderr or "")[-160:]))
    _ = _json, _sys

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("config 旋钮守卫全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
