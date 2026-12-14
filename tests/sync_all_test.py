# -*- coding: utf-8 -*-
"""三端同步编排：阶段顺序、预演、缺设备跳过、真执行失败语义。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from scripts import xlly_sync_all as S  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class Resp:
    returncode = 0


def main():
    a = S.Args(go=True)
    steps = S.build_steps(a)
    check("四阶段齐全", len(steps) == 4, [s.name for s in steps])
    check("手机代码优先本机<->云",
          steps[0].needs == "adb" and steps[1].needs == "adb"
          and steps[2].needs == "ssh" and steps[3].needs == "ssh",
          [(s.name, s.needs) for s in steps])
    check("真执行命令带 --go",
          "--go" in steps[0].cmd and "--go" in steps[1].cmd
          and "--go" not in steps[2].cmd, [s.cmd for s in steps[:3]])
    check("--with-db 只进云端数据", any("--with-db" in s.cmd for s in
                                        S.build_steps(S.Args(go=True, with_db=True))[3:]))
    check("--no-phone 只剩云", all(s.needs == "ssh" for s in
                                  S.build_steps(S.Args(go=True, no_phone=True))))
    check("--no-cloud 只剩手机", all(s.needs == "adb" for s in
                                    S.build_steps(S.Args(go=True, no_cloud=True))))
    check("--only code 不含数据", all("data_sync" not in " ".join(s.cmd)
                                      for s in S.build_steps(S.Args(go=True, only="code"))))

    calls = []

    def fake(cmd, cwd=None):
        calls.append(cmd)
        return Resp()

    rc = S.main(["--go"], runner=fake, available={"adb": True, "ssh": True})
    check("真执行四步全走", rc == 0 and len(calls) == 4, (rc, len(calls)))
    rc2 = S.main(["--go"], runner=fake, available={"adb": False, "ssh": True})
    check("缺 adb 真执行不假装完成", rc2 == 3, rc2)
    calls.clear()
    rc3 = S.main(["--list"], runner=fake, available={})
    check("--list 不执行", rc3 == 0 and not calls, calls)
    calls.clear()
    rc4 = S.main([], runner=fake, available={"adb": True, "ssh": True})
    check("默认预演不写", rc4 == 0 and len(calls) == 4, (rc4, len(calls)))
    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\n三端同步编排测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())