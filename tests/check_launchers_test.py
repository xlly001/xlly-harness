#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四端启动器校验器的门禁测试（R136.85 / T619–T623）。

覆盖：
  * 正例：四端一致时必须报绿（不能是永远红的「狼来了」校验器）；
  * 反例 1：某处版本号改一位 → 报红并点名文件与行号；
  * 反例 2：启动器指向不存在的脚本 → 报红；
  * 反例 3：启动器入口与主入口不是同一个文件 → 报红；
  * 机器可读 JSON：--json-out 必须可被 json.load 解析；
  * 真实仓库：五个版本位互相一致、四端都落到主入口。

所有反例都在临时目录里构造，绝不修改真实启动器。零第三方依赖。

运行：
  python tests/check_launchers_test.py -v
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
REPO_ROOT = HARNESS.parent
sys.path.insert(0, str(HARNESS / "scripts"))

import check_launchers as check  # noqa: E402

FIXTURE_FILES = {
    "README.md": "# XLLY（v0.45.2）\n\n当前版本：0.45.2\n",
    "pyproject.toml": "[build-system]\nrequires = []\n",
    "xlly-harness/pyproject.toml": (
        '[project]\nname = "xlly-harness"\nversion = "0.45.2"\n'),
    "docs/status/QUALITY.json": '{\n  "version": "0.45.2"\n}\n',
    "启动-Windows.bat": (
        "@echo off\n"
        "setlocal\n"
        'cd /d "%~dp0"\n'
        'set "ROOT=%CD%"\n'
        'if not exist "%ROOT%\\xlly-harness\\xlly_harness" exit /b 1\n'
        'if not exist "%ROOT%\\xlly-harness\\xlly.bat" exit /b 1\n'
        'cd /d "%ROOT%\\xlly-harness"\n'
        "call xlly.bat %*\n"
    ),
    "启动-Linux.sh": (
        "#!/usr/bin/env bash\n"
        'cd "$(dirname "$0")" || exit 1\n'
        'if [ -f "./launchers/start-linux.sh" ]; then\n'
        '  exec bash ./launchers/start-linux.sh "$@"\n'
        "fi\n"
        'exec bash ./xlly-harness/xlly.sh "$@"\n'
    ),
    "启动-macOS.command": (
        "#!/bin/bash\n"
        'cd "$(dirname "$0")" || exit 1\n'
        'exec bash "./启动-Linux.sh" "$@"\n'
    ),
    "启动-Termux.sh": (
        "#!/usr/bin/env bash\n"
        'cd "$(dirname "$0")" || exit 1\n'
        'if [ ! -f "xlly-harness/xlly.sh" ]; then\n'
        "  exit 1\n"
        "fi\n"
        'cd "$(dirname "$0")/xlly-harness" || exit 1\n'
        'exec bash xlly.sh "$@"\n'
    ),
    "launchers/start-linux.sh": (
        "#!/usr/bin/env bash\n"
        'ROOT="$(cd "$(dirname "$0")/.." 2>/dev/null && pwd -P)"\n'
        'HARNESS="$ROOT/xlly-harness"\n'
        'ENTRY="$HARNESS/xlly.sh"\n'
        'if [ ! -f "$ENTRY" ]; then exit 1; fi\n'
        '( cd "$HARNESS" && bash ./xlly.sh "$@" )\n'
    ),
    "xlly-harness/xlly.sh": (
        "#!/usr/bin/env bash\n"
        'cd "$(dirname "$0")" || exit 1\n'
        'exec python -m xlly_harness.cli.repl "$@"\n'
    ),
    "xlly-harness/xlly.bat": (
        "@echo off\n"
        'cd /d "%~dp0"\n'
        '"%PYEXE%" -m xlly_harness.cli.repl %*\n'
    ),
    "xlly-harness/xlly_harness/__init__.py": '__version__ = "0.45.2"\n',
    "xlly-harness/xlly_harness/cli/__init__.py": "",
    "xlly-harness/xlly_harness/cli/repl.py": '"""fixture repl"""\n',
}


def _write_fixture(root: Path) -> None:
    for rel, text in FIXTURE_FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class CheckLaunchersTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="xlly-launcher-check-")
        self.root = Path(self._tmp.name)
        _write_fixture(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    # ------------------------------------------------------------ 正例
    def test_fixture_all_consistent_is_green(self):
        data = check._analyze(self.root)
        self.assertEqual(data["problems"], [], data["problems"])
        self.assertTrue(data["ok"])
        self.assertEqual(check.main(["--root", str(self.root)]), 0)
        for item in data["launchers"]:
            self.assertTrue(item["exists"], item["file"])
            self.assertIn(check.MAIN_ENTRY, item["entry_modules"], item["file"])
            self.assertTrue(item["in_current_tree"], item["file"])

    def test_json_output_is_machine_readable(self):
        out = self.root / "out" / "launchers.json"
        rc = check.main(["--root", str(self.root), "--json-out", str(out)])
        self.assertEqual(rc, 0)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertTrue(data["ok"])
        self.assertEqual(data["expected_version"], "0.45.2")
        self.assertEqual(len(data["launchers"]), 4)
        self.assertIn("problems", data)

    # ------------------------------------------------------------ 反例 1
    def test_counterexample_one_version_digit(self):
        quality = self.root / "docs" / "status" / "QUALITY.json"
        quality.write_text('{\n  "version": "0.45.3"\n}\n', encoding="utf-8")
        data = check._analyze(self.root)
        self.assertFalse(data["ok"])
        drift = [p for p in data["problems"] if p["code"] == "VERSION_DRIFT"]
        self.assertEqual(len(drift), 1, data["problems"])
        self.assertTrue(drift[0]["file"].endswith("QUALITY.json"))
        self.assertEqual(drift[0]["line"], 2)
        self.assertEqual(check.main(["--root", str(self.root)]), 1)

    # ------------------------------------------------------------ 反例 2
    def test_counterexample_missing_script(self):
        launcher = self.root / "启动-Linux.sh"
        launcher.write_text(
            launcher.read_text(encoding="utf-8").replace(
                "./launchers/start-linux.sh", "./launchers/start-missing.sh"),
            encoding="utf-8")
        data = check._analyze(self.root)
        self.assertFalse(data["ok"])
        missing = [p for p in data["problems"] if p["code"] == "MISSING_REF"]
        self.assertEqual(len(missing), 1, data["problems"])
        self.assertEqual(missing[0]["file"], "启动-Linux.sh")
        self.assertEqual(missing[0]["line"], 4)

    # ------------------------------------------------------------ 反例 3
    def test_counterexample_entry_mismatch(self):
        alt = self.root / "xlly-harness" / "xlly_alt.sh"
        alt.write_text(
            "#!/usr/bin/env bash\n"
            'exec python -m xlly_harness.other "$@"\n',
            encoding="utf-8")
        (self.root / "xlly-harness" / "xlly_harness" / "other.py").write_text(
            '"""fixture alt"""\n', encoding="utf-8")
        termux = self.root / "启动-Termux.sh"
        termux.write_text(
            termux.read_text(encoding="utf-8").replace(
                'exec bash xlly.sh "$@"', 'exec bash xlly_alt.sh "$@"'),
            encoding="utf-8")
        data = check._analyze(self.root)
        self.assertFalse(data["ok"])
        mismatch = [p for p in data["problems"] if p["code"] == "ENTRY_MISMATCH"]
        self.assertEqual(len(mismatch), 1, data["problems"])
        # 行号必须指向实际被调用的替代入口，而不是只报根启动器
        self.assertEqual(mismatch[0]["file"], "xlly-harness/xlly_alt.sh")
        self.assertEqual(mismatch[0]["line"], 2)

    # ------------------------------------------------------------ 反例 4
    def test_counterexample_second_version_source(self):
        (self.root / "pyproject.toml").write_text(
            "[build-system]\nrequires = []\n\n[project]\n"
            "name = \"xlly-portable\"\nversion = \"0.45.2\"\n",
            encoding="utf-8")
        data = check._analyze(self.root)
        self.assertFalse(data["ok"])
        second = [p for p in data["problems"]
                  if p["code"] == "SECOND_VERSION_SOURCE"]
        self.assertEqual(len(second), 1, data["problems"])
        self.assertEqual(second[0]["file"], "pyproject.toml")
        self.assertEqual(second[0]["line"], 6)

    # ------------------------------------------------------------ 可选解释器候选
    def test_inline_if_exist_call_is_not_critical(self):
        line = ('if not defined PYEXE if exist "%~dp0runtime\\winpython\\python.exe" '
                'call :try_py "%~dp0runtime\\winpython\\python.exe"')
        resolved = self.root / "xlly-harness" / "runtime" / "winpython" / "python.exe"
        self.assertFalse(
            check._is_critical(line, resolved, False),
            "if exist 保护的是可选候选；缺失时还有下一级运行时/PATH 兜底，不应判红")

    def test_plain_call_remains_critical(self):
        line = 'call "%~dp0missing\\required.bat"'
        resolved = self.root / "xlly-harness" / "missing" / "required.bat"
        self.assertTrue(check._is_critical(line, resolved, False))

    def test_if_not_exist_guard_remains_critical(self):
        # _is_anchor 只把启动器/包目录视为关键链引用；用真实的包目录锚点。
        line = 'if not exist "%~dp0xlly_harness" exit /b 1'
        resolved = self.root / "xlly-harness" / "xlly_harness"
        self.assertTrue(check._is_critical(line, resolved, False))

    # ------------------------------------------------------------ 真实仓库
    def test_real_repo_version_positions_agree(self):
        if (not (REPO_ROOT / "launchers").is_dir()
                or not (REPO_ROOT / "启动-Windows.bat").is_file()):
            print("[skip-env] 缺少父级便携根布局（独立仓库 checkout）")
            self.skipTest("缺少父级便携根布局（独立仓库 checkout）")
        data = check._analyze(REPO_ROOT)
        values = {p["value"] for p in data["version_positions"]}
        self.assertNotIn(None, values)
        self.assertEqual(len(values), 1, data["version_positions"])
        for item in data["launchers"]:
            self.assertTrue(item["exists"], item["file"])
            self.assertIn(check.MAIN_ENTRY, item["entry_modules"], item["file"])
            self.assertTrue(item["in_current_tree"], item["file"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
