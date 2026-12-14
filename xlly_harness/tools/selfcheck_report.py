# -*- coding: utf-8 -*-
"""自检报告工具：读原始自检数据 -> 按强制基线渲染开发者报告。

对外只有一个工具 `selfcheck_report`。强制基线写在 `xlly_harness/selfcheck_report.py`
的 BASELINE_RULES 里，本工具不提供任何"改基线"的参数（只有三个动态参数）。
"""
import os

from .registry import tool
from .. import selfcheck_report as SCR


def _read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception as e:                                       # noqa: BLE001
        return "[!!] 读不了原始自检文件：%s: %s" % (type(e).__name__, e)


@tool("selfcheck_report",
      "系统自检报告：读原始自检数据（JSON 结构化数据，或原始自检 md/日志），"
      "按固定模板渲染面向开发者的结构化报告。风险置顶、OK 项压缩成一句、"
      "内部日志隔离、次要信息折叠、关键数值加粗。"
      "动态参数：report_mode=normal/compact/debug、risk_detail_level=brief/full、"
      "show_action_menu=true/false（不传则读环境变量 XLLY_SELFCHECK_MODE / "
      "XLLY_SELFCHECK_DETAIL / XLLY_SELFCHECK_MENU，再回落默认）。",
      {"raw": {"type": "string",
               "description": "原始自检数据文本（JSON 或 md/日志）。空则现场采集。"},
       "raw_path": {"type": "string",
                    "description": "原始自检文件路径（给了就读该文件，优先于 raw）"},
       "report_mode": {"type": "string",
                       "enum": ["normal", "compact", "debug"],
                       "description": "报告模式：normal 默认/compact 极简/debug 附调试日志"},
       "risk_detail_level": {"type": "string", "enum": ["brief", "full"],
                             "description": "风险详细度：brief 一句话/full 加根因与建议"},
       "show_action_menu": {"type": "boolean",
                            "description": "末尾是否输出可选操作菜单（默认 true）"},
       "save": {"type": "boolean",
                "description": "是否落盘到数据根 selfcheck_<日期>.md（默认 true）"}},
      [])
def _selfcheck_report(raw="", raw_path="", report_mode="", risk_detail_level="",
                      show_action_menu=None, save=True):
    source = ""
    if raw_path:
        text = _read_text(raw_path)
        if text.startswith("[!!]"):
            return text
        source = raw_path
        data = SCR.parse_raw(text, source_name=source)
    elif raw:
        data = SCR.parse_raw(raw)
    else:
        data = SCR.collect_raw(deep=False)
        raw_path = ""
        source = ""

    params = {}
    if report_mode:
        params["report_mode"] = report_mode
    if risk_detail_level:
        params["risk_detail_level"] = risk_detail_level
    if show_action_menu is not None:
        params["show_action_menu"] = show_action_menu

    # 报告落盘路径：写进头部「报告落盘」那一行（save=False 则如实写未落盘）
    save_path = ""
    if save:
        try:
            from .. import config as _cfg
            root = getattr(_cfg, "ROOT_DIR", "") or "."
        except Exception:                                        # noqa: BLE001
            root = "."
        import time as _t
        save_path = os.path.join(root, "selfcheck_%s.md" % _t.strftime("%Y%m%d"))
        data["meta"]["raw_path"] = save_path
    else:
        data["meta"]["raw_path"] = source or "（本次未落盘）"

    md = SCR.render(data, params)
    bad = SCR.validate(md, data, params)
    if bad:                        # 基线校验不该失败；失败就如实带一条内部告警
        md += ("\n> ⚠️ 报告基线校验异常（内部）：%s\n" % "；".join(bad[:3]))

    if save_path:
        try:
            from ..utils.io import save_text
            ok, why = save_text(save_path, md)
            if not ok:
                md += "\n> [!!] 报告落盘失败：%s\n" % why
        except Exception as e:                                   # noqa: BLE001
            md += "\n> [!!] 报告落盘异常：%s\n" % e
    return md
