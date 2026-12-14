"""安全模块：工具调用风险分级 + 用户确认 + 权限级别。

两层配合：
  classifier  判「这个操作有多危险」
  permission  判「当前权限档位下要不要问用户」
"""
from .classifier import (classify, LEVELS, LEVEL_LABELS,  # noqa
                          needs_confirm, label)
from .guard import GUARD  # noqa
from . import auto_approve  # noqa
from .permission import (decide, get_level, set_level,  # noqa
                         normalize, is_readonly, is_dev_action,
                         request_approval, status as permission_status,
                         LEVELS as PERMISSION_LEVELS,
                         LABELS as PERMISSION_LABELS,
                         label as permission_label)
