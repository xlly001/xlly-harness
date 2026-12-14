# -*- coding: utf-8 -*-
"""主题对比度探针（L03）：把「3.69 还是 2.41」变成可复查的一行数字。

为什么要有这个模块
------------------
颜色争议长期靠一次性脚本，跑完就丢：下一轮没人知道同一个数字是在哪个
主题、哪个底色、哪个色深档位、用什么函数量出来的。本模块只做**测量与
展示**，取色一律调用既有 API：

* ``cli/tui_roles.py``：语义角色表（``ROLES`` / ``BG_ROLES`` / ``theme()``）；
* ``cli/ui_spec.py``：``role_spec`` / ``color_params`` / ``contrast`` /
  ``rel_lum`` / ``_xterm`` / ``_xterm_rgb`` / ``SPEC_VERSION``。

探针不定义任何 RGB，不接管主题切换后的渲染，也不写任何文件。

输出契约
--------
1. 每一列标题都带口径：测量函数名、主题、底色、色深档位；
2. 所有默认值都显式打印来源（``config.TUI_THEME`` / ``ui_spec.level()`` /
   ``default:canvas``），未知主题、未知角色、未知档位一律显式失败，
   绝不静默回退 dark；
3. 纯 ASCII 表格，宽度按终端自适应；窄终端降级为单行 ``key=value``；
4. ``--diff`` 并排给出两主题下同一角色的对比度与色相；**diff 只比名义
   设计值，``--level`` 不作用于 diff 列**（该声明写进 ``--help`` 与 diff
   输出的第一行，避免把 256/16 档的降级值当成主题设计差异）。

用法::

    python -m xlly_harness.cli.tui_theme_probe
    python -m xlly_harness.cli.tui_theme_probe --theme light --level 256
    python -m xlly_harness.cli.tui_theme_probe --diff light
    python -m xlly_harness.cli.tui_theme_probe --domain spec --roles text,error
    python -m xlly_harness.cli.tui_theme_probe --selftest

``high-contrast`` 走 ``tui_render_bind.bind_theme``；该函数受
``XLLY_TUI_BIND_COLOR``（默认 1，唯一出口在 ``tui_render_bind`` 的默认值
常量里）控制。用户显式置 0 时该路径会静默回落 dark，所以探针发现开关未开
时临时置 1 并在输出里标明 ``forced_env``，测量完再还原环境变量与主题表。
临时置位包在 ``try/finally`` 里，异常路径同样还原；``--selftest`` 注入
``bind_theme`` 抛异常的用例，断言抛出后环境变量已回到原值。
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys

if __package__:
    from . import tui_roles as R
    from . import ui_spec as U
else:                                            # 直接脚本执行
    _HERE = os.path.dirname(os.path.abspath(__file__))
    _ROOT = os.path.dirname(os.path.dirname(_HERE))
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)
    from xlly_harness.cli import tui_roles as R  # noqa: E402
    from xlly_harness.cli import ui_spec as U    # noqa: E402

_PROG = "cli.tui_theme_probe"

#: 主题别名。与 ``tui_render_bind.THEME_ALIASES`` 同名同义，但这里**严格**
#: 校验：未登记的名字直接报错，不落回 dark。
_THEME_ALIASES = {
    "dark": "dark",
    "light": "light",
    "high-contrast": "high-contrast",
    "highcontrast": "high-contrast",
    "hc": "high-contrast",
    "contrast": "high-contrast",
}

#: 可在表里展示的主题名（顺序固定）。
_THEME_NAMES = ("dark", "light", "high-contrast")

#: 显式可选的色深档位；``auto`` 表示问 ``ui_spec.level()``。
_LEVELS = ("auto", "truecolor", "256", "16")

_DEFAULT_BG = "canvas"

#: 环境变量口径（原样打印，``<unset>`` 表示未设置）。
_ENV_KEYS = ("XLLY_CLI_COLOR", "NO_COLOR", "XLLY_NO_COLOR",
             "TERM", "COLORTERM", "XLLY_TUI_BIND_COLOR")


class _ProbeError(Exception):
    """参数 / 主题 / 角色错误：显式失败，不静默兜底。"""


# ═══════════════════════════════════════════════════════
# 一、主题应用与还原
# ═══════════════════════════════════════════════════════
def _norm_theme(raw):
    """外部主题名 → 规范名；未登记显式报错。"""
    key = str(raw or "").strip().lower().replace("_", "-")
    if key not in _THEME_ALIASES:
        raise _ProbeError("unknown theme %r (available: %s)"
                          % (raw, ", ".join(_THEME_NAMES)))
    return _THEME_ALIASES[key]


def _default_theme():
    """默认主题与其来源；来源必须原样打印。"""
    try:
        from .. import config as C
    except Exception as exc:                     # noqa: BLE001
        return "dark", "builtin(%s)" % type(exc).__name__
    raw = str(getattr(C, "TUI_THEME", "") or "").strip()
    if not raw:
        return "dark", "builtin(default)"
    return raw, "config.TUI_THEME"


def _snapshot_theme():
    """深拷贝 ``ui_spec`` 的主题表，退出时原样还原。"""
    return (U._THEME_NAME,
            {k: dict(v) for k, v in U._THEME_FG.items()},
            {k: dict(v) for k, v in U._THEME_BG.items()})


def _restore_theme(snap):
    U._THEME_NAME, U._THEME_FG, U._THEME_BG = snap[0], snap[1], snap[2]


def _bind_module():
    """按当前导入方式取 ``tui_render_bind``（兼容直接脚本执行）。"""
    if __package__:
        from . import tui_render_bind as B
    else:
        from xlly_harness.cli import tui_render_bind as B
    return B


def _apply_theme(canonical):
    """应用主题并返回口径信息；回落即抛错。

    dark / light 走 ``ui_spec.set_theme``；high-contrast 的完整色表只在
    ``tui_render_bind.bind_theme`` 里，且被**显式关闭**的
    ``XLLY_TUI_BIND_COLOR=0`` 挡着（默认是 1，不再需要强制置位）。这里在
    开关未开时临时打开并记录 ``forced_env``；开关本来开着则原样透传。
    """
    info = {"requested": canonical, "applied": canonical,
            "via": "ui_spec.set_theme", "bound": None,
            "forced_env": False, "bind_env": None, "detail": ""}
    if canonical in U.theme_names():
        U.set_theme(canonical)
        info["applied"] = U.theme_name()
    else:
        B = _bind_module()
        prev = os.environ.get(B.COLOR_ENV)
        forced = not B.color_enabled()
        if forced:
            os.environ[B.COLOR_ENV] = "1"
        try:
            detail = B.bind_theme(canonical)
        finally:
            if forced:
                if prev is None:
                    os.environ.pop(B.COLOR_ENV, None)
                else:
                    os.environ[B.COLOR_ENV] = prev
        info.update({
            "via": "tui_render_bind.bind_theme",
            "bound": bool(detail.get("bound")),
            "forced_env": forced,
            "bind_env": B.COLOR_ENV,
            "detail": "cached=%s reason=%s" % (
                detail.get("cached"), detail.get("reason") or "-"),
        })
        info["applied"] = U.theme_name()
    if info["applied"] != canonical:
        raise _ProbeError("theme fallback: requested=%s applied=%s via=%s %s"
                          % (canonical, info["applied"], info["via"],
                             info["detail"]))
    return info


def _selftest_env_guard():
    """注入 ``bind_theme`` 抛异常，断言 ``XLLY_TUI_BIND_COLOR`` 已还原。

    ``_apply_theme`` 的临时置位在 ``try/finally`` 里；本用例用假模块把
    ``bind_theme`` 换成直接抛 ``RuntimeError``，覆盖「探针崩一次就把
    ``XLLY_TUI_BIND_COLOR=1`` 留在进程里」的路径。返回 0=全过，1=有失败。
    """
    import types
    env = "XLLY_TUI_BIND_COLOR"
    saved_env = os.environ.get(env)
    snap = _snapshot_theme()
    real_bind = globals()["_bind_module"]
    lines = ["# selftest: env-guard (inject bind_theme exception)"]
    failures = 0
    seen = []

    def _boom(_name):
        seen.append(os.environ.get(env))
        raise RuntimeError("injected bind_theme failure")

    def _ok(_name):
        U._THEME_NAME = "high-contrast"
        return {"bound": True, "cached": False, "reason": "selftest"}

    cases = [
        ("raise/prev-unset", None, False, _boom, None),
        ("raise/prev-0", "0", False, _boom, "0"),
        ("ok/prev-0", "0", False, _ok, "0"),
        ("ok/prev-1", "1", True, _ok, "1"),
    ]
    for label, prev, enabled, action, want in cases:
        del seen[:]
        if prev is None:
            os.environ.pop(env, None)
        else:
            os.environ[env] = prev
        fake = types.SimpleNamespace(COLOR_ENV=env,
                                     color_enabled=lambda v=enabled: v,
                                     bind_theme=action)
        globals()["_bind_module"] = lambda f=fake: f
        raised = ""
        try:
            _apply_theme("high-contrast")
        except Exception as exc:                 # noqa: BLE001
            raised = type(exc).__name__
        got = os.environ.get(env)
        ok = got == want
        if label.startswith("raise"):
            ok = ok and raised == "RuntimeError" and seen == ["1"]
        else:
            ok = ok and not raised
        failures += 0 if ok else 1
        lines.append("# case %-17s prev=%s seen=%s raised=%-14s "
                     "env_after=%s want=%s %s"
                     % (label, prev, seen, raised or "-", got, want,
                        "PASS" if ok else "FAIL"))
        _restore_theme(snap)
    globals()["_bind_module"] = real_bind
    if saved_env is None:
        os.environ.pop(env, None)
    else:
        os.environ[env] = saved_env
    _restore_theme(snap)
    lines.append("# selftest: %s (%d/%d)"
                 % ("PASS" if not failures else "FAIL",
                    len(cases) - failures, len(cases)))
    _emit(lines)
    return 0 if not failures else 1


# ═══════════════════════════════════════════════════════
# 二、角色 / 底色解析（只调既有 API）
# ═══════════════════════════════════════════════════════
def _resolve_ui_name(name, bg=False):
    """``ui_spec`` 角色名 → ``{rgb, ansi, spec_name}``；未登记显式报错。"""
    if bg:
        if name not in U.BG_ROLES:
            raise _ProbeError("unknown ui_spec bg role %r (available: %s)"
                              % (name, ", ".join(sorted(U.BG_ROLES))))
        spec = U.role_spec(name, bg=True)
        base = name
    else:
        base = U.ALIASES.get(name, name)
        if base not in U.ROLES:
            raise _ProbeError("unknown ui_spec role %r (available: %s)"
                              % (name, ", ".join(sorted(U.ROLES))))
        spec = U.role_spec(base)
    if not spec or len(spec[0]) != 3:
        raise _ProbeError("ui_spec role %r has no RGB" % name)
    return {"rgb": tuple(int(c) for c in spec[0]),
            "ansi": str(spec[1] or ""), "spec_name": base}


def _resolve_target(target, bg=False):
    """``tui_roles.theme()`` 表项：字符串走 ui_spec，字典视为自定义 RGB。"""
    if isinstance(target, str):
        return _resolve_ui_name(target, bg=bg)
    if isinstance(target, dict):
        rgb = tuple(target.get("rgb") or ())
        if len(rgb) != 3:
            raise _ProbeError("custom role has no RGB: %r" % (target,))
        return {"rgb": tuple(int(c) for c in rgb),
                "ansi": str(target.get("ansi16") or ""), "spec_name": None}
    raise _ProbeError("unsupported role target: %r" % (target,))


def _resolve_role(domain, name, bg=False):
    """按域解析角色；未知角色显式报错。"""
    if domain == "tui":
        table = R.theme()["bg" if bg else "fg"]
        if name not in table:
            raise _ProbeError("unknown tui role %r (available: %s)"
                              % (name, ", ".join(sorted(table))))
        return _resolve_target(table[name], bg=bg)
    return _resolve_ui_name(name, bg=bg)


# ═══════════════════════════════════════════════════════
# 三、色深降级（解释真实下发的 SGR，不另建色表）
# ═══════════════════════════════════════════════════════
def _ansi16_rgb(code):
    """ANSI 16 色码 → 标准 xterm RGB（复用 ``ui_spec._xterm_rgb``）。"""
    try:
        n = int(str(code).strip())
    except ValueError:
        return None
    if 30 <= n <= 37:
        idx = n - 30
    elif 90 <= n <= 97:
        idx = n - 90 + 8
    elif 40 <= n <= 47:
        idx = n - 40
    elif 100 <= n <= 107:
        idx = n - 100 + 8
    else:
        return None
    return tuple(int(c) for c in U._xterm_rgb(idx))


def _params_rgb(params):
    """``ui_spec.color_params`` 的返回值 → 实际显示 RGB。"""
    if not params:
        return None
    p = [str(x) for x in params]
    if len(p) >= 5 and p[0] in ("38", "48") and p[1] == "2":
        try:
            return tuple(int(x) for x in p[2:5])
        except ValueError:
            return None
    if len(p) >= 3 and p[0] in ("38", "48") and p[1] == "5":
        try:
            return tuple(int(c) for c in U._xterm_rgb(int(p[2])))
        except ValueError:
            return None
    if len(p) == 1:
        return _ansi16_rgb(p[0])
    return None


def _shown_rgb(resolved, level, bg=False):
    """该档位下终端实际收到的 RGB；``none`` 返回 ``None``。"""
    if level == "none":
        return None
    if level == "truecolor":
        return tuple(resolved["rgb"])
    spec_name = resolved.get("spec_name")
    if spec_name:
        # 走真实下发路径：surface 的 256 档 x256 修正也在这里被读到。
        return _params_rgb(U.color_params(spec_name, level, bg=bg))
    if level == "256":
        return tuple(int(c) for c in U._xterm_rgb(U._xterm(resolved["rgb"])))
    return _ansi16_rgb(resolved["ansi"])


# ═══════════════════════════════════════════════════════
# 四、测量（只算，不改色）
# ═══════════════════════════════════════════════════════
def _hex(rgb):
    if rgb is None:
        return "-"
    return "#%02X%02X%02X" % tuple(int(c) for c in rgb)


def _hue(rgb):
    """HSL 色相（0..360）；无彩色返回 ``None``。"""
    if rgb is None:
        return None
    r, g, b = (float(c) / 255.0 for c in rgb)
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d == 0:
        return None
    if mx == r:
        h = ((g - b) / d) % 6.0
    elif mx == g:
        h = (b - r) / d + 2.0
    else:
        h = (r - g) / d + 4.0
    return h * 60.0


def _hue_delta(a, b):
    """色相差（B-A），归一到 -180..180；任一缺失返回 ``None``。"""
    if a is None or b is None:
        return None
    return ((float(b) - float(a) + 180.0) % 360.0) - 180.0


def _error_row(role, reason):
    return {"role": role, "rgb": None, "hex": "-", "hue": None,
            "lum": None, "cr": None, "ansi": "", "spec": None,
            "err": reason}


def _measure_row(role, resolved, bg_rgb):
    """单角色名义测量：主题 RGB、色相、亮度、对底色对比度。"""
    rgb = tuple(resolved["rgb"])
    return {"role": role, "rgb": rgb, "hex": _hex(rgb),
            "hue": _hue(rgb), "lum": U.rel_lum(rgb),
            "cr": U.contrast(rgb, bg_rgb) if bg_rgb is not None else None,
            "ansi": resolved["ansi"], "spec": resolved["spec_name"],
            "err": ""}


def _degrade_rows(rows, bg_res, level):
    """按色深档位重算实际显示 RGB 与对比度损失。"""
    bg_disp = _shown_rgb(bg_res, level, bg=True)
    out = []
    for row in rows:
        if row["err"] or row["rgb"] is None:
            out.append(dict(row, disp=None, disp_hex="-", cr_d=None, dcr=None))
            continue
        pseudo = {"rgb": row["rgb"], "ansi": row["ansi"],
                  "spec_name": row["spec"]}
        fg_disp = _shown_rgb(pseudo, level, bg=False)
        cr_d = (U.contrast(fg_disp, bg_disp)
                if fg_disp is not None and bg_disp is not None else None)
        dcr = (cr_d - row["cr"]
               if cr_d is not None and row["cr"] is not None else None)
        out.append(dict(row, disp=fg_disp, disp_hex=_hex(fg_disp),
                        cr_d=cr_d, dcr=dcr))
    return out


def _collision_groups(rows, field):
    """同一 RGB 的角色分组（保持首次出现顺序，只回 >=2 的组）。"""
    groups = {}
    for row in rows:
        if row.get("err"):
            continue
        key = row.get(field)
        if key in (None, "", "-"):
            continue
        groups.setdefault(key, []).append(row["role"])
    return [(k, v) for k, v in groups.items() if len(v) > 1]


# ═══════════════════════════════════════════════════════
# 五、收集
# ═══════════════════════════════════════════════════════
def _collect(ctx, canonical):
    """应用某主题后完成一次完整测量。"""
    info = _apply_theme(canonical)
    bg_res = _resolve_role(ctx["domain"], ctx["bg"], bg=True)
    rows = []
    for role in ctx["roles"]:
        try:
            resolved = _resolve_role(ctx["domain"], role)
        except _ProbeError as exc:
            rows.append(_error_row(role, str(exc)))
            continue
        rows.append(_measure_row(role, resolved, bg_res["rgb"]))
    deg = None
    if ctx["level"] in ("256", "16"):
        deg = _degrade_rows(rows, bg_res, ctx["level"])
    return {"info": info, "bg": bg_res, "rows": rows, "deg": deg,
            "coll_nominal": _collision_groups(rows, "hex"),
            "coll_level": (_collision_groups(deg, "disp_hex")
                           if deg is not None else [])}


# ═══════════════════════════════════════════════════════
# 六、渲染：ASCII 表格 / 单行 key=value
# ═══════════════════════════════════════════════════════
def _num(value, digits=2):
    return "-" if value is None else ("%%.%df" % digits) % value


def _hue_text(value):
    return "-" if value is None else "%.1f" % value


def _table(headers, rows, numeric=()):
    """纯 ASCII 表格；``numeric`` 是右对齐列下标集合。"""
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    sep = "+" + "+".join("-" * (w + 2) for w in widths) + "+"

    def _line(cells):
        parts = []
        for i, cell in enumerate(cells):
            body = (cell.rjust(widths[i]) if i in numeric
                    else cell.ljust(widths[i]))
            parts.append(" " + body + " ")
        return "|" + "|".join(parts) + "|"

    out = [sep, _line(headers), sep]
    out += [_line([str(c) for c in row]) for row in rows]
    out.append(sep)
    return out


def _env_line():
    parts = []
    for key in _ENV_KEYS:
        val = os.environ.get(key)
        parts.append("%s=%s" % (key, "<unset>" if not val else val))
    try:
        tty = "yes" if sys.stdout.isatty() else "no"
    except Exception:                             # noqa: BLE001
        tty = "unknown"
    return " ".join(parts) + " tty=" + tty


def _theme_line(info):
    line = ("# theme: requested=%s applied=%s via=%s bound=%s"
            % (info["requested"], info["applied"], info["via"],
               "-" if info["bound"] is None else str(info["bound"])))
    if info["forced_env"]:
        line += (" forced_env=%s=1 (explicit 0 falls back to dark;"
                 " default is 1)") % info["bind_env"]
    if info["detail"]:
        line += " " + info["detail"]
    return line


def _provenance(ctx, info, bg_res, scope_source, rows):
    lines = ["# %s  spec=%s" % (_PROG, U.SPEC_VERSION),
             _theme_line(info)]
    lines.append("# bg: %s source=%s rgb=%s"
                 % (ctx["bg"], ctx["bg_src"], _hex(bg_res["rgb"])))
    lines.append("# level: %s source=%s %s"
                 % (ctx["level"], ctx["level_src"], _env_line()))
    lines.append("# width: %d source=%s" % (ctx["width"], ctx["width_src"]))
    lines.append("# scope: domain=%s source=%s roles=%d/%d source=%s"
                 % (ctx["domain"], ctx["domain_src"], len(ctx["roles"]),
                    ctx["pool"], scope_source))
    lines.append("# measure: rgb=ui_spec.role_spec; hue=HSL(rgb); "
                 "lum=ui_spec.rel_lum; cr=ui_spec.contrast(fg,bg)")
    lines.append("# nominal columns are theme-palette RGB "
                 "(level-independent); degraded columns follow level")
    for row in rows:
        if row["err"]:
            lines.append("# unresolved: role=%s reason=%s"
                         % (row["role"], row["err"]))
    return lines


def _collision_lines(title, groups, key_name):
    if not groups:
        return ["# collisions %s: none" % title]
    out = ["# collisions %s (scope=selected):" % title]
    for key, roles in groups:
        out.append("#   count=%d %s=%s roles=%s"
                   % (len(roles), key_name, key, ",".join(roles)))
    return out


def _fit(provenance, wide_body, narrow_body, width):
    """宽表放得下就出表，否则降级为单行 key=value。"""
    need = max((len(x) for x in wide_body), default=0)
    if need <= width:
        return provenance + wide_body
    note = "# format=lines (table needs %d cols, width=%d)" % (need, width)
    return provenance + [note] + narrow_body


def _nominal_table(data, applied, bg_name):
    headers = ["role", "rgb/role_spec@%s" % applied,
               "hue/HSL@%s" % applied, "lum/rel_lum@%s" % applied,
               "cr/contrast@%s/bg=%s" % (applied, bg_name)]
    rows = []
    for row in data["rows"]:
        rows.append([row["role"], row["hex"], _hue_text(row["hue"]),
                     _num(row["lum"], 4), _num(row["cr"], 2)])
    return _table(headers, rows, numeric={2, 3, 4})


def _degraded_table(data, level, bg_name):
    headers = ["role", "disp/%s_rgb@%s" % (
                   "ansi16" if level == "16" else "xterm", level),
               "cr_d/contrast@%s/bg=%s" % (level, bg_name),
               "dcr/cr_d-cr@%s" % level]
    rows = []
    for row in data["deg"] or []:
        rows.append([row["role"], row["disp_hex"], _num(row["cr_d"], 2),
                     _num(row["dcr"], 2)])
    return _table(headers, rows, numeric={1, 2, 3})


def _kv(pairs):
    return " ".join("%s=%s" % (k, v) for k, v in pairs)


def _single_lines(data, ctx):
    deg = {row["role"]: row for row in (data["deg"] or [])}
    out = []
    for row in data["rows"]:
        pairs = [("role", row["role"]), ("rgb", row["hex"]),
                 ("hue", _hue_text(row["hue"])),
                 ("lum", _num(row["lum"], 4)),
                 ("cr", _num(row["cr"], 2))]
        if row["err"]:
            pairs.append(("err", "unresolved"))
        if data["deg"] is not None:
            d = deg.get(row["role"]) or {}
            pairs += [("disp", d.get("disp_hex") or "-"),
                      ("cr_d", _num(d.get("cr_d"), 2)),
                      ("dcr", _num(d.get("dcr"), 2))]
        pairs += [("theme", data["info"]["applied"]),
                  ("bg", ctx["bg"]), ("level", ctx["level"])]
        out.append(_kv(pairs))
    return out


def _render_single(data, ctx):
    provenance = _provenance(ctx, data["info"], data["bg"],
                             ctx["roles_src"], data["rows"])
    applied = data["info"]["applied"]
    wide = _nominal_table(data, applied, ctx["bg"])
    if data["deg"] is not None:
        wide += [""] + _degraded_table(data, ctx["level"], ctx["bg"])
    wide += [""] + _collision_lines(
        "@theme=%s key=hex/role_spec" % applied,
        data["coll_nominal"], "rgb")
    narrow = _single_lines(data, ctx)
    narrow += [""] + _collision_lines(
        "@theme=%s key=hex/role_spec" % applied,
        data["coll_nominal"], "rgb")
    if data["deg"] is not None:
        wide += [""] + _collision_lines(
            "@level=%s key=disp_hex" % ctx["level"],
            data["coll_level"], "disp")
        narrow += _collision_lines(
            "@level=%s key=disp_hex" % ctx["level"],
            data["coll_level"], "disp")
    return _fit(provenance, wide, narrow, ctx["width"])


def _diff_provenance(ctx, a, b):
    lines = ["# diff: nominal theme-palette values only; --level is NOT "
             "applied to diff columns",
             "# %s  spec=%s" % (_PROG, U.SPEC_VERSION),
             _theme_line(a["info"]), _theme_line(b["info"])]
    lines.append("# bg: %s source=%s rgb_a=%s rgb_b=%s"
                 % (ctx["bg"], ctx["bg_src"], _hex(a["bg"]["rgb"]),
                    _hex(b["bg"]["rgb"])))
    lines.append("# level: %s source=%s %s"
                 % (ctx["level"], ctx["level_src"], _env_line()))
    lines.append("# width: %d source=%s" % (ctx["width"], ctx["width_src"]))
    lines.append("# scope: domain=%s source=%s roles=%d/%d source=%s"
                 % (ctx["domain"], ctx["domain_src"], len(ctx["roles"]),
                    ctx["pool"], ctx["roles_src"]))
    lines.append("# measure: cr=ui_spec.contrast(role_spec(fg),"
                 "role_spec(bg,bg=True)); hue=HSL(rgb); "
                 "lum=ui_spec.rel_lum")
    lines.append("# columns: rgb=ui_spec.role_spec; hue=HSL; "
                 "cr=ui_spec.contrast; dcr=cr(B)-cr(A); "
                 "dhue=HSL(B)-HSL(A)")
    if ctx["level"] != "truecolor":
        lines.append("# note: level=%s is not applied to diff columns; "
                     "use single-theme mode for degradation"
                     % ctx["level"])
    for tag, data in (("A", a), ("B", b)):
        for row in data["rows"]:
            if row["err"]:
                lines.append("# unresolved %s: role=%s reason=%s"
                             % (tag, row["role"], row["err"]))
    return lines


def _diff_rows(a, b):
    by_b = {row["role"]: row for row in b["rows"]}
    rows = []
    for row_a in a["rows"]:
        row_b = by_b.get(row_a["role"]) or _error_row(row_a["role"], "missing")
        rows.append((row_a, row_b))
    return rows


def _diff_table(pairs, a_name, b_name):
    headers = ["role", "rgb/A>B", "hue/A>B", "cr/A@%s" % a_name,
               "cr/B@%s" % b_name, "dcr/B-A", "dhue/B-A"]
    rows = []
    for row_a, row_b in pairs:
        rows.append([
            row_a["role"],
            "%s>%s" % (row_a["hex"], row_b["hex"]),
            "%s>%s" % (_hue_text(row_a["hue"]), _hue_text(row_b["hue"])),
            _num(row_a["cr"], 2), _num(row_b["cr"], 2),
            _num(None if (row_a["cr"] is None or row_b["cr"] is None)
                 else row_b["cr"] - row_a["cr"], 2),
            _num(_hue_delta(row_a["hue"], row_b["hue"]), 1),
        ])
    return _table(headers, rows, numeric={3, 4, 5, 6})


def _diff_lines(pairs, ctx, a_name, b_name):
    out = []
    for row_a, row_b in pairs:
        pairs_kv = [
            ("role", row_a["role"]),
            ("rgb_a", row_a["hex"]), ("rgb_b", row_b["hex"]),
            ("hue_a", _hue_text(row_a["hue"])),
            ("hue_b", _hue_text(row_b["hue"])),
            ("cr_a", _num(row_a["cr"], 2)), ("cr_b", _num(row_b["cr"], 2)),
            ("dcr", _num(None if (row_a["cr"] is None or row_b["cr"] is None)
                         else row_b["cr"] - row_a["cr"], 2)),
            ("dhue", _num(_hue_delta(row_a["hue"], row_b["hue"]), 1)),
            ("theme_a", a_name), ("theme_b", b_name),
            ("bg", ctx["bg"]), ("level", ctx["level"]),
        ]
        out.append(_kv(pairs_kv))
    return out


def _render_diff(ctx, a, b):
    a_name, b_name = a["info"]["applied"], b["info"]["applied"]
    provenance = _diff_provenance(ctx, a, b)
    pairs = _diff_rows(a, b)
    wide = _diff_table(pairs, a_name, b_name)
    wide += [""] + _collision_lines("@theme=%s key=hex/role_spec" % a_name,
                                    a["coll_nominal"], "rgb")
    wide += _collision_lines("@theme=%s key=hex/role_spec" % b_name,
                             b["coll_nominal"], "rgb")
    narrow = _diff_lines(pairs, ctx, a_name, b_name)
    narrow += [""] + _collision_lines("@theme=%s key=hex/role_spec" % a_name,
                                      a["coll_nominal"], "rgb")
    narrow += _collision_lines("@theme=%s key=hex/role_spec" % b_name,
                               b["coll_nominal"], "rgb")
    if a_name == b_name:
        provenance.append("# note: diff themes identical (%s)" % a_name)
    return _fit(provenance, wide, narrow, ctx["width"])


def _emit(lines):
    """逐行转义到纯 ASCII，避免任何非 ASCII 字符混进表格。"""
    safe = [line.encode("ascii", "backslashreplace").decode("ascii")
            for line in lines]
    sys.stdout.write("\n".join(safe) + "\n")


# ═══════════════════════════════════════════════════════
# 七、命令行
# ═══════════════════════════════════════════════════════
def _build_parser():
    parser = argparse.ArgumentParser(
        prog="python -m xlly_harness.cli.tui_theme_probe",
        description="Theme contrast probe (read-only: no color picking).")
    parser.add_argument("--theme", metavar="NAME",
                        help="dark|light|high-contrast "
                             "(default: config.TUI_THEME)")
    parser.add_argument("--bg", metavar="ROLE",
                        help="background role (default: canvas)")
    parser.add_argument("--roles", metavar="LIST",
                        help="comma-separated role subset")
    parser.add_argument("--domain", choices=("tui", "spec"), default=None,
                        help="role domain (default: tui)")
    parser.add_argument("--level", choices=_LEVELS, default="auto",
                        help="color depth for single-theme columns "
                             "(default: ui_spec.level()); NOT applied to "
                             "--diff columns")
    parser.add_argument("--diff", metavar="THEME",
                        help="side-by-side diff against another theme; "
                             "compares nominal theme-palette values only, "
                             "--level is NOT applied (first output line "
                             "repeats this contract)")
    parser.add_argument("--width", type=int, default=0,
                        help="output width (default: terminal width)")
    parser.add_argument("--selftest", action="store_true",
                        help="run env-guard regression: inject a raising "
                             "bind_theme and assert XLLY_TUI_BIND_COLOR is "
                             "restored (rc=0 pass, rc=1 fail)")
    return parser


def _pick_roles(domain, raw):
    if domain == "tui":
        pool = list(R.ROLES)
    else:
        pool = list(U.ROLES)
    if not raw:
        return pool, "default:%s" % ("tui_roles.ROLES" if domain == "tui"
                                     else "ui_spec.ROLES")
    out = []
    for item in str(raw).split(","):
        name = item.strip()
        if not name:
            continue
        if name not in pool:
            raise _ProbeError("unknown role %r in --roles (available: %s)"
                              % (name, ", ".join(sorted(pool))))
        if name not in out:
            out.append(name)
    if not out:
        raise _ProbeError("--roles is empty")
    return out, "cli:--roles"


def _make_ctx(args):
    theme_raw, theme_src = ((args.theme, "cli:--theme") if args.theme
                            else _default_theme())
    theme = _norm_theme(theme_raw)
    diff = _norm_theme(args.diff) if args.diff else None
    if args.level == "auto":
        level = U.level()
        level_src = "ui_spec.level()"
    else:
        level = args.level
        level_src = "cli:--level"
    if level not in ("truecolor", "256", "16", "none"):
        raise _ProbeError("unknown level %r" % level)
    domain = args.domain or "tui"
    domain_src = "cli:--domain" if args.domain else "default:tui"
    roles, roles_src = _pick_roles(domain, args.roles)
    bg = str(args.bg or _DEFAULT_BG).strip()
    bg_src = "cli:--bg" if args.bg else "default:%s" % _DEFAULT_BG
    if domain == "tui":
        if bg not in R.BG_ROLES:
            raise _ProbeError("unknown tui bg role %r (available: %s)"
                              % (bg, ", ".join(sorted(R.BG_ROLES))))
        pool = len(R.ROLES)
    else:
        if bg not in U.BG_ROLES:
            raise _ProbeError("unknown ui_spec bg role %r (available: %s)"
                              % (bg, ", ".join(sorted(U.BG_ROLES))))
        pool = len(U.ROLES)
    cols = shutil.get_terminal_size((100, 24)).columns
    if args.width > 0:
        width, width_src = args.width, "cli:--width"
    else:
        width, width_src = cols, "terminal:%d" % cols
    return {"theme": theme, "theme_req": theme_raw, "theme_src": theme_src,
            "diff": diff, "level": level, "level_src": level_src,
            "domain": domain, "domain_src": domain_src,
            "roles": roles, "roles_src": roles_src,
            "pool": pool, "bg": bg, "bg_src": bg_src,
            "width": max(20, int(width)), "width_src": width_src}


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest_env_guard()
    try:
        ctx = _make_ctx(args)
    except _ProbeError as exc:
        sys.stderr.write("ERR %s\n" % exc)
        return 2
    snap = _snapshot_theme()
    try:
        if ctx["diff"]:
            a = _collect(ctx, ctx["theme"])
            b = _collect(ctx, ctx["diff"])
            lines = _render_diff(ctx, a, b)
        else:
            lines = _render_single(_collect(ctx, ctx["theme"]), ctx)
        _emit(lines)
    except _ProbeError as exc:
        sys.stderr.write("ERR %s\n" % exc)
        return 3
    finally:
        _restore_theme(snap)
    return 0


if __name__ == "__main__":
    sys.exit(main())
