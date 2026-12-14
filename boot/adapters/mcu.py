"""ESP32 / STM32 串口适配器（骨架，阶段 4 填充实现）。

职责边界（docs/RESEARCH.md §4-5）：
- MCU 只作被控端：主机 Agent 通过 mpremote/pyserial 推送脚本，不跑完整 Agent
- ESP32 (>=520KB RAM)   -> MicroPython 固件（mpremote，v1.29+ 已修 Windows Unicode）
- STM32 低配 (4KB RAM)  -> PikaPython 固件（REPL 协议与 MicroPython 一致）
- PycoClaw 自主 Agent 固件路线 = Out of Scope
"""
import glob
import shutil
import subprocess
import sys

from .base import BaseAdapter


def list_serial_ports():
    """列出本机串口设备。三级策略，避免平台差异漏检。"""
    # 1) pyserial 可用时最准（含 Windows COM 枚举）
    try:
        from serial.tools import list_ports

        return sorted(p.device for p in list_ports.comports())
    except Exception:
        pass
    # 2) Windows 无 pyserial：QueryDosDevice 枚举（COM* 不在文件系统里）
    if sys.platform == "win32":
        try:
            import ctypes

            buf = ctypes.create_unicode_buffer(65536)
            if ctypes.windll.kernel32.QueryDosDeviceW(None, buf, len(buf)):
                return sorted(
                    line for line in buf.value.split("\0")
                    if line.startswith("COM") and line[3:].isdigit()
                )
            return []
        except Exception:
            return []
    # 3) POSIX: /dev 通配
    return sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))


class McuAdapter(BaseAdapter):
    name = "mcu"
    display_name = "ESP32/STM32 (serial)"

    def detect(self) -> bool:
        return bool(list_serial_ports())

    def ensure_runtime(self) -> bool:
        # pyserial 或 mpremote 任一可用即可；缺失时装进 U 盘隔离目录
        try:
            import serial  # noqa: F401

            return True
        except ImportError:
            pass
        if shutil.which("mpremote"):
            return True
        print("[!!] 串口模式需要 pyserial 或 mpremote：")
        print("     pip install --target=runtime/py-libs pyserial   # FAT32 友好")
        print("     或 pip install mpremote")
        return False

    def open_terminal(self, cmd: str) -> None:
        # 串口场景无系统终端概念，前台执行（阶段 4 细化为 REPL 会话）
        subprocess.run(cmd, shell=True, check=False)

    def preferred_mode(self) -> str:
        return "serial"
