# -*- coding: utf-8 -*-
"""TUI v2 渲染核心守卫：帧几何 / 状态 / 对话框，全部离线（不需要 TTY）。

[2026-10-20 新增] 为什么先测渲染：
全屏 TUI 的交互层还没接，但**布局几何是最容易默默坏掉的部分**（宽度算错、
行数不守恒、对话框边框错位、窄屏溢出）——这些都能在纯函数层离线钉死，
不必等人坐到真终端里才发现。后续接输入/后端时，这套测试保证"帧永远合法"。

覆盖：
  · 5 种尺寸 × 6 个 mock 状态：行数严格等于 rows、每行显示宽度 ≤ cols；
  · 各状态的标志性内容真的画出来了（欢迎屏/对话/流式/命令面板/会话/帮助）；
  · 对话框边框成对、宽度一致（曾出现右边框错位一列的真 bug）；
  · 窄屏（40/60 列）不崩、不超宽。
运行：python tests/tui_render_test.py
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import tui_app as T  # noqa: E402
from xlly_harness.cli import tui_icons as BI  # noqa: E402
from xlly_harness.cli import tui_roles as R  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


SIZES = [(40, 12), (60, 24), (80, 28), (100, 30), (140, 40)]
MOCKS = ("welcome", "chat", "streaming", "palette", "sessions",
         "models", "files", "help")


def _frame(mock, cols, rows):
    return T.render_frame(T.build_mock(mock), cols, rows)


def _plain(frame):
    return "\n".join(U.plain(ln) for ln in frame)


# ══════════════════════════════════════════════════════
# T1 几何：行数守恒 + 永不超宽
# ══════════════════════════════════════════════════════
def t1_geometry():
    print("\n[T1] 5 种尺寸 × 6 状态：行数=rows，宽度≤cols")
    for cols, rows in SIZES:
        bad_rows, bad_width = [], []
        for m in MOCKS:
            fr = _frame(m, cols, rows)
            if len(fr) != rows:
                bad_rows.append((m, len(fr)))
            over = [U.dw(ln) for ln in fr if U.dw(ln) > cols]
            if over:
                bad_width.append((m, max(over)))
        check("%dx%d 行数守恒" % (cols, rows), not bad_rows, bad_rows)
        check("%dx%d 不超宽" % (cols, rows), not bad_width, bad_width)


# ══════════════════════════════════════════════════════
# T2 状态内容
# ══════════════════════════════════════════════════════
def t2_states():
    print("\n[T2] 各状态的标志性内容")
    w = _plain(_frame("welcome", 100, 30))
    check("欢迎屏有 Tip", "Tip" in w and "ctrl+p" in w)
    check("欢迎屏有快捷键行", "tab 补全" in w)
    check("欢迎屏有输入提示", "输入消息" in w)
    check("欢迎屏有快捷键提示", "ctrl+p" in w)

    c = _plain(_frame("chat", 100, 30))
    check("对话有用户文本", "把 README" in c)
    # [2026-11-08 C5] 工具图标改为 tui_icons 的双字符显式图标（read_file
    # →「→∕」、edit_file →「←∟」），断言跟着图标事实源走，不再写死单字符。
    check("对话有内联工具行",
          T.tool_icon("read_file") + " 读取 README.md" in c)
    check("工具失败行",
          T.tool_icon("edit_file") + " 修改 README.md · 失败" in c)
    check("对话有正文", "看完了" in c)
    check("对话有失败卡", "失败" in c)
    check("header 有 XLLY", "XLLY" in c)

    s = _plain(_frame("streaming", 100, 30))
    check("流式有思考指示", "思考中" in s)

    p = _plain(_frame("palette", 100, 30))
    check("命令面板是内联列表", "切换会话" in p and "ctrl+x l" in p)
    norm = [" ".join(ln.split()) for ln in p.splitlines()]
    check("输入框显示 /", any(ln.startswith("▌ /") for ln in norm), norm[:3])

    ss = _plain(_frame("sessions", 100, 30))
    check("会话对话框当前标记", "当前" in ss)

    m = _plain(_frame("models", 100, 30))
    check("模型对话框有模型名", "DeepSeek-V4.1-Flash" in m)
    check("模型对话框有厂商备注", "DeepSeek" in m and "1000k" in m)

    fl = _plain(_frame("files", 100, 30))
    check("文件对话框有路径", "xlly_harness/cli/tui_app.py" in fl)

    h = _plain(_frame("help", 100, 30))
    check("帮助有快捷键", "快捷键" in h and "Ctrl+P" in h)


# ══════════════════════════════════════════════════════
# T3 对话框边框几何（曾错位一列）
# ══════════════════════════════════════════════════════
def t3_dialog_border():
    """[2026-10-21 用户反馈] 统一 composer 平面风格：整屏菜单不允许圆角框。"""
    print("\n[T3] 对话框平面风格：无圆角框、不越界、标题可见")
    for mock, title in (("sessions", "Sessions"),
                        ("models", "切换模型"), ("files", "引用文件")):
        fr = _frame(mock, 100, 30)
        plain = [U.plain(ln) for ln in fr]
        text = "\n".join(plain)
        check("%s 无圆角框" % mock, "╭" not in text and "╰" not in text,
              [c for c in "╭╮╰╯" if c in text])
        check("%s 无方角框" % mock, not any(c in text for c in "┌┐└┘"),
              [c for c in "┌┐└┘" if c in text])
        check("%s 标题行可见" % mock, any(title in ln for ln in plain),
              plain[:3])
        over = [U.dw(ln) for ln in fr if U.dw(U.plain(ln)) > 100]
        check("%s 行不越界" % mock, not over, over[:3])


# ══════════════════════════════════════════════════════
# T4 极窄/极矮不崩
# ══════════════════════════════════════════════════════
def t4_extreme():
    print("\n[T4] 极窄（40 列）/很矮（12 行）仍出合法帧")
    for cols, rows in ((40, 12), (41, 13), (200, 60)):
        fr = _frame("chat", cols, rows)
        check("%dx%d 行数守恒" % (cols, rows), len(fr) == rows, len(fr))
        check("%dx%d 无超宽" % (cols, rows),
              all(U.dw(ln) <= cols for ln in fr))
        check("%dx%d 不空屏" % (cols, rows),
              any(U.plain(ln).strip() for ln in fr))


def t5_composer_multiline():
    print("\n[T5] 输入框多行：两行都可见，帧行数守恒")
    st = T.build_mock("chat")
    st.composer = "第一行\n第二行"
    st.cur = len(st.composer)
    fr = T.render_frame(st, 100, 30)
    plain = [U.plain(ln) for ln in fr]
    check("行数仍是 rows", len(fr) == 30, len(fr))
    check("第一行可见", any("第一行" in ln for ln in plain),
          [ln.strip() for ln in plain if "第一行" in ln][:1])
    check("第二行可见", any("第二行" in ln for ln in plain))
    # [2026-10-31] footer 收敛成「路径按钮 + 分支 + 上下文条」，不再有 ctrl+p 提示；
    # 「footer 还在最末」改看左侧工作目录按钮（默认 cwd = xlly-harness）。
    check("状态行仍在最末", "xlly-harness" in plain[-1], plain[-1][:40])


def t6_sidebar():
    print("\n[T6] 侧栏：宽屏分栏、行数守恒、窄屏自动隐藏")
    st = T.build_mock("chat")
    st.sidebar = True
    st.sidebar_data = {"plan": {"goal": "修表格错位", "steps": 3},
                       "tasks": [{"text": "改错别字", "done": True},
                                 {"text": "跑回归", "done": False}],
                       "queue": [{"task": "整理截图"}]}
    for cols, rows in ((100, 30), (76, 24), (140, 40)):
        fr = T.render_frame(st, cols, rows)
        check("%dx%d 行数守恒" % (cols, rows), len(fr) == rows, len(fr))
        check("%dx%d 不超宽" % (cols, rows),
              all(U.dw(ln) <= cols for ln in fr))
        plain = "\n".join(U.plain(ln) for ln in fr)
        # [2026-10-22] 小屏默认不打开侧栏（< SIDEBAR_MIN_COLS 隐藏）
        _want = cols >= T.SIDEBAR_MIN_COLS
        check("%dx%d 侧栏%s" % (cols, rows, "可见" if _want else "隐藏"),
              ("Context" in plain) == _want)
        check("%dx%d 计划%s" % (cols, rows, "可见" if _want else "隐藏"),
              ("修表格错位" in plain) == _want)
    narrow = T.render_frame(st, 60, 24)
    plain = "\n".join(U.plain(ln) for ln in narrow)
    # [2026-10-31] composer 按钮行里本来就有「侧栏」二字，不能再拿它当
    # 「侧栏内容出现」的判据；改看侧栏正文，并按 sidebar_allowed 的判据
    # （60 列 > SIDEBAR_MIN_COLS=58，有内容就该显示）。
    want_side = T.sidebar_allowed(st, 60) and T.sidebar_has_content(st)
    check("60 列侧栏按 sidebar_allowed 决定",
          ("Context" in plain) == bool(want_side),
          (want_side, plain[-200:]))
    check("60 列仍不超宽", all(U.dw(ln) <= 60 for ln in narrow))


def t8_scroll_and_dialog():
    print("\n[T8] 视口滚动与对话框窗口：跟随/回看/长列表几何")
    st = T.build_mock("chat")
    st.msgs = T.demo_messages()
    fr = T.render_frame(st, 100, 30)
    plain = "\n".join(U.plain(ln) for ln in fr)
    check("跟随底部显示第 60 行", "第 60 行" in plain)
    check("跟随时不显示第 1 行", "第 1 行" not in plain)
    st.follow = False
    st.view_top = 0
    fr = T.render_frame(st, 100, 30)
    plain = "\n".join(U.plain(ln) for ln in fr)
    check("回看顶部显示第 1 行", "第 1 行" in plain)
    check("回看时行数守恒", len(fr) == 30)
    check("回看时不超宽", all(U.dw(ln) <= 100 for ln in fr))
    check("状态栏提示回看", "回看中" in plain)

    st2 = T.build_mock("files")
    st2.dialog = {"kind": "files", "title": "引用文件（@）",
                  "items": [{"label": "f%03d.md" % i, "note": ""}
                            for i in range(1, 101)],
                  "sel": 49, "filter": "",
                  "hint": "Enter 插入 · Esc 关闭"}
    fr2 = T.render_frame(st2, 100, 30)
    plain2 = "\n".join(U.plain(ln) for ln in fr2)
    check("对话框选中项可见", "f050.md" in plain2)
    check("对话框窗口已滚动", "f001.md" not in plain2)
    check("对话框行数守恒", len(fr2) == 30)


def t9_opencode_details():
    print("\n[T9] opencode 细节：用户实底框、助手正文用 CLI 同款轨、面板选中橙底")
    st = T.build_mock("chat")
    frame = T.render_frame(st, 100, 30)
    raw = "\n".join(frame)
    plain = [" ".join(U.plain(ln).split()) for ln in frame]
    check("用户消息有背景色", "48;2;27;34;44" in raw)
    # 助手正文行 = CLI BodyStream 输出：绿色左轨 + 正文
    body_lines = [ln for ln in plain if "看完了" in ln]
    check("助手正文存在", bool(body_lines), plain[:6])
    raw_assistant = [ln for ln in raw.splitlines() if "看完了" in U.plain(ln)]
    check("助手正文带 CLI 竖轨",
          bool(raw_assistant) and "▌" in U.plain(raw_assistant[0]),
          raw_assistant[:1])
    check("助手元信息行", any("■ Build · DeepSeek-V4.1-Flash" in ln
                          for ln in plain), plain[:20])

    st2 = T.build_mock("palette")
    raw2 = "\n".join(T.render_frame(st2, 100, 30))
    # [2026-11-08 R136.30] 面板选中/聚焦底色按前景亮度自适应：palette 行同时含
    # "text"（亮）与 "text.faint"（暗），要同时满足两者对比度，取最深候选。
    # [2026-11-08 选中色回橙] 这里断言的是 `focus_bg_params`（聚焦底）的候选，
    # 与 `BG_ROLES["sel"]`（选中底，深橙 #8F4A0C）是两套；不要按选中色改这段。
    # 断言仍从语义角色取序列，不写死颜色字面量。
    _sel_params = U.focus_bg_params(
        [U.role_spec("text", U.level()), U.role_spec("text.faint", U.level())],
        U.level())
    _sel_bg = ";".join(_sel_params)
    check("面板选中行底色", bool(_sel_bg) and _sel_bg in raw2, repr(_sel_bg))


def t10_dialog_opencode():
    print("\n[T10] 弹框：标题 Esc 按钮 + 选中行底色（sessions/models/files）")
    # [2026-11-10 胶囊拆角色] 弹框的「选中行」走 `_focus()`：前景保持该行
    # 原来的 text（有 note 时再加 text.faint），聚焦只叠背景；标题 Esc 胶囊
    # 是另一套 `sel.solid`。两者互不借用，故这里按条目实际前景算期望底色。
    lv = U.level()
    for mock in ("sessions", "models", "files"):
        st = T.build_mock(mock)
        items = list(st.dialog.get("items") or [])
        sel = int(st.dialog.get("sel") or 0)
        it = items[sel] if 0 <= sel < len(items) else {}
        note = str(it.get("note", "")) if isinstance(it, dict) else ""
        specs = [U.role_spec("text", lv)]
        if note:
            specs.append(U.role_spec("text.faint", lv))
        _sel_bg = ";".join(U.focus_bg_params(specs, lv))
        _chip_bg = ";".join(U.color_params("sel.solid", lv, bg=True))
        raw = "\n".join(T.render_frame(st, 100, 30))
        plain = " ".join(U.plain(x) for x in T.render_frame(st, 100, 30))
        check("%s 有 Esc 按钮" % mock,
              T.ESC_CHIP_TEXT.strip() in plain
              and T.dialog_esc_rect(st.dialog, st, 100, 30) is not None)
        check("%s 选中行底色" % mock,
              bool(_sel_bg) and _sel_bg in raw, repr(_sel_bg))
        check("%s Esc 胶囊底色 = sel.solid" % mock,
              bool(_chip_bg) and _chip_bg in raw, repr(_chip_bg))


def t11_placeholder_footer():
    print("\n[T11] composer 示例占位 + footer 文件夹路径/分支")
    st = T.build_mock("chat")
    st.ph_idx = 0
    frame = T.render_frame(st, 100, 30)
    plain = "\n".join(U.plain(ln) for ln in frame)
    check("composer 带示例占位", "修一下失败的测试" in plain, plain[-400:])
    st.branch = "dev"
    frame = T.render_frame(st, 100, 30)
    last = U.plain(frame[-1])
    # [2026-10-31 用户「工作区按钮直接用文件夹路径」「下面只放有用的非点击信息」]
    # footer = 工作目录路径（信息）+ 上下文条；分支名、缓存、键盘提示都不再出现。
    check("footer 显示文件夹路径", "xlly-harness" in last, last)
    check("footer 不再显示分支名", "dev" not in last, last)
    check("footer 不再重复印 cwd",
          last.count("xlly-harness") == 1, last)
    check("footer 不再塞缓存命中与键盘提示",
          "cache" not in last and "/ 命令" not in last, last)
    # [2026-10-31] 宽屏 footer 补一格「会话名」：切会话后要能看出当前在哪个会话
    check("宽屏显示当前会话名", "chat-1018-1544" in last, last)


def t12_shell():
    print("\n[T12] shell 模式：占位/状态行/ShellDisplay 块")
    st = T.build_mock("chat")
    st.mode = "shell"
    st.composer = ""
    plain = "\n".join(U.plain(ln) for ln in T.render_frame(st, 100, 30))
    check("shell 占位符", "运行命令" in plain)
    check("composer 状态 Shell", "Shell" in plain)
    st.msgs.append(T.Msg("shell", "echo hi", preview="hi", ok=True))
    plain = "\n".join(U.plain(ln) for ln in T.render_frame(st, 100, 30))
    check("shell 块显示 $ 命令", "$ echo hi" in plain)
    check("shell 输出显示", "hi" in plain)


def t14_context_footer():
    print("\n[T14] footer/侧栏：上下文占用（不是累计 token）")
    st = T.build_mock("chat")
    st.ctx_chars = 112467
    st.ctx_ratio = 17.4
    fr = T.render_frame(st, 100, 30)
    last = U.plain(fr[-1])
    check("footer 显示上下文字符数与百分比",
          "112.5K" in last and "17%" in last, last)
    st.sidebar = True
    st.sidebar_data = {}
    fr = T.render_frame(st, 100, 30)
    plain = "\n".join(U.plain(ln) for ln in fr)
    check("侧栏 Context 显示上下文占用", "112.5K" in plain and "上下文" in plain)
    check("不再显示累计 token", "tok" not in last, last)


def t15_connect_status():
    print("\n[T15] composer 状态：正在连接后端 / 未连接后端")
    st = T.build_mock("chat")
    st.connecting = True
    plain = "\n".join(U.plain(ln) for ln in T.render_frame(st, 100, 30))
    check("连接中状态可见", "正在连接后端" in plain, plain[-300:])
    st.connecting = False
    st.connected = False
    plain = "\n".join(U.plain(ln) for ln in T.render_frame(st, 100, 30))
    check("未连接提示可见", "未连接后端" in plain and "ctrl+x r" in plain,
          plain[-300:])


def t13_alignment():
    print("\n[T13] 布局规范：竖轨贴框 / 缩进统一 / 光标与文字同列")
    st = T.build_mock("chat")
    st.composer = "abc"
    st.cur = 3
    fr = T.render_frame(st, 100, 30)
    plain = [U.plain(x) for x in fr]
    row, col = T.composer_cursor(st, 100, 30)
    line = plain[row - 1]
    rail = line.index("\u258c")
    text = line.index("abc")
    check("竖轨紧贴输入框（文字在竖轨后 2 列）", text - rail == 2, (rail, text))
    check("光标与文字同列（末尾）", col - 1 == text + 3, (col, text))
    check("光标行含输入文字", "abc" in line)
    uline0 = [x for x in plain if "把 README" in x][0]
    # [2026-11-08 C5] 用户消息首字符从竖轨「▌」改为角色图标「△」（tui_icons
    # BLOCK_ICONS["user"]）。同左缘/贴框两条断言仍逐列比对，只把标记换成事实源。
    user_mark = BI.BLOCK_ICONS["user"]
    status = [x for x in plain
              if "Build" in x and x.lstrip().startswith("\u258c")][0]
    check("composer 与消息同左缘", line.index("\u258c") == uline0.index(user_mark),
          (line.index("\u258c"), uline0.index(user_mark)))
    check("composer 状态行与消息同左缘",
          status.index("\u258c") == uline0.index(user_mark),
          (status.index("\u258c"), uline0.index(user_mark)))
    check("状态行同竖轨缩进", status.index("Build") - status.index("\u258c") == 2,
          status[:40])

    fr110 = T.render_frame(st, 110, 30)
    plain110 = [U.plain(x) for x in fr110]
    row110, _c110 = T.composer_cursor(st, 110, 30)
    line110 = plain110[row110 - 1]
    uline110 = [x for x in plain110 if "把 README" in x][0]
    check("110 列 composer 与消息同左缘",
          line110.index("\u258c") == uline110.index(user_mark),
          (line110.index("\u258c"), uline110.index(user_mark)))
    uline = [x for x in plain if "把 README" in x][0]
    check("用户消息竖轨贴框", uline.index("把 README") - uline.index(user_mark) == 2,
          uline[:40])
    th = [x for x in plain if "Thought" in x][0]
    check("思考头带图标（缩进 3）",
          th.startswith("   " + BI.BLOCK_ICONS["thinking"] + " + Thought"),
          repr(th[:20]))
    aidx = [x for x in plain if "看完了" in x][0]
    check("助手正文与 CLI 同款轨", aidx.startswith("▌ 看完了"), repr(aidx[:20]))
    tidx = [x for x in plain if "读取 README.md" in x][0]
    check("工具行缩进 3", tidx.startswith("   " + T.tool_icon("read_file")),
          repr(tidx[:20]))

    st2 = T.build_mock("welcome")
    st2.composer = "abc"
    st2.cur = 3
    fr2 = T.render_frame(st2, 100, 30)
    plain2 = [U.plain(x) for x in fr2]
    r2, c2 = T.composer_cursor(st2, 100, 30)
    l2 = plain2[r2 - 1]
    rail2 = l2.index("\u258c")
    t2 = l2.index("abc")
    check("首页竖轨贴输入框", t2 - rail2 == 2, (rail2, t2))
    check("首页光标与文字同列", c2 - 1 == t2 + 3, (c2, t2))
    box_w = min(100, max(32, int(100 * 0.72)))
    box_right = (100 - box_w) // 2 + box_w
    hint = [x for x in plain2 if "tab 补全" in x][0]
    check("首页快捷键行对齐输入框右缘",
          U.dw(hint.rstrip()) == box_right, (U.dw(hint.rstrip()), box_right))


def t16_streaming_hint():
    print("\n[T16] 生成中指示：composer 状态行提示 Esc 中断")
    st = T.build_mock("chat")
    st.streaming = True
    plain = "\n".join(U.plain(ln) for ln in T.render_frame(st, 100, 30))
    check("生成中提示可见", "生成中" in plain and "Esc" in plain, plain[-400:])
    st.streaming = False
    plain = "\n".join(U.plain(ln) for ln in T.render_frame(st, 100, 30))
    check("空闲时不显示生成中", "生成中" not in plain)


def t29_render_cache():
    print("\n[T29] 渲染缓存：命中一致 / 内容变化重排")
    st = T.build_mock("chat")
    l1, _o1 = T.conversation_lines_map(st, 100)
    n1 = len(st._line_cache)
    l2, _o2 = T.conversation_lines_map(st, 100)
    check("缓存命中行一致", l1 == l2 and len(st._line_cache) == n1,
          (len(st._line_cache), n1))
    st.msgs[-1].text += " 追加速度"
    l3, _o3 = T.conversation_lines_map(st, 100)
    check("内容变化会重排", any("追加速度" in U.plain(x) for x in l3))
    st.show_thinking = True
    l4, _o4 = T.conversation_lines_map(st, 100)
    check("全局展开会重排", l4 != l2)


def t30_color_roles():
    """[2026-11-07 新增] 语义颜色层：降级、无色、主题替换、默认逐字节等价。"""
    print("\n[T30] 语义颜色层：能力降级 / 主题替换 / 默认等价")
    E = R.resolve_level
    check("NO_COLOR 优先于显式彩色",
          E(env={"NO_COLOR": "1", "XLLY_CLI_COLOR": "truecolor"},
            is_tty=True) == "none")
    check("TERM=dumb 自动无色",
          E(env={"TERM": "dumb"}, is_tty=True) == "none")
    check("非 TTY 自动无色", E(env={}, is_tty=False) == "none")
    check("显式 16 色档生效",
          E(env={"XLLY_CLI_COLOR": "16"}, is_tty=False) == "16")
    check("显式真彩色档生效",
          E(env={"XLLY_CLI_COLOR": "truecolor"}, is_tty=False) == "truecolor")
    check("TERM=linux 落 16 色",
          E(env={"TERM": "linux"}, is_tty=True) == "16")

    old = os.environ.get("XLLY_CLI_COLOR")
    try:
        for lv in ("truecolor", "256", "16"):
            os.environ["XLLY_CLI_COLOR"] = lv
            check("默认主题与 ui_spec 逐字节一致(%s)" % lv,
                  R.paint("x", "error") == U.paint("x", "error")
                  and R.paint("7", "code.lineno") == U.paint("7", "code.num"))
            check("语义角色有前景序列(%s)" % lv,
                  bool(R._fg_seq("error")) and bool(R._fg_seq("success")))
            check("选中背景有序列(%s)" % lv, bool(R.bg_seq("selection")))
        os.environ["XLLY_CLI_COLOR"] = "none"
        check("无色档不输出任何转义",
              R._fg_seq("error") == "" and R.bg_seq("selection") == ""
              and R.paint("x", "error") == "x")
        os.environ["XLLY_CLI_COLOR"] = "truecolor"
        R.set_theme({"fg": {"error": {"rgb": (1, 2, 3), "ansi16": "31"}}})
        check("主题可整体替换到自定义 RGB",
              R._fg_seq("error") == "\x1b[38;2;1;2;3m", repr(R._fg_seq("error")))
        R.set_theme(None)
        check("恢复默认主题后与 ui_spec 一致",
              R._fg_seq("error") == U.fg("error", "truecolor"))
    finally:
        R.set_theme(None)
        if old is None:
            os.environ.pop("XLLY_CLI_COLOR", None)
        else:
            os.environ["XLLY_CLI_COLOR"] = old


if __name__ == "__main__":
    t1_geometry()
    t2_states()
    t3_dialog_border()
    t4_extreme()
    t5_composer_multiline()
    t6_sidebar()
    t8_scroll_and_dialog()
    t9_opencode_details()
    t10_dialog_opencode()
    t11_placeholder_footer()
    t12_shell()
    t13_alignment()
    t14_context_footer()
    t15_connect_status()
    t16_streaming_hint()
    t29_render_cache()
    t30_color_roles()

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("TUI v2 渲染核心测试全部通过")
    sys.exit(0)
