# -*- coding: utf-8 -*-
"""T5 策略目录回归：12 个真实策略、xlly 在、peers 不在、硬校验、路由建议。"""
import atexit
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-catalog-")

HERE = os.path.dirname(os.path.abspath(__file__))
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根
sys.path.insert(0, os.path.dirname(HERE))

from xlly_harness import config_loader as CL  # noqa: E402
from xlly_harness import config as C  # noqa: E402

C.apply(CL.load())

from xlly_harness.arch import catalog  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def main():
    print("T5 策略目录回归")
    ns = catalog.names()
    check("12 个策略", len(ns) == 12, ns)
    check("xlly 在", "xlly" in ns, ns)
    check("peers 不在", "peers" not in ns, ns)
    check("目录校验通过", catalog.validate_catalog() == [],
          catalog.validate_catalog())
    check("cascade 是 code 策略",
          (catalog.describe("cascade").get("verification") == "code"),
          catalog.describe("cascade"))
    check("tournament 是 code 策略",
          (catalog.describe("tournament").get("verification") == "code"),
          catalog.describe("tournament"))
    # 硬校验：故意把 cascade 的 verifier 拿掉
    bad = {k: dict(v) for k, v in catalog.STRATEGIES.items()}
    bad["cascade"]["verifier"] = None
    check("cascade 缺 verifier 被拒", bool(catalog.validate_catalog(bad)),
          catalog.validate_catalog(bad))
    # 路由建议（不接线，默认 react）
    check("空特征 -> react", catalog.route({}) == "react", catalog.route({}))
    check("peers -> fleet", catalog.route({"peers": True}) == "fleet")
    check("高风险 -> cascade", catalog.route({"risk": "high"}) == "cascade")
    check("多候选 -> tournament",
          catalog.route({"candidates": 2}) == "tournament")
    check("紧预算 -> frugal", catalog.route({"budget": "tight"}) == "frugal")
    check("跨平台 -> port",
          catalog.route({"platforms": ["win", "linux"]}) == "port")
    # 硬校验：运行期被摘掉 verifier 的 code 策略，路由必须退回 react。
    _orig = catalog.STRATEGIES["cascade"]["verifier"]
    try:
        catalog.STRATEGIES["cascade"]["verifier"] = None
        check("缺 verifier 不许被路由",
              catalog.route({"risk": "high"}) == "react",
              catalog.route({"risk": "high"}))
    finally:
        catalog.STRATEGIES["cascade"]["verifier"] = _orig
    print()
    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("[ok] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
