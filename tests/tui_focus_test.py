# -*- coding: utf-8 -*-
"""tests/tui_focus_test.py —— R136.94 焦点树 / 模态栈 / 键位路由 + 冲突审计自测。

覆盖 AC136.94.1–.8：
  .1 焦点树遍历（Tab / Shift+Tab、环回、跳过隐藏与不可聚焦）
  .2 模态栈（压/弹/上限/注入）
  .3 Esc 只关最顶层，第 4 次才落主视图
  .4 键位未消费必须上报，不得静默吞掉
  .5 冲突审计产出真实冲突清单（键位 / 文件对 / 条件）
  .6 审计只读，不修改被扫描文件
  .7 10 语种文案齐全
  .8 审计判定可证伪（互斥证明真的会压制误报）

跑法：
  cd xlly-harness
  python tests/tui_focus_test.py
"""
import hashlib
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import tui_focus as F  # noqa: E402
from xlly_harness.cli import tui_hit as H  # noqa: E402

FAILS = []
CHECKS = [0]


def check(name, cond, detail=""):
    CHECKS[0] += 1
    if cond:
        print("  ok   %s" % name)
        return True
    print("  FAIL %s%s" % (name, ("  <<< " + str(detail)) if detail else ""))
    FAILS.append(name)
    return False


def eq(name, got, want):
    return check(name, got == want, "got=%r want=%r" % (got, want))


def _modal(name, esc=False, other=False, ret_none=False):
    """最小模态：记录被问过的键，按配置回答。"""

    class _M:
        def __init__(self):
            self.name = name
            self.calls = []

        def handle_key(self, key):
            self.calls.append(key)
            if ret_none:
                return None
            return esc if key == "esc" else other

    return _M()


def _main(answer=False, ret_none=False, raises=None):
    class _Main:
        name = "main"

        def __init__(self):
            self.calls = []

        def handle_key(self, key):
            self.calls.append(key)
            if raises is not None:
                raise raises
            if ret_none:
                return None
            return answer

    return _Main()


# ─────────────────────────────────────────────────────────────────────────
# 1. 焦点树
# ─────────────────────────────────────────────────────────────────────────

SHOW_B2 = [False]


def _build_tree():
    """8 节点、2 个隐藏节点（b2 动态隐藏、c 恒隐藏）。

    root
    ├ a
    │ ├ a1
    │ └ a2
    ├ b
    │ ├ b1
    │ └ b2   (visible=SHOW_B2)
    └ c      (visible=False)
    """
    root = F.FocusNode("root", focusable=False)
    a = root.add(F.FocusNode("a"))
    a.add(F.FocusNode("a1"))
    a.add(F.FocusNode("a2"))
    b = root.add(F.FocusNode("b"))
    b.add(F.FocusNode("b1"))
    b.add(F.FocusNode("b2", visible=lambda: SHOW_B2[0]))
    root.add(F.FocusNode("c", visible=False))
    return root


def test_focus_tree():
    print("[焦点树]")
    SHOW_B2[0] = False
    tree = F.FocusTree(_build_tree())
    eq("8 节点中可聚焦可见 5 个", tree.ids(), ["a", "a1", "a2", "b", "b1"])

    seq, cur = [], "a"
    for _ in range(5):
        seq.append(cur)
        cur = tree.next(cur).node_id
    eq("Tab 完整循环一次且跳过隐藏", seq, ["a", "a1", "a2", "b", "b1"])
    eq("Tab 环回起点", cur, "a")

    rev, cur = [], "a"
    for _ in range(5):
        rev.append(cur)
        cur = tree.prev(cur).node_id
    eq("Shift+Tab 反向循环", rev, ["a", "b1", "b", "a2", "a1"])
    eq("Shift+Tab 环回起点", cur, "a")

    eq("first()", tree.first().node_id, "a")
    eq("last()", tree.last().node_id, "b1")
    eq("start=None 取首个", tree.next(None).node_id, "a")
    eq("prev(None) 取末个", tree.prev(None).node_id, "b1")

    SHOW_B2[0] = True
    eq("动态可见后 b2 加入序列", tree.ids(), ["a", "a1", "a2", "b", "b1", "b2"])
    eq("紧跟 b1 的是 b2", tree.next("b1").node_id, "b2")
    SHOW_B2[0] = False
    eq("动态隐藏后 b2 退出序列", tree.ids(), ["a", "a1", "a2", "b", "b1"])

    try:
        tree.next("ghost")
        check("未知节点抛 FocusError", False)
    except F.FocusError as exc:
        check("未知节点抛 FocusError", "ghost" in str(exc), exc)

    # 隐藏节点的子树整棵跳过
    root = F.FocusNode("r", focusable=False)
    grp = root.add(F.FocusNode("grp", visible=False))
    grp.add(F.FocusNode("grp_child"))
    root.add(F.FocusNode("x"))
    hidden_tree = F.FocusTree(root)
    eq("隐藏节点子树整体跳过", hidden_tree.ids(), ["x"])

    # 不可聚焦容器本身不进序列，但其子节点照常可达
    root2 = F.FocusNode("r2", focusable=False)
    container = root2.add(F.FocusNode("grp2", focusable=False))
    container.add(F.FocusNode("leaf"))
    eq("不可聚焦容器跳过、子节点保留", F.FocusTree(root2).ids(), ["leaf"])

    # 全树无可聚焦节点
    bare = F.FocusTree(F.FocusNode("only", focusable=False))
    eq("空树 next() 返回 None", bare.next(None), None)
    eq("空树 ids() 为空", bare.ids(), [])

    # 重复节点 id 必须在建树时就拒绝
    dup_root = F.FocusNode("d1")
    dup_root.add(F.FocusNode("dup"))
    dup_root.add(F.FocusNode("dup"))
    try:
        F.FocusTree(dup_root)
        check("重复 node_id 抛 FocusError", False)
    except F.FocusError as exc:
        check("重复 node_id 抛 FocusError", "dup" in str(exc), exc)

    # 同一个节点不能挂两处
    shared = F.FocusNode("shared")
    holder = F.FocusNode("holder")
    holder.add(shared)
    try:
        F.FocusNode("other").add(shared)
        check("节点不可重复挂载", False)
    except F.FocusError:
        check("节点不可重复挂载", True)

    check("contains 结构节点", tree.contains("c") and not tree.contains("nope"))


# ─────────────────────────────────────────────────────────────────────────
# 2. 模态栈
# ─────────────────────────────────────────────────────────────────────────


def test_modal_stack():
    print("[模态栈]")
    stack = F.ModalStack()
    eq("默认上限 8", stack.limit, 8)
    eq("初始深度 0", stack.depth, 0)
    eq("空栈 top() 为 None", stack.top(), None)
    eq("空栈 pop() 为 None", stack.pop(), None)

    stack.push(_modal("m1"), "一层")
    stack.push(_modal("m2"), "二层")
    eq("压栈后深度 2", stack.depth, 2)
    eq("top 是最后压入的", stack.top().name, "二层")
    eq("自底向顶顺序", stack.names(), ("一层", "二层"))
    stack.pop()
    eq("弹出一层后深度 1", stack.depth, 1)
    stack.clear()
    eq("clear 后深度 0", stack.depth, 0)

    small = F.ModalStack(limit=3)
    for i in range(3):
        small.push(_modal("p%d" % i))
    try:
        small.push(_modal("overflow"), "第四层")
        check("超过上限抛 ModalStackFull", False)
    except F.ModalStackFull as exc:
        check("超过上限抛 ModalStackFull", exc.limit == 3 and exc.name == "第四层", exc)
    eq("满栈被拒后深度仍为上限", small.depth, 3)

    default8 = F.ModalStack()
    for i in range(8):
        default8.push(_modal("d%d" % i))
    try:
        default8.push(_modal("d8"))
        check("默认上限 8 生效", False)
    except F.ModalStackFull:
        check("默认上限 8 生效", True)

    one = F.ModalStack(limit=1)
    one.push(_modal("only"))
    try:
        one.push(_modal("second"))
        check("上限可注入为 1", False)
    except F.ModalStackFull:
        check("上限可注入为 1", True)

    try:
        F.ModalStack(limit=0)
        check("非法上限抛 ValueError", False)
    except ValueError:
        check("非法上限抛 ValueError", True)


# ─────────────────────────────────────────────────────────────────────────
# 3. 键位路由
# ─────────────────────────────────────────────────────────────────────────


def test_router_esc():
    print("[路由·Esc 逐层退出]")
    main = _main(answer=False)
    stack = F.ModalStack()
    router = F.KeyRouter(stack, main)
    for name in ("m1", "m2", "m3"):
        stack.push(_modal(name), name)

    steps = []
    for _ in range(3):
        res = router.route("esc")
        steps.append((res.depth_before, res.depth_after, res.handler,
                      res.closed, res.layer, res.consumed))
        print("    Esc -> 深度 %d→%d 处理者=%s closed=%s layer=%s"
              % (res.depth_before, res.depth_after, res.handler,
                 res.closed, res.layer))
    eq("三次 Esc 逐层退出", steps, [
        (3, 2, "m3", True, "modal", True),
        (2, 1, "m2", True, "modal", True),
        (1, 0, "m1", True, "modal", True),
    ])

    fourth = router.route("esc")
    print("    第 4 次 Esc -> 深度 %d→%d 处理者=%s layer=%s consumed=%s"
          % (fourth.depth_before, fourth.depth_after, fourth.handler,
             fourth.layer, fourth.consumed))
    eq("第 4 次 Esc 落到主视图", (fourth.handler, fourth.layer), ("main", "main"))
    eq("主视图也不接时 consumed=False", fourth.consumed, False)
    eq("主视图确实收到了第 4 次 Esc", main.calls, ["esc"])

    # 栈顶明确消费 Esc（只退出编辑态）时不得弹栈
    stack2 = F.ModalStack()
    keep = _modal("editor", esc=True)
    stack2.push(keep, "editor")
    router2 = F.KeyRouter(stack2, _main(answer=False))
    kept = router2.route("esc")
    eq("Esc 被栈顶内部消费时不弹栈", (kept.closed, kept.depth_after), (False, 1))
    eq("Esc 被消费时只问了栈顶", kept.asked, ("editor",))

    # 空栈 Esc 直接问主视图
    empty_router = F.KeyRouter(F.ModalStack(), _main(answer=True))
    res = empty_router.route("esc")
    eq("空栈 Esc 交给主视图并消费", (res.layer, res.consumed), ("main", True))
    eq("空栈 Esc 未询问任何模态", res.asked, ())

    # [证伪锚点] 空栈 + 主视图不接：必须 0→0 原样上冒。
    # 任何人把「栈空」写成 consumed=True（伪造消费）都会让下面三条变红。
    no_main = _main(answer=False)
    r0 = F.KeyRouter(F.ModalStack(), no_main).route("esc")
    eq("空栈 Esc 主视图不接时 consumed=False", r0.consumed, False)
    eq("空栈 Esc 深度 0→0", (r0.depth_before, r0.depth_after), (0, 0))
    eq("空栈 Esc 主视图确实收到键", no_main.calls, ["esc"])


def test_router_general():
    print("[路由·普通键]")
    main = _main(answer=False)
    stack = F.ModalStack()
    top = _modal("top", other=False)
    mid = _modal("mid", other=True)
    bottom = _modal("bottom", other=True)
    stack.push(bottom, "bottom")
    stack.push(mid, "mid")
    stack.push(top, "top")
    router = F.KeyRouter(stack, main)

    res = router.route("enter")
    eq("自顶向下询问、首个消费者获胜", (res.handler, res.layer), ("mid", "modal"))
    eq("被问过的层顺序", res.asked, ("top", "mid"))
    eq("底层没有被问到", bottom.calls, [])
    eq("消费后栈深不变", res.depth_after, 3)
    eq("消费后主视图不收到该键", main.calls, [])

    # 三层都明确拒绝 → 必须落主视图，而不是被静默吞掉（AC136.94.4）
    print("[路由·未消费上报]")
    for m in (top, mid, bottom):
        m.calls.clear()
    quiet_top = _modal("q_top")
    quiet_mid = _modal("q_mid")
    quiet_bottom = _modal("q_bottom")
    stack2 = F.ModalStack()
    stack2.push(quiet_bottom, "q_bottom")
    stack2.push(quiet_mid, "q_mid")
    stack2.push(quiet_top, "q_top")
    main2 = _main(answer=False)
    router2 = F.KeyRouter(stack2, main2)
    res2 = router2.route("F5")
    eq("无人消费时落到主视图", (res2.handler, res2.layer), ("main", "main"))
    eq("无人消费时 consumed=False", res2.consumed, False)
    eq("三层都被问过", res2.asked, ("q_top", "q_mid", "q_bottom"))
    eq("主视图收到未消费的键", main2.calls, ["F5"])
    check("未消费有可上报文案", "F5" in res2.report(), res2.report())
    eq("已消费时不产生上报文案", router.route("enter").report(), "")

    # 返回 None 视为未消费（旧代码里最危险的吞键形态）
    none_modal = _modal("none_mod", ret_none=True)
    consumer = _modal("consumer", other=True)
    stack3 = F.ModalStack()
    stack3.push(consumer, "consumer")
    stack3.push(none_modal, "none_mod")
    router3 = F.KeyRouter(stack3, _main(answer=False))
    res3 = router3.route("enter")
    eq("模态返回 None 时继续问下一层", res3.handler, "consumer")
    check("None 未消费被记入 notes", any("None" in n for n in res3.notes),
          res3.notes)

    none_main = _main(ret_none=True)
    router4 = F.KeyRouter(F.ModalStack(), none_main)
    res4 = router4.route("enter")
    eq("主视图返回 None 也算未消费", res4.consumed, False)
    check("主视图 None 有 notes", bool(res4.notes), res4.notes)

    # 没有 handle_key 的层按未消费处理
    class _NoHandler:
        name = "nohandler"

    stack5 = F.ModalStack()
    stack5.push(_NoHandler(), "nohandler")
    router5 = F.KeyRouter(stack5, _main(answer=True))
    res5 = router5.route("enter")
    eq("无处理器层不吞键", res5.handler, "main")
    check("无处理器被记入 notes", any("nohandler" in n for n in res5.notes),
          res5.notes)

    # 处理器抛异常按未消费处理，异常本身不允许冒泡吞掉整轮渲染
    boom = _main(raises=ValueError("boom"))
    router6 = F.KeyRouter(F.ModalStack(), boom)
    res6 = router6.route("enter")
    eq("处理器异常按未消费", res6.consumed, False)
    check("异常类型写进 notes", any("ValueError" in n for n in res6.notes),
          res6.notes)

    # 非 bool 的真值（旧代码常见 return 1）按消费
    stack7 = F.ModalStack()
    stack7.push(lambda key: 1, "truthy")
    router7 = F.KeyRouter(stack7, _main(answer=False))
    eq("非 bool 真值按消费", router7.route("enter").consumed, True)

    eq("history 记录每次路由", (len(router2.history), len(router.history)), (1, 2))


def test_key_state():
    print("[三态契约]")
    eq("True 归一为消费", F.key_state(True), F.KEY_CONSUMED)
    eq("None 归一为未消费", F.key_state(None), F.KEY_UNCONSUMED)
    eq("False 归一为未消费", F.key_state(False), F.KEY_UNCONSUMED)
    eq("显式消费常量保持不变", F.key_state(F.KEY_CONSUMED), F.KEY_CONSUMED)
    eq("未知返回值判为异常", F.key_state(object()), F.KEY_ERROR)
    eq("consume 常量为真（旧 bool 调用兼容）", bool(F.KEY_CONSUMED), True)
    eq("unconsumed 常量为假（旧 bool 调用兼容）", bool(F.KEY_UNCONSUMED), False)
    eq("error 常量为假", bool(F.KEY_ERROR), False)

    state, err = F.invoke_key(lambda _k: None, "x")
    eq("invoke_key: None = 未消费", (state, err), (F.KEY_UNCONSUMED, ""))

    def _boom(_k):
        raise ValueError("kaboom")

    state, err = F.invoke_key(_boom, "x")
    eq("invoke_key: 异常 = KEY_ERROR", state, F.KEY_ERROR)
    check("异常描述含类型与信息", "ValueError" in err and "kaboom" in err, err)
    check("异常文案复用 10 语种 key",
          "dialog" in F.handler_error_text("dialog", err),
          F.handler_error_text("dialog", err))


def test_esc_bridge():
    print("[Esc 接线·modal_stack 是唯一状态源]")
    import types

    closed = []

    def _close():
        closed.append(1)
        return True

    st = types.SimpleNamespace(dialog={"kind": "slash"},
                               plan_pending={"goal": "g"})
    r = H.esc_router(st, _close).route("esc")
    eq("栈深来自 modal_stack（2 层）", r.depth_before, 2)
    eq("Esc 只问栈顶", r.asked, ("dialog",))
    eq("栈顶关闭成功即消费", (r.consumed, r.closed), (True, False))
    eq("关闭动作只执行一次", len(closed), 1)

    empty = types.SimpleNamespace()
    r2 = H.esc_router(empty, _close).route("esc")
    eq("栈空 0→0 必须上冒", (r2.depth_before, r2.depth_after, r2.consumed),
       (0, 0, False))
    eq("栈空不得触发关闭", len(closed), 1)
    eq("栈空不询问任何模态", r2.asked, ())


def test_audit():
    print("[冲突审计]")
    rep = F.audit_key_bindings()
    print("    文件=%s" % (rep.files,))
    print("    绑定=%d 键位=%d 冲突=%d 缺失=%s"
          % (len(rep.bindings), len(rep.keys), len(rep.conflicts), rep.missing))
    check("四个文件全部扫到", rep.missing == (), rep.missing)
    check("绑定数量达到量级", len(rep.bindings) >= 100, len(rep.bindings))
    check("键位种类达到量级", len(rep.keys) >= 50, len(rep.keys))
    check("esc/enter/tab 均在扫描结果中",
          all(k in rep.keys for k in ("esc", "enter", "tab")), rep.keys)

    mouse = [b for b in rep.bindings if b.path == "tui_mouse.py"]
    eq("tui_mouse.py 不注册按键（只处理鼠标）", mouse, [])

    def has(key, path_a, path_b=None, scope=None):
        for c in rep.conflicts:
            if c.display_key != key:
                continue
            names = {c.site_a.path, c.site_b.path}
            if path_a in names and (path_b is None or path_b in names):
                if scope is None or c.scope == scope:
                    return True
        return False

    check("esc 存在 tui_keys×tui_dialogs 跨文件冲突",
          has("esc", "tui_keys.py", "tui_dialogs.py", "cross-file"))
    check("esc 存在 tui_keys×tui_popups 跨文件冲突",
          has("esc", "tui_keys.py", "tui_popups.py", "cross-file"))
    check("enter 存在跨文件冲突",
          has("enter", "tui_keys.py", "tui_dialogs.py", "cross-file"))
    check("wheel_up 存在 tui_keys×tui_dialogs 冲突",
          has("wheel_up", "tui_keys.py", "tui_dialogs.py", "cross-file"))
    check("tab 存在 tui_keys 内部跨方法冲突",
          has("tab", "tui_keys.py", None, "same-file"))
    check("ctrl+v 存在 tui_keys×tui_dialogs 冲突",
          has("ctrl+v", "tui_keys.py", "tui_dialogs.py", "cross-file"))
    check("event:char 归属点冲突被记录",
          has("event:char", "tui_keys.py", "tui_dialogs.py", "cross-file"))

    eq("冲突条件全部非空",
       all(c.condition and c.site_a.label in c.condition
           and c.site_b.label in c.condition for c in rep.conflicts), True)
    eq("冲突对不重复",
       len({(c.display_key, c.site_a.label, c.site_b.label) for c in rep.conflicts}),
       len(rep.conflicts))

    text = rep.render()
    check("报告有标题", F._msg("tui.focus.audit_header") in text, text[:80])
    check("报告有总数摘要", str(len(rep.conflicts)) in text)
    check("报告列出冲突行", text.count("\n- ") == len(rep.conflicts),
          text.count("\n- "))

    # 判定可证伪：真互斥必须被压制，跨文件同名 kind 不许当互斥
    def bind(key, path, func, gates):
        return F.KeyBinding(key=key, path=path, func=func, lineno=1,
                            form="key", predicate="x", gates=frozenset(gates))

    popup_on = bind("x", "a.py", "f", [("popup", True)])
    popup_off = bind("x", "b.py", "g", [("popup", False)])
    eq("popup 真假互斥不报冲突", F.find_conflicts([popup_on, popup_off]), [])

    kind_a = bind("x", "a.py", "f", [("kind", "mcp")])
    kind_b = bind("x", "a.py", "g", [("kind", "sessions")])
    eq("同文件不同 kind 互斥不报冲突", F.find_conflicts([kind_a, kind_b]), [])

    kind_a2 = bind("x", "a.py", "f", [("kind", "mcp")])
    kind_b2 = bind("x", "b.py", "g", [("kind", "sessions")])
    eq("跨文件同名 kind 不视为互斥",
       len(F.find_conflicts([kind_a2, kind_b2])), 1)

    mode_a = bind("x", "a.py", "f", [("mode", "shell")])
    mode_b = bind("x", "b.py", "g", [("mode", "normal")])
    eq("mode 不同取值视为互斥", F.find_conflicts([mode_a, mode_b]), [])

    # 确定性
    rep2 = F.audit_key_bindings()
    sig = [(c.display_key, c.site_a.label, c.site_b.label) for c in rep.conflicts]
    sig2 = [(c.display_key, c.site_a.label, c.site_b.label) for c in rep2.conflicts]
    eq("两次审计结果一致（确定性）", sig, sig2)

    # 空目录：不崩，缺文件如实上报
    with tempfile.TemporaryDirectory() as tmp:
        empty = F.audit_key_bindings(base_dir=tmp)
        eq("空目录无绑定", len(empty.bindings), 0)
        eq("缺文件如实上报", len(empty.missing), len(F.SCAN_FILES))
    print("    空目录审计（临时目录已清理）: 绑定=0 缺失=%d" % len(F.SCAN_FILES))


def test_readonly():
    print("[只读证明]")
    base = os.path.dirname(os.path.abspath(F.__file__))
    before = {}
    for name in F.SCAN_FILES:
        with open(os.path.join(base, name), "rb") as fh:
            before[name] = hashlib.sha256(fh.read()).hexdigest()
    F.audit_key_bindings()
    after = {}
    for name in F.SCAN_FILES:
        with open(os.path.join(base, name), "rb") as fh:
            after[name] = hashlib.sha256(fh.read()).hexdigest()
    eq("审计前后四文件 SHA256 不变", before, after)


def test_i18n():
    print("[国际化]")
    eq("10 个预设语种", len(F.LANGS), 10)
    bad = []
    for key, table in F._FALLBACK.items():
        missing = [lang for lang in F.LANGS if not str(table.get(lang) or "").strip()]
        if missing:
            bad.append((key, missing))
    eq("兜底表 10 语种齐全且非空", bad, [])
    eq("未知 key 原样返回", F._msg("tui.focus.__not_exist__"), "tui.focus.__not_exist__")
    check("带占位符的文案可格式化",
          "3" in F._msg("tui.focus.stack_full", limit=3, name="x"),
          F._msg("tui.focus.stack_full", limit=3, name="x"))


def main():
    test_focus_tree()
    test_modal_stack()
    test_router_esc()
    test_router_general()
    test_key_state()
    test_esc_bridge()
    test_audit()
    test_readonly()
    test_i18n()
    print("")
    print("TUI-FOCUS %s: %d checks, %d failed"
          % ("PASS" if not FAILS else "FAIL", CHECKS[0], len(FAILS)))
    if FAILS:
        for name in FAILS:
            print("  - " + name)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
