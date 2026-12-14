"""四层记忆：用户 / 项目 / 工作区 / 对话。

[2026-10-02 新增] 原来的记忆只有两个 scope：会话名 和 global，分不清
"这是关于我这个人的"还是"关于这个项目的"。后果：新对话一开，项目信息
就没了——因为记的东西挂在旧的会话 scope 上。

四层定义（越靠下越具体，读的时候越具体越优先）：

  用户记忆   user            跨项目、跨工作区，说的是"用户是谁"
                             例：偏好中文简短回答 / 用猫娘语气 / 在手机上用
  项目记忆   project:<名字>  跟着项目代码走，说的是"这个项目是什么"
                             例：这是 xlly-harness / 零第三方依赖 / 配置用 toml
  工作区记忆 ws:<名字>       跟着工作区走，说的是"当前这件事的进展"
                             例：default 工作区在做 U 盘便携版
  对话记忆   session:<名字>  跟着对话走，说完就过期
                             例：本轮在调表格对齐

读取顺序：对话 -> 工作区 -> 项目 -> 用户（先具体的，再泛化的）。
写入必须显式指定层：写错层的代价是"该记住的没记住"或"该过期的不过期"。
"""
from __future__ import annotations

import os
from ..quiet import note as _qnote

LAYERS = ("session", "workspace", "project", "user")

LAYER_LABEL = {
    "user": "用户",
    "project": "项目",
    "workspace": "工作区",
    "session": "对话",
}


def project_name() -> str:
    """项目名：取工作目录的末级目录名。

    用目录名而不是绝对路径，是为了让"同一份代码在不同机器/不同盘符"
    认成同一个项目（U 盘插到别的电脑上，路径变了但项目没变）。
    """
    try:
        # [2026-10-25 回合隔离] 项目身份按本回合 cwd 取（未绑定时回落 STATE）。
        from .. import turn_context as _tctx
        cwd = str(_tctx.get("cwd") or "") or os.getcwd()
    except Exception:
        cwd = os.getcwd()
    return os.path.basename(cwd.rstrip("/\\")) or "project"


def names() -> dict:
    """当前四层各自的名字。"""
    try:
        # [2026-10-25 回合隔离] 会话/工作区取本回合的（未绑定时回落 STATE）。
        from .. import turn_context as _tctx
        sess = str(_tctx.get("session") or "main")
        ws = str(_tctx.get("workspace") or "default")
    except Exception:
        sess, ws = "main", "default"
    return {"session": sess, "workspace": ws, "project": project_name(),
            "user": "user"}


def scope_of(layer: str, name: str = "") -> str:
    """层名 -> 存储用的 scope 字符串。"""
    layer = (layer or "").strip().lower()
    if layer not in LAYERS:
        return ""
    if layer == "user":
        return "user"
    n = name or names().get(layer, "")
    return "%s:%s" % (layer, n)


def legacy_scopes(layer: str, name: str = "") -> list:
    """该层在历史上可能用过的 scope 名，读的时候一并查。

    兼容两处旧数据：
      · global            -> 当作 user 层（以前没分层，全局的其实都是用户级）
      · 裸会话名（无前缀） -> 当作 session 层
    """
    out = []
    if layer == "user":
        out.append("global")
    if layer == "session":
        n = name or names().get("session", "")
        out.append(n)                       # 旧格式：直接写会话名
    return [s for s in out if s]


def _scope_list(layer: str) -> list:
    return [scope_of(layer)] + legacy_scopes(layer)


# ── 写 ───────────────────────────────────────────────────
def save(layer: str, key: str, value: str, name: str = "") -> str:
    """写一条记忆。返回实际写入的 scope（失败返回错误说明）。"""
    sc = scope_of(layer, name)
    if not sc:
        return "[!!] 未知的层：%s（可选：%s）" % (layer, "/".join(LAYERS))
    try:
        from ..storage import memory as _m
        _m.set_(key, value, scope=sc)
    except Exception as e:
        return "[!!] 写入失败：%s: %s" % (type(e).__name__, e)
    # 语义索引也带上层信息，便于按层过滤
    try:
        from ..storage import vector as _v
        _v.upsert(sc, key, "%s: %s" % (key, value))
    except Exception as _e:
        _qnote(_e, "memory/layers.py:107")
    # [2026-10-25 长记忆] 同一份事实镜像进 longterm.db：注入时按本轮相关度
    # 检索（而不是每轮把这一层的几十行全发出去）。失败不影响主写入。
    # [2026-10-31 用户「记忆库⊃工作区库⊃会话库，AI 要能定向读」] 镜像时把
    # 条目挂到所属工作区/会话上：workspace 层 → 当前工作区；session 层 →
    # 当前工作区 + 会话。user/project 层是跨层全局事实（不挂）。
    try:
        from .. import config as _cfg
        if bool(getattr(_cfg, "LONGTERM_ENABLED", True)):
            from . import longterm as _lt
            _nm = names()
            _ws = _nm.get("workspace") if layer in ("workspace", "session") else None
            _sn = _nm.get("session") if layer == "session" else None
            _lt.remember("%s: %s" % (key, value), kind=str(layer or "fact"),
                         scope=layer, workspace=_ws, session=_sn)
    except Exception as _e:
        _qnote(_e, "memory/layers.py:longterm_mirror")
    return sc


def delete(layer: str, key: str, name: str = "") -> int:
    """删除某一层的记忆，返回**实际删掉的行数**（含历史遗留 scope）。

    [2026-10-05 fix] 原来只删 `scope_of(layer)` 这一个新格式，而且无论删没删到
    都返回 True。问题是**读的时候** `_scope_list()` 会把历史遗留的裸会话名
    （以及 user 层的 `global`）一起读出来 —— 删的时候不删它们，就出现
    「说删了、recall 还找得到」。现在与读同口径，返回真实行数，让上层能如实汇报。
    """
    layer = (layer or "").strip().lower()
    if layer not in LAYERS:
        return 0
    n = 0
    scopes = _scope_list(layer)
    try:
        from ..storage import memory as _m
        for sc in scopes:
            try:
                n += int(_m.delete(key, scope=sc) or 0)
            except Exception:
                continue
    except Exception as _e:
        _qnote(_e, "memory/layers.py:132")
    # 语义索引按同样的 scope 键存，一并清掉（尽力而为，失败不影响计数）
    try:
        from ..storage import vector as _v
        for sc in scopes:
            try:
                _v.delete(sc, key)
            except Exception:
                continue
    except Exception as _e:
        _qnote(_e, "memory/layers.py:142")
    return n


# ── 读 ───────────────────────────────────────────────────
def load(layer: str, name: str = "", limit: int = 100) -> list:
    """读某一层的全部记忆。返回 [(scope, key, value), ...]"""
    rows = []
    try:
        from ..storage import memory as _m
        for sc in _scope_list(layer):
            try:
                rows.extend(_m.all_(scope=sc) or [])
            except Exception:
                continue
    except Exception as _e:
        _qnote(_e, "memory/layers.py:158")
    return rows[:limit]


def _filter_low_relevance(cand):
    """丢掉明显低相关的近邻候选（`recall` 的排序后置过滤）。

    [2026-11-03 检索质量] 关键词 LIKE 会把"值里顺带提到"的条目也带出来
    （例如查「build 命令」时值里含「命令」的无关条目），它们在 longterm 打分
    里分数明显偏低。规则：
      · 有 >=2 条**带分**候选才过滤（说明打分工作正常）；否则原样返回 ——
        老数据可能没镜像进 longterm，只靠关键词命中的条目不能一刀切丢掉；
      · 保留第一名；其余分数 < 最高分 × 0.2 的视为噪声丢弃；
      · 输入是 [(scope,key,value,score,priority)]，返回同构列表（可能更短）。
    """
    if not cand:
        return cand
    scored_n = sum(1 for c in cand if float(c[3]) > 0)
    best = max(float(c[3]) for c in cand)
    if scored_n < 2 or best <= 0:
        return cand
    kept = []
    for c in cand:
        s = float(c[3])
        if kept and s < best * 0.2:
            continue
        kept.append(c)
    return kept


def recall(query: str, layers=None, limit: int = 30) -> list:
    """按相关度跨层检索。返回 [(scope, key, value), ...]，越相关越前。

    [2026-11-03 检索质量] 原来只按层顺序 + 数据库顺序返回，**没用任何打分**：
    刚写的高权重条目与三年前的旧条目并列，而且 `remember` 镜像进 longterm.db
    的条目（那里有 IDF × 时间衰减 × 访问加成 × 手写权重）在这里**根本搜不到**。
    现在：关键词候选与 longterm 打分合并，按分排序；层"具体优先"只在并列时
    决定次序；longterm 独有条目（比如别的入口写入的长记忆）也会返回。
    """
    use = [l for l in (layers or LAYERS) if l in LAYERS]
    cand = []      # [(scope, key, value, score, priority)]
    seen = set()
    # [2026-11-03 检索质量] 关键词阶段也做查询扩展（同义词/英文纠错），
    # 否则「配置写在哪」永远搜不到写着 "config.toml" 的记忆。
    terms = [query]
    try:
        from . import query_expand as _qe
        terms = _qe.expand(query, limit=8) or [query]
    except Exception:                                        # noqa: BLE001
        terms = [query]
    try:
        from ..storage import memory as _m
        for layer in use:
            prio = LAYERS.index(layer)
            for sc in _scope_list(layer):
                for q_term in terms:
                    try:
                        rows = _m.search(q_term, scope=sc) or []
                    except Exception:
                        rows = []
                    for r in rows:
                        k = (r[0], r[1])
                        if k in seen:
                            continue
                        seen.add(k)
                        cand.append((r[0], r[1], r[2], 0.0, prio))
    except Exception as _e:
        _qnote(_e, "memory/layers.py:186")

    # 长记忆打分：给候选补分 + 并入只存在于 longterm 的条目
    scored = []
    try:
        from . import longterm as _lt
        from .. import config as _cfg
        _half = float(getattr(_cfg, "LONGTERM_HALF_LIFE_DAYS", 30) or 30)
        scored = _lt.recall(query, top=max(10, int(limit or 30)),
                            half_life_days=_half)
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "memory/layers.recall:longterm")

    if scored:
        by_text = {"%s: %s" % (k, v): i for i, (sc, k, v, _s, _p)
                   in enumerate(cand)}

        def _prio(scope):
            if scope.startswith("session:"):
                return 0
            if scope.startswith("workspace:"):
                return 1
            if scope.startswith("project:"):
                return 2
            return 3

        for p in scored:
            txt = str(p.get("text") or "")
            sc = str(p.get("scope") or "")
            score = float(p.get("score") or 0.0)
            idx = by_text.get(txt)
            if idx is not None:
                s0, k0, v0, old, prio = cand[idx]
                cand[idx] = (s0, k0, v0, max(old, score), prio)
                continue
            add_k, add_v = txt, ""
            if ": " in txt:
                add_k, add_v = txt.split(": ", 1)
            kk = (sc, add_k)
            if kk in seen:
                continue
            seen.add(kk)
            cand.append((sc, add_k, add_v, score, _prio(sc)))

    cand.sort(key=lambda x: (-float(x[3]), x[4]))
    cand = _filter_low_relevance(cand)
    return [(sc, k, v) for sc, k, v, _s, _p in cand[:limit]]


def counts() -> dict:
    """各层条数，便于一眼看出"记忆写在哪个层了"。"""
    out = {}
    for layer in LAYERS:
        n = 0
        for sc in _scope_list(layer):
            try:
                from ..storage import memory as _m
                n += len(_m.all_(scope=sc) or [])
            except Exception as _e:
                _qnote(_e, "memory/layers.py:200")
        out[layer] = n
    return out


def render_all(limit_each: int = 12) -> str:
    """四层全貌，给 memory_layers 工具用。"""
    lines = []
    for layer in ("user", "project", "workspace", "session"):
        rows = load(layer, limit=limit_each)
        lines.append("【%s记忆】scope=%s  共 %d 条"
                     % (LAYER_LABEL[layer], scope_of(layer), len(rows)))
        if not rows:
            lines.append("  （空）")
        for sc, k, v in rows[:limit_each]:
            lines.append("  %s = %s" % (k, str(v)[:80]))
        lines.append("")
    return "\n".join(lines)


# ── 注入系统提示词 ───────────────────────────────────────
#: 每层注入的字符预算：用户/项目是长期事实，工作区是当前进展
LAYER_BUDGET = {"user": 220, "project": 320, "workspace": 220}

#: 每层最多取几条（宁少勿多：这里只是「不知道用户问什么」时的兜底）
LAYER_TOP = 4


def prompt_block(max_chars: int = 1200) -> str:
    """分层记忆摘要（**有预算、有上限**，不再全量发送）。

    [2026-10-25 用户「合理发送记忆而不是每次全量发送」]
    旧实现：每层取 20 行拼成一大段，最后 `text[:max_chars]` 硬截断 ——
    前面层塞满后，后面的记忆永远进不了上下文，而且每轮都发同样一大坨。
    现在：每层只取最近/最重要的几条、各自有字符预算、单条截断，整体不超
    `max_chars`。真正的「按本轮相关度选」由 `memory/longterm.py` 负责，
    这里只做**没有 query 时**的兜底摘要。
    """
    parts = []
    left = max(120, int(max_chars or 1200))
    for layer in ("user", "project", "workspace"):
        rows = load(layer, limit=LAYER_TOP)
        if not rows:
            continue
        label = LAYER_LABEL[layer]
        budget = min(LAYER_BUDGET.get(layer, 200), left)
        if budget <= 0:
            break
        items, used = [], 0
        for _, k, v in rows:
            piece = "%s=%s" % (k, " ".join(str(v).split())[:60])
            if used + len(piece) + 2 > budget:
                break
            items.append(piece)
            used += len(piece) + 2
        if not items:
            continue
        line = "- %s记忆（%s）：%s" % (label, scope_of(layer), "；".join(items))
        if len(line) > budget:
            line = line[:budget]
        parts.append(line)
        left -= len(line) + 1
    if not parts:
        return ""
    head = ("\n## 长期记忆（分层摘要，每层最多 %d 条）\n" % LAYER_TOP
            + "用户记忆跨项目通用；项目记忆跟着这份代码；工作区记忆是当前这件事的进展。\n")
    text = head + "\n".join(parts) + "\n"
    return text[:max(120, int(max_chars or 1200))]
