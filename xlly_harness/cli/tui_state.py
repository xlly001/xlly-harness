# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层的数据模型（Msg / State）与全局常量。

从 `cli/tui_app.py` 整段下沉：`tui_app` 是所有 mixin 共享的命名空间（`V.Msg` /
`V.State`），但它同时又是渲染实现 —— 两个职责混在一个 4284 行文件里。
这里只留**纯数据**：不 import 任何渲染模块，因此可以被任意 view 模块依赖而不成环
（`tests/no_new_cycles_test.py` 会把函数体内的延迟 import 也计入 import 图）。

`VERSION` 从包版本 `__version__` 派生（不写字面量），与 `tui_app.VERSION` 同源；
`tests/version_consistency_test.py` 与两套 `scripts/check_version.py` 会校验
「真派生」（必须 `from .. import __version__`），防止只改名不导入的假派生。
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field

from .. import __version__

# mock 输出是管道（非 TTY）→ 强制真彩，保证 PNG 预览看到的是真实配色。
# [2026-10-27] 从 tui_app 顶层移到这里：所有 view 模块都直接或间接依赖本模块，
# 保证在任何 `ui_spec` 取色之前环境变量已就位。
if not sys.stdout.isatty():
    os.environ.setdefault("XLLY_CLI_COLOR", "truecolor")

VERSION = __version__
MAX_CONTENT = 160        # 对话主列最大宽度
# [2026-10-19 改] 原来是 100：在 200+ 列的超宽终端上左右各留 30~50 列空白，
# 用户实测反馈"左右这么大空白"。放宽到 160 后，≤200 列的窗口基本铺满正文区
# （有侧栏时 body = cols-45，160 只在 >205 列时才开始出现边距）。
MIN_CONTENT = 32
COMPOSER_MAX = 8         # 输入框最多长到几行
COMPOSER_MIN = 3         # 输入框至少几行（[2026-10-20] 用户要求调高，便于长输入）

#: [2026-11-08 C-02/C-03 修·单一来源] 滚轮速度 / leader 等待秒数的**合法范围**。
#: 这两组值曾经各写两份且互相矛盾：设置页允许 scroll_speed 1–50、回读却钳到
#: 1–20（用户设 50 后每 5 秒轮询被静默改回 20）；leader_timeout 设置页 0.1–30、
#: 回读只认 0.5–10（0.1/20/30 这类合法值被无声丢弃）。现在范围只在这里定义，
#: `cli/tui_setting_pages.RANGES` 与 `cli/tui_status._refresh_status_cfg` 都引用它。
SCROLL_SPEED_MIN = 1
SCROLL_SPEED_MAX = 50
LEADER_TIMEOUT_MIN = 0.1
LEADER_TIMEOUT_MAX = 30.0

#: 状态行「tok/s」的滑窗长度（秒）。
#: [2026-11-04 用户「在状态行后面加上每秒多少 token」] 服务端只在**每步结束**发
#: usage（prompt/completion 是整步真实值），生成过程中拿不到真实 token 增量，
#: 所以这里按**已收字符**估算（与 agent/context.est_tokens 同口径：CJK 1 字≈1
#: token，其余 4 字符≈1 token），再用最近几秒的滑窗算「此刻有多快」。
#: 用滑窗而不是整轮均值：长回合里工具调用/等首字会把均值拉低，看不出当前速度；
#: 窗口里没有新 token 时这格直接不显示 —— 宁可没有，也不挂一个早就不成立的旧值。
TPS_WINDOW = 4.0
#: 最后一条样本超过这么久没更新 = 当前没在生成（隐藏这格，别显示假速率）
TPS_IDLE_HIDE = 2.5
#: 窗口跨度不足这么久时按这个值当分母，避免刚起步第一秒报出离谱高值
TPS_MIN_SPAN = 1.0

#: 选中信号来源标记（`State.composer_sel_src` 的取值）。
#: [2026-11-10 P0-1b] 悬停/焦点是两个同权信号，「谁更近」必须由事件处显式
#: 标记，渲染期只读；靠「谁非空」猜顺序就是「两个按钮同时亮」的病根。
#: **作用域**：只描述 composer 底部按钮条。弹窗按钮的选中是 `dlg["sel"]`，
#: 与 hover/focus 歧义无关，弹窗打开/关闭都不写这一位（不跨视图共用一格）。
SEL_SRC_KEYS = "keys"
SEL_SRC_POINTER = "pointer"


@dataclass
class Msg:
    kind: str                      # user / assistant / thinking / tool / notice / warn / error
    text: str = ""
    name: str = ""                 # tool
    args: dict = field(default_factory=dict)
    preview: str = ""
    ok: bool = True
    elapsed: float = 0.0
    lines_n: int = 0
    chars_n: int = 0
    tcid: str = ""                 # 服务端 tool_call id，用于结果配对/计时
    expanded: bool = False         # tool / thinking 展开?
    ts: float = 0.0
    meta: str = ""                 # 助手消息元信息（■ 模式 · 模型 · 3.1s）
    mode: str = ""                 # 生成该消息时的模式标签（Chat/Build/...）
    #: [2026-11-15 修·工具刷屏] 工具卡的生命周期标记：`pending=True` 表示
    #: 「调用已发出、结果还没回」，等待提示只改写这张卡的 `wait_*` 三个字段
    #: （原地刷新，不追加历史行）；结果回填时 `pending=False`，同一张卡
    #: 直接显示「N 行 / 失败 / 耗时」，中间态不留在对话里。
    pending: bool = False
    wait_s: float = 0.0            # 服务端上报的已等秒数（stall 事件）
    wait_step: int = 0             # 等待发生时的步号（0 = 未知）
    wait_text: str = ""            # 服务端整句等待文案（footer 状态行用）
    #: [2026-12-08] 事件里的展开正文（服务端当前最多 8000 字符）；放在字段
    #: 末尾，避免改变既有位置参数顺序。空串或旧服务端未给时，展开回退
    #: preview。与 preview 同为不可信外部文本，渲染前必须 clean_external。
    full: str = ""


@dataclass
class State:
    session: str = "chat-1018-1544"
    cwd: str = "xlly-harness"
    model: str = "DeepSeek-V4.1-Flash"
    version: str = VERSION
    connected: bool = True
    msgs: list = field(default_factory=list)
    composer: str = ""
    cur: int = 0                   # 输入框光标（字符下标）
    follow: bool = True            # 是否跟随底部（新内容到来时自动跟）
    view_top: int = 0              # follow=False 时视口首行在对话行里的下标
    sidebar_top: int = 0           # 右侧栏可滚动正文的首行偏移（内容超出可视高度才生效）
    sidebar_focus: int = -1        # 侧栏键盘焦点：-1=不在侧栏，>=0 = 选中条目在正文中的行下标
    show_thinking: bool = False    # 全局：展开思考块
    show_tool_detail: bool = False # 全局：展开工具结果详情
    #: [2026-11-15 修·工具输出过长] 折叠阈值（行）：普通工具 / shell 命令。
    #: 取自 `ui.tool_preview_lines` 与 `ui.tool_preview_lines_cmd`（设置面板可改，
    #: tui_status.refresh_status 每轮同步进来），渲染层不再写死魔法数。
    tool_preview_lines: int = 3
    tool_preview_lines_cmd: int = 10
    show_ts: bool = False          # 显示消息时间（/ 面板里可切换）
    bell: bool = False             # 回合完成/出错/提问时响铃（attention，默认关）
    notify: bool = False           # 回合完成/出错/提问时发桌面通知（OSC 9，默认关）
    mouse: bool = True             # 鼠标上报（滚轮/点击）
    cursor_style: str = "block"    # block / underline / bar
    cursor_blink: bool = True      # 光标是否闪烁（opencode cursor.blinking）
    scroll_speed: int = 3          # 滚轮每格行数（opencode scroll_speed）
    scroll_accel: bool = True      # 连续滚动加速（opencode scroll_acceleration）
    leader_timeout: float = 2.0    # leader 键等待秒数（opencode leader_timeout）
    #: leader 面板空闲窗口：打开时写下截止时间戳与窗口长度（秒；0 = 无计时）。
    #: [2026-11-11 修·空壳旋钮] `ui.leader_timeout` 设置此前只被写/显示/回读，
    #: 全仓没有消费方：按 Ctrl+X 后面板会一直挂着、改设置毫无效果。现在
    #: `tui_loop._open_leader()` 写这两个字段，`tui_render.run` 每轮按
    #: `leader_until` 收起无按键的面板，任意按键把截止推后一个完整窗口。
    leader_until: float = 0.0
    leader_window: float = 0.0
    theme: str = "dark"            # dark / light（ui_spec.set_theme）
    permission: str = ""           # manual / auto / full（来自配置，显示在 composer 状态行）
    preset: str = ""               # current_preset（low/mid/high/xhigh/ultra/max）
    effort: str = ""               # model_params.effort（low/medium/high/max，空=默认）
    arch: str = "xlly"             # Agent 架构（agent.architecture）
    workspace: str = "default"     # 当前工作区（左下角工作区按钮）
    agent_mode: str = "build"      # build / plan / goal / chat（Tab 切换）
    hover: str = ""                # 鼠标悬停的按钮 action（quick/meta/workspace）
    button_focus: int = -1         # 键盘焦点：-1=输入框，>=0 = 右侧文字按钮下标
    #: composer 按钮条的选中信号来源：最近一次**针对这条按钮条**的交互是键盘
    #: （"keys"）还是指针（"pointer"）。
    #: [2026-11-10 P0-1b] 悬停与焦点是两个同权信号，谁更近不能靠「谁非空」
    #: 判断（那正是「两个按钮同时选中」的病根）；渲染期只认这个标记。
    #: **带作用域**：字段名显式写明只属于 composer 按钮条；弹窗（`dlg["sel"]`）
    #: 与侧栏/footer 都不读也不写，避免一个全局槽位被两个视图互相覆盖。
    composer_sel_src: str = SEL_SRC_KEYS
    ask: dict | None = None        # 等待回答的提问（底部按钮+输入，不弹中央对话框）
    plan_pending: dict | None = None  # Claude Code 式「计划待批准」面板
    plan_mode: dict | None = None     # 当前模式状态（计划/团队/目标 + phase）
    goal_active: dict | None = None   # 服务端目标引擎运行态（/goal 启动后轮询）
    vim_mode: bool = False            # Vim 编辑模式（/vim）
    vim_normal: bool = False          # Vim 普通模式（False=插入模式）
    attach_count: int = 0             # 待随消息发送的图片数
    statusline: str = ""              # 自定义 footer 模板（/statusline，ui.statusline）
    status_chip: str = ""             # composer 状态行临时状态（如「已压缩」）
    status_chip_until: float = 0.0
    popup: dict | None = None         # 按钮上方的小弹窗（预设/思考/权限档位；
                                      # 按钮宽度、不全屏，见 popup_geometry/popup_lines）
    toast: str = ""                   # 右上角临时提示（复制反馈等）
    toast_until: float = 0.0
    selection: dict | None = None  # 鼠标长按拖选：{y0,y1,x0,x1}（1-based 屏幕坐标）
    streaming: bool = False
    stream_t0: float = 0.0
    # [2026-10-25 用户「批准后很长的无动态状态」] 光有转圈计时器，用户看不出
    # 到底是在算、在等模型首字、还是卡死了。这里记回合内累计收到的字符数与
    # 最近一次事件时间，状态行据此显示「已收多少 / 多久没更新」。
    turn_reasoning_chars: int = 0
    turn_content_chars: int = 0
    # [2026-11-04 用户「在状态行后面加上每秒多少 token」] 生成吞吐计量：
    # turn_tokens=本回合已生成 token 估算（推理+正文），turn_tokens_buf=[(ts,
    # tokens)] 滑窗样本。只影响状态行那格 ≈N tok/s，见 note_gen_tokens/gen_tps。
    turn_tokens: float = 0.0
    turn_tokens_buf: list = field(default_factory=list)
    last_event_ts: float = 0.0
    # [2026-10-25] 当前阶段（第 N 步 / 执行工具 X / 架构第 2/3 段）。
    # 多段架构（arch=xlly 会串 react→port→…）每段都是一次完整模型调用，
    # 原来这些 arch_* 事件到了 TUI 没人接，用户只看到转圈。
    phase: str = ""
    # [2026-10-26 专家团] 回合的**权威阶段**，由 `tui_events.apply_event` 单一赋值，
    # 渲染只读。取值：waiting_first | thinking | streaming | tool | asking | arch。
    # 原来状态行头部只看「最后一条是不是 assistant」，导致工具执行中、
    # 尤其**服务端在等你回答时**都显示「思考中 N 秒 · 已 N 秒无新内容
    #（模型在算或已卡住）」—— 用户可能在等一个其实在等自己的回合。
    turn_phase: str = ""
    # [2026-10-26] 本轮首个事件时刻：收尾时算「首字延迟」。
    first_event_ts: float = 0.0
    # [2026-10-25] 工具开始时刻：跑 shell/测试这类长命令时状态行要显示
    # 「执行工具 run_shell · 已 42s」，否则用户只看到「思考中」以为模型在算。
    tool_t0: float = 0.0
    tool_name: str = ""
    tokens: dict = field(default_factory=dict)   # prompt/completion/cache_pct/cost
    dialog: dict | None = None     # {"kind","title","items","sel","filter","hint"}
    quit: bool = False             # 主循环退出标志
    sidebar: bool = False          # 右侧侧栏（Plan/Todos/队列）
    sidebar_base_cols: int = 0     # [2026-10-22] 打开侧栏时的终端列宽基准：
                                   # 等于或窄于它一律不开（用户要求）
    sidebar_data: dict = field(default_factory=dict)
    queued: int = 0                # 排队中的消息数（回合结束后自动发）
    branch: str = ""               # git 分支（footer 显示 cwd:branch）
    ctx_chars: int = 0             # 当前上下文已用字符数（/v1/status.ctx.chars）
    ctx_ratio: float = 0.0         # 上下文占用百分比（/v1/status.ctx.ratio）
    # [2026-10-31 用户「上下文窗口没显示 / 没进度条，要和 dsh 一样」]
    # 明细由 /v1/status.ctx 提供，TUI 只做展示（不前端重算占用率）：
    # 预算 / 系统提示词 / 工具 schema / 模型窗口 token 数 / 预算来源。
    ctx_budget: int = 0            # 上下文预算（字符）
    ctx_system: int = 0            # 系统提示词字符数（固定开销之一）
    ctx_tools: int = 0             # 工具 schema 字符数（固定开销之二）
    ctx_window: int = 0            # 模型上下文窗口（token）
    ctx_source: str = ""           # 预算来源：config（显式设置）/ window（按窗口推导）
    mode: str = "normal"           # normal / shell（! 进入，opencode prompt 同款）
    connecting: bool = False       # 正在连接后端（后台线程）
    hint: str = ""                 # 瞬态提示（footer 显示，过期自动消失）
    hint_until: float = 0.0
    _line_cache: dict = field(default_factory=dict)   # id(msg) -> (version, lines)


def _now():
    return time.time()


def _ts_text(st, ts):
    """消息时间前缀（show_ts 关或无时间戳时返回空串）。"""
    if not getattr(st, "show_ts", False) or not ts:
        return ""
    try:
        return time.strftime("%H:%M ", time.localtime(float(ts)))
    except (TypeError, ValueError, OSError):
        return ""


# ══════════════════════════════════════════════════════
# 生成吞吐（状态行的 ≈N tok/s）—— 纯函数，不碰终端、不 import 渲染/agent 模块
# ══════════════════════════════════════════════════════
def _cjk_gen(ch):
    """CJK 字符判定。

    口径与 `agent/context._is_cjk` 一致；这里复制一份是因为本模块是**纯数据层**
    （所有 view 都 import 它），引 `agent.context` 会把 config/agent 拖进渲染
    依赖图并可能成环（`tests/no_new_cycles_test.py`）。两边口径改动要同步。
    """
    return ("\u4e00" <= ch <= "\u9fff"
            or "\u3000" <= ch <= "\u303f"
            or "\uff00" <= ch <= "\uffef")


def est_gen_tokens(text):
    """流式增量文本 → token 估算（float，**不取整**）。

    逐片取整会把每片 1~3 个 ASCII 字符的增量算成 0，累计下来严重偏低；
    所以返回 float 由调用方（`note_gen_tokens`）累加，口径同
    `agent/context.est_tokens`（CJK 1 字≈1 token，其余 4 字符≈1 token）。
    """
    if not text:
        return 0.0
    s = str(text)
    cjk = 0
    for ch in s:
        if _cjk_gen(ch):
            cjk += 1
    return cjk + (len(s) - cjk) / 4.0


def note_gen_tokens(st, ntok, now=None):
    """记一次生成量：累计本回合 token + 进滑窗样本（`tui_events` 逐片调用）。"""
    n = float(ntok or 0.0)
    if n <= 0:
        return
    now = time.time() if now is None else float(now)
    try:
        st.turn_tokens = float(getattr(st, "turn_tokens", 0.0) or 0.0) + n
    except (TypeError, ValueError):
        st.turn_tokens = n
    buf = getattr(st, "turn_tokens_buf", None)
    if not isinstance(buf, list):
        buf = []
        st.turn_tokens_buf = buf
    buf.append((now, n))
    _trim_gen_buf(buf, now)


def _trim_gen_buf(buf, now):
    """丢掉滑窗外的旧样本（就地、幂等；渲染侧每帧也会调）。"""
    cut = float(now) - TPS_WINDOW
    while buf and float(buf[0][0]) < cut:
        buf.pop(0)


def gen_tps(st, now=None):
    """当前生成速率（估算 tok/s）；此刻没在生成时返回 0。

    口径：最近 `TPS_WINDOW` 秒收到的估算 token ÷ 该区间跨度（最短
    `TPS_MIN_SPAN` 秒）；最后一片距今超过 `TPS_IDLE_HIDE` 秒（工具执行中 /
    在等你回答 / 卡住）就返回 0 —— 状态行据此隐藏这格，不显示早已不成立的
    旧速率。整轮均值在长回合里会被工具/等首字拉低，看不出"此刻多快"，
    所以用滑窗。
    """
    now = time.time() if now is None else float(now)
    buf = getattr(st, "turn_tokens_buf", None)
    if not isinstance(buf, list) or not buf:
        return 0.0
    _trim_gen_buf(buf, now)
    if not buf:
        return 0.0
    if now - float(buf[-1][0]) > TPS_IDLE_HIDE:
        return 0.0
    span = max(TPS_MIN_SPAN, now - float(buf[0][0]))
    toks = 0.0
    for _t, n in buf:
        try:
            toks += float(n or 0.0)
        except (TypeError, ValueError):
            continue
    return (toks / span) if toks > 0 else 0.0
