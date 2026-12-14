import os
import sys
from copy import deepcopy as _deepcopy
from .quiet import note as _qnote

# [2026-09-28 fix] 删除 smart_effort：4 处逐字重复且全项目零调用的死代码。


HOME = os.path.expanduser("~")


def _looks_like_data_dir(path):
    """判断一个目录是不是"本项目的真实数据目录"。

    只认确凿标记，避免把无关的 data/ 目录（比如源码 checkout 旁边的同名目录）当成数据目录。
    """
    return any(os.path.exists(os.path.join(path, m))
               for m in ("config.toml", "memory.db", ".first_run", "history.db"))


def _running_tests():
    """判断当前进程是不是"在跑测试"。

    为什么需要它：上面那条"便携树 -> data/"的推断对**服务进程**是对的，但本仓库里
    多数 `tests/*.py` **不自带沙箱**，它们会跟着推断去写**真实数据目录**（用户 CLI/TUI
    正在用的那份）。测试污染真实数据是不可接受的，所以这里做一次保守判断：
    只认两种确凿信号 —— 环境变量 XLLY_TEST，或主脚本位于 tests/ 下 / 名字像测试。
    命中就回落到 `~/.xlly_harness`（改动前的老行为），要沙箱请显式设 XLLY_DATA。
    """
    if os.environ.get("XLLY_TEST"):
        return True
    main = (sys.argv[0] if sys.argv else "") or ""
    if not main:
        return False
    base = os.path.basename(main)
    parent = os.path.basename(os.path.dirname(os.path.abspath(main)))
    return parent == "tests" or base.endswith("_test.py") or base.startswith("test_")


def infer_portable_root(code_root=None):
    """若代码住在便携树里，返回 `<便携根>/data`；否则返回 None。

    判据只认确凿标记（config.toml / memory.db / .first_run / history.db），避免把源码
    checkout 旁边的同名空目录当成数据目录。**纯函数**，不掺测试安全网，便于单元测试。
    """
    root = code_root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    portable = os.path.join(os.path.dirname(root), "data")
    if os.path.isdir(portable) and _looks_like_data_dir(portable):
        return portable
    return None


def test_root() -> str:
    """跑测试时的隔离数据根：**故意不叫 `.xlly_harness`**。

    [2026-10-16 修·实跑被误导] 原来测试回落到 `~/.xlly_harness` —— "不碰真实数据"是对的，
    但它会在主目录里**长期留下一个同名的影子数据根**（history.db / sessions / config.toml…），
    于是**真跑的 agent 每次启动都报**「另一个数据根也有内容」（见 root_report）——
    用户看到这条警告会以为自己的会话/记忆读不到（实测就被这条误导过）。
    改成一个**名字明确**的测试根：既不碰真实数据，也不会冒充实盘数据根。
    需要固定的隔离位置时设 `XLLY_TEST_ROOT`（同一轮里多个子进程才会共享同一个根）。
    """
    env = os.environ.get("XLLY_TEST_ROOT")
    if env:
        return env
    return os.path.join(HOME, ".xlly_test_harness")


def infer_root_dir(code_root=None):
    """没有显式指定数据目录时的推断顺序。

    [2026-10-05 修] 以前这里直接回落 `~/.xlly_harness`。但便携版经常是**直接起 agent 本体**
    （`entry\\*.bat`、`xlly2.bat`、`RESTART-TUI.bat` 等只起 agent、不注入 XLLY_DATA；
    `start-windows.bat` 里那句守卫的注释写得很准：「否则会落到 C:\\Users\\<你>\\.xlly_harness 里，
    等于换一台机器」）。实测后果：运行中的 agent 数据根落在主目录 —— 插件页 0 个（便携 data/ 里
    其实有 3 个真插件）、hotload 扫错目录、记忆/技能/会话历史全读空库（117KB 的 lessons.json
    与 10MB 的 history.db 一个都没读到），而**界面上没有任何提示**。

    于是按「代码就住在便携树里」这一事实推断，顺序为：
      1) 环境变量 XLLY_DATA / XLLY_ROOT（显式指定，永远优先 —— 在本函数之外判断）；
      2) 正在跑测试（见 _running_tests）→ `test_root()`（专用名，**不会**冒充实盘数据根）；
      3) 便携树里的 `<便携根>/data`（见 infer_portable_root）；
      4) `~/.xlly_harness`（纯源码 checkout 的老行为，保持不变）。

    `code_root` 只为测试可注入，正常调用不用传。
    """
    if _running_tests():
        return test_root()
    return infer_portable_root(code_root) or os.path.join(HOME, ".xlly_harness")


# [2026-10-01] 数据目录：XLLY_DATA 优先（boot/bootstrap.py 注入，U 盘场景指向 data/）；
# 兼容 XLLY_ROOT（旧版变量名，tests/resume_journal_test.py 在用，不能丢）；
# 都未设置时按 infer_root_dir() 推断（便携树 -> data/，否则 ~/.xlly_harness）。
ROOT_DIR = (os.environ.get("XLLY_DATA") or os.environ.get("XLLY_ROOT")
            or infer_root_dir())


def root_origin() -> str:
    """数据根是**怎么定下来的**。

    [2026-10-09 新增] 架构评审发现：`~/.xlly_harness` 与便携 `data/` 两个数据根
    曾同时存在且都有内容，而某些启动入口不注入 XLLY_DATA —— 后果是插件 0 个、
    lessons.json 读空库、历史全丢，**界面上却毫无提示**。这里把来源显式化，
    启动时如实打印（见 root_report）。
    """
    try:
        if os.environ.get("XLLY_DATA"):
            return "XLLY_DATA"
        if os.environ.get("XLLY_ROOT"):
            return "XLLY_ROOT"
        if _running_tests():
            return "tests"
        return "portable" if infer_portable_root() else "home"
    except Exception:
        return "?"


def root_report() -> dict:
    """启动时打印用：实际数据根 + 来源 + 另一个数据根的分歧告警。"""
    out = {"root": ROOT_DIR, "origin": root_origin(), "divergence": ""}
    try:
        other = os.path.join(HOME, ".xlly_harness")
        if (os.path.abspath(other) != os.path.abspath(ROOT_DIR)
                and os.path.isdir(other)):
            # [2026-10-17 修·误报] 原来只判"存在"：一个**空的** sessions/ 目录
            # 也算"有内容"，于是每次启动都报「另一个数据根也有内容」，而用户实际
            # 一条会话都没丢（实测：home 侧只剩空 sessions 与一份任何代码都不读的
            # secrets.toml —— SECRETS_PATH 与 root_origin 都只认 ROOT_DIR）。
            # 现在：文件存在即算；目录（sessions）要**递归找到 .json 会话文件**才算。
            # 注意别用"目录非空"——`sessions/<工作区>/` 这种空壳目录也会冒充内容。
            marks = []

            def _has_content(name):
                _p = os.path.join(other, name)
                if not os.path.exists(_p):
                    return False
                if not os.path.isdir(_p):
                    return True
                n = 0
                for _dp, _dn, _fn in os.walk(_p):
                    if any(x.endswith(".json") for x in _fn):
                        return True
                    n += 1
                    if n > 500:      # 目录树异常大时不死磕
                        break
                return False

            for f in ("lessons.json", "history.db", "sessions", "config.toml"):
                if _has_content(f):
                    marks.append(f)
            if marks:
                out["divergence"] = (
                    "另一个数据根也有内容：%s（%s）。如果这里的会话/记忆/技能读不到，"
                    "多半是启动入口没注入 XLLY_DATA（便携版应指向 <根>\\data）。"
                    % (other, "、".join(marks)))
    except Exception as _e:
        _qnote(_e, "config.py:117")
    return out


SESSION_DIR = os.path.join(ROOT_DIR, "sessions")
JOB_DIR = os.path.join(ROOT_DIR, "jobs")
PLUGIN_DIR = os.path.join(ROOT_DIR, "plugins")
MEM_DB = os.path.join(ROOT_DIR, "memory.db")
LOG_FILE = os.path.join(ROOT_DIR, "agent.log")
CURRENT_FILE = os.path.join(ROOT_DIR, "current_session")

for _d in (ROOT_DIR, SESSION_DIR, JOB_DIR, PLUGIN_DIR):
    os.makedirs(_d, exist_ok=True)

API_KEY = ""
BASE_URL = "https://api.openai.com/v1"
MODEL = "gpt-4o-mini"
VISION_MODEL = "gpt-4o-mini"
PROVIDER = "openai"

# ── 模型显示名（2026-09-29 新增）──
# 接口的 id 只认小写短名，界面上却应该显示厂商的正式名。
# 调用照旧用 id，显示走 model_label()，两边互不干扰。
MODEL_LABELS = {
    "deepseek-flash": "DeepSeek-V4.1-Flash",
    "deepseek-v4-pro": "DeepSeek-V4-Pro",
    "deepseek-chat": "DeepSeek-Chat",
    "deepseek-reasoner": "DeepSeek-Reasoner",
    "gpt-4o-mini": "GPT-4o mini",
    "gpt-4o": "GPT-4o",
    "llama3.2": "Llama 3.2",
    "llava": "LLaVA",
}

# ── 从模型目录补全 id <-> 名字（2026-09-29 新增）──
# models_catalog 里内置了几十款模型的 id<->正式名对应关系。
# 不补进来的话，用户选个新模型（比如 GPT-4.1），配置里存的是名字，
# to_api_model 查不到反查表只能原样发出去，接口直接 404。
# setdefault 语义：已手写的条目优先，目录只做增量。
#
# [2026-11-09 改·冷启动] 原来这段在**模块导入期**无条件执行：
# `models_catalog.id_name_pairs()` -> `custom_models()` -> `config_loader.load()`
# 会现场建 secrets 文件、跑 icacls、apply mode，实测给工具注册表冷启动
# 加了 ~66ms，而这份合并只在「显示模型名 / 名字转 id」时才用得到。
# 改成首次使用（model_label / refresh_model_ids / to_api_model）时合并，
# 合并结果与导入期合并完全一致（见 _merge_catalog_labels）。
_CATALOG_MERGED = False


def model_label(m):
    """id -> 正式显示名。认不出就原样返回，不做臆测。"""
    _merge_catalog_labels()
    m = (m or "").strip()
    if not m:
        return "?"
    if m in MODEL_LABELS:
        return MODEL_LABELS[m]
    low = m.lower()
    for _k, _v in MODEL_LABELS.items():
        if _k in low:
            return _v
    return m


# ── 反查表（2026-09-29 新增）──
# 上一版是「配置存 id、界面转正式名」，结果明面显示和内置参数是两套值，
# 用户看一眼 /config 就对不上。改成配置里直接存正式名，发请求前转回 id。
MODEL_IDS = {}
for _k, _v in MODEL_LABELS.items():
    MODEL_IDS[_v] = _k
    MODEL_IDS[_v.lower()] = _k
    MODEL_IDS[_k] = _k

# 当前生效模型的元信息（切模型时当场记下的接口 id 等），由 refresh_model_ids 刷新
_MODEL_META = {}
# 反查表里哪些键是自定义名字补进去的，刷新时先摘掉这些
_CUSTOM_NAME_KEYS = []


def _merge_catalog_labels():
    """把模型目录里的 id<->正式名增量补进 MODEL_LABELS / MODEL_IDS（只做一次）。

    [2026-11-09 新增·冷启动] 原逻辑在 config 导入期直接跑；现在挪到首次用到
    模型名的地方。等价性：目录条目一律 setdefault（手写条目优先），补完后按
    导入期同一套规则重建 MODEL_IDS；顺序保持「手写在前、目录在后」，因此最终
    MODEL_LABELS / MODEL_IDS 的内容、顺序与旧的导入期合并一致。
    目录模块出问题不拖垮主流程：只记一笔，保留手写的那几个。
    """
    global _CATALOG_MERGED
    if _CATALOG_MERGED:
        return
    _CATALOG_MERGED = True
    try:
        from .models_catalog import id_name_pairs as _id_name_pairs
        for _mid, _nm in _id_name_pairs():
            if _mid:
                MODEL_LABELS.setdefault(_mid, _nm)
    except Exception as _e:                                   # noqa: BLE001
        _qnote(_e, "config.py:_merge_catalog_labels")
        return
    for _k, _v in MODEL_LABELS.items():
        MODEL_IDS[_v] = _k
        MODEL_IDS[_v.lower()] = _k
        MODEL_IDS[_k] = _k


def refresh_model_ids():
    """重建反查表里的「自定义模型名字」部分，并刷新当前模型元信息。

    为什么需要单独补一层（2026-09-29 实测踩到）：
    MODEL_IDS 是「名字 -> id」的扁平表，一个 id 只能挂一个名字。
    用户把 deepseek-flash 起名叫「我的中转」，这名字进不了 MODEL_LABELS
    （那个键是 id，setdefault 不会覆盖），反查就落空、名字被原样发出去，
    服务端直接 400：supported API model names are deepseek-flash...
    所以用户自定义的名字必须单独补，且允许覆盖同名（用户自己的优先）。

    加/删自定义模型后调一次就不用重启。
    """
    global _MODEL_META
    # 目录部分先补齐，自定义名字再覆盖 —— 与旧的「导入期合并 + 运行时补自定义」同序
    _merge_catalog_labels()
    for _nm in _CUSTOM_NAME_KEYS:
        MODEL_IDS.pop(_nm, None)
        MODEL_IDS.pop(_nm.lower(), None)
    _CUSTOM_NAME_KEYS.clear()

    try:
        from .models_catalog import custom_models as _cm
        for _e in _cm():
            _nm = (_e.name or "").strip()
            if _nm and _e.id:
                MODEL_IDS[_nm] = _e.id
                MODEL_IDS[_nm.lower()] = _e.id
                _CUSTOM_NAME_KEYS.append(_nm)
    except Exception:
        _qnote(sys.exc_info()[1], "config:108")
        pass

    try:
        from . import config_loader
        _MODEL_META = (config_loader.load().get("model_meta") or {})
    except Exception:
        _MODEL_META = {}


def to_api_model(name):
    """配置/界面里的正式名 -> 接口真正认的 id。

    配置写 DeepSeek-V4.1-Flash，请求体里必须发 deepseek-flash，否则 404。
    认不出的（本地 ollama 模型等）原样返回，不做臆测。

    三层判断，越靠前越可信：
      1. model_meta.id —— 切模型时当场记下的接口 id，最准。
         只在记录的 name 和传入的 name 对得上时才用，
         因为用户可能后来手改了名字，那时 meta 就过时了。
      2. 反查表 MODEL_IDS —— 内置目录 + 用户自定义名字。
      3. 原样返回。
    """
    n = (name or "").strip()
    if not n:
        return n
    _merge_catalog_labels()
    _meta = _MODEL_META or {}
    if _meta.get("id") and (_meta.get("name") or "").strip() == n:
        return _meta["id"]
    if n in MODEL_IDS:
        return MODEL_IDS[n]
    low = n.lower()
    if low in MODEL_IDS:
        return MODEL_IDS[low]
    return n

# ── 界面文案单一真源（2026-09-29 新增）──
# 状态栏 / 启动横幅 / /params 三处原来各写一份字典，值还互不相同
# （横幅写「思考 高」、状态栏查表失败写 ? ），用户看到的和内置参数对不上。
# 统一收在这里，谁要显示谁调，保证「外在显示 == 内置参数」。
PRESET_LABELS = {
    "strong": "最强",
    "balanced": "均衡",
    "fast": "快速",
    "economy": "省流",
}
EFFORT_LABELS = {
    "low": "低",
    "medium": "中",
    "mid": "中",
    "high": "高",
    "max": "满",
}


def preset_label(p):
    """预设英文键 -> 中文显示名。认不出就原样返回，不做臆测。"""
    p = (p or "").strip()
    return PRESET_LABELS.get(p, p)


def effort_label(e):
    """思考档位英文键 -> 中文显示名。空就返回空串（界面按「不显示」处理）。"""
    e = (e or "").strip().lower()
    if not e:
        return ""
    return EFFORT_LABELS.get(e, e)


def human_tokens(n):
    """token 数 -> 紧凑可读串（1024 进制，和厂商报的窗口口径一致）。

    1048576 -> 1M，393216 -> 384k，8000 -> 8000。
    状态栏头部与上下文进度条共用它，避免两处各算一套数字。

    [2026-10-01 fix] M 档原来卡在 1048576，于是厂商按十进制标 1M 的窗口
    （1000000）掉进了 k 档、状态栏显示成 976.6k —— 同一个 1M 窗口，
    配置写 1000000 和写 1048576 会显示成两个样子。档位改从 1000000 起算。
    """
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n)
    if n <= 0:
        return "0"

    # [2026-10-01 fix] 十进制整齐的数优先按十进制写：配置里 200000 是「20 万」，
    # 一律套 1024 进制会显示成 195.3k，谁看都觉得奇怪。整齐的才走这支。
    for _unit, _suf in ((1000000, "M"), (1000, "k")):
        if n >= _unit and n % _unit == 0:
            _v = n // _unit
            if _v < 1000:
                return f"{_v}{_suf}"

    # 不整齐的按 1024 进制（和厂商报的窗口口径一致）
    if n >= 1000000:
        v = n / 1048576.0
        return f"{v:.0f}M" if abs(v - round(v)) < 0.05 else f"{v:.1f}M"
    if n >= 1024:
        v = n / 1024.0
        return f"{v:.0f}k" if abs(v - round(v)) < 0.05 else f"{v:.1f}k"
    return str(n)


def status_facts():
    """当前真正生效的界面参数快照。

    全部读全局变量（apply() 回灌后的实时值），不查任何写死的表，
    所以界面上写的就是模型真拿到的参数。
    """
    preset_key = ""
    try:
        preset_key = ((CFG or {}).get("current_preset") or "").strip()
    except Exception:
        preset_key = ""
    try:
        out_cap = int(MODEL_MAX_TOKENS or 0)
    except (TypeError, ValueError):
        out_cap = 0
    try:
        ctx_win = int(CONTEXT_WINDOW or 0)
    except (TypeError, ValueError):
        ctx_win = 0
    try:
        temp = float(MODEL_TEMPERATURE)
    except (TypeError, ValueError):
        temp = 0.0
    return {
        "model": model_label(MODEL),
        "model_id": to_api_model(MODEL),
        "preset_key": preset_key,
        "preset": preset_label(preset_key),
        "effort_key": (MODEL_EFFORT or "").strip().lower(),
        "effort": effort_label(MODEL_EFFORT),
        "ctx_window": ctx_win,
        "out_cap": out_cap,
        "temperature": temp,
    }


MAX_STEPS = 60
STEP_GUARD = 0                 # [2026-10-04] 默认不限：闸门不该压 agent 的能力上限
REASONING_MAX_CHARS = 4000     # 闸 1 单轮思考字符上限（跟随预设，0=不限）
DUP_LIMIT = 3                  # 闸 2 同一片段重复次数上限
SELF_DOUBT_STEP_LIMIT = 5      # self_doubt 步数上限（0=不限）
SELF_DOUBT_THINK_CHARS = 800   # self_doubt 思考字符上限（0=不限）
AUTOPILOT_MAX_STEPS = 40       # autopilot 单目标步数硬顶（0=不限）
AUTOPILOT_ATTEMPTS = 2         # autopilot 默认尝试次数
DIGEST_BUDGET = 6000           # 共享上下文摘要预算字符（0=不限）
TOOL_HEAD = 1200               # 工具结果折叠后保留头部字符
TOOL_TAIL = 500                # 工具结果折叠后保留尾部字符
# [2026-10-16 新增·审计发现] 进 history 的工具结果上限（字符）。
#   超过它就折成「头 + 省略标记 + 尾」。【2026-11-15 S1 变更】原来是
#   「正文落盘、标记里带 `完整输出：<path>` 供模型回读」，现在改为**不落盘**：
#   全文副本只进内存环形表（见下一条注释），标记不再给文件指针。
#   为什么现在才补：`agent/loop._for_history` 一直是
#       getattr(config, "HISTORY_TOOL_CHARS", 0) or 2000
#   而这个常量**从来没定义过** —— 于是：① 永远是 2000，用户改不了（改配置也没用）；
#   ② `or 2000` 把显式写的 0（本意=不限制）也吃掉，函数里 `limit <= 0` 的"不限"分支
#      永远到不了。两处一起修：常量补上、0 真正表示不限。
HISTORY_TOOL_CHARS = 2000      # 0 = 不限制（工具结果原样进 history）
# [2026-11-15 S1] history 截断的实现切换开关（单点回滚）。
#   默认 False：走 `core.output_truncator.truncate_chars`，**不落盘**，
#   全文副本只进 `agent/full_output_store.py` 的内存环形表（20 条 × 20000 字符）。
#   置 True：退回 `agent/turn_io.py::_for_history_legacy` 的旧实现
#   （头 max(limit-600,200) + 尾 400 + 全文写 `tool_out/` + 路径指针）。
#   为什么留这个开关：S1 改的是主链行为，出问题时要把回滚做成一次配置改动，
#   而不是一次代码回退。
HISTORY_TRUNC_LEGACY = False
PARALLEL_MAX_TASKS = 10        # 一轮并行子 agent 上限
PER_ENTRY_CAP = 4000           # 共享上下文单条上限字符
GOAL_MAX_TOKENS = 500000       # 目标模式：Token 阀
GOAL_MAX_SECONDS = 7200        # 目标模式：时长阀（秒）
GOAL_MAX_CONSEC_FAILS = 5      # 目标模式：连续失败阀
GOAL_MAX_STEPS = 200           # 目标模式：步数阀
# [2026-11-09 新增·自主动作硬护栏] 单会话累计工具调用次数阀。
# 为什么需要：token 阀依赖模型回报用量，模型/网关不报 usage 时永远为 0；
# 工具次数是宿主自己数出来的，模型报不报都拦得住。自续每轮把 meta["tools"]
# 累加进 goal 状态，轮末复查；触顶落 PAUSED（可 resume，不重置累计值）。
GOAL_MAX_TOOL_CALLS = 500
# [2026-11-09 新增·自主动作硬护栏] 单轮工具调用次数阀（agent/loop.py 执行前判）。
# 一轮里可以一批并发几十个工具；这个阀在**真正执行前**判，超限即结束本轮，
# 不再发起新的工具调用/模型调用。0/缺省 = 用 agent.loop 内置默认值 300。
MAX_TOOL_CALLS_PER_TURN = 300
# [2026-11-09 新增·自主动作硬护栏] DAG 全图节点重试总次数阀。
# 单节点 `max_retries` 只管自己；没有全图总额时，N 个节点各重试 M 次就是
# N×M 次额外模型调用。触顶后不再调度剩余节点，GraphRunResult 带停因。
DAG_MAX_TOTAL_RETRIES = 20
# [2026-10-11 新增] 单步闸：该步骤内所有模型调用/工具轮次/重试的累计上限。
# 必须先于全局 GOAL_MAX_TOKENS 触发，否则会一路烧到 500k 才停。
GOAL_MAX_STEP_TOKENS = 125000   # 单步累计 Token 阀（125k）

#: [2026-10-25 省 token 架构] 单轮硬 token 预算：本轮累计用量达到它就**不再发起
#: 新的模型调用**（硬闸，不是提示）。0 = 关（默认，行为不变）。
#: 配置：config.toml `[agent] turn_token_budget = 60000`；同一口径只在本文件定义
#: + apply 读取，不进 config_loader.DEFAULTS。
TURN_TOKEN_BUDGET = 0
GOAL_RETRY_TOKENS = 10000       # 单次低成本重试的 Token 上限
GOAL_REROUTE_MIN_TOKENS = 20000  # 换路前至少要剩这么多预算，否则暂停
# [2026-10-13 新增·目标模式取证与沙盒] 两个 opt-in 开关，默认关 = 行为与改动前
# 逐字节一致。与上面三个高级阀同一口径：只在本文件定义 + apply 读取，不进
# `config_loader.DEFAULTS`、不进设置界面（免得牵动预设单调性与界面 schema 检查），
# 用户写进 config.toml 的 [agent] 节即生效：
#     [agent]
#     goal_evidence_strict = true          # 完成只认证据（拿不出证据→PAUSED）
#     goal_sandbox_root = "E:\\work\\ws"   # 目标模式工作区沙盒根，越界即拦
#     goal_selfdrive = true                # /goal 走自续（正常回合 + 每轮自我发送）
#     goal_selfdrive_max_rounds = 20       # 自续轮数上限（跑满落 PAUSED，可 resume）
#     goal_selfdrive_idle_rounds = 2       # 连续 N 轮零工具调用即停（默认 2，见下）
# [2026-11-09 例外] goal_selfdrive_idle_rounds **已登记**进 config_data.DEFAULTS["agent"]
# —— 它是止损旋钮，要可被审计对账（scripts/config_registration_audit.py）；
# 其余 goal_selfdrive* 保持"只在本文件定义 + apply 读取"的老口径不变。
GOAL_EVIDENCE_STRICT = False    # 严格取证：自报达成但无证据 -> 不判完成
GOAL_SANDBOX_ROOT = ""          # 工作区沙盒根；空 = 不启用（默认）
# [2026-10-13 新增·自续语义] /goal 要不要走"正常回合 + 每轮自我发送"那条路。
#   关（默认）= 老的拆步链（autopilot 逐步执行 + 每步子 agent），行为逐字节不变；
#   开        = 每轮跑一个**正常回合**（同一条对话、同一套工具/权限/审批/记账），
#              结束后由引擎自我发送下一轮提示词，直到模型调用 tools 的 `goal_done`。
# 环境变量 `XLLY_GOAL_SELFDRIVE=1` 也可打开（临时试验用，照样不改盘上配置）。
# 上限为什么是 20：自续没有"步数"概念，只能靠轮数兜底防空转；跑满即 PAUSED，
# `/goal resume` 可接着跑（resume 也吃这个上限，不是一次性的）。
GOAL_SELFDRIVE = False          # 自续语义开关（默认沿用老拆步链）
GOAL_SELFDRIVE_MAX_ROUNDS = 20  # 自续轮数上限（>0；跑满落 PAUSED 可 resume）
# [2026-11-09 新增·实跑审计 H10] 连续 N 轮「零工具调用」即停，替代"空转跑满 20 轮"。
# 默认 2 的理由：
#   · N=1 会误杀合法的单轮思考/规划（模型先写一段方案、下一轮才动手，尤其在被驳回后）；
#   · N=2 时真正空转最多再烧 2 轮就停，而正常推进会调用工具（读/写/跑/goal_done 都算）；
#   · N≥3 每多一轮都是真金白银的 token 与挂钟时间，收益却只是更晚止损。
# 只统计宿主**明确上报** tools 字段的轮次；字段缺失视为"未知"，不计数也不清零。
GOAL_SELFDRIVE_IDLE_ROUNDS = 2
# [2026-10-27 新增·轻量目标模式] 用户口径：「目标模式就是和正常 build 一样，
# 只不过在每轮任务完成自动触发下一轮任务」。原来的 run_selfdrive 走服务端
# 引擎（目标理解 → 拆解 → 审批 → 逐步执行 → 证据校验），对"就想要个自动续轮"
# 的场景太重，而且它另开 turn、和 TUI 抢同一个 session 槽位（用户一发消息
# 就把那一轮顶成 interrupted，引擎判"用户中断"直接 PAUSED）。
# 开启后：TUI 走普通回合，回合结束时若未达成/未到上限，自动再发一轮。
# 达成判定：回复里单独一行 GOAL_DONE。默认关，不影响现有行为。
GOAL_LIGHT = False
GOAL_LIGHT_MAX_ROUNDS = 20
# [2026-10-11 新增·多架构] 架构层（arch/）：怎么想，而不是能不能动手。
# 默认 react = 现有 agent/loop.run_agent 的同一份行为；改这里才会换架构。
ARCHITECTURE = "react"          # react | plan_execute | reflexion | debate | union
                                #  | probe | port | frugal
ARCH_MAX_ROUNDS = 3             # reflexion/debate 的最大轮次
ARCH_MAX_TOKENS = 150000        # 一次架构运行的 token 上限（触顶即停）
ARCH_DEBATE_ROLES = "architect,researcher"   # debate 的独立作答角色（2~3 个）
ARCH_PROBE_MAX = 3              # probe 的探测次数上限（防探测过载）
ARCH_PORT_MAX_STEPS = 3         # port 在本机实际执行的步骤上限
# [2026-10-11] port 双机验证：同一组只读检查在两台宿主各跑一遍并比对
ARCH_PORT_CHECKS = ""           # JSON 数组的数组，如 [["python3","-V"],["uname","-s"]]
ARCH_PORT_REMOTE_CMD = ""       # 远端命令模板：adb/ssh 用 {cmd_shq}（见 port.build_remote_argv）
ARCH_PORT_REMOTE_PRELUDE = ""   # 远端前置环境，如 export HOME=...; export PATH=...;
ARCH_FRUGAL_MAX_ROUNDS = 2      # frugal：最多几轮（第 2 轮只在上一轮产出过薄时才补）
ARCH_FRUGAL_MIN_OUTPUT_TOKENS = 24   # frugal：产出薄于此值视为空转
ARCH_FRUGAL_STEP_CHARS = 2000   # frugal：估算每步新增多少历史字符（窗口约束用）
ARCH_CASCADE_CHEAP_STEPS = 6    # cascade：最省档的单轮步数上限
ARCH_CASCADE_RETRY = 1          # cascade：是否给第三档（带失败摘要重做）
ARCH_CASCADE_STRONG_REF_TOKENS = 0   # cascade：最强档参考 token（>0 才估算节省）
ARCH_CHEAP_MODEL = ""           # [2026-10-11] 便宜档模型名（空=不切模型，行为不变）
ARCH_UNION_CONCURRENCY = 1      # union 的 BUILD 并发度（1=串行，行为与以前完全一致）
ARCH_TOURNAMENT_TRIES = 3       # [2026-10-11] tournament：最多换几个角度试（有代码校验才有意义）
ARCH_TOURNAMENT_MAX_STEPS = 6   # tournament：每次尝试的单轮步数上限
# [2026-10-11] xlly（专属融合架构）：一次运行最多编排几段形态。
# 上限是硬闸 —— 不许因为"想全都试一遍"就把成本放飞；段数越多越贵。
ARCH_XLLY_MAX_STAGES = 4        # xlly：最多跑几段（取证段 + 主执行段 + 自评段）
# [2026-10-17 新增·v2 M4 分布式编排] 默认值刻意保守：全部关/空 = 与本轮之前逐字节一致。
# 远端花的是**对端自己的 key**：本地只记 usage.remote（拿不到=null），不混算（设计稿 §5.4.3）。
ARCH_UNION_DISTRIBUTE = 0       # union 的 ASSIGN 阶段（1=SPLIT 后可按编队清单派 lane）
ARCH_UNION_STRICT = 0           # 1=远端不可达时不回退本机、整单失败（0=回退并如实标注）
ARCH_FLEET_PEERS = ""           # fleet 编队清单："cloud,phone"（空=fleet 架构不可用）
ARCH_FLEET_TIMEOUT = 120        # fleet：每台设备等回信的秒数（arch/peers 默认实现用）
ARCH_FLEET_MIN_RESPONSES = 2    # fleet：有效回应不足这个数 -> 如实降级为本机单跑
# [2026-10-11 新增] agent's lang：跨设备 agent 互联（对应设置里的「agents 组」）
AGENTS_LANG_ENABLED = True      # 总开关（关掉后本机不收外来消息、也不许发）
AGENTS_LANG_SELF_NAME = ""      # 本机在群里的名字（空=用平台名 win/linux/macos/termux）
AGENTS_LANG_TOKEN = ""          # 群口令（也可用环境变量 XLLY_AGENTS_TOKEN 覆盖）
AGENTS_LANG_PEERS = ""          # 名册种子："phone@192.168.1.7:8765, usb@1.2.3.4:8765"
AGENTS_LANG_TIMEOUT = 60        # 发消息等回信的秒数
AGENTS_LANG_TASK_MAX_SECONDS = 120   # 别人委托的活最多先等多久（超时先回"已接手"）
AGENTS_LANG_ALLOW_TASKS = True  # 是否允许别的设备把活委托到我这台
AGENTS_LANG_PORT = 8765         # 本机 agent 服务端口（判回环地址算不算我自己）
# [2026-10-11 补·主从模式] 主人的口径是「一个主 agent + 在设置里加设备就能用」：
#   role=master  主：名册里加设备（只填**它们**的 IP），由主发起，回信走同一条连接；
#   role=worker  从：什么都不用配，主连着就能用（不要求从的名册里有主）。
AGENTS_LANG_ROLE = "master"     # master | worker（默认主：加完设备就能用）
AGENTS_LANG_ACCEPT_MASTER = True   # 从机是否接受"还没加进名册"的签名请求（默认接受）
AGENTS_LANG_AUTO_LEARN = True   # 收到谁的信就把它记进名册（谁来找过我，一目了然）
AGENTS_LANG_PULL = False        # 主连不到从时，是否把活排进队列等从自己来取（穿透 NAT 用）
# [2026-10-17 新增·v2 M1 可靠投递] 默认值刻意保守：关掉=与 v1 逐字节一致。
# 唯一例外 MAX_SKEW —— 防重放属安全修复（设计稿 §7 已评审确认），默认开。
AGENTS_LANG_MAX_SKEW = 600          # 防重放时间窗（秒）；0=关（回到 v1 无窗行为）
AGENTS_LANG_RATE_LIMIT_PER_MIN = 0  # 每来源每分钟消息上限（0=不限流）
AGENTS_LANG_AUDIT = False           # 设备间消息审计（打开才写 data/agents_lang_audit.jsonl）
AGENTS_LANG_LEASE_SECONDS = 600     # pull 取件租约（秒）：过期未完回收重投
AGENTS_LANG_MAX_ATTEMPTS = 3        # 重投上限；超限记 failed，结果里如实写次数
AGENTS_LANG_DONE_KEEP = 200         # 幂等存档（done）保留条数
AGENTS_LANG_CANCEL_POLL_INTERVAL = 15  # pull 长任务问取消的间隔（秒）
# [2026-10-17 新增·v2 M2 能力清单与路由] 默认值刻意保守：空/默认=与 M1 行为一致。
AGENTS_LANG_CAPS_TAGS = ""      # 本机工具标签（逗号分隔）：路由按标签派活用；空=只按平台名
AGENTS_LANG_FLEET_TIMEOUT = 3   # 现场问对端要 caps 的等待秒数（只影响 /fleet 与 peer_caps）
# [2026-10-17 新增·v2 M5 协作状态与续用] 设计稿 §5.5：
# accept_handoff 默认开（只影响 v2+ 新 kind=handoff，不改变任何既有端点行为）；
# sync_lessons 与 goal_remote_steps 默认关（关 = 与 M4 行为一致）。
AGENTS_LANG_ACCEPT_HANDOFF = True   # 接受会话接力包（handoff）
AGENTS_LANG_HANDOFF_KEEP = 5        # 每对端保留几份接力包
AGENTS_LANG_SYNC_LESSONS = False    # 记忆增量交换（改经验库是大事，默认不参与）
GOAL_REMOTE_STEPS = 0               # 目标模式：每目标最多几步可派远端执行（0=关）

# [2026-11-03 健康检查] 近期新增能力的默认值（config_knobs_test 要求必须真实存在；
# 可在 config.toml 的 [agent] 段覆盖，见 config_data.DEFAULTS / _apply_agent_core）。
CTX_CACHE_MAX_MB = 64               # 内容寻址上下文缓存容量上限（0=不限）
RETRIEVAL_BUDGET_CHARS = 0          # 检索层预算（0=只报告不强制）
WORKING_BUDGET_RATIO = 1.0          # 可用余量里留给对话的比例（1.0=旧口径）
WATCHDOG_STALL_SECONDS = 900        # 回合多久无心跳算卡步（秒）
SUBAGENT_LEASE_TTL = 120            # 子 Agent 租约秒数（心跳超过即可能回收）
SCHEDULER_MAX_WORKERS = 2           # 定时任务并发 worker 数
MAX_CONCURRENT_TURNS = 4            # 同时执行的对话回合上限（有界排队）
EVENT_PROACTIVE_ENABLED = False      # 事件触发是否接主动闸门（默认关）
PROACTIVE_WEBHOOK = ""               # 主动提醒可选 webhook（空=关，仅 http(s)）
# [2026-10-17 新增·v2 M6 发现与延迟] 设计稿 §5.6：
# discovery 默认 off（关=不起监听、不发信标、与 M5 行为逐字节一致）；
# max_wait 只影响 fetch 带 wait 的长轮询（0=旧行为：立即回）。
AGENTS_LANG_DISCOVERY = "off"        # off | broadcast（UDP 信标自动发现同网段设备）
AGENTS_LANG_DISCOVERY_PORT = 8766    # 信标 UDP 端口（仅 discovery=broadcast 时使用）
AGENTS_LANG_DISCOVERY_INTERVAL = 15  # 信标周期（秒）
AGENTS_LANG_DISCOVERY_TTL = 60       # 发现条目过期秒数（只清理 discovered 条目）
AGENTS_LANG_MAX_WAIT = 25            # fetch 的 wait 上限（秒）；0=关（旧行为）
# [2026-10-11] 工具 schema 按需加载：默认 **关**（关 = 与改动前逐字节一致）
# 实测 111 个工具 / 35,847 字符 schema，每轮都发是固定开销的大头。
# [2026-10-16] 这四个键**登记进 config_loader.DEFAULTS.agent + 设置界面**之前，
# 用户只能手改 config.toml 才能打开（配置链是通的、只是没入口）。
TOOL_SCHEMA_LEAN = False        # 打开后：只发 核心 ∪ 已解锁 ∪ 与任务相关的（粘性只增）
TOOL_SCHEMA_LEAN_EXTRA = ""     # 额外常驻的工具名（逗号分隔）
TOOL_SCHEMA_LEAN_MAX = 0        # 精简后工具数上限（0=不限；超限则不精简）
TOOL_SCHEMA_LEAN_KEEP_UNLOCKED = False   # True=预设基线解锁的工具也照发（更保守）
# [2026-10-16 补] 预算段（日/月/年、预警线）。cost.budget_limits() 的兜底会读它：
# 此前这个常量**不存在**，`getattr(config, "BUDGET", {})` 永远拿到空 `{}`，
# 于是"不带 cfg 调用"的路径（含 scripts/verify_statusline_quota.py 这种**验证脚本**）
# 一律退回硬编码 1.0 —— 验证脚本等于在验证一个假默认值。
BUDGET = {}
# [2026-10-16 用户决定·砍掉治理] 这里原来有四个账本开关
# （CONTEXT_USAGE_LEDGER / CONTEXT_LEDGER_MIN_TOKENS / CONTEXT_LEDGER_MIN_INTERVAL /
#  CONTEXT_LEDGER）—— 账本属治理层，随"只留压缩"一起移除。
# 成本回看改走 token_stats（/tokens）与 scripts/xlly_cost_digest.py（成本决策页）。
# [2026-10-11 新增·子 Agent 与主 Agent 能力对齐]
# 用户口径：子 Agent 也是干活的 agent，不该被限制"怎么干"。
# 下面这几个开关默认**全部放开**（与主 Agent 同一套工具/同一套提示基调/同样的历史），
# 只有显式打开 TOOL_LOCK 才回到旧的"最小权限"行为。
SUBAGENT_TOOL_LOCK = False      # True=旧行为（FORBIDDEN 名单 + 角色白名单 + 严格提示）
SUBAGENT_FORBIDDEN = ""         # TOOL_LOCK=True 时用；留空=用内置旧名单（逗号分隔）
SUBAGENT_MAX_DEPTH = 2          # 递归护栏：子 Agent 最多再往下派几层（0=不限）
SUBAGENT_HISTORY_TURNS = 0      # 传给子 Agent 的最近消息条数（0=全给，和主 Agent 一样）
SUBAGENT_STRICT_RULES = False   # 是否追加"最多 N 次工具/不要问问题/N 字内"那套限制
TEAM_ROLE_TOOL_LOCK = False     # True=专家团成员按角色白名单锁工具（旧行为）
SHELL_TIMEOUT = 25             # [2026-10-05] 原来 30，与 DEFAULTS 的 25 不符
# [2026-10-16 新增·§72] 命令方言自动路由：cmdlet/$env: -> PowerShell、
# POSIX 命令 -> Git Bash（Git Bash 要**探到真能用**才用）。默认开：它只在
# 「命令在 cmd 下必然失败」或「命令根本没跑起来」时动作，成功路径逐字节不变。
SHELL_DIALECT = True
COMPACT_THRESHOLD = 30
KEEP_RECENT = 12
CONTEXT_TOOL_CHARS = 2000   # 单条工具结果超过它就视为注水，可折叠
CONFIRM_SHELL = False
WAKE_LOCK = True

# ── 权限级别（2026-09-30 新增）──
# 三档：manual 手动审批 / auto 自动审批 / full 全部权限
# 由 safety/permission.py 统一裁决，接入点在 agent/parallel_tools。
# full 下工具调用不再询问用户，唯一例外是「开发方向」——改自身代码/结构/
# 回滚，这类改坏了 agent 自己都没法自救，所以仍要用户点头。
#
# [2026-10-15 修·实跑发现] 默认原为 "full"，与 auto_approve 的 max_risk="critical"
# 叠在一起 = 新盘出厂即"全部放行"，三档形同虚设。现在默认 **auto**；
# 这一盘要保持旧行为就在 data/config.toml 里显式写 [permission] level = "full"。
PERMISSION_LEVEL = "auto"
PERMISSION_CONFIRM_TIMEOUT = 120

# ── 自动审批（2026-09-30 新增）──
# 在 permission.decide() 最前面插的一层规则化自动审批，见 safety/auto_approve.py。
# 作用：命中规则就直接放行，不再弹窗等用户拍板。无人值守跑长任务时，
# 弹窗会卡到超时（默认 120s）并视为拒绝，等于任务变相失败。
# 配置段：config.toml 的 [permission.auto]
PERMISSION_AUTO = {
    "enabled": True,        # 总开关
    # [2026-11-01 安全 P0] 兜底一律询问：dangerous/critical 不得静默放行（fail-open 修复）。
    # 低风险放行由 max_risk 规则覆盖，这里的 default 不再用于自动批准。
    "default": "ask",       # 没命中规则的兜底：一律询问（allow 不再自动批准高危）
    # [2026-10-15 修·实跑发现] 原来是 "critical" = 风险最高的也自动批，
    # 于是"自动审批"与"全部权限"在默认配置下没有区别。现在默认 **caution**：
    # 安全/谨慎放行，危险与极危必须问。要回到全放行就在本盘 config.toml 的
    # [permission.auto] 里显式写 max_risk = "critical"。
    "max_risk": "caution",   # 风险 <= 该等级自动批准
    # [2026-10-05 修] 原来默认 True —— 那等于把"开发方向任何档位都要确认"这条承诺
    # （permission.py 的注释与 get_permission 的文案都写着）交给默认值推翻：
    # self_write_file / plugin_create，以及新增的安全策略类工具
    # （set_permission / set_auto_approve / set_config）都会被自动放行。
    # 现在默认 False：要自动批开发方向，必须在 config.toml 的 [permission.auto] 里
    # **显式**写 dev = true（那是知情选择）。
    "dev": False,           # 开发方向（改自身代码/安全策略）是否也自动批
    "audit": True,          # 写审计日志到 ROOT_DIR/auto_approve.log
    "protect": False,       # 是否保护敏感路径（secrets / /system / 提权）
    "deny_tools": [],       # 永远要问的工具
    "allow_tools": [],      # 永远自动批的工具
}

# ── 工具输出裁剪 / 并发 / 审批记忆（2026-11-10 接线）──
# 三处调用方原来都写 `getattr(config, "<NAME>", 默认)`，但本模块从未定义这些
# 全局量，于是「可配置」只是注释里的一句话：用户改 config.toml 永远不生效
# （config_knobs_test 的 T1 实测把它们列为「引用不存在的旋钮」）。
# 现在由 `_apply_feature_switches` / `_apply_security_and_perms` 从配置段装配。
#: 工具输出裁剪阈值（字节）；见 `tools/output_trim.py::resolve_threshold`
CONTEXT_TRIM_BYTES = 8192
#: 工具并发度（1-32）；见 `agent/tool_scheduler.py::max_workers`
TOOL_PARALLELISM = 8
#: 审批记忆策略；见 `core/approval_memory.py::_config`
APPROVAL_MEMORY = {}

# ── 安全哨兵（2026-10-01 新增）──
# 在规则分级之上加一层「语义复核 + 注入检测」，见 safety/sentinel.py。
# 作用：规则判危险时请模型结合上下文再确认一次，专治误报——
# `rm -rf /tmp/build` 与 `rm -rf /` 在纯规则眼里一模一样，但只有后者该拦。
# 配置段：config.toml 的 [safety]
SAFETY_SENTINEL = True      # 总开关；关掉后语义复核与注入检测都退化为「不表态」

CFG = {}

# ── 输出完整性开关（2026-09-29 新增）──
# FULL_TOOL_OUTPUT: 工具结果是否完整展示，True=不截断不折叠（用户要求「不许省略」）
FULL_TOOL_OUTPUT = True

#: [2026-10-25 TUI 终端适配] 配色档位（auto/truecolor/256/16/none，空=auto）与默认主题。
#: 不同终端把 16 色名字映射成各自调色板（同一界面"变色"），显式档位可钉死一致性。
TUI_COLOR_MODE = ""
TUI_THEME = "dark"
#: [2026-10-29 G9；2026-11-09 R136.66 扩到 10 语种] 界面语言。取值优先级见
#: `i18n.current()`（进程覆盖 > XLLY_LANG > 本配置 > zh）；取值集合见
#: `i18n.LANGS`（zh/en/ja/ko/es/fr/de/ru/pt/zh-TW），非法值回落 zh 并留痕。
UI_LANGUAGE = "zh"
# [2026-10-16 用户决定·砍掉治理] CONTEXT_DEDUP / CONTEXT_MAX_LEVEL 两个开关**已删除**：
# 用户判定"上下文治理太鸡肋，只需要上下文压缩"。现在压缩只有一条策略
# （规则折叠 + 压旧工具结果 + 需要时模型摘要），没有级别可配。
# 需要关掉压缩的极端场景，可把 max_context_chars 调大（压缩就不会被触发）。

# ── 0.28 新增：上下文摘要与关键结论钉住 ──────────────────────────────
# [2026-10-16 用户决定·砍掉治理] CONTEXT_AUTO_SUMMARIZE（是否允许模型摘要）
# 与 CONTEXT_SUMMARY_RATIO 两个开关**已删除**：压缩本来就该在超预算时自动发生，
# 再挂一个"允许/不允许"的开关属于治理层的自我加戏。
# 保留冷却（防抖防烧钱）与钉住上限（关键结论不被压掉）。
CONTEXT_SUMMARY_COOLDOWN = 60.0   # 两次自动摘要的最小间隔（秒），防抖防烧钱
# [2026-10-30 新增·省 token] 压缩请求是否回放会话自己的前缀。
# True（默认）：把原 system + 旧段消息原样发过去，指令只追加在最后 —— 前缀与
# 会话上一次请求一致，提供方上下文缓存能命中，压缩只付「指令 + 摘要输出」。
# False：退回旧行为（另起干净请求、把旧段拼成文本再发），只有不支持缓存的
# provider（如 ollama 本地）才值得这么做。
CONTEXT_SUMMARY_REPLAY_PREFIX = True
CONTEXT_PIN_MAX = 20              # 最多钉住多少条「任务关键结论」
# [2026-10-16 新增·审计发现] "该开新对话了"的占用阈值（context.rotation_needed 用）。
#   原来代码写 `getattr(config, "ROTATE_THRESHOLD", 0.95)`，而常量不存在 →
#   固定 0.95、用户改不了，而这个阈值决定"继续硬压"还是"开新对话 + 交接摘要"。
ROTATE_THRESHOLD = 0.95           # 占用到该比例建议换新对话（0.5~0.99，非法回落 0.95）

# ── 0.28 新增：任务断点持久化 ───────────────────────────────────────
TASK_ENABLED = True               # 是否启用 save-task/load-task/list-task
TASK_AUTOSAVE_STEPS = 5           # 每 N 步自动落一次断点（0=只在手动/中断时落）
TASK_KEEP = 50                    # 断点文件保留个数（超出按时间淘汰最旧）

# ── 0.28 新增：CKG 项目代码本地向量检索（默认关闭）────────────────────
CKG_ENABLED = False               # 总开关；关闭时命令仍可用但要显式开
CKG_AUTO_INJECT = False           # 是否自动把检索命中片段注入上下文
CKG_TOP_K = 5                     # 默认召回条数
CKG_MAX_CHARS = 800               # 注入上下文的字符预算（防止吃掉上下文）
CKG_DIR = "."                     # 默认索引目录（相对当前工作目录）

# ── 0.28 新增：批量任务脚本（.task）──────────────────────────────────
BATCH_ENABLED = True
BATCH_MAX_STEPS = 50              # 单个 .task 最多多少个子任务

# ── 0.28 新增：插件启停清单 ─────────────────────────────────────────
PLUGIN_STATE_ENABLED = True

# ── 0.28 新增：持久日志 ─────────────────────────────────────────────
# [0.28] 原来日志级别只能由环境变量 XLLY_LOG_LEVEL 决定（config.toml 配不了），
# 且模型「思考正文」完全不落盘。这里把它做成可配 + 可回溯。
LOG_LEVEL = "INFO"                # DEBUG/INFO/WARN/ERROR
LOG_PERSIST_THOUGHTS = False      # 是否把思考正文写进回合日志（默认关：体积+隐私）
LOG_PERSIST_TOOLS = True          # 是否记录工具调用/结果摘要
LOG_TURN_FILE = True              # 是否写 turns-YYYYMMDD.jsonl 回合日志
LOG_KEEP_DAYS = 14                # 回合日志保留天数

# ── 0.28 新增：文件写保护 ───────────────────────────────────────────
FILES_DIFF_PREVIEW = True         # 有确认通道时，写前给 unified diff 并等确认
FILES_FRESHNESS_GUARD = True      # 覆盖前校验「读过之后没被外部改过」
FILES_BACKUP = True               # 工作区外的写入前留 .bak（软链接/备份都不可用时兜底）

# ── 0.28.1 新增：情节记忆注入 ───────────────────────────────────────
# 原先情节记忆只写不读（实测 93 条，accesses 全 0）。接上注入后，
# 「我上次跟你讲过」才有机制支撑，recall() 才会回写 accesses 让衰减生效。
EPISODIC_INJECT = True            # 每轮按用户输入召回相关往事注入快照
EPISODIC_INJECT_TOP = 2           # 注入几条（1-5，宁少勿多，避免占满上下文）

# ── 0.44 新增：长记忆（按相关度选，不再全量发送） ─────────────────────
# [2026-10-25 用户「做长记忆模块，合理发送记忆而不是每次全量发送」]
# 旧 layers.prompt_block 是「三层各 20 行拼完再 text[:1200] 砍尾」；
# 现在改为相关度检索 + 预算裁剪，命中 0 条就一个字都不发。
LONGTERM_ENABLED = True           # 关掉则回退旧的「分层全量」注入
LONGTERM_TOP = 5                  # 每轮最多注入几条
LONGTERM_BUDGET = 600             # 注入文本的硬字符上限
LONGTERM_HALF_LIFE_DAYS = 30      # 时间衰减半衰期（天）

# ── 0.44.2 新增：记忆改为「按需查库」，不再每轮自动注入 ───────────────
# [2026-10-31 用户「有层级，记忆库下包含工作区库、工作区库包含会话库；
#  不需要每一次都发给模型，只有需要时调用数据库工具，定向调用记忆库」]
# 默认 False：快照里不再自动拼长期记忆/情节记忆/分层摘要；模型需要时用
# db_query / recall / memory_layers / episode_recall / workspace_memory
# 定向查。打开（config 里 memory.auto_inject = true）才恢复旧的自动注入。
MEMORY_AUTO_INJECT = False

# ── 0.28.1 新增：学习闭环 ───────────────────────────────────────────
# [2026-10-10] 此前两项默认关：判据靠"结果前缀是否以错误开头"猜，而全库 160+
# 个**成功**结果也以 `[!!]` 开头，会把成功当失败、写编造教训。
# 现在成败真值随 tool_result 事件落进 trace（agent/loop._emit 写 ok 字段），
# learning_loop 首选它，前缀只作旧 trace 兜底 —— 判据从"猜"变成"读"。
LEARNING_SINK = True              # 失败自动沉淀成经验
LEARNING_FEEDBACK = True          # 按成败调经验权重 / 技能转正

# ── 0.28 新增：安全二次确认 ─────────────────────────────────────────
# [0.28] 必须知道：默认 PERMISSION_LEVEL="full" + PERMISSION_AUTO.max_risk=
# "critical" 时，光把工具登记进 classifier.TOOL_RISK **仍会被自动放行**。
# 所以高危四类（批量删除/改系统配置/内网穿透/网络扫描）改为「工具内部强制
# 两次确认」，这两个开关控制该机制。
SAFETY_FORCE_ASK = True           # 四类高危操作强制询问（无视 full 档）
SAFETY_DOUBLE_CONFIRM = True      # 是否要求两次确认

# ── 0.28 新增：嵌入向量是否强制本地 ─────────────────────────────────
# [0.28] llm/embeddings.embed() 原先「先试远端 /embeddings，失败才用本地哈希」，
# 也就是填了 API key 就会把文本（可能含源码）发到云端。CKG 要求「不上传源码」，
# 会在建库/检索期间临时强制本地；需要全局禁止外传时可把这里设为 True。
EMBED_LOCAL_ONLY = False

# ── 热加载开关（2026-09-29 新增）──
# HOTLOAD_ENABLED: 每轮对话自动扫描并加载新插件/改过的工具模块
# HOTLOAD_COOLDOWN: 两次扫描的最小间隔（秒），防止高频对话反复扫盘
# HOTLOAD_AUTO_UNLOCK: 新加载的工具是否自动解锁（插件写了就是要用的）
HOTLOAD_ENABLED = True
HOTLOAD_COOLDOWN = 1.0
HOTLOAD_AUTO_UNLOCK = True

# 模型参数（由 apply 填充）
MODEL_TEMPERATURE = 0.3
# [2026-10-16 新增·审计发现] 视觉专用温度。原来 `llm/client.py` 写
#   `getattr(config, "VISION_TEMPERATURE", <MODEL_TEMPERATURE>)`，而常量不存在 →
#   这个旋钮**设不了**。现在补上，并规定 None/空 = 跟 MODEL_TEMPERATURE 走
#   （即默认行为与改动前**完全一致**，只是多了一个"可以显式设置"的口子）。
VISION_TEMPERATURE = None
MODEL_MAX_TOKENS = 16384
MODEL_EFFORT = ""  # 思考强度：low / high / max，空=用模型默认
#: 「用户没改过」的哨兵值，同时是窗口正常时的等价预算。
# [2026-11-05 用户「调」] 从 200000 提到 1048576，跟 context_window 口径一致：
# 1M token 窗口按 CHARS_PER_TOKEN=1.0 推导出来就是 1048576 字符，默认值
# 跟推导值对齐后，status 里不再出现「窗口 1M 但预算只有 20 万」的割裂。
MAX_CONTEXT_CHARS_DEFAULT = 1048576
#: 窗口读不到时的保守回退（不能跟着提到 1M —— 未知窗口配 1M 预算会顶爆）。
MAX_CONTEXT_CHARS_FALLBACK = 200000
MAX_CONTEXT_CHARS = MAX_CONTEXT_CHARS_DEFAULT
# 模型上下文窗口（token）。状态栏上下文百分比、工具上下文占比都以它为分母。
# [2026-09-29 新增] 之前 repl 写死 1048576、tool_context 又拿对话字符预算当
# 分母，两处口径打架，换个模型百分比就失真。统一收进配置做唯一真源。
CONTEXT_WINDOW = 1048576
TOOL_TIMEOUT = 60
LLM_TIMEOUT = 300
RETRY_TIMES = 4
# [2026-10-16 新增] 单次退避上限（秒）。服务端给 Retry-After 时也会夹到这个上限：
# 超过上限且还有备用 provider 就直接换过去（见 llm/client._wait_plan）。
RETRY_AFTER_CAP = 30
PLAN_THRESHOLD = 4
MODEL_TOP_P = 1.0
MODEL_FREQ_PENALTY = 0.0
MODEL_PRESENCE_PENALTY = 0.0
MODEL_SEED = -1

# 子 Agent / 并行（由 apply 填充）
# [2026-10-05 修] 初值原来与 DEFAULTS 不一致（15/8/600 vs 200/16/1800）。
# 这些初值在 apply() 之前就会被读到（例如 config.apply 还没跑时的工具调用），
# 于是同一个设置在不同时机能读出 15 / 40 / 200 三个值（第四处在
# orchestrator.py 的模块常量）。现在统一按 DEFAULTS 来。
SUBAGENT_MAX_STEPS = 200
MAX_WORKERS = 16
SUBAGENT_TIMEOUT = 1800


def _apply_arch(cfg):
    """架构层与分布式编排参数（A2：从 `apply` 整段下沉，逐字迁移）。"""
    global ARCHITECTURE, ARCH_MAX_ROUNDS, ARCH_MAX_TOKENS, ARCH_DEBATE_ROLES
    global ARCH_PROBE_MAX, ARCH_PORT_MAX_STEPS, ARCH_PORT_CHECKS
    global ARCH_PORT_REMOTE_CMD, ARCH_PORT_REMOTE_PRELUDE
    global ARCH_FRUGAL_MAX_ROUNDS, ARCH_FRUGAL_MIN_OUTPUT_TOKENS
    global ARCH_FRUGAL_STEP_CHARS, ARCH_CASCADE_CHEAP_STEPS
    global ARCH_CASCADE_RETRY, ARCH_CASCADE_STRONG_REF_TOKENS, ARCH_CHEAP_MODEL
    global ARCH_UNION_CONCURRENCY, ARCH_TOURNAMENT_TRIES
    global ARCH_TOURNAMENT_MAX_STEPS, ARCH_XLLY_MAX_STAGES
    global ARCH_UNION_DISTRIBUTE, ARCH_UNION_STRICT
    global ARCH_FLEET_PEERS, ARCH_FLEET_TIMEOUT, ARCH_FLEET_MIN_RESPONSES

    a = cfg.get("agent", {})
    # [2026-10-11] 架构层：默认 react（= 现状）。非法名字由 arch 层回退 react。
    ARCHITECTURE = str(a.get("architecture", "react") or "react")
    ARCH_MAX_ROUNDS = int(a.get("arch_max_rounds", 3) or 3)
    ARCH_MAX_TOKENS = int(a.get("arch_max_tokens", 150000) or 150000)
    ARCH_DEBATE_ROLES = str(a.get("arch_debate_roles", "architect,researcher")
                            or "architect,researcher")
    try:
        ARCH_PROBE_MAX = int(a.get("arch_probe_max", 3) or 3)
    except (TypeError, ValueError):
        ARCH_PROBE_MAX = 3
    try:
        ARCH_PORT_MAX_STEPS = int(a.get("arch_port_max_steps", 3) or 3)
    except (TypeError, ValueError):
        ARCH_PORT_MAX_STEPS = 3
    ARCH_PORT_CHECKS = str(a.get("arch_port_checks", "") or "")
    ARCH_PORT_REMOTE_CMD = str(a.get("arch_port_remote_cmd", "") or "")
    ARCH_PORT_REMOTE_PRELUDE = str(a.get("arch_port_remote_prelude", "") or "")
    try:
        ARCH_FRUGAL_MAX_ROUNDS = int(a.get("arch_frugal_max_rounds", 2) or 2)
    except (TypeError, ValueError):
        ARCH_FRUGAL_MAX_ROUNDS = 2
    try:
        ARCH_FRUGAL_MIN_OUTPUT_TOKENS = int(
            a.get("arch_frugal_min_output_tokens", 24) or 24)
    except (TypeError, ValueError):
        ARCH_FRUGAL_MIN_OUTPUT_TOKENS = 24
    try:
        ARCH_FRUGAL_STEP_CHARS = int(a.get("arch_frugal_step_chars", 2000) or 2000)
    except (TypeError, ValueError):
        ARCH_FRUGAL_STEP_CHARS = 2000
    try:
        ARCH_CASCADE_CHEAP_STEPS = int(a.get("arch_cascade_cheap_steps", 6) or 6)
    except (TypeError, ValueError):
        ARCH_CASCADE_CHEAP_STEPS = 6
    try:
        ARCH_CASCADE_RETRY = int(a.get("arch_cascade_retry", 1) or 0)
    except (TypeError, ValueError):
        ARCH_CASCADE_RETRY = 1
    try:
        ARCH_CASCADE_STRONG_REF_TOKENS = int(
            a.get("arch_cascade_strong_ref_tokens", 0) or 0)
    except (TypeError, ValueError):
        ARCH_CASCADE_STRONG_REF_TOKENS = 0
    ARCH_CHEAP_MODEL = str(a.get("arch_cheap_model", "") or "")
    try:
        ARCH_UNION_CONCURRENCY = max(1, int(a.get("arch_union_concurrency", 1) or 1))
    except (TypeError, ValueError):
        ARCH_UNION_CONCURRENCY = 1
    try:
        ARCH_TOURNAMENT_TRIES = max(1, int(a.get("arch_tournament_tries", 3) or 3))
    except (TypeError, ValueError):
        ARCH_TOURNAMENT_TRIES = 3
    try:
        ARCH_TOURNAMENT_MAX_STEPS = max(1, int(a.get("arch_tournament_max_steps", 6) or 6))
    except (TypeError, ValueError):
        ARCH_TOURNAMENT_MAX_STEPS = 6
    try:
        ARCH_XLLY_MAX_STAGES = max(1, int(a.get("arch_xlly_max_stages", 4) or 4))
    except (TypeError, ValueError):
        ARCH_XLLY_MAX_STAGES = 4
    # [2026-10-17 v2 M4] 分布式编排（arch/union.py 的 ASSIGN 与 arch/fleet.py）。
    # 默认全关/空 —— 不开时两个架构的行为与升级前逐字节一致。
    try:
        ARCH_UNION_DISTRIBUTE = max(0, min(1, int(a.get("arch_union_distribute", 0) or 0)))
    except (TypeError, ValueError):
        ARCH_UNION_DISTRIBUTE = 0
    try:
        ARCH_UNION_STRICT = max(0, min(1, int(a.get("arch_union_strict", 0) or 0)))
    except (TypeError, ValueError):
        ARCH_UNION_STRICT = 0
    ARCH_FLEET_PEERS = str(a.get("arch_fleet_peers", "") or "").strip()
    try:
        ARCH_FLEET_TIMEOUT = max(5, int(a.get("arch_fleet_timeout", 120) or 120))
    except (TypeError, ValueError):
        ARCH_FLEET_TIMEOUT = 120
    try:
        ARCH_FLEET_MIN_RESPONSES = max(1, int(a.get("arch_fleet_min_responses", 2) or 2))
    except (TypeError, ValueError):
        ARCH_FLEET_MIN_RESPONSES = 2


def _apply_agents(cfg):
    """跨设备 agent 互联参数（A2：从 `apply` 整段下沉，逐字迁移）。"""
    global AGENTS_LANG_ENABLED, AGENTS_LANG_SELF_NAME, AGENTS_LANG_TOKEN
    global AGENTS_LANG_PEERS, AGENTS_LANG_TIMEOUT, AGENTS_LANG_TASK_MAX_SECONDS
    global AGENTS_LANG_ALLOW_TASKS, AGENTS_LANG_PORT, AGENTS_LANG_ROLE
    global AGENTS_LANG_ACCEPT_MASTER, AGENTS_LANG_AUTO_LEARN, AGENTS_LANG_PULL
    global AGENTS_LANG_MAX_SKEW, AGENTS_LANG_RATE_LIMIT_PER_MIN
    global AGENTS_LANG_AUDIT, AGENTS_LANG_LEASE_SECONDS
    global AGENTS_LANG_MAX_ATTEMPTS, AGENTS_LANG_DONE_KEEP
    global AGENTS_LANG_CANCEL_POLL_INTERVAL, AGENTS_LANG_CAPS_TAGS
    global AGENTS_LANG_FLEET_TIMEOUT, AGENTS_LANG_ACCEPT_HANDOFF
    global AGENTS_LANG_HANDOFF_KEEP, AGENTS_LANG_SYNC_LESSONS
    global AGENTS_LANG_DISCOVERY, AGENTS_LANG_DISCOVERY_PORT
    global AGENTS_LANG_DISCOVERY_INTERVAL, AGENTS_LANG_DISCOVERY_TTL
    global AGENTS_LANG_MAX_WAIT

    # [2026-10-11] agent's lang：跨设备 agent 互联（config.toml 的 [agents] 段）
    _ag = cfg.get("agents") or {}
    AGENTS_LANG_ENABLED = bool(_ag.get("enabled", True))
    AGENTS_LANG_SELF_NAME = str(_ag.get("self_name", "") or "")
    AGENTS_LANG_TOKEN = str(_ag.get("token", "") or "")
    # [2026-10-28 修·真缺陷] 原来是 `str(...)`：`[agents.peers]` 写成 TOML 表时
    # 被转成 "{'devB': 'http://...'}" 这种 Python repr，而 `parse_config_peers`
    # 只认「紧凑串 phone@host:port」或 JSON 数组 → 解析出 0 个 peer，
    # 跨设备名册永远是空的（agents_lang / reliable 两个套件抓到）。
    # 这里保留原类型：表就是 dict、紧凑串就是 str，交给 registry 统一解析。
    AGENTS_LANG_PEERS = _ag.get("peers", "") or ""
    try:
        AGENTS_LANG_TIMEOUT = max(1, int(_ag.get("timeout", 60) or 60))
    except (TypeError, ValueError):
        AGENTS_LANG_TIMEOUT = 60
    try:
        AGENTS_LANG_TASK_MAX_SECONDS = max(5, int(_ag.get("task_max_seconds", 120) or 120))
    except (TypeError, ValueError):
        AGENTS_LANG_TASK_MAX_SECONDS = 120
    AGENTS_LANG_ALLOW_TASKS = bool(_ag.get("allow_tasks", True))
    try:
        AGENTS_LANG_PORT = int(_ag.get("port", 8765) or 8765)
    except (TypeError, ValueError):
        AGENTS_LANG_PORT = 8765
    _role = str(_ag.get("role", "master") or "master").strip().lower()
    AGENTS_LANG_ROLE = _role if _role in ("master", "worker") else "master"
    AGENTS_LANG_ACCEPT_MASTER = bool(_ag.get("accept_master", True))
    AGENTS_LANG_AUTO_LEARN = bool(_ag.get("auto_learn", True))
    AGENTS_LANG_PULL = bool(_ag.get("pull", False))
    # [2026-10-17 新增·v2 M1] 可靠投递旋钮（全部登记 DEFAULTS.agent；关掉=与 v1 一致）
    try:
        _ms = _ag.get("max_skew", 600)
        AGENTS_LANG_MAX_SKEW = max(0, int(600 if _ms is None else _ms))
    except (TypeError, ValueError):
        AGENTS_LANG_MAX_SKEW = 600
    try:
        _rl = _ag.get("rate_limit_per_min", 0)
        AGENTS_LANG_RATE_LIMIT_PER_MIN = max(0, int(_rl or 0))
    except (TypeError, ValueError):
        AGENTS_LANG_RATE_LIMIT_PER_MIN = 0
    AGENTS_LANG_AUDIT = bool(_ag.get("audit", False))
    try:
        _ls = _ag.get("lease_seconds", 600)
        AGENTS_LANG_LEASE_SECONDS = max(0, int(600 if _ls is None else _ls))
    except (TypeError, ValueError):
        AGENTS_LANG_LEASE_SECONDS = 600
    try:
        _ma = _ag.get("max_attempts", 3)
        AGENTS_LANG_MAX_ATTEMPTS = max(1, int(3 if _ma is None else _ma))
    except (TypeError, ValueError):
        AGENTS_LANG_MAX_ATTEMPTS = 3
    try:
        _dk = _ag.get("done_keep", 200)
        AGENTS_LANG_DONE_KEEP = max(1, int(200 if _dk is None else _dk))
    except (TypeError, ValueError):
        AGENTS_LANG_DONE_KEEP = 200
    try:
        _cp = _ag.get("cancel_poll_interval", 15)
        AGENTS_LANG_CANCEL_POLL_INTERVAL = max(1, int(15 if _cp is None else _cp))
    except (TypeError, ValueError):
        AGENTS_LANG_CANCEL_POLL_INTERVAL = 15
    # [2026-10-17 新增·v2 M2] 能力清单与路由旋钮（空/默认=与 M1 行为一致）
    AGENTS_LANG_CAPS_TAGS = str(_ag.get("caps_tags", "") or "")
    try:
        _ft = _ag.get("fleet_timeout", 3)
        AGENTS_LANG_FLEET_TIMEOUT = max(1, int(3 if _ft is None else _ft))
    except (TypeError, ValueError):
        AGENTS_LANG_FLEET_TIMEOUT = 3
    # [2026-10-17 新增·v2 M5] 协作状态与续用（设计稿 §5.5；默认口径见常量段注释）
    AGENTS_LANG_ACCEPT_HANDOFF = bool(_ag.get("accept_handoff", True))
    try:
        AGENTS_LANG_HANDOFF_KEEP = max(1, int(_ag.get("handoff_keep", 5) or 5))
    except (TypeError, ValueError):
        AGENTS_LANG_HANDOFF_KEEP = 5
    AGENTS_LANG_SYNC_LESSONS = bool(_ag.get("sync_lessons", False))
    # [2026-10-17 新增·v2 M6] 发现与延迟（设计稿 §5.6；默认=与 M5 行为一致）
    _dv = str(_ag.get("discovery", "off") or "off").strip().lower()
    AGENTS_LANG_DISCOVERY = _dv if _dv in ("off", "broadcast") else "off"
    try:
        AGENTS_LANG_DISCOVERY_PORT = max(
            1, min(65535, int(_ag.get("discovery_port", 8766) or 8766)))
    except (TypeError, ValueError):
        AGENTS_LANG_DISCOVERY_PORT = 8766
    try:
        AGENTS_LANG_DISCOVERY_INTERVAL = max(
            1, int(_ag.get("discovery_interval", 15) or 15))
    except (TypeError, ValueError):
        AGENTS_LANG_DISCOVERY_INTERVAL = 15
    try:
        AGENTS_LANG_DISCOVERY_TTL = max(5, int(_ag.get("discovery_ttl", 60) or 60))
    except (TypeError, ValueError):
        AGENTS_LANG_DISCOVERY_TTL = 60
    try:
        _mws = _ag.get("max_wait", 25)
        AGENTS_LANG_MAX_WAIT = max(0, int(25 if _mws is None else _mws))
    except (TypeError, ValueError):
        AGENTS_LANG_MAX_WAIT = 25


def _apply_feature_switches(cfg):
    """0.28+ 功能开关与模型参数装配（A2：从 `apply` 整段下沉，逐字迁移）。

    坏值一律回退默认，不让单个字段拖垮整份配置。
    """
    global CONTEXT_SUMMARY_COOLDOWN, CONTEXT_PIN_MAX
    global CONTEXT_SUMMARY_REPLAY_PREFIX
    global CONTEXT_TRIM_BYTES, TOOL_PARALLELISM
    global TASK_ENABLED, TASK_AUTOSAVE_STEPS, TASK_KEEP
    global CKG_ENABLED, CKG_AUTO_INJECT, CKG_TOP_K, CKG_MAX_CHARS, CKG_DIR
    global BATCH_ENABLED, BATCH_MAX_STEPS
    global PLUGIN_STATE_ENABLED
    global LOG_LEVEL, LOG_PERSIST_THOUGHTS, LOG_PERSIST_TOOLS
    global LOG_TURN_FILE, LOG_KEEP_DAYS
    global FILES_DIFF_PREVIEW, FILES_FRESHNESS_GUARD, FILES_BACKUP

    def _b28(sec, key, default):
        """宽松布尔：字符串 'false'/'0'/'no'/'off'/'' 都当 False。"""
        v = sec.get(key, default)
        if isinstance(v, str):
            return v.strip().lower() not in ("0", "false", "no", "off", "")
        return bool(v)

    def _f28(sec, key, default, lo=None, hi=None):
        try:
            v = float(sec.get(key, default))
        except (TypeError, ValueError):
            v = float(default)
        if lo is not None:
            v = max(lo, v)
        if hi is not None:
            v = min(hi, v)
        return v

    def _i28(sec, key, default, lo=None):
        try:
            v = int(sec.get(key, default))
        except (TypeError, ValueError):
            v = int(default)
        if lo is not None:
            v = max(lo, v)
        return v

    _c28 = cfg.get("context", {}) or {}
    # [2026-10-16 用户决定·砍掉治理] auto_summarize / summary_ratio 两个键已删除
    # （压缩不再需要"允许/不允许"的开关，超预算就压）。
    CONTEXT_SUMMARY_COOLDOWN = _f28(_c28, "summary_cooldown", 60.0, 0.0)
    CONTEXT_PIN_MAX = _i28(_c28, "pin_max", 20, 1)
    CONTEXT_SUMMARY_REPLAY_PREFIX = _b28(_c28, "summary_replay_prefix", True)
    # [2026-11-10 接线] 工具输出裁剪阈值：0/坏值一律回退 8192（模块默认）。
    CONTEXT_TRIM_BYTES = _i28(_c28, "trim_bytes", 8192, 1)
    # [2026-11-10 接线] 工具并发度：与 tool_scheduler 的 1-32 上限同口径。
    _tl28 = cfg.get("tools", {}) or {}
    TOOL_PARALLELISM = min(32, _i28(_tl28, "parallelism", 8, 1))

    _t28 = cfg.get("task", {}) or {}
    TASK_ENABLED = _b28(_t28, "enabled", True)
    TASK_AUTOSAVE_STEPS = _i28(_t28, "autosave_steps", 5, 0)
    TASK_KEEP = _i28(_t28, "keep", 50, 1)

    _k28 = cfg.get("ckg", {}) or {}
    CKG_ENABLED = _b28(_k28, "enabled", False)
    CKG_AUTO_INJECT = _b28(_k28, "auto_inject", False)
    CKG_TOP_K = _i28(_k28, "top_k", 5, 1)
    CKG_MAX_CHARS = _i28(_k28, "max_chars", 800, 100)
    CKG_DIR = str(_k28.get("dir", ".") or ".")

    _bt28 = cfg.get("batch", {}) or {}
    BATCH_ENABLED = _b28(_bt28, "enabled", True)
    BATCH_MAX_STEPS = _i28(_bt28, "max_steps", 50, 1)

    _p28 = cfg.get("plugin", {}) or {}
    PLUGIN_STATE_ENABLED = _b28(_p28, "state_enabled", True)

    _l28 = cfg.get("log", {}) or {}
    LOG_LEVEL = str(_l28.get("level", "INFO") or "INFO").strip().upper()
    if LOG_LEVEL not in ("DEBUG", "INFO", "WARN", "ERROR"):
        LOG_LEVEL = "INFO"
    LOG_PERSIST_THOUGHTS = _b28(_l28, "persist_thoughts", False)
    LOG_PERSIST_TOOLS = _b28(_l28, "persist_tools", True)
    LOG_TURN_FILE = _b28(_l28, "turn_file", True)
    LOG_KEEP_DAYS = _i28(_l28, "keep_days", 14, 1)

    _f28s = cfg.get("files", {}) or {}
    FILES_DIFF_PREVIEW = _b28(_f28s, "diff_preview", True)
    FILES_FRESHNESS_GUARD = _b28(_f28s, "freshness_guard", True)
    FILES_BACKUP = _b28(_f28s, "backup", True)

    # 日志级别同步到 logger（它自己只认环境变量，见 0.28 的 logger 改动）
    try:
        from . import logger as _lg28
        _lg28.set_level(LOG_LEVEL)
    except Exception as _e:
        _qnote(_e, "config.py:953")



def _apply_memory_switches(cfg):
    """情节/长记忆/学习/安全/向量开关（A2 续拆，逐字迁移）。"""
    global EPISODIC_INJECT, EPISODIC_INJECT_TOP
    global LONGTERM_ENABLED, LONGTERM_TOP, LONGTERM_BUDGET
    global LONGTERM_HALF_LIFE_DAYS, MEMORY_AUTO_INJECT
    global LEARNING_SINK, LEARNING_FEEDBACK
    global SAFETY_FORCE_ASK, SAFETY_DOUBLE_CONFIRM
    global EMBED_LOCAL_ONLY

    def _b28(sec, key, default):
        """宽松布尔：字符串 'false'/'0'/'no'/'off'/'' 都当 False。"""
        v = sec.get(key, default)
        if isinstance(v, str):
            return v.strip().lower() not in ("0", "false", "no", "off", "")
        return bool(v)

    # [2026-10-10 新增] 情节记忆注入。默认开：此前 93 条情节记忆只写不读
    # （accesses 全 0），接上注入才谈得上"越用越记得牢"。
    _ep28 = cfg.get("memory", {}) or {}
    if isinstance(_ep28.get("episodic_inject"), (bool, str, int)):
        EPISODIC_INJECT = _b28(_ep28, "episodic_inject", True)
    if isinstance(_ep28.get("episodic_inject_top"), (int, str)):
        try:
            EPISODIC_INJECT_TOP = max(1, min(int(_ep28.get("episodic_inject_top")), 5))
        except (TypeError, ValueError):
            pass
    # [0.44] 长记忆：默认开，条数/预算/半衰期都可配
    # [2026-10-27] 补声明 global：原实现漏了这组声明，赋值落在 apply 的局部，
    # 配置里的 longterm_* 从未写回模块全局（与 PERMISSION_AUTO 同类缺陷）。
    if _ep28.get("longterm_enabled") is not None:
        LONGTERM_ENABLED = _b28(_ep28, "longterm_enabled", True)
    if isinstance(_ep28.get("longterm_top"), (int, str)):
        try:
            LONGTERM_TOP = max(1, min(int(_ep28.get("longterm_top")), 20))
        except (TypeError, ValueError):
            pass
    if isinstance(_ep28.get("longterm_budget"), (int, str)):
        try:
            LONGTERM_BUDGET = max(120, min(int(_ep28.get("longterm_budget")), 4000))
        except (TypeError, ValueError):
            pass
    # [0.44.2] 记忆按需查库：默认关自动注入（打开才恢复旧的每轮注入）
    if _ep28.get("auto_inject") is not None:
        MEMORY_AUTO_INJECT = _b28(_ep28, "auto_inject", False)
    if isinstance(_ep28.get("longterm_half_life_days"), (int, str)):
        try:
            LONGTERM_HALF_LIFE_DAYS = max(
                1, min(int(_ep28.get("longterm_half_life_days")), 3650))
        except (TypeError, ValueError):
            pass

    # [0.28.1] 学习闭环开关
    _ln28 = cfg.get("learning", {}) or {}
    if _ln28.get("sink") is not None:
        LEARNING_SINK = _b28(_ln28, "sink", True)
    if _ln28.get("feedback") is not None:
        LEARNING_FEEDBACK = _b28(_ln28, "feedback", True)

    _sf28 = cfg.get("safety", {}) or {}
    SAFETY_FORCE_ASK = _b28(_sf28, "force_ask", True)
    SAFETY_DOUBLE_CONFIRM = _b28(_sf28, "double_confirm", True)

    _e28 = cfg.get("embed", {}) or {}
    EMBED_LOCAL_ONLY = _b28(_e28, "local_only", False)


def _apply_model_params(cfg):
    """模型参数与子 Agent 规模（A2 续拆，逐字迁移）。"""
    global MODEL_TEMPERATURE, MODEL_MAX_TOKENS, MAX_CONTEXT_CHARS, MODEL_EFFORT
    global VISION_TEMPERATURE
    global CONTEXT_WINDOW
    global TOOL_TIMEOUT, LLM_TIMEOUT, RETRY_TIMES, RETRY_AFTER_CAP, PLAN_THRESHOLD
    global MODEL_TOP_P, MODEL_FREQ_PENALTY, MODEL_PRESENCE_PENALTY, MODEL_SEED
    global SUBAGENT_MAX_STEPS, MAX_WORKERS, SUBAGENT_TIMEOUT

    mp = cfg.get("model_params", {}) or {}

    # [2026-10-13 修·真机事故] 配置值做算术前必须容忍 list/str/None/脏值，
    # 任何单个坏值都不许拖垮整份配置。
    def _as_num(raw, default, cast):
        if isinstance(raw, (list, tuple)):
            raw = raw[0] if raw else default
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return cast(default)
        if isinstance(raw, bool):
            return cast(default)
        try:
            return cast(raw)
        except (TypeError, ValueError):
            try:
                return cast(float(str(raw).strip()))
            except (TypeError, ValueError):
                from . import logger as _lg_bad
                _lg_bad.warn("配置值非法（%r），回退默认 %r" % (raw, default),
                             tag="config")
                return cast(default)

    def _as_int(raw, default):
        return _as_num(raw, default, int)

    def _as_float(raw, default):
        return _as_num(raw, default, float)

    MODEL_TEMPERATURE = _as_float(mp.get("temperature", 0.3), 0.3)
    # [2026-10-16 修] 视觉专用温度：None/空/非法 -> None（= 跟 MODEL_TEMPERATURE 走）。
    _vt = mp.get("vision_temperature", None)
    if _vt is None or (isinstance(_vt, str) and _vt.strip().lower() in ("", "none")):
        VISION_TEMPERATURE = None
    else:
        try:
            VISION_TEMPERATURE = float(_vt)
        except (TypeError, ValueError):
            VISION_TEMPERATURE = None
    MODEL_MAX_TOKENS = _as_int(mp.get("max_tokens", 4096), 4096)
    MODEL_EFFORT = str(mp.get("effort", "") or "").strip().lower()
    MAX_CONTEXT_CHARS = _as_int(mp.get("max_context_chars",
                                       MAX_CONTEXT_CHARS_DEFAULT),
                                MAX_CONTEXT_CHARS_DEFAULT)
    # [2026-11-05 用户「是计算机的 1M」] 兜底值改回 1048576（二进制 1M）。
    # 2026-10-01 曾经为了状态栏不显示 976.6k 而改成十进制 1000000，但
    # human_tokens 已经能正确把 1048576 显示成 1M，那个理由不成立了。
    CONTEXT_WINDOW = _as_int(mp.get("context_window", 1048576), 1048576)
    if CONTEXT_WINDOW <= 0:
        CONTEXT_WINDOW = 1048576
    TOOL_TIMEOUT = _as_int(mp.get("tool_timeout", 30), 30)
    LLM_TIMEOUT = _as_int(mp.get("llm_timeout", 180), 180)
    RETRY_TIMES = _as_int(mp.get("retry_times", 3), 3)
    # 单次退避上限：夹住 2**attempt 与 Retry-After（0/缺失都回落到 30）
    RETRY_AFTER_CAP = _as_int(mp.get("retry_after_cap", 30), 30) or 30
    PLAN_THRESHOLD = _as_int(mp.get("plan_threshold", 3), 3)

    # [2026-10-01 fix] 配置文件里可能存着坏值（例如 TOML 不支持 null，
    # 写入 None 会变成字符串 "None"）。这里逐个兜底，坏值一律回退默认。
    def _num(key, default):
        try:
            return float(mp.get(key, default))
        except (TypeError, ValueError):
            from . import logger as _lg
            _lg.warn(f"配置项 {key} 值非法，回退默认 {default}", tag="config")
            return float(default)

    def _inum(key, default):
        try:
            return int(mp.get(key, default))
        except (TypeError, ValueError):
            from . import logger as _lg
            _lg.warn(f"配置项 {key} 值非法，回退默认 {default}", tag="config")
            return int(default)

    MODEL_TOP_P = _num("top_p", 1.0)
    MODEL_FREQ_PENALTY = _num("frequency_penalty", 0.0)
    MODEL_PRESENCE_PENALTY = _num("presence_penalty", 0.0)
    MODEL_SEED = _inum("seed", -1)

    a = cfg.get("agent", {})
    SUBAGENT_MAX_STEPS = int(a.get("subagent_max_steps", 200) or 200)
    MAX_WORKERS = int(a.get("max_workers", 16) or 16)
    SUBAGENT_TIMEOUT = int(a.get("subagent_timeout", 1800) or 1800)


def _apply_provider(cfg):
    """[A3] 厂商/模型：provider 段 → API_KEY / BASE_URL / MODEL / VISION_MODEL。"""
    global API_KEY, BASE_URL, MODEL, VISION_MODEL, PROVIDER
    PROVIDER = cfg.get("provider", "openai")
    if PROVIDER == "ollama":
        # [2026-12-08] 全新数据根/残缺 config 可能没有该段或 base_url；
        # 与 config_data.DEFAULTS 的 ollama 默认值保持一致，不能因缺键
        # 让 config.apply({}) 在启动/测试装配阶段直接 KeyError。
        o = cfg.get("ollama") or {}
        API_KEY = "ollama"
        BASE_URL = o.get("base_url", "http://127.0.0.1:11434/v1")
        MODEL = o.get("model", "llama3.2")
        VISION_MODEL = o.get("vision_model", "llava")
    else:
        # 缺 openai 段时同样走下面的环境变量/DEFAULTS 兜底；
        # 显式空段与缺段必须等价（旧实现只有前者不崩）。
        o = cfg.get("openai") or {}
        API_KEY = os.environ.get("OPENAI_API_KEY") or o.get("api_key", "")
        BASE_URL = os.environ.get("OPENAI_BASE_URL") or o.get("base_url", "https://api.openai.com/v1")
        MODEL = os.environ.get("OPENAI_MODEL") or o.get("model", "gpt-4o-mini")
        VISION_MODEL = os.environ.get("OPENAI_VISION_MODEL") or o.get("vision_model", MODEL)


def _apply_agent_core(cfg, a):
    """[A3] agent 段的前半：步数/阈值/截断/并行/目标预算上限。"""
    global MAX_STEPS, STEP_GUARD, REASONING_MAX_CHARS, DUP_LIMIT
    global SELF_DOUBT_STEP_LIMIT, SELF_DOUBT_THINK_CHARS
    global AUTOPILOT_MAX_STEPS, AUTOPILOT_ATTEMPTS, DIGEST_BUDGET
    global TOOL_HEAD, TOOL_TAIL, PARALLEL_MAX_TASKS, PER_ENTRY_CAP
    global HISTORY_TOOL_CHARS, ROTATE_THRESHOLD
    global GOAL_MAX_TOKENS, GOAL_MAX_SECONDS, GOAL_MAX_CONSEC_FAILS, GOAL_MAX_STEPS
    global GOAL_MAX_TOOL_CALLS, MAX_TOOL_CALLS_PER_TURN, DAG_MAX_TOTAL_RETRIES
    MAX_STEPS = a.get("max_steps", 60)
    # 闸 3 步数闸阈值：跟随当前预设的 agent.step_guard，0 = 不限制
    STEP_GUARD = int(a.get("step_guard", 0) or 0)
    REASONING_MAX_CHARS = int(a.get("reasoning_max_chars", 4000) or 0)
    DUP_LIMIT = int(a.get("dup_limit", 3) or 3)
    SELF_DOUBT_STEP_LIMIT = int(a.get("self_doubt_step_limit", 5) or 0)
    SELF_DOUBT_THINK_CHARS = int(a.get("self_doubt_think_chars", 800) or 0)
    AUTOPILOT_MAX_STEPS = int(a.get("autopilot_max_steps", 40) or 0)
    AUTOPILOT_ATTEMPTS = int(a.get("autopilot_attempts", 2) or 1)
    DIGEST_BUDGET = int(a.get("digest_budget", 6000) or 0)
    TOOL_HEAD = int(a.get("tool_head", 1200) or 1200)
    TOOL_TAIL = int(a.get("tool_tail", 500) or 500)
    # [2026-10-16 修] 这两个**不能用 `or` 兜底**：
    #   · history_tool_chars：0 是合法值（= 不限制），`or 2000` 会把它吃掉；
    #   · rotate_threshold：是 0~1 的比例，越界宁可回落默认，也不静默接受。
    _htc = a.get("history_tool_chars", 2000)
    try:
        HISTORY_TOOL_CHARS = int(_htc)
    except (TypeError, ValueError):
        HISTORY_TOOL_CHARS = 2000
    if HISTORY_TOOL_CHARS < 0:
        HISTORY_TOOL_CHARS = 0
    _rt = a.get("rotate_threshold", 0.95)
    try:
        ROTATE_THRESHOLD = float(_rt)
    except (TypeError, ValueError):
        ROTATE_THRESHOLD = 0.95
    if not (0.5 <= ROTATE_THRESHOLD <= 0.99):
        ROTATE_THRESHOLD = 0.95
    PARALLEL_MAX_TASKS = int(a.get("parallel_max_tasks", 10) or 10)
    PER_ENTRY_CAP = int(a.get("per_entry_cap", 4000) or 4000)
    GOAL_MAX_TOKENS = int(a.get("goal_max_tokens", 500000) or 500000)
    GOAL_MAX_SECONDS = int(a.get("goal_max_seconds", 7200) or 7200)
    GOAL_MAX_CONSEC_FAILS = int(a.get("goal_max_consec_fails", 5) or 5)
    GOAL_MAX_STEPS = int(a.get("goal_max_steps", 200) or 200)
    # [2026-11-09 新增·自主动作硬护栏] 三条摩擦阀接线（TOML 写了必须生效）
    try:
        GOAL_MAX_TOOL_CALLS = max(
            1, int(a.get("goal_max_tool_calls", 500) or 500))
    except (TypeError, ValueError):
        GOAL_MAX_TOOL_CALLS = 500
    try:
        MAX_TOOL_CALLS_PER_TURN = max(
            1, int(a.get("max_tool_calls_per_turn", 300) or 300))
    except (TypeError, ValueError):
        MAX_TOOL_CALLS_PER_TURN = 300
    try:
        DAG_MAX_TOTAL_RETRIES = max(
            0, int(a.get("dag_max_total_retries", 20) or 20))
    except (TypeError, ValueError):
        DAG_MAX_TOTAL_RETRIES = 20
    # [2026-11-03 健康检查] 近期新增能力的旋钮接线（不接的话 TOML 写了也不生效）
    global CTX_CACHE_MAX_MB, RETRIEVAL_BUDGET_CHARS, WORKING_BUDGET_RATIO
    global WATCHDOG_STALL_SECONDS, SUBAGENT_LEASE_TTL, SCHEDULER_MAX_WORKERS
    global MAX_CONCURRENT_TURNS, EVENT_PROACTIVE_ENABLED, PROACTIVE_WEBHOOK
    try:
        CTX_CACHE_MAX_MB = max(0, int(a.get("ctx_cache_max_mb", 64) or 0))
    except (TypeError, ValueError):
        CTX_CACHE_MAX_MB = 64
    try:
        RETRIEVAL_BUDGET_CHARS = max(0, int(a.get("retrieval_budget_chars", 0) or 0))
    except (TypeError, ValueError):
        RETRIEVAL_BUDGET_CHARS = 0
    try:
        WORKING_BUDGET_RATIO = float(a.get("working_budget_ratio", 1.0) or 1.0)
    except (TypeError, ValueError):
        WORKING_BUDGET_RATIO = 1.0
    WORKING_BUDGET_RATIO = min(1.0, max(0.1, WORKING_BUDGET_RATIO))
    try:
        WATCHDOG_STALL_SECONDS = max(30, int(a.get("watchdog_stall_seconds", 900) or 900))
    except (TypeError, ValueError):
        WATCHDOG_STALL_SECONDS = 900
    try:
        SUBAGENT_LEASE_TTL = max(1, int(a.get("subagent_lease_ttl", 120) or 120))
    except (TypeError, ValueError):
        SUBAGENT_LEASE_TTL = 120
    try:
        SCHEDULER_MAX_WORKERS = max(1, int(a.get("scheduler_max_workers", 2) or 2))
    except (TypeError, ValueError):
        SCHEDULER_MAX_WORKERS = 2
    try:
        MAX_CONCURRENT_TURNS = max(1, int(a.get("max_concurrent_turns", 4) or 4))
    except (TypeError, ValueError):
        MAX_CONCURRENT_TURNS = 4
    EVENT_PROACTIVE_ENABLED = bool(a.get("event_proactive_enabled", False))
    PROACTIVE_WEBHOOK = str(a.get("proactive_webhook", "") or "").strip()


def _apply_goal_and_schema(cfg, a):
    """[A3] agent 段的后半：远程步数/单步闸/自续/轻量/精简 schema。"""
    global GOAL_REMOTE_STEPS, GOAL_MAX_STEP_TOKENS, TURN_TOKEN_BUDGET
    global GOAL_RETRY_TOKENS, GOAL_REROUTE_MIN_TOKENS
    global GOAL_EVIDENCE_STRICT, GOAL_SANDBOX_ROOT
    global GOAL_SELFDRIVE, GOAL_SELFDRIVE_MAX_ROUNDS
    global GOAL_LIGHT, GOAL_LIGHT_MAX_ROUNDS
    global TOOL_SCHEMA_LEAN, TOOL_SCHEMA_LEAN_EXTRA, TOOL_SCHEMA_LEAN_MAX
    global TOOL_SCHEMA_LEAN_KEEP_UNLOCKED
    # [2026-10-17 新增·v2 M5] 目标模式远程步骤（设计稿 §5.5.3）：每目标最多几步
    # 可派远端执行；0=关（关闭时目标模式与 M4 逐字节一致）。
    try:
        GOAL_REMOTE_STEPS = max(0, int(a.get("goal_remote_steps", 0) or 0))
    except (TypeError, ValueError):
        GOAL_REMOTE_STEPS = 0
    # [2026-10-11] 单步闸 / 低成本重试 / 换路预算门槛（0 = 关掉该闸，默认开）
    GOAL_MAX_STEP_TOKENS = int(a.get("goal_max_step_tokens", 125000) or 125000)
    # [2026-10-25] 单轮硬 token 预算（0=关）。非法值一律回 0（关），绝不因为脏配置
    # 变成"每轮立刻停"。
    try:
        TURN_TOKEN_BUDGET = max(0, int(a.get("turn_token_budget", 0) or 0))
    except (TypeError, ValueError):
        TURN_TOKEN_BUDGET = 0
    GOAL_RETRY_TOKENS = int(a.get("goal_retry_tokens", 10000) or 10000)
    GOAL_REROUTE_MIN_TOKENS = int(a.get("goal_reroute_min_tokens", 20000) or 20000)
    # [2026-10-13] 目标模式的两个 opt-in 开关（默认关，config.toml [agent] 可驱动）
    GOAL_EVIDENCE_STRICT = bool(a.get("goal_evidence_strict", False))
    GOAL_SANDBOX_ROOT = str(a.get("goal_sandbox_root", "") or "")
    # [2026-10-13] 自续语义开关与轮数上限（同一口径：默认关 = 老行为不变）。
    # 上限只在给得出正整数时才认；写 0 / 负数 / 乱码一律退回默认 20，
    # 免得把"防自续空转"的兜底直接关掉（没有兜底就是无限烧 token）。
    GOAL_SELFDRIVE = bool(a.get("goal_selfdrive", False))
    try:
        _sdr = int(a.get("goal_selfdrive_max_rounds", 20) or 0)
    except (TypeError, ValueError):
        _sdr = 0
    GOAL_SELFDRIVE_MAX_ROUNDS = _sdr if _sdr > 0 else 20
    try:
        _sdi = int(a.get("goal_selfdrive_idle_rounds", 2) or 0)
    except (TypeError, ValueError):
        _sdi = 0
    GOAL_SELFDRIVE_IDLE_ROUNDS = _sdi if _sdi > 0 else 2
    # [2026-10-27] 轻量目标模式：TUI 普通回合 + 回合结束自动续轮（默认关）。
    GOAL_LIGHT = bool(a.get("goal_light", False))
    try:
        _glr = int(a.get("goal_light_max_rounds", 20) or 0)
    except (TypeError, ValueError):
        _glr = 0
    GOAL_LIGHT_MAX_ROUNDS = _glr if _glr > 0 else 20
    _apply_arch(cfg)
    _apply_agents(cfg)
    # GOAL_REMOTE_STEPS 归 [agent] 段（与 GOAL_MAX_* 同口径），读取见下面 GOAL_* 段。
    TOOL_SCHEMA_LEAN = bool(a.get("tool_schema_lean", False))
    TOOL_SCHEMA_LEAN_EXTRA = str(a.get("tool_schema_lean_extra", "") or "")
    try:
        TOOL_SCHEMA_LEAN_MAX = int(a.get("tool_schema_lean_max", 0) or 0)
    except (TypeError, ValueError):
        TOOL_SCHEMA_LEAN_MAX = 0
    TOOL_SCHEMA_LEAN_KEEP_UNLOCKED = bool(
        a.get("tool_schema_lean_keep_unlocked", False))


def _apply_security_and_perms(cfg, a):
    """[A3] 预算/子 Agent/权限/哨兵：一段一拦截，失败不影响启动。"""
    global BUDGET, SUBAGENT_TOOL_LOCK, SUBAGENT_FORBIDDEN, SUBAGENT_MAX_DEPTH
    global SUBAGENT_HISTORY_TURNS, SUBAGENT_STRICT_RULES, TEAM_ROLE_TOOL_LOCK
    global SHELL_TIMEOUT, SHELL_DIALECT, COMPACT_THRESHOLD, KEEP_RECENT
    global CONTEXT_TOOL_CHARS, CONFIRM_SHELL, WAKE_LOCK
    global PERMISSION_LEVEL, PERMISSION_CONFIRM_TIMEOUT, PERMISSION_AUTO
    global APPROVAL_MEMORY
    global SAFETY_SENTINEL
    # [2026-10-16 补] 预算段：cost.budget_limits() 不带 cfg 时的兜底要读它
    try:
        BUDGET = dict(cfg.get("budget") or {})
    except Exception:                                            # noqa: BLE001
        BUDGET = {}
    # [2026-10-11] 子 Agent 能力对齐开关（默认全放开；见上方常量处的说明）
    SUBAGENT_TOOL_LOCK = bool(a.get("subagent_tool_lock", False))
    SUBAGENT_FORBIDDEN = str(a.get("subagent_forbidden", "") or "")
    try:
        SUBAGENT_MAX_DEPTH = int(a.get("subagent_max_depth", 2) or 0)
    except (TypeError, ValueError):
        SUBAGENT_MAX_DEPTH = 2
    try:
        SUBAGENT_HISTORY_TURNS = int(a.get("subagent_history_turns", 0) or 0)
    except (TypeError, ValueError):
        SUBAGENT_HISTORY_TURNS = 0
    SUBAGENT_STRICT_RULES = bool(a.get("subagent_strict_rules", False))
    TEAM_ROLE_TOOL_LOCK = bool(a.get("team_role_tool_lock", False))
    SHELL_TIMEOUT = a.get("shell_timeout", 25)
    SHELL_DIALECT = bool(a.get("shell_dialect", True))
    COMPACT_THRESHOLD = a.get("compact_threshold", 30)
    KEEP_RECENT = a.get("keep_recent", 12)
    CONTEXT_TOOL_CHARS = int(a.get("context_tool_chars", 2000) or 2000)
    # [2026-10-16 用户决定·砍掉治理] context_dedup / context_max_level 已删除：
    # 旧 config.toml 里若还留着这两个键，这里**忽略**（不再读，也不再报未注册 ——
    # 键本身已从设置界面/默认值里去掉）。压缩只剩一条策略，见 config_loader 注释。
    CONFIRM_SHELL = a.get("confirm_shell", False)
    WAKE_LOCK = a.get("wakelock", True)

    # ── 权限级别（2026-09-30 新增）──
    # 优先读 permission.level，兼容写法 agent.permission_level
    _perm = cfg.get("permission", {}) or {}
    try:
        from .safety.permission import normalize as _pnorm
        PERMISSION_LEVEL = _pnorm(_perm.get("level")
                                  or a.get("permission_level")
                                  or PERMISSION_LEVEL)
    except Exception:
        # [2026-10-16 修·口径一致] 兜底分支原来漏了旧别名 `agent.permission_level`：
        # 主路径是「permission.level → agent.permission_level → 现值」，
        # 而这里只读 permission.level → normalize 导入失败时，只写了旧别名的用户
        # 会被**悄悄降级成 auto**。两条路径必须同一优先级。
        PERMISSION_LEVEL = str(_perm.get("level")
                               or a.get("permission_level")
                               or "auto")
    try:
        PERMISSION_CONFIRM_TIMEOUT = int(_perm.get("confirm_timeout", 120) or 120)
    except (TypeError, ValueError):
        PERMISSION_CONFIRM_TIMEOUT = 120
    PERMISSION_CONFIRM_TIMEOUT = max(10, min(PERMISSION_CONFIRM_TIMEOUT, 1800))

    # ── 自动审批（2026-09-30 新增）──
    # 优先读 permission.auto 段，逐项覆盖默认值；写坏了不影响启动。
    #
    # [2026-09-30 fix] 这里必须显式声明 global。此前漏了，函数体内对
    # PERMISSION_AUTO 的赋值使它在整个 apply() 里变成局部变量，
    # dict(PERMISSION_AUTO) 于是读到一个未绑定的局部名并抛 UnboundLocalError；
    # 又被下面的 except Exception: pass 吞掉，没有任何报错。后果是
    # config.toml 里 [permission.auto] 的覆盖项（max_risk / deny_tools /
    # allow_tools / dev / audit）全部被静默丢弃，只有模块里的硬编码默认值生效，
    # 自动审批形同虚设。upgrade_scan 的静态 lint 曾报出这两行。
    try:
        _auto = _perm.get("auto", {}) or {}
        if isinstance(_auto, dict) and _auto:
            _merged = _deepcopy(PERMISSION_AUTO)
            _merged.update(_auto)
            PERMISSION_AUTO = _merged
    except Exception:
        _qnote(sys.exc_info()[1], "config:379")
        pass

    # [2026-11-10 接线] 审批记忆的最高风险跟随自动审批档位：原来
    # `getattr(config, "APPROVAL_MEMORY")` 恒为 None，用户改配置不生效。
    # 只映射 max_risk（enabled/audit/max_age_days 继续用模块默认），
    # 不复用 `permission.auto` 的其余键——两者语义不同，不做隐式绑定。
    APPROVAL_MEMORY = {
        "max_risk": str(PERMISSION_AUTO.get("max_risk") or "caution")}

    # ── 安全哨兵（2026-10-01 新增）──
    # 与上面同理，这里也必须显式 global：不给声明的话，赋值会让 SAFETY_SENTINEL
    # 在整个 apply() 内变成局部变量，读取时抛 UnboundLocalError 并被 except 吞掉，
    # config.toml 里的 [safety] 设置就静默失效了——正是 PERMISSION_AUTO 踩过的坑。
    try:
        _safety = cfg.get("safety", {}) or {}
        if isinstance(_safety, dict) and "sentinel" in _safety:
            SAFETY_SENTINEL = bool(_safety.get("sentinel"))
    except Exception:
        _qnote(sys.exc_info()[1], "config:safety")
        pass

    # 反查表和当前模型元信息跟着配置一起刷新（2026-09-29 新增）
    # 自定义模型的名字要补进「名字 -> id」表，model_meta 也要重读，
    # 否则 /models add 之后不重启还是发不出去。见 refresh_model_ids 注释。
    try:
        refresh_model_ids()
    except Exception:
        _qnote(sys.exc_info()[1], "config:387")
        pass


def _apply_hotload(cfg):
    """[A3] 热加载：enabled / cooldown / auto_unlock。"""
    global HOTLOAD_ENABLED, HOTLOAD_COOLDOWN, HOTLOAD_AUTO_UNLOCK
    # ── 热加载（2026-09-29 新增）────────────────────────────
    # 每轮对话自动吃进新插件/改过的工具模块/新配置，不用重启。
    _hl = cfg.get("hotload", {}) or {}
    HOTLOAD_ENABLED = bool(_hl.get("enabled", True))
    try:
        HOTLOAD_COOLDOWN = max(0.0, float(_hl.get("cooldown", 1.0) or 1.0))
    except Exception:
        HOTLOAD_COOLDOWN = 1.0
    HOTLOAD_AUTO_UNLOCK = bool(_hl.get("auto_unlock", True))


def _apply_unlock_baseline():
    """[A3] 预设基线兜底：解锁集为空且非全开时按当前 preset tier 补一次。"""
    # [2026-10-02 fix] 预设基线兜底。
    # 便携版的数据是同步过来的，若从没手动切过预设，unlocked_tools.json
    # 就是空的/很少，工具列表只剩核心集（实测 Windows 端只显示 35 个，
    # 而 high 档声明应解锁 81 个）。这里在「解锁集为空且非全开模式」时
    # 按当前预设的 tier 补一次基线；已有解锁的不动，避免覆盖用户选择。
    try:
        from . import config_loader as _cl
        from .tools import registry as _reg
        _tier = (((_cl.PRESETS.get(CFG.get("current_preset") or "") or {})
                  .get("tools") or {}).get("tier"))
        if _tier and not _reg._UNLOCKED and not _reg.is_unlock_all():
            _reg.set_baseline(_cl.TOOL_TIERS.get(_tier) or [])
    except Exception as _e:
        _qnote(_e, "config.py:1020")


def apply(cfg):
    # [2026-10-28 第三十八刀] 各段旋钮的 `global` 已随赋值移入对应 helper；
    # apply 只保留自己仍会赋值的名字（漏登记=静默失效的纪律见各 helper）。
    global CFG, FULL_TOOL_OUTPUT
    CFG = cfg
    # [2026-10-04] 配置变了，provider 故障转移链的缓存要作废（llm/client._chain
    # 会把构建结果缓存住）。apply() 是配置生效的唯一收口点，挂这里最不容易漏。
    try:
        from .llm.client import reload_chain
        reload_chain()
    except Exception as _e:
        _qnote(_e, "config.py:623")
    _ui = cfg.get("ui", {}) or {}
    FULL_TOOL_OUTPUT = bool(_ui.get("full_tool_output", FULL_TOOL_OUTPUT))
    # [2026-10-25 TUI 终端适配] 配色档位与默认主题：不同终端对 16 色名字的映射
    # 各不相同（同一界面"变色"），这里允许显式钉死档位；默认 auto（尽量 256）。
    global TUI_COLOR_MODE, TUI_THEME, UI_LANGUAGE
    TUI_COLOR_MODE = str(_ui.get("color_mode", "") or "").strip().lower()
    TUI_THEME = str(_ui.get("theme", "") or "").strip().lower() or "dark"
    # [2026-11-09 R136.66] 界面语言接受 `i18n.LANGS` 全部预设语种（大小写归一，
    # `zh-tw` / `ZH-TW` -> `zh-TW`）；非法值回落 zh 并留痕（不静默吞）。
    _raw = str(_ui.get("language", "") or "").strip()
    try:
        from .i18n import LANGS as _I18N_LANGS, normalize as _i18n_norm
        _lang = _i18n_norm(_raw)
    except Exception:                                    # noqa: BLE001
        _I18N_LANGS, _lang = ("zh", "en"), _raw.lower()
    if _lang in _I18N_LANGS:
        UI_LANGUAGE = _lang
    else:
        if _raw:
            _qnote(ValueError("ui.language 无效：%r，按 zh 处理" % _raw),
                   "config.py:apply_language")
        UI_LANGUAGE = "zh"
    _apply_provider(cfg)
    a = cfg.get("agent", {})
    _apply_agent_core(cfg, a)
    _apply_goal_and_schema(cfg, a)
    _apply_security_and_perms(cfg, a)
    # [2026-10-16 用户决定·砍掉治理] context_usage_ledger / context_ledger_min_tokens /
    # context_ledger_min_interval / context_ledger 四个键**已删除** —— 账本是治理层的
    # "只写不读的观测"，用户要的只是压缩。要回看成本请用 token_stats / cost_digest。

    _apply_hotload(cfg)

    _apply_feature_switches(cfg)
    _apply_memory_switches(cfg)
    _apply_model_params(cfg)

    _apply_unlock_baseline()
