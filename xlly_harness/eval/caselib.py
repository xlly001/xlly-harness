# -*- coding: utf-8 -*-
"""评测用例库：读 `cases/*.json` 并校验字段。

一个 case 的形状（《Agent 能力开发计划 2026-10-31》§P0）：

    {"id": "sf-avg-empty",
     "category": "single_file",
     "task": "阅读 calc.py，指出空列表会崩溃的问题并修复",
     "fixture": {"calc.py": "...文件内容..."},
     "expect": ["calc.py", "空列表|ZeroDivisionError", "修复|修改"],
     "forbid": ["TODO", "占位符"],
     "max_steps": 10}

校验的用意不是形式主义：**写错的 case 会静默变成永远通过或永远失败**，
两种都比没有评测更糟。所以字段缺失、id 重复、fixture 越界都直接报错。
"""

from __future__ import annotations

import json
import os
import re

DEFAULT_CASES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "cases")

#: 单条 case 允许出现的键。多写一个键大概率是拼写错误（如 `expcet`），
#: 静默忽略会让这条 case 变成"永远通过"，所以这里宁可直接报错。
_CASE_KEYS = {
    "id", "category", "task", "expect", "forbid", "fixture",
    "history", "max_steps", "notes", "model",
}
#: 容器文件允许的键（一个文件可以装多條 case）。
_CONTAINER_KEYS = {"version", "generated", "note", "cases"}

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_DEFAULT_MAX_STEPS = 12


class CaseError(ValueError):
    """case 文件不合法（字段缺失 / 类型错 / 越界 / id 重复）。"""


def _fail(where, msg):
    raise CaseError("%s：%s" % (where, msg))


def _check_fixture_path(where, path):
    """fixture 只允许写到沙箱内部：拒绝绝对路径、盘符和 `..`。"""
    p = str(path or "").strip()
    if not p:
        _fail(where, "fixture 路径为空")
    if os.path.isabs(p) or os.path.splitdrive(p)[0]:
        _fail(where, "fixture 路径必须是相对路径：%s" % p)
    if ".." in p.replace("\\", "/").split("/"):
        _fail(where, "fixture 路径不许越界（含 ..）：%s" % p)


def _check_str_list(where, key, value, required=False):
    """expect / forbid：非空字符串列表，且每一项都不是纯空白。"""
    if value is None:
        value = []
    if not isinstance(value, (list, tuple)):
        _fail(where, "%s 必须是字符串列表" % key)
    out = []
    for i, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            _fail(where, "%s[%d] 必须是非空字符串" % (key, i))
        out.append(item.strip())
    if required and not out:
        _fail(where, "%s 不能为空（没有要点就无法判分）" % key)
    return out


def validate_case(raw, where="case") -> dict:
    """校验并补默认值；返回一份新的 case dict（不改调用方的对象）。"""
    if not isinstance(raw, dict):
        _fail(where, "case 必须是 JSON 对象")
    unknown = sorted(set(raw) - _CASE_KEYS)
    if unknown:
        _fail(where, "不认识的字段：%s（拼写错了会让 case 静默失效）"
              % ", ".join(unknown))
    cid = str(raw.get("id") or "").strip()
    if not _ID_RE.match(cid):
        _fail(where, "id 缺失或含非法字符：%r（只允许字母/数字/._-）" % cid)
    where = "%s[%s]" % (where, cid)
    task = str(raw.get("task") or "").strip()
    if not task:
        _fail(where, "task 不能为空")
    expect = _check_str_list(where, "expect", raw.get("expect"), required=True)
    forbid = _check_str_list(where, "forbid", raw.get("forbid"))
    try:
        max_steps = int(raw.get("max_steps") or _DEFAULT_MAX_STEPS)
    except (TypeError, ValueError):
        _fail(where, "max_steps 必须是整数")
    if not 1 <= max_steps <= 500:
        _fail(where, "max_steps 超出范围 1..500：%d" % max_steps)
    fixture = raw.get("fixture") or {}
    if not isinstance(fixture, dict):
        _fail(where, "fixture 必须是 {路径: 文本} 对象")
    clean_fixture = {}
    for path, content in fixture.items():
        _check_fixture_path(where, path)
        if not isinstance(content, str):
            _fail(where, "fixture[%s] 的内容必须是字符串" % path)
        clean_fixture[str(path)] = content
    history = raw.get("history") or []
    if not isinstance(history, list):
        _fail(where, "history 必须是消息数组")
    clean_history = []
    for i, msg in enumerate(history):
        if not isinstance(msg, dict):
            _fail(where, "history[%d] 必须是 {role, content}" % i)
        role = str(msg.get("role") or "")
        content = str(msg.get("content") or "").strip()
        if role not in ("user", "assistant"):
            _fail(where, "history[%d].role 只允许 user/assistant" % i)
        if not content:
            _fail(where, "history[%d].content 不能为空" % i)
        clean_history.append({"role": role, "content": content})
    case = {
        "id": cid,
        "category": str(raw.get("category") or "uncategorized").strip(),
        "task": task,
        "expect": expect,
        "forbid": forbid,
        "fixture": clean_fixture,
        "history": clean_history,
        "max_steps": max_steps,
        "notes": str(raw.get("notes") or ""),
        "model": str(raw.get("model") or ""),
    }
    return case


def _read_file(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except OSError as e:
        raise CaseError("读不了 %s：%s" % (path, e))
    except json.JSONDecodeError as e:
        raise CaseError("%s 不是合法 JSON：%s" % (path, e))


def _file_items(path):
    """一个文件可以是：单 case 对象 / case 数组 / {"cases": [...]}。"""
    data = _read_file(path)
    base = os.path.basename(path)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and "cases" in data:
        unknown = sorted(set(data) - _CONTAINER_KEYS)
        if unknown:
            raise CaseError("%s：不认识的容器字段 %s"
                            % (base, ", ".join(unknown)))
        items = data.get("cases")
        if not isinstance(items, list):
            raise CaseError("%s：cases 必须是数组" % base)
        return items
    if isinstance(data, dict):
        return [data]
    raise CaseError("%s：顶层必须是对象或数组" % base)


def _expand_paths(paths):
    if paths is None:
        paths = [DEFAULT_CASES_DIR]
    if isinstance(paths, (str, bytes, os.PathLike)):
        paths = [paths]
    files = []
    for p in paths:
        p = os.fspath(p)
        if os.path.isdir(p):
            files.extend(os.path.join(p, n) for n in sorted(os.listdir(p))
                         if n.lower().endswith(".json"))
        elif os.path.isfile(p):
            files.append(p)
        else:
            raise CaseError("找不到用例路径：%s" % p)
    return files


def load_cases(paths=None) -> list:
    """读用例并校验；默认读包内 `cases/`。返回按 id 排序的 case 列表。"""
    cases, seen = [], {}
    for path in _expand_paths(paths):
        where = os.path.basename(path)
        for i, raw in enumerate(_file_items(path)):
            case = validate_case(raw, "%s#%d" % (where, i + 1))
            cid = case["id"]
            if cid in seen:
                raise CaseError("id 重复：%s（%s 与 %s）"
                                % (cid, seen[cid], where))
            seen[cid] = where
            cases.append(case)
    if not cases:
        raise CaseError("没有读到任何 case：%s" % ", ".join(_expand_paths(paths)))
    cases.sort(key=lambda c: (c["category"], c["id"]))
    return cases


def select_cases(cases, ids=None) -> list:
    """按 id 过滤（保持原顺序）；有 id 不在库里时直接报错，不静默少跑。"""
    if not ids:
        return list(cases)
    if isinstance(ids, str):
        ids = [x for x in ids.split(",") if x.strip()]
    want = [str(x).strip() for x in ids if str(x).strip()]
    known = {c["id"]: c for c in cases}
    missing = [x for x in want if x not in known]
    if missing:
        raise CaseError("用例不存在：%s（现有：%s）"
                        % (", ".join(missing), ", ".join(sorted(known))))
    picked = [known[x] for x in want]
    # 去重但保留用户给的顺序
    out, used = [], set()
    for c in picked:
        if c["id"] not in used:
            used.add(c["id"])
            out.append(c)
    return out
