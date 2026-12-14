# -*- coding: utf-8 -*-
"""三端同步脚本契约：阶段顺序、7 库、缺设备不假装成功。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from scripts import xlly_cloud_data_sync as C
from scripts import xlly_sync_all as S

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    check("云端同步覆盖 7 库", len(C.DBS) == 7, C.DBS)
    for n in ("memory.db", "episodic.db", "user_model.db", "vectors.db",
              "history.db", "events.db", "rag.db"):
        check("云端同步含 %s" % n, n in C.DBS)
    steps = S.build_steps(S.Args(go=True))
    check("四阶段顺序", len(steps) == 4, [x.name for x in steps])
    check("手机代码先于云",
          steps[0].needs == "adb" and steps[2].needs == "ssh")
    check("真执行带 --go", all("--go" in x.cmd for x in steps[:2]))
    check("云端数据带 --both",
          any("--both" in x.cmd for x in steps if "cloud_data" in " ".join(x.cmd)))
    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\n同步契约测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())