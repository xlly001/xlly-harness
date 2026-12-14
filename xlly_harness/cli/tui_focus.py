# -*- coding: utf-8 -*-
"""TUI 焦点树 / 模态栈 / 键位路由统一层（R136.94 / T664–T668）。

问题（为什么要有这一层）
------------------------
现在「这个键归谁处理」分散在四处各自判断：

  · `cli/tui_keys.py`（`handle_key` 的七段守卫链）
  · `cli/tui_mouse.py`（鼠标命中、拖选、点击分发）
  · `cli/tui_popups.py`（按钮上方小弹窗的键位）
  · `cli/tui_dialogs.py`（整屏对话框的键位）

每处都自己回答「Esc 关谁 / Tab 去哪 / Enter 归谁」，没有共同的焦点模型，
于是同一个键在不同层里的语义只能靠调用顺序（谁写在前面）隐式约定。
`tui_hit.modal_stack()` 已经给出了一个「弹层优先级」的雏形
（popup > dialog > plan > ask），但它是硬编码的字符串列表，不能压栈、
不能注入上限，也没有「这层不要这个键」的显式回答。

本模块提供三件东西，全部纯标准库、可单测、**本轮不接线**：

  1. `FocusTree`：有顺序的焦点树。Tab / Shift+Tab 按深度优先遍历，
     跳过隐藏节点与不可聚焦节点，首尾环回；隐藏节点的整棵子树一并跳过。
  2. `ModalStack`：模态栈，`push/pop/top/depth`，上限可注入（默认 8）。
  3. `KeyRouter`：从栈顶往下逐层问「你要不要这个键」，首个明确返回 True
     的层获胜，全部拒绝才落到主视图。**返回 None 视为未消费**——这正是
     旧代码里最危险的形态：`_dialog_key` 没有返回值，而调用方无条件
     `return True`，于是任何面板打开时未处理的键都被静默吞掉。
     Esc 是特例：只问最顶层；顶层不接手就把它弹掉，绝不穿透去关第二层。

另附只读审计：`audit_key_bindings()` 用 AST 扫描上面四个文件里所有
`k == "..."` / `k in (...)` / `k[0] in (...)` 形态的键位绑定，按「同一
键位被两个未证明互斥的上下文绑定」输出冲突清单。**不修改被扫描文件**。

设计约束
--------
· 零第三方依赖；不 import `tui_loop`（避免新增 import 环）。
· 用户可见文案走 i18n key。本轮禁止改 `i18n.py` / `i18n_data/*`，所以
  本文件自带 10 语种兜底表；`_msg()` 先看正式表里有没有同名 key，有就走
  正式表，没有才落兜底。key 清单与译文见 `outputs/I18N-KEYS.md`。
"""
from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass
from itertools import combinations

__all__ = [
    "LANGS",
    "FocusError",
    "FocusNode",
    "FocusTree",
    "ModalStackFull",
    "ModalStack",
    "RouteResult",
    "KeyRouter",
    "KeyBinding",
    "KeyConflict",
    "AuditReport",
    "SCAN_FILES",
    "collect_key_bindings",
    "find_conflicts",
    "audit_key_bindings",
    "render_audit",
]

#: 与 `xlly_harness.i18n.LANGS` 保持一致的 10 个预设语种（本地副本，避免
#: 在模块级 import 包内模块）。
LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

#: 用户可见文案的兜底表。key 已按 `outputs/I18N-KEYS.md` 登记，待正式
#: i18n 表开放修改后整段并入；眼下先保证 10 语种齐全、不缺文案。
_FALLBACK = {
    "tui.focus.stack_full": {
        "zh": "模态栈已达上限（{limit} 层），拒绝再压入：{name}",
        "en": "Modal stack is full (limit {limit}); refusing to push: {name}",
        "ja": "モーダルスタックが上限（{limit} 層）に達したため、{name} を積めません",
        "ko": "모달 스택이 한도({limit}개)에 도달해 {name}을(를) 더 쌓을 수 없습니다",
        "es": "La pila modal alcanzó el límite ({limit}); no se puede apilar: {name}",
        "fr": "La pile modale a atteint sa limite ({limit}) ; impossible d'empiler : {name}",
        "de": "Der Modalstapel ist voll (Grenze {limit}); {name} kann nicht abgelegt werden",
        "ru": "Стек модальных окон заполнен (предел {limit}); нельзя добавить: {name}",
        "pt": "A pilha modal atingiu o limite ({limit}); não é possível empilhar: {name}",
        "zh-TW": "模態棧已達上限（{limit} 層），拒絕再壓入：{name}",
    },
    "tui.focus.node_dup": {
        "zh": "焦点树中存在重复节点：{node}",
        "en": "Duplicate focus node in tree: {node}",
        "ja": "フォーカスツリーに重複ノードがあります：{node}",
        "ko": "포커스 트리에 중복 노드가 있습니다: {node}",
        "es": "Nodo de foco duplicado en el árbol: {node}",
        "fr": "Nœud de focus en double dans l'arbre : {node}",
        "de": "Doppelter Fokusnoten im Baum: {node}",
        "ru": "Повторяющийся узел фокуса в дереве: {node}",
        "pt": "Nó de foco duplicado na árvore: {node}",
        "zh-TW": "焦點樹中存在重複節點：{node}",
    },
    "tui.focus.node_missing": {
        "zh": "焦点节点不存在：{node}",
        "en": "Focus node not found: {node}",
        "ja": "フォーカスノードが存在しません：{node}",
        "ko": "포커스 노드가 없습니다: {node}",
        "es": "Nodo de foco inexistente: {node}",
        "fr": "Nœud de focus introuvable : {node}",
        "de": "Fokusnoten nicht gefunden: {node}",
        "ru": "Узел фокуса не найден: {node}",
        "pt": "Nó de foco não encontrado: {node}",
        "zh-TW": "焦點節點不存在：{node}",
    },
    "tui.focus.tree_empty": {
        "zh": "焦点树没有可聚焦节点（Tab 无处可去）",
        "en": "The focus tree has no focusable node (Tab has nowhere to go)",
        "ja": "フォーカス可能なノードがありません（Tab の移動先なし）",
        "ko": "포커스 가능한 노드가 없습니다(Tab 이동 대상 없음)",
        "es": "El árbol de foco no tiene nodos enfocables (Tab no tiene destino)",
        "fr": "Aucun nœud focalisable (Tab n'a nulle part où aller)",
        "de": "Kein fokussierbarer Knoten (Tab hat kein Ziel)",
        "ru": "Нет фокусируемых узлов (Tab некуда перейти)",
        "pt": "Nenhum nó focável (Tab não tem para onde ir)",
        "zh-TW": "焦點樹沒有可聚焦節點（Tab 無處可去）",
    },
    "tui.focus.unconsumed": {
        "zh": "按键未被任何层消费：{key}（已交给主视图：{handler}）",
        "en": "Key was not consumed by any layer: {key} (handed to main view: {handler})",
        "ja": "キーはどの層でも消費されませんでした：{key}（メインビューへ：{handler}）",
        "ko": "어떤 계층도 키를 소비하지 않았습니다: {key} (메인 뷰: {handler})",
        "es": "Ninguna capa consumió la tecla: {key} (pasada a la vista principal: {handler})",
        "fr": "Aucune couche n'a consommé la touche : {key} (transmise à la vue principale : {handler})",
        "de": "Keine Ebene hat die Taste verbraucht: {key} (an Hauptansicht: {handler})",
        "ru": "Ни один слой не обработал клавишу: {key} (передано главному виду: {handler})",
        "pt": "Nenhuma camada consumiu a tecla: {key} (enviada à visão principal: {handler})",
        "zh-TW": "按鍵未被任何層消費：{key}（已交給主視圖：{handler}）",
    },
    "tui.focus.no_handler": {
        "zh": "{site} 没有可用的按键处理器（按未消费处理）",
        "en": "{site} has no key handler (treated as not consumed)",
        "ja": "{site} にキーハンドラがありません（未消費として扱う）",
        "ko": "{site}에 키 핸들러가 없습니다(미소비로 처리)",
        "es": "{site} no tiene manejador de teclas (se trata como no consumido)",
        "fr": "{site} n'a pas de gestionnaire de touches (traité comme non consommé)",
        "de": "{site} hat keinen Tastenhandler (als nicht verbraucht behandelt)",
        "ru": "У {site} нет обработчика клавиш (считается необработанным)",
        "pt": "{site} não tem manipulador de teclas (tratado como não consumido)",
        "zh-TW": "{site} 沒有可用的按鍵處理器（按未消費處理）",
    },
    "tui.focus.none_declined": {
        "zh": "{site} 返回 None（按「未消费」处理，禁止默认吞键）",
        "en": "{site} returned None (treated as \"not consumed\"; swallowing by default is forbidden)",
        "ja": "{site} が None を返しました（「未消費」として扱う。既定で飲み込むのは禁止）",
        "ko": "{site}가 None을 반환했습니다(\"미소비\"로 처리, 기본 삼킴 금지)",
        "es": "{site} devolvió None (se trata como \"no consumido\"; prohibido tragarlo por defecto)",
        "fr": "{site} a renvoyé None (traité comme « non consommé » ; l'absorption par défaut est interdite)",
        "de": "{site} gab None zurück (als „nicht verbraucht\" gewertet; Standard-Verschlucken verboten)",
        "ru": "{site} вернул None (считается «не обработано»; глушение по умолчанию запрещено)",
        "pt": "{site} retornou None (tratado como \"não consumido\"; engolir por padrão é proibido)",
        "zh-TW": "{site} 返回 None（按「未消費」處理，禁止預設吞鍵）",
    },
    "tui.focus.handler_error": {
        "zh": "{site} 处理按键时抛出 {err}（按未消费处理）",
        "en": "{site} raised {err} while handling the key (treated as not consumed)",
        "ja": "{site} がキー処理中に {err} を送出しました（未消費として扱う）",
        "ko": "{site}가 키 처리 중 {err}을(를) 발생했습니다(미소비로 처리)",
        "es": "{site} lanzó {err} al manejar la tecla (se trata como no consumido)",
        "fr": "{site} a levé {err} pendant le traitement de la touche (traité comme non consommé)",
        "de": "{site} hat beim Tastenhandling {err} ausgelöst (als nicht verbraucht behandelt)",
        "ru": "{site} выбросил {err} при обработке клавиши (считается необработанным)",
        "pt": "{site} lançou {err} ao tratar a tecla (tratado como não consumido)",
        "zh-TW": "{site} 處理按鍵時拋出 {err}（按未消費處理）",
    },
    "tui.focus.audit_header": {
        "zh": "TUI 键位冲突审计",
        "en": "TUI key conflict audit",
        "ja": "TUI キー競合監査",
        "ko": "TUI 키 충돌 감사",
        "es": "Auditoría de conflictos de teclas de TUI",
        "fr": "Audit des conflits de touches TUI",
        "de": "TUI-Tastenkonfliktprüfung",
        "ru": "Аудит конфликтов клавиш TUI",
        "pt": "Auditoria de conflitos de teclas da TUI",
        "zh-TW": "TUI 鍵位衝突審計",
    },
    "tui.focus.audit_summary": {
        "zh": "扫描 {files} 个文件、{bindings} 处键位绑定、{keys} 个不同键位；冲突 {conflicts} 组",
        "en": "Scanned {files} files, {bindings} key bindings, {keys} distinct keys; {conflicts} conflict group(s)",
        "ja": "{files} ファイル、{bindings} 件のキー割当、{keys} 種のキーを走査；競合 {conflicts} 組",
        "ko": "파일 {files}개, 키 바인딩 {bindings}건, 서로 다른 키 {keys}개 스캔; 충돌 {conflicts}건",
        "es": "Se escanearon {files} archivos, {bindings} enlaces de teclas, {keys} teclas distintas; {conflicts} conflicto(s)",
        "fr": "{files} fichiers, {bindings} liaisons de touches, {keys} touches distinctes analysés ; {conflicts} conflit(s)",
        "de": "{files} Dateien, {bindings} Tastenbelegungen, {keys} verschiedene Tasten geprüft; {conflicts} Konflikt(e)",
        "ru": "Проверено файлов: {files}, привязок: {bindings}, разных клавиш: {keys}; конфликтов: {conflicts}",
        "pt": "{files} arquivos, {bindings} vínculos de teclas, {keys} teclas distintas verificados; {conflicts} conflito(s)",
        "zh-TW": "掃描 {files} 個檔案、{bindings} 處鍵位綁定、{keys} 個不同鍵位；衝突 {conflicts} 組",
    },
    "tui.focus.audit_clean": {
        "zh": "未发现冲突：{keys} 个键位全部只有一处绑定（或已证明互斥）",
        "en": "No conflicts: all {keys} keys have a single binding (or were proven mutually exclusive)",
        "ja": "競合なし：{keys} 種のキーはすべて単一の割当（または相互排他を証明済み）",
        "ko": "충돌 없음: {keys}개 키 모두 단일 바인딩(또는 상호 배타 증명됨)",
        "es": "Sin conflictos: las {keys} teclas tienen un único enlace (o exclusión mutua probada)",
        "fr": "Aucun conflit : les {keys} touches n'ont qu'une liaison (ou exclusivité prouvée)",
        "de": "Keine Konflikte: alle {keys} Tasten haben genau eine Belegung (oder Ausschließung bewiesen)",
        "ru": "Конфликтов нет: у всех {keys} клавиш одна привязка (или доказано взаимоисключение)",
        "pt": "Sem conflitos: todas as {keys} teclas têm um único vínculo (ou exclusão mútua provada)",
        "zh-TW": "未發現衝突：{keys} 個鍵位全部只有一處綁定（或已證明互斥）",
    },
    "tui.focus.audit_pair": {
        "zh": "{key}：{site_a} ⇄ {site_b}（{scope}）",
        "en": "{key}: {site_a} ⇄ {site_b} ({scope})",
        "ja": "{key}：{site_a} ⇄ {site_b}（{scope}）",
        "ko": "{key}: {site_a} ⇄ {site_b} ({scope})",
        "es": "{key}: {site_a} ⇄ {site_b} ({scope})",
        "fr": "{key} : {site_a} ⇄ {site_b} ({scope})",
        "de": "{key}: {site_a} ⇄ {site_b} ({scope})",
        "ru": "{key}: {site_a} ⇄ {site_b} ({scope})",
        "pt": "{key}: {site_a} ⇄ {site_b} ({scope})",
        "zh-TW": "{key}：{site_a} ⇄ {site_b}（{scope}）",
    },
    "tui.focus.audit_condition": {
        "zh": "上下文：{cond_a} ⟷ {cond_b}（未证明互斥，可能同时成立）",
        "en": "Context: {cond_a} ⟷ {cond_b} (not proven mutually exclusive; may hold at the same time)",
        "ja": "文脈：{cond_a} ⟷ {cond_b}（相互排他を証明できず、同時成立の可能性）",
        "ko": "문맥: {cond_a} ⟷ {cond_b} (상호 배타 미증명, 동시 성립 가능)",
        "es": "Contexto: {cond_a} ⟷ {cond_b} (no se probó exclusión mutua; pueden coincidir)",
        "fr": "Contexte : {cond_a} ⟷ {cond_b} (exclusivité non prouvée ; peuvent coexister)",
        "de": "Kontext: {cond_a} ⟷ {cond_b} (keine gegenseitige Ausschließung bewiesen; kann gleichzeitig gelten)",
        "ru": "Контекст: {cond_a} ⟷ {cond_b} (взаимоисключение не доказано; могут выполняться одновременно)",
        "pt": "Contexto: {cond_a} ⟷ {cond_b} (exclusão mútua não provada; podem coexistir)",
        "zh-TW": "上下文：{cond_a} ⟷ {cond_b}（未證明互斥，可能同時成立）",
    },
}


def _lang():
    """当前界面语言；只接受 10 个预设语种，其余一律回落 zh。"""
    try:
        from ..i18n import current
        code = str(current() or "zh")
    except Exception:                                    # noqa: BLE001
        return "zh"
    return code if code in LANGS else "zh"


def _msg(msg_key, **kw):
    """取文案：正式 i18n 表优先，缺失时落本模块的 10 语种兜底表。"""
    item = None
    try:
        from ..i18n import _MESSAGES
        item = _MESSAGES.get(msg_key)
    except Exception:                                    # noqa: BLE001
        item = None
    if item:
        try:
            from ..i18n import t
            return t(msg_key, **kw)
        except Exception:                                # noqa: BLE001
            pass
    table = _FALLBACK.get(msg_key) or {}
    text = table.get(_lang()) or table.get("zh") or msg_key
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError):
            return text
    return text


class FocusError(ValueError):
    """焦点树/模态栈的用法错误（重复节点、节点不存在等）。"""


# ── 1. 焦点树 ────────────────────────────────────────────────────────────


class FocusNode:
    """焦点树节点。

    `focusable=False` 的分组容器本身不接收焦点，但**子节点照常参与遍历**
    （例如「设置」分组不可聚焦，里面的条目仍然可以 Tab 到）。
    `visible` 可以是 bool，也可以是零参可调用（每次遍历时求值，用来表达
    「这个面板当前被折叠了」这类动态状态）；节点不可见时整棵子树跳过。
    """

    __slots__ = ("node_id", "focusable", "visible", "children", "parent")

    def __init__(self, node_id, focusable=True, visible=True, children=None):
        self.node_id = str(node_id)
        self.focusable = bool(focusable)
        self.visible = visible
        self.children = []
        self.parent = None
        for child in (children or ()):
            self.add(child)

    def add(self, child):
        """追加子节点（保持顺序；同一节点不能挂在两处）。"""
        if not isinstance(child, FocusNode):
            raise FocusError("child must be FocusNode: %r" % (child,))
        if child.parent is not None:
            raise FocusError("focus node already attached: %s" % child.node_id)
        child.parent = self
        self.children.append(child)
        return child

    def is_visible(self):
        """当前是否可见；异常不吞（可见性回调写错应当在测试里立刻暴露）。"""
        vis = self.visible
        return bool(vis() if callable(vis) else vis)

    def walk(self):
        """结构遍历（不看可见性），深度优先、父先于子。"""
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def __repr__(self):                                  # pragma: no cover
        return "<FocusNode %r focusable=%r>" % (self.node_id, self.focusable)


class FocusTree:
    """有顺序的焦点树：Tab / Shift+Tab 的遍历规则都在这里。

    遍历顺序 = 深度优先（父先于子，子按加入顺序）。只把
    「可见 且 可聚焦」的节点放进序列；隐藏节点连同子树跳过。
    """

    def __init__(self, root):
        if not isinstance(root, FocusNode):
            raise FocusError("root must be FocusNode: %r" % (root,))
        self.root = root
        seen = set()
        for node in root.walk():
            if node.node_id in seen:
                raise FocusError(_msg("tui.focus.node_dup", node=node.node_id))
            seen.add(node.node_id)

    def _positions(self):
        """node_id -> 结构 DFS 序号（含隐藏节点），用于「当前节点变隐藏」定位。"""
        pos, i = {}, 0
        for node in self.root.walk():
            pos[node.node_id] = i
            i += 1
        return pos

    def order(self):
        """当前可聚焦节点序列（list[FocusNode]）。"""
        out = []

        def rec(node):
            if not node.is_visible():
                return
            if node.focusable:
                out.append(node)
            for child in node.children:
                rec(child)

        rec(self.root)
        return out

    def ids(self):
        return [n.node_id for n in self.order()]

    def first(self):
        items = self.order()
        return items[0] if items else None

    def last(self):
        items = self.order()
        return items[-1] if items else None

    def _step(self, node_id, delta):
        """从 node_id 前移/后移 delta 步并环回；树空返回 None。"""
        items = self.order()
        if not items:
            return None
        if node_id is None:
            return items[0] if delta >= 0 else items[-1]
        ids = [n.node_id for n in items]
        if node_id in ids:
            return items[(ids.index(node_id) + delta) % len(items)]
        # 当前节点已被隐藏或根本不存在：按结构位置找「它之后的第一个」
        pos = self._positions()
        if str(node_id) not in pos:
            raise FocusError(_msg("tui.focus.node_missing", node=node_id))
        here = pos[str(node_id)]
        ahead = [n for n in items if pos[n.node_id] > here]
        if ahead:
            return ahead[0] if delta >= 0 else ahead[-1]
        return items[0] if delta >= 0 else items[-1]

    def next(self, node_id=None):
        """Tab：下一个可聚焦可见节点（环回）。"""
        return self._step(node_id, 1)

    def prev(self, node_id=None):
        """Shift+Tab：上一个可聚焦可见节点（环回）。"""
        return self._step(node_id, -1)

    def contains(self, node_id):
        return any(n.node_id == str(node_id) for n in self.root.walk())


# ── 2. 模态栈 ────────────────────────────────────────────────────────────


class ModalStackFull(RuntimeError):
    """压栈超过上限。`limit` / `name` 供上层原样转述给用户。"""

    def __init__(self, limit, name):
        self.limit = int(limit)
        self.name = str(name)
        super().__init__(_msg("tui.focus.stack_full", limit=self.limit,
                              name=self.name))


class _ModalEntry:
    """栈里的一个模态：`modal` 可以是带 `handle_key` 的对象，也可以是函数。"""

    __slots__ = ("modal", "name")

    def __init__(self, modal, name=""):
        self.modal = modal
        self.name = str(name or getattr(modal, "name", "") or
                        type(modal).__name__)

    def __repr__(self):                                  # pragma: no cover
        return "<Modal %s>" % self.name


class ModalStack:
    """模态栈：后压入的在栈顶，Esc 只作用于栈顶。"""

    def __init__(self, limit=8):
        limit = int(limit)
        if limit < 1:
            raise ValueError("modal stack limit must be >= 1")
        self._limit = limit
        self._items = []

    @property
    def limit(self):
        return self._limit

    @property
    def depth(self):
        return len(self._items)

    def __len__(self):
        return len(self._items)

    def push(self, modal, name=""):
        """压入一个模态；满栈抛 `ModalStackFull`（不静默丢弃）。"""
        entry = _ModalEntry(modal, name)
        if len(self._items) >= self._limit:
            raise ModalStackFull(self._limit, entry.name)
        self._items.append(entry)
        return entry

    def pop(self):
        """弹出栈顶；空栈返回 None（不抛，调用方自行判断深度）。"""
        if not self._items:
            return None
        return self._items.pop()

    def top(self):
        return self._items[-1] if self._items else None

    def entries(self):
        """自底向顶的条目快照。"""
        return tuple(self._items)

    def names(self):
        return tuple(e.name for e in self._items)

    def clear(self):
        self._items.clear()


# ── 3. 键位路由 ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RouteResult:
    """一次按键路由的完整记录（可回放，便于排障与测试断言）。"""

    key: object
    consumed: bool
    handler: str
    layer: str                          # "modal" | "main" | "none"
    depth_before: int
    depth_after: int
    closed: bool = False                # Esc 是否弹掉了一层
    asked: tuple = ()
    notes: tuple = ()

    def report(self):
        """未消费时的上报文案；已消费返回空串。"""
        if self.consumed:
            return ""
        return _msg("tui.focus.unconsumed", key=_key_text(self.key),
                    handler=self.handler)


def _key_text(key):
    if isinstance(key, tuple):
        return "(" + ", ".join(str(x) for x in key) + ")"
    return str(key)


class _KeyState(str):
    """键处理结果三态：消费 / 未消费 / 异常。

    `bool()` 仍保持布尔语义（只有 consumed 为真），这样旧调用方
    `if self._dialog_key(k):` 或 `bool(...)` 不会因为改成字符串而误判。
    """

    __slots__ = ()

    def __bool__(self):
        return self == KEY_CONSUMED


KEY_CONSUMED = _KeyState("consumed")
KEY_UNCONSUMED = _KeyState("unconsumed")
KEY_ERROR = _KeyState("error")


def key_state(ret):
    """把键处理器返回值归一成三态。

    硬规则：**None 与 False 都是未消费**。历史实现里 `_dialog_key` 大量
    `return`（None）却被调用方无条件当成已消费，这是静默吞键的根源。
    """
    if ret is True or ret is KEY_CONSUMED:
        return KEY_CONSUMED
    if ret is None or ret is False or ret is KEY_UNCONSUMED:
        return KEY_UNCONSUMED
    return KEY_ERROR


def invoke_key(handler, key):
    """调用键处理器，返回 `(三态, 错误描述)`。

    处理器抛异常 → `KEY_ERROR`（并带上异常描述）。异常既不能伪装成
    「已消费」，也不能被静默忽略：调用方必须把它上报给用户。
    """
    try:
        return key_state(handler(key)), ""
    except Exception as exc:                             # noqa: BLE001
        return KEY_ERROR, "%s: %s" % (type(exc).__name__, exc)


def handler_error_text(site, err):
    """处理器异常的用户可见文案（复用既有 `tui.focus.handler_error`，10 语种）。"""
    return _msg("tui.focus.handler_error", site=site, err=err)


def _invoke(handler, key):
    """问一层「你要不要这个键」。

    返回 `(consumed, reason)`。**None 不是消费**：旧代码里最典型的吞键
    形态就是处理函数没有返回值而调用方无条件 return True。这里显式把
    None 归到「未消费」，并让路由把它记进 notes。
    """
    if handler is None:
        return False, "no-handler"
    fn = getattr(handler, "handle_key", None)
    if not callable(fn):
        if callable(handler):
            fn = handler
        else:
            return False, "no-handler"
    try:
        ret = fn(key)
    except Exception as exc:                             # noqa: BLE001
        return False, "error:%s" % type(exc).__name__
    if ret is True:
        return True, "consumed"
    if ret is False:
        return False, "declined"
    if ret is None:
        return False, "none->declined"
    return bool(ret), ("consumed" if ret else "declined")


class KeyRouter:
    """键位路由：模态栈自顶向下询问，未被消费才落主视图。

    Esc 规则与普通键不同：**只问栈顶**。栈顶明确消费（比如只退出面板内
    的编辑态）就停在栈顶；栈顶不接手就把它弹掉——绝不继续往下一层问，
    否则一次 Esc 会连关两层（这正是旧代码 2026-10-26 修过的缺陷）。
    """

    def __init__(self, stack=None, main=None, main_name="main"):
        self.stack = stack if stack is not None else ModalStack()
        self.main = main
        self.main_name = str(main_name)
        self.history = []

    def _note(self, site, reason):
        if reason == "no-handler":
            return _msg("tui.focus.no_handler", site=site)
        if reason == "none->declined":
            return _msg("tui.focus.none_declined", site=site)
        if reason.startswith("error:"):
            return _msg("tui.focus.handler_error", site=site,
                        err=reason.split(":", 1)[1])
        return ""

    def route(self, key):
        """路由一个键，返回并记录 `RouteResult`。"""
        depth_before = self.stack.depth
        if key == "esc":
            if depth_before:
                return self._route_esc_top(key, depth_before)
            # [栈空上冒·硬规则] 0 → 0：Esc 不属于任何模态，必须原样交给
            # 主视图/主循环继续处理。这里**绝不伪造 consumed=True**。
            return self._route_main(key, depth_before, [], [])
        asked, notes = [], []
        for entry in reversed(self.stack.entries()):
            asked.append(entry.name)
            ok, reason = _invoke(entry.modal, key)
            note = self._note(entry.name, reason)
            if note:
                notes.append(note)
            if ok:
                result = RouteResult(
                    key=key, consumed=True, handler=entry.name,
                    layer="modal", depth_before=depth_before,
                    depth_after=self.stack.depth, asked=tuple(asked),
                    notes=tuple(notes))
                self.history.append(result)
                return result
        return self._route_main(key, depth_before, asked, notes)

    def _route_esc_top(self, key, depth_before):
        """Esc 只问栈顶；栈顶拒收才弹掉它，绝不连关两层。"""
        entry = self.stack.top()
        asked, notes = [entry.name], []
        ok, reason = _invoke(entry.modal, key)
        note = self._note(entry.name, reason)
        if note:
            notes.append(note)
        if not ok:
            self.stack.pop()
        result = RouteResult(
            key=key, consumed=True, handler=entry.name,
            layer="modal", depth_before=depth_before,
            depth_after=self.stack.depth, closed=not ok,
            asked=tuple(asked), notes=tuple(notes))
        self.history.append(result)
        return result

    def _route_main(self, key, depth_before, asked, notes):
        """落到主视图：主视图不接就 reported consumed=False（继续上冒）。"""
        ok, reason = _invoke(self.main, key)
        note = self._note(self.main_name, reason)
        if note:
            notes.append(note)
        result = RouteResult(
            key=key, consumed=bool(ok), handler=self.main_name,
            layer="main" if (self.main is not None or ok) else "none",
            depth_before=depth_before, depth_after=self.stack.depth,
            asked=tuple(asked), notes=tuple(notes))
        self.history.append(result)
        return result


# ── 4. 键位冲突审计（只读） ──────────────────────────────────────────────

#: 默认扫描目标（相对 `cli/` 目录）。顺序即报告顺序。
SCAN_FILES = ("tui_keys.py", "tui_mouse.py", "tui_popups.py", "tui_dialogs.py")

#: 被当作「按键变量」的名字。`_mk` 是 `handle_key` 里 `k[0]` 的别名。
#: 只认这三个名字：`_k` 在 `tui_mouse` 里是「消息 kind」，不是按键，误收会
#: 把 `_k in ("thinking", "tool")` 当成键位绑定（实测过，已剔除）。
_KEY_VARS = frozenset({"k", "kk", "_mk"})


@dataclass(frozen=True)
class KeyBinding:
    """一处键位绑定（一条 `k == "x"` 或 `k in ("x", "y")`）。"""

    key: str
    path: str
    func: str
    lineno: int
    form: str                           # "key" | "event"
    predicate: str = ""
    gates: frozenset = frozenset()


@dataclass(frozen=True)
class _Site:
    path: str
    func: str
    lineno: int
    predicates: tuple = ()
    gates: frozenset = frozenset()

    @property
    def label(self):
        return "%s::%s:%d" % (self.path, self.func, self.lineno)


@dataclass(frozen=True)
class KeyConflict:
    """同一键位被两处绑定，且上下文未证明互斥。"""

    key: str
    form: str
    site_a: _Site
    site_b: _Site
    scope: str                          # "cross-file" | "same-file"
    condition: str

    @property
    def display_key(self):
        """事件形态（`k[0]`）加 `event:` 前缀，避免和键位串同名混淆。"""
        return self.key if self.form == "key" else "event:" + self.key


@dataclass(frozen=True)
class AuditReport:
    """审计结果：扫描覆盖 + 冲突清单（0 冲突也要能给出总数与方法）。"""

    files: tuple
    bindings: tuple
    keys: tuple
    conflicts: tuple
    missing: tuple = ()

    def render(self):
        """纯文本报告（10 语种文案来自 `_msg`）。"""
        lines = [_msg("tui.focus.audit_header")]
        lines.append(_msg("tui.focus.audit_summary", files=len(self.files),
                          bindings=len(self.bindings), keys=len(self.keys),
                          conflicts=len(self.conflicts)))
        if not self.conflicts:
            lines.append(_msg("tui.focus.audit_clean", keys=len(self.keys)))
        for conf in self.conflicts:
            lines.append("- " + _msg("tui.focus.audit_pair",
                                     key=conf.display_key,
                                     site_a=conf.site_a.label,
                                     site_b=conf.site_b.label,
                                     scope=conf.scope))
            lines.append("  " + conf.condition)
        if self.missing:
            lines.append("missing: " + ", ".join(self.missing))
        return "\n".join(lines)


def _key_expr(node):
    """判断比较式左边是不是按键变量；返回 "key" / "event" / None。"""
    if isinstance(node, ast.Name) and node.id in _KEY_VARS:
        return "key"
    if isinstance(node, ast.Subscript):
        base = node.value
        sl = node.slice
        if (isinstance(base, ast.Name) and base.id in _KEY_VARS
                and isinstance(sl, ast.Constant) and sl.value == 0):
            return "event"
    return None


def _str_literals(node, eq_tuple=False):
    """把比较式右边拆成字符串字面量列表；不是字面量返回 []。

    `eq_tuple=True` 处理 `k == ("char", "?")`：合并成一个 `char:?` 键位，
    而不是拆成两个假键位。
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        vals = [e.value for e in node.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        if eq_tuple and len(vals) == 2 and vals[0] == "char":
            return ["char:" + vals[1]]
        return vals
    return []


def _gates(predicates):
    """从条件文本里抽出可用于「互斥判定」的标签集合。"""
    out = set()
    for text in predicates:
        low = text.lower()
        out |= _gate_tags(low)
    return frozenset(out)


def _gate_tags(low):
    out = set()
    if re.search(r"\bnot\s+[^()]*\bpopup\b", low) or \
            re.search(r"popup[^)]*is\s+none", low):
        out.add(("popup", False))
    elif "popup" in low:
        out.add(("popup", True))
    if re.search(r"\bnot\s+[^()]*\bdialog\b", low) or \
            re.search(r"dialog[^)]*is\s+none", low):
        out.add(("dialog", False))
    elif "dialog" in low:
        out.add(("dialog", True))
    for val in re.findall(r"kind\s*==\s*[\"']([^\"']+)[\"']", low):
        out.add(("kind", val))
    for group in re.findall(r"kind\s+in\s*\(([^)]*)\)", low):
        for val in re.findall(r"[\"']([^\"']+)[\"']", group):
            out.add(("kind", val))
    for val in re.findall(r"\bmode\s*==\s*[\"']([^\"']+)[\"']", low):
        out.add(("mode", val))
    for group in re.findall(r"\bmode\s+in\s*\(([^)]*)\)", low):
        for val in re.findall(r"[\"']([^\"']+)[\"']", group):
            out.add(("mode", val))
    if "_editing" in low:
        out.add(("editing", True))
    return out


class _BindingVisitor(ast.NodeVisitor):
    """把 `if k ...` 里的键位绑定连同外层条件一起收集出来。"""

    def __init__(self, path):
        self.path = str(path)
        self.bindings = []
        self._funcs = []
        self._preds = []
        self._guards = 0

    def _func(self):
        return ".".join(self._funcs) if self._funcs else "<module>"

    def visit_ClassDef(self, node):
        self._funcs.append(node.name)
        self.generic_visit(node)
        self._funcs.pop()

    def visit_FunctionDef(self, node):
        self._funcs.append(node.name)
        self.generic_visit(node)
        self._funcs.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_If(self, node):
        text = _unparse(node.test)
        guard = _is_type_guard(node)
        self._preds.append(text)
        if guard:
            self._guards += 1
        self.visit(node.test)
        if guard:
            self._guards -= 1
        for stmt in node.body:
            self.visit(stmt)
        self._preds[-1] = "not (%s)" % text
        for stmt in node.orelse:
            self.visit(stmt)
        self._preds.pop()

    def visit_Compare(self, node):
        if self._guards:
            return                           # 类型守卫，不是键位绑定
        form = _key_expr(node.left)
        if form:
            self._record(node, form)
        self.generic_visit(node)

    def _record(self, node, form):
        pred = self._preds[-1] if self._preds else ""
        for op, comp in zip(node.ops, node.comparators):
            if isinstance(op, ast.Eq):
                vals = _str_literals(comp, eq_tuple=True)
            elif isinstance(op, ast.In):
                vals = _str_literals(comp)
            else:
                continue                     # NotEq / NotIn 是排除条件，不是绑定
            for val in vals:
                if not val:
                    continue
                self.bindings.append(KeyBinding(
                    key=str(val), path=self.path, func=self._func(),
                    lineno=int(getattr(node, "lineno", 0) or 0),
                    form=form, predicate=pred,
                    gates=_gates(self._preds)))


def _is_type_guard(node):
    """`if not (isinstance(k, tuple) and k[0] == "char" and k[1]): return` 这类
    前置守卫，是「不是这种事件就直接走人」，不是键位绑定；若当成绑定统计，
    会把 `event:char` 的归属点数量虚增一倍。
    """
    test = node.test
    if not isinstance(test, ast.UnaryOp) or not isinstance(test.op, ast.Not):
        return False
    body = [s for s in node.body if not isinstance(s, ast.Pass)]
    if not body:
        return False
    return all(isinstance(s, (ast.Return, ast.Continue, ast.Break)) for s in body)


def _unparse(node):
    try:
        return ast.unparse(node)
    except Exception:                                    # noqa: BLE001
        return ""


def _scan_source(source, path):
    tree = ast.parse(source, filename=path)
    visitor = _BindingVisitor(path)
    visitor.visit(tree)
    return visitor.bindings


def collect_key_bindings(files=None, base_dir=None):
    """只读扫描四份文件，返回 `KeyBinding` 列表（按文件顺序、行号升序）。"""
    base = base_dir or os.path.dirname(os.path.abspath(__file__))
    names = tuple(files or SCAN_FILES)
    out = []
    for name in names:
        path = os.path.join(base, name)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                source = fh.read()
        except OSError:
            continue
        out.extend(_scan_source(source, name))
    return out


def _provably_disjoint(a, b):
    """两处上下文能否证明不可能同时成立。

    只认三种硬矛盾：同一个全局布尔取反（popup/dialog/editing）、同一个
    全局 `mode` 的不同取值、同一文件内同一个 `kind` 的不同取值。
    跨文件的 `kind` 不比较——`tui_dialogs` 的 kind 属于 dialog，
    `tui_popups` 的 kind 属于 popup，同名不同物。
    """
    for ea, va in a.gates:
        for eb, vb in b.gates:
            if ea != eb or va == vb:
                continue
            if ea in ("popup", "dialog", "editing", "mode"):
                return True
            if ea == "kind" and a.path == b.path:
                return True
    return False


def _site_condition(site):
    text = " && ".join(p for p in site.predicates if p) or "unconditional"
    return text if len(text) <= 120 else text[:117] + "..."


def _conflict_condition(a, b):
    return _msg("tui.focus.audit_condition",
                cond_a="%s [%s]" % (a.label, _site_condition(a)),
                cond_b="%s [%s]" % (b.label, _site_condition(b)))


def find_conflicts(bindings):
    """按「同一键位 × 两个未证明互斥的绑定点」输出冲突（稳定排序）。"""
    by_key = {}
    for bind in bindings:
        by_key.setdefault((bind.form, bind.key), []).append(bind)
    out = []
    for form, key in sorted(by_key):
        grouped = {}
        for bind in by_key[(form, key)]:
            grouped.setdefault((bind.path, bind.func), []).append(bind)
        sites = []
        for (path, func), items in grouped.items():
            gates = set(items[0].gates)
            for item in items[1:]:
                gates &= item.gates        # 取交集：宁可多报，不可漏报
            sites.append(_Site(
                path=path, func=func,
                lineno=min(i.lineno for i in items),
                predicates=tuple(sorted({i.predicate for i in items
                                         if i.predicate})),
                gates=frozenset(gates)))
        sites.sort(key=lambda s: (s.path, s.func, s.lineno))
        for a, b in combinations(sites, 2):
            if _provably_disjoint(a, b):
                continue
            out.append(KeyConflict(
                key=key, form=form, site_a=a, site_b=b,
                scope="cross-file" if a.path != b.path else "same-file",
                condition=_conflict_condition(a, b)))
    return out


def audit_key_bindings(files=None, base_dir=None):
    """执行只读审计并返回 `AuditReport`（不写任何文件、不改被扫描文件）。"""
    base = base_dir or os.path.dirname(os.path.abspath(__file__))
    names = tuple(files or SCAN_FILES)
    missing = [n for n in names if not os.path.isfile(os.path.join(base, n))]
    bindings = collect_key_bindings(names, base)
    keys = tuple(sorted({b.key if b.form == "key" else "event:" + b.key
                         for b in bindings}))
    return AuditReport(files=names, bindings=tuple(bindings), keys=keys,
                       conflicts=tuple(find_conflicts(bindings)),
                       missing=tuple(missing))


def render_audit(report=None):
    """便捷入口：扫描 + 渲染成文本（给 `outputs/REPORT.md` 抄录）。"""
    return (report or audit_key_bindings()).render()
