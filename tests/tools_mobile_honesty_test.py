# -*- coding: utf-8 -*-
"""移动端/插件类工具的「报假成功」与「看不见变化」回归测试。

覆盖 2026-11-07 这一轮的五个根因（详见
`2026-11-07/tools-mobile-honesty-fix/outputs/` 里的报告）：

1. android 的 torch / set_volume / set_brightness / take_photo 不看返回码，
   被系统拒绝也回「已开启 / 已设为 N/15」；take_photo 把 `~/x.jpg` 当字面目录。
   -> 这里用**假 subprocess** 模拟 returncode=1，断言必须出现 `[失败]` 且
      不得出现成功话术。**不碰真 adb、不碰真 Termux:API**。
2. watch_dir 只比首尾快照 -> 短命文件看不见。这里真的跑一次 2 秒守望，
   在观察期内创建后删除文件，断言它出现在「瞬现」段。
3. dir_diff 的 mtime 只到秒 -> 同一秒内同尺寸改写漏报。这里用 os.utime
   把两次 mtime 压在同一秒内（只差 1500ns），断言必须报「修改 1」。
4. dir_snapshot 写盘失败仍回 `[ok]` -> 注入 save_json 失败，断言如实报错。
   快照名与目录绑定 -> 把 A 的快照复制成 B 的快照名，断言拒绝拿错基线。
5. plugin_create 非原子写 + 静默覆盖 -> 断言同名二次创建报错且旧内容不变；
   写盘失败走 `[错误]` 前缀（`[写入失败]` 不在 ERR_PREFIXES 里，会被判成功）。

6. platform_tools 归属表 -> 断言注册表里所有平台专属工具都能被推导出来，
   且 Windows 上一个 android/linux 专属 schema 都不会发出（自检失败会直接
   打印漏掉的工具名，而不是只说一个数字）。

用法：`python tests/tools_mobile_honesty_test.py`（退出码 0 = 全过）。
"""
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
# 私有数据根：快照、插件都落在临时目录，不碰真实用户目录。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_mobilehonest_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


class _FakeProc(object):
    def __init__(self, returncode=0, stdout="", stderr="", on_run=None):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.on_run = on_run
        self.calls = []

    def run(self, cmd, capture_output=True, text=True, timeout=8):
        self.calls.append(list(cmd))
        if self.on_run:
            self.on_run(cmd)
        return types.SimpleNamespace(returncode=self.returncode,
                                     stdout=self.stdout, stderr=self.stderr)


def _patch(mod, **attrs):
    """临时替换模块属性，返回还原函数。"""
    old = {k: getattr(mod, k) for k in attrs}
    for k, v in attrs.items():
        setattr(mod, k, v)

    def _restore():
        for k, v in old.items():
            setattr(mod, k, v)
    return _restore


# ── 一、android 四个工具不许报假成功 ──────────────────────────────
def test_android_honesty():
    print("[一] android：失败必须如实报，不许回成功话术")
    from xlly_harness.tools import android as A
    from xlly_harness.tools.registry import result_ok

    restore = _patch(A, _have=lambda cmd: True,
                     subprocess=_FakeProc(1, "", "Permission denied"))
    try:
        out = A._torch(True)
        check("torch 失败出现 [失败]", out.startswith("[失败]"), out)
        check("torch 失败带返回码与原因",
              "返回码 1" in out and "Permission denied" in out, out)
        check("torch 失败不谎报已开启", "手电筒已开启" not in out, out)
        check("torch 失败判为失败", not result_ok(out), out)

        out = A._volume(5)
        check("set_volume 失败不谎报已设为", "媒体音量已设为" not in out, out)
        check("set_volume 失败判为失败", not result_ok(out), out)

        out = A._brightness(100)
        check("set_brightness 失败不谎报已设为", "屏幕亮度已设为" not in out, out)
        check("set_brightness 失败判为失败", not result_ok(out), out)
    finally:
        restore()

    # 成功路径仍然回正常话术（别把检查写成一失败就永远失败）
    restore = _patch(A, _have=lambda cmd: True, subprocess=_FakeProc(0))
    try:
        check("torch 成功照常回已开启", A._torch(True) == "手电筒已开启", A._torch(True))
        check("set_volume 成功照常回数值", "5/15" in A._volume(5), A._volume(5))
    finally:
        restore()

    # 命令根本没跑起来（FileNotFoundError）也要说原因
    class _Boom(object):
        def run(self, *a, **k):
            raise FileNotFoundError("termux-api 不存在")
    restore = _patch(A, _have=lambda cmd: True, subprocess=_Boom())
    try:
        out = A._torch(False)
        check("torch 命令缺失如实报",
              out.startswith("[失败]") and "找不到命令" in out, out)
    finally:
        restore()

    # 未安装 termux-api：保持原有提示，但不得是成功话术
    restore = _patch(A, _have=lambda cmd: False)
    try:
        check("torch 未安装时提示未安装", "未安装" in A._torch(True), A._torch(True))
    finally:
        restore()


def test_take_photo():
    print("[一·续] take_photo：先建真实目录，失败如实报")
    from xlly_harness.tools import android as A
    from xlly_harness.tools.registry import result_ok

    base = tempfile.mkdtemp(prefix="xlly_photo_")
    nested = os.path.join(base, "Pictures", "2026")
    target = os.path.join(nested, "x.jpg")

    fake = _FakeProc(1, "", "camera busy")
    restore = _patch(A, _have=lambda cmd: True, subprocess=fake)
    try:
        out = A._photo(target)
        check("拍照 rc=1 如实报失败", out.startswith("[失败]") and "camera busy" in out, out)
        check("拍照失败判为失败", not result_ok(out), out)
        check("拍照前先创建了父目录", os.path.isdir(nested), nested)
        check("拍照拿到的是绝对路径（~ 已展开）",
              bool(fake.calls) and os.path.isabs(fake.calls[-1][-1]),
              fake.calls[-1:] if fake.calls else "未调用")
    finally:
        restore()

    # rc=0 但文件没落地（相机权限被拒时 termux 也可能回 0）
    restore = _patch(A, _have=lambda cmd: True, subprocess=_FakeProc(0))
    try:
        out = A._photo(target)
        check("拍照 rc=0 但没文件 → 仍报失败", out.startswith("[失败]"), out)
    finally:
        restore()

    # rc=0 且真的写了文件 → 成功
    def _write(cmd):
        with open(cmd[-1], "wb") as f:
            f.write(b"\xff\xd8\xff\xd9")
    restore = _patch(A, _have=lambda cmd: True,
                     subprocess=_FakeProc(0, on_run=_write))
    try:
        out = A._photo(target)
        check("拍照成功回保存路径与字节数",
              out.startswith("已拍照保存到") and "4 字节" in out, out)
    finally:
        restore()

    # 给的是目录而不是文件：补一个文件名，不能把目录交给相机
    restore = _patch(A, _have=lambda cmd: True, subprocess=_FakeProc(0, on_run=_write))
    try:
        out = A._photo(nested)
        check("传目录时自动补文件名", out.startswith("已拍照保存到"), out)
        check("补出的落点是文件不是目录",
              ".jpg" in out and not out.rstrip().endswith(nested), out)
    finally:
        restore()

    shutil.rmtree(base, ignore_errors=True)


# ── 二、watch_files 三处看不见 / 假成功 ───────────────────────────
def test_dir_diff_precision():
    print("[二] dir_diff：纳秒级 mtime，同秒同尺寸改写必须报出来")
    from xlly_harness.tools import watch_files as WF

    d = tempfile.mkdtemp(prefix="xlly_prec_")
    p = os.path.join(d, "a.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write("abc")
    t = 1700000000 * 10 ** 9 + 100 * 10 ** 6        # 某秒的第 0.1 秒
    os.utime(p, ns=(t, t))
    out = WF.dir_snapshot(d, "prec")
    check("拍快照成功", out.startswith("[ok]"), out)

    with open(p, "w", encoding="utf-8") as f:
        f.write("abd")                                # 同尺寸改写
    t2 = t + 1500                                     # 同一秒内 +1500ns
    os.utime(p, ns=(t2, t2))
    check("两次 mtime 的整数秒相同（旧实现必然漏报）",
          int(t / 10 ** 9) == int(t2 / 10 ** 9))

    out = WF.dir_diff(d, "prec")
    check("同秒同尺寸改写被判为修改", out.startswith("[变更]") and "修改 1" in out, out)
    shutil.rmtree(d, ignore_errors=True)


def test_snapshot_binding():
    print("[二·续] 快照名绑定目录：不许拿错基线")
    from xlly_harness.tools import watch_files as WF

    a = tempfile.mkdtemp(prefix="xlly_snapA_")
    b = tempfile.mkdtemp(prefix="xlly_snapB_")
    try:
        with open(os.path.join(a, "only_a.txt"), "w", encoding="utf-8") as f:
            f.write("a")
        check("A 拍快照成功", WF.dir_snapshot(a, "bind").startswith("[ok]"))
        src = WF._snap_path("bind", a)
        dst = WF._snap_path("bind", b)
        check("同名快照在两个目录下是不同文件", src != dst, (src, dst))
        out = WF.dir_diff(b, "bind")
        check("B 没有自己的快照时直接报找不到",
              out.startswith("[!!]") and "没找到" in out, out)

        shutil.copy2(src, dst)                       # 人为把 A 的快照放到 B 名下
        out = WF.dir_diff(b, "bind")
        check("目录对不上时拒绝比对并说明原因",
              out.startswith("[!!]") and "另一个目录" in out, out)
    finally:
        shutil.rmtree(a, ignore_errors=True)
        shutil.rmtree(b, ignore_errors=True)


def test_snapshot_write_failure():
    print("[二·续] dir_snapshot 写盘失败必须如实报错")
    from xlly_harness.tools import watch_files as WF
    from xlly_harness.utils import io as io_mod
    from xlly_harness.tools.registry import result_ok

    d = tempfile.mkdtemp(prefix="xlly_snapfail_")
    restore = _patch(io_mod, save_json=lambda *a, **k: (False, "磁盘已满"))
    try:
        out = WF.dir_snapshot(d, "fail")
        check("写失败不回 [ok]", not out.startswith("[ok]"), out)
        check("写失败说明原因", out.startswith("[失败]") and "磁盘已满" in out, out)
        check("写失败判为失败", not result_ok(out), out)
    finally:
        restore()
        shutil.rmtree(d, ignore_errors=True)


def test_watch_dir_transient():
    print("[二·续] watch_dir：期间创建又删除的文件要能看见")
    from xlly_harness.tools import watch_files as WF

    d = tempfile.mkdtemp(prefix="xlly_watch_")
    keeper = os.path.join(d, "long_lived.txt")
    with open(keeper, "w", encoding="utf-8") as f:
        f.write("keep")
    ghost = os.path.join(d, "ghost.tmp")
    result = {}

    def _run():
        result["out"] = WF.watch_dir(d, 2)

    th = threading.Thread(target=_run)
    th.start()
    time.sleep(0.2)
    with open(ghost, "w", encoding="utf-8") as f:
        f.write("born")
    time.sleep(0.7)
    os.remove(ghost)
    th.join(20)

    out = result.get("out", "")
    check("守望确实跑完", bool(out), "线程未返回")
    check("短命文件出现在瞬现段",
          out.startswith("[变更]") and "瞬现" in out and "ghost.tmp" in out, out)
    check("瞬现不计入新增（避免重复计账）", "新增 1" not in out, out)
    check("返回文本说明轮询能力边界", "轮询间隔" in out, out)
    shutil.rmtree(d, ignore_errors=True)


def test_watch_dir_quiet():
    print("[二·续] watch_dir：没捕获到变化时不假装“一定没变”")
    from xlly_harness.tools import watch_files as WF

    d = tempfile.mkdtemp(prefix="xlly_watchq_")
    out = WF.watch_dir(d, 1)
    check("静止目录回 ok", out.startswith("[ok]"), out)
    check("措辞是“没有捕获到变化”而不是“没有变化”",
          "捕获到变化" in out or "没有捕获" in out, out)
    check("静止时也说明轮询边界", "轮询间隔" in out, out)
    shutil.rmtree(d, ignore_errors=True)


# ── 三、plugin_create 原子写 + 显式覆盖 ───────────────────────────
def test_plugin_create():
    print("[三] plugin_create：原子写、同名不静默覆盖、写失败如实报")
    from xlly_harness.tools import plugin_dev as P
    from xlly_harness.safety import double_confirm as DC
    from xlly_harness.utils import io as io_mod
    from xlly_harness.tools.registry import result_ok

    tmp_plugins = tempfile.mkdtemp(prefix="xlly_plugins_")
    code1 = "def register(tool):\n    pass\n"
    code2 = "def register(tool):\n    return 1\n"
    restore = _patch(P, PLUGIN_DIR=tmp_plugins,
                     plugin_state=types.SimpleNamespace(
                         _hmac_secret=lambda: False, sign_plugin=lambda n: (True, "")))
    restore_dc = _patch(DC, require_if_high_risk=lambda *a, **k: (True, "ok"))

    used = {"save_text": 0}
    real_save = io_mod.save_text

    def _spy(path, text, newline=""):
        used["save_text"] += 1
        return real_save(path, text, newline)

    restore_io = _patch(io_mod, save_text=_spy)
    try:
        out = P._plugin_create("demo_x", code1)
        path = os.path.join(tmp_plugins, "demo_x.py")
        check("创建成功", "插件已写入" in out, out)
        check("确实走原子写工具 save_text", used["save_text"] == 1, used)
        check("插件内容落盘正确",
              os.path.isfile(path)
              and open(path, encoding="utf-8").read() == code1, path)
        left = [f for f in os.listdir(tmp_plugins) if f.startswith(".tmp-")]
        check("没有残留 tmp 文件", not left, left)

        out = P._plugin_create("demo_x", code2)
        check("同名创建被拒", out.startswith("[错误]") and "已存在" in out, out)
        check("同名创建判为失败", not result_ok(out), out)
        check("旧插件内容未被覆盖",
              open(path, encoding="utf-8").read() == code1)

        out = P._plugin_create("bad_name$", code1)
        check("非法插件名仍被拒", out.startswith("[错误]"), out)
    finally:
        restore_io()

    restore_io = _patch(io_mod, save_text=lambda *a, **k: (False, "磁盘已满"))
    try:
        out = P._plugin_create("demo_y", code1)
        check("写盘失败如实报错", out.startswith("[错误]") and "磁盘已满" in out, out)
        check("写盘失败判为失败", not result_ok(out), out)
    finally:
        restore_io()
        restore_dc()
        restore()
        shutil.rmtree(tmp_plugins, ignore_errors=True)


def test_reload_truncation():
    print("[四] _few：截断必须说清省略了多少")
    from xlly_harness.tools import plugin_dev as P

    text = P._few(["t%d" % i for i in range(700)], 3)
    check("列出了前 3 个", "t0" in text and "t2" in text, text)
    check("给出总数", "700" in text, text)
    check("明确写出省略了多少", "省略 697 个" in text, text)
    check("短列表不加截断话术", P._few(["a", "b"], 3) == "a、b", P._few(["a", "b"], 3))


# ── 五、platform_tools 归属表：推导 + 自检 ────────────────────────
_PLATFORMISH = re.compile(
    r"(^|\.)(android|termux|win|linux|lin|macos)")


def test_platform_derivation():
    print("[五] platform_tools：归属从注册表推导，且能自检出漏登记")
    from xlly_harness.tools import ensure_loaded
    ensure_loaded()
    from xlly_harness.tools import registry as R
    from xlly_harness.tools import platform_tools as PT

    names = list(R.TOOL_MAP)
    check("注册表已加载（工具数 > 300）", len(names) > 300, len(names))

    # 自检 1：模块名带平台特征的工具，必须都能推导出平台。
    suspects = [n for n in names
                if _PLATFORMISH.search(R.owner_of(n) or "")]
    missing = [n for n in suspects if PT.platform_of(n) is None]
    check("模块级平台工具全部有归属（漏登记会在这里列出名字）",
          not missing, "漏登记 %d 个：%s" % (len(missing), missing[:10]))

    # 自检 2：显式例外清单必须真的生效。
    for n, plat in PT._EXPLICIT.items():
        check("例外 %s -> %s" % (n, plat), PT.platform_of(n) == plat,
              PT.platform_of(n))

    # 自检 3：android 模块的每个工具都要进 ANDROID_ONLY（旧版少了 29 个）。
    android_mod = [n for n in names
                   if (R.owner_of(n) or "").startswith(
                       ("xlly_harness.tools.android",
                        "xlly_harness.tools.termux"))]
    check("android 模块工具数 >= 80", len(android_mod) >= 80, len(android_mod))
    ANDROID_ONLY = PT.ANDROID_ONLY
    missed = [n for n in android_mod if n not in ANDROID_ONLY]
    check("android 模块工具一个不漏地进了 ANDROID_ONLY", not missed,
          "漏 %d 个：%s" % (len(missed), missed[:10]))

    # 实测口径：Windows 上一个 android/linux 专属 schema 都不该发出。
    leak = [n for n in names
            if PT.platform_of(n) in ("android", "linux")
            and PT.is_applicable(n, "win")]
    check("Windows 上不发 android/linux 专属 schema（应为 0）",
          not leak, "漏发 %d 个：%s" % (len(leak), leak[:10]))

    # 反向：android 平台不能发 win 专属工具。
    leak2 = [n for n in names
             if PT.platform_of(n) == "win" and PT.is_applicable(n, "termux")]
    check("android 上不发 win 专属 schema（应为 0）", not leak2, leak2[:10])

    # 跨平台通用工具不受影响。
    for n in ("read_file", "write_file", "shell", "todo_write"):
        if n in R.TOOL_MAP:
            check("通用工具 %s 在各平台都发" % n,
                  PT.is_applicable(n, "win") and PT.is_applicable(n, "termux"))

    print("    推导结果：%s" % {k: len(v) for k, v in PT.platform_sets().items()})
    print("    Windows 上被拦下的平台专属工具：%d 个"
          % PT.stats("win")["blocked_count"])


def main():
    print("=" * 60)
    print("移动端/插件工具诚实性回归（不接触真机、不调 adb）")
    print("=" * 60)
    test_platform_derivation()
    test_android_honesty()
    test_take_photo()
    test_dir_diff_precision()
    test_snapshot_binding()
    test_snapshot_write_failure()
    test_watch_dir_transient()
    test_watch_dir_quiet()
    test_plugin_create()
    test_reload_truncation()
    print("=" * 60)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
