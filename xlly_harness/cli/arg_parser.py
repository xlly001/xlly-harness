# -*- coding: utf-8 -*-
"""声明式 CLI 参数解析器（纯标准库，2026-11-10）。

要解决的问题
------------
现有 CLI 各自手工扫描 ``sys.argv``：``--key value`` 与 ``--key=value`` 两套写法
分头实现，短选项合并靠特判，未知参数被静默丢弃，``"0"`` 与 ``0`` 混用，重复
传参谁生效全凭各命令自己的约定。本模块把「命令行长什么样」变成一份可测的
声明：``Option`` 写规格，``ArgParser`` 按规格解析，出口只有 ``(values, errors)``。

三条设计判断
------------
1. **解析不抛异常**。一次扫描收集全部错误，错误以数据返回（``code`` 是 i18n
   key），调用方决定怎么显示、怎么退出。异常只用于「声明本身写错了」这类
   编程错误——那属于开发期就该炸的事，不该混进运行时错误流。
2. **失败向关闭侧倒（fail-closed）**。未知选项、缺值、类型不符、重复传参都
   记错误，不猜、不忽略、不降级成空串。
3. **``None`` / ``0`` / ``""`` / ``False`` 四态分开**。「没提供」用 ``None``
   表示，不用空串或 0 冒充；``--s ""`` 与不给 ``--s`` 是两件事。

支持的命令行形态
----------------
    --key value          长选项 + 独立值
    --key=value          长选项 + 内联值（空值写 ``--s=``）
    -k value / -kvalue   短选项
    -abc                 合并写：a、b 必须是 flag，c 可带值（取剩余串或下一个 token）
    --flag / --no-flag   布尔开关；``flag`` 不接受 ``--flag=value``（那是歧义，报错）
    --                   之后全部当位置参数，不再解析

一个明确取舍：给值选项取「独立写法」的值时，若下一个 token 是**已声明的选项**
或 ``--``，判 ``missing_value``，不把它当值吞掉；负数值建议写 ``--n=-1``
（``-n-1`` 亦可）。未声明的 ``--zzz`` 出现在值位仍按值处理——值位优先，且它
没有可归属的声明，吞成值比误报更可控。

``repeat`` 语义
---------------
    error（默认）   第二次出现即 ``duplicate_option``，并给出两次的 argv 下标
    last            取最后一次
    first           取第一次
    append          按出现顺序收集成 list

i18n 约定
---------
代码里不写死中英文句子：错误码即 i18n key（``cli.arg.*``），文案走
``xlly_harness.i18n.t``，缺词条时用本文件的英文兜底 ``_EN``。10 语种词条块作为
本批次交付物单独提供，**不内嵌在本文件**——避免与 ``i18n.py`` / ``i18n_data/``
形成第二份事实源（两处文案一旦漂移，测试与界面会各说各话）。
"""
from __future__ import annotations

import os
import re

#: 位置参数在 ``values`` 里的保留键；同名选项在声明期即被拒绝。
POSITIONAL_KEY = "positional"

#: 支持的取值种类。
KINDS = ("flag", "str", "int", "float", "path", "choice")

#: 支持的重复传参策略。
REPEATS = ("error", "last", "first", "append")

#: 整数只认十进制（``1_0`` / ``0x10`` / ``1.0`` 全部拒绝，避免跟 ``int()`` 的
#: 宽松解析混用——「宽松」正是本模块要消灭的不确定性）。
_INT_RE = re.compile(r"[+-]?[0-9]+\Z")
_FLOAT_RE = re.compile(
    r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")

#: 英文兜底文案。key 与 ``Option(..., help_key=...)``、错误码共用一套命名。
#: 语种翻译由 i18n 目录提供；这里是「词条没到位时也不能出现空界面」的最后一道。
_EN = {
    "cli.arg.unknown_option": "unknown option: {argv}",
    "cli.arg.missing_value": "option {name} requires a value",
    "cli.arg.flag_takes_no_value":
        "option {name} is a flag and does not take a value",
    "cli.arg.invalid_int": "option {name} expects an integer, got {value!r}",
    "cli.arg.invalid_float": "option {name} expects a number, got {value!r}",
    "cli.arg.invalid_choice":
        "option {name} expects one of [{choices}], got {value!r}",
    "cli.arg.duplicate_option":
        "option {name} given more than once (argv[{first}] and argv[{second}])",
    "cli.arg.missing_required": "missing required option: {name}",
    "cli.arg.usage.line": "usage: {head}",
    "cli.arg.usage.options": "[options]",
    "cli.arg.usage.args": "[--] [args...]",
    "cli.arg.help.options": "Options:",
    "cli.arg.help.double_dash":
        "Arguments after `--` are treated as positional and are not parsed.",
    "cli.arg.help.required": "(required)",
    "cli.arg.help.none": "no options declared; all tokens are positional",
}


def _text(key, **kw):
    """取词：优先 ``i18n.t``，缺词条时回英文兜底。

    ``i18n.t`` 对缺 key 的约定是「返回 key 本身」——这里据此判定是否回落，
    不额外维护一份「已注册 key」清单（清单会漂移，返回值不会）。
    """
    from .. import i18n
    text = i18n.t(key, **kw)
    if text and text != key:
        return text
    text = _EN.get(key, key)
    if kw:
        text = text.format(**kw)
    return text


def _error(reason, argv_index, name, **params):
    """构造一条错误。四个字段固定：code / argv_index / name / params。"""
    return {
        "code": "cli.arg." + reason,
        "argv_index": argv_index,
        "name": name,
        "params": params,
    }


def error_text(err):
    """把一条错误渲染成当前语言文本（面向用户时用，判定请只看 ``code``）。"""
    params = dict(err.get("params") or {})
    params.setdefault("name", err.get("name") or "")
    params.setdefault("index", err.get("argv_index", -1))
    return _text(err.get("code") or "", **params)


def _valid_literal(kind, value, choices):
    """声明期校验：默认值必须是该 kind 的合法字面量（bool 不算 int/float）。"""
    if kind == "flag":
        return isinstance(value, bool)
    if kind == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "choice":
        return value in choices
    return isinstance(value, str)


class Option:
    """一条选项声明。解析器只认这里写了的东西，未声明即未知。

    ``long`` 可以写 ``"verbose"`` 或 ``"--verbose"``（两种写法归一为后者）。
    ``short`` 是单字符（不带 ``-``）。``kind=choice`` 必须给 ``choices``；
    ``help_key`` 是帮助文本的 i18n key，缺失时显示 key 本身（便于发现漏译）。
    ``repeat="append"`` 不允许声明 ``default``：未提供即 ``None``，提供即按序
    列表，二者语义不同，用默认列表混在一起会让「空列表」与「没提供」难分辨。
    """

    __slots__ = ("name", "long", "short", "kind", "default", "required",
                 "repeat", "choices", "metavar", "help_key")

    def __init__(self, long, short=None, kind="str", default=None,
                 required=False, repeat="error", choices=None,
                 metavar=None, help_key=None):
        if not isinstance(long, str):
            raise ValueError("option name must be a string: %r" % (long,))
        name = long[2:] if long.startswith("--") else long
        if not _NAME_RE.match(name):
            raise ValueError("invalid option name: %r" % (long,))
        if name == POSITIONAL_KEY:
            raise ValueError("option name %r is reserved for positionals"
                             % (name,))
        if short is not None and not (isinstance(short, str)
                                      and len(short) == 1
                                      and short not in "-="):
            raise ValueError("short must be a single character: %r" % (short,))
        if kind not in KINDS:
            raise ValueError("unknown kind %r (allowed: %s)"
                             % (kind, ", ".join(KINDS)))
        if repeat not in REPEATS:
            raise ValueError("unknown repeat %r (allowed: %s)"
                             % (repeat, ", ".join(REPEATS)))
        if kind == "choice":
            if not choices:
                raise ValueError("kind=choice requires choices")
            choices = tuple(str(c) for c in choices)
        else:
            if choices:
                raise ValueError("choices only apply to kind=choice")
            choices = ()
        if required and default is not None:
            raise ValueError("required option %r cannot declare a default"
                             % (name,))
        if repeat == "append" and default is not None:
            raise ValueError("append option %r cannot declare a default"
                             % (name,))
        if default is not None and not _valid_literal(kind, default, choices):
            raise ValueError("default %r does not match kind %r"
                             % (default, kind))
        self.name = name
        self.long = "--" + name
        self.short = short
        self.kind = kind
        self.default = default
        self.required = bool(required)
        self.repeat = repeat
        self.choices = choices
        self.metavar = metavar
        self.help_key = help_key


class ArgParser:
    """按一组 ``Option`` 解析 argv。``parse`` 返回 ``(values, errors)``。"""

    def __init__(self, prog, options=()):
        if not isinstance(prog, str) or not prog:
            raise ValueError("prog must be a non-empty string")
        by_long, by_short = {}, {}
        ordered = []
        for item in options:
            if not isinstance(item, Option):
                raise TypeError("options must be Option instances: %r"
                                % (item,))
            if item.long in by_long:
                raise ValueError("duplicate option %s" % item.long)
            if item.short is not None and item.short in by_short:
                raise ValueError("duplicate short option -%s" % item.short)
            by_long[item.long] = item
            if item.short is not None:
                by_short[item.short] = item
            ordered.append(item)
        self.prog = prog
        self.options = tuple(ordered)
        self._by_long = by_long
        self._by_short = by_short

    def parse(self, argv):
        """解析 argv，返回 ``(values, errors)``；不抛解析期异常。"""
        return _parse(self, list(argv))

    def usage(self):
        """一行 usage，由声明推导。"""
        return _usage(self)

    def help_text(self):
        """多行帮助，列宽按最长 ``--long`` 对齐。"""
        return _help(self)

    def errors_text(self, errors):
        """把 ``parse`` 的错误列表整体渲染成当前语言文本。"""
        return [error_text(err) for err in errors]


def _metavar(opt):
    """值占位符。choice 直接列出可选值（帮助里要能看见枚举）。"""
    if opt.metavar:
        return opt.metavar
    if opt.kind == "choice":
        return "<" + "|".join(opt.choices) + ">"
    return {"int": "<int>", "float": "<float>",
            "path": "<path>"}.get(opt.kind, "<value>")


def _option_form(opt):
    """usage 里单个选项的写法：flag 只有名字，其余带值占位符。"""
    if opt.kind == "flag":
        return opt.long
    return opt.long + " " + _metavar(opt)


def _usage(parser: ArgParser) -> str:
    required = [o for o in parser.options if o.required]
    optional = [o for o in parser.options if not o.required]
    parts = [parser.prog]
    parts.extend(_option_form(opt) for opt in required)
    if optional:
        parts.append(_text("cli.arg.usage.options"))
    parts.append(_text("cli.arg.usage.args"))
    return _text("cli.arg.usage.line", head=" ".join(parts))


def _left_column(opt):
    """帮助左列：空出 4 格短选项位，保证 Long 名字左对齐。"""
    head = ("-" + opt.short + ", ") if opt.short else "    "
    if opt.kind == "flag":
        return head + opt.long
    return head + opt.long + " " + _metavar(opt)


def _describe(opt):
    parts = []
    if opt.help_key:
        parts.append(_text(opt.help_key))
    if opt.required:
        parts.append(_text("cli.arg.help.required"))
    return " ".join(parts)


def _help(parser: ArgParser) -> str:
    lines = [_usage(parser), ""]
    if not parser.options:
        lines.append(_text("cli.arg.help.none"))
        return "\n".join(lines)
    rows = [(_left_column(opt), _describe(opt)) for opt in parser.options]
    width = max(len(left) for left, _ in rows)
    lines.append(_text("cli.arg.help.options"))
    for left, desc in rows:
        text = "  " + left.ljust(width)
        if desc:
            text += "  " + desc
        lines.append(text.rstrip())
    lines.append("")
    lines.append(_text("cli.arg.help.double_dash"))
    return "\n".join(lines)


def _looks_like_option(parser, tok):
    """值位上「像选项」的判定，只认**已声明**的名字或 ``--``。

    未声明的 ``--zzz`` 返回 False（按值处理）：它在值位上没有可归属的声明，
    报 missing_value 反而会让「值恰好以 -- 开头」的合法输入无法表达。
    """
    if tok == "--":
        return True
    if tok.startswith("--"):
        name = tok[2:].split("=", 1)[0]
        if "--" + name in parser._by_long:
            return True
        if name.startswith("no-"):
            cand = parser._by_long.get("--" + name[3:])
            return cand is not None and cand.kind == "flag"
        return False
    if tok.startswith("-") and len(tok) > 1:
        return tok[1] in parser._by_short
    return False


def _take_next(parser, argv, i, opt, errors):
    """为给值选项取独立写法的值；取不到记 ``missing_value`` 并返回 None。"""
    nxt = argv[i + 1] if i + 1 < len(argv) else None
    if nxt is None or _looks_like_option(parser, nxt):
        errors.append(_error("missing_value", i, opt.long))
        return None
    return nxt


def _convert(opt, raw):
    """按 kind 转值，返回 ``(value, reason, params)``；reason 为 None 即成功。"""
    if opt.kind == "str":
        return raw, None, None
    if opt.kind == "path":
        return os.path.expanduser(raw), None, None
    if opt.kind == "int":
        if _INT_RE.match(raw):
            return int(raw), None, None
        return None, "invalid_int", {"value": raw}
    if opt.kind == "float":
        if _FLOAT_RE.match(raw):
            return float(raw), None, None
        return None, "invalid_float", {"value": raw}
    if opt.kind == "choice":
        if raw in opt.choices:
            return raw, None, None
        return None, "invalid_choice", {"value": raw,
                                        "choices": ", ".join(opt.choices)}
    raise AssertionError("flag values bypass _convert: %r" % (opt.kind,))


def _store(parser, values, seen, errors, opt, raw, arg_index, val_index,
           is_flag=False):
    """把一次出现写入 values，同时执行 repeat 策略。

    ``arg_index`` 是选项名 token 的下标，``val_index`` 是值 token 的下标；
    类型错误的 ``argv_index`` 取 ``val_index`` 而不是选项名所在下标——读日志的
    人要能直接跳到出错的那一格。
    """
    first = seen.get(opt.name)
    if first is not None:
        if opt.repeat == "error":
            errors.append(_error("duplicate_option", val_index, opt.long,
                                 first=first, second=arg_index))
            return
        if opt.repeat == "first":
            return
    if is_flag:
        value = raw
    else:
        value, reason, params = _convert(opt, raw)
        if reason:
            errors.append(_error(reason, val_index, opt.long, **params))
            seen.setdefault(opt.name, arg_index)
            return
    if opt.repeat == "append":
        current = values.get(opt.name)
        if not isinstance(current, list):
            current = []
            values[opt.name] = current
        current.append(value)
    else:
        values[opt.name] = value
    seen.setdefault(opt.name, arg_index)


def _parse_long(parser, values, seen, errors, argv, i):
    """解析一个 ``--`` 开头的 token；返回消费的 token 数（1 或 2）。"""
    tok = argv[i]
    name, sep, inline = tok[2:].partition("=")
    opt = parser._by_long.get("--" + name)
    negated = False
    if opt is None and name.startswith("no-"):
        cand = parser._by_long.get("--" + name[3:])
        if cand is not None and cand.kind == "flag":
            opt, negated = cand, True
    if opt is None:
        errors.append(_error("unknown_option", i, "--" + name, argv=tok))
        return 1
    if opt.kind == "flag":
        if sep:
            errors.append(_error("flag_takes_no_value", i, opt.long, argv=tok))
            return 1
        _store(parser, values, seen, errors, opt, not negated, i, i,
               is_flag=True)
        return 1
    if sep:
        _store(parser, values, seen, errors, opt, inline, i, i)
        return 1
    raw = _take_next(parser, argv, i, opt, errors)
    if raw is None:
        return 1
    _store(parser, values, seen, errors, opt, raw, i, i + 1)
    return 2


def _parse_short(parser, values, seen, errors, argv, i):
    """解析合并短选项；返回消费的 token 数（1 或 2）。"""
    tok = argv[i]
    body = tok[1:]
    j = 0
    while j < len(body):
        opt = parser._by_short.get(body[j])
        if opt is None:
            errors.append(_error("unknown_option", i, "-" + body[j], argv=tok))
            j += 1
            continue
        if opt.kind == "flag":
            if body[j + 1:j + 2] == "=":
                errors.append(_error("flag_takes_no_value", i, opt.long,
                                     argv=tok))
                return 1
            _store(parser, values, seen, errors, opt, True, i, i,
                   is_flag=True)
            j += 1
            continue
        rest = body[j + 1:]
        if rest.startswith("="):
            _store(parser, values, seen, errors, opt, rest[1:], i, i)
            return 1
        if rest:
            _store(parser, values, seen, errors, opt, rest, i, i)
            return 1
        raw = _take_next(parser, argv, i, opt, errors)
        if raw is None:
            return 1
        _store(parser, values, seen, errors, opt, raw, i, i + 1)
        return 2
    return 1


def _parse(parser: ArgParser, argv):
    """一次扫描：不抛异常，错误全部进列表。"""
    values = {}
    for opt in parser.options:
        values[opt.name] = opt.default
    values[POSITIONAL_KEY] = []
    seen = {}
    errors = []
    after_dd = False
    i = 0
    while i < len(argv):
        tok = argv[i]
        if after_dd:
            values[POSITIONAL_KEY].append(tok)
            i += 1
        elif tok == "--":
            after_dd = True
            i += 1
        elif tok.startswith("--") and len(tok) > 2:
            i += _parse_long(parser, values, seen, errors, argv, i)
        elif tok.startswith("-") and len(tok) > 1:
            i += _parse_short(parser, values, seen, errors, argv, i)
        else:
            values[POSITIONAL_KEY].append(tok)
            i += 1
    for opt in parser.options:
        if opt.required and opt.name not in seen:
            errors.append(_error("missing_required", -1, opt.long))
    return values, errors
