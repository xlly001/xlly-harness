"""平台适配器抽象接口。

所有适配器实现同一组方法；bootstrap.py 通过 adapters.get_adapter()
取得实例后只面向 BaseAdapter 编程（依赖倒置，见 docs/RESEARCH.md §1.2）。
"""
import subprocess
from pathlib import Path

MIN_PY = (3, 10)


def python_at_least(exe: str, major: int = MIN_PY[0], minor: int = MIN_PY[1]) -> bool:
    """检查指定解释器版本是否达标（macOS/Linux 适配器共用）。"""
    try:
        out = subprocess.run(
            [exe, "-c", f"import sys; print(1 if sys.version_info >= ({major},{minor}) else 0)"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return out == "1"


class BaseAdapter:
    """适配器基类：子类覆盖类属性与方法。"""

    name = "base"          # 设备名，与 data/config/<name>.toml 对应
    display_name = "base"  # 人类可读名

    def __init__(self, root: Path):
        self.root = Path(root)

    # -- 探测 --------------------------------------------------------------
    def detect(self) -> bool:
        """当前环境是否匹配本适配器。"""
        return False

    # -- 运行时 --------------------------------------------------------------
    def ensure_runtime(self) -> bool:
        """确认 Python 运行时可用；不可用时打印指引并返回 False。"""
        return True

    # -- 终端 --------------------------------------------------------------
    def open_terminal(self, cmd: str) -> None:
        """在系统终端中打开并执行 cmd（无 TTY 的双击启动场景用）。"""
        raise NotImplementedError(f"{self.name} 未实现 open_terminal")

    # -- 路径 ----------------------------------------------------------------
    def config_path(self) -> Path:
        """data/config/<name>.toml（相对 U 盘根，禁止绝对路径）。"""
        return self.root / "data" / "config" / f"{self.name}.toml"

    def data_dir(self) -> Path:
        return self.root / "data"

    # -- 模式 ----------------------------------------------------------------
    def preferred_mode(self) -> str:
        """返回 'web' | 'tui' | 'serial'。"""
        return "tui"
