# -*- coding: utf-8 -*-
"""device_id：同数据根稳定、换数据根变化、损坏文件可恢复。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from xlly_harness.agents_lang import identity

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix="xlly-device-id-")
    tmp2 = tempfile.mkdtemp(prefix="xlly-device-id2-")
    try:
        a = identity.device_id(tmp)
        b = identity.device_id(tmp)
        check("格式合法", identity._is_valid(a), a)
        check("同数据根稳定", a == b, (a, b))
        check("文件已落盘", os.path.isfile(os.path.join(tmp, "device_id")))
        c = identity.device_id(tmp2)
        check("不同数据根不同", a != c, (a, c))
        with open(os.path.join(tmp, "device_id"), "w", encoding="utf-8") as f:
            f.write("bad id")
        d = identity.device_id(tmp)
        check("损坏后重新生成", identity._is_valid(d) and d != "bad id", d)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(tmp2, ignore_errors=True)
    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\ndevice_id 测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())