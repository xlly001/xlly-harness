"""运行时检查与依赖隔离。

关键结论（docs/RESEARCH.md §6）：
- FAT32 禁用 venv（依赖符号链接），依赖隔离走 PYTHONPATH -> runtime/py-libs/
- Windows 无系统 Python 时用 WinPython dot（runtime/winpython/），只给指引不自动下载
- Windows 控制台统一 chcp 65001 + PYTHONUTF8=1

注意：bootstrap 本身已在某个 Python 里运行，本模块职责是
1) 校验版本达标  2) 为后续子进程构造隔离环境。
"系统完全没有 Python" 的兜底发生在 entry/*.bat|.sh（先找解释器再拉起 bootstrap）。
"""
import os
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

MIN_PY = (3, 10)


def find_portable_python(root: Path) -> Path | None:
    candidate = Path(root) / "runtime" / "winpython" / "python.exe"
    return candidate if candidate.exists() else None


def agent_import_probe(root: Path, env: dict) -> tuple[bool, str]:
    """在「与真正拉起 agent 相同的条件」下探一次能否 import 到 agent 包。

    [2026-10-04 新增] 为什么必须有这道探针：
      官方 Windows embed 包带 ._pth 文件时，sys.path **完全由 _pth 决定** ——
      脚本所在目录、cwd、PYTHONPATH 一律被忽略。本文件上面辛苦拼出来的
      PYTHONPATH 对便携运行时其实是无效的。
      而 python312._pth 原先只写了 ..\\py-libs，没有仓库根，于是便携运行时
      「能启动、却 import 不到 xlly_harness」：run_server.py 与
      -m xlly_harness.cli.repl 全部 ModuleNotFoundError。
      这类缺陷平时不报错，只在没装 Python 的真机上炸；HANDOFF 里那句
      「Windows 实机运行 —— 未验证」就是它长期没被发现的原因。
      所以这里主动炸一次，并给出可照做的修法，而不是留给用户去猜。

    为什么不在当前进程里查：agent 是由本模块的调用方以 cwd=<root>/xlly-harness
    拉起子进程运行的，两个进程的 sys.path 未必一致（embed 包尤其如此）。
    探测失败一律按「通过」处理：宁可漏报，也不能让检查本身变成新故障点。
    """
    agent_dir = Path(root) / "xlly-harness"
    if not (agent_dir / "xlly_harness" / "__init__.py").exists():
        return True, ""  # 布局不同（例如代码直接铺在 root 下），不误报
    run_env = dict(os.environ)
    run_env.update(env)
    try:
        proc = subprocess.run(
            [sys.executable, "-c", "import xlly_harness"],
            cwd=str(agent_dir), env=run_env,
            capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return True, f"探测未完成，按通过处理：{exc}"
    if proc.returncode == 0:
        return True, ""
    err = (proc.stderr or "").strip().splitlines()
    return False, err[-1] if err else "未知错误"


def ensure_runtime(root: Path) -> dict:
    """校验当前解释器并构造子进程环境，返回 info dict。"""
    root = Path(root)
    info = {"ok": False, "python": sys.executable, "env": {},
            "portable": False, "notes": []}

    if sys.version_info < MIN_PY:
        portable = find_portable_python(root)
        if portable is not None:
            info["notes"].append(
                f"当前 Python {sys.version_info[:2]} 过旧；已检测到 U 盘便携运行时，"
                "请改用 entry/run_windows.bat 启动（会自动选用）"
            )
        else:
            info["notes"].append(
                f"需要 Python >= {MIN_PY[0]}.{MIN_PY[1]}，当前 {sys.version_info[:2]}"
            )
        return info

    env: dict = {}
    pylibs = root / "runtime" / "py-libs"
    parts = [str(root), str(pylibs)]
    existing = os.environ.get("PYTHONPATH", "")
    if existing:
        parts.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["PYTHONUTF8"] = "1"

    portable = find_portable_python(root)
    if portable and Path(sys.executable).resolve() == portable.resolve():
        # 正在用 U 盘便携版：固定 PYTHONHOME，避免被宿主机环境干扰
        env["PYTHONHOME"] = str(portable.parent)
        info["portable"] = True

    if sys.platform == "win32":
        os.system("chcp 65001 >nul")

    ok_agent, probe_err = agent_import_probe(root, env)
    if not ok_agent:
        _pth = root / "runtime" / "winpython" / "python312._pth"
        info["notes"].append(
            "当前解释器 import 不到 agent 包（xlly_harness），后续一定起不来：\n"
            f"      {probe_err}\n"
            "      便携 embed 版会忽略 PYTHONPATH 与脚本目录，sys.path 只认\n"
            f"      {_pth.name} 里列出的条目。请确认其中在 `..\\py-libs` 之后\n"
            "      还有一行 `..\\..\\xlly-harness`（缺了就是这个问题）。"
        )
        return info

    info["ok"] = True
    info["env"] = env
    return info


def check_requirements(root: Path, env: dict) -> dict:
    """对比 requirements.txt 与已装包；缺失则 --target 装进 U 盘（FAT32 友好）。"""
    root = Path(root)
    result = {"file": None, "missing": [], "installed": [], "skipped_reason": None}

    req_file = None
    for cand in (root / "requirements.txt", root / "xlly-harness" / "requirements.txt"):
        if cand.exists():
            req_file = cand
            break
    if req_file is None:
        result["skipped_reason"] = "未找到 requirements.txt（当前组件零第三方依赖）"
        return result
    result["file"] = str(req_file)

    wanted = []
    for raw in req_file.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            wanted.append(line)

    missing = []
    for req in wanted:
        name = req.split(";")[0]
        for sep in ("==", ">=", "<=", "~=", ">", "<"):
            name = name.split(sep)[0]
        name = name.strip()
        try:
            version(name)
        except PackageNotFoundError:
            missing.append(req)
    result["missing"] = missing

    if missing:
        pylibs = root / "runtime" / "py-libs"
        try:
            pylibs.mkdir(parents=True, exist_ok=True)
            run_env = dict(os.environ)
            run_env.update(env)
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--target", str(pylibs), *missing],
                env=run_env, capture_output=True, text=True,
            )
            if proc.returncode == 0:
                result["installed"] = missing
            else:
                result["skipped_reason"] = f"pip 安装失败: {proc.stderr.strip()[-200:]}"
        except OSError as exc:
            result["skipped_reason"] = f"无法写 runtime/py-libs: {exc}"
    return result
