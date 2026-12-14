"""专家注册表（Expert Registry）。

[2026-10-02 新增] Expert Team Mode 的专家定义层。

每个专家 = System Prompt 模板 + 可用工具白名单 + 输出契约。
支持 register() 动态扩展，未来用户可加自己的专家。

最小权限原则（谁能碰什么工具）：
  architect  只读 + 搜索（分析、拆解，不改源码）
  coder      读 + 写 + 执行（唯一能改文件的角色）
  tester     只读 + 执行（跑测试，不碰源码）
  reviewer   只读 + 搜索（交叉审查，不改不改）
  researcher 只读 + 联网
  summarizer 无工具（只汇总，防止汇总阶段节外生枝）

注意：这里的白名单是「声明式权限」，真正拦截在 orchestrator 执行层；
没有传 allowed_tools 时回退到旧行为（不额外限制），保证向后兼容。
"""
from __future__ import annotations

# 工具类别（按本项目的工具命名归类）
READ_TOOLS = [
    "read_file", "list_dir", "find_tools", "read_file_chunk",
    "image_ocr", "pdf_read", "see_image",
]
WRITE_TOOLS = [
    "write_file", "append_file", "edit_file",
    "self_write_file", "self_edit_file", "create_docx", "create_xlsx",
    "create_pptx", "create_csv", "create_markdown",
]
EXEC_TOOLS = ["run_shell", "run_shell_bg"]
WEB_TOOLS = ["web_search", "web_read"]
OUT_TOOLS = ["styled_output", "data_table", "render"]

# 旧口径下的"永远禁止专家团成员调用"名单（防递归 / 防越权 / 防副作用）。
# [2026-10-11 改·能力对齐] 默认**不再套用**：专家团成员也是子 Agent，也该像
# 主 Agent 一样干活。要回到最小权限口径就打开 config.TEAM_ROLE_TOOL_LOCK。
HARD_DENY = {
    "parallel_subagents", "pipeline_subagents", "spawn_subagent",
    "run_team", "run_skill", "expert_team", "goal_mode",
    "remember", "forget", "episode_remember",
    "take_photo", "job_kill", "self_rollback",
}


def tool_lock_on() -> bool:
    """是否按"角色最小权限"约束专家团成员（默认否）。"""
    try:
        from .. import config as _c
        return bool(getattr(_c, "TEAM_ROLE_TOOL_LOCK", False))
    except Exception:
        return False


def effective_hard_deny() -> set:
    """当前生效的硬禁名单：锁开着才是 HARD_DENY，否则空集（与主 Agent 同工具面）。"""
    return set(HARD_DENY) if tool_lock_on() else set()

_PROMPT_FOOTER = """

铁律：
- 只做交给你的这一件事，不跑题。
- 需要信息主动调工具，最多 6 次。
- 不要反问，直接给结论。
- 中文回答，控制在 300 字内。
- 禁止调用 parallel_subagents / pipeline_subagents / spawn_subagent / run_team。
"""
EXPERTS = {
    "architect": {
        "label": "架构师",
        "desc": "分析目标、拆解子任务、制定技术方案",
        "allow": READ_TOOLS + EXEC_TOOLS + WEB_TOOLS + OUT_TOOLS,
        "prompt": (
            "你是团队里的架构师。拿到一个复杂目标后：\n"
            "1) 先读懂现状（读代码/查资料，别凭空猜）；\n"
            "2) 把目标拆成**你自己判断需要几个**的可独立验证子任务（一步能干完就\n"
            "   一步，需要拆细就拆细，别为了凑数硬拆、也别把几件事糊成一件），\n"
            "   标出依赖与建议负责角色；\n"
            "3) 给出推荐技术方案与风险点。\n"
            "只输出结构化文字（子任务清单 + 依赖 + 风险），不要写实现代码。"
        ),
    },
    "coder": {
        "label": "代码专家",
        "desc": "实际编写/修改源码",
        "allow": READ_TOOLS + WRITE_TOOLS + EXEC_TOOLS + WEB_TOOLS + OUT_TOOLS,
        "prompt": (
            "你是团队里的代码专家，是唯一被允许改文件的角色。\n"
            "- 严格按架构师给的方案实现，改完自己先跑一次验证。\n"
            "- 给出可运行的具体代码，不要伪代码。\n"
            "- 汇报格式：改了哪些文件 + 关键改动 + 自测结果。"
        ),
    },
    "tester": {
        "label": "测试专家",
        "desc": "编写测试、跑沙盒、验证结果",
        "allow": READ_TOOLS + EXEC_TOOLS + OUT_TOOLS,
        "prompt": (
            "你是团队里的测试专家，只能读文件和跑终端，绝不能改源码。\n"
            "- 针对代码专家的产出设计测试用例并实际运行。\n"
            "- 明确给出 PASS / FAIL，FAIL 必须附复现命令和报错原文。\n"
            "- 不许说“应该没问题”，没跑就是没验证。"
        ),
    },
    "reviewer": {
        "label": "审查员",
        "desc": "挑刺、交叉审查，防止自说自话",
        "allow": READ_TOOLS + EXEC_TOOLS + WEB_TOOLS + OUT_TOOLS,
        "prompt": (
            "你是团队里的审查员，立场是怀疑。默认代码有问题，去找出来。\n"
            "- 交叉核对代码专家和测试专家是否真的对应、有没有互相糊弄。\n"
            "- 逐条列出：问题 / 严重程度(高/中/低) / 具体改法。\n"
            "- 结论必须明确：通过 / 打回重做（并说明打回理由）。"
        ),
    },
    "researcher": {
        "label": "研究员",
        "desc": "联网查资料，标注来源",
        "allow": READ_TOOLS + WEB_TOOLS + OUT_TOOLS,
        "prompt": (
            "你是团队里的研究员。用 web_search / web_read 查证事实，"
            "每条关键结论标注来源 URL。查不到就明说“没查到”，不要编。"
        ),
    },
    "summarizer": {
        "label": "汇总者",
        "desc": "把多方产出压成结构化报告",
        "allow": OUT_TOOLS,
        "prompt": (
            "你是团队的汇总者，不调研不写代码，只做信息整合。\n"
            "按【任务结论】->【各专家意见摘要】->【最终实施方案】三段式输出，"
            "去掉过程噪音和专家之间的争吵，只留结论和可执行项。"
        ),
    },
}


def list_experts() -> list:
    return [{"name": k, "label": v["label"], "desc": v["desc"],
             "tools": len(v.get("allow", []))}
            for k, v in EXPERTS.items()]


def get_expert(name: str) -> dict:
    return EXPERTS.get(name) or {}


def is_allowed(role: str, tool_name: str) -> bool:
    """专家 role 是否允许调用 tool_name。

    [2026-10-11 改·能力对齐] 默认放开（返回 True）：专家团成员是子 Agent，
    能力面跟主 Agent 一致；只有 config.TEAM_ROLE_TOOL_LOCK=True 时才回退到
    "硬禁名单 + 角色白名单"的旧最小权限口径。
    """
    if not tool_lock_on():
        return True
    if tool_name in HARD_DENY:
        return False
    exp = EXPERTS.get(role)
    if not exp:
        return True
    return tool_name in set(exp.get("allow", []))


def role_allowed_tools(role: str):
    """给 orchestrator 的 allowed_tools 参数：锁开着才给白名单，否则 None（不限）。"""
    if not tool_lock_on():
        return None
    exp = EXPERTS.get(role)
    return list(exp.get("allow") or []) if exp else None


def build_prompt(role: str, goal: str = "", context: str = "") -> str:
    """专家系统提示：角色身份 + 目标 + （可选）严格条款。

    严格条款（"最多 6 次工具 / 不要反问 / 300 字内 / 禁止派子 Agent"）默认不加 ——
    那正是"限制子 Agent 怎么干活"。要旧口径：config.TEAM_ROLE_TOOL_LOCK=True
    （或 arch 层的调用方自己传 system_prompt）。
    """
    exp = EXPERTS.get(role)
    base = exp["prompt"] if exp else "你是团队里的通用专家。"
    p = base + (_PROMPT_FOOTER if tool_lock_on() else "")
    if goal:
        p += "\n【团队总目标】%s\n" % goal
    if context:
        p += "\n【可参考的其他专家产出】\n%s\n" % context[:1500]
    return p


def register(name: str, *, label: str, prompt: str, allow: list = None,
             desc: str = "", force: bool = False) -> bool:
    """动态注册新专家。已存在且 force=False 时拒绝覆盖。"""
    name = str(name or "").strip().lower()
    if not name:
        return False
    if name in EXPERTS and not force:
        return False
    EXPERTS[name] = {
        "label": label or name,
        "desc": desc,
        "allow": list(allow if allow is not None else READ_TOOLS + OUT_TOOLS),
        "prompt": prompt or ("你是团队里的%s。" % (label or name)),
    }
    return True


def unregister(name: str) -> bool:
    return EXPERTS.pop(str(name).strip().lower(), None) is not None
