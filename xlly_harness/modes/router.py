"""命令解析与路由中间件（Router）。

[2026-10-02 新增] 解析输入里的 /* 模式前缀，支持叠加，产出最终生效配置。

示例：
  /plan /team /goal "修复终端表格渲染错位"
    -> modes = ["plan","team","goal"]
    -> rest  = '修复终端表格渲染错位'
    -> 按 priority 编排：plan(先规划、等审批) -> team(组队) -> goal(无限步循环)

若没有任何模式前缀 -> activated=False，直接放行走默认对话逻辑。
"""
from __future__ import annotations

import re
from . import mode_registry as reg

# 允许的前缀 -> 模式名
PREFIXES = {m.prefix: m.name for m in reg.MODES.values()}
# 也接受不带斜杠的写法（/plan 之外，plan: 之类不认，保持严格）
_PREFIX_RE = re.compile(r"^\s*(/[a-zA-Z_]+)\b")


def is_mode_line(line: str) -> bool:
    m = _PREFIX_RE.match(str(line or ""))
    return bool(m and m.group(1).lower() in PREFIXES)


def parse_modes(line: str):
    """从行首连续提取模式前缀。返回 (modes, rest)。

    [2026-10-11 改] 顺带摘掉前缀串里的 `/arch <name>`（多架构叠加写法）：
    `/plan /arch debate "修死链"` 的 rest 现在是 `修死链`，不再是带 /arch 的原文。
    架构名本身请用 parse_modes_arch() 取；本函数保持两元组签名，不破坏既有调用方。
    """
    modes, _arch, rest = parse_modes_arch(line)
    return modes, rest


_ARCH_TOKEN_RE = re.compile(r"^/arch\b", re.I)


def split_arch_prefix(line: str):
    """从前缀串里摘出 `/arch <name>`。返回 (arch_name|None, 剩余整行)。

    [2026-10-11 新增·多架构] 只在前缀串里找：从行首开始，遇到**既不是模式
    前缀、也不是 /arch** 的 token 就停（正文/引号一律不动）。这样
    `/arch debate 顺便把 /arch 这个词写进正文` 不会被误吞。
    arch_name 语义：非空=已注册架构名（含 reset）；""=裸 `/arch`；None=没有。
    """
    s = str(line or "").strip()
    toks = s.split()
    head, arch, i = [], None, 0
    while i < len(toks):
        t = toks[i]
        if _PREFIX_RE.match(t) and t.lower() in PREFIXES:
            head.append(t)
            i += 1
            continue
        if _ARCH_TOKEN_RE.match(t):
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            name = "" if (not nxt or nxt.startswith("/")) else nxt.strip().lower()
            arch = name
            i += 2 if name else 1
            continue
        break
    rest = " ".join(toks[i:]).strip()
    if head:
        rest = " ".join(head) + ((" " + rest) if rest else "")
    return (arch if arch is not None else None), rest


def parse_modes_arch(line: str):
    """返回 (modes, arch|None, rest)：模式前缀 + 架构选择 + 正文。"""
    arch, s = split_arch_prefix(line)
    modes, rest = _parse_modes_raw(s)
    return modes, arch, rest


def _parse_modes_raw(line: str):
    """只认模式前缀（原 parse_modes 的实体，拆分出来给 parse_modes_arch 复用）。"""
    s = str(line or "").strip()
    modes = []
    while True:
        m = _PREFIX_RE.match(s)
        if not m:
            break
        tok = m.group(1).lower()
        if tok not in PREFIXES:
            break
        name = PREFIXES[tok]
        if name not in modes:
            modes.append(name)
        s = s[m.end():].strip()
    return modes, s


def _unquote(s: str) -> str:
    s = str(s or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1].strip()
    return s


def route(line: str, mode_state: dict = None) -> dict:
    """路由一行输入。返回一个描述「该怎么处理」的 dict。

    {
      "activated": bool,        # 是否命中模式
      "modes": ["plan",...],    # 叠加后的模式名（已按优先级排好）
      "rest": "……",             # 去掉前缀后的正文
      "needs_approval": bool,   # 叠加里是否有需要审批的模式(plan)
      "allow_write": bool,      # 叠加后是否允许写操作
      "prompt_extension": "…",  # 拼接好的 prompt 扩展
      "specs": [ModeSpec...],
    }
    """
    modes, rest = parse_modes(line)
    specs = reg.apply_stack(modes)
    names = [m.name for m in specs]
    return {
        "activated": bool(names),
        "modes": names,
        "rest": _unquote(rest),
        "needs_approval": any(m.needs_approval for m in specs),
        "allow_write": reg.allow_tool(names, "write_file") if names else True,
        "prompt_extension": reg.prompt_extension(names),
        "specs": specs,
    }


def describe_stack(modes) -> str:
    """人类可读的叠加说明，用于回显给用户。"""
    specs = reg.apply_stack(modes)
    if not specs:
        return "（无模式，走默认对话）"
    chain = " -> ".join("%s(%s)" % (m.name, m.desc.split("：")[0]) for m in specs)
    return chain
