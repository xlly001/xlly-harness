# launcher-realroot 单跑原始输出

> 原日志：`launcher-realroot.log`；SHA256：`78C65F65DC26D0B9CE80B235F7AFDDE420C65B6E68FFAD8A6F50545859278AF7`。未设置 XLLY_DATA，使用便携根现有配置。

```text
test_counterexample_entry_mismatch (__main__.CheckLaunchersTest.test_counterexample_entry_mismatch) ... ok
test_counterexample_missing_script (__main__.CheckLaunchersTest.test_counterexample_missing_script) ... ok
test_counterexample_one_version_digit (__main__.CheckLaunchersTest.test_counterexample_one_version_digit) ... ok
test_counterexample_second_version_source (__main__.CheckLaunchersTest.test_counterexample_second_version_source) ... ok
test_fixture_all_consistent_is_green (__main__.CheckLaunchersTest.test_fixture_all_consistent_is_green) ... ok
test_json_output_is_machine_readable (__main__.CheckLaunchersTest.test_json_output_is_machine_readable) ... ok
test_real_repo_version_positions_agree (__main__.CheckLaunchersTest.test_real_repo_version_positions_agree) ... FAIL

=== XLLY 四端启动器一致性校验 ===
根：C:\Users\<user>\AppData\Local\Temp\xlly-launcher-check-k0qi8agi
版本唯一源：0.45.2

平台      根启动器                路径风格        入口模块
------------------------------------------------------------------------------
windows   启动-Windows.bat         relative,var-rooted xlly_harness.cli.repl
linux     启动-Linux.sh            relative,var-rooted xlly_harness.cli.repl
macos     启动-macOS.command       relative,var-rooted xlly_harness.cli.repl
termux    启动-Termux.sh           relative        xlly_harness.cli.repl

版本位：
  [ok] xlly-harness/pyproject.toml:3                  0.45.2
  [ok] xlly-harness/xlly_harness/__init__.py:1        0.45.2
  [ok] README.md:3                                    0.45.2
  [ok] README.md:1                                    0.45.2
  [!!] docs/status/QUALITY.json:2                     0.45.3

漂移 1 处：
======================================================================
FAIL: test_real_repo_version_positions_agree (__main__.CheckLaunchersTest.test_real_repo_version_positions_agree)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "C:\xlly\xlly-portable\xlly-harness\tests\check_launchers_test.py", line 199, in test_real_repo_version_positions_agree
    self.assertEqual(len(values), 1, data["version_positions"])
AssertionError: 2 != 1 : [{'file': 'xlly-harness/pyproject.toml', 'line': 7, 'value': '0.46.0', 'label': 'packaging/pyproject'}, {'file': 'xlly-harness/xlly_harness/__init__.py', 'line': 1, 'value': '0.46.0', 'label': 'package/__version__'}, {'file': 'README.md', 'line': 5, 'value': '0.45.2', 'label': 'README/当前版本'}, {'file': 'README.md', 'line': 1, 'value': '0.45.2', 'label': 'README/标题'}, {'file': 'docs/status/QUALITY.json', 'line': 2, 'value': '0.45.2', 'label': 'QUALITY.json/version'}]

----------------------------------------------------------------------
  [!!] docs/status/QUALITY.json:2 QUALITY.json/version = 0.45.3 ≠ 唯一源 0.45.2
Ran 7 tests in 0.841s
[!!] 结论：不一致（红）

=== XLLY 四端启动器一致性校验 ===
FAILED (failures=1)
根：C:\Users\<user>\AppData\Local\Temp\xlly-launcher-check-pklsp2fr
版本唯一源：0.45.2

平台      根启动器                路径风格        入口模块
------------------------------------------------------------------------------
windows   启动-Windows.bat         relative,var-rooted xlly_harness.cli.repl
linux     启动-Linux.sh            relative,var-rooted xlly_harness.cli.repl
macos     启动-macOS.command       relative,var-rooted xlly_harness.cli.repl
termux    启动-Termux.sh           relative        xlly_harness.cli.repl

版本位：
  [ok] xlly-harness/pyproject.toml:3                  0.45.2
  [ok] xlly-harness/xlly_harness/__init__.py:1        0.45.2
  [ok] README.md:3                                    0.45.2
  [ok] README.md:1                                    0.45.2
  [ok] docs/status/QUALITY.json:2                     0.45.2

[ok] 结论：四端启动器与版本位全部一致（绿）
=== XLLY 四端启动器一致性校验 ===
根：C:\Users\<user>\AppData\Local\Temp\xlly-launcher-check-t8_qvcz1
版本唯一源：0.45.2

平台      根启动器                路径风格        入口模块
------------------------------------------------------------------------------
windows   启动-Windows.bat         relative,var-rooted xlly_harness.cli.repl
linux     启动-Linux.sh            relative,var-rooted xlly_harness.cli.repl
macos     启动-macOS.command       relative,var-rooted xlly_harness.cli.repl
termux    启动-Termux.sh           relative        xlly_harness.cli.repl

版本位：
  [ok] xlly-harness/pyproject.toml:3                  0.45.2
  [ok] xlly-harness/xlly_harness/__init__.py:1        0.45.2
  [ok] README.md:3                                    0.45.2
  [ok] README.md:1                                    0.45.2
  [ok] docs/status/QUALITY.json:2                     0.45.2

[ok] 结论：四端启动器与版本位全部一致（绿）

[*] JSON：C:\Users\<user>\AppData\Local\Temp\xlly-launcher-check-t8_qvcz1\out\launchers.json

```