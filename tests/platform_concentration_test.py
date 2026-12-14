# -*- coding: utf-8 -*-
"""平台特判集中度的棘轮守卫（全包扫描 + 符号锚点基线）。

[2026-11-07 盲区修复] 旧版只识别 `os.name` 比较与 `platform.system()` 调用，
`sys.platform` 完全没被识别；扫描范围也只覆盖 agent/modes/goal_mode/arch/batch
与 tools/、agents/，safety/、boot/、capabilities/host/、server/、errors.py、
shell_argv.py、mcp/ 等目录根本进不了闸。

本版做三件事：
  1. 检测面覆盖 `os.name`、`sys.platform`（比较 / startswith / endswith / in /
     三元表达式）与 `platform.system()`（含模块别名、from-import 别名、链式调用）；
  2. 扫描范围扩到 `xlly_harness` 全包，存量违规**逐条**登记在 `_BASELINE_ITEMS`，
     基线之外新增即红；不做整目录通配豁免，保留逐条可审的特性；
  3. 基线是只减不增的棘轮：代码里删掉某条违规后基线项必须同步删除，否则报
     「基线滞留」；条目总数也不得超过 `BASELINE_CAP`（防止用新增基线项洗白新违规）。

[2026-11-09 锚点化] 基线原先存「文件 + 绝对行号」，判定按行号做集合差。
那样任何上游插删行都会把**同一份代码**判成「基线外新增 + 基线滞留」双红
（`server/app.py:2144` vs `2146`、`cli/ui_spec.py:425` vs `428` 都是这种误伤）。
现改为**符号锚点**：每条基线记 `(路径, 作用域链, 探针种类, 归一化代码片段)`，
判定时先按锚点解析出当前行号，再比对种类与片段：
  * 语义不变、行号整体漂移  -> 锚点仍能解析，绿；
  * 代码被删 / 被改写 / 挪到别的函数 / 换一种探针写法 -> 锚点解析不到，红。

检测用 AST：注释和 docstring 里提到 `os.name == "nt"` 不算违规
（`tools/resume_tools.py`、`agent/local_launcher.py` 的说明文字就是例子）。

用法：`python tests/platform_concentration_test.py`（退出码 0 = 全过）。
"""
import ast
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import _testpath  # noqa: E402
PKG = ROOT / "xlly_harness"

#: 核心业务层：必须零平台特判，不允许进基线。
CORE_DIRS = ("agent", "modes", "goal_mode", "arch", "batch")

#: 存量违规基线锚点（逐条冻结，只减不增）。
#: 每项 `(相对 xlly_harness 的路径, 作用域锚点, 探针种类, 期望代码片段)`：
#:   * 作用域锚点 = 命中所在的函数/类限定名（`Outer.Inner`），模块级写 `<module>`；
#:   * 探针种类 = `os.name` / `sys.platform` / `platform.system`，同一行多种用 `+` 连接；
#:   * 期望代码片段 = 命中行源码做空白归一（`" ".join(line.split())`）后的文本。
#: 判定时按前两项重新解析当前行号，再比对后两项；行号不参与比对。
#: 已知代价：若对同一行做纯格式重排（改引号、折行），片段会变，需要同步刷新锚点；
#: 这是有意为之——锚点只容忍「位置漂移」，不容忍「代码内容变了还想过闸」。
_BASELINE_ITEMS = [
    ('agents/engine_lock.py', '_proc_marker', 'os.name', 'if os.name == "nt":'),
    ('agents/engine_lock.py', '_alive', 'os.name', 'if os.name == "nt":'),
    ('boot/bootstrap.py', '_platform_tag', 'os.name', 'if os.name == "nt":'),
    ('boot/bootstrap.py', '_platform_tag', 'sys.platform', 'if sys.platform == "darwin":'),
    ('boot/bootstrap.py', 'bundled_python', 'os.name', 'if os.name == "nt" or _runs(p):'),
    ('boot/health.py', '_check_acl_capable', 'sys.platform', 'if sys.platform != "win32":'),
    ('boot/journal.py', '_pid_alive', 'os.name', 'if os.name == "nt":'),
    ('capabilities/host/apps.py', 'osid', 'os.name+sys.platform', 'if os.name == "nt" or sys.platform.startswith("win"):'),
    ('capabilities/host/apps.py', 'osid', 'sys.platform', 'if sys.platform == "darwin":'),
    ('capabilities/host/apps.py', 'osid', 'sys.platform', 'if sys.platform.startswith("linux"):'),
    ('capabilities/host/probe.py', 'osid', 'os.name+sys.platform', 'if os.name == "nt" or sys.platform.startswith("win"):'),
    ('capabilities/host/probe.py', 'osid', 'sys.platform', 'if sys.platform == "darwin":'),
    ('capabilities/host/probe.py', 'osid', 'sys.platform', 'if sys.platform.startswith("linux"):'),
    ('cli/_win_compat.py', '_enable_vt', 'os.name', 'if os.name != "nt":'),
    ('cli/_win_compat.py', '<module>', 'os.name', 'if os.name == "nt" and not VT_OK and os.environ.get("XLLY_DEBUG"):'),
    ('cli/anim.py', 'unicode_ok', 'os.name', 'if os.name == "nt":'),
    ('cli/anim.py', 'fps', 'os.name', 'if os.name == "nt":'),
    ('cli/cmd_ops.py', 'cmd_sync', 'os.name', 'if os.name == "nt":'),
    ('cli/fcli.py', '_start_hint', 'sys.platform', 'if _s.platform == "win32":'),
    # [R136.96] cli/footer.py 的终端视图层下沉到 cli/footer_view.py：
    # Footer / _win_console_* 四条锚点只做路径平移，条目数与探针片段不变
    # （RawInput.open/close/_read_avail 仍在 cli/footer.py）。
    ('cli/footer_view.py', '_win_console_mode', 'os.name', 'if os.name != "nt":'),
    ('cli/footer_view.py', '_win_console_size', 'os.name', 'if os.name != "nt":'),
    ('cli/footer.py', 'RawInput.open', 'os.name', 'if os.name == "nt":'),
    ('cli/footer.py', 'RawInput.close', 'os.name', 'if os.name == "nt":'),
    ('cli/footer.py', 'RawInput._read_avail', 'os.name', 'if os.name == "nt":'),
    ('cli/footer_view.py', 'Footer._is_tty', 'os.name', 'if os.name == "nt" and self._stream is sys.stdout:'),
    ('cli/footer_view.py', 'Footer._size', 'os.name', 'if out is None and os.name == "nt":'),
    ('cli/inputbox.py', 'win_pump_typing', 'os.name', 'if os.name != "nt":'),
    ('cli/inputbox.py', 'win_pump_start', 'os.name', 'if os.name != "nt":'),
    ('cli/inputbox.py', 'win_pump_stop', 'os.name', 'if os.name != "nt":'),
    ('cli/inputbox.py', '_drain_win_pending', 'os.name', 'if os.name != "nt":'),
    ('cli/inputbox.py', '_read_user_input_nonblock', 'os.name', 'if os.name == "nt":'),
    ('cli/inputbox.py', '_drain_win_paste', 'os.name', 'if os.name != "nt":'),
    ('cli/inputbox.py', '_drain_kernel_paste', 'os.name', 'if os.name == "nt" or not sys.stdin.isatty():'),
    ('cli/inputbox.py', '_drain_win_console_paste', 'os.name', 'if os.name != "nt" or not sys.stdin.isatty():'),
    ('cli/media_picker.py', 'available', 'os.name', 'if os.name == "nt":'),
    ('cli/media_picker.py', 'pick_native', 'os.name', 'if os.name == "nt":'),
    ('cli/media_picker.py', 'pick_image', 'os.name', 'if os.name == "nt":'),
    ('cli/media_picker.py', 'pick_file', 'os.name', 'if os.name == "nt":'),
    ('cli/session.py', 'spawn_backend', 'sys.platform', 'creationflags=(0x08000000 if sys.platform == "win32" else 0))'),
    ('cli/session_loop.py', '_read_stdin_nonblock', 'os.name', 'if os.name == "nt":'),
    ('cli/session_loop.py', '_loop_paste', 'os.name', 'if _merged is None and os.name == "nt":'),
    ('cli/tui/terminal/host.py', '<module>', 'os.name', 'WIN = os.name == "nt"'),
    ('cli/tui/terminal/input.py', 'line_reader', 'os.name', 'if os.name == "nt" and not _pt_explicit:'),
    ('cli/tui/terminal/services/clipboard.py', '<module>', 'os.name', 'WIN = os.name == "nt"'),
    ('cli/tui/terminal/services/opener.py', 'PlatformOpener.default_editor', 'os.name', 'or ("notepad" if os.name == "nt" else "vi"))'),
    ('cli/tui/terminal/services/picker.py', 'SystemFolderPicker.pick_folder', 'os.name', 'if os.name == "nt":'),
    ('cli/tui/terminal/services/picker.py', 'SystemFolderPicker.pick_folder', 'sys.platform', 'if sys.platform == "darwin":'),
    ('cli/tui/terminal/term.py', '<module>', 'os.name', 'WIN = os.name == "nt"'),
    ('cli/tui_console.py', 'ConsoleMixin._run_editor', 'os.name', 'cmd = ("notepad" if os.name == "nt" else "vi")'),
    ('cli/tui_events.py', '<module>', 'os.name', 'WIN = os.name == "nt"'),
    ('cli/tui_loop.py', '<module>', 'os.name', 'WIN = os.name == "nt"'),
    ('cli/ui_spec.py', '_windows_truecolor', 'os.name', 'return os.name == "nt"'),
    ('cli/wui/entry.py', 'run_real', 'os.name', 'if os.name == "nt" and sys.stdin.isatty():'),
    ('cli/wui/screen.py', '_detect_decstbm', 'os.name', 'if os.name == "nt":'),
    ('cli/wui/screen.py', '_win_console_mode', 'os.name', 'if os.name != "nt":'),
    ('cli/wui/screen.py', 'detect_unicode_wide', 'os.name', 'if os.name == "nt":'),
    ('cli/wui/screen.py', '_dsr_probe', 'os.name', 'if os.name == "nt":'),
    ('cli/wui/screen.py', '_dsr_probe', 'os.name', 'if os.name == "nt":'),
    ('config_presets.py', '_platform_key', 'sys.platform', 'if _sys.platform.startswith("win"):'),
    ('config_presets.py', '_platform_key', 'sys.platform', 'if _sys.platform == "darwin":'),
    ('errors.py', '_hint_for', 'os.name', 'win = (os.name == "nt")'),
    ('mcp/doctor.py', '_command_ok', 'os.name', 'if os.name != "nt" and not os.access(cmd, os.X_OK):'),
    ('platforms/__init__.py', 'detect_platform_key', 'os.name+sys.platform', 'if sys.platform == "win32" or os.name == "nt":'),
    ('platforms/__init__.py', 'detect_platform_key', 'sys.platform', 'if sys.platform == "darwin":'),
    ('platforms/__init__.py', 'detect_platform_key', 'os.name', 'if os.name == "posix":'),
    ('safety/self_guard.py', '<module>', 'os.name', 'if os.name == "nt":'),
    ('safety/self_guard.py', '_cmdline', 'os.name', 'if os.name == "nt":'),
    ('selfcheck_report.py', 'collect_raw', 'platform.system', 'data["meta"]["env"] = platform.system() or ""'),
    ('server/app.py', '_pid_alive', 'os.name', 'if os.name == "nt":'),
    ('shell_argv.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('shell_argv.py', '<module>', 'sys.platform', 'else sys.platform'),
    ('storage/jobs.py', '_pid_alive', 'os.name', 'if os.name == "nt":'),
    ('storage/subagent_registry.py', '_pid_alive', 'os.name', 'if os.name == "nt":'),
    ('tools/browser_cdp.py', '_find_browser', 'sys.platform', 'if sys.platform.startswith("win"):'),
    ('tools/browser_cdp.py', '_find_browser', 'sys.platform', 'if sys.platform == "darwin":'),
    ('tools/dialogs.py', '_win_only', 'sys.platform', 'return sys.platform.startswith("win")'),
    ('tools/dialogs.py', '_ask_linux', 'sys.platform', 'if not sys.platform.startswith("linux"):'),
    ('tools/dialogs.py', '_ask_macos', 'sys.platform', 'if sys.platform != "darwin":'),
    ('tools/dialogs.py', 'ask_dialog', 'sys.platform', 'plat = "win" if sys.platform.startswith("win") else ('),
    ('tools/dialogs.py', 'ask_dialog', 'sys.platform', '"macos" if sys.platform == "darwin" else "linux")'),
    ('tools/infosec.py', 'sec_conn_audit', 'sys.platform', 'if sys.platform.startswith("win"):'),
    ('tools/infosec.py', 'sec_perm_audit', 'os.name', 'if os.name == "nt":'),
    ('tools/linux/desktop.py', '_is_linux', 'sys.platform', 'return sys.platform.startswith("linux")'),
    ('tools/linux/netdiag.py', '_is_linux', 'sys.platform', 'return sys.platform.startswith("linux")'),
    ('tools/media_picker.py', '_pick_file_tool', 'os.name', 'if _os.name == "nt":'),
    ('tools/netops.py', '_ping', 'sys.platform', 'elif sys.platform == "darwin":'),
    ('tools/pc_link.py', '_ifconfig_ips', 'os.name', 'if os.name == "nt":'),
    ('tools/platform_tools.py', 'current_platform', 'sys.platform', 'if sys.platform.startswith("win"):'),
    ('tools/platform_tools.py', 'current_platform', 'sys.platform', 'if sys.platform == "darwin":'),
    ('tools/platform_tools.py', 'current_platform', 'sys.platform', 'if "android" in sys.platform.lower():'),
    ('tools/record.py', '_win_only_guard', 'sys.platform', 'if not sys.platform.startswith("win"):'),
    ('tools/shell.py', '_popen_cwd', 'os.name', 'if os.name != "nt" or not _is_unc(c):'),
    ('tools/shell.py', '<module>', 'os.name', '_IS_WIN = (os.name == "nt")'),
    ('tools/shell.py', '_posix_shell', 'os.name', 'if os.name != "nt":'),
    ('tools/shell.py', '_not_executed_signature', 'os.name', 'if os.name == "nt":'),
    ('tools/sysops.py', '_mem_info', 'sys.platform', 'if sys.platform == "darwin":'),
    ('tools/sysops.py', '_sys_info', 'platform.system', 'platform.system(), platform.release(), platform.machine()))'),
    ('tools/sysops.py', '_sys_procs', 'sys.platform', 'if sys.platform == "darwin":'),
    ('tools/sysops.py', '_sys_ports', 'sys.platform', 'if sys.platform == "darwin":'),
    ('tools/sysops.py', '_sys_service', 'sys.platform', 'if sys.platform == "darwin":'),
    ('tools/uia.py', '_win_guard', 'sys.platform', 'if not sys.platform.startswith("win"):'),
    ('tools/uia.py', '_current_platform', 'sys.platform', 'if sys.platform.startswith("win"):'),
    ('tools/vision_agent.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/vision_agent.py', '_click_at', 'sys.platform', 'if sys.platform == "darwin":'),
    ('tools/win_adapt.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_admin.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_app.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_common.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_dev.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_file.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_hardware.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_media.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_net.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_ocr.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_power.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_proc.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_sys.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_ui.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('tools/win_usb.py', '<module>', 'os.name', 'IS_WIN = os.name == "nt"'),
    ('utils/os_compat.py', 'is_windows', 'os.name', 'return os.name == "nt"'),
    ('utils/os_compat.py', 'system_name', 'platform.system', 'return platform.system() or ""'),
]

#: 基线条目数上限（棘轮，必须与 `_BASELINE_ITEMS` 条目数保持一致）。
#: 修掉一条违规、同步删掉基线项之后，必须把这里的数字一起下调；
#: 新增基线项而不下调上限会直接判红，避免用扩基线的方式洗白新违规。
BASELINE_CAP = 121

#: 允许出现在基线里的探针种类（`+` 连接的组合逐段校验）。
_PROBE_KINDS = ("os.name", "sys.platform", "platform.system")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def check_list(name, cond, items, fmt=str, sample=10):
    """清单型判定：总数永远进日志；判红全量输出（原来 `[:10]` 会把第 11 条藏掉）。"""
    if not _testpath.emit_list(name, cond, items, fmt, sample):
        FAILS.append(name)


def _collect_aliases(tree):
    """收集 `import` / `from ... import` 的别名映射。

    返回 `(mods, funcs)`：`mods` 把本地名映射到模块名（os/sys/platform），
    `funcs` 把本地名映射到被导入的符号（如 `sys.platform`）。
    """
    mods = {
        "os": "os", "_os": "os",
        "sys": "sys", "_sys": "sys",
        "platform": "platform", "_platform": "platform",
    }
    funcs = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in ("os", "sys", "platform"):
                    mods[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and not node.level:
            for alias in node.names:
                local = alias.asname or alias.name
                if node.module == "platform" and alias.name == "system":
                    funcs[local] = "platform.system"
                elif node.module == "sys" and alias.name == "platform":
                    funcs[local] = "sys.platform"
                elif node.module == "os" and alias.name == "name":
                    funcs[local] = "os.name"
    return mods, funcs


def _unwrap(node, mods, funcs):
    """剥掉 `.lower()/.upper()/.casefold()/.strip()/.replace()` 与 `str(...)`。"""
    while True:
        if isinstance(node, ast.Call):
            fn = node.func
            if (isinstance(fn, ast.Attribute)
                    and fn.attr in ("lower", "upper", "casefold", "strip",
                                    "replace")
                    and isinstance(fn.value, (ast.Attribute, ast.Name, ast.Call))):
                node = fn.value
                continue
            if (isinstance(fn, ast.Name) and fn.id == "str"
                    and len(node.args) == 1 and not node.keywords):
                node = node.args[0]
                continue
        return node


def _probe_kind(node, mods, funcs):
    """判断表达式是不是平台探针，返回 `os.name` / `sys.platform` /
    `platform.system` 之一，否则返回 None。"""
    node = _unwrap(node, mods, funcs)
    if isinstance(node, ast.Name):
        return funcs.get(node.id)
    if isinstance(node, ast.Attribute):
        base = node.value
        if node.attr == "name":
            if isinstance(base, ast.Name) and mods.get(base.id) == "os":
                return "os.name"
            if isinstance(base, ast.Attribute) and base.attr == "os":
                return "os.name"
        if node.attr == "platform":
            if isinstance(base, ast.Name) and mods.get(base.id) == "sys":
                return "sys.platform"
            if isinstance(base, ast.Attribute) and base.attr == "sys":
                return "sys.platform"
        if node.attr == "system":
            if isinstance(base, ast.Name) and mods.get(base.id) == "platform":
                return "platform.system"
            if isinstance(base, ast.Attribute) and base.attr == "platform":
                return "platform.system"
        return None
    if isinstance(node, ast.Call):
        fn = node.func
        if isinstance(fn, ast.Name) and funcs.get(fn.id) == "platform.system":
            return "platform.system"
        if isinstance(fn, ast.Attribute) and fn.attr == "system":
            base = fn.value
            if isinstance(base, ast.Name) and mods.get(base.id) == "platform":
                return "platform.system"
            if isinstance(base, ast.Attribute) and base.attr == "platform":
                return "platform.system"
    return None


def _hits(tree):
    """AST 级平台特判命中：`{行号: {探针类型, ...}}`。"""
    mods, funcs = _collect_aliases(tree)
    out = {}

    def add(node, kind):
        out.setdefault(getattr(node, "lineno", 0), set()).add(kind)

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            operands = [node.left] + list(node.comparators)
            for operand in operands:
                kind = _probe_kind(operand, mods, funcs)
                if kind:
                    add(node, kind)
        elif isinstance(node, ast.Call):
            kind = _probe_kind(node, mods, funcs)
            if kind == "platform.system":
                add(node, kind)
            fn = node.func
            if (isinstance(fn, ast.Attribute)
                    and fn.attr in ("startswith", "endswith")):
                kind = _probe_kind(fn.value, mods, funcs)
                if kind:
                    add(node, kind)
        elif isinstance(node, ast.IfExp):
            for branch in (node.body, node.orelse):
                kind = _probe_kind(branch, mods, funcs)
                if kind:
                    add(branch, kind)
    return out


def _scope_ranges(tree):
    """符号表：`[(起始行, 结束行, 限定名), ...]`。

    限定名用 `Outer.Inner` 形式（类/函数嵌套逐层点连接），用于把命中行
    解析回「命中在哪个函数里」，这是锚点能替代绝对行号的关键。
    """
    out = []

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                qual = child.name if not prefix else prefix + "." + child.name
                out.append((child.lineno,
                            getattr(child, "end_lineno", child.lineno),
                            qual))
                walk(child, qual)
            else:
                walk(child, prefix)

    walk(tree, "")
    return out


def _scope_at(ranges, line):
    """命中行所属的最内层符号限定名；模块级返回 `<module>`。"""
    best = None
    for start, end, qual in ranges:
        if start <= line <= end and (best is None or start >= best[0]):
            best = (start, qual)
    return best[1] if best else "<module>"


def _norm_snippet(text):
    """代码片段归一：只折叠空白，不动标点与引号。"""
    return " ".join(text.split())


def _anchors(path, rel):
    """把一个文件的命中解析成锚点行。

    返回 `[{"rel", "line", "scope", "kind", "snippet"}, ...]`，其中
    `(rel, scope, kind, snippet)` 就是与基线比对的身份四元组。
    """
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return [{"rel": rel, "line": 0, "scope": "<unreadable>",
                 "kind": "<unreadable>", "snippet": ""}]
    lines = text.splitlines()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [{"rel": rel, "line": 0, "scope": "<syntax-error>",
                 "kind": "<syntax-error>", "snippet": ""}]
    ranges = _scope_ranges(tree)
    rows = []
    for line, kinds in sorted(_hits(tree).items()):
        snippet = _norm_snippet(lines[line - 1]) if 0 < line <= len(lines) else ""
        rows.append({
            "rel": rel,
            "line": line,
            "scope": _scope_at(ranges, line),
            "kind": "+".join(sorted(kinds)),
            "snippet": snippet,
        })
    return rows


def _anchor_key(row):
    return (row["rel"], row["scope"], row["kind"], row["snippet"])


def _scan_all():
    """扫描全包，返回 `(文件数, 锚点行列表)`。"""
    files = 0
    rows = []
    for path in sorted(PKG.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        files += 1
        rows.extend(_anchors(path, path.relative_to(PKG).as_posix()))
    return files, rows


def _describe(anchor, line=None):
    path, scope, kind, _snippet = anchor
    head = "%s::%s [%s]" % (path, scope, kind)
    return head if line is None else "%s 当前行 %s" % (head, line)


def main():
    files, rows = _scan_all()
    current = Counter(_anchor_key(r) for r in rows)
    baseline = Counter(_BASELINE_ITEMS)
    line_of = {}
    for r in rows:
        line_of.setdefault(_anchor_key(r), r["line"])

    new = sorted((current - baseline).elements())
    stranded = sorted((baseline - current).elements())
    matched = sum((current & baseline).values())
    core_bad = sorted("%s:%s" % (r["rel"], r["line"]) for r in rows
                      if r["rel"].split("/", 1)[0] in CORE_DIRS)
    core_in_baseline = sorted(
        "%s::%s" % (p, s) for p, s, _k, _s in baseline
        if p.split("/", 1)[0] in CORE_DIRS)

    print("[P0] 全包扫描与符号锚点基线（基线冻结，只减不增）")
    print("  扫描 .py 文件数：%d" % files)
    print("  当前命中：%d" % len(rows))
    print("  基线条目：%d（上限 %d）" % (len(_BASELINE_ITEMS), BASELINE_CAP))
    print("  锚点解析命中：%d（路径+作用域+种类+片段四元组匹配）" % matched)
    print("  基线外新增：%d" % len(new))
    print("  基线滞留：%d" % len(stranded))

    malformed = []
    for path, scope, kind, snippet in _BASELINE_ITEMS:
        parts = kind.split("+")
        if (not path or not scope or not snippet
                or any(p not in _PROBE_KINDS for p in parts)):
            malformed.append("%s::%s [%s]" % (path, scope, kind))
    check_list("基线锚点字段完整（路径/作用域/片段非空，探针种类可识别）",
               not malformed, malformed)
    check("基线条目数与上限一致（%d == %d，只减不增）"
          % (len(_BASELINE_ITEMS), BASELINE_CAP),
          len(_BASELINE_ITEMS) == BASELINE_CAP,
          "删除基线项后请同步下调 BASELINE_CAP")
    check_list("无基线外新增平台特判", not new, new,
               fmt=lambda a: _describe(a, line_of.get(a)), sample=20)
    check_list("无基线滞留（删除/改写违规后必须同步更新锚点）", not stranded,
               stranded, fmt=_describe, sample=20)

    print("\n[P1] 核心业务层不得出现平台特判（不允许进基线）")
    check_list("核心层 0 命中", not core_bad, core_bad)
    check_list("核心层不得被登记进基线", not core_in_baseline, core_in_baseline)
    for d in CORE_DIRS:
        detail = [h for h in core_bad if h.startswith(d + "/")]
        check("%s/ 无平台特判" % d, not detail, detail)

    print("\n[P2] 基线明细（符号锚点 + 当前解析行号，逐条可审）")
    seen = Counter()
    for anchor in _BASELINE_ITEMS:
        rel, scope, kind, snippet = anchor
        idx = seen[anchor]
        seen[anchor] += 1
        lines = [r["line"] for r in rows if _anchor_key(r) == anchor]
        line = lines[idx] if idx < len(lines) else "-"
        print("  - %s::%s  %s  L%s  | %s" % (rel, scope, kind, line, snippet))

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("平台特判集中度守卫通过（全包 %d 文件 / 命中 %d / 基线 %d / 新增 0 / 滞留 0）"
          % (files, len(rows), len(_BASELINE_ITEMS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
