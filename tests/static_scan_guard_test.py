# -*- coding: utf-8 -*-
"""静态扫描守卫：`undefined-name` 不得超基线（这是最容易变成运行时 NameError 的一类）。

[2026-10-11 新增] 由来：这轮把"只在函数里用的重导入"改成按需导入时，我犯了两个错——
  ① 整行删合并导入（`import json, os, sqlite3, sys, threading, time`）-> 5 个名字未定义；
  ② 补的函数内导入**丢了 as 别名**（`import uuid as _uuid` -> `import uuid`）-> 运行时 NameError。
两次都是**静态扫描**逮住的，而全量测试是绿的（那两个函数不在测试覆盖里）。
所以给扫描器加一道守卫：允许基线里已存在的那 1 处，**多一处就红**。
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
from _tmpclean import assert_removed, rmtree_report, track  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

# 基线：0 —— 2026-10-11 把最后一处（scripts/converge_widths.py 的 `path` 未定义）也修了，
# 所以从今往后“多一处 undefined-name 就红”。
BASELINE_UNDEFINED = 0
# [2026-10-16 加] 孤儿公开符号的基线（实测值，见 scripts/orphan_audit.py）：
#   D1 = 除定义处外谁都不引用（死码候选）
#   D2 = 只有测试/脚本在调、自己模块内也没用（"有实现没接线"候选）—— 本会话连环撞见的那类
# 只许减不许增：新写的公开函数若"只有测试在调"，请**接线 / 私有化 / 归档**；
# 真要留着，就把基线调高并在这里写清理由（与 BASELINE_UNDEFINED 同一思路）。
# 注意：D1/D2 是**候选清单不是删除清单** —— 有些是活代码（默认参数构造、字符串引用），
# 命中后要逐个读 docstring 再决定。
# 2026-10-16 当轮收紧/校正（**口径变化，不是代码变差**）：
#   1) 修 `clear_pins`、`reset_config_cache`、接 `turns.interrupt_all`；
#   2) 修审计保真度：`scripts/**` 算产品（去掉 4 个假阳性）、
#      标识符改为 **AST 取**、归属搜索前 **剔注释** —— 这一条让数字**变大**：
#      以前"注释里提过"就能给一个孤儿作证，去掉伪证后真没人引用的才露出来。
#      所以基线随口径校正：D1 76→81、D2 21→25（是**度量更准**，不是欠债变多）。
# [2026-11-10 双源收口] 这里**不再保留字面量**：D1/D2 只从 `scripts/audit_baselines.py`
# 取（见下方 `_AB` 导入块）。原兜底 79 / 32 已删 —— 双源必然漂移，而漂移只在
# 异常路径上生效（实测：兜底 20 落后事实源 21，import 一失败就悄悄换了一把尺）。
# 限定名法（`scripts/orphan_audit.qualified_orphans`）：能抓出被同名函数掩盖的孤儿。
# 2026-10-16 加"转调壳"分类 + 口径校正（AST 取引用、剔注释）后：
#   · 真逻辑（函数体不是单纯转调）82 —— 这批才是真缺陷/真该归档的候选；
#   · 转调/访问器壳 14 —— 风险低（多为没人用的便利 API，如 `remove_skill -> delete_skill`）。
# 口径校正说明同 D1：数字变大是"注释不再作证"，不是欠债变多。**只许减**。
# 2026-10-16 再收紧：接上 `vault` 四件套（82→81、D1 81→80），
# 再把"启动时一次性迁移"接上（`sessions.migrate_old` + `token_stats.backfill_carry`）
# → 真逻辑 81→79、D1 80→78；
# 最后修审计的 `__init__.py` 模块路径（见 _dotted 注释）→ 又去掉一批假阳性。
# 本轮实测口径：真逻辑 81、转调壳 11（合计 92）。**只许减**。
# 2026-10-16 再收紧：接上 `/trace`（列表/渲染/回放）后
# `trace/viewer.load_and_render` 与 `trace/replay.replay` 归位 → 真逻辑 81→79、D1 78→76。
# [2026-11-10 双源收口] 字面量已删，CONFIRMED / WRAPPERS 只从事实源取。
# 工具 schema ↔ 实现签名（`scripts/tool_schema_audit.py`，553 个工具逐个对账）。
# A/B 必须是 0：A=「schema 声明了、函数没有」→ 模型一传就 TypeError（被兜成"[工具异常]"）；
#              B=「schema 说必填、函数没这个参数」→ 模型必传却必错。
# C 允许 2 个（函数有、schema 没声明），两个都核实过是**有意**的：
#   · data_table：caption/data/headers 是别名（实现里 `rows or data`、`title or caption`），
#     描述里也写了 "title/caption"；registry 只校验必填、不拒绝未声明参数 → 它们能用。
#     给 553 个工具的 schema 加冗余别名会让**每次 prompt 变大**（有 tool_schema_lean_test 在看体积），
#     所以保留现状、只用基线钉住"不许再增加"；
#   · self_doubt：step / thinking_text 由**主循环内部**传，不该给模型用。
# [2026-11-10 双源收口] 字面量已删，只从事实源取。
# 配置反向核对（`scripts/config_consumer_audit.py`）：DEFAULTS 的键必须**有人读**。
# [2026-10-26] 原 `KNOWN_UNWIRED_KEYS` 是 4 个「已知且有意保留」的未接线键
# （notify.on_done / vault.auto_prompt / perception.auto_copy_code /
#  perception.auto_vibrate，2026-10-05 因零消费者从设置界面摘掉）。本轮把它们
# **全部接线**（tui_status.notify_on_done / server/app.py 启动提示 /
# perception/notify_watch._handle_one）并放回界面，两种独立判定
# （preset_audit 裸词匹配 + 本脚本 AST 读形态匹配）都归零。
# 保留集清空 —— 这是「只许降不许升」允许的方向：一个都不许再有没人读的键。
# [2026-11-10 双源收口] 字面量已删，只从事实源取（当前为空元组）。
# 配置**登记**对账（`scripts/config_registration_audit.py`）：`apply()` 从配置段读的键，
# `DEFAULTS` 里登记了吗？没登记的**只能手改 config.toml** —— 因为按 `preset_audit_test`
# 的规矩，设置界面只能暴露 `DEFAULTS` 里有的键，于是这些开关在界面上不可达。
# 2026-10-16 实测：99 个 (段,键)，已登记 61、未登记 38。这 38 个已分类：
#   · ARCH_* 14 个     架构模式调参（走 /arch 流程或手改）
#   · GOAL_* 6 个      目标模式策略；其中 goal_selfdrive / goal_evidence_strict /
#                      goal_sandbox_root **用户可能想调** → 已作为提案记在 HANDOFF §44
#   · SUBAGENT_* 5 个 + TEAM_ROLE_TOOL_LOCK   子 Agent / 专家团策略（内部）
#   · CONTEXT_LEDGER 系列 4 个   引用率度量（注释写明"关掉省 CPU"）
#   · PERMISSION_LEVEL 1 个      **旧别名**，canonical 是已登记的 permission.level
# 新键要是没人登记，这里立刻红：提醒"这个开关用户够不到"。
# [2026-11-10 双源收口] 字面量已删，只从事实源取。
# 静默吞异常扫描（`scripts/silent_swallow_audit.py`）：最危险的一类 ——
# **把失败伪装成空结果**（`except ...: return []` / `return 0` / `pass`），
# 因为坏掉的库/文件看起来只是"没有数据"，调用方与模型会据此得出错误结论。
# 2026-10-16 实测 26 个（先修 `history_db` 读路径 4 个：36→32；再修 `task_checkpoint`
# 的读/列表路径 2 个：32→30；最后补 `save`/`autosave`/`save_progress`/`delete` 的写路径
# 留痕 4 个：30→26）。剩下已抽查分类：
#   · jobs.py 9：任务日志/进程探测的 best-effort（文件不存在、坏日志行跳过、进程已退出）
#   · task_checkpoint.py 4：归一化兜底（子任务表取不到 → 空清单、脏 tool_calls 行跳过）
#   · sessions.py 3 + tasks.py 2：缓存/索引的容错读取
#   · token_stats.py 3 + utils/io.py 1 + os_compat.py 4：平台探测与默认值兜底
# 新冒出一个「静默空结果」→ 立刻红：提醒"这里出错会看起来像没数据"。
# [2026-11-10 双源收口] 字面量已删，只从事实源取。
# 便携正确性（`scripts/portable_path_audit.py`）：**数据不许写到盘外**。
# 本项目的原则是"U 盘随身、数据跟着盘走"，所以盘外绝对路径（`/tmp`、`C:\`、`/data/data`、
# `~/.xlly_harness`…）出现在**持久**语义的名字上就值得看一眼。
# 2026-10-16 实测 20 个（第一版 46 个太粗：把 except 兜底、只读搜索路径、浏览器 exe
# 路径、系统 `.desktop` 目录都算了进去）。这 20 个**逐个看过，全部良性**：
#   · 绝大多数是本项目的**标准兜底**：先问 `config.ROOT_DIR`，取不到才 `expanduser("~…")`
#     （`goal_mode/state.py`、`modes/*`、`agents/team_engine.py`、`cli/thinking_log.py`…）；
#   · `platforms/base.py: get_agent_dir` 是**自适应**的（XLLY_ROOT → 用 `__file__` 上溯 → 兜底），
#     注释写着「[W3] 不再写死 HOME」；
#   · `tools/linux/desktop.py` 的 `~/.local/share/applications` / `/usr/share/applications`
#     是 .desktop 入口的**标准系统位置**，本来就该在那儿；
#   · `tools/media.py` 的 `~/whisper-models/…` 是**外部 CLI 的模型约定路径**（只读，装不上会如实报错）。
# 新出现一个"盘外持久路径"→ 立刻红：提醒"这份数据不跟着盘走"。
# [2026-11-10 双源收口] 原字面量 20（落后事实源 21）已删，只从事实源取。
# 这就是「护栏自己有个洞、且洞只在异常路径上打开」的那一处：import 失败时
# 20 会让判定比真值更严 —— 但**方向不可依赖**，下一次可能变宽。
# [2026-11-07 加] 数据根环境变量守卫（`scripts/root_env_audit.py`）。
# 由来：`os.environ.setdefault("XLLY_DATA", tempfile.mkdtemp(...))` 在
# `run_tests.bat`（恒设 XLLY_DATA）下**不覆盖**共享根 → 测试把 `goal_state.json`
# 写进共享根/真实根；而实参先求值又让 `mkdtemp` 白建目录（孤儿）。
# 注意两件事**不许合并**：改强制赋值消灭「污染 + 孤儿」，
# **泄漏一分不减**（目录仍然不清理，只是从"白建的孤儿"变成"用过就扔的垃圾"）。
# 基线是**带清单的棘轮**：建线 38 → 批 1 后 34 → 批 2 后 25 → 批 3 后 0（只许降）。
# [2026-11-10 双源收口] 字面量已删，只从事实源取。
# 会写目标状态却没把 XLLY_DATA 指向私有目录的测试文件数：建线 11 → 批 1 后 7 → 批 2 后 0。
# [2026-11-10 双源收口] 字面量已删，只从事实源取。

# [2026-10-16] 基线**单一事实源**：CLI 的 `/audit` 命令也要用同一批数字判"超没超线"，
# 于是真值挪到 `scripts/audit_baselines.py`，谁用谁 import，**不许各写一份**。
#
# [2026-11-10 双源收口] 本文件**不再保留任何镜像字面量**。判据一句话：
# **绿门禁必须等于真绿，「没查」不许长得像「查过了」。**
# 因此 import 失败不再"退回旧数字继续判"，而是由 `main()` 开头直接判红退出（rc=2）：
# 宁可红得刺眼，也不要绿得可疑。历史教训：兜底字面量 20 落后事实源 21，
# 异常路径上判定会悄悄换成另一把尺，而日志里没有任何提示。
_BASELINE_IMPORT_ERROR = ""
try:
    _sp0 = os.path.join(ROOT, "scripts")
    if _sp0 not in sys.path:
        sys.path.insert(0, _sp0)
    import audit_baselines as _AB                               # noqa: E402
    BASELINE_ORPHAN_D1 = _AB.ORPHAN_D1
    BASELINE_ORPHAN_D2 = _AB.ORPHAN_D2
    BASELINE_ORPHAN_CONFIRMED = _AB.ORPHAN_CONFIRMED
    BASELINE_ORPHAN_WRAPPERS = _AB.ORPHAN_WRAPPERS
    BASELINE_SCHEMA_UNDECLARED = _AB.SCHEMA_UNDECLARED
    BASELINE_CONFIG_UNREGISTERED = _AB.CONFIG_UNREGISTERED
    BASELINE_SILENT_EMPTY = _AB.SILENT_EMPTY
    BASELINE_OUTSIDE_PATHS = _AB.OUTSIDE_PATHS
    BASELINE_ROOT_ENV_SETDEFAULT = _AB.ROOT_ENV_SETDEFAULT
    BASELINE_GOAL_WRITER_SHARED_ROOT = _AB.GOAL_WRITER_SHARED_ROOT
    BASELINE_ORPHAN_UNTRIAGED = _AB.ORPHAN_UNTRIAGED
    BASELINE_ORPHAN_TRIAGED_STALE = _AB.ORPHAN_TRIAGED_STALE
    KNOWN_UNWIRED_KEYS = _AB.KNOWN_UNWIRED_KEYS
except Exception as _e_ab:                                      # noqa: BLE001
    _BASELINE_IMPORT_ERROR = "%s: %s" % (type(_e_ab).__name__, _e_ab)
    (BASELINE_ORPHAN_D1, BASELINE_ORPHAN_D2, BASELINE_ORPHAN_CONFIRMED,
     BASELINE_ORPHAN_WRAPPERS, BASELINE_SCHEMA_UNDECLARED,
     BASELINE_CONFIG_UNREGISTERED, BASELINE_SILENT_EMPTY,
     BASELINE_OUTSIDE_PATHS, BASELINE_ROOT_ENV_SETDEFAULT,
     BASELINE_GOAL_WRITER_SHARED_ROOT, BASELINE_ORPHAN_UNTRIAGED,
     BASELINE_ORPHAN_TRIAGED_STALE, KNOWN_UNWIRED_KEYS) = (None,) * 13

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def check_list(name, cond, items, fmt=str, sample=6):
    """清单型判定：**总数永远进日志**；判红全量输出，判绿才抽样。

    [2026-11-10] 原来普遍写 `check(..., items[:5])` —— 判红时第 6 条起在日志里
    根本不存在，"账面对、实际不对"就是这么长出来的。
    """
    if not _testpath.emit_list(name, cond, items, fmt, sample):
        FAILS.append(name)


def _head_tree():
    """把 **HEAD 提交树**导出到临时目录；返回 `(扫描根, commit, 错误)`。

    [2026-11-10 前置修·读数基准] 门禁原先 `_oa.scan(ROOT)` 读的是**工作树**。
    并行开发期工作树混着别的线未提交的瞬时态（行数、符号都在漂），于是同一份
    代码在两个人屏幕上会给出不同读数 —— 本轮四条线都撞到过同一个 `render_table: 123`。
    所以清单型读数一律取自提交树；工作树读数只许用于本地自查，**不进任何清单**。

    复用 `scripts/d2_at_commit.export_tree`（`git archive`，只读 Git 对象，
    不 checkout、不改索引、不动工作树），保证「给定 commit 可重放」只有一份实现。
    """
    try:
        proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
    except Exception as e:                                       # noqa: BLE001
        return None, "", "git rev-parse HEAD 执行失败：%s: %s" % (type(e).__name__, e)
    if proc.returncode != 0:
        return None, "", "git rev-parse HEAD rc=%s：%s" % (
            proc.returncode, (proc.stderr or "").strip()[-160:])
    rev = (proc.stdout or "").strip()
    if not rev:
        return None, "", "git rev-parse HEAD 没有输出"
    tmp = tempfile.mkdtemp(prefix="xlly-gate-head-")
    try:
        import d2_at_commit as _d2c
        ok, err = _d2c.export_tree(rev, os.path.join(tmp, "tree"))
    except Exception as e:                                       # noqa: BLE001
        shutil.rmtree(tmp, ignore_errors=True)
        return None, rev, "导出提交树失败：%s: %s" % (type(e).__name__, e)
    if not ok:
        shutil.rmtree(tmp, ignore_errors=True)
        return None, rev, err or "git archive 失败（revision 不存在或缺目录）"
    return os.path.join(tmp, "tree"), rev, ""


def _orphan_negctl(_oa):
    """孤儿判据的**双向**负向对照（临时树，不碰真实仓库、不读真实代码）。

    [2026-11-10 修·绑定层同名] 由来：`_bindings` 返回 dict，同一文件里同名被 import
    两次时后写覆盖先写，前一次绑定连同它的调用点一起消失（实仓库里
    `server/routes_webui.py:93` 的 `compile_nlp` 被 `:123` 遮掉，`,:99` 明明在调）。
    修成「有序列表 + 行窗口」以后，这里必须**同时**钉住两侧：

      · 放行侧：同名两次绑定、两个窗口里各有调用 → **两个定义都算 prod**；
        绑定的窗口按「导入行 → 下一次同名重绑行之前」切，不是"名字在文件里出现过"；
      · 拦截侧：同名多次但只有一条绑定的窗口里有调用 → **其余定义仍判零引用**。
        只验放行侧会把判据放宽成"名字出现过就算引用"，那 106 条旧假警报会一起
        翻成"有引用"——读数看着变好，实际是把尺子拆了。
      · 纯再导出（`from .e import k as k` + `__all__`）不给原符号作 prod 证；
      · 动态导入 `X = __import__(f"…{name}", fromlist=[…])` + `X.N` → prod；
      · 但这条前缀**不许越界**：前缀覆盖不到的同名符号仍然零引用。

    断言全部落在 `scan()` 的 prod 桶上 —— 那是"这条符号有没有被产品代码用"的唯一出口。
    """
    files = {
        "xlly_harness/__init__.py": "",
        # ── 同名 + 两次绑定、两个窗口都用到 ──────────────────────
        "xlly_harness/a.py": "def f():\n    return 'a'\n",
        "xlly_harness/b.py": "def f():\n    return 'b'\n",
        "xlly_harness/use_both.py": (
            "from .a import f\n"
            "\n"
            "def early():\n"
            "    return f()\n"
            "\n"
            "def late():\n"
            "    from .b import f\n"
            "    return f()\n"),
        # ── 同名 + 只绑定一次：另一个定义必须仍判零引用 ──────────
        "xlly_harness/c.py": "def h():\n    return 'c'\n",
        "xlly_harness/d.py": "def h():\n    return 'd'\n",
        "xlly_harness/use_one.py": (
            "from .c import h\n"
            "\n"
            "def go():\n"
            "    return h()\n"),
        # ── 纯再导出：`e::k` 只被搬了一次，没人真用 ───────────────
        "xlly_harness/e.py": "def k():\n    return 'e'\n",
        "xlly_harness/reexport.py": (
            "from .e import k as k\n"
            "__all__ = [\"k\"]\n"),
        # ── 动态导入后属性调用 ───────────────────────────────────
        "xlly_harness/cap/__init__.py": "",
        "xlly_harness/cap/plug.py": "def health():\n    return 'plug'\n",
        "xlly_harness/cap/loader.py": (
            "def health_all():\n"
            "    out = {}\n"
            "    for name in ('plug',):\n"
            "        mod = __import__(f'xlly_harness.cap.{name}', fromlist=['health'])\n"
            "        out[name] = mod.health()\n"
            "    return out\n"),
        # 同名第三处，但在 `xlly_harness.cap.` 前缀之外 → 不许被上面那条放行
        "xlly_harness/far.py": "def health():\n    return 'far'\n",
    }
    tmp = tempfile.mkdtemp(prefix="xlly-negctl-orphan-")
    try:
        for rel, body in files.items():
            path = os.path.join(tmp, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            io.open(path, "w", encoding="utf-8", newline="\n").write(body)
        res = _oa.scan(tmp)
        prod = {x["key"] for x in res["prod"]}
        bucket = {}
        for b in ("D1", "D2", "D3", "prod"):
            for x in res[b]:
                bucket[x["key"]] = b
        _show = lambda x: "%s=%s" % (x, bucket.get(x, "缺失"))
        # 放行侧
        _both = ["xlly_harness/a.py::f", "xlly_harness/b.py::f"]
        check_list("同名重绑：两次绑定的调用点都要算 prod",
                   all(x in prod for x in _both),
                   [x for x in _both if x not in prod], fmt=lambda x: _show(x))
        # 拦截侧
        _one = "xlly_harness/d.py::h"
        check_list("同名只命中一条：另一个定义仍判零引用",
                   _one not in prod, [_one] if _one in prod else [],
                   fmt=lambda x: _show(x))
        _re = "xlly_harness/e.py::k"
        check_list("纯再导出不给原符号作 prod 证",
                   _re not in prod, [_re] if _re in prod else [],
                   fmt=lambda x: _show(x))
        # 动态导入
        _dyn = "xlly_harness/cap/plug.py::health"
        check_list("动态导入后属性调用算 prod",
                   _dyn in prod, [_dyn] if _dyn not in prod else [],
                   fmt=lambda x: _show(x))
        _far = "xlly_harness/far.py::health"
        check_list("动态导入前缀不许越界放行",
                   _far not in prod, [_far] if _far in prod else [],
                   fmt=lambda x: _show(x))
        # 兜底：临时树的公开符号数是**构造常量**，对不上说明对照本身空转了
        check("临时树符号数与构造一致（防止对照空转）",
              res["total"] == 11, res["total"])
        # [2026-11-13 提速] 合并遍历的等价性：同一棵树上三种调用必须逐字段相同
        _orphan_pair_equiv(_oa, tmp, "合成树", deep_env=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _orphan_pair_equiv(_oa, root, label, deep_env=True):
    """合并遍历（`scan_and_qualified`）与分别调用**逐字段等价**的断言。

    [2026-11-13 提速·等价证明] 门禁为了省一遍提交树扫描，改用
    `scan_and_qualified()` 一次产出两套清单。省时间的前提是**结果不变**：
    这里对同一棵树跑三种调用，要求 `pair["scan"] == scan()` 且
    `pair["qualified"] == qualified_orphans()` 完全相等（含顺序、含
    `parse_failed`、含 `how_to_read` / `note`）。

    · 合成树（`_orphan_negctl` 里那棵）**每次必跑**：它覆盖同名重绑、
      纯再导出、动态导入前缀越界 —— 正是两个清单分叉最多的形态；
    · 真提交树的深度对照会多扫两遍（+40s 量级），用 `XLLY_ORPHAN_EQUIV=1`
      手动打开；默认关闭，不把一次验证成本变成每次提交的成本。
    """
    if deep_env and os.environ.get("XLLY_ORPHAN_EQUIV") != "1":
        return False
    pair = _oa.scan_and_qualified(root)
    solo_scan = _oa.scan(root)
    solo_qual = _oa.qualified_orphans(root)

    def _diff(got, want):
        if got == want:
            return []
        keys = sorted(set(got) | set(want))
        return ["%s: 合并=%r 单跑=%r" % (k, got.get(k), want.get(k))
                for k in keys if got.get(k) != want.get(k)]

    _d1 = _diff(pair.get("scan") or {}, solo_scan)
    _d2 = _diff(pair.get("qualified") or {}, solo_qual)
    check_list("合并遍历与单跑结果一致·scan（%s）" % label, not _d1, _d1,
               fmt=lambda s: s[:160])
    check_list("合并遍历与单跑结果一致·qualified（%s）" % label, not _d2, _d2,
               fmt=lambda s: s[:160])
    return True


def write_shape_sample():
    """只跑“写失败值没人看”的合成样本及其清理，供快速回归复用。

    全仓 `write_shape_gaps()` 仍由 main 单独执行；这里不重复昂贵的全树扫描。
    """
    import tempfile as _tf2
    import silent_swallow_audit as _ssa
    _d2 = track(_tf2.mkdtemp(prefix="xlly-ssa-"))
    try:
        _sp6 = os.path.join(_d2, "sample.py")
        with open(_sp6, "w", encoding="utf-8") as _f6:
            _f6.write(
                "def a(p, d):\n"
                "    if not _write_json(p, d):\n"
                "        return ''\n"
                "    return 'ok'\n"
                "def c(p, d):\n"
                "    if not os.path.exists(p) or not _write_json(p, d):\n"
                "        return ''\n"
                "def e(p, d):\n"
                "    ok, why = save_text(p, 'x')\n"
                "    return True\n"
                "def b(p, d):\n"
                "    if not _write_json(p, d):\n"
                "        _qnote(RuntimeError('x'), 'tag')\n"
                "        return ''\n"
                "    return 'ok'\n")
        _self = _ssa.write_shape_gaps([_sp6])
        check("形态②判据能检出（防判据退化成空转）",
              _self.get("count", 0) >= 3, _self.get("count"))
        return _ssa
    finally:
        # 合成样本不是历史证据；留在这里会被结构门当成顶层临时目录。
        rmtree_report(_d2)


def parse_failure_sample():
    """只跑坏语法文件的解析失败探针及其清理；返回两个审计器供全仓复用。"""
    import tempfile as _tf3
    import silent_swallow_audit as _ssa3
    import portable_path_audit as _ppa3
    _d3 = track(_tf3.mkdtemp(prefix="xlly-badpy-"))
    try:
        _bp = os.path.join(_d3, "broken.py")
        with open(_bp, "w", encoding="utf-8") as _f7:
            _f7.write("def f(:\n    pass\n")
        _bad_s = _ssa3.scan([_bp]).get("parse_failed") or []
        _bad_p = _ppa3.scan([_bp]).get("parse_failed") or []
        check("静默跳过计数器能检出坏文件（防空转）",
              len(_bad_s) >= 1 and len(_bad_p) >= 1, (len(_bad_s), len(_bad_p)))
        return _ssa3, _ppa3
    finally:
        rmtree_report(_d3)


def main():
    if _BASELINE_IMPORT_ERROR:
        print("  [!!] 无法取得事实源 scripts/audit_baselines.py：%s"
              % _BASELINE_IMPORT_ERROR)
        print("  [!!] 本次不构成验证：基线守卫全部未执行，按失败处理（不是豁免）。")
        return 2
    scanner = os.path.join(ROOT, "bugscan", "static_scan.py")
    _scanner_present = os.path.isfile(scanner)
    if not _scanner_present:
        # 0.34 起 bugscan/ 是本地开发工具，不进仓库；CI 不拿不存在的文件假装扫描。
        # 2026-10-25 两处收紧：
        #   a) 不再整个 return 0 —— 否则 clone/CI（无 bugscan）里基线守护全失效，
        #      违反"任何机器结果等价"。只跳扫描器段，其余基线检查（孤儿/配置/
        #      静默/退役模块等）照常跑。
        #   b) "扫描器存在"不再是失败断言 —— 缺 bugscan 已由 [skip-env] 豁免，
        #      把它当失败等于豁免被自己推翻（sim 干净副本实测 rc1）。
        #      改为 [i] 信息 + [skip-env] 标记（run_quick strict 下豁免）。
        print("  [i] bugscan/static_scan.py 未跟踪（本地开发工具，非产品依赖）；"
              "扫描器段跳过，其余基线检查继续")
        print("  [skip-env] bugscan/static_scan.py 缺失")
    else:
        p = subprocess.run([sys.executable, scanner], cwd=ROOT, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=900)
        findings_path = os.path.join(ROOT, "bugscan", "static_findings.json")
        check("扫描器跑完且产出结果", os.path.isfile(findings_path),
              (p.returncode, (p.stderr or "")[-160:]))
        try:
            rows = json.load(io.open(findings_path, encoding="utf-8"))
        except Exception as e:                                       # noqa: BLE001
            check("结果可读", False, e)
            return 1
        # [2026-10-11 加] 语法错误也必须为 0：脚本类文件不被测试导入，
        # 语法错会静默溜过测试套件（本会话踩过一次），但扫描看得见。
        syn = [x for x in rows if x.get("rule") == "syntax-error"]
        def _scan_fmt(x):
            return "%s:%s %s" % (str(x.get("file")).split(os.sep)[-1], x.get("line"),
                                 str(x.get("snippet"))[:60])
        check_list("全仓没有 syntax-error", not syn, syn, fmt=_scan_fmt)
        undef = [x for x in rows if x.get("rule") == "undefined-name"]
        check_list("undefined-name 不超基线（%d 处）" % BASELINE_UNDEFINED,
                   len(undef) <= BASELINE_UNDEFINED, undef, fmt=_scan_fmt)
        total_undef = len(undef)
        print("  （本轮扫描共 %d 条发现，其中 undefined-name %d 条）" % (len(rows), total_undef))

    # [2026-10-16 加] 退役模块不许被"活代码"import。
    # 由来：`xlly_harness/web/server.py` 顶部自己写着「[已弃用 2026-10-01] …… 新代码请勿
    # 在此添加路由」，`web/__init__.py` 甚至把它列在「因此删除」清单里 —— 但文件还在，
    # 而且里面留着**第二份 SSE 实现**（硬编码 temperature、用 `_post_json` 的默认重试）。
    # 它一旦被重新 import，"活路径唯一 SSE 实现"就又不成立了（这正是 llm/client 那条
    # 修不干净的原因）。所以这里钉死：活代码里不许出现对它的 import。
    pkg = os.path.join(ROOT, "xlly_harness")
    bad = []
    for dp, dn, fn in os.walk(pkg):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            if not f.endswith(".py"):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, pkg).replace(os.sep, "/")
            if rel.startswith("web/"):
                continue          # 它自己内部引用自己不算
            txt = io.open(p, encoding="utf-8", errors="replace").read()
            for m in re.finditer(r"^\s*(?:from|import)\s+[^\n]*\bweb\b[^\n]*\bserver\b",
                                 txt, re.M):
                bad.append((rel, m.group(0).strip()[:60]))
    check_list("退役模块 web/server 没有被活代码 import", not bad, bad,
               fmt=lambda t: "%s %s" % t)

    # [2026-10-16 加] HANDOFF 的**子标题不许孤挂**：`### A.B` 必须属于最近的
    # 阿拉伯数字上层标题 `## A.`。
    # 由来：本会话里有两次"改文档时 `old_string` 锚点写太长、把下一节的一级标题
    # 吃掉"，于是那一节的 `### N.1` 直接挂到了前一节下面（节序倒挂、读者找不到节）。
    # 为什么不能查"节号唯一/递增"：这份文档是编年史，**编号会按接手轮次重启**
    # （`## 12.` 在不同年代各出现一次），而且还有**中文序号**风格（`## 十、`）——
    # 我第一版判据就这么误报过 10 处（`### 10.x` 其实属于 `## 十、`）。
    # 所以只在"最近的上层标题是阿拉伯数字"时校验，并且**自检判据本身有效**。
    def _orphans(lines):
        cur = None          # (风格, 号)：风格 'ar' | 'other'
        out = []
        for i, ln in enumerate(lines, 1):
            m1 = re.match(r"^##\s+(\d+)\.", ln)
            if m1:
                cur = ("ar", int(m1.group(1)))
                continue
            if re.match(r"^##\s", ln):                 # 中文序号等其它风格
                cur = ("other", None)
                continue
            m2 = re.match(r"^###\s+(\d+)\.", ln)
            if m2 and cur and cur[0] == "ar" and int(m2.group(1)) != cur[1]:
                out.append((i, int(m2.group(1)), cur[1], ln.strip()[:60]))
        return out

    ho = os.path.join(ROOT, "HANDOFF.md")
    if os.path.exists(ho):
        _lines = io.open(ho, encoding="utf-8", errors="replace").read().splitlines()
        _bad = _orphans(_lines)
        check_list("HANDOFF 子标题不孤挂（### A.B 属于 ## A.）", not _bad, _bad,
                   fmt=lambda t: "第 %d 行：### %d.%d（上层 ## %d）  %s"
                   % (t[0], t[1], t[1], t[2], t[3]))
        # 自检：把一节标题抽掉，判据必须能报出来（否则这条守卫等于空转）
        _demo = ["## 1. 甲", "### 1.1 子", "## 2. 乙", "### 1.9 挂错了", "## 十、丙",
                 "### 10.1 属于中文序号，不算错"]
        check("孤挂判据自检有效", len(_orphans(_demo)) == 1, _orphans(_demo))

    # [2026-10-16 加] 孤儿公开符号不许增长（the "有实现没接线" 类）
    _scan_tmp = ""
    try:
        _sp = os.path.join(ROOT, "scripts")
        if _sp not in sys.path:
            sys.path.insert(0, _sp)
        import orphan_audit as _oa
        # [2026-11-10 前置修·读数基准] 只认**提交树**读数。
        _scan_root, _scan_rev, _scan_err = _head_tree()
        check("门禁读数基准可用（HEAD 提交树已导出）",
              _scan_root is not None, _scan_err or _scan_rev[:12])
        if _scan_root is None:
            # 不许退回工作树：并行线的未提交瞬时态会混进清单（见 `_head_tree` 注释）。
            raise RuntimeError("无法取得提交树读数：%s" % _scan_err)
        _scan_tmp = os.path.dirname(_scan_root)
        print("  [i] 本次读数取自提交树 `%s`（工作树仅供本地自查，不进清单）"
              % _scan_rev)
        # [2026-11-13 提速] 一次 `_collect` + `_attribution` 出两套清单；
        # 等价性由 `_orphan_pair_equiv` 钉住（合成树每次必跑，真树可深验）。
        _pair = _oa.scan_and_qualified(_scan_root)
        _r = _pair["scan"]
        _q = _pair["qualified"]
        check("孤儿审计跑得起来（公开符号数 > 0）",
              bool(_r.get("total")), _r.get("total"))
        check_list("D2 未接线候选不超基线（%d）" % BASELINE_ORPHAN_D2,
                   len(_r["D2"]) <= BASELINE_ORPHAN_D2,
                   _r["D2"], fmt=lambda x: "%s  (%s:%s)"
                   % (x["name"], x.get("file", "?"), x.get("line", "?")))
        check_list("D1 死码候选不超基线（%d）" % BASELINE_ORPHAN_D1,
                   len(_r["D1"]) <= BASELINE_ORPHAN_D1,
                   _r["D1"], fmt=lambda x: "%s  (%s:%s)"
                   % (x["name"], x.get("file", "?"), x.get("line", "?")))
        # [2026-10-16 加] 限定名分析：把"通用名撞车"掩盖住的孤儿也数进来
        # —— 清单已在上面同一遍扫描里产出（`_pair["qualified"]`），不再重扫。
        check_list("确认孤儿·真逻辑（限定名法）不超基线（%d）" % BASELINE_ORPHAN_CONFIRMED,
                   len(_q["confirmed"]) <= BASELINE_ORPHAN_CONFIRMED,
                   _q["confirmed"], fmt=lambda x: x["name"], sample=6)
        check_list("确认孤儿·转调壳不超基线（%d）" % BASELINE_ORPHAN_WRAPPERS,
                   len(_q.get("confirmed_wrappers") or []) <= BASELINE_ORPHAN_WRAPPERS,
                   _q.get("confirmed_wrappers") or [], fmt=lambda x: x["name"],
                   sample=6)
        check("豁免项也算得出来（防判据退化成空转）",
              len(_q["decorated"]) > 0 and len(_q["by_string"]) > 0,
              (len(_q["decorated"]), len(_q["by_string"])))
        # [2026-11-06 加] 别名导入也算引用：`from m import foo as _foo` 后调 `_foo()`
        # 时原名不进 ast.Name（`lite_only` 曾因此被误判成 D2）。这条防止口径回退。
        check("别名导入算引用（防 D2 假阳性）",
              "foo" in _oa._ids("from m import foo as _foo\n_foo()"),
              sorted(_oa._ids("from m import foo as _foo\n_foo()")))
        # [2026-11-10 B] 字符串证据口径：**整串**是标识符/点分路径才算引用。
        # 散文里的普通单词（i18n 英文句子里的 `configure`）不得给任何符号作证；
        # `getattr(mod, "orphan_fn")` / `importlib.import_module("pkg.mod")`
        # 这类动态引用必须继续算数。
        _str_cases = (
            ('x = "please configure the file"', "configure", False),
            ('x = "configure"', "configure", True),
            ('x = "pkg.mod.func"', "func", True),
            ('getattr(mod, "orphan_fn")', "orphan_fn", True),
            ('importlib.import_module("pkg.mod")', "mod", True),
        )
        _str_bad = [(src, nm, want, nm in _oa._ids(src))
                    for src, nm, want in _str_cases
                    if (nm in _oa._ids(src)) != want]
        check_list("字符串证据口径自检（散文不算、整串算）",
                   not _str_bad, _str_bad,
                   fmt=lambda t: "%r 期望 %s 实得 %s" % (t[0], t[2], t[3]))
        check("i18n / 基线清单的字符串不计证据",
              (not _oa._string_evidence_ok("xlly_harness/i18n.py"))
              and (not _oa._string_evidence_ok("xlly_harness/i18n_data/pt.py"))
              and (not _oa._string_evidence_ok("tests/platform_concentration_test.py"))
              and _oa._string_evidence_ok("xlly_harness/tools/files.py"),
              [_oa._string_evidence_ok(x) for x in (
                  "xlly_harness/i18n.py", "xlly_harness/i18n_data/pt.py",
                  "tests/platform_concentration_test.py", "xlly_harness/tools/files.py")])
        # 回归点（2026-10-16）：`memory/user_model/__init__.py` 的 `note_tool`
        # 确实被 `agent/loop.py:1460` 调（`from ..memory import user_model as _um`）。
        # 若 `_dotted()` 又把 `__init__.py` 算成 `包.__init__`（模块路径对不上导入绑定），
        # 所有包内符号都会被误判成孤儿 —— 这一条会立刻红。
        _orphan_names = {x["name"] for x in
                         (list(_q["confirmed"]) + list(_q.get("confirmed_wrappers") or []))}
        check_list("包内(__init__)符号归属正确：note_tool 不应被当成孤儿",
                   "note_tool" not in _orphan_names, sorted(_orphan_names),
                   sample=8)
        # [2026-10-16 加] 候选与**待办**分账：真逻辑孤儿里还没逐个核实过的才是活。
        # 基线就是"待办清单长度"：核一个降一个，只许往下走。
        # [2026-11-10 双源收口] 不再二次 import、不再有 74/0 兜底：
        # 事实源已在文件顶部统一取过，取不到时 main() 早就 rc=2 退出了。
        _bu, _bs = BASELINE_ORPHAN_UNTRIAGED, BASELINE_ORPHAN_TRIAGED_STALE
        check_list("孤儿·待核实（待办长度）不超基线（%d）" % _bu,
                   len(_q.get("untriaged") or []) <= _bu,
                   _q.get("untriaged") or [], fmt=lambda x: x["name"])
        # 清单不许与现实脱节（本项目最常见的毛病；清单里写了、但它已不在孤儿里）
        check_list("已核实清单没有过时条目",
                   len(_q.get("stale_triaged") or []) <= _bs,
                   _q.get("stale_triaged") or [], sample=6)
        # [2026-10-16 加] **解析失败必须为 0**：以前带 UTF-8 BOM 的文件会被 `ast.parse`
        # 静默拒掉、整份隐形（`agents_lang/service.py` 就这样藏了它引用的两个函数，
        # 害得我把它们误判成孤儿）。现在读源码统一 `utf-8-sig`，并把失败记账报出来。
        check_list("孤儿审计：没有文件因解析失败被跳过（D1/D2 侧）",
                   not (_r.get("parse_failed") or []),
                   _r.get("parse_failed") or [], sample=4)
        check_list("孤儿审计：没有文件因解析失败被跳过（限定名侧）",
                   not (_q.get("parse_failed") or []),
                   _q.get("parse_failed") or [], sample=4)
        # [2026-11-10 修·绑定层同名] 判据的双向负向对照（临时树）。
        # 只验"7 条放行"会把尺子拆了：同一判据必须仍然挡住 106 条旧假警报。
        _orphan_negctl(_oa)
    except Exception as _e_oa:                                  # noqa: BLE001
        check("孤儿审计可导入并跑完", False, _e_oa)
    finally:
        if _scan_tmp:
            shutil.rmtree(_scan_tmp, ignore_errors=True)

    print("[T0] 基线口径")
    check("基线取自单一事实源 scripts/audit_baselines.py",
          _BASELINE_IMPORT_ERROR == "", _BASELINE_IMPORT_ERROR)

    # [2026-10-16 加] 工具表 ↔ 实现签名 不许漂移（发给模型的 schema 必须能真的执行）
    try:
        _sp2 = os.path.join(ROOT, "scripts")
        if _sp2 not in sys.path:
            sys.path.insert(0, _sp2)
        import tool_schema_audit as _tsa
        _t = _tsa.scan()
        check("工具 schema 对账跑得起来（有工具）",
              _t.get("checked", 0) > 100, _t.get("checked"))
        check_list("A) 没有「schema 声明了、函数没有」",
                   not _t.get("A_schema_only"), _t.get("A_schema_only") or [],
                   sample=4)
        check_list("B) 没有「schema 说必填、函数没这个参数」",
                   not _t.get("B_missing_required"),
                   _t.get("B_missing_required") or [], sample=4)
        check_list("C) 「函数有、schema 没声明」不超基线（%d）" % BASELINE_SCHEMA_UNDECLARED,
                   len(_t.get("C_undeclared") or []) <= BASELINE_SCHEMA_UNDECLARED,
                   _t.get("C_undeclared") or [], fmt=lambda x: x["name"], sample=6)
    except Exception as _e_tsa:                                 # noqa: BLE001
        check("工具 schema 对账可导入并跑完", False, _e_tsa)

    # [2026-10-16 加] 配置反向核对：映射出来的常量有人用、DEFAULTS 的键有人读
    try:
        _sp3 = os.path.join(ROOT, "scripts")
        if _sp3 not in sys.path:
            sys.path.insert(0, _sp3)
        import config_consumer_audit as _cca
        _c = _cca.scan(ROOT)
        check("配置反向核对跑得起来（常量映射 > 50 个）",
              _c.get("pairs", 0) > 50, _c.get("pairs"))
        check_list("没有「映射了却零引用」的常量",
                   not _c.get("unused"), _c.get("unused") or [],
                   fmt=lambda x: x["const"], sample=4)
        _noread = sorted(x["key"] for x in (_c.get("no_read") or []))
        # [2026-10-26] 4 个已知未接线键已全部接线，保留集为空：期望「一个都没有」。
        check("没有任何读形态的配置键（已知未接线键已清零）",
              _noread == sorted(KNOWN_UNWIRED_KEYS), _noread)
    except Exception as _e_cca:                                 # noqa: BLE001
        check("配置反向核对可导入并跑完", False, _e_cca)

    # [2026-10-16 加] 配置**登记**对账：apply() 读的键有没有登记进 DEFAULTS
    try:
        _sp4 = os.path.join(ROOT, "scripts")
        if _sp4 not in sys.path:
            sys.path.insert(0, _sp4)
        import config_registration_audit as _cra
        _reg = _cra.scan(ROOT)
        check("配置登记对账跑得起来（读到 >50 个键）",
              _reg.get("pairs", 0) > 50, _reg.get("pairs"))
        _miss = _reg.get("missing") or []
        check_list("未登记的键不超基线（%d）" % BASELINE_CONFIG_UNREGISTERED,
                   len(_miss) <= BASELINE_CONFIG_UNREGISTERED, _miss,
                   fmt=lambda x: "%s.%s" % (x["section"], x["key"]), sample=8)
    except Exception as _e_cra:                                 # noqa: BLE001
        check("配置登记对账可导入并跑完", False, _e_cra)

    # [2026-10-16 加] 静默吞异常：不许新增「把失败伪装成空结果」
    try:
        _sp5 = os.path.join(ROOT, "scripts")
        if _sp5 not in sys.path:
            sys.path.insert(0, _sp5)
        import silent_swallow_audit as _ssa
        _sil = _ssa.scan()
        _se = [x for x in (_sil.get("items") or [])
               if x.get("silent_empty") and not x.get("marked_ok")]
        check("静默吞扫描跑得起来（有 except）", _sil.get("count", 0) > 20, _sil.get("count"))
        check_list("「伪装成空结果」不超基线（%d）" % BASELINE_SILENT_EMPTY,
                   len(_se) <= BASELINE_SILENT_EMPTY, _se,
                   fmt=lambda x: "%s:%d" % (x["file"].split("/")[-1], x["line"]),
                   sample=8)
        check("记忆路径（history_db）没有静默空结果",
              not [x for x in _se if "history_db" in x["file"]],
              [x["file"] for x in _se if "history_db" in x["file"]])
        # 断点（续跑的唯一依据）的**持久化路径**也不许把"坏了"伪装成"没有"。
        # 精确到函数名：归一化兜底（_subtasks_of/_tail/...）返回空是合理的，不算。
        _critical = {"load", "listing", "save", "save_progress", "autosave",
                     "delete", "prune", "get"}
        _tc_bad = [x for x in _se
                   if "task_checkpoint" in x["file"] and x.get("func") in _critical]
        check("断点的持久化路径没有「静默空结果」", not _tc_bad,
              ["%s:%s" % (x["file"], x.get("func")) for x in _tc_bad])

        # 形态②「写失败值没人看」（`if not save_text(...)` / `(ok, why)=...` 后没人看 ok）。
        # 第 27 轮就是靠人眼才发现自己只接了形态①（抛异常），所以这里同时钉两条：
        #   ① 判据**能检出**（合成样本必须报出来，防退化成空转）；
        #   ② 真仓库里为 0。
        _ssa = write_shape_sample()
        _g = _ssa.write_shape_gaps()
        check_list("形态②「写失败值没人看」在真仓库里为 0", _g.get("count") == 0,
                   _g.get("items") or [],
                   fmt=lambda x: "%s:%d" % (x["file"], x["line"]), sample=6)
    except Exception as _e_ssa:                                 # noqa: BLE001
        check("静默吞扫描可导入并跑完", False, _e_ssa)

    # [2026-10-16 加] **用户可见消息**里不许写死主目录路径。
    # 便携应用里这条尤其致命：U 盘布局下数据在**数据根**，写死 `~/` 会让人找错地方。
    # 由来：`health.py` 的医生输出（"看主目录下的 swallowed.log"）、`cli/repl.py`
    # 的报错提示（"看主目录下的 server.log"）都是这样 —— 用户照做找不到，
    # 只会以为功能坏了。`tools/repair_tools.py` 的 FIX_MAP 也是（算了 DATA_DIR 却没用）。
    #
    # 口径（第一版按"整文件出现"判，太粗：21 个文件里大多是**注释与兜底**）：
    #   只钉 `print`/`_ok`/`_fail`/`_warn` 这类**给人看的消息**里写死的 `~/….xlly_harness/`；
    #   参数化写法（`"… %s" % real_path`）不算 —— 那正是修法。
    _MSG_FNS = ("print", "_ok", "_fail", "_warn", "warning")
    # 还要看**关键字实参**形态：`rep.add(..., suggestion="删除 ~/.xlly_harness/memory.db")`
    # —— 第 29 轮只查了 print/_ok 这类调用，`boot/health.py` 的建议文案就这么溜过去了。
    _MSG_KW = ("suggestion", "detail", "message", "hint", "fix", "reason")
    try:
        import ast as _ast
        _pkg = os.path.join(ROOT, "xlly_harness")
        _badmsg = []
        for _dp, _dn, _fn in os.walk(_pkg):
            _dn[:] = [d for d in _dn if d != "__pycache__"]
            for _f in _fn:
                if not _f.endswith(".py"):
                    continue
                _p = os.path.join(_dp, _f)
                _src = open(_p, encoding="utf-8", errors="replace").read()
                try:
                    _tree = _ast.parse(_src)
                except SyntaxError:
                    continue
                for _node in _ast.walk(_tree):
                    if not isinstance(_node, _ast.Call):
                        continue
                    _fn2 = (getattr(_node.func, "id", None)
                            or getattr(_node.func, "attr", None) or "")
                    _segs = []
                    if _fn2 in _MSG_FNS:
                        _segs.append(_ast.get_source_segment(_src, _node) or "")
                    for _kw in _node.keywords or []:
                        if _kw.arg in _MSG_KW:
                            _segs.append(_ast.get_source_segment(_src, _kw.value) or "")
                    for _seg in _segs:
                        if "~/.xlly_harness/" in _seg and "%s" not in _seg:
                            _badmsg.append("%s:%d" % (
                                os.path.relpath(_p, _pkg).replace(os.sep, "/"),
                                _node.lineno))
        check_list("用户可见消息里没有写死的主目录路径", not _badmsg, _badmsg)
    except Exception as _e_path:                                # noqa: BLE001
        check("写死路径检查可跑完", False, _e_path)

    # [2026-10-16 加] 便携正确性：持久数据不许写到盘外（U 盘随身原则）
    try:
        _sp7 = os.path.join(ROOT, "scripts")
        if _sp7 not in sys.path:
            sys.path.insert(0, _sp7)
        import portable_path_audit as _ppa
        _pp = _ppa.scan()
        check("便携路径审计跑得起来", _pp.get("count", 0) > 0, _pp.get("count"))
        check_list("盘外持久路径不超基线（%d）" % BASELINE_OUTSIDE_PATHS,
                   _pp.get("count", 0) <= BASELINE_OUTSIDE_PATHS,
                   _pp.get("items") or [],
                   fmt=lambda x: "%s:%d" % (x["file"].split("/")[-1], x["line"]),
                   sample=8)
    except Exception as _e_ppa:                                 # noqa: BLE001
        check("便携路径审计可导入并跑完", False, _e_ppa)

    # [2026-10-16 加] 审计自身**静默跳过**：解析失败 / 签名读不到都必须为 0。
    # 由来：`agents_lang/service.py` 带 BOM 被 `ast.parse` 拒掉 → 整份文件隐形 →
    # 它引用的两个函数被误判成孤儿。"审计看起来扫过、其实漏了" 是最难发现的病。
    try:
        _ssa3, _ppa3 = parse_failure_sample()
        _skip_total = 0
        for _res3, _key3 in ((_ssa3.scan(), "parse_failed"),
                             (_ssa3.write_shape_gaps(), "parse_failed"),
                             (_ppa3.scan(), "parse_failed")):
            _skip_total += len((_res3 or {}).get(_key3) or [])
        try:
            import tool_schema_audit as _tsa3
            _skip_total += len((_tsa3.scan() or {}).get("sig_failed") or [])
        except Exception:                                        # noqa: BLE001
            pass
        check("审计自身没有静默跳过（真实仓库）", _skip_total == 0, _skip_total)
    except Exception as _e_skip:                                # noqa: BLE001
        check("静默跳过检查可跑完", False, _e_skip)

    # [2026-10-23 加·D5.4] 延迟 import "丢别名"守卫：函数体内 `import X`（无 as）
    # 却引用 `_X` → 原事故形态（`import uuid` 丢了 `as _uuid`，运行时 NameError，
    # 全量测试是绿的、静态扫描逮住）。守卫按函数为单位：
    #   函数内 import 了 X（无别名），同函数引用了 `_X` 且没引用 X 本身 → 红。
    # 2026-10-23 实测存量 0（uuid 事故早已修干净）；新代码出现即红。
    try:
        import ast as _ast2
        _pkg2 = os.path.join(ROOT, "xlly_harness")
        _lost_alias = []
        for _dp2, _dn2, _fn2 in os.walk(_pkg2):
            _dn2[:] = [d for d in _dn2 if d != "__pycache__"]
            for _f2 in _fn2:
                if not _f2.endswith(".py"):
                    continue
                _p2 = os.path.join(_dp2, _f2)
                _src2 = io.open(_p2, encoding="utf-8", errors="replace").read()
                try:
                    _tree2 = _ast2.parse(_src2)
                except SyntaxError:
                    continue
                for _node2 in _ast2.walk(_tree2):
                    if not isinstance(_node2, (_ast2.FunctionDef, _ast2.AsyncFunctionDef)):
                        continue
                    _imp2, _ref2 = set(), set()
                    for _child2 in _ast2.walk(_node2):
                        if _child2 is _node2:
                            continue
                        if isinstance(_child2, _ast2.Import):
                            for _a2 in _child2.names:
                                if not _a2.asname:
                                    _imp2.add(_a2.name.split(".")[0])
                        elif isinstance(_child2, _ast2.Name):
                            _ref2.add(_child2.id)
                        elif isinstance(_child2, _ast2.Attribute):
                            if isinstance(_child2.value, _ast2.Name):
                                _ref2.add(_child2.value.id)
                    for _im2 in _imp2:
                        if "_" + _im2 in _ref2 and _im2 not in _ref2:
                            _lost_alias.append("%s:%d import %s 但引用 _%s" % (
                                os.path.relpath(_p2, _pkg2).replace(os.sep, "/"),
                                _node2.lineno, _im2, _im2))
        check_list("延迟 import 丢别名（import X 却引用 _X）为 0",
                   not _lost_alias, _lost_alias, sample=6)
    except Exception as _e_alias:                                # noqa: BLE001
        check("延迟 import 丢别名检查可跑完", False, _e_alias)

    # [2026-11-07 加] 数据根环境变量守卫（`scripts/root_env_audit.py`）。
    # 两条独立判据，**不许合并成一个"泄漏"来讲**：
    #   ① 污染/孤儿：`environ.setdefault(XLLY_DATA, mkdtemp(...))` 在共享根下不覆盖
    #      （测试写进共享/真实根），且实参先求值让 mkdtemp 白建目录（孤儿）；
    #   ② 泄漏：目录建了永远不清理 —— **改强制赋值不影响这一项**，
    #      285 这个数不会因此下降，只是从"白建的孤儿"变成"用过就扔的垃圾"。
    # 基线是**带清单的棘轮**：只许降；失败必须列出 `文件:行号`；
    # 清单为空却超基线 = 计数口径与明细口径不一致，单列「口径异常」，绝不当作通过。
    def _ratchet_verdict(count, items, baseline):
        if count <= baseline:
            return "ok"
        return "anomaly" if not items else "over"

    def _report_ratchet(name, hits, baseline, key):
        print("[清单] %s：实测 %d 条（基线 %d，只许降不许升）"
              % (name, len(hits), baseline))
        for h in hits:
            extra = h.get(key) or ""
            if isinstance(extra, (list, tuple)):
                extra = ",".join(str(x) for x in extra)
            print("      %s:%s  %s" % (h["file"], h["line"], extra))
        verdict = _ratchet_verdict(len(hits), hits, baseline)
        if verdict == "anomaly":
            check("%s（口径异常：清单为空却超基线）" % name, False,
                  "计数=%d > 基线=%d，但明细 0 条 —— 计数与明细口径不一致"
                  % (len(hits), baseline))
            return
        check("%s 不超基线（%d）" % (name, baseline), verdict == "ok",
              "" if verdict == "ok"
              else "超基线 %d 条，见上清单" % (len(hits) - baseline))

    try:
        _sp8 = os.path.join(ROOT, "scripts")
        if _sp8 not in sys.path:
            sys.path.insert(0, _sp8)
        import root_env_audit as _rea
        _root_env = _rea.scan(ROOT)
        # 扫描面不许为空：SCANNED=0 时"0 命中"是假的（本项目踩过"看着扫过其实漏了"）。
        check("数据根审计真的扫到了测试文件",
              _root_env.get("scanned", 0) > 300, _root_env.get("scanned"))
        _re_skipped = (["parse_failed %s" % x for x in
                        (_root_env.get("parse_failed") or [])]
                       + ["unknown %s" % x for x in
                          (_root_env.get("unknown") or [])])
        check_list("数据根审计没有解析失败/非字面量键被跳过",
                   not _re_skipped, _re_skipped, sample=3)
        _report_ratchet("ROOT_ENV_SETDEFAULT", _root_env["items"],
                        BASELINE_ROOT_ENV_SETDEFAULT, "key")

        _writers = _rea.scan_goal_writers(ROOT)
        _report_ratchet("GOAL_WRITER_SHARED_ROOT", _writers,
                        BASELINE_GOAL_WRITER_SHARED_ROOT, "markers")

        # [NC] 负向对照：护栏自身必须能红，且"空清单超基线"不许被当成通过。
        # 没有这三条自检，后面每一次绿都不算数（`code_budget_test.py` 的
        # `BASELINE_OVERLONG_FILES = 11` 就是只留整数、红灯文案与明细自相矛盾）。
        _fake = [{"file": "x.py", "line": i} for i in
                 range(BASELINE_ROOT_ENV_SETDEFAULT + 1)]
        check("[NC] 超基线且有清单 -> over（必须红）",
              _ratchet_verdict(BASELINE_ROOT_ENV_SETDEFAULT + 1, _fake,
                               BASELINE_ROOT_ENV_SETDEFAULT) == "over")
        check("[NC] 超基线但清单为空 -> anomaly（不许当通过）",
              _ratchet_verdict(BASELINE_ROOT_ENV_SETDEFAULT + 1, [],
                               BASELINE_ROOT_ENV_SETDEFAULT) == "anomaly")
        check("[NC] 等于基线 -> ok",
              _ratchet_verdict(BASELINE_ROOT_ENV_SETDEFAULT, _fake[:-1],
                               BASELINE_ROOT_ENV_SETDEFAULT) == "ok")
    except Exception as _e_rea:                                  # noqa: BLE001
        check("数据根审计可导入并跑完", False, _e_rea)

    assert_removed(check)
    return 1 if FAILS else 0


def load_tests(loader, tests, pattern):
    """[2026-11-10 B] 本文件是**脚本**，不是 unittest 用例集。

    以前 `python -m unittest tests.static_scan_guard_test` 只输出 `Ran 0 tests`、
    rc=5 —— 看起来"跑过了"，其实一条判据都没执行（假安心）。这里显式拒绝，
    退出码 2，别让下一个人再用 unittest 换到"没验证"。
    """
    print("本文件必须脚本执行：python tests/static_scan_guard_test.py")
    raise SystemExit(2)


if __name__ == "__main__":
    rc = main()
    print("\n" + "=" * 46)
    if rc != 0:
        # rc=2 时 FAILS 为空（什么都没查），绝不能打印"全部通过"。
        print("守卫未通过（rc=%d）：%s"
              % (rc, "；".join(FAILS) or "基线事实源不可用，本次不构成验证"))
    else:
        print("静态扫描守卫测试全部通过")
    sys.exit(rc)