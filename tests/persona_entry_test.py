# -*- coding: utf-8 -*-
"""验证 TUI 设置中心的「人格」入口能真的打开选择面板。"""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_settings as TS
from xlly_harness.persona import store as PS

ok = bad = 0


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("  [ok] %s %s" % (name, extra))
    else:
        bad += 1
        print("  [!!] %s %s" % (name, extra))


class Stub:
    pass


s = Stub()
s.st = types.SimpleNamespace(dialog={})
s.calls = []
s.picked = None
s._notice = lambda *a, **k: s.calls.append(("notice", a[0] if a else ""))
s._persona_flow = lambda m: s.calls.append(("flow", m))
s._slash_item_row = lambda dlg, it: 0


def _ocp(title, values, labels, current, apply_fn, anchor_row=None, hint=""):
    s.picked = {"title": title, "vals": list(values),
                "labels": list(labels), "cur": current, "apply": apply_fn}


s._open_choice_popup = _ocp
s._settings_persona = types.MethodType(TS.SettingsMixin._settings_persona, s)

print("== 现有数据 ==")
lst = PS.list_personas()
cur = PS.get_current()
print("  人格数：%d  当前：%s" % (len(lst), cur))
for p in lst[:5]:
    print("    - %s (%s)" % (p.get("name"), p.get("label")))

print("\n== 打开面板 ==")
s._settings_persona({})
check("弹出了选择面板", s.picked is not None,
      "| %s" % (s.picked["title"] if s.picked else "没弹出"))
if s.picked:
    vals = s.picked["vals"]
    labels = s.picked["labels"]
    print("  标题：%s" % s.picked["title"])
    print("  当前标记：%s" % s.picked["cur"])
    print("  选项数：%d" % len(vals))
    for v, lb in list(zip(vals, labels))[:9]:
        print("    %-18s %s" % (v, lb))
    check("含新建入口", "__new__" in vals)
    check("含编辑入口", "__edit__" in vals)
    check("含删除入口", "__del__" in vals)
    names = [p.get("name") for p in lst]
    check("列出了真实人格", any(v in names for v in vals),
          "%d 个真名" % len([v for v in vals if v in names]))
    check("当前人格被标记", s.picked["cur"] == cur, "-> %s" % s.picked["cur"])
    check("labels 与 values 等长", len(vals) == len(labels))

    print("\n== 点「新建」 ==")
    s.picked["apply"]("__new__")
    check("触发 _persona_flow(new)", ("flow", "new") in s.calls,
          "-> %s" % s.calls)

    print("\n== 点不存在的名字 ==")
    s.calls.clear()
    s.picked["apply"]("__nope_not_here__")
    check("给出提示", any(c[0] == "notice" for c in s.calls), "-> %s" % s.calls)

print("\n结果: %d 通过 / %d 失败" % (ok, bad))
sys.exit(0 if bad == 0 else 1)
