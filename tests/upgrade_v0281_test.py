# -*- coding: utf-8 -*-
"""0.28.1 升级回归：四条已修复的真缺陷 + 两条能力自愈。

为什么单独一个文件：这四条都不是"新功能"，而是**实测复现过的洞**，
没有回归测试就会再次静默退化（本项目的典型故障形态）。

覆盖：
  A. safety/permission._DEV_CMD_RE —— "改自身代码"判据（原先只认旧包名 xlly_agent）
  B. tools/files._append —— append_file 的写保护（原先三条保护一条都没有）
  C. server/app —— 未配 token 时的来源边界 + 对外绑定拒绝启动
  D. tools/registry.execute —— 冷启动自愈（子 agent 不调 get_tools 也能拿到工具）
  E. tools/discovery._find_tools —— 中文口语检索
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness import config  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402
from xlly_harness.safety import permission as P  # noqa: E402
from xlly_harness.tools import files as F  # noqa: E402
from xlly_harness.tools import _file_reads as FR  # noqa: E402
from xlly_harness.tools.registry import result_ok  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-52s %-8r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


# ══════════════ A. 改自身代码判据 ══════════════
print("\n[A] _DEV_CMD_RE：改自身源码必须判 dev")

MUST_BLOCK = [
    r"echo x >> xlly_harness/config.py",
    r"echo x >> L:\xlly-portable\xlly-harness\xlly_harness\config.py",
    r"rm -rf xlly_harness",
    r"rmdir /s /q xlly_harness\safety",
    r"mv xlly_harness/config.py /tmp/",
    r"sed -i 's/a/b/' xlly_harness/tools/shell.py",
    r"patch -p1 < xlly_harness.patch",
    # 旧包名必须继续有效（不能为了修新的把老的弄丢）
    r"rm -rf xlly_agent",
    r"sed -i 's/x/y/' xlly_agent/config.py",
]
MUST_PASS = [
    r"python -c \"import xlly_harness; print(1)\"",
    r"ls -la xlly_harness",
    r"grep -rn TODO xlly_harness/tools",
    r"git log --oneline -5",
    r"cat README.md",
    r"echo hello > /tmp/out.txt",
    r"pytest -q",
]
for c in MUST_BLOCK:
    check_true("拦下: " + c[:44], bool(P._DEV_CMD_RE.search(c)))
for c in MUST_PASS:
    check("放行: " + c[:44], bool(P._DEV_CMD_RE.search(c)), False)

check("is_dev_action(rm -rf xlly_harness)",
      P.is_dev_action("run_shell", {"command": r"rm -rf xlly_harness"}), True)
check("is_dev_action(ls xlly_harness)",
      P.is_dev_action("run_shell", {"command": r"ls xlly_harness"}), False)


# ══════════════ B. append_file 写保护 ══════════════
print("\n[B] append_file：新鲜度 / 确认 / 备份 三条保护")

WS = tmpdir("upgrade-append")
STATE["cwd"] = WS
_CFG_KEYS = ("FILES_DIFF_PREVIEW", "FILES_FRESHNESS_GUARD", "FILES_BACKUP")
_ORIG = {k: getattr(config, k) for k in _CFG_KEYS}


def tgt(name):
    return os.path.join(WS, name)


def wf(p, text):
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def rf(p):
    with open(p, "r", encoding="utf-8") as f:
        return f.read()


try:
    # B1: 没读过就想追加 -> 拒绝（原先直接写进去）
    config.FILES_FRESHNESS_GUARD = True
    config.FILES_DIFF_PREVIEW = False
    config.FILES_BACKUP = False
    p1 = wf(tgt("never_read.txt"), "origin\n")
    FR.forget(p1)
    out = F._append(p1, "extra\n")
    check_true("未读过 -> 拒绝", out.startswith("[错误]"), out[:60])
    check("内容未被改动", rf(p1), "origin\n")

    # B2: 读过 -> 放行
    F._read(p1)
    out = F._append(p1, "extra\n")
    check_true("读过 -> 放行", out.startswith("已追加"), out[:40])
    check("内容确实追加了", rf(p1), "origin\nextra\n")

    # B3: 读过之后被外部改动 -> 再次拒绝（新鲜度真的在起作用）
    F._read(p1)
    wf(p1, "someone else edited\n")
    out = F._append(p1, "again\n")
    check_true("外部改动后 -> 拒绝", out.startswith("[错误]"), out[:60])
    check("没覆盖别人的改动", rf(p1), "someone else edited\n")

    # B4: 开关能关掉（证明是开关在起作用，不是别的原因）
    config.FILES_FRESHNESS_GUARD = False
    p4 = wf(tgt("guard_off.txt"), "a\n")
    out = F._append(p4, "b\n")
    check_true("FILES_FRESHNESS_GUARD=False -> 放行", out.startswith("已追加"), out[:40])
    config.FILES_FRESHNESS_GUARD = True

    # B5: 工作区外 + 备份开关 -> 留 .bak
    config.FILES_BACKUP = True
    outside = tmpdir("upgrade-append-outside")
    p5 = wf(os.path.join(outside, "cfg.txt"), "keep\n")
    F._read(p5)
    out = F._append(p5, "appended\n")
    baks = [n for n in os.listdir(outside) if ".bak-" in n]
    check_true("工作区外追加留了备份", out.startswith("已追加") and len(baks) >= 1,
               "bak=%s" % baks)
finally:
    for k, v in _ORIG.items():
        setattr(config, k, v)
    STATE["cwd"] = os.getcwd()


# ══════════════ C. HTTP 服务端来源边界 ══════════════
print("\n[C] server/app：未配 token 时只信任回环")

# 语义级验证（不起服务、不占端口）：直接看实现是否收口到回环判定。
with open(os.path.join(ROOT, "xlly_harness", "server", "app.py"),
          "r", encoding="utf-8") as f:
    APP_SRC = f.read()
check_true("_authorized 未配 token 时走回环判定",
           "return self._is_loopback_client()" in APP_SRC)
check_true("存在 _is_loopback_client 实现",
           "def _is_loopback_client(self)" in APP_SRC)
check_true("对外绑定且无 token -> 拒绝启动",
           "拒绝启动：监听" in APP_SRC and "SystemExit(2)" in APP_SRC)
check_true("旧行为『未配 token 直接 return True』已消失",
           "if not tok:\n            return True" not in APP_SRC)

# 行为级验证：伪造一个最小 handler，替换 client_address 后调真方法。
import importlib  # noqa: E402
_APP = importlib.import_module("xlly_harness.server.app")


class _FakeHandler(_APP._Handler if hasattr(_APP, "_Handler") else object):
    pass


_HandlerCls = None
for _n in dir(_APP):
    _o = getattr(_APP, _n)
    if isinstance(_o, type) and hasattr(_o, "_is_loopback_client"):
        _HandlerCls = _o
        break

if _HandlerCls is None:
    check_true("找到 handler 类", False, "没找到带 _is_loopback_client 的类")
else:
    def _mk(addr):
        h = _HandlerCls.__new__(_HandlerCls)
        h.client_address = (addr, 12345)
        return h
    check("127.0.0.1 算回环", _mk("127.0.0.1")._is_loopback_client(), True)
    check("::1 算回环", _mk("::1")._is_loopback_client(), True)
    check("::ffff:127.0.0.1 算回环", _mk("::ffff:127.0.0.1")._is_loopback_client(), True)
    check("192.168.1.7 不算回环", _mk("192.168.1.7")._is_loopback_client(), False)
    check("0.0.0.0 不算回环", _mk("0.0.0.0")._is_loopback_client(), False)
    # 取不到地址时必须 fail-closed
    h = _HandlerCls.__new__(_HandlerCls)
    h.client_address = None
    check("地址取不到 -> fail-closed", h._is_loopback_client(), False)


# ══════════════ D. execute 冷启动自愈 ══════════════
print("\n[D] registry.execute：子 agent 不调 get_tools 也能拿到工具")

import subprocess  # noqa: E402
_probe = (
    "import sys;sys.path.insert(0,%r);"
    "from xlly_harness.tools import registry as R;"
    "n0=len(R.TOOL_MAP);"
    "out=R.execute('read_file',{'path':%r,'limit':20});"
    "print('BEFORE=%%d AFTER=%%d OK=%%s'%%(n0,len(R.TOOL_MAP),"
    "'build-system' in out))" % (ROOT, os.path.join(ROOT, "pyproject.toml"))
)
try:
    _r = subprocess.run([sys.executable, "-c", _probe], cwd=ROOT,
                        capture_output=True, text=True, timeout=180,
                        encoding="utf-8", errors="replace")
    _line = [l for l in (_r.stdout or "").splitlines() if l.startswith("BEFORE=")]
    got = _line[-1] if _line else "(无输出) %s" % (_r.stderr or "")[-120:]
    # [2026-10-11 修·判据] 原来把工具总数**写死**成 540，于是每次正常新增工具
    # 都会把这条判成失败 —— 它慢慢变成了"红灯噪声"，反而容易掩盖真回归。
    # 这条用例真正要钉的是"冷启动 execute 能自愈"（BEFORE=0 -> AFTER>0 且调用成功），
    # 外加一条防批量丢失的底线（数量不许跌破 540）。具体数字打印出来供人核对。
    _n_after = 0
    _m = re.search(r"AFTER=(\d+)", got or "")
    if _m:
        _n_after = int(_m.group(1))
    check_true("冷启动 execute 自愈（BEFORE=0 -> AFTER>0 且调用成功）",
               got.startswith("BEFORE=0 ") and _n_after > 0 and got.endswith("OK=True"),
               got)
    check_true("工具数量没有批量丢失（AFTER ≥ 540）", _n_after >= 540,
               "实测 AFTER=%d（写死判据已于 2026-10-11 放宽为下限）" % _n_after)
except subprocess.TimeoutExpired:
    check("冷启动 execute 自愈", "TIMEOUT", "BEFORE=0 AFTER>0 OK=True")

# 未知工具仍要如实报错（不能因为自愈而把错报吞掉）
from xlly_harness.tools import registry as _R  # noqa: E402
check_true("未知工具如实报错",
           _R.execute("definitely_not_a_tool_xyz", {}).startswith("[错误] 未知工具"))


# ══════════════ E. find_tools 中文检索 ══════════════
print("\n[E] find_tools：中文口语要能命中")

from xlly_harness.tools import load_builtin  # noqa: E402
load_builtin()
from xlly_harness.tools.discovery import _find_tools  # noqa: E402

ZH_QUERIES = ["查后台任务", "浏览器截图", "改配置", "断点续跑",
              "索引文档到知识库", "查手机电量", "定时任务"]
_miss = []
for q in ZH_QUERIES:
    o = _find_tools(q)
    if "未找到" in o:
        _miss.append(q)
check("中文查询命中数", "%d/%d" % (len(ZH_QUERIES) - len(_miss), len(ZH_QUERIES)),
      "%d/%d" % (len(ZH_QUERIES), len(ZH_QUERIES)))
for q in _miss:
    print("     未命中:", q)

# 命中失败时要给分类视角，而不是"未找到"就结束
_o = _find_tools("qqqzzz不存在的能力xyz")
check_true("未命中时给类目提示", "按类目分布" in _o, _o.splitlines()[0][:50])


# ══════════════ F. 情节记忆注入 ══════════════
print("\n[F] 情节记忆：只写不读 -> 按本轮输入召回注入")

# 用独立临时数据根，绝不碰真实 episodic.db
_EPI_ROOT = tmpdir("upgrade-episodic")
_ORIG_ROOT = config.ROOT_DIR
try:
    config.ROOT_DIR = _EPI_ROOT
    # [fix] tmpdir() 是持久目录：上一轮跑完留下的 episodes 会让
    # 「注入前 accesses 全 0」这条断言第二次跑必红。测"从零开始"就得自己清场。
    _edb = os.path.join(_EPI_ROOT, "episodic.db")
    for _f in (_edb, _edb + "-wal", _edb + "-shm"):
        try:
            if os.path.exists(_f):
                os.remove(_f)
        except OSError:
            pass
    from xlly_harness.memory import episodic as EP  # noqa: E402
    from xlly_harness.agent.prompt import runtime_snapshot as _snap  # noqa: E402
    EP.init()
    _sess = STATE.get("session") or "default"
    EP.remember("我们把端口从 8765 改成了 9797", scope=_sess, importance=0.9)
    EP.remember("这个仓库禁止 --delete 同步", scope=_sess, importance=0.8)

    def _accesses():
        from xlly_harness.storage import sqlite_conn
        c = sqlite_conn.get(EP._db())
        return [a for _, a in c.execute(
            "SELECT summary, accesses FROM episodes ORDER BY id")]

    _before = _accesses()
    check("注入前 accesses 全 0", set(_before), {0})

    # [2026-10-31 用户「记忆库⊃工作区库⊃会话库；不要每轮都发给模型」]
    # 自动注入默认关：记忆只在模型调 db_query 等工具时才取。
    check_true("默认不自动注入记忆",
               "相关往事" not in _snap("端口那块我们最后怎么定的？"))

    # 显式打开自动注入（旧行为）后，下面的召回/衰减断言照旧成立
    config.MEMORY_AUTO_INJECT = True

    # 正例：整句提问必须能命中（关键词抽取是关键——整句 LIKE 永远匹配不到）
    _s1 = _snap("端口那块我们最后怎么定的？")
    check_true("长问句命中情节记忆", "相关往事" in _s1 and "9797" in _s1,
               [l for l in _s1.splitlines() if l.strip().startswith("- ")])
    _s2 = _snap("这个仓库同步有什么规矩？")
    check_true("换个话题命中另一条", "相关往事" in _s2 and "delete" in _s2,
               [l for l in _s2.splitlines() if l.strip().startswith("- ")])

    # 负例：无关输入不该硬塞往事
    check_true("无关输入不注入", "相关往事" not in _snap("今天天气怎么样"))
    check_true("空输入不注入", "相关往事" not in _snap(""))

    # 召回必须回写 accesses —— 否则衰减算法（越用记得牢）永远不会跑
    check_true("召回回写 accesses", any(a > 0 for a in _accesses()), _accesses())

    # 开关必须真的能关
    config.EPISODIC_INJECT = False
    check_true("关掉开关后不注入", "相关往事" not in _snap("端口那块我们最后怎么定的？"))
    config.EPISODIC_INJECT = True
    check_true("打开开关后恢复", "相关往事" in _snap("端口那块我们最后怎么定的？"))
finally:
    config.EPISODIC_INJECT = True
    config.MEMORY_AUTO_INJECT = False
    config.ROOT_DIR = _ORIG_ROOT


# ══════════════ 汇总 ══════════════
print("\n" + "=" * 46)
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails[:8])))
    sys.exit(1)
print("0.28.1 升级回归全部通过")
sys.exit(0)
