#!/usr/bin/env python3
r"""`/v1/models` 只读一次配置的回归测试（纯函数，不起服务）。

由来（2026-10-05 延迟画像）：`/v1/models` 实测 P50 12ms（长连接口径），而响应体只有 8.8KB。
根因：接口对**每个厂商**各调一次 `models_catalog.all_models(key)`，而它内部每次都走
`custom_models()` -> `_cfg()` -> `config_loader.load()`（**读盘 + 合并 0.44ms**）——
16 个厂商合计 8.5ms。改成"自定义列表只算一次再传进去"后，进程内 8.5ms -> 0.61ms。

本测试锁住：一次接口调用里 `custom_models()` 至多被调用一次，且结果与逐厂商计算一致。

用法：python tests/models_catalog_once_test.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllymc-")
os.environ["XLLY_TEST"] = "1"

from xlly_harness import models_catalog as mc            # noqa: E402
from xlly_harness.server import routes_web                # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


# 1) 语义：注入的 custom 会被用上，不传则等价于自己算
injected = mc.custom_models()
provs = [p[0] for p in mc.list_providers()]
same = all([ (e.id, e.name, e.provider) for e in mc.all_models(p) ]
           == [ (e.id, e.name, e.provider) for e in mc.all_models(p, custom=injected) ]
           for p in provs)
check("注入 custom 与自算结果一致（语义不变）", same)

# 2) 关键：一次接口调用里 custom_models 至多调用一次
calls = {"n": 0}
_orig = mc.custom_models


def _counting(*a, **k):
    calls["n"] += 1
    return _orig(*a, **k)


mc.custom_models = _counting
try:
    routes_web.models_catalog_api()          # 预热（模块首次初始化可能各自一次）
    calls["n"] = 0
    res = routes_web.models_catalog_api()
    check("一次 /v1/models 里 custom_models 至多调用 1 次（修前 = 厂商数）",
          calls["n"] <= 1, "调用了 %d 次" % calls["n"])
    check("仍然返回了厂商列表", bool(res.get("providers")), str(res)[:80])
    check("仍然带 current.name", "current" in res and "name" in res["current"])
finally:
    mc.custom_models = _orig

# 3) 厂商数 > 1 时才有意义（否则这条优化没意义）
check("厂商数 > 1（优化确实有意义）", len(provs) > 1, "%d 个" % len(provs))

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)