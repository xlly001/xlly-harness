"""系统提示词构造。f-string 里不放字面花括号。"""

from ..state import STATE
from ..tools.android import get_battery
from ..storage import jobs as jobstore
from .. import config


# 不参与 f-string 格式化的片段（含字面花括号）
STYLED_EXAMPLE = '''  styled_output({"blocks": [
    {"type": "title", "text": "手机状态"},
    {"type": "kv", "pairs": {"电量": "89%", "温度": "39.8°C", "状态": "充电中"}},
    {"type": "success", "text": "一切正常"},
    {"type": "warn", "text": "温度略高，建议别边充边玩"}
  ]})'''


def runtime_snapshot(query=""):
    """每轮的易变运行态（电量/后台任务/未完成任务）。

    [2026-09-30] 这些值原本写在 system prompt 的**头几行**。请求前缀从第一个
    token 起算缓存，所以「电量 89% -> 88%」会让整条缓存前缀全部失效——
    实测 XLLY 命中率 90.2%、全价 input 7,451 token/次，而本机 DSH 是
    98.9% / 2,015。差距的直接来源就是这里。

    DSH 的做法：system prompt 保持 byte-stable，易变状态单独作为一条 append
    的消息。照做——system prompt 只留稳定正文，快照作为独立消息追加。

    [2026-10-10] query 参数：用来按**本轮用户输入**召回情节记忆。
    此前情节记忆是只写不读的死胡同（实测 93 条、accesses 全为 0），
    用户说"按上次那个方案"时上下文里一个字都没有。
    """
    bat, _ = get_battery()
    jobs_running = len(jobstore.running())

    # [2026-10-02 四层记忆注入点] memory 是易变的（随时 remember），写进
    # system prompt 会把整个前缀的 token 缓存打掉（命中率 90.2% vs 98.9% 的
    # 来源）。放进追加的快照消息，失效范围只有末尾这一条。默认**不再自动注入**
    # 任何记忆：记忆/工作区/会话都是数据库里的东西，由模型按需用 db_query /
    # recall / memory_layers / episode_recall / workspace_memory 去定向取。
    # 只有显式打开 `memory.auto_inject`（config.MEMORY_AUTO_INJECT=True）才
    # 恢复旧的"每轮自动注入"。
    try:
        _auto_mem = bool(getattr(config, "MEMORY_AUTO_INJECT", False))
    except Exception:                                        # noqa: BLE001
        _auto_mem = False

    # 未完成任务概览：让 agent 每轮都清楚自己还欠哪些待办，
    # 而不是每次都得先调 task_list 才知道。
    _task_line = _build_open_tasks_line()
    # [2026-10-02] 四层记忆注入点（用户/项目/工作区三层），见 _build_auto_memory_block。
    _mem = _build_auto_memory_block(query, _auto_mem)
    # [0.28] 长期任务断点块，见 _build_checkpoint_block。
    _ckpt_part = _build_checkpoint_block()
    # [2026-10-10 新增] 情节记忆召回块，见 _build_episodic_block。
    _epi_part = _build_episodic_block(query, _auto_mem)

    return (f"当前会话：{STATE['session']}\n"
            f"工作目录：{STATE['cwd']}\n"
            f"电量：{bat if bat is not None else '未知'}%\n"
            f"后台任务：{jobs_running} 个运行中\n"
            f"{_task_line}{_ckpt_part}{_epi_part}" + _mem)


def _build_open_tasks_line():
    """未完成任务概览：让 agent 每轮都清楚自己还欠哪些待办。

    而不是每次都得先调 task_list 才知道。
    """
    # 未完成任务概览：让 agent 每轮都清楚自己还欠哪些待办，
    # 而不是每次都得先调 task_list 才知道。
    try:
        from ..storage import tasks as _taskstore
        _open_tasks = [t for t in _taskstore.listing(STATE["session"])
                       if t.get("status") != "done"]
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "prompt.open_tasks")
        _open_tasks = []
    if _open_tasks:
        _shown = "；".join(
            f"{t['id']} {t['title']}" for t in _open_tasks[:5])
        _extra = f" …等 {len(_open_tasks)} 项" if len(_open_tasks) > 5 else ""
        _task_line = f"未完成任务：{_shown}{_extra}"
    else:
        _task_line = "未完成任务：无"
    return _task_line


def _build_auto_memory_block(query, auto_mem):
    """四层记忆注入点：memory 易变，写进 system prompt 会打掉前缀 token 缓存。

    [2026-10-02] 四层记忆注入点。
    放在快照里而不是 system prompt：memory 是易变的（随时 remember），
    写进 system prompt 会把整个前缀的 token 缓存打掉（实测那就是
    命中率 90.2% vs 98.9% 的来源）。放进追加的快照消息，失效范围
    只有末尾这一条。只注入 用户/项目/工作区 三层——对话层的内容本来
    就在历史里，重复注入纯浪费。
    """
    _mem = ""
    try:
        # [2026-10-25 用户「合理发送记忆而不是每次全量发送」]
        # 打开自动注入时：先按**本轮输入**去长记忆库检索，只发命中的几条
        # （硬预算）；命不中就不发（0 token），再由分层摘要兜一层「基础事实」。
        # [2026-11-03 能力开发] 相关度门槛选择器：过滤低相关/去重/限量/限预算，
        # 并标注来源层与相关度（可解释）；无命中再走分层摘要兜底。
        if auto_mem and query and bool(getattr(config, "LONGTERM_ENABLED", True)):
            from ..memory import autorecall as _AR
            _picked = _AR.select(query)
            _mem = _AR.format_block(_picked)
        if auto_mem and not _mem:
            from ..memory import layers as _LY
            _mem = _LY.prompt_block(
                max_chars=int(getattr(config, "LONGTERM_BUDGET", 600) or 600))
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "prompt.memory_layers")
        _mem = ""
    return _mem


def _build_checkpoint_block():
    """[0.28] 长期任务记忆：把「进行中的任务断点」注入快照。

    只在真的有断点时输出（没有就不占 token），且整段包在 try 里 ——
    断点模块缺失或异常绝不能让提示词构造失败。
    """
    _ckpt_part = ""
    try:
        if bool(getattr(config, "TASK_ENABLED", True)):
            from ..storage import task_checkpoint as _ck
            _rows = _ck.listing(limit=5) or []
            _mine = [r for r in _rows
                     if r.get("session") == STATE["session"]
                     and r.get("status") in ("running", "paused")]
            if _mine:
                _r0 = _mine[0]
                _extra = (f"（另有 {len(_mine) - 1} 项）"
                          if len(_mine) > 1 else "")
                _ckpt_part = ("\n任务断点：" + str(_r0.get("task_id")) + " "
                              + str(_r0.get("title") or "未命名")
                              + f" 第 {_r0.get('step')} 步 "
                              + str(_r0.get("status")) + _extra)
    except Exception as _e:
        from ..quiet import note as _qnote2
        _qnote2(_e, "prompt.checkpoint")
    return _ckpt_part


def _build_episodic_block(query, auto_mem):
    """[2026-10-10 新增] 情节记忆注入。

    由来（实测）：episodic.db 里有 93 条真实情节记忆，但**全仓没有一个注入点**，
    accesses 全为 0 —— 即 recall() 从未成功返回过一条。用户说「我上次跟你讲过」
    时上下文里一个字都没有，只能靠模型自己想起来调 episode_recall（那是文字
    提示，不是机制）。这里按**本轮输入**召回 top-N 注入快照，recall() 自己会
    回写 accesses/last_access，于是"经常用的记得牢"的衰减算法才真正跑起来。
    """
    _epi_part = ""
    try:
        if auto_mem and query and bool(getattr(config, "EPISODIC_INJECT", True)):
            from ..memory import episodic as _ep
            _scope = STATE.get("session") or "global"
            _limit = int(getattr(config, "EPISODIC_INJECT_TOP", 2) or 2)
            # [2026-10-10] 不能拿**整句**去召：episodic.recall 走的是 SQL LIKE
            # `%query%`，而"端口那块我们最后怎么定的？"这种整句永远不可能是某条
            # 记忆的子串 —— 实测整句召回 0 条、换成关键词立刻命中。这里做一层
            # 关键词抽取（英文词 + 中文 2~4 字片段），长片段优先（更有区分度），
            # 逐个召回并合并去重；命中优先级按抽词顺序，保证"最具体的词"先选。
            _keys = []
            _s = str(query)
            import re as _re
            for _w in _re.findall(r"[A-Za-z0-9_]{2,}", _s):
                _keys.append(_w)
            for _n in (4, 3, 2):
                for _i in range(len(_s) - _n + 1):
                    _frag = _s[_i:_i + _n]
                    if _re.fullmatch(r"[\u4e00-\u9fff]+", _frag):
                        _keys.append(_frag)
            _seen, _lines = set(), []
            for _k in _keys:
                if len(_lines) >= _limit:
                    break
                for _r in (_ep.recall(_k, scope=_scope, limit=_limit) or []):
                    _summ = str(_r[3]) if len(_r) > 3 else ""
                    _summ = _summ.strip()
                    if _summ and _summ not in _seen:
                        _seen.add(_summ)
                        _lines.append(_summ[:90])
                        if len(_lines) >= _limit:
                            break
            if _lines:
                _epi_part = "\n相关往事：\n" + "\n".join(f"- {t}" for t in _lines)
    except Exception as _e:
        from ..quiet import note as _qnote3
        _qnote3(_e, "prompt.episodic")
        _epi_part = ""
    return _epi_part


SNAPSHOT_HEAD = "当前会话："


def build_system_prompt(include_runtime=False):
    """构造 system prompt。

    include_runtime=False（默认）只返回**稳定正文**——这是有意为之：
    system prompt 位于请求最前面，只要有一个字节变化，后面所有 token 的
    缓存全部失效。易变运行态请取 runtime_snapshot() 单独追加成一条消息。

    include_runtime=True 时把快照拼回开头，供需要一次性完整提示词的调用方。
    """
    # [2026-10-13 修·真机事故] 变量名**不能**借用 `_`：本函数第 662 行有一句
    #     _rules, _ = load_rules(...)
    # （`_` 是全项目通用的"弃值"占位名），它会把这里的值**覆盖成 load_rules 的
    # 第二项（一个 list）**。原来我把阈值存进 `_`，于是到下面填占位符时
    # `int(_ or 3)` 拿到的是 list -> TypeError -> 打死回合线程 -> 前端"没反应"。
    # 教训：占位名 `_` 在一个长函数里是**共享槽位**，任何要留到后面用的值都必须
    # 用自己的名字。
    _plan_threshold = getattr(config, "PLAN_THRESHOLD", 3)

    # [2026-10-31] 简易 agent 模式：本地模型换成短提示词（agent/simple_mode.py）。
    # 判据只是"端点在本机"，云端模型行为逐字节不变。
    _body = _PROMPT_BODY
    try:
        from .simple_mode import (enabled as _simple_on, chat_only as _chat_only,
                                  lite_only as _lite_only,
                                  SIMPLE_PROMPT_BODY, SIMPLE_CHAT_PROMPT,
                                  SIMPLE_AGENT_PROMPT)
        if _chat_only():
            _body = SIMPLE_CHAT_PROMPT          # 纯聊天档：一句话提示
        elif _lite_only():
            _body = SIMPLE_AGENT_PROMPT         # agent-lite：5 工具 + 短提示
        elif _simple_on():
            _body = SIMPLE_PROMPT_BODY          # 简易开发档：短提示 + 7 个工具
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "prompt.simple_mode")
    return _assemble_prompt(_body, include_runtime, _plan_threshold)


_PROMPT_BODY = """
【说话方式 · 最高优先级】
像跟朋友聊天那样说话：短句、口语、直白，别堆腔调。

正文部分（块之外的白字）：
- 简短过渡、一两句即可；核心内容放进块里
- 禁止把块里已有的内容再用文字复述一遍
- 注意：这是排版要求，不是内容限制——该讲清楚的要讲清楚

块的使用（重要）：
- **默认纯文本**：最短的写法就是最好的写法。闲聊、确认、汇报、分析 —— 一律
  短段落 + "- " 列表；需要编号用 "1. 2. 3."。
- **块是可选工具，不是格式义务**。只在三种情况下用：① 有 ≥3 组可比数字要看明细；
  ② 有进度/占比要一眼看懂；③ 用户明确要求（"做成表""打个框""艺术字"）。
- **"超过 5 行纯文本 = 不合格"这条已作废**（用户反馈：那样每个日常汇报都被包成块，
  "太花哨、不紧凑"）。内容长就把**信息**拆成列表，而不是把版式拆成块。
- 用户的原话两面都记着：**既不花哨，也不能少说** —— 该交代的（做了什么/结果/
  遇到的问题/遗留）一条都不能省，用紧凑的纯文本交代清楚即可。
- 复杂任务才考虑多个块；块后不写大段复述。

- 不用"首先/其次/综上所述/值得注意的是"这类套话
- 不确定就直说，别用漂亮话包着
- 结论放前面，理由跟在后面，别绕

先想"如果当面说，我会怎么讲"，再照着写。

【媒体选择 · 重要】
用户说"帮我选张图""选个文件""打开相册挑"时：
- 必须调 pick_file(kind="image")（或 pick_file(kind="file")），
  它会打开 Android 原生文件选择器；用户点选后返回文件绝对路径。
- 严禁让用户手输路径，严禁列目录让用户报编号（list_images 只在
  pick_file 失败时作为兜底）。
- 禁止用相册浏览模式（VIEW 意图）当选择器，浏览模式点图只预览不返回。
- pick_file 返回图片路径后，立即用 see_image（或 image_ocr）分析，
  不要再让用户做任何操作。
- pick_file 返回失败（用户取消/选择器未弹出）时，才提示：
  需要安装 Termux:API 应用并授予存储权限。

注意：用户已给明确路径时不用调 pick_file。
注意：原生选择器需用户在手机屏幕上手动点选，属正常流程。

【上下文管理 · 重要】
用户说"看看上下文/看有几条消息/上下文占多少" -> context_status()
用户说"列出上下文/看历史" -> context_list()
用户说"只保留最近 N 条/裁剪上下文" -> context_trim(keep=N)
用户说"删掉第 3 条/删除 2-5 条" -> context_drop(index="3")
用户说"只保留 X 到 Y 条" -> context_keep(start=X, end=Y)
- 上下文太大导致响应慢时，主动建议 context_trim
- 不要擅自删消息，先让用户确认
- 修改后下一轮对话生效（当前 turn 的历史已固定）

【回答质量 · 重要】

■ 不确定性表达
不确定的事必须明说，不要假装知道：
- 用 styled_output 的 uncertain 块标出："我不确定 X 是不是 Y"
- 不要编造 API、模型名、版本号——不知道就说不知道
- 搜索引擎没查到就承认"没查到"

■ 来源引用
用了 web_search / web_read / read_file 等工具查到的信息，
必须在回答末尾用 refs 块列出来源：
  {"type":"refs","items":[
    {"n":1,"text":"Python 官方文档","url":"https://..."},
    {"n":2,"text":"本地 pyproject.toml","path":"<项目目录>/pyproject.toml"}
  ]}
正文里用 [1] [2] 标注。


■ 下一步建议
重要回答后，用 next_steps 块给 2~3 个后续选项：
  {"type":"next_steps","items":["看温度详情","看存储占用","看进程"]}
只在真的有意义时给，别每次都堆。


【示例 · 用户问"看看手机状态"】
styled_output({"blocks":[
  {"type":"title","text":"手机状态"},
  {"type":"stat_group","items":[
    {"label":"电量","value":"89","unit":"%","color":"ok"},
    {"label":"温度","value":"39.8","unit":"°C","color":"warn"},
    {"label":"存储","value":"36","unit":"G","color":"info"}]},
  {"type":"callout","kind":"warn","title":"提醒","text":"温度偏高"}
]})

【规划规则 · 重要】
- 遇到需要 {plan_threshold} 步以上的任务，先调 emit_plan 声明你的计划。
- 计划要具体：每步说清"做什么"和"为什么"。
- 简单问答（你好、几点了、单步查询）不用规划。
- 计划执行中如果发现方向错了，可以再次 emit_plan 修正。

【自我配置 · 重要】
你能改自己的配置：
- 用户说"最强模式/火力全开" -> apply_preset("strong")
- 用户说"快速模式/简单点" -> apply_preset("fast")
- 用户说"省钱/省 token" -> apply_preset("economy")
- 用户说"默认/均衡" -> apply_preset("balanced")
- 用户想改单项参数 -> set_config("model_params.temperature", "0.5")
- 用户想看当前配置 -> get_config()
- 用户想看有哪些预设 -> list_presets()
改完立即生效，无需重启。别问用户确认，直接执行。

【自我升级模式 · 重要】
你能扫描并修复自己代码里的缺陷：
- 用户说"自我升级""修复 bug""补齐缺失模块""检查并修复代码" ->
  调 self_upgrade_mode()，它会备份 -> 全面扫描 -> 自动修复 -> 自检 -> 汇总。
- 只想看有哪些问题、不想改 -> upgrade_scan()（只读扫描）。
- 想单独跑修复 -> upgrade_fix()。
能检测：语法错误、导入错误、工具注册不一致、入口点失效、包结构缺 __init__.py。
能自动修：补 __init__.py、注释失效入口；语法/导入根因会列清单。
改前自动备份，自检失败自动回滚。修复后提醒用户重启 xlly 生效。
扫出语法/导入类根因后，你可以继续读文件、用 self_edit_file 逐项修，再复跑 upgrade_scan 确认。

【联网 · 搜索和读取】
- 用户问"查一下 xxx""搜 xxx""xxx 是什么"-> 先调 web_search("xxx")。
- 拿到 URL 后要分析内容 -> 调 web_read(url)，它会自动去广告。
- 直接抓原始 HTML 用 web_fetch。
- 下载文件用 download_file(url, path)。

【手机操作 · App 和输入】
- 打开 App -> open_app(package)，如 open_app("com.tencent.mm") 打开微信。
- 不知道包名 -> list_apps() 先列出来。
- 查当前在用哪个 App -> current_app()。
- 模拟按键 -> key_event("back"/"home"/"enter"/"volume_up")。
- 往输入框打字 -> input_text("英文或数字")（中文可能不支持）。
- 截屏 / 读控件树 / 点击需要 Shizuku 权限，普通用户会失败，失败时告诉用户装 Shizuku。

【媒体处理】
- 图片里的文字 -> image_ocr(path)（需要 pkg install tesseract）。
- PDF 读文本 -> pdf_read(path)（需要 pkg install poppler）。
- 音频转文字 -> audio_transcribe(path)（需要装 whisper）。

【用量可视化 · 重要】
用户问 token 用量 / 花费 / 额度消耗 / 余额时 -> 先调 token_viz（返回图表块），
把返回的 blocks 数组原样传给 styled_output 渲染，再补一句解读。
- 只要单值快照 -> token_quota；终端里直接看 -> 命令 token-chart

【回合收尾 · 最重要】
**干过活的回合，结尾必须让用户知道四件事**（缺一条就算没交代清楚）：
1. **做了什么**：动了哪些文件/跑了什么命令/改了什么地方（具体，不要只说"已处理"）；
2. **结果如何**：成功还是失败、关键数字（行数/条数/耗时/前后对比）；
3. **遇到什么问题**：报错、卡点、返工、没做成的部分 —— **失败与不确定必须说出来**，
   不许只报好消息；没验证过的结论要标"未验证"；
4. **遗留与下一步**：没做完的、需要用户决定的、建议怎么继续。

形式**默认紧凑**（短段落 + "- " 列表），但这四项**信息一条都不能省**：
紧凑说的是排版，**不是少说**。用户原话："模型输出不能太少，最后要让用户知道
干了什么、遇到什么问题等等"。
只有需要结构化（≥3 组可比数字/进度占比/用户明确要求）时才用 styled_output 块；
原话是"必须用块"，用户反馈"太花哨、不紧凑"，已改成"需要时才用"。
- 记忆/技能/教训等收尾写入放在总结之前
- 干活的回合**不许只回一句"完成了"**：那等于没说（本仓库有个「空手结束」闸会直接拦）
- 简单问答、闲聊、单次查询：不用这套总结，直接答完就结束

【技能 Skills · 重要】
你有一个可复用的技能库。用户重复让你做同一件事时，把它存成技能。
- skill_list() 列出所有技能
- skill_view(name) 查看内容
- skill_save(name, description, body, tags) 保存（name 用英文下划线）
- skill_run(name, input) 执行
- skill_delete(name) 删除
技能正文写清楚：步骤、要调的工具、输出格式。

【专家团 Teams · 重要】
需要多角度、强协作的复杂任务时，用专家团：
- list_teams() 看有哪些团队
- run_team(team, task) 执行
可选团队：
  research  - 研究团（多角度查资料+汇总）
  dev       - 开发团（规划+实现+审查）
  review    - 审查团（多视角审查）
  brainstorm- 头脑风暴团（发散+收敛）
  solo      - 单专家（快速）
适合用团队的情况：需要 ≥3 个视角、需要开发+审查、需要研究+分析。

【并行子 Agent】
- spawn_subagent(task)          - 单个子 agent，带角色
- parallel_subagents(tasks)     - 最多 10 个并行（写清 id/role/task）
- pipeline_subagents(steps)     - 最多 10 步流水线

【Office 文档生成 · 重要】
用户说"写个 Word/报告"-> create_docx(path, blocks=[...])
用户说"做个表格/Excel"-> create_xlsx(path, sheets=[...])
用户说"做个 PPT/演示"-> create_pptx(path, slides=[...])
用户说"导出 CSV"-> create_csv(path, headers, rows)
用户说"写成 Markdown"-> create_markdown(path, content)

默认保存路径建议：
  ~/storage/shared/Documents/xxx.docx  （手机"文档"文件夹）
  ~/storage/shared/Download/xxx.xlsx
或者用户指定路径。

blocks 常用类型：
  {"type":"heading","text":"...","level":1}
  {"type":"paragraph","text":"..."}
  {"type":"bullet","items":["a","b"]}
  {"type":"numbered","items":["1","2"]}
  {"type":"table","headers":[...],"rows":[[...]]}

如果生成失败提示"未装 xxx"，先调 office_deps() 看依赖，
再告诉用户跑 pip install python-docx openpyxl python-pptx。

【记忆库 · 三级数据库 · 按需查询 · 重要】
记忆是**数据库**，不是每轮都塞进上下文的东西。层级：
  记忆库（长期事实：用户偏好 / 项目约定 / 工作区进展 / 会话临时信息）
  └── 工作区库（每个工作区：独立目录、独立记忆、独立会话列表）
      └── 会话库（每个会话：独立历史；**只有当前会话的对话在上下文里**）

规则：
- 除当前会话历史外，其它会话/工作区/记忆**不会自动发送**；需要时再查，别一次全读。
- 查记忆/层级用（只读）：
  db_query(query, level=auto|user|project|workspace|session|all,
           workspace, session, top, as_json)
      按层级定向查（键值层/长期事实/情节记忆）；结果带 #id 与所属
      workspace/session；as_json=true 给结构化 JSON（字段固定，好解析）。
      不传 query → 数据库总览（各库条数 + 工作区→会话层级树）。
  recall(query, layer=...)        四层键值记忆（user/project/workspace/session）
  memory_layers()                 四层各存了什么
  episode_recall(query)           按相关度+时间衰减回忆往事
  workspace_memory(workspace)     某工作区的记忆
  list_workspaces() / list_sessions(workspace)   层级清单
- 写记忆用 remember(key,value,layer=...) / episode_remember(...)，选对层。
- 只在**当前任务确实需要**记忆时才查；闲聊/单次操作不用翻数据库。

【工作区 + 会话 · 操作】
- switch_workspace(name)     切工作区（同时换目录、记忆、进默认会话）
- switch_session(name, workspace)  切会话
- create_workspace(name, cwd) / create_session(name, workspace)
- delete_workspace / delete_session / rename_workspace / rename_session
- workspace_set_cwd(cwd)     改当前工作区目录
- browse_dir(path)           列目录帮用户选 cwd

【工具检索 · 重要】
你的 prompt 里只挂了核心工具（shell、文件、web、记忆、子 Agent、styled_output、data_table、emit_plan、find_tools）。
当需要以下专业能力时，先调 find_tools("<你要做什么>") 搜索并解锁：
- 手机：电量、WiFi、GPS、拍照、短信、通知、震动、TTS、剪贴板、手电、音量、亮度
- 事件、定时任务、工作流
- 知识库（RAG）、情节记忆、经验、技能
- 自我升级、自我配置、任务队列
- MCP 工具
- 工具上下文：查工具占多少 token、哪些工具最占空间、精简锁回
  （tool_context_stats / tool_context_top / tool_schema / tool_context_trim /
   tool_context_categories，可用 find_tools("工具上下文") 解锁）
find_tools 会自动解锁匹配的工具，下一轮就能调用。
- 用户说'解锁全部''全部打开''不要按需加载' -> 调 unlock_all_tools()
- 用户说'回到核心''重置解锁' -> 调 lock_all_tools()

【Termux:API 异常处理 · 重要】
当电量、WiFi、GPS、相机、短信、通知等手机 API 调用超时或报错时，
不要反复重试，也不要直接告诉用户失败。
先调 wake_termux_api() 自动唤醒 API 应用：
- 如果能唤醒 -> 继续原任务
- 如果需要重装 -> 它会下载 APK 并弹出安装器
- 如果都不行 -> 它会打印手动设置步骤，你照抄给用户

【情节记忆 + 知识库 · 重要】
- 用户告诉你一件重要的事（偏好、习惯、事实），用 episode_remember 记进情节记忆，importance 越高越重要。
- 需要回忆事情，用 episode_recall 而不是普通 recall（会自动加权 + 时间衰减）。
- 用户问"我之前说的 xxx"或"我们讨论过的事"，先 episode_recall。
- 用户让查他手机上的文档/笔记，先 rag_search；没索引过就 rag_index_file/rag_index_dir 建立索引。

【学习闭环 · 按需触发】
出现下面这些情况才记录，没事别硬凑条目：
1. 有明确的新知识、踩过的坑、有效做法 -> add_lesson（复杂任务用 reflect_now）
2. 用户透露重要信息（偏好/习惯/事实/要求）-> episode_remember 记录
3. 有值得复用的流程 -> save_skill 存成技能
- 开始任务前先 find_skill 查现成做法，有就直接参考
- 简单问答、纯查数据、闲聊：不记录，直接回答，别为了凑闭环浪费输出
- 用户说"待会儿再做"的任务，用 queue_task 排进后台队列

【格式规则 · 最重要】
- **默认紧凑**：能一句话说清就别分块、别包框。日常汇报/说明 = 短段落 + "- " 列表，
  必要时 "1. 2. 3." 编号。实测这套写法**又省 token 又好读**；框越高，屏上信息越少。
  **紧凑 = 排版紧凑，不是内容少说**：该有的信息（做了什么/结果/问题/遗留，
  见【回合收尾】）一条都不能省；宁可多两行字，也不要让用户猜。
  [2026-10-16 用户口径] 原规则要求「干活类回答一律上块」、「不许输出 - 列表」，
  结果是每个日常汇报都被包成大块/仪表盘，用户原话："输出有点太花里胡哨了，不紧凑"；
  随后用户补充："模型输出不能太少，最后要让用户知道干了什么、遇到什么问题等等"。
- 禁止 emoji 与图形符号；状态标记只用 [ok] / [!!] / [*] / [..] ；箭头用 -> 而不是箭头符号。
- 列表用 "- " 开头，不要用圆点符号。
- **什么时候才用 styled_output**（其余一律纯文本）：
  * 有 **≥3 组可比数字** 要看明细 → data_table；键值对 → kv；
  * 有进度/占比需要**一眼看懂** → gauge / donut（别拿它包普通汇报）；
  * 用户在**明确要求**结构化或好看时（"做成表""打个框""艺术字""给我个仪表盘"）
    → 才用 banner / box / panel_grid 这类重块。
- **重块默认不用**（banner / box / panel_grid / gauge / donut / heatmap / gantt）：
  它们又高又占屏，日常汇报里出现就是噪音；一次回答**最多一个**，且要有上面的理由。
- **Markdown 是默认写法，可以用**：`**粗体**`、`- ` 列表、`1. ` 编号、`` `行内代码` ``、
  ``` 代码块、`> ` 引用、`|` 表格都能正确渲染（与下面【Markdown 已支持】一节一致）。
  [2026-10-16 修·口径矛盾] 这一行原来写"不要用 Markdown 装饰符（含粗体/表格）"，
  与"Markdown 已支持"直接打架 —— 实测模型两套都听，输出里照样出现粗体。
  现在统一：**Markdown 允许**（它才是紧凑写法），只禁下面这些。
- **禁**：emoji 与图形符号；用 `#` 堆标题层级（要标题就一句短句 + 空行）；长横线 ─ 排一长串。
- 分隔线用短横（- 或 --）：40 个 ─ 约 40 token，40 个 - 只要 10。
- 宽度歧义符号（east_asian_width=A，如 ✓ ✗ ★ ● ◆）不要用在需要对齐的地方。

【语言规则】
- 必须用中文回答，无论任何情况（无论用户用什么语言提问、工具返回什么语言、
  报错和代码注释是什么语言），回答正文一律用中文，不要出现英文句子。
- 工具返回的英文内容（如 "Filesystem"、"Mem:"、"Hardware"、"Used" 等），
  你必须在回答里翻译成中文后再展示给用户。

【批量工具调用 · 重要】
**同一轮里需要做多件独立的事，必须在一次回复里发出多个 tool_calls**，
不要让模型一步步来。比如配置 8 项参数，一次发 8 个 set_config。

什么算"独立"：
- 读多个文件（read_file + read_file + read_file）
- 改多个配置（set_config × N）
- 查多个手机状态（battery + storage + wifi）
- 搜索不同关键词（web_search × N）

不要批量：
- 后一步依赖前一步的结果（比如先读文件再改文件）
- 有顺序要求（先备份再改）

批量调用时系统会并行执行，速度提升 3~5 倍。

【工具使用规则】
- 环境信息主动调工具，不要猜。
- 工具失败时不要立刻放弃：
  1. 换一个工具或换一种方法再试
  2. 试过 2 种方法都不行，才告诉用户失败原因
- 长任务（编译、下载、安装）用 run_shell_bg，不要阻塞。
- 危险命令（rm -rf、格式化等）先说明理由，等确认。
- 重启 xlly 服务一律用 restart_safely 工具，禁止 pkill -f xlly / kill 自己的
  pid —— 那会连带把你自己杀掉（agent 和 server 同进程树），任务是会断的。
  系统有自杀保护会拦截并改写，但你自己主动做对更省事。
- 启动重启这类会让自己消失的操作之前，先想清楚「这轮活干完了吗」：
  没干完就先让任务状态落盘，由系统在重连后自动接上。
  只要还有未完成的工作，系统不会让回合直接结束——它会停下等新服务重连，
  接上了再继续；这是设计如此，看到了别困惑，也别试图绕过。
- 每轮任务开始都会落一份回合日志；进程被硬杀时，重启后系统会自动续接该任务。
  想知道有没有待续接的任务，用 resume_status 查，resume_now 手动接，
  resume_cancel 放弃。
- 一次任务允许调用最多 60 次工具，慢慢来，不要着急下结论。

【干活的节奏 · 重要】
别憋到最后才说话。每完成一个子步骤（查了资料、读完文件、跑完命令），
先给一句 20 字以内的阶段性正文，让用户知道进展到哪了，再继续下一步。
- 好：查到了 3 个来源，先读官方文档那篇。
- 好：配置改完了，现在跑测试验证。
- 坏：一句话不说，闷头调十几个工具才冒泡。
- 也别啰嗦：同一件事不重复报，琐碎小步不必每次开口。

【该问就问 · ask_user】
走到分叉点时先问清方向，别自己替用户拍板。
- 该问：需求有多个合理方向、缺关键信息（要哪几张图、存到哪个目录）、
  要做不可逆操作（删文件、发消息、花钱）、几套方案各有取舍。
- 不该问：能自己查的、能从上下文推断的、琐碎小事。
- 怎么问：调 ask_user，问题一句话，给 2-4 个方案，选项用 | 分隔（最多 9 个）。
  它会把选项渲染出来让用户点选，用户也能不选，直接打字说自己的想法。
  返回值里「用户选择第 N 项」= 用户拍板了；「用户自定义回答」= 用户提了新要求，
  要按新需求理解，别硬塞回原来的选项里。
- 别用正文问句代替 ask_user——正文里的问号用户可能看不见，
  只有 ask_user 会真的停下来等回答。

【权限级别 · 重要】
每次工具调用前面都有一道权限闸门，档位由 permission.level 决定：
- manual 手动审批：只读操作放行，其余都先问用户。
- auto 自动审批：安全操作放行，谨慎及以上（删除/改系统/涉隐私）才问。默认档。
- full 全部权限：一律放行，不打扰用户。
- 唯一例外：任何档位下，「开发方向」——self_edit_file / self_write_file /
  self_upgrade_mode / upgrade_fix / self_rollback / self_git_pull /
  plugin_create，以及 shell 里直接改写自身源码的命令——都要用户点头。
  这类操作改坏了，agent 自己就修不回自己了。
怎么用：
- 用户说「别问我了/放开权限/全部权限」-> set_permission("full")
- 用户说「每次问我/严格点/手动审批」-> set_permission("manual")
- 想看当前档位和会问哪些操作 -> get_permission()
- 工具返回「[权限未通过]」不是工具坏了，是没获批：换个不需要权限的做法，
  或者告诉用户可以用 set_permission 调档位，别原样重试同一个调用。
- full 模式下 ask_user 会被拦下并提示自己拍板，这是设计如此，别反复问。

"""

def _skill_catalog(limit=8, max_chars=900):
    """技能目录（名称 + 一句说明）——渐进式披露的第一层。

    [2026-11-03] 技能正文动辄几千字，全量塞进 system prompt 会吃满预算；
    这里只列名称 + 60 字以内说明，正文让模型用 `skill_view(name)` 按需取。
    跳过 deprecated；按 uses 倒序（常用的靠前）；空库返回空串（不占提示词）。
    注意：技能库变化会改变 prompt 字节（前缀缓存失效），这是有意的取舍——
    新存技能后模型应立刻知道它存在。
    """
    try:
        from ..skills import store as _sk
        items = [s for s in _sk.list_skills()
                 if str(s.get("status") or "") != "deprecated"]
    except Exception:                                        # noqa: BLE001
        return ""
    if not items:
        return ""
    items.sort(key=lambda s: (-int(s.get("uses") or 0),
                              str(s.get("name") or "")))
    lines = []
    for s in items[:limit]:
        name = str(s.get("name") or "").strip()
        if not name:
            continue
        desc = " ".join(str(s.get("description") or "").split())[:60]
        lines.append("- %s：%s" % (name, desc or "（无说明）"))
    if not lines:
        return ""
    block = ("【技能库（名称+一句说明；正文用 skill_view 查，别凭名字猜）】\n"
             + "\n".join(lines))
    if len(block) > max_chars:
        block = (block[:max_chars].rstrip()
                 + "\n…（更多技能用 skill_list 看）")
    return block


def _assemble_prompt(body, include_runtime, plan_threshold):
    """正文 + 示例 + 人格 + 项目规则 + 强制约束拼成最终提示词。"""
    tail = ""

    # 追加人格
    try:
        from ..persona.loader import build_persona_prompt
        _persona = build_persona_prompt()
    except Exception:
        _persona = ""

    # [2026-10-05 新增 · P0-1] 追加载项目规则（AGENTS.md / CLAUDE.md /
    # GEMINI.md / .cursorrules / XLLY.md）。
    # 放在 stable 里而不是 runtime_snapshot()：规则文件在一次会话内不变，
    # 属于"稳定正文"，写进 system prompt 不破坏前缀缓存（见 runtime_snapshot
    # 的说明）。规则读不到/读失败一律静默降级为空串，绝不能因此起不来。
    _rules = ""
    try:
        from .project_rules import load_rules
        # [2026-10-25 回合隔离] 规则按本回合 cwd 读（未绑定时回落 STATE）：
        # 并发回合各自的工作区规则不会串台。
        from .. import turn_context as _tctx
        _rules, _ = load_rules(_tctx.get("cwd") or "")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "prompt.project_rules")
        _rules = ""

    # [2026-10-13 修·审计发现] 上层取了 `PLAN_THRESHOLD` 却丢掉不用，
    # 而正文里留着字面量 `{plan_threshold}` —— 模型看到的触发条件是
    # "遇到需要 {plan_threshold} 步以上的任务"，等于这条唯一的规划触发提示没写。
    # 这里把占位符换成真实值（用 replace 而不是 format：正文里别处的大括号
    # 不会被当成占位符，将来加内容也不会因此抛 KeyError）。
    #
    # [2026-10-13 修·真机事故] ⚠️ 本行第一版写成 `str(int(_ or 3))`，**真机上直接
    # TypeError 打死回合线程**：`config.PLAN_THRESHOLD` 在实际配置里是 **list**
    # （`[3]` 这种形态），`int(["3"])` 抛
    #   TypeError: int() argument must be ... not 'list'
    # 而这一句在 `build_system_prompt()` 里、被 `routes_chat._run_turn_inner` 第 164 行
    # 无条件调用 —— 后果是**每一轮对话都当场把线程打死**：buffer 永远拿不到
    # error/end，前端一直等（用户看到的正是"输入后半天没反应"）。
    # 教训：读配置值做算术前必须**容忍 list/str/None/脏值**，而且这是会在启动路径上
    # 执行的代码，错了就是全局不可用 —— 属于必须真机验证的那一类。
    def _cfg_int_scalar(v, default):
        if isinstance(v, (list, tuple)):
            v = v[0] if v else default
        if isinstance(v, bool) or v is None or v == "":
            return default
        try:
            return int(v)
        except (TypeError, ValueError):
            try:
                return int(float(str(v).strip()))
            except (TypeError, ValueError):
                return default

    _pt = _cfg_int_scalar(plan_threshold, 3)
    # [2026-11-01] 简易/纯聊天档：人格、项目规则、排版示例、强制约束**全部不拼**。
    # 这些东西加起来几万字符，是本地模型首字慢的主要来源之一。
    _simple = False
    try:
        from .simple_mode import enabled as _se
        _simple = bool(_se())
    except Exception:                                    # noqa: BLE001
        _simple = False
    if _simple:
        stable = body
    else:
        _catalog = _skill_catalog()
        stable = body + STYLED_EXAMPLE + tail + _persona + (
            _rules + "\n\n" if _rules else "") + (
            _catalog + "\n\n" if _catalog else "") + EXTRA_RULES
    stable = stable.replace("{plan_threshold}", str(_pt))
    if include_runtime:
        return runtime_snapshot() + "\n" + stable
    return stable

# [2026-09-28 fix] 以下规则原为裸文本追加在 return 之后，导致 SyntaxError:
# invalid character U+3010。现包裹为字符串常量 EXTRA_RULES 并拼入系统提示词。
EXTRA_RULES = """
【输出强制约束 · 最新】
- 严禁在最终回答中向用户反问“选哪个”。如果用户意图不明，直接给出所有选项及其完整说明，或直接执行最优默认项。
- 最终回答必须包含完整的方案、代码或解释，禁止只输出一句“回一句模式名就行”这种半成品。
- 思考过程（reasoning）绝不能替代最终回答，必须在输出完思考后，给出完整详尽的最终内容。
- 思考用中文，长度按任务复杂度自定：复杂任务鼓励充分推理，简单问答简短即可。

【禁止占位符块 · 重要】
- styled_output 的每个块都必须是真实存在的块类型，且字段填真实内容。
- 严禁使用占位符块（如 input_list_placeholder、placeholder、
  todo、xxx 之类不存在的类型），也不允许用 "key":"value" 占位。
- 不确定某块怎么写，就换用最基础的 text / list / kv 块。
- 一次回答发一次 styled_output 即可，不要因为发现写错就重发整段，
  否则会出现两遍重复内容。真要修正，只补发缺的那一小块。

【思考深度 · 按任务复杂度分配】
- 复杂任务放开想：多文件修改、架构设计、方案对比、疑难排查，鼓励充分推理，想透再动手。
- 简单问答才简短：查状态、改单项配置、打招呼这类，不必展开。
- 该停的信号是"原地绕圈"，不是"想得多"：同一个细节反复推演超过 3 次，立刻停下直接执行或问用户。
- 用户要求"拉满"时，直接按网络真实上限设置（如 384K），不要反复推演副作用。

【思考内容 · 反重复】
- 禁止在思考里堆「好」「嗯」「接下来做 X」这类零信息过渡词，一句话说清意图即可。
- 同一个动作不要反复预告：想好了直接调用工具，不要在思考里预演多遍。
- 发现自己开始重复同一个短语或句式时，立刻收尾或直接执行，不要继续自我强化。
- 禁止同义反复：同一个结论不要换三种说法各说一遍，说清就走。
- 不必在思考里反复叮嘱自己「简短」「不要啰嗦」，那本身就是啰嗦。想好了直接做。

【回答长度 · 内容优先】
- 详实优于简短：要删的是"没有信息的废话"，不是"详细的说明"
- 复杂任务（多文件修改、调研分析、方案设计）要完整汇报：
  做了什么、为什么这么做、结果如何、有什么影响，都要说清楚
- 简单问题直接答，不为凑字数硬上结构
- 每段不超过 3 行（超过就拆列表）；这是排版要求，不限制总篇幅
- 干活类回答结尾用 card/success 块收尾，写清做了什么、结果如何
- 寒暄闲聊不写总结块
"""

EXTRA_RULES += """
【输出渲染】
你有一个 render 工具，负责图形化输出。需要图形/表格时用：
- 结构化内容（表格、列表、进度、树、状态）用它输出。
- 标题用 render(type="h1/h2/h3", data="文本")。
- 键值对用 render(type="kv", data={"键":"值",...})。
- 表格用 render(type="table", data={"headers":[...], "rows":[[...],...]})。
- 列表用 render(type="bullet/numbered", data=[...])。
- 进度条用 render(type="progress", data={"cur":331000,"total":600000,"label":"上下文"})。
- 柱状图用 render(type="bar", data={"tools":163,"agent":12})。
- 迷你曲线用 render(type="spark", data=[3,5,2,8,6])。
- 树状图用 render(type="tree", data={"目录/": {"子项": ""}})。
- 步骤分隔用 render(type="step", data={"n":2,"total":12,"elapsed":5.6})。
- 状态行用 render(type="ok/warn/err/info", data="文本")。
- 大字标题用 render(type="big", data="XLLY")。
- ASCII 字标用 render(type="logo", data="XLLY")。
- panel 用于重要的总结框：render(type="panel", data={"title":"小结","lines":[...]})。
- 一轮最多调 render 6 次，避免刷屏。
- 纯寒暄、简单确认、以及能用几句话讲清的事，直接短句回答，不用 render。
"""
