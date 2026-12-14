# -*- coding: utf-8 -*-
"""依赖表拓扑排序与**具体环路**检测（纯标准库，零第三方依赖）。

定位
----
输入是一张「节点 → 依赖列表」的表（``{"a": ["b", "c"]}`` 表示 ``a`` 依赖
``b``、``c``，即 ``b`` / ``c`` 必须先于 ``a``），输出是排序结果与结论数据。
本模块只做**纯排序与环检测**：不执行节点、不写盘、不建事件、不认业务，
与 ``core/task_graph.py``（DAG 执行引擎）是「排」与「跑」的关系，两者
互不 import，也不重复实现执行器。

语义（逐条对应验收项）
----------------------
1. **稳定排序**：就绪集合用「输入下标最小堆」出队，并列节点永远按输入
   顺序出现；不拿 ``set`` 迭代顺序或哈希顺序当排序依据。同一张表、同一
   输入顺序，任意 ``PYTHONHASHSEED`` 下结果逐项相同。
2. **有环给环本身**：``cycle`` 是首尾相接的节点序列（``["a","b","c","a"]``），
   方向为「依赖方向」——``a`` 依赖 ``b`` 记作 ``a → b``。主环取**最短**环；
   长度相同时取规范化序列字典序最小的那个。其余环列在 ``cycles`` 里。
3. **自依赖是环**：``a`` 依赖 ``a`` 给 ``cycle=["a","a"]``、``code=self_cycle``，
   不是「忽略掉」。
4. **未知依赖**：依赖名不在表内时，默认返回 ``code=unknown_dependency`` 并
   在 ``unknown`` 里列出（去重、按名排序）；``allow_unknown=True`` 时跳过
   这些外部依赖继续排序，``unknown`` 仍然如实回报。
5. **空表 / 单节点**：空表 ``order=[]``、``code=ok_empty``；单节点无依赖
   ``order=[node]``、``code=ok_single``；都不报错。
6. **重复依赖去重但不静默**：同一节点重复声明同一依赖只计一次，同时在
   ``duplicate_dependency`` 里给出 ``{"node","dependency","count"}`` 明细。
7. **结论是数据**：业务结论一律 ``{"ok","code",...}`` 返回、不抛异常；
   只有**参数类型错误**（表不是映射、节点名不是字符串、依赖不是列表、
   依赖名不是字符串、``max_cycles`` 非正整数）才抛
   :class:`DepOrderConfigError`（带 ``code`` / ``message_key`` / ``detail``）。

状态码
------
=====================  ==================================================
``ok_empty``           空表：合法但退化
``ok_single``          单节点：合法但退化
``ok``                 正常排出完整拓扑序
``unknown_dependency`` 依赖里有表外节点，且调用方未允许
``self_cycle``         最短环是自依赖 ``a -> a``
``cycle``              最短环长度 >= 2
=====================  ==================================================

环枚举的边界（两种触顶原因必须分清）
--------------------------------------
主环由逐起点 BFS 求得，**最短性有保证**（含自环）。``cycles`` 里的其余环
用「限制起点为环内最小名」的迭代 DFS 枚举，结果唯一且顺序稳定。

``max_cycles`` 是 ``cycles`` 的**总条数上限（含主环）**，因此：

* ``truncated_reason == "cycle_limit"``：环数超过上限，列表**已装满**
  ``max_cycles`` 条（主环必在其中，且因最短而排首项）——「触顶即装满」；
* ``truncated_reason == "step_budget"``：DFS 边访问步数耗尽（预算
  ``_MAX_STEPS`` 是模块级常量，不随输入改变），列表**可能未装满**——
  这种图上环可能很少，但简单路径极多，预算先于环数上限耗光。

两者都置 ``truncated=True``，语义统一为「枚举未跑完，可能还有更多环」，
而不是「没有更多环」；``truncated_reason`` 只回答「为什么没跑完」。调用方
若要断言「列表已满」，请判 ``reason == "cycle_limit"``，不要只判 ``truncated``。
稠密图上的环数量本身是指数级，不设上限会让一个纯排序模块变成 CPU 黑洞。

用户可见文案
------------
一条文本一个 key（``dep.order.*``），模块内自带 10 语种词条块
:data:`MESSAGES` 作为「词条尚未合并进 ``i18n`` 语种文件」时的兜底；
``_tr`` 优先走 ``xlly_harness.i18n.t``，取不到再按当前语言查 :data:`MESSAGES`，
最后退英文。合并口径见模块底部注释：把 :data:`MESSAGES` 同名 key 抄进
``i18n.py``（zh/en）与 ``i18n_data/<lang>.py`` 即可，调用方无需改动。
i18n 辅助函数的第一个形参刻意命名为 ``msg_key``（不叫 ``key``），避免传入
``key=...`` 时撞成 ``got multiple values for argument 'key'``。

本模块不 import ``os`` / ``sys`` / ``platform``，因此没有平台分支；也不做
任何 I/O，可在任意界面与任意平台进程里安全调用。
"""
from __future__ import annotations

import heapq
from collections.abc import Mapping

__all__ = [
    "OK", "OK_EMPTY", "OK_SINGLE",
    "UNKNOWN_DEPENDENCY", "CYCLE", "SELF_CYCLE",
    "TRUNCATED_CYCLE_LIMIT", "TRUNCATED_STEP_BUDGET",
    "DEFAULT_MAX_CYCLES", "MESSAGES",
    "DepOrderConfigError", "topo_order",
]

# ── 状态码 ────────────────────────────────────────────────────────

OK = "ok"
OK_EMPTY = "ok_empty"
OK_SINGLE = "ok_single"
UNKNOWN_DEPENDENCY = "unknown_dependency"
CYCLE = "cycle"
SELF_CYCLE = "self_cycle"

#: ``truncated_reason`` 取值：环数超过 ``max_cycles``，列表已装满。
TRUNCATED_CYCLE_LIMIT = "cycle_limit"
#: ``truncated_reason`` 取值：DFS 步数预算耗尽，列表**可能**未装满。
TRUNCATED_STEP_BUDGET = "step_budget"

#: ``cycles`` 的总条数上限（**含主环**；正整数，默认 64）。
DEFAULT_MAX_CYCLES = 64

#: 环枚举的 DFS 边访问步数预算：模块级常量，不随输入变化。
#: 它与 ``max_cycles`` 共同防止稠密图上的指数爆炸，也是 ``truncated=True``
#: 的第二种来源（步数耗尽时列表可能未装满，见 ``truncated_reason``）。
_MAX_STEPS = 200000

#: i18n key 前缀：完整 key 形如 ``dep.order.ok``。
_I18N_PREFIX = "dep.order"


# ── 用户可见文案：10 语种词条块（占位符跨语种一致）─────────────────
#
# 处置说明：本批任务被限定为「只新建两个文件」，因此词条先随模块交付；
# 合并时把下面的同名 key 原样抄进 `xlly_harness/i18n.py` 的 zh/en 分区，
# 以及 `xlly_harness/i18n_data/{ja,ko,es,fr,de,ru,pt,zh_tw}.py`。
# 在合并之前，`_tr` 会按「i18n.t → 本表 → 英文」三级兜底，界面不会露 key。

MESSAGES = {
    "dep.order.ok": {
        "zh": "依赖排序完成：{count} 个节点",
        "en": "dependencies ordered: {count} node(s)",
        "ja": "依存関係の並び替えが完了しました：{count} ノード",
        "ko": "의존성 정렬 완료: 노드 {count}개",
        "es": "dependencias ordenadas: {count} nodo(s)",
        "fr": "dépendances triées : {count} nœud(s)",
        "de": "Abhängigkeiten sortiert: {count} Knoten",
        "ru": "зависимости упорядочены: узлов — {count}",
        "pt": "dependências ordenadas: {count} nó(s)",
        "zh-TW": "依賴排序完成：{count} 個節點",
    },
    "dep.order.empty": {
        "zh": "依赖表为空",
        "en": "dependency table is empty",
        "ja": "依存関係テーブルは空です",
        "ko": "의존성 테이블이 비어 있습니다",
        "es": "la tabla de dependencias está vacía",
        "fr": "la table des dépendances est vide",
        "de": "die Abhängigkeitstabelle ist leer",
        "ru": "таблица зависимостей пуста",
        "pt": "a tabela de dependências está vazia",
        "zh-TW": "依賴表為空",
    },
    "dep.order.single": {
        "zh": "单节点，无需排序：{node}",
        "en": "single node, no ordering needed: {node}",
        "ja": "単一ノードのため並び替え不要：{node}",
        "ko": "단일 노드이므로 정렬이 필요 없습니다: {node}",
        "es": "nodo único, no se requiere ordenación: {node}",
        "fr": "nœud unique, aucun tri nécessaire : {node}",
        "de": "einzelner Knoten, keine Sortierung nötig: {node}",
        "ru": "единственный узел, сортировка не требуется: {node}",
        "pt": "nó único, nenhuma ordenação necessária: {node}",
        "zh-TW": "單節點，無需排序：{node}",
    },
    "dep.order.cycle": {
        "zh": "检测到依赖环：{cycle}",
        "en": "dependency cycle detected: {cycle}",
        "ja": "依存関係の循環を検出しました：{cycle}",
        "ko": "의존성 순환이 감지되었습니다: {cycle}",
        "es": "se detectó un ciclo de dependencias: {cycle}",
        "fr": "cycle de dépendances détecté : {cycle}",
        "de": "Abhängigkeitszyklus erkannt: {cycle}",
        "ru": "обнаружен цикл зависимостей: {cycle}",
        "pt": "ciclo de dependências detectado: {cycle}",
        "zh-TW": "偵測到依賴環：{cycle}",
    },
    "dep.order.self_cycle": {
        "zh": "检测到自依赖：{node} 依赖自身",
        "en": "self dependency detected: {node} depends on itself",
        "ja": "自己依存を検出しました：{node} が自身に依存しています",
        "ko": "자기 의존이 감지되었습니다: {node}이(가) 자신에게 의존합니다",
        "es": "se detectó una autodependencia: {node} depende de sí mismo",
        "fr": "autodépendance détectée : {node} dépend de lui-même",
        "de": "Selbstabhängigkeit erkannt: {node} hängt von sich selbst ab",
        "ru": "обнаружена самозависимость: {node} зависит от самого себя",
        "pt": "autodependência detectada: {node} depende de si mesmo",
        "zh-TW": "偵測到自依賴：{node} 依賴自身",
    },
    "dep.order.unknown": {
        "zh": "存在未知依赖：{missing}",
        "en": "unknown dependencies: {missing}",
        "ja": "不明な依存関係があります：{missing}",
        "ko": "알 수 없는 의존성이 있습니다: {missing}",
        "es": "dependencias desconocidas: {missing}",
        "fr": "dépendances inconnues : {missing}",
        "de": "unbekannte Abhängigkeiten: {missing}",
        "ru": "неизвестные зависимости: {missing}",
        "pt": "dependências desconhecidas: {missing}",
        "zh-TW": "存在未知依賴：{missing}",
    },
    "dep.order.err.table_type": {
        "zh": "依赖表必须是「节点 → 列表」的映射",
        "en": "dependency table must be a mapping of node -> list",
        "ja": "依存関係テーブルは「ノード → リスト」のマッピングである必要があります",
        "ko": "의존성 테이블은 '노드 → 리스트' 매핑이어야 합니다",
        "es": "la tabla de dependencias debe ser un mapa de nodo -> lista",
        "fr": "la table des dépendances doit être un mapping nœud -> liste",
        "de": "die Abhängigkeitstabelle muss eine Zuordnung Knoten -> Liste sein",
        "ru": "таблица зависимостей должна быть отображением узел -> список",
        "pt": "a tabela de dependências deve ser um mapa nó -> lista",
        "zh-TW": "依賴表必須是「節點 → 列表」的映射",
    },
    "dep.order.err.node_name": {
        "zh": "第 {position} 个节点名必须是字符串",
        "en": "node name at position {position} must be a string",
        "ja": "{position} 番目のノード名は文字列である必要があります",
        "ko": "{position}번째 노드 이름은 문자열이어야 합니다",
        "es": "el nombre del nodo en la posición {position} debe ser una cadena",
        "fr": "le nom du nœud à la position {position} doit être une chaîne",
        "de": "der Knotenname an Position {position} muss eine Zeichenkette sein",
        "ru": "имя узла в позиции {position} должно быть строкой",
        "pt": "o nome do nó na posição {position} deve ser uma string",
        "zh-TW": "第 {position} 個節點名必須是字串",
    },
    "dep.order.err.deps_type": {
        "zh": "节点 {node} 的依赖必须是列表",
        "en": "dependencies of node {node} must be a list",
        "ja": "ノード {node} の依存関係はリストである必要があります",
        "ko": "노드 {node}의 의존성은 리스트여야 합니다",
        "es": "las dependencias del nodo {node} deben ser una lista",
        "fr": "les dépendances du nœud {node} doivent être une liste",
        "de": "die Abhängigkeiten von Knoten {node} müssen eine Liste sein",
        "ru": "зависимости узла {node} должны быть списком",
        "pt": "as dependências do nó {node} devem ser uma lista",
        "zh-TW": "節點 {node} 的依賴必須是列表",
    },
    "dep.order.err.dep_name": {
        "zh": "节点 {node} 第 {position} 个依赖名必须是字符串",
        "en": "dependency at position {position} of node {node} must be a string",
        "ja": "ノード {node} の {position} 番目の依存名は文字列である必要があります",
        "ko": "노드 {node}의 {position}번째 의존성 이름은 문자열이어야 합니다",
        "es": "la dependencia en la posición {position} del nodo {node} debe ser una cadena",
        "fr": "la dépendance à la position {position} du nœud {node} doit être une chaîne",
        "de": "die Abhängigkeit an Position {position} von Knoten {node} muss eine Zeichenkette sein",
        "ru": "зависимость в позиции {position} узла {node} должна быть строкой",
        "pt": "a dependência na posição {position} do nó {node} deve ser uma string",
        "zh-TW": "節點 {node} 第 {position} 個依賴名必須是字串",
    },
    "dep.order.err.max_cycles": {
        "zh": "max_cycles 必须是正整数",
        "en": "max_cycles must be a positive integer",
        "ja": "max_cycles は正の整数である必要があります",
        "ko": "max_cycles는 양의 정수여야 합니다",
        "es": "max_cycles debe ser un entero positivo",
        "fr": "max_cycles doit être un entier positif",
        "de": "max_cycles muss eine positive Ganzzahl sein",
        "ru": "max_cycles должно быть положительным целым числом",
        "pt": "max_cycles deve ser um número inteiro positivo",
        "zh-TW": "max_cycles 必須是正整數",
    },
}


# ── i18n ─────────────────────────────────────────────────────────

def _tr(msg_key, **kw):
    """取词：``i18n.t`` → 本模块 :data:`MESSAGES` → 英文词条。

    第一个形参叫 ``msg_key`` 而不是 ``key``：调用方 ``kw`` 里一旦出现
    ``key=...``，形参同名会撞出 ``got multiple values for argument 'key'``。
    """
    try:
        from ..i18n import t as _t
        text = _t(msg_key, **kw)
        if text != msg_key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    item = MESSAGES.get(msg_key) or {}
    lang = ""
    try:
        from ..i18n import current as _current
        lang = _current()
    except Exception:                                        # noqa: BLE001
        lang = ""
    text = item.get(lang) or item.get("en") or item.get("zh") or msg_key
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError):
            return text
    return text


class DepOrderConfigError(ValueError):
    """参数类型错误（不是业务结论）：``code`` + ``message_key`` + ``detail``。"""

    def __init__(self, code, message_key, detail=None):
        self.code = code
        self.message_key = message_key
        self.detail = dict(detail or {})
        self.message = _tr(message_key, **self.detail)
        super().__init__("%s: %s" % (code, self.message))


def _config_error(code, name, detail=None):
    return DepOrderConfigError(
        code, "%s.%s" % (_I18N_PREFIX, name), detail)


# ── 输入解析 ─────────────────────────────────────────────────────

def _parse_max_cycles(value):
    """``max_cycles`` 必须是正整数（``bool`` 不算整数）。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _config_error("e_max_cycles", "err.max_cycles",
                            {"max_cycles": value})
    return value


def _parse_table(table):
    """结构校验 + 去重；返回 ``(names, needs, duplicates)``。

    ``names`` 保持表内键的插入顺序（稳定性基准）；``needs[node]`` 是按首次
    出现顺序去重后的依赖列表；``duplicates`` 按（节点输入序, 依赖首现序）排列。
    """
    if not isinstance(table, Mapping):
        raise _config_error("e_table_type", "err.table_type")
    names, needs, duplicates = [], {}, []
    for position, (name, raw) in enumerate(table.items()):
        if not isinstance(name, str):
            raise _config_error("e_node_name", "err.node_name",
                                {"position": position})
        if not isinstance(raw, list):
            raise _config_error("e_deps_type", "err.deps_type", {"node": name})
        counts = {}
        for dep_pos, dep in enumerate(raw):
            if not isinstance(dep, str):
                raise _config_error("e_dep_name", "err.dep_name",
                                    {"node": name, "position": dep_pos})
            counts[dep] = counts.get(dep, 0) + 1
        kept = []
        for dep, count in counts.items():     # dict 保持首次出现顺序
            kept.append(dep)
            if count > 1:
                duplicates.append({"node": name, "dependency": dep,
                                   "count": count})
        names.append(name)
        needs[name] = kept
    return names, needs, duplicates


def _unknown_of(names, needs):
    """表外依赖名：去重 + 按名排序（不依赖 set 迭代顺序）。"""
    known = set(names)
    return sorted({dep for node in names for dep in needs[node]
                   if dep not in known})


def _close(items):
    """用逗号拼接给用户看的名字清单。"""
    return ", ".join(items)


# ── 拓扑序 ───────────────────────────────────────────────────────

def _kahn(names, needs):
    """稳定拓扑序：就绪节点按下标最小堆出队，O(V + E)。

    只有表内依赖算边；表外依赖由调用方先行裁量（默认直接拒绝）。
    """
    index = {name: pos for pos, name in enumerate(names)}
    dependents = {name: [] for name in names}
    remaining = {name: 0 for name in names}
    for name in names:
        for dep in needs[name]:
            if dep in index:
                dependents[dep].append(name)    # 依赖先完成 → 解锁依赖者
                remaining[name] += 1
    ready = [index[name] for name in names if remaining[name] == 0]
    heapq.heapify(ready)
    order = []
    while ready:
        name = names[heapq.heappop(ready)]
        order.append(name)
        for child in dependents[name]:
            remaining[child] -= 1
            if remaining[child] == 0:
                heapq.heappush(ready, index[child])
    return order


# ── 环检测 ───────────────────────────────────────────────────────

def _canonical(cycle):
    """规范化环路：从环内字典序最小的节点名起旋转，保留方向与首尾相接。

    ``["b","c","b"]`` → ``["b","c","b"]``；``["c","b","c"]`` → ``["b","c","b"]``。
    自环 ``[n, n]`` 原样返回。
    """
    body = cycle[:-1]
    if len(body) <= 1:
        return list(cycle)
    best = None
    for pos in range(len(body)):
        rotated = body[pos:] + body[:pos]
        if best is None or rotated < best:
            best = rotated
    return best + [best[0]]


def _cycle_key(cycle):
    """排序键：先比边长（节点数），再比规范化序列字典序。"""
    return (len(cycle) - 1, tuple(cycle))


def _needs_index(names, needs):
    """只保留表内依赖的邻接表（依赖方向：``node → 它依赖的节点``）。"""
    known = set(names)
    return {name: [dep for dep in needs[name] if dep in known]
            for name in names}


def _bfs_from(start, adj):
    """从 ``start`` 沿依赖边 BFS，返回经过 ``start`` 的最短环（无则 ``None``）。

    ``u`` 依赖 ``start`` 时 ``u → start`` 收口，环长 = ``dist[u] + 1``。
    BFS 保证最短；同长多解时取规范化序列最小者，结果与哈希顺序无关。
    """
    dist = {start: 0}
    parent = {start: None}
    queue = [start]
    head = 0
    while head < len(queue):
        node = queue[head]
        head += 1
        for child in adj[node]:
            if child not in dist:
                dist[child] = dist[node] + 1
                parent[child] = node
                queue.append(child)
    best = None
    for closer in queue:
        if start not in adj[closer]:
            continue
        body = []
        cursor = closer
        while cursor is not None:
            body.append(cursor)
            cursor = parent[cursor]
        body.reverse()                       # start ... closer
        cand = _canonical(body + [start])
        if best is None or _cycle_key(cand) < _cycle_key(best):
            best = cand
    return best


def _shortest_cycle(names, adj):
    """全体起点取最短环；并列按规范化序列字典序决胜。"""
    best = None
    for start in sorted(names):
        found = _bfs_from(start, adj)
        if found is None:
            continue
        if best is None or _cycle_key(found) < _cycle_key(best):
            best = found
    return best


def _enumerate_cycles(names, adj, max_cycles):
    """受限枚举环路 → ``(cycles, truncated_reason)``。

    限制「起点必须是环内字典序最小的节点」以免同一环被多次枚举；后继按名
    排序，结果只与图本身有关，与 ``dict`` / ``set`` 迭代顺序无关。

    ``max_cycles`` 是总条数上限（含主环）。原因取值：
      * ``""``：跑完且未触顶；
      * :data:`TRUNCATED_CYCLE_LIMIT`：已达上限还想再放，列表已满；
      * :data:`TRUNCATED_STEP_BUDGET`：步数预算耗尽，列表可能未满。
    """
    ordered = sorted(names)
    rank = {name: pos for pos, name in enumerate(ordered)}
    ordered_adj = {name: sorted(adj[name], key=rank.__getitem__)
                   for name in ordered}
    found, reason, steps = {}, "", 0
    for start in ordered:
        if reason:
            break
        path, on_path = [start], {start}
        stack = [(start, 0)]
        while stack:
            node, cursor = stack[-1]
            children = ordered_adj[node]
            if cursor >= len(children):
                stack.pop()
                on_path.discard(node)
                path.pop()
                continue
            child = children[cursor]
            stack[-1] = (node, cursor + 1)
            steps += 1
            if steps > _MAX_STEPS:
                reason = TRUNCATED_STEP_BUDGET
                break
            if rank[child] < rank[start]:
                continue
            if child == start:
                cycle = _canonical(path + [start])
                key = tuple(cycle)
                if key not in found:
                    if len(found) >= max_cycles:
                        reason = TRUNCATED_CYCLE_LIMIT
                        break
                    found[key] = cycle
                continue
            if child in on_path:
                continue
            on_path.add(child)
            path.append(child)
            stack.append((child, 0))
    return list(found.values()), reason


def _collect_cycles(names, needs, max_cycles):
    """主环（必含）+ 其余环，统一按环键排序并截到 ``max_cycles`` 条。

    主环由 BFS 单独求出，因此即使 DFS 枚举被截图顺序挡住，主环也一定在
    ``cycles`` 里且因最短而排首项；截尾只会丢长环。
    """
    adj = _needs_index(names, needs)
    primary = _shortest_cycle(names, adj)
    extras, reason = _enumerate_cycles(names, adj, max_cycles)
    unique = {}
    for cycle in [primary] + extras:
        if cycle is not None:
            unique.setdefault(tuple(cycle), list(cycle))
    cycles = sorted(unique.values(), key=_cycle_key)
    if len(cycles) > max_cycles:
        cycles = cycles[:max_cycles]
        reason = reason or TRUNCATED_CYCLE_LIMIT
    return primary, cycles, reason


# ── 结果信封 ─────────────────────────────────────────────────────

_FIELDS = ("ok", "code", "order", "cycle", "cycles", "cycle_count",
           "truncated", "truncated_reason", "unknown", "duplicate_dependency",
           "node_count", "message_key", "message")


def _result(**fields):
    """固定字段的结果信封；``cycle_count`` 由 ``cycles`` 派生。"""
    out = {"ok": True, "code": OK, "order": [], "cycle": [], "cycles": [],
           "truncated": False, "truncated_reason": "", "unknown": [],
           "duplicate_dependency": [], "node_count": 0,
           "message_key": "", "message": ""}
    out.update(fields)
    out["cycle_count"] = len(out["cycles"])
    return out


def _with_message(payload, name, **kw):
    """补上 ``message_key`` / ``message``（文案走 i18n，不写死句子）。"""
    msg_key = "%s.%s" % (_I18N_PREFIX, name)
    payload["message_key"] = msg_key
    payload["message"] = _tr(msg_key, **kw)
    return payload


# ── 公开入口 ─────────────────────────────────────────────────────

def topo_order(table, *, allow_unknown=False, max_cycles=DEFAULT_MAX_CYCLES):
    """对「节点 → 依赖列表」做稳定拓扑排序，并对有环的情形给出具体环路。

    参数
    ----
    table
        映射（``dict`` 等），键是节点名（``str``），值是依赖名列表
        （严格 ``list``，元素为 ``str``；``tuple`` 等一律按类型错误处理）。
        键的插入顺序是稳定排序的并列基准。
    allow_unknown
        依赖名不在表内时是否容忍。默认 ``False``：返回
        ``code=unknown_dependency``，``unknown`` 列出缺失名（去重、按名排序），
        不给 ``order``。``True``：跳过这些外部依赖继续排序，``unknown``
        仍然如实回报。
    max_cycles
        ``cycles`` 的**总条数上限（含主环）**，正整数，默认
        :data:`DEFAULT_MAX_CYCLES`。下限为 1：模块契约要求有环必须给出环，
        取 0 等于要求「检出环但不许列出环」，契约不可满足，故按配置错误
        处理而不是静默返回空列表。

    返回
    ----
    ``dict``，字段固定为 :data:`_FIELDS`。``ok`` 表示「产出了完整拓扑序」，
    因此有环与未知依赖都是 ``ok=False``；``cycle`` 是主环（最短，自环记作
    ``[n, n]``），``cycles`` 是已找到的环（主环在首项，总条数 <=
    ``max_cycles``），``truncated`` 表示枚举是否触顶，``truncated_reason``
    区分两种触顶原因：``"cycle_limit"``（列表已装满 ``max_cycles`` 条）或
    ``"step_budget"``（步数预算 ``_MAX_STEPS`` 耗尽，列表可能未装满）。

    异常
    ----
    只有参数类型错误抛 :class:`DepOrderConfigError`；业务结论全部是数据。
    """
    limit = _parse_max_cycles(max_cycles)
    names, needs, duplicates = _parse_table(table)
    unknown = _unknown_of(names, needs)
    node_count = len(names)
    common = {"node_count": node_count, "unknown": unknown,
              "duplicate_dependency": duplicates}

    if unknown and not allow_unknown:
        payload = _result(ok=False, code=UNKNOWN_DEPENDENCY, **common)
        return _with_message(payload, "unknown", missing=_close(unknown))

    order = _kahn(names, needs)
    if len(order) == node_count:
        if node_count == 0:
            payload = _result(ok=True, code=OK_EMPTY, order=[], **common)
            return _with_message(payload, "empty")
        if node_count == 1:
            payload = _result(ok=True, code=OK_SINGLE, order=order, **common)
            return _with_message(payload, "single", node=order[0])
        payload = _result(ok=True, code=OK, order=order, **common)
        return _with_message(payload, "ok", count=node_count)

    primary, cycles, reason = _collect_cycles(names, needs, limit)
    if primary is None:                      # 理论上不会发生：Kahn 未排完必有环
        payload = _result(ok=False, code=CYCLE, truncated=bool(reason),
                          truncated_reason=reason, **common)
        return _with_message(payload, "cycle", cycle="")
    self_loop = len(primary) == 2
    payload = _result(ok=False, code=SELF_CYCLE if self_loop else CYCLE,
                      cycle=primary, cycles=cycles, truncated=bool(reason),
                      truncated_reason=reason, **common)
    if self_loop:
        return _with_message(payload, "self_cycle", node=primary[0])
    return _with_message(payload, "cycle", cycle=" -> ".join(primary))
