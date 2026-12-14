"""模式抽象基类（BaseMode）与上下文。

[2026-10-02 新增 · 三模式集成] 插件化接口契约。

三个模式（Plan / Goal / Team）都实现 BaseMode，通过统一接口被
ModeOrchestrator 调度。新增模式只需继承 BaseMode 并注册，不改核心循环。

设计原则：
  · 高内聚：模式自己的状态、提示、拦截逻辑都收在类里
  · 低耦合：核心只认 BaseMode 接口，不认具体模式
  · 默认放行：未进入任何模式时，intercept_tool 返回 True，行为与重构前一致
"""
from __future__ import annotations

import json
import os
import time
from abc import ABC, abstractmethod
from ..quiet import note as _qnote

# ── 工具分类（各模式共享）────────────────────────────────
WRITE_TOOLS = {
    "write_file", "append_file", "edit_file",
    "self_write_file", "self_edit_file",
    "create_docx", "create_xlsx", "create_pptx",
    "create_csv", "create_markdown", "set_wallpaper",
}
SHELL_TOOLS = {"run_shell", "run_shell_bg"}
READ_TOOLS = {
    "read_file", "list_dir", "find_tools", "search_files",
    "image_ocr", "pdf_read", "see_image", "recall", "episode_recall",
    "web_search", "web_read", "data_table", "styled_output", "render",
}
# 计划模式要拦的：写 + 执行（执行也可能改文件）
PLAN_BLOCKED = WRITE_TOOLS | SHELL_TOOLS


def data_root() -> str:
    try:
        from .. import config
        r = getattr(config, "ROOT_DIR", "")
        if r:
            return r
    except Exception as _e:
        _qnote(_e, "modes/base.py:43")
    return os.path.expanduser("~/.xlly_harness")


def state_file(name: str) -> str:
    return os.path.join(data_root(), name)


def read_json(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def write_json(path: str, data: dict) -> dict:
    data = data if isinstance(data, dict) else {}
    data["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        # [2026-10-13 修·审计发现] 同 modes/state.py：原来缺 fsync，掉电会留下
        # "文件在、内容空"。模式运行态/叠加记录丢了会导致续跑与叠加判断失准。
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception as _e_fsync:                            # noqa: BLE001
            _qnote(_e_fsync, "modes/base:write_json:fsync")
    os.replace(tmp, path)
    return data


class ModeContext:
    """一次模式运行的上下文。"""

    def __init__(self, goal: str = "", workspace: str = "default",
                 session: str = "main"):
        self.goal = str(goal or "")
        self.workspace = str(workspace or "default")
        self.session = str(session or "main")
        self.data = {}


class BaseMode(ABC):
    """模式基类。子类至少实现 enter()。"""

    name: str = ""
    prefix: str = ""
    priority: int = 50
    desc: str = ""

    def __init__(self, **kw):
        self.meta = dict(kw)

    # ── 生命周期 ──────────────────────────────────────
    @abstractmethod
    def enter(self, ctx: ModeContext) -> None:
        """进入模式。"""

    def exit(self, ctx: ModeContext) -> None:
        """退出模式，默认无操作。"""
        return None

    def lifecycle(self) -> list:
        """状态机的阶段名列表（供持久化/展示）。"""
        return []

    # ── 工具拦截 ──────────────────────────────────────
    def intercept_tool(self, action: str, ctx: ModeContext = None) -> bool:
        """返回 True=放行，False=阻断。默认放行（未激活时不影响原行为）。"""
        return True

    # ── 提示扩展 ──────────────────────────────────────
    def prompt_extension(self) -> str:
        return ""

    # ── 序列化 ────────────────────────────────────────
    def to_dict(self) -> dict:
        return {"name": self.name, "prefix": self.prefix,
                "priority": self.priority, "desc": self.desc,
                "lifecycle": self.lifecycle()}
