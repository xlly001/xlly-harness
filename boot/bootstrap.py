"""XLLY 可移动 Agent 工作台 —— 跨平台启动器（U 盘主入口）。

流程：解析参数 -> 设备探测 -> 运行时校验 -> 配置合并 -> 环境变量注入
-> 首次运行向导 -> 按模式派发（web / tui / serial）。

用法：
    python boot/bootstrap.py [--mode auto|web|tui|serial]

约定：
- 所有路径相对 U 盘根（Path(__file__).parent.parent 推导），禁止硬编码绝对路径
- 数据一律写 data/，不污染宿主系统
- FAT32：不用 venv，依赖隔离走 PYTHONPATH=runtime/py-libs
"""
from __future__ import annotations

import argparse
import getpass
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

# [2026-10-06 fix] 便携运行时 runtime/winpython 带 python312._pth，
# sys.path 完全由那个文件决定：脚本自己所在的 boot/ 不会被加进去，
# 于是下面 `import adapters` 在 Windows 便携入口上直接
# ModuleNotFoundError（双击 entry\run_windows.bat 一闪而过）。
# 显式把自己这层加进 sys.path，恢复 CPython 默认行为；用系统 python3
# 时 sys.path[0] 本来就是 boot/，这里是幂等的。
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# TOML 解析器不在模块顶层 import：3.10 上的 tomli 是可选依赖，
# 统一走下面的 _toml_parser()（函数内 import + optional_deps 判断）。

import adapters
import device_probe
import runtime_check


# -- 配置 ---------------------------------------------------------------

def _toml_parser():
    """取 TOML 解析器：优先 3.11+ 内置 ``tomllib``，其次可选依赖 ``tomli``，都没有返回 None。

    [P5] 与内核 ``xlly_harness/config_loader.py`` 同一口径：第三方库只在函数内
    import、统一经 optional_deps 判断（``XLLY_NO_OPTIONAL=1`` 时视为不可用）。
    bootstrap 是启动关键路径，所以这里对「包还没起来」的脚本场景留了一次
    direct import 兜底 —— 宁可多一次尝试，也不让老 Python 直接丢掉配置。
    """
    try:
        import tomllib
        return tomllib
    except ImportError:
        pass
    _disabled = False
    try:
        from xlly_harness.optional_deps import available, disabled
        _disabled = bool(disabled())
        if available("tomli"):
            import tomli
            return tomli
    except Exception:
        _disabled = False
    if _disabled:
        return None
    try:                                          # 脚本模式下包可能还不可 import
        import tomli
        return tomli
    except Exception:
        return None


def _mini_toml_loads(text: str) -> dict:
    """极简 TOML 解析，仅覆盖本项目配置子集（[节] 与标量值），**最后兜底**用。

    仅在「3.11 之前且没装 tomli」时才会被调用：此时没有标准解析器可用，
    老实现至少让 `[section] key = value` 这类配置还能读出来。
    """
    data: dict = {}
    section = data
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = data
            for key in line[1:-1].strip().split("."):
                section = section.setdefault(key.strip(), {})
            continue
        if "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        elif val.lower() in ("true", "false"):
            val = val.lower() == "true"
        else:
            try:
                val = int(val)
            except ValueError:
                try:
                    val = float(val)
                except ValueError:
                    pass
        section[key.strip()] = val
    return data


def load_toml(path: Path) -> dict:
    """读 TOML 配置：tomllib -> tomli -> 极简兜底（顺序即优先级）。

    BOM：Windows 记事本存的 UTF-8 带 BOM，`utf-8-sig` 负责剥掉，
    否则 tomllib 会抛 TOMLDecodeError、整份配置静默失效。
    """
    path = Path(path)
    if not path.exists():
        return {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    parser = _toml_parser()
    if parser is not None:
        try:
            return parser.loads(text) or {}
        except Exception:
            # 语法错误时继续往下试：极简兜底至少能救回标量配置（与老行为一致）。
            pass
    return _mini_toml_loads(text)


def deep_merge(base: dict, override: dict) -> dict:
    """递归合并，override 优先。"""
    out = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], val)
        else:
            out[key] = val
    return out


# -- 首次启动 ---------------------------------------------------------------

def first_run(root: Path, tty: bool) -> None:
    marker = root / "data" / ".first_run"
    if marker.exists():
        return
    print("[init] 首次启动")
    if not tty:
        print("[init] 无终端输入环境，跳过向导（下次在有终端的环境启动会再次出现）")
        return
    cfg_path = root / "data" / "config" / "user.toml"
    print("[init] 配置模型 API（直接回车可跳过，稍后编辑 data/config/user.toml）")
    base_url = input("  API base_url [https://api.deepseek.com]: ").strip()
    api_key = getpass.getpass("  API key (不回显, 回车跳过): ").strip()
    lines = ["# 由首次启动向导生成", ""]
    if base_url or api_key:
        lines += ["[api]"]
        if base_url:
            lines.append(f'base_url = "{base_url}"')
        if api_key:
            lines.append(f'api_key = "{api_key}"')
        lines.append("")
    try:
        cfg_path.write_text("\n".join(lines), encoding="utf-8")
        marker.write_text("initialized\n", encoding="utf-8")
        print(f"[init] 已写入 {cfg_path.name} 并标记 .first_run")
    except OSError as exc:
        print(f"[!!] 写入失败: {exc}")


# -- 模式派发 ---------------------------------------------------------------

def start_web(root: Path, cfg: dict, env: dict) -> int:
    """起 agent HTTP server 并打开浏览器（Web 端完整形态在阶段 3）。"""
    agent_dir = root / "xlly-harness"
    server = agent_dir / "run_server.py"
    if not server.exists():
        print(f"[!!] 未找到 agent 服务端: {server}")
        return 1
    host = cfg.get("server", {}).get("host", "127.0.0.1")
    port = int(cfg.get("server", {}).get("port", 8765))
    url = f"http://{host}:{port}/"
    print(f"[*] 启动 agent HTTP server -> {url}")
    proc = subprocess.Popen([sys.executable, str(server)], cwd=str(agent_dir), env=env)
    try:
        webbrowser.open(url)
    except Exception:
        pass
    print("[*] Ctrl+C 退出")
    try:
        return proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        return 0


def start_tui(root: Path, env: dict) -> int:
    """拉起 Agent TUI（xlly_harness.cli.repl；agent 数据目录沿用 ~/.xlly_harness）。"""
    agent_dir = root / "xlly-harness"
    if not (agent_dir / "xlly_harness" / "cli" / "repl.py").exists():
        print(f"[!!] 未找到 TUI 入口: {agent_dir / 'xlly_harness' / 'cli' / 'repl.py'}")
        return 1
    print("[*] 启动 Agent TUI (xlly_harness.cli.repl)")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "xlly_harness.cli.repl"],
            cwd=str(agent_dir), env=env,
        )
        return proc.returncode
    except KeyboardInterrupt:
        return 0


def start_wui(root: Path, env: dict) -> int:
    """启动 wui 全屏工作台（桌面形态）。

    [2026-10-01] 为什么桌面默认走它而不是行式 repl：
      - 行式界面是为手机小屏设计的（单列、触摸友好），搬到大屏上浪费空间；
      - wui 有主区流式 + 右栏计划/任务 + 状态栏，且 Windows 原生逐键输入
        （input_win.py 用 msvcrt 关掉行缓冲）已经实现在里面；
      - 两者共用同一条数据通路（/v1/chat + 轮询），会话数据完全互通，
        所以「换界面」不影响任何已有会话。

    找不到 wui 时自动回退行式 TUI，不让用户卡在选择上。
    """
    agent_dir = root / "xlly-harness"
    wui_entry = agent_dir / "xlly_harness" / "cli" / "wui" / "entry.py"
    if not wui_entry.exists():
        print(f"[..] 未找到 wui 入口（{wui_entry}），回退行式 TUI")
        return start_tui(root, env)

    # wui 需要 agent 后端在跑（它连 127.0.0.1:8765 或 XLLY_SERVER）
    base = os.environ.get("XLLY_SERVER") or "http://127.0.0.1:8765"
    print(f"[*] 启动全屏工作台 (xlly_harness.cli.wui.entry) -> 后端 {base}")
    if not _server_alive(base):
        print("[..] 后端未响应，wui 会尝试自行拉起；若失败请改用 --mode web")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "xlly_harness.cli.wui.entry"],
            cwd=str(agent_dir), env=env,
        )
        return proc.returncode
    except KeyboardInterrupt:
        return 0


def _server_alive(base: str, timeout: float = 2.0) -> bool:
    """探一下 agent 后端是否已在跑（wui / ssh 远端模式都要先确认这个）。"""
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(base.rstrip("/") + "/v1/status",
                                    timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


# -- 主流程 ---------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="XLLY 可移动 Agent 工作台启动器")
    parser.add_argument("--mode", choices=("auto", "web", "tui", "wui", "serial"),
                        default="auto", help="启动模式，默认按设备偏好")
    parser.add_argument("--device", help="强制指定设备类型（调试用，等价 XLLY_DEVICE）")
    args = parser.parse_args(argv)
    if args.device:
        os.environ["XLLY_DEVICE"] = args.device

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root))
    print(f"[*] XLLY 可移动 Agent 工作台 | U盘根: {root}")

    # 1. 设备识别
    device = device_probe.detect(root)
    tty = device_probe.has_tty()
    adapter = adapters.get_adapter(device, root)
    print(f"[device] {device} ({adapter.display_name}) tty={tty}")

    # 2. 运行时校验
    rt = runtime_check.ensure_runtime(root)
    for note in rt["notes"]:
        print(f"[!!] {note}")
    if not rt["ok"]:
        return 1
    print(f"[runtime] python {sys.version_info[:2]} portable={rt['portable']}")

    # 3. 配置合并：default.toml + <device>.toml
    default_path = root / "data" / "config" / "default.toml"
    device_path = root / "data" / "config" / f"{device}.toml"
    cfg = deep_merge(load_toml(default_path), load_toml(device_path))
    loaded = f"{default_path.name} + {device_path.name}" if device_path.exists() \
        else f"{default_path.name} (无设备覆盖)"
    print(f"[config] {loaded}")

    # 4. 环境变量注入（子进程可见）
    env = dict(os.environ)
    env.update(rt["env"])
    mode = args.mode if args.mode != "auto" else str(cfg.get("mode") or adapter.preferred_mode())
    env.update({
        "XLLY_ROOT": str(root),
        "XLLY_DATA": str(root / "data"),
        "XLLY_DEVICE": device,
        "XLLY_MODE": mode,
    })
    os.environ.update({k: env[k] for k in ("XLLY_ROOT", "XLLY_DATA", "XLLY_DEVICE", "XLLY_MODE")})
    print(f"[env] XLLY_DEVICE={env['XLLY_DEVICE']} XLLY_MODE={env['XLLY_MODE']}")
    print(f"[env] XLLY_ROOT={env['XLLY_ROOT']} XLLY_DATA={env['XLLY_DATA']}")

    # 5. 依赖检查（存在 requirements.txt 才生效）
    deps = runtime_check.check_requirements(root, rt["env"])
    if deps.get("installed"):
        print(f"[deps] 已装入 U 盘 runtime/py-libs: {', '.join(deps['installed'])}")
    elif deps.get("skipped_reason"):
        print(f"[deps] 跳过: {deps['skipped_reason']}")

    # 6. 首次运行向导
    first_run(root, tty)

    # 7. 派发（无 TTY 时交互模式转交适配器开系统终端重跑；serial 纯输出可继续）
    print(f"[mode] {mode}")
    if mode == "serial":
        print("[*] serial 模式由 boot/adapters/mcu.py 驱动，阶段 4 实现")
        return 0
    if not tty:
        relaunch = f'"{sys.executable}" "{Path(__file__).resolve()}" --mode {mode}'
        try:
            adapter.open_terminal(relaunch)
            print("[*] 已在新系统终端窗口中继续启动")
            return 0
        except NotImplementedError:
            print("[!!] 当前无终端交互环境，请在终端中手动运行")
            return 1
    if mode == "web":
        return start_web(root, cfg, env)
    if mode == "wui":
        return start_wui(root, env)
    return start_tui(root, env)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
