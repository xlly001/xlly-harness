#!/usr/bin/env python3
"""接口健壮性回归：非法入参不该 500，也不该静默存坏数据。

为什么需要它：
    2026-10-01 审计发现一批「传错类型就崩」的接口——`priority="abc"` 让
    `int()` 抛 ValueError 且没兜住，连接被直接断开（客户端什么提示都没有）；
    `update` 对不存在的 id 恒返回成功；`sessions.switch` 传对象 500；
    `events.add` 把字符串 params 原样落库，存进去就是坏数据。
    这类问题在正常路径下永远不出现，只有真实用户手滑才暴露，所以必须
    用真实 HTTP 请求打一遍。

前置：
    服务需要在跑（默认 http://127.0.0.1:8765）。
      bash restart_server.sh        # 或 python -m xlly_harness.server.app
    端口不同时用环境变量覆盖：
      BASE=http://127.0.0.1:8799 python3 tests/api_robustness_test.py

用法：
    python3 tests/api_robustness_test.py

注意：会创建并清理自己的测试数据（任务 / 事件规则），不留残留。
"""
import json
import sys
import urllib.request
import urllib.error

import os as _os

B = _os.environ.get("BASE", "http://127.0.0.1:8765")
PASS = []
FAIL = []

# [2026-10-01 P4] 前置检测：本测试打的是真实 HTTP 接口，服务没起时
# 所有用例都会失败、看起来像代码坏了。先探一下，不可达就明确跳过，
# 不让「环境没准备好」冒充「代码坏了」。
try:
    with urllib.request.urlopen(B + "/v1/status", timeout=5) as _resp:
        _alive = _resp.status == 200
except Exception:
    _alive = False
if not _alive:
    print("=" * 46)
    print("[跳过] 后端服务不可达：%s" % B)
    print("       本测试需要真实服务在跑（bash restart_server.sh）")
    print("=" * 46)
    sys.exit(0)


def call(path, payload=None, method=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        B + path, data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {}
    except Exception as e:
        return 0, {"_raw": str(e)}


def check(name, got, want):
    ok = got == want
    (PASS if ok else FAIL).append((name, got, want))
    print("  [%s] %s  got=%r want=%r" % ("ok" if ok else "!!", name, got, want))


print("=== 1. tasks.add：非数字 priority（原来断连接）===")
st, d = call("/v1/tasks/add", {"title": "audit-x", "priority": "abc"})
check("非数字 priority 应 400", st, 400)

print("=== 2. tasks.add：正常路径，id 应为字符串 ===")
st, d = call("/v1/tasks/add", {"title": "audit-probe", "note": "auto"})
check("新增应 200", st, 200)
tid = d.get("id")
check("id 是字符串", isinstance(tid, str) and bool(tid), True)
print("     id =", repr(tid))

print("=== 3. tasks.update：不存在的 id（原来恒返回成功）===")
st, d = call("/v1/tasks/update", {"id": "nope-9999", "status": "done"})
check("不存在应 404", st, 404)

if tid:
    print("=== 4. tasks.update：非法 status ===")
    st, d = call("/v1/tasks/update", {"id": tid, "status": "乱写"})
    check("非法状态应 400", st, 400)

    print("=== 5. tasks.update：正常改 ===")
    st, d = call("/v1/tasks/update", {"id": tid, "status": "done"})
    check("正常更新应 200", st, 200)

print("=== 6. sessions.switch：name 传对象（原来 500）===")
st, d = call("/v1/sessions/switch", {"name": {"name": "x", "msgs": 3}})
check("对象 name 应 400", st, 400)

st, d = call("/v1/sessions/switch", {"name": "根本不存在的会话-xyz"})
check("不存在的会话应 404", st, 404)

print("=== 7. rag.search：query 传数字（原来 AttributeError）===")
st, d = call("/v1/rag/search", {"query": 12345})
check("数字 query 应 400 或 200", st in (400, 200), True)

print("=== 8. events.add：params 传字符串（原来静默存坏数据）===")
st, d = call("/v1/events/add", {"on": "audit.probe", "action": "vibrate",
                                "params": "not-a-dict"})
check("字符串 params 不应 500", st != 500, True)
print("     实际返回:", st, str(d)[:100])
eid = d.get("id") if st == 200 else None

print("=== 9. tasks.remove：不存在的 id ===")
st, d = call("/v1/tasks/remove", {"id": "nope-9999"})
check("删不存在应 404", st, 404)

# 清理
if tid:
    st, d = call("/v1/tasks/remove", {"id": tid})
    print("  清理任务 ->", st)
if eid:
    st, d = call("/v1/events/del", {"id": eid})
    print("  清理事件规则 ->", st)

print()
print("=" * 46)
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
for n, g, w in FAIL:
    print("  失败：%s  got=%r want=%r" % (n, g, w))

# [2026-10-01 P4] 退出码：此前只打印统计，失败也是 0，CI 看不见。
sys.exit(1 if FAIL else 0)
