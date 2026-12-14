# -*- coding: utf-8 -*-
"""工具参数类型校验：在执行前把「类型不对」变成一句能照着改的话。

背景
----
`execute()` 原来只校验**必填参数**（`_args_problem`）。模型把 `keep` 传成
字符串、把数组传成对象、把枚举传成别的值时，会一路进到工具内部炸成
`TypeError`/`AttributeError`，模型看到的是栈式错误，往往原样重试，白烧几轮。

本模块只做一件小事：按工具 schema 的 `type`/`enum` 做**浅层**校验（顶层属性，
数组只看 items.type），给出可操作的错误文本。刻意保持宽松，避免误伤：

  · integer/number 接受数字或**数字字符串**（工具普遍自己会 int()，跟旧行为一致）；
  · boolean 只认真正的 bool（1/0 不算，避免"开关传 1"的歧义）；
  · 未在 schema 里声明的键不检查（很多工具接受扩展键）；
  · 值为 None 且参数非必填 → 放过（旧行为允许省略）。

对外：problems(schema, args) -> [str, ...]（空 = 没问题）
"""
from __future__ import annotations

_JSON = {"string": str, "array": list, "object": dict, "boolean": bool}


def _is_number(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return True
    if isinstance(v, str):
        s = v.strip()
        if s in ("", "+", "-", ".", "+.", "-."):
            return False
        try:
            float(s)
            return True
        except ValueError:
            return False
    return False


def _type_ok(v, typ):
    if typ == "integer":
        # 整数语义不苛求 float（2.0 也放过）——宽松优先，避免误伤
        return _is_number(v)
    if typ == "number":
        return _is_number(v)
    if typ == "boolean":
        return isinstance(v, bool)
    if typ == "string":
        return isinstance(v, str)
    if typ == "array":
        return isinstance(v, (list, tuple))
    if typ == "object":
        return isinstance(v, dict)
    if typ == "null":
        return v is None
    return True                       # 未知 type 不判（schema 写错不赖调用方）


def _short(v, limit=40):
    s = repr(v)
    return s if len(s) <= limit else s[: limit - 3] + "..."


def problems(schema, args):
    """按 schema 的顶层属性做浅层校验，返回错误列表（空 = 通过）。"""
    out = []
    if not isinstance(schema, dict) or not isinstance(args, dict):
        return out
    props = schema.get("properties") or {}
    req = set(schema.get("required") or ())
    for key, spec in props.items():
        if key not in args or not isinstance(spec, dict):
            continue
        val = args[key]
        if val is None:
            if key in req:
                out.append("参数 %s 是必填项，不能为 null" % key)
            continue
        typ = spec.get("type")
        if typ and not _type_ok(val, typ):
            out.append("参数 %s 类型不对：应为 %s，实际 %s（%s）"
                       % (key, typ, type(val).__name__, _short(val)))
            continue
        enum = spec.get("enum")
        if isinstance(enum, list) and enum and val not in enum:
            out.append("参数 %s 取值不在允许范围：%s（可选：%s）"
                       % (key, _short(val), ", ".join(str(e) for e in enum[:8])))
            continue
        if typ == "array":
            item_type = ((spec.get("items") or {}).get("type"))
            if item_type:
                bad = [i for i, it in enumerate(val)
                       if it is not None and not _type_ok(it, item_type)]
                if bad:
                    out.append("参数 %s 的第 %s 项类型不对：应为 %s（%s）"
                               % (key, ",".join(str(i) for i in bad[:3]),
                                  item_type, _short(val[bad[0]])))
    return out


def message(tool_name, issues):
    """把问题列表拼成模型能照着改的一段话（含「别原样重试」）。"""
    if not issues:
        return ""
    lines = ["[参数类型] %s 的参数不合法：" % tool_name]
    for it in issues[:6]:
        lines.append("  - " + it)
    if len(issues) > 6:
        lines.append("  …共 %d 处" % len(issues))
    lines.append("请按工具 schema 修正参数后重新调用，不要原样重发。")
    return "\n".join(lines)
