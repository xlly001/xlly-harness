"""模式注册表（Mode Registry）。

[2026-10-02 新增] 每个模式登记：前缀、优先级、prompt 扩展器、工具拦截器、
生命周期钩子（on_enter / on_step / on_exit）。

三种内置模式：
  plan  计划模式  —— 拦截写操作，先读先规划，产出计划等 /approve
  team  专家团    —— 动态组队，交叉验证（复用 agents/team_engine.py）
  goal  目标模式  —— 无限步循环直到达成或熔断（复用 goal_mode）

叠加顺序按 priority 升序：plan(10) -> team(20) -> goal(30)。
「防干扰」：后一个模式的 prompt 扩展追加在前一个之后；
工具拦截取「最严」——任一模式禁止即禁止。
"""
from __future__ import annotations

import re

# 写操作工具：plan 模式要拦的对象
WRITE_TOOLS = {
    "write_file", "append_file", "edit_file", "self_write_file",
    "self_edit_file", "create_docx", "create_xlsx", "create_pptx",
    "create_csv", "create_markdown", "set_wallpaper",
}
# 只读放行
READ_TOOLS = {
    "read_file", "list_dir", "find_tools", "web_search", "web_read",
    "image_ocr", "pdf_read", "data_table", "styled_output", "render",
    "recall", "episode_recall",
}

# ── [2026-10-09 重写·P0] 计划模式：**只读白名单（deny-by-default）** ──────
# 为什么翻掉原来的"黑名单 + run_shell 放行"：
#   安全评审实测——`WRITE_TOOLS` 只列了 12 个改文件工具，而 `run_shell` 被当成
#   "只读"放行，命令内容零限制；默认权限档又是 full、CONFIRM_SHELL=False，于是
#   plan 模式下 `run_shell "echo x > f"`、`python -c "open('f','w')"`、
#   甚至直接改写闸门自己的状态文件 current_mode_state.json 全部畅通
#   —— 而 prompt 里写着"写操作已拦截"。手抄黑名单漏一个就等于没拦。
# 现在改成白名单：**不在名单里的一律拒绝**，名单里只有确实只读的工具，
# 外加"只读 shell"（见 plan_shell_allowed：命令必须匹配只读模式且不含任何
# 重定向/管道/命令连接符）。
PLAN_ALLOW_TOOLS = {
    # 读取文件/目录/搜索
    "read_file", "list_dir", "find_files", "glob", "grep", "search_files",
    "tree", "file_info", "read_image", "image_ocr", "pdf_read", "url_read",
    # 网络只读
    "web_search", "web_read", "web_fetch", "http_get",
    # 记忆/经验只读
    "recall", "episode_recall", "list_lessons", "list_skills", "skill_view",
    "skill_list", "skill_stats", "skill_status", "find_skill",
    "get_config", "get_permission", "list_config_items", "list_presets",
    "list_queue", "job_list", "job_status", "job_tail", "schedule_list",
    "plugin_list", "saf_list", "saf_dirs", "saf_read", "recovery_howto",
    "recovery_scan", "upgrade_scan",
    # 展示/渲染（不落盘）
    "data_table", "styled_output", "render", "find_tools", "tool_help",
    # 交互与安全阀（绝不能因为"只读"而把急停/提问也拦掉）
    "ask_user", "emergency_stop",
}
# 只读 shell：只允许这些**只读子命令**，且命令里不得出现任何控制符。
PLAN_SHELL_TOOLS = {"run_shell"}
_PLAN_SHELL_OK = re.compile(
    r"^\s*(?:git\s+(?:log|status|diff|show|branch|remote|describe|rev-parse|"
    r"ls-files|blame|tag|grep)|dir|ls|type|cat|head|tail|wc|findstr|rg|grep|"
    r"where|which|echo|python\s+-m\s+pytest\s+--collect-only|"
    r"pytest\s+--collect-only)\b",
    re.I)
# 这些字符一出现就不是"只读看东西"了：重定向/管道/串接/替换/子shell/换行
_PLAN_SHELL_BAD = re.compile(r"[><|&;`$(){}\[\]\n\r*?~]|\\\\|\.\./")


def plan_shell_allowed(command) -> bool:
    """plan 模式下 `run_shell` 的只读判定：子命令白名单 + 无控制符。"""
    c = str(command or "").strip()
    if not c or len(c) > 200:
        return False
    if _PLAN_SHELL_BAD.search(c):
        return False
    return bool(_PLAN_SHELL_OK.match(c))


def plan_allows(tool_name, args=None) -> bool:
    """plan 模式下这个工具调用是否放行（deny-by-default）。"""
    n = str(tool_name or "")
    if n in PLAN_ALLOW_TOOLS:
        return True
    if n in PLAN_SHELL_TOOLS:
        a = args if isinstance(args, dict) else {}
        return plan_shell_allowed(a.get("command") or a.get("cmd") or "")
    return False



class ModeSpec:
    """一个模式的完整定义。"""

    def __init__(self, name, prefix, priority=50, desc="",
                 prompt_extension="", write_allowed=True, needs_approval=False,
                 runner=None):
        self.name = name
        self.prefix = prefix
        self.priority = int(priority)
        self.desc = desc
        self.prompt_extension = prompt_extension
        self.write_allowed = bool(write_allowed)
        self.needs_approval = bool(needs_approval)
        self.runner = runner          # 可注入的执行函数（测试用）

    def to_dict(self):
        return {"name": self.name, "prefix": self.prefix,
                "priority": self.priority, "desc": self.desc,
                "write_allowed": self.write_allowed,
                "needs_approval": self.needs_approval}


MODES = {}


def register_mode(spec: ModeSpec, force: bool = True):
    if not isinstance(spec, ModeSpec) or not spec.name:
        return False
    if spec.name in MODES and not force:
        return False
    MODES[spec.name] = spec
    return True


def get_mode(name) -> ModeSpec:
    return MODES.get(str(name or "").strip().lower())


def list_modes() -> list:
    return [m.to_dict() for m in sorted(MODES.values(), key=lambda x: x.priority)]


def apply_stack(names) -> list:
    """把模式名列表按优先级排序 + 去重，返回 ModeSpec 列表。"""
    seen, out = set(), []
    for n in names or []:
        m = get_mode(n)
        if m and m.name not in seen:
            seen.add(m.name)
            out.append(m)
    out.sort(key=lambda m: m.priority)
    return out


def allow_tool(names, tool_name: str) -> bool:
    """叠加模式下工具是否放行：任一模式禁止即禁止（取最严）。"""
    for m in apply_stack(names):
        if tool_name in WRITE_TOOLS and not m.write_allowed:
            return False
    return True


def prompt_extension(names) -> str:
    """按叠加顺序拼接各模式的 prompt 扩展。"""
    parts = []
    for m in apply_stack(names):
        if m.prompt_extension:
            parts.append(m.prompt_extension)
    return "\n\n".join(parts)


# ── 内置三模式注册 ────────────────────────────────────────
register_mode(ModeSpec(
    name="plan", prefix="/plan", priority=10,
    desc="计划模式：只读规划，写操作与执行类工具被拦截，产出计划等 /approve",
    write_allowed=False, needs_approval=True,
    prompt_extension=(
        "【计划模式】\n"
        "你现在处于只读阶段：**不能改文件、不能执行会改东西的命令**。\n"
        "允许：read_file / list_dir / grep / web_search，以及只读 shell"
        "（git log|status|diff、dir/ls、pytest --collect-only）。\n"
        "被拦的工具会返回 [计划模式·只读拦截]，那不是失败而是设计如此 —— 别重试、"
        "别绕道，直接用只读手段继续规划。\n"
        "先摸清现状，再输出一份结构化实施计划：目标 / 现状 / 步骤清单 / 风险。\n"
        "输出后停下，等用户 /approve 才能进入执行。"),
))

register_mode(ModeSpec(
    name="team", prefix="/team", priority=20,
    desc="专家团模式：动态组队、交叉验证、上下文共享",
    write_allowed=True,
    prompt_extension=(
        "【专家团模式】\n"
        "任务交给专家团协作：架构师拆解 -> 代码专家实现 -> 测试专家验证 -> "
        "审查员交叉审查。审查不通过必须打回重做。"),
))

register_mode(ModeSpec(
    name="goal", prefix="/goal", priority=30,
    desc="目标模式：无限步循环，自主拆解/执行/验证，直到达成或熔断",
    write_allowed=True,
    prompt_extension=(
        "【目标模式】\n"
        "围绕目标循环执行：思考规划 -> 调用工具 -> 观察结果 -> 自我验证。\n"
        "验证失败不退出，自动定位并重试；直到目标达成或触发熔断（轮次/Token/时间）。\n"
        # [2026-10-09 补] 这段 prompt 扩展**只有服务端/网页链路**会用（终端 /goal
        # 走的是 goal_mode 引擎）。两边行为不一样，就别装作一样：让模型如实告诉
        # 用户"这里没有引擎的那套保障"，而不是让人以为网页上跑的就是同一个东西。
        "【本端限制】网页/接口端**不进入目标引擎**：没有状态机、不落盘、无熔断、"
        "不能 /goal resume。若用户交的是长任务，明确告诉他：要熔断保护、进度落盘和"
        "断点续跑，请在终端用 /goal 跑。"),
))
