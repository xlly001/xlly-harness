"""权限级别：手动审批 / 自动审批 / 全部权限。

给每一次工具调用套一层统一的「批准策略」，和 safety.classifier 的风险分级
配合使用：

  manual  手动审批  只读操作直接放行，其余一律先问用户
  auto    自动审批  安全级放行，谨慎级及以上才问用户（默认）
  full    全部权限  一律放行，不打扰用户

full 有一个例外：开发方向（改 agent 自己的代码 / 结构 / 回滚）。
这类操作改坏了，agent 连自救的能力都没了，所以再高的权限也要点头。

设计要点：
  - 判定是纯函数 decide()，不碰 IO，方便测试；
  - 级别存配置（permission.level），改完当场生效，不用重启；
  - 确认弹窗复用 ask_tools 的提问通道，不另起一套前端协议。
"""
import os
import re
import threading
import sys
from ..quiet import note as _qnote

LEVELS = ("manual", "auto", "full")
LABELS = {"manual": "手动审批", "auto": "自动审批", "full": "全部权限"}
DESCS = {
    "manual": "只读操作放行，任何有副作用的操作都先问用户",
    "auto": "安全操作自动放行，谨慎及以上（删除/改系统/涉隐私）才问",
    "full": "全部放行不再询问；仅开发方向（改自身代码）仍需确认",
}
# [2026-10-15 修·实跑发现] 出厂默认原为 "full"（全部放行）。它叠上 auto_approve
# 的 `max_risk="critical"` 之后，三档实际只剩一档：新盘第一次启动就是"什么都不问"，
# 而项目自己的文案还写着"谨慎及以上才问"。现在默认 **auto**：安全操作放行、
# 谨慎及以上要问。要更严写 manual，要全放行**显式**写 full
# （`data/config.toml` 的 `[permission] level`）。
DEFAULT_LEVEL = "auto"
DEFAULT_CONFIRM_TIMEOUT = 120

# 口语别名，用户怎么说都能听懂
_ALIASES = {
    "manual": "manual", "手动": "manual", "手动审批": "manual",
    "ask": "manual", "always": "manual", "严格": "manual",
    "auto": "auto", "自动": "auto", "自动审批": "auto",
    "smart": "auto", "balanced": "auto", "默认": "auto",
    "full": "full", "全部": "full", "全部权限": "full",
    "all": "full", "yolo": "full", "免确认": "full",
    "放开": "full", "全权": "full",
}

# ── 只读工具：无论什么级别都不需要批准 ──────────────────────
READONLY_TOOLS = {
    # 文件 / 目录
    "read_file", "list_dir", "read_docx", "read_xlsx", "pdf_read",
    "list_images", "browse_dir", "rag_search", "rag_list",
    "data_read", "data_query",
    # 设备状态
    "battery_status", "wifi_info", "storage_info", "device_info",
    "top_processes", "current_app", "which_tools", "ui_dump",
    # [2026-11-09 R136.74] 删除 bt_status/bt_paired/bt_dump/bt_tui：
    # 蓝牙工具已下线，当前注册表里没有任何 bt_* 工具，登记名失效。
    # 记忆 / 技能 / 任务 / 会话
    "recall", "recall_semantic", "episode_recall", "episode_recent",
    "list_lessons", "list_skills", "skill_list", "skill_view",
    "list_workspaces", "list_sessions", "list_teams", "list_queue",
    "list_unlocked", "task_list", "task_summary", "zone_list",
    "conversation_status", "persona_list", "plugin_list",
    "schedule_list",
    # 配置 / 诊断
    "get_config", "list_presets", "get_permission",
    # [2026-11-09 R136.74] 删除 permission_status：已由 get_permission 取代；
    # 删除 list_models / list_model_providers：模型清单改走配置读取，工具已不存在。
    "self_check", "self_diagnose", "self_list_backups", "office_deps",
    "diagnose_system", "suggest_fix",
    "tool_context_stats", "tool_context_top", "tool_schema",
    "tool_context_categories",
    # 上下文
    "context_list", "context_status",
    # 网络（只读）
    # [2026-10-13 修·审计发现] `download_file` **不是只读**：它按 path 参数往任意
    # 路径写文件（tools/web_advanced.py 的 open(p,"wb")）。原来它在只读名单里 +
    # classifier 判 safe，于是 manual 档下"只读且 safe"直接放行 ——
    # `download_file(url, path="~/.ssh/authorized_keys")` 可以静默落盘。
    # 现在移出只读名单，并由 classifier 按写盘 + 敏感路径判风险。
    "web_search", "web_read", "web_fetch", "rss_read",
    # 杂项
    # [2026-11-09 R136.74] 删除 token_quota：额度查询已由 balance_check 覆盖。
    "classify_intent", "classify_text", "balance_check",
    "job_status", "job_tail",
    # ── [2026-11-09 R136.57] 全量工具风险普查：逐个人工读码 + 静态调用图取证 ──
    # 判据：只读、不触网、不写盘、不启动子进程、不改变系统状态，五条全满足才进。
    # 每一条的取证过程见 2026-11-09/tool-risk-census/outputs/REPORT.md。
    # 代码 / 目录 / 仓库只读
    "code_stats", "code_symbols", "dir_tree", "du_scan", "read_lines",
    "read_symbol", "repo_map", "preview_diff", "text_probe", "win_which",
    # [2026-11-09 R136.59] 漏登记补齐：search_files 只以 "r" 打开文件做内容匹配，
    # 不写盘 / 不触网 / 不启子进程。它虽然命中 `_READONLY_PREFIX` 的 "search_"，
    # 但登记闸门（classifier.is_registered）只认**显式名单**，不认前缀 ——
    # 于是实跑评测里它被当成 critical 等人工确认，无头环境等 120s 后判红。
    "search_files",
    # 本地状态 / 日志 / 队列只读
    "resume_status", "progress_status", "zone_load", "self_backup_usage",
    "self_doubt_status", "get_auto_approve", "list_config_items",
    "task_queue_list", "task_status", "hot_reload_status",
    # 安全自查 / 主机信息（全部只读）
    "sec_perm_audit", "sec_timeline", "os_info", "vision_info",
}

# ── [2026-11-15 L1] 未登记工具补表：只读那一批 ──────────────────────
# 只加名字，不改 decide() 的任何分支；「未登记 = critical」的默认保持原样。
# 每条工具的判据（调用了什么 / 会不会写盘 / 会不会联网）见
# safety/tool_risk_data.py 的 B1 段。这里用 try 兜住：万一数据模块坏了，
# 这些工具退回「未登记 = critical」，是更严的一侧，不会放宽。
try:
    from .tool_risk_data import SAFE_TOOLS as _L1_SAFE_TOOLS
    READONLY_TOOLS |= set(_L1_SAFE_TOOLS)
except Exception:                                        # noqa: BLE001
    pass

# 名字带这些前缀的一律当只读，兜底用，防新工具漏登记
_READONLY_PREFIX = ("read_", "list_", "get_", "search_",
                    "show_", "status_", "query_")

# ── 开发方向：任何级别都要确认 ──────────────────────────────
DEV_TOOLS = {
    "self_write_file",     # 改自身源码
    "self_edit_file",      # 改自身源码
    "self_upgrade_mode",   # 扫描 + 自动改自身
    "upgrade_fix",         # 自动改自身
    "self_rollback",       # 回滚自身代码
    "self_git_pull",       # 拉取覆盖自身代码
    "plugin_create",       # 往自身装插件代码
    "plugin_delete",
}

# 安全策略类工具：改权限档位 / 改自动审批配置 / 写任意配置（可间接改上面两者）。
# [2026-10-05 新增] 它们与"改自身代码"同属**改自己**，默认任何档位都要确认。
# 由来（实测）：manual 档（承诺"只读放行、其余都要问"）下，一次 HTTP 调用
# set_permission(full) 就被放行并生效，随后危险命令直接执行 —— 等于把档位系统架空。
POLICY_TOOLS = {"set_permission", "set_auto_approve", "set_config"}
DEV_TOOLS |= POLICY_TOOLS

# shell 里直接改写自身源码的痕迹。
#
# [2026-10-10 修] 原正则只认旧包名 `xlly_agent`，而包在 2026-10-02 就改名为
# `xlly_harness` 了 —— 于是这条"任何档位都要确认"的铁律对**现役代码名**完全失效。
# 实测（full 档）：`echo x >> xlly_harness/config.py`、`rm -rf xlly_harness`、
# `python -c "open('xlly_harness/tools/shell.py','w')"` 全部返回 allow。
# 修法：① 包名收敛成一个命名组 `xlly[_-](agent|harness)`，两代名字都覆盖；
#      ② 写入/删除/移动/原地编辑四类动作都按这个组判定，不再逐个硬编码旧名。
_PKG = r"xlly[_-](?:agent|harness)"
_DEV_CMD_RE = re.compile(
    r"(sed\s+-i[^\n]*" + _PKG + r"|"
    r"(>|>>)\s*\S*" + _PKG + r"|"
    r"\b(rm|rd|rmdir)\s+[^\n|;]*" + _PKG + r"|"
    r"\b(mv|move|rename)\s+[^\n|;]*" + _PKG + r"|"
    r"\bpatch\s+[^\n|;]*" + _PKG + r"|"
    # python -c "open('xlly_harness/...','w')" 这类**用解释器改源码**的写法：
    # 动作（open/write/replace/remove）+ 路径里出现包名，两个条件同时成立才算，
    # 单看包名会把 `python -c "import xlly_harness; print(...)"` 这种只读用法误伤。
    r"(open|write|writelines|replace|unlink|remove|rmtree|shutil\.move)"
    r"[^\n]{0,80}?" + _PKG + r")",
    re.I,
)


def normalize(level):
    """把各种写法归一成三档之一；**认不出返回空串**（由调用方决定怎么办）。"""
    s = str(level or "").strip().lower()
    return _ALIASES.get(s, "")


def _level_or_default(level, fallback=None):
    """归一档位；认不出的写法**不静默升档**。

    [2026-10-13 修·审计发现] 原来 `normalize()` 认不出就返回 `DEFAULT_LEVEL`，
    而 `DEFAULT_LEVEL = "full"` —— config.toml 里档位写错一个字母（例如
    `"Manual"` 拼成 `"manul"`）会被静默解释成**全部权限**，安全判定从最严掉到最松。
    现在：能归一就归一；给不出值且没有 fallback 时退回 **manual（最严）**，
    并把这次降级记一条日志（默认静默，XLLY_DEBUG 可见）。
    """
    s = normalize(level)
    if s:
        return s
    raw = str(level or "").strip()
    if not raw and fallback:
        return fallback
    try:
        _qnote(RuntimeError("权限档位无法识别：%r —— 按最严档 manual 处理"
                            "（可选 %s）" % (raw, "/".join(LEVELS))),
               "safety/permission:level-unknown")
    except Exception:
        pass
    return "manual"


def get_level():
    """读当前级别（配置为准）。认不出的值按**最严**处理，不静默升档。"""
    try:
        from .. import config
        return _level_or_default(getattr(config, "PERMISSION_LEVEL", None),
                                 fallback=DEFAULT_LEVEL)
    except Exception:
        return DEFAULT_LEVEL


def get_confirm_timeout():
    try:
        from .. import config
        v = int(getattr(config, "PERMISSION_CONFIRM_TIMEOUT",
                        DEFAULT_CONFIRM_TIMEOUT) or DEFAULT_CONFIRM_TIMEOUT)
        return max(10, min(v, 1800))
    except Exception:
        return DEFAULT_CONFIRM_TIMEOUT


def set_level(level):
    """改级别并落盘。返回 (old, new, err)。"""
    from .. import config, config_loader
    # [2026-10-13] normalize() 现在对认不出的写法返回空串（交给调用方决定）——
    # 这里必须显式拒绝，否则会把空串写进 config.toml，之后 get_level() 读到空值。
    new = normalize(level)
    if not new:
        return get_level(), get_level(), ("无法识别的档位：%r（可选 %s）"
                                          % (str(level or ""), "/".join(LEVELS)))
    old = get_level()
    err = None
    try:
        ok, _old_cfg, e = config_loader.set_value("permission", "level", new)
        if e:
            err = e
        elif not ok:
            err = "配置落盘失败"
    except Exception as e:                                  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
    # 不管落盘成没成，内存里先生效，用户体感是「立刻变了」
    try:
        config.PERMISSION_LEVEL = new
    except Exception:
        _qnote(sys.exc_info()[1], "safety/permission:143")
        pass
    return old, new, err


def label(level):
    # [2026-10-13] normalize() 认不出时返回空串；label 不该因此丢名字，
    # 也不是安全决策点（纯展示），所以这里退回原始入参。
    return LABELS.get(normalize(level), level)


def is_readonly(tool_name):
    t = str(tool_name or "")
    if t in READONLY_TOOLS:
        return True
    return any(t.startswith(p) for p in _READONLY_PREFIX)


def _code_roots():
    """agent 自己代码树的两个根：包目录 `<repo>/xlly_harness` 与其上一级仓库根。"""
    out = []
    try:
        here = os.path.dirname(os.path.abspath(__file__))        # .../xlly_harness/safety
        pkg = os.path.dirname(here)                              # .../xlly_harness
        out.append(pkg)
        out.append(os.path.dirname(pkg))                         # 仓库根
    except Exception:                                            # noqa: BLE001
        pass
    return out


#: 会**写盘**的工具（改自身代码 = 这些工具 + 目标落在代码树里）
_WRITEISH_TOOLS = {
    "write_file", "edit_file", "append_file", "create_file", "delete_file",
    "move_file", "copy_file", "apply_patch", "patch_file", "file_write",
    "file_edit", "file_delete", "file_move", "save_file", "replace_in_file",
}
#: 参数里可能装目标路径的键
_PATH_KEYS = ("path", "file", "filename", "filepath", "target", "dst", "dest",
              "src", "source", "new_path", "old_path", "to", "from")


def _targets_code(path):
    """这个路径是不是落在 agent 自己的代码树里（包目录内，或仓库根下的 .py）。

    [2026-10-16 修·实测] 第一版用 `os.path.commonpath` 比较，结果被 Windows 的
    **正反斜杠混用**坑了（`E:/a/b` 与 `E:\\a\\b` 比不相等），异常又被自己的兜底吞掉
    → 判定静默失效。现在统一 `normcase(normpath())` 后按前缀比较，分隔符无关。

    [0.44.2 修·矩阵实测] 便携布局里数据根（`data/`、`plugins/`）可能就落在仓库根
    下面，只按前缀判会把 `plugins/myplug.py` 误判成「改自身代码」→ 写插件被要求
    确认。数据根下的东西是**用户数据/插件**，不是 agent 自己的代码树，先排除。
    """
    try:
        p = os.path.normcase(os.path.normpath(os.path.abspath(str(path))))
    except Exception:                                            # noqa: BLE001
        return False
    try:
        from .. import config as _cfg
        _data = os.path.normcase(os.path.normpath(os.path.abspath(_cfg.ROOT_DIR)))
    except ImportError:
        _data = ""
    _roots = _code_roots()
    # 只有"数据根确实在代码树里面"时才排除；否则（数据根独立于仓库）不生效，
    # 避免把整棵树都排除掉。
    if _data and any(_data == os.path.normcase(os.path.normpath(os.path.abspath(r)))
                     or _data.startswith(os.path.normcase(os.path.normpath(os.path.abspath(r))) + os.sep)
                     for r in _roots) and (p == _data or p.startswith(_data + os.sep)):
        return False
    for root in _roots:
        try:
            r = os.path.normcase(os.path.normpath(os.path.abspath(root)))
        except Exception:                                        # noqa: BLE001
            continue
        if not r:
            continue
        if p == r or p.startswith(r + os.sep):
            # 仓库根：只算 .py（data/、logs/ 等用户数据不算"改自己"）
            if r.endswith("xlly_harness") or p.lower().endswith(".py"):
                return True
    return False


#: shell 里**真的在写**的迹象。光"提到代码树"不算 —— `ls xlly_harness`、`grep ... xlly_harness`
#: 是只读的（[2026-10-16 修] 第一版把 `ls xlly_harness` 误判成开发方向，upgrade 用例直接抓住）。
#: [2026-10-16 再修·真跑抓到] 第二版把 `>>?` 也算写 —— 于是**任何带重定向的只读命令**
#: （`find ... 2>&1`、`dir ... >nul`）只要提到代码树就被判成"改自身代码"：
#: 实测把正常 agent 回合卡死（一路"待批准/被拒"，用户原话"非常耽误工作"）。
#: 现在**去掉裸重定向**：只有真正的写动作才算（删/移/改/装/写文件）。
_WRITE_CMD_RE = re.compile(
    r"(\brm\b|\bmv\b|\bcp\b|\btee\b|\btruncate\b|\bdd\b|\bsed\b[^|;]*-i"
    r"|open\([^)]*['\"][wa]|\.write\(|\bgit\s+(commit|checkout|reset|apply|clean)\b"
    r"|\bnpm\b|\byarn\b|\bpip\b[^|;]*install)", re.I)


def is_dev_action(tool_name, args=None):
    """是不是在动 agent 自己。

    [2026-10-16 修·用户实测暴露的安全漏洞] 原来只认两件事：工具在 `DEV_TOOLS`
    名单里、或者 `run_shell` 的命令命中 `_DEV_CMD_RE`。于是**用 write_file 直接改
    `xlly_harness/**/*.py` 完全认不出来** —— 而 `decide()` 的文档写着"开发方向最优先，
    **任何级别都不放行**"，实测在 auto/full 档下被自动审批直接放行（矩阵实测）。
    现在补上"写盘类工具 + 目标落在自己代码树里"这条判据：包目录内一律算，
    仓库根下只算 `.py`（`data/`、日志等用户数据不算"改自己"）。
    """
    t = str(tool_name or "")
    if t in DEV_TOOLS:
        return True
    if t in ("run_shell", "run_shell_bg"):
        cmd = str((args or {}).get("command", ""))
        if cmd and _DEV_CMD_RE.search(cmd):
            return True
        # 命令**在写**（而不是只读地提到）而且点名了自己的代码树，才算改自身
        # [2026-10-16 修] 第一版只要命令里出现代码树路径就算，把 `ls xlly_harness`
        # 也判成开发方向（upgrade_v0281_test 当场抓住这个误报）。现在两边都要满足。
        if cmd and _WRITE_CMD_RE.search(cmd):
            for root in _code_roots():
                try:
                    if os.path.abspath(root) in cmd:
                        return True
                    if "xlly_harness" in cmd and os.path.basename(root) == "xlly_harness":
                        return True
                except Exception:                                # noqa: BLE001
                    continue
        return False
    if t in _WRITEISH_TOOLS:
        for k in _PATH_KEYS:
            v = (args or {}).get(k)
            if isinstance(v, str) and v.strip() and _targets_code(v):
                return True
        # 有些工具用一个 paths/files 列表
        for k in ("paths", "files", "items"):
            v = (args or {}).get(k)
            if isinstance(v, (list, tuple)):
                for item in v:
                    p = item.get("path") if isinstance(item, dict) else item
                    if isinstance(p, str) and p.strip() and _targets_code(p):
                        return True
    return False


#: `decide()` 的四类「非正常放行」边界：即使 full 档也仍要确认 / 受限。
#: 每项 = (代号, i18n key)；代号必须与 `decide()` 的实际分支一一对应。
#: 顺序 = 判定顺序：沙盒（_pre_gates）→ 未登记（0.4）→ 开发方向（1）→
#: 自动审批 ask（0.5，在 _auto_decision 里）。
_BOUNDARY_NOTES = (
    ("sandbox", "perm.boundary.sandbox"),
    ("unregistered", "perm.boundary.unregistered"),
    ("dev", "perm.boundary.dev"),
    ("ask", "perm.boundary.ask"),
)


def level_boundary_notes():
    """返回权限档位的边界说明：[(代号, i18n key), ...]。

    纯函数：不读配置、不碰 IO、不改 `decide()` 的任何行为，只供界面解释
    「为什么选了全部权限还是被问了」用。

    这里只放 i18n key、不放中文文案：文案统一在 `i18n_data` 维护，
    否则界面切到别的语种时这段说明会掉回中文。

    代号与 `decide()` 分支的双向对账由
    `tests/permission_boundary_notes_test.py` 守着（少一项 / 多一个分支都红）。
    """
    return list(_BOUNDARY_NOTES)


def decide(tool_name, args=None):
    """核心裁决。返回 dict：
    {action: allow|confirm, level, risk, dev, reason}
    纯函数，不弹窗、不写盘，方便单测。
    """
    args = args or {}
    early = _pre_gates(tool_name, args)
    if early is not None:
        return early

    lvl, risk, reason, confirmed_danger = _classify_risk(tool_name, args)

    # 0.4 [2026-11-09 修·实跑审计 H9] 未登记工具**不可绕过**的确认闸。
    #     审计实测：未登记风险等级的工具默认 risk=safe，auto 直接放行。
    #     现在只认两份显式登记（TOOL_RISK / READONLY_TOOLS）；没登记的
    #     一律按最高风险人工确认。这一道放在自动审批之前，所以
    #     max_risk=critical / dev=true / allow_tools 都绕不过它 ——
    #     那几样是"少被正常操作打扰"的旋钮，不是"放过没认识过的工具"的通道。
    try:
        from .classifier import is_registered as _is_registered
        if not _is_registered(tool_name):
            return {"action": "confirm", "level": lvl, "risk": "critical",
                    "dev": False,
                    "reason": reason or "工具未登记风险等级，按最高风险处理"}
    except Exception:                                       # noqa: BLE001
        pass                                                # 判定失败按常规链路走（已 fail-closed 到 dangerous）

    # 0.5 自动审批：规则命中就直接放行，不弹窗（2026-09-30 新增）
    #    挂在最前面，是因为三个弹窗入口（parallel_tools / registry /
    #    loop 的危险命令闸门）最终都汇到这里，插一处即可全覆盖。
    dev = is_dev_action(tool_name, args)
    auto = _auto_decision(tool_name, args, risk, dev, lvl, confirmed_danger)
    if auto is not None:
        return auto

    # 1. 开发方向最优先，任何级别都不放行
    if dev:
        return {
            "action": "confirm",
            "level": lvl,
            "risk": risk,
            "dev": True,
            "reason": reason or "开发方向：要改自己的代码/结构，必须用户点头",
        }

    # 2. 全部权限：一律放行
    if lvl == "full":
        return {"action": "allow", "level": lvl, "risk": risk,
                "dev": False, "reason": "全部权限，自动放行"}

    # 3. 手动审批：只读放行，其余都问
    if lvl == "manual":
        if risk == "safe" and is_readonly(tool_name):
            return {"action": "allow", "level": lvl, "risk": risk,
                    "dev": False, "reason": "只读操作"}
        return {"action": "confirm", "level": lvl, "risk": risk, "dev": False,
                "reason": reason or "手动审批模式：有副作用的操作都要确认"}

    # 4. 自动审批：安全放行，谨慎及以上问
    if risk == "safe":
        return {"action": "allow", "level": lvl, "risk": risk,
                "dev": False, "reason": reason or "安全操作"}
    return {"action": "confirm", "level": lvl, "risk": risk, "dev": False,
            "reason": reason or f"风险等级 {risk}，需要确认"}


def _pre_gates(tool_name, args):
    """裁决最前的闸：目标模式沙盒拦截（含 fail-closed）。

    [本轮修·安全缺陷] 这里原本还有一道 "goal 自续 → 所有工具无条件 allow"，
    现已删除（含其判定函数 `_goal_autopilot`）。原因见下面原注释保留块：
    自续只是"没人盯着也继续跑"，不是"免审批"。那道闸把改自身代码、
    改权限策略、dangerous/critical 命令统统放行，而且排在沙盒闸门之前，
    连 `GOAL_SANDBOX_ROOT` 都被跳过——最需要护栏的无人值守场景反而零护栏。

    现在 goal 自续**不再有专门通道**，一律走正常裁决：
      · 开发方向（DEV_TOOLS，含 set_permission 等策略类）→ 任何档位 confirm；
      · dangerous/critical → 非 full 档 confirm；
      · safe/caution → 由自动审批规则按 max_risk 决定（出厂默认 caution）。
    无人值守时 confirm 拿不到批准就停下 —— fail-closed，与沙盒那道闸同口径。

    【已废弃·保留原文以备追溯】
    # 0.0 [2026-10-22 用户明确要求] goal 模式 = build + 自动续跑 + **全程不打断**。
    # 原话：「goal 模式其实就是 build 模式，只不过在第一轮结束后自动向着目标
    # 进发，所有都不需要用户确认」。
    # 原来自续期间 decide() 仍会返回 confirm，无人值守拿不到批准就直接停下
    # （上面 0.1 的注释也承认这点）。这里在裁决最前放行，不再问。
    # 唯一保留的兜底是 emergency_stop（熔断总开关），它在下游单独判。
    """
    # 0.1 目标模式工作区沙盒（[2026-10-13 融合]）：配了 GOAL_SANDBOX_ROOT 才生效。
    #     所有工具调用最终都汇到 decide()，沙盒挂这一层 = 覆盖全部入口（CLI /
    #     服务端 / 子 agent / 并行工具），不必在四处各接一次。
    #     拦住时返回 **confirm** 而不是 allow：无人值守的 /goal 拿不到批准就会停
    #     下（fail-closed），而人在场时仍能显式放行一次 —— 既不静默放行，也不把
    #     用户手动补救的路堵死。
    try:
        from ..goal_mode import sandbox as _goal_sb
        _sb_ok, _sb_why = _goal_sb.check_tool(tool_name, args)
        if not _sb_ok:
            return {"action": "confirm", "level": get_level(), "risk": "dangerous",
                    "dev": False, "sandbox": True,
                    "reason": _sb_why or "目标模式沙盒拦截：越出工作区边界"}
    except Exception as _e_sb:                              # noqa: BLE001
        # [2026-10-13 修·审计发现] 原来这里 `pass`（静默 fail-open）：沙盒**配了**
        # 但校验过程本身出错时，等于"这道闸不存在"，工具调用照常放行。
        # 现在：只有"确实没配沙盒"才静默放过；配了却校验失败 -> 按最严处理（confirm）。
        try:
            from .. import config as _cfg
            _has_sb = bool(str(getattr(_cfg, "GOAL_SANDBOX_ROOT", "") or "").strip())
        except Exception:                                   # noqa: BLE001
            _has_sb = False
        if _has_sb:
            return {"action": "confirm", "level": get_level(), "risk": "dangerous",
                    "dev": False, "sandbox": True,
                    "reason": "工作区沙盒校验失败（按最严处理）：%s" % _e_sb}
    return None


def _classify_risk(tool_name, args):
    """风险分级 + 语义复核；任一步出错都按最严处理（dangerous），并如实记账。"""
    lvl = get_level()
    _registered = True
    try:
        from .classifier import classify, TOOL_RISK as _TOOL_RISK, _explicit_readonly
        risk, reason = classify(tool_name, args)
        _registered = (tool_name in _TOOL_RISK) or _explicit_readonly(tool_name)
    except Exception as _e_cls:                             # noqa: BLE001
        # [2026-10-13 修·审计发现] 原来这里 `risk = "safe"` —— 分级器一旦抽风，
        # 后果是"按最安全等级放行"（full 档直接 allow、auto 档也 allow）。
        # 安全判定出错时必须选**最严**值：按 dangerous 处理并如实说明。
        _qnote(_e_cls, "safety/permission:classify-failed")
        risk, reason = "dangerous", "风险分级失败（按最严处理）：%s" % _e_cls

    # 0. 语义复核（2026-10-01 新增）：规则说危险时，请模型结合上下文再看一眼。
    #    专治误报——`rm -rf /tmp/build` 和 `rm -rf /` 在纯规则眼里一模一样，
    #    但只有后者该拦。复核只在可疑时真的发生（内部有缓存与超时控制），
    #    失败一律退回规则结论：既不因为模型抽风而放行，也不因为模型不可用而阻塞。
    confirmed_danger = False
    # [2026-11-09 修·实跑审计 H9] 未登记工具已经按 critical 定级、必然要人工确认，
    # 再让语义复核跑一遍只会平白多一次模型调用（离线环境实测会触发十几秒重试），
    # 而复核结果最多把 critical 降到 dangerous，仍然是 confirm。这里直接跳过。
    if not _registered and risk == "critical":
        return lvl, risk, reason, confirmed_danger
    try:
        from . import sentinel as _sent
        _rev = _sent.evaluate(tool_name, args, risk=risk, reason=reason)
        _nr = _rev.get("risk") or risk
        if _nr != risk:
            risk = _nr
        if _rev.get("reason"):
            reason = _rev["reason"]
        # 底线：模型高置信确认危险时，不许自动审批把它放过去。
        # 放宽 max_risk 是为了少被正常操作打扰，不是为了放过真危险。
        confirmed_danger = (_rev.get("verdict") == "dangerous"
                            and float(_rev.get("confidence") or 0.0) >= 0.9)
    except Exception:                                       # noqa: BLE001
        confirmed_danger = False
    return lvl, risk, reason, confirmed_danger


def _auto_decision(tool_name, args, risk, dev, lvl, confirmed_danger):
    """0.5 自动审批：allow 直接放行、ask 要求询问；pass/不适用返回 None。"""
    if confirmed_danger:
        return None
    try:
        from .auto_approve import evaluate as _auto_evaluate
        _auto = _auto_evaluate(tool_name, args, risk=risk, dev=dev)
        _act = _auto.get("action")
        if _act == "allow":
            # [2026-10-05 修] manual 是用户**最严**的选择（"其余都要问"）：自动审批可以
            # 要求询问，但不能替用户放行 —— 否则 manual 与 full 毫无区别（实测：manual 档下
            # set_permission(full) 被自动放行，一次调用就提权）。
            if lvl != "manual":
                return {"action": "allow", "level": lvl, "risk": risk,
                        "dev": dev, "auto": True,
                        "reason": f"自动审批放行：{_auto.get('reason', '')}"
                                  f"（规则 {_auto.get('rule', '')}）"}
        if _act == "ask":
            # 自动审批明确要求询问：即使 full 档也要弹
            return {"action": "confirm", "level": lvl, "risk": risk,
                    "dev": dev, "auto": True,
                    "reason": f"自动审批要求确认：{_auto.get('reason', '')}"
                              f"（规则 {_auto.get('rule', '')}）"}
        # pass：不表态，继续走下面的原逻辑
    except Exception as _e:                                   # noqa: BLE001
        _qnote(_e, "safety/permission.py:251")
    return None


def _brief_args(args, limit=120):
    """参数摘要，别把整个文件内容糊到弹窗里。"""
    if not args:
        return "（无）"
    parts = []
    for k, v in list(args.items())[:4]:
        s = str(v).replace("\n", " ")
        if len(s) > limit:
            s = s[:limit] + "…"
        parts.append(f"{k}={s}")
    return "，".join(parts)


def _answer_kind(raw, opts):
    """把审批回复归成 ``"approve"`` / ``"deny"`` / ``""``（空回复）。

    [2026-11-16 修·手机线实测] **「选项集合」不等于「批准集合」。**
    旧写法是 `_approve = set(opts) | {...}`：它把 opts 里的每个选项都当成批准词，
    而 opts 固定是 ``["批准", "拒绝"]``（目标模式下是
    `human_judgment.option_labels()` 的本地化两项），于是用户回「拒绝」也命中
    批准集合 —— **点拒绝反而执行了工具**。手机线实测复现，本仓 HEAD 同样存在。

    口径（与手机线一致，`option_labels()` 保证 approve 恒在 index 0）：
      · 只有 ``opts[0]`` 算批准；
      · ``opts[1:]`` 一律算拒绝，且**先于任何宽松匹配判定** —— 将来加
        「暂停」「本次跳过」等选项也不会被前缀/词表误放行；
      · 肯定词表保留（批准 / 同意 / 允许 / 1 / yes …），但它只加批准，
        永远不可能覆盖已声明的拒绝选项。
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    labels = [str(o).strip() for o in (opts or []) if str(o).strip()]
    deny_labels = {o.lower() for o in labels[1:]}
    if s.lower() in deny_labels:
        return "deny"
    approve_words = {"批准", "1", "y", "Y", "yes", "是", "同意", "允许"}
    if ((labels and s == labels[0]) or s in approve_words
            or s.startswith("批准") or s.lower().startswith("approve")):
        return "approve"
    return "deny"


def request_approval(tool_name, args, decision, timeout=None, goal_auto=False):
    """弹给用户确认。返回 (approved: bool, msg: str)。

    [2026-10-11 改·说清楚影响] 提问不许再是一行被截断的参数摘要 ——
    必须写清「会做什么 / 会改哪些位置 / 影响面 / 能否回滚 / 批准与拒绝各会怎样」。
    实现见 `safety/impact.py`（纯代码翻译，不调模型）；生成失败就退回原来的短问句，
    绝不因为"说明生成不出来"而把审批卡住。

    [2026-11-08 改·goal 策略] goal_auto=True 时：
      · 不属于人工判据的操作 → 自动继续（这是"默认一路往前跑"）；
      · 命中 `safety/human_judgment.judge` → 问用户；
        问不到（超时 / 无通道 / 作废 / 拒绝）→ 登记暂停标记，
        **不再把"拒绝该条"写进工具结果然后继续跑**。
    """
    if timeout is None:
        timeout = get_confirm_timeout()
    try:
        from ..tools.ask_tools import ask_raw
    except Exception as e:                                  # noqa: BLE001
        return False, f"没有确认通道（{type(e).__name__}）"

    _hj = None
    _rec = None
    if goal_auto:
        try:
            from . import human_judgment as _hj_mod
            _hj = _hj_mod
            _rec = _hj.judge(tool_name, args, decision)
            _lvl = str((decision or {}).get("level") or get_level())
            if _rec is None and _lvl != "manual":
                _qnote(RuntimeError(
                    "目标模式自动继续：%s（%s）"
                    % (tool_name, (decision or {}).get("reason", ""))),
                    "safety/permission:goal-auto")
                return True, "目标模式：无需人工判断，自动继续"
            if _rec is None:
                # manual 档位：问不到人也要暂停，不能静默跳过
                _rec = _hj.manual_record(tool_name, decision)
        except Exception as e:                              # noqa: BLE001
            _qnote(e, "safety/permission:human_judgment")
            # 判据本身算不出来时必须 fail-closed：当成需要人拍板
            try:
                from . import human_judgment as _hj_mod
                _hj = _hj_mod
                _rec = _hj.manual_record(tool_name, decision)
            except Exception:                               # noqa: BLE001
                _hj, _rec = None, None

    q = ""
    try:
        from . import impact as _imp
        q = _imp.question(tool_name, args, decision)
    except Exception:                                       # noqa: BLE001
        q = ""
    if not q:
        q = (f"[权限·{label(decision.get('level'))}] 允许执行 {tool_name} 吗？"
             f"原因：{decision.get('reason', '')}，参数：{_brief_args(args)}")

    opts = ["批准", "拒绝"]
    if _hj is not None and _rec is not None:
        try:
            q = _hj.question(tool_name, args, decision, _rec) + "\n\n" + q
            opts = _hj.option_labels()
        except Exception:                                   # noqa: BLE001
            pass

    def _deny(msg):
        """区分普通拒绝与"目标暂停"：后者必须让整轮停下来。"""
        if _hj is not None and _rec is not None:
            try:
                _hj.mark_pending(_rec)
                return False, _hj.pause_notice(_rec)
            except Exception:                               # noqa: BLE001
                pass
        return False, msg

    # [2026-10-14 修·审计发现] 审批也是"会停住等"的路径：进这里先记一条，
    # 之后卡住时日志能直接指出「在等谁批准哪个工具」。
    _qnote(RuntimeError("权限确认：等待批准 %s（level=%s，上限 %ss）"
                        % (tool_name, decision.get("level"), timeout)),
           "safety/permission:request_approval")
    # [S2 2026-11-15] 审批等待投大屏：让「卡在等谁」在监控里直接可见。
    # `turn_events` 在包顶层（无层号），safety 引用它不产生反向依赖；
    # 大屏未绑定总线时是空操作，发布异常只记账不抛。
    try:
        from .. import turn_events as _te
        _te.approval_wait(tool_name, q, (decision or {}).get("level"))
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "safety/permission:turn_events")
    try:
        state, raw = ask_raw(q, opts, True, timeout)
    except Exception as e:                                  # noqa: BLE001
        return _deny(f"确认通道异常（{type(e).__name__}）")

    if state == "no_channel":
        return _deny("无交互通道，按最保守处理：拒绝")
    if state == "cancelled":
        # [2026-10-16 新增] 用户中途中断：如实说"中断"，不要说成"用户拒绝/空回复"
        return _deny("用户中断了本轮（提问已作废），按拒绝处理")
    if state == "unanswered":
        # [2026-11-07 新增] 通道关闭/提问作废：没人回答过，不能说成用户拒绝
        return _deny("提问在等待期间作废（通道关闭），按拒绝处理")
    if state == "timeout":
        return _deny(f"等待 {int(timeout)}s 无响应，视为拒绝")
    if state == "empty":
        return _deny("用户未给出选择，视为拒绝")
    if _answer_kind(raw, opts) == "approve":
        return True, "用户批准"
    return _deny(f"用户拒绝（原话：{str(raw or '').strip() or '空'}）")


def status():
    """给人看的一句话状态。"""
    lvl = get_level()
    return {
        "level": lvl,
        "label": LABELS.get(lvl, lvl),
        "desc": DESCS.get(lvl, ""),
    }


# ── 已批准标记（线程局部）──────────────────────────────────
# 场景：主循环的 parallel_tools 为了不在并行时同时弹好几个窗，会先把
# 整批需要批准的调用集中问一遍。问完再逐个调 registry.execute，而后者
# 也有一道闸门做兜底。没有这个标记，同一个调用会被问两遍。
#
# 用线程局部而不是全局集合：execute 跑在各自的工作线程里，线程池的
# 线程会被复用，所以标记必须在每次调用后立刻清掉。
_TLS = threading.local()


def mark_approved():
    """标记当前线程这一次调用已获批准。"""
    _TLS.approved = True


def is_approved():
    return bool(getattr(_TLS, "approved", False))


def clear_approved():
    _TLS.approved = False
