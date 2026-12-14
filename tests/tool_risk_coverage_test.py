"""L1 覆盖率闸门：运行时每个工具都必须有显式风险定级。

背景：`safety/classifier.py::is_registered()` 只认显式名单，未登记的会被
`decide()` 一律按 critical 强制确认（连 full 档也不放行）。2026-11-15 实测
604 个运行时工具里有 297 个落在这一档，于是「查一下磁盘也要点确认」。

这个闸门只验证一件事：**没有工具再落到「未登记」那一条上**。
它不删除、不重排任何表，也不改 `decide()`；发现缺口时打印缺的名字。

同时把定级表自身的完整性一起钉住（等级合法 / 依据非空 / 两表不重叠 /
别名与基名同级），避免「补了名字但依据是空的」这种形式登记。
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# [2026-11-16 修·static_scan_guard 红] 不用 `environ.setdefault` 决定落盘位置：
# 键已存在时不覆盖会写进调用方的共享/真实数据根，且 mkdtemp 照样执行留下孤儿目录
# （scripts/root_env_audit.py 的两条由来）。这里只读注册表/分级表，强制赋值即可。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_l1_risk_")

from xlly_harness.tools import ensure_loaded, registry          # noqa: E402
from xlly_harness.safety import classifier                      # noqa: E402
from xlly_harness.safety import permission                      # noqa: E402
from xlly_harness.safety import tool_risk_data                  # noqa: E402

CHECKS = []


def ck(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print("%s %s%s" % ("PASS" if cond else "FAIL", name,
                       ("  [" + detail + "]") if detail and not cond else ""))


def main():
    ensure_loaded()
    names = sorted(registry.list_all_names())
    missing = [n for n in names if not classifier.is_registered(n)]
    ck("运行时工具 100%% 已登记（%d 个）" % len(names), not missing,
       "未登记 %d 个：%s" % (len(missing), ", ".join(missing[:20])))

    safe_tbl = tool_risk_data.SAFE_TOOLS
    risk_tbl = tool_risk_data.RISK_TOOLS
    levels = {"safe", "caution", "dangerous", "critical"}
    bad_level = [n for n, (lv, _w) in risk_tbl.items() if lv not in levels]
    ck("风险表等级都合法", not bad_level, ", ".join(bad_level[:10]))
    empty_why = [n for n, (_lv, w) in risk_tbl.items() if not str(w).strip()]
    empty_why += [n for n, w in safe_tbl.items() if not str(w).strip()]
    ck("每条登记都写了依据", not empty_why, ", ".join(empty_why[:10]))
    overlap = sorted(set(safe_tbl) & set(risk_tbl))
    ck("只读表与风险表无重叠", not overlap, ", ".join(overlap[:10]))
    ck("只读条目确实进了 READONLY_TOOLS",
       all(n in permission.READONLY_TOOLS for n in safe_tbl))
    ck("风险条目确实进了 TOOL_RISK",
       all(n in classifier.TOOL_RISK for n in risk_tbl))
    ck("只读条目没有被塞进风险表",
       not [n for n in safe_tbl if n in classifier.TOOL_RISK])
    absent = [n for n in list(safe_tbl) + list(risk_tbl) if n not in names]
    ck("表里的名字都在运行时注册表里", not absent, ", ".join(absent[:10]))

    aliases = {"win_uia_click": "uia_click", "win_uia_dump": "uia_dump",
               "win_uia_find": "uia_find", "win_uia_input": "uia_input",
               "win_uia_wait": "uia_wait",
               "win_record_start": "record_start"}
    bad_alias = []
    for a, b in aliases.items():
        if not (classifier.is_registered(a) and classifier.is_registered(b)):
            bad_alias.append(a + "(未登记)")
            continue
        if classifier.classify(a, {})[0] != classifier.classify(b, {})[0]:
            bad_alias.append(a + "≠" + b)
    ck("别名与基名同级", not bad_alias, ", ".join(bad_alias))

    failed = [c for c in CHECKS if not c[1]]
    print("\n%d 项检查，%d 项失败" % (len(CHECKS), len(failed)))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
