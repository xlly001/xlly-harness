"""第 1 层：决定「跑哪个程序」+ 决定「数据放哪」。

[2026-10-02 新增] 这是 U 盘便携方案的入口，之前只有设计没有实现
（cli/wui/__init__.py 第 4 行的注释一直在引用它，但文件不存在）。

三层分工：
  第 1 层（本文件）  跑哪个程序（termux → repl.py，桌面 → 可选 wui）
                     + 数据目录指向哪（U 盘 → 同盘 data/）
  第 2 层（wui/）    同一个程序在不同终端上怎么画
  第 3 层（repl.py / rich / md_fix）具体渲染

便携模式判定（无需配置，靠目录结构自证）：
  项目根目录旁边如果存在 `data/`，就认为这是 U 盘/便携部署，
  自动把 XLLY_DATA 指过去。这样「插到任何设备」都不需要设环境变量，
  也不会去污染那台机器的 ~/.xlly_harness。
"""
from __future__ import annotations

import os
import sys

# 便携标记文件。有它就强制便携模式，不看 data/ 是否存在——有些用户
# 首次运行时 data/ 还没建，需要靠标记自举。
PORTABLE_MARK = "portable.flag"
DATA_DIRNAME = "data"


def runtime_dir(root: str = "") -> str:
    """便携运行时目录：<root>/runtime/<平台>。

    [2026-10-02 新增] 裸机能用的关键。目标机器没装 Python 时，用盘上
    自带的那份；有系统 Python 就直接用，不浪费 20MB 空间。
    """
    root = root or project_root()
    return os.path.join(root, "runtime", _platform_tag())


def _platform_tag() -> str:
    """运行时目录用哪个平台标签。

    [2026-10-02] Android 必须与桌面 Linux 区分开：Termux 是 Bionic libc，
    而 python-build-standalone 是 glibc 构建，两者不通用。如果都算 "linux"，
    launcher 会抓到一个「文件在但跑不起来」的解释器。
    """
    if os.name == "nt":
        return "win"
    if sys.platform == "darwin":
        return "macos"
    if _is_termux():
        return "android"
    return "linux"


def _runs(path: str) -> bool:
    """真跑一下确认解释器可用。

    只判存在不够：架构不匹配（x86 盘插 arm 机）、libc 不匹配（Termux vs
    glibc）、下载损坏，这三种情况文件都在，执行时才炸。这里用一句
    `pass` 做最小可执行性验证。
    """
    if not path or not os.path.exists(path):
        return False
    try:
        import subprocess
        p = subprocess.run([path, "-c", "pass"], capture_output=True, timeout=10)
        return p.returncode == 0
    except Exception:
        return False


def bundled_python(root: str = "") -> str:
    """自带解释器的路径；不存在或跑不起来都返回空串。"""
    d = runtime_dir(root)
    for c in ("python.exe", "python3", "bin/python3", "bin/python"):
        p = os.path.join(d, c)
        if os.path.isfile(p):
            if os.name == "nt" or _runs(p):
                return p
    return ""


def system_python() -> str:
    """系统里的 python3 / python。找不到返回空串。"""
    import shutil
    for name in ("python3", "python"):
        p = shutil.which(name)
        if p:
            return p
    return ""


def find_python(root: str = "") -> tuple:
    """返回 (解释器路径, 来源)。来源取值：bundled / env / system / ''。"""
    p = os.environ.get("XLLY_PYTHON")
    if p and os.path.exists(p):
        return p, "env"
    b = bundled_python(root)
    if b:
        return b, "bundled"
    s = system_python()
    if s:
        return s, "system"
    return "", ""


def project_root() -> str:
    """项目根目录（本文件在 <root>/xlly_harness/boot/ 下，上溯三层）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(here))


def is_portable(root: str = "") -> bool:
    """是否便携模式：有标记文件，或项目根旁边已有 data/ 目录。"""
    root = root or project_root()
    if os.path.exists(os.path.join(root, PORTABLE_MARK)):
        return True
    return os.path.isdir(os.path.join(root, DATA_DIRNAME))


def data_dir(root: str = "") -> str:
    """便携模式返回 data 目录，否则返回空串（交给 config.py 回落默认）。

    [2026-10-02 fix] 两种便携结构都要认：
      A) <root>/data                     —— 数据与项目同级
      B) <root>/../data                  —— U 盘便携布局：xlly-portable/{xlly-harness,data}
    只认 A 的话，从 xlly-harness/ 里启动会判成「非便携」，回落 ~/.xlly_harness，
    表现就是「配置读不到、key 没生效、模型变回默认」。
    """
    root = root or project_root()
    if is_portable(root):
        return os.path.join(root, DATA_DIRNAME)
    parent = os.path.dirname(os.path.abspath(root))
    if parent and parent != root:
        cand = os.path.join(parent, DATA_DIRNAME)
        if os.path.isfile(os.path.join(cand, "config.toml")) or \
           os.path.isdir(os.path.join(cand, "sessions")):
            return cand
    return ""


def ensure_env(verbose: bool = False) -> dict:
    """设好环境变量并返回一份说明。不覆盖调用方已经设好的值。"""
    root = project_root()
    info = {"root": root, "portable": is_portable(root), "data": ""}

    # XLLY_DATA：调用方（launcher 脚本）已设就不动，尊重显式配置
    if not os.environ.get("XLLY_DATA"):
        d = data_dir(root)
        if d:
            os.makedirs(d, exist_ok=True)
            os.environ["XLLY_DATA"] = d
            info["data"] = d

    # 便携盘上不该写 __pycache__：FAT32 上零碎文件多、还拖慢启动
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

    # 让 `import xlly_harness` 在源码目录直接可跑（未 pip install 的场景）
    if root not in sys.path:
        sys.path.insert(0, root)

    if verbose:
        print("[bootstrap] 项目根   %s" % info["root"])
        print("[bootstrap] 便携模式 %s" % ("是" if info["portable"] else "否"))
        print("[bootstrap] 数据目录 %s" % (os.environ.get("XLLY_DATA") or
                                      os.path.join(os.path.expanduser("~"),
                                                   ".xlly_harness")))
    return info


def _is_termux() -> bool:
    if "com.termux" in (os.environ.get("PREFIX") or ""):
        return True
    return os.path.exists("/data/data/com.termux/files/usr/bin/bash")


def _wui_available() -> bool:
    try:
        import importlib
        importlib.import_module("xlly_harness.cli.wui.entry")
        return True
    except Exception:
        return False


def pick_program(force: str = "") -> str:
    """决定跑哪个程序：'repl' / 'fcli' / 'wui' / 'tui'。

    规则（可按需覆盖，不改代码就换入口）：
      XLLY_UI=repl|fcli|wui|tui  显式指定，最高优先级
                                    （fcli / wui 属 legacy，仅显式可达）
      Termux            -> repl（wui 在手机窄屏上没优势，且要 TTY 探测）
      其余              -> repl（永远有兜底，不会因为 wui 缺失起不来）

    [2026-10-27 A1/P1.7] **取消桌面自动进入 legacy wui**：官方三界面是
    repl / TUI v2 / saas，legacy（fcli / wui / tui_native2 / …）不允许被
    自动选中，只能由用户显式指定（`XLLY_UI=fcli|wui` 或 `xlly-fcli`）。

    [2026-10-05 补 fcli] 原来只认 repl/wui，`XLLY_UI=fcli` 会被**静默忽略**
    并回落到 repl —— 于是 fcli（固定底栏 + Tab 补全 + 行内编辑 + Ctrl+R）
    做好了却**没有任何入口能进它**。现在纳入选择，并配 `xlly-fcli` 命令。
    """
    want = (force or os.environ.get("XLLY_UI") or "").strip().lower()
    if want in ("repl", "fcli", "wui", "tui"):
        return want
    if _is_termux():
        return "repl"
    # [2026-10-02 fix] Windows 的 CMD 默认不设 TERM，能力探测会判 strategy=C，
    # wui 起不来（以前直接退出，现在会回退）。这里干脆默认走 repl —— 与
    # Termux 同一套行式 TUI，最稳；想试全屏 wui 就显式设 XLLY_UI=wui。
    # [2026-10-27] 该「默认」现在适用于所有平台：legacy wui 不再自动进入。
    return "repl"


def run(program: str = "", argv=None) -> int:
    """按选择启动对应程序。argv 为空则用 sys.argv[1:]。"""
    ensure_env()
    prog = pick_program(program)
    args = list(sys.argv[1:] if argv is None else argv)

    if prog == "wui":
        try:
            from xlly_harness.cli.wui import entry as _entry
            fn = getattr(_entry, "main", None)
            if callable(fn):
                return int(fn() or 0)
        except Exception as e:
            # wui 起不来不能死：退回复 repl，并说明原因
            sys.stderr.write("[bootstrap] wui 启动失败（%s: %s），改用 repl\n"
                             % (type(e).__name__, e))
    if prog == "tui":
        # 全屏 TUI v2：`xlly tui` / `xlly.sh tui` / `XLLY_UI=tui` 共用这一条。
        try:
            from xlly_harness.cli.tui_entry import main as _tui_main
            return int(_tui_main(args) or 0)
        except Exception as e:
            sys.stderr.write("[bootstrap] TUI 启动失败（%s: %s），改用 repl\n"
                             % (type(e).__name__, e))
    if prog == "fcli":
        # [2026-10-05 新增] 固定底栏 CLI 入口。
        try:
            from xlly_harness.cli.fcli import main as _fcli_main
            return int(_fcli_main(args) or 0)
        except Exception as e:
            # 与 wui 同样处理：起不来就退回 repl，不能因为一个界面挂掉就起不来
            sys.stderr.write("[bootstrap] fcli 启动失败（%s: %s），改用 repl\n"
                             % (type(e).__name__, e))
    from xlly_harness.cli.repl import main as _repl_main
    return int(_repl_main(args) or 0) if _repl_main.__code__.co_argcount else \
        int(_repl_main() or 0)


def main(argv=None) -> int:
    """入口：支持 --ui repl|fcli|wui、--portable-info，其余参数转交下游。"""
    args = list(sys.argv[1:] if argv is None else argv)
    program = ""
    if "--portable-info" in args:
        ensure_env(verbose=True)
        _py, _src = find_python()
        _names = {"bundled": "盘上自带", "env": "XLLY_PYTHON 指定",
                  "system": "系统安装", "": "未找到"}
        print("[bootstrap] 解释器   %s (%s)" % (_py or "无", _names.get(_src, _src)))
        print("[bootstrap] 运行时目录 %s" % runtime_dir())
        print("[bootstrap] 选定程序 %s" % pick_program())
        print("[bootstrap] Termux     %s" % ("是" if _is_termux() else "否"))
        print("[bootstrap] wui 可用   %s" % ("是" if _wui_available() else "否"))
        return 0
    if "--ui" in args:
        i = args.index("--ui")
        if i + 1 < len(args):
            program = args[i + 1]
            del args[i:i + 2]
    return run(program, args)


if __name__ == "__main__":
    sys.exit(main())
