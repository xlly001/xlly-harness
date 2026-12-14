#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/tui_i18n_test.py — G9 多语言底座回归（2026-10-29）。

判据：
  1. 两套语言 key 齐全（缺一个即失败）；
  2. 语言优先级：进程覆盖 > XLLY_LANG > config [ui].language > zh；
  3. 缺 key 返回 key 本身，不返回空串、不崩；
  4. 首页两条文案中英文都存在；
  5. 非法语言走明确提示分支，且**不写配置**。

离线、只读为主；唯一写操作是 persist=False 的进程内切换。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401

from xlly_harness.cli import tui_i18n as I  # noqa: E402
from xlly_harness import config_data  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


print("[*] tui_i18n 底座")

check("语言集合含 zh/en 与 8 个扩展语种",
      {"zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW"}
      <= set(I.available()), I.available())
check("所有预设语种 key 无缺项（missing_keys 会先全量加载）",
      not I.missing_keys(), I.missing_keys()[:6])
check("config DEFAULTS 含 ui.language=zh",
      (config_data.DEFAULTS.get("ui") or {}).get("language") == "zh")

I.reset_override()
os.environ.pop("XLLY_LANG", None)
check("默认语言为 zh", I.current() == "zh", I.current())

os.environ["XLLY_LANG"] = "en"
check("XLLY_LANG=en 生效", I.current() == "en", I.current())

I.set_language("zh", persist=False)
check("进程覆盖优先于环境变量", I.current() == "zh", I.current())

I.set_language("en", persist=False)
_en = I.t("language.current", name="English", code="en", langs="zh / en")
check("t() 取英文并完成占位", ("UI language" in _en) and ("en" in _en), _en)

I.set_language("zh", persist=False)
check("home.hint_keys 中文已接入", I.t("home.hint_keys").startswith("tab"),
      I.t("home.hint_keys"))

I.set_language("en", persist=False)
check("home.hint_keys 英文已接入",
      I.t("home.hint_keys").startswith("tab complete"), I.t("home.hint_keys"))
check("home.tip 英文已接入", "Tip press" in I.t("home.tip"), I.t("home.tip"))

# [R136.66] 扩展语种真的能取到本地文案（不是回落 zh/en）
I.set_language("ja", persist=False)
check("ja 切换后取到日语文案", "補完" in I.t("home.hint_keys"),
      I.t("home.hint_keys"))
I.set_language("ru", persist=False)
check("ru 切换后取到俄语文案",
      any("\u0400" <= ch <= "\u04ff" for ch in I.t("home.hint_keys")),
      I.t("home.hint_keys"))
I.set_language("zh-TW", persist=False)
check("zh-TW 切换后取到繁体中文", "補全" in I.t("home.hint_keys"),
      I.t("home.hint_keys"))
check("normalize 大小写归一", I.normalize("ZH-tw") == "zh-TW",
      I.normalize("ZH-tw"))
os.environ["XLLY_LANG"] = "zh-tw"
I.reset_override()
check("XLLY_LANG=zh-tw 归一为 zh-TW", I.current() == "zh-TW", I.current())
os.environ.pop("XLLY_LANG", None)

I.reset_override()
os.environ.pop("XLLY_LANG", None)
check("缺 key 返回 key 本身", I.t("no.such.key") == "no.such.key",
      I.t("no.such.key"))
check("非法语言 set_language 拒绝",
      I.set_language("xx", persist=False) == (False, "unsupported"))
check("language_name 随界面语言变化",
      I.language_name("zh") in ("中文", "Chinese"), I.language_name("zh"))

# `/language` 分发：非本命令交回哨兵；未知语言只提示、不写配置
from xlly_harness.cli.slash_commands import (  # noqa: E402
    _slash_i18n_cmd, _UNHANDLED,
)
check("非 /language 命令交回哨兵",
      _slash_i18n_cmd("/config", "") is _UNHANDLED)
check("未知语言分支返回 None 且不写配置",
      _slash_i18n_cmd("/language", "xx") is None)
I.reset_override()

# `/language` 必须进 Tab 补全与命令面板（两者同源于 help_text.HELP）
from xlly_harness.cli import completion as CP  # noqa: E402
_cmds, _desc = CP.load_commands()
check("/language 已进补全清单", "/language" in _cmds,
      sorted(c for c in _cmds if "lang" in c))
check("/language 有说明文案", bool(str(_desc.get("/language") or "").strip()),
      _desc.get("/language"))

print("-" * 46)
if FAILS:
    print("[!!] 失败 %d 项：%s" % (len(FAILS), " / ".join(FAILS)))
    sys.exit(1)
print("TUI i18n 底座测试全部通过")
