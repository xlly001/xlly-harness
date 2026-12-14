#!/usr/bin/env python3
"""XLLY 行为测试：断言"功能真的发生了"，而不只是"代码能 import"。

为什么单独一套：
    smoke_test.py 覆盖的是结构（模块能导入、schema 与签名一致、渲染不抛异常）。
    但本项目历史上的缺陷全是**静默 no-op**——进程正常跑、日志正常写，功能却
    没发生。实测过的例子：
      * PERMISSION_AUTO 缺 global -> 自动审批配置全被丢弃，无任何报错
      * 17 个工具注册了却从未发给模型
      * 上下文占用率分母算错 -> 压缩永不触发
      * 162 个工具的成功被记成失败
    这些都通不过本文件的断言，却能通过 smoke_test。

    本文件的原则：做一次真实操作，验证副作用，且自建自清、不留垃圾。

用法：
    python3 tests/behavior_test.py [-v]

单例 40 秒护栏的真实状态与待办（2026-11-14）
--------------------------------------------
`_set_case_timeout` 在 Windows 上**恒返回空清理函数**（`signal.SIGALRM` 不存在），
所以「单个用例 40 秒预算」在 Windows 上相当于不存在——有函数、无效果。
真正生效的只有循环里检查的总预算 `BEHAVIOR_TIMEOUT`（默认 180 秒），而它只在
**用例之间**检查：单个用例卡死时，连总预算也拦不住。这块没有修，只是不再谎报
（`main()` 的收尾打印已改成按平台据实说明）。

修它要牵动的四件事，别重新推一遍：
  ① `threading.Timer` + 异常注入：只能在 Python 字节码边界打断，
     `socket.connect` / `urlopen` 这类阻塞 C 调用期间根本不响应——
     对本文件最需要拦的场景恰好无效；
  ② `faulthandler.dump_traceback_later`：只能打栈、不能中断，属诊断而非护栏；
  ③ 每用例一个子进程（`subprocess` + `taskkill /T`）：唯一真能中断的方案，
     但 32 个用例各付约 2–4 秒冷启动（21 秒会变成 2 分钟级），且要把现在
     **跨用例共享**的进程状态拆成「每例一份」——`t_config_applied` 灌进全局的
     配置、`ctx._LAST_AUTO_COMPACT_KEY/_TS` 就是靠顺序复用的，得重写那几处隔离；
  ④ 最小诚实做法：只保留总预算、单例那套装饰按平台分开表述（即当前状态）。
选 ③ 还是 ④ 需 owner 定夺。`_set_case_timeout` 在 POSIX 上是真护栏，不要因为
Windows 无效就把它删掉。
"""
import contextlib
import json
import os
import signal
import socket
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

VERBOSE = "-v" in sys.argv or "--verbose" in sys.argv
_results = []


def case(name):
    def deco(fn):
        _results.append((name, fn))
        return fn
    return deco


def _ok(msg):
    print(f"  [ok] {msg}")


def _fail(msg):
    print(f"  [!!] {msg}")


@contextlib.contextmanager
def _refused_target():
    """给「不可达主机」类用例一个**保证连不上**的目标：`(host, port)`。

    为什么不再用 192.0.2.1（RFC 5737 TEST-NET-1）：它是黑洞地址，只能靠
    「等到超时」发现不可达 —— Windows 上单次要 21 秒（WinError 10060），
    且耗时随机器网络策略漂移，同一套件在不同机器上墙钟能差一倍。

    这里的做法是**只 bind、不 listen**：
      * 端口归本进程所有 —— 别的进程抢不走，不存在「绑完释放、随后被别人
        占用」的竞态（这正是「先探测空闲端口再释放」方案的漏洞）；
      * 内核收到 connect 立刻回 RST —— 稳定 `WinError 10061`（目标积极拒绝），
        实测三次均为 2.0s，与有没有外网无关。
    因此它不是「假设这个端口没人用」，而是**自己占住它并让它拒绝**。
    端口号由系统分配（bind 到 0），不写死任何高位端口。
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        yield "127.0.0.1", str(s.getsockname()[1])
    finally:
        s.close()


# ── 1. 工具真的会发给模型 ───────────────────────
@case("工具注册与发送一致（防\"注册了但发不出去\"）")
def t_tools_sent():
    from xlly_harness.tools import load_builtin, registry
    r = load_builtin()
    assert not r.get("failed"), f"模块加载失败：{r.get('failed')}"
    n_impl = len(registry.TOOL_MAP)
    n_sent = len(registry.get_tools())
    assert n_impl > 0, "TOOL_MAP 为空"
    assert n_sent > 0, "get_tools() 为空，模型将无工具可用"
    # 全开模式下必须一个不漏；按需模式下 core 必须都在
    if registry.is_unlock_all():
        sent_names = {t["function"]["name"] for t in registry.get_tools()}
        all_names = set(registry.TOOL_MAP)
        # [2026-10 修·与 health._check_registry 对齐] 原来这里断言"一个不漏"，
        # 但下面三件事都不是缺陷，硬断言必然误报（实测 Windows 上报 69 个）：
        #   ① 平台挡下 —— Windows 上 Android/Termux 专属工具本就不发，
        #      health.py 在 2026-10-11 就修过，这个测试文件当时没同步；
        #   ② schema 精简 —— agent.tool_schema_lean=True 时主动裁掉非核心；
        #   ③ 按需解锁 —— 其余工具要 find_tools 才进 schema。
        try:
            blocked = {n for n in all_names if not registry._platform_ok(n)}
        except Exception:                                        # noqa: BLE001
            blocked = set()
        try:
            lean_on = bool(registry.lean_enabled())
        except Exception:                                        # noqa: BLE001
            lean_on = False
        target = set(registry.CORE_TOOLS) if lean_on else all_names
        missing = sorted(target - sent_names - blocked)
        assert not missing, (
            f"全开模式却有 {len(missing)} 个{'核心' if lean_on else ''}工具没发出："
            f"{missing[:8]}")
        _ok(f"{n_impl} 个注册，{n_sent} 个发出（全开模式"
            f"{' + schema精简' if lean_on else ''}，"
            f"{len(blocked)} 个平台挡下）")
    else:
        sent = {t["function"]["name"] for t in registry.get_tools()}
        # [2026-10-04] wake_termux_api 是 Termux（手机）专属能力，非 Android
        # 平台不发它是设计而非漏发。按平台给期望，别拿手机假设卡桌面。
        import os as _os
        _core = set(registry.CORE_TOOLS)
        _is_android = bool(_os.environ.get("ANDROID_ROOT")
                           or "com.termux" in _os.environ.get("PREFIX", ""))
        if not _is_android:
            _core.discard("wake_termux_api")
        assert _core <= sent, f"核心工具没全部发出：{sorted(_core - sent)}"
        _ok(f"{n_impl} 个注册，{n_sent} 个发出（按需模式，核心齐全）")
    return True


# ── 2. 工具执行真的返回结果 ─────────────────────
@case("工具执行返回真实结果（非空、非异常）")
def t_tool_exec():
    from xlly_harness.tools import load_builtin, registry
    from xlly_harness.tools.registry import result_ok
    load_builtin()
    p = os.path.join(ROOT, "run.py")
    out = str(registry.execute("read_file", {"path": p}))
    assert result_ok(out), f"read_file 失败：{out[:150]}"
    assert len(out.strip()) > 0, "read_file 返回空"
    _ok(f"read_file 读到 {len(out)} 字符")
    return True


# ── 3. 参数校验真的拦得住空调用 ─────────────────
@case("空参数调用被拦下并给出可照做的提示")
def t_arg_guard():
    from xlly_harness.tools import load_builtin, registry
    from xlly_harness.tools.registry import result_ok
    load_builtin()
    out = str(registry.execute("write_file", {}))
    assert not result_ok(out), "空参数 write_file 竟然算成功"
    assert "会" in out or "参数" in out, f"提示不可照做：{out[:120]}"
    _ok("空参数被拦，提示：" + out.split("\n")[0][:80])
    return True


# ── 4. 成败判定口径正确 ─────────────────────────
@case("成败判定认 [ok]/[已渲染] 为成功、认 [错误]/[参数缺失] 为失败")
def t_result_ok():
    from xlly_harness.tools.registry import result_ok
    ok_cases = ["[ok] 完成", "[已渲染 3 个块]", "[data_table] 已渲染",
                "文件已写入", "[通过] 全部通过"]
    bad_cases = ["[错误] 未知工具", "[工具异常] boom",
                 "[参数缺失] 缺 path", "[!!] 有非法块", "[权限未通过] x"]
    for c in ok_cases:
        assert result_ok(c), f"应判成功却判失败：{c!r}"
    for c in bad_cases:
        assert not result_ok(c), f"应判失败却判成功：{c!r}"
    _ok(f"{len(ok_cases)} 个成功 + {len(bad_cases)} 个失败用例全部正确")
    return True


# ── 5. 配置真的被 apply 吸收 ─────────────────────
@case("配置项被 apply 真正吸收（防\"声明了但不生效\"）")
def t_config_applied():
    from xlly_harness import config as cfgmod, config_loader
    cfg = config_loader.load()
    cfgmod.apply(cfg)
    want = float((cfg.get("model_params") or {}).get("temperature", 0.3))
    got = float(getattr(cfgmod, "MODEL_TEMPERATURE"))
    assert abs(got - want) < 1e-9, f"temperature 未吸收：写 {want} 得到 {got}"
    pa = getattr(cfgmod, "PERMISSION_AUTO", None)
    assert isinstance(pa, dict) and "max_risk" in pa, \
        f"PERMISSION_AUTO 未生效（曾因缺 global 静默失效）：{pa!r}"
    _ok(f"temperature={got}；PERMISSION_AUTO {len(pa)} 项")
    return True


# ── 6. 上下文计量含固定开销 ─────────────────────
@case("上下文计量把 system prompt + 工具 schema 计入")
def t_ctx_accounting():
    from xlly_harness.agent import context as ctx
    ctx.reset_fixed_cache()
    fx = ctx.fixed_overhead_chars()
    assert fx["prompt"] > 0, "system prompt 长度算成 0"
    assert fx["tools"] > 0, "工具 schema 长度算成 0"
    r0 = ctx._ratio([])
    assert r0 > 0, f"空历史占用率算成 {r0}（固定开销漏账）"
    _ok(f"固定开销 {fx['chars']:,} 字符，空历史占用 {r0*100:.1f}%")
    return True


# ── 7. 压缩真的会缩 ─────────────────────────────
@case("上下文压缩真的减少字符（防\"触发但没缩\"）")
def t_compression():
    from xlly_harness.agent import context as ctx
    big = "line of tool output\n" * 300
    def _build():
        h = []
        for i in range(20):
            h.append({"role": "user", "content": f"t{i} " + "x" * 150})
            h.append({"role": "assistant", "content": "ok", "tool_calls": [
                {"id": f"c{i}", "type": "function",
                 "function": {"name": "run_shell", "arguments": '{"command":"ls"}'}}]})
            h.append({"role": "tool", "tool_call_id": f"c{i}", "content": big})
        return h

    # [2026-09-30 新增 / 2026-10-05 语义变更 / 0.28 更正断言]
    # 这条测的是压缩机制本身，分两半：DEDUP 打开时应当压下来；关闭时
    # **重复结果替换**必须停手——那才是 CONTEXT_DEDUP 真正控制的一项。
    # 注意：2026-10-05 的重设计把「超长工具输出折叠」改成**无条件执行**
    # （见 agent/context.py clean() 顶部注释：它是「上下文涨太快」最直接的
    # 机器原因），所以「关闭时一个字都不许改」这条老前提已不成立。
    # [2026-10-16 用户决定·砍掉治理] 这一段的「去重（CONTEXT_DEDUP）」断言已删除：
    # 去重属于治理层，用户要求"只要上下文压缩"，去重连同开关一起移除了。
    # 这里改为钉住**新契约**：压缩照做、去重属性彻底不存在（防它悄悄回来）。
    from xlly_harness import config as _cfg
    _saved_api = ctx.api_ready
    ctx.api_ready = lambda: False          # 测试里绝不真调模型（摘要那步跳过）
    # [2026-10-22 修测试隔离·实测根因] 前面 t_config_applied 调过
    # cfgmod.apply(cfg)，把真实配置灌进全局，其中 KEEP_RECENT 从 12 变成 60。
    # 本用例历史正好 60 条，clean() 的 protect_from = max(1, 60-60) = 1，
    # 等于把所有消息全划进保护区，folded 必然是 0 —— 这才是"压缩没起作用"
    # 的真正原因（CONTEXT_TOOL_CHARS 从 2000 变 8000 是次要因素，
    # 因为它只抬高单条折叠门槛，改回去也照样压不动，已实测确认）。
    # 这里把影响判定的两项都临时恢复默认，测完还原。
    _saved_tool_chars = getattr(_cfg, "CONTEXT_TOOL_CHARS", None)
    _saved_keep = getattr(_cfg, "KEEP_RECENT", None)
    _cfg.CONTEXT_TOOL_CHARS = ctx.BIG_TOOL_CHARS
    _cfg.KEEP_RECENT = 12
    # [2026-10-22 修测试隔离·根因] _build() 每次内容完全一致，
    # 前序用例留下的冷却 key (id,len,chars) 会被这次完全命中，
    # 于是被判「刚压过」直接跳过。这里显式清冷却，测的才是压缩本身。
    ctx._LAST_AUTO_COMPACT_KEY = None
    ctx._LAST_AUTO_COMPACT_TS = 0.0
    try:
        hist = _build()
        before = ctx.total_chars(hist)
        gov = ctx.auto_govern(hist, force=True)
        after = ctx.total_chars(hist)
        assert after < before, f"压缩没起作用：{before} -> {after}"
        _ok(f"{before:,} -> {after:,} 字符，省 {before-after:,}（压缩进行 ✓）")
        assert "level" not in gov, f"治理已经砍掉，不该再有 level：{gov}"
        assert not hasattr(_cfg, "CONTEXT_DEDUP"), "CONTEXT_DEDUP 开关应已删除"
        assert not hasattr(_cfg, "CONTEXT_MAX_LEVEL"), "CONTEXT_MAX_LEVEL 应已删除"
        st = ctx.clean(_build())
        assert "duped" not in st, f"clean() 不该再有去重统计：{st}"
        _ok("治理层已砍：无 level / 无 CONTEXT_DEDUP / 无 CONTEXT_MAX_LEVEL / 无 duped")

        # 长输出折叠照旧（防爆底线，任何配置都必须做）
        st_fold = ctx.clean(_build())
        assert st_fold["folded"] > 0, \
            f"长输出折叠是防爆底线，必须照旧执行：{st_fold}"
        _ok(f"长输出折叠仍执行（folded={st_fold['folded']}）")
    finally:
        ctx.api_ready = _saved_api          # [2026-10-16] 只还原被替换的 api_ready
        if _saved_tool_chars is not None:   # [2026-10-22] 折叠阈值也还原
            _cfg.CONTEXT_TOOL_CHARS = _saved_tool_chars
        if _saved_keep is not None:         # [2026-10-22] 保护区条数也还原
            _cfg.KEEP_RECENT = _saved_keep
    return True


# ── 8. 记忆读写往返 ─────────────────────────────
@case("记忆库写入后能检索到")
def t_memory():
    from xlly_harness.storage import memory
    memory.init()
    k, v = "behavtest-probe-9911", "value-8877"
    memory.set_(k, v)
    found = str(memory.search(k))
    try:
        assert v in found or k in found, f"检索不到：{found[:120]}"
    finally:
        try:
            memory.delete(k)
        except Exception:
            pass
    _ok("写入->检索->删除 往返成功")
    return True


# ── 9. 事件总线真的投递 ─────────────────────────
@case("事件总线订阅后能收到事件")
def t_events():
    from xlly_harness.events import bus as bus_fn
    from xlly_harness.events.bus import Event
    b = bus_fn()
    topic = "behavtest.probe"
    q = b.subscribe(topic)
    try:
        n = b.publish(Event(topic, {"v": 1}, "behavtest"))
        got = None
        try:
            got = q.get_nowait()
        except Exception:
            got = None
        assert got is not None, f"publish 返回 {n} 但订阅队列空"
    finally:
        b.unsubscribe(q)
    _ok(f"投递成功，matched={n}")
    return True


# ── 10. 能力模块就绪 ────────────────────────────
@case("能力模块（tasks/pdf/vision）就绪状态可查")
def t_capabilities():
    from xlly_harness import capabilities
    h = capabilities.health_all()
    assert h, "health_all() 返回空"
    ready = [k for k, v in h.items() if isinstance(v, dict) and v.get("ready")]
    detail = ", ".join(f"{k}={'ok' if isinstance(v, dict) and v.get('ready') else 'no'}"
                       for k, v in h.items())
    # [2026-10-25 修] pdf/vision 是**可选能力**（零新增依赖原则：缺 PIL / PDF 引擎时
    # 如实报 no，不假装可用）。旧断言"就绪 >=2"假设本机装了全部可选依赖，
    # CI / 干净副本必然失败（ci_external_sim 抓出）。改为：tasks 必须就绪
    # （内置），pdf/vision 缺依赖时如实 no 不算失败。
    assert "tasks" in ready, f"tasks 未就绪（{detail}）"
    _ok(f"{len(ready)}/{len(h)} 就绪：{detail}")
    return True


# ── 11. 静默异常可审计 ──────────────────────────
@case("被吞异常在 XLLY_DEBUG=1 时真的会落盘")
def t_swallow_audit():
    from xlly_harness import quiet
    old = os.environ.get("XLLY_DEBUG")
    log = os.path.join(ROOT, ".behavtest_swallowed.log")
    try:
        os.environ["XLLY_DEBUG"] = "1"
        # 指向临时日志，避免污染真实日志
        orig_path = quiet._log_path
        quiet._log_path = lambda: log
        try:
            try:
                raise ValueError("behavtest-probe-error")
            except Exception as e:
                quiet.note(e, "behavtest")
        finally:
            quiet._log_path = orig_path
        assert os.path.exists(log), "XLLY_DEBUG=1 但 swallowed.log 未生成"
        with open(log, encoding="utf-8", errors="replace") as f:
            body = f.read()
        assert "behavtest-probe-error" in body, "日志里没有探针异常"
        _ok("审计日志可用")
    finally:
        if old is None:
            os.environ.pop("XLLY_DEBUG", None)
        else:
            os.environ["XLLY_DEBUG"] = old
        if os.path.exists(log):
            os.remove(log)
    return True


# ── 12. 备份目录健康（P3 膨胀会被这条挡住）──────
@case("备份目录未膨胀且有回滚点")
def t_backups():
    import os as _os
    from xlly_harness.tools.self_upgrade import backup_usage, BACKUP_DIR

    u = backup_usage()
    mb = u["bytes"] / 1048576.0

    # [0.28 更正] 原来无条件要求 entries > 0。但测试进程的数据根被
    # config._running_tests() 重定向到 ~/.xlly_harness（config.py:20-36），
    # 全新机器上那里没有 backups/ 目录，这条断言在干净沙箱里**必然**失败，
    # 而它报的不是缺陷、是环境假设。现在只在目录确实存在时才要求有回滚点；
    # 目录存在但仍为空（例如 self_backup 坏了）不在此豁免内。
    # 测试沙箱判定：config._running_tests() 为真时 ROOT_DIR 被指向
    # ~/.xlly_harness（临时的、从未产生过真实备份），此时「必须有回滚点」
    # 这条部署期前置条件不成立。真实数据根下不豁免。
    _in_sandbox = False
    try:
        from xlly_harness import config as _cfg
        _in_sandbox = bool(_cfg._running_tests())
    except Exception:
        _in_sandbox = False

    if u["entries"] == 0 and _in_sandbox:
        _ok(f"测试沙箱内没有备份产物（{BACKUP_DIR}），跳过「必须有回滚点」；"
            f"膨胀红线仍按下面两条判定")
    else:
        assert u["entries"] > 0, "备份目录为空，没有可回滚的点"

    assert u["entries"] <= 200, f"备份条目 {u['entries']} 过多，需要 self_prune_backups"
    assert mb <= 800, f"备份占用 {mb:.0f}MB 过大"
    _ok(f"{u['entries']} 条目 / {mb:.1f}MB")
    return True


# ── 13. 效率监控可读（成本/命中率的观测口）──────
@case("效率监控能报出命中率与产出输入比")
def t_efficiency_metric():
    from xlly_harness.storage import token_stats
    d = token_stats.get() or {}
    tot = d.get("total") or {}
    for k in ("calls", "prompt", "cache_hit", "cache_miss", "completion"):
        assert k in tot, f"token_stats 缺少 {k}"
    calls = tot.get("calls") or 0
    if calls:
        hit, miss = tot.get("cache_hit") or 0, tot.get("cache_miss") or 0
        rate = hit / max(1, hit + miss) * 100
        eff = miss + hit / 10.0
        ratio = eff / max(1, tot.get("completion") or 0)
        _ok(f"{calls} 次调用，命中率 {rate:.0f}%，产出:输入 = 1:{ratio:.1f}")
    else:
        _ok("尚无调用记录（结构可读）")
    return True


# ── 14. 巡检逻辑本身可用 ────────────────────────
@case("daemon 巡检：3 次连续异常才通知、恢复即清零")
def t_patrol():
    from xlly_harness.boot import daemon as d
    import xlly_harness.health as H
    orig_notify, orig_run = d._notify, H.run_all
    seen = []
    d._notify = lambda t, c, actions=None: seen.append(t)
    try:
        H.run_all = lambda: (1, [], [{"name": "ok", "ok": True,
                                      "detail": "", "fix": ""}])
        fails = {}
        d._health_patrol(fails)
        assert fails == {} and not seen, "健康时不该通知"
        H.run_all = lambda: (1, [{"name": "探针", "ok": False,
                                  "detail": "x", "fix": ""}],
                             [{"name": "探针", "ok": False,
                               "detail": "x", "fix": ""}])
        for _ in range(4):
            d._health_patrol(fails)
        assert len(seen) == 1, f"应只通知一次，实际 {len(seen)}"
        H.run_all = lambda: (1, [], [{"name": "ok", "ok": True,
                                      "detail": "", "fix": ""}])
        d._health_patrol(fails)
        assert fails == {}, "恢复后应清零"
    finally:
        d._notify, H.run_all = orig_notify, orig_run
    _ok("3 次阈值 + 单次通知 + 恢复清零 均正确")
    return True


# ── 15. 前缀稳定性（缓存命中的命根子）───────────
@case("system prompt 前缀稳定（易变状态不得混入）")
def t_prefix_stable():
    import hashlib
    from xlly_harness.agent.prompt import (build_system_prompt,
                                         runtime_snapshot, SNAPSHOT_HEAD)
    from xlly_harness.state import STATE
    old_cwd = STATE.get("cwd")
    try:
        hashes = []
        for i in range(3):
            # 故意扰动易变状态：如果它们还在 system prompt 里，哈希就会变
            STATE["cwd"] = f"/tmp/probe-{i}"
            hashes.append(hashlib.sha256(
                build_system_prompt().encode()).hexdigest())
        assert len(set(hashes)) == 1, (
            f"system prompt 不是 byte-stable，哈希随易变状态变化：{hashes}\n"
            f"这会让请求前缀失效、缓存命中率下降（实测 DSH 98.9% vs 本机 90.2%）")
        sp = build_system_prompt()
        leaked = [f for f in ("电量：", "后台任务：", "未完成任务：", "工作目录：")
                  if f in sp]
        assert not leaked, f"易变字段仍留在 system prompt 里：{leaked}"
        # 易变态必须仍然拿得到（只是换了个位置）
        snap = runtime_snapshot()
        assert snap and snap.startswith(SNAPSHOT_HEAD), "runtime_snapshot 异常"
        assert build_system_prompt(include_runtime=True).startswith(SNAPSHOT_HEAD)
    finally:
        if old_cwd is not None:
            STATE["cwd"] = old_cwd
    _ok(f"3 次构建哈希一致 {hashes[0][:12]}；易变态独立于快照")
    return True


# ── 16. 设备能力面（防止接线断了没人发现）─────
@case("输出口径：紧凑优先，不许把日常汇报包成重块")
def t_compact_style():
    """[2026-10-16 新增·用户口径] "输出有点太花里胡哨了，不紧凑"。

    由来：提示词里原来写着"干活类回答**必须**用 styled_output"、"**不要**输出 - 列表"，
    而 `styled_output` 的工具描述写着"**几乎每次回答都该用**" —— 三处一起把模型推向
    "每个日常汇报都包大块/仪表盘"。这里钉住新口径，防止哪天又被改回强制大块：

      · prompt 里必须有「默认紧凑」「什么时候才用 styled_output」「重块默认不用」；
      · **不许**再出现"必须用 styled_output"/"不要输出裸 Markdown"（那正是花哨的来源）；
      · 工具描述不许再写"几乎每次回答都该用"，必须有"默认不要用"；
      · 紧凑写法（"- " 列表 / "1. " 编号）必须被**允许**。
    """
    import io as _io
    import os as _os
    import xlly_harness as _X
    pkg = _os.path.dirname(_os.path.abspath(_X.__file__))
    p = _io.open(_os.path.join(pkg, "agent", "prompt.py"), encoding="utf-8-sig").read()
    s = _io.open(_os.path.join(pkg, "tools", "styled.py"), encoding="utf-8-sig").read()
    for must in ("默认紧凑", "什么时候才用 styled_output", "重块默认不用"):
        assert must in p, f"prompt 缺新口径：{must}"
    for bad in ("必须用 styled_output", "不要输出裸 Markdown",
                "不要输出 Markdown 装饰符（**粗体**、## 标题、- 列表"):
        assert bad not in p, f"花哨的旧口径又回来了：{bad}"
    assert "几乎每次回答都该用" not in s, "styled_output 描述又在鼓励每次都用"
    assert "默认不要用" in s, "styled_output 描述缺「默认不要用」"
    assert '"- " 列表' in p, "紧凑写法（- 列表）应被允许"
    # [2026-10-16 用户补充口径] 光紧凑不够：**收尾必须交代四件事**（紧凑 ≠ 少说）
    for must2 in ("做了什么", "遇到什么问题", "遗留与下一步", "紧凑说的是排版",
                  "不许只回一句"):
        assert must2 in p, f"prompt 缺「交代清楚」口径：{must2}"
    _ok("紧凑优先口径就位；四件事（做了什么/结果/问题/遗留）也写进收尾")
    return True


# ── 16. 设备能力面（防止接线断了没人发现）─────
@case("设备能力模块已注册且风险分级正确")
def t_device_caps():
    from xlly_harness.tools import load_builtin, registry
    from xlly_harness.safety import classifier
    load_builtin()
    # 这些是 2026-09-30 接入的真实设备能力；少一个都说明接线断了
    expected = [
        "list_contacts", "call_log", "phone_status",
        "list_sensors", "read_sensor", "camera_info", "audio_info",
        "tts_engines", "notification_history", "notification_dismiss",
        "media_control", "set_wallpaper", "toast",
        "speech_to_text", "start_recording", "stop_recording", "share_file",
        "cell_info", "fingerprint_auth", "download_url", "open_file",
        "media_scan",
    ]
    missing = [t for t in expected if t not in registry.TOOL_MAP]
    assert not missing, f"设备能力缺失：{missing}"
    # 会读隐私或改设备的必须是 caution 以上，不能是 safe
    must_caution = ["list_contacts", "call_log", "notification_history",
                    "read_sensor", "start_recording", "speech_to_text",
                    "set_wallpaper", "share_file", "download_url",
                    "open_file", "fingerprint_auth"]
    weak = [t for t in must_caution
            if classifier.classify(t, {})[0] == "safe"]
    assert not weak, f"这些能力被误判为 safe：{weak}"
    # 不可撤销的动作必须仍是 dangerous 以上。
    # [P0-6 2026-11-13 修·断言跟随实现] 2026-11-09 的 H9 加固把「未登记工具」
    #    的默认从 safe 改成了 critical（`classifier.classify` docstring 有记）。
    #    `send_sms` 从未进 TOOL_RISK，因此现在拿到的是 critical —— 这是**更严**
    #    的安全默认，不是回归。断言收敛为「不低于 dangerous」，避免误判实现。
    _sms_level = classifier.classify("send_sms", {})[0]
    assert classifier.LEVELS[_sms_level] >= classifier.LEVELS["dangerous"], \
        f"send_sms 必须是 dangerous 以上，实际 {_sms_level}"
    _ok(f"{len(expected)} 项设备能力已注册，风险分级正确")
    return True


# ── 17. 备份保留策略真的会触发（防"规则对但没跑到"）──
@case("备份保留策略会触发且不误删检查点")
def t_backup_retention():
    import os
    import shutil
    import tempfile
    from xlly_harness.tools import self_upgrade as su
    real = su.BACKUP_DIR
    tmp = tempfile.mkdtemp(prefix="retentiontest-")
    su.BACKUP_DIR = tmp
    try:
        # 造出超过上限的 auto-edit + 必须存活的检查点
        for i in range(30):
            d = os.path.join(tmp, f"20260930-{i:06d}-auto-edit")
            os.makedirs(d)
            with open(os.path.join(d, "f"), "wb") as f:
                f.write(b"x" * 1000)
        for i, tag in enumerate(("before-aaa", "before-bbb")):
            os.makedirs(os.path.join(tmp, f"20260930-{i:06d}-{tag}"))
        with open(os.path.join(tmp, "20260930-l4-upgrade.tar.gz"), "wb") as f:
            f.write(b"y" * 2000)

        # 跑满一个节流周期 -> 触发清理
        for i in range(su.PRUNE_EVERY_N_BACKUPS):
            su._PRUNE_TICK = i
            su._maybe_prune_after_backup()

        names = os.listdir(tmp)
        autos = [n for n in names if "auto-edit" in n]
        ckpts = [n for n in names if "auto-edit" not in n]
        assert len(autos) <= su.KEEP_AUTO_EDIT, \
            f"auto-edit 未收敛：{len(autos)} > {su.KEEP_AUTO_EDIT}"
        assert len(ckpts) == 3, f"检查点被误删：{ckpts}"
        assert any(n.endswith(".tar.gz") for n in ckpts), "手动 tar.gz 被删"
    finally:
        su.BACKUP_DIR = real
        shutil.rmtree(tmp, ignore_errors=True)
    _ok("触发生效、auto-edit 收敛、检查点与手动快照完好")
    return True


# ── 18. 缓存命中率用最近窗口（防假阴性）───────
@case("缓存命中率用最近窗口而非累计总量")
def t_recent_cache_window():
    import os
    import shutil
    import tempfile
    from xlly_harness.storage import token_stats as ts
    real = ts._FILE
    tmp = tempfile.mkdtemp(prefix="wintest-")
    ts._FILE = os.path.join(tmp, "token_stats.json")
    try:
        assert ts.recent_cache_rate() == (None, None, 0), "空窗口应返回空"
        for _ in range(10):                     # 先一堆差的
            ts.add(1000, 100, cache_hit=900, cache_miss=100)
        for _ in range(300):                    # 再来一堆完美的
            ts.add(100, 10, cache_hit=100, cache_miss=0)
        rate, full, n = ts.recent_cache_rate()
        assert n <= ts.RECENT_WINDOW, f"窗口未收敛：{n}"
        assert rate == 100.0, f"窗口内应全命中，得到 {rate}"
        tot = ts.get()["total"]
        allr = tot["cache_hit"] / (tot["cache_hit"] + tot["cache_miss"]) * 100
        assert rate > allr, "窗口应比累计更灵敏（否则又会被历史淹没）"
    finally:
        ts._FILE = real
        shutil.rmtree(tmp, ignore_errors=True)
    _ok(f"窗口收敛到 {n} 条，窗口命中率 {rate:.0f}% > 累计 {allr:.0f}%")
    return True


# ── 18b. 缓存检查不能靠 2 个样本报红 ─────────────
@case("缓存复用在窗口样本不足时不报假红")
def t_cache_warmup():
    import os
    import shutil
    import tempfile
    from xlly_harness.storage import token_stats as ts
    from xlly_harness import health as H

    real = ts._FILE
    tmp = tempfile.mkdtemp(prefix="warmup-")
    ts._FILE = os.path.join(tmp, "token_stats.json")
    try:
        # 直接构造状态，而不是用 add() 堆：
        # 窗口上限就是 200，先灌 200 条历史会把窗口占满，凑不出"窗口很小"
        # 同时"累计够多"的组合。这里手写：累计 200 次可判定，窗口只有 2 条。
        z = ts._zero()
        z["calls"] = 200
        z["prompt"] = 200000
        z["completion"] = 20000
        z["cache_hit"] = 180000
        z["cache_miss"] = 20000
        ts._save({
            "total": z,
            "by_session": {}, "by_model": {}, "by_day": {},
            "recent": [[0, 1000], [0, 1000]],     # 2 次全未命中
            "updated": "2026-09-30T00:00:00",
        })

        rate, full, n = ts.recent_cache_rate()
        assert n == 2 and rate == 0.0, f"前置条件不对：n={n} rate={rate}"
        assert (ts.get().get("total") or {}).get("calls") == 200, "累计口径应有 200"

        r = H._check_cache_reuse()
        assert r.get("name") == "缓存复用"
        # 关键：窗口只有 2 个样本（且必然 0 命中），绝不能据此报红。
        # 之前这里报了 "最近窗口命中率 0.0%"，是个假红。
        assert r.get("ok") is True, \
            f"样本不足仍报红（假阴性）：{r.get('detail')}"
        d = r.get("detail") or ""
        assert "不足" in d or "预热" in d, f"没说清为什么暂不可判：{d}"
        assert "命中率" in d, f"没给出参考值：{d}"
    finally:
        ts._FILE = real
        shutil.rmtree(tmp, ignore_errors=True)
    _ok("窗口 2 条样本时不报红，并说明预热进度与参考值")
    return True


# ── 19. 代码检索真的能找东西 ────────────────────
@case("search_files 能检索且过滤 __pycache__ / 处理坏正则")
def t_search_files():
    from xlly_harness.tools import load_builtin, registry
    from xlly_harness.tools.registry import result_ok
    load_builtin()
    assert "search_files" in registry.TOOL_MAP, "search_files 未注册"

    # 找一个必然存在的定义
    out = str(registry.execute("search_files", {
        "pattern": "def run_agent", "path": "xlly_harness",
        "glob": "*.py", "limit": "5"}))
    assert result_ok(out), f"检索失败：{out[:150]}"
    assert "def run_agent" in out, f"没找到 run_agent：{out[:200]}"
    # [2026-10-04] Windows 上 search_files 输出用反斜杠，两种都认
    assert "agent/loop.py" in out or "agent\\loop.py" in out, \
        f"没定位到文件：{out[:200]}"
    # 结果必须带行号，否则拿不到上下文
    assert any(":" in ln and "loop.py:" in ln for ln in out.splitlines()), \
        "结果缺少 文件:行号 格式"

    # __pycache__ 不能出现在结果里（否则搜索噪音爆炸）
    assert "__pycache__" not in out, "检索引擎没有跳过 __pycache__"

    # 坏正则要给可读错误，不能抛异常
    bad = str(registry.execute("search_files", {
        "pattern": "[unclosed", "path": "xlly_harness"}))
    assert "正则无效" in bad, f"坏正则未给出可读错误：{bad[:120]}"

    # 无命中要明确说没找到
    none = str(registry.execute("search_files", {
        "pattern": "zzz_no_such_symbol_zzz", "path": "xlly_harness"}))
    assert "没找到" in none, f"无命中未明说：{none[:120]}"
    _ok("命中带行号、跳过缓存目录、坏正则与无命中都给可读结果")
    return True


# ── 20. 设备接入层（连手机以外的设备）───────────
@case("设备接入层可用且存储路径检测不吞权限错误")
def t_device_link():
    from xlly_harness.tools import load_builtin, registry
    from xlly_harness.tools.registry import result_ok
    load_builtin()
    for t in ("devices_list", "adb_shell", "adb_pull", "adb_push",
              "adb_connect_wifi", "serial_list", "serial_hint"):
        assert t in registry.TOOL_MAP, f"设备工具未注册：{t}"

    out = str(registry.execute("devices_list", {}))
    assert result_ok(out), f"devices_list 失败：{out[:150]}"
    # 存储路径必须真的列出来（曾经因 /storage 权限拒绝而静默报 0 个）
    assert "~/storage" in out or "本机存储路径" in out, "缺少存储路径段"
    # [2026-10-04] ~/storage 是 Termux/Android 的挂载概念，Windows 上没有；
    # Linux 上也可能没有（CI 就是），只有它真存在时才该列出 -> 路径。
    if os.name != "nt" and os.path.isdir(os.path.expanduser("~/storage")):
        assert "->" in out, "存储路径没有列出（权限拒绝被吞掉了？）"

    # 无设备时 adb_shell 必须给可照做的错误，而不是抛异常
    # [2026-11-03 修·测试与安全口径漂移] 直接调工具实现：本断言测的是
    # 「错误文案可照做」；registry.execute 会先过自动审批（默认 max_risk=caution，
    # adb_shell 属 dangerous → 无交互通道时拒绝），那是 auto_approve_security_test
    # 的职责，不该让这条设备可用性断言跟着权限档位漂。
    bad = str(registry.TOOL_MAP["adb_shell"](
        device="1.2.3.4:5555", command="ls"))
    assert not result_ok(bad), "不存在的设备竟然算成功"
    assert "不在线" in bad and "USB 调试" in bad, f"错误不可照做：{bad[:150]}"
    _ok("7 个设备工具已注册；存储路径已列出；无设备时给可照做提示")
    return True


# ── 21. 数据恢复引擎（找回已删文件）──────────────
@case("恢复引擎能从原始扇区找回已删文件")
def t_recovery_engine():
    import io
    from xlly_harness.tools import recovery as R
    from xlly_harness.tools import load_builtin, registry
    load_builtin()

    # 工具必须在
    for t in ("recovery_targets", "recovery_scan", "recovery_save",
              "recovery_howto"):
        assert t in registry.TOOL_MAP, f"恢复工具未注册：{t}"

    # 构造一个 FAT32 镜像，放 2 个活文件 + 1 个已删文件
    BS, SPC, RESERVED, NFATS, FATSZ = 512, 1, 2, 2, 4
    ROOT_SEC = 4
    DATA_SEC_OFF = RESERVED + NFATS * FATSZ      # FAT32 根目录在数据区
    TOTAL = 400
    EOC = 0x0FFFFFFF
    C_PHOTO, C_PNG, C_TXT = 10, 11, 12
    JPEG = b"\xff\xd8\xff\xe0" + b"JFIFDATA" * 20 + b"\xff\xd9"
    PNG = b"\x89PNG\r\n\x1a\n" + b"PNGDATA" * 30 + b"IEND\xaeB`\x82"
    TXT = b"DELETED-TEXT-CONTENT-" * 10

    img = bytearray(TOTAL * BS)
    bs = bytearray(BS)
    bs[11:13] = BS.to_bytes(2, "little")
    bs[13] = SPC
    bs[14:16] = RESERVED.to_bytes(2, "little")
    bs[16] = NFATS
    bs[17:19] = (0).to_bytes(2, "little")
    bs[21] = 0xF8
    bs[22:24] = FATSZ.to_bytes(2, "little")
    bs[32:36] = TOTAL.to_bytes(4, "little")
    bs[36:40] = FATSZ.to_bytes(4, "little")
    bs[44:48] = (2).to_bytes(4, "little")
    bs[510:512] = b"\x55\xaa"
    img[0:BS] = bs

    FAT_OFF = RESERVED * BS

    def set_fat(c, nxt):
        for i in range(NFATS):
            o = FAT_OFF + i * FATSZ * BS + c * 4
            img[o:o + 4] = (nxt & 0x0FFFFFFF).to_bytes(4, "little")

    def clus_off(c):
        return (DATA_SEC_OFF + (c - 2)) * BS

    set_fat(2, EOC)
    for c in (C_PHOTO, C_PNG, C_TXT):
        set_fat(c, EOC)
    img[clus_off(C_PHOTO):clus_off(C_PHOTO) + len(JPEG)] = JPEG
    img[clus_off(C_PNG):clus_off(C_PNG) + len(PNG)] = PNG
    img[clus_off(C_TXT):clus_off(C_TXT) + len(TXT)] = TXT

    def de(n8, e3, attr, clu, size, first=None):
        e = bytearray(32)
        e[0:8] = (n8[:8] + "        ")[:8].encode("latin-1")
        e[8:11] = (e3[:3] + "   ")[:3].encode("latin-1")
        e[11] = attr
        e[20:22] = (clu & 0xFFFF).to_bytes(2, "little")
        e[26:28] = ((clu >> 16) & 0xFFFF).to_bytes(2, "little")
        e[28:32] = size.to_bytes(4, "little")
        if first is not None:
            e[0] = first
        return bytes(e)

    root = bytearray(ROOT_SEC * BS)
    root[0:32] = de("PHOTO", "JPG", 0x20, C_PHOTO, len(JPEG))
    root[32:64] = de("PIC", "PNG", 0x20, C_PNG, len(PNG))
    root[64:96] = de("SECRET", "TXT", 0x20, C_TXT, len(TXT), first=0xE5)
    set_fat(C_TXT, 0)                     # 删除时簇链被清零
    img[clus_off(2):clus_off(2) + len(root)] = root

    # 布局必须与引擎一致（防止构造器/解析器各错各的）
    fh = io.BytesIO(bytes(img))
    fat = R.Fat(fh)
    assert fat.data_start == DATA_SEC_OFF * BS, "FAT32 数据区偏移算错"
    assert fat.is_fat32 and fat.root_cluster == 2, "FAT32 根目录簇识别错"

    # 1) 已删条目：文件名（首字符丢失）、簇、大小都要对
    ents = R.parse_deleted(fat.iter_root())
    gone = [e for e in ents if e["deleted"]]
    assert len(gone) == 1, f"未识别已删条目：{ents}"
    assert gone[0]["name"] == "?ECRET.TXT", \
        f"已删文件名处理错：{gone[0]['name']!r}（首字节 0xE5 应显示为 ?）"
    assert gone[0]["cluster"] == C_TXT and gone[0]["size"] == len(TXT), \
        "已删条目的簇/大小没读对"

    # 2) 活文件簇链仍可读
    assert fat.read_chain(C_PHOTO).startswith(b"\xff\xd8\xff"), "活文件读不出"

    # 3) 特征雕刻
    fh.seek(0)
    carved = R.carve(R.iter_file_chunks(fh, 0, len(img), chunk=4096))
    kinds = [c[0] for c in carved]
    assert "jpg" in kinds and "png" in kinds, f"雕刻漏了：{kinds}"

    # 4) 无特征文本扫描
    fh.seek(0)
    texts = R.carve_text(R.iter_file_chunks(fh, 0, len(img), chunk=4096))
    assert any(b"DELETED-TEXT-CONTENT" in t["text"].encode() for t in texts), \
        "已删文本没找回"
    _ok(f"已删条目/活文件/雕刻({len(carved)})/文本({len(texts)}段) 四条路径全通")
    return True


# ── 22. USB MSC 报文格式（硬件无关部分）─────────
@case("USB Mass Storage 报文符合规范")
def t_usb_scsi():
    import struct
    from xlly_harness.tools import usb_scsi as U

    # CBW：31 字节，签名/长度/方向/CDB 位置
    cbw = U.build_cbw([0x12, 0, 0, 0, 36, 0], 36)
    assert len(cbw) == 31, f"CBW 应 31 字节，实际 {len(cbw)}"
    sign, tag, dlen, flags, lun, cblen = struct.unpack("<IIIBBB", cbw[:15])
    assert sign == 0x43425355, f"CBW 签名错：{sign:#x}"
    assert dlen == 36 and flags == 0x80 and cblen == 6, "CBW 头字段错"
    assert cbw[15:21] == bytes([0x12, 0, 0, 0, 36, 0]), "CDB 错位"
    assert cbw[21:] == b"\x00" * 10, "CDB 未补零"
    assert U.build_cbw([0], 0, direction_in=False)[12] == 0x00, "OUT 标志错"

    # READ(10)：操作码、大端 LBA、块数、数据长度
    c = U.build_read10(lba=0x123456, blocks=16, block_size=512)
    cdb = c[15:25]
    assert cdb[0] == 0x28, "READ10 操作码应为 0x28"
    assert int.from_bytes(cdb[2:6], "big") == 0x123456, "LBA 大端错"
    assert int.from_bytes(cdb[7:9], "big") == 16, "块数错"
    assert struct.unpack("<I", c[8:12])[0] == 16 * 512, "数据长度错"

    # CSW：成功/失败/坏签名/过短
    assert U.parse_csw(struct.pack("<IIIB", 0x53425355, 1, 0, 0) + b"\x00" * 3) \
        == (0, 0), "成功 CSW 解析错"
    assert U.parse_csw(struct.pack("<IIIB", 0x53425355, 1, 0, 1))[0] == 1, \
        "失败状态未识别"
    for bad in (lambda: U.parse_csw(struct.pack("<IIIB", 0xDEADBEEF, 0, 0, 0)),
                lambda: U.parse_csw(b"\x00" * 5),
                lambda: U.build_read10(0, 0),
                lambda: U.build_cbw([0] * 17, 0)):
        try:
            bad()
            raise AssertionError("非法输入应当报错")
        except U.UsbMassStorageError:
            pass

    # READ CAPACITY：总扇区 = last_lba + 1
    total, blen = U.parse_read_capacity(struct.pack(">II", 0x1EFFFF, 512))
    assert total == 0x1EFFFF + 1 and blen == 512, "容量解析错"
    _ok("CBW/READ10/CSW/容量 字段与边界全部符合规范")
    return True


# ── 23. 手机连电脑（SSH/SCP 通道）────────────────
@case("连电脑工具已注册且无网/不可达时给可照做提示")
def t_pc_link():
    from xlly_harness.tools import load_builtin, registry
    from xlly_harness.tools.registry import result_ok
    load_builtin()
    for t in ("pc_scan", "pc_check", "pc_keygen", "pc_exec", "pc_upload",
              "pc_download", "pc_howto"):
        assert t in registry.TOOL_MAP, f"连电脑工具未注册：{t}"

    # 说明必须能拿到，且要包含三大系统的服务端开启方法
    how = str(registry.execute("pc_howto", {}))
    assert result_ok(how), f"pc_howto 失败：{how[:120]}"
    for key in ("OpenSSH.Server", "authorized_keys", "pc_keygen"):
        assert key in how, f"pc_howto 缺关键步骤：{key}"

    # 不可达主机必须给出「怎么办」而不是抛异常
    # [2026-11-14] 目标从 192.0.2.1（黑洞，等超时 21s）换成自占的拒绝端口。
    with _refused_target() as (_h, _p):
        bad = str(registry.execute("pc_check", {"host": _h, "port": _p}))
    assert not result_ok(bad), "不可达主机竟然算成功"
    assert "不可达" in bad, f"未说明不可达：{bad[:150]}"
    assert ("同一 WiFi" in bad or "防火墙" in bad), "没给排查方向"

    # pc_exec 空命令必须被参数校验拦下
    empty = str(registry.execute("pc_exec", {"host": "127.0.0.1",
                                             "command": " "}))
    assert not result_ok(empty), "空命令竟然算成功"

    # pc_scan：没 WiFi 时应当明确说"没连 WiFi"，而不是静默返回空，
    # 更不应该去扫运营商网段（那会卡十几分钟）。无论有无 WiFi 都要快。
    import time
    t0 = time.time()
    scan = str(registry.execute("pc_scan", {}))
    elapsed = time.time() - t0
    assert len(scan) > 10, "pc_scan 返回过短"
    assert elapsed < 40, f"pc_scan 耗时 {elapsed:.1f}s，太慢（会卡住 agent）"
    if scan.startswith("[错误]"):
        assert "WiFi" in scan, f"无网时应说明是 WiFi 问题：{scan[:150]}"
    else:
        assert "扫" in scan, f"扫描结果异常：{scan[:150]}"
    _ok(f"7 个工具已注册；无网/不可达/空命令 均给可照做结果"
        f"（pc_scan {elapsed:.1f}s 内返回）")
    return True


# ── 24. 连电脑的替代通道（SMB / HTTP，不依赖 SSH）──
@case("SMB/HTTP 通道已注册且报错可照做")
def t_pc_alt():
    import os
    from xlly_harness.tools import load_builtin, registry
    from xlly_harness.tools.registry import result_ok
    load_builtin()
    for t in ("smb_login", "smb_ls", "smb_get", "smb_put",
              "http_fetch", "pc_alt_howto"):
        assert t in registry.TOOL_MAP, f"替代通道工具未注册：{t}"

    # 路线说明必须覆盖三条路，并说明 SMB 不能跑命令这个关键限制
    how = str(registry.execute("pc_alt_howto", {}))
    assert result_ok(how), f"pc_alt_howto 失败：{how[:120]}"
    for key in ("SMB", "http.server", "SSH", "adb reverse"):
        assert key in how, f"路线说明缺 {key}"
    assert "不能在电脑上跑命令" in how, "未说明 SMB 的固有限制"

    # 不可达 SMB 主机要给可照做的排查清单，不能抛异常
    bad = str(registry.execute("smb_ls", {"host": "192.0.2.1"}))
    assert not result_ok(bad), "不可达主机竟然算成功"
    # [2026-10-04] 本机没装 pysmb 时，正确行为是提示怎么装——那同样是
    # 「可照做」。只有既没给排查方向、又说不清原因才算不合格。
    _ok2 = ("连不上" in bad and "445" in bad) or "pip install pysmb" in bad
    assert _ok2, f"错误不可照做：{bad[:150]}"

    # http_fetch 空 url 必须被参数校验拦下
    empty = str(registry.execute("http_fetch", {"url": " "}))
    assert not result_ok(empty), "空 url 竟然算成功"

    # http_fetch 要能真的处理非法地址并给可读错误
    # [2026-11-14] 目标从 192.0.2.1:9（黑洞，等超时 21s）换成自占的拒绝端口。
    with _refused_target() as (_h, _p):
        bad2 = str(registry.execute("http_fetch", {
            "url": "http://%s:%s/none" % (_h, _p), "max_mb": "1"}))
    assert not result_ok(bad2), "不可达地址竟然算成功"
    assert "下载失败" in bad2, f"未给可读失败原因：{bad2[:150]}"
    _ok("6 个工具已注册；路线说明完整；不可达/空参数均给可读结果")
    return True


# ── 25. 网卡探测不能依赖受限路径 ─────────────────
@case("网卡探测用 ifconfig 而非受限的 /sys/class/net")
def t_iface_detect():
    from xlly_harness.tools import pc_link as P
    from xlly_harness.tools import load_builtin, registry
    from xlly_harness.tools.registry import result_ok
    load_builtin()

    # /sys/class/net 在 Android 上不可读，靠它枚举网卡会永远返回空 ->
    # 即使 WiFi 已连上也报"没连 WiFi"（实测过的假阴性）；桌面 Linux 上它可读，
    # 所以这里不假设它受限，只验证 ifconfig 路径本身可用。

    ifs = P._ifconfig_ips()
    assert ifs, "ifconfig 解析不到任何接口——网卡探测失效"
    names = [n for n, _ in ifs]
    assert any(i and "." in i for _, i in ifs), f"接口没有有效 IP：{ifs}"
    # 回环必须能被识别出来（用于排除）。
    # [2026-10-02 跨平台] Windows 的 ipconfig 不列回环接口，只有 Unix 的
    # ifconfig 才给 lo/127.0.0.1。按平台给期望，别拿 Unix 假设卡 Windows。
    if os.name != "nt":
        assert "lo" in names or any(i.startswith("127.") for _, i in ifs), \
            f"没识别到回环接口：{ifs}"

    # 无 WiFi 时必须报出真实接口列表，而不是含糊其辞
    out = str(registry.execute("pc_scan", {}))
    assert "当前接口" in out or "扫" in out, f"pc_scan 输出缺接口信息：{out[:160]}"

    # 裸电脑说明必须讲清 USB 非对称这个核心
    bare = str(registry.execute("pc_bare_howto", {}))
    assert result_ok(bare), f"pc_bare_howto 失败：{bare[:120]}"
    for key in ("非对称", "做不到", "MTP", "token"):
        assert key in bare, f"裸电脑说明缺 {key}"
    _ok(f"ifconfig 解析到 {len(ifs)} 个接口；裸电脑说明完整")
    return True


# ── 26. USB 引导：把 helper 送到电脑并驱动它 ──────
@case("USB 引导 helper 完整、纯ASCII、与磁盘一致")
def t_pcrun_bootstrap():
    import hashlib
    import os
    from xlly_harness.tools import pc_bootstrap as B
    from xlly_harness.tools import load_builtin, registry
    from xlly_harness.tools.registry import result_ok
    load_builtin()

    for t in ("pcrun_prepare", "pcrun_serve", "pcrun_stop_serve",
              "pcrun_ping", "pcrun_exec", "pcrun_ls", "pcrun_get",
              "pcrun_put", "pcrun_howto"):
        assert t in registry.TOOL_MAP, f"引导工具未注册：{t}"

    ps = B.HELPER_PS
    assert len(ps) > 3000, f"helper 过短：{len(ps)}"

    # 必须是纯 ASCII：Windows 可能是 GBK 代码页，非 ASCII 的 .ps1
    # 会被错误解码，甚至吃掉换行（本会话踩过这个坑）
    bad = [i for i, c in enumerate(ps) if ord(c) > 127]
    assert not bad, (f"helper 含非 ASCII 字符（首个位置 {bad[0]}）。"
                     f"Windows 上会乱码/串行，必须全 ASCII。")

    # 关键端点必须都在
    for ep in ("/ping", "/exec", "/ls", "/get", "/put"):
        assert ep in ps, f"helper 缺端点 {ep}"
    # token 鉴权 + 不泄漏：裸 ping 只能回 auth=false
    assert "bad token" in ps and "auth = $false" in ps, "helper 鉴权逻辑缺失"
    # 中文乱码修复必须保留（UTF-8 BOM + 双侧编码对齐）
    assert "UTF8Encoding($true)" in ps, "缺 UTF-8 BOM 写入（中文会乱码）"
    assert "Console]::OutputEncoding" in ps, "缺输出编码对齐"
    # 退出码必须是 int（曾是字符串 "0"，导致成功被误报非零退出）
    assert "[int]$code" in ps or "[int]$r.code" in ps, "退出码未转 int"

    # 写出到磁盘的内容必须与常量逐字节一致（防止 PC 拿到不一致的脚本）
    B._save_state(B._load_state())          # 确保目录存在
    ok, out = True, ""
    try:
        import tempfile
        d = tempfile.mkdtemp(prefix="bootchk-")
        p = os.path.join(d, B.HELPER_NAME)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(ps)
        disk = open(p, "rb").read()
        assert disk == ps.encode("utf-8"), "落盘内容与常量不一致"
        shutil_rm = __import__("shutil")
        shutil_rm.rmtree(d, ignore_errors=True)
    except OSError as e:
        out = str(e)

    # 不可达主机必须给可照做的错误，不能抛异常
    # [2026-11-14] 目标从 192.0.2.1:8787（黑洞，等超时 10s）换成自占的拒绝端口。
    with _refused_target() as (_h, _p):
        badr = str(registry.execute("pcrun_ping", {"host": _h, "port": _p}))
    assert not result_ok(badr), "不可达主机竟然算成功"
    assert "连不上" in badr, f"错误不可照做：{badr[:150]}"

    # howto 必须讲清"电脑侧要先跑一次 helper"这个引导前提
    how = str(registry.execute("pcrun_howto", {}))
    for key in ("PowerShell", "USB 网络共享", "pcrun_prepare", "401"):
        assert key in how, f"howto 缺 {key}"
    _ok(f"helper {len(ps)}B 纯ASCII，磁盘一致，9 工具就绪 "
        f"(sha {hashlib.sha256(ps.encode()).hexdigest()[:12]})")
    return True


# ── 27. 厂商目录 + 按厂商凭据 ───────────────────
@case("小米 MiMo 在目录里且按厂商凭据可来回切换")
def t_provider_creds():
    import json
    import os
    import shutil
    import tempfile

    # 1) 厂商目录：xiaomi 必须是一等公民，且有真实 base_url
    from xlly_harness import models_catalog as mc
    info = mc.provider_info("xiaomi")
    assert info and info.get("base_url") == "https://api.xiaomimimo.com/v1", \
        f"xiaomi 厂商未注册或 base_url 错：{info}"

    # 2) 型号 id 必须与官方 GET /models 一致，且 name->id 反查可用
    #    （反查断了就会把显示名发出去，接口直接 404）
    want = {
        "mimo-v2.6-pro": "MiMo V2.6 Pro",
        "mimo-v2.6-flash": "MiMo V2.6 Flash",
        "mimo-v2.6-pro-ultraspeed": "MiMo V2.6 Pro UltraSpeed",
        "mimo-v2.5-pro": "MiMo V2.5 Pro",
        "mimo-v2.5": "MiMo V2.5",
    }
    got = {e.id: e.name for e in mc.all_models("xiaomi")}
    for mid, nm in want.items():
        assert got.get(mid) == nm, f"型号 {mid} 缺或名字不对：{got.get(mid)}"
    pairs = dict(mc.id_name_pairs())
    for mid, nm in want.items():
        assert pairs.get(mid) == nm, f"name->id 反查断了：{mid} -> {pairs.get(mid)}"

    # 3) 按厂商凭据：隔离测试，绝不碰真实配置
    from xlly_harness import config_loader as CL
    real_cfg, real_sec = CL.CONFIG_PATH, CL.SECRETS_PATH
    tmp = tempfile.mkdtemp(prefix="provcred-")
    CL.CONFIG_PATH = os.path.join(tmp, "config.toml")
    CL.SECRETS_PATH = os.path.join(tmp, "secrets.toml")
    try:
        assert CL.remember_provider_creds(
            "xiaomi", api_key="sk-XIAOMI-TEST-KEY-0001",
            base_url="https://api.xiaomimimo.com/v1")
        assert CL.remember_provider_creds(
            "deepseek", api_key="sk-DEEPSEEK-TEST-KEY-0002",
            base_url="https://api.deepseek.com/v1")

        k, u = CL.recall_provider_creds("xiaomi")
        assert k == "sk-XIAOMI-TEST-KEY-0001", f"回读失败：{k}"
        assert u == "https://api.xiaomimimo.com/v1"

        # 空值不能抹掉已存的 key（否则切一次就丢一次）
        CL.remember_provider_creds("xiaomi", api_key="", base_url="")
        assert CL.recall_provider_creds("xiaomi")[0] == "sk-XIAOMI-TEST-KEY-0001", \
            "空写入把 key 抹掉了"

        # 嵌套的按厂商 key 必须被脱敏，不能从 redact() 漏出去
        s = json.dumps(CL.redact(CL.load()), ensure_ascii=False)
        assert "XIAOMI-TEST-KEY" not in s, "redact 漏了 providers.*.api_key"
        assert "DEEPSEEK-TEST-KEY" not in s, "redact 漏了 providers.*.api_key"
        # 但两把都要还在（脱敏只影响输出副本）
        assert CL.recall_provider_creds("deepseek")[0] == "sk-DEEPSEEK-TEST-KEY-0002"

        assert CL.recall_provider_creds("不存在") == ("", ""), "未知厂商应返回空"
        assert CL.remember_provider_creds("") is False, "空厂商名应失败"

        # 按厂商 key 必须落到 secrets.toml，而不是明文留在 config.toml
        # （config.toml 权限是默认的，secrets.toml 才设 600）
        CL.save(CL.load())
        raw_cfg = open(CL.CONFIG_PATH, encoding="utf-8", errors="ignore").read()
        raw_sec = open(CL.SECRETS_PATH, encoding="utf-8", errors="ignore").read()
        assert "XIAOMI-TEST-KEY" not in raw_cfg, "config.toml 里留了明文小米 key"
        assert "DEEPSEEK-TEST-KEY" not in raw_cfg, "config.toml 里留了明文 DeepSeek key"
        assert "XIAOMI-TEST-KEY" in raw_sec, "secrets.toml 里没有小米 key"
        # [2026-10-04] Windows 的 os.chmod 只有只读位，POSIX 600 语义不存在
        # （那边靠 NTFS ACL 保护），所以这条断言按平台放行。
        if os.name != "nt":
            mode = os.stat(CL.SECRETS_PATH).st_mode & 0o777
            assert mode == 0o600, f"secrets.toml 权限应为 600，实际 {oct(mode)}"
        # 但 load() 仍然要能读到（不然切换后直接 401）
        assert CL.recall_provider_creds("xiaomi")[0] == "sk-XIAOMI-TEST-KEY-0001"
    finally:
        CL.CONFIG_PATH, CL.SECRETS_PATH = real_cfg, real_sec
        shutil.rmtree(tmp, ignore_errors=True)

    _ok(f"xiaomi 已注册 + {len(want)} 个型号 id 正确 + 凭据记忆/脱敏/空值保护通过")
    return True


# ── 28. 设置菜单真的接进了 REPL + 厂商表统一 ──────
@case("设置菜单已接入 REPL 且厂商表单一来源")
def t_settings_menu():
    import re as _re

    # 1) REPL 必须真的处理这些命令。历史上 help_text 一直写着
    #    /setup /models /config /test，但 repl 从没实现过（commands.py 有
    #    一份实现却全项目无人调用），敲了等于没反应。
    # [2026-10-01 P1] 原来只读 repl.py；这些命令已随 _slash 拆到
    # slash_commands.py，死盯单文件会让检查静默失效，改为扫整个 cli 目录。
    # [P0-6 2026-11-13 修·扫描面漏子目录] `os.listdir` 只扫了 `cli/*.py` 一层，
    #    而 /preset 的实现在 `cli/slash/settings.py`（`_slash_setup_cmds`，
    #    由 `slash_commands.py` 第 226 行调用）——命令真的可用，是扫描面看不见它。
    #    改 `os.walk` 与上面那句「扫整个 cli 目录」的原意对齐；产品代码未动。
    import os as _os
    _cli = "xlly_harness/cli"
    _py = []
    for _root, _dirs, _files in _os.walk(_cli):
        _py.extend(_os.path.join(_root, _f) for _f in sorted(_files)
                   if _f.endswith(".py"))
    src = "\n".join(open(_p, encoding="utf-8").read() for _p in sorted(_py))
    for cmd in ('"/setup"', '"/models"', '"/config"', '"/test"', '"/preset"'):
        assert cmd in src, f"CLI 没有处理 {cmd}（help 里却写了）"

    # 2) 厂商表必须单一来源：菜单用的 keys.PROVIDERS 要和目录一致，
    #    否则选某厂商会填出空 base_url（小米曾经就是空的）
    from xlly_harness import keys
    from xlly_harness import models_catalog as mc
    # custom 是占位项，不是真厂商：目录里有、选择列表里刻意排除，
    # 所以比较时要把它剔掉
    cat = {pk for pk, _l, _b, _h in mc.list_providers()} - {"custom"}
    kk = {pk for pk, _lbl in keys.list_providers()}
    assert kk == cat, f"两份厂商表不一致：keys-catalog={kk - cat} catalog-keys={cat - kk}"
    for pk in sorted(cat):
        p = keys.get_provider(pk)
        assert p.get("base_url"), f"{pk} 的 base_url 是空的（菜单会配出坏端点）"
        assert p.get("model"), f"{pk} 没有默认模型"
    # 小米必须是对的端点（曾被 fallback 成空）
    assert keys.get_provider("xiaomi")["base_url"] == "https://api.xiaomimimo.com/v1"

    # 3) 省 token 的预设必须真的调了 context_tool_chars ——
    #    这是 token 大头，不设它"省 token"就是空话
    from xlly_harness import config_loader as CL
    _eco = CL.PRESET_ALIAS.get("economy", "economy")
    eco = (CL.PRESETS.get(_eco) or {}).get("agent") or {}
    assert "context_tool_chars" in eco, "economy 预设没有 context_tool_chars，省不了 token"
    assert int(eco["context_tool_chars"]) < 3000, "economy 的工具输出上限不够小"

    # 4) 菜单里的浏览/切换函数必须能跑（本地，不调模型）
    import contextlib
    import io
    from xlly_harness.cli import models_cmd, setup as st
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        models_cmd.handle("providers", "")
        st._show_catalog("xiaomi")
    out = buf.getvalue()
    assert "小米 MiMo" in out, "厂商列表没显示小米"
    assert "MiMo V2.6" in out, "模型目录没显示 MiMo 型号"
    # 上下文显示：厂商写 1M 就是十进制 1000000，直接 //1024 会显示成 976k
    assert mc.fmt_ctx(1000000) == "1M", f"1M 显示错：{mc.fmt_ctx(1000000)}"
    assert mc.fmt_ctx(1048576) == "1M", f"1048576 显示错：{mc.fmt_ctx(1048576)}"
    assert mc.fmt_ctx(0) == "?", "0 应显示为 ?"
    assert mc.fmt_ctx(131072) == "128k", f"128k 显示错：{mc.fmt_ctx(131072)}"

    # 联网快照里的条目必须带来源时效，且未收录的厂商要明说
    meta = mc.catalog_meta()
    assert meta.get("researched_at"), "目录快照缺 researched_at"
    assert "groq" in (meta.get("not_included") or {}), \
        "groq 没核对上却没说，等于静默缺失"
    alln = len(mc.builtin_models())
    assert alln >= 40, f"模型目录条目太少：{alln}"
    _ok(f"{len(cat)} 个厂商表已统一；REPL 命令已接入；"
        f"{alln} 个模型；economy 预设含工具输出上限")
    return True


# ── 30. 思考模式 reasoning_content 必须回传 ───────
@case("带 tool_calls 的 reasoning_content 不被剥掉")
def t_reasoning_passthrough():
    from xlly_harness.llm.client import _sanitize_messages
    from xlly_harness.agent import context as ctx

    # 这是真实线上崩溃的复现：用过工具之后下一轮必现
    #   HTTP 400: The `reasoning_content` in the thinking mode must be
    #             passed back to the API.
    msgs = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
        {"role": "assistant", "content": "", "reasoning_content": "R1",
         "tool_calls": [{"id": "1", "function": {"name": "f"}}]},
        {"role": "tool", "tool_call_id": "1", "content": "out"},
        {"role": "assistant", "content": "final", "reasoning_content": "R2"},
    ]
    out = _sanitize_messages(msgs)
    assert out[2].get("reasoning_content") == "R1", \
        "带 tool_calls 的 assistant 丢了 reasoning_content -> 下一轮必 400"
    assert out[4].get("reasoning_content") == "R2", "最后一条应保留"

    # 普通历史 assistant 仍应清掉（省 token）
    msgs2 = [
        {"role": "assistant", "content": "old", "reasoning_content": "OLD"},
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "new", "reasoning_content": "NEW"},
    ]
    o2 = _sanitize_messages(msgs2)
    assert o2[0].get("reasoning_content") is None, "普通历史 assistant 应被清掉"
    assert o2[2].get("reasoning_content") == "NEW", "最后一条应保留"

    # 上下文治理那条路径也不能剥掉带 tool_calls 的
    hist = [dict(m) for m in msgs]
    ctx.clean(hist, protect_recent=0)
    kept = [m for m in hist
            if isinstance(m, dict) and m.get("tool_calls")
            and m.get("reasoning_content")]
    assert kept, "context.clean 把带 tool_calls 的 reasoning_content 剥掉了 -> 会 400"
    _ok("client/_sanitize + context.clean 两条路径都保留工具轮的 reasoning_content")
    return True


# ── 31. 提示词优化标记检测（?? 触发）─────────────
@case("提示词优化标记：末尾 ?? / ？？ 触发，命令与普通文本不受影响")
def t_opt_marker():
    from xlly_harness.cli.repl import _split_opt_marker
    from xlly_harness.llm import client as _llm

    # 基本触发：半角
    hit, core = _split_opt_marker("帮我写个爬虫??")
    assert hit and core == "帮我写个爬虫", f"半角 ?? 未触发或剥错：{hit}, {core!r}"
    # 全角？？
    hit, core = _split_opt_marker("帮我写个爬虫？？")
    assert hit and core == "帮我写个爬虫", f"全角 ？？ 未触发：{hit}, {core!r}"
    # 尾随空白 + 标记
    hit, core = _split_opt_marker("  解释量子纠缠??   ")
    assert hit and core == "解释量子纠缠", f"尾随空白处理错：{hit}, {core!r}"
    # 多行文本末尾标记
    hit, core = _split_opt_marker("第一行\n第二行？？")
    assert hit and core == "第一行\n第二行", f"多行未触发：{hit}, {core!r}"
    # 只有标记、无正文：不触发
    hit, core = _split_opt_marker("??")
    assert not hit, "纯 ?? 不应触发（无内容可优化）"
    # 单个问号是正常标点：不触发
    hit, core = _split_opt_marker("这是什么?")
    assert not hit, "单个 ? 误触发"
    # 无标记：原文原样返回
    hit, core = _split_opt_marker("普通消息")
    assert not hit and core == "普通消息", "无标记却改动原文"
    # 中间的 ?? 不受影响（只在末尾才触发）
    hit, core = _split_opt_marker("a??b")
    assert not hit, "中间 ?? 误触发"

    # 优化函数与提示词模板就位（真实 LLM 调用不在测试里做，避免花钱）
    assert callable(_llm.optimize_prompt), "optimize_prompt 未注册"
    assert "提示词" in _llm._OPTIMIZE_SYS, "优化 system prompt 缺失"
    _ok("半角/全角/空白/多行/空内容/单问号/中间标记 七种边界全符合预期")
    return True


class _CaseTimeout(Exception):
    """单个用例超过配额时由 SIGALRM 抛出，用于中断卡死的用例。"""


def _on_case_timeout(signum, frame):
    raise _CaseTimeout()


def _set_case_timeout(secs):
    """给当前用例装单例超时，返回清理函数。

    **调用方必须自己判断护栏是否真的存在**：本函数在 Windows 上恒返回
    `lambda: None`（空清理函数）——不抛异常、不打日志、没有任何效果。所以
    「装了单例超时」不等于「单例超时生效」。`main()` 的收尾打印据此按平台
    分开表述，不再把 40 秒当成已生效的上限展示。

    [2026-10-02 跨平台修复] SIGALRM 是 Unix 专有信号，Windows 上
    `signal.SIGALRM` 属性根本不存在。原代码在循环里无条件调用
    signal.signal(signal.SIGALRM, ...)，于是 Windows 上每个用例都
    以 AttributeError 收场——实测 31 个用例 0 通过，看起来像“全线崩了”，
    其实只是超时机制不可用。

    无 SIGALRM 时退化为「不设单例超时」：总预算检查在循环里，
    仍能防止某个用例把整个测试拖死，只是粒度粗一点——且它只在**用例之间**
    检查，单个用例卡死时连总预算也拦不住（详见文件头「单例 40 秒护栏」一节）。
    """
    if not hasattr(signal, "SIGALRM"):
        return lambda: None
    try:
        signal.signal(signal.SIGALRM, _on_case_timeout)
        signal.setitimer(signal.ITIMER_REAL, secs)
    except Exception:
        return lambda: None

    def _clear():
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
        except Exception:
            pass
    return _clear


def main():
    print("XLLY 行为测试（断言功能真的发生）")
    print("=" * 56)
    passed = failed = 0
    # [2026-10-01 遗留修复] 总耗时上限与单例上限：
    # 此前没有时限，某个用例卡住就把 run_tests.sh / CI 一起拖死
    # （实测 behavior_test 曾卡在 100s+ 不返回）。
    total_budget = float(os.environ.get("BEHAVIOR_TIMEOUT", "180"))
    per_case = float(os.environ.get("BEHAVIOR_CASE_TIMEOUT", "40"))
    # [2026-11-14] 单例护栏是否真的装上了，取决于平台：Windows 没有 SIGALRM，
    # `_set_case_timeout` 恒返回空清理函数。这里据此决定收尾怎么打印，
    # 免得把 40 秒当成已生效的上限展示（那是「有函数、无效果」）。
    case_guard_on = hasattr(signal, "SIGALRM")
    t_start = time.time()
    timed_out = False
    for name, fn in _results:
        used = time.time() - t_start
        if used > total_budget:
            timed_out = True
            failed += 1
            print(f"\n[{name}]")
            _fail("[超时] 已跑 %.0fs > %.0fs，剩余用例跳过" % (used, total_budget))
            break
        print(f"\n[{name}]")
        _tclear = _set_case_timeout(per_case)
        try:
            r = fn()
            passed += 1 if r else 0
            failed += 0 if r else 1
        except _CaseTimeout:
            failed += 1
            _fail("[超时] 单个用例超过 %.0fs 被中断" % per_case)
        except Exception as e:
            failed += 1
            _fail(f"用例抛出异常：{type(e).__name__}: {e}")
            if VERBOSE:
                traceback.print_exc()
        finally:
            _tclear()
    total = passed + failed
    used = time.time() - t_start
    print("\n" + "=" * 56)
    print(f"结果：{passed}/{total} 通过" + (f"，{failed} 失败" if failed else "，全部通过"))
    if timed_out:
        print("[超时] 已跑 %.0fs > %.0fs" % (used, total_budget))
    print("总耗时：%.0fs（总上限 %.0fs）" % (used, total_budget))
    if case_guard_on:
        print("单例上限 %.0fs（signal.SIGALRM 可用，已生效）" % per_case)
    else:
        print("单例护栏在 Windows 上不可用（signal.SIGALRM 不存在），"
              "仅总预算 %.0fs 生效" % total_budget)
    print("=" * 56)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
