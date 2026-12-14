# -*- coding: utf-8 -*-
"""数据根上报测试：来源如实、分歧告警会触发（读错库是静默事故，必须可见）。

运行：python tests/root_report_test.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_root_test_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def t1_origin():
    print("T1 来源如实：XLLY_DATA / XLLY_ROOT / portable / home 各有其名")
    from xlly_harness import config as c

    check("当前来源是 XLLY_DATA", c.root_origin() == "XLLY_DATA", c.root_origin())
    r = c.root_report()
    check("上报里有 root/origin/divergence 三个键",
          {"root", "origin", "divergence"} <= set(r), list(r))
    check("root 与实际数据根一致", r["root"] == c.ROOT_DIR, r["root"])
    check("来源与数据目录相符",
          os.path.abspath(r["root"]).lower()
          == os.path.abspath(os.environ["XLLY_DATA"]).lower(), r["root"])


def t2_divergence_warns():
    print("T2 另一个数据根有内容时告警（这就是『读空库却没提示』的那个坑）")
    from xlly_harness import config as c

    saved_home = c.HOME
    fake = tempfile.mkdtemp(prefix="xlly_fake_home_")
    try:
        c.HOME = fake
        other = os.path.join(fake, ".xlly_harness")
        os.makedirs(other, exist_ok=True)
        check("另一个根为空时不告警",
              not (c.root_report() or {}).get("divergence"), c.root_report())
        # [2026-10-17 新增] 空 sessions 目录不算"有内容"（用户实测踩到的误报：
        # home 侧只剩一个空 sessions/，每次启动却报"另一个数据根也有内容"）。
        os.makedirs(os.path.join(other, "sessions", "default"), exist_ok=True)
        check("只有空 sessions 目录 -> 不告警",
              not (c.root_report() or {}).get("divergence"), c.root_report())
        sess_file = os.path.join(other, "sessions", "default", "chat-x.json")
        with open(sess_file, "w", encoding="utf-8") as f:
            f.write("[]")
        r = c.root_report()
        check("sessions 里真有会话 -> 告警且点名 sessions",
              "sessions" in (r.get("divergence") or ""), r)
        os.remove(sess_file)
        with open(os.path.join(other, "lessons.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        r = c.root_report()
        check("另一个根有经验库 -> 告警", bool(r.get("divergence")), r)
        check("告警里点名了那个目录", other in r.get("divergence", ""), r)
        check("告警里给了排查方向",
              "XLLY_DATA" in r.get("divergence", ""), r)
    finally:
        c.HOME = saved_home


if __name__ == "__main__":
    t1_origin()
    t2_divergence_warns()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")