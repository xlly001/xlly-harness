#!/usr/bin/env python3
"""自动审批安全 P0 回归测试（纯函数，不起服务）。

锁死 [2026-11-01 安全 P0]：
  默认配置（PERMISSION_AUTO.default=ask / max_risk=caution / PERMISSION_LEVEL=auto）
  下，危险/极危操作必须被询问（action=="ask"），不得静默自动批准。
  低风险（safe / caution）仍由规则6（risk<=max_risk）自动放行 —— 即决策「仅低风险 allow」。

真实路径实测：run_shell 的 "rm -rf /" 经 classifier 定为 dangerous，规则6 不放行、
规则7（已修为兜底询问）拦截 → ask。普通 echo 仍 allow。

用法：python tests/auto_approve_security_test.py    （退出码 0 = 全通过）
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllyaasec-")
os.environ["XLLY_TEST"] = "1"

from xlly_harness import config as C                      # noqa: E402
from xlly_harness.safety import auto_approve as A          # noqa: E402

# 钉死默认配置场景（与发布默认一致）
C.PERMISSION_LEVEL = "auto"
C.PERMISSION_AUTO = {
    "enabled": True,
    "default": "ask",
    "max_risk": "caution",
    "dev": False,
    "audit": False,   # 测试不落盘审计
    "protect": False,
    "deny_tools": [],
    "allow_tools": [],
}

fails = []


def check(name, cond, detail=""):
    if cond:
        print("  ✓ %s" % name)
    else:
        print("  ✗ %s  %s" % (name, detail))
        fails.append(name)


print("[auto_approve 安全 P0] 默认配置下危险操作必须询问")

# 1) 危险/极危在默认配置下必须询问（fail-open 修复的核心断言，风险显式传入）
for risk in ("dangerous", "critical"):
    res = A.evaluate(tool_name="run_shell", args={"command": "rm -rf /"}, risk=risk)
    check("default: risk=%s -> ask" % risk, res.get("action") == "ask",
          "got %r" % (res,))

# 2) 低风险（safe/caution）仍由规则6自动放行（决策「仅低风险 allow」）
for risk in ("safe", "caution"):
    res = A.evaluate(tool_name="run_shell", args={"command": "echo hi"}, risk=risk)
    check("default: risk=%s -> allow" % risk, res.get("action") == "allow",
          "got %r" % (res,))

# 3) 真实分类器下的 rm -rf / 必须被询问（run_shell 会抽取命令串定级为 dangerous）
res = A.evaluate(tool_name="run_shell", args={"command": "rm -rf /"}, risk=None)
check("real classify: run_shell 'rm -rf /' -> ask",
      res.get("action") == "ask",
      "got %r" % (res,))
print("  · run_shell 'rm -rf /' 真实分类：action=%s rule=%s reason=%s"
      % (res.get("action"), res.get("rule"), res.get("reason")))

# 4) 普通低危命令仍放行（不被过度拦截）
res = A.evaluate(tool_name="run_shell", args={"command": "echo hello"}, risk=None)
check("real classify: run_shell 'echo hello' -> allow",
      res.get("action") == "allow",
      "got %r" % (res,))

if fails:
    print("\n[FAIL] %d 项未通过：%s" % (len(fails), fails))
    sys.exit(1)
print("\n[PASS] auto_approve 安全 P0 回归全通过")
sys.exit(0)
