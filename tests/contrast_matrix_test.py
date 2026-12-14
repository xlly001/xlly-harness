# -*- coding: utf-8 -*-
"""TUI 对比度矩阵常驻测试（L02）。

目标
----
把散落在人工报告（``outputs/sel-invariant/report.md`` §3.3）里的对比度数据收敛成
一条可执行断言：枚举 ``ui_spec.ROLES`` 的**全部** 64 个角色，对 3 套主题 × 4 种底
计算 WCAG 对比度，按角色分类给出下限，并打印可逐行分诊的矩阵。

取色口径（复用现有出口，不造第二套）
------------------------------------
* 主题：
  - ``dark`` / ``light`` 走 ``ui_spec.set_theme()``（用户默认路径
    ``XLLY_TUI_BIND_COLOR=0``，基表字面量）；
  - ``high-contrast`` 在 ``ui_spec`` 里没有基表，走
    ``tui_render_bind.bind_theme()``（当前唯一可达路径），测量期间临时置
    ``XLLY_TUI_BIND_COLOR=1``。该路径 64 角色经 ``LEGACY_FG_MAP`` 塌陷到 11 个
    语义色，矩阵里会出现同值行——这是被测路径的真实形态，不做去重。
* 前景：``ui_spec.role_spec(role)[0]``。
* 底（4 种）：
  - canvas / surface：``ui_spec.role_spec(name, bg=True)[0]``；
  - 拖选底（drag-sel）：``tui_frame._pick_sel_bg(全部角色前景, ∅, "truecolor")``，
    即 ``apply_selection`` 真实使用的选底器，在「整屏全部角色同时被选中」这一
    最坏场景下选出的底。单行选区可能选到别的候选，本值只作全局下界。
  - 聚焦底（focus）：``ui_spec.focus_bg_params([role_spec(role)], "truecolor")``
    经 ``tui_frame._code_rgb()`` 转 RGB，即 ``tui_roles.focus`` 的取底逻辑。它是
    **逐角色**的（灰底池按前景亮度挑），同主题不同行的聚焦底可能不同。
* 对比度：``ui_spec.contrast(fg, bg)``，WCAG 2.x。

分类与下限（与 ``outputs/sel-invariant/analyze.py`` 同一把尺子）
----------------------------------------------------------------
* 正文类 ``body``：55 个角色，四种底任意一个 ≥ 4.5；
* 次要文字 ``secondary``：7 个（text.faint / code.num / code.num.key /
  code.sep / think.edge / rail / bullet），任意底 ≥ 3.0；
* 纯装饰分隔线 ``decor``：2 个（table.border / hud.line），不设下限，
  但矩阵照常列出实际值与余量——不因为是装饰就删数。

角色必须显式登记在三个集合之一；新增角色若未分类，``test_every_role_classified``
会点名报错，**不会**默认归入 secondary / body。

当前基线（2026-11-10 工作树实测：首次测量 HEAD 08fb6de，第三轮收口复核
HEAD d1700a5，167 条名单逐项一致、未漂移；branch release/0.44.5。
并行改造期色值仍在漂移，合入后必须复算，漂移按名单逐项核对，不许只改条数）
---------------------------------------------------------------------------
严格按分类下限统计的违例条数（**由名单派生，不是独立登记的数字**）::

    theme            canvas  surface     sel   focus(sec 3.0)  focus(body 4.5)
    dark                  0        4       7                0               30
    light                23       15      28                0               38
    high-contrast         0        0       0                0                0

【变更 2026-11-10 §29】HC 列从 ``surface 1 / sel 7 / focus(body) 30`` 归零，
两条路径合起来做的，不要再往下拆成两个数：①HC 焦点底改按正文 4.5 取
（``ui_spec._FOCUS_TARGET_HC``），池子从 ``#4D4D4D`` 退到 ``#2A2A2A``，
26 条亮色自然达标；②``tui_render_bind._HC_BASE_FIX`` 补 6 个正文色 +
2 个装饰色（都在 Y 0.121–0.282，只按黑底提亮的规则碰不到），清掉剩下 4 条
focus 与 sel/surface 的 8 条。改前登记的 ``HC sel 3`` / ``HC focus 18``
是 **c04d0792 的陈旧快照**：fixture 写成后 4e8792a6 把 ``_fg_table`` 换成
变换式，实测变成 30 条（+17 离开 5），此后一直没重写，所以 HEAD 本身是红的。

基线登记的是 ``BASELINE[(theme, ground)]`` 的**角色名元组**，身份 =
主题 + 底 + 角色名；条数一律 ``len()`` 派生。只记条数会漏掉「修好一个、
再坏一个」——总数不变，名单已换，所以 ``test_baseline_roster_matches_
measurement`` 逐项判等，漂移时把「新基线行」直接打进错误消息。

**focus 底一格一个阈值**：``BASELINE[(theme, "focus")]`` 只记 secondary
(>=3.0)，body(>=4.5) 全部交给 ``FOCUS_BODY_BASELINE[theme]``，两者角色名
交集必须为空（``test_focus_baseline_blocks_do_not_overlap``）。今天三主题
focus 的 secondary 全部达标，故混合表存空元组；空也照打
「focus/secondary 违例 0 条（3.0 下限全部达标）」，不静默省略。一张表混两种
阈值，将来 secondary 掉到 3.0 以下时那条会混进一张看不出属于哪个阈值的名单，
失败消息也只会说「名单不一致」——这个坑在别处拆过好几次，这里不再踩。

这 30/38/0 是**待偿还的债**（只许减少），不是签字标准，因此不与
``FOCUS_MIN_CONTRAST=3.0`` 合并在一条断言里：一掉就是失败的是 3.0，
只许减少的是 4.5，混在一起就分不清「债还了」还是「标准降了」。

棘轮分五层，各堵一个口子：

1. ``test_violation_counts_do_not_exceed_baseline``：条数上限（派生值；
   focus 底只数 secondary）；
2. ``test_baseline_roster_matches_measurement``：名单逐项判等，**变少也判红**
   并写明「你修好了 N 条，新基线应为 X」+ 可直接替换的 BASELINE 行；focus
   底的消息用 ``[块]`` 标出粘贴到 ``BASELINE`` 的 secondary 块；
3. ``test_expected_failure_registry_matches_names``：expectedFailure **按名单**
   判等（floor 非零格 + ``STATIC_EXPECTED_FAILURE_NAMES``），个数只作派生值
   打印——修好一条要删一条，换个用例顶替不了；
4. ``test_focus_body_debt_roster_equals_fixture``（判据）+
   ``test_focus_body_roster_matches_measurement``（报错文案）：focus 底正文
   4.5 这一列单独上闸。名单**不在本文件里手写**，而是落成机器生成的
   ``tests/fixtures/contrast_focus_body_debt.json``（身份 = ground + theme +
   role 三元组），本文件的 ``FOCUS_BODY_BASELINE`` 由它派生；判据是
   ``assertEqual(set(实测三元组), set(fixture))``，**不是「计数不增」**。
   为什么换掉计数：``N → N`` 挡不住「修好一个、再坏一个」，这正是本项目
   「纯计数基线必须换具名集合」那条不变量的原话。**没有单独的动态 floor
   是有意的**：三主题 4.5 违例都 ≥0，再挂一条 floor 只是把同一份债登记第二
   次，且 floor 只能判「有没有超」、判不出「名单被换掉」。
   重写 fixture 的唯一入口：``python tests/contrast_matrix_test.py
   --write-focus-debt``（读实测写出，不手改）。**没有「不适用」张冠李戴**：
   body 角色在 focus 底是**真会画**的（``tui_roles.focus`` @09b8bfe0:300 的
   ``specs`` 由 ``_fg_specs_from_text`` 从已上色行里扫出任意前景，
   ``command_palette.py:477`` / ``tui_supervisor.py:440`` 两处调用点都走它），
   取池目标只有 ``ui_spec.FOCUS_MIN_CONTRAST=3.0``（@09b8bfe0:564），
   所以落在 3.0–4.5 之间是必然结果，属欠账。
5. ``test_injected_new_focus_body_role_is_caught_by_name``：往 snap 注入一个
   focus 底 4.5 不达标、**不在名单里**的新角色，断言它走「新增 N 条」分支并
   被点名——名单判等只对已知角色有约束，这一层专门防「新角色无感」。空基线
   也照样判「新增」，不会因为基线是 ``()`` 就静默通过。

### expectedFailure 10 → 7 的性质（读法声明，别误读成本轮修了 3 个 bug）

拆表前 focus floor 三格（dark/light/HC）是 ``expectedFailure``，拆表后转正，
登记数从 10 降到 7。**这不是「修好了 3 个债」**：那 3 条从一开始就是**假红**
——混合表把 body 4.5 的违例也算进 focus floor，而 focus floor 该管的只有
secondary 3.0。secondary 在 focus 底三主题全部达标（64/64），所以这 3 条
告警从头到尾没有对应的真实缺陷。性质是「口径混用造成的假告警消失」，4.5 的
债一分没还：拆表当时 ``FOCUS_BODY_BASELINE`` 仍是 dark 30 / light 38 / HC 18。
（【变更 2026-11-10 §29】HC 那 18 条是陈旧登记，实测 30；现已全部还清，
见上方表格脚注。dark 30 / light 38 未动。）

某格 0 条时对应严格断言是普通测试，>0 条时用 ``expectedFailure`` 显式登记
（与 ``tests/tui_selection_invariant_test.py::SelectionContrastPolicyTest`` 同法）。
违例清空后 ``expectedFailure`` 会变 "unexpected success" 判红，逼迫把该格基线
改成空元组、把断言转正——不会静默放宽。

本测试当前测出的已知缺陷（2026-11-10 工作树实测，不是测试误报）
----------------------------------------------------------------
下列数字是**用户能直接看到的坏文本 / 坏焦点**，不是「基线这么记着就行」。
收口时要么改色值、要么改分类，逐项处理：

1. **light 主题浅底正文可读性缺陷 —— 23 条违例（非误报）**
   ``light / canvas``（底 = ``#E6EBF2``）有 23 条低于分类下限：

   * 22 个 **body** 角色 < 4.5，实测 2.882–4.434：
     ``block.assistant 2.882``、``tool.read 2.897``、``tool.env 2.908``、
     ``block.plan 2.922``、``code.js 3.096``、``code.shell 3.109``、
     ``diff.add 3.333``、``tool.cmd 3.427``、``ok 3.447``、
     ``tool.agent 3.464``、``warn 3.488``、``block.warn 3.488``、
     ``block.meta 3.565``、``mode.build 3.666``、``tool.render 3.988``、
     ``inline.code 4.090``、``user 4.283``、``block.user 4.283``、
     ``tool.write 4.307``、``quote 4.379``、``accent 4.427``、
     ``magic 4.434``
   * 1 个 **secondary** 角色 ``rail 2.882`` < 3.0。

   即「23 个 body」的说法不精确：是 **22 个 body + 1 个 secondary**。
   ``ok`` / ``tool.read`` / ``code.shell`` / ``warn`` 都在这份名单里；用户
   天天看 TUI，这不是「观感偏淡」，是正文勉强能读。``test_floor_light_canvas``
   会把上面这份名单逐行打印（角色名 + 分类 + 实际值 + 余量）。

2. **focus 底面只有一半能承载正文 —— focus 通过 ≠ focus 合格**
   ``ui_spec.FOCUS_MIN_CONTRAST = 3.0`` 是**焦点可辨识**的下限，不是正文
   下限。实测逐角色 focus 底对 3.0 的达标是 **64/64（三主题全达标）**，
   是 ``focus_bg_params`` 逐角色取底构造性满足的；但拿正文下限 4.5 去量
   focus 底：**dark 30 条 / light 38 条不达标**（分角色计达标数 = dark 34/64、
   light 26/64；只看 body 则 dark 25/55、light 17/55）。

   【变更 2026-11-10 §29】HC 这一列已归零：HC 的焦点底不再用 3.0，而是
   ``ui_spec._FOCUS_TARGET_HC = 4.5``（焦点块在 HC 是正文承载面）。**这不是
   「把 3.0 调低」也不是「把 4.5 放宽」**：3.0 仍是全局常量、三主题的
   焦点可辨识达标仍是 64/64，只是 HC 取底时多要一档；其余主题一字未动。

   口径澄清：30/38 是 **4.5 正文违例**，**不是**「3.0 被近一半角色
   违反」。把两个下限混为一谈会得出「该下调 3.0」的错误结论。3.0 不许下调：
   ``test_focus_min_contrast_not_downgraded`` 判红并点名「下调常量须中央签字」。

3. **high-contrast 没有 ``ui_spec`` 基表 —— 64 角色塌陷到 11 色**
   【已修复 4e8792a6：``_fg_table`` 改走 §26.4 变换式，HC 绑定后 65 角色
   58 唯一色，不再经 ``LEGACY_FG_MAP`` 塌到 11 色。以下为当时记录，保留存档。】

   HC 只能走 ``tui_render_bind.bind_theme()``，64 角色经 ``LEGACY_FG_MAP``
   映射到 11 个语义色，于是 focus 底出现 18 条正文不达标。这是「HC 缺基表」
   的量化后果，不是洁癖。**验收判据必须带完整口径**：
   补表后重跑本矩阵，``HC focus 底 body≥4.5 违例数 < 18（当前 18）``，
   且 ``HC focus 底 FOCUS_MIN_CONTRAST=3.0 达标仍为 64/64``。
   两条同时成立才算补表成功：如果 4.5 降了、3.0 却掉到 64/64 以下，
   **算失败**（``FOCUS_MIN_CONTRAST`` 是签字常量，不得用牺牲焦点可辨识度
   换取正文改善）。若 4.5 不降，说明问题不在色表，而在
   ``focus_bg_params`` 的逐角色取池（``_focus_pool_order()`` 对 HC 恒先深池），
   要改的是取池逻辑。注意 4.5 这一列已由 ``FOCUS_BODY_BASELINE`` 上闸：
   补表成功 = 该名单条数下降（测试会要求同步更新基线行），不是只看到
   面板数字变小。

   【变更 2026-11-10 §29】收口读数：HC focus body **0**、HC focus 3.0 达标
   **64/64**，两条判据同时成立。做法不是「补满一张表」而是「先让取池目标
   说真话，再补取池碰不到的 8 个基色」——全量提亮会把 256 档唯一槽从 45
   打到 35，细节与逐色理由见 §29 与 ``_HC_BASE_FIX`` 注。

4. **``tui_render_bind`` 对未知主题静默回落 dark**
   ``palette_theme("未知") -> "dark"``、``bind_theme("未知") -> theme='dark'``；
   用 ``expectedFailure`` 登记（见 ``test_unknown_theme_does_not_silently_fall_back``）。

5. **focus.marker 兜不住 —— 三主题显式写 ``()``**
   §28.1.6 要求 marker 用独立角色 ``focus.marker`` 取色，但该角色至今没有
   登记进 ``ui_spec.ROLES``（代价第 4 条未落地），取不到 marker 前景，因此
   dark / light / high-contrast 实测都是「兜不住」，``MARKER_ENABLED`` 三个
   键均为 ``()``。这是**未实现**，不是「实测合格」：
   ``test_focus_marker_enabled_themes_match_measurement`` 打印
   「主题 × marker 前景 × 落在哪种底」的实测表并判等；角色落地后必须按
   ``contrast(marker, 每个角色的 focus 底) >= 3.0`` 逐角色重填，兜不住的主题
   仍写 ``()``，不许放宽下限。**空集合的读法是「角色还没有」，不是「角色没
   问题」**；存在性由 ``MARKER_ROLE_REGISTRY`` +
   ``test_focus_marker_role_existence_matches_registry`` 单独看守，防止角色
   改名后探测集为空、名单仍 ``()``、守卫永远判绿却不再覆盖任何真实角色。

输出口径：默认 ``--matrix`` **只打违例**（逐格逐名，空格不占行），收口时一屏
可看完哪几条红了；全量 64 角色 × 4 底矩阵走 ``--all``（含 decor 的实际值，
不因为是装饰就删数）。用例失败时该主题的整张矩阵仍会打印一次，保证可分诊。
默认视图的行数由 ``MATRIX_LINE_LIMIT = 100`` 上闸
（``test_default_matrix_view_stays_compact``）：涨破就削明细、把细节留给
``--all``，不许靠调高上限把全量视图悄悄搬回默认。

选区可见度（C6）与输入集合
----------------------------
本测试的输入集合是「64 个角色前景同时被选中，禁选原背景为空集」::

    _pick_sel_bg(64 角色前景, ∅) -> dark 1.535 / light 1.082 / high-contrast 1.679

``contrast(拖选底, canvas)``。判据地板 1.05 **是今天的地板，不是终值**，可上抬；
light 只剩 0.032 余量。

历史 C6 校准（``outputs/sel-invariant/report.md`` §3.3 的 1.54 / 2.27）取的是
**单字段**输入，集合与本测试不同，两个值**不可跨比**。报告里必须带输入集合。

空集入参的语义（``tui_frame._pick_sel_bg`` 第一参 ``fgs`` 为空时短路成
``text`` 默认前景）::

    score(∅) == score({text})            # 实测同值：空集不是最坏场景
    score(64 角色全集) < score(∅)        # 全集才是最坏场景

本测试传的是 64 全集；``∅`` 是第二参 ``bgs``（「没有需要避开的原背景」），
不触发短路，因此 C6 的 1.082 仍是最坏场景下的值。这条由
``test_empty_selection_set_is_short_circuited`` 常驻验证。

两件必须抓的事
--------------
1. 未知主题不得静默回退到 dark：``ui_spec.set_theme`` / ``tui_palette.palette``
   对未知名抛异常（普通断言）；真正会静默回落的是
   ``tui_render_bind.palette_theme(未知) -> "dark"`` 与 ``bind_theme(未知)``
   返回 ``theme='dark'``，用 ``expectedFailure`` 登记并打印实测返回值，
   修好后自动判 "unexpected success"。
2. 分类缺失必须点名：见 ``test_every_role_classified``。

运行（纯标准库）::

    cd xlly-harness
    python -m unittest tests.contrast_matrix_test -v
    python tests/contrast_matrix_test.py --matrix     # 只打印违例（默认）
    python tests/contrast_matrix_test.py --all        # 全量矩阵（64×4×3）
"""
import atexit
import ast
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import textwrap
import unittest

# 先钉私有数据根与颜色档位，再导入被测模块（档位在 import 期缓存）。
# 强制赋值而非 setdefault：外部已设 XLLY_DATA 时 setdefault 会污染共享根。
_MATRIX_DATA = tempfile.mkdtemp(prefix="xlly-contrast-matrix-")
atexit.register(shutil.rmtree, _MATRIX_DATA, True)
os.environ["XLLY_DATA"] = _MATRIX_DATA
os.environ["XLLY_CLI_COLOR"] = "truecolor"
os.environ.pop("NO_COLOR", None)
os.environ.pop("XLLY_CLI_NO_COLOR", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_frame as F  # noqa: E402
from xlly_harness.cli import tui_palette as P  # noqa: E402
from xlly_harness.cli import tui_render_bind as BIND  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

THEMES = ("dark", "light", "high-contrast")
GROUNDS = ("canvas", "surface", "sel", "focus")
GROUND_LABELS = {"canvas": "canvas", "surface": "surface",
                 "sel": "drag-sel", "focus": "focus"}

FLOOR_BODY = 4.5
FLOOR_SECONDARY = 3.0
#: ``on_solid`` 与 body 同一个 4.5 地板，但**测量底不同**：只对声明的配对底测量，
#: 不参与四个通用底。计数也单独列，不并进 body/secondary 的分母。
FLOORS = {"body": FLOOR_BODY, "secondary": FLOOR_SECONDARY, "decor": None,
          "on_solid": FLOOR_BODY}

#: 选区可见度下限——今天的地板，不是终值（可上抬）。
SEL_VISIBILITY_FLOOR = 1.05

#: focus 下限的目标值。常量可以改，但改到 3.0 以下必须中央签字
#: （``test_focus_min_contrast_not_downgraded`` 判红点名）。
FOCUS_TARGET = 3.0

#: ``--matrix`` 默认视图的行数上限。默认视图的承诺是「只打违例、一屏可看完」，
#: 不是「比 --all 少一点」；涨破 100 行就等于把全量视图悄悄搬回默认。
MATRIX_LINE_LIMIT = 100

#: C6-2 非颜色提示的独立取色角色。§28.1.6 要求 marker 不复用行内前景，
#: 而 ``ui_spec`` 至今**没有**这个角色（代价第 4 条未落地），所以取不到色。
MARKER_ROLE = "focus.marker"
MARKER_MIN_CONTRAST = 3.0

#: 逐主题「能兜住 marker」的角色名单。今天 ``focus.marker`` 角色未登记，
#: 三个主题都取不到前景 → 显式空元组（**不是漏写**）。将来角色落地后，
#: 本表必须按实测重填；``test_focus_marker_enabled_themes_match_measurement``
#: 判等，填错或忘记更新都会红。
MARKER_ENABLED = {
    "dark": (),
    "light": (),
    "high-contrast": (),
}

#: ``focus.marker`` 的**存在性**登记。空名单的正确含义是「这个角色还没有」，
#: **不是**「这个角色没问题」。只比名单时，角色若被改名（如 ``focus.caret``），
#: 探测集为空 → 达标 0/64 → ``enabled`` 仍是 () → 与登记相等判绿，守卫会
#: 永久绿下去却不再覆盖任何真实角色。故存在性单独登记：
#: ``implemented=False`` = 角色尚未进 ``ui_spec.ROLES``；角色落地或改名后
#: 必须回来改这里，并重填 ``MARKER_ENABLED``（改名由同族角色探测判红）。
#: 注意改名探测只覆盖「含 marker」「以 focus. 开头」两种命名；其余改名本表
#: 不保证发现，``checked_at`` 必须随每次角色集合变更重跑更新（人工复核）。
MARKER_ROLE_REGISTRY = {
    "role": MARKER_ROLE,
    "implemented": False,
    "checked_at": "2026-11-10",
}

# ── expectedFailure 必须分组，且**有欠账就不许 rc=0**（2026-11-10 立）──────
# ``expectedFailure`` 只许两种用途，没有第三种：
#   1. **不适用**——测量对象本身不存在（配对底没定义、该主题下根本不参与渲染）；
#   2. **缺陷**——行为该成立而现在不成立，必须带可判定的 ``remove_when``。
# 按这把尺子，本文件当前的登记**全部**是第 2 类，第 1 类 0 条：
#   A 组 ``BASELINE`` 6 格：正文地板「在任何主题下都要读得出来」，
#      不存在「这个主题下正文不必可读」的设计 —— 低于地板就是缺陷，只是先记账。
#   B 组本次登记 2 条：HC 胶囊塌成 dfg 的 2.37:1、未知主题静默回落 dark。
# 「不适用」那批（``on_solid`` × 四个通用底 = ``None``）**不是** expectedFailure：
# 它们不生成用例，由 ``test_on_solid_not_in_general_matrix`` 一条覆盖，输出里
# 单列 ``on_solid/not_applicable=N``。谁把它们写进登记名单，
# ``test_expected_failure_groups_are_disjoint`` 判红 —— 那等于给「不该测」
# 发一张和「测不过」一样的证。
#
# 为什么 A ∪ B 都要进 meta 断言：``expectedFailure`` 让 suite 回 ``rc=0``，
# 而门禁第三向「回绿 → 判红并迁出」只认 rc。一个揣着 8 笔欠账却自称回绿的
# 测试，会被顺着推进 QUICK 永远绿着 —— 那是把白名单本身当成已修。
# A 与 B 的差别只在**来源**（历史基线 vs 本次登记），不在性质，对 rc 的效果一样。
#
# 组 B：名字 → 现象 / 来源 / 删除条件，三个字段都不许省。
_STATIC_DEFECTS = {
    "test_unknown_theme_does_not_silently_fall_back": {
        "observed": "palette_theme('__no_such_theme__') -> 'dark'；"
                    "bind_theme 之后 theme_name() 也写成 'dark'（实测 HEAD 08fb6de）",
        "origin": "本次登记（2026-11-10 本线补的守卫；缺陷本身早于本轮）",
        "remove_when": "tui_render_bind 不再把未知主题静默解析成 dark"
                       "（palette_theme 抛错或返回原名）后，本条必须回绿并移出名单。",
    },
    # 2026-11-10 新增 on_solid 分类时实测发现的真实缺陷（不是分类绕过）。
    "test_on_solid_contrast_floor_high_contrast": {
        "observed": "HC 下 sel.solid.text=(93,118,152) 压 sel.solid=(232,149,90)"
                    " = 1.968:1 < 4.50（胶囊实底与胶囊字各自继承背景/正文基表，"
                    "两者不配对；旧记的 2.37 是 4e8792a6 前 LEGACY 路径的读数，"
                    "同一缺陷、数值随路径变）",
        "origin": "本次登记（2026-11-10 新增 on_solid 分类时实测发现；缺陷本身早于本轮）",
        "remove_when": "sel.solid / sel.solid.text **成对单独定色**（不再分别继承"
                       "背景基表与正文基表）、该对比度 >= 4.5 后回绿移出。与 HC 基表"
                       "无关：`_HC_BASE_FIX` 的 8 个键都不含 sel.solid.*，清空整张表"
                       "它照样 1.968——不要按「基表落地」判这一条。",
    },
}


def floor_defect_entries():
    """组 A：``BASELINE`` 非零格 —— 同一把尺子，也全是缺陷，不是「不适用」。

    现象读数（哪一对底、几条、地板多少）与来源都从数据派生，不另抄一份数字。
    """
    out = {}
    for (theme, ground), roles in BASELINE.items():
        if not roles:
            continue
        out["test_floor_%s_%s" % (_name_of(theme), ground)] = {
            "observed": "%s/%s 底 %d 条低于地板（body>=4.5、secondary>=3.0）：%s"
                        % (theme, GROUND_LABELS[ground], len(roles),
                           ", ".join(roles)),
            "origin": "历史遗留（早于本轮的既有基线，不是本次引入）",
            "remove_when": "%s/%s 底这 %d 条全部达标后，本条必须回绿并移出 BASELINE。"
                           % (theme, GROUND_LABELS[ground], len(roles)),
        }
    return out


def defect_registrations():
    """全部「缺陷」登记 = 组 A ∪ 组 B（「不适用」不在内，也不该在内）。"""
    out = floor_defect_entries()
    out.update(_STATIC_DEFECTS)
    return out


def focus_body_debt_entries():
    """组 C：focus 底 body>=4.5 的 68 条欠账，**按 fixture 具名清单**导出。

    为什么不给每条各写一个 ``remove_when``（中央裁定原话）：那会变成几十行
    没人维护的文本，很快退化成噪声。这张清单的身份已经足够精确——
    (ground, theme, role) 三元组 + fixture 里的 floor / origin / remove_when
    三条元信息，少了「逐条条件」但不丢「可判定性」：清空或改动任何一条，
    ``test_focus_body_debt_roster_equals_fixture`` 立刻红。

    本函数只为 meta 服务：把「这笔欠账存在、共 N 条」变成 rc≠0 的一部分，
    不给每条编造逐条判定条件。
    """
    data = _load_focus_debt_fixture()
    measured = {}
    for theme in THEMES:
        for role, value in _focus_body_violations(_snap(theme)):
            measured[(theme, role)] = value
    out = {}
    for ground, theme, role in data["entries"]:
        value = measured.get((theme, role))
        out["%s/%s/%s" % (ground, theme, role)] = {
            "observed": ("%.2f:1 < %.2f" % (value, float(data["floor"]))
                         if value is not None
                         else "实测已达标（fixture 尚未重写）"),
            "origin": data["origin"],
            "remove_when": data["remove_when"],
        }
    return out


#: 兼容旧名：调用点与外部引用只认这个派生元组；改名单只改 ``_STATIC_DEFECTS``。
STATIC_EXPECTED_FAILURE_NAMES = tuple(_STATIC_DEFECTS)

# ── 分类（显式全量登记；新增角色不登记就会被点名）──────────────────
BODY_ROLES = (
    "text", "text.strong", "text.dim", "sel.text", "user", "think.text",
    "accent", "info", "ok", "warn", "error", "magic",
    "heading1", "heading2", "heading3", "heading4",
    "inline.code", "link", "quote", "table.header",
    "code.python", "code.shell", "code.js", "code.data", "code.web",
    "code.default",
    "tool.cmd", "tool.read", "tool.write", "tool.net", "tool.env",
    "tool.phone", "tool.memory", "tool.config", "tool.agent", "tool.render",
    "block.user", "block.assistant", "block.thinking", "block.tool",
    "block.result", "block.notice", "block.warn", "block.error",
    "block.meta", "block.plan", "block.approval",
    "diff.add", "diff.del",
    "mode.build", "mode.plan", "mode.goal", "mode.chat",
    "hud.key", "hud.val",
)
SECONDARY_ROLES = (
    "text.faint", "code.num", "code.num.key", "code.sep", "think.edge",
    "rail", "bullet",
)
DECOR_ROLES = ("table.border", "hud.line")

#: 只压在「实底胶囊」上的前景角色：**不参与**四底通用矩阵。
#: 语义归属 ``on_solid``——它不是正文（在 canvas / surface 上不可读：暗色
#: 1.20:1 / 1.00:1），也不是次要文字（同样的值），更不是装饰（「Esc」「复制」
#: 是可读正文）。它的可读性只在**声明的那一只实底**上有意义。
ON_SOLID_ROLES = ("sel.solid.text",)

#: ``on_solid`` 角色 → 唯一合法配对底。缺项判红（不许「默认不测」），
#: 反向多出非 on_solid 角色也判红，配对底必须是 ``U.BG_ROLES`` 成员且不得
#: 是四个通用底之一（见 ``test_paired_ground_is_bg_role_and_not_general``）。
#:
#: **豁免的语义前提（不是「不加这条就红」）**：``sel.solid.text`` 在渲染层
#: 只由两个调用点画在 ``sel.solid`` 上——``tui_text.py::esc_chip`` 与
#: ``tui_msgview.py::_paint_copy_pill``，两处都写 ``bg="sel.solid"``。
#: ``test_on_solid_call_sites_are_the_pairing_guarantee`` 用 AST 钉住这一点：
#: 将来若有人把这前景画到别的底上，那条断言先红 → 本条豁免失效，必须
#: **先删豁免、再补断言**，不许把「不适用」当成「通过」。
PAIRED_GROUND = {"sel.solid.text": "sel.solid"}

CATEGORY = {}
for _name in BODY_ROLES:
    CATEGORY[_name] = "body"
for _name in SECONDARY_ROLES:
    CATEGORY[_name] = "secondary"
for _name in DECOR_ROLES:
    CATEGORY[_name] = "decor"
for _name in ON_SOLID_ROLES:
    CATEGORY[_name] = "on_solid"

if len(CATEGORY) != (len(BODY_ROLES) + len(SECONDARY_ROLES) + len(DECOR_ROLES)
                     + len(ON_SOLID_ROLES)):
    _dup = sorted(n for n in CATEGORY
                  if (BODY_ROLES + SECONDARY_ROLES + DECOR_ROLES
                      + ON_SOLID_ROLES).count(n) > 1)
    raise RuntimeError("角色分类重复登记：%r" % _dup)

#: 严格分类下限下的违例**名单**（身份 = 主题 + 底 + 角色名），只许删不许换。
#: 计数一律由 ``len()`` 派生：修好一个、再坏一个，条数不变但名单会变，判红。
#: 改这张表的唯一合法动作 = 按 ``test_baseline_roster_matches_measurement``
#: 打印的「新基线应为」原样替换。
#: **focus 底只有一个阈值**：这张表只记 secondary(>=3.0)，body(>=4.5) 在
#: ``FOCUS_BODY_BASELINE``。今天三主题 focus 的 secondary 全部达标，故存空元组
#: （空也要出声，不静默省略）。
BASELINE = {
    ("dark", "canvas"): (),
    ("dark", "surface"): ("code.sep", "block.meta", "mode.chat", "hud.key",
                          ),
    ("dark", "sel"): ("code.num", "code.sep", "block.meta",
                      "diff.del", "mode.plan", "mode.chat", "hud.key",
                      ),
    ("dark", "focus"): (),
    ("light", "canvas"): ("rail", "user", "accent", "ok", "warn", "magic",
                          "inline.code", "quote", "code.shell", "code.js",
                          "tool.cmd", "tool.read", "tool.write", "tool.env",
                          "tool.agent", "tool.render", "block.user",
                          "block.assistant", "block.warn", "block.meta",
                          "block.plan", "diff.add", "mode.build",
                          ),
    ("light", "surface"): ("ok", "warn", "code.shell", "code.js", "tool.cmd",
                           "tool.read", "tool.env", "tool.agent",
                           "tool.render", "block.assistant", "block.warn",
                           "block.meta", "block.plan", "diff.add",
                           "mode.build",
                           ),
    ("light", "sel"): ("rail", "user", "accent", "ok", "warn", "error",
                       "magic", "heading1", "inline.code", "quote",
                       "table.header", "code.shell", "code.js", "tool.cmd",
                       "tool.read", "tool.write", "tool.env", "tool.agent",
                       "tool.render", "block.user", "block.assistant",
                       "block.tool", "block.warn", "block.error",
                       "block.meta", "block.plan", "diff.add", "mode.build",
                       ),
    ("light", "focus"): (),
    ("high-contrast", "canvas"): (),
    ("high-contrast", "surface"): (),
    # 【变更 2026-11-10 §29】原登记 ("error", "block.error", "diff.del") 是
    # c04d0792 的陈旧快照；HEAD 实测本就是 7 条（多出 code.num/code.sep/
    # block.meta/mode.plan/mode.chat/hud.key，两条 error 早已达标）。本笔
    # 补 6 正文色 + 2 装饰色后归零，故这一格与 surface 一样存空元组。
    ("high-contrast", "sel"): (),
    ("high-contrast", "focus"): (),
}

#: focus 底 **body>=4.5** 这一列的违例名单（身份 = "focus" + 主题 + 角色名）。
#: 只量正文下限，不含 secondary——focus 底一格一个阈值：secondary(3.0) 在
#: ``BASELINE[(theme, "focus")]``，body(4.5) 在本表，两张表角色名交集必须为空
#: （``test_focus_baseline_blocks_do_not_overlap``）。
#: **不再手写**：唯一事实源是 ``tests/fixtures/contrast_focus_body_debt.json``
#: （机器生成的 (ground, theme, role) 三元组），本表由它派生。改名单只有一条
#: 合法路径——``python tests/contrast_matrix_test.py --write-focus-debt`` 按实测
#: 重写 fixture；手改本文件或手改 JSON 都会被
#: ``test_focus_body_debt_roster_equals_fixture`` 的集合判等拦下（方向反了：
#: 判等只想让「实测变了」这件事可见，不想让人拿手写数字去迁就实测）。
_FOCUS_DEBT_FIXTURE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "fixtures", "contrast_focus_body_debt.json")

#: fixture 的三元组顺序与必填元信息。缺字段 = 这张债没有「来源」和「删除条件」，
#: 等于把欠账做成免检声明，所以读的时候一并校验。
_FOCUS_DEBT_IDENTITY = ("ground", "theme", "role")


def _load_focus_debt_fixture():
    """读 focus/body 欠账 fixture；缺失或结构不对一律抛错，不许静默当空表。"""
    if not os.path.exists(_FOCUS_DEBT_FIXTURE):
        raise AssertionError(
            "focus/body 欠账 fixture 不存在：%s\n"
            "    生成：python tests/contrast_matrix_test.py --write-focus-debt"
            % _FOCUS_DEBT_FIXTURE)
    with open(_FOCUS_DEBT_FIXTURE, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    identity = tuple(data.get("identity") or ())
    if identity != _FOCUS_DEBT_IDENTITY:
        raise AssertionError(
            "fixture identity 应为 %r，实际 %r"
            % (list(_FOCUS_DEBT_IDENTITY), list(identity)))
    for key in ("floor", "origin", "remove_when"):
        if data.get(key) in (None, ""):
            raise AssertionError(
                "fixture 缺 %r：欠账必须写明「下限 / 来源 / 删除条件」" % key)
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise AssertionError("fixture.entries 必须是三元组列表，实际 %r"
                             % type(entries).__name__)
    for item in entries:
        if not (isinstance(item, list) and len(item) == 3):
            raise AssertionError("fixture.entries 里出现非三元组项：%r" % (item,))
    return data


def _focus_debt_fixture_triples():
    """fixture 里的三元组集合（判据右侧）。"""
    return {tuple(item) for item in _load_focus_debt_fixture()["entries"]}


def _focus_body_baseline_from_fixture():
    """按主题把 fixture 拆成 ``{theme: (role, ...)}``，供既有文案函数复用。"""
    out = {theme: [] for theme in THEMES}
    for ground, theme, role in _load_focus_debt_fixture()["entries"]:
        if ground != "focus":
            raise AssertionError(
                "本 fixture 只收 focus 底：%r" % ((ground, theme, role),))
        if theme not in out:
            raise AssertionError("fixture 出现未登记主题：%r" % (theme,))
        out[theme].append(role)
    return {theme: tuple(sorted(roles)) for theme, roles in out.items()}


_FOCUS_BODY_BASELINE = None


def _focus_body_baseline():
    """``{theme: (role, ...)}``——focus/body 4.5 基线，**首次调用才读 fixture**。

    为什么懒加载：``--write-focus-debt`` 要在模块导入之后才有机会生成
    fixture；导入期就硬读会让「还没有 fixture」变成「连生成器都跑不起来」
    的死锁。缺文件时的报错仍由 ``_load_focus_debt_fixture`` 抛，不会静默当空表。
    """
    global _FOCUS_BODY_BASELINE
    if _FOCUS_BODY_BASELINE is None:
        _FOCUS_BODY_BASELINE = _focus_body_baseline_from_fixture()
    return _FOCUS_BODY_BASELINE

_SNAP = {}
_PRINTED_THEMES = set()


def _apply_theme(theme):
    """把取色状态切到指定主题；切不过去就判红（禁止静默回退）。

    **为什么 high-contrast 不走 ``U.set_theme``**：``ui_spec`` 只有 dark /
    light 两张基表，``set_theme("high-contrast")`` 直接抛 ``ValueError``
    （「未知主题 …」），HC 的唯一可达路径是 ``tui_render_bind.bind_theme()``。
    这是**两套主题入口**这个缺陷的现场 workaround，不是推荐写法：下一个人
    照抄就固化两套入口，所以此处必须写明理由；修好入口后这里应改回单一出口
    （该缺陷已单独登记，不与本矩阵混为一谈）。
    """
    if theme not in THEMES:
        raise AssertionError("未知主题 %r；只登记 %r" % (theme, THEMES))
    if theme == "high-contrast":
        os.environ["XLLY_TUI_BIND_COLOR"] = "1"
        BIND.bind_theme(theme)
    else:
        os.environ["XLLY_TUI_BIND_COLOR"] = "0"
        U.set_theme(theme)
    got = U.theme_name()
    if got != theme:
        raise AssertionError(
            "主题静默回退：请求 %r，实际取色状态是 %r"
            "（XLLY_TUI_BIND_COLOR=%r）" % (
                theme, got, os.environ.get("XLLY_TUI_BIND_COLOR")))
    return got


def _measure(theme):
    """按现有出口取齐该主题的四底与逐角色对比度。"""
    missing = [role for role in U.ROLES if role not in CATEGORY]
    if missing:
        # 漏分类必须在取数边界就炸，禁止默认归入 secondary/body 后静默降标。
        raise AssertionError(
            "角色未分类（禁止默认归入 secondary/body）：%r" % missing)
    _apply_theme(theme)
    canvas = U.role_spec("canvas", bg=True)[0]
    surface = U.role_spec("surface", bg=True)[0]

    fgs = {}
    for role in U.ROLES:
        spec = U.role_spec(role)
        fgs[role] = spec[0]

    sgr, sel_score, degraded = F._pick_sel_bg(
        set(fgs.values()), set(), "truecolor")
    sel_bg = F._code_rgb(sgr[2:-1])

    focus_bg_text = F._code_rgb(
        ";".join(U.focus_bg_params([U.role_spec("text")], "truecolor")))

    rows = []
    for role in U.ROLES:
        fg = fgs[role]
        cat = CATEGORY.get(role)
        if cat == "on_solid":
            paired = PAIRED_GROUND.get(role)
            if not paired:
                raise AssertionError(
                    "on_solid 角色未登记配对底（PAIRED_GROUND）：%r；"
                    "「有类无配对」等于把「不适用」当「通过」。" % role)
            paired_bg = U.role_spec(paired, bg=True)[0]
            rows.append({
                "role": role,
                "category": cat,
                "fg": fg,
                "focus_bg": None,
                "paired_ground": paired,
                "paired_bg": paired_bg,
                "paired_value": U.contrast(fg, paired_bg),
                # 四个通用底一律 None：报告显示「不适用」，不得显示「通过」。
                "values": {g: None for g in GROUNDS},
            })
            continue
        focus_bg = F._code_rgb(
            ";".join(U.focus_bg_params([U.role_spec(role)], "truecolor")))
        rows.append({
            "role": role,
            "category": cat,
            "fg": fg,
            "focus_bg": focus_bg,
            "values": {
                "canvas": U.contrast(fg, canvas),
                "surface": U.contrast(fg, surface),
                "sel": U.contrast(fg, sel_bg),
                "focus": U.contrast(fg, focus_bg),
            },
        })
    return {
        "theme": theme,
        "canvas": canvas,
        "surface": surface,
        "sel_bg": sel_bg,
        "sel_score": sel_score,
        "sel_degraded": degraded,
        "focus_bg_text": focus_bg_text,
        "focus_visibility": U.contrast(focus_bg_text, canvas),
        # focus 底的两个口径必须分开记：3.0 是焦点下限，4.5 是正文下限。
        "focus_meet_target": sum(
            1 for r in rows if r["values"]["focus"] is not None
            and r["values"]["focus"] + 1e-9 >= FOCUS_TARGET),
        "body_meet_body_floor": sum(
            1 for r in rows if r["category"] == "body"
            and r["values"]["focus"] + 1e-9 >= FLOOR_BODY),
        "own_floor_meet_on_focus": sum(
            1 for r in rows
            if r["category"] != "on_solid"
            and (FLOORS[r["category"]] is None
                 or r["values"]["focus"] + 1e-9 >= FLOORS[r["category"]])),
        "body_total": sum(1 for r in rows if r["category"] == "body"),
        "rows": rows,
    }


def _snap(theme):
    # 命中缓存也必须重新落位：聚焦底依赖当前主题的灰底池，不落位会量错。
    _apply_theme(theme)
    if theme not in _SNAP:
        _SNAP[theme] = _measure(theme)
    return _SNAP[theme]


def _cell(value, floor):
    if value is None:
        # on_solid：四个通用底「不适用」。**不是**「通过」——一个只在单只
        # 实底上量过的角色，不能出现在「全部通过」的观感里。
        return "       不适用"
    if floor is None:
        return "%.2f(--)" % value
    text = "%.2f(%+.2f)" % (value, value - floor)
    return ("*" + text) if value + 1e-9 < floor else (" " + text)


def _matrix_report(theme, snap):
    """整主题 × 全角色 × 四底矩阵：值 + 到分类下限的余量。"""
    lines = [
        "",
        "== contrast matrix  theme=%s ==" % theme,
        "   canvas=%s  surface=%s  drag-sel=%s  "
        "(pick score=%.2f degraded=%s)" % (
            snap["canvas"], snap["surface"], snap["sel_bg"],
            snap["sel_score"], snap["sel_degraded"]),
        "   floor: body=%s  secondary=%s  decor=none  "
        "(margin = value - floor, * = below floor)" % (
            FLOOR_BODY, FLOOR_SECONDARY),
        "   focus 列按角色分类下限判（body 4.5 / secondary 3.0）；"
        "focus 对 %.1f 达标 ≠ 正文合格" % FOCUS_TARGET,
        "   %-16s %-9s %14s %14s %14s %14s" % (
            "role", "category", "canvas", "surface", "drag-sel", "focus"),
    ]
    for row in snap["rows"]:
        cat = row["category"]
        floor = FLOORS.get(cat) if cat else None
        cells = [_cell(row["values"][g], floor) for g in GROUNDS]
        lines.append("   %-16s %-9s %14s %14s %14s %14s" % (
            row["role"], cat or "MISSING", cells[0], cells[1],
            cells[2], cells[3]))
    on_solid = [r for r in snap["rows"] if r["category"] == "on_solid"]
    if on_solid:
        lines.append(
            "   -- on_solid（只对配对底测量；四列为「不适用」，"
            "计数不并入 body/secondary 分母）--")
        for r in on_solid:
            lines.append("   %-16s on %-10s %s" % (
                r["role"], r["paired_ground"], _cell(r["paired_value"], FLOOR_BODY)))
    return "\n".join(lines)


def _violations(snap, ground):
    out = []
    for row in snap["rows"]:
        cat = row["category"]
        if cat == "on_solid":
            # 只在配对底上量；四个通用底对它不适用（值为 None，也不该有下限）。
            continue
        floor = FLOORS.get(cat) if cat else None
        if floor is None:  # decor：不设下限，但值仍在矩阵里列出
            continue
        value = row["values"][ground]
        if value + 1e-9 < floor:
            out.append((row["role"], cat, value, floor, value - floor))
    return out


def _on_solid_violations(snap):
    """``on_solid`` 角色对**配对底**的 4.5 违例（名单，单独统计）。"""
    out = []
    for row in snap["rows"]:
        if row["category"] != "on_solid":
            continue
        value = row["paired_value"]
        if value + 1e-9 < FLOOR_BODY:
            out.append((row["role"], row["paired_ground"], value,
                        FLOOR_BODY, value - FLOOR_BODY))
    return out


def _floor_violations(snap, ground):
    """某底上**归该底基表管**的违例（一格一个阈值，不许并）。

    focus 底拆成两张表：secondary(3.0) 记 ``BASELINE[(theme, "focus")]``，
    body(4.5) 记 ``FOCUS_BODY_BASELINE[theme]``。这里只返回前者，避免
    4.5 的条目混进一张看不出属于哪个阈值的名单。其余底仍是分类下限混合
    （body 4.5 / secondary 3.0），因为它们只有一张表。
    """
    if ground != "focus":
        return _violations(snap, ground)
    out = []
    for row in snap["rows"]:
        if row["category"] != "secondary":
            continue
        value = row["values"]["focus"]
        if value + 1e-9 < FLOOR_SECONDARY:
            out.append((row["role"], "secondary", value, FLOOR_SECONDARY,
                        value - FLOOR_SECONDARY))
    return out


def _expected_failure_names(cls):
    """类上被 ``expectedFailure`` 登记的方法名（含动态 setattr 的那些）。"""
    return sorted(
        name for name, attr in vars(cls).items()
        if getattr(attr, "__unittest_expecting_failure__", False))


def _focus_body_violations(snap):
    """focus 底 **body>=4.5** 违例：只量正文这一列，secondary 不在内。

    这是 ``_focus_report`` 里 "body>=4.5 on focus" 列的同一份名单，
    也是 ``FOCUS_BODY_BASELINE`` 的判等对象。

    保护分三层（**没有动态 floor 是有意的**）：

    1. 具名集合判等 ``test_focus_body_debt_roster_equals_fixture``
       （``assertEqual(set(实测三元组), set(fixture))``，不是计数不增）；
    2. 漂移方向文案 ``test_focus_body_roster_matches_measurement``
       （「修好一个又坏一个」也能报出来，并给出可粘贴的新基线行）；
    3. 注入对照 ``test_injected_new_focus_body_role_is_caught_by_name``
       （名单外的**新**角色也必须走「新增」分支被点名）。

    不挂 floor 用例：三主题 4.5 违例都 >0，floor 只会把同一份债登记第二次，
    且 floor 只能判「有没有超」，判不出名单被换掉；集合判等已覆盖它。
    """
    return [(row["role"], row["values"]["focus"]) for row in snap["rows"]
            if row["category"] == "body"
            and row["values"]["focus"] + 1e-9 < FLOOR_BODY]


def _focus_body_roster_messages(snaps):
    """对一组 ``snap`` 跑 4.5 名单判等，返回全部漂移消息（空 = 一致）。

    ``snaps`` 是 ``{theme: snap}`` 而不是现取的快照——这样注入对照可以把
    「多一个坏角色」的假快照喂进来，验证门禁本身会红，而不是只验证格式化。
    """
    grown, shrunk = [], []
    for theme, snap in snaps.items():
        got = {role for role, _ in _focus_body_violations(snap)}
        base = set(_focus_body_baseline()[theme])
        g, s = _roster_diff(theme, "focus", got, base,
                            _focus_body_literal,
                            "FOCUS_BODY_BASELINE body 块（4.5）")
        grown += g
        shrunk += s
    return grown + shrunk


def _roster_diff(theme, ground, got, base, literal, block):
    """名单漂移消息：新增 / 修好两个方向，措辞由多个棘轮共用。

    ``literal(theme, ground, roles)`` 负责把名单格式化成可直接粘贴的基线行；
    ``block`` 点明这一行该落进哪张表（focus 底 body 4.5 与 secondary 3.0
    是两张表，混不得）。修好方向必须把「你修好了 N 条，新基线应为 X」算好
    放进消息——否则下一个人看到红只会把基线改回旧值。
    """
    added = got - base
    fixed = base - got
    grown, shrunk = [], []
    if added:
        grown.append(
            "%s/%s [%s] 新增 %d 条：%r\n     新基线行：%s" % (
                theme, ground, block, len(added), sorted(added),
                literal(theme, ground, got)))
    if fixed:
        remain = got & base
        shrunk.append(
            "%s/%s [%s] 你修好了 %d 条，新基线应为 %d 条（%r 仍在）："
            "\n     新基线行：%s" % (
                theme, ground, block, len(fixed), len(remain),
                sorted(remain), literal(theme, ground, remain)))
    return grown, shrunk


def _roster(theme, ground):
    """逐条违例名单：角色名 + 分类 + 实际值 + 余量（不聚合，逐名可动手）。"""
    return "\n".join(
        "   %-16s %-9s %.2f < %.1f  (margin %+.2f)" % item
        for item in _floor_violations(_snap(theme), ground))


def _focus_report():
    """focus 底双口径：3.0 是焦点下限，4.5 是正文下限，必须分开列。"""
    lines = [
        "",
        "== focus 底双口径 ==",
        "   目标 FOCUS_MIN_CONTRAST = %.1f（焦点可辨识下限，不是正文下限）；"
        "focus 通过 ≠ focus 合格" % FOCUS_TARGET,
        "   %-14s %-14s %-22s %-16s" % (
            "theme", "focus>=3.0", "body>=4.5 on focus", "own-floor 达标"),
    ]
    for theme in THEMES:
        snap = _snap(theme)
        # 分母只数「在 focus 底上有值」的角色：on_solid 不参与通用矩阵，
        # 算进分母会得到 64/65 这种自相矛盾的读数（永远差一个）。
        n = sum(1 for r in snap["rows"] if r["values"]["focus"] is not None)
        lines.append("   %-14s %-14s %-22s %-16s" % (
            theme,
            "%d/%d" % (snap["focus_meet_target"], n),
            "%d/%d" % (snap["body_meet_body_floor"], snap["body_total"]),
            "%d/%d" % (snap["own_floor_meet_on_focus"], n)))
    return "\n".join(lines)


def _name_of(theme):
    return theme.replace("-", "_")


def _baseline_literal(theme, ground, roles):
    """把某格的实测名单格式化成可直接替换的 ``BASELINE`` 行。"""
    if not roles:
        return '    ("%s", "%s"): (),' % (theme, ground)
    body = "".join('"%s", ' % r for r in sorted(roles))
    return '    ("%s", "%s"): (%s),' % (theme, ground, body.rstrip())


def _focus_body_literal(theme, ground, roles):
    """``FOCUS_BODY_BASELINE`` 的基线行（key 只有主题，``ground`` 恒为 focus）。"""
    if not roles:
        return '    "%s": (),' % theme
    body = "".join('"%s", ' % r for r in sorted(roles))
    return '    "%s": (%s),' % (theme, body.rstrip())


def _make_floor_test(theme, ground, baseline):
    def _test(self):
        snap = _snap(theme)
        bad = _floor_violations(snap, ground)
        if not bad:
            # focus 底拆表后 secondary 违例为 0 也要出声，不许静默省略。
            if ground == "focus":
                print("\ntheme=%s focus/secondary 违例 0 条"
                      "（3.0 下限全部达标）" % theme)
            return
        detail = "\n".join(
            "   %-16s %-9s %.2f < %.1f  (margin %+.2f)" % item for item in bad)
        # 任一格低于下限时，该主题的整张矩阵打印一次：每行给角色名、分类、
        # 四种底的实际值与到下限的余量，保证失败可分诊。
        if theme not in _PRINTED_THEMES:
            _PRINTED_THEMES.add(theme)
            print(_matrix_report(theme, snap))
        if baseline > 0:
            # 已登记的已知违例：再附逐条清单（哪个角色在哪一底、差多少）。
            print("\n[已登记违例] theme=%s ground=%s（%d 条，基线 %d）：\n%s" % (
                theme, GROUND_LABELS[ground], len(bad), baseline, detail))
            self.fail("已登记违例 %d 条（%s/%s）" % (
                len(bad), theme, GROUND_LABELS[ground]))
        # 未登记的真失败。
        self.fail(
            "对比度低于分类下限：theme=%s ground=%s，%d 条\n%s" % (
                theme, GROUND_LABELS[ground], len(bad), detail))

    _test.__name__ = "test_floor_%s_%s" % (_name_of(theme), ground)
    if ground == "focus":
        _test.__doc__ = ("%s 主题 / focus 底：只判 secondary>=%.1f"
                         "（body>=%.1f 归 FOCUS_BODY_BASELINE）；"
                         "当前登记违例 %d 条。" % (
                             theme, FLOOR_SECONDARY, FLOOR_BODY, baseline))
    else:
        _test.__doc__ = ("%s 主题 / %s 底：body>=%.1f、secondary>=%.1f；"
                         "当前登记违例 %d 条。" % (
                             theme, GROUND_LABELS[ground], FLOOR_BODY,
                             FLOOR_SECONDARY, baseline))
    if baseline > 0:
        # 与仓库既有约定一致：已知未达标用 expectedFailure 显式登记；
        # 达标后会变 unexpected success 判红，逼迫收紧基线。
        return unittest.expectedFailure(_test)
    return _test


class ContrastMatrixTest(unittest.TestCase):
    """3 主题 × 64 角色 × 4 底的对比度断言与矩阵取证。"""

    def setUp(self):
        self._orig_bind = os.environ.get("XLLY_TUI_BIND_COLOR")

    def tearDown(self):
        if self._orig_bind is None:
            os.environ.pop("XLLY_TUI_BIND_COLOR", None)
        else:
            os.environ["XLLY_TUI_BIND_COLOR"] = self._orig_bind

    # ── 口径守卫 ──────────────────────────────────────────────
    def test_every_role_classified(self):
        """角色分类必须显式登记；缺失点名报错，不默认归入次要。"""
        missing = [r for r in U.ROLES if r not in CATEGORY]
        self.assertFalse(
            missing,
            "以下角色没有分类（禁止默认归入 secondary/body）：%r" % missing)
        known = (set(BODY_ROLES) | set(SECONDARY_ROLES) | set(DECOR_ROLES)
                 | set(ON_SOLID_ROLES))
        extra = sorted(known - set(U.ROLES))
        self.assertFalse(
            extra, "分类表登记了 ui_spec 不存在的角色（已改名/删除？）：%r" % extra)

    # ── on_solid（实底胶囊专属前景）五条守卫 ─────────────────────────
    def test_on_solid_roles_all_have_paired_ground(self):
        """守卫 1/2：有类无配对即判红，不许「默认不测」。"""
        roles = {r for r in U.ROLES if CATEGORY.get(r) == "on_solid"}
        missing = sorted(roles - set(PAIRED_GROUND))
        self.assertEqual(
            missing, [],
            "on_solid 角色缺少配对底（PAIRED_GROUND）：%r。"
            "on_solid 的语义是「只在这一只底上可读」，不给底等于把"
            "「不适用」当成「通过」。" % missing)

    def test_paired_ground_roles_are_all_on_solid(self):
        """守卫 3（反向）：PAIRED_GROUND 里混入非 on_solid 角色即判红。"""
        roles = {r for r in U.ROLES if CATEGORY.get(r) == "on_solid"}
        extra = sorted(set(PAIRED_GROUND) - roles)
        self.assertEqual(
            extra, [],
            "PAIRED_GROUND 登记了不属于 on_solid 的角色：%r。"
            "配对豁免只给 on_solid，普通角色必须在四个通用底上量。" % extra)

    def test_paired_ground_is_bg_role_and_not_general(self):
        """守卫 4：配对底必须是 BG_ROLES 成员，且不得是四个通用底之一。"""
        not_bg = sorted(set(PAIRED_GROUND.values()) - set(U.BG_ROLES))
        self.assertEqual(not_bg, [],
                         "配对底不是 ui_spec.BG_ROLES 成员：%r" % not_bg)
        bad_general = sorted(set(PAIRED_GROUND.values()) & set(GROUNDS))
        self.assertEqual(
            bad_general, [],
            "配对底落在四个通用底 %r 里：那等于又回到通用矩阵，"
            "on_solid 豁免就变成了绕过。" % bad_general)

    def test_on_solid_not_in_general_matrix(self):
        """守卫 1：四底值必须是「不适用」，报告不得显示「通过」。"""
        bad = []
        for theme in THEMES:
            for row in _snap(theme)["rows"]:
                if row["category"] != "on_solid":
                    continue
                got = {g: row["values"][g] for g in GROUNDS
                       if row["values"][g] is not None}
                if got:
                    bad.append((theme, row["role"], got))
        self.assertEqual(
            bad, [],
            "on_solid 角色出现在四底通用矩阵里（必须显示「不适用」）：%r" % bad)
        for theme in THEMES:
            report = _matrix_report(theme, _snap(theme))
            line = [l for l in report.splitlines()
                    if "sel.solid.text" in l and "不适用" in l]
            self.assertEqual(
                len(line), 1,
                "%s：报告里 on_solid 行必须显式写「不适用」，"
                "不能省略成「没有违例」。" % theme)
            self.assertEqual(line[0].count("不适用"), len(GROUNDS),
                             "%s：四个通用底都要写「不适用」：%r"
                             % (theme, line[0]))

    def test_on_solid_contrast_floor(self):
        """守卫 5：on_solid 对**配对底**实测 ≥ 4.5（dark / light）。"""
        bad, lines = [], []
        for theme in ("dark", "light"):
            for row in _snap(theme)["rows"]:
                if row["category"] != "on_solid":
                    continue
                ok = row["paired_value"] + 1e-9 >= FLOOR_BODY
                lines.append("   %-14s %-16s on %-10s %.2f  %s" % (
                    theme, row["role"], row["paired_ground"],
                    row["paired_value"], "ok" if ok else "BELOW 4.5"))
                if not ok:
                    bad.append((theme, row["role"], row["paired_ground"],
                                row["paired_value"]))
        print("\non_solid 配对底实测（分母不计入 body/secondary）：\n"
              + "\n".join(lines))
        self.assertEqual(bad, [], "实底胶囊对比度低于 4.5：%r" % bad)

    @unittest.expectedFailure
    def test_on_solid_contrast_floor_high_contrast(self):
        """[缺陷登记] HC 下胶囊字 2.37:1：无基表 + LEGACY 映射成纯白。"""
        bad = []
        for row in _snap("high-contrast")["rows"]:
            if row["category"] != "on_solid":
                continue
            if row["paired_value"] + 1e-9 < FLOOR_BODY:
                bad.append((row["role"], row["paired_ground"],
                            row["paired_value"]))
        self.assertEqual(
            bad, [],
            "HC 下 on_solid 低于 4.5：%r。根因是 ui_spec 无 HC 基表："
            "前景经 LEGACY_FG_MAP 塌陷成 dfg=纯白，背景回落暗色基表"
            "（#E8955A）。修法二选一：补 HC 基表，或给胶囊单独登记 HC 前景；"
            "不许下调 4.5。" % bad)

    def test_high_contrast_solid_bg_falls_back_to_dark(self):
        """[缺陷事实钉住] HC 无基表：``sel.solid`` 的底取的就是暗色基表值。

        为什么单开一条：``test_on_solid_contrast_floor_high_contrast`` 是
        expectedFailure —— 缺陷修好后它只会变成一句没人看的 unexpectedSuccess
        提示，登记可以永远留在名单里，那和豁免没有区别。本条钉的是**事实**：
        ``bind_theme("high-contrast")`` 之后 ``sel.solid`` 的 bg 仍等于暗色
        基表值。补上 HC 基表那天本条立刻判红，逼人回来删登记
        （``_STATIC_DEFECTS`` 里那条 remove_when 说的就是这件事）。
        """
        _apply_theme("dark")
        dark_solid = U.role_spec("sel.solid", bg=True)[0]
        _apply_theme("high-contrast")
        hc_solid = U.role_spec("sel.solid", bg=True)[0]
        self.assertEqual(
            hc_solid, dark_solid,
            "HC 已能取到自己的 sel.solid 底（%r ≠ 暗色 %r）：HC 基表可能已落地。"
            "请把 test_on_solid_contrast_floor_high_contrast 回绿并移出"
            "_STATIC_DEFECTS，同时删掉本条。" % (hc_solid, dark_solid))

    def test_on_solid_call_sites_are_the_pairing_guarantee(self):
        """豁免的语义前提：``sel.solid.text`` 只在两个调用点画在 ``sel.solid`` 上。

        这不是「补个断言让门禁变绿」——配对关系靠调用点担保。用 AST 找出
        所有引用 ``sel.solid.text`` 的函数，并断言每处 ``_p(...)`` 都带
        ``bg="sel.solid"``。将来有人把它画到别的底上，本条先红，随后必须
        **先删 on_solid 豁免、再补四底断言**。
        """
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cli = os.path.join(base, "xlly_harness", "cli")
        allowed = {"esc_chip", "_paint_copy_pill"}
        found = {}
        for fname in ("tui_text.py", "tui_msgview.py"):
            path = os.path.join(cli, fname)
            with open(path, "r", encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Constant)
                            and sub.value == "sel.solid.text"):
                        found.setdefault(node.name, []).append(sub.lineno)
        self.assertEqual(
            sorted(found), sorted(allowed),
            "引用 sel.solid.text 的函数集合变了：%r（只允许 %r）。"
            "若新增了别的落点，on_solid 豁免的「只在 sel.solid 上」"
            "前提已失效：先删豁免、再补四底断言。" % (
                sorted(found), sorted(allowed)))
        # 每个 _p(...) 调用点都必须显式带 bg="sel.solid"。
        for fname in ("tui_text.py", "tui_msgview.py"):
            path = os.path.join(cli, fname)
            with open(path, "r", encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                args = list(node.args)
                if not (args and isinstance(args[0], ast.Constant)
                        and args[0].value == "sel.solid.text"):
                    continue
                kwargs = {kw.arg: kw.value for kw in node.keywords}
                bg = kwargs.get("bg")
                self.assertIsNotNone(
                    bg, "%s:%d 画 sel.solid.text 时没有 bg 参数" % (
                        fname, node.lineno))
                self.assertIsInstance(bg, ast.Constant)
                self.assertEqual(
                    bg.value, PAIRED_GROUND["sel.solid.text"],
                    "%s:%d 把 sel.solid.text 画在了 %r 上，"
                    "与 PAIRED_GROUND 声明的 %r 不一致" % (
                        fname, node.lineno, bg.value,
                        PAIRED_GROUND["sel.solid.text"]))

    def test_theme_names_resolve_without_fallback(self):
        """三套主题逐一落位，取色状态必须等于请求名。"""
        for theme in THEMES:
            self.assertEqual(_apply_theme(theme), theme)

    def test_unknown_theme_raises(self):
        """未知主题在严格入口必须抛异常，而不是回落 dark。"""
        with self.assertRaises(ValueError):
            U.set_theme("__no_such_theme__")
        with self.assertRaises(KeyError):
            P.palette("__no_such_theme__")

    @unittest.expectedFailure
    def test_unknown_theme_does_not_silently_fall_back(self):
        """[缺陷登记] tui_render_bind 对未知主题静默回退到 dark。

        实测 2026-11-10 工作树（HEAD 08fb6de + 并行改动）::

            palette_theme("__no_such_theme__") -> "dark"
            bind_theme("__no_such_theme__")    -> {'theme': 'dark', ...}

        本线只读源码，不改 ``cli/``。修好后本测试变 unexpected success，
        届时把断言改成 ``assertRaises``。
        """
        resolved = BIND.palette_theme("__no_such_theme__")
        info = BIND.bind_theme("__no_such_theme__")
        self.assertNotEqual(
            resolved, "dark",
            "palette_theme 把未知主题静默解析成 dark")
        self.assertEqual(
            info.get("theme"), "__no_such_theme__",
            "bind_theme 把未知主题静默绑定成了 %r" % info.get("theme"))

    def test_violation_counts_do_not_exceed_baseline(self):
        """上限棘轮：各格违例条数不得高于基线（计数由名单派生）。

        focus 底只数 secondary(3.0)；body(4.5) 由
        ``test_focus_body_violation_counts_do_not_increase`` 独立管。
        """
        grown = []
        shrunk = []
        for theme in THEMES:
            snap = _snap(theme)
            for ground in GROUNDS:
                got = len(_floor_violations(snap, ground))
                allowed = len(BASELINE[(theme, ground)])
                if got > allowed:
                    grown.append((theme, ground, got, allowed))
                elif got < allowed:
                    shrunk.append((theme, ground, got, allowed))
        if shrunk:
            print("\n可下调基线（逐名判等见 test_baseline_roster_matches_"
                  "measurement，会给出可直接替换的新基线行）：%r" % shrunk)
        self.assertFalse(
            grown,
            "对比度违例条数增长（只许降不许升）：\n" + "\n".join(
                "   %s/%s: %d > 基线 %d" % item for item in grown))

    def test_base_shortfall_roles_meet_cross_module_floors(self):
        """基表短fall 两角色按**跨模块契约**判，不按本文件分类表放宽。

        ``text.faint`` 在 ``SECONDARY_ROLES``（3.0），但调色板把 ``muted``
        钉成正文级 4.5 且映射到它（``tui_render_bind._FG_SEMANTIC``）——两条
        契约取更严者，故这里按 4.5 判。``table.border`` 属 ``DECOR_ROLES``，
        分类表不设下限；线也至少要压过 3.0 硬地板。

        2026-11-10 修前，dark canvas 上是 3.69 / 2.56。改回旧值本断言必红；
        这是「改回红」的反向判据，与 ``tui_render_bind_test`` 的
        ``test_base_shortfall_roles_hold_their_floors`` 成对。
        """
        cases = (("text.faint", 4.5), ("table.border", 3.0))
        for theme in THEMES:
            rows = {r["role"]: r for r in _snap(theme)["rows"]}
            for role, floor in cases:
                got = rows[role]["values"]["canvas"]
                self.assertGreaterEqual(
                    got + 1e-9, floor,
                    "%s / %s canvas 对比度 %.2f < %.1f（基表短fall 回归）"
                    % (theme, role, got, floor))

    def test_baseline_roster_matches_measurement(self):
        """棘轮按 (主题, 底, 角色名) 逐项判等；计数只作派生值。

        只记条数会漏掉「修好一个、再坏一个」：总数不变，名单已换。
        这里比对完整名单集合，任何漂移都判红，并把可直接替换的
        ``BASELINE`` 行与「你修好了 N 条，新基线应为 X」放进消息。
        focus 底只判 secondary(3.0)：body(4.5) 在 ``FOCUS_BODY_BASELINE``，
        两张表各管一个阈值，消息里的 ``[块]`` 标出该粘贴到哪一张。
        """
        grown, shrunk, derived = [], [], []
        total = 0
        for theme in THEMES:
            snap = _snap(theme)
            for ground in GROUNDS:
                got = {item[0] for item in _floor_violations(snap, ground)}
                base = set(BASELINE[(theme, ground)])
                total += len(got)
                block = ("BASELINE[(theme, \"focus\")] secondary 块（3.0）"
                         if ground == "focus"
                         else "BASELINE 分类下限块（body 4.5 + secondary 3.0）")
                if ground == "focus" and not got and not base:
                    derived.append("%s/%s=0(secondary 3.0 全达标)"
                                   % (theme, ground))
                else:
                    derived.append("%s/%s=%d" % (theme, ground, len(got)))
                g, s = _roster_diff(theme, ground, got, base,
                                    _baseline_literal, block)
                grown += g
                shrunk += s
        msg = grown + shrunk
        self.assertFalse(
            msg,
            "违例名单与基线不一致（身份 = 主题 + 底 + 角色名，逐项判等）：\n"
            + "\n".join("   " + m for m in msg)
            + "\n   改法：把上面「新基线行」原样替换 BASELINE 对应项后重跑。")
        print("\n基线派生计数（合计 %d 条）：%s"
              % (total, "  ".join(derived)))

    def test_expected_failure_registry_matches_names(self):
        """expectedFailure 按名单判等：修好一条就要删一条，改数字无效。"""
        want = set(defect_registrations())
        got = set(_expected_failure_names(ContrastMatrixTest))
        self.assertEqual(
            got, want,
            "expectedFailure 名单不一致：\n   多出 %r\n   缺少 %r\n"
            "   当前登记 %d 条（派生），基线非零格 %d 个。\n"
            "   修好一条必须删掉对应名单项，不许用改数字/换个用例顶替。"
            % (sorted(got - want), sorted(want - got), len(got), len(want)))
        print("\nexpectedFailure 登记 %d 条 = A 基线 %d + B 本次登记 %d"
              "（按名单判等；「不适用」不计入）：\n   A=%s\n   B=%s"
              % (len(got), len(floor_defect_entries()), len(_STATIC_DEFECTS),
                 sorted(floor_defect_entries()), sorted(_STATIC_DEFECTS)))

    def test_expected_failure_groups_are_disjoint(self):
        """A∩B=∅，且每条登记都必须是「缺陷」三字段齐备的具名条目。

        「不适用」不进登记（见文件头注释）：它没有用例，也不该有居住证。
        """
        floor = set(floor_defect_entries())
        defect = set(_STATIC_DEFECTS)
        self.assertEqual(sorted(floor & defect), [],
                         "同一用例同时被登记成「基线」和「本次缺陷」")
        for name, info in sorted(defect_registrations().items()):
            for key in ("observed", "origin", "remove_when"):
                self.assertTrue(str(info.get(key) or "").strip(),
                                "%s 的 %s 为空（三字段都不许省）" % (name, key))
        # 「不适用」组的证据：on_solid × 四个通用底全是 None，且不产生用例。
        for theme in THEMES:
            for row in _snap(theme)["rows"]:
                if row["category"] != "on_solid":
                    continue
                leaked = [g for g in GROUNDS if row["values"][g] is not None]
                self.assertEqual(
                    leaked, [],
                    "%s 的 %s 在通用底 %r 上有值：它已进入四底矩阵，"
                    "「不适用」的豁免前提被破坏" % (theme, row["role"], leaked))
        self.assertFalse(
            any("not_in_general_matrix" in n
                for n in set(defect_registrations())),
            "「不适用」组被写进了 expectedFailure 名单：那是给「不该测」"
            "发一张和「测不过」一样的证")

    def test_no_outstanding_defect_registrations(self):
        """meta：A ∪ B 必须为空，否则 suite 的 rc 非 0。

        为什么这条必须存在：``expectedFailure`` 让 suite 回 ``rc=0``，而门禁
        第三向「回绿 → 判红并迁出」只认 rc。一个揣着欠账却自称回绿的测试会被
        顺着推进 QUICK，永远绿着 —— 那是把白名单本身当成已修。

        - 有 A 或 B 类欠账 → 本条红 → suite rc≠0 → 第三向不会误判；
        - 只剩「不适用」类 → 本条绿 → rc=0 → 回绿成立，迁出合法。

        解法不是改门禁判据，而是让 rc 表达真相。
        """
        regs = defect_registrations()
        detail = ["   %s\n     现象：%s\n     来源：%s\n     删除条件：%s"
                  % (name, info["observed"], info["origin"], info["remove_when"])
                  for name, info in sorted(regs.items())]
        self.assertEqual(
            regs, {},
            "还有 %d 条**缺陷**登记（A 基线 %d + B 本次登记 %d；"
            "「不适用」不计入）。有欠账 → suite rc≠0：\n%s\n"
            "    修好一条删一条，删完本条转绿、suite 才 rc=0。"
            % (len(regs), len(floor_defect_entries()), len(_STATIC_DEFECTS),
               "\n".join(detail)))

    def test_focus_body_debt_is_registered(self):
        """meta（组 C）：focus/body 具名清单非空 → suite rc≠0。

        [2026-11-10 中央裁定] 这些条与组 A/B 是同一把尺子量出来的债，不能
        因为「进了棘轮」就悄悄 rc=0。但**不逐条写 remove_when**：几十行没人
        维护的文本会退化成噪声。折中办法是三件事——
        (1) 清单是机器生成的 (ground, theme, role) 三元组 fixture；
        (2) 判据是集合相等（``test_focus_body_debt_roster_equals_fixture``），
            不是计数不增；
        (3) 本条只登记「这笔欠账存在、共 N 条」，让 rc 说真话。

        清单被改动（少一条、多一条、换一条）都会在 (2) 红；本条在清单清空
        （``entries == []``）后转绿，那是这笔债还完的唯一信号。

        【变更 2026-11-10 §29】86 → 68：HC 30 条还清（原登记 18 是陈旧
        快照，实测 30），dark 30 / light 38 未动。清单里 HC 段已消失。
        """
        debt = focus_body_debt_entries()
        by_theme = {}
        for name in debt:
            by_theme[name.split("/")[1]] = by_theme.get(name.split("/")[1], 0) + 1
        self.assertEqual(
            debt, {},
            "focus 底 body>=4.5 欠账清单非空，共 %d 条（%s）。\n"
            "    来源：%s\n"
            "    删除条件：%s\n"
            "    清单：tests/fixtures/contrast_focus_body_debt.json，"
            "重写入口 python tests/contrast_matrix_test.py --write-focus-debt\n"
            "    清空后本条自动转绿；手改 JSON 会被集合判等拦下。"
            % (len(debt),
               "、".join("%s %d" % (t, n) for t, n in sorted(by_theme.items())),
               _load_focus_debt_fixture()["origin"],
               _load_focus_debt_fixture()["remove_when"]))

    def test_focus_min_contrast_not_downgraded(self):
        """``FOCUS_MIN_CONTRAST`` 下限守卫：< 3.0 判红，下调须中央签字。"""
        value = float(U.FOCUS_MIN_CONTRAST)
        self.assertGreaterEqual(
            value, FOCUS_TARGET,
            "ui_spec.FOCUS_MIN_CONTRAST 被改成 %.2f < %.1f："
            "下调常量须中央签字。focus 通过 ≠ focus 合格；"
            "dark 30 / light 38 是**正文 4.5 违例**，不是 3.0 违例，"
            "不能拿它当下调 3.0 的理由。" % (value, FOCUS_TARGET))

    def test_default_matrix_view_stays_compact(self):
        """``--matrix`` 默认视图 ≤ 100 行：涨破就削明细，不许无声增长。"""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            _dump_matrix(all_rows=False)
        lines = buf.getvalue().splitlines()
        self.assertLessEqual(
            len(lines), MATRIX_LINE_LIMIT,
            "--matrix 默认视图 %d 行 > 上限 %d 行。默认视图的承诺是「只打"
            "违例、一屏可看完」；新增明细请走 --all，不要靠调高上限。"
            % (len(lines), MATRIX_LINE_LIMIT))
        print("\n--matrix 默认视图行数 = %d / 上限 %d"
              % (len(lines), MATRIX_LINE_LIMIT))

    def test_assertion_messages_have_no_unformatted_placeholders(self):
        """断言消息里的 ``%`` 占位符必须真的被格式化，否则失败时等于没提示。

        ``assertTrue(x, msg)`` 的第二个参数直接使用、不做 ``%`` 代换：写成
        裸 ``"%s: ..."`` 时，人看到的正是字面 ``%s``，最需要的主题名/角色名
        恰好丢掉。这类问题会复发（每次补断言都可能再写一次），所以落成静态
        用例而不是一次性脚本。

        **范围**：只扫**本文件**，是本线棘轮，防本线复发。它不等于全仓已清；
        全仓门禁另立，不要把本用例的绿色当成 ``tests/`` 整体干净的证据。

        定位消息参数（三种都要覆盖）：

        * 位置参数按签名查表：``assertAlmostEqual`` / ``assertNotAlmostEqual``
          的第 3 个位置是 ``places``（整数），``msg`` 在**第 4 个**；其余
          ``assertEqual`` 类取第 3、``assertTrue`` 类取第 2；
        * 关键字传参 ``msg=...`` 一并纳入（位置参数可能根本不存在）；
        * 表里查不到的断言方法→**保守扫全部参数**（宁可多报，靠下面的
          ``%%`` 豁免防假红）。

        假红豁免：扫描前先把 ``%%`` 折叠掉（``%%s`` 视为字面量），因此需要
        在消息里说明模板形态时请写 ``%%s``，不要写裸 ``%s``。当前文件不存在
        「故意写裸 ``%s`` 作说明」的消息；将来若确有需要，用 ``%%`` 转义或
        在评审中登记豁免，**不要为了让门禁变绿去删掉说明文字**。
        """
        path = os.path.abspath(__file__)
        with open(path, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        #: 断言方法 -> msg 的位置下标（None = 表里没有，保守扫全部参数）。
        msg_pos = {
            "assertTrue": 1, "assertFalse": 1,
            "assertIsNone": 1, "assertIsNotNone": 1,
            "assertEqual": 2, "assertNotEqual": 2,
            "assertIn": 2, "assertNotIn": 2,
            "assertIs": 2, "assertIsNot": 2,
            "assertLess": 2, "assertLessEqual": 2,
            "assertGreater": 2, "assertGreaterEqual": 2,
            "assertCountEqual": 2,
            "assertIsInstance": 2, "assertNotIsInstance": 2,
            "assertRegex": 2, "assertNotRegex": 2,
            # places 占第 3 个位置（整数），msg 落在第 4 个。
            "assertAlmostEqual": 3, "assertNotAlmostEqual": 3,
        }
        placeholder = re.compile(
            r"%[-+ #0]*(?:\d+)?(?:\.\d+)?[sdrifgxXeE]")

        def message_nodes(call, attr):
            """该断言的消息参数节点：位置参数 + 关键字 ``msg``。"""
            nodes = [kw.value for kw in call.keywords if kw.arg == "msg"]
            idx = msg_pos.get(attr)
            if idx is None:
                nodes.extend(call.args)      # 未知签名：保守全扫
            elif len(call.args) > idx:
                nodes.append(call.args[idx])
            return nodes

        def uncovered_strings(node):
            """消息节点里**没被 % 运算覆盖**的字符串常量。"""
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
                return []            # 左侧这些常量会被格式化，跳过
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return [node]
            out = []
            for child in ast.iter_child_nodes(node):
                out.extend(uncovered_strings(child))
            return out

        bad = []
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)):
                continue
            attr = node.func.attr
            if not attr.startswith("assert"):
                continue
            for msg_node in message_nodes(node, attr):
                for const in uncovered_strings(msg_node):
                    # `%%` 是正当的字面百分号写法，折叠后再判。
                    if placeholder.search(const.value.replace("%%", "")):
                        bad.append((const.lineno,
                                    const.value.strip()[:60]))
        self.assertFalse(
            bad,
            "以下断言消息含 %% 占位符但未格式化，失败时只会打出字面 %%s"
            "（行号, 片段）：%r" % bad)

    def test_focus_floor_report(self):
        """打印 focus 双口径（3.0 达标 ≠ 正文合格），并核对角色总数。"""
        print(_focus_report())
        for theme in THEMES:
            snap = _snap(theme)
            self.assertEqual(
                snap["body_total"], len(BODY_ROLES),
                "%s 主题下 body 角色数 %d != 登记数 %d" % (
                    theme, snap["body_total"], len(BODY_ROLES)))
            self.assertEqual(
                len(_focus_body_violations(snap)),
                snap["body_total"] - snap["body_meet_body_floor"],
                "%s focus 底 4.5 违例条数与双口径面板不一致（口径漂移）"
                % theme)

    # [口径声明] 拆表后 expectedFailure 10 → 7，**不是「修好了 3 个债」**。
    # 那 3 条（dark/light/HC 的 focus floor）一直是**假红**：混合表把 body
    # 4.5 的违例也算进 focus floor，而 focus floor 只该管 secondary 3.0；
    # secondary 在 focus 底三主题本来就 64/64 全达标。性质是「口径混用造成
    # 的假告警消失」，4.5 的债一分没还（当时 FOCUS_BODY_BASELINE 仍 30/38/18；
    # HC 那 18 条已于 §29 还清，见模块 docstring 脚注）。
    def test_focus_body_debt_roster_equals_fixture(self):
        """focus 底 body>=4.5 **具名清单 == fixture**（集合判等，不是计数不增）。

        [2026-11-10 裁定，勿改回计数] 这里原先写的是
        ``len(实测) <= len(FOCUS_BODY_BASELINE[theme])``。为什么不够：
        ``N → N`` 挡不住「修好一个、再坏一个」——总量不变，债照旧，甚至
        换成了另一批角色。项目里「纯计数基线必须换具名集合」那条不变量说的
        就是这件事。现在身份是 (ground, theme, role) 三元组，集合相等即
        「名单一条不多、一条不少、也没有被换掉」。

        判据右侧直接读 ``tests/fixtures/contrast_focus_body_debt.json``
        （机器生成，见 ``--write-focus-debt``），不读本文件里的派生字典——
        这样「本文件被手改」和「fixture 被手改」都会各自现形。
        """
        actual = set()
        derived = []
        for theme in THEMES:
            rows = _focus_body_violations(_snap(theme))
            actual.update(("focus", theme, role) for role, _v in rows)
            derived.append("%s=%d" % (theme, len(rows)))
        fixture = _focus_debt_fixture_triples()
        self.assertEqual(
            actual, fixture,
            "focus 底 body>=4.5 名单与 fixture 不等（实测 %d 条 / fixture %d 条）\n"
            "   只在实测多出（新增欠账）：%s\n"
            "   只在 fixture 多出（已修好，需重写 fixture）：%s\n"
            "   重写：python tests/contrast_matrix_test.py --write-focus-debt"
            % (len(actual), len(fixture),
               sorted(actual - fixture)[:10], sorted(fixture - actual)[:10]))
        print("\nfocus 底 body>=4.5 违例（实测/具名清单一致）：%s"
              % "  ".join(derived))

    def test_focus_body_roster_matches_measurement(self):
        """focus 底 body>=4.5 名单逐项判等；与 3.0 那条是独立断言。

        4.5 是「待偿还的债」：只许减少。与 ``FOCUS_MIN_CONTRAST=3.0``
        分开判，补 HC 基表时才分得清是「债还了」还是「标准降了」。
        """
        msg = _focus_body_roster_messages(
            {theme: _snap(theme) for theme in THEMES})
        self.assertFalse(
            msg,
            "focus 底 body>=4.5 名单与基线不一致"
            "（身份 = \"focus\" + 主题 + 角色名，逐项判等）：\n"
            + "\n".join("   " + m for m in msg)
            + "\n   改法：把上面「新基线行」原样替换 FOCUS_BODY_BASELINE "
              "对应主题项后重跑。这条只管 4.5 的债；3.0 由 "
              "test_focus_min_contrast_not_downgraded 独立看守。")

    def test_injected_new_focus_body_role_is_caught_by_name(self):
        """注入名单外的新坏角色：必须走「新增」分支并点名，不许静默通过。

        名单判等只约束**已知**角色，「只减不增」对**新**角色无感是拆表后最
        容易漏的一格。这里把一行合成的 body>=4.5 违例塞进快照，直接喂给真实
        门禁 ``_focus_body_roster_messages``（不是只测格式化函数），断言：

        * 三主题都判出漂移（``msg`` 非空）；
        * 消息落在「新增 1 条」分支，不是「你修好了」；
        * 消息点名注入角色；
        * 基线换成空元组后同样判「新增」——空基线不等于免检。
        """
        new_role = "__injected_focus_body__"
        fake = {"role": new_role, "category": "body", "fg": (0, 0, 0),
                "focus_bg": (255, 255, 255),
                "values": {"canvas": 21.0, "surface": 21.0,
                           "sel": 21.0, "focus": 4.0}}
        for theme in THEMES:
            snap = _snap(theme)
            probe = dict(snap)
            probe["rows"] = list(snap["rows"]) + [fake]
            msg = _focus_body_roster_messages({theme: probe})
            self.assertTrue(
                msg,
                "%s: 注入名单外的新 4.5 违例角色 %s 后门禁没有判红"
                "（该格防线失效）" % (theme, new_role))
            self.assertIn(
                "新增 1 条", msg[0],
                "%s: 注入角色落进了非「新增」分支，消息=%r"
                % (theme, msg[0]))
            self.assertIn(
                new_role, msg[0],
                "%s: 「新增」消息没有点名注入角色，消息=%r"
                % (theme, msg[0]))
            self.assertNotIn(
                "你修好了", msg[0],
                "%s: 注入新角色被判成「修好」，方向反了：%r"
                % (theme, msg[0]))
            # 空基线不能免检：把登记清空后仍必须报「新增」。
            empty, _ = _roster_diff(
                theme, "focus", {new_role}, set(), _focus_body_literal,
                "FOCUS_BODY_BASELINE body 块（4.5）")
            self.assertTrue(
                empty, "%s: 空基线把注入角色放过去了" % theme)
            self.assertIn("新增 1 条", empty[0],
                          "%s: 空基线分支没有走「新增」：%r"
                          % (theme, empty[0]))
            self.assertIn(new_role, empty[0],
                          "%s: 空基线「新增」消息没有点名：%r"
                          % (theme, empty[0]))

    def test_focus_baseline_blocks_do_not_overlap(self):
        """focus 底一格一个阈值：混合表只许留 secondary，body 不许抄回来。

        两张表今天成员不同类，但将来 secondary 掉到 3.0 以下时，混在
        一起的名单会分不清属于哪个阈值。这里同时卡两件事：交集必须为空；
        ``BASELINE[(theme, "focus")]`` 只许出现 secondary 角色。
        """
        bad = []
        for theme in THEMES:
            mixed = set(BASELINE[(theme, "focus")])
            body = set(_focus_body_baseline()[theme])
            overlap = mixed & body
            if overlap:
                bad.append("%s: 两张表交集 %r（4.5 的条目被抄回混合表）"
                           % (theme, sorted(overlap)))
            wrong = sorted(mixed - set(SECONDARY_ROLES))
            if wrong:
                bad.append("%s: BASELINE[(theme, \"focus\")] 混进了非 "
                           "secondary 角色 %r（body 4.5 请记 "
                           "FOCUS_BODY_BASELINE）" % (theme, wrong))
        self.assertFalse(
            bad,
            "focus 底基表未按阈值拆开：\n"
            + "\n".join("   " + m for m in bad)
            + "\n   规则：BASELINE[(theme, \"focus\")] 只记 secondary>=%.1f，"
              "body>=%.1f 只记 FOCUS_BODY_BASELINE[theme]。"
              % (FLOOR_SECONDARY, FLOOR_BODY))

    def test_focus_marker_role_existence_matches_registry(self):
        """存在性与登记必须一致：角色没做就显式登记，改名/落地都要红。

        只比 ``MARKER_ENABLED`` 名单时，``focus.marker`` 一旦被改名
        （例如 ``focus.caret``）：角色不在 ``ui_spec.ROLES`` → 探测集为空 →
        达标 0/64 → ``enabled`` 仍是全 ``()`` → 与登记相等**判绿**。守卫从此
        不再覆盖任何真实角色，却看起来还在守（与「缺词条时机器码永远合法」
        「缺价时 tier 永远 OK」同族：判据在缺目标时自动落成通过）。

        这里把「角色到底存不存在」钉在登记上：

        * 登记名必须与探测名一致（防止只改常量不改登记）；
        * ``implemented`` 必须等于 ``MARKER_ROLE in U.ROLES``；
        * 未实现期间，``ui_spec.ROLES`` 里不许出现疑似改名后的同族角色
          （名字含 ``marker`` 或以 ``focus.`` 开头），出现即判红要求回填。

        **改名探测的边界（这条缝必须写在明处）**：第三条只覆盖「含
        ``marker``」与「以 ``focus.`` 开头」两种命名习惯。角色若改成
        ``caret.indicator`` 这类两者都不沾的名字，三条判据会**全绿**——换了
        名字、还在跑，而守卫一声不响（与「判据太窄让改动溜过去」同族）。
        模式匹配不可能穷尽，因此约定：``ui_spec.ROLES`` 出现任何增删（含
        改名成上述两种模式之外的名字）时，本判据**不保证**能发现；
        ``checked_at`` 必须随每次角色集合变更重跑更新，人工复核不能省。

        空集合的正确含义是「这个角色还没有」，不是「这个角色没问题」。
        """
        self.assertEqual(
            MARKER_ROLE_REGISTRY["role"], MARKER_ROLE,
            "MARKER_ROLE_REGISTRY 的登记名 %r 与探测名 %r 不一致："
            "改探测名必须同步改登记" % (
                MARKER_ROLE_REGISTRY["role"], MARKER_ROLE))
        present = MARKER_ROLE in U.ROLES
        self.assertEqual(
            present, MARKER_ROLE_REGISTRY["implemented"],
            "%s 的存在性与登记不一致：角色%s出现在 ui_spec.ROLES，"
            "但 MARKER_ROLE_REGISTRY['implemented']=%r。角色落地或移除后"
            "必须回来改登记并重填 MARKER_ENABLED。"
            % (MARKER_ROLE, "已" if present else "未",
               MARKER_ROLE_REGISTRY["implemented"]))
        if not present:
            lookalike = sorted(
                r for r in U.ROLES
                if "marker" in r or r.startswith("focus."))
            self.assertFalse(
                lookalike,
                "MARKER_ROLE=%r 未登记，但 ui_spec.ROLES 出现疑似改名的"
                "同族角色 %r：本守卫会因探测集为空而永远判绿、不再覆盖任何"
                "真实角色。请确认新名并同步 MARKER_ROLE / MARKER_ENABLED / "
                "MARKER_ROLE_REGISTRY。" % (MARKER_ROLE, lookalike))

    def test_focus_marker_enabled_themes_match_measurement(self):
        """focus.marker 的「兜住」名单必须与实测一致；兜不住显式写 ()。

        §28.1.6 的规则是「marker 对 focus 底 >= 3.0 才算兜住；兜不住的主题
        不启用 marker，而不是放宽下限」。今天 ``ui_spec`` 还没有
        ``focus.marker`` 这个角色（该节代价第 4 条未落地），取不到 marker
        前景，因此三主题实测都是「兜不住」→ 空元组。这里把空集合钉成断言：

        * 角色未登记时，三主题必须都是 ``()``（不许假装可启用）；
        * 角色落地后，按 ``contrast(marker, 每个角色的 focus 底) >= 3.0``
          逐角色实测，集合判等；任何漂移都要同步改 ``MARKER_ENABLED``。

        **空集合的读法**：它表示「这个角色还没有」，不是「这个角色没问题」。
        存在性由 ``test_focus_marker_role_existence_matches_registry`` 单独
        看守，否则角色改名后本用例会因探测集为空而永远判绿。
        """
        lines, enabled = [], {}
        for theme in THEMES:
            snap = _snap(theme)
            if MARKER_ROLE not in U.ROLES:
                enabled[theme] = ()
                lines.append(
                    "   %-14s marker 前景=（未登记 %s）  底=focus 逐角色  "
                    "达标=0/%d  兜住=()" % (
                        theme, MARKER_ROLE, len(snap["rows"])))
                continue
            fg = U.role_spec(MARKER_ROLE)[0]
            ok = tuple(sorted(
                row["role"] for row in snap["rows"]
                if U.contrast(fg, row["focus_bg"]) + 1e-9
                >= MARKER_MIN_CONTRAST))
            worst = min(snap["rows"],
                        key=lambda r: U.contrast(fg, r["focus_bg"]))
            enabled[theme] = ok
            lines.append(
                "   %-14s marker 前景=%s  底=focus 逐角色  最差=%.3f(%s)  "
                "兜住=%d/%d" % (
                    theme, fg, U.contrast(fg, worst["focus_bg"]),
                    worst["role"], len(ok), len(snap["rows"])))
        print("\nfocus.marker 兜住实测（判据 contrast(marker, focus 底) "
              ">= %.1f；兜不住写 ()）：\n%s"
              % (MARKER_MIN_CONTRAST, "\n".join(lines)))
        self.assertEqual(
            enabled, MARKER_ENABLED,
            "marker_enabled 名单与实测不一致（兜不住的主题必须显式写 ()，"
            "不许放宽 %.1f 下限）：\n   实测=%r\n   登记=%r"
            % (MARKER_MIN_CONTRAST, enabled, MARKER_ENABLED))

    # ── 选区可见度（C6）───────────────────────────────────────
    def test_selection_visibility_floor(self):
        """拖选底对 canvas 的可见度 >= 1.05（地板，可上抬，非终值）。"""
        lines = []
        bad = []
        for theme in THEMES:
            snap = _snap(theme)
            value = U.contrast(snap["sel_bg"], snap["canvas"])
            focus_value = snap["focus_visibility"]
            lines.append(
                "   %-14s drag-sel/canvas=%.3f  focus/canvas=%.3f" % (
                    theme, value, focus_value))
            if value + 1e-9 < SEL_VISIBILITY_FLOOR:
                bad.append((theme, value))
        print("\n选区可见度 C6（输入集合 = _pick_sel_bg(64 角色前景, ∅)）：\n"
              "   判据地板 = %.2f（今天的地板，可上抬，非终值；"
              "light 仅余 0.032）\n"
              "   历史校准（report.md §3.3）取单字段，集合不同，不可跨比\n"
              "   focus/canvas 为附列观测值\n%s" % (
                  SEL_VISIBILITY_FLOOR, "\n".join(lines)))
        self.assertFalse(
            bad,
            "选区可见度低于 %.2f：%r" % (SEL_VISIBILITY_FLOOR, bad))

    def test_empty_selection_set_is_short_circuited(self):
        """空前景集被短路成 text 默认值：证 C6 用的是 64 全集（最坏场景）。

        实测 ``_pick_sel_bg`` 第一参 ``fgs`` 为空时，评分基准取
        ``_role_rgb("text")``，于是 ``score(∅) == score({text})``，且比 64
        全集高——空集测的是**默认场景**，不是最坏场景。本测试把这条语义
        钉成断言：一旦短路行为改变，这里判红，提示重新确认 C6 输入集合。
        """
        lines = []
        for theme in THEMES:
            snap = _snap(theme)
            text_rgb = U.role_spec("text")[0]
            all_fgs = set(row["fg"] for row in snap["rows"])
            empty = F._pick_sel_bg(set(), set(), "truecolor")
            single = F._pick_sel_bg({text_rgb}, set(), "truecolor")
            full = F._pick_sel_bg(all_fgs, set(), "truecolor")
            full_rgb = F._code_rgb(full[0][2:-1])
            lines.append(
                "   %-14s score(∅)=%.6f  score({text})=%.6f  "
                "score(64)=%.6f  degraded=%s  rgb=%s" % (
                    theme, empty[1], single[1], full[1], full[2], full_rgb))
            self.assertAlmostEqual(
                empty[1], single[1], places=9,
                msg="空前景集不再等价于单 text：短路语义变了，"
                    "C6 的输入集合必须重新确认")
            self.assertLess(
                full[1], empty[1],
                "64 角色全集的选底分数没有低于空集：当前测到的不是最坏场景，"
                "C6 数值需要重算")
            self.assertEqual(
                full_rgb, snap["sel_bg"],
                "C6 记录的拖选底不是 64 全集选出的那只底（输入口径不一致）")
        print("\n空集入参验证（空集 == 单 text → 空集被短路成默认；"
              "C6 用的是 64 全集）：\n%s" % "\n".join(lines))


# 12 个「主题 × 底」严格下限用例：基线 > 0 的格子登记为 expectedFailure。
for _theme in THEMES:
    for _ground in GROUNDS:
        setattr(
            ContrastMatrixTest,
            "test_floor_%s_%s" % (_name_of(_theme), _ground),
            _make_floor_test(_theme, _ground,
                             len(BASELINE[(_theme, _ground)])))


def _dump_violations():
    """默认矩阵输出：只打违例，逐格一行，行数受 ``MATRIX_LINE_LIMIT`` 约束。

    focus 底拆成两块分别列：secondary(3.0) 走 ``BASELINE``，body(4.5) 走
    ``FOCUS_BODY_BASELINE``；任一块为 0 也照打一行，不静默省略。
    """
    lines = [
        "",
        "== 违例总览（只列违例，逐名；全量列值用 --all）==",
        "   %-14s %-20s %6s %6s" % ("theme", "ground", "条数", "基线"),
    ]
    rows = []
    total = 0
    for theme in THEMES:
        snap = _snap(theme)
        for ground in GROUNDS:
            bad = _floor_violations(snap, ground)
            label = (GROUND_LABELS[ground] + "/secondary"
                     if ground == "focus" else GROUND_LABELS[ground])
            base = len(BASELINE[(theme, ground)])
            total += len(bad)
            lines.append("   %-14s %-20s %6d %6d" % (
                theme, label, len(bad), base))
            if bad:
                pairs = " ".join("%s=%.2f" % (item[0], item[2])
                                 for item in bad)
                rows.append("   %s/%s：%s" % (theme, label, pairs))
            elif ground == "focus":
                rows.append("   %s/%s：0 条（3.0 下限全部达标）"
                            % (theme, label))
        # body(4.5) 单独一块：与上面的 secondary 各管一个阈值。
        body_bad = _focus_body_violations(snap)
        total += len(body_bad)
        lines.append("   %-14s %-20s %6d %6d" % (
            theme, "focus/body4.5", len(body_bad),
            len(_focus_body_baseline()[theme])))
        if body_bad:
            pairs = " ".join("%s=%.2f" % (role, value)
                             for role, value in body_bad)
            rows.append("   %s/focus/body4.5：%s" % (theme, pairs))
        else:
            rows.append("   %s/focus/body4.5：0 条（4.5 下限全部达标）"
                        % theme)
        # on_solid 单独一块：只对配对底测量，**不进**上面任何分母。
        on_bad = _on_solid_violations(snap)
        total += len(on_bad)
        lines.append("   %-14s %-20s %6d %6d" % (
            theme, "on_solid/paired4.5", len(on_bad), 0))
        if on_bad:
            pairs = " ".join("%s on %s=%.2f" % (i[0], i[1], i[2])
                             for i in on_bad)
            rows.append("   %s/on_solid：%s" % (theme, pairs))
        else:
            rows.append("   %s/on_solid：0 条（4.5 配对底全部达标；"
                        "分母不计入 body/secondary）" % theme)
        # 「不适用」必须出现在输出里，不能只活在断言里：数字只在断言里，
        # 等于只存在于读过代码的人的脑子里；换个没读过的人看日志，
        # 看到的仍然是「全都测了」。
        na = sum(1 for row in snap["rows"]
                 if row["category"] == "on_solid"
                 for g in GROUNDS if row["values"][g] is None)
        lines.append("   %-14s %-20s %6d %6d" % (
            theme, "on_solid/not_applicable", na, 0))
    print("\n".join(lines))
    for row in rows:
        print()
        for seg in textwrap.wrap(row, 100, subsequent_indent="      "):
            print(seg)
    print("\n违例合计 %d 条（基线 %d 条，计数由名单派生）" % (
        total, sum(len(v) for v in BASELINE.values())
        + sum(len(v) for v in _focus_body_baseline().values())))


def _dump_matrix(all_rows=False):
    if all_rows:
        for theme in THEMES:
            print(_matrix_report(theme, _snap(theme)))
    else:
        _dump_violations()
    print(_focus_report())
    print("\n选区可见度 C6（输入集合 = _pick_sel_bg(64 角色前景, ∅)；"
          "判据地板 %.2f = 今天的地板，可上抬，非终值）："
          % SEL_VISIBILITY_FLOOR)
    for theme in THEMES:
        snap = _snap(theme)
        print("   %-14s drag-sel/canvas=%.3f  focus/canvas=%.3f" % (
            theme, U.contrast(snap["sel_bg"], snap["canvas"]),
            snap["focus_visibility"]))
    print("\n空集入参验证：")
    for theme in THEMES:
        snap = _snap(theme)
        text_rgb = U.role_spec("text")[0]
        empty = F._pick_sel_bg(set(), set(), "truecolor")
        single = F._pick_sel_bg({text_rgb}, set(), "truecolor")
        full = F._pick_sel_bg(set(row["fg"] for row in snap["rows"]),
                              set(), "truecolor")
        print("   %-14s score(∅)=%.6f  score({text})=%.6f  score(64)=%.6f" % (
            theme, empty[1], single[1], full[1]))
    print("\n提示：全量 64 角色 × 4 底矩阵用 --all；默认只打违例。")


def _write_focus_debt_fixture():
    """按**实测**重写 focus/body 欠账 fixture（唯一合法改动入口）。

    为什么要有这个入口：清单是「机器生成的具名清单」，不是手写表。任何
    「我觉得它应该在里面」的判断都不该通过编辑 JSON 表达；要么改色值让实测
    少一条，要么承认新增欠账后跑一次本函数。写出的三元组按 (ground, theme,
    role) 排序，同一实测逐字节可复现，diff 里只会出现真实增减。
    """
    entries = [["focus", theme, role]
               for theme in THEMES
               for role, _value in _focus_body_violations(_snap(theme))]
    entries.sort()
    payload = {
        "schema": "contrast-focus-body-debt/1",
        "identity": ["ground", "theme", "role"],
        "floor": FLOOR_BODY,
        "origin": "历史遗留（早于本轮；focus 取池目标只有 "
                  "FOCUS_MIN_CONTRAST=3.0，body 类角色落在 3.0–4.5 区间是必然）。"
                  "HC 的 30 条于 2026-11-10 §29 清偿（原先登记 18 条是 "
                  "c04d0792 的陈旧快照，4e8792a6 换 _fg_table 后实测 30 条）。",
        "remove_when": "focus 底 body>=4.5 违例清零后 entries 变空、"
                       "meta 断言 test_focus_body_debt_is_registered 随之转绿。"
                       "**HC 的 30 条是本次因基表/取池变更消失的，不是被放宽**："
                       "①ui_spec._FOCUS_TARGET_HC=4.5 让 26 条亮色（Y 0.345–0.504，"
                       "原被配上 #4D4D4D）退到 #2A2A2A 达标；②tui_render_bind."
                       "_HC_BASE_FIX 把 block.meta / diff.del / mode.chat / hud.key"
                       "（Y 0.213–0.275，本就在 #2A2A2A 上但不够 4.5）补到 Y≈0.34。"
                       "反向可复现：把 _FOCUS_TARGET_HC 改回 3.0，或删掉任一 "
                       "_HC_BASE_FIX 键，HC 的 30 条会回来（--write-focus-debt "
                       "会重新写出）——这是本 fixture 仍能对 HC 变红的判据。"
                       "dark 30 / light 38 的删除条件不变（各自达标即可）。",
        "entries": entries,
    }
    os.makedirs(os.path.dirname(_FOCUS_DEBT_FIXTURE), exist_ok=True)
    with open(_FOCUS_DEBT_FIXTURE, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1, sort_keys=False)
        fh.write("\n")
    print("已写出 %s：%d 条" % (_FOCUS_DEBT_FIXTURE, len(entries)))
    for theme in THEMES:
        print("   %-14s %d" % (theme, sum(1 for e in entries if e[1] == theme)))


if __name__ == "__main__":
    if "--write-focus-debt" in sys.argv:
        _write_focus_debt_fixture()
        raise SystemExit(0)
    if "--matrix" in sys.argv or "--all" in sys.argv:
        _dump_matrix(all_rows="--all" in sys.argv)
        raise SystemExit(0)
    unittest.main()
