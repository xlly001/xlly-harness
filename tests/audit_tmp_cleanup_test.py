#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测试私有临时根的进程外清理回归（R150 / R153）。

审计样本若留在 harness 顶层，会被 ``check_structure.py`` 当成未登记目录；
``XLLY_DATA`` 数据根若不在 atexit 删除，则会在共享临时根不断累积。
因此用真实脚本/探针的子进程沙箱验证，不能只检查源码里有没有 rmtree。
"""
import ast
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import _testpath  # noqa: E402

#: case -> (prefix, 驱动代码)
CASES = {
    "ssa": (
        "xlly-ssa-",
        "import static_scan_guard_test as m; m.write_shape_sample()",
    ),
    "badpy": (
        "xlly-badpy-",
        "import static_scan_guard_test as m; m.parse_failure_sample()",
    ),
    "cov": (
        "xlly-cov-",
        "import code_budget_test as m; ok, cov, env = m.coverage_gate(); "
        "print('coverage', ok, env, len(cov))",
    ),
    # R153：直接以 __main__ 运行真实套件，验证模块级 XLLY_DATA 的 atexit 清理。
    "goal_state_data": (
        "xlly_gstate_test_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "goal_state_test.py"),
    ),
    "mode_api_data": (
        "xlly_modeapi_test_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "mode_api_test.py"),
    ),
    "engine_lock_data": (
        "xlly_lock_test_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "engine_lock_test.py"),
    ),
    "goal_budget_ledger_data": (
        "xlly_goal_ledger_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "goal_budget_ledger_test.py"),
    ),
    "goal_reset_data": (
        "xlly_reset_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "goal_reset_test.py"),
    ),
    "goal_timeline_data": (
        "xlly_tl_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "goal_timeline_test.py"),
    ),
    # R157：arch 家族先核实真实退出残留；prefix 必须对应各文件自己的 mkdtemp。
    "arch_base_data": (
        "xlly_arch_base_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_base_test.py"),
    ),
    "arch_cascade_data": (
        "xlly_arch_cascade_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_cascade_test.py"),
    ),
    "arch_cli_data": (
        "xlly_arch_cli_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_cli_test.py"),
    ),
    "arch_debate_data": (
        "xlly_arch_debate_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_debate_test.py"),
    ),
    # R158：arch 第四批静态候选，仍以真实退出残留为准。
    "arch_frugal_data": (
        "xlly_arch_frugal_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_frugal_test.py"),
    ),
    "arch_plan_execute_data": (
        "xlly_arch_pe_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_plan_execute_test.py"),
    ),
    "arch_reflexion_data": (
        "xlly_arch_refl_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_reflexion_test.py"),
    ),
    "arch_union_data": (
        "xlly_arch_union_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_union_test.py"),
    ),
    # R159：arch 第五批；prefix 以各文件实际 mkdtemp 为准。
    "arch_probe_data": (
        "xlly_arch_probe_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_probe_test.py"),
    ),
    "arch_port_data": (
        "xlly_arch_port_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_port_test.py"),
    ),
    "arch_port_multi_data": (
        "xlly_port_multi_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_port_multi_test.py"),
    ),
    "arch_xlly_data": (
        "xlly_arch_main_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_xlly_test.py"),
    ),
    "arch_catalog_data": (
        "xlly-catalog-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_catalog_test.py"),
    ),
    "arch_fleet_data": (
        "xlly_arch_fleet_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "arch_fleet_test.py"),
    ),
    # R161：非 arch 小族；先验证是否真的残留。
    "wal_checkpoint_data": (
        "xllywal-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "wal_checkpoint_test.py"),
    ),
    "goal_ledger_cli_data": (
        "xlly_goal_cli_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "goal_ledger_cli_test.py"),
    ),
    "render_shape_data": (
        "xlly_render_shape_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "render_shape_robustness_test.py"),
    ),
    # R162：learning / metering / resource 小族。
    "learning_loop_data": (
        "xlly_learning_test_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "learning_loop_test.py"),
    ),
    "learning_feedback_data": (
        "xlly_learn2_test_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "learning_feedback_test.py"),
    ),
    "metering_data": (
        "xlly_meter_test_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "metering_test.py"),
    ),
    "resource_leak_guard_data": (
        "xlly_resguard_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "resource_leak_guard_test.py"),
    ),
    # R163：先核实五个非 arch 模块根是否真的在正常退出后残留。
    "env_parse_guard_data": (
        "xlly_envguard_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "env_parse_guard_test.py"),
    ),
    "goal_provider_usage_data": (
        "xlly_goal_provider_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "goal_provider_usage_test.py"),
    ),
    "vault_aead_data": (
        "xlly-vaead-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "vault_aead_test.py"),
    ),
    "trace_cli_data": (
        "xlly-trace-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "trace_cli_test.py"),
    ),
    "sqlite_conn_data": (
        "xllysqc-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "sqlite_conn_test.py"),
    ),
    # R164：lesson 固定写仓库旁的 runtime/tmp；cost_digest 建函数内局部目录。
    "lesson_lifecycle_data": {
        "prefix": "xlly-lesson-lifecycle-",
        "driver": (
            "import _testpath; _testpath.ROOT = r'@SANDBOX@/fake-root'; "
            "import runpy; runpy.run_path(r'%s', run_name='__main__')"
            % os.path.join(HERE, "lesson_lifecycle_test.py")
        ),
        "scan": "runtime/tmp",
        "mkdir": ("fake-root",),
    },
    "cost_digest_dirs": (
        "digest-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "cost_digest_test.py"),
    ),
    # R165：同一脚本的模块数据根与局部 Git 工作树一起核对；prefix 可给多个。
    "git_log_data_and_repos": (
        ("xlly-glog-", "glog-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "git_log_test.py"),
    ),
    "git_blame_data_and_repos": (
        ("xlly-gblame-", "gblame-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "git_blame_test.py"),
    ),
    "git_diff_data_and_repos": (
        ("xlly-gdiff-", "gdiff-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "git_diff_test.py"),
    ),
    "git_show_data_and_repos": (
        ("xlly-gshow-", "gshow-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "git_show_test.py"),
    ),
    "git_snapshot_data_and_repos": (
        ("xlly-gsnap-", "gsnap-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "git_snapshot_test.py"),
    ),
    "git_diff_route_dirs": (
        "xlly-gitdiff-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "git_diff_route_test.py"),
    ),
    # R168：三个守卫套件的模块级数据根；局部 atomic_/zone_ 目录另行记账。
    "atomic_write_guard_data": (
        "xlly_atomicguard_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "atomic_write_guard_test.py"),
    ),
    "config_write_guard_data": (
        "xlly-writeguard-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "config_write_guard_test.py"),
    ),
    "json_read_guard_data": (
        "xlly_jsonrguard_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "json_read_guard_test.py"),
    ),
    # R169：unittest tearDownModule 已存在，但静默删除是否删净必须另测。
    "event_journal_data_and_cases": (
        ("xlly-event-journal-", "xlly-ej-case-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "event_journal_test.py"),
    ),
    "checkpoint_store_data": (
        "xlly-checkpoint-store-test-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "checkpoint_store_test.py"),
    ),
    # R171：五个独立脚本/套件的模块根，先经未登记探针确认 rc=0 仍残留。
    "token_meta_data": (
        "xlly_tokmeta_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "token_meta_test.py"),
    ),
    "context_pack_data": (
        "xlly-cpk-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "context_pack_test.py"),
    ),
    "goal_selfdrive_helpers_data": (
        "xlly_helpers_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "goal_selfdrive_helpers_test.py"),
    ),
    "adb_discovery_data": (
        "xlly_adbguard_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "adb_discovery_test.py"),
    ),
    "event_bus_backpressure_data": (
        "xllybus-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "event_bus_backpressure_test.py"),
    ),
    # R172：四个模块根均已预检确认残留；rsingle 局部项目与 handoff dev 根同查。
    "test_event_bus_data": (
        "xlly-eventbus-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "test_event_bus.py"),
    ),
    "longterm_memory_data": (
        "xlly-ltmem-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "longterm_memory_test.py"),
    ),
    "agents_lang_handoff_data_and_dev": (
        ("xlly-lang-handoff-", "xlly-lang-handoff-dev-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "agents_lang_handoff_test.py"),
    ),
    "run_single_test_data_and_projects": (
        ("xlly-rsingle-", "rsingle-p-", "rsingle-r-",
         "rsingle-u-", "rsingle-s-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "run_single_test_test.py"),
    ),
    # 已有 tearDownModule 的未登记契约套件，只验证不记为“修复”。
    "event_bus_contract_data": (
        "xlly-eventbus-contract-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "event_bus_test.py"),
    ),
    # R173：superagent 模块根、默认快照目录、真实工具工作目录与两个显式快照根。
    "superagent_runtime_all_dirs": (
        ("xlly-superagent-", "xlly-sr-snap-", "xlly-sr-tool-",
         "xlly-sr-snapdir-", "xlly-sr-close-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "test_superagent_runtime.py"),
    ),
    # R174：局部目录已有 finally，只验证有效性，不计入模块根修复数。
    "atomic_write_guard_local_dir": (
        "atomic_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "atomic_write_guard_test.py"),
    ),
    "json_read_guard_local_dir": (
        "zone_",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "json_read_guard_test.py"),
    ),
    # R176：agents_lang caps 的模块根/设备根与 reliable 模块根。
    "agents_lang_caps_data_and_dev": (
        ("xlly-lang-caps-", "xlly-lang-caps-dev-"),
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "agents_lang_caps_test.py"),
    ),
    "agents_lang_reliable_data": (
        "xlly-lang-rel-",
        "import runpy; runpy.run_path(r'%s', run_name='__main__')"
        % os.path.join(HERE, "agents_lang_reliable_test.py"),
    ),
}


def _arch_forced_data_roots():
    """枚举模块级强制 ``XLLY_DATA=mkdtemp`` 的 arch 套件。

    只认 AST 顶层赋值，避免把测试函数里的局部沙箱、共享 ``_Env`` 或
    ``setdefault`` 误纳入本族。前缀提取失败时返回空串，由覆盖检查明确报错，
    不允许用猜测的 prefix 跑一个“看似通过”的 case。
    """
    found = {}
    for name in sorted(os.listdir(HERE)):
        if not (name.startswith("arch_") and name.endswith("_test.py")):
            continue
        path = os.path.join(HERE, name)
        with open(path, "r", encoding="utf-8") as fh:
            source = fh.read()
        tree = ast.parse(source, filename=path)
        prefix = None
        forced_mkdtemp = False
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            if not any(isinstance(t, ast.Subscript)
                       and isinstance(t.value, ast.Attribute)
                       and t.value.attr == "environ"
                       and isinstance(t.value.value, ast.Name)
                       and t.value.value.id == "os"
                       and isinstance(t.slice, ast.Constant)
                       and t.slice.value == "XLLY_DATA"
                       for t in node.targets):
                continue
            call = node.value
            if not isinstance(call, ast.Call):
                continue
            # tempfile.mkdtemp(...) / __import__("tempfile").mkdtemp(...)
            fn = call.func
            is_mkdtemp = ((isinstance(fn, ast.Attribute) and fn.attr == "mkdtemp")
                          or (isinstance(fn, ast.Name) and fn.id == "mkdtemp"))
            if not is_mkdtemp:
                continue
            forced_mkdtemp = True
            for kw in call.keywords:
                if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                    prefix = kw.value.value
            break
        if forced_mkdtemp:
            # prefix=None 也保留为空串，由覆盖检查显式拒绝猜测。
            found[name] = str(prefix or "")
    return found


def _case_prefix_driver(spec):
    """统一读取二元组与 dict 两种 case 规格。"""
    if isinstance(spec, tuple):
        return spec
    return spec["prefix"], spec["driver"]


def check_arch_coverage_registered():
    """arch 家族只降不升：每个强制数据根必须有真实进程外 case。"""
    expected = _arch_forced_data_roots()
    errors = []
    for filename, prefix in expected.items():
        matched = [(case, p) for case, spec in CASES.items()
                   for p, driver in [_case_prefix_driver(spec)]
                   if filename in driver]
        if not matched:
            errors.append("%s 未登记到 CASES（prefix=%r）" % (filename, prefix))
            continue
        if not prefix:
            errors.append("%s 无法静态提取 mkdtemp prefix，拒绝猜测" % filename)
        elif not any(p == prefix for _, p in matched):
            errors.append("%s prefix=%r 与 CASES=%r 不一致"
                          % (filename, prefix, [p for _, p in matched]))
    if not errors:
        print("ok   arch 强制数据根覆盖棘轮：%d 个文件均有进程外 case"
              % len(expected))
    else:
        print("FAIL arch 强制数据根覆盖棘轮：%d 个问题" % len(errors))
    for err in errors:
        print("     " + err)
    return not errors


def _dirs_with_prefix(root, prefix):
    try:
        names = os.listdir(root)
    except OSError:
        return []
    return [os.path.join(root, n) for n in names
            if n.startswith(prefix) and os.path.isdir(os.path.join(root, n))]


def run_case(name, spec, sandbox):
    """在子进程运行真实探针；只把沙箱作为 TMP，不碰真实 data/。

    普通 case 是 ``(prefix, driver)``；需要仓库内相对扫描根或预建目录时，
    用 dict 显式给出 ``scan`` / ``mkdir``。``scan`` 必须是沙箱内相对路径，
    防止测试框架自身把扫描根指到真实仓库或系统临时目录。
    """
    if isinstance(spec, tuple):
        prefix, driver = spec
        scan_rel = ""
        mkdir = ()
    else:
        prefix = spec["prefix"]
        driver = spec["driver"]
        scan_rel = spec.get("scan", "")
        mkdir = spec.get("mkdir", ())
    prefixes = (prefix,) if isinstance(prefix, str) else tuple(prefix)
    if not prefixes or not all(isinstance(p, str) and p for p in prefixes):
        return False, "prefix 必须是非空字符串或非空字符串元组：%r" % (prefix,)
    scan_root = os.path.abspath(os.path.join(sandbox, scan_rel))
    if os.path.commonpath([os.path.abspath(sandbox), scan_root]) != os.path.abspath(sandbox):
        return False, "scan 越出沙箱：%r" % scan_root
    for rel in mkdir:
        target = os.path.abspath(os.path.join(sandbox, rel))
        if os.path.commonpath([os.path.abspath(sandbox), target]) != os.path.abspath(sandbox):
            return False, "mkdir 越出沙箱：%r" % target
        os.makedirs(target, exist_ok=True)
    env = dict(os.environ)
    env["TMP"] = sandbox
    env["TEMP"] = sandbox
    env["TMPDIR"] = sandbox
    env["XLLY_DATA"] = os.path.join(sandbox, "data")
    # 避免继承测试聚合器的离线/守卫设置；这里不需要网络。
    env.pop("XLLY_OFFLINE_GUARD", None)
    code = (
        "import sys; sys.path.insert(0, r'%s'); sys.path.insert(0, r'%s');"
        % (HERE, ROOT)
    ) + driver.replace("@SANDBOX@", sandbox)
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=240)
    leftovers = []
    for pfx in prefixes:
        leftovers.extend(_dirs_with_prefix(scan_root, pfx))
    ok = proc.returncode == 0 and not leftovers
    detail = "rc=%d scan=%r prefixes=%r leftovers=%r stderr=%s" % (
        proc.returncode, scan_root, prefixes, leftovers[-3:],
        (proc.stderr or "")[-500:])
    return ok, detail


#: 这些 case 或使用固定端口，或重定向仓库根/执行全仓扫描，串行更稳妥。
#: 其余 case 有独立 TMP/XLLY_DATA 与子进程，可有界并发以控制套件总时长。
SERIAL_CASES = frozenset({
    "agents_lang_handoff_data_and_dev",  # 固定 18801–18804 假设备端口
    "lesson_lifecycle_data",             # 重定向 _testpath.ROOT 到沙箱 fake-root
    "ssa",                               # 全仓静态扫描
    "badpy",                             # 全仓静态扫描
    "cov",                               # 覆盖率门禁/全仓扫描
    "superagent_runtime_all_dirs",       # 真实工具注册表 + 12 会话/HITL 时序
    "agents_lang_caps_data_and_dev",     # 固定 18791 假设备端口
    "arch_cli_data",                     # 本地服务/复核线程，并发 case 中曾 rc=1
})
PARALLEL_WORKERS = 4


def main():
    if not check_arch_coverage_registered():
        return 1
    from concurrent.futures import ThreadPoolExecutor, as_completed

    base = tempfile.mkdtemp(prefix="xlly-audit-tmp-cleanup-")
    results = {}

    def execute(name):
        # 每例独立子目录，防止同 prefix 的历史残留混淆。
        sandbox = os.path.join(base, name)
        os.makedirs(sandbox, exist_ok=True)
        result = run_case(name, CASES[name], sandbox)
        return name, result

    try:
        parallel = [name for name in CASES if name not in SERIAL_CASES]
        serial = [name for name in CASES if name in SERIAL_CASES]
        with ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as pool:
            futures = [pool.submit(execute, name) for name in parallel]
            for future in as_completed(futures):
                name, result = future.result()
                results[name] = result
        # 特殊 case 在并发池结束后串行执行，避免全仓扫描/固定端口互相干扰。
        # execute() 返回 (name, (ok, detail))；这里必须只存 result，
        # 否则汇总时 ok 会拿到非空 name，形成“串行 case 恒真”的假绿。
        for name in serial:
            case_name, result = execute(name)
            results[case_name] = result

        failures = []
        for name in CASES:
            ok, detail = results[name]
            print(("ok   " if ok else "FAIL ") + name + " 临时目录已删净")
            if not ok:
                failures.append((name, detail))
                print("     " + detail)
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)

    if failures:
        print("\n%d/%d 项失败" % (len(failures), len(CASES)))
        return 1
    print("\n审计探针临时目录清理：%d/%d 通过" % (len(CASES), len(CASES)))
    return 0


def load_tests(loader, tests, pattern):
    """这是脚本型套件；禁止 unittest 以 Ran 0 / rc=5 冒充“没测试也正常”。"""
    print("本文件必须脚本执行：python tests/audit_tmp_cleanup_test.py")
    raise SystemExit(2)


if __name__ == "__main__":
    sys.exit(main())
