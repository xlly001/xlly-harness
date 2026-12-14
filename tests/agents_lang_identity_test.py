# -*- coding: utf-8 -*-
"""分布式身份：status/hello/fleet 使用稳定 device_id。"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from xlly_harness import config
from xlly_harness.agents_lang import identity, service, fleet
from xlly_harness.server import routes_agents_lang

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix="xlly-agent-id-")
    old = config.ROOT_DIR
    try:
        config.ROOT_DIR = tmp
        did = identity.device_id()
        st = service.status_payload()
        check("status 带 device_id", st.get("device_id") == did, st)
        h = routes_agents_lang.hello()
        check("hello 带同一个 device_id", h.get("device_id") == did, h)
        rep = fleet.collect(timeout=0.1)
        check("fleet self 带 device_id",
              (rep.get("self") or {}).get("device_id") == did, rep.get("self"))
        check("连续调用稳定", identity.device_id() == did)
    finally:
        config.ROOT_DIR = old
        shutil.rmtree(tmp, ignore_errors=True)
    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\n分布式身份测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())