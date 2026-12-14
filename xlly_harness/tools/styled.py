"""富文本输出工具。agent 自主决定样式和颜色。"""

from .registry import tool


@tool("styled_output",
      "把回答渲染成视觉层级清晰的格式。**默认不要用** —— 日常汇报用短段落 + "
      "\"- \" 列表就更紧凑、更省 token（用户反馈：大块包日常汇报「太花哨、不紧凑」）。\n"
      "只在下列情况才用：① 有 >=3 组可比数字要看明细；② 有进度/占比需要一眼看懂；"
      "③ 用户明确要求结构化或好看。一次回答最多一组块，重块最多一个。\n"
      "\n"
      "可用块类型：\n"
      "  title subtitle text note quote hr spacer\n"
      "  success warn error\n"
      "  list numbered kv kv_grid table tree section card callout\n"
      "  progress steps metric stat_group sparkline bar_chart\n"
      "  compare diff badges timeline log columns quote_box\n"
      "  形状提醒：compare={left:{title,items[]}, right:{...}}；"
      "columns={cols:[[列1单元格...],[列2...]]}；diff={add:[],del:[]}；"
      "形状不对会渲染成一行可见错误，不会拖垮其它块。\n"
      "  colored  文字着色：{type:'colored', text:'...', color:'red'}\n"
      "\n"
      "图形化块（**要用时才用**，别拿它包普通汇报）：\n"
      "  donut/ring  {value,max,label,color}            环形进度图\n"
      "  gauge       {value,max,label,unit,zones:[60,85]} 仪表盘\n"
      "  line_chart  {data:[...],label,height,fill}     折线图(面积填充)\n"
      "  heatmap     {rows:[[...]],rowlabels,collabels} 热力图\n"
      "  gantt       {tasks:[{name,start,end}],total}   甘特图\n"
      "  stacked_bar {items:[{name,value,color}]}       堆叠比例条\n"
      "  panel_grid  {panels:[{title,lines:[...]}],cols} 多面板并排\n"
      "  icon_list   {items:[{text,status,hint}]}        图标状态列表\n"
      "  banner      {text,subtitle,color}               反白大字横幅\n"
      "  box         {title,lines:[...],style}           通用盒子\n"
      "\n"
      "图形化建议（**真需要时**才照这个选）：\n"
      "  百分比/完成度 -> donut；单值占比 -> gauge；趋势 -> line_chart\n"
      "  二维分布 -> heatmap；排期 -> gantt；构成 -> stacked_bar\n"
      "  多指标对照 -> panel_grid；状态清单 -> icon_list；大结论 -> banner\n"
      "\n"
      "配色（真彩渐变，已自动应用）：\n"
      "  图形块可选 cmap 字段指定色标，取值：\n"
      "  heat cool viridis rainbow sunset ocean forest fire ice candy\n"
      "  不指定时按 color 状态自动配色。\n"
      "\n"
      "可用颜色（colored 块或 text 块 color 字段）：\n"
      "  red green yellow blue purple magenta pink cyan\n"
      "  teal lime sky orange gold silver\n"
      "  修饰：dim bold italic underline，可组合 'bold+red'\n"
      "  危险->red 成功->green 提示->yellow 信息->blue 强调->gold\n"
      "一轮 1~4 个块为宜，能画图就别堆文字。",
      {"blocks": {
          "type": "array",
          "description": "块列表。每块是 {type: '...', ...} 的 dict。",
          "items": {"type": "object"},
      }},
      ["blocks"])
def _styled_output(blocks):
    try:
        n = len(blocks) if isinstance(blocks, list) else 0
    except Exception:
        n = 0
    # 校验块类型：未知类型会让渲染层报错，这里提前拦住并回传提示
    bad = []
    try:
        from ..cli.rich import KNOWN_TYPES
        for b in (blocks or []):
            if not isinstance(b, dict):
                bad.append(f"{b!r}")
                continue
            t = b.get("type", "text")
            if t not in KNOWN_TYPES:
                bad.append(str(t))
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "tools/styled:66")
    if bad:
        uniq = sorted(set(bad))
        return (f"[!!] 有 {len(uniq)} 个非法块类型：{', '.join(uniq)}。\n"
                "这些块不会正常渲染，请改用合法类型后重发，"
                "不要使用占位符或不存在的块名。")
    return f"[已渲染 {n} 个富文本块]"
