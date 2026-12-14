#!/usr/bin/env python3
r"""数据根推断守卫：便携版不带 XLLY_DATA 起 agent 时，数据必须落在便携 data/。

由来（2026-10-05 实测的真 bug）：运行中的控制台 agent 命令行是
`L:\xlly-portable\runtime\winpython\python.exe -u run_server.py`，**没有 XLLY_DATA**，
于是 config.ROOT_DIR = C:\Users\<你>\.xlly_harness —— 而真实数据在 L:\xlly-portable\data：
  接口           运行进程（主目录，错）   真实便携数据
  /api/plugins   count=0                  count=3 + 3 个 .bak
  /api/self      lessons=0 skills=0       lessons=167 skills=28
  /api/memory    memories=0               memories=38
  /api/skills    total=0                  total=28
用户看到的是"记忆/技能/教训/插件全空"，界面没有任何提示。

本测试锁住修好的推断，以及那道**测试安全网**（测试不许写真实数据目录）。
用法：python tests/data_root_test.py     （退出码 0 = 全通过）
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from xlly_harness import config as cfg  # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


def mk(base, name, marker=None):
    """造一个假便携树：<base>/<name>/xlly-harness + <base>/<name>/data"""
    root = os.path.join(base, name)
    os.makedirs(os.path.join(root, "xlly-harness"))
    os.makedirs(os.path.join(root, "data"))
    if marker:
        open(os.path.join(root, "data", marker), "w", encoding="utf-8").close()
    return root


def run_py(code, env_extra=None, cwd=None):
    env = dict(os.environ)
    env.pop("XLLY_DATA", None)
    env.pop("XLLY_ROOT", None)
    env.pop("XLLY_TEST", None)
    env.update(env_extra or {})
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       env=env, cwd=cwd or ROOT, timeout=120)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()[-300:]


tmp = tempfile.mkdtemp(prefix="xllydataroot")
try:
    # ── 单元：纯推断函数（不受测试安全网影响）
    a = mk(tmp, "A", marker="config.toml")
    check("便携树 + 真数据目录 -> <根>/data",
          cfg.infer_portable_root(os.path.join(a, "xlly-harness")) == os.path.join(a, "data"),
          cfg.infer_portable_root(os.path.join(a, "xlly-harness")) or "None")
    b = mk(tmp, "B")  # 同名空 data/，无任何标记
    check("便携树 + 空的同名 data/ -> 不认（回落主目录）",
          cfg.infer_portable_root(os.path.join(b, "xlly-harness")) is None)
    c = os.path.join(tmp, "C")
    os.makedirs(os.path.join(c, "xlly-harness"))
    check("只有代码目录、没有 data/ -> 不认（回落主目录）",
          cfg.infer_portable_root(os.path.join(c, "xlly-harness")) is None)

    # ── 安全网：本文件就在 tests/ 下跑，绝不能指向真实数据
    home_root = os.path.join(cfg.HOME, ".xlly_harness")     # 仅用于"不许落到这里"的对照
    # [2026-10-16 改] 安全网从"回落到 ~/.xlly_harness"改成**专用测试根**
    # `~/.xlly_test_harness`：隔离意图不变（测试不碰真实数据），
    # 但不再在主目录里留下一个**同名影子数据根** —— 那会让真跑的 agent 每次都报
    # 「另一个数据根也有内容」（用户被误导致以为会话/记忆读不到）。
    _test_root = os.path.join(cfg.HOME, ".xlly_test_harness")
    check("测试运行时不碰真实数据（infer_root_dir -> 专用测试根）",
          cfg.infer_root_dir() == _test_root, cfg.infer_root_dir())
    check("专用测试根**不叫** .xlly_harness（否则会冒充实盘数据根）",
          os.path.abspath(_test_root) != os.path.abspath(home_root), _test_root)

    # ── 派生路径都必须在 ROOT_DIR 下（防止只改了一半）
    for name, val in (("SESSION_DIR", cfg.SESSION_DIR), ("JOB_DIR", cfg.JOB_DIR),
                      ("PLUGIN_DIR", cfg.PLUGIN_DIR), ("MEM_DB", cfg.MEM_DB),
                      ("LOG_FILE", cfg.LOG_FILE), ("CURRENT_FILE", cfg.CURRENT_FILE)):
        check("派生路径 " + name + " 在 ROOT_DIR 下", os.path.abspath(val).startswith(os.path.abspath(cfg.ROOT_DIR)))

    # ── 子进程 A：非测试入口 + 无环境变量 -> 便携 data（仅当本仓库是便携布局）
    code = ("import sys; sys.path.insert(0, r'%s'); from xlly_harness import config as c;"
            "print(c.ROOT_DIR)" % ROOT)
    rc, out, err = run_py(code)
    portable = cfg.infer_portable_root()
    if portable:
        check("不带环境变量、非测试入口 -> 便携数据目录",
              rc == 0 and os.path.abspath(out) == os.path.abspath(portable), out or err)
    else:
        check("（非便携布局）不带环境变量 -> 主目录回落",
              rc == 0 and os.path.abspath(out) == os.path.abspath(home_root), out or err)

    # ── 子进程 B：XLLY_DATA 显式指定永远优先（即使入口像测试）
    sandbox = os.path.join(tmp, "sandbox")
    rc, out, err = run_py(code, env_extra={"XLLY_DATA": sandbox})
    check("XLLY_DATA 显式指定优先于推断",
          rc == 0 and os.path.abspath(out) == os.path.abspath(sandbox), out or err)

    # ── 子进程 C：XLLY_TEST=1 触发安全网（现在落**专用测试根**，不是实盘数据根）
    rc, out, err = run_py(code, env_extra={"XLLY_TEST": "1"})
    check("XLLY_TEST=1 -> 专用测试根（不碰真实数据、也不冒充实盘根）",
          rc == 0 and os.path.abspath(out) == os.path.abspath(_test_root), out or err)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# ── 数据根一致性：这些访问器都必须落在 XLLY_DATA 沙箱里 ────────────────────────
# 审计背景（2026-10-05）：全仓有二十多处自己拼 `~/.xlly_harness`，于是逐个实测——
# 结论是它们**都是 try/except 里的兜底分支**（优先 config.ROOT_DIR），没有真偏离；
# 状态文件（unlocked_tools.json / task_queue.json / config.toml）也都按**精确文件名**读，
# 不会把 `.polluted-*` / `.bak-*` 那些历史文件当成现状。这条断言把结论钉住：
# 将来谁写死一个路径，这里就红。
sandbox2 = os.path.join(tmp, "sandbox2")
probe_src = r'''
import os, sys
sys.path.insert(0, r"%s")
out = {}
def grab(name, fn):
    try:
        out[name] = str(fn())
    except Exception as e:
        out[name] = "ERR:" + type(e).__name__
def mod(dotted):
    return __import__(dotted, fromlist=["x"])
grab("user_model.db", lambda: mod("xlly_harness.memory.user_model.store").db_path())
grab("cot.db", lambda: mod("xlly_harness.cot.store").db_path())
grab("context_zone", lambda: mod("xlly_harness.tools.context_zone").DATA_DIR)
grab("repair_tools", lambda: mod("xlly_harness.tools.repair_tools").DATA_DIR)
grab("android_extra", lambda: mod("xlly_harness.tools.android_extra")._DATA_ROOT)
grab("pc_smb", lambda: mod("xlly_harness.tools.pc_smb")._DATA_ROOT)
grab("pc_bootstrap", lambda: mod("xlly_harness.tools.pc_bootstrap")._DATA_ROOT)
grab("media_picker.uploads", lambda: mod("xlly_harness.cli.media_picker").UPLOAD_DIR)
grab("tasks.queue", lambda: mod("xlly_harness.capabilities.tasks.queue")._dir())
grab("unlocked_tools.json", lambda: __import__("xlly_harness.tools.registry", fromlist=["x"])._unlocked_path())
for k in sorted(out):
    print(k + "\t" + out[k])
''' % ROOT.replace("\\", "\\\\")
env2 = dict(os.environ)
env2.pop("XLLY_TEST", None)          # 显式给了 XLLY_DATA，安全网不该插手
env2["XLLY_DATA"] = sandbox2
try:
    r = subprocess.run([sys.executable, "-c", probe_src], capture_output=True, text=True,
                       env=env2, cwd=ROOT, timeout=240)
    got = {}
    for line in (r.stdout or "").strip().splitlines():
        if "\t" in line:
            k, v = line.split("\t", 1)
            got[k] = v
    if not got:
        check("数据根一致性探针可运行", False, ((r.stderr or "")[-200:] or "无输出"))
    for k, v in sorted(got.items()):
        if v.startswith("ERR:"):
            check("访问器 " + k + " 可解析", False, v)
        else:
            check("访问器 " + k + " 落在 XLLY_DATA 沙箱内",
                  os.path.abspath(v).lower().startswith(os.path.abspath(sandbox2).lower()), v)
except subprocess.TimeoutExpired:
    check("数据根一致性探针可运行", False, "超时")
w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + ("  " + d if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)