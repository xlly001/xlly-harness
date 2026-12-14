# -*- coding: utf-8 -*-
"""系统自检 Agent 契约测试：强制基线 + 三档动态参数 + 禁止行为。

被测：`xlly_harness/selfcheck_report.py`（解析/渲染/校验）、
`xlly_harness/tools/selfcheck_report.py`（工具）、`agents/roles.py` 的 selfcheck 角色。

强制基线（违反即 bug）：
  ① 顺序固定；② 标签固定；③ OK 项压缩成一句；④ 内部日志不进正文；
  ⑤ 正文无否定式冗余；⑥ 风险 ≤2 行；⑦ 关键数值加粗；⑧ 次要信息折叠。
动态参数：report_mode=normal/compact/debug；risk_detail_level=brief/full；
          show_action_menu=true/false。
"""
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_selfcheck_t_")

FAILS = []

RAW_MD = """# 系统自检报告

- 时间：2026-10-18 15:48
- 环境：Windows / U 盘端 / 管理员权限
- 执行者：本鲸

## 二、代码健康

| 检查项 | 结果 |
|---|---|
| 语法错误 | 无 |
| 导入错误 | 无 |
| 工具重名 | 0 个 |
| 参数名不匹配 | 0 个 |
| 工具总数 | 578 个 |
| 静态 lint | 无 |

**唯一提示项**：7 处裸 `except: pass` 没有注释。

## 三、环境能力

- **缺 tesseract**：图片 OCR 用不了
- **缺 wmic**：新版 Windows 已移除

## 四、跨设备通道

| 项目 | 状态 |
|---|---|
| 云 agent `cloud` | 在线（linux / DeepSeek-V4.1-Flash） |
| 通道 | ssh 隧道 127.0.0.1:8443 -> 云端 127.0.0.1:443 |
| 隧道进程 | 1 个，pid=46680 |

**一处需要说明的抖动**：第一次跑 --status 报了「隧道进程：0 个」，但 netstat 同时
能看到 8443 在监听（pid 46680）。立刻重跑一次就正常了。

## 五、配置状态

| 配置 | 值 |
|---|---|
| `permission.level` | `full` |
| `goal_max_step_tokens` | **125000（没改成「不限」）** |

`set_config` 把值改成 -1 时被权限闸门拦下（判定为「开发方向」），所以行为没变。

## 六、发现的问题

### P1 · 9 个任务断点全部卡在 running

最早的可追溯到 10-13，最新的是今天 15:48。**没有任何一个走到终态。**

## 七、资源

- 磁盘已用 84% 163.2G / 195.3G，但 xlly 自身只占 52.6MB
- 可清理备份 43.4MB：`_backup_before_mem_1014.tar` 37.7MB + `sessions_backup_1002_1218.tar` 5.7MB

## 八、没做的事

- 没改任何代码或配置
- 没删任何文件，包括那 43.4MB 备份
"""


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _order_ok(md):
    marks = ("# 系统自检报告", "🚨【风险汇总】", "✅【系统健康总览】",
             "📦【资源&关键文件】")
    idx = [md.find(m) for m in marks]
    if any(i < 0 for i in idx):
        return False
    return idx == sorted(idx) and md.find("可选操作：") > idx[-1]


def main():
    from xlly_harness import selfcheck_report as S

    print("=" * 62)
    print("系统自检 Agent 契约测试")
    print("=" * 62)

    data = S.parse_raw(RAW_MD, source_name="data/selfcheck_x.md")

    print()
    print("1. normal 模式：顺序/标签/压缩/折叠/菜单 + 基线校验")
    md = S.render(data, {"report_mode": "normal"})
    check("固定顺序", _order_ok(md), md[:200])
    check("基线校验零违规", not S.validate(md, data, {"report_mode": "normal"}),
          S.validate(md, data, {"report_mode": "normal"}))
    check("风险置顶（风险在健康总览之前）",
          md.find("🚨【风险汇总】") < md.find("✅【系统健康总览】"))
    check("有折叠审计块", "<details>" in md and "📜 审计附加信息" in md)
    check("有可选菜单", "可选操作：" in md and "[1]" in md)
    check("OK 项没有表格罗列", "| 检查项 |" not in md and "| 结果 |" not in md)
    check("健康总览是一行", any(
        "代码校验" in ln and "工具注册" in ln for ln in md.splitlines()))
    check("严重/告警/代码告警/提示 标签齐全",
          all(t in md for t in ("🔴 严重", "🟡 告警", "🟡 代码告警", "🔵 提示")),
          [t for t in ("🔴 严重", "🟡 告警", "🟡 代码告警", "🔵 提示") if t not in md])
    check("关键数值加粗（磁盘/pid/断点）",
          "**84" in md and "**46680" in md and "**9 个**" in md)

    print()
    print("2. 内部日志隔离：正文不许出现 thinking/token/step/remember")
    d2 = S.parse_raw(RAW_MD)
    d2["raw_logs"] = {"thinking": ["用户喜欢这种输出"],
                      "tokens": ["143.2k tok"], "steps": ["步骤 2 · 6.5s"],
                      "tool_calls": ["remember(key=x)"], "other": []}
    md2 = S.render(d2, {"report_mode": "normal"})
    body = S.DETAILS_RE.sub("", md2)
    for kw in ("thinking", "143.2k tok", "步骤 2 · 6.5s", "remember("):
        check("正文不含内部日志：%s" % kw, kw not in body, body[:120])
    md2d = S.render(d2, {"report_mode": "debug"})
    check("debug 模式出现独立调试折叠块",
          "Agent 调试日志" in md2d and "thinking" in md2d)
    check("debug 基线校验零违规",
          not S.validate(md2d, d2, {"report_mode": "debug"}))

    print()
    print("3. 正文禁止否定式冗余（只能进审计折叠块）")
    check("正文不含「没改任何代码或配置」", "没改任何代码" not in body)
    check("正文不含「没删任何文件」", "没删任何文件" not in body)
    check("审计块里允许出现否定式描述", "没改任何代码" in md2 or "没删" in md2, md2[-400:])

    print()
    print("4. full 档：风险附根因/建议且仍 ≤2 行")
    mdf = S.render(data, {"report_mode": "normal", "risk_detail_level": "full"})
    check("full 基线校验零违规",
          not S.validate(mdf, data, {"report_mode": "normal",
                                     "risk_detail_level": "full"}))
    check("full 出现根因/建议", ("根因：" in mdf) or ("建议：" in mdf))
    check("full 仍保持顺序", _order_ok(mdf))

    print()
    print("5. compact 档：无折叠、行数更少，且仍保持顺序")
    mdc = S.render(data, {"report_mode": "compact"})
    check("compact 无 <details>", "<details>" not in mdc)
    check("compact 比 normal 短", len(mdc) < len(md), (len(mdc), len(md)))
    check("compact 仍保持固定顺序", _order_ok(mdc))
    check("compact 基线校验零违规",
          not S.validate(mdc, data, {"report_mode": "compact"}))

    print()
    print("6. 菜单开关")
    mdn = S.render(data, {"show_action_menu": False})
    check("关菜单后没有「可选操作」", "可选操作：" not in mdn)
    check("关菜单基线校验零违规",
          not S.validate(mdn, data, {"show_action_menu": False}))

    print()
    print("7. 参数非法值回落默认")
    p, notes = S.resolve_params({"report_mode": "weird"})
    check("非法 mode 回落 normal", p["report_mode"] == "normal", p)
    check("回落留下提示", any("report_mode" in x for x in notes), notes)
    p2, _ = S.resolve_params({"risk_detail_level": "full"})
    check("显式参数优先", p2["risk_detail_level"] == "full", p2)

    print()
    print("8. 不编造：原始数据没有的信息不许出现在报告里")
    thin = S.parse_raw("- 时间：2026-10-18 10:00\n- 环境：Linux\n")
    mdt = S.render(thin, {"report_mode": "normal"})
    check("没有磁盘数据就不写磁盘占比", "%" not in mdt.split("📦")[1], mdt[-200:])
    check("无风险时给明确「无风险」而不是空白", "无风险" in mdt)

    print()
    print("9. Agent 角色固化规则（不许自行改动）")
    from xlly_harness.agents import roles as R
    check("角色 selfcheck 存在", "selfcheck" in R.ROLES)
    prompt = R.get_system_prompt("selfcheck")
    for kw in ("风险汇总（置顶）", "🔴严重", "OK 项禁止逐条罗列", "内部日志",
               "没有修改", "≤2 行", "加粗", "<details>", "selfcheck_report",
               "report_mode", "禁止编造"):
        check("角色提示包含基线：%s" % kw, kw in prompt)

    print()
    print("10. 工具已注册且参数符合契约")
    from xlly_harness.tools import ensure_loaded as _ensure
    _ensure()
    from xlly_harness.tools import registry as REG
    tm = getattr(REG, "TOOL_MAP", {}) or {}
    check("工具 selfcheck_report 已注册", "selfcheck_report" in tm)
    specs = [x for x in (getattr(REG, "TOOLS", []) or [])
             if ((x.get("function") or {}).get("name") == "selfcheck_report")]
    check("schema 只有一份（无重复注册）", len(specs) == 1, len(specs))
    fn_spec = (specs[0].get("function") if specs else {}) or {}
    params = (fn_spec.get("parameters") or {}).get("properties") or {}
    names = set(params or {})
    for k in ("raw", "raw_path", "report_mode", "risk_detail_level",
              "show_action_menu", "save"):
        check("工具参数 %s" % k, k in names, sorted(names))
    modes = ((params.get("report_mode") or {}).get("enum")
             if isinstance(params.get("report_mode"), dict) else None)
    check("report_mode 枚举正确", modes == ["normal", "compact", "debug"], modes)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("系统自检 Agent 契约测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
