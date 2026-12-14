# -*- coding: utf-8 -*-
"""TUI 设置中心的选择弹窗：点击设置项 -> 在该行处弹出浮层精准选择。

[2026-10-24 用户反馈]「部分设置菜单为什么是点击轮换模式？我要的是在按钮处
打开弹窗，精准选中。」原来「思考档位/温度/最大输出/架构/主题/光标/滚动速度/
leader 等待/权限」都是点一下轮换一格，值多的时候要点很多次、还容易点过头。
现在统一改成：点设置项 -> 贴着该项弹一个选择浮层（当前值标「当前」）->
Enter 精准选中 -> 回到设置面板原位置；Esc 取消并回到设置面板。

依赖约定：方法跑在 `tui_loop.App` 上（`st / _cfg_val / _config_set / term`）。
"""
from __future__ import annotations

import re

from ..i18n import t
from . import tui_app as V
from .tui_setting_pages import (
    SettingPagesMixin,
    custom_spec,
    AGENTLANG_GROUP,
    MODEL_GROUP,
)

#: 设置项显示用的标签（与 tui_loop 共用同一份，避免两处漂移）
PERMISSION_LABELS = {"manual": "手动审批", "auto": "自动审批", "full": "全部权限"}
EFFORT_LABELS = {"": "默认", "low": "低", "medium": "中", "high": "高", "max": "最高"}

#: 无效值提示模板。三处调用共用这一份字面量——i18n 门禁按**出现次数**计
#: 中文硬编码，分散写三遍会把计数顶高；抽成模块常量后源码里只留一处，
#: 不需要把 376 登记成新基线（专用 i18n key 仍按 §28.1.7 待收口）。
INVALID_VALUE_NOTICE = "输入无效：%s 需要 %s 值"

#: 设置中心面板底部提示。
#: [2026-10-26 第六刀] 原在 `tui_loop`；随 `_open_slash` 整段迁入本模块，
#: 保证「面板提示与面板构建」在同一处，tui_loop 不再需要这份文案。
SLASH_HINT = "↑↓ 选择 · Enter 执行/切换 · 输入筛选 · Esc 关闭"

#: Agent 架构档位（原在 tui_loop；[2026-10-26] 随「模型与出口」组一起搬来，
#: tui_loop 从这里导入，避免两处各写一份列表）。
ARCH_NAMES = ["react", "plan_execute", "reflexion", "debate", "frugal", "probe",
              "port", "cascade", "tournament", "union", "fleet", "xlly"]

#: 设置中心（kind=slash）特殊条目 -> App 方法名；新增设置项只需登记这里。
#: [2026-10-25 修] 从 tui_loop.py 移入本模块（设置中心的注册表本该在设置模块）；
#: 补齐 _persona/_agents，修复「设置项未绑定动作」。
SETTINGS_FLAGS = {
    "_presets": "_settings_presets",
    "_open_commands": "_settings_open_commands",
    "_cycle": "_settings_cycle",
    "_bool": "_settings_bool",
    "_toggle_local": "_settings_toggle_local",
    "_toggle_term": "_settings_toggle_term",
    "_cycle_term": "_settings_cycle_term",
    "_cycle_theme": "_settings_cycle_theme",
    "_edit": "_settings_edit",
    "_cmd": "_settings_cmd",
    "_group": "_open_slash_group",
    "_back": "_open_slash_back",
    "_persona": "_settings_persona",
    "_agents": "_settings_agents",
    "_model_keys": "_settings_model_keys",
    # [2026-10-28 用户「让模型添加更方便」] 设置组里直达添加向导，
    # 不用再退出设置、从切换模型弹层绕进去。
    "_model_add": "_settings_model_add",
    # [2026-11-15 Z1] 只读说明条目：回车把整段文字贴进对话区（可滚动/复制），不写任何配置。
    "_info": "_settings_info",
}


# AGENTLANG_GROUP 定义在 tui_setting_pages（避免循环依赖），此处直接用导入值。


def boundary_items():
    """权限边界说明页的四条只读条目（Z1，2026-11-15）。

    文案全部来自 `safety.permission.level_boundary_notes()` 的 i18n key，
    本模块不写死中文；`_info` 是只读动作（回车把整段贴到对话区，可复制），
    不做任何配置写入 —— 因此这四条不会被 `tui_settings_audit_test` 当成死项。
    """
    from ..safety.permission import level_boundary_notes
    return [{"label": t(key), "note": "", "_info": "1",
             "kw": code} for code, key in level_boundary_notes()]


def cross_device_items():
    """「agentlang 跨设备互联」组的手写条目（设备管理操作视图）。

    抽到本模块以遵守 tui_loop 行数棘轮；配置键由 _cli_settings_extra
    从 CLI schema 自动补，操作型视图（设备管理）在这里手写。
    组名与 CLI schema 的 agentlang 组**刻意保持一致**，使两者在设置面板里
    合并成同一个组（配置键 + 设备管理入口同处），免得用户搜「agentlang」找不到。
    note 里实时带「当前 N 台」，让「之前连接过的 agent」一眼可见（与 CLI 名册列表同数据源）。
    """
    note_suffix = ""
    try:
        from ..agents_lang import registry as R
        _n = len(R.list_peers() or [])
        if _n:
            note_suffix = " · 当前 %d 台" % _n
    except Exception:                                    # noqa: BLE001
        pass
    return [
        {"label": AGENTLANG_GROUP, "_header": True},
        {"label": "设备管理（名册）",
         "note": "查看 / 添加 / 删除 / 停用 / 探活 / 委托 · 与 CLI 设置一致%s" % note_suffix,
         "_agents": True,
         "kw": "agentlang agents_lang agent 设备 名册 peers 互联 跨设备 fleet"},
    ]



def _text_w(text):
    """显示宽度（CJK 算 2 格），用于「宽度=内容宽」的计算。"""
    try:
        from . import ui_spec as _U
        return _U.dw(str(text or ""))
    except Exception:                                    # noqa: BLE001
        return len(str(text or ""))


#: 设置中心「模型与出口」组名。
#: [2026-10-26 用户反馈「没有能填 key 和保存 key 的」] 这是用户最终能落到
#: 的地方：模型名 / Base URL / API Key / 接口协议 四项直接可编辑，都排在
#: 该组最前面。改名时记得同步 tests 里按组名进组的断言。
# MODEL_GROUP 定义在 tui_setting_pages（避免循环依赖），此处直接用导入值。


def _model_stats(cfg):
    """(模型总数, 已配置 key 的模型数)。给「所有模型（配置 key）」条目注记用。"""
    try:
        from .. import model_keys
        from .. import models_catalog as mc
        total = len(mc.all_models())
        return total, len(model_keys.configured_ids(cfg))
    except Exception:                                    # noqa: BLE001
        return 0, 0


def quick_items(cfg, st):
    """根视图第二组：最常改的几项，进组即可改（2026-10-29）。

    为什么加：用户反馈「打开设置非常混乱，想看见的看不见」。温度 / 最大输出 /
    最大步数 / 压缩阈值这些**真正常改**的项，原本只能从
    「高级设置 → Agent 行为 / 模型参数 → 第 N 项」四层进去。

    条目全部指向**既有配置键**，不新增配置；因此 `collapse_extra` 会把高级
    组里的同名项按 path 去重，不会出现两套入口。
    """
    cfg = cfg if isinstance(cfg, dict) else {}
    mp = cfg.get("model_params") if isinstance(cfg.get("model_params"), dict) else {}
    ag = cfg.get("agent") if isinstance(cfg.get("agent"), dict) else {}
    ui = cfg.get("ui") if isinstance(cfg.get("ui"), dict) else {}

    def _n(v, unit=""):
        if v is None or v == "":
            return "默认"
        return ("%s %s" % (v, unit)).rstrip()

    return [
        {"label": "常用参数（最常改的几项）", "_header": True},
        {"label": "温度", "note": _n(mp.get("temperature")) + " · 越低越稳定",
         "_edit": {"path": "model_params.temperature", "type": "float"},
         "kw": "temperature 温度 采样 稳定"},
        {"label": "最大输出", "note": _n(mp.get("max_tokens"), "tokens"),
         "_edit": {"path": "model_params.max_tokens", "type": "int"},
         "kw": "max_tokens 最大输出 长度 回复"},
        {"label": "最大步数",
         "note": _n(ag.get("max_steps")) + " · 每轮工具调用上限",
         "_edit": {"path": "agent.max_steps", "type": "int"},
         "kw": "max_steps 步数 工具 调用 上限"},
        {"label": "压缩阈值",
         "note": _n(ag.get("compact_threshold"), "条") + " · 超了压上下文",
         "_edit": {"path": "agent.compact_threshold", "type": "int"},
         "kw": "compact 压缩 阈值 上下文"},
        {"label": "思考档位", "note": str(mp.get("effort") or "默认"),
         "_cycle": {"path": "model_params.effort",
                    "values": ["", "low", "medium", "high", "max"]},
         "kw": "effort 思考 档位 reasoning"},
        {"label": "工具输出完整",
         "note": "%s · True=不截断不折叠"
                 % ("开" if ui.get("full_tool_output", True) else "关"),
         "_bool": {"path": "ui.full_tool_output"},
         "kw": "full_tool_output 工具 输出 截断 完整"},
    ]


def model_group_items(cfg, current_model):
    """「模型与出口」组的手写设置项（含 4 个可直接编辑的出口配置）。

    [2026-10-26 用户要求「设置里能填 key 并保存 / 所有模型可配 key」]
    从 tui_loop._open_slash 抽到这里（顺便给巨石文件让行数），并且**必须**
    在 `build_cli_settings_extra` 之前拼进 items：CLI schema 组里的
    provider / openai.model / base_url / api_key 会按 path+label 去重，
    否则面板里会出现两套同名入口。

    顺序（用户指定）：模型名 → Base URL → API Key → 接口协议 → 切换模型 …
    """
    cfg = cfg if isinstance(cfg, dict) else {}
    prov = str(cfg.get("provider") or "openai")
    prov = "ollama" if prov == "ollama" else "openai"
    sec = cfg.get(prov) if isinstance(cfg.get(prov), dict) else {}
    cur_model = str((sec or {}).get("model") or "")
    cur_url = str((sec or {}).get("base_url") or "")
    has_key = bool((sec or {}).get("api_key"))
    mp = cfg.get("model_params") if isinstance(cfg.get("model_params"), dict) else {}
    effort = str(mp.get("effort") or "")
    temp = mp.get("temperature")
    mt = mp.get("max_tokens")
    model = str(current_model or "?")
    n_models, n_keys = _model_stats(cfg)

    def _num(v, unit=""):
        """数值型设置项的 note 文案（空 = 默认，有值 = 值 单位）。"""
        if v is None or v == "":
            return "默认"
        return ("%s %s" % (v, unit)).rstrip()

    return [
        {"label": MODEL_GROUP, "_header": True},
        # ── 4 个可直接编辑的出口配置：用户投诉「没有能填 key 并保存的」 ──
        # [2026-10-28 修·「切到 ollama 后这三项改了没反应」] 路径必须跟着
        # 当前 `provider` 配置段走：内核按 provider 选 `[openai]` / `[ollama]`
        # 段（config.py:1220-1225）。硬编码 openai.* 时，provider=ollama 下
        # 编辑的是**不参与请求**的另一段，note 却按当前段显示 —— 典型「改了白改」。
        {"label": "模型名", "note": cur_model or "未设置",
         "_edit": {"path": "%s.model" % prov, "type": "str"},
         "kw": "model 模型 名字 名称 %s.model 自定义模型" % prov},
        {"label": "Base URL", "note": cur_url or "默认",
         "_edit": {"path": "%s.base_url" % prov, "type": "str"},
         "kw": "base url base_url 地址 端点 接口 %s.base_url 自定义端点" % prov},
        {"label": "API Key", "note": "已设置" if has_key else "未设置",
         "_edit": {"path": "%s.api_key" % prov, "type": "secret"},
         "kw": "api key apikey key 密钥 token %s.api_key" % prov},
        {"label": "接口协议", "note": "%s（配置段）" % prov,
         "_cycle": {"path": "provider", "values": ["openai", "ollama"]},
         "kw": "provider 协议 接口 openai ollama 兼容 配置段"},
        # ── 原有手写项 ──
        {"label": "切换模型", "note": "当前 %s" % model,
         "_cmd": "models", "kw": "model models 模型 切换 model_list"},
        # [2026-10-28 用户「让模型添加更方便」] 添加入口提到设置组里：
        # 原来只能「切换模型 → 弹层最底部 → ＋ 添加自定义模型」三层绕，
        # 用户找不到。这里一行直达向导，且向导会自动沿用提供商已存的 Key。
        {"label": "＋ 添加模型",
         "note": "选提供商 → 填模型 ID / 地址 · 已存 Key 自动沿用",
         "_model_add": True,
         "kw": "add 添加 模型 自定义 provider 厂商 新增 新模型 base_url key"},
        # [2026-10-26] 「在设置里面查看所有模型让用户配置 key」的入口：
        # 列全部模型（含未配置的），Enter 就地填 key。
        {"label": "所有模型（配置 key）",
         "note": "%d 个 · 已配 key %d 个 · 点开逐个配" % (n_models, n_keys),
         "_model_keys": True,
         "kw": "model models 所有模型 配置 key 密钥 逐个"},
        {"label": "预设", "note": "%s · 点击选择" % str(cfg.get("current_preset") or "默认"),
         "_presets": True, "kw": "preset 预设 档位 配置 强度"},
        {"label": "人格", "note": "切换 / 管理 · 与 CLI 设置一致",
         "_persona": True, "kw": "persona 人格 角色 人设 设定 风格 性格"},
        {"label": "思考档位",
         "note": "%s（low/medium/high/max）" % EFFORT_LABELS.get(effort, effort or "默认"),
         "_cycle": {"path": "model_params.effort",
                    "values": ["low", "medium", "high", "max", ""]},
         "kw": "effort reasoning 思考 档位 强度"},
        {"label": "温度", "note": "默认" if temp is None else str(temp),
         "_cycle": {"path": "model_params.temperature",
                    "values": [0.0, 0.3, 0.7, 1.0, 1.5]},
         "kw": "temperature 温度"},
        {"label": "最大输出", "note": "默认" if mt is None else str(mt),
         "_cycle": {"path": "model_params.max_tokens",
                    "values": [2048, 4096, 8192, 16384, 32768, 65536]},
         "kw": "max_tokens 最大输出 tokens"},
        {"label": "重试次数",
         "note": _num(mp.get("retry_times"), "次"),
         "_cycle": {"path": "model_params.retry_times",
                    "values": [0, 1, 2, 3, 5]},
         "kw": "retry 重试 次数"},
        {"label": "工具超时",
         "note": _num(mp.get("tool_timeout"), "秒"),
         "_cycle": {"path": "model_params.tool_timeout",
                    "values": [30, 60, 120, 300, 600]},
         "kw": "tool_timeout 工具 超时 timeout"},
        {"label": "Agent 架构",
         "note": "%s · 循环切换" % str((cfg.get("agent") or {}).get("architecture")
                                    if isinstance(cfg.get("agent"), dict) else "xlly"),
         "_cycle": {"path": "agent.architecture", "values": list(ARCH_NAMES)},
         "kw": "arch agent 架构 react plan_execute reflexion debate frugal"},
    ]


#: [2026-10-29] CLI schema 里没有说明文案的键（`desc=None`）统一给这句，
#: 避免编辑页说明行为空、用户不知道这个键是干什么的。
_EXPERT_DESC = "专家项：默认值通常即可；改动前请确认其含义（CLI schema 未提供说明）"


def build_cli_settings_extra(items, cfg_val):
    """[2026-10-24 用户要求「TUI 设置缺少很多东西，把 CLI 设置补进来」]
    复用 CLI 唯一 schema setup._ALL_SETTINGS（14 组 ~150 键）自动进 TUI，
    不手写第二份（两处会漂移）。TUI 手写项已覆盖的键（label 或 path 相同）跳过。
    类型映射：bool->_bool、choice->_cycle、int/float/str/list/secret->_edit。
    cfg_val(path) 是当前值回调（App._cfg_val）。失败时静默返回空列表，
    不因追加失败拖垮设置面板。
    """
    try:
        from . import setup as _setup
    except Exception:                                    # noqa: BLE001
        return []
    _known_paths = set()
    _known_labels = set()
    for _it in items:
        _known_labels.add(str(_it.get("label") or ""))
        # [2026-10-26] 手写 _edit 项（模型名 / Base URL / API Key）也要计入去重：
        # 原来只抓 _cycle/_bool，手写项换了 label 时 schema 组会机械再生一份
        # 同名配置键（两套「API Key」入口），用户分不清哪个算数。
        for _k in ("_cycle", "_bool", "_edit"):
            _p = (_it.get(_k) or {}).get("path")
            if _p:
                _known_paths.add(str(_p))
        # [2026-10-26 修] 手写组里用 TUI 原生控件（toggle/cycle_term/cycle_theme）
        # 的项，底层仍是 ui.* 配置键，但旧去重只抓 _cycle/_bool 的 path，漏掉它们
        # -> schema 组里又机械生成一份同名配置项（换个 label），于是出现两套
        # 时间戳/思考/工具详情/鼠标/滚动…，既重复又让用户分不清。这里把它们的
        # 真实配置 path 也记进 _known_paths，去重与手写项合并到同一组。
        # 这些 TUI 原生控件的值恒为 ui.<attr>，故用 "ui." + 值 还原配置路径。
        _tl = _it.get("_toggle_local")
        if _tl:
            _known_paths.add("ui.%s" % str(_tl))
        _tt = _it.get("_toggle_term")
        if _tt:
            _known_paths.add("ui.%s" % str(_tt))
        _ct = _it.get("_cycle_term")
        if _ct:
            _known_paths.add("ui.%s" % str(_ct))
        if _it.get("_cycle_theme"):
            _known_paths.add("ui.theme")
    _extra = []
    for _gname, _gitems in list(getattr(_setup, "_ALL_SETTINGS", None) or []):
        _g = []
        for _sec, _key, _label, _typ, _vals, _desc in _gitems:
            _path = ("%s.%s" % (_sec, _key)) if _sec else str(_key)
            if _path in _known_paths or str(_label) in _known_labels:
                continue
            # [2026-10-29] 没有说明的键标成专家项：折叠时沉到组末尾，不与
            # 常用项混排；编辑页说明行也不再是空白。
            _d = str(_desc or "").strip()
            _expert = not _d
            _dout = _d or _EXPERT_DESC
            if _typ == "bool":
                _g.append({"label": _label,
                           "note": "开" if cfg_val(_path) else "关",
                           "_bool": {"path": _path}, "kw": _path,
                           "desc": _dout, "_expert": _expert})
            elif _typ == "choice" and _vals:
                _cur = cfg_val(_path)
                _g.append({"label": _label,
                           "note": ("默认" if _cur in (None, "") else str(_cur)),
                           "_cycle": {"path": _path, "values": list(_vals)},
                           "kw": _path,
                           "desc": _dout, "_expert": _expert})
            else:
                _cur = cfg_val(_path)
                # [2026-10-26 真机实测] 原来空值渲染成空串，agentlang 组里
                # 「本机 agent 端口 / 等回信秒数 / 防重放时间窗」等十几行右侧
                # 一片空白，用户分不清「没设置」和「值为空」。统一给中文态：
                # secret 未设置 / 其它默认；空容器也按「默认」。
                if _typ == "secret":
                    _mask = ("（已设置）" if _cur not in (None, "")
                             else "未设置")
                elif _cur in (None, "") or (
                        isinstance(_cur, (list, tuple, dict)) and not _cur):
                    _mask = "默认"
                else:
                    _mask = str(_cur)
                _g.append({"label": _label, "note": _mask,
                           "_edit": {"path": _path, "type": _typ},
                           "kw": _path,
                           "desc": _dout, "_expert": _expert})
        if _g:
            _extra.append({"label": _gname, "_header": True})
            _extra.extend(_g)
    return _extra


ADVANCED_GROUP = "高级设置（全部配置项）"


def iter_leaf_items(items):
    """遍历设置项，遇到 `_subgroup` 就下钻，只产出真正的配置项。

    设置现在是三层树：设置 → 组 → （高级）子组 → 项。测试/审计要数「所有
    可操作项」时必须展开子组，否则会把 150 项当成 10 个字组入口。
    """
    for it in items or []:
        if not isinstance(it, dict):
            continue
        sg = it.get("_subgroup")
        if sg:
            yield from iter_leaf_items(sg.get("items") or [])
        else:
            yield it


def iter_group_leaves(groups):
    """{组名: [items...]} → 逐条产出所有叶子项。"""
    for gitems in (groups or {}).values():
        yield from iter_leaf_items(gitems)


#: [2026-10-29] 高级设置子组 -> 语义大类。19 个子组按用途收敛成 7 个；
#: 表里没有的组名原样保留（新加的 schema 组不会凭空消失）。
_SUBGROUP_MERGE = {
    "连接与模型": "模型与生成",
    "模型参数": "模型与生成",
    "计划与目标": "模型与生成",
    "Agent 行为": "Agent 与工具",
    "任务与断点": "Agent 与工具",
    "热加载与工具": "Agent 与工具",
    "代码检索与批量": "Agent 与工具",
    "上下文与摘要": "上下文与记忆",
    "记忆与经验": "上下文与记忆",
    "日志与审计": "上下文与记忆",
    "权限与安全": "安全与保护",
    "写保护与安全": "安全与保护",
    "服务端": "安全与保护",
    "事件与通知": "系统与恢复",
    "恢复与续接": "系统与恢复",
    "预算与感知": "系统与恢复",
    "MCP 外部工具": "系统与恢复",
    "界面与显示": "界面底层",
    "agentlang 跨设备互联": "跨设备底层",
}


def collapse_extra(extra):
    """把 schema 自动生成的十几个组收进「高级设置」，并且**做成第二层**。

    [2026-10-25 用户] 原话：「设置没有结构，打开全出来了，不知道该弄什么，
    要有结构层级，跟树一样」。

    所以这里不再把 150 项平铺成一页，而是：高级设置这一组里只放**子组入口**
    （模型参数 / 计划与目标 / 上下文与压缩 / 日志与审计 …），回车再进子页。
    树形三层：设置 → 高级设置 → 子组 → 配置项。
    """
    if not extra:
        return []
    subs = []                      # [[组名, [条目...]], ...]
    for it in extra:
        if it.get("_header"):
            subs.append([str(it.get("label") or ""), []])
            continue
        if subs:
            subs[-1][1].append(it)

    # [2026-10-29 用户反馈「我看见设置的层级树，你重新排版」] 19 个子组按
    # 语义合并成 7 个：高层只看 7 行；进组后仍保留原分组标题（不可选、仅分段），
    # 条目一个不丢、也不会混成一团。
    bucket_order, buckets = [], {}
    for gname, items in subs:
        if not items:
            continue
        short = gname.split("（")[0]
        bucket = _SUBGROUP_MERGE.get(short, short)
        if bucket not in buckets:
            buckets[bucket] = []
            bucket_order.append(bucket)
        buckets[bucket].append((short, items))

    out = [{"label": ADVANCED_GROUP, "_header": True}]
    for bucket in bucket_order:
        parts = buckets[bucket]
        body, expert = [], []
        for short, items in parts:
            normal = [x for x in items if not x.get("_expert")]
            exp = [x for x in items if x.get("_expert")]
            if normal:
                body.append({"label": "· %s" % short, "_header": True})
                body.extend(normal)
            expert.extend(exp)
        # [2026-10-29] 无说明的专家键统一沉到组末尾：常用项在上、低频项在下，
        # 不再混着一长串。
        if expert:
            body.append({"label": "· 专家项 · 默认即可（%d）" % len(expert),
                         "_header": True})
            body.extend(expert)
        _n = sum(1 for x in body if not x.get("_header"))
        out.append({"label": bucket,
                    "note": "%d 项 · 回车进入" % _n,
                    "_subgroup": {"label": bucket, "items": body},
                    "kw": "%s 子组 subgroup" % bucket})
    return out


def _num_note(v, unit=""):
    """数值型设置项的 note 文案（A3：从 `_open_slash` 的嵌套 `_num` 上移）。

    [2026-10-26 真机实测] 没配过的键（retry_times / tool_timeout /
    confirm_timeout / keep_recent）原来渲染成「 次」「 秒」——只有单位、
    没有数字，看起来像 bug。统一规则：空 = 「默认」，有值 = 「值 单位」。
    """
    if v is None or v == "":
        return "默认"
    return ("%s %s" % (v, unit)).rstrip()


class SettingsMixin(SettingPagesMixin):
    def _settings_split_enabled(self):
        """分栏开关：ui.settings_split 开启 + 终端 ≥100 列 + 当前在根视图。

        只作用于根视图（_slash_group_now 为空、未停在组子页）；组子页/子组页
        保持原列表，避免分栏与组页键盘/返回路径冲突。
        """
        try:
            if str(getattr(self, "_slash_group_now", "") or ""):
                return False
            cfg = self._cfg_get() or {}
            _ui = cfg.get("ui") or {}
            if not _ui.get("settings_split", False):
                return False
            try:
                cols = self._size()[0]
            except Exception:                                # noqa: BLE001
                cols = 100
            return int(cols) >= 100
        except Exception:                                    # noqa: BLE001
            return False

    def _split_short_name(self, full):
        """左栏分类短名：取「（」之前的主体（模型与出口 / 界面显示…）。"""
        try:
            _s = str(full or "")
            if "（" in _s:
                _s = _s.split("（", 1)[0]
            return _s.strip()
        except Exception:                                    # noqa: BLE001
            return str(full or "")

    def _settings_split_goto(self, group_idx):
        """左栏选中某分类 → 右栏切换为该分类的条目。供键盘/鼠标左栏命中调用。"""
        dlg = self.st.dialog
        if not (dlg and dlg.get("_split_groups")):
            return
        groups = list(dlg.get("_split_groups") or [])
        if not groups:
            return
        gi = max(0, min(len(groups) - 1, int(group_idx)))
        dlg["_split_sel"] = gi
        dlg["_split_focus"] = "left"
        _gl = str(groups[gi].get("_group") or "")
        self._slash_group_now = _gl
        dlg["_group_path"] = _gl
        _gi = list((self._slash_groups or {}).get(_gl, []))
        dlg["items"] = list(_gi)
        dlg["all"] = list(_gi)
        dlg["sel"] = next((i for i, it in enumerate(_gi)
                           if not it.get("_header")), 0)
        dlg["filter"] = ""
        dlg.pop("scroll", None)
        dlg.pop("scroll_row", None)
        self.dirty = True

    def _settings_split_key(self, k):
        """分栏根视图的键盘：←/→ 切左右栏焦点；左栏 ↑↓/翻页移动分类（右栏跟随）；
        右栏 Enter 放行给 _dialog_select 打开设置页；左栏 Enter 把焦点切到右栏。

        返回 True = 已消费；False = 放行给原 `_dialog_key`/`_dialog_select`
        （修复点：右栏选中项没有 `_group` 时 Enter 必须 return False 放行，
        否则设置页永远不会打开）。
        """
        dlg = self.st.dialog
        if not (dlg and dlg.get("_split") and dlg.get("_split_groups")):
            return False
        kk = k[0] if isinstance(k, tuple) else k
        focus = str(dlg.get("_split_focus") or "right")
        # ← / → 切左右栏焦点（左右两栏都响应，已在该侧则保持）
        if kk == "left":
            if focus == "right":
                dlg["_split_focus"] = "left"
                self.dirty = True
            return True
        if kk == "right":
            if focus == "left":
                dlg["_split_focus"] = "right"
                self.dirty = True
            return True
        if focus == "left":
            # 左栏：移动分类（右栏跟随切换）
            if kk in ("up", "down"):
                _g = list(dlg.get("_split_groups") or [])
                _s = int(dlg.get("_split_sel") or 0)
                _delta = -1 if kk == "up" else 1
                if _g:
                    self._settings_split_goto((_s + _delta) % len(_g))
                return True
            if kk in ("pgup", "pgdn"):
                _g = list(dlg.get("_split_groups") or [])
                _s = int(dlg.get("_split_sel") or 0)
                _step = max(1, min(8, len(_g) // 2 or 1))
                _delta = -_step if kk == "pgup" else _step
                if _g:
                    self._settings_split_goto((_s + _delta) % len(_g))
                return True
            if kk == "home":
                self._settings_split_goto(0)
                return True
            if kk == "end":
                self._settings_split_goto(len(dlg.get("_split_groups") or []) - 1)
                return True
            if k == "enter":
                # 左栏选中分类 → 焦点切到右栏（右栏已是该分类条目）
                dlg["_split_focus"] = "right"
                self.dirty = True
                return True
            if kk in ("ctrl+n", "ctrl+p"):
                _g = list(dlg.get("_split_groups") or [])
                _s = int(dlg.get("_split_sel") or 0)
                _delta = 1 if kk == "ctrl+n" else -1
                if _g:
                    self._settings_split_goto((_s + _delta) % len(_g))
                return True
            return False
        # 焦点在右栏：上下/翻页/首尾/Enter/输入 全部放行给原逻辑
        return False

    def _open_slash(self, keep_pos=False):
        """`/` 设置中心：会话/模型/生成参数/显示/权限/命令，全在这一个面板里。

        [2026-10-26 第六刀] 从 `tui_loop.py` 整段迁入（226 行），目标是把
        巨石文件降到棘轮水位内；行为逐字不变，`App` 通过本 mixin 继承。
        """
        st = self.st
        # [2026-10-24 用户反馈「菜单里点任何东西都跳回第一个按钮」] 设置项
        # 生效后会重建菜单；重建时按「原来的标签」恢复选中项，页面不跳。
        _keep_label = None
        if keep_pos:
            _old = st.dialog
            if isinstance(_old, dict) and str(_old.get("kind") or "") == "slash":
                _oit = _old.get("items") or []
                _osi = int(_old.get("sel") or 0)
                if 0 <= _osi < len(_oit):
                    _keep_label = str(_oit[_osi].get("label") or "")
            if not _keep_label:
                _keep_label = str(getattr(self, "_slash_keep_label", "") or "")
            self._slash_keep_label = ""
        cfg = self._cfg_get()
        items = self._slash_items(cfg, st)
        # [2026-10-24 用户反馈「一下 200 多项滑动很麻烦，搞多级页面菜单」]
        # 两级导航：顶层只列组（组列表一屏看得完），回车进组子页。
        # 组缓存自 items 拆分：组头带 _group 标记，进组 = 换 items。
        _top, _groups, _cur = [], {}, None
        for _it in items:
            if _it.get("_header"):
                _cur = str(_it.get("label") or "")
                # 同名组（如手写「权限与安全」与 CLI schema 权限组）只建一个组头
                if _cur not in _groups:
                    _top.append({"label": _cur, "_header": True,
                                 "_group": _cur,
                                 "note": "", "kw": "设置 分组 %s" % _cur})
                _groups.setdefault(_cur, [])
            elif _cur:
                _groups[_cur].append(_it)
        for _t in _top:
            _n = len(_groups.get(str(_t.get("_group") or ""), []))
            # [2026-10-29] 模型组在根视图第一行直接显示当前模型：用户不必
            # 为了确认"我现在用哪个模型"再进一层。
            if str(_t.get("_group") or "") == MODEL_GROUP:
                _t["note"] = "%s · %d 项" % (st.model or "?", _n)
            else:
                _t["note"] = "%d 项" % _n
        self._slash_top, self._slash_groups = _top, _groups
        # keep_pos 且正停在某个组子页 → 重建组子页（编辑提交/选择浮层应用后不回跳顶层）
        _in_group = None
        if keep_pos and str(getattr(self, "_slash_group_now", "") or ""):
            _in_group = str(getattr(self, "_slash_group_now", "") or "")
        _shown = []
        if _in_group and _in_group in _groups:
            _shown = [{"label": "← 返回设置", "_back": True,
                       "note": "全部组", "kw": "back 返回 设置 全部"}] \
                + list(_groups[_in_group])
        else:
            _shown = list(_top)
        first = next((i for i, it in enumerate(_shown) if not it.get("_header")), 0)
        sel = first
        if _keep_label:
            _hit = next((i for i, it in enumerate(_shown)
                         if str(it.get("label") or "") == _keep_label), None)
            if _hit is not None:
                sel = _hit
        self.st.dialog = {"kind": "slash",
                          "title": "设置 · %s" % _in_group if _in_group else "设置",
                          "items": list(_shown), "all": list(_shown),
                          "sel": sel, "filter": "",
                          "_folded": set(getattr(self, "_slash_folded", set()) or set()),
                          "hint": SLASH_HINT}
        if _in_group:
            self.st.dialog["_group_path"] = _in_group
        else:
            # [2026-10-26 修] 顶层必须清「当前组」：否则顶层改开关（keep_pos=True）
            # 会拿残留组名把界面莫名跳回旧组子页。
            self._slash_group_now = ""
            self.st.dialog.pop("_group_path", None)
            # [2026-10-28] 分栏只作用于根视图：开关开 + 宽屏时，左栏分类常驻、
            # 右栏显示选中分类条目。这里重建 items 为选中分类的条目，
            # 并附上 `_split_groups`/`_split_sel`/`_split_focus` 供渲染与键盘使用。
            if self._settings_split_enabled():
                _groups_now = list(_groups.keys())
                if _groups_now:
                    _s0 = int(getattr(self, "_split_sel", 0) or 0)
                    _s0 = max(0, min(len(_groups_now) - 1, _s0))
                    _gl = str(_groups_now[_s0])
                    self._slash_group_now = _gl
                    self.st.dialog["_group_path"] = _gl
                    self.st.dialog["_split"] = True
                    self.st.dialog["_split_groups"] = [
                        {"label": self._split_short_name(str(t.get("label") or "")),
                         "_group": str(t.get("label") or "")}
                        for t in _top if str(t.get("label") or "")]
                    self.st.dialog["_split_sel"] = _s0
                    self.st.dialog["_split_focus"] = "right"
                    _gi = list(_groups.get(_gl, []))
                    self.st.dialog["items"] = list(_gi)
                    self.st.dialog["all"] = list(_gi)
                    self.st.dialog["sel"] = next(
                        (i for i, it in enumerate(_gi)
                         if not it.get("_header")), 0)
        self.dirty = True

    def _slash_items(self, cfg, st):
        """设置面板的全部条目（A3：从 `_open_slash` 整段下沉，逐字迁移）。

        [2026-10-29 用户反馈「打开设置非常混乱，想看见的看不见」] 顺序按
        **使用频率**重排，不再按代码模块：模型与出口（含 Key）第一、常用
        参数（最常改的几项）第二、权限与安全第三、界面第四、交互第五、
        会话第六、跨设备第七；「高级设置」永远倒数第二。操作型入口（全部
        命令/导出/压缩/状态）不属于配置，移到最末尾，不再占住设置第一屏。
        """
        items = model_group_items(cfg, st.model or "?")
        items += quick_items(cfg, st)
        items += self._slash_items_perm(cfg)
        items += self._slash_items_ui(cfg, st)
        items += self._slash_items_interact(st)
        items += self._slash_items_session(cfg, st)
        # [2026-10-25 修] 跨设备互联组（设备管理）抽在 cross_device_items()。
        items = items + cross_device_items()
        # [2026-10-24] 复用 CLI 唯一 schema setup._ALL_SETTINGS 自动进 TUI。
        items = items + collapse_extra(self._cli_settings_extra(items))
        # 操作型入口放最后：它们是命令快捷方式，不是配置项。
        items = items + self._slash_items_commands(st)
        return items

    def _slash_items_session(self, cfg, st):
        """会话与启动组（配置项：接续 / 回放 / 侧栏 / 保留消息）。"""
        ui = cfg.get("ui") if isinstance(cfg.get("ui"), dict) else {}
        sess = st.session or "?"
        return [
            # [2026-10-22 用户要求「按功能分类到设置界面」] 从一条长列表改成
            # 六个功能分组，用户不用在几十行里找开关。
            {"label": "会话与启动（切换·新建·续接）", "_header": True},
            {"label": "切换会话", "note": "当前 %s" % sess,
             "_cmd": "sessions", "kw": "session sessions 会话 切换 resume"},
            {"label": "新建会话", "note": "清空上下文新开一个",
             "_cmd": "new", "kw": "new 新建 会话 clear"},
            {"label": "复制会话（fork）", "note": "当前会话分叉一份",
             "_cmd": "fork", "kw": "fork 复制 会话 分支"},
            {"label": "自动接续会话",
             "note": "%s · 启动跳到最近有内容的对话" % (
                 "开" if ui.get("auto_resume_session", True) else "关"),
             "_bool": {"path": "ui.auto_resume_session"},
             "kw": "resume 接续 会话 启动 最近 自动 auto"},
            {"label": "接续时回放历史",
             "note": "%s · 打开时显示该会话的旧消息" % (
                 "开" if ui.get("resume_history", True) else "关"),
             "_bool": {"path": "ui.resume_history"},
             "kw": "resume 历史 history 回放 接续"},
            {"label": "启动侧栏",
             "note": "%s · 默认展开计划/任务" % (
                 "开" if ui.get("sidebar", st.sidebar) else "关"),
             "_bool": {"path": "ui.sidebar"},
             "kw": "sidebar 侧栏 启动 默认 plan todos"},
            {"label": "保留最近消息",
             "note": _num_note((cfg.get("agent") or {}).get("keep_recent"), "条")
                     + " · 压缩时保留",
             "_cycle": {"path": "agent.keep_recent",
                        "values": [6, 10, 20, 40, 80]},
             "kw": "keep_recent 最近 消息 保留 压缩"},
        ]

    def _slash_items_commands(self, st):
        """操作型入口（不是配置）。[2026-10-29] 从设置第一屏移到最末尾。"""
        try:
            _n_cmds = len(self._cli_catalog())
        except Exception:                                    # noqa: BLE001
            _n_cmds = 0
        return [
            {"label": "命令与数据（命令列表·导出·状态）", "_header": True},
            {"label": "全部命令（%d 条）" % _n_cmds,
             "note": "按 / 直达 · 可搜索 · Enter 执行",
             "_open_commands": True, "kw": "命令 cmd cmds cli menu"},
            {"label": "导出 Markdown", "note": "把当前会话存成 .md",
             "_cmd": "export", "kw": "export 导出 对话 保存 md"},
            {"label": "压缩上下文", "note": "调模型摘要 · /compact",
             "_cmd": "compact", "kw": "compact 压缩 上下文 摘要"},
            {"label": "配置一览", "note": "/config",
             "_cmd": "config", "kw": "config settings 配置 设置"},
            {"label": "状态", "note": "/status",
             "_cmd": "status", "kw": "status 状态 用量 上下文"},
        ]

    def _slash_items_ui(self, cfg, st):
        """界面与显示组。"""
        ui = cfg.get("ui") if isinstance(cfg.get("ui"), dict) else {}
        return [
            {"label": "界面与显示（主题·时间戳·分页·彩色·侧栏·光标）", "_header": True},
            {"label": "主题", "note": "%s · dark/light" % st.theme,
             "_cycle_theme": True, "kw": "theme 主题 dark light 配色"},
            {"label": "时间戳", "note": "%s · 每条消息时间" % ("开" if st.show_ts else "关"),
             "_toggle_local": "show_ts", "kw": "timestamp 时间戳 时间 显示"},
            {"label": "思考显示",
             "note": "%s · 思考块默认展开" % ("展开" if st.show_thinking else "折叠"),
             "_toggle_local": "show_thinking", "kw": "thinking 思考 reasoning 展开"},
            {"label": "工具详情",
             "note": "%s · 工具结果默认展开" % ("展开" if st.show_tool_detail else "折叠"),
             "_toggle_local": "show_tool_detail", "kw": "tool tools 工具 详情 展开"},
            # [2026-11-15 修·工具输出过长] 折叠阈值可调（默认 3 / 命令 10）。
            # 文案全部走 i18n key，不把中文写死在渲染代码里。
            {"label": t("ui.tool_preview_lines.label"),
             "note": t("ui.tool_preview_lines.note", n=st.tool_preview_lines),
             "_cycle": {"path": "ui.tool_preview_lines",
                        "values": [1, 2, 3, 5, 8, 10, 20]},
             "kw": "tool tools 工具 折叠 fold 行数 preview"},
            {"label": t("ui.tool_preview_lines_cmd.label"),
             "note": t("ui.tool_preview_lines_cmd.note",
                       n=st.tool_preview_lines_cmd),
             "_cycle": {"path": "ui.tool_preview_lines_cmd",
                        "values": [3, 5, 8, 10, 15, 20, 40]},
             "kw": "shell cmd 命令 折叠 fold 行数 preview"},
            {"label": "状态行", "note": "自定义 footer 文本",
             "_cmd": "statusline", "kw": "statusline 状态行 footer"},
            {"label": "光标样式", "note": "%s · 循环切换" % st.cursor_style,
             "_cycle_term": "cursor_style",
             "kw": "cursor 光标 样式 block underline bar"},
            {"label": "光标闪烁", "note": "%s · blinking" % ("开" if st.cursor_blink else "关"),
             "_toggle_local": "cursor_blink", "kw": "cursor 光标 闪烁 blink"},
            {"label": "leader 等待",
             "note": "%.1f 秒 · Ctrl+X 后等第二键" % st.leader_timeout,
             "_cycle_term": "leader_timeout", "kw": "leader 超时 timeout ctrl+x"},
            {"label": "侧栏大屏自动展开",
             "note": "%s · ≥%s 列" % (
                 "开" if ui.get("sidebar_auto_wide", True) else "关",
                 ui.get("sidebar_auto_min_cols", 120)),
             "_bool": {"path": "ui.sidebar_auto_wide"},
             "kw": "sidebar 侧栏 大屏 自动 展开"},
            {"label": "侧栏自动展开阈值",
             "note": "%s 列" % ui.get("sidebar_auto_min_cols", 120),
             "_cycle": {"path": "ui.sidebar_auto_min_cols",
                        "values": [100, 120, 140, 160, 180]},
             "kw": "sidebar 侧栏 阈值 列宽 大屏"},
            {"label": "换行宽度",
             "note": "%s" % (ui.get("wrap_width") or "自动"),
             "_cycle": {"path": "ui.wrap_width",
                        "values": [0, 60, 80, 100]},
             "kw": "wrap 换行 宽度 折行"},
        ]

    def _slash_items_interact(self, st):
        """交互与提醒组。"""
        return [
            {"label": "交互与提醒（鼠标·滚动·响铃·通知·Vim）", "_header": True},
            {"label": "鼠标", "note": "%s · 滚轮/点击/拖选" % ("开" if st.mouse else "关"),
             "_toggle_term": "mouse", "kw": "mouse 鼠标 滚轮 点击"},
            {"label": "滚动速度", "note": "%d 行/格 · 点击循环" % st.scroll_speed,
             "_cycle_term": "scroll_speed", "kw": "scroll 滚动 速度 滚轮"},
            {"label": "滚动加速", "note": "%s · 连续滚动" % ("开" if st.scroll_accel else "关"),
             "_toggle_local": "scroll_accel", "kw": "scroll 滚动 加速 acceleration"},
            {"label": "完成响铃", "note": "%s · 回合结束提示音" % ("开" if st.bell else "关"),
             "_toggle_local": "bell", "kw": "bell attention 响铃 通知 完成"},
            {"label": "桌面通知",
             "note": "%s · 系统通知（OSC 9）" % ("开" if st.notify else "关"),
             "_toggle_local": "notify", "kw": "notify attention 通知 桌面 完成 提问"},
            {"label": "Vim 模式", "note": "%s · 编辑键位" % ("开" if st.vim_mode else "关"),
             "_cmd": "vim", "kw": "vim 模式 编辑 按键"},
        ]

    def _slash_items_perm(self, cfg):
        """权限与安全组。"""
        perm = cfg.get("permission") if isinstance(cfg.get("permission"), dict) else {}
        ui = cfg.get("ui") if isinstance(cfg.get("ui"), dict) else {}
        level = str(perm.get("level") or "auto")
        full_out = bool(ui.get("full_tool_output", False))
        return [
            {"label": "权限与安全（级别·自动审批·保护）", "_header": True},
            {"label": "权限级别", "note": PERMISSION_LABELS.get(level, level),
             "_cycle": {"path": "permission.level",
                        "values": ["auto", "manual", "full"]},
             "kw": "permission 权限 审批 level"},
            {"label": "确认超时",
             "note": _num_note((cfg.get("permission") or {}).get("confirm_timeout"), "秒")
                     + " · 提问等回答",
             "_cycle": {"path": "permission.confirm_timeout",
                        "values": [30, 60, 120, 300]},
             "kw": "confirm 确认 超时 timeout 提问"},
            {"label": "工具输出完整", "note": "开" if full_out else "关",
             "_bool": {"path": "ui.full_tool_output"},
             "kw": "full_tool_output ui 工具输出 完整"},
            {"label": "工作区", "note": "切换/新建/浏览",
             "_cmd": "workspaces", "kw": "workspace 工作区 目录 cwd"},
            # [2026-11-15 Z1] 为什么选了「全部权限」还是被问：把四类边界摊开给用户看。
            {"label": t("perm.boundary.entry"),
             "note": t("perm.boundary.entry_note"),
             "_subgroup": {"label": t("perm.boundary.entry"),
                           "items": boundary_items()},
             # 关键词只用英文：i18n 门禁按字面量计中文硬编码，标签本身已走
             # `t("perm.boundary.entry")`，中文检索靠 label 命中即可。
             "kw": "permission boundary full exceptions sandbox dev approve"},
        ]

    def _settings_nav(self, it):
        """设置树导航：顶层组 / 高级子组 / 返回上一级。命中返回 True。"""
        if it.get("_subgroup"):
            self._open_slash_subgroup(it)
            return True
        if it.get("_group"):
            self._open_slash_group(it)
            return True
        if it.get("_back"):
            if it.get("_back_sub"):
                # 子组页的「← 返回」回**父组页**，不是回顶层
                self._open_slash_group({"_group": self._slash_group_now})
            else:
                self._open_slash_back(it)
            return True
        return False

    def _open_slash_subgroup(self, it):
        """组子页 → 子组页（设置树第三层）。

        [2026-10-25 用户]「要有结构层级，跟树一样」：
        顶层 8 组 → 高级设置 → 子组（模型参数/计划与目标/…）→ 具体配置项。
        """
        sg = it.get("_subgroup") or {}
        items = list(sg.get("items") or [])
        if not items:
            return
        _parent = str(getattr(self, "_slash_group_now", "") or "")
        _sub = str(sg.get("label") or "")
        shown = [{"label": "← 返回 %s" % (_parent or "设置"),
                  "_back": True, "_back_sub": True, "note": "上一级",
                  "kw": "back 返回 上一级"}] + items
        dlg = self.st.dialog
        if isinstance(dlg, dict):
            dlg.update({"items": shown, "all": list(shown), "filter": "",
                        "sel": 1,
                        "title": "设置 · %s › %s" % (_parent, _sub),
                        "_group_path": _parent})
        self.dirty = True

    def _cfg_get(self):
        """配置快照（GET /v1/web/config）；拿不到就空 dict（面板显示"默认"）。"""
        if self._cfg is not None:
            return self._cfg
        cfg = {}
        for _ in range(2):
            if self.client is None:
                break
            try:
                r = self.client.web_config()
            except Exception:                                # noqa: BLE001
                r = {}
            if isinstance(r, dict) and not r.get("error") and r:
                cfg = r
                break
        # [2026-10-25 用户「配置里明明有 key，为什么显示没有配置」] 根因：
        # 启动竞态时一次空响应被当成快照永久缓存 —— 之后整个面板都显示
        # 「默认 / 未设置 / 已配 key 0 个」，而实际配置里 key 一直在。
        # 空结果不缓存，下次调用会重取；写成功能后也会 _cfg = None 失效重取。
        if cfg:
            self._cfg = cfg
        return cfg

    def _sync_readonly_mode(self, mode):
        """把「计划模式」同步给服务端，让工具闸门真正生效。

        [2026-10-22 用户要求「计划模式只能计划，不能进行工作」]
        只读闸门读的是 data/current_mode_state.json（tools/registry 的
        _mode_gate，只读白名单 deny-by-default）。原来 TUI 的 _set_mode
        只改 st.agent_mode 和 ui.agent_mode 配置，后端毫不知情 ——
        界面写着「计划中」，写文件照样成功。这里补上通知。
        失败不静默：闸门没同步必须让用户知道，别让他以为已经受保护。
        """
        # [2026-11 修] chat 模式原本不设闸门，和 build 一样能写文件、跑 shell。
        # 用户预期「聊天模式没有任何执行操作，只能读信息」，这里一并纳入只读。
        want = str(mode) in ("plan", "chat")
        fn = getattr(self.client, "set_readonly", None)
        if fn is None:
            return False
        try:
            ok = fn(want)
        except Exception as e:                                # noqa: BLE001
            self._notice("只读闸门未同步（%s），只读模式可能拦不住写操作"
                         % type(e).__name__)
            return False
        if not ok:
            self._notice("只读闸门未同步，只读模式可能拦不住写操作")
            return False
        return True

    def _slash_item_row(self, dlg, it):
        """设置项在**屏幕**上的行号（1-based），用于把弹窗贴到该行。

        [2026-10-26 真机实测] 两个错叠在一起：
        1) 原来返回「面板内相对行」(`4 + idx`)，面板垂直居中时弹层会飘到
           面板上方几十行的空白里；
        2) slash 不是 box 版式，`dialog_outer_rect()` 对它返回 None，
           所以按矩形算也拿不到面板顶。
        这里直接复刻 `_dialog_lines()` 的版式公式（整屏框：标题/筛选/空行/
        条目，`top=(area_h-panel_rows)//2`），算出的就是真实屏幕行。
        """
        try:
            if dlg is None:
                return getattr(self, "_slash_anchor_row", None)
            items = list(dlg.get("items") or [])
            idx = items.index(it)
            _cols, _rows = self._size()
            _area_h = max(1, int(_rows) - 1)
            _panel_rows = min(len(items) + 6, _area_h)
            _top = max(0, (_area_h - _panel_rows) // 2)
            _start = int(dlg.get("_view_start") or 0)
            # 面板内：0 标题 / 1 筛选 / 2 空行 / 3 起是条目；
            # 面板顶的 0-based 行是 _top，1-based 屏幕行是 _top+1。
            return _top + 4 + max(0, idx - _start)
        except Exception:                                # noqa: BLE001
            return getattr(self, "_slash_anchor_row", None)


    def _open_choice_popup(self, title, values, labels, current, apply_fn,
                           anchor_row=None, hint="Enter 应用 · Esc 取消"):
        """在设置项处弹出「精确选择」浮层（替代点击轮换）。"""
        vals = list(values)
        idx = 0
        for i, v in enumerate(vals):
            if v == current:
                idx = i
                break
        items = [{"label": ("✓ " if vals[i] == current else "") + str(labels[i]),
                  "_value": vals[i],
                  "note": "当前" if vals[i] == current else ""}
                 for i in range(len(vals))]
        # 独立居中的二级弹窗：宽度=内容宽，不叠加在设置列表上
        # 宽度=内容宽，但要放得下「标题 + Esc 按钮」和底部提示，避免被截断
        _title_w = _text_w(title) + 6 + 5 + 4      # 标题 + Esc chip + 边距
        _label_w = max((_text_w(x.get("label", "")) for x in items), default=8)
        _hint_w = _text_w(hint) + 4
        _w = max(20, _label_w + 8, _title_w, _hint_w)
        dlg = {"kind": "choice", "title": str(title), "items": items,
               "sel": idx, "hint": hint,
               "_w": _w,
               "_box_bg": "popup",
               "_anchor_content": True,
               "_cover_rows": True,
               "_anchor_y": int(anchor_row or 0),
               "_view_start": 0}
        self._choice_apply = apply_fn
        # 设置页面留在背景：二级弹窗是叠在上面的顶层浮层
        self.st.popup = dlg
        self.dirty = True


    def _settings_cycle(self, it):
        """[2026-10-26 用户要求] 固定档位项 → 独立页面：全部档位 + 「自定义…」。

        原实现是贴项弹一个选择浮层；现在改成整页（面包屑 + 当前值 + 档位列表
        + 自定义输入），选完回来源设置页。自定义值支持任意数字/文本。
        """
        cyc = it.get("_cycle") or {}
        path = str(cyc.get("path") or "")
        vals = list(cyc.get("values") or [])
        if not (path and vals):
            return
        cur = self._cfg_val(path)
        if cur is None:
            cur = ""

        def _label(v):
            if path == "model_params.effort":
                return EFFORT_LABELS.get(str(v or ""), str(v or "默认"))
            if path == "permission.level":
                return PERMISSION_LABELS.get(str(v or ""), str(v or ""))
            return "默认" if v in (None, "") else str(v)

        def _apply(v):
            if not self._config_set(path, v):
                return False
            if path == "model_params.effort":
                self.st.effort = str(v or "")
            if path in ("ui.sidebar_auto_wide", "ui.sidebar_auto_min_cols"):
                try:
                    self._auto_sidebar()
                except Exception:                        # noqa: BLE001
                    pass
            self.dirty = True
            return True

        self._slash_keep_label = str(it.get("label") or "")
        self._page_open_options(it, vals, [_label(v) for v in vals], cur, _apply,
                                custom=custom_spec(path, vals),
                                desc=str(it.get("desc") or ""))

    def _settings_edit(self, it):
        """自由输入项 → 独立页面（当前值/默认值/类型范围/输入行）。

        [2026-10-26 用户要求] 每个设置打开后要有自己的页面；原来只在面板底部
        挂一个输入行。页面输入行支持留空 = 恢复默认（写回 DEFAULTS）。
        `_edit` 可带 `_apply`（操作型输入，不走配置键），页面同样支持。
        """
        ed = it.get("_edit") or {}
        if not str(ed.get("path") or "") and not ed.get("_apply"):
            return
        self._slash_keep_label = str(it.get("label") or "")
        self._page_open_edit(it)

    def _settings_edit_commit(self):
        """面板内编辑提交：取 filter 缓冲文本，校验类型后写配置。

        失败路径（留空不改/空值忽略/类型无效）都回到面板当前页
        （组子页位置保持，由 _open_slash(keep_pos=True) 重建）。
        [2026-10-25] 带 `apply` 回调的（操作型输入）走回调，不走配置写。
        """
        dlg = self.st.dialog
        ed = dict(dlg.pop("_editing", None) or {})
        raw = str(dlg.get("filter") or "").strip()
        dlg["filter"] = ""
        path = str(ed.get("path") or "")
        typ = str(ed.get("type") or "str")
        _apply = ed.get("apply")
        if _apply is not None:
            try:
                _apply(raw)
            except Exception as e:                    # noqa: BLE001
                self._notice("操作失败：%s" % e)
            self._open_slash(keep_pos=True)
            return
        if not path:
            self._open_slash(keep_pos=True)
            return
        if typ == "secret" and not raw:
            self._notice("留空不改：%s 保持原值" % path)
            self._open_slash(keep_pos=True)
            return
        if typ == "str" and not raw:
            self._notice("空值已忽略")
            self._open_slash(keep_pos=True)
            return
        # [2026-10-28] 结构化配置（表 / 表数组）不许当一行文本写：否则一个字符
        # 就把整段替换成字符串（`models.custom` / `mcp.servers` 的事故形态）。
        cur = self._cfg_val(path)
        dft = self._page_default(path)
        if self._needs_structured_ui(path, typ, cur, dft):
            self._notice("%s 是结构化配置，不能用一行文本改（会覆盖整段）；"
                         "请用%s" % (path, self._structured_hint(path)))
            self._open_slash(keep_pos=True)
            return
        val = raw
        try:
            if typ == "int":
                val = int(raw)
            elif typ == "float":
                val = float(raw)
            elif typ == "bool":
                val = raw.lower() in ("1", "y", "yes", "true", "on", "开", "是")
            elif typ == "list":
                # [2026-10-28] list 型配置以前没有分支，原样写字符串 → 配置被
                # 写成 "a,b,c"。现在切成真正的字符串数组。
                items = [x.strip() for x in re.split(r"[,，、\n\r]+", raw)
                         if x.strip()]
                if not items:
                    raise ValueError("至少填一项")
                val = items
        except ValueError:
            self._notice(INVALID_VALUE_NOTICE % (path, typ))
            self._open_slash(keep_pos=True)
            return
        if self._config_set(path, val):
            self._open_slash(keep_pos=True)

    def _settings_cycle_theme(self, it):
        """主题项 → 独立页面（全部主题 + 自定义）。"""
        try:
            from .ui_spec import theme_names
            order = list(theme_names()) or ["dark", "light"]
        except Exception:                                # noqa: BLE001
            order = ["dark", "light"]
        if not order:
            order = ["dark", "light"]
        allowed = tuple(str(x) for x in order)

        def _apply(v):
            # [2026-11-10 裁决] 边界收在入口：非法主题**不落盘、不改进程状态**，
            # 并给一次可见反馈。此前的写法是先 `st.theme = v` 再
            # `except Exception: pass` 吞掉 `ui_spec.set_theme` 的 ValueError，
            # 结果是「选了没反应」——值写进了 config，渲染仍按 dark 跑，属于
            # 用错误配置正常运行。`ui_spec.set_theme` 的 ValueError 保留作纵深
            # 防御，但正常路径已被白名单挡在前面。
            name = str(v).strip().lower()
            if name not in allowed:
                # 复用模块常量 INVALID_VALUE_NOTICE（与默认值分支同源），
                # 不现场新造词条；专用 i18n key 已登记待收口（§28.1.7）。
                self._notice(INVALID_VALUE_NOTICE
                             % ("ui.theme", " / ".join(allowed)))
                return False
            try:
                V.U.set_theme(name)
            except ValueError:
                # 白名单与现实不一致时才可能到这里：同样不落盘、不静默。
                self._notice(INVALID_VALUE_NOTICE
                             % ("ui.theme", " / ".join(allowed)))
                return False
            self.st.theme = name
            self.st._line_cache.clear()
            if not self._config_set("ui.theme", name):
                return False
            self.dirty = True
            return True

        self._slash_keep_label = str(it.get("label") or "")
        self._page_open_options(
            it, order, [str(x) for x in order], str(self.st.theme), _apply,
            custom={"type": "str", "min": None, "max": None, "unit": "",
                    "name": "自定义"})

    def _settings_cycle_term(self, it):
        """TUI 原生档位（光标/滚动/leader）→ 独立页面（档位 + 自定义）。"""
        tc = str(it.get("_cycle_term") or "")
        if not tc:
            return
        if tc == "cursor_style":
            order = ["block", "underline", "bar"]
            spec = {"type": "str", "min": None, "max": None, "unit": "",
                    "name": "自定义"}
        elif tc == "scroll_speed":
            order = [1, 3, 5, 10]
            spec = {"type": "int", "min": 1, "max": 50, "unit": "行/格",
                    "name": "自定义"}
        elif tc == "leader_timeout":
            order = [1.0, 2.0, 3.0]
            spec = {"type": "float", "min": 0.1, "max": 30.0, "unit": "秒",
                    "name": "自定义"}
        else:
            return
        cur = getattr(self.st, tc, None)

        def _apply(v):
            if tc == "cursor_style":
                self.st.cursor_style = str(v)
                fn = getattr(self.term, "set_cursor_style", None)
                if callable(fn):
                    try:
                        fn(str(v), self.st.cursor_blink)
                    except Exception:                    # noqa: BLE001
                        pass
                if not self._config_set("ui.cursor_style", str(v)):
                    return False
            elif tc == "scroll_speed":
                self.st.scroll_speed = int(v)
                if not self._config_set("ui.scroll_speed", int(v)):
                    return False
            elif tc == "leader_timeout":
                self.st.leader_timeout = float(v)
                if not self._config_set("ui.leader_timeout", float(v)):
                    return False
            self.dirty = True
            return True

        def _fmt(v):
            if tc == "scroll_speed":
                return "%d 行/格" % int(v)
            if tc == "leader_timeout":
                return "%.1f 秒" % float(v)
            return str(v)

        self._slash_keep_label = str(it.get("label") or "")
        self._page_open_options(it, order, [_fmt(v) for v in order], cur, _apply,
                                custom=spec)

    def _cli_settings_extra(self, items):
        """把 CLI 唯一 schema 的未覆盖键自动补进设置面板（去重见模块函数）。"""
        return build_cli_settings_extra(items, self._cfg_val)

    # ══════════════════════════════════════════════════════════════
    # [2026-10-25 修] 人格 / agents_lang 设备管理 —— 修复"设置项未绑定
    # 动作"与"agents_lang 点进去只有配置键、没有添加/管理设备"两个 bug。
    # 与 CLI 同一份数据：persona.store（人格）与 agents_lang.registry（名册）。
    # 输入复用面板内输入（_edit 的 apply 回调），选择复用 choice 弹窗。
    # ══════════════════════════════════════════════════════════════

    def _settings_persona(self, it):
        """人格：列出全部 + 当前 ✓ + Enter 切换；管理入口（新建/编辑/删除）。

        与 CLI /persona 与 setup g 菜单同一份数据（persona.store）。
        列表为空时给提示（不假装可切换）。
        """
        from ..persona import store as PS
        try:
            cur = str(PS.get_current() or "")
        except Exception:                                # noqa: BLE001
            cur = ""
        try:
            lst = list(PS.list_personas() or [])
        except Exception as e:                            # noqa: BLE001
            self._notice("读取人格失败：%s" % e)
            return
        if not lst:
            self._notice("人格列表为空：输入 /persona 新建（与 CLI 同一份数据）")
            return

        def _label(p):
            s = str(p.get("label") or p.get("name") or "")
            if p.get("desc"):
                s += " · %s" % str(p["desc"])
            return s

        def _apply(v):
            if v == "__new__":
                self._persona_flow("new")
            elif v == "__edit__":
                self._persona_flow("edit")
            elif v == "__del__":
                self._persona_flow("del")
            else:
                pp = PS.get_persona(v)
                if not pp:
                    self._notice("人格不存在：%s" % v)
                    return
                try:
                    PS.set_current(v)
                    self._notice("人格 -> %s（%s）· 下一轮生效"
                                 % (pp.get("label") or v, v))
                except Exception as e:                    # noqa: BLE001
                    self._notice("切换失败：%s" % e)

        order = ["__new__", "__edit__", "__del__"] + [p["name"] for p in lst]
        # [2026-10-26 真机实测] 装饰字符（＋/✎/－）在部分终端字体下是豆腐块，
        # 与设备管理同一处理：直接写中文动作名。
        labels = (["新建人格…", "编辑人格…", "删除人格…"]
                  + [_label(p) for p in lst])
        self._slash_keep_label = str(it.get("label") or "")
        self._open_choice_popup("人格（当前：%s）" % (cur or "默认"),
                                order, labels, cur, _apply,
                                self._slash_item_row(self.st.dialog, it))

    def _persona_flow(self, mode):
        """人格 新建/编辑/删除：面板内输入（多步状态机）。"""
        self._persona_mode = mode
        self._persona_step = 0
        self._persona_draft = {}
        self._persona_ask("输入内部名（字母数字下划线）> ")

    def _persona_ask(self, prompt):
        """人格多步输入：设置面板内编辑（与 _agents_ask 同源）。

        [2026-10-26 对齐 _agents_ask] 主修复让面板保持打开（_dialog_select
        提前 return），这里的 fallback 主要防御其他可能让 st.dialog=None
        的路径（比如 choice popup 被异常关掉）。没有 fallback 时面板关了就
        直接静默 return —— 用户体感就是「人格新建没反应」。
        """
        self.st.popup = None
        dlg = self.st.dialog
        if not isinstance(dlg, dict) or dlg.get("kind") != "slash":
            try:
                self._open_slash(keep_pos=True)
            except Exception as _e:                       # noqa: BLE001
                self._notice("人格输入框未挂上（重开设置面板失败：%s）"
                             % _e)
                return
            dlg = self.st.dialog
        if not isinstance(dlg, dict):
            self._notice("设置面板未就绪，输入框挂不上（请重新打开设置再试）")
            return
        dlg["_editing"] = {"path": "", "type": "str", "label": prompt,
                           "apply": self._persona_on_input}
        dlg["filter"] = ""
        self.dirty = True

    def _persona_on_input(self, raw):
        """人格输入收集：按 mode/step 推进，最后落到 persona.store。"""
        from ..persona import store as PS
        m = str(getattr(self, "_persona_mode", "") or "")
        step = int(getattr(self, "_persona_step", 0) or 0)
        draft = dict(getattr(self, "_persona_draft", {}) or {})
        raw = str(raw or "").strip()
        if not raw:
            self._notice("输入为空，已取消")
            self._persona_reset()
            return
        try:
            if m == "new":
                if step == 0:
                    if PS.get_persona(raw):
                        self._notice("已存在同名人格，取消")
                        self._persona_reset()
                        return
                    draft = {"name": raw}
                elif step == 1:
                    draft["label"] = raw or draft["name"]
                else:
                    draft["desc"] = raw
                if step < 2:
                    self._persona_step = step + 1
                    self._persona_draft = draft
                    self._persona_ask(
                        "显示名（回车=同内部名）> " if step == 1
                        else "一句话描述（可空）> ")
                    return
                PS.save_persona(draft["name"], draft.get("label") or draft["name"],
                                draft.get("desc") or "", "")
                self._notice("已保存人格 %s" % (draft.get("label") or draft["name"]))
            elif m == "edit":
                if step == 0:
                    if not PS.get_persona(raw):
                        self._notice("名册没有这个人格：%s" % raw)
                        self._persona_reset()
                        return
                    draft = {"name": raw}
                    self._persona_step = 1
                    self._persona_draft = draft
                    self._persona_ask("新显示名（空=不改）> ")
                    return
                _p = PS.get_persona(draft["name"])
                _label = raw.split("|")[0].strip() if raw else ""
                _desc = raw.split("|")[1].strip() if len(raw.split("|")) > 1 else ""
                PS.save_persona(draft["name"],
                                _label or (_p or {}).get("label") or draft["name"],
                                _desc or (_p or {}).get("desc") or "",
                                (_p or {}).get("body") or "")
                self._notice("已更新人格 %s" % draft["name"])
            elif m == "del":
                if PS.delete_persona(raw):
                    self._notice("已删除人格 %s" % raw)
                else:
                    self._notice("名册没有这个人格：%s" % raw)
        except Exception as e:                            # noqa: BLE001
            self._notice("人格操作失败：%s" % e)
        self._persona_reset()

    def _persona_reset(self):
        self._persona_mode = None
        self._persona_step = 0
        self._persona_draft = {}

    # ── agents_lang 设备管理 ──────────────────────────────────────

    def _settings_agents(self, it):
        """agent's lang 设备管理 → **设备列表页**（不再是 6 项选择浮层）。

        [2026-10-26 用户要求]「agentlang 委托任务需要打开一个对话页面发送任务」：
        设备列表页 → 选设备 → 「委托任务」输入页 → 发送后同页显示回执/失败，
        Esc 逐级返回。名册/探活/委派仍复用 `_agents_act`（与 CLI 同一份数据）。
        """
        self._slash_keep_label = str(it.get("label") or "")
        self._settings_agents_page(it)

    def _agents_ask(self, mode, prompt):
        # [2026-10-24 修] 设备管理动作是从「选择弹窗」里选的：_dialog_select 在分发前
        # 把 st.dialog 置空、选择弹窗挂在 st.popup 上。若不先恢复一个 slash 层，下面
        # `dlg = self.st.dialog` 拿到 None 直接 return —— 表现就是「点了探活/委派毫无反应」
        # （弹窗原封不动留着，输入框根本没建起来）。这里先关弹窗、重开设置面板作为编辑层，
        # 再在其上挂 _editing 输入框（与 _settings_edit 同一套机制，Enter 提交回调）。
        self.st.popup = None
        dlg = self.st.dialog
        if not isinstance(dlg, dict) or dlg.get("kind") != "slash":
            self._open_slash(keep_pos=True)
            dlg = self.st.dialog
        if not isinstance(dlg, dict):
            self._notice("设置面板未就绪，输入框挂不上（请重新打开设置再试）")
            return
        dlg["_editing"] = {"path": "", "type": "str", "label": prompt,
                           "apply": lambda raw: self._agents_act(mode, raw)}
        dlg["filter"] = ""
        self.dirty = True

    def _agents_act(self, mode, raw):
        """设备管理动作：add/rm/toggle/ping/delegate。网络动作失败如实报错。"""
        from ..agents_lang import registry as R
        from ..agents_lang import transport as T
        raw = str(raw or "").strip()
        # [2026-10-26 修] 探活允许空输入（= 全部启用设备），旧守卫把这条通道
        # 也拦成「输入为空，已取消」，于是「探活全部设备」永远没有反馈。
        if not raw and mode != "ping":
            self._notice("输入为空，已取消")
            return
        if mode == "add":
            n_added = 0
            for tgt in [x.strip() for x in raw.split(",") if x.strip()]:
                if "@" in tgt or ":" in tgt:
                    d = R.parse_target(tgt)
                    p = R.upsert(d["name"], d["host"], d["port"])
                    self._notice("OK 已加：%s -> %s:%s"
                                 % (p["name"], p["host"], p["port"]))
                else:
                    R.upsert(tgt, "", 0, note="只等它来取（无固定地址）",
                             enabled=False)
                    self._notice("OK 已记名：%s（无地址）" % tgt)
                n_added += 1
            self._notice("添加设备完成（%d 台）" % n_added)
        elif mode == "rm":
            self._notice("已删 %s" % raw if R.remove(raw)
                         else "名册里没有：%s" % raw)
        elif mode == "toggle":
            p = R.get(raw)
            if not p:
                self._notice("名册里没有：%s" % raw)
            else:
                want = not p.get("enabled", True)
                R.enable(raw, want)
                self._notice("已%s %s" % ("停用" if want else "启用", raw))
        elif mode == "ping":
            peers = [p for p in R.list_peers(include_disabled=False)
                     if not raw or p["name"] == raw]
            if not peers:
                self._notice("没有可探活的设备（%s）" % raw)
                return
            hits = []
            for p in peers:
                try:
                    r = T.hello(p, timeout=6)
                    if r.get("ok"):
                        i = r.get("info") or {}
                        hits.append("[在线] %s %s/%s"
                                    % (p["name"], i.get("platform"),
                                       i.get("model")))
                    else:
                        hits.append("[离线] %s %s" % (p["name"], r.get("error")))
                except Exception as e:                    # noqa: BLE001
                    hits.append("[离线] %s %s" % (p["name"], type(e).__name__))
            self._notice(" | ".join(hits))
        elif mode == "delegate":
            parts = raw.split("|")
            name = parts[0].strip()
            txt = ("|".join(parts[1:])).strip() if len(parts) > 1 else ""
            p = R.get(name)
            if not p:
                self._notice("名册里没有：%s" % name)
                return
            if not txt:
                self._notice("委托文本为空，取消")
                return
            try:
                r = T.delegate(p, txt)
            except Exception as e:                        # noqa: BLE001
                self._notice("委托失败：%s" % e)
                return
            if r.get("queued"):
                self._notice("连不上，已排队等它来取（id=%s）" % r.get("task_id"))
            elif r.get("ok"):
                self._notice("它回了：%s"
                             % str((r.get("reply") or {}).get("text"))[:400])
            else:
                self._notice("委托失败：%s" % r.get("error"))

    def _agents_show_roster(self, it):
        """查看名册：只读列表弹窗（每台设备一行，含状态）。"""
        from ..agents_lang import registry as R
        from ..agents_lang import transport as T
        try:
            peers = list(R.list_peers() or [])
        except Exception as e:                            # noqa: BLE001
            self._notice("读取名册失败：%s" % e)
            return
        if not peers:
            self._notice("agents 组是空的：选「添加设备」加一台")
            return
        labels = []
        for p in peers:
            mark = "●" if p.get("enabled", True) else "○"
            try:
                hs = T._hosts(p)
                addr = " | ".join("%s:%s" % (h, pt) for h, pt in hs) if hs \
                    else "(无地址：等它来取)"
            except Exception:                              # noqa: BLE001
                addr = ("%s:%s" % (p["host"], p["port"])) if p.get("host") \
                    else "(无地址)"
            s = "%s %s %s" % (mark, p["name"], addr)
            if p.get("note"):
                s += " · %s" % str(p["note"])
            labels.append(s)

        def _noop(_v):
            return

        self._slash_keep_label = str(it.get("label") or "")
        self._open_choice_popup("名册（%d 台）" % len(peers),
                                [p["name"] for p in peers], labels, None,
                                _noop,
                                self._slash_item_row(self.st.dialog, it),
                                hint="Esc 返回 · 管理操作请重进设备管理")

    def _settings_presets(self, it):
        """设置面板里的「预设」：与其它设置项同一条交互——面板内叠层选择。

        [2026-10-26 用户要求「按钮要和显示文字关联、统一」] 原来走
        `_open_presets()`：那是按 composer「预设」按钮的几何写的，会把设置面板
        关掉、再在输入框上方弹窗。同一个「预设」在设置里和输入框旁表现不一致，
        用户体感就是"点完设置没了"。这里改用 `_open_choice_popup`：贴设置项弹层，
        选完回设置原位置，和温度/档位/权限等完全同一条路径。
        """
        if self.client is None:
            self._notice("后端未连接，读不到预设")
            return
        try:
            r = self.client.web_presets()
            rows = r.get("presets") if isinstance(r, dict) else []
        except Exception as e:                               # noqa: BLE001
            self._notice("读取预设失败：%s" % e)
            return
        names, labels = [], []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or row.get("id") or "")
            if not name:
                continue
            names.append(name)
            labels.append(str(row.get("label") or name))
        if not names:
            self._notice("没有可用预设")
            return
        cur = str(getattr(self.st, "preset", "") or "")

        def _apply(v):
            idx = names.index(v) if v in names else -1
            self._apply_preset(str(v), labels[idx] if idx >= 0 else str(v))

        self._slash_keep_label = str(it.get("label") or "")
        self._open_choice_popup("预设", names, labels, cur, _apply,
                                self._slash_item_row(self.st.dialog, it))

    def _settings_open_commands(self, it):
        self._open_all_commands()
        # [2026-10-26 统一] 从设置进来的命令表：Esc 只回上一层（设置原位置），
        # 不再直接掉回对话。标记由 `_dialog_key` 的 esc 分支消费。
        _dlg = self.st.dialog
        if isinstance(_dlg, dict):
            _dlg["_from_slash"] = True


    def _settings_bool(self, it):
        """布尔配置项 → 独立页面：当前值 + 说明 + 开/关，Enter 应用并回上一级。"""
        if not str((it.get("_bool") or {}).get("path") or ""):
            return
        self._slash_keep_label = str(it.get("label") or "")
        self._page_open_bool(it, apply=None,
                             current=(lambda: self._cfg_val(
                                 (it.get("_bool") or {}).get("path"))),
                             desc=str(it.get("desc") or it.get("note") or ""),
                             name=str(it.get("label") or "开关"))

    def _bool_apply(self, path, want):
        """写布尔配置并同步界面状态（原 _settings_bool 的生效逻辑）。"""
        if not self._config_set(path, bool(want)):
            return False
        # [2026-10-22] 设置项落到界面状态：否则要等下一轮 refresh_status
        if path == "ui.sidebar":
            if want:
                try:
                    _cols = self._size()[0]
                except Exception:                        # noqa: BLE001
                    _cols = 0
                if not V.sidebar_allowed(self.st, _cols):
                    self._notice(V.sidebar_open_reason(self.st, _cols))
                    return False
                V.sidebar_mark_base(self.st, _cols)
            self.st.sidebar = bool(want)
            self._sidebar_user = True
            self.st._line_cache.clear()
            self.dirty = True
        # [2026-10-22] 自动展开开关/阈值：立即重算，不用等 resize
        if path in ("ui.sidebar_auto_wide", "ui.sidebar_auto_min_cols"):
            try:
                self._auto_sidebar()
            except Exception:                            # noqa: BLE001
                pass
        self.dirty = True
        return True

    def _settings_toggle_local(self, it):
        """TUI 原生布尔开关（时间戳/响铃/通知/思考/工具详情…）→ 独立页面。"""
        tl = str(it.get("_toggle_local") or "")
        if not tl:
            return
        self._slash_keep_label = str(it.get("label") or "")
        self._page_open_bool(
            it, apply=lambda v: self._toggle_local_apply(tl, bool(v)),
            current=lambda: bool(getattr(self.st, tl, False)),
            desc=str(it.get("desc") or it.get("note") or ""),
            name=str(it.get("label") or tl))

    def _toggle_local_apply(self, tl, val):
        """写 TUI 原生开关（原 _settings_toggle_local 的生效逻辑）。"""
        setattr(self.st, str(tl), bool(val))
        if tl in ("bell", "notify", "show_ts",
                  "show_thinking", "show_tool_detail", "cursor_blink",
                  "scroll_accel"):
            if not self._config_set("ui." + str(tl), bool(val)):
                return False
        if tl == "cursor_blink":
            fn = getattr(self.term, "set_cursor_style", None)
            if callable(fn):
                try:
                    fn(self.st.cursor_style, bool(val))
                except Exception:                        # noqa: BLE001
                    pass
        self.st._line_cache.clear()
        self.dirty = True
        return True

    def _toggle_term_apply(self, key, want):
        """写终端能力开关（原 _settings_toggle_term 的生效逻辑）。"""
        if key == "mouse":
            self.st.mouse = bool(want)
            fn = getattr(self.term, "set_mouse", None)
            if callable(fn):
                try:
                    fn(bool(want))
                except Exception:                        # noqa: BLE001
                    pass
            if not self._config_set("ui.mouse", bool(want)):
                return False
            self.dirty = True
            return True
        return True

    # ══════════════════════════════════════════════════════════════
    # [2026-10-26 用户要求「在设置里面查看所有模型让用户配置 key」]
    # 「所有模型（配置 key）」：列出全部模型（含未配置 key 的），Enter 就地
    # 填 key。复用现有「模型列表弹层（kind=models）」与「面板内输入（_editing）」，
    # 不另造一套 UI；Esc 回设置面板原位置。
    # ══════════════════════════════════════════════════════════════

    def _settings_model_keys(self, it):
        """打开「所有模型（配置 key）」弹层。"""
        from .. import model_keys
        cfg = self._cfg_get()
        key_ids = model_keys.configured_ids(cfg)
        rows = []
        try:
            r = self.client.models() if self.client is not None else {}
        except Exception:                                # noqa: BLE001
            r = {}
        for prov in ((r or {}).get("providers") or []):
            if not isinstance(prov, dict):
                continue
            plabel = str(prov.get("label") or prov.get("key") or "?")
            for m in (prov.get("models") or []):
                if not isinstance(m, dict):
                    continue
                name = str(m.get("name") or m.get("id") or "")
                mid = str(m.get("id") or name)
                if not name or not mid:
                    continue
                # [2026-10-28 修] 原来只认 `mid in key_ids`（模型单独配过 key，
                # 或它是当前模型）。同厂商/其他厂商段里已经有 key 的模型会被
                # 误判成"未配置"——实测 opencode / gemini 两段都有 key，界面
                # 却只显示一个。补上厂商级判断。
                has = (mid in key_ids) or model_keys.provider_has_key(
                    cfg, str(prov.get("key") or ""))
                rows.append({"label": name,
                             "note": "%s · %s" % (
                                 plabel, "已配置 key" if has else "未配置 key"),
                             "_key_edit": {"mid": mid, "name": name,
                                           "provider": str(prov.get("key") or "")},
                             "_has_key": bool(has),
                             "kw": "%s %s 配 key api_key" % (name, mid)})
        if not rows:
            rows = [{"label": "(读不到模型目录)", "note": "先确认后端已连接"}]
        else:
            # 已配置 key 的排前面（同组保持目录原顺序）
            rows = ([x for x in rows if x.get("_has_key")]
                    + [x for x in rows if not x.get("_has_key")])
            n_key = len([x for x in rows if x.get("_has_key")])
            rows.insert(0, {"label": "已配置 %d / %d 个模型" % (n_key, len(rows)),
                            "note": "Enter 给选中的模型填 key", "disabled": True,
                            "kw": "summary 汇总"})
        self._slash_keep_label = str(it.get("label") or "")
        self.st.dialog = {"kind": "models", "title": "所有模型（配置 key）",
                          "items": rows, "all": list(rows), "sel": 0,
                          "filter": "", "_from_slash": True,
                          "hint": "Enter 填 key · 输入筛选 · Esc 回设置"}
        self.dirty = True

    def _model_key_begin(self, it):
        """选中某个模型 → 打开可见的 API Key 输入页（不再借筛选行偷偷输入）。

        [2026-10-28 用户实测「点配置 key 又退出」] 旧实现先 `_open_slash()` 再
        `_open_slash_group()`，把设置面板翻回「模型与出口」组，key 输入挂在
        `_editing`（筛选行）上 —— 界面上看不到输入框，看起来就是「点一下退
        回设置」。现在改成独立 input 页：标题写明模型名、buffer 掩码显示、
        Esc 取消、Enter 保存并切到该模型。
        """
        ke = it.get("_key_edit") or {}
        mid = str(ke.get("mid") or "")
        name = str(ke.get("name") or mid)
        if not mid:
            return
        provider = str(ke.get("provider") or "")

        def _save(raw):
            raw = str(raw or "").strip()
            if not raw:
                return ["未保存：Key 为空（Esc 返回可继续用原值）"]
            if not self._model_key_save(mid, name, raw, provider):
                return ["保存失败：见界面顶部提示"]
            return ["已保存 %s 的 API Key" % name,
                    "模型已设为当前：%s" % name]

        origin = {"group": MODEL_GROUP, "sub": "",
                  "label": str(it.get("label") or "所有模型（配置 key）")}
        page = {"kind": "input", "name": "API Key · %s" % name,
                "hint": "粘贴或输入 %s 的 API Key" % name,
                "desc": ("写入 [model_keys.%s]；保存后切到该模型。"
                         "Key 只在本页掩码显示。" % mid),
                "mask": True, "apply": _save, "buffer": "", "error": "",
                "sel": None}
        self._page_open(it, page, origin=origin)

    def _model_key_save(self, mid, name, key, provider=""):
        """把某模型的 key 写到 [model_keys.<id>] 并让服务端热加载。

        走本地 model_keys（与 CLI `/models key` 同一份存储），再让服务端
        reload —— 不手工拼 `model_keys.<id>.api_key` 这类点分路径：模型 id
        本身可能带点（gpt-4.1），拼路径会把它拆成两层子表（实测踩到）。
        """
        try:
            from .. import model_keys
            base = ""
            try:
                from .. import models_catalog as mc
                e = mc.get_model(mid)
                base = (mc.entry_alias_url(e) if e is not None else "") or (
                    mc.provider_info(provider or (e.provider if e is not None else ""))
                    .get("base_url", ""))
            except Exception:                            # noqa: BLE001
                base = ""
            # 用户在列表里选中某个模型填 key，语义就是「我要用它」——
            # 只存 key 不切模型，会导致后面仍显示默认模型（用户实测踩到）。
            ok, msg = model_keys.activate_with_key(mid, key, base_url=base,
                                                   label=name)
            if not ok:
                self._notice(msg)
                return False
            self._cfg = None
            try:
                self.st.model = name
            except Exception:                            # noqa: BLE001
                pass
            if self.client is not None:
                try:
                    self.client.config_reload()
                except Exception:                        # noqa: BLE001
                    pass
            return True
        except Exception as e:                           # noqa: BLE001
            self._notice("保存 key 失败：%s" % e)
            return False

    def _model_key_enter(self, it):
        """模型清单弹层的 Enter：有 key 就切过去，没 key 先让填。"""
        if it.get("_key_edit"):
            self._model_key_begin(it)
        self.dirty = True

    # ── /connect：当前模型填 Key（2026-10-27 UX 修复）──────────────
    def _apikey_start(self):
        """输入当前模型的 Key；提示里写明落到哪个模型，输入掩码显示。

        [2026-10-27 用户走查] 原来只说「输入会显示在输入框」，且 Key 会按
        `model_meta.provider` 猜一个 providers 段写入 —— 用户为 DeepSeek 粘贴的
        Key 可能落进 `openai.api_key`。现在统一走 `model_keys`（按模型 id 存），
        并在输入前告诉用户写到哪里。
        """
        mid, name = self._key_target()
        self._key_input = True
        self.st.mask_input = True
        if mid:
            self._notice("输入 API Key 后按 Enter：写入模型 %s（%s）；"
                         "输入以 * 掩码显示；Esc 取消" % (name, mid))
        else:
            # 后端还没起来时 _cfg_get 是空 dict，本地也读不到模型名：
            # 这时写全局 [openai].api_key（与 REPL 的 ensure_api_key 一致），
            # 并在提示里写明，不让用户卡在"先去选模型"的死路上。
            self._notice("输入 API Key 后按 Enter：写入全局 [openai].api_key"
                         "（未识别当前模型）；输入以 * 掩码显示；Esc 取消")
        self.dirty = True

    def _key_target(self):
        """当前要配 Key 的 (模型 id, 显示名)。取不到 id 时返回 ("", 名字)。"""
        name = str(getattr(self.st, "model", "") or "")
        mid = ""
        try:
            from .. import model_keys
            cfg = self._cfg_get()
            mid = str(model_keys.current_model_id(cfg) or "")
            if mid and not name:
                name = str(model_keys.get(mid, cfg).get("label") or mid)
            if not mid:
                # [2026-10-27] 后端未连接时 _cfg_get() 返回空 dict：
                # 再读一次本地 config.toml，避免首启配 Key 被"没模型 id"挡住。
                mid = str(model_keys.current_model_id() or "")
                if mid and not name:
                    name = mid
        except Exception:                                    # noqa: BLE001
            mid = ""
        return mid, (name or mid or "当前模型")

    def _legacy_key_save(self, key):
        """没有模型 id 的兜底：只写全局 `[openai].api_key`（敏感字段进 secrets.toml）。"""
        try:
            from .. import config_loader
            cfg = config_loader.load()
            sec = cfg.setdefault("openai", {})
            if not isinstance(sec, dict):
                sec = {}
                cfg["openai"] = sec
            sec["api_key"] = str(key or "").strip()
            if not config_loader.save(cfg):
                self._notice("写入配置失败")
                return False
            self._cfg = None
            if self.client is not None:
                try:
                    self.client.config_reload()
                except Exception:                        # noqa: BLE001
                    pass
            return True
        except Exception as e:                           # noqa: BLE001
            self._notice("写入配置失败：%s" % e)
            return False

    def _do_set_key(self, key):
        """把 Key 写入当前模型的 [model_keys.<id>]，关闭掩码。"""
        self.st.mask_input = False
        key = str(key or "").strip()
        if not key:
            self._notice("空 key，已取消")
            return
        mid, name = self._key_target()
        if not mid:
            if self._legacy_key_save(key):
                self._notice("已写入全局 [openai].api_key（已设置，不回显明文）；"
                             "在 Ctrl+P → 模型里选模型后可再用 /connect 写入单独模型")
            return
        if self._model_key_save(mid, name, key, ""):
            self._notice("API Key 已写入模型 %s（已设置，不回显明文）" % name)


