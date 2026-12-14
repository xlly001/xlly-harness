# -*- coding: utf-8 -*-
"""配置标量类型闸（2026-11-10）。

[为什么单独一个模块] 数值/布尔键写入非对应类型时，`config.apply` 会**静默回退
默认值**（实测 `agent.max_steps = "abc"` 运行时仍是 60），而 CLI 已经回了
「写入成功」——用户以为生效，实际被忽略。校验逻辑放 `config_loader` 会把该文件
推过 1200 行预算（实测 1214），所以按项目惯例下沉为独立小模块，调用方仍只有
`config_loader.set_value` 一处。

口径：
  · 只在 DEFAULTS 登记过该键、且默认值是标量时校验；
  · 整数键接受 "80"/80，拒绝 "1.5"/"abc"；
  · 浮点键接受 "2.5"/2.5；
  · 布尔键接受 true/false/1/0/yes/no/on/off（大小写不敏感）；
  · 默认值为 None（未登记）时原样放行，不替用户猜类型。
拒绝原因走 i18n（`config.set_need_int/float/bool`），10 语种齐全。
"""
from __future__ import annotations

_BOOL_TRUE = ("1", "true", "yes", "on")
_BOOL_FALSE = ("0", "false", "no", "off")


def coerce_scalar(section, key, value, dflt):
    """按默认值类型校验/转换标量；返回 ``(ok, value_or_reason)``。"""
    if dflt is None:
        return True, value
    try:
        if isinstance(dflt, bool):
            if isinstance(value, str):
                low = value.strip().lower()
                if low in _BOOL_TRUE:
                    return True, True
                if low in _BOOL_FALSE:
                    return True, False
                return False, _need("config.set_need_bool", section, key, value)
        elif isinstance(dflt, int):
            return True, int(str(value).strip())
        elif isinstance(dflt, float):
            return True, float(str(value).strip())
    except (TypeError, ValueError):
        _k = ("config.set_need_bool" if isinstance(dflt, bool)
              else "config.set_need_int" if isinstance(dflt, int)
              else "config.set_need_float")
        return False, _need(_k, section, key, value)
    return True, value


def _need(i18n_key, section, key, value):
    from .i18n import t
    return t(i18n_key, name=f"{section}.{key}", value=repr(value))
