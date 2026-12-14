"""行为级自检：验证各子系统"真的能干活"，而不只是"能 import"。

为什么需要这个：
    这个项目历史上的缺陷几乎全是**静默 no-op**——进程正常跑、日志正常写，
    但功能根本没发生。实测过的例子：
      * PERMISSION_AUTO 缺 global -> 自动审批配置全部被丢弃，无任何报错
      * 17 个工具注册了却从未发给模型
      * 上下文占用率分母算错 -> 压缩永不触发
      * 162 个工具的成功被记成失败
    这些都能通过 "import 成功" 的检查。只有真的去用一次、验证副作用才能发现。

设计原则：
    * 只做真实操作 + 验证副作用，不 mock。
    * 绝不留垃圾：每条检查自建自清。
    * 任何一条抛异常都不影响其他条，失败进列表。
    * 快：整体应在数百毫秒内（self_edit_file 每次改动后都会跑）。
"""
import os
import subprocess
import sys

from .quiet import note as _qnote


def _ok(name, detail="", fix=""):
    return {"name": name, "ok": True, "detail": detail, "fix": fix}


def _bad(name, detail="", fix=""):
    """fix: 一句能照着做的修法。检查说"哪里坏了"没用，得说"怎么修"。"""
    return {"name": name, "ok": False, "detail": detail, "fix": fix}


# 每项检查失败时的可操作修法。集中放这里，避免在 20 多个 return 里散落。
FIXES = {
    "工具注册表": "跑 load_builtin() 看 failed 字典；全开模式下若数量不符，"
                  "调 unlock_all_tools 重置开关（_UNLOCK_ALL 是持久化的）",
    "记忆库": "检查数据根下的 memory.db 是否可写；storage/memory.py 的 init 是否被调用",
    "事件总线": "检查 events/bus.py 的 _BUS 单例与 subscribe/publish 匹配逻辑",
    "定时任务解析": "检查 scheduler/nlp.py 的 parse_when 是否被改动",
    "跨设备就绪": "① 工作区根放 xlly.md（规则随设备走：scripts/xlly_adb_sync.py "
                  "--both --go）；② 装 platform-tools 并设 ADB；③ 插上设备后用 "
                  "--list-rules 离线预演、--both --go 真同步",
    "配置生效": "确认 config.py 的 apply() 里该键有 global 声明并被赋值",
    "成本决策页": "python scripts/xlly_cost_digest.py（从实测重新生成，别手改）"
                "（PERMISSION_AUTO 就曾因缺 global 静默失效）",
    "上下文计量": "检查 agent/context.py 的 fixed_overhead_chars() 能否拿到"
                  "system prompt 与 get_tools() 的结果",
    "模型出口": "检查 config.API_KEY / BASE_URL / MODEL；secrets.toml 是否被误清空",
    "能力模块": "装可选依赖：pip install pypdf（pdf）；vision 需要 PIL/tesseract",
    "备份目录": "调 self_prune_backups(dry_run=false) 清理；它会保留语义标签与手动快照",
    "用量监控": "调大 context_max_chars，或让它自然压缩（超占用阈值会自动压）；"
                "全开模式下工具 schema 固定占约 1.8 万 token，属已知代价",
    "效率监控": "命中率低 -> 检查是否有每轮变动的东西混进请求前缀"
                "（工具 schema 顺序、系统提示、时间戳）；"
                "产出:输入比过高 -> 减少步数、收紧工具输出、允许上下文压缩",
    "缓存复用": "命中率低于 DSH 基线（98.9%）时的排查顺序："
                "① hotload 是否每轮增删工具（会让整个前缀失效）；"
                "② system prompt 里是否混入时间戳/可变状态；"
                "③ messages 开头是否被改写而不是纯追加。",
    "静默异常审计": "置 XLLY_DEBUG=1 后重跑，看数据根下的 logs/swallowed.log（真实路径见自检项）",
}



# ── 各子系统行为检查 ─────────────────────────────

def _check_registry():
    """工具注册表：数量合理，schema 与实现能对上，且确实会发给模型。

    「注册了但发不出去」是本项目实测过的真实缺陷（注册 225、实发 208，
    17 个能力模块工具永久锁死）。这里把它变成一条会失败的断言。
    """
    from .tools import registry
    n_impl = len(registry.TOOL_MAP)
    n_schema = len(registry.TOOLS)
    if n_impl == 0:
        return _bad("工具注册表", "TOOL_MAP 为空，load_builtin 没跑或全失败")
    if n_impl != n_schema:
        return _bad("工具注册表",
                    f"实现 {n_impl} 个但 schema {n_schema} 个，二者应一一对应")
    sent = len(registry.get_tools())
    if sent == 0:
        return _bad("工具注册表", "get_tools() 返回空，模型将无工具可用")

    all_names = set(registry.TOOL_MAP)
    sent_names = {t["function"]["name"] for t in registry.get_tools()}
    mode = "全开" if registry.is_unlock_all() else "按需"
    # 平台滤镜不算缺失：[2026-10-11] 本机（Windows）此前一直报 wake_termux_api
    # "没发出"，可它是 Termux 专属、get_tools() 本就该过滤 —— 假失败会被 daemon
    # 巡检通知给用户，也会让双机对比误报"结论不同"。
    def _platform_blocked(names):
        try:
            return sorted(n for n in names if not registry._platform_ok(n))
        except Exception:                                        # noqa: BLE001
            return []

    blocked = _platform_blocked(all_names - sent_names)
    # [2026-11-05] 措辞修正：这 69 个不是「核心工具」，是 Android/Linux/macOS
    # 专属工具被本机平台挡下。原文案会让人以为核心集里丢了 69 个。
    blocked_note = ("；另有 %d 个平台专属工具被本机挡下：%s"
                    % (len(blocked), ", ".join(blocked[:4]))) if blocked else ""

    if registry.is_unlock_all():
        # [2026-10 修·误报] schema 精简（agent.tool_schema_lean=True）会**主动**把
        # 非核心工具的 schema 裁掉 —— 那是省 token 的设计，不是"注册了发不出去"的
        # 真实缺陷。以前不区分，开了 lean 之后每次自检都误报「全开模式却有 247 个
        # 工具没发出」（实测）。此时口径改成"核心必须齐 + 如实报出按需数量"。
        try:
            _lean_on = bool(registry.lean_enabled())
        except Exception:                                        # noqa: BLE001
            _lean_on = False
        if _lean_on:
            # [2026-11-05] 基准从静态 CORE_TOOLS 改成 _core_tools()：简易模式下
            # 真实核心只有 7 个，拿 33 个常量对账必然误报「核心没发出」。
            missing_core = sorted(n for n in (registry._core_tools() - sent_names)
                                  if n not in set(blocked))
            if missing_core:
                return _bad("工具注册表",
                            f"核心工具有 {len(missing_core)} 个没发出："
                            f"{', '.join(missing_core[:8])}")
            on_demand = len(all_names - sent_names - set(blocked))
            return _ok("工具注册表",
                       f"{n_impl} 个已注册 / {sent} 个本次发出（{mode}模式 + "
                       f"schema精简，{on_demand} 个按需解锁），"
                       f"schema 与实现一致{blocked_note}")
        # 全开模式下必须一个不漏
        missing = sorted(n for n in (all_names - sent_names)
                         if n not in set(blocked))
        if missing:
            return _bad("工具注册表",
                        f"全开模式却有 {len(missing)} 个工具没发出："
                        f"{', '.join(missing[:8])}"
                        + ("…" if len(missing) > 8 else ""))
        return _ok("工具注册表",
                   f"{n_impl} 个已注册 / {sent} 个全部发出（{mode}模式），"
                   f"schema 与实现一致{blocked_note}")
    # 按需模式：核心必须齐全，并如实报出被锁数量
    # [2026-11-05] 同 lean 分支：基准用 _core_tools()（简易模式只 7 个）。
    missing_core = sorted(n for n in (registry._core_tools() - sent_names)
                          if n not in set(blocked))
    if missing_core:
        return _bad("工具注册表",
                    f"核心工具有 {len(missing_core)} 个没发出："
                    f"{', '.join(missing_core[:8])}")
    locked = len(all_names - sent_names)
    return _ok("工具注册表",
               f"{n_impl} 个已注册 / {sent} 个本次可选（{mode}模式，"
               f"{locked} 个待解锁），schema 与实现一致{blocked_note}")


def _check_memory():
    """记忆库：写进去要能读出来（真的落盘 + 真的检索）。"""
    from .storage import memory
    memory.init()
    key = "selfcheck-probe-64738"
    val = "probe-value-11235"
    memory.set_(key, val)
    found = str(memory.search(key))
    if val not in found and key not in found:
        return _bad("记忆库", f"写入后检索不到（返回 {found[:120]}）")
    try:
        memory.delete(key)
    except Exception:
        _qnote(sys.exc_info()[1], "health.py:64")
        pass
    return _ok("记忆库", "写入->检索->删除 全链路可用")


def _check_events():
    """事件总线：真的能投递到订阅者。

    注意 events/__init__.py 里 `from .bus import bus, ...` 会把包属性 `bus`
    重绑成那个函数，所以这里必须显式 import 子模块。
    """
    from .events import bus as bus_fn
    from .events.bus import Event
    b = bus_fn()
    topic = "selfcheck.probe"
    q = b.subscribe(topic)
    try:
        matched = b.publish(Event(topic, {"v": 1}, "selfcheck"))
        try:
            got = q.get_nowait()
        except Exception:
            got = None
        if got is None:
            return _bad("事件总线",
                        f"publish 返回 {matched}，但订阅队列没收到事件")
        return _ok("事件总线", f"投递成功，matched={matched}")
    finally:
        b.unsubscribe(q)


def _check_scheduler():
    """定时任务：中文时间解析要真能出结果。"""
    from .scheduler import nlp
    cases = ["每天9点", "每5分钟", "明天下午3点"]
    got = 0
    for c in cases:
        try:
            if nlp.parse_when(c):
                got += 1
        except Exception:
            _qnote(sys.exc_info()[1], "health.py:106")
            pass
    if got == 0:
        return _bad("定时任务解析", f"{len(cases)} 个常见中文时间全部解析失败")
    return _ok("定时任务解析", f"{got}/{len(cases)} 个常见中文时间解析成功")


def _check_config_roundtrip():
    """配置：加载后能被 apply 真正吸收（防再出现"声明了但不生效"）。"""
    from . import config as cfgmod, config_loader
    cfg = config_loader.load()
    cfgmod.apply(cfg)
    after = getattr(cfgmod, "MODEL_TEMPERATURE", None)
    want = float((cfg.get("model_params") or {}).get("temperature", 0.3))
    if after is None or abs(float(after) - want) > 1e-9:
        return _bad("配置生效",
                    f"config.toml 写 temperature={want}，"
                    f"apply() 后 MODEL_TEMPERATURE={after}（没吸收）")
    pa = getattr(cfgmod, "PERMISSION_AUTO", None)
    if not isinstance(pa, dict) or "max_risk" not in pa:
        return _bad("配置生效", f"PERMISSION_AUTO 异常：{pa!r}")
    return _ok("配置生效",
               f"temperature={after} 已吸收；PERMISSION_AUTO 含 {len(pa)} 项")


def _check_context_accounting():
    """上下文计量：固定开销必须 > 0（否则占用率又被低估）。"""
    from .agent import context as ctx
    ctx.reset_fixed_cache()
    fx = ctx.fixed_overhead_chars()
    if fx["chars"] <= 0:
        return _bad("上下文计量", "固定开销算成 0，占用率会失真")
    if fx["prompt"] <= 0:
        return _bad("上下文计量", "system prompt 长度算成 0")
    if fx["tools"] <= 0:
        return _bad("上下文计量", "工具 schema 长度算成 0（get_tools 可能为空）")
    ratio = ctx._ratio([]) * 100
    return _ok("上下文计量",
               f"固定开销 {fx['chars']:,} 字符"
               f"（prompt {fx['prompt']:,} + 工具 {fx['tools']:,}），"
               f"空历史占用 {ratio:.1f}%")


def _check_llm_client():
    """LLM 出口：配置齐备、能构造请求端点。"""
    from .llm import client
    from . import config
    if not getattr(config, "API_KEY", ""):
        return _bad("模型出口", "API_KEY 为空，无法发请求")
    if not getattr(config, "BASE_URL", ""):
        return _bad("模型出口", "BASE_URL 为空")
    if not getattr(config, "MODEL", ""):
        return _bad("模型出口", "MODEL 为空")
    ep = client._endpoint()          # 只构造，不真发请求（自检不该花钱）
    if not ep:
        return _bad("模型出口", "_endpoint() 返回空")
    return _ok("模型出口", f"{config.MODEL} @ {ep}")


def _check_capabilities():
    """能力模块（tasks/pdf/vision）是否真的注册上了工具。"""
    from . import capabilities
    h = capabilities.health_all()
    if not h:
        return _bad("能力模块", "health_all() 返回空")
    ready = [k for k, v in h.items() if isinstance(v, dict) and v.get("ready")]
    detail = ", ".join(
        f"{k}={'ok' if isinstance(v, dict) and v.get('ready') else 'no'}"
        for k, v in h.items())
    return _ok("能力模块", f"{len(ready)}/{len(h)} 就绪：{detail}")


def _check_optional_deps():
    """可选依赖（去自研轮子的库）状态。

    缺库**不是故障** —— 本盘的设计就是「有库走库、无库走标准库老路」，
    所以永不报 `_bad`；但必须把「缺了什么、缺了以后少什么能力」讲清楚，
    否则换机后能力悄悄变弱，用户只会觉得"怎么不好用了"。
    """
    from . import optional_deps
    st = optional_deps.status()
    ready = [n for n, v in st.items() if v.get("available")]
    head = "%d/%d 可用" % (len(ready), len(st))
    if optional_deps.disabled():
        head += "（%s=1 已强制关闭）" % optional_deps.ENV_DISABLE
    # 只对"关键三件"给出降级说明，其余库不往 doctor 里灌噪声
    core = ("cryptography", "prompt_toolkit", "httpx")
    lacking = [n for n in core if not optional_deps.available(n)]
    if not lacking:
        return _ok("可选依赖", head + "；关键三件齐全（加密/行编辑/HTTP）")
    detail = "；".join(optional_deps.explain(n) for n in lacking)
    return _ok("可选依赖", head + "；降级中：" + detail)


def _check_backups():
    """备份目录健康：条目/体积不应无限膨胀（实测曾累积到 373 条目/740MB）。"""
    from .tools.self_upgrade import backup_usage, BACKUP_DIR
    u = backup_usage()
    mb = u["bytes"] / 1048576.0
    n = u["entries"]
    if n == 0:
        return _bad("备份目录", f"{BACKUP_DIR} 下没有任何备份（回滚点缺失）")
    if n > 200 or mb > 800:
        return _bad("备份目录",
                    f"{n} 条目 / {mb:.0f}MB，已明显膨胀——"
                    f"调 self_prune_backups 清理（auto-edit 类只留最近几份）")
    return _ok("备份目录", f"{n} 条目 / {mb:.1f}MB")


def _check_token_budget():
    """效率监控：真正决定成本的是"全价读取"量，不是 prompt 总量。

    缓存命中的 token 按 DeepSeek 定价约为未命中的 1/10。所以平均
    prompt 74,342 token 听起来吓人，实际全价部分只有约 7,451。
    这里报三件事：命中率、每次调用的全价读取、以及产出/输入比。
    """
    from .storage import token_stats
    try:
        d = token_stats.get()
    except Exception as e:
        return _bad("效率监控", f"读不到 token_stats：{type(e).__name__}: {e}")
    tot = (d or {}).get("total") or {}
    calls = tot.get("calls") or 0
    prompt = tot.get("prompt") or 0
    hit = tot.get("cache_hit") or 0
    miss = tot.get("cache_miss") or 0
    comp = tot.get("completion") or 0
    if calls < 20:
        return _ok("效率监控", f"样本太少（{calls} 次调用），暂不判断")

    hit_rate = hit / max(1, hit + miss) * 100
    avg_prompt = prompt / calls
    avg_miss = miss / calls
    # 有效输入 = 全价 miss + 命中按 1/10 折算
    eff = miss + hit / 10.0
    ratio = eff / max(1, comp)

    mode = "全开" if _unlock_all() else "按需"
    detail = (f"命中率 {hit_rate:.0f}%，每次调用读入 {avg_prompt:,.0f} token"
              f"（全价 {avg_miss:,.0f}），产出:输入 = 1:{ratio:.1f}（{mode}模式）")

    # 命中率跌破 80% 说明前缀不稳（工具 schema/系统提示每轮在变）——最贵的故障
    if hit_rate < 80 and (hit + miss) > 1000:
        return _bad("效率监控",
                    f"{detail} —— 命中率过低，说明请求前缀不稳定"
                    f"（工具 schema 或系统提示每轮变化），每次都在重付全价")
    if ratio > 40:
        return _bad("效率监控",
                    f"{detail} —— 每产出 1 token 要吃进 {ratio:.0f} token 输入，"
                    f"排查上下文治理与工具输出体积")
    return _ok("效率监控", detail)



def _check_swallow_audit():
    """静默异常：确认审计开关状态可见，并**报出真实路径**。

    全项目 400+ 处已埋 quiet.note；默认静默（不拖慢热路径），
    置 XLLY_DEBUG=1 后异常会写 `quiet.log_path()`。

    [2026-10-16 修] 原来这里（与上面 HINTS）写死成用户主目录下的那个路径，
    而真实路径是**数据根**——U 盘布局下是 `<XLLY_DATA>/logs/swallowed.log`。
    用户照医生的话去主目录找，找不到只会以为"审计坏了"。
    现在一律问 `quiet.log_path()`，路径**只有一个事实源**。
    """
    try:
        from . import quiet as _q
        p = _q.log_path()
    except Exception:                                           # noqa: BLE001
        p = "(取不到路径)"
    if os.environ.get("XLLY_DEBUG", "") in ("1", "true", "True"):
        return _ok("静默异常审计", "XLLY_DEBUG=1，被吞异常会写 %s" % p)
    return _ok("静默异常审计",
               "默认静默；置 XLLY_DEBUG=1 可审计（会写 %s）" % p)


def _check_cache_reuse():
    """缓存复用检查：全价重读量才是钱，命中率是它的影子。

    [2026-09-30] 优先用**最近窗口**而不是累计总量。原因：总量含历史，
    会把新改善淹没——实测修好前缀稳定性后新增段命中率 97.76%，
    但总量口径仍是 90.2%，导致这条自检永远是假阴性。

    [2026-09-30 再修] 窗口必须有**最小样本量**才算数。窗口刚上线时只有
    2 条记录（还都是切到新端点后的首次调用，必然 0 命中），结果这条自检
    报"命中率 0.0%"——又是一个假阴性，只不过方向反了。
    样本不够就回落累计口径，并说明原因。
    """
    from .storage import token_stats
    try:
        tot = (token_stats.get() or {}).get("total") or {}
    except Exception as e:
        return _bad("缓存复用", f"读不到 token_stats：{type(e).__name__}: {e}")

    MIN_WINDOW = 30        # 少于这么多次调用的命中率没有统计意义
    scope = "最近窗口"
    rate = full = None
    n = 0
    try:
        rate, full, n = token_stats.recent_cache_rate()
    except Exception as e:
        _qnote(e, "health:recent_cache_rate")
        n = 0
    if not n or rate is None or n < MIN_WINDOW:
        if n and n < MIN_WINDOW:
            scope = f"累计（窗口仅 {n} 次，不足 {MIN_WINDOW}，暂不可判）"
        else:
            scope = "累计（无窗口数据）"
        calls = tot.get("calls") or 0
        hit = tot.get("cache_hit") or 0
        miss = tot.get("cache_miss") or 0
        if calls < 50:
            return _ok("缓存复用", f"样本太少（{calls} 次调用），暂不判断")
        rate = hit / max(1, hit + miss) * 100
        full = miss / calls
        # 窗口还没攒够时，累计口径里的历史数据是**已知**的旧值，
        # 拿它报红只会让人习惯性忽略这条检查。所以预热期报「通过+说明」，
        # 不谎报健康，也不制造假警报；窗口一满就自动转为权威判定。
        warm = (f"{scope} 命中率 {rate:.1f}%，全价重读 {full:,.0f} token/次"
                f"（本机 DSH 基线：98.9% / 2,015）。"
                f"窗口预热中，累计值含修复前历史，仅供参考；"
                f"再跑 {MIN_WINDOW - n} 次调用后按最近窗口判定。")
        return _ok("缓存复用", warm)

    detail = (f"{scope}命中率 {rate:.1f}%，全价重读 {full:,.0f} token/次"
              f"（本机 DSH 基线：98.9% / 2,015）")

    if rate < 95:
        return _bad("缓存复用",
                    f"{detail} —— 低于 DSH 基线。检查是否有每轮变动的内容"
                    f"混进请求前缀：工具 schema（hotload 增删工具）、"
                    f"system prompt 里的时间戳/电量/任务数、messages 开头被改写")
    if full > 12000:
        return _bad("缓存复用",
                    f"{detail} —— 每次全价重读量过大，前缀体格太重"
                    f"（工具 schema 约占固定开销九成）")
    return _ok("缓存复用", detail)


def _unlock_all():
    try:
        from .tools import registry
        return registry.is_unlock_all()
    except Exception:
        return False


# 历史日志里被旧日志 bug 误判为失败的工具（2026-09-30 12:59 前）。
# 统计真失败率时必须剔除，否则趋势会被系统性高估约 3 倍。
_FALSE_FAIL_TOOLS = {"intent", "styled_output", "render", "data_table",
                     "balance_check", "self_check", "emit_plan"}
_FALSE_FAIL_BEFORE = "2026-09-30T12:59"


def progress_summary():
    """按天汇总：调用数、真失败率、绝对命中率。用于判断改动是否真的有效。

    只看 token_stats 的 by_day 不够——它没有 cache 拆分，也没有失败率。
    这里直接读 xlly.log 重建两个关键趋势：
      * 真失败率（剔除历史上被误判为失败的工具）
      * 平均每次调用读入的 prompt（越小说明上下文管得越好）
    """
    import json as _json
    root = None
    try:
        from . import config as _cfg
        root = getattr(_cfg, "ROOT_DIR", None)
    except Exception:
        root = None
    if not root:
        root = os.path.join(os.environ.get("HOME", os.path.expanduser("~")), ".xlly_harness")
    path = os.path.join(root, "logs", "xlly.log")
    if not os.path.exists(path):
        return None, "找不到日志：" + path
    by_day = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"tag": "tool"' not in line:
                    continue
                try:
                    o = _json.loads(line)
                except Exception:
                    continue
                if o.get("tag") != "tool":
                    continue
                ts = o.get("ts", "")
                if not ts:
                    continue
                e = o.get("extra") or {}
                tool = e.get("tool")
                day = ts[:10]
                d = by_day.setdefault(day, {"calls": 0, "fail": 0})
                d["calls"] += 1
                if "成功" in str(o.get("msg", "")):
                    continue
                if tool in _FALSE_FAIL_TOOLS and ts < _FALSE_FAIL_BEFORE:
                    continue
                d["fail"] += 1
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"
    return by_day, None


def _repo_root() -> str:
    """仓库根（xlly_harness 的上一级）。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _sync_script():
    """返回 (路径, 模块或 None)：跨设备同步脚本。"""
    p = os.path.join(_repo_root(), "scripts", "xlly_adb_sync.py")
    if not os.path.isfile(p):
        return p, None
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("xlly_adb_sync_health", p)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return p, m
    except Exception:                                            # noqa: BLE001
        return p, None


def _rules_candidates(cwd: str = "") -> list:
    """规则可能所在的目录，按可信度排序。

    规则按设计放在**工作区根**（仓库的上一级），但进程/会话的 cwd 未必在那儿 ——
    换设备时最容易丢的就是"规矩"，所以这里多试几个位置，并报出实际用的是哪个。
    """
    out = []
    for c in (cwd, os.environ.get("XLLY_RULES_CWD") or ""):
        if c:
            out.append(str(c))
    try:
        from .state import STATE
        s = str(STATE.get("cwd") or "")
        if s:
            out.append(s)
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "health.py:487")
    try:
        out.append(os.getcwd())
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "health.py:491")
    out.append(os.path.dirname(_repo_root()))        # 工作区根
    seen = []
    for c in out:
        if c and c not in seen:
            seen.append(c)
    return seen


def _rules_summary(cwd: str = ""):
    """返回 (字符数, [来源名], 用了哪个目录)：本机读到的项目规则。"""
    try:
        from .agent import project_rules as PR
    except Exception:                                            # noqa: BLE001
        return 0, [], ""
    for cand in _rules_candidates(cwd):
        try:
            txt, src = PR.load_rules(cand)
        except Exception:                                        # noqa: BLE001
            continue
        if src:
            return (len(txt or ""), [str(x.get("name")) for x in src], cand)
    return 0, [], ""


def _find_adb() -> str:
    """找 adb —— 统一委托 utils/os_compat.find_adb()（含项目便携目录）。

    [2026-10-18 修] 这里原来自己维护一份候选路径，漏了 `<项目根>/runtime/platform-tools`，
    导致"本机明明有便携 adb，体检却报没装"。`tests/run_quick.py` 早就自动发现便携 adb，
    产品侧却还没跟上 —— 同一件事出现两套实现就是这种 bug 的温床，现在只有一份。
    """
    from .utils.os_compat import find_adb
    return find_adb()


def _adb_devices(adb: str):
    """返回 (在线序列号列表, 原始行列表, 错误串)。

    只把"外部命令跑不起来"当可预期失败带回错误串；**不吞编程错误**
    （实测踩过：这里 `except Exception` 把 NameError 吞了，于是体检报告成
    "adb 可用、没插设备"——静默给出错误结论比报错更糟）。
    """
    if not adb:
        return [], [], ""
    try:
        p = subprocess.run([adb, "devices"], capture_output=True, timeout=15)
        out = (p.stdout or b"").decode("utf-8", "replace")
        live, rows = [], []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line:
                continue
            rows.append(line)
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                live.append(parts[0])
        return live, rows, ""
    except (OSError, subprocess.SubprocessError) as e:
        return [], [], "%s: %s" % (type(e).__name__, e)


def _check_cross_device():
    """跨设备就绪：规则在不在、同步工具在不在、另一台设备够不够得着。"""
    from . import platforms as _P
    try:
        self_platform = _P.current_platform_name()
    except Exception:                                            # noqa: BLE001
        self_platform = "?"
    repo = _repo_root()
    data = ""
    try:
        from . import config
        data = config.ROOT_DIR
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "health.py:573")
    base = "平台 %s ｜ python %s ｜ 仓库 %s" % (
        self_platform, ".".join(str(x) for x in sys.version_info[:3]), repo)

    # ① 项目规则必须在（换设备最容易丢的就是"规矩"）
    chars, names, used_dir = _rules_summary()
    if not names or chars <= 0:
        return _bad("跨设备就绪",
                    base + " ｜ 本机没读到项目规则（工作区根应放 xlly.md）",
                    "把 xlly.md 放到工作区根（仓库的上一级）；"
                    "再用 scripts/xlly_adb_sync.py --both --go 同步到别的设备")
    rules_note = "规则 %s（%d 字符，取自 %s）" % ("、".join(names), chars, used_dir)

    # ② 同步工具必须在（规则/代码靠它跟着设备走）
    sp, mod = _sync_script()
    if mod is None or not hasattr(mod, "rule_plan"):
        return _bad("跨设备就绪",
                    base + " ｜ " + rules_note + " ｜ 缺同步脚本或脚本无 rule_plan：%s" % sp,
                    "确认 scripts/xlly_adb_sync.py 存在且是较新版本"
                    "（应支持 --both / --list-rules）")
    try:
        plan = mod.rule_plan()
        remote_note = "规则将同步到 %s" % plan.get("remote_root")
    except Exception as e:                                       # noqa: BLE001
        remote_note = "读同步计划失败：%s: %s" % (type(e).__name__, e)

    # ③ 另一台设备够不够得着（手机端不要求 adb：它本身是被同步的目标）
    if str(self_platform).lower() in ("android", "termux"):
        return _ok("跨设备就绪",
                   base + " ｜ " + rules_note + " ｜ " + remote_note
                   + " ｜ 本机是手机端，等 U盘 侧 adb 推/拉即可")
    adb = _find_adb()
    if not adb:
        return _bad("跨设备就绪",
                    base + " ｜ " + rules_note + " ｜ 找不到 adb，无法与设备互传",
                    "装 platform-tools 并设 ADB 环境变量，或把 adb 放进 PATH")
    live, rows, adb_err = _adb_devices(adb)
    if adb_err:
        return _bad("跨设备就绪",
                    base + " ｜ " + rules_note + " ｜ adb 探测失败：%s" % adb_err,
                    "确认 adb 能直接执行（路径/权限）；再试 `adb devices`")
    if live:
        return _ok("跨设备就绪",
                   base + " ｜ " + rules_note + " ｜ " + remote_note
                   + " ｜ 已连接设备：%s" % "、".join(live[:3]))
    return _ok("跨设备就绪",
               base + " ｜ " + rules_note + " ｜ " + remote_note
               + " ｜ adb 可用，当前没插设备（同步/双机演练需插上）")


def _check_cost_digest():
    """成本决策页：与当前代码的**指纹**是否还对得上（防文档漂移）。

    只比代码相关事实（架构调用结构 / 单价 / 固定开销量级），不比数据相关数字 ——
    历史任务与累计 token 天天变，拿它们做"过期"判定会天天误报。
    """
    import importlib.util
    import os as _os
    root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    script = _os.path.join(root, "scripts", "xlly_cost_digest.py")
    page = _os.path.join(root, "docs", "cost_decision.md")
    if not _os.path.isfile(script):
        return _ok("成本决策页", "没有生成器（跳过）")
    if not _os.path.isfile(page):
        return _bad("成本决策页", "还没有生成过决策页",
                    fix="python scripts/xlly_cost_digest.py")
    try:
        spec = importlib.util.spec_from_file_location("_xlly_cost_digest_hc", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        menu = mod.load_modules()[0]
        with open(page, encoding="utf-8") as f:
            disk = f.read()
        rows = [menu.measure_arch(a, "（health 指纹用）") for a in menu.ARCHS]
        pricing = (mod.breakdown(menu.default_data_dir()) or {}).get("price") or {}
        # 指纹只含与进程无关的代码事实（架构结构 + 单价）
        want = mod.fingerprint(rows, pricing)
        got = mod.page_fingerprint(disk)
    except Exception as e:                                       # noqa: BLE001
        return _bad("成本决策页", "核对失败：%s: %s" % (type(e).__name__, e),
                    fix="python scripts/xlly_cost_digest.py")
    if got is None:
        return _bad("成本决策页", "页面里没有代码指纹（旧版页面？）",
                    fix="python scripts/xlly_cost_digest.py")
    if got != want:
        return _bad("成本决策页", "已过期：架构结构/单价变了但页面没重生成",
                    fix="python scripts/xlly_cost_digest.py")
    return _ok("成本决策页", "与当前代码一致（架构调用结构 + 单价指纹）")


def _check_journal():
    """T2：事件日志只追加；最近 5 条 trace 的 prev 链必须完整（保持 doctor 轻量）。"""
    try:
        from .protocol import journal as _J
        tids = _J.recent(5)
        if not tids:
            return _ok("事件日志", "暂无 journal（XLLY_TRACE 默认关）")
        bad = []
        events = 0
        for tid in tids:
            v = _J.verify_chain(tid)
            events += int(v.get("events") or 0)
            if not v.get("ok"):
                bad.append("%s：%s" % (tid, v.get("reason")))
        if bad:
            return _bad("事件日志", "prev 链断裂：" + "；".join(bad[:3]))
        return _ok("事件日志", "%d 条 trace / %d 条事件，prev 链完整"
                   % (len(tids), events))
    except Exception as e:                                       # noqa: BLE001
        return _bad("事件日志", "%s: %s" % (type(e).__name__, e))


def _check_catalog():
    """T5：策略目录必须是 12 个真实策略，默认路由仍是 react。"""
    try:
        from .arch import catalog as _C
        probs = _C.validate_catalog()
        if probs:
            return _bad("策略目录", "；".join(probs[:6]))
        if _C.route({}) != "react":
            return _bad("策略目录", "默认路由不是 react")
        if _C.describe("cascade").get("verification") != "code":
            return _bad("策略目录", "cascade 不是 code 策略")
        return _ok("策略目录", "%d 个策略；xlly 在、peers 不在；默认 react"
                   % len(_C.names()))
    except Exception as e:                                       # noqa: BLE001
        return _bad("策略目录", "%s: %s" % (type(e).__name__, e))


CHECKS = [
    _check_registry,
    _check_journal,
    _check_catalog,
    _check_memory,
    _check_events,
    _check_scheduler,
    _check_config_roundtrip,
    _check_context_accounting,
    _check_llm_client,
    _check_capabilities,
    _check_optional_deps,
    _check_backups,
    _check_token_budget,
    _check_cache_reuse,
    _check_swallow_audit,
    _check_cross_device,
    _check_cost_digest,
]


# 快速档：换设备第一件事/巡检预热时只跑这几项（其余靠 daemon 的 _health_patrol 兜）
FAST_CHECKS = ("_check_registry", "_check_config_roundtrip", "_check_llm_client",
               "_check_context_accounting", "_check_cross_device")


def run_all(names=None):
    """跑行为检查。names 给了就只跑这些（按**函数名**匹配），默认全部。

    返回 (passed, failed, results)。
    为什么要 names：daemon 巡检每轮跑全套没问题，但"换设备第一件事"只关心
    注册表/配置/模型出口/上下文计量/跨设备就绪这几项 —— 跑全套会白等好几秒。
    """
    picked = [f for f in CHECKS
              if not names or getattr(f, "__name__", "") in set(names)]
    results = []
    for fn in picked:
        try:
            results.append(fn())
        except Exception as e:          # 单条炸了不影响其余
            results.append(_bad(getattr(fn, "__name__", "?"),
                                f"{type(e).__name__}: {e}"))
    failed = [r for r in results if not r["ok"]]
    return len(results) - len(failed), failed, results


def report():
    """人类可读的行为自检报告（供 REPL /doctor 与 daemon 巡检复用）。"""
    passed, failed, results = run_all()
    lines = [f"行为自检：{passed}/{len(results)} 项通过"]
    for r in results:
        lines.append(f"  {'[ok]' if r['ok'] else '[失败]'} {r['name']}：{r['detail']}")
    if failed:
        lines.append("")
        lines.append(f"[!!] {len(failed)} 项异常（「能 import 但干不了活」"
                     f"或「在悄悄膨胀」，import 检查发现不了）：")
        for r in failed:
            hint = r.get("fix") or FIXES.get(r["name"], "")
            lines.append(f"      - {r['name']}：{r['detail']}")
            if hint:
                lines.append(f"        修法：{hint}")
    return "\n".join(lines), len(failed), results
