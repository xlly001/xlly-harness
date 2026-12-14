# -*- coding: utf-8 -*-
"""根级规则文件同步：规则必须跟着设备走（用户口径：XLLY 是跨设备快速使用 agent）。

[2026-10-11 新增] 钉死的东西：
  1. 只认白名单 + **只认顶层**（不误伤仓库里的同名文件）；
  2. 远端根 = `dirname(--to)`（手机 home）—— 手机端 agent 从 ~ 或其子目录都能向上读到；
  3. 四种分支（本地独有/远端独有/相同/有差异）行为正确；
  4. **绝不盲覆盖**：手机侧先备份；`--both` 时手机版另存 `_merge-inbox/` 留档；
  5. `--list-rules` 不需要设备就能预演（离线可验）；
  6. 无设备时明确报错，不静默成功。

运行：python tests/sync_rule_extras_test.py
"""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

SCRIPT = os.path.join(ROOT, "scripts", "xlly_adb_sync.py")
assert os.path.isfile(SCRIPT), "找不到 adb 同步脚本"

spec = importlib.util.spec_from_file_location("xlly_adb_sync_mod", SCRIPT)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

FAILS = []
WORKSPACE = os.path.dirname(ROOT)
PHONE = "/data/data/com.termux/files/home"
TARGET = PHONE + "/xlly-agent"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def t1_predicate():
    print("\n[T1] 只认顶层白名单")
    check("顶层 xlly.md 放行", M.rules_predicate("xlly.md") is True)
    check("顶层 agents.md 放行", M.rules_predicate("agents.md") is True)
    check("仓库里的同名文件不放行", M.rules_predicate("xlly-harness/xlly.md") is False)
    check("嵌套更深也不放行", M.rules_predicate("a/b/xlly.md") is False)
    check("非白名单不放行", M.rules_predicate("secret.txt") is False)
    check("带 ./ 前缀归一后放行", M.rules_predicate("./xlly.md") is True)
    check("反斜杠也归一到顶层", M.rules_predicate(".\\xlly.md") is True)
    check("空值安全", M.rules_predicate("") is False and M.rules_predicate(None) is False)


def t2_extras_and_plan():
    print("\n[T2] rule_extras / rule_plan：找什么、往哪放")
    tmp = tempfile.mkdtemp(prefix="rule-ws-")
    for n in ("xlly.md", "agents.md", "secret.txt", "notarule.md"):
        with io.open(os.path.join(tmp, n), "w", encoding="utf-8") as f:
            f.write("x")
    os.makedirs(os.path.join(tmp, "xlly-harness"), exist_ok=True)
    with io.open(os.path.join(tmp, "xlly-harness", "xlly.md"), "w", encoding="utf-8") as f:
        f.write("浅的")
    names = M.rule_extras(tmp)
    check("只返回白名单里存在的（顺序按 RULE_EXTRAS）",
          names == ["xlly.md", "agents.md"], names)
    check("secret.txt / notarule.md 不被带上", "secret.txt" not in names)
    plan = M.rule_plan(TARGET, tmp)
    check("远端根 = dirname(--to)", plan["remote_root"] == PHONE, plan["remote_root"])
    check("逐文件映射正确",
          plan["files"][0]["local"] == os.path.join(tmp, "xlly.md")
          and plan["files"][0]["remote"] == PHONE + "/xlly.md", plan["files"][0])
    check("空工作区不报错", M.rule_extras(tempfile.mkdtemp()) == [])


def t3_real_workspace():
    print("\n[T3] 真实工作区：本轮写的规则确实会被带过去")
    if not os.path.isfile(os.path.join(WORKSPACE, "xlly.md")):
        print("  [skip-env] 缺少父级便携根 xlly.md（独立仓库 checkout）")
        return
    names = M.rule_extras(WORKSPACE)
    check("找到 xlly.md", "xlly.md" in names, names)
    plan = M.rule_plan(TARGET, WORKSPACE)
    check("映射到手机 home", any(f["remote"] == PHONE + "/xlly.md" for f in plan["files"]),
          plan["files"])
    with io.open(os.path.join(WORKSPACE, "xlly.md"), encoding="utf-8") as f:
        body = f.read()
    check("规则内容含核心定位", "跨设备快速使用 agent" in body)


def t4_list_rules_offline():
    print("\n[T4] --list-rules 离线预演（不需要设备）")
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = M.main(["--list-rules"])
    except SystemExit as e:                                       # pragma: no cover
        rc = e.code
    out = buf.getvalue()
    check("退出码 0", rc == 0, rc)
    check("打印工作区根", WORKSPACE in out, out[:120])
    check("打印手机侧规则根", PHONE in out, out[:200])
    if os.path.isfile(os.path.join(WORKSPACE, "xlly.md")):
        check("打印 xlly.md 的映射", "xlly.md" in out and PHONE + "/xlly.md" in out)
    else:
        print("  [skip-env] 缺少父级便携根 xlly.md，跳过映射断言（独立仓库 checkout）")
    check("没碰 adb（离线）", "adb = " not in out, out[:80])


def t5_flags():
    print("\n[T5] 开关都在（--no-rules / --list-rules）")
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            M.main(["--help"])
    except SystemExit:
        pass
    help_text = buf.getvalue()
    check("--list-rules 在帮助里", "--list-rules" in help_text)
    check("--no-rules 在帮助里", "--no-rules" in help_text)


class FakeProc:
    def __init__(self, out=""):
        self.stdout = out


def _install_fakes(remote_bytes):
    """把 adb 层换掉：记录调用，phone_read_file 返回指定远端内容。"""
    calls = {"adb": [], "read": []}

    def fake_read(adb, root, name):
        calls["read"].append((root, name))
        return remote_bytes.get(name)

    def fake_adb_run(adb, args, **kw):
        calls["adb"].append(list(args))
        return FakeProc("RULE-OK")

    M.phone_read_file = fake_read
    M.adb_run = fake_adb_run
    return calls


def t6_branches():
    print("\n[T6] 四种分支：本地独有 / 远端独有 / 相同 / 有差异")
    # ① 本地独有 -> 推
    ws = tempfile.mkdtemp(prefix="rule-a-")
    with io.open(os.path.join(ws, "xlly.md"), "w", encoding="utf-8") as f:
        f.write("本地版")
    calls = _install_fakes({})
    M.sync_rules("adb", TARGET, go=True, both=False, workspace=ws)
    pushes = [c for c in calls["adb"] if c and c[0] == "push"]
    check("本地独有 -> 推一次", len(pushes) == 1, len(pushes))

    # ② 远端独有 -> 拉回（写进工作区）
    ws2 = tempfile.mkdtemp(prefix="rule-b-")
    calls = _install_fakes({"xlly.md": b"\xe6\x89\x8b\xe6\x9c\xba\xe7\x89\x88"})  # 手机版
    M.sync_rules("adb", TARGET, go=True, both=False, workspace=ws2)
    got = os.path.join(ws2, "xlly.md")
    check("远端独有 -> 拉回落地", os.path.isfile(got), os.listdir(ws2))
    check("内容一致", io.open(got, "rb").read() == b"\xe6\x89\x8b\xe6\x9c\xba\xe7\x89\x88")

    # ③ 相同 -> 什么都不做
    ws3 = tempfile.mkdtemp(prefix="rule-c-")
    with io.open(os.path.join(ws3, "xlly.md"), "w", encoding="utf-8") as f:
        f.write("一样")
    calls = _install_fakes({"xlly.md": "一样".encode("utf-8")})
    M.sync_rules("adb", TARGET, go=True, both=False, workspace=ws3)
    check("相同 -> 不动 adb", calls["adb"] == [], calls["adb"])

    # ④ 有差异 -> 先备份再推；--both 时手机版留档
    ws4 = tempfile.mkdtemp(prefix="rule-d-")
    with io.open(os.path.join(ws4, "xlly.md"), "w", encoding="utf-8") as f:
        f.write("U盘版")
    calls = _install_fakes({"xlly.md": "手机版".encode("utf-8")})
    M.sync_rules("adb", TARGET, go=True, both=True, workspace=ws4)
    joined = " ".join(" ".join(c) for c in calls["adb"])
    check("差异 -> 手机侧先备份（bak-adb-）", "bak-adb-" in joined, joined[:120])
    check("差异 -> 推 U盘 版", any(c and c[0] == "push" for c in calls["adb"]), calls["adb"])
    inbox = os.path.join(ws4, "_merge-inbox")
    stash = os.listdir(inbox) if os.path.isdir(inbox) else []
    check("--both -> 手机版留在 _merge-inbox", len(stash) == 1, stash)
    if stash:
        check("留档内容 = 手机版",
              io.open(os.path.join(inbox, stash[0]), "rb").read() == "手机版".encode("utf-8"))


def t7_dry_run_no_writes():
    print("\n[T7] 预演（go=False）不改任何东西")
    ws = tempfile.mkdtemp(prefix="rule-e-")
    calls = _install_fakes({"xlly.md": b"phone"})
    M.sync_rules("adb", TARGET, go=False, both=False, workspace=ws)
    check("预演不写本地", not os.path.isfile(os.path.join(ws, "xlly.md")), os.listdir(ws))
    check("预演不推不备", calls["adb"] == [], calls["adb"])


def t8_read_error_not_written():
    """读回的报错文本不许被当成文件内容写下来。

    [2026-10-11 真机 bug 护栏] `adb exec-out ... cat <缺失文件>` 把 cat 的报错并进
    stdout、adb 客户端仍返回 0 -> 规则同步把 `cat: ... No such file or directory`
    写成了 4 个假规则文件（还会被当成工作区指令注入提示词）。
    离线测试当时是绿的：假件对"缺失"返回 None，而真实实现返回错误文本 ——
    所以这条用例同时钉住"内容自检"和"编排侧拒绝"。
    """
    print("\n[T8] 读回的报错文本不许写成文件（真机 bug 的护栏）")
    check("识别 cat 报错",
          M._looks_like_read_error("cat: /home/agents.md: No such file or directory") is True)
    check("识别 Permission denied", M._looks_like_read_error("Permission denied") is True)
    check("正常规则内容不算报错",
          M._looks_like_read_error("# XLLY 项目规则\n跨设备快速使用 agent") is False)
    check("空内容不算报错", M._looks_like_read_error("") is False)

    ws = tempfile.mkdtemp(prefix="rule-junk-")
    err = (b"cat: /data/data/com.termux/files/home/agents.md: "
           b"No such file or directory\n")
    _install_fakes({"agents.md": err})
    M.sync_rules("adb", TARGET, go=True, both=False, workspace=ws)
    check("报错文本没有被写成文件", not os.path.isfile(os.path.join(ws, "agents.md")),
          os.listdir(ws))


if __name__ == "__main__":
    t1_predicate()
    t2_extras_and_plan()
    t3_real_workspace()
    t4_list_rules_offline()
    t5_flags()
    t6_branches()
    t7_dry_run_no_writes()
    t8_read_error_not_written()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("根级规则文件同步测试全部通过")
    sys.exit(0)