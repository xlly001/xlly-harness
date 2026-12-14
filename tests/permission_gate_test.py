#!/usr/bin/env python3
r"""权限闸门矩阵测试（纯函数，不起服务）。

由来（2026-10-05 实测发现的真 bug）：
  1) `auto_approve` 在 `decide()` **最前面**执行，而其默认配置是
     `default=allow / max_risk=critical / dev=True` —— 于是 **manual 档形同虚设**：
     实测一次 HTTP 调用 `set_permission(full)` 被自动放行并生效，随后危险命令照跑。
  2) 代码注释与 `get_permission` 的文案都写着「开发方向：任何档位都要确认」，
     但 `dev=True` 默认值把 `self_write_file` / `plugin_create` 这类直接改自身的工具也自动放行了。
  3) 安全策略类工具（`set_permission` / `set_auto_approve` / `set_config`）当时不在任何
     保护集合里 —— 它们改的就是安全策略本身，属于"提权"。

本测试锁住修好后的矩阵：
  · manual：只读放行，其余（含开发方向/安全策略类）一律要确认；
  · auto：安全操作放行，谨慎及以上要确认；开发方向/安全策略类**仍要确认**（除非显式 dev=true）；
  · full：正常操作放行，但开发方向/安全策略类仍要确认；
  · 显式 `[permission.auto] dev = true` 时，开发方向才恢复自动批（知情选择）；
  · 关掉自动审批后，一切回落到档位逻辑。

用法：python tests/permission_gate_test.py    （退出码 0 = 全通过）
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# [2026-11-07 修·隔离] 原来用 setdefault 继承外部 XLLY_DATA：整跑 QUICK
# 时它指向共享沙箱，前面套件留下的 goal 自续状态（"全程不打断"）会让
# 本用例 20 项断言集体跑偏（实测 56/76）。改为在外部沙箱下再开一个
# 独立子目录：既不碰真实数据根，也不受其他套件残留影响。
_root = os.environ.get("XLLY_DATA") or ""
os.environ["XLLY_DATA"] = tempfile.mkdtemp(
    prefix="xllyperm-", dir=_root if os.path.isdir(_root) else None)
os.environ["XLLY_TEST"] = "1"

from xlly_harness import config as C                      # noqa: E402
from xlly_harness.safety import auto_approve as A          # noqa: E402
from xlly_harness.safety import permission as P            # noqa: E402

C.SAFETY_SENTINEL = False          # 关掉语义复核：测试不联网、不依赖模型

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


def decide(level, tool, args=None):
    C.PERMISSION_LEVEL = level
    return P.decide(tool, args or {})


def action(level, tool, args=None):
    return decide(level, tool, args).get("action")


# 恢复默认自动审批配置（模拟出厂 + 用户显式 max_risk=critical 那份）
def reset_auto(**over):
    base = {"enabled": True, "default": "allow", "max_risk": "critical",
            "dev": False, "audit": False, "protect": False,
            "deny_tools": [], "allow_tools": []}
    base.update(over)
    C.PERMISSION_AUTO = base


DANGER = {"command": "rm -rf /tmp/definitely-not-exist"}
WRITE = {"path": os.path.join(tempfile.gettempdir(), "perm-probe-新文件.txt")}

reset_auto()

# ── manual：只读放行，其余都要问
check("manual · read_file 放行", action("manual", "read_file", {"path": "a.txt"}) == "allow")
for tool, args in (("write_file", WRITE), ("run_shell", DANGER),
                   ("self_write_file", {"path": "x.py"}),
                   ("set_permission", {"level": "full"}),
                   ("set_auto_approve", {"word": "开启"}),
                   ("set_config", {"key": "permission.level", "value": "full"})):
    check("manual · %s 必须确认（不能被自动审批放行）" % tool,
          action("manual", tool, args) == "confirm")

# ── auto：安全放行；开发方向/安全策略类仍要确认；危险命令按用户显式 max_risk 放行
check("auto · read_file 放行", action("auto", "read_file", {"path": "a.txt"}) == "allow")
check("auto · run_shell(危险) 按显式 max_risk=critical 放行",
      action("auto", "run_shell", DANGER) == "allow")
for tool, args in (("self_write_file", {"path": "x.py"}),
                   ("set_permission", {"level": "full"}),
                   ("set_auto_approve", {"word": "开启"})):
    check("auto · %s 仍要确认（开发方向/安全策略）" % tool, action("auto", tool, args) == "confirm")

# ── full：正常放行，但开发方向/安全策略类仍要确认
check("full · write_file 放行", action("full", "write_file", WRITE) == "allow")
check("full · set_permission 仍要确认", action("full", "set_permission", {"level": "full"}) == "confirm")
check("full · self_write_file 仍要确认", action("full", "self_write_file", {"path": "x.py"}) == "confirm")

# ── 显式 dev=true：开发方向恢复自动批（知情选择）
reset_auto(dev=True)
check("显式 dev=true · self_write_file 自动放行",
      action("auto", "self_write_file", {"path": "x.py"}) == "allow")
reset_auto()

# ── 关掉自动审批：一切回落到档位逻辑
reset_auto(enabled=False)
check("自动审批关闭 · manual 下 write_file 要确认", action("manual", "write_file", WRITE) == "confirm")
check("自动审批关闭 · manual 下 read_file 放行", action("manual", "read_file", {"path": "a.txt"}) == "allow")
check("自动审批关闭 · full 下 write_file 放行", action("full", "write_file", WRITE) == "allow")
reset_auto()

# ── [2026-10-12 补] agent's lang：跨设备工具必须**不被闸门拦**
# 实测事故：云 agent 想用 agents_lang / peer_* 跟别的设备说话，被审批门拦了三次
# （无 TTY 的服务器上没人能点"允许"），只好绕过工具直接调 transport。
# 这些工具本机零副作用（只给名册内对端发签名消息），风险表里必须显式判成 safe。
from xlly_harness.safety import classifier as K                            # noqa: E402
for tool in ("agents_lang", "peer_list", "peer_ask", "peer_notify",
             "peer_task", "peer_broadcast"):
    lvl, why = K.classify(tool, {})
    check("agent's lang · %s 判为 safe（%s）" % (tool, why), lvl == "safe", lvl)
    check("agent's lang · %s 在 auto 档不被拦（allow，不是 confirm）" % tool,
          action("auto", tool, {}) == "allow", action("auto", tool, {}))

# ── 保护集合本身：安全策略类工具确实在 DEV_TOOLS 里
for t in ("set_permission", "set_auto_approve", "set_config"):
    check("POLICY 工具 %s 在 DEV_TOOLS（任何档位都要确认）" % t, t in P.DEV_TOOLS)

# ── [2026-10-11 新增] 提问必须说清"会改什么 / 改了会怎么样"（主人点名要求）
from xlly_harness.safety import impact as IMP              # noqa: E402

C.SAFETY_SENTINEL = False
_q1 = IMP.question("run_shell",
                   {"command": r"cd /d L:\repo && python C:\Temp\xlly_fix_danger.py"},
                   {"level": "full", "reason": "开发方向（改自身代码）"})
check("提问 · 含『会做什么』", "会做什么" in _q1)
check("提问 · 含『会改动』", "会改动" in _q1)
check("提问 · 含『影响面』与『能不能回滚』", "影响面" in _q1 and "能不能回滚" in _q1)
check("提问 · 含『批准后』", "批准后" in _q1)
check("提问 · 含『拒绝后』", "拒绝后" in _q1)
check("提问 · 看不出影响时如实说（不编结论）",
      ("看不" in _q1) and ("脚本" in _q1))
check("提问 · 命令原文不再被截到 120 字（长命令也全给）",
      "xlly_fix_danger.py" in _q1 and "…（还有" not in _q1)
check("提问 · 带上『为什么问你』", "为什么问你" in _q1)

_q2 = IMP.question("delete_file", {"path": "docs/old.md"}, {"level": "full"})
check("删除类 · 明说不可逆", "不可逆" in _q2)
_q3 = IMP.question("write_file", {"path": "x.py", "content": "a" * 10}, {"level": "full"})
check("写入类 · 写明目标与写入长度", "x.py" in _q3 and "写入长度" in _q3)

_d1 = IMP.describe("run_shell", {"command": "git status && ls"})
check("只读命令 · 判成只读且无改动",
      "只读" in _d1["what"] and _d1["reversible"] == "无改动", _d1["what"])
_d2 = IMP.describe("run_shell", {"command": "rm -rf xlly_harness/__cache__ 2>/dev/null"})
check("重定向到 /dev/null · 不算『写入』", "写入/覆盖" not in _d2["what"], _d2["what"])
check("缓存删除 · 与删源码分开说", "缓存" in (_d2["what"] + " ".join(_d2["changes"])),
      _d2["changes"])
_d3 = IMP.describe("run_shell", {"command": "python tests/arch_xlly_test.py"})
check("跑仓库测试 · 判成『跑测试』而不是『未知脚本』",
      "测试" in _d3["what"], _d3["what"])
check("跑测试 · 回滚口径写『无改动』", _d3["reversible"].startswith("无改动"), _d3["reversible"])

# ── [2026-10-15 新增] 安全判定出错时必须 **fail-closed**（本轮实跑改的三处）──
# 原来：registry._permission_gate 的 import/decide/request_approval 异常一律
# `return None`（=放行）；parallel_tools._permission_filter 同样放行，且审批异常
# 直接外抛（整批工具作废）。安全模块出问题时"当作没这道闸"是错的方向。
from xlly_harness.tools import registry as R                              # noqa: E402
from xlly_harness.agent import parallel_tools as PT                       # noqa: E402

_orig_decide, _orig_req = P.decide, P.request_approval
_CALL = [{"id": "call_1",
          "function": {"name": "run_shell", "arguments": '{"command":"echo hi"}'}}]


def _boom(*a, **k):
    raise RuntimeError("模拟权限模块抽风")


try:
    P.clear_approved()
    P.decide = _boom
    C.PERMISSION_LEVEL = "auto"
    _deny = R._permission_gate("run_shell", {"command": "echo hi"})
    check("fail-closed · registry 闸门在 decide 抛错时必须拒绝（原来放行）",
          _deny is not None, repr(_deny)[:90])
    check("fail-closed · 拒绝原因可读且点明不是工具故障",
          bool(_deny) and "权限" in _deny and "不是工具故障" in _deny, repr(_deny)[:90])
    _ok_list, _deny_list = PT._permission_filter(list(_CALL))
    check("fail-closed · parallel_tools 在 decide 抛错时不得放行",
          _ok_list == [], _ok_list)
    check("fail-closed · 并要回一条拒绝结果给模型（配对不能断）",
          len(_deny_list) == 1 and _deny_list[0][0] == "call_1", _deny_list)

    P.decide = _orig_decide
    P.request_approval = _boom
    # 注意档位：auto 档下 write_file 会被自动审批**直接放行**，根本走不到审批通道
    # （第一版就写错了这个前提）。manual 档下非只读操作必须问 → 才会经过
    # request_approval，这条断言才真的覆盖那条路径。
    C.PERMISSION_LEVEL = "manual"
    _deny2 = R._permission_gate("write_file", {"path": "x.txt", "content": "y"})
    check("fail-closed · registry 闸门在审批通道抛错时必须拒绝",
          _deny2 is not None, repr(_deny2)[:90])
    _ok2, _deny2_list = PT._permission_filter([{
        "id": "call_2",
        "function": {"name": "write_file",
                     "arguments": '{"path":"x.txt","content":"y"}'}}])
    check("fail-closed · 审批通道抛错时不得放行、也不许异常外抛",
          _ok2 == [] and len(_deny2_list) == 1, (_ok2, _deny2_list))
finally:
    P.decide, P.request_approval = _orig_decide, _orig_req
    P.clear_approved()

# ── [2026-10-16 新增] 档位必须**真贯通**（用户实测两条抱怨）───────────────────
#   ① "明明是 full 完全权限，但是还要用户确认" —— 原来 `deny_tools`/`protect`/
#      `force_ask` 三层无视档位，任何级别都要拍板（与 permission.py 文档
#      "full 一律放行、不打扰用户，唯一例外是开发方向" 自相矛盾）；
#   ② 反向的安全漏洞：`is_dev_action()` 只认工具名单与 shell 正则，
#      **用 write_file 改 xlly_harness/**/*.py 认不出来** → auto/full 下被自动放行。
_lv_before = C.PERMISSION_LEVEL
try:
    for _lv in ("full", "auto", "manual"):
        C.PERMISSION_LEVEL = _lv
        _d = P.decide("write_file",
                      {"path": os.path.join(ROOT, "xlly_harness", "agent", "loop.py"),
                       "content": "x"})
        check("%s 档 · 改自身代码必须确认（文档：任何级别都不放行）" % _lv,
              _d.get("action") == "confirm", _d)

    C.PERMISSION_LEVEL = "full"
    _scan = P.decide("run_shell", {"command": "nmap -sT 10.0.0.0/24"})
    check("full 档 · 高危操作不再打断用户", _scan.get("action") == "allow", _scan)
    check("full 档 · 放行也要留痕（rule=full_auto）",
          "full_auto" in str(_scan.get("reason") or ""), _scan.get("reason"))

    C.PERMISSION_LEVEL = "auto"
    check("auto 档 · 高危操作仍要确认",
          P.decide("run_shell", {"command": "nmap -sT 10.0.0.0/24"}).get("action") == "confirm")
    C.PERMISSION_LEVEL = "manual"
    check("manual 档 · 有副作用的普通写仍要确认",
          P.decide("write_file", {"path": "user-notes.txt", "content": "y"}).get("action") == "confirm")
    check("manual 档 · 只读仍放行",
          P.decide("read_file", {"path": "user-notes.txt"}).get("action") == "allow")

    # is_dev_action：代码树里的写算"改自己"，用户数据/插件/临时文件**不算**
    for _p, _want in ((os.path.join(ROOT, "xlly_harness", "agent", "loop.py"), True),
                      (os.path.join(ROOT, "scripts", "xlly_pack.py"), True),
                      (os.path.join(C.ROOT_DIR, "notes.txt"), False),
                      (os.path.join(C.PLUGIN_DIR, "myplug.py"), False),
                      (os.path.join(ROOT, "runtime", "tmp", "a.txt"), False)):
        check("is_dev_action(%s) == %s" % (os.path.basename(_p), _want),
              P.is_dev_action("write_file", {"path": _p}) is _want,
              P.is_dev_action("write_file", {"path": _p}))

    # [2026-10-16 真跑抓到的误报] shell 里**只读 + 重定向**的命令不许被当成"改自身代码"：
    # 第二版规则把 `>>?` 也算写 → `find ... 2>&1`、`dir ... >nul` 全被误判 →
    # 真跑时一路"待批准/被拒"，把正常回合卡死（用户原话"非常耽误工作"）。这里钉死。
    for _cmd, _want in (("find %s -name *.py 2>&1" % ROOT, False),
                        ("ls xlly_harness", False),
                        ("grep -rn TODO xlly_harness", False),
                        ("du -sh xlly_harness", False),
                        ("rm -f xlly_harness/agent/loop.py", True),
                        ("python -c \"open('xlly_harness/x.py','w')\"", True),
                        ("git commit -m x", False),
                        ("git add xlly_harness/agent/loop.py && git commit -m x", True)):
        check("is_dev_action(shell: %s) == %s" % (_cmd[:32], _want),
              P.is_dev_action("run_shell", {"command": _cmd}) is _want,
              P.is_dev_action("run_shell", {"command": _cmd}))
except Exception as _e:                                            # noqa: BLE001
    check("档位矩阵不抛异常", False, "%s: %s" % (type(_e).__name__, _e))
finally:
    C.PERMISSION_LEVEL = _lv_before

# ── [2026-11-09 修·实跑审计 H9] 反向证明：未登记 = 最高风险，且旋钮绕不过 ──
#   审计实测旧行为：未登记工具默认 risk=safe → auto/full 直接放行；
#   本次收紧后必须**无条件**人工确认，同时已登记工具不受这道闸影响。
_lv_before_h9 = C.PERMISSION_LEVEL
_auto_before_h9 = dict(C.PERMISSION_AUTO)
try:
    # 把用户能拉的旋钮全拉到最松：max_risk=critical / dev=true / allow_tools 点名
    reset_auto(max_risk="critical", dev=True, allow_tools=["brand_new_tool_xyz"])
    for _lv in ("manual", "auto", "full"):
        C.PERMISSION_LEVEL = _lv
        _u = P.decide("brand_new_tool_xyz", {})
        check("H9 · %s 档 + 全松旋钮 · 未登记工具仍要确认" % _lv,
              _u.get("action") == "confirm", _u)
        check("H9 · %s 档 · 未登记工具的 risk 必须是最高档" % _lv,
              _u.get("risk") == "critical", _u.get("risk"))

    # 同一批里已登记的工具不得被这道闸误伤（auto/full 下按登记值放行）
    for _lv in ("auto", "full"):
        C.PERMISSION_LEVEL = _lv
        for _t, _a in (("read_file", {"path": "a.txt"}),
                       ("write_file", {"path": "user-notes.txt", "content": "y"}),
                       ("run_shell", {"command": "ls -la"})):
            check("H9 · %s 档 · 已登记 %s 不被额外拦截" % (_lv, _t),
                  P.decide(_t, _a).get("action") == "allow", P.decide(_t, _a))
    # manual 档的既有契约不变：只读放行，其余照常确认（不是被 H9 闸改的）
    C.PERMISSION_LEVEL = "manual"
    check("H9 · manual 档 · read_file 仍是 allow",
          P.decide("read_file", {"path": "a.txt"}).get("action") == "allow")
    check("H9 · manual 档 · write_file 仍是 confirm（既有契约）",
          P.decide("write_file", {"path": "user-notes.txt", "content": "y"}).get("action") == "confirm")
finally:
    C.PERMISSION_AUTO = _auto_before_h9
    C.PERMISSION_LEVEL = _lv_before_h9

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    # [0.44.2 修] detail 可能是 bool/None（例如 `is_dev_action(...) is True` 的实值），
    # 直接 `"  " + d` 会在**失败时**抛 TypeError，把「1 项断言失败」变成
    # 「整个套件异常退出」——失败详情反而看不到。统一转 str。
    print(("ok  " if ok else "X   ") + n.ljust(w)
          + (("  " + str(d)) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)