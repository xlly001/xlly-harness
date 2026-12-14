"""设备识别。

探测顺序（任务规格）：
1. XLLY_DEVICE 环境变量强制指定（调试用，不写缓存）
2. sys.platform == 'win32'  -> windows
3. sys.platform == 'darwin' -> macos
4. linux 分支：PREFIX 含 com.termux -> termux；有串口设备 -> mcu；否则 linux
5. 无 TTY 环境 -> has_tty() 返回 False，bootstrap 转交适配器开系统终端

结果缓存到 data/.device_cache（JSON）：U 盘换机时以 platform+PREFIX
指纹校验，不一致自动重探，避免每次冷启动重复探测。
"""
import glob
import json
import os
import sys
from pathlib import Path

CACHE_NAME = ".device_cache"


def has_tty() -> bool:
    """无 TTY（Windows 双击 / pythonw / 部分 IDE）时需要先开系统终端。"""
    try:
        return bool(
            sys.stdin and sys.stdin.isatty()
            and sys.stdout and sys.stdout.isatty()
        )
    except Exception:
        return False


def serial_present() -> bool:
    try:
        from adapters.mcu import list_serial_ports

        return bool(list_serial_ports())
    except Exception:
        return bool(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))


def _probe() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform in ("linux", "android"):
        # [2026-10-01 fix] Android 上的 CPython（3.13+）报 sys.platform == "android"，
        # 不再报 "linux"。只判 "linux" 会让下面的 Termux 分支永远进不去
        # （在本机实测命中：PREFIX 明明是 com.termux，却落到默认 "linux"）。
        if "com.termux" in os.environ.get("PREFIX", ""):
            return "termux"
        if serial_present():
            return "mcu"
        return "linux"
    return "linux"


def detect(root: Path) -> str:
    """返回设备名；XLLY_DEVICE 强制 > 缓存（指纹一致）> 现场探测。"""
    forced = os.environ.get("XLLY_DEVICE", "").strip()
    if forced:
        return forced  # 调试通道，不写缓存

    fingerprint = {"platform": sys.platform, "prefix": os.environ.get("PREFIX", "")}
    cache_file = Path(root) / "data" / CACHE_NAME
    try:
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        if cached.get("device") and cached.get("fingerprint") == fingerprint:
            return cached["device"]
    except (OSError, ValueError):
        pass

    device = _probe()
    save_cache(root, device, has_tty())
    return device


def save_cache(root: Path, device: str, tty: bool) -> None:
    cache_file = Path(root) / "data" / CACHE_NAME
    payload = {
        "device": device,
        "tty": tty,
        "fingerprint": {"platform": sys.platform, "prefix": os.environ.get("PREFIX", "")},
    }
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass  # 缓存失败不影响主流程
