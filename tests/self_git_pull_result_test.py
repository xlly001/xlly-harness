#!/usr/bin/env python3
r"""self_git_pull 的成败必须由工具自己声明，不能靠回给模型的文本去猜。

由来（本轮复核，实测）
----------------------
`tools/self_upgrade.py::_git_pull()` 有 7 条返回路径。它**自己知道**每条是
成功还是失败，但旧实现把结论写进自由文本，交给下游 `registry.result_ok()`
用 `ERR_PREFIXES` 前缀去猜。实测结果：

  路径                                       旧判定   实际
  -----------------------------------------  ------  ------
  1 项目不是 git 仓库（纯文本）              成功    失败
  2 未安装 git（纯文本）                     成功    失败
  3 备份失败（纯文本）                       成功    失败
  4 "[git pull 失败，已回滚]"                成功    失败  ← 这句不在 ERR_PREFIXES
  5 "[自检失败，已回滚]"                     失败    失败（凑巧命中 "[自检失败"）
  6 "git pull 成功，自检通过。"              成功    成功
  7 "[异常已回滚]"                           失败    失败（在 ERR_PREFIXES 里）

也就是说 7 条里 4 条会把失败报成成功：用户看到"成功了"，实际工作树被回滚或
压根没拉到。

本测试锁的是**结构化成败标志**（`registry.ToolResult.ok`），不是再补一条前缀
字符串——"靠文本猜结果"本身才是设计问题。所以断言分两层：

  · `result_ok()` 必须给出正确结论；
  · 返回对象必须**携带**显式 ok 标志（不是又一串碰巧以某个前缀开头的文本）。

用法：python tests/self_git_pull_result_test.py    （退出码 0 = 全通过）
"""
import os
import sys
import tempfile
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# 独立数据根：不碰真实 data/，也不受其它套件残留影响。
_root = os.environ.get("XLLY_DATA") or ""
os.environ["XLLY_DATA"] = tempfile.mkdtemp(
    prefix="xllygitpull-", dir=_root if os.path.isdir(_root) else None)
os.environ["XLLY_TEST"] = "1"

from xlly_harness.tools import registry as R                 # noqa: E402
from xlly_harness.tools import self_upgrade as SU           # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


class _FakeRun:
    """替身：记录调用，返回设定的 returncode/stdout/stderr。"""

    def __init__(self, rc=0, stdout="", stderr="", boom=None):
        self.rc, self.stdout, self.stderr, self.boom = rc, stdout, stderr, boom
        self.calls = 0

    def __call__(self, *a, **k):
        self.calls += 1
        if self.boom is not None:
            raise self.boom
        return SimpleNamespace(returncode=self.rc,
                               stdout=self.stdout, stderr=self.stderr)


def _fixture(tmp, has_git=True, has_git_bin=True, backup=("bk-1", "/tmp/bk"),
             sanity=(True, ""), run=None):
    """把 _git_pull 依赖的外部世界全部换成替身，返回还原函数。"""
    saved = {}
    proj = os.path.join(tmp, "proj")
    os.makedirs(proj, exist_ok=True)
    if has_git:
        os.makedirs(os.path.join(proj, ".git"), exist_ok=True)

    for attr in ("PROJECT_DIR", "BACKUP_DIR", "shutil", "subprocess",
                 "_backup", "_rollback", "_sanity"):
        saved[attr] = getattr(SU, attr)

    SU.PROJECT_DIR = proj
    SU.BACKUP_DIR = os.path.join(tmp, "backups")
    SU.shutil = SimpleNamespace(which=lambda _n: "/usr/bin/git" if has_git_bin else None)
    SU.subprocess = SimpleNamespace(run=(run or _FakeRun()))
    SU._backup = lambda tag="": backup
    SU._rollback = lambda name: (True, "rolled back")
    SU._sanity = lambda: sanity

    def restore():
        for attr, val in saved.items():
            setattr(SU, attr, val)

    return restore


def _verdict(out):
    """(result_ok 结论, 是否携带显式 ok 标志, 显式标志的值)。"""
    has_flag = isinstance(out, R.ToolResult) and out.ok is not None
    return bool(R.result_ok(out)), has_flag, (out.ok if isinstance(out, R.ToolResult) else None)


tmp = tempfile.mkdtemp(prefix="xllygitpull-case-")

# ── 1. 项目不是 git 仓库 ───────────────────────────────────────────
undo = _fixture(tmp, has_git=False)
try:
    out = SU._git_pull()
    ok, has_flag, flag = _verdict(out)
    check("不是 git 仓库 · result_ok 判失败（旧实现判成功）", ok is False, repr(str(out))[:80])
    check("不是 git 仓库 · 携带显式 ok=False（不是靠前缀猜）",
          has_flag and flag is False, (has_flag, flag))
finally:
    undo()

# ── 2. 未安装 git ─────────────────────────────────────────────────
undo = _fixture(tmp, has_git_bin=False)
try:
    out = SU._git_pull()
    ok, has_flag, flag = _verdict(out)
    check("未安装 git · result_ok 判失败（旧实现判成功）", ok is False, repr(str(out))[:80])
    check("未安装 git · 携带显式 ok=False", has_flag and flag is False, (has_flag, flag))
finally:
    undo()

# ── 3. 备份失败，放弃拉取 ─────────────────────────────────────────
undo = _fixture(tmp, backup=(None, "copytree 挂了"))
try:
    out = SU._git_pull()
    ok, has_flag, flag = _verdict(out)
    check("备份失败 · result_ok 判失败（旧实现判成功）", ok is False, repr(str(out))[:80])
    check("备份失败 · 携带显式 ok=False", has_flag and flag is False, (has_flag, flag))
finally:
    undo()

# ── 4. git pull 返回非零（本次的核心缺陷）──────────────────────────
run = _FakeRun(rc=1, stderr="fatal: unable to access remote")
undo = _fixture(tmp, run=run)
try:
    out = SU._git_pull()
    ok, has_flag, flag = _verdict(out)
    check("git pull 非零 · 真的调用了 subprocess", run.calls == 1, run.calls)
    check("git pull 非零 · result_ok 判失败（旧实现判成功）",
          ok is False, repr(str(out))[:80])
    check("git pull 非零 · 携带显式 ok=False", has_flag and flag is False, (has_flag, flag))
    check("git pull 非零 · 人看的文案仍写明失败与已回滚",
          "[git pull 失败" in str(out) and "已回滚" in str(out), repr(str(out))[:80])
finally:
    undo()

# ── 5. 拉取成功但自检失败 ─────────────────────────────────────────
undo = _fixture(tmp, sanity=(False, "import xlly_harness 失败"))
try:
    out = SU._git_pull()
    ok, has_flag, flag = _verdict(out)
    check("自检失败 · result_ok 判失败", ok is False, repr(str(out))[:80])
    check("自检失败 · 携带显式 ok=False", has_flag and flag is False, (has_flag, flag))
finally:
    undo()

# ── 6. 全绿路径必须仍判成功（别把门关死）──────────────────────────
undo = _fixture(tmp, run=_FakeRun(rc=0, stdout="Already up to date."))
try:
    out = SU._git_pull()
    ok, has_flag, flag = _verdict(out)
    check("拉取成功 · result_ok 判成功", ok is True, repr(str(out))[:80])
    check("拉取成功 · 携带显式 ok=True", has_flag and flag is True, (has_flag, flag))
    check("拉取成功 · 文案保留成功与备份名", "成功" in str(out) and "bk-1" in str(out),
          repr(str(out))[:80])
finally:
    undo()

# ── 7. subprocess 抛异常 ──────────────────────────────────────────
undo = _fixture(tmp, run=_FakeRun(boom=OSError("git 不见了")))
try:
    out = SU._git_pull()
    ok, has_flag, flag = _verdict(out)
    check("subprocess 异常 · result_ok 判失败", ok is False, repr(str(out))[:80])
    check("subprocess 异常 · 携带显式 ok=False", has_flag and flag is False, (has_flag, flag))
finally:
    undo()

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w)
          + (("  " + str(d)) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)
