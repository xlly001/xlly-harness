# -*- coding: utf-8 -*-
"""发布版本位一致性：六处必须同步。

六处 = pyproject.toml / `xlly_harness.__init__.__version__` /
`tui_app.VERSION` / `tui_state.VERSION` / `tools.files._BAK_TAG` /
`tools/manifest.json` 的 version。

[2026-11-08 0.45.1] `tui_app.VERSION` 与 `tui_state.VERSION` 改为从包
`__version__` 派生（不写字面量）。本测试两种形态都接受，但派生形态必须真的
`from .. import __version__` 且其值等于包版本 —— 防止「假派生」（换个名字继续
硬编码）。banner 不再单列：`cli/tui_native2.py` 已是 `render(version=__version__)`。
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _literal(rel, pattern, label):
    m = re.search(pattern, _read(rel), re.M)
    if not m:
        raise SystemExit("[!!] %s 找不到 %s" % (rel, label))
    return m.group(1)


def _version_site(rel, pkg_version):
    """VERSION 位：字面量返回其值；派生返回包版本，并校验真导入。"""
    text = _read(rel)
    m = re.search(r'^VERSION\s*=\s*(?:"([^"]+)"|(__version__))\s*$', text, re.M)
    if not m:
        raise SystemExit("[!!] %s 找不到 VERSION（字面量或 __version__）" % rel)
    if m.group(2) == "__version__":
        if not re.search(r'^from \.\. import __version__\s*$', text, re.M):
            raise SystemExit(
                "[!!] %s 用 __version__ 但缺少 from .. import __version__（假派生）" % rel)
        return pkg_version
    return m.group(1)


def main():
    vals = {}
    vals["__init__"] = _literal("xlly_harness/__init__.py",
                                r'__version__\s*=\s*"([^"]+)"', "__version__")
    pkg = vals["__init__"]
    vals["pyproject"] = _literal("pyproject.toml",
                                 r'^version\s*=\s*"([^"]+)"', "version")
    vals["tui_app"] = _version_site("xlly_harness/cli/tui_app.py", pkg)
    # [2026-10-27 第二十六刀] tui_app 改为门面后，版本也在 tui_state
    # （State.version 的默认值读它）；两处同源，否则 State 显示的版本会漂。
    vals["tui_state"] = _version_site("xlly_harness/cli/tui_state.py", pkg)
    vals["_BAK_TAG"] = _literal("xlly_harness/tools/files.py",
                                r'_BAK_TAG\s*=\s*"([^"]+)"', "_BAK_TAG")
    # [2026-11-08 C6b] 工具清单自带版本号，长期漏在版本一致性之外：
    # 它决定 `/tools` 清单与安装侧的兼容判定，漂了不会报错只会行为不一致。
    vals["manifest"] = _literal("xlly_harness/tools/manifest.json",
                                r'"version"\s*:\s*"([^"]+)"', "manifest version")
    ok = len(set(vals.values())) == 1
    print(("  [ok] " if ok else "  [!!] ")
          + "六处版本位一致 " + str(vals))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
