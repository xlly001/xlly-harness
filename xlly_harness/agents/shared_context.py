"""专家团共享上下文（Shared Context）。

[2026-10-02 新增] 让各专家读得到彼此产出，同时防止上下文爆炸。

问题：专家团里 N 个专家各自输出几千字，互相引用时如果原样拼接，
一个回合就能把 token 打满。所以这层要做「共享 + 压缩 + 截断」。

机制：
  · put(key, text)          某个专家把产出写进共享工作区
  · get(key) / get_all()    其他专家读
  · digest(limit)           压缩摘要：去空白、逐条截断、按重要性排序
  · total_chars()           当前占用，用于熔断判断

零第三方依赖，纯标准库。
"""
from __future__ import annotations

import re

# 单个专家产出在共享区里的上限（字符）
PER_ENTRY_CAP = 4000
# digest() 默认总预算
DIGEST_BUDGET = 6000


def _per_entry_cap():
    """共享上下文单条上限：读预设 PER_ENTRY_CAP。"""
    try:
        from .. import config as _c
        return int(getattr(_c, "PER_ENTRY_CAP", PER_ENTRY_CAP) or PER_ENTRY_CAP)
    except Exception:
        return PER_ENTRY_CAP


def _digest_budget():
    """读预设的摘要预算，0/读不到回退常量。"""
    try:
        from .. import config as _c
        return int(getattr(_c, "DIGEST_BUDGET", DIGEST_BUDGET) or DIGEST_BUDGET)
    except Exception:
        return DIGEST_BUDGET


def _squash(text: str) -> str:
    """把多余空白压掉，保留可读性。"""
    s = str(text or "")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _clip(text: str, limit: int) -> str:
    """截断但保留头尾——头部是结论，尾部常是结论/结果。"""
    s = _squash(text)
    if len(s) <= limit:
        return s
    head = int(limit * 0.7)
    tail = limit - head - 5
    return s[:head] + "\n…\n" + s[-tail:] if tail > 0 else s[:limit]


class SharedContext:
    """一个专家团的共享工作区。"""

    def __init__(self, goal: str = ""):
        self.goal = str(goal or "")
        self._items = {}     # key -> {"role","text","pinned"}

    # ── 写 ────────────────────────────────────────────
    def put(self, key: str, text: str, role: str = "", pinned: bool = False):
        self._items[str(key)] = {
            "role": str(role or ""),
            "text": _clip(text, _per_entry_cap()),
            "pinned": bool(pinned),
        }
        return self

    # ── 读 ────────────────────────────────────────────
    def get(self, key: str) -> str:
        it = self._items.get(str(key))
        return it["text"] if it else ""

    def get_all(self) -> dict:
        return {k: v["text"] for k, v in self._items.items()}

    def keys(self) -> list:
        return list(self._items.keys())

    def total_chars(self) -> int:
        return sum(len(v["text"]) for v in self._items.values())

    # ── 压缩 ──────────────────────────────────────────
    def digest(self, budget: int = None, exclude: str = "") -> str:
        """压成一段可塞进 prompt 的摘要。

        优先级：pinned > 非空 > 短。超预算时逐条截断，
        而不是简单砍尾巴——保证每个专家都还留着头（结论）。
        """
        if budget is None:
            budget = _digest_budget()
        items = [(k, v) for k, v in self._items.items() if k != exclude]
        if not items:
            return ""
        # 排序：pinned 优先，其余按写入顺序（dict 有序）
        items.sort(key=lambda kv: (not kv[1]["pinned"],))

        per = max(300, budget // max(1, len(items)))
        parts = []
        for k, v in items:
            body = _clip(v["text"], per)
            if not body:
                continue
            role = ("/%s" % v["role"]) if v["role"] else ""
            parts.append("【%s%s】\n%s" % (k, role, body))
        out = "\n\n".join(parts)
        if len(out) > budget:
            out = out[:budget] + "\n…（已压缩）"
        return self._prefix() + out

    def _prefix(self) -> str:
        if not self.goal:
            return ""
        return "团队总目标：%s\n\n" % _clip(self.goal, 300)

    # ── 序列化（落盘/调试）────────────────────────────
    def to_dict(self) -> dict:
        return {"goal": self.goal, "items": self._items,
                "total_chars": self.total_chars()}

    @classmethod
    def from_dict(cls, d: dict) -> "SharedContext":
        sc = cls(goal=(d or {}).get("goal", ""))
        for k, v in ((d or {}).get("items") or {}).items():
            if isinstance(v, dict):
                sc._items[k] = v
        return sc
