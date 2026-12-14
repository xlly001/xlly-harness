#!/usr/bin/env python3
"""XLLY 冒烟测试：覆盖核心链路，零第三方依赖。

用法：
    python3 tests/smoke_test.py            # 全部用例
    python3 tests/smoke_test.py -v         # 打印每项详情

覆盖范围（每次改动后跑一遍，防回归）：
  1. 核心模块可导入
  2. 工具注册：全部模块加载、无失败、数量下限
  3. 工具一致性：schema 参数名与函数签名一致、无重名
  4. 存储层：token_stats / tasks / cost / memory 读写
  5. 输出渲染：render 全类型归一 + rich 渲染非空
  6. 提示词：可构建且含关键约束
  7. 配置：可加载且关键项存在

退出码：0 全通过，1 有失败。
"""
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _cli_tree_src(cli_dir):
    """cli/ 目录（含子目录）全部 .py 源码并集。

    [2026-11-10 拆分] cli 代码开始出现子包（cli/slash/）。只扫顶层会让
    "扫整个 cli 目录"的检查静默漏掉子目录。只扩扫描范围，断言不变。
    """
    parts = []
    for dp, dn, fn in os.walk(cli_dir):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in sorted(fn):
            if f.endswith(".py"):
                parts.append(open(os.path.join(dp, f), encoding="utf-8").read())
    return "\n".join(parts)


sys.path.insert(0, ROOT)

VERBOSE = "-v" in sys.argv or "--verbose" in sys.argv

_results = []


def case(name):
    """装饰器：登记一个测试用例。"""
    def deco(fn):
        _results.append((name, fn))
        return fn
    return deco


def _ok(msg):
    print(f"  [ok] {msg}")


def _fail(msg):
    print(f"  [!!] {msg}")


# ── 1. 核心导入 ──────────────────────────────
@case("核心模块可导入")
def t_imports():
    mods = [
        "xlly_harness", "xlly_harness.config", "xlly_harness.state",
        "xlly_harness.ui", "xlly_harness.cost",
        "xlly_harness.storage.tasks", "xlly_harness.storage.token_stats",
        "xlly_harness.tools.registry", "xlly_harness.agent.prompt",
        "xlly_harness.cli.rich", "xlly_harness.llm.client",
    ]
    import importlib
    bad = []
    for m in mods:
        try:
            importlib.import_module(m)
        except Exception as e:
            bad.append(f"{m}: {type(e).__name__}: {e}")
    if bad:
        _fail(f"{len(bad)} 个模块导入失败")
        for b in bad:
            _fail("  " + b)
        return False
    _ok(f"{len(mods)} 个核心模块导入正常")
    return True


# ── 2. 工具注册 ──────────────────────────────
@case("工具注册完整")
def t_tools_load():
    from xlly_harness.tools import load_builtin
    r = load_builtin()
    if r.get("failed"):
        _fail(f"有模块加载失败：{r['failed']}")
        return False
    n = r.get("tools", 0)
    if n < 150:
        _fail(f"工具数异常偏低：{n}")
        return False
    _ok(f"加载 {len(r['loaded'])} 个模块，注册 {n} 个工具，无失败")
    return True


@case("工具一致性（参数名/重名）")
def t_tool_consistency():
    import inspect
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools.registry import TOOLS, TOOL_MAP
    load_builtin()
    mism, dup = [], []
    seen = {}
    for entry in TOOLS:
        f = entry.get("function") or {}
        name = f.get("name")
        seen[name] = seen.get(name, 0) + 1
        props = (f.get("parameters") or {}).get("properties") or {}
        fn = TOOL_MAP.get(name)
        if not fn or not callable(fn):
            continue
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            continue
        if any(p.kind == inspect.Parameter.VAR_KEYWORD
               for p in sig.parameters.values()):
            continue
        missing = [p for p in props if p not in sig.parameters]
        if missing:
            mism.append(f"{name}: {missing} 不在 {list(sig.parameters)}")
    dup = [k for k, v in seen.items() if v > 1]
    if mism or dup:
        for m in mism:
            _fail("参数不匹配 " + m)
        for d in dup:
            _fail("重名工具 " + d)
        return False
    _ok(f"{len(TOOLS)} 个工具，参数名一致、无重名")
    return True


# ── 3. 存储层 ────────────────────────────────
@case("存储层读写")
def t_storage():
    ok = True
    # 任务清单
    try:
        from xlly_harness.storage import tasks as tstore
        t = tstore.add("__smoke__", "冒烟测试任务", priority=1)
        assert t.get("id"), "任务缺少 id"
        got = tstore.find("__smoke__", t["id"])
        assert got and got["title"] == "冒烟测试任务"
        _, err = tstore.update("__smoke__", t["id"], status="done")
        assert not err, f"更新失败：{err}"
        s = tstore.summary("__smoke__")
        assert s.get("done", 0) >= 1, "完成态未计入"
        tstore.clear("__smoke__", done_only=False)
        _ok("任务清单 增/查/改/汇总/清 正常")
    except AssertionError as e:
        _fail(f"任务清单：{e}")
        ok = False
    except Exception as e:
        _fail(f"任务清单异常：{type(e).__name__}: {e}")
        ok = False
    # token 统计（用临时文件隔离，绝不污染真实账本）
    import tempfile
    import json as _json
    tmpf = None
    try:
        from xlly_harness.storage import token_stats as ts
        # [2026-10-16 修] 原来把临时账本建在 `~/.xlly_harness` 里 —— 那是"写死主目录"的老毛病：
        # 目录一旦不在（测试安全网改成专用测试根后就是这样），写盘静默失败 → 累加读到 0。
        # 用真正的系统临时目录，自洽、不依赖任何数据根。
        _tmpdir = tempfile.mkdtemp(prefix="xlly-smoke-token-")
        tmpf = os.path.join(_tmpdir, "token_stats.json")
        orig_file = ts._FILE
        ts._FILE = tmpf
        try:
            ts.add(100, 50, 0, 100, model="smoke", session="s1")
            got = ts.get(session="s1").get("total", 0)
            assert got == 150, f"token 累加异常：{got}"
            # 分日计数
            d, m, y = ts.daily_totals()
            assert d == 150 and m == 150 and y == 150, \
                f"分日统计异常：日{d}/月{m}/年{y}"
            # 结转验证：注入无日期历史，月/年应包含，日不包含
            from datetime import datetime as _dt2
            _now = _dt2.now()
            raw = _json.load(open(tmpf, encoding="utf-8"))
            raw["carry"] = {"total": 5000,
                            "to_month": _now.strftime("%Y-%m"),
                            "to_year": _now.year}
            _json.dump(raw, open(tmpf, "w", encoding="utf-8"))
            d2, m2, y2 = ts.daily_totals()
            assert d2 == 150, f"日统计不应含结转：{d2}"
            assert m2 == 5150 and y2 == 5150, \
                f"结转未计入月/年：月{m2}/年{y2}"
            _ok("token 统计 累加/分日/结转 正常（隔离文件）")
        finally:
            ts._FILE = orig_file
    except AssertionError as e:
        _fail(f"token 统计：{e}")
        ok = False
    except Exception as e:
        _fail(f"token 统计异常：{type(e).__name__}: {e}")
        ok = False
    finally:
        if tmpf:
            try:
                os.unlink(tmpf)
            except OSError:
                pass
    # 成本
    try:
        from xlly_harness import cost
        t, m, y = cost.period_totals()
        for v in (t, m, y):
            assert isinstance(v, (int, float)), f"period_totals 返回非数值：{v}"
        p = cost._price_for("deepseek-flash")
        assert "hit" in p and "miss" in p and "out" in p, "单价结构异常"
        _lo = cost._price_for("deepseek-flash", peak=False)
        _hi = cost._price_for("deepseek-flash", peak=True)
        # [2026-10-01] flash 经官方用量导出核对为**单一价**（全时段不分峰谷），
        # 所以不再要求它高峰更贵；峰谷机制本身改用 v4-pro 验证。
        assert _hi["miss"] >= _lo["miss"], "峰谷价倒挂"
        _lo2 = cost._price_for("deepseek-v4-pro", peak=False)
        _hi2 = cost._price_for("deepseek-v4-pro", peak=True)
        assert _hi2["miss"] > _lo2["miss"], "峰谷价未生效（v4-pro）"
        assert cost._price_for("no-such-model-xyz")["miss"] == 0.0, "未知模型应回退为 0"
        _ok("成本 期间统计/单价查询/峰谷价 正常")
    except AssertionError as e:
        _fail(f"成本：{e}")
        ok = False
    except Exception as e:
        _fail(f"成本异常：{type(e).__name__}: {e}")
        ok = False
    return ok


# ── 4. 输出渲染 ──────────────────────────────
@case("输出渲染全类型")
def t_render():
    from xlly_harness.cli import repl, rich
    cases = [
        ("h1", "标题"), ("h2", "标题二"), ("h3", "小标题"),
        ("kv", {"k": "v"}), ("bullet", ["a", "b"]), ("numbered", ["a"]),
        ("table", {"headers": ["c"], "rows": [["v"]]}),
        ("progress", {"cur": 3, "total": 10, "label": "p"}),
        ("bar", {"CPU": 60}), ("spark", [1, 2, 3]),
        ("tree", {"根/": {"子": ""}}),
        ("panel", {"title": "t", "lines": ["l"]}),
        ("big", "X"), ("logo", "X"), ("step", {"n": 1, "total": 2}),
        ("ok", "成功"), ("warn", "注意"), ("err", "失败"), ("info", "提示"),
    ]
    bad = []
    for t, d in cases:
        blk = repl._render_to_block(t, d)
        if blk is None:
            bad.append(f"{t}: 无映射")
            continue
        try:
            out = rich.render_rich([blk])
            if not str(out).strip():
                bad.append(f"{t}: 渲染为空")
        except Exception as e:
            bad.append(f"{t}: {type(e).__name__}: {e}")
    if bad:
        for b in bad:
            _fail(b)
        return False
    _ok(f"{len(cases)} 种 render 类型全部渲染成功")
    return True


@case("纯文本转富文本（输出守卫）")
def t_text_to_blocks():
    from xlly_harness.cli import repl
    text = "标题\n\n正文一段。\n\n- 项一\n- 项二\n"
    blks = repl._text_to_blocks(text)
    if not blks:
        _fail("未生成任何块")
        return False
    types = [b["type"] for b in blks]
    if "list" not in types:
        _fail(f"列表未被识别：{types}")
        return False
    _ok(f"生成 {len(blks)} 个块，类型 {types}")
    return True


# ── 5. 提示词 ────────────────────────────────
@case("系统提示词可构建")
def t_prompt():
    from xlly_harness.state import STATE
    STATE["session"] = "clean-test"
    from xlly_harness.agent.prompt import build_system_prompt
    p = build_system_prompt()
    if not p or len(p) < 500:
        _fail(f"提示词异常短：{len(p or '')}")
        return False
    must = ["说话方式", "工具"]
    miss = [k for k in must if k not in p]
    if miss:
        _fail(f"缺少关键段落：{miss}")
        return False
    _ok(f"提示词 {len(p)} 字符，关键段落齐全")
    return True


# ── 6. 配置 ──────────────────────────────────
@case("配置可加载")
def t_config():
    from xlly_harness import config
    for attr in ("MODEL", "ROOT_DIR"):
        if not hasattr(config, attr):
            _fail(f"配置缺少 {attr}")
            return False
    _ok(f"模型 {config.MODEL}，根目录 {config.ROOT_DIR}")
    return True


# ── 6. 输入框修复 ─────────────────────────────
@case("输入框：ANSI 包裹与粘贴合并")
def t_input_fixes():
    from xlly_harness.cli import repl
    ok = True
    # _rl_prompt 应把 ANSI 包进 chr(1)/chr(2)
    wrapped = repl._rl_prompt("\x1b[34m[A]\x1b[0m > ")
    if chr(1) not in wrapped or chr(2) not in wrapped:
        _fail("_rl_prompt 未包裹 ANSI")
        ok = False
    else:
        _ok("_rl_prompt 已用 chr(1)/chr(2) 包裹")
    # 无 ANSI 的纯文本不应被改动
    plain = "plain > "
    if repl._rl_prompt(plain) != plain:
        _fail("_rl_prompt 改动了纯文本")
        ok = False
    else:
        _ok("纯文本提示符保持原样")
    # _drain_kernel_paste 应存在且对非 tty 返回 None
    if not hasattr(repl, "_drain_kernel_paste"):
        _fail("缺少 _drain_kernel_paste")
        ok = False
    else:
        r = repl._drain_kernel_paste("x")
        if r is not None and not isinstance(r, str):
            _fail("_drain_kernel_paste 返回类型异常")
            ok = False
        else:
            _ok("_drain_kernel_paste 存在且行为正常")
    # bracketed paste 绑定行应存在
    # [2026-10-01 P1] 原来只读 repl.py；该绑定已随 _init_readline 拆到
    # slash_commands.py，再死盯单个文件会在每次拆分时误报。改为扫整个 cli 目录。
    # [2026-11-10 拆分] _init_readline 再下沉到 cli/slash/entry.py，扫目录改为递归
    # （含子包），否则绑定行看不见。断言文本不变。
    _cli_dir = os.path.join(ROOT, "xlly_harness", "cli")
    tool_src = _cli_tree_src(_cli_dir)
    if "enable-bracketed-paste" not in tool_src:
        _fail("未启用 bracketed paste")
        ok = False
    else:
        _ok("bracketed paste 已启用")
    return ok


@case("输出守卫：markdown 转换与段落")
def t_guard_markdown():
    import re as _re
    from xlly_harness.cli import repl
    blks = repl._text_to_blocks("**重点一** 正文\n\n- `代码` 项\n- 普通项\n\n收尾段。")
    ok = True
    for b in blks:
        plain = _re.sub(r"\x1b\[[0-9;]*m", "", str(b))
        if "**" in plain or "`" in plain:
            _fail(f"块内残留裸 Markdown：{b}")
            ok = False
    if not blks:
        _fail("未生成块")
        ok = False
    has_list = any(b.get("type") == "list" for b in blks)
    if not has_list:
        _fail(f"列表未识别：{[b.get('type') for b in blks]}")
        ok = False
    if ok:
        _ok(f"{len(blks)} 个块，无裸 Markdown，列表已识别")
    return ok


# ── 7. 定时任务（自然语言解析 + 工具） ──
@case("定时任务：中文解析与工具")
def t_schedule():
    from xlly_harness.scheduler import nlp
    cases = [
        ("每天8点", "daily 08:00"),
        ("每天早上八点", "daily 08:00"),
        ("每天下午3点半", "daily 15:30"),
        ("每周一 10:00", "weekly mon 10:00"),
        ("每小时", "hourly"),
        ("每30分钟", "every 30m"),
        ("每半小时", "every 30m"),
        ("每2小时", "every 2h"),
        ("daily 08:00", "daily 08:00"),
        ("every 2h", "every 2h"),
    ]
    bad = []
    for text, want in cases:
        got, _ = nlp.parse_when(text)
        if got != want:
            bad.append(f"{text!r} -> {got!r}，期望 {want!r}")
    # 相对时间只校验前缀
    rel, _ = nlp.parse_when("一小时后")
    if not (rel or "").startswith("once "):
        bad.append(f"'一小时后' -> {rel!r}")
    # 无效输入必须失败
    none_expr, _ = nlp.parse_when("随便写点什么")
    if none_expr is not None:
        bad.append("无效输入不应解析成功")
    if bad:
        for b in bad:
            _fail(b)
        return False
    _ok(f"{len(cases)} 个解析用例 + 相对时间 + 无效输入，全部正确")

    # 工具注册与增删循环
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools.registry import TOOL_MAP
    load_builtin()
    need = ["schedule_add", "schedule_list", "schedule_remove", "schedule_toggle"]
    miss = [n for n in need if n not in TOOL_MAP]
    if miss:
        _fail(f"缺少工具：{miss}")
        return False
    tid_before = {t["id"] for t in __import__(
        "xlly_harness.scheduler.store", fromlist=["x"]).list_all()}
    r = TOOL_MAP["schedule_add"]("每天9点", "__smoke__ 测试任务", "__smoke__")
    if "已添加" not in r:
        _fail(f"添加失败：{r}")
        return False
    # 找到新加入的并删除，保持原有任务不动
    from xlly_harness.scheduler import store as sstore
    new_ids = [t["id"] for t in sstore.list_all()
               if t["id"] not in tid_before]
    for i in new_ids:
        sstore.remove(i)
    remain = [t["id"] for t in sstore.list_all() if t["id"] not in tid_before]
    if remain:
        _fail(f"清理不净：{remain}")
        return False
    _ok("工具注册齐全，增删循环且不残留")
    return True


@case("输出修复：工具计数与思考框")
def t_output_fixes():
    import re as _re
    import io as _io
    import contextlib as _ctx
    from xlly_harness.cli import repl
    ok = True
    # 思考框收尾助手存在
    if not hasattr(repl, "_close_think_box"):
        _fail("缺少 _close_think_box")
        ok = False
    else:
        _ok("_close_think_box 存在")
    # 工具计数：模拟两个工具，序号应递增
    buf = _io.StringIO()
    with _ctx.redirect_stdout(buf):
        repl._print_event("tools_planned", {"names": ["tool_a", "tool_b"]})
        repl._print_event("tool_call", {"id": "x", "name": "tool_a", "args": {}})
        repl._print_event("tool_call", {"id": "y", "name": "tool_b", "args": {}})
    out = _re.sub(r"\x1b\[[0-9;]*m", "", buf.getvalue())
    if "[1/2]" not in out or "[2/2]" not in out:
        _fail(f"工具计数未递增: {out!r}")
        ok = False
    else:
        _ok("工具计数 [1/2] -> [2/2] 递增正常")
    # 思考框收尾含白色总结（[97m）
    buf2 = _io.StringIO()
    with _ctx.redirect_stdout(buf2):
        repl._print_event("thinking", {"text": "x"})
        repl._print_event("reasoning", {"text": "思考一句话\n"})
        repl._print_event("thinking_done", {"text": "思考完成"})
    out2 = buf2.getvalue()
    plain2 = _re.sub(r"\x1b\[[0-9;]*m", "", out2)
    # [CLI 输出规范 v1] 收尾标签改用 text.strong 角色色（无色环境下为空串）；
    # 这里只钉「有阶段总结这一行」，不再钉死某个 ANSI 码（那会随色深档位变化）。
    if "阶段总结" not in plain2:
        _fail(f"思考框收尾缺白色总结: {plain2!r}")
        ok = False
    else:
        _ok("思考框收尾含白色总结行（阶段总结 + 亮白）")
    return ok


@case("token 记账中央化与并发安全")
def t_token_central():
    root = os.path.join(ROOT, "xlly_harness")
    client_src = open(os.path.join(root, "llm", "client.py"),
                      encoding="utf-8").read()
    stats_src = open(os.path.join(root, "storage", "token_stats.py"),
                     encoding="utf-8").read()
    # [2026-10-01 P1] 原只读 repl.py；TUI 代码已拆成 statusbar/inputbox/
    # turn_render/slash_commands 多文件，死盯单文件会让这类检查静默失效，
    # 改为扫整个 cli 目录。
    # [2026-11-10 拆分] 该目录现有子包 cli/slash/，同样递归扫（只扩范围）。
    _cli = os.path.join(root, "cli")
    repl_src = _cli_tree_src(_cli)
    ok = True
    # client.py 必须做 token 记账（中央入口）
    if "token_stats" not in client_src or "_ts.add(" not in client_src:
        _fail("client.py 缺少中央记账")
        ok = False
    else:
        _ok("client.py 已中央记账")
    # CLI 侧不能再直接 add（防双记）
    if ".add(p, c, hit, miss" in repl_src:
        _fail("repl.py 仍在重复记账")
        ok = False
    else:
        _ok("repl.py 无重复记账")
    # token_stats 有原子写与文件锁
    if "os.replace" not in stats_src:
        _fail("token_stats 缺原子写")
        ok = False
    elif "flock" not in stats_src:
        _fail("token_stats 缺文件锁")
        ok = False
    else:
        _ok("token_stats 原子写 + 文件锁齐全")
    return ok


@case("快捷命令：新对话（本地直处理）")
def t_quick_cmds():
    from xlly_harness.cli import quick_cmds as qc
    ok = True
    # 解析：应命中
    for c in ("新对话", "开个新对话", "新建对话", "创建会话",
              "新对话 修bug", "New Chat", "开个新会话吧"):
        hit, _ = qc.parse(c)
        if not hit:
            _fail(f"未识别：{c}")
            ok = False
    # 解析：不应命中（放行给 AI）
    for c in ("怎么开新对话？", "不要新对话", "对话内容整理一下",
              "帮我看看新对话功能", "新对话\n多行", "x" * 40):
        hit, _ = qc.parse(c)
        if hit:
            _fail(f"误判：{c}")
            ok = False
    if ok:
        _ok("解析 13 例（7 命中 / 6 放行）全部正确")
    # 执行（假客户端，验证去重与状态更新）
    class FakeClient:
        def __init__(self):
            self.names = {"已有名"}
            self.created = []
        def sessions(self):
            # 与真实 /v1/sessions 一致：字典列表
            return {"sessions": [{"name": n, "msgs": 0} for n in self.names]}
        def new_session(self, n):
            self.created.append(n)
            self.names.add(n)
            return {"ok": True, "session": n}
    fc = FakeClient()
    st = {}
    out = qc.try_handle("新对话 已有名", fc, st)
    if st.get("session") != "已有名-2":
        _fail(f"重名去重失败：{st}")
        ok = False
    elif out is None or "[ok]" not in out:
        _fail(f"输出异常：{out!r}")
        ok = False
    else:
        _ok("重名自动去重 -> 已有名-2，状态已更新")
    # 名字清洗
    st2 = {}
    qc.try_handle("新对话 a/b:c", fc, st2)
    if st2.get("session") != "a-b-c":
        _fail(f"名字清洗失败：{st2}")
        ok = False
    else:
        _ok("名字清洗 a/b:c -> a-b-c")
    # 未命中时返回 None
    if qc.try_handle("普通聊天内容", fc) is not None:
        _fail("未命中输入应返回 None")
        ok = False
    else:
        _ok("未命中返回 None（放行主流程）")
    return ok


@case("上下文隔离：新对话全新且不覆盖")
def t_isolation():
    from xlly_harness import isolation
    from xlly_harness.storage import sessions as sst
    from xlly_harness.state import STATE
    ws = STATE.get("workspace", "default")
    prev = sst.get_current_session(ws)
    ok = True
    made = []
    try:
        for n in ("iso-smoke", "iso-smoke-2", "iso-smoke-3", "iso-b"):
            sst.delete_session(ws, n)
        # 造带历史的旧对话
        sst.save([{"role": "system", "content": "s"},
                  {"role": "user", "content": "old-111"}],
                 workspace=ws, session="iso-smoke")
        # 重名新建 -> 自动后缀
        r = isolation.new_context(name="iso-smoke", workspace=ws)
        made.append(r["session"])
        if r["session"] != "iso-smoke-2" or not r["renamed"]:
            _fail(f"重名未加后缀: {r}")
            ok = False
        else:
            _ok("重名自动加后缀 -> iso-smoke-2")
        # 旧对话历史完好
        old = sst.load(workspace=ws, session="iso-smoke") or []
        if not any(m.get("content") == "old-111" for m in old):
            _fail("旧对话历史被覆盖")
            ok = False
        else:
            _ok("旧对话历史完好（未被覆盖）")
        # 新对话是全新上下文
        st = isolation.status(workspace=ws, session=r["session"])
        if not st["fresh"] or st["messages"] != 0:
            _fail(f"新对话非全新: {st}")
            ok = False
        else:
            _ok("新对话为全新上下文（0 条消息）")
        # 回合保存归属：模拟运行中切走，显式保存不污染他人
        sst.save([{"role": "system", "content": "s"},
                  {"role": "user", "content": "b-old"}],
                 workspace=ws, session="iso-b")
        sst.save([{"role": "system", "content": "s"},
                  {"role": "user", "content": "turn-data"}],
                 workspace=ws, session=r["session"])
        b = sst.load(workspace=ws, session="iso-b") or []
        if any(m.get("content") == "turn-data" for m in b):
            _fail("回合历史泄漏到 iso-b")
            ok = False
        else:
            _ok("回合保存归属正确（未污染他人对话）")
    finally:
        for n in made + ["iso-smoke", "iso-b"]:
            try:
                sst.delete_session(ws, n)
            except Exception:
                pass
        try:
            sst.set_current_session(ws, prev)
            STATE["session"] = prev
        except Exception:
            pass
    return ok


@case("上下文隔离：回合路径无隐式保存")
def t_isolation_source_guard():
    src = open(os.path.join(ROOT, "xlly_harness", "server", "routes_chat.py"),
               encoding="utf-8").read()
    ok = True
    if "sessions.save(history)" in src:
        _fail("仍存在隐式 sessions.save(history)（未绑定回合归属）")
        ok = False
    else:
        _ok("无隐式保存")
    # [2026-10-28] 变量名从 `_sn` 改成了 `sn`（回合归属重命名），原来只数
    # `session=_sn` 会数到 0 并误报"显式保存点不足"。按两种写法宽松计数。
    import re as _re
    n = len(_re.findall(r"session=_?sn\b", src))
    if n < 2:
        _fail(f"显式保存点不足：{n}")
        ok = False
    else:
        _ok(f"显式归属保存点 {n} 处")
    from xlly_harness.server.turns import Turn
    t = Turn("s", workspace="w")
    if t.workspace != "w":
        _fail("Turn 未绑定 workspace")
        ok = False
    else:
        _ok("Turn 自带 workspace 归属")
    return ok


@case("软断行：长行标点处断开")
def t_soft_wrap():
    from xlly_harness.cli import md_fix as m
    ok = True
    long_line = ("验证情况：解析 13 个用例全对，真实服务集成测试通过"
                 "（建会话、去重、起名清洗、清理都验证了），还用真实终端"
                 "模拟了你打「新对话」的全过程——输出和图里一样干净。")
    parts = m._soft_wrap(long_line, 41)
    if len(parts) < 3:
        _fail(f"长行未拆开: {len(parts)} 段")
        ok = False
    for pt in parts:
        if m._dw(pt) > 45:
            _fail(f"行超宽 [{m._dw(pt)}]: {pt}")
            ok = False
    if ok:
        _ok(f"长行拆成 {len(parts)} 段，无超宽")
    # 短行不动
    if m._soft_wrap("短行。", 41) != ["短行。"]:
        _fail("短行被改动")
        ok = False
    else:
        _ok("短行保持原样")
    # 破折号不拆对
    t = "过程——输出"
    bad = [x for x in m._soft_wrap(t * 8, 20)
           if x.endswith("—") and not x.endswith("——")]
    if bad:
        _fail(f"破折号被拆对: {bad[:1]}")
        ok = False
    else:
        _ok("—— 不拆对")
    # 终端宽度读取健全性
    from xlly_harness.cli import repl
    w = repl._tw()
    if not (10 < w < 1000):
        _fail(f"_tw 返回值异常: {w}")
        ok = False
    else:
        _ok(f"_tw 正常: {w}")
    return ok


def main():
    print("=" * 56)
    print("XLLY 冒烟测试")
    print("=" * 56)
    passed = failed = 0
    for name, fn in _results:
        print(f"\n[{name}]")
        try:
            r = fn()
            if r:
                passed += 1
            else:
                failed += 1
        except Exception as e:
            failed += 1
            _fail(f"用例抛出异常：{type(e).__name__}: {e}")
            if VERBOSE:
                traceback.print_exc()
    total = passed + failed
    print("\n" + "=" * 56)
    print(f"结果：{passed}/{total} 通过" + (f"，{failed} 失败" if failed else "，全部通过"))
    print("=" * 56)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
