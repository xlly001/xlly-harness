# -*- coding: utf-8 -*-
"""会话调度器错误族（从 ``core.session_manager`` 拆分而出）。

拆分原因：``Session`` 与 ``SessionManager`` 都要抛同一套显式错误；把错误族
单独成模块后，两个模块都只单向依赖本模块，不必互相 import，避免 import 环。

公共 API 不变：``core.session_manager`` 仍原样重导出这些名字，
``from xlly_harness.core.session_manager import EpochFencedError`` 照旧。
"""
from __future__ import annotations


class SessionError(Exception):
    """本模块所有显式错误的基类。"""

class SessionExistsError(SessionError):
    """会话 id 已存在。"""

class SessionNotFoundError(SessionError):
    """会话 id 不存在。"""

class IllegalTransitionError(SessionError):
    """非法的会话状态迁移：显式抛错，绝不把状态静默改过去。

    这类系统最难查的 bug 就是「状态被悄悄改了」——日志里每一步都合法，
    只有最终态对不上。把非法迁移变成异常，才能让它在第一次发生时就暴露。
    守卫点只有一个：``Session.set_state``（见 ``core/session.py`` 的
    ``LEGAL_TRANSITIONS``）；本错误只承载「谁 -> 谁」这三个定位字段。
    """

    def __init__(self, message: str, *, session_id: str = "",
                 prev_state: str = "", new_state: str = ""):
        self.session_id = str(session_id or "")
        self.prev_state = str(prev_state or "")
        self.new_state = str(new_state or "")
        super().__init__(message)

class SessionCancelledError(SessionError):
    """已取消的会话被要求恢复：**拒绝**，且不改状态、不发事件。

    取消不是「暂停」：``PAUSED`` 可以 resume，取消不可以。契约枚举没有
    ``CANCELLED``，判据落在独立布尔 ``cursor["cancelled"] is True``。``code`` 是
    机器可读错误码，供 UI 做多语言映射；调用方不得把本异常吞成 ``False``。
    """

    code = "session_cancelled"

    def __init__(self, message: str = "", *, session_id: str = ""):
        self.session_id = str(session_id or "")
        super().__init__(
            message or "会话已取消，拒绝恢复：session=%s"
            % (self.session_id or "<unknown>"))

class SessionBusyError(SessionError):
    """同一会话被重复 spawn。"""

class SessionClosedError(SessionError):
    """调度器已关闭，拒绝新任务。"""

class SnapshotError(SessionError):
    """快照相关错误基类。"""

class SnapshotWriteError(SnapshotError):
    """落盘失败：必须显式抛出，调用方不得把 False 当成功。"""

class SnapshotCorruptError(SnapshotError):
    """快照内容损坏（已隔离为 ``.corrupt-<ts>``）。"""

    def __init__(self, path: str, quarantined: str = "", reason: str = ""):
        self.path = path
        self.quarantined = quarantined
        self.reason = reason
        super().__init__("快照损坏：%s（%s）" % (path, reason or "未知原因"))

class EpochFencedError(SnapshotError):
    """epoch fencing 拒绝：本次写入的代数已落后于盘上快照，或被别的设备占用。

    继承 ``SnapshotError``，因此 ``remove`` / ``shutdown`` 等收敛路径会把它
    记成「保存失败」而不是炸掉调度器；但 ``SessionManager.save`` 与
    ``Session.bind_device`` 会把它原样抛给调用方，绝不静默返回 False。
    """

    def __init__(self, message: str, *, path: str = "",
                 own_epoch: int = 0, disk_epoch: int = 0,
                 own_device: str = "", disk_device: str = ""):
        self.path = str(path or "")
        self.own_epoch = int(own_epoch)
        self.disk_epoch = int(disk_epoch)
        self.own_device = str(own_device or "")
        self.disk_device = str(disk_device or "")
        super().__init__(message)
