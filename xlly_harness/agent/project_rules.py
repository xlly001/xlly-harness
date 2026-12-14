# -*- coding: utf-8 -*-
"""项目规则文件（AGENTS.md 家族）的发现与加载。

[2026-10-05 新增 · P0-1] 补齐「让 AI 读懂你的项目」这一层。

背景：Codex / Claude Code / Gemini CLI / Cursor 都有各自的规则文件入口
（AGENTS.md / CLAUDE.md / GEMINI.md / .cursorrules），用户把项目约定写进去，
AI 每次请求都带上。XLLY 此前**完全没有**这个机制——system prompt 由
agent/prompt.py 硬编码，用户没法定制"我这个项目的约定"。

设计要点
--------
1. **谁的项目**：规则描述的是**用户当前工作目录**（`STATE["cwd"]`）所属的
   项目，不是 XLLY 自己的仓库。调用方显式传 cwd。
2. **向上查找**：从 cwd 逐级向上找，在最近一层遇到规则文件即停止向上，
   避免把用户 home 下的无关文件也吸进来。可用 `max_levels` 限制。
3. **多文件合并**：同一层里若有多个规则文件，按优先级顺序拼接。
4. **预算裁剪**：总量超过 `max_chars` 时按文件顺序裁剪，并在文末标注，
   绝不让它把 system prompt 撑爆（实测 system prompt 已 1.6 万字符）。
5. **稳定优先**：本模块只读磁盘、结果按 (路径, mtime, size) 缓存，
   保证同一轮内多次调用返回**完全相同的文本**——system prompt 必须
   byte-stable，否则整个前缀的 token 缓存失效（见 prompt.py 的说明）。
6. **零第三方依赖**：只用标准库。

用法
----
    from ..agent.project_rules import load_rules
    txt, sources = load_rules(cwd)      # txt 为空串表示没有规则文件
"""
from __future__ import annotations

import os

# 文件名 -> 优先级（数字小的先拼接）。全小写比较，兼容大小写不敏感文件系统。
RULE_FILES = {
    "agents.md": 10,        # 通用事实标准（Codex / Cursor 等）
    "claude.md": 20,        # Claude Code
    "gemini.md": 30,        # Gemini CLI
    ".cursorrules": 40,     # Cursor 旧式
    "xlly.md": 50,          # XLLY 自有
}

# [2026-10-13 审计] 这里原来有一个 `_LOOKUP = {k.lower(): k for k in RULE_FILES}`，
# 注释写着"兼容大小写变体"，但**全仓没有任何人读它**，而且实际判定走的是
# "把盘上文件名转小写后与 `RULE_FILES` 的**小写键**比对"（`RULE_FILES` 的键本来就是
# 小写，见上面那张表）—— 也就是说它既没用、又让读代码的人以为大小写是靠它处理的。
# 已删除，避免误导；真要按原名回填时再看匹配点。

# [2026-10-11 修] 原来 6000：规则文件长到 6402 后**静默截断**（尾部 401 字符丢掉，
# 只在报告里留一句「因长度限制被截断」）。规则是持久记忆，宁可不切或明确报错，
# 也不要悄悄丢；而且它属于**缓存前缀**，多几千字符的每调用成本可忽略。
DEFAULT_MAX_CHARS = 12000
MAX_LEVELS_DEFAULT = 4

# 结果缓存：path -> (mtime, size, text)
_CACHE: dict = {}

_HEADER = "【项目规则 · 来自 {name}】"


def _read_one(path: str) -> str:
    """读一个规则文件；失败返回空串（绝不让规则文件读失败拖垮对话）。"""
    try:
        st = os.stat(path)
    except OSError:
        return ""
    key = os.path.abspath(path)
    hit = _CACHE.get(key)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    text = ""
    for enc in ("utf-8", "utf-8-sig", "gbk"):
        try:
            with open(path, "r", encoding=enc) as f:
                text = f.read()
            break
        except UnicodeDecodeError:
            continue
        except OSError:
            return ""
    text = (text or "").strip()
    _CACHE[key] = (st.st_mtime, st.st_size, text)
    return text


def find_rule_files(cwd: str, max_levels: int = MAX_LEVELS_DEFAULT) -> list:
    """从 cwd 向上逐级查找规则文件，返回 [(路径, 名字)]（已按优先级排序）。

    在**最近一层**找到规则文件后即停止向上——这是刻意的：用户在一个子目录
    里工作时，不应该被仓库根之上（例如 home 目录）的规则干扰。
    """
    # [2026-10-11 修] 空 cwd 原来直接返回 [] —— 而主提示词用的正是
    # `load_rules(STATE.get("cwd") or "")`：cwd 一旦为空（服务进程启动、脚本里跑、
    # 手机端从别的目录拉起），**规则会静默消失**，等于"换设备就忘规矩"。
    # 改成回落到进程当前目录；**非空 cwd 的行为完全不变**（含"最近一层命中即停"）。
    if not cwd:
        try:
            cwd = os.getcwd()
        except Exception:                                        # noqa: BLE001
            return []
    try:
        cur = os.path.abspath(cwd)
    except Exception:
        return []
    if not os.path.isdir(cur):
        return []

    found = []
    for _ in range(max(1, int(max_levels))):
        if not os.path.isdir(cur):
            break
        here = []
        try:
            names = os.listdir(cur)
        except OSError:
            names = []
        for n in names:
            low = n.lower()
            if low in RULE_FILES:
                here.append((os.path.join(cur, n), n))
        if here:
            here.sort(key=lambda t: RULE_FILES.get(t[1].lower(), 99))
            found = here
            break                     # 最近一层命中即停
        parent = os.path.dirname(cur)
        if parent == cur:
            break                     # 到根了
        cur = parent
    return found


def load_rules(cwd: str = "", max_chars: int = DEFAULT_MAX_CHARS,
               max_levels: int = MAX_LEVELS_DEFAULT):
    """加载项目规则。

    返回 (text, sources)：
      text    —— 可直接拼进 system prompt 的文本；无规则时为空串
      sources —— [{"path","name","chars"}]，供 /rules 展示与调试
    """
    files = find_rule_files(cwd, max_levels=max_levels)
    if not files:
        return "", []

    parts = []
    sources = []
    used = 0
    truncated = False
    for path, name in files:
        body = _read_one(path)
        if not body:
            continue
        block = _HEADER.format(name=name) + "\n" + body
        # 预算：留出分隔符的开销
        remain = int(max_chars) - used - len(block) - 2
        if remain < 0:
            # 放不下了：裁到剩余额度（若剩余太少则整个跳过）
            keep = int(max_chars) - used - len(_HEADER.format(name=name)) - 40
            if keep < 200:
                truncated = True
                break
            block = (_HEADER.format(name=name) + "\n" +
                     body[:keep].rstrip() + "\n…（本文件因长度限制被截断）")
            truncated = True
        parts.append(block)
        used += len(block) + 2
        sources.append({"path": path, "name": name, "chars": len(body)})
        if truncated:
            break

    if not parts:
        return "", []

    text = "\n\n".join(parts)
    if truncated:
        text += "\n\n（项目规则总量超出上限 %d 字符，已截断）" % int(max_chars)
    return text, sources


def summarize(cwd: str = "", **kw):
    """给 /rules 用的可读摘要。"""
    text, sources = load_rules(cwd, **kw)
    lines = []
    if not sources:
        lines.append("未找到项目规则文件。")
        lines.append("")
        lines.append("支持的文件名（放在你的项目目录里，从当前工作目录向上查找）：")
        # 显示规范写法而不是内部的小写键
        _CANON = {"agents.md": "AGENTS.md", "claude.md": "CLAUDE.md",
                  "gemini.md": "GEMINI.md", ".cursorrules": ".cursorrules",
                  "xlly.md": "XLLY.md"}
        for n in sorted(RULE_FILES, key=lambda x: RULE_FILES[x]):
            lines.append("  · %s" % _CANON.get(n, n))
        lines.append("")
        lines.append("当前工作目录：%s" % (cwd or "(未设置)"))
        return lines, 0
    lines.append("已加载 %d 个项目规则文件：" % len(sources))
    for s in sources:
        lines.append("  · %-12s %6d 字符  %s"
                     % (s["name"], s["chars"], s["path"]))
    lines.append("")
    lines.append("合计 %d 字符（上限 %d）"
                 % (len(text), kw.get("max_chars", DEFAULT_MAX_CHARS)))
    return lines, len(text)


def clear_cache() -> int:
    """清缓存（测试与 /rules reload 用）。"""
    n = len(_CACHE)
    _CACHE.clear()
    return n


def rules_signature(cwd: str = "", max_levels: int = MAX_LEVELS_DEFAULT):
    """规则文件的轻量指纹：(绝对路径, mtime, size) 元组。

    给调用方的缓存做键用。agent/context.py 的 fixed_overhead_chars() 会缓存
    system prompt 字符数，而**该长度现在依赖 cwd 下的规则文件** —— 它的旧
    缓存键里没有 cwd、也没有规则文件，切换工作区或改规则后会算错预算，
    进而让上下文占用率虚高/虚低、压缩时机失准。

    这里只 stat 不读内容，代价极低；无规则时返回空元组。
    """
    sig = []
    for path, _name in find_rule_files(cwd, max_levels=max_levels):
        try:
            st = os.stat(path)
            sig.append((path, int(st.st_mtime), int(st.st_size)))
        except OSError:
            sig.append((path, 0, 0))
    return tuple(sig)
